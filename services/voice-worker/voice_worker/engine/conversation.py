"""The conversation engine: one live call (or browser test) from hello to goodbye.

Two modes, chosen at start and switched at runtime if a provider dies:

* realtime: Gemini Live (primary) or OpenAI Realtime, speech-to-speech, lowest latency.
* pipeline: STT (Groq Whisper...) -> LLM (Gemini/Groq/OpenRouter...) -> TTS (Cartesia/ElevenLabs/...).

Every provider call goes through `KeyedCaller`, i.e. the API's key_manager: keys rotate, providers
fall back, usage is metered. If everything fails the caller hears a polite apology, never dead air.

The engine is transport-agnostic: it talks to an `EngineIO` (play audio, flush audio, send an event,
hang up). The Pipecat processor in `voice_worker.pipecat_app` is the production IO; tests use fakes.
"""

import asyncio
import contextlib
import logging
import random
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from voice_worker.engine import dialect as dialects
from voice_worker.engine.speech import (
    FALLBACK_SORRY,
    FILLERS,
    REPROMPTS,
    SILENCE_GOODBYE,
    FillerPicker,
    SentenceChunker,
    detect_lang,
    silence,
)
from voice_worker.engine.turns import Action, State, TurnConfig, TurnController
from voice_worker.errors import AllProvidersFailed, ProviderError
from voice_worker.keys import CallResult, KeyedCaller
from voice_worker.providers import llm, realtime, stt, tts
from voice_worker.providers.http import prime

log = logging.getLogger("nida.voice")

IN_RATE = 16000
OUT_RATE = 24000
MIN_TURN_BYTES = int(IN_RATE * 2 * 0.25)  # ignore blips shorter than 250 ms
PREROLL_FRAMES = 15  # ~300 ms of 20 ms frames kept from before the VAD fired


class EngineIO(Protocol):
    async def play(self, pcm: bytes) -> None: ...

    async def flush(self) -> None: ...

    async def event(self, data: dict) -> None: ...

    async def hang_up(self) -> None: ...


class Knowledge(Protocol):
    async def search(self, query: str) -> dict: ...


class NoKnowledge:
    async def search(self, query: str) -> dict:
        return {"block": "", "results": []}


@dataclass
class Providers:
    """Provider entry points; tests swap in fakes."""

    stt: Callable = stt.transcribe
    llm: Callable = llm.stream_chat
    tts: Callable = tts.synthesize
    realtime: Callable = realtime.connect
    stock_voices: dict = field(default_factory=lambda: dict(tts.STOCK_DEFAULT_VOICE))


class ConversationEngine:
    def __init__(
        self,
        agent: dict,
        keys: KeyedCaller,
        io: EngineIO,
        knowledge: Knowledge | None = None,
        providers: Providers | None = None,
        clock: Callable[[], float] = time.monotonic,
        playback_events: bool = False,
        tick_seconds: float = 0.1,
        tools=None,
        warm_fillers: bool = False,
    ):
        self.agent = agent
        # Phase 3 call tools (agent_tools.CallTools): book_meeting, find_free_slots, send_whatsapp.
        self.tools = tools
        self.keys = keys
        self.io = io
        self.knowledge = knowledge or NoKnowledge()
        self.p = providers or Providers()
        self.clock = clock
        # True when the transport tells us when audio actually stops playing (Pipecat).
        self.playback_events = playback_events
        self.tick_seconds = tick_seconds
        b = agent.get("behaviour", {})
        self.turns = TurnController(
            TurnConfig(
                wait_for_callee=b.get("wait_for_callee", True),
                barge_in=b.get("barge_in", True),
                # Phone: the caller must talk ~0.35 s over the AI to stop it ("اها" doesn't).
                barge_in_min_s=float(b.get("barge_in_min_ms", 0)) / 1000,
                filler_after_s=float(b.get("filler_after_ms", 800)) / 1000,
                # A linked "thinking" sound plays on a slow reply even with spoken fillers off (1.9).
                fillers=bool(b.get("fillers", True) or (agent.get("sounds") or {}).get("thinking")),
                silence_timeout_s=float(b.get("silence_timeout_s", 7)),
                max_silence_prompts=int(b.get("max_silence_prompts", 2)),
            ),
            clock,
        )
        self.voice = agent.get("voice") or {}
        self.sounds = agent.get("sounds") or {}
        self.lang = (agent.get("languages") or ["ar"])[0]
        self.history: list[dict] = []
        self.fillers = FillerPicker(b.get("filler_phrases") or [])
        self.mode = "pipeline"
        self.rt = None
        self.rt_provider = ""
        self._rt_task: asyncio.Task | None = None
        self._audio = bytearray()
        self._preroll: deque[bytes] = deque(maxlen=PREROLL_FRAMES)
        self._last_turn_audio = b""
        self._pending_text: str | None = None
        self._carry_text = ""
        self._tasks: set[asyncio.Task] = set()
        self._reply_task: asyncio.Task | None = None
        self._ticker: asyncio.Task | None = None
        self._speak_lock = asyncio.Lock()
        self._turn_audio_started = False
        self._playing = False
        self._producing = 0
        self._closed = False
        # Set by stop_talking(): the phone handler (voicemail) now runs the call. The engine keeps
        # playing what it is asked to say but takes no turn actions of its own, so a greeting that
        # stops playing can no longer end the call as "completed" behind the handler's back.
        self._held = False
        self._last_state: State | None = None
        self._started_at = clock()
        self.max_seconds = float(agent.get("max_session_seconds", 15 * 60))
        self.tts_chain = self._tts_chain()
        # Phase 4 (1.15): first-reply latency = caller stops speaking -> first AI audio, per reply.
        self.reply_latencies_ms: list[int] = []
        self.first_greeting_ms: int | None = None
        self._user_stop_at: float | None = None
        # Phase 4 (1.7): dialect mirror switches to a matching dialect voice (pipeline mode).
        self.dialect_mirror = bool(b.get("dialect_mirror"))
        self.dialect_voices: dict = dict(agent.get("dialect_voices") or {})
        self.dialect: str | None = None
        self._heard = ""
        # Barge-in confirmation: what the caller says while talking over the AI (kept for their turn).
        self._overlap_buf: bytearray | None = None
        # Fillers are synthesized once at the start, so "امم…" plays at once instead of waiting for TTS,
        # and never on two replies in a row (sounds less robotic).
        self.warm_fillers = warm_fillers
        self._filler_pcm: dict[str, bytes] = {}
        self._turn_no = 0
        self._filler_turn = -10

    # ------------------------------------------------------------------ setup
    def _tts_chain(self) -> list[tuple[str, str]]:
        """(provider, voice) in fallback order. A provider is only usable with a voice it knows."""
        chain: list[tuple[str, str]] = []
        fallback_voices = dict(self.voice.get("fallback_voices") or {})
        first = self.voice.get("tts_provider") or ""
        if first:
            chain.append((first, self.voice.get("tts_voice") or self.p.stock_voices.get(first, "")))
        for provider in list(self.agent.get("tts_order") or []) + list(fallback_voices):
            if any(provider == p for p, _ in chain):
                continue
            v = fallback_voices.get(provider) or self.p.stock_voices.get(provider, "")
            if v:
                chain.append((provider, v))
        return [(p, v) for p, v in chain if v]

    def _llm_order(self) -> list[str] | None:
        order = list(self.agent.get("llm_order") or [])
        preferred = self.voice.get("llm_provider") or ""
        if preferred:
            order = [preferred] + [p for p in order if p != preferred]
        return order or None

    def _realtime_order(self) -> list[str] | None:
        order = list(self.agent.get("realtime_order") or [])
        preferred = self.voice.get("realtime_provider") or ""
        if preferred:
            order = [preferred] + [p for p in order if p != preferred]
        return order or None

    async def start(self) -> None:
        await self.io.event(
            {"type": "ready", "agent": self.agent.get("agent_name", ""), "version": self.agent.get("version")}
        )
        if self.voice.get("mode", "auto") in ("auto", "realtime"):
            await self._connect_realtime()
        if self.mode == "pipeline":
            await self.io.event(
                {
                    "type": "mode",
                    "mode": "pipeline",
                    "reason": "configured"
                    if self.voice.get("mode") == "pipeline"
                    else "realtime_unavailable",
                }
            )
        await self._handle(self.turns.start())
        self._ticker = asyncio.create_task(self._tick_loop())
        if (
            self.warm_fillers
            and self.mode == "pipeline"
            and self.turns.cfg.fillers
            and not self.sounds.get("thinking")
        ):
            self._spawn(self._warm_fillers())

    async def _connect_realtime(self) -> None:
        prompt = self.agent.get("system_prompt", "")
        preferred = self.voice.get("realtime_provider") or ""

        async def call(provider: str, key: str, config: dict) -> CallResult:
            voice = self.voice.get("realtime_voice") if provider == preferred else ""
            setup = realtime.RealtimeSetup(system_prompt=prompt, voice=voice or "", language=self.lang)
            if self.tools is not None:
                setup.tools = [*setup.tools, *self.tools.specs]
            session = await self.p.realtime(provider, key, config, setup)
            return CallResult(value=session, units=1, unit_type="sessions")

        try:
            res = await self.keys.arun(
                "realtime", call, operation="realtime_connect", providers=self._realtime_order(), timeout=10
            )
        except (AllProvidersFailed, ProviderError) as exc:
            log.info("realtime unavailable, using pipeline: %s", exc)
            return
        self.rt, self.rt_provider, self.mode = res.value, res.provider, "realtime"
        await self.io.event(
            {"type": "mode", "mode": "realtime", "provider": res.provider, "fallback": bool(res.attempts)}
        )
        self._rt_task = asyncio.create_task(self._realtime_loop())

    # ------------------------------------------------------------------ inputs
    async def on_audio(self, pcm: bytes) -> None:
        if self._closed:
            return
        if self.mode == "realtime" and self.rt is not None:
            try:
                await self.rt.send_audio(pcm)
            except Exception:  # noqa: BLE001 - provider died mid-call
                await self._realtime_failed()
            return
        self._preroll.append(pcm)
        if self.turns.state == State.USER_SPEAKING:
            self._audio += pcm
        elif self._overlap_buf is not None:
            self._overlap_buf += pcm

    async def on_user_started(self) -> None:
        if self._closed:
            return
        self._user_stop_at = None
        was_speaking = self.turns.state == State.SPEAKING
        if self.turns.state != State.USER_SPEAKING:
            self._audio = bytearray(b"".join(self._preroll))  # keep the first syllable
        await self._handle(self.turns.user_started())
        if was_speaking and self.turns.overlapping:
            self._overlap_buf = bytearray(b"".join(self._preroll))

    async def on_user_stopped(self) -> None:
        if self._closed:
            return
        self._user_stop_at = self.clock()
        overlapping = self.turns.overlapping
        await self._handle(self.turns.user_stopped())
        if overlapping and not self.turns.overlapping and self.turns.state == State.SPEAKING:
            self._overlap_buf = None  # a backchannel ("اها", "ok"): the AI keeps talking
            self._user_stop_at = None
            await self.io.event({"type": "backchannel"})

    async def on_user_text(self, text: str) -> None:
        text = (text or "").strip()[:2000]
        if not text or self._closed:
            return
        self._user_stop_at = self.clock()
        if self.mode == "realtime" and self.rt is not None:
            await self._handle(self.turns.user_started())
            self.turns.user_stopped()
            await self.io.event({"type": "transcript", "role": "user", "text": text})
            self.history.append({"role": "user", "content": text})
            await self.rt.send_text(text)
            return
        self._pending_text = text
        await self._handle(self.turns.user_text())

    async def on_bot_started(self) -> None:
        self._playing = True

    async def on_bot_stopped(self) -> None:
        self._playing = False
        if not self._producing:
            await self._handle(self.turns.bot_stopped())
            self.turns.touch()
            if self.turns.state == State.USER_SPEAKING and self._overlap_buf is not None:
                self._audio, self._overlap_buf = self._overlap_buf, None  # they kept talking: their turn

    async def hang_up(self, reason: str = "user") -> None:
        if self._closed:
            return
        self._closed = True
        for t in list(self._tasks) + [self._reply_task, self._ticker, self._rt_task]:
            if t and t is not asyncio.current_task() and not t.done():
                t.cancel()
        if self.rt is not None:
            await self.rt.close()
        await self.io.event({"type": "ended", "reason": reason})
        await self.io.hang_up()

    # ------------------------------------------------------------------ outside control (phone)
    async def stop_talking(self) -> None:
        """Stop everything the AI is saying or preparing, and stop reacting (voicemail detected)."""
        self._held = True
        self.turns.ending = True
        await self._cancel_reply()
        for t in list(self._tasks):
            if t is not asyncio.current_task() and not t.done():
                t.cancel()
        if self._ticker and not self._ticker.done():
            self._ticker.cancel()
        if self.rt is not None:
            with contextlib.suppress(Exception):
                await self.rt.interrupt()
        await self.io.flush()
        self._playing = False

    async def say_line(self, text: str, timeout: float = 30.0) -> bool:
        """Speak one fixed line (e.g. the voicemail message) and return when its audio is produced.
        Pipeline TTS first; with live voice only, the realtime model is asked to say it verbatim."""
        text = (text or "").strip()
        if not text or self._closed:
            return False
        await self.io.event({"type": "transcript", "role": "assistant", "text": text})
        try:
            await asyncio.wait_for(self._say_sentences([text], []), timeout)
            return True
        except (AllProvidersFailed, ProviderError, TimeoutError):
            pass
        if self.rt is not None:
            with contextlib.suppress(Exception):
                await self.rt.send_text(f"(Say exactly this, then stop talking: {text})")
                return True
        return False

    # ------------------------------------------------------------------ the brain
    async def _handle(self, actions: list[Action]) -> None:
        if self._held:
            return  # the phone handler owns the call now (see stop_talking)
        for action in actions:
            if self.mode == "realtime":
                await self._handle_realtime(action)
                continue
            if action == Action.GREET:
                self._spawn(self._utterance(self.agent.get("greeting", ""), slot="greeting"))
            elif action == Action.RESPOND:
                audio, self._audio = bytes(self._audio), bytearray()
                text, self._pending_text = self._pending_text, None
                self._last_turn_audio = audio
                self._reply_task = self._spawn(self._respond(audio, text))
            elif action == Action.INTERRUPT:
                if self._overlap_buf is not None:  # confirmed barge-in: keep what they said so far
                    self._audio, self._overlap_buf = self._overlap_buf, None
                await self._barge_in()
            elif action == Action.CANCEL_RESPONSE:
                await self._cancel_reply()
                self._audio = bytearray(self._last_turn_audio) + self._audio  # keep what they said so far
            elif action == Action.FILLER:
                self._spawn(self._filler())
            elif action == Action.REPROMPT:
                self._spawn(self._utterance(random.choice(REPROMPTS[self.lang])))  # noqa: S311
            elif action == Action.CLOSE:
                text = (
                    SILENCE_GOODBYE[self.lang]
                    if self.turns.silence_prompts
                    else self.agent.get("closing", "")
                )
                self._spawn(self._utterance(text or SILENCE_GOODBYE[self.lang], slot="closing"))
            elif action == Action.HANG_UP:
                self._spawn(self.hang_up("completed"))

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _tick_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(self.tick_seconds)
            if self._playing:
                self.turns.touch()  # silence only counts once the AI has finished talking
            if self.clock() - self._started_at > self.max_seconds and not self.turns.ending:
                await self._handle(self.turns.request_close())
            await self._handle(self.turns.tick())
            if self.turns.state != self._last_state:
                self._last_state = self.turns.state
                await self.io.event({"type": "state", "state": self.turns.state.value})

    async def _cancel_reply(self) -> None:
        if self._reply_task and not self._reply_task.done():
            self._reply_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reply_task

    async def _barge_in(self) -> None:
        """The caller spoke over the AI: stop talking immediately."""
        await self._cancel_reply()
        for t in list(self._tasks):
            if t is not asyncio.current_task() and not t.done():
                t.cancel()
        await self.io.flush()
        self._playing = False
        await self.io.event({"type": "interrupted"})

    # ------------------------------------------------------------------ speaking
    async def _out(self, pcm: bytes) -> None:
        if not self._turn_audio_started:
            self._turn_audio_started = True
            self.turns.bot_audio_started()
            await self._mark_first_audio()
        await self.io.play(pcm)

    # ------------------------------------------------------------------ Phase 4 meters
    async def _mark_first_audio(self) -> None:
        """First AI audio of a turn: record how long the caller waited after they stopped speaking."""
        now = self.clock()
        if self._user_stop_at is not None:
            ms = int((now - self._user_stop_at) * 1000)
            self._user_stop_at = None
            if self.first_greeting_ms is None:
                self.first_greeting_ms = ms
            else:
                self.reply_latencies_ms.append(ms)
            await self.io.event({"type": "latency", "ms": ms})
        elif self.first_greeting_ms is None:
            self.first_greeting_ms = int((now - self._started_at) * 1000)

    def _hear(self, text: str) -> None:
        """Dialect mirror: after enough clear cues, speak with that dialect's voice (pipeline TTS)."""
        if not self.dialect_mirror or self.dialect:
            return
        self._heard = f"{self._heard} {text}"[-2000:]
        found = dialects.detect(self._heard)
        if not found:
            return
        self.dialect = found
        target = self.dialect_voices.get(found)
        if target and target.get("provider") and target.get("voice") and self.mode == "pipeline":
            self.voice = {**self.voice, "tts_provider": target["provider"], "tts_voice": target["voice"]}
            self.tts_chain = self._tts_chain()
            self._spawn(self.io.event({"type": "dialect", "dialect": found, "voice": target["voice"]}))

    def metrics(self) -> dict:
        """What the call reports at the end (`POST /internal/smart/calls/{id}/metrics`)."""
        return {
            "latencies_ms": list(self.reply_latencies_ms),
            "first_greeting_ms": self.first_greeting_ms,
            "mode": self.mode,
            "provider": self.rt_provider
            if self.mode == "realtime"
            else (self.tts_chain[0][0] if self.tts_chain else ""),
            "dialect": self.dialect,
        }

    async def _speak(self, text: str) -> None:
        """Synthesize one sentence with the TTS fallback chain and play it."""
        voices = dict(self.tts_chain)
        if not voices:
            raise AllProvidersFailed("tts", [])
        speed = float(self.voice.get("speed") or 1.0)

        async def call(provider: str, key: str, config: dict) -> CallResult:
            stream = await prime(self.p.tts(provider, key, config, text, voices[provider], speed, OUT_RATE))
            return CallResult(value=stream, units=len(text), unit_type="chars")

        res = await self.keys.arun("tts", call, operation="tts", providers=list(voices))
        if res.attempts:
            await self.io.event({"type": "fallback", "capability": "tts", "provider": res.provider})
        async for pcm in res.value:  # type: ignore[union-attr]
            await self._out(pcm)

    async def _say_sentences(self, sentences: list[str], spoken: list[str]) -> None:
        for s in sentences:
            async with self._speak_lock:
                await self._speak(s)
                await self._out(silence(random.randint(120, 220), OUT_RATE))  # noqa: S311 - natural pause
            spoken.append(s)

    async def _utterance(self, text: str, slot: str = "") -> None:
        """Greeting / re-prompt / goodbye: a fixed line, no LLM."""
        self._producing += 1
        self._turn_audio_started = False
        try:
            if slot and self.sounds.get(slot):
                await self.io.event({"type": "sound", "slot": slot, "sound_id": self.sounds[slot]})
            if text:
                await self.io.event({"type": "transcript", "role": "assistant", "text": text})
                self.history.append({"role": "assistant", "content": text})
                try:
                    await self._say_sentences([text], [])
                except (AllProvidersFailed, ProviderError):
                    await self.io.event({"type": "error", "code": "no_voice_provider"})
        finally:
            self._producing -= 1
        await self._finish(False)

    async def _filler(self) -> None:
        if self.sounds.get("thinking"):
            await self.io.event({"type": "sound", "slot": "thinking", "sound_id": self.sounds["thinking"]})
            return
        if self._speak_lock.locked() or self._turn_no - self._filler_turn < 2:
            return
        self._filler_turn = self._turn_no
        text = self.fillers.pick(self.lang)
        await self.io.event({"type": "filler", "text": text})
        async with self._speak_lock:
            cached = self._filler_pcm.get(text)
            if cached:
                await self._out(cached)
                return
            with contextlib.suppress(AllProvidersFailed, ProviderError):
                await self._speak(text)

    async def _synth(self, text: str) -> bytes:
        """One line to PCM (24 kHz) without playing it (filler cache)."""
        voices = dict(self.tts_chain)
        if not voices:
            return b""
        speed = float(self.voice.get("speed") or 1.0)

        async def call(provider: str, key: str, config: dict) -> CallResult:
            stream = await prime(self.p.tts(provider, key, config, text, voices[provider], speed, OUT_RATE))
            return CallResult(value=stream, units=len(text), unit_type="chars")

        res = await self.keys.arun("tts", call, operation="tts_filler", providers=list(voices))
        return b"".join([chunk async for chunk in res.value])  # type: ignore[union-attr]

    async def _warm_fillers(self) -> None:
        for text in list(self.fillers.custom or FILLERS.get(self.lang, FILLERS["ar"])):
            if self._closed:
                return
            with contextlib.suppress(Exception):  # no TTS now: the filler is synthesized when needed
                pcm = await asyncio.wait_for(self._synth(text), 10)
                if pcm:
                    self._filler_pcm[text] = pcm

    async def _finish(self, end_call: bool) -> None:
        await self._handle(self.turns.response_done(end_call))
        if not self._producing and (not self.playback_events or not self._playing):
            await self._handle(self.turns.bot_stopped())

    # ------------------------------------------------------------------ pipeline reply
    async def transcribe(self, audio: bytes) -> str:
        """Speech-to-text for one caller turn through the org's STT chain (also used while a human
        has taken over a phone call, for the transcript and shadow mode)."""
        return await self._transcribe(audio)

    async def _transcribe(self, audio: bytes) -> str:
        langs = self.agent.get("languages") or ["ar"]
        hint = langs[0] if len(langs) == 1 else ""

        async def call(provider: str, key: str, config: dict) -> CallResult:
            text = await self.p.stt(provider, key, config, audio, IN_RATE, hint)
            return CallResult(value=text, units=len(audio) / (IN_RATE * 2), unit_type="seconds")

        res = await self.keys.arun("stt", call, operation="stt")
        return str(res.value or "").strip()

    async def _llm_stream(self, messages: list[dict]):
        preferred, model = self.voice.get("llm_provider") or "", self.voice.get("llm_model") or ""

        async def call(provider: str, key: str, config: dict) -> CallResult:
            if model and provider == preferred:
                config = {**config, "model": model}
            stream = await prime(self.p.llm(provider, key, config, messages))
            return CallResult(value=stream, unit_type="tokens")

        res = await self.keys.arun("llm", call, operation="llm_stream", providers=self._llm_order())
        if res.attempts:
            await self.io.event({"type": "fallback", "capability": "llm", "provider": res.provider})
        return res.value

    async def _respond(self, audio: bytes, text: str | None) -> None:
        self._turn_no += 1
        self._producing += 1
        self._turn_audio_started = False
        spoken: list[str] = []
        end_call = False
        cancelled = False
        try:
            if text is None:
                if len(audio) < MIN_TURN_BYTES:
                    return
                text = await self._transcribe(audio)
            text = f"{self._carry_text} {text}".strip()
            self._carry_text = ""
            if not text:
                return
            await self.io.event({"type": "transcript", "role": "user", "text": text})
            self.lang = detect_lang(text, self.lang)
            self._hear(text)
            found = {"block": "", "results": []}
            with contextlib.suppress(Exception):
                found = await asyncio.wait_for(self.knowledge.search(text), 1.5)
            if found.get("results"):
                await self.io.event(
                    {"type": "knowledge", "titles": [r.get("title", "") for r in found["results"]]}
                )
            system = self.agent.get("system_prompt", "")
            if found.get("block"):
                system += "\n\n" + found["block"]
            self.history.append({"role": "user", "content": text})
            messages = [{"role": "system", "content": system}] + self.history[-30:]
            stream = await self._llm_stream(messages)
            chunker = SentenceChunker(end_token=self.agent.get("end_token", "[END_CALL]"))
            async for token in stream:
                await self._say_sentences(chunker.feed(token), spoken)
            await self._say_sentences(chunker.flush(), spoken)
            end_call = chunker.saw_end
            reply = " ".join(spoken)
            self.history.append({"role": "assistant", "content": reply})
            await self.io.event(
                {"type": "transcript", "role": "assistant", "text": reply, "end_call": end_call}
            )
        except asyncio.CancelledError:
            cancelled = True
            if spoken:  # the caller interrupted: remember only what was actually said
                self.history.append({"role": "assistant", "content": " ".join(spoken) + " …"})
            raise
        except (AllProvidersFailed, ProviderError) as exc:
            log.warning("reply failed: %s", exc)
            await self.io.event({"type": "error", "code": "no_ai_provider"})
            end_call = True
            with contextlib.suppress(AllProvidersFailed, ProviderError):
                await self._say_sentences([FALLBACK_SORRY[self.lang]], spoken)
        finally:
            self._producing -= 1
            if not cancelled:
                await self._finish(end_call)

    # ------------------------------------------------------------------ realtime mode
    async def _handle_realtime(self, action: Action) -> None:
        rt = self.rt
        if rt is None:
            return
        if action == Action.GREET:
            if self.sounds.get("greeting"):
                await self.io.event(
                    {"type": "sound", "slot": "greeting", "sound_id": self.sounds["greeting"]}
                )
            await rt.send_text("(The call is connected. Greet the caller now, exactly as instructed.)")
        elif action == Action.INTERRUPT:
            await self.io.flush()
            await rt.interrupt()
            await self.io.event({"type": "interrupted"})
        elif action == Action.FILLER and self.sounds.get("thinking"):
            await self.io.event({"type": "sound", "slot": "thinking", "sound_id": self.sounds["thinking"]})
        elif action == Action.REPROMPT:
            await rt.send_text(
                "(The caller has been silent. Gently check, in one short sentence, if they can hear you.)"
            )
        elif action == Action.CLOSE:
            await rt.send_text("(Say a short, polite goodbye now, then call end_call.)")
            self._spawn(self._hang_up_later(10))
        elif action == Action.HANG_UP:
            self._spawn(self.hang_up("completed"))

    async def _hang_up_later(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        await self.hang_up("completed")

    async def _realtime_loop(self) -> None:
        rt = self.rt
        try:
            async for ev in rt.events():
                if self._closed:
                    return
                if ev.kind == "audio":
                    if not self._turn_audio_started:
                        self._turn_audio_started = True
                        self.turns.bot_audio_started()
                        await self._mark_first_audio()
                    await self.io.play(ev.audio)
                elif ev.kind == "interrupted":
                    await self.io.flush()
                elif ev.kind == "user_text" and ev.text.strip():
                    self.lang = detect_lang(ev.text, self.lang)
                    self._hear(ev.text)
                    self.history.append({"role": "user", "content": ev.text})
                    await self.io.event({"type": "transcript", "role": "user", "text": ev.text})
                elif ev.kind == "bot_text" and ev.text.strip():
                    self.history.append({"role": "assistant", "content": ev.text})
                    await self.io.event({"type": "transcript", "role": "assistant", "text": ev.text})
                elif ev.kind == "turn_complete":
                    self._turn_audio_started = False
                    await self._finish(False)
                elif ev.kind == "tool_call":
                    if ev.name == "search_knowledge":
                        found = {"block": "", "results": []}
                        with contextlib.suppress(Exception):
                            found = await asyncio.wait_for(
                                self.knowledge.search(str(ev.args.get("query", ""))), 2
                            )
                        await rt.send_tool_result(
                            ev.call_id, ev.name, {"result": found.get("block") or "No matching knowledge."}
                        )
                    elif ev.name == "end_call":
                        self.turns.ending = True
                        await rt.send_tool_result(ev.call_id, ev.name, {"ok": True})
                        self._spawn(self._hang_up_later(6))
                    elif self.tools is not None and ev.name in self.tools.names:
                        if self.sounds.get("hold"):  # the caller hears hold music while we work
                            await self.io.event(
                                {"type": "sound", "slot": "hold", "sound_id": self.sounds["hold"]}
                            )
                        result: dict = {"ok": False, "error": "unavailable"}
                        with contextlib.suppress(Exception):
                            result = await asyncio.wait_for(self.tools.run(ev.name, dict(ev.args or {})), 9)
                        await self.io.event({"type": "tool", "name": ev.name, "ok": bool(result.get("ok"))})
                        await rt.send_tool_result(ev.call_id, ev.name, result)
                elif ev.kind == "closed":
                    break
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("realtime session error")
        if not self._closed:
            await self._realtime_failed()

    async def _realtime_failed(self) -> None:
        """The live-voice provider died mid-call: carry on with the pipeline (no dead air)."""
        if self.mode != "realtime":
            return
        rt, self.rt, self.mode = self.rt, None, "pipeline"
        if rt is not None:
            with contextlib.suppress(Exception):
                await rt.close()
        await self.io.flush()
        await self.io.event({"type": "mode", "mode": "pipeline", "reason": "realtime_dropped"})
        self.turns.state = State.LISTENING
        self.turns.greeted = True
        self._turn_audio_started = False
