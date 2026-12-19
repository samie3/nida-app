# Run Nida on your Windows PC (plain steps)

You only do steps 1–3 once. After that, starting Nida is one command (step 4).

## 1. Install Docker Desktop
1. Go to https://www.docker.com/products/docker-desktop/ and click **Download for Windows**.
2. Run the installer. Keep the default options (it uses **WSL 2**; if Windows asks to install or update WSL, say yes).
3. Restart the PC if asked, then open **Docker Desktop** from the Start menu.
4. Wait until the whale icon at the bottom-left of Docker Desktop says **Engine running** (green).

> Docker Desktop must be open (running) whenever you use Nida.

## 2. Download the project
**Easiest (no Git needed):**
1. Open https://github.com/samie3/nida
2. Click the green **Code** button → **Download ZIP**.
3. Right-click the ZIP → **Extract All…** → choose a simple folder, e.g. `C:\nida`.

**Or with Git** (if installed): open PowerShell and run
```powershell
git clone https://github.com/samie3/nida.git C:\nida
```

## 3. Create your settings file (`.env`) with strong secrets (once)
1. Open **PowerShell** (Start menu → type `PowerShell`).
2. Run these two lines:
```powershell
cd C:\nida
powershell -ExecutionPolicy Bypass -File scripts\gen-env.ps1
```
It creates the file **`.env`** next to `.env.example`, with long random passwords and keys already filled in
(`SECRET_KEY`, `ENCRYPTION_KEY`, `INTERNAL_API_TOKEN`, the database password and the SIM Box password).
It says **"Created .env with new random secrets."** when done. It never overwrites an existing `.env`.

**Keep a private copy of `.env`** (for example in your password manager): if `ENCRYPTION_KEY` is lost,
the provider keys saved in Nida must be typed again.

_Without the script (manual way):_ copy `.env.example`, rename the copy to exactly `.env` (turn on
File Explorer → **View** → **Show** → **File name extensions** to see the real name), open it with Notepad and
replace the `change-me…` values of `SECRET_KEY`, `ENCRYPTION_KEY`, `INTERNAL_API_TOKEN` and `SIMBOX_ARI_PASSWORD`
with different long random texts (40+ letters and numbers each).

## 4. Start Nida (one command)
In the same PowerShell window (or a new one) start everything:
```powershell
cd C:\nida
docker compose up --build -d
```
The first time takes about 5–10 minutes (it downloads and builds everything). Later starts take seconds.

## 5. Open it
Open **http://localhost:3000** in Chrome or Edge.

## 6. Create the first login (once)
The login page shows **"No account exists yet. Create the first account."**
Click it, then fill in your company name, your name, email and a password (10+ characters).
This first account is the **platform owner**: it can create other companies later (Settings → Platform).

_Alternative (advanced):_ create it from PowerShell instead:
```powershell
docker compose exec api python -m app.cli create-platform-owner --email you@example.com --org "My Company"
```
It asks for a password.

## Everyday commands
| What | Command (run inside `C:\nida`) |
|---|---|
| Start | `docker compose up -d` |
| Stop | `docker compose down` |
| Update to the newest version | download the new ZIP (or `git pull`), then `docker compose up --build -d` |
| See if everything is healthy | open http://localhost:3000/ar/health |
| See error messages | `docker compose logs --tail 100 api web` |
| Is every part running? | `docker compose ps` (each line should say **healthy**) |

Your data (leads, settings, uploaded files) is kept in Docker volumes and survives restarts and updates.
`docker compose down -v` **deletes all data** — don't use `-v` unless you really want a fresh start.

## Put it on the internet for customers
Running on your PC is for trying Nida and for the office. To give customers a real web address with HTTPS
(`https://app.your-company.com`), follow **`docs/DEPLOY.md`** (a rented server, about 1 hour).

## If something goes wrong
- **"env file .env not found"** → step 3 was missed, or the file is named `.env.txt`.
- **Page doesn't open** → make sure Docker Desktop shows *Engine running*, wait one minute, refresh.
- **Port 3000 is already in use** → another program uses it; close it or restart the PC.
- **"running scripts is disabled on this system"** → use the exact command from step 3
  (`powershell -ExecutionPolicy Bypass -File …`); it allows the script only this once.
- **"password authentication failed" in `docker compose logs api`** → `.env` was re-created after the first
  start. Put the old one back (`.env.bak`), or for a fresh start without data: `docker compose down -v`.
- **The health page shows something red** → run `docker compose logs --tail 100` and send the output to your engineer/AI.
