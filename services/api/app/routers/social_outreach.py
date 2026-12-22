"""Multi-Platform Social Outreach & Lead Finder router for Nida AI."""

import os

from fastapi import APIRouter

from app.addon_scope import OrgEngines
from app.config import get_settings
from app.social_outreach import SocialOutreachStore

router = APIRouter(prefix="/api/v1/social-outreach", tags=["social-outreach"])


def _pick_dir() -> str:
    env_d = os.environ.get("SOCIAL_OUTREACH_DIR")
    if env_d:
        return env_d
    if os.path.isdir("/data/uploads"):
        return "/data/uploads/social_outreach"
    return "/tmp/nida_social_outreach"


# One store per company; settings in Postgres `org_addon_settings`, see app/addon_scope.py.
_SOCIAL = OrgEngines(
    "social_outreach", _pick_dir, SocialOutreachStore, files=("social_outreach_settings.json",), secret=True
)


@router.get("/settings")
def get_so_settings():
    return _SOCIAL.get_settings()


@router.post("/settings")
def update_so_settings(body: dict):
    return _SOCIAL.update_settings(body or {})


@router.post("/connect")
def connect_so_platform(body: dict):
    b = body or {}
    return _SOCIAL.connect_platform(
        platform=b.get("platform", ""),
        # Opening a browser on the server is the legacy connect flow: admins only (router guard) and
        # only when SOCIAL_BROWSER_CONNECT=true. The Social screen connects through official APIs.
        launch=bool(b.get("launch", False)) and get_settings().social_browser_connect,
        mark_connected=b.get("mark_connected", None),
    )


@router.get("/dork-plan")
def get_so_dork_plan(limit: int = 20):
    return _SOCIAL.build_dork_plan(limit=limit)


@router.post("/dork-plan")
def post_so_dork_plan(body: dict):
    b = body or {}
    return _SOCIAL.build_dork_plan(
        platforms=b.get("platforms"),
        keywords=b.get("keywords"),
        locations=b.get("locations"),
        niche=b.get("niche"),
        limit=int(b.get("limit", 20)),
    )


@router.get("/queue")
def get_so_queue(status: str = None, platform: str = None, limit: int = 100):
    return _SOCIAL.get_queue(status=status, platform=platform, limit=limit)


@router.post("/enqueue")
def post_so_enqueue(body: dict):
    b = body or {}
    return _SOCIAL.enqueue_action(
        platform=b.get("platform", ""),
        action_type=b.get("action_type", "dm"),
        handle=b.get("handle", ""),
        body=b.get("body", ""),
        lead_name=b.get("lead_name", ""),
        target_url=b.get("target_url", ""),
        topic=b.get("topic", ""),
        lang=b.get("lang", ""),
    )


@router.get("/stats")
def get_so_stats():
    return _SOCIAL.get_stats()
