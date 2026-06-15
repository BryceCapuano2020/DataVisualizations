// Focused final verification: draft stories with the new fields, at desktop + mobile,
// with per-figure captures and console-error tallies. Run from project root.
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, '..');
const pw = await import(path.join(projectRoot, 'frontend', 'node_modules', 'playwright', 'index.mjs'));
const chromium = pw.chromium;

const BASE = 'http://localhost:5173';
const TOKEN = 'testtoken';
const OUT = path.join(projectRoot, 'verification');
fs.mkdirSync(OUT, { recursive: true });

const DRAFTS = [
  { name: 'alcohol', id: 'e3d8a05d-4a50-4bf1-bc05-2294cb144137', mobile: true },
  { name: 'money', id: 'b07f7e1f-af57-4598-a89f-96451400b7c7', mobile: true },
  { name: 'gallery', id: 'd3a60b9c-36f0-4ffb-8c90-a65f3638d7d2', mobile: false },
];
const PUBLISHED = { name: 'baseline', slug: 'global-child-mortality-decline' };

const browser = await chromium.launch({ headless: true });
const results = [];

async function capture(page) {
  await page.waitForTimeout(3500);
  const charts = await page.evaluate(() => {
    const els = [...document.querySelectorAll('svg.marks, svg[role="img"], canvas')];
    return els.filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }).length;
  });
  return charts;
}

async function shotFigures(page, prefix) {
  const figs = await page.$$('figure');
  let i = 0;
  for (const fig of figs) {
    try { await fig.screenshot({ path: path.join(OUT, `${prefix}-fig${i}.png`) }); } catch {}
    i++;
  }
  return figs.length;
}

for (const d of DRAFTS) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 1600 } });
  const page = await ctx.newPage();
  const cErr = [], pErr = [];
  page.on('console', m => { if (m.type() === 'error') cErr.push(m.text()); });
  page.on('pageerror', e => pErr.push(e.message));
  await page.goto(BASE, { waitUntil: 'domcontentloaded' });
  await page.evaluate(t => localStorage.setItem('dataviz_admin_token', t), TOKEN);
  await page.goto(`${BASE}/review/${d.id}`, { waitUntil: 'networkidle', timeout: 30000 });
  const charts = await capture(page);
  await page.screenshot({ path: path.join(OUT, `final-${d.name}-desktop.png`), fullPage: true });
  const nFigs = await shotFigures(page, `final-${d.name}`);
  results.push({ target: d.name, viewport: 'desktop', charts, figures: nFigs, consoleErrors: cErr.length, pageErrors: pErr.length, errs: [...cErr, ...pErr].slice(0, 4) });
  await ctx.close();

  if (d.mobile) {
    const mctx = await browser.newContext({ viewport: { width: 430, height: 1800 }, isMobile: true });
    const mpage = await mctx.newPage();
    const mc = [], mp = [];
    mpage.on('console', m => { if (m.type() === 'error') mc.push(m.text()); });
    mpage.on('pageerror', e => mp.push(e.message));
    await mpage.goto(BASE, { waitUntil: 'domcontentloaded' });
    await mpage.evaluate(t => localStorage.setItem('dataviz_admin_token', t), TOKEN);
    await mpage.goto(`${BASE}/review/${d.id}`, { waitUntil: 'networkidle', timeout: 30000 });
    const mcharts = await capture(mpage);
    await mpage.screenshot({ path: path.join(OUT, `final-${d.name}-mobile.png`), fullPage: true });
    results.push({ target: d.name, viewport: 'mobile', charts: mcharts, consoleErrors: mc.length, pageErrors: mp.length, errs: [...mc, ...mp].slice(0, 4) });
    await mctx.close();
  }
}

// baseline published (regression)
{
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 1600 } });
  const page = await ctx.newPage();
  const cErr = [], pErr = [];
  page.on('console', m => { if (m.type() === 'error') cErr.push(m.text()); });
  page.on('pageerror', e => pErr.push(e.message));
  await page.goto(`${BASE}/story/${PUBLISHED.slug}`, { waitUntil: 'networkidle', timeout: 30000 });
  const charts = await capture(page);
  await page.screenshot({ path: path.join(OUT, `final-${PUBLISHED.name}-desktop.png`), fullPage: true });
  results.push({ target: PUBLISHED.name, viewport: 'desktop', charts, consoleErrors: cErr.length, pageErrors: pErr.length, errs: [...cErr, ...pErr].slice(0, 4) });
  await ctx.close();
}

await browser.close();
console.log(JSON.stringify(results, null, 2));
