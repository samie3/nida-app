"""1.9 company sounds and 1.8 voicemail detection on the fake phone line with fake AI providers."""

import asyncio
import io
import struct
import uuid
import wave

import numpy as np
import pytest
from fakes import FakeProviders, agent
from test_phone_agent import ORG, FakeApi, dial, run, say, setup, until, voiced

from voice_worker.telephony.audio import FRAME_BYTES, SILENCE_FRAME
from voice_worker.telephony.session import CallSession
from voice_worker.telephony.sounds import (
    CallSounds,
    SoundCache,
    SoundError,
    decode_to_phone,
    frames_of,
    scale,
)
from voice_worker.telephony.transport import FakeLink
from voice_worker.telephony.voicemail import AmdConfig, VoicemailDetector, keyword, normalize

LOUD = struct.pack("<h", 3000) * (FRAME_BYTES // 2)


def make_wav(seconds=0.5, rate=8000, channels=1, width=2, value=8000) -> bytes:
    n = int(seconds * rate)
    if width == 2:
        frame = struct.pack("<h", value) * channels
    elif width == 1:
        frame = bytes([min(255, 128 + value // 256)]) * channels
    elif width == 3:
        v = value * 256
        frame = struct.pack("<i", v)[:3] * channels
    else:
        frame = struct.pack("<i", value * 65536) * channels
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(frame * n)
    return buf.getvalue()


def samples(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype="<i2")


# ============================================================ decoding (1.9)
def test_wav_in_any_common_format_becomes_8khz_mono_16bit():
    for rate, channels, width in [(8000, 1, 2), (16000, 2, 2), (44100, 2, 3), (48000, 1, 4), (22050, 1, 1)]:
        pcm = decode_to_phone(make_wav(1.0, rate, channels, width, 8000))
        assert abs(len(pcm) - 16000) <= 4, (rate, channels, width, len(pcm))
        mid = samples(pcm)[2000:6000]
        assert abs(int(mid.mean()) - 8000) < 300, (rate, channels, width, mid.mean())


def test_mp3_decodes_through_soundfile_and_long_files_are_cut():
    sf = pytest.importorskip("soundfile")
    if "MP3" not in sf.available_formats():
        pytest.skip("libsndfile without MP3")
    tone = (np.sin(np.arange(44100 * 3) * 2 * np.pi * 440 / 44100) * 0.5).astype("float32")
    buf = io.BytesIO()
    sf.write(buf, tone, 44100, format="MP3")
    data = buf.getvalue()
    assert data[:3] in (b"ID3",) or data[0] == 0xFF
    pcm = decode_to_phone(data)
    assert abs(len(pcm) / 16000 - 3.0) < 0.15  # ~3 s at 8 kHz, 2 bytes per sample
    assert np.abs(samples(pcm)).max() > 8000  # real audio, not silence
    assert len(decode_to_phone(data, max_seconds=1.0)) <= 16000


def test_broken_or_empty_sounds_raise_a_clear_error():
    for bad in (b"", b"not audio at all" * 10, b"RIFF\x00\x00\x00\x00WAVEjunk"):
        with pytest.raises(SoundError):
            decode_to_phone(bad)


def test_scale_and_frames():
    pcm = struct.pack("<h", 10000) * 200
    assert samples(scale(pcm, 0.1))[0] == 1000
    frames = frames_of(pcm)
    assert all(len(f) == FRAME_BYTES for f in frames) and len(frames) == 2


def test_cache_decodes_once_and_remembers_broken_files():
    async def scenario():
        fetched: list[str] = []
        files = {"good": make_wav(0.2), "bad": b"garbage" * 20}

        async def fetch(sound_id):
            fetched.append(sound_id)
            return files[sound_id]

        cache = SoundCache()
        a, b = await asyncio.gather(
            cache.get(ORG, "good", "hold", fetch), cache.get(ORG, "good", "hold", fetch)
        )
        assert a == b and len(a) == 3200
        assert await cache.get(ORG, "good", "hold", fetch) == a
        assert fetched == ["good"] and cache.decodes == 1
        assert await cache.get(ORG, "bad", "hold", fetch) is None
        assert await cache.get(ORG, "bad", "hold", fetch) is None
        assert fetched.count("bad") == 1  # a broken file is not fetched again on every call
        other = await cache.get("other-org", "good", "hold", fetch)  # cache is per company
        assert other == a and fetched.count("good") == 2

    asyncio.run(scenario())


def test_cache_is_bounded():
    async def scenario():
        async def fetch(sound_id):
            return make_wav(1.0)

        cache = SoundCache(max_bytes=40000)
        for i in range(5):
            await cache.get(ORG, f"s{i}", "hold", fetch)
        assert cache.size <= 40000 and cache.peek(ORG, "s0", "hold") is None
        assert cache.peek(ORG, "s4", "hold") is not None

    asyncio.run(scenario())


# ============================================================ mixing on the line (1.9)
def test_overlay_plays_while_silent_and_stops_when_the_ai_talks():
    async def scenario():
        link = FakeLink()
        s = CallSession("c1", {"org_id": ORG}, link, frame_seconds=0.001)
        s.start()
        s.play_overlay(struct.pack("<h", 4000) * 8000)  # 1 s of "thinking" sound
        await until(lambda: len(link.sent) >= 10)
        assert samples(link.sent[0])[0] == 4000
        await s.play(struct.pack("<h", 1234) * 800)  # the AI starts talking
        await until(lambda: any(samples(f)[0] == 1234 for f in link.sent))
        await until(lambda: not s.playing)
        assert not s.overlay_playing  # the thinking sound did not come back after the reply
        s.play_overlay(struct.pack("<h", 4000) * 8000)
        await s.flush()  # barge-in also silences it
        assert not s.overlay_playing
        await s.hangup()

    asyncio.run(scenario())


def test_background_is_mixed_quietly_under_everything():
    async def scenario():
        link = FakeLink()
        s = CallSession("c1", {"org_id": ORG}, link, frame_seconds=0.001)
        s.set_background(scale(struct.pack("<h", 10000) * 400, 0.15))  # 50 ms loop at 15 %
        s.start()
        await until(lambda: len(link.sent) >= 5)
        assert samples(link.sent[0])[0] == 1500  # nothing else playing: only the quiet background
        await s.play(struct.pack("<h", 2000) * 160)
        await until(lambda: any(samples(f)[0] == 3500 for f in link.sent))  # AI + background
        await s.hangup()
        assert s.recorder.seconds > 0

    asyncio.run(scenario())


def test_call_sounds_never_break_a_call():
    async def scenario():
        link = FakeLink()
        s = CallSession("c1", {"org_id": ORG}, link, frame_seconds=0.001)
        s.start()

        async def fetch(sound_id):
            if sound_id == "slow":
                await asyncio.sleep(5)
            raise RuntimeError("api down")

        cs = CallSounds(s, {"greeting": "x", "hold": "slow", "ambience": 42}, fetch, SoundCache())
        await cs.load(timeout=0.05)
        assert await cs.play("greeting", wait=0.05) is False
        assert await cs.play("hold") is False
        assert await cs.play("ambience") is False
        assert cs.ids() == {"greeting": "x", "hold": "slow"}
        cs.close()
        await s.hangup()

    asyncio.run(scenario())


# ============================================================ agent call with sounds (1.9)
GREETING_LEVEL = 8000


def sound_files():
    return {
        "greet": make_wav(0.3, 16000, 1, 2, GREETING_LEVEL),
        "close": make_wav(0.3, 8000, 1, 2, 7000),
        "think": make_wav(2.0, 8000, 1, 2, 6000),
        "office": make_wav(0.5, 8000, 1, 2, 10000),
        "broken": b"this is not audio" * 10,
    }


def with_sounds(m, files, seen):
    def factory(call_id):
        async def fetch(sound_id):
            seen.append((call_id, sound_id))
            return files[sound_id]

        async def close():
            return None

        return fetch, close

    m.deps.sounds_factory = factory
    m.deps.sound_cache = SoundCache()


def test_greeting_thinking_and_closing_sounds_play_on_a_real_phone_call():
    async def scenario():
        fake = FakeProviders(reply="أكيد. مع السلامة. [END_CALL]", tts_delay=1.0)
        a = agent(wait_for_callee=False)
        a["sounds"] = {"greeting": "greet", "thinking": "think", "closing": "close"}
        m, t, api = setup(fake, a, direction="in")
        seen: list = []
        with_sounds(m, sound_files(), seen)
        await t.start(m.attach)
        res = await m.inbound("main", "quectel0", "+966501234567")
        session, link = await t.answer(res["call_id"])
        await until(lambda: voiced(link.sent) > 3)
        first = [f for f in link.sent if f != SILENCE_FRAME][0]
        assert abs(int(samples(first)[100]) - GREETING_LEVEL) < 100  # jingle before the first words
        await until(lambda: not session.playing, timeout=8)
        await say(session)  # the caller asks; the reply is slow (TTS delay) -> thinking sound
        await until(
            lambda: any(e.get("slot") == "thinking" for e in session.events if e["type"] == "sound_played")
        )
        await until(lambda: any(samples(f)[0] == 6000 for f in link.sent))
        await until(lambda: "completed" in api.statuses(res["call_id"]), timeout=10)
        played = [e["slot"] for e in session.events if e.get("type") == "sound_played"]
        assert played[0] == "greeting" and "thinking" in played and played[-1] == "closing"
        assert any(samples(f)[0] == 7000 for f in link.sent)  # the closing sound reached the caller
        assert {sid for _, sid in seen} == {"greet", "think", "close"}  # fetched once each
        await m.close()

    run(scenario())


def test_background_ambience_and_a_broken_sound_on_a_call():
    async def scenario():
        fake = FakeProviders()
        a = agent(wait_for_callee=False)
        a["sounds"] = {"ambience": "office", "ambience_volume": 0.1, "greeting": "broken"}
        m, t, api = setup(fake, a, direction="in")
        with_sounds(m, sound_files(), [])
        await t.start(m.attach)
        res = await m.inbound("main", "quectel0", "+966501234567")
        session, link = await t.answer(res["call_id"])
        await until(lambda: any(e.get("type") == "transcript" for e in session.events))  # still greets
        await until(lambda: any(samples(f)[0] == 1000 for f in link.sent))  # 10 % of the office loop
        await session.remote_hangup()
        await until(lambda: "completed" in api.statuses(res["call_id"]))
        await m.close()

    run(scenario())


# ============================================================ voicemail detection (1.8)
def test_detector_long_greeting_is_a_machine_short_hello_is_not():
    d = VoicemailDetector()
    for _ in range(int(4.4 / 0.02)):
        assert d.feed(LOUD) is None
    v = None
    for _ in range(10):
        v = v or d.feed(LOUD)
    assert v is not None and v.result == "machine" and v.reason == "long_greeting"

    h = VoicemailDetector()
    for _ in range(40):  # "ألو؟" 0.8 s
        h.feed(LOUD)
    for _ in range(60):
        h.feed(SILENCE_FRAME)
    assert h.machine is None and h.human_hint is not None and h.segments[0] == pytest.approx(0.8, abs=0.05)
    # Breaths shorter than the gap don't split a voicemail greeting into "hello"s.
    b = VoicemailDetector()
    verdict = None
    for _ in range(12):
        for _ in range(25):
            verdict = verdict or b.feed(LOUD)
        for _ in range(10):
            verdict = verdict or b.feed(SILENCE_FRAME)
    assert verdict is not None and verdict.reason == "long_greeting"


def test_detector_keywords_arabic_and_english_and_the_window():
    assert keyword("الرجاءُ تَرْكُ رِسالة بعد سماع الصافرة") is not None
    assert keyword("الهاتف المطلوب مغلق أو خارج نطاق التغطية") is not None
    assert keyword("عفواً، الرقم الذي طلبته غير موجود في الخدمة") is not None
    assert keyword("Hi, you've reached Sara. Please LEAVE A MESSAGE after the tone.") is not None
    assert keyword("The number you have dialed is not reachable") is not None
    assert keyword("ألو مين معي؟") is None and keyword("hello? who is this") is None
    assert normalize("إِلى  الرسالة!") == "الي الرساله"
    d = VoicemailDetector(AmdConfig(window_s=1.0))
    assert d.text("leave a message").result == "machine"
    late = VoicemailDetector(AmdConfig(window_s=1.0))
    for _ in range(60):
        late.feed(SILENCE_FRAME)
    assert late.text("leave a message") is None  # after the window: never judged


class VmApi(FakeApi):
    def __init__(self, agent_cfg, voicemail: dict):
        super().__init__(agent_cfg, "out")
        self.voicemail = voicemail

    async def context(self, call_id):
        ctx = await super().context(call_id)
        return {**ctx, "voicemail": self.voicemail}


def vm_setup(fake, voicemail):
    m, t, api = setup(fake, agent(wait_for_callee=True))
    vm_api = VmApi(api.agent_cfg, voicemail)
    m.api = vm_api
    return m, t, vm_api


def finals(api, call_id):
    return [
        (s, f) for c, s, f in api.events if c == call_id and s not in ("dialing", "ringing", "in_progress")
    ]


def test_long_voicemail_greeting_hangs_up_and_reports_voicemail():
    async def scenario():
        fake = FakeProviders(transcript="")
        m, t, api = vm_setup(fake, {"detect": True, "action": "hangup", "message": "x"})
        call_id, session, link = await dial(m, t, api)
        for _ in range(260):  # 5.2 s of an unbroken greeting
            await session.on_audio(LOUD)
            await asyncio.sleep(0.001)
            if session.ended.is_set():
                break
        await until(lambda: finals(api, call_id))
        [(status, f)] = finals(api, call_id)
        assert status == "voicemail" and f["end_reason"] == "voicemail_hangup" and f["hangup_by"] == "ai"
        assert voiced(link.sent) == 0  # the AI never spoke to the machine
        assert any("voicemail detected (long_greeting)" in x["text"] for x in f["transcript"])
        await m.close()

    run(scenario())


def test_voicemail_keyword_leaves_the_short_message_after_the_beep():
    async def scenario():
        fake = FakeProviders(transcript="الرجاء ترك رسالة بعد سماع الصافرة", reply="لا يجب أن يقال")
        message = "معك المساعد الرقمي لشركة نداء. بنعاود الاتصال إن شاء الله."
        m, t, api = vm_setup(fake, {"detect": True, "action": "message", "message": message})
        call_id, session, link = await dial(m, t, api)
        await say(session, loud_frames=50, quiet_frames=45)  # 1 s greeting, then a pause
        await until(lambda: any(e.get("type") == "voicemail" for e in session.events))
        assert not session.ended.is_set()  # waits for the beep before speaking
        for _ in range(60):  # 1.2 s of quiet after the beep
            await session.on_audio(SILENCE_FRAME)
            await asyncio.sleep(0.002)
        await until(lambda: finals(api, call_id), timeout=10)
        [(status, f)] = finals(api, call_id)
        assert status == "voicemail" and f["end_reason"] == "voicemail_message"
        said = [x["text"] for x in f["transcript"] if x["role"] == "agent"]
        assert said[-1] == message and "لا يجب أن يقال" not in said
        assert any(c[0] == "tts" and c[3] == message for c in fake.calls)
        assert not [c for c in fake.calls if c[0] == "llm"]  # the AI never replied to the machine
        assert voiced(link.sent) > 0  # the message was played on the line
        await m.close()

    run(scenario())


def test_voicemail_found_while_the_greeting_still_plays_still_leaves_the_message():
    """Regression (flaky before): the greeting was still on the line when the machine was found.
    Flushing it used to look like "the goodbye finished" to the engine, which then hung up as
    `completed` before the message was left."""

    async def scenario():
        fake = FakeProviders(transcript="الرجاء ترك رسالة بعد سماع الصافرة", tts_chunks=40)
        message = "بنعاود الاتصال إن شاء الله."
        cfg = agent(wait_for_callee=True)
        cfg["greeting"] = "السلام عليكم، معك سارة من شركة نداء. " * 4
        m, t, api = setup(fake, cfg)
        vm_api = VmApi(api.agent_cfg, {"detect": True, "action": "message", "message": message})
        m.api = vm_api
        call_id, session, _ = await dial(m, t, vm_api)
        await say(session, loud_frames=50, quiet_frames=45)
        await until(lambda: any(e.get("type") == "voicemail" for e in session.events))
        for _ in range(60):
            await session.on_audio(SILENCE_FRAME)
            await asyncio.sleep(0.002)
        await until(lambda: finals(vm_api, call_id), timeout=10)
        [(status, f)] = finals(vm_api, call_id)
        assert status == "voicemail" and f["end_reason"] == "voicemail_message", f["end_reason"]
        assert [x["text"] for x in f["transcript"] if x["role"] == "agent"][-1] == message
        await m.close()

    for _ in range(3):
        run(scenario())


def test_a_person_saying_hello_is_not_voicemail_and_retry_action_is_reported():
    async def scenario():
        fake = FakeProviders(transcript="كم السعر؟", reply="مية ريال. مع السلامة. [END_CALL]")
        m, t, api = vm_setup(fake, {"detect": True, "action": "retry", "message": ""})
        call_id, session, link = await dial(m, t, api)
        await say(session)  # "ألو؟"
        await until(lambda: any(x["role"] == "agent" for x in session.transcript))
        await until(lambda: not session.playing)
        await say(session)
        await until(lambda: finals(api, call_id), timeout=10)
        [(status, f)] = finals(api, call_id)
        assert status == "completed" and f["end_reason"] == "completed"
        await m.close()

        # The same campaign reaching a network announcement: hang up, report voicemail (API retries).
        fake2 = FakeProviders(transcript="The number you have dialed is switched off")
        m2, t2, api2 = vm_setup(fake2, {"detect": True, "action": "retry", "message": ""})
        call2, session2, _ = await dial(m2, t2, api2)
        await say(session2, loud_frames=60, quiet_frames=45)
        await until(lambda: finals(api2, call2), timeout=10)
        [(status2, f2)] = finals(api2, call2)
        assert status2 == "voicemail" and f2["end_reason"] == "voicemail_retry"
        await m2.close()

    run(scenario())


def test_detection_off_or_inbound_never_checks_for_voicemail():
    async def scenario():
        fake = FakeProviders(transcript="")
        m, t, api = vm_setup(fake, {"detect": False, "action": "hangup"})
        call_id, session, _ = await dial(m, t, api)
        for _ in range(260):
            await session.on_audio(LOUD)
            await asyncio.sleep(0.001)
        await session.remote_hangup()
        await until(lambda: finals(api, call_id))
        assert finals(api, call_id)[0][0] == "completed"
        await m.close()

    run(scenario())


def test_watchdog_hangup_of_an_unknown_call_still_frees_the_channel():
    async def scenario():
        fake = FakeProviders()
        m, t, api = setup(fake, agent())
        await t.start(m.attach)
        unknown = str(uuid.uuid4())
        assert await m.hangup(unknown, "manual") is False
        assert await m.hangup(unknown, "watchdog") is True
        assert t.hung_up == [unknown]
        assert m.status()["calls"] == []
        await m.close()

    run(scenario())
