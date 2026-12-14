from __future__ import annotations
import io
import json
from pathlib import Path
from google.cloud import storage
from google.oauth2 import service_account

from backend.tg.config import settings

# google.cloud.storage defaults to 120s. Large mp4/mov uploads need longer.
_LARGE_UPLOAD_DEADLINE = 3 * 60 * 60
_LARGE_UPLOAD_BYTES = 32 * 1024 * 1024
_CHUNK_SIZE = 32 * 1024 * 1024
_BROWSER_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://plugai.ripplica.com",
)
_cors_ready = False

def _get_gcs_client() -> storage.Client:
    """Initialize GCS client using either JSON string from env var or the local credentials file."""
    if settings.GCS_KEY_JSON:
        # Render/production: use the inline JSON string
        credentials_dict = json.loads(settings.GCS_KEY_JSON)
        credentials = service_account.Credentials.from_service_account_info(credentials_dict)
        return storage.Client(credentials=credentials, project=credentials.project_id)
    
    # Local: relies on GOOGLE_APPLICATION_CREDENTIALS env var
    return storage.Client()


def _needs_long_upload(content_type: str, size: int) -> bool:
    kind = (content_type or "").split(";")[0].strip().lower()
    return (
        kind.startswith("video/")
        or kind.startswith("audio/")
        or size > _LARGE_UPLOAD_BYTES
    )


def _public_url(blob, blob_path: str) -> str:
    url = f"https://storage.googleapis.com/{settings.GCS_BUCKET_NAME}/{blob_path}"
    try:
        blob.reload()
        generation = getattr(blob, "generation", None)
    except Exception:
        generation = None
    if generation:
        return f"{url}?generation={generation}"
    return url


def _maybe_make_public(blob, blob_path: str, content_type: str) -> None:
    if not (content_type or "").startswith(("video/", "audio/")):
        return
    try:
        blob.make_public()
        print(f"[gcs] public read enabled for {blob_path}", flush=True)
    except Exception as exc:  # noqa: BLE001
        text = str(exc)
        if "uniform bucket-level access" in text.lower():
            print(
                f"[gcs] {blob_path} uses bucket-level access, so per-file public ACL is skipped.",
                flush=True,
            )
        else:
            print(f"[gcs] could not set a public ACL on {blob_path}: {exc}", flush=True)


def upload_bytes(folder: str, filename: str, data: bytes, content_type: str = "image/png") -> str:
    """Upload raw bytes to GCS and return the public URL."""
    if not settings.GCS_BUCKET_NAME:
        raise ValueError("GCS_BUCKET_NAME is not set in config.")

    client = _get_gcs_client()
    bucket = client.bucket(settings.GCS_BUCKET_NAME)
    prefix = f"{folder.strip('/')}/" if folder else ""
    blob_path = f"{prefix}{filename}"
    blob = bucket.blob(blob_path)
    size = len(data or b"")
    print(
        f"[gcs] upload_bytes path={blob_path} bytes={size} content_type={content_type}",
        flush=True,
    )

    if _needs_long_upload(content_type, size):
        from google.api_core import retry as api_retry

        blob.chunk_size = _CHUNK_SIZE
        blob.upload_from_file(
            io.BytesIO(data),
            size=size,
            content_type=content_type,
            timeout=_LARGE_UPLOAD_DEADLINE,
            retry=api_retry.Retry(deadline=_LARGE_UPLOAD_DEADLINE),
        )
        _maybe_make_public(blob, blob_path, content_type)
        return _public_url(blob, blob_path)

    blob.upload_from_string(data, content_type=content_type)
    return f"https://storage.googleapis.com/{settings.GCS_BUCKET_NAME}/{blob_path}"


def _is_upload_timeout(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "timeout" in text or "timed out" in text


class _ProgressReader:
    """Count bytes the storage client actually reads, then report a real percent."""

    def __init__(self, raw, total: int, on_progress):
        self._raw = raw
        self._total = total
        self._on_progress = on_progress
        self._read = 0
        self._last = -1

    def read(self, size=-1):
        data = self._raw.read(size)
        if data and self._total:
            self._read += len(data)
            percent = min(100, int(self._read * 100 / self._total))
            if percent != self._last:
                self._last = percent
                self._on_progress(percent)
        return data

    def seek(self, offset, whence=0):
        return self._raw.seek(offset, whence)

    def tell(self):
        return self._raw.tell()


def upload_file(folder: str, local_path: Path | str, content_type: str = "application/pdf", on_progress=None) -> str:
    """Upload a local file to GCS and return the public URL."""
    if not settings.GCS_BUCKET_NAME:
        raise ValueError("GCS_BUCKET_NAME is not set in config.")
        
    path = Path(local_path)
    client = _get_gcs_client()
    bucket = client.bucket(settings.GCS_BUCKET_NAME)
    
    prefix = f"{folder.strip('/')}/" if folder else ""
    blob_path = f"{prefix}{path.name}"
    
    blob = bucket.blob(blob_path)
    size = path.stat().st_size if path.exists() else 0
    print(
        f"[gcs] upload_file path={blob_path} bytes={size} content_type={content_type}",
        flush=True,
    )
    if _needs_long_upload(content_type, size):
        from google.api_core import retry as api_retry

        blob.chunk_size = _CHUNK_SIZE
        try:
            if on_progress and size:
                with path.open("rb") as raw:
                    blob.upload_from_file(
                        _ProgressReader(raw, size, on_progress),
                        size=size,
                        content_type=content_type,
                        timeout=_LARGE_UPLOAD_DEADLINE,
                        retry=api_retry.Retry(deadline=_LARGE_UPLOAD_DEADLINE),
                    )
            else:
                blob.upload_from_filename(
                    str(path),
                    content_type=content_type,
                    timeout=_LARGE_UPLOAD_DEADLINE,
                    retry=api_retry.Retry(deadline=_LARGE_UPLOAD_DEADLINE),
                )
        except Exception as exc:
            if _is_upload_timeout(exc):
                raise TimeoutError(
                    "Storage upload timed out after 1 hour. "
                    "The video was not copied for Instagram or Facebook."
                ) from exc
            raise
    else:
        # Avoid CDN/browser serving a stale PDF after re-finalize overwrites the same object key.
        if content_type == "application/pdf":
            blob.cache_control = "no-cache, max-age=0"
        blob.upload_from_filename(str(path), content_type=content_type)
        if content_type == "application/pdf":
            try:
                blob.patch()
            except Exception as exc:  # noqa: BLE001
                print(f"[gcs] could not patch cache_control on {blob_path}: {exc}", flush=True)

    _maybe_make_public(blob, blob_path, content_type)
    return _public_url(blob, blob_path)


def download_bytes(blob_path: str) -> tuple[bytes, str]:
    """Download an object. Returns raw bytes and the stored content type."""
    if not settings.GCS_BUCKET_NAME:
        raise ValueError("GCS_BUCKET_NAME is not set in config.")
    client = _get_gcs_client()
    blob = client.bucket(settings.GCS_BUCKET_NAME).blob(blob_path)
    data = blob.download_as_bytes()
    content_type = "application/octet-stream"
    try:
        blob.reload()
        content_type = blob.content_type or content_type
    except Exception:
        pass
    return data, content_type


def bucket_object_path(url: str, *, folder: str) -> str | None:
    """Return the object path when url points at folder/ inside this bucket."""
    if not settings.GCS_BUCKET_NAME:
        return None
    raw = str(url or "").split("?", 1)[0].strip()
    prefix = f"https://storage.googleapis.com/{settings.GCS_BUCKET_NAME}/"
    if not raw.startswith(prefix):
        return None
    path = raw[len(prefix):]
    root = folder.strip("/")
    if not path.startswith(root + "/") or ".." in path.split("/"):
        return None
    return path


def signed_attachment_url(
    url: str,
    *,
    folder: str = "tracker_files",
    filename: str = "video.mp4",
    minutes: int = 60,
    content_type: str = "video/mp4",
) -> str | None:
    """Short-lived GCS URL that forces the browser to download (not navigate)."""
    import datetime

    blob_path = bucket_object_path(url, folder=folder)
    if not blob_path:
        return None
    safe_name = "".join(ch for ch in str(filename or "video.mp4") if ch.isalnum() or ch in "._-") or "video.mp4"
    try:
        client = _get_gcs_client()
        blob = client.bucket(settings.GCS_BUCKET_NAME).blob(blob_path)
        return blob.generate_signed_url(
            version="v4",
            expiration=datetime.timedelta(minutes=max(1, int(minutes))),
            method="GET",
            response_disposition=f'attachment; filename="{safe_name[:120]}"',
            response_type=content_type or "video/mp4",
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[gcs] signed attachment URL failed for {blob_path}: {exc}", flush=True)
        return None


def _blob(folder: str, filename: str):
    if not settings.GCS_BUCKET_NAME:
        raise ValueError("GCS_BUCKET_NAME is not set in config.")
    client = _get_gcs_client()
    bucket = client.bucket(settings.GCS_BUCKET_NAME)
    prefix = f"{folder.strip('/')}/" if folder else ""
    blob_path = f"{prefix}{filename}"
    return bucket, bucket.blob(blob_path), blob_path


def upload_stream(folder: str, filename: str, stream, size: int, content_type: str) -> str:
    """Stream a file-like object to GCS without loading it into memory."""
    from google.api_core import retry as api_retry

    _bucket, blob, blob_path = _blob(folder, filename)
    blob.chunk_size = _CHUNK_SIZE
    print(
        f"[gcs] upload_stream path={blob_path} bytes={size} content_type={content_type}",
        flush=True,
    )
    blob.upload_from_file(
        stream,
        size=size,
        content_type=content_type,
        timeout=_LARGE_UPLOAD_DEADLINE,
        retry=api_retry.Retry(deadline=_LARGE_UPLOAD_DEADLINE),
        checksum=None,
    )
    _maybe_make_public(blob, blob_path, content_type)
    return _public_url(blob, blob_path)


def ensure_browser_upload_cors(extra_origin: str = "") -> None:
    """Allow the browser to PUT a video straight to the bucket."""
    global _cors_ready
    if _cors_ready or not settings.GCS_BUCKET_NAME:
        return
    origin = str(extra_origin or "").strip()
    wanted = {row for row in _BROWSER_ORIGINS if row}
    if origin:
        wanted.add(origin)
    try:
        client = _get_gcs_client()
        bucket = client.bucket(settings.GCS_BUCKET_NAME)
        bucket.reload()
        rules = list(bucket.cors or [])
        covered = set()
        for rule in rules:
            for item in rule.get("origin") or []:
                covered.add(item)
        missing = sorted(wanted - covered)
        if missing:
            rules.append(
                {
                    "origin": missing,
                    "method": ["GET", "HEAD", "PUT", "POST", "OPTIONS"],
                    "responseHeader": [
                        "Content-Type",
                        "Content-Length",
                        "Content-Range",
                        "Range",
                        "ETag",
                        "Location",
                    ],
                    "maxAgeSeconds": 3600,
                }
            )
            bucket.cors = rules
            bucket.patch()
            print(f"[gcs] browser upload CORS added for {', '.join(missing)}", flush=True)
        _cors_ready = True
    except Exception as exc:  # noqa: BLE001
        print(f"[gcs] could not update bucket CORS: {exc}", flush=True)


def start_resumable_upload(folder: str, filename: str, content_type: str, size: int, origin: str = "") -> str:
    """Return a session URL the browser can PUT the file to."""
    ensure_browser_upload_cors(origin)
    _bucket, blob, blob_path = _blob(folder, filename)
    blob.chunk_size = _CHUNK_SIZE
    print(
        f"[gcs] resumable session path={blob_path} bytes={size} origin={origin or '-'}",
        flush=True,
    )
    return blob.create_resumable_upload_session(
        content_type=content_type or "application/octet-stream",
        size=size,
        origin=origin or None,
        checksum=None,
        timeout=_LARGE_UPLOAD_DEADLINE,
    )


def blob_public_url(folder: str, filename: str) -> str:
    _bucket, blob, blob_path = _blob(folder, filename)
    blob.reload()
    if blob.size is None:
        raise FileNotFoundError(blob_path)
    _maybe_make_public(blob, blob_path, blob.content_type or "")
    return _public_url(blob, blob_path)


def delete_file(blob_path: str) -> None:
    """Delete a file from GCS."""
    if not settings.GCS_BUCKET_NAME:
        return
        
    try:
        client = _get_gcs_client()
        bucket = client.bucket(settings.GCS_BUCKET_NAME)
        blob = bucket.blob(blob_path)
        blob.delete()
    except Exception as e:
        print(f"Failed to delete GCS file {blob_path}: {e}", flush=True)


def compose_objects(
    folder: str,
    source_blob_paths: list[str],
    dest_filename: str,
    content_type: str = "video/mp4",
) -> str:
    """Compose existing objects (in order) into folder/dest_filename and return the public URL."""
    if not settings.GCS_BUCKET_NAME:
        raise ValueError("GCS_BUCKET_NAME is not set in config.")
    paths = [str(path or "").strip() for path in source_blob_paths if str(path or "").strip()]
    if not paths:
        raise ValueError("No source objects to compose")
    if len(paths) > 32:
        raise ValueError("GCS compose accepts at most 32 objects")

    client = _get_gcs_client()
    bucket = client.bucket(settings.GCS_BUCKET_NAME)
    prefix = f"{folder.strip('/')}/" if folder else ""
    dest_path = f"{prefix}{Path(dest_filename).name}"
    dest = bucket.blob(dest_path)
    sources = [bucket.blob(path) for path in paths]
    print(
        f"[gcs] compose path={dest_path} parts={len(sources)} content_type={content_type}",
        flush=True,
    )
    dest.content_type = content_type
    dest.compose(sources)
    _maybe_make_public(dest, dest_path, content_type)
    return _public_url(dest, dest_path)
