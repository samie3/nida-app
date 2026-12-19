"""Speech-to-speech sessions: Gemini Live (primary) and OpenAI Realtime, over WebSockets.

`connect()` opens the session and waits for the provider to accept the setup, so a rejected key,
a rate limit or a timeout surfaces as `ProviderError` *inside* the key-managed call: the worker then
tries the next key, then the next provider, then falls back to the STT -> LLM -> TTS pipeline.

Both sessions expose the same small surface (send audio/text, read events, interrupt, close) and two
tools the model can call: `search_knowledge(query)` and `end_call()`.
"""

import asyncio
import base64
import contextlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import websockets
from websockets.exceptions import InvalidStatus, WebSocketException

from voice_worker.engine.speech import resample
from voice_worker.errors import ProviderError

IN_RATE = 16000  # what the browser / phone sends us
OUT_RATE = 24000  # what we play back
DEFAULT_MODEL = {"gemini": "gemini-live-2.5-flash-preview", "openai": "gpt-realtime"}
STOCK_DEFAULT_VOICE = {"gemini": "Kore", "openai": "marin"}

TOOLS = [
    {
        "name": "search_knowledge",
        "description": (
            "Search the business knowledge base (prices, policies, services, FAQs) "
            "before answering a factual question."
        ),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "The caller's question"}},
            "required": ["query"],
        },
    },
    {
        "name": "end_call",
        "description": "Hang up after you have said goodbye.",
        "parameters": {"type": "object", "properties": {}},
    },
]


@dataclass
class RealtimeSetup:
    system_prompt: str
    voice: str = ""
    language: str = "ar"
    tools: list[dict] = field(default_factory=lambda: list(TOOLS))


@dataclass
class RTEvent:
    kind: str  # audio | user_text | bot_text | interrupted | turn_complete | tool_call | closed
    audio: bytes = b""
    text: str = ""
    call_id: str = ""
    name: str = ""
    args: dict = field(default_factory=dict)


def _status_error(exc: Exception) -> ProviderError:
    if isinstance(exc, InvalidStatus):
        return ProviderError.from_status(exc.response.status_code)
    if isinstance(exc, TimeoutError | asyncio.TimeoutError):
        return ProviderError("timeout", "realtime setup timed out")
    if isinstance(exc, OSError | WebSocketException):
        return ProviderError("network", type(exc).__name__)
    return ProviderError("server", type(exc).__name__)


class GeminiLiveSession:
    provider = "gemini"

    def __init__(self, ws):
        self.ws = ws

    @classmethod
    async def connect(cls, key: str, config: dict, setup: RealtimeSetup, timeout: float = 8.0):
        model = (config or {}).get("realtime_model") or DEFAULT_MODEL["gemini"]
        url = (
            "wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
        )
        try:
            ws = await asyncio.wait_for(
                websockets.connect(url, additional_headers={"x-goog-api-key": key}, max_size=None), timeout
            )
            await ws.send(
                json.dumps(
                    {
                        "setup": {
                            "model": f"models/{model}",
                            "generationConfig": {
                                "responseModalities": ["AUDIO"],
                                "speechConfig": {
                                    "voiceConfig": {
                                        "prebuiltVoiceConfig": {
                                            "voiceName": setup.voice or STOCK_DEFAULT_VOICE["gemini"]
                                        }
                                    }
                                },
                            },
                            "systemInstruction": {"parts": [{"text": setup.system_prompt}]},
                            "tools": [{"functionDeclarations": setup.tools}],
                            "inputAudioTranscription": {},
                            "outputAudioTranscription": {},
                        }
                    }
                )
            )
            while True:  # wait for the provider to accept the setup
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout))
                if "setupComplete" in msg:
                    break
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _status_error(exc) from exc
        return cls(ws)

    async def send_audio(self, pcm16k: bytes) -> None:
        await self.ws.send(
            json.dumps(
                {
                    "realtimeInput": {
                        "audio": {
                            "data": base64.b64encode(pcm16k).decode(),
                            "mimeType": f"audio/pcm;rate={IN_RATE}",
                        }
                    }
                }
            )
        )

    async def send_text(self, text: str) -> None:
        await self.ws.send(
            json.dumps(
                {
                    "clientContent": {
                        "turns": [{"role": "user", "parts": [{"text": text}]}],
                        "turnComplete": True,
                    }
                }
            )
        )

    async def send_tool_result(self, call_id: str, name: str, result: dict) -> None:
        await self.ws.send(
            json.dumps(
                {"toolResponse": {"functionResponses": [{"id": call_id, "name": name, "response": result}]}}
            )
        )

    async def interrupt(self) -> None:
        return None  # Gemini stops by itself when it hears the caller (we flush our playback)

    async def events(self) -> AsyncIterator[RTEvent]:
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                sc = msg.get("serverContent") or {}
                for part in (sc.get("modelTurn") or {}).get("parts", []):
                    data = (part.get("inlineData") or {}).get("data")
                    if data:
                        yield RTEvent("audio", audio=base64.b64decode(data))
                if (sc.get("inputTranscription") or {}).get("text"):
                    yield RTEvent("user_text", text=sc["inputTranscription"]["text"])
                if (sc.get("outputTranscription") or {}).get("text"):
                    yield RTEvent("bot_text", text=sc["outputTranscription"]["text"])
                if sc.get("interrupted"):
                    yield RTEvent("interrupted")
                if sc.get("turnComplete"):
                    yield RTEvent("turn_complete")
                for fc in (msg.get("toolCall") or {}).get("functionCalls", []):
                    yield RTEvent(
                        "tool_call",
                        call_id=fc.get("id", ""),
                        name=fc.get("name", ""),
                        args=fc.get("args") or {},
                    )
                if "goAway" in msg:
                    break
        except WebSocketException:
            pass
        yield RTEvent("closed")

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self.ws.close()


class OpenAIRealtimeSession:
    provider = "openai"

    def __init__(self, ws):
        self.ws = ws

    @classmethod
    async def connect(cls, key: str, config: dict, setup: RealtimeSetup, timeout: float = 8.0):
        model = (config or {}).get("realtime_model") or DEFAULT_MODEL["openai"]
        try:
            ws = await asyncio.wait_for(
                websockets.connect(
                    f"wss://api.openai.com/v1/realtime?model={model}",
                    additional_headers={"Authorization": f"Bearer {key}"},
                    max_size=None,
                ),
                timeout,
            )
            await ws.send(
                json.dumps(
                    {
                        "type": "session.update",
                        "session": {
                            "type": "realtime",
                            "instructions": setup.system_prompt,
                            "audio": {
                                "input": {
                                    "format": {"type": "audio/pcm", "rate": OUT_RATE},
                                    "turn_detection": {"type": "server_vad"},
                                    "transcription": {"model": "gpt-4o-mini-transcribe"},
                                },
                                "output": {
                                    "format": {"type": "audio/pcm", "rate": OUT_RATE},
                                    "voice": setup.voice or STOCK_DEFAULT_VOICE["openai"],
                                },
                            },
                            "tools": [{"type": "function", **t} for t in setup.tools],
                        },
                    }
                )
            )
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout))
                if msg.get("type") == "error":
                    raise ProviderError("bad_request", str((msg.get("error") or {}).get("message", ""))[:200])
                if msg.get("type") == "session.updated":
                    break
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _status_error(exc) from exc
        return cls(ws)

    async def send_audio(self, pcm16k: bytes) -> None:
        pcm = resample(pcm16k, IN_RATE, OUT_RATE)
        await self.ws.send(
            json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode()})
        )

    async def send_text(self, text: str) -> None:
        await self.ws.send(
            json.dumps(
                {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": text}],
                    },
                }
            )
        )
        await self.ws.send(json.dumps({"type": "response.create"}))

    async def send_tool_result(self, call_id: str, name: str, result: dict) -> None:
        await self.ws.send(
            json.dumps(
                {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": json.dumps(result),
                    },
                }
            )
        )
        await self.ws.send(json.dumps({"type": "response.create"}))

    async def interrupt(self) -> None:
        with contextlib.suppress(Exception):
            await self.ws.send(json.dumps({"type": "response.cancel"}))

    async def events(self) -> AsyncIterator[RTEvent]:
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                t = msg.get("type", "")
                if t in ("response.output_audio.delta", "response.audio.delta"):
                    yield RTEvent("audio", audio=base64.b64decode(msg.get("delta", "")))
                elif t == "conversation.item.input_audio_transcription.completed":
                    yield RTEvent("user_text", text=msg.get("transcript", ""))
                elif t in ("response.output_audio_transcript.done", "response.audio_transcript.done"):
                    yield RTEvent("bot_text", text=msg.get("transcript", ""))
                elif t == "input_audio_buffer.speech_started":
                    yield RTEvent("interrupted")
                elif t == "response.done":
                    yield RTEvent("turn_complete")
                elif t == "response.function_call_arguments.done":
                    try:
                        args = json.loads(msg.get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    yield RTEvent(
                        "tool_call", call_id=msg.get("call_id", ""), name=msg.get("name", ""), args=args
                    )
        except WebSocketException:
            pass
        yield RTEvent("closed")

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self.ws.close()


SESSIONS = {"gemini": GeminiLiveSession, "openai": OpenAIRealtimeSession}


async def connect(provider: str, key: str, config: dict, setup: RealtimeSetup):
    cls = SESSIONS.get(provider)
    if cls is None:
        raise ProviderError("unsupported", f"{provider} has no realtime voice")
    return await cls.connect(key, config, setup)
