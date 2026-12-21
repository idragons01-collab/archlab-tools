"""사진대지 양식 '표시 글자' 방식: 한글(hwpx)·엑셀(xlsx) 양식 칸에 적어 둔 {사진1}·{설명1} 자리를 채워 같은 형식 파일로 만든다.

표시 글자: {사진N} {설명N} {번호N} {공사명} {쪽} {전체쪽}
양식 한 벌(한글은 표시 글자가 있는 구역 전체, 엑셀은 인쇄 영역)이 사진 N장짜리 한 쪽이 되고,
사진이 더 많으면 그 양식을 아래로 이어 붙인다. 결과는 그 프로그램에서 그대로 고칠 수 있다.
두 형식 모두 압축(zip) 안의 XML이라 양식 파일을 직접 고쳐 쓴다 (한글·엑셀 프로그램이 없어도 된다).
"""
from __future__ import annotations

import copy
import html
import math
import os
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import photocore as P
import photosheet as S

MARK = re.compile(r"\{\s*(사진|설명|번호|공사명|쪽|전체쪽)\s*(\d{0,3})\s*\}")
NUMBERED = ("사진", "설명", "번호")
NATIVE = {".hwpx": "한글", ".xlsx": "엑셀", ".xlsm": "엑셀"}
XH = S.XH
PAD = 1.0  # 사진과 칸 테두리 사이 mm


class MarkError(Exception):
    """사람에게 그대로 보여 줄 말."""


def _key(m: re.Match) -> tuple[str, int]:
    kind, num = m.group(1), m.group(2)
    return (kind, int(num or 1)) if kind in NUMBERED else (kind, 0)


@dataclass
class Marks:
    keys: set[tuple[str, int]] = field(default_factory=set)

    @property
    def photos(self) -> list[int]:
        return sorted(n for k, n in self.keys if k == "사진")

    @property
    def per(self) -> int:
        return len(self.photos)

    def names(self) -> list[str]:
        order = {"사진": 0, "설명": 1, "번호": 2, "공사명": 3, "쪽": 4, "전체쪽": 5}
        return [f"{k}{n or ''}" for k, n in sorted(self.keys, key=lambda x: (order[x[0]], x[1]))]

    def describe(self) -> str:
        """{사진1}~{사진4}, {설명1}~{설명4}, {공사명} 처럼 줄여서."""
        out = []
        for kind in ("사진", "설명", "번호"):
            ns = sorted(n for k, n in self.keys if k == kind)
            if not ns:
                continue
            if ns == list(range(ns[0], ns[-1] + 1)) and len(ns) > 2:
                out.append(f"{{{kind}{ns[0]}}}~{{{kind}{ns[-1]}}}")
            else:
                out += [f"{{{kind}{n}}}" for n in ns]
        out += [f"{{{k}}}" for k in ("공사명", "쪽", "전체쪽") if (k, 0) in self.keys]
        return ", ".join(out)

    def warnings(self) -> list[str]:
        ph = set(self.photos)
        lone = sorted({n for k, n in self.keys if k in ("설명", "번호") and n not in ph})
        bare = sorted(n for n in ph if ("설명", n) not in self.keys)
        w = []
        if lone:
            w.append("사진 칸이 없는 번호: " + ", ".join(map(str, lone)) + " (그 칸은 비워 둡니다)")
        if bare:
            w.append("설명 칸이 없는 사진: " + ", ".join(map(str, bare)))
        return w


def _scan_text(text: str, marks: Marks) -> None:
    for m in MARK.finditer(text):
        marks.keys.add(_key(m))


def scan(path: Path) -> Marks:
    """양식 파일 안의 표시 글자. 읽을 수 없으면 MarkError."""
    path = Path(path)
    ext = path.suffix.lower()
    marks = Marks()
    try:
        with zipfile.ZipFile(path) as z:
            if ext == ".hwpx":
                for n in _sections(z):
                    _scan_text(_plain(z.read(n)), marks)
            elif ext in (".xlsx", ".xlsm"):
                book = _Book(z)
                root, _ = _parse(z.read(book.sheet_path))
                for c in root.iter(X + "c"):
                    t = book.text(c)
                    if t:
                        _scan_text(t, marks)
            else:
                raise MarkError(f"{path.suffix} 파일에서는 표시 글자를 찾을 수 없습니다.")
    except (zipfile.BadZipFile, OSError, KeyError, ET.ParseError) as e:
        raise MarkError(f"양식 파일을 읽을 수 없습니다.\n({e})") from e
    return marks


def fill(tpl: Path, items: list[P.SheetItem], out: Path, project: str = "", progress: P.Progress = None) -> int:
    """양식을 채워 out에 저장하고 쪽(양식 벌) 수를 돌려준다."""
    tpl, out = Path(tpl), Path(out)
    ext = tpl.suffix.lower()
    fn = _hwpx_fill if ext == ".hwpx" else _xlsx_fill if ext in (".xlsx", ".xlsm") else None
    if fn is None:
        raise MarkError(f"{tpl.suffix} 양식은 채울 수 없습니다.")
    part = out.with_name(out.name + ".part")   # 다 만든 뒤에 이름을 바꿔, 실패해도 반쪽 파일이 남지 않게
    try:
        with zipfile.ZipFile(tpl) as zin, zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as zout:
            pages = fn(zin, zout, items, project, progress)
        os.replace(part, out)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        part.unlink(missing_ok=True)
        raise MarkError(f"양식 파일을 읽을 수 없습니다.\n({e})") from e
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return pages


class _Page:
    """한 쪽(양식 한 벌)에 들어갈 값."""

    def __init__(self, page: int, pages: int, photos: list[int], items, project: str):
        per = len(photos)
        self.page, self.pages, self.items, self.project = page, pages, items, project
        self.slot = {n: page * per + k for k, n in enumerate(photos)}   # 칸 번호 → 사진 순서

    def item(self, n: int):
        i = self.slot.get(n)
        return (i, self.items[i]) if i is not None and i < len(self.items) else (None, None)

    def value(self, kind: str, n: int) -> str:
        if kind == "공사명":
            return self.project
        if kind == "쪽":
            return str(self.page + 1)
        if kind == "전체쪽":
            return str(self.pages)
        i, it = self.item(n)
        if it is None:
            return ""
        return it.caption if kind == "설명" else str(i + 1)

    def split(self, text: str) -> list:
        """글을 [글, ("사진", n), 글, …]로. 사진이 아닌 표시 글자는 값으로 바꿔 둔다."""
        parts, pos = [], 0
        for m in MARK.finditer(text):
            kind, n = _key(m)
            parts.append(text[pos:m.start()])
            parts.append(("사진", n) if kind == "사진" else self.value(kind, n))
            pos = m.end()
        parts.append(text[pos:])
        out: list = []
        for p in parts:  # 이웃한 글은 하나로
            if isinstance(p, str) and out and isinstance(out[-1], str):
                out[-1] += p
            else:
                out.append(p)
        return out


def _photo_fit(path: Path, w_mm: float, h_mm: float):
    return S._photo(path, (max(5.0, w_mm - 2 * PAD), max(5.0, h_mm - 2 * PAD)))


# ------------------------------------------------------------------ XML 도우미
def _parse(data: bytes):
    """XML과 맨 위 요소의 이름공간 선언. 다시 쓸 때 같은 접두어를 쓰려고 함께 둔다."""
    m = re.search(rb"<[A-Za-z_][^>]*>", data)
    tag = m.group().decode("utf-8", "replace") if m else ""
    decls = re.findall(r'\bxmlns(?::([\w.\-]+))?\s*=\s*"([^"]*)"', tag)
    return ET.fromstring(data), decls


def _dump(root, decls) -> bytes:
    """원래 접두어 그대로 쓴다. (엑셀은 mc:Ignorable에 적힌 접두어가 없으면 파일이 깨졌다고 한다)"""
    for p, uri in decls:
        try:
            ET.register_namespace(p, uri)
        except ValueError:
            pass
    s = ET.tostring(root, encoding="unicode")
    end = s.index(">")
    if s[end - 1] == "/":
        end -= 1
    head = s[:end]
    have = set(re.findall(r'\bxmlns(?::([\w.\-]+))?=', head))
    add = "".join((f' xmlns:{p}="{u}"' if p else f' xmlns="{u}"') for p, u in decls if p not in have)
    return (XH + head + add + s[end:]).encode("utf-8")


def _plain(data: bytes) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", data.decode("utf-8", "replace")))


def _rels(z: zipfile.ZipFile, part: str) -> tuple[str, dict[str, tuple[str, str]]]:
    """(rels 파일 이름, {Id: (종류, 대상 경로)})"""
    d, b = posixpath.split(part)
    name = posixpath.join(d, "_rels", b + ".rels")
    out: dict[str, tuple[str, str]] = {}
    if name not in z.namelist():
        return name, out
    for m in re.finditer(r"<Relationship\b([^>]*?)/?>", z.read(name).decode("utf-8")):
        a = dict(re.findall(r'([\w:]+)="([^"]*)"', m.group(1)))
        tgt = html.unescape(a.get("Target", ""))
        if a.get("TargetMode") != "External":
            tgt = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join(d, tgt))
        out[a.get("Id", "")] = (a.get("Type", "").rsplit("/", 1)[-1], tgt)
    return name, out


def _copy_rest(zin: zipfile.ZipFile, zout: zipfile.ZipFile, done: dict[str, bytes]) -> None:
    """바꾼 것은 바꾼 대로, 나머지는 그대로 같은 순서로 옮긴다 (mimetype은 맨 앞, 압축 없이)."""
    seen = set()
    for info in zin.infolist():
        seen.add(info.filename)
        data = done.get(info.filename)
        if data is None:
            data = zin.read(info.filename)
        zout.writestr(copy.copy(info), data)   # 같은 정보 묶음을 그대로 쓰면 원본 안의 자리값이 바뀐다
    for name, data in done.items():
        if name not in seen:
            zout.writestr(name, data, zipfile.ZIP_STORED if name.lower().endswith((".jpg", ".jpeg")) else zipfile.ZIP_DEFLATED)


# ------------------------------------------------------------------ 한글 (HWPX)
HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
_SECTION_CTRL = {HP + t for t in ("colPr", "header", "footer", "pageNum", "pageHiding", "newNum", "pageNumCtrl")}
U = 7200 / 25.4  # mm → HWPUNIT


def _sections(z: zipfile.ZipFile) -> list[str]:
    got = [n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
    return sorted(got, key=lambda n: int(re.findall(r"\d+", n)[-1]))


def _segments(para) -> list[tuple]:
    """문단에 바로 딸린 글 조각: (run, t, 요소, 'text'|'tail'). 표 안의 문단은 따로 센다."""
    segs = []
    for run in para.findall(HP + "run"):
        for t in run.findall(HP + "t"):
            segs.append((run, t, t, "text"))
            segs += [(run, t, ch, "tail") for ch in t]
    return segs


def _get(seg) -> str:
    return getattr(seg[2], seg[3]) or ""


def _set(seg, v: str) -> None:
    setattr(seg[2], seg[3], v)


def _join_marks(segs) -> bool:
    """글자 모양이 바뀌어 {사진 / 1} 처럼 나뉜 표시 글자를 앞 조각 하나로 모은다. 표시 글자가 있으면 True."""
    found = False
    while True:
        texts = [_get(s) for s in segs]
        full = "".join(texts)
        starts, pos = [], 0
        for t in texts:
            starts.append(pos)
            pos += len(t)
        moved = False
        for m in MARK.finditer(full):
            found = True
            i = max(k for k, s0 in enumerate(starts) if s0 <= m.start() and (texts[k] or s0 < m.end()))
            j = max(k for k, s0 in enumerate(starts) if s0 < m.end())
            if i == j:
                continue
            _set(segs[i], texts[i][:m.start() - starts[i]] + m.group())
            for k in range(i + 1, j):
                _set(segs[k], "")
            _set(segs[j], texts[j][m.end() - starts[j]:])
            moved = True
            break
        if not moved:
            return found


def _hwpx_fill(zin, zout, items, project, progress) -> int:
    secs = _sections(zin)
    target = next((n for n in secs if MARK.search(_plain(zin.read(n)))), None)
    if target is None:
        raise MarkError("한글 양식에 {사진1} 같은 표시 글자가 없습니다.")
    root, decls = _parse(zin.read(target))
    marks = Marks()
    _scan_text(_plain(zin.read(target)), marks)
    photos = marks.photos
    if not photos:
        raise MarkError("한글 양식에 {사진1} 표시 글자가 없습니다.")
    pages = max(1, math.ceil(len(items) / len(photos)))

    # 양식 한 벌(구역 전체)을 쪽 수만큼 이어 붙인다
    first = list(root)
    shape_ids = [int(e.get("id")) for e in root.iter() if e.get("zOrder") is not None and (e.get("id") or "").isdigit()]
    next_id = iter(range(max(shape_ids, default=1000) + 1, 2 ** 31))
    blocks = [first]
    for _ in range(1, pages):
        block = [copy.deepcopy(e) for e in first]
        lead = block[0]
        for run in lead.findall(HP + "run"):
            for ch in list(run):
                if ch.tag == HP + "secPr" or (ch.tag == HP + "ctrl" and any(g.tag in _SECTION_CTRL for g in ch)):
                    run.remove(ch)
        lead.set("pageBreak", "1")
        for blk in block:
            for e in blk.iter():
                if e.get("zOrder") is not None and e.get("id") is not None:
                    i = str(next(next_id))
                    e.set("id", i)
                    if e.get("instid") is not None:
                        e.set("instid", i)
        root.extend(block)
        blocks.append(block)
    parent = {c: p for p in root.iter() for c in p}

    names = set(zin.namelist())
    images: list[str] = []
    done: dict[str, bytes] = {}
    count = 0
    for pg, block in enumerate(blocks):
        page = _Page(pg, pages, photos, items, project)
        for top in block:
            for para in list(top.iter(HP + "p")):
                segs = _segments(para)
                if not segs or not _join_marks(segs):
                    continue
                for seg in segs:
                    text = _get(seg)
                    if not MARK.search(text):
                        continue
                    parts = page.split(text)
                    _set(seg, parts[0] if isinstance(parts[0], str) else "")
                    run, t = seg[0], seg[1]
                    at = list(run).index(t) + 1
                    for p in parts[1:]:
                        if isinstance(p, str):
                            if p:
                                nt = ET.Element(HP + "t")
                                nt.text = p
                                run.insert(at, nt)
                                at += 1
                            continue
                        i, it = page.item(p[1])
                        if it is None:
                            continue
                        w, h = _cell_room(para, parent)
                        got = _photo_fit(it.path, w, h)
                        count += 1
                        if progress:
                            progress(i + 1, len(items))
                        if not got:
                            nt = ET.Element(HP + "t")
                            nt.text = "사진을 열 수 없습니다"
                            run.insert(at, nt)
                            at += 1
                            continue
                        k = len(images) + 1
                        while f"BinData/bview{k}.jpg" in names:
                            k += 1
                        name = f"bview{k}"
                        names.add(f"BinData/{name}.jpg")
                        images.append(name)
                        done[f"BinData/{name}.jpg"] = got[0]
                        xml = S.hwpx_pic(name, got[0], got[1], got[2], next(next_id))
                        run.insert(at, ET.fromstring(f"<x {S._NS}>{xml}</x>")[0])
                        at += 1
                for ls in para.findall(HP + "linesegarray"):   # 줄 배치는 한글이 다시 계산한다
                    para.remove(ls)
    done[target] = _dump(root, decls)

    hpf = _hpf_path(zin)
    text = zin.read(hpf).decode("utf-8")
    m = re.search(r"</(\w+:)?manifest>", text)
    if images and m:
        pre = m.group(1) or ""
        items_xml = "".join(f'<{pre}item id="{n}" href="BinData/{n}.jpg" media-type="image/jpg" isEmbeded="1"/>' for n in images)
        done[hpf] = (text[:m.start()] + items_xml + text[m.start():]).encode("utf-8")
    _copy_rest(zin, zout, done)
    return pages


def _hpf_path(z) -> str:
    try:
        m = re.search(r'full-path="([^"]+\.hpf)"', z.read("META-INF/container.xml").decode("utf-8"))
        if m:
            return m.group(1)
    except KeyError:
        pass
    return "Contents/content.hpf"


def _cell_room(para, parent) -> tuple[float, float]:
    """표시 글자가 있는 표 칸의 안쪽 크기(mm). 표 밖이면 150×100."""
    sub = parent.get(para)
    tc = parent.get(sub) if sub is not None else None
    if tc is None or tc.tag != HP + "tc":
        return 150.0, 100.0
    sz = tc.find(HP + "cellSz")
    w, h = int(sz.get("width", "0")), int(sz.get("height", "0"))
    mg = tc.find(HP + "cellMargin") if tc.get("hasMargin") == "1" else None
    if mg is None:
        tbl = parent.get(parent.get(tc))
        mg = tbl.find(HP + "inMargin") if tbl is not None else None
    if mg is not None:
        w -= int(mg.get("left", "0")) + int(mg.get("right", "0"))
        h -= int(mg.get("top", "0")) + int(mg.get("bottom", "0"))
    return max(10.0, w / U), max(10.0, h / U)


# ------------------------------------------------------------------ 엑셀 (XLSX)
NS_X = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
X = "{%s}" % NS_X
XDR = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
_ORDER = ["sheetPr", "dimension", "sheetViews", "sheetFormatPr", "cols", "sheetData", "sheetCalcPr", "sheetProtection",
          "protectedRanges", "scenarios", "autoFilter", "sortState", "dataConsolidate", "customSheetViews", "mergeCells",
          "phoneticPr", "conditionalFormatting", "dataValidations", "hyperlinks", "printOptions", "pageMargins", "pageSetup",
          "headerFooter", "rowBreaks", "colBreaks", "customProperties", "cellWatches", "ignoredErrors", "smartTags", "drawing",
          "legacyDrawing", "legacyDrawingHF", "drawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts",
          "extLst"]
_PAPER_MM = {1: (216, 279), 5: (216, 356), 8: (297, 420), 9: (210, 297), 11: (148, 210), 12: (257, 364), 13: (182, 257)}
_FONTS = {"맑은 고딕": "malgun.ttf", "malgun gothic": "malgun.ttf", "calibri": "calibri.ttf", "arial": "arial.ttf",
          "굴림": "gulim.ttc", "gulim": "gulim.ttc", "돋움": "gulim.ttc", "dotum": "gulim.ttc", "바탕": "batang.ttc",
          "batang": "batang.ttc", "궁서": "batang.ttc", "나눔고딕": "NanumGothic.ttf", "nanumgothic": "NanumGothic.ttf"}


def _ref(ref: str) -> tuple[int, int]:
    """'B12' → (1, 12) — 열은 0부터, 줄은 1부터."""
    m = re.fullmatch(r"\$?([A-Za-z]+)\$?(\d+)", ref)
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + ord(ch) - 64
    return col - 1, int(m.group(2))


def _area(ref: str) -> tuple[int, int, int, int]:
    a, _, b = ref.partition(":")
    c0, r0 = _ref(a)
    c1, r1 = _ref(b or a)
    return min(c0, c1), min(r0, r1), max(c0, c1), max(r0, r1)


class _Book:
    """작업할 시트(열려 있던 시트)와 그 시트를 읽는 데 필요한 것."""

    def __init__(self, z: zipfile.ZipFile):
        self.z = z
        _, top = _rels(z, "")
        self.wb_path = next((t for k, t in top.values() if k == "officeDocument"), "xl/workbook.xml")
        self.wb_xml = z.read(self.wb_path).decode("utf-8")
        _, rels = _rels(z, self.wb_path)
        sheets = []
        for m in re.finditer(r"<(?:\w+:)?sheet\b([^>]*?)/?>", self.wb_xml):
            a = dict(re.findall(r'([\w:]+)="([^"]*)"', m.group(1)))
            rid = next((v for k, v in a.items() if k.endswith(":id") or k == "id" and v.startswith("rId")), "")
            sheets.append((html.unescape(a.get("name", "")), rid))
        if not sheets:
            raise MarkError("엑셀 파일에 시트가 없습니다.")
        m = re.search(r'<(?:\w+:)?workbookView\b[^>]*\bactiveTab="(\d+)"', self.wb_xml)
        self.idx = int(m.group(1)) if m and int(m.group(1)) < len(sheets) else 0
        self.sheet_name, rid = sheets[self.idx]
        self.sheet_path = rels[rid][1]
        sst = next((t for k, t in rels.values() if k == "sharedStrings"), None)
        self.sst: list[str] = []
        if sst and sst in z.namelist():
            root = ET.fromstring(z.read(sst))
            for si in root.findall(X + "si"):
                parts = [si.findtext(X + "t") or ""] if si.find(X + "t") is not None else []
                parts += [r.findtext(X + "t") or "" for r in si.findall(X + "r")]
                self.sst.append("".join(parts))
        self.styles = next((t for k, t in rels.values() if k == "styles"), None)

    def text(self, c) -> str | None:
        t = c.get("t")
        if t == "s":
            try:
                return self.sst[int(c.findtext(X + "v") or "")]
            except (ValueError, IndexError):
                return None
        if t == "inlineStr":
            is_ = c.find(X + "is")
            return "".join(e.text or "" for e in is_.iter(X + "t")) if is_ is not None else None
        return None

    def digit_px(self) -> int:
        """기본 글꼴의 숫자 너비(픽셀). 엑셀 열 너비는 이것을 단위로 잰다."""
        name, size = "Calibri", 11.0
        if self.styles and self.styles in self.z.namelist():
            root = ET.fromstring(self.z.read(self.styles))
            f = root.find(f"{X}fonts/{X}font")
            if f is not None:
                name = (f.find(X + "name").get("val") if f.find(X + "name") is not None else name)
                size = float(f.find(X + "sz").get("val")) if f.find(X + "sz") is not None else size
        try:
            from PIL import ImageFont
            fn = _FONTS.get(name.lower(), _FONTS.get(name))
            if fn:
                font = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", fn), round(size * 96 / 72))
                return max(1, round(max(font.getlength(d) for d in "0123456789")))
        except Exception:  # noqa: BLE001
            pass
        guess = 8 if any("\uac00" <= ch <= "\ud7a3" for ch in name) else 7
        return max(1, round(guess * size / 11))


def _insert(root, elem) -> None:
    """시트 XML은 요소 순서가 정해져 있다: 맞는 자리에 넣는다."""
    name = elem.tag.split("}")[-1]
    rank = _ORDER.index(name)
    at = 0
    for k, ch in enumerate(list(root)):
        nm = ch.tag.split("}")[-1]
        if nm in _ORDER and _ORDER.index(nm) < rank:
            at = k + 1
    root.insert(at, elem)


def _xlsx_fill(zin, zout, items, project, progress) -> int:
    book = _Book(zin)
    root, decls = _parse(zin.read(book.sheet_path))
    data = root.find(X + "sheetData")
    marks = Marks()
    for c in root.iter(X + "c"):
        t = book.text(c)
        if t:
            _scan_text(t, marks)
    photos = marks.photos
    if not photos:
        raise MarkError("엑셀 양식에 {사진1} 같은 표시 글자가 없습니다.")
    pages = max(1, math.ceil(len(items) / len(photos)))

    # 줄 번호를 채우고(빠진 r) 양식 한 벌의 범위(인쇄 영역)를 정한다
    last = 0
    for row in data.findall(X + "row"):
        r = int(row.get("r") or last + 1)
        row.set("r", str(r))
        col = -1
        for c in row.findall(X + "c"):
            if c.get("r"):
                col = _ref(c.get("r"))[0]
            else:
                col += 1
                c.set("r", f"{S._col(col)}{r}")
        last = r
    merges_el = root.find(X + "mergeCells")
    merges = [_area(m.get("ref")) for m in merges_el.findall(X + "mergeCell")] if merges_el is not None else []
    pa_m = None
    for m in re.finditer(r"<(?:\w+:)?definedName\b([^>]*)>(.*?)</(?:\w+:)?definedName>", book.wb_xml, re.S):
        a = dict(re.findall(r'([\w:]+)="([^"]*)"', m.group(1)))
        if a.get("name") == "_xlnm.Print_Area" and a.get("localSheetId") == str(book.idx):
            pa_m = m
    area = None
    if pa_m:
        g = re.search(r"\$?([A-Za-z]{1,3})\$?(\d+):\$?([A-Za-z]{1,3})\$?(\d+)", html.unescape(pa_m.group(2)))
        if g:
            area = _area(f"{g.group(1)}{g.group(2)}:{g.group(3)}{g.group(4)}")
    if area is None:
        cells = [_ref(c.get("r")) for c in data.iter(X + "c")]
        cols = [c for c, _ in cells] + [m[2] for m in merges]
        rows = [r for _, r in cells] + [m[3] for m in merges]
        area = (0, 1, max(cols, default=0), max(rows, default=1))
    c0, r0, c1, r1 = area
    R = r1 - r0 + 1
    below = (pages - 1) * R

    def move(r: int, pg: int) -> int:
        return r + pg * R if r0 <= r <= r1 else r + below if r > r1 else r

    # 줄 높이(mm)·열 너비(mm)
    fmt = root.find(X + "sheetFormatPr")
    dflt_h = float(fmt.get("defaultRowHeight", "15")) if fmt is not None else 15.0
    mdw = book.digit_px()
    base = float(fmt.get("baseColWidth", "8")) if fmt is not None else 8.0
    dflt_w = float(fmt.get("defaultColWidth")) if fmt is not None and fmt.get("defaultColWidth") else None
    width_px = lambda w: math.trunc(((256 * w + math.trunc(128 / mdw)) / 256) * mdw)
    dflt_px = width_px(dflt_w) if dflt_w else math.trunc(base * mdw + 5)
    col_mm: dict[int, float] = {}
    cols_el = root.find(X + "cols")
    if cols_el is not None:
        for col in cols_el.findall(X + "col"):
            px = 0 if col.get("hidden") in ("1", "true") else width_px(float(col.get("width", "0") or 0))
            for k in range(int(col.get("min")) - 1, int(col.get("max"))):
                col_mm[k] = px * 25.4 / 96
    cw = lambda k: col_mm.get(k, dflt_px * 25.4 / 96)
    row_mm: dict[int, float] = {}
    for row in data.findall(X + "row"):
        hidden = row.get("hidden") in ("1", "true")
        row_mm[int(row.get("r"))] = 0.0 if hidden else float(row.get("ht") or dflt_h) * 25.4 / 72
    rh = lambda r: row_mm.get(r, dflt_h * 25.4 / 72)

    # 줄을 쪽 수만큼 이어 붙이고 표시 글자를 채운다
    spots = []        # (쪽, 열, 줄(새 번호), 사진 칸 번호)
    new_rows = []

    def fill_cell(c, pg: int, page: _Page, r_new: int):
        col = _ref(c.get("r"))[0]
        c.set("r", f"{S._col(col)}{r_new}")
        if pg:
            f = c.find(X + "f")
            if f is not None:
                c.remove(f)
        text = book.text(c)
        if not text or not MARK.search(text):
            return
        parts = page.split(text)
        for p in parts:
            if not isinstance(p, str):
                spots.append((pg, col, r_new, p[1]))
        rest = "".join(p for p in parts if isinstance(p, str))
        for ch in list(c):
            c.remove(ch)
        if rest.strip():
            c.set("t", "inlineStr")
            is_ = ET.SubElement(c, X + "is")
            t = ET.SubElement(is_, X + "t")
            t.text = rest
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        elif "t" in c.attrib:
            del c.attrib["t"]

    rows = data.findall(X + "row")
    for row in rows:
        data.remove(row)
    before = [r for r in rows if int(r.get("r")) < r0]
    block = [r for r in rows if r0 <= int(r.get("r")) <= r1]
    after = [r for r in rows if int(r.get("r")) > r1]
    new_rows += before
    clean = [copy.deepcopy(r) for r in block]   # 채우기 전 양식 (1쪽을 채운 뒤 복사하면 1쪽 글이 따라간다)
    for pg in range(pages):
        page = _Page(pg, pages, photos, items, project)
        for row, src in zip(block, clean):
            nr = copy.deepcopy(src) if pg else row
            r_new = move(int(row.get("r")), pg)
            nr.set("r", str(r_new))
            row_mm[r_new] = row_mm.get(int(row.get("r")), dflt_h * 25.4 / 72)
            for c in nr.findall(X + "c"):
                fill_cell(c, pg, page, r_new)
            new_rows.append(nr)
    for row in after:
        r_new = move(int(row.get("r")), 0)
        row_mm[r_new] = row_mm.pop(int(row.get("r")), dflt_h * 25.4 / 72)
        row.set("r", str(r_new))
        for c in row.findall(X + "c"):
            c.set("r", f"{S._col(_ref(c.get('r'))[0])}{r_new}")
        new_rows.append(row)
    data.extend(new_rows)

    # 셀 병합·쪽 나누기·인쇄 영역
    new_merges = []
    for a in merges:
        if r0 <= a[1] and a[3] <= r1:
            new_merges += [(a[0], a[1] + pg * R, a[2], a[3] + pg * R) for pg in range(pages)]
        elif a[1] > r1:
            new_merges.append((a[0], a[1] + below, a[2], a[3] + below))
        else:
            new_merges.append(a)
    if new_merges:
        if merges_el is None:
            merges_el = ET.Element(X + "mergeCells")
            _insert(root, merges_el)
        for ch in list(merges_el):
            merges_el.remove(ch)
        for a in new_merges:
            ET.SubElement(merges_el, X + "mergeCell", ref=f"{S._col(a[0])}{a[1]}:{S._col(a[2])}{a[3]}")
        merges_el.set("count", str(len(new_merges)))
    brk_el = root.find(X + "rowBreaks")
    breaks = []
    if brk_el is not None:
        breaks = [int(b.get("id")) for b in brk_el.findall(X + "brk") if not r0 <= int(b.get("id")) < r1]
        breaks = [move(b, 0) if b > r1 else b for b in breaks]
        root.remove(brk_el)
    breaks += [r0 - 1 + (pg + 1) * R for pg in range(pages - 1)]
    if breaks:
        brk_el = ET.Element(X + "rowBreaks", count=str(len(breaks)), manualBreakCount=str(len(breaks)))
        for b in sorted(set(breaks)):
            ET.SubElement(brk_el, X + "brk", id=str(b), max="16383", man="1")
        _insert(root, brk_el)
    dim = root.find(X + "dimension")
    if dim is not None:
        top = max([int(r.get("r")) for r in new_rows] + [r0 + pages * R - 1])
        d0, _, d1 = dim.get("ref", "A1").partition(":")
        dim.set("ref", f"{d0}:{S._col(max(c1, _ref(d1)[0] if d1 else 0))}{top}")
    _fit_pages(root, sum(cw(k) for k in range(c0, c1 + 1)), sum(rh(r) for r in range(r0, r1 + 1)))
    area_ref = f"${S._col(c0)}${r0}:${S._col(c1)}${r0 + pages * R - 1}"
    wb = _set_print_area(book, pa_m, area_ref)

    # 사진 (그림 층)
    done: dict[str, bytes] = {book.wb_path: wb.encode("utf-8")}
    _xlsx_photos(zin, book, root, spots, items, photos, pages, (r0, r1, R, below), cw, rh, new_merges, progress, done)
    done[book.sheet_path] = _dump(root, decls)
    _copy_rest(zin, zout, done)
    return pages


def _fit_pages(root, block_w: float, block_h: float) -> None:
    """'한 쪽에 맞춤'이면 이어 붙인 전체가 한 쪽에 눌리므로, 양식 한 벌이 한 쪽에 맞는 배율로 바꾼다."""
    pr = root.find(X + "sheetPr")
    fit = pr.find(X + "pageSetUpPr") if pr is not None else None
    if fit is None or fit.get("fitToPage") not in ("1", "true"):
        return
    ps = root.find(X + "pageSetup")
    if ps is None:
        ps = ET.Element(X + "pageSetup")
        _insert(root, ps)
    fw, fh = int(ps.get("fitToWidth", "1")), int(ps.get("fitToHeight", "1"))
    pw, ph = _PAPER_MM.get(int(ps.get("paperSize", "9")), (210, 297))
    if ps.get("orientation") == "landscape":
        pw, ph = ph, pw
    mg = root.find(X + "pageMargins")
    get = lambda k, d: float(mg.get(k, d)) * 25.4 if mg is not None else d * 25.4
    pw -= get("left", 0.7) + get("right", 0.7)
    ph -= get("top", 0.75) + get("bottom", 0.75)
    if not fh:
        return   # 높이는 자동: 엑셀이 너비만 맞추고 쪽 나누기는 그대로 따른다
    sw = pw * fw / block_w if fw and block_w else 4.0
    sh = ph * fh / block_h if block_h else 4.0
    if sh >= sw * 1.02:
        ps.set("fitToHeight", "0")   # 너비가 먼저 차는 양식: 너비 맞춤은 엑셀에 맡긴다
        return
    fit.set("fitToPage", "0")       # 높이가 먼저 차는 양식: 한 벌이 한 쪽에 들어가는 배율로
    ps.set("scale", str(max(10, min(400, int(sh * 100 * 0.98)))))


def _set_print_area(book: _Book, m, area_ref: str) -> str:
    name = book.sheet_name.replace("'", "''")
    value = html.escape(f"'{name}'!{area_ref}", quote=False)
    wb = book.wb_xml
    if m:
        return wb[:m.start(2)] + value + wb[m.end(2):]
    pre = (re.search(r"<(\w+:)?workbook\b", wb).group(1) or "")
    dn = f'<{pre}definedName name="_xlnm.Print_Area" localSheetId="{book.idx}">{value}</{pre}definedName>'
    m2 = re.search(r"</(\w+:)?definedNames>", wb)
    if m2:
        return wb[:m2.start()] + dn + wb[m2.start():]
    m3 = re.search(r"</(\w+:)?sheets>", wb)
    return wb[:m3.end()] + f"<{pre}definedNames>{dn}</{pre}definedNames>" + wb[m3.end():]


def _xlsx_photos(zin, book, root, spots, items, photos, pages, blk, cw, rh, merges, progress, done) -> None:
    r0, r1, R, below = blk
    names = set(zin.namelist())
    rels_name, rels = _rels(zin, book.sheet_path)
    drawing_el = root.find(X + "drawing")
    rid_attr = "{%s}id" % NS_R
    if drawing_el is not None and drawing_el.get(rid_attr) in rels:
        dpath = rels[drawing_el.get(rid_attr)][1]
        droot, ddecls = _parse(zin.read(dpath))
        new_drawing = False
    else:
        k = 1
        while f"xl/drawings/drawing{k}.xml" in names:
            k += 1
        dpath = f"xl/drawings/drawing{k}.xml"
        droot = ET.fromstring(f'<xdr:wsDr xmlns:xdr="{XDR[1:-1]}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                              f'xmlns:r="{NS_R}"/>')
        ddecls = [("xdr", XDR[1:-1]), ("a", "http://schemas.openxmlformats.org/drawingml/2006/main"), ("r", NS_R)]
        new_drawing = True

    # 양식에 있던 그림(로고 등)도 쪽마다 옮겨 붙인다
    ids = [int(e.get("id")) for e in droot.iter() if e.tag.endswith("}cNvPr") and (e.get("id") or "").isdigit()]
    nid = iter(range(max(ids, default=1) + 1, 2 ** 31))
    for anchor in list(droot):
        rows_el = [e for e in anchor.iter(XDR + "row")]
        if not rows_el:
            continue
        top = int(rows_el[0].text or 0) + 1
        if r0 <= top <= r1:
            for pg in range(1, pages):
                a2 = copy.deepcopy(anchor)
                for e in a2.iter(XDR + "row"):
                    e.text = str(int(e.text or 0) + pg * R)
                for e in a2.iter():
                    if e.tag.endswith("}cNvPr") and e.get("id") is not None:
                        e.set("id", str(next(nid)))
                droot.append(a2)
        elif top > r1:
            for e in rows_el:
                e.text = str(int(e.text or 0) + below)

    _, drels = _rels(zin, dpath)
    drels_name = posixpath.join(posixpath.dirname(dpath), "_rels", posixpath.basename(dpath) + ".rels")
    new_rels = []
    emu = lambda mm: round(mm * 36000)
    k_img = 1
    for pg, col, row, n in spots:
        page = _Page(pg, pages, photos, items, "")
        i, it = page.item(n)
        if it is None:
            continue
        a = next((m for m in merges if m[0] <= col <= m[2] and m[1] <= row <= m[3]), (col, row, col, row))
        w = sum(cw(k) for k in range(a[0], a[2] + 1))
        h = sum(rh(r) for r in range(a[1], a[3] + 1))
        got = _photo_fit(it.path, w * 0.97, h * 0.97)   # 열 너비는 글꼴에 따라 조금 달라 여유를 둔다
        if progress:
            progress(i + 1, len(items))
        if not got:
            continue
        data, iw, ih = got
        while f"xl/media/bview{k_img}.jpeg" in names:
            k_img += 1
        media = f"xl/media/bview{k_img}.jpeg"
        names.add(media)
        done[media] = data
        rid = f"rIdBV{k_img}"
        new_rels.append((rid, "image", f"../media/bview{k_img}.jpeg"))
        c, left, r, down = a[0], (w - iw) / 2, a[1], (h - ih) / 2
        while c < a[2] and left >= cw(c):
            left -= cw(c)
            c += 1
        while r < a[3] and down >= rh(r):
            down -= rh(r)
            r += 1
        pid = next(nid)
        xml = (f'<xdr:oneCellAnchor xmlns:xdr="{XDR[1:-1]}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
               f'xmlns:r="{NS_R}"><xdr:from><xdr:col>{c}</xdr:col><xdr:colOff>{emu(left)}</xdr:colOff><xdr:row>{r - 1}</xdr:row>'
               f'<xdr:rowOff>{emu(down)}</xdr:rowOff></xdr:from><xdr:ext cx="{emu(iw)}" cy="{emu(ih)}"/><xdr:pic><xdr:nvPicPr>'
               f'<xdr:cNvPr id="{pid}" name="사진 {i + 1}"/><xdr:cNvPicPr><a:picLocks noChangeAspect="1"/></xdr:cNvPicPr></xdr:nvPicPr>'
               f'<xdr:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill><xdr:spPr><a:xfrm>'
               f'<a:off x="0" y="0"/><a:ext cx="{emu(iw)}" cy="{emu(ih)}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
               f'</xdr:spPr></xdr:pic><xdr:clientData/></xdr:oneCellAnchor>')
        droot.append(ET.fromstring(xml))
        k_img += 1
    if not new_rels and new_drawing:
        return
    done[dpath] = _dump(droot, ddecls)
    if new_rels:
        done[drels_name] = _add_rels(zin, drels_name, new_rels)
    ct = zin.read("[Content_Types].xml").decode("utf-8")
    if not re.search(r'<Default\b[^>]*Extension="jpeg"', ct, re.I):
        ct = ct.replace("</Types>", '<Default Extension="jpeg" ContentType="image/jpeg"/></Types>')
    if new_drawing:
        ct = ct.replace("</Types>", f'<Override PartName="/{dpath}" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/></Types>')
        rid = "rIdBVd"
        while rid in rels:
            rid += "x"
        rel_target = posixpath.relpath(dpath, posixpath.dirname(book.sheet_path))
        done[rels_name] = _add_rels(zin, rels_name, [(rid, "drawing", rel_target)])
        el = ET.Element(X + "drawing")
        el.set(rid_attr, rid)
        _insert(root, el)
    done["[Content_Types].xml"] = ct.encode("utf-8")


def _add_rels(zin, name: str, new: list[tuple[str, str, str]]) -> bytes:
    add = "".join(f'<Relationship Id="{i}" Type="{NS_R}/{t}" Target="{g}"/>' for i, t, g in new)
    if name in zin.namelist():
        text = zin.read(name).decode("utf-8")
        if re.search(r"<Relationships\b[^>]*/>", text):
            text = re.sub(r"<Relationships\b([^>]*)/>", lambda m: f"<Relationships{m.group(1)}>{add}</Relationships>", text)
        else:
            text = text.replace("</Relationships>", add + "</Relationships>")
        return text.encode("utf-8")
    return S._rels(new).encode("utf-8")
