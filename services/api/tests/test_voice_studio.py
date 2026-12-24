"""Voice Studio: catalogue, preview (key-managed), cloning, sound library. Fake providers only."""

import io
import wave

import pytest

from app.crypto import encrypt
from app.db import SessionLocal
from app.key_manager import ProviderError
from app.models import ApiKey, Role
from app.routers import voice as voice_router
from app.tenancy import scope_session
from tests.helpers import add_user, login, make_org

MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 200


def wav(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


@pytest.fixture
def org():
    org_id, _ = make_org("Org A", "owner@a.com")
    return org_id


def _key(org_id, provider, raw, priority=0):
    with scope_session(SessionLocal(), org_id) as db:
        db.add(ApiKey(provider=provider, encrypted_key=encrypt(raw), key_hint=raw[-4:], priority=priority))
        db.commit()


def test_catalog_lists_voice_providers(org):
    c = login("owner@a.com")
    cat = {p["provider"]: p for p in c.get("/voice/catalog").json()}
    assert {"gemini", "openai", "elevenlabs", "cartesia", "fish", "minimax", "azure", "silma"} <= set(cat)
    assert "groq" not in cat and "openrouter" not in cat
    assert cat["gemini"]["stock_voices"] and cat["azure"]["stock_voices"][0]["id"].startswith("ar-SA")
    assert cat["elevenlabs"]["can_clone"] and not cat["azure"]["can_clone"]
    assert cat["silma"]["preview"] is True and cat["silma"]["can_preview"] is False


def test_preview_uses_provider_keys_with_rotation(org, monkeypatch):
    calls = []

    def fake_tts(provider, key, config, text, voice, speed):
        calls.append((provider, key, voice))
        if key == "el-key-1":
            raise ProviderError.from_status(429)
        return b"ID3fake-audio", "audio/mpeg"

    monkeypatch.setattr(voice_router, "TTS_CALL", fake_tts)
    c = login("owner@a.com")
    r = c.post("/voice/preview", json={"provider": "elevenlabs", "voice_id": "v1"})
    assert r.status_code == 503 and r.json()["detail"] == "no_key_for_provider"
    _key(org, "elevenlabs", "el-key-1", 0)
    _key(org, "elevenlabs", "el-key-2", 1)
    _key(org, "cartesia", "ca-key-1", 0)
    r = c.post("/voice/preview", json={"provider": "elevenlabs", "voice_id": "v1", "text": "مرحبا"})
    assert (
        r.status_code == 200 and r.content == b"ID3fake-audio" and r.headers["content-type"] == "audio/mpeg"
    )
    # Rotated to the second ElevenLabs key; never jumped to another provider (voice ids are per provider).
    assert [x[1] for x in calls] == ["el-key-1", "el-key-2"]


def test_preview_unsupported_provider_is_honest(org, monkeypatch):
    def fake_tts(provider, key, config, text, voice, speed):
        raise ProviderError("unsupported", "no api yet")

    monkeypatch.setattr(voice_router, "TTS_CALL", fake_tts)
    _key(org, "silma", "silma-key-123")
    c = login("owner@a.com")
    r = c.post("/voice/preview", json={"provider": "silma", "voice_id": "x"})
    assert r.status_code == 501 and r.json()["detail"] == "provider_preview_unsupported"
    assert c.post("/voice/preview", json={"provider": "groq", "voice_id": "x"}).status_code == 422


def test_offline_mode_previews_without_any_key(org, monkeypatch):
    """VOICE_PROVIDERS=local (try Nida with no keys): previews play a stand-in voice; the catalogue says so."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "voice_providers", "local")
    c = login("owner@a.com")
    assert all(p["offline_preview"] for p in c.get("/voice/catalog").json())
    r = c.post("/voice/preview", json={"provider": "elevenlabs", "voice_id": "v1", "text": "أهلًا وسهلًا"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(r.content)) as w:
        assert w.getnchannels() == 1 and w.getnframes() / w.getframerate() > 0.5
    monkeypatch.setattr(get_settings(), "voice_providers", "api")
    assert c.post("/voice/preview", json={"provider": "elevenlabs", "voice_id": "v1"}).status_code == 503


def test_live_voice_list_and_saved_voices(org, monkeypatch):
    monkeypatch.setattr(
        voice_router, "LIST_CALL", lambda p, k, cfg: [{"id": "abc", "name": "Noura", "language": "ar"}]
    )
    _key(org, "elevenlabs", "el-key-1")
    c = login("owner@a.com")
    assert c.get("/voice/providers/elevenlabs/voices").json()[0]["name"] == "Noura"
    assert c.get("/voice/providers/gemini/voices").json()[0]["id"] == "Kore"  # stock, no key needed
    v = c.post("/voice/voices", json={"name": "Noura", "provider": "elevenlabs", "provider_voice_id": "abc"})
    assert v.status_code == 201 and v.json()["kind"] == "stock"
    assert [x["name"] for x in c.get("/voice/voices").json()] == ["Noura"]
    assert c.delete(f"/voice/voices/{v.json()['id']}").status_code == 204


def test_clone_requires_consent_and_supported_provider(org, monkeypatch):
    seen = {}

    def fake_clone(provider, key, config, name, sample, filename, mime, language):
        seen.update(provider=provider, name=name, size=len(sample), mime=mime)
        return "cloned-voice-123"

    monkeypatch.setattr(voice_router, "CLONE_CALL", fake_clone)
    _key(org, "elevenlabs", "el-key-1")
    c = login("owner@a.com")
    files = {"file": ("me.wav", wav(12), "audio/wav")}
    r = c.post("/voice/clone", data={"name": "صوتي", "provider": "elevenlabs"}, files=files)
    assert r.status_code == 422 and r.json()["detail"] == "clone_consent_required"
    r = c.post("/voice/clone", data={"name": "x", "provider": "azure", "consent": "true"}, files=files)
    assert r.json()["detail"] == "clone_not_supported"
    r = c.post(
        "/voice/clone",
        data={"name": "x", "provider": "elevenlabs", "consent": "true"},
        files={"file": ("short.wav", wav(1), "audio/wav")},
    )
    assert r.json()["detail"] == "sample_length"
    r = c.post(
        "/voice/clone",
        data={"name": "x", "provider": "elevenlabs", "consent": "true"},
        files={"file": ("x.txt", b"hello world" * 20, "text/plain")},
    )
    assert r.json()["detail"] == "unsupported_audio"
    r = c.post("/voice/clone", data={"name": "   ", "provider": "elevenlabs", "consent": "true"}, files=files)
    assert r.status_code == 422  # a name of only spaces is no name
    r = c.post(
        "/voice/clone", data={"name": " صوتي ", "provider": "elevenlabs", "consent": "true"}, files=files
    )
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["kind"] == "clone" and v["provider_voice_id"] == "cloned-voice-123" and v["has_sample"]
    assert seen["mime"] == "audio/wav" and seen["name"] == "صوتي"
    assert c.get(f"/voice/voices/{v['id']}/sample").content[:4] == b"RIFF"


def test_sound_library_upload_play_and_link_to_agent(org):
    add_user(org, "viewer@a.com", Role.viewer)
    c = login("owner@a.com")
    r = c.post(
        "/voice/sounds",
        data={"kind": "ambience", "name": "Office"},
        files={"file": ("o.mp3", MP3, "audio/mpeg")},
    )
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["content_type"] == "audio/mpeg"
    bad = c.post(
        "/voice/sounds", data={"kind": "hold"}, files={"file": ("x.mp3", b"not audio at all", "audio/mpeg")}
    )
    assert bad.json()["detail"] == "unsupported_audio"
    assert c.post("/voice/sounds", data={"kind": "disco"}, files={"file": ("x.mp3", MP3)}).status_code == 422
    assert c.get(f"/voice/sounds/{sid}/file").content == MP3
    viewer = login("viewer@a.com")
    assert viewer.get(f"/voice/sounds/{sid}/file").status_code == 200
    assert (
        viewer.post("/voice/sounds", data={"kind": "hold"}, files={"file": ("o.mp3", MP3)}).status_code == 403
    )
    aid = c.post(
        "/agents", json={"name": "Sara", "sounds": {"ambience": sid, "ambience_volume": 0.2}}
    ).json()["id"]
    assert c.get(f"/agents/{aid}").json()["sounds"] == {"ambience": sid, "ambience_volume": 0.2}
    assert c.patch(f"/voice/sounds/{sid}", json={"kind": "hold"}).json()["kind"] == "hold"
    assert c.delete(f"/voice/sounds/{sid}").status_code == 204
    assert c.get(f"/voice/sounds/{sid}/file").status_code == 404


def test_arabic_previews_ask_for_a_saudi_accent():
    """Previews sound like calls: Arabic text gets the Saudi / Gulf style on voices that take one."""
    import json as _json

    import httpx

    from app.key_manager import calls

    sent = []

    def handler(request):
        sent.append(_json.loads(request.content))
        if "generativelanguage" in str(request.url):
            import base64 as _b64

            pcm = _b64.b64encode(b"\x00\x00" * 10).decode()
            return httpx.Response(
                200, json={"candidates": [{"content": {"parts": [{"inlineData": {"data": pcm}}]}}]}
            )
        return httpx.Response(200, content=b"mp3")

    old = calls.TRANSPORT
    calls.TRANSPORT = httpx.MockTransport(handler)
    try:
        calls.tts_once("openai", "k", {}, "أهلًا وسهلًا", "alloy")
        calls.tts_once("openai", "k", {}, "Hello there", "alloy")
        calls.tts_once("gemini", "k", {}, "أهلًا وسهلًا", "Kore")
        calls.tts_once("elevenlabs", "k", {"tts_model": "eleven_flash_v2_5"}, "أهلًا", "v1")
        calls.tts_once("openai", "k", {"tts_style": ""}, "أهلًا", "alloy")
    finally:
        calls.TRANSPORT = old
    assert "Saudi" in sent[0]["instructions"]
    assert "instructions" not in sent[1]
    # Since 2026-12-22 Gemini text is first put in everyday Saudi form (tanween dropped: أهلًا -> أهلا).
    assert sent[2]["contents"][0]["parts"][0]["text"].endswith(": أهلا وسهلا")
    assert "Saudi" in sent[2]["contents"][0]["parts"][0]["text"]
    assert sent[3]["language_code"] == "ar"
    assert "instructions" not in sent[4]  # switched off by the key's settings
