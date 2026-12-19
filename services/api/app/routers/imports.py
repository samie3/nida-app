"""Lead import (Excel / CSV / pasted text): preview with smart column matching, then commit.

Stateless: the browser sends the same file (or text) to /preview and /commit,
so nothing half-imported is ever stored on the server.
"""

import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import func, select

from app.audit import audit
from app.config import get_settings
from app.deps import CanEdit, CanView, TenantContext
from app.models import (
    Company,
    Consent,
    Contact,
    ContactEvent,
    ContactTag,
    DncEntry,
    ImportJob,
    PipelineStage,
    Tag,
)
from app.schemas import ORM
from app.services import importer
from app.services.importer import FIELDS, Lead, Table

router = APIRouter(prefix="/imports", tags=["imports"])


class PreviewOut(BaseModel):
    source: str
    headers: list[str]
    sample: list[list[str]]
    row_count: int
    has_header: bool
    mapping: dict[str, str]
    fields: list[str]


class CommitOut(BaseModel):
    job_id: uuid.UUID
    total_rows: int
    created: int
    updated: int
    merged_in_file: int
    skipped_empty: int
    invalid_phones: int
    with_consent: int
    on_dnc: int
    errors: list[dict]


class JobOut(ORM):
    id: uuid.UUID
    source: str
    filename: str
    status: str
    stats: dict
    created_at: datetime


async def _read_input(file: UploadFile | None, text: str | None) -> tuple[str, str, Table]:
    s = get_settings()
    try:
        if file is not None and file.filename:
            data = await file.read(s.max_upload_mb * 1024 * 1024 + 1)
            if len(data) > s.max_upload_mb * 1024 * 1024:
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "file_too_large")
            source, table = importer.parse_upload(file.filename, data)
            return source, file.filename[:300], table
        if text and text.strip():
            if len(text) > s.max_upload_mb * 1024 * 1024:
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "file_too_large")
            return "paste", "", importer.parse_text(text)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no_input")


@router.post("/preview", response_model=PreviewOut)
async def preview(
    file: UploadFile | None = File(None), text: str | None = Form(None), ctx: TenantContext = CanEdit
):
    source, _, table = await _read_input(file, text)
    if not table.headers:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "empty_file")
    return PreviewOut(
        source=source,
        headers=table.headers,
        sample=table.rows[:5],
        row_count=len(table.rows),
        has_header=table.has_header,
        mapping=importer.suggest_mapping(table),
        fields=FIELDS,
    )


def _chunks(items: list, n: int = 1000):
    for i in range(0, len(items), n):
        yield items[i : i + n]


@router.post("/commit", response_model=CommitOut)
async def commit(
    file: UploadFile | None = File(None),
    text: str | None = Form(None),
    mapping: str = Form(...),
    source_label: str = Form("", max_length=64),
    tag: str = Form("", max_length=64),
    ctx: TenantContext = CanEdit,
):
    source, filename, table = await _read_input(file, text)
    try:
        cols = json.loads(mapping)
        assert isinstance(cols, dict) and all(
            isinstance(k, str) and v in FIELDS + [""] for k, v in cols.items()
        )
    except (ValueError, AssertionError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_mapping") from exc
    if "phone" not in cols.values() and "email" not in cols.values():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "phone_or_email_column_required")
    return commit_table(
        ctx, table, cols, source=source, filename=filename, source_label=source_label, tag=tag
    )


def commit_table(
    ctx: TenantContext,
    table: Table,
    cols: dict[str, str],
    *,
    source: str,
    filename: str = "",
    source_label: str = "",
    tag: str = "",
) -> CommitOut:
    """Write prepared leads into the CRM (also used by Google Sheets / Google Contacts import)."""
    prepared = importer.prepare(table, cols, get_settings().default_country)
    leads = prepared.leads
    db = ctx.db
    now = datetime.now(UTC)
    label = (source_label or "").strip() or f"import:{source}"
    extra_tag = (tag or "").strip()

    # --- load what already exists (one query per 1,000 keys) ---
    phones = [lead.phone for lead in leads if lead.phone]
    emails = [lead.email for lead in leads if lead.email]
    by_phone: dict[str, Contact] = {}
    by_email: dict[str, Contact] = {}
    for chunk in _chunks(phones):
        for c in db.execute(select(Contact).where(Contact.phone.in_(chunk))).scalars():
            by_phone[c.phone] = c
    for chunk in _chunks(emails):
        for c in db.execute(select(Contact).where(Contact.email.in_(chunk))).scalars():
            by_email[c.email] = c
    for c in list(by_phone.values()):
        if c.email:
            by_email.setdefault(c.email, c)
    for c in list(by_email.values()):
        if c.phone:
            by_phone.setdefault(c.phone, c)

    companies = {name.lower(): cid for cid, name in db.execute(select(Company.id, Company.name)).all()}
    tags = {t.name: t for t in db.execute(select(Tag)).scalars()}
    first_stage = db.execute(select(PipelineStage).order_by(PipelineStage.position)).scalars().first()
    consented = set(db.execute(select(Consent.contact_id).where(Consent.status == "granted")).scalars())
    dnc = set(db.execute(select(DncEntry.phone)).scalars())

    def company_id(name: str):
        if not name:
            return None
        key = name.lower()
        if key not in companies:
            comp = Company(name=name[:200])
            db.add(comp)
            db.flush()
            companies[key] = comp.id
        return companies[key]

    def tag_obj(name: str) -> Tag:
        name = name[:64]
        if name not in tags:
            t = Tag(name=name)
            db.add(t)
            db.flush()
            tags[name] = t
        return tags[name]

    created = updated = with_consent = on_dnc = 0
    new_ids: list[uuid.UUID] = []  # Phase 3: "contact_created" automations
    new_tag_links: list[tuple[uuid.UUID, uuid.UUID]] = []
    tag_links: set[tuple[uuid.UUID, uuid.UUID]] = (
        {(r[0], r[1]) for r in db.execute(select(ContactTag.contact_id, ContactTag.tag_id))}
        if leads
        else set()
    )

    for lead in leads:
        contact = (by_phone.get(lead.phone) if lead.phone else None) or (
            by_email.get(lead.email) if lead.email else None
        )
        if contact is None:
            contact = Contact(
                full_name=lead.full_name,
                phone=lead.phone,
                email=lead.email,
                city=lead.city,
                notes=lead.notes,
                source=lead.source or label,
                custom=lead.custom,
                company_id=company_id(lead.company),
                stage_id=first_stage.id if first_stage else None,
                owner_user_id=ctx.user.id,
            )
            db.add(contact)
            db.flush()
            created += 1
            new_ids.append(contact.id)
            db.add(
                ContactEvent(
                    contact_id=contact.id,
                    kind="imported",
                    title=filename or source,
                    meta={"by": ctx.user.email, "rows": lead.row_numbers[:10]},
                )
            )
        else:
            _merge_existing(contact, lead, by_phone, by_email, company_id)
            updated += 1
            db.add(
                ContactEvent(
                    contact_id=contact.id,
                    kind="merged",
                    title=filename or source,
                    meta={"by": ctx.user.email, "rows": lead.row_numbers[:10]},
                )
            )
        if contact.phone:
            by_phone[contact.phone] = contact
        if contact.email:
            by_email[contact.email] = contact
        for name in lead.tags + ([extra_tag] if extra_tag else []):
            t = tag_obj(name)
            if (contact.id, t.id) not in tag_links:
                db.add(ContactTag(contact_id=contact.id, tag_id=t.id))
                tag_links.add((contact.id, t.id))
                new_tag_links.append((contact.id, t.id))
        if lead.consent is True and contact.id not in consented:
            db.add(
                Consent(
                    contact_id=contact.id,
                    channel="all",
                    status="granted",
                    source=(lead.consent_source or label)[:120],
                    captured_at=now,
                    proof=f"Imported from {filename or 'pasted text'} ({lead.consent_raw}) "
                    f"by {ctx.user.email} on {now:%Y-%m-%d}"[:2000],
                )
            )
            consented.add(contact.id)
        if contact.id in consented:
            with_consent += 1
        if contact.phone and contact.phone in dnc:
            on_dnc += 1

    stats = {
        "total_rows": prepared.total_rows,
        "created": created,
        "updated": updated,
        "merged_in_file": prepared.merged_in_file,
        "skipped_empty": prepared.skipped_empty,
        "invalid_phones": prepared.invalid_phones,
        "with_consent": with_consent,
        "on_dnc": on_dnc,
    }
    from app.automations.engine import emit, has_automations

    for cid in new_ids if has_automations(db, "contact_created") else []:
        emit(db, ctx.org, "contact_created", cid, {"source": label}, dedupe=f"created:{cid}", now=now)
    for cid, tid in new_tag_links if has_automations(db, "tag_added") else []:
        emit(db, ctx.org, "tag_added", cid, {"tag_id": str(tid)}, dedupe=f"tag:{cid}:{tid}", now=now)
    job = ImportJob(source=source, filename=filename, status="done", mapping=cols, stats=stats)
    db.add(job)
    db.flush()
    audit(db, ctx, "import.completed", "import_job", job.id, **stats)
    db.commit()
    return CommitOut(job_id=job.id, errors=prepared.errors, **stats)


def _merge_existing(contact: Contact, lead: Lead, by_phone, by_email, company_id) -> None:
    """Fill blanks only: never overwrite what the team already typed."""
    if not contact.full_name and lead.full_name:
        contact.full_name = lead.full_name
    if not contact.phone and lead.phone and lead.phone not in by_phone:
        contact.phone = lead.phone
    if not contact.email and lead.email and lead.email not in by_email:
        contact.email = lead.email
    if not contact.city and lead.city:
        contact.city = lead.city
    if not contact.company_id and lead.company:
        contact.company_id = company_id(lead.company)
    if lead.notes and lead.notes not in (contact.notes or ""):
        contact.notes = ((contact.notes or "") + "\n" + lead.notes).strip()[:5000]
    if lead.custom:
        contact.custom = {**lead.custom, **(contact.custom or {})}


@router.get("", response_model=list[JobOut])
def list_jobs(ctx: TenantContext = CanView):
    return ctx.db.execute(select(ImportJob).order_by(ImportJob.created_at.desc()).limit(20)).scalars().all()


@router.get("/fields")
def fields(ctx: TenantContext = CanView) -> dict:
    total = ctx.db.execute(select(func.count()).select_from(Contact)).scalar_one()
    return {"fields": FIELDS, "contacts": total}
