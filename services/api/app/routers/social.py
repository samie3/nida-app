"""Social DMs & auto-commenting for one company: accounts, switches, DMs, rules, log, webhooks.

Reads: any signed-in role. Replies: agents and up. Switches, keys, rules, connect: admins.
Pause-all: agents and up (a safety button must be easy to press); resuming needs an admin.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, HTTPException, Path, Query, Request, Response, status
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, func, or_, select

from app import clock
from app.audit import audit
from app.config import get_settings
from app.crypto import encrypt
from app.db import SessionLocal
from app.deps import CanAdmin, CanEdit, CanView, TenantContext, _load_user
from app.messaging.service import get_channel_settings, qr_linked
from app.models import (
    ALL_PLATFORMS,
    ROLE_RANK,
    SOCIAL_PLATFORMS,
    ApiKey,
    Contact,
    Message,
    Org,
    Role,
    SocialAccount,
    SocialActionLog,
    SocialCommentRule,
    SocialIdentity,
)
from app.search import like_contains
from app.social import engine
from app.social.platforms import CAPABILITIES, Incoming, SocialError, authorize_url, get_client, pkce_pair
from app.tenancy import scope_session

router = APIRouter(tags=["social"])
PLATFORM_RE = "^(instagram|tiktok|x)$"
ANY_RE = "^(instagram|tiktok|x|whatsapp)$"
DM_CHANNELS = ("instagram", "tiktok", "x", "whatsapp")
STATE_PURPOSE = "social_oauth"


def redirect_uri(platform: str) -> str:
    s = get_settings()
    return (s.google_redirect_base or s.app_url).rstrip("/") + f"/api/social/oauth/{platform}/callback"


# ------------------------------------------------------------------------------------- overview
def _whatsapp_state(ctx: TenantContext) -> dict:
    s = get_channel_settings(ctx.db)
    cloud = ctx.db.execute(select(ApiKey.id).where(ApiKey.provider == "whatsapp_cloud")).first() is not None
    linked = qr_linked(s)
    return {
        "platform": "whatsapp",
        "status": "connected" if (s.whatsapp_enabled and (cloud or linked)) else "not_connected",
        "handle": s.whatsapp_qr_phone or "",
        "via": "qr" if linked else ("cloud" if cloud else ""),
        "keys_ready": True,
        "keys_source": "",
        "app_id": "",
        "last_error": None,
        "connected_at": None,
        "capabilities": CAPABILITIES["whatsapp"],
        "redirect_uri": "",
    }


def _account_out(ctx: TenantContext, platform: str) -> dict:
    acc = engine.get_account(ctx.db, platform)
    app_id, _secret, source = engine.app_credentials(acc, platform)
    return {
        "platform": platform,
        "status": acc.status if acc else "not_connected",
        "handle": acc.handle if acc else "",
        "via": "api",
        "keys_ready": bool(source),
        "keys_source": source,  # company | platform | ""
        "app_id": acc.app_id if acc else "",  # the company's own id only (never the platform's)
        "has_secret": bool(acc and acc.app_secret_enc),
        "last_error": acc.last_error if acc else None,
        "connected_at": acc.connected_at if acc else None,
        "capabilities": CAPABILITIES[platform],
        "redirect_uri": redirect_uri(platform),
    }


def _settings_out(ctx: TenantContext) -> dict:
    s = engine.get_social_settings(ctx.db)
    now = clock.now()
    org = ctx.org
    return {
        "dm_auto_reply": {p: bool((s.dm_auto_reply or {}).get(p)) for p in ALL_PLATFORMS},
        "auto_comment": {p: bool((s.auto_comment or {}).get(p)) for p in ALL_PLATFORMS},
        "paused": s.paused,
        "daily_cap": engine.effective_cap(s),
        "hard_max": engine.HARD_DAILY_MAX,
        "hourly_limit": engine.HOURLY_LIMIT,
        "sent_today": engine.sent_count(ctx.db, engine._day_start(org, now)),
        "webhook_url": (get_settings().google_redirect_base or get_settings().app_url).rstrip("/")
        + f"/api/webhooks/social/meta/{ctx.org_id}",
        "webhook_verify_token": s.webhook_verify_token
        if ROLE_RANK[ctx.role] >= ROLE_RANK[Role.admin]
        else "",
    }


@router.get("/social/overview")
def overview(ctx: TenantContext = CanView) -> dict:
    out = {
        "accounts": [_account_out(ctx, p) for p in SOCIAL_PLATFORMS] + [_whatsapp_state(ctx)],
        "settings": _settings_out(ctx),
    }
    ctx.db.commit()
    return out


# ------------------------------------------------------------------------------------- settings
class SettingsIn(BaseModel):
    dm_auto_reply: dict[str, bool] | None = None
    auto_comment: dict[str, bool] | None = None
    daily_cap: int | None = Field(None, ge=0, le=engine.HARD_DAILY_MAX)

    @field_validator("dm_auto_reply", "auto_comment")
    @classmethod
    def _platforms(cls, v):
        if v is not None and any(k not in ALL_PLATFORMS for k in v):
            raise ValueError("unknown_platform")
        return v


@router.get("/social/settings")
def get_settings_(ctx: TenantContext = CanView) -> dict:
    out = _settings_out(ctx)
    ctx.db.commit()
    return out


@router.patch("/social/settings")
def patch_settings(body: SettingsIn, ctx: TenantContext = CanAdmin) -> dict:
    s = engine.get_social_settings(ctx.db)
    if body.dm_auto_reply is not None:
        s.dm_auto_reply = {**(s.dm_auto_reply or {}), **body.dm_auto_reply}
    if body.auto_comment is not None:
        s.auto_comment = {**(s.auto_comment or {}), **body.auto_comment}
    if body.daily_cap is not None:
        s.daily_cap = body.daily_cap
    audit(ctx.db, ctx, "social.settings", "social_settings", s.id, **body.model_dump(exclude_none=True))
    ctx.db.commit()
    return get_settings_(ctx)


class PauseIn(BaseModel):
    paused: bool


@router.post("/social/pause")
def pause_all(body: PauseIn, ctx: TenantContext = CanEdit) -> dict:
    """One click stops every automatic social action. Resuming needs an admin."""
    if not body.paused and ROLE_RANK[ctx.role] < ROLE_RANK[Role.admin]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    s = engine.get_social_settings(ctx.db)
    s.paused = body.paused
    audit(ctx.db, ctx, "social.paused" if body.paused else "social.resumed", "social_settings", s.id)
    ctx.db.commit()
    return get_settings_(ctx)


# ------------------------------------------------------------------------------------- accounts
class KeysIn(BaseModel):
    app_id: str = Field(min_length=3, max_length=200)
    app_secret: str | None = Field(None, max_length=300)

    @field_validator("app_id", "app_secret")
    @classmethod
    def _clean(cls, v):
        if v is None:
            return v
        v = v.strip()
        if any(c.isspace() for c in v):
            raise ValueError("social_invalid_app_key")
        return v


def _account_row(ctx: TenantContext, platform: str) -> SocialAccount:
    acc = engine.get_account(ctx.db, platform)
    if acc is None:
        acc = SocialAccount(platform=platform, status="not_connected", meta={})
        ctx.db.add(acc)
        ctx.db.flush()
    return acc


Platform = Path(pattern=PLATFORM_RE)
AnyPlatform = Path(pattern=ANY_RE)


@router.put("/social/accounts/{platform}/keys")
def save_keys(body: KeysIn, platform: str = Platform, ctx: TenantContext = CanAdmin) -> dict:
    """The company's own developer-app keys (advanced; the platform-wide keys are the default)."""
    acc = _account_row(ctx, platform)
    if acc.app_id and acc.app_id != body.app_id and acc.status == "connected":
        _forget_tokens(acc)  # tokens belong to the old app
    acc.app_id = body.app_id
    if body.app_secret:
        acc.app_secret_enc = encrypt(body.app_secret)
    elif not acc.app_secret_enc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "social_invalid_app_key")
    audit(ctx.db, ctx, "social.keys_saved", "social_account", acc.id, platform=platform)
    ctx.db.commit()
    return _account_out(ctx, platform)


@router.delete("/social/accounts/{platform}/keys", status_code=204)
def remove_keys(platform: str = Platform, ctx: TenantContext = CanAdmin) -> Response:
    acc = engine.get_account(ctx.db, platform)
    if acc is not None:
        _forget_tokens(acc)
        acc.app_id, acc.app_secret_enc = "", ""
        audit(ctx.db, ctx, "social.keys_removed", "social_account", acc.id, platform=platform)
        ctx.db.commit()
    return Response(status_code=204)


def _forget_tokens(acc: SocialAccount) -> None:
    acc.access_token_enc = acc.refresh_token_enc = ""
    acc.status, acc.handle, acc.external_id, acc.page_id = "not_connected", "", "", ""
    acc.token_expires_at = acc.connected_at = None
    acc.last_error = None


class ConnectIn(BaseModel):
    locale: str = Field("ar", pattern="^(ar|en)$")


@router.post("/social/accounts/{platform}/connect")
def start_connect(body: ConnectIn, platform: str = Platform, ctx: TenantContext = CanAdmin) -> dict:
    """One click: returns the platform's official sign-in page. Nothing runs a browser on the server."""
    acc = _account_row(ctx, platform)
    app_id, _secret, source = engine.app_credentials(acc, platform)
    if not source:
        raise HTTPException(status.HTTP_409_CONFLICT, "social_keys_missing")
    verifier, challenge = pkce_pair() if platform == "x" else ("", "")
    nonce = secrets.token_urlsafe(12)
    acc.meta = {**(acc.meta or {}), "pkce": verifier, "nonce": nonce}
    now = datetime.now(UTC)
    state = jwt.encode(
        {
            "purpose": STATE_PURPOSE,
            "org": str(ctx.org_id),
            "sub": str(ctx.user.id),
            "platform": platform,
            "locale": body.locale,
            "nonce": nonce,
            "iat": now,
            "exp": now + timedelta(minutes=15),
        },
        get_settings().secret_key,
        algorithm="HS256",
    )
    ctx.db.commit()
    return {"url": authorize_url(platform, app_id, redirect_uri(platform), state, challenge)}


def _back(locale: str, platform: str, result: str, reason: str = "") -> RedirectResponse:
    q = (
        f"connected={platform}"
        if result == "connected"
        else f"error={reason or 'failed'}&platform={platform}"
    )
    return RedirectResponse(f"/{locale}/social?tab=accounts&{q}", status_code=303)


@router.get("/social/oauth/{platform}/callback", include_in_schema=False)
def oauth_callback(
    request: Request, platform: str = Platform, state: str = "", code: str = "", error: str = ""
):
    try:
        claims = jwt.decode(state, get_settings().secret_key, algorithms=["HS256"]) if state else None
    except jwt.PyJWTError:
        claims = None
    if not claims or claims.get("purpose") != STATE_PURPOSE or claims.get("platform") != platform:
        return _back("ar", platform, "error", "state_invalid")
    locale = claims.get("locale", "ar")
    if error or not code:
        return _back(locale, platform, "error", "access_denied")
    db = SessionLocal()
    try:
        try:
            user = _load_user(request, db)
        except HTTPException:
            return _back(locale, platform, "error", "login_required")
        if str(user.id) != claims["sub"] or str(user.org_id) != claims["org"]:
            return _back(locale, platform, "error", "state_invalid")
        org = db.get(Org, user.org_id)
        scope_session(db, org.id)
        acc = engine.get_account(db, platform)
        if acc is None or (acc.meta or {}).get("nonce") != claims.get("nonce"):
            return _back(locale, platform, "error", "state_invalid")
        app_id, secret, source = engine.app_credentials(acc, platform)
        if not source:
            return _back(locale, platform, "error", "social_keys_missing")
        try:
            got = get_client().exchange(
                platform, app_id, secret, code, redirect_uri(platform), (acc.meta or {}).get("pkce", "")
            )
        except SocialError as exc:
            acc.status, acc.last_error = "error", exc.code[:200]
            db.commit()
            return _back(locale, platform, "error", exc.code)
        acc.access_token_enc = encrypt(got.access_token)
        acc.refresh_token_enc = encrypt(got.refresh_token) if got.refresh_token else ""
        acc.token_expires_at = clock.now() + timedelta(seconds=got.expires_in) if got.expires_in else None
        acc.external_id, acc.handle, acc.page_id = got.external_id[:120], got.handle[:120], got.page_id[:120]
        acc.status, acc.last_error, acc.connected_at = "connected", None, clock.now()
        acc.meta = {k: v for k, v in (acc.meta or {}).items() if k not in ("pkce", "nonce")}
        from app.deps import TenantContext as Ctx

        audit(
            db,
            Ctx(user=user, org=org, db=db, ip=None),
            "social.connected",
            "social_account",
            acc.id,
            platform=platform,
        )
        db.commit()
        return _back(locale, platform, "connected")
    finally:
        db.close()


@router.post("/social/accounts/{platform}/disconnect")
def disconnect(platform: str = Platform, ctx: TenantContext = CanAdmin) -> dict:
    acc = engine.get_account(ctx.db, platform)
    if acc is not None:
        _forget_tokens(acc)
        audit(ctx.db, ctx, "social.disconnected", "social_account", acc.id, platform=platform)
        ctx.db.commit()
    return _account_out(ctx, platform)


@router.post("/social/sync")
def sync_now(ctx: TenantContext = CanEdit) -> dict:
    """Read new DMs / mentions where the platform has no push (X). Rate-limited per account."""
    out = {}
    for p in ("x",):
        try:
            out[p] = engine.poll(ctx.db, ctx.org, p)
        except SocialError as exc:
            out[p] = {"error": exc.code}
    ctx.db.commit()
    return out


# ---------------------------------------------------------------------------------------- DMs
def _dm_where():
    return Message.channel.in_(DM_CHANNELS)


@router.get("/social/conversations")
def conversations(
    ctx: TenantContext = CanView,
    platform: str | None = Query(None, pattern=ANY_RE),
    q: str | None = Query(None, max_length=100),
    limit: int = Query(50, ge=1, le=100),
) -> dict:
    """Unified social DMs (Instagram, X, TikTok, WhatsApp) from the shared inbox, newest first."""
    chans = (platform,) if platform else DM_CHANNELS
    last = (
        select(Message.contact_id, func.max(Message.created_at).label("last_at"))
        .where(Message.contact_id.is_not(None), Message.channel.in_(chans))
        .group_by(Message.contact_id)
        .subquery()
    )
    stmt = select(Contact, last.c.last_at).join(last, last.c.contact_id == Contact.id)
    if q:
        like = like_contains(q)
        handles = select(SocialIdentity.contact_id).where(SocialIdentity.handle.ilike(like))
        stmt = stmt.where(
            or_(Contact.full_name.ilike(like), Contact.phone.ilike(like), Contact.id.in_(handles))
        )
    rows = ctx.db.execute(stmt.order_by(last.c.last_at.desc()).limit(limit)).all()
    ids = [c.id for c, _ in rows]
    lasts: dict[uuid.UUID, Message] = {}
    unread: dict[uuid.UUID, int] = {}
    if ids:
        sub = (
            select(Message.contact_id, func.max(Message.created_at).label("m"))
            .where(Message.contact_id.in_(ids), Message.channel.in_(chans))
            .group_by(Message.contact_id)
            .subquery()
        )
        for m in ctx.db.execute(
            select(Message).join(
                sub, and_(Message.contact_id == sub.c.contact_id, Message.created_at == sub.c.m)
            )
        ).scalars():
            lasts[m.contact_id] = m
        for cid, n in ctx.db.execute(
            select(Message.contact_id, func.count())
            .where(
                Message.contact_id.in_(ids), Message.direction == "in", Message.seen_at.is_(None), _dm_where()
            )
            .group_by(Message.contact_id)
        ).all():
            unread[cid] = n
    items = []
    for c, last_at in rows:
        m = lasts.get(c.id)
        items.append(
            {
                "contact_id": str(c.id),
                "name": c.full_name,
                "phone": c.phone,
                "channel": m.channel if m else None,
                "last_body": (m.body or "")[:200] if m else "",
                "last_direction": m.direction if m else None,
                "last_at": last_at.isoformat() if last_at else None,
                "unread": unread.get(c.id, 0),
            }
        )
    return {"items": items}


def _contact(ctx: TenantContext, contact_id: uuid.UUID) -> Contact:
    c = ctx.db.get(Contact, contact_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return c


def _msg_out(m: Message) -> dict:
    return {
        "id": str(m.id),
        "channel": m.channel,
        "direction": m.direction,
        "status": m.status,
        "body": m.body,
        "error": m.error,
        "sent_by": m.sent_by,
        "created_at": m.created_at.isoformat(),
    }


@router.get("/social/conversations/{contact_id}")
def conversation(contact_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    c = _contact(ctx, contact_id)
    msgs = list(
        ctx.db.execute(
            select(Message)
            .where(Message.contact_id == c.id, _dm_where())
            .order_by(Message.created_at.desc())
            .limit(200)
        ).scalars()
    )
    msgs.reverse()
    idents = ctx.db.execute(select(SocialIdentity).where(SocialIdentity.contact_id == c.id)).scalars()
    channels = sorted({m.channel for m in msgs})
    return {
        "contact": {
            "id": str(c.id),
            "name": c.full_name,
            "phone": c.phone,
            "opted_out": c.opted_out_at is not None,
        },
        "handles": {i.platform: i.handle for i in idents},
        "channels": channels,
        "messages": [_msg_out(m) for m in msgs],
    }


class ReplyIn(BaseModel):
    platform: str = Field(pattern=ANY_RE)
    body: str = Field(min_length=1, max_length=2000)


@router.post("/social/conversations/{contact_id}/reply", status_code=201)
def send_reply(contact_id: uuid.UUID, body: ReplyIn, ctx: TenantContext = CanEdit) -> dict:
    c = _contact(ctx, contact_id)
    if c.opted_out_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "social_opted_out")
    if not CAPABILITIES[body.platform]["dm"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "social_unsupported")
    try:
        msg = engine.reply(ctx.db, ctx.org, body.platform, c, body.body.strip(), ctx.user.email[:32])
    except SocialError as exc:
        ctx.db.commit()  # keep the failed message so the team sees it
        raise HTTPException(status.HTTP_409_CONFLICT, f"social_{exc.code}") from exc
    engine.log_action(
        ctx.db,
        platform=body.platform,
        kind="dm_reply",
        auto=False,
        target_id=str(msg.id),
        author=ctx.user.email[:120],
        text=msg.body,
        status="sent" if msg.status in ("sent", "delivered") else "failed",
        reason="" if msg.status in ("sent", "delivered") else (msg.error or msg.status)[:64],
    )
    audit(ctx.db, ctx, "social.reply", "message", msg.id, platform=body.platform)
    ctx.db.commit()
    return _msg_out(msg)


class SuggestIn(BaseModel):
    platform: str = Field(pattern=ANY_RE)


@router.post("/social/conversations/{contact_id}/suggest")
def suggest(contact_id: uuid.UUID, body: SuggestIn, ctx: TenantContext = CanEdit) -> dict:
    """AI-suggested reply to the latest message, in the company's voice. Never sent by itself."""
    c = _contact(ctx, contact_id)
    last_in = (
        ctx.db.execute(
            select(Message)
            .where(Message.contact_id == c.id, Message.direction == "in", _dm_where())
            .order_by(Message.created_at.desc())
        )
        .scalars()
        .first()
    )
    if last_in is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "social_nothing_to_answer")
    try:
        text = engine.suggest_reply(ctx.db, ctx.org, body.platform, last_in.body)
    except Exception as exc:  # noqa: BLE001 - every AI failure reads the same to the user
        raise HTTPException(status.HTTP_409_CONFLICT, "social_ai_unavailable") from exc
    ctx.db.commit()
    return {"reply": text}


@router.post("/social/conversations/{contact_id}/read", status_code=204)
def mark_read(contact_id: uuid.UUID, ctx: TenantContext = CanEdit) -> Response:
    _contact(ctx, contact_id)
    now = clock.now()
    for m in ctx.db.execute(
        select(Message).where(
            Message.contact_id == contact_id,
            Message.direction == "in",
            Message.seen_at.is_(None),
            _dm_where(),
        )
    ).scalars():
        m.seen_at = now
    ctx.db.commit()
    return Response(status_code=204)


# -------------------------------------------------------------------------------------- rules
class RuleIn(BaseModel):
    platform: str = Field(pattern=PLATFORM_RE)
    name: str = Field("", max_length=120)
    enabled: bool = True
    keywords: list[str] | str = Field(default_factory=list)
    reply_mode: str = Field("template", pattern="^(template|ai)$")
    template: str = Field("", max_length=900)
    daily_cap: int = Field(30, ge=0, le=500)
    quiet_start: str = Field("", pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")
    quiet_end: str = Field("", pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")

    @field_validator("keywords")
    @classmethod
    def _kw(cls, v):
        return engine.parse_keywords(v)


class RulePatch(BaseModel):
    name: str | None = Field(None, max_length=120)
    enabled: bool | None = None
    keywords: list[str] | str | None = None
    reply_mode: str | None = Field(None, pattern="^(template|ai)$")
    template: str | None = Field(None, max_length=900)
    daily_cap: int | None = Field(None, ge=0, le=500)
    quiet_start: str | None = Field(None, pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")
    quiet_end: str | None = Field(None, pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")

    @field_validator("keywords")
    @classmethod
    def _kw(cls, v):
        return None if v is None else engine.parse_keywords(v)


def _rule_out(r: SocialCommentRule) -> dict:
    return {
        "id": str(r.id),
        "platform": r.platform,
        "name": r.name,
        "enabled": r.enabled,
        "keywords": r.keywords or [],
        "reply_mode": r.reply_mode,
        "template": r.template,
        "daily_cap": r.daily_cap,
        "quiet_start": r.quiet_start,
        "quiet_end": r.quiet_end,
    }


def _check_rule(r: SocialCommentRule) -> None:
    if r.reply_mode == "template" and not (r.template or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "social_template_required")


@router.get("/social/rules")
def list_rules(
    ctx: TenantContext = CanView, platform: str | None = Query(None, pattern=PLATFORM_RE)
) -> list[dict]:
    q = select(SocialCommentRule).order_by(SocialCommentRule.created_at)
    if platform:
        q = q.where(SocialCommentRule.platform == platform)
    return [_rule_out(r) for r in ctx.db.execute(q).scalars()]


@router.post("/social/rules", status_code=201)
def create_rule(body: RuleIn, ctx: TenantContext = CanAdmin) -> dict:
    r = SocialCommentRule(**body.model_dump())
    _check_rule(r)
    ctx.db.add(r)
    ctx.db.flush()
    audit(ctx.db, ctx, "social.rule_created", "social_rule", r.id, platform=r.platform)
    ctx.db.commit()
    return _rule_out(r)


def _rule(ctx: TenantContext, rule_id: uuid.UUID) -> SocialCommentRule:
    r = ctx.db.get(SocialCommentRule, rule_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return r


@router.patch("/social/rules/{rule_id}")
def update_rule(rule_id: uuid.UUID, body: RulePatch, ctx: TenantContext = CanAdmin) -> dict:
    r = _rule(ctx, rule_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(r, k, v)
    _check_rule(r)
    audit(ctx.db, ctx, "social.rule_updated", "social_rule", r.id)
    ctx.db.commit()
    return _rule_out(r)


@router.delete("/social/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: uuid.UUID, ctx: TenantContext = CanAdmin) -> Response:
    r = _rule(ctx, rule_id)
    ctx.db.delete(r)
    audit(ctx.db, ctx, "social.rule_deleted", "social_rule", rule_id)
    ctx.db.commit()
    return Response(status_code=204)


class RuleTestIn(BaseModel):
    platform: str = Field(pattern=PLATFORM_RE)
    text: str = Field(min_length=1, max_length=2000)


@router.post("/social/rules/test")
def test_rule(body: RuleTestIn, ctx: TenantContext = CanView) -> dict:
    """Which rule would answer this comment, and would it go out right now (nothing is sent)?"""
    rule = engine.pick_rule(ctx.db, body.platform, body.text)
    if rule is None:
        return {"rule": None, "would_send": False, "reason": "no_match"}
    settings = engine.get_social_settings(ctx.db)
    reason = engine.block_reason(ctx.db, ctx.org, settings, body.platform, "comment_reply", clock.now(), rule)
    preview = engine.render_template(rule.template, "customer") if rule.reply_mode == "template" else ""
    ctx.db.commit()
    return {"rule": _rule_out(rule), "would_send": reason is None, "reason": reason or "", "preview": preview}


# ---------------------------------------------------------------------------------------- log
@router.get("/social/log")
def action_log(
    ctx: TenantContext = CanView,
    platform: str | None = Query(None, pattern=ANY_RE),
    limit: int = Query(50, ge=1, le=200),
) -> list[dict]:
    q = select(SocialActionLog).order_by(SocialActionLog.created_at.desc()).limit(limit)
    if platform:
        q = q.where(SocialActionLog.platform == platform)
    return [
        {
            "id": str(r.id),
            "platform": r.platform,
            "kind": r.kind,
            "auto": r.auto,
            "author": r.author,
            "incoming": r.incoming[:300],
            "text": r.text,
            "status": r.status,
            "reason": r.reason,
            "created_at": r.created_at.isoformat(),
        }
        for r in ctx.db.execute(q).scalars()
    ]


# ----------------------------------------------------------------------------------- webhooks
def _org_db(org_id: uuid.UUID):
    db = SessionLocal()
    org = db.get(Org, org_id)
    if org is None or not org.is_active:
        db.close()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    scope_session(db, org.id)
    return db, org


@router.get("/webhooks/social/meta/{org_id}", response_class=PlainTextResponse, include_in_schema=False)
def meta_verify(
    org_id: uuid.UUID,
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge", max_length=200),
):
    db, _org = _org_db(org_id)
    try:
        expected = engine.get_social_settings(db).webhook_verify_token
        db.commit()
    finally:
        db.close()
    if mode != "subscribe" or not expected or not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    return challenge


def _signed(raw: bytes, header: str, secret: str) -> bool:
    if not secret or not header.startswith("sha256="):
        return False
    want = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header[7:])


def handle_meta_payload(db, org: Org, payload: dict) -> dict:
    """Instagram webhook: `messaging` = DMs, `changes[field=comments]` = comments on our posts."""
    acc = engine.get_account(db, "instagram")
    own = acc.external_id if acc else ""
    dms = comments = 0
    for entry in payload.get("entry") or []:
        for ev in entry.get("messaging") or []:
            m = ev.get("message") or {}
            sender = str((ev.get("sender") or {}).get("id") or "")
            if not m.get("text") or m.get("is_echo") or not sender or sender == own:
                continue
            msg = engine.store_dm(
                db, org, "instagram", Incoming("dm", str(m.get("mid") or ""), sender, "", m["text"])
            )
            if msg is not None:
                dms += 1
                engine.auto_reply_dm(db, org, "instagram", msg)
        for ch in entry.get("changes") or []:
            if ch.get("field") != "comments":
                continue
            v = ch.get("value") or {}
            frm = v.get("from") or {}
            if not v.get("id") or not v.get("text"):
                continue
            comments += 1
            engine.handle_comment(
                db,
                org,
                "instagram",
                Incoming(
                    "comment",
                    str(v["id"]),
                    str(frm.get("id") or ""),
                    frm.get("username", ""),
                    v["text"],
                    str((v.get("media") or {}).get("id") or ""),
                ),
            )
    return {"dms": dms, "comments": comments}


@router.post("/webhooks/social/meta/{org_id}", include_in_schema=False)
async def meta_events(org_id: uuid.UUID, request: Request) -> dict:
    raw = await request.body()
    db, org = _org_db(org_id)
    try:
        acc = engine.get_account(db, "instagram")
        _id, secret, _src = engine.app_credentials(acc, "instagram")
        if not _signed(raw, request.headers.get("x-hub-signature-256", ""), secret):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_signature")
        try:
            import json

            payload = json.loads(raw or b"{}")
        except ValueError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "bad_json") from exc
        out = handle_meta_payload(db, org, payload)
        db.commit()
        return out
    finally:
        db.close()
