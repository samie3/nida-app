"""The AI agent on phone calls, end to end on the fake phone line with fake AI providers.

dialer request -> fake line rings -> customer answers -> the agent waits for "ألو" -> greets ->
customer asks -> STT -> LLM -> TTS -> 8 kHz audio on the line -> barge-in -> the AI says goodbye and
hangs up by itself -> recording + transcript (customer / agent) go to the API.
"""

import asyncio
import io
import struct
import uuid
import wave

from fakes import FakeProviders, FakeRealtime, agent, default_keys

from voice_worker.engine import phone
from voice_worker.engine.phone import EnergyVAD, PhoneDeps, phone_agent, run_agent_call
from voice_worker.keys import KeyedCaller, MemoryKeySource
from voice_worker.providers.realtime import RTEvent
from voice_worker.telephony import handlers
from voice_worker.telephony.audio import FRAME_BYTES, SILENCE_FRAME
from voice_worker.telephony.config import TelephonySettings
from voice_worker.telephony.manager import CallManager
from voice_worker.telephony.transport import FakeTransport

ORG = "22222222-2222-2222-2222-222222222222"
LOUD = struct.pack("<h", 3000) * (FRAME_BYTES // 2)


class FakeApi:
    def __init__(self, agent_cfg: dict | None, direction: str = "out"):
        self.agent_cfg = agent_cfg
        self.direction = direction
        self.events: list[tuple[str, str, dict]] = []
        self.recordings: dict[str, bytes] = {}

    async def context(self, call_id):
        return {
            "allowed": True,
            "call_id": call_id,
            "org_id": ORG,
            "direction": self.direction,
            "wait_for_greeting": self.direction == "out",
            "agent": self.agent_cfg,
        }

    async def event(self, call_id, status, **fields):
        self.events.append((call_id, status, fields))
        return {"ok": True}

    async def upload_recording(self, call_id, wav):
        self.recordings[call_id] = wav
        return {"ok": True}

    async def inbound(self, box, device, from_number):
        call_id = str(uuid.uuid4())
        ctx = await self.context(call_id)
        return {"action": "answer", "call_id": call_id, "context": ctx}

    async def close(self):
        pass

    def statuses(self, call_id):
        return [s for c, s, _ in self.events if c == call_id]

    def final(self, call_id) -> dict:
        return [f for c, s, f in self.events if c == call_id and s == "completed"][0]


async def until(cond, timeout=5.0):
    end = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.005)


class FakeSmart:
    """The Phase 4 API calls (smart agent, latency report, shadow draft) without a network."""

    def __init__(
        self, agent_cfg: dict | None = None, fail: bool = False, suggestion: str = "اقترح موعداً بكرة."
    ):
        self.agent_cfg, self.fail, self.suggestion = agent_cfg, fail, suggestion
        self.asked: list[str] = []
        self.reported: list[tuple[str, dict]] = []
        self.shadows: list[tuple[str, str, list]] = []

    async def agent(self, call_id):
        self.asked.append(call_id)
        if self.fail:
            raise RuntimeError("api down")
        return self.agent_cfg

    async def metrics(self, call_id, metrics):
        self.reported.append((call_id, metrics))
        return True

    async def shadow(self, call_id, customer_text, history):
        self.shadows.append((call_id, customer_text, history))
        return self.suggestion


def setup(
    fake: FakeProviders,
    agent_cfg: dict | None,
    direction="out",
    frame_seconds=0.002,
    smart: FakeSmart | None = None,
    keys_seen: list | None = None,
):
    s = TelephonySettings()
    s.handler, s.internal_api_token = "agent-test", "tok"
    api = FakeApi(agent_cfg, direction)
    transport = FakeTransport()
    m = CallManager(
        s, transport, api, frame_seconds=frame_seconds, poll_seconds=0.01, cause_wait_seconds=0.05
    )

    def keys_factory(org_id, agent_id, call_id=""):
        if keys_seen is not None:
            keys_seen.append((org_id, agent_id, call_id))
        return KeyedCaller(MemoryKeySource(default_keys()), timeout=2), None, _noop

    deps = PhoneDeps(
        keys_factory=keys_factory,
        smart=smart if smart is not None else FakeSmart(None),
        providers=fake.providers(),
        vad_factory=lambda: EnergyVAD(start_frames=2, stop_frames=6),
        tick_seconds=0.02,
    )

    async def handler(session):
        await run_agent_call(session, deps)

    handlers.register_handler("agent-test", handler)
    m.deps = deps
    return m, transport, api


async def _noop():
    return None


async def say(session, loud_frames=20, quiet_frames=10, pause=0.002):
    """The customer speaks (loud frames), then is quiet long enough for the VAD to stop."""
    for _ in range(loud_frames):
        await session.on_audio(LOUD)
        await asyncio.sleep(pause)
    for _ in range(quiet_frames):
        await session.on_audio(SILENCE_FRAME)
        await asyncio.sleep(pause)


def voiced(frames: list[bytes]) -> int:
    return sum(1 for f in frames if f != SILENCE_FRAME)


async def dial(m, t, api):
    await t.start(m.attach)
    call_id = str(uuid.uuid4())
    await m.outbound(
        {"call_id": call_id, "org_id": ORG, "to": "+966501234567", "line": {"device": "quectel0"}}
    )
    await until(lambda: "ringing" in api.statuses(call_id))
    session, link = await t.answer(call_id)
    assert session is not None
    return call_id, session, link


def run(coro):
    asyncio.run(asyncio.wait_for(coro, 20))


def test_phone_agent_settings_follow_direction_and_limit():
    a = agent(wait_for_callee=False)
    assert phone_agent(a, {"direction": "out", "wait_for_greeting": True}, 600)["behaviour"][
        "wait_for_callee"
    ]
    assert not phone_agent(a, {"direction": "in"}, 600)["behaviour"]["wait_for_callee"]
    a["max_session_seconds"] = 5000
    assert phone_agent(a, {"direction": "out"}, 600)["max_session_seconds"] == 600


def test_outbound_call_waits_greets_answers_and_hangs_up_itself():
    async def scenario():
        fake = FakeProviders(reply="السعر مية ريال. مع السلامة. [END_CALL]")
        m, t, api = setup(fake, agent(wait_for_callee=True))
        call_id, session, link = await dial(m, t, api)
        await until(lambda: "in_progress" in api.statuses(call_id))

        # wait-for-caller: the AI stays silent after the pickup
        for _ in range(15):
            await session.on_audio(SILENCE_FRAME)
            await asyncio.sleep(0.004)
        assert voiced(link.sent) == 0 and session.transcript == []

        await say(session)  # "ألو؟"
        await until(lambda: any(t["role"] == "agent" for t in session.transcript))
        assert session.transcript[0] == {"role": "agent", "text": "السلام عليكم، معك سارة."}
        await until(lambda: voiced(link.sent) > 0)  # the greeting is heard on the line (8 kHz frames)
        assert all(len(f) == FRAME_BYTES for f in link.sent)
        assert not [c for c in fake.calls if c[0] in ("stt", "llm")]  # "ألو" is not sent to the AI
        await until(lambda: not session.playing)

        await say(session)  # "كم السعر؟"
        await until(lambda: "completed" in api.statuses(call_id))
        final = api.final(call_id)
        assert final["hangup_by"] == "ai" and final["end_reason"] == "completed"
        roles = [(x["role"], x["text"]) for x in final["transcript"]]
        assert ("customer", "كم السعر؟") in roles
        assert ("agent", "السعر مية ريال. مع السلامة.") in roles
        assert [c[0] for c in fake.calls].count("stt") == 1
        with wave.open(io.BytesIO(api.recordings[call_id])) as w:
            assert w.getnchannels() == 1 and w.getframerate() == 8000  # one mixed track by default
        assert call_id not in m.sessions
        await m.close()

    run(scenario())


def test_barge_in_stops_the_ai_at_once():
    async def scenario():
        # a long greeting (4 s of audio) so the customer can talk over it
        fake = FakeProviders(tts_chunks=200)
        m, t, api = setup(fake, agent(wait_for_callee=False), direction="out", frame_seconds=0.005)
        call_id, session, link = await dial(m, t, api)
        await say(session, quiet_frames=8)  # "ألو؟" -> the AI starts its long greeting
        await until(lambda: session.playing)
        await asyncio.sleep(0.05)
        queued_before = len(session._out)
        assert queued_before > 50
        await say(session, loud_frames=4, quiet_frames=0)  # the customer interrupts
        await until(lambda: len(session._out) < 5)
        sent = len(link.sent)
        await asyncio.sleep(0.1)
        assert voiced(link.sent[sent:]) <= 5  # nothing more of the greeting reaches the customer
        assert any(e.get("type") == "interrupted" for e in session.events), session.events
        await session.remote_hangup()
        await until(lambda: "completed" in api.statuses(call_id))
        assert api.final(call_id)["hangup_by"] == "customer"
        await m.close()

    run(scenario())


def test_inbound_call_is_greeted_at_once():
    async def scenario():
        fake = FakeProviders()
        m, t, api = setup(fake, agent(wait_for_callee=True), direction="in")
        await t.start(m.attach)
        res = await m.inbound("main", "quectel0", "+966501234567")
        assert res["action"] == "answer"
        session, link = await t.answer(res["call_id"])
        await until(lambda: voiced(link.sent) > 0)
        assert session.transcript[0]["role"] == "agent"
        await session.remote_hangup()
        await until(lambda: "completed" in api.statuses(res["call_id"]))
        await m.close()

    run(scenario())


def test_silent_customer_gets_a_polite_goodbye_and_the_ai_hangs_up():
    async def scenario():
        fake = FakeProviders()
        m, t, api = setup(fake, agent(wait_for_callee=False, silence_timeout_s=0.2, max_silence_prompts=0))
        call_id, session, link = await dial(m, t, api)
        await until(lambda: "completed" in api.statuses(call_id), timeout=8)
        final = api.final(call_id)
        assert final["hangup_by"] == "ai"
        said = [x["text"] for x in final["transcript"] if x["role"] == "agent"]
        assert said[0] == "السلام عليكم، معك سارة." and len(said) == 2  # greeting, then goodbye
        await m.close()

    run(scenario())


def test_call_without_an_agent_ends_cleanly():
    async def scenario():
        m, t, api = setup(FakeProviders(), None)
        call_id, session, link = await dial(m, t, api)
        await until(lambda: "completed" in api.statuses(call_id))
        assert api.final(call_id)["end_reason"] == "no_agent"
        await m.close()

    run(scenario())


def test_install_registers_the_agent_for_auto():
    previous = handlers._handlers.pop("agent", None)
    try:
        phone.install()
        assert handlers.resolve("auto") == ("agent", phone.agent_handler)
    finally:
        handlers.unregister_handler("agent")
        if previous:
            handlers.register_handler("agent", previous)


def test_silero_vad_runs_on_8khz_phone_audio():
    async def scenario():
        vad = phone.default_vad()
        assert isinstance(vad, phone.SileroVAD)
        for _ in range(50):
            assert await vad.feed(SILENCE_FRAME) is None  # silence never starts a turn
        assert vad.analyzer.sample_rate == 8000

    run(scenario())


class ToolRealtime(FakeRealtime):
    """Live voice that, after its greeting, asks to book a meeting (as Gemini Live would)."""

    def __init__(self):
        super().__init__()
        self.tool_results: list[tuple[str, dict]] = []

    async def send_text(self, text):
        await super().send_text(text)
        await self.queue.put(
            RTEvent(
                "tool_call", call_id="t1", name="book_meeting", args={"start": "2026-12-14T10:00:00+03:00"}
            )
        )

    async def send_tool_result(self, call_id, name, result):
        self.tool_results.append((name, result))


class RecordingTools:
    names = {"book_meeting", "find_free_slots", "send_whatsapp"}
    specs: list = []

    def __init__(self, call_id):
        self.call_id = call_id
        self.calls: list[tuple[str, dict]] = []

    async def run(self, name, args):
        self.calls.append((name, args))
        return {"ok": True, "meeting_id": "m-1"}


def test_the_ai_can_book_a_meeting_during_a_real_phone_call():
    """Phase 3 call tools are wired into the phone handler: the tool gets this call's id."""

    async def scenario():
        rt = ToolRealtime()
        fake = FakeProviders(realtime_fail=False, realtime_session=rt)
        cfg = agent(wait_for_callee=False)
        cfg["voice"]["mode"] = "realtime"
        m, t, api = setup(fake, cfg, direction="in")
        made: list[RecordingTools] = []
        closed: list[bool] = []

        async def close():
            closed.append(True)

        def factory(call_id):
            made.append(RecordingTools(call_id))
            return made[-1], close

        keys_seen: list = []
        smart = FakeSmart(cfg)  # Phase 4: the smart agent, cost tagging and latency work with the tools

        def keys_factory(org_id, agent_id, call_id):
            keys_seen.append(call_id)
            return KeyedCaller(MemoryKeySource(default_keys()), timeout=2), None, _noop

        deps = PhoneDeps(
            keys_factory=keys_factory,
            smart=smart,
            providers=fake.providers(),
            vad_factory=lambda: EnergyVAD(start_frames=2, stop_frames=6),
            tick_seconds=0.02,
            tools_factory=factory,
        )

        async def handler(session):
            await run_agent_call(session, deps)

        handlers.register_handler("agent-test", handler)
        await t.start(m.attach)
        res = await m.inbound("main", "quectel0", "+966501234567")
        session, _link = await t.answer(res["call_id"])
        await until(lambda: rt.tool_results)
        assert made[0].call_id == res["call_id"]
        assert made[0].calls == [("book_meeting", {"start": "2026-12-14T10:00:00+03:00"})]
        assert rt.tool_results == [("book_meeting", {"ok": True, "meeting_id": "m-1"})]
        assert {"type": "tool", "name": "book_meeting", "ok": True} in session.events
        await session.remote_hangup()
        await until(lambda: "completed" in api.statuses(res["call_id"]))
        await until(lambda: closed == [True])
        assert keys_seen == [res["call_id"]] and smart.asked == [res["call_id"]]
        assert [r[0] for r in smart.reported] == [res["call_id"]]
        await m.close()

    run(scenario())


# ---------------------------------------------------------------------- Phase 4 smart upgrades
def test_smart_agent_is_used_and_latency_is_reported_at_the_end():
    async def scenario():
        fake = FakeProviders(reply="أكيد. مع السلامة. [END_CALL]")
        upgraded = agent(wait_for_callee=False)
        upgraded["greeting"] = "هلا، معك سارة من النسخة الذكية."
        upgraded["shadow"] = False
        smart = FakeSmart(upgraded)
        seen: list = []
        m, t, api = setup(fake, agent(wait_for_callee=False), smart=smart, keys_seen=seen)
        call_id, session, link = await dial(m, t, api)
        await until(lambda: any(x["role"] == "agent" for x in session.transcript))
        assert session.transcript[0]["text"] == "هلا، معك سارة من النسخة الذكية."
        assert smart.asked == [call_id]
        assert seen == [(ORG, "agent", call_id)]  # every provider call is tagged with the call (cost meter)
        await until(lambda: not session.playing)
        await say(session)
        await until(lambda: "completed" in api.statuses(call_id))
        assert len(smart.reported) == 1
        rid, metrics = smart.reported[0]
        assert rid == call_id and metrics["mode"] == "pipeline" and metrics["first_greeting_ms"] is not None
        assert len(metrics["latencies_ms"]) == 1 and metrics["latencies_ms"][0] >= 0
        await m.close()

    run(scenario())


def test_context_agent_is_used_when_the_smart_api_fails():
    async def scenario():
        smart = FakeSmart(fail=True)
        m, t, api = setup(FakeProviders(), agent(wait_for_callee=False), smart=smart)
        call_id, session, link = await dial(m, t, api)
        await until(lambda: any(x["role"] == "agent" for x in session.transcript))
        assert session.transcript[0]["text"] == "السلام عليكم، معك سارة."
        await session.remote_hangup()
        await until(lambda: "completed" in api.statuses(call_id))
        assert [r[0] for r in smart.reported] == [call_id]  # still reports its speed
        await m.close()

    run(scenario())


def test_takeover_mutes_the_ai_and_drafts_shadow_replies():
    async def scenario():
        fake = FakeProviders(reply="تمام.", transcript="كم السعر؟")
        upgraded = agent(wait_for_callee=False, silence_timeout_s=0.3, max_silence_prompts=0)
        upgraded["shadow"] = True
        smart = FakeSmart(upgraded)
        m, t, api = setup(fake, agent(wait_for_callee=False), smart=smart)
        call_id, session, link = await dial(m, t, api)
        await until(lambda: any(x["role"] == "agent" for x in session.transcript))
        await until(lambda: not session.playing)
        llm_before = [c[0] for c in fake.calls].count("llm")

        session.takeover = True  # Phase 3.4: a team member takes the call
        await say(session)
        await until(lambda: smart.shadows)
        rid, text, history = smart.shadows[0]
        assert rid == call_id and text == "كم السعر؟"
        assert history and history[0] == {"role": "agent", "text": "السلام عليكم، معك سارة."}
        assert {"role": "customer", "text": "كم السعر؟"} in session.transcript
        await until(lambda: any(e.get("type") == "shadow" for e in session.events))
        shadow_ev = [e for e in session.events if e.get("type") == "shadow"][0]
        assert shadow_ev["text"] == "اقترح موعداً بكرة."
        # The AI did not answer, and its silence timer did not end the call while the human talks.
        for _ in range(40):
            await session.on_audio(SILENCE_FRAME)
            await asyncio.sleep(0.01)
        assert [c[0] for c in fake.calls].count("llm") == llm_before
        assert "completed" not in api.statuses(call_id)

        session.takeover = False  # handed back: the AI answers again
        await say(session)
        await until(lambda: [c[0] for c in fake.calls].count("llm") > llm_before)
        await session.remote_hangup()
        await until(lambda: "completed" in api.statuses(call_id))
        await m.close()

    run(scenario())


def test_shadow_off_still_keeps_the_customer_transcript():
    async def scenario():
        upgraded = agent(wait_for_callee=False)
        upgraded["shadow"] = False
        smart = FakeSmart(upgraded)
        m, t, api = setup(FakeProviders(transcript="ابغى أكلم المدير"), None, smart=smart)
        call_id, session, link = await dial(m, t, api)
        await until(lambda: any(x["role"] == "agent" for x in session.transcript))
        session.takeover = True
        await say(session)
        await until(lambda: {"role": "customer", "text": "ابغى أكلم المدير"} in session.transcript)
        assert smart.shadows == []
        await session.remote_hangup()
        await until(lambda: "completed" in api.statuses(call_id))
        await m.close()

    run(scenario())


def test_default_tools_need_the_internal_token(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_TOKEN", "")
    tools, _close = phone._default_tools("call-1")
    assert tools is None
    monkeypatch.setenv("INTERNAL_API_TOKEN", "tok")
    tools, close = phone._default_tools("call-1")
    assert tools is not None and tools.call_id == "call-1"
    asyncio.run(close())


def test_default_keys_tag_spend_with_the_call():
    async def scenario():
        keys, knowledge, close = phone._default_keys(ORG, "agent-1", "call-1")
        assert keys.source.call_id == "call-1" and keys.source.org_id == ORG
        await close()

    run(scenario())
