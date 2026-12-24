"""Search helpers shared by the list endpoints (leads, board, deals, companies, inbox, social)."""

from sqlalchemy import or_

from app.models import Contact

# Arabic-Indic and Persian digits typed in a search box ("٠٥٠…") are read as "050…".
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def like_contains(q: str) -> str:
    """An ILIKE pattern that finds `q` anywhere, taken literally.

    `%`, `_` and `\\` typed by the user are escaped, so searching "50%" or "a_b" no longer matches
    everything. PostgreSQL's default LIKE escape character is the backslash.
    """
    esc = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


def phone_digits(q: str) -> str:
    """The ASCII digits of a typed phone search, leading zeros dropped ("٠٥٠ ١٢٣" -> "50123")."""
    return "".join(ch for ch in q.translate(_DIGITS) if ch in "0123456789").lstrip("0")


def contact_search(q: str):
    """Condition matching a contact by name, email, city or phone (any digit style), or None."""
    q = q.strip()
    if not q:
        return None
    like = like_contains(q)
    conds = [Contact.full_name.ilike(like), Contact.email.ilike(like), Contact.city.ilike(like)]
    digits = phone_digits(q)
    if digits:
        conds.append(Contact.phone.ilike(f"%{digits}%"))
    return or_(*conds)
