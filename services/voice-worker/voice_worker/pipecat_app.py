"""Pipecat glue: browser WebSocket -> Silero VAD -> our conversation engine -> paced audio out.

Pipecat (BSD-2) gives us the real-time plumbing: the WebSocket transport, Silero voice activity
detection, audio pacing and instant interruption (an InterruptionFrame empties the output queue).
All call *behaviour* (wait-for-callee, barge-in decisions, fillers, silence, polite close, provider
fallback) lives in `voice_worker.engine`, which is plain Python and fully unit-tested.

Browser wire format (same socket):
  * binary  -> 16 kHz mono PCM16 from the mic;  server binary -> 24 kHz mono PCM16 to play
  * text    -> JSON control: {"type": "text", "text": "..."} typed message, {"type": "hangup"}
  * server  -> JSON events: state / transcript / mode / fallback / sound / interrupt / ended / error
"""

import contextlib
import json
import logging
from collections.abc import Callable

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    CancelFrame,
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    OutputTransportMessageFrame,
    OutputTransportMessageUrgentFrame,
    StartFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.base_serializer import FrameSerializer
from pipecat.workers.runner import WorkerRunner

from voice_worker.engine.conversation import IN_RATE, OUT_RATE, ConversationEngine

log = logging.getLogger("nida.voice")
MAX_CONTROL_BYTES = 8192


class BrowserSerializer(FrameSerializer):
    async def serialize(self, frame: Frame) -> str | bytes | None:
        if isinstance(frame, OutputAudioRawFrame):
            return frame.audio
        if isinstance(frame, InterruptionFrame):
            return json.dumps({"type": "interrupt"})
        if isinstance(frame, OutputTransportMessageFrame | OutputTransportMessageUrgentFrame):
            if self.should_ignore_frame(frame) or not isinstance(frame.message, dict):
                return None
            return json.dumps(frame.message, ensure_ascii=False)
        return None

    async def deserialize(self, data: str | bytes) -> Frame | None:
        if isinstance(data, bytes | bytearray):
            audio = bytes(data[: len(data) - (len(data) % 2)])
            return InputAudioRawFrame(audio=audio, sample_rate=IN_RATE, num_channels=1) if audio else None
        if len(data) > MAX_CONTROL_BYTES:
            return None
        try:
            msg = json.loads(data)
        except json.JSONDecodeError:
            return None
        return InputTransportMessageFrame(message=msg) if isinstance(msg, dict) else None


class PhoneLineIO:
    """ "Phone line" browser test: the caller's mic and the AI's voice both go through an 8 kHz line
    (the same filters as a real SIM Box call), so the owner hears exactly what a customer hears."""

    def __init__(self, inner):
        from voice_worker.telephony.audio import PHONE_RATE, Resampler

        self.inner = inner
        self._out_down, self._out_up = Resampler(OUT_RATE, PHONE_RATE), Resampler(PHONE_RATE, OUT_RATE)
        self._in_down, self._in_up = Resampler(IN_RATE, PHONE_RATE), Resampler(PHONE_RATE, IN_RATE)

    async def play(self, pcm: bytes) -> None:
        await self.inner.play(self._out_up.process(self._out_down.process(pcm)))

    async def flush(self) -> None:
        self._out_down.reset()
        self._out_up.reset()
        await self.inner.flush()

    async def event(self, data: dict) -> None:
        await self.inner.event(data)

    async def hang_up(self) -> None:
        await self.inner.hang_up()

    def narrow(self, pcm16k: bytes) -> bytes:
        return self._in_up.process(self._in_down.process(pcm16k))


class EngineProcessor(FrameProcessor):
    """Feeds pipeline frames to the engine and gives the engine a way to speak (EngineIO)."""

    def __init__(self, engine_factory: Callable[["EngineProcessor"], ConversationEngine], **kwargs):
        super().__init__(**kwargs)
        self.engine = engine_factory(self)
        self._ended = False

    # ---- EngineIO ----
    async def play(self, pcm: bytes) -> None:
        if not self._ended:
            await self.push_frame(OutputAudioRawFrame(audio=pcm, sample_rate=OUT_RATE, num_channels=1))

    async def flush(self) -> None:
        if not self._ended:
            await self.broadcast_interruption()

    async def event(self, data: dict) -> None:
        if not self._ended:
            await self.push_frame(OutputTransportMessageUrgentFrame(message=data))

    async def hang_up(self) -> None:
        if not self._ended:
            self._ended = True
            await self.push_frame(EndFrame())  # lets the goodbye finish playing, then closes

    # ---- frames in ----
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame):
            await self.push_frame(frame, direction)
            self.create_task(self.engine.start())
        elif isinstance(frame, InputAudioRawFrame):
            io = getattr(self.engine, "io", None)
            await self.engine.on_audio(io.narrow(frame.audio) if isinstance(io, PhoneLineIO) else frame.audio)
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            await self.engine.on_user_started()
            await self.push_frame(frame, direction)
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            await self.engine.on_user_stopped()
            await self.push_frame(frame, direction)
        elif isinstance(frame, InputTransportMessageFrame):
            if direction == FrameDirection.DOWNSTREAM:
                await self._control(frame.message)
        elif isinstance(frame, BotStartedSpeakingFrame):
            if direction == FrameDirection.UPSTREAM:
                await self.engine.on_bot_started()
            await self.push_frame(frame, direction)
        elif isinstance(frame, BotStoppedSpeakingFrame):
            if direction == FrameDirection.UPSTREAM:
                await self.engine.on_bot_stopped()
            await self.push_frame(frame, direction)
        elif isinstance(frame, EndFrame | CancelFrame):
            self._ended = True
            self.engine._closed = True
            await self.push_frame(frame, direction)
        else:
            await self.push_frame(frame, direction)

    async def _control(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "text":
            await self.engine.on_user_text(str(msg.get("text", "")))
        elif kind == "hangup":
            await self.engine.hang_up("user")


def build_pipeline(transport, engine_factory, vad_params: VADParams | None = None) -> Pipeline:
    vad = VADProcessor(
        vad_analyzer=SileroVADAnalyzer(
            sample_rate=IN_RATE, params=vad_params or VADParams(confidence=0.7, start_secs=0.2, stop_secs=0.7)
        )
    )
    return Pipeline([transport.input(), vad, EngineProcessor(engine_factory), transport.output()])


async def run_browser_session(websocket, engine_factory, max_minutes: int = 15) -> None:
    from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport

    transport = FastAPIWebsocketTransport(
        websocket,
        FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            audio_in_sample_rate=IN_RATE,
            audio_out_sample_rate=OUT_RATE,
            serializer=BrowserSerializer(),
            session_timeout=max_minutes * 60,
            allowed_origins=[],  # origin already checked by the route
        ),
    )
    worker = PipelineWorker(
        build_pipeline(transport, engine_factory),
        params=PipelineParams(audio_in_sample_rate=IN_RATE, audio_out_sample_rate=OUT_RATE),
        enable_rtvi=False,
        cancel_on_idle_timeout=False,
        idle_timeout_secs=None,
    )

    @transport.event_handler("on_client_disconnected")
    async def _gone(_transport, _ws):
        with contextlib.suppress(Exception):
            await worker.cancel()

    @transport.event_handler("on_session_timeout")
    async def _timeout(_transport, _ws):
        with contextlib.suppress(Exception):
            await worker.cancel()

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    await runner.run()
