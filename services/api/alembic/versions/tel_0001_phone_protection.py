"""Phone-line protection: phone_settings, watchdog_incidents, SIM rest columns, voicemail message.

Checklist 1.8 (campaigns.voicemail_message), 3.9 (sim_lines rest columns), 3.10 (phone_settings
missed-call callback) and 3.14 (watchdog_incidents).

Revision ID: tel_0001
Revises: p4_0001
Create Date: 2026-12-18 17:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "tel_0001"
down_revision: str | None = "p4_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "phone_settings",
        sa.Column("missed_call_callback", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("missed_call_window_minutes", sa.Integer(), server_default="60", nullable=False),
        sa.Column("reputation_enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("reputation_min_answer_rate", sa.Integer(), server_default="25", nullable=False),
        sa.Column("reputation_min_sample", sa.Integer(), server_default="15", nullable=False),
        sa.Column("reputation_window_calls", sa.Integer(), server_default="30", nullable=False),
        sa.Column("reputation_rest_hours", sa.Integer(), server_default="12", nullable=False),
        sa.Column("watchdog_alerts", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("alert_whatsapp", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("alert_emails", sa.JSON(), server_default="[]", nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["orgs.id"], name=op.f("fk_phone_settings_org_id_orgs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_phone_settings")),
        sa.UniqueConstraint("org_id", name="uq_phone_settings_org"),
    )
    op.create_index(op.f("ix_phone_settings_org_id"), "phone_settings", ["org_id"], unique=False)

    op.create_table(
        "watchdog_incidents",
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("target", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_bad_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("actions", sa.JSON(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["orgs.id"], name=op.f("fk_watchdog_incidents_org_id_orgs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_watchdog_incidents")),
    )
    op.create_index(op.f("ix_watchdog_incidents_org_id"), "watchdog_incidents", ["org_id"], unique=False)
    op.create_index(
        "ix_watchdog_incidents_org_status", "watchdog_incidents", ["org_id", "status"], unique=False
    )
    op.create_index(
        "uq_watchdog_incidents_open",
        "watchdog_incidents",
        ["org_id", "kind", "target"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )

    op.add_column("sim_lines", sa.Column("rested_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sim_lines", sa.Column("rest_reason", sa.String(length=32), nullable=True))
    op.add_column("sim_lines", sa.Column("rest_answer_rate", sa.Integer(), nullable=True))
    op.add_column("sim_lines", sa.Column("reputation_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("campaigns", sa.Column("voicemail_message", sa.Text(), server_default="", nullable=False))


def downgrade() -> None:
    op.drop_column("campaigns", "voicemail_message")
    op.drop_column("sim_lines", "reputation_since")
    op.drop_column("sim_lines", "rest_answer_rate")
    op.drop_column("sim_lines", "rest_reason")
    op.drop_column("sim_lines", "rested_until")
    op.drop_index("uq_watchdog_incidents_open", table_name="watchdog_incidents")
    op.drop_index("ix_watchdog_incidents_org_status", table_name="watchdog_incidents")
    op.drop_index(op.f("ix_watchdog_incidents_org_id"), table_name="watchdog_incidents")
    op.drop_table("watchdog_incidents")
    op.drop_index(op.f("ix_phone_settings_org_id"), table_name="phone_settings")
    op.drop_table("phone_settings")
