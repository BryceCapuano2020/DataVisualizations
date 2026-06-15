import { createRequire } from 'module';
import { fileURLToPath } from 'url';
import path from 'path';
import fs from 'fs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, '..');
const require = createRequire(import.meta.url);

let chromium;
try {
  const pw = await import(path.join(projectRoot, 'frontend', 'node_modules', 'playwright', 'index.mjs'));
  chromium = pw.chromium;
} catch {
  const pw = await import('playwright');
  chromium = pw.chromium;
}

const BASE = process.env.BASE_URL ?? 'http://localhost:5173';
const ID = process.env.STORY_ID ?? 'e67ff50c-0143-4247-9e5b-c3f2940141ad';
const TOKEN = process.env.ADMIN_TOKEN ?? 'testtoken';
const OUT = path.join(projectRoot, 'verification');
fs.mkdirSync(OUT, { recursive: true });

const log = (m) => process.stdout.write(m + '\n');
const consoleErrors = [];
const pageErrors = [];

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1280, height: 1000 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
page.on('pageerror', (e) => pageErrors.push(e.message));

// Seed the admin token into localStorage before the app loads.
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.evaluate((t) => localStorage.setItem('dataviz_admin_token', t), TOKEN);

const url = `${BASE}/review/${ID}`;
log('Loading ' + url);
await page.goto(url, { waitUntil: 'networkidle' });
// give Vega time to render (maps fetch external topojson)
await page.waitForTimeout(6000);

// Full page screenshot
await page.screenshot({ path: path.join(OUT, 'showcase-full.png'), fullPage: true });
log('wrote showcase-full.png');

// Count rendered charts (svg/canvas with non-zero size)
const charts = await page.evaluate(() => {
  const nodes = [...document.querySelectorAll('svg, canvas')];
  return nodes.map((n) => {
    const r = n.getBoundingClientRect();
    return { tag: n.tagName.toLowerCase(), w: Math.round(r.width), h: Math.round(r.height) };
  }).filter((c) => c.w > 40 && c.h > 40);
});
log('Rendered chart surfaces (svg/canvas > 40px): ' + JSON.stringify(charts));

// Screenshot each visual block individually if the app wraps them.
const blocks = await page.$$('[class*="visual"], figure, .visual-block');
log('visual block candidates: ' + blocks.length);
let idx = 1;
for (const b of blocks) {
  const box = await b.boundingBox();
  if (box && box.width > 200 && box.height > 150) {
    await b.screenshot({ path: path.join(OUT, `showcase-chart-${idx}.png`) });
    log(`wrote showcase-chart-${idx}.png (${Math.round(box.width)}x${Math.round(box.height)})`);
    idx++;
  }
}

// Check choropleth: count geoshape path fills that are colored (not transparent/none)
const mapInfo = await page.evaluate(() => {
  const svgs = [...document.querySelectorAll('svg')];
  let best = { colored: 0, total: 0 };
  for (const svg of svgs) {
    const paths = [...svg.querySelectorAll('path')];
    const colored = paths.filter((p) => {
      const f = p.getAttribute('fill') || getComputedStyle(p).fill;
      return f && f !== 'none' && f !== 'transparent' && !/rgba?\(0, 0, 0, 0\)/.test(f) && f !== '#ffffff' && f !== 'rgb(255, 255, 255)';
    }).length;
    if (paths.length > best.total) best = { colored, total: paths.length };
  }
  return best;
});
log('Map/path fills (largest svg): ' + JSON.stringify(mapInfo));

// detect the presence of the new UI elements by text/markers
const ui = await page.evaluate(() => {
  const txt = document.body.innerText;
  return {
    hasExpectation: /expect/i.test(txt),
    hasFinding: /finding|It's a Curve/i.test(txt),
    hasCalloutR071: /r = \+0\.71/.test(txt),
    hasStatsBadge: /pearson|r\s*=|correlation|n\s*=\s*139/i.test(txt),
    hasFinlandAnnotation: /Finland/.test(txt),
  };
});
log('UI element text check: ' + JSON.stringify(ui, null, 2));

log('console errors: ' + consoleErrors.length);
consoleErrors.slice(0, 10).forEach((e) => log('  CONSOLE: ' + e));
log('page errors: ' + pageErrors.length);
pageErrors.slice(0, 10).forEach((e) => log('  PAGEERR: ' + e));

await browser.close();
log('DONE');
