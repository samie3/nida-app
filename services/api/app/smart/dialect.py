"""1.7: Arabic dialect detection from what the caller says (keyword cues, no model needed).

The same small cue list lives in the voice worker (`voice_worker/engine/dialect.py`) so a live call can
switch voice mid-call; this copy is used for after-call tagging and for tests of the API side.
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
