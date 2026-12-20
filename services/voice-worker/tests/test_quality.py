"""Voice quality pieces and a whole call with no keys:

* the streaming resampler (no aliasing going down to the phone's 8 kHz, no clicks between chunks),
* recordings: one mixed track by default, stereo on request, nothing at all without consent,
* backchannel ("اها" while the AI talks) vs barge-in,
* the filler cache (fillers made once, then played without asking the TTS again),
* a full offline phone call on `providers/local.py` (VOICE_PROVIDERS=local): greet, two turns,
  goodbye, the AI hangs up, transcript and recording reach the API.
"""

import asyncio
import io
import wave

import numpy as np
from fakes import FakeProviders, agent, make_engine, wait_for
from test_phone_agent import ORG, FakeSmart, dial, say, until, voiced

from voice_worker.engine.phone import EnergyVAD, PhoneDeps, run_agent_call
from voice_worker.engine.turns import State
from voice_worker.providers import local
from voice_worker.telephony import handlers
from voice_worker.telephony.audio import Resampler, mono_mix_wav, resample, stereo_wav
from voice_worker.telephony.config import TelephonySettings
from voice_worker.telephony.manager import CallManager
from voice_worker.telephony.transport import FakeTransport


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 20))


def tone(freq: float, rate: int, seconds: float = 0.5, amp: float = 10000) -> bytes:
    t = np.arange(int(rate * seconds)) / rate
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.int16).tobytes()


def rms(pcm: bytes) -> float:
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float64)
    return float(np.sqrt(np.mean(x**2))) if x.size else 0.0


# ------------------------------------------------------------------ resampler
def test_downsampling_to_the_phone_rate_removes_what_would_alias():
    voice = resample(tone(1000, 24000), 24000, 8000)  # in the phone band: kept
    hiss = resample(tone(6000, 24000), 24000, 8000)  # above 4 kHz: would fold back as a harsh tone
    assert len(voice) == len(tone(1000, 24000)) // 3
    assert rms(voice) > 6000
    assert rms(hiss) < 0.05 * rms(voice)


def test_streaming_resampler_matches_one_shot_and_has_no_clicks_at_the_joins():
    src = tone(440, 24000, seconds=1.0)
    r = Resampler(24000, 8000)
    chunks = [src[i : i + 960] for i in range(0, len(src), 960)]  # 20 ms pieces, like a TTS stream
    out = b"".join(r.process(c) for c in chunks)
    whole = np.frombuffer(resample(src, 24000, 8000), dtype=np.int16).astype(int)
    got = np.frombuffer(out, dtype=np.int16).astype(int)
    assert abs(len(got) - len(whole)) <= 2
    n = min(len(got), len(whole)) - 32
    # The streaming filter only looks back, so its output runs a few samples late: line them up, then
    # (away from the warm-up at the very start) the two agree closely.
    err = min(np.max(np.abs(got[64 + lag : n] - whole[64 : n - lag])) for lag in range(0, 20))
    assert err < 1500  # what is left is the filter's 1/3-sample delay on a 10000-high tone
    # A smooth 440 Hz tone never jumps more than one step of the wave between samples.
    max_step = 2 * np.pi * 440 / 8000 * 10000
    assert np.max(np.abs(np.diff(got[64:]))) < max_step * 1.2


def test_upsampling_for_speech_recognition_keeps_the_length_rule():
    src = tone(300, 8000, seconds=0.2)
    r = Resampler(8000, 16000)
    out = b"".join(r.process(src[i : i + 320]) for i in range(0, len(src), 320))
    assert abs(len(out) // 2 - 2 * len(src) // 2) <= 2
    assert r.process(b"") == b""


# ------------------------------------------------------------------ recordings
def test_mono_mix_has_both_voices_and_clips_safely():
    left = np.full(800, 20000, dtype=np.int16).tobytes()
    right = np.full(800, 20000, dtype=np.int16).tobytes()
    mixed = mono_mix_wav(stereo_wav(left, right))
    with wave.open(io.BytesIO(mixed)) as w:
        assert (w.getnchannels(), w.getframerate()) == (1, 8000)
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    assert data.max() == 32767  # added, then clipped instead of wrapping around
    only_ai = mono_mix_wav(stereo_wav(b"\x00\x00" * 10, np.full(10, 500, dtype=np.int16).tobytes()))
    with wave.open(io.BytesIO(only_ai)) as w:
        assert set(np.frombuffer(w.readframes(10), dtype=np.int16)) == {500}
    assert mono_mix_wav(b"not a wav") is None
    assert mono_mix_wav(mixed) is None  # already mono


class _Api:
    def __init__(self, flags: dict, agent_cfg: dict):
        self.flags, self.agent_cfg = flags, agent_cfg
        self.events: list[tuple[str, str, dict]] = []
        self.recordings: dict[str, bytes] = {}

    async def context(self, call_id):
        return {
            "allowed": True,
            "call_id": call_id,
            "org_id": ORG,
            "direction": "out",
            "wait_for_greeting": True,
            "agent": self.agent_cfg,
            "flags": self.flags,
        }

    async def event(self, call_id, status, **fields):
        self.events.append((call_id, status, fields))
        return {"ok": True}

    async def upload_recording(self, call_id, wav):
        self.recordings[call_id] = wav
        return {"ok": True}

    async def close(self):
        pass

    def statuses(self, call_id):
        return [s for c, s, _ in self.events if c == call_id]

    def final(self, call_id) -> dict:
        return [f for c, s, f in self.events if c == call_id and s == "completed"][0]


def _manager(api, providers, name: str, keys_factory=None):
    from fakes import default_keys

    from voice_worker.keys import KeyedCaller, MemoryKeySource

    s = TelephonySettings()
    s.handler, s.internal_api_token = name, "tok"
    transport = FakeTransport()
    m = CallManager(s, transport, api, frame_seconds=0.002, poll_seconds=0.01, cause_wait_seconds=0.05)

    async def _noop():
        return None

    deps = PhoneDeps(
        keys_factory=keys_factory
        or (
            lambda org, agent_id, call_id="": (
                KeyedCaller(MemoryKeySource(default_keys()), timeout=2),
                None,
                _noop,
            )
        ),
        smart=FakeSmart(None),
        providers=providers,
        vad_factory=lambda: EnergyVAD(start_frames=2, stop_frames=6),
        tick_seconds=0.02,
    )

    async def handler(session):
        await run_agent_call(session, deps)

    handlers.register_handler(name, handler)
    return m, transport


def _recorded_call(flags: dict) -> tuple[_Api, str]:
    out: dict = {}

    async def scenario():
        fake = FakeProviders(reply="تمام، مع السلامة. [END_CALL]")
        api = _Api(flags, agent(wait_for_callee=True))
        m, t = _manager(api, fake.providers(), "rec-test")
        call_id, session, _link = await dial(m, t, api)
        await say(session)  # "ألو"
        await until(lambda: any(x["role"] == "agent" for x in session.transcript))
        await until(lambda: not session.playing)
        await say(session)
        await until(lambda: "completed" in api.statuses(call_id))
        out["call"], out["api"] = call_id, api
        await m.close()

    run(scenario())
    return out["api"], out["call"]


def test_recording_is_one_mixed_track_by_default():
    api, call_id = _recorded_call({})
    with wave.open(io.BytesIO(api.recordings[call_id])) as w:
        assert w.getnchannels() == 1 and w.getframerate() == 8000 and w.getnframes() > 0


def test_stereo_recording_on_request_keeps_the_sides_apart():
    api, call_id = _recorded_call({"recording_stereo": True})
    with wave.open(io.BytesIO(api.recordings[call_id])) as w:
        assert w.getnchannels() == 2
        frames = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2)
    assert np.abs(frames[:, 0]).max() > 0 and np.abs(frames[:, 1]).max() > 0  # customer left, AI right


def test_no_recording_without_consent_and_no_recording_notice():
    api, call_id = _recorded_call({"recording_enabled": False, "recording_notice": False})
    assert call_id not in api.recordings  # never kept, not even mixed
    assert api.final(call_id)["hangup_by"] == "ai"


# ------------------------------------------------------------------ backchannel / fillers
def test_a_short_aha_while_the_ai_talks_is_a_backchannel_not_an_interruption():
    async def scenario():
        fake = FakeProviders(tts_chunks=200, tts_delay=0.01)  # a long greeting
        engine, io_, _ = make_engine(agent(barge_in_min_ms=400), fake)
        await engine.start()
        await wait_for(lambda: len(io_.played) >= 3)
        await engine.on_user_started()  # "اها"
        await asyncio.sleep(0.05)
        await engine.on_user_stopped()  # ...short: the AI keeps talking
        assert io_.of("backchannel") and io_.flushes == 0
        assert engine.turns.state == State.SPEAKING and engine.turns.backchannels == 1
        played = len(io_.played)
        await wait_for(lambda: len(io_.played) > played)  # still speaking
        await engine.on_user_started()  # now they really talk over it
        await wait_for(lambda: io_.flushes == 1, timeout=2)
        assert io_.of("interrupted") and engine.turns.state == State.USER_SPEAKING
        await engine.hang_up()

    run(scenario())


def test_fillers_are_made_once_then_played_from_the_cache():
    async def scenario():
        fake = FakeProviders()
        cfg = agent(fillers=True, filler_phrases=["امم…", "لحظة…"])
        engine, io_, _ = make_engine(cfg, fake)
        engine.warm_fillers = True
        await engine.start()
        await wait_for(lambda: set(engine._filler_pcm) == {"امم…", "لحظة…"})
        tts_before = [c for c in fake.calls if c[0] == "tts"]
        played = len(io_.played)
        await engine._filler()
        assert io_.of("filler") and len(io_.played) > played
        assert [c for c in fake.calls if c[0] == "tts"] == tts_before  # no TTS call for a cached filler
        engine._turn_no += 1
        await engine._filler()  # never on two replies in a row
        assert len(io_.of("filler")) == 1
        await engine.hang_up()

    run(scenario())


# ------------------------------------------------------------------ whole call, no keys
def test_a_whole_phone_call_runs_offline_on_the_local_providers():
    async def scenario():
        voice = local.LocalVoice(heard=["أبغى أحجز موعد", "بكرة الصبح", "شكرًا مع السلامة"])
        cfg = local.prepare_agent(agent(wait_for_callee=True))
        api = _Api({}, cfg)
        m, t = _manager(
            api,
            voice.providers(),
            "local-test",
            keys_factory=lambda o, a, c="": (local.local_keys(), None, _noop),
        )
        call_id, session, link = await dial(m, t, api)
        await say(session)  # "ألو"
        await until(lambda: any(x["role"] == "agent" for x in session.transcript))
        for _ in range(3):
            await until(lambda: not session.playing, timeout=8)
            await say(session)
            if "completed" in api.statuses(call_id):
                break
        await until(lambda: "completed" in api.statuses(call_id), timeout=10)
        final = api.final(call_id)
        assert final["hangup_by"] == "ai"
        agent_lines = [x["text"] for x in final["transcript"] if x["role"] == "agent"]
        assert agent_lines[0] == cfg["greeting"]
        assert local.CLOSING["ar"] in agent_lines[-1]
        assert ("customer", "أبغى أحجز موعد") in [(x["role"], x["text"]) for x in final["transcript"]]
        assert voiced(link.sent) > 0  # the synthetic voice was heard on the line
        with wave.open(io.BytesIO(api.recordings[call_id])) as w:
            assert w.getnchannels() == 1 and w.getnframes() > 8000
        await m.close()

    run(scenario())


async def _noop():
    return None
