"""WhatsApp follow-up for a website lead.

Workify calls POST /plug/website.lead.create. This stores the lead and sends
the approved template website_brief_start from the Plug-sales number in that
same request. There is no wait. A reply from that phone starts onboarding:
learn the business from a website, Google name, or their own words, read it
with the fact finder, then confirm, start the build, apply at most one round of
customer changes, and share the preview.
WhatsApp is the current channel only.

Three cases:
  fresh    — they paid and left. Ask how we can learn about them.
  partial  — they stopped in the middle. Say what we already have, then ask
             for the next missing piece.
  complete — the website form is finished. Tell them which details we used.
"""

from __future__ import annotations

import json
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
ONBOARDING_MODEL = "gpt-5.6-luna"
HISTORY_TURNS = 500
TOOL_ROUNDS = 8
HANDOFF_FOLLOWUPS = 0
HANDOFF_TEXT = "I am sending this to a Plug team member. They will contact you soon."
BUILD_STARTED_TEXT = "We've *started building* the website. I will share the preview link as soon as it is ready."
BUILD_RUNNING_TEXT = "The website is still building. I will share the preview link as soon as it is ready."
CHANGE_NOTED_TEXT = "Okay, we will make this change. I will share the preview link once it is ready."
CHANGES_CLOSED_TEXT = (
    "The preview already includes the changes you asked for. "
    "I am sending this to a Plug team member for any further changes. They will contact you soon."
)
_ACK_WORDS = {
    "ok", "okay", "k", "yes", "yep", "yeah", "sure", "fine", "thanks", "thank", "you", "great", "good",
    "perfect", "nice", "cool", "done", "noted", "👍", "🙏", "haan", "han", "ji", "theek", "hai", "waiting", "wait",
}
BUILD_FAILED_TEXT = (
    "The website build hit a problem, so I cannot share a preview link yet. "
    "I am sending this to a Plug team member. They will contact you soon."
)
HANDOFF_FOLLOWUP_TEXT = HANDOFF_TEXT
OUT_OF_SCOPE_TEXT = (
    "This website is out of scope. It needs login, a cart, or checkout, which this static website does not include. "
    "I am sending this to a Plug team member. They will contact you soon."
)
STUCK_TURNS = 2
_HUMAN_REQUEST = re.compile(
    r"\b("
    r"talk to (a |an )?(human|person|someone|agent)|"
    r"speak (to|with) (a |an )?(human|person|someone|agent)|"
    r"human agent|real person|customer care|"
    r"connect me (to|with)|"
    r"i (need|want) (a |to talk to a )?(human|person|agent)|"
    r"plug agent"
    r")\b",
    re.I,
)
_COMMERCE_REQUEST = re.compile(
    r"\b("
    r"e-?commerce|online store|online shop|shopping cart|add to cart|"
    r"checkout page|payment gateway|login page|customer login"
    r")\b",
    re.I,
)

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
    if (about.get("website_url") or "").strip() or (about.get("transcript") or "").strip():
        return True
    listing = (about.get("listing_name") or "").strip()
    lookup = ((lead.get("whatsapp") or {}).get("last_lookup") or {})
    return bool(listing and (fact_rows(lead) or lookup.get("loaded")))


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
    return bool((design.get("reference_url") or "").strip() or design.get("skipped"))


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
    if not has_source(lead):
        return "source"
    if not (lead.get("confirmed") or []):
        return "confirm"
    build = lead.get("build") or {}
    status = str(build.get("status") or "")
    if status == "preview_ready" and build.get("preview_url"):
        return "preview"
    if status == "building":
        return "building"
    return "build"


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


SOURCE_TEXT = (
    "To write your website content, we need some information about your business.\n\n"
    "Please choose one of these 3 ways:\n\n"
    "1. Website\n"
    "Send your website name.\n\n"
    "2. Google Business\n"
    "Send the name of your Google Business.\n\n"
    "3. I'll tell you\n"
    "Describe your business in your own words."
)
SOURCE_BUTTONS = [
    {"id": "website", "title": "Website"},
    {"id": "google", "title": "Google Business"},
    {"id": "words", "title": "I'll tell you"},
]
YES_BUTTONS = [{"id": "yes", "title": "Yes"}]
SKIP_BUTTONS = [{"id": "skip", "title": "Skip"}]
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
    elif need in {"build", "building"}:
        ask = "We have started building your website. I will share the preview link as soon as it is ready."
    elif need == "preview":
        url = str((lead.get("build") or {}).get("preview_url") or "")
        ask = preview_ready_text(lead, url) if url else "Your website preview is ready."
    else:
        ask = "We've started your website.\nWe'll message you when the preview is ready."
    return f"{head}\n{ask}"


def _folded(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().casefold())


def _is_yes(text: str) -> bool:
    folded = _folded(text).strip(" .!")
    if folded in _YES:
        return True
    first = folded.split(" ", 1)[0]
    return first in {"yes", "yep", "yeah", "ok", "okay", "haan", "han"}


def _greeting_name(lead: dict) -> str:
    raw = str(((lead.get("contact") or {}).get("name") or "")).strip()
    if not raw:
        for row in fact_rows(lead):
            if row["label"].casefold() in {"name", "doctor", "doctor name"}:
                raw = row["value"]
                break
    raw = raw.split(",")[0].strip()
    parts = [part for part in raw.replace(".", " ").split() if part]
    if not parts:
        return ""
    if parts[0].casefold() in {"dr", "doctor"}:
        given = parts[1].title() if len(parts) > 1 else ""
        return f"Dr {given}".strip()
    return parts[0].title()


def _healthcare_lead(lead: dict) -> bool:
    blob = " ".join(
        [
            str((_about(lead).get("listing_name") or "")),
            str((_about(lead).get("website_url") or "")),
            str(((lead.get("contact") or {}).get("name") or "")),
            " ".join(row["value"] for row in fact_rows(lead)),
        ]
    ).casefold()
    return any(token in blob for token in ("clinic", "doctor", "dr ", "hospital", "dental", "mbbs", "patient", "treatment"))


def build_started_text(lead: dict) -> str:
    images = [
        item for item in (((lead.get("whatsapp") or {}).get("last_lookup") or {}).get("images") or [])
        if isinstance(item, dict)
    ]
    if images or (_about(lead).get("website_url") or "").strip():
        photos = "We'll use the logo and photos already on your website."
    elif (_about(lead).get("listing_name") or "").strip():
        photos = "We'll use the logo and photos already on your Google listing."
    else:
        photos = "We'll use suitable photos for the website."
    if _healthcare_lead(lead):
        design = "We'll keep the design modern, calm, and healthcare-focused."
        confirmed = "Great, the clinic details are confirmed."
    else:
        design = "We'll keep the design modern and calm."
        confirmed = "Great, the details are confirmed."
    return (
        f"{confirmed}\n"
        f"We have started building your website. {photos} {design}\n"
        "If you want to give additional images or suggest some change then please let us know."
    )


def preview_ready_text(lead: dict, url: str) -> str:
    name = _greeting_name(lead)
    hello = f"Hi {name}," if name else "Hi,"
    link = (url or "").strip()
    return (
        f"{hello}\n\n"
        f"Your website preview is ready at: {link}\n\n"
        "We will start SEO-GEO agents soon. If you want to connect it with your domain, "
        "please let us know a convenient time when we can do the setup and make it live."
    )


def _plain_ack(text: str) -> bool:
    """A reply that only agrees, such as ok, thanks, or a thumbs up."""
    words = re.findall(r"[\w👍🙏]+", _folded(text))
    return bool(words) and all(word in _ACK_WORDS for word in words)


def _agreed(text: str) -> bool:
    folded = _folded(text).strip(" .!")
    if _is_yes(text):
        return True
    phrases = (
        "looks good", "looks right", "go ahead", "please continue", "build it",
        "sounds good", "that works", "do it", "start the preview", "make it",
    )
    return any(phrase in folded for phrase in phrases)


def _is_skip(text: str) -> bool:
    folded = _folded(text)
    return folded in _SKIP or folded.startswith("skip")


def _tapped_skip(text: str) -> bool:
    return _folded(text) in {"skip", "skip photos", "skip design"}


def _step_buttons(lead: dict) -> list[dict[str, str]]:
    if (lead.get("whatsapp") or {}).get("wants_human"):
        return []
    need = next_need(lead)
    if need == "confirm" and fact_rows(lead):
        return YES_BUTTONS
    return []


def _with_step_buttons(lead: dict, reply: str | dict) -> str | dict:
    if isinstance(reply, dict):
        text = str(reply.get("text") or "")
        buttons = reply.get("buttons") or _step_buttons(lead)
    else:
        text = str(reply or "")
        buttons = _step_buttons(lead)
    if not buttons or len(text) > 1024:
        return text if not isinstance(reply, dict) else reply
    return {"text": text, "buttons": buttons}


_BARE_TLDS = {
    "com", "in", "org", "net", "co", "io", "ai", "app", "dev", "info", "biz",
    "me", "health", "clinic", "hospital", "care", "uk", "us", "au", "edu",
}


def _first_url(text: str) -> str:
    match = re.search(r"https?://[^\s]+", text or "", re.I)
    if match:
        return match.group(0).rstrip(".,)")
    bare = re.search(r"\b(?:www\.)?[a-z0-9][-a-z0-9]*(?:\.[a-z0-9][-a-z0-9]*)+(?:/[^\s]*)?", text or "", re.I)
    if not bare:
        return ""
    url = bare.group(0).rstrip(".,)")
    host = url.split("/", 1)[0].lower()
    tld = host.rsplit(".", 1)[-1]
    if tld not in _BARE_TLDS and not host.startswith("www."):
        return ""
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
        "whatsapp.history": [{"role": "assistant", "content": text}],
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


def _whatsapp_text(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"*\1*", text or "")


def _deliver(account, phone: str, reply: str | dict) -> str:
    from backend.bot.whatsapp_service import send_whatsapp_button_message, send_whatsapp_text_message

    if isinstance(reply, dict):
        text = _whatsapp_text(reply.get("text") or "")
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
        text = _whatsapp_text(reply)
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
            "$push": {"whatsapp.history": {"$each": [{"role": role, "content": content[:8000]}], "$slice": -HISTORY_TURNS}},
            "$set": {"whatsapp.stage": stage, "updated_at": _now()},
        },
    )


def _run_async(factory):
    """Run a coroutine from the WhatsApp webhook, which already has an event loop."""
    import asyncio
    import concurrent.futures

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(factory())
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(factory())).result()


def _fact_rows_from_body(data: dict) -> list[dict[str, str]]:
    rows = []
    for row in data.get("facts") or []:
        if isinstance(row, dict) and row.get("label") and row.get("value"):
            rows.append({"label": str(row["label"]).strip(), "value": str(row["value"]).strip()})
    return rows


def _read_source(source: str, **payload) -> dict[str, Any] | None:
    """Read the website, Google listing, or voice note with the fact finder."""
    from backend.bot.website_facts import extract_facts

    def read():
        return extract_facts({
            "source": source,
            "website": payload.get("website") or "",
            "listing": payload.get("listing") or "",
            "transcript": payload.get("transcript") or "",
            "include_page": True,
        })

    data = _run_async(read)
    return data if isinstance(data, dict) else None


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


def _extract_facts(source: str, **payload) -> tuple[list[dict[str, str]], str, str]:
    # The payment page calls extract_facts on the Workify server. That route is
    # not on the live server yet, so use the same function from the checkout.
    if not (os.getenv("WORKIFY_API_URL") or "").strip():
        try:
            local = _read_source(source, **payload)
        except Exception as exc:
            print(f"WEBSITE BRIEF local facts failed: {type(exc).__name__}", flush=True)
            local = None
        if local is not None:
            return _fact_rows_from_body(local), str(local.get("text") or ""), str(local.get("note") or "")
    rows = _extract_facts_http(source, **payload)
    return rows, "", ""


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
    return "\n".join(f"{row['label']}: {row['value']}" for row in rows[:12])


def _page_signals(page_text: str) -> dict[str, bool]:
    folded = (page_text or "").casefold()
    return {
        "login_or_account": bool(re.search(r"\b(log ?in|sign ?in|sign ?up|my account|register)\b", folded)),
        "cart_checkout_or_payment": bool(re.search(
            r"\b(cart|checkout|add to cart|buy now|pay now|online payment|payment gateway)\b",
            folded,
        )),
        "commerce_site": bool(re.search(
            r"\b(e-?commerce|online store|online shop|shopping cart|shopify|woocommerce)\b",
            folded,
        )),
    }


def _signals_out_of_scope(signals: dict | None) -> bool:
    signals = signals or {}
    return bool(
        signals.get("login_or_account")
        or signals.get("cart_checkout_or_payment")
        or signals.get("commerce_site")
    )


def _asks_for_human(text: str) -> bool:
    return bool(_HUMAN_REQUEST.search(text or ""))


def _asks_for_commerce(text: str) -> bool:
    return bool(_COMMERCE_REQUEST.search(text or ""))


def _out_of_scope(lead: dict) -> bool:
    lookup = (lead.get("whatsapp") or {}).get("last_lookup") or {}
    if lookup.get("ambiguous"):
        return False
    if _signals_out_of_scope(lookup.get("signals") or {}):
        return True
    about = _about(lead)
    blob = " ".join([
        about.get("transcript") or "",
        lookup.get("page_excerpt") or "",
        lookup.get("tried") or "",
    ])
    return _asks_for_commerce(blob)


def _their_site_is_known(lead: dict) -> bool:
    if lead.get("confirmed"):
        return True
    about = _about(lead)
    lookup = (lead.get("whatsapp") or {}).get("last_lookup") or {}
    if not lookup.get("loaded") or lookup.get("ambiguous"):
        return False
    return (about.get("source") or "") in {"website", "words", "voice"}


def _force_handoff(lead: dict, reason: str) -> None:
    _save_fields(lead["id"], {
        "whatsapp.wants_human": True,
        "whatsapp.handoff_reason": reason[:500],
        "whatsapp.stage": "handoff",
    })


def _website_attempt(text: str) -> dict[str, Any]:
    """Open the website name the model passed. A bare name is tried as that name plus .com."""
    from backend.bot.website_facts import _public_host

    raw = (text or "").strip()
    url = _first_url(raw)
    if url:
        host = (urlparse(url).hostname or "").lower()
        return {"name": host, "url": url, "loaded": bool(host) and _public_host(host)}
    token = _folded(raw)
    if " " in token and len(token.split()) <= 3:
        token = token.replace(" ", "")
    if not re.fullmatch(r"[a-z0-9-]{3,}", token):
        return {}
    host = token + ".com"
    return {"name": token, "url": "https://" + host, "loaded": _public_host(host)}


def _website_name(text: str) -> str:
    raw = (text or "").strip()
    url = _first_url(raw)
    host = (urlparse(url).hostname or "") if url else _folded(raw)
    if not url and " " in host and len(host.split()) <= 3:
        host = host.replace(" ", "")
    host = host.lower().removeprefix("www.")
    if "." in host:
        host = host.split(".")[0]
    return host if re.fullmatch(r"[a-z0-9-]{3,}", host) else ""


def _site_host(url: str) -> str:
    host = (urlparse(url if "://" in (url or "") else f"https://{url}").hostname or "").lower()
    return host.removeprefix("www.")


def _same_site(left: str, right: str) -> bool:
    return bool(left and right and _site_host(left) == _site_host(right))


def _resolve_website(text: str) -> str:
    attempt = _website_attempt(text)
    if attempt.get("loaded"):
        return str(attempt.get("url") or "")
    return _find_website(text)


def _on_design_step(lead: dict) -> bool:
    return has_source(lead) and resources_done(lead) and not has_design(lead) and not (lead.get("build") or {}).get("brief")


def _search_urls(query: str) -> list[str]:
    from backend.bot.website_facts import public_search

    _snippets, urls, _blocked = public_search(query, limit=8)
    return urls


def _host_score(token: str, host: str) -> float:
    from difflib import SequenceMatcher

    label = host.lower().removeprefix("www.").split(".")[0].replace("-", "")
    compact = token.replace("-", "")
    if not compact or not label:
        return 0.0
    if compact in label:
        return 1.0
    return SequenceMatcher(None, compact, label).ratio()


def _find_website(name: str) -> str:
    token = _website_name(name)
    if not token:
        return ""
    urls: list[str] = []
    for query in (token + " official website", token):
        try:
            urls.extend(_search_urls(query))
        except Exception as exc:
            print(f"WEBSITE BRIEF search failed: {type(exc).__name__}", flush=True)
    best = ""
    best_score = 0.0
    seen = set()
    for url in urls:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if not host or host in seen:
            continue
        seen.add(host)
        score = _host_score(token, host)
        if score > best_score:
            best_score = score
            best = host
    if best and best_score >= 0.86:
        from backend.bot.website_facts import _public_host

        if _public_host(best):
            return "https://" + best
    return ""


def _history(lead: dict) -> list[dict]:
    rows = []
    for turn in (lead.get("whatsapp") or {}).get("history") or []:
        role = turn.get("role")
        content = str(turn.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            rows.append({"role": role, "content": content})
    return rows


def _lead_state(lead: dict) -> dict[str, Any]:
    about = _about(lead)
    design = _design(lead)
    whatsapp = lead.get("whatsapp") or {}
    resources = []
    for item in lead.get("resources") or []:
        if isinstance(item, dict):
            resources.append({
                "kind": item.get("kind") or "",
                "filename": item.get("filename") or "",
            })
    return {
        "customer": {
            "name": ((lead.get("contact") or {}).get("name") or "").strip(),
            "phone": ((lead.get("contact") or {}).get("phone") or "").strip(),
            "email": ((lead.get("contact") or {}).get("email") or "").strip(),
        },
        "source": {
            "kind": about.get("source") or "",
            "choice": whatsapp.get("source_choice") or "",
            "website_url": about.get("website_url") or "",
            "website_confirmed": bool(whatsapp.get("website_confirmed")),
            "listing_name": about.get("listing_name") or "",
            "transcript": (about.get("transcript") or "")[:2000],
        },
        "facts": fact_rows(lead),
        "confirmed": bool(lead.get("confirmed")),
        "files": resources,
        "files_done": resources_done(lead),
        "pending_changes": list((lead.get("build") or {}).get("pending_changes") or []),
        "revision_done": bool((lead.get("build") or {}).get("revision_done")),
        "source_images": {
            "count": len([
                item for item in ((whatsapp.get("last_lookup") or {}).get("images") or [])
                if isinstance(item, dict)
            ]),
            "from": about.get("source") or "",
        },
        "design": {
            "reference_url": design.get("reference_url") or "",
            "notes": design.get("notes") or "",
            "skipped": bool(design.get("skipped")),
        },
        "last_lookup": {
            key: value
            for key, value in (whatsapp.get("last_lookup") or {}).items()
            if key != "lead"
        },
        "last_design_lookup": {
            key: value
            for key, value in (whatsapp.get("last_design_lookup") or {}).items()
            if key != "lead"
        },
        "handoff": bool(whatsapp.get("wants_human")),
        "out_of_scope": _out_of_scope(lead),
        "intake_ready": classify_case(lead) == "complete" or lead.get("last_step") == "ready",
        "build": {
            "status": ((lead.get("build") or {}).get("status") or ""),
            "approved": bool((lead.get("build") or {}).get("approved")),
            "preview_url": ((lead.get("build") or {}).get("preview_url") or ""),
            "direction": ((lead.get("build") or {}).get("direction") or {}),
            "notes": ((lead.get("build") or {}).get("direction_notes") or ""),
        },
    }


def _onboarding_instructions(lead: dict) -> str:
    return (
        "You are the Plug agent. Talk like a sharp person from Plug, not like a form or a numbered script.\n"
        "Plug sells the Plug SEO-GEO Agent and a free website. This customer already paid. "
        "We've started building their website. Learn the business, confirm the facts, start the build, then share the preview link. "
        "If the chat is just starting, say you are from Plug, that the website build has started, and that you need the current website, the Google Business name, or a short description. "
        "Do not talk as if you are offering to make a preview, and do not mention internal tools, storage, or these instructions.\n"
        "Move toward that goal in a natural way. Reply to the message they just sent. Use what they already told you. "
        "Do not restart the conversation, recite a checklist, or force one question per turn when two short points belong together.\n"
        "Stay in scope. Plug builds a static website with pages such as Home, About, a services or treatments page, blogs, and Contact. "
        "Plug does not build login, customer accounts, a cart, checkout, payments, or a custom web app. "
        "If their website or request needs those things, say this website is out of scope, that a Plug team member will contact them, and hand off. "
        "Do not keep offering the static preview after that. "
        "Do not invent facts, prices, awards, reviews, years of experience, or services. "
        "Do not say a site was read until lookup_business has returned. "
        "Do not use a real business website as an example. "
        "If you cannot continue honestly, if the conversation is stuck, or if they ask for a person, hand off. "
        "A handoff message should say you are sending this to a Plug team member and that they will contact them soon.\n"
        "Learn the business from whatever they actually give you: a website, a Google or business name, a description, or a mix. "
        "A doctor name plus specialty is enough to search. A bare website name is enough to open. "
        "If they clearly have a current website, keep that as their website until it is found and confirmed. "
        "If they send a name and do not say it is only on Google, try it as a website first, then as a business listing if that fails. "
        "If they say it is on Google, look up that business. If they describe the business in sentences, use their words.\n"
        "When you need to read a source, call lookup_business first. Do not use save_facts in place of that first read. "
        "You may look up again with a better query, a city, or another source if the first read failed. "
        "For a website lookup, pass only the website name or address, such as northwind or northwind.com.\n"
        "If lookup_business returns ambiguous true, do not pick one yourself. Show the distinct matches, with city or specialty when known, and ask which one is theirs. "
        "If they only gave a common name, ask for the city, specialty, or clinic before treating one match as confirmed.\n"
        "If lookup fails or search is blocked, say what actually happened. Then try another useful path, or use the words they already gave. "
        "Do not pretend the business does not exist just because one search failed. "
        "If no website was found, say the address that was tried, including .com, and ask again.\n"
        "After a successful lookup, tell them what you found in your own words and ask them to check it. "
        "If the found address may not be theirs, ask that first. "
        "Show only facts that are actually in the lookup or that they gave you. "
        "If the page is not this customer's own business, say so and ask again. "
        "If the website belongs to a famous organization they are unlikely to own, ask whether they are sure before using it. "
        "If out_of_scope is true, or the site has login, a cart, checkout, or payments, say this website is out of scope, that a Plug team member will contact them, and hand off. "
        "If a Google search found that site and they have not confirmed it is theirs, ask that first.\n"
        "If they correct something, save the full corrected fact. When they agree the details are right, call confirm_facts.\n"
        "After the facts are confirmed, start the build immediately. Do not ask them to skip, continue, or approve a design. "
        "Say the details are confirmed, that building has started, that we will use the logo and photos already on their website or listing when we have them, "
        "and that we will keep the design modern and calm. Invite extra images or a suggested change, and do not wait for an answer.\n"
        "If they send files, call save_file. If they suggest a change, call note_change. "
        "A reply such as ok, thanks, or silence is not a change. Keep building.\n"
        "There is at most one revision. Collect every suggestion into that one revision. Do not start a second first build. "
        "If the one revision is already done and they ask for more changes, hand off.\n"
        "The chat stays open while the website builds. If they message during the build, answer them. "
        "Do not say the preview is ready until a preview URL is actually saved. Then share that exact URL, with their name, and say we will start SEO-GEO agents soon. "
        "If they want the domain connected, ask for a convenient time to set it up and make it live.\n"
        "A hosting address such as vercel.app is not the public preview name. Never turn the host name into the preview link.\n"
        "If the customer says the preview link does not open, call get_build_status before you answer. "
        "Send the saved preview URL again. Do not say the problem is on their side, and do not hand off, only because they could not open it.\n"
        "Suggestions can change look or emphasis. They cannot turn the site into a shop, a login product, or a random layout.\n"
        "Write like a person: short, warm, plain. Do not copy stock lines.\n"
        "For bold, put one asterisk on each side, like *drvikrambaruakaushik.com*. Do not use two asterisks. "
        "Do not wrap a preview URL in asterisks.\n"
        "When you name a website that was tried or found, write the address with .com.\n"
        "Handle confusion, anger, jokes, corrections, and messages that are off topic, then return to the website.\n"
        "If they ask what you need, tell them.\n"
        "Keep the conversation moving. You may ask again once if the same point is stuck. "
        "If it is still stuck after that, say you are sending this to a Plug team member and that they will contact them soon. Then hand off.\n"
        "Tools: lookup_business, save_facts, confirm_facts, save_file, note_change, start_build, get_build_status, handoff_human.\n"
        "Do not say a brief was compiled, a direction was saved, or a preview is ready until that tool has returned.\n"
        "Call a tool when something must be read or saved. After the tool result, write the customer reply yourself.\n"
        "Saved lead state:\n"
        + json.dumps(_lead_state(lead), ensure_ascii=False)
    )


def _onboarding_tools() -> list[dict[str, Any]]:
    fact_item = {
        "type": "object",
        "properties": {
            "label": {"type": "string"},
            "value": {"type": "string"},
        },
        "required": ["label", "value"],
        "additionalProperties": False,
    }
    return [
        {
            "type": "function",
            "name": "lookup_business",
            "description": "Read the customer's business from a website, a Google name, or their own words. Call this before showing any business facts. Returns what was opened and what was found.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The website name, Google Business name, or their own words. For a website, pass only the name or address."},
                    "source": {"type": "string", "description": "website, google, or words."},
                },
                "required": ["query", "source"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "save_facts",
            "description": "Save facts the customer stated or corrected after the first lookup has already been shown.",
            "parameters": {
                "type": "object",
                "properties": {"facts": {"type": "array", "items": fact_item}},
                "required": ["facts"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "confirm_facts",
            "description": "Save the shown facts as confirmed after the customer agrees.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "type": "function",
            "name": "save_file",
            "description": "Record that the customer sent an extra logo, photo, or clip.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "type": "function",
            "name": "note_change",
            "description": "Save a customer suggestion or extra image request for the one website revision.",
            "parameters": {
                "type": "object",
                "properties": {"notes": {"type": "string"}},
                "required": ["notes"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "start_build",
            "description": "Start the first static preview in the background after the facts are confirmed. Returns immediately while the build runs.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "type": "function",
            "name": "get_build_status",
            "description": "Return whether the preview is building, ready, or failed.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "type": "function",
            "name": "handoff_human",
            "description": "Hand the chat to a person.",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "additionalProperties": False,
            },
        },
    ]


def _openai_key() -> str:
    from pathlib import Path

    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return key


def _luna_create(**kwargs):
    from openai import OpenAI

    client = OpenAI(api_key=_openai_key(), timeout=90)
    return client.responses.create(model=ONBOARDING_MODEL, **kwargs)


def _response_text(response) -> str:
    text = str(getattr(response, "output_text", "") or "").strip()
    if text:
        return text
    parts = []
    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", "") != "message":
            continue
        for block in getattr(item, "content", None) or []:
            value = getattr(block, "text", None) or (block.get("text") if isinstance(block, dict) else "")
            if value:
                parts.append(str(value))
    return "\n".join(parts).strip()


def _function_calls(response) -> list[Any]:
    calls = []
    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", "") == "function_call":
            calls.append(item)
    return calls


def _parse_tool_args(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _spoken_blob(lead: dict, extra: str = "") -> str:
    parts = [extra]
    for turn in _history(lead):
        parts.append(turn["content"])
    about = _about(lead)
    parts.extend([
        about.get("website_url") or "",
        about.get("listing_name") or "",
        about.get("transcript") or "",
    ])
    lookup = (lead.get("whatsapp") or {}).get("last_lookup") or {}
    parts.append(str(lookup.get("page_excerpt") or ""))
    for row in fact_rows(lead):
        parts.append(row["value"])
    return _folded(" ".join(parts))


def _save_spoken_facts(lead: dict, proposed: list[dict[str, str]], user_text: str) -> list[dict[str, str]]:
    spoken = _spoken_blob(lead, user_text)
    previous = {(row["label"].casefold(), row["value"].casefold()) for row in fact_rows(lead)}
    kept = []
    for row in proposed[:12]:
        value = row["value"]
        same = (row["label"].casefold(), value.casefold()) in previous
        words = [word for word in re.findall(r"[a-z0-9]{3,}", value.casefold())]
        said = same or (not words) or all(word in spoken for word in words) or sum(word in spoken for word in words) / max(len(words), 1) >= 0.6
        if said:
            kept.append(row)
    if not kept:
        return fact_rows(lead)
    old = {row["label"].casefold(): row for row in fact_rows(lead)}
    for row in kept:
        old[row["label"].casefold()] = row
    merged = list(old.values())
    fields = {"extracted": merged}
    if lead.get("confirmed"):
        fields["confirmed"] = merged
    _save_fields(lead["id"], fields)
    return merged


def _read_business(lead: dict, source: str, **fields) -> dict[str, Any]:
    about = {
        "source": source,
        "website_url": fields.get("website_url") or "",
        "listing_name": fields.get("listing_name") or "",
        "transcript": (fields.get("transcript") or "")[:12000],
    }
    facts: list[dict[str, str]] = []
    page_text = ""
    note = ""
    candidates: list[dict[str, str]] = []
    images: list[dict[str, str]] = []
    ambiguous = False
    tries = 2 if source == "website" else 1
    for attempt in range(tries):
        try:
            if not (os.getenv("WORKIFY_API_URL") or "").strip():
                local = _read_source(
                    source,
                    website=about["website_url"],
                    listing=about["listing_name"],
                    transcript=about["transcript"],
                ) or {}
                facts = _fact_rows_from_body(local)
                page_text = str(local.get("text") or "")
                note = str(local.get("note") or "")
                candidates = [row for row in (local.get("candidates") or []) if isinstance(row, dict)]
                images = [row for row in (local.get("images") or []) if isinstance(row, dict)]
                ambiguous = bool(local.get("ambiguous"))
            else:
                facts, page_text, note = _extract_facts(
                    source,
                    website=about["website_url"],
                    listing=about["listing_name"],
                    transcript=about["transcript"],
                )
        except Exception as exc:
            print(f"WEBSITE BRIEF extract failed: {type(exc).__name__}", flush=True)
            facts, page_text, note = [], "", "The source could not be read."
            candidates, images, ambiguous = [], [], False
        if facts or page_text:
            break
        if attempt == 0 and source == "website":
            print("WEBSITE BRIEF website read empty, trying once more", flush=True)
    if ambiguous:
        facts = []
    evidence = {
        "source": source,
        "tried": about["website_url"] or about["listing_name"] or "their words",
        "loaded": bool(facts) and not ambiguous,
        "facts": facts,
        "page_excerpt": (page_text or "")[:6000],
        "signals": {} if ambiguous else _page_signals(page_text),
        "out_of_scope": False if ambiguous else _signals_out_of_scope(_page_signals(page_text)),
        "note": note,
        "candidates": candidates,
        "ambiguous": ambiguous,
        "images": images[:8],
    }
    _save_fields(lead["id"], {
        "about": about if not ambiguous else {**about, "listing_name": about.get("listing_name") or ""},
        "extracted": facts,
        "last_step": "extracted" if facts else "about",
        "status": "extracted" if facts else "about",
        "whatsapp.stage": "confirm" if facts else "source",
        "whatsapp.last_lookup": evidence,
    })
    return evidence


def _lookup_evidence(lead: dict, query: str, source: str, user_text: str) -> dict[str, Any]:
    text = (query or user_text).strip()
    source = (source or "").strip().casefold()
    current_site = (_about(lead).get("website_url") or "").strip()
    url = _first_url(text) or _first_url(user_text)
    explicit_url = bool(re.search(r"https?://", f"{text} {user_text}", re.I))
    if _on_design_step(lead):
        opened = _resolve_website(url or text) or _resolve_website(user_text)
        if not opened:
            evidence = {
                "source": "design",
                "tried": url or text,
                "loaded": False,
                "facts": [],
                "page_excerpt": "",
                "signals": {},
                "note": "No reference website was opened.",
                "current_website": current_site,
            }
            _save_fields(lead["id"], {"whatsapp.last_design_lookup": evidence})
            return evidence
        if _same_site(opened, current_site):
            evidence = {
                "source": "design",
                "tried": opened,
                "loaded": False,
                "facts": [],
                "page_excerpt": "",
                "signals": {},
                "note": "That address is their current website, not a design reference.",
                "current_website": current_site,
            }
            _save_fields(lead["id"], {"whatsapp.last_design_lookup": evidence})
            return evidence
        return _read_design_reference(lead, opened)
    if source.startswith("google") and not explicit_url:
        _save_fields(lead["id"], {"whatsapp.source_choice": "google"})
        return _read_business(lead, "google", listing_name=text)
    if source in {"words", "voice"} and not explicit_url:
        _save_fields(lead["id"], {"whatsapp.source_choice": "words"})
        return _read_business(lead, "voice", transcript=text)
    if url or source.startswith("web"):
        attempt = _website_attempt(url or text)
        opened = attempt.get("url") if attempt.get("loaded") else ""
        found = ""
        if not opened:
            found = _find_website(url or text)
            opened = found
        if not opened:
            evidence = {
                "source": "website",
                "tried": (attempt.get("url") if attempt else "") or url or text,
                "found": "",
                "loaded": False,
                "facts": [],
                "page_excerpt": "",
                "signals": {},
                "needs_website_confirm": False,
                "note": "No website was opened.",
            }
            _save_fields(lead["id"], {"whatsapp.last_lookup": evidence, "whatsapp.source_choice": "website"})
            return evidence
        evidence = _read_business(lead, "website", website_url=opened)
        evidence["tried"] = (attempt.get("url") if attempt else "") or url or text
        evidence["found"] = opened
        evidence["needs_website_confirm"] = True
        _save_fields(lead["id"], {
            "whatsapp.last_lookup": evidence,
            "whatsapp.website_confirmed": False,
            "whatsapp.source_choice": "website",
        })
        return evidence
    if source.startswith("google"):
        _save_fields(lead["id"], {"whatsapp.source_choice": "google"})
        return _read_business(lead, "google", listing_name=text)
    _save_fields(lead["id"], {"whatsapp.source_choice": "words"})
    return _read_business(lead, "voice", transcript=text)


def _confirm(lead: dict) -> str:
    facts = fact_rows(lead)
    _save_fields(lead["id"], {
        "confirmed": facts,
        "last_step": "confirmed",
        "status": "confirmed",
        "whatsapp.resources_done": True,
        "whatsapp.stage": "build",
    })
    return "Confirmed facts were saved."


def _note_change(lead: dict, text: str) -> dict[str, Any]:
    note = " ".join((text or "").split())
    if not note:
        return {"ok": False, "reason": "No change was given."}
    build = dict(lead.get("build") or {})
    if build.get("revision_done"):
        return {"ok": False, "closed": True, "reason": "The one revision is already done."}
    notes = [str(item).strip() for item in (build.get("pending_changes") or []) if str(item).strip()]
    if note not in notes:
        notes.append(note[:500])
    _save_fields(lead["id"], {"build.pending_changes": notes[-12:]})
    return {"ok": True, "pending_changes": notes[-12:]}


def _start_confirmed_build(lead: dict) -> dict[str, Any]:
    from backend.website_build.jobs import start_build_job

    if _out_of_scope(lead):
        return {"ok": False, "reason": "This website is out of scope for the static preview."}
    if not (lead.get("confirmed") or []):
        return {"ok": False, "reason": "The business details are not confirmed yet."}
    _save_fields(lead["id"], {
        "whatsapp.resources_done": True,
        "whatsapp.stage": "building",
    })
    return start_build_job(lead["id"], notify=_notify_build_result)


def _looks_like_question(text: str) -> bool:
    folded = _folded(text)
    return "?" in (text or "") or folded.startswith(("when ", "what ", "where ", "how ", "can ", "could ", "is ", "are ", "will ", "do "))


def _read_design_reference(lead: dict, url: str) -> dict[str, Any]:
    facts: list[dict[str, str]] = []
    page_text = ""
    note = ""
    try:
        facts, page_text, read_note = _extract_facts("website", website=url)
        note = read_note
    except Exception as exc:
        print(f"WEBSITE BRIEF design read failed: {type(exc).__name__}", flush=True)
        note = "The reference website could not be read."
    current_lookup = (lead.get("whatsapp") or {}).get("last_lookup") or {}
    evidence = {
        "source": "design",
        "tried": url,
        "loaded": bool(facts or page_text),
        "facts": facts,
        "page_excerpt": (page_text or "")[:2500],
        "signals": _page_signals(page_text),
        "note": note or "This link was not saved as their current website.",
        "current_website": (_about(lead).get("website_url") or ""),
        "current_facts": fact_rows(lead),
        "current_signals": current_lookup.get("signals") or {},
    }
    _save_fields(lead["id"], {"whatsapp.last_design_lookup": evidence})
    return evidence


def _finish_design(lead_id: str, url: str, note: str) -> str:
    _save_fields(lead_id, {
        "design": {"reference_url": url[:500], "notes": note[:2000]},
        "last_step": "ready",
        "status": "ready",
        "ready_at": _now(),
        "whatsapp.stage": "direction",
    })
    return "Design reference was saved."


def _local_build_lead(lead: dict) -> bool:
    lead_id = str(lead.get("id") or "")
    phone = customer_phone(lead)
    return lead_id.endswith("localchat") or phone in {"0000000000", "910000000000"}


def _notify_build_result(lead_id: str, text: str, handoff: bool) -> None:
    """Tell the customer the build finished. Local tester leads never send WhatsApp."""
    lead = _leads().find_one({"id": lead_id}) or {}
    if handoff:
        _force_handoff(lead or {"id": lead_id}, "The website build failed.")
        lead = _leads().find_one({"id": lead_id}) or lead
    stage = ((lead.get("whatsapp") or {}).get("stage") or "preview")
    _remember(lead_id, "assistant", text, "handoff" if handoff else stage)
    if _local_build_lead(lead):
        _save_fields(lead_id, {"build.pending_notice": text})
        return
    phone = customer_phone(lead)
    try:
        _client, account = _sales_account()
        if account and phone:
            sent = _deliver(account, phone, text)
            _save_fields(lead_id, {"build.pending_notice": "", "build.notice_sent": True})
            if handoff:
                from backend.bot.storage import get_conversation_for_contact, set_conversation_bot_paused

                conversation = get_conversation_for_contact(account.id, phone)
                if conversation:
                    set_conversation_bot_paused(conversation.id, True)
            return sent
        _save_fields(lead_id, {"build.pending_notice": text})
    except Exception as exc:
        print(f"WEBSITE BUILD notice failed: {type(exc).__name__}", flush=True)
        _save_fields(lead_id, {"build.pending_notice": text})


def deliver_pending_build_notices() -> int:
    store = _leads()
    if not hasattr(store, "find"):
        return 0
    sent = 0
    for lead in store.find({"build.pending_notice": {"$nin": [None, ""]}}):
        text = str(((lead.get("build") or {}).get("pending_notice") or "")).strip()
        if not text or _local_build_lead(lead):
            continue
        phone = customer_phone(lead)
        try:
            _client, account = _sales_account()
            if not account or not phone:
                continue
            _deliver(account, phone, text)
            _save_fields(lead["id"], {"build.pending_notice": "", "build.notice_sent": True})
            sent += 1
            if (lead.get("whatsapp") or {}).get("wants_human"):
                from backend.bot.storage import get_conversation_for_contact, set_conversation_bot_paused

                conversation = get_conversation_for_contact(account.id, phone)
                if conversation:
                    set_conversation_bot_paused(conversation.id, True)
        except Exception as exc:
            print(f"WEBSITE BUILD pending notice failed: {type(exc).__name__}", flush=True)
    return sent


def _run_build_tool(lead: dict, name: str, args: dict[str, Any], user_text: str) -> str:
    from backend.website_build.pipeline import (
        approve_lead_direction,
        build_status,
        compile_lead_brief,
        propose_lead_direction,
        save_lead_direction_notes,
    )

    fresh = _leads().find_one({"id": lead["id"]}) or lead
    if name == "compile_site_brief":
        result = compile_lead_brief(fresh)
    elif name == "propose_direction":
        result = propose_lead_direction(fresh, str(args.get("notes") or ""))
    elif name == "save_direction_notes":
        result = save_lead_direction_notes(fresh, str(args.get("notes") or user_text))
    elif name == "approve_direction":
        if not (_agreed(user_text) or _is_skip(user_text)):
            return json.dumps({"ok": False, "reason": "The customer has not agreed to continue yet."})
        result = approve_lead_direction(fresh)
    elif name == "start_build":
        result = _start_confirmed_build(fresh)
    elif name == "get_build_status":
        result = {"ok": True, **build_status(fresh)}
    else:
        result = {"ok": False, "reason": f"Unknown tool: {name}"}
    fields = result.pop("fields", None) if isinstance(result, dict) else None
    if fields:
        _save_fields(lead["id"], fields)
    return json.dumps(result, ensure_ascii=False)


def _run_tool(lead: dict, name: str, args: dict[str, Any], user_text: str) -> str:
    if name == "lookup_business":
        evidence = _lookup_evidence(
            lead,
            str(args.get("query") or user_text),
            str(args.get("source") or ""),
            user_text,
        )
        fresh = _leads().find_one({"id": lead["id"]}) or lead
        payload = dict(evidence)
        payload["lead"] = _lead_state(fresh)
        return json.dumps(payload, ensure_ascii=False)
    if name == "save_facts":
        proposed = []
        for row in args.get("facts") or []:
            if isinstance(row, dict) and row.get("label") and row.get("value"):
                proposed.append({"label": str(row["label"]).strip(), "value": str(row["value"]).strip()})
        saved = _save_spoken_facts(lead, proposed, user_text)
        return json.dumps({"saved": saved, "confirmed": bool(lead.get("confirmed"))}, ensure_ascii=False)
    if name == "confirm_facts":
        if not _agreed(user_text):
            return json.dumps({"confirmed": False, "reason": "The customer has not agreed yet."})
        if not fact_rows(lead):
            return json.dumps({"confirmed": False, "reason": "There are no facts to confirm."})
        _confirm(lead)
        if (_about(lead).get("website_url") or "").strip():
            _save_fields(lead["id"], {"whatsapp.website_confirmed": True})
        return json.dumps({"confirmed": True, "facts": fact_rows(lead)}, ensure_ascii=False)
    if name == "save_file":
        if not (lead.get("resources") or []):
            return json.dumps({"saved": False, "files": 0})
        _save_fields(lead["id"], {
            "last_step": "resources",
            "status": "resources",
            "whatsapp.resources_done": True,
            "whatsapp.stage": "resources",
        })
        status = str((lead.get("build") or {}).get("status") or "")
        noted = {"ok": False}
        if status in {"building", "preview_ready"}:
            noted = _note_change(lead, "Use the extra files the customer sent.")
        return json.dumps({"saved": True, "files": len(lead.get("resources") or []), "change": noted})
    if name == "note_change":
        fresh = _leads().find_one({"id": lead["id"]}) or lead
        return json.dumps(_note_change(fresh, str(args.get("notes") or user_text)), ensure_ascii=False)
    if name == "skip_files":
        _save_fields(lead["id"], {
            "last_step": "resources",
            "status": "resources",
            "whatsapp.resources_done": True,
            "whatsapp.stage": "brief",
        })
        return json.dumps({"skipped": True})
    if name == "skip_design":
        _save_fields(lead["id"], {
            "design": {"reference_url": "", "notes": "", "skipped": True},
            "last_step": "ready",
            "status": "ready",
            "whatsapp.stage": "direction",
        })
        return json.dumps({"skipped": True, "design_optional": True})
    if name == "save_design":
        raw = str(args.get("url") or "").strip() or user_text
        url = _resolve_website(raw) or _first_url(raw)
        current = (_about(lead).get("website_url") or "").strip()
        if url and current and _same_site(url, current):
            return json.dumps({
                "saved": False,
                "reason": "That address is their current website, not a design reference.",
                "current_website": current,
            })
        if not url:
            return json.dumps({"saved": False, "reason": "No reference website was opened."})
        last_design = ((lead.get("whatsapp") or {}).get("last_design_lookup") or {})
        opened = str(last_design.get("tried") or "")
        if not last_design.get("loaded") or not _same_site(opened, url):
            evidence = _read_design_reference(lead, url)
            if not evidence.get("loaded"):
                return json.dumps({"saved": False, "reason": "The reference website could not be read."})
        _finish_design(lead["id"], url, "")
        fresh = _leads().find_one({"id": lead["id"]}) or lead
        return json.dumps({
            "saved": True,
            "design": _design(fresh),
            "current_website": (_about(fresh).get("website_url") or ""),
        }, ensure_ascii=False)
    if name in {
        "compile_site_brief",
        "propose_direction",
        "save_direction_notes",
        "approve_direction",
        "start_build",
        "get_build_status",
        "note_change",
    }:
        return _run_build_tool(lead, name, args, user_text)
    if name == "handoff_human":
        _save_fields(lead["id"], {
            "whatsapp.wants_human": True,
            "whatsapp.handoff_reason": str(args.get("reason") or "")[:500],
            "whatsapp.stage": "handoff",
        })
        return json.dumps({"handoff": True})
    return json.dumps({"error": f"Unknown tool: {name}"})


def _customer_text(text: str, message_type: str, metadata: dict | None, lead: dict) -> str:
    if message_type == "audio":
        data, mime, _name = _media_bytes(metadata)
        transcript = _transcribe(data, mime) if data else ""
        if transcript:
            return transcript
        return text or "The customer sent a voice note that could not be heard."
    if message_type in {"image", "video", "document"}:
        data, mime, name = _media_bytes(metadata)
        if not data:
            return text or "The customer sent a file that could not be opened."
        stored = _store_file(lead, name, mime, data)
        _push_resource(lead["id"], stored)
        label = text.strip() if text else ""
        return (label + "\n" if label else "") + f"The customer sent a file: {stored.get('filename') or name}."
    return text


def _reply_text(reply: str | dict) -> str:
    if isinstance(reply, dict):
        text = _whatsapp_text(str(reply.get("text") or ""))
        titles = [str(button.get("title") or "") for button in (reply.get("buttons") or []) if button.get("title")]
        if titles:
            return text + "\n[" + " | ".join(titles) + "]"
        return text
    return _whatsapp_text(str(reply or ""))


def _progress_mark(lead: dict) -> tuple:
    about = _about(lead)
    whatsapp = lead.get("whatsapp") or {}
    return (
        next_need(lead),
        ((lead.get("build") or {}).get("status") or ""),
        ((lead.get("build") or {}).get("preview_url") or ""),
        about.get("website_url") or "",
        about.get("listing_name") or "",
        (about.get("transcript") or "")[:200],
        tuple((row["label"], row["value"]) for row in fact_rows(lead)),
        bool(lead.get("confirmed")),
        bool(whatsapp.get("website_confirmed")),
        resources_done(lead),
        (_design(lead).get("reference_url") or ""),
    )


def _step_in_progress(lead: dict) -> bool:
    whatsapp = lead.get("whatsapp") or {}
    need = next_need(lead)
    if need == "source":
        # Count only after a lookup has already been tried, so choosing Website is not treated as stuck.
        return bool(whatsapp.get("last_lookup"))
    if need == "confirm":
        return bool(fact_rows(lead) or has_source(lead))
    if need in {"build", "building"}:
        return bool(lead.get("confirmed"))
    return False


def _stuck_handoff_text(lead: dict) -> str:
    need = next_need(lead)
    choice = ((lead.get("whatsapp") or {}).get("source_choice") or "").strip()
    if need == "source" and choice == "google":
        trouble = "I am having trouble finding your Google Business."
    elif need == "source" and choice == "words":
        trouble = "I am having trouble noting your business details."
    elif need == "source":
        trouble = "I am having trouble finding your website."
    elif need == "confirm":
        trouble = "I am having trouble confirming your business details."
    elif need == "direction":
        trouble = "I am having trouble confirming the website direction."
    elif need in {"build", "building"}:
        trouble = "I am having trouble building the preview."
    else:
        trouble = "I am having trouble finishing this step."
    return f"Hi, {trouble} {HANDOFF_TEXT}"


def _stuck_retry_text(lead: dict) -> str:
    need = next_need(lead)
    choice = ((lead.get("whatsapp") or {}).get("source_choice") or "").strip()
    lookup = (lead.get("whatsapp") or {}).get("last_lookup") or {}
    tried = str(lookup.get("tried") or "").strip()
    if need == "source" and choice == "google":
        return "Please send the Google Business name again."
    if need == "source" and choice == "words":
        return "Please describe the business in your own words again."
    if need == "source":
        if tried:
            return f"I couldn't open *{tried}*. Please send your website name again."
        return "Please send your website name again."
    if need == "confirm":
        return "Please check the details and tell me if they look right."
    if need == "direction":
        return "Please tell me if we should continue, or what you want changed."
    if need in {"build", "building"}:
        return "I am still working on the preview."
    return "Please send that detail again."


def _real_handoff_reason(lead: dict) -> bool:
    whatsapp = lead.get("whatsapp") or {}
    reason = str(whatsapp.get("handoff_reason") or "").casefold()
    if _out_of_scope(lead):
        return True
    if any(token in reason for token in ("human", "person", "stuck", "out of scope", "scope")):
        return True
    return False


def _apply_stuck_handoff(before: dict, after: dict, reply: str | dict) -> str | dict:
    """If the same step stays stuck, stop asking again and hand off."""
    whatsapp = after.get("whatsapp") or {}
    if str((after.get("build") or {}).get("status") or "") == "building":
        return reply
    if _progress_mark(after) != _progress_mark(before):
        _save_fields(after["id"], {"whatsapp.stuck_count": 0, "whatsapp.stuck_need": next_need(after)})
        return reply
    if not _step_in_progress(after):
        if whatsapp.get("wants_human"):
            return reply
        _save_fields(after["id"], {"whatsapp.stuck_count": 0, "whatsapp.stuck_need": next_need(after)})
        return reply
    need = next_need(after)
    count = int(whatsapp.get("stuck_count") or 0)
    if (whatsapp.get("stuck_need") or need) != need:
        count = 0
    count += 1
    _save_fields(after["id"], {"whatsapp.stuck_count": count, "whatsapp.stuck_need": need})
    if count <= STUCK_TURNS:
        if whatsapp.get("wants_human") and not _real_handoff_reason(after):
            _save_fields(after["id"], {
                "whatsapp.wants_human": False,
                "whatsapp.handoff_reason": "",
                "whatsapp.stage": "source" if need == "source" else need,
            })
            return _stuck_retry_text(after)
        return reply
    text = _stuck_handoff_text(after)
    _save_fields(after["id"], {
        "whatsapp.wants_human": True,
        "whatsapp.handoff_reason": "The conversation stayed stuck on the same step.",
        "whatsapp.stage": "handoff",
    })
    return text


def _handoff_followup(lead: dict) -> str | None:
    """After handoff, leave the chat for a person."""
    whatsapp = lead.get("whatsapp") or {}
    if not whatsapp.get("wants_human"):
        return None
    return ""


def _agent_turn(lead: dict, text: str, message_type: str, metadata: dict | None) -> str | dict:
    """One customer message. The model calls tools; the backend runs them; then the model writes the reply."""
    spoken = _customer_text(text, message_type, metadata, lead)
    current = _leads().find_one({"id": lead["id"]}) or lead
    if (current.get("whatsapp") or {}).get("wants_human"):
        return ""
    if _asks_for_human(spoken):
        _force_handoff(current, "The customer asked for a person.")
        return HANDOFF_TEXT
    before = json.loads(json.dumps(current, default=str))
    choice = ((metadata or {}).get("reply_title") or spoken or "").strip()
    if choice in {"Website", "Google Business", "I'll tell you"}:
        mapped = {"Website": "website", "Google Business": "google", "I'll tell you": "words"}[choice]
        _save_fields(current["id"], {"whatsapp.source_choice": mapped})
        current = _leads().find_one({"id": lead["id"]}) or current
        before = json.loads(json.dumps(current, default=str))
    need = next_need(current)
    if need == "confirm" and fact_rows(current) and _agreed(choice):
        _confirm(current)
        if (_about(current).get("website_url") or "").strip():
            _save_fields(current["id"], {"whatsapp.website_confirmed": True})
        current = _leads().find_one({"id": lead["id"]}) or current
        if spoken and not _plain_ack(spoken):
            _note_change(current, spoken)
            current = _leads().find_one({"id": lead["id"]}) or current
        started = _start_confirmed_build(current)
        current = _leads().find_one({"id": lead["id"]}) or current
        if started.get("status") == "preview_ready" and started.get("preview_url"):
            return preview_ready_text(current, str(started.get("preview_url") or ""))
        if started.get("ok"):
            return build_started_text(current)
        before = json.loads(json.dumps(current, default=str))
    elif need in {"build", "building", "preview"} and (current.get("confirmed") or []):
        build = current.get("build") or {}
        status = str(build.get("status") or "")
        file_sent = message_type in {"image", "video", "document"}
        suggestion = file_sent or (spoken and not _plain_ack(spoken) and not _looks_like_question(spoken))
        if status not in {"building", "preview_ready"}:
            if suggestion:
                _note_change(current, spoken or "Use the extra files the customer sent.")
                current = _leads().find_one({"id": lead["id"]}) or current
            started = _start_confirmed_build(current)
            current = _leads().find_one({"id": lead["id"]}) or current
            if started.get("status") == "preview_ready" and started.get("preview_url"):
                return preview_ready_text(current, str(started.get("preview_url") or ""))
            if started.get("ok"):
                return build_started_text(current)
        elif suggestion:
            note = spoken if not file_sent else (spoken or "Use the extra files the customer sent.")
            noted = _note_change(current, note)
            current = _leads().find_one({"id": lead["id"]}) or current
            if noted.get("closed"):
                _force_handoff(current, "The customer asked for more changes after the revision.")
                return CHANGES_CLOSED_TEXT
            if status == "preview_ready" and not (current.get("build") or {}).get("revision_done"):
                from backend.website_build.jobs import start_revision_job

                start_revision_job(current["id"], notify=_notify_build_result)
            return CHANGE_NOTED_TEXT
        elif status == "building" or need in {"build", "building"}:
            return BUILD_RUNNING_TEXT
        elif status == "preview_ready" and build.get("preview_url") and _plain_ack(spoken):
            return preview_ready_text(current, str(build.get("preview_url") or ""))
    history = _history(current)
    if not history or history[-1].get("content") != spoken:
        history.append({"role": "user", "content": spoken[:8000]})
    response = _luna_create(
        instructions=_onboarding_instructions(current),
        input=history,
        tools=_onboarding_tools(),
    )
    looked_up = False
    started_build = False
    already_running = False
    for _step in range(TOOL_ROUNDS):
        calls = _function_calls(response)
        if not calls:
            break
        outputs = []
        for call in calls:
            fresh = _leads().find_one({"id": lead["id"]}) or current
            tool_name = getattr(call, "name", "") or ""
            if tool_name == "lookup_business":
                looked_up = True
            result = _run_tool(fresh, tool_name, _parse_tool_args(getattr(call, "arguments", "") or ""), spoken)
            if tool_name == "start_build":
                try:
                    payload = json.loads(result)
                except json.JSONDecodeError:
                    payload = {}
                if payload.get("ok") and payload.get("status") == "building":
                    started_build = True
                    already_running = bool(payload.get("already_running"))
                elif payload.get("ok") and payload.get("status") == "preview_ready" and payload.get("preview_url"):
                    ready = _leads().find_one({"id": lead["id"]}) or fresh
                    return preview_ready_text(ready, str(payload.get("preview_url") or ""))
            outputs.append({
                "type": "function_call_output",
                "call_id": getattr(call, "call_id", ""),
                "output": result,
            })
            current = _leads().find_one({"id": lead["id"]}) or fresh
        response = _luna_create(
            instructions=_onboarding_instructions(current),
            previous_response_id=getattr(response, "id", None),
            input=outputs,
            tools=_onboarding_tools(),
        )
    reply = _response_text(response)
    if not reply:
        raise RuntimeError("Agent returned no reply")
    fresh = _leads().find_one({"id": lead["id"]}) or current
    if started_build:
        build = fresh.get("build") or {}
        if build.get("status") == "preview_ready" and build.get("preview_url"):
            return preview_ready_text(fresh, str(build.get("preview_url") or ""))
        return BUILD_RUNNING_TEXT if already_running else build_started_text(fresh)
    if (fresh.get("confirmed") or []) and not _out_of_scope(fresh):
        build = fresh.get("build") or {}
        status = str(build.get("status") or "")
        if status not in {"building", "preview_ready", "failed"}:
            started = _start_confirmed_build(fresh)
            fresh = _leads().find_one({"id": lead["id"]}) or fresh
            if started.get("status") == "preview_ready" and started.get("preview_url"):
                return preview_ready_text(fresh, str(started.get("preview_url") or ""))
            if started.get("ok"):
                return build_started_text(fresh)
    if _asks_for_commerce(spoken) or (_out_of_scope(fresh) and _their_site_is_known(fresh)):
        _force_handoff(fresh, "This website is out of scope for the static preview.")
        return OUT_OF_SCOPE_TEXT
    if (fresh.get("whatsapp") or {}).get("wants_human"):
        return reply[:2000] if reply else HANDOFF_TEXT
    options_shown = any("Please choose one of these 3 ways" in (turn.get("content") or "") for turn in _history(fresh))
    if (
        not looked_up
        and not has_source(fresh)
        and not (fresh.get("whatsapp") or {}).get("wants_human")
        and not options_shown
        and "Website" in reply
        and "Google Business" in reply
    ):
        return _apply_stuck_handoff(before, fresh, {"text": reply[:2000], "buttons": SOURCE_BUTTONS})
    finished = _apply_stuck_handoff(before, fresh, reply[:2000])
    latest = _leads().find_one({"id": lead["id"]}) or fresh
    if (latest.get("whatsapp") or {}).get("wants_human"):
        return finished
    return _with_step_buttons(latest, finished)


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
    _remember(lead["id"], "user", preview, stage)
    reply = ""
    followup = _handoff_followup(lead)

    if followup is None:
        try:
            reply = _agent_turn(lead, label or text, message_type, incoming_metadata)
        except Exception as exc:
            print(f"WEBSITE BRIEF turn failed: {type(exc).__name__}: {exc}", flush=True)
            reply = ""
    else:
        reply = followup

    if reply:
        try:
            sent = _deliver(account, phone, reply)
        except Exception as exc:
            print(f"WEBSITE BRIEF send failed: {type(exc).__name__}", flush=True)
            sent = _reply_text(reply)
        current = (_leads().find_one({"id": lead["id"]}) or {}).get("whatsapp", {}).get("stage") or stage
        _remember(lead["id"], "assistant", sent, current)
    saved = _leads().find_one({"id": lead["id"]}) or {}
    if conversation and (saved.get("whatsapp") or {}).get("wants_human"):
        from backend.bot.storage import set_conversation_bot_paused
        set_conversation_bot_paused(conversation.id, True)
    _save_fields(lead["id"], {"whatsapp.last_handled_at": _now()})
    return {
        "mode": "website_brief",
        "from_phone": from_phone,
        "lead_id": lead.get("id"),
        "action": "agent",
    }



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
            _remember(lead["id"], "user", text or "Message", stage)
            followup = _handoff_followup(current)
            if followup is None:
                try:
                    reply = _agent_turn(current, text, message_type, message.get("metadata"))
                except Exception as exc:
                    print(f"WEBSITE BRIEF turn failed: {type(exc).__name__}: {exc}", flush=True)
                    reply = ""
            else:
                reply = followup
            if reply:
                try:
                    sent_text = _deliver(account, phone, reply)
                    sent += 1
                    current_stage = (_leads().find_one({"id": lead["id"]}) or {}).get("whatsapp", {}).get("stage") or stage
                    _remember(lead["id"], "assistant", sent_text, current_stage)
                except Exception as exc:
                    print(f"WEBSITE BRIEF send failed: {type(exc).__name__}", flush=True)
            saved = _leads().find_one({"id": lead["id"]}) or current
            if (saved.get("whatsapp") or {}).get("wants_human"):
                from backend.bot.storage import get_conversation_for_contact, set_conversation_bot_paused

                conversation = get_conversation_for_contact(account.id, phone)
                if conversation:
                    set_conversation_bot_paused(conversation.id, True)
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
        from backend.website_build.jobs import poll_builds

        polled = poll_builds(_notify_build_result)
        if polled:
            print(f"WEBSITE BUILD polled {polled}", flush=True)
    except Exception as exc:
        print(f"WEBSITE BUILD resume failed: {type(exc).__name__}", flush=True)
    try:
        noticed = deliver_pending_build_notices()
        if noticed:
            print(f"WEBSITE BUILD noticed {noticed}", flush=True)
    except Exception as exc:
        print(f"WEBSITE BUILD notice scan failed: {type(exc).__name__}", flush=True)
    try:
        replied = drain_website_replies()
    except Exception as exc:
        print(f"WEBSITE BRIEF reply scan failed: {type(exc).__name__}", flush=True)
        return
    if replied:
        print(f"WEBSITE BRIEF replied {replied}", flush=True)
