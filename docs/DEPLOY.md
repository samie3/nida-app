# Put Nida on the internet (one server, your own domain, HTTPS)

This guide puts Nida on a rented server ("VPS") so your customers and your team can open it at an address like
**https://app.your-company.com**, with the padlock (HTTPS). You copy and paste commands; you don't need to
understand them. Time needed: about 1 hour the first time.

> Just want to try Nida on your own Windows PC? Use `docs/RUN_ON_WINDOWS.md` instead.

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
