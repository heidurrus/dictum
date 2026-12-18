// Fails when the Russian and English dictionaries drift: a key in one and not the other, a value that is empty or still
// equals its key, a key the code asks for and nobody wrote, a key nobody uses (menu.* go to the macOS menu bar).
// Run: node frontend/scripts/i18n_check.mjs
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { DICTS } from "../src/lib/i18n.js";

const langs = Object.keys(DICTS);
const all = new Set(langs.flatMap(l => Object.keys(DICTS[l])));
const problems = [];
for (const key of all) {
  for (const lang of langs) {
    const v = DICTS[lang][key];
    if (v === undefined) problems.push(`${lang}: missing "${key}"`);
    else if (typeof v === "string" && (!v.trim() || v === key)) problems.push(`${lang}: empty or untranslated "${key}"`);
  }
}

// What the code asks for. A whole key is any quoted string; a computed one starts with a quoted prefix that ends in a
// dot or an underscore ("set.cat." + id, `perm.${which}_d`).
const SRC = path.join(path.dirname(fileURLToPath(import.meta.url)), "../src");
const files = dir => fs.readdirSync(dir, { withFileTypes: true }).flatMap(e =>
  e.isDirectory() ? files(path.join(dir, e.name)) : [path.join(dir, e.name)]);
const code = files(SRC).filter(f => /\.(svelte|js)$/.test(f) && !f.endsWith("i18n.js")).map(f => fs.readFileSync(f, "utf8")).join("\n");
const literals = new Set([...code.matchAll(/["'`]([a-zA-Z0-9_.-]+)["'`]/g)].map(m => m[1]));
const prefixes = new Set([...[...code.matchAll(/["'`]([a-zA-Z0-9_-]+\.(?:[a-zA-Z0-9_.-]*[._])?)["'`]\s*\+/g)].map(m => m[1]),
                          ...[...code.matchAll(/`([a-zA-Z0-9_-]+\.[a-zA-Z0-9_.-]*)\$\{/g)].map(m => m[1])]);
for (const m of code.matchAll(/\bt\(\s*["'`]([a-zA-Z0-9_.-]+)["'`]\s*[,)]/g))
  if (!all.has(m[1])) problems.push(`used in the code, not in the dictionaries: "${m[1]}"`);
for (const key of all)
  if (!key.startsWith("menu.") && !literals.has(key) && ![...prefixes].some(p => key.startsWith(p))) problems.push(`nothing uses "${key}"`);

if (problems.length) {
  console.error(`i18n check failed, ${problems.length} problem(s):`);
  for (const p of problems.slice(0, 60)) console.error("  " + p);
  if (problems.length > 60) console.error(`  … and ${problems.length - 60} more`);
  process.exit(1);
}
console.log(`i18n ok: ${all.size} keys in ${langs.join(", ")}`);
