"""Per-company settings of the 2026-12-22 add-ons (call intelligence, call controls, inbox, A/B, ...).

One row per (org, add-on). `data` holds that add-on's saved JSON files as {file name: content}, so the
add-on engines keep their own formats while Postgres is the per-company source of truth.
"""

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin


class OrgAddonSettings(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "org_addon_settings"
    __table_args__ = (UniqueConstraint("org_id", "addon", name="uq_org_addon_settings_org_addon"),)
    addon: Mapped[str] = mapped_column(String(60), nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
