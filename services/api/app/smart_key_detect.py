"""Universal "Paste Any API Key" Auto-Detector & Auto-Rotation Pool.

Zero provider dropdowns: paste one key or a multi-line dump of keys, auto-detect
the provider by prefix + lightweight live probe (never logging raw secrets),
append working keys to the active auto-rotation pool (never deleting existing
keys), and return clean masked summaries only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_AST = timezone(timedelta(hours=3))


def _iso_now() -> str:
    return datetime.now(_AST).isoformat(timespec="seconds")


def mask_key(raw_key: str) -> str:
    k = (raw_key or "").strip()
    if len(k) <= 4:
        return "****"
    return f"...{k[-4:]}"


def key_hash(raw_key: str) -> str:
    return hashlib.sha256((raw_key or "").strip().encode("utf-8")).hexdigest()[:16]


PROVIDER_META: dict[str, dict[str, Any]] = {
    "gemini": {
        "name": "Google Gemini",
        "badge": "LLM",
        "color": "#4285F4",
        "chat_capable": True,
    },
    "groq": {
        "name": "Groq",
        "badge": "LLM / Voice",
        "color": "#F55036",
        "chat_capable": True,
    },
    "openrouter": {
        "name": "OpenRouter",
        "badge": "LLM Router",
        "color": "#6366F1",
        "chat_capable": True,
    },
    "cartesia": {
        "name": "Cartesia Sonic",
        "badge": "Voice TTS",
        "color": "#10B981",
        "chat_capable": False,
    },
    "elevenlabs": {
        "name": "ElevenLabs",
        "badge": "Voice TTS",
        "color": "#111827",
        "chat_capable": False,
    },
    "anthropic": {
        "name": "Anthropic Claude",
        "badge": "LLM",
        "color": "#D97706",
        "chat_capable": True,
    },
    "xai": {
        "name": "xAI Grok",
        "badge": "LLM",
        "color": "#0F172A",
        "chat_capable": True,
    },
    "deepseek": {
        "name": "DeepSeek",
        "badge": "LLM",
        "color": "#2563EB",
        "chat_capable": True,
    },
    "openai": {
        "name": "OpenAI",
        "badge": "LLM",
        "color": "#059669",
        "chat_capable": True,
    },
    "minimax": {
        "name": "MiniMax",
        "badge": "LLM / Voice",
        "color": "#7C3AED",
        "chat_capable": True,
    },
    "together": {
        "name": "Together AI",
        "badge": "LLM",
        "color": "#0EA5E9",
        "chat_capable": True,
    },
    "fireworks": {
        "name": "Fireworks AI",
        "badge": "LLM",
        "color": "#EA580C",
        "chat_capable": True,
    },
    "mistral": {
        "name": "Mistral AI",
        "badge": "LLM",
        "color": "#F97316",
        "chat_capable": True,
    },
    "cerebras": {
        "name": "Cerebras",
        "badge": "LLM",
        "color": "#EC4899",
        "chat_capable": True,
    },
}

AMBIGUOUS_SK_ORDER: tuple[str, ...] = (
    "deepseek",
    "openai",
    "minimax",
    "together",
    "fireworks",
    "mistral",
    "cerebras",
)

_HINT_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("deepseek", "deepseek"),
    ("minimax", "minimax"),
    ("openai", "openai"),
    ("together", "together"),
    ("fireworks", "fireworks"),
    ("mistral", "mistral"),
    ("cerebras", "cerebras"),
    ("gemini", "gemini"),
    ("google", "gemini"),
    ("groq", "groq"),
    ("openrouter", "openrouter"),
    ("cartesia", "cartesia"),
    ("eleven", "elevenlabs"),
    ("anthropic", "anthropic"),
    ("claude", "anthropic"),
    ("xai", "xai"),
    ("grok", "xai"),
)

_JWT_RE = re.compile(r"^[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}$")
_ELEVEN_HEX_RE = re.compile(r"^sk_[A-Za-z0-9]{24,}$")
_KEY_TOKEN_RE = re.compile(
    r"(?:"
    r"AIza[0-9A-Za-z_-]{20,}"
    r"|AQ\.A[0-9A-Za-z_.-]{16,}"
    r"|gsk_[0-9A-Za-z_-]{20,}"
    r"|sk-or-v1-[0-9A-Za-z_-]{20,}"
    r"|sk_car_[0-9A-Za-z_-]{16,}"
    r"|sk-ant-[0-9A-Za-z_-]{20,}"
    r"|xai-[0-9A-Za-z_-]{20,}"
    r"|sk_[0-9A-Za-z_-]{24,}"
    r"|sk-[0-9A-Za-z_-]{18,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r")"
)


def _line_hint(line: str) -> str | None:
    low = (line or "").lower()
    for kw, prov in _HINT_KEYWORDS:
        if kw in low:
            return prov
    return None


def classify_key_format(raw_key: str, hint: str | None = None) -> tuple[str, list[str]]:
    """Return (primary_provider_or_'ambiguous', probe_candidates) purely from format."""
    k = (raw_key or "").strip()
    if not k:
        return ("unknown", [])
    if k.startswith("AIza") or k.startswith("AQ.A"):
        return ("gemini", ["gemini"])
    if k.startswith("gsk_"):
        return ("groq", ["groq"])
    if k.startswith("sk-or-v1-"):
        return ("openrouter", ["openrouter"])
    if k.startswith("sk_car_"):
        return ("cartesia", ["cartesia"])
    if k.startswith("sk-ant-"):
        return ("anthropic", ["anthropic"])
    if k.startswith("xai-"):
        return ("xai", ["xai"])
    if _ELEVEN_HEX_RE.match(k):
        return ("elevenlabs", ["elevenlabs"])
    if _JWT_RE.match(k) and k.startswith("eyJ"):
        return ("minimax", ["minimax"])
    if k.startswith("sk-"):
        order = list(AMBIGUOUS_SK_ORDER)
        if k.startswith("sk-proj-"):
            order = ["openai"] + [p for p in order if p != "openai"]
        elif hint and hint in order:
            order = [hint] + [p for p in order if p != hint]
        primary = hint if (hint in order) else ("openai" if k.startswith("sk-proj-") else "ambiguous_sk")
        return (primary, order)
    if hint and hint in PROVIDER_META:
        return (hint, [hint])
    return ("unknown", [])


def extract_raw_keys(text: str) -> list[tuple[str, str | None]]:
    """Extract unique (raw_key, optional_provider_hint) pairs from pasted text."""
    results: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    for line in (text or "").splitlines():
        hint = _line_hint(line)
        found_in_line = _KEY_TOKEN_RE.findall(line)
        if not found_in_line:
            # Check key=value or standalone stripped token for custom providers (e.g. Mistral/Cerebras)
            stripped = line.strip().strip('"').strip("'").strip(",")
            if "=" in stripped:
                lhs, rhs = stripped.split("=", 1)
                hint = hint or _line_hint(lhs)
                stripped = rhs.strip().strip('"').strip("'")
            if hint and len(stripped) >= 24 and " " not in stripped and stripped.isascii():
                found_in_line = [stripped]
        for tok in found_in_line:
            t = tok.strip().rstrip(",;\"'")
            h = key_hash(t)
            if h in seen:
                continue
            seen.add(h)
            results.append((t, hint))
    return results


def _http_probe(url: str, headers: dict[str, str], timeout: float = 4.5) -> tuple[int, int]:
    """Perform a lightweight GET probe. Returns (http_status, latency_ms). 0 = network error."""
    t0 = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": "NidaKeyCheck/1.0", **headers}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            return (status, int((time.monotonic() - t0) * 1000))
    except urllib.error.HTTPError as e:
        return (int(e.code), int((time.monotonic() - t0) * 1000))
    except Exception:
        return (0, int((time.monotonic() - t0) * 1000))


def _probe_single_provider(provider: str, raw_key: str, timeout: float = 4.5) -> tuple[str, int, int]:
    """Probe one provider endpoint. Returns (status_label, http_code, latency_ms)."""
    endpoints: list[tuple[str, dict[str, str]]] = []
    if provider == "gemini":
        endpoints.append((f"https://generativelanguage.googleapis.com/v1beta/models?key={raw_key}", {}))
    elif provider == "groq":
        endpoints.append(("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {raw_key}"}))
    elif provider == "openrouter":
        endpoints.append(("https://openrouter.ai/api/v1/models", {"Authorization": f"Bearer {raw_key}"}))
    elif provider == "cartesia":
        endpoints.append(
            (
                "https://api.cartesia.ai/voices",
                {"X-API-Key": raw_key, "Cartesia-Version": "2024-06-10"},
            )
        )
    elif provider == "elevenlabs":
        endpoints.append(("https://api.elevenlabs.io/v1/user", {"xi-api-key": raw_key}))
    elif provider == "anthropic":
        endpoints.append(
            (
                "https://api.anthropic.com/v1/models",
                {"x-api-key": raw_key, "anthropic-version": "2023-06-01"},
            )
        )
    elif provider == "xai":
        endpoints.append(("https://api.x.ai/v1/models", {"Authorization": f"Bearer {raw_key}"}))
    elif provider == "deepseek":
        endpoints.append(("https://api.deepseek.com/models", {"Authorization": f"Bearer {raw_key}"}))
    elif provider == "openai":
        endpoints.append(("https://api.openai.com/v1/models", {"Authorization": f"Bearer {raw_key}"}))
    elif provider == "minimax":
        endpoints.append(("https://api.minimax.chat/v1/models", {"Authorization": f"Bearer {raw_key}"}))
        endpoints.append(("https://api.minimaxi.chat/v1/models", {"Authorization": f"Bearer {raw_key}"}))
    elif provider == "together":
        endpoints.append(("https://api.together.xyz/v1/models", {"Authorization": f"Bearer {raw_key}"}))
    elif provider == "fireworks":
        endpoints.append(
            ("https://api.fireworks.ai/inference/v1/models", {"Authorization": f"Bearer {raw_key}"})
        )
    elif provider == "mistral":
        endpoints.append(("https://api.mistral.ai/v1/models", {"Authorization": f"Bearer {raw_key}"}))
    elif provider == "cerebras":
        endpoints.append(("https://api.cerebras.ai/v1/models", {"Authorization": f"Bearer {raw_key}"}))
    else:
        return ("invalid", 0, 0)

    last_code, last_ms = 0, 0
    for url, hdrs in endpoints:
        code, ms = _http_probe(url, hdrs, timeout=timeout)
        last_code, last_ms = code, ms
        if code == 200:
            return ("active", code, ms)
        if code == 429:
            return ("cooling", code, ms)
        if code in (401, 403):
            continue
        if code == 400 and provider == "minimax":
            # Some MiniMax accounts return 400 on /models while auth passed
            return ("active", code, ms)
    if last_code in (401, 403):
        return ("invalid", last_code, last_ms)
    return ("invalid" if last_code >= 400 else "unverified", last_code, last_ms)


def detect_and_probe_key(
    raw_key: str,
    hint: str | None = None,
    probe: bool = True,
    timeout: float = 4.5,
) -> dict[str, Any]:
    """Classify and optionally live-probe a single key. NEVER returns raw_key."""
    primary, candidates = classify_key_format(raw_key, hint=hint)
    masked = mask_key(raw_key)
    kh = key_hash(raw_key)

    if not candidates:
        return {
            "id": kh,
            "provider": "unknown",
            "provider_name": "Unknown",
            "badge": "Unknown",
            "status": "invalid",
            "masked_hint": masked,
            "latency_ms": 0,
            "http_code": 0,
        }

    if not probe:
        chosen = primary if primary in PROVIDER_META else candidates[0]
        meta = PROVIDER_META.get(chosen, {"name": chosen, "badge": "API"})
        return {
            "id": kh,
            "provider": chosen,
            "provider_name": meta["name"],
            "badge": meta["badge"],
            "status": "active",
            "masked_hint": masked,
            "latency_ms": 0,
            "http_code": 0,
            "probed": False,
        }

    best_unverified: dict[str, Any] | None = None
    last_result: dict[str, Any] | None = None
    for prov in candidates:
        st, code, ms = _probe_single_provider(prov, raw_key, timeout=timeout)
        meta = PROVIDER_META.get(prov, {"name": prov, "badge": "API"})
        rec = {
            "id": kh,
            "provider": prov,
            "provider_name": meta["name"],
            "badge": meta["badge"],
            "status": st,
            "masked_hint": masked,
            "latency_ms": ms,
            "http_code": code,
            "probed": True,
        }
        last_result = rec
        if st in ("active", "cooling"):
            return rec
        if st == "unverified" and best_unverified is None:
            best_unverified = rec

    if best_unverified is not None and primary in PROVIDER_META:
        return best_unverified
    if last_result is not None:
        if primary in PROVIDER_META:
            meta = PROVIDER_META[primary]
            last_result["provider"] = primary
            last_result["provider_name"] = meta["name"]
            last_result["badge"] = meta["badge"]
        return last_result
    return {
        "id": kh,
        "provider": candidates[0],
        "provider_name": PROVIDER_META[candidates[0]]["name"],
        "badge": PROVIDER_META[candidates[0]]["badge"],
        "status": "invalid",
        "masked_hint": masked,
        "latency_ms": 0,
        "http_code": 0,
    }


class SmartKeyStore:
    """Thread-safe persistent auto-rotation pool for auto-detected API keys.

    - NEVER deletes existing keys (append/update only).
    - NEVER returns raw keys in any public summary/API response.
    """

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "smart_keys.json"
        self._lock = threading.RLock()

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "keys": [], "updated_at": _iso_now()}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("keys"), list):
                return data
        except Exception:
            pass
        return {"version": 1, "keys": [], "updated_at": _iso_now()}

    def _save(self, data: dict[str, Any]) -> None:
        data["updated_at"] = _iso_now()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def _public_record(self, rec: dict[str, Any]) -> dict[str, Any]:
        prov = rec.get("provider", "unknown")
        meta = PROVIDER_META.get(prov, {"name": prov, "badge": "API", "color": "#64748B"})
        return {
            "id": rec.get("id", ""),
            "provider": prov,
            "provider_name": meta["name"],
            "badge": meta["badge"],
            "color": meta.get("color", "#64748B"),
            "status": rec.get("status", "active"),
            "masked_hint": rec.get("masked_hint", "****"),
            "latency_ms": int(rec.get("latency_ms", 0) or 0),
            "added_at": rec.get("added_at", ""),
            "last_tested_at": rec.get("last_tested_at", ""),
        }

    def list_summary(self) -> dict[str, Any]:
        """Return masked keys + provider counts for UI pills (never raw keys)."""
        with self._lock:
            data = self._load()
            pub_keys = [self._public_record(r) for r in data.get("keys", [])]
        counts: dict[str, dict[str, Any]] = {}
        for k in pub_keys:
            p = k["provider"]
            if p not in counts:
                meta = PROVIDER_META.get(p, {"name": p, "badge": "API", "color": "#64748B"})
                counts[p] = {
                    "provider": p,
                    "name": meta["name"],
                    "badge": meta["badge"],
                    "color": meta.get("color", "#64748B"),
                    "total": 0,
                    "active": 0,
                    "cooling": 0,
                }
            counts[p]["total"] += 1
            if k["status"] == "active":
                counts[p]["active"] += 1
            elif k["status"] == "cooling":
                counts[p]["cooling"] += 1
        return {
            "ok": True,
            "total": len(pub_keys),
            "active_total": sum(1 for k in pub_keys if k["status"] in ("active", "cooling")),
            "providers": list(counts.values()),
            "keys": pub_keys,
            "supported_providers": [
                {"provider": k, "name": v["name"], "badge": v["badge"], "color": v["color"]}
                for k, v in PROVIDER_META.items()
            ],
        }

    def auto_detect_and_add(
        self,
        raw_text: str,
        *,
        probe: bool = True,
        timeout: float = 4.5,
        on_key_added: Callable[[str, str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Parse pasted text, auto-detect & probe every key, append valid keys to pool."""
        extracted = extract_raw_keys(raw_text)
        if not extracted:
            return {
                "ok": False,
                "error": "no_keys_found",
                "message": "No recognizable API keys found in pasted text.",
                "added": 0,
                "duplicates": 0,
                "invalid": 0,
                "results": [],
                "summary": self.list_summary(),
            }

        results: list[dict[str, Any]] = []
        added = 0
        duplicates = 0
        invalid = 0

        with self._lock:
            data = self._load()
            existing_by_id = {r.get("id"): r for r in data.get("keys", []) if isinstance(r, dict)}

            for raw_key, hint in extracted:
                det = detect_and_probe_key(raw_key, hint=hint, probe=probe, timeout=timeout)
                kid = det["id"]
                st = det["status"]

                if st in ("active", "cooling") or (not probe and det["provider"] in PROVIDER_META):
                    if kid in existing_by_id:
                        existing_by_id[kid]["status"] = st
                        existing_by_id[kid]["last_tested_at"] = _iso_now()
                        existing_by_id[kid]["latency_ms"] = det.get("latency_ms", 0)
                        det["action"] = "duplicate_refreshed"
                        duplicates += 1
                    else:
                        rec = {
                            "id": kid,
                            "provider": det["provider"],
                            "key": raw_key,
                            "masked_hint": det["masked_hint"],
                            "status": st,
                            "latency_ms": det.get("latency_ms", 0),
                            "added_at": _iso_now(),
                            "last_tested_at": _iso_now(),
                        }
                        data["keys"].append(rec)
                        existing_by_id[kid] = rec
                        det["action"] = "added"
                        added += 1
                        if on_key_added is not None:
                            try:
                                on_key_added(det["provider"], raw_key, det)
                            except Exception:
                                pass
                else:
                    det["action"] = "rejected"
                    invalid += 1
                results.append(det)

            self._save(data)

        return {
            "ok": True,
            "detected": len(results),
            "added": added,
            "duplicates": duplicates,
            "invalid": invalid,
            "results": results,
            "summary": self.list_summary(),
        }

    def get_rotation_keys(self, providers: tuple[str, ...] | None = None) -> list[tuple[str, str]]:
        """Internal helper for LLM/voice modules to pull active/cooling keys for rotation."""
        with self._lock:
            data = self._load()
            keys = data.get("keys", [])
        out: list[tuple[str, str]] = []
        for r in keys:
            if not isinstance(r, dict):
                continue
            p = str(r.get("provider") or "")
            k = str(r.get("key") or "").strip()
            st = str(r.get("status") or "active")
            if not k or st == "invalid":
                continue
            if providers and p not in providers:
                continue
            out.append((p, k))
        return out


# OpenAI-compatible chat endpoints & default fast models for universal rotation
_OPENAI_COMPAT_CHAT: dict[str, tuple[str, str]] = {
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "llama-3.3-70b-versatile"),
    "openrouter": (
        "https://openrouter.ai/api/v1/chat/completions",
        "meta-llama/llama-3.3-70b-instruct:free",
    ),
    "deepseek": ("https://api.deepseek.com/chat/completions", "deepseek-chat"),
    "openai": ("https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
    "minimax": ("https://api.minimax.chat/v1/text/chatcompletion_v2", "MiniMax-Text-01"),
    "xai": ("https://api.x.ai/v1/chat/completions", "grok-2-latest"),
    "together": (
        "https://api.together.xyz/v1/chat/completions",
        "meta-llama/Llama-3.3-70B-Instruct-Turbo",
    ),
    "fireworks": (
        "https://api.fireworks.ai/inference/v1/chat/completions",
        "accounts/fireworks/models/llama-v3p3-70b-instruct",
    ),
    "mistral": ("https://api.mistral.ai/v1/chat/completions", "mistral-small-latest"),
    "cerebras": ("https://api.cerebras.ai/v1/chat/completions", "llama-3.3-70b"),
}


def call_provider_chat(
    provider: str,
    api_key: str,
    prompt: str,
    system_prompt: str,
    *,
    temperature: float = 0.65,
    max_tokens: int = 160,
    timeout: float = 6.5,
) -> str | None:
    """Call any supported LLM provider with a clean unified interface."""
    if provider == "gemini":
        body = json.dumps(
            {
                "contents": [{"parts": [{"text": f"{system_prompt}\n\n{prompt}"}]}],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
            }
        ).encode("utf-8")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            obj = json.loads(resp.read().decode("utf-8"))
            txt = obj["candidates"][0]["content"]["parts"][0]["text"].strip()
            return txt or None

    if provider == "anthropic":
        body = json.dumps(
            {
                "model": "claude-3-5-haiku-latest",
                "max_tokens": max_tokens,
                "system": system_prompt,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=body,
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            obj = json.loads(resp.read().decode("utf-8"))
            parts = obj.get("content") or []
            txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            return txt or None

    if provider in _OPENAI_COMPAT_CHAT:
        url, model = _OPENAI_COMPAT_CHAT[provider]
        body = json.dumps(
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            obj = json.loads(resp.read().decode("utf-8"))
            txt = obj["choices"][0]["message"]["content"].strip()
            return txt or None

    return None
