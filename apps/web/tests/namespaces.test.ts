import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { AUTH_NAMESPACES, ROOT_NAMESPACES, SITE_NAMESPACES, pickMessages } from "../src/i18n/namespaces.ts";
// @ts-expect-error plain .mjs helper without types
import { namespacesFor } from "../scripts/message-namespaces.mjs";

const app = path.resolve(import.meta.dirname, "../src/app/[locale]");
const walk = (dir: string): string[] =>
  fs.readdirSync(dir, { withFileTypes: true }).flatMap((d) =>
    d.isDirectory() ? walk(path.join(dir, d.name)) : /\.tsx?$/.test(d.name) ? [path.join(dir, d.name)] : [],
  );
const ar = JSON.parse(fs.readFileSync(path.resolve(import.meta.dirname, "../messages/ar.json"), "utf8"));

function missing(entries: string[], shipped: readonly string[]): string[] {
  const used: Set<string> = namespacesFor(entries).ns;
  return [...used].filter((n) => !shipped.includes(n)).sort();
}

test("public marketing pages ship every namespace their client components use", () => {
  assert.deepEqual(missing(walk(path.join(app, "(site)")), SITE_NAMESPACES), []);
});

test("sign-in screens ship every namespace their client components use", () => {
  assert.deepEqual(missing(walk(path.join(app, "(auth)")), AUTH_NAMESPACES), []);
});

test("pages outside the route groups only need the shared namespaces", () => {
  const entries = ["layout.tsx", "not-found.tsx", "go/page.tsx", "health/page.tsx"].map((f) => path.join(app, f));
  assert.deepEqual(missing(entries, ROOT_NAMESPACES), []);
});

test("pickMessages keeps only the listed namespaces", () => {
  const picked = pickMessages(ar, ["common", "nope"]);
  assert.deepEqual(Object.keys(picked), ["common"]);
  assert.equal(picked.common, ar.common);
});
