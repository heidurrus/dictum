<script>
  // Шепнуть (spec 5.0 C7; 6.1 look): the voice panel (the keys, then the words as they are spoken, then what was said)
  // and one card per parsed item (kind, title, due, project; Сохранить / Переговорить / Отменить); on the right the
  // inbox (filters, search, Сегодня / Вчера / Раньше, tick, delete with undo). The inbox ignores the current project.
  import Icon from "../components/Icon.svelte";
  import PopMenu from "../components/PopMenu.svelte";
  import { api } from "../lib/api.js";
  import { comboLabel, comboParts, DEFAULT_HOTKEYS } from "../lib/hotkeys.js";
  import { app, t, go, toast } from "../lib/state.svelte.js";
  import { wh, toggleWhisper, startWhisper, cancelWhisper, saveWhisper } from "../lib/whisper.svelte.js";

  const KINDS = { task: "check", note: "pencil", remind: "bell", idea: "bolt" };
  const FILTERS = ["all", "open", "task", "note", "remind"];

  let filter = $state("all");
  let q = $state("");
  let items = $state([]);
  let open = $state(0);
  let loaded = $state(false);
  let active = $state(0);              // the item the result card edits
  let editingDue = $state(-1);          // the item whose due time is being edited
  let saving = $state(false);

  const key = $derived(comboLabel(app.settings?.hotkeys?.whisper || DEFAULT_HOTKEYS.whisper));
  const keyCaps = $derived(comboParts(app.settings?.hotkeys?.whisper || DEFAULT_HOTKEYS.whisper));
  // macOS desktop: ⌥Space works from any window when core/hotkeys.py registered it, or another app holds it.
  let globalKey = $state("off");
  api("/api/hotkeys/status").then(s => (globalKey = s.whisper)).catch(() => {});
  const projectName = id => app.projects.find(p => p.id === id)?.name || app.archivedProjects.find(p => p.id === id)?.name || "";

  async function load() {
    const params = new URLSearchParams({ filter });
    if (q.trim()) params.set("q", q.trim());
    try {
      const body = await api(`/api/whispers?${params}`);
      items = body.items;
      open = body.open;
    } catch (err) { toast(err.message, { kind: "danger" }); }
    loaded = true;
  }
  let searchTimer = null;
  $effect(() => {
    filter; q; wh.saved;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(load, q ? 200 : 0);
    return () => clearTimeout(searchTimer);
  });
  $effect(() => { if (wh.state === "result") { active = 0; editingDue = -1; } });

  // ── dates ──────────────────────────────────────────────────────────────────
  const locale = () => (app.lang === "en" ? "en-GB" : "ru-RU");
  function dayStart(offset = 0) {
    const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + offset);
    return d.getTime() / 1000;
  }
  function fmtDue(ts) {
    if (ts == null) return "";
    const d = new Date(ts * 1000);
    const time = d.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
    if (ts >= dayStart(0) && ts < dayStart(1)) return t("wh.today_at", { time });
    if (ts >= dayStart(1) && ts < dayStart(2)) return t("wh.tomorrow_at", { time });
    if (ts >= dayStart(-1) && ts < dayStart(0)) return t("wh.yesterday_at", { time });
    return d.toLocaleDateString(locale(), { day: "numeric", month: "short" }) + ", " + time;
  }
  const pad = n => String(n).padStart(2, "0");
  function toInput(ts) {
    if (ts == null) return "";
    const d = new Date(ts * 1000);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  const fromInput = v => (v ? new Date(v).getTime() / 1000 : null);
  function duration(s) {
    s = Math.round(s || 0);
    return `${Math.floor(s / 60)}:${pad(s % 60)}`;
  }

  // ── the result card ────────────────────────────────────────────────────────
  function setItem(i, changes) { wh.items[i] = { ...wh.items[i], ...changes }; }
  function reason(item) {
    const words = (item.project_words || []).map(w => `«${w}»`);
    if (!words.length) return "";
    const list = words.length > 1 ? words.slice(0, -1).join(", ") + t("wh.and") + words[words.length - 1] : words[0];
    return t("wh.reason", { words: list });
  }
  const projectItems = $derived([{ value: "", label: t("wh.project_none") }, { sep: true },
                                 ...app.projects.map(p => ({ value: p.id, label: p.name }))]);
  function dropItem(i) {
    wh.items = wh.items.filter((_, j) => j !== i);
    if (active >= wh.items.length) active = Math.max(0, wh.items.length - 1);
  }
  async function save() {
    if (saving) return;
    saving = true;
    try {
      const reminders = wh.items.filter(i => (i.kind === "remind" || i.kind === "task") && i.due_at != null);
      const body = await saveWhisper();
      if (body) {
        const when = reminders.length ? " · " + t("wh.saved_notify", { when: fmtDue(Math.min(...reminders.map(i => i.due_at))) }) : "";
        toast(t("wh.saved_n", { n: body.items.length }) + when);
      }
    } catch (err) { toast(err.message, { kind: "danger" }); }
    saving = false;
  }

  // ── the inbox ──────────────────────────────────────────────────────────────
  const groups = $derived.by(() => {
    const today = dayStart(0), yesterday = dayStart(-1);
    const out = [{ key: "today", items: [] }, { key: "yesterday", items: [] }, { key: "earlier", items: [] }];
    for (const w of items) out[w.created_at >= today ? 0 : w.created_at >= yesterday ? 1 : 2].items.push(w);
    return out.filter(g => g.items.length);
  });
  const checkable = w => w.kind === "task" || w.kind === "remind";

  async function tick(w) {
    try {
      const body = await api(`/api/whispers/${w.id}`, { method: "PATCH", body: { done: !w.done } });
      open = body.open;
      if (filter === "open" && body.done) items = items.filter(x => x.id !== w.id);
      else items = items.map(x => (x.id === w.id ? { ...x, ...body } : x));
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }

  async function remove(w) {
    try {
      const body = await api(`/api/whispers/${w.id}`, { method: "DELETE" });
      items = items.filter(x => x.id !== w.id);
      open = body.open;
      toast(t("wh.deleted"), { action: t("wh.undo"), onAction: async () => {
        await api(`/api/whispers/${w.id}/restore`, { method: "POST" });
        load();
      } });
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }

</script>

{#snippet bars(n, still)}
  <span class="vbars" class:still aria-hidden="true">{#each Array(n) as _, i (i)}<i style="height: {4 + ((i * 7) % 17)}px; animation-delay: {(i % 6) * 110}ms"></i>{/each}</span>
{/snippet}

<div class="whisper scroll">
  <header class="wh-head">
    <h1 class="screen-title">{t("nav.whisper")}</h1>
    <p class="screen-sub">{t("wh.sub")}</p>
  </header>
  <div class="wcols">
    <section class="wleft" aria-label={t("nav.whisper")} id="t-whisper">
      <div class="voice">
        <div class="keys">
          {#each keyCaps as k, i (i)}{#if i}<span class="t3">+</span>{/if}<span class="mono keycap">{k}</span>{/each}
          <span class="keys-hint">{globalKey === "taken" ? t("wh.keys_taken", { key }) : t(globalKey === "ok" ? "wh.keys_hint" : "wh.keys_hint_local")}</span>
        </div>
        {#if wh.state === "idle"}
          <p class="said-big t2">{t("wh.idle_title")}</p>
          <p class="t3 small">{t("wh.idle_hint")}</p>
          <button class="btn primary speak" onclick={toggleWhisper}><Icon name="mic" size={16} /> {t("wh.start")}</button>
        {:else if wh.state === "listening" || wh.state === "processing"}
          <p class="small t3">{wh.state === "processing" ? t("wh.processing") : t("wh.saying", { dur: duration(wh.elapsed) })}</p>
          <p class="said-big" aria-live="polite">{wh.text}{#if wh.state === "listening"}<span class="cursor"></span>{/if}</p>
          {@render bars(28, wh.state !== "listening")}
          <button class="btn rec speak" onclick={toggleWhisper} disabled={wh.state === "processing"}>
            {#if wh.state === "processing"}<span class="spinner"></span>{:else}<i class="sq"></i>{/if}{t("wh.stop")}</button>
        {:else}
          <p class="small t3">{t("wh.said", { dur: duration(wh.result?.duration), asr: t("wh.asr_local") })}</p>
          <p class="said-big">«{wh.result?.transcript}»</p>
          {@render bars(18, true)}
        {/if}
      </div>

      {#if wh.state === "result"}
        {#if wh.result?.error}
          <p class="banner danger werr">{wh.result.needs_setup ? t("wh.setup_needed") : t("wh.parse_failed", { error: wh.result.error })}
            {#if wh.result.needs_setup}<button class="btn sm" onclick={() => go("/settings")}>{t("wh.open_settings")}</button>{/if}</p>
        {/if}
        {#if wh.items.length}<p class="cap">{t("wh.parsed_n", { n: wh.items.length })}</p>{/if}
        {#each wh.items as item, j (j)}
          <div class="card witem-card">
            <div class="wi-top">
              <PopMenu cls="badge kind-badge {item.kind}" chevron="" value={item.kind} text={t("wh.kind." + item.kind)} ariaLabel={t("wh.kind_pick")}
                       items={Object.entries(KINDS).map(([k, icon]) => ({ value: k, label: t("wh.kind." + k), icon }))} onpick={v => setItem(j, { kind: v })} />
              <input class="title" value={item.title} aria-label={t("wh.title_label")} spellcheck="false"
                     oninput={e => setItem(j, { title: e.currentTarget.value })} />
              <button class="btn ghost icon sm" onclick={() => dropItem(j)} aria-label={t("wh.remove_item")} title={t("wh.remove_item")}><Icon name="close" size={14} /></button>
            </div>
            <div class="wi-meta">
              {#if editingDue === j}
                <!-- svelte-ignore a11y_autofocus -->
                <input type="datetime-local" class="input due-input" value={toInput(item.due_at)} aria-label={t("wh.edit_due")} autofocus
                       onchange={e => { setItem(j, { due_at: fromInput(e.currentTarget.value) }); editingDue = false; }}
                       onblur={() => (editingDue = false)} />
              {:else}
                <button class="btn sm" class:t2={item.due_at == null} onclick={() => (editingDue = j)} title={t("wh.edit_due")}>
                  <Icon name="bell" size={14} /> {item.due_at != null ? fmtDue(item.due_at) : t("wh.due_none")}</button>
                {#if item.due_at != null}
                  <button class="btn ghost icon sm" onclick={() => setItem(j, { due_at: null })} aria-label={t("wh.clear_due")} title={t("wh.clear_due")}><Icon name="close" size={12} /></button>
                {/if}
              {/if}
              <PopMenu cls="btn sm" chevron="chevd" icon="folder" value={item.project_id || ""} text={item.project_id ? projectName(item.project_id) || item.project_name : t("wh.project_none")}
                       ariaLabel={t("wh.project")} items={projectItems}
                       onpick={v => setItem(j, { project_id: v || null, project_name: v ? projectName(v) : null, project_words: v === item.project_id ? item.project_words : [] })} />
              {#if item.project_id && reason(item)}<span class="t3 small">{reason(item)}</span>{/if}
            </div>
          </div>
        {/each}
        <div class="acts">
          <button class="btn primary save" onclick={save} disabled={saving || !wh.items.length}>{t("wh.save_n", { n: wh.items.length })}</button>
          <button class="btn" onclick={() => { cancelWhisper(); startWhisper(); }}>{t("wh.again")}</button>
          <button class="btn ghost" onclick={cancelWhisper}>{t("wh.cancel")}</button>
        </div>
        <p class="t3 small">{t("wh.privacy")}</p>
      {/if}
      <p class="t3 small">{t("wh.notify_hint")}</p>
    </section>

    <section class="card winbox" aria-label={t("wh.inbox")}>
      <div class="ib-head"><h2>{t("wh.inbox")}</h2><span class="t2 small">{t("wh.open_n", { n: open })}</span></div>
      <div class="seg" role="tablist" aria-label={t("wh.filter")}>
        {#each FILTERS as f (f)}
          <button role="tab" aria-selected={filter === f} onclick={() => (filter = f)}>{t("wh.f." + f)}</button>
        {/each}
      </div>
      <label class="search"><Icon name="search" size={14} />
        <input type="search" bind:value={q} placeholder={t("wh.search")} aria-label={t("wh.search")} /></label>
      <div class="list">
        {#each groups as g (g.key)}
          <p class="cap wsec">{t("wh." + g.key)}</p>
          {#each g.items as w (w.id)}
            <div class="witem" class:done={w.done}>
              {#if checkable(w)}
                <input type="checkbox" checked={w.done} onchange={() => tick(w)} aria-label={t("wh.done_label")} />
              {:else}<span class="nocb"></span>{/if}
              <span class="body"><span class="tx">{w.title}</span>
                <span class="m">{[t("wh.kind." + w.kind), w.done ? t("wh.done_label").toLowerCase() : w.project_name || t("wh.project_none").toLowerCase()].join(" · ")}</span></span>
              <span class="right">
                {#if w.due_at != null}<span class="due" class:soon={!w.done && w.due_at < dayStart(1)}>{fmtDue(w.due_at)}</span>{/if}
                <button class="btn ghost icon sm del" onclick={() => remove(w)} aria-label={t("wh.delete")} title={t("wh.delete")}><Icon name="trash" size={14} /></button>
              </span>
            </div>
          {/each}
        {:else}
          {#if loaded}<div class="empty-in t3">{q ? t("wh.nothing_found") : t("wh.empty")}</div>{/if}
        {/each}
      </div>
    </section>
  </div>
</div>

<style>
  .whisper { height: 100%; min-height: 0; }
  .wh-head { padding: 24px var(--gutter) 0; }
  .wcols { display: flex; flex-wrap: wrap; gap: 20px; padding: 20px var(--gutter) var(--gutter); align-items: flex-start; }
  .wleft { flex: 1 1 520px; min-width: 0; display: flex; flex-direction: column; gap: 16px; }
  .small { font-size: 13px; }
  .voice { border-radius: var(--r-l); border: 1px solid var(--field-line); padding: 20px; display: flex; flex-direction: column; gap: 16px;
    background-color: #050506; background-image: radial-gradient(rgba(237,237,234,.06) 1px, transparent 1.5px); background-size: 5px 5px; }
  .keys { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .keycap { font-size: 16px; line-height: 1; padding: 12px 16px; border: 1px solid #3A3A3F; border-radius: var(--r-m); background: var(--head-row);
    box-shadow: 0 3px 0 var(--field-line); }
  .keys-hint { margin-left: 8px; color: var(--text-2); font-size: 13px; max-width: 32ch; }
  .said-big { font-size: 18px; line-height: 1.5; word-break: break-word; }
  .cursor { display: inline-block; width: 8px; height: 18px; background: var(--text); margin-left: 3px; vertical-align: -3px; animation: blink 1s steps(2) infinite; }
  .speak { align-self: flex-start; }
  .sq { width: 10px; height: 10px; border-radius: 2px; background: var(--on-rec); flex: none; }
  .vbars { display: flex; align-items: center; gap: 3px; height: 20px; }
  .vbars i { width: 3px; border-radius: 2px; background: var(--text); animation: vb 700ms ease-in-out infinite alternate; }
  .vbars.still i { animation: none; }
  @keyframes vb { from { transform: scaleY(.35); } to { transform: scaleY(1); } }
  .werr { flex-wrap: wrap; }
  .witem-card { padding: 16px; display: flex; flex-direction: column; gap: 12px; }
  .wi-top { display: flex; align-items: center; gap: 12px; }
  .wi-top :global(.kind-badge) { border: 1px solid var(--outline); background: none; color: var(--text-2); cursor: pointer; height: 24px; }
  .wi-top :global(.kind-badge.remind) { color: var(--danger); border-color: #4A201C; background: #1A0C0B; }
  .wi-top :global(.kind-badge.task) { color: var(--text); }
  .title { flex: 1; min-width: 0; font: 500 16px/1.4 var(--font); border: 0; background: none; padding: 2px 6px; margin-left: -6px;
    border-radius: var(--r-s); color: var(--text); outline: none; }
  .title:focus { box-shadow: 0 0 0 1px var(--field-focus); }
  .wi-meta { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .due-input { height: 32px; width: auto; }
  .acts { display: flex; gap: 8px; flex-wrap: wrap; }

  .winbox { flex: 1 1 400px; min-width: 0; padding: 16px 20px; display: flex; flex-direction: column; gap: 12px; }
  .ib-head { display: flex; align-items: baseline; justify-content: space-between; }
  .ib-head h2 { font-size: 16px; font-weight: 600; }
  .winbox .seg { align-self: flex-start; overflow-x: auto; max-width: 100%; }
  .winbox .search { height: 34px; }
  .wsec { margin-top: 8px; }
  .witem { display: grid; grid-template-columns: 20px minmax(0, 1fr) auto; gap: 12px; padding: 12px 0; border-bottom: 1px solid var(--outline-2); align-items: start; }
  .witem input[type="checkbox"] { margin-top: 4px; }
  .nocb { width: 16px; }
  .body { min-width: 0; }
  .tx { display: block; font-size: 15px; line-height: 24px; word-break: break-word; }
  .witem.done .tx { color: var(--text-3); text-decoration: line-through; }
  .m { font-size: 12px; color: var(--text-3); }
  .right { display: flex; align-items: center; gap: 4px; }
  .due { font-size: 12px; line-height: 24px; color: var(--text-2); white-space: nowrap; }
  .due.soon { color: var(--danger); }
  .del { opacity: 0; }
  .witem:hover .del, .del:focus-visible { opacity: 1; }
  .empty-in { padding: 32px 16px; text-align: center; font-size: 13px; }
  @media (max-width: 760px) { .wh-head { padding: 16px 16px 0; } .wcols { padding: 16px; } }
</style>
