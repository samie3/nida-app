# Copy-paste prompts for the owner

How to use: open the repo in **Claude Code** or **Cursor**. Paste one prompt. Wait until it says done and tests pass. Test it yourself as described. Then go to the next prompt. If something breaks, paste: _"Something is broken: [what you saw]. Read AGENTS.md and HANDOVER.md, find the cause, fix it with a test, and explain simply."_

> **Status (2026-12-10):** Prompts 1–5 are **done** (Phase 1, steps 1.1–1.5 are on `main`). Phase 1 is complete; continue with the Phase 2 prompts.
> Before Prompt 5, run Nida once on your PC with `docs/RUN_ON_WINDOWS.md` and check http://localhost:3000/ar/health is all green.

---
**Prompt 1 (Step 1.1) — done**
> Read AGENTS.md, HANDOVER.md, docs/MASTER_SPEC.md and docs/ARCHITECTURE.md. Do Phase 1 Step 1.1 from docs/ROADMAP.md: create the monorepo skeleton (apps/web Next.js+TS+Tailwind+shadcn/ui with next-intl AR/EN RTL, services/api FastAPI, services/voice-worker, services/jobs, PostgreSQL+pgvector, Redis, docker-compose, GitHub Actions CI with lint+tests). It must start on Windows with Docker Desktop using one command. Add a health page. Write tests. Update HANDOVER.md. Then tell me in simple words how to run and check it.

**Prompt 2 (Step 1.2) — done**
> Continue with Phase 1 Step 1.2: multi-tenant auth (orgs, users, roles Owner/Admin/Agent/Viewer), org_id on every table, Apple-clean + Windows-11-style design system, dark/light, Arabic RTL. Prove with a test that org A can never read org B's data. Update HANDOVER.md and explain simply.

**Prompt 3 (Step 1.3) — done**
> Continue with Phase 1 Step 1.3: Business Workspace (profile, services/products with prices, instructions, knowledge uploads with pgvector search, team) and Import (Excel/CSV/paste/Google Sheets later) with smart column matching, duplicate merge and consent column. Tests. Update HANDOVER.md.

**Prompt 4 (Step 1.4) — done**
> Continue with Phase 1 Step 1.4: Integrations & Keys screen and our own small key_manager (no LiteLLM): many encrypted keys per provider, automatic rotation on 429/5xx/timeout, provider fallback order, health lights, usage/cost meter. Adapters for Gemini, Groq, OpenRouter, OpenAI, ElevenLabs, Cartesia, SILMA, Fish, MiniMax, Azure. Tests with fake providers. Update HANDOVER.md.

**Prompt 5 (Step 1.5) — done**
> Read AGENTS.md, HANDOVER.md and docs/DEVELOPMENT.md. Continue with Phase 1 Step 1.5: Agent Studio and Voice Studio, plus a "Talk to it" browser test using Pipecat in services/voice-worker (Gemini Live primary, pipeline fallback). All provider calls must go through the existing key_manager (services/api/app/key_manager) so keys rotate and fall back. Use the Business Workspace data (profile, services, instructions, knowledge) in the agent prompt, and add embeddings + search for knowledge_chunks. Behaviors: wait for caller to speak first, barge-in, natural fillers, polite close, dialect mirror switch (feature flag `dialect_mirror`, default OFF), AI disclosure (flag `ai_disclosure`, default ON). Voice preview, voice cloning upload, MP3 background/hold sounds. Keep the same UI quality (Arabic RTL, empty states, skeletons). Tests. Update HANDOVER.md.

_Prompts for Phase 2+ will be added to this file as we go._
