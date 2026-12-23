"""Serve a built preview on localhost. Does not start Beacon or WhatsApp."""

from __future__ import annotations

import shutil
import socket
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from backend.website_build.paths import preview_dir, safe_lead_key

_SERVERS: dict[str, tuple[ThreadingHTTPServer, str]] = {}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def install_local_media(lead: dict, out_dir: Path, brief: dict | None = None) -> None:
    media_dir = out_dir / "media"
    rows = list(lead.get("resources") or [])
    media = (brief or {}).get("media") or {}
    rows.extend(media.get("logo") or [])
    rows.extend(media.get("photos") or [])
    seen = set()
    for item in rows:
        if not isinstance(item, dict):
            continue
        local = Path(str(item.get("local_path") or ""))
        if not local.is_file() or local.name in seen:
            continue
        seen.add(local.name)
        media_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local, media_dir / local.name)


def prepare_serve_root(lead_id: str) -> Path:
    root = preview_dir(lead_id)
    out = root / "out"
    serve = root / "serve"
    target = serve / "website-preview" / safe_lead_key(lead_id)
    if serve.exists():
        shutil.rmtree(serve)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(out, target)
    return serve


def start_local_preview(lead_id: str) -> str:
    key = safe_lead_key(lead_id)
    if key in _SERVERS:
        return _SERVERS[key][1]
    serve_root = prepare_serve_root(lead_id)
    port = _free_port()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(serve_root), **kwargs)

        def log_message(self, format: str, *args) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/website-preview/{key}/"
    _SERVERS[key] = (server, url)
    return url


def stop_local_previews() -> None:
    for server, _url in list(_SERVERS.values()):
        server.shutdown()
        server.server_close()
    _SERVERS.clear()
