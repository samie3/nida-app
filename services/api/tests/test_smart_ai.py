"""Phase 4 AI upgrades with a fake LLM: pre-call research (6.5), sparring (10.1), self-coaching (10.2),
shadow mode (10.3), cost meter (9.5) and first-reply latency meter (1.15)."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.calls.dialer import run_tick
from app.models import Agent, AgentVersion, Company, Contact, ContactMemory, Org
from app.smart import research
from tests.calls_helpers import INTERNAL, OPEN, FakeDispatcher, add_campaign, add_contacts, add_line, scoped
from tests.helpers import login, make_org
from tests.smart_helpers import add_agent, add_call, add_gemini_key

pytestmark = pytest.mark.usefixtures("internal_token")

PAGE = """<html><head><title>Riyadh Dental Lab</title>
<meta name="description" content="Digital crowns delivered in 48 hours across KSA."></head>
<body><h1>Fast digital crowns</h1></body></html>"""


@pytest.fixture
def fake_web(monkeypatch):
    seen: list[str] = []

    def fetch(url):
        seen.append(url)
        if url.endswith("/robots.txt"):
            return "User-agent: *\nDisallow: /private\n"
        return PAGE

    monkeypatch.setattr(research, "FETCH", fetch)
    return seen


def _company_contact(org_id, website="labs.example.sa", email=None) -> str:
    with scoped(org_id) as db:
        co = Company(name="Riyadh Dental Lab", website=website, industry="dental lab")
        db.add(co)
        db.flush()
        c = Contact(full_name="Ahmed", phone="+966501112222", company_id=co.id, email=email)
        db.add(c)
        db.commit()
        return str(c.id)


def test_research_is_off_by_default_then_summarises_public_business_info(client, at, fake_web):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    cid = _company_contact(org_id)
    off = owner.post(f"/smart/research/contacts/{cid}").json()
    assert off["status"] == "skipped" and off["skip_reason"] == "disabled" and fake_web == []
    owner.patch("/smart/settings", json={"enrichment_enabled": True})
    done = owner.post(f"/smart/research/contacts/{cid}").json()
    assert done["status"] == "done" and "Riyadh Dental Lab" in done["summary"]  # basic mode, no AI key
    assert done["sources"][1]["url"] == "https://labs.example.sa/"
    assert fake_web[0] == "https://labs.example.sa/robots.txt"
    with scoped(org_id) as db:
        mem = db.execute(select(ContactMemory)).scalar_one()
        assert any(isinstance(f, dict) and f["type"] == "research" for f in mem.facts)
    # forget = deleted from research + memory
    assert owner.delete(f"/smart/research/contacts/{cid}").status_code == 204
    assert owner.get(f"/smart/research/contacts/{cid}").json()["status"] == "none"
    with scoped(org_id) as db:
        assert not any(isinstance(f, dict) for f in db.execute(select(ContactMemory)).scalar_one().facts)


def test_research_with_ai_feeds_the_call_prompt(client, at, fake_web, script_llm):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    add_gemini_key(org_id)
    owner.patch("/smart/settings", json={"enrichment_enabled": True})
    agent = add_agent(org_id)
    cid = _company_contact(org_id)
    add_line(org_id)
    add_campaign(org_id, [cid], agent_id=uuid.UUID(agent))
    with scoped(org_id) as db:
        from app.models import Consent

        db.add(Consent(contact_id=uuid.UUID(cid), channel="call", status="granted"))
        db.commit()
    # The 5-minute job researches leads queued in running campaigns.
    tick = client.post("/internal/smart/tick", headers=INTERNAL).json()
    assert tick["researched"] == 1
    got = owner.get(f"/smart/research/contacts/{cid}").json()
    assert got["summary"] == "مختبر أسنان رقمي في الرياض." and got["hooks"] == ["تسليم 48 ساعة"]
    d = FakeDispatcher()
    run_tick(OPEN, d)
    compiled = client.get(
        f"/internal/smart/calls/{d.originated[0]['call_id']}/agent", headers=INTERNAL
    ).json()
    assert "مختبر أسنان رقمي في الرياض." in compiled["system_prompt"]
    assert "never say you researched them" in compiled["system_prompt"]


def test_research_skips_individuals_sensitive_sectors_and_opt_outs(client, fake_web):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    owner.patch("/smart/settings", json={"enrichment_enabled": True})
    with scoped(org_id) as db:
        c = Contact(full_name="Sara", phone="+966503334444", email="sara@gmail.com")
        db.add(c)
        db.commit()
        person = str(c.id)
    assert owner.post(f"/smart/research/contacts/{person}").json()["skip_reason"] == "individual"
    cid = _company_contact(org_id)
    owner.patch(f"/smart/contacts/{cid}/profile", json={"no_research": True})
    assert owner.post(f"/smart/research/contacts/{cid}").json()["skip_reason"] == "opted_out"
    owner.patch(f"/smart/contacts/{cid}/profile", json={"no_research": False})
    with scoped(org_id) as db:
        db.get(Org, org_id).sector = "clinic"
        db.commit()
    assert owner.post(f"/smart/research/contacts/{cid}").json()["skip_reason"] == "sensitive_sector"
    assert fake_web == []


def test_sparring_auto_and_human(client, script_llm):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    add_gemini_key(org_id)
    agent = add_agent(org_id)
    personas = owner.get("/smart/sparring/personas?lang=ar").json()
    assert {p["key"] for p in personas} >= {"busy_manager", "price_shopper", "angry_customer"}
    auto = owner.post("/smart/sparring", json={"mode": "auto", "agent_id": agent, "persona": "price_shopper"})
    assert auto.status_code == 201, auto.text
    s = auto.json()
    assert s["status"] == "scored" and s["score"] == 72 and s["scores"]["compliance"] == 9
    assert s["transcript"][0] == {"role": "customer", "text": "ألو؟"}
    assert [t["role"] for t in s["transcript"]][:3] == ["customer", "agent", "customer"]
    human = owner.post("/smart/sparring", json={"mode": "human", "persona": "skeptic"}).json()
    assert human["status"] == "running"
    assert owner.post(f"/smart/sparring/{human['id']}/finish").status_code == 422  # nothing said yet
    said = owner.post(f"/smart/sparring/{human['id']}/say", json={"text": "السلام عليكم، معك سارة من الشركة"})
    assert said.json()["transcript"][-1] == {"role": "customer", "text": "السعر غالي عندكم"}
    done = owner.post(f"/smart/sparring/{human['id']}/finish").json()
    assert done["status"] == "scored" and done["feedback"]["improvements"]
    assert owner.post(f"/smart/sparring/{human['id']}/say", json={"text": "x"}).status_code == 409
    assert len(owner.get("/smart/sparring").json()) == 2


def test_sparring_without_ai_key_fails_gracefully(client):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    agent = add_agent(org_id)
    s = owner.post(
        "/smart/sparring", json={"mode": "auto", "agent_id": agent, "persona": "busy_manager"}
    ).json()
    assert s["status"] == "failed" and s["error"]
    h = owner.post("/smart/sparring", json={"mode": "human", "persona": "busy_manager"}).json()
    assert owner.post(f"/smart/sparring/{h['id']}/say", json={"text": "hello"}).status_code == 503


def _lost_calls(org_id, n=3):
    ids = add_contacts(org_id, n)
    for cid in ids:
        add_call(
            org_id,
            cid,
            at=OPEN - timedelta(days=1),
            outcome="not_interested",
            transcript=[
                {"role": "agent", "text": "عندنا عرض"},
                {"role": "customer", "text": "لا شكراً، السعر غالي"},
            ],
        )


def test_weekly_coaching_suggests_and_owner_accepts_into_a_new_version(client, at, script_llm):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    add_gemini_key(org_id)
    agent = add_agent(org_id)
    _lost_calls(org_id)
    r = owner.post("/smart/coaching", json={}).json()
    assert r["mode"] == "ai" and r["stats"]["lost"] == 3 and len(r["suggestions"]) == 2
    objection = next(s for s in r["suggestions"] if s["kind"] == "objection")
    acc = owner.post(
        f"/smart/coaching/{r['id']}/suggestions/{objection['id']}/accept", json={"agent_id": agent}
    )
    assert acc.status_code == 200, acc.text
    assert acc.json()["agent_version"] == 2
    with scoped(org_id) as db:
        a = db.get(Agent, uuid.UUID(agent))
        assert a.version == 2 and a.objections[-1]["objection"] == "غالي"
        v = db.execute(select(AgentVersion).where(AgentVersion.version == 2)).scalar_one()
        assert v.note == "coaching: objection"
    again = owner.post(
        f"/smart/coaching/{r['id']}/suggestions/{objection['id']}/accept", json={"agent_id": agent}
    )
    assert again.status_code == 409
    other = next(s for s in r["suggestions"] if s["kind"] == "instruction")
    assert (
        owner.post(f"/smart/coaching/{r['id']}/suggestions/{other['id']}/dismiss").json()["suggestions"][1][
            "status"
        ]
        == "dismissed"
    )


def test_coaching_without_ai_still_counts_objections_and_runs_weekly(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    _lost_calls(org_id)
    assert client.post("/internal/smart/daily", headers=INTERNAL).status_code == 200
    owner = login("owner@org.com")
    reports = owner.get("/smart/coaching").json()
    assert len(reports) == 1 and reports[0]["mode"] == "basic" and reports[0]["source"] == "weekly"
    assert reports[0]["lost_reasons"][0]["reason"] == "price"
    client.post("/internal/smart/daily", headers=INTERNAL)
    assert len(owner.get("/smart/coaching").json()) == 1  # not again for 7 days


def test_shadow_mode_live_and_review(client, at, script_llm):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    add_gemini_key(org_id)
    add_agent(org_id)
    cid = add_contacts(org_id, 1)[0]
    call_id = add_call(
        org_id,
        cid,
        at=OPEN,
        direction="in",
        transcript=[
            {"role": "customer", "text": "كم سعر الباقة؟"},
            {"role": "agent", "text": "تبدأ من ٩٩ ريال"},
            {"role": "customer", "text": "غالي"},
        ],
    )
    off = client.post(
        f"/internal/smart/calls/{call_id}/shadow", json={"customer_text": "غالي"}, headers=INTERNAL
    )
    assert off.json() == {"ok": False, "reason": "shadow_off"}
    owner.patch("/smart/settings", json={"shadow_enabled": True})
    live = client.post(
        f"/internal/smart/calls/{call_id}/shadow", json={"customer_text": "غالي"}, headers=INTERNAL
    )
    assert live.json()["ok"] and live.json()["suggestion"].startswith("أفهمك")
    rows = owner.post(f"/smart/shadow/calls/{call_id}/review").json()
    assert len(rows) == 2 and rows[0]["human_reply"] == "تبدأ من ٩٩ ريال" and rows[1]["human_reply"] == ""
    listed = owner.get(f"/smart/shadow/calls/{call_id}").json()
    assert len(listed) == 3 and owner.get("/smart/shadow").json()[0]["suggestions"] == 3


def test_cost_and_latency_meters(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    add_gemini_key(org_id)
    owner.patch("/smart/settings", json={"telecom_sar_per_minute": 0.2})
    add_line(org_id)
    camp = add_campaign(org_id, add_contacts(org_id, 1))
    d = FakeDispatcher()
    run_tick(OPEN, d)
    call_id = d.originated[0]["call_id"]
    client.post(f"/internal/calls/{call_id}/events", json={"status": "in_progress"}, headers=INTERNAL)
    client.post(
        f"/internal/calls/{call_id}/events",
        json={"status": "completed", "hangup_by": "ai", "duration": 120},
        headers=INTERNAL,
    )
    with scoped(org_id) as db:
        from app.models import ApiKey, Call

        key_id = str(db.execute(select(ApiKey)).scalar_one().id)
        db.get(Call, uuid.UUID(call_id)).outcome = "meeting"
        db.commit()
    for cap, usd in (("llm", 0.01), ("tts", 0.02), ("llm", 0.01)):
        r = client.post(
            "/internal/keys/report",
            json={
                "org_id": str(org_id),
                "key_id": key_id,
                "capability": cap,
                "ok": True,
                "cost_usd": usd,
                "call_id": call_id,
            },
            headers=INTERNAL,
        )
        assert r.status_code == 200, r.text
    m = client.post(
        f"/internal/smart/calls/{call_id}/metrics",
        json={
            "latencies_ms": [600, 700, 800, 900, 2000],
            "first_greeting_ms": 400,
            "mode": "realtime",
            "provider": "gemini",
            "dialect": "najdi",
        },
        headers=INTERNAL,
    )
    assert m.json() == {"ok": True, "p50_ms": 800, "p95_ms": 2000}
    one = owner.get(f"/smart/costs/calls/{call_id}").json()
    assert one["cost"]["ai_usd"] == pytest.approx(0.04) and one["cost"]["ai_sar"] == pytest.approx(0.15)
    assert one["cost"]["phone_sar"] == pytest.approx(0.4) and one["cost"]["total_sar"] == pytest.approx(0.55)
    assert one["latency"]["dialect"] == "najdi" and one["latency"]["first_greeting_ms"] == 400
    costs = owner.get("/smart/costs?days=30").json()
    assert costs["meetings"] == 1 and costs["per_meeting_sar"] == pytest.approx(0.55)
    assert costs["campaigns"][0]["campaign_id"] == camp and costs["campaigns"][0][
        "per_meeting_sar"
    ] == pytest.approx(0.55)
    lat = owner.get("/smart/latency?days=7").json()
    assert lat["p50_ms"] == 800 and lat["p95_ms"] == 2000 and not lat["meets_target"]
    assert lat["under_target"] == pytest.approx(0.8) and lat["by_mode"]["realtime"]["turns"] == 5
    # another org never sees these numbers
    make_org("Other", "owner@other.com")
    assert login("owner@other.com").get(f"/smart/costs/calls/{call_id}").status_code == 404
