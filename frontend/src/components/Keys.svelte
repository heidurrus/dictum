<script>
  // A shortcut as key caps, one per key (⌥ + Space): the same everywhere it is shown (Шепнуть, Горячие клавиши).
  import { comboParts } from "../lib/hotkeys.js";
  let { combo, size = "md" } = $props();
</script>

<span class="keys {size}">{#each comboParts(combo) as k, i (i)}{#if i}<span class="plus">+</span>{/if}<span class="mono cap-k">{k}</span>{/each}</span>

<style>
  .keys { display: inline-flex; align-items: center; gap: 8px; }
  .plus { color: var(--text-3); font-size: 12px; }
  .cap-k { line-height: 1; border: 1px solid #3A3A3F; border-radius: var(--r-m); background: var(--head-row); box-shadow: 0 2px 0 var(--field-line); }
  .md .cap-k { font-size: 16px; padding: 12px 16px; }
  .sm { gap: 4px; }
  .sm .cap-k { font-size: 12px; padding: 5px 8px; border-radius: var(--r-s); box-shadow: 0 1px 0 var(--field-line); }
</style>
