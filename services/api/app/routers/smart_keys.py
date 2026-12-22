"""Universal Paste-Any-API-Key Auto-Detector router for Nida AI."""

import os

from fastapi import APIRouter

from app.addon_scope import OrgEngines
from app.smart_key_detect import SmartKeyStore

router = APIRouter(prefix="/api/v1/keys", tags=["smart-keys"])


def _pick_dir() -> str:
    env_d = os.environ.get("SMART_KEYS_DIR")
    if env_d:
        return env_d
    if os.path.isdir("/data/uploads"):
        return "/data/uploads/smart_keys"
    return "/tmp/nida_smart_keys"


# One key list per company, saved encrypted in Postgres `org_addon_settings`, see app/addon_scope.py.
_STORE = OrgEngines("smart_keys", _pick_dir, SmartKeyStore, files=("smart_keys.json",), secret=True)


@router.get("/auto-detect")
def smart_keys_summary():
    return _STORE.list_summary()


@router.post("/auto-detect")
def smart_keys_auto_detect(body: dict):
    b = body or {}
    return _STORE.auto_detect_and_add(
        str(b.get("text") or b.get("key") or ""),
        probe=bool(b.get("probe", True)),
    )
