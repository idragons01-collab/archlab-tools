"""
PDF 도면 → DXF (벡터 선·문자, mm 실치수)
=========================================
캐드에서 출력한 벡터 PDF의 선과 문자를 DXF로 옮긴다(스캔한 그림 PDF는 선이 없어 변환되지 않음).
- 축척: 페이지 안 '1/100' 같은 문자를 찾아 실치수(mm)로 키운다. 없으면 기본 1/100(--scale로 지정).
- 레이어: PDF에 캐드 레이어(OCG)가 있으면 그 이름, 없으면 선 색깔별 'PDF_색_RRGGBB'.
- 도면명: 페이지에서 '평면도·정면도·배면도·좌측면도·우측면도·단면도·지붕' 문자를 찾아 도곽 블록(도면명·축척 속성)을 만들어
  dxf2skp 엔진이 시트를 찾을 수 있게 한다. 페이지마다 가로로 이어 붙인다.

  python pdf2dxf.py 도면.pdf 도면.dxf [--scale 100]
"""
from __future__ import annotations
import math, re
from collections import Counter

SHEET_WORDS = ["평면도", "정면도", "배면도", "좌측면도", "우측면도", "단면도", "지붕", "배치도"]


def _scale_of(page, default):
    txt = page.get_text("text")
    found = [int(m) for m in re.findall(r"1\s*/\s*(\d{2,4})\b", txt) if 10 <= int(m) <= 5000]
    return Counter(found).most_common(1)[0][0] if found else default


def _title_of(page):
    best = None
    for b in page.get_text("dict").get("blocks", []):
        for ln in b.get("lines", []):
            for sp in ln.get("spans", []):
                t = sp.get("text", "").replace(" ", "")
                if any(w in t for w in SHEET_WORDS) and len(t) <= 20:
                    if best is None or sp.get("size", 0) > best[1]:
                        best = (t, sp.get("size", 0))
    return best[0] if best else None


def _layer(d):
    lay = d.get("layer")
    if lay:
        return str(lay).strip()[:250] or "PDF"
    c = d.get("color") or d.get("fill") or (0, 0, 0)
    try:
        return "PDF_색_%02X%02X%02X" % tuple(int(max(0, min(1, v)) * 255) for v in c[:3])
    except Exception:
        return "PDF"


def _bezier(p0, p1, p2, p3, n=8):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def pdf_to_dxf(pdf, out, scale=None, default_scale=100, log=print):
    import ezdxf
    import pymupdf
    doc = pymupdf.open(pdf)
    dxf = ezdxf.new("R2018", setup=True)
    dxf.units = ezdxf.units.MM
    dxf.header["$INSUNITS"] = 4
    msp = dxf.modelspace()
    if "Malgun" not in dxf.styles:
        dxf.styles.add("Malgun", font="malgun.ttf")
    layers = set()

    def L(name):
        if name not in layers:
            if name not in dxf.layers:
                dxf.layers.add(name)
            layers.add(name)
        return name

    ox = 0.0
    n_seg = n_txt = 0
    summary = []
    for pno, page in enumerate(doc, 1):
        sc = scale or _scale_of(page, default_scale)
        k = 25.4 / 72.0 * sc
        H = page.rect.height
        P = lambda p: (ox + p[0] * k, (H - p[1]) * k)  # noqa: E731
        for d in page.get_drawings():
            lay = L(_layer(d))
            for it in d.get("items", []):
                op = it[0]
                if op == "l":
                    msp.add_line(P(it[1]), P(it[2]), dxfattribs={"layer": lay}); n_seg += 1
                elif op == "re":
                    r = it[1]
                    pts = [P((r.x0, r.y0)), P((r.x1, r.y0)), P((r.x1, r.y1)), P((r.x0, r.y1))]
                    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": lay}); n_seg += 4
                elif op == "qu":
                    q = it[1]
                    pts = [P(q.ul), P(q.ur), P(q.lr), P(q.ll)]
                    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": lay}); n_seg += 4
                elif op == "c":
                    pts = [P(p) for p in _bezier(it[1], it[2], it[3], it[4])]
                    msp.add_lwpolyline(pts, close=False, dxfattribs={"layer": lay}); n_seg += 8
        for b in page.get_text("dict").get("blocks", []):
            for ln in b.get("lines", []):
                for sp in ln.get("spans", []):
                    t = sp.get("text", "").strip()
                    if not t:
                        continue
                    x0, y0, x1, y1 = sp["bbox"]
                    msp.add_text(t, height=max(sp.get("size", 2) * 0.7 * k, 1),
                                 dxfattribs={"layer": L("PDF_문자"), "style": "Malgun", "insert": P((x0, y1))})
                    n_txt += 1
        title = _title_of(page)
        W = page.rect.width * k
        if title:
            # 도곽 블록(도면명·축척 속성) — dxf2skp 엔진이 시트 범위를 찾는 데 사용
            bn = f"PDF_SHEET_{pno}"
            blk = dxf.blocks.new(bn)
            blk.add_lwpolyline([(0, 0), (W, 0), (W, H * k), (0, H * k)], close=True, dxfattribs={"layer": L("PDF_도곽")})
            blk.add_attdef("TITLE", (W * 0.8, H * k * 0.05), dxfattribs={"height": 5 * sc})
            blk.add_attdef("SCALE", (W * 0.9, H * k * 0.05), dxfattribs={"height": 5 * sc})
            ins = msp.add_blockref(bn, (ox, 0), dxfattribs={"layer": L("PDF_도곽")})
            ins.add_auto_attribs({"TITLE": title, "SCALE": f"1/{sc}"})
        summary.append(f"{pno}쪽 1/{sc}" + (f" {title}" if title else ""))
        ox += W + 20 * sc  # 다음 쪽은 오른쪽에 (종이 20mm 간격)
    dxf.saveas(out)
    log(f"  PDF → DXF: {len(doc)}쪽, 선 약 {n_seg}개, 문자 {n_txt}개, 레이어 {len(layers)}개 ({', '.join(summary)})")
    if n_seg == 0:
        log("  ⚠ PDF에 벡터 선이 없습니다(스캔 그림 PDF). 캐드에서 출력한 PDF나 DWG/DXF를 넣어 주세요.")
    return out, n_seg


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf"); ap.add_argument("dxf"); ap.add_argument("--scale", type=int)
    a = ap.parse_args()
    pdf_to_dxf(a.pdf, a.dxf, a.scale)
