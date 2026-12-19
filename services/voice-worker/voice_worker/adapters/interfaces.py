"""Interfaces every voice provider implements.

The live call loop (step 1.5) talks only to these, never to a vendor SDK
directly, so providers can be swapped and chained as fallbacks:
realtime (Gemini Live -> OpenAI Realtime) or pipeline (STT + LLM + TTS).
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable


class ProviderHealth(StrEnum):
    green = "green"  # working
    yellow = "yellow"  # degraded / cooling down, fallback in use
    red = "red"  # failing or not configured


@dataclass
class AudioFormat:
    sample_rate: int = 16000
    channels: int = 1
    encoding: str = "pcm_s16le"


@runtime_checkable
class STTProvider(Protocol):
    name: str

    async def health(self) -> ProviderHealth: ...

    def transcribe_stream(
        self, audio: AsyncIterator[bytes], fmt: AudioFormat, language: str
    ) -> AsyncIterator[str]:
        """Yield partial/final transcripts while audio streams in."""
        ...


@runtime_checkable
class TTSProvider(Protocol):
    name: str

    async def health(self) -> ProviderHealth: ...

    def synthesize_stream(self, text: str, voice_id: str, fmt: AudioFormat) -> AsyncIterator[bytes]:
        """Yield audio chunks as soon as they are ready (low latency)."""
        ...


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    async def health(self) -> ProviderHealth: ...

    def complete_stream(self, messages: list[dict], model: str) -> AsyncIterator[str]:
        """Yield text tokens."""
        ...


@runtime_checkable
class RealtimeVoiceProvider(Protocol):
    """Speech-to-speech providers (Gemini Live, OpenAI Realtime)."""

    name: str

    async def health(self) -> ProviderHealth: ...

    async def start_session(self, system_prompt: str, voice_id: str, fmt: AudioFormat) -> str:
        """Open a session and return its id."""
        ...

    async def send_audio(self, session_id: str, chunk: bytes) -> None: ...

    def receive_audio(self, session_id: str) -> AsyncIterator[bytes]: ...

    async def interrupt(self, session_id: str) -> None:
        """Barge-in: stop speaking immediately."""
        ...

    async def close(self, session_id: str) -> None: ...
