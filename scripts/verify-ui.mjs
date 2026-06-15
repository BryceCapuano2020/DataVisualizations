/**
 * verify-ui.mjs — Headless browser verification of the DataViz UI.
 *
 * HOW TO RUN:
 *   1. Start the Go API server:
 *        AUTH_TOKEN=testtoken DATABASE=/tmp/dataviz-verify.db go run ./cmd/server
 *   2. Start the Vite dev server:
 *        cd frontend && npm run dev
 *   3. Seed + publish a story (if DB is fresh):
 *        AUTH_TOKEN=testtoken ./scripts/seed.sh
 *   4. Run this script from the PROJECT ROOT:
 *        node scripts/verify-ui.mjs
 *
 * ENV VARS (all optional):
 *   BASE_URL     — frontend URL (default: http://localhost:5173)
 *   ADMIN_TOKEN  — admin token for /review page (default: testtoken)
 *
 * OUTPUT:
 *   screenshots written to verification/ (01-home.png, 02-story.png,
 *   03-review-queue.png, 04-draft-review.png if a draft exists)
 *
 * Playwright is installed as a devDependency in frontend/node_modules.
 * The Chromium binary is cached under ~/Library/Caches/ms-playwright.
 * If Playwright's bundled Chromium is unavailable, set env PLAYWRIGHT_CHANNEL=chrome
 * to fall back to system Chrome (/Applications/Google Chrome.app).
 */

import { createRequire } from 'module';
import { fileURLToPath } from 'url';
import path from 'path';
import fs from 'fs';

// Resolve playwright from frontend/node_modules since it's installed there.
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, '..');
const require = createRequire(import.meta.url);

let chromium;
try {
  // Try playwright from frontend/node_modules first.
  const pw = await import(
    path.join(projectRoot, 'frontend', 'node_modules', 'playwright', 'index.mjs')
  );
  chromium = pw.chromium;
} catch {
  // Fallback: try global/PATH playwright.
  const pw = await import('playwright');
  chromium = pw.chromium;
}

const BASE_URL = process.env.BASE_URL ?? 'http://localhost:5173';
const ADMIN_TOKEN = process.env.ADMIN_TOKEN ?? 'testtoken';
const VERIFICATION_DIR = path.join(projectRoot, 'verification');

// Ensure verification dir exists.
fs.mkdirSync(VERIFICATION_DIR, { recursive: true });

// ── helpers ──────────────────────────────────────────────────────────────────

function log(msg) { process.stdout.write(msg + '\n'); }
function pass(label) { log(`  ✔ PASS  ${label}`); }
function fail(label) { log(`  ✘ FAIL  ${label}`); return true; }

async function visitPage(browser, url, { label, screenshotPath, setup } = {}) {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();

  const consoleErrors = [];
  const pageErrors = [];

  page.on('console', msg => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', err => pageErrors.push(err.message));

  if (setup) await setup(page);

  await page.goto(url, { waitUntil: 'networkidle', timeout: 30_000 });
  // Extra settle time for chart renders (Vega is async).
  await page.waitForTimeout(2000);

  await page.screenshot({ path: screenshotPath, fullPage: true });
  log(`  Screenshot saved: ${screenshotPath}`);

  await ctx.close();
  return { consoleErrors, pageErrors };
}

// ── main ─────────────────────────────────────────────────────────────────────

log('');
log('=== DataViz UI Verification ===');
log(`BASE_URL:    ${BASE_URL}`);
log(`ADMIN_TOKEN: ${'*'.repeat(ADMIN_TOKEN.length)}`);
log('');

// Use system Chrome channel if PLAYWRIGHT_CHANNEL is set to 'chrome'.
const launchOpts =
  process.env.PLAYWRIGHT_CHANNEL === 'chrome'
    ? { channel: 'chrome', headless: true }
    : { headless: true };

const browser = await chromium.launch(launchOpts);

let anyFailed = false;
const summary = [];

// ── 1. Home page ─────────────────────────────────────────────────────────────
log('── Page 1: Home (/)');
{
  const { consoleErrors, pageErrors } = await visitPage(browser, `${BASE_URL}/`, {
    screenshotPath: path.join(VERIFICATION_DIR, '01-home.png'),
  });
  const errs = consoleErrors.length + pageErrors.length;
  summary.push({ page: 'Home (/)', consoleErrors: consoleErrors.length, pageErrors: pageErrors.length });
  if (errs > 0) {
    log(`  Console errors: ${consoleErrors.join(' | ')}`);
    log(`  Page errors:    ${pageErrors.join(' | ')}`);
  }
  log(`  Errors: ${errs}`);
}

// ── 2. Story page ─────────────────────────────────────────────────────────────
log('');
log('── Page 2: Story (/story/global-child-mortality-decline)');
let chartFailed = false;
{
  const storyUrl = `${BASE_URL}/story/global-child-mortality-decline`;
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', msg => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
  page.on('pageerror', err => pageErrors.push(err.message));

  await page.goto(storyUrl, { waitUntil: 'networkidle', timeout: 30_000 });
  await page.waitForTimeout(3000);

  // Check for "Unpublished" text (regression check).
  const bodyText = await page.evaluate(() => document.body.innerText);
  if (bodyText.includes('Unpublished')) {
    chartFailed = fail('Story page: "Unpublished" text found — status bug NOT fixed') || true;
    anyFailed = true;
  } else {
    pass('Story page: "Unpublished" text is ABSENT');
  }

  // Check published_at date shows somewhere (a year like 2025 or 2026).
  const dateMatch = /20\d\d/.test(bodyText);
  if (dateMatch) {
    pass('Story page: Publication date (year) visible in page text');
  } else {
    chartFailed = fail('Story page: No year found in page text — date may be missing') || true;
    anyFailed = true;
  }

  // Assert chart elements rendered.
  const svgMarksCount = await page.evaluate(() => {
    // Vega renders <svg> with class="marks" or role="img"; also look for canvas.
    const svgs = document.querySelectorAll('svg.marks, svg[role="img"]');
    const canvases = document.querySelectorAll('canvas');
    let rendered = 0;
    for (const el of [...svgs, ...canvases]) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) rendered++;
    }
    return rendered;
  });

  if (svgMarksCount > 0) {
    pass(`Story page charts: ${svgMarksCount} chart element(s) with non-zero bounding box`);
  } else {
    // Broader fallback: any svg with non-zero size inside the page.
    const anySvg = await page.evaluate(() => {
      const all = document.querySelectorAll('svg');
      for (const el of all) {
        const r = el.getBoundingClientRect();
        if (r.width > 20 && r.height > 20) return true;
      }
      return false;
    });
    if (anySvg) {
      pass('Story page charts: SVG elements (broad match) found with non-zero bounding box');
    } else {
      chartFailed = fail('Story page charts: no <svg class="marks">, <canvas>, or broad SVG found') || true;
      anyFailed = true;
    }
  }

  await page.screenshot({ path: path.join(VERIFICATION_DIR, '02-story.png'), fullPage: true });
  log(`  Screenshot saved: ${path.join(VERIFICATION_DIR, '02-story.png')}`);
  const errs = consoleErrors.length + pageErrors.length;
  summary.push({ page: 'Story', consoleErrors: consoleErrors.length, pageErrors: pageErrors.length, chartPassed: !chartFailed });
  if (errs > 0) {
    log(`  Console errors: ${consoleErrors.join(' | ')}`);
    log(`  Page errors:    ${pageErrors.join(' | ')}`);
  }
  log(`  Errors: ${errs}`);
  await ctx.close();
}

// ── 2b. Extra stories (env-driven) ────────────────────────────────────────────
// Comma-separated slugs in EXTRA_STORY_SLUGS get the same chart assertions and a
// screenshot (05-<slug>.png, 06-…). Used to verify multi-dimensional charts
// (multi-series line, stacked bar, heatmap, bubble) on the comparison story.
const extraSlugs = (process.env.EXTRA_STORY_SLUGS ?? '')
  .split(',')
  .map(s => s.trim())
  .filter(Boolean);

let extraIndex = 5;
for (const slug of extraSlugs) {
  log('');
  log(`── Page 2b: Story (/story/${slug})`);
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 1600 } });
  const page = await ctx.newPage();
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', msg => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
  page.on('pageerror', err => pageErrors.push(err.message));

  await page.goto(`${BASE_URL}/story/${slug}`, { waitUntil: 'networkidle', timeout: 30_000 });
  await page.waitForTimeout(3500);

  // Count rendered chart elements with non-zero size.
  const chartCount = await page.evaluate(() => {
    const els = [
      ...document.querySelectorAll('svg.marks, svg[role="img"]'),
      ...document.querySelectorAll('canvas'),
    ];
    let n = 0;
    for (const el of els) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) n++;
    }
    return n;
  });

  let thisChartFailed = false;
  if (chartCount > 0) {
    pass(`${slug}: ${chartCount} chart element(s) rendered with non-zero size`);
  } else {
    thisChartFailed = fail(`${slug}: no rendered chart elements found`);
    anyFailed = true;
  }

  const shot = path.join(VERIFICATION_DIR, `0${extraIndex}-${slug}.png`);
  await page.screenshot({ path: shot, fullPage: true });
  log(`  Screenshot saved: ${shot}`);
  const errs = consoleErrors.length + pageErrors.length;
  summary.push({ page: `Story ${slug}`, consoleErrors: consoleErrors.length, pageErrors: pageErrors.length, chartPassed: !thisChartFailed });
  if (errs > 0) {
    log(`  Console errors: ${consoleErrors.join(' | ')}`);
    log(`  Page errors:    ${pageErrors.join(' | ')}`);
  }
  log(`  Errors: ${errs}`);
  await ctx.close();
  extraIndex++;
}

// ── 3. Review Queue ───────────────────────────────────────────────────────────
log('');
log('── Page 3: Review Queue (/review)');
let draftId = null;
{
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', msg => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
  page.on('pageerror', err => pageErrors.push(err.message));

  // Set admin token in localStorage before navigating.
  // TOKEN_KEY in ReviewQueue.tsx is 'dataviz_admin_token'.
  await page.goto(BASE_URL, { waitUntil: 'domcontentloaded', timeout: 15_000 });
  await page.evaluate((token) => {
    localStorage.setItem('dataviz_admin_token', token);
  }, ADMIN_TOKEN);

  await page.goto(`${BASE_URL}/review`, { waitUntil: 'networkidle', timeout: 30_000 });
  await page.waitForTimeout(2000);

  // Capture a draft link if one exists (for screenshot 04).
  draftId = await page.evaluate(() => {
    const link = document.querySelector('a[href*="/review/"]');
    if (!link) return null;
    const m = link.href.match(/\/review\/([^/]+)/);
    return m ? m[1] : null;
  });

  await page.screenshot({ path: path.join(VERIFICATION_DIR, '03-review-queue.png'), fullPage: true });
  log(`  Screenshot saved: ${path.join(VERIFICATION_DIR, '03-review-queue.png')}`);
  const errs = consoleErrors.length + pageErrors.length;
  summary.push({ page: 'Review Queue (/review)', consoleErrors: consoleErrors.length, pageErrors: pageErrors.length });
  if (errs > 0) {
    log(`  Console errors: ${consoleErrors.join(' | ')}`);
    log(`  Page errors:    ${pageErrors.join(' | ')}`);
  }
  log(`  Errors: ${errs}`);
  if (draftId) log(`  Found draft link id: ${draftId}`);
  await ctx.close();
}

// ── 4. Draft review (if draft found) ─────────────────────────────────────────
if (draftId) {
  log('');
  log(`── Page 4: Draft Review (/review/${draftId})`);
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', msg => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
  page.on('pageerror', err => pageErrors.push(err.message));

  await page.goto(BASE_URL, { waitUntil: 'domcontentloaded', timeout: 15_000 });
  await page.evaluate((token) => {
    localStorage.setItem('dataviz_admin_token', token);
  }, ADMIN_TOKEN);

  await page.goto(`${BASE_URL}/review/${draftId}`, { waitUntil: 'networkidle', timeout: 30_000 });
  await page.waitForTimeout(2000);

  await page.screenshot({ path: path.join(VERIFICATION_DIR, '04-draft-review.png'), fullPage: true });
  log(`  Screenshot saved: ${path.join(VERIFICATION_DIR, '04-draft-review.png')}`);
  const errs = consoleErrors.length + pageErrors.length;
  summary.push({ page: `Draft Review (/review/${draftId})`, consoleErrors: consoleErrors.length, pageErrors: pageErrors.length });
  if (errs > 0) {
    log(`  Console errors: ${consoleErrors.join(' | ')}`);
    log(`  Page errors:    ${pageErrors.join(' | ')}`);
  }
  log(`  Errors: ${errs}`);
  await ctx.close();
}

await browser.close();

// ── Summary ───────────────────────────────────────────────────────────────────
log('');
log('═══════════════════ SUMMARY ═══════════════════');
for (const row of summary) {
  const chartStr = 'chartPassed' in row ? ` | Charts: ${row.chartPassed ? 'PASS' : 'FAIL'}` : '';
  log(`  ${row.page}: console_errors=${row.consoleErrors} page_errors=${row.pageErrors}${chartStr}`);
}
log('');
if (anyFailed) {
  log('RESULT: FAIL — one or more assertions failed (see above)');
  process.exit(1);
} else {
  log('RESULT: PASS — all assertions passed');
}
