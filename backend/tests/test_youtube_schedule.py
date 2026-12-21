"""YouTube visibility and native schedule upload body."""

from datetime import datetime, timedelta, timezone

import pytest

from backend.tg.schemas import VideoUploadRequest
from backend.tg.services.youtube_api import (
    resolve_youtube_upload_options,
    youtube_publish_at_iso,
    youtube_upload_body,
)

IST = timezone(timedelta(hours=5, minutes=30))


def test_default_upload_request_is_public_immediate():
    body = VideoUploadRequest(client_id="c1")
    assert body.youtube_privacy == "public"
    assert body.youtube_timing == "immediate"
    assert body.youtube_publish_at is None


def test_default_upload_body_stays_public():
    body = youtube_upload_body("Title", "Desc", ["tag"], "UCabc")
    assert body["status"]["privacyStatus"] == "public"
    assert "publishAt" not in body["status"]
    privacy, publish_at = resolve_youtube_upload_options()
    assert privacy == "public"
    assert publish_at is None


def test_unlisted_and_private_upload_bodies():
    unlisted = youtube_upload_body("Title", "Desc", [], "UCabc", privacy_status="unlisted")
    private = youtube_upload_body("Title", "Desc", [], "UCabc", privacy_status="private")
    assert unlisted["status"]["privacyStatus"] == "unlisted"
    assert private["status"]["privacyStatus"] == "private"
    assert resolve_youtube_upload_options("unlisted", "immediate") == ("unlisted", None)
    assert resolve_youtube_upload_options("private", "immediate") == ("private", None)


def test_scheduled_body_is_private_with_publish_at():
    publish_at = "2027-12-22T19:00:00+05:30"
    body = youtube_upload_body(
        "Title",
        "Desc",
        [],
        "UCabc",
        privacy_status="public",
        publish_at=publish_at,
    )
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["publishAt"] == publish_at
    privacy, resolved = resolve_youtube_upload_options("public", "scheduled", "2027-12-22T19:00")
    assert privacy == "private"
    assert resolved == "2027-12-22T19:00:00+05:30"


def test_naive_ist_publish_at_gets_offset():
    assert youtube_publish_at_iso("2027-12-22T19:00") == "2027-12-22T19:00:00+05:30"
    assert youtube_publish_at_iso("2027-12-22T19:00:00") == "2027-12-22T19:00:00+05:30"


def test_past_schedule_time_is_rejected():
    past = (datetime.now(IST) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S")
    with pytest.raises(ValueError, match="future"):
        youtube_publish_at_iso(past)
    with pytest.raises(ValueError, match="future"):
        resolve_youtube_upload_options("public", "scheduled", past)


def test_missing_schedule_time_is_rejected():
    with pytest.raises(ValueError, match="date and time"):
        resolve_youtube_upload_options("public", "scheduled", "")
