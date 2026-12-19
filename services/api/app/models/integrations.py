"""Provider keys (encrypted), fallback order and usage/cost records."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin


class ApiKey(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "api_keys"
    provider: Mapped[str] = mapped_column(String(32), index=True)
    label: Mapped[str] = mapped_column(String(120), default="")
    encrypted_key: Mapped[str] = mapped_column(Text)  # Fernet token, never the raw key
    # Non-secret provider settings, e.g. {"region": "uaenorth"} for Azure or {"group_id": "..."} for MiniMax.
    config: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    key_hint: Mapped[str] = mapped_column(String(16), default="")  # e.g. "…a1b2"
    priority: Mapped[int] = mapped_column(Integer, default=0)  # lower = tried first
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProviderSetting(IdMixin, TimestampMixin, OrgScoped, Base):
    """Per-org fallback order for each capability (llm, tts, stt, realtime)."""

    __tablename__ = "provider_settings"
    __table_args__ = (
        UniqueConstraint("org_id", "capability", "provider", name="uq_provider_settings_triple"),
    )
    capability: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(32))
    position: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class UsageCost(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "usage_costs"
    provider: Mapped[str] = mapped_column(String(32), index=True)
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("api_keys.id", ondelete="SET NULL"), nullable=True
    )
    capability: Mapped[str] = mapped_column(String(16), default="")
    operation: Mapped[str] = mapped_column(String(64), default="")
    units: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=0)
    unit_type: Mapped[str] = mapped_column(String(16), default="")  # tokens | chars | seconds | requests
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
