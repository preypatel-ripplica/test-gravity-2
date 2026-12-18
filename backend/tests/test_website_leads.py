"""Website lead intake: store the contact and send the template immediately."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.bot import website_leads
from backend.bot.website_leads import (
    WebsiteLeadIn,
    attach_website_lead,
    create_website_lead,
    whatsapp_digits,
)
from backend.main import config as main_config
from backend.tg.plug.routes import router as plug_router


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setattr(main_config, "WEBSITE_LEAD_SECRET", "workify-secret")
    monkeypatch.setattr(main_config, "WEBSITE_LEAD_WHATSAPP_ACCOUNT_ID", "wa-1")
    monkeypatch.setattr(main_config, "WEBSITE_LEAD_TEMPLATE_NAME", "website_welcome")
    monkeypatch.setattr(main_config, "WEBSITE_LEAD_TEMPLATE_LANGUAGE", "en")


def test_phone_keeps_a_single_country_code():
    assert whatsapp_digits("91", "9876543210") == "919876543210"
    assert whatsapp_digits("+91", "09876543210") == "919876543210"
    assert whatsapp_digits("91", "919876543210") == "919876543210"


def test_phone_rejects_a_blank_number():
    with pytest.raises(HTTPException):
        whatsapp_digits("91", "   ")


class _Leads:
    def __init__(self):
        self.docs = {}

    def find_one(self, query):
        phone = query.get("whatsapp_phone")
        for doc in self.docs.values():
            if doc.get("whatsapp_phone") == phone:
                return dict(doc)
        return None

    def replace_one(self, query, doc, upsert=False):
        self.docs[query["id"]] = dict(doc)


def _lead(**overrides):
    body = {
        "name": "Riya Shah",
        "email": "riya@example.com",
        "phone": "9876543210",
        "country_code": "91",
        "current_website": "https://riya.example",
    }
    body.update(overrides)
    return WebsiteLeadIn(**body)


def test_create_stores_the_lead_and_sends_the_template(monkeypatch):
    store = _Leads()
    sent = {}
    monkeypatch.setattr(website_leads, "website_leads_collection", store)

    def fake_send(doc):
        sent["phone"] = doc["whatsapp_phone"]
        sent["name"] = doc["name"]
        return True, ""

    monkeypatch.setattr(website_leads, "send_opening_template", fake_send)
    result = create_website_lead(_lead())

    assert result["template_sent"] is True
    assert result["already_exists"] is False
    assert result["id"].startswith("wlead:")
    saved = store.docs[result["id"]]
    assert saved["email"] == "riya@example.com"
    assert saved["current_website"] == "https://riya.example"
    assert saved["whatsapp_phone"] == "919876543210"
    assert saved["template_status"] == "sent"
    assert isinstance(saved["created_at"], datetime)
    assert sent == {"phone": "919876543210", "name": "Riya Shah"}

    again = create_website_lead(_lead(current_website=""))
    assert again["already_exists"] is True
    assert again["id"] == result["id"]
    assert sent == {"phone": "919876543210", "name": "Riya Shah"}
    assert store.docs[result["id"]]["current_website"] == ""


def test_failed_template_is_stored_and_retried(monkeypatch):
    store = _Leads()
    calls = {"n": 0}
    monkeypatch.setattr(website_leads, "website_leads_collection", store)

    def fake_send(doc):
        calls["n"] += 1
        if calls["n"] == 1:
            return False, "template missing"
        return True, ""

    monkeypatch.setattr(website_leads, "send_opening_template", fake_send)
    first = create_website_lead(_lead())
    assert first["template_sent"] is False
    assert first["template_error"] == "template missing"
    assert store.docs[first["id"]]["template_status"] == "failed"

    second = create_website_lead(_lead())
    assert second["template_sent"] is True
    assert second["id"] == first["id"]
    assert "template_error" not in second
    assert calls["n"] == 2


def test_reply_run_receives_the_stored_website(monkeypatch):
    store = _Leads()
    monkeypatch.setattr(website_leads, "website_leads_collection", store)
    monkeypatch.setattr(website_leads, "send_opening_template", lambda doc: (True, ""))
    create_website_lead(_lead())

    run = SimpleNamespace(
        contact_phone="919876543210",
        variables={"contact": {"phone": "919876543210", "name": ""}},
    )
    attach_website_lead(run)
    assert run.variables["contact"]["name"] == "Riya Shah"
    assert run.variables["website"]["email"] == "riya@example.com"
    assert run.variables["website"]["current_website"] == "https://riya.example"


def test_endpoint_requires_the_bearer_and_returns_201(monkeypatch):
    store = _Leads()
    monkeypatch.setattr(website_leads, "website_leads_collection", store)
    monkeypatch.setattr(website_leads, "send_opening_template", lambda doc: (True, ""))
    app = FastAPI()
    app.include_router(plug_router)
    client = TestClient(app)

    missing = client.post("/plug/website.lead.create", json={
        "name": "Riya Shah",
        "email": "riya@example.com",
        "phone": "9876543210",
        "country_code": "91",
        "current_website": "",
    })
    assert missing.status_code == 401
    assert store.docs == {}

    ok = client.post(
        "/plug/website.lead.create",
        headers={"Authorization": "Bearer workify-secret"},
        json={
            "name": "Riya Shah",
            "email": "riya@example.com",
            "phone": "9876543210",
            "country_code": "91",
            "current_website": "",
        },
    )
    assert ok.status_code == 201
    body = ok.json()
    assert body["template_sent"] is True
    assert body["created_at"]
    assert store.docs[body["id"]]["created_at"].tzinfo == timezone.utc
