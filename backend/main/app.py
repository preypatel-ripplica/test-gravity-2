"""Beacon API entrypoint."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pymongo.errors import AutoReconnect, NetworkTimeout, ServerSelectionTimeoutError

from backend.main.signup import router as signup_router
from backend.bot.lifecycle import start_bot_workers, stop_bot_workers
from backend.bot.routes import router as bot_router
from backend.trackers.crudl import router as trackers_router
from backend.trackers.edit_tracker import router as edit_tracker_router
from backend.website.crudl import router as website_router
from backend.website.reports import router as website_reports_router
from backend.website_build.preview import router as website_preview_router

from backend.tg.gbp_oauth import router as gbp_oauth_router
from backend.tg.google_oauth import router as google_oauth_router
from backend.tg.routes.gbp import router as gbp_router
from backend.tg.routes.channel import router as tg_channel_router
from backend.tg.routes.posting_mix import router as tg_posting_mix_router
from backend.tg.routes.client import router as tg_client_router
from backend.tg.routes.client_profile import router as tg_client_profile_router
from backend.tg.routes.report import router as tg_report_router
from backend.tg.routes.social import router as tg_social_router
from backend.tg.routes.tracker_sheet import router as tg_tracker_sheet_router
from backend.tg.routes.video import router as tg_video_router
from backend.tg.plug.routes import router as plug_router

from .compat import router as compat_router
from .config import cors_origin_list
from .db import close, ensure_indexes, ping, reset_client
from .main_crudl import router as main_router


def _warmup_mongo() -> None:
    """Ping + indexes. Runs off the PORT-bind path so Cloud Run can go ready."""
    ping()
    ensure_indexes()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Local asset dirs used by social/video upload (TG parity)
    backend_root = Path(__file__).resolve().parents[1]
    for name in ("social_assets", "narration_cache", "reports"):
        (backend_root / name).mkdir(parents=True, exist_ok=True)

    # Must not block PORT bind — Cloud Run kills the revision if we hang here.
    # Same image already serves traffic; failed revises were dying on sync Mongo
    # warmup (missing URI / slow Atlas / long ensure_indexes) before listen.
    mongo_task = asyncio.create_task(
        asyncio.to_thread(_warmup_mongo), name="beacon-mongo-warmup"
    )

    def _mongo_done(task: asyncio.Task) -> None:
        try:
            task.result()
            print("BEACON: mongo ping + indexes ready", flush=True)
        except Exception as error:  # noqa: BLE001
            print(f"BEACON: mongo warmup failed: {error}", flush=True)

    mongo_task.add_done_callback(_mongo_done)

    bot_tasks: list = []
    try:
        bot_tasks = start_bot_workers()
    except Exception as error:  # noqa: BLE001 — Beacon must boot even if bot fails
        print(f"BOT: failed to schedule workers: {error}", flush=True)
    try:
        yield
    finally:
        if not mongo_task.done():
            mongo_task.cancel()
            try:
                await mongo_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        await stop_bot_workers(bot_tasks)
        close()


app = FastAPI(title="Beacon", lifespan=lifespan)
_origins = cors_origin_list() or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AutoReconnect)
@app.exception_handler(NetworkTimeout)
@app.exception_handler(ServerSelectionTimeoutError)
async def mongo_transient_handler(_request: Request, exc: Exception):
    """Atlas TLS blips used to surface as opaque 500s — reset pool and ask client to retry."""
    reset_client()
    return JSONResponse(
        status_code=503,
        content={"detail": f"Database temporarily unavailable ({exc.__class__.__name__}). Retry."},
    )

# Core auth / project CRUDL
app.include_router(main_router)
app.include_router(signup_router)

# TG Videos + Social parity (takes precedence for shared path names)
app.include_router(google_oauth_router)
app.include_router(gbp_oauth_router)
app.include_router(gbp_router)
app.include_router(tg_video_router)
app.include_router(tg_channel_router)
app.include_router(tg_client_router)
app.include_router(tg_posting_mix_router)
app.include_router(tg_client_profile_router)
app.include_router(tg_report_router)
app.include_router(tg_social_router)
app.include_router(tg_tracker_sheet_router)
app.include_router(plug_router)
app.include_router(website_reports_router)

# Beacon-native domains
app.include_router(website_router)
app.include_router(website_preview_router)
app.include_router(trackers_router)
app.include_router(edit_tracker_router)

# WhatsApp bot (Botify) — same logic/UI/DB under /bot/api/*
app.include_router(bot_router, prefix="/bot/api")

# Compat leftovers (doctor-ref / credentials / select aliases) — after TG so
# TG handlers win on overlapping client.* / social.* paths.
app.include_router(compat_router)

_assets = Path(__file__).resolve().parents[1] / "social_assets"
_assets.mkdir(parents=True, exist_ok=True)
app.mount("/social_assets", StaticFiles(directory=str(_assets)), name="social_assets")


@app.get("/")
def root():
    return {
        "name": "Beacon API",
        "health": "/health",
        "docs": "/docs",
        "frontend": "http://127.0.0.1:5173",
    }


@app.get("/health")
def health():
    return {"ok": True}
