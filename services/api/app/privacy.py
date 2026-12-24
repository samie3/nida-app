"""PDPL tools (5.11) and sensitive mode (5.12).

* Export everything we hold about one person (JSON + CSV + their call recordings, in one zip).
* Erase a person: their contact row and everything linked to it (calls with transcripts, recordings on
  disk, messages, timeline, consents, memory, callbacks, deals). The Do-Not-Call entry is kept on
  purpose: the law requires honouring "don't call me", and keeping the bare number is how we do it.
* Sensitive mode per company (clinics, hospitals):
    - stricter retention: recordings AND transcripts are removed after `sensitive_retention_days`
      (default 30), whichever is shorter than the normal recording retention;
    - no transcript text in summaries or notifications: the after-call AI is told never to quote
      the customer or mention health details, and the contact timeline only shows the outcome;
      other features use `notification_text()` before putting call text in an e-mail/WhatsApp/report;
    - recording is OFF by default (`apply_sector_defaults`, `enable_sensitive_mode`);
    - masked fields: non-admins see phone numbers and e-mails masked (+9665•••••123, a•••@x.com)
      and do not see transcripts.

Export and erase find linked data automatically: every ORM model with a `contact_id` column is
included, so tables added later (messages, meetings…) are exported and erased without code changes.
"""

import csv
import io
import json
import logging
import uuid
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.calls import recordings
from app.models import ROLE_RANK, Base, Call, ComplianceSettings, Contact, DncEntry, Org, Role

log = logging.getLogger("nida.privacy")

SENSITIVE_SECTORS = ("clinic", "hospital")
MASK = "•"

# Extra instruction for the after-call AI when the company is in sensitive mode.
SENSITIVE_RULE = (
    "\nSENSITIVE MODE (health or other private data): in summary, next_step and facts never quote the "
    "customer, never name an illness, symptom, test, medicine, treatment or body part, and never repeat "
    "numbers such as ID or file numbers. Describe only the business outcome, e.g. 'Confirmed the "
    "appointment for Sunday' or 'Asked for a call back tomorrow'."
)


# ------------------------------------------------------------------ sensitive mode
def settings_row(db: Session, org_id: uuid.UUID) -> ComplianceSettings | None:
    return db.execute(
        select(ComplianceSettings).where(ComplianceSettings.org_id == org_id)
    ).scalar_one_or_none()


def is_sensitive(db: Session, org_id: uuid.UUID) -> bool:
    row = settings_row(db, org_id)
    return bool(row and row.sensitive_mode)


def enable_sensitive_mode(row: ComplianceSettings) -> None:
    """Turning sensitive mode on also switches recording off (an admin can turn it back on)."""
    row.sensitive_mode = True
    row.recording_enabled = False


def apply_sector_defaults(db: Session, org: Org, sector: str) -> None:
    """Clinics and hospitals start in sensitive mode with recording off."""
    if sector not in SENSITIVE_SECTORS:
        return
    row = settings_row(db, org.id)
    if row is None:
        row = ComplianceSettings(org_id=org.id)
        db.add(row)
    enable_sensitive_mode(row)
    db.flush()


def new_settings_defaults(row: ComplianceSettings, org: Org | None) -> None:
    """Called when an org's call rules are first created."""
    if org is not None and (org.sector or "") in SENSITIVE_SECTORS:
        enable_sensitive_mode(row)


def mask_phone(value: str | None) -> str | None:
    if not value:
        return value
    keep_start = 5 if value.startswith("+") else 3
    if len(value) <= keep_start + 3:
        return MASK * len(value)
    return value[:keep_start] + MASK * (len(value) - keep_start - 3) + value[-3:]


def mask_email(value: str | None) -> str | None:
    if not value or "@" not in value:
        return value
    name, _, domain = value.partition("@")
    return f"{name[:1]}{MASK * 3}@{domain}"


def should_mask(db: Session, org_id: uuid.UUID, role: str | Role) -> bool:
    """Sensitive companies: only admins and owners see full phone numbers, e-mails and transcripts."""
    return ROLE_RANK[Role(role)] < ROLE_RANK[Role.admin] and is_sensitive(db, org_id)


def mask_contact_rows(ctx, rows: list) -> list:
    if rows and should_mask(ctx.db, ctx.org_id, ctx.role):
        for r in rows:
            r.phone, r.email = mask_phone(r.phone), mask_email(r.email)
            if hasattr(r, "masked"):
                r.masked = True
    return rows


def mask_call_rows(ctx, rows: list) -> list:
    if rows and should_mask(ctx.db, ctx.org_id, ctx.role):
        for r in rows:
            r.remote_number = mask_phone(r.remote_number) or ""
            if hasattr(r, "transcript"):
                r.transcript = []
    return rows


def notification_text(db: Session, org_id: uuid.UUID, call: Call) -> str:
    """What a notification, daily report or e-mail may say about a call."""
    if is_sensitive(db, org_id):
        return ""  # outcome only; the reader opens the dashboard for details
    return call.summary or ""


def effective_retention(row: ComplianceSettings) -> tuple[int | None, int | None]:
    """(recording days, transcript days). Transcripts are only time-limited in sensitive mode."""
    rec = (
        row.recording_retention_days
        if row.recording_retention_days and row.recording_retention_days > 0
        else None
    )
    if not row.sensitive_mode:
        return rec, None
    strict = max(1, row.sensitive_retention_days or 30)
    return (min(rec, strict) if rec else strict), strict


def purge_sensitive_transcripts(now: datetime) -> int:
    """Sensitive companies: clear transcripts and summaries of calls older than the strict retention."""
    from app.db import SessionLocal
    from app.tenancy import scope_session

    count = 0
    with SessionLocal() as raw:
        rows = raw.execute(
            select(ComplianceSettings.org_id, ComplianceSettings.sensitive_retention_days).where(
                ComplianceSettings.sensitive_mode.is_(True)
            )
        ).all()
    for org_id, days in rows:
        cutoff = now - timedelta(days=max(1, days or 30))
        with scope_session(SessionLocal(), org_id) as db:
            for call in db.execute(
                select(Call).where(Call.ended_at < cutoff, Call.ai_status != "pending").limit(500)
            ).scalars():
                if call.transcript or call.summary:
                    call.transcript, call.summary = [], ""
                    flags = dict(call.flags or {})
                    flags["transcript_purged"] = True
                    call.flags = flags
                    count += 1
            db.commit()
    return count


# ------------------------------------------------------------------ export / erase
def contact_linked_models() -> list[type]:
    """Every mapped model with a `contact_id` column (found automatically)."""
    out = []
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        if "contact_id" in mapper.columns and hasattr(cls, "__tablename__"):
            out.append(cls)
    return sorted(out, key=lambda c: c.__tablename__)


SKIP_COLUMNS = {"embedding", "org_id"}


def _plain(value):
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes):
        return None
    return value


def row_dict(obj) -> dict:
    return {
        c.key: _plain(getattr(obj, c.key)) for c in obj.__mapper__.column_attrs if c.key not in SKIP_COLUMNS
    }


def collect(db: Session, contact: Contact) -> dict[str, list[dict]]:
    """Everything linked to one contact, table by table. `db` must be tenant-scoped."""
    data: dict[str, list[dict]] = {"contact": [row_dict(contact)]}
    if contact.company_id:
        from app.models import Company

        company = db.get(Company, contact.company_id)
        if company:
            data["company"] = [row_dict(company)]
    for model in contact_linked_models():
        rows = db.execute(select(model).where(model.contact_id == contact.id)).scalars().all()
        if rows:
            data[model.__tablename__] = [row_dict(r) for r in rows]
    if contact.phone:
        dnc = db.execute(select(DncEntry).where(DncEntry.phone == contact.phone)).scalars().all()
        if dnc:
            data["dnc_list"] = [row_dict(r) for r in dnc]
    return data


def _csv(rows: list[dict]) -> str:
    cols: list[str] = []
    for r in rows:
        cols += [k for k in r if k not in cols]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(
            {k: json.dumps(v, ensure_ascii=False) if isinstance(v, dict | list) else v for k, v in r.items()}
        )
    return "\ufeff" + buf.getvalue()  # BOM so Excel opens Arabic text correctly


def build_export_zip(
    db: Session, org_id: uuid.UUID, contact: Contact, exported_by: str
) -> tuple[bytes, dict]:
    data = collect(db, contact)
    counts = {k: len(v) for k, v in data.items()}
    readme = (
        "Personal data export (Saudi PDPL - right of access)\n"
        "تصدير البيانات الشخصية (نظام حماية البيانات الشخصية - حق الوصول)\n\n"
        f"Contact id: {contact.id}\nExported at (UTC): {clock.now().isoformat(timespec='seconds')}\n"
        f"Exported by: {exported_by}\n\n"
        "data.json  = everything in one file / كل البيانات في ملف واحد\n"
        "csv/*.csv  = one table per file (opens in Excel) / جدول لكل ملف\n"
        "recordings/*.wav = call recordings / تسجيلات المكالمات\n"
    )
    buf = io.BytesIO()
    recs = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", readme)
        z.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=2))
        for table, rows in data.items():
            z.writestr(f"csv/{table}.csv", _csv(rows))
        for call in data.get("calls", []):
            rel = call.get("recording_path")
            path = recordings.path_for(org_id, rel) if rel else None
            if path:
                z.write(path, f"recordings/{call['id']}.wav")
                recs += 1
    counts["recordings"] = recs
    return buf.getvalue(), counts


def erase_contact(db: Session, org_id: uuid.UUID, contact: Contact) -> dict:
    """Delete one person and everything linked to them. Returns counts (no personal data)."""
    counts: dict[str, int] = {}
    for model in contact_linked_models():
        n = len(db.execute(select(model.id).where(model.contact_id == contact.id)).all())
        if n:
            counts[model.__tablename__] = n
    files = 0
    for (rel,) in db.execute(
        select(Call.recording_path).where(Call.contact_id == contact.id, Call.recording_path.is_not(None))
    ).all():
        recordings.delete(org_id, rel)
        files += 1
    counts["recording_files"] = files
    # Rows the database would keep (SET NULL or no foreign key) still hold the person's data: delete them.
    for model in contact_linked_models():
        col = model.__table__.columns.get("contact_id")
        fk = next(iter(col.foreign_keys), None) if col is not None else None
        if fk is None or (fk.ondelete or "").upper() != "CASCADE":
            for row in db.execute(select(model).where(model.contact_id == contact.id)).scalars():
                db.delete(row)
    db.delete(contact)  # the database cascades the rest (calls, events, consents, memory, ...)
    db.flush()
    return counts
