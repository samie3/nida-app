# Google Workspace — how to connect it (plain steps)

With Google connected, the AI can:
- **Calendar:** offer free times during a call, book the meeting (with a Google Meet link) and send the customer a Google invitation. Meetings you move or delete in Google come back into the app within 5 minutes.
- **Gmail:** send emails to a lead from your own address (lead page → **Email**). Customer replies show on the lead's page within 5 minutes.
- **Contacts:** import your Google contacts as leads (read only).
- **Sheets:** import leads from a sheet, and keep a **price list** in sync: change a price in the sheet and the AI quotes the new price (read only).
- **Drive backup:** every night your company's data and call recordings are copied into a folder in your Drive.

Each company connects **its own** Google account. One company never sees another company's Google data.

---

## Part 1 — Make your Google "key" (once, about 10 minutes)

Google only lets an app in after you create a free "OAuth client" for it.

1. Open https://console.cloud.google.com and sign in with the Google account of your business.
2. At the top, press the project list → **New project** → name it (for example "My company calls") → **Create**. Make sure the new project is selected.
3. Turn on the services you want. Menu → **APIs & Services → Library**, search for each and press **Enable**:
   - Google Calendar API
   - Gmail API
   - People API (for Contacts)
   - Google Sheets API
   - Google Drive API
4. Menu → **APIs & Services → OAuth consent screen** (Google may call it "Google Auth Platform → Branding"):
   - User type: **External** (or **Internal** if you have Google Workspace and only your staff will connect).
   - App name: your company name. Support email: your email. Save.
   - **Audience / Test users:** while the app is in "Testing", add the Google account you will connect as a test user.
5. Menu → **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Web application**.
   - **Authorized redirect URIs → Add URI:** paste the **Redirect URL** shown in the app (Integrations → Google Workspace → Step 1, press **Copy**). It looks like `https://your-address/api/google/oauth/callback`.
   - Press **Create**. Google shows a **Client ID** and a **Client secret**.

## Part 2 — Connect in the app

1. Open **Integrations → Google Workspace**.
2. **Step 1:** paste the Client ID and Client secret → **Save key**. (The secret is stored encrypted and never shown again.)
3. **Step 2:** tick what the app may use (Calendar, Gmail, Contacts, Sheets, Drive backup) → **Connect Google**.
4. Google opens. Choose your account and **tick every box** on Google's screen → Continue. You come back to the app and see **Connected**.

That's it. The cards for each feature appear under the connection.

## Using it

| What | Where |
|---|---|
| Change meeting length, bookable days and hours | **Calendar** page → ⚙ Settings |
| Pick the Google calendar, turn the Meet link on/off | Integrations → Google → Google Calendar card |
| Book a meeting by hand | **Calendar** page → **Book** (it goes to Google too while Google Calendar is connected) |
| Email a lead | Leads → open the lead → **Email** |
| Import Google contacts | Google Workspace tab → Contacts card → **Check my contacts** → **Import** |
| Link a price list or a leads sheet | Google Workspace tab → Sheets card → **Link a sheet** (paste the sheet link) |
| Backup time / how long to keep / recordings on-off | Google Workspace tab → Drive backup card → ⚙ |
| Make a backup right now | Drive backup card → **Back up now** |
| See today's meetings | Home → **Meetings booked** |

**Price list sheet:** one row per product, with a header row. Columns like *Name, Price, Description, Offer, Available* are recognised in Arabic or English; you can fix the matching before linking. A product removed from the sheet is switched off (not deleted).

**Backups:** a folder called "<your brand> backups – <company name>" is created in the Drive of the connected account, with `data/` (one file per night) and `recordings/`. Passwords, API keys and Google tokens are **never** in a backup. Old backups are deleted after the number of days you chose.

## If something goes wrong

| You see | Do this |
|---|---|
| "Google refused the key" | The Client ID/secret or the redirect URL in Google Cloud doesn't match. Copy the Redirect URL again from the app into the OAuth client. |
| "Needs reconnecting" (red) | Press **Reconnect**. It happens when the Google password changed, access was removed, or the app is still in **Testing** (Google ends test access after 7 days — publish the consent screen to stop this). |
| "Access blocked: app has not completed verification" | Add your account under **Test users** (Part 1, step 4). |
| A feature stays off after connecting | You left its box unticked on Google's screen. Press **Update permissions** and tick it. |
| "That sheet was not found" | Open the sheet with the same Google account you connected, or share it with that account. |
| No Meet link on meetings | Integrations → Google → Google Calendar card → turn on "Add a Google Meet link". |

---

## Developer section

- **Code:** `services/api/app/google/` (`oauth.py` per-company OAuth + token refresh, `client.py` the only HTTP client for Google — `GoogleHttpClient` and an in-memory `FakeGoogle` for tests/demo, `calendar.py`, `gmail.py`, `sheets.py`, `backup.py`), routers `app/routers/google.py` (dashboard) and `app/routers/internal_google.py` (jobs). Web: `apps/web/src/components/google/`, messages in `apps/web/messages/google/{ar,en}.json`.
- **Tables:** `google_connections` (one per org; client secret, refresh/access tokens Fernet-encrypted with `ENCRYPTION_KEY`), `meetings` is the single Phase 3 meetings table (`app/models/phase3.py`; Google adds `meet_url`, `html_link`, `attendees` and a unique `(org_id, provider, external_id)`), `gmail_messages`, `google_sheet_syncs`, `backup_runs`. All `OrgScoped`.
- **Scopes (minimal):** `openid`, `userinfo.email`, `calendar.events`, `calendar.freebusy`, `gmail.send`, `gmail.readonly`, `contacts.readonly`, `spreadsheets.readonly`, `drive.file` (only files the app creates). Only the ticked features' scopes are requested; features whose scopes Google did not grant stay off.
- **OAuth flow:** `POST /google/connect` → signed `state` (org, user, features, locale; 10 min) → Google → `GET /api/google/oauth/callback` (through the web proxy) → redirect to `/<locale>/integrations?tab=google&google=connected|partial|error&reason=…`. `access_type=offline&prompt=consent` so a refresh token is always returned.
- **Calendar provider:** `app/google/calendar.py` registers `register_provider("google", …)` with the built-in calendar (`app/booking/providers.py`). Connecting Google with Calendar ticked sets `calendar_settings.provider = "google"`; disconnecting sets it back to `builtin`. Booking, free slots and the AI tools (`/calendar/*`, `/internal/agent-tools/*`) are the same either way; Google only adds its free/busy and writes/moves/deletes the event (with a Meet link). `POST /google/calendar/sync` (and the jobs tick) brings Google-side changes back.
- **Jobs:** the jobs worker calls `POST /internal/google/tick` every `GOOGLE_TICK_SECONDS` (default 300: Calendar incremental sync with `syncToken`, Gmail reply poll, due Sheets syncs) and `POST /internal/google/backup/run` every 15 minutes (the API runs each company's backup once its local `hour` has passed, once per night).
- **Env (`.env`):** `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` (optional platform-wide default client, so companies can connect without making their own), `GOOGLE_REDIRECT_BASE` (public URL Google returns to; default `APP_URL`), `GOOGLE_CLIENT=http|fake`, `GOOGLE_TIMEOUT_SECONDS`, `GOOGLE_BACKUP_HOUR`, `GOOGLE_BACKUP_RETENTION_DAYS`, `GOOGLE_TICK_SECONDS` (jobs).
- **Demo without Google:** `GOOGLE_CLIENT=fake` makes every Google call hit `FakeGoogle` (any client id ending in `.apps.googleusercontent.com` works).
- **Tests:** `services/api/tests/test_google.py` (flows end to end against `FakeGoogle`) and `test_google_http.py` (the real HTTP client against a mocked transport); jobs: `services/jobs/tests/test_worker.py`.
