"""Live Call Controls, Offline Voice Cloning & EC25 Signal/Human Engine router for Nida AI."""

import os

from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.addon_scope import OrgEngines
from app.live_call_controls import LiveCallController, register_call_controls_routes
from app.modem_signal_human import EC25SignalOptimizer, HumanCallEngine, register_signal_human_routes
from app.voice_cloner import VoiceCloner, register_voice_clone_routes

router = APIRouter(tags=["call-controls-voice-clone"])


def _pick_dir() -> str:
    env_d = os.environ.get("CALL_CONTROLS_DIR")
    if env_d:
        return env_d
    if os.path.isdir("/data/uploads"):
        return "/data/uploads/call_controls"
    return "/tmp/nida_call_controls"


_DATA_DIR = _pick_dir()
_EC25_OPT = EC25SignalOptimizer()  # the modem itself (hardware), shared
# Everything else is per company (settings in Postgres `org_addon_settings`, see app/addon_scope.py).
_HUMAN_ENG = OrgEngines("human_engine", _DATA_DIR, HumanCallEngine)
_CALL_CTRL = OrgEngines(
    "live_call_controls",
    _DATA_DIR,
    lambda d: LiveCallController(d, signal_reader_fn=lambda: _EC25_OPT.last_snapshot),
    files=("call_controls_settings.json",),
)
_VOICE_CLONER = OrgEngines("voice_cloner", _DATA_DIR, VoiceCloner)

register_call_controls_routes(router, _CALL_CTRL, prefix="/api/v1/call-controls")
register_signal_human_routes(router, _EC25_OPT, _HUMAN_ENG, prefix="/api/v1/call-controls")
register_voice_clone_routes(router, _VOICE_CLONER, prefix="/api/v1/voice-clone")


@router.get("/static/live_call_controls_ui.js")
def nida_live_call_controls_js():
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "live_call_controls_ui.js")
    return FileResponse(p, media_type="application/javascript")
