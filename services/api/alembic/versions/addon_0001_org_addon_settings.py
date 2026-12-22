"""Add-on settings per company (were global files shared by every company).

Revision ID: addon_0001
Revises: rec_0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "addon_0001"
down_revision: str | None = "rec_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "org_addon_settings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("addon", sa.String(60), nullable=False),
        sa.Column("data", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["orgs.id"], name=op.f("fk_org_addon_settings_org_id_orgs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_org_addon_settings")),
        sa.UniqueConstraint("org_id", "addon", name="uq_org_addon_settings_org_addon"),
    )
    op.create_index(op.f("ix_org_addon_settings_org_id"), "org_addon_settings", ["org_id"])
    # The sync delete trigger is added by app.sync.engine.ensure_triggers before every sync run.


def downgrade() -> None:
    op.drop_index(op.f("ix_org_addon_settings_org_id"), table_name="org_addon_settings")
    op.drop_table("org_addon_settings")
