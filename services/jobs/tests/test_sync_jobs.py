"""Sync timer, online keep-alive, and the standby (online) copy stepping aside."""

import asyncio

import httpx
import pytest

from jobs import worker


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "tok")
    monkeypatch.setenv("API_INTERNAL_URL", "http://api:8000")
    monkeypatch.delenv("SYNC_ROLE", raising=False)


def api(seen: list, leader_active: bool = True, leader_status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/internal/sync/leader":
            return httpx.Response(leader_status, json={"active": leader_active})
        return httpx.Response(200, json={"ok": True})

    return httpx.MockTransport(handler)


def paths(seen):
    return [r.url.path for r in seen]


def test_sync_tick_needs_a_peer_and_a_token(token, monkeypatch):
    seen = []
    ctx = {"http": worker.api_client(api(seen))}
    monkeypatch.delenv("SYNC_PEER_URL", raising=False)
    assert asyncio.run(worker.sync_tick(ctx)) == {"skipped": "sync_not_configured"}
    monkeypatch.setenv("SYNC_PEER_URL", "https://online.example")
    monkeypatch.setenv("SYNC_TOKEN", "x" * 32)
    assert asyncio.run(worker.sync_tick(ctx)) == {"ok": True}
    assert paths(seen) == ["/internal/sync/run"]


def test_primary_runs_everything_without_asking(token):
    seen = []
    ctx = {"http": worker.api_client(api(seen))}
    asyncio.run(worker.dialer_tick(ctx))
    asyncio.run(worker.messaging_tick(ctx))
    assert paths(seen) == ["/internal/dialer/tick", "/internal/messaging/tick"]


def test_standby_never_dials_and_waits_while_the_pc_is_around(token, monkeypatch):
    monkeypatch.setenv("SYNC_ROLE", "standby")
    seen = []
    ctx = {"http": worker.api_client(api(seen, leader_active=False))}
    assert asyncio.run(worker.dialer_tick(ctx)) == {"skipped": "standby_no_phone_line"}
    assert asyncio.run(worker.watchdog_tick(ctx)) == {"skipped": "standby_no_phone_line"}
    assert asyncio.run(worker.after_call_run(ctx)) == {"skipped": "standby_no_phone_line"}
    assert asyncio.run(worker.messaging_tick(ctx)) == {"skipped": "standby_primary_active"}
    assert asyncio.run(worker.automations_tick(ctx)) == {"skipped": "standby_primary_active"}
    assert paths(seen) == ["/internal/sync/leader"]  # asked once, cached for a minute


def test_standby_takes_over_when_the_pc_is_gone_or_the_api_cannot_say(token, monkeypatch):
    monkeypatch.setenv("SYNC_ROLE", "standby")
    seen = []
    ctx = {"http": worker.api_client(api(seen, leader_active=True))}
    assert asyncio.run(worker.messaging_tick(ctx)) == {"ok": True}
    seen2 = []
    ctx2 = {"http": worker.api_client(api(seen2, leader_status=404))}  # older API: run as before
    assert asyncio.run(worker.automations_tick(ctx2)) == {"ok": True}


def test_keepalive_opens_the_online_health_page(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text="ok")

    monkeypatch.delenv("ONLINE_URL", raising=False)
    assert asyncio.run(worker.online_keepalive({})) == {"skipped": "online_url_not_set"}
    monkeypatch.setenv("ONLINE_URL", "https://nida-x.onrender.com/")
    res = asyncio.run(worker.online_keepalive({}, httpx.MockTransport(handler)))
    assert res == {"ok": True, "status": 200}
    assert str(seen[0].url) == "https://nida-x.onrender.com/ar/health"

    def down(request):
        raise httpx.ConnectError("down")

    assert asyncio.run(worker.online_keepalive({}, httpx.MockTransport(down))) == {
        "ok": False,
        "error": "unreachable",
    }


def test_new_tasks_are_registered():
    names = {f.__name__ for f in worker.WorkerSettings.functions}
    assert {"sync_tick", "online_keepalive"} <= names
