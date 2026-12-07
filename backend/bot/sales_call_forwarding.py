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


def _eligible(call):
    return (call and call.provider == "fasterq" and call.client_id == FORWARD_CLIENT_ID
            and (call.agent_name or "").strip().lower() == FORWARD_AGENT_NAME)


def _payload(call):
    # MongoDB returns naive UTC datetimes unless tz_aware is enabled.
    started_at = call.started_at
    if started_at is None:
        raise ValueError("Call has no start time")
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    payload = {
        "callId": call.provider_call_id,
        "phoneE164": "+" + call.contact_phone.lstrip("+"),
        "agentEmail": call.agent_email or "",
        "agentName": call.agent_name or "",
        "agentPhone": call.agent_phone or "",
        "direction": call.direction.capitalize(),
        "startTime": started_at.astimezone(timezone.utc).isoformat(),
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
        "call_id": call.provider_call_id, "payload": payload,
        "status": "pending", "attempts": 0, "created_at": stamp,
        "next_attempt_at": stamp, "last_error": None,
    }}, upsert=True)
    # A new webhook replays recent calls even after a previous delivery exhausted
    # retries. Leave active jobs and their leases/backoff untouched.
    _DELIVERIES.update_one({"_id": delivery_id, "status": {"$in": ["sent", "failed"]}},
                          {"$set": {"status": "pending", "attempts": 0,
                                    "next_attempt_at": stamp, "last_error": None}})
    return delivery_id


def queue_sales_call(result: dict, original: dict) -> str | None:
    """Queue the event plus the latest ten eligible calls; no periodic replay."""
    if result.get("client_id") != FORWARD_CLIENT_ID or not result.get("call_id"):
        return None
    call = get_call_by_id(result["call_id"])
    if not _eligible(call):
        return None
    delivery_id = _queue_call(call)
    recent = calls_collection.find({
        "client_id": FORWARD_CLIENT_ID, "provider": "fasterq",
        "agent_name": {"$regex": r"^\s*yogesh\s*$", "$options": "i"},
    }, {"id": 1}).sort([("started_at", -1), ("id", -1)]).limit(10)
    for document in recent:
        if document["id"] == call.id:
            continue
        recent_call = get_call_by_id(document["id"])
        if _eligible(recent_call):
            _queue_call(recent_call)
    return delivery_id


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
            # Refresh before sending so old retries cannot erase a recording URL
            # that arrived later. This also fixes timestamps in legacy queued jobs.
            call = get_call_by_provider_id("fasterq", job["call_id"])
            if not _eligible(call):
                raise ValueError("Call no longer matches forwarding scope")
            payload = _payload(call)
            response = requests.post(FORWARD_URL, json=payload,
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
        except ValueError as exc:
            error = str(exc)
            retryable = False
        except requests.RequestException as exc:
            error = type(exc).__name__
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
