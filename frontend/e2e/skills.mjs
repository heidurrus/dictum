// The Skills screen: the built-in recap and whisper prompts, a copy of one's own, history, use in a project, export and
// import. The recap really uses the copy. Run: DICTUM_DATA_DIR=$(mktemp -d) python frontend/e2e/fake_llm_server.py 5312 &
//      node frontend/e2e/skills.mjs http://127.0.0.1:5312
import { chromium } from "playwright-core";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const base = process.argv[2] || "http://127.0.0.1:5098";
const dir = mkdtempSync(join(tmpdir(), "dictum-"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ locale: "ru-RU", viewport: { width: 1280, height: 900 }, acceptDownloads: true });
page.on("dialog", d => d.accept());
const errors = [];
page.on("pageerror", e => errors.push(e.message));
page.on("response", r => { if (r.status() >= 400) errors.push(`${r.status()} ${r.url()}`); });
const step = (name) => console.log("✓", name);
const list = page.locator(".list");

await page.goto(base + "/#/settings");
await page.locator(".setnav").getByRole("button", { name: "Скиллы" }).click();
await page.waitForURL(/#\/skills$/);
await list.getByRole("button", { name: /Резюме встречи: кратко/ }).waitFor();
if (await list.locator(".item").count() !== 5) throw new Error("skills: " + await list.innerText());
await list.getByRole("button", { name: /Резюме встречи: действия/ }).click();
await page.getByText("Встроенный скилл нельзя менять").waitFor();
step("Settings → Скиллы: five built-in skills, read-only");

await page.locator(".screen-head").getByRole("button", { name: "Сделать копию" }).click();
await page.getByText("Копия создана").waitFor();
await page.locator(".title-input").fill("Только мои дела");
await page.locator("#sk-instr").fill("You list the outcomes of a meeting. Only what I have to do.");
await page.getByText("Есть несохранённые изменения").waitFor();
await page.keyboard.press(process.platform === "darwin" ? "Meta+s" : "Control+s");
await page.getByText(/Сохранено \(версия \d\)/).waitFor();
await list.getByRole("button", { name: /Только мои дела/ }).waitFor();
step("copy, edit, save with ⌘S");

await page.getByRole("tab", { name: /История/ }).click();
await page.locator(".history").getByRole("button", { name: "Показать" }).first().click();
await page.locator(".h-text").getByText("for someone who was in it").waitFor();
step("history shows the previous version");

await page.getByRole("tab", { name: "Использование" }).click();
await page.getByRole("button", { name: "Использовать в этом проекте" }).first().click();
await page.getByText("Используется: выбран специально для этого проекта").first().waitFor();
const stages = (await (await page.request.get(base + "/api/skills")).json()).stages;
if (stages.find(s => s.id === "recap_actions").effective !== "recap-actions-copy") throw new Error("not used in the project");
step("the copy is used in this project");

const [zip] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Экспорт .zip" }).click()]);
const zipPath = join(dir, zip.suggestedFilename());
await zip.saveAs(zipPath);
await page.locator(".screen-head input[type=file]").setInputFiles(zipPath);
await page.getByText(/Скилл «Только мои дела» импортирован/).waitFor();
if (!page.url().endsWith("-2")) throw new Error("imported skill not opened: " + page.url());
step("export .zip and import it back");

await browser.close();
if (errors.length) { console.error("page errors:", errors); process.exit(1); }
console.log("all skills steps passed");
