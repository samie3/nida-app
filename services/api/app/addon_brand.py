"""The company's own name, website, products and agent for the add-ons (no hard-coded business).

Read from the company's workspace profile (Business Workspace -> name, website, description, tone, hours,
locations), then the company name, then the brand config (`BRAND_NAME`). `company_kit` adds the company's
active products/services (name, description, price) and its first active Agent Studio agent (name, tone).
An add-on setting the admin typed (e.g. a custom sender name, an offer line) still wins: the add-ons fill
only empty values. A company with no products gets neutral wording (no prices, no business names).

Earlier builds wrote sample sales text (another business's offer, agent name, keywords) into each
company's saved add-on settings as "defaults". `is_legacy_sample` spots those values so they are read as
empty (= use the company's own data) instead of winning over it.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from decimal import Decimal
from urllib.parse import urlparse

_CACHE: dict[uuid.UUID, tuple[float, dict]] = {}
_KIT_CACHE: dict[uuid.UUID, tuple[float, dict]] = {}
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
        _KIT_CACHE.clear()


# ---------------- products / agent / profile ("company kit") ----------------
SETUP_HREF = "/workspace?tab=products"  # Business Workspace -> Services (locale added by the web app)
PROFILE_HREF = "/workspace"  # Business Workspace -> Profile
AGENT_HREF = "/agent-studio"
_MAX_PRODUCTS = 50
_MAX_KEYWORDS = 40

# Words too common to tell one business from another.
_STOP = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "your",
    "our",
    "you",
    "per",
    "plus",
    "package",
    "service",
    "services",
    "of",
    "to",
    "in",
    "on",
    "a",
    "an",
    "or",
    "by",
    "من",
    "في",
    "على",
    "مع",
    "الى",
    "إلى",
    "عن",
    "او",
    "أو",
    "و",
    "لكل",
    "خدمة",
    "خدمات",
    "باقة",
    "الباقة",
}
_TOKEN_RE = re.compile(r"[\w\u0600-\u06FF]+", re.UNICODE)


def _price(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v if not isinstance(v, Decimal) else float(v))
    except (TypeError, ValueError):
        return None
    return f if f >= 0 else None


def format_price(v: float) -> str:
    """150.0 -> "150", 99.5 -> "99.5" (spoken the everyday way, the caller adds ريال / SAR)."""
    return str(int(v)) if float(v).is_integer() else f"{v:.2f}".rstrip("0").rstrip(".")


def keywords_from(*texts: str) -> list[str]:
    """Distinct lowercase words (3+ letters, no filler words) from the given texts, in order."""
    out: list[str] = []
    seen: set[str] = set()
    for t in texts:
        for tok in _TOKEN_RE.findall((t or "").lower()):
            if len(tok) < 3 or tok.isdigit() or tok in _STOP or tok in seen:
                continue
            seen.add(tok)
            out.append(tok)
    return out


def _empty_kit(brand: dict) -> dict:
    return {
        **brand,
        "description": "",
        "tone": "",
        "sector": "",
        "hours": {},
        "locations": [],
        "products": [],
        "has_products": False,
        "price_from": None,
        "agent_name": "",
        "agent_tone": "",
        "has_agent": False,
        "keywords": [],
        "offer_ar": "",
        "offer_en": "",
        "setup_href": SETUP_HREF,
        "agent_href": AGENT_HREF,
        "profile_href": PROFILE_HREF,
    }


def _first_sentence(text: str, limit: int = 160) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t:
        return ""
    first = re.split(r"(?<=[.!؟?\n])\s", t, maxsplit=1)[0].strip()
    if len(first) > limit:
        first = first[: limit - 1].rsplit(" ", 1)[0].rstrip("،,;:-") + "…"
    return first


def _offers(products: list[dict], description: str, price_from: float | None) -> tuple[str, str]:
    if products:
        names = [p["name"] for p in products[:3]]
        ar = "، ".join(names)
        en = ", ".join(names)
        if price_from is not None and price_from > 0:
            ar += f" (تبدأ من {format_price(price_from)} ريال)"
            en += f" (from {format_price(price_from)} SAR)"
        return ar, en
    d = _first_sentence(description)
    return d, d


def kit_for(db, org_id: uuid.UUID) -> dict:
    """Everything the add-ons may say about one company. `db` must be scoped to `org_id`."""
    from sqlalchemy import select

    from app.models import Agent, BusinessProfile, ProductService

    kit = _empty_kit(brand_for(db, org_id))
    prof = db.execute(select(BusinessProfile).where(BusinessProfile.org_id == org_id)).scalars().first()
    if prof is not None:
        kit["description"] = (prof.description or "").strip()
        kit["tone"] = (prof.tone or "").strip()
        kit["sector"] = (prof.sector or "").strip()
        kit["hours"] = prof.hours if isinstance(prof.hours, dict) else {}
        locs = prof.locations if isinstance(prof.locations, list) else []
        kit["locations"] = [
            str(x.get("name") or x.get("address") or "").strip() if isinstance(x, dict) else str(x).strip()
            for x in locs
        ]
        kit["locations"] = [x for x in kit["locations"] if x]
    rows = (
        db.execute(
            select(ProductService)
            .where(ProductService.org_id == org_id, ProductService.is_active.is_(True))
            .order_by(ProductService.created_at, ProductService.name)
            .limit(_MAX_PRODUCTS)
        )
        .scalars()
        .all()
    )
    products: list[dict] = []
    for i, r in enumerate(rows, 1):
        name = (r.name or "").strip()
        if not name:
            continue
        price = _price(r.price_sar)
        products.append(
            {
                "id": str(r.id),
                "sku": f"P-{i:02d}",
                "name": name,
                "name_ar": name,
                "description": (r.description or "").strip(),
                "offers": (r.offers or "").strip(),
                "price_sar": price if price is not None else 0,
                "price_known": price is not None,
                "unit": "",
                "keywords": keywords_from(name, r.description or "")[:12] or [name.lower()],
            }
        )
    kit["products"] = products
    kit["has_products"] = bool(products)
    prices = [p["price_sar"] for p in products if p["price_known"] and p["price_sar"] > 0]
    kit["price_from"] = min(prices) if prices else None
    agent = (
        db.execute(
            select(Agent).where(Agent.org_id == org_id, Agent.is_active.is_(True)).order_by(Agent.created_at)
        )
        .scalars()
        .first()
    )
    if agent is not None and (agent.name or "").strip():
        kit["agent_name"] = agent.name.strip()
        kit["agent_tone"] = _first_sentence(agent.persona or "", 200)
        kit["has_agent"] = True
    names = [p["name"].lower() for p in products]
    kit["keywords"] = list(
        dict.fromkeys(names + keywords_from(*(p["name"] + " " + p["description"] for p in products)))
    )[:_MAX_KEYWORDS]
    kit["offer_ar"], kit["offer_en"] = _offers(products, kit["description"], kit["price_from"])
    return kit


def current_kit() -> dict:
    """Kit of the company of the current request (cached briefly); neutral (brand config only) outside."""
    from app.addon_scope import _current_org

    org_id = _current_org.get()
    if org_id is None:
        return _empty_kit(_fallback())
    now = time.monotonic()
    with _LOCK:
        hit = _KIT_CACHE.get(org_id)
        if hit and now - hit[0] < _TTL_S:
            return _copy(hit[1])
    try:
        from app.db import SessionLocal
        from app.tenancy import scope_session

        with scope_session(SessionLocal(), org_id) as db:
            k = kit_for(db, org_id)
    except Exception:  # noqa: BLE001 (no DB: neutral wording is a safe default)
        k = _empty_kit(_fallback())
    with _LOCK:
        _KIT_CACHE[org_id] = (now, k)
    return _copy(k)


def safe_kit() -> dict:
    """`current_kit` that never raises (add-on engines also run outside the API, e.g. in tests)."""
    try:
        return current_kit()
    except Exception:  # noqa: BLE001
        return _empty_kit({"name": "", "name_en": "", "website": "", "domain": ""})


def _copy(k: dict) -> dict:
    import copy

    return copy.deepcopy(k)


# ---------------- sample text earlier builds saved as "defaults" ----------------
# Fingerprints (sha256, first 24 hex) of the sample sales text the add-ons used to ship and save into every
# company's settings. Only fingerprints are kept so no other business's wording stays in the product.
_LEGACY_TEXT = {
    "06858f80517a8cb45f7cab0c",
    "298a139798505ca7ae099bc7",
    "46bb48ae4ad059bac6a5df3d",
    "8ebe0435314dd63f196a9bc0",
    "9e9a48998114440ccd589e67",
    "9f4c5e27a570d49f0500598b",
    "a4c7f7ec236f354ae69508c4",
    "cbc2f4d1cde0058d8b85802d",
    "ef20d999ec2b686347f2cf46",
}
_LEGACY_LISTS = {
    "85208cb4106f23744e4140c4",  # social outreach keywords
    "5b7e8c0a42ae0f7f7ed43aa7",  # social outreach cities
    "23aaa25e3aa46caa4eb0e653",  # lead scoring keywords
    "9e7cd65e9d05d77653f2caff",  # lead scoring categories
}
_LEGACY_CATALOGS = {"f5216f7f230f3fd2a15116bb"}  # customer care sample price list (by SKUs)


def fingerprint(text: str) -> str:
    import hashlib

    return hashlib.sha256(re.sub(r"\s+", " ", str(text).strip()).encode()).hexdigest()[:24]


def is_legacy_sample(value) -> bool:
    """True for sample sales text an earlier build saved as a default (read it as empty)."""
    import json

    if isinstance(value, str):
        return bool(value.strip()) and fingerprint(value) in _LEGACY_TEXT
    if isinstance(value, (list, tuple)) and value:
        if all(isinstance(x, dict) for x in value):
            skus = "|".join(sorted(str(x.get("sku") or "") for x in value))
            return fingerprint(skus) in _LEGACY_CATALOGS
        items = [re.sub(r"\s+", " ", str(x).strip()) for x in value]
        return fingerprint(json.dumps(items, ensure_ascii=False)) in _LEGACY_LISTS
    return False


def own(value, fallback):
    """The company-typed value when set (and not old sample text), else the derived fallback."""
    if value is None or is_legacy_sample(value):
        return fallback
    if isinstance(value, str) and not value.strip():
        return fallback
    if isinstance(value, (list, tuple)) and not value:
        return fallback
    return value
