"""Phone-number normalisation to E.164 (e.g. 0501234567 -> +966501234567)."""

import re

import phonenumbers

# Arabic-Indic (٠-٩) and Eastern Arabic/Persian (۰-۹) digits -> ASCII.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize_phone(raw: object, default_region: str = "SA") -> str | None:
    """Return the number in E.164 format, or None when it is not a valid phone number."""
    if raw is None:
        return None
    text = str(raw).translate(_DIGITS).strip()
    if text.endswith(".0"):  # numbers read from Excel cells as floats
        text = text[:-2]
    if not text:
        return None
    plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if not digits or len(digits) < 7 or len(digits) > 15:
        return None
    if digits.startswith("00"):
        digits, plus = digits[2:], True
    candidates = []
    if plus:
        candidates.append("+" + digits)
    else:
        candidates.append(digits)  # national format in the default region (e.g. 05xxxxxxxx)
        candidates.append("+" + digits)  # international without "+" (e.g. 9665xxxxxxxx)
    for cand in candidates:
        try:
            num = phonenumbers.parse(cand, None if cand.startswith("+") else default_region)
        except phonenumbers.NumberParseException:
            continue
        if phonenumbers.is_valid_number(num):
            return phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)
    return _saudi_fallback(digits, plus, default_region)


# Saudi numbers that libphonenumber's metadata may not know yet (new mobile ranges such as 052,
# MVNO ranges) or lists as unallocated. Mobile: 5 + 8 digits. Landline: 1[1-7] + 7 digits
# (011 Riyadh, 012 Makkah/Jeddah, 013 Eastern Province, 014, 016, 017).
_SA_MOBILE = re.compile(r"^5\d{8}$")
_SA_LANDLINE = re.compile(r"^1[1-7]\d{7}$")


def _saudi_national(digits: str, plus: bool, default_region: str) -> str | None:
    """The 9-digit Saudi national number, or None when the input is not a Saudi number."""
    if digits.startswith("966") and len(digits) == 12:
        return digits[3:]
    if plus:
        return None  # an explicit other country code
    if default_region == "SA":
        if digits.startswith("0") and len(digits) == 10:
            return digits[1:]
        if len(digits) == 9 and digits[0] in "15":
            return digits
    return None


def _saudi_fallback(digits: str, plus: bool, default_region: str) -> str | None:
    nsn = _saudi_national(digits, plus, default_region)
    if nsn and (_SA_MOBILE.match(nsn) or _SA_LANDLINE.match(nsn)):
        return "+966" + nsn
    return None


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
