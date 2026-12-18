<script>
  // Top bar (6.1): search and commands (⌘K) on the left; what the machine is doing and help on the right.
  import Icon from "./Icon.svelte";
  import StatusChip from "./StatusChip.svelte";
  import { DEFAULT_HOTKEYS, comboLabel } from "../lib/hotkeys.js";
  import { reopenOnboarding, startTutorial } from "../lib/onboarding.svelte.js";
  import { app, t } from "../lib/state.svelte.js";

  let helpOpen = $state(false);
  let helpWrap = $state(null);
  function helpPick(fn) { helpOpen = false; fn(); }
  function onDoc(e) { if (helpOpen && helpWrap && !helpWrap.contains(e.target)) helpOpen = false; }
  function onKey(e) { if (e.key === "Escape" && helpOpen) helpOpen = false; }
  const hk = $derived({ ...DEFAULT_HOTKEYS, ...(app.settings?.hotkeys || {}) });
</script>

<svelte:window onkeydown={onKey} />
<svelte:document onmousedown={onDoc} />

<header class="topbar">
  <button class="btn find" onclick={() => (app.palette = true)} aria-keyshortcuts="Meta+K">
    <span class="l"><Icon name="search" size={16} />{t("shell.search")}</span><span class="kbd">{comboLabel(hk.palette)}</span></button>
  <span class="grow"></span>
  <StatusChip />
  <div class="help-wrap" bind:this={helpWrap}>
    <button class="btn ghost icon" onclick={() => (helpOpen = !helpOpen)} aria-label={t("shell.help")} aria-haspopup="menu" aria-expanded={helpOpen}
            title={t("shell.help")}><Icon name="help" size={18} /></button>
    {#if helpOpen}
      <div class="menu right help-menu" role="menu">
        <button class="menu-item" role="menuitem" onclick={() => helpPick(() => (app.palette = true))}>
          <span class="grow">{t("help.commands")}</span><span class="t3 mono">{comboLabel(hk.palette)}</span></button>
        <button class="menu-item" role="menuitem" onclick={() => helpPick(startTutorial)}><span class="grow">{t("help.tips")}</span></button>
        <button class="menu-item" role="menuitem" onclick={() => helpPick(reopenOnboarding)}><span class="grow">{t("help.onboarding")}</span></button>
      </div>
    {/if}
  </div>
</header>

<style>
  .topbar { display: flex; align-items: center; gap: 12px; min-height: 64px; padding: 12px var(--gutter); border-bottom: 1px solid var(--outline-2);
    flex: none; min-width: 0; position: relative; z-index: 20; }
  .find { flex: 1; min-width: 200px; max-width: 520px; height: var(--h-ctl); justify-content: space-between; color: var(--text-3); font-weight: 400; }
  .find:hover:not(:disabled) { color: var(--text-2); }
  .find .l { display: flex; align-items: center; gap: 8px; }
  .help-wrap { position: relative; }
  .help-menu { top: calc(100% + 6px); }
  @media (max-width: 760px) { .help-wrap { display: none; } .find { min-width: 0; } }
</style>
