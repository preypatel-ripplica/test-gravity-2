"""WhatsApp follow-up for a website lead.

Workify calls POST /plug/website.lead.create. This stores the lead and sends
the approved template website_brief_start from the Plug-sales number in that
same request. There is no wait. A reply from that phone starts the brief:
learn the business from a website, Google name, or their own words, read it
with the fact finder, then confirm, collect files, and a design reference.

Three cases:
  fresh    — they paid and left. Ask how we can learn about them.
  partial  — they stopped in the middle. Say what we already have, then ask
             for the next missing piece.
  complete — the website form is finished. Tell them which details we used.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

WAIT_SECONDS = int(os.getenv("WEBSITE_BRIEF_WAIT_SECONDS", "0"))
TEMPLATE_NAME = os.getenv("WEBSITE_BRIEF_TEMPLATE", "website_brief_start")
TEMPLATE_LANGUAGE = os.getenv("WEBSITE_BRIEF_TEMPLATE_LANGUAGE", "en")
TEMPLATE_ID = os.getenv("WEBSITE_BRIEF_TEMPLATE_ID", "1565002298785333")
CLIENT_USERNAME = os.getenv("WEBSITE_BRIEF_CLIENT_USERNAME", "plugsales")

_YES = {
    "yes", "y", "yep", "yeah", "ok", "okay", "correct", "right", "good",
    "looks good", "all good", "that's right", "thats right", "continue",
    "haan", "han", "theek", "theek hai", "sahi", "sahi hai",
}
_SKIP = {
    "skip", "no", "none", "nothing", "no photos", "no photo", "no logo",
    "don't have", "dont have", "nahi", "nahin", "later", "no clips",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def customer_phone(lead: dict) -> str:
    """E.164 digits for the person who paid. India numbers gain 91."""
    contact = lead.get("contact") or {}
    phone = _digits(contact.get("phone"))
    country = _digits(contact.get("country_code"))
    if phone.startswith(country) and len(phone) > 10:
        return phone
    if country and phone and not phone.startswith(country):
        return f"{country}{phone}"
    if len(phone) == 10:
        return f"91{phone}"
    return phone


def phone_variants(phone: str) -> list[str]:
    digits = _digits(phone)
    found = []
    for item in (digits, digits[-10:] if len(digits) >= 10 else "", digits.lstrip("0")):
        if item and item not in found:
            found.append(item)
    if len(digits) >= 10 and not digits.startswith("91"):
        found.append(f"91{digits[-10:]}")
    return found


def _about(lead: dict) -> dict:
    about = lead.get("about") or {}
    return about if isinstance(about, dict) else {}


def _design(lead: dict) -> dict:
    design = lead.get("design") or {}
    return design if isinstance(design, dict) else {}


def has_source(lead: dict) -> bool:
    about = _about(lead)
    return bool(
        (about.get("website_url") or "").strip()
        or (about.get("listing_name") or "").strip()
        or (about.get("transcript") or "").strip()
    )


def fact_rows(lead: dict) -> list[dict[str, str]]:
    confirmed = lead.get("confirmed") or []
    extracted = lead.get("extracted") or []
    rows = confirmed if confirmed else extracted
    clean = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        label = str(row.get("label") or "").strip()
        value = str(row.get("value") or "").strip()
        if label and value:
            clean.append({"label": label, "value": value})
    return clean


def has_design(lead: dict) -> bool:
    design = _design(lead)
    return bool((design.get("reference_url") or "").strip() or (design.get("notes") or "").strip())


def resources_done(lead: dict) -> bool:
    whatsapp = lead.get("whatsapp") or {}
    if whatsapp.get("resources_done"):
        return True
    if lead.get("resources"):
        return True
    return lead.get("last_step") in {"resources", "design", "ready"}


def classify_case(lead: dict) -> str:
    """fresh, partial, or complete."""
    if lead.get("last_step") == "ready" and has_source(lead) and fact_rows(lead) and has_design(lead):
        return "complete"
    if lead.get("last_step") == "ready":
        return "complete"
    if not has_source(lead) and not fact_rows(lead):
        return "fresh"
    return "partial"


def next_need(lead: dict) -> str:
    """The next website-form step that is still empty."""
    if classify_case(lead) == "complete":
        return "done"
    if not has_source(lead):
        return "source"
    if not (lead.get("confirmed") or []):
        return "confirm"
    if not resources_done(lead):
        return "resources"
    if not has_design(lead):
        return "design"
    return "done"


def _lines(rows: list[tuple[str, str]]) -> str:
    return "\n".join(f"{label}: {value}" for label, value in rows if value)


def known_lines(lead: dict) -> str:
    about = _about(lead)
    design = _design(lead)
    rows: list[tuple[str, str]] = []
    if about.get("website_url"):
        rows.append(("Website", about["website_url"]))
    if about.get("listing_name"):
        rows.append(("Google name", about["listing_name"]))
    if about.get("transcript") and not fact_rows(lead):
        rows.append(("In your words", about["transcript"][:180]))
    for fact in fact_rows(lead)[:8]:
        rows.append((fact["label"], fact["value"]))
    if design.get("reference_url"):
        rows.append(("Design", design["reference_url"]))
    if design.get("notes"):
        rows.append(("Design note", design["notes"]))
    return _lines(rows)


SOURCE_TEXT = "Could you tell me a little about the business?\nPlease tap the option that fits."
SOURCE_BUTTONS = [
    {"id": "website", "title": "I have a website"},
    {"id": "google", "title": "On Google"},
    {"id": "voice", "title": "I'll just tell you"},
]


def opening_text(lead: dict) -> str | dict:
    case = classify_case(lead)
    if case == "complete":
        known = known_lines(lead)
        body = "We've started your website."
        if known:
            body += "\nWe used these details:\n" + known
        return body + "\nWe'll message you when the design is ready.\nPlease tell me if anything here is wrong."
    if case == "fresh" or next_need(lead) == "source":
        return {"text": SOURCE_TEXT, "buttons": SOURCE_BUTTONS}
    need = next_need(lead)
    known = known_lines(lead)
    head = "Thank you. I already have this:\n" + known if known else "Thank you. I already have some of your details."
    if need == "source":
        ask = "I still need a website link, the name on Google, or a few words about the business."
    elif need == "confirm":
        ask = "Could you please check this?\nReply yes if it looks right, or tell me what to change."
        if not known:
            ask = "I'll read what you shared and show it to you."
    elif need == "resources":
        ask = (
            "For the website, a few pictures help it look like your business.\n"
            "• *Logo*\n"
            "• *Photos* of the place or the work\n"
            "• A *short clip*, if you have one\n"
            "Please send them here. If you don't have any, just reply *skip*."
        )
    elif need == "design":
        ask = "If you like the look of another website, please share that link.\nA short note on what you like helps too."
    else:
        ask = "We've started your website.\nWe'll message you when the design is ready."
    return f"{head}\n{ask}"


def _folded(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().casefold())


def _is_yes(text: str) -> bool:
    folded = _folded(text).strip(" .!")
    if folded in _YES:
        return True
    first = folded.split(" ", 1)[0]
    return first in {"yes", "yep", "yeah", "ok", "okay", "haan", "han"}


def _is_skip(text: str) -> bool:
    folded = _folded(text)
    return folded in _SKIP or folded.startswith("skip")


def _first_url(text: str) -> str:
    match = re.search(r"https?://[^\s]+", text or "", re.I)
    if match:
        return match.group(0).rstrip(".,)")
    bare = re.search(r"\b(?:www\.)?[a-z0-9][-a-z0-9]*\.[a-z]{2,}(?:/[^\s]*)?", text or "", re.I)
    if not bare:
        return ""
    url = bare.group(0).rstrip(".,)")
    if url.startswith("www."):
        return f"https://{url}"
    if "." in url and " " not in url:
        return f"https://{url}"
    return ""


def _intent(text: str) -> str:
    folded = _folded(text).strip(" .!?")
    if folded in {"website", "i have a website"}:
        return "ask_link"
    if folded in {"google", "on google"}:
        return "ask_google"
    if folded in {"voice", "i'll just tell you", "ill just tell you"}:
        return "ask_voice"
    if "website" in folded or "site" in folded:
        return "ask_link"
    if "google" in folded:
        return "ask_google"
    if "voice" in folded or "tell you" in folded or "record" in folded:
        return "ask_voice"
    return ""


def decide_action(stage: str, text: str, message_type: str) -> dict[str, Any]:
    """A rule for an obvious reply. Unclear text is left for the model."""
    cleaned = (text or "").strip()
    choosing = stage in {"awaiting_reply", "source", "ask_link", "ask_google", "ask_voice"}
    if message_type in {"image", "video", "document"}:
        return {"kind": "file"}
    if message_type == "audio":
        return {"kind": "voice"}
    if stage == "awaiting_reply" and _is_yes(cleaned):
        return {"kind": "open"}
    url = _first_url(cleaned)
    if url:
        # A link is the website itself, except once we are asking for a design reference.
        kind = "design" if stage in {"design", "done"} else "website"
        return {"kind": kind, "url": url, "note": cleaned.replace(url, "").strip(" .")}
    if choosing:
        intent = _intent(cleaned)
        if intent:
            return {"kind": intent}
    if stage == "confirm" and _is_yes(cleaned):
        return {"kind": "confirm"}
    if stage == "resources" and _is_skip(cleaned):
        return {"kind": "skip"}
    if stage == "ask_google" and cleaned and not url:
        return {"kind": "google", "name": cleaned}
    if stage == "ask_voice" and cleaned:
        return {"kind": "voice_text", "text": cleaned}
    if stage == "ask_link" and cleaned and not url:
        return {"kind": "ask_link"}
    if stage == "design" and cleaned and not url:
        return {"kind": "design_note", "note": cleaned}
    return {"kind": "unclear"}


def _workify_base() -> str:
    explicit = (os.getenv("WORKIFY_API_URL") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    forward = os.getenv("SALES_CALL_FORWARD_URL") or (
        "https://ripplica-api-94975497473.us-central1.run.app/api/metaexp.sales.calls.ingest"
    )
    parsed = urlparse(forward)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return "http://localhost:5001"


_mongo = None


def _leads():
    global _mongo
    from pathlib import Path

    from dotenv import load_dotenv
    from pymongo import MongoClient

    if _mongo is not None:
        return _mongo
    backend = Path(__file__).resolve().parents[1]
    load_dotenv(backend / ".env")
    uri = (os.getenv("MONGODB_URI") or "").strip()
    if not uri:
        raise RuntimeError("MONGODB_URI is not set")
    name = (os.getenv("MONGODB_DB_NAME") or "beacon").strip() or "beacon"
    client = MongoClient(uri, serverSelectionTimeoutMS=8000, tlsAllowInvalidCertificates=True)
    _mongo = client[name]["website_leads"]
    return _mongo


def _sales_account():
    from backend.bot.storage import get_client_by_username, list_whatsapp_accounts_for_client

    client = get_client_by_username(CLIENT_USERNAME)
    if not client or client.status != "active":
        return None, None
    accounts = [
        account for account in list_whatsapp_accounts_for_client(client.id)
        if account.status == "connected"
    ]
    return client, (accounts[0] if accounts else None)


def _save_fields(lead_id: str, fields: dict[str, Any]) -> None:
    fields = {**fields, "updated_at": _now()}
    _leads().update_one({"id": lead_id}, {"$set": fields})


def _push_resource(lead_id: str, resource: dict[str, str]) -> None:
    _leads().update_one(
        {"id": lead_id},
        {
            "$push": {"resources": resource},
            "$set": {
                "updated_at": _now(),
                "last_step": "resources",
                "status": "resources",
                "whatsapp.resources_done": True,
                "whatsapp.stage": "resources",
            },
        },
    )


def claim_due_lead() -> dict | None:
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=WAIT_SECONDS)).isoformat()
    collection = _leads()
    return collection.find_one_and_update(
        {
            "created_at": {"$lte": cutoff},
            "whatsapp.template_sent_at": {"$exists": False},
            "whatsapp.status": {"$nin": ["sending", "sent", "failed"]},
        },
        {"$set": {"whatsapp.status": "sending", "whatsapp.claimed_at": _now()}},
        sort=[("created_at", 1)],
        return_document=True,
    )


def _template_body(lead: dict) -> str:
    contact = lead.get("contact") or {}
    name = (contact.get("name") or "").strip() or "there"
    first = name.split()[0]
    return (
        f"Hi {first},\n\n"
        "This is Plug. Your payment for the Plug SEO-GEO Agent + free website is confirmed.\n\n"
        "We've started building your website. We need a few more details to complete it."
    )


def send_due_template() -> dict[str, str]:
    """Send one due template. Safe to call from the background loop."""
    from backend.bot.models import MessageRecord
    from backend.bot.storage import save_message, upsert_conversation_on_message
    from backend.bot.utils import now_utc, short_id
    from backend.bot.whatsapp_service import send_whatsapp_template_message

    try:
        lead = claim_due_lead()
    except Exception as exc:
        print(f"WEBSITE BRIEF claim failed: {type(exc).__name__}", flush=True)
        return {"status": "error"}
    if not lead:
        return {"status": "idle"}

    lead_id = lead.get("id") or ""
    phone = customer_phone(lead)
    client, account = _sales_account()
    if not phone or not client or not account:
        _save_fields(lead_id, {
            "whatsapp.status": "failed",
            "whatsapp.error": "missing_phone_or_account",
        })
        return {"status": "failed", "lead_id": lead_id}

    first = ((lead.get("contact") or {}).get("name") or "there").strip().split()[0] or "there"
    try:
        meta = send_whatsapp_template_message(
            phone_number_id=account.phone_number_id,
            to_phone=phone,
            template_name=TEMPLATE_NAME,
            language=TEMPLATE_LANGUAGE,
            body_params=[first],
            access_token=account.access_token,
        )
    except Exception as exc:
        attempts = int((lead.get("whatsapp") or {}).get("attempts") or 0) + 1
        _save_fields(lead_id, {
            "whatsapp.status": "failed" if attempts >= 5 else "retry",
            "whatsapp.attempts": attempts,
            "whatsapp.error": type(exc).__name__,
        })
        print(f"WEBSITE BRIEF template failed: {type(exc).__name__}", flush=True)
        return {"status": "failed", "lead_id": lead_id}

    meta_id = ""
    messages = meta.get("messages") if isinstance(meta, dict) else None
    if messages:
        meta_id = messages[0].get("id") or ""
    text = _template_body(lead)
    case = classify_case(lead)
    _save_fields(lead_id, {
        "whatsapp.status": "sent",
        "whatsapp.template_name": TEMPLATE_NAME,
        "whatsapp.template_id": TEMPLATE_ID,
        "whatsapp.template_language": TEMPLATE_LANGUAGE,
        "whatsapp.template_sent_at": _now(),
        "whatsapp.phone": phone,
        "whatsapp.case": case,
        "whatsapp.stage": "awaiting_reply",
        "whatsapp.meta_message_id": meta_id,
    })
    message = MessageRecord(
        id=f"msg:{short_id()}",
        client_id=client.id,
        whatsapp_account_id=account.id,
        contact_phone=phone,
        direction="outgoing",
        message_type="template",
        text=text,
        metadata={"template_name": TEMPLATE_NAME, "template_id": TEMPLATE_ID, "meta_message_id": meta_id},
        status="sent",
        created_at=now_utc(),
        updated_at=now_utc(),
    )
    save_message(message)
    upsert_conversation_on_message(
        client_id=client.id,
        whatsapp_account_id=account.id,
        contact_phone=phone,
        text=text,
        direction="outgoing",
        contact_name=(lead.get("contact") or {}).get("name"),
        message_type="template",
    )
    return {"status": "sent", "lead_id": lead_id}


def _lead_for_phone(account_id: str, from_phone: str) -> dict | None:
    client, account = _sales_account()
    if not account or account.id != account_id or not client:
        return None
    variants = phone_variants(from_phone)
    if not variants:
        return None
    collection = _leads()
    lead = collection.find_one(
        {
            "whatsapp.template_sent_at": {"$exists": True},
            "$or": [
                {"whatsapp.phone": {"$in": variants}},
                {"contact.phone": {"$in": variants}},
            ],
        },
        sort=[("created_at", -1)],
    )
    return lead


def _record(account, phone: str, text: str, direction: str, message_type: str, metadata: dict | None = None):
    from backend.bot.models import MessageRecord
    from backend.bot.storage import save_message, upsert_conversation_on_message
    from backend.bot.utils import now_utc, short_id

    message = MessageRecord(
        id=f"msg:{short_id()}",
        client_id=account.client_id,
        whatsapp_account_id=account.id,
        contact_phone=phone,
        direction=direction,
        message_type=message_type,
        text=text,
        metadata=metadata or {},
        status="received" if direction == "incoming" else "sent",
        created_at=now_utc(),
        updated_at=now_utc(),
    )
    save_message(message)
    upsert_conversation_on_message(
        client_id=account.client_id,
        whatsapp_account_id=account.id,
        contact_phone=phone,
        text=text,
        direction=direction,
        message_type=message_type,
    )
    return message


def _send_text(account, phone: str, text: str) -> None:
    _deliver(account, phone, text)


def _deliver(account, phone: str, reply: str | dict) -> str:
    from backend.bot.whatsapp_service import send_whatsapp_button_message, send_whatsapp_text_message

    if isinstance(reply, dict):
        text = reply.get("text") or ""
        buttons = reply.get("buttons") or []
        meta = send_whatsapp_button_message(
            account.phone_number_id,
            phone,
            text[:1024],
            buttons,
            access_token=account.access_token,
        )
        message_type = "button"
    else:
        text = reply
        meta = send_whatsapp_text_message(
            account.phone_number_id,
            phone,
            text[:4000],
            access_token=account.access_token,
        )
        message_type = "text"
    meta_id = ""
    if isinstance(meta, dict) and meta.get("messages"):
        meta_id = meta["messages"][0].get("id") or ""
    _record(account, phone, text, "outgoing", message_type, {"meta_message_id": meta_id})
    return text


def _remember(lead_id: str, role: str, content: str, stage: str) -> None:
    _leads().update_one(
        {"id": lead_id},
        {
            "$push": {"whatsapp.history": {"$each": [{"role": role, "content": content[:2000]}], "$slice": -12}},
            "$set": {"whatsapp.stage": stage, "updated_at": _now()},
        },
    )


def _chat_model() -> str:
    """Same Gemini the fact finder uses. The sales OpenAI key is rejected."""
    return (os.getenv("FACTS_MODEL") or os.getenv("WEBSITE_BRIEF_MODEL") or "gemini-3.5-flash-lite").strip()


def _ensure_workify() -> bool:
    root = _workify_root()
    if not root:
        return False
    import sys
    from pathlib import Path

    from dotenv import load_dotenv

    if root not in sys.path:
        sys.path.insert(0, root)
    load_dotenv(Path(root) / ".env", override=False)
    return True


def _vertex_text(system: str, history: list[dict]) -> str:
    """Write the reply with the same Vertex Gemini the website form uses."""
    if not _ensure_workify():
        raise RuntimeError("workify checkout is not available")
    from google.genai import types
    from server.workflow.solve_captcha import get_genai_client

    lines = []
    for turn in history[-8:]:
        who = "Customer" if turn.get("role") == "user" else "You"
        lines.append(f"{who}: {turn.get('content') or ''}")
    response = get_genai_client().models.generate_content(
        model=_chat_model(),
        contents=f"{system}\n\nConversation:\n" + "\n".join(lines),
        config=types.GenerateContentConfig(temperature=0.4, response_mime_type="application/json"),
    )
    return response.text or ""


def _fact_rows_from_body(data: dict) -> list[dict[str, str]]:
    rows = []
    for row in data.get("facts") or []:
        if isinstance(row, dict) and row.get("label") and row.get("value"):
            rows.append({"label": str(row["label"]).strip(), "value": str(row["value"]).strip()})
    return rows


def _workify_root() -> str:
    """The Workify checkout that contains the same fact finder the website form calls."""
    from pathlib import Path

    explicit = (os.getenv("WORKIFY_ROOT") or "").strip()
    if explicit and Path(explicit, "server/metaexp/website_facts.py").is_file():
        return explicit
    checkout = Path("/Users/ripplica/NewRipplica/workify")
    if Path(checkout, "server/metaexp/website_facts.py").is_file():
        return str(checkout)
    return ""


def _extract_facts_same_code(source: str, **payload) -> list[dict[str, str]] | None:
    """Read the website, Google listing, or voice note with the fact finder."""
    import asyncio

    from backend.bot.website_facts import extract_facts

    data = asyncio.run(extract_facts({
        "source": source,
        "website": payload.get("website") or "",
        "listing": payload.get("listing") or "",
        "transcript": payload.get("transcript") or "",
    }))
    return _fact_rows_from_body(data if isinstance(data, dict) else {})


def _extract_facts_http(source: str, **payload) -> list[dict[str, str]]:
    import requests

    body = {"source": source, **payload}
    response = requests.post(
        f"{_workify_base()}/api/metaexp.website.facts",
        json=body,
        timeout=40,
    )
    response.raise_for_status()
    data = response.json()
    return _fact_rows_from_body(data if isinstance(data, dict) else {})


def _extract_facts(source: str, **payload) -> list[dict[str, str]]:
    # The payment page calls extract_facts on the Workify server. That route is
    # not on the live server yet, so use the same function from the checkout.
    if not (os.getenv("WORKIFY_API_URL") or "").strip():
        try:
            local = _extract_facts_same_code(source, **payload)
        except Exception as exc:
            print(f"WEBSITE BRIEF local facts failed: {type(exc).__name__}", flush=True)
            local = None
        if local is not None:
            return local
    return _extract_facts_http(source, **payload)


def _transcribe(audio: bytes, mime: str) -> str:
    import requests

    api_key = os.getenv("GEMINI_API_KEY") or ""
    model = os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"
    if not api_key or not audio:
        return ""
    import base64

    body = {
        "contents": [{
            "parts": [
                {"text": "Write down exactly what the person says. Do not add anything."},
                {"inline_data": {"mime_type": mime or "audio/mpeg", "data": base64.b64encode(audio).decode()}},
            ]
        }]
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    response = requests.post(url, json=body, timeout=40)
    if response.status_code >= 400:
        return ""
    data = response.json()
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        return ""


def _store_file(lead: dict, filename: str, content_type: str, body: bytes) -> dict[str, str]:
    import boto3

    bucket = (os.getenv("R2_BUCKET_NAME") or "").strip()
    endpoint = (os.getenv("R2_ENDPOINT") or "").strip()
    key_id = (os.getenv("R2_ACCESS_KEY_ID") or "").strip()
    secret = (os.getenv("R2_SECRET_ACCESS_KEY") or "").strip()
    if not all([bucket, endpoint, key_id, secret]):
        raise RuntimeError("R2 is not configured")
    safe = "".join(char if char.isalnum() or char in {".", "-", "_"} else "-" for char in filename) or "upload"
    object_key = f"website-leads/{lead.get('id')}/{uuid.uuid4().hex}-{safe}"
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=key_id,
        aws_secret_access_key=secret,
        region_name="auto",
    )
    client.put_object(Bucket=bucket, Key=object_key, Body=body, ContentType=content_type or "application/octet-stream")
    public = (os.getenv("R2_PUBLIC_BASE_URL") or "").rstrip("/")
    url = f"{public}/{object_key}" if public else f"{endpoint.rstrip('/')}/{bucket}/{object_key}"
    kind = "clip" if (content_type or "").startswith("video/") else "logo" if "logo" in safe.lower() else "photo"
    return {"url": url, "filename": safe, "content_type": content_type or "", "kind": kind}


def _media_bytes(metadata: dict | None) -> tuple[bytes, str, str]:
    from backend.bot import gcs_service

    media = (metadata or {}).get("media") or {}
    gcs_uri = media.get("gcs_uri")
    if not gcs_uri:
        return b"", "", ""
    data, mime = gcs_service.download_bytes(gcs_uri)
    name = media.get("filename") or ("clip.mp4" if media.get("type") == "video" else "photo.jpg")
    return data, mime or media.get("mime_type") or "", name


def _format_facts(rows: list[dict[str, str]]) -> str:
    """WhatsApp bold labels and one point per fact."""
    return "\n".join(f"• *{row['label']}:* {row['value']}" for row in rows[:8])


def _resources_ask() -> str:
    return (
        "Thank you, I've saved those details.\n\n"
        "For the website, a few pictures help it look like your business:\n"
        "• *Logo*\n"
        "• *Photos* of the place or the work\n"
        "• A *short clip*, if you have one\n\n"
        "Please send them here. More than one is fine.\n"
        "If you don't have any right now, just reply *skip*."
    )


def _show_facts(rows: list[dict[str, str]]) -> str:
    if not rows:
        return (
            "I'm sorry, I couldn't find clear details there.\n"
            "Could you please tell me your name, and what you do?"
        )
    return (
        "Thank you. I read this for your website. Please have a look.\n\n"
        f"{_format_facts(rows)}\n\n"
        "If this looks right, please reply *yes*.\n"
        "If something needs a change, just tell me what to change."
    )


def _apply_source(lead: dict, source: str, **fields) -> str:
    about = {
        "source": source,
        "website_url": fields.get("website_url") or "",
        "listing_name": fields.get("listing_name") or "",
        "transcript": (fields.get("transcript") or "")[:12000],
    }
    _save_fields(lead["id"], {"about": about, "last_step": "about", "status": "about", "whatsapp.stage": "source"})
    try:
        payload = {
            "website": about["website_url"],
            "listing": about["listing_name"],
            "transcript": about["transcript"],
        }
        facts = _extract_facts(source, **payload)
    except Exception as exc:
        print(f"WEBSITE BRIEF extract failed: {type(exc).__name__}", flush=True)
        facts = []
    _save_fields(lead["id"], {"extracted": facts, "last_step": "extracted", "status": "extracted", "whatsapp.stage": "confirm"})
    if not facts and source == "website":
        _save_fields(lead["id"], {"whatsapp.stage": "ask_voice"})
        return (
            "Thank you. I've saved the website.\n"
            "I couldn't open the page just now.\n"
            "Could you please tell me the business name, and what you do?"
        )
    return _show_facts(facts)


def _confirm(lead: dict, rows: list[dict[str, str]] | None = None) -> str:
    facts = rows if rows is not None else fact_rows(lead)
    _save_fields(lead["id"], {
        "confirmed": facts,
        "last_step": "confirmed",
        "status": "confirmed",
        "whatsapp.stage": "resources",
    })
    return _resources_ask()


def _finish_design(lead_id: str, url: str, note: str) -> str:
    _save_fields(lead_id, {
        "design": {"reference_url": url[:500], "notes": note[:2000]},
        "last_step": "ready",
        "status": "ready",
        "ready_at": _now(),
        "whatsapp.stage": "done",
    })
    return "Thank you. We've started building your website.\nWe'll message you when the design is ready."


def _model_reply(lead: dict, user_text: str, stage: str) -> dict[str, Any] | None:
    from backend.bot.llm_service import LLMError, run_ai_turn

    system = _agent_brief(lead, f"They want to correct or add a detail. Stage: {stage}.")
    system += (
        " Put the full fact list in collected.facts as [{\"label\":\"Name\",\"value\":\"Ana\"}]. "
        "If they did not change a fact, keep the old one. "
        "A new value must be something they just said."
    )
    history = list((lead.get("whatsapp") or {}).get("history") or [])
    history.append({"role": "user", "content": user_text[:4000]})
    try:
        import json

        data = json.loads(_vertex_text(system, history))
    except Exception as exc:
        print(f"WEBSITE BRIEF model failed: {type(exc).__name__}", flush=True)
        try:
            turn = run_ai_turn(system, history, model=_chat_model(), timeout=25)
        except LLMError:
            return None
        data = {"reply": turn.reply, "collected": turn.collected}
    collected = data.get("collected") if isinstance(data, dict) else {}
    if not isinstance(collected, dict):
        collected = {}
    facts = []
    for row in collected.get("facts") or []:
        if isinstance(row, dict) and row.get("label") and row.get("value"):
            facts.append({"label": str(row["label"]).strip(), "value": str(row["value"]).strip()})
    # run_ai_turn puts unknown keys only in collected. The prompt asks for facts
    # at the top level, so also read them from the reply JSON via collected if the
    # adapter dropped them. A second parse is done by the caller when needed.
    reply = data.get("reply") if isinstance(data, dict) else ""
    return {"reply": str(reply or "").strip(), "facts": facts, "raw_collected": collected}


def _agent_brief(lead: dict, happened: str) -> str:
    """The context the model uses. It writes the words. It does not invent the facts."""
    known = known_lines(lead) or "nothing yet"
    website = (_about(lead).get("website_url") or "").strip()
    return (
        "You are the Plug website agent, texting one customer on WhatsApp. "
        "They paid for the Plug SEO-GEO agent and a free website. "
        "You write like a careful human agent: warm, respectful, simple words. Say please. "
        "Never sound like an order. Do not invent business facts.\n"
        "The path, in order. Help only with the step that is still missing:\n"
        "1. Learn about the business from one source: a website link, the name on Google, or their own words or a voice note.\n"
        "2. The backend reads that source first. You speak only after it finishes. Then they check the facts.\n"
        "3. Pictures for the website: a logo, photos of the place or the work, a short clip. Explain why the website needs them. Skip is fine.\n"
        "4. A website whose look they like, and a short note. Then say we have started.\n"
        "If they already gave a website, a Google name, or a voice note, do not ask for that same thing again. "
        "A link in their message is the website. Accept it.\n"
        "If they misunderstand, explain the one thing you need, with a short example, and keep whatever they already got right.\n"
        "Use WhatsApp formatting: *bold* for a label, and a line starting with • for each point. Keep it short.\n"
        "Return JSON only: {\"reply\": \"the message\"}.\n"
        f"What just happened: {happened}\n"
        f"Still needed: {next_need(lead)}\n"
        f"Website already saved: {website or 'none'}\n"
        f"What we know:\n{known}"
    )


def _speak(lead_id: str, customer_text: str, happened: str, fallback: str) -> str:
    """Backend work is already finished. The model writes the WhatsApp message."""
    lead = _leads().find_one({"id": lead_id}) or {}
    system = _agent_brief(lead, happened)
    history = list((lead.get("whatsapp") or {}).get("history") or [])
    history.append({"role": "user", "content": (customer_text or happened)[:4000]})
    reply = ""
    try:
        import json

        raw = _vertex_text(system, history)
        data = json.loads(raw)
        reply = str((data or {}).get("reply") or "").strip()
    except Exception as exc:
        print(f"WEBSITE BRIEF model failed: {type(exc).__name__}", flush=True)
        from backend.bot.llm_service import LLMError, run_ai_turn

        try:
            turn = run_ai_turn(system, history[-8:], model=_chat_model(), timeout=25)
            reply = (turn.reply or "").strip()
        except LLMError:
            return fallback
    if not reply:
        reply = fallback
    rows = fact_rows(lead)
    if rows and "show those facts" in happened:
        intro = (reply or "").strip().split("\n")[0].strip()
        if not intro or len(intro) > 180 or intro.startswith("•"):
            intro = "Thank you. I read this for your website. Please have a look."
        return (
            f"{intro}\n\n"
            f"{_format_facts(rows)}\n\n"
            "If this looks right, please reply *yes*.\n"
            "If something needs a change, just tell me what to change."
        )
    if "logo" in happened.lower():
        lowered = reply.lower()
        if "logo" in lowered and ("website" in lowered or "photo" in lowered):
            return reply[:1200]
        return _resources_ask()
    return (reply or fallback)[:1200]


def _accepted_edit(old: list[dict[str, str]], proposed: list[dict[str, str]], user_text: str) -> list[dict[str, str]]:
    """Keep a new value only when the person actually said it, or it was already stored."""
    spoken = _folded(user_text)
    previous = {(row["label"].casefold(), row["value"].casefold()) for row in old}
    kept = []
    for row in proposed[:12]:
        value = row["value"]
        same = (row["label"].casefold(), value.casefold()) in previous
        words = [word for word in re.findall(r"[a-z0-9]{3,}", value.casefold())]
        said = same or (not words) or sum(word in spoken for word in words) / len(words) >= 0.6
        if said:
            kept.append(row)
    return kept or old


def handle_website_brief_message(
    account,
    from_phone: str,
    text: str,
    message_type: str = "text",
    contact_name: str | None = None,
    incoming_metadata: dict | None = None,
) -> dict | None:
    """Reply when this phone belongs to a website lead we already texted.

    Returns None when the sales bot should leave the message alone.
    """
    from backend.bot.storage import get_conversation_for_contact

    if account is None:
        return None
    try:
        lead = _lead_for_phone(account.id, from_phone)
    except Exception as exc:
        print(f"WEBSITE BRIEF lookup failed: {type(exc).__name__}", flush=True)
        return None
    if not lead:
        return None

    conversation = get_conversation_for_contact(account.id, from_phone)
    if conversation and conversation.bot_paused:
        return None

    phone = customer_phone(lead) or _digits(from_phone)
    label = ((incoming_metadata or {}).get("reply_title") or text or "").strip()
    preview = label or text or "Message"
    _record(account, phone, preview, "incoming", message_type, incoming_metadata)
    stage = ((lead.get("whatsapp") or {}).get("stage") or "awaiting_reply")
    action = decide_action(stage, label or text, message_type)
    reply = ""

    try:
        reply = _act(lead, action, label or text, message_type, incoming_metadata)
    except Exception as exc:
        print(f"WEBSITE BRIEF turn failed: {type(exc).__name__}", flush=True)
        reply = "I'm sorry, I couldn't save that just now.\nCould you please send it once more?"

    if reply:
        try:
            sent = _deliver(account, phone, reply)
        except Exception as exc:
            print(f"WEBSITE BRIEF send failed: {type(exc).__name__}", flush=True)
            sent = reply if isinstance(reply, str) else (reply.get("text") or "")
        current = (_leads().find_one({"id": lead["id"]}) or {}).get("whatsapp", {}).get("stage") or stage
        _remember(lead["id"], "user", preview, current)
        _remember(lead["id"], "assistant", sent, current)
    _save_fields(lead["id"], {"whatsapp.last_handled_at": _now()})
    return {
        "mode": "website_brief",
        "from_phone": from_phone,
        "lead_id": lead.get("id"),
        "action": action.get("kind"),
    }


def _act(lead: dict, action: dict, text: str, message_type: str, metadata: dict | None) -> str:
    kind = action.get("kind")
    stage = ((lead.get("whatsapp") or {}).get("stage") or "awaiting_reply")
    fresh = dict(lead)

    if kind == "ask_link":
        saved_site = (_about(lead).get("website_url") or "").strip()
        if saved_site:
            return _speak(
                lead["id"], text,
                f"They mentioned a website again. We already saved {saved_site}. Do not ask for the link again. Continue with what is still missing.",
                f"Thank you, I already have the website: {saved_site}. I'll use that.",
            )
        _save_fields(lead["id"], {"whatsapp.stage": "ask_link"})
        return _speak(
            lead["id"], text,
            "They have a website, and we do not have the link yet. Ask them to paste it. Give a short example.",
            "That's perfect. Please paste the website link here, for example jainpainclinic.com.",
        )

    if kind == "ask_google":
        _save_fields(lead["id"], {"whatsapp.stage": "ask_google"})
        return _speak(
            lead["id"], text,
            "They want to use their Google listing. Please ask for the name people see on Google.",
            "Sure. Please type the business name as it appears on Google.",
        )

    if kind == "ask_voice":
        _save_fields(lead["id"], {"whatsapp.stage": "ask_voice"})
        return _speak(
            lead["id"], text,
            "They would rather tell us in their own words. Please invite a voice note or a few lines.",
            "Of course. You can send a voice note, or type a few lines about the business.",
        )

    if kind == "open":
        need = next_need(lead)
        if need == "confirm" and has_source(lead) and not fact_rows(lead):
            about = _about(lead)
            source = about.get("source") or ("website" if about.get("website_url") else "google" if about.get("listing_name") else "voice")
            return _apply_source(
                fresh,
                source,
                website_url=about.get("website_url") or "",
                listing_name=about.get("listing_name") or "",
                transcript=about.get("transcript") or "",
            )
        stage_name = need if need in {"source", "confirm", "resources", "design", "done"} else "source"
        _save_fields(lead["id"], {"whatsapp.stage": stage_name, "whatsapp.case": classify_case(lead)})
        return opening_text(lead)

    if kind == "website":
        found = _apply_source(fresh, "website", website_url=action.get("url") or "")
        return _speak(lead["id"], text, "We just read their website with the same fact finder the payment page uses. Show those facts and ask them to check.", found)

    if kind == "google":
        found = _apply_source(fresh, "google", listing_name=action.get("name") or text)
        return _speak(lead["id"], text, "We just looked up their Google name with the same fact finder the payment page uses. Show those facts and ask them to check.", found)

    if kind in {"voice", "voice_text"}:
        transcript = text
        if kind == "voice":
            data, mime, _name = _media_bytes(metadata)
            transcript = _transcribe(data, mime) or ""
            if not transcript:
                return _speak(
                    lead["id"], text,
                    "Their voice note could not be heard. Please ask them to type it or send it again.",
                    "I'm sorry, I couldn't hear that clearly. Could you please type it, or send the voice note again?",
                )
        found = _apply_source(fresh, "voice", transcript=transcript)
        return _speak(lead["id"], transcript, "We just read their own words with the same fact finder the payment page uses. Show those facts and ask them to check.", found)

    if kind == "confirm":
        saved = _confirm(fresh)
        return _speak(
            lead["id"], text,
            "They confirmed the facts. The backend has saved them. Now ask for pictures the website needs: a logo, photos of the place or the work, and a short clip. Explain why. Say skip is fine.",
            saved,
        )

    if kind == "file":
        data, mime, name = _media_bytes(metadata)
        if not data:
            return "I'm sorry, I couldn't open that file. Could you please send it again?"
        stored = _store_file(fresh, name, mime, data)
        _push_resource(lead["id"], stored)
        return _speak(
            lead["id"], text,
            "We saved the file they sent. Please thank them and say they can send another, or reply skip.",
            "Thank you, I've got that. Please send another if you have one. When you're done, just reply skip.",
        )

    if kind == "skip":
        _save_fields(lead["id"], {
            "last_step": "resources",
            "status": "resources",
            "whatsapp.resources_done": True,
            "whatsapp.stage": "design",
        })
        return _speak(
            lead["id"], text,
            "They have no files. Please ask for a website whose look they like, and a short note.",
            "No problem at all. If there's a website whose look you like, please share the link. A short note on what you like is helpful too.",
        )

    if kind in {"design", "design_note"}:
        url = action.get("url") or ""
        note = action.get("note") or (text if kind == "design_note" else "")
        current = _design(lead)
        url = url or (current.get("reference_url") or "")
        note = note or (current.get("notes") or "")
        if not url and not note:
            return _speak(
                lead["id"], text,
                "We still need a design reference. Please ask for a website whose look they like.",
                "Whenever you're ready, please share a website whose look you like. A short note is welcome too.",
            )
        done = _finish_design(lead["id"], url, note)
        return _speak(lead["id"], text, "We saved the design note and started the website. Please tell them we'll message when the design is ready.", done)

    modeled = _model_reply(lead, text, stage)
    if stage in {"confirm", "done"} and modeled and modeled.get("facts"):
        edited = _accepted_edit(fact_rows(lead), modeled["facts"], text)
        if edited != fact_rows(lead):
            _save_fields(lead["id"], {
                "confirmed": edited,
                "extracted": edited,
                "whatsapp.stage": stage,
            })
            return modeled.get("reply") or _show_facts(edited)
    if modeled and modeled.get("reply"):
        return modeled["reply"]
    if stage == "awaiting_reply":
        return opening_text(lead)
    if stage == "confirm":
        return "Please tell me what to change. For example, the city is Jaipur."
    if stage == "resources":
        return "If you have a logo, a photo, or a short clip, please send it here. If not, just reply skip."
    if stage == "design":
        return "Please share a website whose look you like, and a short note if you'd like."
    return "Please tell me what you'd like me to change, and I'll update it."


def accept_workify_lead(name: str, email: str, phone: str, country_code: str, current_website: str = "") -> dict:
    """Store the Workify contact and send website_brief_start immediately."""
    national = _digits(phone).lstrip("0")
    country = _digits(country_code)
    lead = {
        "contact": {"name": name, "email": email, "phone": national, "country_code": country},
        "about": {},
    }
    whatsapp_phone = customer_phone(lead)
    if len(whatsapp_phone) < 8:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="phone is too short.")
    site = (current_website or "").strip()
    about = {"website_url": site, "source": "website"} if site else {}
    existing = None
    for variant in phone_variants(whatsapp_phone):
        existing = _leads().find_one({"whatsapp.phone": variant}) or _leads().find_one({"contact.phone": variant})
        if existing:
            break
    now = _now()
    if existing and (existing.get("whatsapp") or {}).get("template_sent_at"):
        _save_fields(existing["id"], {
            "contact.name": name,
            "contact.email": email,
            "contact.phone": national,
            "contact.country_code": country,
            "about.website_url": site,
            "about.source": "website" if site else "",
        })
        return {
            "id": existing["id"],
            "created_at": existing.get("created_at"),
            "template_sent": True,
            "already_exists": True,
        }
    doc = existing or {
        "id": f"wlead:{uuid.uuid4().hex[:10]}",
        "created_at": now,
        "extracted": [],
        "confirmed": [],
        "resources": [],
        "design": {},
        "last_step": "paid",
        "status": "paid",
        "source": "workify",
        "whatsapp": {},
    }
    doc["contact"] = {"name": name, "email": email, "phone": national, "country_code": country}
    doc["about"] = about
    doc["updated_at"] = now
    _leads().replace_one({"id": doc["id"]}, doc, upsert=True)
    result = send_due_template()
    saved = _leads().find_one({"id": doc["id"]}) or doc
    sent = (saved.get("whatsapp") or {}).get("status") == "sent" or result.get("status") == "sent"
    body = {
        "id": doc["id"],
        "created_at": saved.get("created_at") or now,
        "template_sent": sent,
        "already_exists": existing is not None,
    }
    error = (saved.get("whatsapp") or {}).get("error")
    if error and not sent:
        body["template_error"] = error
    return body


def drain_website_replies() -> int:
    """Answer website-lead messages the live server stored but did not handle."""
    from backend.bot.database import db

    _client, account = _sales_account()
    if not account:
        return 0
    sent = 0
    for lead in _leads().find({"whatsapp.template_sent_at": {"$exists": True}, "whatsapp.phone": {"$ne": None}}):
        phone = (lead.get("whatsapp") or {}).get("phone")
        if not phone:
            continue
        cursor = (lead.get("whatsapp") or {}).get("last_handled_at")
        if cursor is None:
            last_out = db.messages.find_one(
                {"whatsapp_account_id": account.id, "contact_phone": phone, "direction": "outgoing"},
                sort=[("created_at", -1)],
            )
            cursor = last_out.get("created_at") if last_out else None
        query: dict[str, Any] = {
            "whatsapp_account_id": account.id,
            "contact_phone": phone,
            "direction": "incoming",
        }
        if cursor is not None:
            query["created_at"] = {"$gt": cursor}
        pending = list(db.messages.find(query).sort("created_at", 1))
        for message in pending:
            current = _leads().find_one({"id": lead["id"]}) or lead
            text = message.get("text") or ""
            message_type = message.get("message_type") or "text"
            stage = ((current.get("whatsapp") or {}).get("stage") or "awaiting_reply")
            action = decide_action(stage, text, message_type)
            try:
                reply = _act(current, action, text, message_type, message.get("metadata"))
            except Exception as exc:
                print(f"WEBSITE BRIEF turn failed: {type(exc).__name__}", flush=True)
                reply = "I'm sorry, I couldn't save that just now. Could you please send it once more?"
            if reply:
                try:
                    _deliver(account, phone, reply)
                    sent += 1
                except Exception as exc:
                    print(f"WEBSITE BRIEF send failed: {type(exc).__name__}", flush=True)
            _leads().update_one(
                {"id": lead["id"]},
                {"$set": {"whatsapp.last_handled_at": message.get("created_at"), "updated_at": _now()}},
            )
    return sent


def drain_website_briefs() -> None:
    result = send_due_template()
    if result.get("status") not in {None, "idle"}:
        print(f"WEBSITE BRIEF {result.get('status')}", flush=True)
    try:
        replied = drain_website_replies()
    except Exception as exc:
        print(f"WEBSITE BRIEF reply scan failed: {type(exc).__name__}", flush=True)
        return
    if replied:
        print(f"WEBSITE BRIEF replied {replied}", flush=True)
