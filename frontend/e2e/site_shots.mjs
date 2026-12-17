// Screenshots for the site (getdictum.app): five screens of one realistic English project, light and dark, 1440×900 @2x,
// against e2e/fake_llm_server.py on a fresh data folder. The fake server is switched to its site mode first
// (POST /__fake/site): realistic recaps and a Mac with 24 GB of memory.
// Run: DICTUM_DATA_DIR=$(mktemp -d) FAKE_RECORDER=1 .venv/bin/python frontend/e2e/fake_llm_server.py 5098 &
//      cd frontend && node e2e/site_shots.mjs http://127.0.0.1:5098 [out dir, or OUT=…; default site/img]
import { chromium } from "playwright-core";
import { mkdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const base = process.argv[2] || "http://127.0.0.1:5098";
const out = process.env.OUT || process.argv[3] || join(dirname(fileURLToPath(import.meta.url)), "../../site/img");
const SCALE = Number(process.env.SCALE || 2);
mkdirSync(out, { recursive: true });
const step = name => console.log("✓", name);

// ── Seed content ────────────────────────────────────────────────────────────────────────────────────────────────
const vtt = cues => "WEBVTT\n\n" + cues.map(([who, text], i) => {
  const t = s => `00:${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}.000`;
  const at = 4 + i * 17;
  return `${t(at)} --> ${t(at + 14)}\n<v ${who}>${text}</v>\n`;
}).join("\n");

const PLANNING = "Spring launch · Planning";
const PLANNING_VTT = vtt([
  ["Tom", "Thanks for jumping on. First thing: do we have a date for the launch?"],
  ["Priya", "Yes, the venue confirmed the fourteenth of March, so we move it there. The seventh is gone."],
  ["Tom", "Good, that gives us another week for the programme."],
  ["Priya", "Catering stays at sixty people. They asked about the balcony."],
  ["Tom", "The balcony is for drinks only, dinner stays downstairs."],
  ["Priya", "The speaker would like her talk filmed. Do we know a crew?"],
  ["Tom", "I do, the one from the autumn event. I'll ask them for an estimate by Friday."],
  ["Priya", "Who signs off the printed programme, you or Marta?"],
  ["Tom", "Not sure. Let's ask Marta on Thursday."],
]);
const PRINT = "Call with the print shop";
const PRINT_VTT = vtt([
  ["Tom", "Lena, we need a hundred and twenty programmes for the fourteenth of March."],
  ["Lena", "Then I need the final files ten days before the event, the printer is booked that week."],
  ["Lena", "Matte paper is in stock. A second run would take three more days."],
  ["Tom", "Understood. I may need a Spanish version too, I'll tell you by Monday."],
]);
const NOTES = "Marta joins on Thursday\n- [ ] Film crew: ask for the estimate\n- [ ] Programme: who signs it off?\n- [x] Tell catering about the balcony";

// ── Seed through the API ────────────────────────────────────────────────────────────────────────────────────────
const browser = await chromium.launch({ channel: "chrome", headless: true });
const errors = [];
const seedCtx = await browser.newContext({ locale: "en-US", viewport: { width: 1440, height: 900 } });
const req = seedCtx.request;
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
const pid = (await json("GET", "/api/projects")).current_project_id;
await json("PATCH", `/api/projects/${pid}`, { name: "Spring launch", language: "en" });

async function importMeeting(title, text) {
  const r = await req.post(base + "/transcribe", {
    multipart: { project_id: pid, audio: { name: `${title}.vtt`, mimeType: "text/vtt", buffer: Buffer.from(text) } } });
  if (!r.ok()) throw new Error("import: " + r.status());
  return until(async () => (await json("GET", `/api/projects/${pid}/sources`)).sources
    .find(s => s.title === title && s.status === "ready"), "meeting " + title);
}
const print = await importMeeting(PRINT, PRINT_VTT);
const planning = await importMeeting(PLANNING, PLANNING_VTT);
await json("PUT", `/api/sources/${planning.id}/notes`, { text: NOTES });
for (const s of [print, planning]) {
  await job((await json("POST", `/api/sources/${s.id}/recap`, { style: "brief" })).job_id);
  await json("PATCH", `/api/sources/${s.id}`, { recap_style: "brief" });
}
step("two meetings with a brief recap, notes on one of them");

const friday = new Date();
friday.setDate(friday.getDate() + ((5 - friday.getDay() + 7) % 7 || 7));
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
for (const [transcript, item] of [
  ["An idea: a wall of photos from the last five launches by the entrance",
   { kind: "idea", title: "Wall of photos from the last five launches", text: "a wall of photos from the last five launches by the entrance" }],
  ["Task: draft the welcome speech", { kind: "task", title: "Draft the welcome speech", text: "draft the welcome speech" }],
  ["Remind me on Friday at ten to send Anna the photos",
   { kind: "remind", title: "Send Anna the photos", text: "on Friday at ten send Anna the photos", due: `${iso(friday)}T10:00` }],
]) await json("POST", "/api/whispers", { transcript, items: [{ ...item, project_id: pid }] });
for (const app of ["claude", "cursor"]) await json("POST", `/api/mcp/${app}/connect`);
step("three whispers; two apps connected");
await seedCtx.close();

// ── Screens ─────────────────────────────────────────────────────────────────────────────────────────────────────
const SCREENS = [
  ["meetings", "#/meetings", async page => {
    await page.locator(".item", { hasText: PRINT }).waitFor();
    await page.locator(".item", { hasText: PLANNING }).click();
    await page.locator(".panel-head h2", { hasText: PLANNING }).waitFor();
    await page.locator(".panel .recap .md", { hasText: "14 March" }).waitFor();
  }],
  ["meeting", `#/meeting/${planning.id}`, async page => {
    await page.locator(".seg-row", { hasText: "fourteenth" }).first().waitFor();
    await page.locator(".inspector .recap .md", { hasText: "14 March" }).waitFor();
  }],
  ["whisper", "#/whisper", async page => { await page.locator(".winbox .witem").nth(2).waitFor(); }],
  ["mcp", "#/settings/mcp", async page => { await page.locator(".mcp-card .tag.ok").nth(1).waitFor(); }],
  ["settings", "#/settings/models", async page => { await page.locator(".asr-card").nth(1).waitFor(); }],
];
const only = process.env.ONLY ? process.env.ONLY.split(",") : null;

for (const scheme of ["light", "dark"]) {
  const ctx = await browser.newContext({ locale: "en-US", colorScheme: scheme, viewport: { width: 1440, height: 900 },
                                         deviceScaleFactor: SCALE });
  await ctx.addInitScript(() => Object.defineProperty(navigator, "platform", { get: () => "MacIntel" }));      // ⌥, not Alt
  const page = await ctx.newPage();
  page.on("pageerror", e => errors.push(e.message));
  page.on("response", r => { if (r.status() >= 400) errors.push(`${r.status()} ${r.url()}`); });
  for (const [name, hash, ready] of SCREENS) {
    if (only && !only.includes(name)) continue;
    await page.goto(`${base}/${hash}`);
    await page.locator(".screen-title").first().waitFor();
    await ready(page);
    await page.waitForLoadState("networkidle");
    await page.locator(".status-chip.idle").waitFor({ timeout: 20000 });      // no job running in the top bar
    await page.locator(".toast").first().waitFor({ state: "detached", timeout: 15000 }).catch(() => {});
    await page.mouse.move(1439, 899);
    await page.evaluate(() => { window.scrollTo(0, 0); for (const el of document.querySelectorAll("*")) if (el.scrollTop) el.scrollTop = 0; });
    await page.waitForTimeout(600);
    const busy = await page.locator(".toast, .spinner, [aria-busy=true]").count();
    if (busy) console.warn(`  ${name}-${scheme}: ${busy} toast/spinner element(s) on screen`);
    const file = join(out, `${name}-${scheme}.png`);
    await page.screenshot({ path: file });
    step(`${name}-${scheme} (${Math.round(statSync(file).size / 1024)} KB)`);
  }
  await ctx.close();
}

await browser.close();
if (errors.length) { console.error("page errors:", errors); process.exit(1); }
console.log("screenshots in", out);
