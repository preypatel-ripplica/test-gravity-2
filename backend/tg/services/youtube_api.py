from __future__ import annotations
from datetime import date, datetime, timedelta, timezone
import re
from typing import Optional

import os
from PIL import Image
import io
from fastapi import HTTPException, status
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials

from backend.tg import schemas


def _process_thumbnail_image(file_path: str, max_size_mb: float = 2.0) -> str:
    """
    Checks if a file is larger than max_size_mb. If so, compresses it using Pillow 
    and saves it to a temporary path.
    """
    if os.path.getsize(file_path) <= max_size_mb * 1024 * 1024:
        return file_path
    
    img = Image.open(file_path)
    temp_path = f"{file_path}_compressed.jpg"
    quality = 95
    while quality > 5:
        img.save(temp_path, "JPEG", quality=quality)
        if os.path.getsize(temp_path) <= max_size_mb * 1024 * 1024:
            return temp_path
        quality -= 10
    return temp_path


def _parse_channel_item(channel: dict) -> dict:
    snippet = channel["snippet"]
    stats = channel.get("statistics", {})
    return {
        "id": channel["id"],
        "title": snippet["title"],
        "description": snippet.get("description", ""),
        "custom_url": snippet.get("customUrl"),
        "published_at": snippet.get("publishedAt", ""),
        "view_count": int(stats.get("viewCount", 0)),
        "subscriber_count": int(stats.get("subscriberCount", 0)),
        "video_count": int(stats.get("videoCount", 0)),
    }


def fetch_all_channels(creds) -> list[dict]:
    try:
        youtube = build("youtube", "v3", credentials=creds)
        response = youtube.channels().list(part="snippet,statistics", mine=True).execute()
        items = response.get("items", [])
        if not items:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No YouTube channels found for the authenticated Google account.",
            )
        return [_parse_channel_item(item) for item in items]
    except HTTPException:
        raise
    except HttpError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Google API Error: {e.reason if hasattr(e, 'reason') else str(e)}",
        )


def fetch_channel_info(creds, channel_id: str) -> dict:
    try:
        youtube = build("youtube", "v3", credentials=creds)
        response = youtube.channels().list(
            part="snippet,statistics", id=channel_id
        ).execute()

        if not response.get("items"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"YouTube channel '{channel_id}' not found.",
            )

        return _parse_channel_item(response["items"][0])
    except HTTPException:
        raise
    except HttpError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Google API Error: {e.reason if hasattr(e, 'reason') else str(e)}",
        )


def fetch_channel_analytics(
    creds,
    channel_id: str,
    *,
    start_date: date,
    end_date: date,
    metrics: str,
    dimensions: Optional[str] = "day",
    sort: Optional[str] = None,
    filters: Optional[str] = None,
    max_results: Optional[int] = None,
) -> tuple[list[str], list]:
    try:
        youtube_analytics = build("youtubeAnalytics", "v2", credentials=creds)

        query_params: dict = {
            "ids": f"channel=={channel_id}",
            "startDate": start_date.strftime("%Y-%m-%d"),
            "endDate": end_date.strftime("%Y-%m-%d"),
            "metrics": metrics,
        }
        if dimensions:
            query_params["dimensions"] = dimensions
        if sort:
            query_params["sort"] = sort
        if filters:
            query_params["filters"] = filters
        if max_results is not None:
            query_params["maxResults"] = max_results

        response = youtube_analytics.reports().query(**query_params).execute()
        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])
        return column_headers, rows
    except HttpError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Google Analytics API Error: {e.content.decode('utf-8') if hasattr(e, 'content') else str(e)}",
        )


def parse_iso8601_duration_to_seconds(duration_str: str) -> int:
    """
    Parses an ISO 8601 duration string (e.g., PT1H2M3S, PT15M, PT30S) into total seconds.
    """
    if not duration_str:
        return 0
    # YouTube durations are typically of the format: PT[nH][nM][nS]
    pattern = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")
    match = pattern.match(duration_str)
    if not match:
        return 0
    hours = int(match.group(1)) if match.group(1) else 0
    minutes = int(match.group(2)) if match.group(2) else 0
    seconds = int(match.group(3)) if match.group(3) else 0
    return hours * 3600 + minutes * 60 + seconds


def _shorts_playlist_id(channel_id: str) -> str | None:
    """YouTube auto-generates a Shorts playlist by replacing UC with UUSH."""
    if channel_id.startswith("UC") and len(channel_id) > 2:
        return "UUSH" + channel_id[2:]
    return None


def _fetch_playlist_video_ids(youtube, playlist_id: str) -> set[str]:
    """Return all video IDs in a playlist. Empty set if playlist is missing/inaccessible."""
    video_ids: set[str] = set()
    next_page_token = None
    try:
        while True:
            response = youtube.playlistItems().list(
                playlistId=playlist_id,
                part="contentDetails,snippet",
                maxResults=50,
                pageToken=next_page_token,
            ).execute()
            for item in response.get("items", []):
                vid = item.get("contentDetails", {}).get("videoId")
                if not vid:
                    vid = (
                        item.get("snippet", {})
                        .get("resourceId", {})
                        .get("videoId")
                    )
                if vid:
                    video_ids.add(vid)
            next_page_token = response.get("nextPageToken")
            if not next_page_token:
                break
    except HttpError:
        # Channel may have no Shorts playlist yet — treat as empty.
        return set()
    return video_ids


def _fetch_shorts_ids_from_analytics(creds, channel_id: str) -> set[str]:
    """
    Official Shorts IDs via YouTube Analytics creatorContentType==SHORTS.
    Does not use video duration. Best-effort: empty set if Analytics fails.
    """
    shorts_ids: set[str] = set()
    try:
        youtube_analytics = build("youtubeAnalytics", "v2", credentials=creds)
        start_index = 1
        page_size = 200
        while True:
            response = youtube_analytics.reports().query(
                ids=f"channel=={channel_id}",
                startDate="2005-01-01",
                endDate=date.today().strftime("%Y-%m-%d"),
                metrics="views",
                dimensions="video",
                filters="creatorContentType==SHORTS",
                sort="-views",
                maxResults=page_size,
                startIndex=start_index,
            ).execute()
            rows = response.get("rows") or []
            for row in rows:
                if row and row[0]:
                    shorts_ids.add(str(row[0]))
            if len(rows) < page_size:
                break
            start_index += page_size
    except Exception:
        return set()
    return shorts_ids


def _resolve_shorts_ids(creds, youtube, channel_id: str) -> set[str]:
    """
    Classify Shorts without using duration:
    1) Channel Shorts playlist (UUSH…)
    2) Analytics creatorContentType==SHORTS (covers playlist gaps)
    """
    shorts_ids: set[str] = set()
    shorts_pl = _shorts_playlist_id(channel_id)
    if shorts_pl:
        shorts_ids |= _fetch_playlist_video_ids(youtube, shorts_pl)
    shorts_ids |= _fetch_shorts_ids_from_analytics(creds, channel_id)
    return shorts_ids


def sync_videos_from_youtube(creds, channel_id: str) -> list[schemas.YouTubeVideoInfo]:
    try:
        youtube = build("youtube", "v3", credentials=creds)

        channel_response = youtube.channels().list(
            id=channel_id, part="contentDetails"
        ).execute()
        if not channel_response.get("items"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No YouTube channel found to sync videos.",
            )

        uploads_playlist_id = channel_response["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]

        # Shorts vs long-form: playlist membership + Analytics content type (not duration).
        shorts_ids = _resolve_shorts_ids(creds, youtube, channel_id)

        video_items = []
        next_page_token = None

        while True:
            playlist_response = youtube.playlistItems().list(
                playlistId=uploads_playlist_id,
                part="snippet",
                maxResults=50,
                pageToken=next_page_token,
            ).execute()

            for item in playlist_response.get("items", []):
                snippet = item["snippet"]
                video_items.append(
                    {
                        "id": snippet["resourceId"]["videoId"],
                        "title": snippet["title"],
                        "published_at": snippet["publishedAt"],
                        "thumbnail_url": snippet.get("thumbnails", {}).get("default", {}).get("url"),
                    }
                )

            next_page_token = playlist_response.get("nextPageToken")
            if not next_page_token:
                break

        synced_videos = []
        for i in range(0, len(video_items), 50):
            batch = video_items[i : i + 50]
            batch_ids = [v["id"] for v in batch]

            videos_response = youtube.videos().list(
                id=",".join(batch_ids),
                part="statistics,contentDetails,status",
            ).execute()

            video_data_map = {
                item["id"]: {
                    "statistics": item.get("statistics", {}),
                    "contentDetails": item.get("contentDetails", {}),
                    "status": item.get("status", {}),
                }
                for item in videos_response.get("items", [])
            }

            for video in batch:
                if video["id"] not in video_data_map:
                    continue
                v_data = video_data_map[video["id"]]
                stats = v_data.get("statistics", {})
                content_details = v_data.get("contentDetails", {})
                status_info = v_data.get("status", {})
                privacy_status = (status_info.get("privacyStatus") or "public").lower()

                if privacy_status != "public":
                    continue

                duration = content_details.get("duration", "PT0S")
                duration_seconds = parse_iso8601_duration_to_seconds(duration)

                is_short = video["id"] in shorts_ids
                duration_type = "short" if is_short else "long"
                short_link = (
                    f"https://www.youtube.com/shorts/{video['id']}" if is_short else None
                )

                synced_videos.append(
                    schemas.YouTubeVideoInfo(
                        id=video["id"],
                        title=video["title"],
                        published_at=video["published_at"],
                        thumbnail_url=video["thumbnail_url"],
                        view_count=int(stats.get("viewCount", 0)),
                        like_count=int(stats.get("likeCount", 0)),
                        comment_count=int(stats.get("commentCount", 0)),
                        duration=duration,
                        duration_seconds=duration_seconds,
                        duration_type=duration_type,
                        is_short=is_short,
                        short_link=short_link,
                        privacy_status=privacy_status,
                        notes="",
                        metadata_fields={},
                    )
                )

        return synced_videos
    except HTTPException:
        raise
    except HttpError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Google API Error while syncing videos: {e.reason if hasattr(e, 'reason') else str(e)}",
        )


YT_TITLE_MAX = 100
YT_DESCRIPTION_MAX = 5000
YT_TAG_MAX = 100
YT_TAGS_TOTAL_MAX = 500
IG_CAPTION_MAX = 2200
# Facebook video descriptions allow 63206 characters. The shared social caption
# uses the Instagram limit so one caption stays valid on both networks.
FB_DESCRIPTION_MAX = 63206


def clamp_text(value: str | None, limit: int) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[:limit].rstrip()


def sanitize_youtube_tags(tags: list | None) -> list[str]:
    """Drop characters YouTube rejects and keep the joined keywords within 500 characters."""
    cleaned: list[str] = []
    total = 0
    for raw in tags or []:
        tag = str(raw or "")
        tag = tag.replace("#", " ")
        for char in "<>\"'`," :
            tag = tag.replace(char, " ")
        tag = " ".join(tag.split())
        if not tag:
            continue
        if len(tag) > YT_TAG_MAX:
            tag = tag[:YT_TAG_MAX].rstrip()
        if not tag:
            continue
        extra = len(tag) + (1 if cleaned else 0)
        if total + extra > YT_TAGS_TOTAL_MAX:
            break
        cleaned.append(tag)
        total += extra
    return cleaned


def fit_social_caption(caption: str | None) -> str:
    """Keep a shared Instagram/Facebook caption inside both platforms' limits."""
    return clamp_text(caption, min(IG_CAPTION_MAX, FB_DESCRIPTION_MAX))


YT_PRIVACY_VALUES = {"public", "unlisted", "private"}
YT_TIMING_VALUES = {"immediate", "scheduled"}
IST_TZ = timezone(timedelta(hours=5, minutes=30))


def youtube_publish_at_iso(value: str | None) -> str:
    """Convert an IST picker value to YouTube publishAt with +05:30. Reject past times."""
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Choose a YouTube schedule date and time.")
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Invalid YouTube schedule date and time.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST_TZ)
    else:
        parsed = parsed.astimezone(IST_TZ)
    if parsed <= datetime.now(IST_TZ):
        raise ValueError("YouTube schedule time must be in the future.")
    return parsed.strftime("%Y-%m-%dT%H:%M:%S+05:30")


def resolve_youtube_upload_options(
    privacy: str | None = "public",
    timing: str | None = "immediate",
    publish_at: str | None = None,
) -> tuple[str, str | None]:
    """Return (privacyStatus, publishAt). Scheduled uploads are always private."""
    privacy_status = str(privacy or "public").strip().lower() or "public"
    youtube_timing = str(timing or "immediate").strip().lower() or "immediate"
    if privacy_status not in YT_PRIVACY_VALUES:
        raise ValueError("YouTube visibility must be public, unlisted, or private.")
    if youtube_timing not in YT_TIMING_VALUES:
        raise ValueError("YouTube timing must be immediate or scheduled.")
    if youtube_timing == "scheduled":
        return "private", youtube_publish_at_iso(publish_at)
    return privacy_status, None


def youtube_upload_body(
    title: str,
    description: str,
    tags: list | None,
    channel_id: str,
    privacy_status: str = "public",
    publish_at: str | None = None,
) -> dict:
    safe_title = clamp_text(title, YT_TITLE_MAX).strip() or "Untitled"
    snippet = {
        "title": safe_title,
        "description": clamp_text(description, YT_DESCRIPTION_MAX),
        "categoryId": "22",
        "channelId": channel_id,
    }
    safe_tags = sanitize_youtube_tags(tags)
    if safe_tags:
        snippet["tags"] = safe_tags
    status = {
        "privacyStatus": privacy_status if privacy_status in YT_PRIVACY_VALUES else "public",
        "selfDeclaredMadeForKids": False,
    }
    if publish_at:
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
    return {
        "snippet": snippet,
        "status": status,
    }


def publish_platforms(
    *,
    post_to_youtube: bool,
    post_to_instagram: bool,
    post_to_facebook: bool,
) -> tuple[bool, bool, bool]:
    return bool(post_to_youtube), bool(post_to_instagram), bool(post_to_facebook)


def fetch_video_descriptions(creds, video_ids: list[str]) -> dict[str, dict]:
    """Return id → {title, description} for few-shot metadata examples."""
    out: dict[str, dict] = {}
    ids = [vid for vid in video_ids if vid]
    if not ids:
        return out
    try:
        youtube = build("youtube", "v3", credentials=creds)
        for i in range(0, len(ids), 50):
            batch = ids[i : i + 50]
            response = (
                youtube.videos()
                .list(id=",".join(batch), part="snippet")
                .execute()
            )
            for item in response.get("items") or []:
                vid = item.get("id")
                if not vid:
                    continue
                snippet = item.get("snippet") or {}
                out[vid] = {
                    "id": vid,
                    "title": snippet.get("title") or "",
                    "description": snippet.get("description") or "",
                }
    except Exception as exc:
        print(f"[youtube] fetch_video_descriptions failed: {exc}", flush=True)
    return out


def fetch_video_snippets(creds, video_ids: list[str]) -> dict[str, dict]:
    """Return id → {title, published_at, is_short?} for missing catalog rows."""
    out: dict[str, dict] = {}
    ids = [vid for vid in video_ids if vid]
    if not ids:
        return out
    try:
        youtube = build("youtube", "v3", credentials=creds)
        for i in range(0, len(ids), 50):
            batch = ids[i : i + 50]
            response = (
                youtube.videos()
                .list(id=",".join(batch), part="snippet,contentDetails")
                .execute()
            )
            for item in response.get("items") or []:
                vid = item.get("id")
                if not vid:
                    continue
                snippet = item.get("snippet") or {}
                out[vid] = {
                    "id": vid,
                    "title": snippet.get("title") or vid,
                    "published_at": snippet.get("publishedAt"),
                }
    except Exception as exc:
        print(f"[youtube] fetch_video_snippets failed: {exc}", flush=True)
    return out

def youtube_processing_state(item: dict) -> str:
    """ready when YouTube says the video can be watched. failed or wait otherwise."""
    status_info = item.get("status") or {}
    details = item.get("processingDetails") or {}
    upload_status = str(status_info.get("uploadStatus") or "").lower()
    processing = str(details.get("processingStatus") or "").lower()
    if upload_status in {"failed", "rejected", "deleted"} or processing in {"failed", "terminated"}:
        return "failed"
    if upload_status == "processed" or processing == "succeeded":
        return "ready"
    return "wait"


def _wait_youtube_ready(youtube, video_id: str, on_status=None) -> None:
    """Poll until YouTube finishes processing. Upload success alone is not enough."""
    import time

    deadline = time.time() + 60 * 60
    last = ""
    while time.time() < deadline:
        response = youtube.videos().list(
            part="status,processingDetails",
            id=video_id,
        ).execute()
        item = (response.get("items") or [None])[0] or {}
        state = youtube_processing_state(item)
        details = item.get("processingDetails") or {}
        status_info = item.get("status") or {}
        line = (
            f"upload={status_info.get('uploadStatus') or 'unknown'} "
            f"processing={details.get('processingStatus') or 'unknown'}"
        )
        if line != last:
            print(f"[youtube] video {video_id} {line}", flush=True)
            last = line
        if on_status:
            on_status(line)
        if state == "ready":
            return
        if state == "failed":
            reason = details.get("processingFailureReason") or line
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"YouTube did not finish processing the video: {reason}",
            )
        time.sleep(8)
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="YouTube accepted the file but did not finish processing it in time.",
    )


def _http_error_text(exc: HttpError) -> str:
    raw = getattr(exc, "content", b"")
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw or "")


def _log_youtube_http_error(channel_id: str, exc: HttpError) -> None:
    reason = exc.reason if hasattr(exc, "reason") else str(exc)
    status_code = getattr(exc, "status_code", None) or getattr(exc.resp, "status", None)
    raw_text = _http_error_text(exc)
    print(
        f"[youtube] HttpError channel={channel_id} status={status_code} reason={reason}",
        flush=True,
    )
    if raw_text:
        print(f"[youtube] HttpError body={raw_text}", flush=True)
    print(f"[youtube] HttpError str={exc}", flush=True)


def _try_set_youtube_thumbnail(youtube, channel_id: str, video_id: str, thumbnail_path: str | None) -> str | None:
    """Best-effort custom thumbnail. Returns a skip reason, or None if set/not requested."""
    path = str(thumbnail_path or "").strip()
    if not path:
        return None
    if not os.path.exists(path):
        print(
            f"[youtube] thumbnail skipped, file missing path={thumbnail_path} video_id={video_id}",
            flush=True,
        )
        return "chosen thumbnail file was missing"

    if os.path.getsize(path) > 2000000:
        try:
            with Image.open(path) as img:
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                img.save(path, "JPEG", quality=85, optimize=True)
                if os.path.getsize(path) > 2000000:
                    img.thumbnail((1280, 720))
                    img.save(path, "JPEG", quality=75, optimize=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[youtube] thumbnail compress failed, posting without custom thumbnail: {exc}", flush=True)
            return "chosen thumbnail could not be prepared"

    print(f"[youtube] setting thumbnail video_id={video_id} path={path}", flush=True)
    try:
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(path),
        ).execute()
        print(f"[youtube] thumbnail set video_id={video_id}", flush=True)
        return None
    except HttpError as exc:
        _log_youtube_http_error(channel_id, exc)
        print(
            f"[youtube] thumbnail skipped, video stays live without custom thumbnail "
            f"video_id={video_id} channel={channel_id}",
            flush=True,
        )
        reason = (exc.reason if hasattr(exc, "reason") else str(exc) or "").lower()
        body = _http_error_text(exc).lower()
        if "permission" in reason or "permission" in body or "forbidden" in body:
            return "no permission"
        return "YouTube rejected the chosen thumbnail"
    except Exception as exc:  # noqa: BLE001
        print(
            f"[youtube] thumbnail skipped ({exc}), video stays live without custom thumbnail "
            f"video_id={video_id} channel={channel_id}",
            flush=True,
        )
        return str(exc) or "YouTube rejected the chosen thumbnail"


def upload_video_to_youtube(
    creds,
    channel_id: str,
    video_path: str,
    title: str,
    description: str,
    tags: list[str],
    thumbnail_path: str = None,
    on_progress=None,
    on_status=None,
    privacy_status: str = "public",
    publish_at: str | None = None,
) -> tuple[str, str | None]:
    """
    Uploads a video to YouTube, and sets the thumbnail if provided.
    Returns (video_id, thumbnail_skip_reason). Skip reason is None when the
    chosen thumbnail was applied, or when none was requested.
    """
    try:
        youtube = build("youtube", "v3", credentials=creds)
        print(
            f"[youtube] start upload channel={channel_id} file={video_path} "
            f"thumbnail={'yes' if thumbnail_path else 'no'}",
            flush=True,
        )

        body = youtube_upload_body(
            title,
            description,
            tags,
            channel_id,
            privacy_status=privacy_status,
            publish_at=publish_at,
        )

        chunk_bytes = 8 * 1024 * 1024
        media = MediaFileUpload(video_path, chunksize=chunk_bytes, resumable=True)
        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media
        )

        response = None
        last_percent = -1
        while response is None:
            status_obj, response = request.next_chunk()
            if status_obj:
                progress = status_obj.progress()
                if progress is not None:
                    percent = int(progress * 100)
                    print(f"[youtube] upload {percent}%", flush=True)
                    if on_progress and percent != last_percent:
                        last_percent = percent
                        on_progress(percent)

        video_id = response.get("id")
        if not video_id:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="YouTube upload finished without a video id.",
            )
        print(f"[youtube] uploaded video_id={video_id} channel={channel_id}", flush=True)

        thumbnail_skip = _try_set_youtube_thumbnail(
            youtube, channel_id, video_id, thumbnail_path
        )

        _wait_youtube_ready(youtube, video_id, on_status=on_status)
        return video_id, thumbnail_skip
    except HttpError as e:
        _log_youtube_http_error(channel_id, e)
        reason = e.reason if hasattr(e, "reason") else str(e)
        if "timeout" in str(reason).lower() or "timed out" in str(reason).lower():
            detail = f"YouTube upload timed out: {reason}"
        else:
            detail = f"YouTube Upload API Error: {reason}"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )
