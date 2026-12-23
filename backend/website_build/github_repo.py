"""Create a private GitHub repo for one static site and upload the HTML files."""

from __future__ import annotations

import base64
import os
import shutil
import time
from pathlib import Path
from typing import Any

import httpx

from backend.main import config as _config  # noqa: F401  # load backend/.env

_SKIP_NAMES = {
    "raw-response.txt",
    "usage.json",
    "site-info.json",
    "homepage-info.json",
    "prompt.json",
    "screenshots",
    ".git",
    ".env",
    ".env.local",
    "credentials.json",
}
_SECRET_FILE_SUFFIXES = {".pem", ".key", ".p12", ".env"}
_SECRET_MARKERS = (
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GITHUB_OWNER",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "github_pat_",
    "ghp_",
    "cfat_",
)
_SITE_AUTHOR = "Plug Website Builder"
_SITE_EMAIL = "website-builder@local"
_GITHUB_API = "https://api.github.com"
_RETRY_STATUSES = {429, 500, 502, 503, 504}


class PublishError(RuntimeError):
    """Raised when GitHub or Cloudflare publish cannot continue."""


def github_owner() -> str:
    return (os.getenv("GITHUB_OWNER") or "").strip()


def github_token() -> str:
    return (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()


def _redact(text: str) -> str:
    token = github_token()
    cleaned = text or ""
    if token:
        cleaned = cleaned.replace(token, "***")
    return cleaned


def _require_github() -> tuple[str, str]:
    owner = github_owner()
    token = github_token()
    if not owner:
        raise PublishError("GITHUB_OWNER is not set.")
    if not token:
        raise PublishError("GITHUB_TOKEN is not set.")
    return owner, token


def _headers() -> dict[str, str]:
    _owner, token = _require_github()
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Plug-Website-Builder",
    }


def _github(method: str, path: str, *, json: dict | None = None, allow: set[int] | None = None) -> httpx.Response:
    url = path if path.startswith("https://") else f"{_GITHUB_API}{path}"
    last_error = "GitHub request failed."
    for attempt in range(3):
        try:
            response = httpx.request(method, url, headers=_headers(), json=json, timeout=30.0)
        except httpx.HTTPError as exc:
            last_error = _redact(str(exc))
            time.sleep(1 + attempt)
            continue
        if response.status_code in (allow or set()):
            return response
        if response.status_code in _RETRY_STATUSES and attempt < 2:
            time.sleep(1 + attempt)
            continue
        if response.status_code >= 400:
            raise PublishError(_redact(response.text.strip()) or f"GitHub {method} {path} failed.")
        return response
    raise PublishError(last_error)


def _skip_name(name: str) -> bool:
    lowered = name.casefold()
    if name in _SKIP_NAMES or name.startswith("."):
        return True
    if lowered in {".env", "credentials.json"} or lowered.startswith(".env."):
        return True
    return Path(name).suffix.casefold() in _SECRET_FILE_SUFFIXES


def _ignore_secret_files(_directory: str, names: list[str]) -> set[str]:
    return {name for name in names if _skip_name(name)}


def copy_site_files(source: Path, dest: Path) -> list[str]:
    source = Path(source)
    dest = Path(dest)
    if not source.is_dir():
        raise PublishError(f"Site folder not found: {source}")
    if source.resolve() == dest.resolve():
        raise PublishError("Publish must copy site files into a clean folder.")
    dest.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for item in sorted(source.iterdir()):
        if _skip_name(item.name):
            continue
        target = dest / item.name
        if item.resolve() == target.resolve():
            copied.append(item.name)
            continue
        if item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(item, target, ignore=_ignore_secret_files)
        else:
            shutil.copy2(item, target)
        copied.append(item.name)
    if not (dest / "index.html").is_file():
        raise PublishError("Site folder is missing index.html.")
    assert_no_project_secrets(dest)
    return copied


def _secret_values() -> list[str]:
    values = []
    for name in ("GITHUB_TOKEN", "GH_TOKEN", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
        value = (os.getenv(name) or "").strip()
        if len(value) >= 8:
            values.append(value)
    return values


def assert_no_project_secrets(site_dir: Path) -> None:
    secrets = _secret_values()
    for path in Path(site_dir).rglob("*"):
        if not path.is_file() or ".git" in path.parts:
            continue
        if _skip_name(path.name):
            raise PublishError(f"Refusing to publish secret file: {path.name}")
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for marker in _SECRET_MARKERS:
            if marker in text:
                raise PublishError(f"Refusing to publish {path.name}: project credentials must stay out of the site repo.")
        for secret in secrets:
            if secret in text:
                raise PublishError(f"Refusing to publish {path.name}: a project secret value was found in the site files.")


def write_readme(dest: Path, *, site_name: str, preview_url: str = "") -> None:
    lines = [
        f"# {site_name or 'Clinic website'}",
        "",
        "Static HTML site published to Cloudflare Pages.",
    ]
    if preview_url:
        lines.extend(["", f"Preview: {preview_url}"])
    (dest / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def github_repo_exists(repo: str) -> bool:
    owner, _token = _require_github()
    response = _github("GET", f"/repos/{owner}/{repo}", allow={404})
    if response.status_code == 404:
        return False
    if response.status_code in {401, 403}:
        raise PublishError(_redact(response.text.strip()) or "GitHub authentication failed.")
    return True


def github_readme(repo: str) -> str:
    owner, _token = _require_github()
    response = _github(
        "GET",
        f"/repos/{owner}/{repo}/contents/README.md",
        allow={404},
    )
    if response.status_code != 200:
        return ""
    payload = response.json()
    content = str(payload.get("content") or "")
    encoding = str(payload.get("encoding") or "")
    if encoding == "base64" and content:
        return base64.b64decode(content).decode("utf-8", errors="replace")
    return content


def ensure_private_repo(repo: str) -> str:
    owner, _token = _require_github()
    full = f"{owner}/{repo}"
    if github_repo_exists(repo):
        return f"https://github.com/{full}"
    user = _github("GET", "/user")
    login = str((user.json() or {}).get("login") or "")
    body = {"name": repo, "private": True, "description": f"Static site for {repo}", "auto_init": False}
    if login and login.casefold() == owner.casefold():
        created = _github("POST", "/user/repos", json=body, allow={422})
    else:
        created = _github("POST", f"/orgs/{owner}/repos", json=body, allow={422})
    if created.status_code == 422 and not github_repo_exists(repo):
        raise PublishError(_redact(created.text.strip()) or "Could not create the GitHub repo.")
    if created.status_code >= 400 and created.status_code != 422:
        raise PublishError(_redact(created.text.strip()) or "Could not create the GitHub repo.")
    return f"https://github.com/{full}"


def _iter_site_files(site_dir: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(Path(site_dir).rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if _skip_name(path.name):
            continue
        files.append(path)
    return files


def _ensure_main_branch(repo: str) -> str | None:
    owner, _token = _require_github()
    ref = _github("GET", f"/repos/{owner}/{repo}/git/ref/heads/main", allow={404, 409})
    if ref.status_code == 200:
        return str(((ref.json() or {}).get("object") or {}).get("sha") or "") or None
    readme = base64.b64encode(b"# Static site\n").decode("ascii")
    created = _github(
        "PUT",
        f"/repos/{owner}/{repo}/contents/README.md",
        json={"message": "Initialize static site", "content": readme, "branch": "main"},
        allow={422},
    )
    if created.status_code >= 400 and created.status_code != 422:
        raise PublishError(_redact(created.text.strip()) or "Could not initialize the GitHub repo.")
    ref = _github("GET", f"/repos/{owner}/{repo}/git/ref/heads/main")
    return str(((ref.json() or {}).get("object") or {}).get("sha") or "") or None


def push_site(site_dir: Path, repo: str, message: str) -> str:
    owner, _token = _require_github()
    parent = _ensure_main_branch(repo)
    tree = []
    for path in _iter_site_files(site_dir):
        blob = _github(
            "POST",
            f"/repos/{owner}/{repo}/git/blobs",
            json={
                "content": base64.b64encode(path.read_bytes()).decode("ascii"),
                "encoding": "base64",
            },
        )
        sha = str((blob.json() or {}).get("sha") or "")
        if not sha:
            raise PublishError(f"GitHub did not store {path.name}.")
        tree.append({
            "path": path.relative_to(site_dir).as_posix(),
            "mode": "100644",
            "type": "blob",
            "sha": sha,
        })
    if not tree:
        raise PublishError("Site folder is missing index.html.")
    created_tree = _github("POST", f"/repos/{owner}/{repo}/git/trees", json={"tree": tree})
    tree_sha = str((created_tree.json() or {}).get("sha") or "")
    commit_body: dict[str, Any] = {
        "message": message,
        "tree": tree_sha,
        "author": {"name": _SITE_AUTHOR, "email": _SITE_EMAIL},
    }
    if parent:
        commit_body["parents"] = [parent]
    commit = _github("POST", f"/repos/{owner}/{repo}/git/commits", json=commit_body)
    commit_sha = str((commit.json() or {}).get("sha") or "")
    if not commit_sha:
        raise PublishError("GitHub did not create the site commit.")
    updated = _github(
        "PATCH",
        f"/repos/{owner}/{repo}/git/refs/heads/main",
        json={"sha": commit_sha, "force": True},
        allow={404, 422},
    )
    if updated.status_code != 200:
        _github("POST", f"/repos/{owner}/{repo}/git/refs", json={"ref": "refs/heads/main", "sha": commit_sha})
    return f"https://github.com/{owner}/{repo}"


def publish_repo(
    lead_id: str,
    site_dir: Path,
    work_dir: Path | None = None,
    preview_url: str = "",
    site_name: str = "",
    repo: str = "",
) -> dict[str, Any]:
    if not repo:
        raise PublishError("A site repo name is required.")
    repo_url = ensure_private_repo(repo)
    write_readme(Path(site_dir), site_name=site_name or repo, preview_url=preview_url)
    assert_no_project_secrets(Path(site_dir))
    repo_url = push_site(Path(site_dir), repo, f"Publish static site for {site_name or lead_id}")
    return {"repo": repo, "repo_url": repo_url}
