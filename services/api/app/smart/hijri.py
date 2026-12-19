"""6.7: Hijri (Umm al-Qura) dates the AI can say naturally on a call.

Conversion uses `hijridate` (MIT, pure Python, official Umm al-Qura tables). The model never has to
compute a Hijri date itself: we hand it today and the next days already converted.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from hijridate import Gregorian

MONTHS_AR = [
    "محرم",
    "صفر",
    "ربيع الأول",
    "ربيع الآخر",
    "جمادى الأولى",
    "جمادى الآخرة",
    "رجب",
    "شعبان",
    "رمضان",
    "شوال",
    "ذو القعدة",
    "ذو الحجة",
]
MONTHS_EN = [
    "Muharram",
    "Safar",
    "Rabi al-Awwal",
    "Rabi al-Thani",
    "Jumada al-Ula",
    "Jumada al-Akhirah",
    "Rajab",
    "Shaban",
    "Ramadan",
    "Shawwal",
    "Dhu al-Qadah",
    "Dhu al-Hijjah",
]
G_MONTHS_AR = [
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "سبتمبر",
    "أكتوبر",
    "نوفمبر",
    "ديسمبر",
]
DAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
DAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def to_hijri(d: date) -> tuple[int, int, int]:
    h = Gregorian(d.year, d.month, d.day).to_hijri()
    return h.year, h.month, h.day


def spoken(d: date, lang: str = "ar") -> str:
    """'الجمعة ٢٠ جمادى الآخرة ١٤٤٨هـ (١١ ديسمبر)' style, but with Western digits for the model."""
    y, m, day = to_hijri(d)
    if lang == "ar":
        greg = f"{d.day} {G_MONTHS_AR[d.month - 1]} {d.year}م"
        return f"{DAYS_AR[d.weekday()]} {day} {MONTHS_AR[m - 1]} {y}هـ ({greg})"
    return f"{DAYS_EN[d.weekday()]} {day} {MONTHS_EN[m - 1]} {y} AH ({d.strftime('%-d %B %Y')})"


def prompt_block(now: datetime, tz: str = "Asia/Riyadh", lang: str = "ar", days: int = 7) -> str:
    today = now.astimezone(ZoneInfo(tz or "Asia/Riyadh")).date()
    lines = [f"- {spoken(today + timedelta(days=i), lang)}" for i in range(days)]
    return (
        "Dates (already converted, do not calculate Hijri dates yourself):\n"
        f"Today is {spoken(today, lang)}.\n"
        "Next days:\n" + "\n".join(lines[1:]) + "\n"
        "When you mention a day or date to an Arabic speaker, say the weekday and, when it helps,"
        " the Hijri date naturally (for example 'يوم الأحد ٢٢ جمادى الآخرة'), and add the Gregorian"
        " date if they use it. Don't read out years unless asked."
    )
