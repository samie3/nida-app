"""Lead import: parse CSV / Excel / pasted text, match columns, normalise, de-duplicate.

Pure functions here (no database), so they are easy to test. The router
(`app/routers/imports.py`) applies the result to the database.
"""

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field

from app.services.phone import check_phone, normalize_phone

MAX_ROWS = 50_000

# Target fields a column can map to. "custom" keeps the value in contact.custom; "ignore" drops it.
FIELDS = [
    "full_name",
    "first_name",
    "last_name",
    "phone",
    "email",
    "company",
    "city",
    "notes",
    "tags",
    "consent",
    "consent_source",
    "source",
    "custom",
    "ignore",
]

# Header synonyms (normalised with `norm_header`). Arabic + English.
SYNONYMS: dict[str, list[str]] = {
    "full_name": [
        "name",
        "full name",
        "fullname",
        "contact",
        "contact name",
        "customer",
        "customer name",
        "client",
        "lead",
        "lead name",
        "الاسم",
        "اسم",
        "الاسم الكامل",
        "اسم العميل",
        "العميل",
        "اسم المريض",
        "اسم الطالب",
        "الاسم الثلاثي",
        "اسم جهة الاتصال",
    ],
    "first_name": ["first name", "firstname", "given name", "الاسم الاول", "الاسم الأول"],
    "last_name": ["last name", "lastname", "surname", "family name", "اسم العائلة", "العائلة", "الكنية"],
    "phone": [
        "phone",
        "phone number",
        "mobile",
        "mobile number",
        "cell",
        "tel",
        "telephone",
        "whatsapp",
        "number",
        "msisdn",
        "الجوال",
        "جوال",
        "رقم الجوال",
        "الهاتف",
        "هاتف",
        "رقم الهاتف",
        "الموبايل",
        "موبايل",
        "رقم",
        "الرقم",
        "واتساب",
        "رقم الواتساب",
        "تلفون",
        "رقم التواصل",
    ],
    "email": [
        "email",
        "e-mail",
        "email address",
        "mail",
        "البريد",
        "البريد الالكتروني",
        "البريد الإلكتروني",
        "الايميل",
        "ايميل",
        "الإيميل",
        "إيميل",
    ],
    "company": [
        "company",
        "company name",
        "organization",
        "organisation",
        "business",
        "employer",
        "الشركة",
        "شركة",
        "اسم الشركة",
        "المنشأة",
        "الجهة",
        "المؤسسة",
    ],
    "city": ["city", "town", "location", "region", "المدينة", "مدينة", "المنطقة", "الموقع"],
    "notes": [
        "notes",
        "note",
        "comment",
        "comments",
        "remarks",
        "description",
        "ملاحظات",
        "ملاحظة",
        "تعليق",
        "الوصف",
    ],
    "tags": [
        "tags",
        "tag",
        "labels",
        "label",
        "category",
        "segment",
        "الوسوم",
        "وسوم",
        "تصنيف",
        "التصنيف",
        "الفئة",
    ],
    "consent": [
        "consent",
        "opt in",
        "optin",
        "opt-in",
        "permission",
        "agreed",
        "subscribed",
        "marketing consent",
        "الموافقة",
        "موافقة",
        "موافق",
        "الموافقة على التواصل",
        "اذن",
        "إذن",
        "الاشتراك",
    ],
    "consent_source": [
        "consent source",
        "opt in source",
        "optin source",
        "consent proof",
        "consent method",
        "مصدر الموافقة",
        "طريقة الموافقة",
        "اثبات الموافقة",
        "إثبات الموافقة",
    ],
    "source": ["source", "lead source", "channel", "المصدر", "مصدر", "القناة"],
}

TRUTHY = {
    "yes",
    "y",
    "true",
    "1",
    "نعم",
    "موافق",
    "موافقة",
    "اي",
    "ايوه",
    "opt in",
    "optin",
    "opt-in",
    "granted",
    "agreed",
    "✓",
    "✔",
    "x",
    "subscribed",
}
FALSY = {"no", "n", "false", "0", "لا", "رفض", "غير موافق", "opt out", "optout", "revoked", "unsubscribed"}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def norm_header(text: str) -> str:
    """Normalise a header: lower-case, no diacritics/tatweel, unified alef/yaa/taa marbuta, no punctuation."""
    t = unicodedata.normalize("NFKC", str(text or "")).lower().strip()
    t = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t)  # harakat + tatweel
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    t = re.sub(r"[_\-./:()\[\]#*]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


_SYN_NORM = {f: {norm_header(s) for s in words} for f, words in SYNONYMS.items()}


def looks_like_email(v: str) -> bool:
    return bool(_EMAIL_RE.match(v.strip()))


def parse_consent(v: object) -> bool | None:
    s = norm_header(str(v or ""))
    if not s:
        return None
    if s in {norm_header(x) for x in TRUTHY}:
        return True
    if s in {norm_header(x) for x in FALSY}:
        return False
    return None


@dataclass
class Table:
    headers: list[str]
    rows: list[list[str]]
    has_header: bool = True


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)  # Excel stores phone numbers as floats
    return str(v).strip()


def _finish(raw_rows: list[list[str]]) -> Table:
    rows = [[_cell(c) for c in r] for r in raw_rows]
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return Table(headers=[], rows=[])
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    first = rows[0]
    # No header row if the first row already contains a phone number or e-mail address.
    has_header = not any(looks_like_email(c) or normalize_phone(c) for c in first if c)
    if has_header:
        headers = [h or f"Column {i + 1}" for i, h in enumerate(first)]
        body = rows[1:]
    else:
        headers = [f"Column {i + 1}" for i in range(width)]
        body = rows
    if len(body) > MAX_ROWS:
        raise ValueError("too_many_rows")
    return Table(headers=headers, rows=body, has_header=has_header)


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1256"):  # cp1256 = Arabic Windows (old Excel CSV exports)
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def parse_text(text: str) -> Table:
    """CSV or pasted text. Detects tab / comma / semicolon / Arabic comma delimiters."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not text.strip():
        return Table(headers=[], rows=[])
    sample = "\n".join(text.split("\n")[:20])
    counts = {d: sample.count(d) for d in ["\t", ",", ";", "،", "|"]}
    delim = max(counts, key=counts.get)
    if counts[delim] == 0:
        return _finish([[line] for line in text.split("\n")])
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    return _finish([list(r) for r in reader])


def parse_csv(data: bytes) -> Table:
    return parse_text(_decode(data))


def parse_xlsx(data: bytes) -> Table:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any parse failure = unreadable file
        raise ValueError("unreadable_file") from exc
    ws = wb.worksheets[0]
    rows = []
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i > MAX_ROWS + 1:
            raise ValueError("too_many_rows")
        rows.append(list(row))
    wb.close()
    return _finish(rows)


def parse_upload(filename: str, data: bytes) -> tuple[str, Table]:
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        return "xlsx", parse_xlsx(data)
    if name.endswith((".csv", ".txt", ".tsv")):
        return "csv", parse_csv(data)
    raise ValueError("unsupported_file_type")


def suggest_mapping(table: Table) -> dict[str, str]:
    """Header -> field, using synonyms first, then the column's content."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for h in table.headers:
        n = norm_header(h)
        match = next((f for f, syn in _SYN_NORM.items() if n in syn and f not in used), None)
        if match is None and table.has_header:
            # Partial match, e.g. "Customer Mobile No" contains "mobile".
            match = next(
                (
                    f
                    for f, syn in _SYN_NORM.items()
                    if f not in used and any(len(s) > 3 and s in n for s in syn)
                ),
                None,
            )
        mapping[h] = match or ""
        if match and match not in ("tags", "notes"):
            used.add(match)
    # Content sniffing for unmatched columns.
    for idx, h in enumerate(table.headers):
        if mapping[h]:
            continue
        values = [r[idx] for r in table.rows[:50] if idx < len(r) and r[idx]]
        if not values:
            mapping[h] = "ignore"
            continue
        phones = sum(1 for v in values if normalize_phone(v))
        emails = sum(1 for v in values if looks_like_email(v))
        if "phone" not in used and phones / len(values) >= 0.6:
            mapping[h] = "phone"
            used.add("phone")
        elif "email" not in used and emails / len(values) >= 0.6:
            mapping[h] = "email"
            used.add("email")
        elif "full_name" not in used and not table.has_header and idx == 0:
            mapping[h] = "full_name"
            used.add("full_name")
        else:
            mapping[h] = "custom" if table.has_header else "ignore"
    return mapping


@dataclass
class Lead:
    full_name: str = ""
    phone: str | None = None
    email: str | None = None
    company: str = ""
    city: str = ""
    notes: str = ""
    source: str = ""
    tags: list[str] = field(default_factory=list)
    consent: bool | None = None
    consent_raw: str = ""
    consent_source: str = ""
    custom: dict[str, str] = field(default_factory=dict)
    row_numbers: list[int] = field(default_factory=list)
    raw_phone: str = ""  # the cell as typed (for the "fixed" / "duplicate" lists)
    invalid_phone: str = ""  # kept when an invalid number is imported anyway


# Longest list returned per kind (fixed / invalid / duplicates); counts are always exact.
DETAIL_LIMIT = 5000


@dataclass
class Prepared:
    leads: list[Lead]
    total_rows: int
    invalid_phones: int = 0
    skipped_empty: int = 0
    merged_in_file: int = 0
    errors: list[dict] = field(default_factory=list)  # first few problems, for the UI
    # Row-level detail for the import report: [{row, before, after, fixes}], [{row, value, name}],
    # [{row, value, reason, of_row}] (reason "in_file": same number/e-mail as an earlier row).
    fixed: list[dict] = field(default_factory=list)
    fixed_count: int = 0
    invalid: list[dict] = field(default_factory=list)
    duplicates: list[dict] = field(default_factory=list)


def _add(items: list[dict], item: dict) -> None:
    if len(items) < DETAIL_LIMIT:
        items.append(item)


def _merge_into(dst: Lead, src: Lead) -> None:
    """Fill blanks in dst from src; join notes; union tags; keep any consent=True."""
    for attr in ("full_name", "phone", "email", "company", "city", "source"):
        if not getattr(dst, attr) and getattr(src, attr):
            setattr(dst, attr, getattr(src, attr))
    if src.notes and src.notes not in dst.notes:
        dst.notes = (dst.notes + "\n" + src.notes).strip()
    dst.tags = list(dict.fromkeys(dst.tags + src.tags))
    if src.consent is True or dst.consent is None:
        if src.consent is not None:
            dst.consent, dst.consent_raw = src.consent, src.consent_raw
    for k, v in src.custom.items():
        dst.custom.setdefault(k, v)
    dst.row_numbers += src.row_numbers


def prepare(
    table: Table,
    mapping: dict[str, str],
    default_region: str = "SA",
    *,
    overrides: dict[int, str] | None = None,
    only_rows: set[int] | None = None,
    allow_invalid: bool = False,
) -> Prepared:
    """Turn rows into de-duplicated leads (merged by phone, then e-mail).

    overrides: row number -> corrected phone typed in the report. only_rows: import just these rows
    (re-importing fixed rows). allow_invalid: keep rows whose number cannot be read (number saved aside).
    """
    col = {h: i for i, h in enumerate(table.headers)}
    out = Prepared(leads=[], total_rows=len(table.rows))
    by_phone: dict[str, Lead] = {}
    by_email: dict[str, Lead] = {}
    first_row = 2 if table.has_header else 1
    overrides = overrides or {}
    phone_cols = [h for h, t in mapping.items() if t == "phone" and h in col]
    for n, row in enumerate(table.rows, start=first_row):
        if only_rows is not None and n not in only_rows:
            continue
        lead = Lead(row_numbers=[n])
        first = last = ""
        bad_phone = None
        fixed_from = None
        for header, target in mapping.items():
            if header not in col or not target or target == "ignore":
                continue
            value = row[col[header]].strip() if col[header] < len(row) else ""
            if target == "phone" and n in overrides and phone_cols and header == phone_cols[0]:
                value = str(overrides[n]).strip()
            if not value:
                continue
            if target == "phone":
                chk = check_phone(value, default_region)
                if chk.e164:
                    if not lead.phone:
                        lead.phone, lead.raw_phone = chk.e164, value
                        if chk.fixes:
                            fixed_from = (value, chk.e164, chk.fixes)
                else:
                    bad_phone = value
            elif target == "email":
                if looks_like_email(value):
                    lead.email = lead.email or value.lower()
            elif target == "first_name":
                first = value
            elif target == "last_name":
                last = value
            elif target == "tags":
                lead.tags += [t.strip() for t in re.split(r"[,،;|]", value) if t.strip()]
            elif target == "consent":
                lead.consent, lead.consent_raw = parse_consent(value), f"{header}={value}"
            elif target == "consent_source":
                lead.consent_source = value[:120]
            elif target == "custom":
                lead.custom[header[:64]] = value[:500]
            elif target in ("full_name", "company", "city", "notes", "source"):
                setattr(lead, target, value[:2000] if target == "notes" else value[:200])
        if not lead.full_name and (first or last):
            lead.full_name = f"{first} {last}".strip()[:200]
        if bad_phone and not lead.phone:
            out.invalid_phones += 1
            _add(out.invalid, {"row": n, "value": bad_phone[:60], "name": lead.full_name[:80]})
            if len(out.errors) < 20:
                out.errors.append({"row": n, "problem": "invalid_phone", "value": bad_phone[:40]})
            if allow_invalid:
                lead.invalid_phone = bad_phone[:60]
            elif not lead.email:
                continue  # listed as invalid, not imported
        if not lead.phone and not lead.email and not lead.invalid_phone:
            out.skipped_empty += 1
            continue
        if fixed_from:
            out.fixed_count += 1
            _add(
                out.fixed,
                {"row": n, "before": fixed_from[0][:60], "after": fixed_from[1], "fixes": fixed_from[2]},
            )
        existing = (by_phone.get(lead.phone) if lead.phone else None) or (
            by_email.get(lead.email) if lead.email else None
        )
        if existing:
            _merge_into(existing, lead)
            out.merged_in_file += 1
            _add(
                out.duplicates,
                {
                    "row": n,
                    "value": (lead.raw_phone or lead.email or "")[:60],
                    "name": lead.full_name[:80],
                    "reason": "in_file",
                    "of_row": existing.row_numbers[0],
                },
            )
            target = existing
        else:
            out.leads.append(lead)
            target = lead
        if target.phone:
            by_phone[target.phone] = target
        if target.email:
            by_email[target.email] = target
    return out
