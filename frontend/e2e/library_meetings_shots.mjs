// Screenshots of a meeting in Материалы (5.0.9): the list view with the meeting selected and its recap in the panel,
// ru and en, light, 1280×760 at 2×, against e2e/fake_llm_server.py on a fresh data folder in its site mode
// (realistic English content).
// Usage: node frontend/e2e/library_meetings_shots.mjs http://127.0.0.1:5098 [out dir, or OUT=…; default docs/design/5.0]
import { chromium } from "playwright-core";
import { mkdirSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const base = process.argv[2] || "http://127.0.0.1:5098";
const out = process.env.OUT || process.argv[3] || join(dirname(fileURLToPath(import.meta.url)), "../../docs/design/5.0");
mkdirSync(out, { recursive: true });

const vtt = cues => "WEBVTT\n\n" + cues.map(([who, text], i) => {
  const t = s => `00:${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}.000`;
  const at = 4 + i * 97;
  return `${t(at)} --> ${t(at + 14)}\n<v ${who}>${text}</v>\n`;
}).join("\n");
const MEETINGS = [
  ["PBX vendor call", vtt([
    ["Daniel", "On ring the PBX sends a webhook with the caller's number, usually within a hundred milliseconds."],
    ["Mark", "And if the CRM answers quickly, the operator sees the client's name on the handset?"],
    ["Daniel", "Within three hundred milliseconds, yes. Silent listen-in is on the Enterprise tier only."],
  ])],
  ["Discovery call · Contact-centre CRM", vtt([
    ["Mark", "Thanks for making the time, Anna. Let's start with what an operator sees when a call comes in."],
    ["Anna", "Today they wait for the CRM to load, sometimes ten seconds. The client card must open within two seconds of an incoming call."],
    ["Anna", "The CRM should look the caller up in the PBX by phone number while it is still ringing."],
    ["Anna", "Open orders, the last three calls, and any complaint that is still open. That's what they ask about."],
    ["Anna", "Call recordings are kept for ninety days, then deleted automatically."],
  ])],
];
const MATERIALS = [
  ["Client card — performance spec", "The client card opens within two seconds of an incoming call, measured at the 95th percentile. " +
   "The PBX lookup by phone number starts while the phone is still ringing."],
  ["Recording retention policy", "Call recordings are kept for ninety days and then deleted automatically. Supervisors may listen in silently; every listen-in is logged."],
  ["PBX webhook reference", "On ring the PBX posts a webhook with the caller's number. Answer within 300 ms to show the client's name on the handset."],
];

const browser = await chromium.launch({ channel: "chrome", headless: true });
const seed = await browser.newContext({ locale: "en-US" });
const req = seed.request;
const json = async (method, path, data) => {
  const r = await req.fetch(base + path, { method, ...(data !== undefined ? { data } : {}) });
  if (!r.ok()) throw new Error(`${method} ${path}: ${r.status()} ${await r.text()}`);
  return r.json();
};
async function until(fn, what, tries = 300) {
  for (let i = 0; i < tries; i++) { const v = await fn(); if (v) return v; await new Promise(r => setTimeout(r, 100)); }
  throw new Error("timed out: " + what);
}
const job = async id => id && until(async () => {
  const j = await json("GET", `/job/${id}`);
  if (j.status === "error") throw new Error("job failed: " + JSON.stringify(j));
  return j.status === "done" && j;
}, "job " + id);

await json("POST", "/__fake/site", { on: true });
const project = await json("POST", "/api/projects", { name: "Contact-centre CRM" });
await json("POST", `/api/projects/${project.id}/current`);
for (const [title, text] of MATERIALS) await json("POST", `/api/projects/${project.id}/materials`, { title, text });
let discovery = null;
for (const [title, body] of MEETINGS) {
  const r = await req.post(base + "/transcribe", {
    multipart: { project_id: project.id, audio: { name: `${title}.vtt`, mimeType: "text/vtt", buffer: Buffer.from(body) } } });
  if (!r.ok()) throw new Error("import: " + r.status());
  const sid = (await r.json()).source_id;
  await until(async () => (await json("GET", `/api/sources/${sid}`)).status === "ready", "ready");
  await job((await json("POST", `/api/sources/${sid}/recap`, { style: "brief" })).job_id);
  discovery = title.startsWith("Discovery") ? sid : discovery;
}
await job((await json("POST", `/api/projects/${project.id}/index`, {})).job_id);
const label = await json("POST", `/api/projects/${project.id}/labels`, { name: "Incoming call", seed_material_id: discovery });
await json("POST", `/api/projects/${project.id}/labels`, { name: "Compliance" });
const retention = (await json("GET", `/api/projects/${project.id}/materials`)).materials.find(m => m.title.startsWith("Recording"));
const compliance = (await json("GET", `/api/projects/${project.id}/labels`)).labels.find(l => l.name === "Compliance");
await json("POST", `/api/materials/${retention.id}/labels/${compliance.id}`);
await json("POST", `/api/materials/${discovery}/labels/${compliance.id}`);
void label;

for (const [lang, locale] of [["ru", "ru-RU"], ["en", "en-US"]]) {
  const ctx = await browser.newContext({ locale, viewport: { width: 1280, height: 760 }, deviceScaleFactor: 2, colorScheme: "light" });
  const page = await ctx.newPage();
  await page.addInitScript(() => { try { localStorage.setItem("wb.libraryView", JSON.stringify("list")); } catch (_) {} });
  await page.goto(`${base}/#/library/${discovery}`);
  await page.locator("aside.panel .doc").waitFor();
  await page.locator("aside.panel .links.related .r").first().waitFor();
  await page.waitForTimeout(400);
  const file = join(out, `library-meetings-${lang}.png`);
  await page.screenshot({ path: file });
  console.log("wrote", file);
  await ctx.close();
}
await browser.close();
