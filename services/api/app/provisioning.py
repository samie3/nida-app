"""Create an organisation together with its starter rows."""

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.defaults import DEFAULT_PIPELINE, DEFAULT_PROVIDER_ORDER
from app.models import BusinessProfile, FeatureFlag, Org, PipelineStage, ProviderSetting, Role, User
from app.security import hash_password


def slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (base or "org")[:60] + "-" + uuid.uuid4().hex[:6]


def create_org(db: Session, *, name: str, locale: str = "ar") -> Org:
    s = get_settings()
    org = Org(name=name, slug=slugify(name), locale=locale, timezone=s.timezone)
    db.add(org)
    db.flush()
    db.add(BusinessProfile(org_id=org.id, name=name))
    for key, enabled in s.feature_defaults.items():
        db.add(FeatureFlag(org_id=org.id, key=key, enabled=enabled))
    for pos, (key, ar, en, won, lost) in enumerate(DEFAULT_PIPELINE):
        db.add(
            PipelineStage(
                org_id=org.id,
                key=key,
                name=ar if locale == "ar" else en,
                position=pos,
                is_won=won,
                is_lost=lost,
            )
        )
    for cap, providers in DEFAULT_PROVIDER_ORDER.items():
        for pos, p in enumerate(providers):
            db.add(ProviderSetting(org_id=org.id, capability=cap, provider=p, position=pos))
    db.flush()
    return org


def create_user(
    db: Session,
    *,
    org: Org,
    email: str,
    password: str,
    full_name: str = "",
    role: Role = Role.agent,
    platform_owner: bool = False,
    email_verified: bool = True,
) -> User:
    """Accounts made by an admin, the platform owner or the CLI are trusted (email counts as verified).
    Self-serve sign-up passes ``email_verified=False`` and verifies by email link."""
    user = User(
        org_id=org.id,
        email=email.strip().lower(),
        password_hash=hash_password(password),
        full_name=full_name,
        role=role.value,
        is_platform_owner=platform_owner,
        email_verified_at=datetime.now(UTC) if email_verified else None,
    )
    db.add(user)
    db.flush()
    return user


def any_user_exists(db: Session) -> bool:
    return db.execute(select(User.id).limit(1)).first() is not None
