// Click audit: visit every control-plane route in a real browser, click every non-mutating
// control and report page errors, console errors and unexpected 4xx/5xx.
//
//   python scripts/dev_stack.py --production demo        # in another terminal
//   node scripts/ui_audit.mjs [--base http://127.0.0.1:5177] [--mobile] [--json out.json]
//
// Uses the system Chrome/Edge through playwright-core (devDependency of frontend/); no browser
// download. Buttons whose label looks like a state change are never clicked: this audit is
// read-only and must be safe to point at any local stack.
import { createRequire } from "node:module";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(resolve(here, "../frontend/package.json"));
const { chromium } = require("playwright-core");

const args = process.argv.slice(2);
const flag = (name) => args.includes(name);
const option = (name, fallback) => (args.includes(name) ? args[args.indexOf(name) + 1] : fallback);
const base = option("--base", "http://127.0.0.1:5177").replace(/\/$/, "");
const viewport = flag("--mobile") ? { width: 390, height: 844 } : { width: 1440, height: 900 };
const MUTATING =
  /\b(run|start|stop|cancel|resume|recover|delete|retire|reset|approve|reject|publish|promote|admit|graduate|reconcile|export|pause|submit|create|save|clone|validate|compile|kill|confirm|apply|send|sign out|log ?out)\b/i;
const MAX_CLICKS_PER_ROUTE = 40;

function routesFromContext() {
  const text = readFileSync(resolve(here, "../frontend/src/app/context.ts"), "utf8");
  const parts = text.split(".map(([label, slug])");
  const slugs = (chunk) => [...chunk.matchAll(/\["[^"]+", "([a-z0-9-]+)"\]/g)].map((m) => m[1]);
  return [
    "/production/overview",
    "/search",
    ...slugs(parts[0]).map((s) => `/production/${s}`),
    ...slugs(parts[1]).map((s) => `/research/${s}`),
    ...slugs(parts[2]).map((s) => `/system/${s}`),
  ];
}

function browserPath() {
  const candidates = [
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
  ];
  return process.env.UI_AUDIT_BROWSER || candidates.find((p) => existsSync(p));
}

const executablePath = browserPath();
if (!executablePath) throw new Error("No Chrome/Edge found; set UI_AUDIT_BROWSER.");
const browser = await chromium.launch({ executablePath, headless: true });
const context = await browser.newContext({ viewport });
const report = [];
const blocked = [];
// The crawler clicks real UI: any write to the API is aborted and reported, never sent.
await context.route("**/api/**", (route) => {
  const method = route.request().method();
  if (method === "GET" || method === "HEAD" || method === "OPTIONS") return route.continue();
  blocked.push(`${method} ${new URL(route.request().url()).pathname}`);
  return route.abort();
});

for (const route of routesFromContext()) {
  const page = await context.newPage();
  const problems = [];
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(`console: ${m.text().slice(0, 200)}`);
  });
  page.on("response", (r) => {
    if (r.status() >= 400 && r.url().includes("/api/")) problems.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`);
  });
  let clicked = 0;
  try {
    await page.goto(`${base}${route}`, { waitUntil: "networkidle", timeout: 30000 });
    const buttons = page.locator("main button:visible, main [role=tab]:visible, main tbody tr:visible");
    const total = Math.min(await buttons.count(), MAX_CLICKS_PER_ROUTE);
    for (let i = 0; i < total; i += 1) {
      const target = buttons.nth(i);
      const label = ((await target.innerText().catch(() => "")) || (await target.getAttribute("aria-label").catch(() => "")) || "").trim();
      if (MUTATING.test(label) || !(await target.isEnabled().catch(() => false))) continue;
      await target.click({ timeout: 3000 }).catch(() => undefined);
      clicked += 1;
      await page.waitForTimeout(150);
      if (!page.url().startsWith(base)) await page.goBack();
    }
    if ((await page.locator("main").count()) === 0) problems.push("no <main> rendered");
  } catch (e) {
    problems.push(`navigation: ${String(e.message).split("\n")[0]}`);
  }
  report.push({ route, clicked, problems: [...new Set(problems)] });
  await page.close();
}
await browser.close();

const bad = report.filter((r) => r.problems.length);
for (const r of report) console.log(`${r.problems.length ? "FAIL" : "ok  "} ${r.route} (${r.clicked} clicks)${r.problems.length ? `\n     ${r.problems.join("\n     ")}` : ""}`);
console.log(`\n${report.length} routes, ${bad.length} with problems${flag("--mobile") ? " (390px)" : ""}`);
if (blocked.length) console.log(`BLOCKED writes (aborted): ${[...new Set(blocked)].join(", ")}`);
const out = option("--json", "");
if (out) writeFileSync(out, JSON.stringify(report, null, 2));
process.exit(bad.length ? 1 : 0);
