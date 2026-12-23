"""Onboarding wizard: pick a sector (pre-fills the Business Workspace), business basics, finish."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.audit import audit
from app.deps import CanAdmin, CanView, TenantContext
from app.models import BusinessProfile, Instruction, ProductService
from app.schemas import clean
from app.sector_templates import SECTORS, summary
from app.text import Text

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


class SectorIn(BaseModel):
    sector: str = Field(max_length=64)


class BusinessIn(BaseModel):
    name: Text = Field(min_length=1, max_length=200)
    phone: str = Field(default="", max_length=32)
    website: str = Field(default="", max_length=300)
    city: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=5000)
    # Optional extras from the magic fill (None = keep what is saved).
    tone: str | None = Field(default=None, max_length=200)
    hours: dict | None = None
    locations: list[str] | None = Field(default=None, max_length=50)


def _profile(ctx: TenantContext) -> BusinessProfile:
    prof = ctx.db.execute(select(BusinessProfile)).scalars().first()
    if prof is None:
        prof = BusinessProfile(org_id=ctx.org_id, name=ctx.org.name)
        ctx.db.add(prof)
        ctx.db.flush()
    return prof


def _state(ctx: TenantContext) -> dict:
    lang = "ar" if ctx.org.locale == "ar" else "en"
    prof = _profile(ctx)
    services = ctx.db.execute(select(ProductService).order_by(ProductService.created_at)).scalars().all()
    instructions = ctx.db.execute(select(Instruction).order_by(Instruction.created_at)).scalars().all()
    ob = ctx.org.onboarding or {}
    return {
        "step": ob.get("step", "sector"),
        "sector": ctx.org.sector,
        "completed": ctx.org.onboarding_completed_at is not None,
        "sectors": summary(lang),
        "business": {
            "name": prof.name,
            "phone": prof.phone,
            "website": prof.website,
            "city": (prof.locations or [""])[0] if prof.locations else "",
            "description": prof.description,
        },
        "services": [
            {
                "id": str(p.id),
                "name": p.name,
                "price_sar": float(p.price_sar) if p.price_sar is not None else None,
                "faqs": len(p.faqs or []),
            }
            for p in services
        ],
        "instructions": [{"id": str(i.id), "kind": i.kind, "title": i.title} for i in instructions],
    }


@router.get("")
def get_state(ctx: TenantContext = CanView) -> dict:
    return _state(ctx)


def apply_sector(db, org, sector: str) -> None:
    """Add a sector's example services + instructions. Choosing again swaps the examples it added
    (never the company's own items). `db` must be scoped to `org` or be a plain session for it."""
    pack = SECTORS.get(sector)
    if pack is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_sector")
    lang = "ar" if org.locale == "ar" else "en"
    ob = dict(org.onboarding or {})
    for model, key in ((ProductService, "template_services"), (Instruction, "template_instructions")):
        for raw_id in ob.get(key, []):
            row = db.get(model, uuid.UUID(raw_id))
            if row is not None and row.org_id == org.id:
                db.delete(row)
    db.flush()
    service_ids, instruction_ids = [], []
    for svc in pack["services"]:
        row = ProductService(
            org_id=org.id,
            name=svc["name"][lang],
            description=svc["description"][lang],
            price_sar=Decimal(str(svc["price"])) if svc["price"] is not None else None,
            faqs=[{"q": f["q"][lang], "a": f["a"][lang]} for f in svc["faqs"]],
        )
        db.add(row)
        db.flush()
        service_ids.append(str(row.id))
    for ins in pack["instructions"]:
        row = Instruction(org_id=org.id, kind=ins["kind"], title=ins["title"][lang], body=ins["body"][lang])
        db.add(row)
        db.flush()
        instruction_ids.append(str(row.id))
    prof = db.execute(select(BusinessProfile).where(BusinessProfile.org_id == org.id)).scalars().first()
    if prof is None:
        prof = BusinessProfile(org_id=org.id, name=org.name)
        db.add(prof)
        db.flush()
    prof.sector = sector
    if not prof.tone:
        prof.tone = pack["tone"][lang]
    org.sector = sector
    from app.privacy import apply_sector_defaults

    apply_sector_defaults(db, org, sector)  # 5.12: clinics/hospitals start in sensitive mode
    ob.update(
        step="business",
        sector=sector,
        template_services=service_ids,
        template_instructions=instruction_ids,
    )
    org.onboarding = ob


@router.post("/sector")
def choose_sector(body: SectorIn, ctx: TenantContext = CanAdmin) -> dict:
    """Apply a sector starter pack. Choosing again swaps the examples it added (never your own items)."""
    apply_sector(ctx.db, ctx.org, body.sector)
    audit(ctx.db, ctx, "onboarding.sector", "org", ctx.org_id, sector=body.sector)
    ctx.db.commit()
    return _state(ctx)


@router.put("/business")
def save_business(body: BusinessIn, ctx: TenantContext = CanAdmin) -> dict:
    prof = _profile(ctx)
    prof.name = clean(body.name) or prof.name
    prof.phone = clean(body.phone) or ""
    prof.website = clean(body.website) or ""
    prof.description = clean(body.description) or prof.description
    if body.tone is not None:
        prof.tone = clean(body.tone) or prof.tone
    if body.hours is not None:
        prof.hours = body.hours
    if body.locations is not None:
        prof.locations = [x for x in (clean(v) or "" for v in body.locations) if x][:50]
    city = clean(body.city) or ""
    if city and (not prof.locations or prof.locations[0] != city):
        rest = list(prof.locations or [])[1:]
        prof.locations = [city, *rest]
    ob = dict(ctx.org.onboarding or {})
    ob["step"] = "review"
    ctx.org.onboarding = ob
    audit(ctx.db, ctx, "onboarding.business", "org", ctx.org_id)
    ctx.db.commit()
    return _state(ctx)


@router.post("/complete")
def complete(ctx: TenantContext = CanAdmin) -> dict:
    ob = dict(ctx.org.onboarding or {})
    ob["step"] = "done"
    ctx.org.onboarding = ob
    if ctx.org.onboarding_completed_at is None:
        ctx.org.onboarding_completed_at = datetime.now(UTC)
    audit(ctx.db, ctx, "onboarding.completed", "org", ctx.org_id)
    ctx.db.commit()
    return _state(ctx)
