"""Unit tests for Drive→GCS helpers (no network)."""

from backend.tg.services.drive_to_gcs import (
    extract_drive_file_id,
    is_drive_url,
    plan_byte_ranges,
)
from backend.trackers.video_share import playable_video_url, public_share_url


def test_extract_drive_file_id_from_common_links():
    fid = "1AbCdefGhijkLMNOPqrstuvWxYz012345"
    assert extract_drive_file_id(f"https://drive.google.com/file/d/{fid}/view?usp=sharing") == fid
    assert extract_drive_file_id(f"https://drive.google.com/open?id={fid}") == fid
    assert extract_drive_file_id(f"https://drive.google.com/uc?id={fid}&export=download") == fid


def test_plan_byte_ranges_covers_full_file():
    size = 2 * 1024 * 1024 * 1024
    ranges = plan_byte_ranges(size)
    assert ranges
    assert ranges[0][0] == 0
    assert ranges[-1][1] == size - 1
    covered = sum(end - start + 1 for start, end in ranges)
    assert covered == size
    assert len(ranges) <= 32


def test_plan_byte_ranges_small_file_is_one_part():
    assert plan_byte_ranges(1024) == [(0, 1023)]
    assert plan_byte_ranges(0) == []


def test_drive_url_detection_and_playable_filter():
    drive = "https://drive.google.com/file/d/abc/view"
    gcs = "https://storage.googleapis.com/bucket/tracker_files/x.mp4"
    assert is_drive_url(drive)
    assert playable_video_url(drive) == ""
    assert playable_video_url(gcs) == gcs


def test_public_share_url_shape():
    url = public_share_url("tok_123")
    assert url.endswith("/share/v/tok_123")
    assert "localhost" not in url
    assert url.startswith("https://plugai.ripplica.com/")
