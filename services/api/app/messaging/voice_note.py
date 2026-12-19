"""Voice-note follow-ups: speak a short text with the org's agent voice and send it on WhatsApp.

The text is personalised ({{name}}...), synthesised through the key_manager (same keys, rotation and
usage meter as calls) with the voice chosen in Agent Studio, then sent as a WhatsApp audio message.
WhatsApp accepts MP3 (audio/mpeg), so providers that only return WAV (Gemini TTS) are skipped.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.key_manager import KeyManager
from app.key_manager.calls import tts_once
from app.key_manager.errors import AllProvidersFailed, ProviderError
from app.key_manager.manager import CallResult
from app.messaging.service import render, template_vars
from app.models import Agent, Contact, Org

MP3_PROVIDERS = ("elevenlabs", "openai", "cartesia", "fish", "azure", "minimax")
DEFAULT_VOICE = {"openai": "alloy", "azure": "ar-SA-ZariyahNeural"}
MAX_CHARS = 600


def voice_plan(db: Session) -> list[tuple[str, str]]:
    """(provider, voice id) pairs to try: the newest agent's voice, then its fallback voices."""
    agent = db.execute(select(Agent).order_by(Agent.updated_at.desc()).limit(1)).scalar_one_or_none()
    plan: list[tuple[str, str]] = []
    cfg = (agent.voice or {}) if agent else {}
    if cfg.get("tts_provider") in MP3_PROVIDERS and cfg.get("tts_voice"):
        plan.append((cfg["tts_provider"], cfg["tts_voice"]))
    for provider, voice in (cfg.get("fallback_voices") or {}).items():
        if provider in MP3_PROVIDERS and voice and provider not in {p for p, _ in plan}:
            plan.append((provider, voice))
    for provider, voice in DEFAULT_VOICE.items():
        if provider not in {p for p, _ in plan}:
            plan.append((provider, voice))
    return plan


def synthesize(db: Session, org: Org, contact: Contact | None, text: str) -> tuple[bytes | None, str]:
    """Returns (mp3 bytes, "audio/mpeg") or (None, reason)."""
    spoken = render(text, template_vars(db, org, contact)).strip()[:MAX_CHARS]
    if not spoken:
        return None, "empty_text"
    plan = voice_plan(db)
    voices = dict(plan)
    km = KeyManager(db)
    box: dict = {}

    def call(provider: str, key: str, config: dict) -> CallResult:
        audio, mime = tts_once(provider, key, config, spoken, voices[provider])
        if mime != "audio/mpeg":
            raise ProviderError("bad_request", "voice note needs MP3")
        box["audio"] = audio
        return CallResult(value=len(audio), units=len(spoken), unit_type="chars")

    try:
        km.run("tts", call, operation="voice_note", providers=[p for p, _ in plan])
    except (AllProvidersFailed, ProviderError):
        return None, "no_tts_voice"
    return box.get("audio"), "audio/mpeg"
