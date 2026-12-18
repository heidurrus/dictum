<script>
  // Status chip (prototype-v5 .status-chip): what the machine is doing. A recording first, else the first job
  // with its progress ring, else "Готово". Click lists every job with progress and cancel where it exists.
  import { api } from "../lib/api.js";
  import { app, t, go, toast } from "../lib/state.svelte.js";
  import { cap, clock } from "../lib/capture.svelte.js";

  let jobs = $state([]);
  let recording = $state(null);           // the server recorder (desktop window); cap.* covers a browser recording
  let now = $state(Date.now() / 1000);
  let open = $state(false);
  let wrap = $state(null);
  let timer = null;

  async function refresh() {
    clearTimeout(timer);
    try {
      const body = await api("/api/jobs");
      jobs = body.jobs || [];
      recording = body.recording;
    } catch (_) { /* the chip is optional; try again later */ }
    now = Date.now() / 1000;
    const busy = jobs.length || recording || cap.recording;
    timer = setTimeout(refresh, busy ? 2000 : 15000);
  }
  $effect(() => { app.jobsTick; cap.recording; refresh(); return () => clearTimeout(timer); });

  const recOn = $derived(cap.recording || !!recording);
  const recSeconds = $derived(cap.recording ? cap.elapsed : Math.floor(recording?.elapsed || 0));
  const first = $derived(jobs[0]);
  const kindText = j => t(`status.kind.${j.kind}`) === `status.kind.${j.kind}` ? t("status.kind.other") : t(`status.kind.${j.kind}`);
  const text = $derived(recOn ? t("status.recording", { time: clock(recSeconds) })
    : first ? (first.progress != null ? `${kindText(first)} · ${first.progress}% · ` : `${kindText(first)}… · `) + t("status.jobs_n", { n: jobs.length })
    : t("status.idle"));
  const elapsed = j => (j.started_at ? clock(Math.max(0, Math.floor(now - j.started_at))) : "");

  function onChip() {
    if (recOn) { go(cap.sourceId ? `/meeting/${cap.sourceId}` : "/meetings"); return; }   // the meeting page has the pill
    open = !open;
    if (open) refresh();
  }
  async function cancel(j) {
    try { await api(j.cancel_url, { method: "POST" }); } catch (err) { toast(err.message, { kind: "danger" }); }
    refresh();
  }
  function onDoc(e) { if (open && wrap && !wrap.contains(e.target)) open = false; }
  function onKey(e) { if (open && e.key === "Escape") open = false; }
</script>

<svelte:document onmousedown={onDoc} />
<svelte:window onkeydown={onKey} />

<div class="chip-wrap" bind:this={wrap}>
  {#if recOn}
    <button class="btn sm ghost status-chip" onclick={onChip} title={t("status.open_recording")} aria-label={text}>
      <span class="rec" aria-hidden="true"></span><span class="txt">{text}</span></button>
  {:else if first}
    <button class="btn sm status-chip busy" class:open onclick={onChip} title={t("status.title")} aria-label={text} aria-haspopup="dialog" aria-expanded={open}>
      <span class="spin" aria-hidden="true"></span><span class="txt">{jobs.length > 1 ? t("status.jobs_n", { n: jobs.length }) : text}</span>
      <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M3.5 6L8 10.5 12.5 6"/></svg></button>
  {:else}
    <button class="idle status-chip" onclick={onChip} title={t("status.title")} aria-label={text} aria-haspopup="dialog" aria-expanded={open}>
      <span class="ok" aria-hidden="true"></span><span class="txt">{text}</span></button>
  {/if}
  {#if open}
    <div class="menu jobs-pop" role="dialog" aria-label={t("status.title")}>
      <p class="menu-label">{t("status.title")}{jobs.length ? ` · ${jobs.length}` : ""}</p>
      {#each jobs as j, i (j.id)}
        <div class="job" class:first={i === 0}>
          <div class="row">
            <span class="grow"><b>{kindText(j)}</b>{#if j.label}<span class="sub trunc">{j.label}</span>{/if}</span>
            {#if j.cancellable && j.cancel_url}<button class="btn sm" onclick={() => cancel(j)}>{t("status.cancel")}</button>{/if}
          </div>
          {#if j.progress != null}<div class="bar"><i style:width={j.progress + "%"}></i></div>{/if}
          <span class="mono t2">{[j.progress != null ? j.progress + "%" : "", elapsed(j)].filter(Boolean).join(" · ")}</span>
        </div>
      {:else}
        <p class="none t3">{t("status.none")}</p>
      {/each}
    </div>
  {/if}
</div>

<style>
  .chip-wrap { position: relative; flex: none; }
  .status-chip { max-width: 46vw; }
  .status-chip.busy { color: var(--text); }
  .status-chip.open { border-color: var(--field-focus); }
  .idle { display: inline-flex; align-items: center; gap: 8px; height: 32px; padding: 0 8px; border: 0; background: none; border-radius: var(--r-m);
    color: var(--text-2); font: 400 13px/1 var(--font); cursor: pointer; }
  .idle:hover { color: var(--text); }
  .txt { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .spin { width: 14px; height: 14px; border-radius: 50%; border: 2px solid var(--outline); border-top-color: var(--text); flex: none;
    animation: spin 900ms linear infinite; }
  .rec { width: 8px; height: 8px; border-radius: 50%; background: var(--rec); flex: none; animation: blink 1.4s ease-in-out infinite; }
  .ok { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); flex: none; }
  .jobs-pop { right: 0; top: calc(100% + 8px); width: 400px; padding: 8px; }
  .job { padding: 8px; display: grid; gap: 8px; border-radius: var(--r-m); }
  .job.first { background: var(--selected); }
  .row { display: flex; gap: 8px; align-items: center; min-width: 0; }
  .row b { display: block; font-weight: 500; }
  .sub { display: block; font-size: 13px; color: var(--text-2); }
  .none { padding: var(--s-3) var(--s-4) var(--s-4); margin: 0; }
  @media (max-width: 760px) {
    .status-chip .txt { display: none; }
  }
</style>
