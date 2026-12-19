"""Text LLM + speech-to-text calls used by background jobs (after-call AI).

Every call goes through `KeyManager`, so keys rotate and providers fall back in the
org's order. Callers are plain functions in two dicts; tests replace them with fakes
(`LLM_CALLERS["gemini"] = fake`) so no network is needed.
"""

import json
from collections.abc import Callable

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.key_manager import CallResult, KeyManager, ProviderError

OPENAI_COMPATIBLE = {
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini", "whisper-1"),
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile", "whisper-large-v3"),
    "openrouter": ("https://openrouter.ai/api/v1", "google/gemini-2.5-flash", None),
}
GEMINI_MODEL = "gemini-2.5-flash"


def _check(r: httpx.Response) -> None:
    if r.status_code >= 400:
        retry = r.headers.get("retry-after")
        raise ProviderError.from_status(
            r.status_code,
            f"HTTP {r.status_code}",
            retry_after=float(retry) if retry and retry.isdigit() else None,
        )


def _http(fn):
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", "timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("network", type(exc).__name__) from exc

    return wrapped


@_http
def _gemini_llm(key: str, config: dict, system: str, user: str, timeout: float) -> CallResult:
    model = config.get("model") or GEMINI_MODEL
    r = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        params={"key": key},
        json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
        },
        timeout=timeout,
    )
    _check(r)
    data = r.json()
    text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    usage = data.get("usageMetadata", {})
    return CallResult(value=text, units=usage.get("totalTokenCount", 0), unit_type="tokens")


def _openai_llm(provider: str):
    base, default_model, _ = OPENAI_COMPATIBLE[provider]

    @_http
    def call(key: str, config: dict, system: str, user: str, timeout: float) -> CallResult:
        r = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": config.get("model") or default_model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_object"},
                "temperature": 0.2,
            },
            timeout=timeout,
        )
        _check(r)
        data = r.json()
        return CallResult(
            value=data["choices"][0]["message"]["content"],
            units=(data.get("usage") or {}).get("total_tokens", 0),
            unit_type="tokens",
        )

    return call


def _openai_stt(provider: str):
    base, _, default_model = OPENAI_COMPATIBLE[provider]

    @_http
    def call(key: str, config: dict, audio: bytes, language: str, timeout: float) -> CallResult:
        r = httpx.post(
            f"{base}/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            data={"model": config.get("stt_model") or default_model, "language": language},
            files={"file": ("call.wav", audio, "audio/wav")},
            timeout=timeout,
        )
        _check(r)
        return CallResult(value=r.json().get("text", ""), units=len(audio) / 32000, unit_type="seconds")

    return call


LlmFn = Callable[[str, dict, str, str, float], CallResult]
SttFn = Callable[[str, dict, bytes, str, float], CallResult]

LLM_CALLERS: dict[str, LlmFn] = {
    "gemini": _gemini_llm,
    "openai": _openai_llm("openai"),
    "groq": _openai_llm("groq"),
    "openrouter": _openai_llm("openrouter"),
}
STT_CALLERS: dict[str, SttFn] = {"openai": _openai_stt("openai"), "groq": _openai_stt("groq")}


class _SupportedOnly(KeyManager):
    """KeyManager that skips providers we have no adapter for here (e.g. Azure for file STT)."""

    def __init__(self, db: Session, supported: dict):
        super().__init__(db)
        self.supported = supported

    def provider_order(self, capability: str) -> list[str]:
        return [p for p in super().provider_order(capability) if p in self.supported]


def complete_json(db: Session, system: str, user: str, operation: str = "after_call") -> dict:
    """Ask the org's LLM chain for a JSON object. Raises AllProvidersFailed / ProviderError / ValueError."""
    timeout = get_settings().provider_timeout_seconds * 3

    def call(provider: str, key: str, config: dict) -> CallResult:
        return LLM_CALLERS[provider](key, config, system, user, timeout)

    result = _SupportedOnly(db, LLM_CALLERS).run("llm", call, operation=operation)
    raw = str(result.value or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`").removeprefix("json").strip()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("LLM did not return a JSON object")
    return data


def transcribe(db: Session, audio: bytes, language: str = "ar") -> str:
    timeout = get_settings().provider_timeout_seconds * 6

    def call(provider: str, key: str, config: dict) -> CallResult:
        return STT_CALLERS[provider](key, config, audio, language, timeout)

    return str(_SupportedOnly(db, STT_CALLERS).run("stt", call, operation="after_call_stt").value or "")
