"""Publish a local HTML folder to a private GitHub repo and Cloudflare Pages."""

from __future__ import annotations

import argparse
import shutil
import time
from pathlib import Path
from typing import Any

from backend.website_build.cloudflare_publish import pages_project_exists, publish_pages
from backend.website_build.github_repo import (
    PublishError,
    copy_site_files,
    github_owner,
    github_readme,
    github_repo_exists,
    github_token,
    publish_repo,
    write_readme,
)
from backend.website_build.paths import preview_dir
from backend.website_build.site_names import hints_from_site, preferred_slug, slug_candidates

_PERMANENT_MARKERS = (
    "is not set",
    "authentication failed",
    "bad credentials",
    "refusing to publish",
    "missing index.html",
    "could not find a free",
    "publish must copy",
)


def _can_check_names() -> bool:
    from backend.website_build.cloudflare_publish import cloudflare_account, cloudflare_token

    return bool(github_owner() and github_token() and cloudflare_token() and cloudflare_account())


def choose_publish_slug(hints: dict[str, str]) -> str:
    candidates = slug_candidates(
        website_url=hints.get("website_url") or "",
        listing_name=hints.get("listing_name") or "",
        doctor_name=hints.get("doctor_name") or "",
    )
    preferred = preferred_slug(
        website_url=hints.get("website_url") or "",
        listing_name=hints.get("listing_name") or "",
        doctor_name=hints.get("doctor_name") or "",
    )
    if not _can_check_names():
        return preferred
    display = (hints.get("display_name") or hints.get("doctor_name") or "").strip()
    for slug in candidates:
        repo_taken = github_repo_exists(slug)
        pages_taken = pages_project_exists(slug)
        if not repo_taken and not pages_taken:
            return slug
        readme = github_readme(slug) if repo_taken else ""
        if display and display in readme:
            return slug
    raise PublishError("Could not find a free GitHub or Pages name for this site.")


def _permanent_publish_error(exc: Exception) -> bool:
    text = str(exc).casefold()
    return any(marker in text for marker in _PERMANENT_MARKERS)


def _publish_once(
    lead_id: str,
    site_dir: Path,
    site_name: str = "",
    website_url: str = "",
    listing_name: str = "",
    doctor_name: str = "",
    project: str = "",
) -> dict[str, Any]:
    site_dir = Path(site_dir)
    hints = hints_from_site(
        site_dir,
        site_name=site_name,
        website_url=website_url,
        listing_name=listing_name,
        doctor_name=doctor_name or site_name,
    )
    slug = (project or "").strip() or choose_publish_slug(hints)
    display = hints.get("display_name") or slug
    staged = preview_dir(lead_id) / "site"
    if staged.exists():
        shutil.rmtree(staged)
    copy_site_files(site_dir, staged)
    write_readme(staged, site_name=display)
    repo = publish_repo(lead_id, staged, site_name=display, repo=slug)
    pages = publish_pages(lead_id, staged, project=slug)
    write_readme(staged, site_name=display, preview_url=pages["preview_url"])
    repo = publish_repo(lead_id, staged, preview_url=pages["preview_url"], site_name=display, repo=slug)
    return {
        "ok": True,
        "lead_id": lead_id,
        "project": slug,
        "repo_url": repo["repo_url"],
        "preview_url": pages["preview_url"],
    }


def publish_site(
    lead_id: str,
    site_dir: Path,
    site_name: str = "",
    website_url: str = "",
    listing_name: str = "",
    doctor_name: str = "",
    project: str = "",
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            return _publish_once(
                lead_id,
                site_dir,
                site_name=site_name,
                website_url=website_url,
                listing_name=listing_name,
                doctor_name=doctor_name,
                project=project,
            )
        except PublishError as exc:
            last_error = exc
            if _permanent_publish_error(exc) or attempt == 2:
                raise
            time.sleep(1 + attempt)
    raise last_error or PublishError("Publish failed.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish a static HTML site. Does not call GPT or WhatsApp.")
    parser.add_argument("--lead-id", required=True)
    parser.add_argument("--site-dir", required=True)
    parser.add_argument("--site-name", default="")
    parser.add_argument("--website-url", default="")
    parser.add_argument("--listing-name", default="")
    parser.add_argument("--doctor-name", default="")
    parser.add_argument("--project", default="", help="Optional GitHub/Pages name. Use a random name for tests.")
    args = parser.parse_args()
    try:
        result = publish_site(
            args.lead_id,
            Path(args.site_dir),
            site_name=args.site_name,
            website_url=args.website_url,
            listing_name=args.listing_name,
            doctor_name=args.doctor_name,
            project=args.project,
        )
    except PublishError as exc:
        raise SystemExit(str(exc)) from exc
    print(result["repo_url"])
    print(result["preview_url"])


if __name__ == "__main__":
    main()
