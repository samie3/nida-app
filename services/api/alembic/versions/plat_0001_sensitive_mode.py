"""5.12 sensitive mode per company (clinics/hospitals).

NOTE for merges: if another branch also revises p5_0001, re-point `down_revision` to the newest head.

Revision ID: plat_0001
Revises: p5_0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "plat_0001"
down_revision: str | None = "p5_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "compliance_settings",
        sa.Column("sensitive_mode", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "compliance_settings",
        sa.Column("sensitive_retention_days", sa.Integer(), nullable=False, server_default=sa.text("30")),
    )
    # Companies already set up as a clinic or hospital start in sensitive mode (recording stays as chosen).
    op.execute(
        "UPDATE compliance_settings SET sensitive_mode = true "
        "WHERE org_id IN (SELECT id FROM orgs WHERE sector IN ('clinic', 'hospital'))"
    )


def downgrade() -> None:
    op.drop_column("compliance_settings", "sensitive_retention_days")
    op.drop_column("compliance_settings", "sensitive_mode")
