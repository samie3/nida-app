"""Voice worker settings (environment variables, documented in .env.example)."""

import os
from dataclasses import dataclass, field


def _list(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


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
        default_factory=lambda: float(os.getenv("PROVIDER_TIMEOUT_SECONDS", "20"))
    )
    max_session_minutes: int = field(
        default_factory=lambda: int(os.getenv("VOICE_MAX_SESSION_MINUTES", "15"))
    )


def get_settings() -> Settings:
    return Settings()
