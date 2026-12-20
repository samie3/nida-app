# Put Nida on the internet (one server, your own domain, HTTPS)

This guide puts Nida on a rented server ("VPS") so your customers and your team can open it at an address like
**https://app.your-company.com**, with the padlock (HTTPS). You copy and paste commands; you don't need to
understand them. Time needed: about 1 hour the first time.

> Just want to try Nida on your own Windows PC? Use `docs/RUN_ON_WINDOWS.md` instead.
> Free online copy (Render) **plus** your PC, sharing the same data? See **"Online + home"** at the end.

---

## 1. Rent a server (VPS)
Any provider works (Hetzner, DigitalOcean, Contabo, AWS Lightsail, a Saudi cloud such as STC Cloud…). Choose:

| Setting | Choose |
|---|---|
| System | **Ubuntu 24.04** |
| Size | **4 GB memory, 2 CPU, 80 GB disk** or more (the voice AI needs the memory) |
| Processor | Normal (Intel/AMD, "x86") or ARM: both work |
| Location | Close to your customers (e.g. Riyadh, Jeddah, Bahrain, Frankfurt) |

At the end the provider shows the server's **IP address** (four numbers like `203.0.113.10`) and a **root
password** (or asks you to add an SSH key). Write them down.

## 2. Point your domain at the server (DNS)
Where you bought your domain (GoDaddy, Namecheap, Cloudflare, SaudiNIC…), open **DNS settings** and add:

| Type | Name | Value |
|---|---|---|
| `A` | `app` (or `@` to use the bare domain) | your server's IP address |
| `A` | `www.app` (optional) | the same IP address |

Your Nida address is then `app.your-company.com`. DNS can take from 5 minutes to a few hours to work.
Check it: open https://dnschecker.org, type your address, and make sure it shows your server's IP.

> On **Cloudflare**, set the cloud icon to **grey ("DNS only")** for the first start, so the HTTPS
> certificate can be created. You can turn it orange later.

## 3. Connect to the server
On Windows open **PowerShell** (on a Mac, **Terminal**) and type (use your IP):
```
ssh root@203.0.113.10
```
Type `yes` the first time, then the root password (nothing shows while you type; that's normal).
Every command below is typed in this window.

## 4. Install Docker and download Nida (once)
```bash
curl -fsSL https://get.docker.com | sh
apt-get install -y git
git clone https://github.com/samie3/nida.git /opt/nida
cd /opt/nida
```
(The repository is private: GitHub asks for your user name and a **token** as the password. Make one at
GitHub → Settings → Developer settings → Personal access tokens → Fine-grained, with read access to `nida`.)

## 5. Create the settings file with strong secrets (once)
Replace the address with yours:
```bash
bash scripts/gen-env.sh --domain app.your-company.com
```
This creates `.env` with long random passwords and keys, and switches on the production settings
(HTTPS cookies, your address everywhere).

**Keep a copy of `.env` somewhere safe** (a password manager). Show it with `cat .env`. If you lose
`ENCRYPTION_KEY`, the provider keys saved in Nida can't be read any more (you would type them again).

Optional, in `.env` (open it with `nano .env`, save with Ctrl+O, Enter, exit with Ctrl+X):
- **Emails** (verification links, invoices): `MAILER=smtp` and the `SMTP_...` lines from your email provider.
- **Payments**: `BILLING_PROVIDER=moyasar` (or `tap` / `stripe`) and its keys.
- **SIM Box in another building**: `AUDIOSOCKET_BIND=` this server's Tailscale address (`100.x.y.z`),
  see `docs/TAILSCALE_SETUP.md`. Leave it as `127.0.0.1` otherwise.

## 6. Start Nida (one command)
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```
The first start takes 10–20 minutes (it builds everything). When it finishes, check:
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
```
Every line should say **running (healthy)**. Then open **https://app.your-company.com** in your browser.
The padlock appears by itself (the certificate is made automatically in the first minute).

Create the first login: the login page says **"Create the first account"**. This first account is the
**platform owner**.

> Tired of typing the long command? Run this once: `echo 'COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml' >> .env`.
> From then on `docker compose up -d --build`, `docker compose ps`, `docker compose logs` use both files.

### What is open to the internet
Only **ports 80 and 443** (the web site, through the Caddy web server that handles HTTPS). The database,
Redis and the internal services are never reachable from outside. The SIM Box audio port (9092) only
listens on the private address in `AUDIOSOCKET_BIND`.

If your provider has a firewall screen, allow only: **22** (SSH), **80**, **443**.

## 7. Backups (do this the first day)
A backup copies the whole database plus uploaded files and call recordings into `/opt/nida/backups`:
```bash
cd /opt/nida && bash scripts/backup.sh
```
**Every night, automatically:** type `crontab -e`, choose `nano`, and add these lines at the bottom:
```
30 3 * * * cd /opt/nida && bash scripts/backup.sh >> backups/backup.log 2>&1
15 4 * * * cd /opt/nida && docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T api python -m app.cli billing-sweep >> backups/billing.log 2>&1
20 4 * * * cd /opt/nida && docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T api python -m app.cli billing-renew >> backups/billing.log 2>&1
```
(The first line is the backup, kept 14 days. The other two end finished trials and send renewal invoices each night.)

**Copy backups off the server** now and then (on your PC, in PowerShell):
```
scp -r root@203.0.113.10:/opt/nida/backups C:\nida-backups
```
Each company can also switch on its own nightly **Google Drive backup** in Integrations → Google.

### Restore a backup (only if something went badly wrong)
This **replaces** all current data with the backup. Use the file names from `ls backups`:
```bash
cd /opt/nida
C="docker compose -f docker-compose.yml -f docker-compose.prod.yml"
$C stop web api jobs voice-worker
$C exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < backups/db_2026-12-18_0330.dump
$C start api && $C exec -T api tar -C /data -xzf - < backups/files_2026-12-18_0330.tgz
$C up -d
```

## 8. Update to a new version
```bash
cd /opt/nida
bash scripts/backup.sh
git pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker image prune -f
```
Database changes are applied automatically when the API starts. Your data stays.

## Everyday commands (inside `/opt/nida`)
Put `docker compose -f docker-compose.yml -f docker-compose.prod.yml` in front of each (or set `COMPOSE_FILE`, see step 6):

| What | Command |
|---|---|
| Is everything healthy? | `ps` |
| See error messages | `logs --tail 100 api web` |
| Restart everything | `restart` |
| Stop Nida | `down` (your data stays; **never** add `-v`, it deletes all data) |

Nida restarts by itself after a crash or a server reboot.

## If something goes wrong
- **No padlock / "connection not secure"** → DNS isn't pointing at the server yet (step 2), or Cloudflare is orange.
  Look at `logs caddy`. It retries by itself; wait 10 minutes after fixing DNS.
- **"Set DOMAIN in .env"** → step 5 was skipped. Run `bash scripts/gen-env.sh --domain …`.
- **The api keeps restarting, log says "Set a strong SECRET_KEY"** → `.env` still has the example values; run step 5
  (on a fresh server only: `bash scripts/gen-env.sh --force --domain …`).
- **"password authentication failed" for the database** → `.env` was regenerated after the first start. Put the old
  `.env` back (`cp .env.bak .env`). Changing `POSTGRES_PASSWORD` later needs an engineer.
- **The server runs out of memory** → choose a bigger size (4 GB is the minimum).

---

# Online + home: a free online copy (Render) and your PC, sharing the same data

You run Nida in two places:

| Copy | Where | What it does |
|---|---|---|
| **Home** | your PC (`docker compose up -d`), with the voice worker and the SIM Box | phone calls, everything else |
| **Online** | Render free plan (`render.yaml`, one container from `deploy/render/`) | open Nida from anywhere; takes over messages and automations while your PC is off |

Both copies keep their own database and swap changes every 2 minutes (**sync**). If one is down, the
other still works and catches up when it comes back.

## How the two copies stay together (in short)
- Your PC starts the exchange: it pulls the online changes, then pushes its own, through
  `https://YOUR-ONLINE-ADDRESS/api/sync/...`, protected by `SYNC_TOKEN` (the same long secret on both).
- Every row has an id and a "last changed" time. The newer change wins. A deleted row stays deleted
  unless someone edited it after the delete.
- The online copy is the **standby**: it never dials (no modem there). While your PC is syncing it also
  leaves messages, automations, reports and Google syncs to the PC, so nothing is sent twice. When your
  PC has been quiet for 20 minutes (`SYNC_STANDBY_AFTER_MINUTES`), the online copy runs them itself.
- Not synced: uploaded files and call recordings (they stay on the PC), one-time e-mail links, and
  sign-in sessions (sign in once on each copy). Saved provider keys and Google connections are synced
  only when both copies have the same `ENCRYPTION_KEY` (step 3).
- Two people editing the same contact at the same minute on different copies: the later edit wins.
  Clocks on both machines should be right (Windows and Render set them by themselves).

> **Simpler but weaker alternative:** point your PC at the online database (put Render's *External*
> database URL in `DATABASE_URL` in `.env`). One database, no sync, but your PC stops working whenever
> the internet or Render is down, and every call waits on a database in Frankfurt. Sync is the default.

## Turn it on (once, about 15 minutes)
1. **Your PC's `.env`** (made by `scripts\gen-env.ps1`, which already filled `SYNC_TOKEN`). Add your
   online address:
   ```
   SYNC_PEER_URL=https://nida-xxxx.onrender.com
   ONLINE_URL=https://nida-xxxx.onrender.com
   ```
2. **Render** → your `nida` service → **Environment** → add `SYNC_TOKEN` with **the same value** as in
   your PC's `.env`. (`SYNC_ROLE=standby` is already set by `render.yaml` and `start.sh`.)
3. **Same encryption key** (so saved AI keys work on both): on Render add `ENCRYPTION_KEY` = the
   `ENCRYPTION_KEY` from your PC's `.env`. Save → Render restarts. Keys you saved online before this
   step must be typed again once.
4. **First copy** (only if both copies already have data of their own, for example you signed up on
   each): pick the one to keep. To keep the online data and replace the PC's:
   ```
   bash scripts/migrate-db.sh "ONLINE_DATABASE_URL" local --force
   ```
   (The online database's *External* URL is on Render → `nida-db` → **Connect** → **External**.)
   Nida refuses to sync two unrelated databases (status `first_copy_needed`) until you do this.
5. Restart your PC's copy: `docker compose up -d`. Within 2 minutes the online copy shows the same data.

## Open Nida from anywhere: one bookmark
- **Phone or browser:** open `https://YOUR-ONLINE-ADDRESS/ar/go` and add it to your home screen.
  It tries your PC first and opens it if it answers, otherwise the online copy (waking it if needed).
  For your phone to reach the PC at home, set `NIDA_HOME_URL` (on Render too) to the PC's network or
  Tailscale address, e.g. `http://192.168.1.20:3000` (`docs/TAILSCALE_SETUP.md`). Long-pressing the
  installed app icon shows the same shortcut.
- **On the PC:** make a desktop shortcut to
  `powershell -ExecutionPolicy Bypass -File "C:\nida\scripts\nida-open.ps1"`
  (Mac/Linux: `bash scripts/nida-open.sh`). Same order: this PC first, online second.

## Keep the online copy awake
Render's free plan sleeps after 15 idle minutes and takes about a minute to wake. While your PC is on,
its jobs worker opens the online copy every 10 minutes (`ONLINE_URL`, `ONLINE_PING_MINUTES`), so it
stays awake. One service awake all month is about 744 hours, inside Render's 750 free hours, so keep
only **one** free web service on the account.

## Backups of the online database
Render's free database **expires 30 days after it was made (yours: 2027-01-18)** and is deleted soon
after. Two layers protect you:
- With sync on, your PC already holds a full copy, backed up by `scripts/backup.sh`.
- **Daily online dump to your PC:** put the online database's External URL in your PC's `.env`:
  ```
  ONLINE_DATABASE_URL=postgresql://nida:...@dpg-xxxx.frankfurt-postgres.render.com/nida
  ```
  The small `online-backup` service in `docker-compose.yml` then saves `backups/online_db_DATE.dump`
  once a day while the PC is on (kept 30 days). By hand: `bash scripts/backup-online.sh`.

## Move to a new free database (before 2027-01-18)
Free Postgres without a card (sign up yourself; Nida needs the `vector` extension, which all three have):
- **Neon** (neon.tech): free plan, 0.5 GB, does not expire; the database sleeps when idle and wakes in a second.
- **Supabase** (supabase.com): free plan, 500 MB; a project paused after 7 idle days is resumed from its dashboard.
- **Render**: a new free database (another 30 days), only as a stopgap.

Then, on your PC:
```
bash scripts/migrate-db.sh "OLD_EXTERNAL_URL" "NEW_URL" --set-online
```
It copies everything, checks the counts, and writes the new address to `.env` (`ONLINE_DATABASE_URL`).
If `RENDER_API_KEY` and `RENDER_SERVICE_ID` are in `.env` it also sets `DATABASE_URL` on Render and
redeploys; otherwise do that by hand: Render → `nida` → Environment → `DATABASE_URL` = the new URL →
Save → Manual Deploy. Keep the old database until Nida works on the new one. Restoring a backup file
works the same way: `bash scripts/migrate-db.sh backups/online_db_DATE.dump "NEW_URL" --set-online`.

## Is sync working?
- The online copy shows your PC's newest contacts within 2 minutes.
- On the PC: `docker compose logs --tail 50 jobs | grep sync` shows each run.
  `peer_unreachable` = the online copy is down or asleep (it retries), `bad_token` = the two `SYNC_TOKEN`
  values differ, `schema_mismatch` = one copy runs an older version (update both), `first_copy_needed` =
  step 4 above.

