"""CRM base: contacts (leads), companies, tags, pipeline stages, deals, consent, DNC, memory."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.audit import audit
from app.compliance.engine import cancel_pending_for_contact
from app.crud import crud_router
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.models import (
    Company,
    Consent,
    Contact,
    ContactEvent,
    ContactMemory,
    ContactTag,
    Deal,
    DncEntry,
    PipelineStage,
    Role,
    Tag,
)
from app.privacy import erase_contact, mask_contact_rows
from app.schemas import ORM, clean
from app.services.phone import normalize_phone, org_region
from app.text import Text

router = APIRouter(tags=["crm"])
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")  # search "٠٥٠…" like "050…"


def _phone_or_422(v: str | None) -> str | None:
    """Schema check: rejects text that is not a phone number in any region (kept as typed)."""
    if v is None or v.strip() == "":
        return None
    if not any(ch.isdigit() for ch in v):
        raise ValueError("invalid_phone")
    return v.strip()


def _to_e164(ctx: TenantContext, v: str | None) -> str | None:
    """The real normalisation, with the company's phone region (Workspace -> profile)."""
    if not v:
        return None
    e164 = normalize_phone(v, org_region(ctx.db))
    if not e164:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_phone")
    return e164


# ---------------- schemas ----------------
class ContactIn(BaseModel):
    full_name: str = Field(default="", max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    company_id: uuid.UUID | None = None
    stage_id: uuid.UUID | None = None
    city: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=5000)
    score: int = Field(default=0, ge=0, le=100)
    custom: dict = Field(default_factory=dict)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return _phone_or_422(v)

    @field_validator("full_name", "city", "notes")
    @classmethod
    def _clean(cls, v):
        return clean(v) or ""


class ContactPatch(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    company_id: uuid.UUID | None = None
    stage_id: uuid.UUID | None = None
    city: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=5000)
    score: int | None = Field(default=None, ge=0, le=100)
    custom: dict | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return _phone_or_422(v)


class TagOut(ORM):
    id: uuid.UUID
    name: str
    color: str


class ContactRow(ORM):
    id: uuid.UUID
    full_name: str
    phone: str | None
    email: str | None
    city: str
    source: str
    score: int
    stage_id: uuid.UUID | None
    company_id: uuid.UUID | None
    created_at: datetime
    last_contacted_at: datetime | None
    tags: list[TagOut] = []
    company_name: str | None = None
    has_consent: bool = False
    on_dnc: bool = False
    masked: bool = False  # sensitive mode: phone/e-mail hidden from non-admins


class ContactPage(BaseModel):
    items: list[ContactRow]
    total: int
    page: int
    page_size: int


class EventOut(ORM):
    id: uuid.UUID
    kind: str
    title: str
    body: str
    meta: dict
    created_at: datetime


class ConsentOut(ORM):
    id: uuid.UUID
    channel: str
    status: str
    source: str
    proof: str
    captured_at: datetime | None
    created_at: datetime


class MemoryOut(ORM):
    summary: str
    facts: list
    updated_at: datetime


class ContactDetail(ContactRow):
    notes: str
    custom: dict
    events: list[EventOut] = []
    consents: list[ConsentOut] = []
    memory: MemoryOut | None = None


class ConsentIn(BaseModel):
    channel: Literal["all", "call", "sms", "whatsapp", "email"] = "all"
    status: Literal["granted", "revoked"] = "granted"
    source: str = Field(default="manual", max_length=120)
    proof: str = Field(min_length=3, max_length=2000)  # what the customer agreed to, how and when


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class TagIn(BaseModel):
    name: Text = Field(min_length=1, max_length=64)
    color: str = Field(default="blue", pattern="^[a-z]{3,12}$")


class StageIn(BaseModel):
    name: Text = Field(min_length=1, max_length=120)
    key: str = Field(default="", max_length=64)
    position: int = 0
    is_won: bool = False
    is_lost: bool = False


class StagePatch(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=120)
    position: int | None = None
    is_won: bool | None = None
    is_lost: bool | None = None


class StageOut(ORM):
    id: uuid.UUID
    key: str
    name: str
    position: int
    is_won: bool
    is_lost: bool


class CompanyIn(BaseModel):
    name: Text = Field(min_length=1, max_length=200)
    website: str = Field(default="", max_length=300)
    industry: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=32)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        return (normalize_phone(v) or v.strip()) if v else v  # company numbers: tidy when readable


class CompanyPatch(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=200)
    website: str | None = Field(default=None, max_length=300)
    industry: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=32)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return (normalize_phone(v) or v.strip()) if v else v


class CompanyOut(ORM):
    id: uuid.UUID
    name: str
    website: str
    industry: str
    phone: str


class DealIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    contact_id: uuid.UUID | None = None
    stage_id: uuid.UUID | None = None
    value_sar: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    status: Literal["open", "won", "lost"] = "open"


class DealPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    contact_id: uuid.UUID | None = None
    stage_id: uuid.UUID | None = None
    value_sar: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    status: Literal["open", "won", "lost"] | None = None


class DealOut(ORM):
    id: uuid.UUID
    title: str
    contact_id: uuid.UUID | None
    stage_id: uuid.UUID | None
    value_sar: Decimal | None
    status: str


class DncIn(BaseModel):
    phone: str = Field(min_length=3, max_length=40)
    reason: str = Field(default="", max_length=200)


class DncOut(ORM):
    id: uuid.UUID
    phone: str
    reason: str
    source: str
    created_at: datetime


# ---------------- helpers ----------------
def _get_contact(ctx: TenantContext, contact_id: uuid.UUID) -> Contact:
    c = ctx.db.get(Contact, contact_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return c


def _check_refs(ctx: TenantContext, company_id=None, stage_id=None, contact_id=None) -> None:
    """Foreign ids must belong to this org (the tenant filter makes others invisible)."""
    for model, ref in ((Company, company_id), (PipelineStage, stage_id), (Contact, contact_id)):
        if ref is not None and ctx.db.get(model, ref) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")


def _rows(ctx: TenantContext, contacts: list[Contact]) -> list[ContactRow]:
    if not contacts:
        return []
    ids = [c.id for c in contacts]
    tags: dict[uuid.UUID, list[Tag]] = {}
    for ct, tag in ctx.db.execute(
        select(ContactTag, Tag).join(Tag, Tag.id == ContactTag.tag_id).where(ContactTag.contact_id.in_(ids))
    ).all():
        tags.setdefault(ct.contact_id, []).append(tag)
    consented = set(
        ctx.db.execute(
            select(Consent.contact_id).where(Consent.contact_id.in_(ids), Consent.status == "granted")
        ).scalars()
    )
    phones = [c.phone for c in contacts if c.phone]
    dnc = (
        set(ctx.db.execute(select(DncEntry.phone).where(DncEntry.phone.in_(phones))).scalars())
        if phones
        else set()
    )
    company_ids = {c.company_id for c in contacts if c.company_id}
    companies = (
        dict(ctx.db.execute(select(Company.id, Company.name).where(Company.id.in_(company_ids))).all())
        if company_ids
        else {}
    )
    out = []
    for c in contacts:
        row = ContactRow.model_validate(c)
        row.tags = [TagOut.model_validate(t) for t in tags.get(c.id, [])]
        row.company_name = companies.get(c.company_id)
        row.has_consent = c.id in consented
        row.on_dnc = bool(c.phone and c.phone in dnc)
        out.append(row)
    return mask_contact_rows(ctx, out)


def add_event(ctx: TenantContext, contact_id: uuid.UUID, kind: str, title: str = "", body: str = "", **meta):
    ctx.db.add(
        ContactEvent(
            contact_id=contact_id, kind=kind, title=title, body=body, meta={"by": ctx.user.email, **meta}
        )
    )


# ---------------- contacts ----------------
@router.get("/contacts", response_model=ContactPage)
def list_contacts(
    ctx: TenantContext = CanView,
    q: str = Query("", max_length=100),
    stage_id: uuid.UUID | None = None,
    tag_id: uuid.UUID | None = None,
    consent: bool | None = None,
    has_phone: bool | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
):
    stmt = select(Contact)
    if q.strip():
        like = f"%{q.strip()}%"
        digits = "".join(ch for ch in q.translate(_DIGITS) if ch in "0123456789")
        conds = [Contact.full_name.ilike(like), Contact.email.ilike(like), Contact.city.ilike(like)]
        if digits:
            conds.append(Contact.phone.ilike(f"%{digits.lstrip('0')}%"))
        stmt = stmt.where(or_(*conds))
    if stage_id:
        stmt = stmt.where(Contact.stage_id == stage_id)
    if tag_id:
        stmt = stmt.where(Contact.id.in_(select(ContactTag.contact_id).where(ContactTag.tag_id == tag_id)))
    if consent is not None:
        granted = select(Consent.contact_id).where(Consent.status == "granted")
        stmt = stmt.where(Contact.id.in_(granted) if consent else Contact.id.not_in(granted))
    if has_phone is not None:
        stmt = stmt.where(Contact.phone.is_not(None) if has_phone else Contact.phone.is_(None))
    total = ctx.db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    contacts = (
        ctx.db.execute(
            stmt.order_by(Contact.created_at.desc(), Contact.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return ContactPage(items=_rows(ctx, list(contacts)), total=total, page=page, page_size=page_size)


@router.post("/contacts", response_model=ContactRow, status_code=201)
def create_contact(body: ContactIn, ctx: TenantContext = CanEdit):
    if not body.phone and not body.email:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "phone_or_email_required")
    body.phone = _to_e164(ctx, body.phone)
    _check_refs(ctx, body.company_id, body.stage_id)
    dup = (
        ctx.db.execute(
            select(Contact).where(
                or_(
                    Contact.phone == body.phone if body.phone else False,
                    Contact.email == (body.email or "").lower() if body.email else False,
                )
            )
        )
        .scalars()
        .first()
    )
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "duplicate", "id": str(dup.id)})
    data = body.model_dump()
    data["email"] = body.email.lower() if body.email else None
    if data["stage_id"] is None:
        first = ctx.db.execute(select(PipelineStage).order_by(PipelineStage.position)).scalars().first()
        data["stage_id"] = first.id if first else None
    contact = Contact(**data, source="manual", owner_user_id=ctx.user.id)
    ctx.db.add(contact)
    ctx.db.flush()
    add_event(ctx, contact.id, "created", "manual")
    audit(ctx.db, ctx, "contact.created", "contact", contact.id)
    from app.automations.engine import emit  # Phase 3: "new lead -> welcome message"

    emit(ctx.db, ctx.org, "contact_created", contact.id, {"source": "manual"}, dedupe=f"created:{contact.id}")
    ctx.db.commit()
    return _rows(ctx, [contact])[0]


@router.get("/contacts/{contact_id}", response_model=ContactDetail)
def get_contact(contact_id: uuid.UUID, ctx: TenantContext = CanView):
    c = _get_contact(ctx, contact_id)
    row = _rows(ctx, [c])[0]
    events = (
        ctx.db.execute(
            select(ContactEvent)
            .where(ContactEvent.contact_id == c.id)
            .order_by(ContactEvent.created_at.desc())
        )
        .scalars()
        .all()
    )
    consents = (
        ctx.db.execute(select(Consent).where(Consent.contact_id == c.id).order_by(Consent.created_at.desc()))
        .scalars()
        .all()
    )
    memory = ctx.db.execute(
        select(ContactMemory).where(ContactMemory.contact_id == c.id)
    ).scalar_one_or_none()
    return ContactDetail(
        **row.model_dump(),
        notes=c.notes,
        custom=c.custom or {},
        events=[EventOut.model_validate(e) for e in events],
        consents=[ConsentOut.model_validate(x) for x in consents],
        memory=MemoryOut.model_validate(memory) if memory else None,
    )


@router.patch("/contacts/{contact_id}", response_model=ContactRow)
def update_contact(contact_id: uuid.UUID, body: ContactPatch, ctx: TenantContext = CanEdit):
    c = _get_contact(ctx, contact_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("phone"):
        changes["phone"] = _to_e164(ctx, changes["phone"])
    _check_refs(ctx, changes.get("company_id"), changes.get("stage_id"))
    if "email" in changes and changes["email"]:
        changes["email"] = changes["email"].lower()
    old_stage = c.stage_id
    for k, v in changes.items():
        setattr(c, k, clean(v) if isinstance(v, str) else v)
    if "stage_id" in changes and changes["stage_id"] != old_stage:
        stage = ctx.db.get(PipelineStage, changes["stage_id"]) if changes["stage_id"] else None
        add_event(ctx, c.id, "stage_changed", stage.name if stage else "")
    audit(ctx.db, ctx, "contact.updated", "contact", c.id, fields=sorted(changes))
    try:
        ctx.db.commit()
    except IntegrityError as exc:
        ctx.db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "duplicate"}) from exc
    return _rows(ctx, [c])[0]


@router.delete("/contacts/{contact_id}", status_code=204)
def delete_contact(contact_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    """PDPL right to erasure: removes the contact and everything linked to it (recording files too)."""
    c = _get_contact(ctx, contact_id)
    counts = erase_contact(ctx.db, ctx.org_id, c)
    audit(ctx.db, ctx, "contact.deleted", "contact", contact_id, counts=counts)
    ctx.db.commit()
    return Response(status_code=204)


@router.post("/contacts/{contact_id}/notes", response_model=EventOut, status_code=201)
def add_note(contact_id: uuid.UUID, body: NoteIn, ctx: TenantContext = CanEdit):
    _get_contact(ctx, contact_id)
    ev = ContactEvent(
        contact_id=contact_id, kind="note", body=clean(body.body) or "", meta={"by": ctx.user.email}
    )
    ctx.db.add(ev)
    ctx.db.commit()
    return ev


@router.post("/contacts/{contact_id}/consents", response_model=ConsentOut, status_code=201)
def add_consent(contact_id: uuid.UUID, body: ConsentIn, ctx: TenantContext = CanEdit):
    _get_contact(ctx, contact_id)
    consent = Consent(contact_id=contact_id, captured_at=datetime.now(UTC), **body.model_dump())
    ctx.db.add(consent)
    add_event(ctx, contact_id, f"consent_{body.status}", body.channel)
    audit(ctx.db, ctx, f"consent.{body.status}", "contact", contact_id, channel=body.channel)
    ctx.db.commit()
    return consent


@router.put("/contacts/{contact_id}/tags/{tag_id}", status_code=204)
def tag_contact(contact_id: uuid.UUID, tag_id: uuid.UUID, ctx: TenantContext = CanEdit):
    _get_contact(ctx, contact_id)
    if ctx.db.get(Tag, tag_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    exists = ctx.db.execute(
        select(ContactTag).where(ContactTag.contact_id == contact_id, ContactTag.tag_id == tag_id)
    ).first()
    if not exists:
        ctx.db.add(ContactTag(contact_id=contact_id, tag_id=tag_id))
        from app.automations.engine import emit  # Phase 3: "tag added -> ..."

        emit(
            ctx.db,
            ctx.org,
            "tag_added",
            contact_id,
            {"tag_id": str(tag_id)},
            dedupe=f"tag:{contact_id}:{tag_id}",
        )
        ctx.db.commit()
    return Response(status_code=204)


@router.delete("/contacts/{contact_id}/tags/{tag_id}", status_code=204)
def untag_contact(contact_id: uuid.UUID, tag_id: uuid.UUID, ctx: TenantContext = CanEdit):
    _get_contact(ctx, contact_id)
    link = ctx.db.execute(
        select(ContactTag).where(ContactTag.contact_id == contact_id, ContactTag.tag_id == tag_id)
    ).scalar_one_or_none()
    if link:
        ctx.db.delete(link)
        ctx.db.commit()
    return Response(status_code=204)


# ---------------- tags ----------------
@router.get("/tags", response_model=list[TagOut])
def list_tags(ctx: TenantContext = CanView):
    return ctx.db.execute(select(Tag).order_by(Tag.name)).scalars().all()


@router.post("/tags", response_model=TagOut, status_code=201)
def create_tag(body: TagIn, ctx: TenantContext = CanEdit):
    name = clean(body.name) or ""
    existing = ctx.db.execute(select(Tag).where(Tag.name == name)).scalar_one_or_none()
    if existing:
        return existing
    tag = Tag(name=name, color=body.color)
    ctx.db.add(tag)
    ctx.db.commit()
    return tag


@router.delete("/tags/{tag_id}", status_code=204)
def delete_tag(tag_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    tag = ctx.db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    ctx.db.delete(tag)
    ctx.db.commit()
    return Response(status_code=204)


# ---------------- DNC ----------------
@router.get("/dnc", response_model=list[DncOut])
def list_dnc(ctx: TenantContext = CanView):
    return ctx.db.execute(select(DncEntry).order_by(DncEntry.created_at.desc())).scalars().all()


@router.post("/dnc", response_model=DncOut, status_code=201)
def add_dnc(body: DncIn, ctx: TenantContext = CanEdit):
    phone = _to_e164(ctx, body.phone)
    entry = ctx.db.execute(select(DncEntry).where(DncEntry.phone == phone)).scalar_one_or_none()
    if entry:
        return entry
    entry = DncEntry(phone=phone, reason=clean(body.reason) or "", source="manual")
    ctx.db.add(entry)
    contact = ctx.db.execute(select(Contact).where(Contact.phone == phone)).scalar_one_or_none()
    if contact:
        add_event(ctx, contact.id, "dnc_added", entry.reason)
        # Honored immediately: queued campaign leads and callbacks for this person are cancelled.
        cancel_pending_for_contact(ctx.db, contact.id, "dnc")
    audit(ctx.db, ctx, "dnc.added", "dnc", phone)
    ctx.db.commit()
    return entry


@router.delete("/dnc/{entry_id}", status_code=204)
def remove_dnc(entry_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    entry = ctx.db.get(DncEntry, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    ctx.db.delete(entry)
    audit(ctx.db, ctx, "dnc.removed", "dnc", entry.phone)
    ctx.db.commit()
    return Response(status_code=204)


# ---------------- simple tables ----------------
router.include_router(
    crud_router(
        prefix="/pipeline/stages",
        model=PipelineStage,
        schema_in=StageIn,
        schema_out=StageOut,
        schema_patch=StagePatch,
        order_by=[PipelineStage.position, PipelineStage.created_at],
        tag="crm",
    )
)
router.include_router(
    crud_router(
        prefix="/companies",
        model=Company,
        schema_in=CompanyIn,
        schema_out=CompanyOut,
        schema_patch=CompanyPatch,
        order_by=[Company.name],
        tag="crm",
        write_role=Role.agent,
    )
)
router.include_router(
    crud_router(
        prefix="/deals",
        model=Deal,
        schema_in=DealIn,
        schema_out=DealOut,
        schema_patch=DealPatch,
        order_by=[Deal.created_at],
        tag="crm",
        write_role=Role.agent,
        refs={"contact_id": Contact, "stage_id": PipelineStage},
    )
)
