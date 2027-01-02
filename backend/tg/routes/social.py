from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import base64
import json
import mimetypes
import random
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx
import holidays
from fastapi import APIRouter, Body, Depends, Form, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from backend.tg import schemas
from backend.tg.auth import get_current_user
from backend.tg.config import settings
from backend.tg.professions import profession_for
from backend.tg.openai_log import log_openai_error
from backend.tg.database import (
    delete_social_post,
    fetch_client_bundle,
    fetch_client_doc,
    fetch_social_post,
    fetch_social_posts_for_source,
    fetch_scheduled_posts,
    fetch_all_clients,
    fetch_latest_draft_post,
    fetch_social_schedule,
    claim_scheduled_post_for_publish,
    release_scheduled_post_claim,
    save_social_schedule,
    get_instagram_app_config,
    get_instagram_connection,
    mark_social_post_selected,
    pop_instagram_oauth_state,
    save_instagram_oauth_state,
    save_instagram_app_config,
    save_instagram_connection,
    get_facebook_app_config,
    get_facebook_connection,
    pop_facebook_oauth_state,
    save_facebook_app_config,
    save_facebook_connection,
    save_facebook_oauth_state,
    save_social_post,
)
from backend.tg.services.gcs_storage import upload_bytes, delete_file
from backend.tg.services.instagram_graph import (
    connection_uses_unified,
    ig_graph_base,
    ig_graph_url,
)
from backend.tg.services.youtube_api import IG_CAPTION_MAX, fit_social_caption

router = APIRouter(tags=["social"])
PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts" / "doctor"
SOCIAL_ASSETS_DIR = Path(__file__).resolve().parent.parent.parent / "social_assets"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _public_social_image_url(image_url_path: str, *, base_url: str = "") -> str:
    """GCS/https URLs stay as-is. Local /social.asset paths become a public API URL."""
    path = str(image_url_path or "").strip()
    if path.startswith("http://") or path.startswith("https://"):
        return path
    base = (base_url or settings.BASE_URL or "").rstrip("/")
    if not path:
        return ""
    if path.startswith("/api") or "/api/" in path:
        return f"{base}{path}" if base else path
    if not path.startswith("/"):
        path = "/" + path
    return f"{base}/api{path}" if base else path


def _publish_gbp_standard(client_id: str, caption: str, image_url: str) -> dict:
    from backend.tg.services.gbp_api import GbpApiError
    from backend.tg.services.gbp_posts import publish_standard_local_post

    try:
        return publish_standard_local_post(client_id, caption, image_url)
    except GbpApiError as exc:
        status_code = exc.status_code if 400 <= getattr(exc, "status_code", 502) < 500 else 502
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _queue_should_publish(schedule: dict, today: datetime) -> bool:
    """Regular queue posts go out only when Frequency is on for this day."""
    freq = schedule.get("frequency")
    if freq in ("off", None, ""):
        return False
    day_name = today.strftime("%A")
    if freq == "daily":
        return True
    if freq == "weekdays" and today.weekday() < 5:
        return True
    if freq in ("once_a_week", "twice_a_week") and day_name in (schedule.get("selected_days") or []):
        return True
    return False


IST_TZ = timezone(timedelta(hours=5, minutes=30))


def _normalize_scheduled_at_ist(value: str | None) -> str:
    """
    Store schedule times as naive IST wall clock: YYYY-MM-DDTHH:MM:SS.

    Naive inputs are treated as IST. Offset/Z inputs are converted to IST first.
    """
    raw = (value or "").strip()
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid scheduled_at") from exc
    if dt.tzinfo is not None:
        dt = dt.astimezone(IST_TZ).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


async def _publish_claimed_post(request: Request, cid: str, post: dict) -> bool:
    """Publish a claimed post; re-queue on failure so the next cron tick can retry."""
    post_id = post.get("id")
    try:
        success = await _publish_post_internal(request, cid, post)
    except Exception as exc:  # noqa: BLE001
        print(f"[timed-publish] error post={post_id} client={cid}: {exc}", flush=True)
        success = False
    if success:
        return True
    if post_id:
        release_scheduled_post_claim(post_id)
    return False


# Extra metadata so the Festive Posts UI can split Auto vs Manual sections
# without parsing topic_id. 9 AM auto-publish still keys off topic_id
# (festival_YYYY-MM-DD), not this field.
ORIGIN_CRON_FESTIVAL = "cron-festival"
ORIGIN_MANUAL_FESTIVAL = "manual-festival"


def _india_festivals(year: int):
    return holidays.country_holidays("IN", years=year, categories=("public", "optional"))


def _festival_origin_for_topic(topic_id: str | None, incoming: str | None = None) -> str:
    # Prefer the origin sent on regenerate so the post stays in the same UI section.
    if incoming in {ORIGIN_CRON_FESTIVAL, ORIGIN_MANUAL_FESTIVAL}:
        return incoming
    tid = topic_id or ""
    if tid.startswith("festival_manual_"):
        return ORIGIN_MANUAL_FESTIVAL
    # Missing origin on old date-based drafts (e.g. Janmashtami) counts as auto.
    return ORIGIN_CRON_FESTIVAL


def _client_brief_profile(client: dict) -> tuple[str, str, bool]:
    """Name + specialty/niche for static briefs. Creator clients store niche, not specialty."""
    name = (client.get("doctor_name") or client.get("name") or "").strip()
    specialty = (client.get("specialty") or "").strip()
    niche = (client.get("niche") or "").strip()
    from backend.tg.plans import content_profession_key

    creator = content_profession_key(client) == "creator"
    if not specialty:
        specialty = niche
    return name, specialty, creator


def _read_prompt(name: str, prompts_dir=None) -> str:
    if prompts_dir:
        base = Path(prompts_dir)
    else:
        from backend.tg.professions.prompt_context import current_prompts_dir

        base = current_prompts_dir()
    try:
        return (Path(base) / name).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _require_client(username: str, client_id: str) -> dict:
    from backend.main.models import Domain
    from backend.tg.database import require_domain_for_user

    require_domain_for_user(username, client_id, Domain.SOCIALMEDIA)
    client = fetch_client_bundle(client_id, username, with_videos=False)
    if not client:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client not found")
    return client


def _instagram_config_response(client_id: str) -> schemas.InstagramConfigResponse:
    client_config = get_instagram_app_config(client_id) or {}
    platform = _platform_app(client_config)
    connection = get_instagram_connection(client_id) or {}
    uses_platform = not (client_config.get("app_id") or "").strip() and bool(platform.get("app_id"))
    return schemas.InstagramConfigResponse(
        client_id=client_id,
        app_id=platform.get("app_id") or None,
        has_app_secret=bool(platform.get("app_secret")),
        uses_platform_app=uses_platform,
        redirect_uri=settings.INSTAGRAM_REDIRECT_URI,
        connection=schemas.InstagramConnectionSummary(
            connected=bool(connection.get("access_token") and connection.get("instagram_user_id")),
            instagram_user_id=connection.get("instagram_user_id"),
            instagram_username=connection.get("instagram_username"),
            token_expires_at=connection.get("token_expires_at"),
            connected_at=connection.get("connected_at"),
        ),
    )


def _current_suggestions(client: dict) -> dict:
    suggestions = client.get("content_suggestions") or {}
    return {
        **suggestions,
        "keyword_analysis": suggestions.get("keyword_analysis") or [],
    }


def _scripted_items(client: dict) -> list[dict]:
    items = []
    for row in (_current_suggestions(client).get("items") or []):
        if not isinstance(row, dict) or not (row.get("script") or "").strip():
            continue
        items.append(
            {
                "id": row.get("id") or "",
                "topic_id": row.get("topic_id"),
                "topic_text": row.get("topic_text") or row.get("working_title") or "Untitled",
                "recommendation_score": float(row.get("recommendation_score") or 0),
                "format": row.get("format"),
                "video_type": row.get("video_type"),
                "title_en": row.get("title_en"),
                "title_hinglish": row.get("title_hinglish"),
                "working_title": row.get("working_title"),
                "script": row.get("script") or "",
            }
        )
    return items


def _recommended_keywords(client: dict) -> list[dict]:
    out = []
    seen: set[str] = set()
    for row in _current_suggestions(client).get("keyword_analysis") or []:
        if not isinstance(row, dict):
            continue
        topic_id = row.get("topic_id") or ""
        score = float(row.get("recommendation_score") or 0)
        if not topic_id or topic_id in seen or score < 50:
            continue
        seen.add(topic_id)
        out.append(
            {
                "topic_id": topic_id,
                "topic_text": row.get("topic_text") or "",
                "recommendation_score": score,
                "weight": row.get("weight") or "medium",
            }
        )
    out.sort(key=lambda item: item["recommendation_score"], reverse=True)
    return out


def _weighted_sample(items: list[dict], count: int) -> list[dict]:
    count = max(1, min(int(count or 1), len(items)))
    pool = list(items)
    selected = []
    for _ in range(count):
        total = sum(max(0.01, float(item.get("recommendation_score") or 0)) for item in pool)
        pick = random.uniform(0, total)
        upto = 0.0
        chosen_idx = 0
        for idx, item in enumerate(pool):
            upto += max(0.01, float(item.get("recommendation_score") or 0))
            if upto >= pick:
                chosen_idx = idx
                break
        selected.append(pool.pop(chosen_idx))
    return selected


async def _build_brief(
    *,
    client: dict,
    topic_text: str,
    script: str | None = None,
    custom_prompt: str | None = None,
    festive: bool = False,
) -> dict:
    name, specialty, creator = _client_brief_profile(client)
    
    # Fallback default structure if AI fails
    brief = {
        "headline": topic_text[:46],
        "subheadline": f"A quick {specialty} insight" if specialty else "A quick insight",
        "supporting_text": "A concise educational post.",
        "caption": "",
        "cta": (
            "Follow for the next one"
            if creator
            else "Save this post and consult a professional."
        ),
    }

    if settings.OPENAI_API_KEY:
        prompt_file = "instagram_festive_brief.txt" if festive else "instagram_post_brief.txt"
        system_prompt = _read_prompt(prompt_file)
        profile_label = "Niche" if creator else "Specialty"
        system_prompt += f"\nClient: {name}, {profile_label}: {specialty}\nTopic: {topic_text}"
        if script:
            system_prompt += f"\nScript/Source Content: {script}"
        
        system_prompt += "\nIMPORTANT: The user may provide custom instructions intended for the IMAGE generation (e.g. 'make the image background blue'). If their instruction is explicitly about creating or editing the image, completely ignore it. Only apply instructions that make sense for writing the text content."
        
        user_prompt = custom_prompt if custom_prompt else "Generate the JSON brief."
        
        last_brief_exc: Exception | None = None
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=30.0) as http_client:
                    resp = await http_client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                        json={
                            "model": "gpt-6-luna",
                            "response_format": { "type": "json_object" },
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_prompt}
                            ],
                            "max_completion_tokens": 500,
                            "reasoning_effort": "low",
                        }
                    )
                    if resp.is_success:
                        payload = resp.json()
                        content = payload["choices"][0]["message"]["content"]
                        parsed = json.loads(content)
                        # Merge parsed fields with the fallback structure
                        for key in brief:
                            if key in parsed and isinstance(parsed[key], str):
                                brief[key] = parsed[key].strip()
                        brief["caption"] = fit_social_caption(brief.get("caption"))
                        last_brief_exc = None
                        break
                    log_openai_error("social:openai", response=resp)
                    last_brief_exc = HTTPException(status_code=resp.status_code, detail=resp.text[:500])
            except Exception as e:
                last_brief_exc = e
                log_openai_error("social:openai", e)
            if attempt == 0:
                print("[social:openai] failed. retrying...", flush=True)
                await asyncio.sleep(1.5)
                continue
            print(f"Failed to generate brief via AI: {last_brief_exc}")

    return brief


def _require_instagram_connection(client_id: str) -> dict:
    connection = get_instagram_connection(client_id) or {}
    if not connection.get("instagram_user_id") or not connection.get("access_token"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Please connect Instagram first from Social Media → Instagram Connection, "
                "then generate the post."
            ),
        )
    return connection


def _posts_for_source(body: schemas.SocialPostVersionsRequest) -> list[dict]:
    if body.source_type == "script":
        if not body.content_plan_item_id:
            return []
        return fetch_social_posts_for_source(
            body.client_id,
            content_plan_item_id=body.content_plan_item_id,
        )
    if body.source_type in {"manual_pick", "smart_pick"}:
        if not body.topic_id:
            return []
        return fetch_social_posts_for_source(body.client_id, topic_id=body.topic_id)
    return []


def _current_version(posts: list[dict]) -> dict | None:
    selected = next((post for post in posts if post.get("is_selected")), None)
    return selected or (posts[0] if posts else None)


def _remove_local_social_asset(post: dict) -> None:
    image_url = post.get("image_url") or ""
    
    if image_url.startswith("https://storage.googleapis.com/"):
        blob_path = image_url.split("https://storage.googleapis.com/")[-1].split("/", 1)[-1]
        delete_file(blob_path)
        return

    prefix = "/social.asset/"
    if not image_url.startswith(prefix):
        return
    filename = image_url.removeprefix(prefix)
    if "/" in filename or "\\" in filename:
        return
    path = SOCIAL_ASSETS_DIR / filename
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


async def _refresh_instagram_token_if_needed(client_id: str, connection: dict) -> dict:
    expires_at = _parse_dt(connection.get("token_expires_at"))
    issued_at = _parse_dt(connection.get("token_issued_at") or connection.get("connected_at"))
    now = datetime.now(timezone.utc)
    if not expires_at:
        return connection
    if expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Instagram token expired. Reconnect Instagram from Social Media → Instagram Connection.",
        )
    # Unified Login tokens are Business Integration System User tokens — no IG refresh endpoint.
    if connection_uses_unified(connection):
        return connection
    if expires_at - now > timedelta(days=7):
        return connection
    if issued_at and now - issued_at < timedelta(hours=24):
        return connection

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                "https://graph.instagram.com/refresh_access_token",
                params={
                    "grant_type": "ig_refresh_token",
                    "access_token": connection["access_token"],
                },
            )
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Instagram token refresh failed. Reconnect Instagram from "
                "Social Media → Instagram Connection."
            ),
        ) from exc

    expires_in = int(data.get("expires_in") or 5184000)
    refreshed = {
        **connection,
        "access_token": data.get("access_token") or connection["access_token"],
        "token_type": data.get("token_type") or connection.get("token_type") or "bearer",
        "token_issued_at": now.isoformat(),
        "token_expires_at": (now + timedelta(seconds=expires_in)).isoformat(),
        "token_refreshed_at": now.isoformat(),
    }
    return save_instagram_connection(client_id, refreshed)


def _instagram_auth_failure(response) -> bool:
    text = response.text or ""
    return "OAuthException" in text or '"code":190' in text or '"code": 190' in text


async def _fetch_instagram_media(client_id: str, limit: int = 12, after: str = None) -> tuple[list[dict], list[dict], str | None]:
    connection = await _refresh_instagram_token_if_needed(
        client_id,
        _require_instagram_connection(client_id),
    )
    ig_user_id = connection["instagram_user_id"]
    access_token = connection["access_token"]
    
    media = []
    references = []
    next_cursor = after
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            while len(media) < limit:
                params = {
                    "access_token": access_token,
                    "limit": 50,
                    "fields": "id,media_type,media_url,thumbnail_url,permalink,timestamp,caption",
                }
                if next_cursor:
                    params["after"] = next_cursor
                    
                response = await client.get(
                    ig_graph_url(connection, f"/{ig_user_id}/media"),
                    params=params,
                )
                response.raise_for_status()
                data = response.json()
                rows = data.get("data") or []
                paging = data.get("paging") or {}
                
                if not rows:
                    break
                    
                next_cursor = paging.get("cursors", {}).get("after")
                
                for row in rows:
                    if row.get("media_type") not in {"IMAGE", "CAROUSEL_ALBUM"}:
                        continue
                        
                    item = {
                        "id": row.get("id") or "",
                        "media_type": row.get("media_type"),
                        "media_url": row.get("media_url"),
                        "thumbnail_url": row.get("thumbnail_url"),
                        "permalink": row.get("permalink"),
                        "timestamp": row.get("timestamp"),
                        "caption": row.get("caption"),
                        "selected_as_reference": False,
                    }
                    if item["id"]:
                        media.append(item)
                    if (
                        len(references) < 3
                        and item["id"]
                        and (item["media_url"] or item["thumbnail_url"])
                    ):
                        references.append({**item, "selected_as_reference": True})
                        
                    if len(media) >= limit:
                        break
                        
                if not next_cursor:
                    break
                    
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch Instagram media: {exc}",
        ) from exc

    return media, references, next_cursor


async def _download_reference_images(references: list[dict]) -> list[tuple[str, tuple[str, bytes, str]]]:
    files: list[tuple[str, tuple[str, bytes, str]]] = []
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        for ref in references:
            url = ref.get("media_url") or ref.get("thumbnail_url")
            if not url:
                continue
            try:
                response = await client.get(url)
                response.raise_for_status()
            except httpx.HTTPError:
                continue
            content_type = response.headers.get("content-type", "image/jpeg").split(";")[0]
            if not content_type.startswith("image/"):
                continue
            ext = mimetypes.guess_extension(content_type) or ".jpg"
            files.append(("image[]", (f"{ref.get('id') or uuid.uuid4()}{ext}", response.content, content_type)))
    return files


def _image_prompt(*, client: dict, brief: dict, references: list[dict], custom_prompt: str = None) -> str:
    reference_lines = "\n".join(
        f"- {ref.get('id')}: {ref.get('media_type')} {ref.get('permalink') or ''}".strip()
        for ref in references
    )
    name, specialty, creator = _client_brief_profile(client)
    parts = [
        _read_prompt("instagram_image_generation.txt"),
        "Client profile:",
        f"Name: {name or client.get('name') or 'Client'}",
        f"{'Niche' if creator else 'Specialty'}: {specialty}",
        f"Designation: {client.get('designation') or ''}",
        "Approved post brief:",
        f"Headline: {brief.get('headline')}",
        f"Subheadline: {brief.get('subheadline')}",
        f"Supporting text: {brief.get('supporting_text')}",
        f"CTA: {brief.get('cta')}",
        "Reference Instagram media:",
        reference_lines or "No reference metadata available.",
        (
            "Create a square Instagram post. Use the supplied reference images as the client's "
            "primary visual identity. Use exactly the approved copy above for any text shown "
            "inside the image."
        ),
    ]
    if custom_prompt:
        parts.extend([
            "User Custom Instructions:",
            custom_prompt
        ])
    return "\n\n".join(part for part in parts if part)


async def _generate_social_image(
    *,
    client: dict,
    brief: dict,
    references: list[dict],
    post_id: str,
    custom_prompt: str = None,
) -> tuple[str, dict]:
    if not settings.OPENAI_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OPENAI_API_KEY is missing, so image generation cannot run.",
        )

    prompt = profession_for(client.get("id"), None).static_image_prompt(
        client=client, brief=brief, references=references, custom_prompt=custom_prompt
    )
    files = await _download_reference_images(references) if references else []
    # With style refs → image edits. Without (new IG / no uploads) → text-to-image.
    use_edits = bool(files)
    payload = None
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=180.0) as http_client:
                if use_edits:
                    response = await http_client.post(
                        "https://api.openai.com/v1/images/edits",
                        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                        data={
                            "model": settings.OPENAI_IMAGE_MODEL,
                            "prompt": prompt,
                            "size": "1024x1024",
                            "quality": "medium",
                            "n": "1",
                            "output_format": "png",
                        },
                        files=files,
                    )
                else:
                    print(
                        "[social:openai] no reference images — using images/generations",
                        flush=True,
                    )
                    response = await http_client.post(
                        "https://api.openai.com/v1/images/generations",
                        headers={
                            "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": settings.OPENAI_IMAGE_MODEL,
                            "prompt": prompt,
                            "size": "1024x1024",
                            "quality": "medium",
                            "n": 1,
                            "output_format": "png",
                        },
                    )
                response.raise_for_status()
                payload = response.json()
                break
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            log_openai_error("social:openai", exc, response=exc.response)
            if attempt == 0:
                print("[social:openai] failed. retrying...", flush=True)
                await asyncio.sleep(1.5)
                continue
            detail = exc.response.text[:500] if exc.response is not None else str(exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"OpenAI image generation failed: {detail}",
            ) from exc
        except httpx.HTTPError as exc:
            last_exc = exc
            log_openai_error("social:openai", exc)
            if attempt == 0:
                print("[social:openai] failed. retrying...", flush=True)
                await asyncio.sleep(1.5)
                continue
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"OpenAI image generation failed: {exc}",
            ) from exc
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"OpenAI image generation failed: {last_exc}",
        )

    image_row = (payload.get("data") or [{}])[0]
    image_bytes = None
    if image_row.get("b64_json"):
        image_bytes = base64.b64decode(image_row["b64_json"])
    elif image_row.get("url"):
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as http_client:
            image_response = await http_client.get(image_row["url"])
            image_response.raise_for_status()
            image_bytes = image_response.content
    if not image_bytes:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OpenAI did not return image data.",
        )

    filename = f"{post_id.replace(':', '-')}.png"
    try:
        public_url = upload_bytes("generated_images", filename, image_bytes)
        return public_url, payload
    except Exception as e:
        # Fallback to local if GCS fails or isn't configured
        print(f"GCS upload failed: {e}. Falling back to local disk.")
        SOCIAL_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        path = SOCIAL_ASSETS_DIR / filename
        path.write_bytes(image_bytes)
        return f"/social.asset/{filename}", payload


@router.post("/social.instagram-config.get", response_model=schemas.InstagramConfigResponse)
def instagram_config_get(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    return _instagram_config_response(body.client_id)


@router.post("/social.instagram-config.save", response_model=schemas.InstagramConfigResponse)
def instagram_config_save(
    body: schemas.InstagramConfigSaveRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    app_id = (body.app_id or "").strip()
    app_secret = (body.app_secret or "").strip()
    if not app_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Instagram App ID is required")
    save_instagram_app_config(
        body.client_id,
        app_id=app_id,
        app_secret=app_secret or None,
    )
    return _instagram_config_response(body.client_id)


def _plug_meta_app_id() -> str:
    """Plug Tech Provider app. Prefer PLUG_META_*; keep legacy META_APP_* as fallback."""
    return (os.getenv("PLUG_META_APP_ID") or os.getenv("META_APP_ID") or "").strip()


def _plug_meta_app_secret() -> str:
    return (os.getenv("PLUG_META_APP_SECRET") or os.getenv("META_APP_SECRET") or "").strip()


def _ig_config_id() -> str:
    return (os.getenv("PLUG_META_IG_CONFIG_ID") or getattr(settings, "PLUG_META_IG_CONFIG_ID", "") or "").strip()


# Login for Business configs that omit pages_read_engagement. Meta requires that
# permission as a dependency of pages_manage_posts; without it POST /{page}/photos
# fails with (#200) "pages_read_engagement are not available".
_FB_CONFIG_IDS_MISSING_READ_ENGAGEMENT = frozenset({"1936459587337465"})


def _fb_config_id() -> str:
    raw = (
        os.getenv("PLUG_META_FB_CONFIG_ID")
        or getattr(settings, "PLUG_META_FB_CONFIG_ID", "")
        or ""
    ).strip()
    if raw in _FB_CONFIG_IDS_MISSING_READ_ENGAGEMENT:
        # Fall back to FACEBOOK_OAUTH_SCOPES so reconnect can grant the dependency.
        print(
            f"[facebook] ignoring Login config_id={raw} "
            "(missing pages_read_engagement); using OAuth scopes",
            flush=True,
        )
        return ""
    return raw


def _facebook_granted_permissions(payload: dict | list | None) -> set[str]:
    rows = payload.get("data") if isinstance(payload, dict) else payload
    granted: set[str] = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("permission") or "").strip()
        if name and str(row.get("status") or "").lower() == "granted":
            granted.add(name)
    return granted


async def _facebook_list_businesses(
    http_client: httpx.AsyncClient,
    access_token: str,
) -> list[dict]:
    """Call Business Management API so business_management is actually used.

    Login for Business needs this permission to share business-owned Pages;
    Meta Testing also requires at least one successful Graph call with it.
    """
    token = str(access_token or "").strip()
    if not token:
        return []
    try:
        resp = await http_client.get(
            "https://graph.facebook.com/v18.0/me/businesses",
            params={
                "access_token": token,
                "fields": "id,name",
            },
        )
    except httpx.HTTPError as exc:
        print(f"[facebook] me/businesses failed: {exc}", flush=True)
        return []
    if not resp.is_success:
        print(
            f"[facebook] me/businesses HTTP {resp.status_code}: {(resp.text or '')[:300]}",
            flush=True,
        )
        return []
    rows = (resp.json() or {}).get("data") or []
    out: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        bid = str(row.get("id") or "").strip()
        if not bid:
            continue
        out.append({"id": bid, "name": str(row.get("name") or "").strip() or bid})
    if out:
        print(
            f"[facebook] business_management ok businesses={len(out)} first={out[0].get('name')}",
            flush=True,
        )
    return out


def _facebook_publish_error_detail(err_body: str, *, page_id: str = "") -> str:
    text = err_body or ""
    lower = text.lower()
    if "pages_read_engagement" in lower:
        return (
            "Facebook publish needs pages_read_engagement on the Page token "
            "(required with pages_manage_posts). Disconnect Facebook, reconnect, "
            "select the Page, then publish again."
        )
    if "error_subcode\":33" in text or "missing permissions" in lower:
        suffix = f" Page id in Plug: {page_id}." if page_id else ""
        return (
            "Facebook could not publish to this Page (missing permission or Page access). "
            "Open Connections → Facebook → Change Page (or Reconnect), select the Page, then retry."
            + suffix
        )
    if "url" in lower and ("download" in lower or "fetch" in lower or "image" in lower):
        return "Facebook could not download the post image. Regenerate or re-upload the image, then publish again."
    if page_id:
        return f"Facebook publish failed for Page {page_id}. Reconnect the Page in Connections and try again."
    return "Facebook publish failed. Reconnect the Page in Connections and try again."


def _meta_graph_version() -> str:
    return (
        os.getenv("META_GRAPH_VERSION")
        or getattr(settings, "META_GRAPH_VERSION", "")
        or settings.INSTAGRAM_GRAPH_VERSION
        or "v21.0"
    ).strip() or "v21.0"


def _platform_app(config: dict | None) -> dict:
    """A client's saved Meta app wins. Otherwise use the Plug app."""
    config = config or {}
    return {
        "app_id": (config.get("app_id") or _plug_meta_app_id()).strip(),
        "app_secret": (config.get("app_secret") or _plug_meta_app_secret()).strip(),
    }


def _oauth_return_payload(body: schemas.SocialClientRequest) -> dict:
    return_to = (body.return_to or "").strip().lower()
    payload: dict = {}
    if return_to == "setup":
        payload["return_to"] = "setup"
        if body.setup_step is not None:
            payload["setup_step"] = int(body.setup_step)
    return payload


def _setup_oauth_redirect(provider: str, status_value: str, state_row: dict | None = None) -> str:
    front = (settings.FRONTEND_URL or "").rstrip("/")
    step = (state_row or {}).get("setup_step")
    params = {f"{provider}_auth": status_value}
    if step is not None:
        params["step"] = str(step)
    return f"{front}/setup?{urlencode(params)}"


def _social_oauth_redirect(
    *,
    provider: str,
    client_id: str | None,
    status_value: str,
    state_row: dict | None = None,
) -> RedirectResponse:
    row = state_row or {}
    if row.get("return_to") == "setup":
        return RedirectResponse(_setup_oauth_redirect(provider, status_value, row))
    front = (settings.FRONTEND_URL or "").rstrip("/")
    if client_id:
        path = "instagram" if provider == "instagram" else "facebook"
        # Prefer profile connections path used by the app shell.
        return RedirectResponse(
            f"{front}/clients/{client_id}/profile/connections/{path}?{provider}_auth={status_value}"
        )
    return RedirectResponse(f"{front}/clients?{provider}_auth={status_value}")


@router.post("/social.instagram.connect-url", response_model=schemas.InstagramConnectUrlResponse)
def instagram_connect_url(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    config = _platform_app(get_instagram_app_config(body.client_id))
    if not config.get("app_id") or not config.get("app_secret"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Instagram app credentials are not configured. Set PLUG_META_APP_ID and PLUG_META_APP_SECRET, or save this client's App ID and Secret.",
        )

    config_id = _ig_config_id()
    state = str(uuid.uuid4())
    save_instagram_oauth_state(
        state,
        {
            "client_id": body.client_id,
            "username": current_user["username"],
            "created_at": _now_iso(),
            "login_type": "unified" if config_id else "instagram",
            **_oauth_return_payload(body),
        },
    )
    if config_id:
        # Unified Login (Facebook Login for Business) — required for new Meta apps.
        params = {
            "client_id": config["app_id"],
            "config_id": config_id,
            "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
            "state": state,
            "response_type": "code",
            "prompt": "login",
        }
        url = f"https://www.facebook.com/dialog/oauth?{urlencode(params)}"
    else:
        params = {
            "client_id": config["app_id"],
            "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
            "state": state,
            "scope": settings.INSTAGRAM_OAUTH_SCOPES,
            "response_type": "code",
            "force_reauth": "true",
        }
        url = f"https://www.instagram.com/oauth/authorize?{urlencode(params)}"
    return schemas.InstagramConnectUrlResponse(authorization_url=url, state=state)


@router.get("/social.instagram.callback")
async def instagram_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error_message: str | None = Query(default=None),
):
    if error_message:
        return RedirectResponse(f"{settings.FRONTEND_URL}/clients?instagram_auth=error")
    if not code or not state:
        return RedirectResponse(f"{settings.FRONTEND_URL}/clients?instagram_auth=missing")

    state_row = pop_instagram_oauth_state(state)
    if not state_row:
        return RedirectResponse(f"{settings.FRONTEND_URL}/clients?instagram_auth=state")

    client_id = state_row.get("client_id")
    username = state_row.get("username")
    config = _platform_app(get_instagram_app_config(client_id))
    if not client_id or not username or not config.get("app_id") or not config.get("app_secret"):
        return _social_oauth_redirect(
            provider="instagram",
            client_id=client_id,
            status_value="config",
            state_row=state_row,
        )

    login_type = str(state_row.get("login_type") or "").strip().lower()
    use_unified = login_type == "unified" or bool(_ig_config_id())
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            if use_unified:
                version = _meta_graph_version()
                token_resp = await client.get(
                    f"https://graph.facebook.com/{version}/oauth/access_token",
                    params={
                        "client_id": config["app_id"],
                        "client_secret": config["app_secret"],
                        "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                        "code": code,
                    },
                )
                token_resp.raise_for_status()
                token_data = token_resp.json()
                access_token = token_data.get("access_token")
                if not access_token:
                    raise ValueError("Meta did not return an access token for Unified Login")

                biz_resp = await client.get(
                    f"https://graph.facebook.com/{version}/me",
                    params={
                        "fields": "client_business_id",
                        "access_token": access_token,
                    },
                )
                biz_resp.raise_for_status()
                biz_payload = biz_resp.json()
                biz_data = biz_payload if isinstance(biz_payload, dict) else {}

                accounts_resp = await client.get(
                    f"https://graph.facebook.com/{version}/me/assigned_instagram_accounts",
                    params={
                        "fields": "id,username",
                        "access_token": access_token,
                    },
                )
                accounts_resp.raise_for_status()
                accounts = (accounts_resp.json() or {}).get("data") or []
                if not accounts:
                    raise ValueError("No Instagram professional account was shared with Plug")
                account = accounts[0]
                now = datetime.now(timezone.utc)
                expires_in = int(token_data.get("expires_in") or 5184000)
                expires_at = (now + timedelta(seconds=expires_in)).isoformat()
                save_instagram_connection(
                    client_id,
                    {
                        "username": username,
                        "login_type": "unified",
                        "client_business_id": biz_data.get("client_business_id"),
                        "instagram_user_id": account.get("id") or "",
                        "instagram_username": account.get("username"),
                        "account_type": "BUSINESS",
                        "access_token": access_token,
                        "token_type": token_data.get("token_type") or "bearer",
                        "token_issued_at": now.isoformat(),
                        "token_expires_at": expires_at,
                        "connected_at": now.isoformat(),
                        "permissions": token_data.get("permissions") or [],
                    },
                )
            else:
                short_resp = await client.post(
                    "https://api.instagram.com/oauth/access_token",
                    data={
                        "client_id": config["app_id"],
                        "client_secret": config["app_secret"],
                        "grant_type": "authorization_code",
                        "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                        "code": code,
                    },
                )
                short_resp.raise_for_status()
                short_data = short_resp.json()
                short_token = short_data.get("access_token")
                if not short_token:
                    raise ValueError("Instagram did not return a short-lived access token")

                long_resp = await client.get(
                    "https://graph.instagram.com/access_token",
                    params={
                        "grant_type": "ig_exchange_token",
                        "client_secret": config["app_secret"],
                        "access_token": short_token,
                    },
                )
                long_resp.raise_for_status()
                long_data = long_resp.json()
                access_token = long_data.get("access_token")
                if not access_token:
                    raise ValueError("Instagram did not return a long-lived access token")

                account_resp = await client.get(
                    "https://graph.instagram.com/me",
                    params={
                        "access_token": access_token,
                        "fields": "id,username,account_type",
                    },
                )
                account_resp.raise_for_status()
                account = account_resp.json()

                now = datetime.now(timezone.utc)
                expires_in = int(long_data.get("expires_in") or 5184000)
                expires_at = (now + timedelta(seconds=expires_in)).isoformat()

                save_instagram_connection(
                    client_id,
                    {
                        "username": username,
                        "login_type": "instagram",
                        "instagram_user_id": account.get("id") or str(short_data.get("user_id") or ""),
                        "instagram_username": account.get("username"),
                        "account_type": account.get("account_type"),
                        "access_token": access_token,
                        "token_type": long_data.get("token_type") or "bearer",
                        "token_issued_at": now.isoformat(),
                        "token_expires_at": expires_at,
                        "connected_at": now.isoformat(),
                        "permissions": short_data.get("permissions") or [],
                    },
                )
        if state_row.get("app_context") == "plug":
            from backend.tg.plug.database import update_creator
            update_creator(username, instagram_connected=True)
            return RedirectResponse(f"{settings.FRONTEND_URL}/plug/analytics")

        return _social_oauth_redirect(
            provider="instagram",
            client_id=client_id,
            status_value="success",
            state_row=state_row,
        )
    except (httpx.HTTPError, ValueError) as exc:
        print(f"[instagram] callback failed client={client_id}: {exc}", flush=True)
        return _social_oauth_redirect(
            provider="instagram",
            client_id=client_id,
            status_value="error",
            state_row=state_row,
        )


def _facebook_config_response(client_id: str) -> schemas.FacebookConfigResponse:
    client_config = get_facebook_app_config(client_id) or {}
    platform = _platform_app(client_config)
    connection = get_facebook_connection(client_id) or {}
    uses_platform = not (client_config.get("app_id") or "").strip() and bool(platform.get("app_id"))
    return schemas.FacebookConfigResponse(
        app_id=platform.get("app_id") or None,
        has_app_secret=bool(platform.get("app_secret")),
        uses_platform_app=uses_platform,
        redirect_uri=settings.FACEBOOK_REDIRECT_URI,
        connection=schemas.FacebookConnectionSummary(
            connected=bool(connection.get("access_token") and connection.get("facebook_user_id")),
            facebook_user_id=connection.get("facebook_user_id"),
            facebook_username=connection.get("facebook_username"),
            business_id=connection.get("business_id"),
            business_name=connection.get("business_name"),
            selected_page_id=connection.get("selected_page_id"),
            selected_page_name=connection.get("selected_page_name"),
        ),
    )


@router.post("/social.facebook-config.get", response_model=schemas.FacebookConfigResponse)
def facebook_config_get(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    return _facebook_config_response(body.client_id)


@router.post("/social.facebook-config.save", response_model=schemas.FacebookConfigResponse)
def facebook_config_save(
    body: schemas.FacebookConfigSaveRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    app_id = (body.app_id or "").strip()
    app_secret = (body.app_secret or "").strip()
    if not app_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Facebook App ID is required")
    save_facebook_app_config(
        body.client_id,
        {"app_id": app_id, "app_secret": app_secret or None},
    )
    return _facebook_config_response(body.client_id)


@router.post("/social.facebook.connect-url", response_model=schemas.FacebookConnectUrlResponse)
def facebook_connect_url(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    config = _platform_app(get_facebook_app_config(body.client_id))
    if not config.get("app_id") or not config.get("app_secret"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Facebook app credentials are not configured. Set PLUG_META_APP_ID and PLUG_META_APP_SECRET, or save this client's App ID and Secret.",
        )

    state = str(uuid.uuid4())
    save_facebook_oauth_state(
        state,
        {
            "client_id": body.client_id,
            "username": current_user["username"],
            "created_at": _now_iso(),
            **_oauth_return_payload(body),
        },
    )
    config_id = _fb_config_id()
    params = {
        "client_id": config["app_id"],
        "redirect_uri": settings.FACEBOOK_REDIRECT_URI,
        "state": state,
        "response_type": "code",
        # Always request the dependency scopes. When a valid Login config_id is set,
        # Meta uses the configuration's permission set; scopes are the fallback path.
        "scope": settings.FACEBOOK_OAUTH_SCOPES,
    }
    if config_id:
        params["config_id"] = config_id
        params["prompt"] = "login"
    version = _meta_graph_version()
    url = f"https://www.facebook.com/{version}/dialog/oauth?{urlencode(params)}"
    return schemas.FacebookConnectUrlResponse(authorization_url=url, state=state)


@router.get("/social.facebook.callback")
async def facebook_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error_message: str | None = Query(default=None),
):
    if error_message:
        return RedirectResponse(f"{settings.FRONTEND_URL}/clients?facebook_auth=error")
    if not code or not state:
        return RedirectResponse(f"{settings.FRONTEND_URL}/clients?facebook_auth=missing")

    state_row = pop_facebook_oauth_state(state)
    if not state_row:
        return RedirectResponse(f"{settings.FRONTEND_URL}/clients?facebook_auth=state")

    client_id = state_row.get("client_id")
    username = state_row.get("username")
    config = _platform_app(get_facebook_app_config(client_id))
    if not client_id or not username or not config.get("app_id") or not config.get("app_secret"):
        return _social_oauth_redirect(
            provider="facebook",
            client_id=client_id,
            status_value="config",
            state_row=state_row,
        )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            token_resp = await client.get(
                "https://graph.facebook.com/v18.0/oauth/access_token",
                params={
                    "client_id": config["app_id"],
                    "redirect_uri": settings.FACEBOOK_REDIRECT_URI,
                    "client_secret": config["app_secret"],
                    "code": code,
                },
            )
            token_resp.raise_for_status()
            token_data = token_resp.json()
            short_token = token_data.get("access_token")
            if not short_token:
                raise ValueError("Facebook did not return an access token")

            long_resp = await client.get(
                "https://graph.facebook.com/v18.0/oauth/access_token",
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": config["app_id"],
                    "client_secret": config["app_secret"],
                    "fb_exchange_token": short_token,
                },
            )
            long_resp.raise_for_status()
            long_data = long_resp.json()
            access_token = long_data.get("access_token") or short_token

            me_resp = await client.get(
                "https://graph.facebook.com/me",
                params={
                    "access_token": access_token,
                    "fields": "id,name",
                },
            )
            me_resp.raise_for_status()
            me_data = me_resp.json()

            # business_management: list businesses the token can access (required for
            # Login for Business / business-owned Pages, and for Meta Testing counters).
            businesses = await _facebook_list_businesses(client, access_token)
            business_id = businesses[0]["id"] if businesses else None
            business_name = businesses[0]["name"] if businesses else None

            # Resolve a real Page + Page token. Login for Business shares assets in Meta's
            # dialog; Plug must still pick a Page access token from /me/accounts.
            selected_page_id = None
            selected_page_name = None
            page_access_token = None
            pages_resp = await client.get(
                "https://graph.facebook.com/v18.0/me/accounts",
                params={
                    "access_token": access_token,
                    "fields": "id,name,access_token,tasks",
                },
            )
            if pages_resp.is_success:
                pages = (pages_resp.json() or {}).get("data") or []
                chosen = None
                for page in pages:
                    tasks = page.get("tasks") or []
                    if not page.get("id") or not page.get("access_token"):
                        continue
                    if not tasks or "CREATE_CONTENT" in tasks or "MANAGE" in tasks:
                        chosen = page
                        if "CREATE_CONTENT" in tasks:
                            break
                if chosen is None and pages:
                    chosen = next((p for p in pages if p.get("id") and p.get("access_token")), None)
                if chosen:
                    selected_page_id = str(chosen.get("id") or "") or None
                    selected_page_name = chosen.get("name")
                    page_access_token = chosen.get("access_token")
                    # Refuse to treat the Facebook user/system-user id as a Page.
                    if selected_page_id and selected_page_id == str(me_data.get("id") or ""):
                        selected_page_id = None
                        selected_page_name = None
                        page_access_token = None

            # pages_manage_posts cannot publish without pages_read_engagement.
            perms_resp = await client.get(
                "https://graph.facebook.com/v18.0/me/permissions",
                params={"access_token": access_token},
            )
            granted = _facebook_granted_permissions(
                perms_resp.json() if perms_resp.is_success else None
            )
            if "pages_read_engagement" not in granted:
                print(
                    f"[facebook] token missing pages_read_engagement "
                    f"client={client_id} granted={sorted(granted)}",
                    flush=True,
                )
                return _social_oauth_redirect(
                    provider="facebook",
                    client_id=client_id,
                    status_value="missing_pages_read_engagement",
                    state_row=state_row,
                )

        now = datetime.now(timezone.utc)
        expires_in = int(long_data.get("expires_in") or 5184000)
        expires_at = (now + timedelta(seconds=expires_in)).isoformat()

        save_facebook_connection(
            client_id,
            {
                "username": username,
                "facebook_user_id": me_data.get("id"),
                "facebook_username": me_data.get("name"),
                "business_id": business_id,
                "business_name": business_name,
                "selected_page_id": selected_page_id,
                "selected_page_name": selected_page_name,
                "page_access_token": page_access_token,
                "access_token": access_token,
                "token_type": "bearer",
                "token_issued_at": now.isoformat(),
                "token_expires_at": expires_at,
                "connected_at": now.isoformat(),
            },
        )
        return _social_oauth_redirect(
            provider="facebook",
            client_id=client_id,
            status_value="success",
            state_row=state_row,
        )
    except (httpx.HTTPError, ValueError) as exc:
        print(f"[facebook] callback failed client={client_id}: {exc}", flush=True)
        return _social_oauth_redirect(
            provider="facebook",
            client_id=client_id,
            status_value="error",
            state_row=state_row,
        )


@router.post("/social.facebook.pages.get")
async def facebook_pages_get(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    connection = get_facebook_connection(body.client_id) or {}
    access_token = connection.get("access_token")
    if not access_token:
        raise HTTPException(status_code=400, detail="Facebook not connected")

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            # Refresh business list (business_management) whenever Pages are loaded.
            businesses = await _facebook_list_businesses(client, access_token)
            if businesses and (
                connection.get("business_id") != businesses[0]["id"]
                or connection.get("business_name") != businesses[0]["name"]
            ):
                connection["business_id"] = businesses[0]["id"]
                connection["business_name"] = businesses[0]["name"]
                save_facebook_connection(body.client_id, connection)

            resp = await client.get(
                "https://graph.facebook.com/v18.0/me/accounts",
                params={
                    "access_token": access_token,
                    "fields": "id,name,access_token,tasks",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            pages = data.get("data", [])
            user_id = str(connection.get("facebook_user_id") or "")
            # Drop rows that are not usable Pages (no page token, or id == user id).
            pages = [
                p
                for p in pages
                if p.get("id")
                and p.get("access_token")
                and str(p.get("id")) != user_id
            ]
            return {"pages": pages, "businesses": businesses}
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to fetch Facebook pages: {exc}")


@router.post("/social.facebook.page.select", response_model=schemas.FacebookConfigResponse)
def facebook_page_select(
    body: schemas.FacebookPageSelectRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    connection = get_facebook_connection(body.client_id) or {}
    if not connection.get("access_token"):
        raise HTTPException(status_code=400, detail="Facebook not connected")
    page_id = str(body.page_id or "").strip()
    page_token = str(body.page_access_token or "").strip()
    if not page_id or not page_token:
        raise HTTPException(status_code=400, detail="Choose a Facebook Page that includes a Page access token.")
    if connection.get("facebook_user_id") and page_id == str(connection.get("facebook_user_id")):
        raise HTTPException(status_code=400, detail="That ID is not a Facebook Page. Refresh Pages and select the Page again.")

    connection["selected_page_id"] = page_id
    connection["selected_page_name"] = body.page_name
    connection["page_access_token"] = page_token
    save_facebook_connection(body.client_id, connection)

    return _facebook_config_response(body.client_id)


@router.post("/social.facebook.disconnect", response_model=schemas.FacebookConfigResponse)
def facebook_disconnect(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    save_facebook_connection(body.client_id, {})
    return _facebook_config_response(body.client_id)


@router.post("/social.instagram.disconnect", response_model=schemas.InstagramConfigResponse)
def instagram_disconnect(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    save_instagram_connection(body.client_id, {})
    return _instagram_config_response(body.client_id)


def _b64url_decode(value: str) -> bytes:
    padded = value + "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(padded.encode("utf-8"))


def _parse_meta_signed_request(signed_request: str, app_secret: str) -> dict:
    try:
        encoded_sig, payload = signed_request.split(".", 1)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid signed_request") from exc
    sig = _b64url_decode(encoded_sig)
    expected = hmac.new(app_secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=403, detail="Bad signed_request signature")
    try:
        data = json.loads(_b64url_decode(payload).decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid signed_request payload") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Invalid signed_request payload")
    return data


def _meta_app_secret() -> str:
    secret = _plug_meta_app_secret()
    if not secret:
        raise HTTPException(
            status_code=500,
            detail="PLUG_META_APP_SECRET is not configured",
        )
    return secret


def _clear_meta_connections_for_user(user_id: str) -> int:
    """Clear Instagram/Facebook OAuth secrets matching a Meta user id."""
    from backend.tg.database import project_secrets_col
    from backend.main.models import SecretKind

    uid = str(user_id or "").strip()
    if not uid:
        return 0
    cleared = 0
    query = {
        "kind": SecretKind.OAUTH.value,
        "provider": {"$in": ["instagram", "facebook"]},
        "$or": [
            {"external_account_id": uid},
            {"metadata.facebook_user_id": uid},
            {"metadata.tg_extra.facebook_user_id": uid},
            {"metadata.tg_extra.instagram_user_id": uid},
        ],
    }
    for doc in project_secrets_col().find(query):
        client_id = doc.get("project_id")
        provider = doc.get("provider")
        if not client_id or provider not in ("instagram", "facebook"):
            continue
        if provider == "instagram":
            save_instagram_connection(client_id, {})
        else:
            save_facebook_connection(client_id, {})
        cleared += 1
    return cleared


@router.post("/social.meta.deauthorize")
async def meta_deauthorize(request: Request):
    """Meta App Dashboard → Deauthorize Callback URL."""
    form = await request.form()
    signed = str(form.get("signed_request") or "").strip()
    if not signed:
        raise HTTPException(status_code=400, detail="signed_request required")
    data = _parse_meta_signed_request(signed, _meta_app_secret())
    user_id = str(data.get("user_id") or "")
    cleared = _clear_meta_connections_for_user(user_id)
    print(f"[meta] deauthorize user_id={user_id} cleared={cleared}", flush=True)
    return {"ok": True, "cleared": cleared}


@router.post("/social.meta.data-deletion")
async def meta_data_deletion(request: Request):
    """Meta App Dashboard → Data Deletion Request Callback URL."""
    from backend.main.db import get_db
    from backend.main.models import utc_now

    form = await request.form()
    signed = str(form.get("signed_request") or "").strip()
    if not signed:
        raise HTTPException(status_code=400, detail="signed_request required")
    data = _parse_meta_signed_request(signed, _meta_app_secret())
    user_id = str(data.get("user_id") or "")
    confirmation_code = secrets.token_urlsafe(16)
    _clear_meta_connections_for_user(user_id)
    get_db()["meta_data_deletion_requests"].insert_one(
        {
            "confirmation_code": confirmation_code,
            "user_id": user_id,
            "status": "received",
            "created_at": utc_now(),
        }
    )
    front = (settings.FRONTEND_URL or "").rstrip("/")
    status_url = f"{front}/data-deletion?code={confirmation_code}"
    return JSONResponse({"url": status_url, "confirmation_code": confirmation_code})


@router.post("/social.meta.data-deletion.status")
def meta_data_deletion_status(body: dict = Body(default=None)):
    from backend.main.db import get_db

    code = str((body or {}).get("code") or "").strip()
    if len(code) < 4:
        raise HTTPException(status_code=400, detail="confirmation code required")
    row = get_db()["meta_data_deletion_requests"].find_one(
        {"confirmation_code": code},
        {"_id": 0, "confirmation_code": 1, "status": 1, "created_at": 1},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Unknown confirmation code")
    return row


@router.post("/social.instagram.media.get", response_model=schemas.InstagramMediaResponse)
async def instagram_media_get(
    body: schemas.SocialInstagramMediaRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    media, references, next_cursor = await _fetch_instagram_media(body.client_id, limit=body.limit, after=body.after)
    return schemas.InstagramMediaResponse(
        media=[schemas.InstagramMediaItem(**item) for item in media],
        reference_media=[schemas.InstagramMediaItem(**item) for item in references],
        next_cursor=next_cursor,
    )


@router.post("/social.instagram.media.upload")
async def instagram_media_upload(
    client_id: str = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], client_id)
    
    if not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="File must be an image.")
        
    ext = mimetypes.guess_extension(file.content_type) or ".jpg"
    # Ensure supported extension
    if ext not in [".png", ".jpg", ".jpeg", ".webp"]:
        ext = ".jpg"
        
    filename = f"upload_{uuid.uuid4().hex}{ext}"
    content = await file.read()
    
    try:
        public_url = upload_bytes("uploads", filename, content, content_type=file.content_type)
        return {"url": public_url}
    except Exception as e:
        print(f"GCS upload failed: {e}. Falling back to local disk.")
        uploads_dir = SOCIAL_ASSETS_DIR / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        path = uploads_dir / filename
        with open(path, "wb") as f:
            f.write(content)
        base_url = settings.BASE_URL.rstrip('/')
        return {"url": f"{base_url}/social.asset/uploads/{filename}"}


@router.get("/social.asset/{file_path:path}")
def social_asset(file_path: str):
    allowed_exts = (".png", ".jpg", ".jpeg", ".webp")
    if ".." in file_path or not file_path.lower().endswith(allowed_exts):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    path = SOCIAL_ASSETS_DIR / file_path
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    
    ext = path.suffix.lower()
    media_type = "image/png" if ext == ".png" else "image/jpeg"
    if ext == ".webp":
        media_type = "image/webp"
        
    return FileResponse(path, media_type=media_type)


@router.post("/social.post-sources.get", response_model=schemas.SocialPostSourcesResponse)
def social_post_sources_get(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    client = _require_client(current_user["username"], body.client_id)
    suggestions = _current_suggestions(client)
    return schemas.SocialPostSourcesResponse(
        client_id=body.client_id,
        scripts_generated_at=suggestions.get("scripts_generated_at"),
        scripted_items=[schemas.SocialScriptedItem(**item) for item in _scripted_items(client)],
        recommended_keywords=[
            schemas.SocialKeywordItem(**item)
            for item in profession_for(body.client_id, current_user["username"]).pick_static_keywords(client)
        ],
    )


@router.post("/social.keywords.pick", response_model=schemas.SocialKeywordPickResponse)
def social_keywords_pick(
    body: schemas.SocialKeywordPickRequest,
    current_user: dict = Depends(get_current_user),
):
    client = _require_client(current_user["username"], body.client_id)
    profession = profession_for(body.client_id, current_user["username"])
    keywords = profession.pick_static_keywords(client)
    if getattr(profession, "key", "") == "creator":
        if not keywords:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No keywords yet. Refresh topics in Settings first.",
            )
        selected = profession.sample_static_keywords(keywords, body.count)
    else:
        if not keywords:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No recommendation keywords found with score >= 50.",
            )
        selected = _weighted_sample(keywords, body.count)
    return schemas.SocialKeywordPickResponse(
        selected_keywords=[
            schemas.SocialKeywordItem(**item) for item in selected
        ]
    )


@router.post("/social.posts.source.get", response_model=schemas.SocialPostVersionsResponse)
def social_posts_source_get(
    body: schemas.SocialPostVersionsRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    posts = _posts_for_source(body)
    current = _current_version(posts)
    return schemas.SocialPostVersionsResponse(
        posts=[_coerce_social_draft(post) for post in posts],
        current_post=_coerce_social_draft(current) if current else None,
    )


@router.post("/social.post.select", response_model=schemas.SocialPostVersionsResponse)
def social_post_select(
    body: schemas.SocialPostActionRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    post = fetch_social_post(body.post_id)
    if not post or post.get("client_id") != body.client_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated post not found")
    selected = mark_social_post_selected(body.post_id)
    if not selected:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated post not found")
    source_body = schemas.SocialPostVersionsRequest(
        client_id=body.client_id,
        source_type=selected.get("source_type") or "manual_pick",
        content_plan_item_id=selected.get("content_plan_item_id"),
        topic_id=selected.get("topic_id"),
    )
    posts = _posts_for_source(source_body)
    current = _current_version(posts)
    return schemas.SocialPostVersionsResponse(
        posts=[_coerce_social_draft(post) for post in posts],
        current_post=_coerce_social_draft(current) if current else None,
    )


@router.post("/social.post.delete", response_model=schemas.SocialPostVersionsResponse)
def social_post_delete(
    body: schemas.SocialPostActionRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    post = fetch_social_post(body.post_id)
    if not post or post.get("client_id") != body.client_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated post not found")
    source_body = schemas.SocialPostVersionsRequest(
        client_id=body.client_id,
        source_type=post.get("source_type") or "manual_pick",
        content_plan_item_id=post.get("content_plan_item_id"),
        topic_id=post.get("topic_id"),
    )
    deleted = delete_social_post(body.post_id)
    if deleted:
        _remove_local_social_asset(deleted)
    posts = _posts_for_source(source_body)
    current = _current_version(posts)
    return schemas.SocialPostVersionsResponse(
        posts=[_coerce_social_draft(row) for row in posts],
        current_post=_coerce_social_draft(current) if current else None,
    )


@router.post("/social.post-draft.generate", response_model=schemas.SocialPostDraftResponse)
async def social_post_draft_generate(
    body: schemas.SocialPostDraftGenerateRequest,
    current_user: dict = Depends(get_current_user),
):
    client = _require_client(current_user["username"], body.client_id)
    source_type = (body.source_type or "").strip()
    script = None
    topic_id = None
    topic_text = None
    content_plan_item_id = None
    generation_origin = None
    festive_prompt = body.custom_prompt
    has_upload_refs = bool(
        (body.reference_image_urls or "").strip() or (body.reference_media_ids or [])
    )
    # Idea/festival can generate without past IG style posts (text-to-image fallback).
    allow_empty_refs = source_type in {"idea", "festival"}

    if source_type == "script":
        _require_instagram_connection(body.client_id)
        if not body.content_plan_item_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Select a script first")
        match = next(
            (item for item in _scripted_items(client) if item["id"] == body.content_plan_item_id),
            None,
        )
        if not match:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Script item not found")
        script = match.get("script")
        topic_id = match.get("topic_id")
        topic_text = match.get("topic_text")
        content_plan_item_id = match.get("id")
    elif source_type in {"smart_pick", "manual_pick"}:
        _require_instagram_connection(body.client_id)
        if not body.topic_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Select a keyword first")
        match = next((item for item in profession_for(body.client_id, current_user["username"]).pick_static_keywords(client) if item["topic_id"] == body.topic_id), None)
        if not match:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Keyword not found")
        topic_id = match.get("topic_id")
        topic_text = match.get("topic_text")
        scripted_match = next((item for item in _scripted_items(client) if item.get("topic_id") == topic_id), None)
        if scripted_match:
            script = scripted_match.get("script")
            content_plan_item_id = scripted_match.get("id")
    elif source_type == "festival":
        custom_prompt = (body.custom_prompt or "").strip()
        incoming_topic_id = (body.topic_id or "").strip()
        is_regenerate = bool(incoming_topic_id)
        if not is_regenerate and not custom_prompt:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Enter festival instructions first.",
            )
        if is_regenerate:
            topic_id = incoming_topic_id
            topic_text = (body.topic_text or custom_prompt or "Festive Post").strip()
            # Keep origin so regenerate stays in Auto vs Manual section without parsing ids.
            generation_origin = _festival_origin_for_topic(topic_id, body.generation_origin)
        else:
            topic_id = f"festival_manual_{uuid.uuid4()}"
            topic_text = custom_prompt
            generation_origin = ORIGIN_MANUAL_FESTIVAL
        festive_prompt = custom_prompt or f"Create a very engaging and celebratory post for {topic_text}."
    elif source_type == "idea":
        # Freeform Create Post pipeline (plan → resources → AI generate).
        topic_text = (body.topic_text or body.custom_prompt or "").strip()
        if not topic_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Add a short idea for the post first.",
            )
        topic_id = (body.topic_id or "").strip() or f"idea_{uuid.uuid4()}"
        kind = (body.post_kind or "post").strip()
        festive_prompt = (
            (body.custom_prompt or "").strip()
            or f"Create a clear Instagram static post. Kind: {kind}. Idea: {topic_text}."
        )
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid source type")

    post_id = f"social:{uuid.uuid4()}"
    media: list[dict] = []
    auto_references: list[dict] = []
    ig_conn = get_instagram_connection(body.client_id) or {}
    if ig_conn.get("access_token") and ig_conn.get("instagram_user_id"):
        try:
            media, auto_references, _ = await _fetch_instagram_media(body.client_id)
        except HTTPException as exc:
            # Idea/festival can still generate without style refs; other sources need media.
            if not allow_empty_refs and not has_upload_refs:
                raise
            print(f"[social.post-draft.generate] IG media fetch skipped: {exc.detail}", flush=True)
    elif not allow_empty_refs and not has_upload_refs:
        _require_instagram_connection(body.client_id)

    references = []
    if body.reference_media_ids or body.reference_image_urls:
        if body.reference_media_ids:
            for m in media:
                if m["id"] in body.reference_media_ids:
                    references.append({**m, "selected_as_reference": True})
        if body.reference_image_urls:
            urls = [url.strip() for url in body.reference_image_urls.split(",") if url.strip()]
            for url in urls:
                references.append({"id": str(uuid.uuid4()), "media_url": url, "selected_as_reference": True})
    else:
        references = auto_references

    if not references and not allow_empty_refs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No suitable static Instagram posts found for style references. Upload an image in Resources, or connect Instagram with past posts.",
        )
    brief_prompt = festive_prompt if source_type in {"festival", "idea"} else body.custom_prompt
    brief = await profession_for(body.client_id, current_user["username"]).build_static_brief(
        client=client, 
        topic_text=topic_text or "Untitled", 
        script=script, 
        custom_prompt=brief_prompt,
        festive=source_type == "festival",
    )
    image_url, image_payload = await _generate_social_image(
        client=client,
        brief=brief,
        references=references,
        post_id=post_id,
        custom_prompt=brief_prompt,
    )
    payload = {
            "client_id": body.client_id,
            "platform": "instagram",
            "source_type": source_type,
            "topic_id": topic_id,
            "topic_text": topic_text or "Untitled",
            "content_plan_item_id": content_plan_item_id,
            "brief": brief,
            "image_status": "ready",
            "image_model": settings.OPENAI_IMAGE_MODEL,
            "image_url": image_url,
            "reference_media_ids": [ref.get("id") for ref in references if ref.get("id")],
            "reference_media": references,
            "openai_image_usage": image_payload.get("usage"),
            "instagram_media_count": len(media),
            "status": "draft",
            "publish_status": "draft",
            "publish_targets": ["instagram"],
            "queue_order": None,
            "scheduled_at": None,
            "post_kind": (body.post_kind or None),
            "created_at": _now_iso(),
        }
    if generation_origin:
        # Extra metadata for Festive Posts sections (UI does not parse topic_id).
        payload["generation_origin"] = generation_origin
    post = save_social_post(post_id, payload)
    post = mark_social_post_selected(post_id) or post
    return schemas.SocialPostDraftResponse(post=_coerce_social_draft(post))


async def _wait_instagram_container_ready(
    http_client: httpx.AsyncClient,
    creation_id: str,
    access_token: str,
    *,
    connection: dict | None = None,
    timeout_sec: float = 180,
) -> None:
    """Poll the media container until Instagram finishes processing (same as reels)."""
    import time

    deadline = time.time() + timeout_sec
    last_body = ""
    while time.time() < deadline:
        resp = await http_client.get(
            ig_graph_url(connection, f"/{creation_id}"),
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=30.0,
        )
        last_body = (resp.text or "")[:400] or f"HTTP {resp.status_code}"
        if resp.is_success:
            code = str((resp.json() or {}).get("status_code") or "")
            if code == "FINISHED":
                return
            if code == "ERROR":
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Instagram media processing failed: {last_body}",
                )
        await asyncio.sleep(3)
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"Instagram media was not ready in time: {last_body}",
    )


async def _instagram_permalink(
    http_client,
    ig_post_id: str,
    access_token: str,
    *,
    connection: dict | None = None,
) -> str:
    """Instagram often needs a moment after media_publish before permalink is readable."""
    if not ig_post_id:
        return ""
    last_body = ""
    for attempt in range(12):
        resp = await http_client.get(
            ig_graph_url(connection, f"/{ig_post_id}"),
            params={"fields": "permalink", "access_token": access_token},
            timeout=30.0,
        )
        last_body = (resp.text or "")[:400] or f"HTTP {resp.status_code}"
        if resp.is_success:
            permalink = str((resp.json() or {}).get("permalink") or "").strip()
            if permalink:
                return permalink
        if attempt < 11:
            await asyncio.sleep(2.5)
    print(f"[instagram] permalink missing for {ig_post_id}: {last_body}", flush=True)
    return ""


@router.post("/social.post.publish")
async def social_post_publish(
    request: Request,
    body: schemas.SocialPostPublishRequest,
    current_user: dict = Depends(get_current_user),
):
    client = _require_client(current_user["username"], body.client_id)
    
    if not body.targets:
        body.targets = ["instagram"]
    if "instagram" in body.targets and len(body.caption or "") > IG_CAPTION_MAX:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Caption must be {IG_CAPTION_MAX} characters or fewer for Instagram.",
        )
        
    if "instagram" in body.targets:
        _require_instagram_connection(body.client_id)
    if "facebook" in body.targets:
        conn = get_facebook_connection(body.client_id)
        if not conn or not conn.get("access_token") or not conn.get("selected_page_id"):
            raise HTTPException(status_code=400, detail="Facebook Page is not connected.")
    if "gbp" in body.targets:
        from backend.tg.database import get_gbp_connection

        gbp_conn = get_gbp_connection(body.client_id)
        if not gbp_conn or gbp_conn.get("status") == "expired":
            raise HTTPException(status_code=400, detail="Google Business Profile is not connected.")
    
    post = fetch_social_post(body.post_id)
    if not post or post.get("client_id") != body.client_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated post not found")
        
    image_url_path = post.get("image_url")
    if not image_url_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Post does not have an image yet")
        
    base_url = settings.BASE_URL.rstrip("/")
    full_image_url = _public_social_image_url(image_url_path, base_url=base_url)
    if not image_url_path.startswith("http"):
        # Bypass for local development using catbox.moe
        if "ngrok" in base_url or "localhost" in base_url:
            local_path = Path("social_assets") / Path(image_url_path).name
            if local_path.exists():
                async with httpx.AsyncClient() as c:
                    with open(local_path, "rb") as f:
                        up_resp = await c.post(
                            "https://catbox.moe/user/api.php",
                            data={"reqtype": "fileupload"},
                            files={"fileToUpload": f},
                            timeout=30.0
                        )
                        if up_resp.is_success and up_resp.text.startswith("http"):
                            full_image_url = up_resp.text.strip()
        
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as http_client:
        ig_post_id = None
        fb_post_id = None
        ig_permalink = ""
        fb_permalink = ""
        gbp_post_name = None
        gbp_search_url = None
        gbp_summary = None
        
        if "instagram" in body.targets:
            conn = await _refresh_instagram_token_if_needed(
                body.client_id,
                _require_instagram_connection(body.client_id),
            )
            access_token = conn["access_token"]
            ig_user_id = conn["instagram_user_id"]
            
            media_resp = await http_client.post(
                ig_graph_url(conn, f"/{ig_user_id}/media"),
                data={
                    "image_url": full_image_url,
                    "caption": body.caption,
                    "access_token": access_token,
                },
            )
            if not media_resp.is_success:
                if _instagram_auth_failure(media_resp):
                    raise HTTPException(
                        status_code=400,
                        detail="Instagram token expired. Reconnect Instagram from Connections.",
                    )
                raise HTTPException(status_code=502, detail=f"Instagram media upload failed: {media_resp.text[:500]}")
                
            creation_id = media_resp.json().get("id")
            if not creation_id:
                raise HTTPException(status_code=502, detail="Instagram media upload failed: No creation ID returned.")

            await _wait_instagram_container_ready(
                http_client, creation_id, access_token, connection=conn
            )

            max_retries = 3
            for attempt in range(max_retries):
                publish_resp = await http_client.post(
                    ig_graph_url(conn, f"/{ig_user_id}/media_publish"),
                    data={
                        "creation_id": creation_id,
                        "access_token": access_token,
                    },
                )
                if publish_resp.is_success:
                    break
                try:
                    err_data = publish_resp.json().get("error", {})
                    if err_data.get("code") == 9007 or err_data.get("error_subcode") == 2207027:
                        if attempt < max_retries - 1:
                            await asyncio.sleep(3)
                            continue
                except Exception:
                    pass
                break
                
            if not publish_resp.is_success:
                raise HTTPException(status_code=502, detail=f"Instagram publish failed: {publish_resp.text[:500]}")
            ig_post_id = publish_resp.json().get("id")
            if ig_post_id:
                ig_permalink = await _instagram_permalink(
                    http_client, ig_post_id, access_token, connection=conn
                )

        if "facebook" in body.targets:
            fb_conn = get_facebook_connection(body.client_id) or {}
            fb_access_token = (fb_conn.get("page_access_token") or "").strip()
            page_id = (fb_conn.get("selected_page_id") or "").strip()
            user_token = (fb_conn.get("access_token") or "").strip()
            if not page_id:
                raise HTTPException(
                    status_code=400,
                    detail="Facebook Page is not selected. Open Connections → Facebook and select a Page.",
                )

            async def _refresh_page_token_from_accounts() -> tuple[str, str]:
                if not user_token:
                    return page_id, fb_access_token
                accounts_resp = await http_client.get(
                    "https://graph.facebook.com/v18.0/me/accounts",
                    params={
                        "access_token": user_token,
                        "fields": "id,name,access_token,tasks",
                    },
                )
                if not accounts_resp.is_success:
                    print(
                        f"[facebook] me/accounts refresh failed: {(accounts_resp.text or '')[:400]}",
                        flush=True,
                    )
                    return page_id, fb_access_token
                pages = (accounts_resp.json() or {}).get("data") or []
                match = next((p for p in pages if str(p.get("id") or "") == page_id and p.get("access_token")), None)
                if match is None and len(pages) == 1 and pages[0].get("access_token"):
                    match = pages[0]
                if not match:
                    return page_id, fb_access_token
                new_id = str(match.get("id") or page_id)
                new_token = str(match.get("access_token") or "")
                if new_token and (new_token != fb_access_token or new_id != page_id):
                    fb_conn["selected_page_id"] = new_id
                    fb_conn["selected_page_name"] = match.get("name") or fb_conn.get("selected_page_name")
                    fb_conn["page_access_token"] = new_token
                    save_facebook_connection(body.client_id, fb_conn)
                    print(
                        f"[facebook] refreshed page token page={new_id} name={match.get('name')}",
                        flush=True,
                    )
                return new_id, new_token or fb_access_token

            # Stale Page tokens are common after Login for Business reconnect.
            if fb_access_token:
                probe = await http_client.get(
                    f"https://graph.facebook.com/v18.0/{page_id}",
                    params={"fields": "id,name", "access_token": fb_access_token},
                )
                if not probe.is_success:
                    print(
                        f"[facebook] page probe failed page={page_id}: {(probe.text or '')[:400]}",
                        flush=True,
                    )
                    page_id, fb_access_token = await _refresh_page_token_from_accounts()
            else:
                page_id, fb_access_token = await _refresh_page_token_from_accounts()

            if not page_id or not fb_access_token:
                raise HTTPException(
                    status_code=400,
                    detail="Facebook Page is not fully connected. Reconnect Facebook and select a Page.",
                )

            fb_resp = await http_client.post(
                f"https://graph.facebook.com/v18.0/{page_id}/photos",
                data={
                    "url": full_image_url,
                    "message": body.caption,
                    "access_token": fb_access_token,
                    "published": "true",
                },
            )
            if not fb_resp.is_success:
                err_body = (fb_resp.text or "")[:500]
                print(
                    f"[facebook] publish failed page={page_id} image={full_image_url[:120]}: {err_body}",
                    flush=True,
                )
                # One retry after forcing a token refresh from /me/accounts.
                page_id, fb_access_token = await _refresh_page_token_from_accounts()
                if fb_access_token:
                    fb_resp = await http_client.post(
                        f"https://graph.facebook.com/v18.0/{page_id}/photos",
                        data={
                            "url": full_image_url,
                            "message": body.caption,
                            "access_token": fb_access_token,
                            "published": "true",
                        },
                    )
                    err_body = (fb_resp.text or "")[:500] if not fb_resp.is_success else ""
                if not fb_resp.is_success:
                    raise HTTPException(
                        status_code=502,
                        detail=_facebook_publish_error_detail(err_body, page_id=page_id),
                    )
            fb_post_id = fb_resp.json().get("id")
            if fb_post_id:
                permalink_resp = await http_client.get(
                    f"https://graph.facebook.com/v18.0/{fb_post_id}",
                    params={"fields": "permalink_url", "access_token": fb_access_token},
                )
                if permalink_resp.is_success:
                    fb_permalink = (permalink_resp.json() or {}).get("permalink_url") or ""
                if not fb_permalink:
                    if "_" in str(fb_post_id):
                        fb_permalink = f"https://www.facebook.com/{fb_post_id}"
                    else:
                        fb_permalink = f"https://www.facebook.com/{page_id}_{fb_post_id}"

        if "gbp" in body.targets:
            gbp_result = _publish_gbp_standard(body.client_id, body.caption, full_image_url)
            gbp_post_name = gbp_result.get("gbp_post_name")
            gbp_search_url = gbp_result.get("gbp_search_url")
            gbp_summary = gbp_result.get("summary")
    
    post["publish_status"] = "published"
    post["publish_targets"] = body.targets
    if ig_post_id:
        post["instagram_post_id"] = ig_post_id
        post["instagram_permalink"] = ig_permalink or post.get("instagram_permalink")
    if fb_post_id:
        post["facebook_post_id"] = fb_post_id
        post["facebook_permalink"] = fb_permalink or post.get("facebook_permalink")
    if "gbp" in body.targets:
        if gbp_post_name:
            post["gbp_post_name"] = gbp_post_name
        if gbp_search_url:
            post["gbp_search_url"] = gbp_search_url
        if gbp_summary:
            post["gbp_summary"] = gbp_summary
    save_social_post(body.post_id, post)

    from backend.tg.routes.tracker import sync_social_publish_to_tracker
    sync_social_publish_to_tracker(
        body.client_id,
        {**post, "id": body.post_id},
        year=body.year,
        month=body.month,
        week=body.week,
    )
    
    schedule = fetch_social_schedule(body.client_id)
    if schedule:
        from datetime import datetime, timezone
        schedule["last_posted_date"] = datetime.now(timezone.utc).isoformat()
        save_social_schedule(body.client_id, schedule)
        
    return {
        "status": "published",
        "instagram_post_id": ig_post_id,
        "facebook_post_id": fb_post_id,
        "instagram_permalink": ig_permalink or None,
        "facebook_permalink": fb_permalink or None,
        "gbp_post_name": gbp_post_name,
        "gbp_search_url": gbp_search_url,
        "gbp_summary": gbp_summary,
    }

@router.post("/social.schedule.save", response_model=schemas.SocialScheduleResponse)
async def social_schedule_save(
    body: schemas.SocialScheduleSaveRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    existing = fetch_social_schedule(body.client_id) or {}
    doc = {
        "frequency": body.frequency,
        "selected_days": body.selected_days,
        "auto_fallback": body.auto_fallback,
        "facebook_auto_publish": body.facebook_auto_publish,
        "festive_auto_publish": body.festive_auto_publish,
        "festive_facebook_auto_publish": body.festive_facebook_auto_publish,
        "posts_per_day": body.posts_per_day,
    }
    if "last_posted_date" in existing:
        doc["last_posted_date"] = existing["last_posted_date"]
    save_social_schedule(body.client_id, doc)
    return schemas.SocialScheduleResponse(**doc)

@router.post("/social.schedule.get", response_model=schemas.SocialScheduleResponse)
async def social_schedule_get(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    doc = fetch_social_schedule(body.client_id) or {}
    # Drop Beacon/Mongo-only keys that aren't on SocialScheduleResponse
    allowed = schemas.SocialScheduleResponse.model_fields.keys()
    payload = {k: doc[k] for k in allowed if k in doc}
    return schemas.SocialScheduleResponse(**payload)

@router.post("/social.post.queue.add", response_model=schemas.SocialPostDraftResponse)
async def social_post_queue_add(
    body: schemas.SocialPostQueueAddRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    post = fetch_social_post(body.post_id)
    if not post or post.get("client_id") != body.client_id:
        raise HTTPException(status_code=404, detail="Post not found")
    
    queued_posts = fetch_scheduled_posts(body.client_id)
    max_order = max([p.get("queue_order", 0) for p in queued_posts] + [0])
    
    post["publish_status"] = "scheduled"
    post["publish_targets"] = body.targets
    post["queue_order"] = max_order + 1
    if body.scheduled_at:
        post["scheduled_at"] = _normalize_scheduled_at_ist(body.scheduled_at)
    post = save_social_post(body.post_id, post)
    return schemas.SocialPostDraftResponse(post=_coerce_social_draft(post))


@router.post("/social.post.schedule-time", response_model=schemas.SocialPostDraftResponse)
async def social_post_schedule_time(
    body: schemas.SocialPostScheduleTimeRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    post = fetch_social_post(body.post_id)
    if not post or post.get("client_id") != body.client_id:
        raise HTTPException(status_code=404, detail="Post not found")
    when = _normalize_scheduled_at_ist(body.scheduled_at)
    if not when:
        raise HTTPException(status_code=400, detail="scheduled_at is required")
    post["scheduled_at"] = when
    post["publish_status"] = "scheduled"
    if not post.get("queue_order"):
        queued_posts = fetch_scheduled_posts(body.client_id)
        max_order = max([p.get("queue_order", 0) for p in queued_posts] + [0])
        post["queue_order"] = max_order + 1
    if not post.get("publish_targets"):
        post["publish_targets"] = ["instagram"]
    post = save_social_post(body.post_id, post)
    return schemas.SocialPostDraftResponse(post=_coerce_social_draft(post))


@router.post("/social.post-draft.manual", response_model=schemas.SocialPostDraftResponse)
async def social_post_draft_manual(
    body: schemas.SocialPostManualDraftRequest,
    current_user: dict = Depends(get_current_user),
):
    """Designer / upload path: save caption + artwork without AI image generation."""
    _require_client(current_user["username"], body.client_id)
    topic_text = (body.topic_text or "").strip()
    caption = (body.caption or "").strip()
    image_url = (body.image_url or "").strip()
    if not topic_text or not caption or not image_url:
        raise HTTPException(status_code=400, detail="topic_text, caption, and image_url are required")
    post_id = f"social:{uuid.uuid4()}"
    brief = {
        "headline": (body.headline or topic_text)[:80],
        "subheadline": (body.subheadline or "")[:120],
        "supporting_text": "",
        "caption": caption,
        "cta": (body.cta or "")[:80],
    }
    payload = {
        "client_id": body.client_id,
        "platform": "instagram",
        "source_type": "idea",
        "topic_id": f"idea_manual_{uuid.uuid4()}",
        "topic_text": topic_text,
        "content_plan_item_id": None,
        "brief": brief,
        "image_status": "ready",
        "image_model": None,
        "image_url": image_url,
        "reference_media_ids": [],
        "status": "draft",
        "publish_status": "draft",
        "publish_targets": body.publish_targets or ["instagram"],
        "queue_order": None,
        "scheduled_at": None,
        "post_kind": body.post_kind,
        "created_at": _now_iso(),
        "is_selected": True,
        "selected_at": _now_iso(),
    }
    post = save_social_post(post_id, payload)
    return schemas.SocialPostDraftResponse(post=_coerce_social_draft(post))


@router.post("/social.post.queue.add_bulk", response_model=schemas.SocialPostVersionsResponse)
async def social_post_queue_add_bulk(
    body: schemas.SocialPostQueueAddBulkRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    
    queued_posts = fetch_scheduled_posts(body.client_id)
    max_order = max([p.get("queue_order", 0) for p in queued_posts] + [0])
    
    updated_posts = []
    for post_id in body.post_ids:
        post = fetch_social_post(post_id)
        if not post or post.get("client_id") != body.client_id:
            continue
        max_order += 1
        post["publish_status"] = "scheduled"
        post["publish_targets"] = body.targets
        post["queue_order"] = max_order
        post = save_social_post(post_id, post)
        updated_posts.append(post)
        
    return schemas.SocialPostVersionsResponse(posts=[schemas.SocialPostDraft(**p) for p in updated_posts])


@router.post("/social.post.targets.update", response_model=schemas.SocialPostDraftResponse)
async def social_post_targets_update(
    body: schemas.SocialPostTargetsUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    post = fetch_social_post(body.post_id)
    if not post or post.get("client_id") != body.client_id:
        raise HTTPException(status_code=404, detail="Post not found")
        
    post["publish_targets"] = body.targets
    
    # If no targets are left, we remove it from queue and set to draft
    if not body.targets:
        post["publish_status"] = "draft"
        post["queue_order"] = None
    elif post.get("publish_status") != "scheduled":
        # If adding targets to a draft, ensure it gets a queue_order
        post["publish_status"] = "scheduled"
        if not post.get("queue_order"):
            queued_posts = fetch_scheduled_posts(body.client_id)
            max_order = max([p.get("queue_order", 0) for p in queued_posts] + [0])
            post["queue_order"] = max_order + 1
            
    post = save_social_post(body.post_id, post)
    return schemas.SocialPostDraftResponse(post=schemas.SocialPostDraft(**post))

def _coerce_social_draft(p: dict) -> schemas.SocialPostDraft:
    """Normalize Beacon/migrated social post docs into TG SocialPostDraft."""
    brief = p.get("brief") or {}
    if not isinstance(brief, dict):
        brief = {}
    brief_model = schemas.SocialPostBrief(
        headline=str(brief.get("headline") or ""),
        subheadline=str(brief.get("subheadline") or ""),
        supporting_text=str(brief.get("supporting_text") or ""),
        caption=str(brief.get("caption") or ""),
        cta=str(brief.get("cta") or ""),
    )
    created = p.get("created_at")
    if hasattr(created, "isoformat"):
        created = created.isoformat()
    created = str(created or "")
    topic_text = (
        p.get("topic_text")
        or brief.get("headline")
        or brief.get("caption")
        or p.get("topic_id")
        or ""
    )
    external = p.get("external_ids") or {}
    return schemas.SocialPostDraft(
        id=str(p.get("id") or ""),
        client_id=str(p.get("client_id") or p.get("project_id") or ""),
        platform=str(p.get("platform") or "instagram"),
        source_type=str(p.get("source_type") or "keyword"),
        topic_id=p.get("topic_id"),
        topic_text=str(topic_text),
        content_plan_item_id=p.get("content_plan_item_id") or p.get("plan_item_id"),
        brief=brief_model,
        image_status=str(p.get("image_status") or ("ready" if p.get("image_url") else "pending")),
        image_model=p.get("image_model"),
        image_url=p.get("image_url"),
        reference_media_ids=list(p.get("reference_media_ids") or []),
        status=str(p.get("status") or "draft"),
        is_selected=bool(p.get("is_selected")),
        selected_at=p.get("selected_at"),
        created_at=created,
        publish_status=str(p.get("publish_status") or p.get("status") or "draft"),
        publish_targets=list(p.get("publish_targets") or ["instagram"]),
        queue_order=p.get("queue_order"),
        scheduled_at=p.get("scheduled_at"),
        video_url=p.get("video_url"),
        media_type=p.get("media_type"),
        generation_origin=p.get("generation_origin"),
        post_kind=p.get("post_kind"),
        instagram_post_id=p.get("instagram_post_id") or external.get("instagram"),
        facebook_post_id=p.get("facebook_post_id") or external.get("facebook"),
        instagram_permalink=p.get("instagram_permalink") or external.get("instagram_permalink"),
        facebook_permalink=p.get("facebook_permalink") or external.get("facebook_permalink"),
    )


@router.post("/social.post.queue.list", response_model=schemas.SocialPostVersionsResponse)
async def social_post_queue_list(
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    queued = fetch_scheduled_posts(body.client_id)
    return schemas.SocialPostVersionsResponse(
        posts=[_coerce_social_draft(p) for p in queued]
    )

@router.post("/social.post.queue.remove", response_model=schemas.SocialPostDraftResponse)
async def social_post_queue_remove(
    body: schemas.SocialPostQueueRemoveRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    post = fetch_social_post(body.post_id)
    if not post or post.get("client_id") != body.client_id:
        raise HTTPException(status_code=404, detail="Post not found")
        
    post["publish_status"] = "draft"
    post["queue_order"] = None
    post = save_social_post(body.post_id, post)
    return schemas.SocialPostDraftResponse(post=schemas.SocialPostDraft(**post))

@router.post("/social.post.queue.reorder")
async def social_post_queue_reorder(
    body: schemas.SocialPostQueueReorderRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    for index, pid in enumerate(body.ordered_post_ids):
        post = fetch_social_post(pid)
        if post and post.get("client_id") == body.client_id:
            post["queue_order"] = index + 1
            save_social_post(pid, post)
    return {"status": "ok"}

@router.post("/social.post.queue.edit", response_model=schemas.SocialPostDraftResponse)
async def social_post_queue_edit(
    body: schemas.SocialPostQueueEditRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    post = fetch_social_post(body.post_id)
    if not post or post.get("client_id") != body.client_id:
        raise HTTPException(status_code=404, detail="Post not found")
        
    if "brief" not in post:
        post["brief"] = {}
    if len(body.caption or "") > IG_CAPTION_MAX:
        raise HTTPException(
            status_code=400,
            detail=f"Caption must be {IG_CAPTION_MAX} characters or fewer for Instagram.",
        )
    post["brief"]["caption"] = body.caption
    post = save_social_post(body.post_id, post)
    return schemas.SocialPostDraftResponse(post=schemas.SocialPostDraft(**post))

@router.post("/social.festivals.get", response_model=schemas.SocialPostVersionsResponse)
async def social_festivals_get(
    body: schemas.SocialInstagramMediaRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_client(current_user["username"], body.client_id)
    # Fetch all drafts where source_type == 'festival'
    query = {"client_id": body.client_id, "source_type": "festival"}
    from backend.tg.database import _use_mongo, _mdb, COL_SOCIAL_POSTS, _strip_mongo_id, _load_file
    posts = []
    if _use_mongo():
        cursor = _mdb()[COL_SOCIAL_POSTS].find(
            query, {"image_generation_payload": 0}
        ).sort("created_at", -1)
        for doc in cursor:
            posts.append({"id": doc["_id"], **_strip_mongo_id(doc)})
    else:
        all_posts = (_load_file().get(COL_SOCIAL_POSTS) or {}).values()
        for post in all_posts:
            if isinstance(post, dict) and post.get("client_id") == body.client_id and post.get("source_type") == "festival":
                posts.append({"id": post["id"], **post})
        posts.sort(key=lambda x: x.get("created_at") or "", reverse=True)
        
    return schemas.SocialPostVersionsResponse(
        posts=[schemas.SocialPostDraft(**p) for p in posts],
        current_post=None
    )


@router.post("/social.festivals.upload", response_model=schemas.SocialPostDraftResponse)
async def social_festivals_upload(
    body: schemas.SocialFestivalUploadRequest,
    current_user: dict = Depends(get_current_user),
):
    """Save a manual festive draft from uploaded artwork. Caption is generated like Generate."""
    client = _require_client(current_user["username"], body.client_id)
    custom_prompt = (body.custom_prompt or "").strip()
    image_url = (body.image_url or "").strip()
    if not custom_prompt:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter festival instructions first.",
        )
    if not image_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Upload an image first.",
        )
    topic_id = f"festival_manual_{uuid.uuid4()}"
    brief = await profession_for(body.client_id, current_user["username"]).build_static_brief(
        client=client,
        topic_text=custom_prompt,
        script=None,
        custom_prompt=custom_prompt,
        festive=True,
    )
    if not isinstance(brief, dict):
        brief = {}
    # Keep the draft publishable if caption generation returns empty.
    if not str(brief.get("caption") or "").strip():
        brief = {
            "headline": str(brief.get("headline") or custom_prompt)[:80],
            "subheadline": str(brief.get("subheadline") or ""),
            "supporting_text": str(brief.get("supporting_text") or ""),
            "caption": custom_prompt,
            "cta": str(brief.get("cta") or ""),
        }
    post_id = f"social:{uuid.uuid4()}"
    payload = {
        "client_id": body.client_id,
        "platform": "instagram",
        "source_type": "festival",
        "topic_id": topic_id,
        "topic_text": custom_prompt,
        "content_plan_item_id": None,
        "brief": brief,
        "image_status": "ready",
        "image_model": "upload",
        "image_url": image_url,
        "reference_media_ids": [],
        "status": "draft",
        "publish_status": "draft",
        "publish_targets": ["instagram"],
        "queue_order": None,
        "scheduled_at": None,
        "created_at": _now_iso(),
        "generation_origin": ORIGIN_MANUAL_FESTIVAL,
    }
    post = save_social_post(post_id, payload)
    post = mark_social_post_selected(post_id) or post
    return schemas.SocialPostDraftResponse(post=_coerce_social_draft(post))


@router.post("/cron/social.generate-festivals")
async def cron_social_generate_festivals(request: Request):
    """
    The Generator Cron (1 AM): Its only job is to generate the image/caption and save it as a draft in your database. 
    It never publishes anything. It just prepares the post while everyone is sleeping so it's ready to go.
    """
    secret = request.headers.get("X-Cron-Secret")
    if not secret or secret != "gravity-cron-secret":
        raise HTTPException(status_code=401, detail="Unauthorized cron trigger")

    ist_tz = timezone(timedelta(hours=5, minutes=30))
    tomorrow = datetime.now(ist_tz) + timedelta(days=1)
    
    in_holidays = _india_festivals(tomorrow.year)
    festival_name = in_holidays.get(tomorrow.date())
    print(
        f"[festive-cron] tomorrow={tomorrow.date()} festival={festival_name or 'none'}",
        flush=True,
    )
    
    if not festival_name:
        print("[festive-cron] skipped: not a festival tomorrow", flush=True)
        return {"status": "skipped", "reason": "Not a festival tomorrow"}
        
    generated_count = 0
    clients = fetch_all_clients()
    for client in clients:
        cid = client.get("id")
        if not cid: continue
        
        # Check if we already generated a post for this festival
        topic_id = f"festival_{tomorrow.strftime('%Y-%m-%d')}"
        existing = fetch_social_posts_for_source(cid, topic_id=topic_id)
        if existing:
            continue
            
        try:
            # Generate the festive post
            media, auto_references, _ = await _fetch_instagram_media(cid, limit=3)
            if not auto_references:
                continue
                
            brief = await profession_for(cid, None).build_static_brief(
                client=client,
                topic_text=f"{festival_name} Festival",
                custom_prompt=f"Create a very engaging and celebratory post for {festival_name}.",
                festive=True,
            )
            post_id = f"social:{uuid.uuid4()}"
            image_url, image_payload = await _generate_social_image(
                client=client,
                brief=brief,
                references=auto_references,
                post_id=post_id,
                custom_prompt=f"Create a very engaging and celebratory post for {festival_name}.",
            )
            
            post = {
                "id": post_id,
                "client_id": cid,
                "platform": "instagram",
                "source_type": "festival",
                "topic_id": topic_id,
                "topic_text": f"{festival_name} Festival",
                "brief": brief,
                "image_url": image_url,
                "image_status": "ready",
                "image_model": settings.OPENAI_IMAGE_MODEL,
                "openai_image_usage": (image_payload or {}).get("usage"),
                "publish_status": "draft",
                "publish_targets": ["instagram"],
                "created_at": _now_iso(),
                # Extra metadata for Festive Posts sections (UI does not parse topic_id).
                "generation_origin": ORIGIN_CRON_FESTIVAL,
            }
            save_social_post(post_id, post)
            generated_count += 1
        except Exception as e:
            print(f"Failed to generate festive post for {cid}: {e}", flush=True)
            
    print(
        f"[festive-cron] generated_count={generated_count} festival={festival_name}",
        flush=True,
    )
    return {"status": "success", "generated_count": generated_count, "festival": festival_name}

CONTENT_SAMPLES_DIR = Path(__file__).resolve().parents[1] / "static" / "content_samples"

# Bundled ~60s quote reels with music (shipped under backend/tg/static/content_samples).
CONTENT_SAMPLE_REEL_SEED = [
    {
        "id": "quote-1",
        "filename": "quote-reel-1.mp4",
        "title": "Discipline is choosing between what you want now and what you want most.",
        "duration_sec": 60,
    },
    {
        "id": "quote-2",
        "filename": "quote-reel-2.mp4",
        "title": "Small steps every day beat big plans you never start.",
        "duration_sec": 60,
    },
    {
        "id": "quote-3",
        "filename": "quote-reel-3.mp4",
        "title": "Your future is built in the hours nobody sees.",
        "duration_sec": 60,
    },
    {
        "id": "quote-4",
        "filename": "quote-reel-4.mp4",
        "title": "Consistency compounds. Show up again tomorrow.",
        "duration_sec": 60,
    },
    {
        "id": "quote-5",
        "filename": "quote-reel-5.mp4",
        "title": "Clarity comes from action, not from waiting to feel ready.",
        "duration_sec": 60,
    },
]


def _content_sample_path(filename: str) -> Path | None:
    name = Path(str(filename or "")).name
    if not name or name != filename.replace("\\", "/").split("/")[-1]:
        return None
    path = CONTENT_SAMPLES_DIR / name
    if path.is_file() and path.stat().st_size > 0:
        return path
    return None


def _sample_editor_cut_path() -> Path | None:
    """Resolve a bundled Content sample reel for publish/review placeholders."""
    # Prefer quote reels; fall back to legacy editor-cut.mp4.
    for row in CONTENT_SAMPLE_REEL_SEED:
        path = _content_sample_path(row["filename"])
        if path:
            return path
    here = Path(__file__).resolve()
    candidates = [
        CONTENT_SAMPLES_DIR / "editor-cut.mp4",
        here.parents[3] / "frontend" / "public" / "samples" / "editor-cut.mp4",
        SOCIAL_ASSETS_DIR / "samples" / "editor-cut.mp4",
        SOCIAL_ASSETS_DIR / "uploaded_videos" / "editor-cut.mp4",
    ]
    for path in candidates:
        if path.is_file() and path.stat().st_size > 0:
            return path
    return None


def _ensure_content_sample_reels() -> list[dict]:
    """Upsert bundled sample reel metadata into Mongo and return available rows."""
    from backend.tg.database import list_content_sample_reels, upsert_content_sample_reel

    available: list[dict] = []
    for row in CONTENT_SAMPLE_REEL_SEED:
        path = _content_sample_path(row["filename"])
        if not path:
            continue
        doc = upsert_content_sample_reel(
            {
                **row,
                "bytes": path.stat().st_size,
                "active": True,
            }
        )
        available.append(doc)
    if available:
        return available
    # Last resort: legacy editor-cut if quote reels are missing from the image.
    legacy = _content_sample_path("editor-cut.mp4") or _sample_editor_cut_path()
    if legacy and legacy.is_file():
        doc = upsert_content_sample_reel(
            {
                "id": "editor-cut",
                "filename": legacy.name,
                "title": "Sample editor cut",
                "duration_sec": 5,
                "bytes": legacy.stat().st_size,
                "active": True,
            }
        )
        return [doc]
    existing = list_content_sample_reels(active_only=True)
    return existing


def _pick_content_sample_reel() -> dict:
    rows = _ensure_content_sample_reels()
    if not rows:
        raise HTTPException(
            status_code=500,
            detail="No content sample reels are packaged on the server.",
        )
    return random.choice(rows)


def _public_content_sample_url(filename: str, *, base_url: str = "") -> str:
    base = (base_url or settings.BASE_URL or "").rstrip("/")
    name = Path(filename).name
    return f"{base}/content.sample.asset/{name}" if base else f"/content.sample.asset/{name}"


async def _host_bytes_for_meta(content: bytes, *, filename: str, local_path: Path | None = None) -> str:
    """Upload sample bytes to GCS (or catbox/local fallback) so Meta can fetch the file."""
    try:
        return upload_bytes("uploaded_videos", filename, content, content_type="video/mp4")
    except Exception as exc:  # noqa: BLE001
        print(f"[content.reel] GCS upload failed: {exc}. Falling back to local/catbox.", flush=True)

    local_dir = SOCIAL_ASSETS_DIR / "uploaded_videos"
    local_dir.mkdir(parents=True, exist_ok=True)
    (local_dir / filename).write_bytes(content)
    base = (settings.BASE_URL or "").rstrip("/")
    public_url = f"{base}/weekly.tracker.asset/uploaded_videos/{filename}" if base else ""

    # Meta cannot fetch localhost; mirror to a public file host in local/dev.
    if (not base) or ("localhost" in base) or ("127.0.0.1" in base) or ("ngrok" in base):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0)) as client:
                up = await client.post(
                    "https://catbox.moe/user/api.php",
                    data={"reqtype": "fileupload"},
                    files={"fileToUpload": (filename, content, "video/mp4")},
                )
                if up.is_success and str(up.text or "").strip().startswith("http"):
                    return str(up.text).strip()
        except Exception as exc:  # noqa: BLE001
            print(f"[content.reel] catbox upload failed: {exc}", flush=True)

    if not public_url:
        raise HTTPException(status_code=500, detail="Could not host reel video for Instagram.")
    return public_url


async def _host_content_reel_video(*, video_url: str | None = None, use_sample: bool = True) -> str:
    """
    Return a Meta-fetchable HTTPS URL for a Content reel.
    Prefers an explicit public video_url; otherwise hosts a bundled sample quote reel.
    """
    explicit = str(video_url or "").strip()
    if explicit.startswith("http://") or explicit.startswith("https://"):
        # Our own sample asset URLs still need a Meta-reachable host (GCS/catbox).
        if "/content.sample.asset/" in explicit:
            name = explicit.rstrip("/").split("/")[-1]
            sample = _content_sample_path(name)
            if sample:
                return await _host_bytes_for_meta(
                    sample.read_bytes(),
                    filename=f"content-reel-{uuid.uuid4().hex}.mp4",
                    local_path=sample,
                )
        return explicit
    if not use_sample and not explicit:
        raise HTTPException(status_code=400, detail="video_url is required when use_sample is false")

    # Relative /content.sample.asset/… or bare filename from the Review step.
    if explicit:
        name = Path(explicit.replace("/content.sample.asset/", "")).name
        sample = _content_sample_path(name)
        if sample:
            return await _host_bytes_for_meta(
                sample.read_bytes(),
                filename=f"content-reel-{uuid.uuid4().hex}.mp4",
                local_path=sample,
            )

    row = _pick_content_sample_reel()
    sample = _content_sample_path(row.get("filename") or "") or _sample_editor_cut_path()
    if not sample:
        raise HTTPException(
            status_code=500,
            detail="Sample reel files are missing on the server. Redeploy with content samples packaged.",
        )
    return await _host_bytes_for_meta(
        sample.read_bytes(),
        filename=f"content-reel-{uuid.uuid4().hex}.mp4",
        local_path=sample,
    )


@router.get("/content.sample.asset/{filename}")
async def content_sample_asset(filename: str):
    """Serve a packaged Content sample reel (quote reels for Review / publish fallback)."""
    path = _content_sample_path(filename)
    if not path:
        raise HTTPException(status_code=404, detail="Sample reel not found")
    return FileResponse(path, media_type="video/mp4", filename=path.name)


@router.post("/client.content.sample-reel.random")
async def client_content_sample_reel_random(
    request: Request,
    body: schemas.SocialClientRequest,
    current_user: dict = Depends(get_current_user),
):
    """Return one random ~60s sample quote reel for the Content Review step."""
    _require_client(current_user["username"], body.client_id)
    row = _pick_content_sample_reel()
    base = str(request.base_url).rstrip("/") or (settings.BASE_URL or "").rstrip("/")
    url = _public_content_sample_url(row["filename"], base_url=base)
    return {
        "id": row.get("id"),
        "title": row.get("title") or "Sample quote reel",
        "filename": row.get("filename"),
        "duration_sec": int(row.get("duration_sec") or 60),
        "url": url,
    }


def _publish_content_reel_now(
    client_id: str,
    *,
    video_url: str,
    caption: str,
    targets: list[str],
) -> dict:
    """Publish a hosted reel URL to Instagram and/or Facebook synchronously."""
    from backend.tg.routes.video import _publish_facebook_video, _publish_instagram_reel

    targets = [str(t).lower() for t in (targets or ["instagram"]) if t]
    if not targets:
        targets = ["instagram"]

    out: dict = {"video_url": video_url}
    if "instagram" in targets:
        _require_instagram_connection(client_id)
        ig_id, ig_link = _publish_instagram_reel(
            client_id,
            video_url,
            caption,
            get_instagram_connection,
        )
        out["instagram_post_id"] = ig_id
        out["instagram_permalink"] = ig_link
    if "facebook" in targets:
        fb = get_facebook_connection(client_id) or {}
        if not fb.get("page_access_token") or not (fb.get("selected_page_id") or fb.get("page_id")):
            raise HTTPException(status_code=400, detail="Facebook Page is not connected.")
        fb_id, fb_link = _publish_facebook_video(
            client_id,
            video_url,
            caption,
            get_facebook_connection,
        )
        out["facebook_post_id"] = fb_id
        out["facebook_permalink"] = fb_link
    if "youtube" in targets:
        raise HTTPException(
            status_code=400,
            detail="YouTube publish is not available from Content yet. Use the video tracker upload flow.",
        )
    return out


@router.post("/client.content.reel.publish", response_model=schemas.ContentReelPublishResponse)
async def client_content_reel_publish(
    body: schemas.ContentReelPublishRequest,
    current_user: dict = Depends(get_current_user),
):
    """Publish the Content-wizard cut as a real Instagram Reel / Facebook video now."""
    _require_client(current_user["username"], body.client_id)
    caption = fit_social_caption(body.caption or body.title or "")
    if "instagram" in [t.lower() for t in (body.targets or [])] and len(caption) > IG_CAPTION_MAX:
        raise HTTPException(
            status_code=400,
            detail=f"Caption must be {IG_CAPTION_MAX} characters or fewer for Instagram.",
        )
    video_url = await _host_content_reel_video(video_url=body.video_url, use_sample=body.use_sample)
    published = _publish_content_reel_now(
        body.client_id,
        video_url=video_url,
        caption=caption,
        targets=list(body.targets or ["instagram"]),
    )
    post_id = f"content-reel:{uuid.uuid4()}"
    save_social_post(
        post_id,
        {
            "client_id": body.client_id,
            "platform": "instagram",
            "source_type": "content_reel",
            "topic_id": f"content_reel_{uuid.uuid4()}",
            "topic_text": (body.title or caption or "Content reel")[:120],
            "brief": {
                "headline": (body.title or "")[:80],
                "subheadline": "",
                "supporting_text": "",
                "caption": caption,
                "cta": "",
            },
            "image_status": "ready",
            "image_url": None,
            "video_url": video_url,
            "media_type": "REELS",
            "status": "published",
            "publish_status": "published",
            "publish_targets": [t.lower() for t in (body.targets or ["instagram"])],
            "instagram_post_id": published.get("instagram_post_id"),
            "instagram_permalink": published.get("instagram_permalink"),
            "facebook_post_id": published.get("facebook_post_id"),
            "facebook_permalink": published.get("facebook_permalink"),
            "created_at": _now_iso(),
        },
    )
    return schemas.ContentReelPublishResponse(
        status="published",
        post_id=post_id,
        instagram_post_id=published.get("instagram_post_id"),
        instagram_permalink=published.get("instagram_permalink"),
        facebook_post_id=published.get("facebook_post_id"),
        facebook_permalink=published.get("facebook_permalink"),
        video_url=video_url,
    )


@router.post("/client.content.reel.schedule", response_model=schemas.SocialPostDraftResponse)
async def client_content_reel_schedule(
    body: schemas.ContentReelScheduleRequest,
    current_user: dict = Depends(get_current_user),
):
    """Queue a Content-wizard reel for real Meta publish at scheduled_at (IST)."""
    _require_client(current_user["username"], body.client_id)
    when = _normalize_scheduled_at_ist(body.scheduled_at)
    if not when:
        raise HTTPException(status_code=400, detail="scheduled_at is required")
    targets = [str(t).lower() for t in (body.targets or ["instagram"]) if t] or ["instagram"]
    if "youtube" in targets:
        raise HTTPException(
            status_code=400,
            detail="YouTube schedule is not available from Content yet.",
        )
    if "instagram" in targets:
        _require_instagram_connection(body.client_id)
    if "facebook" in targets:
        fb = get_facebook_connection(body.client_id) or {}
        if not fb.get("page_access_token") or not (fb.get("selected_page_id") or fb.get("page_id")):
            raise HTTPException(status_code=400, detail="Facebook Page is not connected.")

    caption = fit_social_caption(body.caption or body.title or "")
    video_url = await _host_content_reel_video(video_url=body.video_url, use_sample=body.use_sample)
    post_id = f"content-reel:{uuid.uuid4()}"
    queued = fetch_scheduled_posts(body.client_id)
    max_order = max([p.get("queue_order", 0) for p in queued] + [0])
    post = save_social_post(
        post_id,
        {
            "client_id": body.client_id,
            "platform": "instagram",
            "source_type": "content_reel",
            "topic_id": f"content_reel_{uuid.uuid4()}",
            "topic_text": (body.title or caption or "Content reel")[:120],
            "brief": {
                "headline": (body.title or "")[:80],
                "subheadline": "",
                "supporting_text": "",
                "caption": caption,
                "cta": "",
            },
            "image_status": "ready",
            "image_url": None,
            "video_url": video_url,
            "media_type": "REELS",
            "status": "queued",
            "publish_status": "scheduled",
            "publish_targets": targets,
            "queue_order": max_order + 1,
            "scheduled_at": when,
            "created_at": _now_iso(),
        },
    )
    return schemas.SocialPostDraftResponse(post=_coerce_social_draft(post))


async def _publish_post_internal(request: Request, cid: str, target_post: dict) -> bool:
    try:
        targets = target_post.get("publish_targets") or ["instagram"]
        video_url = str(target_post.get("video_url") or "").strip()
        media_type = str(target_post.get("media_type") or "").upper()
        if video_url and media_type in {"REELS", "VIDEO", "REEL"}:
            caption = fit_social_caption(
                (target_post.get("brief") or {}).get("caption")
                or target_post.get("topic_text")
                or ""
            )
            published = _publish_content_reel_now(
                cid,
                video_url=video_url,
                caption=caption,
                targets=list(targets),
            )
            target_post["publish_status"] = "published"
            if published.get("instagram_post_id"):
                target_post["instagram_post_id"] = published["instagram_post_id"]
                target_post["instagram_permalink"] = published.get("instagram_permalink")
            if published.get("facebook_post_id"):
                target_post["facebook_post_id"] = published["facebook_post_id"]
                target_post["facebook_permalink"] = published.get("facebook_permalink")
            save_social_post(target_post["id"], target_post)
            return True

        image_url_path = target_post.get("image_url")
        if not image_url_path:
            return False
            
        base_url = str(request.base_url).rstrip("/")
        full_image_url = _public_social_image_url(image_url_path, base_url=base_url)

        if "ngrok" in base_url or "localhost" in base_url:
            from pathlib import Path
            local_path = Path("social_assets") / Path(image_url_path).name
            if local_path.exists():
                async with httpx.AsyncClient() as c:
                    with open(local_path, "rb") as f:
                        up_resp = await c.post(
                            "https://catbox.moe/user/api.php",
                            data={"reqtype": "fileupload"},
                            files={"fileToUpload": f},
                            timeout=30.0
                        )
                        if up_resp.is_success and up_resp.text.startswith("http"):
                            full_image_url = up_resp.text.strip()

        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as http_client:
            success_count = 0
            
            ig_post_id = None
            ig_permalink = ""
            fb_post_id = None
            fb_permalink = ""
            gbp_post_name = None
            gbp_search_url = None
            gbp_summary = None

            if "instagram" in targets:
                conn = get_instagram_connection(cid)
                if conn and conn.get("access_token"):
                    conn = await _refresh_instagram_token_if_needed(cid, conn)
                    access_token = conn["access_token"]
                    ig_user_id = conn["instagram_user_id"]
                    
                    media_resp = await http_client.post(
                        ig_graph_url(conn, f"/{ig_user_id}/media"),
                        data={
                            "image_url": full_image_url,
                            "caption": fit_social_caption(target_post.get("brief", {}).get("caption", "")),
                            "access_token": access_token,
                        },
                    )
                    if media_resp.is_success:
                        creation_id = media_resp.json().get("id")
                        if creation_id:
                            await _wait_instagram_container_ready(
                                http_client, creation_id, access_token, connection=conn
                            )
                            max_retries = 3
                            for attempt in range(max_retries):
                                publish_resp = await http_client.post(
                                    ig_graph_url(conn, f"/{ig_user_id}/media_publish"),
                                    data={
                                        "creation_id": creation_id,
                                        "access_token": access_token,
                                    },
                                )
                                if publish_resp.is_success:
                                    success_count += 1
                                    ig_post_id = publish_resp.json().get("id")
                                    if ig_post_id:
                                        ig_permalink = await _instagram_permalink(
                                            http_client, ig_post_id, access_token
                                        )
                                    break
                                try:
                                    err = publish_resp.json().get("error", {})
                                    if err.get("code") == 9007 or err.get("error_subcode") == 2207027:
                                        if attempt < max_retries - 1:
                                            await asyncio.sleep(3)
                                            continue
                                except Exception:
                                    pass
                                break
                                
            if "facebook" in targets:
                fb_conn = get_facebook_connection(cid)
                if fb_conn and fb_conn.get("page_access_token") and fb_conn.get("selected_page_id"):
                    fb_access_token = fb_conn["page_access_token"]
                    page_id = fb_conn["selected_page_id"]
                    
                    fb_resp = await http_client.post(
                        f"https://graph.facebook.com/v18.0/{page_id}/photos",
                        data={
                            "url": full_image_url,
                            "message": target_post.get("brief", {}).get("caption", ""),
                            "access_token": fb_access_token,
                            "published": "true",
                        },
                    )
                    if fb_resp.is_success:
                        success_count += 1
                        fb_post_id = fb_resp.json().get("id")
                        if fb_post_id:
                            permalink_resp = await http_client.get(
                                f"https://graph.facebook.com/v18.0/{fb_post_id}",
                                params={"fields": "permalink_url", "access_token": fb_access_token},
                            )
                            if permalink_resp.is_success:
                                fb_permalink = (permalink_resp.json() or {}).get("permalink_url") or ""
                            if not fb_permalink:
                                if "_" in str(fb_post_id):
                                    fb_permalink = f"https://www.facebook.com/{fb_post_id}"
                                else:
                                    fb_permalink = f"https://www.facebook.com/{page_id}_{fb_post_id}"

            if "gbp" in targets:
                try:
                    gbp_result = _publish_gbp_standard(
                        cid,
                        target_post.get("brief", {}).get("caption", "") or target_post.get("gbp_summary") or "",
                        full_image_url,
                    )
                    success_count += 1
                    gbp_post_name = gbp_result.get("gbp_post_name")
                    gbp_search_url = gbp_result.get("gbp_search_url")
                    gbp_summary = gbp_result.get("summary")
                except Exception as exc:  # noqa: BLE001
                    print(f"Failed to publish GBP internal {cid}: {exc}", flush=True)
            
            if success_count > 0:
                target_post["publish_status"] = "published"
                if ig_post_id:
                    target_post["instagram_post_id"] = ig_post_id
                    target_post["instagram_permalink"] = ig_permalink or target_post.get("instagram_permalink")
                if fb_post_id:
                    target_post["facebook_post_id"] = fb_post_id
                    target_post["facebook_permalink"] = fb_permalink or target_post.get("facebook_permalink")
                if "gbp" in targets:
                    if gbp_post_name:
                        target_post["gbp_post_name"] = gbp_post_name
                    if gbp_search_url:
                        target_post["gbp_search_url"] = gbp_search_url
                    if gbp_summary:
                        target_post["gbp_summary"] = gbp_summary
                save_social_post(target_post["id"], target_post)
                from backend.tg.routes.tracker import sync_social_publish_to_tracker
                sync_social_publish_to_tracker(cid, target_post)
                return True
            return False
    except Exception as e:
        print(f"Failed to publish internal {cid}: {e}")
        return False


def _split_due_scheduled_posts(
    queued: list[dict], now_ist: datetime, ist_tz: timezone
) -> tuple[list[dict], list[dict]]:
    """Posts with scheduled_at <= now vs undated / not-yet-due queue items."""
    due: list[dict] = []
    undated: list[dict] = []
    for post in queued:
        when = post.get("scheduled_at")
        if not when:
            undated.append(post)
            continue
        try:
            due_at = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
            if due_at.tzinfo is None:
                due_at = due_at.replace(tzinfo=ist_tz)
            if due_at <= now_ist:
                due.append(post)
            # Future-dated stays in queue for a later cron tick.
        except Exception:
            undated.append(post)
    return due, undated


@router.post("/cron/social.publish-scheduled")
async def cron_social_publish_scheduled(request: Request, force: bool = False):
    """
    Publish due social posts.

    Expected external schedule: every 15 minutes (IST), e.g. Cloud Scheduler
    `*/15 * * * *` Asia/Kolkata. UI copy tells clients posts fire within ~15 min.

    Exact-time queue items (scheduled_at set and due) always publish, even when
    Frequency is off or another post already went out today.

    Undated queue / auto-fallback still respects Frequency + last_posted_date +
    posts_per_day. Pass force=true to skip the once-per-day guard for that path.
    """
    secret = request.headers.get("X-Cron-Secret")
    if not secret or secret != "gravity-cron-secret":
        raise HTTPException(status_code=401, detail="Unauthorized cron trigger")

    today = datetime.now(IST_TZ)
    published_count = 0

    clients = fetch_all_clients()
    for client in clients:
        cid = client.get("id")
        if not cid:
            continue

        schedule = fetch_social_schedule(cid) or {}

        in_holidays = _india_festivals(today.year)
        festival_name = in_holidays.get(today.date())
        print(
            f"[festive-publish] today={today.date()} festival={festival_name or 'none'} client={cid}",
            flush=True,
        )

        # FESTIVE OVERRIDE LOGIC
        if festival_name and (
            schedule.get("festive_auto_publish") or schedule.get("festive_facebook_auto_publish")
        ):
            # 9 AM publishes by date topic_id only (festival_YYYY-MM-DD).
            # Manual drafts use festival_manual_* so they never match.
            topic_id = f"festival_{today.strftime('%Y-%m-%d')}"
            festive_posts = fetch_social_posts_for_source(cid, topic_id=topic_id)
            target_post = next(
                (p for p in festive_posts if p.get("publish_status") == "draft"), None
            )

            if target_post:
                print(
                    f"[festive-publish] publishing cron draft {target_post.get('id')} for client={cid}",
                    flush=True,
                )
                targets = []
                if schedule.get("festive_auto_publish"):
                    targets.append("instagram")
                if schedule.get("festive_facebook_auto_publish"):
                    targets.append("facebook")
                target_post["publish_targets"] = targets

                success = await _publish_post_internal(request, cid, target_post)
                if success:
                    published_count += 1
                    schedule["last_posted_date"] = today.isoformat()
                    save_social_schedule(cid, schedule)
            else:
                print(
                    f"[festive-publish] no cron draft to auto-publish for client={cid}",
                    flush=True,
                )

        queued = fetch_scheduled_posts(cid)
        due, _undated = _split_due_scheduled_posts(queued, today, IST_TZ)

        # Exact-time schedules (statics + reels) fire when due — claim first.
        for target_post in due:
            post_id = target_post.get("id")
            if not post_id:
                continue
            claimed = claim_scheduled_post_for_publish(post_id)
            if not claimed:
                continue
            print(
                f"[timed-publish] due post={post_id} "
                f"at={claimed.get('scheduled_at')} client={cid}",
                flush=True,
            )
            success = await _publish_claimed_post(request, cid, claimed)
            if success:
                published_count += 1
                schedule["last_posted_date"] = today.isoformat()
                save_social_schedule(cid, schedule)

        # Undated queue / draft fallback still follows Frequency + daily cap.
        if not _queue_should_publish(schedule, today):
            continue

        last_posted = schedule.get("last_posted_date")
        if not force and last_posted and last_posted.startswith(today.strftime("%Y-%m-%d")):
            continue

        posts_per_day = int(schedule.get("posts_per_day", 1))

        for _ in range(posts_per_day):
            target_post = None
            queued = fetch_scheduled_posts(cid)
            _, undated = _split_due_scheduled_posts(queued, today, IST_TZ)
            if undated:
                candidate = undated[0]
                claimed = claim_scheduled_post_for_publish(candidate.get("id") or "")
                if not claimed:
                    break
                target_post = claimed
            elif schedule.get("auto_fallback") or schedule.get("facebook_auto_publish"):
                target_post = fetch_latest_draft_post(cid)
                if target_post:
                    targets = []
                    if schedule.get("auto_fallback"):
                        targets.append("instagram")
                    if schedule.get("facebook_auto_publish"):
                        targets.append("facebook")
                    target_post["publish_targets"] = targets

            if not target_post:
                break

            if target_post.get("publish_status") == "publishing" or target_post.get("status") == "publishing":
                success = await _publish_claimed_post(request, cid, target_post)
            else:
                success = await _publish_post_internal(request, cid, target_post)
            if success:
                published_count += 1
                schedule["last_posted_date"] = today.isoformat()
                save_social_schedule(cid, schedule)

    return {"status": "success", "published_count": published_count}


@router.post("/client.instagram-analytics")
async def client_instagram_analytics(
    body: dict = Body(default=None),
    current_user: dict = Depends(get_current_user),
):
    """Same Instagram insights payload as Plug, read from this client's project_secrets."""
    from datetime import datetime, timedelta, timezone

    from backend.tg.plug.instagram_analytics import (
        InstagramTokenExpired,
        clamp_analytics_window,
        fetch_plug_analytics,
    )

    body = body or {}
    client_id = body.get("client_id")
    if not client_id or not fetch_client_doc(client_id, username=current_user["username"]):
        raise HTTPException(status_code=404, detail="Client not found")

    now = datetime.now(timezone.utc)
    try:
        if body.get("since") and body.get("until"):
            since_dt = datetime.strptime(body["since"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            until_dt = datetime.strptime(body["until"], "%Y-%m-%d").replace(
                tzinfo=timezone.utc, hour=23, minute=59, second=59
            )
        else:
            since_dt = now - timedelta(days=7)
            until_dt = now
        since_dt, until_dt = clamp_analytics_window(since_dt, until_dt)
    except (ValueError, TypeError):
        since_dt = now - timedelta(days=7)
        until_dt = now

    conn = get_instagram_connection(client_id)
    connected = bool(conn and conn.get("access_token") and conn.get("instagram_user_id"))
    token_expired = False
    metrics = None
    time_series = None
    views_by_follow_type = None
    views_by_content_type = None
    interactions_by_content_type = None
    reels = []
    reel_summary = None
    if connected:
        try:
            conn = await _refresh_instagram_token_if_needed(client_id, conn)
            payload = await fetch_plug_analytics(
                ig_id=conn["instagram_user_id"],
                token=conn["access_token"],
                since_dt=since_dt,
                until_dt=until_dt,
                api_base=ig_graph_base(conn),
            )
            metrics = payload.get("metrics")
            time_series = payload.get("time_series")
            views_by_follow_type = payload.get("views_by_follow_type")
            views_by_content_type = payload.get("views_by_content_type")
            interactions_by_content_type = payload.get("interactions_by_content_type")
            reels = payload.get("reels") or []
            reel_summary = payload.get("reel_summary")
        except InstagramTokenExpired:
            token_expired = True
        except HTTPException as exc:
            detail = str(exc.detail or "")
            if "expired" in detail.lower() or "reconnect" in detail.lower():
                token_expired = True
            else:
                raise

    return {
        "instagram_connected": connected and not token_expired,
        "instagram": (conn or {}).get("instagram_username") or "",
        "token_expired": token_expired,
        "since": since_dt.strftime("%Y-%m-%d"),
        "until": until_dt.strftime("%Y-%m-%d"),
        "message": (
            "Instagram token expired. Reconnect Instagram from Connections."
            if token_expired
            else (
                "Instagram insights will show here after the connection is live."
                if connected
                else "Connect Instagram to unlock analytics."
            )
        ),
        "metrics": metrics,
        "time_series": time_series,
        "views_by_follow_type": views_by_follow_type,
        "views_by_content_type": views_by_content_type,
        "interactions_by_content_type": interactions_by_content_type,
        "reels": reels,
        "reel_summary": reel_summary,
    }


@router.post("/client.instagram-analytics.insights")
async def client_instagram_analytics_insights(
    body: dict = Body(default=None),
    current_user: dict = Depends(get_current_user),
):
    """Generate AI insights for a client's Instagram analytics range."""
    from datetime import datetime, timedelta, timezone

    from backend.tg.plug.instagram_analytics import (
        InstagramTokenExpired,
        clamp_analytics_window,
        fetch_plug_analytics,
    )
    from backend.tg.services.instagram_analytics_insights import (
        generate_instagram_analytics_insights,
    )

    body = body or {}
    client_id = body.get("client_id")
    client = fetch_client_doc(client_id, username=current_user["username"]) if client_id else None
    if not client_id or not client:
        raise HTTPException(status_code=404, detail="Client not found")

    now = datetime.now(timezone.utc)
    try:
        if body.get("since") and body.get("until"):
            since_dt = datetime.strptime(body["since"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            until_dt = datetime.strptime(body["until"], "%Y-%m-%d").replace(
                tzinfo=timezone.utc, hour=23, minute=59, second=59
            )
        else:
            since_dt = now - timedelta(days=7)
            until_dt = now
        since_dt, until_dt = clamp_analytics_window(since_dt, until_dt)
    except (ValueError, TypeError):
        since_dt = now - timedelta(days=7)
        until_dt = now

    conn = get_instagram_connection(client_id)
    if not (conn and conn.get("access_token") and conn.get("instagram_user_id")):
        raise HTTPException(status_code=400, detail="Connect Instagram to generate insights.")

    try:
        conn = await _refresh_instagram_token_if_needed(client_id, conn)
        payload = await fetch_plug_analytics(
            ig_id=conn["instagram_user_id"],
            token=conn["access_token"],
            since_dt=since_dt,
            until_dt=until_dt,
            api_base=ig_graph_base(conn),
        )
    except InstagramTokenExpired:
        raise HTTPException(status_code=401, detail="Instagram token expired. Reconnect Instagram.")
    except HTTPException:
        raise
    except Exception as e:
        print(f"[client.instagram-analytics.insights] Error: {e}", flush=True)
        raise HTTPException(status_code=502, detail="Could not load Instagram analytics.") from e

    metrics = payload.get("metrics") or {}
    time_series = payload.get("time_series") or {}
    follower_rows = time_series.get("follower_count") or []
    net_follows = sum(int((row or {}).get("value") or 0) for row in follower_rows)
    if not net_follows:
        net_follows = int(metrics.get("follows_and_unfollows") or 0)

    insights = generate_instagram_analytics_insights(
        client=client,
        account_name=(conn or {}).get("instagram_username") or client.get("name") or client_id,
        since=since_dt.strftime("%Y-%m-%d"),
        until=until_dt.strftime("%Y-%m-%d"),
        metrics=metrics,
        views_by_follow_type=payload.get("views_by_follow_type"),
        views_by_content_type=payload.get("views_by_content_type"),
        interactions_by_content_type=payload.get("interactions_by_content_type"),
        reel_summary=payload.get("reel_summary"),
        reels=payload.get("reels") or [],
        net_follows=net_follows,
    )
    return {
        "since": since_dt.strftime("%Y-%m-%d"),
        "until": until_dt.strftime("%Y-%m-%d"),
        "insights": insights,
    }


@router.post("/client.connection-health")
def client_connection_health(
    body: dict = Body(default=None),
    current_user: dict = Depends(get_current_user),
):
    from backend.tg.services.connection_health import connection_health

    body = body or {}
    client_id = body.get("client_id")
    if not client_id or not fetch_client_doc(client_id, username=current_user["username"]):
        raise HTTPException(status_code=404, detail="Client not found")
    return {"expired": connection_health(client_id)}
