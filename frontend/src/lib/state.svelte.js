// App-wide state (Svelte 5 runes). Components read and mutate `app` directly.
import { api } from "./api.js";
import { translate } from "./i18n.js";

function readPref(key, fallback) {
  try { const v = localStorage.getItem("wb." + key); return v === null ? fallback : JSON.parse(v); }
  catch (_) { return fallback; }
}
export function writePref(key, value) {
  try { localStorage.setItem("wb." + key, JSON.stringify(value)); } catch (_) { /* private mode */ }
}

// First start: the interface follows the OS (Russian for ru-*, English otherwise); a stored choice wins afterwards.
function osLang() {
  const l = (typeof navigator !== "undefined" && (navigator.language || navigator.languages?.[0])) || "";
  return /^ru\b/i.test(l) ? "ru" : "en";
}

// The 4.x Sources and Overview addresses open Встречи, and so does everything removed in 6.0.
const ALIASES = { sources: "meetings", overview: "meetings" };

export function parseRoute(hash = location.hash) {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (ALIASES[parts[0]]) parts[0] = ALIASES[parts[0]];
  // A meeting: #/meeting/<id> is the address; #/source/<id> (4.x) opens the same page.
  // #/meeting/<id>/notes (5.0.10) opens it at its Заметки with the cursor in them; /seg/<n> at a line (links from the MCP server).
  if ((parts[0] === "meeting" || parts[0] === "source") && parts[1]) return { name: "transcript", id: parts[1], summarize: parts[2] === "summarize",
                                                  seg: parts[2] === "seg" ? Number(parts[3]) : null, notes: parts[2] === "notes" };
  if (parts[0] === "skills") return { name: "skills", skill: parts[1] || null };
  if (parts[0] === "settings") return { name: "settings", section: parts[1] || null };   // #/settings opens the first section
  if (parts[0] === "transcript") return { name: "transcript", id: null };
  if (parts[0] === "meetings") return { name: "meetings" };
  if (parts[0] === "whisper") return { name: "whisper" };
  if (parts[0] === "onboarding") return { name: "onboarding" };
  return { name: "home" };            // resolved by the app: Встречи
}

export const app = $state({
  route: parseRoute(),
  lang: readPref("lang", osLang()),
  projects: [],
  archivedProjects: [],
  currentProjectId: null,
  sources: [],
  inspector: readPref("inspector", {}),     // screen → false when its inspector is closed
  inspectorOverlay: false,  // narrow windows: the inspector slides over the content
  palette: false,           // ⌘K
  lastSourceId: readPref("lastSource", null),
  device: { cuda: false, mps: false, gpu_name: null, desktop: false },
  health: null,
  options: readPref("asrOptions", { device: "cpu", diarize: false }),
  toasts: [],               // at most 2; they belong to the screen that raised them
  theme: readPref("theme", "auto"),
  // source id → { jobId, progress, message } for work started in this session
  jobs: {},
  asrMulti: false,          // Multilingual v2 is installed: meetings have a language to choose
  settings: null,           // GET /settings, loaded at boot (the hotkeys map lives there)
  jobsTick: 0,              // bumped when something started a job: the status chip polls at once
  returnTo: null,           // {hash, name}: where Settings was opened from
});

export const t = (key, vars) => translate(app.lang, key, vars);

export function go(path) {
  if (location.hash !== "#" + path) location.hash = path;
  else app.route = parseRoute();
}
window.addEventListener("hashchange", e => {
  const prev = app.route.name;
  // Remember where Settings was opened from, to go back there (PM-26).
  if (parseRoute().name === "settings" && prev !== "settings") {
    app.returnTo = { hash: new URL(e.oldURL).hash.slice(1) || "/meetings", name: prev };
  }
  app.route = parseRoute();
  if (app.route.name !== prev) { app.toasts = []; app.inspectorOverlay = false; }   // toasts belong to the screen that raised them
});

export function jobsTick() { app.jobsTick++; }

export function setTheme(theme) {
  app.theme = theme;
  writePref("theme", theme);
  applyTheme();
}
export function applyTheme() {
  if (app.theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = app.theme;
}
export function isDark() {
  if (app.theme !== "auto") return app.theme === "dark";
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function inspectorOn(screen) { return app.inspector[screen] !== false; }
export function toggleInspector(screen) {
  // Narrow workspace (< 900 px): the inspector is an overlay, so the button opens and closes that.
  const ws = document.querySelector(".workspace");
  if (ws && ws.clientWidth < 900) { app.inspectorOverlay = !app.inspectorOverlay; return; }
  app.inspector = { ...app.inspector, [screen]: !inspectorOn(screen) };
  writePref("inspector", app.inspector);
}

export function setLang(lang) {
  app.lang = lang;
  writePref("lang", lang);
  document.documentElement.lang = lang;
  api("/api/ui-lang", { method: "POST", body: { lang } }).catch(() => {});   // the macOS menu-bar titles follow it
}

export function saveOptions() { writePref("asrOptions", app.options); }

export function currentProject() {
  return app.projects.find(p => p.id === app.currentProjectId) || null;
}

// The default speech model understands Russian and English. "multi" stands for Multilingual v2 (Kazakh, Kyrgyz, Uzbek and
// other languages), remembered per project; the choice is shown only where that model is installed.
export const asrModelFor = lang => app.settings?.asr_langs?.[lang] || { ru: "v4_rnnt", multi: "multilingual_v2_rnnt" }[lang] || "v4_rnnt";
export const asrLangs = () => (app.asrMulti ? ["ru", "multi"] : ["ru"]);
export const projectAsrLang = () => (app.asrMulti && currentProject()?.asr_lang === "multi" ? "multi" : "ru");
// Which speech models are on disk decides whether there is a language to choose: asked at the start and after every change.
export function noteAsrModels(st) { app.asrMulti = !!st?.models.some(m => m.langs === "multi" && m.installed); }
export async function setProjectAsrLang(lang) {
  const p = currentProject();
  if (!p || (p.asr_lang || "ru") === lang) return;
  p.asr_lang = lang;
  try { await api(`/api/projects/${p.id}`, { method: "PATCH", body: { asr_lang: lang } }); }
  catch (err) { toast(err.message, { kind: "danger" }); await loadProjects().catch(() => {}); }
}

export async function loadProjects() {
  const body = await api("/api/projects?archived=1");
  app.projects = body.projects.filter(p => !p.archived);
  app.archivedProjects = body.projects.filter(p => p.archived);
  app.currentProjectId = body.current_project_id;
}

export async function loadSources() {
  if (!app.currentProjectId) return;
  const body = await api(`/api/projects/${app.currentProjectId}/sources`);
  app.sources = body.sources;
}

export async function restoreProject(id) {
  await api(`/api/projects/${id}`, { method: "PATCH", body: { archived: false } });
  await loadProjects();
}

export async function switchProject(id) {
  await api(`/api/projects/${id}/current`, { method: "POST" });
  app.currentProjectId = id;
  app.sources = [];
  await loadSources();
  go("/meetings");
}

let toastSeq = 0;
export function dismissToast(id) {
  app.toasts = app.toasts.filter(x => x.id !== id);
}
// The most recent undo stays available to ⌘Z for as long as its toast would have (PM-10: ≥ 10 s).
let lastUndo = null;
export function undoLast() {
  if (!lastUndo || Date.now() > lastUndo.until) return false;
  const u = lastUndo;
  lastUndo = null;
  dismissToast(u.id);
  u.run();
  return true;
}

export function toast(message, { action, onAction, kind = "info", ms } = {}) {
  ms = ms ?? (action ? 10000 : 6000);
  if (action) ms = Math.max(ms, 10000);
  const id = ++toastSeq;
  if (action && onAction && kind !== "danger") lastUndo = { id, run: onAction, until: Date.now() + ms };
  // Only one undo at a time: a newer action toast replaces an older one.
  const keep = action ? app.toasts.filter(x => !x.action) : app.toasts;
  app.toasts = [...keep, { id, message, action, onAction, kind }].slice(-2);
  setTimeout(() => dismissToast(id), ms);
}

export function rememberSource(id) {
  app.lastSourceId = id;
  writePref("lastSource", id);
}
