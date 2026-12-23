import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { locate, navFor, SECTIONS } from "../src/components/shell/nav.ts";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const me = (role: string, owner = false) => ({ user: { role, is_platform_owner: owner } });

test("every app screen is reached from exactly one section", () => {
  const appDir = join(ROOT, "src/app/[locale]/(app)");
  const top = readdirSync(appDir).filter((d) => statSync(join(appDir, d)).isDirectory() && d !== "onboarding");
  const all = navFor(me("owner", true));
  for (const d of top) {
    const hits = all.filter((s) => s.pages.some((p) => p.href === `/${d}` || (p.alias ?? []).includes(`/${d}`)));
    assert.equal(hits.length, 1, `/${d} should belong to one section, got ${hits.map((s) => s.key)}`);
  }
});

test("the board view, detail pages and sub-pages light up their own tab", () => {
  const all = navFor(me("owner"));
  assert.equal(locate(all, "/pipeline").page?.key, "leads");
  assert.equal(locate(all, "/leads/123").page?.key, "leads");
  assert.equal(locate(all, "/campaigns/new").section?.key, "calling");
  assert.equal(locate(all, "/").page?.key, "home");
  assert.equal(locate(all, "/settings").section?.key, "setup");
  assert.equal(locate(all, "/settingsx").page, undefined);
});

test("short nav: at most 6 main sections, 5 on the phone bar; owner-only and admin-only stay hidden", () => {
  const agent = navFor(me("agent"));
  assert.ok(agent.filter((s) => !s.foot).length <= 6);
  assert.equal(SECTIONS.filter((s) => s.mobile).length, 5);
  assert.ok(!agent.some((s) => s.key === "owner"));
  assert.ok(!agent.flatMap((s) => s.pages).some((p) => p.key === "billing"));
  assert.ok(navFor(me("admin")).flatMap((s) => s.pages).some((p) => p.key === "billing"));
  assert.ok(navFor(me("viewer", true)).some((s) => s.key === "owner"));
});

const FILES = ["", "site/", "account/", "platform/", "phase3/", "google/", "smart/", "telephony/", "ux/", "simbox/", "sync/", "intg/", "ui/", "social/"];
type Tree = Record<string, unknown>;
const merge = (a: Tree, b: Tree): Tree => {
  const out: Tree = { ...a };
  for (const [k, v] of Object.entries(b)) {
    const cur = out[k];
    out[k] = v && typeof v === "object" && cur && typeof cur === "object" ? merge(cur as Tree, v as Tree) : v;
  }
  return out;
};

test("every section and page has Arabic and English labels", () => {
  for (const loc of ["ar", "en"]) {
    const all = FILES.map((f) => JSON.parse(readFileSync(join(ROOT, "messages", `${f}${loc}.json`), "utf8")) as Tree).reduce(merge, {});
    const nav = all.nav as Record<string, Record<string, string> | string>;
    const short = nav.short as Record<string, string>;
    const full = nav.full as Record<string, string>;
    for (const s of SECTIONS) {
      assert.ok(short[s.key] && full[s.key], `${loc} nav.short/full.${s.key}`);
      for (const p of s.pages) assert.ok(typeof nav[p.key] === "string", `${loc} nav.${p.key}`);
    }
  }
});
