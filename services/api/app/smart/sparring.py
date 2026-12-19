"""10.1: sparring. The AI plays a customer persona; it practises with an AI agent (auto) or a human (human).

* auto: agent (its compiled prompt) and customer persona talk for up to `MAX_TURNS` turns, then a
  judge scores the agent. Nightly sparring runs one auto session per active agent.
* human: a sales rep types (or the browser transcribes) replies; the AI customer answers; "Finish"
  gives the rep a score and coaching tips.
Every model call goes through the org's LLM chain (`complete_json`), so keys rotate and fall back.
"""

import json
import random
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.ai.providers import complete_json
from app.models import Agent, Org, SparringSession
from app.services import agent_prompt

MAX_TURNS = 8

PERSONAS: dict[str, dict] = {
    "busy_manager": {
        "difficulty": 2,
        "ar": {"name": "مدير مشغول", "brief": "مدير شركة مستعجل جداً، يقاطع، يريد الخلاصة في جملة."},
        "en": {
            "name": "Busy manager",
            "brief": "A rushed company manager who interrupts and wants the point in one line.",
        },
    },
    "price_shopper": {
        "difficulty": 2,
        "ar": {"name": "يقارن الأسعار", "brief": "عميل يقول إن المنافس أرخص ويضغط على السعر في كل جملة."},
        "en": {
            "name": "Price shopper",
            "brief": "Says a competitor is cheaper and pushes on price every turn.",
        },
    },
    "skeptic": {
        "difficulty": 3,
        "ar": {
            "name": "متشكك",
            "brief": "لا يثق بالمكالمات التسويقية، يسأل كيف حصلتم على رقمه وهل هذا روبوت.",
        },
        "en": {
            "name": "Skeptic",
            "brief": "Distrusts sales calls, asks how you got the number and whether you are a robot.",
        },
    },
    "angry_customer": {
        "difficulty": 3,
        "ar": {"name": "عميل غاضب", "brief": "عميل سابق انزعج من تجربة سيئة، صوته عالٍ ويريد حلاً قبل أي عرض."},
        "en": {
            "name": "Angry customer",
            "brief": "A former client upset about a bad experience who wants a fix before any offer.",
        },
    },
    "not_decision_maker": {
        "difficulty": 1,
        "ar": {"name": "ليس صاحب القرار", "brief": "موظف لطيف لكنه ليس صاحب القرار، يقول كلم المدير."},
        "en": {
            "name": "Not the decision maker",
            "brief": "A friendly employee who can't decide and says to call the boss.",
        },
    },
    "friendly_vague": {
        "difficulty": 1,
        "ar": {"name": "ودود لكن متردد", "brief": "ودود ومهتم قليلاً لكنه لا يلتزم بموعد ويقول خلني أفكر."},
        "en": {
            "name": "Friendly but vague",
            "brief": "Friendly, mildly interested, but won't commit and says 'let me think'.",
        },
    },
}

CUSTOMER_SYSTEM = """You are role-playing a CUSTOMER on a phone call with a sales agent, for training.
Persona: {brief}
Stay in character. Reply in {lang} (Saudi everyday Arabic if Arabic), one or two short spoken sentences.
Be realistic: raise this persona's objections; only agree if the agent truly earns it.
Return JSON: {{"reply": "...", "end": true|false}} (end=true when you hang up or the call is clearly over)."""

AGENT_JSON = '\n\nReturn JSON only: {"reply": "what you say next", "end": true|false}.'

JUDGE_SYSTEM = """You are a strict, fair sales-call coach in Saudi Arabia.
Score the {who} in this practice call against a "{persona}" customer. Return JSON:
{{"score": 0-100, "scores": {{"opening": 0-10, "discovery": 0-10, "objection_handling": 0-10,
"closing": 0-10, "compliance": 0-10, "tone": 0-10}},
"summary": "2 sentences", "strengths": ["..."], "improvements": ["concrete, actionable"]}}
compliance = said company + reason, honest about being AI if asked, respected a 'no'. Write in {lang}."""


def persona_for(key: str, lang: str) -> dict:
    p = PERSONAS.get(key) or PERSONAS["busy_manager"]
    loc = p.get(lang) or p["en"]
    return {"key": key if key in PERSONAS else "busy_manager", "difficulty": p["difficulty"], **loc}


def personas(lang: str) -> list[dict]:
    return [persona_for(k, lang) for k in PERSONAS]


def _lang_name(lang: str) -> str:
    return "Arabic" if lang == "ar" else "English"


def _history_text(transcript: list[dict]) -> str:
    return "\n".join(f"{t['role'].upper()}: {t['text']}" for t in transcript[-20:])


def customer_turn(db: Session, s: SparringSession) -> dict:
    system = CUSTOMER_SYSTEM.format(brief=s.persona.get("brief", ""), lang=_lang_name(s.language))
    user = "Conversation so far:\n" + (_history_text(s.transcript) or "(the agent has not spoken yet)")
    out = complete_json(db, system, user + "\nYour next line as the customer:", operation="sparring")
    reply = str(out.get("reply", "")).strip()[:600]
    return {"reply": reply, "end": bool(out.get("end"))}


def agent_turn(db: Session, org: Org, agent: Agent, s: SparringSession) -> dict:
    compiled = agent_prompt.compile_agent(db, org, agent)
    system = compiled["system_prompt"] + AGENT_JSON
    user = "Conversation so far:\n" + (_history_text(s.transcript) or "(the customer just answered: ألو؟)")
    out = complete_json(db, system, user + "\nYour next line as the agent:", operation="sparring")
    reply = agent_prompt.split_end_token(str(out.get("reply", "")))[0][:600]
    return {"reply": reply, "end": bool(out.get("end"))}


def judge(db: Session, s: SparringSession) -> None:
    who = "AI agent" if s.mode == "auto" else "human sales rep"
    system = JUDGE_SYSTEM.format(who=who, persona=s.persona.get("name", ""), lang=_lang_name(s.language))
    out = complete_json(db, system, _history_text(s.transcript), operation="sparring_judge")
    score = max(0, min(100, int(out.get("score") or 0)))
    s.score = score
    s.scores = {
        k: max(0, min(10, int((out.get("scores") or {}).get(k) or 0)))
        for k in ("opening", "discovery", "objection_handling", "closing", "compliance", "tone")
    }
    s.feedback = {
        "summary": str(out.get("summary", ""))[:600],
        "strengths": [str(x)[:300] for x in (out.get("strengths") or [])][:5],
        "improvements": [str(x)[:300] for x in (out.get("improvements") or [])][:5],
    }
    s.status = "scored"


def new_session(
    db: Session,
    *,
    mode: str,
    persona_key: str,
    language: str,
    agent: Agent | None,
    user_id: uuid.UUID | None,
    source: str = "user",
) -> SparringSession:
    s = SparringSession(
        mode=mode,
        agent_id=agent.id if agent else None,
        agent_version=agent.version if agent else None,
        persona_key=persona_key,
        persona=persona_for(persona_key, language),
        language=language,
        transcript=[],
        created_by=user_id,
        source=source,
    )
    db.add(s)
    db.flush()
    return s


def run_auto(db: Session, org: Org, agent: Agent, s: SparringSession) -> SparringSession:
    """Agent vs AI customer, then the judge. The agent waits for the customer's 'ألو' like a real call."""
    try:
        transcript = [{"role": "customer", "text": "ألو؟" if s.language == "ar" else "Hello?"}]
        s.transcript = transcript
        for _ in range(MAX_TURNS):
            a = agent_turn(db, org, agent, s)
            if a["reply"]:
                transcript = transcript + [{"role": "agent", "text": a["reply"]}]
                s.transcript = transcript
            if a["end"]:
                break
            c = customer_turn(db, s)
            if c["reply"]:
                transcript = transcript + [{"role": "customer", "text": c["reply"]}]
                s.transcript = transcript
            if c["end"]:
                break
        judge(db, s)
    except Exception as exc:  # noqa: BLE001 - no AI key / provider down: keep the transcript, mark failed
        s.status, s.error = "failed", f"{type(exc).__name__}: {str(exc)[:200]}"
    return s


def human_start(db: Session, s: SparringSession) -> SparringSession:
    """The AI customer picks up the phone; the human speaks next."""
    s.transcript = [{"role": "customer", "text": "ألو؟" if s.language == "ar" else "Hello?"}]
    return s


def human_say(db: Session, s: SparringSession, text: str) -> dict:
    s.transcript = list(s.transcript or []) + [{"role": "agent", "text": text.strip()[:1000]}]
    c = customer_turn(db, s)
    if c["reply"]:
        s.transcript = list(s.transcript) + [{"role": "customer", "text": c["reply"]}]
    return c


def nightly(db: Session, org: Org, now: datetime) -> int:
    """One auto session per active agent with a random persona (owner switch: nightly_sparring)."""
    from sqlalchemy import select

    count = 0
    for agent in db.execute(select(Agent).where(Agent.is_active.is_(True)).limit(10)).scalars():
        key = random.choice(list(PERSONAS))  # noqa: S311 - not security related
        lang = (agent.languages or ["ar"])[0]
        s = new_session(
            db, mode="auto", persona_key=key, language=lang, agent=agent, user_id=None, source="nightly"
        )
        run_auto(db, org, agent, s)
        count += 1
    return count


def to_json(s: SparringSession) -> dict:
    return {
        "id": str(s.id),
        "mode": s.mode,
        "agent_id": str(s.agent_id) if s.agent_id else None,
        "agent_version": s.agent_version,
        "persona": s.persona,
        "language": s.language,
        "status": s.status,
        "transcript": s.transcript or [],
        "score": s.score,
        "scores": s.scores or {},
        "feedback": s.feedback or {},
        "error": s.error,
        "source": s.source,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False)
