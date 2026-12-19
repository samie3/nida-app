"""Speech-to-text for one caller turn (Groq Whisper, OpenAI, ElevenLabs Scribe, Azure ar-SA)."""

from voice_worker.engine.speech import pcm_to_wav
from voice_worker.errors import ProviderError
from voice_worker.providers.http import bearer, check, client, wrap

DEFAULT_MODEL = {
    "groq": "whisper-large-v3-turbo",
    "openai": "gpt-4o-mini-transcribe",
    "elevenlabs": "scribe_v1",
}


async def transcribe(
    provider: str, key: str, config: dict, pcm: bytes, sample_rate: int, language: str
) -> str:
    """`language` is a hint ("ar"/"en"); empty = let the model detect it."""
    config = config or {}
    wav = pcm_to_wav(pcm, sample_rate)
    try:
        async with client(20.0) as c:
            if provider in ("groq", "openai"):
                base = "https://api.groq.com/openai/v1" if provider == "groq" else "https://api.openai.com/v1"
                data = {
                    "model": config.get("stt_model") or DEFAULT_MODEL[provider],
                    "response_format": "json",
                }
                if language:
                    data["language"] = language
                r = await c.post(
                    f"{base}/audio/transcriptions",
                    headers=bearer(key),
                    data=data,
                    files={"file": ("turn.wav", wav, "audio/wav")},
                )
                await check(r)
                return (r.json().get("text") or "").strip()
            if provider == "elevenlabs":
                data = {"model_id": DEFAULT_MODEL["elevenlabs"]}
                if language:
                    data["language_code"] = {"ar": "ara", "en": "eng"}.get(language, language)
                r = await c.post(
                    "https://api.elevenlabs.io/v1/speech-to-text",
                    headers={"xi-api-key": key},
                    data=data,
                    files={"file": ("turn.wav", wav, "audio/wav")},
                )
                await check(r)
                return (r.json().get("text") or "").strip()
            if provider == "azure":
                region = config.get("region", "").strip()
                if not region or not region.replace("-", "").isalnum():
                    raise ProviderError("bad_request", "Azure needs a region")
                lang = {"ar": "ar-SA", "en": "en-US"}.get(language or "ar", "ar-SA")
                r = await c.post(
                    f"https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1",
                    params={"language": lang, "format": "simple"},
                    headers={
                        "Ocp-Apim-Subscription-Key": key,
                        "Content-Type": f"audio/wav; codecs=audio/pcm; samplerate={sample_rate}",
                    },
                    content=wav,
                )
                await check(r)
                return (r.json().get("DisplayText") or "").strip()
    except ProviderError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise wrap(exc) from exc
    raise ProviderError("unsupported", f"{provider} has no speech-to-text")
