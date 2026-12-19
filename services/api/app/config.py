"""Application settings, read from environment variables (.env in development).

Nothing secret is hard-coded: every value comes from the environment, and
`.env.example` documents each one.
"""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"  # development | test | production
    app_url: str = "http://localhost:3000"
    database_url: str = "postgresql+psycopg://nida:nida@localhost:5432/nida"
    redis_url: str = "redis://localhost:6379/0"

    # Used to sign session tokens. MUST be changed in production.
    secret_key: str = "change-me"  # noqa: S105 - placeholder, production check refuses it
    # Fernet key (32 url-safe base64 bytes) used to encrypt provider API keys at rest.
    encryption_key: str = ""

    session_cookie_name: str = "nida_session"
    session_hours: int = 12
    cookie_secure: bool = False  # set true behind HTTPS

    # Comma-separated list of browser origins allowed to call the API directly.
    cors_origins: str = "http://localhost:3000"

    default_locale: str = "ar"
    timezone: str = "Asia/Riyadh"
    default_country: str = "SA"  # used for phone-number normalization

    # Login brute-force protection.
    login_max_attempts: int = 5
    login_window_seconds: int = 300
    # Where rate-limit counters live: auto (Redis, memory in tests) | redis | memory.
    rate_limit_backend: str = "auto"

    # Uploads.
    upload_dir: str = "/data/uploads"
    max_upload_mb: int = 20

    # Voice worker (step 1.5). The worker calls the API's /internal endpoints with this shared
    # token to lease provider keys and report usage; empty = internal endpoints are switched off.
    internal_api_token: str = ""
    # Where the *browser* reaches the voice worker for "Talk to it" (WebSocket).
    voice_worker_public_url: str = "ws://localhost:8100"
    voice_ticket_seconds: int = 120
    # Phase 2: calls. The jobs worker, voice-worker and SIM Box reporter also call /internal/* with
    # the same shared `internal_api_token` (Phase 5 usage metering too).
    voice_worker_url: str = "http://voice-worker:8100"
    recordings_dir: str = "/data/recordings"
    max_recording_mb: int = 200
    # A call stuck in "dialing" longer than this is marked failed so its line is freed.
    stale_dial_seconds: int = 120
    max_call_minutes: int = 30

    # Key manager defaults (can be overridden per call).
    provider_timeout_seconds: float = 20.0
    key_cooldown_seconds: int = 60

    # --- Phase 5: sign-up, email, billing -------------------------------------------------
    brand_name: str = "Nida AI"  # used in emails; the web brand lives in apps/web/src/config/brand.ts
    signup_enabled: bool = True
    signup_max_per_ip_hour: int = 5
    verify_token_hours: int = 48
    # Transactional email (verification, receipts). console = print to log; fake = in-memory (tests).
    mailer: str = "console"  # console | smtp | fake
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "Nida AI <no-reply@example.com>"
    smtp_starttls: bool = True

    # Billing. The provider is the platform's own merchant account (not per org).
    billing_provider: str = "fake"  # fake | moyasar | tap | stripe
    billing_currency: str = "SAR"
    vat_percent: int = 15
    signup_plan: str = "trial"  # plan code every self-serve sign-up starts on
    invoice_prefix: str = "NIDA"
    renewal_days_before: int = 7  # renewal invoice is created this many days before a paid period ends
    fake_webhook_secret: str = "fake-webhook-secret"  # noqa: S105 - dev/test only adapter
    moyasar_secret_key: str = ""
    moyasar_webhook_secret: str = ""
    tap_secret_key: str = ""
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    # Call minutes are reported through /internal/usage with the shared `internal_api_token` above.

    # --- Phase 3: messaging, automations, calendar, live supervision ------------------------
    # real = send through the configured channels; fake = keep every message in memory (tests/demos).
    messaging_transport: str = "real"  # real | fake
    # SIM Box SMS gateway (services/simbox/sms_gateway.py). "{box}" is replaced by the line's box name.
    simbox_sms_url: str = "http://simbox:8089"
    # Public base URL of the API as seen from the internet (WhatsApp webhooks, email unsubscribe).
    # Empty = APP_URL + "/api" (the web app proxies /api/* to the API).
    public_api_url: str = ""
    # Max messages one automation tick / one outbox tick sends (keeps a tick short).
    messaging_batch: int = 200
    # Voice-worker URL the *browser* uses to listen to a live call (same host as "Talk to it").
    supervise_ticket_seconds: int = 60

    @property
    def public_api_base(self) -> str:
        return (self.public_api_url or self.app_url.rstrip("/") + "/api").rstrip("/")

    # --- Google Workspace (per company) ----------------------------------------------------
    # Each company pastes its own Google OAuth client id/secret in Integrations → Google.
    # Optional platform-wide default client (used when a company leaves the fields empty).
    google_client_id: str = ""
    google_client_secret: str = ""
    # Public base URL Google redirects back to (defaults to APP_URL). The redirect URL to paste in
    # Google Cloud is "<base>/api/google/oauth/callback".
    google_redirect_base: str = ""
    google_client: str = "http"  # http | fake (tests / demo without Google)
    google_timeout_seconds: float = 30.0
    # Nightly Drive backup: local hour (company timezone) and how many days of backups to keep.
    google_backup_hour: int = 2
    google_backup_retention_days: int = 30

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, v: str) -> str:
        # Accept plain postgresql:// URLs (as in .env.example) and use the psycopg3 driver.
        if v.startswith("postgresql://"):
            return "postgresql+psycopg://" + v[len("postgresql://") :]
        if v.startswith("postgres://"):
            return "postgresql+psycopg://" + v[len("postgres://") :]
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    feature_defaults: dict[str, bool] = Field(
        default_factory=lambda: {
            # Compliance + product switches; every org gets these rows on creation.
            "ai_disclosure": True,
            "dialect_mirror": False,
            "recording_notice": True,
            "prayer_time_pause": True,
            "hijri_dates": True,
        }
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
