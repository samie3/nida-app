"""Integrations & Keys: encrypted provider keys, fallback order, health lights, usage meter."""

import re
import time
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy import func, select

from app.audit import audit
from app.config import get_settings
from app.crypto import decrypt, encrypt, hint
from app.deps import CanAdmin, CanView, TenantContext
from app.key_manager import PROVIDERS, ProviderError, key_health, provider_health
from app.key_manager import adapters as adapter_mod
from app.models import ApiKey, ProviderSetting, UsageCost
from app.schemas import ORM, clean

router = APIRouter(prefix="/integrations", tags=["integrations"])
CAPABILITIES = ("realtime", "llm", "stt", "tts", "embedding")


class KeyIn(BaseModel):
    provider: str
    key: str = Field(min_length=8, max_length=500)
    label: str = Field(default="", max_length=120)
    priority: int = Field(default=0, ge=0, le=1000)
    config: dict[str, str] = Field(default_factory=dict)

    @field_validator("provider")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in PROVIDERS:
            raise ValueError("unknown_provider")
        return v

    @model_validator(mode="before")
    @classmethod
    def _smtp_password(cls, data):
        # Google shows App Passwords as "abcd efgh ijkl mnop": the spaces are not part of it.
        if isinstance(data, dict) and data.get("provider") == "smtp" and isinstance(data.get("key"), str):
            data = {**data, "key": app_password(data["key"])}
        return data

    @field_validator("key")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if any(ch.isspace() for ch in v):
            raise ValueError("invalid_key")
        return v


class KeyPatch(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=1000)
    config: dict[str, str] | None = None


class KeyOut(ORM):
    id: uuid.UUID
    provider: str
    label: str
    key_hint: str
    priority: int
    enabled: bool
    config: dict
    cooldown_until: datetime | None
    consecutive_failures: int
    success_count: int
    failure_count: int
    last_error: str | None
    last_used_at: datetime | None
    last_checked_at: datetime | None
    created_at: datetime
    health: str = "unknown"


class OrderItem(BaseModel):
    provider: str
    enabled: bool = True


class OrderIn(BaseModel):
    providers: list[OrderItem] = Field(max_length=20)


def app_password(value: str) -> str:
    """Remove the display spaces from a 16-letter Google App Password; leave other passwords alone."""
    v = value.strip()
    if re.fullmatch(r"[A-Za-z]{4}( [A-Za-z]{4}){3}", v):
        return v.replace(" ", "")
    return v


def _key_out(k: ApiKey) -> KeyOut:
    out = KeyOut.model_validate(k)
    out.health = key_health(k)
    return out


def _config_for(provider: str, config: dict[str, str]) -> dict[str, str]:
    info = PROVIDERS[provider]
    allowed = set(info.config_fields) | set(info.optional_fields)
    out = {k: (clean(v) or "")[:120] for k, v in config.items() if k in allowed}
    return {k: v for k, v in out.items() if v or k in info.config_fields}


def _get_key(ctx: TenantContext, key_id: uuid.UUID) -> ApiKey:
    key = ctx.db.get(ApiKey, key_id)
    if key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return key


# ---------------- catalogue + health ----------------
@router.get("/providers")
def providers(ctx: TenantContext = CanView) -> list[dict]:
    keys = ctx.db.execute(select(ApiKey)).scalars().all()
    by_provider: dict[str, list[ApiKey]] = {}
    for k in keys:
        by_provider.setdefault(k.provider, []).append(k)
    return [
        {
            "provider": p.key,
            "name": p.name,
            "capabilities": list(p.capabilities),
            "docs_url": p.docs_url,
            "test_supported": p.test_supported,
            "config_fields": list(p.config_fields),
            "optional_fields": list(p.optional_fields),
            "stub": p.note == "stub",
            "keys": len(by_provider.get(p.key, [])),
            "health": provider_health(by_provider.get(p.key, [])),
        }
        for p in PROVIDERS.values()
    ]


@router.get("/health")
def health(ctx: TenantContext = CanView) -> list[dict]:
    """Compact health lights for the Home screen."""
    return [
        {"provider": p["provider"], "name": p["name"], "health": p["health"], "keys": p["keys"]}
        for p in providers(ctx)
    ]


# ---------------- keys ----------------
@router.get("/keys", response_model=list[KeyOut])
def list_keys(ctx: TenantContext = CanView, provider: str | None = None):
    stmt = select(ApiKey).order_by(ApiKey.provider, ApiKey.priority, ApiKey.created_at)
    if provider:
        stmt = stmt.where(ApiKey.provider == provider)
    return [_key_out(k) for k in ctx.db.execute(stmt).scalars()]


@router.post("/keys", response_model=KeyOut, status_code=201)
def add_key(body: KeyIn, ctx: TenantContext = CanAdmin):
    count = ctx.db.execute(select(func.count()).where(ApiKey.provider == body.provider)).scalar_one()
    key = ApiKey(
        provider=body.provider,
        label=clean(body.label) or f"{PROVIDERS[body.provider].name} #{count + 1}",
        encrypted_key=encrypt(body.key),
        key_hint=hint(body.key),
        priority=body.priority if body.priority else count,
        config=_config_for(body.provider, body.config),
    )
    ctx.db.add(key)
    ctx.db.flush()
    audit(ctx.db, ctx, "api_key.added", "api_key", key.id, provider=body.provider)  # never the key itself
    ctx.db.commit()
    return _key_out(key)


@router.patch("/keys/{key_id}", response_model=KeyOut)
def update_key(key_id: uuid.UUID, body: KeyPatch, ctx: TenantContext = CanAdmin):
    key = _get_key(ctx, key_id)
    if body.label is not None:
        key.label = clean(body.label) or key.label
    if body.priority is not None:
        key.priority = body.priority
    if body.config is not None:
        key.config = _config_for(key.provider, body.config)
    if body.enabled is not None:
        key.enabled = body.enabled
        if body.enabled:  # switching a key back on gives it a clean slate
            key.cooldown_until, key.consecutive_failures, key.last_error = None, 0, None
    audit(
        ctx.db,
        ctx,
        "api_key.updated",
        "api_key",
        key.id,
        **body.model_dump(exclude_none=True, exclude={"config"}),
    )
    ctx.db.commit()
    return _key_out(key)


@router.delete("/keys/{key_id}", status_code=204)
def delete_key(key_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    key = _get_key(ctx, key_id)
    ctx.db.delete(key)
    audit(ctx.db, ctx, "api_key.deleted", "api_key", key_id, provider=key.provider)
    ctx.db.commit()
    return Response(status_code=204)


@router.post("/keys/{key_id}/reset", response_model=KeyOut)
def reset_key(key_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    key = _get_key(ctx, key_id)
    key.cooldown_until, key.consecutive_failures, key.last_error = None, 0, None
    ctx.db.commit()
    return _key_out(key)


@router.post("/keys/{key_id}/test")
def test_key(key_id: uuid.UUID, ctx: TenantContext = CanAdmin) -> dict:
    """Make one cheap, read-only call to the provider with this key."""
    key = _get_key(ctx, key_id)
    info = PROVIDERS[key.provider]
    if not info.test_supported:
        return {"ok": None, "status": "unsupported", "health": key_health(key)}
    start = time.monotonic()
    try:
        adapter_mod.test_key(
            key.provider,
            decrypt(key.encrypted_key),
            key.config or {},
            timeout=min(get_settings().provider_timeout_seconds, 15),
        )
        ok, kind, message = True, "ok", ""
    except ProviderError as err:
        ok, kind, message = False, err.kind, str(err)
    ms = int((time.monotonic() - start) * 1000)
    key.last_checked_at = datetime.now(UTC)
    if ok:
        key.consecutive_failures, key.cooldown_until, key.last_error = 0, None, None
    else:
        key.consecutive_failures += 1
        key.last_error = f"{kind}: {message}"[:500]
        if kind == "auth":
            key.cooldown_until = datetime.now(UTC) + timedelta(hours=6)
    ctx.db.add(
        UsageCost(
            provider=key.provider,
            api_key_id=key.id,
            capability="test",
            operation="test_key",
            success=ok,
            latency_ms=ms,
            error=None if ok else key.last_error,
        )
    )
    ctx.db.commit()
    return {"ok": ok, "status": kind, "message": message, "latency_ms": ms, "health": key_health(key)}


# ---------------- fallback order ----------------
@router.get("/order")
def get_order(ctx: TenantContext = CanView) -> dict:
    rows = ctx.db.execute(select(ProviderSetting).order_by(ProviderSetting.position)).scalars().all()
    out: dict[str, list[dict]] = {c: [] for c in CAPABILITIES}
    for r in rows:
        if r.capability in out:
            out[r.capability].append({"provider": r.provider, "enabled": r.enabled, "position": r.position})
    # Providers that support a capability but are not in the list yet appear disabled at the end.
    for cap in CAPABILITIES:
        present = {x["provider"] for x in out[cap]}
        for p in PROVIDERS.values():
            if cap in p.capabilities and p.key not in present:
                out[cap].append({"provider": p.key, "enabled": False, "position": len(out[cap])})
    return out


@router.put("/order/{capability}")
def set_order(capability: str, body: OrderIn, ctx: TenantContext = CanAdmin) -> dict:
    if capability not in CAPABILITIES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    seen: set[str] = set()
    for item in body.providers:
        info = PROVIDERS.get(item.provider)
        if info is None or capability not in info.capabilities or item.provider in seen:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_provider_order")
        seen.add(item.provider)
    existing = {
        r.provider: r
        for r in ctx.db.execute(
            select(ProviderSetting).where(ProviderSetting.capability == capability)
        ).scalars()
    }
    for pos, item in enumerate(body.providers):
        row = existing.pop(item.provider, None) or ProviderSetting(
            capability=capability, provider=item.provider
        )
        row.position, row.enabled = pos, item.enabled
        ctx.db.add(row)
    for leftover in existing.values():
        ctx.db.delete(leftover)
    audit(
        ctx.db,
        ctx,
        "provider_order.updated",
        "provider_settings",
        capability,
        order=[i.provider for i in body.providers if i.enabled],
    )
    ctx.db.commit()
    return get_order(ctx)


# ---------------- usage / cost meter ----------------
@router.get("/usage")
def usage(ctx: TenantContext = CanView, days: int = Query(30, ge=1, le=365)) -> dict:
    since = datetime.now(UTC) - timedelta(days=days)
    rows = ctx.db.execute(
        select(
            UsageCost.provider,
            func.count(),
            func.count().filter(UsageCost.success.is_(False)),
            func.coalesce(func.sum(UsageCost.cost_usd), 0),
            func.coalesce(func.avg(UsageCost.latency_ms), 0),
        )
        .where(UsageCost.created_at >= since, UsageCost.capability != "test")
        .group_by(UsageCost.provider)
    ).all()
    items = [
        {"provider": p, "calls": c, "failures": f, "cost_usd": float(cost), "avg_latency_ms": int(lat)}
        for p, c, f, cost, lat in rows
    ]
    return {
        "days": days,
        "items": sorted(items, key=lambda x: -x["calls"]),
        "total_calls": sum(i["calls"] for i in items),
        "total_cost_usd": round(sum(i["cost_usd"] for i in items), 6),
    }


# ---------------- email (SMTP): send a real test email ----------------
class SmtpTestIn(BaseModel):
    key_id: uuid.UUID | None = None  # test a saved key (its password unless a new one is typed)
    password: str | None = Field(default=None, max_length=500)
    config: dict[str, str] = Field(default_factory=dict)
    to: EmailStr | None = None  # default: the person pressing the button


_TEST_MAIL = {
    "ar": ("رسالة تجربة من {brand}", "وصلت! بريد {company} جاهز للإرسال من {brand}."),
    "en": ("Test email from {brand}", "It works! {company} email is ready to send from {brand}."),
}


@router.post("/smtp/test")
def smtp_test(body: SmtpTestIn, ctx: TenantContext = CanAdmin) -> dict:
    """Connect, log in and send one short email, so the owner knows the settings really work."""
    from app.messaging import channels as ch

    key = _get_key(ctx, body.key_id) if body.key_id else None
    if key is not None and key.provider != "smtp":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_smtp")
    config = {**((key.config or {}) if key else {}), **_config_for("smtp", body.config)}
    config = {k: v for k, v in config.items() if v}
    if not config.get("from_address") and "@" in config.get("username", ""):
        config["from_address"] = config["username"]
    password = app_password(body.password) if body.password else (decrypt(key.encrypted_key) if key else "")
    if not password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "smtp_password_missing")
    to = str(body.to or ctx.user.email)
    lang = "ar" if (ctx.org.locale or "ar") == "ar" else "en"
    subject, text = _TEST_MAIL[lang]
    values = {"brand": get_settings().brand_name, "company": ctx.org.name}
    try:
        res = ch.send_test_email(password, config, to, subject.format(**values), text.format(**values))
    except ProviderError as err:
        code = str(err) if str(err).startswith("smtp_") else "smtp_error"
        if key is not None:
            key.last_checked_at = datetime.now(UTC)
            key.last_error = f"{err.kind}: {code}"
            ctx.db.commit()
        return {"ok": False, "code": code, "to": to}
    if key is not None:
        key.last_checked_at = datetime.now(UTC)
        key.consecutive_failures, key.cooldown_until, key.last_error = 0, None, None
    audit(ctx.db, ctx, "smtp.test_sent", "api_key", key.id if key else None)
    ctx.db.commit()
    return {"ok": True, "to": to, "from": res.from_addr}
