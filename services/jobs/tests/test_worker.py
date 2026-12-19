import asyncio

from jobs.worker import HEARTBEAT_KEY, WorkerSettings, echo, heartbeat


class FakeRedis:
    def __init__(self):
        self.data = {}

    async def set(self, key, value, ex=None):
        self.data[key] = value


def test_heartbeat_writes_timestamp():
    r = FakeRedis()
    ts = asyncio.run(heartbeat({"redis": r}))
    assert r.data[HEARTBEAT_KEY] == ts


def test_echo():
    assert asyncio.run(echo({}, {"a": 1})) == {"ok": True, "payload": {"a": 1}}


def test_worker_registers_functions():
    names = {f.__name__ for f in WorkerSettings.functions}
    assert {"echo", "heartbeat"} <= names


# ---------------- Phase 2: timed calls to the API ----------------
import httpx  # noqa: E402
import pytest  # noqa: E402

from jobs import worker  # noqa: E402


def mock_api(seen: list, status: int = 200, body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body or {"orgs": 1, "placed": 2})

    return httpx.MockTransport(handler)


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "tok")
    monkeypatch.setenv("API_INTERNAL_URL", "http://api:8000")


def test_dialer_tick_posts_with_token_and_records_last_tick(token):
    seen, r = [], FakeRedis()
    ctx = {"http": worker.api_client(mock_api(seen)), "redis": r}
    res = asyncio.run(worker.dialer_tick(ctx))
    assert res == {"orgs": 1, "placed": 2}
    req = seen[0]
    assert req.method == "POST" and str(req.url) == "http://api:8000/internal/dialer/tick"
    assert req.headers["X-Internal-Token"] == "tok"
    assert worker.LAST_TICK_KEY in r.data


def test_after_call_run_posts(token):
    seen = []
    ctx = {"http": worker.api_client(mock_api(seen, body={"processed": 3}))}
    assert asyncio.run(worker.after_call_run(ctx)) == {"processed": 3}
    assert seen[0].url.path == "/internal/after-call/run"


def test_api_errors_never_crash_the_worker(token):
    seen, r = [], FakeRedis()
    ctx = {"http": worker.api_client(mock_api(seen, status=503)), "redis": r}
    assert asyncio.run(worker.dialer_tick(ctx)) == {"error": "http_503"}
    assert worker.LAST_TICK_KEY not in r.data

    def boom(request):
        raise httpx.ConnectError("down")

    ctx = {"http": worker.api_client(httpx.MockTransport(boom))}
    assert asyncio.run(worker.after_call_run(ctx)) == {"error": "api_unreachable"}


def test_switched_off_without_token(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "")
    seen = []
    ctx = {"http": worker.api_client(mock_api(seen))}
    assert asyncio.run(worker.dialer_tick(ctx)) == {"skipped": "internal_api_token_not_set"}
    assert seen == []


def test_schedule():
    assert worker._every(10) == {0, 10, 20, 30, 40, 50}
    assert worker._every(0) == set(range(60))
    assert worker._every(90) == {0}
    names = {c.name for c in worker.WorkerSettings.cron_jobs}
    assert any("dialer_tick" in n for n in names) and any("after_call_run" in n for n in names)
    assert {f.__name__ for f in worker.WorkerSettings.functions} >= {"dialer_tick", "after_call_run"}


# ---------------- Phase 3: messaging, automations, daily report ----------------
@pytest.mark.parametrize(
    ("fn", "path"),
    [
        ("messaging_tick", "/internal/messaging/tick"),
        ("automations_tick", "/internal/automations/tick"),
        ("daily_report_tick", "/internal/reports/daily/tick"),
    ],
)
def test_phase3_ticks_post_to_api(token, fn, path):
    seen: list = []
    client = worker.api_client(mock_api(seen, body={"orgs": 1}))
    res = asyncio.run(getattr(worker, fn)({"http": client}))
    asyncio.run(client.aclose())
    assert res == {"orgs": 1}
    assert seen[0].url.path == path and seen[0].headers["x-internal-token"] == "tok"


def test_phase3_ticks_registered():
    names = {f.__name__ for f in WorkerSettings.functions}
    assert {"messaging_tick", "automations_tick", "daily_report_tick"} <= names
    crons = {c.name.split(".")[-1] if c.name else "" for c in WorkerSettings.cron_jobs}
    assert any("automations_tick" in c for c in crons)


# ---------------- Google Workspace ----------------
def test_google_jobs_call_the_api(token):
    seen = []
    ctx = {"http": worker.api_client(mock_api(seen, body={"orgs": []}))}
    assert asyncio.run(worker.google_tick(ctx)) == {"orgs": []}
    asyncio.run(worker.google_backup(ctx))
    assert [str(r.url) for r in seen] == [
        "http://api:8000/internal/google/tick",
        "http://api:8000/internal/google/backup/run",
    ]
    names = {f.__name__ for f in WorkerSettings.functions}
    assert {"google_tick", "google_backup"} <= names
    assert worker._minutes(300) == {0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}


def test_google_jobs_skip_without_token(monkeypatch):
    monkeypatch.delenv("INTERNAL_API_TOKEN", raising=False)
    assert asyncio.run(worker.google_tick({})) == {"skipped": "internal_api_token_not_set"}


# ---------------- Phase 4: smart upgrades ----------------
def test_smart_jobs_post_to_their_endpoints_and_are_scheduled(token):
    seen = []
    ctx = {"http": worker.api_client(mock_api(seen, body={"orgs": 1}))}
    assert asyncio.run(worker.smart_tick(ctx)) == {"orgs": 1}
    assert asyncio.run(worker.smart_daily(ctx)) == {"orgs": 1}
    assert [r.url.path for r in seen] == ["/internal/smart/tick", "/internal/smart/daily"]
    scheduled = {c.coroutine.__name__ for c in WorkerSettings.cron_jobs}
    assert {"smart_tick", "smart_daily"} <= scheduled


# ---------------- 3.14: self-healing watchdog ----------------
def voice_worker(status: int = 200, body: dict | None = None, fail: bool = False):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/telephony/status"
        assert request.headers["X-Internal-Token"] == "tok"
        if fail:
            raise httpx.ConnectError("refused")
        return httpx.Response(status, json=body or {})

    return httpx.MockTransport(handler)


def test_watchdog_probes_the_voice_worker_and_posts_to_the_api(token):
    seen = []
    status = {
        "transport": "asterisk",
        "calls": ["c1", "c2"],
        "health": {"transport": "asterisk", "ok": False, "error": "SIM Box unreachable: ConnectError"},
    }
    ctx = {
        "http": worker.api_client(mock_api(seen, body={"orgs": 1, "opened": 1})),
        "voice_transport": voice_worker(body=status),
    }
    assert asyncio.run(worker.watchdog_tick(ctx)) == {"orgs": 1, "opened": 1}
    req = seen[0]
    assert req.url.path == "/internal/watchdog/run" and req.headers["X-Internal-Token"] == "tok"
    import json

    probe = json.loads(req.content)["voice_worker"]
    assert probe == {
        "ok": True,
        "transport": "asterisk",
        "transport_ok": False,
        "transport_error": "SIM Box unreachable: ConnectError",
        "calls": ["c1", "c2"],
    }


def test_watchdog_reports_a_dead_voice_worker_and_survives_a_dead_api(token):
    seen = []
    ctx = {"http": worker.api_client(mock_api(seen)), "voice_transport": voice_worker(fail=True)}
    asyncio.run(worker.watchdog_tick(ctx))
    import json

    assert json.loads(seen[0].content)["voice_worker"] == {"ok": False, "error": "unreachable: ConnectError"}
    assert asyncio.run(worker.probe_voice_worker(voice_worker(status=500))) == {
        "ok": False,
        "error": "http_500",
    }
    off = asyncio.run(worker.probe_voice_worker(voice_worker(status=503)))
    assert off == {"ok": True, "calls": None, "transport": None}

    def boom(request):
        raise httpx.ConnectError("api down")

    ctx = {"http": worker.api_client(httpx.MockTransport(boom)), "voice_transport": voice_worker(body={})}
    res = asyncio.run(worker.watchdog_tick(ctx))
    assert res["error"] == "api_unreachable" and res["voice_worker"]["ok"] is True


def test_watchdog_is_scheduled_every_minute(monkeypatch):
    names = {f.__name__ for f in WorkerSettings.functions}
    assert "watchdog_tick" in names
    [job] = [c for c in WorkerSettings.cron_jobs if c.name.endswith("watchdog_tick")]
    assert job.minute == set(range(60)) and job.second == {25}
    monkeypatch.delenv("INTERNAL_API_TOKEN", raising=False)
    assert asyncio.run(worker.watchdog_tick({})) == {"skipped": "internal_api_token_not_set"}


def test_api_client_drops_idle_connections_before_the_api_does():
    # uvicorn closes idle keep-alive connections after 5 s; reusing one it just closed lost a tick.
    client = worker.api_client()
    assert client._transport._pool._keepalive_expiry < 5
