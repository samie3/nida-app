"""10.5 voice per lead + 1.7 dialect voices.

Order of choice for one call (first match wins):
  1. the lead's own voice (`contact.custom.voice_id`, set on the contact page),
  2. dialect mirror ON and the lead's dialect is known (`contact.custom.dialect`): that dialect's voice,
  3. the org's voice rules, in order ("gender = female → voice X", "city = Riyadh → voice Y", ...),
  4. nothing: the agent's own voice.
Mid-call switching (dialect heard on the call) happens in the voice worker with `dialect_voices`.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Agent, Contact, ContactTag, SmartSettings, Voice

REALTIME_PROVIDERS = {"gemini", "openai"}
RULE_FIELDS = ("gender", "dialect", "city", "language", "tag")


def _voice(db: Session, voice_id) -> Voice | None:
    try:
        vid = uuid.UUID(str(voice_id))
    except (TypeError, ValueError):
        return None
    v = db.get(Voice, vid)
    return v if v is not None and v.status == "ready" else None


def override_for(v: Voice) -> dict:
    """The part of an agent's `voice` config that makes it speak with `v`."""
    if v.provider in REALTIME_PROVIDERS:
        return {"realtime_provider": v.provider, "realtime_voice": v.provider_voice_id}
    return {
        "tts_provider": v.provider,
        "tts_voice": v.provider_voice_id,
        "fallback_voices": {v.provider: v.provider_voice_id},
    }


def describe(v: Voice) -> dict:
    meta = v.meta or {}
    return {
        "voice_id": str(v.id),
        "name": v.name,
        "provider": v.provider,
        "provider_voice_id": v.provider_voice_id,
        "gender": meta.get("gender"),
        "dialect": meta.get("dialect"),
    }


def _matches(db: Session, rule: dict, contact: Contact) -> bool:
    field, want = rule.get("field"), str(rule.get("equals", "")).strip().lower()
    if field not in RULE_FIELDS or not want:
        return False
    custom = contact.custom or {}
    if field == "city":
        return (contact.city or "").strip().lower() == want
    if field == "tag":
        try:
            tag_id = uuid.UUID(want)
        except ValueError:
            return False
        return (
            db.execute(
                select(ContactTag.id).where(ContactTag.contact_id == contact.id, ContactTag.tag_id == tag_id)
            ).first()
            is not None
        )
    return str(custom.get(field, "")).strip().lower() == want


def choose(db: Session, settings: SmartSettings, contact: Contact | None, agent: Agent | None) -> dict | None:
    """{"source": "lead|dialect|rule", "voice": describe(...), "override": {...}} or None."""
    if contact is None:
        return None
    custom = contact.custom or {}
    v = _voice(db, custom.get("voice_id"))
    if v:
        return {"source": "lead", "voice": describe(v), "override": override_for(v)}
    dialect = str(custom.get("dialect") or "").lower()
    if agent is not None and agent.dialect_mirror and dialect:
        v = _voice(db, (settings.dialect_voices or {}).get(dialect))
        if v:
            return {"source": "dialect", "voice": describe(v), "override": override_for(v)}
    for rule in settings.voice_rules or []:
        if isinstance(rule, dict) and _matches(db, rule, contact):
            v = _voice(db, rule.get("voice_id"))
            if v:
                return {"source": "rule", "voice": describe(v), "override": override_for(v)}
    return None


def dialect_voice_map(db: Session, settings: SmartSettings) -> dict:
    """{"egyptian": {"provider": "...", "voice": "..."}} for the voice worker's mid-call switch."""
    out = {}
    for dialect, vid in (settings.dialect_voices or {}).items():
        v = _voice(db, vid)
        if v and v.provider not in REALTIME_PROVIDERS:  # live voice can't change voice mid-session
            out[dialect] = {"provider": v.provider, "voice": v.provider_voice_id}
    return out
