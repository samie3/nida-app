"""Phase 4 "smart upgrades": per-org smart settings, A/B tests, reactivation rules, pre-call research,
sparring, self-coaching, shadow suggestions and per-call metrics (first-reply latency + cost).

Every table is tenant-owned (`OrgScoped`), so the automatic tenancy guard filters and protects it.
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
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


class SmartSettings(IdMixin, TimestampMixin, OrgScoped, Base):
    """One row per org: every Phase 4 switch, editable on the Smart upgrades screen."""

    __tablename__ = "smart_settings"
    __table_args__ = (UniqueConstraint("org_id", name="uq_smart_settings_org"),)
    # 4.6 best time to call
    best_time_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    best_time_min_samples: Mapped[int] = mapped_column(Integer, default=20)  # org-wide calls before learning
    best_time_max_defer_hours: Mapped[int] = mapped_column(Integer, default=48)
    # 10.4 referral ask (off until the owner writes the line he likes)
    referral_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    referral_text_ar: Mapped[str] = mapped_column(Text, default="")
    referral_text_en: Mapped[str] = mapped_column(Text, default="")
    # 6.7 Hijri dates on calls
    hijri_dates: Mapped[bool] = mapped_column(Boolean, default=True)
    # 6.5 pre-call research (PDPL: off by default, public business info only)
    enrichment_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    enrichment_providers: Mapped[list] = mapped_column(JSON, default=lambda: ["company", "website"])
    enrichment_retention_days: Mapped[int] = mapped_column(Integer, default=180)
    # 10.3 shadow mode
    shadow_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # 10.5 voice per lead: [{"field": "gender|dialect|city|language|tag", "equals": "...", "voice_id": "..."}]
    voice_rules: Mapped[list] = mapped_column(JSON, default=list)
    # 1.7 dialect mirror voices: {"najdi": voice_id, "hijazi": ..., "gulf": ..., "egyptian": ...}
    dialect_voices: Mapped[dict] = mapped_column(JSON, default=dict)
    # 10.1 / 10.2 schedules
    nightly_sparring: Mapped[bool] = mapped_column(Boolean, default=False)
    weekly_coaching: Mapped[bool] = mapped_column(Boolean, default=True)
    # 9.5 cost meter
    telecom_sar_per_minute: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("0"))
    usd_to_sar: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("3.75"))
    # 1.15 latency target
    latency_target_ms: Mapped[int] = mapped_column(Integer, default=1200)
    last_sparring_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_coaching_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AbTest(IdMixin, TimestampMixin, OrgScoped, Base):
    """4.7: two agents (or two versions of one agent) share a campaign; the better one can win."""

    __tablename__ = "ab_tests"
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("campaigns.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | stopped | decided
    # [{"key": "A", "agent_id": "...", "version": int | None, "label": "..."}, {"key": "B", ...}]
    variants: Mapped[list] = mapped_column(JSON, default=list)
    goal_outcomes: Mapped[list] = mapped_column(JSON, default=lambda: ["meeting", "interested"])
    auto_winner: Mapped[bool] = mapped_column(Boolean, default=True)
    apply_winner: Mapped[bool] = mapped_column(Boolean, default=True)  # winner becomes the campaign agent
    min_per_variant: Mapped[int] = mapped_column(Integer, default=30)
    confidence: Mapped[float] = mapped_column(Float, default=0.95)
    winner: Mapped[str | None] = mapped_column(String(8), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(16), nullable=True)  # auto | user


class AbAssignment(IdMixin, TimestampMixin, OrgScoped, Base):
    """Which variant a lead got. Sticky: every attempt to the same lead uses the same variant."""

    __tablename__ = "ab_assignments"
    __table_args__ = (UniqueConstraint("test_id", "contact_id", name="uq_ab_assignments_pair"),)
    test_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("ab_tests.id", ondelete="CASCADE"), index=True
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("contacts.id", ondelete="CASCADE"))
    variant: Mapped[str] = mapped_column(String(8))
    last_call_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)


class ReactivationRule(IdMixin, TimestampMixin, OrgScoped, Base):
    """4.8: old clients not contacted for N days join a rolling campaign daily (consent applies)."""

    __tablename__ = "reactivation_rules"
    name: Mapped[str] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    every_days: Mapped[int] = mapped_column(Integer, default=90)
    stage_ids: Mapped[list] = mapped_column(JSON, default=list)  # empty = any stage
    tag_ids: Mapped[list] = mapped_column(JSON, default=list)  # empty = any tag
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(16), default="promo")  # promo needs proven consent
    reason: Mapped[str] = mapped_column(Text, default="")
    max_per_run: Mapped[int] = mapped_column(Integer, default=200)
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True
    )
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_stats: Mapped[dict] = mapped_column(JSON, default=dict)


class ContactResearch(IdMixin, TimestampMixin, OrgScoped, Base):
    """6.5: public business info found before a call. Only a short summary is kept (PDPL minimisation)."""

    __tablename__ = "contact_research"
    contact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | done | skipped | failed
    summary: Mapped[str] = mapped_column(Text, default="")
    hooks: Mapped[list] = mapped_column(JSON, default=list)
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # {"company", "category", "size_hint", "website"}
    sources: Mapped[list] = mapped_column(JSON, default=list)  # [{"provider", "url", "fetched_at"}]
    skip_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SparringSession(IdMixin, TimestampMixin, OrgScoped, Base):
    """10.1: a practice call. The AI plays a customer; it scores either an AI agent (auto) or a human."""

    __tablename__ = "sparring_sessions"
    mode: Mapped[str] = mapped_column(String(16), default="auto")  # auto | human
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True
    )
    agent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    persona_key: Mapped[str] = mapped_column(String(64), default="")
    persona: Mapped[dict] = mapped_column(JSON, default=dict)
    language: Mapped[str] = mapped_column(String(8), default="ar")
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | scored | failed
    transcript: Mapped[list] = mapped_column(JSON, default=list)  # [{"role": "customer|agent", "text"}]
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scores: Mapped[dict] = mapped_column(JSON, default=dict)
    feedback: Mapped[dict] = mapped_column(JSON, default=dict)  # {"summary", "strengths", "improvements"}
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="user")  # user | nightly
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class CoachingReport(IdMixin, TimestampMixin, OrgScoped, Base):
    """10.2: weekly self-coaching. Suggestions only change an agent when the owner accepts them."""

    __tablename__ = "coaching_reports"
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="ready")  # ready | failed
    mode: Mapped[str] = mapped_column(String(16), default="ai")  # ai | basic (no AI key)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    lost_reasons: Mapped[list] = mapped_column(JSON, default=list)
    # [{"id", "kind": "objection|instruction", "objection", "answer", "text", "reason",
    #   "status": "pending|accepted|dismissed", "applied_version"}]
    suggestions: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(16), default="weekly")  # weekly | user


class ShadowSuggestion(IdMixin, TimestampMixin, OrgScoped, Base):
    """10.3: what the AI would have said while a human was talking. Logged only, never spoken."""

    __tablename__ = "shadow_suggestions"
    call_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("calls.id", ondelete="CASCADE"), index=True)
    turn_index: Mapped[int] = mapped_column(Integer, default=0)
    customer_text: Mapped[str] = mapped_column(Text, default="")
    human_reply: Mapped[str] = mapped_column(Text, default="")
    suggestion: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(16), default="live")  # live | review


class CallMetric(IdMixin, TimestampMixin, OrgScoped, Base):
    """1.15 + 9.5: first-reply latency per call and what the call cost."""

    __tablename__ = "call_metrics"
    call_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("calls.id", ondelete="CASCADE"), unique=True)
    latencies_ms: Mapped[list] = mapped_column(JSON, default=list)  # one per AI reply
    first_greeting_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    p50_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    p95_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mode: Mapped[str] = mapped_column(String(16), default="")  # realtime | pipeline
    provider: Mapped[str] = mapped_column(String(32), default="")
    ai_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    cost_parts: Mapped[dict] = mapped_column(JSON, default=dict)  # {"llm": usd, "tts": usd, ...}
    dialect: Mapped[str | None] = mapped_column(String(16), nullable=True)  # dialect the AI switched to
