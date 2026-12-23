import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { validityKey } from "../src/lib/validity.ts";

const none = { valueMissing: false, customError: false, typeMismatch: false, tooShort: false, tooLong: false, rangeUnderflow: false, rangeOverflow: false, badInput: false, patternMismatch: false };
const field = (state: Partial<typeof none>, type = "text", tagName = "INPUT") => ({ validity: { ...none, ...state }, type, tagName });

test("a required field holding only spaces reads as empty", () => {
  assert.deepEqual(validityKey(field({ customError: true })), { key: "required" });
});

test("required fields get a message that fits the control", () => {
  assert.deepEqual(validityKey(field({ valueMissing: true })), { key: "required" });
  assert.deepEqual(validityKey(field({ valueMissing: true }, "checkbox")), { key: "check" });
  assert.deepEqual(validityKey(field({ valueMissing: true }, "select-one", "SELECT")), { key: "choose" });
  assert.deepEqual(validityKey(field({ valueMissing: true }, "file")), { key: "file" });
});

test("format, length and range problems name their limit", () => {
  assert.deepEqual(validityKey(field({ typeMismatch: true }, "email")), { key: "email" });
  assert.deepEqual(validityKey(field({ typeMismatch: true }, "url")), { key: "url" });
  assert.deepEqual(validityKey(field({ tooShort: true })), { key: "tooShort", arg: "minLength" });
  assert.deepEqual(validityKey(field({ rangeOverflow: true }, "number")), { key: "max", arg: "max" });
  assert.deepEqual(validityKey(field({ badInput: true }, "number")), { key: "number" });
  assert.deepEqual(validityKey(field({ patternMismatch: true })), { key: "pattern" });
});

test("every validation key has an Arabic and an English message", () => {
  const keys = ["required", "check", "choose", "file", "email", "url", "tooShort", "tooLong", "min", "max", "number", "format", "pattern"];
  for (const l of ["ar", "en"]) {
    const m = JSON.parse(readFileSync(new URL(`../messages/ui/${l}.json`, import.meta.url), "utf8")).validation;
    for (const k of keys) assert.ok(m[k], `${l}: validation.${k}`);
  }
});
