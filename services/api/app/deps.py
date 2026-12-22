"""Shared request dependencies: current user, tenant-scoped DB session, role checks."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import ROLE_RANK, Org, Role, User
from app.security import decode_session_token
from app.tenancy import scope_session


@dataclass
class TenantContext:
    user: User
    org: Org
    db: Session
    ip: str | None

    @property
    def org_id(self) -> uuid.UUID:
        return self.org.id

    @property
    def role(self) -> Role:
        return Role(self.user.role)


def client_ip(request: Request) -> str | None:
    # The web app proxies to the API and sets X-Forwarded-For; first hop is the browser.
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return request.client.host if request.client else None


def _load_user(request: Request, db: Session) -> User:
    token = request.cookies.get(get_settings().session_cookie_name)
    claims = decode_session_token(token) if token else None
    if not claims:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not_authenticated")
    try:
        user_id = uuid.UUID(claims["sub"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not_authenticated") from exc
    user = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if (
        user is None
        or not user.is_active
        or user.token_version != claims.get("ver")
        or str(user.org_id) != claims.get("org")
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not_authenticated")
    return user


def get_ctx(request: Request) -> Iterator[TenantContext]:
    """Authenticated, tenant-scoped context. Every org-data endpoint depends on this."""
    db = SessionLocal()
    try:
        user = _load_user(request, db)  # unscoped lookup by id from the signed token
        org = db.get(Org, user.org_id)
        if org is None or not org.is_active:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "org_inactive")
        scope_session(db, org.id)  # from here on, every ORM query is filtered by org_id
        yield TenantContext(user=user, org=org, db=db, ip=client_ip(request))
    finally:
        db.close()


def require_role(minimum: Role):
    def checker(ctx: TenantContext = Depends(get_ctx)) -> TenantContext:
        if ROLE_RANK[ctx.role] < ROLE_RANK[minimum]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient_role")
        return ctx

    return checker


def require_platform_owner(ctx: TenantContext = Depends(get_ctx)) -> TenantContext:
    if not ctx.user.is_platform_owner:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "platform_owner_only")
    return ctx


def require_role_by_method(write_minimum: Role, read_minimum: Role = Role.viewer):
    """Router-level guard for add-on routers whose handlers take no ctx: reads need `read_minimum`,
    every other method needs `write_minimum`. Always requires a signed-in user of an active org."""

    def checker(request: Request, ctx: TenantContext = Depends(get_ctx)) -> TenantContext:
        minimum = read_minimum if request.method in ("GET", "HEAD") else write_minimum
        if ROLE_RANK[ctx.role] < ROLE_RANK[minimum]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient_role")
        return ctx

    return checker


# Convenience aliases used by routers.
CanView = Depends(require_role(Role.viewer))
CanEdit = Depends(require_role(Role.agent))
CanAdmin = Depends(require_role(Role.admin))
