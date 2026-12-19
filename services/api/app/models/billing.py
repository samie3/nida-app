"""Plans, subscriptions, invoices, usage, payment webhooks, sign-up tokens and demo requests.

Tenant-owned rows (subscriptions, invoices, usage_records, email_tokens) inherit `OrgScoped`, so the
automatic tenant guard in `app/tenancy.py` isolates them like every other org table.

Platform-wide rows (plans, payment_events, demo_requests) have no `org_id` on purpose: only the
platform owner console and the signed webhook handler read them, through explicitly unscoped sessions.
Money is stored as integer halalas (1 SAR = 100 halalas) to avoid rounding errors.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin


class SubStatus(StrEnum):
    trialing = "trialing"
    active = "active"
    past_due = "past_due"  # period ended without a successful payment
    canceled = "canceled"
    expired = "expired"  # trial ended without upgrading


class InvoiceStatus(StrEnum):
    open = "open"  # waiting for payment at the provider
    paid = "paid"
    failed = "failed"
    void = "void"


class Metric(StrEnum):
    minutes = "minutes"  # AI call minutes per billing month
    lines = "lines"  # phone lines / SIMs connected at the same time
    seats = "seats"  # active team logins


class Plan(IdMixin, TimestampMixin, Base):
    """A price list entry. Platform-wide (not tenant data); edited in the owner console."""

    __tablename__ = "plans"
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name_ar: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120))
    description_ar: Mapped[str] = mapped_column(Text, default="")
    description_en: Mapped[str] = mapped_column(Text, default="")
    # Prices in halalas, excluding VAT. None = "contact sales".
    price_monthly: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    price_yearly: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="SAR")
    # Limits. None = unlimited.
    minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lines: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    features: Mapped[list] = mapped_column(JSON, default=list)  # feature keys shown on the pricing page
    trial_days: Mapped[int] = mapped_column(Integer, default=0)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class Subscription(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "subscriptions"
    __table_args__ = (UniqueConstraint("org_id", name="uq_subscriptions_org"),)
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("plans.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16), default=SubStatus.trialing.value)
    interval: Mapped[str] = mapped_column(String(8), default="month")  # month | year
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)
    provider: Mapped[str | None] = mapped_column(String(16), nullable=True)
    provider_customer_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Per-org exceptions set by the platform owner, e.g. {"minutes": 5000}. null value = unlimited.
    limit_overrides: Mapped[dict] = mapped_column(JSON, default=dict)


class Invoice(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "invoices"
    number: Mapped[str] = mapped_column(String(40), unique=True)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("plans.id", ondelete="SET NULL"), nullable=True
    )
    interval: Mapped[str] = mapped_column(String(8), default="month")
    status: Mapped[str] = mapped_column(String(16), default=InvoiceStatus.open.value)
    currency: Mapped[str] = mapped_column(String(3), default="SAR")
    subtotal: Mapped[int] = mapped_column(BigInteger, default=0)  # halalas, before VAT
    vat: Mapped[int] = mapped_column(BigInteger, default=0)
    total: Mapped[int] = mapped_column(BigInteger, default=0)
    description: Mapped[str] = mapped_column(String(300), default="")
    provider: Mapped[str] = mapped_column(String(16), default="")
    provider_ref: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    checkout_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)


class UsageRecord(IdMixin, TimestampMixin, OrgScoped, Base):
    """Metered usage (minutes today; messages later). One row per call/event."""

    __tablename__ = "usage_records"
    metric: Mapped[str] = mapped_column(String(24), index=True)
    quantity: Mapped[int] = mapped_column(Integer)  # minutes are rounded up per call
    period: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM in the platform timezone
    source: Mapped[str] = mapped_column(String(40), default="")
    ref: Mapped[str | None] = mapped_column(String(120), nullable=True)


class EmailToken(IdMixin, TimestampMixin, OrgScoped, Base):
    """One-time tokens sent by email (verification). Only the SHA-256 hash is stored."""

    __tablename__ = "email_tokens"
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(24), default="verify_email")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PaymentEvent(IdMixin, TimestampMixin, Base):
    """Every verified webhook we received (idempotency + audit). Platform-wide."""

    __tablename__ = "payment_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_payment_events_provider_event"),)
    provider: Mapped[str] = mapped_column(String(16))
    event_id: Mapped[str] = mapped_column(String(160))
    type: Mapped[str] = mapped_column(String(80), default="")
    org_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("orgs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True
    )
    outcome: Mapped[str] = mapped_column(String(32), default="")  # paid | failed | ignored | mismatch
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


class DemoRequest(IdMixin, TimestampMixin, Base):
    """Contact / demo form on the public landing page. Platform-wide (seen in the owner console)."""

    __tablename__ = "demo_requests"
    name: Mapped[str] = mapped_column(String(200))
    company: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str] = mapped_column(String(320), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    sector: Mapped[str] = mapped_column(String(64), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    locale: Mapped[str] = mapped_column(String(8), default="ar")
    status: Mapped[str] = mapped_column(String(16), default="new")  # new | contacted | closed
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
