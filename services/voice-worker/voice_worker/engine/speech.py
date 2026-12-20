"""Natural speech helpers: fillers, re-prompts, sentence chunking, pauses, PCM utilities."""

import random
import re

import numpy as np

# Short, natural thinking sounds. Agents can replace them in Agent Studio (filler_phrases).
FILLERS = {
    "ar": ["امم…", "طيب، لحظة…", "خلني أشوف…", "تمام، ثواني…", "أكيد، لحظة وحدة…"],
    "en": ["Hmm…", "Okay, one moment…", "Let me check…", "Sure, just a second…"],
}
REPROMPTS = {
    "ar": ["ألو؟ معي؟", "تسمعني؟"],
    "en": ["Hello? Are you still there?", "Can you hear me?"],
}
SILENCE_GOODBYE = {
    "ar": "يبدو أن الخط فيه مشكلة. بنتواصل معك في وقت ثاني إن شاء الله، مع السلامة!",
    "en": "It seems the line isn't clear. We'll reach you another time. Goodbye!",
}
FALLBACK_SORRY = {
    "ar": "المعذرة، عندنا مشكلة تقنية بسيطة. بنتواصل معك قريب إن شاء الله، مع السلامة.",
    "en": "Sorry, we have a small technical issue. We'll call you back shortly. Goodbye.",
}

_ARABIC = re.compile(r"[\u0600-\u06FF]")
_LATIN = re.compile(r"[A-Za-z]")


def detect_lang(text: str, default: str = "ar") -> str:
    ar, en = len(_ARABIC.findall(text or "")), len(_LATIN.findall(text or ""))
    if ar == en == 0:
        return default
    return "ar" if ar >= en else "en"


class FillerPicker:
    """Never repeats the same filler twice in a row."""

    def __init__(self, custom: list[str] | None = None, rng: random.Random | None = None):
        self.custom = [c for c in (custom or []) if c.strip()]
        self.rng = rng or random.Random()  # noqa: S311 - not security related
        self.last: str | None = None

    def pick(self, lang: str) -> str:
        options = self.custom or FILLERS.get(lang, FILLERS["ar"])
        choices = [o for o in options if o != self.last] or options
        self.last = self.rng.choice(choices)
        return self.last


_SENTENCE_END = re.compile(r"([.!?؟؛\n]+)")
_MARKUP = re.compile(r"[*_#`>\[\]]")


class SentenceChunker:
    """Collect streamed LLM text and release speakable sentences as soon as they are complete.

    Short first sentences go out fast (low latency); a long clause is cut at an Arabic or Latin
    comma so the caller never waits for a whole paragraph.
    """

    def __init__(self, end_token: str = "[END_CALL]", soft_limit: int = 90, first_soft_limit: int = 40):
        self.buf = ""
        self.end_token = end_token
        self.soft_limit = soft_limit
        # The first piece goes to the voice sooner (cut at a comma after ~40 chars): the caller hears
        # the AI start while the rest of the reply is still being written.
        self.first_soft_limit = first_soft_limit
        self.emitted = 0
        self.saw_end = False

    def _clean(self, text: str) -> str:
        if self.end_token in text:
            self.saw_end = True
            text = text.replace(self.end_token, " ")
        return re.sub(r"\s+", " ", _MARKUP.sub("", text)).strip()

    def feed(self, token: str) -> list[str]:
        self.buf += token
        if self.end_token in self.buf:
            self.saw_end = True
            self.buf = self.buf.replace(self.end_token, " ")
        out: list[str] = []
        while True:
            m = _SENTENCE_END.search(self.buf)
            if m:
                sentence, self.buf = self.buf[: m.end()], self.buf[m.end() :]
                s = self._clean(sentence)
                if s and re.search(r"\w", s):
                    out.append(s)
                continue
            limit = self.first_soft_limit if not (self.emitted + len(out)) else self.soft_limit
            if len(self.buf) > limit:
                cut = max(self.buf.rfind("،", 0, limit), self.buf.rfind(",", 0, limit))
                if cut > min(20, limit // 3):
                    s = self._clean(self.buf[: cut + 1])
                    self.buf = self.buf[cut + 1 :]
                    if s:
                        out.append(s)
                    continue
            break
        self.emitted += len(out)
        return out

    def flush(self) -> list[str]:
        # A partial end token ("[END_") left at the very end is not speech.
        tail = re.sub(r"\[[A-Z_]*$", "", self.buf)
        s = self._clean(tail)
        self.buf = ""
        return [s] if s and re.search(r"\w", s) else []


# ---------------------------------------------------------------- PCM16 mono utilities
def silence(ms: int, sample_rate: int) -> bytes:
    return b"\x00\x00" * int(sample_rate * ms / 1000)


def resample(pcm: bytes, src: int, dst: int) -> bytes:
    """Linear-interpolation resampler for 16-bit mono PCM (good enough for speech)."""
    if src == dst or not pcm:
        return pcm
    x = np.frombuffer(pcm[: len(pcm) - (len(pcm) % 2)], dtype=np.int16).astype(np.float32)
    if x.size == 0:
        return b""
    n = max(1, int(round(x.size * dst / src)))
    idx = np.linspace(0, x.size - 1, n)
    y = np.interp(idx, np.arange(x.size), x)
    return np.clip(y, -32768, 32767).astype(np.int16).tobytes()


def rms(pcm: bytes) -> float:
    x = np.frombuffer(pcm[: len(pcm) - (len(pcm) % 2)], dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(x * x))) if x.size else 0.0


def pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()
