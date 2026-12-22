"""Unit tests for Call Intelligence router & rules (Instant-Skip, One-Ring, Smart Hangup)."""

from app.call_intelligence_ava import (
    CallIntelligenceStore,
    evaluate_dial_skip,
    evaluate_one_ring_cutoff,
)


def test_defaults_one_ring_off_instant_skip_on(tmp_path):
    store = CallIntelligenceStore(str(tmp_path), app_name="nida-ai")
    s = store.get_settings()
    assert s["instant_skip_enabled"] is True
    assert s["fast_ring_timeout_s"] == 12.0
    assert s["one_ring_hangup_enabled"] is False
    assert s["dead_air_timeout_s"] == 30.0
    assert s["hangup_on_not_interested"] is True
    assert s["hangup_on_offtopic_emotional"] is True


def test_instant_skip_busy_voicemail_and_ring_timeout():
    cfg = {"instant_skip_enabled": True, "fast_ring_timeout_s": 12.0, "instant_skip_voicemail": True}
    assert evaluate_dial_skip(modem_event="BUSY", ring_elapsed_s=1.0, settings=cfg)["skip"] is True
    assert (
        evaluate_dial_skip(modem_event="", ring_elapsed_s=2.0, is_voicemail=True, settings=cfg)["skip"]
        is True
    )
    assert evaluate_dial_skip(modem_event="", ring_elapsed_s=12.5, settings=cfg)["skip"] is True
    assert evaluate_dial_skip(modem_event="", ring_elapsed_s=5.0, settings=cfg)["skip"] is False


def test_one_ring_cutoff_respects_toggle():
    off_cfg = {"one_ring_hangup_enabled": False, "one_ring_duration_s": 4.5}
    assert evaluate_one_ring_cutoff(dial_elapsed_s=5.0, clcc_state=3, settings=off_cfg)["hangup_now"] is False
    on_cfg = {"one_ring_hangup_enabled": True, "one_ring_duration_s": 4.5, "one_ring_alert_hold_s": 1.8}
    assert (
        evaluate_one_ring_cutoff(dial_elapsed_s=4.6, clcc_state=3, settings=on_cfg, alert_elapsed_s=2.0)[
            "hangup_now"
        ]
        is True
    )


def test_smart_hangup_not_interested_offtopic_and_guard(tmp_path):
    store = CallIntelligenceStore(str(tmp_path), app_name="nida-ai")
    r_ni = store.analyze_turn("غير مهتم شكرا لا تتصل")
    assert r_ni["hangup"]["should_hangup"] is True
    r_q = store.analyze_turn("غير مهتم بس كم السعر؟")
    assert r_q["hangup"]["should_hangup"] is False


def test_negated_want_is_not_interested_not_a_question():
    """ "ما ابغى" / "ما أبي" / "مو مهتم" end the call; a real question after them keeps it going."""
    from app.call_intelligence_ava import evaluate_turn_hangup, is_continuation

    for text in ("ما ابغى", "ما أبي", "مو مهتم", "لا ما أبي شكرا", "ما ابي"):
        assert not is_continuation(text), text
        res = evaluate_turn_hangup(text, "", turn_index=2)
        assert res["should_hangup"] is True, (text, res)
    for text in ("ما ابغى بس كم السعر؟", "مو مهتم، كم السعر", "أبغى التفاصيل", "ابي السعر"):
        assert is_continuation(text), text
        assert evaluate_turn_hangup(text, "", turn_index=2)["should_hangup"] is False, text
