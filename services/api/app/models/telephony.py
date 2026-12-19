"""Phone-line protection: missed-call callbacks (3.10), SIM reputation (3.9) and the watchdog (3.14).

`PhoneSettings` is one row per org, edited on the Phones screen. `WatchdogIncident` is one row per
problem the watchdog found (voice-worker down, SIM Box silent, modem not registered, stuck calls,
a SIM resting); the owner is alerted once when an incident opens, never again until it is resolved.
"""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin


class PhoneSettings(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "phone_settings"
    __table_args__ = (UniqueConstraint("org_id", name="uq_phone_settings_org"),)
    # 3.10 missed inbound call -> the AI calls back (all call rules still apply).
    missed_call_callback: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # At most one missed-call callback per number in this many minutes.
    missed_call_window_minutes: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    # 3.9 SIM reputation: rest a SIM whose answer rate over its recent calls is too low.
    reputation_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    reputation_min_answer_rate: Mapped[int] = mapped_column(Integer, default=25, server_default="25")  # %
    reputation_min_sample: Mapped[int] = mapped_column(Integer, default=15, server_default="15")
    reputation_window_calls: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    reputation_rest_hours: Mapped[int] = mapped_column(Integer, default=12, server_default="12")
    # 3.14 watchdog alerts (in-app always; WhatsApp / email to these when messaging is set up).
    watchdog_alerts: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    alert_whatsapp: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")  # E.164
    alert_emails: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")


class WatchdogIncident(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "watchdog_incidents"
    __table_args__ = (
        # One open incident per problem: the owner hears about it once.
        Index(
            "uq_watchdog_incidents_open",
            "org_id",
            "kind",
            "target",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index("ix_watchdog_incidents_org_status", "org_id", "status"),
    )
    # voice_worker_down | simbox_unreachable | simbox_silent | line_down | stuck_calls | sim_rested
    kind: Mapped[str] = mapped_column(String(32))
    target: Mapped[str] = mapped_column(String(120), default="")  # line id, box name, "voice-worker"...
    title: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | resolved
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_bad_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    count: Mapped[int] = mapped_column(Integer, default=1)
    # Self-healing actions taken: [{"at": iso, "action": "restart|reset|hangup|finish", "ok": bool, ...}]
    actions: Mapped[list] = mapped_column(JSON, default=list)
    detail: Mapped[str] = mapped_column(Text, default="")
