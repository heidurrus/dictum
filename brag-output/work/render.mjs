// /brag-slim for Dictum: every frame is the real app (served by the fake server) put into a state that is a pure
// function of the frame time, then captured. node render.mjs <base> <meetingId> <outDir> frames|stills [t1,t2,…]
import { chromium } from "/Users/Ruslan_Kipchakbayev/Documents/GitHub/gigaam-transcriber/frontend/node_modules/playwright-core/index.mjs";
import { readFileSync, mkdirSync } from "node:fs";

const [base, meetingId, outDir, mode, timesArg] = process.argv.slice(2);
const FPS = 30, DUR = 20, W = 1280, H = 720, DPR = 1.5;
mkdirSync(outDir, { recursive: true });

// ── timing helpers ───────────────────────────────────────────────────────────
const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const easeOut = p => 1 - Math.pow(1 - clamp(p), 3);
const easeInOut = p => { p = clamp(p); return p < .5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2; };
const prog = (t, t0, d = 0.25) => easeOut((t - t0) / d);
const lerp = (a, b, p) => a + (b - a) * p;
const spring = p => { p = clamp(p); return 1 - Math.exp(-6 * p) * Math.cos(9 * p); };

// The app as a window on the dot-matrix stage, or the camera pushed in on a part of it.
const WINDOW = { s: 0.78, x: 141, y: 150 };
function focus(rect, s, cx = 640, cy = 420) {          // rect centre → screen point (cx, cy) at scale s
  const [x, y, w, h] = rect;
  return { s, x: cx - s * (x + w / 2), y: cy - s * (y + h / 2) };
}
const camLerp = (a, b, p) => ({ s: lerp(a.s, b.s, p), x: lerp(a.x, b.x, p), y: lerp(a.y, b.y, p) });

// Dip through the stage colour around cuts: 3 frames out, 3 frames in.
function dip(t, t0, t1) {
  const fin = clamp((t - t0) / 0.1), fout = clamp((t1 - t) / 0.1);
  return 1 - Math.min(fin, fout);
}

const icon = "data:image/svg+xml;base64," + readFileSync("docs/design/icon/dictum-mac.svg").toString("base64");
const TYPED = "Remind me on Friday at ten to send Anna the photos";

// ── the states ───────────────────────────────────────────────────────────────
// R: element rects measured once per page with the camera at rest.
function stateAt(t, R) {
  const st = { cam: WINDOW, cap: null, dip: 0, cursor: null, title: null, reveal: [], text: [], styles: [] };
  const cap = (text, t0) => (st.cap = { text, p: prog(t, t0, 0.3) });

  if (t < 3) {                                               // 1 · hook
    st.page = "title";
    const blink = Math.floor(t / 0.5) % 2 === 0;
    st.title = { which: "hook", parts: { rec: blink ? 1 : 0.25, clock: 1, w0: prog(t, 0.5, .2), w1: prog(t, 0.75, .2), w2: prog(t, 1.0, .2), w3: prog(t, 1.25, .2) },
                 clock: `00:0${Math.min(2, Math.floor(t))}` };
    st.dip = dip(t, -1, 3);
  } else if (t < 7.5) {                                      // 2 · record → text, then the dive into "Today · 0 B"
    st.page = "meet";
    const lines = R.meet.ln.slice(0, 7);
    st.reveal.push({ sel: ".lines .ln", p: R.meet.ln.map((_, i) => (i < 7 ? prog(t, 3.25 + 0.5 * i, 0.3) : 0)), dy: 14 });
    const push = focus([260, 158, 656, 470], 1.0, 640, 430);
    let cam = camLerp(WINDOW, push, easeInOut((t - 3) / 4));
    if (t >= 7) cam = camLerp(cam, focus(R.meet.screen, 3.0, 640, 400), easeInOut((t - 7) / 0.5));
    st.cam = cam;
    if (t < 7) cap("Records any call. Transcribes it on your machine.", 3.25);
    st.dip = Math.max(dip(t, 3, 99), clamp((t - 7.4) / 0.1));
  } else if (t < 9.5) {                                      // 3 · private
    st.page = "title";
    st.title = { which: "bytes", parts: { big: spring((t - 7.5) / 0.45), h: prog(t, 7.75, .25) } };
    st.dip = dip(t, 7.5, 9.5);
  } else if (t < 13) {                                       // 4 · recap
    st.page = "meet";
    st.cam = focus([936, 158, 320, 470], 1.2, 640, 425);
    const n = R.meet.recapItems;
    st.reveal.push({ sel: ".side-card .summary h3, .side-card .summary li", p: Array.from({ length: n }, (_, i) => (t >= 12 ? 1 : prog(t, 9.75 + 0.25 * i, .25))), dy: 10 });
    if (t >= 12) st.reveal.push({ sel: ".side-card .summary li", p: [0, 1, 2].map(i => prog(t, 12.1 + 0.2 * i, .25)), dy: 10 });
    const tab = R.meet.actionsTab, cam = st.cam;
    const tx = cam.x + cam.s * (tab[0] + tab[2] / 2), ty = cam.y + cam.s * (tab[1] + tab[3] / 2);
    if (t >= 11.25) {
      const p = easeInOut((t - 11.25) / 0.6);
      st.cursor = { x: lerp(tx + 260, tx, p), y: lerp(ty + 300, ty, p), o: clamp((t - 11.25) / 0.15) * clamp((12.9 - t) / 0.1), press: t >= 11.95 && t < 12.1 };
    }
    st.click = t >= 12 ? "actions" : null;
    cap("The meeting, in three shapes.", 9.75);
    st.dip = dip(t, 9.5, 13);
  } else if (t < 16) {                                       // 5 · whisper
    st.page = "wh";
    st.cam = camLerp(focus([260, 170, 975, 460], 0.98, 640, 425), focus([260, 170, 975, 460], 1.04, 640, 425), (t - 13) / 3);
    const pressed = t >= 13.25 && t < 13.5;
    st.styles.push({ sel: ".cap-k", css: pressed ? { transform: "translateY(3px)", boxShadow: "none", background: "#26262A" } : { transform: "", boxShadow: "", background: "" } });
    const typed = TYPED.slice(0, Math.round(clamp((t - 13.5) / 1.25) * TYPED.length));
    const caret = t < 14.9 && Math.floor(t * 4) % 2 === 0 ? '<span style="display:inline-block;width:3px;height:22px;background:#EDEDEA;margin-left:3px;vertical-align:-3px"></span>' : "";
    st.text.push({ sel: ".said-big", html: t < 13.5 ? "Press and say what needs doing" : `«${typed}»${caret}` });
    st.reveal.push({ sel: "[data-bx^=anna]", p: [prog(t, 15, .3), prog(t, 15, .3)], dy: -16 });
    cap("A voice inbox.", 13.25);
    st.dip = dip(t, 13, 16);
  } else if (t < 18) {                                       // 6 · MCP
    st.page = "mcp";
    st.cam = camLerp(focus([492, 186, 464, 346], 1.22, 640, 430), focus([492, 186, 464, 346], 1.3, 640, 430), (t - 16) / 2);
    const b = R.mcp.claudeBtn, cam = st.cam;
    const bx = cam.x + cam.s * (b[0] + b[2] / 2), by = cam.y + cam.s * (b[1] + b[3] / 2);
    if (t >= 16.2) {
      const p = easeInOut((t - 16.2) / 0.55);
      st.cursor = { x: lerp(bx - 240, bx, p), y: lerp(by + 220, by, p), o: clamp((t - 16.2) / 0.15) * clamp((17.9 - t) / 0.1), press: t >= 16.95 && t < 17.1 };
    }
    st.click = t >= 17 ? "claude" : null;
    cap("Ask your own AI.", 16.25);
    st.dip = dip(t, 16, 18);
  } else {                                                   // 7 · outro
    st.page = "title";
    st.title = { which: "out", parts: { icon: spring((t - 18) / 0.5), name: prog(t, 18.15, .3), line: prog(t, 18.3, .3), url: prog(t, 18.45, .3) } };
    st.dip = dip(t, 18, 99);
  }
  return st;
}

// ── the page side ────────────────────────────────────────────────────────────
const PAGE_CSS = `
  *, *::before, *::after { animation: none !important; transition: none !important; caret-color: transparent !important; }
  :focus, :focus-visible { outline: none !important; }
  html, body { background-color: #050506 !important; background-image: radial-gradient(rgba(237,237,234,.07) 1px, transparent 1.5px) !important; background-size: 5px 5px !important; }
  .shell { transform-origin: 0 0; border-radius: 14px; overflow: hidden; box-shadow: 0 40px 120px rgba(0,0,0,.7), 0 0 0 1px #2A2A2E; background: var(--bg); }
  #bx-cap { position: fixed; left: 0; right: 0; top: 0; height: 132px; z-index: 9000; pointer-events: none; display: flex; align-items: center; justify-content: center;
    background: linear-gradient(to bottom, #050506 0%, #050506 72%, rgba(5,5,6,0) 100%); height: 150px; }
  #bx-cap span { font: 600 40px/1.1 Inter, -apple-system, system-ui, sans-serif; letter-spacing: -.02em; color: #EDEDEA; padding-bottom: 18px; }
  #bx-dip { position: fixed; inset: 0; z-index: 9600; background: #050506; pointer-events: none; }
  #bx-cursor { position: fixed; left: 0; top: 0; z-index: 9500; pointer-events: none; width: 26px; height: 26px; transform-origin: 3px 3px; }
  #bx-title { position: fixed; inset: 0; z-index: 9400; display: none; align-items: center; justify-content: center; text-align: center; color: #EDEDEA;
    background-color: #050506; background-image: radial-gradient(rgba(237,237,234,.07) 1px, transparent 1.5px); background-size: 5px 5px;
    font-family: Inter, -apple-system, system-ui, sans-serif; line-height: 1.15; }
  #bx-title > div { display: none; flex-direction: column; align-items: center; }
  .bx-px { font-family: Doto, "JetBrains Mono", monospace; font-weight: 900; letter-spacing: .02em; font-variant-numeric: tabular-nums; }
  .bx-rec { display: flex; align-items: center; gap: 18px; color: #FF453A; margin-bottom: 34px; }
  .bx-rec .dot { width: 20px; height: 20px; border-radius: 50%; background: #FF453A; box-shadow: 0 0 24px rgba(255,69,58,.6); }
  .bx-rec .lab { font-size: 34px; letter-spacing: .12em; }
  .bx-rec .clock { font-size: 72px; line-height: 1; }
  .bx-h { font-weight: 600; font-size: 84px; line-height: 1.05; letter-spacing: -.035em; }
  .bx-h span { display: inline-block; }
  .bx-big { font-size: 150px; line-height: 1; color: #EDEDEA; }
  .bx-sub { margin-top: 30px; font-weight: 600; font-size: 52px; line-height: 1.15; letter-spacing: -.02em; }
  .bx-out img { width: 190px; height: 190px; filter: drop-shadow(0 24px 60px rgba(0,0,0,.6)); }
  .bx-name { margin-top: 22px; font-weight: 600; font-size: 72px; line-height: 1.1; letter-spacing: -.03em; }
  .bx-line { margin-top: 14px; font: 500 20px/1.2 "JetBrains Mono", monospace; letter-spacing: .14em; color: #A3A29C; }
  .bx-url { margin-top: 26px; font-weight: 500; font-size: 30px; color: #EDEDEA; border: 1px solid #303035; border-radius: 999px; padding: 10px 26px; }
`;
const TITLE_HTML = `
  <div data-t="hook"><div class="bx-rec"><span class="dot" data-p="rec"></span><span class="bx-px lab" data-p="rec">REC</span><span class="bx-px clock"></span></div>
    <div class="bx-h"><span data-p="w0">The</span> <span data-p="w1">meeting,</span> <span data-p="w2">on</span> <span data-p="w3">record.</span></div></div>
  <div data-t="bytes"><div class="bx-px bx-big" data-p="big">0 BYTES</div><div class="bx-sub" data-p="h">Sent by Dictum.</div></div>
  <div data-t="out" class="bx-out"><img data-p="icon" src="${icon}" alt=""><div class="bx-name" data-p="name">Dictum</div>
    <div class="bx-line" data-p="line">FREE · MAC &amp; WINDOWS · OPEN SOURCE</div><div class="bx-url" data-p="url">getdictum.app</div></div>`;
const CURSOR_SVG = `<svg viewBox="0 0 26 26" width="26" height="26"><path d="M3 2.5v19.2l5.1-4.6 3.4 7.4 3.3-1.5-3.3-7.2 6.9-.3z" fill="#fff" stroke="#0B0B0C" stroke-width="1.6" stroke-linejoin="round"/></svg>`;

function apply(st) {
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const shell = $(".shell");
  if (shell && st.cam) shell.style.transform = `translate(${st.cam.x}px, ${st.cam.y}px) scale(${st.cam.s})`;
  const cap = $("#bx-cap");
  if (st.cap) { cap.style.display = "flex"; cap.firstChild.textContent = st.cap.text; cap.firstChild.style.opacity = st.cap.p; cap.firstChild.style.transform = `translateY(${(1 - st.cap.p) * 10}px)`; }
  else cap.style.display = "none";
  $("#bx-dip").style.opacity = st.dip;
  const cur = $("#bx-cursor");
  if (st.cursor) { cur.style.display = "block"; cur.style.opacity = st.cursor.o; cur.style.transform = `translate(${st.cursor.x - 3}px, ${st.cursor.y - 3}px) scale(${st.cursor.press ? 0.82 : 1})`; }
  else cur.style.display = "none";
  const title = $("#bx-title");
  if (st.title) {
    title.style.display = "flex";
    for (const d of title.children) d.style.display = d.dataset.t === st.title.which ? "flex" : "none";
    const box = title.querySelector(`[data-t="${st.title.which}"]`);
    for (const el of box.querySelectorAll("[data-p]")) {
      const p = st.title.parts[el.dataset.p] ?? 1;
      el.style.opacity = clampIn(p);
      el.style.transform = el.dataset.p === "icon" || el.dataset.p === "big" ? `scale(${0.6 + 0.4 * p})` : `translateY(${(1 - p) * 18}px)`;
    }
    if (st.title.clock) box.querySelector(".clock").textContent = st.title.clock;
  } else title.style.display = "none";
  for (const r of st.reveal) $$(r.sel).forEach((e, i) => {
    const p = r.p[i] ?? 1;
    e.style.opacity = p; e.style.transform = p < 1 ? `translateY(${(1 - p) * r.dy}px)` : "";
    if (e.dataset.h) { e.style.overflow = "hidden"; e.style.height = p < 1 ? `${p * Number(e.dataset.h)}px` : ""; e.style.marginTop = p < 1 ? "0" : ""; }
  });
  for (const x of st.text) { const e = $(x.sel); if (e) e.innerHTML = x.html; }
  for (const x of st.styles) $$(x.sel).forEach(e => Object.assign(e.style, x.css));
  function clampIn(p) { return Math.max(0, Math.min(1, p)); }
}

// ── run ──────────────────────────────────────────────────────────────────────
const browser = await chromium.launch({ channel: "chrome", headless: true });
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: DPR, colorScheme: "dark" });
await ctx.addInitScript(() => { localStorage.setItem("wb.lang", '"en"'); Object.defineProperty(navigator, "platform", { get: () => "MacIntel" }); });

async function open(hash, ready) {
  const p = await ctx.newPage();
  await p.goto(`${base}/${hash}`);
  await p.locator(ready).first().waitFor();
  await p.addStyleTag({ content: PAGE_CSS });
  await p.evaluate(([titleHtml, cursorSvg]) => {
    const add = (id, html) => { const d = document.createElement("div"); d.id = id; d.innerHTML = html; document.body.appendChild(d); };
    add("bx-cap", "<span></span>"); add("bx-title", titleHtml); add("bx-cursor", cursorSvg); add("bx-dip", "");
  }, [TITLE_HTML, CURSOR_SVG]);
  await p.evaluate(() => document.fonts.ready);
  await p.waitForTimeout(600);
  return p;
}
const pages = {
  title: await open("#/meetings", ".rows .tr"),
  meet: await open(`#/meeting/${meetingId}`, ".lines .ln"),
  wh: await open("#/whisper", ".voice"),
  mcp: await open("#/settings/mcp", ".mcp-card"),
};
// Rects with the camera at rest (no transform).
const rects = async (p, fn) => p.evaluate(fn);
const R = {
  meet: await rects(pages.meet, () => {
    const r = e => { const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; };
    return { ln: [...document.querySelectorAll(".lines .ln")].map(r), screen: r(document.querySelector(".side .screen")),
             actionsTab: r([...document.querySelectorAll(".rc-tabs button")].find(b => /Actions/.test(b.textContent))),
             recapItems: document.querySelectorAll(".side-card .summary h3, .side-card .summary li").length };
  }),
  mcp: await rects(pages.mcp, () => {
    const b = [...document.querySelectorAll(".mcp-app")].find(a => a.dataset.app === "claude").querySelector("button").getBoundingClientRect();
    return { claudeBtn: [b.x, b.y, b.width, b.height] };
  }),
};
await pages.wh.evaluate(() => {
  const item = [...document.querySelectorAll(".witem")].find(w => /Send Anna/.test(w.textContent));
  item.dataset.bx = "anna-item";
  let h = item.previousElementSibling;
  if (h && h.classList.contains("wsec")) h.dataset.bx = "anna-head";
  for (const e of document.querySelectorAll("[data-bx^=anna]")) e.dataset.h = e.getBoundingClientRect().height;   // it opens to this height
});
console.log(JSON.stringify(R));

const clicked = new Set();
async function frame(f, path) {
  const t = f / FPS;
  const st = stateAt(t, R);
  const page = pages[st.page];
  if (st.click === "actions" && !clicked.has("actions")) {
    clicked.add("actions");
    await page.locator(".rc-tabs button", { hasText: "Actions" }).click({ force: true });
    await page.waitForTimeout(400);
  }
  if (st.click === "claude" && !clicked.has("claude")) {
    clicked.add("claude");
    await page.locator('.mcp-app[data-app="claude"] button').click({ force: true });
    await page.waitForTimeout(800);
  }
  await page.evaluate(apply, st);
  await page.screenshot({ path });
}

if (mode === "stills") {
  const times = timesArg.split(",").map(Number).sort((a, b) => a - b);
  for (const t of times) await frame(Math.round(t * FPS), `${outDir}/still-${t.toFixed(2)}.png`);
} else {
  const N = Math.round(DUR * FPS);
  for (let f = 0; f < N; f++) {
    await frame(f, `${outDir}/f${String(f).padStart(4, "0")}.png`);
    if (f % 60 === 0) console.log("frame", f);
  }
}
await browser.close();
