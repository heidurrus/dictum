// Материалы rethought (5.0.10): the library opens in the list; Граф without the index model keeps the list and shows
// the banner; the sub-header counts by kind; a meeting with notes has the pencil mark, its panel shows the recap and
// the notes; a double-click opens the meeting, Enter opens a pasted text; Заметки lists the meeting's notes
// ("Заметки · …") and the Шёпоты row; a click on the notes row's title opens the meeting at its Заметки; a
// double-click on Шёпоты opens Шепнуть; the library refuses to delete the whispers; Файлы says where files come from.
// Runs once per interface language.
// Run: DICTUM_DATA_DIR=$(mktemp -d) python frontend/e2e/fake_llm_server.py 5312 & node frontend/e2e/library_rethink.mjs http://127.0.0.1:5312
import { chromium } from "playwright-core";

const base = process.argv[2] || "http://127.0.0.1:5098";
const L = {
  ru: { locale: "ru-RU", heading: "Материалы", list: "Список", graph: "Граф", notes: "Заметки", files: "Файлы",
        need: "Скачайте модель индекса", sub: /1 встреча · 3 заметки/, notesOf: "Заметки · ", whispers: "Шёпоты",
        filesEmpty: "Файлов пока нет", meeting: "Созвон с дилером", note: "Регламент", mynotes: "Уточнить VIN у дилера до среды",
        whisper: "Позвонить дилеру в пятницу" },
  en: { locale: "en-US", heading: "Library", list: "List", graph: "Graph", notes: "Notes", files: "Files",
        need: "Download the index model", sub: /1 meeting · 3 notes/, notesOf: "Notes · ", whispers: "Whispers",
        filesEmpty: "No files yet", meeting: "Dealer call", note: "Policy", mynotes: "Check the VIN with the dealer by Wednesday",
        whisper: "Call the dealer on Friday" },
};
const VTT = "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\n<v Анна>Заявка дилера проверяется по регламенту за два часа</v>\n\n" +
            "00:00:05.000 --> 00:00:09.000\n<v Ирина>Дубли заявок дилера ищем по VIN</v>\n";

const browser = await chromium.launch({ channel: "chrome", headless: true });
const errors = [];
for (const [lang, s] of Object.entries(L)) {
  const ctx = await browser.newContext({ locale: s.locale, viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.on("pageerror", e => errors.push(`${lang}: ${e.message}`));
  page.on("response", r => { if (r.status() >= 400) errors.push(`${lang}: ${r.status()} ${r.url()}`); });
  const step = name => console.log(`✓ [${lang}]`, name);
  const json = async (path, init) => {
    const r = await page.request.fetch(base + path, init);
    if (!r.ok()) throw new Error(`${path}: ${r.status()} ${await r.text()}`);
    return r.json();
  };
  const until = async (fn, what, tries = 300) => {
    for (let i = 0; i < tries; i++) { const v = await fn(); if (v) return v; await page.waitForTimeout(100); }
    throw new Error("timed out: " + what);
  };
  const job = id => id && until(async () => {
    const j = await json(`/job/${id}`);
    if (j.status === "error") throw new Error("job failed: " + JSON.stringify(j));
    return j.status === "done" && j;
  }, "job " + id);

  // A project of its own: a meeting with a recap and notes, a pasted text, a whisper.
  const made = await json("/api/projects", { method: "POST", data: { name: `Библиотека ${lang}` } });
  await json(`/api/projects/${made.id}/current`, { method: "POST" });
  await json(`/api/projects/${made.id}/materials`, { method: "POST", data: { title: s.note, text: "Заявка дилера проверяется за два часа." } });
  const res = await page.request.post(base + "/transcribe", {
    multipart: { project_id: made.id, audio: { name: `${s.meeting}.vtt`, mimeType: "text/vtt", buffer: Buffer.from(VTT) } } });
  if (!res.ok()) throw new Error("could not import the meeting: " + res.status());
  const sid = (await res.json()).source_id;
  await until(async () => (await json(`/api/sources/${sid}`)).status === "ready", "the meeting gets ready");
  await job((await json(`/api/sources/${sid}/recap`, { method: "POST", data: { style: "brief" } })).job_id);
  await json(`/api/sources/${sid}/notes`, { method: "PUT", data: { text: s.mynotes } });
  await json("/api/whispers", { method: "POST", data: { transcript: s.whisper,
    items: [{ kind: "note", title: s.whisper, text: s.whisper, project_id: made.id }] } });
  const pasted = (await json(`/api/projects/${made.id}/materials?kind=note`)).materials.find(m => m.shown_as === "note");

  // 1. The list is the default view; the sub-header counts by kind.
  await page.goto(base + "/#/library");
  await page.getByRole("heading", { name: s.heading, exact: true }).waitFor();
  await page.locator(".ftable").waitFor();
  if (await page.getByRole("button", { name: s.list, exact: true }).getAttribute("aria-pressed") !== "true")
    throw new Error("the list is not the default view");
  await until(async () => s.sub.test(await page.locator(".screen-sub").innerText()), "the sub-header counts by kind");
  step("the library opens in the list; the sub-header counts meetings and notes");

  // 2. Граф without the index model: the list stays, with the banner offering the model.
  const GRAPH = /\/materials\/graph\b/;
  await page.route(GRAPH, r => r.fulfill({ json: { nodes: [], edges: [], truncated: false, indexed: 0,
                                                                  available: false, model: "x", label: "x", size: 1000 } }));
  await page.reload();
  await page.locator(".ftable").waitFor();
  await page.getByRole("button", { name: s.graph, exact: true }).click();
  await page.locator(".gbanner .needmodel", { hasText: s.need }).waitFor();
  if (!(await page.locator(".ftable").isVisible()) || await page.locator(".graph").count())
    throw new Error("Граф without the index should keep the list");
  step("Граф without the index model shows the list and the banner");
  await page.unroute(GRAPH);
  await page.getByRole("button", { name: s.list, exact: true }).click();

  // 3. Все материалы: the meeting once, with the pencil mark; its panel shows the recap and the notes.
  await page.reload();
  const mrow = page.locator(`.ftable tr[data-id="${sid}"]`);
  await mrow.waitFor();
  if (await page.locator(`.ftable tr[data-id="${sid}"]`).count() !== 1) throw new Error("the meeting is listed more than once");
  if (!(await mrow.locator(".nmark").count())) throw new Error("the meeting row has no pencil mark");
  await mrow.locator("td").nth(2).click();
  const panel = page.locator("aside.panel");
  await panel.locator(".recap-part .doc", { hasText: "recap brief" }).waitFor();
  await panel.locator(".notes-part .doc", { hasText: s.mynotes }).waitFor();
  step("Все материалы: the meeting has the pencil mark; its panel shows the recap and the notes");

  // 4. A double-click opens the meeting; Enter on a pasted text opens it.
  await mrow.locator("td").nth(2).dblclick();
  await page.waitForURL(new RegExp(`#/meeting/${sid}$`));
  step("a double-click on the meeting row opens the meeting");
  await page.goto(base + "/#/library");
  const prow = page.locator(`.ftable tr[data-id="${pasted.id}"]`);
  await prow.waitFor();
  await prow.focus();
  await page.keyboard.press("Enter");
  await page.locator(".sheet.read .readtext", { hasText: "два часа" }).waitFor();
  await page.locator(".sheet.read .acts .btn").click();
  await page.locator(".sheet.read").waitFor({ state: "detached" });
  step("Enter on a pasted text opens it");

  // 5. Заметки: the meeting's notes and the Шёпоты row; the notes row's panel and its title opening the Заметки.
  await page.locator(".tree .node", { hasText: s.notes }).click();
  const nrow = page.locator(`.ftable tr[data-id="${sid}"][data-face="notes"]`);
  await nrow.waitFor();
  if (!(await nrow.innerText()).includes(s.notesOf + s.meeting)) throw new Error("the notes row is not titled " + s.notesOf);
  if (!(await nrow.locator(".fico.notes").count())) throw new Error("the notes row has no pencil badge");
  const wrow = page.locator('.ftable tr[data-face="whispers"]');
  await wrow.waitFor();
  if (!(await wrow.innerText()).includes(s.whispers)) throw new Error("no Шёпоты row");
  if (await page.locator(".ftable tbody tr").count() !== 3) throw new Error("Заметки should list the notes, the whispers and the text");
  if ((await page.locator(".tree .node", { hasText: s.notes }).locator(".n").innerText()).trim() !== "3") throw new Error("Заметки should count 3");
  await nrow.locator("td").nth(2).click();
  await panel.locator(".panel-head h2", { hasText: s.notesOf + s.meeting }).waitFor();
  await panel.locator(".notes-part .doc", { hasText: s.mynotes }).waitFor();
  await wrow.locator("td").nth(2).click();
  await panel.locator(".wlist li", { hasText: s.whisper }).waitFor();
  step("Заметки lists the meeting's notes and the Шёпоты row; the panels show the notes and the whispers");
  await nrow.locator(".ftitle").click();
  await page.waitForURL(new RegExp(`#/meeting/${sid}/notes$`));
  await page.locator(".notes-card.flash").waitFor();
  await until(() => page.evaluate(() => document.activeElement?.matches(".notes-card textarea")), "the notes get the cursor");
  step("the notes row's title opens the meeting at its Заметки");

  // 6. A double-click on Шёпоты opens Шепнуть; the library refuses to delete them.
  await page.goto(base + "/#/library");
  await page.locator(".tree .node", { hasText: s.notes }).click();
  await page.locator('.ftable tr[data-face="whispers"]').dblclick();
  await page.waitForURL(/#\/whisper$/);
  const ws = (await json(`/api/projects/${made.id}/materials?kind=note`)).materials.find(m => m.shown_as === "whispers");
  const del = await page.request.delete(`${base}/api/materials/${ws.id}`);
  if (del.status() !== 400) throw new Error("DELETE of the whispers row should be refused, got " + del.status());
  errors.splice(0, errors.length, ...errors.filter(e => !e.includes(`/api/materials/${ws.id}`)));
  step("a double-click on Шёпоты opens Шепнуть; the library refuses to delete them");

  // 7. An empty kind says where its things come from.
  await page.goto(base + "/#/library");
  await page.locator(".tree .node", { hasText: s.files }).click();
  await page.locator(".files .empty", { hasText: s.filesEmpty }).getByRole("button", { name: s.files }).waitFor();
  step("Файлы, empty, offers its add button");
  await ctx.close();
}
await browser.close();
if (errors.length) { console.error("errors:\n" + errors.join("\n")); process.exit(1); }
console.log("library_rethink: all checks passed");
