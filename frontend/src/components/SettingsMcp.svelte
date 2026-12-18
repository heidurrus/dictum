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
  const ICONS = { search: "search", meetings: "meet", notes: "pencil", whispers: "mic" };
  // The log names the asking app the way it introduces itself ("claude-ai", "Cursor"…): matched to a card loosely.
  // Claude Desktop's agent mode introduces itself as "local-agent-mode-<server>", without "claude".
  const ALIASES = { claude: ["local-agent-mode"] };
  const matches = (a, c) => c.includes(a.id) || (ALIASES[a.id] || []).some(x => c.includes(x))
    || a.name.toLowerCase().split(/[\s/·()]+/).some(w => w.length > 2 && c.includes(w));
  const lastFor = a => {
    const c = (m?.last_call?.client || "").toLowerCase();
    return c && matches(a, c) ? m.last_call : null;
  };
  // A request from an app none of the connected cards recognises still shows: above the list, with its name.
  const unmatched = $derived(m?.last_call && !m.apps.some(a => a.connected && lastFor(a)) ? m.last_call : null);
  const when = iso => { const d = new Date(iso); const same = d.toDateString() === new Date().toDateString();
    return d.toLocaleString(app.lang === "en" ? "en-GB" : "ru-RU", same ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); };
</script>

<p class="t2 lead">{t("mcp.d")}.</p>
<div class="mcp-cols">
  <div class="main-col">
    <div class="card mcp-card">
      <div class="ch"><h2>{t("mcp.head")}</h2>{#if m}<span class="t2 small">{t("mcp.today", { n: m.calls_today || 0 })}</span>{/if}</div>
      {#if m}
        {#if unmatched}<p class="t2 small lastreq">{t("mcp.last_other", { time: when(unmatched.at), client: unmatched.client })}</p>{/if}
        {#each m.apps as a (a.id)}
          <div class="mcp-app" class:off={!a.installed} data-app={a.id}>
            <span class="l"><b>{a.name}</b>
              {#if failed[a.id] || (a.error && a.installed)}<small class="bad">{failed[a.id] || said(a.error, a.name) || a.error}</small>
              {:else if changed[a.id]}<small class="restart">{t("mcp.restart", { app: a.name })}</small>
              {:else if !a.installed}<small>{t("mcp.st.none")}</small>
              {:else if a.stale}<small>{t("mcp.st.stale")}</small>
              {:else if a.connected}<small class="st"><i class="dot ok"></i>{lastFor(a) ? t("mcp.connected_last", { time: when(lastFor(a).at) }) : t("mcp.connected")}</small>
              {:else}<small>{t("mcp.installed")}</small>{/if}</span>
            <span class="acts">
              {#if a.connected}
                <button class="btn sm" onclick={() => set(a, false)} disabled={!!busy}>{t("mcp.disconnect")}</button>
              {:else if a.installed}
                <button class="btn sm connect primary" onclick={() => set(a, true)} disabled={!!busy}>
                  {#if busy === a.id}<span class="spinner"></span>{/if}{t(a.stale ? "mcp.reconnect" : "mcp.connect")}</button>
              {/if}
            </span>
          </div>
        {/each}
      {:else if error}
        <p class="note danger mcp-error">{error}</p>
      {/if}
    </div>

    {#if m}
      <div class="card other">
        <div class="ch"><span><b>{t("mcp.other")}</b><small class="t2">{t("mcp.other_d")}</small></span></div>
        {#each [["config", t("mcp.config"), m.config], ["cli", "Claude Code", m.cli]] as [k, name, text] (k)}
          <div class="code-head"><span class="cap">{name}</span>
            <button class="btn sm" onclick={() => copy(k, text)}><Icon name={copied === k ? "check" : "copy"} size={14} /> {copied === k ? t("tr.copied") : t("mcp.copy")}</button></div>
          <pre class="snippet mono" data-snippet={k}>{text}</pre>
        {/each}
      </div>
    {/if}
  </div>

  <aside class="aside-col">
    <div class="card gives">
      <h2>{t("mcp.can")}</h2>
      <p class="t2 small">{t("mcp.can_d")}</p>
      {#each TOOLS as k (k)}
        <div class="tool"><span class="ic"><Icon name={ICONS[k]} size={16} /></span>
          <span><b>{t("mcp.tool." + k)}</b><small class="t2">{t(`mcp.tool.${k}_d`)}</small></span></div>
      {/each}
    </div>
    <div class="privacy">
      <span class="ph"><Icon name="lock" size={14} /> {t("set.cat.privacy")}</span>
      <span class="small">{t("mcp.privacy")}</span>
      {#if m?.hidden_projects || currentProject()?.local_only}
        <span class="t2 tiny">{m?.hidden_projects ? t("mcp.hidden", { n: m.hidden_projects }) : ""} {currentProject()?.local_only ? t("mcp.this_hidden") : ""}</span>
      {/if}
    </div>
  </aside>
</div>

<style>
  .lead { max-width: 62ch; margin-top: -8px; }
  .mcp-cols { display: flex; flex-wrap: wrap; gap: 20px; align-items: flex-start; }
  .main-col { flex: 999 1 440px; min-width: 0; display: flex; flex-direction: column; gap: 16px; }
  .aside-col { flex: 1 1 280px; min-width: 0; display: flex; flex-direction: column; gap: 16px; }
  .card { overflow: hidden; }
  .ch { padding: 16px 20px; border-bottom: 1px solid var(--outline-2); display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .ch h2, .gives h2 { font-size: 16px; font-weight: 600; }
  .ch b { display: block; font-weight: 500; font-size: 15px; }
  .ch small { display: block; font-size: 13px; }
  .small { font-size: 13px; }
  .tiny { font-size: 12px; }
  .mcp-app { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; padding: 16px 20px; border-bottom: 1px solid var(--outline-2); }
  .mcp-app:last-child { border-bottom: 0; }
  .mcp-app .l b { display: block; font-weight: 500; font-size: 15px; }
  .mcp-app .l small { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--text-2); }
  .mcp-app.off .l small { color: var(--text-3); }
  .mcp-app .restart { color: var(--warn) !important; }
  .mcp-app .bad { color: var(--danger) !important; }
  .acts { display: flex; gap: 8px; }
  .lastreq { padding: 12px 20px; border-bottom: 1px solid var(--outline-2); }
  .other { padding-bottom: 16px; }
  .other .ch { border-bottom: 0; padding-bottom: 8px; }
  .code-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 20px 0; }
  .snippet { margin: 8px 20px 0; padding: 12px 16px; border-radius: var(--r-m); background: #050506; border: 1px solid var(--field-line); color: #D6D5CF;
    font-size: 12px; line-height: 1.6; white-space: pre-wrap; word-break: break-word; user-select: text; overflow-x: auto; }
  .gives { padding: 16px 20px; }
  .gives > p { margin: 4px 0 8px; }
  .tool { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: 12px; padding: 12px 0; border-bottom: 1px solid var(--outline-2); }
  .tool:last-child { border-bottom: 0; }
  .tool .ic { color: var(--text-2); margin-top: 2px; }
  .tool b { display: block; font-weight: 500; }
  .tool small { font-size: 13px; }
  .privacy { border-radius: var(--r-l); padding: 16px 20px; background: #140B0A; border: 1px solid #3A1A17; display: flex; flex-direction: column; gap: 8px; }
  .ph { display: flex; align-items: center; gap: 8px; font-weight: 600; color: #FF8A80; }
  .privacy .small { line-height: 1.55; }
</style>
