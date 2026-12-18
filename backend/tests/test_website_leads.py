"""Website lead intake: store the contact and send the template immediately."""

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.bot import website_leads
from backend.bot.website_leads import (
    WebsiteLeadIn,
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
        for doc in self.docs.values():
            if query.get("id") and doc.get("id") != query["id"]:
                continue
            phone = query.get("whatsapp.phone")
            if phone and (doc.get("whatsapp") or {}).get("phone") != phone:
                continue
            contact_phone = query.get("contact.phone")
            if contact_phone and (doc.get("contact") or {}).get("phone") != contact_phone:
                continue
            if query.get("id") or phone or contact_phone:
                return dict(doc)
        return None

    def replace_one(self, query, doc, upsert=False):
        self.docs[query["id"]] = dict(doc)

    def update_one(self, query, update):
        doc = self.docs.get(query.get("id"))
        if not doc:
            return
        for key, value in (update.get("$set") or {}).items():
            parts = key.split(".")
            target = doc
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = value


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


def test_create_stores_the_brief_and_sends_website_brief_start(monkeypatch):
    from backend.bot import website_brief

    store = _Leads()
    monkeypatch.setattr(website_brief, "_leads", lambda: store)

    def fake_send():
        doc = next(iter(store.docs.values()))
        doc.setdefault("whatsapp", {})
        doc["whatsapp"]["status"] = "sent"
        doc["whatsapp"]["template_name"] = "website_brief_start"
        doc["whatsapp"]["template_sent_at"] = "2026-12-18T00:00:00+00:00"
        return {"status": "sent", "lead_id": doc["id"]}

    monkeypatch.setattr(website_brief, "send_due_template", fake_send)
    result = create_website_lead(_lead())

    assert result["template_sent"] is True
    assert result["already_exists"] is False
    saved = store.docs[result["id"]]
    assert saved["contact"]["email"] == "riya@example.com"
    assert saved["about"]["website_url"] == "https://riya.example"
    assert saved["whatsapp"]["template_name"] == "website_brief_start"
    assert saved["last_step"] == "paid"

    again = create_website_lead(_lead(current_website="https://other.example"))
    assert again["already_exists"] is True
    assert again["id"] == result["id"]
    assert store.docs[result["id"]]["about"]["website_url"] == "https://other.example"


def test_a_fresh_lead_is_not_treated_as_already_briefed():
    from backend.bot.website_brief import classify_case

    assert classify_case({
        "last_step": "paid",
        "about": {},
        "extracted": [],
        "confirmed": [],
        "design": {},
    }) == "fresh"


def test_endpoint_requires_the_bearer_and_returns_201(monkeypatch):
    from backend.tg.plug import routes as plug_routes

    monkeypatch.setattr(plug_routes, "create_website_lead", lambda body: {
        "id": "wlead:abc",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "template_sent": True,
        "already_exists": False,
    })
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
    assert ok.json()["template_sent"] is True
