<script>
  import { keyOf } from "../lib/keys.js";
  import { untrack } from "svelte";
  import Icon from "../components/Icon.svelte";
  import Page from "../components/Page.svelte";
  import Panes from "../components/Panes.svelte";
  import { api } from "../lib/api.js";
  import { fmtDate } from "../lib/format.js";
  import { saveUrl } from "../lib/save.js";
  import { app, t, go, toast, currentProject } from "../lib/state.svelte.js";

  let list = $state(null);               // {stages, skills, project_id}
  let skill = $state(null);              // full skill as loaded
  let draft = $state(null);              // editable copy
  let error = $state("");
  let saving = $state(false);
  let historyText = $state(null);        // {id, text}
  let importInput = $state(null);

  const selected = $derived(app.route.skill || null);
  const clone = o => JSON.parse(JSON.stringify(o));     // reactive state can't go through structuredClone
  // The desktop bridge can arrive slightly after the page loads.
  let desktop = $state(!!window.pywebview);
  $effect(() => {
    const ready = () => (desktop = true);
    window.addEventListener("pywebviewready", ready);
    return () => window.removeEventListener("pywebviewready", ready);
  });

  async function loadList() {
    try { list = await api(`/api/skills?project_id=${app.currentProjectId}`); }
    catch (err) { error = err.message; }
  }
  async function loadSkill(name) {
    if (!name) { skill = draft = null; return; }
    try {
      skill = await api(`/api/skills/${name}`);
      draft = clone({ title: skill.title, description: skill.description, instructions: skill.instructions,
                                meta: skill.meta });
      historyText = null;
    } catch (err) { skill = draft = null; toast(err.message, { kind: "danger" }); }
  }
  $effect(() => { app.currentProjectId; app.lang; loadList(); });
  $effect(() => { app.lang; loadSkill(selected); });

  const dirty = $derived(!!(skill && draft) && JSON.stringify(draft) !== JSON.stringify(
    { title: skill.title, description: skill.description, instructions: skill.instructions, meta: skill.meta }));
  const editable = $derived(!!skill && !skill.builtin && !skill.error);
  const stageInfo = $derived(list && skill ? list.stages.find(s => s.id === skill.stage) : null);
  const grouped = $derived(list ? list.stages.map(st => ({ ...st, skills: list.skills.filter(s => s.stage === st.id) }))
    .concat([{ id: "broken", skills: list.skills.filter(s => s.error) }]).filter(g => g.skills.length) : []);

  function open(name) {
    if (dirty && !confirm(t("sk.leave"))) return;
    go(`/skills/${name}`);
  }
  // Warn before leaving the app screen with unsaved edits.
  $effect(() => {
    const handler = e => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  });

  async function save() {
    if (!editable || !dirty) return;
    saving = true;
    try {
      const updated = await api(`/api/skills/${skill.name}`, { method: "PUT", body: { ...draft, lang: app.lang } });
      skill = updated;
      draft = clone({ title: updated.title, description: updated.description,
                                instructions: updated.instructions, meta: updated.meta });
      toast(t("sk.saved", { v: updated.version }));
      loadList();
    } catch (err) { toast(err.message, { kind: "danger", ms: 12000 }); }
    finally { saving = false; }
  }
  function onKey(e) {
    const key = keyOf(e);
    if ((e.metaKey || e.ctrlKey) && key.toLowerCase() === "s" && app.route.name === "skills") { e.preventDefault(); save(); }
  }

  async function copy() {
    try {
      const c = await api("/api/skills", { method: "POST", body: { from: skill.name } });
      await loadList();
      toast(t("sk.copied"));
      go(`/skills/${c.name}`);
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  async function remove() {
    const name = skill.name, title = skill.title;
    if (!confirm(`${t("sk.delete")}: ${title}?`)) return;
    try {
      await api(`/api/skills/${name}`, { method: "DELETE" });
      await loadList();
      go("/skills");
      toast(t("sk.deleted", { name: title }), { action: t("at.undo"), onAction: async () => {
        await api(`/api/skills/${name}/undelete`, { method: "POST" });
        await loadList();
        go(`/skills/${name}`);
      } });
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }
  async function reveal(what) {
    try { await api(`/api/skills/${skill.name}/open`, { method: "POST", body: { what } }); }
    catch (err) { toast(err.message, { kind: "danger" }); }
  }

  async function useGlobally() {
    try { list = await api("/api/skills/active", { method: "PUT", body: { stage: skill.stage, skill: skill.name } }); }
    catch (err) { toast(err.message, { kind: "danger" }); }
  }
  const titleOf2 = name => list?.skills.find(x => x.name === name)?.title || name;
  async function useForProject(on) {
    try {
      list = await api("/api/skills/active", { method: "PUT",
        body: { stage: skill.stage, skill: on ? skill.name : null, project_id: app.currentProjectId } });
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }

  async function importFile(e) {
    const f = e.currentTarget.files[0];
    e.currentTarget.value = "";
    if (!f) return;
    const form = new FormData();
    form.append("file", f);
    try {
      const s = await api("/api/skills/import", { method: "POST", form });
      await loadList();
      toast(t("sk.imported", { name: s.title }));
      go(`/skills/${s.name}`);
    } catch (err) { toast(err.message, { kind: "danger", ms: 12000 }); }
  }
  async function showHistory(h) {
    try { historyText = { id: h.id, ...(await api(`/api/skills/${skill.name}/history/${h.id}`)) }; }
    catch (err) { toast(err.message, { kind: "danger" }); }
  }
  async function restore(h) {
    if (dirty && !confirm(t("sk.leave"))) return;
    try {
      await api(`/api/skills/${skill.name}/history/${h.id}/restore`, { method: "POST" });
      await loadSkill(skill.name);
      toast(t("sk.restored"));
    } catch (err) { toast(err.message, { kind: "danger" }); }
  }

  const tabs = $derived(!skill ? [] : [
    "instructions",
    "contract",
    ...(editable ? ["history"] : []),
    ...(!skill.error ? ["usage"] : []),
  ]);
  let tab = $state("instructions");
  $effect(() => { skill?.name; untrack(() => { tab = tabs[0] || "instructions"; }); });
  function tabKey(e) {
    const i = tabs.indexOf(tab);
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      tab = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
      requestAnimationFrame(() => document.getElementById("sk-tab-" + tab)?.focus());
    }
  }
</script>

<svelte:window onkeydown={onKey} />

<Page title={t("sk.title")} sub={t("sk.sub")} inspector={skill && !skill.error ? "skills" : ""} headClass="m" card={false}>
  {#snippet actions()}
    <input type="file" accept=".zip,.md" class="hidden" bind:this={importInput} onchange={importFile} aria-label={t("sk.import")} />
    <button class="btn" title={t("sk.import_hint")} onclick={() => importInput.click()}><Icon name="upload" size={14} /> {t("sk.import")}</button>
    {#if skill && !skill.error}
      <button class="btn" title={t("sk.export_zip_hint")}
              onclick={() => saveUrl(`/api/skills/${skill.name}/export.zip`, `${skill.name}.zip`)}><Icon name="download" size={14} /> {t("sk.export_zip")}</button>
      <button class="btn" class:primary={!editable} onclick={copy}><Icon name="copy" size={14} /> {t("sk.copy")}</button>
    {/if}
  {/snippet}

  {#if error}<div class="pad"><div class="banner danger"><Icon name="warn" /><span class="grow">{error}</span></div></div>{/if}

  {#if list}
    <div class="pane-cards">
    <Panes screen="skills" wideOutline>
      {#snippet outline()}
        <div class="pane-body scroll">
          <nav class="list" aria-label={t("sk.title")}>
            {#each grouped as g (g.id)}
              <p class="cap g-title">{g.id === "broken" ? t("sk.broken") : t("sk.stage." + g.id)}</p>
              {#each g.skills as s (s.name + g.id)}
                {#if g.id === "broken" || !s.error}
                  {@const used = g.id !== "broken" && g.effective === s.name}
                  <button class="item" class:err={!!s.error} onclick={() => open(s.name)} aria-current={s.name === selected ? "true" : undefined}>
                    <b class="i-title trunc">{s.title}</b>
                    {#if used}<span class="status ok"><Icon name="check" size={12} /> {t("sk.in_use")}</span>{:else}<span></span>{/if}
                    <span class="sub">{s.error ? t("sk.broken") : s.builtin ? t("sk.builtin") : t("sk.custom")}</span>
                  </button>
                {/if}
              {/each}
            {/each}
          </nav>
        </div>
      {/snippet}

      {#if !skill || !draft}
        <div class="empty"><div class="glyph"><Icon name="skills" size={20} /></div><p>{t("sk.pick")}</p></div>
      {:else}
        {#key skill.name}
        <div class="editor">
          <div class="editor-head">
            <div class="e-title">
              {#if editable}
                <input class="input title-input" bind:value={draft.title} aria-label={t("sk.name")} />
              {:else}
                <h2>{skill.title}</h2>
              {/if}
              <p class="meta t3"><span class="mono">{skill.name}</span> · {t("sk.stage." + skill.stage)} · v{skill.version} · {skill.builtin ? t("sk.builtin") : t("sk.custom")}</p>
              {#if editable}
                <input class="input desc-input" id="sk-desc" bind:value={draft.description} placeholder={t("sk.description")} aria-label={t("sk.description")} />
              {:else if skill.description}
                <p class="t2 desc">{skill.description}</p>
              {/if}
            </div>
            {#if skill.error}<div class="banner danger"><Icon name="warn" /><span class="grow">{t("sk.error", { error: skill.error })}</span></div>
            {:else if !editable}<div class="banner info"><Icon name="lock" /><span class="grow">{t("sk.readonly")}</span>
              <button class="btn sm" onclick={copy}>{t("sk.copy")}</button></div>{/if}
          </div>

          <div class="tabs" role="tablist" aria-label={skill.title}>
            {#each tabs as k (k)}
              <button role="tab" id="sk-tab-{k}" class:narrow-tab={k === "usage"} aria-selected={tab === k} tabindex={tab === k ? 0 : -1}
                      aria-controls="sk-pane" onclick={() => (tab = k)} onkeydown={tabKey}>
                {t("sk.tab." + k)}
                {#if k === "history"}<span class="n">{skill.history.length}</span>{/if}
              </button>
            {/each}
          </div>

          <div class="pane-body scroll">
            <div class="tab-pane" id="sk-pane" role="tabpanel" aria-labelledby="sk-tab-{tab}">
              {#if tab === "instructions"}
                <p class="hint pane-hint">{t("sk.hint." + skill.stage)}</p>
                <div class="field">
                  <label class="field-l" for="sk-instr"><span>{t("sk.instructions")}</span>
                    {#if skill.stage === "global"}<span class="t3 vars">{t("sk.vars")}</span>{/if}</label>
                  <textarea id="sk-instr" class="input code-area" rows="18" readonly={!editable}
                            bind:value={draft.instructions} spellcheck="false"></textarea>
                </div>
              {:else if tab === "contract"}
                <p class="hint pane-hint">{t("sk.contract_hint")}</p>
                {#if skill.contract}<pre class="contract">{skill.contract}</pre>{:else}<p class="muted">{t("sk.no_contract")}</p>{/if}
              {:else if tab === "usage"}
                {@render usage()}
              {:else if tab === "history"}
                {#if !skill.history.length}<p class="muted">{t("sk.history_empty")}</p>{/if}
                <ul class="history">
                  {#each skill.history as h (h.id)}
                    <li>
                      <span class="num">{fmtDate(h.at, app.lang)}</span>
                      <span class="spacer"></span>
                      <button class="btn btn-ghost btn-sm" onclick={() => showHistory(h)}>{t("sk.show")}</button>
                      <button class="btn btn-sm" onclick={() => restore(h)}>{t("sk.restore")}</button>
                    </li>
                    {#if historyText?.id === h.id}<li class="h-text"><pre class="contract">{historyText.text}</pre></li>{/if}
                  {/each}
                </ul>
              {/if}
            </div>
          </div>

          {#if editable && dirty}
            <div class="pane-foot savebar">
              <span class="t2">{t("sk.unsaved")}</span>
              <span class="grow"></span>
              <button class="btn ghost" onclick={() => loadSkill(skill.name)}>{t("sk.revert")}</button>
              <button class="btn primary" disabled={saving} onclick={save}>{#if saving}<span class="spinner"></span>{/if}{t("sk.save")} <span class="kbd">⌘S</span></button>
            </div>
          {/if}
        </div>
        {/key}
      {/if}

      {#snippet inspector()}
        {#if skill && !skill.error}
          <div class="pane-head"><h2 class="grow trunc">{t("sk.tab.usage")}</h2></div>
          <div class="pane-body scroll"><div class="insp-body">
            {@render usage()}
            {#if editable}
              <div class="insp-sec manage">
                <p class="cap">{t("sk.files")}</p>
                {#if desktop}<button class="btn sm" onclick={() => reveal("folder")}>{t("sk.folder")}</button>{/if}
                <button class="btn sm ghost danger" onclick={remove}><Icon name="trash" size={14} /> {t("sk.delete")}…</button>
              </div>
            {/if}
          </div></div>
        {/if}
      {/snippet}
    </Panes>
    </div>
  {/if}
</Page>

{#snippet usage()}
  {#if stageInfo}
    {@const here = stageInfo.effective === skill.name}
    {@const pinnedHere = stageInfo.project === skill.name}
    {@const isDefault = stageInfo.global === skill.name}
    <div class="usage">
      <p class="cap">{t("sk.u.title", { stage: t("sk.stage." + skill.stage) })}</p>
      <div class="u-row">
        <span class="ring" class:done={here}></span>
        <div class="grow">
          <b>{t("sk.u.this_project", { name: currentProject()?.name || "" })}</b>
          <p class="t3">{#if here && pinnedHere}{t("sk.u.here_pinned")}{:else if here}{t("sk.u.here_default")}{:else}{t("sk.u.here_other", { name: titleOf2(stageInfo.effective) })}{/if}</p>
          {#if pinnedHere}
            <button class="btn sm" onclick={() => useForProject(false)}>{t("sk.u.unpin", { name: titleOf2(stageInfo.global) })}</button>
          {:else if !here}
            <button class="btn sm primary" onclick={() => useForProject(true)}>{t("sk.u.use_here")}</button>
          {/if}
        </div>
      </div>
      <div class="u-row">
        <span class="ring" class:done={isDefault}></span>
        <div class="grow">
          <b>{t("sk.u.others")}</b>
          <p class="t3">{isDefault ? t("sk.u.is_default") : t("sk.u.default_is", { name: titleOf2(stageInfo.global) })}</p>
          {#if !isDefault}<button class="btn sm" onclick={useGlobally}>{t("sk.u.make_default")}</button>{/if}
        </div>
      </div>
    </div>
  {/if}
{/snippet}

<style>
  /* 5.0: the skills list, the editor and the usage as cards; prototype tabs, tonal code areas and try-it result */
  .pad { padding: 0 4px 14px; }
  .pane-cards :global(.pane-head) { height: 56px; padding: 0 20px; border-bottom-color: var(--outline-2); }
  .list { padding: 8px 8px var(--s-9); display: grid; gap: 2px; align-content: start; grid-template-columns: minmax(0, 1fr); }
  .g-title { padding: 14px 12px 6px; font-size: 11px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; }
  .g-title:first-child { padding-top: var(--s-3); }
  .item { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 0 var(--s-4); min-height: 48px; padding: 8px 12px;
    border: 0; background: none; border-radius: 14px; text-align: left; width: 100%; cursor: pointer; color: var(--text); }
  .item:hover { background: var(--surface-2); } .item[aria-current="true"] { background: var(--secondary-c); color: var(--on-secondary-c); }
  .item[aria-current="true"] .sub { color: inherit; opacity: .75; }
  .item b { font-weight: var(--w-medium); }
  .item .sub { grid-column: 1 / -1; font-size: var(--size-foot); color: var(--text-3); }
  .item.err b { color: var(--danger); }

  .editor { display: flex; flex-direction: column; min-height: 0; height: 100%; }
  .editor-head { padding: 20px 24px 14px; display: grid; gap: var(--s-5); flex: none; grid-template-columns: minmax(0, 1fr); }
  .e-title { display: grid; gap: var(--s-3); grid-template-columns: minmax(0, 1fr); }
  .e-title h2, .title-input { font: 600 22px/28px var(--font); letter-spacing: -.016em; }
  .title-input { height: 44px; max-width: 720px; border-radius: 12px; }
  .desc-input { border-radius: 12px; }
  .editor .tabs { gap: 2px; padding: 0 12px; border-bottom-color: var(--outline-2); }
  .editor .tabs > button { height: 44px; padding: 0 14px; font-size: 14px; }
  .editor .tabs > [aria-selected="true"] { color: var(--primary); }
  .editor .tabs > [aria-selected="true"]::after { left: 12px; right: 12px; height: 3px; border-radius: 3px 3px 0 0; background: var(--primary); }
  .editor :global(.btn) { border-radius: 16px; }
  .editor .banner { border-radius: 16px; }
  .desc-input { max-width: 880px; }
  .desc { max-width: var(--w-measure); }
  .meta { font-size: var(--size-foot); }
  .tab-pane { padding: 18px 24px var(--s-11); display: grid; gap: var(--s-5); align-content: start; grid-template-columns: minmax(0, 1fr); max-width: 1200px; }
  @container ws (min-width: 1200px) { .narrow-tab { display: none !important; } }
  .savebar { background: var(--surface); border-top-color: var(--outline-2); padding: 12px 16px; }
  .savebar .btn { height: 36px; padding: 0 16px; border-radius: 18px; box-shadow: none; font-weight: 600; }

  .tab-pane :global(.field-l) { font-weight: var(--w-semibold); display: flex; align-items: baseline; gap: var(--s-4); justify-content: space-between; }
  .tab-pane :global(.vars) { font-weight: var(--w-regular); font-size: var(--size-foot); }
  .tab-pane :global(.code-area) { font: var(--w-regular) 12.5px/20px var(--mono); padding: var(--s-6); border-radius: 16px; background: var(--surface-2);
    border-color: transparent; max-width: 110ch; tab-size: 2; resize: vertical; }
  .tab-pane :global(.code-area:focus) { border-color: var(--primary); background: var(--surface); }
  .history { list-style: none; margin: 0; padding: 0; display: grid; gap: 0; grid-template-columns: minmax(0, 1fr); }
  .spacer { flex: 1; }
  .contract { font: var(--w-regular) 12.5px/20px var(--mono); padding: var(--s-6); border-radius: 16px; background: var(--surface-2); white-space: pre-wrap; margin: 0; max-width: 110ch; overflow-x: auto; }
  .history li { display: flex; align-items: center; gap: var(--s-4); padding: var(--s-4) 0; border-bottom: 1px solid var(--outline-2); flex-wrap: wrap; }
  .history .h-text { border-bottom: 0; }
  .usage { display: grid; gap: var(--s-5); grid-template-columns: minmax(0, 1fr); }
  .u-row { display: flex; gap: var(--s-5); align-items: flex-start; }
  .u-row .ring { margin-top: 2px; }
  .u-row b { font-weight: var(--w-medium); }
  .u-row .btn { margin-top: var(--s-3); }
  .manage { justify-items: start; }
</style>
