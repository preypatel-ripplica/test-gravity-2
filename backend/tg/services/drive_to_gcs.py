"""Fast Google Drive → GCS transfer via parallel Range fetches + compose.

Target: ~2 GB in ≤30s when the API host has strong egress to Drive/GCS
(Cloud Run in the same region as the bucket). Falls back to a single stream
when the source rejects Range requests.
"""

from __future__ import annotations

import re
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

import requests

from backend.tg.config import settings
from backend.tg.services import gcs_storage

_DRIVE_ID_RE = re.compile(
    r"(?:/file/d/|/folders/|/document/d/|/open\?id=|/uc\?.*id=|[?&]id=)([a-zA-Z0-9_-]{10,})"
)
_MAX_COMPOSE_PARTS = 32
_TARGET_PART_BYTES = 64 * 1024 * 1024
_MIN_PART_BYTES = 8 * 1024 * 1024
_MAX_WORKERS = 16
# Connect/read timeouts: fail a hung range instead of freezing the whole job.
_RANGE_TIMEOUT = (15, 180)
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


ProgressCb = Callable[[int], None]
# Optional mid-transfer byte callback for heartbeats (downloaded bytes delta).
BytesCb = Callable[[int], None]


def extract_drive_file_id(url: str) -> str | None:
    raw = str(url or "").strip().split()[0]
    if not raw:
        return None
    match = _DRIVE_ID_RE.search(raw)
    if match:
        return match.group(1)
    parsed = urlparse(raw)
    query_id = parse_qs(parsed.query).get("id") or []
    if query_id and re.fullmatch(r"[a-zA-Z0-9_-]{10,}", query_id[0]):
        return query_id[0]
    if re.fullmatch(r"[a-zA-Z0-9_-]{25,}", raw):
        return raw
    return None


def is_drive_url(url: str) -> bool:
    value = str(url or "").strip().lower()
    return "drive.google.com" in value or "docs.google.com" in value


def is_gcs_public_url(url: str) -> bool:
    value = str(url or "").strip()
    if not value.startswith("https://storage.googleapis.com/"):
        return False
    bucket = str(settings.GCS_BUCKET_NAME or "").strip()
    if bucket and f"/{bucket}/" not in value:
        return False
    return True


def plan_byte_ranges(size: int) -> list[tuple[int, int]]:
    """Inclusive (start, end) ranges covering [0, size)."""
    total = int(size or 0)
    if total <= 0:
        return []
    if total <= _MIN_PART_BYTES:
        return [(0, total - 1)]
    part_count = min(
        _MAX_COMPOSE_PARTS,
        max(1, (total + _TARGET_PART_BYTES - 1) // _TARGET_PART_BYTES),
    )
    part_size = (total + part_count - 1) // part_count
    ranges: list[tuple[int, int]] = []
    start = 0
    while start < total:
        end = min(total - 1, start + part_size - 1)
        ranges.append((start, end))
        start = end + 1
    return ranges


def _authorized_drive_session() -> requests.Session | None:
    """Bearer session from the GCS service account (Drive readonly)."""
    try:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
    except Exception:
        return None

    scopes = ["https://www.googleapis.com/auth/drive.readonly"]
    try:
        if settings.GCS_KEY_JSON:
            import json

            info = json.loads(settings.GCS_KEY_JSON)
            creds = service_account.Credentials.from_service_account_info(info, scopes=scopes)
        else:
            import google.auth

            creds, _project = google.auth.default(scopes=scopes)
        session = AuthorizedSession(creds)
        session.headers["User-Agent"] = _UA
        return session
    except Exception as exc:  # noqa: BLE001
        print(f"[drive→gcs] SA Drive session unavailable: {exc}", flush=True)
        return None


def _drive_api_metadata(session: requests.Session, file_id: str) -> dict:
    url = f"https://www.googleapis.com/drive/v3/files/{file_id}"
    response = session.get(
        url,
        params={"fields": "id,name,mimeType,size", "supportsAllDrives": "true"},
        timeout=60,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"Drive metadata failed ({response.status_code}): {response.text[:300]}")
    return response.json()


def _clone_session(session: requests.Session) -> requests.Session:
    """Per-worker session. requests.Session is not thread-safe — sharing hangs transfers."""
    creds = getattr(session, "credentials", None)
    if creds is not None:
        try:
            from google.auth.transport.requests import AuthorizedSession

            clone: requests.Session = AuthorizedSession(creds)
        except Exception:
            clone = requests.Session()
    else:
        clone = requests.Session()
    clone.headers.update(dict(session.headers or {}))
    try:
        clone.cookies.update(session.cookies)
    except Exception:
        pass
    clone.headers["User-Agent"] = _UA
    return clone


def _probe_range(session: requests.Session, url: str, params: dict | None = None) -> tuple[bool, int | None]:
    """Return (supports_range, total_size_if_known)."""
    try:
        response = session.get(
            url,
            params=params,
            headers={"Range": "bytes=0-0"},
            timeout=_RANGE_TIMEOUT,
            stream=True,
        )
        total = None
        content_range = response.headers.get("Content-Range") or ""
        match = re.search(r"/(\d+)\s*$", content_range)
        if match:
            total = int(match.group(1))
        length = response.headers.get("Content-Length")
        if total is None and length == "1" and response.status_code == 206:
            pass
        supports = response.status_code == 206
        response.close()
        return supports, total
    except Exception:
        return False, None


def _resolve_cookie_download(file_id: str) -> tuple[requests.Session, str, int | None]:
    """Public-link download URL + cookies (gdown-compatible confirm flow)."""
    session = requests.Session()
    session.headers["User-Agent"] = _UA
    base = "https://drive.google.com/uc"
    response = session.get(base, params={"id": file_id, "export": "download"}, timeout=60, stream=True)
    token = None
    for key, value in response.cookies.items():
        if key.startswith("download_warning"):
            token = value
            break
    if not token:
        match = re.search(r"confirm=([0-9A-Za-z_-]+)", response.text or "")
        if match:
            token = match.group(1)
    response.close()

    params = {"id": file_id, "export": "download"}
    if token:
        params["confirm"] = token
    else:
        params["confirm"] = "t"

    # Prefer usercontent host — Range support is more reliable there.
    usercontent = "https://drive.usercontent.google.com/download"
    head = session.get(usercontent, params={**params, "uuid": uuid.uuid4().hex}, timeout=60, stream=True)
    size = None
    length = head.headers.get("Content-Length")
    if length and length.isdigit():
        size = int(length)
    disposition = head.headers.get("Content-Disposition") or ""
    head.close()
    if "attachment" in disposition.lower() or (size and size > 1024):
        return session, usercontent + "?" + "&".join(f"{k}={v}" for k, v in params.items()), size

    # Fall back to uc endpoint.
    return session, base + "?" + "&".join(f"{k}={v}" for k, v in params.items()), size


def _download_range_to_path(
    session: requests.Session,
    url: str,
    params: dict | None,
    start: int,
    end: int,
    dest: Path,
    on_bytes: BytesCb | None = None,
) -> int:
    headers = {"Range": f"bytes={start}-{end}", "User-Agent": _UA}
    with session.get(url, params=params, headers=headers, timeout=_RANGE_TIMEOUT, stream=True) as response:
        if response.status_code not in (200, 206):
            raise RuntimeError(f"Range fetch failed ({response.status_code}) for bytes={start}-{end}")
        expected = end - start + 1
        written = 0
        with dest.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                handle.write(chunk)
                written += len(chunk)
                if on_bytes:
                    on_bytes(len(chunk))
        if written != expected and response.status_code == 206:
            raise RuntimeError(f"Short range read: got {written}, expected {expected}")
        return written


def _single_stream_transfer(
    session: requests.Session,
    url: str,
    params: dict | None,
    dest_name: str,
    content_type: str,
    on_progress: ProgressCb | None,
) -> str:
    with session.get(url, params=params, timeout=_RANGE_TIMEOUT, stream=True) as response:
        response.raise_for_status()
        total = response.headers.get("Content-Length")
        total_n = int(total) if total and total.isdigit() else 0
        tmp_path = Path(tempfile.mkdtemp()) / dest_name
        read = 0
        last_pct = -1
        last_emit = time.monotonic()
        try:
            with tmp_path.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    handle.write(chunk)
                    read += len(chunk)
                    if on_progress and total_n:
                        pct = min(99, int(read * 100 / total_n))
                        now = time.monotonic()
                        if pct != last_pct or (now - last_emit) >= 2.0:
                            last_pct = pct
                            last_emit = now
                            on_progress(pct)
            public = gcs_storage.upload_file(
                "tracker_files",
                tmp_path,
                content_type=content_type,
                on_progress=(on_progress if on_progress else None),
            )
        finally:
            tmp_path.unlink(missing_ok=True)
            try:
                tmp_path.parent.rmdir()
            except OSError:
                pass
        if on_progress:
            on_progress(100)
        return public


def transfer_drive_url_to_gcs(
    drive_url: str,
    *,
    dest_filename: str | None = None,
    content_type: str = "video/mp4",
    on_progress: ProgressCb | None = None,
) -> dict:
    """Copy a Drive (or already-GCS) video into tracker_files/ and return metadata."""
    started = time.monotonic()
    source = str(drive_url or "").strip().split()[0]
    if not source:
        raise ValueError("Video URL is empty")

    if is_gcs_public_url(source) and not is_drive_url(source):
        if on_progress:
            on_progress(100)
        return {
            "url": source,
            "bytes": 0,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "method": "already_gcs",
            "parts": 0,
        }

    file_id = extract_drive_file_id(source)
    if not file_id:
        raise ValueError("Could not read a Google Drive file id from that link")

    dest_name = dest_filename or f"{uuid.uuid4().hex}.mp4"
    if not dest_name.lower().endswith((".mp4", ".mov", ".webm", ".m4v")):
        dest_name = f"{dest_name}.mp4"

    size: int | None = None
    session: requests.Session | None = None
    media_url = ""
    media_params: dict | None = None
    method = "parallel_range"

    if on_progress:
        on_progress(1)

    auth = _authorized_drive_session()
    if auth is not None:
        try:
            meta = _drive_api_metadata(auth, file_id)
            size = int(meta.get("size") or 0) or None
            name = str(meta.get("name") or "")
            mime = str(meta.get("mimeType") or "") or content_type
            if mime.startswith("video/"):
                content_type = mime
            if name and "." in name and not dest_filename:
                suffix = Path(name).suffix.lower()
                if suffix in {".mp4", ".mov", ".webm", ".m4v"}:
                    dest_name = f"{uuid.uuid4().hex}{suffix}"
            media_url = f"https://www.googleapis.com/drive/v3/files/{file_id}"
            media_params = {"alt": "media", "supportsAllDrives": "true"}
            supports, probed = _probe_range(auth, media_url, media_params)
            if probed:
                size = size or probed
            if supports and size:
                session = auth
                method = "drive_api_parallel"
            else:
                session = None
        except Exception as exc:  # noqa: BLE001
            # Common when drive.googleapis.com is disabled on the GCP project.
            print(f"[drive→gcs] Drive API path skipped: {exc}", flush=True)
            session = None

    if session is None:
        if on_progress:
            on_progress(2)
        cookie_session, cookie_url, cookie_size = _resolve_cookie_download(file_id)
        session = cookie_session
        media_url = cookie_url.split("?", 1)[0]
        query = parse_qs(urlparse(cookie_url).query)
        media_params = {k: v[0] for k, v in query.items()}
        size = size or cookie_size
        supports, probed = _probe_range(session, media_url, media_params)
        if probed:
            size = size or probed
        if not (supports and size):
            print("[drive→gcs] Range unsupported — single-stream fallback", flush=True)
            public = _single_stream_transfer(
                session,
                media_url,
                media_params,
                dest_name,
                content_type,
                on_progress,
            )
            return {
                "url": public,
                "bytes": int(size or 0),
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "method": "single_stream",
                "parts": 1,
            }
        method = "cookie_parallel"

    assert session is not None
    assert size and size > 0

    ranges = plan_byte_ranges(size)
    progress_lock = threading.Lock()
    completed = [0]
    last_pct = [-1]
    last_progress_at = [time.monotonic()]

    def bump(n: int) -> None:
        if not on_progress:
            return
        with progress_lock:
            completed[0] += n
            pct = min(99, max(1, int(completed[0] * 100 / size)))
            now = time.monotonic()
            # Emit on percent change, or at least every 2s so stale detection stays healthy.
            if pct != last_pct[0] or (now - last_progress_at[0]) >= 2.0:
                last_pct[0] = pct
                last_progress_at[0] = now
                on_progress(pct)

    part_blob_paths: list[str | None] = [None] * len(ranges)
    workers = min(_MAX_WORKERS, len(ranges))
    print(
        f"[drive→gcs] start {method} file_id={file_id} bytes={size} parts={len(ranges)} "
        f"workers={workers}",
        flush=True,
    )

    def worker(index: int, start: int, end: int) -> tuple[int, str]:
        # One session per thread — shared Session deadlocks under parallel Range GETs.
        worker_session = _clone_session(session)
        with tempfile.NamedTemporaryFile(suffix=f".part{index}", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            _download_range_to_path(
                worker_session,
                media_url,
                media_params,
                start,
                end,
                tmp_path,
                on_bytes=bump,
            )
            part_name = f"{dest_name}.part{index:03d}"
            # upload_file uses local basename — copy to named path first
            named = tmp_path.with_name(part_name)
            tmp_path.replace(named)
            try:
                public = gcs_storage.upload_file(
                    "tracker_files",
                    named,
                    content_type="application/octet-stream",
                )
            finally:
                named.unlink(missing_ok=True)
            path = gcs_storage.bucket_object_path(public, folder="tracker_files")
            if not path:
                raise RuntimeError("Uploaded part is missing from the bucket path")
            return index, path
        finally:
            try:
                worker_session.close()
            except Exception:
                pass
            tmp_path.unlink(missing_ok=True)

    errors: list[BaseException] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(worker, index, start, end)
            for index, (start, end) in enumerate(ranges)
        ]
        for future in as_completed(futures):
            try:
                index, path = future.result()
                part_blob_paths[index] = path
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

    if errors or any(path is None for path in part_blob_paths):
        for path in part_blob_paths:
            if path:
                try:
                    gcs_storage.delete_file(path)
                except Exception:
                    pass
        raise RuntimeError(f"Parallel Drive transfer failed: {errors[0] if errors else 'missing part'}")

    public_url = gcs_storage.compose_objects(
        "tracker_files",
        [p for p in part_blob_paths if p],
        dest_name,
        content_type=content_type,
    )
    for path in part_blob_paths:
        if path:
            try:
                gcs_storage.delete_file(path)
            except Exception:
                pass

    if on_progress:
        on_progress(100)

    elapsed_ms = int((time.monotonic() - started) * 1000)
    print(
        f"[drive→gcs] {method} file_id={file_id} bytes={size} parts={len(ranges)} "
        f"elapsed_ms={elapsed_ms} → {public_url}",
        flush=True,
    )
    return {
        "url": public_url,
        "bytes": size,
        "elapsed_ms": elapsed_ms,
        "method": method,
        "parts": len(ranges),
    }
