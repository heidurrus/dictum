<script>
  // A stack of at most two toasts, bottom centre of the content area; it sits
  // above the bulk bar when one is visible (body.has-bulk).
  import { app, dismissToast } from "../lib/state.svelte.js";
  const undoKey = typeof navigator !== "undefined" && /Mac/.test(navigator.platform) ? "⌘Z" : "Ctrl+Z";

  function act(item) {
    dismissToast(item.id);
    item.onAction && item.onAction();
  }
</script>

<div class="toasts">
  {#each app.toasts as item (item.id)}
    <div class="toast {item.kind}" role="status">
      <span>{item.message}</span>
      {#if item.action}
        <button class="btn btn-sm" onclick={() => act(item)}>{item.action}{#if item.kind !== "danger"}<span class="mono k">{undoKey}</span>{/if}</button>
      {/if}
    </div>
  {/each}
</div>

<style>
  .k { font-size: 12px; opacity: .65; margin-left: 4px; }
</style>
