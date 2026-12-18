<script>
  // A pop-up button with a menu: one of N (shows the value) or a list of commands.
  import Icon from "./Icon.svelte";

  // items: [{ value, label, hint, icon, danger, sep, disabled }]
  let { label = "", value = undefined, text = "", items = [], onpick, align = "left", cls = "popbtn", icon = "", title = "",
        ariaLabel = "", chevron = "updown", disabled = false, fixed = false } = $props();
  let open = $state(false);
  let root = $state(null);
  let flip = $state(false);              // the menu would leave its pane on the right: hang it from the right edge
  $effect(() => {
    if (!open) { flip = false; return; }
    const m = root?.querySelector(".menu");
    const pane = root?.closest(".pane, .toolbar, .sheet") || document.body;
    if (m && m.getBoundingClientRect().right > pane.getBoundingClientRect().right - 8) flip = true;
  });
  // fixed: the menu floats over the window, for a button inside a scrolling box that would cut it (a table's rows).
  // It opens upward when there is no room below, and closes when anything scrolls.
  let place = $state("");
  function toggle() {
    open = !open;
    if (!open || !fixed) return;
    const r = root.querySelector("button").getBoundingClientRect();
    const up = innerHeight - r.bottom < 260;
    const v = up ? `top: auto; bottom: ${innerHeight - r.top + 4}px` : `top: ${r.bottom + 4}px; bottom: auto`;
    const h = align === "right" ? `left: auto; right: ${Math.max(8, innerWidth - r.right)}px` : `right: auto; left: ${Math.max(8, Math.min(r.left, innerWidth - 248))}px`;
    place = `position: fixed; ${v}; ${h}`;
  }
  $effect(() => {
    if (!open || !fixed) return;
    const close = e => { if (!root?.contains(e.target)) open = false; };
    window.addEventListener("scroll", close, true);
    return () => window.removeEventListener("scroll", close, true);
  });
  const current = $derived(items.find(i => i.value === value));

  function pick(item) {
    open = false;
    if (!item.disabled) onpick?.(item.value, item);
  }
  function onDoc(e) { if (open && root && !root.contains(e.target)) open = false; }
  function onKey(e) {
    if (!open) return;
    if (e.key === "Escape") { e.stopPropagation(); open = false; root?.querySelector("button")?.focus(); return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const list = [...root.querySelectorAll(".menu-item:not(:disabled)")];
      const i = list.indexOf(document.activeElement);
      (list[(i + (e.key === "ArrowDown" ? 1 : -1) + list.length) % list.length] || list[0])?.focus();
    }
  }
</script>

<svelte:document onmousedown={onDoc} />

<span class="pop" bind:this={root} onkeydown={onKey} role="presentation">
  <button class={cls} type="button" aria-haspopup="menu" aria-expanded={open} aria-label={ariaLabel || undefined} {title} {disabled}
          onclick={toggle}>
    {#if icon}<Icon name={icon} size={14} />{/if}
    {#if label}<span class="lab">{label}</span>{/if}
    {#if text || current}<span class="trunc">{text || current.label}</span>{/if}
    {#if chevron}<Icon name={chevron} size={12} />{/if}
  </button>
  {#if open}
    <div class="menu" class:right={align === "right" || flip} role="menu" style={fixed ? place : undefined}>
      {#each items as item, i (i)}
        {#if item.sep}<hr />
        {:else if item.heading}<div class="menu-label">{item.heading}</div>
        {:else}
          <button class="menu-item" class:on={value !== undefined && item.value === value} class:danger-text={item.danger} role="menuitem"
                  disabled={item.disabled} onclick={() => pick(item)}>
            {#if value !== undefined}<span class="tick">{#if item.value === value}<Icon name="check" size={12} />{/if}</span>{/if}
            {#if item.icon}<Icon name={item.icon} size={14} />{/if}
            <span class="grow">{item.label}</span>
            {#if item.hint}<span class="t3 num">{item.hint}</span>{/if}
          </button>
        {/if}
      {/each}
    </div>
  {/if}
</span>

<style>
  .pop { position: relative; display: inline-flex; min-width: 0; }
  .menu { top: calc(100% + 4px); left: 0; }
  .menu.right { left: auto; right: 0; }
  .menu-item:disabled { opacity: .4; cursor: default; }
</style>
