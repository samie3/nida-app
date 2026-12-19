"""1.9 The company's own sounds on real phone calls.

Sounds are uploaded in Voice Studio (MP3 or WAV) and linked to an agent:
`agent["sounds"] = {"greeting": id, "closing": id, "thinking": id, "hold": id, "ambience": id,
"ambience_volume": 0.15}`. On a phone call they are:

* greeting  - played once, just before the AI's first words,
* closing   - played once after the AI's goodbye, right before it hangs up,
* thinking  - played while the AI waits on a slow reply (instead of a spoken filler); cut the moment
              the AI starts talking or the caller speaks,
* hold      - played while the AI runs a call tool (booking a meeting...); cut the same way,
* ambience  - background (office sounds), looped under the whole call at a low volume.

Each file is fetched once from the API (`/internal/calls/{call}/sounds/{id}`, same company only),
decoded once to the phone format (8 kHz, mono, 16-bit) and cached in memory. WAV needs nothing but the
standard library + numpy; MP3 (and OGG/FLAC) uses `soundfile` (libsndfile, BSD-3 wrapper, ships in its
wheel). Decoding runs in a thread so the line never stutters. A missing, broken or slow sound is
skipped silently: it can never block or crash a call.
"""

import asyncio
import contextlib
import io
import logging
import wave
from collections import OrderedDict
from collections.abc import Awaitable, Callable

import numpy as np

from voice_worker.telephony.audio import FRAME_BYTES, PHONE_RATE

log = logging.getLogger("nida.sounds")

SLOTS = ("greeting", "closing", "thinking", "hold", "ambience")
# Longest part of each sound we keep (seconds): a long file never turns into a long silence for the AI.
MAX_SECONDS = {"greeting": 12.0, "closing": 12.0, "thinking": 8.0, "hold": 60.0, "ambience": 60.0}
DEFAULT_AMBIENCE_VOLUME = 0.15
MAX_AMBIENCE_VOLUME = 0.5  # background never louder than half (the AI must stay clear)
MAX_FILE_BYTES = 12 * 1024 * 1024


class SoundError(Exception):
    pass


# ---------------------------------------------------------------------- decoding
def _wav_samples(data: bytes) -> tuple[np.ndarray, int]:
    """float32 mono samples in [-1, 1] and the sample rate, from a PCM WAV (8/16/24/32-bit)."""
    with wave.open(io.BytesIO(data), "rb") as w:
        channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(w.getnframes())
    if channels < 1 or rate < 1000:
        raise SoundError("bad_wav_header")
    if width == 1:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        x = np.frombuffer(raw[: len(raw) - len(raw) % 2], dtype="<i2").astype(np.float32) / 32768.0
    elif width == 3:
        b = np.frombuffer(raw[: len(raw) - len(raw) % 3], dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v & 0x800000, v - 0x1000000, v)
        x = v.astype(np.float32) / 8388608.0
    elif width == 4:
        x = np.frombuffer(raw[: len(raw) - len(raw) % 4], dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise SoundError("bad_wav_width")
    n = len(x) - len(x) % channels
    return x[:n].reshape(-1, channels).mean(axis=1), rate


def _soundfile_samples(data: bytes) -> tuple[np.ndarray, int]:
    try:
        import soundfile
    except Exception as exc:  # noqa: BLE001 - optional decoder
        raise SoundError("no_mp3_decoder") from exc
    try:
        x, rate = soundfile.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except Exception as exc:  # noqa: BLE001 - libsndfile refuses the file
        raise SoundError(f"undecodable: {type(exc).__name__}") from exc
    return x.mean(axis=1), int(rate)


def _lowpass(x: np.ndarray, src_rate: int, cutoff: float) -> np.ndarray:
    """Windowed-sinc FIR low-pass before downsampling (no metallic aliasing on music)."""
    taps = 63
    fc = cutoff / src_rate
    n = np.arange(taps) - (taps - 1) / 2
    h = 2 * fc * np.sinc(2 * fc * n) * np.hamming(taps)
    h /= h.sum()
    return np.convolve(x, h, mode="same").astype(np.float32)


def to_phone(x: np.ndarray, rate: int, max_seconds: float | None = None) -> bytes:
    """float mono samples at any rate -> 8 kHz mono PCM16 (little-endian)."""
    if max_seconds:
        x = x[: int(rate * max_seconds)]
    if len(x) == 0:
        return b""
    if rate != PHONE_RATE:
        if rate > PHONE_RATE:
            x = _lowpass(x, rate, 3600.0)
        n_out = max(1, int(round(len(x) * PHONE_RATE / rate)))
        x = np.interp(np.arange(n_out) * (rate / PHONE_RATE), np.arange(len(x)), x).astype(np.float32)
    return np.clip(np.round(x * 32768.0), -32768, 32767).astype("<i2").tobytes()


def decode_to_phone(data: bytes, max_seconds: float | None = None) -> bytes:
    """Any uploaded sound (WAV or MP3) -> 8 kHz mono PCM16. Raises SoundError when it can't."""
    if not data:
        raise SoundError("empty")
    if len(data) > MAX_FILE_BYTES:
        raise SoundError("too_large")
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        try:
            x, rate = _wav_samples(data)
        except (wave.Error, EOFError, ValueError, SoundError):
            x, rate = _soundfile_samples(data)  # e.g. a float or ADPCM WAV: libsndfile reads those
    else:
        x, rate = _soundfile_samples(data)
    pcm = to_phone(x, rate, max_seconds)
    if not pcm:
        raise SoundError("no_audio")
    return pcm


def scale(pcm: bytes, volume: float) -> bytes:
    a = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.float32)
    return np.clip(a * float(volume), -32768, 32767).astype("<i2").tobytes()


def frames_of(pcm: bytes) -> list[bytes]:
    """Whole 20 ms frames (the tail is padded with silence)."""
    if len(pcm) % FRAME_BYTES:
        pcm = pcm + b"\x00" * (FRAME_BYTES - len(pcm) % FRAME_BYTES)
    return [pcm[i : i + FRAME_BYTES] for i in range(0, len(pcm), FRAME_BYTES)]


# ---------------------------------------------------------------------- cache
Fetch = Callable[[str], Awaitable[bytes]]  # sound_id -> raw file bytes


class SoundCache:
    """Decoded sounds shared by every call of this worker (LRU, bounded in bytes). A sound that failed
    is remembered for a short while so a broken file is not fetched again on every call."""

    def __init__(self, max_bytes: int = 64 * 1024 * 1024, fail_ttl: float = 300.0, clock=None):
        self.max_bytes = max_bytes
        self.fail_ttl = fail_ttl
        self._clock = clock or (lambda: asyncio.get_running_loop().time())
        self._items: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._failed: dict[tuple[str, str], float] = {}
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}
        self.size = 0
        self.decodes = 0

    def peek(self, org_id: str, sound_id: str, slot: str) -> bytes | None:
        key = (org_id, f"{sound_id}:{slot}")
        pcm = self._items.get(key)
        if pcm is not None:
            self._items.move_to_end(key)
        return pcm

    async def get(self, org_id: str, sound_id: str, slot: str, fetch: Fetch) -> bytes | None:
        key = (org_id, f"{sound_id}:{slot}")
        hit = self.peek(org_id, sound_id, slot)
        if hit is not None:
            return hit
        failed_at = self._failed.get(key)
        if failed_at is not None and self._clock() - failed_at < self.fail_ttl:
            return None
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            hit = self.peek(org_id, sound_id, slot)
            if hit is not None:
                return hit
            try:
                data = await fetch(sound_id)
                pcm = await asyncio.to_thread(decode_to_phone, data, MAX_SECONDS.get(slot))
            except Exception as exc:  # noqa: BLE001 - never lose a call over a sound
                log.info("sound %s (%s) unusable: %s", sound_id, slot, exc)
                self._failed[key] = self._clock()
                return None
            finally:
                self._locks.pop(key, None)
            self.decodes += 1
            self._failed.pop(key, None)
            self._put(key, pcm)
            return pcm

    def _put(self, key, pcm: bytes) -> None:
        if len(pcm) > self.max_bytes:
            return
        self._items[key] = pcm
        self.size += len(pcm)
        while self.size > self.max_bytes and self._items:
            _, old = self._items.popitem(last=False)
            self.size -= len(old)


_cache = SoundCache()


def shared_cache() -> SoundCache:
    return _cache


# ---------------------------------------------------------------------- one call
class CallSounds:
    """The sounds of one phone call, played through its `CallSession`."""

    def __init__(self, session, config: dict | None, fetch: Fetch | None, cache: SoundCache | None = None):
        self.session = session
        self.config = dict(config or {})
        self.fetch = fetch
        self.cache = cache or shared_cache()
        self.org_id = str(getattr(session, "org_id", "") or "")
        self.pcm: dict[str, bytes] = {}
        self.played: list[str] = []
        self._load: asyncio.Task | None = None

    def ids(self) -> dict[str, str]:
        out = {}
        for slot in SLOTS:
            v = self.config.get(slot)
            if isinstance(v, str) and v.strip():
                out[slot] = v.strip()
        return out

    @property
    def volume(self) -> float:
        try:
            v = float(self.config.get("ambience_volume", DEFAULT_AMBIENCE_VOLUME))
        except (TypeError, ValueError):
            v = DEFAULT_AMBIENCE_VOLUME
        return max(0.0, min(v, MAX_AMBIENCE_VOLUME))

    async def _load_all(self) -> None:
        ids = self.ids()
        if not ids or self.fetch is None:
            return

        async def one(slot: str, sound_id: str) -> None:
            pcm = await self.cache.get(self.org_id, sound_id, slot, self.fetch)
            if pcm:
                self.pcm[slot] = pcm
                if slot == "ambience":
                    self._start_background()

        await asyncio.gather(*(one(s, i) for s, i in ids.items()), return_exceptions=True)

    async def load(self, timeout: float = 2.5) -> None:
        """Start loading every sound; wait at most `timeout` (the rest keeps loading in the background)."""
        if self._load is None:
            self._load = asyncio.create_task(self._load_all())
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.shield(self._load), timeout)

    async def ready(self, slot: str, timeout: float) -> bytes | None:
        if slot in self.pcm or self._load is None or self._load.done():
            return self.pcm.get(slot)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.shield(self._load), timeout)
        return self.pcm.get(slot)

    def _start_background(self) -> None:
        pcm = self.pcm.get("ambience")
        if pcm and self.volume > 0:
            self.session.set_background(scale(pcm, self.volume))

    async def play(self, slot: str, wait: float = 0.0) -> bool:
        """Play a slot now. greeting/closing go in line with the AI's speech; thinking/hold are an
        overlay the AI's voice (or the caller's barge-in) cuts at once."""
        if slot == "ambience":
            return False
        pcm = self.pcm.get(slot) if not wait else await self.ready(slot, wait)
        if not pcm:
            return False
        try:
            if slot in ("greeting", "closing"):
                await self.session.play(pcm)
                await self.session.finish_playing()
            else:
                self.session.play_overlay(pcm)
        except Exception as exc:  # noqa: BLE001
            log.info("sound %s failed on %s: %s", slot, getattr(self.session, "call_id", "?"), exc)
            return False
        self.played.append(slot)
        with contextlib.suppress(Exception):
            await self.session.event({"type": "sound_played", "slot": slot})
        return True

    def close(self) -> None:
        if self._load is not None and not self._load.done():
            self._load.cancel()


def api_fetcher(base_url: str, token: str, call_id: str, timeout: float = 5.0) -> tuple[Fetch, Callable]:
    """Fetch sound files from the API for one call. Returns (fetch, close coroutine function)."""
    import httpx

    client = httpx.AsyncClient(
        base_url=base_url.rstrip("/"), headers={"X-Internal-Token": token}, timeout=timeout, trust_env=False
    )

    async def fetch(sound_id: str) -> bytes:
        r = await client.get(f"/internal/calls/{call_id}/sounds/{sound_id}")
        if r.status_code != 200:
            raise SoundError(f"api said {r.status_code}")
        return r.content

    return fetch, client.aclose
