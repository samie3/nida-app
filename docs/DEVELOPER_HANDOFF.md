# Developer handoff — Nida

_Last updated: 2026-12-25 (Riyadh time). Written so any developer (human or AI) can pick the project up with no other context.
No keys, passwords or tokens are in this file or anywhere in git — keep it that way._

## 1. What Nida is
Nida ("working name") is a multi-company, Arabic-first AI sales and service team. A business signs up, describes itself, and
gets an AI that calls and answers phone calls through the business's own SIM cards (EC25 modem + Asterisk "SIM Box"),
follows up by SMS / WhatsApp / email / social DMs, keeps a built-in CRM (leads, deals, calls, recordings, notes, memory),
books meetings into Google Calendar, and hands over to a human. Everything (services, prices, scripts, voices, keys,
features) is configured from the dashboard, not code. Product rules: `docs/MASTER_SPEC.md`. Saudi rules (CST, PDPL):
`docs/COMPLIANCE.md`. Decisions and why: `docs/DECISIONS.md`.

## 2. Architecture
| Part | Path | Tech | Role |
|---|---|---|---|
| Web | `apps/web` | Next.js (App Router), TypeScript, Tailwind, `[locale]` = `ar` / `en` | Dashboard, sign-up, every screen |
| API | `services/api` | FastAPI, SQLAlchemy 2, Alembic, Postgres 16 (+pgvector), Redis | All data, auth, billing, add-ons, provider key rotation |
| Jobs | `services/jobs` | Python worker | Dialer ticks, follow-ups, reminders, backups, Google sync, watchdogs |
| Voice worker | `services/voice-worker` | Python, AudioSocket/ARI | Live call audio ↔ speech/LLM providers, fallbacks, recording |
| SIM Box | `services/simbox` | Python + Asterisk (chan_quectel) | EC25 modem lines, SMS gateway, line reporter |
| WhatsApp bridge | `services/wa-bridge` | Node | WhatsApp Web session (QR) |

Detail: `docs/ARCHITECTURE.md`. Data model lives in `services/api/app/models*` and `services/api/alembic/versions`.
Alembic must have **one head**; today it is `soc_c22_0001`.

## 3. Run locally
- Linux/macOS: `cp .env.example .env` (or `scripts/gen-env.sh`), then `docker compose up --build -d`, open http://localhost:3000.
  Compose services: db, redis, api, jobs, voice-worker, web, online-backup, simbox, wa-bridge.
- Windows: `scripts/install-nida.ps1` (one-time setup, generates `.env` via `gen-env.ps1`), then `scripts/start-nida.cmd`.
  Plain steps: `docs/RUN_ON_WINDOWS.md`. Scripts are ASCII-only for Windows PowerShell 5.1.
- Without Docker (dev): API `cd services/api && pip install -r requirements-dev.txt && alembic upgrade head && uvicorn app.main:app`;
  web `cd apps/web && npm ci && npm run dev`. Needs Postgres + Redis running.
- SIM Box hardware: `docs/SIMBOX_SETUP.md`. Remote access: `docs/TAILSCALE_SETUP.md`. Google: `docs/GOOGLE_SETUP.md`.

## 4. Settings (`.env.example`)
Every setting is listed in `.env.example` with a comment; the "Advanced (optional)" block shows defaults. Groups: app
(`APP_ENV`, `APP_URL`, `SECRET_KEY`, `ENCRYPTION_KEY`, `CORS_ORIGINS`…), database/redis (`DATABASE_URL`, `REDIS_URL`,
`RUN_MIGRATIONS`), voice (`VOICE_*`, `CALL_TRANSPORT`, `AUDIOSOCKET_*`, `RECORD_CALLS`), SIM Box (`SIMBOX_*`, `QUECTEL_*`),
Google (`GOOGLE_*`), social (`META_*`, `X_*`, `TIKTOK_*`), mail (`MAILER`, `SMTP_*`), billing (`BILLING_PROVIDER`, `VAT_PERCENT`,
payment-provider secrets), sync/backup (`SYNC_*`, `ONLINE_*`, `BACKUP_KEEP_DAYS`). AI provider keys are **not** env vars:
they are entered per company in the dashboard and stored encrypted.

## 5. Tests and gates (all must be green before a push)
```
cd services/api && ruff check . && ruff format --check . && pytest
cd services/jobs && pytest;  cd services/voice-worker && pytest;  cd services/simbox && pytest
cd apps/web && npm run lint && npm run typecheck && npm test && npm run build
cd services/api && alembic heads   # exactly one: soc_c22_0001
```
Tests use no network and no audio device. `scripts/smoke.sh` is the Docker smoke test (compose up + health checks).

## 6. Deploy
- Render free plan, no card, from the **public mirror** `samie3/nida-app` (the private source repo is `samie3/nida`).
  Blueprint: `render.yaml` (one container: web + API + jobs via `deploy/render/Dockerfile`; free Postgres + Key Value).
  `autoDeploy: true` — a push to the mirror redeploys in ~1 minute. Health: `https://nida-8yqc.onrender.com/ar/health`.
- Free limits: the service sleeps after 15 idle minutes (~1 minute to wake); **the free database expires 2027-01-18** and
  has **no backups** — export or move it before then. Voice worker and SIM Box run on the owner's PC, not Render.
- Detail: `docs/DEPLOY.md`, `docs/OPERATIONS.md`.

## 7. Conventions
- Each screen is **pure Arabic or pure English** (never mixed). Arabic is everyday Saudi Arabic, not formal.
- Teal visual identity; follow existing components (`apps/web/src/components`).
- Only approved voices in the voice list.
- **No force push. No secrets in git** (keys go in the dashboard or `.env`, which is git-ignored).
- No feature or route removed without the owner's yes. Never dial real numbers in tests.
- Each batch of work: update `HANDOVER.md` (read-first block on top), `docs/MASTER_CHECKLIST.md`, and release notes.
- AI coders: read `AGENTS.md` first.

## 8. Done so far (short)
All product phases in `docs/ROADMAP.md` are coded: CRM, campaigns, dialer, voice worker with provider fallbacks, SIM Box,
SMS/WhatsApp/email follow-ups, Google Calendar, automations, Smart tools (best time, reactivation, A/B, personal touch,
practice, coaching, cost & speed), Voice Studio, billing (fake provider), multi-company add-on settings, social DMs,
magic fill, online/home sync and backups, Windows installer. December 2026 audits: form-by-form validation ar/en desktop
and mobile, error paths in jobs/voice/SIM Box, auth probe of 325 paths, alembic up/down, compact UX pass. 24 Dec upgrade
(pull request #4, main `d57e125`): full redesign on teal design tokens (light + dark, `apps/web/src/app/globals.css`),
labelled sidebar, one table style, ⌘K / Ctrl+K app-wide search, every date/time in the company's time zone (Asia/Riyadh
fallback), lighter pages, literal search + Arabic digits, proxy IP spoof fix. Last reported: API 669 passed / 1 skipped,
web 72 tests, build green.

## 9. Remaining work (priority order)
1. **Docker smoke rerun** — the last rerun failed only because the build sandbox ran out of disk; all 4 images had built
   earlier. Run `scripts/smoke.sh` (or the Windows installer) on a real machine.
2. **Quote PDF** — done 2026-12-25: Arabic prints (embedded DejaVu Sans in `services/api/app/fonts/`, `arabic-reshaper`,
   simple right-to-left ordering `customer_care.visual_line`, `reportlab`), and the whole quote is pure Arabic when the
   client wrote in Arabic, else pure English (`generate_quotation_pdf(..., lang="auto"|"ar"|"en")`). Test
   `tests/test_quote_pdf_arabic.py`. Company setting `quote_language` (auto | ar | en) now picks the quote language
   (auto = guess from the client's text). Web control: Settings > Advanced > Company, "Quote language" segmented
   control (تلقائي / عربي / إنجليزي on /ar, Automatic / Arabic / English on /en), saves via
   `POST /api/v1/customer-care/settings` with a toast, admins only (`src/lib/quote-language.ts`,
   `tests/quote-language.test.ts`). Left: no full Unicode bidi (mixed lines are ordered by simple runs); the other
   customer-care settings still have no web screen (API-only).
3. **Design polish** — the 24 Dec redesign moved to teal tokens; remaining is a screen-by-screen check against the owner
   UX brief (consistent accents, spacing, empty states, overflow, mixed-language text, tooltips, rounded toggles, duplicate actions)
   in ar/en at 1440 and 390 px with Playwright. First pass done 2026-12-25 on Home, Leads, Calls, Smart tools,
   Connections, Settings (incl. Advanced > Company quote language): no page overflow, no buttons wrapping mid-word, no
   duplicate actions found. Fixed: tooltips (`data-tip`) on the icon-only setup-banner close, mobile search and
   readiness-card hide buttons; readiness card count now uses locale digits (١ / ٣ on /ar); its hide label said
   "setup bar" → "Hide this card". Left: some Arabic strings still carry Latin digits inside the text (Calls >
   call-intelligence cards "12 ثانية", "30 ث"); brand names stay Latin on /ar by design (Google Gemini, Cloud API, SMTP);
   inner pages (deals, campaigns, inbox, social, studios, automations) not checked in this pass. (Earlier 2026-12-25:
   offline page, browser bar colour and manifest moved to the teal tokens; no off-brand Tailwind colours left in `src`.)
4. **X DMs** are a manual poll (no push) — add a schedule or webhook when keys exist.
5. **Instagram DMs** need Meta app review before they work for real.
6. **Per-company add-on settings copy** — review wording on each add-on screen.
7. **Nothing has been tested on real keys**, a real EC25 modem/SIM, or a real WhatsApp session. First real run will find issues.

## 10. Blocked on the owner
AI provider keys · EC25 modem + SIM · WhatsApp QR scan · Meta and X developer keys · Google OAuth client ·
payment provider account · CR / CST legal registration · final product name · support email · GitHub Actions billing
(CI is not running; run the gates by hand).
