"""Phase 4 in the engine layer: first-reply latency meter (1.15), dialect mirror voice switch (1.7),
per-call cost tagging (9.5) and the smart API helpers for phone calls."""

import asyncio
import json

import httpx
from fakes import FakeProviders, agent, make_engine, speak, wait_for

from voice_worker import smart_api
from voice_worker.engine import dialect
from voice_worker.engine.turns import State
from voice_worker.keys import ApiKeySource, CallResult, Lease


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


def test_latency_meter_measures_each_reply_after_the_caller_stops():
    async def scenario():
        fake = FakeProviders(reply="تمام.", tts_delay=0.05)  # ~50 ms before the first audio chunk
        engine, io, _ = make_engine(agent(), fake)
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        assert engine.first_greeting_ms is not None  # outbound greeting timed from the start
        for _ in range(2):
            await speak(engine)
            await wait_for(
                lambda: len(io.of("latency")) >= len(engine.reply_latencies_ms) and io.said()[-1] == "تمام."
            )
            await wait_for(lambda: engine.turns.state == State.LISTENING)
        await wait_for(lambda: len(engine.reply_latencies_ms) == 2)
        assert all(40 <= ms < 2000 for ms in engine.reply_latencies_ms)
        m = engine.metrics()
        assert m["mode"] == "pipeline" and m["provider"] == "cartesia" and len(m["latencies_ms"]) == 2
        assert io.of("latency")[-1]["ms"] == engine.reply_latencies_ms[-1]
        await engine.hang_up()

    run(scenario())


def test_waiting_for_hello_times_the_greeting_from_the_callers_hello():
    async def scenario():
        engine, io, _ = make_engine(agent(wait_for_callee=True), FakeProviders())
        engine.turns.cfg.callee_greet_after_s = 0
        await engine.start()
        await asyncio.sleep(0.15)
        await speak(engine)  # "ألو؟"
        await wait_for(lambda: engine.first_greeting_ms is not None)
        assert engine.first_greeting_ms < 1000 and engine.reply_latencies_ms == []
        await engine.hang_up()

    run(scenario())


def test_dialect_mirror_switches_to_the_dialect_voice():
    async def scenario():
        cfg = agent(dialect_mirror=True)
        cfg["dialect_voices"] = {"egyptian": {"provider": "azure", "voice": "ar-EG-SalmaNeural"}}
        fake = FakeProviders(transcript="ازيك، انا عايز اعرف السعر دلوقتي", reply="أكيد.")
        engine, io, _ = make_engine(cfg, fake)
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        await speak(engine)
        await wait_for(lambda: io.of("dialect"))
        assert engine.dialect == "egyptian"
        assert engine.tts_chain[0] == ("azure", "ar-EG-SalmaNeural")
        await wait_for(lambda: io.said()[-1] == "أكيد.")
        assert [c for c in fake.calls if c[0] == "tts"][-1][1] == "azure"  # the reply used the new voice
        assert engine.metrics()["dialect"] == "egyptian"
        await engine.hang_up()

    run(scenario())


def test_dialect_mirror_off_keeps_the_voice():
    async def scenario():
        cfg = agent(dialect_mirror=False)
        cfg["dialect_voices"] = {"egyptian": {"provider": "azure", "voice": "ar-EG-SalmaNeural"}}
        engine, io, _ = make_engine(cfg, FakeProviders(transcript="ازيك، انا عايز اعرف السعر دلوقتي"))
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        await speak(engine)
        await wait_for(lambda: len(io.said()) == 2)
        assert engine.dialect is None and engine.tts_chain[0][0] == "cartesia" and not io.of("dialect")
        await engine.hang_up()

    run(scenario())


def test_dialect_cues_match_the_api_copy():
    import pathlib

    api_copy = pathlib.Path(__file__).parents[2] / "api" / "app" / "smart" / "dialect.py"
    if api_copy.exists():  # the monorepo: both copies must carry the same cue list
        ns: dict = {}
        exec(compile(api_copy.read_text(), str(api_copy), "exec"), ns)  # noqa: S102 - our own source file
        assert ns["CUES"] == dialect.CUES
    assert dialect.detect("شو بدك هلق") == "levantine"


def test_key_reports_carry_the_call_id_for_the_cost_meter():
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    async def scenario():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        src = ApiKeySource("org-1", "http://api", "tok", client=client, call_id="call-9")
        await src.report(
            Lease("gemini", "k1", "secret", {}),
            "llm",
            "llm_stream",
            True,
            None,
            CallResult(units=10, unit_type="tokens", cost_usd=0.002),
            120,
        )
        plain = ApiKeySource("org-1", "http://api", "tok", client=client)
        await plain.report(Lease("gemini", "k1", "secret", {}), "llm", "x", True, None, None, 5)
        await client.aclose()

    run(scenario())
    assert sent[0]["call_id"] == "call-9" and sent[0]["cost_usd"] == 0.002
    assert "call_id" not in sent[1]


def test_smart_api_helpers():
    seen: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        assert request.headers["X-Internal-Token"] == "tok"
        if request.url.path.endswith("/agent"):
            if "missing" in request.url.path:
                return httpx.Response(404, json={"detail": "no_agent"})
            return httpx.Response(200, json={"system_prompt": "hi", "dialect_voices": {}})
        if request.url.path.endswith("/shadow"):
            return httpx.Response(200, json={"ok": True, "suggestion": "قل له الباقة الأصغر"})
        return httpx.Response(200, json={"ok": True, "p50_ms": 700, "p95_ms": 900})

    t = httpx.MockTransport(handler)

    async def scenario():
        assert (await smart_api.smart_agent("http://api", "tok", "c1", transport=t))["system_prompt"] == "hi"
        assert await smart_api.smart_agent("http://api", "tok", "missing", transport=t) is None
        ok = await smart_api.report_metrics(
            "http://api",
            "tok",
            "c1",
            {"latencies_ms": [700, 900], "first_greeting_ms": 300, "dialect": None},
            transport=t,
        )
        assert ok
        draft = await smart_api.shadow_draft("http://api", "tok", "c1", "غالي", [], transport=t)
        assert draft == "قل له الباقة الأصغر"

    run(scenario())
    metrics_call = next(s for s in seen if s[1].endswith("/metrics"))
    assert metrics_call[2] == {"latencies_ms": [700, 900], "first_greeting_ms": 300}
