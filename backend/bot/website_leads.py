"""Website leads posted by Workify after a website_999 payment.

Workify calls POST /plug/website.lead.create. This stores the contact and
sends the opening WhatsApp template in the same request. There is no delay
and no cron. When the customer replies, the published bot workflow starts
as usual, with this lead already on the run as @website.* and @contact.name.
"""

from __future__ import annotations

import hmac
import re
from typing import Any

from fastapi import Header, HTTPException
from pydantic import BaseModel, field_validator

from backend.bot.database import website_leads_collection
from backend.bot.models import MessageRecord, WhatsAppAccount
from backend.bot.storage import (
    get_template,
    get_whatsapp_account_by_id,
    get_whatsapp_account_by_phone_number_id,
    save_message,
    update_message_after_send,
    upsert_contact,
    upsert_conversation_on_message,
)
from backend.bot.utils import now_utc, short_id
from backend.bot.whatsapp_service import send_whatsapp_template_message
from backend.main import config as main_config


class WebsiteLeadIn(BaseModel):
    name: str
    email: str
    phone: str
    country_code: str
    current_website: str = ""

    @field_validator("name", "email", "phone", "country_code", mode="before")
    @classmethod
    def _required_text(cls, value: Any) -> str:
        text = "" if value is None else str(value).strip()
        if not text:
            raise ValueError("required")
        return text

    @field_validator("current_website", mode="before")
    @classmethod
    def _optional_text(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()

    @field_validator("email")
    @classmethod
    def _email_shape(cls, value: str) -> str:
        if "@" not in value or value.startswith("@") or value.endswith("@"):
            raise ValueError("invalid email")
        return value.lower()


def require_workify_bearer(authorization: str | None = Header(default=None)) -> None:
    expected = (main_config.WEBSITE_LEAD_SECRET or "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="Website lead intake is not configured.")
    supplied = ""
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


def whatsapp_digits(country_code: str, phone: str) -> str:
    """E.164 digits with no plus, for Meta's `to` field."""
    cc = re.sub(r"\D", "", country_code or "")
    national = re.sub(r"\D", "", phone or "")
    national = national.lstrip("0")
    if not cc or not national:
        raise HTTPException(status_code=400, detail="phone and country_code are required.")
    if national.startswith(cc) and len(national) > len(cc) + 6:
        digits = national
    else:
        digits = f"{cc}{national}"
    if len(digits) < 8:
        raise HTTPException(status_code=400, detail="phone is too short.")
    return digits


def _public(doc: dict, *, created: bool) -> dict:
    created_at = doc.get("created_at")
    body = {
        "id": doc["id"],
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
        "template_sent": doc.get("template_status") == "sent",
        "already_exists": not created,
    }
    if doc.get("template_error"):
        body["template_error"] = doc["template_error"]
    return body


def _load(phone: str) -> dict | None:
    doc = website_leads_collection.find_one({"whatsapp_phone": phone})
    if not doc:
        return None
    doc = dict(doc)
    doc.pop("_id", None)
    return doc


def _save(doc: dict) -> None:
    website_leads_collection.replace_one({"id": doc["id"]}, doc, upsert=True)


def _account() -> WhatsAppAccount:
    account_id = (main_config.WEBSITE_LEAD_WHATSAPP_ACCOUNT_ID or "").strip()
    if not account_id:
        raise HTTPException(status_code=503, detail="Website WhatsApp account is not configured.")
    account = get_whatsapp_account_by_id(account_id) or get_whatsapp_account_by_phone_number_id(account_id)
    if not account or account.status == "disconnected":
        raise HTTPException(status_code=503, detail="Website WhatsApp account is not connected.")
    return account


def _render_body(components: list[dict], params: list[str]) -> str:
    body = ""
    for comp in components or []:
        if str(comp.get("type", "")).upper() == "BODY":
            body = comp.get("text") or ""
            break

    def _sub(match: re.Match[str]) -> str:
        idx = int(match.group(1)) - 1
        return params[idx] if 0 <= idx < len(params) else match.group(0)

    return re.sub(r"\{\{\s*(\d+)\s*\}\}", _sub, body)


def _template_params(name: str, variable_count: int) -> list[str]:
    if variable_count <= 0:
        return []
    if variable_count == 1:
        return [name]
    raise HTTPException(
        status_code=503,
        detail="Website template must have at most one body variable (the customer's name).",
    )


def send_opening_template(doc: dict) -> tuple[bool, str]:
    """Send the approved template now and record it on the inbox thread.

    A send failure is returned, not raised, so the stored lead is kept and
    a later call for the same number retries the template.
    """
    try:
        account = _account()
        language = (main_config.WEBSITE_LEAD_TEMPLATE_LANGUAGE or "en").strip() or "en"
        template_name = (main_config.WEBSITE_LEAD_TEMPLATE_NAME or "").strip()
        if not template_name:
            raise HTTPException(status_code=503, detail="Website WhatsApp template is not configured.")
        template = get_template(account.id, template_name, language)
        if not template:
            raise HTTPException(status_code=503, detail="Website WhatsApp template was not found.")
        if template.status != "APPROVED":
            raise HTTPException(status_code=503, detail="Website WhatsApp template is not approved.")
        params = _template_params(doc["name"], template.body_variable_count)
        meta_response = send_whatsapp_template_message(
            account.phone_number_id,
            doc["whatsapp_phone"],
            template.name,
            template.language,
            params or None,
            account.access_token,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else "WhatsApp template was not sent."
        return False, detail
    except Exception as exc:
        return False, str(exc) or "WhatsApp template was not sent."

    try:
        message = MessageRecord(
            id=f"msg:{short_id()}",
            client_id=account.client_id,
            whatsapp_account_id=account.id,
            contact_phone=doc["whatsapp_phone"],
            direction="outgoing",
            message_type="template",
            text=_render_body(template.components, params),
            metadata={
                "sent_by": "website_lead",
                "website_lead_id": doc["id"],
                "template": {"name": template.name, "language": template.language, "params": params},
                "meta_response": meta_response,
            },
            status="sent",
        )
        meta_messages = (meta_response or {}).get("messages") or []
        if meta_messages and meta_messages[0].get("id"):
            message.metadata["meta_message_id"] = meta_messages[0]["id"]
        save_message(message)
        update_message_after_send(message.id, "sent", message.metadata)
        upsert_conversation_on_message(
            client_id=account.client_id,
            whatsapp_account_id=account.id,
            contact_phone=doc["whatsapp_phone"],
            text=f"📋 {template.name}",
            direction="outgoing",
            contact_name=doc.get("name") or None,
            message_type="template",
        )
        upsert_contact(
            account.id,
            account.client_id,
            doc["whatsapp_phone"],
            name=doc.get("name") or None,
            source="website",
            marketing_opt_in=True,
        )
    except Exception as error:
        print(f"WEBSITE LEAD INBOX RECORD ERROR ({doc.get('whatsapp_phone')}): {error}", flush=True)
    return True, ""


def create_website_lead(body: WebsiteLeadIn) -> dict:
    phone = whatsapp_digits(body.country_code, body.phone)
    existing = _load(phone)
    created = existing is None
    if existing and existing.get("template_status") == "sent":
        changed = (
            existing.get("name") != body.name
            or existing.get("email") != body.email
            or existing.get("current_website") != body.current_website
            or existing.get("country_code") != re.sub(r"\D", "", body.country_code)
        )
        if changed:
            existing["name"] = body.name
            existing["email"] = body.email
            existing["phone"] = re.sub(r"\D", "", body.phone).lstrip("0")
            existing["country_code"] = re.sub(r"\D", "", body.country_code)
            existing["current_website"] = body.current_website
            existing["updated_at"] = now_utc()
            _save(existing)
        return _public(existing, created=False)

    now = now_utc()
    doc = existing or {
        "id": f"wlead:{short_id()}",
        "created_at": now,
        "template_status": "pending",
        "template_error": "",
    }
    doc.update({
        "name": body.name,
        "email": body.email,
        "phone": re.sub(r"\D", "", body.phone).lstrip("0"),
        "country_code": re.sub(r"\D", "", body.country_code),
        "whatsapp_phone": phone,
        "current_website": body.current_website,
        "updated_at": now,
    })
    sent, error = send_opening_template(doc)
    doc["template_status"] = "sent" if sent else "failed"
    doc["template_error"] = "" if sent else error
    if sent:
        doc["template_sent_at"] = now
    _save(doc)
    return _public(doc, created=created)


def attach_website_lead(run) -> None:
    """Copy a stored website lead onto a bot run when that number replies."""
    phone = re.sub(r"\D", "", getattr(run, "contact_phone", "") or "")
    if not phone:
        return
    lead = _load(phone)
    if not lead:
        return
    contact = run.variables.setdefault("contact", {})
    if not (contact.get("name") or "").strip() and lead.get("name"):
        contact["name"] = lead["name"]
    run.variables["website"] = {
        "name": lead.get("name") or "",
        "email": lead.get("email") or "",
        "phone": lead.get("phone") or "",
        "country_code": lead.get("country_code") or "",
        "current_website": lead.get("current_website") or "",
    }
