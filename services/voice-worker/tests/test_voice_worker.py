import pytest
from fastapi.testclient import TestClient

from voice_worker.adapters import ProviderHealth, TTSProvider
from voice_worker.adapters.registry import AdapterRegistry
from voice_worker.main import app


def test_health():
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert set(body["adapters"]) == {"realtime", "llm", "stt", "tts"}


class FakeTTS:
    name = "fake"

    async def health(self):
        return ProviderHealth.green

    async def synthesize_stream(self, text, voice_id, fmt):
        yield b"\x00\x00"


def test_registry_and_protocol():
    reg = AdapterRegistry()
    reg.register("tts", "fake", FakeTTS)
    tts = reg.create("tts", "fake")
    assert isinstance(tts, TTSProvider)
    assert reg.names("tts") == ["fake"]
    with pytest.raises(LookupError):
        reg.create("tts", "missing")
    with pytest.raises(ValueError):
        reg.register("video", "x", FakeTTS)
