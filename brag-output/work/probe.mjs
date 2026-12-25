import { chromium } from "/Users/Ruslan_Kipchakbayev/Documents/GitHub/gigaam-transcriber/frontend/node_modules/playwright-core/index.mjs";
const [base, id, out] = process.argv.slice(2);
const b = await chromium.launch({ channel: "chrome", headless: true });
const ctx = await b.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1.5, colorScheme: "dark" });
await ctx.addInitScript(() => { localStorage.setItem("wb.lang", '"en"'); Object.defineProperty(navigator, "platform", { get: () => "MacIntel" }); });
const p = await ctx.newPage();
for (const [n, h, sel] of [["meet", `#/meeting/${id}`, ".ln"], ["wh", "#/whisper", ".voice"], ["mcp", "#/settings/mcp", ".mcp-card"]]) {
  await p.goto(`${base}/${h}`); await p.locator(sel).first().waitFor(); await p.waitForTimeout(800);
  await p.screenshot({ path: `${out}/probe-${n}.png` });
  console.log(n, JSON.stringify(await p.evaluate(() => {
    const r = s => [...document.querySelectorAll(s)].map(e => { const b = e.getBoundingClientRect(); return [Math.round(b.x), Math.round(b.y), Math.round(b.width), Math.round(b.height)]; });
    return { tcard: r(".tcard"), ln: r(".lines .ln"), screen: r(".side .screen"), side: r(".side-card"), li: r(".side-card .summary li"), tabs: r(".rc-tabs button"),
             voice: r(".voice"), said: r(".said-big"), witem: r(".witem"), mcp: r(".mcp-card"), apps: r(".mcp-app"), font: getComputedStyle(document.body).fontFamily };
  })));
}
await b.close();
