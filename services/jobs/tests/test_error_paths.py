"""Error paths of the jobs worker: bad settings, odd API answers, bad URLs. None may crash a tick."""

import asyncio
import importlib

import httpx
import pytest

from jobs import worker


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "tok")
    monkeypatch.setenv("API_INTERNAL_URL", "http://api:8000")


def _client(status=200, content=b"<html>proxy</html>", ctype="text/html"):
    def handler(request):
        return httpx.Response(status, content=content, headers={"content-type": ctype})

    return worker.api_client(httpx.MockTransport(handler))


def test_env_int_bad_and_missing_values(monkeypatch):
    monkeypatch.setenv("X_SECS", "abc")
    assert worker.env_int("X_SECS", 30) == 30
    monkeypatch.setenv("X_SECS", "")
    assert worker.env_int("X_SECS", 30) == 30
    monkeypatch.setenv("X_SECS", "0")
    assert worker.env_int("X_SECS", 30) == 1
    monkeypatch.setenv("X_SECS", "45")
    assert worker.env_int("X_SECS", 30) == 45
    monkeypatch.setenv("X_T", "-3")
    assert worker.env_float("X_T", 8.0) == 8.0
    monkeypatch.setenv("X_T", "nope")
    assert worker.env_float("X_T", 8.0) == 8.0


def test_module_loads_with_unreadable_intervals(monkeypatch):
    for name in ("DIALER_TICK_SECONDS", "SYNC_SECONDS", "ONLINE_PING_MINUTES", "JOBS_API_TIMEOUT_SECONDS"):
        monkeypatch.setenv(name, "ten")
    mod = importlib.reload(worker)
    try:
        assert mod.DIALER_TICK_SECONDS == 10 and mod.SYNC_SECONDS == 120
        assert mod.api_client().timeout.read == 60.0
    finally:
        monkeypatch.undo()
        importlib.reload(worker)


def test_non_json_api_answer_is_an_error_not_a_crash(token):
    res = asyncio.run(worker.messaging_tick({"http": _client()}))
    assert res == {"error": "bad_json"}


def test_json_list_answer_is_an_error(token):
    res = asyncio.run(worker.automations_tick({"http": _client(content=b"[1,2]", ctype="application/json")}))
    assert res == {"error": "bad_json"}


def test_standby_leader_with_odd_answer_runs(token, monkeypatch):
    monkeypatch.setenv("SYNC_ROLE", "standby")
    ctx = {"http": _client(content=b"[]", ctype="application/json")}
    assert asyncio.run(worker.leader_active(ctx)) is True


def test_probe_with_list_body(monkeypatch):
    def handler(request):
        return httpx.Response(200, json=["x"])

    res = asyncio.run(worker.probe_voice_worker(httpx.MockTransport(handler)))
    assert res == {"ok": False, "error": "bad_json"}


def test_probe_with_bad_url(monkeypatch):
    monkeypatch.setenv("VOICE_WORKER_URL", "http://")
    res = asyncio.run(worker.probe_voice_worker())
    assert res["ok"] is False


def test_keepalive_with_bad_url(monkeypatch):
    monkeypatch.setenv("ONLINE_URL", "http://")
    res = asyncio.run(worker.online_keepalive({}))
    assert res == {"ok": False, "error": "unreachable"}


def test_startup_survives_unreadable_health_port(monkeypatch):
    monkeypatch.setenv("JOBS_HEALTH_PORT", "eighty")
    ctx = {}
    asyncio.run(worker.startup(ctx))
    assert "health_server" not in ctx
    asyncio.run(worker.shutdown(ctx))
