// The side bar's axes (6.1 polish): every row's text (the mark, the project, Record, the sections, Settings) starts at
// one x, every icon sits in a 20 px slot on one centre line, and the Today screen's text starts at the slot's left edge.
// Then, on a meeting with 12 speakers and a long URL: the side bar's popovers stay inside the window, no line of text
// is wider than its box, and the participant chips never leave one chip alone on a line.
// Checked in both languages at a narrow and a wide window. Run: node e2e/layout.mjs [baseUrl]
import { chromium } from "playwright-core";

const base = process.argv[2] || "http://127.0.0.1:5097";
const browser = await chromium.launch({ channel: "chrome", headless: true });
let failed = 0;

// A meeting with twelve speakers (one with a very long name) and a 100-character URL in a line.
const URL = "https://docs.example.com/projects/claims-playback/meeting-notes/2026-12-18/version-final-final-2?tab=decisions";
const who = ["Александра Константиновна Позднякова-Вербицкая", ...Array.from({ length: 11 }, (_, i) => `Speaker ${i + 1}`)];
const vtt = "WEBVTT\n\n" + Array.from({ length: 40 }, (_, i) => {
  const t = s => `00:${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}.000`;
  return `${t(i * 20)} --> ${t(i * 20 + 15)}\n<v ${who[i % 12]}>Line ${i}${i === 7 ? ": " + URL : ""}</v>\n`;
}).join("\n");
const seed = await browser.newContext();
const pid = (await (await seed.request.get(`${base}/api/projects`)).json()).current_project_id;
const up = await seed.request.post(`${base}/transcribe`, { multipart: { project_id: pid,
  audio: { name: "Twelve speakers.vtt", mimeType: "text/vtt", buffer: Buffer.from(vtt) } } });
if (!up.ok()) throw new Error("import failed: " + up.status());
let meeting = null;
for (let i = 0; i < 300 && !meeting; i++) {
  meeting = (await (await seed.request.get(`${base}/api/projects/${pid}/sources`)).json()).sources
    .find(s => s.title === "Twelve speakers" && s.status === "ready");
  if (!meeting) await new Promise(r => setTimeout(r, 100));
}
await seed.close();
if (!meeting) throw new Error("the imported meeting never became ready");
const check = (ok, what) => { console.log(ok ? "✓" : "✗", what); if (!ok) failed++; };

for (const lang of ["ru", "en"]) for (const width of [1200, 1600]) {
  const ctx = await browser.newContext({ viewport: { width, height: 808 } });
  await ctx.addInitScript(l => localStorage.setItem("wb.lang", JSON.stringify(l)), lang);
  const page = await ctx.newPage();
  await page.goto(`${base}/#/meetings`);
  await page.locator("#t-rec").waitFor();
  const m = await page.evaluate(() => {
    const textLeft = el => {
      const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, { acceptNode: n => (n.textContent.trim() ? 1 : 2) });
      const range = document.createRange();
      range.selectNodeContents(walk.nextNode());
      return Math.round(range.getBoundingClientRect().left);
    };
    const centre = el => { const b = el.getBoundingClientRect(); return Math.round(b.left + b.width / 2); };
    const side = document.querySelector(".side");
    return {
      text: [".brand", ".proj", "#t-rec", ".nav-item", ".nav-item.settings"].map(s => textLeft(side.querySelector(s))),
      icons: [".brand .app-mark", ".proj .slot svg", "#t-rec .dotr", ".nav-item svg", ".nav-item.settings svg"].map(s => centre(side.querySelector(s))),
      today: textLeft(side.querySelector(".screen")),
      recFits: (r => r.scrollWidth <= r.clientWidth + 1)(document.querySelector("#t-rec")),
    };
  });
  const at = `${lang} ${width}`;
  check(new Set(m.text).size === 1, `${at}: one text axis (${m.text.join(", ")})`);
  check(new Set(m.icons).size === 1, `${at}: one icon centre line (${m.icons.join(", ")})`);
  check(m.today === m.icons[0] - 10, `${at}: Today starts at the icon slot (${m.today})`);
  check(m.recFits, `${at}: Record and its shortcut fit the button`);

  for (const [what, opener] of [["project menu", ".side .proj"], ["recording options", ".side .optbtn"]]) {
    await page.locator(opener).click();
    const box = await page.locator(".side .menu").first().boundingBox();
    check(box && box.x >= 0 && box.x + box.width <= width + 0.5 && box.y + box.height <= 808 + 0.5,
          `${at}: the ${what} is inside the window`);
    await page.keyboard.press("Escape");
    await page.locator(".side .menu").first().waitFor({ state: "detached" });
  }

  await page.goto(`${base}/#/meeting/${meeting.id}`);
  await page.locator(".ln").nth(10).waitFor();
  const t = await page.evaluate(() => {
    const spill = [...document.querySelectorAll(".tx, .md")].filter(e => e.scrollWidth > e.clientWidth + 1).length;
    const tops = [...document.querySelectorAll(".ptools .pchip, .ptools .pmore")].map(c => Math.round(c.getBoundingClientRect().top));
    const rows = {};
    for (const top of tops) rows[top] = (rows[top] || 0) + 1;
    return { spill, chips: tops.length, rows: Object.values(rows) };
  });
  check(t.spill === 0, `${at}: no line of text is wider than its box (${t.spill})`);
  check(t.chips < 4 || !t.rows.includes(1), `${at}: no chip alone on a line (${t.rows.join("/")})`);
  await ctx.close();
}
await browser.close();
if (failed) { console.error(`${failed} layout check(s) failed`); process.exit(1); }
