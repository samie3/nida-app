"""Phase 3: messages (SMS / WhatsApp / email), templates, channel settings, automations, tasks,
meetings + built-in calendar settings, in-app notifications."""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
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

CHANNELS = ("sms", "whatsapp", "email")


class Message(IdMixin, TimestampMixin, OrgScoped, Base):
    """One message in or out on any channel. The inbox groups them by contact."""

    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_org_contact_created", "org_id", "contact_id", "created_at"),
        Index("ix_messages_due", "status", "scheduled_at"),
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    channel: Mapped[str] = mapped_column(String(16))  # sms | whatsapp | email
    direction: Mapped[str] = mapped_column(String(4), default="out")  # out | in
    # queued | sending | sent | delivered | read | failed | received | blocked
    status: Mapped[str] = mapped_column(String(16), default="queued")
    # promo | service | reply | internal (consent rules depend on it)
    purpose: Mapped[str] = mapped_column(String(16), default="service")
    provider: Mapped[str] = mapped_column(String(32), default="")
    to_addr: Mapped[str] = mapped_column(String(320), default="")
    from_addr: Mapped[str] = mapped_column(String(320), default="")
    subject: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    template_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    media_type: Mapped[str | None] = mapped_column(String(32), nullable=True)  # audio | image | document
    media_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_by: Mapped[str] = mapped_column(
        String(32), default="system"
    )  # user email | ai | automation | system
    automation_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    call_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # team read it
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class MessageTemplate(IdMixin, TimestampMixin, OrgScoped, Base):
    """Reusable text with {{name}}-style placeholders. WhatsApp templates also name the approved
    Meta template (needed outside the 24-hour customer-service window)."""

    __tablename__ = "message_templates"
    name: Mapped[str] = mapped_column(String(120))
    channel: Mapped[str] = mapped_column(String(16))
    language: Mapped[str] = mapped_column(String(8), default="ar")
    subject: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    purpose: Mapped[str] = mapped_column(String(16), default="service")  # promo | service
    wa_template_name: Mapped[str] = mapped_column(String(200), default="")
    wa_language: Mapped[str] = mapped_column(String(16), default="ar")
    # Ordered list of placeholders sent as WhatsApp body parameters, e.g. ["name", "date"].
    wa_params: Mapped[list] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class ChannelSettings(IdMixin, TimestampMixin, OrgScoped, Base):
    """One row per org: channel switches, WhatsApp webhook secrets, sender names, daily report."""

    __tablename__ = "channel_settings"
    __table_args__ = (UniqueConstraint("org_id", name="uq_channel_settings_org"),)
    sms_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    whatsapp_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    email_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sms_line_ids: Mapped[list] = mapped_column(JSON, default=list)  # empty = any SMS-capable line
    # WhatsApp Cloud API: inbound webhooks find the org by phone_number_id.
    whatsapp_phone_number_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    whatsapp_verify_token: Mapped[str] = mapped_column(String(120), default="")
    whatsapp_app_secret_enc: Mapped[str] = mapped_column(Text, default="")  # Fernet
    # WhatsApp linked by QR (services/wa-bridge, like WhatsApp Web): "" | connected | disconnected.
    whatsapp_qr_status: Mapped[str] = mapped_column(String(16), default="", server_default="")
    whatsapp_qr_phone: Mapped[str] = mapped_column(String(32), default="", server_default="")
    email_from_name: Mapped[str] = mapped_column(String(120), default="")
    email_reply_to: Mapped[str] = mapped_column(String(320), default="")
    auto_reply_opt_out: Mapped[bool] = mapped_column(Boolean, default=True)
    daily_report_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    daily_report_hour: Mapped[int] = mapped_column(Integer, default=21)  # org local time
    daily_report_whatsapp: Mapped[list] = mapped_column(JSON, default=list)  # E.164 numbers
    daily_report_emails: Mapped[list] = mapped_column(JSON, default=list)
    daily_report_last: Mapped[str] = mapped_column(String(10), default="")  # local date sent


class Automation(IdMixin, TimestampMixin, OrgScoped, Base):
    """A "when -> then" rule. trigger + trigger_config + conditions decide; actions run in order."""

    __tablename__ = "automations"
    name: Mapped[str] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # call_outcome | no_answer | callback_due | contact_created | tag_added | message_received
    # | meeting_booked
    trigger: Mapped[str] = mapped_column(String(32))
    trigger_config: Mapped[dict] = mapped_column(JSON, default=dict)
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    actions: Mapped[list] = mapped_column(JSON, default=list)
    respect_hours: Mapped[bool] = mapped_column(Boolean, default=True)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AutomationRun(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "automation_runs"
    __table_args__ = (
        UniqueConstraint("automation_id", "dedupe_key", name="uq_automation_runs_dedupe"),
        Index("ix_automation_runs_due", "status", "next_run_at"),
    )
    automation_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("automations.id", ondelete="CASCADE"))
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    dedupe_key: Mapped[str] = mapped_column(String(200))
    event: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="waiting")  # waiting | done | failed | canceled
    step: Mapped[int] = mapped_column(Integer, default=0)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    log: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Task(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "tasks"
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    assignee_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | done
    source: Mapped[str] = mapped_column(String(32), default="manual")  # manual | automation | ai


class Notification(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "notifications"
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )  # null = everyone in the org
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(300), default="")


class NotificationRead(IdMixin, OrgScoped, Base):
    """One row per (notification, user) once that user has seen it.

    "Read" is per person: one teammate opening the bell must not clear a company-wide notice for the others.
    """

    __tablename__ = "notification_reads"
    __table_args__ = (UniqueConstraint("notification_id", "user_id", name="uq_notification_reads_user"),)
    notification_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("notifications.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CalendarSettings(IdMixin, TimestampMixin, OrgScoped, Base):
    """When meetings can be booked (built-in calendar). provider = builtin | google (later)."""

    __tablename__ = "calendar_settings"
    __table_args__ = (UniqueConstraint("org_id", name="uq_calendar_settings_org"),)
    provider: Mapped[str] = mapped_column(String(32), default="builtin")
    slot_minutes: Mapped[int] = mapped_column(Integer, default=30)
    buffer_minutes: Mapped[int] = mapped_column(Integer, default=10)
    day_start: Mapped[str] = mapped_column(String(5), default="09:00")
    day_end: Mapped[str] = mapped_column(String(5), default="17:00")
    # 0 = Monday ... 6 = Sunday. Default: Sunday-Thursday (Saudi work week).
    days: Mapped[list] = mapped_column(JSON, default=lambda: [6, 0, 1, 2, 3])
    min_notice_minutes: Mapped[int] = mapped_column(Integer, default=120)
    horizon_days: Mapped[int] = mapped_column(Integer, default=14)
    avoid_prayer: Mapped[bool] = mapped_column(Boolean, default=True)
    location: Mapped[str] = mapped_column(String(300), default="")
    confirm_channels: Mapped[list] = mapped_column(JSON, default=lambda: ["whatsapp", "sms", "email"])


class Meeting(IdMixin, TimestampMixin, OrgScoped, Base):
    """Every meeting, whoever booked it (AI during a call, the team, an automation) or wherever it was
    made (Google Calendar events come in through the sync). `provider` = where the event lives."""

    __tablename__ = "meetings"
    __table_args__ = (
        Index("ix_meetings_org_start", "org_id", "starts_at"),
        # One row per external calendar event (Google two-way sync never duplicates).
        Index("uq_meetings_org_external", "org_id", "provider", "external_id", unique=True),
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(300), default="")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="booked")  # booked | canceled | done | no_show
    location: Mapped[str] = mapped_column(String(300), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String(32), default="builtin")
    external_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    meet_url: Mapped[str] = mapped_column(String(500), default="")  # video link (Google Meet)
    html_link: Mapped[str] = mapped_column(String(1000), default="")  # the event in the provider's calendar
    attendees: Mapped[list] = mapped_column(JSON, default=list)  # guest emails
    booked_by: Mapped[str] = mapped_column(String(32), default="user")  # user | ai | automation | google
    call_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    confirmation: Mapped[dict] = mapped_column(JSON, default=dict)  # {"channel": ..., "message_id": ...}
