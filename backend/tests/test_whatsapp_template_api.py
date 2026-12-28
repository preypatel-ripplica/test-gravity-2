"""Backend-to-backend WhatsApp template send from Plug-sales."""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.bot.models import Client, Template, WhatsAppAccount
from backend.bot.whatsapp_template_api import (
    WhatsAppTemplateSendIn,
    send_plug_sales_template,
    whatsapp_digits,
)
from backend.main import config as main_config
from backend.tg.plug.routes import router as plug_router


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setattr(main_config, "WHATSAPP_TEMPLATE_API_SECRET", "template-secret")
    monkeypatch.setattr(main_config, "WEBSITE_LEAD_SECRET", "workify-secret")


def _account() -> WhatsAppAccount:
    return WhatsAppAccount(
        id="wa-sales",
        client_id="client-sales",
        name="Plug sales",
        phone_number_id="pn-sales",
        access_token="token",
        status="connected",
    )


def _template(**overrides) -> Template:
    data = {
        "id": "tmpl-1",
        "client_id": "client-sales",
        "whatsapp_account_id": "wa-sales",
        "waba_id": "waba-sales",
        "name": "hello_world",
        "language": "en",
        "category": "UTILITY",
        "components": [{"type": "BODY", "text": "Hello {{1}}"}],
        "body_variable_count": 1,
        "status": "APPROVED",
    }
    data.update(overrides)
    return Template(**data)


def test_mobile_number_keeps_digits_only():
    assert whatsapp_digits("+91 98765 43210") == "919876543210"


def test_mobile_number_rejects_a_short_value():
    with pytest.raises(HTTPException):
        whatsapp_digits("123")


def test_send_uses_plug_sales_and_returns_meta_id(monkeypatch):
    from backend.bot import whatsapp_template_api as api

    recorded = {}

    monkeypatch.setattr(api, "get_client_by_username", lambda username: Client(
        id="client-sales", name="Plug sales", username=username, status="active",
    ))
    monkeypatch.setattr(api, "list_whatsapp_accounts_for_client", lambda client_id: [_account()])
    monkeypatch.setattr(api, "get_template", lambda account_id, name, language: _template())
    monkeypatch.setattr(api, "list_templates_for_account", lambda account_id: [])
    monkeypatch.setattr(
        api,
        "send_whatsapp_template_message",
        lambda *args, **kwargs: {"messages": [{"id": "wamid.1"}]},
    )
    monkeypatch.setattr(api, "_record_send", lambda *args, **kwargs: recorded.setdefault("ok", True))

    result = send_plug_sales_template(WhatsAppTemplateSendIn(
        template_name="hello_world",
        mobile_number="+91 98765 43210",
        params=["Riya"],
    ))

    assert result["sent"] is True
    assert result["mobile_number"] == "919876543210"
    assert result["params"] == ["Riya"]
    assert result["meta_message_id"] == "wamid.1"
    assert recorded["ok"] is True


def test_send_rejects_missing_params(monkeypatch):
    from backend.bot import whatsapp_template_api as api

    monkeypatch.setattr(api, "get_client_by_username", lambda username: Client(
        id="client-sales", name="Plug sales", username=username, status="active",
    ))
    monkeypatch.setattr(api, "list_whatsapp_accounts_for_client", lambda client_id: [_account()])
    monkeypatch.setattr(api, "get_template", lambda account_id, name, language: _template())
    monkeypatch.setattr(api, "list_templates_for_account", lambda account_id: [])

    with pytest.raises(HTTPException) as error:
        send_plug_sales_template(WhatsAppTemplateSendIn(
            template_name="hello_world",
            mobile_number="919876543210",
            params=[],
        ))
    assert error.value.status_code == 400


def test_new_lead_update_maps_workify_params(monkeypatch):
    from backend.bot import whatsapp_template_api as api

    sent = {}

    monkeypatch.setattr(api, "get_client_by_username", lambda username: Client(
        id="client-sales", name="Plug sales", username=username, status="active",
    ))
    monkeypatch.setattr(api, "list_whatsapp_accounts_for_client", lambda client_id: [_account()])
    monkeypatch.setattr(api, "get_template", lambda account_id, name, language: None)
    monkeypatch.setattr(api, "list_templates_for_account", lambda account_id: [])

    def fake_send(phone_number_id, to_phone, template_name, language, body_params, access_token, **kwargs):
        sent["to"] = to_phone
        sent["template_name"] = template_name
        sent["language"] = language
        sent["params"] = body_params
        sent["button_url_param"] = kwargs.get("button_url_param")
        return {"messages": [{"id": "wamid.lead"}]}

    monkeypatch.setattr(api, "send_whatsapp_template_message", fake_send)
    monkeypatch.setattr(api, "_record_send", lambda *args, **kwargs: None)

    result = send_plug_sales_template(WhatsAppTemplateSendIn(
        template_name="new_lead_update",
        mobile_number="+91 82876 93429",
        params=["Meta", "Prey Patel", "8238899373"],
    ))

    assert result["sent"] is True
    assert sent["to"] == "918238899373"
    assert sent["template_name"] == "new_lead_update"
    assert sent["language"] == "en"
    assert sent["params"] == ["Meta", "Prey Patel", "8238899373"]
    assert sent["button_url_param"] is None


def test_new_lead_update_requires_source_name_and_mobile(monkeypatch):
    from backend.bot import whatsapp_template_api as api

    monkeypatch.setattr(api, "get_client_by_username", lambda username: Client(
        id="client-sales", name="Plug sales", username=username, status="active",
    ))
    monkeypatch.setattr(api, "list_whatsapp_accounts_for_client", lambda client_id: [_account()])
    monkeypatch.setattr(api, "get_template", lambda account_id, name, language: None)
    monkeypatch.setattr(api, "list_templates_for_account", lambda account_id: [])

    with pytest.raises(HTTPException) as error:
        send_plug_sales_template(WhatsAppTemplateSendIn(
            template_name="new_lead_update",
            mobile_number="918287693429",
            params=["Meta", "Prey Patel"],
        ))
    assert error.value.status_code == 400


def test_pick_slot_msg_maps_body_and_button(monkeypatch):
    from backend.bot import whatsapp_template_api as api

    sent = {}

    monkeypatch.setattr(api, "get_client_by_username", lambda username: Client(
        id="client-sales", name="Plug sales", username=username, status="active",
    ))
    monkeypatch.setattr(api, "list_whatsapp_accounts_for_client", lambda client_id: [_account()])
    monkeypatch.setattr(api, "get_template", lambda account_id, name, language: None)
    monkeypatch.setattr(api, "list_templates_for_account", lambda account_id: [])

    def fake_send(phone_number_id, to_phone, template_name, language, body_params, access_token, **kwargs):
        sent["to"] = to_phone
        sent["template_name"] = template_name
        sent["params"] = body_params
        sent["button_url_param"] = kwargs.get("button_url_param")
        sent["button_index"] = kwargs.get("button_index")
        return {"messages": [{"id": "wamid.slot"}]}

    monkeypatch.setattr(api, "send_whatsapp_template_message", fake_send)
    monkeypatch.setattr(api, "_record_send", lambda *args, **kwargs: None)

    result = send_plug_sales_template(WhatsAppTemplateSendIn(
        template_name="pick_slot_msg",
        mobile_number="+91 98765 43210",
        params=["Himanshu", "499", "confirmed?token=601bfe2a-b1c4-43a6-8ec4-9cef416b7cbc"],
    ))

    assert result["sent"] is True
    assert sent["to"] == "918238899373"
    assert sent["template_name"] == "pick_slot_msg"
    assert sent["params"] == ["Himanshu", "499"]
    assert sent["button_url_param"] == "confirmed?token=601bfe2a-b1c4-43a6-8ec4-9cef416b7cbc"
    assert sent["button_index"] == 0


def test_pick_slot_msg_requires_the_button_suffix(monkeypatch):
    from backend.bot import whatsapp_template_api as api

    monkeypatch.setattr(api, "get_client_by_username", lambda username: Client(
        id="client-sales", name="Plug sales", username=username, status="active",
    ))
    monkeypatch.setattr(api, "list_whatsapp_accounts_for_client", lambda client_id: [_account()])
    monkeypatch.setattr(api, "get_template", lambda account_id, name, language: None)
    monkeypatch.setattr(api, "list_templates_for_account", lambda account_id: [])

    with pytest.raises(HTTPException) as error:
        send_plug_sales_template(WhatsAppTemplateSendIn(
            template_name="pick_slot_msg",
            mobile_number="919876543210",
            params=["Himanshu", "499"],
        ))
    assert error.value.status_code == 400


def test_template_payload_includes_url_button(monkeypatch):
    from backend.bot import whatsapp_service

    captured = {}

    def fake_post(phone_number_id, payload, access_token, error_message):
        captured["payload"] = payload
        return {"messages": [{"id": "wamid.payload"}]}

    monkeypatch.setattr(whatsapp_service, "_post_to_meta", fake_post)
    whatsapp_service.send_whatsapp_template_message(
        "pn-sales",
        "919876543210",
        "pick_slot_msg",
        "en",
        ["Himanshu", "499"],
        "token",
        button_url_param="confirmed?token=601bfe2a-b1c4-43a6-8ec4-9cef416b7cbc",
    )
    components = captured["payload"]["template"]["components"]
    assert components[0]["type"] == "body"
    assert components[1] == {
        "type": "button",
        "sub_type": "url",
        "index": "0",
        "parameters": [{"type": "text", "text": "confirmed?token=601bfe2a-b1c4-43a6-8ec4-9cef416b7cbc"}],
    }


def test_slot_confirmation_maps_workify_params(monkeypatch):
    from backend.bot import whatsapp_template_api as api

    sent = {}

    monkeypatch.setattr(api, "get_client_by_username", lambda username: Client(
        id="client-sales", name="Plug sales", username=username, status="active",
    ))
    monkeypatch.setattr(api, "list_whatsapp_accounts_for_client", lambda client_id: [_account()])
    monkeypatch.setattr(api, "get_template", lambda account_id, name, language: None)
    monkeypatch.setattr(api, "list_templates_for_account", lambda account_id: [])

    def fake_send(phone_number_id, to_phone, template_name, language, body_params, access_token, **kwargs):
        sent["to"] = to_phone
        sent["template_name"] = template_name
        sent["language"] = language
        sent["params"] = body_params
        sent["button_url_param"] = kwargs.get("button_url_param")
        return {"messages": [{"id": "wamid.slotconf"}]}

    monkeypatch.setattr(api, "send_whatsapp_template_message", fake_send)
    monkeypatch.setattr(api, "_record_send", lambda *args, **kwargs: None)

    result = send_plug_sales_template(WhatsAppTemplateSendIn(
        template_name="slot_confirmation",
        mobile_number="+91 98765 43210",
        params=["Himanshu", "3:30 pm today", "https://meet.google.com/dyp-ihgt-hyd"],
    ))

    assert result["sent"] is True
    assert sent["to"] == "918238899373"
    assert sent["template_name"] == "slot_confirmation"
    assert sent["language"] == "en"
    assert sent["params"] == ["Himanshu", "3:30 pm today", "https://meet.google.com/dyp-ihgt-hyd"]
    assert sent["button_url_param"] is None


def test_slot_confirmation_requires_name_slot_and_meet_url(monkeypatch):
    from backend.bot import whatsapp_template_api as api

    monkeypatch.setattr(api, "get_client_by_username", lambda username: Client(
        id="client-sales", name="Plug sales", username=username, status="active",
    ))
    monkeypatch.setattr(api, "list_whatsapp_accounts_for_client", lambda client_id: [_account()])
    monkeypatch.setattr(api, "get_template", lambda account_id, name, language: None)
    monkeypatch.setattr(api, "list_templates_for_account", lambda account_id: [])

    with pytest.raises(HTTPException) as error:
        send_plug_sales_template(WhatsAppTemplateSendIn(
            template_name="slot_confirmation",
            mobile_number="919876543210",
            params=["Himanshu", "3:30 pm today"],
        ))
    assert error.value.status_code == 400


def test_endpoint_requires_the_bearer_and_sends(monkeypatch):
    from backend.tg.plug import routes as plug_routes

    monkeypatch.setattr(plug_routes, "send_plug_sales_template", lambda body: {
        "ok": True,
        "sent": True,
        "template_name": body.template_name,
        "language": body.language,
        "mobile_number": "919876543210",
        "params": body.params,
        "meta_message_id": "wamid.1",
    })
    app = FastAPI()
    app.include_router(plug_router)
    client = TestClient(app)
    payload = {
        "template_name": "hello_world",
        "mobile_number": "+91 98765 43210",
        "params": ["Riya"],
    }

    missing = client.post("/plug/whatsapp.template.send", json=payload)
    assert missing.status_code == 401

    ok = client.post(
        "/plug/whatsapp.template.send",
        headers={"Authorization": "Bearer template-secret"},
        json=payload,
    )
    assert ok.status_code == 200
    assert ok.json()["sent"] is True
    assert ok.json()["template_name"] == "hello_world"

    workify = client.post(
        "/plug/whatsapp.template.send",
        headers={"Authorization": "Bearer workify-secret"},
        json=payload,
    )
    assert workify.status_code == 200
