import path from 'path'; import fs from 'fs'; import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const pw = await import(path.join(root, 'frontend', 'node_modules', 'playwright', 'index.mjs'));
const OUT = path.join(root, 'verification');
const ID = '87a36f6e-12d3-4ba0-8da6-2ca96c3e330c';
const b = await pw.chromium.launch({ headless: true });
const ctx = await b.newContext({ viewport: { width: 1280, height: 1700 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const errs = []; page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); }); page.on('pageerror', e => errs.push(e.message));
await page.goto('http://localhost:5173', { waitUntil: 'domcontentloaded' });
await page.evaluate(() => localStorage.setItem('dataviz_admin_token', 'testtoken'));
await page.goto(`http://localhost:5173/review/${ID}`, { waitUntil: 'networkidle', timeout: 30000 });
await page.waitForTimeout(4500);
const fig = (await page.$$('figure'))[0];
await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(600);
const tip = async () => { const t = await page.$('#vg-tooltip-element'); return t && await t.isVisible() ? (await t.innerText()).replace(/\n/g, ' / ').replace(/\t/g, ' ') : 'NONE'; };
const box = await fig.boundingBox();

// 1) hover several arbitrary points across the plot interior (NOT on any line)
const plot = { x0: box.x + box.width * 0.12, y0: box.y + box.height * 0.10, x1: box.x + box.width * 0.62, y1: box.y + box.height * 0.55 };
for (const fx of [0.2, 0.4, 0.55, 0.7]) {
  const px = box.x + box.width * fx, py = box.y + box.height * 0.33; // mid-plot empty-ish band
  await page.mouse.move(px, py, { steps: 10 });
  await page.waitForTimeout(550);
  console.log(`hover @x=${fx} (mid-plot): ${await tip()}`);
}
// 2) screenshot one with tooltip
await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.3, { steps: 8 });
await page.waitForTimeout(600);
await page.screenshot({ path: path.join(OUT, 'probe-fig0-tip.png'), clip: { x: box.x - 10, y: box.y - 10, width: Math.min(box.width + 360, 1260), height: box.height + 60 } });
console.log('errors:', errs.length, errs.slice(0, 4));
await b.close();
