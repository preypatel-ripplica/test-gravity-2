"""Serve locally built preview files. This does not publish a customer domain."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from backend.website_build.paths import preview_root, safe_lead_key

router = APIRouter(tags=["website-preview"])


def _file_for(lead_key: str, path: str):
    root = (preview_root() / safe_lead_key(lead_key) / "out").resolve()
    relative = (path or "index.html").lstrip("/")
    if relative.endswith("/"):
        relative = relative + "index.html"
    if not relative or relative == "index.html":
        candidate = root / "index.html"
    else:
        candidate = (root / relative).resolve()
        if candidate.is_dir():
            candidate = candidate / "index.html"
        elif not candidate.suffix:
            nested = candidate / "index.html"
            if nested.is_file():
                candidate = nested
    if root not in candidate.parents and candidate != root:
        raise HTTPException(status_code=404, detail="Preview not found")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Preview not found")
    return candidate


@router.get("/website-preview/{lead_key}")
@router.get("/website-preview/{lead_key}/")
def preview_home(lead_key: str):
    return FileResponse(_file_for(lead_key, "index.html"))


@router.get("/website-preview/{lead_key}/{path:path}")
def preview_file(lead_key: str, path: str):
    return FileResponse(_file_for(lead_key, path))
