"""Durable forwarding of Plug-sales/Yogesh calls to the Workify CRM."""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import requests
from pymongo import ReturnDocument

from backend.bot.database import db, calls_collection
from backend.bot.storage import get_call_by_id, get_call_by_provider_id

FORWARD_CLIENT_ID = "client:a220637c4a"
FORWARD_AGENT_NAME = "yogesh"
FORWARD_URL = os.getenv("SALES_CALL_FORWARD_URL") or "https://ripplica-api-94975497473.us-central1.run.app/api/metaexp.sales.calls.ingest"
FORWARD_TOKEN = os.getenv("SALES_CALL_FORWARD_TOKEN") or "94b8bd713a7c093b"
MAX_ATTEMPTS = 6  # One initial attempt plus five retries.
RETRY_BASE_SECONDS = 5
_DELIVERIES = db["sales_call_deliveries"]


def _now():
    return datetime.now(timezone.utc)


def queue_sales_call(result: dict, original: dict) -> str | None:
    """Called after Beacon saves the call; never queues other clients' calls."""
    if result.get("client_id") != FORWARD_CLIENT_ID or not result.get("call_id"):
        return None
    call = get_call_by_id(result["call_id"])
    if not call or call.client_id != FORWARD_CLIENT_ID or (call.agent_name or "").strip().lower() != FORWARD_AGENT_NAME:
        return None
    return _queue_call(call)


def _payload(call):
    if not call.started_at:
        raise ValueError("Call has no start time")
    payload = {
        "callId": call.provider_call_id,
        "phoneE164": "+" + call.contact_phone.lstrip("+"),
        "agentEmail": call.agent_email or "",
        "agentName": call.agent_name or "",
        "agentPhone": call.agent_phone or "",
        "direction": call.direction.capitalize(),
        "startTime": call.started_at.isoformat(),
        "duration": call.duration_seconds,
        "answered": call.answered,
        "recordingUrl": call.recording_url or "",
        "source": {"sim": 0, "whatsapp": 1}.get(call.source, "unknown"),
    }
    if "ringDuration" in call.raw:
        payload["ringDuration"] = call.raw["ringDuration"]
    return payload


def _queue_call(call):
    payload = _payload(call)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    delivery_id = hashlib.sha256(encoded.encode()).hexdigest()
    stamp = _now()
    _DELIVERIES.update_one({"_id": delivery_id}, {"$setOnInsert": {
        "call_id": call.provider_call_id, "beacon_call_id": call.id, "payload": payload,
        "status": "pending", "attempts": 0, "created_at": stamp,
        "next_attempt_at": stamp, "last_error": None,
    }}, upsert=True)
    # Recheck completed deliveries, without resetting active retries or leases.
    _DELIVERIES.update_one({"_id": delivery_id, "status": {"$in": ["sent", "failed"]}},
                           {"$set": {"status": "pending", "attempts": 0, "next_attempt_at": stamp}})
    return delivery_id


def replay_recent_sales_calls():
    """Recover the latest ten eligible calls, including late recording URLs."""
    recent = calls_collection.find({
        "client_id": FORWARD_CLIENT_ID, "provider": "fasterq",
        "agent_name": {"$regex": r"^\s*yogesh\s*$", "$options": "i"},
    }, {"id": 1}).sort([("started_at", -1), ("id", -1)]).limit(10)
    for document in recent:
        try:
            queue_sales_call({"client_id": FORWARD_CLIENT_ID, "call_id": document["id"]}, {})
        except (ValueError, KeyError):
            print(f"SALES CALL REPLAY: invalid call {document.get('id')}", flush=True)


def drain_sales_call_deliveries() -> None:
    """One attempt per due delivery per tick; atomic leases support replicas."""
    stamp = _now()
    # A process can die during its final HTTP request. Keep the failure visible.
    _DELIVERIES.update_many(
        {"status": "sending", "attempts": {"$gte": MAX_ATTEMPTS}, "lease_until": {"$lte": stamp}},
        {"$set": {"status": "failed", "last_error": "Worker interrupted during final attempt", "updated_at": stamp}},
    )
    due = {"attempts": {"$lt": MAX_ATTEMPTS}, "$or": [
        {"status": "pending", "next_attempt_at": {"$lte": stamp}},
        {"status": "sending", "lease_until": {"$lte": stamp}},
    ]}
    for candidate in _DELIVERIES.find(due).sort([("created_at", 1), ("_id", 1)]).limit(20):
        # Do not let an older URL retry overwrite a newer recording update.
        older = _DELIVERIES.find_one({
            "call_id": candidate["call_id"], "status": {"$in": ["pending", "sending"]},
            "$or": [{"created_at": {"$lt": candidate["created_at"]}},
                    {"created_at": candidate["created_at"], "_id": {"$lt": candidate["_id"]}}],
        }, {"_id": 1})
        if older:
            continue
        lease = uuid.uuid4().hex
        job = _DELIVERIES.find_one_and_update(
            {"_id": candidate["_id"], **due},
            {"$set": {"status": "sending", "lease_token": lease,
                      "lease_until": _now() + timedelta(seconds=60)}, "$inc": {"attempts": 1}},
            return_document=ReturnDocument.AFTER,
        )
        if not job:
            continue
        error = None
        retryable = True
        try:
            # Refresh at send time: an older retry must not restore an old URL.
            call = (get_call_by_id(job["beacon_call_id"]) if job.get("beacon_call_id")
                    else get_call_by_provider_id("fasterq", job["call_id"]))
            if not call or call.client_id != FORWARD_CLIENT_ID or (call.agent_name or "").strip().lower() != FORWARD_AGENT_NAME:
                raise ValueError("Call no longer eligible for forwarding")
            response = requests.post(FORWARD_URL, json=_payload(call),
                                     headers={"Authorization": "Bearer " + FORWARD_TOKEN},
                                     timeout=(3, 10), allow_redirects=False)
            try:
                acknowledged = response.status_code == 200 and response.json().get("ok") is True
            except (ValueError, AttributeError):
                acknowledged = False
            if not acknowledged:
                error = f"HTTP {response.status_code}: delivery not acknowledged"
                retryable = response.status_code in (408, 429) or response.status_code >= 500 or response.status_code == 200
            response.close()
        except requests.RequestException as exc:
            error = type(exc).__name__
        except ValueError as exc:
            error, retryable = str(exc), False
        stamp = _now()
        if error is None:
            changes = {"status": "sent", "sent_at": stamp, "last_error": None}
        elif retryable and job["attempts"] < MAX_ATTEMPTS:
            changes = {"status": "pending", "last_error": error,
                       "next_attempt_at": stamp + timedelta(seconds=RETRY_BASE_SECONDS * 2 ** (job["attempts"] - 1))}
        else:
            changes = {"status": "failed", "last_error": error}
            print(f"SALES CALL FORWARD FAILED: call={job['call_id']} attempts={job['attempts']} error={error}", flush=True)
        _DELIVERIES.update_one({"_id": job["_id"], "lease_token": lease},
                               {"$set": {**changes, "updated_at": stamp}, "$unset": {"lease_token": "", "lease_until": ""}})
