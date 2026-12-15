"""Weekly tracker + custom tracker APIs (separate collections)."""

from __future__ import annotations

import uuid
from calendar import monthrange
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
from typing import Any, Optional

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from backend.main.access_guards import (
    editor_id_from_auth,
    is_client,
    is_editor,
    is_internal,
    require_any_domain_access,
    require_internal,
    user_domains_on_project,
)
from backend.main.auth import current_user
from backend.main.db import (
    channels_col,
    custom_trackers_col,
    yt_metadata_col,
    projects_col,
    weekly_trackers_col,
)
from backend.trackers.video_share import (
    ensure_share_link,
    fail_stale_transfer,
    get_share_by_token,
    load_share_card,
    mark_card_public_share,
    playable_video_url,
    public_share_url,
    reconcile_card_transfer,
    sync_share_video_url,
)
from backend.main.main_crudl import find_project, project_list
from backend.main.models import Domain
from backend.trackers.editors import VIDEO_TYPES
from backend.trackers.models import custom_doc_id, weekly_doc_id
from backend.trackers.tracker_card_history import apply_card_history, history_event, merge_history
from backend.trackers.tracker_settings import (
    MARKING_DID_NOT_TRACK,
    card_types_from_slots,
    current_week_tuple,
    has_delay_proof,
    is_did_not_track,
    iter_weeks_inclusive,
    normalize_deliverables,
    normalize_marking,
    slot_to_card_type,
    slots_for_week,
    slots_from_card_types,
    tracker_start_tuple,
    week_is_before_current,
    week_is_before_start,
)

router = APIRouter(tags=["trackers"])

# Tracker cards are split by product domain so website-only users see blogs,
# videos users see long/short, and social users see static posts.
TRACKER_DOMAINS = (Domain.VIDEOS, Domain.SOCIALMEDIA, Domain.WEBSITE)
CARD_TYPE_DOMAIN = {
    "long_video": Domain.VIDEOS.value,
    "short": Domain.VIDEOS.value,
    "paid_ads": Domain.VIDEOS.value,
    "static_post": Domain.SOCIALMEDIA.value,
    "blog": Domain.WEBSITE.value,
}

LANG_ORDER = ("hinglish", "arabic", "russian")
CARD_TYPES = ("long_video", "short", "static_post", "blog", "paid_ads")
DEFAULT_PLATFORMS = {
    "long_video": ["youtube", "facebook", "instagram"],
    "short": ["youtube", "facebook", "instagram"],
    "static_post": ["facebook", "instagram"],
    "blog": ["website"],
    "paid_ads": [],
}
VIDEO_DEFAULT_SLOTS = {
    "hinglish": ["youtube", "facebook", "instagram"],
    "arabic": ["youtube", "facebook", "instagram"],
    "russian": ["youtube", "facebook", "instagram"],
}
STAGES = {
    "long_video": [
        "planned",
        "script_generated",
        "audio_generated",
        "video_edited",
        "shared_with_doctor",
        "yt_metadata_generated",
        "posted",
        "link_shared_with_doctor",
    ],
    "short": [
        "planned",
        "script_generated",
        "audio_generated",
        "video_edited",
        "shared_with_doctor",
        "yt_metadata_generated",
        "posted",
        "link_shared_with_doctor",
    ],
    "static_post": ["planned", "posted", "link_shared_with_doctor"],
    "blog": ["planned", "published", "link_shared_with_doctor"],
    "paid_ads": ["planned", "posted", "link_shared_with_doctor"],
}
_stage_orders: ContextVar[dict | None] = ContextVar("tracker_stage_orders", default=None)
_audience_noun: ContextVar[str] = ContextVar("tracker_audience_noun", default="")
LINK_SHARED_STAGES = {"link_shared_with_doctor", "link_shared_with_client"}


def _stage_order(card_type: str) -> list[str]:
    custom = _stage_orders.get()
    if custom and card_type in custom:
        return list(custom[card_type])
    return list(STAGES.get(card_type) or ["planned"])


def _bind_project_stages(project_id: str):
    """Doctor weekly cards keep the stored stage ids. Other plans send their list."""
    from backend.tg.plans import stage_id_orders
    from backend.tg.professions import get_profession

    project = projects_col().find_one(
        {"id": project_id}, {"_id": 0, "profession": 1, "plan": 1}
    ) or {}
    profession = get_profession(project)
    noun = str(getattr(profession, "audience_noun", "") or "").strip()
    noun_token = _audience_noun.set(noun)
    return _stage_orders.set(stage_id_orders(project)), noun_token


def _reset_bound_stages(tokens) -> None:
    stage_token, noun_token = tokens
    _stage_orders.reset(stage_token)
    _audience_noun.reset(noun_token)


def _with_project_stages(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        body = args[0] if args else kwargs.get("body")
        project_id = _pid(body) if body is not None else ""
        token = _bind_project_stages(project_id)
        try:
            return fn(*args, **kwargs)
        finally:
            _reset_bound_stages(token)

    return wrapped


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str = "id") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _pid(body: Any) -> str:
    return (getattr(body, "project_id", None) or getattr(body, "client_id", None) or "").strip()


def _require_project(auth: dict, project_id: str) -> dict:
    require_any_domain_access(auth["user_id"], project_id, list(TRACKER_DOMAINS))
    return find_project(project_id)


def _allowed_card_types_for_auth(auth: dict, project_id: str) -> set[str] | None:
    """None = no filter (editors / owners see everything they already can)."""
    if is_editor(auth):
        return None
    domains = user_domains_on_project(auth["user_id"], project_id)
    if domains >= {domain.value for domain in Domain}:
        return None
    allowed = {
        card_type
        for card_type, domain in CARD_TYPE_DOMAIN.items()
        if domain in domains
    }
    return allowed


def _filter_slots_for_types(slots, allowed: set[str] | None):
    if allowed is None or slots is None:
        return slots
    return [
        slot
        for slot in normalize_deliverables(slots)
        if slot_to_card_type(slot) in allowed
    ]


def _filter_cards_for_types(cards, allowed: set[str] | None):
    if allowed is None or cards is None:
        return cards
    return [
        card
        for card in cards
        if isinstance(card, dict) and str(card.get("type") or "") in allowed
    ]


def _filter_week_for_domains(doc: dict, auth: dict, project_id: str) -> dict:
    allowed = _allowed_card_types_for_auth(auth, project_id)
    if allowed is None:
        return doc
    return {
        **doc,
        "cards": _filter_cards_for_types(doc.get("cards") or [], allowed),
        "deliverable_slots": _filter_slots_for_types(doc.get("deliverable_slots"), allowed),
    }


def _assert_card_type_allowed(auth: dict, project_id: str, card_type: str) -> None:
    allowed = _allowed_card_types_for_auth(auth, project_id)
    if allowed is None:
        return
    if str(card_type or "") not in allowed:
        domain = CARD_TYPE_DOMAIN.get(str(card_type or ""), "tracker")
        raise HTTPException(403, f"No access to domain '{domain}' on this project")


_EDITOR_NOTE_KEYS = {"feedback": "feedback_notes", "doctor": "doctor_notes", "editor": "editor_notes"}
_EDITOR_SAVE_TOP_KEYS = {
    "collapsed",
    "started",
    "title",
    "planned_edit_date",
    "feedback_notes",
    "editor_notes",
}
_EDITOR_ASSET_KEYS = {"audio_url", "video_url"}


def _require_tracker_project(auth: dict, project_id: str) -> dict:
    """Internal/client via domain access; editors by roster assignment later."""
    if is_editor(auth):
        project = find_project(project_id)
        if not editor_id_from_auth(auth):
            raise HTTPException(403, "Editor account is missing editor_id")
        return project
    return _require_project(auth, project_id)


def _editor_owns_card(auth: dict, card: dict | None) -> bool:
    if not is_editor(auth):
        return True
    if not isinstance(card, dict):
        return False
    return str(card.get("editor_id") or "").strip() == editor_id_from_auth(auth)


def _filter_week_for_editor(doc: dict, auth: dict) -> dict:
    if not is_editor(auth):
        return doc
    editor_id = editor_id_from_auth(auth)
    filtered = [
        card
        for card in (doc.get("cards") or [])
        if isinstance(card, dict) and str(card.get("editor_id") or "").strip() == editor_id
    ]
    return {**doc, "cards": filtered}


def _merge_editor_card_save(existing: dict, incoming: dict) -> dict:
    """Editors may only touch a small allowlist; preserve everything else."""
    merged = dict(existing)
    for key in _EDITOR_SAVE_TOP_KEYS:
        if key in incoming:
            merged[key] = incoming[key]
    if str(merged.get("type") or "") not in VIDEO_TYPES:
        merged["editor_notes"] = list(existing.get("editor_notes") or [])
    incoming_assets = incoming.get("assets") if isinstance(incoming.get("assets"), dict) else {}
    if incoming_assets:
        assets = dict(merged.get("assets") or {})
        for key in _EDITOR_ASSET_KEYS:
            if key in incoming_assets:
                assets[key] = incoming_assets[key]
        merged["assets"] = assets
    return merged


def _note_array_key(body: dict | None) -> str:
    raw = str((body or {}).get("note_type") or (body or {}).get("section") or "feedback").strip().lower()
    key = _EDITOR_NOTE_KEYS.get(raw)
    if not key:
        raise HTTPException(400, "section must be feedback, doctor, or editor")
    return key


def _destination_context(project_id: str) -> dict:
    from backend.tg.posting_mix import tracker_destination_context

    project = projects_col().find_one(
        {"id": project_id},
        {"_id": 0, "youtube_languages": 1, "posting_mix": 1},
    ) or {}
    return tracker_destination_context(project)


def _week_languages(project_id: str) -> list[str]:
    ctx = _destination_context(project_id)
    if ctx["destinations_mode"] == "posting_mix":
        return list(ctx["languages"])
    return _assigned_languages(project_id)


def _assigned_languages(project_id: str) -> list[str]:
    seen: set[str] = set()
    for ch in channels_col().find({"project_id": project_id}, {"language": 1}):
        lang = str(ch.get("language") or "").strip().lower()
        if lang in LANG_ORDER:
            seen.add(lang)
    found = [lang for lang in LANG_ORDER if lang in seen]
    return found or list(LANG_ORDER)


def _empty_assets() -> dict:
    return {
        "script_url": "",
        "script_text": "",
        "script_source": "",
        "audio_url": "",
        "video_url": "",
    }


def default_card(card_type: str, sort_order: int, *, is_default: bool = False) -> dict:
    return {
        "id": _new_id("card"),
        "type": card_type,
        "title": "",
        "started": False,
        "collapsed": True,
        "sort_order": sort_order,
        "stage": "planned",
        "is_default": is_default,
        "assets": _empty_assets(),
        "destinations": [],
        "structure": {
            "platforms": list(DEFAULT_PLATFORMS[card_type]),
            "extra_slots": [],
            "hidden_cells": [],
        },
        "generated_post_ids": [],
        "destination_post_ids": {},
        "feedback_notes": [],
        "doctor_notes": [],
        "editor_notes": [],
        "doctor_files": [],
        "content_plan_item_id": None,
        "topic_id": None,
        "marking": "none",
        "delay_reason": "",
        "delay_proofs": [],
        "delay_recorded_at": "",
        "delay_recorded_by": "",
        "history": [],
        "editor_id": "",
        "editor_overridden": False,
        "edit_hours": 0,
        "planned_edit_date": "",
    }


def seed_default_cards(slots=None) -> list[dict]:
    types = card_types_from_slots(slots)
    return [default_card(card_type, index, is_default=True) for index, card_type in enumerate(types)]


def seed_destinations_for_card(card: dict, languages: list[str], mix: dict | None = None) -> dict:
    if card.get("destinations"):
        return card
    if card.get("type") == "paid_ads":
        card["destinations"] = []
        return card
    if mix and mix.get("saved"):
        from backend.tg.posting_mix import seed_rows_for_mix

        card["destinations"] = [
            {"id": _new_id("dest"), **row} for row in seed_rows_for_mix(card.get("type") or "", languages, mix)
        ]
        return card
    langs = languages or list(LANG_ORDER)
    destinations = []
    if card["type"] in {"long_video", "short"}:
        for lang in langs:
            for platform in VIDEO_DEFAULT_SLOTS.get(lang, ["youtube", "facebook"]):
                destinations.append(
                    {
                        "id": _new_id("dest"),
                        "language": lang,
                        "platform": platform,
                        "url": "",
                    }
                )
    else:
        platforms = list(
            (card.get("structure") or {}).get("platforms")
            or DEFAULT_PLATFORMS.get(card["type"], [])
        )
        for platform in platforms:
            destinations.append(
                {"id": _new_id("dest"), "platform": platform, "url": ""}
            )
    card["destinations"] = destinations
    return card


def _validate_month(year: int, month: int) -> None:
    if month < 1 or month > 12:
        raise HTTPException(400, "Month must be 1-12")
    if year < 2000 or year > 2100:
        raise HTTPException(400, "Invalid year")


def _validate_week(year: int, month: int, week: int) -> None:
    _validate_month(year, month)
    from backend.tg.plans import MONTH_BOARD_WEEK

    if week == MONTH_BOARD_WEEK:
        return
    if week < 1 or week > 4:
        raise HTTPException(400, "Week must be 1-4")


def _weeks_in_month(year: int, month: int) -> list[int]:
    last = monthrange(year, month)[1]
    return [week for week, start in enumerate((1, 8, 15, 22), start=1) if start <= last]


def _card_is_out(card: dict) -> bool:
    return any(str(dest.get("url") or "").strip() for dest in card.get("destinations") or [])


def _week_summary_from_cards(week: int, cards: list[dict] | None, slots=None) -> dict:
    if cards is None:
        total = len(card_types_from_slots(slots)) if slots is not None else 4
        return {"week": week, "out": 0, "total": total, "to_start": total}
    return {
        "week": week,
        "out": sum(1 for card in cards if _card_is_out(card)),
        "total": len(cards),
        "to_start": sum(1 for card in cards if not card.get("started")),
    }


def _stage_index(card_type: str, stage: str) -> int:
    order = _stage_order(card_type)
    try:
        return order.index(stage)
    except ValueError:
        return 0


def _at_least_stage(card: dict, stage: str) -> None:
    current = str(card.get("stage") or "planned")
    # The confirm step is manual. A stage id from another profession (creator
    # vs doctor) is not in this list, and index 0 would look "behind" Posted.
    if current in LINK_SHARED_STAGES:
        return
    if _stage_index(card.get("type") or "", stage) > _stage_index(
        card.get("type") or "", current
    ):
        card["stage"] = stage


COMPLETE_STAGE = "link_shared_with_doctor"


def _has_tracker_script(card: dict | None) -> bool:
    assets = card.get("assets") if isinstance(card, dict) else None
    if not isinstance(assets, dict):
        return False
    if str(assets.get("script_text") or "").strip():
        return True
    url = str(assets.get("script_url") or "").strip()
    return bool(url) and not url.lower().startswith(("http://", "https://"))


def _has_video_file(card: dict | None) -> bool:
    assets = card.get("assets") if isinstance(card, dict) else None
    if not isinstance(assets, dict):
        return False
    return bool(str(assets.get("video_url") or "").strip())


def _has_audio_or_video(card: dict | None) -> bool:
    assets = card.get("assets") if isinstance(card, dict) else None
    if not isinstance(assets, dict):
        return False
    return bool(
        str(assets.get("audio_url") or "").strip()
        or str(assets.get("video_url") or "").strip()
    )


def _has_metadata_title(card: dict | None) -> bool:
    if not isinstance(card, dict):
        return False
    locales = card.get("yt_locales") or {}
    if not isinstance(locales, dict):
        return False
    return any(
        isinstance(loc, dict) and str(loc.get("yt_title") or "").strip()
        for loc in locales.values()
    )


def _has_doctor_share(card: dict | None) -> bool:
    if not isinstance(card, dict):
        return False
    notes = card.get("doctor_notes") or []
    files = card.get("doctor_files") or []
    return bool(notes) or bool(files)


def client_can_submit_voice(card: dict | None) -> bool:
    """Voice is allowed once a script exists, until a video file is attached."""
    if not isinstance(card, dict):
        return False
    if str(card.get("type") or "") not in VIDEO_TYPES:
        return False
    if _has_video_file(card) or not _has_tracker_script(card):
        return False
    return str(card.get("stage") or "planned") in {"script_generated", "audio_generated"}


def client_can_review(card: dict | None) -> bool:
    """Review opens when the cut has been shared and a video file exists."""
    if not isinstance(card, dict):
        return False
    if str(card.get("type") or "") not in VIDEO_TYPES or not _has_video_file(card):
        return False
    if str(card.get("review_state") or "") in {"changes", "approved"}:
        return False
    return _stage_reached(card, "shared_with_doctor")


def client_can_publish(card: dict | None) -> bool:
    """After approval the client can generate metadata and post the cut."""
    if not isinstance(card, dict):
        return False
    if str(card.get("type") or "") not in VIDEO_TYPES or not _has_video_file(card):
        return False
    return str(card.get("review_state") or "") == "approved"


def _has_live_destination(card: dict | None) -> bool:
    if not isinstance(card, dict):
        return False
    for dest in card.get("destinations") or []:
        if not isinstance(dest, dict):
            continue
        url = str(dest.get("url") or "").strip()
        if url and not _is_source_file_url(url):
            return True
    return False


def _cap_stage_for_review(card: dict) -> None:
    """A shared cut stays with the client until they approve. Changes holds the editor step."""
    state = str(card.get("review_state") or "")
    cap = "video_edited" if state == "changes" else "shared_with_doctor" if state == "shared" else ""
    if not cap:
        return
    card_type = str(card.get("type") or "")
    cap_idx = _stage_index(card_type, cap)
    current_idx = _stage_index(card_type, str(card.get("stage") or "planned"))
    if cap_idx >= 0 and current_idx > cap_idx:
        card["stage"] = cap


def _stage_reached(card: dict | None, stage: str) -> bool:
    if not isinstance(card, dict):
        return False
    card_type = str(card.get("type") or "")
    return _stage_index(card_type, str(card.get("stage") or "planned")) >= _stage_index(
        card_type, stage
    )


def _can_confirm_complete(card: dict | None) -> bool:
    if not isinstance(card, dict):
        return False
    stages = _stage_order(str(card.get("type") or ""))
    return bool(stages) and stages[-1] in LINK_SHARED_STAGES


def _advance_tracker_stage(card: dict | None) -> None:
    """Move stage forward from artifacts. Never auto-marks the last confirm step."""
    if not isinstance(card, dict):
        return
    card_type = str(card.get("type") or "")
    stages = _stage_order(card_type)
    if not stages:
        return
    last_id = stages[-1]
    current = str(card.get("stage") or "planned")
    if current == last_id or current in LINK_SHARED_STAGES:
        return
    if card_type in VIDEO_TYPES:
        if _has_tracker_script(card):
            _at_least_stage(card, "script_generated")
        if _has_audio_or_video(card):
            _at_least_stage(card, "audio_generated")
        if _has_video_file(card):
            _at_least_stage(card, "video_edited")
        # Client review_state gates advancement only when set; otherwise keep
        # the pre-client-workspace staff path (doctor share notes/files).
        review_state = str(card.get("review_state") or "")
        if review_state in {"shared", "approved"}:
            _at_least_stage(card, "shared_with_doctor")
        elif _has_doctor_share(card):
            _at_least_stage(card, "shared_with_doctor")
        if review_state == "approved":
            if _has_metadata_title(card):
                _at_least_stage(card, "yt_metadata_generated")
            if _has_live_destination(card):
                _at_least_stage(card, "posted")
        elif not review_state:
            if _has_metadata_title(card):
                _at_least_stage(card, "yt_metadata_generated")
            if _has_live_destination(card):
                _at_least_stage(card, "posted")
        _cap_stage_for_review(card)
    elif card_type == "static_post" and _has_live_destination(card):
        _at_least_stage(card, "posted")
    elif card_type == "blog" and _has_live_destination(card):
        _at_least_stage(card, "published")
    # Link shared stays a manual confirm. A plan whose last step is Video edited
    # keeps that step once the file is there.
    if (
        str(card.get("stage") or "") == last_id
        and current != last_id
        and last_id in LINK_SHARED_STAGES
    ):
        card["stage"] = stages[-2] if len(stages) > 1 else current


_LIVE_DEST_PLATFORMS = {"youtube", "instagram", "facebook"}


def _is_source_file_url(url: str) -> bool:
    """Drive / attached-file URLs are sources, not live YT/IG/FB posts."""
    value = str(url or "").strip().lower()
    if not value:
        return False
    return (
        "drive.google.com" in value
        or "docs.google.com" in value
        or "/uploaded_videos/" in value
    )


def _hydrate_cards(project_id: str, cards: list[dict]) -> list[dict]:
    """Load cards for the API using this client's stage list.

    Save already binds the profession. Get did not, so a creator card confirmed
    as link_shared_with_client was rewound to posted on reload.
    """
    token = _bind_project_stages(project_id)
    try:
        return _hydrate_cards_for_project(project_id, cards)
    finally:
        _reset_bound_stages(token)


def _hydrate_cards_for_project(project_id: str, cards: list[dict]) -> list[dict]:
    packages_by_topic: dict[str, dict] = {}
    packages_by_item: dict[str, dict] = {}
    for p in yt_metadata_col().find({"project_id": project_id}, {"_id": 0}):
        topic_key = str(p.get("topic_id") or "").strip()
        if topic_key:
            packages_by_topic[topic_key] = p
        item_key = str(p.get("content_plan_item_id") or p.get("plan_item_id") or "").strip()
        if item_key:
            packages_by_item[item_key] = p
    out = []
    for card in cards:
        row = dict(card)
        row["destinations"] = [
            dict(d)
            for d in (card.get("destinations") or [])
            if isinstance(d, dict) and not _is_source_file_url(d.get("url") or "")
        ]
        topic_id = str(row.get("topic_id") or "").strip()
        item_id = str(row.get("content_plan_item_id") or "").strip()
        pkg = packages_by_topic.get(topic_id) if topic_id else None
        if not pkg and item_id:
            by_item = packages_by_item.get(item_id)
            by_item_topic = str((by_item or {}).get("topic_id") or "").strip()
            # Don't show another topic's titles just because the script row id matches.
            if by_item and (not topic_id or by_item_topic == topic_id):
                pkg = by_item
        if pkg:
            pkg_topic = str(pkg.get("topic_id") or "").strip()
            if pkg_topic and not topic_id:
                row["topic_id"] = pkg_topic
            locales = pkg.get("locales") or pkg.get("yt_locales") or {}
            row["yt_locales"] = locales
            if any(
                isinstance(loc, dict) and str(loc.get("yt_title") or "").strip()
                for loc in (locales or {}).values()
            ):
                _at_least_stage(row, "yt_metadata_generated")
            for platform, key in (
                ("youtube", "youtube_urls"),
                ("instagram", "instagram_urls"),
                ("facebook", "facebook_urls"),
            ):
                for entry in pkg.get(key) or []:
                    if isinstance(entry, dict) and entry.get("url"):
                        _ensure_dest_url(row, platform, entry["url"], entry.get("language"))
            for entry in pkg.get("posted_urls") or []:
                if not isinstance(entry, dict) or not entry.get("url"):
                    continue
                platform = str(entry.get("platform") or "").strip().lower()
                if platform not in _LIVE_DEST_PLATFORMS:
                    continue
                _ensure_dest_url(row, platform, entry["url"], entry.get("language"))
            if pkg.get("posted_urls") or pkg.get("youtube_urls"):
                _at_least_stage(row, "posted")
            row["live_posts"] = _live_posts_from_package(pkg)
            if not str(row.get("title") or "").strip():
                topic = str(pkg.get("topic_text") or "").strip()
                if topic:
                    row["template_topic"] = topic
        _advance_tracker_stage(row)
        out.append(row)
    _attach_template_topics(project_id, out)
    return out


def _live_posts_from_package(pkg: dict) -> list[dict]:
    """Publish history for the template message. Not written back onto the tracker."""
    by_key: dict[tuple[str, str], dict] = {}

    def add(platform: str, entry: dict) -> None:
        url = str(entry.get("url") or "").strip()
        platform = str(platform or "").strip().lower()
        if not url or platform not in _LIVE_DEST_PLATFORMS or _is_source_file_url(url):
            return
        posted_at = str(entry.get("posted_at") or "").strip()
        language = str(entry.get("language") or "").strip().lower() or None
        key = (platform, url)
        current = by_key.get(key)
        if current and (current.get("posted_at") or not posted_at):
            if not current.get("language") and language:
                current["language"] = language
            return
        by_key[key] = {
            "platform": platform,
            "url": url,
            "language": language,
            "posted_at": posted_at,
        }

    for platform, key in (
        ("youtube", "youtube_urls"),
        ("instagram", "instagram_urls"),
        ("facebook", "facebook_urls"),
    ):
        for entry in pkg.get(key) or []:
            if isinstance(entry, dict):
                add(platform, entry)
    for entry in pkg.get("posted_urls") or []:
        if isinstance(entry, dict):
            add(str(entry.get("platform") or ""), entry)
    return list(by_key.values())


def _topic_label(row: dict | None) -> str:
    if not isinstance(row, dict):
        return ""
    for key in ("topic_text", "title_en", "working_title", "title_hinglish", "title"):
        text = str(row.get(key) or "").strip()
        if text and text.lower() != "untitled":
            return text
    return ""


def _attach_template_topics(project_id: str, cards: list[dict]) -> None:
    """Keyword/topic for the WhatsApp line when the card title is blank. Not saved."""
    pending = [card for card in cards if not str(card.get("title") or "").strip() and not card.get("template_topic")]
    if not pending:
        return
    post_ids: list[str] = []
    for card in pending:
        post_ids.extend(str(item) for item in (card.get("generated_post_ids") or []) if item)
        for value in (card.get("destination_post_ids") or {}).values():
            if value:
                post_ids.append(str(value))
    posts: dict[str, dict] = {}
    if post_ids:
        from backend.main.db import social_posts_col

        for doc in social_posts_col().find(
            {"id": {"$in": list(set(post_ids))}},
            {"_id": 0, "id": 1, "topic_text": 1, "topic_id": 1, "content_plan_item_id": 1, "plan_item_id": 1},
        ):
            posts[str(doc.get("id"))] = doc
    project = projects_col().find_one({"id": project_id}, {"_id": 0, "content_plan": 1}) or {}
    plan = project.get("content_plan") or {}
    items = {str(row.get("id")): row for row in (plan.get("items") or []) if isinstance(row, dict) and row.get("id")}
    keywords = {
        str(row.get("topic_id")): row
        for row in (plan.get("keyword_analysis") or [])
        if isinstance(row, dict) and row.get("topic_id")
    }

    def from_post(post: dict) -> str:
        text = _topic_label(post)
        if text:
            return text
        item_id = str(post.get("content_plan_item_id") or post.get("plan_item_id") or "")
        text = _topic_label(items.get(item_id))
        if text:
            return text
        return _topic_label(keywords.get(str(post.get("topic_id") or "")))

    for card in pending:
        topic = ""
        ids = [str(item) for item in (card.get("generated_post_ids") or []) if item]
        ids.extend(str(value) for value in (card.get("destination_post_ids") or {}).values() if value)
        for post_id in ids:
            topic = from_post(posts.get(post_id) or {})
            if topic:
                break
        if not topic:
            topic = _topic_label(items.get(str(card.get("content_plan_item_id") or "")))
        if not topic:
            topic = _topic_label(keywords.get(str(card.get("topic_id") or "")))
        if topic:
            card["template_topic"] = topic


def _ensure_dest_url(card: dict, platform: str, url: str, language: str | None = None) -> None:
    url = str(url or "").strip()
    if not url or _is_source_file_url(url):
        return
    if str(platform or "").strip().lower() not in _LIVE_DEST_PLATFORMS:
        return
    dests = list(card.get("destinations") or [])
    if any(d.get("platform") == platform and str(d.get("url") or "").strip() == url for d in dests):
        card["destinations"] = dests
        return
    lang = str(language or "").strip().lower() or None
    for dest in dests:
        if dest.get("platform") != platform:
            continue
        dest_lang = str(dest.get("language") or "").strip().lower()
        if lang and dest_lang != lang:
            continue
        if str(dest.get("url") or "").strip():
            continue
        dest["url"] = url
        card["destinations"] = dests
        return
    extra = {"id": _new_id("dest"), "platform": platform, "url": url}
    if lang:
        extra["language"] = lang
    dests.append(extra)
    card["destinations"] = dests


def destination_url_mutations(previous: dict | None, card: dict | None) -> list[dict]:
    """Edits replace a permalink; new cells append. Drive/file URLs are ignored."""
    if not isinstance(card, dict):
        return []
    prev_by_id = {
        str(row.get("id") or ""): row
        for row in (previous or {}).get("destinations") or []
        if isinstance(row, dict) and row.get("id")
    }
    mutations = []
    for dest in card.get("destinations") or []:
        if not isinstance(dest, dict):
            continue
        url = str(dest.get("url") or "").strip()
        platform = str(dest.get("platform") or "").strip().lower()
        if not url or platform not in _LIVE_DEST_PLATFORMS or _is_source_file_url(url):
            continue
        prev = prev_by_id.get(str(dest.get("id") or ""))
        prev_url = str((prev or {}).get("url") or "").strip()
        language = str(dest.get("language") or "").strip().lower() or None
        if prev_url and prev_url != url:
            mutations.append(
                {
                    "platform": platform,
                    "url": url,
                    "language": language,
                    "replace_url": prev_url,
                }
            )
        elif not prev_url:
            mutations.append(
                {
                    "platform": platform,
                    "url": url,
                    "language": language,
                    "replace_url": None,
                }
            )
    return mutations


def _sync_posted_urls_from_destinations(project_id: str, previous: dict | None, card: dict) -> None:
    """Mirror grid add/edit into dated permalinks. Never fail the tracker save."""
    topic_id = str((card or {}).get("topic_id") or "").strip()
    if not project_id or not topic_id:
        return
    mutations = destination_url_mutations(previous, card)
    if not mutations:
        return
    try:
        from backend.tg.database import upsert_content_video_posted_url

        for change in mutations:
            upsert_content_video_posted_url(
                project_id,
                topic_id,
                change["platform"],
                {"url": change["url"], "language": change.get("language")},
                replace_url=change.get("replace_url"),
            )
    except Exception as exc:  # noqa: BLE001
        print(f"[tracker] destination permalink sync failed: {exc}", flush=True)



def _card_is_complete(card: dict) -> bool:
    """Done = last step for this plan, or either profession's link-shared confirm.

    All-trackers and other callers often have no bound profession list, so they
    fall back to the doctor ids. Creator cards store link_shared_with_client;
    treating an unknown id as planned made finished week-1 work look Late.
    """
    if not isinstance(card, dict):
        return False
    stage = str(card.get("stage") or "")
    if stage in LINK_SHARED_STAGES:
        return True
    stages = _stage_order(card.get("type") or "")
    if not stages:
        return False
    last = stages[-1]
    if stage == last:
        return True
    if last in LINK_SHARED_STAGES:
        return False
    # Monthly shorts stop at video_edited; posted / link-shared still count.
    full = STAGES.get(card.get("type") or "") or stages
    try:
        return full.index(stage) >= full.index(last)
    except ValueError:
        return False


def _mark_incomplete_untracked(doc: dict, *, by: str = "") -> bool:
    changed = False
    actor = by or str(doc.get("updated_by") or "system")
    for card in doc.get("cards") or []:
        if not isinstance(card, dict):
            continue
        if is_did_not_track(card.get("marking")):
            continue
        if _card_is_complete(card):
            continue
        previous = dict(card)
        card["marking"] = MARKING_DID_NOT_TRACK
        apply_card_history(previous, card, by=actor)
        changed = True
    return changed


def _card_has_work(card: dict) -> bool:
    stage = str(card.get("stage") or "planned")
    stages = _stage_order(card.get("type") or "")
    if stages and stage != stages[0]:
        return True
    if str(card.get("title") or "").strip():
        return True
    assets = card.get("assets") or {}
    for key in ("script_url", "script_text", "audio_url", "video_url"):
        if str(assets.get(key) or "").strip():
            return True
    if card.get("content_plan_item_id") or card.get("topic_id"):
        return True
    if card.get("generated_post_ids") or card.get("feedback_notes") or card.get("doctor_notes") or card.get("editor_notes") or card.get("doctor_files"):
        return True
    for dest in card.get("destinations") or []:
        if isinstance(dest, dict) and str(dest.get("url") or "").strip():
            return True
    return False


def _order_cards_by_type(cards: list[dict]) -> list[dict]:
    ranked = sorted(
        [card for card in cards if isinstance(card, dict)],
        key=lambda card: (
            CARD_TYPES.index(card.get("type")) if card.get("type") in CARD_TYPES else len(CARD_TYPES),
            int(card.get("sort_order") or 0),
        ),
    )
    for index, card in enumerate(ranked):
        card["sort_order"] = index
    return ranked


def _sync_week_cards(doc: dict, slots) -> bool:
    from collections import Counter, defaultdict

    wanted = Counter(card_types_from_slots(slots))
    cards = [card for card in (doc.get("cards") or []) if isinstance(card, dict)]
    grouped: dict[str, list[dict]] = defaultdict(list)
    unknown: list[dict] = []
    for card in cards:
        card_type = str(card.get("type") or "")
        if card_type in CARD_TYPES:
            grouped[card_type].append(card)
        else:
            unknown.append(card)
    next_cards = list(unknown)
    changed = False
    for card_type in CARD_TYPES:
        group = grouped.get(card_type) or []
        need = int(wanted.get(card_type, 0))
        with_work = [card for card in group if _card_has_work(card)]
        empty = [card for card in group if not _card_has_work(card)]
        kept = list(with_work)
        remaining = max(0, need - len(kept))
        kept.extend(empty[:remaining])
        if len(kept) != len(group):
            changed = True
        next_cards.extend(kept)
    have = Counter(str(card.get("type") or "") for card in next_cards)
    next_order = max((int(card.get("sort_order") or 0) for card in next_cards), default=-1) + 1
    for card_type, need in wanted.items():
        for _ in range(max(0, int(need) - int(have.get(card_type, 0)))):
            next_cards.append(default_card(card_type, next_order, is_default=True))
            next_order += 1
            changed = True
    ordered = _order_cards_by_type(next_cards)
    before_ids = [card.get("id") for card in cards]
    after_ids = [card.get("id") for card in ordered]
    if changed or before_ids != after_ids:
        doc["cards"] = ordered
        return True
    return False


def _stamp_week_slots(doc: dict, slots) -> bool:
    normalized = normalize_deliverables(slots)
    existing = doc.get("deliverable_slots")
    if existing is not None and card_types_from_slots(existing) == card_types_from_slots(normalized):
        return False
    doc["deliverable_slots"] = normalized
    return True


def _ensure_card_started(card: dict, languages: list[str], mix: dict | None = None) -> bool:
    changed = False
    if not card.get("started"):
        card["started"] = True
        changed = True
    if not card.get("destinations") and card.get("type") != "paid_ads":
        seed_destinations_for_card(card, languages, mix)
        changed = True
    if mix and mix.get("saved") and card.get("type") != "paid_ads":
        from backend.tg.posting_mix import collapse_mix_destinations

        before = list(card.get("destinations") or [])
        collapsed = collapse_mix_destinations(before, card.get("type") or "", languages, mix)
        rows = []
        for row in collapsed:
            item = dict(row)
            item.setdefault("id", _new_id("dest"))
            rows.append(item)
        if rows != before:
            card["destinations"] = rows
            changed = True
    return changed


def _project_client_view(project: dict) -> dict:
    """Shape project like TG client for tracker_settings helpers."""
    return project or {}


def _apply_plan_cards(project: dict, cards: list[dict]) -> bool:
    from backend.tg.plans import apply_monthly_card_rules, resolve_plan, stage_rows_for

    plan = resolve_plan(project)
    if plan.seeds_weekly_cards:
        return False
    order = [row["id"] for row in (stage_rows_for(project).get("short") or [])]
    return apply_monthly_card_rules(cards, plan, short_stage_ids=order)


def _ensure_week(project_id: str, year: int, month: int, week: int, actor: str) -> dict:
    from backend.tg.plans import MONTH_BOARD_WEEK, resolve_plan

    project = projects_col().find_one({"id": project_id}, {"_id": 0}) or {}
    client = _project_client_view(project)
    plan = resolve_plan(project)
    manual = not plan.seeds_weekly_cards
    slots = [] if manual else slots_for_week(client, year, month, week)
    ctx = _destination_context(project_id)
    languages = _week_languages(project_id)
    doc_id = weekly_doc_id(project_id, year, month, week)
    if manual and week != MONTH_BOARD_WEEK:
        return {
            "id": doc_id,
            "project_id": project_id,
            "client_id": project_id,
            "year": year,
            "month": month,
            "week": week,
            "cards": [],
            "deliverable_slots": [],
            "languages": languages,
            "updated_at": _now_iso(),
            "updated_by": actor,
        }
    if not manual and week_is_before_start(client, year, month, week):
        return {
            "id": doc_id,
            "project_id": project_id,
            "client_id": project_id,
            "year": year,
            "month": month,
            "week": week,
            "cards": [],
            "deliverable_slots": slots,
            "languages": languages,
            "updated_at": _now_iso(),
            "updated_by": actor,
        }
    existing = weekly_trackers_col().find_one({"id": doc_id}, {"_id": 0})
    before_current = False if manual else week_is_before_current(year, month, week)
    late = before_current
    from backend.trackers.editors import VIDEO_TYPES, default_editor_id, edit_hours_for

    if existing:
        if not manual and existing.get("deliverable_slots") is None:
            _stamp_week_slots(existing, slots)
            weekly_trackers_col().update_one(
                {"id": doc_id},
                {"$set": {"deliverable_slots": existing.get("deliverable_slots")}},
            )
        mix = ctx.get("posting_mix")
        languages = _week_languages(project_id)
        changed = False
        for card in existing.get("cards") or []:
            if isinstance(card, dict) and _ensure_card_started(card, languages, mix):
                changed = True
        if manual and _apply_plan_cards(project, existing.get("cards") or []):
            changed = True
        if changed:
            existing["updated_at"] = _now_iso()
            weekly_trackers_col().replace_one({"id": existing["id"]}, existing)
        return existing
    cards = [] if manual else seed_default_cards(slots)

    for card in cards:
        _ensure_card_started(card, languages, ctx.get("posting_mix"))
        if str(card.get("type") or "") in VIDEO_TYPES:
            card["editor_id"] = default_editor_id(project, late=late)
            card["edit_hours"] = edit_hours_for(project, card.get("type"))
    doc = {
        "id": doc_id,
        "project_id": project_id,
        "client_id": project_id,
        "year": year,
        "month": month,
        "week": week,
        "cards": cards,
        "deliverable_slots": slots,
        "languages": languages,
        "updated_at": _now_iso(),
        "updated_by": actor,
    }
    if before_current:
        _mark_incomplete_untracked(doc, by=actor)
    weekly_trackers_col().replace_one({"id": doc_id}, doc, upsert=True)
    return doc


def sync_weeks_from_deliverable_change(project_id: str, actor: str, from_week: tuple[int, int, int]) -> None:
    from backend.tg.plans import resolve_plan

    project = projects_col().find_one({"id": project_id}, {"_id": 0}) or {}
    if not resolve_plan(project).seeds_weekly_cards:
        return
    client = _project_client_view(project)
    ctx = _destination_context(project_id)
    languages = _week_languages(project_id)
    from_year, from_month, from_week_n = from_week
    for doc in weekly_trackers_col().find({"project_id": project_id}, {"_id": 0}):
        try:
            year = int(doc.get("year"))
            month = int(doc.get("month"))
            week = int(doc.get("week"))
        except (TypeError, ValueError):
            continue
        if (year, month) < (from_year, from_month):
            continue
        if year == from_year and month == from_month and week < from_week_n:
            continue
        if week_is_before_start(client, year, month, week):
            continue
        slots = slots_for_week(client, year, month, week)
        changed = _sync_week_cards(doc, slots)
        changed = _stamp_week_slots(doc, slots) or changed
        for card in doc.get("cards") or []:
            if isinstance(card, dict) and _ensure_card_started(card, languages, ctx.get("posting_mix")):
                changed = True
        if changed:
            doc["updated_at"] = _now_iso()
            doc["updated_by"] = actor
            weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)


def _profession_stage_catalog(project_id: str) -> dict:
    from backend.tg.plans import stage_rows_for

    project = projects_col().find_one(
        {"id": project_id}, {"_id": 0, "profession": 1, "plan": 1}
    ) or {}
    return stage_rows_for(project)


def _weekly_response(doc: dict, languages: list[str]) -> dict:
    project_id = doc.get("project_id") or doc.get("client_id")
    cards = _hydrate_cards(project_id, list(doc.get("cards") or []))
    slots = doc.get("deliverable_slots")
    project = projects_col().find_one({"id": project_id}, {"_id": 0}) or {}
    from backend.main.config import TRACKER_DELAY_PROOF_REQUIRED

    ctx = _destination_context(project_id)
    if ctx["destinations_mode"] == "posting_mix":
        languages = list(ctx["languages"])
    from backend.tg.plans import board_metrics, resolve_plan

    plan = resolve_plan(project)
    return {
        "tracker": {
            "id": doc.get("id"),
            "client_id": project_id,
            "client_name": project.get("name") or "",
            "year": doc.get("year"),
            "month": doc.get("month"),
            "week": doc.get("week"),
            "cards": cards,
            "deliverable_slots": normalize_deliverables(slots) if slots is not None else None,
            "languages": languages,
            "updated_at": doc.get("updated_at"),
            "updated_by": doc.get("updated_by"),
        },
        "languages": languages,
        "language_labels": ctx.get("language_labels") or {},
        "destinations_mode": ctx.get("destinations_mode") or "legacy",
        "posting_mix": ctx.get("posting_mix"),
        "delay_proof_required": bool(TRACKER_DELAY_PROOF_REQUIRED),
        "stages": _profession_stage_catalog(project_id),
        "metrics": board_metrics(project, cards),
        "plan": plan.profile(),
    }


# --- request bodies ---


class WeeklyGetBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int


class WeeklyMonthBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int


class WeeklyPocBody(BaseModel):
    year: int
    month: int


class WeeklySaveBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int
    cards: list[dict[str, Any]] = Field(default_factory=list)


class WeeklyClientBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None


class VideoShareBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int
    card_id: str


class DriveIngestBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int
    card_id: str
    drive_url: str = ""


class PublicShareCommentBody(BaseModel):
    text: str = ""
    timestamp_seconds: float = 0
    author_name: str = ""


class ClientVideoDecisionBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int
    card_id: str
    action: str = ""
    topic_id: str = ""


class ClientReviewBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int
    card_id: str
    text: str = ""
    timestamp_seconds: float = 0


class VoiceRerequestBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int
    card_id: str
    message: str = ""


class TrackerUploadStartBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int
    card_id: str
    filename: str = "video.mp4"
    content_type: str = "video/mp4"
    size: int = 0


class TrackerUploadFinishBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    year: int
    month: int
    week: int
    card_id: str
    stored_name: str
    filename: str = "video.mp4"
    content_type: str = "video/mp4"
    size: int = 0


class CustomGetBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None


class CustomSaveBody(BaseModel):
    client_id: Optional[str] = None
    project_id: Optional[str] = None
    tasks: list[dict[str, Any]] = Field(default_factory=list)


# --- weekly endpoints ---


def _persist_reconciled_transfers(doc: dict) -> dict:
    """Expire dead Drive copies so the UI unlocks for retry."""
    if not isinstance(doc, dict):
        return doc
    cards = list(doc.get("cards") or [])
    changed = False
    next_cards = []
    for card in cards:
        row = dict(card) if isinstance(card, dict) else card
        if isinstance(row, dict) and reconcile_card_transfer(row):
            changed = True
        next_cards.append(row)
    if not changed:
        return doc
    doc = {**doc, "cards": next_cards, "updated_at": _now_iso()}
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    return doc


@router.post("/weekly.tracker.get")
@_with_project_stages
def weekly_tracker_get(body: WeeklyGetBody, auth: dict = Depends(current_user)):
    project_id = _pid(body)
    _validate_week(body.year, body.month, body.week)
    _require_tracker_project(auth, project_id)
    languages = _week_languages(project_id)
    doc = _ensure_week(
        project_id, body.year, body.month, body.week, auth.get("email") or auth["user_id"]
    )
    doc = _persist_reconciled_transfers(doc)
    doc = _filter_week_for_domains(
        _filter_week_for_editor(doc, auth), auth, project_id
    )
    return _weekly_response(doc, languages)


@router.post("/weekly.tracker.month.summary")
def weekly_tracker_month_summary(
    body: WeeklyMonthBody, auth: dict = Depends(current_user)
):
    project_id = _pid(body)
    _validate_month(body.year, body.month)
    _require_tracker_project(auth, project_id)
    allowed = _allowed_card_types_for_auth(auth, project_id)
    docs = {
        int(d.get("week") or 0): d
        for d in weekly_trackers_col().find(
            {
                "project_id": project_id,
                "year": body.year,
                "month": body.month,
            },
            {"_id": 0},
        )
    }
    project = projects_col().find_one({"id": project_id}, {"_id": 0}) or {}
    weeks = []
    for week in _weeks_in_month(body.year, body.month):
        if week_is_before_start(project, body.year, body.month, week):
            weeks.append({"week": week, "out": 0, "total": 0, "to_start": 0})
            continue
        week_doc = docs.get(week)
        week_slots = (week_doc or {}).get("deliverable_slots")
        if week_slots is None:
            week_slots = slots_for_week(project, body.year, body.month, week)
        weeks.append(
            _week_summary_from_cards(
                week,
                _filter_cards_for_types(
                    week_doc.get("cards") if week_doc else None, allowed
                ),
                _filter_slots_for_types(week_slots, allowed),
            )
        )
    return {"weeks": weeks}


@router.post("/weekly.tracker.poc.summary")
def weekly_tracker_poc_summary(body: WeeklyPocBody, auth: dict = Depends(current_user)):
    _validate_month(body.year, body.month)
    week_ids = _weeks_in_month(body.year, body.month)
    projects = [
        project
        for project in project_list(auth)["projects"]
        if not str(project.get("migrated_from_plug") or "").strip()
    ]
    clients_out = []
    totals = {week: {"week": week, "out": 0, "total": 0, "to_start": 0} for week in week_ids}
    for project in projects:
        project_id = project["id"]
        docs = {
            int(d.get("week") or 0): d
            for d in weekly_trackers_col().find(
                {"project_id": project_id, "year": body.year, "month": body.month},
                {"_id": 0},
            )
        }
        weeks = []
        for week in week_ids:
            if week_is_before_start(project, body.year, body.month, week):
                weeks.append({"week": week, "out": 0, "total": 0, "to_start": 0})
                continue
            week_doc = docs.get(week)
            week_slots = (week_doc or {}).get("deliverable_slots")
            weeks.append(
                _week_summary_from_cards(
                    week,
                    (week_doc.get("cards") if week_doc else None),
                    week_slots if week_slots is not None else slots_for_week(project, body.year, body.month, week),
                )
            )
        for row in weeks:
            totals[row["week"]]["out"] += row["out"]
            totals[row["week"]]["total"] += row["total"]
            totals[row["week"]]["to_start"] += row["to_start"]
        clients_out.append(
            {
                "client_id": project_id,
                "name": project.get("name") or "Untitled",
                "weeks": weeks,
            }
        )
    clients_out.sort(key=lambda row: (row["name"] or "").lower())
    return {"weeks": [totals[week] for week in week_ids], "clients": clients_out}


@router.post("/weekly.tracker.mark-missed")
@_with_project_stages
def weekly_tracker_mark_missed(body: WeeklyClientBody, auth: dict = Depends(current_user)):
    require_internal(auth)
    project_id = _pid(body)
    project = _require_project(auth, project_id)
    actor = auth.get("email") or auth["user_id"]
    current = current_week_tuple()
    start = tracker_start_tuple(project)
    existing_docs = list(weekly_trackers_col().find({"project_id": project_id}, {"_id": 0}))
    week_keys = set()
    if start and start < current:
        week_keys.update(key for key in iter_weeks_inclusive(start, current) if key < current)
    for doc in existing_docs:
        try:
            key = (int(doc.get("year")), int(doc.get("month")), int(doc.get("week")))
        except (TypeError, ValueError):
            continue
        if key < current:
            week_keys.add(key)
    marked_cards = 0
    marked_weeks = 0
    for year, month, week in sorted(week_keys):
        if not week_is_before_current(year, month, week):
            continue
        doc = _ensure_week(project_id, year, month, week, actor)
        if not _mark_incomplete_untracked(doc, by=actor):
            continue
        doc["updated_at"] = _now_iso()
        doc["updated_by"] = actor
        weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
        marked_weeks += 1
        marked_cards += sum(
            1
            for card in (doc.get("cards") or [])
            if isinstance(card, dict) and is_did_not_track(card.get("marking"))
        )
    return {"marked_cards": marked_cards, "marked_weeks": marked_weeks}


@router.post("/weekly.tracker.save")
@_with_project_stages
def weekly_tracker_save(body: WeeklySaveBody, auth: dict = Depends(current_user)):
    if not (is_internal(auth) or is_editor(auth)):
        raise HTTPException(403, "Internal or editor users only")
    project_id = _pid(body)
    _validate_week(body.year, body.month, body.week)
    _require_tracker_project(auth, project_id)
    languages = _week_languages(project_id)
    actor = auth.get("email") or auth["user_id"]
    existing = _ensure_week(project_id, body.year, body.month, body.week, actor)
    existing_by_id = {
        str(row.get("id")): row
        for row in (existing.get("cards") or [])
        if isinstance(row, dict) and row.get("id")
    }
    if is_editor(auth):
        cards = []
        touched = {str(row.get("id")) for row in (body.cards or []) if isinstance(row, dict) and row.get("id")}
        for index, incoming in enumerate(body.cards or []):
            if not isinstance(incoming, dict) or not incoming.get("id"):
                continue
            previous = existing_by_id.get(str(incoming.get("id")))
            if not previous or not _editor_owns_card(auth, previous):
                raise HTTPException(403, "Card is not assigned to you")
            card = _merge_editor_card_save(previous, dict(incoming))
            card["sort_order"] = previous.get("sort_order", index)
            card["marking"] = normalize_marking(card.get("marking"))
            _advance_tracker_stage(card)
            cards.append(card)
        # Keep untouched cards (including other editors' cards) intact.
        for row in existing.get("cards") or []:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            if str(row.get("id")) in touched:
                continue
            cards.append(row)
    else:
        require_internal(auth)
        allowed_types = _allowed_card_types_for_auth(auth, project_id)
        cards = []
        for index, incoming in enumerate(body.cards or []):
            card = dict(incoming)
            previous = existing_by_id.get(str(card.get("id")))
            if previous:
                _assert_card_type_allowed(auth, project_id, previous.get("type"))
            _assert_card_type_allowed(auth, project_id, card.get("type"))
            card["sort_order"] = index if card.get("sort_order") is None else card["sort_order"]
            card["marking"] = normalize_marking(card.get("marking"))
            if card.get("started") and not card.get("destinations"):
                seed_destinations_for_card(card, languages, _destination_context(project_id).get("posting_mix"))
            card.pop("generated_posts", None)
            card.pop("live_posts", None)
            card.pop("template_topic", None)
            card.pop("yt_locales", None)
            requested_complete = _card_is_complete(card)
            _advance_tracker_stage(card)
            if requested_complete and (
                _can_confirm_complete(card) or (previous and _card_is_complete(previous))
            ):
                stages = _stage_order(str(card.get("type") or ""))
                if stages:
                    card["stage"] = stages[-1]
            cards.append(card)
        # Domain-scoped saves must not wipe cards outside the caller's domains.
        if allowed_types is not None:
            kept_ids = {
                str(row.get("id"))
                for row in cards
                if isinstance(row, dict) and row.get("id")
            }
            for row in existing.get("cards") or []:
                if not isinstance(row, dict):
                    continue
                card_type = str(row.get("type") or "")
                if card_type in allowed_types:
                    continue
                row_id = str(row.get("id") or "")
                if row_id and row_id in kept_ids:
                    continue
                cards.append(row)
        from backend.tg.plans import resolve_plan

        saving_plan = resolve_plan(
            projects_col().find_one({"id": project_id}, {"_id": 0, "plan": 1, "profession": 1}) or {}
        )
        if saving_plan.seeds_weekly_cards and week_is_before_current(body.year, body.month, body.week):
            for card in cards:
                if allowed_types is not None and str(card.get("type") or "") not in allowed_types:
                    continue
                if not _card_is_complete(card):
                    continue
                previous = existing_by_id.get(str(card.get("id")))
                if previous and _card_is_complete(previous):
                    continue
                if not has_delay_proof(card):
                    from backend.main.config import TRACKER_DELAY_PROOF_REQUIRED
                    raise HTTPException(
                        400,
                        "This task is from an earlier week. Add a reason for the delay and "
                        "upload proof (voice, chat screenshot, or call history) before marking it completed."
                        if TRACKER_DELAY_PROOF_REQUIRED
                        else "This task is from an earlier week. Add a reason for the delay before marking it completed.",
                    )
                if not str(card.get("delay_recorded_at") or "").strip():
                    card["delay_recorded_at"] = _now_iso()
                card["delay_recorded_by"] = actor
    from backend.tg.database import ensure_plan_item_for_tracker_card

    from backend.tg.plans import resolve_plan

    plan_project = projects_col().find_one({"id": project_id}, {"_id": 0}) or {}
    _apply_plan_cards(plan_project, cards)
    manual_plan = not resolve_plan(plan_project).seeds_weekly_cards
    for card in cards:
        previous = existing_by_id.get(str(card.get("id")))
        apply_card_history(previous, card, by=actor)
        _sync_posted_urls_from_destinations(project_id, previous, card)
        # Keep plan_items in sync so metadata/regenerate can resolve tracker scripts.
        assets = card.get("assets") if isinstance(card.get("assets"), dict) else {}
        if str(assets.get("script_text") or "").strip() or card.get("content_plan_item_id"):
            ensure_plan_item_for_tracker_card(project_id, card)
    cards.sort(key=lambda row: int(row.get("sort_order") or 0))
    doc = {
        **existing,
        "cards": cards,
        "deliverable_slots": (
            existing.get("deliverable_slots")
            if is_editor(auth) or manual_plan
            else slots_from_card_types(card.get("type") for card in cards)
        ),
        "languages": languages,
        "updated_at": _now_iso(),
        "updated_by": actor,
    }
    weekly_trackers_col().replace_one({"id": existing["id"]}, {**doc}, upsert=True)
    return _weekly_response(
        _filter_week_for_domains(_filter_week_for_editor(doc, auth), auth, project_id),
        languages,
    )


@router.post("/weekly.tracker.script-links.get")
def weekly_tracker_script_links_get(
    body: WeeklyClientBody, auth: dict = Depends(current_user)
):
    project_id = _pid(body)
    _require_project(auth, project_id)
    allowed = _allowed_card_types_for_auth(auth, project_id)
    placements = []
    for doc in weekly_trackers_col().find({"project_id": project_id}, {"_id": 0}):
        for card in doc.get("cards") or []:
            item_id = card.get("content_plan_item_id")
            if not item_id:
                continue
            if allowed is not None and str(card.get("type") or "") not in allowed:
                continue
            placements.append(
                {
                    "item_id": item_id,
                    "year": doc.get("year"),
                    "month": doc.get("month"),
                    "week": doc.get("week"),
                    "card_id": card.get("id"),
                    "card_title": card.get("title"),
                    "card_type": card.get("type"),
                }
            )
    return {"placements": placements}


@router.post("/weekly.tracker.attach-script")
@_with_project_stages
def weekly_tracker_attach_script(body: dict, auth: dict = Depends(current_user)):
    require_internal(auth)
    project_id = (body or {}).get("project_id") or (body or {}).get("client_id")
    year = int((body or {}).get("year"))
    month = int((body or {}).get("month"))
    week = int((body or {}).get("week"))
    item_id = (body or {}).get("item_id")
    card_id = (body or {}).get("card_id")
    _validate_week(year, month, week)
    _require_project(auth, project_id)
    languages = _week_languages(project_id)
    doc = _ensure_week(project_id, year, month, week, auth.get("email") or auth["user_id"])
    cards = list(doc.get("cards") or [])

    # pull script from plan_items / content_plan first (needed for card type + already check)
    from backend.main.db import plan_items_col, projects_col

    script = ""
    topic_id = None
    title = ""
    item_format = ""
    pi = plan_items_col().find_one({"id": item_id, "project_id": project_id}, {"_id": 0})
    if pi:
        script = pi.get("script") or ""
        topic_id = pi.get("topic_id")
        title = pi.get("title") or ""
        item_format = str(pi.get("format") or "")
    else:
        project = projects_col().find_one({"id": project_id}, {"_id": 0, "content_plan": 1})
        for item in ((project or {}).get("content_plan") or {}).get("items") or []:
            if item.get("id") == item_id:
                script = item.get("script") or ""
                topic_id = item.get("topic_id")
                title = (
                    item.get("title_en")
                    or item.get("working_title")
                    or item.get("topic_text")
                    or ""
                )
                item_format = str(item.get("format") or "")
                break

    fmt = item_format.strip().lower()
    preferred_type = "short" if fmt.startswith("short") else "long_video"
    _assert_card_type_allowed(auth, project_id, preferred_type)

    target = None
    created = False
    if card_id:
        target = next((c for c in cards if c.get("id") == card_id), None)
        if not target:
            raise HTTPException(404, "Card not found")
        _assert_card_type_allowed(auth, project_id, target.get("type"))
    else:
        # Scripts page: never clobber an occupied card.
        # 1) empty slot of the right type  2) else create a new card
        target = next(
            (
                c
                for c in cards
                if c.get("type") == preferred_type and not _card_has_work(c)
            ),
            None,
        )
        if not target:
            sort_order = max((int(c.get("sort_order") or 0) for c in cards), default=-1) + 1
            target = default_card(preferred_type, sort_order, is_default=False)
            cards.append(target)
            created = True

    already = str(target.get("content_plan_item_id") or "") == str(item_id or "")
    assets = dict(target.get("assets") or _empty_assets())
    assets["script_text"] = script
    assets["script_source"] = "content_plan"
    target["assets"] = assets
    target["content_plan_item_id"] = item_id
    if not str(topic_id or "").strip() and item_id and pi:
        from backend.tg.database import claim_plan_item_topic
        topic_id = claim_plan_item_topic(project_id, item_id)
    # Choosing an existing script replaces the card's topic, including a previous custom one.
    target["topic_id"] = str(topic_id or "").strip() or None
    if title and not already:
        target["title"] = title
    target["started"] = True
    if not target.get("destinations"):
        seed_destinations_for_card(target, languages, _destination_context(project_id).get("posting_mix"))
    if not already:
        # New script: drop the previous custom-script timeline. Hydrate can bump
        # metadata/posted again if this topic already has them.
        target["stage"] = "script_generated"
    _at_least_stage(target, "script_generated")
    doc["cards"] = _order_cards_by_type(cards)
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = auth.get("email") or auth["user_id"]
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    response = _weekly_response(
        _filter_week_for_domains(doc, auth, project_id), languages
    )
    response["status"] = "already" if already else ("created" if created else "attached")
    response["card_id"] = target.get("id")
    return response


@router.post("/weekly.tracker.note.add")
def weekly_tracker_note_add(body: dict, auth: dict = Depends(current_user)):
    if not (is_internal(auth) or is_editor(auth)):
        raise HTTPException(403, "Internal or editor users only")
    project_id = (body or {}).get("project_id") or (body or {}).get("client_id")
    year = int((body or {}).get("year"))
    month = int((body or {}).get("month"))
    week = int((body or {}).get("week"))
    card_id = (body or {}).get("card_id")
    key = _note_array_key(body)
    if is_editor(auth) and key == "doctor_notes":
        raise HTTPException(403, "Editors cannot add doctor notes")
    text = str((body or {}).get("text") or "")
    _validate_week(year, month, week)
    _require_tracker_project(auth, project_id)
    languages = _week_languages(project_id)
    doc = _ensure_week(project_id, year, month, week, auth.get("email") or auth["user_id"])
    cards = list(doc.get("cards") or [])
    card = next((c for c in cards if c.get("id") == card_id), None)
    if not card:
        raise HTTPException(404, "Card not found")
    if not _editor_owns_card(auth, card):
        raise HTTPException(403, "Card is not assigned to you")
    _assert_card_type_allowed(auth, project_id, card.get("type"))
    if key == "editor_notes" and str(card.get("type") or "") not in VIDEO_TYPES:
        raise HTTPException(400, "Editor notes are only allowed on long and short videos")
    previous = dict(card)
    notes = list(card.get(key) or [])
    notes.append(
        {
            "id": _new_id("note"),
            "text": text,
            "language": (body or {}).get("language") or "all",
            "attachments": (body or {}).get("attachments") or [],
            "created_by": auth.get("email") or auth["user_id"],
            "created_at": _now_iso(),
        }
    )
    card[key] = notes
    _advance_tracker_stage(card)
    apply_card_history(previous, card, by=auth.get("email") or auth["user_id"])
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    return _weekly_response(
        _filter_week_for_domains(_filter_week_for_editor(doc, auth), auth, project_id),
        languages,
    )


_TRACKER_FILES_DIR = Path(__file__).resolve().parents[1] / "social_assets" / "tracker_files"
_MAX_TRACKER_FILE_BYTES = 500 * 1024 * 1024
_MAX_TRACKER_VIDEO_BYTES = 5 * 1024 * 1024 * 1024
_VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".m4v", ".mkv"}


def _upload_limit(target: str, content_type: str) -> int:
    kind = (content_type or "").split(";")[0].strip().lower()
    if target == "video_url" or kind.startswith("video/"):
        return _MAX_TRACKER_VIDEO_BYTES
    return _MAX_TRACKER_FILE_BYTES


def _limit_label(limit: int) -> str:
    if limit >= 1024 * 1024 * 1024:
        return f"{limit // (1024 * 1024 * 1024)} GB"
    return f"{limit // (1024 * 1024)} MB"


def _upload_size(upload: UploadFile) -> int:
    stream = upload.file
    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(0)
    return int(size or 0)


def _safe_video_name(filename: str) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in _VIDEO_SUFFIXES:
        suffix = ".mp4"
    return f"{uuid.uuid4().hex}{suffix}"


def _store_tracker_upload(filename: str, content: bytes, content_type: str) -> str:
    from backend.tg.config import settings
    from backend.tg.services.gcs_storage import upload_bytes

    try:
        return upload_bytes("tracker_files", filename, content, content_type=content_type)
    except Exception as exc:  # noqa: BLE001
        print(f"[tracker] GCS upload failed, using local disk: {exc}", flush=True)
        _TRACKER_FILES_DIR.mkdir(parents=True, exist_ok=True)
        (_TRACKER_FILES_DIR / filename).write_bytes(content)
        base = str(getattr(settings, "BASE_URL", "") or "").rstrip("/")
        if base:
            return f"{base}/social_assets/tracker_files/{filename}"
        return f"/social_assets/tracker_files/{filename}"


def _store_tracker_stream(filename: str, stream, size: int, content_type: str) -> str:
    from backend.tg.services.gcs_storage import upload_stream

    try:
        return upload_stream("tracker_files", filename, stream, size, content_type)
    except Exception as exc:  # noqa: BLE001
        if size > _MAX_TRACKER_FILE_BYTES:
            print(f"[tracker] GCS stream upload failed: {exc}", flush=True)
            raise HTTPException(502, "Storage upload failed") from exc
        print(f"[tracker] GCS stream upload failed, using local disk: {exc}", flush=True)
        stream.seek(0)
        return _store_tracker_upload(filename, stream.read(), content_type)


@router.post("/weekly.tracker.file.upload")
async def weekly_tracker_file_upload(
    client_id: str = Form(...),
    year: int = Form(...),
    month: int = Form(...),
    week: int = Form(...),
    card_id: str = Form(...),
    file: UploadFile = File(...),
    target: str = Form("pending"),
    language: str = Form("all"),
    text: str = Form(""),
    auth: dict = Depends(current_user),
):
    if not (is_internal(auth) or is_editor(auth)):
        raise HTTPException(403, "Internal or editor users only")
    _validate_week(year, month, week)
    _require_tracker_project(auth, client_id)
    actor = auth.get("email") or auth["user_id"]
    languages = _week_languages(client_id)
    doc = _ensure_week(client_id, year, month, week, actor)
    cards = list(doc.get("cards") or [])
    card = next((row for row in cards if str(row.get("id")) == str(card_id)), None)
    if not card:
        raise HTTPException(404, "Card not found")
    if not _editor_owns_card(auth, card):
        raise HTTPException(403, "Card is not assigned to you")
    _assert_card_type_allowed(auth, client_id, card.get("type"))
    if is_editor(auth) and target not in {"pending", "video_url", "audio_url"}:
        raise HTTPException(403, "Editors can only upload video/audio or note attachments")
    previous = dict(card)

    original_name = Path(file.filename or "proof").name or "proof"
    suffix = Path(original_name).suffix.lower() or ""
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    content_type = (file.content_type or "application/octet-stream").split(";")[0].strip()
    size = _upload_size(file)
    limit = _upload_limit(target, content_type)
    if size <= 0:
        raise HTTPException(400, "Empty file")
    if size > limit:
        raise HTTPException(400, f"File is larger than {_limit_label(limit)}.")

    import asyncio

    public_url = await asyncio.to_thread(
        _store_tracker_stream,
        stored_name,
        file.file,
        size,
        content_type or "application/octet-stream",
    )
    record = {
        "id": _new_id("file"),
        "url": public_url,
        "name": original_name,
        "content_type": content_type,
        "target": target,
        "language": language or "all",
        "text": text or "",
        "created_by": actor,
        "created_at": _now_iso(),
    }

    changed = False
    if target == "doctor_files":
        files = list(card.get("doctor_files") or [])
        files.append(record)
        card["doctor_files"] = files
        changed = True
    elif target == "video_url":
        assets = dict(card.get("assets") or {})
        assets["video_url"] = public_url
        assets["video_transfer_status"] = "ready"
        card["assets"] = assets
        link = ensure_share_link(
            project_id=client_id,
            year=year,
            month=month,
            week=week,
            card_id=str(card.get("id")),
            title=str(card.get("title") or ""),
            video_url=public_url,
            created_by=actor,
        )
        mark_card_public_share(card, link)
        changed = True
    elif target == "audio_url":
        assets = dict(card.get("assets") or {})
        assets["audio_url"] = public_url
        card["assets"] = assets
        changed = True
    if changed:
        _advance_tracker_stage(card)
        apply_card_history(previous, card, by=actor)
        doc["cards"] = cards
        doc["updated_at"] = _now_iso()
        doc["updated_by"] = actor
        weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)

    response = _weekly_response(
        _filter_week_for_domains(_filter_week_for_editor(doc, auth), auth, client_id),
        languages,
    )
    response["file"] = record
    if target == "video_url":
        token = str((card.get("assets") or {}).get("public_share_token") or "")
        if token:
            response["share_url"] = public_share_url(token)
            response["share_token"] = token
    return response


def _tracker_video_card(auth: dict, project_id: str, year: int, month: int, week: int, card_id: str):
    if not (is_internal(auth) or is_editor(auth)):
        raise HTTPException(403, "Internal or editor users only")
    _validate_week(year, month, week)
    _require_tracker_project(auth, project_id)
    actor = auth.get("email") or auth["user_id"]
    languages = _week_languages(project_id)
    doc = _ensure_week(project_id, year, month, week, actor)
    cards = list(doc.get("cards") or [])
    card = next((row for row in cards if str(row.get("id")) == str(card_id)), None)
    if not card:
        raise HTTPException(404, "Card not found")
    if not _editor_owns_card(auth, card):
        raise HTTPException(403, "Card is not assigned to you")
    _assert_card_type_allowed(auth, project_id, card.get("type"))
    return actor, languages, doc, cards, card


@router.post("/weekly.tracker.file.upload.start")
def weekly_tracker_file_upload_start(
    body: TrackerUploadStartBody,
    request: Request,
    auth: dict = Depends(current_user),
):
    """Hand the browser a storage session so a large video does not pass through the API."""
    project_id = _pid(body)
    content_type = (body.content_type or "video/mp4").split(";")[0].strip().lower()
    if not content_type.startswith("video/"):
        raise HTTPException(400, "Upload a video file")
    if body.size <= 0:
        raise HTTPException(400, "Empty file")
    if body.size > _MAX_TRACKER_VIDEO_BYTES:
        raise HTTPException(400, f"File is larger than {_limit_label(_MAX_TRACKER_VIDEO_BYTES)}.")
    _tracker_video_card(auth, project_id, body.year, body.month, body.week, body.card_id)
    stored_name = _safe_video_name(body.filename)
    origin = (request.headers.get("origin") or "").strip()
    from backend.tg.services.gcs_storage import start_resumable_upload

    try:
        session_url = start_resumable_upload(
            "tracker_files",
            stored_name,
            content_type,
            body.size,
            origin,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[tracker] resumable session failed: {exc}", flush=True)
        raise HTTPException(502, "Could not start the storage upload") from exc
    return {
        "session_url": session_url,
        "stored_name": stored_name,
        "content_type": content_type,
    }


@router.post("/weekly.tracker.file.upload.finish")
@_with_project_stages
def weekly_tracker_file_upload_finish(body: TrackerUploadFinishBody, auth: dict = Depends(current_user)):
    project_id = _pid(body)
    stored_name = Path(str(body.stored_name or "")).name
    if not stored_name or stored_name != str(body.stored_name or "") or ".." in stored_name:
        raise HTTPException(400, "Unknown upload")
    actor, languages, doc, cards, card = _tracker_video_card(
        auth, project_id, body.year, body.month, body.week, body.card_id
    )
    from backend.tg.services.gcs_storage import blob_public_url

    try:
        public_url = blob_public_url("tracker_files", stored_name)
    except Exception as exc:  # noqa: BLE001
        print(f"[tracker] uploaded video is missing: {exc}", flush=True)
        raise HTTPException(400, "The video did not finish uploading") from exc
    previous = dict(card)
    assets = dict(card.get("assets") or {})
    assets["video_url"] = public_url
    assets["video_transfer_status"] = "ready"
    card["assets"] = assets
    link = ensure_share_link(
        project_id=project_id,
        year=body.year,
        month=body.month,
        week=body.week,
        card_id=str(card.get("id")),
        title=str(card.get("title") or ""),
        video_url=public_url,
        created_by=actor,
    )
    mark_card_public_share(card, link)
    _advance_tracker_stage(card)
    apply_card_history(previous, card, by=actor)
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = actor
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    response = _weekly_response(
        _filter_week_for_domains(_filter_week_for_editor(doc, auth), auth, project_id),
        languages,
    )
    response["file"] = {
        "url": public_url,
        "name": Path(body.filename or stored_name).name,
        "content_type": body.content_type or "video/mp4",
        "size": body.size,
    }
    response["share_url"] = link.get("share_url")
    response["share_token"] = link.get("token")
    return response


_VOICE_TYPES = {"audio/webm", "audio/mp4", "audio/mpeg", "audio/wav", "audio/ogg", "audio/mp3", "video/webm"}


def _require_client_card(auth: dict, project_id: str, year: int, month: int, week: int, card_id: str):
    if not is_client(auth):
        raise HTTPException(403, "Client users only")
    _validate_week(year, month, week)
    _bind_project_stages(project_id)
    _require_tracker_project(auth, project_id)
    actor = auth.get("email") or auth["user_id"]
    languages = _week_languages(project_id)
    doc = _ensure_week(project_id, year, month, week, actor)
    cards = list(doc.get("cards") or [])
    card = next((row for row in cards if str(row.get("id")) == str(card_id)), None)
    if not card:
        raise HTTPException(404, "Card not found")
    _assert_card_type_allowed(auth, project_id, card.get("type"))
    return actor, languages, doc, cards, card


@router.post("/weekly.tracker.client.voice")
async def weekly_tracker_client_voice(
    client_id: str = Form(...),
    year: int = Form(...),
    month: int = Form(...),
    week: int = Form(...),
    card_id: str = Form(...),
    file: UploadFile = File(...),
    auth: dict = Depends(current_user),
):
    actor, languages, doc, cards, card = _require_client_card(
        auth, client_id, year, month, week, card_id
    )
    if not client_can_submit_voice(card):
        raise HTTPException(400, "Voice can be submitted after the script is ready and before the video is attached")
    content_type = (file.content_type or "audio/webm").split(";")[0].strip().lower()
    if content_type not in _VOICE_TYPES and not content_type.startswith("audio/"):
        raise HTTPException(400, "Record a voice note")
    content = await file.read()
    if not content:
        raise HTTPException(400, "Empty recording")
    if len(content) > _MAX_TRACKER_FILE_BYTES:
        raise HTTPException(400, "Recording is larger than 500 MB.")
    suffix = Path(file.filename or "voice.webm").suffix.lower() or ".webm"
    public_url = _store_tracker_upload(f"{uuid.uuid4().hex}{suffix}", content, content_type)
    previous = dict(card)
    assets = dict(card.get("assets") or {})
    assets["audio_url"] = public_url
    card["assets"] = assets
    card.pop("voice_request", None)
    _advance_tracker_stage(card)
    apply_card_history(previous, card, by=actor)
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = actor
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    return _weekly_response(
        _filter_week_for_domains(doc, auth, client_id),
        languages,
    )


def _voice_download_name(url: str) -> str:
    name = Path(str(url or "").split("?", 1)[0]).name or "voice.webm"
    cleaned = "".join(ch for ch in name if ch.isalnum() or ch in "._-") or "voice.webm"
    return cleaned[:120]


def _read_voice_bytes(url: str) -> tuple[bytes, str, str]:
    """Read a tracker voice file from local storage or this app's bucket."""
    import urllib.request
    from urllib.parse import urlparse

    value = str(url or "").strip()
    if not value:
        raise HTTPException(404, "There is no voice recording")
    filename = _voice_download_name(value)
    local_name = Path(value.split("?", 1)[0]).name
    if "/social_assets/tracker_files/" in value or value.startswith("/social_assets/tracker_files/"):
        path = (_TRACKER_FILES_DIR / local_name).resolve()
        root = _TRACKER_FILES_DIR.resolve()
        if root not in path.parents or not path.is_file():
            raise HTTPException(404, "Voice recording file is missing")
        return path.read_bytes(), "audio/webm", filename

    parsed = urlparse(value)
    from backend.main.config import settings
    bucket = str(getattr(settings, "GCS_BUCKET_NAME", "") or "").strip()
    prefix = f"/{bucket}/tracker_files/"
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.netloc != "storage.googleapis.com"
        or not bucket
        or not parsed.path.startswith(prefix)
    ):
        raise HTTPException(400, "This recording cannot be downloaded")
    try:
        with urllib.request.urlopen(value, timeout=60) as response:
            data = response.read(_MAX_TRACKER_FILE_BYTES + 1)
            content_type = response.headers.get_content_type() or "audio/webm"
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, "Could not download the recording") from exc
    if len(data) > _MAX_TRACKER_FILE_BYTES:
        raise HTTPException(400, "Recording is larger than 500 MB.")
    return data, content_type.split(";")[0].strip() or "audio/webm", filename


@router.post("/weekly.tracker.voice.download")
def weekly_tracker_voice_download(body: VoiceRerequestBody, auth: dict = Depends(current_user)):
    if not (is_internal(auth) or is_editor(auth)):
        raise HTTPException(403, "Internal or editor users only")
    project_id = _pid(body)
    _validate_week(body.year, body.month, body.week)
    _require_tracker_project(auth, project_id)
    doc = weekly_trackers_col().find_one(
        {"project_id": project_id, "year": body.year, "month": body.month, "week": body.week},
        {"_id": 0, "cards": 1},
    )
    cards = list((doc or {}).get("cards") or [])
    card = next((row for row in cards if str(row.get("id")) == str(body.card_id)), None)
    if not card:
        raise HTTPException(404, "Card not found")
    if not _editor_owns_card(auth, card):
        raise HTTPException(403, "Card is not assigned to you")
    assets = card.get("assets") if isinstance(card.get("assets"), dict) else {}
    data, content_type, filename = _read_voice_bytes(str(assets.get("audio_url") or ""))
    return Response(
        content=data,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/weekly.tracker.voice.rerequest")
@_with_project_stages
def weekly_tracker_voice_rerequest(body: VoiceRerequestBody, auth: dict = Depends(current_user)):
    if not (is_internal(auth) or is_editor(auth)):
        raise HTTPException(403, "Internal or editor users only")
    project_id = _pid(body)
    _validate_week(body.year, body.month, body.week)
    _require_tracker_project(auth, project_id)
    actor = auth.get("email") or auth["user_id"]
    languages = _week_languages(project_id)
    doc = _ensure_week(project_id, body.year, body.month, body.week, actor)
    cards = list(doc.get("cards") or [])
    card = next((row for row in cards if str(row.get("id")) == str(body.card_id)), None)
    if not card:
        raise HTTPException(404, "Card not found")
    if not _editor_owns_card(auth, card):
        raise HTTPException(403, "Card is not assigned to you")
    _assert_card_type_allowed(auth, project_id, card.get("type"))
    if str(card.get("type") or "") not in VIDEO_TYPES:
        raise HTTPException(400, "Voice recording is only for video cards")
    if _has_video_file(card):
        raise HTTPException(400, "The video is already attached")
    assets = dict(card.get("assets") or {})
    if not str(assets.get("audio_url") or "").strip():
        raise HTTPException(400, "There is no voice recording to replace")
    message = str(body.message or "").strip()
    if not message:
        raise HTTPException(400, "Write why a new recording is needed")
    if len(message) > 500:
        raise HTTPException(400, "Keep the note under 500 characters")
    previous = dict(card)
    assets["audio_url"] = ""
    card["assets"] = assets
    card["voice_request"] = {
        "requested_at": _now_iso(),
        "requested_by": actor,
        "message": message,
    }
    if str(card.get("stage") or "") == "audio_generated":
        card["stage"] = "script_generated"
    _advance_tracker_stage(card)
    apply_card_history(previous, card, by=actor)
    card["history"] = merge_history(
        card.get("history"),
        [history_event("asset", "Asked for the voice recording again", detail=message)],
        by=actor,
    )
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = actor
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    return _weekly_response(
        _filter_week_for_domains(_filter_week_for_editor(doc, auth), auth, project_id),
        languages,
    )


def _save_review_card(doc, cards, card, previous, actor, languages, auth, project_id, label: str):
    _advance_tracker_stage(card)
    apply_card_history(previous, card, by=actor)
    card["history"] = merge_history(
        card.get("history"),
        [history_event("stage", label)],
        by=actor,
    )
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = actor
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    return _weekly_response(
        _filter_week_for_domains(_filter_week_for_editor(doc, auth), auth, project_id),
        languages,
    )


def _patch_card_assets(
    *,
    doc_id: str,
    card_id: str,
    asset_updates: dict,
    actor: str = "",
    mutate_card=None,
) -> None:
    """Persist asset fields on one card without clobbering concurrent edits."""
    fresh = weekly_trackers_col().find_one({"id": doc_id})
    if not fresh:
        return
    cards = list(fresh.get("cards") or [])
    for index, row in enumerate(cards):
        if not isinstance(row, dict) or str(row.get("id")) != str(card_id):
            continue
        assets = dict(row.get("assets") or {})
        assets.update(asset_updates)
        row["assets"] = assets
        if mutate_card:
            mutate_card(row)
        cards[index] = row
        break
    fresh["cards"] = cards
    fresh["updated_at"] = _now_iso()
    if actor:
        fresh["updated_by"] = actor
    weekly_trackers_col().replace_one({"id": doc_id}, fresh, upsert=True)


@router.post("/weekly.tracker.video.ingest_drive")
@_with_project_stages
def weekly_tracker_video_ingest_drive(body: DriveIngestBody, auth: dict = Depends(current_user)):
    """Start Drive→GCS in the background and return a public share link immediately."""
    import threading

    from backend.tg.services.drive_to_gcs import is_drive_url, transfer_drive_url_to_gcs

    project_id = _pid(body)
    actor, languages, doc, cards, card = _tracker_video_card(
        auth, project_id, body.year, body.month, body.week, body.card_id
    )
    drive_url = str(body.drive_url or "").strip().split()[0]
    if not drive_url:
        raise HTTPException(400, "Paste a Google Drive link")
    if not (is_drive_url(drive_url) or playable_video_url(drive_url)):
        raise HTTPException(400, "Use a Google Drive or direct video URL")

    transfer_id = uuid.uuid4().hex
    started_at = _now_iso()
    assets = dict(card.get("assets") or {})
    assets["video_source_url"] = drive_url
    # Clear the previous playable cut so Copy link / public page follow this paste.
    assets["video_url"] = drive_url
    assets["video_transfer_status"] = "transferring"
    assets["video_transfer_percent"] = 1
    assets["video_transfer_error"] = ""
    assets["video_transfer_ms"] = 0
    assets["video_transfer_method"] = ""
    assets["video_transfer_id"] = transfer_id
    assets["video_transfer_started_at"] = started_at
    assets["video_transfer_updated_at"] = started_at
    card["assets"] = assets
    link = ensure_share_link(
        project_id=project_id,
        year=body.year,
        month=body.month,
        week=body.week,
        card_id=str(card.get("id")),
        title=str(card.get("title") or ""),
        video_url="",
        created_by=actor,
        reset=True,
    )
    mark_card_public_share(card, link)
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = actor
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)

    doc_id = str(doc.get("id") or "")
    card_id = str(card.get("id") or "")
    year, month, week = body.year, body.month, body.week
    last_pct = {"value": -1}
    last_hb_at = {"t": 0.0}
    import time as _time

    def _still_current(fresh_assets: dict) -> bool:
        return (
            str(fresh_assets.get("video_transfer_id") or "") == transfer_id
            and str(fresh_assets.get("video_transfer_status") or "") == "transferring"
        )

    def on_progress(percent: int) -> None:
        # Hold UI at 99 until the worker marks ready after GCS compose.
        # Always refresh updated_at at least every 2s so stale cleanup doesn't
        # kill a live parallel transfer that is still downloading the first chunks.
        pct = max(1, min(99, int(percent)))
        now = _time.monotonic()
        if pct == last_pct["value"] and (now - last_hb_at["t"]) < 2.0:
            return
        last_pct["value"] = pct
        last_hb_at["t"] = now
        fresh = weekly_trackers_col().find_one({"id": doc_id}, {"cards.id": 1, "cards.assets": 1})
        if not fresh:
            return
        target = next(
            (row for row in (fresh.get("cards") or []) if isinstance(row, dict) and str(row.get("id")) == card_id),
            None,
        )
        if not target or not _still_current(dict(target.get("assets") or {})):
            return
        _patch_card_assets(
            doc_id=doc_id,
            card_id=card_id,
            asset_updates={
                "video_transfer_percent": pct,
                "video_transfer_status": "transferring",
                "video_transfer_updated_at": _now_iso(),
            },
        )

    def worker() -> None:
        stage_token = _bind_project_stages(project_id)
        try:
            # Heartbeat immediately so long metadata lookups don't look frozen at 0%.
            on_progress(1)
            result = transfer_drive_url_to_gcs(drive_url, on_progress=on_progress)
            public_url = str(result.get("url") or "")
            if not playable_video_url(public_url):
                raise RuntimeError("Transfer finished without a playable video URL")

            fresh = weekly_trackers_col().find_one({"id": doc_id})
            if not fresh:
                return
            cards_fresh = list(fresh.get("cards") or [])
            target = next(
                (row for row in cards_fresh if isinstance(row, dict) and str(row.get("id")) == card_id),
                None,
            )
            if not target:
                return
            assets_ready = dict(target.get("assets") or {})
            if not _still_current(assets_ready):
                print(f"[tracker] drive ingest ignored stale worker card={card_id}", flush=True)
                return
            prev = dict(target)
            assets_ready["video_url"] = public_url
            assets_ready["video_source_url"] = (
                drive_url if is_drive_url(drive_url) else str(assets_ready.get("video_source_url") or "")
            )
            assets_ready["video_transfer_status"] = "ready"
            assets_ready["video_transfer_percent"] = 100
            assets_ready["video_transfer_error"] = ""
            assets_ready["video_transfer_ms"] = int(result.get("elapsed_ms") or 0)
            assets_ready["video_transfer_method"] = str(result.get("method") or "")
            assets_ready["video_transfer_updated_at"] = _now_iso()
            target["assets"] = assets_ready
            ready_link = ensure_share_link(
                project_id=project_id,
                year=year,
                month=month,
                week=week,
                card_id=card_id,
                title=str(target.get("title") or ""),
                video_url=public_url,
                created_by=actor,
            )
            mark_card_public_share(target, ready_link)
            _advance_tracker_stage(target)
            apply_card_history(prev, target, by=actor)
            target["history"] = merge_history(
                target.get("history"),
                [
                    history_event(
                        "asset",
                        "Copied Drive video into Plug storage",
                        detail=f"{result.get('bytes') or 0} bytes in {result.get('elapsed_ms') or 0}ms",
                    )
                ],
                by=actor,
            )
            for index, row in enumerate(cards_fresh):
                if isinstance(row, dict) and str(row.get("id")) == card_id:
                    cards_fresh[index] = target
                    break
            fresh["cards"] = cards_fresh
            fresh["updated_at"] = _now_iso()
            fresh["updated_by"] = actor
            weekly_trackers_col().replace_one({"id": doc_id}, fresh, upsert=True)
            print(
                f"[tracker] drive ingest ready card={card_id} elapsed_ms={result.get('elapsed_ms')}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            fresh = weekly_trackers_col().find_one({"id": doc_id}, {"cards.id": 1, "cards.assets": 1})
            target = next(
                (
                    row
                    for row in ((fresh or {}).get("cards") or [])
                    if isinstance(row, dict) and str(row.get("id")) == card_id
                ),
                None,
            )
            if target and _still_current(dict(target.get("assets") or {})):
                _patch_card_assets(
                    doc_id=doc_id,
                    card_id=card_id,
                    asset_updates={
                        "video_transfer_status": "failed",
                        "video_transfer_error": str(exc)[:500],
                        "video_transfer_updated_at": _now_iso(),
                        "video_url": drive_url,
                    },
                    actor=actor,
                )
            print(f"[tracker] drive ingest failed: {exc}", flush=True)
        finally:
            _reset_bound_stages(stage_token)

    threading.Thread(target=worker, daemon=True, name=f"drive-ingest-{card_id}").start()

    response = _weekly_response(
        _filter_week_for_domains(_filter_week_for_editor(doc, auth), auth, project_id),
        languages,
    )
    response["share_url"] = link.get("share_url")
    response["share_token"] = link.get("token")
    response["transfer"] = {
        "status": "transferring",
        "bytes": 0,
        "elapsed_ms": 0,
        "method": "background",
        "parts": 0,
        "video_url": "",
    }
    return response


@router.post("/weekly.tracker.video.transfer.cancel")
@_with_project_stages
def weekly_tracker_video_transfer_cancel(body: VideoShareBody, auth: dict = Depends(current_user)):
    """Unlock a stuck or in-progress Drive copy so staff can paste/upload again."""
    project_id = _pid(body)
    actor, languages, doc, cards, card = _tracker_video_card(
        auth, project_id, body.year, body.month, body.week, body.card_id
    )
    previous = dict(card)
    assets = dict(card.get("assets") or {})
    status = str(assets.get("video_transfer_status") or "").strip()
    if status not in {"transferring", "failed", "pending"}:
        raise HTTPException(400, "No Drive copy is in progress for this card")
    source = str(assets.get("video_source_url") or assets.get("video_url") or "").strip()
    assets = fail_stale_transfer(
        assets,
        error="Drive copy cancelled — paste the link again or upload the file",
    )
    assets["video_transfer_status"] = "cancelled"
    assets["video_transfer_id"] = ""
    if source:
        assets["video_url"] = source
    card["assets"] = assets
    apply_card_history(previous, card, by=actor)
    card["history"] = merge_history(
        card.get("history"),
        [history_event("asset", "Cancelled Drive copy")],
        by=actor,
    )
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = actor
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    return _weekly_response(
        _filter_week_for_domains(_filter_week_for_editor(doc, auth), auth, project_id),
        languages,
    )


@router.post("/weekly.tracker.video.share")
@_with_project_stages
def weekly_tracker_video_share(body: VideoShareBody, auth: dict = Depends(current_user)):
    project_id = _pid(body)
    actor, languages, doc, cards, card = _tracker_video_card(
        auth, project_id, body.year, body.month, body.week, body.card_id
    )
    if not _has_video_file(card):
        raise HTTPException(400, "Upload the video before sharing it")
    playable = playable_video_url((card.get("assets") or {}).get("video_url"))
    if not playable:
        raise HTTPException(
            400,
            "Wait for the Drive copy to finish (or upload the file) before sharing a public link",
        )
    if str(card.get("review_state") or "") == "approved":
        raise HTTPException(400, "This video is already approved")
    previous = dict(card)
    link = ensure_share_link(
        project_id=project_id,
        year=body.year,
        month=body.month,
        week=body.week,
        card_id=str(card.get("id")),
        title=str(card.get("title") or ""),
        video_url=playable,
        created_by=actor,
    )
    mark_card_public_share(card, link)
    card["review_state"] = "shared"
    card["stage"] = "shared_with_doctor"
    response = _save_review_card(
        doc, cards, card, previous, actor, languages, auth, project_id, "Shared the video for review"
    )
    response["share_url"] = link.get("share_url")
    response["share_token"] = link.get("token")
    return response


def _public_share_download_name(title: str, video_url: str) -> str:
    stem = "".join(ch if ch.isalnum() or ch in "._- " else "" for ch in str(title or "").strip())
    stem = "_".join(stem.split())[:80] or "video"
    suffix = Path(str(video_url or "").split("?", 1)[0]).suffix.lower()
    if suffix not in _VIDEO_SUFFIXES:
        suffix = ".mp4"
    return f"{stem}{suffix}"


def _resolve_public_share_video(token: str) -> tuple[dict, dict, str]:
    """Return (link, card, playable video_url) for a public share token."""
    link = get_share_by_token(token)
    if not link:
        raise HTTPException(404, "This share link is invalid or expired")
    doc, card = load_share_card(link)
    if not card:
        raise HTTPException(404, "This video is no longer available")
    if reconcile_card_transfer(card) and doc:
        cards = list(doc.get("cards") or [])
        for index, row in enumerate(cards):
            if isinstance(row, dict) and str(row.get("id")) == str(card.get("id")):
                cards[index] = card
                break
        doc["cards"] = cards
        doc["updated_at"] = _now_iso()
        weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    assets = card.get("assets") if isinstance(card.get("assets"), dict) else {}
    transfer_status = str(assets.get("video_transfer_status") or link.get("status") or "").strip()
    # While a new cut is copying, never fall back to a previous GCS URL on the share row.
    if transfer_status in {"transferring", "pending", "failed", "cancelled"}:
        video_url = ""
    else:
        video_url = playable_video_url(assets.get("video_url")) or playable_video_url(link.get("video_url"))
        if video_url and video_url != link.get("video_url"):
            link = sync_share_video_url(link, video_url)
    return link, card, video_url


def _stream_public_share_video(video_url: str, filename: str):
    """Proxy the video bytes with Content-Disposition so browsers download."""
    import urllib.request
    from urllib.parse import urlparse

    value = str(video_url or "").strip()
    local_name = Path(value.split("?", 1)[0]).name
    if "/social_assets/tracker_files/" in value or value.startswith("/social_assets/tracker_files/"):
        path = (_TRACKER_FILES_DIR / local_name).resolve()
        root = _TRACKER_FILES_DIR.resolve()
        if root not in path.parents or not path.is_file():
            raise HTTPException(404, "Video file is missing")
        return Response(
            content=path.read_bytes(),
            media_type="video/mp4",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "private, max-age=60",
            },
        )

    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(400, "This video cannot be downloaded")

    try:
        upstream = urllib.request.urlopen(value, timeout=120)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, "Could not download the video") from exc

    content_type = upstream.headers.get_content_type() or "video/mp4"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "private, max-age=60",
    }
    length = upstream.headers.get("Content-Length")
    if length and str(length).isdigit():
        headers["Content-Length"] = str(length)

    def _chunks():
        try:
            while True:
                chunk = upstream.read(1024 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            upstream.close()

    return StreamingResponse(_chunks(), media_type=content_type, headers=headers)


@router.get("/share/video/{token}")
def public_shared_video(token: str):
    link, card, video_url = _resolve_public_share_video(token)
    assets = card.get("assets") if isinstance(card.get("assets"), dict) else {}
    transfer_status = str(assets.get("video_transfer_status") or link.get("status") or "").strip()
    comments = [
        {
            "id": row.get("id"),
            "text": row.get("text"),
            "timestamp_seconds": row.get("timestamp_seconds") or 0,
            "created_at": row.get("created_at"),
            "created_by": row.get("created_by") or "",
            "author_name": row.get("author_name") or "",
        }
        for row in (card.get("review_comments") or [])
        if isinstance(row, dict)
    ]
    status = "ready" if video_url else (transfer_status or "pending")
    try:
        transfer_percent = max(0, min(100, int(assets.get("video_transfer_percent") or 0)))
    except (TypeError, ValueError):
        transfer_percent = 100 if video_url else 0
    if video_url:
        transfer_percent = 100
    share_token = str(link.get("token") or token)
    return {
        "token": share_token,
        "title": str(card.get("title") or link.get("title") or "Video review"),
        "video_url": video_url,
        "download_url": f"/share/video/{share_token}/download" if video_url else "",
        "status": status,
        "transfer_percent": transfer_percent,
        "review_state": str(card.get("review_state") or ""),
        "comments": comments,
        "share_url": public_share_url(share_token),
    }


@router.get("/share/video/{token}/download")
def public_shared_video_download(token: str):
    """Force a real file download. Raw GCS links ignore the HTML download attribute."""
    from backend.tg.services.gcs_storage import signed_attachment_url

    _link, card, video_url = _resolve_public_share_video(token)
    if not video_url:
        raise HTTPException(400, "The video is still copying — try again in a moment")
    title = str(card.get("title") or "Video review")
    filename = _public_share_download_name(title, video_url)
    signed = signed_attachment_url(video_url, filename=filename)
    if signed:
        return RedirectResponse(url=signed, status_code=302)
    return _stream_public_share_video(video_url, filename)


@router.post("/share/video/{token}/comment")
def public_shared_video_comment(token: str, body: PublicShareCommentBody):
    link = get_share_by_token(token)
    if not link:
        raise HTTPException(404, "This share link is invalid or expired")
    doc, card = load_share_card(link)
    if not doc or not card:
        raise HTTPException(404, "This video is no longer available")
    if not playable_video_url((card.get("assets") or {}).get("video_url")):
        raise HTTPException(400, "The video is still copying — try again in a moment")
    text = str(body.text or "").strip()
    if not text:
        raise HTTPException(400, "Write a comment")
    if len(text) > 2000:
        raise HTTPException(400, "Keep the comment under 2000 characters")
    try:
        seconds = max(0.0, float(body.timestamp_seconds or 0))
    except (TypeError, ValueError):
        seconds = 0.0
    author = str(body.author_name or "").strip()[:80] or "Guest"
    comments = list(card.get("review_comments") or [])
    comments.append(
        {
            "id": _new_id("review"),
            "text": text,
            "timestamp_seconds": round(seconds, 1),
            "created_by": "public_share",
            "author_name": author,
            "created_at": _now_iso(),
        }
    )
    card["review_comments"] = comments
    cards = list(doc.get("cards") or [])
    for index, row in enumerate(cards):
        if isinstance(row, dict) and str(row.get("id")) == str(card.get("id")):
            cards[index] = card
            break
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = "public_share"
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    return public_shared_video(token)


@router.post("/weekly.tracker.client.decision")
@_with_project_stages
def weekly_tracker_client_decision(body: ClientVideoDecisionBody, auth: dict = Depends(current_user)):
    project_id = _pid(body)
    actor, languages, doc, cards, card = _require_client_card(
        auth, project_id, body.year, body.month, body.week, body.card_id
    )
    if not _has_video_file(card):
        raise HTTPException(400, "There is no video to review")
    action = str(body.action or "").strip().lower()
    previous = dict(card)
    if action == "changes":
        if str(card.get("review_state") or "") != "shared":
            raise HTTPException(400, "The video is not waiting for review")
        card["review_state"] = "changes"
        card["stage"] = "video_edited"
        label = "Asked for changes"
    elif action == "approve":
        if str(card.get("review_state") or "") != "shared":
            raise HTTPException(400, "The video is not waiting for review")
        card["review_state"] = "approved"
        card["stage"] = "yt_metadata_generated"
        label = "Approved the video"
    elif action == "topic":
        if str(card.get("review_state") or "") != "approved":
            raise HTTPException(400, "Approve the video before adding metadata")
        topic_id = str(body.topic_id or "").strip()
        if not topic_id:
            raise HTTPException(400, "Missing metadata topic")
        card["topic_id"] = topic_id
        label = "Saved metadata"
    else:
        raise HTTPException(400, "Unknown review action")
    return _save_review_card(doc, cards, card, previous, actor, languages, auth, project_id, label)


@router.post("/weekly.tracker.client.review")
def weekly_tracker_client_review(body: ClientReviewBody, auth: dict = Depends(current_user)):
    project_id = _pid(body)
    actor, languages, doc, cards, card = _require_client_card(
        auth, project_id, body.year, body.month, body.week, body.card_id
    )
    if not client_can_review(card):
        raise HTTPException(400, "The video is not ready for review")
    text = str(body.text or "").strip()
    if not text:
        raise HTTPException(400, "Write a comment")
    try:
        seconds = max(0.0, float(body.timestamp_seconds or 0))
    except (TypeError, ValueError):
        seconds = 0.0
    comments = list(card.get("review_comments") or [])
    comments.append(
        {
            "id": _new_id("review"),
            "text": text,
            "timestamp_seconds": round(seconds, 1),
            "created_by": actor,
            "created_at": _now_iso(),
        }
    )
    card["review_comments"] = comments
    doc["cards"] = cards
    doc["updated_at"] = _now_iso()
    doc["updated_by"] = actor
    weekly_trackers_col().replace_one({"id": doc["id"]}, doc, upsert=True)
    return _weekly_response(
        _filter_week_for_domains(doc, auth, project_id),
        languages,
    )


# --- custom tracker ---


def _default_due_date() -> str:
    from datetime import date, timedelta
    return (date.today() + timedelta(days=2)).isoformat()


def _clean_task(row: dict) -> dict:
    raw = str(row.get("due_date") or "").strip()
    due = raw[:10] if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-" else ""
    if not due and not bool(row.get("done")):
        due = _default_due_date()
    return {
        "id": row.get("id") or _new_id("tsk"),
        "title": str(row.get("title") or "").strip(),
        "done": bool(row.get("done")),
        "due_date": due,
        "comment": str(row.get("comment") or "").strip(),
    }


def _ensure_custom(project_id: str, actor: str) -> dict:
    doc_id = custom_doc_id(project_id)
    existing = custom_trackers_col().find_one({"id": doc_id}, {"_id": 0})
    if existing:
        tasks = [_clean_task(t) for t in (existing.get("tasks") or []) if isinstance(t, dict)]
        existing["tasks"] = tasks
        return existing
    doc = {
        "id": doc_id,
        "project_id": project_id,
        "client_id": project_id,
        "tasks": [],
        "updated_at": _now_iso(),
        "updated_by": actor,
    }
    try:
        custom_trackers_col().insert_one(doc)
    except DuplicateKeyError:
        existing = custom_trackers_col().find_one({"id": doc_id}, {"_id": 0})
        if not existing:
            raise
        existing["tasks"] = [
            _clean_task(t) for t in (existing.get("tasks") or []) if isinstance(t, dict)
        ]
        return existing
    doc.pop("_id", None)
    return doc


def _custom_response(doc: dict) -> dict:
    return {
        "tracker": {
            "id": doc.get("id"),
            "client_id": doc.get("project_id") or doc.get("client_id"),
            "tasks": doc.get("tasks") or [],
            "updated_at": doc.get("updated_at"),
            "updated_by": doc.get("updated_by"),
        }
    }


@router.post("/custom.tracker.get")
def custom_tracker_get(body: CustomGetBody, auth: dict = Depends(current_user)):
    project_id = _pid(body)
    _require_project(auth, project_id)
    doc = _ensure_custom(project_id, auth.get("email") or auth["user_id"])
    return _custom_response(doc)


@router.post("/custom.tracker.save")
def custom_tracker_save(body: CustomSaveBody, auth: dict = Depends(current_user)):
    require_internal(auth)
    project_id = _pid(body)
    _require_project(auth, project_id)
    existing = _ensure_custom(project_id, auth.get("email") or auth["user_id"])
    tasks = [_clean_task(t) for t in (body.tasks or []) if isinstance(t, dict)]
    # unique ids
    seen = set()
    unique = []
    for t in tasks:
        if t["id"] in seen:
            t = {**t, "id": _new_id("tsk")}
        seen.add(t["id"])
        unique.append(t)
    doc = {
        **existing,
        "tasks": unique,
        "updated_at": _now_iso(),
        "updated_by": auth.get("email") or auth["user_id"],
    }
    custom_trackers_col().replace_one({"id": existing["id"]}, doc, upsert=True)
    return _custom_response(doc)
