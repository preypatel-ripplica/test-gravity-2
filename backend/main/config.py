"""Shared settings for Beacon — TG-compatible env names for live product."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# beacon/          -> ROOT
# beacon/backend/  -> BACKEND_ROOT
ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
# Prefer .env files over stale shell exports (same idea as TG)
load_dotenv(ROOT / ".env")
load_dotenv(BACKEND_ROOT / ".env", override=True)
load_dotenv(override=True)


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


# --- Mongo (same names as TG) ---
MONGODB_URI = _env("MONGODB_URI")
MONGODB_DB_NAME = _env("MONGODB_DB_NAME", "beacon")

# --- Auth: one signing secret (Ripplica-style). ---
# Prefer SECRET_KEY. JWT_SECRET is only read if SECRET_KEY is unset (legacy env name).
# After load there is a single value; JWT_SECRET is an alias of SECRET_KEY for old imports.
_raw_secret = _env("SECRET_KEY")
_raw_jwt = _env("JWT_SECRET")
if _raw_secret and _raw_jwt and _raw_secret != _raw_jwt:
    print(
        "AUTH WARNING: SECRET_KEY and JWT_SECRET differ; using SECRET_KEY only. "
        "Remove JWT_SECRET or set it equal to SECRET_KEY.",
        flush=True,
    )
SECRET_KEY = _raw_secret or _raw_jwt or "dev-change-me"
JWT_SECRET = SECRET_KEY
JWT_ALGORITHM = _env("JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = _env_int("ACCESS_TOKEN_EXPIRE_MINUTES", 259200)
# Legacy Beacon seconds; if only TOKEN_EXPIRY_SECONDS set, honour it
_legacy_secs = os.getenv("TOKEN_EXPIRY_SECONDS")
if _legacy_secs and not os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES"):
    TOKEN_EXPIRY_SECONDS = int(_legacy_secs)
else:
    TOKEN_EXPIRY_SECONDS = ACCESS_TOKEN_EXPIRE_MINUTES * 60

# --- App URLs ---
BASE_URL = _env("BASE_URL", "http://localhost:8000")
TRACKER_DELAY_PROOF_REQUIRED = _env_bool("TRACKER_DELAY_PROOF_REQUIRED", False)
FRONTEND_URL = _env("FRONTEND_URL", "http://localhost:5173")
CORS_ORIGINS = _env(
    "CORS_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://localhost:5175,https://plugai.ripplica.com",
)


def cors_origin_list() -> list[str]:
    return [o.strip() for o in CORS_ORIGINS.split(",") if o.strip()]


# --- Google OAuth / YouTube ---
GOOGLE_CLIENT_ID = _env("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = _env("GOOGLE_CLIENT_SECRET")
GOOGLE_REDIRECT_URI = _env(
    "GOOGLE_REDIRECT_URI", "http://localhost:8000/google.callback"
)
GBP_REDIRECT_URI = _env("GBP_REDIRECT_URI", "http://localhost:8000/gbp.callback")
GBP_MAPS_MONTHLY_CALL_CAP = _env_int("GBP_MAPS_MONTHLY_CALL_CAP", 900)

# --- Google OAuth / Website SEO (GSC + GA4) — separate from YouTube ---
GOOGLE_OAUTH_CLIENT_ID = _env("GOOGLE_OAUTH_CLIENT_ID")
GOOGLE_OAUTH_CLIENT_SECRET = _env("GOOGLE_OAUTH_CLIENT_SECRET")
GOOGLE_OAUTH_REDIRECT_URL = _env(
    "GOOGLE_OAUTH_REDIRECT_URL",
    "http://localhost:8000/website.reports.google.callback",
)
TOKEN_ENCRYPTION_KEY = _env("TOKEN_ENCRYPTION_KEY")
PAGESPEED_API_KEY = _env("PAGESPEED_API_KEY")

# --- GCS ---
GCS_BUCKET_NAME = _env("GCS_BUCKET_NAME")
GCS_KEY_JSON = _env("GCS_KEY_JSON")

# --- OpenAI ---
OPENAI_API_KEY = _env("OPENAI_API_KEY")
OPENAI_MODEL = _env("OPENAI_MODEL", "gpt-6.1-sol")

# --- Website publish ---
GITHUB_TOKEN = _env("GITHUB_TOKEN") or _env("GH_TOKEN")
GITHUB_OWNER = _env("GITHUB_OWNER")
CLOUDFLARE_API_TOKEN = _env("CLOUDFLARE_API_TOKEN")
CLOUDFLARE_ACCOUNT_ID = _env("CLOUDFLARE_ACCOUNT_ID")
OPENAI_REASONING_EFFORT = _env("OPENAI_REASONING_EFFORT", "medium")
OPENAI_CONTENT_PLAN_MODEL = _env("OPENAI_CONTENT_PLAN_MODEL", "gpt-6.1-sol")
OPENAI_CONTENT_PLAN_MAP_EFFORT = _env("OPENAI_CONTENT_PLAN_MAP_EFFORT", "low")
OPENAI_IMAGE_MODEL = _env("OPENAI_IMAGE_MODEL", "gpt-image-2")
THUMBNAIL_MODEL = _env("THUMBNAIL_MODEL", "gpt-image-2")
YT_METADATA_MODEL = _env("YT_METADATA_MODEL", "gpt-6.1-sol")
YT_METADATA_EFFORT = _env("YT_METADATA_EFFORT", "medium")
OPENAI_TTS_MODEL = _env("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
OPENAI_TTS_VOICE = _env("OPENAI_TTS_VOICE", "onyx")
OPENAI_TTS_INSTRUCTIONS = _env(
    "OPENAI_TTS_INSTRUCTIONS",
    (
        "Speak in natural Hindi for an Indian audience. "
        "Use a clear Hinglish delivery: Hindi sentence rhythm with English medical terms "
        "pronounced the way Indian doctors say them (e.g. MRI, nerve, diabetes). "
        "Calm, respectful male physician tone — not rushed, not theatrical. "
        "Do not read stage directions or timing labels."
    ),
)
OPENAI_LOG_PATH = _env("OPENAI_LOG_PATH", "log.txt")
SCRAPE_LOG_PATH = _env("SCRAPE_LOG_PATH", "scrape_log.txt")

# --- DataForSEO / Trends ---
DATAFORSEO_LOGIN = _env("DATAFORSEO_LOGIN")
DATAFORSEO_PASSWORD = _env("DATAFORSEO_PASSWORD")
TRENDS_GEO = _env("TRENDS_GEO", "IN")
TRENDS_LOCATION_NAME = _env("TRENDS_LOCATION_NAME", "India")
TRENDS_TTL_DAYS = _env_int("TRENDS_TTL_DAYS", 7)

# --- Instagram / Facebook (redirects + scopes; app id/secret per project) ---
INSTAGRAM_GRAPH_VERSION = _env("INSTAGRAM_GRAPH_VERSION", "v24.0")
INSTAGRAM_REDIRECT_URI = _env(
    "INSTAGRAM_REDIRECT_URI", "http://localhost:8000/social.instagram.callback"
)
PLUG_INSTA_REDIRECT_URI = _env(
    "PLUG_INSTA_REDIRECT_URI", "http://localhost:8000/social.instagram.callback"
)
INSTAGRAM_OAUTH_SCOPES = _env(
    "INSTAGRAM_OAUTH_SCOPES",
    "instagram_business_basic,instagram_business_content_publish,instagram_business_manage_insights",
)
FACEBOOK_REDIRECT_URI = _env(
    "FACEBOOK_REDIRECT_URI", "http://localhost:8000/social.facebook.callback"
)
FACEBOOK_OAUTH_SCOPES = _env(
    "FACEBOOK_OAUTH_SCOPES",
    # Used when PLUG_META_FB_CONFIG_ID is unset/ignored. Must include
    # pages_read_engagement — Meta requires it to POST /{page-id}/photos.
    "pages_show_list,pages_read_engagement,pages_manage_posts,business_management",
)
# Facebook Login for Business configuration IDs (Unified Login). When set,
# Instagram/Facebook connect uses facebook.com/dialog/oauth?config_id=...
# Defaults = Plug Meta app configs (IG publish/insights; Pages list + publish).
# FB config MUST include pages_read_engagement with pages_manage_posts.
# 1936459587337465 omitted it and is ignored at runtime until replaced.
PLUG_META_IG_CONFIG_ID = _env("PLUG_META_IG_CONFIG_ID", "28379611225049093")
PLUG_META_FB_CONFIG_ID = _env("PLUG_META_FB_CONFIG_ID", "1936459587337465")
META_GRAPH_VERSION = _env("META_GRAPH_VERSION", "v21.0")

# Workify -> PlugAI website lead. Shared bearer, plus the WhatsApp account
# and approved template used the moment a lead arrives.
WEBSITE_LEAD_SECRET = _env("WEBSITE_LEAD_SECRET")
WEBSITE_LEAD_WHATSAPP_ACCOUNT_ID = _env("WEBSITE_LEAD_WHATSAPP_ACCOUNT_ID")
WEBSITE_LEAD_TEMPLATE_NAME = _env("WEBSITE_LEAD_TEMPLATE_NAME")
WEBSITE_LEAD_TEMPLATE_LANGUAGE = _env("WEBSITE_LEAD_TEMPLATE_LANGUAGE", "en")

# Other backends call POST /plug/whatsapp.template.send with this bearer
# or with WEBSITE_LEAD_SECRET. Sends use the Plug-sales WhatsApp account.
WHATSAPP_TEMPLATE_API_SECRET = _env("WHATSAPP_TEMPLATE_API_SECRET")


def require_google_oauth() -> None:
    from fastapi import HTTPException

    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        raise HTTPException(
            400,
            "Google OAuth is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET "
            "(same as test-gravity .env).",
        )


def require_openai() -> None:
    from fastapi import HTTPException

    if not OPENAI_API_KEY:
        raise HTTPException(
            400,
            "OpenAI is not configured. Set OPENAI_API_KEY (same as test-gravity .env).",
        )


# TG-style `settings.X` access: a real object whose attributes are copied from the
# module-level values above (snapshot at import time, like TG's pydantic Settings).
_SETTINGS_NAMES = (
    "SECRET_KEY",
    "JWT_ALGORITHM",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REDIRECT_URI",
    "GBP_REDIRECT_URI",
    "GBP_MAPS_MONTHLY_CALL_CAP",
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "GOOGLE_OAUTH_REDIRECT_URL",
    "TOKEN_ENCRYPTION_KEY",
    "PAGESPEED_API_KEY",
    "FRONTEND_URL",
    "BASE_URL",
    "TRACKER_DELAY_PROOF_REQUIRED",
    "CORS_ORIGINS",
    "MONGODB_URI",
    "MONGODB_DB_NAME",
    "GCS_BUCKET_NAME",
    "GCS_KEY_JSON",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "GITHUB_TOKEN",
    "GITHUB_OWNER",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "OPENAI_REASONING_EFFORT",
    "OPENAI_CONTENT_PLAN_MODEL",
    "OPENAI_CONTENT_PLAN_MAP_EFFORT",
    "OPENAI_IMAGE_MODEL",
    "THUMBNAIL_MODEL",
    "YT_METADATA_MODEL",
    "YT_METADATA_EFFORT",
    "OPENAI_TTS_MODEL",
    "OPENAI_TTS_VOICE",
    "OPENAI_TTS_INSTRUCTIONS",
    "OPENAI_LOG_PATH",
    "SCRAPE_LOG_PATH",
    "DATAFORSEO_LOGIN",
    "DATAFORSEO_PASSWORD",
    "TRENDS_GEO",
    "TRENDS_LOCATION_NAME",
    "TRENDS_TTL_DAYS",
    "INSTAGRAM_GRAPH_VERSION",
    "INSTAGRAM_REDIRECT_URI",
    "PLUG_INSTA_REDIRECT_URI",
    "INSTAGRAM_OAUTH_SCOPES",
    "FACEBOOK_REDIRECT_URI",
    "FACEBOOK_OAUTH_SCOPES",
    "PLUG_META_IG_CONFIG_ID",
    "PLUG_META_FB_CONFIG_ID",
    "META_GRAPH_VERSION",
    "WEBSITE_LEAD_SECRET",
    "WEBSITE_LEAD_WHATSAPP_ACCOUNT_ID",
    "WEBSITE_LEAD_TEMPLATE_NAME",
    "WEBSITE_LEAD_TEMPLATE_LANGUAGE",
    "WHATSAPP_TEMPLATE_API_SECRET",
)


class _Settings:
    """Plain attribute container; every name in _SETTINGS_NAMES is set from module globals."""

    def __init__(self) -> None:
        g = globals()
        for name in _SETTINGS_NAMES:
            setattr(self, name, g[name])

    @property
    def cors_origin_list(self) -> list[str]:
        return cors_origin_list()

    def __repr__(self) -> str:  # never dump secrets
        return "<beacon Settings>"


settings = _Settings()
