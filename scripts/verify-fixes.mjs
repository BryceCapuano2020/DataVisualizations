// Verify the alcohol-story UI fixes: fig0 multi-series tooltip, fig3 header colors,
// and re-check the fig1/fig2 tooltip claims by hovering ACTUAL marks (not random px).
import path from 'path'; import fs from 'fs'; import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const pw = await import(path.join(root, 'frontend', 'node_modules', 'playwright', 'index.mjs'));
const OUT = path.join(root, 'verification'); fs.mkdirSync(OUT, { recursive: true });
const ID = '87a36f6e-12d3-4ba0-8da6-2ca96c3e330c';
const b = await pw.chromium.launch({ headless: true });
const ctx = await b.newContext({ viewport: { width: 1280, height: 1700 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const errs = []; page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); }); page.on('pageerror', e => errs.push(e.message));
await page.goto('http://localhost:5173', { waitUntil: 'domcontentloaded' });
await page.evaluate(() => localStorage.setItem('dataviz_admin_token', 'testtoken'));
await page.goto(`http://localhost:5173/review/${ID}`, { waitUntil: 'networkidle', timeout: 30000 });
await page.waitForTimeout(4500);
const figs = await page.$$('figure');
console.log('figures:', figs.length);

const tipText = async () => { const t = await page.$('#vg-tooltip-element'); return t ? (await t.innerText()).replace(/\n/g, ' | ') : 'NONE'; };
async function hoverMark(fig, selector, label) {
  const el = await fig.$(selector);
  if (!el) { console.log(`  [${label}] no element for ${selector}`); return; }
  const bb = await el.boundingBox();
  if (!bb) { console.log(`  [${label}] no bbox`); return; }
  await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2, { steps: 6 });
  await page.waitForTimeout(500);
  console.log(`  [${label}] tooltip: ${await tipText()}`);
}

// ---- fig0: multi-series line. Hover a line path; expect ALL countries in tooltip.
{
  const fig = figs[0]; await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(400);
  const box = await fig.boundingBox();
  // sweep to a mid-x on the plot body
  await page.mouse.move(box.x + box.width * 0.55, box.y + box.height * 0.5, { steps: 8 });
  await page.waitForTimeout(600);
  console.log('FIG0 multi-series tooltip:', await tipText());
  await page.screenshot({ path: path.join(OUT, 'verify-fig0-hover.png'), clip: { x: box.x - 10, y: box.y - 10, width: Math.min(box.width + 380, 1260), height: box.height + 100 } });
}

// ---- fig1: scatter. Hover an actual circle mark.
{
  const fig = figs[1]; await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(400);
  // Vega circle/point marks render as <path>. Grab a few and hover the middle one.
  const paths = await fig.$$('svg path');
  console.log('FIG1 svg path count:', paths.length);
  // hover several candidate marks until a tooltip shows
  let shown = 'NONE';
  for (const p of paths.slice(Math.floor(paths.length * 0.4), Math.floor(paths.length * 0.4) + 12)) {
    const bb = await p.boundingBox(); if (!bb || bb.width > 40 || bb.width < 1) continue;
    await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2, { steps: 4 });
    await page.waitForTimeout(300);
    const t = await tipText(); if (t !== 'NONE') { shown = t; break; }
  }
  console.log('FIG1 scatter tooltip (on real mark):', shown);
  const box = await fig.boundingBox();
  await page.screenshot({ path: path.join(OUT, 'verify-fig1-hover.png'), clip: { x: box.x - 10, y: box.y - 10, width: Math.min(box.width + 380, 1260), height: box.height + 100 } });
}

// ---- fig2: choropleth. Hover several country paths across regions.
{
  const fig = figs[2]; await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(400);
  const paths = await fig.$$('svg path');
  console.log('FIG2 svg path count:', paths.length);
  let hits = 0, tried = 0;
  // sample paths across the whole list (different world regions)
  for (let i = 0; i < paths.length; i += Math.max(1, Math.floor(paths.length / 30))) {
    const bb = await paths[i].boundingBox(); if (!bb || bb.width < 4 || bb.width > 400) continue;
    tried++;
    await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2, { steps: 3 });
    await page.waitForTimeout(180);
    const t = await tipText();
    if (t !== 'NONE') { hits++; if (hits <= 6) console.log(`  fig2 hit @path${i} (x=${Math.round(bb.x)}): ${t}`); }
  }
  console.log(`FIG2 country-hover: ${hits}/${tried} sampled paths produced a tooltip`);
  const box = await fig.boundingBox();
  await page.screenshot({ path: path.join(OUT, 'verify-fig2-hover.png'), clip: { x: box.x - 10, y: box.y - 10, width: Math.min(box.width + 380, 1260), height: box.height + 100 } });
}

// ---- fig3: faceted bar. Dump text fills (verify headers no longer black) + tooltip.
{
  const fig = figs[3]; await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(500);
  const texts = await fig.evaluate(el => {
    const out = []; el.querySelectorAll('svg text').forEach(t => {
      const s = (t.textContent || '').trim(); if (s) out.push({ text: s.slice(0, 24), fill: getComputedStyle(t).fill });
    }); return out;
  });
  const black = texts.filter(t => /rgb\(0, 0, 0\)|^black$/.test(t.fill));
  console.log('FIG3 black-text elements:', black.length, JSON.stringify(black.slice(0, 8)));
  console.log('FIG3 header sample fills:', JSON.stringify(texts.filter(t => /income|tier|drink/i.test(t.text)).slice(0, 8)));
  const box = await fig.boundingBox();
  await page.mouse.move(box.x + box.width * 0.3, box.y + box.height * 0.55, { steps: 6 });
  await page.waitForTimeout(500);
  console.log('FIG3 tooltip:', await tipText());
  await page.screenshot({ path: path.join(OUT, 'verify-fig3.png'), clip: { x: box.x - 10, y: box.y - 10, width: Math.min(box.width + 380, 1260), height: box.height + 120 } });
}

console.log('console/page errors:', errs.length, errs.slice(0, 5));
await b.close();
