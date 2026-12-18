<script>
  // Settings → MCP (6.0): Dictum's local MCP server (core/mcp_server.py): a Connect button for the apps whose config we
  // know (core/mcp_connect.py), the command and the config for any other, what the server gives and when it was last asked.
  import Icon from "./Icon.svelte";
  import { api } from "../lib/api.js";
  import { app, t, toast, currentProject } from "../lib/state.svelte.js";

  let m = $state(null);             // GET /api/mcp
  let busy = $state("");            // the app being changed
  let error = $state("");           // the status itself could not be read
  let failed = $state({});          // app id → why its button did not work
  let changed = $state({});         // app id → true: it has to be restarted to see the change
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

  const said = (code, name) => (t("mcp.err." + code) !== "mcp.err." + code ? t("mcp.err." + code, { app: name }) : "");
  async function set(a, on) {
    busy = a.id;
    failed[a.id] = "";
    try {
      await api(`/api/mcp/${a.id}/${on ? "connect" : "disconnect"}`, { method: "POST" });
      changed[a.id] = true;
      await load();
    } catch (err) { failed[a.id] = said(err.body?.code, a.name) || err.message; }
    finally { busy = ""; }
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
    {#each m.apps as a, i (a.id)}
      <div class="row mcp-app" class:first={i === 0} class:off={!a.installed} data-app={a.id}>
        <span class="l"><b>{a.name}</b>
          {#if failed[a.id] || (a.error && a.installed)}<small class="bad">{failed[a.id] || said(a.error, a.name) || a.error}</small>
          {:else if changed[a.id]}<small class="restart">{t("mcp.restart", { app: a.name })}</small>
          {:else if !a.installed}<small>{t("mcp.st.none")}</small>
          {:else if a.stale}<small>{t("mcp.st.stale")}</small>{/if}</span>
        {#if a.connected}
          <span class="tag ok">{t("mcp.connected")}</span>
          <button class="btn sm ghost" onclick={() => set(a, false)} disabled={!!busy}>{t("mcp.disconnect")}</button>
        {:else if a.installed}
          <button class="btn sm tonal connect" onclick={() => set(a, true)} disabled={!!busy}>
            {#if busy === a.id}<span class="spinner"></span>{/if}{t(a.stale ? "mcp.reconnect" : "mcp.connect")}</button>
        {/if}
      </div>
    {/each}
    {#if m.last_call}
      <div class="row"><span class="l"><b>{t("mcp.last")}</b><small>{m.last_call.client}</small></span>
        <span class="t2 num">{when(m.last_call.at)}</span></div>
    {/if}
  {:else if error}
    <p class="note danger mcp-error">{error}</p>
  {/if}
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

<div class="setcard card-m">
  <h3>{t("mcp.can")}</h3><p class="d">{t("mcp.can_d")}</p>
  {#each TOOLS as k, i (k)}
    <div class="row" class:first={i === 0}><span class="l"><b>{t("mcp.tool." + k)}</b><small>{t(`mcp.tool.${k}_d`)}</small></span></div>
  {/each}
  <p class="note with-icon"><Icon name="lock" size={14} /> <span>{t("mcp.privacy")}
    {m?.hidden_projects ? t("mcp.hidden", { n: m.hidden_projects }) : ""}
    {currentProject()?.local_only ? t("mcp.this_hidden") : ""}</span></p>
</div>

<style>
  .code-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .code-head b { font-weight: 500; }
  .snippet { margin: 6px 0 0; padding: 12px 14px; border-radius: 12px; background: var(--surface-2); color: var(--text); font: 12px/18px var(--mono);
    white-space: pre-wrap; word-break: break-word; user-select: text; }
  .mcp-app.off b { color: var(--text-3); font-weight: 400; }
  .mcp-app .restart { color: var(--warn); }
  .mcp-app .bad { color: var(--danger); }
  .with-icon { margin-top: 8px; display: flex; gap: 8px; align-items: flex-start; }
  .with-icon :global(svg) { flex: none; margin-top: 2px; }
</style>
