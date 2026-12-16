// 단추 아이콘 스프라이트 만들기: node make_icons.js  (Playwright 필요)
// 결과: ../assets/icons/round@{배율}.png, flat@{배율}.png, index.json
const fs = require('fs'); const path = require('path'); const { chromium } = require('playwright');
const I = require('./icons.js');
const names = Object.keys(I);
const VARIANTS = ['gray', 'gray_hover', 'orange', 'orange_hover', 'active', 'disabled'];
const SIZES = { round: [60, 46, 24, 4, '50%'], small: [46, 36, 19, 3, '50%'], square: [46, 40, 28, 4, '10px'] }; // 칸, 단추 크기, 아이콘, 테두리, 모서리
const FCELL = 24, FS = 20;
const OUT = path.join(__dirname, '..', 'assets', 'icons');
const cssFor = (CELL, D, IC, RIM, RAD) => `
body{margin:0;background:transparent}
.grid{display:grid;grid-template-columns:repeat(${VARIANTS.length},${CELL}px);grid-auto-rows:${CELL}px}
.c{display:flex;align-items:center;justify-content:center}
.btn{position:relative;width:${D}px;height:${D}px;border-radius:${RAD};background:linear-gradient(160deg,#ffffff 0%,#eceef2 45%,#d3d5db 100%);
 box-shadow:0 4px 7px rgba(40,45,60,.22),0 1px 2px rgba(40,45,60,.16),inset 0 1px 1px #fff;display:flex;align-items:center;justify-content:center}
.btn::before{content:'';position:absolute;inset:${RIM}px;border-radius:${RAD === '50%' ? '50%' : `calc(${RAD} - ${RIM}px)`};background:linear-gradient(180deg,#f6f7f9,#e3e5ea);
 box-shadow:inset 0 1.5px 2px rgba(255,255,255,.9),inset 0 -1.5px 3px rgba(0,0,0,.06),0 1px 1px rgba(0,0,0,.08)}
.hover::before{background:linear-gradient(180deg,#ffffff,#eef0f3)}
.hover{box-shadow:0 5px 9px rgba(40,45,60,.26),0 1px 2px rgba(40,45,60,.16),inset 0 1px 1px #fff}
.active::before{background:linear-gradient(180deg,#dfe1e6,#eff0f3);box-shadow:inset 0 3px 5px rgba(0,0,0,.18),inset 0 -1px 2px rgba(255,255,255,.8)}
.active{box-shadow:0 2px 4px rgba(40,45,60,.16),inset 0 1px 1px #fff}
.disabled{opacity:.45}
/* 작은 단추(편집 줄): 바깥 그림자 최소 */
.k-small .btn{box-shadow:0 1px 1.5px rgba(40,45,60,.16),inset 0 1px 1px #fff}
.k-small .hover{box-shadow:0 1px 2px rgba(40,45,60,.22),inset 0 1px 1px #fff}
.k-small .active{box-shadow:0 0.5px 1px rgba(40,45,60,.14),inset 0 1px 1px #fff}
/* 맨 윗줄: 외곽 없이 아이콘만 (마우스를 올리면 옅은 바탕) */
.k-square .btn,.k-square .btn::before{background:none;box-shadow:none}
.k-square .hover::before{background:rgba(60,65,80,.07)}
.k-square .active::before{background:rgba(60,65,80,.12);box-shadow:none}
.k-square svg.ic{stroke:#7d818b;stroke-width:1.6}
.k-square .hover svg.ic{stroke:#4a4e57}
.k-square .o svg.ic{stroke:url(#og)}
/* 색을 바꾸는 단추용: 선만 (검정) */
.mask .btn,.mask .btn::before{background:none!important;box-shadow:none!important}
.mask svg.ic,.mask .o svg.ic{stroke:#000!important}
svg.ic{position:relative;width:${IC}px;height:${IC}px;fill:none;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round;stroke:#9a9da6}
.o svg.ic{stroke:url(#og)}
.fgrid{display:grid;grid-template-columns:repeat(2,${FCELL}px);grid-auto-rows:${FCELL}px}
svg.f{width:${FS}px;height:${FS}px;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;stroke:#8d9099}
svg.f.o{stroke:url(#og)}`;
const defs = `<svg width="0" height="0" style="position:absolute"><defs><linearGradient id="og" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="24" y2="24"><stop offset="0" stop-color="#ffa34a"/><stop offset="1" stop-color="#ff5a1f"/></linearGradient></defs></svg>`;
const cls = { gray: '', gray_hover: 'hover', orange: 'o', orange_hover: 'o hover', active: 'o active', disabled: 'disabled' };
const roundFor = () => `<div class="grid" id="g">${names.map(n => VARIANTS.map(v =>
  `<div class="c"><div class="btn ${cls[v]}"><svg class="ic" viewBox="0 0 24 24">${I[n]}</svg></div></div>`).join('')).join('')}</div>`;
const flat = `<div class="fgrid" id="f">${names.map(n =>
  `<div class="c"><svg class="f" viewBox="0 0 24 24">${I[n]}</svg></div><div class="c"><svg class="f o" viewBox="0 0 24 24">${I[n]}</svg></div>`).join('')}</div>`;
(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch();
  for (const s of [1, 1.25, 1.5, 2]) {
    const p = await b.newPage({ viewport: { width: 800, height: 2400 }, deviceScaleFactor: s });
    for (const [kind, [CELL, D, IC, RIM, RAD]] of Object.entries(SIZES)) {
      await p.setContent(`<!DOCTYPE html><html><head><style>${cssFor(CELL, D, IC, RIM, RAD)}</style></head><body class="k-${kind}">${defs}${roundFor()}<div style="height:20px"></div>${flat}</body></html>`);
      await (await p.$('#g')).screenshot({ path: path.join(OUT, `${kind}@${s}.png`), omitBackground: true });
      if (kind === 'small') {
        await p.setContent(`<!DOCTYPE html><html><head><style>${cssFor(CELL, D, IC, RIM, RAD)}</style></head><body class="k-small mask">${defs}${roundFor()}</body></html>`);
        await (await p.$('#g')).screenshot({ path: path.join(OUT, `small_mask@${s}.png`), omitBackground: true });
      }
      if (kind === 'round') await (await p.$('#f')).screenshot({ path: path.join(OUT, `flat@${s}.png`), omitBackground: true });
    }
    await p.close();
  }
  await b.close();
  fs.writeFileSync(path.join(OUT, 'index.json'), JSON.stringify({ names, variants: VARIANTS, cell: SIZES.round[0], small_cell: SIZES.small[0], square_cell: SIZES.square[0], flat_cell: FCELL,
    flat_variants: ['gray', 'orange'], scales: [1, 1.25, 1.5, 2] }, null, 1));
  console.log('done', names.length);
})();
