"""Streaming text-to-speech: every provider returns raw 16-bit mono PCM at the requested rate.

Cartesia, ElevenLabs, OpenAI, Azure and Fish stream; Gemini and MiniMax return the clip at once.
SILMA has no public API yet (registered as a preview).
"""

import base64
from collections.abc import AsyncIterator
from xml.sax.saxutils import escape

from voice_worker.engine.speech import resample
from voice_worker.errors import ProviderError
from voice_worker.providers.http import bearer, check, client, wrap

DEFAULT_MODEL = {
    "gemini": "gemini-2.5-flash-preview-tts",
    "openai": "gpt-4o-mini-tts",
    "elevenlabs": "eleven_flash_v2_5",
    "cartesia": "sonic-2",
    "fish": "speech-1.5",
    "minimax": "speech-02-turbo",
}
# Voices that exist for every account (used when an agent has no voice chosen for a fallback provider).
STOCK_DEFAULT_VOICE = {"azure": "ar-SA-ZariyahNeural", "openai": "alloy", "gemini": "Kore"}
EL_RATES = {16000, 22050, 24000, 44100}


async def _stream(c, method, url, *, rate_in: int, rate_out: int, **kw) -> AsyncIterator[bytes]:
    req = c.build_request(method, url, **kw)
    resp = await c.send(req, stream=True)
    try:
        await check(resp)
        carry = b""
        async for chunk in resp.aiter_bytes():
            data = carry + chunk
            cut = len(data) - (len(data) % 2)
            carry = data[cut:]
            if cut:
                yield resample(data[:cut], rate_in, rate_out)
    finally:
        await resp.aclose()


async def synthesize(
    provider: str, key: str, config: dict, text: str, voice: str, speed: float = 1.0, sample_rate: int = 24000
) -> AsyncIterator[bytes]:
    config = config or {}
    model = config.get("tts_model") or DEFAULT_MODEL.get(provider, "")
    voice = voice or STOCK_DEFAULT_VOICE.get(provider, "")
    if not voice:
        raise ProviderError("bad_request", "no voice selected for this provider")
    try:
        async with client(30.0) as c:
            if provider == "cartesia":
                async for b in _stream(
                    c,
                    "POST",
                    "https://api.cartesia.ai/tts/bytes",
                    rate_in=sample_rate,
                    rate_out=sample_rate,
                    headers={"X-API-Key": key, "Cartesia-Version": "2024-06-10"},
                    json={
                        "model_id": model,
                        "transcript": text,
                        "voice": {"mode": "id", "id": voice},
                        "language": config.get("language", "ar"),
                        "output_format": {
                            "container": "raw",
                            "encoding": "pcm_s16le",
                            "sample_rate": sample_rate,
                        },
                    },
                ):
                    yield b
            elif provider == "elevenlabs":
                rate = sample_rate if sample_rate in EL_RATES else 24000
                async for b in _stream(
                    c,
                    "POST",
                    f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream",
                    rate_in=rate,
                    rate_out=sample_rate,
                    params={"output_format": f"pcm_{rate}"},
                    headers={"xi-api-key": key},
                    json={"text": text, "model_id": model, "voice_settings": {"speed": speed}},
                ):
                    yield b
            elif provider == "openai":
                async for b in _stream(
                    c,
                    "POST",
                    "https://api.openai.com/v1/audio/speech",
                    rate_in=24000,
                    rate_out=sample_rate,
                    headers=bearer(key),
                    json={
                        "model": model,
                        "voice": voice,
                        "input": text,
                        "response_format": "pcm",
                        "speed": speed,
                    },
                ):
                    yield b
            elif provider == "azure":
                region = config.get("region", "").strip()
                if not region or not region.replace("-", "").isalnum():
                    raise ProviderError("bad_request", "Azure needs a region")
                rate = f"{round((speed - 1) * 100):+d}%"
                ssml = (
                    f"<speak version='1.0' xml:lang='ar-SA'><voice name='{escape(voice)}'>"
                    f"<prosody rate='{rate}'>{escape(text)}</prosody></voice></speak>"
                )
                async for b in _stream(
                    c,
                    "POST",
                    f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
                    rate_in=24000,
                    rate_out=sample_rate,
                    headers={
                        "Ocp-Apim-Subscription-Key": key,
                        "Content-Type": "application/ssml+xml",
                        "X-Microsoft-OutputFormat": "raw-24khz-16bit-mono-pcm",
                    },
                    content=ssml.encode(),
                ):
                    yield b
            elif provider == "fish":
                async for b in _stream(
                    c,
                    "POST",
                    "https://api.fish.audio/v1/tts",
                    rate_in=sample_rate,
                    rate_out=sample_rate,
                    headers={**bearer(key), "model": model},
                    json={"text": text, "reference_id": voice, "format": "pcm", "sample_rate": sample_rate},
                ):
                    yield b
            elif provider == "minimax":
                group = config.get("group_id", "")
                r = await c.post(
                    "https://api.minimax.io/v1/t2a_v2",
                    params={"GroupId": group} if group else None,
                    headers=bearer(key),
                    json={
                        "model": model,
                        "text": text,
                        "stream": False,
                        "voice_setting": {"voice_id": voice, "speed": speed},
                        "audio_setting": {"format": "pcm", "sample_rate": sample_rate},
                    },
                )
                await check(r)
                audio = (r.json().get("data") or {}).get("audio")
                if not audio:
                    raise ProviderError("server", "no audio")
                yield bytes.fromhex(audio)
            elif provider == "gemini":
                r = await c.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": key},
                    json={
                        "contents": [{"parts": [{"text": text}]}],
                        "generationConfig": {
                            "responseModalities": ["AUDIO"],
                            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
                        },
                    },
                )
                await check(r)
                try:
                    data = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
                except (KeyError, IndexError) as exc:
                    raise ProviderError("server", "no audio") from exc
                yield resample(base64.b64decode(data), 24000, sample_rate)
            else:
                raise ProviderError("unsupported", f"{provider} TTS is not available yet")
    except ProviderError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise wrap(exc) from exc
