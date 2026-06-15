// Hover-interaction test: for each figure of a story, capture at-rest vs while-hovering
// to catch layout shifts (e.g. x-axis compacting), tooltip/crosshair glitches, jitter.
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, '..');
const pw = await import(path.join(projectRoot, 'frontend', 'node_modules', 'playwright', 'index.mjs'));
const OUT = path.join(projectRoot, 'verification');

const BASE = 'http://localhost:5173';
const stories = {
  money: 'b07f7e1f-af57-4598-a89f-96451400b7c7',
  alcohol: '87a36f6e-12d3-4ba0-8da6-2ca96c3e330c',
};
const which = process.argv[2] || 'money';
const ID = stories[which];

const browser = await pw.chromium.launch({ headless: true });
const ctx = await browser.newContext({ viewport: { width: 1280, height: 1600 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const errs = [];
page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
page.on('pageerror', e => errs.push(e.message));
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.evaluate(() => localStorage.setItem('dataviz_admin_token', 'testtoken'));
await page.goto(`${BASE}/review/${ID}`, { waitUntil: 'networkidle', timeout: 30000 });
await page.waitForTimeout(4000);

const figs = await page.$$('figure');
console.log(`[${which}] figures: ${figs.length}`);
for (let i = 0; i < figs.length; i++) {
  await figs[i].scrollIntoViewIfNeeded();
  await page.waitForTimeout(500);
  // measure the chart's inner plotting area width via the rendered svg width
  const svgW = async () => figs[i].evaluate(el => {
    const s = el.querySelector('svg.marks, svg[role="img"], svg, canvas');
    return s ? Math.round(s.getBoundingClientRect().width) : 0;
  });
  const restW = await svgW();
  await figs[i].screenshot({ path: path.join(OUT, `hov-${which}-${i}-rest.png`) });

  const box = await figs[i].boundingBox();
  // hover sweep across the chart: left-third, center, right-third
  const ys = box.y + box.height * 0.45;
  const xs = [box.x + box.width * 0.45, box.x + box.width * 0.6, box.x + box.width * 0.78];
  let hoverW = restW;
  for (const x of xs) {
    await page.mouse.move(x, ys, { steps: 5 });
    await page.waitForTimeout(450);
    hoverW = await svgW();
  }
  // keep mouse on chart and screenshot mid-hover
  await page.mouse.move(box.x + box.width * 0.62, ys, { steps: 3 });
  await page.waitForTimeout(450);
  await figs[i].screenshot({ path: path.join(OUT, `hov-${which}-${i}-hover.png`) });
  const after = await svgW();
  const shift = restW && after ? after - restW : 0;
  console.log(`  fig${i}: svg width rest=${restW} hover=${after} shift=${shift}${Math.abs(shift) > 3 ? '  <-- LAYOUT SHIFT' : ''}`);
  await page.mouse.move(box.x - 30, box.y - 30); // move off
  await page.waitForTimeout(200);
}
console.log(`[${which}] console/page errors: ${errs.length}`, errs.slice(0, 4));
await browser.close();
