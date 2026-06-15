import path from 'path'; import fs from 'fs'; import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname,'..');
const pw = await import(path.join(root,'frontend','node_modules','playwright','index.mjs'));
const OUT = path.join(root,'verification'); fs.mkdirSync(OUT,{recursive:true});
const ID='87a36f6e-12d3-4ba0-8da6-2ca96c3e330c'; const FIG=2;
const b = await pw.chromium.launch({headless:true});
const ctx = await b.newContext({viewport:{width:1280,height:1600},deviceScaleFactor:2});
const page = await ctx.newPage();
const errs=[]; page.on('console',m=>{if(m.type()==='error')errs.push(m.text())}); page.on('pageerror',e=>errs.push(e.message));
await page.goto('http://localhost:5173',{waitUntil:'domcontentloaded'});
await page.evaluate(()=>localStorage.setItem('dataviz_admin_token','testtoken'));
await page.goto(`http://localhost:5173/review/${ID}`,{waitUntil:'networkidle',timeout:30000});
await page.waitForTimeout(4000);
const figs = await page.$$('figure'); const fig = figs[FIG];
await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(600);
const box = await fig.boundingBox();

// Check what SVG/canvas element size the Vega chart actually rendered at
const vegaInfo = await page.evaluate(() => {
  const svgs = document.querySelectorAll('figure svg');
  return Array.from(svgs).map(svg => ({
    width: svg.getAttribute('width'),
    height: svg.getAttribute('height'),
    viewBox: svg.getAttribute('viewBox'),
    role: svg.getAttribute('role'),
    classes: svg.className,
    parentClass: svg.parentElement?.className,
    boundingRect: (() => { const r = svg.getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height}; })()
  }));
});
console.log('SVG elements in figure:', JSON.stringify(vegaInfo, null, 2));

// Check the actual Vega view container dimensions
const containerInfo = await page.evaluate((figIdx) => {
  const figs = document.querySelectorAll('figure');
  const fig = figs[figIdx];
  if (!fig) return null;
  const allEls = fig.querySelectorAll('[class*="vega"], [class*="vl-"], canvas, svg');
  return Array.from(allEls).map(el => ({
    tag: el.tagName,
    class: el.className,
    rect: (() => { const r = el.getBoundingClientRect(); return {x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)}; })()
  }));
}, FIG);
console.log('Vega containers:', JSON.stringify(containerInfo, null, 2));

// Check pointer-events on the path elements in SVG
const pathInfo = await page.evaluate((figIdx) => {
  const figs = document.querySelectorAll('figure');
  const fig = figs[figIdx];
  const paths = fig.querySelectorAll('path');
  const sample = Array.from(paths).slice(0, 5).map(p => ({
    d_start: (p.getAttribute('d')||'').slice(0,30),
    fill: p.style.fill || p.getAttribute('fill'),
    pointerEvents: window.getComputedStyle(p).pointerEvents,
    stroke: p.getAttribute('stroke'),
  }));
  return { total: paths.length, sample };
}, FIG);
console.log('Paths in figure:', JSON.stringify(pathInfo, null, 2));

// Check what element is at various map coordinates
const hitTests = [];
for (const [label, fx, fy] of [
  ['upper-left-landmass', 0.22, 0.35],
  ['africa-center', 0.50, 0.62],
  ['asia-china', 0.73, 0.37],
  ['australia', 0.78, 0.63],
  ['brazil', 0.29, 0.63],
]) {
  const absX = box.x + box.width * fx;
  const absY = box.y + box.height * fy;
  const elem = await page.evaluate(({x, y}) => {
    const el = document.elementFromPoint(x, y);
    if (!el) return null;
    return {
      tag: el.tagName,
      id: el.id,
      class: el.className,
      pointerEvents: window.getComputedStyle(el).pointerEvents,
      fill: el.getAttribute ? el.getAttribute('fill') : null,
      parent: el.parentElement ? { tag: el.parentElement.tagName, class: el.parentElement.className } : null
    };
  }, { x: absX, y: absY });
  hitTests.push({ label, fx, fy, elem });
}
console.log('Hit tests:', JSON.stringify(hitTests, null, 2));

// Screenshot with tooltip visible for a known-good spot vs known-bad
await page.mouse.move(box.x + box.width * 0.22, box.y + box.height * 0.35, {steps:5});
await page.waitForTimeout(500);
const tip1 = await page.$('#vg-tooltip-element');
console.log('US tooltip:', tip1 ? (await tip1.innerText()).replace(/\n/g,' | ') : 'NONE');
await page.screenshot({path:path.join(OUT,'stress-fig2d-us-hover.png'), clip:{x:box.x,y:box.y,width:box.width,height:box.height}});

await page.mouse.move(box.x + box.width * 0.50, box.y + box.height * 0.62, {steps:5});
await page.waitForTimeout(500);
const tip2 = await page.$('#vg-tooltip-element');
console.log('Africa (0.5,0.62) tooltip:', tip2 ? (await tip2.innerText()).replace(/\n/g,' | ') : 'NONE');
await page.screenshot({path:path.join(OUT,'stress-fig2d-africa-hover.png'), clip:{x:box.x,y:box.y,width:box.width,height:box.height}});

console.log('errors:', errs.length, errs.slice(0,5));
await b.close();
