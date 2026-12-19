"""Google Sheets + Google Contacts → Nida.

* Leads sheet  → CRM contacts, through the same import code as Excel/CSV (smart matching, +966, merge).
* Products sheet → Business Workspace products/services: the AI reads them on every call, so changing a
  price in the sheet changes what the AI says after the next sync ("live price sync").
* Google Contacts → CRM contacts (same import code).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.google import oauth
from app.google.client import get_client
from app.models import GoogleSheetSync, ProductService
from app.services import importer
from app.services.importer import Table, norm_header

SHEET_URL = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]{20,})")
SHEET_ID = re.compile(r"^[a-zA-Z0-9-_]{20,}$")

PRODUCT_FIELDS = ["name", "description", "price", "offers", "active", "key", "ignore"]
PRODUCT_SYNONYMS = {
    "name": [
        "name",
        "product",
        "service",
        "item",
        "title",
        "الاسم",
        "اسم المنتج",
        "المنتج",
        "الخدمة",
        "اسم الخدمة",
    ],
    "description": ["description", "details", "desc", "الوصف", "التفاصيل", "وصف"],
    "price": ["price", "cost", "amount", "price sar", "sar", "السعر", "سعر", "التكلفة", "المبلغ"],
    "offers": ["offer", "offers", "discount", "promo", "العرض", "العروض", "خصم", "الخصم"],
    "active": ["active", "available", "in stock", "status", "متوفر", "متاح", "الحالة", "فعال"],
    "key": ["id", "sku", "code", "رمز", "الرمز", "كود", "الكود"],
}
_FALSE = {
    "no",
    "false",
    "0",
    "off",
    "inactive",
    "unavailable",
    "out of stock",
    "لا",
    "غير متوفر",
    "غير متاح",
    "موقوف",
}


def parse_sheet_ref(value: str) -> str:
    """Accept a full Google Sheets link or the bare spreadsheet id."""
    value = (value or "").strip()
    m = SHEET_URL.search(value)
    if m:
        return m.group(1)
    if SHEET_ID.match(value):
        return value
    raise ValueError("invalid_sheet_url")


def read_table(db: Session, spreadsheet_id: str, sheet_name: str = "") -> tuple[dict, Table]:
    _, access = oauth.require(db, "sheets")
    client = get_client()
    meta = client.spreadsheet_meta(access, spreadsheet_id)
    rows = client.sheet_values(access, spreadsheet_id, sheet_name)
    return meta, importer._finish(rows)  # same clean-up as an uploaded CSV/Excel


def suggest_product_mapping(table: Table) -> dict[str, str]:
    syn = {f: {norm_header(s) for s in words} for f, words in PRODUCT_SYNONYMS.items()}
    out: dict[str, str] = {}
    used: set[str] = set()
    for h in table.headers:
        n = norm_header(h)
        match = next((f for f, words in syn.items() if n in words and f not in used), None)
        if match is None:
            match = next(
                (
                    f
                    for f, words in syn.items()
                    if f not in used and any(len(w) > 3 and w in n for w in words)
                ),
                None,
            )
        out[h] = match or "ignore"
        if match:
            used.add(match)
    if "name" not in used and table.headers:
        out[table.headers[0]] = "name"
    return out


def _price(v: str) -> Decimal | None:
    digits = v.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")).replace(",", "")
    m = re.search(r"\d+(\.\d+)?", digits)
    if not m:
        return None
    try:
        return Decimal(m.group(0)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


@dataclass
class ProductStats:
    created: int = 0
    updated: int = 0
    deactivated: int = 0
    skipped: int = 0

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def sync_products(db: Session, link: GoogleSheetSync, table: Table) -> dict:
    """Upsert products from the sheet. Rows removed from the sheet are switched off (not deleted)."""
    cols = {h: f for h, f in (link.mapping or {}).items() if f in PRODUCT_FIELDS and f != "ignore"}
    if "name" not in cols.values():
        raise ValueError("name_column_required")
    idx = {f: table.headers.index(h) for h, f in cols.items() if h in table.headers}
    prefix = f"sheet:{link.id}:"
    existing = {
        p.external_key: p
        for p in db.execute(
            select(ProductService).where(ProductService.external_key.like(prefix + "%"))
        ).scalars()
    }
    seen: set[str] = set()
    stats = ProductStats()

    def cell(row: list[str], f: str) -> str:
        i = idx.get(f)
        return row[i].strip() if i is not None and i < len(row) else ""

    for row in table.rows:
        name = cell(row, "name")
        if not name:
            stats.skipped += 1
            continue
        key = prefix + (cell(row, "key") or norm_header(name))[:200]
        if key in seen:
            stats.skipped += 1
            continue
        seen.add(key)
        values = {"name": name[:200], "is_active": cell(row, "active").lower() not in _FALSE}
        if "description" in idx:
            values["description"] = cell(row, "description")[:5000]
        if "price" in idx:
            values["price_sar"] = _price(cell(row, "price"))
        if "offers" in idx:
            values["offers"] = cell(row, "offers")[:2000]
        prod = existing.get(key)
        if prod is None:
            db.add(ProductService(source="google_sheets", external_key=key, **values))
            stats.created += 1
        else:
            changed = False
            for k, v in values.items():
                if getattr(prod, k) != v:
                    setattr(prod, k, v)
                    changed = True
            stats.updated += int(changed)
    for key, prod in existing.items():
        if key not in seen and prod.is_active:
            prod.is_active = False
            stats.deactivated += 1
    db.flush()
    return stats.as_dict()


# ------------------------------------------------------------------------------------------ contacts
CONTACT_HEADERS = ["Name", "Phone", "Email", "Company", "City", "Notes"]
CONTACT_MAPPING = {
    "Name": "full_name",
    "Phone": "phone",
    "Email": "email",
    "Company": "company",
    "City": "city",
    "Notes": "notes",
}


def _first(items: list[dict], key: str, prefer: str | None = None) -> str:
    if prefer:
        for it in items:
            if it.get("type") == prefer and it.get(key):
                return str(it[key])
    for it in items:
        if (it.get("metadata") or {}).get("primary") and it.get(key):
            return str(it[key])
    return str(items[0].get(key, "")) if items else ""


def contacts_table(people: list[dict]) -> Table:
    rows: list[list[str]] = []
    for p in people:
        phones = p.get("phoneNumbers") or []
        phone = _first(phones, "canonicalForm", "mobile") or _first(phones, "value", "mobile")
        email = _first(p.get("emailAddresses") or [], "value")
        if not phone and not email:
            continue
        others = [x.get("value", "") for x in phones[1:] if x.get("value")]
        notes = _first(p.get("biographies") or [], "value")
        if others:
            notes = (notes + "\n" if notes else "") + "Other phones: " + ", ".join(others[:5])
        rows.append(
            [
                _first(p.get("names") or [], "displayName"),
                phone,
                email,
                _first(p.get("organizations") or [], "name"),
                _first(p.get("addresses") or [], "city"),
                notes,
            ]
        )
    return Table(headers=list(CONTACT_HEADERS), rows=rows, has_header=True)


def read_contacts(db: Session) -> Table:
    _, access = oauth.require(db, "contacts")
    return contacts_table(get_client().list_connections(access))


def mark_synced(link: GoogleSheetSync, stats: dict | None = None, error: str | None = None) -> None:
    link.last_synced_at = clock.now()
    link.last_status = "error" if error else "ok"
    link.last_error = error
    if stats is not None:
        link.last_stats = stats


# ------------------------------------------------------------------------------ reports → Google Sheet
# Checklist 8.4: the Reports screen's overview, per-campaign table and per-day table, written to a
# spreadsheet in the company's Google account. Headers follow the chosen language (ar / en).
REPORT_LABELS = {
    "en": {
        "tabs": ("Overview", "Campaigns", "Days"),
        "title": "Nida report",
        "overview": ("Item", "Value"),
        "items": {
            "range": "Period",
            "calls": "Calls",
            "answered": "Answered",
            "connect_rate": "Connect rate %",
            "outbound": "Outbound",
            "inbound": "Inbound",
            "talk_minutes": "Talk time (minutes)",
            "avg_talk_seconds": "Average call (seconds)",
            "meetings": "Meetings booked",
            "meetings_by_ai": "Meetings booked by the AI",
            "meeting_rate": "Meeting rate %",
            "new_contacts": "New leads",
            "cost_sar": "Cost (SAR)",
            "cost_per_meeting_sar": "Cost per meeting (SAR)",
            "exported_at": "Exported at",
        },
        "campaigns": ("Campaign", "Calls", "Answered", "Connect rate %", "Meetings", "Talk time (minutes)"),
        "days": ("Date", "Calls", "Answered", "Connect rate %", "Meetings"),
    },
    "ar": {
        "tabs": ("نظرة عامة", "الحملات", "الأيام"),
        "title": "تقرير ندى",
        "overview": ("البند", "القيمة"),
        "items": {
            "range": "الفترة",
            "calls": "المكالمات",
            "answered": "تم الرد",
            "connect_rate": "نسبة الرد ٪",
            "outbound": "صادرة",
            "inbound": "واردة",
            "talk_minutes": "مدة الحديث (دقائق)",
            "avg_talk_seconds": "متوسط المكالمة (ثوانٍ)",
            "meetings": "مواعيد محجوزة",
            "meetings_by_ai": "مواعيد حجزها الذكاء الاصطناعي",
            "meeting_rate": "نسبة المواعيد ٪",
            "new_contacts": "عملاء جدد",
            "cost_sar": "التكلفة (ر.س)",
            "cost_per_meeting_sar": "تكلفة الموعد (ر.س)",
            "exported_at": "وقت التصدير",
        },
        "campaigns": ("الحملة", "المكالمات", "تم الرد", "نسبة الرد ٪", "المواعيد", "مدة الحديث (دقائق)"),
        "days": ("التاريخ", "المكالمات", "تم الرد", "نسبة الرد ٪", "المواعيد"),
    },
}
REPORT_KIND = "report"  # GoogleSheetSync.kind of the remembered export spreadsheet (one per company)


def _pct(rate: float) -> float:
    return round(rate * 100, 1)


def report_tabs(data: dict, locale: str, exported_at: str) -> dict[str, list[list]]:
    """The overview data (`app/routers/reports.overview_data`) as three sheet tabs of plain values."""
    lab = REPORT_LABELS.get(locale, REPORT_LABELS["ar"])
    t, items = data["totals"], lab["items"]
    r = data["range"]
    overview = [
        list(lab["overview"]),
        [items["range"], f"{r['start']} → {r['end']}"],
        [items["calls"], t["calls"]],
        [items["answered"], t["answered"]],
        [items["connect_rate"], _pct(t["connect_rate"])],
        [items["outbound"], t["outbound"]],
        [items["inbound"], t["inbound"]],
        [items["talk_minutes"], round(t["talk_seconds"] / 60, 1)],
        [items["avg_talk_seconds"], t["avg_talk_seconds"]],
        [items["meetings"], t["meetings"]],
        [items["meetings_by_ai"], t["meetings_by_ai"]],
        [items["meeting_rate"], _pct(t["meeting_rate"])],
        [items["new_contacts"], t["new_contacts"]],
        [items["cost_sar"], t["cost_sar"]],
        [
            items["cost_per_meeting_sar"],
            "" if t["cost_per_meeting_sar"] is None else t["cost_per_meeting_sar"],
        ],
        [items["exported_at"], exported_at],
    ]
    campaigns = [list(lab["campaigns"])] + [
        [
            c["name"],
            c["calls"],
            c["answered"],
            _pct(c["connect_rate"]),
            c["meetings"],
            round(c["talk_seconds"] / 60, 1),
        ]
        for c in data["by_campaign"]
    ]
    days = [list(lab["days"])] + [
        [
            d["date"],
            d["calls"],
            d["answered"],
            _pct(d["answered"] / d["calls"]) if d["calls"] else 0.0,
            d["meetings"],
        ]
        for d in data["days"]
    ]
    o, c, d = lab["tabs"]
    return {o: overview, c: campaigns, d: days}


def report_link(db: Session) -> GoogleSheetSync | None:
    q = select(GoogleSheetSync).where(GoogleSheetSync.kind == REPORT_KIND)
    return db.execute(q.order_by(GoogleSheetSync.created_at)).scalars().first()


def export_report(
    db: Session, tabs: dict[str, list[list]], title: str, target: str, spreadsheet_id: str | None, rtl: bool
) -> dict:
    """Write the report tabs to a spreadsheet.

    target "auto" = the company's report spreadsheet from last time (a new one the first time, or when it
    was deleted); "new" = always a new spreadsheet; "sheet" = the spreadsheet `spreadsheet_id` (must be one
    Nida created: with the drive.file scope Google lets Nida write only to its own files).
    Returns {spreadsheet_id, url, title, tabs, rows, created}. Raises GoogleUnavailable / GoogleError.
    """
    from app.google.client import GoogleError

    _, access = oauth.require_sheet_export(db)
    client = get_client()
    link = report_link(db)
    created = False
    sid = spreadsheet_id if target == "sheet" else None
    if target == "auto" and link is not None:
        sid = link.spreadsheet_id

    def write_all(to: str) -> int:
        return sum(client.write_tab(access, to, name, rows, rtl) for name, rows in tabs.items())

    url = ""
    rows = 0
    if sid:
        try:
            rows = write_all(sid)
            url = f"https://docs.google.com/spreadsheets/d/{sid}/edit"
        except GoogleError as exc:
            # The remembered spreadsheet was deleted / is gone: make a fresh one instead of failing.
            if target != "auto" or exc.status not in (403, 404):
                raise
            sid = None
    if not sid:
        made = client.create_spreadsheet(access, title, list(tabs), rtl)
        sid, url, created = made["id"], made["url"], True
        rows = write_all(sid)
    if link is None:
        link = GoogleSheetSync(kind=REPORT_KIND, spreadsheet_id=sid, auto_sync=False, mapping={})
        db.add(link)
    link.spreadsheet_id = sid
    link.title = title[:300]
    link.sheet_name = ""
    link.auto_sync = False
    mark_synced(link, {"rows": rows, "url": url})
    db.flush()
    return {
        "spreadsheet_id": sid,
        "url": url,
        "title": title,
        "tabs": list(tabs),
        "rows": rows,
        "created": created,
    }
