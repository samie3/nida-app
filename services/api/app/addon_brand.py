"""The company's own name and website for the add-ons (no hard-coded business).

Read from the company's workspace profile (Business Workspace -> name, website), then the company name,
then the brand config (`BRAND_NAME`). An add-on setting the admin typed (e.g. a custom sender name) still
wins: the add-ons call `fill_brand` only for empty values.
"""

from __future__ import annotations

import threading
import time
import uuid
from urllib.parse import urlparse

_CACHE: dict[uuid.UUID, tuple[float, dict]] = {}
_LOCK = threading.Lock()
_TTL_S = 30.0


def domain_of(website: str) -> str:
    w = (website or "").strip()
    if not w:
        return ""
    host = urlparse(w if "://" in w else f"https://{w}").hostname or ""
    return host[4:] if host.startswith("www.") else host


def _fallback() -> dict:
    from app.config import get_settings

    name = get_settings().brand_name
    return {"name": name, "name_en": name, "website": "", "domain": ""}


def brand_for(db, org_id: uuid.UUID) -> dict:
    """Name/website of one company. `db` must be scoped to `org_id`."""
    from sqlalchemy import select

    from app.models import BusinessProfile, Org

    out = _fallback()
    org = db.get(Org, org_id)
    if org is not None and (org.name or "").strip():
        out["name"] = out["name_en"] = org.name.strip()
    prof = db.execute(select(BusinessProfile).where(BusinessProfile.org_id == org_id)).scalars().first()
    if prof is not None:
        if (prof.name or "").strip():
            out["name"] = out["name_en"] = prof.name.strip()
        website = (prof.website or "").strip()
        if website:
            out["website"] = website if "://" in website else f"https://{website}"
            out["domain"] = domain_of(website)
    return out


def current_brand() -> dict:
    """Brand of the company of the current request (cached briefly); brand config outside a request."""
    from app.addon_scope import _current_org

    org_id = _current_org.get()
    if org_id is None:
        return _fallback()
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(org_id)
        if hit and now - hit[0] < _TTL_S:
            return dict(hit[1])
    try:
        from app.db import SessionLocal
        from app.tenancy import scope_session

        with scope_session(SessionLocal(), org_id) as db:
            b = brand_for(db, org_id)
    except Exception:  # noqa: BLE001 (no DB: the brand config is a safe default)
        b = _fallback()
    with _LOCK:
        _CACHE[org_id] = (now, b)
    return dict(b)


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
