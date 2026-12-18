<script>
  // Встречи (6.1): the home page. A table of the project's meetings (kind, search, order; a menu on each row,
  // rename in the row, Delete with "Вернуть" and ⌘Z) and a preview of the selected one's recap on the right.
  // Hosts the import picker and the window-wide drop zone.
  import { keyOf } from "../lib/keys.js";
  import Icon from "../components/Icon.svelte";
  import PopMenu from "../components/PopMenu.svelte";
  import Recap from "../components/Recap.svelte";
  import MeetingLang from "../components/MeetingLang.svelte";
  import TranscribeButton from "../components/TranscribeButton.svelte";
  import { api } from "../lib/api.js";
  import { cap, importFiles, transcribeSaved, askThenRecord } from "../lib/capture.svelte.js";
  import { fmtDate, fmtTime, speakerDisplay } from "../lib/format.js";
  import { failureTitle } from "../lib/errors.js";
  import { app, t, go, loadSources, toast, rememberSource, currentProject, asrModelFor, asrLangs } from "../lib/state.svelte.js";

  let selectedId = $state(null);
  let query = $state("");
  let sort = $state("new");
  let kind = $state("all");
  let hits = $state(null);               // ids from the server search, in its order; null while there is no query
  let fileInput = $state(null);
  let dragging = $state(0);
  let renaming = $state(null);           // id of the row being renamed
  let draft = $state("");

  $effect(() => { app.currentProjectId; selectedId = null; query = ""; kind = "all"; });

  // ── the list ──────────────────────────────────────────────────────────────
  const SORTS = { new: (a, b) => (b.created_at || 0) - (a.created_at || 0), old: (a, b) => (a.created_at || 0) - (b.created_at || 0),
                  az: (a, b) => a.title.localeCompare(b.title, app.lang) };
  const needleQ = $derived(query.trim());
  // Search goes through the server (titles, the source text, segments); without a query the list sorts here.
  $effect(() => {
    const q = needleQ, s = sort, pid = app.currentProjectId;
    app.sources;
    if (!q || !pid) { hits = null; return; }
    const timer = setTimeout(() => {
      api(`/api/projects/${pid}/sources?q=${encodeURIComponent(q)}&sort=${s}`)
        .then(b => { if (q === needleQ && pid === app.currentProjectId) hits = b.sources.map(x => x.id); }).catch(() => {});
    }, 180);
    return () => clearTimeout(timer);
  });
  const KINDS = ["all", "recording", "import", "text"];
  const rows = $derived((hits ? hits.map(id => app.sources.find(s => s.id === id)).filter(Boolean) : [...app.sources].sort(SORTS[sort]))
    .filter(s => kind === "all" || s.tags === kind));
  const selected = $derived(rows.find(s => s.id === selectedId) || null);
  $effect(() => { if (!selected && rows.length) selectedId = rows[0].id; });

  // Processing rows started elsewhere (another session, before a restart) are not tracked in app.jobs: poll the list.
  const untracked = $derived(app.sources.some(s => s.status === "processing" && !app.jobs[s.id]));
  $effect(() => {
    if (!untracked) return;
    const timer = setInterval(() => loadSources().catch(() => {}), 3000);
    return () => clearInterval(timer);
  });

  const people = s => (s.people ? s.people.split(", ").map(l => speakerDisplay(l, null, t)).join(", ") : "");
  // The line under a title, always in this order: the state (when it is not Ready) · who spoke · the length (when its
  // column is hidden). The kind is the icon before the title.
  const TYPE_ICON = { recording: "mic", import: "upload", text: "doc" };
  const progress = s => (app.jobs[s.id] ? Math.round(app.jobs[s.id].progress || 0) : null);
  function stateOf(s) {
    if (s.status === "recording") return { cls: "rec", text: t("rec.recording") };
    if (s.status === "processing") return { cls: "run", text: progress(s) != null ? t("meet.st.processing", { p: progress(s) }) : t("meet.st.processing_q") };
    if (s.status === "failed") return { cls: "danger", text: t("src.st.failed"), tip: s.error || "" };
    if (s.status === "recorded") return { cls: "warn", text: t("meet.st.raw") };
    return { cls: "ok", text: t("meet.st.ready") };
  }
  const when = s => `${fmtDate(s.created_at, app.lang)}`;

  function open(id) { rememberSource(id); go(`/meeting/${id}`); }
  function pick(id) { selectedId = id; }

  // ── header ──────────────────────────────────────────────────────
  const project = $derived(currentProject());
  const sub = $derived(t("meet.in_project", { count: t("meet.count", { n: app.sources.length }), name: project?.name || "" }));

  // ── the preview ───────────────────────────────────────────────────────────
  let detail = $state(null);
  $effect(() => {
    const id = selectedId, sel = selected;
    if (!id || !sel) { detail = null; return; }
    sel.status; sel.has_summary;
    api(`/api/sources/${id}`).then(b => { if (selectedId === id) detail = b; }).catch(() => {});
  });
  const cur = $derived(detail && detail.id === selectedId ? detail : null);
  async function reloadDetail() {
    const id = selectedId;
    if (id) { const b = await api(`/api/sources/${id}`).catch(() => null); if (b && selectedId === id) detail = b; }
  }
  function openAt(at) {
    if (!cur) return;
    let idx = null;
    for (const seg of cur.segments) if (seg.start != null && seg.start <= at + 0.5) idx = seg.idx;
    if (idx == null && cur.segments.length) idx = cur.segments[0].idx;
    rememberSource(cur.id);
    go(idx == null ? `/meeting/${cur.id}` : `/meeting/${cur.id}/seg/${idx}`);
  }
  const speakers = $derived(cur ? new Set(cur.segments.map(x => x.speaker).filter(Boolean)).size : 0);
  const previewMeta = $derived(!selected ? "" : [fmtDate(selected.created_at, app.lang), selected.duration ? fmtTime(selected.duration) : "",
    speakers ? t("meet.speakers_n", { n: speakers }) : ""].filter(Boolean).join(" · "));

  // ── row actions: rename in place, copy the text, delete with undo ─────────
  function startRename(s) { renaming = s.id; draft = s.title; requestAnimationFrame(() => document.getElementById(`rn-${s.id}`)?.select()); }
  async function saveRename(s) {
    const title = draft.replace(/\s+/g, " ").trim();
    renaming = null;
    if (!title || title === s.title) return;
    try {
      await api(`/api/sources/${s.id}`, { method: "PATCH", body: { title } });
      const row = app.sources.find(x => x.id === s.id);
      if (row) row.title = title;
      toast(t("meet.renamed"));
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  function renameKey(e, s) {
    if (e.key === "Enter") { e.preventDefault(); saveRename(s); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); renaming = null; }
  }
  async function copyText(s) {
    try {
      const b = await api(`/api/sources/${s.id}`);
      await navigator.clipboard.writeText(b.text || b.segments.map(x => x.text).join("\n"));
      toast(t("meet.copied"));
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  async function remove(s) {
    const i = rows.findIndex(x => x.id === s.id);
    try {
      await api(`/api/sources/${s.id}`, { method: "DELETE" });
      if (selectedId === s.id) selectedId = (rows[i + 1] || rows[i - 1])?.id || null;
      await loadSources();
      toast(t("sources.deleted", { title: s.title }), {
        action: t("sources.undo"),
        onAction: async () => { await api(`/api/sources/${s.id}/restore`, { method: "POST" }); await loadSources(); selectedId = s.id; },
      });
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  const rowItems = s => [
    { value: "rename", label: t("sources.rename"), icon: "pencil", hint: "F2" },
    ...(s.status === "ready" ? [{ value: "copy", label: t("tr.copy_text"), icon: "copy" }] : []),
    { sep: true },
    { value: "delete", label: t("sources.delete"), icon: "trash", danger: true, hint: "⌫" },
  ];
  function rowAction(s, v) {
    pick(s.id);
    if (v === "rename") startRename(s);
    else if (v === "copy") copyText(s);
    else if (v === "delete") remove(s);
  }

  // ── keys, drop ─────────────────────────────────────────────────────────────
  function onKey(e) {
    const key = keyOf(e);
    if (app.route.name !== "meetings" || app.palette || cap.consentAsk || e.target.closest("input, textarea, select, [contenteditable], .menu")) return;
    if ((e.metaKey || e.ctrlKey) && (key === "o" || key === "O")) { e.preventDefault(); fileInput?.click(); return; }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const i = rows.findIndex(x => x.id === selectedId);
    if (key === "ArrowDown" || key === "j") { if (rows[i + 1]) pick(rows[i + 1].id); }
    else if (key === "ArrowUp" || key === "k") { if (i > 0) pick(rows[i - 1].id); }
    else if (key === "Enter" && selected) open(selected.id);
    else if (key === "F2" && selected) startRename(selected);
    else if ((key === "Delete" || key === "Backspace") && selected && selected.status !== "recording") remove(selected);
    else return;
    e.preventDefault();
    requestAnimationFrame(() => document.getElementById(`src-${selectedId}`)?.scrollIntoView({ block: "nearest" }));
  }
  const hasFiles = e => [...(e.dataTransfer?.types || [])].includes("Files");

  // The import menu (5.0.5): the language the audio is transcribed in, then the file picker.
  let impOpen = $state(false);
  let impWrap = $state(null);
  function onDoc(e) { if (impOpen && impWrap && !impWrap.contains(e.target)) impOpen = false; }
  function pickFiles() { impOpen = false; fileInput?.click(); }
  function openModels() { impOpen = false; go("/settings/models"); }
</script>

<svelte:window onkeydown={onKey}
  ondragenter={e => { if (hasFiles(e)) { e.preventDefault(); dragging++; } }}
  ondragover={e => { if (hasFiles(e)) e.preventDefault(); }}
  ondragleave={e => { if (hasFiles(e)) dragging = Math.max(0, dragging - 1); }}
  ondrop={e => { if (hasFiles(e)) { e.preventDefault(); dragging = 0; importFiles(e.dataTransfer.files); } }} />
<svelte:document onmousedown={onDoc} />

<!-- no accept filter: the macOS desktop picker ignores extensions; the server validates -->
<input type="file" multiple class="hidden" bind:this={fileInput} aria-label={t("meet.import")}
       onchange={e => { importFiles(e.currentTarget.files); e.currentTarget.value = ""; }} />

<div class="home">
  <section class="list" aria-label={t("nav.meetings")}>
    <div class="head">
      <div class="h1row">
        <h1 class="screen-title">{t("nav.meetings")}</h1>
        <!-- an empty project offers its import in the empty state, once -->
        <span class="imp-wrap" bind:this={impWrap} class:hidden={!app.sources.length}>
        <button class="btn" onclick={() => (asrLangs().length > 1 ? (impOpen = !impOpen) : fileInput.click())} disabled={cap.uploading}
                title="⌘O" aria-haspopup={asrLangs().length > 1 ? "dialog" : undefined} aria-expanded={asrLangs().length > 1 ? impOpen : undefined}>
          {#if cap.uploading}<span class="spinner"></span>{:else}<Icon name="upload" size={16} />{/if} {t("meet.import")}</button>
        {#if impOpen}
          <div class="menu right imp-pop" role="dialog" aria-labelledby="imp-pop-title">
            <h3 class="rp-title" id="imp-pop-title">{t("meet.imp_title")}</h3>
            <MeetingLang onsettings={openModels} />
            <p class="hint">{t("meet.imp_hint")}</p>
            <button class="btn primary" onclick={pickFiles}><Icon name="upload" size={16} /> {t("meet.imp_pick")}</button>
          </div>
        {/if}
        </span>
      </div>
      <p class="screen-sub">{app.sources.length ? sub : t("meet.empty_sub", { name: project?.name || "" })}</p>
    </div>

    {#if cap.error}
      <div class="banner danger"><Icon name="warn" /><span class="grow">{cap.error}</span>
        <button class="btn sm ghost" onclick={() => (cap.error = "")}>{t("src.dismiss")}</button></div>
    {/if}

    {#if !app.sources.length}
      <div class="card first" id="t-list">
        <div class="empty-glyph"><Icon name="mic" size={22} /></div>
        <h2>{t("meet.empty_title")}</h2>
        <p>{t("meet.empty_d")}</p>
        <div class="acts">
          <button class="btn lg rec" onclick={askThenRecord}><i class="dotr"></i>{t("shell.record")} <span class="mono k">⌘R</span></button>
          <button class="btn lg" onclick={() => fileInput.click()}><Icon name="upload" size={16} /> {t("meet.empty_import")}</button>
        </div>
        <p class="drop">{t("meet.empty_drop")}</p>
      </div>
    {:else}
      <div class="tools">
        <div class="seg" role="group" aria-label={t("meet.kind")}>
          {#each KINDS as k (k)}<button aria-pressed={kind === k} onclick={() => (kind = k)}>{t("meet.kind." + k)}</button>{/each}
        </div>
        <label class="search grow"><Icon name="search" size={16} />
          <input type="search" bind:value={query} placeholder={t("meet.search")} aria-label={t("meet.search")}
                 onkeydown={e => { if (e.key === "Escape") { query = ""; e.currentTarget.blur(); } }} /></label>
        <PopMenu cls="btn sortbtn" text={t("meet.sort." + sort)} chevron="chevd" value={sort} align="right" ariaLabel={t("meet.sort")}
                 items={["new", "old", "az"].map(k => ({ value: k, label: t("meet.sort." + k) }))} onpick={v => (sort = v)} />
      </div>

      <div class="card table" id="t-list">
        <div class="tr th" aria-hidden="true">
          <span class="cap">{t("meet.col.title")}</span><span class="cap c-date">{t("meet.col.date")}</span><span class="cap c-len">{t("meet.col.len")}</span>
          <span></span><span></span>
        </div>
        <div class="rows scroll" role="listbox" aria-label={t("nav.meetings")}>
          {#each rows as m (m.id)}
            {@const st = stateOf(m)}
            <div id="src-{m.id}" class="tr" class:on={m.id === selectedId} role="option" tabindex="-1" aria-selected={m.id === selectedId}
                 onclick={() => pick(m.id)} ondblclick={() => renaming !== m.id && open(m.id)}
                 onkeydown={e => { if (e.key === "Enter" && renaming !== m.id) open(m.id); }}>
              <span class="ttl">
                {#if renaming === m.id}
                  <label class="search rn"><input id="rn-{m.id}" bind:value={draft} aria-label={t("sources.rename")}
                                                  onkeydown={e => renameKey(e, m)} onblur={() => saveRename(m)} /></label>
                  <span class="hint">{t("meet.rename_hint")}</span>
                {:else}
                  <span class="tline"><span class="kind" title={t("meet.tag." + m.tags)}><Icon name={TYPE_ICON[m.tags] || "doc"} size={14} /></span>
                    <b class="trunc" title={m.title}>{m.title}</b></span>
                  <span class="sub trunc">{#each [st.cls !== "ok" ? st : null, people(m) ? { text: people(m) } : null].filter(Boolean) as part, i (i)}{#if i}{" · "}{/if}<span class={part.cls ? "st-" + part.cls : ""}>{part.text}</span>{/each}<span class="s-len">{m.duration ? (st.cls !== "ok" || people(m) ? " · " : "") + fmtTime(m.duration) : ""}</span></span>
                {/if}
              </span>
              <span class="mono t2 c-date">{when(m)}</span>
              <span class="mono t2 c-len">{m.duration ? fmtTime(m.duration) : "—"}</span>
              <!-- the state is a dot; what it means is its tooltip, the line under the title (when it is not Ready) and the preview -->
              <span class="status {st.cls} dot-only" title={st.tip ? `${st.text}: ${st.tip}` : st.text} aria-label={st.text}></span>
              <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
              <span class="more" onclick={e => e.stopPropagation()}>
                <PopMenu cls="btn ghost icon sm morebtn" icon="more" chevron="" align="right" fixed ariaLabel={t("meet.more", { title: m.title })}
                         title={t("tr.more")} items={rowItems(m)} onpick={v => rowAction(m, v)} />
              </span>
            </div>
          {:else}
            <div class="empty"><p>{t("meet.none_found", { q: needleQ })}</p></div>
          {/each}
        </div>
      </div>
    {/if}
  </section>

  {#if selected}
    <aside class="pv scroll" aria-label={t("meet.preview")}>
      <div>
        <p class="cap">{t("meet.preview")}</p>
        <h2 class="clamp3" title={selected.title}>{selected.title}</h2>
        <p class="mono t2 meta">{previewMeta}</p>
      </div>
      {#if selected.status === "recording"}
        <p class="status rec">{t("rec.recording")}</p>
        <p class="t2 small">{t("live.panel_hint")}</p>
      {:else if selected.status === "processing"}
        <div class="prog"><span class="mono">{stateOf(selected).text}{#if app.jobs[selected.id]?.eta} · {app.jobs[selected.id].eta}{/if}</span>
          {#if progress(selected) != null}<span class="bar"><i style:width={progress(selected) + "%"}></i></span>{/if}</div>
        <p class="t2 small">{t("meet.keep_working")}</p>
      {:else if selected.status === "recorded" || (selected.status === "failed" && selected.audio_file)}
        {#if selected.status === "failed"}<div class="banner danger" title={selected.error || ""}><Icon name="warn" /><span class="grow">{failureTitle(selected.error)}</span></div>{/if}
        <p class="t2">{t("meet.raw")}</p>
        <div class="acts">
          <TranscribeButton cls="btn primary" text={t("meet.transcribe")} onpick={l => transcribeSaved(selected.id, asrModelFor(l))} />
          {@render openBtn()}
        </div>
      {:else if selected.status === "failed"}
        <div class="banner danger" title={selected.error || ""}><Icon name="warn" /><span class="grow">{failureTitle(selected.error)}</span></div>
        <div class="acts">{@render openBtn()}</div>
      {:else if cur}
        <Recap source={cur} onref={openAt} onchange={reloadDetail} extra={openBtn} />
      {/if}
      {#if selected.status === "recording" || selected.status === "processing" || (selected.status === "ready" && !cur)}
        <div class="acts">{@render openBtn()}</div>
      {/if}
    </aside>
  {/if}
</div>

{#snippet openBtn()}
  <button class="btn openbtn" onclick={() => open(selected.id)} disabled={selected.status === "processing" && !selected.duration}>
    <Icon name="open" size={16} /> {t("meet.open")}</button>
{/snippet}

{#if dragging}
  <div class="dropzone"><div><Icon name="upload" size={20} /><h3>{t("src.drop_now")}</h3><p>{t("sources.upload.formats")}</p></div></div>
{/if}

<style>
  .home { display: flex; height: 100%; min-height: 0; }
  .list { flex: 1 1 520px; min-width: 0; padding: 24px var(--gutter); display: flex; flex-direction: column; gap: 20px; min-height: 0; }
  .head { display: flex; flex-direction: column; min-width: 0; }
  .h1row { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
  .imp-wrap { position: relative; }
  .imp-pop { top: calc(100% + 6px); width: 340px; max-width: none; max-height: none; padding: var(--s-6); display: grid; gap: var(--s-5); }
  .rp-title { font: var(--w-semibold) var(--size-item)/var(--lh-item) var(--font); }
  .tools { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .tools .search { min-width: 120px; }
  .tools :global(.sortbtn) { color: var(--text-2); }

  .table { display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
  .rows { min-height: 0; }
  /* the title gets at least half the row; the state is a 16 px dot */
  .tr { display: grid; grid-template-columns: minmax(50%, 1fr) 112px 64px 16px 32px; gap: 16px; align-items: center; padding: 0 8px 0 16px;
    min-height: 60px; border-bottom: 1px solid var(--outline-2); cursor: default; transition: background var(--d-base); outline: none; }
  .rows .tr:last-child { border-bottom: 0; }
  .th { min-height: 40px; background: var(--head-row); cursor: default; }
  .rows .tr:hover { background: var(--hover); }
  .rows .tr.on { background: var(--surface-3); box-shadow: inset 2px 0 0 var(--text); }
  .tline { display: flex; align-items: center; gap: 8px; min-width: 0; }
  .kind { color: var(--text-3); display: flex; flex: none; }
  .rows .tr:focus-visible { box-shadow: inset 0 0 0 2px var(--text); }
  .ttl { display: flex; flex-direction: column; min-width: 0; gap: 2px; padding: 8px 0; }
  .ttl b { font-weight: 500; font-size: 15px; }
  .sub { color: var(--text-2); font-size: 13px; }
  .s-len { display: none; }
  .rn { height: 32px; padding: 0 8px; border-color: var(--field-focus); background: var(--bg); }
  .rn input { font-weight: 500; }
  .rows .c-date, .rows .c-len { font-size: 13px; }
  .th > * { line-height: 14px; }
  .dot-only { justify-self: center; gap: 0; }
  .status.run::before { background: var(--text-2); animation: blink 1.4s ease-in-out infinite; }
  .st-run { color: var(--text); } .st-warn { color: var(--warn); } .st-danger { color: var(--danger); } .st-rec { color: var(--rec); }
  .prog { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
  .prog .mono { font-size: 12px; }
  .more { display: flex; }
  .more :global(.morebtn) { opacity: 0; color: var(--text-2); }
  .tr:hover .more :global(.morebtn), .tr.on .more :global(.morebtn), .more :global(.morebtn[aria-expanded="true"]),
  .more :global(.morebtn:focus-visible) { opacity: 1; }
  .more :global(.menu) { top: calc(100% + 4px); min-width: 230px; }
  .more :global(.menu-item .t3) { margin-left: auto; font-family: var(--mono); }

  .first { display: grid; justify-items: center; text-align: center; gap: 12px; padding: 56px 24px; margin: 8px 0 auto; }
  .first h2 { font: 600 22px/28px var(--font); letter-spacing: -.01em; }
  .first p { color: var(--text-2); max-width: 52ch; }
  .first .acts { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; margin-top: 12px; }
  .first .drop { font-size: 13px; color: var(--text-3); margin-top: 4px; }
  .dotr { width: 10px; height: 10px; border-radius: 50%; background: var(--on-rec); flex: none; }
  .k { font-size: 12px; opacity: .7; margin-left: 6px; }

  .pv { flex: 0 1 400px; min-width: 300px; padding: 24px; border-left: 1px solid var(--outline-2); display: flex; flex-direction: column; gap: 16px; min-height: 0; }
  .pv h2 { font: 600 18px/1.35 var(--font); margin-top: 8px; word-break: break-word; }
  .pv .meta { margin-top: 8px; font-size: 12px; }
  .pv .acts { display: flex; gap: 8px; flex-wrap: wrap; }
  .pv .small { font-size: 13px; }
  .clamp3 { display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }

  .dropzone { position: fixed; inset: 0; z-index: 140; background: var(--scrim); display: grid; place-items: center;
    pointer-events: none; animation: fade var(--d-fast) var(--ease-out); }
  .dropzone div { background: var(--surface-2); border: 1px dashed var(--field-focus); border-radius: var(--r-xl); padding: var(--s-9) var(--s-10);
    text-align: center; display: grid; justify-items: center; gap: var(--s-3); max-width: 480px; }
  .dropzone h3 { font: var(--w-semibold) var(--size-title-2)/var(--lh-title-2) var(--font); }
  .dropzone p { color: var(--text-3); font-size: var(--size-foot); }

  /* What hides first as the window narrows (the design's breakpoints, window widths) */
  @media (max-width: 1280px) { .tr { grid-template-columns: minmax(50%, 1fr) 112px 16px 32px; } .c-len { display: none; } .s-len { display: inline; }
    .pv { flex-basis: 300px; min-width: 280px; padding: 20px; } }
  @media (max-width: 1180px) { .pv { display: none; } }
  @media (max-width: 860px) { .tr { grid-template-columns: minmax(0, 1fr) 16px 32px; } .c-date { display: none; } }
  @media (max-width: 760px) { .list { padding: 16px; } }
</style>
