"""campaigns.agent_id -> agents.id (agents arrived in 0003_studio)

Revision ID: p2_0002
Revises: p2_0001
Create Date: 2026-12-10 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "p2_0002"
down_revision: str | None = "p2_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Campaigns made before the link pointed at a plain id; drop any that no longer exist.
    op.execute(
        sa.text(
            "UPDATE campaigns SET agent_id = NULL WHERE agent_id IS NOT NULL AND agent_id NOT IN (SELECT id FROM agents)"
        )
    )
    op.create_index(op.f("ix_campaigns_agent_id"), "campaigns", ["agent_id"], unique=False)
    op.create_foreign_key(
        "fk_campaigns_agent_id_agents", "campaigns", "agents", ["agent_id"], ["id"], ondelete="SET NULL"
    )


def downgrade() -> None:
    op.drop_constraint("fk_campaigns_agent_id_agents", "campaigns", type_="foreignkey")
    op.drop_index(op.f("ix_campaigns_agent_id"), table_name="campaigns")
