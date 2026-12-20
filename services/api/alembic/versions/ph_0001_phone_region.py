"""Company phone region (default country for reading phone numbers without a country code).

Revision ID: ph_0001
Revises: tel_0001
Create Date: 2026-12-20 12:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "ph_0001"
down_revision: str | None = "intg_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "business_profile",
        sa.Column("phone_region", sa.String(2), nullable=False, server_default="SA"),
    )


def downgrade() -> None:
    op.drop_column("business_profile", "phone_region")
