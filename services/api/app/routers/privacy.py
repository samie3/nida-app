"""PDPL (5.11) and sensitive mode (5.12): export / erase one person, sensitive-mode settings."""

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field

from app import clock, privacy
from app.audit import audit
from app.compliance.engine import get_settings
from app.deps import CanAdmin, CanView, TenantContext
from app.models import Contact

router = APIRouter(prefix="/privacy", tags=["privacy"])


class PrivacyOut(BaseModel):
    sensitive_mode: bool
    sensitive_retention_days: int
    recording_enabled: bool
    recording_retention_days: int
    effective_recording_days: int | None
    effective_transcript_days: int | None
    sector: str
    suggested: bool  # the company's sector is a clinic or hospital


class PrivacyPatch(BaseModel):
    sensitive_mode: bool | None = None
    sensitive_retention_days: int | None = Field(default=None, ge=1, le=365)


class EraseIn(BaseModel):
    # The admin types the word shown on screen; stops a stray click from erasing someone.
    confirm: str = Field(min_length=1, max_length=40)


def _out(ctx: TenantContext) -> PrivacyOut:
    s = get_settings(ctx.db)
    rec, tr = privacy.effective_retention(s)
    return PrivacyOut(
        sensitive_mode=s.sensitive_mode,
        sensitive_retention_days=s.sensitive_retention_days,
        recording_enabled=s.recording_enabled,
        recording_retention_days=s.recording_retention_days,
        effective_recording_days=rec,
        effective_transcript_days=tr,
        sector=ctx.org.sector or "",
        suggested=(ctx.org.sector or "") in privacy.SENSITIVE_SECTORS,
    )


@router.get("/settings", response_model=PrivacyOut)
def get_privacy(ctx: TenantContext = CanView):
    out = _out(ctx)
    ctx.db.commit()
    return out


@router.patch("/settings", response_model=PrivacyOut)
def patch_privacy(body: PrivacyPatch, ctx: TenantContext = CanAdmin):
    s = get_settings(ctx.db)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("sensitive_mode") is True and not s.sensitive_mode:
        privacy.enable_sensitive_mode(s)  # also switches recording off
    elif changes.get("sensitive_mode") is False:
        s.sensitive_mode = False
    if changes.get("sensitive_retention_days"):
        s.sensitive_retention_days = changes["sensitive_retention_days"]
    audit(ctx.db, ctx, "privacy.updated", "compliance_settings", s.id, **changes)
    ctx.db.commit()
    return _out(ctx)


def _contact(ctx: TenantContext, contact_id: uuid.UUID) -> Contact:
    c = ctx.db.get(Contact, contact_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return c


@router.get("/contacts/{contact_id}/summary")
def data_summary(contact_id: uuid.UUID, ctx: TenantContext = CanAdmin) -> dict:
    """How much we hold about this person (shown before export / erase)."""
    c = _contact(ctx, contact_id)
    data = privacy.collect(ctx.db, c)
    calls = data.get("calls", [])
    return {
        "tables": {k: len(v) for k, v in data.items()},
        "calls": len(calls),
        "recordings": sum(1 for x in calls if x.get("recording_path")),
        "on_dnc": "dnc_list" in data,
    }


@router.get("/contacts/{contact_id}/export")
def export_contact(contact_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    """PDPL right of access: one zip with data.json, one CSV per table and the call recordings."""
    c = _contact(ctx, contact_id)
    blob, counts = privacy.build_export_zip(ctx.db, ctx.org_id, c, ctx.user.email)
    audit(ctx.db, ctx, "contact.exported", "contact", c.id, counts=counts)
    ctx.db.commit()
    stamp = clock.now().strftime("%Y%m%d-%H%M")  # UTC, same as the readme inside
    return Response(
        content=blob,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="personal-data-{str(c.id)[:8]}-{stamp}.zip"'},
    )


@router.post("/contacts/{contact_id}/erase")
def erase(contact_id: uuid.UUID, body: EraseIn, ctx: TenantContext = CanAdmin) -> dict:
    """PDPL right to erasure: the person, their calls, transcripts, recordings, messages and timeline."""
    if body.confirm.strip().upper() not in ("ERASE", "حذف"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "confirm_word_mismatch")
    c = _contact(ctx, contact_id)
    counts = privacy.erase_contact(ctx.db, ctx.org_id, c)
    audit(ctx.db, ctx, "contact.erased", "contact", contact_id, counts=counts)
    ctx.db.commit()
    return {"erased": True, "counts": counts}
