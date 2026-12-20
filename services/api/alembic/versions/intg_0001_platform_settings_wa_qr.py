"""Platform settings (platform-wide Google OAuth client) and WhatsApp-by-QR link state.

Revision ID: intg_0001
Revises: tel_0001
Create Date: 2026-12-20 12:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "intg_0001"
down_revision: str | None = "tel_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "platform_settings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.JSON(), server_default="{}", nullable=False),
        sa.Column("encrypted_secret", sa.Text(), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_platform_settings")),
        sa.UniqueConstraint("key", name=op.f("uq_platform_settings_key")),
    )
    op.add_column(
        "channel_settings", sa.Column("whatsapp_qr_status", sa.String(16), server_default="", nullable=False)
    )
    op.add_column(
        "channel_settings", sa.Column("whatsapp_qr_phone", sa.String(32), server_default="", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("channel_settings", "whatsapp_qr_phone")
    op.drop_column("channel_settings", "whatsapp_qr_status")
    op.drop_table("platform_settings")
