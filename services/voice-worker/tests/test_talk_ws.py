"""The /ws/talk entry point, the browser wire format, and key leasing from the API."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pipecat.frames.frames import (
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    OutputTransportMessageUrgentFrame,
)
from starlette.websockets import WebSocketDisconnect

from voice_worker.config import Settings
from voice_worker.engine.conversation import ConversationEngine
from voice_worker.errors import AllProvidersFailed, ProviderError
from voice_worker.keys import ApiKeySource, CallResult, KeyedCaller
from voice_worker.main import CLOSE_BAD_ORIGIN, CLOSE_BAD_TICKET, CLOSE_NOT_CONFIGURED, create_app
from voice_worker.pipecat_app import BrowserSerializer

ORIGIN = "http://localhost:3000"
TICKET = "t" * 40
AGENT = {
    "org_id": "11111111-1111-1111-1111-111111111111",
    "agent_id": "a1",
    "agent_name": "Sara",
    "version": 3,
}


def api_transport(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        calls.append((request.url.path, request.headers.get("x-internal-token"), body))
        if request.url.path == "/internal/voice/resolve":
            if body["ticket"] != TICKET:
                return httpx.Response(401, json={"detail": "bad_ticket"})
            return httpx.Response(200, json=dict(AGENT))
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def build(token: str = "secret", calls: list | None = None):
    calls = calls if calls is not None else []
    started: list = []

    async def runner(ws, engine_factory, max_minutes):
        class IO:
            async def play(self, pcm): ...
            async def flush(self): ...
            async def event(self, data): ...
            async def hang_up(self): ...

        engine = engine_factory(IO())
        started.append((engine, max_minutes))
        await ws.send_text(json.dumps({"type": "ready", "agent": engine.agent["agent_name"]}))
        await ws.close()

    settings = Settings(
        api_internal_url="http://api:8000",
        internal_api_token=token,
        allowed_origins=[ORIGIN],
        max_session_minutes=5,
    )
    app = create_app(
        settings_factory=lambda: settings,
        runner=runner,
        http_client_factory=lambda: httpx.AsyncClient(transport=api_transport(calls)),
    )
    return TestClient(app), started, calls


def close_code(client, url, origin=ORIGIN) -> int:
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(url, headers={"origin": origin}) as ws,
    ):
        ws.receive_text()
    return exc.value.code


def test_health_reports_talk_configuration():
    client, _, _ = build(token="")
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["talk_configured"] is False
    assert set(body["adapters"]) == {"realtime", "llm", "stt", "tts"}


def test_rejects_unknown_origin():
    client, started, calls = build()
    assert close_code(client, f"/ws/talk?ticket={TICKET}", origin="https://evil.example") == CLOSE_BAD_ORIGIN
    assert close_code(client, f"/ws/talk?ticket={TICKET}", origin="") == CLOSE_BAD_ORIGIN
    assert started == [] and calls == []


def test_not_configured_without_internal_token():
    client, started, _ = build(token="")
    assert close_code(client, f"/ws/talk?ticket={TICKET}") == CLOSE_NOT_CONFIGURED
    assert started == []


def test_rejects_bad_or_missing_ticket():
    client, started, calls = build()
    assert close_code(client, "/ws/talk") == CLOSE_BAD_TICKET
    assert close_code(client, "/ws/talk?ticket=" + "x" * 40) == CLOSE_BAD_TICKET
    assert started == []
    assert calls[-1][0] == "/internal/voice/resolve" and calls[-1][1] == "secret"


def test_valid_ticket_starts_a_session_once():
    client, started, calls = build()
    with client.websocket_connect(f"/ws/talk?ticket={TICKET}", headers={"origin": ORIGIN}) as ws:
        assert json.loads(ws.receive_text()) == {"type": "ready", "agent": "Sara"}
    engine, minutes = started[0]
    assert isinstance(engine, ConversationEngine) and minutes == 5
    assert engine.playback_events is True
    assert engine.max_seconds == 300
    # A ticket can open one session only (stops replay of a leaked link).
    assert close_code(client, f"/ws/talk?ticket={TICKET}") == CLOSE_BAD_TICKET
    assert len(started) == 1


# ---------------------------------------------------------------- browser wire format
def test_browser_message_format():
    s = BrowserSerializer()

    async def go():
        pcm = b"\x01\x02" * 160
        out = await s.serialize(OutputAudioRawFrame(audio=pcm, sample_rate=24000, num_channels=1))
        assert out == pcm  # binary = raw 24 kHz PCM16
        assert json.loads(await s.serialize(InterruptionFrame())) == {"type": "interrupt"}
        ev = {"type": "transcript", "role": "assistant", "text": "أهلاً"}
        text = await s.serialize(OutputTransportMessageUrgentFrame(message=ev))
        assert json.loads(text) == ev and "أهلاً" in text  # Arabic kept readable

        frame = await s.deserialize(b"\x05\x00" * 320 + b"\x09")  # odd byte dropped
        assert isinstance(frame, InputAudioRawFrame)
        assert frame.sample_rate == 16000 and len(frame.audio) == 640
        assert await s.deserialize(b"") is None
        msg = await s.deserialize(json.dumps({"type": "text", "text": "مرحبا"}))
        assert isinstance(msg, InputTransportMessageFrame) and msg.message["text"] == "مرحبا"
        assert await s.deserialize("not json") is None
        assert await s.deserialize("[1,2]") is None
        assert await s.deserialize(json.dumps({"type": "text", "text": "x" * 9000})) is None  # too large

    asyncio.run(go())


# ---------------------------------------------------------------- key leasing through the API
def test_api_key_source_rotates_and_reports():
    seen: list = []
    keys = [
        {"provider": "gemini", "key_id": "k1", "api_key": "A", "config": {}},
        {"provider": "groq", "key_id": "k2", "api_key": "B", "config": {"model": "m"}},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((request.url.path, body))
        assert request.headers["x-internal-token"] == "secret"
        if request.url.path == "/internal/keys/lease":
            left = [k for k in keys if k["key_id"] not in body["exclude"]]
            return httpx.Response(200, json=left[0]) if left else httpx.Response(404)
        return httpx.Response(200, json={"ok": True})

    async def go():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        caller = KeyedCaller(ApiKeySource("org-1", "http://api:8000/", "secret", client), timeout=1)

        async def call(provider, key, config):
            if key == "A":
                raise ProviderError("rate_limit", "429", status=429, retry_after=30)
            return CallResult(value=f"{provider}:{config['model']}", units=12, unit_type="tokens")

        res = await caller.arun("llm", call, operation="llm_stream")
        assert res.value == "groq:m" and res.provider == "groq"
        assert res.attempts == [{"provider": "gemini", "key_id": "k1", "error": "rate_limit"}]
        reports = [b for p, b in seen if p == "/internal/keys/report"]
        assert reports[0]["ok"] is False and reports[0]["error_kind"] == "rate_limit"
        assert reports[0]["retry_after"] == 30
        assert reports[1]["ok"] is True and reports[1]["units"] == 12 and reports[1]["org_id"] == "org-1"

        async def bad(provider, key, config):
            raise ProviderError("bad_request", "400", status=400)

        with pytest.raises(ProviderError):  # a bad request is not retried on other keys
            await caller.arun("llm", bad)

        async def always_down(provider, key, config):
            raise ProviderError("server", "503", status=503)

        with pytest.raises(AllProvidersFailed) as exc:
            await caller.arun("llm", always_down)
        assert [a["key_id"] for a in exc.value.attempts] == ["k1", "k2"]
        await client.aclose()

    asyncio.run(go())


def test_slow_provider_times_out_and_rotates():
    from voice_worker.keys import MemoryKeySource

    async def go():
        source = MemoryKeySource({"tts": [("cartesia", "k1", "A"), ("azure", "k2", "B")]})
        caller = KeyedCaller(source, timeout=0.05)

        async def call(provider, key, config):
            if key == "A":
                await asyncio.sleep(1)
            return CallResult(value="ok")

        res = await caller.arun("tts", call)
        assert res.provider == "azure" and res.attempts[0]["error"] == "timeout"

    asyncio.run(go())
