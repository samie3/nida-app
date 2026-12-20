"""Platform-wide settings the platform owner sets once in the console (not per company)."""

from sqlalchemy import JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class PlatformSetting(IdMixin, TimestampMixin, Base):
    """One row per setting key, e.g. "google_oauth". Secrets are Fernet-encrypted, never plain."""

    __tablename__ = "platform_settings"
    key: Mapped[str] = mapped_column(String(64), unique=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    encrypted_secret: Mapped[str] = mapped_column(Text, default="", server_default="")
