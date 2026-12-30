"""Website build uses fake leads only. It never sends WhatsApp or touches live users."""

import json
from pathlib import Path

from backend.bot.website_brief import _run_tool, next_need
from backend.bot.website_facts import images_from_html
from backend.website_build.brief import brief_summary, compile_brief
from backend.website_build.gpt_html import (
    build_user_prompt,
    html_checks,
    parse_html_files,
    required_files,
)
from backend.website_build.pipeline import (
    approve_lead_direction,
    compile_lead_brief,
    propose_lead_direction,
    run_lead_build,
    save_lead_direction_notes,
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


def _ready_lead(**extra):
    lead = {
        "id": "wlead:buildtest",
        "last_step": "ready",
        "contact": {
            "name": "Northwind Clinic",
            "phone": "9876543210",
            "country_code": "+91",
            "email": "hello@northwind.example",
        },
        "about": {"source": "website", "website_url": "https://northwind.example"},
        "extracted": [],
        "confirmed": [
            {"label": "Name", "value": "Northwind Clinic"},
            {"label": "Phone", "value": "9876543210"},
            {"label": "City", "value": "Jaipur"},
            {"label": "About", "value": "Family clinic in Jaipur"},
            {"label": "Services", "value": "Dental care, Cleaning"},
        ],
        "resources": [
            {"kind": "logo", "url": "https://cdn.example/logo.png", "filename": "logo.png"},
            {"kind": "photo", "url": "https://cdn.example/clinic.jpg", "filename": "clinic.jpg"},
        ],
        "design": {"reference_url": "https://example.com", "notes": ""},
        "whatsapp": {"history": [], "stage": "direction"},
    }
    lead.update(extra)
    return lead


def _write_fake_site(brief, out_dir, direction=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = brief["business"]["name"]
    city = brief["business"]["city"]
    pages = {
        "index.html": f"<html>Home About Contact {name} {city} <a href='images/clinic.jpg'>photo</a></html>",
        "about.html": f"<html>About {name}</html>",
        "treatments.html": f"<html>Treatments {name}</html>",
        "blogs.html": "<html>Blogs <a href='blog-article-1.html'>one</a> <a href='blog-article-2.html'>two</a></html>",
        "blog-article-1.html": "<html>Article one</html>",
        "blog-article-2.html": "<html>Article two</html>",
        "contact.html": f"<html>Contact {brief['business']['phone']}</html>",
    }
    for filename, html in pages.items():
        (out_dir / filename).write_text(html, encoding="utf-8")
    images = out_dir / "images"
    images.mkdir(exist_ok=True)
    for item in (brief.get("media") or {}).get("photos") or []:
        local = Path(str(item.get("local_path") or ""))
        if local.is_file():
            (images / local.name).write_bytes(local.read_bytes())
    return {"files": sorted(pages), "usage": {}, "images": []}


def test_brief_uses_confirmed_facts_only():
    brief = compile_brief(_ready_lead())
    assert brief["business"]["name"] == "Northwind Clinic"
    assert brief["business"]["city"] == "Jaipur"
    assert brief["business"]["services"] == ["Dental care", "Cleaning"]
    assert brief["collections"]["treatments"][0]["title"] == "Dental care"
    assert brief["collections"]["blogs"] == []
    summary = brief_summary(brief)
    assert summary["source"]["website_url"] == "https://northwind.example"


def test_prompt_uses_brief_facts_and_required_pages():
    brief = compile_brief(_ready_lead())
    prompt = build_user_prompt(brief, {"summary": "A modern clinic website"})
    assert "Northwind Clinic" in prompt
    assert "Jaipur" in prompt
    assert "Dental care" in prompt
    assert "treatments.html" in prompt
    assert required_files(brief)[0] == "index.html"
    assert "contact.html" in required_files(brief)


def test_parse_html_files_reads_markers():
    raw = "===FILE: index.html===\n<!DOCTYPE html><html>Home</html>\n===FILE: about.html===\n<!DOCTYPE html><html>About</html>\n"
    files = parse_html_files(raw)
    assert files["index.html"].startswith("<!DOCTYPE html>")
    assert "About" in files["about.html"]


def test_direction_must_be_approved_before_build(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("WEBSITE_PUBLISH", "0")
    monkeypatch.setattr("backend.website_build.pipeline.generate_html_site", _write_fake_site)
    lead = _ready_lead()
    compiled = compile_lead_brief(lead)
    lead["build"] = compiled["fields"]["build"]
    proposed = propose_lead_direction(lead)
    lead["build"] = proposed["fields"]["build"]
    blocked = run_lead_build(lead, use_model=True)
    assert blocked["ok"] is False
    noted = save_lead_direction_notes(lead, "Use a warmer color")
    lead["build"] = noted["fields"]["build"]
    proposed = propose_lead_direction(lead, lead["build"]["direction_notes"])
    lead["build"] = proposed["fields"]["build"]
    approved = approve_lead_direction(lead)
    lead["build"] = approved["fields"]["build"]
    built = run_lead_build(lead, use_model=True)
    assert built["ok"] is True
    assert built["preview_url"].endswith("/wlead_buildtest/")
    home = Path(tmp_path, "wlead_buildtest", "out", "index.html").read_text(encoding="utf-8")
    assert "Northwind Clinic" in home
    assert "Jaipur" in home


def test_ready_lead_now_needs_a_build():
    assert next_need(_ready_lead()) == "build"


def test_confirmed_lead_without_a_design_reference_needs_a_build():
    lead = _ready_lead(design={})
    lead["whatsapp"]["resources_done"] = True
    assert next_need(lead) == "build"


def test_local_file_attach_stays_off_whatsapp(tmp_path, monkeypatch):
    from backend.bot.website_brief_chat import attach_local_file

    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path))
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"png")
    lead = _ready_lead()
    message = attach_local_file(lead, str(logo))
    assert "logo.png" in message
    assert lead["resources"][-1]["kind"] == "logo"
    assert Path(lead["resources"][-1]["local_path"]).is_file()


def test_local_preview_serves_attached_media(tmp_path, monkeypatch):
    from backend.website_build.local_preview import start_local_preview, stop_local_previews
    import urllib.request

    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("WEBSITE_PUBLISH", "0")
    monkeypatch.setattr("backend.website_build.pipeline.generate_html_site", _write_fake_site)
    photo = tmp_path / "clinic.jpg"
    photo.write_bytes(b"jpeg-bytes")
    lead = _ready_lead(resources=[{
        "kind": "photo",
        "url": "",
        "local_path": str(photo),
        "filename": "clinic.jpg",
    }])
    compiled = compile_lead_brief(lead)
    lead["build"] = compiled["fields"]["build"]
    proposed = propose_lead_direction(lead)
    lead["build"] = proposed["fields"]["build"]
    approved = approve_lead_direction(lead)
    lead["build"] = approved["fields"]["build"]
    built = run_lead_build(lead, use_model=True)
    assert built["ok"] is True
    try:
        url = start_local_preview(lead["id"])
        home = urllib.request.urlopen(url, timeout=5).read().decode("utf-8")
        assert "Northwind Clinic" in home
        media = urllib.request.urlopen(url + "images/clinic.jpg", timeout=5).read()
        assert media == b"jpeg-bytes"
        assert "images/clinic.jpg" in home
    finally:
        stop_local_previews()


def test_build_starts_after_facts_are_confirmed(monkeypatch):
    store = _Leads(_ready_lead())
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    started = {}

    def fake_start(lead_id, notify=None, resume=False):
        started["lead_id"] = lead_id
        return {"ok": True, "status": "building", "started": True}

    monkeypatch.setattr("backend.website_build.jobs.start_build_job", fake_start)
    result = json.loads(_run_tool(store.doc, "start_build", {}, "ok"))
    assert result["ok"] is True
    assert result["status"] == "building"
    assert started["lead_id"] == "wlead:buildtest"


def test_brief_reads_services_from_source_excerpt():
    lead = _ready_lead(confirmed=[
        {"label": "Name", "value": "Dr. Vikram Barua Kaushik"},
        {"label": "Phone", "value": "+91 98710 08256"},
        {"label": "City", "value": "Gurugram"},
        {"label": "About", "value": "Dr. Vikram Barua Kaushik provides specialist urology care."},
        {"label": "Address", "value": "Sector 49, Gurugram"},
    ])
    lead["whatsapp"]["last_lookup"] = {
        "page_excerpt": (
            "Dr. Vikram Barua Kaushik is a Urologist and Robotic Surgeon at Urowellness Clinic. "
            "Specialist care for kidney stones, prostate problems, bladder problems, robotic surgery."
        ),
        "images": [
            {"url": "https://drvikrambaruakaushik.com/logo.png", "filename": "logo.png", "kind": "logo"},
            {"url": "https://drvikrambaruakaushik.com/clinic.jpg", "filename": "clinic.jpg", "kind": "photo"},
        ],
    }
    lead["resources"] = []
    brief = compile_brief(lead)
    assert "kidney stones" in brief["business"]["services"]
    assert brief["collections"]["treatments"]
    assert brief["business"]["specialty"]
    assert brief["media"]["logo"]
    assert brief["media"]["photos"]
    prompt = build_user_prompt(brief)
    assert "kidney stones" in prompt
    assert "Treatments" in prompt


def test_uploaded_images_are_added_to_source_images():
    lead = _ready_lead()
    lead["whatsapp"]["last_lookup"] = {
        "images": [{"url": "https://source.example/other.jpg", "filename": "other.jpg", "kind": "photo"}],
    }
    brief = compile_brief(lead)
    urls = [item["url"] for item in brief["media"]["photos"]]
    assert "https://cdn.example/clinic.jpg" in urls
    assert "https://source.example/other.jpg" in urls


def test_images_from_html_keeps_logo_and_photo():
    html = """
    <html><head>
      <meta property="og:image" content="/hero.jpg">
      <link rel="icon" href="/favicon.ico">
    </head><body>
      <img src="/logo.png" alt="Clinic logo">
      <img src="/doctor.jpg" alt="Doctor">
      <img src="/pixel.gif" alt="">
    </body></html>
    """
    images = images_from_html(html, "https://clinic.example/")
    urls = [item["url"] for item in images]
    assert "https://clinic.example/hero.jpg" in urls
    assert "https://clinic.example/logo.png" in urls
    assert "https://clinic.example/favicon.ico" not in urls
    assert any(item["kind"] == "logo" for item in images)


def test_start_build_returns_while_the_site_is_still_building(monkeypatch):
    store = _Leads(_ready_lead())
    store.doc["whatsapp"]["resources_done"] = True
    store.doc["build"] = {
        "approved": True,
        "status": "direction_approved",
        "direction": {"summary": "A modern clinic website"},
    }
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    calls = {"count": 0}

    def fake_prepare(brief, out_dir, direction=None):
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        return {"images": [], "prompt": "prompt"}

    def fake_start(prompt):
        calls["count"] += 1
        return "resp_html_1"

    monkeypatch.setattr("backend.website_build.jobs.prepare_html_dir", fake_prepare)
    monkeypatch.setattr("backend.website_build.jobs.start_html_response", fake_start)
    monkeypatch.setattr("backend.website_build.jobs._localize_brief_media", lambda lead, brief: brief)
    first = json.loads(_run_tool(store.doc, "start_build", {}, "continue"))
    assert first["ok"] is True
    assert first["status"] == "building"
    assert store.doc["build"]["gpt_response_id"] == "resp_html_1"
    second = json.loads(_run_tool(store.doc, "start_build", {}, "continue"))
    assert second["status"] == "building"
    assert second.get("already_running") is True
    assert calls["count"] == 1


def test_html_checks_reject_missing_pages(tmp_path):
    brief = compile_brief(_ready_lead())
    (tmp_path / "index.html").write_text("<html>Home About Contact Northwind Clinic</html>", encoding="utf-8")
    errors = html_checks(tmp_path, brief)
    assert "Missing about.html." in errors
    assert "Missing treatments.html." in errors


def test_publish_retry_reuses_html_and_does_not_call_gpt(tmp_path, monkeypatch):
    from backend.website_build.jobs import _retry_or_fail

    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("WEBSITE_PUBLISH", "0")
    lead = _ready_lead()
    compiled = compile_lead_brief(lead)
    lead["build"] = compiled["fields"]["build"]
    proposed = propose_lead_direction(lead)
    lead["build"] = proposed["fields"]["build"]
    approved = approve_lead_direction(lead)
    lead["build"] = approved["fields"]["build"]
    brief = lead["build"]["brief"]
    _write_fake_site(brief, tmp_path / "wlead_buildtest" / "out")
    lead["build"]["status"] = "building"
    lead["build"]["attempts"] = 1
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    starts = {"count": 0}

    def fake_start(prompt):
        starts["count"] += 1
        return "resp_should_not_run"

    monkeypatch.setattr("backend.website_build.jobs.start_html_response", fake_start)
    _retry_or_fail(lead["id"], "Cloudflare deploy failed.", None)
    assert starts["count"] == 0
    assert store.doc["build"]["status"] == "preview_ready"
    assert (tmp_path / "wlead_buildtest" / "out" / "index.html").is_file()


def test_missing_html_retry_starts_a_new_gpt_request(tmp_path, monkeypatch):
    from backend.website_build.jobs import _retry_or_fail

    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path))
    lead = _ready_lead()
    compiled = compile_lead_brief(lead)
    lead["build"] = compiled["fields"]["build"]
    proposed = propose_lead_direction(lead)
    lead["build"] = proposed["fields"]["build"]
    approved = approve_lead_direction(lead)
    lead["build"] = approved["fields"]["build"]
    lead["build"]["status"] = "building"
    lead["build"]["attempts"] = 1
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    starts = {"count": 0}

    def fake_prepare(brief, out_dir, direction=None):
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        return {"images": [], "prompt": "prompt"}

    def fake_start(prompt):
        starts["count"] += 1
        return "resp_html_retry"

    monkeypatch.setattr("backend.website_build.jobs.prepare_html_dir", fake_prepare)
    monkeypatch.setattr("backend.website_build.jobs.start_html_response", fake_start)
    monkeypatch.setattr("backend.website_build.jobs._localize_brief_media", lambda lead, brief: brief)
    _retry_or_fail(lead["id"], "GPT HTML request failed.", None)
    assert starts["count"] == 1
    assert store.doc["build"]["gpt_response_id"] == "resp_html_retry"


def test_pending_changes_start_one_revision_before_the_preview(tmp_path, monkeypatch):
    from backend.website_build.gpt_html import build_revision_prompt
    from backend.website_build.jobs import _maybe_revise_or_publish

    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("WEBSITE_PUBLISH", "0")
    lead = _ready_lead()
    compiled = compile_lead_brief(lead)
    lead["build"] = compiled["fields"]["build"]
    lead["build"]["status"] = "building"
    lead["build"]["phase"] = "initial"
    lead["build"]["approved"] = True
    lead["build"]["pending_changes"] = ["Make the header blue", "Use the new logo"]
    brief = lead["build"]["brief"]
    _write_fake_site(brief, tmp_path / "wlead_buildtest" / "out")
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    starts = {"count": 0, "prompt": ""}
    notices = []

    def fake_prepare(brief, out_dir, changes):
        starts["prompt"] = build_revision_prompt(brief, changes, [], {"index.html": "<html>Home</html>"})
        return {"images": [], "prompt": starts["prompt"], "files": ["index.html"]}

    def fake_start(prompt):
        starts["count"] += 1
        starts["prompt"] = prompt
        return "resp_html_revision"

    monkeypatch.setattr("backend.website_build.jobs.prepare_revision_dir", fake_prepare)
    monkeypatch.setattr("backend.website_build.jobs.start_html_response", fake_start)
    monkeypatch.setattr("backend.website_build.jobs._localize_brief_media", lambda lead, brief: brief)
    _maybe_revise_or_publish(store.doc, lambda lead_id, text, handoff: notices.append(text))
    assert starts["count"] == 1
    assert "Make the header blue" in starts["prompt"]
    assert "Use the new logo" in starts["prompt"]
    assert store.doc["build"]["phase"] == "revision"
    assert store.doc["build"]["gpt_response_id"] == "resp_html_revision"
    assert notices == []


def test_change_during_publish_is_kept_for_the_revision(tmp_path, monkeypatch):
    from backend.website_build.gpt_html import build_revision_prompt
    from backend.website_build.jobs import _publish_existing

    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("WEBSITE_PUBLISH", "0")
    lead = _ready_lead()
    compiled = compile_lead_brief(lead)
    lead["build"] = compiled["fields"]["build"]
    lead["build"]["status"] = "building"
    lead["build"]["phase"] = "initial"
    lead["build"]["approved"] = True
    brief = lead["build"]["brief"]
    _write_fake_site(brief, tmp_path / "wlead_buildtest" / "out")
    store = _Leads(lead)
    monkeypatch.setattr("backend.bot.website_brief._leads", lambda: store)
    starts = {"count": 0, "prompt": ""}
    notices = []

    def fake_finish(lead, brief, build):
        published = dict(build)
        store.doc["build"]["pending_changes"] = ["Make the header blue"]
        published.update({
            "status": "preview_ready",
            "preview_url": "https://northwind.pages.dev/",
        })
        return {
            "ok": True,
            "preview_url": published["preview_url"],
            "fields": {"build": published, "last_step": "preview"},
        }

    def fake_prepare(brief, out_dir, changes):
        starts["prompt"] = build_revision_prompt(brief, changes, [], {"index.html": "<html>Home</html>"})
        return {"images": [], "prompt": starts["prompt"], "files": ["index.html"]}

    def fake_start(prompt):
        starts["count"] += 1
        starts["prompt"] = prompt
        return "resp_html_revision"

    monkeypatch.setattr("backend.website_build.jobs.finish_lead_build", fake_finish)
    monkeypatch.setattr("backend.website_build.jobs.prepare_revision_dir", fake_prepare)
    monkeypatch.setattr("backend.website_build.jobs.start_html_response", fake_start)
    monkeypatch.setattr("backend.website_build.jobs._localize_brief_media", lambda lead, brief: brief)
    _publish_existing(store.doc, lambda lead_id, text, handoff: notices.append(text))
    assert starts["count"] == 1
    assert "Make the header blue" in starts["prompt"]
    assert store.doc["build"]["phase"] == "revision"
    assert notices == []
