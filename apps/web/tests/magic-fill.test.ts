import { test } from "node:test";
import assert from "node:assert/strict";
import { applyMagic, inputKind, joinList, magicErrorFix, productsToSave, type MagicFields } from "../src/lib/magic-fill.ts";

const empty: MagicFields = { name: "", description: "", phone: "", website: "", locations: [], hours: {}, tone: "" };

test("the box knows what was pasted (icon + loading text)", () => {
  assert.equal(inputKind(""), "empty");
  assert.equal(inputKind("https://maps.app.goo.gl/AbC123"), "maps");
  assert.equal(inputKind("شوف https://maps.app.goo.gl/AbC123"), "maps");
  assert.equal(inputKind("https://www.google.com/maps/place/X/@1,2,3z"), "maps");
  assert.equal(inputKind("https://goo.gl/maps/xyz"), "maps");
  assert.equal(inputKind("https://www.google.com/search?q=x"), "website");
  assert.equal(inputKind("https://instagram.com/albaik"), "social");
  assert.equal(inputKind("albaik.com"), "website");
  assert.equal(inputKind("مطعم مندي في الرياض"), "text");
  assert.equal(inputKind("@albaik"), "text");
});

test("found values fill the form; empty ones never wipe what the user typed", () => {
  const form = { name: "My shop", description: "typed by me", tone: "", website: "", phone: "", hours: {}, locations: [] as string[] };
  const { next, changed } = applyMagic(form, {
    ...empty,
    name: "مطعم البيت",
    phone: "+966112345678",
    hours: { sun: ["12:00", "23:00"], mon: null },
    locations: ["الرياض"],
  });
  assert.equal(next.name, "مطعم البيت");
  assert.equal(next.description, "typed by me");
  assert.equal(next.phone, "+966112345678");
  assert.deepEqual(next.hours, { sun: ["12:00", "23:00"], mon: null });
  assert.deepEqual(changed.sort(), ["hours", "locations", "name", "phone"]);
  assert.deepEqual(form.name, "My shop", "the original form object is not mutated");
});

test("same value is not counted as a change; fields the form lacks are skipped", () => {
  const { next, changed } = applyMagic({ name: "X", website: "https://x.sa/" }, { ...empty, name: "X", website: "https://x.sa/", tone: "ودود" });
  assert.deepEqual(changed, []);
  assert.equal("tone" in next, false);
});

test("every error offers a fix", () => {
  assert.equal(magicErrorFix("magic_fill_bad_link"), "edit");
  assert.equal(magicErrorFix("magic_fill_blocked"), "edit");
  assert.equal(magicErrorFix("magic_fill_social_wall"), "edit");
  assert.equal(magicErrorFix("magic_fill_nothing"), "words");
  assert.equal(magicErrorFix("magic_fill_unreachable"), "words");
  assert.equal(magicErrorFix("magic_fill_busy"), "retry");
  assert.equal(magicErrorFix("error"), "retry");
});

test("only ticked products are saved, with numeric prices", () => {
  const items = productsToSave(
    [
      { name: "كبسة", description: "مع رز", price_sar: "55.00" },
      { name: "مندي", description: "", price_sar: null },
      { name: "  ", description: "", price_sar: null },
    ],
    new Set([0, 2]),
  );
  assert.deepEqual(items, [{ name: "كبسة", description: "مع رز", price_sar: 55 }]);
});

test("branches join with the right comma", () => {
  assert.equal(joinList(["الرياض", "جدة"], "ar"), "الرياض، جدة");
  assert.equal(joinList(["Riyadh", "Jeddah"], "en"), "Riyadh, Jeddah");
});
