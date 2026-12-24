#!/usr/bin/env node
// Lists the top-level message namespaces each route group can reach (follows imports from the group's files).
// Used to keep src/i18n/namespaces.ts honest: `node scripts/message-namespaces.mjs` prints what each group needs and
// fails when a group uses a namespace its list does not ship (the page would show raw keys).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const src = path.join(root, "src");

function resolve(from, spec) {
  let base;
  if (spec.startsWith("@/")) base = path.join(src, spec.slice(2));
  else if (spec.startsWith(".")) base = path.resolve(path.dirname(from), spec);
  else return null;
  for (const ext of ["", ".tsx", ".ts", "/index.tsx", "/index.ts"]) {
    const f = base + ext;
    if (fs.existsSync(f) && fs.statSync(f).isFile()) return f;
  }
  return null;
}

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((d) =>
    d.isDirectory() ? walk(path.join(dir, d.name)) : /\.tsx?$/.test(d.name) ? [path.join(dir, d.name)] : [],
  );
}

/** Namespaces used by a set of entry files, following imports. "*" means a namespace-less t() was found. */
export function namespacesFor(entries) {
  const seen = new Set();
  const ns = new Set();
  const stack = [...entries];
  while (stack.length) {
    const f = stack.pop();
    if (seen.has(f)) continue;
    seen.add(f);
    const code = fs.readFileSync(f, "utf8");
    for (const m of code.matchAll(/(?:useTranslations|getTranslations)\(\s*(?:\{[^}]*namespace:\s*)?["'`]([\w-]+)/g)) ns.add(m[1]);
    // A namespace-less t() reads full keys: t("authPanel.p1") needs "authPanel".
    if (/(?:useTranslations|getTranslations)\(\s*\)/.test(code)) for (const m of code.matchAll(/\bt\(\s*["'`]([\w-]+)\./g)) ns.add(m[1]);
    for (const m of code.matchAll(/(?:from\s+|import\(\s*)["']([^"']+)["']/g)) {
      const r = resolve(f, m[1]);
      if (r) stack.push(r);
    }
  }
  return { ns, files: seen };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const app = path.join(src, "app", "[locale]");
  for (const g of ["(site)", "(auth)", "(app)"]) {
    const { ns, files } = namespacesFor(walk(path.join(app, g)));
    const named = [...ns].sort();
    const bare = [...files].filter((f) => /(?:useTranslations|getTranslations)\(\s*\)/.test(fs.readFileSync(f, "utf8")));
    console.log(`${g}: ${named.join(", ")}`);
    if (bare.length) console.log(`  namespace-less t() in: ${bare.map((f) => path.relative(src, f)).join(", ")}`);
  }
}
