# Use Nida from your phone or another computer (Tailscale)

Tailscale makes a small **private network** between your own devices. Your phone and your laptop can then open
Nida on your Windows PC as if they were in the same room, from anywhere, **without opening your router** and
without putting Nida on the public internet. It is free for personal use (up to 100 devices).

Time needed: about 15 minutes.

---

## 1. Install Tailscale on the Windows PC that runs Nida
1. Open https://tailscale.com/download/windows and download the installer.
2. Run it. Click **Log in** and sign in with Google, Microsoft or Apple (use the same account on every device).
3. A small Tailscale icon appears near the clock. Right-click it: it should say **Connected**.
4. Right-click the icon again → **This device** shows a name (for example `office-pc`) and an address that
   starts with `100.` (for example `100.101.102.103`). Write both down.

**Keep it on:** right-click the icon → **Preferences** → tick **Run unattended** (so it works even when nobody
is logged in to Windows) and **Launch at startup**.

## 2. Install Tailscale on your phone and laptop
- **iPhone / iPad:** App Store → "Tailscale" → open → sign in with the **same account** → allow the VPN.
- **Android:** Play Store → "Tailscale" → open → sign in with the same account → allow the VPN.
- **Another PC or Mac:** https://tailscale.com/download → sign in with the same account.

On each device the Tailscale app should list your Nida PC (for example `office-pc`) as **Connected**.

## 3. Open Nida from the phone
In the phone's browser open:

```
http://office-pc:3000
```

(Use your PC's name from step 1. If the name does not work, use its `100.x.x.x` address:
`http://100.101.102.103:3000`.)

Log in as usual. To get an app icon: on iPhone tap **Share → Add to Home Screen**; on Android tap the
**Install** banner that Nida shows (or the browser menu → **Install app**).

## 4. Voice test ("Talk to it") from another device (optional)
Everything except the browser voice test works after step 3. The voice test connects to a second service, which
only accepts addresses it knows, and browsers only allow the microphone on `https://` pages. So:

1. Do step 6 below first (it gives you an `https://…ts.net` address).
2. Open the `.env` file in the Nida folder with Notepad and add that address to `CORS_ORIGINS`
   (comma-separated, no spaces):
   ```
   CORS_ORIGINS=http://localhost:3000,https://office-pc.tail1234.ts.net
   ```
3. Share the voice service too (PowerShell as administrator):
   ```
   tailscale serve --bg --https=8443 8100
   ```
   and in `.env` set `VOICE_WORKER_PUBLIC_URL=wss://office-pc.tail1234.ts.net:8443`.
4. Restart Nida: open PowerShell in the Nida folder and run `docker compose up -d`.

⚠️ Not yet tried on a real phone by us. If it fails, use "Talk to it" on the PC itself.

## 5. SIM Box in another place (optional)
If the modem box is at the office and Nida runs on another PC (or in the cloud), install Tailscale on **both**
machines, then follow `docs/SIMBOX_SETUP.md` → "Step 8 — Production": set `AUDIOSOCKET_BIND` to the Nida
PC's `100.x.x.x` address so the call audio only travels inside your private network.

## 6. HTTPS address (needed for the microphone on phones)
Tailscale can give your PC a real `https://` address that only your devices can open:

1. Open https://login.tailscale.com/admin/dns → turn on **MagicDNS** and **HTTPS Certificates**.
2. On the Nida PC, open PowerShell **as administrator** and run:
   ```
   tailscale serve --bg 3000
   ```
3. It prints an address like `https://office-pc.tail1234.ts.net`. Open it on your phone.
4. For the voice test, add that address to `CORS_ORIGINS` (step 4).

To stop sharing: `tailscale serve --https=443 off`.

## Safety notes
- Only devices signed in to **your** Tailscale account can reach Nida. Remove a lost phone at
  https://login.tailscale.com/admin/machines (… → **Remove**).
- Do **not** use `tailscale funnel` — that would put Nida on the public internet.
- Give each team member their own Nida login (Settings → Team logins); never share yours.

## If something does not work
| What you see | What to do |
|---|---|
| Phone browser says "can't reach" | Check both devices show **Connected** in the Tailscale app; try the `100.x.x.x` address |
| "Talk to it" does not connect from the phone | Use the `https://…ts.net` address (step 6) and add it to `CORS_ORIGINS` (step 4) |
| Works at home, not on mobile data | Open the Tailscale app on the phone and turn it on again |
| PC went to sleep | Windows Settings → Power → set "Sleep" to **Never** while plugged in |
