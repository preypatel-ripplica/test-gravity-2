"""Public share tokens for tracker videos (watch + comment without login)."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any

from backend.main.config import FRONTEND_URL
from backend.main.db import video_share_links_col, weekly_trackers_col
from backend.tg.services.drive_to_gcs import is_drive_url

# Background Drive→GCS workers are daemon threads; if the API process restarts
# (or the worker dies) the card can sit on "transferring" forever. Expire those.
TRANSFER_STALE_AFTER_SEC = 10 * 60


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def playable_video_url(value: str | None) -> str:
    url = str(value or "").strip()
    if not url.startswith("http"):
        return ""
    if is_drive_url(url):
        return ""
    return url


PLUG_PUBLIC_ORIGIN = "https://plugai.ripplica.com"


def public_share_origin() -> str:
    """Doctor-facing links must never be localhost (local .env shares prod Mongo)."""
    base = str(FRONTEND_URL or "").rstrip("/")
    low = base.lower()
    if not base or "localhost" in low or "127.0.0.1" in low:
        return PLUG_PUBLIC_ORIGIN
    return base


def public_share_url(token: str) -> str:
    return f"{public_share_origin()}/share/v/{token}"


def transfer_heartbeat_at(assets: dict | None) -> datetime | None:
    assets = assets if isinstance(assets, dict) else {}
    for key in ("video_transfer_updated_at", "video_transfer_started_at"):
        parsed = _parse_iso(assets.get(key))
        if parsed is not None:
            return parsed
    return None


def is_transfer_stale(assets: dict | None, *, now: datetime | None = None) -> bool:
    assets = assets if isinstance(assets, dict) else {}
    if str(assets.get("video_transfer_status") or "").strip() != "transferring":
        return False
    beat = transfer_heartbeat_at(assets)
    if beat is None:
        # Legacy stuck rows with no heartbeat — treat as dead so staff can retry.
        return True
    current = now or datetime.now(timezone.utc)
    if beat.tzinfo is None:
        beat = beat.replace(tzinfo=timezone.utc)
    return (current - beat).total_seconds() >= TRANSFER_STALE_AFTER_SEC


def fail_stale_transfer(
    assets: dict | None,
    *,
    error: str = "Drive copy stalled — paste the link again or upload the file",
) -> dict:
    next_assets = dict(assets or {})
    next_assets["video_transfer_status"] = "failed"
    next_assets["video_transfer_error"] = str(error or "")[:500]
    next_assets["video_transfer_updated_at"] = _now_iso()
    return next_assets


def reconcile_card_transfer(card: dict | None) -> bool:
    """Mark a stuck transferring card as failed. Returns True if the card changed."""
    if not isinstance(card, dict):
        return False
    assets = dict(card.get("assets") or {})
    if not is_transfer_stale(assets):
        return False
    card["assets"] = fail_stale_transfer(assets)
    return True


def ensure_share_link(
    *,
    project_id: str,
    year: int,
    month: int,
    week: int,
    card_id: str,
    title: str = "",
    video_url: str = "",
    created_by: str = "",
    reset: bool = False,
) -> dict:
    """Create or refresh the public share row for a card. Returns the link doc + share_url.

    reset=True: new Drive paste — keep the same /share/v/token so early visitors see
    "preparing" instead of 404, and clear the previous playable video until the copy finishes.
    """
    col = video_share_links_col()
    query = {
        "project_id": project_id,
        "year": int(year),
        "month": int(month),
        "week": int(week),
        "card_id": str(card_id),
    }
    existing = col.find_one(query, {"_id": 0})
    playable = playable_video_url(video_url)
    now = _now_iso()
    if existing:
        token = str(existing.get("token") or "") or secrets.token_urlsafe(16)
        updates = {
            "token": token,
            "title": str(title or existing.get("title") or "").strip(),
            "updated_at": now,
        }
        if reset:
            # Same public URL; hide the old cut until the new one is ready.
            updates["video_url"] = playable
            updates["status"] = "ready" if playable else "transferring"
            if created_by:
                updates["created_by"] = created_by
        elif playable:
            updates["video_url"] = playable
            updates["status"] = "ready"
        col.update_one(query, {"$set": updates})
        doc = {**existing, **updates}
    else:
        token = secrets.token_urlsafe(16)
        doc = {
            **query,
            "token": token,
            "title": str(title or "").strip(),
            "video_url": playable,
            "status": "ready" if playable else "transferring",
            "created_at": now,
            "updated_at": now,
            "created_by": created_by or "",
        }
        col.insert_one(dict(doc))
        doc.pop("_id", None)
    doc["share_url"] = public_share_url(token)
    return doc


def get_share_by_token(token: str) -> dict | None:
    raw = str(token or "").strip()
    if not raw:
        return None
    return video_share_links_col().find_one({"token": raw}, {"_id": 0})


def load_share_card(link: dict) -> tuple[dict | None, dict | None]:
    """Return (week_doc, card) for a share link."""
    if not link:
        return None, None
    doc = weekly_trackers_col().find_one(
        {
            "project_id": link.get("project_id"),
            "year": int(link.get("year") or 0),
            "month": int(link.get("month") or 0),
            "week": int(link.get("week") or 0),
        },
        {"_id": 0},
    )
    if not doc:
        return None, None
    card_id = str(link.get("card_id") or "")
    card = next(
        (row for row in (doc.get("cards") or []) if isinstance(row, dict) and str(row.get("id")) == card_id),
        None,
    )
    return doc, card


def sync_share_video_url(link: dict, video_url: str) -> dict:
    playable = playable_video_url(video_url)
    if not playable:
        return link
    video_share_links_col().update_one(
        {"token": link["token"]},
        {"$set": {"video_url": playable, "status": "ready", "updated_at": _now_iso()}},
    )
    return {**link, "video_url": playable, "status": "ready", "share_url": public_share_url(link["token"])}


def mark_card_public_share(card: dict, link: dict) -> None:
    """Store share token on the card assets for staff UI."""
    assets = dict(card.get("assets") or {})
    assets["public_share_token"] = link.get("token") or ""
    assets["public_share_url"] = link.get("share_url") or public_share_url(str(link.get("token") or ""))
    if playable_video_url(assets.get("video_url")):
        assets["video_transfer_status"] = "ready"
    card["assets"] = assets
