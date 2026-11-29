"""Client voice and review gates. No database."""

from backend.trackers.crudl import (
    _advance_tracker_stage,
    client_can_publish,
    client_can_review,
    client_can_submit_voice,
)


def _card(**extra):
    card = {
        "type": "long_video",
        "stage": "script_generated",
        "assets": {"script_text": "Hello", "audio_url": "", "video_url": ""},
    }
    card.update(extra)
    return card


def test_voice_opens_when_script_is_ready():
    assert client_can_submit_voice(_card())


def test_voice_stays_open_after_the_first_recording():
    card = _card(stage="audio_generated", assets={"script_text": "Hello", "audio_url": "https://x/a.webm", "video_url": ""})
    assert client_can_submit_voice(card)


def test_voice_closes_once_a_video_file_exists():
    card = _card(assets={"script_text": "Hello", "audio_url": "https://x/a.webm", "video_url": "https://x/v.mp4"})
    assert not client_can_submit_voice(card)


def test_voice_closed_before_the_script():
    assert not client_can_submit_voice(_card(stage="planned", assets={"script_text": "", "video_url": ""}))


def test_review_opens_only_after_the_cut_is_shared():
    shared = _card(stage="shared_with_doctor", assets={"script_text": "Hello", "video_url": "https://x/v.mp4"})
    edited = _card(stage="video_edited", assets={"script_text": "Hello", "video_url": "https://x/v.mp4"})
    assert client_can_review(shared)
    assert not client_can_review(edited)


def test_approval_opens_posting_and_closes_review():
    approved = _card(
        stage="yt_metadata_generated",
        review_state="approved",
        assets={"script_text": "Hello", "video_url": "https://x/v.mp4"},
    )
    assert client_can_publish(approved)
    assert not client_can_review(approved)


def test_shared_cut_does_not_skip_ahead_to_metadata():
    card = _card(
        stage="video_edited",
        review_state="shared",
        assets={"script_text": "Hello", "video_url": "https://x/v.mp4"},
        yt_locales={"hinglish": {"yt_title": "Already titled"}},
    )
    _advance_tracker_stage(card)
    assert card["stage"] == "shared_with_doctor"


def test_change_request_holds_the_edit_step():
    card = _card(
        stage="shared_with_doctor",
        review_state="changes",
        assets={"script_text": "Hello", "video_url": "https://x/v.mp4"},
    )
    _advance_tracker_stage(card)
    assert card["stage"] == "video_edited"
