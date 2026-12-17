const { chromium } = require('playwright'); const fs=require('fs');
(async()=>{const b=await chromium.launch();const svg=fs.readFileSync('/tmp/icon/icon.svg','utf8');
for (const s of [16,24,32,48,64,128,256]){const p=await b.newPage({viewport:{width:s,height:s}});
await p.setContent(`<html><body style="margin:0;background:transparent">${svg.replace('width="256" height="256"',`width="${s}" height="${s}"`)}</body></html>`);
await p.screenshot({path:`/tmp/icon/i${s}.png`,omitBackground:true});await p.close();}
await b.close();})();
