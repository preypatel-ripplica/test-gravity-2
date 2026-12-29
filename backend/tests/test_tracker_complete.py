"""Finished cards must not look Late just because the profession stage id differs."""

from datetime import date

import pytest

from backend.trackers.crudl import _card_is_complete
from backend.trackers.edit_tracker import _open_video, _week_is_late
from backend.tg.routes.tracker_sheet import _weekly_rows_from_doc


def test_creator_link_shared_is_complete_without_bound_stages():
    assert _card_is_complete({"type": "long_video", "stage": "link_shared_with_client"})
    assert _card_is_complete({"type": "short", "stage": "link_shared_with_client"})
    assert _card_is_complete({"type": "static_post", "stage": "link_shared_with_client"})
    assert _card_is_complete({"type": "blog", "stage": "link_shared_with_doctor"})
    assert not _card_is_complete({"type": "long_video", "stage": "posted"})
    assert not _card_is_complete({"type": "long_video", "stage": "video_edited"})
    assert not _card_is_complete({"type": "long_video", "stage": "planned"})


@pytest.mark.parametrize("card_type", ["long_video", "short"])
@pytest.mark.parametrize(
    ("stage", "visible"),
    [
        ("planned", True),
        ("script_generated", True),
        ("audio_generated", True),
        ("video_edited", True),
        ("shared_with_doctor", False),
        ("yt_metadata_generated", False),
        ("posted", False),
        ("link_shared_with_doctor", False),
        ("link_shared_with_client", False),
    ],
)
def test_edit_board_only_shows_pending_edits(card_type, stage, visible):
    assert _open_video({"type": card_type, "stage": stage}) is visible


@pytest.mark.parametrize("card_type", ["long_video", "short"])
@pytest.mark.parametrize("stage", ["audio_generated", "video_edited"])
def test_edit_board_hides_cards_with_a_saved_video(card_type, stage):
    card = {"type": card_type, "stage": stage, "assets": {"video_url": "   "}}
    assert _open_video(card) is True
    card["assets"]["video_url"] = "https://drive.google.com/file/d/example/view"
    assert _open_video(card) is False


def test_monthly_complete_drops_from_edit_board():
    project = {"plan": "creator_monthly"}
    card = {"type": "short", "stage": "video_edited"}
    assert _open_video(card, project) is True
    card["assets"] = {"video_url": "https://drive.google.com/file/d/example/view"}
    assert _open_video(card, project) is False
    assert _open_video({"type": "short", "stage": "planned"}, project) is True


def test_monthly_all_trackers_link_uses_cycle_not_calendar_month():
    from backend.tg.routes.tracker_sheet import _monthly_card_row

    row = _monthly_card_row(
        {"id": "project:rohit", "name": "Rohit"},
        {"id": "card-1", "title": "Sage", "stage": "planned", "planned_edit_date": "2026-12-17"},
        2026,
        1,
        date(2026, 12, 15),
        done=False,
        cycle_index=1,
    )
    assert row["href"] == "/clients/project:rohit/tracker?cycle=1&card=card-1"
    assert "month=" not in row["href"]


def test_month_board_is_not_late_in_the_current_month():
    today = date(2026, 12, 15)
    assert _week_is_late(2026, 12, 0, today) is False
    assert _week_is_late(2026, 11, 0, today) is True
    assert _week_is_late(2026, 12, 1, today) is True
    assert _week_is_late(2026, 12, 3, today) is False
    rohit = {"plan": "creator_monthly", "verification_date": "2026-11-30"}
    assert _week_is_late(2026, 1, 0, today, rohit) is False
    assert _week_is_late(2026, 2, 0, today, rohit) is False
    assert _week_is_late(2025, 12, 0, today, rohit) is True


def test_all_trackers_hides_completed_creator_cards_from_late_list():
    client = {
        "id": "anish",
        "name": "Anish",
        "plan": "creator_weekly",
        "profession": "creator",
    }
    doc = {
        "cards": [
            {
                "id": "card1",
                "type": "long_video",
                "stage": "link_shared_with_client",
                "title": "GT Cup Top 3 Saves",
                "sort_order": 0,
            }
        ]
    }
    late_rows = _weekly_rows_from_doc(
        client, doc, 2026, 12, 1, include_completed=False, open_tone="urgent"
    )
    assert late_rows == []
    current_rows = _weekly_rows_from_doc(
        client, doc, 2026, 12, 1, include_completed=True, open_tone="pending"
    )
    assert len(current_rows) == 1
    assert current_rows[0]["tone"] == "completed"
    assert current_rows[0]["completed"] is True
    assert "creator" in current_rows[0]["status"].lower()


def test_weekly_due_date_is_the_week_end_not_the_editor_day():
    from backend.tg.routes.tracker_sheet import _custom_tone

    client = {"id": "c1", "name": "Doc", "plan": "doctor_organic", "profession": "doctor"}
    today = date(2026, 12, 15)
    past_week_doc = {
        "cards": [
            {
                "id": "open",
                "type": "blog",
                "stage": "planned",
                "title": "",
                "planned_edit_date": "2026-12-20",
                "sort_order": 0,
            },
            {
                "id": "shared",
                "type": "short",
                "stage": "shared_with_doctor",
                "title": "Garlic",
                "planned_edit_date": "",
                "sort_order": 1,
            },
            {
                "id": "editing",
                "type": "long_video",
                "stage": "video_edited",
                "title": "Still editing",
                "planned_edit_date": "2026-12-18",
                "sort_order": 2,
            },
        ]
    }
    rows = _weekly_rows_from_doc(
        client,
        past_week_doc,
        2026,
        12,
        2,
        include_completed=False,
        open_tone="pending",
        today=today,
    )
    by_id = {row["href"].split("card=")[-1]: row for row in rows}
    assert by_id["open"]["due_date"] == "2026-12-14"
    assert by_id["open"]["tone"] == "urgent"
    assert by_id["shared"]["due_date"] == "2026-12-14"
    assert by_id["shared"]["tone"] == "pending"
    assert by_id["editing"]["due_date"] == "2026-12-14"
    assert by_id["editing"]["tone"] == "urgent"
    current = _weekly_rows_from_doc(
        client,
        {"cards": [{"id": "now", "type": "static_post", "stage": "planned", "sort_order": 0}]},
        2026,
        12,
        3,
        include_completed=False,
        open_tone="pending",
        today=today,
    )
    assert current[0]["due_date"] == "2026-12-21"
    assert current[0]["tone"] == "pending"
    assert _custom_tone("2026-12-15", False, today) == "pending"
    assert _custom_tone("2026-12-14", False, today) == "urgent"
    assert _custom_tone("2026-12-01", True, today) == "completed"
