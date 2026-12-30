"""Channel-independent build steps. Callers persist the returned lead fields."""

from __future__ import annotations

import mimetypes
import os
from copy import deepcopy
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from backend.website_build.brief import brief_summary, compile_brief
from backend.website_build.cms import collections_payload
from backend.website_build.github_repo import PublishError, github_owner, github_token
from backend.website_build.gpt_html import generate_html_site, html_checks, variable_page
from backend.website_build.local_preview import install_local_media
from backend.website_build.paths import cleanup_preview_dir, preview_dir, preview_url, safe_lead_key
from backend.website_build.publish import publish_site

_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/svg+xml": ".svg",
}
_MAX_IMAGE_BYTES = 2_000_000


def _build(lead: dict) -> dict[str, Any]:
    build = lead.get("build") or {}
    return deepcopy(build) if isinstance(build, dict) else {}


def intake_ready(lead: dict) -> bool:
    about = lead.get("about") or {}
    has_source = bool(
        (about.get("website_url") or "").strip()
        or (about.get("listing_name") or "").strip()
        or (about.get("transcript") or "").strip()
    )
    return bool(has_source and (lead.get("confirmed") or []))


def default_direction(brief: dict) -> dict[str, Any]:
    business = brief.get("business") or {}
    name = " ".join(str(business.get("name") or "this business").split())
    label, _filename = variable_page(brief)
    notes = " ".join(str((brief.get("design") or {}).get("notes") or "").split())
    summary = (
        f"A modern website for {name} with Home, About, {label}, Blogs, and Contact, "
        "and a Book appointment button."
    )
    if notes:
        summary = f"{summary} Customer notes: {notes[:240]}"
    return {
        "look": "modern",
        "pages": ["Home", "About", label, "Blogs", "Contact"],
        "summary": summary,
        "notes": notes,
        "business_name": name,
    }


def compile_lead_brief(lead: dict) -> dict[str, Any]:
    if not intake_ready(lead):
        return {"ok": False, "reason": "The business details are not ready yet."}
    brief = compile_brief(lead)
    build = _build(lead)
    build["brief"] = brief
    build["cms"] = collections_payload(brief)
    build["status"] = build.get("status") or "brief_ready"
    return {
        "ok": True,
        "brief": brief,
        "summary": brief_summary(brief),
        "fields": {"build": build, "whatsapp.stage": "direction"},
    }


def propose_lead_direction(lead: dict, notes: str = "") -> dict[str, Any]:
    build = _build(lead)
    brief = build.get("brief") or (compile_brief(lead) if intake_ready(lead) else None)
    if not brief:
        return {"ok": False, "reason": "Compile the site brief before proposing a direction."}
    direction = default_direction(brief)
    extra = " ".join((notes or build.get("direction_notes") or "").split())
    if extra:
        direction["notes"] = extra[:500]
        direction["summary"] = f"{direction['summary']} Customer notes: {extra[:240]}"
    build["brief"] = brief
    build["cms"] = collections_payload(brief)
    build["direction"] = direction
    build["approved"] = False
    build["status"] = "direction_proposed"
    return {
        "ok": True,
        "direction": direction,
        "summary": brief_summary(brief),
        "fields": {"build": build, "whatsapp.stage": "direction"},
    }


def save_lead_direction_notes(lead: dict, notes: str) -> dict[str, Any]:
    text = " ".join((notes or "").split())
    if not text:
        return {"ok": False, "reason": "No suggestion was given."}
    build = _build(lead)
    if not build.get("direction"):
        return {"ok": False, "reason": "Propose a direction before saving suggestions."}
    rounds = int(build.get("suggestion_rounds") or 0) + 1
    build["direction_notes"] = text[:500]
    build["suggestion_rounds"] = rounds
    build["approved"] = False
    build["status"] = "direction_notes"
    return {
        "ok": True,
        "notes": build["direction_notes"],
        "suggestion_rounds": rounds,
        "fields": {"build": build, "whatsapp.stage": "direction"},
    }


def approve_lead_direction(lead: dict) -> dict[str, Any]:
    build = _build(lead)
    if not build.get("direction"):
        return {"ok": False, "reason": "There is no direction to approve yet."}
    build["approved"] = True
    build["status"] = "direction_approved"
    return {"ok": True, "direction": build["direction"], "fields": {"build": build, "whatsapp.stage": "build"}}


def build_status(lead: dict) -> dict[str, Any]:
    build = _build(lead)
    return {
        "status": build.get("status") or "not_started",
        "approved": bool(build.get("approved")),
        "preview_url": build.get("preview_url") or "",
        "repo_url": build.get("repo_url") or "",
        "error": build.get("error") or "",
        "engine": build.get("engine") or "",
    }


def _safe_media_name(name: str, fallback: str) -> str:
    cleaned = "".join(char if char.isalnum() or char in {".", "-", "_"} else "-" for char in (name or ""))
    return cleaned.strip(".-") or fallback


def _download_image(url: str, dest_dir: Path, filename: str) -> Path | None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    try:
        from backend.bot.website_facts import _public_host
        if not _public_host(parsed.hostname):
            return None
    except Exception:
        return None
    try:
        with httpx.Client(timeout=8.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as client:
            response = client.get(url)
            final_host = urlparse(str(response.url)).hostname or ""
            if not _public_host(final_host):
                return None
            response.raise_for_status()
            content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
            suffix = _IMAGE_TYPES.get(content_type) or Path(parsed.path).suffix.lower()
            if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"}:
                guessed = mimetypes.guess_extension(content_type or "") or ""
                suffix = guessed if guessed in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"} else ""
            if not suffix or len(response.content) < 32 or len(response.content) > _MAX_IMAGE_BYTES:
                return None
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / _safe_media_name(Path(filename).stem + suffix, f"image{suffix}")
            dest.write_bytes(response.content)
            return dest
    except Exception as exc:
        print(f"WEBSITE BUILD image download failed: {type(exc).__name__}", flush=True)
        return None


def _localize_brief_media(lead: dict, brief: dict) -> dict:
    """Point uploads and copied source images at the preview media folder."""
    key = safe_lead_key(str(lead.get("id") or "lead"))
    media_dir = preview_dir(str(lead.get("id") or "lead")) / "media"
    media = brief.get("media") or {}
    kept = {"logo": [], "photos": []}
    for group in ("logo", "photos"):
        for item in media.get(group) or []:
            local = str(item.get("local_path") or "")
            url = str(item.get("url") or "")
            if local and Path(local).is_file():
                item["url"] = f"/website-preview/{key}/media/{Path(local).name}"
                kept[group].append(item)
                continue
            if url.startswith(("http://", "https://")):
                downloaded = _download_image(url, media_dir, item.get("filename") or group)
                if not downloaded:
                    continue
                item["local_path"] = str(downloaded)
                item["url"] = f"/website-preview/{key}/media/{downloaded.name}"
                kept[group].append(item)
                continue
            if url:
                kept[group].append(item)
        media[group] = kept[group][: 1 if group == "logo" else 8]
    brief["media"] = media
    return brief


def _can_publish() -> bool:
    from backend.website_build.cloudflare_publish import cloudflare_account, cloudflare_token

    return bool(github_owner() and github_token() and cloudflare_token() and cloudflare_account())


def run_lead_build(lead: dict, *, use_model: bool = True) -> dict[str, Any]:
    build = _build(lead)
    lookup = ((lead.get("whatsapp") or {}).get("last_lookup") or {})
    signals = lookup.get("signals") or {}
    if lookup.get("out_of_scope") or signals.get("login_or_account") or signals.get("cart_checkout_or_payment") or signals.get("commerce_site"):
        return {"ok": False, "reason": "This website is out of scope for the static preview.", "fields": {}}
    if not build.get("approved"):
        return {"ok": False, "reason": "The customer has not approved the direction yet.", "fields": {}}
    brief = compile_brief(lead)
    direction = build.get("direction") or default_direction(brief)
    if build.get("direction_notes"):
        direction = {**direction, "notes": build["direction_notes"]}
    brief = _localize_brief_media(lead, brief)
    lead_id = str(lead.get("id") or "lead")
    out_dir = preview_dir(lead_id) / "out"
    try:
        if use_model:
            generate_html_site(brief, out_dir, direction)
        elif not (out_dir / "index.html").is_file():
            return {
                "ok": False,
                "reason": "GPT HTML generation is required for this build.",
                "fields": {},
            }
    except Exception as exc:
        build["status"] = "failed"
        build["error"] = str(exc)
        return {"ok": False, "reason": build["error"], "fields": {"build": build}}

    return finish_lead_build(lead, brief, build)


def finish_lead_build(lead: dict, brief: dict | None = None, build: dict | None = None) -> dict[str, Any]:
    build = build if isinstance(build, dict) else _build(lead)
    brief = brief or build.get("brief") or compile_brief(lead)
    lead_id = str(lead.get("id") or "lead")
    out_dir = preview_dir(lead_id) / "out"
    install_local_media(lead, out_dir, brief)
    checks = html_checks(out_dir, brief)
    if checks:
        build["status"] = "failed"
        build["error"] = "; ".join(checks)
        return {"ok": False, "reason": build["error"], "fields": {"build": build}}

    url = preview_url(lead_id)
    repo_url = ""
    engine = "gpt-html"
    published_ok = False
    if _can_publish() and (os.getenv("WEBSITE_PUBLISH") or "1").strip() != "0":
        try:
            source = brief.get("source") or {}
            business = brief.get("business") or {}
            published = publish_site(
                lead_id,
                out_dir,
                site_name=str(business.get("name") or ""),
                website_url=str(source.get("website_url") or ""),
                listing_name=str(source.get("listing_name") or ""),
                doctor_name=str(business.get("name") or ""),
            )
            url = published["preview_url"]
            repo_url = published["repo_url"]
            engine = "gpt-html-pages"
            published_ok = True
        except PublishError as exc:
            build["status"] = "failed"
            build["error"] = str(exc)
            return {"ok": False, "reason": build["error"], "fields": {"build": build}}

    if published_ok and build.get("revision_done"):
        cleanup_preview_dir(lead_id)

    build.update({
        "brief": brief,
        "cms": collections_payload(brief),
        "status": "preview_ready",
        "preview_url": url,
        "repo_url": repo_url,
        "engine": engine,
        "error": "",
        "gpt_response_id": "",
    })
    return {
        "ok": True,
        "preview_url": url,
        "engine": engine,
        "fields": {
            "build": build,
            "last_step": "preview",
            "status": "preview",
            "whatsapp.stage": "preview",
        },
    }
