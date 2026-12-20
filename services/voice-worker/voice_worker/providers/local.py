"""Provider-free voice: offline STT / LLM / TTS stand-ins, so a whole call runs with no keys.

Used by the tests (a full phone call from "ألو" to goodbye), and by `VOICE_PROVIDERS=local` to try
the plumbing for real (browser "Talk to it", a SIM Box test call) before any AI key is added:
turn-taking, barge-in, silence handling, sounds, recording and latency all work; the words do not
(the voice is a synthetic hum shaped like speech, the "understanding" is a short script).

* TTS: speech-shaped audio (voiced syllables at ~120-220 Hz with harmonics and a syllable
  envelope), its length follows the text, streamed in 100 ms chunks at any sample rate.
* STT: returns the next line of a script (tests) or a short Arabic placeholder sized to the audio.
* LLM: a tiny scripted Gulf-Arabic dialogue that ends the call politely with the end token.
"""

from __future__ import annotations

import asyncio
import math
import os
import re
from collections import deque
from collections.abc import AsyncIterator

import numpy as np

from voice_worker.engine.conversation import Providers
from voice_worker.errors import ProviderError
from voice_worker.keys import KeyedCaller, Lease

GOODBYE = re.compile(r"(مع السلامة|السلام عليكم ورحمة|باي|bye|goodbye|thank you, bye)", re.I)
REPLIES = {
    "ar": [
        "أهلين، حياك الله. كيف أقدر أخدمك اليوم؟",
        "تمام، فهمت عليك. عندنا مواعيد متاحة بكرة الصبح أو العصر، أيهم يناسبك؟",
        "أبشر، سجلت لك الموعد. فيه شي ثاني أقدر أساعدك فيه؟",
    ],
    "en": [
        "Hi, thanks for taking the call. How can I help you today?",
        "Got it. We have slots tomorrow morning or afternoon, which one suits you?",
        "Done, you're booked. Anything else I can help with?",
    ],
}
CLOSING = {"ar": "الله يسعدك، مع السلامة.", "en": "Thanks, have a great day. Goodbye."}


def enabled() -> bool:
    """VOICE_PROVIDERS=local: every call and browser test uses these stand-ins (no keys, no network)."""
    return os.getenv("VOICE_PROVIDERS", "api").strip().lower() == "local"


def prepare_agent(agent: dict) -> dict:
    """Make sure the agent has a voice the stand-in TTS can 'speak' with, and no live voice."""
    agent = dict(agent)
    agent["tts_order"] = [*(agent.get("tts_order") or []), "local"]
    voice = dict(agent.get("voice") or {})
    voice["mode"] = "pipeline"
    agent["voice"] = voice
    return agent


class LocalKeySource:
    """Hands out a pretend key for whichever provider the engine asks for first (no network)."""

    async def lease(self, capability: str, exclude: list[str], providers: list[str] | None) -> Lease | None:
        if capability == "realtime" or "local" in exclude:
            return None  # no offline live voice: the engine uses the pipeline
        return Lease((providers or ["local"])[0], "local", "", {})

    async def report(self, *args, **kwargs) -> None:
        return None


def local_keys(timeout: float = 20.0) -> KeyedCaller:
    return KeyedCaller(LocalKeySource(), timeout=timeout)


def speechlike(text: str, rate: int, *, seed: int | None = None) -> np.ndarray:
    """Synthetic voiced audio: one ~170 ms syllable per two letters, pitch gliding like speech."""
    letters = max(2, len(re.sub(r"\s+", "", text)))
    syllables = max(1, math.ceil(letters / 2.4))
    rng = np.random.default_rng(seed if seed is not None else len(text))
    out = []
    for i in range(syllables):
        dur = 0.13 + 0.06 * rng.random()
        n = int(rate * dur)
        t = np.arange(n) / rate
        f0 = 150 + 50 * math.sin(i / 2.0) + 20 * rng.random()
        wave = sum((0.6 / k) * np.sin(2 * np.pi * f0 * k * t) for k in (1, 2, 3, 4))
        env = np.sin(np.pi * np.arange(n) / n) ** 0.7
        out.append(wave * env)
        if re.search(r"[،,.!?؟]", text[i * 2 : i * 2 + 3]):
            out.append(np.zeros(int(rate * 0.12)))
    audio = np.concatenate(out) * 9000
    return np.clip(audio, -32768, 32767).astype(np.int16)


class LocalVoice:
    """The three stand-ins, with a script for tests: `heard` lines are what STT "hears" in order."""

    def __init__(self, heard: list[str] | None = None, lang: str = "ar", realtime_delay: float = 0.0):
        self.heard: deque[str] = deque(heard or [])
        self.lang = lang
        self.turn = 0
        self.delay = realtime_delay  # simulate provider latency (seconds) in tests
        self.calls: list[tuple[str, str]] = []

    async def stt(self, provider, key, config, audio: bytes, rate: int, hint: str) -> str:
        self.calls.append(("stt", ""))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.heard:
            return self.heard.popleft()
        seconds = len(audio) / (2 * rate)
        return "نعم" if seconds < 0.8 else "أبغى أحجز موعد لو سمحت"

    async def llm(self, provider, key, config, messages: list[dict]) -> AsyncIterator[str]:
        self.calls.append(("llm", ""))
        last = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        lang = "en" if re.search(r"[A-Za-z]", last) and not re.search(r"[\u0600-\u06FF]", last) else self.lang
        if GOODBYE.search(last) or self.turn >= len(REPLIES[lang]):
            reply = CLOSING[lang] + " [END_CALL]"
        else:
            reply = REPLIES[lang][self.turn]
        self.turn += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        for word in reply.split(" "):
            yield word + " "
            await asyncio.sleep(0)

    async def tts(
        self, provider, key, config, text: str, voice: str, speed: float, rate: int
    ) -> AsyncIterator[bytes]:
        self.calls.append(("tts", text))
        if not text.strip():
            raise ProviderError("bad_request", "empty text")
        if self.delay:
            await asyncio.sleep(self.delay)
        pcm = speechlike(text, rate).tobytes()
        step = rate * 2 // 10  # 100 ms
        for i in range(0, len(pcm), step):
            yield pcm[i : i + step]
            await asyncio.sleep(0)

    async def realtime(self, provider, key, config, setup):
        raise ProviderError("unsupported", "no offline live voice")

    def providers(self) -> Providers:
        return Providers(
            stt=self.stt, llm=self.llm, tts=self.tts, realtime=self.realtime, stock_voices={"local": "local"}
        )
