"""Business Workspace: profile, products & services, instructions, team."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

import phonenumbers
from fastapi import APIRouter
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select

from app.audit import audit
from app.crud import crud_router
from app.deps import CanAdmin, CanView, TenantContext
from app.models import BusinessProfile, Instruction, ProductService, TeamMember
from app.schemas import ORM, clean
from app.services.phone import normalize_phone

router = APIRouter(prefix="/workspace", tags=["workspace"])


# ---------- profile ----------
class ProfileIn(BaseModel):
    name: str = Field(default="", max_length=200)
    sector: str = Field(default="", max_length=64)
    description: str = Field(default="", max_length=5000)
    tone: str = Field(default="", max_length=200)
    website: str = Field(default="", max_length=300)
    phone: str = Field(default="", max_length=32)
    hours: dict = Field(default_factory=dict)
    locations: list[str] = Field(default_factory=list, max_length=50)
    # Country for numbers typed without a country code; omitted = keep the current one.
    phone_region: str | None = Field(default=None, min_length=2, max_length=2)

    @field_validator("phone_region")
    @classmethod
    def _region(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.upper()
        if v not in phonenumbers.SUPPORTED_REGIONS:
            raise ValueError("invalid_region")
        return v

    @field_validator("name", "sector", "description", "tone", "website", "phone")
    @classmethod
    def _clean(cls, v: str) -> str:
        return clean(v) or ""


class ProfileOut(ProfileIn, ORM):
    updated_at: datetime


@router.get("/profile", response_model=ProfileOut)
def get_profile(ctx: TenantContext = CanView):
    profile = ctx.db.execute(select(BusinessProfile)).scalar_one_or_none()
    if profile is None:  # orgs created before the profile existed
        profile = BusinessProfile(name=ctx.org.name)
        ctx.db.add(profile)
        ctx.db.commit()
    return profile


@router.put("/profile", response_model=ProfileOut)
def put_profile(body: ProfileIn, ctx: TenantContext = CanAdmin):
    profile = ctx.db.execute(select(BusinessProfile)).scalar_one_or_none() or BusinessProfile()
    for k, v in body.model_dump().items():
        if k == "phone_region" and v is None:
            continue
        setattr(profile, k, v)
    if body.phone:
        profile.phone = normalize_phone(body.phone, profile.phone_region or None) or body.phone
    ctx.db.add(profile)
    audit(ctx.db, ctx, "business_profile.updated", "business_profile")
    ctx.db.commit()
    return profile


# ---------- products & services ----------
class Faq(BaseModel):
    q: str = Field(max_length=500)
    a: str = Field(max_length=2000)


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    price_sar: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    offers: str = Field(default="", max_length=2000)
    faqs: list[Faq] = Field(default_factory=list, max_length=50)
    is_active: bool = True


class ProductPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    price_sar: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    offers: str | None = Field(default=None, max_length=2000)
    faqs: list[Faq] | None = Field(default=None, max_length=50)
    is_active: bool | None = None


class ProductOut(ORM):
    id: uuid.UUID
    name: str
    description: str
    price_sar: Decimal | None
    offers: str
    faqs: list[Faq]
    is_active: bool


# ---------- instructions ----------
InstructionKind = Literal["must_say", "must_not_say", "goal", "general"]


class InstructionIn(BaseModel):
    kind: InstructionKind = "general"
    title: str = Field(default="", max_length=200)
    body: str = Field(min_length=1, max_length=5000)
    is_active: bool = True


class InstructionPatch(BaseModel):
    kind: InstructionKind | None = None
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, min_length=1, max_length=5000)
    is_active: bool | None = None


class InstructionOut(InstructionIn, ORM):
    id: uuid.UUID


# ---------- team (humans for transfers) ----------
def _valid_phone(v: str) -> str:
    if not v:
        return ""
    e164 = normalize_phone(v)
    if not e164:
        raise ValueError("invalid_phone")
    return e164


class TeamIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    title: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=32)
    email: EmailStr | Literal[""] = ""
    hours: dict = Field(default_factory=dict)
    accepts_transfers: bool = True

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        return _valid_phone(v)


class TeamPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    title: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | Literal[""] | None = None
    hours: dict | None = None
    accepts_transfers: bool | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return None if v is None else _valid_phone(v)


class TeamOut(ORM):
    id: uuid.UUID
    name: str
    title: str
    phone: str
    email: str
    hours: dict
    accepts_transfers: bool


router.include_router(
    crud_router(
        prefix="/products",
        model=ProductService,
        schema_in=ProductIn,
        schema_out=ProductOut,
        schema_patch=ProductPatch,
        order_by=[ProductService.created_at],
        tag="workspace",
    )
)
router.include_router(
    crud_router(
        prefix="/instructions",
        model=Instruction,
        schema_in=InstructionIn,
        schema_out=InstructionOut,
        schema_patch=InstructionPatch,
        order_by=[Instruction.created_at],
        tag="workspace",
    )
)
router.include_router(
    crud_router(
        prefix="/team",
        model=TeamMember,
        schema_in=TeamIn,
        schema_out=TeamOut,
        schema_patch=TeamPatch,
        order_by=[TeamMember.created_at],
        tag="workspace",
    )
)
