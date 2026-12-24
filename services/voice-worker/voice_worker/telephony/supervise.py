"""Live call supervision: listen, whisper, take over (Phase 3.4).

Design: the voice-worker already carries both sides of every call (Asterisk AudioSocket = customer
audio in, AI audio out), so supervision happens here instead of in Asterisk:

    browser --WS /ws/supervise?ticket=...--> voice-worker --(CallSession)--> AudioSocket --> customer
      <- binary: mixed call audio (8 kHz PCM16, 20 ms frames)
      <- JSON:   ready / transcript / takeover / release / ended / error
      -> JSON:   {"type":"whisper","text":...}  coaching only the AI hears (the agent handler receives it)
                 {"type":"takeover"} / {"type":"release"} / {"type":"hangup"}
      -> binary: the supervisor's microphone (8 kHz PCM16), sent to the customer only during takeover

The ticket comes from the API (`POST /calls/{id}/supervise`, role agent+, audited) and is checked by
`/internal/supervise/resolve`; it is single-use and says the highest mode allowed
(listen < whisper < takeover).

Alternative kept for later (docs/DECISIONS.md): Asterisk ChanSpy/ARI snoop channels for a supervisor on
a SIP desk phone. Not needed while every call's media flows through this service.
"""

import asyncio
import contextlib
import json
import logging

import httpx
from fastapi import WebSocket, WebSocketDisconnect

log = logging.getLogger("nida.supervise")
RANK = {"listen": 0, "whisper": 1, "takeover": 2}
CLOSE_BAD_TICKET, CLOSE_BAD_ORIGIN, CLOSE_NOT_LIVE, CLOSE_NOT_CONFIGURED = 4401, 4403, 4404, 4503


async def resolve_supervise_ticket(
    client: httpx.AsyncClient, api_url: str, token: str, ticket: str
) -> dict | None:
    try:
        r = await client.post(
            f"{api_url.rstrip('/')}/internal/supervise/resolve",
            json={"ticket": ticket},
            headers={"X-Internal-Token": token},
        )
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    try:
        data = r.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def run_supervisor(websocket: WebSocket, session, claims: dict) -> None:
    """Pump audio both ways until the call or the browser goes away."""
    allowed = RANK.get(claims.get("mode", "listen"), 0)
    who = claims.get("email") or claims.get("user_id") or "supervisor"
    queue = session.add_monitor()
    sent_lines = len(session.transcript)
    await websocket.send_text(
        json.dumps({"type": "ready", "mode": claims.get("mode", "listen"), "call_id": session.call_id})
    )

    async def downstream() -> None:
        nonlocal sent_lines
        while not session.ended.is_set():
            try:
                frame = await asyncio.wait_for(queue.get(), timeout=0.5)
                await websocket.send_bytes(frame)
            except TimeoutError:
                pass
            if len(session.transcript) > sent_lines:
                for line in session.transcript[sent_lines:]:
                    await websocket.send_text(json.dumps({"type": "transcript", **line}))
                sent_lines = len(session.transcript)
        await websocket.send_text(json.dumps({"type": "ended", "reason": session.end_reason or "completed"}))

    async def upstream() -> None:
        while not session.ended.is_set():
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                return
            if msg.get("bytes") is not None:
                if session.takeover and allowed >= RANK["takeover"]:
                    await session.inject(msg["bytes"])
                continue
            try:
                data = json.loads(msg.get("text") or "{}")
            except ValueError:
                continue
            kind = data.get("type")
            if kind == "whisper" and allowed >= RANK["whisper"]:
                await session.whisper(str(data.get("text", "")), who)
            elif kind == "takeover" and allowed >= RANK["takeover"]:
                await session.take_over(who)
                await websocket.send_text(json.dumps({"type": "takeover", "by": who}))
            elif kind == "release" and allowed >= RANK["takeover"]:
                await session.release()
                await websocket.send_text(json.dumps({"type": "release"}))
            elif kind == "hangup" and allowed >= RANK["takeover"]:
                await session.hangup("supervisor", "supervisor_hangup")
            elif kind in ("whisper", "takeover", "release", "hangup"):
                await websocket.send_text(json.dumps({"type": "error", "error": "not_allowed"}))

    tasks = [asyncio.create_task(downstream()), asyncio.create_task(upstream())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(BaseException):
                await t
        session.remove_monitor(queue)
        # A supervisor who took over and leaves hands the call back instead of leaving silence.
        if session.takeover and not session.ended.is_set():
            await session.release()
