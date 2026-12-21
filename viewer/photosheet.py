"""사진대지를 엑셀(xlsx)·한글(hwpx)로 저장. 설명 글은 그 프로그램에서 그대로 고칠 수 있다.

두 형식 모두 압축(zip) 안에 XML과 사진을 담은 것이라 따로 꾸러미를 쓰지 않고 직접 만든다.
"""
from __future__ import annotations

import io
import math
import os
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image

import photocore as P

FORMATS = {"PDF": ".pdf", "엑셀": ".xlsx", "한글": ".hwpx"}
PAPERS = {"A4": (210, 297, 9), "A3": (297, 420, 8)}  # 세로 기준 가로·세로 mm, 엑셀 용지 번호
XH = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def make(items: list[P.SheetItem], out: Path, title: str = "사 진 대 지", project: str = "", per_page: int = 2,
         landscape: bool = False, show_date: bool = True, progress: P.Progress = None, label: str = "공 사 명",
         paper: str = "A4") -> int:
    """확장자에 맞는 형식으로 저장하고 쪽 수를 돌려준다."""
    out = Path(out)
    fn = {".xlsx": _xlsx, ".hwpx": _hwpx}.get(out.suffix.lower())
    if fn is None:
        return P.make_photo_sheet(items, out, title, project, per_page, landscape, show_date, progress=progress, label=label, paper=paper)
    cols, rows = P.SHEET_LAYOUTS.get(per_page, (1, 2))
    if landscape and cols < rows:
        cols, rows = rows, cols
    part = out.with_name(out.name + ".part")  # 다 만든 뒤에 이름을 바꿔, 실패해도 반쪽 파일이 남지 않게
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            pages = fn(z, items, title, project, cols, rows, landscape, show_date, progress, label, paper)
        os.replace(part, out)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return pages


def _t(s: str) -> str:
    """XML에 넣을 글 (쓸 수 없는 글자는 뺀다)."""
    return escape("".join(c for c in str(s) if ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF and ord(c) < 0xFFFE or c == "\t"),
                  {'"': "&quot;"})


def _photo(path: Path, box: tuple[float, float]) -> tuple[bytes, float, float] | None:
    """(JPG, 너비mm, 높이mm). box 안에 비율대로 넣는다. 열 수 없으면 None."""
    try:
        im = P.open_image(path)
        if "A" in im.getbands():
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        im = im.convert("RGB")
        im.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
    except Exception:  # noqa: BLE001
        return None
    s = min(box[0] / im.width, box[1] / im.height)
    return buf.getvalue(), im.width * s, im.height * s


# ------------------------------------------------------------------ 엑셀
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


def _rels(items) -> str:
    return (XH + f'<Relationships xmlns="{_REL}">'
            + "".join(f'<Relationship Id="{i}" Type="{_R}/{t}" Target="{g}"/>' for i, t, g in items) + "</Relationships>")


def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _xlsx(z, items, title, project, cols, rows, landscape, show_date, progress, label, paper="A4") -> int:
    a, b, size_no = PAPERS.get(paper, PAPERS["A4"])
    pw, ph = (b, a) if landscape else (a, b)
    margin, gap, title_h, info_h, cap_h = 12, 4, 13, 8, 8
    w, h = pw - 2 * margin - 5, ph - 2 * margin - 9        # 프린터마다 조금씩 달라 여유를 둔다
    cw = (w - gap * (cols - 1)) / cols
    photo_h = (h - title_h - info_h - 2 - gap * (rows - 1)) / rows - cap_h
    split = math.ceil(photo_h / 130)                       # 엑셀은 한 줄이 144mm까지만 된다
    no_w, date_w = 13, 24 if show_date else 0
    widths, first = [], []                                 # 사진 한 칸 = 번호 | 설명 | 날짜
    for c in range(cols):
        if c:
            widths.append(gap)
        first.append(len(widths))
        widths += [no_w, cw - no_w - date_w] + ([date_w] if show_date else [])
    span = 3 if show_date else 2
    last = len(widths) - 1
    px = [round(v / 25.4 * 96 * 0.95) for v in widths]     # 인쇄하면 화면보다 5%쯤 넓어진다
    row_xml, merges, breaks, anchors = [], [], [], []
    n_row = 0

    def add_row(height_mm, cells):
        """cells: {열: (글, 모양)}"""
        nonlocal n_row
        n_row += 1
        body = "".join(f'<c r="{_col(c)}{n_row}" s="{s}"' + (f' t="inlineStr"><is><t xml:space="preserve">{_t(v)}</t></is></c>' if v else "/>")
                       for c, (v, s) in sorted(cells.items()))
        row_xml.append(f'<row r="{n_row}" ht="{height_mm / 25.4 * 72:.2f}" customHeight="1">{body}</row>')

    def merge(c0, r0, c1, r1):
        if (c0, r0) != (c1, r1):
            merges.append(f'<mergeCell ref="{_col(c0)}{r0}:{_col(c1)}{r1}"/>')
    pages = max(1, math.ceil(len(items) / (cols * rows)))
    for pg in range(pages):
        add_row(title_h, {c: (title if c == 0 else "", 1) for c in range(last + 1)})
        merge(0, n_row, last, n_row)
        right = max(1, last - (1 if last > 2 else 0))      # 쪽 번호가 들어갈 첫 칸
        add_row(info_h, {c: ((f"{label} :  {project}" if project else "") if c == 0 else
                             f"{pg + 1} / {pages}" if c == right else "", 2 if c < right else 3) for c in range(last + 1)})
        merge(0, n_row, right - 1, n_row)
        merge(right, n_row, last, n_row)
        add_row(2, {})
        for r in range(rows):
            if r:
                add_row(gap, {})
            top = n_row + 1
            for k in range(split):
                add_row(photo_h / split, {c + j: ("", 4) for c in first for j in range(span)})
            cells = {}
            for c, c0 in enumerate(first):
                merge(c0, top, c0 + span - 1, top + split - 1)
                i = pg * cols * rows + r * cols + c
                it = items[i] if i < len(items) else None
                cells[c0] = (f"No.{i + 1}" if it else "", 5)
                cells[c0 + 1] = (it.caption if it else "", 6)
                if show_date:
                    cells[c0 + 2] = (it.date if it else "", 5)
                if it is None:
                    continue
                got = _photo(it.path, (cw - 4, photo_h - 4))
                if got:
                    anchors.append((c0, top - 1, got, (cw - got[1]) / 2, (photo_h - got[2]) / 2))
                if progress:
                    progress(i + 1, len(items))
            add_row(cap_h, cells)
        if pg + 1 < pages:
            breaks.append(f'<brk id="{n_row}" max="16383" man="1"/>')

    emu = lambda mm: round(mm * 36000)
    drawing, rel = [], []
    for k, (c0, r0, (data, iw, ih), dx, dy) in enumerate(anchors, 1):
        z.writestr(f"xl/media/image{k}.jpeg", data, zipfile.ZIP_STORED)
        rel.append((f"rId{k}", "image", f"../media/image{k}.jpeg"))
        # 왼쪽 자리가 첫 칸(번호)보다 넓으면 다음 칸부터 센다
        c, left, rr, down = c0, dx, r0, dy
        while c < last and left >= widths[c]:
            left -= widths[c]
            c += 1
        while down >= photo_h / split:
            down -= photo_h / split
            rr += 1
        drawing.append(
            f'<xdr:oneCellAnchor><xdr:from><xdr:col>{c}</xdr:col><xdr:colOff>{emu(left)}</xdr:colOff><xdr:row>{rr}</xdr:row>'
            f'<xdr:rowOff>{emu(down)}</xdr:rowOff></xdr:from><xdr:ext cx="{emu(iw)}" cy="{emu(ih)}"/><xdr:pic><xdr:nvPicPr>'
            f'<xdr:cNvPr id="{k + 1}" name="사진 {k}"/><xdr:cNvPicPr><a:picLocks noChangeAspect="1"/></xdr:cNvPicPr></xdr:nvPicPr>'
            f'<xdr:blipFill><a:blip r:embed="rId{k}"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill><xdr:spPr><a:xfrm>'
            f'<a:off x="0" y="0"/><a:ext cx="{emu(iw)}" cy="{emu(ih)}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            f'</xdr:spPr></xdr:pic><xdr:clientData/></xdr:oneCellAnchor>')
    if drawing:
        z.writestr("xl/drawings/drawing1.xml", XH + '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/'
                   f'spreadsheetDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="{_R}">'
                   + "".join(drawing) + "</xdr:wsDr>")
        z.writestr("xl/drawings/_rels/drawing1.xml.rels", _rels(rel))
        z.writestr("xl/worksheets/_rels/sheet1.xml.rels", _rels([("rId1", "drawing", "../drawings/drawing1.xml")]))
    m = margin / 25.4
    z.writestr("xl/worksheets/sheet1.xml", XH + f'<worksheet xmlns="{_S}" xmlns:r="{_R}"><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetViews><sheetView showGridLines="0" '
               'workbookViewId="0"/></sheetViews><sheetFormatPr defaultRowHeight="13.5"/><cols>'
               + "".join(f'<col min="{i + 1}" max="{i + 1}" width="{p / 7:.4f}" customWidth="1"/>' for i, p in enumerate(px))
               + f'</cols><sheetData>{"".join(row_xml)}</sheetData><mergeCells count="{len(merges)}">{"".join(merges)}</mergeCells>'
               f'<printOptions horizontalCentered="1"/><pageMargins left="{m:.3f}" right="{m:.3f}" top="{m:.3f}" bottom="{m:.3f}" '
               f'header="0.2" footer="0.2"/><pageSetup paperSize="{size_no}" orientation="{"landscape" if landscape else "portrait"}" fitToWidth="1" fitToHeight="0"/>'
               + (f'<rowBreaks count="{len(breaks)}" manualBreakCount="{len(breaks)}">{"".join(breaks)}</rowBreaks>' if breaks else "")
               + ('<drawing r:id="rId1"/>' if drawing else "") + "</worksheet>")
    side = lambda on: "".join(f'<{s} style="thin"><color rgb="FF444444"/></{s}>' if on else f"<{s}/>"
                              for s in ("left", "right", "top", "bottom")) + "<diagonal/>"
    font = lambda size, bold=False, name="맑은 고딕": f'<font>{"<b/>" if bold else ""}<sz val="{size}"/><name val="{name}"/></font>'
    xf = lambda f, b, h, wrap=0: (f'<xf numFmtId="0" fontId="{f}" fillId="0" borderId="{b}" xfId="0" applyFont="1" applyBorder="1" '
                                  f'applyAlignment="1"><alignment horizontal="{h}" vertical="center" shrinkToFit="{wrap}"/></xf>')
    z.writestr("xl/styles.xml", XH + f'<styleSheet xmlns="{_S}"><fonts count="4">{font(10, name="Arial")}{font(18, True)}{font(10)}{font(9)}'
               '</fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
               f'</fills><borders count="3"><border>{side(False)}</border><border>{side(True)}</border><border><left/><right/><top/>'
               '<bottom style="medium"><color rgb="FF222222"/></bottom><diagonal/></border></borders><cellStyleXfs count="1">'
               '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="7">'
               '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
               + xf(1, 0, "center") + xf(2, 2, "left") + xf(2, 2, "right") + xf(3, 1, "center") + xf(3, 1, "center", 1) + xf(3, 1, "left", 1)
               + '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    z.writestr("xl/workbook.xml", XH + f'<workbook xmlns="{_S}" xmlns:r="{_R}"><sheets><sheet name="사진대지" sheetId="1" r:id="rId1"/>'
               f'</sheets><definedNames><definedName name="_xlnm.Print_Area" localSheetId="0">사진대지!$A$1:${_col(last)}${n_row}'
               '</definedName></definedNames></workbook>')
    z.writestr("xl/_rels/workbook.xml.rels", _rels([("rId1", "worksheet", "worksheets/sheet1.xml"), ("rId2", "styles", "styles.xml")]))
    z.writestr("_rels/.rels", _rels([("rId1", "officeDocument", "xl/workbook.xml")]))
    ct = "application/vnd.openxmlformats-officedocument."
    z.writestr("[Content_Types].xml", XH + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/><Default Extension="jpeg" ContentType="image/jpeg"/>'
               f'<Override PartName="/xl/workbook.xml" ContentType="{ct}spreadsheetml.sheet.main+xml"/>'
               f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{ct}spreadsheetml.worksheet+xml"/>'
               f'<Override PartName="/xl/styles.xml" ContentType="{ct}spreadsheetml.styles+xml"/>'
               + (f'<Override PartName="/xl/drawings/drawing1.xml" ContentType="{ct}drawing+xml"/>' if drawing else "") + "</Types>")
    return pages


# ------------------------------------------------------------------ 한글 (HWPX)
_NS = " ".join(f'xmlns:{k}="{v}"' for k, v in (
    ("ha", "http://www.hancom.co.kr/hwpml/2011/app"), ("hp", "http://www.hancom.co.kr/hwpml/2011/paragraph"),
    ("hp10", "http://www.hancom.co.kr/hwpml/2016/paragraph"), ("hs", "http://www.hancom.co.kr/hwpml/2011/section"),
    ("hc", "http://www.hancom.co.kr/hwpml/2011/core"), ("hh", "http://www.hancom.co.kr/hwpml/2011/head"),
    ("hpf", "http://www.hancom.co.kr/schema/2011/hpf"), ("opf", "http://www.idpf.org/2007/opf/"),
    ("hwpunitchar", "http://www.hancom.co.kr/hwpml/2016/HwpUnitChar")))
_CHARS = ((1800, 1), (1000, 0), (900, 0), (100, 0), (700, 0), (500, 0))  # 제목, 공사명, 표 글, 아주 작은 빈 줄, 긴 설명 둘
_TABLE = 0.95  # 쪽에 꽉 차 보이지 않게 표를 가로세로로 이만큼 줄인다
_PARAS = (("CENTER", 130), ("LEFT", 130), ("RIGHT", 130), ("CENTER", 100))


def _caption_char(text: str, width_mm: float) -> int:
    """설명이 길면 칸이 커져 다음 쪽으로 밀리므로 작은 글씨를 고른다 (9pt 한 줄 → 7pt 두 줄 → 5pt 세 줄)."""
    em = sum(1 if ord(c) > 0x2000 else 0.6 for c in text)
    room = width_mm - 3
    return 2 if em * 9 * 0.353 <= room else 4 if em * 7 * 0.353 <= room * 1.8 else 5


def _u(mm: float) -> int:
    return round(mm * 7200 / 25.4)


def hwpx_pic(name: str, data: bytes, iw: float, ih: float, i: int) -> str:
    """글자처럼 들어가는 그림 하나 (BinData/{name}.jpg, 너비·높이 mm). 양식 채우기(markform)도 같이 쓴다."""
    with Image.open(io.BytesIO(data)) as im:
        ow, oh = im.width * 75, im.height * 75
    a, b = _u(iw), _u(ih)
    one = 'e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"'
    return (f'<hp:pic id="{i}" zOrder="{i}" numberingType="PICTURE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
            f'dropcapstyle="None" href="" groupLevel="0" instid="{i}" reverse="0"><hp:offset x="0" y="0"/><hp:orgSz width="{ow}" '
            f'height="{oh}"/><hp:curSz width="{a}" height="{b}"/><hp:flip horizontal="0" vertical="0"/><hp:rotationInfo angle="0" '
            f'centerX="{a // 2}" centerY="{b // 2}" rotateimage="1"/><hp:renderingInfo><hc:transMatrix {one}/><hc:scaMatrix '
            f'e1="{a / ow:.6f}" e2="0" e3="0" e4="0" e5="{b / oh:.6f}" e6="0"/><hc:rotMatrix {one}/></hp:renderingInfo>'
            f'<hc:img binaryItemIDRef="{name}" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/><hp:imgRect><hc:pt0 x="0" y="0"/>'
            f'<hc:pt1 x="{ow}" y="0"/><hc:pt2 x="{ow}" y="{oh}"/><hc:pt3 x="0" y="{oh}"/></hp:imgRect><hp:imgClip left="0" '
            f'right="{ow}" top="0" bottom="{oh}"/><hp:inMargin left="0" right="0" top="0" bottom="0"/><hp:imgDim dimwidth="{ow}" '
            f'dimheight="{oh}"/><hp:effects/><hp:sz width="{a}" widthRelTo="ABSOLUTE" height="{b}" heightRelTo="ABSOLUTE" '
            'protect="0"/><hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
            'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/><hp:outMargin '
            'left="0" right="0" top="0" bottom="0"/><hp:shapeComment/></hp:pic>')


def _hwpx_header() -> str:
    langs = ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER")
    seven = lambda v: " ".join(f'{k.lower()}="{v}"' for k in langs)
    fonts = "".join(f'<hh:fontface lang="{k}" fontCnt="1"><hh:font id="0" face="맑은 고딕" type="TTF" isEmbedded="0"/></hh:fontface>'
                    for k in langs)

    def fill(i, sides):
        b = "".join(f'<hh:{s}Border type="{"SOLID" if s in sides else "NONE"}" width="{sides.get(s, "0.12 mm")}" color="#333333"/>'
                    for s in ("left", "right", "top", "bottom"))
        return (f'<hh:borderFill id="{i}" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0"><hh:slash type="NONE" '
                f'Crooked="0" isCounter="0"/><hh:backSlash type="NONE" Crooked="0" isCounter="0"/>{b}'
                '<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/></hh:borderFill>')
    thin = {s: "0.12 mm" for s in ("left", "right", "top", "bottom")}
    chars = "".join(
        f'<hh:charPr id="{i}" height="{h}" textColor="#000000" shadeColor="none" useFontSpace="0" useKerning="0" symMark="NONE" '
        f'borderFillIDRef="1"><hh:fontRef {seven(0)}/><hh:ratio {seven(100)}/><hh:spacing {seven(0)}/><hh:relSz {seven(100)}/>'
        f'<hh:offset {seven(0)}/>{"<hh:bold/>" if b else ""}<hh:underline type="NONE" shape="SOLID" color="#000000"/>'
        '<hh:strikeout shape="NONE" color="#000000"/><hh:outline type="NONE"/><hh:shadow type="NONE" color="#B2B2B2" offsetX="10" '
        'offsetY="10"/></hh:charPr>' for i, (h, b) in enumerate(_CHARS))
    zero = "".join(f'<hc:{k} value="0" unit="HWPUNIT"/>' for k in ("intent", "left", "right", "prev", "next"))
    paras = "".join(
        f'<hh:paraPr id="{i}" tabPrIDRef="0" condense="0" fontLineHeight="0" snapToGrid="0" suppressLineNumbers="0" checked="0">'
        f'<hh:align horizontal="{a}" vertical="BASELINE"/><hh:heading type="NONE" idRef="0" level="0"/><hh:breakSetting '
        'breakLatinWord="KEEP_WORD" breakNonLatinWord="KEEP_WORD" widowOrphan="0" keepWithNext="0" keepLines="0" pageBreakBefore="0" '
        f'lineWrap="BREAK"/><hh:autoSpacing eAsianEng="0" eAsianNum="0"/><hh:margin>{zero}</hh:margin><hh:lineSpacing type="PERCENT" '
        f'value="{ls}" unit="HWPUNIT"/><hh:border borderFillIDRef="1" offsetLeft="0" offsetRight="0" offsetTop="0" offsetBottom="0" '
        'connect="0" ignoreMargin="0"/></hh:paraPr>' for i, (a, ls) in enumerate(_PARAS))
    return (XH + f'<hh:head {_NS} version="1.4" secCnt="1"><hh:beginNum page="1" footnote="1" endnote="1" pic="1" tbl="1" equation="1"/>'
            f'<hh:refList><hh:fontfaces itemCnt="7">{fonts}</hh:fontfaces><hh:borderFills itemCnt="2">{fill(1, {})}{fill(2, thin)}'
            f'</hh:borderFills><hh:charProperties itemCnt="{len(_CHARS)}">{chars}</hh:charProperties>'
            '<hh:tabProperties itemCnt="1"><hh:tabPr id="0" autoTabLeft="0" autoTabRight="0"/></hh:tabProperties>'
            f'<hh:paraProperties itemCnt="{len(_PARAS)}">{paras}</hh:paraProperties><hh:styles itemCnt="1"><hh:style id="0" type="PARA" '
            'name="바탕글" engName="Normal" paraPrIDRef="1" charPrIDRef="1" nextStyleIDRef="0" langID="1042" lockForm="0"/></hh:styles>'
            '</hh:refList><hh:compatibleDocument targetProgram="HWP201X"><hh:layoutCompatibility/></hh:compatibleDocument>'
            '<hh:docOption><hh:linkinfo path="" pageInherit="0" footnoteInherit="0"/></hh:docOption></hh:head>')


def _hwpx(z, items, title, project, cols, rows, landscape, show_date, progress, label, paper="A4") -> int:
    pa, pb, _no = PAPERS.get(paper, PAPERS["A4"])
    pw, ph = (pb, pa) if landscape else (pa, pb)
    side, edge, title_h, info_h, cap_h = 15, 12, 13, 8, 8
    w, h = (pw - 2 * side) * _TABLE, ph - 2 * edge
    cw, photo_h = w / cols, (h - title_h - info_h - 8) / rows * _TABLE - cap_h
    low, foot = 8, 8                                       # 종이 아래 여백과 쪽 번호 자리
    no_w, date_w = 13, 24 if show_date else 0
    span = 3 if show_date else 2
    z.writestr("mimetype", "application/hwp+zip", zipfile.ZIP_STORED)
    pid = iter(range(1, 10 ** 9))
    images: list[str] = []
    sec = (f'<hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="1134" tabStop="8000" outlineShapeIDRef="0" memoShapeIDRef="0" '
           'textVerticalWidthHead="0" masterPageCnt="0"><hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/><hp:startNum '
           'pageStartsOn="BOTH" page="0" pic="0" tbl="0" equation="0"/><hp:visibility hideFirstHeader="0" hideFirstFooter="0" '
           'hideFirstMasterPage="0" border="SHOW_ALL" fill="SHOW_ALL" hideFirstPageNum="0" hideFirstEmptyLine="0" showLineNumber="0"/>'
           # 한글은 가로 용지도 종이 크기는 세로 기준으로 적고 방향만 바꾼다
           f'<hp:pagePr landscape="{"NARROWLY" if landscape else "WIDELY"}" width="{_u(pa)}" height="{_u(pb)}" gutterType="LEFT_ONLY">'
           f'<hp:margin header="0" footer="{_u(foot)}" gutter="0" left="{_u(side)}" right="{_u(side)}" top="{_u(edge)}" bottom="{_u(low)}"/>'
           '</hp:pagePr></hp:secPr><hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" sameSz="1" sameGap="0"/></hp:ctrl>')

    def para(align, char, inner="", new_page=False, text=None):
        body = inner + (f"<hp:t>{_t(text)}</hp:t>" if text else "")
        return (f'<hp:p id="{next(pid)}" paraPrIDRef="{align}" styleIDRef="0" pageBreak="{int(new_page)}" columnBreak="0" merged="0">'
                f'<hp:run charPrIDRef="{char}">{body}</hp:run></hp:p>')

    def footer():
        """문서 아래쪽 가운데의 '1 / 52'. 한글이 세는 번호라 쪽을 더하거나 지워도 맞는다."""
        num = lambda kind, n: (f'<hp:ctrl><hp:autoNum num="{n}" numType="{kind}"><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" '
                               'suffixChar="" supscript="0"/></hp:autoNum></hp:ctrl>')
        return ('<hp:ctrl><hp:footer id="1" applyPageType="BOTH"><hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" '
                f'vertAlign="BOTTOM" linkListIDRef="0" linkListNextIDRef="0" textWidth="{_u(pw - 2 * side)}" textHeight="{_u(foot)}" '
                f'hasTextRef="0" hasNumRef="0">{para(0, 1, num("PAGE", 1) + "<hp:t> / </hp:t>" + num("TOTAL_PAGE", pages))}</hp:subList>'
                '</hp:footer></hp:ctrl>')

    def cell(c, r, wide, high, inner, colspan=1, border=2):
        return (f'<hp:tc name="" header="0" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="{border}"><hp:subList id="" '
                'textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" linkListNextIDRef="0" textWidth="0" '
                f'textHeight="0" hasTextRef="0" hasNumRef="0">{inner}</hp:subList><hp:cellAddr colAddr="{c}" rowAddr="{r}"/><hp:cellSpan '
                f'colSpan="{colspan}" rowSpan="1"/><hp:cellSz width="{_u(wide)}" height="{_u(high)}"/><hp:cellMargin left="283" '
                'right="283" top="141" bottom="141"/></hp:tc>')

    def table(trs, n_col, high):
        i = next(pid)
        return para(3, 3, f'<hp:tbl id="{i}" zOrder="{i}" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
                    f'dropcapstyle="None" pageBreak="CELL" repeatHeader="0" rowCnt="{len(trs)}" colCnt="{n_col}" cellSpacing="0" '
                    f'borderFillIDRef="1" noAdjust="0"><hp:sz width="{_u(w)}" widthRelTo="ABSOLUTE" height="{_u(high)}" '
                    'heightRelTo="ABSOLUTE" protect="0"/><hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" '
                    'holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" '
                    'horzOffset="0"/><hp:outMargin left="0" right="0" top="0" bottom="0"/><hp:inMargin left="283" right="283" top="141" '
                    f'bottom="141"/>{"".join(f"<hp:tr>{t}</hp:tr>" for t in trs)}</hp:tbl>')

    def picture(data, iw, ih):
        n = len(images) + 1
        name = f"image{n}"
        images.append(name)
        z.writestr(f"BinData/{name}.jpg", data, zipfile.ZIP_STORED)
        return hwpx_pic(name, data, iw, ih, next(pid))
    body = []
    pages = max(1, math.ceil(len(items) / (cols * rows)))
    for pg in range(pages):
        body.append(para(0, 0, sec + footer() if pg == 0 else "", pg > 0, title))
        body.append(table([cell(0, 0, w, info_h, para(1, 1, text=f"{label} :  {project}" if project else None), border=1)], 1, info_h))
        body.append(para(3, 3))
        trs = []
        for r in range(rows):
            top, cap = "", ""
            for c in range(cols):
                i = pg * cols * rows + r * cols + c
                it = items[i] if i < len(items) else None
                got = _photo(it.path, (cw - 4, photo_h - 4)) if it else None
                inner = para(3, 2, picture(*got)) if got else para(3, 2, text="사진을 열 수 없습니다" if it else None)
                top += cell(c * span, 2 * r, cw, photo_h, inner, span)
                cap += cell(c * span, 2 * r + 1, no_w, cap_h, para(3, 2, text=f"No.{i + 1}" if it else None))
                cap += cell(c * span + 1, 2 * r + 1, cw - no_w - date_w, cap_h,
                            para(1, _caption_char(it.caption, cw - no_w - date_w) if it else 2, text=it.caption if it else None))
                if show_date:
                    cap += cell(c * span + 2, 2 * r + 1, date_w, cap_h, para(3, 2, text=it.date if it else None))
                if it and progress:
                    progress(i + 1, len(items))
            trs += [top, cap]
        body.append(table(trs, cols * span, rows * (photo_h + cap_h)))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    z.writestr("version.xml", XH + '<hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" tagetApplication="WORDPROCESSOR" '
               'major="5" minor="1" micro="0" buildNumber="1" os="1" xmlVersion="1.4" application="Hancom Office Hangul" appVersion="11, 0, 0, 0"/>')
    z.writestr("Contents/header.xml", _hwpx_header())
    z.writestr("Contents/section0.xml", XH + f'<hs:sec {_NS}>{"".join(body)}</hs:sec>')
    man = "".join(f'<opf:item id="{n}" href="BinData/{n}.jpg" media-type="image/jpg" isEmbeded="1"/>' for n in images)
    z.writestr("Contents/content.hpf", XH + f'<opf:package {_NS} version="" unique-identifier="" id=""><opf:metadata><opf:title>'
               f'{_t(title)}</opf:title><opf:language>ko</opf:language><opf:meta name="creator" content="text">B급뷰</opf:meta>'
               f'<opf:meta name="CreatedDate" content="text">{now}</opf:meta></opf:metadata><opf:manifest><opf:item id="header" '
               f'href="Contents/header.xml" media-type="application/xml"/>{man}<opf:item id="section0" href="Contents/section0.xml" '
               'media-type="application/xml"/><opf:item id="settings" href="settings.xml" media-type="application/xml"/></opf:manifest>'
               '<opf:spine><opf:itemref idref="header" linear="yes"/><opf:itemref idref="section0" linear="yes"/></opf:spine></opf:package>')
    z.writestr("settings.xml", XH + '<ha:HWPApplicationSetting xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app"><ha:CaretPosition '
               'listIDRef="0" paraIDRef="0" pos="0"/></ha:HWPApplicationSetting>')
    z.writestr("Preview/PrvText.txt", f"{title} {project}"[:500])
    z.writestr("META-INF/container.xml", XH + '<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container"><ocf:rootfiles>'
               '<ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/><ocf:rootfile '
               'full-path="Preview/PrvText.txt" media-type="text/plain"/></ocf:rootfiles></ocf:container>')
    z.writestr("META-INF/manifest.xml", XH + '<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>')
    return pages
