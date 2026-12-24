"""Phase 3 tools the AI can use during a phone call (live voice models call them as functions):

* find_free_slots(day?)       -> bookable times from the org's calendar (built-in or Google later)
* book_meeting(start, notes?) -> books it, sends the confirmation (WhatsApp -> SMS -> email); if the
                                 slot is taken the answer carries alternatives to offer
* send_whatsapp(text)         -> "I'll send you the location on WhatsApp" (SMS fallback)

Each tool is one POST to the API's /internal/agent-tools/* with the call id, so every compliance
rule (opt-out, WhatsApp window, consent) is enforced there. Usage:

    tools = CallTools(api_client, call_id)        # when the call has an id (phone calls)
    engine = ConversationEngine(agent, keys, io, tools=tools)
"""

import logging

import httpx

log = logging.getLogger("nida.tools")

TOOL_SPECS = [
    {
        "name": "find_free_slots",
        "description": "List free appointment times. Use before proposing a time to the caller.",
        "parameters": {
            "type": "object",
            "properties": {"day": {"type": "string", "description": "YYYY-MM-DD; empty = from today"}},
        },
    },
    {
        "name": "book_meeting",
        "description": "Book the appointment the caller agreed to (exact start time from find_free_slots).",
        "parameters": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "ISO start time, e.g. 2026-12-14T10:00:00+03:00"},
                "notes": {"type": "string", "description": "Short reason for the meeting"},
            },
            "required": ["start"],
        },
    },
    {
        "name": "send_whatsapp",
        "description": "Send the caller a short WhatsApp message (location, link, brochure) they asked for.",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "The message text"}},
            "required": ["text"],
        },
    },
]
NAMES = {t["name"] for t in TOOL_SPECS}
PATHS = {
    "find_free_slots": "/internal/agent-tools/free-slots",
    "book_meeting": "/internal/agent-tools/book-meeting",
    "send_whatsapp": "/internal/agent-tools/send-whatsapp",
}


class CallTools:
    names = NAMES
    specs = TOOL_SPECS

    def __init__(self, client: httpx.AsyncClient, api_url: str, token: str, call_id: str):
        self.client, self.api_url, self.token, self.call_id = client, api_url.rstrip("/"), token, call_id

    async def run(self, name: str, args: dict) -> dict:
        if name not in NAMES:
            return {"ok": False, "error": "unknown_tool"}
        body: dict = {"call_id": self.call_id}
        if name == "find_free_slots" and args.get("day"):
            body["day"] = str(args["day"])[:10]
        elif name == "book_meeting":
            body["start"] = str(args.get("start", ""))
            body["notes"] = str(args.get("notes", ""))[:2000]
        elif name == "send_whatsapp":
            body["text"] = str(args.get("text", ""))[:1000]
        try:
            r = await self.client.post(
                self.api_url + PATHS[name], json=body, headers={"X-Internal-Token": self.token}, timeout=8
            )
        except httpx.HTTPError as exc:
            log.warning("tool %s failed: %s", name, type(exc).__name__)
            return {"ok": False, "error": "unavailable"}
        if r.status_code >= 400:
            return {"ok": False, "error": f"http_{r.status_code}"}
        try:
            data = r.json()
        except ValueError:
            return {"ok": False, "error": "bad_answer"}
        return data if isinstance(data, dict) else {"ok": False, "error": "bad_answer"}
