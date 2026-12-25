// Getting sources in: import and recording. The state lives here, not in a screen, so a recording
// or an import keeps going while one works elsewhere (the HUD and the sidebar job card show it).
import { api, pollJob } from "./api.js";
import { DesktopRecorder, BrowserRecorder, listMicrophones } from "./recorder.js";
import { fmtDate, isTranscriptFile } from "./format.js";
import { notify } from "./notify.js";
import { app, t, go, loadSources, toast, bringForward, rememberSource, asrModelFor, projectAsrLang } from "./state.svelte.js";

export const cap = $state({
  uploading: false, error: "",
  mics: [], mic: "",
  recording: false, elapsed: 0, problems: [], recError: "",
  paused: false, sourceId: null,          // the meeting being recorded (desktop): a source from the first second
  asrModel: null,                         // the speech model it started with: the live pass and the full pass use it
  autoStopped: null,                      // {sourceId, minutes}: the recording stopped itself after a silence (C4.3)
  consentAsk: false,
});

// The speech model is the one of the project's meeting language (5.0.5); a recording keeps the model it started with.
export function optionsPayload(model = asrModelFor(projectAsrLang())) {
  const o = app.options;
  return { model, device: o.device, diarize: String(o.diarize) };
}

// ETA from the rate so far (PM-30): shown once the job has made some progress.
function eta(started, progress) {
  if (!progress || progress < 5) return "";
  const left = (Date.now() - started) / progress * (100 - progress) / 1000;
  return left < 60 ? t("sources.eta_s") : t("sources.eta_min", { n: Math.round(left / 60) });
}

// Follow a transcription job; the row and the sidebar show its progress.
export async function track(sourceId, jobId) {
  const started = Date.now();
  app.jobs[sourceId] = { jobId, progress: 0, message: "" };
  try {
    await pollJob(jobId, j => {
      app.jobs[sourceId] = { jobId, progress: j.progress || 0, message: j.progress_msg || "", eta: eta(started, j.progress) };
    });
    delete app.jobs[sourceId];
    await loadSources();
    const s = app.sources.find(x => x.id === sourceId);
    const title = s ? s.title : "";
    toast(`${title} · ${t("status.ready")}`, { action: t("src.open"), onAction: () => { rememberSource(sourceId); go(`/source/${sourceId}`); } });
    notify(title, t("status.ready"));
  } catch (err) {
    delete app.jobs[sourceId];
    await loadSources();
    if (!err.cancelled) toast(err.message, { kind: "danger" });
  }
}

async function upload(f, kind = null) {
  const form = new FormData();
  form.append("audio", f);
  form.append("project_id", app.currentProjectId);
  Object.entries(optionsPayload()).forEach(([k, v]) => form.append(k, v));
  if (kind) form.append("kind", kind);
  return api("/transcribe", { method: "POST", form });
}

// One text file opens at its summary; audio and several files go to the queue and nothing opens by itself.
export async function importFiles(list, kind = null) {
  const files = [...(list || [])];
  if (!files.length || cap.uploading) return;
  cap.uploading = true;
  cap.error = "";
  let ok = 0;
  const failed = [];
  let only = null;
  for (const f of files) {
    try {
      const res = await upload(f, kind);
      ok++;
      if (isTranscriptFile(f.name)) only = res.source_id;
      else track(res.source_id, res.job_id);
    } catch (err) { failed.push(`${f.name}: ${err.message}`); }
  }
  cap.uploading = false;
  await loadSources();
  if (failed.length) cap.error = failed.join("; ");
  if (files.length === 1 && only) {
    rememberSource(only);
    go(`/source/${only}/summarize`);
  } else if (files.length > 1 || failed.length) {
    toast(t("sources.imported_n", { n: ok }) + (failed.length ? " · " + t("sources.failed_n", { n: failed.length }) : ""),
          failed.length ? { kind: "danger" } : {});
  }
}

// `device` overrides the chosen one: "cpu" retries a meeting the GPU could not take (6.1, the error state).
export async function transcribeSaved(sourceId, model, device = null) {
  try {
    const body = optionsPayload(model);
    if (device) body.device = device;
    const res = await api(`/api/sources/${sourceId}/transcribe`, { method: "POST", body });
    await loadSources();
    track(sourceId, res.job_id);
  } catch (err) { toast(err.message, { kind: "danger" }); }
}

// ── recording ───────────────────────────────────────────────────────────────
let recorder = null;
let timer = null;
let started = 0;
const channelName = c => t(c === "mic" ? "channel.mic" : "channel.sys");

export function loadMics() { listMicrophones(app.device.desktop).then(m => (cap.mics = m)); }
// The chosen microphone's name goes with its index: devices renumber when AirPods or a phone come and go (5.0.5).
export const micName = () => cap.mics.find(m => String(m.id) === String(cap.mic))?.name || null;

// FR-SRC-02 / PM-05: remind about consent once per session, and log the confirmation. Settings → Privacy can turn
// the reminder off (consent_reminder); then recording starts at once and nothing is logged.
function consented() { try { return sessionStorage.getItem("wb.consent") === "1"; } catch (_) { return false; } }
export function askThenRecord() {
  if (app.settings?.consent_reminder === false || consented()) startRecording();
  else cap.consentAsk = true;
}
// The shell's record button and ⌘R: the same flow; the consent sheet belongs to the side bar, on every screen.
export function recordFromShell() {
  if (cap.recording) return;
  askThenRecord();
}
// Started from the robot on the screen: the window stays minimised, unless the consent question or an error needs it.
export async function recordQuietly() {
  if (cap.recording) return;
  if (app.settings?.consent_reminder !== false && !consented()) { cap.consentAsk = true; bringForward(); return; }
  await startRecording();
  if (cap.recError) bringForward();
}
export function confirmConsent() {
  cap.consentAsk = false;
  try { sessionStorage.setItem("wb.consent", "1"); } catch (_) { /* private mode */ }
  api("/api/consent", { method: "POST", body: { project_id: app.currentProjectId } }).catch(() => {});
  startRecording();
}

function onRecorderStatus(st) {
  cap.problems = Object.entries(st.channels || {}).filter(([, c]) => c.error).map(([n, c]) => `${channelName(n)}: ${c.error}`);
  if (st.recording) cap.paused = !!st.paused;
  else if (cap.recording && st.stopped?.reason === "silence") onAutoStopped(st.stopped);
}

// The server stopped the recording after a long silence, through the same path as the Stop button; the
// transcription is already running. Follow it like a stop from here, and say why it stopped.
function onAutoStopped(stopped) {
  clearInterval(timer);
  if (recorder instanceof DesktopRecorder) clearInterval(recorder.statusTimer);
  const sourceId = stopped.source_id || cap.sourceId;
  Object.assign(cap, { recording: false, paused: false, sourceId: null, autoStopped: { sourceId, minutes: stopped.minutes } });
  loadSources().catch(() => {});
  if (sourceId && stopped.job_id) track(sourceId, stopped.job_id);
}

function startClock(fromSeconds) {
  clearInterval(timer);
  started = Date.now() - fromSeconds * 1000;
  cap.elapsed = Math.floor(fromSeconds);
  timer = setInterval(() => (cap.elapsed = Math.floor((Date.now() - started) / 1000)), 500);
}

// A desktop recording this window did not start (the page was reloaded while recording): take it over, so the
// HUD, pause and stop work again. `live` is the meeting page's /live answer.
export function adoptRecording(sourceId, live) {
  if (cap.recording || !app.device.desktop || !live?.recording) return;
  recorder = new DesktopRecorder();
  recorder.watch(onRecorderStatus);
  cap.recording = true;
  cap.sourceId = sourceId;
  cap.paused = !!live.paused;
  startClock(live.elapsed || 0);
}

async function startRecording() {
  cap.recError = "";
  cap.autoStopped = null;
  cap.problems = [];
  try {
    if (app.device.desktop) {
      recorder = new DesktopRecorder();
      const title = `${t("rec.meeting_title")} ${fmtDate(Date.now() / 1000, app.lang)}`;
      const opts = optionsPayload();
      const body = await recorder.start(cap.mic === "" ? null : Number(cap.mic), onRecorderStatus,
                                        { title, lang: app.lang, mic_name: micName(), ...opts });
      cap.asrModel = opts.model;
      cap.sourceId = body.source_id || null;
      cap.paused = false;
      cap.recording = true;
      startClock(0);
      if (cap.sourceId) {
        loadSources().catch(() => {});
        rememberSource(cap.sourceId);
        go(`/meeting/${cap.sourceId}`);       // the meeting page shows the transcript as it grows
      }
    } else {
      recorder = new BrowserRecorder();
      await recorder.start(cap.mic, which => (cap.problems = [...cap.problems, `${channelName(which)}: —`]));
      cap.recording = true;
      startClock(0);
    }
  } catch (err) {
    cap.recError = err.message;
    toast(err.message, { kind: "danger" });
  }
}

// Pause keeps the recorder writing silence, so the timeline (and the transcript's times) stay continuous.
export async function togglePause() {
  if (!(recorder instanceof DesktopRecorder) || !cap.recording) return;
  try {
    const body = await (cap.paused ? recorder.resume() : recorder.pause());
    cap.paused = !!body.paused;
  } catch (err) { toast(err.message, { kind: "danger" }); }
}

// For the overlay: it asks for a state, not for a switch, so a second click changes nothing.
export function pauseRecording(on) { if (cap.recording && cap.paused !== on) togglePause(); }

export async function stopRecording() {
  clearInterval(timer);
  cap.recording = false;
  cap.paused = false;
  try {
    if (recorder instanceof DesktopRecorder) {
      const model = cap.asrModel || undefined;
      const { sourceId, jobId, errors } = await recorder.stop(optionsPayload(model));
      cap.problems = Object.entries(errors).map(([n, e]) => `${channelName(n)}: ${e}`);
      await loadSources();
      if (sourceId && jobId) track(sourceId, jobId);
      else if (sourceId) transcribeSaved(sourceId, model);
    } else {
      const blob = await recorder.stop();
      const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
      await importFiles([new File([blob], `recording_${ts}.webm`, { type: "audio/webm" })], "recording");
    }
    if (cap.problems.length) toast(`${t("rec.saved_partial")}: ${cap.problems.join(" · ")}`, { kind: "danger" });
  } catch (err) {
    cap.recError = err.message;
    cap.problems = Object.entries(err.errors || {}).map(([n, e]) => `${channelName(n)}: ${e}`);
    toast(err.message, { kind: "danger" });
    loadSources().catch(() => {});
  }
  cap.sourceId = null;
  cap.asrModel = null;
}

export const clock = s => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
