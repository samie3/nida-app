from app.models import Role
from tests.helpers import add_user, login, make_org


def test_key_crud_never_returns_secret():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    r = c.post(
        "/integrations/keys", json={"provider": "gemini", "key": "AIzaSyTESTKEY-abcd1234", "label": "Main"}
    )
    assert r.status_code == 201
    body = r.json()
    assert body["key_hint"] == "…1234" and "AIzaSy" not in str(body)
    assert body["health"] == "green"
    assert "AIzaSy" not in c.get("/integrations/keys").text
    assert c.post("/integrations/keys", json={"provider": "nope", "key": "x" * 20}).status_code == 422
    assert (
        c.post("/integrations/keys", json={"provider": "gemini", "key": "has space inside"}).status_code
        == 422
    )
    kid = body["id"]
    assert (
        c.patch(f"/integrations/keys/{kid}", json={"label": "Backup", "priority": 5}).json()["label"]
        == "Backup"
    )
    # audit log mentions the key event but never the secret
    assert "AIzaSy" not in c.get("/settings/audit").text
    assert c.delete(f"/integrations/keys/{kid}").status_code == 204


def test_azure_config_kept_and_unknown_fields_dropped():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    r = c.post(
        "/integrations/keys",
        json={"provider": "azure", "key": "azurekey12345678", "config": {"region": "uaenorth", "evil": "x"}},
    )
    assert r.json()["config"] == {"region": "uaenorth"}


def test_provider_order_editable_and_validated():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    order = c.get("/integrations/order").json()
    assert [x["provider"] for x in order["llm"] if x["enabled"]][:2] == ["gemini", "groq"]
    r = c.put(
        "/integrations/order/llm",
        json={
            "providers": [
                {"provider": "openrouter"},
                {"provider": "gemini"},
                {"provider": "groq", "enabled": False},
            ]
        },
    )
    assert r.status_code == 200
    assert [x["provider"] for x in r.json()["llm"] if x["enabled"]] == ["openrouter", "gemini"]
    # ElevenLabs is not an LLM -> rejected
    assert (
        c.put("/integrations/order/llm", json={"providers": [{"provider": "elevenlabs"}]}).status_code == 422
    )
    assert c.put("/integrations/order/video", json={"providers": []}).status_code == 404


def test_providers_catalogue_and_usage():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    cat = {p["provider"]: p for p in c.get("/integrations/providers").json()}
    assert set(cat) >= {
        "gemini",
        "openai",
        "groq",
        "openrouter",
        "elevenlabs",
        "cartesia",
        "silma",
        "fish",
        "minimax",
        "azure",
    }
    assert cat["silma"]["stub"] is True and cat["silma"]["test_supported"] is False
    assert cat["gemini"]["health"] == "unknown"
    assert c.get("/integrations/usage").json()["total_calls"] == 0


def test_test_button_for_stub_provider_is_honest():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    kid = c.post("/integrations/keys", json={"provider": "silma", "key": "silma-key-123456"}).json()["id"]
    assert c.post(f"/integrations/keys/{kid}/test").json()["status"] == "unsupported"


def test_agent_and_viewer_cannot_manage_keys():
    org, _ = make_org("Org A", "owner@a.com")
    add_user(org, "agent@a.com", Role.agent)
    agent = login("agent@a.com")
    assert agent.get("/integrations/health").status_code == 200
    assert agent.post("/integrations/keys", json={"provider": "gemini", "key": "x" * 20}).status_code == 403
    assert agent.put("/integrations/order/llm", json={"providers": []}).status_code == 403


def test_org_cannot_touch_other_orgs_keys():
    make_org("Org A", "owner@a.com")
    make_org("Org B", "owner@b.com")
    b = login("owner@b.com")
    kid = b.post("/integrations/keys", json={"provider": "groq", "key": "gsk_secret_b_1234"}).json()["id"]
    a = login("owner@a.com")
    assert a.patch(f"/integrations/keys/{kid}", json={"enabled": False}).status_code == 404
    assert a.post(f"/integrations/keys/{kid}/test").status_code == 404
    assert a.delete(f"/integrations/keys/{kid}").status_code == 404
    assert b.get("/integrations/keys").json()[0]["enabled"] is True
