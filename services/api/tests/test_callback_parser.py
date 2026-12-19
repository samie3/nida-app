"""Callback requests and opt-out phrases, Arabic (incl. Gulf dialect, Arabic digits) and English."""

from datetime import datetime

import pytest

from app.compliance.callbacks import detect_opt_out, parse_callback
from app.compliance.prayer import prayer_times
from tests.calls_helpers import RIYADH

NOW = datetime(2026, 12, 9, 14, 0, tzinfo=RIYADH)  # Wednesday 2 pm


def prayers(d):
    return prayer_times(d, 21.5433, 39.1728, RIYADH)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("call me in 10 minutes", "Wed 14:10"),
        ("Can you call me in ten minutes?", "Wed 14:10"),
        ("in an hour please", "Wed 15:00"),
        ("call me in 2 hours", "Wed 16:00"),
        ("call me tomorrow", "Thu 14:00"),
        ("tomorrow at 5", "Thu 17:00"),
        ("tomorrow at 10:30 am", "Thu 10:30"),
        ("call me tomorrow after Asr", "Thu 15:51"),
        ("on Sunday morning", "Sun 10:00"),
        ("كلمني بعد عشر دقايق", "Wed 14:10"),
        ("اتصل علي بعد ١٠ دقائق", "Wed 14:10"),
        ("بعد ربع ساعة", "Wed 14:15"),
        ("بعد نص ساعة", "Wed 14:30"),
        ("بعد ساعة", "Wed 15:00"),
        ("بعد ساعتين", "Wed 16:00"),
        ("كلمني بكرة", "Thu 14:00"),
        ("غداً إن شاء الله", "Thu 14:00"),
        ("بعد بكرة", "Fri 14:00"),
        ("كلمني بكرة الساعة ٥", "Thu 17:00"),
        ("بكره بعد العصر", "Thu 15:51"),
        ("اتصل بعد المغرب", "Wed 18:11"),
        ("مشغول الحين، كلمني بعد صلاة العشاء", "Wed 19:41"),
        ("الأسبوع الجاي", "Wed 14:00"),
        ("يوم الأحد الصبح", "Sun 10:00"),
        ("الساعة ثمان ونص بالليل", "Wed 20:30"),
    ],
)
def test_parse_callback(text, expected):
    got = parse_callback(text, NOW, prayers)
    assert got is not None, text
    assert got.at.strftime("%a %H:%M") == expected, (text, got)


def test_next_week_is_seven_days_later():
    assert parse_callback("الأسبوع الجاي", NOW, prayers).at.day == 16


def test_past_clock_time_today_rolls_to_tomorrow():
    got = parse_callback("call me at 11 am", NOW, prayers)
    assert got.at.strftime("%a %H:%M") == "Thu 11:00"


@pytest.mark.parametrize("text", ["hello, who is this?", "مين معي؟", "I am at the hospital", "نعم مهتم"])
def test_no_callback_in_normal_talk(text):
    assert parse_callback(text, NOW, prayers) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("لا تتصل علي مرة ثانية", True),
        ("شيلوا رقمي لو سمحت", True),
        ("لا عاد تتصلون", True),
        ("ما ابي اتصالات", True),
        ("please stop calling me", True),
        ("don't call me again", True),
        ("remove my number", True),
        ("لا تتصل الحين، كلمني بكرة", False),  # "not now" is a callback, not an opt-out
        ("مو مهتم", False),
        ("not interested right now", False),
    ],
)
def test_detect_opt_out(text, expected):
    assert detect_opt_out(text) is expected
