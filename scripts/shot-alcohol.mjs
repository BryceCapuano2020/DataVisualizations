// Capture each figure of the alcohol story at high resolution for UI review.
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, '..');
const pw = await import(path.join(projectRoot, 'frontend', 'node_modules', 'playwright', 'index.mjs'));
const OUT = path.join(projectRoot, 'verification');
fs.mkdirSync(OUT, { recursive: true });

const BASE = 'http://localhost:5173';
const ID = '87a36f6e-12d3-4ba0-8da6-2ca96c3e330c';
const browser = await pw.chromium.launch({ headless: true });
const ctx = await browser.newContext({ viewport: { width: 1100, height: 1400 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const errs = [];
page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
page.on('pageerror', e => errs.push(e.message));
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.evaluate(() => localStorage.setItem('dataviz_admin_token', 'testtoken'));
await page.goto(`${BASE}/review/${ID}`, { waitUntil: 'networkidle', timeout: 30000 });
await page.waitForTimeout(4000);
const figs = await page.$$('figure');
console.log('figures found:', figs.length);
for (let i = 0; i < figs.length; i++) {
  await figs[i].scrollIntoViewIfNeeded();
  await page.waitForTimeout(600);
  const p = path.join(OUT, `review-alc-${i}.png`);
  await figs[i].screenshot({ path: p });
  console.log('saved', p);
}
console.log('console/page errors:', errs.length, errs.slice(0, 5));
await browser.close();
