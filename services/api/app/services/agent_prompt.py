"""Turn an agent + the org's Business Workspace into what the AI actually runs with.

Used by the text "Talk to it" chat (API) and handed to the voice worker when a voice test starts,
so both behave the same. Nothing here is business-specific: it only arranges the org's own data.
"""

import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Agent, BusinessProfile, FeatureFlag, Instruction, Org, ProductService

END_CALL_TOKEN = "[END_CALL]"  # noqa: S105 - the model writes this when the call should end; never spoken
MAX_PROMPT_CHARS = 14_000
LANG_NAMES = {"ar": "Arabic", "en": "English"}
VERSIONED_FIELDS = (
    "name",
    "role",
    "persona",
    "greeting",
    "goals",
    "instructions",
    "languages",
    "objections",
    "polite_close",
    "disclosure_line",
    "recording_line",
    "knowledge_doc_ids",
    "ai_disclosure",
    "recording_notice",
    "dialect_mirror",
    "wait_for_callee",
    "barge_in",
    "fillers",
    "filler_phrases",
    "silence_timeout_s",
    "max_silence_prompts",
    "voice",
    "sounds",
)


def snapshot(agent: Agent) -> dict:
    return {f: getattr(agent, f) for f in VERSIONED_FIELDS}


def org_flags(db: Session) -> dict[str, bool]:
    return {f.key: f.enabled for f in db.execute(select(FeatureFlag)).scalars()}


def effective_behaviour(agent: Agent, flags: dict[str, bool]) -> dict:
    """Agent switches, with company-wide compliance switches able to *enforce* disclosure/notice.

    * ai_disclosure / recording_notice: ON if the agent has it ON, or the company switch enforces it.
    * dialect_mirror: the agent's own switch (the company switch is only the default for new agents).
    """
    return {
        "ai_disclosure": bool(agent.ai_disclosure or flags.get("ai_disclosure", False)),
        "ai_disclosure_enforced": bool(flags.get("ai_disclosure", False)),
        "recording_notice": bool(agent.recording_notice or flags.get("recording_notice", False)),
        "recording_notice_enforced": bool(flags.get("recording_notice", False)),
        "dialect_mirror": bool(agent.dialect_mirror),
        "wait_for_callee": bool(agent.wait_for_callee),
        "barge_in": bool(agent.barge_in),
        "fillers": bool(agent.fillers),
        "filler_phrases": [str(p) for p in (agent.filler_phrases or []) if str(p).strip()][:20],
        "silence_timeout_s": max(3, min(int(agent.silence_timeout_s or 7), 30)),
        "max_silence_prompts": max(0, min(int(agent.max_silence_prompts or 0), 5)),
    }


_VAR = re.compile(r"\{(agent_name|business_name|contact_name)\}")


def render(text: str, values: dict[str, str]) -> str:
    """Fill {agent_name} / {business_name} / {contact_name}; anything else is left untouched."""
    out = _VAR.sub(lambda m: values.get(m.group(1), "") or "", text or "")
    return re.sub(r"\s{2,}", " ", out).replace(" ،", "،").strip()


def compile_greeting(agent: Agent, behaviour: dict, values: dict[str, str]) -> str:
    parts = [render(agent.greeting, values)]
    if behaviour["ai_disclosure"] and agent.disclosure_line.strip():
        parts.append(render(agent.disclosure_line, values))
    if behaviour["recording_notice"] and agent.recording_line.strip():
        parts.append(render(agent.recording_line, values))
    return " ".join(p for p in parts if p)


def _call_greeting(agent: Agent, behaviour: dict, values: dict[str, str], call: dict) -> str:
    """Phone greeting: hello + AI disclosure + who/why (outbound) + recording notice, per the flags."""
    flags = call.get("flags") or {}
    lang = ((agent.languages or ["ar"])[0] if agent.languages else "ar") or "ar"
    fixed = (call.get("statements") or {}).get(lang) or (call.get("statements") or {}).get("ar") or {}
    if flags.get("ai_disclosure"):
        behaviour["ai_disclosure"] = True
    recorded = bool(flags.get("recording_enabled", True))
    behaviour["recording_notice"] = recorded and bool(
        behaviour["recording_notice"] or flags.get("recording_notice")
    )
    parts = [render(agent.greeting, values)]
    if behaviour["ai_disclosure"]:
        parts.append(render(agent.disclosure_line, values) or fixed.get("ai_disclosure", ""))
    if call.get("direction") == "out" and flags.get("state_company_and_reason") and flags.get("call_reason"):
        parts.append(fixed.get("company_and_reason", ""))
    if behaviour["recording_notice"]:
        parts.append(render(agent.recording_line, values) or fixed.get("recording_notice", ""))
    return " ".join(p.strip() for p in parts if p and p.strip())


def _money(v) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v is not None else ""


def _workspace_text(db: Session) -> str:
    lines: list[str] = []
    profile = db.execute(select(BusinessProfile)).scalars().first()
    if profile:
        lines.append(f"Business name: {profile.name}")
        for label, value in (
            ("Sector", profile.sector),
            ("About", profile.description),
            ("Tone of voice", profile.tone),
            ("Website", profile.website),
            ("Phone", profile.phone),
        ):
            if value:
                lines.append(f"{label}: {value}")
        if profile.hours:
            hours = "; ".join(
                f"{day}: {'-'.join(v) if isinstance(v, list) else v}" for day, v in profile.hours.items() if v
            )
            if hours:
                lines.append(f"Opening hours: {hours}")
        if profile.locations:
            locs = [
                loc if isinstance(loc, str) else ", ".join(str(x) for x in loc.values() if x)
                for loc in profile.locations
            ]
            lines.append("Locations: " + " | ".join(x for x in locs if x))
    products = db.execute(
        select(ProductService)
        .where(ProductService.is_active.is_(True))
        .order_by(ProductService.name)
        .limit(40)
    ).scalars()
    plines = []
    for p in products:
        line = f"- {p.name}"
        if p.price_sar is not None:
            line += f" — {_money(p.price_sar)} SAR"
        if p.description:
            line += f": {p.description}"
        if p.offers:
            line += f" (Offer: {p.offers})"
        plines.append(line)
        for faq in (p.faqs or [])[:5]:
            if isinstance(faq, dict) and faq.get("q") and faq.get("a"):
                plines.append(f"    Q: {faq['q']} A: {faq['a']}")
    if plines:
        lines.append("Products and services (prices in Saudi riyals):\n" + "\n".join(plines))
    return "\n".join(lines)


def _instructions_text(db: Session) -> str:
    groups: dict[str, list[str]] = {}
    for ins in db.execute(
        select(Instruction).where(Instruction.is_active.is_(True)).order_by(Instruction.created_at)
    ).scalars():
        body = (ins.body or ins.title or "").strip()
        if body:
            groups.setdefault(ins.kind, []).append(body)
    titles = {
        "must_say": "Always say / always do",
        "must_not_say": "Never say / never do",
        "goal": "Company goals",
        "general": "General instructions",
    }
    out = []
    for kind, title in titles.items():
        if groups.get(kind):
            out.append(f"{title}:\n" + "\n".join(f"- {x}" for x in groups[kind]))
    return "\n".join(out)


def build_system_prompt(db: Session, org: Org, agent: Agent, behaviour: dict, greeting: str) -> str:
    langs = [lang for lang in (agent.languages or ["ar"]) if lang in LANG_NAMES] or ["ar"]
    first = LANG_NAMES[langs[0]]
    others = ", ".join(LANG_NAMES[x] for x in langs[1:])
    sections = [
        f"You are {agent.name}, a {agent.role or 'sales'} agent on the phone for the business below.",
        "You are on a live phone call. Speak like a friendly, professional Saudi call-centre agent.",
    ]
    if agent.persona.strip():
        sections.append(f"Your persona:\n{agent.persona.strip()}")
    ws = _workspace_text(db)
    if ws:
        sections.append(f"About the business:\n{ws}")
    if agent.goals.strip():
        sections.append(f"Your goals on this call:\n{agent.goals.strip()}")
    rules = _instructions_text(db)
    if rules:
        sections.append(rules)
    if agent.instructions.strip():
        sections.append(f"Agent instructions:\n{agent.instructions.strip()}")
    objections = [o for o in (agent.objections or []) if isinstance(o, dict) and o.get("objection")]
    if objections:
        sections.append(
            "Objection handling (adapt the wording, keep the meaning):\n"
            + "\n".join(
                f"- If they say: {o['objection']}\n  Answer: {o.get('answer', '')}" for o in objections
            )
        )
    language = f"Language: open in {first}."
    if others:
        language += f" If the caller speaks {others}, switch to it."
    if behaviour["dialect_mirror"]:
        language += " Mirror the caller's Arabic dialect naturally (Saudi, Gulf, Egyptian, Levantine...)."
    else:
        language += (
            " In Arabic, use clear, friendly 'white' Arabic close to Saudi everyday speech;"
            " do not imitate the caller's dialect."
        )
    sections.append(language)
    style = [
        "Call style:",
        "- Keep every reply short: one or two sentences, then let them talk. Ask one question at a time.",
        "- Sound human: warm, calm, with light natural expressions. No lists, no emojis, no markdown.",
        "- Write numbers and prices the way they are spoken. Never invent prices, dates or facts;"
        " if you don't know, say you will check and follow up.",
        "- Use the 'Relevant knowledge' notes when they are given.",
        f'- Your first reply in the conversation must start with this greeting: "{greeting}"',
    ]
    if behaviour["ai_disclosure"]:
        style.append("- You are an AI assistant. If asked, say so honestly. Never claim to be human.")
    style += [
        "- If they are not interested: make one gentle attempt, then thank them and end politely.",
        "- If they ask not to be called again: apologise, confirm they will not be called again, and end.",
        f'- To end the call, say your goodbye (for example: "{agent.polite_close.strip()}")'
        f" and then write {END_CALL_TOKEN} at the very end.",
    ]
    sections.append("\n".join(style))
    prompt = "\n\n".join(sections)
    return prompt[:MAX_PROMPT_CHARS]


def compile_agent(
    db: Session,
    org: Org,
    agent: Agent,
    contact_name: str = "",
    call: dict | None = None,
) -> dict:
    """Everything a conversation needs, ready to run.

    `call` (phone calls only) carries the call's compliance flags and fixed statements:
    {"flags": {...}, "statements": {"ar": {...}, "en": {...}}, "direction": "out"|"in", "notes": "..."}.
    On a phone call the company's rules win: the AI disclosure is said when the company enforces it,
    the recording notice only when the call is really recorded, and outbound calls state the company
    and the reason for the call (CST). The agent's own lines are used when written, else the
    standard statements.
    """
    profile = db.execute(select(BusinessProfile)).scalars().first()
    values = {
        "agent_name": agent.name,
        "business_name": (profile.name if profile and profile.name else org.name),
        "contact_name": contact_name,
    }
    behaviour = effective_behaviour(agent, org_flags(db))
    if call is None:
        greeting = compile_greeting(agent, behaviour, values)
    else:
        greeting = _call_greeting(agent, behaviour, values, call)
    system_prompt = build_system_prompt(db, org, agent, behaviour, greeting)
    if call and call.get("notes"):
        system_prompt = (system_prompt + "\n\n" + call["notes"])[:MAX_PROMPT_CHARS]
    return {
        "org_id": str(org.id),
        "agent_id": str(agent.id),
        "agent_name": agent.name,
        "version": agent.version,
        "languages": [x for x in (agent.languages or ["ar"]) if x in LANG_NAMES] or ["ar"],
        "greeting": greeting,
        "closing": render(agent.polite_close, values),
        "system_prompt": system_prompt,
        "behaviour": behaviour,
        "voice": dict(agent.voice or {}),
        "sounds": dict(agent.sounds or {}),
        "knowledge_doc_ids": [str(x) for x in (agent.knowledge_doc_ids or [])],
        "end_token": END_CALL_TOKEN,
    }


def knowledge_scope(agent: Agent) -> list[uuid.UUID] | None:
    ids = []
    for x in agent.knowledge_doc_ids or []:
        try:
            ids.append(uuid.UUID(str(x)))
        except ValueError:
            continue
    return ids or None


def knowledge_block(results: list[dict]) -> str:
    if not results:
        return ""
    return "Relevant knowledge:\n" + "\n".join(f"- ({r['title']}) {r['content'][:700]}" for r in results)


def split_end_token(text: str) -> tuple[str, bool]:
    end = END_CALL_TOKEN in text
    return text.replace(END_CALL_TOKEN, "").strip(), end
