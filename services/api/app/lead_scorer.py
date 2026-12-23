"""Business-Fit Lead Scoring Engine (0-100) for Google Maps & Social Media Leads.

Pure Python, zero external dependencies, editable per-client Knowledge Base (empty name/domain = the company's own).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# Empty keywords/categories = the company's own (its products/services and sector), see `company_defaults`.
# A list the company typed (POST /leads/kb) still wins.
DEFAULT_KB: dict[str, Any] = {
    "business_name": "",
    "domain": "",
    "min_keep_score": 40,
    "keywords": [],
    "categories": [],
    "exclude_keywords": [
        "حساب شخصي",
        "personal blog",
        "fan page",
        "meme",
        "ميمز",
        "نكت",
        "spam",
        "giveaway",
        "free followers",
        "رشق",
        "زيادة متابعين",
        "حساب وهمي",
        "fake",
        "bot account",
        "18+",
        "adult",
    ],
}

_KSA_TOKENS = (
    "saudi",
    "ksa",
    "riyadh",
    "jeddah",
    "dammam",
    "khobar",
    "makkah",
    "mecca",
    "madinah",
    "medina",
    "taif",
    "abha",
    "qassim",
    "tabuk",
    "jubail",
    ".sa",
    "+966",
    "00966",
    "السعودية",
    "السعوديه",
    "الرياض",
    "جدة",
    "جده",
    "الدمام",
    "الخبر",
    "مكة",
    "مكه",
    "المدينة",
    "المدينه",
    "الطائف",
    "أبها",
    "ابها",
    "القصيم",
    "تبوك",
    "الجبيل",
    "المملكة",
)
_GCC_TOKENS = (
    "uae",
    "dubai",
    "abu dhabi",
    "kuwait",
    "qatar",
    "doha",
    "bahrain",
    "oman",
    "muscat",
    "+971",
    "+965",
    "+974",
    "+973",
    "+968",
    "الإمارات",
    "الامارات",
    "دبي",
    "الكويت",
    "قطر",
    "الدوحة",
    "البحرين",
    "عمان",
    "مسقط",
    "الخليج",
)
_ECOM_STORE_TOKENS = (
    "salla.sa",
    "salla.com",
    "zid.store",
    "zid.sa",
    "shopify",
    "woocommerce",
    "متجر",
    "store",
    "shop",
)
_BUYER_INTENT_TOKENS = (
    "whatsapp",
    "واتساب",
    "واتس",
    "للطلب",
    "اطلب",
    "order",
    "dm for",
    "للإعلان",
    "للاعلان",
    "ads",
    "hiring",
    "توظيف",
    "نبحث عن",
    "فرع",
    "فروع",
    "branch",
    "delivery",
    "توصيل",
    "interested",
    "callback",
    "ready_to_pay",
    "مهتم",
    "جاهز",
)


def _norm(text: str) -> str:
    s = str(text or "").lower()
    s = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", s)  # strip Arabic diacritics & tatweel
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", s).strip()


# Neutral business words used only when the company has no products/sector yet (no business names).
GENERIC_KEYWORDS: list[str] = [
    "شركة",
    "مؤسسة",
    "خدمات",
    "منتجات",
    "مبيعات",
    "business",
    "company",
    "services",
    "products",
]


def _is_legacy(value: Any) -> bool:
    try:
        from app.addon_brand import is_legacy_sample

        return is_legacy_sample(value)
    except Exception:  # pragma: no cover
        return False


def company_defaults(kit: dict[str, Any] | None = None) -> dict[str, Any]:
    """Keywords/categories from the company's own products, description words and sector."""
    if kit is None:
        try:
            from app.addon_brand import safe_kit

            kit = safe_kit()
        except Exception:
            kit = {}
    keywords = list(kit.get("keywords") or [])
    categories: list[str] = []
    sector = str(kit.get("sector") or "").strip()
    if sector:
        categories.append(sector)
        try:
            from app.sector_templates import SECTORS

            names = (SECTORS.get(sector) or {}).get("name") or {}
            categories += [str(v) for v in names.values() if v]
        except Exception:
            pass
    if not keywords:
        try:
            from app.addon_brand import keywords_from

            keywords = keywords_from(str(kit.get("description") or ""))[:20]
        except Exception:
            keywords = []
    return {
        "keywords": list(dict.fromkeys(keywords + categories)) or list(GENERIC_KEYWORDS),
        "categories": list(dict.fromkeys(categories)),
    }


def _read_saved(data_dir: str | Path | None) -> dict[str, Any]:
    """What the company typed into this add-on (old sample lists saved as defaults are dropped)."""
    if not data_dir:
        return {}
    p = Path(data_dir) / "lead_scorer_kb.json"
    if not p.exists():
        return {}
    try:
        loaded = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(loaded, dict):
        return {}
    return {k: v for k, v in loaded.items() if not _is_legacy(v)}


def load_kb(data_dir: str | Path | None = None, kb_override: dict[str, Any] | None = None) -> dict[str, Any]:
    kb = dict(DEFAULT_KB)
    kb.update(_read_saved(data_dir))
    if isinstance(kb_override, dict):
        kb.update({k: v for k, v in kb_override.items() if not _is_legacy(v)})
    if not kb.get("keywords") or not kb.get("categories"):
        derived = company_defaults()
        if not kb.get("keywords"):
            kb["keywords"] = derived["keywords"]
        if not kb.get("categories"):
            kb["categories"] = derived["categories"]
    return kb


def save_kb(data_dir: str | Path, kb_patch: dict[str, Any]) -> dict[str, Any]:
    """Save only what the company typed; derived keywords stay derived (they follow its products)."""
    ddir = Path(data_dir)
    ddir.mkdir(parents=True, exist_ok=True)
    saved = _read_saved(ddir)
    saved.update(kb_patch or {})
    p = ddir / "lead_scorer_kb.json"
    p.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_kb(ddir)


def score_lead(lead: dict[str, Any], kb: dict[str, Any] | None = None) -> dict[str, Any]:
    """Score a single Google Maps or Social Media lead from 0 to 100 against the active KB."""
    active_kb = kb if isinstance(kb, dict) else load_kb()
    name = str(lead.get("name") or lead.get("title") or lead.get("handle") or "").strip()
    bio = str(lead.get("bio") or lead.get("description") or lead.get("notes") or "").strip()
    cat = str(lead.get("category") or lead.get("niche") or "").strip()
    website = str(lead.get("website") or lead.get("url") or "").strip()
    phone = str(lead.get("phone") or lead.get("whatsapp") or "").strip()
    city = str(lead.get("city") or lead.get("location") or lead.get("country") or "").strip()
    tags_raw = lead.get("tags") or []
    tags = " ".join(tags_raw) if isinstance(tags_raw, list) else str(tags_raw)
    status = str(lead.get("status") or "").strip()

    blob = _norm(" ".join([name, bio, cat, website, city, tags, status]))
    cat_norm = _norm(cat)

    # 1. Niche & keyword alignment (0-35)
    kw_hits = 0
    for kw in active_kb.get("keywords", []):
        kwn = _norm(kw)
        if kwn and kwn in blob:
            kw_hits += 1
    cat_hit = any(
        _norm(c) in cat_norm or (_norm(c) and _norm(c) in blob) for c in active_kb.get("categories", [])
    )
    niche_pts = min(35, kw_hits * 7 + (10 if cat_hit else 0))

    # 2. Target geography / Saudi & GCC signal (0-15)
    geo_blob = _norm(" ".join([city, phone, website, bio, name]))
    if any(_norm(t) in geo_blob for t in _KSA_TOKENS) or re.search(
        r"(?:\+?966|05\d{8})", phone.replace(" ", "")
    ):
        geo_pts = 15
        geo_tag = ("pin", "السعودية", "KSA")
    elif any(_norm(t) in geo_blob for t in _GCC_TOKENS):
        geo_pts = 12
        geo_tag = ("pin", "الخليج", "GCC")
    elif re.search(r"[\u0600-\u06FF]", blob):
        geo_pts = 6
        geo_tag = None
    else:
        geo_pts = 0
        geo_tag = None

    # 3. Contactability & active presence (0-25)
    contact_pts = 0
    has_phone = bool(re.search(r"\d{7,}", re.sub(r"[^0-9]", "", phone)))
    has_wa = bool(lead.get("whatsapp") or "wa.me" in website.lower() or "واتس" in blob or "whatsapp" in blob)
    if has_phone or has_wa:
        contact_pts += 10
    has_site = bool(website and ("." in website or website.startswith("http")))
    is_ecom_store = any(t in website.lower() or _norm(t) in blob for t in _ECOM_STORE_TOKENS)
    if has_site:
        contact_pts += 9
    if is_ecom_store:
        contact_pts += 3
    recent_days = lead.get("recent_post_days")
    followers = int(lead.get("followers") or 0)
    if (
        (isinstance(recent_days, (int, float)) and recent_days <= 30)
        or followers >= 500
        or lead.get("active")
    ):
        contact_pts += 6
    contact_pts = min(25, contact_pts)

    # 4. Buyer readiness / commercial intent (0-25)
    intent_pts = 0
    intent_hits = sum(1 for t in _BUYER_INTENT_TOKENS if _norm(t) in blob)
    intent_pts += min(12, intent_hits * 4)
    reviews = int(lead.get("reviews") or lead.get("review_count") or 0)
    rating = float(lead.get("rating") or 0)
    if reviews >= 10:
        intent_pts += 7
    elif reviews >= 3:
        intent_pts += 4
    if rating >= 4.0 and reviews >= 5:
        intent_pts += 3
    if any(
        t in _norm(status + " " + tags) for t in ("interested", "callback", "ready_to_pay", "مهتم", "جاهز")
    ):
        intent_pts += 10
    if is_ecom_store:
        intent_pts += 5
    intent_pts = min(25, intent_pts)

    # 5. Spam / vague / unrelated penalty
    penalty = 0
    excluded = any(_norm(ex) in blob for ex in active_kb.get("exclude_keywords", []) if ex)
    if excluded:
        penalty += 35
    # Vague profile with almost no business info
    if len(blob) < 12 and not has_phone and not has_site:
        penalty += 25
    elif niche_pts == 0 and not is_ecom_store and not has_site:
        penalty += 15

    raw_score = niche_pts + geo_pts + contact_pts + intent_pts - penalty
    score = max(0, min(100, int(round(raw_score))))
    tier = "hot" if score >= 75 else ("warm" if score >= 50 else "cold")
    min_keep = int(active_kb.get("min_keep_score", 40))
    keep = score >= min_keep

    # Build 2-3 short icon-tagged reason chips (no long prose)
    chips: list[dict[str, str]] = []
    if niche_pts >= 20:
        chips.append({"icon": "target", "label_ar": "تطابق عالي", "label_en": "Strong fit"})
    elif niche_pts >= 10:
        chips.append({"icon": "target", "label_ar": "تطابق جيد", "label_en": "Good fit"})
    if is_ecom_store:
        chips.append({"icon": "store", "label_ar": "متجر إلكتروني", "label_en": "E-com store"})
    if geo_tag:
        chips.append({"icon": geo_tag[0], "label_ar": geo_tag[1], "label_en": geo_tag[2]})
    if (has_phone or has_wa) and len(chips) < 3:
        chips.append({"icon": "phone", "label_ar": "تواصل مباشر", "label_en": "Direct contact"})
    if excluded:
        chips = [{"icon": "ban", "label_ar": "غير مناسب", "label_en": "Off-niche"}]
    elif not keep and not chips:
        chips.append({"icon": "filter", "label_ar": "بيانات ناقصة", "label_en": "Low signal"})

    return {
        "score": score,
        "tier": tier,
        "keep": keep,
        "chips": chips[:3],
        "breakdown": {
            "niche": niche_pts,
            "geo": geo_pts,
            "contact": contact_pts,
            "intent": intent_pts,
            "penalty": penalty,
        },
    }


def score_leads_batch(
    leads: list[dict[str, Any]],
    *,
    kb: dict[str, Any] | None = None,
    data_dir: str | Path | None = None,
    filter_keep: bool = False,
    persist_summary: bool = False,
) -> dict[str, Any]:
    active_kb = load_kb(data_dir, kb)
    scored: list[dict[str, Any]] = []
    counts = {"hot": 0, "warm": 0, "cold": 0, "dropped": 0}

    for item in leads or []:
        if not isinstance(item, dict):
            continue
        res = score_lead(item, active_kb)
        counts[res["tier"]] += 1
        if not res["keep"]:
            counts["dropped"] += 1
            if filter_keep:
                continue
        enriched = dict(item)
        enriched["lead_score"] = res["score"]
        enriched["lead_tier"] = res["tier"]
        enriched["lead_keep"] = res["keep"]
        enriched["lead_chips"] = res["chips"]
        enriched["score_breakdown"] = res["breakdown"]
        scored.append(enriched)

    scored.sort(key=lambda x: x["lead_score"], reverse=True)

    if persist_summary and data_dir:
        try:
            ddir = Path(data_dir)
            ddir.mkdir(parents=True, exist_ok=True)
            (ddir / "lead_scores_summary.json").write_text(
                json.dumps(counts, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass

    return {"counts": counts, "total": len(scored), "leads": scored}
