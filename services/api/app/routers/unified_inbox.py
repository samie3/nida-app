"""Unified Inbox & Auto-CRM router for Nida AI."""

import os

from fastapi import APIRouter

from app.addon_scope import OrgEngines
from app.unified_inbox import UnifiedInboxStore

router = APIRouter(prefix="/api/v1/inbox", tags=["unified-inbox"])


def _pick_dir() -> str:
    env_d = os.environ.get("UNIFIED_INBOX_DIR")
    if env_d:
        return env_d
    if os.path.isdir("/data/uploads"):
        return "/data/uploads/unified_inbox"
    return "/tmp/nida_unified_inbox"


# One inbox per company; settings (mail password) saved encrypted in Postgres, see app/addon_scope.py.
_INBOX = OrgEngines(
    "unified_inbox", _pick_dir, UnifiedInboxStore, files=("unified_inbox_settings.json",), secret=True
)


@router.get("/settings")
def inbox_settings_get():
    return _INBOX.get_settings()


@router.post("/settings")
def inbox_settings_set(body: dict):
    return _INBOX.update_settings(body or {})


@router.get("/stats")
def inbox_stats():
    return _INBOX.get_stats()


@router.get("/threads")
def inbox_threads(channel: str = "all", q: str = "", limit: int = 50):
    return {"ok": True, "threads": _INBOX.list_threads(channel_group=channel, q=q, limit=limit)}


@router.get("/threads/{thread_id}")
def inbox_thread_detail(thread_id: int):
    return _INBOX.get_thread_detail(thread_id)


@router.post("/ingest")
def inbox_ingest(body: dict):
    b = body or {}
    return _INBOX.ingest_message(
        channel=b.get("channel", "dm"),
        body=b.get("body", ""),
        contact_name=b.get("contact_name", ""),
        sender=b.get("sender", ""),
        phone=b.get("phone", ""),
        email=b.get("email", ""),
        handle=b.get("handle", ""),
        subject=b.get("subject", ""),
        external_id=b.get("external_id", ""),
        direction=b.get("direction", "inbound"),
        company=b.get("company", ""),
        use_llm=b.get("use_llm", None),
    )


@router.post("/reply")
def inbox_reply(body: dict):
    b = body or {}
    return _INBOX.reply_to_thread(
        thread_id=int(b.get("thread_id", 0)),
        body=b.get("body", ""),
        approve_message_id=b.get("approve_message_id"),
        dismiss_message_id=b.get("dismiss_message_id"),
        generate_only=bool(b.get("generate_only", False)),
    )


@router.get("/crm")
def inbox_crm_list(stage: str = "all", limit: int = 100):
    return {"ok": True, "cards": _INBOX.list_crm_cards(stage=stage, limit=limit)}


@router.post("/crm")
def inbox_crm_update(body: dict):
    b = body or {}
    return _INBOX.update_crm_card(int(b.get("thread_id", 0)), b)


@router.get("/posts")
def inbox_posts_list(status: str = "all", limit: int = 50):
    return {"ok": True, "posts": _INBOX.list_posts(status=status, limit=limit)}


@router.post("/posts")
def inbox_posts_enqueue(body: dict):
    b = body or {}
    if b.get("post_id") and b.get("status"):
        return _INBOX.update_post_status(int(b["post_id"]), str(b["status"]))
    return _INBOX.enqueue_post(
        platform=b.get("platform", "instagram"),
        content=b.get("content", ""),
        media_url=b.get("media_url", ""),
        scheduled_at=b.get("scheduled_at", ""),
    )


@router.post("/email-test")
def inbox_email_test(body: dict = None):
    return _INBOX.test_email_connection(body or None)
