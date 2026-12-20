"""Call recordings on a local volume, one folder per org: <RECORDINGS_DIR>/<org_id>/<yyyy-mm>/<call_id>.wav"""

import io
import uuid
import wave
from datetime import datetime
from pathlib import Path

from app.config import get_settings


def root() -> Path:
    return Path(get_settings().recordings_dir)


def save(org_id: uuid.UUID, call_id: uuid.UUID, data: bytes, when: datetime) -> tuple[str, int]:
    """Store a WAV file; returns the path relative to the recordings root and its size."""
    rel = Path(str(org_id)) / when.strftime("%Y-%m") / f"{call_id}.wav"
    full = root() / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    tmp = full.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(full)
    return str(rel), len(data)


def path_for(org_id: uuid.UUID, rel: str) -> Path | None:
    """Resolve a stored path, refusing anything outside the org's own folder."""
    base = (root() / str(org_id)).resolve()
    full = (root() / rel).resolve()
    if base not in full.parents or not full.is_file():
        return None
    return full


def delete(org_id: uuid.UUID, rel: str) -> None:
    p = path_for(org_id, rel)
    if p:
        p.unlink(missing_ok=True)


def is_wav(data: bytes) -> bool:
    return len(data) > 44 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def channels(org_id: uuid.UUID, rel: str | None) -> int:
    """1 = one mixed track, 2 = stereo (left = customer, right = AI); 0 = no readable recording."""
    p = path_for(org_id, rel) if rel else None
    if p is None:
        return 0
    try:
        with wave.open(str(p)) as w:
            return w.getnchannels()
    except (wave.Error, EOFError, OSError):
        return 0


def split_stereo(data: bytes) -> tuple[bytes, bytes] | None:
    """Stereo recordings: left = customer, right = AI agent. Returns two mono WAVs (None if mono)."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            if w.getnchannels() != 2:
                return None
            width, rate, frames = w.getsampwidth(), w.getframerate(), w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        return None
    left, right = bytearray(), bytearray()
    step = width * 2
    for i in range(0, len(frames) - step + 1, step):
        left += frames[i : i + width]
        right += frames[i + width : i + step]
    return _mono(bytes(left), width, rate), _mono(bytes(right), width, rate)


def _mono(pcm: bytes, width: int, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()
