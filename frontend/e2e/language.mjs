// Meeting language (6.0): GigaAM v4 alone understands Russian and English, so nothing asks about a language. Once
// Multilingual v2 is downloaded in Settings → Модели, the record and import panels offer "Other languages", the project
// keeps the pick, and recording, import and transcribing again carry that model; deleting the model takes the choice away.
// Runs once per interface language, each on a project of its own.
// Run: FAKE_RECORDER=1 DICTUM_DATA_DIR=$(mktemp -d) python frontend/e2e/fake_llm_server.py 5321 &
//      node frontend/e2e/language.mjs http://127.0.0.1:5321
import { chromium } from "playwright-core";

const base = process.argv[2] || "http://127.0.0.1:5098";
const L = {
  ru: { locale: "ru-RU", heading: "Встречи", consent: "Да, записывать", stop: "Завершить и расшифровать", more: "Ещё",
        multi: "Другие языки", again: "Распознать заново", download: "Скачать", remove: "Удалить модель" },
  en: { locale: "en-US", heading: "Meetings", consent: "Yes, record", stop: "Stop and transcribe", more: "More",
        multi: "Other languages", again: "Transcribe again", download: "Download", remove: "Delete the model" },
};
const V4 = "v4_rnnt", MULTI = "multilingual_v2_rnnt";

const browser = await chromium.launch({ channel: "chrome", headless: true });
const errors = [];
for (const [lang, s] of Object.entries(L)) {
  const ctx = await browser.newContext({ locale: s.locale, viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.on("dialog", d => d.accept());
  page.on("pageerror", e => errors.push(`${lang}: ${e.message}`));
  page.on("response", r => { if (r.status() >= 400) errors.push(`${lang}: ${r.status()} ${r.url()}`); });
  const step = name => console.log(`✓ [${lang}]`, name);
  const req = ctx.request;
  const json = async path => (await req.get(base + path)).json();
  const until = async (fn, what) => {
    for (let i = 0; i < 150; i++) { if (await fn()) return; await page.waitForTimeout(100); }
    throw new Error("timed out: " + what);
  };
  const installed = async id => (await json("/api/asr/models")).models.find(m => m.id === id).installed;
  const project = async id => (await json("/api/projects")).projects.find(p => p.id === id);
  const pop = page.locator(".rec-pop");

  const made = await (await req.post(base + "/api/projects", { data: { name: `Языки ${lang}` } })).json();
  await req.post(`${base}/api/projects/${made.id}/current`);

  // The default model only.
  await page.goto(base + "/#/settings/models");
  if (!await installed(V4)) {
    await page.locator(`.asr-card[data-model="${V4}"]`).getByRole("button", { name: s.download }).click();
    await until(() => installed(V4), "v4 downloaded");
  }
  await page.goto(base + "/#/meetings");
  await page.getByRole("heading", { name: s.heading, exact: true }).waitFor();
  await page.locator(".rec-wrap .chev").click();
  await pop.locator(".rp-start").waitFor();
  if (await page.locator(".ml").count()) throw new Error("a language is asked with one model");
  step("with v4 alone nothing asks about a language");

  // The second model brings the choice.
  await page.goto(base + "/#/settings/models");
  const card = page.locator(`.asr-card[data-model="${MULTI}"]`);
  await card.getByRole("button", { name: s.download }).click();
  await card.getByRole("button", { name: s.remove }).waitFor({ timeout: 10000 });
  await page.goto(base + "/#/meetings");
  await page.locator(".rec-wrap .chev").click();
  await pop.locator('.ml button[data-lang="ru"][aria-pressed="true"]').waitFor();
  await pop.getByRole("button", { name: s.multi, exact: true }).click();
  await until(async () => (await project(made.id)).asr_lang === "multi", "the project keeps the language");
  step("Multilingual v2 downloaded: the panel offers it and the project keeps the pick");

  const started = page.waitForRequest(r => r.url().endsWith("/desktop-record/start") && r.method() === "POST");
  await pop.locator(".rp-start").click();
  await page.getByRole("button", { name: s.consent }).click();
  if ((await started).postDataJSON().model !== MULTI) throw new Error("start carried " + (await started).postData());
  await page.waitForURL(/#\/meeting\/[0-9a-f-]+$/, { timeout: 5000 });
  const id = page.url().split("/").pop();
  await page.waitForTimeout(1500);                                   // some audio first
  const stopped = page.waitForRequest(r => r.url().endsWith("/desktop-record/stop"));
  await page.locator(".audio-pill").getByRole("button", { name: s.stop, exact: true }).click();
  if ((await stopped).postDataJSON().model !== MULTI) throw new Error("stop carried " + (await stopped).postData());
  await until(async () => (await json(`/api/sources/${id}`)).status === "ready", "the meeting is transcribed");
  if ((await json(`/api/sources/${id}`)).asr_model !== MULTI) throw new Error("the meeting does not remember its model");
  step("recording carries the model and the meeting remembers it");

  // Transcribe again in the other language.
  await page.reload();
  await page.locator(".screen-head").getByRole("button", { name: s.more, exact: true }).click();
  const again = page.waitForRequest(r => r.url().includes(`/api/sources/${id}/transcribe`));
  await page.getByRole("menuitem", { name: s.again }).first().click();
  if ((await again).postDataJSON().model !== V4) throw new Error("again carried " + (await again).postData());
  step("Распознать заново offers both languages");

  // Import: the same row, preselected; the upload carries the model.
  await page.goto(base + "/#/meetings");
  await page.locator(".imp-wrap .ichev").click();
  const imp = page.locator(".imp-pop");
  await imp.locator('.ml button[data-lang="multi"][aria-pressed="true"]').waitFor();
  const chooser = page.waitForEvent("filechooser");
  await imp.locator(".rp-start").click();
  const uploaded = page.waitForRequest(r => new URL(r.url()).pathname === "/transcribe");
  const wav = Buffer.alloc(44 + 3200);
  wav.write("RIFF", 0); wav.writeUInt32LE(36 + 3200, 4); wav.write("WAVEfmt ", 8); wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22); wav.writeUInt32LE(16000, 24); wav.writeUInt32LE(32000, 28);
  wav.writeUInt16LE(2, 32); wav.writeUInt16LE(16, 34); wav.write("data", 36); wav.writeUInt32LE(3200, 40);
  await (await chooser).setFiles({ name: `Call ${lang}.wav`, mimeType: "audio/wav", buffer: wav });
  const { source_id: imported } = await (await (await uploaded).response()).json();
  if ((await json(`/api/sources/${imported}`)).asr_model !== MULTI) throw new Error("the import used another model");
  step("import carries it too");

  // Deleting the second model takes the choice away.
  await page.goto(base + "/#/settings/models");
  await card.getByRole("button", { name: s.remove }).click();
  await until(async () => !await installed(MULTI), "the model is deleted");
  await page.goto(base + "/#/meetings");
  await page.locator(".rec-wrap .chev").click();
  await pop.locator(".rp-start").waitFor();
  if (await page.locator(".ml").count()) throw new Error("the language is still asked");
  step("without it the choice is gone");
  await ctx.close();
}
await browser.close();
if (errors.length) { console.error(errors.join("\n")); process.exit(1); }
console.log("language: all checks passed");
