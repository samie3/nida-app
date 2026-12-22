import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * Every message key the code asks for must exist in Arabic AND English, so the UI never shows a raw
 * key like "integrations.config.host". The code is scanned for `const t = useTranslations("ns")`
 * (or getTranslations) and every `t("key")` / `t.rich("key")` after it. Template keys such as
 * t(`caps.${c}`) are checked up to their fixed part (the "caps" group must exist).
 */
const ROOT = fileURLToPath(new URL("..", import.meta.url));
const FILES = ["", "site/", "account/", "platform/", "phase3/", "google/", "smart/", "telephony/", "ux/", "simbox/", "sync/", "intg/", "ui/", "social/"];
type Tree = Record<string, unknown>;
const read = (f: string) => JSON.parse(readFileSync(join(ROOT, "messages", `${f}.json`), "utf8")) as Tree;
const deepMerge = (a: Tree, b: Tree): Tree => {
  const out: Tree = { ...a };
  for (const [k, v] of Object.entries(b)) {
    const cur = out[k];
    out[k] = v && typeof v === "object" && cur && typeof cur === "object" ? deepMerge(cur as Tree, v as Tree) : v;
  }
  return out;
};
const load = (l: string) => FILES.map((d) => read(`${d}${l}`)).reduce(deepMerge, {} as Tree);
const MESSAGES = { ar: load("ar"), en: load("en") };

function lookup(tree: Tree, path: string): unknown {
  return path.split(".").reduce<unknown>((o, p) => (o && typeof o === "object" ? (o as Tree)[p] : undefined), tree);
}

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return walk(p);
    return /\.(ts|tsx)$/.test(n) ? [p] : [];
  });
}

type Use = { file: string; key: string; kind: "leaf" | "group" };

export function usedKeys(): Use[] {
  const out: Use[] = [];
  const decl = /const\s+(\w+)\s*=\s*(?:await\s+)?(?:useTranslations|getTranslations)\(\s*(?:"([^"]*)"|\{[^}]*namespace:\s*"([^"]*)"[^}]*\})?\s*\)/g;
  for (const file of walk(join(ROOT, "src"))) {
    const src = readFileSync(file, "utf8");
    const decls: { name: string; ns: string; at: number }[] = [];
    for (const m of src.matchAll(decl)) decls.push({ name: m[1], ns: m[2] ?? m[3] ?? "", at: m.index ?? 0 });
    const names = [...new Set(decls.map((d) => d.name))];
    for (const name of names) {
      const call = new RegExp(`(?<![\\w.])${name}(?:\\.rich|\\.markup|\\.raw)?\\(\\s*(?:"([^"]+)"|\`([^\`]*)\`)`, "g");
      for (const m of src.matchAll(call)) {
        const at = m.index ?? 0;
        const d = decls.filter((x) => x.name === name && x.at < at).pop();
        if (!d) continue;
        const prefix = d.ns ? `${d.ns}.` : "";
        if (m[1] !== undefined) {
          out.push({ file, key: prefix + m[1], kind: "leaf" });
        } else {
          const fixed = m[2].split("${")[0];
          if (!m[2].includes("${")) out.push({ file, key: prefix + fixed, kind: "leaf" });
          else if (fixed.includes(".")) out.push({ file, key: prefix + fixed.slice(0, fixed.lastIndexOf(".")), kind: "group" });
        }
      }
    }
  }
  return out;
}

test("every message key used in the code exists in ar and en", () => {
  const uses = usedKeys();
  assert.ok(uses.length > 500, `scanner found only ${uses.length} keys; the pattern broke`);
  const missing: string[] = [];
  for (const u of uses) {
    for (const l of ["ar", "en"] as const) {
      const v = lookup(MESSAGES[l], u.key);
      const ok = u.kind === "leaf" ? typeof v === "string" : !!v && typeof v === "object";
      if (!ok) missing.push(`${l}: ${u.key} (${u.file.replace(ROOT, "")})`);
    }
  }
  assert.deepEqual([...new Set(missing)], []);
});

test("every provider setting field from the API has a label and a hint", () => {
  // Field names come from the API's provider registry; the add-key form shows each one.
  const py = readFileSync(join(ROOT, "..", "..", "services", "api", "app", "key_manager", "adapters.py"), "utf8");
  const fields = new Set<string>();
  for (const m of py.matchAll(/(?:config_fields|optional_fields)=\(([^)]*)\)/g))
    for (const f of m[1].matchAll(/"(\w+)"/g)) fields.add(f[1]);
  assert.ok(fields.size >= 5, "no provider fields found");
  for (const l of ["ar", "en"] as const)
    for (const f of fields) {
      assert.equal(typeof lookup(MESSAGES[l], `integrations.config.${f}`), "string", `${l}: integrations.config.${f}`);
      assert.equal(typeof lookup(MESSAGES[l], `integrations.configHint.${f}`), "string", `${l}: integrations.configHint.${f}`);
    }
});
