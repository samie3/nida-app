"""Social DMs & auto-commenting: auth, per-company switches (default OFF), tenant isolation, rule
matching, caps, pause-all, official-API connect, webhooks, AI replies. Every platform is faked."""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.ai import providers
from app.crypto import encrypt
from app.main import create_app
from app.models import Message, Role, SocialAccount, SocialActionLog, SocialCommentRule
from app.social import engine
from app.social.platforms import FAKE_SOCIAL, SocialError
from tests.calls_helpers import scoped
from tests.helpers import add_user, login, make_org

SECRET = "meta-app-secret-123"


@pytest.fixture
def ai(monkeypatch):
    state = {"calls": [], "fail": False}

    def fake(db, system, user, operation="after_call"):
        state["calls"].append((system, user))
        if state["fail"]:
            raise SocialError("down")
        return {"reply": "هلا! أبشر، السعر ١٥٠ ريال" if engine.is_arabic(user) else "Hi! It is 150 SAR."}

    monkeypatch.setattr(providers, "complete_json", fake)
    return state


def _org(name="Social Co", email="owner@social-co.com"):
    org_id, _ = make_org(name, email)
    return org_id, login(email)


def _connect_instagram(org_id, keys=True):
    with scoped(org_id) as db:
        db.add(
            SocialAccount(
                platform="instagram",
                status="connected",
                app_id="1234567890" if keys else "",
                app_secret_enc=encrypt(SECRET) if keys else "",
                access_token_enc=encrypt("tok"),
                external_id="ig-own",
                page_id="page-1",
                handle="shop",
                meta={},
            )
        )
        db.commit()


def _post_meta(client: TestClient, org_id, payload: dict, secret: str = SECRET):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post(
        f"/webhooks/social/meta/{org_id}",
        content=raw,
        headers={"x-hub-signature-256": sig, "content-type": "application/json"},
    )


def _comment(cid: str, text: str, user="fan1", uid="u-1"):
    return {
        "object": "instagram",
        "entry": [
            {
                "changes": [
                    {
                        "field": "comments",
                        "value": {"id": cid, "text": text, "from": {"id": uid, "username": user}},
                    }
                ]
            }
        ],
    }


def _dm(mid: str, text: str, sender="igsid-9"):
    return {
        "object": "instagram",
        "entry": [{"messaging": [{"sender": {"id": sender}, "message": {"mid": mid, "text": text}}]}],
    }


def _logs(org_id):
    with scoped(org_id) as db:
        return [
            (r.kind, r.status, r.reason)
            for r in db.query(SocialActionLog).order_by(SocialActionLog.created_at).all()
        ]


# ------------------------------------------------------------------------------------ auth + defaults
@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/social/overview"),
        ("get", "/social/settings"),
        ("patch", "/social/settings"),
        ("post", "/social/pause"),
        ("get", "/social/conversations"),
        ("get", "/social/rules"),
        ("post", "/social/rules"),
        ("get", "/social/log"),
        ("post", "/social/accounts/instagram/connect"),
        ("put", "/social/accounts/x/keys"),
        ("post", "/social/sync"),
    ],
)
def test_requires_login(client, method, path):
    r = getattr(client, method)(path, **({} if method == "get" else {"json": {}}))
    assert r.status_code == 401


def test_switches_default_off_and_roles(client):
    org_id, owner = _org()
    ov = owner.get("/social/overview").json()
    s = ov["settings"]
    assert all(v is False for v in s["dm_auto_reply"].values())
    assert all(v is False for v in s["auto_comment"].values())
    assert set(s["dm_auto_reply"]) == {"instagram", "tiktok", "x", "whatsapp"}
    assert s["paused"] is False and s["daily_cap"] == 200
    plats = {a["platform"]: a for a in ov["accounts"]}
    assert set(plats) == {"instagram", "tiktok", "x", "whatsapp"}
    assert plats["instagram"]["keys_ready"] is False and plats["instagram"]["status"] == "not_connected"
    assert plats["tiktok"]["capabilities"] == {"dm": False, "comments": False}

    add_user(org_id, "agent@social-co.com", Role.agent)
    add_user(org_id, "viewer@social-co.com", Role.viewer)
    viewer, agent = login("viewer@social-co.com"), login("agent@social-co.com")
    assert viewer.patch("/social/settings", json={"auto_comment": {"instagram": True}}).status_code == 403
    assert agent.patch("/social/settings", json={"auto_comment": {"instagram": True}}).status_code == 403
    assert viewer.post("/social/pause", json={"paused": True}).status_code == 403
    # Anyone on the team who can reply can press pause-all; only admins resume.
    assert agent.post("/social/pause", json={"paused": True}).json()["paused"] is True
    assert agent.post("/social/pause", json={"paused": False}).status_code == 403
    assert owner.post("/social/pause", json={"paused": False}).json()["paused"] is False

    r = owner.patch("/social/settings", json={"auto_comment": {"instagram": True}, "daily_cap": 50})
    assert r.json()["auto_comment"]["instagram"] is True and r.json()["auto_comment"]["x"] is False
    assert r.json()["daily_cap"] == 50
    assert owner.patch("/social/settings", json={"auto_comment": {"facebook": True}}).status_code == 422
    assert owner.patch("/social/settings", json={"daily_cap": 5000}).status_code == 422
    # The webhook verify token is for admins only.
    assert owner.get("/social/settings").json()["webhook_verify_token"]
    assert viewer.get("/social/settings").json()["webhook_verify_token"] == ""


# ---------------------------------------------------------------------------------------- tenancy
def test_tenant_isolation(client, ai):
    a_id, a = _org("A Co", "a@social-co.com")
    b_id, b = _org("B Co", "b@social-co.com")
    _connect_instagram(a_id)
    a.patch("/social/settings", json={"auto_comment": {"instagram": True}})
    rule = a.post(
        "/social/rules", json={"platform": "instagram", "keywords": "سعر", "template": "حياك {name} بالخاص"}
    ).json()
    assert _post_meta(client, a_id, _dm("m-1", "السلام عليكم")).status_code == 200

    assert b.get("/social/rules").json() == []
    assert b.get("/social/conversations").json()["items"] == []
    assert b.get("/social/log").json() == []
    assert b.patch(f"/social/rules/{rule['id']}", json={"enabled": False}).status_code == 404
    assert b.delete(f"/social/rules/{rule['id']}").status_code == 404
    conv = a.get("/social/conversations").json()["items"]
    assert len(conv) == 1
    assert b.get(f"/social/conversations/{conv[0]['contact_id']}").status_code == 404
    assert (
        b.post(
            f"/social/conversations/{conv[0]['contact_id']}/suggest", json={"platform": "instagram"}
        ).status_code
        == 404
    )
    # B's switches stay OFF while A's are on; B's webhook cannot be signed with A's secret.
    assert b.get("/social/settings").json()["auto_comment"]["instagram"] is False
    assert _post_meta(client, b_id, _dm("m-2", "hi")).status_code == 401


# ------------------------------------------------------------------------------------ rule matching
def test_rule_matching_units():
    r = SocialCommentRule(platform="instagram", keywords=["كم السعر", "price"], template="x")
    assert engine.rule_matches(r, "كَمْ السّعر لو سمحت؟")
    assert engine.rule_matches(r, "What's the PRICE?")
    assert not engine.rule_matches(r, "priceless view")  # whole words only
    assert not engine.rule_matches(r, "روعة")
    assert engine.rule_matches(SocialCommentRule(keywords=["سعر"]), "وش السعر؟")  # ال is ignored
    assert engine.rule_matches(SocialCommentRule(keywords=["السعر"]), "بكم سعر الباقة")
    assert not engine.rule_matches(SocialCommentRule(keywords=["سعر"]), "تسعيرة")
    catch_all = SocialCommentRule(platform="instagram", keywords=[], template="x")
    assert engine.rule_matches(catch_all, "روعة") and not engine.rule_matches(catch_all, "  !! ")
    assert engine.normalize("إأآ ى ة") == "ااا ي ه"
    assert engine.parse_keywords("سعر، بكم,price\nprice") == ["سعر", "بكم", "price"]
    night = datetime(2026, 12, 22, 23, 30, tzinfo=UTC)
    assert engine.in_quiet_hours("22:00", "08:00", night)
    assert not engine.in_quiet_hours("22:00", "08:00", night.replace(hour=12))
    assert engine.in_quiet_hours("13:00", "14:00", night.replace(hour=13, minute=5))
    assert not engine.in_quiet_hours("", "", night) and not engine.in_quiet_hours("25:00", "08:00", night)
    assert engine.render_template("هلا {name}، حياك بالخاص", "sara") == "هلا @sara، حياك بالخاص"


def test_specific_rule_wins_over_catch_all(client):
    org_id, owner = _org()
    owner.post("/social/rules", json={"platform": "instagram", "template": "شكراً لك"})
    owner.post(
        "/social/rules", json={"platform": "instagram", "keywords": ["سعر"], "template": "السعر بالخاص"}
    )
    r = owner.post("/social/rules/test", json={"platform": "instagram", "text": "كم السعر"}).json()
    assert r["rule"]["template"] == "السعر بالخاص"
    assert r["would_send"] is False and r["reason"] == "switched_off"  # default OFF
    r = owner.post("/social/rules/test", json={"platform": "instagram", "text": "روعة"}).json()
    assert r["rule"]["template"] == "شكراً لك"
    assert owner.post("/social/rules", json={"platform": "instagram", "template": ""}).status_code == 422
    assert owner.post("/social/rules", json={"platform": "facebook", "template": "x"}).status_code == 422
    assert (
        owner.post("/social/rules", json={"platform": "x", "template": "x", "quiet_start": "9pm"}).status_code
        == 422
    )


# ---------------------------------------------------------------------------- comments + safety caps
def test_auto_comment_flow_caps_and_pause(client, ai):
    org_id, owner = _org()
    _connect_instagram(org_id)
    rule = owner.post(
        "/social/rules",
        json={
            "platform": "instagram",
            "keywords": ["سعر"],
            "template": "هلا {name}، كلمنا بالخاص",
            "daily_cap": 2,
        },
    ).json()

    # Switch OFF (default): nothing is sent, the skip is logged.
    assert _post_meta(client, org_id, _comment("c1", "كم السعر؟")).status_code == 200
    assert FAKE_SOCIAL.sent == []
    assert _logs(org_id) == [("comment_reply", "skipped", "switched_off")]

    owner.patch("/social/settings", json={"auto_comment": {"instagram": True}})
    _post_meta(client, org_id, _comment("c2", "كم السعر؟", user="sara"))
    assert FAKE_SOCIAL.sent[-1] == {
        "kind": "comment",
        "platform": "instagram",
        "to": "c2",
        "text": "هلا @sara، كلمنا بالخاص",
    }
    # Same comment again (webhook retry): never twice.
    _post_meta(client, org_id, _comment("c2", "كم السعر؟", user="sara"))
    assert len(FAKE_SOCIAL.sent) == 1
    # Unmatched comment: ignored and not logged. Our own account's comment: ignored.
    _post_meta(client, org_id, _comment("c3", "روعة"))
    _post_meta(client, org_id, _comment("c4", "السعر", uid="ig-own"))
    assert len(FAKE_SOCIAL.sent) == 1

    _post_meta(client, org_id, _comment("c5", "السعر كم"))
    _post_meta(client, org_id, _comment("c6", "السعر كم"))  # rule cap 2 reached
    assert len(FAKE_SOCIAL.sent) == 2
    assert _logs(org_id)[-1] == ("comment_reply", "skipped", "rule_cap")

    owner.patch(f"/social/rules/{rule['id']}", json={"daily_cap": 100})
    owner.patch("/social/settings", json={"daily_cap": 2})  # company-wide cap
    _post_meta(client, org_id, _comment("c7", "السعر"))
    assert _logs(org_id)[-1][2] == "daily_cap"

    owner.patch("/social/settings", json={"daily_cap": 100})
    owner.post("/social/pause", json={"paused": True})
    _post_meta(client, org_id, _comment("c8", "السعر"))
    assert _logs(org_id)[-1][2] == "paused" and len(FAKE_SOCIAL.sent) == 2

    owner.post("/social/pause", json={"paused": False})
    owner.patch(f"/social/rules/{rule['id']}", json={"quiet_start": "00:00", "quiet_end": "23:59"})
    _post_meta(client, org_id, _comment("c9", "السعر"))
    assert _logs(org_id)[-1][2] == "quiet_hours"

    log = owner.get("/social/log").json()
    assert log[0]["reason"] == "quiet_hours" and {x["status"] for x in log} == {"sent", "skipped"}


def test_hourly_platform_limit(client, monkeypatch):
    org_id, owner = _org()
    _connect_instagram(org_id)
    monkeypatch.setitem(engine.HOURLY_LIMIT, "instagram", 1)
    owner.patch("/social/settings", json={"auto_comment": {"instagram": True}})
    owner.post("/social/rules", json={"platform": "instagram", "template": "شكراً"})
    _post_meta(client, org_id, _comment("h1", "حلو"))
    _post_meta(client, org_id, _comment("h2", "حلو"))
    assert len(FAKE_SOCIAL.sent) == 1 and _logs(org_id)[-1][2] == "rate_limited"


def test_ai_comment_reply_and_platform_failure(client, ai):
    org_id, owner = _org()
    _connect_instagram(org_id)
    owner.patch("/social/settings", json={"auto_comment": {"instagram": True}})
    owner.post("/social/rules", json={"platform": "instagram", "reply_mode": "ai"})
    _post_meta(client, org_id, _comment("a1", "بكم هذا؟"))
    assert FAKE_SOCIAL.sent[-1]["text"].startswith("هلا")
    system = ai["calls"][-1][0]
    assert "public comment" in system and "Never name any technology" in system
    FAKE_SOCIAL.fail_next.append(SocialError("reconnect_needed"))
    _post_meta(client, org_id, _comment("a2", "بكم؟"))
    assert _logs(org_id)[-1] == ("comment_reply", "failed", "reconnect_needed")
    assert owner.get("/social/overview").json()["accounts"][0]["status"] == "error"


def test_tiktok_actions_are_unsupported_not_faked(client):
    org_id, owner = _org()
    owner.patch("/social/settings", json={"auto_comment": {"tiktok": True}})
    owner.post("/social/rules", json={"platform": "tiktok", "template": "شكراً"})
    r = owner.post("/social/rules/test", json={"platform": "tiktok", "text": "هلا"}).json()
    assert r["reason"] == "unsupported"


# ------------------------------------------------------------------------------------------- DMs
def test_dm_lands_in_shared_inbox_and_auto_reply(client, ai):
    org_id, owner = _org()
    _connect_instagram(org_id)
    _post_meta(client, org_id, _dm("mid-1", "كم سعر الباقة؟"))
    _post_meta(client, org_id, _dm("mid-1", "كم سعر الباقة؟"))  # retry: stored once
    conv = owner.get("/social/conversations").json()["items"]
    assert len(conv) == 1 and conv[0]["channel"] == "instagram" and conv[0]["unread"] == 1
    # Same Message model as the Inbox: the conversation shows there too, with its channel.
    inbox = owner.get("/inbox/conversations").json()["items"]
    assert inbox[0]["last"]["channel"] == "instagram"
    assert _logs(org_id) == [("dm_reply", "skipped", "switched_off")]
    assert FAKE_SOCIAL.sent == []

    owner.patch("/social/settings", json={"dm_auto_reply": {"instagram": True}})
    _post_meta(client, org_id, _dm("mid-2", "متى تفتحون؟"))
    assert FAKE_SOCIAL.sent[-1]["kind"] == "dm" and FAKE_SOCIAL.sent[-1]["to"] == "igsid-9"
    assert _logs(org_id)[-1] == ("dm_reply", "sent", "")
    thread = owner.get(f"/social/conversations/{conv[0]['contact_id']}").json()
    assert [m["direction"] for m in thread["messages"]] == ["in", "in", "out"]
    assert thread["messages"][-1]["sent_by"] == "auto"

    ai["fail"] = True
    _post_meta(client, org_id, _dm("mid-3", "هلا"))
    assert _logs(org_id)[-1] == ("dm_reply", "failed", "ai_unavailable")


def test_manual_reply_and_suggest(client, ai):
    org_id, owner = _org()
    _connect_instagram(org_id)
    _post_meta(client, org_id, _dm("mid-1", "Do you deliver?"))
    cid = owner.get("/social/conversations").json()["items"][0]["contact_id"]
    s = owner.post(f"/social/conversations/{cid}/suggest", json={"platform": "instagram"})
    assert s.status_code == 200 and s.json()["reply"] == "Hi! It is 150 SAR."
    assert FAKE_SOCIAL.sent == []  # a suggestion is never sent by itself
    r = owner.post(
        f"/social/conversations/{cid}/reply", json={"platform": "instagram", "body": "Yes, we do."}
    )
    assert r.status_code == 201 and r.json()["status"] == "sent"
    assert FAKE_SOCIAL.sent[-1]["text"] == "Yes, we do."
    assert owner.get("/social/log").json()[0]["auto"] is False
    assert (
        owner.post(f"/social/conversations/{cid}/reply", json={"platform": "tiktok", "body": "x"}).status_code
        == 409
    )
    owner.post(f"/social/conversations/{cid}/read")
    assert owner.get("/social/conversations").json()["items"][0]["unread"] == 0
    ai["fail"] = True
    assert (
        owner.post(f"/social/conversations/{cid}/suggest", json={"platform": "instagram"}).json()["detail"]
        == "social_ai_unavailable"
    )


def test_whatsapp_auto_reply_uses_existing_channel(client, ai):
    from app.db import SessionLocal
    from app.messaging.channels import FAKE_OUTBOX
    from app.messaging.service import receive
    from app.models import Org
    from app.tenancy import scope_session

    org_id, owner = _org()

    def inbound(ext):
        db = scope_session(SessionLocal(), org_id)
        try:
            receive(
                db,
                db.get(Org, org_id),
                channel="whatsapp",
                from_addr="+966500000001",
                body="كم السعر؟",
                external_id=ext,
            )
            db.commit()
        finally:
            db.close()

    inbound("wa-1")
    assert FAKE_OUTBOX.last("whatsapp") is None  # OFF by default
    owner.patch("/social/settings", json={"dm_auto_reply": {"whatsapp": True}})
    inbound("wa-2")
    assert FAKE_OUTBOX.last("whatsapp").body.startswith("هلا")
    assert _logs(org_id)[-1] == ("dm_reply", "sent", "")
    conv = owner.get("/social/conversations?platform=whatsapp").json()["items"]
    assert conv and conv[0]["channel"] == "whatsapp"


# --------------------------------------------------------------------------------------- connect
def test_connect_needs_keys_then_official_oauth(client):
    org_id, owner = _org()
    r = owner.post("/social/accounts/instagram/connect", json={"locale": "en"})
    assert r.status_code == 409 and r.json()["detail"] == "social_keys_missing"
    assert owner.put("/social/accounts/instagram/keys", json={"app_id": "123 456"}).status_code == 422
    assert owner.put("/social/accounts/instagram/keys", json={"app_id": "1234567890"}).status_code == 422
    acc = owner.put(
        "/social/accounts/instagram/keys", json={"app_id": "1234567890", "app_secret": SECRET}
    ).json()
    assert acc["keys_ready"] and acc["keys_source"] == "company" and "app_secret" not in json.dumps(acc)
    url = owner.post("/social/accounts/instagram/connect", json={"locale": "en"}).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://www.facebook.com/") and q["client_id"] == ["1234567890"]
    assert "instagram_manage_comments" in q["scope"][0]
    cb = owner.get(
        "/social/oauth/instagram/callback",
        params={"state": q["state"][0], "code": "abc"},
        follow_redirects=False,
    )
    assert cb.status_code == 303 and cb.headers["location"] == "/en/social?tab=accounts&connected=instagram"
    ig = owner.get("/social/overview").json()["accounts"][0]
    assert ig["status"] == "connected" and ig["handle"] == "demo_instagram"
    # The state is single-use and bound to the user who pressed Connect.
    again = owner.get(
        "/social/oauth/instagram/callback",
        params={"state": q["state"][0], "code": "abc"},
        follow_redirects=False,
    )
    assert "error=state_invalid" in again.headers["location"]
    assert owner.post("/social/accounts/instagram/disconnect").json()["status"] == "not_connected"


def test_x_connect_uses_pkce_and_poll_is_rate_limited(client, ai):
    from app.social.platforms import Incoming

    org_id, owner = _org()
    owner.put("/social/accounts/x/keys", json={"app_id": "x-client-id", "app_secret": "x-secret-value"})
    url = owner.post("/social/accounts/x/connect", json={"locale": "ar"}).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and "dm.write" in q["scope"][0]
    owner.get(
        "/social/oauth/x/callback", params={"state": q["state"][0], "code": "c"}, follow_redirects=False
    )
    owner.patch("/social/settings", json={"auto_comment": {"x": True}})
    owner.post("/social/rules", json={"platform": "x", "template": "شكراً لك"})
    FAKE_SOCIAL.inbox += [
        Incoming("comment", "1001", "u7", "fan", "رهيب"),
        Incoming("dm", "2001", "u8", "", "hello"),
    ]
    out = owner.post("/social/sync").json()["x"]
    assert out == {"dms": 1, "comments": 1}
    assert FAKE_SOCIAL.sent[-1] == {"kind": "comment", "platform": "x", "to": "1001", "text": "شكراً لك"}
    assert owner.post("/social/sync").json()["x"]["skipped"] == "too_soon"


def test_meta_webhook_verify_and_signature(client):
    org_id, owner = _org()
    token = owner.get("/social/settings").json()["webhook_verify_token"]
    ok = client.get(
        f"/webhooks/social/meta/{org_id}",
        params={"hub.mode": "subscribe", "hub.verify_token": token, "hub.challenge": "42"},
    )
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get(
        f"/webhooks/social/meta/{org_id}",
        params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"},
    )
    assert bad.status_code == 403
    _connect_instagram(org_id)
    assert _post_meta(client, org_id, _dm("m", "hi"), secret="wrong").status_code == 401
    with scoped(org_id) as db:
        assert db.query(Message).count() == 0


def test_legacy_browser_connect_is_off_by_default(client, tmp_path, monkeypatch):
    _org()
    owner = login("owner@social-co.com")
    r = owner.post("/api/v1/social-outreach/connect", json={"platform": "instagram", "launch": True})
    assert r.status_code == 200
    assert r.json().get("launched") in (False, None)


def test_overview_reports_whatsapp_from_existing_channel(client):
    org_id, owner = _org()
    wa = next(a for a in owner.get("/social/overview").json()["accounts"] if a["platform"] == "whatsapp")
    assert wa["status"] == "not_connected" and wa["capabilities"]["dm"] is True


def test_unauthenticated_app_is_rejected():
    c = TestClient(create_app())
    assert c.get("/social/overview").status_code == 401
