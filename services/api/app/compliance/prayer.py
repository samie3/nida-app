"""Prayer times computed locally (no network, no extra dependency).

Standard astronomical formulas (sun declination + equation of time), with the
Umm al-Qura convention used in Saudi Arabia:
  * Fajr: sun 18.5 degrees below the horizon
  * Dhuhr: solar noon (+1 minute safety)
  * Asr: shadow = 1x object length + noon shadow (standard / Shafi'i)
  * Maghrib: sunset (sun's upper edge at the horizon, 0.833 degrees)
  * Isha: 90 minutes after Maghrib (120 minutes in Ramadan)

Accuracy is within ~2 minutes of the official Umm al-Qura timetable, which is
more than enough for a pause window that already has buffers on both sides.
We wrote this ourselves instead of using an LGPL library (product code must stay
MIT/BSD/Apache, see AGENTS.md).
"""

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

PRAYERS = ("fajr", "dhuhr", "asr", "maghrib", "isha")

# Saudi cities offered in the dashboard. Any other place can be set with latitude/longitude.
CITIES: dict[str, tuple[str, str, float, float]] = {
    # key: (Arabic name, English name, latitude, longitude)
    "jeddah": ("جدة", "Jeddah", 21.5433, 39.1728),
    "riyadh": ("الرياض", "Riyadh", 24.7136, 46.6753),
    "makkah": ("مكة المكرمة", "Makkah", 21.4225, 39.8262),
    "madinah": ("المدينة المنورة", "Madinah", 24.5247, 39.5692),
    "dammam": ("الدمام", "Dammam", 26.4207, 50.0888),
    "khobar": ("الخبر", "Al Khobar", 26.2172, 50.1971),
    "taif": ("الطائف", "Taif", 21.2703, 40.4158),
    "tabuk": ("تبوك", "Tabuk", 28.3835, 36.5662),
    "abha": ("أبها", "Abha", 18.2465, 42.5117),
    "buraidah": ("بريدة", "Buraidah", 26.3260, 43.9750),
    "hail": ("حائل", "Hail", 27.5114, 41.7208),
    "jazan": ("جازان", "Jazan", 16.8892, 42.5511),
    "najran": ("نجران", "Najran", 17.5656, 44.2289),
    "hofuf": ("الأحساء", "Al Ahsa", 25.3830, 49.5860),
    "yanbu": ("ينبع", "Yanbu", 24.0895, 38.0618),
    "khamis": ("خميس مشيط", "Khamis Mushait", 18.3000, 42.7333),
}


@dataclass(frozen=True)
class Method:
    fajr_angle: float = 18.5
    isha_minutes: int = 90
    isha_minutes_ramadan: int = 120
    asr_factor: int = 1
    dhuhr_offset_min: float = 1.0


UMM_AL_QURA = Method()


def _d2r(d: float) -> float:
    return d * math.pi / 180.0


def _r2d(r: float) -> float:
    return r * 180.0 / math.pi


def _fix(a: float, b: float) -> float:
    a = a - b * math.floor(a / b)
    return a + b if a < 0 else a


def _julian(d: date) -> float:
    y, m = d.year, d.month
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + a // 4
    return math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1)) + d.day + b - 1524.5


def _sun(jd: float) -> tuple[float, float]:
    """Return (declination in degrees, equation of time in hours) for a Julian day."""
    n = jd - 2451545.0
    g = _fix(357.529 + 0.98560028 * n, 360)
    q = _fix(280.459 + 0.98564736 * n, 360)
    lam = _fix(q + 1.915 * math.sin(_d2r(g)) + 0.020 * math.sin(_d2r(2 * g)), 360)
    e = 23.439 - 0.00000036 * n
    ra = _r2d(math.atan2(math.cos(_d2r(e)) * math.sin(_d2r(lam)), math.cos(_d2r(lam)))) / 15.0
    ra = _fix(ra, 24)
    eqt = q / 15.0 - ra
    eqt = (eqt + 12) % 24 - 12  # keep within +-12 h
    decl = _r2d(math.asin(math.sin(_d2r(e)) * math.sin(_d2r(lam))))
    return decl, eqt


def _noon(jd: float, t: float) -> float:
    _, eqt = _sun(jd + t / 24.0)
    return _fix(12 - eqt, 24)


def _hour_angle_time(jd: float, angle: float, t: float, lat: float, before_noon: bool) -> float:
    decl, _ = _sun(jd + t / 24.0)
    noon = _noon(jd, t)
    cos_h = (-math.sin(_d2r(angle)) - math.sin(_d2r(decl)) * math.sin(_d2r(lat))) / (
        math.cos(_d2r(decl)) * math.cos(_d2r(lat))
    )
    cos_h = max(-1.0, min(1.0, cos_h))
    h = _r2d(math.acos(cos_h)) / 15.0
    return noon - h if before_noon else noon + h


def _asr_angle(jd: float, t: float, lat: float, factor: int) -> float:
    decl, _ = _sun(jd + t / 24.0)
    return -_r2d(math.atan(1.0 / (factor + math.tan(_d2r(abs(lat - decl))))))


def prayer_times(
    day: date,
    latitude: float,
    longitude: float,
    tz: str | ZoneInfo = "Asia/Riyadh",
    *,
    ramadan: bool = False,
    method: Method = UMM_AL_QURA,
) -> dict[str, datetime]:
    """The five prayer times for `day` at a place, as timezone-aware local datetimes."""
    zone = tz if isinstance(tz, ZoneInfo) else ZoneInfo(tz)
    offset_h = datetime(day.year, day.month, day.day, 12, tzinfo=zone).utcoffset().total_seconds() / 3600
    jd = _julian(day) - longitude / (15 * 24.0)

    # Two passes: approximate times first, then refine with the sun position at those times.
    t = {"fajr": 5.0, "sunrise": 6.0, "dhuhr": 12.0, "asr": 13.0, "maghrib": 18.0}
    for _ in range(2):
        t = {
            "fajr": _hour_angle_time(jd, method.fajr_angle, t["fajr"], latitude, True),
            "sunrise": _hour_angle_time(jd, 0.833, t["sunrise"], latitude, True),
            "dhuhr": _noon(jd, t["dhuhr"]),
            "asr": _hour_angle_time(
                jd, _asr_angle(jd, t["asr"], latitude, method.asr_factor), t["asr"], latitude, False
            ),
            "maghrib": _hour_angle_time(jd, 0.833, t["maghrib"], latitude, False),
        }

    shift = offset_h - longitude / 15.0

    def at(hours: float) -> datetime:
        base = datetime(day.year, day.month, day.day, tzinfo=zone)
        return base + timedelta(minutes=round((hours + shift) * 60))

    maghrib = at(t["maghrib"])
    isha_gap = method.isha_minutes_ramadan if ramadan else method.isha_minutes
    return {
        "fajr": at(t["fajr"]),
        "dhuhr": at(t["dhuhr"]) + timedelta(minutes=method.dhuhr_offset_min),
        "asr": at(t["asr"]),
        "maghrib": maghrib,
        "isha": maghrib + timedelta(minutes=isha_gap),
    }
