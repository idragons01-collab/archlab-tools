// node render.js 나올폴더 → i16.png … i256.png (그다음 Pillow로 app.ico)
const { chromium } = require('playwright'); const fs = require('fs'), path = require('path');
(async () => {
  const out = process.argv[2], svg = fs.readFileSync(path.join(__dirname, 'icon.svg'), 'utf8');
  const b = await chromium.launch();
  for (const s of [16, 24, 32, 48, 64, 128, 256]) {
    const p = await b.newPage({ viewport: { width: s, height: s } });
    await p.setContent(`<html><body style="margin:0;background:transparent">${svg.replace('width="256" height="256"', `width="${s}" height="${s}"`)}</body></html>`);
    await p.screenshot({ path: path.join(out, `i${s}.png`), omitBackground: true }); await p.close();
  }
  await b.close();
})();
