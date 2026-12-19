# SIM Box setup — owner checklist (plain language)

The SIM Box is the small computer that holds the 4G modem(s) and SIM card(s). It makes and receives the
real phone calls and passes the sound to Nida's AI over the network.

> **Status:** everything on the Nida side is built and tested **without hardware** (fake phone line).
> The steps below marked **⚠️ UNVERIFIED** have not been tried on a real EC25 + STC SIM yet. Do them in
> order, and if a step does not give the expected answer, stop and send the exact output to the AI.

## What you need
- [ ] **Quectel EC25-EUX** modem (mini-PCIe card in a **USB adapter with its own power**, or a USB dongle) + 2 LTE antennas.
- [ ] **STC SIM with VoLTE** (ask STC to make sure VoLTE is on for the line). Mobily/Zain are untested.
- [ ] **Test now:** your Windows PC with **VirtualBox** + **Ubuntu 24.04** virtual machine.
- [ ] **Production later:** a small **x86 mini PC** running Ubuntu 24.04 (not a Raspberry Pi: power and USB problems are common).
- [ ] Nida running (`docker compose up -d`) and `INTERNAL_API_TOKEN` set in `.env` (long random text).

## Step 1 — Put the SIM in a phone first
- [ ] Put the SIM in a normal phone, **turn off the SIM PIN** (Settings → SIM → SIM lock: off), make one call and check you hear each other. Then move the SIM to the modem.

## Step 2 — Connect the modem to Ubuntu
**Testing on Windows (VirtualBox):**
1. [ ] Install VirtualBox **and the matching Extension Pack** (needed for USB 2.0/3.0).
2. [ ] Create an Ubuntu 24.04 VM (2 CPUs, 4 GB RAM, 30 GB disk). Network: **Bridged**.
3. [ ] VM **Settings → USB** → enable **USB 3.0 (xHCI)** → click **+** and add the **Quectel** device (a "USB filter"), so it always goes to the VM.
4. [ ] Start the VM, plug the modem in. In the VM terminal: `lsusb` → expect a line with **2c7c:0125 Quectel**.
5. [ ] `ls /dev/ttyUSB*` → expect **/dev/ttyUSB0 … /dev/ttyUSB3**.
⚠️ UNVERIFIED: voice audio over VirtualBox USB passthrough can crackle. It is fine for a first test; use a real mini PC for customers.

**Production (mini PC):** install Ubuntu 24.04, plug the modem in, then the same `lsusb` / `ls /dev/ttyUSB*` checks.

## Step 3 — Talk to the modem (AT commands)
Install a terminal program and open the **AT port** (ttyUSB2):
```bash
sudo apt install -y minicom
sudo minicom -D /dev/ttyUSB2 -b 115200
```
Type each command and press Enter. (To quit minicom: Ctrl+A, then X.)

| # | Type this | Expect | What it does |
|---|-----------|--------|--------------|
| 1 | `AT` | `OK` | modem answers |
| 2 | `ATI` | `Quectel EC25 … Revision: EC25EUX…` | right model (EUX) |
| 3 | `AT+CPIN?` | `+CPIN: READY` | SIM ok, no PIN. If it says `SIM PIN`, do step 1 again (or `AT+CLCK="SC",0,"<PIN>"`) |
| 4 | `AT+QCFG="ims",1` | `OK` | turn on VoLTE (IMS) |
| 5 | `AT+QCFG="ims"` | `+QCFG: "ims",1,1` | **1,1 = VoLTE on and registered.** `1,0` = on but not registered yet (wait 1 min after step 8 and ask again) |
| 6 | `AT+QCFG="usbcfg",0x2C7C,0x0125,1,1,1,1,1,0,1` | `OK` | USB ports + USB voice |
| 7 | `AT+QGPSCFG="outport","none"` | `OK` | stop GPS messages mixing into the voice port |
| 8 | `AT+CFUN=1,1` | `OK`, then the modem restarts (~20 s) | apply everything |

After the restart, open minicom again and check:
- [ ] `AT+QCFG="ims"` → `+QCFG: "ims",1,1`
- [ ] `AT+CSQ` → `+CSQ: 15..31,99` (signal; below 10 = move the antennas / box)
- [ ] `AT+COPS?` → shows **STC** and `,7` at the end (= 4G/LTE)
- [ ] ⚠️ UNVERIFIED: `AT+QNWINFO` → `"FDD LTE"` / `"TDD LTE"`.
- [ ] ⚠️ UNVERIFIED: the STC VoLTE profile. If `ims` stays `1,0`, try `AT+QMBNCFG="list"` and send the output to the AI (the modem may need the STC/"ROW_Commercial" firmware profile selected).

> Note on command 6: its last number turns on **USB audio (UAC)**. Nida's template uses the
> **serial voice port** (ttyUSB1), which works on the EC25 in either case according to the driver
> author. ⚠️ UNVERIFIED with STC: if calls connect but are silent, switch `quectel.conf` to the
> UAC lines (`quec_uac=1`, `alsadev=…`) as described in that file, and tell the AI.

## Step 4 — Fill in `.env` (on the machine that runs the SIM Box)
```
INTERNAL_API_TOKEN=<same long random text as the Nida server>
CALL_TRANSPORT=asterisk
CALL_HANDLER=echo                 # first test = echo; later "auto" (the AI agent)
SIMBOX_ARI_USER=nida
SIMBOX_ARI_PASSWORD=<another long random text>
SIMBOX_ARI_URL=http://simbox:8088/ari
SIMBOX_BOX_NAME=main
QUECTEL_DATA_PORT=/dev/ttyUSB2
QUECTEL_AUDIO_PORT=/dev/ttyUSB1
```

## Step 5 — Start it
Same computer as Nida (simplest for testing):
```bash
docker compose --profile simbox up -d --build
docker compose logs -f simbox      # Ctrl+C to stop watching
```
⚠️ UNVERIFIED: the first build compiles the modem driver (5–10 minutes). If it fails, send the last 50 lines of the log to the AI.

Check the modem inside Asterisk:
```bash
docker compose exec simbox asterisk -rx "quectel show devices"
```
- [ ] Expect a row `quectel0 … Free … STC`. (`Not connected` = wrong port names or modem not passed to Docker.)

## Step 6 — Manual call test (no AI)
```bash
docker compose exec simbox asterisk -rx "channel originate Quectel/quectel0/05XXXXXXXX application Playback tt-monkeys"
```
- [ ] Your mobile rings; when you answer you hear monkeys. ✅ = modem, SIM, VoLTE and audio all work.
- [ ] Call the SIM's number from your mobile: Asterisk logs "Nida inbound on quectel0" (it will be rejected until step 7 is done — that is expected).

## Step 7 — Connect it to Nida
1. [ ] Dashboard → **Phones** → **Add line**: Box = `main`, Device = `quectel0`, the SIM's number, direction **Both**, daily cap (start with **20**).
2. [ ] Within a minute the line shows **Online**, the signal bars and operator (sent by the SIM Box every 30 s).
3. [ ] **Echo test (outbound):** create a small campaign with only your own number (with consent) → Start. Your phone rings; say "ألو" and you hear yourself half a second later. The call appears under **Calls** with a stereo recording.
4. [ ] **Echo test (inbound):** call the SIM from your mobile → it answers and echoes you.
5. [ ] **Stop All** on Home → the live call ends at once; new incoming calls are rejected until you resume.
6. [ ] **AI agent on the phone:** create an agent in Agent Studio (and add your AI keys), set `CALL_HANDLER=auto`, restart (`docker compose up -d`), and repeat 3–4. On calls you receive from Nida the AI waits for you to say "ألو" first; when you call the SIM it greets you at once. Interrupt it while it talks: it should stop at once.
7. [ ] **Busy vs no answer** ⚠️ (untested on hardware): call a number that rejects the call → the call shows **Busy**; a number that just rings → **No answer**. This uses the `[nida-hangup]` dialplan handler; if both still show "No answer", send the AI the Asterisk console output of one call.

## Step 8 — Production (SIM Box at the office, Nida in the cloud)
- Install **Tailscale** on both machines (free, private network, no open ports).
- On the Nida server `.env`: `AUDIOSOCKET_BIND=<Nida server Tailscale IP>`, and `SIMBOX_ARI_URL=http://<SIM Box Tailscale IP>:8088/ari`.
- On the SIM Box: run only the simbox service with `NIDA_VOICE_HOST=<server Tailscale IP>:9092`, `NIDA_VOICE_HTTP=http://<server Tailscale IP>:8100` and `API_INTERNAL_URL=http://<server Tailscale IP>:8000`, and change the ARI port line in docker-compose to the SIM Box's Tailscale IP.
- ⚠️ UNVERIFIED: this split setup needs ports 8000/8100 reachable on the Tailscale IP of the server (they are bound to 127.0.0.1 by default). The AI will add a ready-made `docker-compose.simbox.yml` for this when you get there.

## Step 9 — Line protection (automatic; nothing to install)
These run by themselves once the box reports in. You find them on the **Phones** screen.
- **Missed calls:** if someone calls a SIM and nobody answers (the line is "calling only", the AI could not
  pick up, or the caller hung up first), the AI calls them back within a minute, within your calling hours.
  If the Nida server is down when they call, the SIM Box reports the missed call to the API by itself
  (dialplan `[quectel-incoming]`, label `missed`). ⚠️ UNVERIFIED on the real modem: call the SIM while the
  voice-worker is stopped (`docker compose stop voice-worker`) and check that the call shows under **Calls**
  as missed; start it again and the AI rings you back.
- **SIM rest:** a SIM whose recent calls are rarely answered rests (default: below 25 % over the last 30
  calls, at least 15 calls, rest 12 hours). The card shows "Resting until …" and an admin can press **Wake now**.
- **Watchdog:** every minute it checks the calling service, the SIM Box report and each modem. A modem that
  is offline / not registered / without VoLTE gets restarted through the SIM Box gateway (the same small
  server on port **8089** that sends SMS: `POST /modem/restart`, first `quectel restart now <device>`, then
  `quectel reset <device>`, at most 3 times, 10 minutes apart). ⚠️ UNVERIFIED on a real EC25: after the
  first real call works, unplug the antenna for 3 minutes, plug it back and send the AI the watchdog card text
  and `docker compose logs simbox | grep modem`.
- You get **one** alert per problem (in the bell, and by WhatsApp / email to the numbers you set under
  **Line protection**), and a quiet "back to normal" note when it clears.

## Good to know
- One modem = **one call at a time**. Warm transfer to a human needs a **second modem** (one line holds the customer, the other calls your team member).
- Keep daily caps low at first (20–50 per SIM) and use rest periods: carriers may block SIMs that make many automated calls. Check the legal position of GSM gateways in Saudi Arabia (CST) before selling this.
- Port **8088** (ARI) and **9092** (AudioSocket) must never be open to the internet.
