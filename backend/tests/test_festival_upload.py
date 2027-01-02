"""Manual festive upload saves artwork without generating an image."""

import asyncio

from fastapi import HTTPException

from backend.tg.schemas import SocialFestivalUploadRequest


BRIEF = {
    "headline": "Happy Diwali",
    "subheadline": "Warm wishes",
    "supporting_text": "",
    "caption": "Wishing you a bright Diwali.",
    "cta": "",
}


class FakeProfession:
    async def build_static_brief(self, **kwargs):
        assert kwargs["festive"] is True
        assert kwargs["custom_prompt"] == "Diwali greeting for patients"
        return BRIEF


def test_festival_upload_requires_instructions_and_image(monkeypatch):
    monkeypatch.setattr("backend.tg.routes.social._require_client", lambda *_args, **_kwargs: {"id": "c1"})
    from backend.tg.routes.social import social_festivals_upload

    try:
        asyncio.run(
            social_festivals_upload(
                SocialFestivalUploadRequest(client_id="c1", custom_prompt="  ", image_url="https://cdn.example/a.jpg"),
                {"username": "admin@plugai.com"},
            )
        )
        raise AssertionError("expected missing instructions to fail")
    except HTTPException as exc:
        assert exc.status_code == 400
        assert "instructions" in str(exc.detail).lower()

    try:
        asyncio.run(
            social_festivals_upload(
                SocialFestivalUploadRequest(client_id="c1", custom_prompt="Diwali greeting for patients", image_url=" "),
                {"username": "admin@plugai.com"},
            )
        )
        raise AssertionError("expected missing image to fail")
    except HTTPException as exc:
        assert exc.status_code == 400
        assert "image" in str(exc.detail).lower()


def test_festival_upload_saves_manual_draft_without_generating_image(monkeypatch):
    saved = {}

    def fake_save(post_id, payload):
        saved["id"] = post_id
        saved["payload"] = payload
        return {"id": post_id, **payload}

    async def fail_generate(**_kwargs):
        raise AssertionError("image generation should not run for festive upload")

    monkeypatch.setattr("backend.tg.routes.social._require_client", lambda *_args, **_kwargs: {"id": "c1"})
    monkeypatch.setattr("backend.tg.routes.social.profession_for", lambda *_args, **_kwargs: FakeProfession())
    monkeypatch.setattr("backend.tg.routes.social.save_social_post", fake_save)
    monkeypatch.setattr("backend.tg.routes.social.mark_social_post_selected", lambda post_id: None)
    monkeypatch.setattr("backend.tg.routes.social._generate_social_image", fail_generate)

    from backend.tg.routes.social import social_festivals_upload

    result = asyncio.run(
        social_festivals_upload(
            SocialFestivalUploadRequest(
                client_id="c1",
                custom_prompt="Diwali greeting for patients",
                image_url="https://cdn.example/festive.jpg",
            ),
            {"username": "admin@plugai.com"},
        )
    )

    payload = saved["payload"]
    assert payload["source_type"] == "festival"
    assert payload["generation_origin"] == "manual-festival"
    assert payload["topic_id"].startswith("festival_manual_")
    assert payload["topic_text"] == "Diwali greeting for patients"
    assert payload["image_url"] == "https://cdn.example/festive.jpg"
    assert payload["image_model"] == "upload"
    assert payload["brief"]["caption"] == "Wishing you a bright Diwali."
    assert "image_generation_payload" not in payload
    assert result.post.source_type == "festival"
    assert result.post.generation_origin == "manual-festival"
    assert result.post.image_url == "https://cdn.example/festive.jpg"
    assert result.post.brief.caption == "Wishing you a bright Diwali."


def test_festival_upload_uses_instructions_when_caption_is_empty(monkeypatch):
    saved = {}

    class EmptyCaptionProfession:
        async def build_static_brief(self, **_kwargs):
            return {
                "headline": "Diwali",
                "subheadline": "",
                "supporting_text": "",
                "caption": "",
                "cta": "",
            }

    def fake_save(post_id, payload):
        saved["payload"] = payload
        return {"id": post_id, **payload}

    monkeypatch.setattr("backend.tg.routes.social._require_client", lambda *_args, **_kwargs: {"id": "c1"})
    monkeypatch.setattr("backend.tg.routes.social.profession_for", lambda *_args, **_kwargs: EmptyCaptionProfession())
    monkeypatch.setattr("backend.tg.routes.social.save_social_post", fake_save)
    monkeypatch.setattr("backend.tg.routes.social.mark_social_post_selected", lambda post_id: None)

    from backend.tg.routes.social import social_festivals_upload

    result = asyncio.run(
        social_festivals_upload(
            SocialFestivalUploadRequest(
                client_id="c1",
                custom_prompt="Diwali greeting for patients",
                image_url="https://cdn.example/festive.jpg",
            ),
            {"username": "admin@plugai.com"},
        )
    )
    assert saved["payload"]["brief"]["caption"] == "Diwali greeting for patients"
    assert result.post.brief.caption == "Diwali greeting for patients"
