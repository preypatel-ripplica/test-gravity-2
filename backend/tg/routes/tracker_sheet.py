"""All-trackers sheet APIs (TG parity)."""

from __future__ import annotations

from calendar import monthrange
from datetime import date

from fastapi import APIRouter, Depends, HTTPException

from backend.main.access_guards import user_domains_on_project
from backend.main.models import Domain
from backend.tg import schemas
from backend.tg.auth import get_current_user
from backend.tg.database import (
    fetch_custom_trackers_by_client_ids,
    fetch_weekly_trackers_by_ids,
    is_plug_migrated,
    list_clients_for_user,
    list_sheet_comments_for_month,
    require_domain_for_user,
    save_sheet_comment,
    weekly_tracker_doc_id,
)
from backend.trackers.crudl import CARD_TYPE_DOMAIN
from backend.tg.professions import get_profession
from backend.tg.services.tracker_sheet import (
    comments_map,
    flatten_weekly_rows,
    stage_label,
    week_end_date,
    weeks_in_month,
)
from backend.trackers.crudl import _card_is_complete, _ensure_week, _now_iso, seed_default_cards
from backend.trackers.tracker_settings import (
    LEGACY_TRACKER_START,
    current_week_tuple,
    iter_weeks_inclusive,
    last_ended_week,
    slots_for_week,
    tracker_start_tuple,
    week_is_before_current,
    week_is_before_start,
)

router = APIRouter(tags=["tracker-sheet"])

NEXT_WEEK_GREEN_STAGES = {
    "audio_generated",
    "video_edited",
    "shared_with_doctor",
    "posted",
    "link_shared_with_doctor",
    "link_shared_with_client",
}
# Past these, the week's work is already with the doctor or live.
# An editor day is not the due date, and these stages are not Late.
HANDOFF_STAGES = {
    "shared_with_doctor",
    "yt_metadata_generated",
    "posted",
    "published",
}
CUSTOM_STATUS_LABELS = {
    "todo": "To do",
    "in_progress": "In progress",
    "done": "Done",
}


def _validate_month(year: int, month: int) -> None:
    if month < 1 or month > 12:
        raise HTTPException(status_code=400, detail="Month must be 1-12")
    if year < 2000 or year > 2100:
        raise HTTPException(status_code=400, detail="Invalid year")


def _require_videos_client(username: str, client_id: str) -> dict:
    require_domain_for_user(username, client_id, Domain.VIDEOS)
    clients = {
        c["id"]: c for c in list_clients_for_user(username, with_topics=False)
    }
    client = clients.get(client_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


def _allowed_card_types_for_user(user_id: str, project_id: str) -> set[str] | None:
    """Card types this user may see on the sheet. None = no filter (full access)."""
    domains = user_domains_on_project(user_id, project_id)
    if domains >= {domain.value for domain in Domain}:
        return None
    return {
        card_type
        for card_type, domain in CARD_TYPE_DOMAIN.items()
        if domain in domains
    }


def _tasks_from_doc(doc: dict | None) -> list[dict]:
    if not isinstance(doc, dict):
        return []
    return [t for t in (doc.get("tasks") or []) if isinstance(t, dict)]


@router.post("/tracker.sheet.clients")
def tracker_sheet_clients(current_user: dict = Depends(get_current_user)):
    clients = [
        client
        for client in list_clients_for_user(current_user["username"], with_topics=False)
        if not is_plug_migrated(client)
    ]
    rows = sorted(
        [
            {
                "client_id": client["id"],
                "name": client.get("name") or "Untitled client",
            }
            for client in clients
        ],
        key=lambda row: (row["name"] or "").lower(),
    )
    return {"clients": rows}


def _week_start_date(year: int, month: int, week: int) -> str:
    starts = (1, 8, 15, 22)
    if week < 1 or week > 4:
        return ""
    start = starts[week - 1]
    last = monthrange(year, month)[1]
    if start > last:
        return ""
    return f"{int(year):04d}-{int(month):02d}-{int(start):02d}"


def _week_range(year: int, month: int, week: int) -> tuple[str, str]:
    return _week_start_date(year, month, week), week_end_date(year, month, week)


def _past_week_keys(
    current: tuple[int, int, int],
    last: tuple[int, int, int] | None,
    clients: list[dict],
) -> list[tuple[int, int, int]]:
    """All ended weeks from the earliest client start through last week."""
    end = last
    if not end:
        year, month, week = current
        if week <= 1:
            return []
        end = (year, month, week - 1)
    if end >= current:
        return []
    starts = [tracker_start_tuple(client) or LEGACY_TRACKER_START for client in clients]
    earliest = min(starts) if starts else end
    if earliest > end:
        return []
    return list(iter_weeks_inclusive(earliest, end))


def _custom_tone(due_date: str, done: bool, today: date | None = None) -> str:
    from backend.tg.plans import deadline_tone

    return deadline_tone(due_date, today, done=done)


def _pending_custom_rows(
    client_id: str,
    client_name: str,
    doc: dict | None,
    current: tuple[int, int, int],
    today: date | None = None,
) -> list[dict]:
    tasks = _tasks_from_doc(doc)
    href = f"/clients/{client_id}/tracker/custom"
    today = today or date.today()
    year, month, week = current
    rows = []
    for task in tasks:
        title = str(task.get("title") or "").strip()
        due_date = str(task.get("due_date") or "").strip()[:10]
        done = bool(task.get("done"))
        if done:
            continue
        tone = _custom_tone(due_date, done, today)
        rows.append(
            {
                "source": "custom",
                "client_id": client_id,
                "client_name": client_name,
                "task": title,
                "status": CUSTOM_STATUS_LABELS["done"]
                if done
                else CUSTOM_STATUS_LABELS["in_progress"],
                "status_id": "done" if done else "in_progress",
                "due_date": due_date,
                "comment": str(task.get("comment") or "").strip(),
                "href": href,
                "week": week,
                "year": year,
                "month": month,
                "completed": done,
                "tone": tone,
                "content_type": "custom",
                "task_id": str(task.get("id") or ""),
            }
        )
    return rows


def _stage_label(stage: str, noun: str | None = None) -> str:
    return stage_label(stage, noun)


def _in_memory_week_doc(client: dict, year: int, month: int, week: int) -> dict:
    slots = slots_for_week(client, year, month, week)
    return {
        "client_id": client["id"],
        "year": year,
        "month": month,
        "week": week,
        "cards": seed_default_cards(slots),
    }


def _weekly_rows_from_doc(
    client: dict,
    doc: dict | None,
    year: int,
    month: int,
    week: int,
    *,
    include_completed: bool,
    open_tone: str,
    types: set[str] | None = None,
    today: date | None = None,
) -> list[dict]:
    if week_is_before_start(client, year, month, week):
        return []
    if not doc:
        if week_is_before_current(year, month, week):
            return []
        doc = _in_memory_week_doc(client, year, month, week)
    client_id = client["id"]
    client_name = client.get("name") or "Untitled client"
    skip_weeks = {w for w in weeks_in_month(year, month) if w != week}
    noun = getattr(get_profession(client), "audience_noun", "") or ""
    rows = []
    for row in flatten_weekly_rows(
        {week: doc}, year, month, skip_weeks=skip_weeks, audience_noun=noun
    ):
        if types is not None and row.get("content_type") not in types:
            continue
        if row.get("marking") == "did_not_track":
            continue
        done = _card_is_complete({
            "type": row.get("content_type"),
            "stage": row.get("stage"),
        })
        if done and not include_completed:
            continue
        label = row.get("content_type_label") or row.get("content_type") or "Task"
        title = str(row.get("title") or "").strip()
        task = f"{title} · week {week}" if title else f"{label}-week {week}"
        stage = str(row.get("stage") or "")
        due = week_end_date(year, month, week)
        if open_tone == "upcoming":
            tone = (
                "completed"
                if done or stage in NEXT_WEEK_GREEN_STAGES
                else "upcoming"
            )
        elif done:
            tone = "completed"
        elif stage in HANDOFF_STAGES:
            tone = "pending"
        else:
            from backend.tg.plans import deadline_tone

            tone = deadline_tone(due, today)
        status = row.get("stage_label") or _stage_label(stage, noun) or stage
        card_id = str(row.get("card_id") or "").strip()
        href = f"/clients/{client_id}/tracker?year={year}&month={month}&week={week}"
        if card_id:
            href += f"&card={card_id}"
        rows.append(
            {
                "source": "default",
                "client_id": client_id,
                "client_name": client_name,
                "task": task,
                "status": status,
                "status_id": row.get("stage") or "",
                "due_date": due,
                "comment": "",
                "href": href,
                "week": week,
                "year": year,
                "month": month,
                "completed": done,
                "tone": tone,
                "content_type": str(row.get("content_type") or ""),
            }
        )
    return rows


def _monthly_card_row(client: dict, card: dict, year: int, month: int, today: date, *, done: bool, cycle_index: int = 1) -> dict:
    from backend.tg.plans import cycle_href, deadline_tone

    client_id = client["id"]
    name = client.get("name") or "Untitled client"
    title = str(card.get("title") or "").strip() or "Video"
    label = title if title.lower().startswith("video") else f"Video {title}"
    due = str(card.get("planned_edit_date") or "").strip()[:10]
    card_id = str(card.get("id") or "").strip()
    href = cycle_href(client_id, cycle_index, card_id)
    stage = str(card.get("stage") or "")
    return {
        "source": "default",
        "client_id": client_id,
        "client_name": name,
        "task": label,
        "status": "Video edited" if done else (stage_label(stage, "creator") or "In edit"),
        "status_id": stage,
        "due_date": due,
        "comment": "",
        "href": href,
        "week": 0,
        "year": year,
        "month": month,
        "completed": done,
        "tone": "completed" if done else deadline_tone(due, today),
        "content_type": "short",
        "task_id": "",
        "home_section": "monthly",
    }


def _short_stage_reached(client: dict, card: dict) -> bool:
    from backend.tg.plans import card_is_complete

    return card.get("type") == "short" and card_is_complete(client, card)


def _monthly_home_section(clients: list[dict], today: date) -> tuple[list[dict], list[dict]]:
    from backend.tg.plans import (
        MONTH_BOARD_WEEK,
        board_metrics,
        cycle_anchor,
        cycle_bounds,
        cycle_index,
        current_cycle_board,
    )
    from backend.trackers.tracker_settings import is_did_not_track

    if not clients:
        return [], []
    ids = []
    boards = {}
    for client in clients:
        year, month = current_cycle_board(client, today)
        boards[client["id"]] = (year, month)
        ids.append(weekly_tracker_doc_id(client["id"], year, month, MONTH_BOARD_WEEK))
    docs = fetch_weekly_trackers_by_ids(ids)
    custom_docs = fetch_custom_trackers_by_client_ids([client["id"] for client in clients])
    current = current_week_tuple(today)
    rows: list[dict] = []
    summaries: list[dict] = []
    for client in clients:
        client_id = client["id"]
        name = client.get("name") or "Untitled client"
        year, month = boards[client_id]
        doc = docs.get(weekly_tracker_doc_id(client_id, year, month, MONTH_BOARD_WEEK)) or {}
        cards = [card for card in (doc.get("cards") or []) if isinstance(card, dict)]
        metrics = board_metrics(client, cards, today) or {
            "total": 0,
            "ideal": 0,
            "completed": 0,
            "process": 0,
        }
        anchor = cycle_anchor(client)
        index = cycle_index(anchor, today) if anchor else 1
        start, end = cycle_bounds(anchor, index) if anchor else (None, None)
        summaries.append(
            {
                "client_id": client_id,
                "name": name,
                "onboarding_date": str(client.get("onboarding_date") or ""),
                "verification_date": str(client.get("verification_date") or ""),
                "cycle_index": index,
                "cycle_start": start.isoformat() if start else "",
                "cycle_end": end.isoformat() if end else "",
                **metrics,
            }
        )
        shorts = [
            card
            for card in cards
            if card.get("type") == "short" and not is_did_not_track(card.get("marking"))
        ]
        done = [card for card in shorts if _short_stage_reached(client, card)]
        if done:
            last_card = max(
                done,
                key=lambda card: str(card.get("completed_at") or card.get("created_at") or ""),
            )
            rows.append(_monthly_card_row(client, last_card, year, month, today, done=True, cycle_index=index))
        for card in shorts:
            if _short_stage_reached(client, card):
                continue
            rows.append(_monthly_card_row(client, card, year, month, today, done=False, cycle_index=index))
        for custom in _pending_custom_rows(
            client_id, name, custom_docs.get(client_id), current, today
        ):
            custom["home_section"] = "monthly"
            rows.append(custom)
    return rows, summaries


@router.post("/tracker.sheet.all", response_model=schemas.TrackerSheetAllResponse)
def tracker_sheet_all(
    body: schemas.TrackerSheetAllRequest,
    current_user: dict = Depends(get_current_user),
):
    _validate_month(body.year, body.month)
    username = current_user["username"]
    today = date.today()
    current = current_week_tuple(today)
    last = last_ended_week(today)
    if last == current:
        last = None
    from backend.tg.plans import resolve_plan

    listed = [
        client
        for client in list_clients_for_user(username, with_topics=False)
        if client.get("is_active") is not False and not is_plug_migrated(client)
    ]
    clients = [client for client in listed if resolve_plan(client).home_section != "monthly"]
    monthly_listed = [client for client in listed if resolve_plan(client).home_section == "monthly"]
    past_weeks = _past_week_keys(current, last, clients)
    week_keys = list(dict.fromkeys([current, *past_weeks]))
    client_ids = [client["id"] for client in clients]
    weekly_docs = fetch_weekly_trackers_by_ids(
        [
            weekly_tracker_doc_id(client_id, year, month, week)
            for client_id in client_ids
            for year, month, week in week_keys
        ]
    )
    custom_docs = fetch_custom_trackers_by_client_ids(client_ids)
    user_id = str(current_user.get("user_id") or current_user.get("id") or "")
    rows = []
    for client in clients:
        client_id = client["id"]
        client_name = client.get("name") or "Untitled client"
        allowed_types = _allowed_card_types_for_user(user_id, client_id)
        current_doc = weekly_docs.get(weekly_tracker_doc_id(client_id, *current))
        rows.extend(
            _weekly_rows_from_doc(
                client,
                current_doc,
                *current,
                include_completed=True,
                open_tone="pending",
                types=allowed_types,
                today=today,
            )
        )
        for past in past_weeks:
            past_doc = weekly_docs.get(weekly_tracker_doc_id(client_id, *past))
            rows.extend(
                    _weekly_rows_from_doc(
                        client,
                        past_doc,
                        *past,
                        include_completed=False,
                        open_tone="pending",
                        types=allowed_types,
                        today=today,
                    )
            )
        rows.extend(
            _pending_custom_rows(
                client_id, client_name, custom_docs.get(client_id), current, today
            )
        )
    monthly_rows, monthly_clients = _monthly_home_section(monthly_listed, today)
    rows.extend(monthly_rows)
    tone_rank = {"urgent": 0, "pending": 1, "completed": 2}
    rows.sort(
        key=lambda row: (
            tone_rank.get(row.get("tone") or "pending", 9),
            (row.get("due_date") or "9999-99-99"),
            (row.get("client_name") or "").lower(),
        )
    )
    return {
        "year": current[0],
        "month": current[1],
        "rows": rows,
        "monthly_clients": monthly_clients,
    }


@router.post("/tracker.sheet.weekly")
def tracker_sheet_weekly(
    body: schemas.TrackerSheetWeeklyRequest,
    current_user: dict = Depends(get_current_user),
):
    _validate_month(body.year, body.month)
    client = _require_videos_client(current_user["username"], body.client_id)
    skip_weeks = {
        week
        for week in weeks_in_month(body.year, body.month)
        if week_is_before_start(client, body.year, body.month, week)
    }
    docs = {}
    for week in weeks_in_month(body.year, body.month):
        if week in skip_weeks:
            continue
        docs[week] = _ensure_week(
            body.client_id,
            body.year,
            body.month,
            week,
            current_user["username"],
        )
    rows = flatten_weekly_rows(
        docs,
        body.year,
        body.month,
        skip_weeks=skip_weeks,
        audience_noun=getattr(get_profession(client), "audience_noun", "") or "",
    )
    comments = list_sheet_comments_for_month(
        body.client_id, body.year, body.month, tracker="weekly"
    )
    return {
        "year": body.year,
        "month": body.month,
        "rows": rows,
        "comments": comments_map(comments),
    }


@router.post("/tracker.sheet.comment.save")
def tracker_sheet_comment_save(
    body: schemas.TrackerSheetCommentSaveRequest,
    current_user: dict = Depends(get_current_user),
):
    _validate_month(body.year, body.month)
    if body.week < 1 or body.week > 4:
        raise HTTPException(status_code=400, detail="Week must be 1-4")
    _require_videos_client(current_user["username"], body.client_id)
    row_key = str(body.row_key or "").strip()
    if not row_key:
        raise HTTPException(status_code=400, detail="row_key is required")
    saved = save_sheet_comment(
        {
            "client_id": body.client_id,
            "year": body.year,
            "month": body.month,
            "week": body.week,
            "tracker": "weekly",
            "row_key": row_key,
            "comment": str(body.comment or ""),
            "updated_at": _now_iso(),
            "updated_by": current_user["username"],
        }
    )
    return {"comment": saved}
