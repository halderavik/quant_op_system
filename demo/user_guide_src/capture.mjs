// Capture the Quant OS user guide screenshots and the boxes to highlight on each.
//
// Usage (backend on :8000 and frontend on :5173 running):
//   node capture.mjs <out_dir> [shot id ...]
//
// Each shot opens a project, walks a few steps, hides every project that isn't a demo
// project (so no client names appear), takes a screenshot, and records the box of each
// control to highlight. annotate.py draws the numbered highlights from shots.json.
import { mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const require = createRequire(new URL("../../frontend/package.json", import.meta.url));
const { chromium } = require("playwright");
const { SHOTS } = await import("./shots.mjs");

const SAFE_PROJECTS = [
  "Demo – Backup",
  "BrewCo Live Quality Check",
  "Tracker check W1 – Wave 2",
  "Weighting check",
  "To-do panel check",
  "User guide – BrewCo",
  "Business tools check",
];

const [outDir, ...only] = process.argv.slice(2);
mkdirSync(outDir, { recursive: true });
const manifestPath = join(outDir, "shots.json");
const manifest = existsSync(manifestPath) ? JSON.parse(readFileSync(manifestPath, "utf8")) : {};

const browser = await chromium.launch();

async function locate(page, target) {
  if (target.role) return page.getByRole(target.role, { name: target.name, exact: target.exact ?? false }).nth(target.nth ?? 0);
  if (target.text) return page.getByText(target.text, { exact: target.exact ?? false }).nth(target.nth ?? 0);
  if (target.label) return page.getByLabel(target.label, { exact: target.exact ?? false }).nth(target.nth ?? 0);
  if (target.placeholder) return page.getByPlaceholder(target.placeholder).nth(target.nth ?? 0);
  return page.locator(target.css).nth(target.nth ?? 0);
}

async function hideOtherProjects(page) {
  await page.evaluate((safe) => {
    const rail = document.querySelector('[aria-label="Projects"]');
    if (!rail) return;
    // Only project entries (list items); the rail's own buttons stay.
    for (const button of rail.querySelectorAll("li button")) {
      const text = (button.textContent || "").trim();
      if (!safe.includes(text)) button.closest("li").style.display = "none";
    }
    // Any row that names a client study (history lists, survey lists) is hidden too.
    const client = /\b(?:Amazon|Boursin|Groupon|SoFi|ASCAP|If You Care|Prime TURF|AWS|new_test|Northstar Coffee)\b/;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const hits = [];
    while (walker.nextNode()) if (client.test(walker.currentNode.textContent || "")) hits.push(walker.currentNode.parentElement);
    for (const element of hits) {
      const row = element.closest("li, tr, button, [role=row]") || element.parentElement || element;
      row.style.display = "none";
    }
    // The cross-survey quality dashboard lists every tracked survey.
    for (const row of document.querySelectorAll('[aria-label="Surveys"] button, [aria-label="Surveys"] li, [aria-label="Surveys"] tr')) {
      const text = (row.textContent || "").trim();
      if (!safe.some((name) => text.includes(name)) && !/^All surveys/i.test(text)) row.style.display = "none";
    }
  }, SAFE_PROJECTS);
}

async function run(page, step) {
  const [kind, value] = Object.entries(step)[0];
  if (kind === "project") {
    await page.goto("http://localhost:5173/");
    await page.waitForTimeout(1200);
    await page.getByRole("button", { name: value, exact: true }).first().click();
    await page.waitForTimeout(1800);
  } else if (kind === "tab") {
    await page.getByRole("tab", { name: value }).first().click();
  } else if (kind === "card") {
    await page.getByRole("button", { name: value }).first().click();
  } else if (kind === "click") {
    await (await locate(page, value)).click();
  } else if (kind === "fill") {
    await (await locate(page, value.target)).fill(value.text);
  } else if (kind === "upload") {
    await (await locate(page, value.target)).setInputFiles(value.file);
  } else if (kind === "scroll") {
    await (await locate(page, value)).scrollIntoViewIfNeeded();
  } else if (kind === "scrollBy") {
    await page.evaluate(([css, y]) => {
      const box = document.querySelector(css);
      if (box) box.scrollBy(0, y);
    }, value);
  } else if (kind === "key") {
    await page.keyboard.press(value);
  } else if (kind === "theme") {
    await page.emulateMedia({ colorScheme: value });
  } else if (kind === "wait") {
    await page.waitForTimeout(value);
    return;
  }
  await page.waitForTimeout(step.pause ?? 900);
}

for (const shot of SHOTS) {
  if (only.length && !only.includes(shot.id)) continue;
  // Reason: the project list only shows on a wide window, so projects are opened at
  // full width and the window is narrowed afterwards when the shot asks for it.
  const size = shot.viewport ?? { width: 1440, height: 900 };
  const page = await browser.newPage({ viewport: { width: 1440, height: size.height }, deviceScaleFactor: 1.5 });
  try {
    for (const step of shot.steps) await run(page, step);
    if (size.width !== 1440) {
      await page.setViewportSize(size);
      await page.waitForTimeout(800);
    }
    await hideOtherProjects(page);
    await page.waitForTimeout(300);
    // Reason: never ship a screenshot that shows a client name; stop if one is visible.
    const leaked = await page.evaluate(() => {
      const client = /\b(?:Amazon|Boursin|Groupon|SoFi|ASCAP|If You Care|Prime TURF|AWS|new_test|Northstar Coffee)\b/;
      const match = document.body.innerText.match(client);
      return match ? match[0] : "";
    });
    if (leaked) throw new Error(`a client name is visible (${leaked}); not saved`);
    const boxes = [];
    for (const [index, mark] of (shot.marks ?? []).entries()) {
      const locator = await locate(page, mark);
      const box = await locator.boundingBox().catch(() => null);
      if (!box) {
        console.warn(`  ${shot.id}: mark ${index + 1} not found`, JSON.stringify(mark));
        continue;
      }
      const pad = mark.pad ?? 4;
      boxes.push({
        n: index + 1,
        x: box.x - pad,
        y: box.y - pad,
        w: box.width + 2 * pad,
        h: box.height + 2 * pad,
        side: mark.side ?? "left",
      });
    }
    await page.screenshot({ path: join(outDir, `${shot.id}.png`) });
    manifest[shot.id] = { boxes, scale: 1.5 };
    console.log(`ok ${shot.id} (${boxes.length} marks)`);
  } catch (error) {
    console.error(`FAILED ${shot.id}: ${error.message.split("\n")[0]}`);
  } finally {
    await page.close();
  }
}
writeFileSync(manifestPath, JSON.stringify(manifest, null, 2));
await browser.close();
