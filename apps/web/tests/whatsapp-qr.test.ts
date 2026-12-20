import { test } from "node:test";
import assert from "node:assert/strict";
import { nextQrState, QR_POLL_MS, type QrState } from "../src/lib/whatsapp-qr.ts";
import { syncFix } from "../src/lib/sync.ts";

const s = (status: QrState["status"], qr: string | null = null): QrState => ({ available: true, status, qr, phone: "", name: "" });

test("a poll between two QR codes keeps the last code on screen", () => {
  assert.equal(nextQrState(s("qr", "data:a"), s("qr", null)).qr, "data:a");
  assert.equal(nextQrState(s("qr", "data:a"), s("qr", "data:b")).qr, "data:b");
  assert.equal(nextQrState(s("qr", "data:a"), s("connected")).status, "connected");
  assert.equal(nextQrState(null, s("disconnected")).status, "disconnected");
  assert.ok(QR_POLL_MS <= 2500, "the code must refresh about every 2 s");
});

test("every sync problem opens a fix", () => {
  const up = { online_url: "https://n.example", render_env_url: "https://dashboard.render.com/web/srv-1/env", can_run: true };
  assert.deepEqual(syncFix("peer_unreachable", up), { kind: "external", href: "https://n.example", label: "openOnline" });
  assert.equal(syncFix("bad_token", up).kind, "external");
  assert.deepEqual(syncFix("rows_push", up), { kind: "sync", label: "syncNow" });
  assert.equal(syncFix("first_copy_needed", up).kind, "help");
  const none = { online_url: "", render_env_url: "", can_run: false };
  for (const code of ["peer_unreachable", "bad_token", "rows_pull", "pc_quiet", "sync_off", "whatever"]) assert.equal(syncFix(code, none).kind, "help");
});
