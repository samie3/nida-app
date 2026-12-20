import { test } from "node:test";
import assert from "node:assert/strict";
import { asciiDigits, formatPhone, parsePhone, typingValue } from "../src/lib/phone.ts";

const SA = "+966501234567";

test("plain Saudi formats read as the same number with nothing to fix", () => {
  for (const raw of ["0501234567", "050 123 4567", "050-123-4567", "(050) 123 4567", "966501234567", "+966501234567", "+966 50 123 4567", "00966501234567", "tel:+966501234567", "\u200f+966 50 123 4567"]) {
    const r = parsePhone(raw);
    assert.equal(r.e164, SA, raw);
    assert.deepEqual(r.fixes, [], raw);
  }
});

test("repairs are reported", () => {
  const cases: [string, string][] = [
    ["501234567", "missing_zero"],
    ["501234567.0", "missing_zero"],
    ["+966 0501234567", "trunk_zero"],
    ["9660501234567", "trunk_zero"],
    ["٠٥٠١٢٣٤٥٦٧", "digits"],
    ["۰۵۰۱۲۳۴۵۶۷", "digits"],
    ["０５０１２３４５６７", "digits"],
    ["0501234567 جوال", "junk"],
    ["0501234567 / 0551112222", "several"],
  ];
  for (const [raw, fix] of cases) {
    const r = parsePhone(raw);
    assert.equal(r.e164, SA, raw);
    assert.ok(r.fixes.includes(fix as never), `${raw}: ${r.fixes}`);
  }
});

test("invalid values", () => {
  for (const raw of ["", "123", "05012", "05012345678", "hello", "0601234567"]) assert.equal(parsePhone(raw).e164, null, raw);
  assert.equal(parsePhone(null).e164, null);
});

test("landlines, other countries and regions", () => {
  assert.equal(parsePhone("0112345678").e164, "+966112345678");
  assert.equal(parsePhone("+14155550100").e164, "+14155550100");
  assert.equal(parsePhone("0501234567", "AE").e164, "+971501234567");
  assert.equal(parsePhone("4155550100", "US").e164, "+14155550100");
  assert.deepEqual(parsePhone("4155550100", "US").fixes, []);
});

test("formatting and typing helpers", () => {
  assert.equal(formatPhone(SA), "+966 50 123 4567");
  assert.equal(formatPhone("+966112345678"), "+966 11 234 5678");
  assert.equal(formatPhone("+971501234567"), "+971 501234567");
  assert.equal(formatPhone(null), "");
  assert.equal(asciiDigits("٠٥٠"), "050");
  assert.equal(typingValue("٠٥٠ abc-1+2"), "050 -12");
});
