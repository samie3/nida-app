"""Streaming chat completions (Gemini, OpenAI, Groq, OpenRouter). Model is a per-key setting."""

import json
from collections.abc import AsyncIterator

from voice_worker.errors import ProviderError
from voice_worker.providers.http import bearer, check, client, wrap

DEFAULT_MODEL = {
    "gemini": "gemini-2.5-flash",
    "openai": "gpt-4o-mini",
    "groq": "llama-3.3-70b-versatile",
    "openrouter": "google/gemini-2.5-flash",
}
OPENAI_COMPAT = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}


async def _sse(resp) -> AsyncIterator[dict]:
    async for line in resp.aiter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            yield json.loads(data)
        except json.JSONDecodeError:
            continue


async def stream_chat(provider: str, key: str, config: dict, messages: list[dict]) -> AsyncIterator[str]:
    model = (config or {}).get("model") or DEFAULT_MODEL.get(provider)
    if provider not in DEFAULT_MODEL:
        raise ProviderError("unsupported", f"{provider} has no LLM")
    try:
        async with client() as c:
            if provider == "gemini":
                system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
                contents = [
                    {
                        "role": "model" if m["role"] == "assistant" else "user",
                        "parts": [{"text": m["content"]}],
                    }
                    for m in messages
                    if m["role"] != "system"
                ]
                req = c.build_request(
                    "POST",
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent",
                    params={"alt": "sse"},
                    headers={"x-goog-api-key": key},
                    json={
                        "contents": contents,
                        "systemInstruction": {"parts": [{"text": system}]},
                        "generationConfig": {"temperature": 0.6, "maxOutputTokens": 300},
                    },
                )
                resp = await c.send(req, stream=True)
                try:
                    await check(resp)
                    async for event in _sse(resp):
                        for cand in event.get("candidates", [])[:1]:
                            for part in (cand.get("content") or {}).get("parts", []):
                                if part.get("text"):
                                    yield part["text"]
                finally:
                    await resp.aclose()
            else:
                req = c.build_request(
                    "POST",
                    f"{OPENAI_COMPAT[provider]}/chat/completions",
                    headers=bearer(key),
                    json={
                        "model": model,
                        "messages": messages,
                        "stream": True,
                        "temperature": 0.6,
                        "max_tokens": 300,
                    },
                )
                resp = await c.send(req, stream=True)
                try:
                    await check(resp)
                    async for event in _sse(resp):
                        for choice in event.get("choices", [])[:1]:
                            text = (choice.get("delta") or {}).get("content")
                            if text:
                                yield text
                finally:
                    await resp.aclose()
    except ProviderError:
        raise
    except Exception as exc:  # noqa: BLE001 - classify for key rotation
        raise wrap(exc) from exc
