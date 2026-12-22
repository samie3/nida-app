"""Universal Paste-Any-API-Key Auto-Detector router for Nida AI."""

import os

from fastapi import APIRouter

from app.smart_key_detect import SmartKeyStore

router = APIRouter(prefix="/api/v1/keys", tags=["smart-keys"])


def _pick_dir() -> str:
    env_d = os.environ.get("SMART_KEYS_DIR")
    if env_d:
        return env_d
    if os.path.isdir("/data/uploads"):
        return "/data/uploads/smart_keys"
    return "/tmp/nida_smart_keys"


_STORE = SmartKeyStore(_pick_dir())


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
