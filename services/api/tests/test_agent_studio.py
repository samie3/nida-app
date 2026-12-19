"""Agent Studio: agents, prompt versioning (history + restore), prompt compile, text "Talk to it",
voice-test tickets, and tenant isolation on the new tables. All providers are fakes."""

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.crypto import encrypt
from app.db import SessionLocal
from app.key_manager import ProviderError
from app.models import AgentVersion, ApiKey, FeatureFlag, Role
from app.routers import agents as agents_router
from app.tenancy import scope_session
from tests.helpers import add_user, login, make_org


@pytest.fixture
def orgs():
    a_org, _ = make_org("Org A", "owner@a.com")
    b_org, _ = make_org("Org B", "owner@b.com")
    return a_org, b_org


def _key(org_id, provider, raw, priority=0):
    with scope_session(SessionLocal(), org_id) as db:
        k = ApiKey(provider=provider, encrypted_key=encrypt(raw), key_hint=raw[-4:], priority=priority)
        db.add(k)
        db.commit()
        return k.id


class FakeLLM:
    def __init__(self, script: dict[str, list]):
        self.script = script  # api_key -> outcomes
        self.calls: list[tuple[str, list[dict]]] = []

    def __call__(self, provider, key, config, messages):
        self.calls.append((provider, messages))
        outcome = self.script.get(key, ["ok"]).pop(0)
        if isinstance(outcome, ProviderError):
            raise outcome
        return (outcome if outcome != "ok" else f"أهلًا من {provider}"), 42


@pytest.fixture
def fake_llm(monkeypatch):
    fake = FakeLLM({})
    for p in list(agents_router.LLM_CALLS):
        monkeypatch.setitem(agents_router.LLM_CALLS, p, fake)
    return fake


def test_create_agent_has_safe_arabic_defaults_and_first_version(orgs):
    c = login("owner@a.com")
    r = c.post("/agents", json={"name": "سارة"})
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["version"] == 1
    assert a["ai_disclosure"] is True and a["recording_notice"] is True
    assert a["dialect_mirror"] is False and a["wait_for_callee"] is True and a["barge_in"] is True
    assert a["languages"] == ["ar", "en"]
    assert "{business_name}" in a["greeting"]
    versions = c.get(f"/agents/{a['id']}/versions").json()
    assert [v["version"] for v in versions] == [1] and versions[0]["note"] == "created"


def test_prompt_versioning_history_and_restore(orgs):
    c = login("owner@a.com")
    aid = c.post("/agents", json={"name": "Sara", "persona": "Calm and kind"}).json()["id"]
    r = c.patch(f"/agents/{aid}", json={"persona": "Energetic", "version_note": "more energy"})
    assert r.json()["version"] == 2
    # Saving without a real change does not create a version.
    assert c.patch(f"/agents/{aid}", json={"persona": "Energetic"}).json()["version"] == 2
    c.patch(f"/agents/{aid}", json={"objections": [{"objection": "غالي", "answer": "عندنا عرض"}]})
    versions = c.get(f"/agents/{aid}/versions").json()
    assert [v["version"] for v in versions] == [3, 2, 1]
    assert versions[0]["current"] is True and versions[0]["changes"] == ["objections"]
    assert versions[1]["note"] == "more energy" and versions[1]["changes"] == ["persona"]
    assert c.get(f"/agents/{aid}/versions/1").json()["snapshot"]["persona"] == "Calm and kind"

    restored = c.post(f"/agents/{aid}/versions/1/restore").json()
    assert restored["version"] == 4
    assert restored["persona"] == "Calm and kind" and restored["objections"] == []
    versions = c.get(f"/agents/{aid}/versions").json()
    assert versions[0]["note"] == "restored:v1" and len(versions) == 4  # history is never rewritten
    assert c.post(f"/agents/{aid}/versions/99/restore").status_code == 404


def test_validation(orgs):
    c = login("owner@a.com")
    assert c.post("/agents", json={"name": "x", "languages": ["fr"]}).status_code == 422
    assert c.post("/agents", json={"name": "x", "role": "boss"}).status_code == 422
    assert c.post("/agents", json={"name": "x", "voice": {"mode": "magic"}}).status_code == 422
    r = c.post("/agents", json={"name": "x", "voice": {"tts_provider": "groq"}})  # groq has no TTS
    assert r.status_code == 422 and r.json()["detail"] == "invalid_provider"
    r = c.post("/agents", json={"name": "x", "sounds": {"disco": None}})
    assert r.status_code == 422


def test_roles(orgs):
    a_org, _ = orgs
    add_user(a_org, "viewer@a.com", Role.viewer)
    add_user(a_org, "rep@a.com", Role.agent)
    owner = login("owner@a.com")
    aid = owner.post("/agents", json={"name": "Sara"}).json()["id"]
    viewer = login("viewer@a.com")
    assert viewer.get("/agents").status_code == 200
    assert viewer.post("/agents", json={"name": "x"}).status_code == 403
    assert (
        viewer.post(f"/agents/{aid}/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code
        == 403
    )
    rep = login("rep@a.com")
    assert rep.patch(f"/agents/{aid}", json={"name": "y"}).status_code == 403


def test_tenant_isolation_on_new_tables(orgs, monkeypatch, fake_llm):
    a_org, b_org = orgs
    monkeypatch.setattr(get_settings(), "internal_api_token", "internal-test-token")
    a = login("owner@a.com")
    b = login("owner@b.com")
    aid = a.post("/agents", json={"name": "A agent"}).json()["id"]
    a.patch(f"/agents/{aid}", json={"goals": "book meetings"})
    b_doc = b.post("/knowledge/note", json={"title": "B secret", "text": "B only"}).json()["id"]
    b_sound = b.post(
        "/voice/sounds", data={"kind": "hold"}, files={"file": ("x.mp3", b"ID3" + b"\x00" * 64, "audio/mpeg")}
    ).json()["id"]

    assert b.get("/agents").json() == []
    for method, path, body in [
        ("get", f"/agents/{aid}", None),
        ("patch", f"/agents/{aid}", {"name": "hacked"}),
        ("get", f"/agents/{aid}/versions", None),
        ("get", f"/agents/{aid}/versions/1", None),
        ("post", f"/agents/{aid}/versions/1/restore", None),
        ("get", f"/agents/{aid}/prompt", None),
        ("post", f"/agents/{aid}/chat", {"messages": [{"role": "user", "content": "hi"}]}),
        ("post", f"/agents/{aid}/talk", {}),
        ("delete", f"/agents/{aid}", None),
    ]:
        r = getattr(b, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (method, path, r.status_code)
    assert a.get(f"/agents/{aid}").json()["name"] == "A agent"

    # Org A cannot link org B's knowledge or sounds to its agent.
    assert a.patch(f"/agents/{aid}", json={"knowledge_doc_ids": [b_doc]}).status_code == 422
    assert a.patch(f"/agents/{aid}", json={"sounds": {"hold": b_sound}}).status_code == 422
    assert a.get(f"/voice/sounds/{b_sound}/file").status_code == 404
    assert a.get("/voice/sounds").json() == []

    # Versions are org-scoped at the ORM level too.
    with scope_session(SessionLocal(), b_org) as db:
        assert db.execute(select(AgentVersion)).scalars().all() == []
    with scope_session(SessionLocal(), a_org) as db:
        assert len(db.execute(select(AgentVersion)).scalars().all()) == 2

    # A ticket only ever resolves to its own org's agent.
    ticket = a.post(f"/agents/{aid}/talk", json={}).json()["ticket"]
    r = a.post(
        "/internal/voice/resolve",
        json={"ticket": ticket},
        headers={"X-Internal-Token": "internal-test-token"},
    )
    assert r.status_code == 200 and r.json()["org_id"] == str(a_org)


def test_compiled_prompt_uses_workspace_and_behaviour(orgs):
    a_org, _ = orgs
    c = login("owner@a.com")
    c.put("/workspace/profile", json={"name": "عيادة النور", "description": "Dental clinic", "tone": "warm"})
    c.post("/workspace/products", json={"name": "تنظيف أسنان", "price_sar": 199, "offers": "خصم 10%"})
    c.post("/workspace/instructions", json={"kind": "must_not_say", "body": "Never promise a cure"})
    aid = c.post(
        "/agents",
        json={
            "name": "سارة",
            "objections": [{"objection": "السعر غالي", "answer": "عندنا تقسيط"}],
            "ai_disclosure": False,
            "dialect_mirror": True,
        },
    ).json()["id"]
    p = c.get(f"/agents/{aid}/prompt").json()
    sp = p["system_prompt"]
    assert "عيادة النور" in sp and "تنظيف أسنان" in sp and "199 SAR" in sp and "خصم 10%" in sp
    assert "Never promise a cure" in sp and "السعر غالي" in sp and "[END_CALL]" in sp
    assert "Mirror the caller's Arabic dialect" in sp
    assert p["greeting"].startswith("السلام عليكم، معك سارة من عيادة النور")
    # The company-wide AI disclosure switch (ON by default) enforces disclosure even if the agent turns it off.
    assert p["behaviour"]["ai_disclosure"] is True and p["behaviour"]["ai_disclosure_enforced"] is True
    assert "ذكاء" in p["greeting"]
    with SessionLocal() as db:
        flag = db.execute(
            select(FeatureFlag).where(FeatureFlag.org_id == a_org, FeatureFlag.key == "ai_disclosure")
        ).scalar_one()
        flag.enabled = False
        db.commit()
    p = c.get(f"/agents/{aid}/prompt").json()
    assert p["behaviour"]["ai_disclosure"] is False and "ذكاء" not in p["greeting"]


def test_text_chat_falls_back_to_next_provider(orgs, fake_llm):
    a_org, _ = orgs
    c = login("owner@a.com")
    aid = c.post("/agents", json={"name": "Sara"}).json()["id"]
    assert c.post(f"/agents/{aid}/chat", json={"messages": [{"role": "user", "content": "ألو"}]}).json() == {
        "detail": "no_ai_provider"
    }
    _key(a_org, "gemini", "gemini-key-1")
    _key(a_org, "groq", "groq-key-1")
    fake_llm.script = {"gemini-key-1": [ProviderError.from_status(503)], "groq-key-1": ["ok"]}
    r = c.post(f"/agents/{aid}/chat", json={"messages": [{"role": "user", "content": "ألو"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "groq" and body["fallback_used"] is True and body["reply"] == "أهلًا من groq"
    system = fake_llm.calls[-1][1][0]
    assert system["role"] == "system" and "greeting" in system["content"]
    # The end-of-call token is stripped and reported.
    fake_llm.script = {"groq-key-1": ["مع السلامة! [END_CALL]"]}
    body = c.post(f"/agents/{aid}/chat", json={"messages": [{"role": "user", "content": "لا شكرا"}]}).json()
    assert body["reply"] == "مع السلامة!" and body["end_call"] is True


def test_preferred_llm_provider_goes_first(orgs, fake_llm):
    a_org, _ = orgs
    c = login("owner@a.com")
    _key(a_org, "gemini", "gemini-key-1")
    _key(a_org, "openrouter", "or-key-1")
    aid = c.post("/agents", json={"name": "Sara", "voice": {"llm_provider": "openrouter"}}).json()["id"]
    body = c.post(f"/agents/{aid}/chat", json={"messages": [{"role": "user", "content": "hi"}]}).json()
    assert body["provider"] == "openrouter" and body["fallback_used"] is False


def test_voice_ticket_and_internal_endpoints(orgs, monkeypatch):
    a_org, b_org = orgs
    c = login("owner@a.com")
    aid = c.post("/agents", json={"name": "Sara"}).json()["id"]
    assert c.post(f"/agents/{aid}/talk", json={}).json()["detail"] == "voice_worker_not_configured"
    monkeypatch.setattr(get_settings(), "internal_api_token", "internal-test-token")
    t = c.post(f"/agents/{aid}/talk", json={"contact_name": "Ali"}).json()
    assert t["ws_url"].endswith("/ws/talk") and t["has_keys"] is False

    H = {"X-Internal-Token": "internal-test-token"}
    assert c.post("/internal/voice/resolve", json={"ticket": t["ticket"]}).status_code == 401
    assert (
        c.post(
            "/internal/voice/resolve", json={"ticket": t["ticket"]}, headers={"X-Internal-Token": "nope"}
        ).status_code
        == 401
    )
    # A session cookie is not a ticket and a ticket is not a session.
    assert (
        c.post(
            "/internal/voice/resolve", json={"ticket": c.cookies.get("nida_session")}, headers=H
        ).status_code
        == 401
    )
    cfg = c.post("/internal/voice/resolve", json={"ticket": t["ticket"]}, headers=H).json()
    assert cfg["agent_id"] == aid and cfg["behaviour"]["wait_for_callee"] is True and cfg["system_prompt"]

    k1 = _key(a_org, "gemini", "gemini-key-1", priority=0)
    k2 = _key(a_org, "gemini", "gemini-key-2", priority=1)
    _key(b_org, "gemini", "gemini-key-b")
    lease = c.post(
        "/internal/keys/lease", json={"org_id": str(a_org), "capability": "realtime"}, headers=H
    ).json()
    assert lease["key_id"] == str(k1) and lease["api_key"] == "gemini-key-1"
    # Report a 429: the key cools down (health turns yellow) and the next lease skips it.
    r = c.post(
        "/internal/keys/report",
        json={
            "org_id": str(a_org),
            "key_id": str(k1),
            "capability": "realtime",
            "ok": False,
            "error_kind": "rate_limit",
        },
        headers=H,
    )
    assert r.status_code == 200
    lease = c.post(
        "/internal/keys/lease", json={"org_id": str(a_org), "capability": "realtime"}, headers=H
    ).json()
    assert lease["key_id"] == str(k2)
    r = c.post(
        "/internal/keys/lease",
        json={"org_id": str(a_org), "capability": "realtime", "exclude": [str(k2)]},
        headers=H,
    )
    assert r.status_code == 404 and r.json()["detail"] == "no_key"
    c.post(
        "/internal/keys/report",
        json={"org_id": str(a_org), "key_id": str(k2), "capability": "realtime", "ok": True, "units": 3},
        headers=H,
    )
    keys = {k["id"]: k for k in c.get("/integrations/keys").json()}
    assert keys[str(k1)]["health"] == "yellow" and keys[str(k2)]["success_count"] == 1
    # An org can't report on another org's key.
    with SessionLocal() as db:
        b_key = db.execute(select(ApiKey).where(ApiKey.org_id == b_org)).scalar_one()
    r = c.post(
        "/internal/keys/report",
        json={"org_id": str(a_org), "key_id": str(b_key.id), "capability": "tts", "ok": False},
        headers=H,
    )
    assert r.status_code == 404
