"""Start a website build, then poll until GPT and publish finish."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from backend.website_build.brief import compile_brief
from backend.website_build.gpt_html import (
    html_checks,
    prepare_html_dir,
    prepare_revision_dir,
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


def _pending_changes(build: dict) -> list[str]:
    return [str(item).strip() for item in (build.get("pending_changes") or []) if str(item).strip()]


def _keep_live_pending(lead_id: str, fields: dict[str, Any] | None) -> dict[str, Any] | None:
    """Publishing can take a while. Keep changes the customer sent during that wait."""
    if not isinstance(fields, dict):
        return fields
    build = fields.get("build")
    if not isinstance(build, dict):
        return fields
    pending = _pending_changes((_load(lead_id) or {}).get("build") or {})
    if not pending:
        return fields
    merged = dict(build)
    merged["pending_changes"] = pending
    return {**fields, "build": merged}


def _html_ready(lead: dict) -> bool:
    lead_id = str(lead.get("id") or "")
    build = lead.get("build") or {}
    brief = build.get("brief") or {}
    out_dir = preview_dir(lead_id) / "out"
    if not (out_dir / "index.html").is_file():
        return False
    if str(build.get("phase") or "") == "revision" and not build.get("revision_saved"):
        return False
    if brief:
        return not html_checks(out_dir, brief)
    return True


def _approve_default_direction(lead: dict) -> dict:
    from backend.website_build.pipeline import intake_ready

    build = dict(lead.get("build") or {})
    if build.get("approved") and build.get("direction"):
        return lead
    if not intake_ready(lead) and not (lead.get("confirmed") or []):
        return lead
    brief = compile_brief(lead)
    direction = build.get("direction") or default_direction(brief)
    build.update({
        "brief": brief,
        "direction": direction,
        "approved": True,
        "status": build.get("status") or "direction_approved",
    })
    lead_id = str(lead.get("id") or "")
    _save(lead_id, {"build": build})
    return _load(lead_id) or lead


def _ensure_revision_source(lead_id: str) -> Path:
    out_dir = preview_dir(lead_id) / "out"
    if (out_dir / "index.html").is_file():
        return out_dir
    staged = preview_dir(lead_id) / "site"
    if (staged / "index.html").is_file():
        import shutil

        if out_dir.exists():
            shutil.rmtree(out_dir)
        shutil.copytree(staged, out_dir)
    return out_dir


def _prepare_revision_and_start(lead: dict) -> dict[str, Any]:
    brief = compile_brief(lead)
    brief = _localize_brief_media(lead, brief)
    build = dict(lead.get("build") or {})
    changes = _pending_changes(build) or [str(item).strip() for item in (build.get("revision_changes") or []) if str(item).strip()]
    lead_id = str(lead.get("id") or "lead")
    prepared = prepare_revision_dir(brief, _ensure_revision_source(lead_id), changes)
    response_id = start_html_response(prepared["prompt"])
    build.update({
        "brief": brief,
        "status": "building",
        "phase": "revision",
        "approved": True,
        "revision_changes": changes,
        "pending_changes": [],
        "revision_saved": False,
        "gpt_response_id": response_id,
        "last_polled_at": _iso(),
        "started_at": _iso(),
        "error": "",
        "job_token": uuid.uuid4().hex,
    })
    _save(lead_id, {"build": build, "whatsapp.stage": "building"})
    return build


def _prepare_and_start(lead: dict) -> dict[str, Any]:
    build = dict(lead.get("build") or {})
    if str(build.get("phase") or "") == "revision":
        return _prepare_revision_and_start(lead)
    brief = compile_brief(lead)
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
        "phase": "initial",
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


def _preview_notice(lead_id: str, url: str) -> str:
    from backend.bot.website_brief import preview_ready_text

    lead = _load(lead_id)
    return preview_ready_text(lead, url)


def _notify_ready(lead_id: str, result: dict[str, Any], notify: Callable[[str, str, bool], None] | None) -> None:
    fields = result.pop("fields", None) if isinstance(result, dict) else None
    if fields:
        _save(lead_id, _keep_live_pending(lead_id, fields) or fields)
    if result.get("ok"):
        url = str(result.get("preview_url") or "")
        if notify:
            notify(lead_id, _preview_notice(lead_id, url), False)
        return
    _retry_or_fail(lead_id, str(result.get("reason") or "The website build failed."), notify)


def start_revision_job(
    lead_id: str,
    notify: Callable[[str, str, bool], None] | None = None,
) -> dict[str, Any]:
    lead = _load(lead_id)
    build = dict(lead.get("build") or {})
    if build.get("revision_done"):
        return {"ok": False, "status": "preview_ready", "reason": "The one revision is already done."}
    if str(build.get("status") or "") == "building" and str(build.get("phase") or "") == "revision":
        return {"ok": True, "status": "building", "already_running": True}
    if str(build.get("status") or "") == "building" and str(build.get("phase") or "") != "revision":
        return {"ok": True, "status": "building", "already_running": True, "waiting_for_initial": True}
    if not _pending_changes(build) and not build.get("revision_changes"):
        return {"ok": False, "reason": "There are no changes to apply."}
    source = _ensure_revision_source(lead_id)
    if not (source / "index.html").is_file():
        return {"ok": False, "reason": "The first website files are missing, so the revision cannot start."}
    try:
        _prepare_revision_and_start(lead)
    except Exception as exc:
        _retry_or_fail(lead_id, str(exc), notify)
        current = _load(lead_id).get("build") or {}
        if current.get("status") == "failed":
            return {"ok": False, "status": "failed", "reason": str(exc)}
        return {"ok": True, "status": "building", "started": True}
    return {"ok": True, "status": "building", "started": True}


def _maybe_revise_or_publish(lead: dict, notify: Callable[[str, str, bool], None] | None) -> None:
    lead_id = str(lead.get("id") or "")
    fresh = _load(lead_id) or lead
    build = dict(fresh.get("build") or {})
    if str(build.get("phase") or "") != "revision" and _pending_changes(build) and not build.get("revision_done"):
        try:
            _prepare_revision_and_start(fresh)
        except Exception as exc:
            _retry_or_fail(lead_id, str(exc), notify)
        return
    if str(build.get("phase") or "") == "revision":
        build["revision_done"] = True
        build["revision_saved"] = True
        _save(lead_id, {"build": build})
        fresh = _load(lead_id) or fresh
    _publish_existing(fresh, notify)


def _publish_existing(lead: dict, notify: Callable[[str, str, bool], None] | None) -> None:
    lead_id = str(lead.get("id") or "")
    build = dict(lead.get("build") or {})
    brief = build.get("brief") or compile_brief(lead)
    try:
        result = finish_lead_build(lead, brief, build)
    except Exception as exc:
        _retry_or_fail(lead_id, str(exc), notify)
        return
    if result.get("ok"):
        fresh = _load(lead_id) or lead
        current = dict(fresh.get("build") or {})
        if str(current.get("phase") or "") != "revision" and _pending_changes(current) and not current.get("revision_done"):
            fields = _keep_live_pending(lead_id, result.pop("fields", None))
            if fields:
                _save(lead_id, fields)
            try:
                _prepare_revision_and_start(_load(lead_id) or fresh)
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
            _maybe_revise_or_publish(current, notify)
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
    lead = _approve_default_direction(lead)
    build = dict(lead.get("build") or {})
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
        if str(build.get("phase") or "") == "revision":
            build["revision_saved"] = True
            _save(lead_id, {"build.revision_saved": True})
    except Exception as exc:
        _retry_or_fail(lead_id, str(exc), notify)
        return
    _maybe_revise_or_publish(_load(lead_id) or lead, notify)


def poll_one_build(lead: dict, notify: Callable[[str, str, bool], None] | None = None) -> bool:
    lead_id = str(lead.get("id") or "")
    build = dict(lead.get("build") or {})
    if str(build.get("status") or "") != "building":
        return False
    if _timed_out(build):
        if _html_ready(lead):
            _maybe_revise_or_publish(lead, notify)
            return True
        _fail(lead_id, "The website build timed out.", notify)
        return True
    response_id = str(build.get("gpt_response_id") or "")
    if not response_id:
        try:
            if _html_ready(lead):
                _maybe_revise_or_publish(lead, notify)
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
