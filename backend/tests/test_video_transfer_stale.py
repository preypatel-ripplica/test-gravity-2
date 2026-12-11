"""Stuck Drive transfers must unlock so staff can retry."""

from datetime import datetime, timedelta, timezone

from backend.trackers.video_share import (
    fail_stale_transfer,
    is_transfer_stale,
    reconcile_card_transfer,
)


def test_legacy_transferring_without_heartbeat_is_stale():
    assets = {"video_transfer_status": "transferring", "video_transfer_percent": 0}
    assert is_transfer_stale(assets) is True


def test_fresh_transfer_is_not_stale():
    now = datetime.now(timezone.utc)
    assets = {
        "video_transfer_status": "transferring",
        "video_transfer_percent": 12,
        "video_transfer_started_at": now.isoformat(),
        "video_transfer_updated_at": now.isoformat(),
    }
    assert is_transfer_stale(assets, now=now) is False


def test_old_heartbeat_is_stale():
    now = datetime.now(timezone.utc)
    started = (now - timedelta(minutes=25)).isoformat()
    assets = {
        "video_transfer_status": "transferring",
        "video_transfer_percent": 0,
        "video_transfer_started_at": started,
        "video_transfer_updated_at": started,
    }
    assert is_transfer_stale(assets, now=now) is True


def test_reconcile_marks_card_failed():
    card = {
        "id": "card-1",
        "assets": {
            "video_transfer_status": "transferring",
            "video_transfer_percent": 0,
            "video_url": "https://drive.google.com/file/d/abc/view",
        },
    }
    assert reconcile_card_transfer(card) is True
    assert card["assets"]["video_transfer_status"] == "failed"
    assert "paste" in card["assets"]["video_transfer_error"].lower()


def test_fail_stale_transfer_preserves_other_fields():
    assets = fail_stale_transfer(
        {"public_share_url": "https://plugai.ripplica.com/share/v/tok", "video_transfer_status": "transferring"},
        error="cancelled",
    )
    assert assets["public_share_url"].endswith("/share/v/tok")
    assert assets["video_transfer_status"] == "failed"
    assert assets["video_transfer_error"] == "cancelled"
