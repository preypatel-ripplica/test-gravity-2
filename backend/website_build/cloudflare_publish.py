"""Deploy a static HTML folder to Cloudflare Pages with the Pages API."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Any

import blake3
import httpx

from backend.main import config as _config  # noqa: F401  # load backend/.env
from backend.website_build.github_repo import PublishError, assert_no_project_secrets

_API = "https://api.cloudflare.com/client/v4"
_RETRY_STATUSES = {429, 500, 502, 503, 504}


def cloudflare_token() -> str:
    return (os.getenv("CLOUDFLARE_API_TOKEN") or "").strip()


def cloudflare_account() -> str:
    return (os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip()


def _require_cloudflare() -> tuple[str, str]:
    token = cloudflare_token()
    account = cloudflare_account()
    if not token:
        raise PublishError("CLOUDFLARE_API_TOKEN is not set.")
    if not account:
        raise PublishError("CLOUDFLARE_ACCOUNT_ID is not set.")
    return token, account


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _cf(
    method: str,
    path: str,
    *,
    token: str,
    json_body: Any = None,
    data: dict | None = None,
    files: dict | None = None,
    allow: set[int] | None = None,
) -> httpx.Response:
    url = path if path.startswith("https://") else f"{_API}{path}"
    last_error = "Cloudflare request failed."
    for attempt in range(3):
        try:
            response = httpx.request(
                method,
                url,
                headers=_headers(token),
                json=json_body,
                data=data,
                files=files,
                timeout=60.0,
            )
        except httpx.HTTPError as exc:
            last_error = str(exc)
            time.sleep(1 + attempt)
            continue
        if response.status_code in (allow or set()):
            return response
        if response.status_code in _RETRY_STATUSES and attempt < 2:
            time.sleep(1 + attempt)
            continue
        payload = {}
        try:
            payload = response.json()
        except Exception:
            payload = {}
        if response.status_code >= 400 or payload.get("success") is False:
            detail = ""
            errors = payload.get("errors") if isinstance(payload, dict) else None
            if isinstance(errors, list) and errors:
                detail = "; ".join(str(item.get("message") or item) for item in errors if item)
            raise PublishError(detail or response.text.strip() or f"Cloudflare {method} {path} failed.")
        return response
    raise PublishError(last_error)


def pages_asset_hash(content: bytes, filename: str) -> str:
    extension = Path(filename).suffix[1:]
    digest = blake3.blake3(base64.b64encode(content) + extension.encode("utf-8")).hexdigest()
    return digest[:32]


def pages_project_exists(project: str) -> bool:
    token, account = _require_cloudflare()
    response = _cf("GET", f"/accounts/{account}/pages/projects/{project}", token=token, allow={404})
    if response.status_code == 404:
        return False
    payload = response.json()
    return bool(payload.get("success") and payload.get("result"))


def ensure_pages_project(project: str) -> None:
    if pages_project_exists(project):
        return
    token, account = _require_cloudflare()
    created = _cf(
        "POST",
        f"/accounts/{account}/pages/projects",
        token=token,
        json_body={"name": project, "production_branch": "main"},
        allow={409},
    )
    if created.status_code == 409 or pages_project_exists(project):
        return
    payload = created.json()
    if not payload.get("success"):
        raise PublishError("Could not create the Cloudflare Pages project.")


def _site_files(site_dir: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(Path(site_dir).rglob("*")):
        if path.is_file() and ".git" not in path.parts:
            files.append(path)
    return files


def pages_preview_url(project: str, project_info: dict | None = None) -> str:
    """Use the hostname Cloudflare actually assigned, not the project name."""
    info = project_info or {}
    host = str(info.get("subdomain") or "").strip().casefold()
    host = host.removeprefix("https://").removeprefix("http://").split("/", 1)[0].strip(".")
    if host.endswith(".pages.dev") and host != "pages.dev":
        return f"https://{host}/"
    slug = re.sub(r"[^a-z0-9-]+", "-", (project or "").casefold()).strip("-")
    if not slug:
        raise PublishError("Cloudflare did not return a Pages address.")
    return f"https://{slug}.pages.dev/"


def confirm_preview_opens(url: str) -> None:
    last = "The preview link did not open."
    headers = {"User-Agent": "Mozilla/5.0 (compatible; PlugPreviewCheck/1.0)"}
    for attempt in range(4):
        try:
            response = httpx.get(url, headers=headers, timeout=20, follow_redirects=True)
        except httpx.HTTPError as exc:
            last = str(exc)
            time.sleep(2 + attempt)
            continue
        if response.status_code == 200 and b"<html" in response.content[:4000].lower():
            return
        last = f"HTTP {response.status_code}"
        time.sleep(2 + attempt)
    raise PublishError(f"The preview link did not open: {last}")


def deploy_pages(site_dir: Path, project: str) -> dict[str, Any]:
    if not (site_dir / "index.html").is_file():
        raise PublishError("Cannot deploy: index.html is missing.")
    assert_no_project_secrets(site_dir)
    token, account = _require_cloudflare()
    ensure_pages_project(project)
    jwt_response = _cf(
        "GET",
        f"/accounts/{account}/pages/projects/{project}/upload-token",
        token=token,
    )
    jwt = str(((jwt_response.json() or {}).get("result") or {}).get("jwt") or "")
    if not jwt:
        raise PublishError("Cloudflare did not return a Pages upload token.")

    manifest: dict[str, str] = {}
    assets: dict[str, dict[str, Any]] = {}
    for path in _site_files(site_dir):
        content = path.read_bytes()
        key = pages_asset_hash(content, path.name)
        relative = "/" + path.relative_to(site_dir).as_posix()
        manifest[relative] = key
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        assets[key] = {
            "base64": True,
            "key": key,
            "metadata": {"contentType": content_type},
            "value": base64.b64encode(content).decode("ascii"),
        }

    missing_response = _cf(
        "POST",
        "/pages/assets/check-missing",
        token=jwt,
        json_body={"hashes": list(assets)},
    )
    missing = (missing_response.json() or {}).get("result") or []
    upload_payload = [assets[key] for key in missing if key in assets]
    if upload_payload:
        uploaded = _cf("POST", "/pages/assets/upload", token=jwt, json_body=upload_payload)
        unsuccessful = ((uploaded.json() or {}).get("result") or {}).get("unsuccessful_keys") or []
        if unsuccessful:
            raise PublishError("Cloudflare did not store every site file.")
    _cf("POST", "/pages/assets/upsert-hashes", token=jwt, json_body={"hashes": list(assets)})

    deployed = _cf(
        "POST",
        f"/accounts/{account}/pages/projects/{project}/deployments",
        token=token,
        files={
            "manifest": (None, json.dumps(manifest)),
            "branch": (None, "main"),
        },
    )
    result = (deployed.json() or {}).get("result") or {}
    project_info = (_cf("GET", f"/accounts/{account}/pages/projects/{project}", token=token).json() or {}).get("result") or {}
    preview = pages_preview_url(project, project_info)
    confirm_preview_opens(preview)
    deployment = str(result.get("url") or "").rstrip("/")
    if deployment:
        deployment = deployment + "/"
    return {"project": project, "preview_url": preview, "deployment_url": deployment, "output": ""}


def publish_pages(lead_id: str, site_dir: Path, project: str = "") -> dict[str, Any]:
    if not project:
        raise PublishError("A Pages project name is required.")
    return deploy_pages(site_dir, project)
