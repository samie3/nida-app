# ROADMAP — build order (each step: "done when")

## Phase 1, Foundation + Talking AI (no phone yet) — done (on `main`, tested with pretend providers; real-key test pending)
1.1 Monorepo skeleton (web, api, voice-worker, jobs, docker-compose, CI). **Done when:** `docker compose up` shows a login page on Windows.
1.2 Auth, orgs, roles, AR/EN RTL layout, design system. **Done when:** two companies can log in and never see each other's data (tested).
1.3 Business Workspace + Import (Excel/CSV/paste). **Done when:** 1,000 leads import with duplicates merged.
1.4 Integrations & Keys + key_manager + health lights. **Done when:** turning off a key shows yellow and the next key is used automatically (tested).
1.5 Agent Studio + Voice Studio + "Talk to it" in browser. **Done when:** a natural Arabic conversation works in the browser, with interruption, fillers and polite close.

## Phase 2, Real phone calls (software done; AI agent on calls since 2026-12-11; owner hardware test pending)
2.1 SIM Box: EC25 + STC SIM, VoLTE on, Asterisk + chan_quectel; manual in/out call works. _Status: service + owner checklist built (`services/simbox`, `docs/SIMBOX_SETUP.md`); hardware test pending._
2.2 Connect SIM Box to voice-worker. **Done when:** AI answers an inbound call and makes an outbound call, waits for "ألو", records, transcribes. _Status: done in software (2026-12-11): the AI agent answers and makes calls on the fake line (waits for "ألو", barge-in, self-hangup, recording, transcript); busy vs no answer; hardware test pending._
2.3 Campaigns + scheduler + caps + allowed hours + prayer-time pause + DNC. **Done when:** a 20-lead daily campaign runs itself. _Status: done (dialer + jobs worker + screens), proven on the fake line._
2.4 After-call AI: summary, fields, score, memory, callbacks. **Done when:** "call me tomorrow" appears on tomorrow's list. _Status: done (tested)._

## Phase 3, Follow-ups and CRM depth — next (not started)
3.1 SMS + email + WhatsApp (official API) + unified Inbox.
3.2 Automations engine (when → then).
3.3 Google Calendar booking, Contacts/Sheets sync, Drive backup.
3.4 Live listen / whisper / take over, warm transfer.
3.5 Reports + daily WhatsApp summary + cost meter.

## Phase 4, Smart upgrades — not started (sector template packs already exist, used at sign-up)
Enrichment, pre-call research, voice-note follow-ups, sparring, self-coaching, A/B scripts, best time to call, SIM reputation, reactivation, sector template packs.

## Phase 5, Sell it — mostly done (on `main` since 2026-12-11)
Landing page, plans and billing (Moyasar/Tap/Stripe), onboarding wizard, platform-owner console: _done, tested with a pretend payment provider; real payment keys need the owner (CR)._ Still to do: staging → production, security review, docs for customers.

## Phase 6, Social DMs — later
Instagram, TikTok, X, LinkedIn through official APIs where available.
