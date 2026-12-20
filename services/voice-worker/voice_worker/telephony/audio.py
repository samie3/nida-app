"""Small audio helpers: frames, resampling (anti-aliased, streaming) and stereo / mixed WAV.

Phone audio is 8 kHz, 16-bit signed little-endian mono ("slin"), 20 ms per frame = 320 bytes.

Resampling: voices arrive at 24 kHz and the phone line carries 8 kHz. Dropping samples without a
low-pass filter folds everything above 4 kHz back into the voice band (a harsh, metallic "s" and
hiss), so going down we filter first (windowed-sinc FIR). `Resampler` keeps its state between
chunks, so a voice streamed in small pieces has no clicks at the joins.
"""

import io
import wave
from array import array

import numpy as np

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


def lowpass_taps(cutoff: float, taps: int = 63) -> np.ndarray:
    """Windowed-sinc (Blackman) low-pass FIR; `cutoff` = fraction of the input sample rate (0..0.5)."""
    n = np.arange(taps) - (taps - 1) / 2
    h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.blackman(taps)
    return (h / h.sum()).astype(np.float64)


class Resampler:
    """Streaming 16-bit mono resampler. Down: FIR low-pass, then (fractional) decimation.
    Up: linear interpolation (speech for STT/VAD; nothing to alias). State carries across chunks."""

    def __init__(self, src_rate: int, dst_rate: int, taps: int = 63):
        self.src, self.dst = src_rate, dst_rate
        self.step = src_rate / dst_rate
        self.h = lowpass_taps(0.45 * dst_rate / src_rate, taps) if dst_rate < src_rate else None
        self.reset()

    def reset(self) -> None:
        self._hist = np.zeros(len(self.h) - 1) if self.h is not None else np.zeros(0)
        self._pos = 0.0  # next output position, in input samples, relative to the start of the chunk
        self._prev: float | None = None

    def process(self, pcm: bytes) -> bytes:
        if not pcm:
            return b""
        if self.src == self.dst:
            return pcm
        x = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype=np.int16).astype(np.float64)
        if self.h is not None:
            buf = np.concatenate([self._hist, x])
            y = np.convolve(buf, self.h, mode="valid")
            self._hist = buf[len(buf) - (len(self.h) - 1) :]
        else:
            y = x
        if self._prev is not None:
            y = np.concatenate([[self._prev], y])
            base = 1.0
        else:
            base = 0.0
        last = len(y) - 1
        start = self._pos + base
        if start > last:
            self._pos = start - base - (len(y) - base)
            self._prev = float(y[-1])
            return b""
        idx = np.arange(start, last + 1e-9, self.step)
        out = np.interp(idx, np.arange(len(y)), y)
        nxt = idx[-1] + self.step
        self._pos = nxt - last - 1  # relative to the next chunk (whose index 0 comes after y[-1])
        self._prev = float(y[-1])
        return np.clip(np.round(out), -32768, 32767).astype(np.int16).tobytes()


def resample(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """One-shot resample of a whole clip (same length rule as before: n * dst // src samples)."""
    if src_rate == dst_rate or not pcm:
        return pcm
    x = np.frombuffer(pcm[: len(pcm) - (len(pcm) % 2)], dtype=np.int16).astype(np.float64)
    if x.size == 0:
        return b""
    if dst_rate < src_rate and x.size > 8:
        h = lowpass_taps(0.45 * dst_rate / src_rate)
        pad = len(h) // 2  # extend the edges so the clip's first and last samples aren't faded
        x = np.convolve(np.pad(x, pad, mode="edge"), h, mode="valid")
    n_out = max(1, x.size * dst_rate // src_rate)
    idx = np.arange(n_out) * (src_rate / dst_rate)
    y = np.interp(idx, np.arange(x.size), x)
    return np.clip(np.round(y), -32768, 32767).astype(np.int16).tobytes()


def mono_mix_wav(stereo: bytes) -> bytes | None:
    """A stereo call recording (left = customer, right = AI) as one mono track with both voices,
    for listening on any speaker. None if the file is not 16-bit stereo WAV."""
    try:
        with wave.open(io.BytesIO(stereo)) as w:
            if w.getnchannels() != 2 or w.getsampwidth() != 2:
                return None
            rate, frames = w.getframerate(), w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        return None
    a = np.frombuffer(frames[: len(frames) - len(frames) % 4], dtype=np.int16).reshape(-1, 2).astype(np.int32)
    mixed = np.clip(a[:, 0] + a[:, 1], -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(mixed.tobytes())
    return buf.getvalue()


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
