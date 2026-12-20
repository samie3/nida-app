"""One live phone call, as a call handler sees it.

A handler reads the customer's audio with `async for frame in session.frames()` (8 kHz PCM16,
20 ms frames), speaks with `await session.play(pcm)`, stops speaking at once with
`await session.flush()` (barge-in), and ends the call with `await session.hangup()`.
Lines said by either side go in `session.add_transcript(role, text)`; they are sent to the API
with the final call event. Both sides are recorded apart and uploaded mixed (or stereo on request).
"""

import asyncio
import contextlib
import logging
import time
from collections import deque
from typing import Protocol

from voice_worker.telephony.audio import (
    FRAME_BYTES,
    FRAME_MS,
    SILENCE_FRAME,
    StereoRecorder,
    mix,
    split_frames,
)

log = logging.getLogger("nida.telephony")


class Link(Protocol):
    """The transport's side of the audio (AudioSocket connection, or a fake in tests)."""

    closed: bool

    async def send_audio(self, frame: bytes) -> None: ...

    async def close(self) -> None: ...


class CallSession:
    def __init__(
        self,
        call_id: str,
        context: dict,
        link: Link,
        *,
        frame_seconds: float = FRAME_MS / 1000,
        record: bool = True,
        max_seconds: int = 30 * 60,
    ):
        self.call_id = call_id
        self.context = context or {}
        self.org_id = str(self.context.get("org_id") or "")
        self.direction = self.context.get("direction", "out")
        self.link = link
        self.frame_seconds = frame_seconds
        self.recorder = StereoRecorder(max_seconds=max_seconds + 60) if record else None
        # Uploaded as one mixed track unless the company keeps the sides apart (set by the manager).
        self.record_stereo = False
        self.max_seconds = max_seconds
        self.transcript: list[dict] = []
        self.events: list[dict] = []
        self.dtmf: list[str] = []
        self.hangup_by: str | None = None
        self.end_reason: str | None = None
        self.started = time.monotonic()
        self.ended = asyncio.Event()
        self._in: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=500)
        self._out: deque[bytes] = deque()
        self._out_carry = b""
        self._pacer: asyncio.Task | None = None
        self.heard_frames = 0
        self.sent_frames = 0
        # Live supervision (Phase 3.4, see supervise.py): listeners get the mixed call audio; in
        # takeover the AI is muted and only the supervisor's voice reaches the customer.
        self.monitors: set[asyncio.Queue] = set()
        self._mon_in: deque[bytes] = deque(maxlen=50)
        self.takeover = False
        self.supervisor: str | None = None
        self.whispers: list[str] = []
        self._whisper_hooks: list = []
        # 1.9 company sounds: an overlay (thinking / hold, cut as soon as the AI talks) and a looped
        # background bed (ambience) mixed under everything sent to the customer.
        self._overlay: deque[bytes] = deque()
        self._bg: list[bytes] = []
        self._bg_i = 0
        # 1.8 how the call ended when it is not a plain "completed" (e.g. "voicemail").
        self.final_status: str | None = None

    # ---------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self._pacer = asyncio.create_task(self._pace())

    @property
    def duration(self) -> int:
        return int(round(time.monotonic() - self.started))

    async def _pace(self) -> None:
        """Send one frame of AI audio every 20 ms (or record silence), like a real phone line."""
        next_at = time.monotonic()
        try:
            while not self.ended.is_set():
                frame = self._out.popleft() if self._out else None
                if frame is not None:
                    self._overlay.clear()  # the AI talks: thinking / hold sound stops at once
                elif self._overlay:
                    frame = self._overlay.popleft()
                if self._bg:
                    bg = self._bg[self._bg_i % len(self._bg)]
                    self._bg_i += 1
                    frame = mix(frame, bg) if frame is not None else bg
                if frame is not None:
                    await self.link.send_audio(frame)
                    self.sent_frames += 1
                if self.recorder:
                    self.recorder.add_agent(frame or SILENCE_FRAME)
                if self.monitors:
                    self._feed_monitors(frame or SILENCE_FRAME)
                if time.monotonic() - self.started > self.max_seconds:
                    log.info("call %s reached the maximum length", self.call_id)
                    await self.hangup("system", "max_length")
                    return
                next_at += self.frame_seconds
                await asyncio.sleep(max(0.0, next_at - time.monotonic()))
        except asyncio.CancelledError:
            pass

    # ---------------------------------------------------------------- transport -> session
    async def on_audio(self, frame: bytes) -> None:
        if self.ended.is_set():
            return
        self.heard_frames += 1
        if self.recorder:
            self.recorder.add_customer(frame)
        if self.monitors:
            self._mon_in.append(frame)
        if self._in.full():  # a slow handler must never stall the phone line; drop the oldest
            with contextlib.suppress(asyncio.QueueEmpty):
                self._in.get_nowait()
        self._in.put_nowait(frame)

    async def on_dtmf(self, digit: str) -> None:
        self.dtmf.append(digit)

    async def remote_hangup(self) -> None:
        """The customer (or the network) ended the call."""
        if not self.ended.is_set():
            self.hangup_by = self.hangup_by or "customer"
            self.end_reason = self.end_reason or "hangup"
            await self._end()

    # ---------------------------------------------------------------- handler API
    async def frames(self):
        while True:
            frame = await self._in.get()
            if frame is None:
                return
            yield frame

    async def play(self, pcm: bytes) -> None:
        """Queue AI audio (8 kHz PCM16). Returns at once; the pacer sends it in real time.
        While a supervisor has taken over, AI audio is dropped (the customer hears the human)."""
        if self.ended.is_set() or not pcm or self.takeover:
            return
        await self._queue(pcm)

    async def _queue(self, pcm: bytes) -> None:
        data = self._out_carry + pcm
        cut = len(data) - (len(data) % FRAME_BYTES)
        self._out_carry = data[cut:]
        self._out.extend(split_frames(data[:cut]))

    async def finish_playing(self) -> None:
        """Push out a half frame left over from play() (padded with silence)."""
        if self._out_carry:
            self._out.extend(split_frames(self._out_carry))
            self._out_carry = b""

    async def wait_played(self, timeout: float = 30.0) -> None:
        end = time.monotonic() + timeout
        while self._out and not self.ended.is_set() and time.monotonic() < end:
            await asyncio.sleep(self.frame_seconds)

    async def flush(self) -> None:
        """Barge-in: drop everything not yet played (speech and any thinking / hold sound)."""
        self._out.clear()
        self._out_carry = b""
        self._overlay.clear()

    # ---------------------------------------------------------------- sounds (1.9)
    def play_overlay(self, pcm: bytes) -> None:
        """A sound played only while the AI is silent (thinking, hold); replaced by the next one."""
        if self.ended.is_set() or not pcm or self.takeover:
            return
        self._overlay = deque(split_frames(pcm))

    def stop_overlay(self) -> None:
        self._overlay.clear()

    @property
    def overlay_playing(self) -> bool:
        return bool(self._overlay)

    def set_background(self, pcm: bytes | None) -> None:
        """Loop this (already quiet) 8 kHz audio under the whole call; None/empty stops it."""
        self._bg = split_frames(pcm) if pcm else []
        self._bg_i = 0

    @property
    def playing(self) -> bool:
        return bool(self._out)

    async def event(self, data: dict) -> None:
        self.events.append(data)

    def add_transcript(self, role: str, text: str) -> None:
        if text:
            self.transcript.append({"role": role, "text": text})

    # ---------------------------------------------------------------- live supervision
    def _feed_monitors(self, agent_frame: bytes) -> None:
        customer = self._mon_in.popleft() if self._mon_in else SILENCE_FRAME
        mixed = mix(customer, agent_frame)
        for q in list(self.monitors):
            if q.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            q.put_nowait(mixed)

    def add_monitor(self, maxsize: int = 100) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self.monitors.add(q)
        return q

    def remove_monitor(self, q: asyncio.Queue) -> None:
        self.monitors.discard(q)
        if not self.monitors:
            self._mon_in.clear()

    async def take_over(self, who: str) -> None:
        """A human takes the call: stop the AI's audio now, then only `inject()` reaches the customer."""
        self.takeover, self.supervisor = True, who
        await self.flush()
        self.add_transcript("system", f"supervisor took over: {who}")
        await self.event({"type": "takeover", "by": who})

    async def release(self) -> None:
        """Hand the call back to the AI."""
        if self.takeover:
            self.takeover = False
            await self.flush()
            self.add_transcript("system", f"supervisor handed back: {self.supervisor}")
            await self.event({"type": "release", "by": self.supervisor})

    async def inject(self, pcm: bytes) -> None:
        """Supervisor voice (8 kHz PCM16) to the customer; only during takeover."""
        if self.takeover and pcm and not self.ended.is_set():
            await self._queue(pcm)

    def on_whisper(self, hook) -> None:
        """The agent handler registers `hook(text)` for supervisor whispers (coaching only the AI hears)."""
        self._whisper_hooks.append(hook)

    async def whisper(self, text: str, who: str = "") -> None:
        text = (text or "").strip()[:500]
        if not text:
            return
        self.whispers.append(text)
        self.add_transcript("supervisor", f"[whisper] {text}")
        await self.event({"type": "whisper", "by": who, "text": text})
        for hook in list(self._whisper_hooks):
            with contextlib.suppress(Exception):
                res = hook(text)
                if asyncio.iscoroutine(res):
                    await res

    async def hangup(self, by: str = "ai", reason: str = "completed") -> None:
        if self.ended.is_set():
            return
        if self.takeover and by == "ai":
            return  # the human now runs the call; the AI cannot end it
        self.hangup_by = self.hangup_by or by
        self.end_reason = self.end_reason or reason
        await self._end()

    async def _end(self) -> None:
        self.ended.set()
        if self._in.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._in.get_nowait()
        self._in.put_nowait(None)  # wakes the handler's frames() loop
        if self._pacer and self._pacer is not asyncio.current_task():
            self._pacer.cancel()
        await self.link.close()
