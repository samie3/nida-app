"""Social DMs & auto-commenting (Instagram, TikTok, X; WhatsApp reuses the messaging channel).

DMs are stored as `Message` rows (channel instagram | tiktok | x) so the Inbox shows them next to SMS,
WhatsApp and email. Everything here is per company (org_id) and OFF until an admin turns it on.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin

SOCIAL_PLATFORMS = ("instagram", "tiktok", "x")
# WhatsApp is listed on the Social screen but is the existing messaging channel (Cloud API or QR).
ALL_PLATFORMS = (*SOCIAL_PLATFORMS, "whatsapp")


def _off() -> dict:
    return {p: False for p in ALL_PLATFORMS}


class SocialSettings(IdMixin, TimestampMixin, OrgScoped, Base):
    """One row per company: switches (all OFF by default), safety cap and the pause-all button."""

    __tablename__ = "social_settings"
    __table_args__ = (UniqueConstraint("org_id", name="uq_social_settings_org"),)
    dm_auto_reply: Mapped[dict] = mapped_column(JSON, default=_off)
    auto_comment: Mapped[dict] = mapped_column(JSON, default=_off)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    daily_cap: Mapped[int] = mapped_column(Integer, default=200)  # every auto action, all platforms
    webhook_verify_token: Mapped[str] = mapped_column(String(64), default="")


class SocialAccount(IdMixin, TimestampMixin, OrgScoped, Base):
    """The company's connection to one platform: its own app keys (encrypted) and the access token."""

    __tablename__ = "social_accounts"
    __table_args__ = (UniqueConstraint("org_id", "platform", name="uq_social_accounts_org_platform"),)
    platform: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="not_connected")  # not_connected|connected|error
    app_id: Mapped[str] = mapped_column(String(200), default="")
    app_secret_enc: Mapped[str] = mapped_column(Text, default="")
    access_token_enc: Mapped[str] = mapped_column(Text, default="")
    refresh_token_enc: Mapped[str] = mapped_column(Text, default="")
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_id: Mapped[str] = mapped_column(String(120), default="", index=True)  # IG account / X user id
    page_id: Mapped[str] = mapped_column(String(120), default="")  # Facebook page behind the IG account
    handle: Mapped[str] = mapped_column(String(120), default="")
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)  # pkce verifier, last poll ids


class SocialIdentity(IdMixin, TimestampMixin, OrgScoped, Base):
    """Links a sender on a platform (their id + handle) to a CRM contact."""

    __tablename__ = "social_identities"
    __table_args__ = (
        UniqueConstraint("org_id", "platform", "external_user_id", name="uq_social_identities_org_user"),
    )
    platform: Mapped[str] = mapped_column(String(16))
    external_user_id: Mapped[str] = mapped_column(String(120))
    handle: Mapped[str] = mapped_column(String(120), default="")
    contact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )


class SocialCommentRule(IdMixin, TimestampMixin, OrgScoped, Base):
    """When a comment on the company's posts matches the keywords, reply (template or AI)."""

    __tablename__ = "social_comment_rules"
    platform: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(120), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    keywords: Mapped[list] = mapped_column(JSON, default=list)  # empty = every comment
    reply_mode: Mapped[str] = mapped_column(String(16), default="template")  # template | ai
    template: Mapped[str] = mapped_column(Text, default="")
    daily_cap: Mapped[int] = mapped_column(Integer, default=30)
    quiet_start: Mapped[str] = mapped_column(String(5), default="")  # HH:MM company time, "" = none
    quiet_end: Mapped[str] = mapped_column(String(5), default="")


class SocialActionLog(IdMixin, TimestampMixin, OrgScoped, Base):
    """Every automatic (and manual) social action, sent or skipped, with the reason."""

    __tablename__ = "social_action_logs"
    __table_args__ = (Index("ix_social_action_logs_org_created", "org_id", "created_at"),)
    platform: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16))  # dm_reply | comment_reply
    auto: Mapped[bool] = mapped_column(Boolean, default=True)
    rule_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    target_id: Mapped[str] = mapped_column(String(200), default="", index=True)  # comment / message id
    author: Mapped[str] = mapped_column(String(120), default="")
    incoming: Mapped[str] = mapped_column(Text, default="")
    text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16))  # sent | skipped | failed
    reason: Mapped[str] = mapped_column(String(64), default="")
