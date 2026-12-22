"""CallManager: the state of every phone call this voice-worker is handling.

Outbound: the API's dialer POSTs /telephony/outbound -> we re-check the call with the API (DNC, Stop
All, hours and prayer can change in a second), dial through the transport, report ringing, and when
the customer answers the AudioSocket connects with the call id -> the handler runs.
Inbound: Asterisk asks /telephony/asterisk/inbound -> the API decides (known line, Stop All, lead)
-> Asterisk connects the AudioSocket with the call id it got back.
After every answered call: the recording is uploaded (one mixed track; stereo when the company asks),
then the final event (status, who hung up, duration, transcript) is posted, so the API's after-call AI
finds the recording ready.
"""

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field

from voice_worker.telephony import handlers
from voice_worker.telephony.api_client import ApiError, NidaApi
from voice_worker.telephony.audio import FRAME_MS, mono_mix_wav
from voice_worker.telephony.config import TelephonySettings
from voice_worker.telephony.session import CallSession
from voice_worker.telephony.transport import CallTransport, TransportError, not_reached_outcome

log = logging.getLogger("nida.telephony")
MIN_RECORDING_SECONDS = 0.5


@dataclass
class Pending:
    call_id: str
    org_id: str
    direction: str
    context: dict
    device: str = ""
    created: float = field(default_factory=time.monotonic)
    answered: asyncio.Event = field(default_factory=asyncio.Event)
    canceled: bool = False


class CallManager:
    def __init__(
        self,
        settings: TelephonySettings,
        transport: CallTransport,
        api: NidaApi,
        *,
        frame_seconds: float = FRAME_MS / 1000,
        poll_seconds: float = 2.0,
        cause_wait_seconds: float = 2.0,
    ):
        self.s = settings
        self.transport = transport
        self.api = api
        self.frame_seconds = frame_seconds
        self.poll_seconds = poll_seconds
        self.cause_wait_seconds = cause_wait_seconds
        self.pending: dict[str, Pending] = {}
        self.sessions: dict[str, CallSession] = {}
        self.tasks: set[asyncio.Task] = set()
        self.stopped_orgs: set[str] = set()

    def _spawn(self, coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    async def _event(self, call_id: str, status: str, **fields) -> None:
        try:
            await self.api.event(call_id, status, **fields)
        except ApiError as exc:
            log.warning("could not report %s for %s: %s", status, call_id, exc)

    # ------------------------------------------------------------------ outbound
    async def outbound(self, payload: dict) -> dict:
        """Accept the dialer's request at once; the dialing happens in the background."""
        call_id = str(payload["call_id"])
        if call_id in self.pending or call_id in self.sessions:
            return {"accepted": False, "reason": "duplicate"}
        self.stopped_orgs.discard(str(payload.get("org_id") or ""))
        self._spawn(self._place(payload))
        return {"accepted": True}

    async def _place(self, payload: dict) -> None:
        call_id = str(payload["call_id"])
        device = (payload.get("line") or {}).get("device") or ""
        number = payload.get("to") or ""
        try:
            ctx = await self.api.context(call_id)
        except ApiError as exc:
            log.warning("context for %s failed: %s", call_id, exc)
            await self._event(call_id, "failed", end_reason="context_failed", hangup_by="system")
            return
        if not ctx.get("allowed"):
            log.info("call %s not allowed right now: %s", call_id, ctx.get("reason"))
            return  # the API already closed the call with the reason
        p = Pending(call_id, str(ctx.get("org_id") or payload.get("org_id") or ""), "out", ctx, device)
        self.pending[call_id] = p
        try:
            await self.transport.originate(call_id, device, number)
        except TransportError as exc:
            self.pending.pop(call_id, None)
            log.warning("originate %s failed: %s", call_id, exc)
            await self._event(call_id, "failed", end_reason="line_error", hangup_by="system")
            return
        await self._event(call_id, "dialing")
        await self._watch_outbound(p)

    async def _watch_outbound(self, p: Pending) -> None:
        reported_ringing = False
        dial_started = time.monotonic()
        ring_started: float | None = None
        ci = (p.context or {}).get("call_intelligence") or {}
        one_ring_on = bool(ci.get("one_ring_hangup_enabled", False))
        one_ring_dur = max(2.0, min(10.0, float(ci.get("one_ring_duration_s", 4.5))))
        one_ring_hold = max(0.8, min(5.0, float(ci.get("one_ring_alert_hold_s", 1.8))))
        instant_skip_on = bool(ci.get("instant_skip_enabled", True))
        skip_timeout = max(
            6.0, min(60.0, float(ci.get("fast_ring_timeout_s", ci.get("instant_skip_ring_timeout_s", 12.0))))
        )
        effective_timeout = (
            min(float(self.s.ring_timeout_seconds), skip_timeout)
            if instant_skip_on and ci
            else float(self.s.ring_timeout_seconds) + 5.0
        )
        deadline = dial_started + effective_timeout
        poll = min(
            self.poll_seconds, 0.25 if one_ring_on else (0.5 if instant_skip_on and ci else self.poll_seconds)
        )
        while not p.answered.is_set() and not p.canceled:
            state = await self.transport.state(p.call_id)
            if p.answered.is_set() or p.canceled:
                break
            if state is None:
                self.pending.pop(p.call_id, None)
                status, reason = not_reached_outcome(await self._end_cause(p.call_id))
                await self._event(
                    p.call_id,
                    status,
                    end_reason=reason,
                    hangup_by="system" if status == "failed" else "customer",
                )
                return
            now = time.monotonic()
            if state == "ringing" and not reported_ringing:
                reported_ringing = True
                ring_started = now
                await self._event(p.call_id, "ringing")
            if one_ring_on:
                alert_elapsed = (now - ring_started) if ring_started is not None else 0.0
                if (ring_started is not None and alert_elapsed >= one_ring_hold) or (
                    now - dial_started
                ) >= one_ring_dur:
                    self.pending.pop(p.call_id, None)
                    await self.transport.hangup(p.call_id)
                    await self._event(
                        p.call_id, "no_answer", end_reason="one_ring_hangup", hangup_by="system"
                    )
                    return
            if now > deadline:
                self.pending.pop(p.call_id, None)
                await self.transport.hangup(p.call_id)
                end_reason = "instant_skip_ring_timeout" if (instant_skip_on and ci) else "ring_timeout"
                await self._event(p.call_id, "no_answer", end_reason=end_reason, hangup_by="system")
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(p.answered.wait(), timeout=poll)

    async def _end_cause(self, call_id: str) -> int | None:
        """The hangup handler's report can arrive a moment after the channel is gone: wait briefly."""
        end = time.monotonic() + self.cause_wait_seconds
        while True:
            cause = self.transport.end_cause(call_id)
            if cause is not None or time.monotonic() >= end:
                return cause
            await asyncio.sleep(0.05)

    # ------------------------------------------------------------------ inbound
    async def inbound(self, box: str, device: str, from_number: str) -> dict:
        try:
            res = await self.api.inbound(box, device, from_number)
        except ApiError as exc:
            log.warning("inbound decision failed: %s", exc)
            return {"action": "reject", "reason": "api_unreachable"}
        if res.get("action") != "answer":
            return {"action": "reject", "reason": res.get("reason", "rejected")}
        call_id = str(res["call_id"])
        ctx = res.get("context") or {}
        self.pending[call_id] = Pending(call_id, str(ctx.get("org_id") or ""), "in", ctx, device)
        # If Asterisk never connects the audio, forget the call after a while.
        self._spawn(self._expire_inbound(call_id))
        return {"action": "answer", "call_id": call_id}

    async def _expire_inbound(self, call_id: str) -> None:
        await asyncio.sleep(30)
        p = self.pending.get(call_id)
        if p and not p.answered.is_set():
            self.pending.pop(call_id, None)
            await self._event(call_id, "failed", end_reason="audio_never_connected", hangup_by="system")

    # ------------------------------------------------------------------ audio connected
    async def attach(self, call_id: str, link) -> CallSession | None:
        p = self.pending.pop(call_id, None)
        if p is None or p.canceled:
            return None
        p.answered.set()
        # Record only when the company records calls (Call rules -> recording, the consent setting):
        # with it off the audio is never kept, not even in memory.
        flags = (p.context or {}).get("flags") or {}
        record = self.s.record_calls and flags.get("recording_enabled", True) is not False
        session = CallSession(
            call_id,
            p.context,
            link,
            frame_seconds=self.frame_seconds,
            record=record,
            max_seconds=self.s.max_call_minutes * 60,
        )
        session.direction = p.direction
        # One mixed track (both voices) unless the company keeps the two sides apart (stereo).
        session.record_stereo = bool(flags.get("recording_stereo", False))
        self.sessions[call_id] = session
        session.start()
        await self._event(call_id, "in_progress")
        self._spawn(self._run(session))
        return session

    async def _run(self, session: CallSession) -> None:
        name, handler = "?", None
        try:
            name, handler = handlers.resolve(self.s.handler)
        except LookupError as exc:
            log.error("%s", exc)
        if handler is not None:
            log.info("call %s -> handler %s", session.call_id, name)
            handler_task = asyncio.create_task(handler(session))
            ended_task = asyncio.create_task(session.ended.wait())
            done, _ = await asyncio.wait({handler_task, ended_task}, return_when=asyncio.FIRST_COMPLETED)
            if handler_task in done and handler_task.exception():
                log.error("handler %s crashed on %s: %r", name, session.call_id, handler_task.exception())
                session.end_reason = session.end_reason or "handler_error"
            if handler_task not in done:
                # Customer hung up: give the handler a moment to save its transcript, then stop it.
                try:
                    await asyncio.wait_for(asyncio.shield(handler_task), timeout=2)
                except (TimeoutError, Exception):  # noqa: BLE001 - a stuck handler must not block cleanup
                    handler_task.cancel()
            ended_task.cancel()
        if session.takeover and not session.ended.is_set():
            # A supervisor is talking to the customer: the call ends when they (or the customer) hang up.
            await session.ended.wait()
        await session.hangup("ai", "completed")
        await self._finalize(session)

    async def _finalize(self, session: CallSession) -> None:
        self.sessions.pop(session.call_id, None)
        if session.recorder and session.recorder.seconds >= MIN_RECORDING_SECONDS:
            wav = session.recorder.wav()
            if not session.record_stereo:
                wav = mono_mix_wav(wav) or wav
            try:
                await self.api.upload_recording(session.call_id, wav)
            except ApiError as exc:
                log.warning("recording upload failed for %s: %s", session.call_id, exc)
        await self._event(
            session.call_id,
            session.final_status or "completed",  # "voicemail" when an answering machine picked up (1.8)
            end_reason=session.end_reason or "completed",
            hangup_by=session.hangup_by,
            duration=session.duration,
            transcript=session.transcript or None,
        )

    # ------------------------------------------------------------------ control
    async def hangup(self, call_id: str, reason: str = "manual") -> bool:
        p = self.pending.pop(call_id, None)
        if p:
            p.canceled = True
            await self.transport.hangup(call_id)
            return True
        s = self.sessions.get(call_id)
        if s:
            await s.hangup("system", reason)
            await self.transport.hangup(call_id)
            return True
        if reason == "watchdog":
            # 3.14: the API found a call stuck on a channel we no longer track (e.g. after a restart):
            # still ask the SIM Box (ARI) to drop that channel so the modem is free again.
            await self.transport.hangup(call_id)
            return True
        return False

    async def stop_all(self, org_id: str) -> int:
        """Stop All: end every ringing and live call of this company right now."""
        self.stopped_orgs.add(org_id)
        ids = [c for c, p in self.pending.items() if p.org_id == org_id]
        ids += [c for c, s in self.sessions.items() if s.org_id == org_id]
        for call_id in ids:
            await self.hangup(call_id, "stop_all")
        return len(ids)

    def call_ids(self) -> list[str]:
        """Every call this worker is ringing or talking on (the watchdog compares it with the API)."""
        return list(self.pending) + list(self.sessions)

    def status(self) -> dict:
        return {
            "calls": self.call_ids(),
            "transport": self.transport.name,
            "handler": self.s.handler,
            "handlers": handlers.names(),
            "ringing": [
                {"call_id": c, "org_id": p.org_id, "direction": p.direction} for c, p in self.pending.items()
            ],
            "live": [
                {"call_id": c, "org_id": s.org_id, "direction": s.direction, "seconds": s.duration}
                for c, s in self.sessions.items()
            ],
        }

    async def close(self) -> None:
        for call_id in list(self.sessions):
            await self.hangup(call_id, "shutdown")
        for t in list(self.tasks):
            t.cancel()
        await self.transport.stop()
        await self.api.close()
