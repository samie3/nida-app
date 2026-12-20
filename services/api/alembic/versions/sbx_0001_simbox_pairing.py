"""SIM Box pairing: sim_boxes (box token, diagnostics, pending fix) and sim_box_pairings (codes).

Revision ID: sbx_0001
Revises: tel_0001
Create Date: 2026-12-20 12:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sbx_0001"
down_revision: str | None = "ph_0001"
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
        "sim_boxes",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("hostname", sa.String(length=64), nullable=False),
        sa.Column("os", sa.String(length=16), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("paired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_report_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("diagnostics", sa.JSON(), nullable=False),
        sa.Column("pending_action", sa.String(length=32), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["orgs.id"], name=op.f("fk_sim_boxes_org_id_orgs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sim_boxes")),
    )
    op.create_index(op.f("ix_sim_boxes_org_id"), "sim_boxes", ["org_id"], unique=False)
    op.create_index("uq_sim_boxes_name", "sim_boxes", ["name"], unique=True)
    op.create_index("uq_sim_boxes_token_hash", "sim_boxes", ["token_hash"], unique=True)

    op.create_table(
        "sim_box_pairings",
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("box_id", sa.String(length=36), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["org_id"], ["orgs.id"], name=op.f("fk_sim_box_pairings_org_id_orgs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sim_box_pairings")),
    )
    op.create_index(op.f("ix_sim_box_pairings_org_id"), "sim_box_pairings", ["org_id"], unique=False)
    op.create_index("uq_sim_box_pairings_code_hash", "sim_box_pairings", ["code_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_sim_box_pairings_code_hash", table_name="sim_box_pairings")
    op.drop_index(op.f("ix_sim_box_pairings_org_id"), table_name="sim_box_pairings")
    op.drop_table("sim_box_pairings")
    op.drop_index("uq_sim_boxes_token_hash", table_name="sim_boxes")
    op.drop_index("uq_sim_boxes_name", table_name="sim_boxes")
    op.drop_index(op.f("ix_sim_boxes_org_id"), table_name="sim_boxes")
    op.drop_table("sim_boxes")
