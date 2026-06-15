import path from 'path'; import { fileURLToPath } from 'url';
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

// --- desktop: fig1 tooltip label wrapping (count lines in tooltip) ---
{
  const fig = (await page.$$('figure'))[1];
  await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(500);
  const paths = await fig.$$('svg path');
  for (const p of paths) {
    const bb = await p.boundingBox(); if (!bb || bb.width < 3 || bb.width > 25) continue;
    await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2, { steps: 3 });
    await page.waitForTimeout(250);
    const t = await page.$('#vg-tooltip-element');
    if (t && await t.isVisible()) {
      const keyH = await page.$$eval('#vg-tooltip-element td.key', els => els.map(e => Math.round(e.getBoundingClientRect().height)));
      console.log('fig1 tooltip key cell heights (px):', keyH, '(single-line ~13-15px each => no wrap)');
      const box = await fig.boundingBox();
      await page.screenshot({ path: path.join(OUT, 'final-fig1-tip.png'), clip: { x: box.x - 10, y: box.y - 10, width: Math.min(box.width + 360, 1260), height: box.height + 60 } });
      break;
    }
  }
}

// --- mobile: fig3 faceted chart should scroll, not clip ---
{
  await page.setViewportSize({ width: 390, height: 1700 }); await page.waitForTimeout(1500);
  const fig = (await page.$$('figure'))[3];
  await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(800);
  const embed = await fig.$('.chart-embed');
  const metrics = await embed.evaluate(el => ({ scrollW: el.scrollWidth, clientW: el.clientWidth, overflowX: getComputedStyle(el).overflowX }));
  console.log('fig3 mobile .chart-embed:', JSON.stringify(metrics), metrics.scrollW > metrics.clientW ? '=> scrollable (no clip)' : '=> fits');
  await fig.screenshot({ path: path.join(OUT, 'final-fig3-mobile.png') });
  // scroll the embed to its far right to confirm the High-income panel exists
  await embed.evaluate(el => { el.scrollLeft = el.scrollWidth; });
  await page.waitForTimeout(400);
  await fig.screenshot({ path: path.join(OUT, 'final-fig3-mobile-scrolled.png') });
}
console.log('errors:', errs.length, errs.slice(0, 4));
await b.close();
