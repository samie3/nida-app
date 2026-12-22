"""Test setup: a real PostgreSQL (+pgvector) database, migrated with Alembic.

Set TEST_DATABASE_URL to point somewhere else; default is a local `nida_test` db.
Every test starts from empty tables.
"""

import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://nida:nida@localhost:5432/nida_test"
)
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-pytest-only-0123456789")
os.environ.setdefault("ENCRYPTION_KEY", "test-encryption-passphrase")
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("UPLOAD_DIR", "/tmp/nida-test-uploads")
os.environ.setdefault("RECORDINGS_DIR", "/tmp/nida-test-recordings")
os.environ.setdefault("MAILER", "fake")  # emails are captured in memory, never sent
os.environ.setdefault("BILLING_PROVIDER", "fake")
os.environ.setdefault("MESSAGING_TRANSPORT", "fake")  # Phase 3: messages go to an in-memory outbox
os.environ.setdefault("GOOGLE_CLIENT", "fake")  # in-memory Google (app/google/client.py: FakeGoogle)
os.environ.setdefault("SOCIAL_CLIENT", "fake")  # in-memory Instagram / X / TikTok (app/social/platforms.py)

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.models import Base  # noqa: E402

API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    cfg = Config(os.path.join(API_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(API_DIR, "alembic"))
    with get_engine().begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def clean_tables():
    _reset_phase5_state()
    yield
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def client():
    import importlib.util

    from app.main import create_app

    if importlib.util.find_spec("app.routers.auth"):
        from app.routers.auth import login_limiter

        login_limiter.clear()
    with TestClient(create_app()) as c:
        yield c


# Phase 2 fixtures (fake voice-worker dispatcher, frozen clock).
from tests.calls_helpers import at, dispatcher, internal_token  # noqa: E402, F401

# Phase 4 fixture (scripted fake LLM for smart upgrades).
from tests.smart_helpers import script_llm  # noqa: E402, F401


def _reset_phase5_state():
    """Phase 5: in-memory rate limiters and the fake mailer outbox start empty in every test."""
    from app.mailer import fake_outbox
    from app.routers.public import demo_limiter
    from app.routers.signup import resend_limiter, signup_limiter

    for limiter in (signup_limiter, resend_limiter, demo_limiter):
        limiter.clear()
    fake_outbox().clear()
    from app.messaging.channels import FAKE_OUTBOX

    FAKE_OUTBOX.clear()
    from app.social.platforms import FAKE_SOCIAL

    FAKE_SOCIAL.clear()
