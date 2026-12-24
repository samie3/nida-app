"""Search boxes: typed % / _ are literal, and Arabic-Indic digits find ASCII phone numbers."""

from sqlalchemy.dialects import postgresql

from app.search import contact_search, like_contains, phone_digits


def _sql(cond) -> str:
    return str(cond.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def test_like_contains_escapes_wildcards():
    assert like_contains("50%") == "%50\\%%"
    assert like_contains("a_b") == "%a\\_b%"
    assert like_contains("c:\\x") == "%c:\\\\x%"
    assert like_contains("  Ali ") == "%Ali%"


def test_phone_digits_reads_arabic_and_persian_digits():
    assert phone_digits("٠٥٠ ١٢٣") == "50123"
    assert phone_digits("۰۵۵-۱") == "551"
    assert phone_digits("0501234567") == "501234567"
    assert phone_digits("Ali") == ""
    assert phone_digits("²³") == ""  # superscripts are not phone digits


def test_contact_search():
    assert contact_search("   ") is None
    sql = _sql(contact_search("٠٥٥"))
    assert "contacts.phone ILIKE '%%55%%'" in sql
    assert "full_name" in sql and "email" in sql and "city" in sql
    # A name with no digits does not add a phone condition.
    assert "phone" not in _sql(contact_search("Sara"))
