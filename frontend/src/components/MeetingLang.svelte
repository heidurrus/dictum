<script>
  // The meeting's language: shown only where Multilingual v2 is installed (6.0). The default model understands Russian
  // and English, so without the second one there is nothing to choose. A pick is remembered for the project.
  import Icon from "./Icon.svelte";
  import { t, asrLangs, projectAsrLang, setProjectAsrLang } from "../lib/state.svelte.js";

  let { onsettings = null } = $props();
  const uid = $props.id();
  const lang = $derived(projectAsrLang());
</script>

{#if asrLangs().length > 1}
  <div class="ml" data-lang={lang}>
    <div class="ml-head">
      <Icon name="transcript" size={16} />
      <span class="grow" id="{uid}-label">{t("mlang.title")}</span>
      {#if onsettings}<button class="linkish" onclick={onsettings}>{t("mlang.models")}</button>{/if}
    </div>
    <div class="seg ml-seg" role="group" aria-labelledby="{uid}-label">
      {#each asrLangs() as l (l)}
        <button aria-pressed={lang === l} data-lang={l} onclick={() => setProjectAsrLang(l)}>{t("mlang." + l)}</button>
      {/each}
    </div>
    <p class="hint">{t("mlang." + lang + "_hint")}</p>
  </div>
{/if}

<style>
  .ml { display: grid; gap: var(--s-3); font-size: var(--size-foot); color: var(--text); }
  .ml-head { display: flex; align-items: center; gap: var(--s-4); min-height: var(--h-ctl-sm); }
  .ml-head :global(svg) { color: var(--text-3); flex: none; }
  .ml-head .grow { min-width: 0; }
  .ml-seg { display: flex; width: 100%; }
  .ml-seg button { flex: 1; }
  .ml .hint { margin: 0; }
  .linkish { border: 0; background: none; padding: 0; color: var(--primary); font: inherit; cursor: pointer; white-space: nowrap; margin-left: auto; }
  .linkish:hover { text-decoration: underline; }
  .linkish:focus-visible { box-shadow: var(--ring); border-radius: var(--r-s); }
</style>
