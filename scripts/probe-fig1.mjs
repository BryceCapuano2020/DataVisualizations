import path from 'path'; import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const pw = await import(path.join(root, 'frontend', 'node_modules', 'playwright', 'index.mjs'));
const ID = '87a36f6e-12d3-4ba0-8da6-2ca96c3e330c';
const b = await pw.chromium.launch({ headless: true });
const ctx = await b.newContext({ viewport: { width: 1280, height: 1700 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const errs = []; page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); }); page.on('pageerror', e => errs.push(e.message));
await page.goto('http://localhost:5173', { waitUntil: 'domcontentloaded' });
await page.evaluate(() => localStorage.setItem('dataviz_admin_token', 'testtoken'));
await page.goto(`http://localhost:5173/review/${ID}`, { waitUntil: 'networkidle', timeout: 30000 });
await page.waitForTimeout(4500);
const fig = (await page.$$('figure'))[1];
await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(600);
const tip = async () => { const t = await page.$('#vg-tooltip-element'); return t && await t.isVisible() ? (await t.innerText()).replace(/\n/g, ' / ').replace(/\t/g, ' ') : 'NONE'; };
// circle marks are small <path> with role=mark inside the symbol group
const paths = await fig.$$('svg path');
let hits = 0, tried = 0;
for (const p of paths) {
  const bb = await p.boundingBox(); if (!bb || bb.width < 3 || bb.width > 25) continue; // small circle marks only
  tried++;
  await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2, { steps: 3 });
  await page.waitForTimeout(160);
  const t = await tip();
  if (t !== 'NONE') { hits++; if (hits <= 5) console.log(`  fig1 hit: ${t}`); }
  if (tried > 60) break;
}
console.log(`FIG1 scatter tooltip: ${hits}/${tried} small marks produced a tooltip`);
console.log('errors:', errs.length, errs.slice(0, 4));
await b.close();
