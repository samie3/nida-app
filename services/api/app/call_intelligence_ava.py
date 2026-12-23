"""
call_intelligence_ava.py
Lightweight, zero-dependency Call Intelligence & Fast-Dialer module inspired by:
  - hkjarral/AVA-AI-Voice-Agent-for-Asterisk (v5.0 hangup_call & hangup_policy, multilingual auto-detect)
  - IchthysMaranatha/asterisk-chan-quectel (+CLCC / ^CEND / NO CARRIER / AT+CHUP disconnect hygiene)

Features:
  1. Auto Clean Call Hang-up (Arabic + English goodbye detection, LLM [END_CALL]/<<END>>/hangup_call signals,
     false-positive continuation/question guards, graceful post-TTS drain delay, 30s dead-air safety cutoff).
  2. Auto Caller Language Detection (<1ms, zero external API calls; ar-SA / ar / en / ur / hi / tl)
     with dynamic mid-call LLM instruction + approved voice profile switching.
  3. Quectel EC25 Clean Disconnect Hygiene (NO CARRIER, BUSY, NO ANSWER, ^CEND, +CLCC state parsing
     and verified post-hangup AT+CHUP reset).
  4. Instant-Skip Mode (zero wasted wait on voicemail, busy, no-carrier, or fast ring timeout).
  5. One-Ring Missed-Call Mode (default OFF; fast 1-ring ping across the list to save SIM balance).
  6. Smart Disqualification Auto-Hangup (Not-Interested, 30s Silence, Off-Topic / Emotional / Hostile).
  7. Quick 3-Step Onboarding Readiness Status & Dismiss persistence.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    # Core AVA + EC25
    "auto_hangup_enabled": True,
    "graceful_farewell_drain_s": 3.5,
    "silence_after_goodbye_s": 2.0,
    "dead_air_timeout_s": 30.0,
    "max_dead_air_disconnect_s": 30.0,
    "auto_language_detect": True,
    "default_language": "ar-SA",
    "supported_languages": ["ar-SA", "ar", "en", "ur", "hi", "tl"],
    "ec25_disconnect_hygiene": True,
    # Instant-Skip Mode (default ON)
    "instant_skip_enabled": True,
    "instant_skip_voicemail": True,
    "instant_skip_busy": True,
    "fast_ring_timeout_s": 12.0,
    "inter_call_delay_s": 0.5,
    # One-Ring Missed-Call Mode (DEFAULT OFF)
    "one_ring_hangup_enabled": False,
    "one_ring_duration_s": 4.5,
    "one_ring_alert_hold_s": 1.8,
    # Smart Disqualification Hangup (default ON)
    "hangup_on_not_interested": True,
    "hangup_on_offtopic_emotional": True,
    "offtopic_strike_limit": 2,
}

EXPLICIT_END_RE = re.compile(
    r"(?:<<\s*(?:END|HANGUP)\s*>>|\[\s*(?:END_CALL|HANGUP)\s*\]|\bhangup_call\b)",
    re.IGNORECASE,
)

CONTINUATION_GUARD_RE = re.compile(
    r"(?:[?؟]|"
    r"(?:^|\s)(?:بس|لكن|ولكن|كم|بكم|وش|ايش|إيش|كيف|متى|وين|ليش|ليه|ممكن|أبغى|ابغى|أبي|ابي|ودي|"
    r"السعر|الأسعار|الاسعار|العرض|التفاصيل|الباقة|الباقات|استفسار|سؤال|لحظة|دقيقة|انتظر|ثواني|"
    r"وضح|اشرح|قولي|قلي|علمني|ارسل|أرسل|واتساب|واتس)(?:\s|$)|"
    r"\b(?:but|however|wait|hold\s+on|one\s+second|how\s+much|price|pricing|cost|what|when|where|why|"
    r"how|can\s+you|could\s+you|tell\s+me|explain|details|question|actually|also|and\s+what)\b)",
    re.IGNORECASE,
)

# "ما ابغى" / "ما أبي" (I don't want) is a refusal, not the "أبغى ..." (I want ...) of a question.
NEGATED_WANT_RE = re.compile(r"(?:ما|لا|مو|مب)\s*(?:أبغى|ابغى|أبغي|ابغي|أبي|ابي|ودي)(?=\s|$|[،,.!])")


def is_continuation(text: str) -> bool:
    """True when the caller asks or adds something ("بس كم السعر؟"), so the call must go on."""
    return bool(CONTINUATION_GUARD_RE.search(NEGATED_WANT_RE.sub(" ", text or "")))


STRONG_GOODBYE_AR_RE = re.compile(
    r"(?:مع\s*السلام[ةه]|في\s*أمان\s*الله|فى\s*أمان\s*الله|فمان\s*الله|فامان\s*الله|"
    r"الله\s*يحفظك|الله\s*يستر\s*عليك|باي\s*باي|\bباي\b|يلا\s*باي|أشوفك\s*على\s*خير|اشوفك\s*على\s*خير|"
    r"قفل\s*الخط|سكر\s*الخط|اقفل\s*الخط|انهي\s*المكالم[ةه]|أنهي\s*المكالم[ةه]|"
    r"شكر[ااً]\s*ما\s*أحتاج|شكر[ااً]\s*ما\s*احتاج|ما\s*أحتاج\s*شكر[ااً]|ما\s*احتاج\s*شكر[ااً]|"
    r"خلاص\s*شكر[ااً]|يكفي\s*شكر[ااً]|لا\s*شكر[ااً]\s*ما\s*أبي|لا\s*شكر[ااً]\s*ما\s*ابي)",
    re.IGNORECASE,
)

STRONG_GOODBYE_EN_RE = re.compile(
    r"\b(?:goodbye|good\s*bye|bye\s*bye|bye|see\s+you|talk\s+to\s+you\s+later|take\s+care|"
    r"have\s+a\s+(?:good|great|nice)\s+(?:day|one|evening|night)|"
    r"not\s+interested[,\s]+(?:bye|thanks|thank\s+you)|"
    r"no\s+thanks[,\s]+bye|that'?s\s+all[,\s]*(?:thanks|thank\s+you)?|"
    r"nothing\s+else[,\s]*(?:thanks|thank\s+you)?|end\s+(?:the\s+)?call|hang\s*up)\b",
    re.IGNORECASE,
)

SOFT_CLOSING_AR_RE = re.compile(
    r"^(?:شكر[ااً]|مشكور|يعطيك\s*العافي[ةه]|الله\s*يعطيك\s*العافي[ةه]|تمام\s*شكر[ااً]|"
    r"أوكي\s*شكر[ااً]|اوكي\s*شكر[ااً]|جزاك\s*الله\s*خير|تسلم|ما\s*قصرت|طيب\s*شكر[ااً])[\s!.،]*$",
    re.IGNORECASE,
)

SOFT_CLOSING_EN_RE = re.compile(
    r"^(?:thanks|thank\s+you|thank\s+you\s+so\s+much|ok\s+thanks|okay\s+thank\s+you|all\s+good\s+thanks|appreciate\s+it)[\s!.,]*$",
    re.IGNORECASE,
)

ASSISTANT_FAREWELL_RE = re.compile(
    r"(?:مع\s*السلام[ةه]|في\s*أمان\s*الله|يومك\s*سعيد|بالتوفيق|سعدت\s*بتواصلك|تشرفت\s*بتواصلك|"
    r"\b(?:goodbye|have\s+a\s+(?:great|good|wonderful)\s+day|take\s+care|talk\s+soon)\b)",
    re.IGNORECASE,
)

# Smart Disqualification: Not-Interested / Refusal
HARD_REFUSAL_RE = re.compile(
    r"(?:غير\s*مهتم|مو\s*مهتم|مش\s*مهتم|لست\s*مهتم|لا\s*تتصل|لا\s*تدق|لا\s*عاد\s*تتصل|"
    r"حذف\s*رقمي|امسح\s*رقمي|شيل\s*رقمي|احذف\s*رقمي|فكني|مالي\s*حاج[ةه]|ما\s*لي\s*حاج[ةه]|"
    r"\b(?:not\s+interested|don'?t\s+call|do\s+not\s+call|stop\s+calling|remove\s+my\s+number|take\s+me\s+off|unsubscribe)\b)",
    re.IGNORECASE,
)

SOFT_REFUSAL_RE = re.compile(
    r"(?:ما\s*أبي|ما\s*ابي|ما\s*أبغى|ما\s*ابغى|ما\s*أحتاج|ما\s*احتاج|ما\s*عندي\s*وقت|"
    r"مشغول\s*جد[ااً]|مشغول\s*الحين|مشغول\s*الآن|مو\s*فاضي|مش\s*فاضي|"
    r"\b(?:busy\s+right\s+now|no\s+time|don'?t\s+need|no\s+need|i'?m\s+good\s+no\s+thanks)\b)",
    re.IGNORECASE,
)

# Smart Disqualification: Hostile / Abusive (immediate hangup)
HOSTILE_ABUSE_RE = re.compile(
    r"(?:انقلع|اقلب\s*وجهك|تافه|حمار|كلب|غبي|أغبياء|نصابين|نصّاب|نصاب|كذابين|يلعن|طز|زق|وسخ|"
    r"\b(?:fuck|fucking|shit|bullshit|idiot|stupid|scam|scammer|shut\s+up|go\s+to\s+hell|moron|bastard)\b)",
    re.IGNORECASE,
)

# Smart Disqualification: Off-topic / Emotional / Prank / Nonsensical
OFFTOPIC_EMOTIONAL_RE = re.compile(
    r"(?:مكتئب|حزين\s*جد|تعبان\s*نفسيا|نفسيتي\s*تعبان|أبكي|ابكي|زوجتي\s*تركتني|طلاقي|قلبي\s*مكسور|"
    r"قصة\s*حب|أحبك|احبك|تتزوجيني|تتزوجني|قولي\s*نكت[ةه]|نكت[ةه]|غني\s*لي|أغني[ةه]|"
    r"المبارا[ةه]|الهلال|النصر|الاتحاد|الأهلي|كأس\s*العالم|الطقس|الأمطار|وش\s*أكلت|تطبخ|"
    r"لا\s*تتكلم\s*عن\s*الشغل|خلينا\s*نسولف|طفشان|ملل|أمزح\s*معك|مقلب|"
    r"\b(?:depressed|crying|heartbroken|my\s+ex|divorce|marry\s+me|love\s+you|tell\s+me\s+a\s+joke|"
    r"sing\s+a\s+song|weather\s+today|football\s+match|bored|prank|blah\s+blah|whatever\s+man)\b)",
    re.IGNORECASE,
)

NONSENSE_GIBBERISH_RE = re.compile(
    r"^(?:[هحخ]{4,}|[a-z]{1,2}\s*[a-z]{1,2}|(?:bla|ha|he|lo|la|wa|na){3,}|[0-9\W_]+)$",
    re.IGNORECASE,
)

# Business relevance guard: NEVER mark as off-topic if any of these appear!
# Only words any business hears (greetings, prices, booking, contact). The company's own product words are
# added per call (`business_keywords` in the settings, else its products/services: app/addon_brand.py).
BUSINESS_RELEVANT_RE = re.compile(
    r"(?:سلام|أهلا|اهلا|هلا|مرحبا|حياك|نعم|أيوة|ايوه|إيه|ايه|تفضل|سم|ألو|الو|"
    r"كم|بكم|سعر|السعر|الأسعار|الاسعار|ريال|عرض|العرض|باقة|الباقة|الباقات|تفاصيل|التفاصيل|"
    r"خدمة|الخدمة|خدمات|الخدمات|منتج|منتجات|متجر|محل|شركة|مؤسسة|مشروع|نشاط|عملاء|مبيعات|طلب|الطلب|"
    r"واتساب|واتس|موعد|حجز|تجربة|مجاني|مجانا|"
    r"وش\s*تقدمون|ايش\s*تقدمون|كيف|متى|وين|موقع|رابط|اتصال|مكالمة|إيميل|ايميل|"
    r"\b(?:hello|hi|hey|yes|yeah|sure|price|pricing|cost|sar|offer|package|plan|details|service|"
    r"services|product|products|store|shop|company|business|client|sales|order|"
    r"whatsapp|demo|trial|free|appointment|book|meeting|website|email|how|what|when)\b)",
    re.IGNORECASE,
)


def _company_terms(cfg: dict[str, Any]) -> list[str]:
    """The company's own product words: `business_keywords` in the settings, else its products."""
    terms = cfg.get("business_keywords")
    if not isinstance(terms, list) or not terms:
        try:
            from app.addon_brand import safe_kit

            terms = safe_kit().get("keywords") or []
        except Exception:
            terms = []
    return [t for t in (_normalize_text(str(x)).lower() for x in terms) if len(t) >= 3]


def is_business_relevant(text: str, cfg: dict[str, Any] | None = None) -> bool:
    if BUSINESS_RELEVANT_RE.search(text):
        return True
    low = text.lower()
    return any(t in low for t in _company_terms(cfg or {}))


FAREWELL_LINES: dict[str, str] = {
    "ar-SA": "يعطيك العافية، تشرفت بتواصلك وفي أمان الله.",
    "ar": "شكرا لتواصلك معنا، يومك سعيد ومع السلامة.",
    "en": "Thank you for your time. Have a wonderful day, goodbye!",
    "ur": "Aap ke waqt ka shukriya, Khuda Hafiz.",
    "hi": "Aapke samay ke liye dhanyavaad, namaste.",
    "tl": "Salamat sa inyong oras, paalam po!",
}

NOT_INTERESTED_EXIT_LINES: dict[str, str] = {
    "ar-SA": "ولا يهمك، شكرا على وقتك وبالتوفيق إن شاء الله، في أمان الله.",
    "ar": "ولا يهمك، شكرا على وقتك وبالتوفيق، مع السلامة.",
    "en": "No problem at all, thank you for your time and have a great day. Goodbye.",
    "ur": "Koi masla nahi, aap ke waqt ka shukriya. Khuda Hafiz.",
    "hi": "Koi baat nahi, aapke samay ke liye dhanyavaad. Namaste.",
    "tl": "Walang problema po, salamat sa oras ninyo. Paalam!",
}

OFFTOPIC_EXIT_LINES: dict[str, str] = {
    "ar-SA": "اعذرني، شكله الوقت مو مناسب الحين، شكرا لك وفي أمان الله.",
    "ar": "اعذرني، شكله الوقت مو مناسب الحين، شكرا لك ومع السلامة.",
    "en": "Thank you for your time, it seems now isn't a good fit. Have a good day, goodbye.",
    "ur": "Maaf kijiye, lagta hai abhi munasib waqt nahi hai. Khuda Hafiz.",
    "hi": "Maaf kijiye, lagta hai abhi sahi samay nahi hai. Namaste.",
    "tl": "Pasensya na po, mukhang hindi po ito ang tamang oras. Paalam!",
}

LANGUAGE_PROFILES: dict[str, dict[str, str]] = {
    "ar-SA": {
        "name": "Saudi Arabic",
        "voice": "noura",
        "prompt_hint": "Reply in natural, warm Saudi Arabic dialect (نورة). Use SAR (ريال).",
    },
    "ar": {
        "name": "Arabic",
        "voice": "noura",
        "prompt_hint": "Reply in clear, polite Arabic.",
    },
    "en": {
        "name": "English",
        "voice": "en-US-JennyNeural",
        "prompt_hint": "The caller is speaking English. Reply naturally and concisely in English.",
    },
    "ur": {
        "name": "Urdu",
        "voice": "ur-PK-UzmaNeural",
        "prompt_hint": "The caller is speaking Urdu. Reply politely in natural Urdu.",
    },
    "hi": {
        "name": "Hindi",
        "voice": "hi-IN-SwaraNeural",
        "prompt_hint": "The caller is speaking Hindi. Reply politely in natural Hindi.",
    },
    "tl": {
        "name": "Tagalog",
        "voice": "fil-PH-BlessicaNeural",
        "prompt_hint": "The caller is speaking Tagalog/Filipino. Reply politely in natural Tagalog.",
    },
}

SAUDI_MARKERS_RE = re.compile(
    r"(?:وش|ايش|إيش|أبغى|ابغى|أبي|ابي|يعطيك\s*العافي|هلا|والله|تمام|ريال|السعودي|الرياض|جدة|الدمام|ودي|عشان|الحين|زين|طيب)",
    re.IGNORECASE,
)
URDU_SCRIPT_RE = re.compile(
    r"[\u0679\u067E\u0686\u0688\u0691\u0698\u06A9\u06AF\u06BA\u06BE\u06C1\u06CC\u06D2]"
)
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
ARABIC_SCRIPT_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
TAGALOG_WORDS_RE = re.compile(
    r"\b(?:po|opo|salamat|kumusta|magandang|hindi|oo|pwede|magkano|saan|kailangan)\b", re.IGNORECASE
)
ROMAN_URDU_HI_RE = re.compile(
    r"\b(?:kya|hai|nahi|shukriya|kaise|kitna|chahiye|theek|acha|bhai|ji|dhanyavaad|namaste)\b",
    re.IGNORECASE,
)

CLCC_STATES = {
    0: "active",
    1: "held",
    2: "dialing",
    3: "alerting",
    4: "incoming",
    5: "waiting",
    6: "released",
}

CEND_RE = re.compile(r"[\^+]CEND:\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*(\d+))?", re.IGNORECASE)
CLCC_RE = re.compile(
    r"\+CLCC:\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*\"([^\"]*)\")?",
    re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def detect_caller_language(
    text: str,
    current_lang: str = "ar-SA",
    supported: list[str] | None = None,
) -> dict[str, Any]:
    """Fast (<1ms), zero-API caller language detector."""
    cleaned = _normalize_text(text)
    allowed = set(supported or DEFAULT_SETTINGS["supported_languages"])
    fallback = current_lang if current_lang in LANGUAGE_PROFILES else "ar-SA"

    if not cleaned or len(cleaned) < 2:
        prof = LANGUAGE_PROFILES[fallback]
        return {"lang": fallback, "confidence": 0.5, "switched": False, **prof}

    detected = fallback
    confidence = 0.65

    if DEVANAGARI_RE.search(cleaned) and "hi" in allowed:
        detected, confidence = "hi", 0.98
    elif URDU_SCRIPT_RE.search(cleaned) and "ur" in allowed:
        detected, confidence = "ur", 0.96
    else:
        ar_count = len(ARABIC_SCRIPT_RE.findall(cleaned))
        en_count = len(LATIN_LETTER_RE.findall(cleaned))
        if ar_count >= max(2, en_count):
            if SAUDI_MARKERS_RE.search(cleaned) or fallback == "ar-SA":
                detected, confidence = "ar-SA", 0.95
            else:
                detected, confidence = ("ar" if "ar" in allowed else "ar-SA"), 0.9
        elif en_count >= 3 and en_count > ar_count:
            if TAGALOG_WORDS_RE.search(cleaned) and "tl" in allowed:
                detected, confidence = "tl", 0.9
            elif ROMAN_URDU_HI_RE.search(cleaned) and "ur" in allowed:
                detected, confidence = "ur", 0.85
            elif "en" in allowed:
                detected, confidence = "en", 0.94

    if detected not in allowed:
        detected = fallback

    prof = LANGUAGE_PROFILES.get(detected, LANGUAGE_PROFILES["ar-SA"])
    return {
        "lang": detected,
        "confidence": confidence,
        "switched": detected != fallback,
        **prof,
    }


def evaluate_dial_skip(
    modem_event: str = "",
    ring_elapsed_s: float = 0.0,
    is_voicemail: bool = False,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Instant-Skip Mode evaluator:
    Immediately skip voicemail, busy, no-carrier, or dead rings and move to the next number.
    """
    cfg = {**DEFAULT_SETTINGS, **(settings or {})}
    next_delay = float(cfg.get("inter_call_delay_s", 0.5))
    if not cfg.get("instant_skip_enabled", True):
        return {"skip": False, "reason": "disabled", "next_delay_s": 3.0}

    if is_voicemail and cfg.get("instant_skip_voicemail", True):
        return {"skip": True, "reason": "instant_skip_voicemail", "next_delay_s": next_delay}

    ev = (modem_event or "").strip().upper()
    if ev and cfg.get("instant_skip_busy", True):
        if "BUSY" in ev:
            return {"skip": True, "reason": "instant_skip_busy", "next_delay_s": next_delay}
        if "NO CARRIER" in ev:
            return {"skip": True, "reason": "instant_skip_no_carrier", "next_delay_s": next_delay}
        if "NO ANSWER" in ev:
            return {"skip": True, "reason": "instant_skip_no_answer", "next_delay_s": next_delay}
        if "NO DIALTONE" in ev:
            return {"skip": True, "reason": "instant_skip_no_dialtone", "next_delay_s": next_delay}
        if "REJECT" in ev or "VOICEMAIL" in ev:
            return {
                "skip": True,
                "reason": "instant_skip_voicemail_or_rejected",
                "next_delay_s": next_delay,
            }
        if CEND_RE.search(ev):
            return {"skip": True, "reason": "instant_skip_cend", "next_delay_s": next_delay}

    fast_timeout = float(cfg.get("fast_ring_timeout_s", 12.0))
    if ring_elapsed_s >= fast_timeout:
        return {"skip": True, "reason": "instant_skip_ring_timeout", "next_delay_s": next_delay}

    return {"skip": False, "reason": "continue_ringing", "next_delay_s": next_delay}


def evaluate_one_ring_cutoff(
    dial_elapsed_s: float,
    clcc_state: Any = None,
    settings: dict[str, Any] | None = None,
    alert_elapsed_s: float | None = None,
) -> dict[str, Any]:
    """
    One-Ring Missed-Call Mode evaluator (DEFAULT OFF):
    When ON, sends AT+CHUP right after 1 ring before answer so SIM balance cost is 0 SAR.
    """
    cfg = {**DEFAULT_SETTINGS, **(settings or {})}
    next_delay = float(cfg.get("inter_call_delay_s", 0.5))
    if not cfg.get("one_ring_hangup_enabled", False):
        return {
            "hangup_now": False,
            "reason": "disabled",
            "log_outcome": "",
            "next_delay_s": next_delay,
        }

    # Normalize clcc_state (int 0..6 or string)
    state_str = ""
    if isinstance(clcc_state, int):
        state_str = CLCC_STATES.get(clcc_state, "")
    elif isinstance(clcc_state, str):
        s = clcc_state.strip().lower()
        state_str = CLCC_STATES.get(int(s), s) if s.isdigit() else s

    hold_s = float(cfg.get("one_ring_alert_hold_s", 1.8))
    max_dur = float(cfg.get("one_ring_duration_s", 4.5))

    if state_str == "active":
        return {
            "hangup_now": True,
            "reason": "one_ring_answered_abort",
            "log_outcome": "one_ring_ping",
            "next_delay_s": next_delay,
        }
    if state_str == "alerting":
        if (alert_elapsed_s is not None and alert_elapsed_s >= hold_s) or dial_elapsed_s >= (hold_s + 1.2):
            return {
                "hangup_now": True,
                "reason": "one_ring_alerting_cutoff",
                "log_outcome": "one_ring_ping",
                "next_delay_s": next_delay,
            }
    if dial_elapsed_s >= max_dur:
        return {
            "hangup_now": True,
            "reason": "one_ring_duration_cutoff",
            "log_outcome": "one_ring_ping",
            "next_delay_s": next_delay,
        }
    return {
        "hangup_now": False,
        "reason": "waiting_one_ring",
        "log_outcome": "",
        "next_delay_s": next_delay,
    }


def evaluate_smart_disqualification(
    user_text: str,
    *,
    turn_index: int = 1,
    offtopic_strikes: int = 0,
    current_lang: str = "ar-SA",
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Smart Disqualification Auto-Hangup:
      - Not-Interested / Refusal (hangup_on_not_interested)
      - Hostile / Abusive (immediate hangup when hangup_on_offtopic_emotional is ON)
      - Off-Topic / Emotional / Prank / Nonsensical (strike-based, strictly guarded against business questions)
    """
    cfg = {**DEFAULT_SETTINGS, **(settings or {})}
    u = _normalize_text(user_text)
    drain_s = float(cfg.get("graceful_farewell_drain_s", 3.5))
    lang_key = current_lang if current_lang in NOT_INTERESTED_EXIT_LINES else "ar-SA"
    strike_limit = max(1, int(cfg.get("offtopic_strike_limit", 2)))
    strikes = max(0, int(offtopic_strikes))

    if not u:
        return {
            "should_hangup": False,
            "reason": "empty",
            "category": "none",
            "offtopic_strikes": strikes,
            "farewell_text": "",
            "drain_delay_s": drain_s,
        }

    # 1. Not-Interested / Refusal
    if cfg.get("hangup_on_not_interested", True):
        # Same guard as the live phone line: "غير مهتم بس كم السعر؟" is a question, not a goodbye.
        if HARD_REFUSAL_RE.search(u) and not is_continuation(u):
            return {
                "should_hangup": True,
                "reason": "not_interested_hard",
                "category": "not_interested",
                "offtopic_strikes": strikes,
                "farewell_text": NOT_INTERESTED_EXIT_LINES[lang_key],
                "drain_delay_s": drain_s,
            }
        if SOFT_REFUSAL_RE.search(u) and not is_continuation(u):
            return {
                "should_hangup": True,
                "reason": "not_interested_soft",
                "category": "not_interested",
                "offtopic_strikes": strikes,
                "farewell_text": NOT_INTERESTED_EXIT_LINES[lang_key],
                "drain_delay_s": drain_s,
            }

    # 2. Off-Topic / Emotional / Nonsensical / Hostile
    if cfg.get("hangup_on_offtopic_emotional", True):
        if HOSTILE_ABUSE_RE.search(u):
            return {
                "should_hangup": True,
                "reason": "hostile_or_abusive",
                "category": "hostile",
                "offtopic_strikes": strike_limit,
                "farewell_text": OFFTOPIC_EXIT_LINES[lang_key],
                "drain_delay_s": drain_s,
            }
        # Never false-trigger on legitimate business questions, greetings, prices, or objections
        if not is_business_relevant(u, cfg):
            is_offtopic = bool(OFFTOPIC_EMOTIONAL_RE.search(u)) or bool(NONSENSE_GIBBERISH_RE.search(u))
            if is_offtopic:
                strikes += 1
                if strikes >= strike_limit:
                    return {
                        "should_hangup": True,
                        "reason": "offtopic_emotional_limit",
                        "category": "offtopic_emotional",
                        "offtopic_strikes": strikes,
                        "farewell_text": OFFTOPIC_EXIT_LINES[lang_key],
                        "drain_delay_s": drain_s,
                    }
                return {
                    "should_hangup": False,
                    "reason": "offtopic_warning_strike",
                    "category": "offtopic_emotional",
                    "offtopic_strikes": strikes,
                    "farewell_text": "",
                    "drain_delay_s": drain_s,
                }

    return {
        "should_hangup": False,
        "reason": "qualified",
        "category": "none",
        "offtopic_strikes": strikes,
        "farewell_text": "",
        "drain_delay_s": drain_s,
    }


def evaluate_turn_hangup(
    user_text: str = "",
    assistant_text: str = "",
    *,
    turn_index: int = 1,
    current_lang: str = "ar-SA",
    offtopic_strikes: int = 0,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Decide whether the current call turn should cleanly end the call.
    Combines AVA goodbye/LLM signals + Smart Disqualification (Not-Interested / Off-Topic / Hostile).
    """
    cfg = {**DEFAULT_SETTINGS, **(settings or {})}
    drain_s = float(cfg.get("graceful_farewell_drain_s", 3.5))
    lang = current_lang if current_lang in FAREWELL_LINES else "ar-SA"
    farewell = FAREWELL_LINES.get(lang, FAREWELL_LINES["ar-SA"])

    u = _normalize_text(user_text)
    a = _normalize_text(assistant_text)

    if not cfg.get("auto_hangup_enabled", True):
        return {
            "should_hangup": False,
            "reason": "disabled",
            "signal_type": "none",
            "farewell_text": "",
            "drain_delay_s": drain_s,
            "offtopic_strikes": offtopic_strikes,
            "confidence": 0.0,
        }

    # 1. Explicit LLM end signal
    if a and EXPLICIT_END_RE.search(a):
        return {
            "should_hangup": True,
            "reason": "llm_explicit_end_signal",
            "signal_type": "explicit_tag",
            "farewell_text": "",
            "drain_delay_s": drain_s,
            "offtopic_strikes": offtopic_strikes,
            "confidence": 1.0,
        }

    # 2. Smart Disqualification (Not-Interested / Hostile / Off-Topic Emotional)
    dq = evaluate_smart_disqualification(
        u,
        turn_index=turn_index,
        offtopic_strikes=offtopic_strikes,
        current_lang=lang,
        settings=cfg,
    )
    if dq.get("should_hangup"):
        return {
            "should_hangup": True,
            "reason": dq["reason"],
            "signal_type": dq["category"],
            "farewell_text": dq["farewell_text"],
            "drain_delay_s": drain_s,
            "offtopic_strikes": dq["offtopic_strikes"],
            "confidence": 0.94,
        }

    # 3. Continuation / question guard
    has_continuation = bool(is_continuation(u))

    # 4. Strong caller goodbye phrases
    if u and not has_continuation:
        if STRONG_GOODBYE_AR_RE.search(u):
            return {
                "should_hangup": True,
                "reason": "caller_strong_goodbye_ar",
                "signal_type": "strong_goodbye",
                "farewell_text": farewell,
                "drain_delay_s": drain_s,
                "offtopic_strikes": dq["offtopic_strikes"],
                "confidence": 0.96,
            }
        if STRONG_GOODBYE_EN_RE.search(u):
            return {
                "should_hangup": True,
                "reason": "caller_strong_goodbye_en",
                "signal_type": "strong_goodbye",
                "farewell_text": FAREWELL_LINES["en"] if lang.startswith("en") else farewell,
                "drain_delay_s": drain_s,
                "offtopic_strikes": dq["offtopic_strikes"],
                "confidence": 0.96,
            }

        # 5. Soft closing phrases (only on turn >= 2 and short utterance)
        if turn_index >= 2 and len(u) <= 45:
            if SOFT_CLOSING_AR_RE.search(u):
                return {
                    "should_hangup": True,
                    "reason": "caller_soft_closing_ar",
                    "signal_type": "soft_closing",
                    "farewell_text": farewell,
                    "drain_delay_s": drain_s,
                    "offtopic_strikes": dq["offtopic_strikes"],
                    "confidence": 0.85,
                }
            if SOFT_CLOSING_EN_RE.search(u):
                return {
                    "should_hangup": True,
                    "reason": "caller_soft_closing_en",
                    "signal_type": "soft_closing",
                    "farewell_text": FAREWELL_LINES["en"] if lang.startswith("en") else farewell,
                    "drain_delay_s": drain_s,
                    "offtopic_strikes": dq["offtopic_strikes"],
                    "confidence": 0.85,
                }

    # 6. Assistant natural farewell (without asking a question)
    if a and ("?" not in a and "؟" not in a) and ASSISTANT_FAREWELL_RE.search(a):
        return {
            "should_hangup": True,
            "reason": "assistant_farewell",
            "signal_type": "assistant_farewell",
            "farewell_text": "",
            "drain_delay_s": drain_s,
            "offtopic_strikes": dq["offtopic_strikes"],
            "confidence": 0.9,
        }

    return {
        "should_hangup": False,
        "reason": "continue",
        "signal_type": "none",
        "farewell_text": "",
        "drain_delay_s": drain_s,
        "offtopic_strikes": dq["offtopic_strikes"],
        "confidence": 0.0,
    }


def evaluate_dead_air(
    silence_seconds: float,
    *,
    after_goodbye: bool = False,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Safety guard: 30s silence auto-hangup (configurable) so no call stays stuck on dead air."""
    cfg = {**DEFAULT_SETTINGS, **(settings or {})}
    if not cfg.get("auto_hangup_enabled", True):
        return {"should_hangup": False, "reason": "disabled"}
    default_da = float(cfg.get("dead_air_timeout_s", cfg.get("max_dead_air_disconnect_s", 30.0)))
    threshold = float(cfg.get("silence_after_goodbye_s", 2.0)) if after_goodbye else default_da
    if silence_seconds >= threshold:
        return {
            "should_hangup": True,
            "reason": "silence_after_goodbye" if after_goodbye else "dead_air_timeout_30s",
            "threshold_s": threshold,
        }
    return {"should_hangup": False, "reason": "within_limit", "threshold_s": threshold}


def parse_ec25_disconnect_state(raw_line: str) -> dict[str, Any]:
    """Parse Quectel EC25 AT/URC disconnect and call-state lines (asterisk-chan-quectel)."""
    line = (raw_line or "").strip()
    upper = line.upper()
    if not line:
        return {"recognized": False, "disconnected": False, "state": "unknown", "needs_chup": False}

    if "NO CARRIER" in upper:
        return {
            "recognized": True,
            "disconnected": True,
            "state": "released",
            "cause": "no_carrier",
            "needs_chup": False,
        }
    if re.search(r"\bBUSY\b", upper):
        return {
            "recognized": True,
            "disconnected": True,
            "state": "released",
            "cause": "busy",
            "needs_chup": False,
        }
    if "NO ANSWER" in upper:
        return {
            "recognized": True,
            "disconnected": True,
            "state": "released",
            "cause": "no_answer",
            "needs_chup": False,
        }

    m_cend = CEND_RE.search(line)
    if m_cend:
        return {
            "recognized": True,
            "disconnected": True,
            "state": "released",
            "cause": "cend",
            "call_id": int(m_cend.group(1)),
            "duration_s": int(m_cend.group(2)),
            "end_status": int(m_cend.group(3)),
            "needs_chup": False,
        }

    m_clcc = CLCC_RE.search(line)
    if m_clcc:
        stat_code = int(m_clcc.group(3))
        state = CLCC_STATES.get(stat_code, "unknown")
        disconnected = state == "released"
        return {
            "recognized": True,
            "disconnected": disconnected,
            "state": state,
            "cause": "clcc_released" if disconnected else f"clcc_{state}",
            "call_id": int(m_clcc.group(1)),
            "direction": "inbound" if int(m_clcc.group(2)) == 1 else "outbound",
            "number": m_clcc.group(6) or "",
            "needs_chup": state in ("active", "held", "dialing", "alerting", "incoming", "waiting"),
        }

    return {"recognized": False, "disconnected": False, "state": "unknown", "needs_chup": False}


def clean_ec25_hangup(
    send_at_fn: Callable[[str], str],
    wait_drain_fn: Callable[[float], None] | None = None,
    drain_s: float = 3.5,
) -> dict[str, Any]:
    """Gracefully drain farewell TTS audio, issue AT+CHUP, and verify via AT+CLCC."""
    if wait_drain_fn is not None and drain_s > 0:
        try:
            wait_drain_fn(drain_s)
        except Exception:
            pass

    chup_resp = ""
    clcc_resp = ""
    retried = False
    try:
        chup_resp = str(send_at_fn("AT+CHUP") or "")
        clcc_resp = str(send_at_fn("AT+CLCC") or "")
        st = parse_ec25_disconnect_state(clcc_resp)
        if st.get("needs_chup"):
            retried = True
            chup_resp = str(send_at_fn("AT+CHUP") or "")
    except Exception as exc:
        return {"ok": False, "error": str(exc), "retried": retried}

    return {
        "ok": True,
        "chup_resp": chup_resp[:120],
        "clcc_clean": not parse_ec25_disconnect_state(clcc_resp).get("needs_chup"),
        "retried": retried,
    }


def settings_from_saved(raw: Any) -> dict[str, Any]:
    """Live settings from a saved state file (defaults + saved values), as `CallIntelligenceStore` loads them."""
    merged = dict(DEFAULT_SETTINGS)
    s = raw.get("settings") if isinstance(raw, dict) else None
    if isinstance(s, dict):
        merged = {**DEFAULT_SETTINGS, **s}
        # Migrate legacy 18.0 default to 30.0 if user hasn't explicitly set dead_air_timeout_s
        if "dead_air_timeout_s" not in s and float(s.get("max_dead_air_disconnect_s", 18.0)) == 18.0:
            merged["dead_air_timeout_s"] = 30.0
            merged["max_dead_air_disconnect_s"] = 30.0
    return merged


class CallIntelligenceStore:
    """Thread-safe persistent settings, onboarding state, and lightweight telemetry store."""

    def __init__(self, data_dir: str, app_name: str = "ai-caller") -> None:
        self.data_dir = data_dir
        self.app_name = app_name
        self.path = os.path.join(data_dir, "call_intelligence_ava.json")
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {
            "settings": dict(DEFAULT_SETTINGS),
            "onboarding_dismissed": False,
            "metrics": {
                "auto_hangups_count": 0,
                "language_switches_count": 0,
                "ec25_clean_disconnects_count": 0,
                "instant_skips_count": 0,
                "one_ring_pings_count": 0,
                "disqualifications_count": 0,
                "last_detected_language": "ar-SA",
                "last_hangup_reason": "",
                "updated_at": 0.0,
            },
        }
        self._load()

    def _load(self) -> None:
        try:
            if os.path.exists(self.path):
                with open(self.path, encoding="utf-8") as fh:
                    raw = json.load(fh)
                if isinstance(raw, dict):
                    if isinstance(raw.get("settings"), dict):
                        self._state["settings"] = settings_from_saved(raw)
                    if "onboarding_dismissed" in raw:
                        self._state["onboarding_dismissed"] = bool(raw["onboarding_dismissed"])
                    m = raw.get("metrics")
                    if isinstance(m, dict):
                        self._state["metrics"].update(m)
        except Exception:
            pass

    def _save(self) -> None:
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._state, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state["settings"])

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = dict(self._state["settings"])
            bool_keys = (
                "auto_hangup_enabled",
                "auto_language_detect",
                "ec25_disconnect_hygiene",
                "instant_skip_enabled",
                "instant_skip_voicemail",
                "instant_skip_busy",
                "one_ring_hangup_enabled",
                "hangup_on_not_interested",
                "hangup_on_offtopic_emotional",
            )
            for k in bool_keys:
                if k in patch:
                    cur[k] = bool(patch[k])

            if "graceful_farewell_drain_s" in patch:
                cur["graceful_farewell_drain_s"] = round(
                    max(1.0, min(8.0, float(patch["graceful_farewell_drain_s"]))), 1
                )
            if "silence_after_goodbye_s" in patch:
                cur["silence_after_goodbye_s"] = round(
                    max(0.5, min(6.0, float(patch["silence_after_goodbye_s"]))), 1
                )
            if "dead_air_timeout_s" in patch:
                val = round(max(8.0, min(90.0, float(patch["dead_air_timeout_s"]))), 1)
                cur["dead_air_timeout_s"] = val
                cur["max_dead_air_disconnect_s"] = val
            elif "max_dead_air_disconnect_s" in patch:
                val = round(max(8.0, min(90.0, float(patch["max_dead_air_disconnect_s"]))), 1)
                cur["dead_air_timeout_s"] = val
                cur["max_dead_air_disconnect_s"] = val
            if "fast_ring_timeout_s" in patch:
                cur["fast_ring_timeout_s"] = round(
                    max(6.0, min(30.0, float(patch["fast_ring_timeout_s"]))), 1
                )
            if "inter_call_delay_s" in patch:
                cur["inter_call_delay_s"] = round(max(0.0, min(5.0, float(patch["inter_call_delay_s"]))), 1)
            if "one_ring_duration_s" in patch:
                cur["one_ring_duration_s"] = round(max(3.0, min(6.5, float(patch["one_ring_duration_s"]))), 1)
            if "one_ring_alert_hold_s" in patch:
                cur["one_ring_alert_hold_s"] = round(
                    max(0.8, min(3.5, float(patch["one_ring_alert_hold_s"]))), 1
                )
            if "offtopic_strike_limit" in patch:
                cur["offtopic_strike_limit"] = max(1, min(5, int(patch["offtopic_strike_limit"])))
            if "default_language" in patch and str(patch["default_language"]) in LANGUAGE_PROFILES:
                cur["default_language"] = str(patch["default_language"])
            if "supported_languages" in patch and isinstance(patch["supported_languages"], list):
                valid = [str(x) for x in patch["supported_languages"] if str(x) in LANGUAGE_PROFILES]
                if valid:
                    cur["supported_languages"] = valid

            self._state["settings"] = cur
            self._state["metrics"]["updated_at"] = round(time.time(), 2)
            self._save()
            return dict(cur)

    def set_onboarding_dismissed(self, dismissed: bool = True) -> bool:
        with self._lock:
            self._state["onboarding_dismissed"] = bool(dismissed)
            self._state["metrics"]["updated_at"] = round(time.time(), 2)
            self._save()
            return bool(self._state["onboarding_dismissed"])

    def get_onboarding_status(self, checks: dict[str, Any] | None = None) -> dict[str, Any]:
        c = checks or {}
        hw_ok = bool(c.get("hardware_ready", True))
        hw_detail = str(c.get("hardware_detail") or ("EC25 Ready" if hw_ok else "Connect EC25 Modem"))
        ai_ok = bool(c.get("ai_ready", True))
        ai_detail = str(c.get("ai_detail") or ("AI Keys + نورة Ready" if ai_ok else "Add AI Key"))
        kb_ok = bool(c.get("kb_ready", True))
        kb_detail = str(c.get("kb_detail") or ("KB & Leads Ready" if kb_ok else "Add Business KB / Leads"))

        steps = [
            {
                "id": "hardware",
                "step": 1,
                "title": "المودم والخط",
                "done": hw_ok,
                "detail": hw_detail,
            },
            {
                "id": "ai_voice",
                "step": 2,
                "title": "مفاتيح AI والصوت (نورة)",
                "done": ai_ok,
                "detail": ai_detail,
            },
            {
                "id": "kb_leads",
                "step": 3,
                "title": "بيانات النشاط والأرقام",
                "done": kb_ok,
                "detail": kb_detail,
            },
        ]
        # `ready` (what the web reads) mirrors `done`; `href` is the page that fixes a step that is not ready.
        links = c.get("links") or {}
        for s in steps:
            s["ready"] = s["done"]
            if links.get(s["id"]):
                s["href"] = links[s["id"]]
        done_n = sum(1 for s in steps if s["done"])
        with self._lock:
            dismissed = bool(self._state.get("onboarding_dismissed", False))
        return {
            "ok": True,
            "app": self.app_name,
            "dismissed": dismissed,
            "completed_count": done_n,
            "total_steps": len(steps),
            "percent": int(round((done_n / len(steps)) * 100)),
            "ready": done_n == len(steps),
            "steps": steps,
        }

    def record_event(self, kind: str, detail: str = "") -> None:
        with self._lock:
            m = self._state["metrics"]
            if kind == "auto_hangup":
                m["auto_hangups_count"] = int(m.get("auto_hangups_count", 0)) + 1
                if detail:
                    m["last_hangup_reason"] = detail
            elif kind == "language_switch":
                m["language_switches_count"] = int(m.get("language_switches_count", 0)) + 1
                if detail:
                    m["last_detected_language"] = detail
            elif kind == "ec25_disconnect":
                m["ec25_clean_disconnects_count"] = int(m.get("ec25_clean_disconnects_count", 0)) + 1
            elif kind == "instant_skip":
                m["instant_skips_count"] = int(m.get("instant_skips_count", 0)) + 1
            elif kind == "one_ring_ping":
                m["one_ring_pings_count"] = int(m.get("one_ring_pings_count", 0)) + 1
            elif kind == "disqualification":
                m["disqualifications_count"] = int(m.get("disqualifications_count", 0)) + 1
                if detail:
                    m["last_hangup_reason"] = detail
            m["updated_at"] = round(time.time(), 2)
            self._save()

    def analyze_turn(
        self,
        user_text: str,
        assistant_text: str = "",
        *,
        turn_index: int = 1,
        current_lang: str = "ar-SA",
        offtopic_strikes: int = 0,
    ) -> dict[str, Any]:
        cfg = self.get_settings()
        if cfg.get("auto_language_detect", True):
            lang_info = detect_caller_language(user_text, current_lang, cfg.get("supported_languages"))
            if lang_info.get("switched"):
                self.record_event("language_switch", lang_info["lang"])
        else:
            prof = LANGUAGE_PROFILES.get(current_lang, LANGUAGE_PROFILES["ar-SA"])
            lang_info = {"lang": current_lang, "confidence": 1.0, "switched": False, **prof}

        hangup_info = evaluate_turn_hangup(
            user_text,
            assistant_text,
            turn_index=turn_index,
            current_lang=lang_info["lang"],
            offtopic_strikes=offtopic_strikes,
            settings=cfg,
        )
        if hangup_info.get("should_hangup"):
            sig = hangup_info.get("signal_type", "")
            if sig in ("not_interested", "hostile", "offtopic_emotional"):
                self.record_event("disqualification", hangup_info.get("reason", ""))
            else:
                self.record_event("auto_hangup", hangup_info.get("reason", ""))

        return {
            "language": lang_info,
            "hangup": hangup_info,
            "settings": cfg,
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "app": self.app_name,
                "module": "call_intelligence_ava",
                "version": "2.0.0",
                "sources": [
                    "hkjarral/AVA-AI-Voice-Agent-for-Asterisk",
                    "IchthysMaranatha/asterisk-chan-quectel",
                ],
                "settings": dict(self._state["settings"]),
                "onboarding_dismissed": bool(self._state.get("onboarding_dismissed", False)),
                "metrics": dict(self._state["metrics"]),
            }
