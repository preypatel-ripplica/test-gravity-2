"""CMS-shaped collection JSON stored on the lead until a client project exists."""

from __future__ import annotations

from typing import Any

from backend.website.schema_presets import SCHEMA_PRESETS


def collections_payload(brief: dict) -> dict[str, Any]:
    collections = brief.get("collections") or {}
    payload = {}
    mapping = {
        "blogs": "blogs",
        "treatments": "other",
    }
    for kind, preset_id in mapping.items():
        entries = []
        for item in collections.get(kind) or []:
            if not isinstance(item, dict) or not item.get("slug"):
                continue
            if kind == "blogs":
                entry = {
                    "slug": item.get("slug") or "",
                    "title": item.get("title") or "",
                    "excerpt": item.get("excerpt") or "",
                    "publishedAt": item.get("publishedAt") or "",
                    "readingTime": item.get("readingTime") or "",
                    "category": item.get("category") or "",
                    "image": {"media_id": "", "src": item.get("image") or "", "alt": item.get("title") or ""},
                    "body": [item.get("body") or item.get("excerpt") or ""],
                }
            else:
                entry = {
                    "slug": item.get("slug") or "",
                    "title": item.get("title") or "",
                    "status": "published",
                    "summary": item.get("excerpt") or "",
                    "heroMedia": {"media_id": "", "src": "", "alt": ""},
                    "fields": [{"label": "Details", "value": item.get("body") or item.get("title") or "", "attachedMedia": {"media_id": "", "src": "", "alt": ""}}],
                }
            entries.append({
                "slug": item.get("slug"),
                "status": "published",
                "entry": entry,
            })
        payload[kind] = {
            "preset": preset_id,
            "schema": (SCHEMA_PRESETS.get(preset_id) or {}).get("schema") or {},
            "entries": entries,
        }
    return payload
