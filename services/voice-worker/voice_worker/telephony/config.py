"""Telephony settings (environment variables, all documented in the root .env.example)."""

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


@dataclass
class TelephonySettings:
    api_internal_url: str = field(default_factory=lambda: _env("API_INTERNAL_URL", "http://localhost:8000"))
    internal_api_token: str = field(default_factory=lambda: _env("INTERNAL_API_TOKEN", ""))
    # "fake" = no hardware (default, safe); "asterisk" = SIM Box via AudioSocket + ARI.
    transport: str = field(default_factory=lambda: _env("CALL_TRANSPORT", "fake").lower())
    # "auto" = the AI agent if the conversation engine registered it, else the "echo" test handler.
    handler: str = field(default_factory=lambda: _env("CALL_HANDLER", "auto").lower())
    audiosocket_host: str = field(default_factory=lambda: _env("AUDIOSOCKET_HOST", "0.0.0.0"))  # noqa: S104
    audiosocket_port: int = field(default_factory=lambda: int(_env("AUDIOSOCKET_PORT", "9092")))
    ari_url: str = field(default_factory=lambda: _env("SIMBOX_ARI_URL", "http://simbox:8088/ari"))
    ari_user: str = field(default_factory=lambda: _env("SIMBOX_ARI_USER", "nida"))
    ari_password: str = field(default_factory=lambda: _env("SIMBOX_ARI_PASSWORD", ""))
    box: str = field(default_factory=lambda: _env("SIMBOX_BOX_NAME", "main"))
    # How Asterisk dials a number on one modem. {device} = quectel0, {number} = formatted number.
    dial_template: str = field(
        default_factory=lambda: _env("SIMBOX_DIAL_TEMPLATE", "Quectel/{device}/{number}")
    )
    # "e164" (+9665...) or "local" (05...). Both normally work from a Saudi SIM.
    dial_format: str = field(default_factory=lambda: _env("SIMBOX_DIAL_FORMAT", "e164").lower())
    outbound_context: str = field(default_factory=lambda: _env("SIMBOX_OUTBOUND_CONTEXT", "nida-outbound"))
    ring_timeout_seconds: int = field(default_factory=lambda: int(_env("RING_TIMEOUT_SECONDS", "45")))
    max_call_minutes: int = field(default_factory=lambda: int(_env("MAX_CALL_MINUTES", "30")))
    record_calls: bool = field(default_factory=lambda: _env("RECORD_CALLS", "true").lower() != "false")


def get_settings() -> TelephonySettings:
    return TelephonySettings()
