"""CRM base: contacts, companies, tags, pipeline, deals, consent, DNC, memory, timeline."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScoped, TimestampMixin


class Company(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "companies"
    name: Mapped[str] = mapped_column(String(200))
    website: Mapped[str] = mapped_column(String(300), default="")
    industry: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")


class PipelineStage(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "pipeline_stages"
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(120))
    position: Mapped[int] = mapped_column(Integer, default=0)
    is_won: Mapped[bool] = mapped_column(Boolean, default=False)
    is_lost: Mapped[bool] = mapped_column(Boolean, default=False)


class Contact(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "contacts"
    __table_args__ = (
        # One contact per phone / email inside an org (duplicates are merged on import).
        Index(
            "uq_contacts_org_phone",
            "org_id",
            "phone",
            unique=True,
            postgresql_where=text("phone IS NOT NULL"),
        ),
        Index(
            "uq_contacts_org_email",
            "org_id",
            "email",
            unique=True,
            postgresql_where=text("email IS NOT NULL"),
        ),
    )
    full_name: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)  # E.164
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)  # lower-case
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
    )
    stage_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("pipeline_stages.id", ondelete="SET NULL"), nullable=True
    )
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    city: Mapped[str] = mapped_column(String(120), default="")
    source: Mapped[str] = mapped_column(String(64), default="manual")
    score: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    custom: Mapped[dict] = mapped_column(JSON, default=dict)
    last_contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Phase 3: opted out of messages ("STOP", "إيقاف", email unsubscribe). Every channel checks it.
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Tag(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_tags_org_name"),)
    name: Mapped[str] = mapped_column(String(64))
    color: Mapped[str] = mapped_column(String(16), default="blue")


class ContactTag(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "contact_tags"
    __table_args__ = (UniqueConstraint("contact_id", "tag_id", name="uq_contact_tags_pair"),)
    contact_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("contacts.id", ondelete="CASCADE"))
    tag_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tags.id", ondelete="CASCADE"))


class Deal(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "deals"
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=True
    )
    stage_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("pipeline_stages.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200))
    value_sar: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | won | lost


class Consent(IdMixin, TimestampMixin, OrgScoped, Base):
    """Proof of opt-in (CST). Promotional campaigns require a granted row."""

    __tablename__ = "consents"
    contact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(16), default="all")  # all | call | sms | whatsapp | email
    status: Mapped[str] = mapped_column(String(16), default="granted")  # granted | revoked
    source: Mapped[str] = mapped_column(String(120), default="")
    proof: Mapped[str] = mapped_column(Text, default="")
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DncEntry(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "dnc_list"
    __table_args__ = (UniqueConstraint("org_id", "phone", name="uq_dnc_list_org_phone"),)
    phone: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(200), default="")
    source: Mapped[str] = mapped_column(String(64), default="manual")


class ContactMemory(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "contact_memory"
    contact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), unique=True
    )
    summary: Mapped[str] = mapped_column(Text, default="")
    facts: Mapped[list] = mapped_column(JSON, default=list)


class ContactEvent(IdMixin, TimestampMixin, OrgScoped, Base):
    """Timeline entries (import, note, later: call, sms, whatsapp, email)."""

    __tablename__ = "contact_events"
    contact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class ImportJob(IdMixin, TimestampMixin, OrgScoped, Base):
    __tablename__ = "import_jobs"
    source: Mapped[str] = mapped_column(String(16))  # csv | xlsx | paste
    filename: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(16), default="done")
    mapping: Mapped[dict] = mapped_column(JSON, default=dict)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
