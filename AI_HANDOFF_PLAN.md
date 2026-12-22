# Nida AI — AI Handoff Plan (`samie3/nida`)

> **Last Updated:** December 22, 2026 (Asia/Riyadh, UTC+3)
> **Status:** Production Docker Compose build healthy (7/7 containers), Playwright E2E passed across 14 screens (AR/EN Desktop/Mobile, 0 errors), uniform login verified.

## System Identity & Runtime Profile

- **Product Name:** Nida AI (`نداء الذكي`)
- **Distinct Visual Identity:** **Midnight Indigo & Deep Teal** architectural SaaS identity with geometric wave icon on crisp alabaster-slate canvas (`apps/web`). Preserve this identity — do NOT overwrite.
- **Local Path (Abdulkareem):** `C:\Users\alshb\nida` (Docker Compose stack: `api`, `voice-worker`, `web`; local web on `http://localhost:3000/ar` & `/en`)
- **Public Endpoint:** `https://n.i3bdsami.workers.dev` (via `C:\Users\alshb\cloudflared-1char\keep-tunnels.ps1`)
- **Modem Role:** Currently `CALL_TRANSPORT=fake` to keep `COM12` isolated for AI Caller; switch transport cleanly only during scheduled hardware tests.
- **Key Updates (Dec 22, 2026):**
  - Fixed `/api/call-intelligence/*` proxy routing and injected live settings into `/internal/calls/{id}/context`.
  - Wired Instant-Skip and One-Ring Hangup (OFF default) in telephony worker (`manager.py`) and Smart Auto-Hangup (30s silence, not-interested, off-topic strike limit) in voice engine (`phone.py`).
  - Built native `CallIntelligencePanel` (compact on `/calls`, full controls on **Settings → Call Rules**) and dismissible 3-step **Quick Launch Readiness** bar.
  - Added uniform owner email login (`admin@yaajes.com` alongside existing owner email) and verified HTTP 200.
- **Immediate System-Specific Next Step:** Build a dedicated **Social DMs & Auto-Commenting** module (backend API + Next.js UI tab + Settings toggles) in pure Arabic (RTL) and English (LTR).

---

## 5-System Ecosystem Map (Abdulkareem Host)

All 5 systems run on the owner's Windows laptop **Abdulkareem** (`C:\Users\alshb`) and are exposed through 1-character Cloudflare Worker URLs kept alive by `C:\Users\alshb\cloudflared-1char\keep-tunnels.ps1`:

| System | Public URL | Local Path on Abdulkareem | Private GitHub Repo |
| :--- | :--- | :--- | :--- |
| **AI Caller** | `https://c.i3bdsami.workers.dev` | `C:\Users\alshb\Downloads\AI-Caller-v1.3` | `samie3/ai-caller` |
| **Hark Call** | `https://h.i3bdsami.workers.dev` | `%LOCALAPPDATA%\HarkCall\app\harkcall` | `samie3/hark-call` |
| **Nida AI** | `https://n.i3bdsami.workers.dev` | `C:\Users\alshb\nida` | `samie3/nida` |
| **Noura** | `https://r.i3bdsami.workers.dev` | `%LOCALAPPDATA%\Noura\app` (synced with `C:\Users\alshb\SIMVox-AI`) | `samie3/noura` |
| **AI Sales OS** | `https://s.i3bdsami.workers.dev` | `%LOCALAPPDATA%\AISalesConnector\versions\0.5.8-263457c9` + Cloudflare Worker | `samie3/ai-sales-os` |

### Telephony Hardware Ownership (`COM12`)
- **Modem:** Quectel EC25 USB cellular modem on `COM12` with active Mobily SIM.
- **Default Exclusive Owner:** **AI Caller** holds `COM12` exclusively by default (**Ready · 4G mobily · Paused**).
- **Controlled Handoffs:** Use `switch-modem-owner.ps1` when temporarily testing another system on `COM12`, and always restore **AI Caller** as the exclusive owner when finished. Never run two systems against `COM12` simultaneously.

---

## Completed Through December 22, 2026

1. **100% Pure Bilingual UI (Arabic RTL + English LTR):**
   - Full language toggle with **zero mixed-language strings** across desktop (`1440x900`) and mobile (`390x844`) viewports.
   - Each of the 5 systems has its own distinct flagship visual identity (never collapse them into one generic theme).
2. **Call Intelligence & Fast Dialer Controls:**
   - **Instant-Skip:** ON by default (hangs up unanswered/voicemail/dead calls rapidly to keep dialer throughput high).
   - **One-Ring Hangup:** OFF by default, exposed as an explicit Settings toggle.
   - **Smart Disqualification Hangup:** Auto-hangup on `not_interested`, 30s PCM16 dead-air silence cutoff, and off-topic/emotional strike limit.
   - **Auto-Language Detection** and **Quick 3-Step Onboarding / Readiness Bar**.
3. **Uniform Login Setup (5/5 Verified):**
   - Uniform owner PIN and owner username/email + password configured locally across all 5 systems and verified HTTP 200 locally and publicly.
   - *(Security note: Raw credentials, PINs, and API keys are NEVER stored in Git. Check the owner's local Vault or ask the owner.)*
   - Fixed `CORS_ORIGINS` on `https://s.i3bdsami.workers.dev` so browser login works cleanly from the public Worker domain.
4. **Live Saudi `800` Toll-Free Hardware Verification (Dec 22, 2026):**
   - **AI Sales OS:** Passed live on EC25 (`COM12`) — 5/5 Saudi `800` calls connected, Instant-Skip fired live at `12.5s`, 4/4 recordings uploaded, Arabic AI call summaries generated.
   - **AI Caller:** Passed live on Saudi `800` numbers (`talked` + placed) and restored as exclusive `COM12` owner.
   - **Hark Call:** Attached to `COM12` cleanly, but caught a real bug: `/api/testcall` ignored the passed phone parameter and dialed `owner_test_phone` instead (hung up immediately and detached from `COM12`).
   - **Noura & Nida AI:** Passed full backend unit tests, HTTP/proxy checks, and Playwright E2E sweeps (kept off `COM12`, Nida AI in `CALL_TRANSPORT=fake` mode).

---

## Exact Next Steps & Continuation Roadmap for the Next AI

### Priority 1 — Dedicated Social DMs & Auto-Commenting Tab/Module (All 5 Systems)
Build a clean, dedicated **Social DMs & Auto-Commenting** tab (Instagram, TikTok, X, WhatsApp) with explicit on/off toggles in **Settings** across all 5 systems — 100% pure Arabic (RTL) and pure English (LTR), matching each product's distinct visual identity:
- **Hark Call:** Already has `social_outreach_ui.js` / `unified_inbox_ui.js` tucked under Leads/Dialer — elevate into a clean dedicated tab + auto-commenting controls.
- **Noura:** Already has backend modules (`social_dm.py`, `social_meta.py`, `social_x.py`, `wa_inbox.py`, `unified_inbox_ui.js`) — wire a dedicated Social DMs & Auto-Commenting UI tab.
- **AI Caller:** Has `unified_inbox.py` / `social_outreach.py` — wire a dedicated Social DMs & Auto-Commenting UI tab.
- **Nida AI & AI Sales OS:** Build the Social DMs & Auto-Commenting module and Settings toggles from scratch to achieve full 5-system parity.

### Priority 2 — Fix Hark Call `/api/testcall` Phone Parameter Bug
- Update Hark Call's `/api/testcall` endpoint to honor the explicitly passed phone number instead of falling back to `owner_test_phone`.
- Re-verify cleanly on an approved Saudi `800` toll-free number using `switch-modem-owner.ps1`, then restore AI Caller on `COM12`.

### Priority 3 — Owner-Pending Integrations & Persistence Checks
- Reconnect WhatsApp QR session on **Noura** with owner present.
- Configure Google Desktop OAuth client file and Telegram `api_id`/`api_hash` when provided by the owner.
- Run a real Windows reboot persistence test with the owner present to verify tunnel keeper and default `COM12` auto-recovery.

### Priority 4 — Optional Unified Monorepo / Resellable Product Packaging
- Keep every feature controllable via editable Settings toggles.
- Keep the `yaajes.com` knowledge base and branding cleanly swappable per client so each system can be white-labeled and resold.

---

## Hard Standing Rules (MUST NOT BREAK)

1. **Zero Mixed-Language UI:** Never mix Arabic and English in any screen, toast, label, or button. Always ship 100% pure Arabic (RTL) and 100% pure English (LTR) with a clean toggle.
2. **Natural Everyday Saudi Arabic Only:** Use natural spoken Saudi dialect (`ريال`, NEVER formal MSA `ريالاً`).
3. **Voice Policy:**
   - **PERMANENTLY REJECTED (NEVER USE):** Free ElevenLabs, TinyVoca Neural Saudi, `nabra82m`, Microsoft Edge TTS / Azure `ar-SA-ZariyahNeural`, Amazon Polly `ar-AE-Hala`, Google Cloud `Chirp 3: HD`.
   - **APPROVED / KEEP:** Gemini Live (`Sulafat`), Groq Orpheus Saudi (`lulwa` / `aisha` / `noura`), Cartesia Sonic (`Alia` / `Layan`), offline `nabra7m`.
4. **No Hardcoded Disclosures:** Never hardcode "this is an AI call" or "this call is recorded" into greetings or system prompts.
5. **API Key Pool Hygiene:** Never delete API keys when they hit quota or credit limits — keep them in the rotation pool with cooldown/retry logic.
6. **Strict Backend Confidentiality:** Never reveal underlying models, providers, or backend tech to end users or callers; attribute politely to `yaajes.com` (editable per client).
7. **Live Calling Safety:** Never dial real people without explicit owner approval. Use only approved Saudi `800` toll-free test numbers for automated/hardware testing.
8. **System & Git Safety:** Never touch `C:\Users\alshb\SimCaller`. Always create backups before major changes. Never commit secrets, `.env`, databases, or recordings. Never force push (`git push --force` is forbidden).
