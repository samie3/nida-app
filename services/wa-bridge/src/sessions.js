// One WhatsApp Web session per company, made with Baileys (MIT). Credentials live in
// DATA_DIR/<company>/ (a Docker volume), so a restart keeps the phone linked.
import { mkdir, readdir, rm, stat } from "node:fs/promises";
import path from "node:path";
import QRCode from "qrcode";
import makeWASocket, { Browsers, DisconnectReason, useMultiFileAuthState } from "@whiskeysockets/baileys";

const silent = { level: "silent", trace() {}, debug() {}, info() {}, warn() {}, error() {}, fatal() {}, child() { return silent; } };

function phoneOf(jid) {
  // "966501234567:12@s.whatsapp.net" -> "966501234567"
  const m = /^(\d+)(?::\d+)?@s\.whatsapp\.net$/.exec(jid || "");
  return m ? m[1] : "";
}

function textOf(message) {
  if (!message) return { text: "", media: null };
  const inner = message.ephemeralMessage?.message || message.viewOnceMessage?.message || message;
  if (inner.conversation) return { text: inner.conversation, media: null };
  if (inner.extendedTextMessage) return { text: inner.extendedTextMessage.text || "", media: null };
  if (inner.buttonsResponseMessage) return { text: inner.buttonsResponseMessage.selectedDisplayText || "", media: null };
  if (inner.listResponseMessage) return { text: inner.listResponseMessage.title || "", media: null };
  for (const [key, media] of [
    ["audioMessage", "audio"],
    ["imageMessage", "image"],
    ["videoMessage", "video"],
    ["documentMessage", "document"],
    ["stickerMessage", "sticker"],
  ])
    if (inner[key]) return { text: inner[key].caption || "", media };
  return { text: "", media: null };
}

export { phoneOf, textOf };

export class SessionManager {
  /**
   * @param {{ dataDir: string, notify: (path: string, body: object) => Promise<void>, log?: Console }} opts
   */
  constructor({ dataDir, notify, log = console }) {
    this.dataDir = dataDir;
    this.notify = notify;
    this.log = log;
    this.sessions = new Map(); // company -> { sock, status, qr, phone, name, retries }
  }

  count() {
    return [...this.sessions.values()].filter((s) => s.status === "connected").length;
  }

  status(company) {
    const s = this.sessions.get(company);
    if (!s) return { status: "disconnected", qr: null, phone: "", name: "" };
    return { status: s.status, qr: s.status === "qr" ? s.qr : null, phone: s.phone || "", name: s.name || "" };
  }

  /** Re-open every session that was linked before the bridge restarted. */
  async restore() {
    await mkdir(this.dataDir, { recursive: true });
    for (const company of await readdir(this.dataDir)) {
      try {
        await stat(path.join(this.dataDir, company, "creds.json"));
        await this.open(company);
      } catch {
        /* not a linked session */
      }
    }
  }

  async start(company) {
    const s = this.sessions.get(company);
    if (!s || s.status === "disconnected") await this.open(company);
    // Give Baileys a moment to produce the first QR so the first answer already shows it.
    for (let i = 0; i < 30; i++) {
      const cur = this.status(company);
      if (cur.status !== "connecting") return cur;
      await new Promise((r) => setTimeout(r, 200));
    }
    return this.status(company);
  }

  async open(company) {
    const old = this.sessions.get(company);
    old?.sock?.end?.(undefined);
    const dir = path.join(this.dataDir, company);
    await mkdir(dir, { recursive: true });
    const { state, saveCreds } = await useMultiFileAuthState(dir);
    const entry = { sock: null, status: "connecting", qr: null, phone: "", name: "", retries: old?.retries || 0 };
    this.sessions.set(company, entry);
    const sock = makeWASocket({
      auth: state,
      logger: silent,
      browser: Browsers.appropriate("Chrome"),
      markOnlineOnConnect: false,
      syncFullHistory: false,
    });
    entry.sock = sock;
    sock.ev.on("creds.update", saveCreds);
    sock.ev.on("connection.update", async (u) => {
      if (this.sessions.get(company) !== entry) return; // replaced by a newer socket
      if (u.qr) {
        // Draw the picture first: "qr" without a picture made the first answer show no code.
        const picture = await QRCode.toDataURL(u.qr, { margin: 1, width: 320 });
        if (this.sessions.get(company) !== entry || entry.status === "connected") return;
        entry.qr = picture;
        entry.status = "qr";
      }
      if (u.connection === "open") {
        entry.status = "connected";
        entry.qr = null;
        entry.retries = 0;
        entry.phone = phoneOf(sock.user?.id);
        entry.name = sock.user?.name || "";
        await this.notify("/internal/wa-bridge/status", { company, status: "connected", phone: entry.phone });
      }
      if (u.connection === "close") {
        const code = u.lastDisconnect?.error?.output?.statusCode;
        const wasLinked = Boolean(state.creds?.registered || state.creds?.me);
        if (code === DisconnectReason.loggedOut) {
          entry.status = "disconnected";
          this.sessions.delete(company);
          await rm(dir, { recursive: true, force: true });
          await this.notify("/internal/wa-bridge/status", { company, status: "logged_out" });
        } else if (code === DisconnectReason.connectionReplaced) {
          entry.status = "disconnected";
          await this.notify("/internal/wa-bridge/status", { company, status: "disconnected" });
        } else if (code === DisconnectReason.restartRequired || (wasLinked && entry.retries < 8)) {
          // Normal right after scanning the QR, or a dropped connection: reopen with backoff.
          entry.retries += 1;
          entry.status = "connecting";
          setTimeout(() => this.open(company).catch((e) => this.log.error?.(e)), Math.min(30000, 1000 * 2 ** entry.retries));
        } else {
          // The QR expired unscanned, or we gave up: the owner presses "Link" again.
          entry.status = "disconnected";
          entry.qr = null;
          if (wasLinked) await this.notify("/internal/wa-bridge/status", { company, status: "disconnected" });
        }
      }
    });
    sock.ev.on("messages.upsert", async ({ messages, type }) => {
      if (type !== "notify") return;
      for (const m of messages) {
        const key = m.key || {};
        if (key.fromMe) continue;
        const jid = [key.remoteJid, key.remoteJidAlt].find((j) => phoneOf(j));
        if (!jid) continue; // groups, status updates, or a hidden number
        const { text, media } = textOf(m.message);
        if (!text && !media) continue;
        await this.notify("/internal/wa-bridge/inbound", {
          company,
          id: key.id || "",
          from: phoneOf(jid),
          name: m.pushName || "",
          text,
          media,
          timestamp: Number(m.messageTimestamp) || undefined,
        });
      }
    });
    return entry;
  }

  async sendText(company, to, text) {
    const s = this.sessions.get(company);
    if (!s || s.status !== "connected") throw Object.assign(new Error("not_linked"), { status: 409 });
    const res = await s.sock.sendMessage(`${to}@s.whatsapp.net`, { text });
    return res?.key?.id || "";
  }

  async logout(company) {
    const s = this.sessions.get(company);
    this.sessions.delete(company);
    try {
      await s?.sock?.logout();
    } catch {
      s?.sock?.end?.(undefined);
    }
    await rm(path.join(this.dataDir, company), { recursive: true, force: true });
  }
}
