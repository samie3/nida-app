"""Unit tests for voice-worker Call Intelligence wiring (Instant-Skip, One-Ring, Smart Hangup)."""

from voice_worker.engine.phone import evaluate_turn_smart_hangup, phone_agent


def test_phone_agent_applies_30s_silence_from_call_intelligence():
    base = {"behaviour": {"silence_timeout_s": 7}}
    ctx = {"direction": "out", "call_intelligence": {"silence_hangup_seconds": 30.0}}
    out = phone_agent(base, ctx, max_seconds=300)
    assert out["behaviour"]["silence_timeout_s"] == 30.0


def test_smart_hangup_not_interested_and_continuation_guard():
    ci = {"hangup_on_not_interested": True, "hangup_on_offtopic_emotional": True, "offtopic_strike_limit": 2}
    should, reason, _ = evaluate_turn_smart_hangup("مو مهتم لا تتصل", ci, 0)
    assert should is True and reason == "not_interested"
    # Continuation guard protects genuine pricing questions
    should_q, reason_q, _ = evaluate_turn_smart_hangup("مو مهتم بس كم السعر؟", ci, 0)
    assert should_q is False and reason_q is None


def test_smart_hangup_offtopic_strikes():
    ci = {"hangup_on_not_interested": True, "hangup_on_offtopic_emotional": True, "offtopic_strike_limit": 2}
    s1, r1, st1 = evaluate_turn_smart_hangup("tell me a joke", ci, 0)
    assert s1 is False and st1 == 1
    s2, r2, st2 = evaluate_turn_smart_hangup("sing a song", ci, st1)
    assert s2 is True and r2 == "offtopic_emotional" and st2 == 2


def test_negated_want_counts_as_not_interested():
    """ "ما ابغى" / "ما أبي" / "مو مهتم" are a no, not a question ("أبغى ..." alone still is)."""
    ci = {"hangup_on_not_interested": True}
    for text in ("ما ابغى", "ما أبي", "مو مهتم", "ما ابي شكرا"):
        assert evaluate_turn_smart_hangup(text, ci, 0)[:2] == (True, "not_interested"), text
    for text in ("ما ابغى بس كم السعر؟", "أبغى التفاصيل"):
        assert evaluate_turn_smart_hangup(text, ci, 0)[0] is False, text
