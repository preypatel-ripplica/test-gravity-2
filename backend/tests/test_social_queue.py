"""Queued static posts are stored as Mongo status=queued."""

from datetime import datetime, timedelta, timezone


def test_fetch_scheduled_posts_queries_status_queued(monkeypatch):
    captured = {}

    class Col:
        def find(self, query, projection=None):
            captured["query"] = query
            captured["projection"] = projection
            return [
                {"id": "later", "project_id": "c1", "status": "queued", "queue_order": 2},
                {"id": "first", "project_id": "c1", "status": "queued", "queue_order": 1},
                {"id": "unnumbered", "project_id": "c1", "status": "queued"},
            ]

    monkeypatch.setattr("backend.tg.database.social_posts_col", lambda: Col())
    from backend.tg.database import fetch_scheduled_posts

    rows = fetch_scheduled_posts("c1")
    assert captured["query"] == {"project_id": "c1", "status": "queued"}
    assert captured["projection"] == {"_id": 0, "image_generation_payload": 0}
    assert [row["id"] for row in rows] == ["unnumbered", "first", "later"]
    assert all(row["publish_status"] == "scheduled" for row in rows)
    assert all(row["client_id"] == "c1" for row in rows)


def test_claim_and_release_scheduled_post(monkeypatch):
    store = {
        "id": "p1",
        "project_id": "c1",
        "status": "queued",
        "publish_status": "scheduled",
        "scheduled_at": "2026-11-30T06:20:00",
    }

    class Col:
        def find_one_and_update(self, filt, update, projection=None, return_document=None):
            if filt.get("id") != store["id"] or store["status"] != "queued":
                return None
            store["status"] = "publishing"
            store["publish_status"] = "publishing"
            return dict(store)

        def update_one(self, filt, update):
            if filt.get("id") == store["id"] and store["status"] == "publishing":
                store["status"] = "queued"
                store["publish_status"] = "scheduled"

    monkeypatch.setattr("backend.tg.database.social_posts_col", lambda: Col())
    from backend.tg.database import (
        claim_scheduled_post_for_publish,
        release_scheduled_post_claim,
    )

    assert claim_scheduled_post_for_publish("") is None
    first = claim_scheduled_post_for_publish("p1")
    assert first is not None
    assert first["publish_status"] == "publishing"
    assert claim_scheduled_post_for_publish("p1") is None  # already claimed
    release_scheduled_post_claim("p1")
    assert store["status"] == "queued"
    assert store["publish_status"] == "scheduled"


def test_normalize_scheduled_at_ist_and_due_split():
    from backend.tg.routes.social import (
        IST_TZ,
        _normalize_scheduled_at_ist,
        _split_due_scheduled_posts,
    )

    assert _normalize_scheduled_at_ist("2026-11-30T06:20") == "2026-11-30T06:20:00"
    # 00:50 UTC == 06:20 IST
    assert _normalize_scheduled_at_ist("2026-11-30T00:50:00Z") == "2026-11-30T06:20:00"

    now = datetime(2026, 11, 30, 6, 24, tzinfo=IST_TZ)
    due, undated = _split_due_scheduled_posts(
        [
            {"id": "a", "scheduled_at": "2026-11-30T06:20:00"},
            {"id": "b", "scheduled_at": "2026-11-30T09:00:00"},
            {"id": "c"},
            {"id": "d", "scheduled_at": "not-a-date"},
        ],
        now,
        IST_TZ,
    )
    assert [p["id"] for p in due] == ["a"]
    assert [p["id"] for p in undated] == ["c", "d"]
