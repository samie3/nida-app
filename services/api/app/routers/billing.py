"""Billing for a company: plan + usage summary, checkout, invoices, cancel, and provider webhooks."""

import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.audit import audit
from app.billing import limits
from app.billing.plans import get_plan, public_plans
from app.billing.providers import InvalidSignature, ProviderError, get_provider
from app.billing.providers.fake import sign as fake_sign
from app.billing.service import BillingError, apply_event, open_checkout
from app.config import get_settings
from app.db import SessionLocal
from app.deps import CanAdmin, CanView, TenantContext, require_role
from app.models import Invoice, Plan, Role, SubStatus
from app.schemas import ORM

router = APIRouter(prefix="/billing", tags=["billing"])
CanOwner = Depends(require_role(Role.owner))  # money: owners only


class PlanOut(ORM):
    code: str
    name_ar: str
    name_en: str
    description_ar: str
    description_en: str
    price_monthly: int | None
    price_yearly: int | None
    currency: str
    minutes: int | None
    lines: int | None
    seats: int | None
    features: list
    trial_days: int
    is_featured: bool
    sort: int


class InvoiceOut(ORM):
    id: uuid.UUID
    number: str
    status: str
    interval: str
    currency: str
    subtotal: int
    vat: int
    total: int
    description: str
    provider: str
    period_start: datetime | None
    period_end: datetime | None
    paid_at: datetime | None
    created_at: datetime
    failure_reason: str | None
    checkout_url: str | None = None


class CheckoutIn(BaseModel):
    plan_code: str = Field(max_length=40)
    interval: str = Field(default="month", pattern="^(month|year)$")
    locale: str = Field(default="ar", pattern="^(ar|en)$")


class FakePayIn(BaseModel):
    invoice_id: uuid.UUID
    outcome: str = Field(default="paid", pattern="^(paid|failed)$")


def summary_for(db, org_id) -> dict:
    sub = limits.subscription_for(db, org_id)
    plan = db.get(Plan, sub.plan_id) if sub else None
    st = limits.effective_status(sub)
    now = datetime.now(UTC)
    trial_left = None
    if sub and sub.trial_ends_at and st == SubStatus.trialing.value:
        trial_left = max(0, (sub.trial_ends_at - now).days + (1 if (sub.trial_ends_at - now).seconds else 0))
    return {
        "status": st,
        "plan": PlanOut.model_validate(plan).model_dump() if plan else None,
        "interval": sub.interval if sub else None,
        "trial_ends_at": sub.trial_ends_at if sub else None,
        "trial_days_left": trial_left,
        "current_period_end": sub.current_period_end if sub else None,
        "cancel_at_period_end": sub.cancel_at_period_end if sub else False,
        "limits": limits.limits_for(db, org_id),
        "usage": limits.usage_for(db, org_id),
        "limit_overrides": (sub.limit_overrides or {}) if sub else {},
    }


@router.get("/summary")
def billing_summary(ctx: TenantContext = CanView) -> dict:
    s = get_settings()
    out = summary_for(ctx.db, ctx.org_id)
    out.update(
        provider=s.billing_provider,
        vat_percent=s.vat_percent,
        email_verified=ctx.user.email_verified_at is not None,
        sandbox=s.billing_provider == "fake" and not s.is_production,
    )
    return out


@router.get("/plans", response_model=list[PlanOut])
def billing_plans(ctx: TenantContext = CanView):
    return public_plans(ctx.db)


@router.post("/checkout")
def checkout(body: CheckoutIn, ctx: TenantContext = CanOwner) -> dict:
    if ctx.user.email_verified_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "email_not_verified")
    plan = get_plan(ctx.db, body.plan_code)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    try:
        inv = open_checkout(
            ctx.db, org=ctx.org, user=ctx.user, plan=plan, interval=body.interval, locale=body.locale
        )
    except BillingError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, exc.code) from exc
    except ProviderError as exc:
        ctx.db.rollback()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "payment_provider_unavailable") from exc
    audit(ctx.db, ctx, "billing.checkout", "invoice", inv.id, plan=plan.code, interval=body.interval)
    ctx.db.commit()
    return {"invoice_id": str(inv.id), "url": inv.checkout_url}


@router.get("/invoices", response_model=list[InvoiceOut])
def list_invoices(ctx: TenantContext = CanAdmin):
    return ctx.db.execute(select(Invoice).order_by(Invoice.created_at.desc()).limit(100)).scalars().all()


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    inv = ctx.db.get(Invoice, invoice_id)  # tenant guard: other orgs' invoices are invisible
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return inv


@router.post("/cancel")
def cancel(ctx: TenantContext = CanOwner) -> dict:
    sub = limits.subscription_for(ctx.db, ctx.org_id)
    if sub is None or limits.effective_status(sub) != SubStatus.active.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "not_active")
    sub.cancel_at_period_end = True
    audit(ctx.db, ctx, "billing.cancel", "subscription", sub.id)
    ctx.db.commit()
    return summary_for(ctx.db, ctx.org_id)


@router.post("/resume")
def resume(ctx: TenantContext = CanOwner) -> dict:
    sub = limits.subscription_for(ctx.db, ctx.org_id)
    if sub is None or limits.effective_status(sub) != SubStatus.active.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "not_active")
    sub.cancel_at_period_end = False
    audit(ctx.db, ctx, "billing.resume", "subscription", sub.id)
    ctx.db.commit()
    return summary_for(ctx.db, ctx.org_id)


def _process(provider_name: str, headers, body: bytes) -> dict:
    provider = get_provider(provider_name)
    try:
        event = provider.parse_webhook(headers, body)
    except InvalidSignature as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_signature") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "bad_payload") from exc
    with SessionLocal() as db:  # unscoped on purpose: a verified event names its own invoice/org
        outcome = apply_event(db, provider.name, event)
        db.commit()
    return {"received": True, "outcome": outcome}


@router.post("/webhooks/{provider_name}")
async def webhook(provider_name: str, request: Request) -> dict:
    """Public endpoint for payment providers. Only the configured provider is accepted, and the fake
    provider never in production. Every request must pass the provider's signature check."""
    s = get_settings()
    if provider_name != s.billing_provider or (provider_name == "fake" and s.is_production):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    body = await request.body()
    if len(body) > 256 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "too_large")
    return _process(provider_name, request.headers, body)


@router.post("/fake-pay")
def fake_pay(body: FakePayIn, ctx: TenantContext = CanOwner) -> dict:
    """Development only: pretend the customer paid on the fake checkout page.
    Goes through the same signed-webhook path a real provider uses."""
    s = get_settings()
    if s.billing_provider != "fake" or s.is_production:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    inv = ctx.db.get(Invoice, body.invoice_id)
    if inv is None or inv.provider != "fake":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    payload = {
        "id": f"evt_{uuid.uuid4().hex[:12]}",
        "type": f"payment.{body.outcome}",
        "status": body.outcome,
        "invoice_id": str(inv.id),
        "ref": inv.provider_ref,
        "amount": inv.total,
        "currency": inv.currency,
        "reason": None if body.outcome == "paid" else "card_declined",
    }
    raw = json.dumps(payload).encode()
    ctx.db.close()
    return _process("fake", {"x-fake-signature": fake_sign(raw)}, raw)
