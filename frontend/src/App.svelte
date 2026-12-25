<script>
  import { keyOf } from "./lib/keys.js";
  import Sidebar, { NAV_PATHS } from "./components/Sidebar.svelte";
  import TopBar from "./components/TopBar.svelte";
  import CommandPalette from "./components/CommandPalette.svelte";
  import RecordingHud from "./components/RecordingHud.svelte";
  import Toast from "./components/Toast.svelte";
  import Meetings from "./screens/Meetings.svelte";
  import Meeting from "./screens/Meeting.svelte";
  import Settings from "./screens/Settings.svelte";
  import Whisper from "./screens/Whisper.svelte";
  import Onboarding from "./screens/Onboarding.svelte";
  import Tutorial from "./components/Tutorial.svelte";
  import { onb, loadOnboarding } from "./lib/onboarding.svelte.js";
  import { api, setProgressTranslator, setLangSource, setJobStartedHook } from "./lib/api.js";
  import { actionFor } from "./lib/hotkeys.js";
  import { cap, recordFromShell, recordQuietly, pauseRecording, stopRecording } from "./lib/capture.svelte.js";
  import { toggleWhisper, stopWhisper, saveWhisper, cancelWhisper, whisperQuietly, whisperTick } from "./lib/whisper.svelte.js";
  import { progressText } from "./lib/progress.js";
  import { app, t, go, loadProjects, loadSources, setLang, undoLast, toggleInspector, jobsTick, noteAsrModels, toast, bringForward } from "./lib/state.svelte.js";

  let ready = $state(false);
  let error = $state("");

  setProgressTranslator(progressText);
  setLangSource(() => app.lang);
  setJobStartedHook(jobsTick);
  // Screens rebuilt on panes; the others still scroll as one page inside the main area.
  const INSPECTOR = { transcript: "source" };
  // The first run (5.0 C8) replaces the shell until it is done; #/onboarding opens it again from Help.
  const onboarding = $derived(ready && (!onb.done || app.route.name === "onboarding"));
  function onKey(e) {
    if (onboarding) return;
    const key = keyOf(e);
    if ((e.metaKey || e.ctrlKey) && !e.shiftKey && (key === "z" || key === "Z")
        && !e.target.closest?.("input:not([type=checkbox]), textarea, [contenteditable]")) {
      if (undoLast()) e.preventDefault();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.altKey && e.code === "KeyI" && INSPECTOR[app.route.name]) {
      e.preventDefault();
      toggleInspector(INSPECTOR[app.route.name]);
      return;
    }
    // Everything else comes from the hotkeys map (settings; the defaults until it has loaded).
    const action = actionFor(e, app.settings?.hotkeys);
    if (!action) return;
    // A binding without ⌘ (⌥Space) must not fire while typing.
    if (!(e.metaKey || e.ctrlKey) && e.target.closest?.("input:not([type=checkbox]), textarea, select, [contenteditable]")) return;
    if (action === "record") {
      if (!app.device.desktop) return;            // a browser tab keeps ⌘R as the reload
      e.preventDefault();
      recordFromShell();
    } else if (action === "palette") { e.preventDefault(); app.palette = !app.palette; }
    else if (action === "whisper") {      // go to Шепнуть and start listening; pressed again while listening, stop
      e.preventDefault();
      go("/whisper");
      toggleWhisper();
    }
    else if (/^nav\d$/.test(action)) {
      const path = NAV_PATHS[Number(action.slice(3)) - 1];
      if (path) { e.preventDefault(); app.palette = false; go(path); }
    }
  }
  // macOS: the global hot keys and the menu-bar item (core/hotkeys.py) bring the window forward and send their
  // action here; the same handlers as the keys, plus "record_stop" from the menu while a meeting records.
  // The robot on the screen (6.2, core/overlay.py) sends the rest while this window is minimised.
  const OVERLAY = {
    record_quiet: () => recordQuietly(),
    pause: () => pauseRecording(true),
    resume: () => pauseRecording(false),
    keep: () => api("/desktop-record/keep", { method: "POST" }).catch(() => {}),
    whisper_quiet: () => { go("/whisper"); whisperQuietly(); },
    whisper_stop: () => stopWhisper(),
    whisper_save: () => saveWhisper().catch(err => { toast(err.message, { kind: "danger" }); bringForward(); }),
    whisper_drop: () => cancelWhisper(),
    cancel_job: d => d.job && api(`/api/jobs/${d.job}/cancel`, { method: "POST" }).catch(() => {}),
    open_meeting: d => d.id && go(`/meeting/${d.id}`),
    poke: () => whisperTick(),
  };
  function onGlobalAction(e) {
    if (onboarding) return;
    const action = e.detail?.action;
    if (action === "whisper") { go("/whisper"); toggleWhisper(); }
    else if (action === "record") recordFromShell();
    else if (action === "record_stop" && cap.recording) stopRecording();
    else if (OVERLAY[action]) OVERLAY[action](e.detail);
  }
  $effect(() => {
    window.addEventListener("dictum:hotkey", onGlobalAction);
    return () => window.removeEventListener("dictum:hotkey", onGlobalAction);
  });
  // The empty address opens Встречи, the home page.
  $effect(() => {
    if (ready && app.route.name === "home") go("/meetings");
  });

  async function boot() {
    setLang(app.lang);
    try {
      const [device, health] = await Promise.all([api("/device-info"), api("/health").catch(() => null)]);
      app.device = device;
      app.health = health;
      api("/settings").then(s => (app.settings = s)).catch(() => {});      // hotkeys; the defaults work meanwhile
      api("/api/asr/models").then(noteAsrModels).catch(() => {});
      if (app.options.device !== "cpu" && !device.cuda && !device.mps) app.options.device = "cpu";
      if (app.options.device === "cuda" && !device.cuda && device.mps) app.options.device = "mps";
      await loadProjects();
      await loadSources();
      await loadOnboarding();
      ready = true;
    } catch (err) {
      error = err.message;
    }
  }
  boot();
</script>

<svelte:window onkeydown={onKey} />
<!-- a web link opens in the system browser: the desktop window is the app, not a browser -->
<svelte:document onclick={e => { const a = e.target.closest?.("a[href^='http']");
  if (a && window.pywebview?.api?.open_url) { e.preventDefault(); window.pywebview.api.open_url(a.href); } }} />

{#if error}
  <div class="boot-error note danger">{t("err.generic", { error })}</div>
{:else if onboarding}
  <Onboarding />
  <Toast />
{:else if ready}
  <div class="shell">
    <Sidebar />
    <main class="main">
      <TopBar />
      <div class="page">
        {#if app.route.name === "meetings"}
          <Meetings />
        {:else if app.route.name === "transcript"}
          {#key app.route.id}<Meeting id={app.route.id} autoSummarize={app.route.summarize} focusSeg={app.route.seg} focusNotes={app.route.notes} />{/key}
        {:else if app.route.name === "settings" || app.route.name === "skills"}
          <Settings />
        {:else if app.route.name === "whisper"}
          <Whisper />
        {/if}
      </div>
    </main>
  </div>
  <CommandPalette />
  <RecordingHud />
  <Toast />
  {#if onb.tutorial}<Tutorial />{/if}
{/if}

<style>
  .boot-error { margin: var(--s-9) auto; width: min(560px, 90vw); }
</style>
