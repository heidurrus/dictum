<script>
  // "Transcribe": a plain button. Where Multilingual v2 is installed as well, a menu of the two languages (6.0).
  import PopMenu from "./PopMenu.svelte";
  import { t, asrLangs } from "../lib/state.svelte.js";

  let { cls = "btn", text = "", onpick } = $props();
  const langs = $derived(asrLangs());
</script>

{#if langs.length > 1}
  <PopMenu {cls} {text} chevron="chevd" ariaLabel={text} items={langs.map(l => ({ value: l, label: t("mlang." + l) }))} {onpick} />
{:else}
  <button class={cls} onclick={() => onpick?.("ru")}>{text}</button>
{/if}
