"""Reset one website lead and send the opening template again.

PYTHONPATH=. .venv/bin/python -m backend.bot.website_brief_reset
PYTHONPATH=. .venv/bin/python -m backend.bot.website_brief_reset 8238899373
"""

from __future__ import annotations

import sys

from backend.bot import website_brief
from backend.bot.storage import get_conversation_for_contact, set_conversation_bot_paused

DEFAULT_PHONE = "8238899373"


def _find_lead(phone: str) -> dict | None:
    variants = website_brief.phone_variants(phone)
    if not variants:
        return None
    return website_brief._leads().find_one(
        {
            "$or": [
                {"whatsapp.phone": {"$in": variants}},
                {"contact.phone": {"$in": variants}},
            ]
        },
        sort=[("created_at", -1)],
    )


def _send_opening(lead: dict) -> str:
    from backend.bot.models import MessageRecord
    from backend.bot.storage import save_message, upsert_conversation_on_message
    from backend.bot.utils import now_utc, short_id
    from backend.bot.whatsapp_service import send_whatsapp_template_message

    phone = website_brief.customer_phone(lead)
    client, account = website_brief._sales_account()
    if not phone or not client or not account:
        raise RuntimeError("Plug-sales WhatsApp account or phone is missing.")
    first = ((lead.get("contact") or {}).get("name") or "there").strip().split()[0] or "there"
    meta = send_whatsapp_template_message(
        phone_number_id=account.phone_number_id,
        to_phone=phone,
        template_name=website_brief.TEMPLATE_NAME,
        language=website_brief.TEMPLATE_LANGUAGE,
        body_params=[first],
        access_token=account.access_token,
    )
    meta_id = ""
    messages = meta.get("messages") if isinstance(meta, dict) else None
    if messages:
        meta_id = messages[0].get("id") or ""
    text = website_brief._template_body(lead)
    website_brief._save_fields(lead["id"], {
        "whatsapp.status": "sent",
        "whatsapp.template_name": website_brief.TEMPLATE_NAME,
        "whatsapp.template_id": website_brief.TEMPLATE_ID,
        "whatsapp.template_language": website_brief.TEMPLATE_LANGUAGE,
        "whatsapp.template_sent_at": website_brief._now(),
        "whatsapp.phone": phone,
        "whatsapp.case": "fresh",
        "whatsapp.stage": "awaiting_reply",
        "whatsapp.meta_message_id": meta_id,
        "whatsapp.history": [{"role": "assistant", "content": text}],
        "whatsapp.last_handled_at": website_brief._now(),
        "whatsapp.wants_human": False,
    })
    message = MessageRecord(
        id=f"msg:{short_id()}",
        client_id=client.id,
        whatsapp_account_id=account.id,
        contact_phone=phone,
        direction="outgoing",
        message_type="template",
        text=text,
        metadata={
            "template_name": website_brief.TEMPLATE_NAME,
            "template_id": website_brief.TEMPLATE_ID,
            "meta_message_id": meta_id,
            "template": website_brief._template_inbox_record(account, [first]),
        },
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
        template_name=website_brief.TEMPLATE_NAME,
    )
    conversation = get_conversation_for_contact(account.id, phone)
    if conversation:
        set_conversation_bot_paused(conversation.id, False)
    return text


def reset_website_brief(phone: str = DEFAULT_PHONE) -> dict:
    lead = _find_lead(phone)
    if not lead:
        raise RuntimeError(f"No website lead found for {phone}.")
    website_brief._leads().update_one(
        {"id": lead["id"]},
        {
            "$set": {
                "about": {},
                "extracted": [],
                "confirmed": [],
                "resources": [],
                "design": {},
                "last_step": "paid",
                "status": "paid",
                "updated_at": website_brief._now(),
                "whatsapp.stage": "awaiting_reply",
                "whatsapp.wants_human": False,
                "whatsapp.handoff_followups": 0,
                "whatsapp.stuck_count": 0,
                "whatsapp.stuck_need": "",
                "whatsapp.history": [],
                "whatsapp.last_handled_at": website_brief._now(),
            },
            "$unset": {
                "ready_at": "",
                "whatsapp.handoff_reason": "",
                "whatsapp.last_lookup": "",
                "whatsapp.last_design_lookup": "",
                "whatsapp.website_confirmed": "",
                "whatsapp.resources_done": "",
                "whatsapp.source_choice": "",
            },
        },
    )
    fresh = website_brief._leads().find_one({"id": lead["id"]}) or lead
    text = _send_opening(fresh)
    return {
        "lead_id": lead["id"],
        "phone": website_brief.customer_phone(fresh),
        "template": text,
    }


def main() -> None:
    phone = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PHONE
    result = reset_website_brief(phone)
    print(f"Reset {result['lead_id']} for {result['phone']}.")
    print("Opening WhatsApp template sent. Reply on that number to start again.")
    print(result["template"])


if __name__ == "__main__":
    main()
