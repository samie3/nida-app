"""Phase 4 pure logic: Hijri dates, dialect cues, best-time learning, A/B statistics, percentiles, research parsing."""

from datetime import date, timedelta

import pytest

from app.compliance.engine import Rules, parse_hhmm
from app.smart import ab_test, best_time, dialect, hijri, metrics, research
from tests.calls_helpers import OPEN, RIYADH, local


def test_hijri_umm_al_qura_dates_are_exact():
    assert hijri.to_hijri(date(2026, 12, 11)) == (1448, 7, 2)
    assert hijri.to_hijri(date(2026, 2, 18)) == (1447, 9, 1)  # 1 Ramadan 1447
    assert hijri.spoken(date(2026, 12, 11), "ar") == "الجمعة 2 رجب 1448هـ (11 ديسمبر 2026م)"
    assert hijri.spoken(date(2026, 12, 11), "en").startswith("Friday 2 Rajab 1448 AH")


def test_hijri_prompt_block_lists_the_week_already_converted():
    block = hijri.prompt_block(OPEN, "Asia/Riyadh", "ar")
    assert "Today is الأربعاء 29 جمادى الآخرة 1448هـ" in block
    assert "do not calculate Hijri dates yourself" in block
    assert block.count("\n- ") == 6  # the next six days


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ازيك عامل ايه انا عايز اعرف دلوقتي", "egyptian"),
        ("وش السالفة ابي اعرف زين", "najdi"),
        ("شو بدك هلق", "levantine"),
        ("شلونك وايد زين", "gulf"),
        ("أهلين", None),
        ("", None),
    ],
)
def test_dialect_detection(text, expected):
    assert dialect.detect(text) == expected


def _samples(hour_answered: dict[int, tuple[int, int]], weekday: int = 2) -> list[best_time.Sample]:
    out = []
    for hour, (answered, total) in hour_answered.items():
        out += [best_time.Sample(weekday, hour, i < answered) for i in range(total)]
    return out


def test_best_time_profile_prefers_hours_that_answer():
    org = _samples({11: (1, 10), 17: (8, 10)})
    prof = best_time.build_profile(org)
    assert prof.best_hours(1) == [17]
    assert prof.hour_rate[17] > prof.hour_rate[11]
    # the lead's own history pulls its hours: this lead only answers at 11
    lead = _samples({11: (5, 5), 17: (0, 5)})
    mine = best_time.build_profile(org, lead)
    assert mine.hour_rate[11] > mine.hour_rate[17]


def _rules() -> Rules:
    return Rules(
        tz=RIYADH,
        start=parse_hhmm("09:00"),
        end=parse_hhmm("22:00"),
        days=[0, 1, 2, 3, 4, 5, 6],
        prayer_pause=True,
        latitude=21.5433,
        longitude=39.1728,
        before=5,
        after=25,
        jumuah_before=45,
        jumuah_after=60,
        ramadan=False,
        stopped=False,
    )


def test_best_time_plan_moves_to_an_allowed_better_hour():
    prof = best_time.build_profile(_samples({10: (1, 12), 17: (10, 12)}))
    p = best_time.plan(prof, _rules(), OPEN, min_samples=20)
    assert not p.call_now and p.reason == "better_later"
    assert p.best_at.astimezone(RIYADH).hour == 17 and p.best_at > OPEN
    # learning: not enough calls yet → call now
    assert best_time.plan(prof, _rules(), OPEN, min_samples=500).reason == "learning"
    # the better hour is outside the campaign window → call now
    p2 = best_time.plan(prof, _rules(), OPEN, window=(parse_hhmm("09:00"), parse_hhmm("13:00")))
    assert p2.call_now


def test_best_time_never_lands_in_a_prayer_pause():
    # Maghrib in Jeddah ~17:41: the 17:xx slot starts at 17:05, inside the pause window? It must be allowed.
    prof = best_time.build_profile(_samples({10: (0, 12), 18: (12, 12)}))
    p = best_time.plan(prof, _rules(), OPEN, min_samples=20)
    from app.compliance.engine import check_time

    if not p.call_now:
        assert check_time(_rules(), p.best_at).allowed


def test_z_test_and_percentile():
    assert ab_test.z_test(8, 10, 1, 10) < 0.01
    assert ab_test.z_test(5, 10, 5, 10) == pytest.approx(1.0)
    assert ab_test.z_test(1, 0, 1, 10) is None
    vals = [300, 400, 500, 600, 700, 800, 900, 1000, 1100, 2500]
    assert metrics.percentile(vals, 50) == 700
    assert metrics.percentile(vals, 95) == 2500
    assert metrics.percentile([], 50) is None


def test_research_parses_business_page_and_respects_robots():
    html = """<html><head><title>Riyadh Dental Lab</title>
    <meta name="description" content="Digital crowns delivered in 48 hours across KSA.">
    <script>var x = "ignore me";</script></head>
    <body><h1>Fast digital crowns</h1><p>We serve more than 300 clinics in Riyadh, Jeddah and Dammam every month.</p></body></html>"""
    page = research.parse_page(html)
    assert page["title"] == "Riyadh Dental Lab"
    assert page["description"].startswith("Digital crowns")
    assert page["headings"] == ["Fast digital crowns"]
    assert "ignore me" not in str(page)

    def fetch(url):
        return "User-agent: *\nDisallow: /private\n"

    assert research.robots_allows(fetch, "https://x.sa/")
    assert not research.robots_allows(fetch, "https://x.sa/private/page")


def test_research_refuses_private_addresses_and_bad_schemes():
    with pytest.raises(research.UnsafeUrl):
        research.safe_get("http://127.0.0.1/admin")
    with pytest.raises(research.UnsafeUrl):
        research.safe_get("file:///etc/passwd")
    with pytest.raises(research.UnsafeUrl):
        research.safe_get("http://internal.example/", host_check=lambda h: False)


def test_free_mail_is_never_researched():
    from app.models import Contact

    assert research.website_for(Contact(email="ali@gmail.com"), None) == ""
    assert research.website_for(Contact(email="ali@acme.sa"), None) == "https://acme.sa/"


def test_local_helper_sanity():
    assert local(2026, 12, 9, 10, 30) == OPEN
    assert OPEN + timedelta(hours=1) > OPEN
