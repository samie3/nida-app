# AGENTS.md — Rules for any AI working on this repo

The owner is **non-technical** and builds by vibe coding. You are the engineer. Act like a careful senior engineer shipping a product that real paying businesses will depend on.

## Before you start
1. Read `HANDOVER.md` (current state + next step) and `docs/MASTER_SPEC.md`.
2. Work only on the step named in `HANDOVER.md` unless the owner says otherwise.
3. If something in the spec is unclear, choose the simplest reliable option, write the decision in `docs/DECISIONS.md`, and continue.

## Non-negotiable rules
1. **Multi-tenant always.** Every table has `org_id`. Every query is filtered by `org_id`. No hard-coded business, sector, product, price, script, voice or API key anywhere in code.
2. **Everything configurable.** Providers, keys, voices, prompts, schedules, features, limits and sectors live in the database and are edited in the dashboard. Feature flags per org.
3. **No heavy dependencies when a small module does it.** Example: API key rotation is our own `key_manager` module, not LiteLLM.
4. **Licenses:** only MIT, Apache-2.0, BSD or similar permissive libraries inside the product. Do **not** embed n8n (Sustainable Use License), Twenty or EspoCRM (AGPL) or other licenses that block selling as SaaS. Asterisk (GPL) runs as a separate service, which is fine.
5. **Fallbacks everywhere.** Every external provider (LLM, voice, STT, TTS, WhatsApp, email, SMS) goes through an adapter interface with ordered fallbacks, timeouts, retries and a health status.
6. **Tests before "done".** Each feature ships with automated tests. CI must pass. Never mark a step done in `HANDOVER.md` if tests fail.
7. **Never break what works.** Small commits, one feature per branch, then a pull request into `main`. `main` must always run.
8. **Secrets:** never commit keys. Use `.env` locally and encrypted storage in the database (per org). `.env.example` documents every variable.
9. **Arabic first:** all UI text through i18n (ar + en), RTL layout correct, Arabic numerals/dates/Hijri handled.
10. **Plain-language reports.** After each session, tell the owner in simple words what changed, how to test it, and what is next.

## End of every session (mandatory)
- Update `HANDOVER.md`: what was done, what is next, known issues.
- Add any decisions to `docs/DECISIONS.md`.
- Commit and push.
