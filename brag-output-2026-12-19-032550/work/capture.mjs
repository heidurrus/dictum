// Captures the real Dictum UI (served by the patched test server on a throwaway data folder) at 1600×900 CSS px × 2,
// and measures where the moving parts are, for the Hyperframes composition. node capture.mjs <base> <meetingId> <outDir>
import { chromium } from "/Users/Ruslan_Kipchakbayev/Documents/GitHub/gigaam-transcriber/frontend/node_modules/playwright-core/index.mjs";
import { writeFileSync } from "node:fs";

const [base, meetingId, out] = process.argv.slice(2);
const W = 1600, H = 900, DPR = 2;
const browser = await chromium.launch({ channel: "chrome", headless: true });
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: DPR, colorScheme: "dark" });
await ctx.addInitScript(() => { localStorage.setItem("wb.lang", '"en"'); Object.defineProperty(navigator, "platform", { get: () => "MacIntel" }); });
const page = await ctx.newPage();
const CALM = `*, *::before, *::after { animation-play-state: paused !important; transition: none !important; caret-color: transparent !important; }
  :focus, :focus-visible { outline: none !important; }`;
const rect = sel => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; }, sel);
const rects = sel => page.evaluate(s => [...document.querySelectorAll(s)].map(e => { const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; }), sel);
const shot = async name => { await page.addStyleTag({ content: CALM }); await page.mouse.move(W - 2, H - 2); await page.waitForTimeout(300); await page.screenshot({ path: `${out}/${name}.png` }); };
const M = {};

// 1 · the live recording: Record → consent → the meeting records, three lines arrive a second apart
await page.goto(`${base}/#/meetings`);
await page.locator("#t-rec").waitFor();
await page.locator("#t-rec").click();
const consent = page.locator(".sheet .btn.rec");
if (await consent.isVisible().catch(() => false)) await consent.click();
await page.locator(".recscreen").waitFor({ timeout: 15000 });
const liveId = page.url().split("/meeting/")[1]?.split("/")[0];
await page.request.fetch(`${base}/api/sources/${liveId}`, { method: "PATCH", data: { title: "Spring launch · planning" } });
await page.waitForFunction(() => document.querySelectorAll(".lines .ln").length >= 3, null, { timeout: 20000 });
await page.waitForTimeout(1500);
await page.evaluate(() => { const t = document.querySelector(".mt-title"); if (t) t.textContent = "Spring launch · planning"; });
await shot("live");
M.live = { lines: await rects(".lines .ln"), clock: await rect(".rs-clock"), recscreen: await rect(".recscreen"), tcard: await rect(".tcard"),
           title: await rect(".mt-title"), stop: await rect(".mh-acts .btn.rec"), clockText: await page.locator(".rs-clock").textContent() };
await page.locator(".mh-acts .btn.rec").click();          // stop, so the recorder is not left running
await page.waitForTimeout(1500);

// 2 · the finished meeting: transcript, the brief recap; then the Actions recap
await page.goto(`${base}/#/meeting/${meetingId}`);
await page.locator(".lines .ln").first().waitFor();
await page.waitForTimeout(500);
await shot("meeting-brief");
M.meeting = { lines: await rects(".lines .ln"), tcard: await rect(".tcard"), side: await rect(".side-card"),
              recap: await rects(".side-card .summary h3, .side-card .summary li"),
              actionsTab: await page.evaluate(() => { const b = [...document.querySelectorAll(".rc-tabs button")].find(x => /Actions/.test(x.textContent)).getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; }),
              today: await rect(".side .screen") };
await page.locator(".rc-tabs button", { hasText: "Actions" }).click();
await page.waitForTimeout(600);
await shot("meeting-actions");
M.meetingActions = { recap: await rects(".side-card .summary li") };

// 3 · Whisper: the panel before (the line empty, the reminder not in the inbox yet) and after
await page.goto(`${base}/#/whisper`);
await page.locator(".voice").waitFor();
await page.waitForTimeout(400);
const anna = () => page.evaluate(() => {
  const item = [...document.querySelectorAll(".witem")].find(w => /Send Anna/.test(w.textContent));
  const head = item.previousElementSibling?.classList.contains("wsec") ? item.previousElementSibling : null;
  const r = e => { const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; };
  return { item: r(item), head: head ? r(head) : null };
});
M.whisper = { said: await rect(".said-big"), keys: await rects(".voice .cap-k"), voice: await rect(".voice"), inbox: await rect(".winbox"), ...(await anna()) };
await shot("whisper-after");
await page.evaluate(() => {
  document.querySelector(".said-big").innerHTML = "&nbsp;";
  const item = [...document.querySelectorAll(".witem")].find(w => /Send Anna/.test(w.textContent));
  const head = item.previousElementSibling?.classList.contains("wsec") ? item.previousElementSibling : null;
  item.style.display = "none"; if (head) head.style.display = "none";
});
await shot("whisper-before");

// 4 · MCP: Claude Desktop before and after Connect
await page.goto(`${base}/#/settings/mcp`);
await page.locator(".mcp-card").waitFor();
await page.waitForTimeout(400);
M.mcp = { card: await rect(".mcp-card"), claude: await rect('.mcp-app[data-app="claude"]'), connect: await rect('.mcp-app[data-app="claude"] button') };
await shot("mcp-before");
await page.locator('.mcp-app[data-app="claude"] button').click();
await page.waitForTimeout(900);
await shot("mcp-after");
M.mcpAfter = { claude: await rect('.mcp-app[data-app="claude"]') };

M.viewport = { width: W, height: H, dpr: DPR };
writeFileSync(`${out}/measure.json`, JSON.stringify(M, null, 1));
console.log(JSON.stringify({ liveClock: M.live.clockText, lines: M.live.lines.length }));
await browser.close();
