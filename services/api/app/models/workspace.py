"""Business Workspace: profile, products/services, instructions, knowledge, team."""

import uuid
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Boolean, ForeignKey, Integer, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin


class BusinessProfile(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "business_profile"
    name: Mapped[str] = mapped_column(String(200), default="")
    sector: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    tone: Mapped[str] = mapped_column(String(200), default="")
    website: Mapped[str] = mapped_column(String(300), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    # Country used to read numbers typed without a country code (0501234567 -> +966...). ISO 3166 alpha-2.
    phone_region: Mapped[str] = mapped_column(String(2), default="SA", server_default="SA")
    # e.g. {"sun": ["09:00","17:00"], ...}; free-form so any schedule fits.
    hours: Mapped[dict] = mapped_column(JSON, default=dict)
    locations: Mapped[list] = mapped_column(JSON, default=list)


class ProductService(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "products_services"
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    price_sar: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    offers: Mapped[str] = mapped_column(Text, default="")
    faqs: Mapped[list] = mapped_column(JSON, default=list)  # [{"q": "...", "a": "..."}]
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Where the row came from: manual | google_sheets. Rows synced from a sheet carry the sheet link id
    # + row key so the next sync updates them (and turns off rows deleted from the sheet).
    source: Mapped[str] = mapped_column(String(32), default="manual", server_default="manual")
    external_key: Mapped[str | None] = mapped_column(String(300), nullable=True)


class Instruction(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "instructions"
    # must_say | must_not_say | goal | general
    kind: Mapped[str] = mapped_column(String(32), default="general")
    title: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class KnowledgeDoc(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "knowledge_docs"
    title: Mapped[str] = mapped_column(String(300))
    filename: Mapped[str] = mapped_column(String(300), default="")
    content_type: Mapped[str] = mapped_column(String(120), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    storage_path: Mapped[str] = mapped_column(String(500), default="")
    # uploaded | extracted | unsupported | failed
    status: Mapped[str] = mapped_column(String(16), default="uploaded")
    text_chars: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class KnowledgeChunk(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "knowledge_chunks"
    doc_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_docs.id", ondelete="CASCADE"), index=True
    )
    idx: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    # Dimension left open on purpose: the embedding model is chosen per org later (step 1.5+).
    embedding = mapped_column(Vector(), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(120), nullable=True)


class TeamMember(IdMixin, TimestampMixin, OrgScoped, Base):
    """Humans the AI can transfer to."""

    __tablename__ = "team_members"
    name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    email: Mapped[str] = mapped_column(String(320), default="")
    hours: Mapped[dict] = mapped_column(JSON, default=dict)
    accepts_transfers: Mapped[bool] = mapped_column(Boolean, default=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
