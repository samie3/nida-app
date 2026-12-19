"""Understand "call me in 10 minutes / tomorrow after Asr / بكرة الساعة ٥" and "don't call me again".

Rule-based on purpose: it is fast, free, testable, and works when no AI key is set.
The after-call AI can also suggest a time; whatever the source, the final time is
moved out of quiet hours and prayer pauses by the compliance engine.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_TASHKEEL = re.compile(r"[\u064B-\u0652\u0640]")


def normalize(text: str) -> str:
    t = (text or "").translate(_AR_DIGITS).lower()
    t = _TASHKEEL.sub("", t)
    t = re.sub("[أإآ]", "ا", t)
    t = t.replace("ة", "ه").replace("ى", "ي").replace("،", ",").replace("؟", "?")
    return re.sub(r"\s+", " ", t).strip()


# Number words (normalized spelling). Gulf/Hijazi dialect forms included.
_NUM_WORDS = {
    # Arabic
    "واحد": 1, "وحده": 1, "اثنين": 2, "ثنتين": 2, "ثلاث": 3, "ثلاثه": 3, "اربع": 4, "اربعه": 4,
    "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6, "سبع": 7, "سبعه": 7, "ثمان": 8, "ثمانيه": 8, "ثماني": 8,
    "تسع": 9, "تسعه": 9, "عشر": 10, "عشره": 10, "حداش": 11, "احدعش": 11, "اطناش": 12, "اثنعش": 12,
    "ربعطعش": 14, "خمسطعش": 15, "خمستعش": 15, "عشرين": 20, "ثلاثين": 30, "اربعين": 40,
    # English
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "forty five": 45, "a": 1, "an": 1, "a couple of": 2, "couple of": 2, "few": 3, "a few": 3,
}  # fmt: skip
_NUM = r"(\d{1,3}|" + "|".join(sorted((re.escape(k) for k in _NUM_WORDS), key=len, reverse=True)) + r")"


def _num(token: str) -> int:
    return int(token) if token.isdigit() else _NUM_WORDS[token]


_PRAYER_WORDS = {
    "fajr": "fajr", "الفجر": "fajr",
    "dhuhr": "dhuhr", "zuhr": "dhuhr", "duhr": "dhuhr", "الظهر": "dhuhr",
    "asr": "asr", "العصر": "asr",
    "maghrib": "maghrib", "المغرب": "maghrib",
    "isha": "isha", "العشا": "isha", "العشاء": "isha",
}  # fmt: skip

_WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
    "الاثنين": 0, "الثلاثاء": 1, "الثلوث": 1, "الاربعاء": 2, "الاربعا": 2, "الخميس": 3,
    "الجمعه": 4, "السبت": 5, "الاحد": 6,
}  # fmt: skip

# Default clock times for vague parts of the day.
MORNING, AFTERNOON, EVENING, NIGHT = time(10, 0), time(16, 0), time(19, 0), time(20, 30)
AFTER_PRAYER = timedelta(minutes=30)


@dataclass
class ParsedCallback:
    at: datetime  # local, timezone-aware
    matched: str  # the words that produced it
    kind: str  # relative | day | clock | prayer | vague


PrayerFn = Callable[[date], dict[str, datetime]]


_IN = r"(?:in|after) (?:about |around )?"


def _relative(t: str) -> tuple[timedelta, str] | None:
    patterns: list[tuple[str, Callable[[re.Match], timedelta]]] = [
        (r"(?:بعد|خلال) (?:ربع ساعه)", lambda m: timedelta(minutes=15)),
        (r"(?:بعد|خلال) (?:نص|نصف) ساعه", lambda m: timedelta(minutes=30)),
        (r"(?:بعد|خلال) ساعه ونص", lambda m: timedelta(minutes=90)),
        (r"(?:بعد|خلال) ساعتين", lambda m: timedelta(hours=2)),
        (r"(?:بعد|خلال) دقيقتين", lambda m: timedelta(minutes=2)),
        (rf"(?:بعد|خلال) {_NUM} (?:دقيقه|دقايق|دقائق|دقيقة|دقيقا)", lambda m: timedelta(minutes=_num(m[1]))),
        (rf"(?:بعد|خلال) {_NUM} (?:ساعه|ساعات)", lambda m: timedelta(hours=_num(m[1]))),
        (r"(?:بعد|خلال) (?:ساعه|ساعة)(?! (?:\d|ونص))", lambda m: timedelta(hours=1)),
        (r"(?:in|after) (?:about |around )?(?:half an hour|30 min\w*)", lambda m: timedelta(minutes=30)),
        (r"(?:in|after) (?:about )?(?:a )?quarter (?:of an )?hour", lambda m: timedelta(minutes=15)),
        (
            rf"(?:in|after) (?:about |around )?{_NUM} ?(?:minutes?|mins?)\b",
            lambda m: timedelta(minutes=_num(m[1])),
        ),
        (
            rf"(?:in|after) (?:about |around )?{_NUM} ?(?:hours?|hrs?)\b",
            lambda m: timedelta(hours=_num(m[1])),
        ),
    ]
    for pat, fn in patterns:
        m = re.search(pat, t)
        if m:
            return fn(m), m[0]
    return None


def _day(t: str, today: date) -> tuple[date, str] | None:
    checks: list[tuple[str, int]] = [
        (r"بعد بكر[ها]|بعد غد|day after tomorrow", 2),
        (r"بكر[هاة]|باكر|غدا|غدوه|الغد|tomorrow", 1),
        (r"الاسبوع (?:الجاي|القادم|الجاي)|الاسبوع الياي|next week", 7),
        (r"اليوم|today|tonight|this (?:evening|afternoon|morning)", 0),
    ]
    for pat, days in checks:
        m = re.search(pat, t)
        if m:
            return today + timedelta(days=days), m[0]
    for word, wd in _WEEKDAYS.items():
        pat = rf"\b(?:on |next )?{word}\b" if word.isascii() else rf"(?:يوم )?{word}"
        m = re.search(pat, t)
        if m:
            ahead = (wd - today.weekday()) % 7 or 7
            return today + timedelta(days=ahead), m[0]
    return None


def _clock(t: str) -> tuple[time, str] | None:
    # English "at 5", "at 5:30 pm", "5pm"
    m = re.search(
        r"\bat (\d{1,2})(?::(\d{2}))? ?(am|pm|a\.m\.|p\.m\.)?|\b(\d{1,2})(?::(\d{2}))? ?(am|pm)\b", t
    )
    if m:
        hour = int(m[1] or m[4])
        minute = int(m[2] or m[5] or 0)
        ampm = (m[3] or m[6] or "").replace(".", "")
        return _to_time(hour, minute, ampm, t), m[0]
    # Arabic "الساعه 5", "الساعه خمس ونص", "الساعه 8 الصبح"
    m = re.search(rf"(?:الساعه|ساعه) {_NUM}(?::(\d{{2}}))?( ونص| ونصف| وربع| الا ربع)?", t)
    if m:
        hour = _num(m[1])
        minute = int(m[2] or 0)
        extra = (m[3] or "").strip()
        if extra in ("ونص", "ونصف"):
            minute = 30
        elif extra == "وربع":
            minute = 15
        elif extra == "الا ربع":
            hour, minute = hour - 1, 45
        ampm = ""
        if re.search(r"صباح|الصبح|صباحا", t):
            ampm = "am"
        elif re.search(r"مساء|المسا|بالليل|الليل|العصر|الظهر", t):
            ampm = "pm"
        return _to_time(hour, minute, ampm, t), m[0]
    return None


def _to_time(hour: int, minute: int, ampm: str, _t: str) -> time:
    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    elif not ampm and 1 <= hour <= 7:
        hour += 12  # "at 5" for a sales call means 5 pm
    return time(hour % 24, minute % 60)


def _part_of_day(t: str) -> tuple[time, str] | None:
    for pat, at in (
        (r"الصباح|الصبح|صباحا|بدري|morning", MORNING),
        (r"afternoon|بعد الظهر|العصريه", AFTERNOON),
        (r"المسا|المساء|مساء|evening|tonight", EVENING),
        (r"الليل|بالليل|night", NIGHT),
    ):
        m = re.search(pat, t)
        if m:
            return at, m[0]
    return None


def _prayer(t: str) -> tuple[str, str] | None:
    for word, name in _PRAYER_WORDS.items():
        m = re.search(rf"(?:بعد |after )(?:صلاه |صلاة |the )?{word}\b" if word.isascii() else
                      rf"(?:بعد )?(?:صلاه )?{word}", t)  # fmt: skip
        if m:
            return name, m[0]
    return None


def parse_callback(text: str, now: datetime, prayers: PrayerFn | None = None) -> ParsedCallback | None:
    """Find a callback request in what the customer said. `now` must be timezone-aware local time."""
    t = normalize(text)
    if not t:
        return None
    rel = _relative(t)
    if rel:
        return ParsedCallback(now + rel[0], rel[1], "relative")

    day = _day(t, now.date())
    clock = _clock(t)
    prayer = _prayer(t) if prayers else None
    part = _part_of_day(t)
    target_day = day[0] if day else now.date()
    words = [x[1] for x in (day, clock, prayer, part) if x]

    if clock:
        at = datetime.combine(target_day, clock[0], now.tzinfo)
        if at <= now and not day:
            at += timedelta(days=1)
        return ParsedCallback(at, " ".join(words), "clock")
    if prayer and prayers:
        at = prayers(target_day)[prayer[0]] + AFTER_PRAYER
        if at <= now and not day:
            at = prayers(target_day + timedelta(days=1))[prayer[0]] + AFTER_PRAYER
        return ParsedCallback(at, " ".join(words), "prayer")
    if part:
        at = datetime.combine(target_day, part[0], now.tzinfo)
        if at <= now:
            at = at + timedelta(days=1) if not day else now + timedelta(hours=1)
        return ParsedCallback(at, " ".join(words), "day")
    if day and day[0] > now.date():
        return ParsedCallback(datetime.combine(day[0], now.timetz()), day[1], "day")
    m = re.search(
        r"\b(?:later|another time|call me back)\b|بعدين|وقت ثاني|وقت ثاني|كلمني بعدين|اتصل بعدين", t
    )
    if m:
        return ParsedCallback(now + timedelta(hours=2), m[0], "vague")
    return None


# ---------------- opt-out ----------------
_STRONG_OPT_OUT = [
    r"(?:شيل|شيلوا|احذف|احذفوا|امسح|امسحوا|الغ|الغوا) رقمي",
    r"لا (?:عاد|ترجع|ترجعون|ترجعوا) (?:تتصل|تتصلون|تتصلوا|تكلمني|تكلموني)",
    r"(?:لا|ما) (?:تتصلوا|تتصلون|تتصل|تكلموني|تكلمني) (?:علي )?(?:مره ثانيه|ابدا|ابد|نهائيا)",
    r"(?:ما|مو|مش) (?:ابي|ابغي|ابغى|اريد) (?:اي )?(?:اتصالات|مكالمات|اتصال)",
    r"(?:وقفوا|بطلوا|بطل|وقف) (?:الاتصال|اتصالاتكم|تتصلون|تتصلوا)",
    r"\b(?:stop calling|remove my number|take me off|unsubscribe|never call)\b",
    r"\b(?:do not|don'?t) call me (?:again|anymore|any more)\b",
]
_WEAK_OPT_OUT = [
    r"لا (?:تتصل|تتصلون|تتصلوا|تكلمني|تكلموني)",
    r"\b(?:don'?t call me|do not call me)\b",
]


def detect_opt_out(text: str) -> bool:
    """True if the customer asked not to be called again. "Don't call now, call tomorrow" is not opt-out."""
    t = normalize(text)
    if any(re.search(p, t) for p in _STRONG_OPT_OUT):
        return True
    if any(re.search(p, t) for p in _WEAK_OPT_OUT):
        return parse_callback(text, datetime.now().astimezone()) is None
    return False
