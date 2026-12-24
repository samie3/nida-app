"""Error paths: odd API answers, the key service down, unreadable settings. None may crash a call."""

import asyncio

import httpx
import pytest

from voice_worker.agent_tools import CallTools
from voice_worker.config import Settings, env_number
from voice_worker.errors import ProviderError
from voice_worker.keys import ApiKeySource
from voice_worker.main import TicketError, resolve_ticket
from voice_worker.smart_api import shadow_draft, smart_agent
from voice_worker.telephony.api_client import ApiError, NidaApi
from voice_worker.telephony.ari import AriClient, AriError
from voice_worker.telephony.supervise import resolve_supervise_ticket


def transport(status=200, content=b"<html>oops</html>", ctype="text/html"):
    return httpx.MockTransport(
        lambda req: httpx.Response(status, content=content, headers={"content-type": ctype})
    )


def down():
    def handler(req):
        raise httpx.ConnectError("down", request=req)

    return httpx.MockTransport(handler)


def run(coro):
    return asyncio.run(coro)


def test_unreadable_settings_fall_back(monkeypatch):
    monkeypatch.setenv("PROVIDER_TIMEOUT_SECONDS", "fast")
    monkeypatch.setenv("VOICE_MAX_SESSION_MINUTES", "-1")
    s = Settings()
    assert s.provider_timeout_seconds == 20.0 and s.max_session_minutes == 15
    monkeypatch.setenv("X", "2.5")
    assert env_number("X", 1.0) == 2.5


@pytest.mark.parametrize(
    "t,kind",
    [
        (down(), "network"),
        (transport(500), "server"),
        (transport(200), "server"),
        (transport(200, b'{"provider": "x"}', "application/json"), "server"),
    ],
)
def test_key_lease_failure_is_a_provider_error(t, kind):
    async def go():
        async with httpx.AsyncClient(transport=t) as c:
            return await ApiKeySource("o", "http://api", "t", client=c).lease("llm", [], None)

    with pytest.raises(ProviderError) as e:
        run(go())
    assert e.value.kind == kind


def test_key_lease_404_still_means_no_key():
    async def go():
        async with httpx.AsyncClient(transport=transport(404)) as c:
            return await ApiKeySource("o", "http://api", "t", client=c).lease("llm", [], None)

    assert run(go()) is None


def test_tool_with_non_json_answer():
    async def go():
        async with httpx.AsyncClient(transport=transport(200)) as c:
            return await CallTools(c, "http://api", "t", "c1").run("send_whatsapp", {"text": "hi"})

    assert run(go()) == {"ok": False, "error": "bad_answer"}


def test_ticket_resolve_non_json_is_api_down():
    async def go():
        async with httpx.AsyncClient(transport=transport(200)) as c:
            return await resolve_ticket(Settings(), c, "tk")

    with pytest.raises(TicketError) as e:
        run(go())
    assert e.value.reason == "api_error"


def test_supervise_ticket_non_json_is_none():
    async def go():
        async with httpx.AsyncClient(transport=transport(200)) as c:
            return await resolve_supervise_ticket(c, "http://api", "t", "tk")

    assert run(go()) is None


def test_smart_calls_with_odd_answers():
    assert run(smart_agent("http://api", "t", "c1", transport(200))) is None
    assert run(smart_agent("http://api", "t", "c1", transport(200, b"[1]", "application/json"))) is None
    assert run(shadow_draft("http://api", "t", "c1", "hi", [], transport(200))) is None


def test_nida_api_non_json_is_api_error():
    api = NidaApi("http://api", "t", transport=transport(200))
    with pytest.raises(ApiError):
        run(api.context("c1"))


def test_ari_non_json_is_ari_error():
    ari = AriClient("http://ari", "u", "p", transport=transport(200))
    with pytest.raises(AriError):
        run(ari.info())
