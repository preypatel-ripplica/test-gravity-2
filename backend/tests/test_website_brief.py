"""The website WhatsApp follow-up decides what to ask without calling a model."""

from backend.bot.website_brief import (
    classify_case,
    customer_phone,
    decide_action,
    next_need,
    opening_text,
)


def _lead(**extra):
    lead = {
        "last_step": "paid",
        "contact": {"name": "Prey Patel", "phone": "9876543210", "country_code": "+91"},
        "about": {},
        "extracted": [],
        "confirmed": [],
        "resources": [],
        "design": {},
    }
    lead.update(extra)
    return lead


def test_phone_adds_india_code():
    assert customer_phone(_lead()) == "919876543210"


def test_fresh_case_asks_for_a_way_to_learn_about_them():
    lead = _lead()
    assert classify_case(lead) == "fresh"
    assert next_need(lead) == "source"
    text = opening_text(lead)
    assert text["buttons"][0]["title"] == "I have a website"
    assert "Please tap" in text["text"]


def test_partial_case_names_what_is_already_known():
    lead = _lead(
        last_step="confirmed",
        about={"source": "website", "website_url": "https://clinic.example"},
        confirmed=[{"label": "Name", "value": "Jain Pain Clinic"}],
    )
    assert classify_case(lead) == "partial"
    assert next_need(lead) == "resources"
    text = opening_text(lead)
    assert "Jain Pain Clinic" in text
    assert "skip" in text


def test_complete_case_says_which_details_were_used():
    lead = _lead(
        last_step="ready",
        about={"source": "website", "website_url": "https://clinic.example"},
        confirmed=[{"label": "Name", "value": "Jain Pain Clinic"}],
        design={"reference_url": "https://liked.example", "notes": "calm colours"},
        resources=[{"url": "https://files/logo.png", "kind": "logo"}],
    )
    assert classify_case(lead) == "complete"
    text = opening_text(lead)
    assert "We've started your website." in text
    assert "Jain Pain Clinic" in text
    assert "https://liked.example" in text


def test_saying_they_have_a_website_asks_for_the_link():
    action = decide_action("source", "i already have website.", "text")
    assert action["kind"] == "ask_link"


def test_continue_opens_the_chat_and_a_link_is_a_website():
    assert decide_action("awaiting_reply", "Continue", "button")["kind"] == "open"
    action = decide_action("source", "our site is https://clinic.example", "text")
    assert action["kind"] == "website"
    assert action["url"] == "https://clinic.example"


def test_yes_confirms_and_skip_skips_files():
    assert decide_action("confirm", "yes", "text")["kind"] == "confirm"
    assert decide_action("resources", "skip", "text")["kind"] == "skip"
    assert decide_action("resources", "photo", "image")["kind"] == "file"
