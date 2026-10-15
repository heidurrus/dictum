// Meetings in Материалы (5.0.9): the Встречи kind is empty with its hint until a meeting is transcribed; then the
// meeting is listed with the microphone badge, its panel shows the recap and "резюме", Открыть встречу goes to the
// meeting, a label is created and assigned to it, the in-context switch persists, the graph has its node, Удалить is
// not offered, and the meeting page shows the label chip and "Показать в Материалах" lands back on it.
// Runs once per interface language.
// Run: DICTUM_DATA_DIR=$(mktemp -d) python frontend/e2e/fake_llm_server.py 5312 & node frontend/e2e/library_meetings.mjs http://127.0.0.1:5312
import { chromium } from "playwright-core";

const base = process.argv[2] || "http://127.0.0.1:5098";
const L = {
  ru: { locale: "ru-RU", heading: "Материалы", kind: "Встречи", empty: "Распознанные встречи появляются здесь сами",
        list: "Список", graph: "Граф", from: "резюме", open: "Открыть встречу", newLabel: "Создать метку", labelPh: "Название",
        createAssign: "Создать и назначить", more: "Ещё", del: "Удалить", reindex: "Переиндексировать",
        inLibrary: "Показать в Материалах", count: /\d+ материал/, meeting: "Созвон с дилером", label: "дилеры" },
  en: { locale: "en-US", heading: "Library", kind: "Meetings", empty: "Transcribed meetings show up here by themselves",
        list: "List", graph: "Graph", from: "recap", open: "Open meeting", newLabel: "New label", labelPh: "Name",
        createAssign: "Create and assign", more: "More", del: "Delete", reindex: "Reindex",
        inLibrary: "Show in Library", count: /\d+ materials?/, meeting: "Dealer call", label: "dealers" },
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

  // A project of its own per language with one pasted note that shares words with the meeting.
  const made = await json("/api/projects", { method: "POST", data: { name: `Встречи в материалах ${lang}` } });
  await json(`/api/projects/${made.id}/current`, { method: "POST" });
  await json(`/api/projects/${made.id}/materials`, { method: "POST",
    data: { title: "Регламент", text: "Заявка дилера проверяется по регламенту. Дубли заявок дилера ищем по VIN." } });

  await page.goto(base + "/#/library");
  await page.getByRole("heading", { name: s.heading, exact: true }).waitFor();
  await page.getByRole("button", { name: s.list, exact: true }).click();
  const kindBtn = page.locator(".tree .node", { hasText: s.kind });
  await kindBtn.click();
  await page.locator(".files .empty", { hasText: s.empty }).waitFor();
  if ((await kindBtn.locator(".n").innerText()).trim() !== "0") throw new Error("the Встречи kind should count 0");
  step("the Встречи kind is empty with its hint before any meeting is transcribed");

  // A meeting is imported, gets a recap (the fake model), and the index runs.
  const res = await page.request.post(base + "/transcribe", {
    multipart: { project_id: made.id, audio: { name: `${s.meeting}.vtt`, mimeType: "text/vtt", buffer: Buffer.from(VTT) } } });
  if (!res.ok()) throw new Error("could not import the meeting: " + res.status());
  const sid = (await res.json()).source_id;
  await until(async () => (await json(`/api/sources/${sid}`)).status === "ready", "the meeting gets ready");
  await job((await json(`/api/sources/${sid}/recap`, { method: "POST", data: { style: "brief" } })).job_id);
  await job((await json(`/api/projects/${made.id}/index`, { method: "POST", data: {} })).job_id);

  await page.reload();
  await page.getByRole("heading", { name: s.heading, exact: true }).waitFor();
  await page.getByRole("button", { name: s.list, exact: true }).click();
  await kindBtn.click();
  const row = page.locator(`.ftable tr[data-id="${sid}"]`);
  await row.waitFor();
  if (!(await row.locator(".fico.meeting svg").count())) throw new Error("the meeting row has no microphone badge");
  if ((await kindBtn.locator(".n").innerText()).trim() !== "1") throw new Error("the Встречи kind should count 1");
  if (await page.locator(".ftable tbody tr").count() !== 1) throw new Error("the Встречи kind should list only the meeting");
  if (!s.count.test(await page.locator(".screen-sub").innerText())) throw new Error("the sub-header has no count");
  if (!(await page.locator(".screen-sub").innerText()).match(/\d+/)[0].startsWith("2")) throw new Error("the count should include the meeting");
  step("the meeting is listed under Встречи with the microphone badge; the page count includes it");

  await row.click();
  const panel = page.locator("aside.panel");
  await panel.locator(".panel-head h2", { hasText: s.meeting }).waitFor();
  await panel.locator(".panel-head .meta", { hasText: s.from }).waitFor();
  await panel.locator(".doc", { hasText: "recap brief" }).waitFor();
  step("the panel shows the recap and says it carries the recap");

  // Ещё: Переиндексировать, never Удалить or Извлечь.
  await panel.getByRole("button", { name: s.more }).click();
  await page.locator(".menu").getByText(s.reindex, { exact: true }).waitFor();
  if (await page.locator(".menu").getByText(s.del, { exact: true }).count()) throw new Error("a meeting offers Удалить in the library");
  await page.keyboard.press("Escape");
  step("Ещё offers Переиндексировать and no Удалить for a meeting");

  // A label made on the meeting is assigned to it.
  await page.getByRole("button", { name: s.newLabel }).click();
  await page.getByPlaceholder(s.labelPh, { exact: true }).fill(s.label);
  await page.getByRole("button", { name: s.createAssign }).click();
  await panel.locator(`.ltag[data-label="${s.label}"]`).waitFor();
  await row.locator(".ltag", { hasText: s.label }).waitFor();
  step("a label is created on the meeting and assigned to it");

  // The in-context switch persists.
  const sw = panel.locator("input.switch");
  if (!(await sw.isChecked())) throw new Error("a meeting starts in context");
  await sw.uncheck();
  await until(async () => (await json(`/api/materials/${sid}`)).in_context === false, "in_context saved");
  await page.reload();
  await page.locator(`.ftable tr[data-id="${sid}"]`).waitFor();
  await page.locator(`.ftable tr[data-id="${sid}"]`).click();
  if (await page.locator("aside.panel input.switch").isChecked()) throw new Error("the switch did not persist");
  await page.locator("aside.panel input.switch").check();
  await until(async () => (await json(`/api/materials/${sid}`)).in_context === true, "in_context back on");
  step("the in-context switch persists across a reload");

  // The graph has the meeting's node with the microphone.
  await page.getByRole("button", { name: s.graph, exact: true }).click();
  const gnode = page.locator(`.graph g.gnode[data-id="${sid}"]`);
  await gnode.waitFor();
  if (!(await gnode.locator(".mic").count())) throw new Error("the meeting node has no microphone");
  step("the graph has the meeting's node");

  // Открыть встречу → the meeting page: the label chip; Ещё → Показать в Материалах lands on it.
  await page.getByRole("button", { name: s.list, exact: true }).click();
  await panel.getByRole("button", { name: s.open }).click();
  await page.waitForURL(new RegExp(`#/meeting/${sid}`));
  await page.locator(".mlabels .ltag", { hasText: s.label }).waitFor();
  step("Открыть встречу goes to the meeting, which shows its label chip");
  await page.locator(".tb-actions").getByRole("button", { name: s.more }).first().click();
  await page.locator(".menu").getByText(s.inLibrary, { exact: true }).click();
  await page.waitForURL(new RegExp(`#/library/${sid}`));
  await page.locator("aside.panel .panel-head h2", { hasText: s.meeting }).waitFor();
  step("Показать в Материалах lands on the meeting in the library");

  // The library refuses to delete it; deleting the meeting in Встречи hides it (the page is closed first, so its
  // panel does not ask for a meeting that is gone).
  await page.goto("about:blank");
  const del = await page.request.delete(`${base}/api/materials/${sid}`);
  if (del.status() !== 400) throw new Error("DELETE of a meeting material should be refused, got " + del.status());
  errors.splice(0, errors.length, ...errors.filter(e => !e.includes(`/api/materials/${sid}`)));
  await json(`/api/sources/${sid}`, { method: "DELETE" });
  const left = await json(`/api/projects/${made.id}/materials`);
  if (left.materials.some(m => m.id === sid)) throw new Error("a deleted meeting is still in the library");
  await json(`/api/sources/${sid}/restore`, { method: "POST" });
  step("the library refuses to delete the meeting; deleting it in Встречи hides it");
  await ctx.close();
}
await browser.close();
if (errors.length) { console.error("errors:\n" + errors.join("\n")); process.exit(1); }
console.log("library_meetings: all checks passed");
