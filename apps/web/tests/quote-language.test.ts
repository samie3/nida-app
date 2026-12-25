import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { normalizeQuoteLanguage, QUOTE_LANGUAGES, QUOTE_SETTINGS_PATH, quoteLanguageBody } from "../src/lib/quote-language.ts";

const msgs = (l: string) => JSON.parse(readFileSync(new URL(`../messages/${l}.json`, import.meta.url), "utf8"));

test("quote language options and save target match the API", () => {
  assert.deepEqual([...QUOTE_LANGUAGES], ["auto", "ar", "en"]);
  assert.equal(QUOTE_SETTINGS_PATH, "/api/v1/customer-care/settings");
  assert.deepEqual(quoteLanguageBody("ar"), { quote_language: "ar" });
});

test("unknown values read as auto, like the API", () => {
  assert.equal(normalizeQuoteLanguage("en"), "en");
  assert.equal(normalizeQuoteLanguage(" AR "), "ar");
  assert.equal(normalizeQuoteLanguage("fr"), "auto");
  assert.equal(normalizeQuoteLanguage(undefined), "auto");
  assert.equal(normalizeQuoteLanguage(null), "auto");
});

test("labels: pure Arabic on /ar, English on /en, with tooltip and toast text", () => {
  const ar = msgs("ar").settings.company;
  const en = msgs("en").settings.company;
  assert.deepEqual(ar.quoteLanguageOptions, { auto: "تلقائي", ar: "عربي", en: "إنجليزي" });
  assert.deepEqual(en.quoteLanguageOptions, { auto: "Automatic", ar: "Arabic", en: "English" });
  for (const k of ["quoteLanguage", "quoteLanguageTip", "quoteLanguageSaved"]) {
    assert.ok(en[k] && /^[\x20-\x7E]+$/.test(en[k]), `en ${k}`);
    assert.ok(ar[k] && !/[A-Za-z]/.test(ar[k]), `ar ${k} has Latin letters`);
  }
});
