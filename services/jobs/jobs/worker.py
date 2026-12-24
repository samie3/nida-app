"""Background worker (arq on Redis).

Timed tasks:
  * heartbeat            every minute: proves the worker is alive (dashboard light).
  * dialer_tick          every DIALER_TICK_SECONDS (default 10 s): the API places due calls
                         (callbacks first, then campaign leads) on free SIM lines.
  * after_call_run       every AFTER_CALL_SECONDS (default 30 s): the API writes transcript, summary,
                         callbacks, opt-outs and contact memory for finished calls.
  * messaging_tick       every MESSAGING_SECONDS (default 30 s): held messages (allowed hours) go out.
  * automations_tick     every AUTOMATIONS_SECONDS (default 30 s): "when -> then" rules run their due steps.
  * daily_report_tick    every 5 minutes: each org's daily summary by WhatsApp / email at its chosen hour.
  * google_tick          every GOOGLE_TICK_SECONDS (default 300 s): Google Calendar two-way sync, Gmail
                         replies into contact timelines, and due Google Sheet syncs (live prices).
  * google_backup        every 15 minutes: the API runs each company's nightly Drive backup once its
                         local backup hour has come (once per night).
  * smart_tick / smart_daily  Phase 4 smart upgrades (A/B winners, research, reactivation, sparring,
                         weekly coaching); the API decides what is due.
  * watchdog_tick        every WATCHDOG_SECONDS (default 60 s): probes the voice-worker
                         (GET /telephony/status: up? SIM Box reachable over ARI? which calls are live?)
                         and hands the result to the API's self-healing watchdog (3.14): stuck calls,
                         silent SIM Box, unregistered modems (restart), one owner alert per incident.
  * sync_tick            every SYNC_SECONDS (default 120 s), only where SYNC_PEER_URL is set (the PC):
                         the API swaps changes with the online copy (two-way, last write wins).
  * online_keepalive     every ONLINE_PING_MINUTES (default 10), only where ONLINE_URL is set: opens the
                         online copy's health page so the free host does not put it to sleep.
Standby copy (SYNC_ROLE=standby, the online copy): never dials or runs the phone watchdog (no modem
there), and runs the other timed tasks only while the PC copy has not synced for a while (the API's
/internal/sync/leader decides), so a message or automation never runs twice.
All call the API's /internal/* endpoints with the shared INTERNAL_API_TOKEN. All logic lives in the
API (one place, one set of tests); the worker only keeps time. If the token is empty, phone calling
is switched off and the timed tasks do nothing.
Run:  arq jobs.worker.WorkerSettings
"""

import logging
import os
from datetime import UTC, datetime

import httpx
from arq import cron
from arq.connections import RedisSettings

from jobs.health import start_health_server

log = logging.getLogger("nida.jobs")
HEARTBEAT_KEY = "nida:jobs:heartbeat"
LAST_TICK_KEY = "nida:jobs:dialer:last"


def env_int(name: str, default: int, low: int = 1) -> int:
    """A whole-number setting from the environment; a missing, empty or unreadable value uses the default."""
    raw = os.environ.get(name, "").strip()
    try:
        value = int(float(raw)) if raw else default
    except ValueError:
        log.warning("%s=%r is not a number; using %s", name, raw, default)
        value = default
    return max(low, value)


def env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        log.warning("%s=%r is not a number; using %s", name, raw, default)
        return default
    return value if value > 0 else default


def _json_dict(r: httpx.Response) -> dict | None:
    """The response body as a dict, or None when it is not a JSON object (a proxy page, an empty body)."""
    try:
        data = r.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _every(seconds: int) -> set[int]:
    """Seconds-of-the-minute for an arq cron that runs every N seconds (N between 1 and 60)."""
    seconds = max(1, min(60, int(seconds)))
    return set(range(0, 60, seconds))


def api_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=os.environ.get("API_INTERNAL_URL", "http://api:8000").rstrip("/"),
        headers={"X-Internal-Token": os.environ.get("INTERNAL_API_TOKEN", "")},
        timeout=env_float("JOBS_API_TIMEOUT_SECONDS", 60.0),
        # The API (uvicorn) drops an idle connection after 5 s and crons fire every 5-10 s, so a pooled
        # connection was sometimes reused just as the API closed it (RemoteProtocolError, a lost tick).
        # Expire ours first.
        limits=httpx.Limits(keepalive_expiry=2.0),
        transport=transport,
    )


async def startup(ctx: dict) -> None:
    ctx["http"] = api_client()
    if os.environ.get("JOBS_HEALTH_PORT", "8200") != "0":  # 0 = no health endpoint
        try:
            ctx["health_server"] = await start_health_server(ctx.get("redis"))
        except (OSError, ValueError) as exc:  # port taken or unreadable: the worker still runs
            log.warning("health endpoint not started: %s", exc)


async def shutdown(ctx: dict) -> None:
    if ctx.get("health_server"):
        ctx["health_server"].close()
    if ctx.get("http"):
        await ctx["http"].aclose()


async def heartbeat(ctx: dict) -> str:
    """Write the current time to Redis so the dashboard can show the worker is alive."""
    now = datetime.now(UTC).isoformat()
    await ctx["redis"].set(HEARTBEAT_KEY, now, ex=180)
    return now


async def echo(ctx: dict, payload: dict) -> dict:  # noqa: ARG001 - ctx is required by arq
    """Smoke-test task: returns what it was given."""
    return {"ok": True, "payload": payload}


# Timed tasks that need the phone line: a standby copy (online, no modem) never runs them.
TELEPHONY_PATHS = {"/internal/dialer/tick", "/internal/after-call/run", "/internal/watchdog/run"}
LEADER_CACHE_SECONDS = 60


def is_standby() -> bool:
    return os.environ.get("SYNC_ROLE", "primary").strip().lower() == "standby"


async def leader_active(ctx: dict) -> bool:
    """Standby copies ask the API (cached for a minute) whether the PC copy is around. Errors = run."""
    if not is_standby():
        return True
    now = datetime.now(UTC).timestamp()
    cached = ctx.get("leader")
    if cached and now - cached[0] < LEADER_CACHE_SECONDS:
        return cached[1]
    client: httpx.AsyncClient = ctx.get("http") or api_client()
    try:
        r = await client.get("/internal/sync/leader")
        body = _json_dict(r) if r.status_code < 400 else None
        active = bool(body.get("active", True)) if body is not None else True
    except httpx.HTTPError:
        active = True
    finally:
        if "http" not in ctx:
            await client.aclose()
    ctx["leader"] = (now, active)
    return active


async def _gate(ctx: dict, path: str) -> dict | None:
    """Why this copy skips a timed task now, or None to run it."""
    if not is_standby() or path.startswith("/internal/sync/"):
        return None
    if path in TELEPHONY_PATHS:
        return {"skipped": "standby_no_phone_line"}
    if not await leader_active(ctx):
        return {"skipped": "standby_primary_active"}
    return None


async def _call_api(ctx: dict, path: str, timeout: float | None = None) -> dict:
    if not os.environ.get("INTERNAL_API_TOKEN"):
        return {"skipped": "internal_api_token_not_set"}
    gate = await _gate(ctx, path)
    if gate:
        return gate
    client: httpx.AsyncClient = ctx.get("http") or api_client()
    try:
        r = await client.post(path, timeout=timeout) if timeout else await client.post(path)
    except httpx.HTTPError as exc:
        log.warning("%s: api unreachable (%s)", path, type(exc).__name__)
        return {"error": "api_unreachable"}
    finally:
        if "http" not in ctx:
            await client.aclose()
    if r.status_code >= 400:
        log.warning("%s: api said %s", path, r.status_code)
        return {"error": f"http_{r.status_code}"}
    body = _json_dict(r)
    if body is None:
        log.warning("%s: api answer was not JSON", path)
        return {"error": "bad_json"}
    return body


async def dialer_tick(ctx: dict) -> dict:
    res = await _call_api(ctx, "/internal/dialer/tick")
    if "error" not in res and "skipped" not in res and ctx.get("redis") is not None:
        await ctx["redis"].set(LAST_TICK_KEY, datetime.now(UTC).isoformat(), ex=600)
    return res


async def after_call_run(ctx: dict) -> dict:
    return await _call_api(ctx, "/internal/after-call/run")


async def messaging_tick(ctx: dict) -> dict:
    return await _call_api(ctx, "/internal/messaging/tick")


async def automations_tick(ctx: dict) -> dict:
    return await _call_api(ctx, "/internal/automations/tick")


async def daily_report_tick(ctx: dict) -> dict:
    return await _call_api(ctx, "/internal/reports/daily/tick")


async def google_tick(ctx: dict) -> dict:
    return await _call_api(ctx, "/internal/google/tick")


async def google_backup(ctx: dict) -> dict:
    return await _call_api(ctx, "/internal/google/backup/run")


def _minutes(every_seconds: int) -> set[int]:
    """Minutes-of-the-hour for an arq cron that runs every N seconds (N >= 60)."""
    step = max(1, min(60, int(every_seconds) // 60))
    return set(range(0, 60, step))


GOOGLE_TICK_SECONDS = env_int("GOOGLE_TICK_SECONDS", 300)


async def smart_tick(ctx: dict) -> dict:
    """Phase 4, every 5 min: A/B winners, pre-call research for queued leads, expired research purge."""
    return await _call_api(ctx, "/internal/smart/tick")


async def smart_daily(ctx: dict) -> dict:
    """Phase 4, hourly (the API decides what is due): reactivation, nightly sparring, weekly coaching."""
    return await _call_api(ctx, "/internal/smart/daily")


async def probe_voice_worker(transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """What the watchdog needs from the voice-worker. Never raises: a dead worker is a finding."""
    base = os.environ.get("VOICE_WORKER_URL", "http://voice-worker:8100").rstrip("/")
    headers = {"X-Internal-Token": os.environ.get("INTERNAL_API_TOKEN", "")}
    timeout = env_float("WATCHDOG_PROBE_TIMEOUT_SECONDS", 8.0)
    async with httpx.AsyncClient(base_url=base, headers=headers, timeout=timeout, transport=transport) as c:
        try:
            r = await c.get("/telephony/status")
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            return {"ok": False, "error": f"unreachable: {type(exc).__name__}"}
        if r.status_code == 503:  # up, but phone calls are switched off (no token): nothing to compare
            return {"ok": True, "calls": None, "transport": None}
        if r.status_code >= 400:
            return {"ok": False, "error": f"http_{r.status_code}"}
        data = _json_dict(r)
        if data is None:
            return {"ok": False, "error": "bad_json"}
    health = data.get("health") or {}
    return {
        "ok": True,
        "transport": health.get("transport") or data.get("transport"),
        "transport_ok": health.get("ok"),
        "transport_error": health.get("error"),
        "calls": data.get("calls") if isinstance(data.get("calls"), list) else None,
    }


async def watchdog_tick(ctx: dict) -> dict:
    """3.14: probe the voice-worker, then let the API check lines, SIM Boxes and stuck calls."""
    if not os.environ.get("INTERNAL_API_TOKEN"):
        return {"skipped": "internal_api_token_not_set"}
    gate = await _gate(ctx, "/internal/watchdog/run")
    if gate:
        return gate
    probe = await probe_voice_worker(ctx.get("voice_transport"))
    client: httpx.AsyncClient = ctx.get("http") or api_client()
    try:
        r = await client.post("/internal/watchdog/run", json={"voice_worker": probe})
    except httpx.HTTPError as exc:
        log.warning("watchdog: api unreachable (%s)", type(exc).__name__)
        return {"error": "api_unreachable", "voice_worker": probe}
    finally:
        if "http" not in ctx:
            await client.aclose()
    if r.status_code >= 400:
        log.warning("watchdog: api said %s", r.status_code)
        return {"error": f"http_{r.status_code}", "voice_worker": probe}
    body = _json_dict(r)
    return body if body is not None else {"error": "bad_json", "voice_worker": probe}


async def sync_tick(ctx: dict) -> dict:
    """PC copy: swap changes with the online copy (the API does the work and keeps the cursors)."""
    if not os.environ.get("SYNC_PEER_URL") or not os.environ.get("SYNC_TOKEN"):
        return {"skipped": "sync_not_configured"}
    return await _call_api(ctx, "/internal/sync/run", timeout=880.0)


async def online_keepalive(ctx: dict, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """Open the online copy's health page so the free host keeps it awake while this PC is on.

    One free Render service running all month uses about 744 of the 750 free hours, so this is safe.
    """
    url = os.environ.get("ONLINE_URL", "").strip().rstrip("/")
    if not url:
        return {"skipped": "online_url_not_set"}
    transport = transport or ctx.get("online_transport")
    async with httpx.AsyncClient(timeout=90.0, transport=transport, follow_redirects=True) as c:
        try:
            r = await c.get(f"{url}/ar/health")
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            log.warning("online copy unreachable (%s)", type(exc).__name__)
            return {"ok": False, "error": "unreachable"}
    return {"ok": r.status_code < 400, "status": r.status_code}


SYNC_SECONDS = env_int("SYNC_SECONDS", 120)
ONLINE_PING_MINUTES = env_int("ONLINE_PING_MINUTES", 10)
DIALER_TICK_SECONDS = env_int("DIALER_TICK_SECONDS", 10)
WATCHDOG_SECONDS = env_int("WATCHDOG_SECONDS", 60)
AFTER_CALL_SECONDS = env_int("AFTER_CALL_SECONDS", 30)
MESSAGING_SECONDS = env_int("MESSAGING_SECONDS", 30)
AUTOMATIONS_SECONDS = env_int("AUTOMATIONS_SECONDS", 30)


class WorkerSettings:
    functions = [
        echo,
        heartbeat,
        dialer_tick,
        after_call_run,
        messaging_tick,
        automations_tick,
        daily_report_tick,
        google_tick,
        google_backup,
        smart_tick,
        smart_daily,
        watchdog_tick,
        sync_tick,
        online_keepalive,
    ]
    on_startup = startup
    on_shutdown = shutdown
    cron_jobs = [
        cron(heartbeat, second={0}, run_at_startup=True),
        # unique=True (default): a slow tick is never run twice at the same time.
        cron(dialer_tick, second=_every(DIALER_TICK_SECONDS), timeout=55, max_tries=1),
        cron(
            after_call_run,
            second={(s + 5) % 60 for s in _every(AFTER_CALL_SECONDS)},
            timeout=300,
            max_tries=1,
        ),
        # Phase 3: offsets keep the ticks from all starting on the same second.
        cron(
            messaging_tick,
            second={(s + 15) % 60 for s in _every(MESSAGING_SECONDS)},
            timeout=120,
            max_tries=1,
        ),
        cron(
            automations_tick,
            second={(s + 20) % 60 for s in _every(AUTOMATIONS_SECONDS)},
            timeout=120,
            max_tries=1,
        ),
        cron(daily_report_tick, minute=set(range(0, 60, 5)), second={40}, timeout=120, max_tries=1),
    ]
    cron_jobs += [
        cron(google_tick, minute=_minutes(GOOGLE_TICK_SECONDS), second={20}, timeout=600, max_tries=1),
        # A backup uploads recordings: allow up to an hour. The API decides which companies are due.
        cron(google_backup, minute={7, 22, 37, 52}, second={40}, timeout=3600, max_tries=1),
        # Phase 4: smart upgrades (the API decides what is due).
        cron(smart_tick, minute=set(range(2, 60, 5)), second={20}, timeout=280, max_tries=1),
        cron(smart_daily, minute={7}, second={40}, timeout=900, max_tries=1),
        # 3.14 self-healing watchdog (offset so it never starts with the dialer tick).
        cron(watchdog_tick, minute=_minutes(WATCHDOG_SECONDS), second={25}, timeout=50, max_tries=1),
        # Two-way sync with the online copy (PC side) and keeping the online copy awake.
        cron(sync_tick, minute=_minutes(SYNC_SECONDS), second={50}, timeout=900, max_tries=1),
        cron(
            online_keepalive,
            minute=set(range(3, 60, max(1, min(60, ONLINE_PING_MINUTES)))),
            second={10},
            timeout=120,
            max_tries=1,
            run_at_startup=True,
        ),
    ]
    redis_settings = RedisSettings.from_dsn(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    max_jobs = 10
    health_check_interval = 30
