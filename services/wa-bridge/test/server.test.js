import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "../src/server.js";
import { phoneOf, textOf } from "../src/sessions.js";

const TOKEN = "t0ken";
const CO = "0b8f3c6e-1d2a-4c5b-9e7f-112233445566";

class FakeManager {
  constructor() {
    this.state = new Map();
    this.sent = [];
  }
  count() {
    return [...this.state.values()].filter((s) => s.status === "connected").length;
  }
  status(c) {
    return this.state.get(c) || { status: "disconnected", qr: null, phone: "", name: "" };
  }
  async start(c) {
    const s = { status: "qr", qr: "data:image/png;base64,AAA", phone: "", name: "" };
    this.state.set(c, s);
    return s;
  }
  async sendText(c, to, text) {
    this.sent.push({ c, to, text });
    return "3EB0FAKE";
  }
  async logout(c) {
    this.state.delete(c);
  }
}

let server, base, mgr;
before(async () => {
  mgr = new FakeManager();
  server = createServer({ manager: mgr, token: TOKEN, log: { error() {} } });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  base = `http://127.0.0.1:${server.address().port}`;
});
after(() => server.close());

const call = (method, path, body, token = TOKEN) =>
  fetch(base + path, {
    method,
    headers: { "x-internal-token": token, "content-type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });

test("health needs no token", async () => {
  const r = await fetch(`${base}/health`);
  assert.equal(r.status, 200);
  assert.deepEqual(await r.json(), { ok: true, sessions: 0 });
});

test("every other route needs the internal token", async () => {
  assert.equal((await call("GET", `/sessions/${CO}`, null, "wrong")).status, 401);
  assert.equal((await call("GET", `/sessions/${CO}`, null, "")).status, 401);
});

test("company must be a uuid (no path tricks)", async () => {
  assert.equal((await call("GET", "/sessions/..%2Fetc")).status, 400);
  assert.equal((await call("GET", "/nope")).status, 404);
});

test("start returns a QR, status polls it, send needs a linked phone, delete logs out", async () => {
  let r = await call("POST", `/sessions/${CO}/start`);
  assert.equal(r.status, 200);
  assert.equal((await r.json()).status, "qr");
  assert.equal((await (await call("GET", `/sessions/${CO}`)).json()).qr, "data:image/png;base64,AAA");
  r = await call("POST", `/sessions/${CO}/send`, { to: "+966 50 123 4567", text: "hi" });
  assert.equal(r.status, 409);
  mgr.state.set(CO, { status: "connected", qr: null, phone: "966500000001", name: "Clinic" });
  r = await call("POST", `/sessions/${CO}/send`, { to: "+966 50 123 4567", text: "مرحبا" });
  assert.equal(r.status, 200);
  assert.deepEqual(await r.json(), { id: "3EB0FAKE" });
  assert.deepEqual(mgr.sent.at(-1), { c: CO, to: "966501234567", text: "مرحبا" });
  assert.equal((await call("POST", `/sessions/${CO}/send`, { to: "12", text: "x" })).status, 400);
  assert.equal((await call("POST", `/sessions/${CO}/send`, { to: "966501234567", text: " " })).status, 400);
  assert.equal((await call("DELETE", `/sessions/${CO}`)).status, 200);
  assert.equal((await (await call("GET", `/sessions/${CO}`)).json()).status, "disconnected");
});

test("bad json and huge bodies are refused", async () => {
  mgr.state.set(CO, { status: "connected" });
  const r = await fetch(`${base}/sessions/${CO}/send`, { method: "POST", headers: { "x-internal-token": TOKEN }, body: "{nope" });
  assert.equal(r.status, 400);
  const big = await call("POST", `/sessions/${CO}/send`, { to: "966501234567", text: "x".repeat(70000) });
  assert.equal(big.status, 413);
});

test("helpers read phone numbers and message text", () => {
  assert.equal(phoneOf("966501234567:12@s.whatsapp.net"), "966501234567");
  assert.equal(phoneOf("1203630@g.us"), "");
  assert.equal(phoneOf("12345@lid"), "");
  assert.deepEqual(textOf({ conversation: "hi" }), { text: "hi", media: null });
  assert.deepEqual(textOf({ extendedTextMessage: { text: "link" } }), { text: "link", media: null });
  assert.deepEqual(textOf({ imageMessage: { caption: "pic" } }), { text: "pic", media: "image" });
  assert.deepEqual(textOf({ audioMessage: {} }), { text: "", media: "audio" });
});
