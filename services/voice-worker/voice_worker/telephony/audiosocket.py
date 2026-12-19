"""Asterisk AudioSocket protocol + TCP server.

Each message: 1 byte kind, 2 bytes length (big-endian), payload.
  0x00 hangup · 0x01 call UUID (16 bytes, first message) · 0x03 DTMF digit
  0x10 audio (8 kHz slin, 16-bit LE mono) · 0xff error code
Asterisk dials in with `AudioSocket(<uuid>,<host>:<port>)`; we use the Nida call id as the UUID.
"""

import asyncio
import contextlib
import logging
import struct
import uuid
from collections.abc import Awaitable, Callable

log = logging.getLogger("nida.audiosocket")

KIND_HANGUP = 0x00
KIND_UUID = 0x01
KIND_DTMF = 0x03
KIND_AUDIO = 0x10
KIND_ERROR = 0xFF
MAX_PAYLOAD = 65535


def pack(kind: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too large")
    return struct.pack(">BH", kind, len(payload)) + payload


async def read_message(reader: asyncio.StreamReader) -> tuple[int, bytes] | None:
    """Returns (kind, payload) or None when the socket closed."""
    try:
        head = await reader.readexactly(3)
        kind, length = struct.unpack(">BH", head)
        payload = await reader.readexactly(length) if length else b""
    except (asyncio.IncompleteReadError, ConnectionError):
        return None
    return kind, payload


class AudioSocketLink:
    """Our side of one AudioSocket connection (what the CallSession writes to)."""

    def __init__(self, writer: asyncio.StreamWriter):
        self.writer = writer
        self.closed = False

    async def send_audio(self, frame: bytes) -> None:
        if self.closed:
            return
        try:
            self.writer.write(pack(KIND_AUDIO, frame))
            await self.writer.drain()
        except (ConnectionError, RuntimeError):
            self.closed = True

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        with contextlib.suppress(ConnectionError, RuntimeError):
            self.writer.write(pack(KIND_HANGUP))
            await self.writer.drain()
        with contextlib.suppress(Exception):
            self.writer.close()


# attach(call_id, link) -> session-like object with on_audio/on_dtmf/remote_hangup, or None to refuse.
Attach = Callable[[str, AudioSocketLink], Awaitable[object | None]]


class AudioSocketServer:
    def __init__(self, attach: Attach, host: str = "0.0.0.0", port: int = 9092):  # noqa: S104
        self.attach = attach
        self.host, self.port = host, port
        self.server: asyncio.base_events.Server | None = None

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, self.host, self.port)
        sock = self.server.sockets[0].getsockname()
        self.port = sock[1]
        log.info("AudioSocket listening on %s:%s", self.host, self.port)

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            with contextlib.suppress(Exception):
                await self.server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        link = AudioSocketLink(writer)
        first = await read_message(reader)
        if not first or first[0] != KIND_UUID or len(first[1]) != 16:
            log.warning("AudioSocket: first message was not a call id")
            await link.close()
            return
        call_id = str(uuid.UUID(bytes=first[1]))
        session = await self.attach(call_id, link)
        if session is None:
            log.warning("AudioSocket: unknown call %s, hanging up", call_id)
            await link.close()
            return
        try:
            while True:
                msg = await read_message(reader)
                if msg is None or msg[0] == KIND_HANGUP:
                    break
                kind, payload = msg
                if kind == KIND_AUDIO:
                    await session.on_audio(payload)
                elif kind == KIND_DTMF:
                    await session.on_dtmf(payload.decode("ascii", "ignore"))
                elif kind == KIND_ERROR:
                    log.warning("AudioSocket error from Asterisk on %s: %s", call_id, payload.hex())
                    break
        finally:
            link.closed = True
            with contextlib.suppress(Exception):
                writer.close()
            await session.remote_hangup()
