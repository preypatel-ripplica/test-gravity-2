"""Instagram Graph host helpers (legacy IG Login vs Unified Login)."""

from __future__ import annotations

import os
from typing import Any


def ig_login_type(connection: dict | None) -> str:
    raw = str((connection or {}).get("login_type") or "").strip().lower()
    if raw in {"unified", "facebook", "fl4b"}:
        return "unified"
    return "instagram"


def ig_graph_base(connection: dict | None = None) -> str:
    """Base URL for IG media/insights calls for this connection."""
    if ig_login_type(connection) == "unified":
        version = (os.getenv("INSTAGRAM_GRAPH_VERSION") or "v21.0").strip() or "v21.0"
        return f"https://graph.facebook.com/{version}"
    return "https://graph.instagram.com"


def ig_graph_url(connection: dict | None, path: str) -> str:
    path = path if str(path).startswith("/") else f"/{path}"
    return f"{ig_graph_base(connection)}{path}"


def connection_uses_unified(connection: dict | None) -> bool:
    return ig_login_type(connection) == "unified"
