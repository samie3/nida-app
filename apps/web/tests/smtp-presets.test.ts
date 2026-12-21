import { test } from "node:test";
import assert from "node:assert/strict";
import { cleanPassword, guessPreset, presetById, securityFor, smtpConfig, switchedSecurity, type SmtpForm } from "../src/components/integrations/smtp-presets.ts";

const form = (over: Partial<SmtpForm> = {}): SmtpForm => ({ preset: "gmail", email: "a@gmail.com", fromName: "", fromAddress: "", host: "", port: "", security: "", ...over });

test("each preset fills server, port and security", () => {
  assert.deepEqual(smtpConfig(form()), { host: "smtp.gmail.com", port: "587", security: "starttls", username: "a@gmail.com", from_address: "a@gmail.com", from_name: "" });
  assert.equal(smtpConfig(form({ preset: "hostinger", email: "info@co.sa" })).port, "465");
  assert.equal(smtpConfig(form({ preset: "hostinger", email: "info@co.sa" })).security, "ssl");
  assert.equal(smtpConfig(form({ preset: "outlook" })).host, "smtp.office365.com");
  // custom: the typed server is used, security follows the port
  const c = smtpConfig(form({ preset: "custom", host: " mail.co.sa ", port: "465" }));
  assert.equal(c.host, "mail.co.sa");
  assert.equal(c.security, "ssl");
  assert.equal(presetById("custom").host, "");
});

test("the email address picks the preset for personal domains only", () => {
  assert.equal(guessPreset("x@gmail.com"), "gmail");
  assert.equal(guessPreset("x@Hotmail.com"), "outlook");
  assert.equal(guessPreset("x@company.sa"), null);
});

test("App Password spaces are dropped, other passwords kept", () => {
  assert.equal(cleanPassword("abcd efgh ijkl mnop"), "abcdefghijklmnop");
  assert.equal(cleanPassword(" my pass word "), "my pass word");
  assert.equal(securityFor(465), "ssl");
  assert.equal(securityFor(2525), "starttls");
});

test("a TLS failure offers the other mode; standard ports follow it, custom ports stay", () => {
  assert.deepEqual(switchedSecurity({ port: "465", security: "ssl" }), { security: "starttls", port: "587" });
  assert.deepEqual(switchedSecurity({ port: "587", security: "starttls" }), { security: "ssl", port: "465" });
  assert.deepEqual(switchedSecurity({ port: "2525", security: "ssl" }), { security: "starttls", port: "2525" });
});
