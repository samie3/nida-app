"""Phase 2: phone lines (SIM Box), campaigns, calls, callbacks and per-org call rules."""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin

# Call states that occupy a line (a new call cannot start on it).
ACTIVE_CALL_STATUSES = ("queued", "dialing", "ringing", "in_progress")


class ComplianceSettings(IdMixin, TimestampMixin, OrgScoped, Base):
    """One row per org: allowed hours, prayer pause, recording and the Stop All switch."""

    __tablename__ = "compliance_settings"
    __table_args__ = (UniqueConstraint("org_id", name="uq_compliance_settings_org"),)
    allowed_start: Mapped[str] = mapped_column(String(5), default="09:00")  # local time HH:MM
    allowed_end: Mapped[str] = mapped_column(String(5), default="22:00")
    # 0 = Monday ... 6 = Sunday (Python weekday()).
    allowed_days: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5, 6])
    prayer_city: Mapped[str] = mapped_column(String(40), default="jeddah")
    latitude: Mapped[float] = mapped_column(Float, default=21.5433)
    longitude: Mapped[float] = mapped_column(Float, default=39.1728)
    pause_before_min: Mapped[int] = mapped_column(Integer, default=5)
    pause_after_min: Mapped[int] = mapped_column(Integer, default=25)
    jumuah_before_min: Mapped[int] = mapped_column(Integer, default=45)
    jumuah_after_min: Mapped[int] = mapped_column(Integer, default=60)
    ramadan_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    recording_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    recording_retention_days: Mapped[int] = mapped_column(Integer, default=90)
    # Recordings are one mixed track (both voices, any speaker). Stereo keeps the customer on the left
    # and the AI on the right, for reviewing who said what.
    recording_stereo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # 5.12 Sensitive mode (clinics, hospitals): stricter retention, no transcript text in summaries or
    # notifications, recording off by default, masked phone/e-mail for non-admins (app/privacy.py).
    sensitive_mode: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sensitive_retention_days: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    # Stop All: while true nothing dials and inbound calls are not answered by the AI.
    calls_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_by: Mapped[str | None] = mapped_column(String(320), nullable=True)


class SimLine(IdMixin, TimestampMixin, OrgScoped, Base):
    """One modem + SIM in a SIM Box (chan_quectel device such as `quectel0`)."""

    __tablename__ = "sim_lines"
    # A SIM Box name + device is unique across the platform so inbound calls find their org.
    __table_args__ = (UniqueConstraint("box", "device", name="uq_sim_lines_box_device"),)
    name: Mapped[str] = mapped_column(String(120))
    box: Mapped[str] = mapped_column(String(64), default="main")
    device: Mapped[str] = mapped_column(String(64))  # chan_quectel section name, e.g. quectel0
    phone_number: Mapped[str] = mapped_column(String(32), default="")
    operator: Mapped[str] = mapped_column(String(64), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    direction: Mapped[str] = mapped_column(String(16), default="both")  # both | outbound | inbound
    # online | offline | busy | error | unknown (reported by the SIM Box health reporter)
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    signal: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0-100 %
    volte: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    daily_cap: Mapped[int] = mapped_column(Integer, default=40)
    rest_seconds: Mapped[int] = mapped_column(Integer, default=90)  # gap between two calls
    inbound_agent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 3.9 SIM reputation: while `rested_until` is in the future the dialer skips this line.
    rested_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rest_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)  # low_answer_rate | manual
    # Answer rate (%) that triggered the last rest; calls ended before `reputation_since` no longer count.
    rest_answer_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reputation_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Campaign(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "campaigns"
    name: Mapped[str] = mapped_column(String(200))
    # draft | running | paused | completed | stopped
    status: Mapped[str] = mapped_column(String(16), default="draft")
    # promo needs provable consent; service / reminder are existing-customer calls.
    purpose: Mapped[str] = mapped_column(String(16), default="promo")
    # Agent Studio agent (step 1.5). Deleting the agent leaves the campaign without one.
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    reason: Mapped[str] = mapped_column(Text, default="")  # said at the start of every call
    tag_ids: Mapped[list] = mapped_column(JSON, default=list)
    line_ids: Mapped[list] = mapped_column(JSON, default=list)  # empty = any line
    days: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5, 6])
    window_start: Mapped[str] = mapped_column(String(5), default="10:00")
    window_end: Mapped[str] = mapped_column(String(5), default="20:00")
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    max_concurrent: Mapped[int] = mapped_column(Integer, default=1)
    daily_limit: Mapped[int] = mapped_column(Integer, default=50)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    retry_minutes: Mapped[int] = mapped_column(Integer, default=120)
    no_answer_action: Mapped[str] = mapped_column(String(16), default="retry")  # retry | skip
    voicemail_action: Mapped[str] = mapped_column(String(16), default="retry")  # retry | hangup | message
    # 1.8 the short message left on voicemail (voicemail_action = message). Empty = a default line
    # built from the company name and the call reason (compliance: who is calling and why).
    voicemail_message: Mapped[str] = mapped_column(Text, default="", server_default="")
    paused_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CampaignLead(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "campaign_leads"
    __table_args__ = (
        UniqueConstraint("campaign_id", "contact_id", name="uq_campaign_leads_pair"),
        Index("ix_campaign_leads_due", "campaign_id", "status", "next_attempt_at"),
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("campaigns.id", ondelete="CASCADE"))
    contact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    # pending | calling | done | failed | blocked | callback | canceled
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_call_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    block_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Call(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "calls"
    __table_args__ = (Index("ix_calls_org_status", "org_id", "status"),)
    direction: Mapped[str] = mapped_column(String(8), default="out")  # out | in
    # queued | dialing | ringing | in_progress | completed | no_answer | busy | voicemail | failed | canceled
    status: Mapped[str] = mapped_column(String(16), default="queued")
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True, index=True
    )
    campaign_lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("campaign_leads.id", ondelete="SET NULL"), nullable=True
    )
    callback_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    line_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("sim_lines.id", ondelete="SET NULL"), nullable=True, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    remote_number: Mapped[str] = mapped_column(String(32), default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    end_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    hangup_by: Mapped[str | None] = mapped_column(String(16), nullable=True)  # ai | customer | system
    transferred_to: Mapped[str | None] = mapped_column(String(200), nullable=True)
    recording_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recording_bytes: Mapped[int] = mapped_column(Integer, default=0)
    transcript: Mapped[list] = mapped_column(JSON, default=list)  # [{"role": "agent|customer", "text": ...}]
    summary: Mapped[str] = mapped_column(Text, default="")
    # interested | not_interested | callback | meeting | opt_out | wrong_number | voicemail | other
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sentiment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    next_step: Mapped[str] = mapped_column(Text, default="")
    ai_status: Mapped[str] = mapped_column(String(16), default="none")  # none | pending | done | failed
    ai_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    flags: Mapped[dict] = mapped_column(JSON, default=dict)  # compliance flags given to the agent


class Callback(IdMixin, TimestampMixin, OrgScoped, Base):
    """A promised call back ("call me tomorrow"). The dialer places it when it is due."""

    __tablename__ = "callbacks"
    __table_args__ = (Index("ix_callbacks_due", "org_id", "status", "due_at"),)
    contact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    call_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True
    )
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    requested_text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | calling | done | canceled
    source: Mapped[str] = mapped_column(String(16), default="ai")  # ai | manual | missed_call
    note: Mapped[str] = mapped_column(Text, default="")
