"""Compliance engine: allowed hours, prayer-time pause (computed locally), Jumu'ah, DNC, consent."""

from datetime import date, datetime, time

import pytest

from app.compliance.engine import Rules, check_contact, check_time, next_allowed
from app.compliance.prayer import prayer_times
from app.db import SessionLocal
from app.models import Consent, Contact, DncEntry
from app.tenancy import scope_session
from tests.calls_helpers import RIYADH, local
from tests.helpers import make_org


def rules(**kw) -> Rules:
    base = dict(
        tz=RIYADH,
        start=time(9),
        end=time(22),
        days=[0, 1, 2, 3, 4, 5, 6],
        prayer_pause=True,
        latitude=21.5433,
        longitude=39.1728,
        before=5,
        after=25,
        jumuah_before=45,
        jumuah_after=60,
        ramadan=False,
    )
    base.update(kw)
    return Rules(**base)


# Published Umm al-Qura times (ummahapi.com / timesprayer.com / alweeam.com.sa, 9 Dec 2026).
@pytest.mark.parametrize(
    ("lat", "lng", "expected"),
    [
        (
            21.5433,
            39.1728,
            {"fajr": "05:28", "dhuhr": "12:16", "asr": "15:20", "maghrib": "17:41", "isha": "19:11"},
        ),
        (
            24.7136,
            46.6753,
            {"fajr": "05:03", "dhuhr": "11:46", "asr": "14:45", "maghrib": "17:05", "isha": "18:35"},
        ),
    ],
)
def test_prayer_times_match_umm_al_qura_within_two_minutes(lat, lng, expected):
    got = prayer_times(date(2026, 12, 9), lat, lng, RIYADH)
    for name, hhmm in expected.items():
        h, m = map(int, hhmm.split(":"))
        ref = datetime(2026, 12, 9, h, m, tzinfo=RIYADH)
        assert abs((got[name] - ref).total_seconds()) <= 120, (name, got[name], ref)


def test_ramadan_moves_isha_to_two_hours_after_maghrib():
    normal = prayer_times(date(2026, 12, 9), 21.5, 39.2, RIYADH)
    ramadan = prayer_times(date(2026, 12, 9), 21.5, 39.2, RIYADH, ramadan=True)
    assert (ramadan["isha"] - normal["maghrib"]).total_seconds() == 120 * 60


def test_allowed_hours_default_9_to_22():
    r = rules()
    assert check_time(r, local(2026, 12, 9, 10, 30)).allowed
    early = check_time(r, local(2026, 12, 9, 8, 59))
    assert not early.allowed and early.reason == "outside_hours"
    assert early.until == datetime(2026, 12, 9, 9, 0, tzinfo=RIYADH)
    late = check_time(r, local(2026, 12, 9, 21, 58))  # no new call in the last 5 minutes
    assert not late.allowed and late.until == datetime(2026, 12, 10, 9, 0, tzinfo=RIYADH)
    assert not check_time(r, local(2026, 12, 9, 22, 30)).allowed


def test_prayer_pause_blocks_around_asr_and_says_until_when():
    d = check_time(rules(), local(2026, 12, 9, 15, 25))
    assert not d.allowed and d.reason == "prayer" and d.detail["prayer"] == "asr"
    assert d.until.astimezone(RIYADH).strftime("%H:%M") == "15:45"
    assert check_time(rules(prayer_pause=False), local(2026, 12, 9, 15, 25)).allowed
    assert check_time(rules(), local(2026, 12, 9, 15, 50)).allowed


def test_friday_jumuah_pause_is_longer():
    wednesday = local(2026, 12, 9, 13, 0)
    friday = local(2026, 12, 11, 13, 0)
    assert check_time(rules(), wednesday).allowed
    d = check_time(rules(), friday)
    assert not d.allowed and d.detail["prayer"] == "jumuah"


def test_days_off_and_campaign_window_and_stop_all():
    r = rules(days=[0, 1, 3, 4, 5, 6])  # Wednesday off
    d = check_time(r, local(2026, 12, 9, 10, 30))
    assert d.reason == "day_off" and d.until == datetime(2026, 12, 10, 9, 0, tzinfo=RIYADH)
    assert not check_time(rules(), local(2026, 12, 9, 10, 30), window=(time(11), time(20))).allowed
    assert check_time(rules(stopped=True), local(2026, 12, 9, 10, 30)).reason == "stopped"


def test_next_allowed_skips_prayer_and_night():
    r = rules()
    assert next_allowed(r, local(2026, 12, 9, 15, 25)).astimezone(RIYADH).strftime("%H:%M") == "15:45"
    nxt = next_allowed(r, local(2026, 12, 9, 23, 0)).astimezone(RIYADH)
    assert (nxt.day, nxt.hour, nxt.minute) == (10, 9, 0)


def test_contact_rules_dnc_and_consent():
    org_id, _ = make_org("Org", "owner@org.com")
    with scope_session(SessionLocal(), org_id) as db:
        c = Contact(full_name="A", phone="+966500000001")
        no_phone = Contact(full_name="B", email="b@x.com")
        db.add_all([c, no_phone])
        db.flush()
        assert check_contact(db, c, purpose="promo").reason == "no_consent"
        assert check_contact(db, c, purpose="service").allowed
        assert check_contact(db, c, purpose="promo", requested_callback=True).allowed
        assert check_contact(db, no_phone, purpose="service").reason == "no_phone"
        db.add(Consent(contact_id=c.id, channel="call", status="granted", proof="form"))
        db.flush()
        assert check_contact(db, c, purpose="promo").allowed
        db.add(Consent(contact_id=c.id, channel="all", status="revoked", proof="asked to stop"))
        db.flush()
        assert check_contact(db, c, purpose="promo").reason == "no_consent"  # latest consent wins
        db.add(DncEntry(phone=c.phone, reason="x"))
        db.flush()
        assert check_contact(db, c, purpose="service").reason == "dnc"  # DNC beats everything
        assert check_contact(db, c, purpose="promo", requested_callback=True).reason == "dnc"
