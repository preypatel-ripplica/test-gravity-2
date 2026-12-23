"""Local preview paths. Nothing here talks to WhatsApp or production hosts."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from backend.main.config import BACKEND_ROOT, BASE_URL


def preview_root() -> Path:
    raw = (os.getenv("WEBSITE_PREVIEW_DIR") or "").strip()
    root = Path(raw) if raw else BACKEND_ROOT / "var" / "website-previews"
    root.mkdir(parents=True, exist_ok=True)
    return root


def safe_lead_key(lead_id: str) -> str:
    key = re.sub(r"[^a-zA-Z0-9._-]+", "_", (lead_id or "").strip())
    return key or "lead"


def preview_dir(lead_id: str) -> Path:
    path = preview_root() / safe_lead_key(lead_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def preview_url(lead_id: str) -> str:
    base = (BASE_URL or "http://localhost:8000").rstrip("/")
    return f"{base}/website-preview/{safe_lead_key(lead_id)}/"


def cleanup_preview_dir(lead_id: str) -> None:
    """Remove local build copies after the site is in the repo and on Pages."""
    path = preview_root() / safe_lead_key(lead_id)
    if path.exists():
        shutil.rmtree(path)
