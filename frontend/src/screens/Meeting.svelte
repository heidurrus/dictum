<script>
  // A meeting (6.1). The head: the project, date and length over the title (edited in place), the actions on the
  // right. While it records, the head carries the recorder's screen (REC, the time, the two tracks), Pause and
  // "Завершить и расшифровать", and the page shows the transcript as it grows next to the notes. Once ready: the
  // transcript card (the player, the participants, search) and a card with the recap and the notes. Before the
  // transcript exists: what is happening, the rough live lines, or why it failed.
  import { keyOf } from "../lib/keys.js";
  import Icon from "../components/Icon.svelte";
  import PopMenu from "../components/PopMenu.svelte";
  import NotesEditor from "../components/NotesEditor.svelte";
  import Recap from "../components/Recap.svelte";
  import TranscribePop from "../components/TranscribePop.svelte";
  import { api } from "../lib/api.js";
  import { adoptRecording, cap, clock, stopRecording, togglePause, transcribeSaved } from "../lib/capture.svelte.js";
  import { createLive } from "../lib/live.svelte.js";
  import { fmtTime, fmtDate, linkParts, speakerClass, speakerDisplay } from "../lib/format.js";
  import { failureTitle } from "../lib/errors.js";
  import { saveText } from "../lib/save.js";
  import { audioLabel, fmtBytes, saveAudio } from "../lib/audio.js";
  import { app, t, go, loadSources, toast, rememberSource, asrModelFor, projectAsrLang, asrLangs, currentProject } from "../lib/state.svelte.js";

  let { id, autoSummarize = false, focusSeg = null, focusNotes = false } = $props();

  let source = $state(null);
  let loadError = $state("");
  let audio = $state(null);
  let playing = $state(false);
  let now = $state(0);
  let duration = $state(0);
  let copied = $state(false);
  let titleEl = $state(null);
  let recapText = $state("");
  let tab = $state("summary");           // the right card: summary | notes
  let pane = $state("text");             // a narrow window shows one column at a time: text | side

  // In-place corrections (PM-25).
  let editSeg = $state(null);            // {idx, text}
  async function saveSegment() {
    const e = editSeg;
    editSeg = null;
    try {
      await api(`/api/sources/${id}/segments/${e.idx}`, { method: "PATCH", body: { text: e.text } });
      await load();
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  let summaryCopied = $state(false);
  async function copySummaryAsEmail() {
    const plain = recapText.replace(/^#+\s*/gm, "").replace(/\*\*(.+?)\*\*/g, "$1").replace(/\[[^\]]*?(\d\d:\d\d)[^\]]*\]/g, "($1)");
    await navigator.clipboard.writeText(t("tr.recap_intro", { title: source.title }) + "\n\n" + plain.trim());
    summaryCopied = true;
    setTimeout(() => (summaryCopied = false), 1500);
  }

  async function load() {
    if (!id) return;                     // a recap that finished after the page was left
    loadError = "";
    try {
      source = await api(`/api/sources/${id}`);
      rememberSource(id);
    } catch (err) {
      source = null;
      loadError = err.message;
    }
  }

  // Reload when the route points at another source; keep polling while it's being processed. While it is being
  // recorded the live poller (lib/live.svelte.js) follows the transcript; once the recorder stops, the source
  // is reloaded until the final transcription has finished.
  $effect(() => {
    const current = id;
    let stop = false;
    load().then(async () => {
      if (focusSeg != null) showSegment(focusSeg);
      if (focusNotes) showNotes();
      while (!stop && source && source.id === current && (source.status === "processing" || source.status === "recording")) {
        await new Promise(r => setTimeout(r, 2000));
        if (!stop && (source?.status !== "recording" || (live && !live.state.recording))) await load();
      }
    });
    return () => { stop = true; };
  });

  // ── live session (5.0 C4.1) ───────────────────────────────────────────────
  const isLive = $derived(source?.status === "recording");
  let live = $state(null);
  let liveBody = $state(null);
  let stick = true;                      // follow the newest line while the reader is at the bottom
  let stopping = $state(false);
  $effect(() => {
    if (!isLive) { live = null; return; }
    const l = createLive(id);
    live = l;
    return l.follow(st => adoptRecording(id, st));      // after a reload: take the recording over
  });
  const liveSt = $derived(live?.state || null);
  const livePaused = $derived(cap.recording && cap.sourceId === id ? cap.paused : !!liveSt?.paused);
  const liveSeconds = $derived(cap.recording && cap.sourceId === id ? cap.elapsed : Math.floor(liveSt?.elapsed || 0));
  const liveName = l => (l === "BA" || l === "OTHER" ? t(l === "BA" ? "spk.ba" : "spk.other") : speakerDisplay(l, null, t));
  // After stop the live lines stay until the full transcript replaces them, and stay as the rough version when the
  // full pass failed or has not run (5.0.5).
  const rough = $derived(source && source.status !== "ready" && !isLive ? source.segments.filter(s => s.provisional) : []);
  function onLiveScroll(e) {
    const el = e.currentTarget;
    stick = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
  }
  $effect(() => {
    liveSt?.segments.length;
    if (stick && liveBody) requestAnimationFrame(() => { if (liveBody) liveBody.scrollTop = liveBody.scrollHeight; });
  });
  async function liveToggle() {
    if (!cap.recording && liveSt) adoptRecording(id, liveSt);
    await togglePause();
    live?.poll();
  }
  // The silence countdown (5.0 C4.3) shows after two quiet minutes; "Не останавливать" turns it off for this recording.
  const HINT_AFTER = 120;
  const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const silence = $derived(liveSt?.silence || 0);
  const silenceStop = $derived(liveSt?.silence_stop || 0);
  const showSilence = $derived(isLive && !livePaused && silenceStop > 0 && silence >= HINT_AFTER);
  async function keepGoing() {
    try { await api("/desktop-record/keep", { method: "POST" }); live?.poll(); }
    catch (err) { toast(err.message, { kind: "danger" }); }
  }
  // The recording stopped itself after a long silence (5.0 C4.3): said on the page until the meeting is processed.
  let stoppedBy = $state(null);
  $effect(() => { if (liveSt?.stopped?.reason === "silence") stoppedBy = liveSt.stopped; });
  $effect(() => { id; stoppedBy = null; });
  const silenceStopped = $derived(stoppedBy || (cap.autoStopped?.sourceId === id ? cap.autoStopped : null));

  async function liveStop() {
    if (!cap.recording && liveSt) adoptRecording(id, liveSt);
    stopping = true;
    try { await stopRecording(); } finally { stopping = false; }
    await load();
  }
  // The meters by the time: decorative, they breathe while it records and lie flat on pause.
  const BARS = 14;

  const speakerOrder = $derived(source ? [...new Set(source.segments.map(s => s.speaker).filter(Boolean))] : []);
  // The chips: "Вы" first, then by how many lines each said, on one line: as many as fit next to "+N" (six at most),
  // the rest behind "+N". The widths come from a hidden copy of the whole row.
  const CHIPS_MAX = 6;
  let moreOpen = $state(false);
  let chipsEl = $state(null);
  let measureEl = $state(null);
  let fit = $state(CHIPS_MAX);
  function measureChips() {
    if (!chipsEl || !measureEl) return;
    const w = [...measureEl.children].map(c => c.getBoundingClientRect().width);
    const plus = w.pop(), room = chipsEl.clientWidth, n = w.length, GAP = 8;
    let k = 0, used = 0;
    while (k < Math.min(n, CHIPS_MAX)) {
      const next = used + (k ? GAP : 0) + w[k];
      const tail = k + 1 < n ? GAP + plus : 0;
      if (next + tail > room) break;
      used = next; k++;
    }
    fit = Math.max(1, k);
  }
  $effect(() => {
    chipOrder; app.lang; source?.speaker_names;
    if (!chipsEl) return;
    const ro = new ResizeObserver(measureChips);
    ro.observe(chipsEl);
    requestAnimationFrame(measureChips);
    return () => ro.disconnect();
  });
  const chipOrder = $derived.by(() => {
    const n = {};
    for (const s of source?.segments || []) if (s.speaker) n[s.speaker] = (n[s.speaker] || 0) + 1;
    return [...speakerOrder].sort((a, b) => (b === "BA") - (a === "BA") || n[b] - n[a]);
  });
  // Two-channel recordings label the sides, not people: "Вы" (the microphone) and "Собеседники".
  const nameOf = (label, given) => speakerDisplay(label, given, t);
  const youCls = label => (label === "BA" ? "you" : "");
  // Documents and emails have no timing: shown as paragraphs, without the time column.
  const isText = $derived(source ? !source.segments.some(s => s.start != null) : false);
  const blockTitle = $derived(source?.kind === "email" ? t("tr.block.email")
    : source?.kind === "document" ? t("tr.block.document") : t("meet.tab.transcript"));
  const email = $derived(source?.meta?.email || null);
  const activeIdx = $derived.by(() => {
    if (!source || !playing && !now) return -1;
    const segs = source.segments;
    for (let i = segs.length - 1; i >= 0; i--) if (segs[i].start != null && segs[i].start <= now + 0.05) return segs[i].idx;
    return -1;
  });

  // Opened at a line: bring its line into view and mark it briefly.
  let flashIdx = $state(null);
  function showSegment(idx) {
    const seg = source?.segments.find(s => s.idx === idx);
    if (!seg) return;
    pane = "text";
    flashIdx = idx;
    requestAnimationFrame(() => document.getElementById(`seg-${idx}`)?.scrollIntoView({ block: "center" }));
    if (audio && seg.start != null) audio.currentTime = seg.start;
    setTimeout(() => (flashIdx = null), 2400);
  }
  // Opened at its notes (#/meeting/<id>/notes, 5.0.10): the Заметки tab, with the cursor at the end of the notes.
  let flashNotes = $state(false);
  function showNotes() {
    tab = "notes";
    pane = "side";
    flashNotes = true;
    setTimeout(() => {
      const ta = document.querySelector(".side-card textarea, .notes-card textarea");
      if (ta) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
    }, 60);
    setTimeout(() => (flashNotes = false), 2400);
  }
  // A [Name, mm:ss] reference in the recap: the line said at that moment.
  function showTime(seconds) {
    let idx = null;
    for (const seg of source?.segments || []) if (seg.start != null && seg.start <= seconds + 0.5) idx = seg.idx;
    if (idx == null && source?.segments.length) idx = source.segments[0].idx;
    if (idx != null) showSegment(idx);
  }

  function seek(seconds) {
    if (!audio || seconds == null) return;
    audio.currentTime = seconds;
    audio.play();
  }
  function togglePlay() { if (!audio) return; audio.paused ? audio.play() : audio.pause(); }

  $effect(() => {
    // Keep the playing line in view.
    if (activeIdx < 0 || !playing) return;
    document.getElementById(`seg-${activeIdx}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });

  // The player's bars: how much of each slice of the meeting has speech in it, from the transcript's line times.
  const WAVE = 56;
  const total = $derived(duration || source?.duration || 0);
  const wave = $derived.by(() => {
    if (!source || !total) return [];
    const cover = new Array(WAVE).fill(0), step = total / WAVE;
    for (const s of source.segments) {
      if (s.start == null) continue;
      const a = s.start, b = s.end ?? s.start + 2;
      for (let i = Math.floor(a / step); i <= Math.min(WAVE - 1, Math.floor(b / step)); i++) {
        cover[i] += Math.max(0, Math.min(b, (i + 1) * step) - Math.max(a, i * step)) / step;
      }
    }
    return cover.map((c, i) => 6 + Math.round(Math.min(1, c) * (14 + ((i * 37) % 9))));
  });
  const played = $derived(total ? now / total : 0);
  function waveSeek(e) {
    const r = e.currentTarget.getBoundingClientRect();
    if (audio && total) { audio.currentTime = Math.max(0, Math.min(total, (e.clientX - r.left) / r.width * total)); }
  }
  function waveKey(e) {
    if (!audio) return;
    if (e.key === "ArrowRight") { e.preventDefault(); audio.currentTime = Math.min(total, audio.currentTime + 5); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); audio.currentTime = Math.max(0, audio.currentTime - 5); }
  }

  // The title is edited in place: blur or Enter saves, Escape puts it back.
  $effect(() => {
    const title = source?.title || "";
    if (titleEl && document.activeElement !== titleEl) titleEl.textContent = title;
  });
  async function saveTitle() {
    if (!source || !titleEl) return;
    const title = (titleEl.textContent || "").replace(/\s+/g, " ").trim();
    if (!title || title === source.title) { titleEl.textContent = source.title; return; }
    try {
      source = { ...source, ...(await api(`/api/sources/${id}`, { method: "PATCH", body: { title } })) };
      loadSources();
      toast(t("meet.renamed"));
    } catch (err) { titleEl.textContent = source.title; toast(err.message, { kind: "danger" }); }
  }
  function titleKey(e) {
    if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
    else if (e.key === "Escape") { e.preventDefault(); e.currentTarget.textContent = source?.title || ""; e.currentTarget.blur(); }
  }

  // Participants: a chip per speaker; a click opens its name.
  let naming = $state(null);             // {label, name}
  async function renameSpeaker() {
    const n = naming;
    naming = null;
    if (!n) return;
    const name = n.name.trim();
    if ((source.speaker_names[n.label] || "") === name) return;
    try {
      await api(`/api/sources/${id}/speakers/${encodeURIComponent(n.label)}`, { method: "PUT", body: { name } });
      await load();
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  function onDoc(e) {
    if (naming && !e.target.closest?.(".namepop, .pchip")) renameSpeaker();
    if (moreOpen && !e.target.closest?.(".morepop, .pmore")) moreOpen = false;
  }

  // Through the shared tracker, so the job shows in the status chip. The ⋯ menu offers both languages (5.0.7).
  async function retranscribe(lang = projectAsrLang(), device = null) {
    await transcribeSaved(id, asrModelFor(lang), device);
    await load();
  }

  async function copyText() {
    await navigator.clipboard.writeText(source.text);
    copied = true;
    setTimeout(() => (copied = false), 1500);
  }

  const project = $derived(currentProject());
  // The crumb: the project (cut at 240 px), the date, the length, the kind in the list's word for it.
  const head = $derived(source ? [fmtDate(source.created_at, app.lang), source.duration ? fmtTime(source.duration) : "",
    source.kind === "audio" ? t("meet.tag.import") : source.kind === "email" || source.kind === "document" ? t("kind." + source.kind) : ""]
    .filter(Boolean).join(" · ") : "");

  // The search highlights and counts its hits; Enter / ⇧Enter step through them.
  let find = $state("");
  let focusIdx = $state(null);
  let speed = $state(1);
  let hitAt = $state(0);
  const needle = $derived(find.trim().toLowerCase());
  const lines = $derived(source ? source.segments : []);
  $effect(() => { if (audio) audio.playbackRate = speed; });

  const countIn = (text) => { if (!needle) return 0; const low = text.toLowerCase(); let n = 0, i = -1; while ((i = low.indexOf(needle, i + 1)) >= 0) { n++; i += needle.length - 1; } return n; };
  const hitBase = $derived.by(() => {
    const base = {};
    let n = 0;
    for (const seg of lines) { base[seg.idx] = n; n += countIn(seg.text); }
    base.total = n;
    return base;
  });
  const hitTotal = $derived(hitBase.total || 0);
  $effect(() => { needle; hitAt = 0; });
  function step(dir) {
    if (!hitTotal) return;
    hitAt = (hitAt + dir + hitTotal) % hitTotal;
    requestAnimationFrame(() => document.getElementById(`hit-${hitAt}`)?.scrollIntoView({ block: "center" }));
  }
  function pieces(seg) {
    if (!needle) return linkParts(seg.text);
    const out = [], low = seg.text.toLowerCase();
    let n = hitBase[seg.idx] || 0, at = 0, i;
    while ((i = low.indexOf(needle, at)) >= 0) {
      if (i > at) out.push({ t: seg.text.slice(at, i) });
      out.push({ t: seg.text.slice(i, i + needle.length), h: n++ });
      at = i + needle.length;
    }
    if (at < seg.text.length) out.push({ t: seg.text.slice(at) });
    return out;
  }

  // Neighbouring meetings: ⌥↑ / ⌥↓.
  const ordered = $derived([...app.sources].sort((a, b) => (b.created_at || 0) - (a.created_at || 0)));
  function onKey(e) {
    const key = keyOf(e);
    if (app.route.name !== "transcript" || app.palette) return;
    if (e.altKey && (key === "ArrowUp" || key === "ArrowDown")) {
      const i = ordered.findIndex(s => s.id === id);
      const next = ordered[i + (key === "ArrowDown" ? 1 : -1)];
      if (next) { e.preventDefault(); go(`/meeting/${next.id}`); }
      return;
    }
    if (key === "Escape" && naming) { naming = null; return; }
    if (e.target.closest("input, textarea, select, [contenteditable], .menu")) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (key === " " && source?.audio_url) { e.preventDefault(); togglePlay(); }
    else if (key === "/") { e.preventDefault(); document.getElementById("tr-find")?.focus(); }
  }
  // One "Save audio…" item per file the source keeps: a recording has both sides mixed plus each channel,
  // an import has the file the user dropped in.
  const audioItems = $derived((source?.audio_files || []).map((f, _, all) =>
    ({ value: "audio:" + f.id, label: audioLabel(f, all.length), icon: "download", hint: fmtBytes(f.size) })));
  const moreItems = $derived(!source ? [] : [
    ...(source.status === "ready" ? [{ value: "txt", label: t("tr.save_txt"), icon: "download" }] : []),
    ...(audioItems.length ? [...(source.status === "ready" ? [{ sep: true }] : []), ...audioItems] : []),
    ...(source.status === "ready" && source.audio_url ? [{ sep: true }, ...asrLangs().map(l => ({ value: "asr:" + l,
      label: asrLangs().length > 1 ? `${t("tr.asr_again")} · ${t("mlang." + l)}` : t("tr.asr_again"), icon: "wave" }))] : []),
  ]);
  function more(v) {
    if (v === "txt") saveText(`${source.title}.txt`, source.text);
    else if (v.startsWith("asr:")) retranscribe(v.slice(4));
    else if (v.startsWith("audio:")) { const f = source.audio_files.find(x => x.id === v.slice(6)); if (f) saveAudio(source, f); }
  }
  function saveMainAudio() {
    const f = source?.audio_files?.[0];
    if (f) saveAudio(source, f).catch(e => toast(String(e?.message || e), { kind: "danger" }));
  }
  const desktop = () => !!window.pywebview?.api;
  async function showLogs() {
    const r = await api("/api/storage").catch(() => null);
    if (r?.logs && desktop()) window.pywebview.api.reveal(r.logs);
    else go("/settings/system");
  }
</script>

<svelte:window onkeydown={onKey} />
<svelte:document onmousedown={onDoc} />

{#snippet liveLine(seg, provisional)}
  <div class="ln" class:provisional id="seg-{seg.idx}">
    <span class="t">{seg.start != null ? fmtTime(seg.start) : ""}</span>
    <b class={youCls(seg.speaker)} title={seg.speaker ? liveName(seg.speaker) : ""}>{seg.speaker ? liveName(seg.speaker) : ""}</b>
    <span class="tx">{#each linkParts(seg.text) as part, k (k)}{#if part.href}<a class="ext" href={part.href} target="_blank" rel="noopener">{part.t}</a>{:else}{part.t}{/if}{/each}</span>
  </div>
{/snippet}

{#snippet paneSwitch(side)}
  <div class="seg pane-switch" role="tablist">
    <button role="tab" aria-selected={pane === "text"} onclick={() => (pane = "text")}>{t("meet.tab.transcript")}</button>
    <button role="tab" aria-selected={pane === "side"} onclick={() => (pane = "side")}>{side}</button>
  </div>
{/snippet}

{#snippet chip(label)}
  {@const name = nameOf(label, source.speaker_names[label])}
  <span class="pwrap">
    <button class="btn sm pchip" onclick={() => (naming = naming?.label === label ? null : { label, name: source.speaker_names[label] || "" })}
            title="{name} · {t('tr.speaker_hint')}" aria-label={t("tr.speaker_rename", { name })} aria-expanded={naming?.label === label}>
      <i class="d {label === 'BA' ? 'you' : speakerClass(label, speakerOrder)}"></i><span class="trunc">{name}</span></button>
    {#if naming?.label === label}
      <div class="menu namepop">
        <!-- svelte-ignore a11y_autofocus -->
        <input class="input" bind:value={naming.name} placeholder={t("tr.speaker_name")} autofocus aria-label={t("tr.speaker_name")}
               onkeydown={e => { if (e.key === "Enter") renameSpeaker(); }} />
        <p class="hint">{t("tr.speaker_hint")}</p>
      </div>
    {/if}
  </span>
{/snippet}

{#snippet findBox()}
  <label class="search find">
    <Icon name="search" size={14} />
    <input id="tr-find" type="search" bind:value={find} placeholder={t("mt.find")} aria-label={t("tr.find")} title={t("mt.find_tip")}
           onkeydown={e => { if (e.key === "Enter") { e.preventDefault(); step(e.shiftKey ? -1 : 1); }
                             else if (e.key === "Escape") { find = ""; e.currentTarget.blur(); } }} />
    {#if needle}<span class="mono hits" aria-live="polite">{hitTotal ? t("mt.hits", { i: hitAt + 1, n: hitTotal }) : t("mt.no_hits")}</span>
    {:else}<span class="kbd">/</span>{/if}
  </label>
{/snippet}

{#snippet skeleton(n)}
  <div class="card skel" aria-hidden="true">{#each [72, 90, 64, 84, 58, 88, 70].slice(0, n) as w, i (i)}<i style="width: {w}%"></i>{/each}</div>
{/snippet}

<div class="mtg scroll">
  {#if !id}
    <div class="empty"><p>{t("tr.none")}</p>
      <button class="btn" onclick={() => go("/meetings")}>{t("tr.back")}</button></div>
  {:else if loadError}
    <div class="pad"><div class="banner danger"><Icon name="warn" /><span class="grow">{loadError}</span>
      <button class="btn sm" onclick={load}>{t("ov.retry")}</button></div></div>
  {:else if source}
    {#if source.audio_url}
      <audio bind:this={audio} src={source.audio_url} preload="metadata"
             ontimeupdate={() => (now = audio.currentTime)} onloadedmetadata={() => (duration = audio.duration)}
             onplay={() => (playing = true)} onpause={() => (playing = false)}></audio>
    {/if}

    <section class="mh" class:live={isLive}>
      <button class="crumb cap" onclick={() => go("/meetings")} title={t("shell.back", { name: t("nav.meetings") })}>
        {#if project?.name}<span class="cproj" title={project.name}>{project.name}</span><span class="sep">{" · "}</span>{/if}<span>{head}</span></button>
      <div class="mh-row">
      <div class="mt-wrap">
        <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
        <h1 class="mt-title" contenteditable="true" spellcheck="false" bind:this={titleEl}
            title={t("meet.title_tip")} aria-label={t("tr.edit_title")} onblur={saveTitle} onkeydown={titleKey}></h1>
        {#if email && (email.from || email.to)}
          <p class="t2 small">{[email.from ? `${t("tr.email_from")}: ${email.from}` : "", email.to ? `${t("tr.email_to")}: ${email.to}` : ""].filter(Boolean).join(" · ")}</p>
        {/if}
      </div>
      <div class="mh-acts">
        {#if isLive}
          <div class="recscreen" class:paused={livePaused}>
            <span class="rs-time">
              <span class="px rs-label" class:blink={!livePaused}>{livePaused ? "PAUSE" : "REC"}</span>
              <span class="px rs-clock" aria-label={t("live.elapsed_aria", { time: clock(liveSeconds) })}>{clock(liveSeconds)}</span>
            </span>
            <span class="meters" aria-hidden="true">
              {#each ["SYS", "MIC"] as ch, r (ch)}
                <span class="meter"><span class="mono">{ch}</span>
                  <span class="bars">{#each Array(BARS) as _, i (i)}<i style="animation-delay: {((i * 7 + r * 5) % 11) * 90}ms"></i>{/each}</span></span>
              {/each}
            </span>
          </div>
          <button class="btn lg" onclick={liveToggle} disabled={stopping}>
            <Icon name={livePaused ? "play" : "pause"} size={16} /> {livePaused ? t("live.resume") : t("live.pause")}</button>
          <button class="btn lg rec" onclick={liveStop} disabled={stopping}>
            {#if stopping}<span class="spinner"></span>{:else}<i class="sq"></i>{/if}{t("live.stop_tip")}</button>
        {:else if source.status === "ready"}
          <button class="btn" onclick={copyText}><Icon name={copied ? "check" : "copy"} size={16} /> {copied ? t("tr.copied") : t("tr.copy_text")}</button>
          {#if moreItems.length}<PopMenu cls="btn" text={t("tr.more")} chevron="chevd" ariaLabel={t("tr.more")} align="right" onpick={more} items={moreItems} />{/if}
        {:else if source.status === "failed"}
          {#if source.audio_files?.length}<button class="btn" onclick={saveMainAudio}><Icon name="download" size={16} /> {t("tr.save_audio")}</button>{/if}
          {#if audioItems.length > 1}<PopMenu cls="btn" text={t("tr.more")} chevron="chevd" ariaLabel={t("tr.more")} align="right" onpick={more} items={audioItems} />{/if}
        {:else if source.status === "recorded"}
          {#if audioItems.length}<PopMenu cls="btn" text={t("tr.more")} chevron="chevd" ariaLabel={t("tr.more")} align="right" onpick={more} items={audioItems} />{/if}
          {#if source.audio_url}<TranscribePop onstart={l => retranscribe(l)} />{/if}
        {/if}
      </div>
      </div>
      {#if showSilence}
        <div class="silence" role="status">
          <span class="sl-text"><Icon name="clock" size={16} /> {t("live.silence_hint", { quiet: mmss(silence), left: mmss(Math.max(0, silenceStop - silence)) })}</span>
          <span class="sl-bar"><i style:width={Math.min(100, 100 * silence / silenceStop) + "%"}></i></span>
          <button class="btn sm keep" onclick={keepGoing}>{t("live.keep_going")}</button>
        </div>
      {/if}
    </section>

    {#if isLive}
      {@render paneSwitch(t("meet.tab.notes"))}
      <div class="cols" data-pane={pane}>
        <section class="card tcard" aria-label={t("meet.tab.transcript")}>
          <div class="thead">
            <h2>{t("meet.tab.transcript")}</h2>
            <span class="legend"><i class="d"></i>{t("live.legend.sys")}</span>
            <span class="legend"><i class="d you"></i>{t("live.legend.mic")}</span>
          </div>
          <div class="lines scroll" bind:this={liveBody} onscroll={onLiveScroll}>
            {#each liveSt?.segments || [] as seg (seg.idx)}{@render liveLine(seg, seg.provisional)}{/each}
          </div>
          {#if livePaused}
            <p class="listening"><Icon name="pause" size={14} /> {t("live.paused_note")}</p>
          {:else if !liveSt || liveSt.live === "off"}
            <p class="listening"><Icon name="clock" size={14} /> {t("live.after_stop")}</p>
          {:else}
            <p class="listening"><span class="spinner"></span> {t("live.listening")} {t("live.names_later")}{#if liveSt.live === "catching_up"} · {t("live.catching_up")}{/if}</p>
          {/if}
        </section>
        <section class="side-col" aria-label={t("meet.tab.notes")}>
          <div class="card notes-card"><NotesEditor sourceId={id} value={source.notes} onsaved={text => { if (source) source.notes = text; }} /></div>
          <div class="card info"><Icon name="info" size={16} />
            <span>{silenceStop ? t("live.safe_note", { n: Math.round(silenceStop / 60) }) : t("live.safe_note_off")}</span></div>
        </section>
      </div>

    {:else if source.status !== "ready"}
      <div class="pad">
        {#if silenceStopped}
          <div class="banner warn"><Icon name="clock" /><span class="grow">{t("live.stopped_silence_n", { n: silenceStopped.minutes })}</span></div>
        {/if}
        {#if source.status === "processing"}
          <div class="card prog-card">
            <span class="spinner"></span>
            <span class="grow"><b>{app.jobs[id]?.message || t("tr.processing")}</b>
              <span class="t2 small">{t("tr.keep_working")}</span></span>
            {#if app.jobs[id]}<span class="mono t2">{Math.round(app.jobs[id].progress || 0)}%{#if app.jobs[id].eta} · {app.jobs[id].eta}{/if}</span>{/if}
          </div>
          {#if app.jobs[id]}<div class="bar"><i style:width={(app.jobs[id].progress || 0) + "%"}></i></div>{/if}
        {:else if source.status === "recorded" && !source.audio_url}
          <div class="banner warn fail" role="alert"><Icon name="warn" />
            <span class="grow"><b>{t("meet.no_audio")}</b><span class="t2 small">{t("meet.no_audio_d")}</span></span></div>
        {:else if source.status === "recorded"}
          <div class="banner warn fail"><Icon name="clock" /><span class="grow">{t("meet.raw_kept")}</span></div>
        {:else if source.status === "failed"}
          <!-- what went wrong in words; the raw error under Подробности -->
          <div class="banner danger fail" role="alert"><Icon name="warn" />
            <span class="grow"><b>{failureTitle(source.error)}</b><span class="t2 small">{t("meet.err_kept")}</span>
              {#if source.error}<details class="raw"><summary>{t("meet.details")}</summary><pre class="mono">{source.error}</pre></details>{/if}</span>
          </div>
        {/if}
        {#if rough.length}
          <div class="card tcard">
            <p class="rough-note">{t(source.status === "processing" ? "live.kept_processing" : "live.kept_rough")}</p>
            <div class="lines">{#each rough as seg (seg.idx)}{@render liveLine(seg, true)}{/each}</div>
          </div>
        {:else if source.status === "processing"}
          {@render skeleton(7)}
        {:else}
          <!-- nothing is loading: no skeleton, the empty state and what one can do -->
          <div class="card no-text">
            <p>{t("meet.no_text")}</p>
            <div class="acts">
              {#if source.status === "failed" && source.audio_url}
                <button class="btn primary" onclick={() => retranscribe()}>{t("meet.retry")}</button>
                <button class="btn" onclick={() => retranscribe(projectAsrLang(), "cpu")}>{t("meet.cpu_retry")}</button>
              {:else if source.audio_url}
                <button class="btn primary" onclick={() => retranscribe()}><Icon name="wave" size={16} /> {t("meet.transcribe")}</button>
              {:else if source.folder && desktop()}
                <button class="btn" onclick={() => window.pywebview.api.reveal(source.folder)}><Icon name="folder" size={16} /> {t("meet.show_folder")}</button>
              {/if}
              {#if source.status === "failed"}<button class="btn ghost logs" class:flush={!source.audio_url} onclick={showLogs}><Icon name="doc" size={16} /> {t("set.sys.logs")}</button>{/if}
            </div>
          </div>
        {/if}
      </div>

    {:else}
      {@render paneSwitch(t("meet.tab.summary"))}
      <div class="cols" data-pane={pane}>
        <section class="card tcard" aria-label={blockTitle}>
          {#if source.audio_url}
            <div class="player">
              <button class="btn primary play" onclick={togglePlay} aria-label={playing ? t("tr.pause") : t("tr.play")} title="{playing ? t('tr.pause') : t('tr.play')} · Space">
                <Icon name={playing ? "pause" : "play"} size={16} /></button>
              <!-- svelte-ignore a11y_click_events_have_key_events -->
              <div class="wave" role="slider" tabindex="0" aria-label={t("tr.seek")} aria-valuemin="0" aria-valuemax={Math.round(total)}
                   aria-valuenow={Math.round(now)} aria-valuetext="{fmtTime(now)} / {fmtTime(total)}" onclick={waveSeek} onkeydown={waveKey}>
                {#each wave as h, i (i)}<i style="height: {h}px" class:on={i / wave.length < played}></i>{/each}
                <span class="head" style:left={played * 100 + "%"}></span>
              </div>
              <span class="mono time">{fmtTime(now)} <span class="t3">/ {fmtTime(total)}</span></span>
              <span class="up"><PopMenu cls="btn sm" text={String(speed).replace(".", app.lang === "ru" ? "," : ".") + "×"} chevron="" value={speed} ariaLabel={t("tr.speed")} align="right"
                       items={[0.75, 1, 1.25, 1.5, 2].map(v => ({ value: v, label: String(v).replace(".", app.lang === "ru" ? "," : ".") + "×" }))}
                       onpick={v => (speed = v)} /></span>
              {@render findBox()}
            </div>
          {/if}
          <!-- participants: the label on its own line, the chips across the card's width ("Вы" first, then who said
               most), more than six behind "+N"; Find sits in the player's line, or here when there is no audio -->
          <div class="ptools">
            <div class="phead">
              {#if speakerOrder.length && !isText}<span class="cap">{t("tr.speakers")}</span>{:else}<h2>{blockTitle}</h2>{/if}
              {#if !source.audio_url}{@render findBox()}{/if}
            </div>
            {#if speakerOrder.length && !isText}
              <div class="chips" bind:this={chipsEl}>
                {#each chipOrder.slice(0, fit) as label (label)}{@render chip(label)}{/each}
                {#if chipOrder.length > fit}
                  <span class="pwrap">
                    <button class="btn sm pmore" onclick={() => (moreOpen = !moreOpen)} aria-expanded={moreOpen}
                            title={t("tr.more_speakers", { n: chipOrder.length - fit })}>+{chipOrder.length - fit}</button>
                    {#if moreOpen}<div class="menu morepop">{#each chipOrder.slice(fit) as label (label)}{@render chip(label)}{/each}</div>{/if}
                  </span>
                {/if}
                <span class="chips measure" bind:this={measureEl} aria-hidden="true">
                  {#each chipOrder as label (label)}<span class="btn sm pchip-m"><i class="d"></i><span class="trunc">{nameOf(label, source.speaker_names[label])}</span></span>{/each}
                  <span class="btn sm pmore-m">+{chipOrder.length}</span>
                </span>
              </div>
            {/if}
          </div>

          <div class="lines scroll">
            {#if !source.segments.length}
              <div class="empty"><p>{t("tr.no_segments")}</p></div>
            {:else}
              {#each lines as seg (seg.idx)}
                <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
                <div class="ln" class:para={isText} class:playing={seg.idx === activeIdx} class:flash={seg.idx === flashIdx}
                     class:focus={seg.idx === focusIdx} id="seg-{seg.idx}" onclick={() => (focusIdx = seg.idx)}
                     ondblclick={() => !isText && (editSeg = { idx: seg.idx, text: seg.text })} title={isText ? "" : t("tr.correct_tip")}>
                  {#if isText}
                    <span class="t">{seg.idx + 1}</span>
                  {:else if seg.start != null}
                    <button class="t" disabled={!source.audio_url} onclick={e => { e.stopPropagation(); seek(seg.start); }}
                            title={source.audio_url ? t("tr.play_from") : ""}>{fmtTime(seg.start)}</button>
                  {:else}<span class="t"></span>{/if}
                  {#if !isText}<b class={youCls(seg.speaker)} title={seg.speaker ? speakerDisplay(seg.speaker, seg.speaker_name, t) : ""}>{seg.speaker ? speakerDisplay(seg.speaker, seg.speaker_name, t) : ""}</b>{/if}
                  <div class="tx">
                    {#if editSeg?.idx === seg.idx}
                      <!-- svelte-ignore a11y_autofocus -->
                      <textarea class="input seg-edit" rows="3" bind:value={editSeg.text} autofocus aria-label={t("tr.correct")}
                                onclick={e => e.stopPropagation()}
                                onkeydown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); saveSegment(); }
                                                  if (e.key === "Escape") editSeg = null; }}></textarea>
                      <div class="actions">
                        <button class="btn sm primary" onclick={saveSegment}>{t("at.save")} <span class="kbd">↵</span></button>
                        <button class="btn sm ghost" onclick={() => (editSeg = null)}>{t("at.cancel")} <span class="kbd">esc</span></button>
                        <span class="hint">{t("tr.correct_note")}</span>
                      </div>
                    {:else}
                      {#each pieces(seg) as part, k (k)}{#if part.h != null}<mark class="hit" class:cur={part.h === hitAt} id="hit-{part.h}">{part.t}</mark>{:else if part.href}<a class="ext" href={part.href} target="_blank" rel="noopener" onclick={e => e.stopPropagation()}>{part.t}</a>{:else}{part.t}{/if}{/each}{#if seg.corrected} <span class="badge" title={t("tr.corrected_hint")}>{t("tr.corrected")}</span>{/if}
                    {/if}
                  </div>
                </div>
              {/each}
            {/if}
          </div>
        </section>

        <section class="side-col" aria-label={t("meet.tab.summary")}>
          <div class="card side-card" class:flash={flashNotes}>
            <div class="seg" role="tablist">
              <button role="tab" aria-selected={tab === "summary"} onclick={() => (tab = "summary")}>{t("meet.tab.summary")}</button>
              <button role="tab" aria-selected={tab === "notes"} onclick={() => (tab = "notes")}>{t("meet.tab.notes")}</button>
            </div>
            {#if tab === "summary"}
              <Recap {source} auto={autoSummarize} onref={showTime} onchange={load} bind:shown={recapText} />
              {#if recapText}
                <div class="sum-acts">
                  <button class="btn sm" onclick={copySummaryAsEmail} title={t("tr.recap")}><Icon name={summaryCopied ? "check" : "mail"} size={14} /> {summaryCopied ? t("tr.copied") : t("rc.as_mail")}</button>
                  <button class="btn sm" onclick={() => saveText(`${source.title}.txt`, recapText)} title={t("tr.save_txt")}><Icon name="download" size={14} /> .txt</button>
                </div>
              {/if}
            {:else}
              <div class="notes-tab"><NotesEditor sourceId={id} value={source.notes} head={false} onsaved={text => { if (source) source.notes = text; }} /></div>
            {/if}
          </div>
        </section>
      </div>
    {/if}
  {/if}
</div>

<style>
  audio { display: none; }
  .mtg { height: 100%; display: flex; flex-direction: column; min-height: 0; }
  .pad { padding: 0 var(--gutter) var(--gutter); display: flex; flex-direction: column; gap: 16px; }
  .small { font-size: 13px; }
  .card { background: var(--surface); border: 1px solid var(--field-line); border-radius: var(--r-l); min-width: 0; }

  /* the head */
  /* the head: the crumb, then the title and the actions on one line, centred on each other */
  .mh { display: flex; flex-direction: column; gap: 16px; padding: 24px var(--gutter) 16px; flex: none; }
  .mh.live { border-bottom: 1px solid var(--outline-2); padding-bottom: 24px; margin-bottom: 20px; }
  /* the actions stand by the title's first line, however many lines it takes */
  .mh-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px 24px; flex-wrap: wrap; }
  .mh-row > .mh-acts { margin-top: -3px; }
  .mh.live .mh-row { align-items: center; } .mh.live .mh-row > .mh-acts { margin-top: 0; }
  .mt-wrap { min-width: 0; flex: 1 1 320px; }
  .crumb { border: 0; background: none; padding: 0; margin: 0 0 -8px; cursor: pointer; text-align: left; align-self: flex-start;
    display: flex; align-items: baseline; max-width: 100%; white-space: nowrap; }
  .cproj { max-width: 240px; overflow: hidden; text-overflow: ellipsis; }
  .crumb .sep { white-space: pre; }
  .crumb:hover { color: var(--text-2); }
  .mt-title { font: 600 24px/1.25 var(--font); letter-spacing: -.01em; outline: none; border-radius: var(--r-s); cursor: text; word-break: break-word; }
  .mt-title:focus { box-shadow: 0 0 0 1px var(--field-focus); padding: 0 4px; }
  .mh-acts { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .mh.live .mh-acts { gap: 16px; }
  .sq { width: 10px; height: 10px; border-radius: 2px; background: var(--on-rec); flex: none; }

  /* the recorder's screen */
  .recscreen { display: flex; align-items: center; gap: 16px; padding: 12px 16px; border-radius: var(--r-l); border: 1px solid #2A1614;
    background-color: #070505; background-image: radial-gradient(rgba(255,69,58,.10) 1px, transparent 1.5px); background-size: 5px 5px; }
  .recscreen.paused { border-color: var(--field-line); background-image: radial-gradient(rgba(237,237,234,.05) 1px, transparent 1.5px); }
  .rs-time { display: flex; flex-direction: column; gap: 4px; }
  .px { font-family: var(--pixel); font-weight: 900; letter-spacing: .02em; font-variant-numeric: tabular-nums; }
  .rs-label { font-size: 13px; letter-spacing: .1em; color: var(--rec); }
  .rs-clock { font-size: 40px; line-height: 1; color: var(--rec); }
  .paused .rs-label, .paused .rs-clock { color: var(--text-3); }
  .blink { animation: blinkstep 1s steps(2) infinite; }
  @keyframes blinkstep { 50% { opacity: 0; } }
  .meters { display: flex; flex-direction: column; gap: 8px; }
  .meter { display: flex; align-items: center; gap: 8px; }
  .meter .mono { font-size: 11px; color: var(--text-3); width: 28px; }
  .bars { display: flex; align-items: center; gap: 2px; height: 14px; }
  .bars i { width: 4px; height: 4px; border-radius: 1px; background: var(--text); animation: meter 900ms ease-in-out infinite alternate; }
  .paused .bars i { animation: none; height: 3px; background: var(--outline-3); }
  @keyframes meter { 0% { height: 3px; } 60% { height: 9px; } 100% { height: 14px; } }

  .silence { flex-basis: 100%; display: flex; align-items: center; gap: 16px; flex-wrap: wrap; padding: 12px 16px; border-radius: var(--r-l);
    background: #1A1508; border: 1px solid #3A2F0F; color: #FBD56B; font-size: 14px; }
  .sl-text { display: flex; align-items: center; gap: 8px; font-variant-numeric: tabular-nums; }
  .sl-bar { flex: 1; min-width: 120px; height: 3px; background: #3A2F0F; border-radius: 2px; overflow: hidden; }
  .sl-bar i { display: block; height: 100%; background: var(--warn); }
  .keep { background: none; border-color: #5A4A1A; color: #FBD56B; }
  .keep:hover:not(:disabled) { background: #2A2110; border-color: #7A6424; color: #FBD56B; }

  /* the columns: the recap and the notes stay on the right, each column scrolls on its own; a narrow window
     shows one of them at a time (the switch above), never the recap under a long transcript */
  .cols { flex: 1; display: flex; gap: 20px; padding: 0 var(--gutter) var(--gutter); min-height: 0; align-items: stretch; }
  .tcard { flex: 1 1 480px; min-width: 0; padding: 16px 12px; display: flex; flex-direction: column; gap: 12px; min-height: 420px; }
  .side-col { flex: 0 1 360px; min-width: 300px; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 16px; }
  .pane-switch { display: none; }
  @media (max-width: 1280px) { .side-col { flex-basis: 320px; min-width: 280px; } }
  @media (max-width: 1060px) {
    .pane-switch { display: inline-flex; align-self: flex-start; margin: 0 var(--gutter) 12px; flex: none; }
    .cols[data-pane="text"] .side-col, .cols[data-pane="side"] .tcard { display: none; }
    .side-col { flex: 1 1 auto; min-width: 0; }
  }
  .thead { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; padding: 0 12px 8px; }
  .thead h2, .ptools h2 { font-size: 16px; font-weight: 600; }
  .legend { display: flex; align-items: center; gap: 8px; color: var(--text-2); font-size: 13px; }
  .d { width: 8px; height: 8px; border-radius: 50%; background: var(--text); flex: none; display: inline-block; }
  .d.you { background: none; box-shadow: inset 0 0 0 2px var(--text); }      /* red is for recording and errors only */
  .lines { display: flex; flex-direction: column; min-height: 0; flex: 1; }
  .ln { display: grid; grid-template-columns: 48px 112px minmax(0, 1fr); gap: 12px; padding: 8px 12px; border-radius: var(--r-m);
    font-size: 15px; line-height: 1.6; transition: background var(--d-base); scroll-margin: 80px 0; }
  .ln.para { grid-template-columns: 36px minmax(0, 1fr); }
  .ln .t { font: 400 12px/24px var(--mono); font-variant-numeric: tabular-nums; color: var(--text-3); border: 0; background: none; padding: 0;
    text-align: left; cursor: pointer; align-self: start; }
  .ln .t:hover:not(:disabled) { color: var(--text); }
  .ln .t:disabled { cursor: default; }
  .ln b { font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ln b.you { color: var(--text); font-weight: 600; }
  .ln .tx { min-width: 0; text-wrap: pretty; overflow-wrap: anywhere; }
  .ln.provisional .tx { color: var(--text-3); }
  .lines .ln.provisional:last-child .tx::after { content: ""; display: inline-block; width: 8px; height: 17px; background: var(--text);
    margin-left: 3px; vertical-align: -3px; animation: blinkstep 1s steps(2) infinite; }
  .ln:hover { background: var(--hover); }
  .ln.focus { background: var(--selected); }
  .ln.playing { background: var(--selected); box-shadow: inset 2px 0 0 var(--rec); }
  .ln.flash { animation: flash 2.4s ease-out; }
  @keyframes flash { 0%, 40% { background: var(--mark); } }
  mark.hit { background: var(--rec); color: var(--on-rec); border-radius: 4px; padding: 0 4px; }
  mark.hit.cur { box-shadow: 0 0 0 2px var(--text); }
  .seg-edit { font: 400 15px/1.6 var(--font); }
  .tx .actions { margin-top: var(--s-3); }
  .listening { display: flex; align-items: center; gap: 12px; color: var(--text-3); font-size: 13px; margin: 8px 12px 0; }
  .rough-note { margin: 0 12px; color: var(--text-3); font-size: 13px; }

  /* the player */
  .player { display: flex; align-items: center; gap: 16px; padding: 0 12px; }
  .play { width: 40px; height: 40px; padding: 0; border-radius: 50%; }
  .wave { flex: 1; min-width: 100px; display: flex; align-items: center; gap: 3px; height: 32px; position: relative; cursor: pointer; }
  .wave i { flex: 1; border-radius: 2px; background: #3A3A3F; transition: background var(--d-fast); }
  .wave i.on { background: var(--text); }
  .wave .head { position: absolute; top: -4px; bottom: -4px; width: 2px; background: var(--rec); transform: translateX(-1px); }
  .wave:focus-visible { outline-offset: 4px; }
  .time { font-size: 13px; white-space: nowrap; }
  .up :global(.menu) { min-width: 110px; }

  /* participants: the label, the chips wrapping under the first chip, Find on the right of the first line */
  .ptools { display: flex; flex-direction: column; gap: 8px; padding: 4px 0 12px; margin: 0 12px; border-bottom: 1px solid var(--outline-2); }
  .phead { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 20px; }
  .chips { display: flex; flex-wrap: nowrap; gap: 8px; min-width: 0; position: relative; }
  .chips.measure { position: absolute; left: 0; top: 0; visibility: hidden; pointer-events: none; width: max-content; }
  .pchip, .pchip-m { max-width: 200px; gap: 8px; }
  .pchip .trunc, .pchip-m .trunc { min-width: 0; }
  .morepop { top: calc(100% + 6px); left: 0; padding: 8px; display: flex; flex-wrap: wrap; gap: 8px; width: 280px; overflow: visible; max-height: none; }
  .morepop .pwrap { max-width: 100%; }
  .player .find { width: 160px; flex: none; }
  .pwrap { position: relative; }
  .pchip { gap: 8px; }
  .namepop { top: calc(100% + 6px); left: 0; width: 260px; padding: 10px; display: grid; gap: 8px; }
  .find { height: 32px; padding: 0 8px; width: 200px; max-width: 100%; }
  .find input { font-size: 13px; }
  .hits { font-size: 11px; white-space: nowrap; color: var(--text-2); }

  /* the right card: Резюме | Заметки */
  .side-card { padding: 16px 20px; display: flex; flex-direction: column; gap: 16px; }
  .side-card > .seg { align-self: flex-start; }
  .side-card.flash { border-color: var(--field-focus); }
  .sum-acts { display: flex; gap: 8px; flex-wrap: wrap; }
  .notes-tab { display: flex; flex-direction: column; min-height: 320px; }
  .notes-card { display: flex; flex-direction: column; flex: 1; min-height: 260px; }
  .info { padding: 16px 20px; display: flex; gap: 12px; align-items: flex-start; color: var(--text-2); font-size: 13px; }
  .info :global(svg) { flex: none; margin-top: 1px; }

  /* before the transcript */
  .prog-card { display: flex; align-items: center; gap: 16px; padding: 16px 20px; }
  .prog-card b { display: block; font-weight: 500; }
  .fail { align-items: flex-start; padding: 16px; }
  .fail > :global(svg) { margin-top: 2px; }                     /* by the first line, not the middle */
  .raw { margin-top: 8px; }
  .raw summary { cursor: pointer; font-size: 13px; color: var(--text-2); }
  .raw pre { margin-top: 8px; font-size: 12px; line-height: 1.5; color: var(--text-2); white-space: pre-wrap; overflow-wrap: anywhere; user-select: text; }
  .no-text { padding: 20px; display: grid; gap: 12px; justify-items: start; }
  .no-text p { color: var(--text-2); }
  .no-text .acts { display: flex; gap: 8px; flex-wrap: wrap; }
  .fail b { display: block; font-weight: 500; color: var(--text); margin-bottom: 4px; }

  .skel { padding: 24px; display: flex; flex-direction: column; gap: 12px; }
  .skel i { display: block; height: 12px; border-radius: var(--r-xs); background: var(--selected); }

  @media (max-width: 760px) {
    .mh { padding: 16px; } .cols, .pad { padding: 0 16px 16px; } .pane-switch { margin: 0 16px 12px; }
    .ln { grid-template-columns: 44px minmax(0, 1fr); } .ln b { grid-column: 2; } .ln .tx { grid-column: 2; }
    .ptools { grid-template-columns: minmax(0, 1fr); } .find { width: 100%; }
  }
</style>
