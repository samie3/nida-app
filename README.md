# Nida AI (working name) — Arabic-first AI Sales & Service Team

Nida AI is a multi-company software product. It gives any business (clinic, college, hospital, travel agency, real estate, e-commerce, restaurant, and others) an AI team that:

- **Calls and answers phone calls** in a natural human voice, Arabic first, then English, through the business's own SIM cards.
- **Follows up** by SMS, WhatsApp, email and voice notes, and later Instagram, TikTok, X and LinkedIn DMs.
- **Runs a built-in CRM**: leads, contacts, deals, call recordings, notes and memory for every contact.
- **Books meetings** into Google Calendar, and **transfers** to a human when needed.
- **Is configured without code**: services, products, prices, scripts, voices, API keys and features are all edited from the dashboard.

## Run it
Windows (Docker Desktop): follow **`docs/RUN_ON_WINDOWS.md`** — one command: `docker compose up --build -d`, then open http://localhost:3000.

## Who reads what
| You are | Read |
|---|---|
| Owner (non-technical) | This file, then `docs/ROADMAP.md` |
| Any AI coding agent (Claude Code, Cursor, Codex, Hark, etc.) | `AGENTS.md` first, then `HANDOVER.md`, then `docs/MASTER_SPEC.md` |
| A human developer | `docs/DEVELOPER_HANDOFF.md` first, then `docs/ARCHITECTURE.md`, `docs/MASTER_SPEC.md` |

## Files
- `docs/DEVELOPER_HANDOFF.md`: complete handoff for a new developer (run, test, deploy, remaining work).
- `AGENTS.md`: the rules every AI coder must follow.
- `HANDOVER.md`: where the project stands right now, and the exact next step. **Update it at the end of every work session.**
- `docs/MASTER_SPEC.md`: what the product does, screen by screen.
- `docs/ARCHITECTURE.md`: technology, services, fallbacks, data model.
- `docs/ROADMAP.md`: build phases with "done when" tests.
- `docs/COMPLIANCE.md`: Saudi rules (CST, PDPL) built into the product.
- `docs/VIBE_CODING_PROMPTS.md`: copy-paste prompts for the owner, one per step.
- `docs/RUN_ON_WINDOWS.md`: plain steps to run Nida on a Windows PC.
- `docs/DEVELOPMENT.md`: code layout, rules the code enforces, how to run tests.
- `.env.example`: settings template (never commit real keys).
