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

// More targeted probing: scan a grid across Africa and Asia to find where tooltips appear
// Africa center roughly at 0.50,0.60 - try more spots
// Asia (India ~0.67,0.42, China ~0.72,0.36, Russia ~0.68,0.26)
const probes = [
  ['africa-west',0.47,0.58],
  ['africa-central',0.50,0.62],
  ['africa-south',0.52,0.68],
  ['india',0.67,0.44],
  ['china',0.73,0.37],
  ['russia',0.67,0.27],
  ['japan',0.80,0.35],
  ['brazil',0.29,0.63],
  ['europe-france',0.49,0.30],
  ['australia',0.78,0.63],
];

for (const [name,fx,fy] of probes){
  await page.mouse.move(box.x+box.width*fx, box.y+box.height*fy, {steps:5});
  await page.waitForTimeout(400);
  const tip = await page.$('#vg-tooltip-element');
  const tipText = tip ? (await tip.innerText()).replace(/\n/g,' | ') : 'NONE';
  // Check if hovered country has a highlight (stroke change) - look for any visual change
  console.log(name, `(${fx},${fy})`, 'tooltip:', tipText);
  await page.screenshot({path:path.join(OUT,`stress-fig2b-${name}.png`), clip:{x:box.x-10,y:box.y-10,width:box.width+20,height:box.height+20}});
}

// Check for hover highlight: move to Russia and check if stroke changes
await page.mouse.move(box.x+box.width*0.67, box.y+box.height*0.27, {steps:5});
await page.waitForTimeout(500);
await page.screenshot({path:path.join(OUT,'stress-fig2b-russia-hover.png'), clip:{x:box.x-10,y:box.y-10,width:box.width+20,height:box.height+20}});

// Check legend close-up
await page.screenshot({path:path.join(OUT,'stress-fig2b-legend.png'), clip:{
  x: box.x + box.width*0.73,
  y: box.y,
  width: box.width*0.27,
  height: box.height*0.5
}});

console.log('errors:', errs.length, errs.slice(0,5));
await b.close();
