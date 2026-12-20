"""The shared phone normaliser (app/services/phone.py): every format people paste, type or import."""

import pytest

from app.services.phone import check_phone, normalize_phone, phone_kind

SA = "+966501234567"


@pytest.mark.parametrize(
    "raw",
    [
        "0501234567",
        "050 123 4567",
        "050-123-4567",
        "(050) 123 4567",
        "050.123.4567",
        "966501234567",
        "+966501234567",
        "+966 50 123 4567",
        "+966-50-123-4567",
        "+966 (50) 123-4567",
        "00966501234567",
        "00 966 50 123 4567",
        "tel:+966501234567",
        "  0501234567  ",
        "\u200f+966 50 123 4567\u200f",  # RTL marks copied from WhatsApp
        "\u202a0501234567\u202c",
        "\ufeff0501234567",
    ],
)
def test_plain_formats_are_not_counted_as_fixed(raw):
    c = check_phone(raw, "SA")
    assert c.e164 == SA, raw
    assert c.fixes == [], (raw, c.fixes)
    assert c.fixed is False


@pytest.mark.parametrize(
    ("raw", "fix"),
    [
        ("501234567", "missing_zero"),  # Excel dropped the leading 0
        ("501234567.0", "missing_zero"),  # ... and stored it as a float
        ("+966 0501234567", "trunk_zero"),
        ("+9660501234567", "trunk_zero"),
        ("9660501234567", "trunk_zero"),
        ("009660501234567", "trunk_zero"),
        ("٠٥٠١٢٣٤٥٦٧", "digits"),  # Arabic-Indic
        ("۰۵۰۱۲۳۴۵۶۷", "digits"),  # Persian
        ("٠٥٠-١٢٣-٤٥٦٧", "digits"),
        ("+٩٦٦٥٠١٢٣٤٥٦٧", "digits"),
        ("０５０１２３４５６７", "digits"),  # full-width
        ("0501234567 جوال", "junk"),
        ("جوال: 0501234567", "junk"),
        ("0501234567 ext 12", "junk"),
        ("0501234567 (mobile)", "junk"),
        ("0501234567 / 0551112222", "several"),
        ("0501234567, 0551112222", "several"),
    ],
)
def test_repairs_are_reported(raw, fix):
    c = check_phone(raw, "SA")
    assert c.e164 == SA, raw
    assert fix in c.fixes, (raw, c.fixes)
    assert c.fixed is True


def test_two_numbers_keep_the_first_valid_one():
    assert normalize_phone("12 / 0551112222", "SA") == "+966551112222"
    assert normalize_phone("0551112222 / 0501234567", "SA") == "+966551112222"


@pytest.mark.parametrize(
    ("raw", "e164"),
    [
        ("0521234567", "+966521234567"),  # newer mobile range (fallback when metadata lags)
        ("0591234567", "+966591234567"),
        ("0112345678", "+966112345678"),  # Riyadh landline
        ("112345678", "+966112345678"),
        ("0126543210", "+966126543210"),  # Jeddah
        ("+14155550100", "+14155550100"),
        ("001 415 555 0100", "+14155550100"),
        ("+971 50 123 4567", "+971501234567"),
        ("+20 100 123 4567", "+201001234567"),
    ],
)
def test_other_saudi_ranges_and_countries(raw, e164):
    assert normalize_phone(raw, "SA") == e164


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "123", "12345", "05012", "05012345678", "hello", "abc@x.sa", "9.66501E+11", "------", None],
)
def test_invalid(raw):
    c = check_phone(raw, "SA")
    assert c.e164 is None and c.ok is False and c.fixed is False


def test_region_changes_national_numbers():
    assert normalize_phone("0501234567", "AE") == "+971501234567"
    assert normalize_phone("050 123 4567", "ae") == "+971501234567"
    assert normalize_phone("4155550100", "US") == "+14155550100"
    assert check_phone("4155550100", "US").fixes == []  # no national 0 in the US: nothing "missing"
    assert normalize_phone("4155550100", "SA") is None
    # An explicit country code always wins over the region.
    assert normalize_phone("+966501234567", "AE") == SA


def test_default_region_is_server_setting():
    assert normalize_phone("0501234567") == SA


def test_raw_is_kept_for_reports():
    c = check_phone(" 501234567 ", "SA")
    assert c.raw == "501234567" and c.e164 == SA


def test_phone_kind():
    assert phone_kind(SA) == "mobile"
    assert phone_kind("+966112345678") == "landline"
    assert phone_kind(None) == "other"
