"""Small audio helpers (pure Python, no numpy/audioop): frames, resampling and stereo WAV.

Phone audio is 8 kHz, 16-bit signed little-endian mono ("slin"), 20 ms per frame = 320 bytes.
"""

import io
import wave
from array import array

PHONE_RATE = 8000
FRAME_MS = 20
FRAME_BYTES = PHONE_RATE * 2 * FRAME_MS // 1000  # 320
SILENCE_FRAME = b"\x00" * FRAME_BYTES


def split_frames(pcm: bytes, size: int = FRAME_BYTES) -> list[bytes]:
    """Cut audio into fixed frames; the last one is padded with silence."""
    out = [pcm[i : i + size] for i in range(0, len(pcm), size)]
    if out and len(out[-1]) < size:
        out[-1] = out[-1] + b"\x00" * (size - len(out[-1]))
    return out


def mix(a: bytes, b: bytes) -> bytes:
    """Add two PCM16 frames with clipping (customer + AI, for live listening)."""
    x, y = array("h"), array("h")
    x.frombytes(a[: len(a) - len(a) % 2])
    y.frombytes(b[: len(b) - len(b) % 2])
    n = max(len(x), len(y))
    out = array("h", bytes(2 * n))
    for i in range(n):
        v = (x[i] if i < len(x) else 0) + (y[i] if i < len(y) else 0)
        out[i] = 32767 if v > 32767 else (-32768 if v < -32768 else v)
    return out.tobytes()


def resample(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Linear-interpolation resampler for 16-bit mono PCM. Good enough for speech."""
    if src_rate == dst_rate or not pcm:
        return pcm
    src = array("h")
    src.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    n_out = max(1, len(src) * dst_rate // src_rate)
    step = src_rate / dst_rate
    out = array("h", bytes(2 * n_out))
    last = len(src) - 1
    for i in range(n_out):
        pos = i * step
        j = int(pos)
        if j >= last:
            out[i] = src[last]
            continue
        frac = pos - j
        out[i] = int(src[j] + (src[j + 1] - src[j]) * frac)
    return out.tobytes()


def stereo_wav(left: bytes, right: bytes, rate: int = PHONE_RATE) -> bytes:
    """Interleave two mono PCM16 tracks into a stereo WAV (left = customer, right = AI)."""
    n = max(len(left), len(right))
    n -= n % 2
    left = left.ljust(n, b"\x00")[:n]
    right = right.ljust(n, b"\x00")[:n]
    lft, rgt = array("h"), array("h")
    lft.frombytes(left)
    rgt.frombytes(right)
    both = array("h", bytes(4 * len(lft)))
    both[0::2] = lft
    both[1::2] = rgt
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(both.tobytes())
    return buf.getvalue()


class StereoRecorder:
    """Collects the two sides of a call. The pacer adds one AI frame (or silence) every 20 ms and
    the phone delivers one customer frame every 20 ms, so the two tracks stay in step."""

    def __init__(self, max_seconds: int = 3600):
        self.customer = bytearray()
        self.agent = bytearray()
        self.max_bytes = max_seconds * PHONE_RATE * 2

    def add_customer(self, frame: bytes) -> None:
        if len(self.customer) < self.max_bytes:
            self.customer += frame

    def add_agent(self, frame: bytes) -> None:
        if len(self.agent) < self.max_bytes:
            self.agent += frame

    @property
    def seconds(self) -> float:
        return max(len(self.customer), len(self.agent)) / (PHONE_RATE * 2)

    def wav(self) -> bytes:
        return stereo_wav(bytes(self.customer), bytes(self.agent))
