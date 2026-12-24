"""Call handlers: what talks to the caller once a phone call is connected.

A handler is `async def handler(session: CallSession) -> None`. When it returns, the call is
hung up (if it is not already). Built in:

* "echo": test handler for the SIM Box. Says nothing first (like the AI on outbound calls), then
  plays the caller's own voice back half a second later, and hangs up after `ECHO_MAX_SECONDS`.
* "silent": answers and listens only (useful to test recording).

The conversation engine (step 1.5) registers "agent":
    from voice_worker.telephony import register_handler
    register_handler("agent", my_agent_handler)
"auto" picks "agent" when registered, else "echo".
"""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable

from voice_worker.config import env_number
from voice_worker.telephony.audio import FRAME_MS
from voice_worker.telephony.session import CallSession

Handler = Callable[[CallSession], Awaitable[None]]
_handlers: dict[str, Handler] = {}


def register_handler(name: str, handler: Handler) -> None:
    _handlers[name] = handler


def unregister_handler(name: str) -> None:
    _handlers.pop(name, None)


def names() -> list[str]:
    return sorted(_handlers)


def resolve(name: str) -> tuple[str, Handler]:
    name = (name or "auto").lower()
    if name == "auto":
        name = "agent" if "agent" in _handlers else "echo"
    if name not in _handlers:
        raise LookupError(f"unknown call handler {name!r}; have {names()}")
    return name, _handlers[name]


async def echo_handler(session: CallSession, delay_ms: int = 500, max_seconds: float | None = None) -> None:
    max_seconds = max_seconds or env_number("ECHO_MAX_SECONDS", 60.0)
    delay = deque()
    frames_delay = max(1, delay_ms // FRAME_MS)
    session.add_transcript("system", "echo test")

    async def run() -> None:
        async for frame in session.frames():
            delay.append(frame)
            if len(delay) > frames_delay:
                await session.play(delay.popleft())

    try:
        await asyncio.wait_for(run(), timeout=max_seconds)
    except TimeoutError:
        await session.hangup("ai", "echo_done")


async def silent_handler(session: CallSession) -> None:
    async for _ in session.frames():
        pass


register_handler("echo", echo_handler)
register_handler("silent", silent_handler)
