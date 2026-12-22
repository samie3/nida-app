"""The AI agent on a real phone call: the "agent" call handler of the phone bridge.

The phone bridge (`voice_worker.telephony`) hands us a `CallSession` (8 kHz audio in/out, hang up,
transcript). We run the very same `ConversationEngine` as the browser "Talk to it" test:

    phone 8 kHz --(VAD + resample to 16 kHz)--> engine --(24 kHz -> 8 kHz)--> phone

* The compiled agent comes with the call context from the API (`context["agent"]`): greeting with
  the AI disclosure / company + reason / recording notice already applied per the compliance flags.
* Outbound calls wait for the customer's "ألو" before greeting (wait-for-caller); inbound calls
  greet at once.
* Barge-in: when the customer talks over the AI, `flush()` drops the queued audio at once.
* The AI hangs up by itself after its goodbye (`[END_CALL]`, silence, or the time limit).
* Every line said goes to `session.add_transcript` ("customer" / "agent"), sent with the final call
  event so the after-call AI can summarise it.
* Phase 3 call tools (`agent_tools.CallTools`): with live voice the AI can look up free times, book a
  meeting and send a WhatsApp message *during* the call. Every tool is one call to the API with this
  call's id, so opt-out, consent and the WhatsApp window are checked there.
* Phase 4 smart upgrades (`voice_worker.smart_api`):
  - at the start the API's smart agent is loaded (A/B variant, Hijri dates, research, referral ask,
    voice per lead, dialect voices); if the API can't give it, the context's agent is used;
  - every provider call is tagged with the call id (cost meter, `ApiKeySource(call_id=...)`);
  - at the end the first-reply latencies are reported (latency meter);
  - while a human has taken over (`session.takeover`, Phase 3.4) the AI is muted and does not
    listen; the customer's lines are still transcribed and, with shadow mode on, the API drafts
    what the AI would have said (`shadow_draft`, logged only, never played).

`install()` registers the handler; `CALL_HANDLER=auto` (default) then uses it for every call.
"""

import asyncio
import contextlib
import logging
from array import array
from collections.abc import Callable
from dataclasses import dataclass, field

from voice_worker.engine.conversation import (
    IN_RATE,
    MIN_TURN_BYTES,
    OUT_RATE,
    ConversationEngine,
    Providers,
)
from voice_worker.telephony import handlers
from voice_worker.telephony.audio import FRAME_MS, PHONE_RATE, Resampler
from voice_worker.telephony.session import CallSession
from voice_worker.telephony.sounds import CallSounds, SoundCache, api_fetcher
from voice_worker.telephony.voicemail import AmdConfig, VoicemailDetector

log = logging.getLogger("nida.phone")

ROLES = {"user": "customer", "assistant": "agent"}


# ---------------------------------------------------------------------- voice activity detection
class EnergyVAD:
    """Tiny loudness-based VAD. Used in tests and when Silero (onnxruntime) is not available."""

    def __init__(self, threshold: int = 500, start_frames: int = 3, stop_frames: int = 20):
        self.threshold, self.start_frames, self.stop_frames = threshold, start_frames, stop_frames
        self.speaking = False
        self._loud = 0
        self._quiet = 0

    async def feed(self, frame: bytes) -> str | None:
        a = array("h")
        a.frombytes(frame[: len(frame) - len(frame) % 2])
        level = (sum(x * x for x in a) / len(a)) ** 0.5 if a else 0
        if level >= self.threshold:
            self._loud, self._quiet = self._loud + 1, 0
        else:
            self._quiet, self._loud = self._quiet + 1, 0
        if not self.speaking and self._loud >= self.start_frames:
            self.speaking = True
            return "start"
        if self.speaking and self._quiet >= self.stop_frames:
            self.speaking = False
            return "stop"
        return None


class SileroVAD:
    """Silero VAD (through Pipecat, BSD-2) on the 8 kHz phone audio, same settings as the browser."""

    def __init__(self):
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.audio.vad.vad_analyzer import VADParams, VADState

        self._quiet = VADState.QUIET
        self._speaking_states = {VADState.SPEAKING, VADState.STOPPING}
        self.analyzer = SileroVADAnalyzer(
            sample_rate=PHONE_RATE, params=VADParams(confidence=0.7, start_secs=0.2, stop_secs=0.7)
        )
        self.analyzer.set_sample_rate(PHONE_RATE)  # Pipecat normally does this on its StartFrame
        self.speaking = False

    async def feed(self, frame: bytes) -> str | None:
        state = await self.analyzer.analyze_audio(frame)
        if not self.speaking and state in self._speaking_states:
            self.speaking = True
            return "start"
        if self.speaking and state == self._quiet:
            self.speaking = False
            return "stop"
        return None


def default_vad():
    try:
        return SileroVAD()
    except Exception as exc:  # noqa: BLE001 - never lose a call over the VAD model
        log.warning("Silero VAD unavailable (%s); using the loudness VAD", exc)
        return EnergyVAD()


# ---------------------------------------------------------------------- engine <-> phone line

import re as _ci_re  # noqa: E402 (kept beside the 2026-12-22 smart-hangup block)

_CI_CONTINUATION_RE = _ci_re.compile(
    r"(?:[?؟]|(?:^|\s)(?:بس|لكن|كم|بكم|وش|ايش|كيف|متى|وين|ممكن|أبغى|ابغى|السعر|العرض|التفاصيل|واتساب)(?:\s|$)|"
    r"\b(?:but|however|wait|how\s+much|price|pricing|details|question|whatsapp|tell\s+me\s+(?:more|about))\b)",
    _ci_re.IGNORECASE,
)
# "ما ابغى" / "ما أبي" (I don't want) is a refusal, not the "أبغى ..." (I want ...) of a question.
_CI_NEGATED_WANT_RE = _ci_re.compile(r"(?:ما|لا|مو|مب)\s*(?:أبغى|ابغى|أبغي|ابغي|أبي|ابي|ودي)(?=\s|$|[،,.!])")
_CI_NOT_INTERESTED_RE = _ci_re.compile(
    r"(?:غير\s*مهتم|مو\s*مهتم|مش\s*مهتم|لست\s*مهتم|ما\s*أبغى|ما\s*ابغى|ما\s*أبي|ما\s*ابي|ما\s*أحتاج|ما\s*احتاج|لا\s*تتصل|امسح\s*رقمي|شيل\s*رقمي|"
    r"\b(?:not\s+interested|no\s+thanks|do\s+not\s+call|don't\s+call|remove\s+my\s+number|stop\s+calling)\b)",
    _ci_re.IGNORECASE,
)
_CI_OFFTOPIC_RE = _ci_re.compile(
    r"(?:تزوجني|أحبك|احبك|تعارف|سوالف|غني\s*لي|نكتة|قلبي\s*مكسور|مكتئب|حزين|"
    r"\b(?:marry\s+me|i\s+love\s+you|tell\s+me\s+a\s+joke|sing\s+a\s+song|i'm\s+lonely|date\s+me|fuck\s+off|shut\s+up)\b)",
    _ci_re.IGNORECASE,
)


def evaluate_turn_smart_hangup(text: str, ci: dict, strikes: int = 0) -> tuple[bool, str | None, int]:
    """Evaluate a live caller utterance for smart auto-hangup (not-interested / off-topic)."""
    if not text or not ci:
        return False, None, strikes
    if _CI_CONTINUATION_RE.search(_CI_NEGATED_WANT_RE.sub(" ", text)):
        return False, None, strikes
    if ci.get("hangup_on_not_interested", True) and _CI_NOT_INTERESTED_RE.search(text):
        return True, "not_interested", strikes
    if ci.get("hangup_on_offtopic_emotional", True) and _CI_OFFTOPIC_RE.search(text):
        strikes += 1
        limit = max(1, int(ci.get("offtopic_strike_limit", 2)))
        if strikes >= limit:
            return True, "offtopic_emotional", strikes
    return False, None, strikes


class PhoneIO:
    """`EngineIO` on top of a phone `CallSession`."""

    def __init__(self, session: CallSession, sounds: CallSounds | None = None):
        self.session = session
        self.events: list[dict] = []
        self.hung_up = False
        self.engine: ConversationEngine | None = None
        self.sounds = sounds
        self.voicemail: VoicemailGuard | None = None
        self._ci_strikes: int = 0
        self._ci_end_reason: str = "completed"
        # 24 kHz voice -> 8 kHz line, filtered (no aliasing) and continuous across streamed chunks.
        self._down = Resampler(OUT_RATE, PHONE_RATE)

    async def play(self, pcm: bytes) -> None:
        await self.session.play(self._down.process(pcm))
        await self.sync_playback()

    async def sync_playback(self) -> None:
        """Tell the engine when its audio really starts / stops playing on the line (the engine
        counts caller silence and allows barge-in only while it is actually talking)."""
        engine = self.engine
        if engine is None or engine._closed:
            return
        if self.session.playing and not engine._playing:
            await engine.on_bot_started()
        elif not self.session.playing and engine._playing:
            await engine.on_bot_stopped()

    async def flush(self) -> None:
        await self.session.flush()  # barge-in: drop everything not yet played
        self._down.reset()

    async def event(self, data: dict) -> None:
        self.events.append(data)
        kind = data.get("type")
        if kind == "transcript":
            self.session.add_transcript(
                ROLES.get(data.get("role", ""), data.get("role", "")), data.get("text", "")
            )
            if data.get("role") == "user":
                if self.voicemail is not None:
                    self.voicemail.heard(data.get("text", ""))
                ci = (self.session.context or {}).get("call_intelligence") or {}
                should_end, reason, self._ci_strikes = evaluate_turn_smart_hangup(
                    str(data.get("text", "")), ci, self._ci_strikes
                )
                if should_end and reason:
                    self._ci_end_reason = reason
                    await self.hang_up()
        elif kind == "sound" and self.sounds is not None:
            await self._sound(str(data.get("slot") or ""))
        await self.session.event(data)

    async def _sound(self, slot: str) -> None:
        """1.9: the engine asks for a sound (greeting before the first words, thinking while it waits,
        hold while a tool runs). Closing is played in `hang_up`, after the goodbye."""
        if slot == "closing" or self.sounds is None:
            return
        with contextlib.suppress(Exception):  # a sound never breaks the call
            await self.sounds.play(slot, wait=1.0 if slot == "greeting" else 0.0)

    async def hang_up(self) -> None:
        """The AI ends the call: let the goodbye finish playing (then the closing sound), hang up."""
        if self.hung_up:
            return
        self.hung_up = True
        await self.session.finish_playing()
        await self.session.wait_played(timeout=20)
        if self.sounds is not None and not self.session.ended.is_set():
            with contextlib.suppress(Exception):
                if await self.sounds.play("closing"):
                    await self.session.wait_played(timeout=15)
        await self.session.hangup("ai", self._ci_end_reason)


@dataclass
class PhoneDeps:
    """What the handler needs from the outside world; tests pass fakes."""

    keys_factory: Callable | None = None  # (org_id, agent_id, call_id) -> (KeyedCaller, knowledge, close fn)
    smart: object | None = None  # `smart_api.SmartApi`-like: agent(), metrics(), shadow(); None = the API
    smart_timeout: float = 2.0
    providers: Providers | None = None
    vad_factory: Callable = default_vad
    tick_seconds: float = 0.1
    engine_kwargs: dict = field(default_factory=dict)
    # (call_id) -> (tools or None, close coroutine fn). None = the default: the API's agent tools.
    tools_factory: Callable | None = None
    # 1.9 (call_id) -> (fetch(sound_id) -> bytes, close coroutine fn). None = the API.
    sounds_factory: Callable | None = None
    sound_cache: SoundCache | None = None
    sound_load_seconds: float = 2.5
    # 1.8 answering-machine detection settings (None = defaults).
    amd: AmdConfig | None = None


def phone_agent(agent: dict, context: dict, max_seconds: int) -> dict:
    """Adjust the compiled agent for a phone call (who speaks first, time limit)."""
    agent = dict(agent)
    behaviour = dict(agent.get("behaviour") or {})
    outbound = (context.get("direction") or "out") == "out"
    # Outbound: wait for the customer's "ألو" (the API asks for it on every outbound call).
    # Inbound: the customer called us, so the AI greets at once.
    behaviour["wait_for_callee"] = bool(context.get("wait_for_greeting", outbound)) if outbound else False
    # Phone lines carry a little echo and people say "اها" / "ايوه" while listening: only ~0.35 s of
    # real talking over the AI stops it.
    behaviour.setdefault("barge_in_min_ms", 350)
    ci = context.get("call_intelligence") or {}
    silence_s = ci.get("dead_air_timeout_s") or ci.get("silence_hangup_seconds")
    if ci and silence_s:
        behaviour["silence_timeout_s"] = max(10.0, min(120.0, float(silence_s)))
    agent["behaviour"] = behaviour
    agent["max_session_seconds"] = min(float(agent.get("max_session_seconds") or max_seconds), max_seconds)
    return agent


def _default_keys(org_id: str, agent_id: str, call_id: str = ""):
    import httpx

    from voice_worker.providers import local

    if local.enabled():  # VOICE_PROVIDERS=local: no keys, offline stand-ins (try the line first)
        from voice_worker.engine.conversation import NoKnowledge

        return local.local_keys(), NoKnowledge(), _nothing

    from voice_worker.config import get_settings
    from voice_worker.keys import ApiKeySource, KeyedCaller
    from voice_worker.main import ApiKnowledge

    s = get_settings()
    client = httpx.AsyncClient(timeout=5.0, trust_env=False)
    keys = KeyedCaller(
        ApiKeySource(org_id, s.api_internal_url, s.internal_api_token, client, call_id=call_id or None),
        timeout=s.provider_timeout_seconds,
    )
    knowledge = ApiKnowledge(client, s.api_internal_url, s.internal_api_token, org_id, agent_id)
    return keys, knowledge, client.aclose


async def _nothing() -> None:
    return None


def _default_sounds(call_id: str):
    from voice_worker.config import get_settings

    s = get_settings()
    if not call_id or not s.internal_api_token:
        return None, _nothing
    return api_fetcher(s.api_internal_url, s.internal_api_token, call_id)


def _default_tools(call_id: str):
    """The API's call tools (book a meeting, free times, WhatsApp) for this call, when it can be reached."""
    import httpx

    from voice_worker.agent_tools import CallTools
    from voice_worker.config import get_settings

    s = get_settings()
    if not call_id or not s.internal_api_token:
        return None, _nothing
    client = httpx.AsyncClient(timeout=10.0, trust_env=False)
    return CallTools(client, s.api_internal_url, s.internal_api_token, call_id), client.aclose


class TakeoverShadow:
    """While a human has taken over: transcribe the customer's turns and (shadow mode) ask the API
    what the AI would have said. Nothing is played; the suggestions are only logged and shown."""

    def __init__(self, session: CallSession, engine: ConversationEngine, smart, enabled: bool):
        self.session, self.engine, self.smart, self.enabled = session, engine, smart, enabled
        self.audio = bytearray()
        self.speaking = False
        self.tasks: set[asyncio.Task] = set()
        self.suggestions: list[str] = []

    def reset(self) -> None:
        self.audio, self.speaking = bytearray(), False

    async def feed(self, frame16: bytes, change: str | None) -> None:
        self.engine.turns.touch()  # the human is talking: the AI's silence timer must not end the call
        if change == "start":
            self.speaking, self.audio = True, bytearray()
        if self.speaking:
            self.audio.extend(frame16)
        if change == "stop" and self.speaking:
            self.speaking = False
            audio, self.audio = bytes(self.audio), bytearray()
            task = asyncio.create_task(self._turn(audio))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    def _history(self) -> list[dict]:
        roles = {"customer", "agent", "supervisor"}
        return [
            {"role": t["role"], "text": t["text"]}
            for t in self.session.transcript
            if t.get("role") in roles and t.get("text")
        ][-30:]

    async def _turn(self, audio: bytes) -> None:
        if len(audio) < MIN_TURN_BYTES:
            return
        try:
            text = await self.engine.transcribe(audio)
        except Exception as exc:  # noqa: BLE001 - no STT key: the human call goes on regardless
            log.info("takeover transcript failed on %s: %s", self.session.call_id, type(exc).__name__)
            return
        if not text:
            return
        history = self._history()
        self.session.add_transcript("customer", text)
        await self.session.event({"type": "transcript", "role": "customer", "text": text, "takeover": True})
        if not self.enabled or self.smart is None:
            return
        with contextlib.suppress(Exception):
            suggestion = await self.smart.shadow(self.session.call_id, text, history)
            if suggestion:
                self.suggestions.append(suggestion)
                await self.session.event({"type": "shadow", "text": suggestion, "customer_text": text})

    async def drain(self, timeout: float = 10.0) -> None:
        if self.tasks:
            await asyncio.wait(list(self.tasks), timeout=timeout)


class VoicemailGuard:
    """1.8: listens to the first seconds of an outbound call; when an answering machine picked up it
    stops the AI and follows the campaign's `voicemail_action`:

    * ``retry`` / ``hangup``: hang up at once (the API then retries later, or marks the lead done),
    * ``message``: wait for the greeting (and its beep) to end, leave the short message, hang up.

    The call is reported as ``voicemail`` with end reason ``voicemail_<action>``.
    """

    MAX_STT_SECONDS = 6.0
    BEEP_WAIT_SECONDS = 12.0

    def __init__(self, session: CallSession, engine: ConversationEngine, config: dict, amd: AmdConfig | None):
        self.session, self.engine = session, engine
        self.action = str(config.get("action") or "hangup")
        if self.action not in ("retry", "hangup", "message"):
            self.action = "hangup"
        self.message = str(config.get("message") or "")
        self.detector = VoicemailDetector(amd or AmdConfig())
        self.handling = False
        self.verdict = None
        self._audio = bytearray()
        self._stt_done = False
        self._segments = 0
        self.tasks: set[asyncio.Task] = set()
        self.done = asyncio.Event()

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    def feed(self, frame: bytes, pcm16: bytes) -> None:
        verdict = self.detector.feed(frame)
        if verdict is not None:
            self._start(verdict)
        if self.handling or not self.detector.open:
            return
        # Keep the first speech segment for one transcription (the AI never hears "ألو" itself).
        if not self._stt_done and (self.detector.speaking or self._audio):
            self._audio.extend(pcm16)
        ended = len(self.detector.segments) > self._segments
        self._segments = len(self.detector.segments)
        too_long = len(self._audio) >= int(self.MAX_STT_SECONDS * IN_RATE * 2)
        if not self._stt_done and self._audio and (ended or too_long):
            self._stt_done = True
            audio, self._audio = bytes(self._audio), bytearray()
            self._spawn(self._transcribe(audio))

    def heard(self, text: str) -> None:
        if self.handling:
            return
        verdict = self.detector.text(text)
        if verdict is not None:
            self._start(verdict)

    async def _transcribe(self, audio: bytes) -> None:
        if len(audio) < MIN_TURN_BYTES:
            return
        try:
            text = await asyncio.wait_for(self.engine.transcribe(audio), 8)
        except Exception as exc:  # noqa: BLE001 - no STT key: the energy check still works
            log.info("voicemail check: no transcript on %s (%s)", self.session.call_id, type(exc).__name__)
            return
        if text:
            self.heard(text)

    def _start(self, verdict) -> None:
        if self.handling:
            return
        self.handling, self.verdict = True, verdict
        self._spawn(self._act())

    async def _act(self) -> None:
        s = self.session
        try:
            log.info("call %s reached voicemail (%s): %s", s.call_id, self.verdict.reason, self.action)
            await self.engine.stop_talking()
            s.add_transcript("system", f"voicemail detected ({self.verdict.reason})")
            await s.event({"type": "voicemail", "reason": self.verdict.reason, "action": self.action})
            s.final_status = "voicemail"
            if self.action == "message" and self.message:
                await self._wait_for_beep()
                if not s.ended.is_set() and await self.engine.say_line(self.message):
                    started = asyncio.get_running_loop().time()
                    while not s.playing and not s.ended.is_set():  # live voice speaks a moment later
                        if asyncio.get_running_loop().time() - started > 5:
                            break
                        await asyncio.sleep(s.frame_seconds or 0.02)
                    await s.finish_playing()
                    await s.wait_played(timeout=45)
            await s.hangup("ai", f"voicemail_{self.action}")
        except Exception:  # noqa: BLE001 - whatever happens, the call must end cleanly
            log.exception("voicemail handling failed on %s", s.call_id)
            await s.hangup("ai", f"voicemail_{self.action}")
        finally:
            self.done.set()

    async def _wait_for_beep(self) -> None:
        """Leave the message once the greeting and its beep are over (about a second of quiet)."""
        loop = asyncio.get_running_loop()
        end = loop.time() + self.BEEP_WAIT_SECONDS
        tick = self.session.frame_seconds or 0.02
        while loop.time() < end and not self.session.ended.is_set():
            if self.detector.quiet_s >= 1.0 and not self.detector.speaking:
                return
            await asyncio.sleep(tick)

    def cancel(self) -> None:
        for t in list(self.tasks):
            if not t.done():
                t.cancel()


async def _smart_agent(smart, call_id: str, timeout: float) -> dict | None:
    if smart is None or not call_id:
        return None
    try:
        got = await asyncio.wait_for(smart.agent(call_id), timeout)
    except Exception as exc:  # noqa: BLE001 - a smart upgrade must never block a call
        log.info("smart agent unavailable for %s: %s", call_id, type(exc).__name__)
        return None
    return got if isinstance(got, dict) and got.get("system_prompt") is not None else None


async def run_agent_call(session: CallSession, deps: PhoneDeps | None = None) -> None:
    deps = deps or PhoneDeps()
    ctx = session.context or {}
    smart = deps.smart
    if smart is None:
        from voice_worker.smart_api import default_smart_api

        smart = default_smart_api()
    # Phase 4: the API's smart agent (every upgrade applied); the context's agent if it can't answer.
    compiled = await _smart_agent(smart, session.call_id, deps.smart_timeout) or ctx.get("agent")
    if not compiled:
        log.warning("call %s has no AI agent (create one in Agent Studio); hanging up", session.call_id)
        session.add_transcript("system", "no_agent")
        await session.hangup("system", "no_agent")
        return
    agent = phone_agent(compiled, ctx, session.max_seconds)
    providers = deps.providers
    if providers is None:
        from voice_worker.providers import local

        if local.enabled():
            agent, providers = local.prepare_agent(agent), local.LocalVoice().providers()
    org_id = str(ctx.get("org_id") or compiled.get("org_id") or "")
    keys, knowledge, close = (deps.keys_factory or _default_keys)(
        org_id, str(compiled.get("agent_id") or ""), session.call_id
    )
    tools, close_tools = None, _nothing
    if "tools" not in deps.engine_kwargs:
        with contextlib.suppress(Exception):  # never lose a call over the tools
            tools, close_tools = (deps.tools_factory or _default_tools)(str(session.call_id or ""))
    sounds, close_sounds = None, _nothing
    if (compiled.get("sounds") or {}) and session.call_id:
        with contextlib.suppress(Exception):  # never lose a call over a sound
            fetch, close_sounds = (deps.sounds_factory or _default_sounds)(str(session.call_id))
            if fetch is not None:
                sounds = CallSounds(session, compiled.get("sounds"), fetch, deps.sound_cache)
    io = PhoneIO(session, sounds)
    engine = ConversationEngine(
        agent,
        keys,
        io,
        knowledge=knowledge,
        providers=providers,
        playback_events=True,
        tick_seconds=deps.tick_seconds,
        warm_fillers=providers is None,  # real providers: synthesize the fillers once up front
        **({"tools": tools} if tools is not None else {}),
        **deps.engine_kwargs,
    )
    io.engine = engine
    vad = deps.vad_factory()
    shadow = TakeoverShadow(session, engine, smart, bool(compiled.get("shadow")))
    vm_cfg = ctx.get("voicemail") or {}
    guard = None
    if session.direction == "out" and vm_cfg.get("detect"):
        guard = VoicemailGuard(session, engine, vm_cfg, deps.amd)
        io.voicemail = guard

    async def watch_playback() -> None:
        while not session.ended.is_set():
            await io.sync_playback()
            await asyncio.sleep(session.frame_seconds or FRAME_MS / 1000)

    watcher = asyncio.create_task(watch_playback())
    up = Resampler(PHONE_RATE, IN_RATE)  # 8 kHz line -> 16 kHz for VAD / STT / live voice
    taken = False
    try:
        if sounds is not None:
            # Inbound calls greet at once: give the (usually cached) sounds a moment. Outbound calls wait
            # for "ألو" anyway, so loading carries on in the background and the line is never held up.
            await sounds.load(deps.sound_load_seconds if session.direction == "in" else 0)
        await engine.start()
        async for frame in session.frames():
            change = await vad.feed(frame)
            pcm16 = up.process(frame)
            if guard is not None and not getattr(session, "takeover", False):
                guard.feed(frame, pcm16)
                if guard.handling:
                    continue  # an answering machine: the AI no longer listens or replies
            if getattr(session, "takeover", False):  # a human is on the call: the AI only listens
                if not taken:
                    taken = True
                    shadow.reset()
                    if change == "stop":
                        change = None
                    if vad.speaking and change is None:
                        change = "start"  # the customer was mid-sentence when the human took over
                await shadow.feed(pcm16, change)
                continue
            if taken:  # handed back to the AI
                taken = False
                engine.turns.touch()
            await engine.on_audio(pcm16)
            if change == "start":
                await engine.on_user_started()
            elif change == "stop":
                await engine.on_user_stopped()
    finally:
        watcher.cancel()
        if guard is not None and guard.handling and not guard.done.is_set():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(guard.done.wait(), 2)
        if guard is not None:
            guard.cancel()
        if sounds is not None:
            sounds.close()
        with contextlib.suppress(Exception):
            await close_sounds()
        if not engine._closed:  # the customer hung up first
            with contextlib.suppress(Exception):
                await engine.hang_up("customer")
        with contextlib.suppress(Exception):
            await shadow.drain()
        with contextlib.suppress(Exception):  # latency meter (never breaks a call)
            await asyncio.wait_for(smart.metrics(session.call_id, engine.metrics()), deps.smart_timeout * 2)
        with contextlib.suppress(Exception):
            await close()
        with contextlib.suppress(Exception):
            await close_tools()


async def agent_handler(session: CallSession) -> None:
    await run_agent_call(session)


def install() -> None:
    """Make the AI agent the phone handler (`CALL_HANDLER=auto` or `agent`)."""
    handlers.register_handler("agent", agent_handler)
