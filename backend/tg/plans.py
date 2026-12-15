"""Client plans. Profession stays the content pipeline (doctor vs creator).

A plan chooses the cadence and the tracker shape. Doctor organic and creator
weekly keep today's week boards. Creator monthly is one month board, filled
by hand.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

MONTH_BOARD_WEEK = 0
IDEAL_WINDOW_DAYS = 30

_ALIASES = {
    "": "doctor_organic",
    "doctor": "doctor_organic",
    "doctor_organic": "doctor_organic",
    "organic_plan": "doctor_organic",
    "doctor_organic_plan": "doctor_organic",
    "creator": "creator_weekly",
    "creator_weekly": "creator_weekly",
    "creator_weekly_plan": "creator_weekly",
    "creator_monthly": "creator_monthly",
    "creator_monthly_plan": "creator_monthly",
}


class ClientPlan:
    key = ""
    label = ""
    cadence = "weekly"
    profession_key = "doctor"
    seeds_weekly_cards = True
    manual_cards_only = False
    addable_card_types: tuple[str, ...] | None = None
    deliverable_counts: tuple[str, ...] = (
        "long_video",
        "short_video",
        "static_post",
        "blog",
        "paid_ads",
    )
    short_stops_at: str | None = None
    numbered_short_titles = False
    default_due_days: int | None = None
    shows_metrics = False
    home_section = "weekly"

    def profile(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "cadence": self.cadence,
            "content_profession": self.profession_key,
            "seeds_weekly_cards": self.seeds_weekly_cards,
            "manual_cards_only": self.manual_cards_only,
            "addable_card_types": list(self.addable_card_types) if self.addable_card_types else None,
            "deliverable_counts": list(self.deliverable_counts),
            "short_stops_at": self.short_stops_at,
            "numbered_short_titles": self.numbered_short_titles,
            "default_due_days": self.default_due_days,
            "shows_metrics": self.shows_metrics,
            "home_section": self.home_section,
        }

    def clip_stage_rows(self, card_type: str, rows: list[dict]) -> list[dict]:
        if card_type != "short" or not self.short_stops_at:
            return [dict(row) for row in rows]
        clipped: list[dict] = []
        for row in rows:
            clipped.append(dict(row))
            if row.get("id") == self.short_stops_at:
                break
        return clipped or [dict(row) for row in rows]


class DoctorOrganicPlan(ClientPlan):
    key = "doctor_organic"
    label = "Doctor Organic Plan"
    cadence = "weekly"
    profession_key = "doctor"


class CreatorWeeklyPlan(ClientPlan):
    key = "creator_weekly"
    label = "Creator Weekly Plan"
    cadence = "weekly"
    profession_key = "creator"
    addable_card_types = ("long_video", "short")
    deliverable_counts = ("long_video", "short_video")


class CreatorMonthlyPlan(ClientPlan):
    key = "creator_monthly"
    label = "Creator Monthly Plan"
    cadence = "monthly"
    profession_key = "creator"
    seeds_weekly_cards = False
    manual_cards_only = True
    addable_card_types = ("short",)
    deliverable_counts = ("short_video",)
    short_stops_at = "video_edited"
    numbered_short_titles = True
    default_due_days = 2
    shows_metrics = True
    home_section = "monthly"


PLANS = {
    "doctor_organic": DoctorOrganicPlan(),
    "creator_weekly": CreatorWeeklyPlan(),
    "creator_monthly": CreatorMonthlyPlan(),
}

SELECTABLE_PLANS = ("doctor_organic", "creator_weekly", "creator_monthly")


def normalize_plan_key(value: str | None, *, strict: bool = False) -> str:
    key = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key in _ALIASES:
        return _ALIASES[key]
    if strict:
        raise ValueError(key or "blank")
    return "doctor_organic"


def resolve_plan(client: dict | None) -> ClientPlan:
    raw = ""
    if isinstance(client, dict):
        raw = client.get("plan") or client.get("profession") or ""
    return PLANS[normalize_plan_key(raw)]


def content_profession_key(client: dict | None) -> str:
    return resolve_plan(client).profession_key


def stage_rows_for(client: dict | None) -> dict[str, list[dict]]:
    from backend.tg.professions import get_profession

    plan = resolve_plan(client)
    profession = get_profession(client)
    return {
        card_type: plan.clip_stage_rows(card_type, profession.stages(card_type))
        for card_type in ("long_video", "short", "static_post", "blog", "paid_ads")
    }


def stage_id_orders(client: dict | None) -> dict[str, list[str]] | None:
    """None keeps the doctor stage ids already stored on weekly cards."""
    plan = resolve_plan(client)
    if plan.profession_key == "doctor" and not plan.short_stops_at:
        return None
    return {
        card_type: [row["id"] for row in rows]
        for card_type, rows in stage_rows_for(client).items()
    }


def _parse_day(value: str | None) -> date | None:
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def cycle_anchor(client: dict | None) -> date | None:
    """30-day months start on verification. Onboarding is only a stand-in until that day exists."""
    client = client or {}
    return _parse_day(client.get("verification_date")) or _parse_day(client.get("onboarding_date"))


def cycle_index(anchor: date, today: date | None = None) -> int:
    today = today or date.today()
    if today < anchor:
        return 1
    return ((today - anchor).days // IDEAL_WINDOW_DAYS) + 1


def cycle_bounds(anchor: date, index: int) -> tuple[date, date]:
    index = max(1, int(index or 1))
    start = anchor + timedelta(days=(index - 1) * IDEAL_WINDOW_DAYS)
    return start, start + timedelta(days=IDEAL_WINDOW_DAYS - 1)


def cycle_board_key(anchor: date, index: int) -> tuple[int, int]:
    """Tracker year/month for a monthly client is the cycle number, not the calendar month."""
    offset = max(1, int(index or 1)) - 1
    return anchor.year + offset // 12, offset % 12 + 1


def cycle_index_from_board(anchor: date, year: int, month: int) -> int:
    return (int(year) - anchor.year) * 12 + int(month)


def current_cycle_board(client: dict | None, today: date | None = None) -> tuple[int, int]:
    today = today or date.today()
    anchor = cycle_anchor(client)
    if anchor is None:
        return today.year, 1
    return cycle_board_key(anchor, cycle_index(anchor, today))


def cycle_href(client_id: str, index: int, card_id: str = "") -> str:
    href = f"/clients/{client_id}/tracker?cycle={max(1, int(index or 1))}"
    if card_id:
        href += f"&card={card_id}"
    return href


def ideal_done(total: int, verification_date: str | None, today: date | None = None) -> int:
    """Videos that should be edited by today, inside the current 30-day cycle."""
    quota = max(0, int(total or 0))
    start = _parse_day(verification_date)
    if quota <= 0 or start is None:
        return 0
    elapsed = ((today or date.today()) - start).days
    if elapsed <= 0:
        return 0
    into = elapsed % IDEAL_WINDOW_DAYS
    if into == 0:
        return 0
    return min(quota, (into * quota) // IDEAL_WINDOW_DAYS)


def short_video_quota(slots) -> int:
    from backend.trackers.tracker_settings import normalize_slot, slot_to_card_type

    if not slots:
        return 0
    count = 0
    for item in slots:
        slot = normalize_slot(item)
        if slot and slot_to_card_type(slot) == "short":
            count += 1
    return count


def _stage_reached(stage: str, order: list[str], target: str) -> bool:
    stage = stage or "planned"
    try:
        return order.index(stage) >= order.index(target)
    except ValueError:
        # Stage sits past a clipped list (posted, link-shared). Count it as done.
        return bool(target) and target in order and stage not in {"", "planned"}


def _has_video_file(card: dict | None) -> bool:
    assets = card.get("assets") if isinstance(card, dict) else None
    if not isinstance(assets, dict):
        return False
    return bool(str(assets.get("video_url") or "").strip())


def card_is_complete(client: dict | None, card: dict | None) -> bool:
    if not isinstance(card, dict):
        return False
    stage = str(card.get("stage") or "planned")
    if stage in {"link_shared_with_doctor", "link_shared_with_client"}:
        return True
    catalog = stage_rows_for(client)
    card_type = str(card.get("type") or "")
    rows = catalog.get(card_type) or []
    if not rows:
        return False
    order = [row["id"] for row in rows]
    last = order[-1]
    if _stage_reached(stage, order, last):
        return True
    plan = resolve_plan(client)
    if card_type == "short" and plan.short_stops_at and _has_video_file(card):
        return True
    return False


def apply_monthly_card_rules(
    cards: list[dict],
    plan: ClientPlan,
    *,
    short_stage_ids: list[str] | None = None,
    today: date | None = None,
    now: datetime | None = None,
) -> bool:
    """Number short cards by creation time and stamp a due date on new ones.

    Returns True when a card field changed.
    """
    if not plan.numbered_short_titles and not plan.default_due_days and not plan.short_stops_at:
        return False
    changed = False
    today = today or date.today()
    now = now or datetime.now(timezone.utc)
    due_days = int(plan.default_due_days or 0)
    due_on = (today + timedelta(days=due_days)).isoformat() if due_days else ""
    shorts = [card for card in cards if isinstance(card, dict) and card.get("type") == "short"]
    missing = [card for card in shorts if not str(card.get("created_at") or "").strip()]
    missing.sort(key=lambda card: (int(card.get("sort_order") or 0), str(card.get("id") or "")))
    base = datetime(2000, 1, 1, tzinfo=timezone.utc)
    for index, card in enumerate(missing):
        card["created_at"] = (base + timedelta(seconds=index)).isoformat()
        changed = True
    shorts.sort(key=lambda card: (str(card.get("created_at") or ""), str(card.get("id") or "")))
    order = list(short_stage_ids or [])
    stop = plan.short_stops_at or ""
    for index, card in enumerate(shorts, start=1):
        title = str(index)
        current = str(card.get("title") or "").strip()
        # Keep a real video title. Blank cards and existing numbers still renumber.
        if (not current or current.isdigit()) and current != title:
            card["title"] = title
            changed = True
        reached = bool(stop) and _stage_reached(str(card.get("stage") or ""), order, stop)
        if stop and not reached and _has_video_file(card):
            card["stage"] = stop
            reached = True
            changed = True
        if reached:
            if not str(card.get("completed_at") or "").strip():
                card["completed_at"] = now.isoformat()
                changed = True
        elif card.get("completed_at"):
            card["completed_at"] = ""
            changed = True
    if due_on:
        for card in cards:
            if not isinstance(card, dict):
                continue
            if not str(card.get("planned_edit_date") or "").strip():
                card["planned_edit_date"] = due_on
                changed = True
    return changed


def board_metrics(client: dict | None, cards: list[dict] | None, today: date | None = None) -> dict | None:
    plan = resolve_plan(client)
    if not plan.shows_metrics:
        return None
    client = client or {}
    today = today or date.today()
    total = short_video_quota(client.get("tracker_deliverables"))
    completed = 0
    count = 0
    for card in cards or []:
        if not isinstance(card, dict):
            continue
        count += 1
        if card_is_complete(client, card):
            completed += 1
    return {
        "total": total,
        "ideal": ideal_done(total, client.get("verification_date"), today),
        "completed": completed,
        "process": count - completed,
    }


def deadline_tone(due_date: str | None, today: date | None = None, *, done: bool = False) -> str:
    if done:
        return "completed"
    day = _parse_day(due_date)
    if day is not None and day < (today or date.today()):
        return "urgent"
    return "pending"
