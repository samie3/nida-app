"""Public, unauthenticated endpoints for the landing page: plans, sectors, demo/contact form."""

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field

from app.billing.plans import public_plans
from app.config import get_settings
from app.db import SessionLocal
from app.deps import client_ip
from app.models import DemoRequest
from app.ratelimit import RateLimiter
from app.routers.billing import PlanOut
from app.schemas import clean
from app.sector_templates import summary
from app.text import Text

router = APIRouter(prefix="/public", tags=["public"])
demo_limiter = RateLimiter(5, 3600, name="demo")


class DemoIn(BaseModel):
    name: Text = Field(min_length=1, max_length=200)
    company: str = Field(default="", max_length=200)
    email: EmailStr | None = None
    phone: str = Field(default="", max_length=32)
    sector: str = Field(default="", max_length=64)
    message: str = Field(default="", max_length=2000)
    locale: str = Field(default="ar", pattern="^(ar|en)$")
    website: str = Field(default="", max_length=200)  # honeypot


@router.get("/plans", response_model=list[PlanOut])
def plans():
    with SessionLocal() as db:
        rows = public_plans(db)
        db.commit()  # keep the seeded price list on first call
        return [PlanOut.model_validate(p) for p in rows]


@router.get("/sectors")
def sectors(locale: str = "ar"):
    return summary(locale)


@router.get("/config")
def public_config() -> dict:
    s = get_settings()
    return {"signup_enabled": s.signup_enabled, "vat_percent": s.vat_percent, "currency": s.billing_currency}


@router.post("/demo", status_code=201)
def demo_request(body: DemoIn, request: Request) -> dict:
    ip = client_ip(request) or "unknown"
    if demo_limiter.is_blocked(ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "rate_limited")
    demo_limiter.hit(ip)
    if body.website.strip():
        return {"ok": True}  # bot: pretend it worked, store nothing
    if not body.email and not body.phone.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "contact_required")
    with SessionLocal() as db:
        db.add(
            DemoRequest(
                name=clean(body.name) or "",
                company=clean(body.company) or "",
                email=(body.email or "").lower(),
                phone=clean(body.phone) or "",
                sector=clean(body.sector) or "",
                message=clean(body.message) or "",
                locale=body.locale,
                ip=ip,
            )
        )
        db.commit()
    return {"ok": True}
