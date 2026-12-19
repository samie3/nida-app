"""End-to-end through the real Pipecat pipeline (WebSocket transport + Silero VAD + our engine).

Providers are fakes, so no network is used; everything else is the production code path.
"""

import json

from fakes import FakeProviders, agent, default_keys
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient

from voice_worker.engine.conversation import ConversationEngine
from voice_worker.keys import KeyedCaller, MemoryKeySource
from voice_worker.pipecat_app import run_browser_session


def make_app(fake: FakeProviders) -> FastAPI:
    app = FastAPI()

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()

        def factory(io):
            return ConversationEngine(
                agent(),
                KeyedCaller(MemoryKeySource(default_keys()), timeout=2),
                io,
                providers=fake.providers(),
                playback_events=True,
            )

        await run_browser_session(websocket, factory, max_minutes=1)

    return app


def test_browser_session_through_pipecat():
    fake = FakeProviders(reply="أكيد، السعر مية ريال.")
    client = TestClient(make_app(fake))
    events: list[dict] = []
    audio_bytes = 0

    def pump(until, limit=400):
        nonlocal audio_bytes
        for _ in range(limit):
            msg = ws.receive()
            if msg.get("bytes"):
                audio_bytes += len(msg["bytes"])
            elif msg.get("text"):
                events.append(json.loads(msg["text"]))
                if until(events[-1]):
                    return
        raise AssertionError(f"not reached; events={events}")

    with client.websocket_connect("/ws") as ws:
        pump(lambda e: e.get("type") == "transcript" and e.get("role") == "assistant")  # greeting
        assert events[0]["type"] == "ready" and events[0]["agent"] == "Sara"
        # Playback ends (Pipecat reports BotStoppedSpeaking upstream) -> the AI listens.
        pump(lambda e: e == {"type": "state", "state": "listening"})
        ws.send_text(json.dumps({"type": "text", "text": "كم السعر؟"}))
        pump(lambda e: e.get("type") == "transcript" and e.get("text") == "أكيد، السعر مية ريال.")
        assert audio_bytes > 0  # 24 kHz PCM reached the browser as binary frames
        assert {"type": "transcript", "role": "user", "text": "كم السعر؟"} in events
        ws.send_text(json.dumps({"type": "hangup"}))
        pump(lambda e: e.get("type") == "ended")
    assert events[-1] == {"type": "ended", "reason": "user"}
