"""Call recordings: one mixed track by default, two-channel (stereo) on request.

Revision ID: rec_0001
Revises: sync_0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "rec_0001"
down_revision: str | None = "sync_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "compliance_settings",
        sa.Column("recording_stereo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("compliance_settings", "recording_stereo")
