# Nida web app: UX inventory and consolidation (2026-12-23, branch ux23)

Owner feedback 19:50 +03: "not very user friendly for non-tech, so many things, repeated or not merged, not compact."

## Before: navigation (sidebar, 4 groups + platform, 22 entries; mobile = same list in a drawer)
| Group (en / ar) | Entries |
|---|---|
| Overview / نظرة عامة | Home |
| Customers / العملاء | Leads, Pipeline, Deals, Companies, Import, Campaigns, Calls, Inbox, Social, Calendar, Automations (11) |
| AI team / فريق الذكاء الاصطناعي | Agent Studio, Voice Studio, Smart upgrades, Reports |
| Setup / الإعداد | Business Workspace, Phones, Integrations & Keys, Billing (admin), Settings, Help |
| Platform | Owner console (platform owner) |

## Before: screens and their tabs
| Screen | Tabs / primary actions |
|---|---|
| Home `/` | Stop-all, Quick Launch, live calls, agenda, setup checks |
| Leads `/leads` | header: Board (link) + Import (link) + Add lead (primary) |
| Pipeline `/pipeline` | the same leads as a board; List/Board toggle + Stages |
| Deals `/deals` | List/Board toggle + Add |
| Companies `/companies` | Add |
| Import `/import` | 3-step wizard + Template |
| Campaigns `/campaigns` | New campaign |
| Calls `/calls` | Live / History / Callbacks |
| Inbox `/inbox` | channel lights |
| Social `/social` | Messages / Auto-comment / Accounts / Activity + Pause |
| Calendar `/calendar` | Settings (text button) + Book (primary) |
| Automations `/automations` | Recipes + New |
| Agent Studio, Voice Studio (Browse / My voices / Sounds) | New agent / clone |
| Smart upgrades `/smart` | 8 tabs: Overview, Best time, A/B tests, Reactivation, Personal touch, Practice, Coaching, Cost & speed |
| Reports `/reports` | CSV + Excel + Google Sheet (3 text buttons) |
| Business Workspace `/workspace` | Profile / Services & prices / Instructions / Knowledge / Team |
| Phones `/phones` | Add SIM, SIM box, protection |
| Integrations & Keys `/integrations` | AI providers / Fallback order / Usage & cost / Google + a "Messaging channels" status card repeating Settings → Channels |
| Billing `/billing` | plans, invoices |
| Settings `/settings` | 11 tabs: Company / Team / Features / Call rules / Channels / Social / Compliance / Privacy / Security / Activity / Platform |

## Duplicates and split settings found
1. **Leads and Pipeline**: the same records, list vs board, but two separate nav entries.
2. **Import**: a nav entry *and* a header button on Leads.
3. **Social switches + app keys** lived in Settings → Social, while the accounts they unlock were on Social → Accounts (users bounced between them).
4. **Messaging channels** (WhatsApp/email/SMS) were set up in Settings → Channels, but their keys live in Integrations; Integrations also had a status card that only linked back to Settings → Channels.
5. **Company name / language / time zone** in Settings → Company vs the business profile in Business Workspace → Profile.
6. **Two "Team" tabs**: Settings → Team (who can log in) vs Workspace → Team (staff the agent transfers calls to), same label.
7. **Compliance (do-not-call)** split from **Call rules** although both decide who/when we may call.
8. **Fallback order** as its own tab next to Usage (rarely touched).
9. Calls, Inbox and Social were grouped under "Customers"; Reports under "AI team".
10. Screens with several equal-weight text buttons: Leads (3), Reports (3 exports), Calendar (settings + book), Pipeline (stages text button).
11. Copy pointing to old places ("Settings → Channels", "Integrations & Keys", "Settings → Features/Security"), help text and voice hints naming providers (Gemini, OpenAI, ElevenLabs, Cartesia, Fish Audio).

## After: navigation (6 sections, icon-first)
Desktop: narrow rail (84 px) — icon + short label, full name as tooltip; bell + account avatar at the foot
(account menu = name, company, appearance, language, help, owner console, sign out).
Phone: bottom bar with 5 sections; top bar has bell, Setup (gear) and the account avatar.
Inside a section, its pages are link-tabs under the banner (one place each).

| Section (en / ar) | Pages (tabs) |
|---|---|
| Home / الرئيسية | Home |
| Customers / العملاء | Leads (list ⇄ board icon toggle; `/pipeline` is the board view), Deals, Companies, Calendar, Import |
| Calls / المكالمات | Calls, Campaigns, Reports |
| Messages / الرسائل | Inbox, Social |
| Agent / الوكيل | Agent Studio, Voice Studio, Smart tools, Automations |
| Setup / الإعداد | Your business, Phones, Connections, Settings, Billing (admin) |
| (account menu) | Help, Owner console (platform owner) |

## After: merged screens
- **Settings**: 11 tabs → 4: Team logins · Call rules (+ do-not-call list) · Privacy · Advanced (folded: company name/language/time zone, feature switches, password, activity log, platform companies).
- **Connections** (was Integrations & Keys): Keys · WhatsApp, email & SMS (moved from Settings → Channels) · Google · Usage (+ folded "which key goes first"). Duplicate status card removed.
- **Social → Accounts** now holds the platform switches, daily limit and app keys (moved from Settings → Social; admins only).
- Workspace "Team" renamed "Transfer to staff"; Settings "Team" renamed "Team logins".
- Icon buttons with tooltips: Leads list/board toggle, Pipeline list/board + stages, Calendar settings, Reports CSV/Excel. Leads header Import button removed (Import tab).
- Old links keep working: `/settings?tab=social` → `/social?tab=accounts`, `?tab=channels` → `/integrations?tab=channels`, `?tab=compliance` → Call rules, `?tab=company|features|security|audit|platform` → Advanced with that fold open, `/integrations?tab=order` → Usage with the fold open.
- No backend route or feature removed.

## Still open (next pass)
- ~~Smart tools still has 8 tabs~~ → 4 sections with folds (2026-12-23 22:30).
- ~~Page titles repeat the active section tab label~~ → title kept for screen readers only on top-level section pages.
- ~~Empty Leads showed Import + Add + header Add~~ → one primary Add; Import as a small link; header Add hidden while empty.
