// Диктум on the screen (6.2, core/overlay.py, src/overlay): the app's page and the overlay's page against one server. This
// script plays the macOS panel: it hands the server's state to the overlay page and sends the clicked button's action to
// the app's page, as core/overlay.py does. A recording from the robot: record → pause → resume → stop → transcribing →
// done; then a whisper: listening → caught → saved. The app's window never has to come forward after the consent.
// Run: FAKE_RECORDER=1 DICTUM_DATA_DIR=$(mktemp -d) python frontend/e2e/fake_llm_server.py 5312 &
//      node frontend/e2e/overlay.mjs http://127.0.0.1:5312 [folder for screenshots]
import { chromium } from "playwright-core";

const base = process.argv[2] || "http://127.0.0.1:5098", shots = process.argv[3];
const ACTIONS = { record: "record_quiet", whisper: "whisper_quiet", pause: "pause", resume: "resume", stop: "record_stop", keep: "keep",
                  whisper_stop: "whisper_stop", whisper_save: "whisper_save", whisper_drop: "whisper_drop" };
const browser = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
const ctx = await browser.newContext({ locale: "ru-RU", viewport: { width: 1200, height: 820 } });
const errors = [];
const watch = (page, name) => { page.on("pageerror", e => errors.push(`${name}: ${e.message}`));
  page.on("response", r => { if (r.status() >= 400) errors.push(`${name}: ${r.status()} ${r.url()}`); }); };
const main = await ctx.newPage(), robot = await ctx.newPage();
watch(main, "app"); watch(robot, "overlay");
const step = name => console.log("✓", name);
let forward = 0;
await main.exposeFunction("__forward", () => { forward++; });
await main.addInitScript(() => { window.pywebview = { api: { bring_forward: () => window.__forward() } }; });

await main.goto(base + "/#/meetings");
await main.getByRole("heading", { name: "Встречи", exact: true }).waitFor();
await robot.setViewportSize({ width: 880, height: 292 });
await robot.goto(base + "/static/app/overlay.html?k=0.85&lang=ru");
await robot.waitForFunction(() => window.overlay);
if (shots) await robot.addStyleTag({ content: "html{background:#58707a!important}body::before{content:'';position:fixed;left:0;right:0;top:217px;bottom:0;background:#23262c}" });
await robot.evaluate(() => window.overlay.place({ kind: "ledge", side: "right" }));

const state = () => main.evaluate(() => fetch("/__fake/overlay").then(r => r.json()));
async function until(mode, ms = 20000) {
  const end = Date.now() + ms;
  let st;
  do {
    st = await state();
    await robot.evaluate(s => window.overlay.push(s), { ...st, lang: "ru" });
    if (st.mode === mode) { step(mode); if (shots) { await robot.waitForTimeout(700); await robot.screenshot({ path: `${shots}/${mode}.png` }); } return st; }
    await main.waitForTimeout(120);
  } while (Date.now() < end);
  throw new Error(`expected ${mode}, got ${JSON.stringify(st)}`);
}
const send = (action, detail = {}) => main.evaluate(d => window.dispatchEvent(new CustomEvent("dictum:hotkey", { detail: d })), { action, ...detail });
// A click as the panel does it: the middle of the button's hit area, whatever is first there.
async function click(id) {
  const shapes = await robot.evaluate(() => window.overlay.shapes());
  const s = shapes.find(x => x.id === id);
  if (!s) throw new Error(`no ${id} among ${shapes.map(x => x.id)}`);
  const x = s.x + s.w / 2, y = s.y + s.h / 2;
  const top = shapes.find(q => x >= q.x && x <= q.x + q.w && y >= q.y && y <= q.y + q.h);
  if (top.id !== id) throw new Error(`${top.id} covers ${id}`);
  await send(ACTIONS[id]);
}

await until("idle");
if ((await robot.evaluate(() => window.overlay.shapes())).some(s => s.id === "record")) throw new Error("the plate shows with no pointer near");
await robot.evaluate(() => window.overlay.pointer(440, 120, true, "body"));
await robot.locator("[data-act=record]").waitFor();
// The way from him to the buttons, on both sides, as slowly as a person moves: the panel reports nothing under the pointer in the gap.
for (const side of ["right", "left"]) {
  await robot.evaluate(s => window.overlay.place({ kind: "ledge", side: s }), side);
  await robot.evaluate(() => window.overlay.pointer(440, 120, true, "body"));
  await robot.waitForTimeout(250);
  const at = await robot.evaluate(() => Object.fromEntries(window.overlay.shapes().map(s => [s.id, s])));
  const gap = side === "right" ? (at.body.x + at.body.w + at.plate.x) / 2 : (at.plate.x + at.plate.w + at.body.x) / 2;
  if (side === "right" ? at.plate.x <= at.body.x + at.body.w : at.plate.x + at.plate.w >= at.body.x) throw new Error("no gap to cross");
  await robot.evaluate(([x, y]) => window.overlay.pointer(x, y, false, null), [gap, at.plate.y + 20]);
  await robot.waitForTimeout(1500);
  if (!(await robot.locator("[data-act=record]").count())) throw new Error(`the buttons are gone on the way to them (${side})`);
  await robot.evaluate(() => window.overlay.pointer(440, -60, false, null));
  await robot.waitForTimeout(300);
  if (!(await robot.locator("[data-act=record]").count())) throw new Error("the buttons do not wait");
  await robot.evaluate(() => window.overlay.pointer(440, 120, true, "body"));   // back in time: they stay
  await robot.waitForTimeout(900);
  if (!(await robot.locator("[data-act=record]").count())) throw new Error("the buttons left under the pointer");
  await robot.evaluate(() => window.overlay.away());
  await robot.waitForTimeout(1000);
  if (await robot.locator("[data-act=record]").count()) throw new Error("the buttons stay for good");
}
step("the buttons can be reached");
await robot.evaluate(() => window.overlay.place({ kind: "ledge", side: "right" }));
await robot.evaluate(() => window.overlay.pointer(440, 120, true, "body"));
await robot.locator("[data-act=record]").waitFor();
await click("record");
await main.getByRole("button", { name: "Да, записывать" }).click();      // the consent question brought the window
if (forward !== 1) throw new Error(`the window came forward ${forward} times`);
await robot.evaluate(() => window.overlay.away());
let st = await until("rec");
if (!(st.sys > 0 && st.mic > 0)) throw new Error("no levels: " + JSON.stringify(st));
const meeting = st.source_id;
await click("pause");
await until("pause");
await click("resume");
await until("rec");
await click("stop");
await until("work");
st = await until("done", 40000);
if (st.source_id !== meeting) throw new Error("another meeting is done");
await robot.locator(".plate", { hasText: "Готово, держи!" }).waitFor();
await send("open_meeting", { id: meeting });
await main.waitForURL(new RegExp(`#/meeting/${meeting}$`));
step("opens the meeting");

await robot.evaluate(() => window.overlay.pointer(440, 120, true, "body"));
await main.evaluate(() => fetch("/__fake/overlay/forget", { method: "POST" }));
await until("idle");
await click("whisper");
await until("whisper");
st = await until("caught");
await robot.locator("[data-act=whisper_save]").waitFor();
await click("whisper_save");
await until("idle");
const saved = await main.evaluate(() => fetch("/api/whispers").then(r => r.json()));
if (saved.items.length !== st.items.length) throw new Error(`saved ${saved.items.length} of ${st.items.length}`);
step("saved the whisper");
await click("whisper");
await until("caught");
await click("whisper_drop");
await until("idle");
if ((await main.evaluate(() => fetch("/api/whispers").then(r => r.json()))).items.length !== saved.items.length) throw new Error("a dropped whisper was saved");
step("dropped a whisper");
if (forward !== 1) throw new Error(`the window came forward ${forward} times`);

await browser.close();
if (errors.length) { console.error(errors.join("\n")); process.exit(1); }
console.log("overlay: all good");
