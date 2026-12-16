// Verify docs/walkthroughs.yaml in a real browser, read-only: log in once, open each step's URL,
// check that the step's `check` strings appear on the page, and save a screenshot.
//
//   cd tools/ui-verify && npm install && npx playwright install chromium
//   node verify.mjs                 # all UCs
//   node verify.mjs uc4 uc13        # selected UCs
//   HEADED=1 node verify.mjs uc4    # watch it
//
// Login: OpenShift OAuth -> identity provider (default "rhbk", a Keycloak realm). Credentials come from
// <repo>/.env.ui-login (UI_USER, UI_PASSWORD; git-ignored) and are never printed or written anywhere.
// Outputs: docs/walkthrough-shots/<uc>-<n>.png and results/ui-verify.json (both git-ignored).
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import YAML from "yaml";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SHOTS = path.join(ROOT, "docs/walkthrough-shots");
const OUT = path.join(ROOT, "results/ui-verify.json");
const IDP = process.env.UI_IDP || "rhbk";

function readEnvFile(p) {
  const out = {};
  if (!fs.existsSync(p)) return out;
  for (const line of fs.readFileSync(p, "utf8").split("\n")) {
    const m = line.match(/^(?:export\s+)?([A-Z0-9_]+)="?([^"\n]*)"?\s*$/);
    if (m) out[m[1]] = m[2];
  }
  return out;
}

// ${VAR} values: lab defaults, then cluster facts written by common/detect-cluster.sh.
const VARS = {
  NS_PLATFORM: "ai-platform", NS_MODELS: "ai-models", NS_DATA: "ai-data", NS_AGENTS: "ai-agents",
  NS_GUARDRAILS: "ai-guardrails", NS_EVAL: "ai-eval", NS_TRAINING: "ai-training", NS_PROD: "ai-prod",
  MODEL_NAME: "granite-3-1-8b-instruct",
  ...readEnvFile(path.join(ROOT, "common/env.local.sh")),
};
const resolve = (s) => (s || "").replace(/\$\{([A-Z0-9_]+)\}/g, (_, k) => VARS[k] ?? `\${${k}}`);

const login = readEnvFile(path.join(ROOT, ".env.ui-login"));
if (!login.UI_USER || !login.UI_PASSWORD) {
  console.error("Create .env.ui-login at the repo root with UI_USER= and UI_PASSWORD= (git-ignored).");
  process.exit(2);
}

async function oauthLogin(page) {
  // Poll until we are back on a non-login host. Handles: IdP chooser (oauth-openshift), Keycloak form
  // (sso.<apps>), the OAuth consent page, Grafana's own form and the Jaeger oauth-proxy start page.
  // Forms render a moment after the page loads, so never conclude "not a login page" on the first look.
  const isLoginHost = (u) => /oauth-openshift|^https:\/\/sso\.|\/oauth\/(start|callback)|\/auth\/(login|callback)|\/login(\?|$)/.test(u);
  let last = "", stable = 0;
  for (let i = 0; i < 40; i++) {
    await page.waitForTimeout(1000);
    const url = page.url();
    stable = url === last ? stable + 1 : 0;
    last = url;
    // Keycloak (rhbk) form: only on the SSO host, never on an app's own login (e.g. ZenML).
    const user = page.locator('input[name="username"], #username');
    if (/^https:\/\/sso\./.test(url) && (await user.count())) {
      await user.first().fill(login.UI_USER);
      await page.locator('input[name="password"], #password').first().fill(login.UI_PASSWORD);
      await page.locator('#kc-login, button[type="submit"], input[type="submit"]').first().click();
      continue;
    }
    const gUser = page.locator('input[name="user"]');
    if (/grafana/.test(url) && (await gUser.count())) {
      await gUser.fill("admin");
      await page.locator('input[name="password"]').fill(process.env.GRAFANA_PASSWORD || "change-me-grafana");
      await page.locator('button[type="submit"]').first().click();
      continue;
    }
    // oauth-proxy (Jaeger UI) serves its "Log in with OpenShift" page at the requested URL itself.
    const proxy = page.getByRole("button", { name: /log in with openshift/i });
    if (await proxy.count()) { await proxy.first().click().catch(() => {}); continue; }
    if (!isLoginHost(url)) {
      if (stable >= 3) return;   // same non-login URL for 3 s: apps that redirect to OAuth after loading have had time to
      continue;
    }
    // Only on login hosts: IdP chooser link, oauth-proxy start button, consent button.
    for (const [role, name] of [["link", new RegExp(IDP, "i")], ["button", /log in with openshift/i],
                                ["button", /allow selected permissions/i]]) {
      const el = page.getByRole(role, { name });
      if (await el.count()) { await el.first().click().catch(() => {}); break; }
    }
  }
}

async function pageText(page) {
  // Text of the main document plus same-origin iframes (console plugins render in the main DOM).
  // Some pages re-navigate once while loading ("Execution context was destroyed"): wait and retry.
  let text = "";
  for (let a = 0; a < 5; a++) {
    try { text = await page.evaluate(() => document.body ? document.body.innerText : ""); break; }
    catch (e) { await page.waitForLoadState("load").catch(() => {}); await page.waitForTimeout(1500); }
  }
  for (const f of page.frames()) {
    if (f === page.mainFrame()) continue;
    try { text += "\n" + (await f.evaluate(() => document.body ? document.body.innerText : "")); } catch {}
  }
  return text;
}

// --discover: log in and dump the navigation (labels + hrefs) of the OpenShift AI dashboard and console,
// so walkthrough click-paths use the real menu names of this version. Writes results/ui-nav.json.
if (process.argv.includes("--discover")) {
  const b = await chromium.launch({ headless: !process.env.HEADED, channel: "chromium", args: ["--disable-dev-shm-usage", "--disable-gpu"] });
  const ctx = await b.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 } });
  const pg = await ctx.newPage();
  const targets = {
    dashboard: resolve("https://data-science-gateway.${APPS_DOMAIN}/"),
    console: resolve("https://console-openshift-console.${APPS_DOMAIN}/"),
  };
  const nav = {};
  for (const [name, url] of Object.entries(targets)) {
    pg.on("close", () => console.log("  [page closed]"));
    pg.on("crash", () => console.log("  [page crashed]"));
    pg.on("framenavigated", (f) => { if (f === pg.mainFrame()) console.log("  [nav]", f.url().slice(0, 90)); });
    b.on("disconnected", () => console.log("  [browser disconnected]"));
    console.log(`${name}: goto`);
    await pg.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
    console.log(`${name}: login (at ${new URL(pg.url()).host})`);
    await oauthLogin(pg);
    console.log(`${name}: after login at ${new URL(pg.url()).host}${new URL(pg.url()).pathname}`);
    await pg.waitForLoadState("networkidle", { timeout: 30000 }).catch(() => {});
    await pg.waitForTimeout(4000);
    // Expand collapsed nav groups so nested links are rendered.
    for (const btn of await pg.locator("nav button[aria-expanded='false']").all()) { await btn.click().catch(() => {}); }
    await pg.waitForTimeout(1500);
    nav[name] = await pg.evaluate(() => [...document.querySelectorAll("nav a[href]")]
      .map((a) => ({ label: a.innerText.trim().replace(/\s+/g, " "), href: a.getAttribute("href") }))
      .filter((x) => x.label));
    await pg.screenshot({ path: path.join(SHOTS, `_nav-${name}.png`) });
    console.log(`${name}: ${nav[name].length} nav links (final url ${pg.url().split("?")[0]})`);
  }
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(path.join(ROOT, "results/ui-nav.json"), JSON.stringify(nav, null, 1));
  await b.close();
  process.exit(0);
}

const wanted = new Set(process.argv.slice(2).filter((a) => !a.startsWith("--")).map((s) => s.toLowerCase()));
const doc = YAML.parse(fs.readFileSync(path.join(ROOT, "docs/walkthroughs.yaml"), "utf8"));
fs.mkdirSync(SHOTS, { recursive: true });
fs.mkdirSync(path.dirname(OUT), { recursive: true });
const previous = fs.existsSync(OUT) ? JSON.parse(fs.readFileSync(OUT, "utf8")) : {};

const browser = await chromium.launch({ headless: !process.env.HEADED, channel: "chromium", args: ["--disable-dev-shm-usage", "--disable-gpu"] });
const context = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const results = { ...previous };

// Navigation that survives late client-side redirects (the console finishes its OAuth callback with a
// JS redirect a moment later, which interrupts the next page.goto).
async function go(url) {
  for (let a = 0; a < 3; a++) {
    try { await page.goto(url, { waitUntil: "load", timeout: 60000 }); return; }
    catch (e) { if (!/interrupted by another navigation|ERR_ABORTED/.test(String(e))) throw e; await page.waitForTimeout(3000); }
  }
}

// Warm-up: sign in once per site (console, dashboard, Jaeger, Grafana ...) at its root and let it settle.
{
  const origins = new Set();
  for (const [uc, entry] of Object.entries(doc)) {
    if (wanted.size && !wanted.has(uc)) continue;
    for (const st of entry.steps || []) if (st.url && st.verify !== false) origins.add(new URL(resolve(st.url)).origin);
  }
  for (const o of origins) {
    await go(o + "/").catch(() => {});
    await oauthLogin(page);
    await page.waitForLoadState("networkidle", { timeout: 30000 }).catch(() => {});
    await page.waitForTimeout(3000);
    console.log(`signed in: ${new URL(o).host.split(".")[0]}`);
  }
}
let pass = 0, fail = 0, skipped = 0;

for (const [uc, entry] of Object.entries(doc)) {
  if (wanted.size && !wanted.has(uc)) continue;
  const steps = entry.steps || [];
  results[uc] = [];
  for (let i = 0; i < steps.length; i++) {
    const st = steps[i];
    const rec = { n: i + 1, where: st.where, url: st.url || "", status: "skipped", missing: [], shot: "" };
    if (!st.url || st.verify === false) { results[uc].push(rec); skipped++; continue; }
    const url = resolve(st.url);
    try {
      await go(url);
      await oauthLogin(page);
      if (new URL(page.url()).pathname !== new URL(url).pathname) await go(url);
      await page.waitForLoadState("networkidle", { timeout: 30000 }).catch(() => {});
      // SPAs render after network idle; poll for the checks for up to 25 s.
      const checks = (st.check || []).map(resolve);
      let missing = checks;
      for (let t = 0; t < 25 && missing.length; t++) {
        const text = (await pageText(page)).toLowerCase();
        missing = checks.filter((c) => !text.includes(c.toLowerCase()));
        if (missing.length) await page.waitForTimeout(1000);
      }
      // Dismiss first-visit dialogs (dashboard "Welcome to OpenShift AI" tour, console guided tour).
      for (const name of [/^close$/i, /^skip tour$/i]) {
        const d = page.getByRole("dialog").getByRole("button", { name });
        if (await d.count()) { await d.first().click().catch(() => {}); await page.waitForTimeout(800); }
      }
      const shot = `${uc}-${i + 1}.png`;
      await page.screenshot({ path: path.join(SHOTS, shot), fullPage: false });
      rec.shot = shot;
      rec.final_url = page.url();
      rec.missing = missing;
      rec.status = missing.length ? "fail" : "pass";
      missing.length ? fail++ : pass++;
    } catch (e) {
      rec.status = "error"; rec.error = String(e.message || e).split("\n")[0]; fail++;
    }
    results[uc].push(rec);
    console.log(`${rec.status.padEnd(7)} ${uc} step ${i + 1} ${st.where}${rec.missing.length ? "  missing: " + rec.missing.join(" | ") : ""}${rec.error ? "  " + rec.error : ""}`);
  }
}
await browser.close();
fs.writeFileSync(OUT, JSON.stringify(results, null, 1));
console.log(`\npass ${pass}  fail ${fail}  no-url ${skipped}  -> ${path.relative(ROOT, OUT)}`);
process.exit(fail ? 1 : 0);
