"""Voice worker settings (environment variables, documented in .env.example)."""

import os
from dataclasses import dataclass, field


def _list(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


def env_number(name: str, default: float) -> float:
    """A positive number from the environment; missing, empty, unreadable or <= 0 uses the default."""
    raw = os.getenv(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass
class Settings:
    api_internal_url: str = field(
        default_factory=lambda: os.getenv("API_INTERNAL_URL", "http://localhost:8000")
    )
    internal_api_token: str = field(default_factory=lambda: os.getenv("INTERNAL_API_TOKEN", ""))
    # Browser origins allowed to open the "Talk to it" WebSocket (same list as the API's CORS).
    allowed_origins: list[str] = field(
        default_factory=lambda: _list(os.getenv("CORS_ORIGINS", "http://localhost:3000"))
    )
    provider_timeout_seconds: float = field(
        default_factory=lambda: env_number("PROVIDER_TIMEOUT_SECONDS", 20.0)
    )
    max_session_minutes: int = field(default_factory=lambda: int(env_number("VOICE_MAX_SESSION_MINUTES", 15)))


def get_settings() -> Settings:
    return Settings()
