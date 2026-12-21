"""After-call AI with a fake LLM (through key_manager): summary, outcome, callback, opt-out, memory."""

import io
import json
import wave
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.ai import providers
from app.calls.after_call import process_pending
from app.crypto import encrypt
from app.key_manager import CallResult, ProviderError
from app.models import ApiKey, Call, Callback, CampaignLead, ContactMemory, DncEntry, UsageCost
from tests.calls_helpers import INTERNAL, OPEN, RIYADH, add_campaign, add_contacts, add_line, scoped
from tests.helpers import login, make_org

pytestmark = pytest.mark.usefixtures("internal_token")


def _answered_call(client, org_id, transcript, contact_id=None, campaign=True):
    """Create a finished, answered outbound call the way the voice-worker reports it."""
    from app.calls.dialer import run_tick
    from tests.calls_helpers import FakeDispatcher

    add_line(org_id)
    ids = [contact_id] if contact_id else add_contacts(org_id, 1)
    if campaign:
        add_campaign(org_id, ids)
    d = FakeDispatcher()
    run_tick(OPEN, d)
    call_id = d.originated[0]["call_id"]
    assert client.post(
        f"/internal/calls/{call_id}/events", json={"status": "in_progress"}, headers=INTERNAL
    ).is_success
    r = client.post(
        f"/internal/calls/{call_id}/events",
        json={"status": "completed", "hangup_by": "customer", "duration": 75, "transcript": transcript},
        headers=INTERNAL,
    )
    assert r.status_code == 200, r.text
    return call_id, ids[0]


@pytest.fixture
def fake_llm(monkeypatch):
    """Replace Gemini's adapter; the org gets a (fake) Gemini key so key_manager picks it."""
    seen: list[str] = []
    answer: dict = {}

    def gemini(key, config, system, user, timeout):
        seen.append(user)
        if answer.get("fail"):
            raise ProviderError("server", "boom")
        return CallResult(value=json.dumps(answer["json"]), units=100, unit_type="tokens")

    monkeypatch.setitem(providers.LLM_CALLERS, "gemini", gemini)
    return seen, answer


def _add_gemini_key(org_id):
    with scoped(org_id) as db:
        db.add(ApiKey(provider="gemini", encrypted_key=encrypt("fake-key-1234"), key_hint="1234"))
        db.commit()


def test_call_me_tomorrow_appears_on_tomorrows_list(client, at, fake_llm):
    """ROADMAP 2.4 'done when'."""
    org_id, _ = make_org("Org", "owner@org.com")
    _add_gemini_key(org_id)
    seen, answer = fake_llm
    answer["json"] = {
        "summary": "العميل مهتم بالباقة ويريد الاتصال بكرة بعد العصر.",
        "outcome": "callback",
        "sentiment": "positive",
        "next_step": "اتصل بكرة بعد العصر واشرح الأسعار",
        "callback_requested": True,
        "callback_when": "بكرة بعد العصر",
        "callback_at": None,
        "opt_out": False,
        "facts": ["يفضل العربية", "مهتم بالباقة الشهرية"],
        "score": 70,
    }
    transcript = [
        {"role": "agent", "text": "السلام عليكم، معك المساعد الرقمي لشركة نداء."},
        {"role": "customer", "text": "وعليكم السلام، والله مشغول الحين، كلمني بكرة بعد العصر"},
    ]
    call_id, contact_id = _answered_call(client, org_id, transcript)
    out = process_pending(OPEN + timedelta(minutes=2))
    assert out["processed"] == 1, out
    with scoped(org_id) as db:
        call = db.get(Call, call_id)
        assert (call.ai_status, call.outcome, call.sentiment) == ("done", "callback", "positive")
        assert "بكرة" in call.summary
        cb = db.execute(select(Callback)).scalar_one()
        due = cb.due_at.astimezone(RIYADH)
        assert (due.day, due.strftime("%H:%M")) == (10, "15:51")  # Thursday, 30 min after Asr in Jeddah
        assert db.execute(select(CampaignLead.status)).scalar_one() == "callback"
        mem = db.execute(select(ContactMemory)).scalar_one()
        assert "يفضل العربية" in mem.summary
        assert db.execute(select(UsageCost.provider)).scalars().all() == ["gemini"]
    # It is on tomorrow's callback list in the dashboard...
    owner = login("owner@org.com")
    rows = owner.get("/callbacks").json()
    assert len(rows) == 1 and rows[0]["contact_id"] == contact_id
    # ...and the next call's context carries the memory to the agent.
    from app.calls.dialer import run_tick
    from tests.calls_helpers import FakeDispatcher

    d = FakeDispatcher()
    at(cb.due_at + timedelta(minutes=1))
    run_tick(cb.due_at + timedelta(minutes=1), d)
    ctx = client.get(f"/internal/calls/{d.originated[0]['call_id']}/context", headers=INTERNAL).json()
    assert ctx["allowed"] is True
    assert ctx["memory"]["past_calls"][0]["outcome"] == "callback"
    assert "يفضل العربية" in ctx["memory"]["facts"]
    assert ctx["flags"]["ai_disclosure"] is True and ctx["flags"]["recording_notice"] is True
    assert ctx["statements"]["ar"]["ai_disclosure"].startswith("معك المساعد الرقمي")


def test_callback_in_prayer_time_is_moved_after_the_pause(client, at, fake_llm):
    org_id, _ = make_org("Org", "owner@org.com")
    _add_gemini_key(org_id)
    _, answer = fake_llm
    answer["json"] = {
        "summary": "s",
        "outcome": "callback",
        "callback_requested": True,
        "callback_when": "بعد ٥ ساعات",
    }
    _answered_call(client, org_id, [{"role": "customer", "text": "اتصل بعد ٥ ساعات"}])
    process_pending(OPEN)  # 10:30 + 5h = 15:30, inside the Asr pause (15:15-15:45)
    with scoped(org_id) as db:
        cb = db.execute(select(Callback)).scalar_one()
        assert cb.due_at.astimezone(RIYADH).strftime("%H:%M") == "15:45"
        assert cb.note == "moved_out_of_quiet_or_prayer_time"


def test_opt_out_on_the_call_adds_dnc_and_cancels_everything(client, at, fake_llm):
    org_id, _ = make_org("Org", "owner@org.com")
    _add_gemini_key(org_id)
    _, answer = fake_llm
    answer["json"] = {"summary": "طلب عدم الاتصال", "outcome": "not_interested", "opt_out": False}
    # The LLM missed it, the rule-based check still catches it.
    _answered_call(client, org_id, [{"role": "customer", "text": "لو سمحت شيلوا رقمي ولا عاد تتصلون"}])
    process_pending(OPEN)
    with scoped(org_id) as db:
        assert db.execute(select(Call.outcome)).scalar_one() == "opt_out"
        assert db.execute(select(DncEntry.source)).scalar_one() == "call"
        assert db.execute(select(Callback)).first() is None


def test_works_without_any_ai_key_using_rules(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    _answered_call(client, org_id, [{"role": "customer", "text": "call me in 10 minutes please"}])
    process_pending(OPEN)
    with scoped(org_id) as db:
        call = db.execute(select(Call)).scalar_one()
        assert call.ai_status == "done" and call.outcome == "callback"
        assert call.ai_error.startswith("llm:")
        cb = db.execute(select(Callback)).scalar_one()
        assert cb.due_at == OPEN + timedelta(minutes=10)


def test_the_ai_saying_well_call_back_is_not_a_customer_callback(client, at):
    """Silent line: only the agent spoke ("we'll call you another time"). No callback, no 'callback' outcome."""
    org_id, _ = make_org("Org", "owner@org.com")
    _answered_call(
        client,
        org_id,
        [
            {"role": "agent", "text": "ألو؟ معي؟"},
            {
                "role": "agent",
                "text": "يبدو أن الخط فيه مشكلة. بنتواصل معك في وقت ثاني إن شاء الله، مع السلامة!",
            },
        ],
    )
    process_pending(OPEN)
    with scoped(org_id) as db:
        call = db.execute(select(Call)).scalar_one()
        assert call.outcome != "callback"
        assert db.execute(select(Callback)).first() is None


def test_llm_says_no_callback_so_none_is_scheduled(client, at, fake_llm):
    org_id, _ = make_org("Org", "owner@org.com")
    _add_gemini_key(org_id)
    _, answer = fake_llm
    answer["json"] = {"summary": "s", "outcome": "not_interested", "callback_requested": False}
    _answered_call(client, org_id, [{"role": "customer", "text": "عندي موعد بكرة، مو مهتم"}])
    process_pending(OPEN)
    with scoped(org_id) as db:
        assert db.execute(select(Callback)).first() is None


def test_unanswered_calls_are_not_analysed(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 1))
    from app.calls.dialer import run_tick
    from tests.calls_helpers import FakeDispatcher

    d = FakeDispatcher()
    run_tick(OPEN, d)
    client.post(
        f"/internal/calls/{d.originated[0]['call_id']}/events", json={"status": "no_answer"}, headers=INTERNAL
    )
    assert process_pending(OPEN)["processed"] == 0


def _stereo_wav(seconds=1, rate=8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00\x02\x00" * rate * seconds)
    return buf.getvalue()


def test_recording_upload_playback_and_stt_fallback(client, at, fake_llm, monkeypatch):
    org_id, _ = make_org("Org", "owner@org.com")
    _add_gemini_key(org_id)
    with scoped(org_id) as db:
        db.add(ApiKey(provider="groq", encrypted_key=encrypt("groq-key-9999"), key_hint="9999"))
        db.commit()
    heard = []

    def groq_stt(key, config, audio, language, timeout):
        heard.append(len(audio))
        return CallResult(value="كلمني بعد ساعة" if len(heard) == 1 else "أبشر", units=1)

    monkeypatch.setitem(providers.STT_CALLERS, "groq", groq_stt)
    _, answer = fake_llm
    answer["json"] = {
        "summary": "s",
        "outcome": "callback",
        "callback_requested": True,
        "callback_when": "بعد ساعة",
    }
    call_id, _ = _answered_call(client, org_id, None)
    wav = _stereo_wav()
    r = client.put(f"/internal/calls/{call_id}/recording", content=wav, headers=INTERNAL)
    assert r.json() == {"ok": True, "bytes": len(wav)}
    assert (
        client.put(f"/internal/calls/{call_id}/recording", content=b"nope", headers=INTERNAL).status_code
        == 422
    )
    process_pending(OPEN)
    assert len(heard) == 2  # customer channel + agent channel transcribed separately
    with scoped(org_id) as db:
        call = db.get(Call, call_id)
        assert call.transcript[0] == {"role": "customer", "text": "كلمني بعد ساعة"}
    owner = login("owner@org.com")
    rec = owner.get(f"/calls/{call_id}/recording")
    assert rec.status_code == 200 and rec.content == wav
    detail = owner.get(f"/calls/{call_id}").json()
    assert detail["has_recording"] is True and detail["recording_channels"] == 2  # stereo player hint
