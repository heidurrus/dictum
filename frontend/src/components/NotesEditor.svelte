<script>
  // Meeting notes (spec 5.0 C3, prototype-v5 .notes-editor / .fmt): raw Markdown in a textarea, saved by itself
  // a second after the last keystroke. The format bar inserts Markdown at the caret; the preview renders it.
  import { onDestroy, tick, untrack } from "svelte";
  import { api } from "../lib/api.js";
  import { renderMarkdown } from "../lib/format.js";
  import { app, t } from "../lib/state.svelte.js";
  import { comboLabel } from "../lib/hotkeys.js";

  let { sourceId, value = "", onsaved = () => {}, head = true } = $props();

  let text = $state("");
  let ta = $state(null);
  let preview = $state(false);
  let status = $state("idle");             // idle | saving | saved | error
  let savedAt = $state(null);
  let error = $state("");
  let timer = null;
  let dirty = false;

  // A line added on the server (the question card, later a whisper) arrives through `value`: take it unless
  // there is unsaved typing, which the next save sends anyway.
  $effect(() => { const v = value || ""; untrack(() => { if (!dirty && v !== text) text = v; }); });

  async function save() {
    clearTimeout(timer);
    timer = null;
    const sent = text;
    status = "saving";
    try {
      const r = await api(`/api/sources/${sourceId}/notes`, { method: "PUT", body: { text: sent } });
      savedAt = r.saved_at;
      if (text === sent) { dirty = false; status = "saved"; }
      onsaved(r.text);
    } catch (err) {
      status = "error";
      error = err.message;
    }
  }
  function changed() {
    dirty = true;
    status = "idle";
    clearTimeout(timer);
    timer = setTimeout(save, 1000);
  }
  // Leaving the page or the meeting with a save pending: send it now (keepalive survives a reload).
  function flush() {
    if (!timer) return;
    clearTimeout(timer);
    timer = null;
    fetch(`/api/sources/${sourceId}/notes`, { method: "PUT", keepalive: true, headers: { "Content-Type": "application/json" },
                                              body: JSON.stringify({ text }) }).catch(() => {});
  }
  onDestroy(flush);

  async function select(a, b) {
    await tick();
    ta?.focus();
    ta?.setSelectionRange(a, b);
  }
  function wrap(mark, placeholder) {
    if (!ta) return;
    const a = ta.selectionStart, b = ta.selectionEnd;
    const inner = text.slice(a, b) || placeholder;
    text = text.slice(0, a) + mark + inner + mark + text.slice(b);
    changed();
    select(a + mark.length, a + mark.length + inner.length);
  }
  const LIST = /^(\s*)(?:[-*•]\s\[[ xX]\]\s|[-*•]\s|\d+[.)]\s|#{1,6}\s)/;
  function prefix(p) {
    if (!ta) return;
    const a = ta.selectionStart, b = ta.selectionEnd;
    const start = text.lastIndexOf("\n", a - 1) + 1;
    let end = text.indexOf("\n", b);
    if (end < 0) end = text.length;
    const lines = text.slice(start, end).split("\n");
    const all = lines.every(l => l.startsWith(p));
    const out = lines.map((l, i) => {
      if (all) return l.slice(p.length);                               // pressing it again takes it off
      const bare = l.replace(LIST, "$1");
      return (p === "1. " ? `${i + 1}. ` : p) + bare;
    }).join("\n");
    text = text.slice(0, start) + out + text.slice(end);
    changed();
    select(start + out.length, start + out.length);
  }
  const TOOLS = [
    { label: "B", tip: "nt.b", key: "cmd+b", run: () => wrap("**", t("nt.bold_ph")), cls: "b" },
    { label: "I", tip: "nt.i", key: "cmd+i", run: () => wrap("*", t("nt.italic_ph")), cls: "i" },
    { label: "H", tip: "nt.h", run: () => prefix("## ") },
    { label: "•", tip: "nt.ul", run: () => prefix("- ") },
    { label: "1.", tip: "nt.ol", run: () => prefix("1. ") },
    { label: "☐", tip: "nt.todo", run: () => prefix("- [ ] ") },
  ];
  function onKey(e) {
    if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return;
    const k = e.key.toLowerCase();
    if (k === "b" || k === "и") { e.preventDefault(); TOOLS[0].run(); }
    else if (k === "i" || k === "ш") { e.preventDefault(); TOOLS[1].run(); }
  }
  const clock = s => new Date(s * 1000).toLocaleTimeString(app.lang === "en" ? "en-GB" : "ru-RU", { hour: "2-digit", minute: "2-digit" });
</script>

<svelte:window onpagehide={flush} />

<div class="col-head" class:bare={!head}>
  {#if head}<h2>{t("meet.tab.notes")}</h2>{/if}
  <span class="grow"></span>
  <span class="notes-state" class:err={status === "error"} title={status === "error" ? error : undefined}>
    {#if status === "saving"}{t("nt.saving")}
    {:else if status === "error"}{t("nt.save_failed")}
    {:else if status === "saved" && savedAt}{t("nt.saved_at", { time: clock(savedAt) })}
    {:else}{t("nt.auto")}{/if}</span>
  <button class="btn sm ghost" aria-pressed={preview} onclick={() => (preview = !preview)}>{preview ? t("nt.edit") : t("nt.preview")}</button>
</div>
{#if preview}
  <div class="notes-preview scroll">
    {#if text.trim()}<div class="md">{@html renderMarkdown(text)}</div>
    {:else}<p class="t3">{t("nt.empty")}</p>{/if}
  </div>
{:else}
  <div class="fmt" role="toolbar" aria-label={t("nt.format")}>
    {#each TOOLS as tool (tool.label)}
      <button class={tool.cls} title={t(tool.tip, { key: tool.key ? comboLabel(tool.key) : "" })} aria-label={t(tool.tip, { key: tool.key ? comboLabel(tool.key) : "" })} onmousedown={e => e.preventDefault()} onclick={tool.run}>{tool.label}</button>
    {/each}
  </div>
  <textarea class="notes-editor" bind:this={ta} bind:value={text} oninput={changed} onkeydown={onKey} onblur={() => timer && save()}
            placeholder={t("nt.ph")} aria-label={t("meet.tab.notes")} spellcheck="true"></textarea>
{/if}

<style>
  .col-head { display: flex; align-items: center; gap: 12px; padding: 12px 20px; flex: none; min-width: 0; }
  .col-head.bare { padding: 0; }
  .col-head h2 { font-size: 16px; font-weight: 600; }
  .notes-state { font: 400 11px/1.2 var(--mono); letter-spacing: .06em; text-transform: uppercase; color: var(--text-3);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .notes-state.err { color: var(--danger); }
  .fmt { display: flex; gap: 2px; padding: 4px 16px; border-bottom: 1px solid var(--outline-2); flex: none; }
  .col-head.bare + .fmt { padding: 8px 0 4px; }
  .fmt button { width: 30px; height: 30px; border: 0; border-radius: var(--r-s); background: none; color: var(--text-2); font: 600 13px/1 var(--font); cursor: pointer; }
  .fmt button:hover { background: var(--surface-3); color: var(--text); }
  .fmt button.i { font-style: italic; }
  .notes-editor { flex: 1; min-height: 180px; width: 100%; border: 0; background: none; resize: none; outline: none;
    padding: 12px 20px; font: 400 15px/1.7 var(--font); color: var(--text); box-shadow: none; }
  .col-head.bare ~ .notes-editor { padding: 12px 0; }
  .notes-editor:focus-visible { outline: none; }
  .notes-preview { flex: 1; min-height: 180px; padding: 12px 20px; }
  .col-head.bare ~ .notes-preview { padding: 12px 0; }
</style>
