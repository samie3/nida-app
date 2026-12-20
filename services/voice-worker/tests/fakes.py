"""Fakes for engine tests: providers, transport IO, realtime sessions. No network, no audio device."""

import asyncio

from voice_worker.engine.conversation import ConversationEngine, Providers
from voice_worker.errors import ProviderError
from voice_worker.keys import KeyedCaller, MemoryKeySource
from voice_worker.providers.realtime import RTEvent

CHUNK = b"\x01\x00" * 480  # 20 ms at 24 kHz


class FakeIO:
    def __init__(self):
        self.played: list[bytes] = []
        self.events: list[dict] = []
        self.flushes = 0
        self.hung_up = False

    async def play(self, pcm: bytes) -> None:
        self.played.append(pcm)

    async def flush(self) -> None:
        self.flushes += 1

    async def event(self, data: dict) -> None:
        self.events.append(data)

    async def hang_up(self) -> None:
        self.hung_up = True

    def of(self, kind: str) -> list[dict]:
        return [e for e in self.events if e.get("type") == kind]

    def said(self) -> list[str]:
        return [e["text"] for e in self.of("transcript") if e.get("role") == "assistant"]


class FakeProviders:
    """Configurable fake STT / LLM / TTS / realtime. Records every call."""

    def __init__(
        self,
        reply: str = "أهلاً وسهلاً.",
        transcript: str = "كم السعر؟",
        tts_fail: set[str] | None = None,
        llm_fail_keys: set[str] | None = None,
        tts_chunks: int = 3,
        tts_delay: float = 0.0,
        realtime_fail: bool = True,
        realtime_session=None,
    ):
        self.reply = reply
        self.transcript = transcript
        self.tts_fail = tts_fail or set()
        self.llm_fail_keys = llm_fail_keys or set()
        self.tts_chunks = tts_chunks
        self.tts_delay = tts_delay
        self.realtime_fail = realtime_fail
        self.realtime_session = realtime_session
        self.calls: list[tuple] = []

    async def stt(self, provider, key, config, audio, rate, hint):
        self.calls.append(("stt", provider, key))
        return self.transcript

    async def llm(self, provider, key, config, messages):
        self.calls.append(("llm", provider, key))
        if key in self.llm_fail_keys:
            raise ProviderError("rate_limit", "429", status=429)
        for word in self.reply.split(" "):
            yield word + " "

    async def tts(self, provider, key, config, text, voice, speed, rate):
        self.calls.append(("tts", provider, key, text))
        if provider in self.tts_fail:
            raise ProviderError("server", "500", status=500)
        for _ in range(self.tts_chunks):
            if self.tts_delay:
                await asyncio.sleep(self.tts_delay)
            yield CHUNK

    async def realtime(self, provider, key, config, setup):
        self.calls.append(("realtime", provider, key))
        if self.realtime_fail:
            raise ProviderError("rate_limit", "429", status=429)
        return self.realtime_session

    def providers(self) -> Providers:
        return Providers(
            stt=self.stt,
            llm=self.llm,
            tts=self.tts,
            realtime=self.realtime,
            stock_voices={"azure": "ar-SA-ZariyahNeural"},
        )


class FakeRealtime:
    """A live-voice session that greets, then (optionally) drops the connection."""

    def __init__(self, drop_after_greeting: bool = False):
        self.sent_text: list[str] = []
        self.audio_in = 0
        self.closed = False
        self.queue: asyncio.Queue = asyncio.Queue()
        self.drop_after_greeting = drop_after_greeting

    async def send_audio(self, pcm):
        self.audio_in += 1

    async def send_text(self, text):
        self.sent_text.append(text)
        await self.queue.put(RTEvent("audio", audio=CHUNK))
        await self.queue.put(RTEvent("bot_text", text="مرحبا"))
        await self.queue.put(RTEvent("turn_complete"))
        if self.drop_after_greeting:
            await self.queue.put(RTEvent("closed"))

    async def send_tool_result(self, call_id, name, result):
        pass

    async def interrupt(self):
        pass

    async def events(self):
        while True:
            ev = await self.queue.get()
            yield ev
            if ev.kind == "closed":
                return

    async def close(self):
        self.closed = True


def agent(**behaviour) -> dict:
    b = {
        "wait_for_callee": False,
        "barge_in": True,
        "fillers": False,
        "silence_timeout_s": 30,
        "max_silence_prompts": 2,
        # Tests speak in compressed time (20 ms frames every 2 ms): barge in at once unless a test
        # checks the backchannel rule itself.
        "barge_in_min_ms": 0,
    }
    b.update(behaviour)
    return {
        "org_id": "org",
        "agent_id": "agent",
        "agent_name": "Sara",
        "version": 1,
        "languages": ["ar"],
        "greeting": "السلام عليكم، معك سارة.",
        "closing": "شكراً لك، مع السلامة.",
        "system_prompt": "You are Sara.",
        "behaviour": b,
        "voice": {"mode": "pipeline", "tts_provider": "cartesia", "tts_voice": "v-1"},
        "sounds": {},
        "end_token": "[END_CALL]",
        "tts_order": ["cartesia", "azure"],
    }


def default_keys() -> dict:
    return {
        "realtime": [("gemini", "rt1", "RT-KEY-1")],
        "llm": [
            ("gemini", "llm1", "LLM-KEY-1"),
            ("gemini", "llm2", "LLM-KEY-2"),
            ("groq", "llm3", "LLM-KEY-3"),
        ],
        "stt": [("groq", "stt1", "STT-KEY-1")],
        "tts": [("cartesia", "tts1", "TTS-KEY-1"), ("azure", "tts2", "TTS-KEY-2")],
    }


def make_engine(agent_cfg: dict, fake: FakeProviders, keys: dict | None = None):
    io = FakeIO()
    source = MemoryKeySource(keys or default_keys())
    engine = ConversationEngine(
        agent_cfg, KeyedCaller(source, timeout=2), io, providers=fake.providers(), tick_seconds=0.02
    )
    return engine, io, source


async def wait_for(predicate, timeout: float = 3.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(0.01)


async def speak(engine, frames: int = 20) -> None:
    """The caller says something: VAD start, ~400 ms of audio, VAD stop."""
    await engine.on_user_started()
    for _ in range(frames):
        await engine.on_audio(b"\x10\x00" * 320)  # 20 ms at 16 kHz
    await engine.on_user_stopped()
