"""Backend-to-backend WhatsApp template send from the Plug-sales account.

Other backends call POST /plug/whatsapp.template.send with a template name,
a mobile number, and the body params that fill that template. The send uses
the connected Plug-sales WhatsApp account.

Workify already posts these payloads:
  new_lead_update: [source, lead name, lead mobile number]
  pick_slot_msg: [name, amount, button suffix]
  slot_confirmation: [name, slot text, meet url]
pick_slot_msg button suffix is the path Workify already sends, for example
confirmed?token=.... The button URL is https://plug.ripplica.com/{{1}}.
"""

from __future__ import annotations

import hmac
import os
import re
from typing import Any

from fastapi import Header, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.bot.models import MessageRecord, Template, WhatsAppAccount
from backend.bot.services import render_template_body, template_inbox_metadata
from backend.bot.storage import (
    customer_name_from_template_params,
    get_client_by_username,
    get_conversation_for_contact,
    get_template,
    list_templates_for_account,
    list_whatsapp_accounts_for_client,
    save_message,
    update_message_after_send,
    upsert_contact,
    upsert_conversation_on_message,
)
from backend.bot.utils import short_id
from backend.bot.whatsapp_service import send_whatsapp_template_message
from backend.main import config as main_config

PLUG_SALES_USERNAME = os.getenv("WHATSAPP_TEMPLATE_CLIENT_USERNAME", "plugsales")
DEFAULT_LANGUAGE = "en"

# Approved Plug-sales templates. Param order matches Meta {{1}}, {{2}}, {{3}}.
TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "new_lead_update": {
        "name": "new_lead_update",
        "language": "en",
        "category": "UTILITY",
        "meta_template_id": "2580357005789721",
        "params": ("source", "name", "mobile_number"),
        "body": (
            "Hi Team,\n\n"
            "New {{1}} lead record created.\n\n"
            "Name: {{2}}\n"
            "Mobile Number: {{3}}\n\n"
            "Please review the lead details and follow up.\n\n"
            "Thank you."
        ),
        "body_variable_count": 3,
    },
    "pick_slot_msg": {
        "name": "pick_slot_msg",
        "language": "en",
        "category": "MARKETING",
        "meta_template_id": "2632865190486875",
        "params": ("name", "amount", "button_url"),
        "body_variable_count": 2,
        "button_url_index": 0,
        "buttons": [
            {"type": "URL", "text": "Pick Slot", "url": "https://plug.ripplica.com/{{1}}"},
        ],
        "body": (
            "Hi {{1}},\n\n"
            "Congrats for choosing Plug. Your {{2}} consult is confirmed.\n"
            "This is a reminder to book your AI strategy call.\n\n"
            "Pick your slot here.\n\n"
            "Thank you!"
        ),
    },
    "slot_confirmation": {
        "name": "slot_confirmation",
        "language": "en",
        "category": "UTILITY",
        "meta_template_id": "2201464223804704",
        "params": ("name", "slot_text", "meet_url"),
        "body_variable_count": 3,
        "body": (
            "Hi {{1}},\n\n"
            "Your AI-driven content creation consultation with Plug is confirmed for {{2}}.\n\n"
            "Here is your meeting link: {{3}}\n\n"
            "We look forward to speaking with you!"
        ),
    },
}


class WhatsAppTemplateSendIn(BaseModel):
    template_name: str
    mobile_number: str
    params: list[str] = Field(default_factory=list)
    language: str = DEFAULT_LANGUAGE

    @field_validator("template_name", "mobile_number", mode="before")
    @classmethod
    def _required_text(cls, value: Any) -> str:
        text = "" if value is None else str(value).strip()
        if not text:
            raise ValueError("required")
        return text

    @field_validator("language", mode="before")
    @classmethod
    def _language(cls, value: Any) -> str:
        text = "" if value is None else str(value).strip()
        return text or DEFAULT_LANGUAGE

    @field_validator("params", mode="before")
    @classmethod
    def _params_list(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, dict):
            raise ValueError("params must be a list")
        if not isinstance(value, list):
            raise ValueError("params must be a list")
        return ["" if item is None else str(item) for item in value]


def _secret_matches(supplied: str, expected: str) -> bool:
    expected = (expected or "").strip()
    if not supplied or not expected or len(supplied) != len(expected):
        return False
    return hmac.compare_digest(supplied, expected)


def require_template_api_bearer(authorization: str | None = Header(default=None)) -> None:
    expected = [
        main_config.WHATSAPP_TEMPLATE_API_SECRET,
        main_config.WEBSITE_LEAD_SECRET,
    ]
    if not any((item or "").strip() for item in expected):
        raise HTTPException(status_code=503, detail="WhatsApp template API is not configured.")
    supplied = ""
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    if not any(_secret_matches(supplied, item) for item in expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


def whatsapp_digits(mobile_number: str) -> str:
    """E.164 digits with no plus, for Meta's `to` field."""
    digits = re.sub(r"\D", "", mobile_number or "")
    if len(digits) < 8:
        raise HTTPException(status_code=400, detail="mobile_number is too short.")
    return digits


def _sales_account() -> WhatsAppAccount:
    client = get_client_by_username(PLUG_SALES_USERNAME)
    if not client or client.status != "active":
        raise HTTPException(status_code=503, detail="Plug-sales WhatsApp client is not available.")
    accounts = [
        account for account in list_whatsapp_accounts_for_client(client.id)
        if account.status == "connected"
    ]
    if not accounts:
        raise HTTPException(status_code=503, detail="Plug-sales WhatsApp account is not connected.")
    return accounts[0]


def _catalog_template(account: WhatsAppAccount, spec: dict[str, Any]) -> Template:
    components: list[dict[str, Any]] = [{"type": "BODY", "text": spec["body"]}]
    if spec.get("buttons"):
        components.append({"type": "BUTTONS", "buttons": list(spec["buttons"])})
    return Template(
        id=f"catalog:{spec['name']}",
        client_id=account.client_id,
        whatsapp_account_id=account.id,
        waba_id=account.whatsapp_business_account_id or "",
        name=spec["name"],
        language=spec["language"],
        category=spec["category"],
        components=components,
        body_variable_count=int(spec.get("body_variable_count") or len(spec["params"])),
        status="APPROVED",
        meta_template_id=spec.get("meta_template_id"),
    )


def _approved_template(account: WhatsAppAccount, name: str, language: str) -> Template:
    template = get_template(account.id, name, language)
    if template and template.status == "APPROVED":
        return template
    matches = [
        item for item in list_templates_for_account(account.id)
        if item.name == name and item.status == "APPROVED"
    ]
    if matches:
        if language != DEFAULT_LANGUAGE:
            raise HTTPException(status_code=404, detail="Template not found or not approved.")
        if len(matches) > 1:
            raise HTTPException(
                status_code=400,
                detail="This template exists in more than one language. Pass language.",
            )
        return matches[0]
    spec = TEMPLATE_CATALOG.get(name)
    if spec and (language == DEFAULT_LANGUAGE or language == spec["language"]):
        return _catalog_template(account, spec)
    raise HTTPException(status_code=404, detail="Template not found or not approved.")


def _mapped_params(template_name: str, params: list[str]) -> list[str]:
    spec = TEMPLATE_CATALOG.get(template_name)
    if not spec:
        return params
    needed = list(spec["params"])
    if len(params) < len(needed) or any(not str(item).strip() for item in params[: len(needed)]):
        labels = ", ".join(needed)
        raise HTTPException(
            status_code=400,
            detail=f"{template_name} needs params in this order: {labels}.",
        )
    return [str(item).strip() for item in params[: len(needed)]]


def _url_button_index(template: Template) -> int | None:
    spec = TEMPLATE_CATALOG.get(template.name) or {}
    if "button_url_index" in spec:
        return int(spec["button_url_index"])
    for comp in template.components or []:
        if str(comp.get("type", "")).upper() != "BUTTONS":
            continue
        for index, button in enumerate(comp.get("buttons") or []):
            url = str(button.get("url") or "")
            if str(button.get("type", "")).upper() == "URL" and "{{" in url:
                return index
    return None


def _checked_params(template: Template, params: list[str]) -> list[str]:
    needed = template.body_variable_count
    provided = params[:needed] if needed else []
    if needed and (len(params) < needed or any(not str(item).strip() for item in provided)):
        raise HTTPException(
            status_code=400,
            detail=f"This template needs {needed} non-empty body parameter(s).",
        )
    return provided


def _split_send_params(template: Template, params: list[str]) -> tuple[list[str], str | None]:
    body_params = _checked_params(template, params)
    button_index = _url_button_index(template)
    if button_index is None:
        return body_params, None
    if len(params) <= template.body_variable_count or not str(params[template.body_variable_count]).strip():
        raise HTTPException(
            status_code=400,
            detail=f"{template.name} needs a button URL suffix after the body params.",
        )
    return body_params, str(params[template.body_variable_count]).strip()


def _record_send(
    account: WhatsAppAccount,
    template: Template,
    phone: str,
    params: list[str],
    meta_response: dict,
) -> None:
    message = MessageRecord(
        id=f"msg:{short_id()}",
        client_id=account.client_id,
        whatsapp_account_id=account.id,
        contact_phone=phone,
        direction="outgoing",
        message_type="template",
        text=render_template_body(template.components, params),
        metadata={
            "sent_by": "whatsapp_template_api",
            "template": template_inbox_metadata(template, params),
            "meta_response": meta_response,
        },
        status="sent",
    )
    meta_messages = (meta_response or {}).get("messages") or []
    if meta_messages and meta_messages[0].get("id"):
        message.metadata["meta_message_id"] = meta_messages[0]["id"]
    save_message(message)
    update_message_after_send(message.id, "sent", message.metadata)
    existing = get_conversation_for_contact(account.id, phone)
    contact_name = ((existing.contact_name if existing else None) or "").strip() or customer_name_from_template_params(
        template.name, params
    )
    upsert_conversation_on_message(
        client_id=account.client_id,
        whatsapp_account_id=account.id,
        contact_phone=phone,
        text=f"📋 {template.name}",
        direction="outgoing",
        contact_name=contact_name,
        message_type="template",
        template_name=template.name,
    )
    upsert_contact(
        account.id,
        account.client_id,
        phone,
        name=contact_name,
        source="api",
    )


def send_plug_sales_template(body: WhatsAppTemplateSendIn) -> dict:
    phone = whatsapp_digits(body.mobile_number)
    account = _sales_account()
    template = _approved_template(account, body.template_name, body.language)
    params = _mapped_params(template.name, body.params)
    body_params, button_url_param = _split_send_params(template, params)
    meta_response = send_whatsapp_template_message(
        account.phone_number_id,
        phone,
        template.name,
        template.language,
        body_params or None,
        account.access_token,
        button_url_param=button_url_param,
        button_index=_url_button_index(template) or 0,
    )
    try:
        _record_send(account, template, phone, params, meta_response)
    except Exception as error:
        print(f"WHATSAPP TEMPLATE API INBOX RECORD ERROR ({phone}): {error}", flush=True)
    meta_id = ""
    messages = (meta_response or {}).get("messages") or []
    if messages:
        meta_id = messages[0].get("id") or ""
    return {
        "ok": True,
        "sent": True,
        "template_name": template.name,
        "language": template.language,
        "mobile_number": phone,
        "params": params,
        "meta_message_id": meta_id,
    }
