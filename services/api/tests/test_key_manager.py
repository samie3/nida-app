"""key_manager: rotation on 429/5xx/timeout, provider fallback, health lights, usage, encryption.

All providers here are fakes: no network calls.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.crypto import decrypt, encrypt
from app.db import SessionLocal
from app.key_manager import AllProvidersFailed, CallResult, KeyManager, ProviderError, provider_health
from app.key_manager.adapters import test_key as adapter_test_key
from app.models import ApiKey, ProviderSetting, UsageCost
from app.tenancy import scope_session
from tests.helpers import login, make_org


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

    def __call__(self):
        return self.now

    def advance(self, seconds: float):
        self.now += timedelta(seconds=seconds)


class FakeProviders:
    """Scripted behaviour per API key: list of outcomes consumed in order ("ok" or an error kind)."""

    def __init__(self, script: dict[str, list[str]]):
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, provider: str, api_key: str, config: dict) -> CallResult:
        self.calls.append((provider, api_key))
        outcome = self.script.get(api_key, ["ok"]).pop(0) if self.script.get(api_key) else "ok"
        if outcome == "ok":
            return CallResult(value=f"{provider}:{api_key}", units=100, unit_type="tokens", cost_usd=0.001)
        if outcome == "429":
            raise ProviderError.from_status(429)
        if outcome == "500":
            raise ProviderError.from_status(503)
        if outcome == "401":
            raise ProviderError.from_status(401)
        if outcome == "400":
            raise ProviderError.from_status(400)
        raise ProviderError(outcome)


@pytest.fixture
def org():
    org_id, _ = make_org("Org A", "owner@a.com")
    return org_id


def _add_key(db, provider, raw, priority=0, enabled=True):
    k = ApiKey(
        provider=provider, encrypted_key=encrypt(raw), key_hint=raw[-4:], priority=priority, enabled=enabled
    )
    db.add(k)
    db.flush()
    return k


def _llm_order(db, providers):
    for row in db.execute(select(ProviderSetting).where(ProviderSetting.capability == "llm")).scalars():
        db.delete(row)
    db.flush()
    for i, p in enumerate(providers):
        db.add(ProviderSetting(capability="llm", provider=p, position=i))
    db.flush()


def test_keys_are_encrypted_at_rest(org):
    with scope_session(SessionLocal(), org) as db:
        k = _add_key(db, "gemini", "AIza-secret-value-1234")
        db.commit()
        assert "secret" not in k.encrypted_key
        assert decrypt(k.encrypted_key) == "AIza-secret-value-1234"


def test_rotates_to_next_key_on_429_and_cools_down(org):
    clock = Clock()
    with scope_session(SessionLocal(), org) as db:
        _llm_order(db, ["gemini"])
        k1 = _add_key(db, "gemini", "key-one-1111", priority=0)
        k2 = _add_key(db, "gemini", "key-two-2222", priority=1)
        db.commit()
        fake = FakeProviders({"key-one-1111": ["429"]})
        km = KeyManager(db, cooldown_seconds=60, clock=clock)

        r = km.run("llm", fake)
        assert r.value == "gemini:key-two-2222"
        assert [c[1] for c in fake.calls] == ["key-one-1111", "key-two-2222"]
        db.refresh(k1)
        assert k1.cooldown_until == clock.now + timedelta(seconds=60)
        assert provider_health([k1, k2], clock.now) == "yellow"

        # While key 1 cools down, it is skipped entirely.
        fake.calls.clear()
        km.run("llm", fake)
        assert [c[1] for c in fake.calls] == ["key-two-2222"]

        # After the cooldown, key 1 is first again and back to green on success.
        clock.advance(61)
        fake.calls.clear()
        km.run("llm", fake)
        assert [c[1] for c in fake.calls] == ["key-one-1111"]
        db.refresh(k1)
        assert k1.consecutive_failures == 0 and provider_health([k1, k2], clock.now) == "green"


def test_cooldown_grows_with_repeated_failures(org):
    clock = Clock()
    with scope_session(SessionLocal(), org) as db:
        _llm_order(db, ["gemini"])
        k1 = _add_key(db, "gemini", "key-one-1111")
        _add_key(db, "gemini", "key-two-2222", priority=1)
        db.commit()
        fake = FakeProviders({"key-one-1111": ["500", "500", "500"]})
        km = KeyManager(db, cooldown_seconds=60, clock=clock)
        for expected in (60, 120, 240):
            km.run("llm", fake)
            db.refresh(k1)
            assert k1.cooldown_until == clock.now + timedelta(seconds=expected)
            clock.advance(expected + 1)


def test_falls_back_to_next_provider_when_all_keys_fail(org):
    with scope_session(SessionLocal(), org) as db:
        _llm_order(db, ["gemini", "groq", "openrouter"])
        _add_key(db, "gemini", "gem-a-1111")
        _add_key(db, "gemini", "gem-b-2222", priority=1)
        _add_key(db, "groq", "groq-a-3333")
        db.commit()
        fake = FakeProviders({"gem-a-1111": ["timeout"], "gem-b-2222": ["500"]})
        r = KeyManager(db).run("llm", fake, operation="chat")
        assert r.provider == "groq"
        assert [a["error"] for a in r.attempts] == ["timeout", "server"]
        rows = db.execute(select(UsageCost).order_by(UsageCost.created_at)).scalars().all()
        assert [u.success for u in rows] == [False, False, True]
        assert float(rows[-1].cost_usd) == pytest.approx(0.001)


def test_turning_off_a_key_shows_yellow_and_next_key_is_used(org):
    """ROADMAP 1.4 'done when': disabling a key -> yellow light, next key used automatically."""
    make_org_client = login("owner@a.com")
    with scope_session(SessionLocal(), org) as db:
        _llm_order(db, ["gemini"])
        k1 = _add_key(db, "gemini", "key-one-1111")
        _add_key(db, "gemini", "key-two-2222", priority=1)
        db.commit()
        k1_id = k1.id
    health = {p["provider"]: p["health"] for p in make_org_client.get("/integrations/health").json()}
    assert health["gemini"] == "green"
    assert make_org_client.patch(f"/integrations/keys/{k1_id}", json={"enabled": False}).status_code == 200
    health = {p["provider"]: p["health"] for p in make_org_client.get("/integrations/health").json()}
    assert health["gemini"] == "yellow"
    with scope_session(SessionLocal(), org) as db:
        fake = FakeProviders({})
        assert KeyManager(db).run("llm", fake).value == "gemini:key-two-2222"
        assert [c[1] for c in fake.calls] == ["key-two-2222"]


def test_bad_request_stops_without_rotating(org):
    with scope_session(SessionLocal(), org) as db:
        _llm_order(db, ["gemini", "groq"])
        _add_key(db, "gemini", "gem-a-1111")
        _add_key(db, "groq", "groq-a-3333")
        db.commit()
        fake = FakeProviders({"gem-a-1111": ["400"]})
        with pytest.raises(ProviderError):
            KeyManager(db).run("llm", fake)
        assert len(fake.calls) == 1


def test_rejected_key_turns_red_and_is_skipped(org):
    clock = Clock()
    with scope_session(SessionLocal(), org) as db:
        _llm_order(db, ["gemini"])
        k1 = _add_key(db, "gemini", "gem-a-1111")
        db.commit()
        with pytest.raises(AllProvidersFailed) as exc:
            KeyManager(db, clock=clock).run("llm", FakeProviders({"gem-a-1111": ["401"]}))
        assert exc.value.attempts[0]["error"] == "auth"
        db.refresh(k1)
        assert provider_health([k1], clock.now) == "red"


def test_no_keys_raises_all_failed(org):
    with scope_session(SessionLocal(), org) as db:
        with pytest.raises(AllProvidersFailed):
            KeyManager(db).run("tts", FakeProviders({}))


def test_async_run_times_out_and_falls_back(org):
    with scope_session(SessionLocal(), org) as db:
        _llm_order(db, ["gemini", "groq"])
        _add_key(db, "gemini", "slow-1111")
        _add_key(db, "groq", "fast-2222")
        db.commit()

        async def call(provider, key, config):
            if key == "slow-1111":
                await asyncio.sleep(1)
            return CallResult(value=provider)

        r = asyncio.run(KeyManager(db, timeout_seconds=0.05).arun("llm", call))
        assert r.value == "groq" and r.attempts[0]["error"] == "timeout"


def test_keys_are_per_org():
    a_org, _ = make_org("Org A", "owner@a.com")
    b_org, _ = make_org("Org B", "owner@b.com")
    with scope_session(SessionLocal(), b_org) as db:
        _llm_order(db, ["gemini"])
        _add_key(db, "gemini", "b-secret-9999")
        db.commit()
    with scope_session(SessionLocal(), a_org) as db:
        _llm_order(db, ["gemini"])
        with pytest.raises(AllProvidersFailed):
            KeyManager(db).run("llm", FakeProviders({}))
    a = login("owner@a.com")
    assert a.get("/integrations/keys").json() == []


def test_adapter_test_call_classifies_http_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers.get("authorization", "")
        if key.endswith("good-key-1"):
            return httpx.Response(200, json={"data": []})
        if key.endswith("limited-key"):
            return httpx.Response(429, headers={"retry-after": "30"})
        return httpx.Response(401)

    t = httpx.MockTransport(handler)
    adapter_test_key("groq", "good-key-1", transport=t)
    with pytest.raises(ProviderError) as e:
        adapter_test_key("groq", "limited-key", transport=t)
    assert e.value.kind == "rate_limit" and e.value.retry_after == 30
    with pytest.raises(ProviderError) as e:
        adapter_test_key("groq", "bad-key-000", transport=t)
    assert e.value.kind == "auth"
    with pytest.raises(ProviderError) as e:
        adapter_test_key("silma", "anything-123")
    assert e.value.kind == "unsupported"
