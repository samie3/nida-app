"""Turn-taking for a live call, as a small pure state machine (no audio, no network, no Pipecat).

It decides *what* should happen; the conversation engine decides *how*:

* wait-for-callee: on an outbound call the AI stays silent until the other side speaks
  ("ألو؟"), then greets. If nobody speaks for `callee_greet_after_s`, it greets anyway.
* barge-in: if the caller starts speaking while the AI talks, the AI stops (INTERRUPT). With
  `barge_in_min_s` the caller must keep talking that long first: a short "اها" / "mm-hmm" / "ok"
  (a backchannel) or a cough does not cut the AI off, and is not treated as a turn.
  The closing goodbye is not interruptible, so a call always ends politely.
* fillers: if a reply is not ready after `filler_after_s`, say one short natural filler.
* silence: after `silence_timeout_s` of caller silence, re-prompt (up to `max_silence_prompts`),
  then close politely and hang up.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class State(StrEnum):
    WAITING_FOR_CALLEE = "waiting_for_callee"
    LISTENING = "listening"
    USER_SPEAKING = "user_speaking"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ENDED = "ended"


class Action(StrEnum):
    GREET = "greet"
    RESPOND = "respond"
    INTERRUPT = "interrupt"  # stop the AI's audio now (barge-in)
    CANCEL_RESPONSE = "cancel_response"  # caller kept talking: drop the reply being prepared
    FILLER = "filler"
    REPROMPT = "reprompt"
    CLOSE = "close"  # say goodbye, then hang up
    HANG_UP = "hang_up"


@dataclass
class TurnConfig:
    wait_for_callee: bool = True
    callee_greet_after_s: float = 4.0  # 0 = wait forever
    barge_in: bool = True
    barge_in_min_s: float = 0.0  # 0 = stop at the first sound; phone calls use ~0.35 s
    fillers: bool = True
    filler_after_s: float = 0.8
    silence_timeout_s: float = 7.0
    max_silence_prompts: int = 2


class TurnController:
    def __init__(self, cfg: TurnConfig, clock: Callable[[], float] = time.monotonic):
        self.cfg = cfg
        self.clock = clock
        self.state = State.WAITING_FOR_CALLEE
        self.greeted = False
        self.ending = False  # goodbye in progress: hang up when it finishes, never interrupt it
        self.silence_prompts = 0
        self._since = clock()  # when the current state started (waiting / thinking / listening)
        self._filler_done = False
        self._bot_audio = False
        self._overlap_since: float | None = None  # caller talking over the AI, not yet a barge-in
        self.backchannels = 0

    # ---------- helpers ----------
    def _enter(self, state: State) -> None:
        self.state = state
        self._since = self.clock()
        if state != State.SPEAKING:
            self._overlap_since = None

    @property
    def overlapping(self) -> bool:
        """The caller is talking over the AI, not (yet) long enough to interrupt it."""
        return self._overlap_since is not None

    def _greet(self) -> list[Action]:
        self.greeted = True
        self._bot_audio = False
        self._enter(State.SPEAKING)
        return [Action.GREET]

    # ---------- events ----------
    def start(self) -> list[Action]:
        if self.cfg.wait_for_callee:
            self._enter(State.WAITING_FOR_CALLEE)
            return []
        return self._greet()

    def user_started(self) -> list[Action]:
        if self.state == State.ENDED:
            return []
        self.silence_prompts = 0
        if self.state == State.SPEAKING:
            if self.ending or not self.cfg.barge_in:
                return []  # keep talking (goodbye, or barge-in switched off)
            if self.cfg.barge_in_min_s > 0:
                self._overlap_since = self.clock()  # tick() interrupts if they keep talking
                return []
            self._enter(State.USER_SPEAKING)
            return [Action.INTERRUPT]
        if self.state == State.THINKING:
            if self.ending:
                return []
            self._enter(State.USER_SPEAKING)
            return [Action.CANCEL_RESPONSE]
        self._enter(State.USER_SPEAKING)
        return []

    def user_stopped(self) -> list[Action]:
        if self.state == State.ENDED or self.ending:
            return []
        if self.state == State.SPEAKING:
            if self._overlap_since is not None:
                self._overlap_since = None
                self.backchannels += 1  # "اها" while the AI talks: it keeps talking
            return []  # barge-in off: speech while the AI talks is ignored
        if not self.greeted:
            return self._greet()  # the callee said "hello": greet them (not sent to the AI)
        self._filler_done = False
        self._bot_audio = False
        self._enter(State.THINKING)
        return [Action.RESPOND]

    def user_text(self) -> list[Action]:
        """Typed message in the browser test: a whole user turn at once."""
        actions = self.user_started()
        return actions + self.user_stopped()

    def bot_audio_started(self) -> None:
        self._bot_audio = True
        if self.state == State.THINKING:
            self._enter(State.SPEAKING)

    def response_done(self, end_call: bool = False) -> list[Action]:
        """The reply (all of its audio) has been produced."""
        if end_call:
            self.ending = True
        if not self._bot_audio and self.state in (State.THINKING, State.SPEAKING):
            return self.bot_stopped()  # nothing was said (e.g. empty reply)
        return []

    def bot_stopped(self) -> list[Action]:
        """Playback finished."""
        if self.state == State.ENDED:
            return []
        if self.ending:
            self._enter(State.ENDED)
            return [Action.HANG_UP]
        if self.state == State.SPEAKING and self._overlap_since is not None:
            # The AI finished while the caller was still talking: that is their turn now.
            self._enter(State.USER_SPEAKING)
            return []
        if self.state in (State.SPEAKING, State.THINKING):
            self._enter(State.LISTENING)
        return []

    def touch(self) -> None:
        """Restart the silence timer (e.g. while the AI's audio is still playing)."""
        if self.state == State.LISTENING:
            self._since = self.clock()

    def request_close(self) -> list[Action]:
        if self.ending or self.state == State.ENDED:
            return []
        self.ending = True
        self._bot_audio = False
        self._enter(State.SPEAKING)
        return [Action.CLOSE]

    def tick(self) -> list[Action]:
        now = self.clock()
        elapsed = now - self._since
        if self._overlap_since is not None and self.state == State.SPEAKING:
            if self.ending:
                self._overlap_since = None
            elif now - self._overlap_since >= self.cfg.barge_in_min_s:
                self._enter(State.USER_SPEAKING)
                return [Action.INTERRUPT]
            return []
        if self.state == State.WAITING_FOR_CALLEE:
            if self.cfg.callee_greet_after_s and elapsed >= self.cfg.callee_greet_after_s:
                return self._greet()
        elif self.state == State.THINKING:
            if self.cfg.fillers and not self._filler_done and elapsed >= self.cfg.filler_after_s:
                self._filler_done = True
                return [Action.FILLER]
        elif self.state == State.LISTENING:
            if elapsed >= self.cfg.silence_timeout_s:
                if self.silence_prompts < self.cfg.max_silence_prompts:
                    self.silence_prompts += 1
                    self._bot_audio = False
                    self._enter(State.SPEAKING)
                    return [Action.REPROMPT]
                return self.request_close()
        return []
