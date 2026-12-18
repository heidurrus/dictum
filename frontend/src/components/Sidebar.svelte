<script module>
  // In order; `tid` is the tutorial's target id (5.0 C8). The hotkeys nav1…nav3 (⌘1…⌘3 by default) follow it.
  export const NAV_ITEMS = [
    { route: "meetings", path: "/meetings", icon: "meet", key: "nav.meetings" },
    { route: "whisper", path: "/whisper", icon: "mic", key: "nav.whisper", tid: "t-whisper" },
  ];
  export const NAV_SETTINGS = { route: "settings", path: "/settings", icon: "gear", key: "nav.settings" };
  export const NAV_PATHS = [...NAV_ITEMS, NAV_SETTINGS].map(i => i.path);
</script>

<script>
  // The side bar (6.1): the mark, the project, the record button, the sections, Настройки at the bottom and the
  // recorder's little screen: what Dictum sent to the cloud today, or the running recording. Phone width (≤ 760 px):
  // a bottom bar with the sections only.
  import { keyOf } from "../lib/keys.js";
  import Icon from "./Icon.svelte";
  import MeetingLang from "./MeetingLang.svelte";
  import { api } from "../lib/api.js";
  import { app, t, go, currentProject, switchProject, loadProjects, restoreProject, toast, saveOptions } from "../lib/state.svelte.js";
  import { cap, clock, askThenRecord, confirmConsent, stopRecording, loadMics } from "../lib/capture.svelte.js";
  import { wh } from "../lib/whisper.svelte.js";
  import { DEFAULT_HOTKEYS, comboLabel } from "../lib/hotkeys.js";

  const mod = typeof navigator !== "undefined" && /Mac/.test(navigator.platform) ? "⌘" : "Ctrl+";
  const current = $derived({ transcript: "meetings", skills: "settings" }[app.route.name] || app.route.name);
  const hk = $derived({ ...DEFAULT_HOTKEYS, ...(app.settings?.hotkeys || {}) });
  const project = $derived(currentProject());

  // ── the little screen: today's counters, polled; a recording replaces them ──
  let today = $state(null);
  let timer = null;
  async function refresh() {
    clearTimeout(timer);
    try { today = await api("/api/today"); } catch (_) { /* optional; try again later */ }
    timer = setTimeout(refresh, 30000);
  }
  $effect(() => { app.jobsTick; app.sources.length; wh.saved; refresh(); return () => clearTimeout(timer); });
  function bytes(n) {
    n = Number(n) || 0;
    if (n < 1024) return { v: String(n), unit: t("unit.b") };
    if (n < 1024 * 1024) return { v: String(Math.round(n / 1024)), unit: t("unit.kb") };
    return { v: (n / 1048576).toFixed(n < 10485760 ? 1 : 0).replace(".", app.lang === "ru" ? "," : "."), unit: t("unit.mb") };
  }
  const sent = $derived(bytes(today?.bytes_cloud));
  const cloud = $derived((today?.bytes_cloud || 0) > 0);
  const tracks = $derived(app.device.desktop ? 2 : 1);
  const modelName = $derived((cap.asrModel || "").startsWith("multilingual") ? "Multilingual v2" : "GigaAM v4");

  // ── record: the button, its options (microphone, system audio, the meeting's language, speakers) ──
  let optOpen = $state(false);
  let optWrap = $state(null);
  let optBtn = $state(null);
  const macDesktop = $derived(app.device.desktop && app.health?.platform === "darwin");
  let sysPerm = $state("");
  let sysHint = $state("");
  let sysAsking = $state(false);
  $effect(() => {
    if (!optOpen) return;
    loadMics();
    if (macDesktop) api("/api/permissions").then(p => (sysPerm = p.system_audio)).catch(() => {});
  });
  async function allowSystemAudio() {
    sysAsking = true;
    try {
      const r = await api("/api/permissions/request/system_audio", { method: "POST" });
      sysPerm = r.system_audio; sysHint = r.hint || "";
    } catch (err) { toast(err.message, { kind: "danger" }); }
    finally { sysAsking = false; }
  }
  function record() { optOpen = false; askThenRecord(); }

  // The two popovers float over the whole window (position: fixed), so the side bar's own scrolling can't cut them:
  // 320 px wide, under their button, kept inside the window.
  const POP_W = 320;
  let popStyle = $state("");
  function placeUnder(el) {
    const r = el.getBoundingClientRect();
    const left = Math.max(8, Math.min(r.left, innerWidth - POP_W - 8)), top = r.bottom + 6;
    popStyle = `left: ${left}px; top: ${top}px; width: ${POP_W}px; max-height: ${Math.max(160, innerHeight - top - 8)}px`;
  }
  function toggleOpts() { optOpen = !optOpen; if (optOpen) { menuOpen = false; placeUnder(optWrap); } }
  function toggleMenu() { menuOpen = !menuOpen; if (menuOpen) { optOpen = false; placeUnder(wrap); } }

  // "⌘R" on the record button stands on the right; when a long label leaves no room for it, it goes (it is in the tooltip).
  let recBtn = $state(null);
  let tight = $state(false);
  $effect(() => {
    app.lang; hk.record;
    if (!recBtn) return;
    tight = false;
    requestAnimationFrame(() => { if (recBtn) tight = recBtn.scrollWidth > recBtn.clientWidth + 1; });
  });
  function openModels() { optOpen = false; go("/settings/models"); }

  // ── the project switcher (moved here from the top bar in 6.1) ──
  let menuOpen = $state(false);
  let showArchive = $state(false);
  let archiveAsk = $state(null);
  let archiving = $state(false);
  let newName = $state("");
  let creating = $state(false);
  let query = $state("");
  let wrap = $state(null);
  let importInput = $state(null);
  $effect(() => { if (!menuOpen) { showArchive = false; query = ""; } });
  const shown = $derived(app.projects.filter(p => p.name.toLowerCase().includes(query.trim().toLowerCase())));

  async function createProject(e) {
    e.preventDefault();
    if (!newName.trim()) return;
    creating = true;
    try {
      const p = await api("/api/projects", { method: "POST", body: { name: newName.trim() } });
      newName = "";
      await loadProjects();
      await switchProject(p.id);
      menuOpen = false;
    } catch (err) { toast(err.message, { kind: "danger" }); }
    finally { creating = false; }
  }
  async function importProject(e) {
    const f = e.currentTarget.files[0];
    e.currentTarget.value = "";
    if (!f) return;
    const form = new FormData();
    form.append("file", f);
    try {
      const p = await api("/api/projects/import", { method: "POST", form });
      await loadProjects();
      await switchProject(p.id);
      menuOpen = false;
      toast(t("project.imported", { name: p.name }));
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  async function pick(id) { menuOpen = false; if (id !== app.currentProjectId) await switchProject(id); }
  async function restore(id) { try { await restoreProject(id); } catch (err) { toast(err.message, { kind: "danger" }); } }
  function askArchive() { if (project && app.projects.length > 1) { archiveAsk = project; menuOpen = false; } }
  async function archive() {
    const p = archiveAsk;
    if (!p) return;
    archiving = true;
    try {
      await api(`/api/projects/${p.id}`, { method: "PATCH", body: { archived: true } });
      await loadProjects();
      const next = app.projects.find(x => x.id !== p.id);
      if (next && app.currentProjectId !== next.id) await switchProject(next.id);
      archiveAsk = null;
      toast(t("project.archived_done", { name: p.name }));
    } catch (err) { toast(err.message, { kind: "danger" }); }
    finally { archiving = false; }
  }

  function onKey(e) {
    const key = keyOf(e);
    if (key === "Escape") {
      if (archiveAsk) { archiveAsk = null; return; }
      if (optOpen) { optOpen = false; optBtn?.focus(); return; }
      if (menuOpen) { menuOpen = false; return; }
      if (cap.consentAsk) { cap.consentAsk = false; return; }
    }
    if ((e.metaKey || e.ctrlKey) && !e.altKey && e.shiftKey && (key === "p" || key === "P")) { e.preventDefault(); toggleMenu(); }
    if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && key === ",") { e.preventDefault(); go("/settings"); }
  }
  function onDoc(e) {
    if (menuOpen && wrap && !wrap.contains(e.target)) menuOpen = false;
    if (optOpen && optWrap && !optWrap.contains(e.target)) optOpen = false;
  }
</script>

<svelte:window onkeydown={onKey} onresize={() => { menuOpen = false; optOpen = false; }} />
<svelte:document onmousedown={onDoc} />

<aside class="side" aria-label={t("shell.rail")}>
  <div class="top">
    <div class="brand">
      <svg width="20" height="12" viewBox="144 300 736 420" aria-hidden="true">
        <g stroke="currentColor" stroke-width="84" stroke-linecap="round" fill="none">
          <line x1="208" y1="424" x2="208" y2="600"/><line x1="304" y1="352" x2="304" y2="672"/><line x1="400" y1="388" x2="400" y2="636"/>
          <line x1="496" y1="416" x2="816" y2="416"/><line x1="496" y1="512" x2="816" y2="512"/><line x1="496" y1="608" x2="816" y2="608"/>
        </g>
      </svg>
      <span>{t("app.name")}</span>
    </div>
    <div class="proj-wrap" bind:this={wrap}>
      <button class="btn sm proj" onclick={toggleMenu} aria-expanded={menuOpen} aria-haspopup="menu"
              title={`${t("project.switch")} · ${mod}⇧P`} aria-label={`${t("project.switch")}: ${project?.name || ""}`}>
        <span class="pname"><span class="slot"><Icon name="folder" size={14} /></span><span class="trunc">{project?.name || "…"}</span>
          {#if project?.local_only}<Icon name="lock" size={12} />{/if}</span>
        <Icon name="chevd" size={14} />
      </button>
      {#if menuOpen}
        <div class="menu proj-menu" role="menu" style={popStyle}>
          {#if app.projects.length > 6}
            <div class="search find"><Icon name="search" size={14} />
              <!-- svelte-ignore a11y_autofocus -->
              <input bind:value={query} placeholder={t("project.find")} aria-label={t("project.find")} autofocus /></div>
          {/if}
          {#each shown as p (p.id)}
            <button class="menu-item" role="menuitem" class:on={p.id === app.currentProjectId} onclick={() => pick(p.id)}>
              <span class="tick">{#if p.id === app.currentProjectId}<Icon name="check" size={12} />{/if}</span>
              <span class="grow trunc">{p.name}</span>
              {#if p.local_only}<Icon name="lock" size={12} />{/if}
            </button>
          {/each}
          {#if project}
            <button class="menu-item archive-it" role="menuitem" onclick={askArchive} disabled={app.projects.length < 2}
                    title={app.projects.length < 2 ? t("project.archive_last") : ""}>
              <span class="tick"></span><Icon name="archive" size={14} /><span class="grow">{t("project.archive")}</span></button>
          {/if}
          <hr />
          <p class="menu-label">{t("project.new")}</p>
          <form class="menu-new" onsubmit={createProject}>
            <input class="input" bind:value={newName} placeholder={t("project.new_placeholder")} aria-label={t("project.new")} />
            <button class="btn sm primary" disabled={creating || !newName.trim()}>{t("project.create")}</button>
          </form>
          <button class="menu-item import" role="menuitem" onclick={() => importInput.click()}>
            <span class="tick"></span><Icon name="upload" size={14} /> <span>{t("project.import")}</span></button>
          <input type="file" accept=".zip" class="hidden" bind:this={importInput} onchange={importProject} aria-label={t("project.import")} />
          <button class="menu-item" role="menuitem" aria-expanded={showArchive} onclick={() => (showArchive = !showArchive)}>
            <span class="tick"></span><span class="grow">{t("project.archived")}</span>
            <span class="t3 num">{app.archivedProjects.length || ""}</span><Icon name={showArchive ? "chevd" : "chevron"} size={12} /></button>
          {#if showArchive}
            {#each app.archivedProjects as p (p.id)}
              <div class="arch"><span class="grow trunc">{p.name}</span>
                <button class="btn sm ghost" onclick={() => restore(p.id)}>{t("project.restore")}</button></div>
            {:else}
              <p class="menu-label">{t("project.archive_empty")}</p>
            {/each}
          {/if}
        </div>
      {/if}
    </div>
  </div>

  <div class="rec-wrap" bind:this={optWrap}>
    {#if cap.recording}
      <button class="btn rec recbtn" onclick={stopRecording} title={`${t("rec.stop_save")} · ${comboLabel(hk.record)}`}>
        <span class="lab"><i class="sq"></i>{t("side.stop")}</span><span class="mono k">{comboLabel(hk.record)}</span></button>
    {:else}
      <button class="btn rec recbtn" class:tight id="t-rec" bind:this={recBtn} onclick={record} title={t("shell.record_tip", { key: comboLabel(hk.record) })}>
        <span class="lab"><i class="dotr"></i>{t("shell.record")}</span><span class="mono k">{comboLabel(hk.record)}</span></button>
      <button class="btn rec optbtn" bind:this={optBtn} onclick={toggleOpts} aria-expanded={optOpen} aria-haspopup="dialog"
              aria-label={t("meet.rec_options")} title={t("meet.rec_options")}><Icon name="chevd" size={14} /></button>
    {/if}
    {#if optOpen}
      <div class="menu rec-pop" role="dialog" aria-labelledby="rec-pop-title" style={popStyle}>
        <h3 class="rp-title" id="rec-pop-title">{t("meet.rec_options")}</h3>
        <div class="field">
          <label class="label" for="rec-mic">{t("rec.mic")}</label>
          <select class="select" id="rec-mic" bind:value={cap.mic}>
            <option value="">{t("rec.mic_default")}</option>
            {#each cap.mics as m (m.id)}<option value={m.id}>{m.name}</option>{/each}
          </select>
        </div>
        <div class="rp-line" data-sys={macDesktop ? sysPerm || "loading" : "info"}>
          <Icon name="wave" size={16} />
          {#if !macDesktop}
            <span class="grow t2">{app.device.desktop ? t("sources.record.desc") : t("sources.record.desc_browser")}</span>
          {:else if sysPerm === "granted"}
            <span class="grow">{t("meet.rp.sys_on")}</span>
          {:else if sysPerm === "unsupported"}
            <span class="grow t2">{t("meet.rp.sys_na")}</span>
          {:else if sysPerm}
            <span class="grow">{t("meet.rp.sys_off")}</span>
            <button class="linkish" onclick={allowSystemAudio} disabled={sysAsking}>
              {#if sysAsking}<span class="spinner"></span>{/if}{t("perm.allow")}</button>
          {:else}
            <span class="grow t3">{t("meet.rp.sys_checking")}</span>
          {/if}
        </div>
        {#if macDesktop && sysHint === "no_audio" && sysPerm !== "granted"}
          <p class="hint" role="status">{t("perm.no_audio_hint")}</p>
        {:else if macDesktop && sysPerm === "denied"}
          <p class="hint">{t("perm.denied_hint")}</p>
        {/if}
        <MeetingLang onsettings={openModels} />
        <label class="rp-switch"><span><b>{t("opt.diarize")}</b><span class="hint">{t("opt.diarize_d")}</span></span>
          <input type="checkbox" class="switch" bind:checked={app.options.diarize} onchange={saveOptions} /></label>
        <button class="btn lg rec rp-start" onclick={record}><i class="dotr"></i> {t("rec.start")}</button>
      </div>
    {/if}
  </div>

  <nav class="nav" aria-label={t("shell.rail")}>
    {#each NAV_ITEMS as it, i (it.route)}
      <button class="nav-item" id={it.tid} class:on={current === it.route} aria-current={current === it.route ? "page" : undefined}
              onclick={() => go(it.path)} title={`${t(it.key)} · ${comboLabel(hk["nav" + (i + 1)])}`}>
        <Icon name={it.icon} size={18} /><span class="grow trunc">{t(it.key)}</span>
        {#if it.route === "meetings"}<span class="n mono" title={t("meet.count", { n: app.sources.length })}>{app.sources.length}</span>
        {:else if it.route === "whisper" && today?.whispers_open}<span class="n mono" title={t("wh.open_n", { n: today.whispers_open })}>{today.whispers_open}</span>{/if}
      </button>
    {/each}
  </nav>

  <span class="spacer"></span>
  <button class="nav-item settings" class:on={current === "settings"} aria-current={current === "settings" ? "page" : undefined}
          onclick={() => go(NAV_SETTINGS.path)} title={`${t(NAV_SETTINGS.key)} · ${comboLabel(hk.nav3)}`}>
    <Icon name="gear" size={18} /><span class="grow">{t(NAV_SETTINGS.key)}</span></button>

  {#if cap.recording}
    <div class="screen rec" role="status" aria-label={t("status.recording", { time: clock(cap.elapsed) })}>
      <span class="px big">{cap.paused ? "PAUSE" : "REC"} {clock(cap.elapsed)}</span>
      <span class="sm2">{t("side.tracks", { n: tracks, model: modelName })}</span>
      <span class="line2"><span class="amount mid"><span class="px">{sent.v}</span><span class="unit">{sent.unit}</span></span><span>{t("side.sent_dictum")}</span></span>
    </div>
  {:else}
    <div class="screen" title={t("side.sent_tip")}>
      <span class="cap">{t("side.today")}</span>
      <span class="line1" class:cloud><span class="amount big"><span class="px">{sent.v}</span><span class="unit">{sent.unit}</span></span><span>{t(cloud ? "side.sent_cloud" : "side.sent_dictum")}</span></span>
      <span class="sm2">
        {#if cloud}{t("side.recaps_cloud", { n: today.cloud_calls })}<br />{/if}
        {t("side.mcp_reads", { n: today?.mcp_calls || 0 })}
      </span>
    </div>
  {/if}
</aside>

{#if cap.consentAsk}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="scrim" onclick={e => e.target === e.currentTarget && (cap.consentAsk = false)}>
    <div class="sheet" role="dialog" aria-modal="true" aria-labelledby="consent-h">
      <h2 id="consent-h">{t("rec.consent_q")}</h2>
      <p>{t("rec.consent_body")}</p>
      <div class="acts">
        <button class="btn" onclick={() => (cap.consentAsk = false)}>{t("at.cancel")}</button>
        <!-- svelte-ignore a11y_autofocus -->
        <button class="btn rec" autofocus onclick={confirmConsent}><i class="dotr"></i> {t("rec.consent_yes")}</button>
      </div>
    </div>
  </div>
{/if}

{#if archiveAsk}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="scrim" onclick={e => e.target === e.currentTarget && !archiving && (archiveAsk = null)}>
    <div class="sheet archive-sheet" role="dialog" aria-modal="true" aria-labelledby="archive-h">
      <h2 id="archive-h">{t("project.archive_q", { name: archiveAsk.name })}</h2>
      <p>{t("project.archive_body")}</p>
      <div class="acts">
        <!-- svelte-ignore a11y_autofocus -->
        <button class="btn" autofocus onclick={() => (archiveAsk = null)} disabled={archiving}>{t("at.cancel")}</button>
        <button class="btn danger-fill" onclick={archive} disabled={archiving}>
          {#if archiving}<span class="spinner"></span>{/if}{t("project.archive")}</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .side { display: flex; flex-direction: column; gap: 16px; min-height: 0; padding: 16px 12px 12px; background: var(--surface);
    border-right: 1px solid var(--outline-2); position: relative; z-index: 30; overflow-y: auto; scrollbar-width: none; }
  .top { display: flex; flex-direction: column; gap: 8px; }
  /* one axis for every row: a 20 px icon slot from x 24 (the bar's 12 + the row's 12), the text from x 54 */
  .brand { display: flex; align-items: center; gap: 10px; padding: 0 12px; min-height: 32px; font: 600 15px/1 var(--font); }
  .brand svg { flex: none; }
  .proj-wrap { position: relative; }
  .proj { width: 100%; justify-content: space-between; padding: 0 10px 0 11px; color: var(--text-2); }
  .pname { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .slot { width: 20px; display: flex; justify-content: center; flex: none; }
  .proj-menu, .rec-pop { position: fixed; max-width: none; overflow-y: auto; }
  .find { margin: var(--s-2) var(--s-2) var(--s-3); }
  .menu-new { display: flex; gap: var(--s-3); padding: 0 var(--s-2) var(--s-3); }
  .menu-new .input { height: var(--h-ctl-sm); font-size: var(--size-foot); min-width: 0; flex: 1; }
  .menu-item.archive-it:disabled { color: var(--text-3); background: none; cursor: default; }
  .arch { display: flex; align-items: center; gap: var(--s-4); padding: var(--s-1) var(--s-4) var(--s-1) 28px; }

  .rec-wrap { position: relative; display: flex; }
  .recbtn { flex: 1; min-width: 0; height: 44px; padding: 0 8px 0 11px; gap: 8px; justify-content: flex-start; font-size: 13px; }
  .recbtn .k { margin-left: auto; }
  .recbtn.tight .k { display: none; }
  .rec-wrap:has(.optbtn) .recbtn { border-radius: var(--r-m) 0 0 var(--r-m); }
  .optbtn { width: 26px; height: 44px; padding: 0; border-radius: 0 var(--r-m) var(--r-m) 0; border-left-color: rgba(22,4,3,.35); }
  .lab { display: flex; align-items: center; gap: 10px; min-width: 0; white-space: nowrap; }
  .lab .dotr, .lab .sq { margin: 0 5px; }
  .k { font-size: 12px; opacity: .85; }                      /* on the red: about 4.8 : 1 */
  .dotr { width: 10px; height: 10px; border-radius: 50%; background: var(--on-rec); flex: none; }
  .sq { width: 10px; height: 10px; border-radius: 2px; background: var(--on-rec); flex: none; }
  .rec-pop { padding: var(--s-6); display: grid; gap: var(--s-5); grid-template-columns: minmax(0, 1fr); }
  .rp-title { font: var(--w-semibold) var(--size-item)/var(--lh-item) var(--font); }
  .rp-line { display: flex; align-items: center; gap: var(--s-4); min-height: var(--h-ctl-sm); font-size: var(--size-foot); }
  .rp-line :global(svg) { color: var(--text-3); flex: none; }
  .linkish { border: 0; background: none; padding: 0; color: var(--text); text-decoration: underline; text-underline-offset: 2px;
    font: inherit; cursor: pointer; white-space: nowrap; display: inline-flex; align-items: center; gap: var(--s-2); }
  .linkish:disabled { color: var(--text-3); cursor: default; }
  .rp-switch { display: flex; align-items: center; gap: var(--s-6); justify-content: space-between; cursor: pointer;
    padding-top: var(--s-5); border-top: 1px solid var(--outline-2); }
  .rp-switch b { font-weight: var(--w-medium); display: block; }
  .rp-switch .hint { display: block; }
  .rp-start { width: 100%; }

  .nav { display: flex; flex-direction: column; gap: 2px; }
  .nav-item { display: flex; align-items: center; gap: 10px; padding: 0 12px; min-height: 40px; border: 0; border-radius: var(--r-m);
    background: none; color: var(--text-2); font: 500 14px/1 var(--font); cursor: pointer; text-align: left; width: 100%; }
  /* no transition on the background: WebKit leaves it half-way in a window in the background */
  .nav-item :global(svg) { margin: 0 1px; flex: none; }
  .nav-item:hover { background: var(--hover); color: var(--text); }
  .nav-item.on { background: var(--nav-on); color: var(--text); }
  .nav-item .n { margin-left: auto; font-size: 12px; color: var(--text-3); font-weight: 400; white-space: nowrap; }
  .spacer { flex: 1; }

  /* the recorder's little dot-matrix screen */
  .screen { border-radius: var(--r-l); padding: 12px 12px 12px 11px; display: flex; flex-direction: column; gap: 8px; border: 1px solid var(--field-line);
    background-color: #050506; background-image: radial-gradient(rgba(237,237,234,.07) 1px, transparent 1.5px); background-size: 5px 5px; }
  .screen.rec { background-color: #070505; background-image: radial-gradient(rgba(255,69,58,.10) 1px, transparent 1.5px); border-color: #2A1614; }
  .px { font-family: var(--pixel); font-weight: 900; letter-spacing: .02em; font-variant-numeric: tabular-nums; }
  .big { font-size: 28px; line-height: 1; }
  .rec .big { font-size: 22px; color: var(--rec); }
  .mid { font-size: 16px; line-height: 1; }
  /* the number and its unit, a narrow gap apart: Doto's own space is as wide as a digit */
  .amount { display: inline-flex; align-items: baseline; gap: 4px; }
  /* the unit in the mono face: Doto has no Cyrillic, and "Б" in a fallback next to Doto's digits looked like two fonts */
  .unit { font: 500 13px/1 var(--mono); color: var(--text-2); }
  /* the amount ("0 B") is one block of the dot-matrix type; what it means goes on its own line */
  .line1 { display: flex; flex-direction: column; gap: 6px; font-size: 13px; min-width: 0; }
  .line1.cloud { color: var(--warn); }
  .line2 { display: flex; align-items: baseline; gap: 8px; font-size: 12px; }
  .sm2 { font-size: 12px; line-height: 1.5; color: var(--text-2); }

  @media (max-width: 760px) {
    .side { flex-direction: row; order: 2; padding: 6px 8px; border-right: 0; border-top: 1px solid var(--outline-2); gap: 4px; overflow: visible; }
    .top, .rec-wrap, .spacer, .screen { display: none; }
    .nav { flex-direction: row; flex: 2; }
    .nav-item { flex: 1; justify-content: center; }
    .nav-item .n { display: none; }
    .settings { flex: 1; justify-content: center; width: auto; }
  }
</style>
