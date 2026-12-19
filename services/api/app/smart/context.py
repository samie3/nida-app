"""Joins every Phase 4 upgrade into what one live call needs.

`smart_context()` is added to the call context (`GET /internal/calls/{id}/context` → "smart"), and
`compile_for_call()` returns the agent ready to run on the phone with everything applied
(`GET /internal/smart/calls/{id}/agent`):
  * A/B variant (agent or pinned version),
  * prompt addendum: Hijri dates, pre-call research, referral ask, known dialect,
  * voice per lead / dialect voice, plus the dialect voice map for the mid-call switch,
  * shadow mode flag and the latency target.
"""

from sqlalchemy.orm import Session

from app import clock
from app.models import Agent, Call, Contact, Org
from app.services import agent_prompt
from app.smart import ab_test, get_smart, hijri, research, voices

REFERRAL_DEFAULT = {
    "ar": "سعيد إني قدرت أساعدك. هل تعرف أحد ممكن يستفيد من خدمتنا؟",
    "en": "Glad I could help. Do you know anyone who could also benefit from this?",
}
DIALECT_NAMES = {
    "najdi": "Najdi (central Saudi)",
    "hijazi": "Hijazi (western Saudi)",
    "gulf": "Gulf (Khaleeji)",
    "egyptian": "Egyptian",
    "levantine": "Levantine (Shami)",
}


def referral_block(text_ar: str, text_en: str) -> str:
    ar = (text_ar or "").strip() or REFERRAL_DEFAULT["ar"]
    en = (text_en or "").strip() or REFERRAL_DEFAULT["en"]
    return (
        "Referral ask: only if the call went well (the customer is positive, interested, or booked),"
        f' ask once, naturally, just before your goodbye: "{ar}" (in English: "{en}").'
        " If they share someone, thank them"
        " and note the name and number; never pressure, and never ask on a negative or opt-out call."
    )


def smart_context(db: Session, org: Org, call: Call) -> dict:
    s = get_smart(db)
    contact = db.get(Contact, call.contact_id) if call.contact_id else None
    ab = ab_test.assignment_for_call(db, call) if call.campaign_id else None
    agent = db.get(Agent, call.agent_id) if call.agent_id else None
    lang = org.locale or "ar"
    blocks = []
    if s.hijri_dates:
        blocks.append(hijri.prompt_block(clock.now(), org.timezone or "Asia/Riyadh", lang))
    if contact is not None:
        r = research.prompt_block(db, contact.id)
        if r:
            blocks.append(r)
        dialect = str((contact.custom or {}).get("dialect") or "").lower()
        if agent is not None and agent.dialect_mirror and dialect in DIALECT_NAMES:
            blocks.append(
                f"The customer speaks {DIALECT_NAMES[dialect]} Arabic; mirror it naturally and respectfully."
            )
    if s.referral_enabled:
        blocks.append(referral_block(s.referral_text_ar, s.referral_text_en))
    choice = voices.choose(db, s, contact, agent)
    mirror = bool(agent.dialect_mirror) if agent is not None else False
    return {
        "prompt_addendum": "\n\n".join(b for b in blocks if b),
        "voice": choice,
        "voice_override": choice["override"] if choice else None,
        "dialect_mirror": mirror,
        "dialect_voices": voices.dialect_voice_map(db, s) if mirror else {},
        "ab": ab,
        "agent_version": (ab or {}).get("version"),
        "shadow": bool(s.shadow_enabled),
        "latency_target_ms": s.latency_target_ms,
        "referral": bool(s.referral_enabled),
    }


def variant_agent(db: Session, agent: Agent, smart: dict | None) -> Agent:
    """The A/B variant's pinned agent version (unsaved snapshot), else the agent as it is."""
    ab = (smart or {}).get("ab") or {}
    if not ab.get("version"):
        return agent
    try:
        return ab_test.agent_for_variant(db, {"agent_id": str(agent.id), "version": ab["version"]}) or agent
    except Exception:  # noqa: BLE001 - a smart upgrade must never block a call
        return agent


def apply_smart(compiled: dict, smart: dict | None, call: Call) -> dict:
    """Add the Phase 4 upgrades to an agent compiled for a phone call (pure, never raises)."""
    smart = smart or {}
    if smart.get("prompt_addendum"):
        compiled["system_prompt"] = (compiled.get("system_prompt", "") + "\n\n" + smart["prompt_addendum"])[
            : agent_prompt.MAX_PROMPT_CHARS + 4000
        ]
    override = smart.get("voice_override")
    if override:
        voice = dict(compiled.get("voice") or {})
        fb = {**(voice.get("fallback_voices") or {}), **(override.get("fallback_voices") or {})}
        voice.update({k: v for k, v in override.items() if k != "fallback_voices"})
        if fb:
            voice["fallback_voices"] = fb
        compiled["voice"] = voice
    compiled["dialect_voices"] = smart.get("dialect_voices") or {}
    compiled["shadow"] = bool(smart.get("shadow"))
    compiled["latency_target_ms"] = smart.get("latency_target_ms")
    compiled["ab"] = smart.get("ab")
    compiled["call_id"] = str(call.id)
    return compiled


def compile_for_call(db: Session, org: Org, call: Call) -> dict | None:
    """The compiled agent for a phone call with every smart upgrade applied (None if no agent).

    Same agent as the call context (`GET /internal/calls/{id}/context` → "agent"): compliance
    statements, call notes and memory included, so the two can never disagree.
    """
    from app.routers.internal_calls import build_context  # late import: routers import this module

    return build_context(db, org, call).get("agent")
