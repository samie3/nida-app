"""Self-serve sign-up: new company + owner login, email verification, trial subscription."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.billing.service import start_trial
from app.config import get_settings
from app.db import SessionLocal
from app.deps import TenantContext, client_ip, get_ctx
from app.mailer import Mail, render, send_safely
from app.models import AuditLog, EmailToken, Org, Role, User
from app.provisioning import create_org, create_user
from app.ratelimit import RateLimiter
from app.routers.auth import _me, _set_session
from app.schemas import MeOut, PasswordMixin, clean
from app.sector_templates import SECTORS
from app.text import Text

router = APIRouter(prefix="/auth", tags=["signup"])
_s = get_settings()
signup_limiter = RateLimiter(_s.signup_max_per_ip_hour, 3600, name="signup")
resend_limiter = RateLimiter(3, 3600, name="resend")


class SignupIn(PasswordMixin):
    org_name: Text = Field(min_length=1, max_length=200)
    full_name: Text = Field(min_length=1, max_length=200)
    email: EmailStr
    sector: str = Field(default="", max_length=64)
    locale: str = Field(default="ar", pattern="^(ar|en)$")
    accept_terms: bool
    # Honeypot: a hidden field real people never fill in.
    website: str = Field(default="", max_length=200)

    @field_validator("sector")
    @classmethod
    def _known_sector(cls, v: str) -> str:
        if v and v not in SECTORS:
            raise ValueError("unknown_sector")
        return v


class VerifyIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_verification(db, user: User, locale: str) -> str:
    """Create a one-time token (only its hash is stored) and email the link. Returns the raw token."""
    s = get_settings()
    db.execute(
        update(EmailToken)
        .where(EmailToken.user_id == user.id, EmailToken.used_at.is_(None))
        .values(used_at=datetime.now(UTC))
    )
    raw = secrets.token_urlsafe(32)
    db.add(
        EmailToken(
            org_id=user.org_id,
            user_id=user.id,
            purpose="verify_email",
            token_hash=_hash(raw),
            expires_at=datetime.now(UTC) + timedelta(hours=s.verify_token_hours),
        )
    )
    db.flush()
    link = f"{s.app_url.rstrip('/')}/{locale}/verify-email?token={raw}"
    subject, text, html = render(
        "verify", locale, link, name=user.full_name or user.email, hours=s.verify_token_hours
    )
    send_safely(Mail(to=user.email, subject=subject, text=text, html=html, meta={"kind": "verify"}))
    return raw


@router.post("/signup", response_model=MeOut, status_code=201)
def signup(body: SignupIn, request: Request, response: Response) -> MeOut:
    s = get_settings()
    if not s.signup_enabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "signup_closed")
    ip = client_ip(request) or "unknown"
    if signup_limiter.is_blocked(ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "rate_limited")
    signup_limiter.hit(ip)
    if body.website.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_input")
    if not body.accept_terms:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "terms_required")
    with SessionLocal() as db:
        email = body.email.strip().lower()
        if db.execute(select(User.id).where(User.email == email)).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "email_taken")
        try:
            org = create_org(db, name=clean(body.org_name) or "Company", locale=body.locale)
            org.sector = body.sector
            org.signup_source = "self_serve"
            org.onboarding = {"step": "sector" if not body.sector else "business", "sector": body.sector}
            # A self-serve owner is an org owner only. Platform-owner rights are never granted here.
            user = create_user(
                db,
                org=org,
                email=email,
                password=body.password,
                full_name=clean(body.full_name) or "",
                role=Role.owner,
                platform_owner=False,
                email_verified=False,
            )
            user.locale = body.locale
            user.last_login_at = datetime.now(UTC)
            start_trial(db, org)
            if body.sector:  # sector chosen on the sign-up form: pre-fill the workspace right away
                from app.routers.onboarding import apply_sector

                apply_sector(db, org, body.sector)
            db.add(
                AuditLog(
                    org_id=org.id,
                    user_id=user.id,
                    action="signup.completed",
                    entity="org",
                    entity_id=str(org.id),
                    ip=ip,
                    meta={"sector": body.sector},
                )
            )
            issue_verification(db, user, body.locale)
            db.commit()
        except IntegrityError as exc:  # same email signing up twice at the same moment
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "email_taken") from exc
        _set_session(response, user)
        return _me(user, org)


@router.post("/verify-email")
def verify_email(body: VerifyIn) -> dict:
    with SessionLocal() as db:  # unscoped: the token itself identifies the user
        tok = db.execute(
            select(EmailToken).where(EmailToken.token_hash == _hash(body.token))
        ).scalar_one_or_none()
        now = datetime.now(UTC)
        if tok is None or tok.purpose != "verify_email":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_token")
        user = db.get(User, tok.user_id)
        if user is not None and user.email_verified_at is not None:
            return {"ok": True, "already": True}
        if tok.used_at is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_token")
        if tok.expires_at <= now:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "token_expired")
        if user is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_token")
        tok.used_at = now
        user.email_verified_at = now
        db.add(
            AuditLog(
                org_id=user.org_id,
                user_id=user.id,
                action="auth.email_verified",
                entity="user",
                entity_id=str(user.id),
                meta={},
            )
        )
        db.commit()
        return {"ok": True, "already": False}


@router.post("/resend-verification", status_code=204)
def resend_verification(ctx: TenantContext = Depends(get_ctx)) -> Response:
    if ctx.user.email_verified_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "already_verified")
    key = str(ctx.user.id)
    if resend_limiter.is_blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "rate_limited")
    resend_limiter.hit(key)
    org: Org = ctx.org
    issue_verification(ctx.db, ctx.user, ctx.user.locale or org.locale)
    ctx.db.commit()
    return Response(status_code=204)
