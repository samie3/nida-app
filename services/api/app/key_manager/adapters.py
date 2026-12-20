"""Provider registry: what each provider can do, and a cheap "test key" call.

Real streaming/voice calls are added per capability in later steps (1.5+);
each one raises `ProviderError` so the KeyManager can rotate and fall back.
Providers without a public, side-effect-free check are marked `test_supported=False`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from app.key_manager.errors import ProviderError

TestFn = Callable[[httpx.Client, str, dict], None]


@dataclass(frozen=True)
class ProviderInfo:
    key: str
    name: str
    capabilities: tuple[str, ...]
    docs_url: str
    test: TestFn | None = None
    # Extra non-secret settings this provider needs (shown as inputs in the dashboard).
    config_fields: tuple[str, ...] = field(default_factory=tuple)
    note: str = ""
    # Optional per-key overrides, e.g. which model this key should use (blank = provider default).
    optional_fields: tuple[str, ...] = field(default_factory=tuple)

    @property
    def test_supported(self) -> bool:
        return self.test is not None


def _check(resp: httpx.Response) -> None:
    if resp.status_code >= 400:
        retry = resp.headers.get("retry-after")
        raise ProviderError.from_status(
            resp.status_code,
            f"HTTP {resp.status_code}",
            retry_after=float(retry) if retry and retry.isdigit() else None,
        )


def _get(url: str, headers: Callable[[str], dict] | None = None, params: Callable[[str], dict] | None = None):
    def run(client: httpx.Client, key: str, config: dict) -> None:  # noqa: ARG001
        _check(
            client.get(url, headers=headers(key) if headers else None, params=params(key) if params else None)
        )

    return run


def _bearer(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


def _azure_test(client: httpx.Client, key: str, config: dict) -> None:
    region = (config or {}).get("region", "").strip()
    if not region or not region.replace("-", "").isalnum():
        raise ProviderError("bad_request", "Azure needs a region, e.g. uaenorth")
    url = f"https://{region}.api.cognitive.microsoft.com/sts/v1.0/issueToken"
    _check(client.post(url, headers={"Ocp-Apim-Subscription-Key": key, "Content-Length": "0"}))


def _wa_test(client: httpx.Client, key: str, config: dict) -> None:
    from app.messaging.channels import test_whatsapp_key

    test_whatsapp_key(client, key, config)


def _smtp_test(client: httpx.Client, key: str, config: dict) -> None:
    from app.messaging.channels import test_smtp_key

    test_smtp_key(client, key, config)


PROVIDERS: dict[str, ProviderInfo] = {
    p.key: p
    for p in [
        ProviderInfo(
            "gemini",
            "Google Gemini",
            ("realtime", "llm", "tts", "embedding"),
            "https://aistudio.google.com/app/apikey",
            test=_get("https://generativelanguage.googleapis.com/v1beta/models", params=lambda k: {"key": k}),
            optional_fields=("model", "realtime_model", "tts_model", "embedding_model"),
        ),
        ProviderInfo(
            "openai",
            "OpenAI",
            ("realtime", "llm", "stt", "tts", "embedding"),
            "https://platform.openai.com/api-keys",
            test=_get("https://api.openai.com/v1/models", headers=_bearer),
            optional_fields=("model", "realtime_model", "tts_model", "embedding_model"),
        ),
        ProviderInfo(
            "groq",
            "Groq",
            ("llm", "stt"),
            "https://console.groq.com/keys",
            test=_get("https://api.groq.com/openai/v1/models", headers=_bearer),
            optional_fields=("model", "stt_model"),
        ),
        ProviderInfo(
            "openrouter",
            "OpenRouter",
            ("llm",),
            "https://openrouter.ai/keys",
            test=_get("https://openrouter.ai/api/v1/key", headers=_bearer),
            optional_fields=("model",),
        ),
        ProviderInfo(
            "elevenlabs",
            "ElevenLabs",
            ("tts", "stt"),
            "https://elevenlabs.io/app/settings/api-keys",
            test=_get("https://api.elevenlabs.io/v1/user", headers=lambda k: {"xi-api-key": k}),
            optional_fields=("tts_model",),
        ),
        ProviderInfo(
            "cartesia",
            "Cartesia",
            ("tts",),
            "https://play.cartesia.ai/keys",
            test=_get(
                "https://api.cartesia.ai/voices",
                headers=lambda k: {"X-API-Key": k, "Cartesia-Version": "2024-06-10"},
            ),
            optional_fields=("tts_model",),
        ),
        ProviderInfo(
            "fish",
            "Fish Audio",
            ("tts",),
            "https://fish.audio/app/api-keys",
            test=_get("https://api.fish.audio/model", headers=_bearer, params=lambda k: {"page_size": 1}),
            optional_fields=("tts_model",),
        ),
        ProviderInfo(
            "azure",
            "Azure Speech (ar-SA)",
            ("tts", "stt"),
            "https://portal.azure.com",
            test=_azure_test,
            config_fields=("region",),
        ),
        # MiniMax has real TTS calls (step 1.5) but no side-effect-free "test key" call: the first
        # real call reports health. SILMA has no public API yet: keys are stored, calls are a stub.
        ProviderInfo(
            "minimax",
            "MiniMax",
            ("tts",),
            "https://www.minimax.io",
            config_fields=("group_id",),
            optional_fields=("tts_model",),
        ),
        ProviderInfo("silma", "SILMA (Arabic TTS)", ("tts",), "https://silma.ai", note="stub"),
        # Phase 3 messaging. The key is the secret (access token / SMTP password); the rest is config.
        ProviderInfo(
            "whatsapp_cloud",
            "WhatsApp Cloud API",
            ("whatsapp",),
            "https://developers.facebook.com/docs/whatsapp/cloud-api/get-started",
            test=_wa_test,
            config_fields=("phone_number_id",),
            optional_fields=("waba_id",),
        ),
        ProviderInfo(
            "smtp",
            "Email (SMTP)",
            ("email",),
            "https://support.google.com/a/answer/176600",
            test=_smtp_test,
            config_fields=("host", "port", "from_address"),
            optional_fields=("username", "from_name", "security"),
        ),
    ]
}


def get_provider(key: str) -> ProviderInfo | None:
    return PROVIDERS.get(key)


def test_key(
    provider: str,
    api_key: str,
    config: dict | None = None,
    *,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Raise ProviderError if the key does not work. `transport` lets tests fake the network."""
    info = PROVIDERS[provider]
    if info.test is None:
        raise ProviderError("unsupported", "no test call for this provider yet")
    try:
        with httpx.Client(timeout=timeout, transport=transport) as client:
            info.test(client, api_key, config or {})
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "timed out") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("network", type(exc).__name__) from exc
