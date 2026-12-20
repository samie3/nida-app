"""Phone numbers -> E.164 (e.g. 0501234567 -> +966501234567). One shared helper for every place a number
comes in: imports (CSV / Excel / paste), contact forms, team, SIM lines, test calls, messaging.

`check_phone` says what it had to repair (so the import report can show "fixed" rows with before -> after);
`normalize_phone` is the short form that returns only the E.164 string (or None).

Handled on purpose (Saudi first, any country works through libphonenumber):
- Arabic-Indic (٠-٩), Persian (۰-۹) and full-width digits; invisible direction marks copied from WhatsApp.
- spaces, dashes, dots, brackets, slashes, "tel:" prefixes, trailing words ("0501234567 جوال", "ext 12").
- national (05XXXXXXXX), missing leading zero (5XXXXXXXX), 9665..., 009665..., +966 05... (extra trunk 0).
- two numbers in one cell ("0501234567 / 0551112222"): the first valid one wins.
- Excel numbers read as floats ("501234567.0").
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

import phonenumbers

# Arabic-Indic (٠-٩) and Eastern Arabic/Persian (۰-۹) digits -> ASCII.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
# Bidi / zero-width marks that ride along when numbers are copied from chats and spreadsheets.
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\u00ad]")
# A run that looks like one phone number: optional + / 00, then digits with usual separators.
_RUN = re.compile(r"\+?\d[\d \-.()\u00a0]*\d")
_FORMATTING = re.compile(r"[\s\-.()\u00a0]")


@dataclass
class PhoneCheck:
    """Result of reading one raw value."""

    raw: str
    e164: str | None = None
    # What had to be repaired beyond plain formatting: digits (non-ASCII digits), junk (letters or extra
    # text around the number), missing_zero (5XXXXXXXX), trunk_zero (+966 05...), several (2+ numbers).
    fixes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.e164 is not None

    @property
    def fixed(self) -> bool:
        return self.ok and bool(self.fixes)


def default_region() -> str:
    from app.config import get_settings

    return (get_settings().default_country or "SA").upper()


def _clean_text(raw: object) -> tuple[str, list[str]]:
    fixes: list[str] = []
    text = str(raw)
    ascii_digits = unicodedata.normalize("NFKC", text.translate(_DIGITS))  # + full-width digits
    if any(ch.isdigit() and not ch.isascii() for ch in text):  # ٠-٩, ۰-۹, full-width
        fixes.append("digits")
    text = ascii_digits
    text = _INVISIBLE.sub("", text).strip()
    if re.fullmatch(r"\d+\.0+", text):  # Excel float cell
        text = text.split(".")[0]
    return text, fixes


def check_phone(raw: object, region: str | None = None) -> PhoneCheck:
    """Read one raw value and say what it is in E.164 (or that it is not a phone number)."""
    region = (region or default_region()).upper()
    if raw is None:
        return PhoneCheck(raw="")
    original = str(raw)
    text, fixes = _clean_text(raw)
    out = PhoneCheck(raw=original.strip())
    if not text:
        return out
    all_runs = [m.group(0) for m in _RUN.finditer(text)]
    runs = [r for r in all_runs if len(re.sub(r"\D", "", r)) >= 7]
    if not runs:
        return out
    # Text outside the number(s) other than separators = junk that was dropped ("جوال", "ext 12").
    leftover = text
    for r in runs:
        leftover = leftover.replace(r, " ", 1)
    leftover = re.sub(r"(?i)\btel:", "", leftover)
    if re.sub(r"[\s,;/|:+\-.()\[\]]", "", leftover):
        fixes.append("junk")
    for cand in runs:
        e164, extra = _parse_one(cand, region)
        if e164:
            out.e164 = e164
            if len(runs) > 1:
                fixes.append("several")
            out.fixes = list(dict.fromkeys(fixes + extra))
            return out
    return out


def _parse_one(text: str, region: str) -> tuple[str | None, list[str]]:
    plus = text.lstrip().startswith("+")
    digits = re.sub(r"\D", "", text)
    if len(digits) < 7 or len(digits) > 17:
        return None, []
    if digits.startswith("00"):
        digits, plus = digits[2:], True
    attempts: list[tuple[str, str | None, list[str]]] = []
    if plus:
        attempts.append(("+" + digits, None, []))
    else:
        attempts.append((digits, region, []))  # national, e.g. 05XXXXXXXX
        attempts.append(("+" + digits, None, []))  # international without "+", e.g. 9665XXXXXXXX
    for cand, reg, extra in attempts:
        try:
            num = phonenumbers.parse(cand, reg)
        except phonenumbers.NumberParseException:
            continue
        if phonenumbers.is_valid_number(num):
            e164 = phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)
            return e164, extra + _repairs(digits, plus, e164, region)
    sa = _saudi_fallback(digits, plus, region)
    return (sa, _repairs(digits, plus, sa, region)) if sa else (None, [])


def _repairs(digits: str, plus: bool, e164: str, region: str) -> list[str]:
    """Which non-obvious repairs turned `digits` into `e164`."""
    out = []
    cc = str(phonenumbers.country_code_for_region(region))
    meta = phonenumbers.PhoneMetadata.metadata_for_region(region)
    trunk = (meta.national_prefix if meta else None) or ""
    if (
        trunk == "0"
        and not plus
        and not digits.startswith(cc)
        and not digits.startswith(trunk)
        and e164.startswith("+" + cc)
    ):
        out.append("missing_zero")  # 5XXXXXXXX: the national 0 was dropped (often by Excel)
    # +966 05..., 9660 5..., 009660 5...: an extra national 0 after the country code.
    rest = digits[len(cc) :] if digits.startswith(cc) else ""
    if rest.startswith("0") and ("+" + cc + rest[1:]) == e164:
        out.append("trunk_zero")
    return out


# Saudi numbers that libphonenumber's metadata may not know yet (new mobile ranges such as 052,
# MVNO ranges) or lists as unallocated. Mobile: 5 + 8 digits. Landline: 1[1-7] + 7 digits
# (011 Riyadh, 012 Makkah/Jeddah, 013 Eastern Province, 014, 016, 017).
_SA_MOBILE = re.compile(r"^5\d{8}$")
_SA_LANDLINE = re.compile(r"^1[1-7]\d{7}$")


def _saudi_national(digits: str, plus: bool, region: str) -> str | None:
    """The 9-digit Saudi national number, or None when the input is not a Saudi number."""
    if digits.startswith("966"):
        rest = digits[3:]
        if len(rest) == 10 and rest.startswith("0"):
            rest = rest[1:]
        return rest if len(rest) == 9 else None
    if plus:
        return None  # an explicit other country code
    if region == "SA":
        if digits.startswith("0") and len(digits) == 10:
            return digits[1:]
        if len(digits) == 9 and digits[0] in "15":
            return digits
    return None


def _saudi_fallback(digits: str, plus: bool, region: str) -> str | None:
    nsn = _saudi_national(digits, plus, region)
    if nsn and (_SA_MOBILE.match(nsn) or _SA_LANDLINE.match(nsn)):
        return "+966" + nsn
    return None


def normalize_phone(raw: object, default_region: str | None = None) -> str | None:
    """Return the number in E.164 format, or None when it is not a valid phone number."""
    return check_phone(raw, default_region).e164


def org_region(db) -> str:
    """The company's phone region (Workspace -> profile), falling back to the server default (SA)."""
    from sqlalchemy import select

    from app.models import BusinessProfile

    try:
        value = db.execute(select(BusinessProfile.phone_region)).scalars().first()
    except Exception:  # noqa: BLE001 - never block a phone check on a settings read
        value = None
    return (value or default_region()).upper()


def phone_kind(e164: str | None) -> str:
    """mobile | landline | other (SMS and WhatsApp only make sense for mobiles)."""
    if not e164:
        return "other"
    if e164.startswith("+9665"):
        return "mobile"
    if e164.startswith("+9661"):
        return "landline"
    try:
        t = phonenumbers.number_type(phonenumbers.parse(e164, None))
    except phonenumbers.NumberParseException:
        return "other"
    if t in (phonenumbers.PhoneNumberType.MOBILE, phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE):
        return "mobile"
    return "landline" if t == phonenumbers.PhoneNumberType.FIXED_LINE else "other"
