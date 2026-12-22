import { test } from "node:test";
import assert from "node:assert/strict";
import { allOff, keysHref, nextStep, parseKeywords, quietValid, reasonKey, type SocialAccount } from "../src/lib/social.ts";

const acc = (o: Partial<SocialAccount>): SocialAccount => ({
  platform: "instagram", status: "not_connected", handle: "", via: "api", keys_ready: false, keys_source: "",
  app_id: "", last_error: null, connected_at: null, capabilities: { dm: true, comments: true }, redirect_uri: "", ...o,
});

test("keywords split on English and Arabic commas and new lines, unique", () => {
  assert.deepEqual(parseKeywords("السعر، بكم,price\nprice ,  "), ["السعر", "بكم", "price"]);
  assert.deepEqual(parseKeywords(""), []);
});

test("missing keys point to the exact settings field", () => {
  assert.equal(keysHref("x"), "/settings?tab=social#social-keys-x");
});

test("account next step", () => {
  assert.equal(nextStep(acc({})), "keys");
  assert.equal(nextStep(acc({ keys_ready: true })), "connect");
  assert.equal(nextStep(acc({ keys_ready: true, status: "error" })), "reconnect");
  assert.equal(nextStep(acc({ status: "connected" })), "ready");
  assert.equal(nextStep(acc({ platform: "whatsapp" })), "whatsapp");
  assert.equal(nextStep(acc({ platform: "whatsapp", status: "connected" })), "ready");
});

test("quiet hours", () => {
  assert.ok(quietValid("", ""));
  assert.ok(quietValid("22:00", "08:00"));
  assert.ok(!quietValid("22:00", ""));
  assert.ok(!quietValid("9pm", "08:00"));
  assert.ok(!quietValid("08:00", "08:00"));
});

test("everything off by default is detected; unknown reasons read as other", () => {
  const off = { instagram: false, x: false, tiktok: false, whatsapp: false };
  assert.ok(allOff({ dm_auto_reply: off, auto_comment: off }));
  assert.ok(!allOff({ dm_auto_reply: { ...off, x: true }, auto_comment: off }));
  assert.equal(reasonKey("daily_cap"), "daily_cap");
  assert.equal(reasonKey("weird"), "other");
});
