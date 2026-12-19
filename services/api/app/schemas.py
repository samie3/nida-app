"""Shared Pydantic helpers."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import Role
from app.security import MIN_PASSWORD_LENGTH


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def clean(v: str | None) -> str | None:
    """Trim whitespace and strip control characters from free text."""
    if v is None:
        return None
    return "".join(ch for ch in v if ch == "\n" or ch == "\t" or ord(ch) >= 32).strip()


class PasswordMixin(BaseModel):
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class UserOut(ORM):
    id: uuid.UUID
    email: str
    full_name: str
    role: Role
    is_platform_owner: bool
    is_active: bool
    locale: str | None
    last_login_at: datetime | None = None
    email_verified_at: datetime | None = None


class OrgOut(ORM):
    id: uuid.UUID
    name: str
    slug: str
    locale: str
    timezone: str
    is_active: bool
    sector: str = ""
    onboarding_completed_at: datetime | None = None


class AccountOut(BaseModel):
    """Extra facts the dashboard needs on every page (banners, wizard, nav)."""

    subscription_status: str = "none"  # trialing | active | past_due | canceled | expired | none
    plan_code: str | None = None
    trial_ends_at: datetime | None = None
    trial_days_left: int | None = None
    current_period_end: datetime | None = None
    onboarding_step: str = "done"
    needs_onboarding: bool = False
    email_verified: bool = True
    is_suspended: bool = False


class MeOut(BaseModel):
    user: UserOut
    org: OrgOut
    account: AccountOut = AccountOut()


class NewUser(PasswordMixin):
    email: EmailStr
    full_name: str = Field(default="", max_length=200)
    role: Role = Role.agent

    @field_validator("full_name")
    @classmethod
    def _clean(cls, v: str) -> str:
        return clean(v) or ""
