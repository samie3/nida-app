"""1.7 dialect mirror: spot the caller's Arabic dialect from their words (keyword cues, no model).

Copy of `services/api/app/smart/dialect.py` (the worker has no access to the API's code); keep the two in
sync. Used by the engine to switch to that dialect's TTS voice mid-call when dialect mirror is ON.
"""

import re

DIALECTS = ("najdi", "hijazi", "gulf", "egyptian", "levantine")

# Distinctive words per dialect. Shared Saudi words count for both Najdi and Hijazi a little.
CUES: dict[str, tuple[str, ...]] = {
    "najdi": ("وش", "ابغى", "ابي", "زين", "مره", "وشلون", "علومك", "يبه", "الحين", "ودي", "هقيت"),
    "hijazi": ("ايش", "ابغى", "مره", "دحين", "كدا", "كده", "يا شيخ", "برضو", "طيب", "فين", "زي"),
    "gulf": ("شلونك", "شلون", "وايد", "شنو", "جذي", "اشوى", "عيل", "هالحين", "يبا", "مب"),
    "egyptian": (
        "ازيك",
        "إزيك",
        "عايز",
        "عاوز",
        "دلوقتي",
        "كده",
        "ازاي",
        "إزاي",
        "مش",
        "اوي",
        "أوي",
        "بتاع",
        "خالص",
    ),
    "levantine": ("شو", "هلق", "هلأ", "كتير", "منيح", "بدي", "هيك", "ليش", "شلونك", "تمام", "يعطيك العافية"),
}


def _normalise(text: str) -> str:
    text = re.sub("[\u064b-\u0652\u0640]", "", text or "")  # harakat + tatweel
    return text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")


def scores(text: str) -> dict[str, int]:
    t = f" {_normalise(text)} "
    out = {}
    for dialect, words in CUES.items():
        n = 0
        for w in {_normalise(x) for x in words}:
            n += len(re.findall(rf"(?<![\u0600-\u06FF]){re.escape(w)}(?![\u0600-\u06FF])", t))
        out[dialect] = n
    return out


def detect(text: str, min_hits: int = 2) -> str | None:
    """The caller's dialect when the cues are clear enough, else None (stay with the default voice)."""
    s = scores(text)
    ranked = sorted(s.items(), key=lambda kv: kv[1], reverse=True)
    best, hits = ranked[0]
    if hits < min_hits or (len(ranked) > 1 and ranked[1][1] == hits):
        return None
    return best
