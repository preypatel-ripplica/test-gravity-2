"""Doctor-reference hour fields must keep edits instead of reverting to project defaults."""

from backend.trackers.editors import (
    LONG_HOURS_FIELD_ID,
    LONG_HOURS_FIELD_LABEL,
    SHORT_HOURS_FIELD_ID,
    SHORT_HOURS_FIELD_LABEL,
    VIDEO_EDITING_TITLE,
    default_editor_id,
    ensure_editor_sections,
)


def _hour_value(sections, field_id):
    for section in sections:
        for field in section.get("fields") or []:
            if field.get("id") == field_id:
                return field.get("value")
    return None


def test_ensure_editor_sections_keeps_section_hour_edits():
    sections = [
        {
            "id": "sec-video-editing",
            "title": VIDEO_EDITING_TITLE,
            "is_default": True,
            "fields": [
                {"id": LONG_HOURS_FIELD_ID, "label": LONG_HOURS_FIELD_LABEL, "value": "2.5"},
                {"id": SHORT_HOURS_FIELD_ID, "label": SHORT_HOURS_FIELD_LABEL, "value": "1.5"},
            ],
        }
    ]
    project = {"long_video_hours": 1, "short_video_hours": 1}
    next_sections = ensure_editor_sections(sections, project=project)
    assert _hour_value(next_sections, LONG_HOURS_FIELD_ID) == "2.5"
    assert _hour_value(next_sections, SHORT_HOURS_FIELD_ID) == "1.5"


def test_ensure_editor_sections_explicit_args_win():
    sections = [
        {
            "id": "sec-video-editing",
            "title": VIDEO_EDITING_TITLE,
            "fields": [
                {"id": LONG_HOURS_FIELD_ID, "label": LONG_HOURS_FIELD_LABEL, "value": "1"},
                {"id": SHORT_HOURS_FIELD_ID, "label": SHORT_HOURS_FIELD_LABEL, "value": "1"},
            ],
        }
    ]
    next_sections = ensure_editor_sections(
        sections,
        long_hours=3,
        short_hours=2,
        project={"long_video_hours": 1, "short_video_hours": 1},
    )
    assert _hour_value(next_sections, LONG_HOURS_FIELD_ID) == "3"
    assert _hour_value(next_sections, SHORT_HOURS_FIELD_ID) == "2"


def test_ensure_editor_sections_uses_project_when_field_empty():
    sections = [
        {
            "id": "sec-video-editing",
            "title": VIDEO_EDITING_TITLE,
            "fields": [],
        }
    ]
    next_sections = ensure_editor_sections(
        sections,
        project={"long_video_hours": 4, "short_video_hours": 2.5},
    )
    assert _hour_value(next_sections, LONG_HOURS_FIELD_ID) == "4"
    assert _hour_value(next_sections, SHORT_HOURS_FIELD_ID) == "2.5"


def test_default_editor_is_only_the_client_default():
    assert default_editor_id({"video_editor_id": "yash"}, late=True) == "yash"
    assert default_editor_id({"video_editor_id": "test-editor"}, late=False) == "test-editor"
    assert default_editor_id({}, late=True) == ""
    assert default_editor_id({"video_editor_id": "nobody"}, late=True) == ""
