# MASTER SPEC — Nida AI

## 1. Product in one line
An Arabic-first AI sales and service team (SDR, BDR, AM, receptionist) that calls, answers, follows up and manages clients for any business, configured without code.

## 2. Users and roles
- **Platform Owner** (us): manages all companies, plans, billing and global providers.
- **Org Admin** (a customer business): sets up their business, team, numbers and AI.
- **Agent / Sales Rep** (human): sees leads, listens to calls, takes over transfers.
- **Viewer**: reports only.

## 3. Sectors (templates, not code)
Each sector is a **template pack**: a starter script, objection answers, required lead fields, booking type and follow-up sequence. Starter packs: Clinic, Hospital, College/Students, Travel Agency, Real Estate, E-commerce, Restaurant, General B2B. Admins clone and edit them; new sectors are added from the dashboard.

## 4. Screens (dashboard)
Design: Apple-like simplicity (big clear actions, few choices per screen), Windows 11 Fluent-like visuals (soft cards, mica/blur, rounded corners). Light/dark. Arabic RTL + English. Works on phone, tablet and desktop (installable PWA).

1. **Home**: today's calls, meetings booked, hot leads, costs, provider health lights, big red **Stop All** button.
2. **Business Workspace** (most important setup tab):
   - Business profile: name, sector, hours, locations, tone.
   - Services & Products: name, description, price, offers, FAQs (table + import from Excel/Sheets).
   - Instructions: what the AI must and must not say, goals per campaign.
   - Knowledge: upload PDF/DOCX/links, auto-indexed.
   - Team: humans for transfers, their hours and phone numbers.
3. **Leads (CRM)**: table + kanban pipeline. Contact page shows timeline (calls, recordings, transcripts, SMS, WhatsApp, emails), **memory summary**, tags, score, next action. Fields are **pre-filled before the call** (enrichment) and **filled in after the call** (AI extraction).
4. **Import**: drag-drop Excel/CSV, paste text, Google Sheets, Google Contacts. Smart column matching, duplicate merge, opt-in proof column required for promotional campaigns.
5. **Campaigns**: pick leads + agent + schedule + channels + follow-up sequence. Daily caps per SIM, allowed hours, prayer-time pause.
6. **Calls**: live calls (listen, whisper, take over), history, recordings player, transcript, summary, sentiment, score.
7. **Inbox**: one unified inbox for SMS, WhatsApp, email (later Instagram, TikTok, X, LinkedIn DMs). AI drafts or auto-replies by setting.
8. **Calendar**: meetings booked by AI, synced with Google Calendar.
9. **Agent Studio**: persona, script, goals, objection library, knowledge links, behavior switches (fillers, wait-for-hello, voicemail action, dialect mirror OFF by default). **Talk to it** button: test in browser. **Sparring**: AI difficult customers test the agent and give a score.
10. **Voice Studio**: listen and compare voices from all providers, clone a voice (upload 10–60 s), speed/tone/dialect, upload MP3/WAV for background ambience, hold music, greeting and closing.
11. **Phones (SIM Box)**: each modem/SIM: status, signal, operator, VoLTE on/off, calls today, answer rate, rest mode.
12. **Integrations & Keys**: Google Workspace (Gmail, Calendar, Contacts, Sheets, Drive), WhatsApp, email SMTP, AI providers with multiple keys each, order of fallbacks, test button, usage meter.
13. **Reports**: funnel, per campaign, per agent, per SIM, A/B script results, cost per meeting. Daily summary to WhatsApp/email.
14. **Settings**: users and roles, feature switches, compliance, backups, billing/plan.

## 5. Landing page (public)
Hero ("Your Arabic AI sales team, live in a day"), live audio demo, sectors, how it works (3 steps), features, pricing, FAQ, contact/WhatsApp, Arabic/English toggle.

## 6. Call behavior (rules)
- Outbound: dial → **stay silent until the other side speaks** → greet with company name and reason → converse → book / transfer / follow-up / polite close → hang up.
- Natural speech: short turns, fillers, thinking pauses, stops instantly when interrupted (barge-in).
- Voicemail detection: hang up or leave a short message (setting).
- Not interested: one soft try (configurable), then thank and end; "don't call me" adds to the Do-Not-Call list immediately.
- Callback requests ("in 10 minutes", "tomorrow after Asr") are scheduled exactly, shifted out of prayer and quiet hours.
- Mid-call actions: send WhatsApp/SMS (brochure, location, booking link), book calendar slot, transfer with a whispered brief.
- After call: transcript, summary, extracted fields, sentiment, lead score, next action, follow-up queued, memory updated.
- Inbound: known number → greet by name with context; unknown → qualify and create lead. Missed call → call back within 60 s.

## 7. Contact memory
Each contact has a rolling memory: facts, preferences, objections, promises, last outcome. It's loaded into every call/message with them and updated after each one.

## 8. Automations (built-in engine)
Visual "when → then" rules, e.g. "No answer → SMS after 1 h → WhatsApp next day → email after 3 days → stop". Triggers: call outcome, reply received, tag added, date, no activity for N days. Actions: call, SMS, WhatsApp text/voice note, email, task for human, change stage, webhook.

## 9. Enrichment
Before calls: website, Google Business profile, public social pages → company size, category, hooks. Pluggable sources; paid sources optional per org.

## 10. Upgrades list (switchable features)
Prayer-time aware scheduling · Ramadan/Eid mode · Hijri dates · voice choice per lead · voice-note follow-ups · pre-call research · warm handoff · referral ask · nightly sparring · weekly self-coaching (owner approves) · shadow mode · 60-s callback · reactivation every 90 days · live price sync from Google Sheets · self-healing watchdog + WhatsApp alerts · SIM reputation/rest · compliance guard · Stop All · cost meter · nightly backup · A/B scripts · best time to call · dialect mirror (default OFF).

## 11. Quality bar
- 99%+ uptime target for the app, graceful degradation when a provider fails (fallbacks, then a polite recorded message, never dead air).
- First AI response < 1.2 s after the caller stops speaking.
- Every feature has tests; staging environment before production.
