"""Start a website build, then poll until GPT and publish finish."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from backend.website_build.brief import compile_brief
from backend.website_build.gpt_html import (
    html_checks,
    prepare_html_dir,
    retrieve_html_response,
    save_html_response,
    start_html_response,
)
from backend.website_build.paths import preview_dir
from backend.website_build.pipeline import (
    _localize_brief_media,
    default_direction,
    finish_lead_build,
)

POLL_SECONDS = 30
BUILD_TIMEOUT_SECONDS = 20 * 60
MAX_ATTEMPTS = 2
BUILD_FAILED_TEXT = (
    "The website build hit a problem, so I cannot share a preview link yet. "
    "I am sending this to a Plug team member. They will contact you soon."
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime | None = None) -> str:
    return (moment or _now()).isoformat()


def _parse_time(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _store():
    from backend.bot.website_brief import _leads

    return _leads()


def _save(lead_id: str, fields: dict[str, Any]) -> None:
    from backend.bot.website_brief import _save_fields

    _save_fields(lead_id, fields)


def _load(lead_id: str) -> dict:
    return _store().find_one({"id": lead_id}) or {}


def _due_for_poll(build: dict) -> bool:
    stamped = _parse_time(str(build.get("last_polled_at") or ""))
    if stamped is None:
        return True
    return _now() - stamped >= timedelta(seconds=POLL_SECONDS)


def _timed_out(build: dict) -> bool:
    stamped = _parse_time(str(build.get("started_at") or ""))
    if stamped is None:
        return False
    return _now() - stamped >= timedelta(seconds=BUILD_TIMEOUT_SECONDS)


def _html_ready(lead: dict) -> bool:
    lead_id = str(lead.get("id") or "")
    brief = ((lead.get("build") or {}).get("brief") or {})
    out_dir = preview_dir(lead_id) / "out"
    if not (out_dir / "index.html").is_file():
        return False
    if brief:
        return not html_checks(out_dir, brief)
    return True


def _prepare_and_start(lead: dict) -> dict[str, Any]:
    brief = compile_brief(lead)
    build = dict(lead.get("build") or {})
    direction = build.get("direction") or default_direction(brief)
    if build.get("direction_notes"):
        direction = {**direction, "notes": build["direction_notes"]}
    brief = _localize_brief_media(lead, brief)
    lead_id = str(lead.get("id") or "lead")
    prepared = prepare_html_dir(brief, preview_dir(lead_id) / "out", direction)
    response_id = start_html_response(prepared["prompt"])
    build.update({
        "brief": brief,
        "direction": direction,
        "status": "building",
        "approved": True,
        "gpt_response_id": response_id,
        "last_polled_at": _iso(),
        "started_at": build.get("started_at") or _iso(),
        "error": "",
        "job_token": uuid.uuid4().hex,
    })
    _save(lead_id, {"build": build, "whatsapp.stage": "building"})
    return build


def _fail(lead_id: str, reason: str, notify: Callable[[str, str, bool], None] | None) -> None:
    lead = _load(lead_id)
    build = dict(lead.get("build") or {})
    build["status"] = "failed"
    build["error"] = reason
    build["gpt_response_id"] = ""
    _save(lead_id, {"build": build})
    if notify:
        notify(lead_id, BUILD_FAILED_TEXT, True)


def _notify_ready(lead_id: str, result: dict[str, Any], notify: Callable[[str, str, bool], None] | None) -> None:
    fields = result.pop("fields", None) if isinstance(result, dict) else None
    if fields:
        _save(lead_id, fields)
    if result.get("ok"):
        url = str(result.get("preview_url") or "")
        if notify:
            notify(lead_id, f"The first preview is ready:\n{url}", False)
        return
    _retry_or_fail(lead_id, str(result.get("reason") or "The website build failed."), notify)


def _publish_existing(lead: dict, notify: Callable[[str, str, bool], None] | None) -> None:
    lead_id = str(lead.get("id") or "")
    build = dict(lead.get("build") or {})
    brief = build.get("brief") or compile_brief(lead)
    try:
        result = finish_lead_build(lead, brief, build)
    except Exception as exc:
        _retry_or_fail(lead_id, str(exc), notify)
        return
    _notify_ready(lead_id, result, notify)


def _retry_or_fail(lead_id: str, reason: str, notify: Callable[[str, str, bool], None] | None) -> None:
    lead = _load(lead_id)
    build = dict(lead.get("build") or {})
    attempts = int(build.get("attempts") or 1)
    if attempts >= MAX_ATTEMPTS:
        _fail(lead_id, reason, notify)
        return
    build["attempts"] = attempts + 1
    build["status"] = "building"
    build["gpt_response_id"] = ""
    build["error"] = reason
    _save(lead_id, {"build": build, "whatsapp.stage": "building"})
    current = _load(lead_id) or lead
    try:
        if _html_ready(current):
            _publish_existing(current, notify)
            return
        _prepare_and_start(current)
    except Exception as exc:
        _fail(lead_id, str(exc), notify)


def start_build_job(
    lead_id: str,
    notify: Callable[[str, str, bool], None] | None = None,
    *,
    resume: bool = False,
) -> dict[str, Any]:
    lead = _load(lead_id)
    build = dict(lead.get("build") or {})
    if str(build.get("status") or "") == "preview_ready" and build.get("preview_url"):
        return {
            "ok": True,
            "status": "preview_ready",
            "preview_url": build.get("preview_url") or "",
            "already_ready": True,
        }
    if str(build.get("status") or "") == "building":
        return {"ok": True, "status": "building", "already_running": True}
    if not resume:
        build["attempts"] = 1
        build["started_at"] = _iso()
        _save(lead_id, {"build": build})
        lead = _load(lead_id) or lead
    try:
        _prepare_and_start(lead)
    except Exception as exc:
        _retry_or_fail(lead_id, str(exc), notify)
        current = _load(lead_id).get("build") or {}
        if current.get("status") == "failed":
            return {"ok": False, "status": "failed", "reason": str(exc)}
        return {"ok": True, "status": "building", "started": True}
    return {"ok": True, "status": "building", "started": True}


def _finish_completed(lead: dict, raw: str, usage: dict, notify: Callable[[str, str, bool], None] | None) -> None:
    lead_id = str(lead.get("id") or "")
    build = dict(lead.get("build") or {})
    brief = build.get("brief") or compile_brief(lead)
    try:
        save_html_response(raw, usage, preview_dir(lead_id) / "out", brief)
        result = finish_lead_build(lead, brief, build)
    except Exception as exc:
        _retry_or_fail(lead_id, str(exc), notify)
        return
    _notify_ready(lead_id, result, notify)


def poll_one_build(lead: dict, notify: Callable[[str, str, bool], None] | None = None) -> bool:
    lead_id = str(lead.get("id") or "")
    build = dict(lead.get("build") or {})
    if str(build.get("status") or "") != "building":
        return False
    if _timed_out(build):
        if _html_ready(lead):
            _publish_existing(lead, notify)
            return True
        _fail(lead_id, "The website build timed out.", notify)
        return True
    response_id = str(build.get("gpt_response_id") or "")
    if not response_id:
        try:
            if _html_ready(lead):
                _publish_existing(lead, notify)
            else:
                _prepare_and_start(lead)
        except Exception as exc:
            _retry_or_fail(lead_id, str(exc), notify)
        return True
    if not _due_for_poll(build):
        return False
    try:
        result = retrieve_html_response(response_id)
    except Exception as exc:
        build["last_polled_at"] = _iso()
        build["error"] = str(exc)
        _save(lead_id, {"build": build})
        return False
    build["last_polled_at"] = _iso()
    _save(lead_id, {"build.last_polled_at": build["last_polled_at"]})
    status = result.get("status") or ""
    if status in {"queued", "in_progress"}:
        return False
    if status != "completed":
        _retry_or_fail(lead_id, result.get("error") or f"GPT HTML request {status or 'failed'}.", notify)
        return True
    _finish_completed(_load(lead_id) or lead, str(result.get("text") or ""), result.get("usage") or {}, notify)
    return True


def poll_builds(
    notify: Callable[[str, str, bool], None] | None = None,
    lead_id: str = "",
) -> int:
    store = _store()
    if lead_id:
        leads = [_load(lead_id)]
    elif hasattr(store, "find"):
        leads = list(store.find({"build.status": "building"}))
    elif hasattr(store, "doc"):
        leads = [store.doc]
    else:
        return 0
    changed = 0
    for lead in leads:
        if not lead:
            continue
        if poll_one_build(lead, notify):
            changed += 1
    return changed


def resume_stale_builds(notify: Callable[[str, str, bool], None] | None = None) -> int:
    return poll_builds(notify)
