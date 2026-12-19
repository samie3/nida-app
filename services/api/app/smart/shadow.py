"""10.3: shadow mode. While a human talks to a customer, the AI drafts what it would say next.

Suggestions are only logged (and shown on the call page); the AI never speaks in shadow mode.
Two ways in:
  * live: the voice worker (or live take-over screen) posts each customer line to
    `/internal/smart/calls/{id}/shadow` and gets a draft back,
  * review: after a human call, "Shadow review" drafts a reply for every customer line, next to what the
    human actually said, so the owner can compare and teach the agent from the best human calls.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.providers import complete_json
from app.models import Agent, Call, Org, ShadowSuggestion
from app.services import agent_prompt

MAX_REVIEW_TURNS = 12
SHADOW_NOTE = (
    "\n\nSHADOW MODE: a human colleague is on this call, not you. Draft the single best next line for"
    ' them in one or two sentences. Return JSON only: {"suggestion": "..."}'
)


def _system(db: Session, org: Org, call: Call) -> str:
    agent = db.get(Agent, call.agent_id) if call.agent_id else None
    if agent is None:
        agent = (
            db.execute(select(Agent).where(Agent.is_active.is_(True)).order_by(Agent.created_at))
            .scalars()
            .first()
        )
    if agent is None:
        return "You help a Saudi call-centre colleague answer customers politely and briefly." + SHADOW_NOTE
    return agent_prompt.compile_agent(db, org, agent)["system_prompt"] + SHADOW_NOTE


def draft(db: Session, org: Org, call: Call, history: list[dict], system: str | None = None) -> str:
    convo = "\n".join(f"{t.get('role', '').upper()}: {t.get('text', '')}" for t in history[-16:])
    out = complete_json(db, system or _system(db, org, call), convo + "\nNext line for our side:", "shadow")
    return str(out.get("suggestion", "")).strip()[:600]


def live(db: Session, org: Org, call: Call, customer_text: str, history: list[dict]) -> ShadowSuggestion:
    turn = (
        db.execute(
            select(ShadowSuggestion)
            .where(ShadowSuggestion.call_id == call.id)
            .order_by(ShadowSuggestion.turn_index.desc())
        )
        .scalars()
        .first()
    )
    hist = list(history or []) + [{"role": "customer", "text": customer_text}]
    row = ShadowSuggestion(
        call_id=call.id,
        turn_index=(turn.turn_index + 1) if turn else 0,
        customer_text=customer_text[:2000],
        suggestion=draft(db, org, call, hist),
        source="live",
    )
    db.add(row)
    return row


def review(db: Session, org: Org, call: Call) -> list[ShadowSuggestion]:
    """Draft a reply for each customer line of a finished call (replaces an earlier review)."""
    for old in db.execute(
        select(ShadowSuggestion).where(
            ShadowSuggestion.call_id == call.id, ShadowSuggestion.source == "review"
        )
    ).scalars():
        db.delete(old)
    transcript = [t for t in (call.transcript or []) if isinstance(t, dict)]
    system = _system(db, org, call)
    rows, idx = [], 0
    for i, t in enumerate(transcript):
        if t.get("role") not in ("customer", "user") or idx >= MAX_REVIEW_TURNS:
            continue
        nxt = transcript[i + 1] if i + 1 < len(transcript) else {}
        human = str(nxt.get("text", "")) if nxt.get("role") not in ("customer", "user") else ""
        row = ShadowSuggestion(
            call_id=call.id,
            turn_index=idx,
            customer_text=str(t.get("text", ""))[:2000],
            human_reply=human[:2000],
            suggestion=draft(db, org, call, transcript[: i + 1], system),
            source="review",
        )
        db.add(row)
        rows.append(row)
        idx += 1
    return rows


def to_json(r: ShadowSuggestion) -> dict:
    return {
        "id": str(r.id),
        "turn_index": r.turn_index,
        "customer_text": r.customer_text,
        "human_reply": r.human_reply,
        "suggestion": r.suggestion,
        "source": r.source,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }
