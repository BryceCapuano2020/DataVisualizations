/**
 * verify.mjs — One-command headless browser verification of ANY story or draft.
 *
 * Generic sibling of verify-ui.mjs: instead of the hardcoded example slug, this
 * screenshots whatever published story OR admin draft you name, on the
 * ALREADY-RUNNING stack. It health-checks the backend + Vite up front and fails
 * fast (a few seconds) with an actionable message instead of a 30s page.goto hang.
 *
 * HOW TO RUN (the stack must already be running):
 *   1. Start the Go API server:
 *        AUTH_TOKEN=testtoken DATABASE=/tmp/dataviz-verify.db go run ./cmd/server
 *   2. Start the Vite dev server (must be localhost:5173 — CORS is pinned there):
 *        cd frontend && npm run dev
 *   3. From the PROJECT ROOT, point it at a published slug or a draft id:
 *        node scripts/verify.mjs global-child-mortality-decline
 *        node scripts/verify.mjs <draft-id> --draft
 *
 * USAGE:
 *   node scripts/verify.mjs <slug-or-draft-id> [--draft] [--out DIR]
 *     --draft     skip the published lookup; resolve <arg> as an admin draft id
 *     --out DIR   output directory (default: verification/)
 *
 * ENV VARS (all optional):
 *   BASE_URL     — frontend URL   (default: http://localhost:5173)
 *   API_BASE     — backend URL    (default: http://localhost:8080)
 *   ADMIN_TOKEN  — admin token for drafts / /review (default: testtoken)
 *
 * RESOLUTION: tries GET {API_BASE}/api/stories/<arg> first (unless --draft);
 * on miss, tries GET {API_BASE}/api/admin/drafts/<arg> with the admin token.
 * Published → {BASE_URL}/story/<slug>; draft → {BASE_URL}/review/<id> (admin
 * token written to localStorage 'dataviz_admin_token', same as verify-ui.mjs).
 *
 * OUTPUT: a full-page screenshot + per-<figure> crops, all prefixed by the
 * slug/id, into the out dir. Each chart figure is asserted to have drawn a
 * non-zero svg/canvas; console/page errors are tallied. Exits non-zero if any
 * chart rendered blank or page errors occurred.
 *
 * Playwright resolves from frontend/node_modules (or PATH). Set
 * PLAYWRIGHT_CHANNEL=chrome to fall back to system Chrome.
 */

import { createRequire } from 'module';
import { fileURLToPath } from 'url';
import path from 'path';
import fs from 'fs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, '..');
const require = createRequire(import.meta.url);

// ── args ───────────────────────────────────────────────────────────────────
const rawArgs = process.argv.slice(2);
let forceDraft = false;
let outArg = null;
const positionals = [];
for (let i = 0; i < rawArgs.length; i++) {
  const a = rawArgs[i];
  if (a === '--draft') forceDraft = true;
  else if (a === '--out') outArg = rawArgs[++i];
  else if (a.startsWith('--out=')) outArg = a.slice('--out='.length);
  else positionals.push(a);
}
const target = positionals[0];

function die(msg, code = 1) {
  process.stderr.write(`\n✘ ${msg}\n`);
  process.exit(code);
}

if (!target) {
  die('Usage: node scripts/verify.mjs <slug-or-draft-id> [--draft] [--out DIR]');
}

const BASE_URL = (process.env.BASE_URL ?? 'http://localhost:5173').replace(/\/$/, '');
const API_BASE = (process.env.API_BASE ?? 'http://localhost:8080').replace(/\/$/, '');
const ADMIN_TOKEN = process.env.ADMIN_TOKEN ?? 'testtoken';
const OUT_DIR = path.resolve(projectRoot, outArg ?? 'verification');
const HEALTH_TIMEOUT_MS = 4000;

function log(msg) { process.stdout.write(msg + '\n'); }
function pass(label) { log(`  ✔ PASS  ${label}`); }
function fail(label) { log(`  ✘ FAIL  ${label}`); }

function slugify(text, fallback) {
  const s = (text ?? '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40);
  return s || fallback;
}

// ── fast health check (stdlib fetch + AbortController, short timeout) ────────
async function probe(url, { headers } = {}) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), HEALTH_TIMEOUT_MS);
  try {
    const res = await fetch(url, { headers, signal: ctrl.signal });
    return { ok: true, status: res.status, res };
  } catch (e) {
    return { ok: false, error: e.name === 'AbortError' ? `timeout after ${HEALTH_TIMEOUT_MS}ms` : e.message };
  } finally {
    clearTimeout(t);
  }
}

log('');
log('=== DataViz story/draft verification ===');
log(`Target:    ${target}${forceDraft ? ' (--draft)' : ''}`);
log(`BASE_URL:  ${BASE_URL}`);
log(`API_BASE:  ${API_BASE}`);
log(`Out dir:   ${OUT_DIR}`);
log('');

// Backend reachable?
const backend = await probe(`${API_BASE}/api/healthz`);
if (!backend.ok) {
  die(
    `Backend not reachable at ${API_BASE} (${backend.error}).\n` +
    `  Start it: AUTH_TOKEN=${ADMIN_TOKEN} DATABASE=/tmp/dataviz-verify.db go run ./cmd/server`,
  );
}
pass(`Backend reachable (${API_BASE}/api/healthz → ${backend.status})`);

// Vite reachable? (this is the 30s-hang the old harness couldn't avoid)
const vite = await probe(`${BASE_URL}/`);
if (!vite.ok) {
  die(
    `Vite dev server not reachable at ${BASE_URL} (${vite.error}).\n` +
    `  Start it: cd frontend && npm run dev   (must be localhost:5173 — CORS is pinned there)`,
  );
}
pass(`Vite dev server reachable (${BASE_URL}/ → ${vite.status})`);

// ── resolve target: published slug, else admin draft ────────────────────────
let mode = null; // 'published' | 'draft'
let resolvedKey = target; // slug or id used for URL + filename prefix
let pageUrl = null;

if (!forceDraft) {
  const r = await probe(`${API_BASE}/api/stories/${encodeURIComponent(target)}`);
  if (r.ok && r.status === 200) {
    mode = 'published';
    pageUrl = `${BASE_URL}/story/${target}`;
    pass(`Resolved as PUBLISHED story → ${pageUrl}`);
  } else if (r.ok && r.status !== 404) {
    log(`  · published lookup returned ${r.status}; trying draft…`);
  }
}

if (!mode) {
  const r = await probe(`${API_BASE}/api/admin/drafts/${encodeURIComponent(target)}`, {
    headers: { Authorization: `Bearer ${ADMIN_TOKEN}` },
  });
  if (r.ok && r.status === 200) {
    mode = 'draft';
    pageUrl = `${BASE_URL}/review/${target}`;
    pass(`Resolved as admin DRAFT → ${pageUrl}`);
  } else if (r.ok && (r.status === 401 || r.status === 403)) {
    die(`Draft lookup unauthorized (${r.status}). Check ADMIN_TOKEN.`);
  }
}

if (!mode) {
  die(
    `Could not resolve "${target}" as a published story or admin draft.\n` +
    `  Checked: GET ${API_BASE}/api/stories/${target} and GET ${API_BASE}/api/admin/drafts/${target}\n` +
    `  Is the slug/id correct? For a draft, pass --draft and a valid ADMIN_TOKEN.`,
  );
}

// ── launch browser ───────────────────────────────────────────────────────────
let chromium;
try {
  const pw = await import(
    path.join(projectRoot, 'frontend', 'node_modules', 'playwright', 'index.mjs')
  );
  chromium = pw.chromium;
} catch {
  const pw = await import('playwright');
  chromium = pw.chromium;
}

fs.mkdirSync(OUT_DIR, { recursive: true });
const prefix = slugify(resolvedKey, mode);

const launchOpts =
  process.env.PLAYWRIGHT_CHANNEL === 'chrome'
    ? { channel: 'chrome', headless: true }
    : { headless: true };
const browser = await chromium.launch(launchOpts);

const ctx = await browser.newContext({ viewport: { width: 1280, height: 1600 } });
const page = await ctx.newPage();
const consoleErrors = [];
const pageErrors = [];
page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
page.on('pageerror', (err) => pageErrors.push(err.message));

// Drafts need the admin token in localStorage (read by ReviewQueue.tsx).
if (mode === 'draft') {
  await page.goto(BASE_URL, { waitUntil: 'domcontentloaded', timeout: 15_000 });
  await page.evaluate((token) => {
    localStorage.setItem('dataviz_admin_token', token);
  }, ADMIN_TOKEN);
}

log('');
log(`── Loading ${mode} page: ${pageUrl}`);
await page.goto(pageUrl, { waitUntil: 'networkidle', timeout: 30_000 });
await page.waitForTimeout(3000); // Vega renders async.

// Full-page screenshot.
const fullShot = path.join(OUT_DIR, `${prefix}-full.png`);
await page.screenshot({ path: fullShot, fullPage: true });
log(`  Screenshot saved: ${fullShot}`);

// ── per-figure crops + drew/blank assertion ──────────────────────────────────
const figures = await page.$$('figure');
const results = [];
for (let i = 0; i < figures.length; i++) {
  const fig = figures[i];
  const meta = await fig.evaluate((el) => {
    const cap = el.querySelector('figcaption');
    const caption = cap ? cap.innerText.trim() : '';
    let drew = false;
    let maxArea = 0;
    for (const node of el.querySelectorAll('svg, canvas, img')) {
      const r = node.getBoundingClientRect();
      const area = r.width * r.height;
      if (area > maxArea) maxArea = area;
      if (r.width > 20 && r.height > 20) drew = true;
    }
    return { caption, drew, maxArea: Math.round(maxArea) };
  });

  const idx = String(i + 1).padStart(2, '0');
  const slug = slugify(meta.caption, `${prefix}-${idx}`);
  const file = path.join(OUT_DIR, `${prefix}-visual-${idx}-${slug}.png`);
  try {
    await fig.screenshot({ path: file });
  } catch (e) {
    log(`  ! could not screenshot figure #${i + 1}: ${e.message}`);
  }

  results.push({ drew: meta.drew });
  const mark = meta.drew ? '✔' : '✘';
  log(`  ${mark} visual #${i + 1} [${meta.drew ? 'drew' : 'BLANK'}] → ${file}`);
  log(`      caption: ${meta.caption.slice(0, 70) || '(none)'}`);
  if (!meta.drew) {
    log(`      WARNING: no non-zero svg/canvas/img inside this figure (max area ${meta.maxArea}px²)`);
  }
}

const found = results.length;
const drew = results.filter((r) => r.drew).length;
const blank = found - drew;

let anyFailed = false;
log('');
if (found === 0) {
  fail('No <figure> visuals found on the page');
  anyFailed = true;
} else if (blank > 0) {
  fail(`${blank} of ${found} visual(s) rendered blank`);
  anyFailed = true;
} else {
  pass(`All ${found} visual(s) drew a non-zero chart`);
}

const errs = consoleErrors.length + pageErrors.length;
if (errs > 0) {
  fail(`${errs} page/console error(s)`);
  if (consoleErrors.length) log(`  Console: ${consoleErrors.join(' | ')}`);
  if (pageErrors.length) log(`  Page:    ${pageErrors.join(' | ')}`);
  anyFailed = true;
} else {
  pass('No console/page errors');
}

await ctx.close();
await browser.close();

// ── summary ───────────────────────────────────────────────────────────────────
log('');
log('═══════════════════ SUMMARY ═══════════════════');
log(`  Target:   ${resolvedKey} (${mode})`);
log(`  Visuals:  ${found} found, ${drew} drew, ${blank} blank`);
log(`  Errors:   ${errs}`);
log(`  Files:    ${OUT_DIR}/${prefix}-*.png`);
log('');
if (anyFailed) {
  log('RESULT: FAIL — see above');
  process.exit(1);
}
log('RESULT: PASS — page rendered and all charts drew');
