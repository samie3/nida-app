"""Phase 3.4 live supervision (listen / whisper / take over) and the Phase 3 call tools. No audio device."""

import asyncio
import json
import struct

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from voice_worker.agent_tools import CallTools
from voice_worker.config import Settings
from voice_worker.main import create_app
from voice_worker.telephony import router as trouter
from voice_worker.telephony.audio import FRAME_BYTES, mix
from voice_worker.telephony.session import CallSession

ORIGIN = "http://localhost:3000"


def frame(v: int) -> bytes:
    return struct.pack("<h", v) * (FRAME_BYTES // 2)


class Link:
    def __init__(self):
        self.closed = False
        self.sent: list[bytes] = []

    async def send_audio(self, f: bytes) -> None:
        self.sent.append(f)

    async def close(self) -> None:
        self.closed = True


def test_mix_clips():
    assert mix(frame(1000), frame(2000)) == frame(3000)
    assert mix(frame(30000), frame(30000)) == frame(32767)
    assert mix(frame(-30000), frame(-30000)) == frame(-32768)


def test_session_listen_takeover_whisper():
    async def run():
        link = Link()
        s = CallSession("c1", {"org_id": "o"}, link, frame_seconds=0.002, record=False)
        s.start()
        q = s.add_monitor()
        await s.on_audio(frame(100))  # customer
        await s.play(frame(200))  # AI
        heard = await asyncio.wait_for(q.get(), 1)
        while heard != frame(300):  # first tick may be silence
            heard = await asyncio.wait_for(q.get(), 1)
        # whisper reaches the agent handler only
        got = []
        s.on_whisper(got.append)
        await s.whisper("اعرض خصم ١٠٪", "boss@x.sa")
        assert got == ["اعرض خصم ١٠٪"] and s.transcript[-1]["role"] == "supervisor"
        # take over: AI audio is muted, the supervisor's voice goes out, the AI cannot hang up
        await s.take_over("boss@x.sa")
        before = len(link.sent)
        await s.play(frame(7))
        await s.inject(frame(9))
        await asyncio.sleep(0.05)
        out = link.sent[before:]
        assert frame(9) in out and frame(7) not in out
        await s.hangup("ai", "completed")
        assert not s.ended.is_set()
        await s.release()
        assert s.takeover is False
        s.remove_monitor(q)
        await s.hangup("supervisor", "done")
        assert s.ended.is_set() and link.closed

    asyncio.run(run())


class FakeManager:
    def __init__(self, sessions):
        self.sessions = sessions


def _client(resolve: dict | None, token="tok"):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/supervise/resolve" and resolve is not None:
            return httpx.Response(200, json=resolve)
        return httpx.Response(401, json={"detail": "bad_ticket"})

    settings = Settings(
        api_internal_url="http://api:8000", internal_api_token=token, allowed_origins=[ORIGIN]
    )
    app = create_app(
        settings_factory=lambda: settings,
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    return TestClient(app)


def _close_code(client, url) -> int:
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(url, headers={"origin": ORIGIN}) as ws,
    ):
        ws.receive_text()
    return exc.value.code


def test_supervise_ws_rejects():
    s = CallSession("call-1", {}, Link(), record=False)
    trouter.set_manager(FakeManager({"call-1": s}))
    try:
        assert _close_code(_client(None), "/ws/supervise?ticket=" + "x" * 20) == 4401
        assert (
            _close_code(_client({"call_id": "nope", "mode": "listen"}), "/ws/supervise?ticket=" + "y" * 20)
            == 4404
        )
        c = _client({"call_id": "call-1", "mode": "listen"})
        with (
            pytest.raises(WebSocketDisconnect) as exc,
            c.websocket_connect("/ws/supervise?ticket=" + "z" * 20, headers={"origin": "http://evil"}) as ws,
        ):
            ws.receive_text()
        assert exc.value.code == 4403
    finally:
        trouter.set_manager(None)


def test_supervise_ws_whisper_takeover_and_handback():
    s = CallSession("call-2", {}, Link(), record=False)
    trouter.set_manager(FakeManager({"call-2": s}))
    try:
        c = _client({"call_id": "call-2", "mode": "takeover", "email": "boss@x.sa"})
        with c.websocket_connect("/ws/supervise?ticket=" + "t" * 20, headers={"origin": ORIGIN}) as ws:
            ready = json.loads(ws.receive_text())
            assert ready == {"type": "ready", "mode": "takeover", "call_id": "call-2"}
            ws.send_text(json.dumps({"type": "whisper", "text": "اسأله عن الميزانية"}))
            ws.send_text(json.dumps({"type": "takeover"}))
            msgs = [json.loads(ws.receive_text()) for _ in range(3)]
            kinds = [m["type"] for m in msgs]
            assert "takeover" in kinds and "transcript" in kinds
            assert s.takeover and s.whispers == ["اسأله عن الميزانية"]
            ws.send_bytes(frame(5))
        # leaving hands the call back to the AI
        for _ in range(100):
            if not s.takeover:
                break
            import time

            time.sleep(0.02)
        assert s.takeover is False
        # the same ticket cannot be used twice
        assert _close_code(c, "/ws/supervise?ticket=" + "t" * 20) == 4401
    finally:
        trouter.set_manager(None)


def test_listen_ticket_cannot_take_over():
    s = CallSession("call-3", {}, Link(), record=False)
    trouter.set_manager(FakeManager({"call-3": s}))
    try:
        c = _client({"call_id": "call-3", "mode": "listen"})
        with c.websocket_connect("/ws/supervise?ticket=" + "l" * 20, headers={"origin": ORIGIN}) as ws:
            ws.receive_text()
            ws.send_text(json.dumps({"type": "takeover"}))
            assert json.loads(ws.receive_text()) == {"type": "error", "error": "not_allowed"}
            assert s.takeover is False
    finally:
        trouter.set_manager(None)


def test_call_tools_post_with_call_id():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content), request.headers["x-internal-token"]))
        return httpx.Response(200, json={"ok": True})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            tools = CallTools(client, "http://api:8000", "tok", "call-9")
            assert await tools.run("book_meeting", {"start": "2026-12-14T10:00:00+03:00"}) == {"ok": True}
            assert await tools.run("send_whatsapp", {"text": "الموقع"}) == {"ok": True}
            assert await tools.run("find_free_slots", {}) == {"ok": True}
            assert (await tools.run("rm_rf", {}))["error"] == "unknown_tool"

    asyncio.run(run())
    assert [p for p, _, _ in seen] == [
        "/internal/agent-tools/book-meeting",
        "/internal/agent-tools/send-whatsapp",
        "/internal/agent-tools/free-slots",
    ]
    assert all(b["call_id"] == "call-9" and t == "tok" for _, b, t in seen)
