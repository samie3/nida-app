"""Builders for Phase 4 tests: agents, voices, finished calls and a scripted fake LLM."""

import json
from datetime import datetime, timedelta

import pytest

from app.ai import providers
from app.crypto import encrypt
from app.key_manager import CallResult
from app.models import Agent, AgentVersion, ApiKey, Call, Voice
from app.services import agent_prompt
from tests.calls_helpers import scoped


def add_agent(org_id, name="Sara", **kw) -> str:
    with scoped(org_id) as db:
        a = Agent(
            name=name,
            greeting="السلام عليكم، معك {agent_name} من {business_name}",
            polite_close="شكراً لوقتك",
            **kw,
        )
        db.add(a)
        db.flush()
        db.add(AgentVersion(agent_id=a.id, version=1, snapshot=agent_prompt.snapshot(a), note="created"))
        db.commit()
        return str(a.id)


def add_voice(org_id, provider="cartesia", vid="voice-x", **meta) -> str:
    with scoped(org_id) as db:
        v = Voice(name=f"{provider}:{vid}", provider=provider, provider_voice_id=vid, meta=meta)
        db.add(v)
        db.commit()
        return str(v.id)


def add_gemini_key(org_id):
    with scoped(org_id) as db:
        db.add(ApiKey(provider="gemini", encrypted_key=encrypt("fake-key-1234"), key_hint="1234"))
        db.commit()


def add_call(
    org_id,
    contact_id,
    *,
    at: datetime,
    answered: bool = True,
    outcome: str | None = None,
    campaign_id=None,
    agent_id=None,
    duration: int = 60,
    transcript: list | None = None,
    direction: str = "out",
) -> str:
    with scoped(org_id) as db:
        c = Call(
            direction=direction,
            status="completed" if answered else "no_answer",
            contact_id=contact_id,
            campaign_id=campaign_id,
            agent_id=agent_id,
            remote_number="+966500000000",
            started_at=at,
            answered_at=at + timedelta(seconds=8) if answered else None,
            ended_at=at + timedelta(seconds=duration),
            duration_seconds=duration if answered else 0,
            outcome=outcome,
            transcript=transcript or [],
            created_at=at,
        )
        db.add(c)
        db.commit()
        return str(c.id)


@pytest.fixture
def script_llm(monkeypatch):
    """Fake Gemini: answers by what the system prompt asks for. `calls` records every system prompt."""
    state = {"calls": [], "agent_turns": 0, "fail": False}

    def gemini(key, config, system, user, timeout):
        state["calls"].append(system)
        if state["fail"]:
            from app.key_manager import ProviderError

            raise ProviderError("server", "down")
        if "role-playing a CUSTOMER" in system:
            out = {"reply": "السعر غالي عندكم", "end": False}
        elif "sales-call coach" in system:
            out = {
                "score": 72,
                "scores": {
                    "opening": 8,
                    "discovery": 6,
                    "objection_handling": 7,
                    "closing": 6,
                    "compliance": 9,
                    "tone": 8,
                },
                "summary": "بداية جيدة.",
                "strengths": ["عرّف بنفسه"],
                "improvements": ["اسأل عن الاحتياج قبل السعر"],
            }
        elif "You coach an AI phone sales agent" in system:
            out = {
                "summary": "أغلب الرفض بسبب السعر.",
                "lost_reasons": [{"reason": "السعر", "count": 3, "example": "غالي"}],
                "suggestions": [
                    {
                        "kind": "objection",
                        "objection": "غالي",
                        "answer": "عندنا باقة أصغر تبدأ بسعر أقل",
                        "reason": "3 رفض",
                    },
                    {"kind": "instruction", "text": "اسأل عن الاحتياج قبل ذكر السعر", "reason": "تحسين"},
                ],
            }
        elif "SHADOW MODE" in system:
            out = {"suggestion": "أفهمك، خلني أوضح لك الباقة المناسبة."}
        elif "prepare a sales caller" in system:
            out = {
                "summary": "مختبر أسنان رقمي في الرياض.",
                "category": "dental lab",
                "size_hint": "medium",
                "hooks": ["تسليم 48 ساعة"],
            }
        else:  # the agent itself (sparring auto)
            state["agent_turns"] += 1
            out = {"reply": f"رد الوكيل {state['agent_turns']}", "end": state["agent_turns"] >= 3}
        return CallResult(value=json.dumps(out, ensure_ascii=False), units=50, unit_type="tokens")

    monkeypatch.setitem(providers.LLM_CALLERS, "gemini", gemini)
    return state
