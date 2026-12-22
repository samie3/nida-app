import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

/** Every UI string must exist in both Arabic and English. */
function keys(obj: Record<string, unknown>, prefix = ""): string[] {
  return Object.entries(obj).flatMap(([k, v]) =>
    v && typeof v === "object" ? keys(v as Record<string, unknown>, `${prefix}${k}.`) : [`${prefix}${k}`],
  );
}

const read = (f: string) => JSON.parse(readFileSync(new URL(`../messages/${f}.json`, import.meta.url), "utf8"));
/** Message files per area (merged at runtime in src/i18n/request.ts). */
const FILES = ["", "site/", "account/", "platform/", "phase3/", "google/", "smart/", "telephony/", "ux/", "simbox/", "sync/", "intg/", "ui/", "social/"];
const deepMerge = (a: Record<string, unknown>, b: Record<string, unknown>): Record<string, unknown> => {
  const out: Record<string, unknown> = { ...a };
  for (const [k, v] of Object.entries(b)) {
    const cur = out[k];
    out[k] =
      v && typeof v === "object" && cur && typeof cur === "object"
        ? deepMerge(cur as Record<string, unknown>, v as Record<string, unknown>)
        : v;
  }
  return out;
};
const load = (l: string) => FILES.map((dir) => read(`${dir}${l}`)).reduce(deepMerge, {});

test("each area file has the same keys in ar and en", () => {
  for (const dir of FILES) {
    const ar = new Set(keys(read(`${dir}ar`)));
    const en = new Set(keys(read(`${dir}en`)));
    assert.deepEqual([...ar].filter((k) => !en.has(k)), [], `${dir}: missing in en`);
    assert.deepEqual([...en].filter((k) => !ar.has(k)), [], `${dir}: missing in ar`);
  }
});

test("ar and en have the same message keys", () => {
  const ar = new Set(keys(load("ar")));
  const en = new Set(keys(load("en")));
  assert.deepEqual([...ar].filter((k) => !en.has(k)), [], "missing in en");
  assert.deepEqual([...en].filter((k) => !ar.has(k)), [], "missing in ar");
});

test("no empty strings", () => {
  for (const l of ["ar", "en"]) {
    for (const k of keys(load(l))) {
      const v = k.split(".").reduce((o: any, p) => o[p], load(l)); // eslint-disable-line @typescript-eslint/no-explicit-any
      assert.ok(String(v).trim().length > 0, `${l}:${k} is empty`);
    }
  }
});

test("the product name is never hard-coded in messages (it comes from src/config/brand.ts)", () => {
  for (const l of ["ar", "en"]) {
    for (const dir of FILES) {
      const raw = readFileSync(new URL(`../messages/${dir}${l}.json`, import.meta.url), "utf8");
      const appName = /"appName":\s*"[^"]*"/g;
      assert.ok(!/Nida|نداء/.test(raw.replace(appName, "")), `${dir}${l}.json hard-codes the brand name; use {brand}`);
    }
  }
});

test("every message is valid ICU and formats in its own language", async () => {
  const { IntlMessageFormat } = await import("intl-messageformat");
  for (const l of ["ar", "en"]) {
    const all = load(l);
    for (const k of keys(all)) {
      const v = k.split(".").reduce((o: any, p) => o[p], all); // eslint-disable-line @typescript-eslint/no-explicit-any
      assert.doesNotThrow(() => new IntlMessageFormat(String(v), l), `${l}:${k} is not valid ICU`);
    }
  }
});

test("no message key contains a dot (next-intl uses dots for nesting)", () => {
  const walk = (obj: Record<string, unknown>, path: string) => {
    for (const [k, v] of Object.entries(obj)) {
      assert.ok(!k.includes("."), `${path}${k} has a "." in its key`);
      if (v && typeof v === "object") walk(v as Record<string, unknown>, `${path}${k}/`);
    }
  };
  for (const l of ["ar", "en"]) for (const dir of FILES) walk(read(`${dir}${l}`), `${dir}${l}:`);
});
