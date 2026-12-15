"""Public signup, email verification, and Google account sign-in."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from pymongo.errors import DuplicateKeyError

from backend.main.auth import create_token, current_user, hash_password
from backend.main.config import FRONTEND_URL
from backend.main.db import access_col, get_db, projects_col, users_col
from backend.main.mailer import send_mail
from backend.main.models import Access, Domain, Project, User, UserType, utc_now

router = APIRouter()

_VERIFY_HOURS = 24
_CODE_MINUTES = 10
# Self-serve clients get video + statics. Website/WhatsApp stay staff-provisioned.
SIGNUP_DOMAINS = (
    Domain.VIDEOS,
    Domain.SOCIALMEDIA,
)

SIGNUP_DELIVERABLE_SLOTS = (
    {"type": "video", "format": "long"},
    {"type": "video", "format": "short"},
    {"type": "static_post"},
)


class SignupBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


class VerifyBody(BaseModel):
    token: str = Field(min_length=10)


class ResendBody(BaseModel):
    email: EmailStr


class GoogleFinishBody(BaseModel):
    code: str = Field(min_length=10)


class DeletionBody(BaseModel):
    email: EmailStr
    note: str = Field(default="", max_length=2000)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _local_frontend() -> bool:
    host = (FRONTEND_URL or "").lower()
    return "localhost" in host or "127.0.0.1" in host


def _frontend() -> str:
    return (FRONTEND_URL or "http://localhost:5173").rstrip("/")


def verifications():
    return get_db()["email_verifications"]


def login_codes():
    return get_db()["login_codes"]


def deletion_requests():
    return get_db()["data_deletion_requests"]


def _signup_deliverables() -> tuple[list[dict], str]:
    from backend.trackers.tracker_settings import (
        DELIVERABLES_PERIOD_MONTH,
        expand_weekly_slots_to_monthly,
    )

    return expand_weekly_slots_to_monthly(list(SIGNUP_DELIVERABLE_SLOTS)), DELIVERABLES_PERIOD_MONTH


def _ensure_signup_workspace(project: dict, user_id: str) -> dict:
    """Domains + deliverables so Videos/Statics show for self-serve owners."""
    project_id = project["id"]
    for domain in SIGNUP_DOMAINS:
        access_col().update_one(
            {"user_id": user_id, "project_id": project_id, "domain": domain.value},
            {
                "$setOnInsert": Access(
                    user_id=user_id,
                    project_id=project_id,
                    domain=domain,
                ).model_dump(mode="json")
            },
            upsert=True,
        )
    raw = project.get("tracker_deliverables")
    needs_slots = not isinstance(raw, list) or len(raw) == 0
    if needs_slots:
        slots, period = _signup_deliverables()
        projects_col().update_one(
            {"id": project_id},
            {
                "$set": {
                    "tracker_deliverables": slots,
                    "tracker_deliverables_period": period,
                    "updated_at": utc_now(),
                }
            },
        )
        project = dict(project)
        project["tracker_deliverables"] = slots
        project["tracker_deliverables_period"] = period
    return project


def create_owned_project(user: dict) -> dict:
    existing = projects_col().find_one(
        {"owner_user_id": user["id"], "deleted_at": None},
        {"_id": 0},
    )
    if existing:
        return _ensure_signup_workspace(existing, user["id"])
    from backend.trackers.tracker_settings import current_week_tuple

    year, month, week = current_week_tuple()
    slots, period = _signup_deliverables()
    doc = Project(
        name=str(user.get("name") or "My practice").strip() or "My practice",
        owner_user_id=user["id"],
        profession="doctor",
        plan="doctor_organic",
        tracker_start_year=year,
        tracker_start_month=month,
        tracker_start_week=week,
        tracker_deliverables=slots,
        tracker_deliverables_period=period,
    ).model_dump(mode="json")
    projects_col().insert_one(doc)
    return _ensure_signup_workspace(doc, user["id"])


def _issue_verification(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    verifications().delete_many({"user_id": user_id})
    verifications().insert_one(
        {
            "user_id": user_id,
            "token_hash": _hash(token),
            "expires_at": _now() + timedelta(hours=_VERIFY_HOURS),
            "created_at": _now(),
        }
    )
    return token


def _verification_link(token: str) -> str:
    return f"{_frontend()}/verify-email?token={token}"


def _mail_verification(email: str, link: str) -> bool:
    try:
        return send_mail(
            email,
            "Verify your Plug account",
            (
                "Confirm this email to finish creating your Plug account.\n\n"
                f"{link}\n\n"
                "This link expires in 24 hours. If you did not sign up, ignore this message.\n"
            ),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[signup] verification email failed: {exc}", flush=True)
        return False


def _signup_payload(email: str, link: str, mailed: bool) -> dict:
    payload = {"ok": True, "email": email, "mailed": mailed}
    if not mailed and _local_frontend():
        payload["verification_url"] = link
    return payload


def issue_login_code(user_id: str) -> str:
    code = secrets.token_urlsafe(32)
    login_codes().insert_one(
        {
            "code_hash": _hash(code),
            "user_id": user_id,
            "expires_at": _now() + timedelta(minutes=_CODE_MINUTES),
            "created_at": _now(),
        }
    )
    return code


def complete_google_account(email: str, name: str, google_sub: str) -> dict:
    email = email.strip().lower()
    if not email:
        raise HTTPException(400, "Google did not share an email address")
    user = users_col().find_one({"email": email}, {"_id": 0})
    if user and not user.get("is_active", True):
        raise HTTPException(403, "This account is inactive")
    if user is None:
        doc = User(
            email=email,
            name=(name or email.split("@")[0]).strip() or email,
            password_hash=None,
            type=UserType.CLIENT,
        ).model_dump(mode="json")
        doc["email_verified"] = True
        doc["setup_complete"] = False
        doc["google_sub"] = google_sub
        try:
            users_col().insert_one(doc)
        except DuplicateKeyError:
            doc = users_col().find_one({"email": email}, {"_id": 0})
        user = doc
        create_owned_project(user)
        return users_col().find_one({"id": user["id"]}, {"_id": 0}) or user

    updates = {"updated_at": utc_now(), "email_verified": True}
    if google_sub:
        updates["google_sub"] = google_sub
    if name and not str(user.get("name") or "").strip():
        updates["name"] = name.strip()
    users_col().update_one({"id": user["id"]}, {"$set": updates})
    user = users_col().find_one({"id": user["id"]}, {"_id": 0})
    if str(user.get("type") or "") != UserType.CLIENT.value or user.get("setup_complete") is True:
        return user
    linked = projects_col().find_one({"owner_user_id": user["id"]}) or access_col().find_one(
        {"user_id": user["id"]}
    )
    if user.get("setup_complete") is None and linked:
        users_col().update_one({"id": user["id"]}, {"$set": {"setup_complete": True}})
        user["setup_complete"] = True
        return user
    create_owned_project(user)
    if user.get("setup_complete") is None:
        users_col().update_one({"id": user["id"]}, {"$set": {"setup_complete": False}})
        user["setup_complete"] = False
    return user


@router.post("/auth.signup")
def auth_signup(body: SignupBody):
    email = str(body.email).lower()
    existing = users_col().find_one({"email": email}, {"_id": 0})
    if existing and existing.get("email_verified") is not False:
        raise HTTPException(409, "An account with this email already exists. Sign in.")
    if existing:
        user = existing
        users_col().update_one(
            {"id": user["id"]},
            {
                "$set": {
                    "name": body.name.strip(),
                    "password_hash": hash_password(body.password),
                    "updated_at": utc_now(),
                }
            },
        )
    else:
        user = User(
            email=email,
            name=body.name.strip(),
            password_hash=hash_password(body.password),
            type=UserType.CLIENT,
        ).model_dump(mode="json")
        user["email_verified"] = False
        user["setup_complete"] = False
        try:
            users_col().insert_one(user)
        except DuplicateKeyError:
            raise HTTPException(409, "An account with this email already exists. Sign in.")
    token = _issue_verification(user["id"])
    link = _verification_link(token)
    mailed = _mail_verification(email, link)
    if not mailed:
        print(f"[signup] verification link for {email}: {link}", flush=True)
    return _signup_payload(email, link, mailed)


@router.post("/auth.verify-email")
def auth_verify_email(body: VerifyBody):
    row = verifications().find_one({"token_hash": _hash(body.token.strip())})
    if not row:
        raise HTTPException(400, "This verification link is invalid")
    expires = row.get("expires_at")
    if isinstance(expires, datetime):
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < _now():
            raise HTTPException(400, "This verification link has expired")
    user = users_col().find_one({"id": row["user_id"]}, {"_id": 0})
    if not user or not user.get("is_active", True):
        raise HTTPException(400, "This account is not available")
    users_col().update_one(
        {"id": user["id"]},
        {"$set": {"email_verified": True, "setup_complete": False, "updated_at": utc_now()}},
    )
    verifications().delete_many({"user_id": user["id"]})
    user["email_verified"] = True
    user["setup_complete"] = False
    create_owned_project(user)
    fresh = users_col().find_one({"id": user["id"]}, {"_id": 0})
    return {"token": create_token(fresh), "user": _public(fresh)}


@router.post("/auth.resend-verification")
def auth_resend(body: ResendBody):
    email = str(body.email).lower()
    user = users_col().find_one({"email": email}, {"_id": 0})
    if user and user.get("email_verified") is False:
        token = _issue_verification(user["id"])
        link = _verification_link(token)
        mailed = _mail_verification(email, link)
        if not mailed:
            print(f"[signup] verification link for {email}: {link}", flush=True)
        return _signup_payload(email, link, mailed)
    return {"ok": True, "email": email, "mailed": False}


@router.post("/auth.google.finish")
def auth_google_finish(body: GoogleFinishBody):
    row = login_codes().find_one_and_delete({"code_hash": _hash(body.code.strip())})
    if not row:
        raise HTTPException(400, "This Google sign-in link has expired. Try again.")
    expires = row.get("expires_at")
    if isinstance(expires, datetime):
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < _now():
            raise HTTPException(400, "This Google sign-in link has expired. Try again.")
    user = users_col().find_one({"id": row["user_id"]}, {"_id": 0})
    if not user or not user.get("is_active", True):
        raise HTTPException(403, "This account is inactive")
    return {"token": create_token(user), "user": _public(user)}


@router.post("/auth.setup.finish")
def auth_setup_finish(auth: dict = Depends(current_user)):
    user = users_col().find_one({"id": auth["user_id"]}, {"_id": 0})
    if not user:
        raise HTTPException(401, "User not found")
    users_col().update_one(
        {"id": user["id"]},
        {"$set": {"setup_complete": True, "updated_at": utc_now()}},
    )
    return {"ok": True}


@router.post("/privacy.deletion-request")
def privacy_deletion_request(body: DeletionBody):
    deletion_requests().insert_one(
        {
            "email": str(body.email).lower(),
            "note": body.note.strip(),
            "created_at": utc_now(),
            "status": "requested",
        }
    )
    return {"ok": True}


def _public(user: dict) -> dict:
    out = dict(user)
    out.pop("_id", None)
    out.pop("password_hash", None)
    return out
