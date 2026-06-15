import path from 'path'; import fs from 'fs'; import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const pw = await import(path.join(root,'frontend','node_modules','playwright','index.mjs'));
const OUT = path.join(root,'verification'); fs.mkdirSync(OUT,{recursive:true});
const ID='87a36f6e-12d3-4ba0-8da6-2ca96c3e330c'; const FIG=0;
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
await fig.screenshot({path:path.join(OUT,'stress-fig0-rest.png')});
const box = await fig.boundingBox();
// hover sweep: move across several x positions and capture tooltip each time
for (const [name,fx,fy] of [['left',0.25,0.4],['mid',0.5,0.4],['right',0.8,0.4],['low',0.5,0.75]]){
  await page.mouse.move(box.x+box.width*fx, box.y+box.height*fy, {steps:8});
  await page.waitForTimeout(500);
  await page.screenshot({path:path.join(OUT,`stress-fig0-hover-${name}.png`), clip:{x:box.x-20,y:box.y-20,width:Math.min(box.width+400,1240),height:box.height+120}});
}
// capture tooltip DOM text if present
const tip = await page.$('#vg-tooltip-element');
const tipText = tip ? await tip.innerText() : 'NONE';
console.log('tooltip html:', tipText);

// Try hovering right on the chart area more precisely
// Move to a specific data point area and wait longer
await page.mouse.move(box.x+box.width*0.5, box.y+box.height*0.4, {steps:20});
await page.waitForTimeout(1000);
const tip2 = await page.$('#vg-tooltip-element');
const tipText2 = tip2 ? await tip2.innerText() : 'NONE';
console.log('tooltip html (second attempt):', tipText2);

// Take a screenshot of the full viewport mid-hover to see tooltip position
await page.mouse.move(box.x+box.width*0.5, box.y+box.height*0.35, {steps:5});
await page.waitForTimeout(800);
await page.screenshot({path:path.join(OUT,'stress-fig0-hover-full.png')});

// Dump the raw spec to understand tooltip config
const specJson = await page.evaluate(() => {
  // Try to find vega view or spec via DOM
  const vegaEl = document.querySelector('.vega-embed');
  if (vegaEl && vegaEl._vgSpec) return JSON.stringify(vegaEl._vgSpec);
  // Try vegaEmbed view
  const views = window.__vegaViews__ || [];
  return null;
});
console.log('spec from DOM:', specJson ? specJson.substring(0, 500) : 'not found');

// Check tooltip element visibility and content more aggressively
const tooltipInfo = await page.evaluate(() => {
  const el = document.getElementById('vg-tooltip-element');
  if (!el) return {found: false};
  const style = window.getComputedStyle(el);
  return {
    found: true,
    display: style.display,
    visibility: style.visibility,
    opacity: style.opacity,
    innerHTML: el.innerHTML.substring(0, 1000),
    innerText: el.innerText.substring(0, 500),
  };
});
console.log('tooltip element info:', JSON.stringify(tooltipInfo, null, 2));

// mobile width
await page.setViewportSize({width:390,height:1400}); await page.waitForTimeout(1500);
await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(600);
await fig.screenshot({path:path.join(OUT,'stress-fig0-mobile.png')});
console.log('console/page errors:', errs.length, errs.slice(0,5));
await b.close();
