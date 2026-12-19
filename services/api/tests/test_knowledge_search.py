"""Knowledge embeddings (pgvector) + search, with a fake embedding provider (no network)."""

import hashlib
import math
import re

import pytest

from app.crypto import encrypt
from app.db import SessionLocal
from app.key_manager import ProviderError
from app.models import ApiKey
from app.services import embeddings
from app.tenancy import scope_session
from tests.helpers import login, make_org

DIM = 512


def fake_vector(text: str) -> list[float]:
    """Deterministic bag-of-words vector: texts sharing words point the same way."""
    v = [0.0] * DIM
    for w in re.findall(r"\w+", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0  # noqa: S324 - test only
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class FakeEmbed:
    def __init__(self):
        self.calls = 0
        self.fail_keys: set[str] = set()

    def __call__(self, provider, key, config, texts, task):
        self.calls += 1
        if key in self.fail_keys:
            raise ProviderError.from_status(429)
        return f"{provider}:fake@{DIM}", [fake_vector(t) for t in texts]


@pytest.fixture
def fake_embed(monkeypatch):
    fake = FakeEmbed()
    for p in list(embeddings.EMBED_CALLS):
        monkeypatch.setitem(embeddings.EMBED_CALLS, p, fake)
    return fake


@pytest.fixture
def org():
    org_id, _ = make_org("Org A", "owner@a.com")
    return org_id


def _key(org_id, provider, raw):
    with scope_session(SessionLocal(), org_id) as db:
        db.add(ApiKey(provider=provider, encrypted_key=encrypt(raw), key_hint=raw[-4:]))
        db.commit()


NOTES = {
    "Prices": "Teeth cleaning costs 199 riyals. Whitening costs 899 riyals.",
    "Hours": "We open Sunday to Thursday from 9 am to 9 pm. Friday closed.",
    "الموقع": "العيادة في حي النخيل بالرياض قرب طريق الملك فهد.",
}


def _add_notes(c):
    for title, text in NOTES.items():
        assert c.post("/knowledge/note", json={"title": title, "text": text}).status_code == 201


def test_notes_are_embedded_and_vector_search_finds_them(org, fake_embed):
    _key(org, "gemini", "gemini-key-1")
    c = login("owner@a.com")
    _add_notes(c)
    docs = c.get("/knowledge").json()
    assert all(d["embedded"] == d["chunks"] == 1 for d in docs)
    r = c.get("/knowledge/search", params={"q": "are you open on sunday"}).json()
    assert r["mode"] == "vector" and r["results"][0]["title"] == "Hours"
    r = c.get("/knowledge/search", params={"q": "how much is teeth cleaning"}).json()
    assert r["results"][0]["title"] == "Prices"


def test_without_any_key_search_falls_back_to_keywords(org, fake_embed):
    c = login("owner@a.com")
    _add_notes(c)
    assert all(d["embedded"] == 0 for d in c.get("/knowledge").json())  # kept for later, no error
    r = c.get("/knowledge/search", params={"q": "whitening price"}).json()
    assert r["mode"] == "keyword" and r["results"][0]["title"] == "Prices"
    # Arabic: "الرياض" matches "بالرياض" text (prefix-insensitive).
    r = c.get("/knowledge/search", params={"q": "وين موقعكم في الرياض"}).json()
    assert r["results"] and r["results"][0]["title"] == "الموقع"
    # Adding a key later + reindex embeds everything.
    _key(org, "gemini", "gemini-key-1")
    assert c.post("/knowledge/reindex").json() == {"embedded": 3, "pending": 0, "error": None}
    assert c.get("/knowledge/search", params={"q": "whitening price"}).json()["mode"] == "vector"


def test_embedding_key_rotation(org, fake_embed):
    _key(org, "gemini", "gemini-key-1")
    _key(org, "openai", "openai-key-1")
    fake_embed.fail_keys = {"gemini-key-1"}
    c = login("owner@a.com")
    c.post("/knowledge/note", json={"title": "Hours", "text": NOTES["Hours"]})
    assert c.get("/knowledge").json()[0]["embedded"] == 1
    usage = {i["provider"]: i for i in c.get("/integrations/usage").json()["items"]}
    assert usage["gemini"]["failures"] == 1 and usage["openai"]["calls"] == 1


def test_search_is_tenant_isolated(org, fake_embed):
    make_org("Org B", "owner@b.com")
    _key(org, "gemini", "gemini-key-1")
    a = login("owner@a.com")
    _add_notes(a)
    b = login("owner@b.com")
    assert b.get("/knowledge/search", params={"q": "teeth cleaning hours"}).json()["results"] == []


def test_agent_knowledge_links_limit_search(org, fake_embed, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "internal_api_token", "tok")
    _key(org, "gemini", "gemini-key-1")
    c = login("owner@a.com")
    _add_notes(c)
    hours_id = next(d["id"] for d in c.get("/knowledge").json() if d["title"] == "Hours")
    aid = c.post("/agents", json={"name": "Sara", "knowledge_doc_ids": [hours_id]}).json()["id"]
    r = c.post(
        "/internal/knowledge/search",
        json={"org_id": str(org), "agent_id": aid, "query": "teeth cleaning price"},
        headers={"X-Internal-Token": "tok"},
    ).json()
    assert {x["title"] for x in r["results"]} == {"Hours"}  # only linked docs
    assert r["block"].startswith("Relevant knowledge:")
