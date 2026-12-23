"""Sign-in, sign-out, first-run setup and the current user."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, text
from sqlalchemy.orm import object_session

from app.config import get_settings
from app.db import SessionLocal
from app.deps import TenantContext, client_ip, get_ctx
from app.models import AuditLog, Org, Plan, Role, User
from app.provisioning import any_user_exists, create_org, create_user
from app.ratelimit import RateLimiter
from app.schemas import AccountOut, MeOut, OrgOut, PasswordMixin, UserOut, clean
from app.security import create_session_token, hash_password, verify_password
from app.text import Text

router = APIRouter(prefix="/auth", tags=["auth"])
_s = get_settings()
login_limiter = RateLimiter(_s.login_max_attempts, _s.login_window_seconds, name="login")
# Per-IP limit is looser (an office can share one IP) but still stops spraying.
ip_limiter = RateLimiter(_s.login_max_attempts * 4, _s.login_window_seconds, name="login-ip")


def _set_session(response: Response, user: User) -> None:
    s = get_settings()
    response.set_cookie(
        s.session_cookie_name,
        create_session_token(user.id, user.org_id, user.token_version),
        max_age=s.session_hours * 3600,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


def _account(user: User, org: Org) -> AccountOut:
    """Subscription + onboarding facts for banners. Uses the session the objects belong to."""
    from app.billing import limits  # local import: billing imports routers indirectly

    db = object_session(org)
    sub = limits.subscription_for(db, org.id) if db is not None else None
    status_ = limits.effective_status(sub)
    plan = db.get(Plan, sub.plan_id) if (db is not None and sub is not None) else None
    now = datetime.now(UTC)
    days_left = None
    if sub is not None and sub.trial_ends_at and status_ == "trialing":
        delta = sub.trial_ends_at - now
        days_left = max(0, delta.days + (1 if delta.seconds else 0))
    completed = org.onboarding_completed_at is not None
    return AccountOut(
        subscription_status=status_,
        plan_code=plan.code if plan else None,
        trial_ends_at=sub.trial_ends_at if sub else None,
        trial_days_left=days_left,
        current_period_end=sub.current_period_end if sub else None,
        onboarding_step="done" if completed else (org.onboarding or {}).get("step", "sector"),
        needs_onboarding=not completed,
        email_verified=user.email_verified_at is not None,
        is_suspended=getattr(org, "suspended_at", None) is not None,
    )


def _me(user: User, org: Org) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(user), org=OrgOut.model_validate(org), account=_account(user, org)
    )


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class SetupIn(PasswordMixin):
    org_name: Text = Field(min_length=1, max_length=200)
    full_name: Text = Field(min_length=1, max_length=200)
    email: EmailStr


class ChangePasswordIn(PasswordMixin):
    current_password: str = Field(min_length=1, max_length=200)


@router.get("/status")
def auth_status() -> dict:
    """Tells the login page whether the first-run setup is still open."""
    with SessionLocal() as db:
        return {"needs_setup": not any_user_exists(db)}


@router.post("/setup", response_model=MeOut, status_code=201)
def setup(body: SetupIn, request: Request, response: Response) -> MeOut:
    """First run only: create the platform owner and their company. Closed once any user exists."""
    with SessionLocal() as db:
        # Serialise concurrent first-run attempts (transaction-scoped lock).
        db.execute(text("SELECT pg_advisory_xact_lock(727001)"))
        if any_user_exists(db):
            raise HTTPException(status.HTTP_409_CONFLICT, "setup_closed")
        org = create_org(db, name=clean(body.org_name) or "My company", locale=_s.default_locale)
        user = create_user(
            db,
            org=org,
            email=body.email,
            password=body.password,
            full_name=clean(body.full_name) or "",
            role=Role.owner,
            platform_owner=True,
        )
        user.last_login_at = datetime.now(UTC)
        db.add(
            AuditLog(
                org_id=org.id,
                user_id=user.id,
                action="setup.completed",
                entity="org",
                entity_id=str(org.id),
                ip=client_ip(request),
                meta={},
            )
        )
        db.commit()
        _set_session(response, user)
        return _me(user, org)


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, request: Request, response: Response) -> MeOut:
    email = body.email.strip().lower()
    ip = client_ip(request) or "unknown"
    if login_limiter.is_blocked(email) or ip_limiter.is_blocked(ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "rate_limited")
    with SessionLocal() as db:
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        ok = verify_password(body.password, user.password_hash if user else None)
        org = db.get(Org, user.org_id) if user else None
        if ok and user is not None and user.is_active and org is not None and not org.is_active:
            # Right password, but the platform owner suspended this company: say so plainly.
            raise HTTPException(status.HTTP_403_FORBIDDEN, "org_suspended")
        if not ok or user is None or not user.is_active or org is None or not org.is_active:
            login_limiter.hit(email)
            ip_limiter.hit(ip)
            if user is not None:
                db.add(
                    AuditLog(
                        org_id=user.org_id,
                        user_id=user.id,
                        action="auth.login_failed",
                        entity="user",
                        entity_id=str(user.id),
                        ip=ip,
                        meta={},
                    )
                )
                db.commit()
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_credentials")
        login_limiter.reset(email)
        user.last_login_at = datetime.now(UTC)
        db.add(
            AuditLog(
                org_id=user.org_id,
                user_id=user.id,
                action="auth.login",
                entity="user",
                entity_id=str(user.id),
                ip=ip,
                meta={},
            )
        )
        db.commit()
        _set_session(response, user)
        return _me(user, org)


@router.post("/logout", status_code=204)
def logout() -> Response:
    response = Response(status_code=204)
    response.delete_cookie(get_settings().session_cookie_name, path="/")
    return response


@router.get("/me", response_model=MeOut)
def me(ctx: TenantContext = Depends(get_ctx)) -> MeOut:
    return _me(ctx.user, ctx.org)


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, response: Response, ctx: TenantContext = Depends(get_ctx)):
    if not verify_password(body.current_password, ctx.user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_credentials")
    ctx.user.password_hash = hash_password(body.password)
    ctx.user.token_version += 1  # signs out every other session
    ctx.db.add(
        AuditLog(
            org_id=ctx.org_id,
            user_id=ctx.user.id,
            action="auth.password_changed",
            entity="user",
            entity_id=str(ctx.user.id),
            ip=ctx.ip,
            meta={},
        )
    )
    ctx.db.commit()
    resp = Response(status_code=204)
    _set_session(resp, ctx.user)
    return resp
