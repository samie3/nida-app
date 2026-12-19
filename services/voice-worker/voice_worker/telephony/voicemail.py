"""1.8 Answering-machine / voicemail detection on outbound calls.

Two signals, both cheap:

1. **Energy / duration** of the first seconds after pick-up. A person answers with a short "ألو؟"
   (well under two seconds) and then waits. A voicemail greeting or a network announcement talks
   on and on: one long stretch of speech with only short breaths in between. If the first speech
   segment runs longer than `long_greeting_s` (default 4.5 s) it is a machine.
2. **What is said** (transcript keywords), in Arabic and English, e.g. Saudi carrier voicemail and
   network prompts: "الرجاء ترك رسالة", "بعد سماع الصافرة", "الهاتف المطلوب مغلق",
   "leave a message", "after the tone", "the number you have dialed". Text comes from the call's
   own transcript (realtime or pipeline) and from one transcription of the first segment.

Only the first `window_s` seconds (default 25 s) are judged, so a long-winded customer later in the
call can never be mistaken for a machine. The detector is pure (no audio I/O, no network) so the
decisions are easy to test; `voice_worker.engine.phone` wires it to a live call.
"""

import re
from array import array
from dataclasses import dataclass, field

from voice_worker.telephony.audio import FRAME_MS

# Normalized (see `normalize`) phrases. Arabic: Saudi carriers (STC, Mobily, Zain) and phone voicemail.
AR_PHRASES = (
    "اترك رساله",
    "ترك رساله",
    "ترك رسالتك",
    "اترك رسالتك",
    "سجل رسالتك",
    "سجل رساله",
    "تسجيل رسالتك",
    "بعد سماع الصفاره",
    "بعد سماع الصافره",
    "بعد الصفاره",
    "بعد الصافره",
    "بعد سماع النغمه",
    "بعد النغمه",
    "البريد الصوتي",
    "صندوق البريد",
    "الرقم المطلوب",
    "الهاتف المطلوب",
    "المشترك المطلوب",
    "الجهاز المطلوب",
    "الرقم الذي طلبته",
    "الرقم اللي طلبته",
    "مغلق او خارج نطاق",
    "خارج نطاق التغطيه",
    "لا يمكن الوصول اليه",
    "لا يمكن الاتصال به",
    "غير متاح حاليا",
    "غير موجود بالخدمه",
    "غير موجود في الخدمه",
    "الرجاء المحاوله لاحقا",
    "يرجى المحاوله لاحقا",
    "الرجاء معاوده الاتصال",
)
EN_PHRASES = (
    "leave a message",
    "leave your message",
    "leave me a message",
    "record your message",
    "after the tone",
    "after the beep",
    "at the tone",
    "voicemail",
    "voice mail",
    "mailbox",
    "the number you have dialed",
    "the number you have dialled",
    "the number you dialed",
    "the number you are calling",
    "the person you are calling",
    "the subscriber you",
    "cannot be reached",
    "can't be reached",
    "cannot take your call",
    "can't take your call",
    "not reachable",
    "switched off",
    "out of coverage",
    "please try again later",
    "is not in service",
)

_TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_SPACES = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s']", re.UNICODE)


def normalize(text: str) -> str:
    """Lower-case, no Arabic diacritics/tatweel, one spelling for alef/ya/ta marbuta, no punctuation."""
    t = _TASHKEEL.sub("", (text or "").lower())
    t = t.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "’": "'"}))
    t = _PUNCT.sub(" ", t)
    return _SPACES.sub(" ", t).strip()


def keyword(text: str) -> str | None:
    """The first voicemail phrase found in `text`, or None."""
    t = normalize(text)
    if not t:
        return None
    for p in AR_PHRASES + EN_PHRASES:
        if p in t:
            return p
    return None


def rms(frame: bytes) -> float:
    a = array("h")
    a.frombytes(frame[: len(frame) - len(frame) % 2])
    return (sum(x * x for x in a) / len(a)) ** 0.5 if a else 0.0


@dataclass
class AmdConfig:
    window_s: float = 25.0  # judge only the start of the call
    long_greeting_s: float = 4.5  # one unbroken first speech stretch longer than this = machine
    human_max_s: float = 2.2  # a first "hello" this short, then a pause = probably a person
    gap_s: float = 0.8  # a pause this long ends a speech segment
    threshold: float = 350.0  # RMS loudness of speech on an 8 kHz line
    frame_ms: int = FRAME_MS


@dataclass
class Verdict:
    result: str  # "machine" | "human"
    reason: str  # long_greeting | keyword:<phrase> | short_hello
    at_s: float


@dataclass
class VoicemailDetector:
    cfg: AmdConfig = field(default_factory=AmdConfig)
    frames: int = 0
    machine: Verdict | None = None
    human_hint: Verdict | None = None
    segments: list[float] = field(default_factory=list)  # durations (s) of finished speech segments
    _in_speech: bool = False
    _seg_frames: int = 0
    _quiet_frames: int = 0
    _loud_run: int = 0

    @property
    def seconds(self) -> float:
        return self.frames * self.cfg.frame_ms / 1000

    @property
    def open(self) -> bool:
        """Still judging (no machine verdict and inside the window)."""
        return self.machine is None and self.seconds <= self.cfg.window_s

    @property
    def quiet_s(self) -> float:
        """How long the line has been quiet (waiting for the voicemail beep to pass)."""
        return self._quiet_frames * self.cfg.frame_ms / 1000

    @property
    def speaking(self) -> bool:
        return self._in_speech

    def feed(self, frame: bytes) -> Verdict | None:
        """One 20 ms frame of the customer's side. Returns the machine verdict once, when reached."""
        self.frames += 1
        loud = rms(frame) >= self.cfg.threshold
        gap = max(1, int(self.cfg.gap_s * 1000 / self.cfg.frame_ms))
        if loud:
            self._loud_run += 1
            self._quiet_frames = 0
            if not self._in_speech and self._loud_run >= 2:  # 40 ms of sound starts a segment
                self._in_speech, self._seg_frames = True, self._loud_run
            elif self._in_speech:
                self._seg_frames += 1
        else:
            self._loud_run = 0
            self._quiet_frames += 1
            if self._in_speech:
                self._seg_frames += 1
                if self._quiet_frames >= gap:
                    self._end_segment(gap)
        if not self.open:
            return None
        if self._in_speech and not self.segments:
            first = self._seg_frames * self.cfg.frame_ms / 1000
            if first >= self.cfg.long_greeting_s:
                return self._machine("long_greeting")
        return None

    def _end_segment(self, gap: int) -> None:
        dur = max(0, self._seg_frames - gap) * self.cfg.frame_ms / 1000
        self._in_speech, self._seg_frames = False, 0
        self.segments.append(dur)
        if len(self.segments) == 1 and dur <= self.cfg.human_max_s and self.human_hint is None:
            self.human_hint = Verdict("human", "short_hello", self.seconds)

    def text(self, text: str) -> Verdict | None:
        """Something the other side said (transcript). A voicemail phrase = machine."""
        if not self.open:
            return None
        found = keyword(text)
        return self._machine(f"keyword:{found}") if found else None

    def _machine(self, reason: str) -> Verdict:
        self.machine = Verdict("machine", reason, self.seconds)
        return self.machine
