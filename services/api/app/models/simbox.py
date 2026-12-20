"""SIM Box pairing: a box (the PC holding the modems) linked to one company with its own token.

The web app makes a short pairing code (`SimBoxPairing`, 30 minutes, used once); the install script on
the owner's PC trades it for a box name + a long box token (`SimBox.token_hash`, only the hash is
kept). With that token the box reports its modems' health and its setup checklist
(`SimBox.diagnostics`) and picks up a fix the owner pressed in the web app (`pending_action`).
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin


class SimBox(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "sim_boxes"
    # Box names are unique across the platform (lines are found by box + device on inbound calls).
    __table_args__ = (
        Index("uq_sim_boxes_name", "name", unique=True),
        Index("uq_sim_boxes_token_hash", "token_hash", unique=True),
    )
    name: Mapped[str] = mapped_column(String(64))
    token_hash: Mapped[str] = mapped_column(String(64))
    hostname: Mapped[str] = mapped_column(String(64), default="")
    os: Mapped[str] = mapped_column(String(16), default="")  # windows | linux | mac
    version: Mapped[str] = mapped_column(String(32), default="")
    paired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_report_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # {"usb_found": bool, "events": [...],
    #  "modems": [{"device", "model", "imei", "checks": [{"id", "ok", "detail"}]}]}
    diagnostics: Mapped[dict] = mapped_column(JSON, default=dict)
    # A fix pressed in the web app, handed to the box with its next report: reprobe | reinit | restart_modem
    pending_action: Mapped[str | None] = mapped_column(String(32), nullable=True)


class SimBoxPairing(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "sim_box_pairings"
    __table_args__ = (Index("uq_sim_box_pairings_code_hash", "code_hash", unique=True),)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    box_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
