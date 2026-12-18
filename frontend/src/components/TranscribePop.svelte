<script>
  // "Расшифровать" with its options (6.1): the meeting's language where Multilingual v2 is installed, telling speakers
  // apart (needs a Hugging Face token), then the button that starts it.
  import Icon from "./Icon.svelte";
  import { app, t, go, asrLangs, projectAsrLang, saveOptions } from "../lib/state.svelte.js";

  let { onstart, cls = "btn primary", align = "right" } = $props();
  let open = $state(false);
  let root = $state(null);
  let lang = $state(projectAsrLang());
  const hf = $derived(!!app.health?.hf_token);
  const multi = $derived(asrLangs().length > 1);
  function start() { open = false; onstart?.(lang, hf && app.options.diarize); }
  function onDoc(e) { if (open && root && !root.contains(e.target)) open = false; }
  function onKey(e) { if (open && e.key === "Escape") { e.stopPropagation(); open = false; } }
</script>

<svelte:document onmousedown={onDoc} />

<span class="tp" bind:this={root} onkeydown={onKey} role="presentation">
  <button class={cls} onclick={() => (open = !open)} aria-haspopup="dialog" aria-expanded={open}>
    {t("meet.transcribe")}<Icon name="chevd" size={14} /></button>
  {#if open}
    <div class="menu pop" class:right={align === "right"} role="dialog" aria-label={t("meet.transcribe")}>
      {#if multi}
        <div>
          <p class="cap">{t("meet.lang")}</p>
          <div class="langs">
            {#each asrLangs() as l (l)}
              <label class="lang" class:on={lang === l}>
                <input type="radio" name="tp-lang" value={l} bind:group={lang} />
                <span><b>{t("mlang." + l)}</b><small>{t("mlang." + l + "_hint")}</small></span>
              </label>
            {/each}
          </div>
        </div>
      {/if}
      <div class="dz">
        <label class="sw" class:off={!hf}>
          <span><b>{t("opt.diarize")}</b><small>{t("opt.diarize_d")}</small></span>
          <input type="checkbox" class="switch" disabled={!hf} checked={hf && app.options.diarize}
                 onchange={e => { app.options.diarize = e.currentTarget.checked; saveOptions(); }} aria-label={t("opt.diarize")} />
        </label>
        {#if !hf}
          <p class="banner warn hfn"><Icon name="warn" size={14} /><span>{t("meet.hf_needed")}
            <button class="lnk" onclick={() => { open = false; go("/settings/models"); }}>{t("meet.hf_link")}</button></span></p>
        {/if}
      </div>
      <button class="btn primary go" onclick={start}><Icon name="wave" size={16} /> {t("meet.transcribe")}</button>
    </div>
  {/if}
</span>

<style>
  .tp { position: relative; display: inline-flex; }
  .pop { top: calc(100% + 8px); width: 380px; max-width: calc(100vw - 32px); max-height: none; padding: 16px; display: flex; flex-direction: column; gap: 16px; }
  .pop .cap { margin-bottom: 8px; }
  .langs { display: flex; flex-direction: column; gap: 8px; }
  .lang { display: flex; gap: 12px; align-items: flex-start; padding: 12px; border-radius: var(--r-m); border: 1px solid var(--field-line); cursor: pointer;
    transition: border-color var(--d-base), background var(--d-base); }
  .lang.on { border-color: var(--field-focus); background: var(--selected); }
  .lang input { margin-top: 3px; }
  .lang b, .sw b { display: block; font-weight: 500; }
  .lang small, .sw small { display: block; font-size: 13px; color: var(--text-2); }
  .dz { display: flex; flex-direction: column; gap: 8px; }
  .sw { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; cursor: pointer; }
  .sw.off { cursor: not-allowed; }
  .sw.off b { color: var(--text-3); }
  .sw.off small { color: #6E6E76; }
  .hfn { min-height: 0; padding: 8px 12px; font-size: 13px; line-height: 1.5; color: #FBD56B; border-radius: var(--r-m); align-items: flex-start; }
  .lnk { border: 0; background: none; padding: 0; color: inherit; font: inherit; text-decoration: underline; text-underline-offset: 2px; cursor: pointer; }
  .go { justify-content: center; }
</style>
