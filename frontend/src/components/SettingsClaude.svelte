<script>
  // Settings → Claude (6.0): connect Claude Desktop to Dictum's local MCP server (core/mcp_server.py), what it can read,
  // when it last did, and how to add Dictum to any other AI app.
  import Icon from "./Icon.svelte";
  import { api } from "../lib/api.js";
  import { app, t, toast, currentProject } from "../lib/state.svelte.js";

  let m = $state(null);             // GET /api/mcp
  let busy = $state(false);
  let error = $state("");
  let changed = $state("");         // "on" | "off": Claude has to be restarted to see it
  let copied = $state("");

  async function load() {
    try { m = await api("/api/mcp"); } catch (err) { error = err.message; }
  }
  // "Last request" moves while this page is open: that is how one sees that the connection works.
  $effect(() => {
    app.projects;
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  });

  const said = code => (t("mcp.err." + code) !== "mcp.err." + code ? t("mcp.err." + code) : "");
  async function set(on) {
    busy = true;
    error = "";
    try {
      await api(`/api/mcp/${on ? "connect" : "disconnect"}`, { method: "POST" });
      changed = on ? "on" : "off";
      await load();
    } catch (err) { error = said(err.body?.code) || err.message; }
    finally { busy = false; }
  }
  async function copy(what, text) {
    try { await navigator.clipboard.writeText(text); } catch (err) { toast(err.message, { kind: "danger" }); return; }
    copied = what;
    setTimeout(() => (copied = ""), 1500);
  }
  const TOOLS = ["search", "meetings", "notes", "whispers"];
  const when = iso => new Date(iso).toLocaleString(app.lang === "en" ? "en-GB" : "ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
</script>

<div class="setcard card-m mcp-card">
  <h3>{t("mcp.head")}</h3><p class="d">{t("mcp.d")}</p>
  {#if m}
    <div class="row first">
      <span class="l"><b>Claude Desktop</b>
        <small>{!m.claude ? t("mcp.st.none") : m.stale ? t("mcp.st.stale") : m.connected ? t("mcp.st.on") : t("mcp.st.off")}</small></span>
      {#if m.connected}
        <span class="tag ok">{t("mcp.connected")}</span>
        <button class="btn sm ghost" onclick={() => set(false)} disabled={busy}>{t("mcp.disconnect")}</button>
      {:else if m.claude}
        <button class="btn primary connect" onclick={() => set(true)} disabled={busy}>
          {#if busy}<span class="spinner"></span>{/if}{t(m.stale ? "mcp.reconnect" : "mcp.connect")}</button>
      {/if}
    </div>
    {#if error || m.error}<p class="note danger mcp-error">{error || said(m.error) || m.error}</p>{/if}
    {#if changed}<p class="note warn restart"><Icon name="info" size={14} /> {t("mcp.restart")}</p>{/if}
    {#if m.last_call}
      <div class="row"><span class="l"><b>{t("mcp.last")}</b><small>{m.last_call.client}</small></span>
        <span class="t2 num">{when(m.last_call.at)}</span></div>
    {/if}
  {:else if error}
    <p class="note danger mcp-error">{error}</p>
  {/if}
</div>

<div class="setcard card-m">
  <h3>{t("mcp.can")}</h3><p class="d">{t("mcp.can_d")}</p>
  {#each TOOLS as k, i (k)}
    <div class="row" class:first={i === 0}><span class="l"><b>{t("mcp.tool." + k)}</b><small>{t(`mcp.tool.${k}_d`)}</small></span></div>
  {/each}
  <p class="note with-icon"><Icon name="lock" size={14} /> <span>{t("mcp.privacy")}
    {m?.hidden_projects ? t("mcp.hidden", { n: m.hidden_projects }) : ""}
    {currentProject()?.local_only ? t("mcp.this_hidden") : ""}</span></p>
</div>

{#if m}
  <div class="setcard card-m">
    <h3>{t("mcp.other")}</h3><p class="d">{t("mcp.other_d")}</p>
    {#each [["cli", "Claude Code", m.cli], ["config", t("mcp.config"), m.config]] as [k, name, text], i (k)}
      <div class="row col" class:first={i === 0}>
        <div class="code-head"><b>{name}</b>
          <button class="btn sm ghost" onclick={() => copy(k, text)}><Icon name={copied === k ? "check" : "copy"} size={14} /> {copied === k ? t("tr.copied") : t("mcp.copy")}</button></div>
        <pre class="snippet" data-snippet={k}>{text}</pre>
      </div>
    {/each}
  </div>
{/if}

<style>
  .code-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .code-head b { font-weight: 500; }
  .snippet { margin: 6px 0 0; padding: 12px 14px; border-radius: 12px; background: var(--surface-2); color: var(--text); font: 12px/18px var(--mono);
    white-space: pre-wrap; word-break: break-word; user-select: text; }
  .restart, .with-icon { margin-top: 8px; display: flex; gap: 8px; align-items: flex-start; }
  .restart :global(svg), .with-icon :global(svg) { flex: none; margin-top: 2px; }
</style>
