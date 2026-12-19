# Development guide (for engineers and AI coders)

## Layout
```
apps/web               Next.js 16 (App Router) + TypeScript + Tailwind 4 + next-intl (ar default, en) — dashboard
services/api           FastAPI + SQLAlchemy 2 + Alembic — auth, tenancy, CRM, workspace, import, key_manager
services/jobs          arq worker on Redis: heartbeat, dialer tick (10 s), after-call AI (30 s) via the API's /internal/*
services/voice-worker  FastAPI + Pipecat 1.18: "Talk to it" WebSocket, conversation engine, provider adapters (1.5) + phone bridge voice_worker/telephony (AudioSocket + ARI, fake line)
services/simbox        SIM Box (GPL, separate): Asterisk + chan_quectel + health reporter; compose profile "simbox"
docker-compose.yml     db (Postgres 16 + pgvector), redis, api, jobs, voice-worker, web
```

## Rules that the code enforces
- **Tenancy:** every tenant table inherits `OrgScoped` (`org_id NOT NULL`). Request sessions come from
  `deps.get_ctx`, which sets `session.info["org_id"]`; `app/tenancy.py` then adds `org_id = :org` to every ORM
  SELECT/UPDATE/DELETE and blocks writes into another org. **Never use raw SQL in routers.**
  Foreign ids sent by clients are re-checked through the scoped session (`_check_refs`, `crud_router(refs=...)`).
- **Auth:** Argon2id hashes; JWT (HS256) in an httpOnly, SameSite=Lax cookie; `token_version` revokes sessions.
  Login is rate-limited per email and per IP (in-process; move to Redis when the API runs >1 replica).
- **Browser → API:** the browser only talks to the web app; `apps/web/src/app/api/[...path]/route.ts` proxies to
  the API (`API_INTERNAL_URL`), so the cookie stays first-party. CORS is restricted to `CORS_ORIGINS`.
- **Secrets:** provider keys are Fernet-encrypted (`ENCRYPTION_KEY`) and never returned (only a 4-char hint).
- **i18n:** every UI string lives in `apps/web/messages/{ar,en}.json`; a test fails if a key is missing in one.

## Run tests locally (without Docker)
Needs PostgreSQL with the `vector` extension and Redis.
```bash
# API
cd services/api
pip install -r requirements-dev.txt
export TEST_DATABASE_URL=postgresql://nida:nida@localhost:5432/nida_test   # db is wiped by the tests
ruff check . && ruff format --check . && pytest

# workers
cd services/jobs && pip install -r requirements-dev.txt && pytest
cd services/voice-worker && pip install -r requirements-dev.txt && pytest
cd services/simbox && pip install -r requirements-dev.txt && pytest

# web
cd apps/web
npm ci && npm run lint && npm run typecheck && npm test && npm run build
```

## Migrations
```bash
cd services/api
DATABASE_URL=postgresql://... alembic revision --autogenerate -m "what changed"
DATABASE_URL=postgresql://... alembic upgrade head
```
The API container runs `alembic upgrade head` on every start.

## key_manager (services/api/app/key_manager)
`KeyManager(db).run(capability, call)` walks the org's fallback order (`provider_settings`), then each provider's
enabled keys by priority, skipping keys in cooldown. 429 / 5xx / timeout / rejected key → cooldown (60s, 120s,
240s… max 15 min; `Retry-After` respected; rejected keys 6 h) and the next key/provider is tried. A 4xx
"bad request" stops immediately. Every attempt is logged in `usage_costs`. `arun` is the async twin with a timeout.
Adapters (`adapters.py`) declare capabilities and a cheap read-only "test key" call. MiniMax and SILMA are
registered but marked `stub` (no public test endpoint yet).

## Voice worker (services/voice-worker)
- Run locally: `cd services/voice-worker && pip install -r requirements-dev.txt && INTERNAL_API_TOKEN=… API_INTERNAL_URL=http://localhost:8000 CORS_ORIGINS=http://localhost:3000 uvicorn voice_worker.main:app --port 8100 --no-access-log`.
  The API needs the same `INTERNAL_API_TOKEN` and `VOICE_WORKER_PUBLIC_URL=ws://localhost:8100`.
- Tests (`pytest`, no network, no audio device):
  - `tests/test_engine.py` – wait-for-caller, greet-anyway, barge-in, goodbye not interruptible, silence → re-prompt → goodbye → hang-up,
    live voice unavailable → pipeline, live voice drops mid-call → pipeline, primary TTS fails → next provider, LLM key rotation on 429,
    everything down → apology + polite end, `[END_CALL]` ends the call.
  - `tests/test_talk_ws.py` – `/ws/talk` origin check, missing/bad/reused ticket, not-configured, browser wire format, key leasing + reporting through the API, timeouts rotate.
  - `tests/test_pipecat_session.py` – a full browser session through the real Pipecat pipeline (WebSocket transport + Silero VAD) with fake providers.
- Fakes live in `tests/fakes.py` (`FakeProviders`, `FakeRealtime`, `FakeIO`, `MemoryKeySource`).
- Browser wire format: binary = PCM16 mono (16 kHz up, 24 kHz down); text = JSON. Client → `{"type":"text","text":…}`, `{"type":"hangup"}`.
  Server → `ready`, `state`, `transcript`, `mode`, `fallback`, `filler`, `sound`, `knowledge`, `interrupt`/`interrupted`, `error`, `ended`.
  WebSocket close codes: 4401 bad/used ticket, 4403 origin not allowed, 4502 API unreachable, 4503 not configured.
- Web: `apps/web/src/lib/voice-session.ts` (mic + playback), `src/lib/pcm.ts` (pure, tested in `tests/pcm.test.ts`).

## Phone calls (Phase 2): how the pieces talk
```
jobs (every 10 s) --POST /internal/dialer/tick--> api --POST /telephony/outbound--> voice-worker
voice-worker --GET /internal/calls/{id}/context (last compliance check)--> api
voice-worker --ARI POST /channels (Quectel/quectel0/+9665...)--> Asterisk (SIM Box) --> customer's phone
customer answers --> dialplan AudioSocket(<call id>) --TCP 9092--> voice-worker --> call handler (echo / agent)
end of call --PUT /internal/calls/{id}/recording, then POST /internal/calls/{id}/events--> api
jobs (every 30 s) --POST /internal/after-call/run--> api (summary, callbacks, DNC, memory)
SIM Box health_reporter (every 30 s) --POST /internal/lines/heartbeat--> api
```
All `/internal/*` and `/telephony/*` calls carry `X-Internal-Token: $INTERNAL_API_TOKEN`. Without a modem:
`CALL_TRANSPORT=fake`, then answer a ringing call with `POST /telephony/fake/simulate`.
If your shell sets `HTTP_PROXY`, also set `NO_PROXY=localhost,127.0.0.1,api,voice-worker`.
