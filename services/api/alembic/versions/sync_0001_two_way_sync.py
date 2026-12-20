"""Two-way sync between the PC copy and the online copy: tombstones, cursors, delete triggers.

Revision ID: sync_0001
Revises: tel_0001
Create Date: 2026-12-20 12:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sync_0001"
down_revision: str | None = "sbx_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sync_tombstones",
        sa.Column("table_name", sa.String(80), nullable=False),
        sa.Column("row_id", sa.Uuid(), nullable=False),
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("table_name", "row_id", name=op.f("pk_sync_tombstones")),
    )
    op.create_index(op.f("ix_sync_tombstones_deleted_at"), "sync_tombstones", ["deleted_at"])
    op.create_table(
        "sync_state",
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("pull_cursor", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("push_cursor", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), server_default="", nullable=False),
        sa.Column("last_result", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_sync_state")),
    )
    # Delete triggers on every synced table are (re)installed by app.sync.engine.ensure_triggers,
    # here and again before every sync run, so tables added by later migrations are covered too.
    from app.sync.engine import ensure_triggers

    ensure_triggers(op.get_bind())


def downgrade() -> None:
    op.execute(
        """
        DO $$ DECLARE r record; BEGIN
          FOR r IN SELECT event_object_table AS t FROM information_schema.triggers
                   WHERE trigger_name = 'nida_sync_tombstone' LOOP
            EXECUTE format('DROP TRIGGER IF EXISTS nida_sync_tombstone ON %I', r.t);
          END LOOP;
        END $$;
        """
    )
    op.execute("DROP FUNCTION IF EXISTS nida_sync_tombstone()")
    op.drop_table("sync_state")
    op.drop_index(op.f("ix_sync_tombstones_deleted_at"), table_name="sync_tombstones")
    op.drop_table("sync_tombstones")
