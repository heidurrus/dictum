<script>
  // Settings → Модели (5.0 C9): the provider, speech cards (/api/asr/models), language-model cards
  // (/api/local-llm), the "Claude (облако)" card with its key, the machine line and the stats row (/api/stats).
  import Icon from "./Icon.svelte";
  import AsrOptions from "./AsrOptions.svelte";
  import { api } from "../lib/api.js";
  import { app, t, toast, noteAsrModels, asrModelFor, projectAsrLang } from "../lib/state.svelte.js";

  let { s, save } = $props();

  let asr = $state(null);          // {models, download}
  let llm = $state(null);          // /api/local-llm
  let stats = $state(null);
  let period = $state("7d");
  let keyDraft = $state("");
  let showKey = $state(false);
  let hfDraft = $state("");
  let showHf = $state(false);
  let asrTimer = null, llmTimer = null;
  const busy = d => ["downloading", "verifying"].includes(d?.status);

  async function loadAsr() {
    try { asr = await api("/api/asr/models"); } catch (err) { toast(err.message, { kind: "danger" }); return; }
    noteAsrModels(asr);
    clearTimeout(asrTimer);
    if (busy(asr.download)) asrTimer = setTimeout(loadAsr, 1000);
  }
  async function loadLlm() {
    try { llm = await api("/api/local-llm"); } catch (err) { toast(err.message, { kind: "danger" }); return; }
    clearTimeout(llmTimer);
    if (busy(llm.download)) llmTimer = setTimeout(loadLlm, 1000);
  }
  async function loadStats() {
    try { stats = await api(`/api/stats?period=${period}`); } catch (_) { stats = null; }
  }
  $effect(() => { loadAsr(); loadLlm(); return () => { clearTimeout(asrTimer); clearTimeout(llmTimer); }; });
  $effect(() => { period; loadStats(); });

  // A finished or failed download is reported once.
  let asrLast = null, llmLast = null;
  $effect(() => {
    const d = asr?.download;
    if (!d || d.status === asrLast) return;
    if (asrLast && d.status === "done") toast(t("asr.downloaded", { name: asr.models.find(m => m.id === d.model)?.label || d.model }));
    if (asrLast && d.status === "error") toast(d.error, { kind: "danger" });
    asrLast = d.status;
  });
  $effect(() => {
    const d = llm?.download;
    if (!d || d.status === llmLast) return;
    if (llmLast && d.status === "done") toast(t("llm.downloaded"));
    if (llmLast && d.status === "error") toast(d.error, { kind: "danger" });
    llmLast = d.status;
  });

  // ── speech ──
  const asrDl = $derived(busy(asr?.download) ? asr.download : null);
  // Two models can be installed; the one the current project's language uses is the active one.
  const activeAsr = $derived(asrModelFor(projectAsrLang()));
  async function asrDownload(id) {
    try { asr = await api(`/api/asr/models/${id}/download`, { method: "POST" }); asrLast = asr.download?.status; loadAsr(); }
    catch (err) { toast(err.message, { kind: "danger" }); }
  }
  async function asrCancel() { asr = await api("/api/asr/download/cancel", { method: "POST" }); setTimeout(loadAsr, 300); }
  async function asrRemove(m) {
    if (!confirm(t("asr.delete_confirm", { name: m.label }))) return;
    try { asr = await api(`/api/asr/models/${m.id}`, { method: "DELETE" }); noteAsrModels(asr); }
    catch (err) { toast(err.message, { kind: "danger" }); }
  }

  // ── language models ──
  const llmDl = $derived(busy(llm?.download) ? llm.download : null);
  const activeLocal = $derived(llm ? (llm.models.find(m => m.installed && m.id === s.local_model) || llm.models.find(m => m.installed)) : null);
  async function llmDownload(id) {
    try { llm = await api("/api/local-llm/download", { method: "POST", body: { model: id } }); llmLast = llm.download.status; loadLlm(); }
    catch (err) { toast(err.message, { kind: "danger" }); }
  }
  async function llmCancel() { await api("/api/local-llm/cancel", { method: "POST" }); setTimeout(loadLlm, 300); }
  async function llmRemove(m) {
    if (!confirm(t("llm.delete_confirm", { name: m.label }))) return;
    try { llm = await api(`/api/local-llm/models/${m.id}`, { method: "DELETE" }); } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  async function saveKey() { if (!keyDraft.trim()) return; await save({ anthropic_api_key: keyDraft.trim() }); keyDraft = ""; }
  async function saveHf() { if (!hfDraft.trim()) return; await save({ hf_token: hfDraft.trim() }); hfDraft = ""; }

  const gb = n => (n / 1024 ** 3).toLocaleString(app.lang, { maximumFractionDigits: 1 });
  const ramGb = $derived(llm?.machine?.ram ? llm.machine.ram / 1024 ** 3 : 0);
  const mb = n => (n / 1048576 >= 1000 ? gb(n) + " " + t("llm.gb") : Math.round(n / 1048576).toLocaleString(app.lang) + " " + t("asr.mb"));
  const machineLine = $derived.by(() => {
    const m = llm?.machine;
    if (!m?.ram) return "";
    const ram = Math.round(m.ram / 1024 ** 3);
    if (m.chip) return t("set.m.machine_chip", { ram, chip: m.chip });
    return t(m.os === "darwin" ? "set.m.machine_mac" : "set.m.machine", { ram });
  });

  // ── stats ──
  const compact = n => new Intl.NumberFormat(app.lang, { notation: "compact", maximumFractionDigits: 1 }).format(n || 0);
  const minutes = sec => Math.round((sec || 0) / 60);
  const tiles = $derived(stats ? [
    ["tokens_local", compact(stats.tokens_local), t("set.st.tokens_local")],
    ["meetings", compact(stats.meetings), t("set.st.meetings", { n: stats.meetings })],
    ["asr", compact(minutes(stats.seconds_transcribed)), t("set.st.asr_min", { n: minutes(stats.seconds_transcribed) })],
    ["cloud", compact(stats.cloud_calls), t("set.st.cloud", { n: stats.cloud_calls, tokens: compact(stats.tokens_cloud) })],
  ] : []);
</script>

<!-- the Hugging Face token sits under the speaker-separation switch it serves (one place for the feature) -->
{#snippet hfFields()}
  <div class="hf" id="set-hf">
    <div class="fieldset">
      <label class="lab" for="hf">{t("set.hf_token")}</label>
      <div class="input-row">
        <label class="search grow"><Icon name="lock" size={14} />
          <input id="hf" type={showHf ? "text" : "password"} bind:value={hfDraft} autocomplete="off"
                 placeholder={s.hf_token_set ? t("set.key_saved_placeholder") : "hf_…"} /></label>
        <button class="btn" onclick={() => (showHf = !showHf)}>{showHf ? t("set.hide") : t("set.show")}</button>
        <button class="btn" class:primary={!!hfDraft.trim()} onclick={saveHf} disabled={!hfDraft.trim()}>{t("set.save")}</button>
      </div>
      <span class="status" class:ok={s.hf_token_set} class:warn={!s.hf_token_set}>{s.hf_token_set ? t("set.hf_set") : t("set.hf_unset")}</span>
    </div>
    <div class="hint hf-note">
      {t("set.hf_note")}
      <ul>
        <li><a class="ext" href="https://huggingface.co/settings/tokens" target="_blank" rel="noopener">huggingface.co/settings/tokens</a></li>
        <li><a class="ext" href="https://huggingface.co/pyannote/segmentation-3.0" target="_blank" rel="noopener">pyannote/segmentation-3.0</a></li>
        <li><a class="ext" href="https://huggingface.co/pyannote/speaker-diarization-3.1" target="_blank" rel="noopener">pyannote/speaker-diarization-3.1</a></li>
        <li><a class="ext" href="https://huggingface.co/pyannote/speaker-diarization-community-1" target="_blank" rel="noopener">pyannote/speaker-diarization-community-1</a></li>
      </ul>
      {t("set.m.hf_after")}
    </div>
  </div>
{/snippet}

{#snippet dlLine(d, fmt)}
  <span class="dl"><span class="bar"><i style:width={Math.round(100 * d.done / Math.max(d.total, 1)) + "%"}></i></span>
    <span class="mono">{d.status === "verifying" ? t("llm.verifying") : t("set.m.downloading", { p: Math.round(100 * d.done / Math.max(d.total, 1)), done: fmt(d.done), total: fmt(d.total) })}</span></span>
{/snippet}

{#if machineLine}<p class="t2 msub">{machineLine}</p>{/if}
<div class="card mcard prov">
  <h2>{t("set.provider")}</h2>
  <div class="seg provider" role="group" aria-label={t("set.provider")}>
    {#each ["local", "claude"] as p (p)}
      <button aria-pressed={s.llm_provider === p} onclick={() => save({ llm_provider: p })}>{t("set.provider." + p + "_d")}</button>
    {/each}
  </div>
</div>

{#if s.llm_provider === "claude"}
  <div class="banner warn cloud-note"><Icon name="cloud" size={16} /><span>{t("set.provider_hint.claude")}</span></div>
  <div class="two">
    <div class="card mcard" id="set-claude">
      <h2>Claude</h2>
      <div class="fieldset">
        <label class="lab" for="akey">{t("set.anthropic_key")}</label>
        <div class="input-row">
          <label class="search grow"><Icon name="lock" size={14} />
            <input id="akey" type={showKey ? "text" : "password"} bind:value={keyDraft} autocomplete="off"
                   placeholder={s.anthropic_key_set ? t("set.key_saved_placeholder") : "sk-ant-…"} /></label>
          <button class="btn" onclick={() => (showKey = !showKey)}>{showKey ? t("set.hide") : t("set.show")}</button>
          <button class="btn" class:primary={!!keyDraft.trim()} onclick={saveKey} disabled={!keyDraft.trim()}>{t("set.save")}</button>
        </div>
        <span class="status" class:ok={s.anthropic_key_set} class:danger={!s.anthropic_key_set}>{s.anthropic_key_set ? t("set.m.key_local") : t("set.key_unset")}</span>
      </div>
      <div class="fieldset" role="radiogroup" aria-label={t("set.claude_model")}>
        <span class="lab">{t("set.claude_model")}</span>
        {#each s.claude_models as m (m.id)}
          {@const label = t("model." + m.id) === "model." + m.id ? m.label : t("model." + m.id)}
          {@const parts = /^(.*?)\s*\((.*)\)\s*$/.exec(label) || [label, label, ""]}
          <label class="opt" class:on={s.claude_model === m.id}>
            <input type="radio" name="cmodel" checked={s.claude_model === m.id} onchange={() => save({ claude_model: m.id })} />
            <span><b>{parts[1]}</b>{#if parts[2]}<small>{parts[2]}</small>{/if}</span>
          </label>
        {/each}
      </div>
      <p class="hint">{t("set.claude_note")}</p>
    </div>
  </div>
{/if}

<section class="msec" id="set-asr">
  <div><h2>{t("onb.m.asr")}</h2><p class="t2 d">{t("set.m.asr_d")}</p></div>
  {#if asr}
    <div class="grid g280">
      {#each asr.models as m (m.id)}
        <div class="card mod asr-card" class:on={m.installed} data-model={m.id}>
          <div class="mtop"><b>{m.label}</b>
            {#if asrDl && asrDl.model === m.id}<button class="btn sm" onclick={asrCancel}>{t("at.cancel")}</button>
            {:else if m.installed}<span class="badge act" class:dim={m.id !== activeAsr}>{t(m.id === activeAsr ? "set.m.active" : "set.m.installed")}</span>
            {:else}<button class="btn sm" disabled={!!asrDl} onclick={() => asrDownload(m.id)}>{t("asr.install")}</button>{/if}
          </div>
          <span class="t2 small">{t("asr.m." + m.id)}</span>
          {#if asrDl && asrDl.model === m.id}{@render dlLine(asrDl, mb)}
          {:else}<span class="sz-row"><span class="mono t2 sz">{mb(m.size)}</span>
            {#if m.installed && asr.models.filter(x => x.installed).length > 1}<button class="btn sm ghost danger flush-r" onclick={() => asrRemove(m)}><Icon name="trash" size={14} /> {t("llm.remove")}</button>{/if}</span>{/if}
        </div>
      {/each}
    </div>
    <p class="hint">{t("asr.note")}</p>
  {/if}
  <div class="card mcard"><AsrOptions />{@render hfFields()}</div>
</section>

<section class="msec" id="set-llm">
  <div><h2>{t("onb.m.llm")}</h2><p class="t2 d">{t("set.m.llm_d")}</p></div>
  {#if llm}
    {#if !llm.supported}<p class="note warn">{t("llm.unsupported")}</p>{/if}
    {#if llm.supported}
      <div class="grid g240">
        {#each llm.models as m (m.id)}
          {@const on = s.llm_provider === "local" && activeLocal?.id === m.id}
          <!-- the memory bar: how much of this Mac the model takes; one that needs more than there is ends in red -->
          {@const share = ramGb ? m.min_ram_gb / ramGb : 0}
          {@const fill = share ? Math.max(1, Math.min(8, Math.round(8 * share))) : 0}
          {@const notes = [m.speed ? t("set.m.speed." + m.speed) : "", !m.fits ? t("set.m.no_ram") : ""].filter(Boolean).join(" · ")}
          <div class="card mod llm-card" class:on class:dim={!m.fits} data-model={m.id}>
            <div class="mtop"><b class="trunc" title={m.label}>{m.label}</b>{#if on}<span class="badge act">{t("set.m.active")}</span>{/if}</div>
            <span class="t2 small">{#if m.recommended}<span class="rec-tag">{t("set.m.recommended")}</span>{#if notes}{" · "}{/if}{/if}{notes}</span>
            {#if llmDl && llmDl.model === m.id}{@render dlLine(llmDl, n => gb(n) + " " + t("llm.gb"))}
            {:else if fill}<span class="ram" aria-hidden="true">{#each Array(8) as _, i (i)}<i class:f={i < fill} class:over={share > 1 && i === 7}></i>{/each}</span>
            {:else}<span></span>{/if}
            <span class="mono t2 sz">{share > 1 ? t("set.m.ram_x", { x: (Math.round(share * 10) / 10).toLocaleString(app.lang) }) : t("set.m.needs", { n: m.min_ram_gb })} · {gb(m.size)} {t("llm.gb")}</span>
            <div class="mact">
              {#if llmDl && llmDl.model === m.id}<button class="btn sm" onclick={llmCancel}>{t("at.cancel")}</button>
              {:else if m.installed && !on}<button class="btn sm" onclick={() => save({ llm_provider: "local", local_model: m.id })}>{t("set.m.use")}</button>
                <button class="btn sm ghost danger" onclick={() => llmRemove(m)}><Icon name="trash" size={14} /> {t("llm.remove")}</button>
              {:else if !m.installed}<button class="btn sm" disabled={!!llmDl || !m.fits} onclick={() => llmDownload(m.id)}><Icon name="download" size={14} /> {t("llm.download", { size: gb(m.size) })}</button>{/if}
            </div>
          </div>
        {/each}
      </div>
      {#if llm.download?.status === "error"}<p class="note danger">{llm.download.error}</p>{/if}
      <p class="hint">{t("llm.note", { free: gb(llm.disk_free) })} {t("llm.quality_note")}</p>
    {/if}
  {/if}
</section>


<div class="card mcard stats-card" id="set-stats">
  <div class="stats-head">
    <div><h2>{t("set.m.stats")}</h2>
      {#if stats}<p class="t2 d stats-line">{t("set.st.line." + period, { tokens: compact(stats.tokens_local), meetings: stats.meetings, cloud: stats.cloud_calls })}</p>{/if}</div>
    <div class="seg period" role="group" aria-label={t("set.st.period")}>
      {#each ["7d", "30d", "all"] as p (p)}
        <button aria-pressed={period === p} onclick={() => (period = p)}>{t("set.st.p." + p)}</button>
      {/each}
    </div>
  </div>
  <div class="tiles">
    {#each tiles as [k, value, label] (k)}
      <div class="tile" data-stat={k}><b class="px num">{value}</b><small>{label}</small></div>
    {/each}
  </div>
</div>

<style>
  .msub { margin-top: -8px; }                                    /* under the page's h1 */
  .prov .seg { align-self: flex-start; }
  .cloud-note { align-items: flex-start; color: #FBD56B; font-size: 14px; padding: 12px 16px; }
  .cloud-note :global(svg) { flex: none; margin-top: 3px; }
  .two { display: flex; flex-wrap: wrap; gap: 20px; align-items: flex-start; }
  .two > :global(.card) { flex: 1 1 340px; }
  .mcard { padding: 20px; display: flex; flex-direction: column; gap: 16px; min-width: 0; }
  .mcard h2, .msec h2 { font-size: 16px; font-weight: 600; }
  .d { font-size: 13px; margin-top: 4px; }
  .fieldset { display: flex; flex-direction: column; gap: 8px; }
  .lab { font-weight: 500; }
  .input-row .search { height: 40px; }
  .status { font-size: 13px; color: var(--text-2); }
  .status.ok { color: var(--text-2); }
  .opt { display: flex; gap: 12px; align-items: flex-start; padding: 12px 16px; border-radius: var(--r-m); border: 1px solid var(--field-line); cursor: pointer;
    transition: border-color var(--d-base), background var(--d-base); }
  .opt.on { border-color: var(--field-focus); background: var(--selected); }
  .opt input { margin-top: 3px; }
  .opt b { display: block; font-weight: 500; }
  .opt small { display: block; font-size: 13px; color: var(--text-2); }
  .msec { display: flex; flex-direction: column; gap: 12px; }
  .grid { display: grid; gap: 12px; }
  .g280 { grid-template-columns: repeat(auto-fit, minmax(min(280px, 100%), 1fr)); }
  .g240 { grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); }
  .mod { padding: 16px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .mod.on { border-color: var(--field-focus); }
  .mod.dim:not(.on) { opacity: .65; }
  .mtop { display: flex; justify-content: space-between; align-items: center; gap: 8px; min-height: 32px; }
  .mtop b { font-weight: 600; font-size: 16px; }
  .badge.act { color: var(--text); background: none; box-shadow: inset 0 0 0 1px var(--outline-3); }
  .small { font-size: 13px; }
  .rec-tag { color: var(--ok); }
  .sz { font-size: 12px; }
  .ram { display: flex; gap: 3px; }
  .ram i { flex: 1; height: 6px; border-radius: 2px; background: var(--field-line); }
  .ram i.f { background: var(--text); }
  .ram i.over { background: var(--danger); }
  /* the language-model cards share their rows (title, line, bar, size, button), so neighbours line up */
  .g240 { row-gap: 0; }
  .llm-card { display: grid; grid-row: span 5; grid-template-rows: subgrid; row-gap: 10px; margin-bottom: 12px; }
  .llm-card .mtop b { min-width: 0; }
  .mact { display: flex; gap: 8px; align-items: flex-end; }
  .mact:empty { display: none; }
  .dl { display: flex; flex-direction: column; gap: 8px; }
  .dl .mono { font-size: 12px; color: var(--text); }
  .hf-note ul { margin: 4px 0; padding-left: 20px; }
  .hf { display: flex; flex-direction: column; gap: 12px; padding-top: 16px; border-top: 1px solid var(--outline-2); }
  .badge.act.dim { color: var(--text-2); }
  .sz-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-height: 32px; }
  .flush-r { margin-right: -12px; }
  .stats-head { display: flex; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
  .stats-head > div:first-child { flex: 1; min-width: 220px; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 12px; }
  .tile { border-radius: var(--r-m); padding: 12px 14px; display: grid; gap: 6px; border: 1px solid var(--field-line);
    background-color: #050506; background-image: radial-gradient(rgba(237,237,234,.06) 1px, transparent 1.5px); background-size: 5px 5px; }
  .tile b { font-size: 26px; line-height: 1; }
  .tile small { color: var(--text-2); font-size: 12px; }
</style>
