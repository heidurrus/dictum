<script>
  // What Диктум shows follows one state object from the server (core/overlay.py, app.overlay_state), pushed by the panel:
  //   {mode, lang, elapsed, mic, sys, mic_quiet, mic_error, left, progress, job, what, text, items, source_id}
  // mode: idle | rec | pause | quiet | whisper | parse | caught | work | done | error.
  // The panel reads the hit areas from here (`shapes`), so clicks beside him go to whatever is underneath, and tells the
  // page where the pointer is: the panel never becomes the key window, so the page gets no mouse events of its own.
  import { onMount, tick } from "svelte";
  import Icon from "../components/Icon.svelte";
  import { DICTS } from "../lib/i18n.js";
  import { createRobot, BOX } from "./robot.js";

  const query = new URLSearchParams(location.search);
  const k = Number(query.get("k")) || .85;
  const MOOD = { idle: "idle", rec: "rec", pause: "pause", quiet: "sleep", whisper: "whisper", parse: "work", caught: "happy",
                 work: "work", done: "done", error: "sad" };
  const KIND = { task: "check", note: "pencil", remind: "bell", idea: "bulb" };
  const calm = matchMedia("(prefers-reduced-motion: reduce)");

  let st = $state({ mode: "idle", lang: query.get("lang") || "ru" });
  let place = $state({ kind: "ledge", side: "right" });       // ledge: on a window; floor; peek: a full-screen app
  let hot = $state("");                                        // the button under the pointer
  let near = $state(false);                                    // the pointer is on him or on the plate
  let pressed = $state("");
  let robotOn = $state(true);
  let cv = $state(null), plate = $state(null);

  const t = (key, vars = {}) => {
    let s = (DICTS[st.lang] || DICTS.en)[key] ?? key;
    for (const [n, v] of Object.entries(vars)) s = s.replaceAll(`{${n}}`, v);
    return s;
  };
  const clock = s => { s = Math.max(0, Math.floor(s || 0)); const m = Math.floor(s / 60), h = Math.floor(m / 60);
    return (h ? h + ":" + String(m % 60).padStart(2, "0") : m) + ":" + String(s % 60).padStart(2, "0"); };
  function due(ts) {
    if (ts == null) return "";
    const d = new Date(ts * 1000), day = new Date(), loc = st.lang === "en" ? "en-GB" : "ru-RU";
    day.setHours(0, 0, 0, 0);
    const time = d.toLocaleTimeString(loc, { hour: "2-digit", minute: "2-digit" });
    const off = Math.floor((d - day) / 864e5);
    if (off === 0) return t("wh.today_at", { time });
    if (off === 1) return t("wh.tomorrow_at", { time });
    return d.toLocaleDateString(loc, { day: "numeric", month: "short" }) + ", " + time;
  }

  const hiding = $derived(place.kind === "peek" && !near && !["whisper", "parse", "caught", "quiet", "done", "error"].includes(st.mode));
  const airborne = $derived(place.kind === "air");
  // At rest the plate appears only under the pointer; a finished transcript keeps it, he puts the sheet down after a while.
  const open = $derived(!airborne && !hiding && (st.mode !== "idle" || near));
  let sheetDown = $state(false);
  $effect(() => {
    if (st.mode !== "done") { sheetDown = false; return; }
    const id = setTimeout(() => (sheetDown = true), 14000);
    return () => clearTimeout(id);
  });
  const mood = $derived(airborne ? "air" : hiding ? "peek" : st.mode === "done" && sheetDown ? "idle" : MOOD[st.mode] || "idle");
  const first = $derived((st.items || [])[0]);
  const more = $derived(Math.max(0, (st.items || []).length - 1));

  let robot = null, visible = true, last = 0, raf = 0, sent = "", poked = 0;

  // The values are read before the optional calls: `robot?.f(x)` with no robot yet would not track x.
  $effect(() => { const m = mood, stand = place.kind === "floor"; robot?.setMood(poked ? "happy" : m, { stand }); wake(); });
  $effect(() => { const v = st.mode === "rec" ? Math.max(st.mic || 0, st.sys || 0) : 0; robot?.setLevel(v); });
  $effect(() => { const v = st.mode === "work" ? (st.progress || 0) / 100 : .5; robot?.setProgress(v); });
  $effect(() => { st; place; open; hot; near; tick().then(shapes); });

  function post(message) { window.webkit?.messageHandlers?.dictum?.postMessage(JSON.stringify(message)); }

  // [{id, x, y, w, h}] in the panel's px, buttons first. He is dragged by "body" and "button"; "plate" only keeps the clicks.
  function shapes() {
    const out = [];
    if (open && plate) {
      for (const b of plate.querySelectorAll("button")) out.push(box(b.dataset.act, b));
      out.push(box("plate", plate));
    }
    if (robot && cv) {
      const { left, top } = cv.getBoundingClientRect(), s = robot.spots();
      const [bx, by] = s.button, r = 21;
      if (!hiding && !airborne) out.push({ id: "button", x: left + (bx - r) * k, y: top + (by - r) * k, w: 2 * r * k, h: 2 * r * k, round: true });
      const [x0, y0, x1, y1] = s.body, bottom = hiding ? Math.min(y1, BOX.seat + 14) : y1;
      out.push({ id: "body", x: left + (x0 - 10) * k, y: top + y0 * k, w: (x1 - x0 + 20) * k, h: Math.max(0, bottom - y0) * k });
    } else if (cv) out.push({ id: "body", x: cv.offsetLeft, y: cv.offsetTop, w: 0, h: 0 });
    const flat = out.map(o => ({ ...o, x: Math.round(o.x), y: Math.round(o.y), w: Math.round(o.w), h: Math.round(o.h) }));
    const key = JSON.stringify(flat);
    if (key !== sent) { sent = key; post({ type: "shapes", shapes: flat }); }
    return flat;
  }
  // The plate stays while the pointer crosses the gap from him to its buttons, and a moment longer once it has left: there
  // is nothing to hit in the gap, so without this the buttons were gone before anyone could reach them.
  const LINGER = 700;
  let leaving = 0;
  function hover(on) {
    if (on) { clearTimeout(leaving); leaving = 0; near = true; }
    else if (near && !leaving) leaving = setTimeout(() => { leaving = 0; near = false; }, LINGER);
  }
  function between(x, y) {
    const all = JSON.parse(sent || "[]").filter(s => s.id === "body" || s.id === "plate"), pad = 16;
    return all.length > 0 && x >= Math.min(...all.map(s => s.x)) - pad && x <= Math.max(...all.map(s => s.x + s.w)) + pad
      && y >= Math.min(...all.map(s => s.y)) - pad && y <= Math.max(...all.map(s => s.y + s.h)) + pad;
  }

  function box(id, el) { const r = el.getBoundingClientRect(); return { id, x: r.x, y: r.y, w: r.width, h: r.height }; }

  // 30 frames a second while he moves, 8 checks a second while he sits still.
  function frame(now) {
    raf = 0;
    if (!visible || !robot) return;
    const gap = robot.still ? 120 : 30;
    if (now - last >= gap) {
      const drew = robot.step(Math.min(.1, (now - last) / 1000), { calm: calm.matches });
      last = now;
      if (drew && (now - shapesAt > 200)) { shapesAt = now; shapes(); }
    }
    if (robot.still && !timer) { timer = setTimeout(() => { timer = 0; wake(); }, 110); return; }
    raf = requestAnimationFrame(frame);
  }
  let timer = 0, shapesAt = 0;
  function wake() { if (!raf && visible && robot) raf = requestAnimationFrame(frame); }

  onMount(() => {
    try {
      robot = createRobot(cv, { scale: k });
      robot.setMood(mood, { stand: place.kind === "floor", instant: true });
      document.fonts?.ready.then(() => robot.relabel());
    } catch (e) {                       // no WebGL: the plate alone still controls the recording
      robotOn = false;
      post({ type: "error", message: String(e) });
    }
    window.overlay = {
      push(next) { st = next; },
      place(next) { const landed = place.kind === "air" && next.kind !== "air"; place = next; if (landed) { robot?.kick(-.12); wake(); } robot?.setLean(next.lean || 0); },
      pointer(x, y, on, id) {
        hover(on || (near && between(x, y))); hot = id || "";
        if (cv && robot) { const r = cv.getBoundingClientRect(); robot.setLook((x - (r.x + r.width / 2)) / 420, (y - (r.y + r.height * .38)) / 320); wake(); }
      },
      away() { hover(false); hot = ""; robot?.setLook(0, 0); wake(); },
      press(id) { pressed = id; setTimeout(() => (pressed = ""), 160); if (id === "button") robot?.kick(-.03); },
      poke() { clearTimeout(poked); robot?.kick(-.08); poked = setTimeout(() => (poked = 0, wakeMood()), 1500); wakeMood(); },
      show(on) { visible = on; last = performance.now(); if (on) { sent = ""; tick().then(shapes); wake(); } },
      shapes,
      // For packaging/macos/overlay_demo.py --check: is the page being painted, and what is on the canvas.
      async probe() {
        const frames = await new Promise(done => { let n = 0; const t0 = performance.now(), f = () => { n++; performance.now() - t0 > 500 ? done(n) : requestAnimationFrame(f); };
          requestAnimationFrame(f); setTimeout(() => done(n), 900); });
        robot?.kick(-.001); robot?.step(.03);
        const gl = cv?.getContext("webgl2");
        return JSON.stringify({ visibility: document.visibilityState, frames, robot: robotOn, mood: robot?.mood, lost: gl?.isContextLost(), dpr: devicePixelRatio,
                                size: [innerWidth, innerHeight], picture: cv?.toDataURL("image/png") });
      },
    };
    wake();
    tick().then(() => { shapes(); post({ type: "ready" }); });
    return () => { cancelAnimationFrame(raf); clearTimeout(timer); clearTimeout(leaving); };
  });
  function wakeMood() { robot?.setMood(poked ? "happy" : mood, { stand: place.kind === "floor" }); wake(); }
</script>

{#snippet btn(act, icon, label, { cls = "", text = false } = {})}
  <button type="button" class="b {cls}" class:i={!text} class:hot={hot === act} class:down={pressed === act} data-act={act} aria-label={label} tabindex="-1">
    <Icon name={icon} size={14} />{#if text}{label}{/if}</button>
{/snippet}
{#snippet meter(v, cls)}
  <span class="m {cls}">{#each Array(11) as _, i (i)}<i class:on={v * 11 > i + .3}></i>{/each}</span>
{/snippet}

<div class="scene" style:--k={k}>
  <canvas bind:this={cv} class:gone={!robotOn} style:width="{BOX.w * k}px" style:height="{BOX.h * k}px" aria-label="Диктум"></canvas>
  {#if open}
    <div class="plate {place.side}" bind:this={plate} role="status">
      {#if st.mode === "idle"}
        <div class="row tight">{@render btn("record", "rec", t("ov.record"), { text: true })}{@render btn("whisper", "mic", t("ov.whisper"), { text: true })}</div>
      {:else if st.mode === "rec"}
        <div class="row"><span class="px live">{clock(st.elapsed)}</span>
          <span class="ms">{@render meter(st.sys || 0, "")}{@render meter(st.mic || 0, "me")}</span>
          <span class="acts">{@render btn("pause", "pause", t("ov.pause"))}{@render btn("stop", "stop", t("ov.stop"), { cls: "r" })}</span></div>
        {#if st.mic_quiet || st.mic_error}<div class="note warn"><Icon name="warn" size={14} />{t(st.mic_error ? "ov.mic_error" : "ov.mic_quiet")}</div>{/if}
      {:else if st.mode === "pause"}
        <div class="row"><span class="px">{clock(st.elapsed)}</span><span class="dim">{t("ov.paused")}</span>
          <span class="acts">{@render btn("resume", "play", t("ov.resume"))}{@render btn("stop", "stop", t("ov.stop"), { cls: "r" })}</span></div>
      {:else if st.mode === "quiet"}
        <div class="row"><span>{t("ov.asleep")} <span class="mono">{clock(st.left)}</span></span>{@render btn("keep", "play", t("ov.keep"), { cls: "y", text: true })}</div>
      {:else if st.mode === "whisper"}
        <div class="row top"><span class="said" class:dim={!st.text}>{st.text || t("ov.listening")}</span>{@render btn("whisper_stop", "stop", t("ov.finish"), { cls: "r" })}</div>
      {:else if st.mode === "parse"}
        <div class="row wide"><span class="sp"></span><span>{t("ov.parsing")}</span></div>
      {:else if st.mode === "caught"}
        <div class="card"><span class="kind"><Icon name={KIND[first?.kind] || "pencil"} size={14} />{t("wh.kind." + (first?.kind || "note"))}{first?.due_at ? " · " + due(first.due_at) : ""}</span>
          <span class="said">{first?.title || first?.text || ""}</span>
          {#if more}<span class="dim">{t("ov.more", { n: more })}</span>{/if}
          <span class="acts">{@render btn("whisper_save", "check", t("ov.save"), { cls: "w", text: true })}{@render btn("whisper_drop", "close", t("ov.drop"))}</span></div>
      {:else if st.mode === "work"}
        <div class="row"><span>{t(st.what === "summarize" ? "ov.summing" : "ov.working")} <span class="mono">{Math.round(st.progress || 0)}%</span></span>{#if st.job}{@render btn("cancel_job", "close", t("ov.cancel"))}{/if}
          <span class="bar"><i style:width="{st.progress || 0}%"></i></span></div>
      {:else if st.mode === "done"}
        <div class="row"><span>{t("ov.done")}</span><span class="acts">{@render btn("open_done", "open", t("ov.open"), { cls: "w", text: true })}{@render btn("dismiss", "close", t("ov.dismiss"))}</span></div>
      {:else if st.mode === "error"}
        <div class="row"><span>{t("ov.failed")}</span><span class="acts">{@render btn("open_done", "open", t("ov.open"), { cls: "w", text: true })}{@render btn("dismiss", "close", t("ov.dismiss"))}</span></div>
      {/if}
    </div>
  {/if}
</div>

<style>
  .scene { --k: .85; position: fixed; inset: 0; }
  canvas { position: absolute; left: 50%; bottom: 0; transform: translateX(-50%); display: block; }
  canvas.gone { visibility: hidden; }
  /* its lower edge is a little above the seat, so it never covers the window he sits on */
  .plate { position: absolute; bottom: calc(99px * var(--k)); max-width: 330px; background: #0E0E10; border: 1px solid #303035; border-radius: 14px;
    box-shadow: 0 10px 26px rgba(0,0,0,.36); animation: in .2s cubic-bezier(.2,.8,.2,1); overflow: hidden; white-space: nowrap; }
  .plate.right { left: calc(50% + 100px * var(--k)); --from: -10px; }
  .plate.left { right: calc(50% + 112px * var(--k)); --from: 10px; }
  @keyframes in { from { transform: translateX(var(--from)); opacity: 0; } }
  .row { position: relative; display: flex; align-items: center; gap: 12px; min-height: 46px; padding: 5px 5px 5px 14px; }
  .row.wide { padding-right: 16px; }
  .row.tight { padding: 5px; gap: 6px; }
  .row.top { align-items: flex-end; white-space: normal; padding-top: 12px; padding-bottom: 5px; width: 290px; }
  .row.top .said { flex: 1; padding-bottom: 8px; }
  .acts { display: flex; gap: 6px; }
  .b { height: 36px; padding: 0 13px; display: inline-flex; align-items: center; justify-content: center; gap: 7px; flex: none; border: 1px solid #303035;
    border-radius: 999px; background: #1C1C1F; color: #EDEDEA; font: 500 13px/1 "Inter", -apple-system, sans-serif; transition: background .14s, transform .1s; }
  .b.i { width: 36px; padding: 0; }
  .b.hot { background: #2A2A2E; }
  .b.down { transform: scale(.93); }
  .b.r { background: #FF453A; border-color: #FF453A; color: #160403; }
  .b.r.hot { background: #FF6057; }
  .b.w { background: #EDEDEA; border-color: #EDEDEA; color: #0B0B0C; }
  .b.w.hot { background: #FFF; }
  .b.y { background: #2A2110; border-color: #5B4513; color: #FBD35A; }
  .b.y.hot { background: #3A2E14; }
  .px { font: 900 25px/1 "Doto", "JetBrains Mono", monospace; letter-spacing: .02em; color: #A3A29C; font-variant-numeric: tabular-nums; }
  .px.live { color: #FF453A; }
  .mono { font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 12px; font-variant-numeric: tabular-nums; }
  .dim { color: #A3A29C; }
  .ms { display: flex; flex-direction: column; gap: 4px; }
  .m { display: flex; gap: 2px; }
  .m i { width: 3px; height: 10px; border-radius: 1px; background: #35353A; }
  .m i.on { background: #EDEDEA; }
  .m.me i.on { background: #FF453A; }
  .note { display: flex; align-items: center; gap: 7px; padding: 0 14px 11px; }
  .warn { color: #FBD35A; }
  .said { font-size: 14px; line-height: 20px; white-space: normal; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 5; line-clamp: 5; overflow: hidden; }
  .card { display: flex; flex-direction: column; gap: 6px; padding: 13px 14px 10px; width: 290px; }
  .card .kind { display: flex; align-items: center; gap: 6px; color: #A3A29C; }
  .card .acts { margin: 6px 0 0 -4px; }
  .bar { position: absolute; left: 14px; right: 14px; bottom: 0; height: 2px; background: #26262A; }
  .bar i { display: block; height: 2px; background: #EDEDEA; transition: width .4s; }
  .sp { width: 14px; height: 14px; border-radius: 50%; border: 2px solid #404046; border-top-color: #EDEDEA; animation: ro 1s linear infinite; }
  @keyframes ro { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .plate, .sp { animation: none; } .b, .bar i { transition: none; } }
</style>
