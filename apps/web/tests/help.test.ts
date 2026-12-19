import { test } from "node:test";
import assert from "node:assert/strict";
import { ARTICLES, localize } from "../src/components/help/articles.ts";

/** Customer help center (11.11): every article exists in Arabic AND English with the same shape. */
type L = { ar: string; en: string };
const isL = (x: unknown): x is L => !!x && typeof x === "object" && "ar" in x && "en" in x;

function checkL(x: unknown, where: string) {
  assert.ok(isL(x), `${where}: must have ar and en`);
  assert.ok(x.ar.trim().length > 0, `${where}: empty Arabic text`);
  assert.ok(x.en.trim().length > 0, `${where}: empty English text`);
  assert.ok(/[\u0600-\u06FF]/.test(x.ar), `${where}: Arabic text has no Arabic letters`);
  assert.ok(!/[\u0600-\u06FF]/.test(x.en), `${where}: English text contains Arabic letters`);
  assert.ok(!/Nida|نداء/.test(x.ar + x.en), `${where}: hard-codes the product name, use {brand}`);
}

test("there are 8 help articles with unique slugs", () => {
  assert.equal(ARTICLES.length, 8);
  assert.equal(new Set(ARTICLES.map((a) => a.slug)).size, ARTICLES.length);
  for (const a of ARTICLES) assert.match(a.slug, /^[a-z0-9-]+$/);
});

test("every article has the same shape in Arabic and English", () => {
  for (const a of ARTICLES) {
    checkL(a.title, `${a.slug}.title`);
    checkL(a.summary, `${a.slug}.summary`);
    if (a.link) {
      checkL(a.link.label, `${a.slug}.link.label`);
      assert.match(a.link.href, /^\/[a-z0-9\-/?=&]*$/, `${a.slug}.link.href`);
    }
    assert.ok(a.blocks.length > 0, `${a.slug}: no content`);
    a.blocks.forEach((b, i) => {
      for (const k of ["h", "p", "tip"] as const) if (b[k] !== undefined) checkL(b[k], `${a.slug}.blocks[${i}].${k}`);
      for (const k of ["steps", "bullets"] as const)
        if (b[k] !== undefined) {
          assert.ok(b[k]!.length > 0, `${a.slug}.blocks[${i}].${k} is empty`);
          b[k]!.forEach((s, j) => checkL(s, `${a.slug}.blocks[${i}].${k}[${j}]`));
        }
    });
  }
});

test("localize gives identical structure for ar and en and fills {brand}", () => {
  for (const a of ARTICLES) {
    const ar = localize(a, "ar", "BRAND_AR");
    const en = localize(a, "en", "BRAND_EN");
    const shape = (o: unknown): unknown =>
      Array.isArray(o) ? o.map(shape) : o && typeof o === "object" ? Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined).map(([k, v]) => [k, shape(v)])) : typeof o;
    assert.deepEqual(shape(ar), shape(en), `${a.slug}: ar/en shapes differ`);
    assert.ok(!JSON.stringify(ar).includes("{brand}") && !JSON.stringify(en).includes("{brand}"), `${a.slug}: {brand} left unfilled`);
  }
});
