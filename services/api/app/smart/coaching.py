"""10.2: weekly self-coaching. Why deals were lost, and prompt fixes the owner can accept.

The report never changes an agent by itself. Accepting a suggestion applies it to the agent and saves a
new agent version (note "coaching"), so it can be compared, A/B tested, or restored like any other edit.
Without an AI key the report still has the numbers and keyword-based objection counts ("basic").
"""

import json
import re
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Agent, AgentVersion, Call, CoachingReport, Org
from app.services import agent_prompt

LOST = ("not_interested", "opt_out")
WON = ("meeting", "interested")

# Keyword groups for the basic (no-AI) report. Arabic + English.
OBJECTION_CUES = {
    "price": ("غالي", "السعر", "الأسعار", "أرخص", "ارخص", "expensive", "price", "cheaper"),
    "busy": ("مشغول", "مو وقته", "بعدين", "busy", "later", "not now"),
    "not_needed": ("ما احتاج", "ما نحتاج", "مو محتاج", "don't need", "not interested", "ما يهمني"),
    "send_info": ("ارسل", "أرسل", "واتساب", "ايميل", "send", "email", "whatsapp"),
    "trust": ("روبوت", "مين معي", "من وين", "رقمي", "robot", "who is this", "how did you get"),
    "competitor": ("عندنا شركة", "متعاقدين", "مزود", "already have", "another company", "competitor"),
}

COACH_SYSTEM = """You coach an AI phone sales agent for a Saudi business. You get last week's numbers and the
customer side of lost calls. Return JSON:
{{"summary": "3 short sentences in plain words for a non-technical owner",
 "lost_reasons": [{{"reason": "...", "count": n, "example": "short quote"}}],
 "suggestions": [{{"kind": "objection", "objection": "what customers say",
                  "answer": "what the agent should say", "reason": "why"}},
                 {{"kind": "instruction", "text": "one new instruction line for the agent",
                  "reason": "why"}}]}}
Max 5 suggestions, each specific and safe (no false claims, no pressure, respect 'no'). Write in {lang}."""


def _customer_lines(call: Call) -> str:
    return " ".join(
        str(t.get("text", "")) for t in (call.transcript or []) if t.get("role") in ("customer", "user")
    )[:800]


def basic_reasons(calls: list[Call]) -> list[dict]:
    counts: dict[str, list] = {}
    for c in calls:
        text = _customer_lines(c).lower()
        for key, words in OBJECTION_CUES.items():
            if any(w.lower() in text for w in words):
                counts.setdefault(key, []).append(text[:160])
    return [
        {"reason": k, "count": len(v), "example": v[0]}
        for k, v in sorted(counts.items(), key=lambda kv: len(kv[1]), reverse=True)
    ]


def build(
    db: Session, org: Org, now: datetime, agent_id: uuid.UUID | None = None, source: str = "weekly"
) -> CoachingReport:
    start = now - timedelta(days=7)
    q = select(Call).where(
        Call.created_at >= start,
        Call.created_at < now,
        Call.status.in_(("completed", "no_answer", "busy", "voicemail", "failed")),
    )
    if agent_id:
        q = q.where(Call.agent_id == agent_id)
    calls = list(db.execute(q).scalars())
    reached = [c for c in calls if c.answered_at is not None]
    outcomes: dict[str, int] = {}
    for c in reached:
        outcomes[c.outcome or "unknown"] = outcomes.get(c.outcome or "unknown", 0) + 1
    lost = [c for c in reached if c.outcome in LOST]
    stats = {
        "calls": len(calls),
        "reached": len(reached),
        "won": sum(outcomes.get(k, 0) for k in WON),
        "lost": len(lost),
        "outcomes": outcomes,
        "answer_rate": round(len(reached) / len(calls), 4) if calls else None,
    }
    report = CoachingReport(
        agent_id=agent_id, period_start=start, period_end=now, stats=stats, source=source, suggestions=[]
    )
    db.add(report)
    report.lost_reasons = basic_reasons(lost)
    report.mode = "basic"
    if lost:
        try:
            from app.ai.providers import complete_json

            lang = "Arabic" if (org.locale or "ar") == "ar" else "English"
            payload = {
                "numbers": stats,
                "lost_calls": [
                    {"outcome": c.outcome, "customer": _customer_lines(c), "summary": (c.summary or "")[:300]}
                    for c in lost[:15]
                ],
            }
            out = complete_json(
                db,
                COACH_SYSTEM.format(lang=lang),
                json.dumps(payload, ensure_ascii=False)[:12000],
                operation="coaching",
            )
            report.summary = str(out.get("summary", ""))[:1200]
            reasons = [
                {
                    "reason": str(r.get("reason", ""))[:200],
                    "count": int(r.get("count") or 0),
                    "example": str(r.get("example", ""))[:200],
                }
                for r in (out.get("lost_reasons") or [])
                if isinstance(r, dict)
            ]
            if reasons:
                report.lost_reasons = reasons[:8]
            report.suggestions = _clean_suggestions(out.get("suggestions") or [])
            report.mode = "ai"
        except Exception:  # noqa: BLE001 - no AI: the basic report is still useful
            report.suggestions = []
    db.flush()
    return report


def _clean_suggestions(raw: list) -> list[dict]:
    out = []
    for s in raw[:5]:
        if not isinstance(s, dict):
            continue
        kind = "objection" if s.get("kind") == "objection" else "instruction"
        item = {
            "id": uuid.uuid4().hex[:12],
            "kind": kind,
            "objection": str(s.get("objection", ""))[:300],
            "answer": str(s.get("answer", ""))[:600],
            "text": str(s.get("text", ""))[:600],
            "reason": str(s.get("reason", ""))[:300],
            "status": "pending",
            "applied_version": None,
        }
        if (kind == "objection" and item["objection"] and item["answer"]) or (
            kind == "instruction" and item["text"]
        ):
            out.append(item)
    return out


class SuggestionError(Exception):
    pass


def accept(db: Session, report: CoachingReport, suggestion_id: str, agent: Agent, user_id) -> dict:
    """Apply one suggestion to the agent as a new version. Returns the updated suggestion."""
    items = [dict(x) for x in report.suggestions or []]
    item = next((x for x in items if x.get("id") == suggestion_id), None)
    if item is None:
        raise SuggestionError("not_found")
    if item["status"] != "pending":
        raise SuggestionError("already_decided")
    if item["kind"] == "objection":
        objections = list(agent.objections or [])
        objections.append({"objection": item["objection"], "answer": item["answer"]})
        agent.objections = objections[:50]
    else:
        line = item["text"].strip()
        current = (agent.instructions or "").rstrip()
        if not re.search(re.escape(line), current):
            agent.instructions = (current + "\n- " + line).strip()
    agent.version += 1
    db.add(
        AgentVersion(
            agent_id=agent.id,
            version=agent.version,
            snapshot=agent_prompt.snapshot(agent),
            note=f"coaching: {item['kind']}"[:200],
            created_by=user_id,
        )
    )
    item["status"], item["applied_version"] = "accepted", agent.version
    report.suggestions = items
    return item


def dismiss(report: CoachingReport, suggestion_id: str) -> dict:
    items = [dict(x) for x in report.suggestions or []]
    item = next((x for x in items if x.get("id") == suggestion_id), None)
    if item is None:
        raise SuggestionError("not_found")
    if item["status"] != "pending":
        raise SuggestionError("already_decided")
    item["status"] = "dismissed"
    report.suggestions = items
    return item


def to_json(r: CoachingReport) -> dict:
    return {
        "id": str(r.id),
        "agent_id": str(r.agent_id) if r.agent_id else None,
        "period_start": r.period_start.isoformat(),
        "period_end": r.period_end.isoformat(),
        "status": r.status,
        "mode": r.mode,
        "stats": r.stats or {},
        "lost_reasons": r.lost_reasons or [],
        "suggestions": r.suggestions or [],
        "summary": r.summary,
        "source": r.source,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }
