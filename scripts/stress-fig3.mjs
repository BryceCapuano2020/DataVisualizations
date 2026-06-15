import path from 'path'; import fs from 'fs'; import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname,'..');
const pw = await import(path.join(root,'frontend','node_modules','playwright','index.mjs'));
const OUT = path.join(root,'verification'); fs.mkdirSync(OUT,{recursive:true});
const ID='87a36f6e-12d3-4ba0-8da6-2ca96c3e330c'; const FIG=3;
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
await fig.screenshot({path:path.join(OUT,'stress-fig3-rest.png')});
// dump all <text> fill colors in the chart svg to identify dark text
const texts = await fig.evaluate(el=>{
  const out=[]; el.querySelectorAll('svg text').forEach(t=>{
    const f=getComputedStyle(t).fill; const s=(t.textContent||'').trim();
    if(s) out.push({text:s.slice(0,30), fill:f});
  }); return out;
});
console.log('TEXT FILLS:', JSON.stringify(texts,null,0));
const box = await fig.boundingBox();
for (const [name,fx,fy] of [['p1',0.2,0.5],['p2',0.5,0.5],['p3',0.8,0.5]]){
  await page.mouse.move(box.x+box.width*fx, box.y+box.height*fy, {steps:8});
  await page.waitForTimeout(500);
  await page.screenshot({path:path.join(OUT,`stress-fig3-hover-${name}.png`), clip:{x:box.x-20,y:box.y-20,width:Math.min(box.width+400,1240),height:box.height+120}});
  const tip = await page.$('#vg-tooltip-element'); console.log(name,'tooltip:', tip? (await tip.innerText()).replace(/\n/g,' | '):'NONE');
}
await page.setViewportSize({width:390,height:1400}); await page.waitForTimeout(1500);
await fig.scrollIntoViewIfNeeded(); await page.waitForTimeout(600);
await fig.screenshot({path:path.join(OUT,'stress-fig3-mobile.png')});
console.log('errors:', errs.length, errs.slice(0,5));
await b.close();
