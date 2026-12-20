// HTTP layer of the WhatsApp QR bridge. Only the Nida API calls it (X-Internal-Token).
//
//   GET    /health                       -> { ok, sessions }
//   POST   /sessions/:company/start      -> { status, qr, phone, name }   (start linking, returns a QR)
//   GET    /sessions/:company            -> { status, qr, phone, name }   (poll until "connected")
//   POST   /sessions/:company/send       { to, text } -> { id }          (409 when not linked)
//   DELETE /sessions/:company            -> { ok }                         (log out, forget the session)
//
// The session manager is injected, so this file is tested without WhatsApp.
import http from "node:http";
import { timingSafeEqual } from "node:crypto";

const COMPANY = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function send(res, code, body) {
  const data = JSON.stringify(body);
  res.writeHead(code, { "content-type": "application/json", "content-length": Buffer.byteLength(data) });
  res.end(data);
}

function tokenOk(given, expected) {
  if (!expected) return false; // no token configured = refuse everything
  const a = Buffer.from(String(given || ""));
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

function readJson(req, max) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on("data", (c) => {
      size += c.length; // keep draining a too-large body so the client still gets the 413 answer
      if (size <= max) chunks.push(c);
    });
    req.on("end", () => {
      if (size > max) return reject(Object.assign(new Error("too_large"), { status: 413 }));
      if (!chunks.length) return resolve({});
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString("utf8")));
      } catch {
        reject(Object.assign(new Error("bad_json"), { status: 400 }));
      }
    });
    req.on("error", reject);
  });
}

export function createServer({ manager, token, maxBody = 64 * 1024, log = console }) {
  return http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://bridge");
    const parts = url.pathname.split("/").filter(Boolean);
    try {
      if (req.method === "GET" && url.pathname === "/health") return send(res, 200, { ok: true, sessions: manager.count() });
      if (!tokenOk(req.headers["x-internal-token"], token)) return send(res, 401, { error: "bad_internal_token" });
      if (parts[0] !== "sessions" || !parts[1]) return send(res, 404, { error: "not_found" });
      const company = parts[1];
      if (!COMPANY.test(company)) return send(res, 400, { error: "bad_company" });
      const action = parts[2] || "";

      if (req.method === "POST" && action === "start" && parts.length === 3) return send(res, 200, await manager.start(company));
      if (req.method === "GET" && parts.length === 2) return send(res, 200, manager.status(company));
      if (req.method === "DELETE" && parts.length === 2) {
        await manager.logout(company);
        return send(res, 200, { ok: true });
      }
      if (req.method === "POST" && action === "send" && parts.length === 3) {
        const body = await readJson(req, maxBody);
        const to = String(body.to || "").replace(/\D/g, "");
        const text = String(body.text || "");
        if (to.length < 7 || to.length > 15) return send(res, 400, { error: "bad_number" });
        if (!text.trim()) return send(res, 400, { error: "empty_message" });
        if (manager.status(company).status !== "connected") return send(res, 409, { error: "not_linked" });
        const id = await manager.sendText(company, to, text.slice(0, 4096));
        return send(res, 200, { id });
      }
      return send(res, 404, { error: "not_found" });
    } catch (err) {
      const status = err && err.status ? err.status : 502;
      if (status >= 500) log.error?.(`wa-bridge ${req.method} ${url.pathname}: ${err && err.message}`);
      return send(res, status, { error: err && err.status ? err.message : "bridge_error" });
    }
  });
}
