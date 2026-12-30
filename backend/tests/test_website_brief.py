"""The onboarding agent waits for tool evidence, and code only blocks a false save."""

from types import SimpleNamespace

from backend.bot.website_brief import (
    HANDOFF_TEXT,
    HISTORY_TURNS,
    OUT_OF_SCOPE_TEXT,
    SOURCE_BUTTONS,
    SOURCE_TEXT,
    YES_BUTTONS,
    _agent_turn,
    _find_website,
    _apply_stuck_handoff,
    _handoff_followup,
    _out_of_scope,
    _page_signals,
    _run_tool,
    _stuck_handoff_text,
    _website_attempt,
    _whatsapp_text,
    classify_case,
    customer_phone,
    next_need,
)


class _Leads:
    def __init__(self, doc):
        self.doc = doc

    def find_one(self, query):
        if query.get("id") and query.get("id") != self.doc.get("id"):
            return None
        return self.doc

    def update_one(self, query, update):
        if query.get("id") != self.doc.get("id"):
            return
        for key, value in (update.get("$set") or {}).items():
            parts = key.split(".")
            target = self.doc
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = value
        pushed = update.get("$push") or {}
        for key, value in pushed.items():
            parts = key.split(".")
            target = self.doc
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            bucket = target.setdefault(parts[-1], [])
            if isinstance(value, dict) and "$each" in value:
                bucket.extend(value.get("$each") or [])
                slice_at = value.get("$slice")
                if isinstance(slice_at, int):
                    target[parts[-1]] = bucket[slice_at:]
            else:
                bucket.append(value)


def _lead(**extra):
    lead = {
        "id": "wlead:test",
        "last_step": "paid",
        "contact": {"name": "Prey Patel", "phone": "9876543210", "country_code": "+91", "email": "prey@example.com"},
        "about": {},
        "extracted": [],
        "confirmed": [],
        "resources": [],
        "design": {},
        "whatsapp": {"history": [{"role": "assistant", "content": "We've started building your website."}], "stage": "awaiting_reply"},
    }
    lead.update(extra)
    return lead


def _call(name, arguments="{}", call_id="call_1"):
    return SimpleNamespace(type="function_call", name=name, arguments=arguments, call_id=call_id)


def _response(*, text="", calls=None, response_id="resp_1"):
    output = list(calls or [])
    if text:
        output.append(SimpleNamespace(type="message", content=[SimpleNamespace(text=text)]))
    return SimpleNamespace(id=response_id, output=output, output_text=text)


def test_phone_adds_india_code():
    assert customer_phone(_lead()) == "919876543210"


def test_fresh_case_still_needs_a_source():
    lead = _lead()
    assert classify_case(lead) == "fresh"
    assert next_need(lead) == "source"


def test_a_bare_name_is_tried_as_that_website(monkeypatch):
    monkeypatch.setattr("backend.bot.website_facts._public_host", lambda host: host in {"northwind.com", "mayoclinic.com"})
    assert _website_attempt("northwind")["url"] == "https://northwind.com"
    assert _website_attempt("missingshop")["loaded"] is False
    assert _website_attempt("mayoclinic")["url"] == "https://mayoclinic.com"
    assert _website_attempt("for content can you take mayoclinic") == {}
    monkeypatch.setattr("backend.bot.website_facts._public_host", lambda host: host == "dranilraheja.com")
    assert _website_attempt("dr anilraheja")["url"] == "https://dranilraheja.com"


def test_a_missing_website_returns_the_address_that_was_tried(monkeypatch):
    store = _Leads(_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    monkeypatch.setattr("backend.bot.website_facts._public_host", lambda host: False)
    monkeypatch.setattr("backend.bot.website_brief._find_website", lambda name: "")
    result = _run_tool(store.doc, "lookup_business", {"query": "missingshop", "source": "website"}, "missingshop")
    assert "https://missingshop.com" in result
    assert '"loaded": false' in result
    assert store.doc.get("extracted") == []


def test_a_misspelled_website_name_can_still_find_the_close_site(monkeypatch):
    monkeypatch.setattr(
        "backend.bot.website_brief._search_urls",
        lambda query: ["https://www.drvikrambaruakaushik.com/", "https://shalbyinternational.com/doctors/dr-vikram-kaushik"],
    )
    monkeypatch.setattr("backend.bot.website_facts._public_host", lambda host: host == "drvikrambaruakaushik.com")
    assert _find_website("drvikarmbaruakaushik") == "https://drvikrambaruakaushik.com"
    assert _find_website("drvikrambarua") == "https://drvikrambaruakaushik.com"


def test_whatsapp_bold_uses_one_asterisk():
    assert _whatsapp_text("I found **https://drvikrambaruakaushik.com**.") == "I found *https://drvikrambaruakaushik.com*."


def test_handoff_pauses_instead_of_answering_again(monkeypatch):
    lead = _lead()
    lead["whatsapp"]["wants_human"] = True
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    assert _handoff_followup(store.doc) == ""
    assert _agent_turn(store.doc, "hello again", "text", None) == ""


def test_an_incomplete_website_name_asks_from_the_found_address(monkeypatch):
    store = _Leads(_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    monkeypatch.setattr("backend.bot.website_facts._public_host", lambda host: host == "drvikrambaruakaushik.com")
    monkeypatch.setattr("backend.bot.website_brief._find_website", lambda name: "https://drvikrambaruakaushik.com")
    opened = []

    def fake_read(lead, source, **fields):
        opened.append(fields.get("website_url") or "")
        return {"source": source, "tried": fields.get("website_url"), "loaded": True, "facts": []}

    monkeypatch.setattr("backend.bot.website_brief._read_business", fake_read)
    result = _run_tool(store.doc, "lookup_business", {"query": "drvikrambarua", "source": "website"}, "drvikrambarua")
    assert opened == ["https://drvikrambaruakaushik.com"]
    assert "https://drvikrambarua.com" in result
    assert '"needs_website_confirm": true' in result


def test_a_website_lookup_does_not_open_a_search_result(monkeypatch):
    store = _Leads(_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    monkeypatch.setattr("backend.bot.website_facts._public_host", lambda host: host == "mayoclinic.com")
    opened = []

    def fake_read(lead, source, **fields):
        opened.append(fields.get("website_url") or "")
        return {"source": source, "tried": fields.get("website_url"), "loaded": True, "facts": []}

    monkeypatch.setattr("backend.bot.website_brief._read_business", fake_read)
    result = _run_tool(
        store.doc,
        "lookup_business",
        {"query": "mayoclinic", "source": "website"},
        "for content can you take mayoclinic",
    )
    assert opened == ["https://mayoclinic.com"]
    assert "wikipedia" not in result.casefold()


def test_history_keeps_more_than_forty_turns():
    assert HISTORY_TURNS > 40
    store = _Leads(_lead())
    for index in range(45):
        store.update_one(
            {"id": "wlead:test"},
            {"$push": {"whatsapp.history": {"$each": [{"role": "user", "content": f"turn {index}"}], "$slice": -HISTORY_TURNS}}},
        )
    assert len(store.doc["whatsapp"]["history"]) == 46


def test_first_reply_explains_why_and_gives_three_ways(monkeypatch):
    store = _Leads(_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)

    def fake_luna(**kwargs):
        return _response(text=SOURCE_TEXT)

    monkeypatch.setattr("backend.bot.website_brief._luna_create", fake_luna)
    reply = _agent_turn(store.doc, "continue", "text", None)
    assert reply["text"] == SOURCE_TEXT
    assert [button["title"] for button in reply["buttons"]] == ["Website", "Google Business", "I'll tell you"]
    assert "Manual" not in reply["text"]
    assert reply["buttons"] == SOURCE_BUTTONS
    assert "website content" in reply["text"]


def test_i_have_website_is_answered_by_the_agent(monkeypatch):
    lead = _lead()
    lead["whatsapp"]["history"].append({"role": "assistant", "content": SOURCE_TEXT})
    lead["whatsapp"]["history"].append({"role": "user", "content": "i have website"})
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)

    def fake_luna(**kwargs):
        return _response(text="Please send your website name.")

    monkeypatch.setattr("backend.bot.website_brief._luna_create", fake_luna)
    reply = _agent_turn(store.doc, "i have website", "text", None)
    assert reply == "Please send your website name."


def test_agent_waits_for_the_lookup_before_it_replies(monkeypatch):
    store = _Leads(_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    calls = []
    reads = []

    def fake_luna(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            assert "previous_response_id" not in kwargs
            assert kwargs["input"][-1]["content"] == "my website is northwind"
            assert "Saved lead state" in kwargs["instructions"]
            assert reads == []
            return _response(calls=[_call("lookup_business", '{"query":"northwind","source":"website"}')])
        assert reads == ["https://northwind.com"]
        assert "northwind.com" in kwargs["input"][0]["output"]
        return _response(text="I read https://northwind.com. Please check the city.", response_id="resp_2")

    def fake_read(lead, source, **fields):
        reads.append(fields.get("website_url") or "")
        return {"source": source, "tried": fields.get("website_url"), "loaded": True, "facts": [{"label": "Name", "value": "Northwind"}]}

    monkeypatch.setattr("backend.bot.website_brief._luna_create", fake_luna)
    monkeypatch.setattr("backend.bot.website_brief._read_business", fake_read)
    monkeypatch.setattr("backend.bot.website_facts._public_host", lambda host: host == "northwind.com")

    reply = _agent_turn(store.doc, "my website is northwind", "text", None)
    assert reply == "I read https://northwind.com. Please check the city."
    assert len(calls) == 2
    assert reads == ["https://northwind.com"]


def test_an_invented_fact_is_not_saved(monkeypatch):
    lead = _lead(extracted=[{"label": "City", "value": "Jaipur"}])
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    _run_tool(store.doc, "save_facts", {"facts": [{"label": "City", "value": "Paris"}]}, "the city is Jaipur")
    cities = [row["value"] for row in store.doc["extracted"] if row["label"] == "City"]
    assert cities == ["Jaipur"]


def test_a_spoken_correction_is_saved(monkeypatch):
    lead = _lead(extracted=[{"label": "City", "value": "Jaipur"}, {"label": "Name", "value": "Northwind"}])
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    _run_tool(
        store.doc,
        "save_facts",
        {"facts": [{"label": "City", "value": "Delhi"}, {"label": "Name", "value": "Northwind"}]},
        "City should be delhi",
    )
    cities = [row["value"] for row in store.doc["extracted"] if row["label"] == "City"]
    assert cities == ["Delhi"]


def test_failed_google_lookup_does_not_count_as_a_source():
    from backend.bot.website_brief import has_source

    lead = _lead(about={"source": "google", "listing_name": "Dr Anuj Singh"})
    lead["whatsapp"]["last_lookup"] = {"source": "google", "loaded": False, "facts": []}
    assert has_source(lead) is False
    assert next_need(lead) == "source"


def test_natural_agreement_can_confirm_facts(monkeypatch):
    lead = _lead(extracted=[{"label": "Name", "value": "Northwind"}])
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    result = _run_tool(store.doc, "confirm_facts", {}, "looks good")
    assert '"confirmed": true' in result


def test_a_doctor_name_is_not_treated_as_a_website():
    from backend.bot.website_brief import _first_url

    assert _first_url("Dr.Anuj Singh orthopaedic kneesurgeon") == ""
    assert _first_url("northwind.com") == "https://northwind.com"


def test_google_lookup_keeps_a_dotted_doctor_name(monkeypatch):
    store = _Leads(_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    seen = []

    def fake_read(lead, source, **fields):
        seen.append((source, fields.get("listing_name") or ""))
        return {"source": source, "tried": fields.get("listing_name"), "loaded": True, "facts": [{"label": "Name", "value": "Dr. Anuj Singh"}]}

    monkeypatch.setattr("backend.bot.website_brief._read_business", fake_read)
    result = _run_tool(
        store.doc,
        "lookup_business",
        {"query": "Dr.Anuj Singh orthopaedic kneesurgeon", "source": "google"},
        "Dr.Anuj Singh orthopaedic kneesurgeon",
    )
    assert seen == [("google", "Dr.Anuj Singh orthopaedic kneesurgeon")]
    assert "Dr. Anuj Singh" in result
    assert "https://Dr.Anuj" not in result


def test_skip_design_lets_the_brief_start(monkeypatch):
    from backend.website_build.pipeline import compile_lead_brief

    lead = _lead(
        about={"source": "google", "listing_name": "Northwind Clinic"},
        extracted=[{"label": "Name", "value": "Northwind Clinic"}],
        confirmed=[{"label": "Name", "value": "Northwind Clinic"}],
        last_step="resources",
    )
    lead["whatsapp"]["resources_done"] = True
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    skipped = _run_tool(store.doc, "skip_design", {}, "skip")
    assert '"skipped": true' in skipped
    assert next_need(store.doc) == "build"
    compiled = compile_lead_brief(store.doc)
    assert compiled["ok"] is True


def test_a_common_doctor_name_can_be_ambiguous():
    from backend.bot.website_facts import listing_ambiguous, listing_candidates, underspecified_listing

    candidates = listing_candidates([
        "https://ramskinclinic.in/dr-anuj-singh/",
        "https://www.hipandkneecenter.in/hipandkneecenter",
    ])
    assert underspecified_listing("Dr Anuj Singh")
    assert not underspecified_listing("Dr.Anuj Singh orthopaedic kneesurgeon")
    assert listing_ambiguous("I found multiple doctors named Dr. Anuj Singh in Chennai and Mumbai.", candidates)
    assert not listing_ambiguous(
        "Dr. Anuj Singh is an orthopaedic surgeon in Mumbai.",
        listing_candidates([
            "https://www.hipandkneecenter.in/hipandkneecenter",
            "https://mumbai96.com/malad-west/ortho-doctors/dr-anuj-singh",
        ]),
    )


def test_search_block_page_is_detected():
    from backend.bot.website_facts import search_blocked

    assert search_blocked("Unfortunately, bots use DuckDuckGo too. Please complete the following challenge")
    assert search_blocked("Northwind Clinic Jaipur") is False


def test_confirm_waits_until_the_model_confirms(monkeypatch):
    lead = _lead(extracted=[{"label": "Name", "value": "Northwind"}])
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    monkeypatch.setattr(
        "backend.bot.website_brief._luna_create",
        lambda **kwargs: _response(text="Please tell me the correct city."),
    )
    reply = _agent_turn(store.doc, "the city is wrong", "text", None)
    assert reply == "Please tell me the correct city."
    assert store.doc["confirmed"] == []

    calls = {"count": 0}

    def fake_luna(**kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return _response(calls=[_call("confirm_facts")])
        return _response(text="Great, the details are confirmed.", response_id="resp_2")

    monkeypatch.setattr("backend.bot.website_brief._luna_create", fake_luna)
    monkeypatch.setattr(
        "backend.website_build.jobs.start_build_job",
        lambda lead_id, notify=None, resume=False: {"ok": True, "status": "building", "started": True},
    )
    _agent_turn(store.doc, "yes", "text", None)
    assert store.doc["confirmed"][0]["value"] == "Northwind"


def test_insurance_payment_wording_is_not_a_checkout_site():
    signals = _page_signals("Which insurance / payment options are accepted? Book an appointment.")
    assert signals["cart_checkout_or_payment"] is False
    assert _page_signals("Add to cart and checkout")["cart_checkout_or_payment"] is True
    assert _page_signals("Welcome to our online store")["commerce_site"] is True


def test_human_request_is_decided_by_the_model(monkeypatch):
    store = _Leads(_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    calls = {"count": 0}

    def fake_luna(**kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return _response(calls=[_call("handoff_human", '{"reason":"The customer asked for a person."}')])
        return _response(text=HANDOFF_TEXT, response_id="resp_2")

    monkeypatch.setattr("backend.bot.website_brief._luna_create", fake_luna)
    reply = _agent_turn(store.doc, "I need to talk to a human agent", "text", None)
    assert reply == HANDOFF_TEXT
    assert store.doc["whatsapp"]["wants_human"] is True
    assert calls["count"] == 2


def test_a_confirmed_shop_site_is_out_of_scope():
    lead = _lead(
        about={"source": "website", "website_url": "https://shop.example"},
        confirmed=[{"label": "Name", "value": "Shop"}],
    )
    lead["whatsapp"]["last_lookup"] = {
        "loaded": True,
        "signals": _page_signals("Add to cart and checkout"),
        "out_of_scope": True,
    }
    assert _out_of_scope(lead) is True
    assert "out of scope" in OUT_OF_SCOPE_TEXT.casefold()


def test_a_design_link_is_not_saved_as_the_current_website(monkeypatch):
    lead = _lead(
        about={"source": "website", "website_url": "https://northwind.com"},
        extracted=[{"label": "Name", "value": "Northwind"}],
        confirmed=[{"label": "Name", "value": "Northwind"}],
        resources=[{"filename": "logo.png", "kind": "logo"}],
        last_step="resources",
    )
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    monkeypatch.setattr(
        "backend.bot.website_brief._extract_facts",
        lambda source, **payload: ([{"label": "Name", "value": "Example"}], "Example clinic website", ""),
    )
    monkeypatch.setattr("backend.bot.website_facts._public_host", lambda host: host in {"example.com", "northwind.com", "dranilraheja.com"})
    result = _run_tool(store.doc, "lookup_business", {"query": "https://example.com", "source": "website"}, "https://example.com")
    assert "not saved as their current website" in result
    assert store.doc["about"]["website_url"] == "https://northwind.com"

    store.doc["whatsapp"]["resources_done"] = True
    store.doc["confirmed"] = []
    opened = []

    def fake_design(lead, url):
        opened.append(url)
        return {"source": "design", "tried": url, "loaded": True, "note": "This link was not saved as their current website."}

    monkeypatch.setattr("backend.bot.website_brief._read_design_reference", fake_design)
    result = _run_tool(store.doc, "lookup_business", {"query": "dr anilraheja", "source": "website"}, "dranilraheja")
    assert opened == ["https://dranilraheja.com"]
    assert store.doc["about"]["website_url"] == "https://northwind.com"
    assert "current website" not in result or "not saved as their current website" in result

    monkeypatch.setattr(
        "backend.bot.website_brief._extract_facts",
        lambda source, **payload: ([{"label": "Name", "value": "Example"}], "Example clinic website", ""),
    )
    result = _run_tool(store.doc, "save_design", {"url": "https://example.com"}, "https://example.com")
    assert '"saved": true' in result
    assert store.doc["design"]["reference_url"] == "https://example.com"
    assert store.doc["about"]["website_url"] == "https://northwind.com"


def test_stuck_conversation_hands_off_on_the_third_try(monkeypatch):
    lead = _lead()
    lead["whatsapp"]["source_choice"] = "website"
    lead["whatsapp"]["last_lookup"] = {"loaded": False, "found": "", "tried": "https://missingshop.com"}
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    first = {
        "id": lead["id"],
        "about": {},
        "extracted": [],
        "confirmed": [],
        "resources": [],
        "design": {},
        "whatsapp": {
            "source_choice": "website",
            "last_lookup": {"loaded": False, "found": "", "tried": "https://missingshop.com"},
        },
    }
    reply1 = _apply_stuck_handoff(first, store.doc, "Please send your website name again.")
    reply2 = _apply_stuck_handoff(first, store.doc, "Please send your website name again.")
    reply3 = _apply_stuck_handoff(first, store.doc, "Please send your website name again.")
    assert reply1 == "Please send your website name again."
    assert reply2 == "Please send your website name again."
    assert reply3 == _stuck_handoff_text(store.doc)
    assert "Plug team member" in reply3
    assert store.doc["whatsapp"]["wants_human"] is True


def test_confirm_reply_offers_a_yes_button(monkeypatch):
    lead = _lead(
        about={"source": "website", "website_url": "https://northwind.example"},
        extracted=[{"label": "Name", "value": "Northwind Clinic"}],
    )
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    monkeypatch.setattr(
        "backend.bot.website_brief._luna_create",
        lambda **kwargs: _response(text="Please check these details."),
    )
    reply = _agent_turn(store.doc, "please repeat the details", "text", None)
    assert reply["buttons"] == YES_BUTTONS
    assert not store.doc.get("confirmed")


def test_confirming_details_starts_the_build_without_skip(monkeypatch):
    from backend.bot.website_brief import build_started_text

    lead = _lead(
        about={"source": "website", "website_url": "https://northwind.example"},
        extracted=[{"label": "Name", "value": "Northwind Clinic"}],
        contact={"name": "Dr UMMED KUMAR, MBBS", "phone": "9876543210", "country_code": "+91", "email": "prey@example.com"},
    )
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    started = {}

    def fake_start(lead_id, notify=None, resume=False):
        started["lead_id"] = lead_id
        store.doc["build"] = {"status": "building", "approved": True}
        return {"ok": True, "status": "building", "started": True}

    calls = {"count": 0}

    def fake_luna(**kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return _response(calls=[_call("confirm_facts"), _call("start_build", call_id="call_2")])
        return _response(text=build_started_text(store.doc), response_id="resp_2")

    monkeypatch.setattr("backend.bot.website_brief._luna_create", fake_luna)
    monkeypatch.setattr("backend.website_build.jobs.start_build_job", fake_start)
    reply = _agent_turn(store.doc, "ok", "text", None)
    assert started["lead_id"] == "wlead:test"
    assert store.doc.get("confirmed")
    assert reply == build_started_text(store.doc)
    assert "Skip" not in reply
    assert "started building" in reply


def test_ok_during_the_build_does_not_start_a_second_build(monkeypatch):
    lead = _lead(
        about={"source": "website", "website_url": "https://northwind.example"},
        confirmed=[{"label": "Name", "value": "Northwind Clinic"}],
        build={"status": "building", "approved": True},
    )
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    starts = {"count": 0}

    def fake_start(lead_id, notify=None, resume=False):
        starts["count"] += 1
        return {"ok": True, "status": "building", "already_running": True}

    monkeypatch.setattr("backend.website_build.jobs.start_build_job", fake_start)
    monkeypatch.setattr(
        "backend.bot.website_brief._luna_create",
        lambda **kwargs: _response(text="The website is still building. I will share the preview link as soon as it is ready."),
    )
    reply = _agent_turn(store.doc, "ok", "text", None)
    assert reply == "The website is still building. I will share the preview link as soon as it is ready."
    assert starts["count"] == 0
    assert not (store.doc.get("build") or {}).get("pending_changes")


def test_a_suggestion_during_the_build_is_saved_for_one_revision(monkeypatch):
    lead = _lead(
        about={"source": "website", "website_url": "https://northwind.example"},
        confirmed=[{"label": "Name", "value": "Northwind Clinic"}],
        build={"status": "building", "approved": True},
    )
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    calls = {"count": 0}

    def fake_luna(**kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return _response(calls=[_call("note_change", '{"notes":"Please make the header blue"}')])
        return _response(text="Okay, we will make this change. I will share the preview link once it is ready.", response_id="resp_2")

    monkeypatch.setattr("backend.bot.website_brief._luna_create", fake_luna)
    reply = _agent_turn(store.doc, "Please make the header blue", "text", None)
    assert reply == "Okay, we will make this change. I will share the preview link once it is ready."
    assert store.doc["build"]["pending_changes"] == ["Please make the header blue"]


def test_preview_approval_and_domain_request_are_not_saved_as_changes(monkeypatch):
    lead = _lead(
        about={"source": "website", "website_url": "https://northwind.example"},
        confirmed=[{"label": "Name", "value": "Northwind Clinic"}],
        build={"status": "preview_ready", "preview_url": "https://northwind.pages.dev/", "approved": True},
    )
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    monkeypatch.setattr(
        "backend.bot.website_brief._luna_create",
        lambda **kwargs: _response(text="Glad it looks good. Tell me a convenient time to connect the domain."),
    )
    reply = _agent_turn(store.doc, "looks good, please connect my domain tomorrow 4pm", "text", None)
    assert "convenient time" in reply
    assert not (store.doc.get("build") or {}).get("pending_changes")


def test_preview_message_uses_the_customer_name_and_saved_url():
    from backend.bot.website_brief import preview_ready_text

    lead = _lead(contact={"name": "Dr UMMED KUMAR, MBBS (GOA MEDICAL COLLEGE)", "phone": "9876543210"})
    text = preview_ready_text(lead, "https://bhumika-clinic.pages.dev/")
    assert text.startswith("Hi Dr Ummed,")
    assert "https://bhumika-clinic.pages.dev/" in text
    assert "SEO-GEO agents soon" in text
    assert "convenient time" in text
    assert "The first preview is ready" not in text


def test_handoff_marks_the_lead_for_a_person(monkeypatch):
    store = _Leads(_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    result = _run_tool(store.doc, "handoff_human", {"reason": "customer asked for a person"}, "can I talk to someone")
    assert '"handoff": true' in result
    assert store.doc["whatsapp"]["wants_human"] is True
