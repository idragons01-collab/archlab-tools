// B급PDF 1.9 꽉 찬 그림 아이콘 스프라이트: node make_solid_icons.js  (Playwright 필요)
// 원본: icons_solid.js → ../assets/icons/solid_{small,square,small_mask,flat}@{배율}.png, solid.json
// (B급stamp·B급뷰가 쓰는 기존 그림 파일·index.json 은 건드리지 않는다)
const fs = require('fs'); const path = require('path'); const { chromium } = require('playwright');
const I = require('./icons_solid.js');
const names = Object.keys(I);
const VARIANTS = ['gray', 'gray_hover', 'orange', 'orange_hover', 'active', 'disabled'];
const SIZES = { small: [42, 36, 21, 0, '7px'], square: [44, 40, 24, 0, '7px'] }; // 칸, 바탕 크기, 아이콘, (안 씀), 모서리
const FCELL = 24, FS = 20;
const OUT = path.join(__dirname, '..', 'assets', 'icons');
// 꽉 찬 그림 아이콘 · 둥근 단추 테두리 없음. 마우스를 올리면 옅은 사각 바탕, 고른 도구는 주황빛 사각 바탕.
const INK = '#3c4049', INK_H = '#15171b';
const cssFor = (CELL, D, IC, RIM, RAD) => `
body{margin:0;background:transparent}
.grid{display:grid;grid-template-columns:repeat(${VARIANTS.length},${CELL}px);grid-auto-rows:${CELL}px}
.c{display:flex;align-items:center;justify-content:center}
.btn{width:${D}px;height:${D}px;border-radius:${RAD};display:flex;align-items:center;justify-content:center;color:${INK}}
.hover{background:rgba(40,50,70,.08);color:${INK_H}}
.active{background:rgba(255,106,31,.17);color:${INK_H};box-shadow:inset 0 0 0 1px rgba(255,106,31,.35)}
.disabled{opacity:.33}
.mask .btn{background:none!important;box-shadow:none!important;color:#000!important}
svg.ic{width:${IC}px;height:${IC}px;fill:currentColor;stroke:none;shape-rendering:geometricPrecision}
svg .s{fill:none;stroke:currentColor;stroke-linecap:round;stroke-linejoin:round;stroke-width:2.2}
svg .w2{stroke-width:2} svg .w24{stroke-width:2.4} svg .w26{stroke-width:2.6} svg .w28{stroke-width:2.8} svg .w3{stroke-width:3} svg .w34{stroke-width:3.4}
.fgrid{display:grid;grid-template-columns:repeat(2,${FCELL}px);grid-auto-rows:${FCELL}px}
svg.f{width:${FS}px;height:${FS}px;fill:currentColor;color:${INK}}
svg.f.o{color:#e8590c}`;
// 1.9.6 빛·그림자 입체: 반사광(spec)·그림자(shadow)만 따로 그린 시트. 색은 프로그램이 칠한다.
const defs = `<svg width="0" height="0" style="position:absolute"><defs>
<filter id="sp" x="-30%" y="-30%" width="160%" height="170%"><feGaussianBlur in="SourceAlpha" stdDeviation="0.7" result="bl"/>
<feSpecularLighting in="bl" surfaceScale="2.4" specularConstant="1.05" specularExponent="16" lighting-color="#ffffff" result="sp"><fePointLight x="-8" y="-14" z="18"/></feSpecularLighting>
<feComposite in="sp" in2="SourceAlpha" operator="in"/></filter>
<filter id="sh" x="-30%" y="-30%" width="160%" height="170%"><feGaussianBlur in="SourceAlpha" stdDeviation="1.1"/><feOffset dx="0.4" dy="1.4"/>
<feComponentTransfer><feFuncA type="linear" slope="0.38"/></feComponentTransfer></filter></defs></svg>`;
const cls = { gray: '', gray_hover: 'hover', orange: 'o', orange_hover: 'o hover', active: 'o active', disabled: 'disabled' };
const roundFor = (flt) => `<div class="grid" id="g">${names.map(n => VARIANTS.map(v =>
  `<div class="c"><div class="btn ${cls[v]}"><svg class="ic" viewBox="0 0 24 24" style="overflow:visible">${flt ? `<g filter="url(#${flt})">${I[n]}</g>` : I[n]}</svg></div></div>`).join('')).join('')}</div>`;
const flat = `<div class="fgrid" id="f">${names.map(n =>
  `<div class="c"><svg class="f" viewBox="0 0 24 24">${I[n]}</svg></div><div class="c"><svg class="f o" viewBox="0 0 24 24">${I[n]}</svg></div>`).join('')}</div>`;
(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch();
  for (const s of [1, 1.25, 1.5, 2]) {
    const p = await b.newPage({ viewport: { width: 800, height: 2400 }, deviceScaleFactor: s });
    for (const [kind, [CELL, D, IC, RIM, RAD]] of Object.entries(SIZES)) {
      await p.setContent(`<!DOCTYPE html><html><head><style>${cssFor(CELL, D, IC, RIM, RAD)}</style></head><body class="k-${kind}">${defs}${roundFor()}<div style="height:20px"></div>${flat}</body></html>`);
      await (await p.$('#g')).screenshot({ path: path.join(OUT, `solid_${kind}@${s}.png`), omitBackground: true });
      if (kind === 'small') await (await p.$('#f')).screenshot({ path: path.join(OUT, `solid_flat@${s}.png`), omitBackground: true });
      if (kind === 'small') {
        await p.setContent(`<!DOCTYPE html><html><head><style>${cssFor(CELL, D, IC, RIM, RAD)}</style></head><body class="k-small mask">${defs}${roundFor()}</body></html>`);
        await (await p.$('#g')).screenshot({ path: path.join(OUT, `solid_small_mask@${s}.png`), omitBackground: true });
        for (const [flt, nm] of [['sp', 'spec'], ['sh', 'shadow']]) {
          await p.setContent(`<!DOCTYPE html><html><head><style>${cssFor(CELL, D, IC, RIM, RAD)}</style></head><body class="k-small mask">${defs}${roundFor(flt)}</body></html>`);
          await (await p.$('#g')).screenshot({ path: path.join(OUT, `solid_small_${nm}@${s}.png`), omitBackground: true });
        }
      }
    }
    await p.close();
  }
  await b.close();
  fs.writeFileSync(path.join(OUT, 'solid.json'), JSON.stringify({ names, variants: VARIANTS, cell: SIZES.small[0], small_cell: SIZES.small[0], square_cell: SIZES.square[0], flat_cell: FCELL,
    flat_variants: ['gray', 'orange'], scales: [1, 1.25, 1.5, 2] }, null, 1));
  console.log('done', names.length);
})();
