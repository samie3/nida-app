"""Social DMs & auto-commenting: per-company switches (all OFF), accounts, identities, rules, action log.

Revision ID: soc_c22_0001
Revises: addon_0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "soc_c22_0001"
down_revision: str | None = "addon_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OFF = '{"instagram": false, "tiktok": false, "x": false, "whatsapp": false}'


def _base(table: str) -> list:
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["orgs.id"], name=f"fk_{table}_org_id_orgs", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=f"pk_{table}"),
    ]


def upgrade() -> None:
    op.create_table(
        "social_settings",
        sa.Column("dm_auto_reply", sa.JSON(), server_default=OFF, nullable=False),
        sa.Column("auto_comment", sa.JSON(), server_default=OFF, nullable=False),
        sa.Column("paused", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("daily_cap", sa.Integer(), server_default="200", nullable=False),
        sa.Column("webhook_verify_token", sa.String(64), server_default="", nullable=False),
        *_base("social_settings"),
        sa.UniqueConstraint("org_id", name="uq_social_settings_org"),
    )
    op.create_index("ix_social_settings_org_id", "social_settings", ["org_id"])

    op.create_table(
        "social_accounts",
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), server_default="not_connected", nullable=False),
        sa.Column("app_id", sa.String(200), server_default="", nullable=False),
        sa.Column("app_secret_enc", sa.Text(), server_default="", nullable=False),
        sa.Column("access_token_enc", sa.Text(), server_default="", nullable=False),
        sa.Column("refresh_token_enc", sa.Text(), server_default="", nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("external_id", sa.String(120), server_default="", nullable=False),
        sa.Column("page_id", sa.String(120), server_default="", nullable=False),
        sa.Column("handle", sa.String(120), server_default="", nullable=False),
        sa.Column("last_error", sa.String(200), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("meta", sa.JSON(), server_default="{}", nullable=False),
        *_base("social_accounts"),
        sa.UniqueConstraint("org_id", "platform", name="uq_social_accounts_org_platform"),
    )
    op.create_index("ix_social_accounts_org_id", "social_accounts", ["org_id"])
    op.create_index("ix_social_accounts_external_id", "social_accounts", ["external_id"])

    op.create_table(
        "social_identities",
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("external_user_id", sa.String(120), nullable=False),
        sa.Column("handle", sa.String(120), server_default="", nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        *_base("social_identities"),
        sa.ForeignKeyConstraint(
            ["contact_id"],
            ["contacts.id"],
            name="fk_social_identities_contact_id_contacts",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("org_id", "platform", "external_user_id", name="uq_social_identities_org_user"),
    )
    op.create_index("ix_social_identities_org_id", "social_identities", ["org_id"])
    op.create_index("ix_social_identities_contact_id", "social_identities", ["contact_id"])

    op.create_table(
        "social_comment_rules",
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("name", sa.String(120), server_default="", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("keywords", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("reply_mode", sa.String(16), server_default="template", nullable=False),
        sa.Column("template", sa.Text(), server_default="", nullable=False),
        sa.Column("daily_cap", sa.Integer(), server_default="30", nullable=False),
        sa.Column("quiet_start", sa.String(5), server_default="", nullable=False),
        sa.Column("quiet_end", sa.String(5), server_default="", nullable=False),
        *_base("social_comment_rules"),
    )
    op.create_index("ix_social_comment_rules_org_id", "social_comment_rules", ["org_id"])

    op.create_table(
        "social_action_logs",
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("auto", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("rule_id", sa.Uuid(), nullable=True),
        sa.Column("target_id", sa.String(200), server_default="", nullable=False),
        sa.Column("author", sa.String(120), server_default="", nullable=False),
        sa.Column("incoming", sa.Text(), server_default="", nullable=False),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(64), server_default="", nullable=False),
        *_base("social_action_logs"),
    )
    op.create_index("ix_social_action_logs_org_id", "social_action_logs", ["org_id"])
    op.create_index("ix_social_action_logs_target_id", "social_action_logs", ["target_id"])
    op.create_index("ix_social_action_logs_org_created", "social_action_logs", ["org_id", "created_at"])


def downgrade() -> None:
    for t in (
        "social_action_logs",
        "social_comment_rules",
        "social_identities",
        "social_accounts",
        "social_settings",
    ):
        op.drop_table(t)
