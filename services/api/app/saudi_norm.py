"""Everyday spoken Saudi Arabic cleanup for text that a voice will read aloud.

Removes formal (MSA) tanween endings so voices say the everyday Saudi form:
  ريالاً / ريالا -> ريال,  أياماً -> أيام,  دقيقةً -> دقيقة,  شكراً -> شكرا,  جداً -> مرة ...
and writes currency the spoken way: SAR / ر.س / ﷼ -> ريال.  Pure functions, no I/O, microseconds per line.
Controlled by the setting saudi_pronunciation_norm (default on).
"""

import re

_TANWEEN = "\u064b\u064c\u064d"
_TANWEEN_RE = re.compile("[" + _TANWEEN + "]")
_HARAKAT_RE = re.compile("[\u064b-\u0652\u0670]")
_LETTER = "\u0621-\u064a"
_BEFORE = "(?<![" + _LETTER + "])"

# Words whose final alef belongs to the word (شكراً -> شكرا, not شكر).
_PREFIXES = {"و", "ف", "ب", "ل", "ك", "وب", "ول", "ال", "وال", "فال", "بال", "لل", "ولل"}
_KEEP_ALEF = {
    "شكرا",
    "اهلا",
    "أهلا",
    "مرحبا",
    "عفوا",
    "ايضا",
    "أيضا",
    "جدا",
    "هلا",
    "سهلا",
    "احيانا",
    "أحيانا",
    "دائما",
    "غالبا",
    "تقريبا",
    "حالا",
    "فورا",
    "ابدا",
    "أبدا",
    "قطعا",
    "اخيرا",
    "أخيرا",
    "اولا",
    "أولا",
    "ثانيا",
    "ثالثا",
    "حاليا",
    "سابقا",
    "لاحقا",
    "مؤخرا",
    "فعلا",
    "حقا",
    "طبعا",
    "اصلا",
    "أصلا",
    "مثلا",
    "خصوصا",
    "عموما",
    "تماما",
    "مطلقا",
    "معا",
    "جميعا",
    "اهلين",
    "رجاء",
    "مساء",
    "صباحا",
    "نساء",
    "سماء",
    "هواء",
    "دواء",
    "غداء",
    "عشاء",
    "شتاء",
    "لقاء",
    "بناء",
    "انشاء",
    "انتهاء",
    "ابتداء",
    "اثناء",
    "أثناء",
    "وراء",
    "سواء",
    "دعاء",
    "نداء",
    "استثناء",
    "انا",
    "أنا",
    "هنا",
    "لذا",
    "اذا",
    "إذا",
    "كذا",
    "ماذا",
    "لماذا",
    "كما",
    "بما",
    "لما",
    "مما",
    "يا",
    "ما",
    "لا",
}
_WORDS = [
    ("ريال(?:ا\u064b|\u064bا|\u064b)", "ريال"),
    ("ريالات[\u064b\u064c\u064d]?", "ريال"),
    ("جزيلا\u064b?", "جزيلا"),
    ("جدا(?:\u064b|ا\u064b)?", "مرة"),
    ("أياما\u064b?|اياما\u064b?", "أيام"),
    ("يوما\u064b", "يوم"),
    ("أسبوعا\u064b|اسبوعا\u064b", "أسبوع"),
    ("شهرا\u064b", "شهر"),
    ("كثيرا\u064b", "كثير"),
    ("قليلا\u064b", "قليل"),
]
_WORD_RES = [(re.compile(_BEFORE + p + "(?![" + _LETTER + _TANWEEN + "])"), r) for p, r in _WORDS]

_CURRENCY_BEFORE = re.compile(r"(?<![A-Za-z])(?:SAR|SR)\s*\.?\s*(?=\d)", re.I)
_CURRENCY_AFTER = re.compile(r"(?:(?<![A-Za-z])(?:SAR|SR)\b|\bRiyals?\b|ر\s*\.\s*س\s*\.?|﷼)", re.I)

_ALEF_TANWEEN = re.compile("([" + _LETTER + "]+?)ا(?:\u064b|\u064bا)(?![" + _LETTER + "])")
_BARE_RIYAL = re.compile(_BEFORE + "(?:ريالا|أياما|اياما)(?![" + _LETTER + "])")


def _bare(w):
    return _HARAKAT_RE.sub("", w)


def _fix_alef_tanween(m):
    stem = m.group(1)
    full = stem + "ا"
    bf = _bare(full)
    if bf in _KEEP_ALEF or any(
        len(bf) > len(k) and bf.endswith(k) and bf[: -len(k)] in _PREFIXES for k in _KEEP_ALEF
    ):
        return full  # شكراً -> شكرا (the alef is part of the word)
    if stem.endswith("\u0621") or stem.endswith("\u0627"):
        return full  # مساءً -> مساء
    return stem  # ريالاً -> ريال, أياماً -> أيام


def normalize(text):
    """Return text as it is said in everyday Saudi speech (tanween removed, currency = ريال)."""
    t = str(text or "")
    if not t:
        return t
    t = _CURRENCY_BEFORE.sub("ريال ", t)
    t = _CURRENCY_AFTER.sub("ريال", t)
    for rx, rep in _WORD_RES:
        t = rx.sub(rep, t)
    t = _BARE_RIYAL.sub(lambda m: m.group(0)[:-1], t)
    t = _ALEF_TANWEEN.sub(_fix_alef_tanween, t)
    t = _TANWEEN_RE.sub("", t)
    t = re.sub(r"(ريال)(\s+ريال)+", r"\1", t)
    t = re.sub(r"ريال(?=\d)", "ريال ", t)
    t = re.sub(r"(\d)ريال", r"\1 ريال", t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def enabled(settings=None):
    if settings is None:
        try:
            from . import db

            settings = db.get_settings()
        except Exception:
            return True
    v = settings.get("saudi_pronunciation_norm", True)
    return v not in (False, 0, "0", "false", "False", "off")


PROMPT_RULE = (
    "انطقي دائماً (ريال) بدون تنوين أبداً—لا تقولين (ريالاً) ولا تستخدمين تنوين الفصحى في أي كلمة. "
    "تكلمي مثل ما يتكلم الناس يومياً: ريال، شكرا، أهلا، أيام، دقيقة، مرة."
)
