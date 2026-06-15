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
console.log('Figure bounding box:', JSON.stringify(box));

// Systematic grid scan to find tooltip boundary
// Scan columns left to right, rows top to bottom
const results = {};
for (let fx = 0.1; fx <= 0.9; fx += 0.1) {
  for (let fy = 0.2; fy <= 0.8; fy += 0.1) {
    await page.mouse.move(box.x+box.width*fx, box.y+box.height*fy, {steps:3});
    await page.waitForTimeout(250);
    const tip = await page.$('#vg-tooltip-element');
    const tipText = tip ? (await tip.innerText()).split('\n')[0].trim() : '-';
    const key = `(${fx.toFixed(1)},${fy.toFixed(1)})`;
    results[key] = tipText;
  }
}

// Print as grid
console.log('\nGrid scan (country name or - for no tooltip):');
const fxVals = [0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8,0.9];
const fyVals = [0.2,0.3,0.4,0.5,0.6,0.7,0.8];
// header
process.stdout.write('fy\\fx  ');
for (const fx of fxVals) process.stdout.write(fx.toFixed(1).padEnd(12));
process.stdout.write('\n');
for (const fy of fyVals) {
  process.stdout.write(fy.toFixed(1) + '    ');
  for (const fx of fxVals) {
    const key = `(${fx.toFixed(1)},${fy.toFixed(1)})`;
    process.stdout.write((results[key]||'-').slice(0,11).padEnd(12));
  }
  process.stdout.write('\n');
}

// Also check hover highlight: hover over a country and check if there's a stroke change
// Move to where we know there's a country (Kazakhstan worked at 0.52,0.32)
await page.mouse.move(box.x + box.width*0.52, box.y + box.height*0.32, {steps:5});
await page.waitForTimeout(500);
await page.screenshot({path:path.join(OUT,'stress-fig2c-hover-highlight.png'), clip:{x:box.x+box.width*0.3,y:box.y+box.height*0.2,width:box.width*0.35,height:box.height*0.25}});

console.log('\nerrors:', errs.length, errs.slice(0,5));
await b.close();
