"""Plan types: weekly doctor/creator stay weekly. Creator monthly is a month board."""

from datetime import date

from backend.tg.plans import (
    MONTH_BOARD_WEEK,
    apply_monthly_card_rules,
    board_metrics,
    ideal_done,
    resolve_plan,
    stage_id_orders,
    stage_rows_for,
)
from backend.tg.professions import get_profession
from backend.tg.professions.creator import CreatorProfession
from backend.tg.professions.doctor import DoctorProfession


def test_creator_week_slots_drop_static_and_blog():
    from backend.trackers.tracker_settings import slots_allowed_for_plan

    client = {"plan": "creator_weekly"}
    slots = [
        {"type": "video", "format": "long"},
        {"type": "video", "format": "short"},
        {"type": "static_post"},
        {"type": "blog"},
    ]
    kept = slots_allowed_for_plan(client, slots)
    assert kept == [{"type": "video", "format": "long"}, {"type": "video", "format": "short"}]


def test_creator_plans_only_count_videos():
    weekly = resolve_plan({"plan": "creator_weekly"})
    monthly = resolve_plan({"plan": "creator_monthly"})
    assert weekly.addable_card_types == ("long_video", "short")
    assert weekly.deliverable_counts == ("long_video", "short_video")
    assert monthly.addable_card_types == ("short",)
    assert monthly.deliverable_counts == ("short_video",)
    doctor = resolve_plan({"plan": "doctor_organic"})
    assert "static_post" in doctor.deliverable_counts
    assert "blog" in doctor.deliverable_counts


def test_old_profession_values_map_onto_weekly_plans():
    doctor = resolve_plan({"profession": "doctor"})
    creator = resolve_plan({"profession": "creator"})
    assert doctor.key == "doctor_organic"
    assert doctor.cadence == "weekly"
    assert doctor.seeds_weekly_cards is True
    assert creator.key == "creator_weekly"
    assert creator.profession_key == "creator"
    assert isinstance(get_profession({"profession": "doctor"}), DoctorProfession)
    assert isinstance(get_profession({"profession": "creator"}), CreatorProfession)
    assert isinstance(get_profession({"plan": "creator_monthly"}), CreatorProfession)


def test_creator_monthly_shorts_stop_at_video_edited():
    client = {"plan": "creator_monthly"}
    plan = resolve_plan(client)
    assert plan.manual_cards_only is True
    assert plan.seeds_weekly_cards is False
    assert plan.home_section == "monthly"
    assert plan.addable_card_types == ("short",)
    assert plan.deliverable_counts == ("short_video",)
    short = [row["id"] for row in stage_rows_for(client)["short"]]
    assert short[-1] == "video_edited"
    assert "posted" not in short
    orders = stage_id_orders(client)
    assert orders["short"][-1] == "video_edited"
    assert stage_id_orders({"profession": "doctor"}) is None


def test_ideal_done_uses_a_thirty_day_pace():
    assert ideal_done(15, "2026-12-01", date(2026, 12, 5)) == 2
    assert ideal_done(15, "2026-12-01", date(2026, 12, 1)) == 0
    assert ideal_done(15, "2026-11-30", date(2026, 12, 15)) == 7
    assert ideal_done(15, "2026-11-30", date(2026, 12, 30)) == 0
    assert ideal_done(0, "2026-12-01", date(2026, 12, 5)) == 0
    assert MONTH_BOARD_WEEK == 0


def test_monthly_cycle_is_thirty_days_from_verification():
    from backend.tg.plans import (
        cycle_anchor,
        cycle_board_key,
        cycle_bounds,
        cycle_href,
        cycle_index,
        cycle_index_from_board,
        current_cycle_board,
    )

    client = {"verification_date": "2026-11-30", "onboarding_date": "2026-11-23"}
    anchor = cycle_anchor(client)
    assert anchor == date(2026, 11, 30)
    assert cycle_index(anchor, date(2026, 12, 15)) == 1
    assert cycle_index(anchor, date(2026, 12, 29)) == 1
    assert cycle_index(anchor, date(2026, 12, 30)) == 2
    assert cycle_index(anchor, date(2026, 11, 20)) == 1
    start, end = cycle_bounds(anchor, 1)
    assert start == date(2026, 11, 30)
    assert end == date(2026, 12, 29)
    assert cycle_bounds(anchor, 2) == (date(2026, 12, 30), date(2027, 1, 28))
    assert cycle_board_key(anchor, 1) == (2026, 1)
    assert cycle_board_key(anchor, 2) == (2026, 2)
    assert cycle_board_key(anchor, 13) == (2027, 1)
    for index in range(1, 25):
        year, month = cycle_board_key(anchor, index)
        assert cycle_index_from_board(anchor, year, month) == index
    assert current_cycle_board(client, date(2026, 12, 15)) == (2026, 1)
    assert current_cycle_board(client, date(2026, 12, 30)) == (2026, 2)
    assert cycle_anchor({"onboarding_date": "2026-12-03"}) == date(2026, 12, 3)
    assert current_cycle_board({}, date(2026, 12, 15)) == (2026, 1)
    mid = {"verification_date": "2026-12-15"}
    assert cycle_bounds(cycle_anchor(mid), 1) == (date(2026, 12, 15), date(2027, 1, 13))
    assert cycle_href("project:rohit", 1, "card-1") == "/clients/project:rohit/tracker?cycle=1&card=card-1"


def test_deleted_short_cards_renumber_by_creation_time():
    plan = resolve_plan({"plan": "creator_monthly"})
    cards = [
        {"id": "a", "type": "short", "title": "1", "created_at": "2026-12-01T00:00:00", "stage": "planned", "sort_order": 0},
        {"id": "b", "type": "short", "title": "2", "created_at": "2026-12-02T00:00:00", "stage": "video_edited", "sort_order": 1},
        {"id": "c", "type": "short", "title": "3", "created_at": "2026-12-03T00:00:00", "stage": "planned", "planned_edit_date": "2026-12-20", "sort_order": 2},
        {"id": "s", "type": "static_post", "title": "Post", "sort_order": 3},
    ]
    cards = [card for card in cards if card["id"] != "b"]
    changed = apply_monthly_card_rules(
        cards,
        plan,
        short_stage_ids=["planned", "script_generated", "video_edited"],
        today=date(2026, 12, 10),
    )
    assert changed is True
    by_id = {card["id"]: card for card in cards}
    assert by_id["a"]["title"] == "1"
    assert by_id["c"]["title"] == "2"
    assert by_id["c"]["planned_edit_date"] == "2026-12-20"
    assert by_id["s"]["title"] == "Post"
    fresh = {"id": "d", "type": "short", "title": "", "created_at": "2026-12-04T00:00:00", "stage": "planned", "sort_order": 4}
    cards.append(fresh)
    apply_monthly_card_rules(
        cards,
        plan,
        short_stage_ids=["planned", "script_generated", "video_edited"],
        today=date(2026, 12, 10),
    )
    assert fresh["title"] == "3"
    assert fresh["planned_edit_date"] == "2026-12-12"


def test_process_is_open_cards_not_all_cards():
    client = {
        "plan": "creator_monthly",
        "tracker_deliverables": [{"type": "video", "format": "short"}] * 10,
        "verification_date": "2026-12-01",
    }
    cards = [
        {"id": "a", "type": "short", "stage": "video_edited"},
        {"id": "b", "type": "short", "stage": "planned"},
        {"id": "c", "type": "short", "stage": "script_generated"},
        {"id": "s", "type": "static_post", "stage": "planned"},
    ]
    metrics = board_metrics(client, cards, date(2026, 12, 15))
    assert metrics["completed"] == 1
    assert metrics["process"] == 3
    assert metrics["completed"] + metrics["process"] == len(cards)


def test_edited_video_counts_as_completed_even_if_stage_is_planned():
    client = {
        "plan": "creator_monthly",
        "tracker_deliverables": [{"type": "video", "format": "short"}] * 10,
    }
    cards = [
        {"id": "a", "type": "short", "stage": "planned", "assets": {"video_url": "https://cdn.example/cut.mp4"}},
        {"id": "b", "type": "short", "stage": "planned"},
    ]
    metrics = board_metrics(client, cards, date(2026, 12, 15))
    assert metrics["completed"] == 1
    assert metrics["process"] == 1
    apply_monthly_card_rules(
        cards,
        resolve_plan(client),
        short_stage_ids=["planned", "script_generated", "video_edited"],
        today=date(2026, 12, 15),
    )
    assert cards[0]["stage"] == "video_edited"


def test_link_shared_is_complete_for_every_plan():
    from backend.tg.plans import card_is_complete

    weekly_creator = {"plan": "creator_weekly"}
    weekly_doctor = {"plan": "doctor_organic"}
    monthly = {"plan": "creator_monthly"}
    assert card_is_complete(weekly_creator, {"type": "long_video", "stage": "link_shared_with_client"})
    assert card_is_complete(weekly_doctor, {"type": "long_video", "stage": "link_shared_with_doctor"})
    assert card_is_complete(weekly_creator, {"type": "long_video", "stage": "link_shared_with_doctor"})
    assert card_is_complete(monthly, {"type": "short", "stage": "video_edited"})
    assert card_is_complete(monthly, {"type": "short", "stage": "link_shared_with_client"})
    assert not card_is_complete(weekly_creator, {"type": "long_video", "stage": "posted"})
    assert not card_is_complete(monthly, {"type": "short", "stage": "planned"})
