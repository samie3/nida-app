"""Phone bridge tests: no hardware. Fake transport, fake API, real AudioSocket over TCP, mocked ARI."""

import asyncio
import io
import json
import struct
import uuid
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

from voice_worker.telephony import handlers
from voice_worker.telephony.ari import AriClient
from voice_worker.telephony.audio import FRAME_BYTES, resample, split_frames, stereo_wav
from voice_worker.telephony.audiosocket import (
    KIND_AUDIO,
    KIND_HANGUP,
    KIND_UUID,
    AudioSocketServer,
    pack,
    read_message,
)
from voice_worker.telephony.config import TelephonySettings
from voice_worker.telephony.manager import CallManager
from voice_worker.telephony.transport import AsteriskTransport, FakeTransport, format_number

ORG = "11111111-1111-1111-1111-111111111111"


def frame(value: int) -> bytes:
    return struct.pack("<h", value) * (FRAME_BYTES // 2)


class FakeApi:
    def __init__(self, allowed=True, inbound=None):
        self.allowed = allowed
        self.inbound_res = inbound or {"action": "reject", "reason": "unknown_line"}
        self.events: list[tuple[str, str, dict]] = []
        self.recordings: dict[str, bytes] = {}
        self.log: list[str] = []

    async def context(self, call_id):
        if not self.allowed:
            return {"allowed": False, "reason": "prayer"}
        return {"allowed": True, "call_id": call_id, "org_id": ORG, "direction": "out"}

    async def event(self, call_id, status, **fields):
        self.events.append((call_id, status, fields))
        self.log.append(f"event:{status}")
        return {"ok": True}

    async def upload_recording(self, call_id, wav):
        self.recordings[call_id] = wav
        self.log.append("recording")
        return {"ok": True}

    async def inbound(self, box, device, from_number):
        return self.inbound_res

    async def close(self):
        pass

    def statuses(self, call_id):
        return [s for c, s, _ in self.events if c == call_id]


def settings(**kw) -> TelephonySettings:
    s = TelephonySettings()
    s.handler = kw.pop("handler", "echo")
    s.ring_timeout_seconds = kw.pop("ring_timeout_seconds", 45)
    s.internal_api_token = "tok"
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def make_manager(api=None, **kw):
    transport = FakeTransport()
    m = CallManager(
        settings(**kw),
        transport,
        api or FakeApi(),
        frame_seconds=0.002,
        poll_seconds=0.01,
        cause_wait_seconds=0.05,
    )
    return m, transport


async def until(cond, timeout=3.0):
    end = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.005)


# ------------------------------------------------------------------ audio helpers
def test_resample_and_frames():
    pcm = frame(1000) * 10  # 200 ms at 8 kHz
    up = resample(pcm, 8000, 16000)
    assert len(up) == len(pcm) * 2
    assert resample(up, 16000, 8000)[:4] == pcm[:4]
    assert len(resample(b"\x00\x00" * 2400, 24000, 8000)) == 1600
    parts = split_frames(b"\x01" * 500)
    assert [len(p) for p in parts] == [320, 320]


def test_stereo_wav_left_customer_right_agent():
    data = stereo_wav(frame(100), frame(-100) * 2)
    with wave.open(io.BytesIO(data)) as w:
        assert w.getnchannels() == 2 and w.getframerate() == 8000
        raw = w.readframes(w.getnframes())
    left, right = struct.unpack("<hh", raw[:4])
    assert (left, right) == (100, -100)
    assert len(raw) == len(frame(0)) * 2 * 2  # padded to the longer side


# ------------------------------------------------------------------ handlers
def test_handler_resolution():
    registered = handlers._handlers.pop("agent", None)  # main.py registers the AI agent
    try:
        assert handlers.resolve("auto")[0] == "echo"
    finally:
        if registered:
            handlers.register_handler("agent", registered)

    async def agent(session):
        pass

    previous = handlers._handlers.get("agent")
    handlers.register_handler("agent", agent)
    try:
        assert handlers.resolve("auto")[0] == "agent"
        assert handlers.resolve("echo")[0] == "echo"
    finally:
        handlers.unregister_handler("agent")
        if previous:
            handlers.register_handler("agent", previous)
    with pytest.raises(LookupError):
        handlers.resolve("nope")


# ------------------------------------------------------------------ outbound call, end to end (fake line)
def test_outbound_answered_echo_recorded_then_completed():
    async def run():
        api = FakeApi()
        m, t = make_manager(api)
        await t.start(m.attach)
        call_id = str(uuid.uuid4())
        res = await m.outbound(
            {"call_id": call_id, "org_id": ORG, "to": "+966501234567", "line": {"device": "quectel0"}}
        )
        assert res == {"accepted": True}
        await until(lambda: "ringing" in api.statuses(call_id))
        assert t.originated == [{"call_id": call_id, "device": "quectel0", "number": "+966501234567"}]
        session, link = await t.answer(call_id)
        assert session is not None
        await until(lambda: "in_progress" in api.statuses(call_id))
        # the customer says "ألو": the echo handler plays it back half a second (25 frames) later
        for i in range(40):
            await session.on_audio(frame(i + 1))
        await until(lambda: len(link.sent) >= 15)
        assert link.sent[0] == frame(1)
        await session.remote_hangup()  # customer hangs up
        await until(lambda: "completed" in api.statuses(call_id))
        assert api.log.index("recording") < api.log.index("event:completed")
        final = [f for c, s, f in api.events if s == "completed"][0]
        assert final["hangup_by"] == "customer"
        assert final["duration"] >= 0
        with wave.open(io.BytesIO(api.recordings[call_id])) as w:
            assert w.getnchannels() == 1  # one mixed track by default (stereo is a call-rules option)
        assert call_id not in m.sessions
        await m.close()

    asyncio.run(run())


def test_outbound_blocked_by_last_second_check_is_not_dialed():
    async def run():
        api = FakeApi(allowed=False)
        m, t = make_manager(api)
        await t.start(m.attach)
        await m.outbound({"call_id": "c1", "org_id": ORG, "to": "+966500000000", "line": {"device": "q0"}})
        await asyncio.sleep(0.05)
        assert t.originated == [] and api.events == []

    asyncio.run(run())


def test_no_answer_and_line_error_and_ring_timeout():
    async def run():
        api = FakeApi()
        m, t = make_manager(api, ring_timeout_seconds=0)
        await t.start(m.attach)
        await m.outbound({"call_id": "a", "org_id": ORG, "to": "+966500000001", "line": {"device": "q0"}})
        await until(lambda: "dialing" in api.statuses("a"))
        t.reject("a")
        await until(lambda: "no_answer" in api.statuses("a"))
        assert [f for c, s, f in api.events if c == "a"][-1]["end_reason"] == "not_answered"

        # busy (Q.850 cause 17) is told apart from no answer
        await m.outbound({"call_id": "busy", "org_id": ORG, "to": "+966500000009", "line": {"device": "q0"}})
        await until(lambda: "dialing" in api.statuses("busy"))
        t.reject("busy", cause=17)
        await until(lambda: "busy" in api.statuses("busy"))
        assert [f for c, s, f in api.events if c == "busy"][-1]["end_reason"] == "busy"

        # the cause arrives a moment after the channel is gone (hangup handler -> HTTP): still busy
        await m.outbound({"call_id": "late", "org_id": ORG, "to": "+966500000008", "line": {"device": "q0"}})
        await until(lambda: "dialing" in api.statuses("late"))
        t.reject("late", cause=None)
        await asyncio.sleep(0.01)
        t.note_cause("late", 17)
        await until(lambda: "busy" in api.statuses("late"))

        # unknown cause = no answer; a wrong number = failed
        await m.outbound({"call_id": "unk", "org_id": ORG, "to": "+966500000007", "line": {"device": "q0"}})
        await until(lambda: "dialing" in api.statuses("unk"))
        t.reject("unk", cause=None)
        await until(lambda: "no_answer" in api.statuses("unk"))
        await m.outbound({"call_id": "bad", "org_id": ORG, "to": "+966500000006", "line": {"device": "q0"}})
        await until(lambda: "dialing" in api.statuses("bad"))
        t.reject("bad", cause=1)
        await until(lambda: "failed" in api.statuses("bad"))
        assert [f for c, s, f in api.events if c == "bad"][-1]["end_reason"] == "invalid_number"

        t.fail_next = "modem offline"
        await m.outbound({"call_id": "b", "org_id": ORG, "to": "+966500000002", "line": {"device": "q0"}})
        await until(lambda: "failed" in api.statuses("b"))
        assert [f for c, s, f in api.events if c == "b"][0]["end_reason"] == "line_error"

        # ring timeout (0 s + 5 s grace is too slow for a test: shrink the deadline by patching state)
        m.s.ring_timeout_seconds = -5
        await m.outbound({"call_id": "c", "org_id": ORG, "to": "+966500000003", "line": {"device": "q0"}})
        await until(lambda: "no_answer" in api.statuses("c"))
        assert "c" in t.hung_up
        await m.close()

    asyncio.run(run())


def test_stop_all_ends_ringing_and_live_calls_of_that_org_only():
    async def run():
        api = FakeApi()
        m, t = make_manager(api, handler="silent")
        await t.start(m.attach)
        for cid in ("r1", "l1"):
            await m.outbound({"call_id": cid, "org_id": ORG, "to": "+966500000009", "line": {"device": "q0"}})
        await until(lambda: "ringing" in api.statuses("r1") and "ringing" in api.statuses("l1"))
        live, _ = await t.answer("l1")
        assert await m.stop_all("someone-else") == 0
        assert await m.stop_all(ORG) == 2
        await until(lambda: "completed" in api.statuses("l1"))
        assert live.end_reason == "stop_all" and live.hangup_by == "system"
        assert "r1" in t.hung_up
        assert m.pending == {} and m.sessions == {}
        # a canceled call whose audio still connects is refused
        assert (await t.answer("r1"))[0] is None
        await m.close()

    asyncio.run(run())


def test_inbound_answer_and_reject():
    async def run():
        cid = str(uuid.uuid4())
        api = FakeApi(
            inbound={"action": "answer", "call_id": cid, "context": {"org_id": ORG, "direction": "in"}}
        )
        m, t = make_manager(api, handler="silent")
        await t.start(m.attach)
        assert await m.inbound("main", "quectel0", "0501234567") == {"action": "answer", "call_id": cid}
        session, _ = await t.answer(cid)
        assert session.direction == "in"
        await session.remote_hangup()
        await until(lambda: "completed" in api.statuses(cid))
        api.inbound_res = {"action": "reject", "reason": "stopped"}
        assert await m.inbound("main", "quectel0", "x") == {"action": "reject", "reason": "stopped"}
        await m.close()

    asyncio.run(run())


def test_max_call_length_hangs_up():
    async def run():
        api = FakeApi()
        m, t = make_manager(api, handler="silent", max_call_minutes=0)
        await t.start(m.attach)
        await m.outbound({"call_id": "x", "org_id": ORG, "to": "+966500000000", "line": {"device": "q0"}})
        await until(lambda: "ringing" in api.statuses("x"))
        await t.answer("x")
        await until(lambda: "completed" in api.statuses("x"))
        assert [f for c, s, f in api.events if s == "completed"][0]["end_reason"] == "max_length"
        await m.close()

    asyncio.run(run())


# ------------------------------------------------------------------ AudioSocket over real TCP
def test_audiosocket_protocol_round_trip():
    async def run():
        got: dict = {"audio": [], "hung_up": False}

        class Sess:
            async def on_audio(self, f):
                got["audio"].append(f)

            async def on_dtmf(self, d):
                pass

            async def remote_hangup(self):
                got["hung_up"] = True

        links = {}

        async def attach(call_id, link):
            links[call_id] = link
            return Sess() if call_id != "00000000-0000-0000-0000-000000000000" else None

        server = AudioSocketServer(attach, "127.0.0.1", 0)
        await server.start()
        cid = uuid.uuid4()
        r, w = await asyncio.open_connection("127.0.0.1", server.port)
        w.write(pack(KIND_UUID, cid.bytes) + pack(KIND_AUDIO, frame(7)) + pack(KIND_AUDIO, frame(8)))
        await w.drain()
        await until(lambda: len(got["audio"]) == 2)
        await links[str(cid)].send_audio(frame(9))
        assert await read_message(r) == (KIND_AUDIO, frame(9))
        w.write(pack(KIND_HANGUP))
        await w.drain()
        await until(lambda: got["hung_up"])
        w.close()

        # unknown call id -> we hang up at once
        r2, w2 = await asyncio.open_connection("127.0.0.1", server.port)
        w2.write(pack(KIND_UUID, uuid.UUID(int=0).bytes))
        await w2.drain()
        assert await read_message(r2) == (KIND_HANGUP, b"")
        w2.close()
        await server.stop()

    asyncio.run(run())


# ------------------------------------------------------------------ Asterisk transport with mocked ARI
def ari_mock(calls: list, states: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        if request.method == "POST" and path.endswith("/channels"):
            cid = request.url.params["channelId"]
            states[cid] = "Ring"
            return httpx.Response(200, json={"id": cid, "state": "Down"})
        if request.method == "GET" and "/channels/" in path:
            cid = path.rsplit("/", 1)[1]
            if states.get(cid):
                return httpx.Response(200, json={"id": cid, "state": states[cid]})
            return httpx.Response(404, json={"message": "Channel not found"})
        if request.method == "DELETE":
            return httpx.Response(204)
        if path.endswith("/asterisk/info"):
            return httpx.Response(200, json={"system": {"version": "20.10.0"}})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_asterisk_transport_dials_through_ari_and_audio_arrives_on_audiosocket():
    async def run():
        calls, states = [], {}
        s = settings(audiosocket_host="127.0.0.1", audiosocket_port=0, dial_format="local")
        ari = AriClient("http://simbox:8088/ari", "nida", "pw", transport=ari_mock(calls, states))
        transport = AsteriskTransport(s, ari=ari)
        api = FakeApi()
        m = CallManager(s, transport, api, frame_seconds=0.002, poll_seconds=0.01)
        await transport.start(m.attach)
        assert (await transport.health())["asterisk"] == "20.10.0"
        cid = str(uuid.uuid4())
        await m.outbound(
            {"call_id": cid, "org_id": ORG, "to": "+966501234567", "line": {"device": "quectel1"}}
        )
        await until(lambda: "ringing" in api.statuses(cid))
        post = [c for c in calls if c.method == "POST"][0]
        assert post.url.params["endpoint"] == "Quectel/quectel1/0501234567"
        assert post.url.params["context"] == "nida-outbound"
        assert json.loads(post.content)["variables"] == {
            "NIDA_CALL_ID": cid,
            "CHANNEL(hangup_handler_push)": "nida-hangup,s,1",
        }
        assert post.headers["authorization"].startswith("Basic ")
        # Asterisk connects the answered call to our AudioSocket with the call id
        r, w = await asyncio.open_connection("127.0.0.1", transport.server.port)
        w.write(pack(KIND_UUID, uuid.UUID(cid).bytes))
        for i in range(30):
            w.write(pack(KIND_AUDIO, frame(i + 1)))
        await w.drain()
        msg = await asyncio.wait_for(read_message(r), 2)
        assert msg == (KIND_AUDIO, frame(1))  # echo
        w.write(pack(KIND_HANGUP))
        await w.drain()
        await until(lambda: "completed" in api.statuses(cid))
        assert cid in api.recordings
        # hang up a ringing call through ARI
        await m.outbound(
            {"call_id": "zz", "org_id": ORG, "to": "+966501234568", "line": {"device": "quectel1"}}
        )
        await until(lambda: "ringing" in api.statuses("zz"))
        await m.hangup("zz")
        assert any(c.method == "DELETE" and c.url.path.endswith("/channels/zz") for c in calls)
        w.close()
        await m.close()

    asyncio.run(run())


def test_number_format():
    assert format_number("+966 50 123 4567", "local") == "0501234567"
    assert format_number("+966501234567", "e164") == "+966501234567"


# ------------------------------------------------------------------ HTTP endpoints
def test_telephony_endpoints_need_the_token_and_work(monkeypatch):
    from voice_worker.main import app
    from voice_worker.telephony import router as trouter

    monkeypatch.setenv("INTERNAL_API_TOKEN", "tok")
    api = FakeApi(inbound={"action": "answer", "call_id": "in-1", "context": {"org_id": ORG}})
    m, t = make_manager(api)

    async def noop():
        return None

    monkeypatch.setattr(trouter, "startup", noop)
    with TestClient(app) as c:
        trouter.set_manager(m)
        asyncio.run(t.start(m.attach))
        try:
            assert c.post("/telephony/stop-all", json={"org_id": ORG}).status_code == 401
            h = {"X-Internal-Token": "tok"}
            r = c.post(
                "/telephony/outbound",
                json={"call_id": "o1", "org_id": ORG, "to": "+966500000000", "line": {"device": "q0"}},
                headers=h,
            )
            assert r.status_code == 202 and r.json() == {"accepted": True}
            r = c.get(
                "/telephony/asterisk/inbound", params={"device": "quectel0", "from": "0500", "token": "tok"}
            )
            assert r.text == "answer in-1"
            api.inbound_res = {"action": "reject", "reason": "stopped"}
            r = c.get("/telephony/asterisk/inbound", params={"device": "quectel0", "token": "tok"})
            assert r.text == "reject stopped"
            assert (
                c.get("/telephony/asterisk/inbound", params={"device": "q", "token": "bad"}).status_code
                == 401
            )
            r = c.get("/telephony/asterisk/hangup", params={"call_id": "o1", "cause": 17, "token": "tok"})
            assert r.text == "ok" and t.end_cause("o1") == 17
            assert (
                c.get("/telephony/asterisk/hangup", params={"call_id": "o1", "cause": 17}).status_code == 401
            )
            st = c.get("/telephony/status", headers=h).json()
            assert st["transport"] == "fake" and {"echo", "agent"} <= set(st["handlers"])
            assert c.post("/telephony/hangup", json={"call_id": "nope"}, headers=h).json() == {"ok": False}
            assert c.post("/telephony/stop-all", json={"org_id": ORG}, headers=h).json()["ok"] is True
        finally:
            trouter.set_manager(None)


def test_health_still_works_without_token(monkeypatch):
    from voice_worker.main import app

    monkeypatch.setenv("INTERNAL_API_TOKEN", "")
    with TestClient(app) as c:
        assert c.get("/health").json()["status"] == "ok"
        assert c.get("/telephony/status").status_code == 503
