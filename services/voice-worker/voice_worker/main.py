"""Voice worker service: health + the browser "Talk to it" WebSocket.

Flow for one browser test:
  1. The dashboard asks the API for a short-lived ticket (`POST /agents/{id}/talk`).
  2. The browser opens `ws(s)://<worker>/ws/talk?ticket=...` (browsers can't set headers on WebSockets).
  3. We check the page's Origin, use each ticket only once, and ask the API (internal network,
     `X-Internal-Token`) for the compiled agent. The worker never sees the database or stores keys.
  4. Pipecat runs the session; every provider call leases a key from the API's key_manager.
"""

import contextlib
import logging
from collections.abc import Awaitable, Callable

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from voice_worker.adapters import registry
from voice_worker.adapters.registry import CAPABILITIES
from voice_worker.config import Settings, get_settings
from voice_worker.engine import phone
from voice_worker.keys import ApiKeySource, KeyedCaller
from voice_worker.telephony import install as install_telephony
from voice_worker.tickets import UsedTickets, make_used_tickets  # noqa: F401 - UsedTickets re-exported

log = logging.getLogger("nida.voice")

# WebSocket close codes the browser understands (4000-4999 are application codes).
CLOSE_BAD_ORIGIN = 4403
CLOSE_BAD_TICKET = 4401
CLOSE_NOT_CONFIGURED = 4503
CLOSE_API_DOWN = 4502


class TicketError(Exception):
    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code = code
        self.reason = reason


class ApiKnowledge:
    """Knowledge search through the API (same tenant isolation and embeddings as the dashboard)."""

    def __init__(self, client: httpx.AsyncClient, base_url: str, token: str, org_id: str, agent_id: str):
        self.client, self.base_url, self.headers = client, base_url.rstrip("/"), {"X-Internal-Token": token}
        self.org_id, self.agent_id = org_id, agent_id

    async def search(self, query: str) -> dict:
        r = await self.client.post(
            f"{self.base_url}/internal/knowledge/search",
            json={"org_id": self.org_id, "agent_id": self.agent_id or None, "query": query[:2000], "k": 4},
            headers=self.headers,
        )
        r.raise_for_status()
        return r.json()


async def resolve_ticket(settings: Settings, client: httpx.AsyncClient, ticket: str) -> dict:
    try:
        r = await client.post(
            f"{settings.api_internal_url.rstrip('/')}/internal/voice/resolve",
            json={"ticket": ticket},
            headers={"X-Internal-Token": settings.internal_api_token},
        )
    except httpx.HTTPError as exc:
        raise TicketError(CLOSE_API_DOWN, "api_unreachable") from exc
    if r.status_code in (401, 404, 422):
        raise TicketError(CLOSE_BAD_TICKET, "bad_ticket")
    if r.status_code >= 400:
        raise TicketError(CLOSE_API_DOWN, "api_error")
    try:
        data = r.json()
    except ValueError as exc:
        raise TicketError(CLOSE_API_DOWN, "api_error") from exc
    if not isinstance(data, dict):
        raise TicketError(CLOSE_API_DOWN, "api_error")
    return data


def origin_allowed(origin: str, allowed: list[str]) -> bool:
    origin = (origin or "").rstrip("/")
    return bool(origin) and any(origin == a.rstrip("/") for a in allowed)


async def _default_runner(websocket: WebSocket, engine_factory, max_minutes: int) -> None:
    from voice_worker.pipecat_app import run_browser_session

    await run_browser_session(websocket, engine_factory, max_minutes=max_minutes)


def create_app(
    settings_factory: Callable[[], Settings] = get_settings,
    runner: Callable[[WebSocket, Callable, int], Awaitable[None]] | None = None,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> FastAPI:
    app = FastAPI(title="Nida voice-worker", version="0.2.0", docs_url=None, redoc_url=None)
    install_telephony(app)  # phone bridge (Phase 2): /telephony/* + AudioSocket server
    phone.install()  # the AI agent answers phone calls (CALL_HANDLER=auto|agent)
    app.state.used_tickets = make_used_tickets()
    app.state.active_sessions = 0
    run_session = runner or _default_runner
    # Internal network only: never route API calls through an HTTP(S)_PROXY from the environment.
    make_client = http_client_factory or (lambda: httpx.AsyncClient(timeout=5.0, trust_env=False))

    @app.get("/health")
    def health() -> dict:
        s = settings_factory()
        return {
            "status": "ok",
            "service": "voice-worker",
            "talk_configured": bool(s.internal_api_token),
            "active_sessions": app.state.active_sessions,
            "adapters": {cap: registry.names(cap) for cap in CAPABILITIES},
        }

    @app.websocket("/ws/talk")
    async def talk(websocket: WebSocket) -> None:
        s = settings_factory()
        # Accept first so the browser receives our close code + reason (a pre-accept close is a bare 403).
        await websocket.accept()
        if not origin_allowed(websocket.headers.get("origin", ""), s.allowed_origins):
            await websocket.close(code=CLOSE_BAD_ORIGIN, reason="origin_not_allowed")
            return
        if not s.internal_api_token:
            await websocket.close(code=CLOSE_NOT_CONFIGURED, reason="not_configured")
            return
        ticket = websocket.query_params.get("ticket", "")
        if not (10 <= len(ticket) <= 4000) or not app.state.used_tickets.claim(ticket):
            await websocket.close(code=CLOSE_BAD_TICKET, reason="bad_ticket")
            return
        client = make_client()
        try:
            try:
                agent = await resolve_ticket(s, client, ticket)
            except TicketError as exc:
                await websocket.close(code=exc.code, reason=exc.reason)
                return
            agent.setdefault("max_session_seconds", s.max_session_minutes * 60)
            # A short "mm-hmm" over the AI should not cut it off in the browser test either.
            agent.setdefault("behaviour", {})
            agent["behaviour"].setdefault("barge_in_min_ms", 250)
            keys = KeyedCaller(
                ApiKeySource(agent["org_id"], s.api_internal_url, s.internal_api_token, client),
                timeout=s.provider_timeout_seconds,
            )
            knowledge = ApiKnowledge(
                client, s.api_internal_url, s.internal_api_token, agent["org_id"], agent.get("agent_id", "")
            )
            providers = None
            from voice_worker.providers import local

            if local.enabled():  # VOICE_PROVIDERS=local: try the whole loop with no AI keys
                keys, agent, providers = (
                    local.local_keys(),
                    local.prepare_agent(agent),
                    local.LocalVoice().providers(),
                )
            phone_line = websocket.query_params.get("line") == "phone"

            def engine_factory(io):
                from voice_worker.engine.conversation import ConversationEngine

                if phone_line:  # hear exactly what a caller hears: 8 kHz, phone-line barge-in
                    from voice_worker.pipecat_app import PhoneLineIO

                    io = PhoneLineIO(io)
                    agent["behaviour"]["barge_in_min_ms"] = max(350, agent["behaviour"]["barge_in_min_ms"])
                return ConversationEngine(
                    agent,
                    keys,
                    io,
                    knowledge=knowledge,
                    providers=providers,
                    playback_events=True,
                    warm_fillers=providers is None,
                )

            app.state.active_sessions += 1
            try:
                await run_session(websocket, engine_factory, s.max_session_minutes)
            except WebSocketDisconnect:
                pass
            finally:
                app.state.active_sessions -= 1
        finally:
            await client.aclose()

    @app.websocket("/ws/supervise")
    async def supervise(websocket: WebSocket) -> None:
        """Phase 3.4: a team member listens to / whispers on / takes over a live phone call."""
        from voice_worker.telephony import router as telephony_router
        from voice_worker.telephony.supervise import (
            CLOSE_BAD_ORIGIN as S_ORIGIN,
        )
        from voice_worker.telephony.supervise import (
            CLOSE_BAD_TICKET as S_TICKET,
        )
        from voice_worker.telephony.supervise import (
            CLOSE_NOT_CONFIGURED as S_CONF,
        )
        from voice_worker.telephony.supervise import (
            CLOSE_NOT_LIVE,
            resolve_supervise_ticket,
            run_supervisor,
        )

        s = settings_factory()
        await websocket.accept()
        if not origin_allowed(websocket.headers.get("origin", ""), s.allowed_origins):
            await websocket.close(code=S_ORIGIN, reason="origin_not_allowed")
            return
        if not s.internal_api_token:
            await websocket.close(code=S_CONF, reason="not_configured")
            return
        ticket = websocket.query_params.get("ticket", "")
        if not (10 <= len(ticket) <= 4000) or not app.state.used_tickets.claim(ticket):
            await websocket.close(code=S_TICKET, reason="bad_ticket")
            return
        client = make_client()
        try:
            claims = await resolve_supervise_ticket(client, s.api_internal_url, s.internal_api_token, ticket)
        finally:
            await client.aclose()
        if not claims:
            await websocket.close(code=S_TICKET, reason="bad_ticket")
            return
        try:
            session = telephony_router.manager().sessions.get(claims["call_id"])
        except Exception:  # noqa: BLE001 - telephony not started
            session = None
        if session is None or session.ended.is_set():
            await websocket.close(code=CLOSE_NOT_LIVE, reason="call_not_live")
            return
        try:
            await run_supervisor(websocket, session, claims)
        except WebSocketDisconnect:
            pass
        with contextlib.suppress(RuntimeError):
            await websocket.close()

    return app


app = create_app()
