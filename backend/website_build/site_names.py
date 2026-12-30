"""Choose a short public name for a GitHub repo and Cloudflare Pages project."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_PLATFORM_SUFFIXES = (
    ".vercel.app",
    ".netlify.app",
    ".herokuapp.com",
    ".onrender.com",
    ".firebaseapp.com",
    ".azurewebsites.net",
    ".amplifyapp.com",
    ".github.io",
    ".pages.dev",
    ".web.app",
    ".workers.dev",
    ".fly.dev",
    ".surge.sh",
)
_BLOCKED_SLUGS = {
    "amplifyapp",
    "app",
    "azurewebsites",
    "cloudflare",
    "firebase",
    "firebaseapp",
    "github",
    "google",
    "heroku",
    "herokuapp",
    "netlify",
    "onrender",
    "pages",
    "surge",
    "vercel",
    "web",
    "workers",
    "www",
}
_COMMON_TLDS = {"com", "in", "org", "net", "co", "io", "ai", "dev", "info", "biz"}
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov"}


def slug_part(value: str) -> str:
    text = (value or "").casefold().replace("&", " and ").replace("'", "")
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return re.sub(r"-{2,}", "-", slug)[:58].strip("-")


def _usable_slug(value: str) -> str:
    slug = slug_part(value)
    if not slug or slug in _BLOCKED_SLUGS:
        return ""
    return slug


def slug_from_website(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    host = (urlparse(raw).hostname or "").casefold().removeprefix("www.")
    if not host:
        return ""
    for suffix in _PLATFORM_SUFFIXES:
        if host == suffix.removeprefix(".") or host.endswith(suffix):
            return _usable_slug(host[: -len(suffix)])
    parts = [part for part in host.split(".") if part]
    if not parts:
        return ""
    if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL:
        return _usable_slug(parts[-3])
    if len(parts) >= 2 and (parts[-1] in _COMMON_TLDS or len(parts[-1]) <= 3):
        return _usable_slug(parts[-2])
    return _usable_slug(parts[0])


def doctor_slug(name: str) -> str:
    return slug_part(name)


def surname_slug(name: str) -> str:
    parts = [part for part in doctor_slug(name).split("-") if part and part not in {"dr", "doctor"}]
    return parts[-1] if parts else ""


def without_surname(name: str) -> str:
    slug = doctor_slug(name)
    surname = surname_slug(name)
    if not slug or not surname or not slug.endswith("-" + surname):
        return ""
    trimmed = slug[: -(len(surname) + 1)].strip("-")
    return trimmed if trimmed and trimmed not in {"dr", "doctor"} else ""


def preferred_slug(*, website_url: str = "", listing_name: str = "", doctor_name: str = "") -> str:
    website = slug_from_website(website_url)
    if website:
        return website
    listing = slug_part(listing_name)
    if listing:
        return listing
    return doctor_slug(doctor_name) or "clinic"


def slug_candidates(*, website_url: str = "", listing_name: str = "", doctor_name: str = "") -> list[str]:
    preferred = preferred_slug(
        website_url=website_url,
        listing_name=listing_name,
        doctor_name=doctor_name,
    )
    doctor = doctor_slug(doctor_name)
    surname = surname_slug(doctor_name)
    short_doctor = without_surname(doctor_name)
    candidates = [preferred]
    if surname and surname not in preferred:
        candidates.append(f"{preferred}-{surname}"[:58].strip("-"))
    if doctor:
        candidates.append(doctor)
    if short_doctor:
        candidates.append(short_doctor)
    if doctor and surname and not doctor.endswith("-" + surname):
        candidates.append(f"{doctor}-{surname}"[:58].strip("-"))
    seen: set[str] = set()
    unique: list[str] = []
    for item in candidates:
        slug = _usable_slug(item)
        if slug and slug not in seen:
            seen.add(slug)
            unique.append(slug)
    return unique or ["clinic"]


def hints_from_site(site_dir: Path, **overrides: str) -> dict[str, str]:
    hints = {
        "website_url": (overrides.get("website_url") or "").strip(),
        "listing_name": (overrides.get("listing_name") or "").strip(),
        "doctor_name": (overrides.get("doctor_name") or overrides.get("site_name") or "").strip(),
        "display_name": (overrides.get("site_name") or overrides.get("doctor_name") or "").strip(),
    }
    info_path = Path(site_dir) / "site-info.json"
    payload: dict[str, Any] = {}
    if info_path.is_file():
        try:
            loaded = json.loads(info_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload = loaded
        except Exception:
            payload = {}
    facts = payload.get("facts") if isinstance(payload.get("facts"), dict) else {}
    source_urls = payload.get("source_urls") if isinstance(payload.get("source_urls"), list) else []
    if not hints["website_url"] and source_urls:
        hints["website_url"] = str(source_urls[0] or "").strip()
    if not hints["listing_name"]:
        hints["listing_name"] = str(facts.get("clinic") or payload.get("listing_name") or "").strip()
    if not hints["doctor_name"]:
        hints["doctor_name"] = str(facts.get("name") or "").strip()
    if not hints["display_name"]:
        hints["display_name"] = hints["doctor_name"] or hints["listing_name"]
    if not hints["doctor_name"] or not hints["display_name"]:
        index = Path(site_dir) / "index.html"
        if index.is_file():
            match = re.search(r"<title>(.*?)</title>", index.read_text(encoding="utf-8"), re.I | re.S)
            if match:
                title = re.sub(r"\s+", " ", match.group(1)).strip()
                first = title.split("|")[0].strip()
                hints["doctor_name"] = hints["doctor_name"] or first
                hints["display_name"] = hints["display_name"] or first
    return hints
