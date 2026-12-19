"""Billing workflows: start a trial, open a checkout, apply a verified payment webhook, sweep expiries.

Payment model (works the same with Moyasar, Tap and Stripe): each billing period is one invoice paid on
the provider's hosted page. A verified "paid" webhook activates the plan for that invoice's period.
Renewal invoices are created by `create_renewal_invoices` (run daily from the CLI/jobs).
"""

import calendar
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.mailer import Mail, render, send_safely
from app.models import (
    Invoice,
    InvoiceStatus,
    Org,
    PaymentEvent,
    Plan,
    Role,
    Subscription,
    SubStatus,
    User,
)

from .limits import effective_status
from .plans import get_plan
from .providers import CheckoutRequest, ProviderError, WebhookEvent, get_provider


class BillingError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def now_utc() -> datetime:
    return datetime.now(UTC)


def add_interval(start: datetime, interval: str) -> datetime:
    months = 12 if interval == "year" else 1
    m = start.month - 1 + months
    year, month = start.year + m // 12, m % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def price_for(plan: Plan, interval: str) -> int | None:
    return plan.price_yearly if interval == "year" else plan.price_monthly


def vat_for(subtotal: int) -> int:
    return (subtotal * get_settings().vat_percent + 50) // 100  # rounded half up, in halalas


def start_trial(db: Session, org: Org) -> Subscription:
    s = get_settings()
    plan = get_plan(db, s.signup_plan)
    if plan is None:
        raise BillingError("signup_plan_missing")
    now = now_utc()
    sub = Subscription(
        org_id=org.id,
        plan_id=plan.id,
        status=SubStatus.trialing.value,
        trial_ends_at=now + timedelta(days=plan.trial_days or 14),
        current_period_start=now,
        current_period_end=None,
        limit_overrides={},
    )
    db.add(sub)
    db.flush()
    return sub


def _invoice_number() -> str:
    s = get_settings()
    return f"{s.invoice_prefix}-{now_utc():%Y%m}-{secrets.token_hex(3).upper()}"


def open_checkout(db: Session, *, org: Org, user: User, plan: Plan, interval: str, locale: str) -> Invoice:
    """Create an open invoice for one period of `plan` and a hosted checkout at the provider."""
    s = get_settings()
    if interval not in {"month", "year"}:
        raise BillingError("invalid_interval")
    price = price_for(plan, interval)
    if not plan.is_active or not plan.is_public or price is None or price <= 0:
        raise BillingError("plan_not_purchasable")
    provider = get_provider()
    sub = db.execute(select(Subscription).where(Subscription.org_id == org.id)).scalar_one_or_none()
    now = now_utc()
    # Paying again while a paid period is running extends it from its end (no lost days).
    start = now
    if sub and effective_status(sub) == SubStatus.active.value and sub.current_period_end:
        start = max(now, sub.current_period_end)
    vat = vat_for(price)
    inv = Invoice(
        org_id=org.id,
        number=_invoice_number(),
        plan_id=plan.id,
        interval=interval,
        status=InvoiceStatus.open.value,
        currency=plan.currency or s.billing_currency,
        subtotal=price,
        vat=vat,
        total=price + vat,
        description=f"{s.brand_name} {plan.name_en} ({interval})",
        provider=provider.name,
        period_start=start,
        period_end=add_interval(start, interval),
    )
    db.add(inv)
    db.flush()
    base = s.app_url.rstrip("/")
    result = provider.create_checkout(
        CheckoutRequest(
            invoice_id=str(inv.id),
            invoice_number=inv.number,
            amount=inv.total,
            currency=inv.currency,
            description=inv.description,
            customer_email=user.email,
            customer_name=user.full_name or org.name,
            success_url=f"{base}/{locale}/billing?checkout=success&invoice={inv.id}",
            cancel_url=f"{base}/{locale}/billing?checkout=cancel&invoice={inv.id}",
            webhook_url=f"{base}/api/billing/webhooks/{provider.name}",
        )
    )
    inv.provider_ref = result.provider_ref
    inv.checkout_url = result.url
    db.flush()
    return inv


def _find_invoice(db: Session, provider: str, event: WebhookEvent) -> Invoice | None:
    inv = None
    if event.invoice_id:
        try:
            inv = db.get(Invoice, uuid.UUID(str(event.invoice_id)))
        except ValueError:
            inv = None
    if inv is None and event.provider_ref:
        inv = db.execute(
            select(Invoice).where(Invoice.provider == provider, Invoice.provider_ref == event.provider_ref)
        ).scalar_one_or_none()
    if inv is not None and inv.provider != provider:
        return None  # a Stripe event can never settle a Moyasar invoice
    return inv


def apply_event(db: Session, provider: str, event: WebhookEvent) -> str:
    """Apply a *verified* webhook. Must run on an UNSCOPED session (the event names the org).

    Returns the outcome: paid | failed | ignored | duplicate | unknown_invoice | mismatch | already_paid.
    """
    record = PaymentEvent(provider=provider, event_id=event.event_id, type=event.type, payload=event.raw)
    db.add(record)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return "duplicate"

    inv = _find_invoice(db, provider, event)
    outcome = event.outcome
    if inv is None:
        outcome = "unknown_invoice" if outcome != "ignored" else "ignored"
    else:
        record.org_id, record.invoice_id = inv.org_id, inv.id
        if outcome == "paid":
            if inv.status == InvoiceStatus.paid.value:
                outcome = "already_paid"
            elif (
                event.amount is None
                or int(event.amount) != inv.total
                or (event.currency and event.currency.upper() != inv.currency.upper())
            ):
                outcome = "mismatch"  # never activate a plan for the wrong amount
                inv.failure_reason = "amount_mismatch"
            else:
                _mark_paid(db, inv)
        elif outcome == "failed" and inv.status == InvoiceStatus.open.value:
            inv.status = InvoiceStatus.failed.value
            inv.failure_reason = (event.reason or "payment_failed")[:300]
    record.outcome = outcome
    db.flush()
    return outcome


def _mark_paid(db: Session, inv: Invoice) -> None:
    now = now_utc()
    inv.status = InvoiceStatus.paid.value
    inv.paid_at = now
    inv.failure_reason = None
    sub = db.execute(select(Subscription).where(Subscription.org_id == inv.org_id)).scalar_one_or_none()
    if sub is None:
        sub = Subscription(org_id=inv.org_id, plan_id=inv.plan_id, limit_overrides={})
        db.add(sub)
    paid_until = sub.current_period_end if effective_status(sub, now) == SubStatus.active.value else None
    sub.plan_id = inv.plan_id or sub.plan_id
    sub.interval = inv.interval
    sub.status = SubStatus.active.value
    sub.trial_ends_at = None
    sub.cancel_at_period_end = False
    sub.provider = inv.provider
    start = inv.period_start or now
    if paid_until and paid_until > now:
        # A paid period is running. A prepaid next period extends it; a payment for a period that is
        # already paid (an older payment link) also extends it, so paid days are never lost.
        sub.current_period_end = (
            inv.period_end
            if start >= paid_until and inv.period_end
            else add_interval(paid_until, inv.interval)
        )
    else:
        sub.current_period_start = start
        sub.current_period_end = inv.period_end or add_interval(start, inv.interval)
    # One invoice per period: other unpaid invoices for days that are now paid are voided.
    for other in db.execute(
        select(Invoice).where(
            Invoice.org_id == inv.org_id,
            Invoice.id != inv.id,
            Invoice.status == InvoiceStatus.open.value,
            Invoice.period_start < sub.current_period_end,
        )
    ).scalars():
        other.status = InvoiceStatus.void.value
        other.failure_reason = "superseded"


def sweep(db: Session) -> dict[str, int]:
    """Persist time-based status changes (trial ended, period ended). Safe to run often."""
    changed = {"expired": 0, "past_due": 0, "canceled": 0}
    for sub in db.execute(select(Subscription)).scalars():
        status = effective_status(sub)
        if status != sub.status and status in changed:
            sub.status = status
            changed[status] += 1
    db.flush()
    return changed


def _org_owner(db: Session, org_id) -> User | None:
    return (
        db.execute(
            select(User)
            .where(User.org_id == org_id, User.role == Role.owner.value, User.is_active.is_(True))
            .order_by(User.created_at)
        )
        .scalars()
        .first()
    )


def create_renewal_invoices(db: Session, now: datetime | None = None, days_before: int | None = None) -> dict:
    """Open ONE invoice for the next period of every paid subscription that ends soon, and email the
    owner the hosted payment link. Run daily (``python -m app.cli billing-renew``); safe to run often.

    Skipped: trials, canceled-at-period-end, ended periods (they are past_due; the owner pays from the
    billing screen), "contact sales" / zero-price plans, and periods that already have an open or paid
    invoice (that also covers an owner who paid ahead from the billing screen). A failed invoice does not
    block a new one, so the next run sends a fresh link. Must run on an UNSCOPED session.
    """
    s = get_settings()
    now = now or now_utc()
    horizon = now + timedelta(days=s.renewal_days_before if days_before is None else days_before)
    counts = {"created": 0, "skipped": 0, "failed": 0}
    subs = db.execute(
        select(Subscription).where(
            Subscription.status == SubStatus.active.value,
            Subscription.cancel_at_period_end.is_(False),
            Subscription.current_period_end.is_not(None),
            Subscription.current_period_end > now,
            Subscription.current_period_end <= horizon,
        )
    ).scalars()
    provider = None
    for sub in list(subs):
        end = sub.current_period_end
        already = db.execute(
            select(Invoice.id).where(
                Invoice.org_id == sub.org_id,
                Invoice.status.in_([InvoiceStatus.open.value, InvoiceStatus.paid.value]),
                Invoice.period_start >= end - timedelta(minutes=1),
            )
        ).first()
        plan = db.get(Plan, sub.plan_id)
        price = price_for(plan, sub.interval) if plan else None
        org = db.get(Org, sub.org_id)
        owner = _org_owner(db, sub.org_id)
        if (
            already
            or plan is None
            or not plan.is_active
            or not price
            or price <= 0
            or org is None
            or owner is None
        ):
            counts["skipped"] += 1
            continue
        provider = provider or get_provider()
        vat = vat_for(price)
        nested = db.begin_nested()
        try:
            inv = Invoice(
                org_id=org.id,
                number=_invoice_number(),
                plan_id=plan.id,
                interval=sub.interval,
                status=InvoiceStatus.open.value,
                currency=plan.currency or s.billing_currency,
                subtotal=price,
                vat=vat,
                total=price + vat,
                description=f"{s.brand_name} {plan.name_en} ({sub.interval}, renewal)",
                provider=provider.name,
                period_start=end,
                period_end=add_interval(end, sub.interval),
            )
            db.add(inv)
            db.flush()
            locale = "ar" if (owner.locale or org.locale) == "ar" else "en"
            base = s.app_url.rstrip("/")
            result = provider.create_checkout(
                CheckoutRequest(
                    invoice_id=str(inv.id),
                    invoice_number=inv.number,
                    amount=inv.total,
                    currency=inv.currency,
                    description=inv.description,
                    customer_email=owner.email,
                    customer_name=owner.full_name or org.name,
                    success_url=f"{base}/{locale}/billing?checkout=success&invoice={inv.id}",
                    cancel_url=f"{base}/{locale}/billing?checkout=cancel&invoice={inv.id}",
                    webhook_url=f"{base}/api/billing/webhooks/{provider.name}",
                )
            )
            inv.provider_ref = result.provider_ref
            inv.checkout_url = result.url
            db.flush()
            nested.commit()
        except ProviderError:
            nested.rollback()
            counts["failed"] += 1
            continue
        subject, text, html = render(
            "renewal",
            locale,
            result.url,
            name=owner.full_name or owner.email,
            plan=plan.name_ar if locale == "ar" else plan.name_en,
            date=f"{end:%Y-%m-%d}",
            amount=f"{inv.total / 100:,.2f}",
        )
        send_safely(Mail(to=owner.email, subject=subject, text=text, html=html, meta={"kind": "renewal"}))
        counts["created"] += 1
    db.flush()
    return counts
