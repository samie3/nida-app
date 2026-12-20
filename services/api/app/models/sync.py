"""Two-way sync between two Nida copies (your PC and the online copy).

`sync_tombstones`: one row per deleted row of a synced table, written by a database trigger (so bulk
deletes and ON DELETE CASCADE are caught too). The peer applies it as "delete unless changed later".
`sync_state`: cursors and last results, one row per name ("peer" = the copy we sync with,
"inbound" = when the other copy last talked to us).
Neither table is synced itself, and neither belongs to one company.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SyncTombstone(Base):
    __tablename__ = "sync_tombstones"
    table_name: Mapped[str] = mapped_column(String(80), primary_key=True)
    row_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False, index=True
    )


class SyncState(Base):
    __tablename__ = "sync_state"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    pull_cursor: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    push_cursor: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="", server_default="")
    last_result: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
