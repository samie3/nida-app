"""One-shot provider calls used by the API (text "Talk to it", embeddings, voice preview, cloning).

Every function has the KeyManager call shape `(provider, api_key, config, ...)` and raises
`ProviderError` so the manager can rotate keys and fall back. Live, streaming audio lives in the
voice worker; these are the request/response calls the dashboard needs.

Default model names are provider facts, not business config: each can be overridden per key with
the key's `model` / `tts_model` / `embedding_model` settings (Integrations & Keys).
"""

import base64
import io
import re
import struct
import wave
from collections.abc import Callable
from xml.sax.saxutils import escape

import httpx

from app.key_manager.errors import ProviderError

TIMEOUT = 30.0
# Tests swap this for an httpx.MockTransport; production uses the network.
TRANSPORT: httpx.BaseTransport | None = None

EMBED_DIM = 768  # both default embedding models support 768 dims; one size keeps search simple

DEFAULT_LLM_MODEL = {
    "gemini": "gemini-2.5-flash",
    "openai": "gpt-4o-mini",
    "groq": "llama-3.3-70b-versatile",
    "openrouter": "google/gemini-2.5-flash",
}
DEFAULT_EMBED_MODEL = {"gemini": "gemini-embedding-001", "openai": "text-embedding-3-small"}
DEFAULT_TTS_MODEL = {
    "gemini": "gemini-2.5-flash-preview-tts",
    "openai": "gpt-4o-mini-tts",
    "elevenlabs": "eleven_multilingual_v2",
    "cartesia": "sonic-2",
    "fish": "speech-1.5",
    "minimax": "speech-02-turbo",
}
OPENAI_COMPAT = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}

# Fixed voice names (these providers have no "list voices" API). Providers with a voice library
# (ElevenLabs, Cartesia, Fish, Azure) are listed live from the provider instead.
STOCK_VOICES: dict[str, list[dict]] = {
    "gemini": [
        {"id": v, "name": v, "language": "multi"}
        for v in ("Kore", "Puck", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr")
    ],
    "openai": [
        {"id": v, "name": v.title(), "language": "multi"}
        for v in ("alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar")
    ],
    "azure": [
        {"id": "ar-SA-HamedNeural", "name": "Hamed (ar-SA)", "language": "ar-SA", "gender": "male"},
        # [ALL5-UPGRADE] removed robotic Zariyah
    ],
}
CLONE_PROVIDERS = ("elevenlabs", "cartesia", "fish")

# Same accent rule as the voice worker (voice_worker/providers/tts.py), so a preview sounds like the
# call: Arabic text is spoken with a Saudi / Gulf accent by voices that take a style instruction.
ARABIC = re.compile(r"[\u0600-\u06FF]")
GULF_STYLE = (
    "Speak in natural Saudi (Gulf) Arabic, the way people talk in Riyadh and Jeddah: warm, clear and "
    "friendly, at a relaxed phone pace. Do not use Egyptian or Levantine pronunciation."
)


def arabic_style(config: dict, text: str) -> str:
    if not ARABIC.search(text):
        return ""
    style = (config or {}).get("tts_style")
    return GULF_STYLE if style is None else str(style).strip()


def gemini_text(config: dict, text: str) -> str:
    try:
        from app import saudi_norm as _sn

        text = _sn.normalize(text) or text
    except Exception:  # noqa: S110 (normalising is best effort; the raw text still works)
        pass
    style = arabic_style(config, text)
    if not style:
        return text
    if style == GULF_STYLE:
        return f"Say in a warm, natural Saudi (Gulf) Arabic accent: {text}"
    return f"{style.rstrip(':. ')}: {text}"


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, transport=TRANSPORT)


def _check(resp: httpx.Response) -> httpx.Response:
    if resp.status_code >= 400:
        retry = resp.headers.get("retry-after")
        raise ProviderError.from_status(
            resp.status_code,
            f"HTTP {resp.status_code}",
            retry_after=float(retry) if retry and retry.isdigit() else None,
        )
    return resp


def _send(fn: Callable[[httpx.Client], httpx.Response]) -> httpx.Response:
    try:
        with _client() as c:
            return _check(fn(c))
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "timed out") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("network", type(exc).__name__) from exc


def _bearer(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


def pcm_to_wav(pcm: bytes, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


# ---------------------------------------------------------------- LLM (text test chat)
def llm_complete(provider: str, key: str, config: dict, messages: list[dict]) -> tuple[str, int]:
    """Return (reply text, tokens used). `messages` = [{"role": system|user|assistant, "content"}]."""
    model = (config or {}).get("model") or DEFAULT_LLM_MODEL.get(provider)
    if provider == "gemini":
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
            for m in messages
            if m["role"] != "system"
        ]
        body = {
            "contents": contents,
            "systemInstruction": {"parts": [{"text": system}]},
            "generationConfig": {"temperature": 0.6, "maxOutputTokens": 400},
        }
        r = _send(
            lambda c: c.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json=body,
            )
        ).json()
        try:
            parts = r["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError) as exc:
            raise ProviderError("server", "empty response") from exc
        text = "".join(p.get("text", "") for p in parts)
        return text.strip(), int((r.get("usageMetadata") or {}).get("totalTokenCount", 0))
    if provider in OPENAI_COMPAT:
        r = _send(
            lambda c: c.post(
                f"{OPENAI_COMPAT[provider]}/chat/completions",
                headers=_bearer(key),
                json={"model": model, "messages": messages, "temperature": 0.6, "max_tokens": 400},
            )
        ).json()
        try:
            text = r["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError) as exc:
            raise ProviderError("server", "empty response") from exc
        return text.strip(), int((r.get("usage") or {}).get("total_tokens", 0))
    raise ProviderError("unsupported", f"{provider} has no LLM")


# ---------------------------------------------------------------- embeddings
def embed(
    provider: str, key: str, config: dict, texts: list[str], task: str
) -> tuple[str, list[list[float]]]:
    """Return (model label, vectors). `task` is "document" or "query"."""
    model = (config or {}).get("embedding_model") or DEFAULT_EMBED_MODEL.get(provider)
    if provider == "gemini":
        task_type = "RETRIEVAL_QUERY" if task == "query" else "RETRIEVAL_DOCUMENT"
        r = _send(
            lambda c: c.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents",
                headers={"x-goog-api-key": key},
                json={
                    "requests": [
                        {
                            "model": f"models/{model}",
                            "content": {"parts": [{"text": t}]},
                            "taskType": task_type,
                            "outputDimensionality": EMBED_DIM,
                        }
                        for t in texts
                    ]
                },
            )
        ).json()
        vectors = [e["values"] for e in r.get("embeddings", [])]
    elif provider == "openai":
        r = _send(
            lambda c: c.post(
                "https://api.openai.com/v1/embeddings",
                headers=_bearer(key),
                json={"model": model, "input": texts, "dimensions": EMBED_DIM},
            )
        ).json()
        vectors = [d["embedding"] for d in sorted(r.get("data", []), key=lambda d: d["index"])]
    else:
        raise ProviderError("unsupported", f"{provider} has no embeddings")
    if len(vectors) != len(texts):
        raise ProviderError("server", "embedding count mismatch")
    return f"{provider}:{model}@{EMBED_DIM}", vectors


# ---------------------------------------------------------------- TTS (voice preview)
def tts_once(
    provider: str, key: str, config: dict, text: str, voice: str, speed: float = 1.0
) -> tuple[bytes, str]:
    """Synthesize a short preview. Returns (audio bytes, mime type)."""
    config = config or {}
    model = config.get("tts_model") or DEFAULT_TTS_MODEL.get(provider, "")
    if provider == "openai":
        r = _send(
            lambda c: c.post(
                "https://api.openai.com/v1/audio/speech",
                headers=_bearer(key),
                json={
                    "model": model,
                    "voice": voice,
                    "input": text,
                    "response_format": "mp3",
                    "speed": speed,
                    **(
                        {"instructions": arabic_style(config, text)}
                        if model.startswith("gpt-4o") and arabic_style(config, text)
                        else {}
                    ),
                },
            )
        )
        return r.content, "audio/mpeg"
    if provider == "gemini":
        r = _send(
            lambda c: c.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json={
                    "contents": [{"parts": [{"text": gemini_text(config, text)}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
                    },
                },
            )
        ).json()
        try:
            data = r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
        except (KeyError, IndexError) as exc:
            raise ProviderError("server", "no audio") from exc
        return pcm_to_wav(base64.b64decode(data), 24000), "audio/wav"
    if provider == "elevenlabs":
        r = _send(
            lambda c: c.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": key},
                json={
                    "text": text,
                    "model_id": model,
                    "voice_settings": {"speed": speed},
                    **({"language_code": "ar"} if ARABIC.search(text) and "v2_5" in model else {}),
                },
            )
        )
        return r.content, "audio/mpeg"
    if provider == "cartesia":
        r = _send(
            lambda c: c.post(
                "https://api.cartesia.ai/tts/bytes",
                headers={"X-API-Key": key, "Cartesia-Version": "2024-06-10"},
                json={
                    "model_id": model,
                    "transcript": text,
                    "voice": {"mode": "id", "id": voice},
                    "language": config.get("language", "ar"),
                    "output_format": {"container": "mp3", "bit_rate": 128000, "sample_rate": 44100},
                },
            )
        )
        return r.content, "audio/mpeg"
    if provider == "fish":
        r = _send(
            lambda c: c.post(
                "https://api.fish.audio/v1/tts",
                headers={**_bearer(key), "model": model},
                json={"text": text, "reference_id": voice, "format": "mp3"},
            )
        )
        return r.content, "audio/mpeg"
    if provider == "minimax":
        group = config.get("group_id", "")
        r = _send(
            lambda c: c.post(
                "https://api.minimax.io/v1/t2a_v2",
                params={"GroupId": group} if group else None,
                headers=_bearer(key),
                json={
                    "model": model,
                    "text": text,
                    "stream": False,
                    "voice_setting": {"voice_id": voice, "speed": speed},
                    "audio_setting": {"format": "mp3", "sample_rate": 32000},
                },
            )
        ).json()
        audio_hex = (r.get("data") or {}).get("audio")
        if not audio_hex:
            raise ProviderError("server", "no audio")
        return bytes.fromhex(audio_hex), "audio/mpeg"
    if provider == "azure":
        region = config.get("region", "").strip()
        if not region or not region.replace("-", "").isalnum():
            raise ProviderError("bad_request", "Azure needs a region")
        rate = f"{round((speed - 1) * 100):+d}%"
        ssml = (
            f"<speak version='1.0' xml:lang='ar-SA'><voice name='{escape(voice)}'>"
            f"<prosody rate='{rate}'>{escape(text)}</prosody></voice></speak>"
        )
        r = _send(
            lambda c: c.post(
                f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
                headers={
                    "Ocp-Apim-Subscription-Key": key,
                    "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                },
                content=ssml.encode(),
            )
        )
        return r.content, "audio/mpeg"
    # SILMA: no public API yet (registered as a preview so keys can be stored and ordered).
    raise ProviderError("unsupported", f"{provider} preview is not available yet")


# ---------------------------------------------------------------- voice library (live lists)
def list_voices(provider: str, key: str, config: dict) -> list[dict]:
    config = config or {}
    if provider == "elevenlabs":
        r = _send(lambda c: c.get("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": key})).json()
        return [
            {
                "id": v["voice_id"],
                "name": v.get("name", ""),
                "language": (v.get("labels") or {}).get("language", ""),
            }
            for v in r.get("voices", [])
        ]
    if provider == "cartesia":
        r = _send(
            lambda c: c.get(
                "https://api.cartesia.ai/voices",
                headers={"X-API-Key": key, "Cartesia-Version": "2024-06-10"},
            )
        ).json()
        items = r.get("data", r) if isinstance(r, dict) else r
        return [{"id": v["id"], "name": v.get("name", ""), "language": v.get("language", "")} for v in items]
    if provider == "fish":
        r = _send(
            lambda c: c.get(
                "https://api.fish.audio/model",
                headers=_bearer(key),
                params={"page_size": 40, "language": "ar", "self": "false"},
            )
        ).json()
        return [
            {"id": v["_id"], "name": v.get("title", ""), "language": ",".join(v.get("languages", []))}
            for v in r.get("items", [])
        ]
    if provider == "azure":
        region = config.get("region", "").strip()
        if not region or not region.replace("-", "").isalnum():
            raise ProviderError("bad_request", "Azure needs a region")
        r = _send(
            lambda c: c.get(
                f"https://{region}.tts.speech.microsoft.com/cognitiveservices/voices/list",
                headers={"Ocp-Apim-Subscription-Key": key},
            )
        ).json()
        return [
            {
                "id": v["ShortName"],
                "name": v.get("LocalName") or v.get("DisplayName", ""),
                "language": v.get("Locale", ""),
                "gender": (v.get("Gender") or "").lower(),
            }
            for v in r
            if str(v.get("Locale", "")).startswith("ar-")
        ]
    return list(STOCK_VOICES.get(provider, []))


# ---------------------------------------------------------------- voice cloning
def clone_voice(
    provider: str, key: str, config: dict, name: str, sample: bytes, filename: str, mime: str, language: str
) -> str:
    """Create a cloned voice at the provider from one sample (10-60 s). Returns the provider voice id."""
    files_mime = mime or "audio/mpeg"
    if provider == "elevenlabs":
        r = _send(
            lambda c: c.post(
                "https://api.elevenlabs.io/v1/voices/add",
                headers={"xi-api-key": key},
                data={"name": name},
                files={"files": (filename, sample, files_mime)},
            )
        ).json()
        return str(r["voice_id"])
    if provider == "cartesia":
        r = _send(
            lambda c: c.post(
                "https://api.cartesia.ai/voices/clone",
                headers={"X-API-Key": key, "Cartesia-Version": "2024-06-10"},
                data={"name": name, "language": language or "ar", "mode": "similarity"},
                files={"clip": (filename, sample, files_mime)},
            )
        ).json()
        return str(r["id"])
    if provider == "fish":
        r = _send(
            lambda c: c.post(
                "https://api.fish.audio/model",
                headers=_bearer(key),
                data={"type": "tts", "title": name, "train_mode": "fast", "visibility": "private"},
                files={"voices": (filename, sample, files_mime)},
            )
        ).json()
        return str(r["_id"])
    raise ProviderError("unsupported", f"{provider} does not support cloning")


def wav_duration_seconds(data: bytes) -> float | None:
    """Best-effort length of a WAV sample (other formats: None, the provider checks them)."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError, struct.error):
        return None
