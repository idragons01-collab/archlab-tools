"""캐드 도면(DXF·DWG) 미리보기 — 화면과 분리된 핵심 기능.

- DXF: ezdxf 로 읽어 Pillow 그림으로 그린다 (선·호·글자·해치·치수·블록).
- DWG: 1) 파일 안에 든 작은 미리보기 그림을 바로 보여 주고
       2) DXF 로 바꿔 전체 도면을 그린다. 바꾸는 도구는
          ODA File Converter 가 깔려 있으면 그것, 없으면 LibreDWG dwg2dxf
          (처음 한 번 받아 %APPDATA%\\B급뷰\\도면도구 에 둔다. 설치 파일에는 넣지 않음).
- 그린 그림은 %APPDATA%\\B급뷰\\도면미리보기 에 저장해 두고 다시 쓴다.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageDraw

CAD_EXTS = {".dxf", ".dwg"}
LONG = 4000          # 그림 긴 변 (px). 화면에서 확대해도 선이 보이도록 넉넉히
STYLES = ("흰 바탕 흑백", "흰 바탕 색", "검은 바탕 색")
DEFAULT_STYLE = STYLES[0]
TOOL_URL = "https://github.com/idragons01-collab/archlab-tools/releases/download/view-cad/libredwg-win64.zip"
TOOL_SIZE_MB = 12
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class CadError(RuntimeError):
    pass


class NeedTool(CadError):
    """DWG 를 그리려면 바꾸는 도구(dwg2dxf)를 먼저 받아야 한다."""


def is_cad(p: Path) -> bool:
    return Path(p).suffix.lower() in CAD_EXTS


def _data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "B급뷰"


def cache_dir() -> Path:
    d = _data_dir() / "도면미리보기"
    d.mkdir(parents=True, exist_ok=True)
    return d


def tool_dir() -> Path:
    return _data_dir() / "도면도구"


def _key(path: Path, *extra) -> str:
    st = Path(path).stat()
    s = f"{Path(path).resolve()}|{st.st_size}|{st.st_mtime_ns}|" + "|".join(map(str, extra))
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()[:20]


# ------------------------------------------------------------------ 도면 정보
@dataclass
class CadInfo:
    kind: str = ""        # "DXF" / "DWG"
    version: str = ""     # AutoCAD 2018 등
    layers: int = 0
    entities: int = 0
    width: float = 0.0    # 도면 범위 (도면 단위)
    height: float = 0.0
    units: str = ""


_ACAD = {"AC1009": "R12", "AC1012": "R13", "AC1014": "R14", "AC1015": "2000", "AC1018": "2004",
         "AC1021": "2007", "AC1024": "2010", "AC1027": "2013", "AC1032": "2018"}
_UNITS = {0: "", 1: "inch", 2: "feet", 4: "mm", 5: "cm", 6: "m"}


def dwg_version(path: Path) -> str:
    try:
        with open(path, "rb") as f:
            code = f.read(6).decode("ascii", "replace")
    except OSError:
        return ""
    v = _ACAD.get(code)
    return f"AutoCAD {v}" if v else code


# ------------------------------------------------------------------ DWG 안의 작은 미리보기
def dwg_thumbnail(path: Path) -> Image.Image | None:
    """DWG 파일 머리에 든 미리보기 그림 (BMP 또는 PNG). 없으면 None. AutoCAD R13 이후 형식."""
    try:
        with open(path, "rb") as f:
            head = f.read(0x80)
            if len(head) < 0x11 or not head.startswith(b"AC10"):
                return None
            seek = struct.unpack_from("<I", head, 0x0D)[0]
            if seek <= 0:
                return None
            f.seek(seek)
            sec = f.read(16 + 4 + 1)
            if len(sec) < 21:
                return None
            count = sec[20]
            best = None
            for _ in range(min(count, 8)):
                e = f.read(9)
                if len(e) < 9:
                    break
                code, start, size = e[0], *struct.unpack_from("<II", e, 1)
                if code in (2, 6) and size > 40:
                    best = (code, start, size) if best is None or code == 6 else best
            if not best:
                return None
            code, start, size = best
            f.seek(start)
            data = f.read(size)
        if code == 6:  # PNG (2013 이후)
            im = Image.open(io.BytesIO(data))
        else:  # 파일 머리 없는 BMP (DIB) → 머리를 붙여 연다
            hdr = struct.unpack_from("<IiiHH", data, 0)
            bits = hdr[4]
            ncol = struct.unpack_from("<I", data, 32)[0] or (1 << bits if bits <= 8 else 0)
            off = 14 + hdr[0] + ncol * 4
            bmp = b"BM" + struct.pack("<IHHI", 14 + len(data), 0, 0, off) + data
            im = Image.open(io.BytesIO(bmp))
        im.load()
        im = im.convert("RGB")
        if im.width < 8 or im.height < 8:
            return None
        return im
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ DWG → DXF
def _oda_converter() -> Path | None:
    if os.name != "nt":
        return None
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
        if not base:
            continue
        oda = Path(base) / "ODA"
        if oda.is_dir():
            for d in sorted(oda.glob("ODAFileConverter*"), reverse=True):
                exe = d / "ODAFileConverter.exe"
                if exe.exists():
                    return exe
    return None


def find_dwg2dxf() -> Path | None:
    env = os.environ.get("BVIEW_DWG2DXF")
    if env and Path(env).exists():
        return Path(env)
    for p in (tool_dir() / "dwg2dxf.exe", tool_dir() / "bin" / "dwg2dxf.exe"):
        if p.exists():
            return p
    w = shutil.which("dwg2dxf")
    return Path(w) if w else None


def has_dwg_tool() -> bool:
    return bool(_oda_converter() or find_dwg2dxf())


def download_tool(progress: Callable[[int, int], None] | None = None) -> Path:
    """LibreDWG(무료, GPL) dwg2dxf 를 받아 %APPDATA%\\B급뷰\\도면도구 에 푼다."""
    d = tool_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "받는중.zip"
    req = urllib.request.Request(TOOL_URL, headers={"User-Agent": "BView"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            b = r.read(256 * 1024)
            if not b:
                break
            f.write(b)
            got += len(b)
            if progress:
                progress(got, total)
    with zipfile.ZipFile(tmp) as z:
        for m in z.infolist():
            name = Path(m.filename).name
            if m.is_dir() or not name.lower().endswith((".exe", ".dll")):
                continue
            with z.open(m) as src, open(d / name, "wb") as dst:
                shutil.copyfileobj(src, dst)
    tmp.unlink(missing_ok=True)
    exe = find_dwg2dxf()
    if not exe:
        raise CadError("받은 파일에 dwg2dxf.exe 가 없습니다.")
    return exe


def dwg_to_dxf(path: Path) -> Path:
    """DWG 를 DXF 로 바꿔 미리보기 보관 폴더에 둔다 (한 번 바꾸면 다시 쓴다)."""
    out = cache_dir() / f"{_key(path)}.dxf"
    if out.exists() and out.stat().st_size > 0:
        return out
    oda = _oda_converter()
    if oda:
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as dst:
            shutil.copy2(path, Path(src) / "a.dwg")
            subprocess.run([str(oda), src, dst, "ACAD2018", "DXF", "0", "1", "*.DWG"],
                           capture_output=True, timeout=300, creationflags=NO_WINDOW)
            got = Path(dst) / "a.dxf"
            if got.exists():
                shutil.move(str(got), out)
                return out
    exe = find_dwg2dxf()
    if not exe:
        raise NeedTool("DWG 를 그리려면 바꾸는 도구가 필요합니다.")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "a.dwg"   # 한글 경로·이름 문제를 피해 영문 이름으로 복사
        shutil.copy2(path, src)
        dst = Path(tmp) / "a.dxf"
        r = subprocess.run([str(exe), "-y", "-o", str(dst), str(src)], capture_output=True, timeout=300,
                           cwd=str(exe.parent), creationflags=NO_WINDOW)
        if not dst.exists() or dst.stat().st_size == 0:
            msg = (r.stderr or r.stdout or b"").decode("utf-8", "replace").strip().splitlines()
            raise CadError("DWG 를 읽지 못했습니다." + (f"\n{msg[-1][:200]}" if msg else ""))
        shutil.move(str(dst), out)
    return out


# ------------------------------------------------------------------ 그리기
def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


class _PilBackend:
    """ezdxf 그리기 결과(픽셀 좌표로 옮긴 것)를 Pillow 로 그린다."""

    def __init__(self, im: Image.Image, px_per_mm: float, mono: bool, bg):
        self.im = im
        self.d = ImageDraw.Draw(im)
        self.px_mm = px_per_mm
        self.mono = mono
        self.bg = bg
        self.min_w = max(1, round(max(im.size) / 1400))  # 화면 맞춤으로 줄여도 선이 흐려지지 않게

    def _col(self, props):
        c = _hex(props.color[:7])
        if self.mono:  # 흑백: 흰 바탕에서 옅은 색도 잘 보이게 진한 회색까지만
            g = int(0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2])
            g = min(150, int(g * 0.55))
            return (g, g, g)
        if self.bg == (255, 255, 255) and sum(c) > 690:  # 흰 바탕에 흰 선 → 검정
            return (0, 0, 0)
        return c

    def _w(self, props):
        return max(self.min_w, min(14, round(props.lineweight * self.px_mm)))

    # BackendInterface
    def configure(self, config):
        pass

    def set_background(self, color):
        pass

    def enter_entity(self, entity, properties):
        pass

    def exit_entity(self, entity):
        pass

    def clear(self):
        pass

    def finalize(self):
        pass

    def draw_point(self, pos, props):
        self.d.point((pos.x, pos.y), fill=self._col(props))

    def draw_line(self, s, e, props):
        self.d.line([(s.x, s.y), (e.x, e.y)], fill=self._col(props), width=self._w(props))

    def draw_solid_lines(self, lines, props):
        c, w = self._col(props), self._w(props)
        for s, e in lines:
            self.d.line([(s.x, s.y), (e.x, e.y)], fill=c, width=w)

    def draw_path(self, path, props):
        c, w = self._col(props), self._w(props)
        for sp in (path.sub_paths() if path.has_sub_paths else [path]):
            pts = [(v.x, v.y) for v in sp.flattening(0.5)]
            if len(pts) >= 2:
                self.d.line(pts, fill=c, width=w, joint="curve" if w > 2 else None)

    def draw_filled_polygon(self, points, props):
        pts = [(v.x, v.y) for v in points.vertices()]
        if len(pts) >= 3:
            self.d.polygon(pts, fill=self._col(props))

    def draw_filled_paths(self, paths, props):
        # 구멍 있는 모양(글자 ㅇ·ㅁ 등)은 겹친 수만큼 뒤집어(짝홀) 채운다
        polys = []
        for p in paths:
            for sp in (p.sub_paths() if p.has_sub_paths else [p]):
                pts = [(v.x, v.y) for v in sp.flattening(0.4)]
                if len(pts) >= 3:
                    polys.append(pts)
        if not polys:
            return
        c = self._col(props)
        if len(polys) == 1:
            self.d.polygon(polys[0], fill=c)
            return
        xs = [x for p in polys for x, _ in p]
        ys = [y for p in polys for _, y in p]
        x0, y0 = max(0, int(min(xs)) - 1), max(0, int(min(ys)) - 1)
        x1, y1 = min(self.im.width, int(max(xs)) + 2), min(self.im.height, int(max(ys)) + 2)
        if x1 <= x0 or y1 <= y0:
            return
        if (x1 - x0) * (y1 - y0) > 6_000_000:  # 아주 큰 해치는 그냥 채운다 (느려지지 않게)
            for p in polys:
                self.d.polygon(p, fill=c)
            return
        mask = Image.new("1", (x1 - x0, y1 - y0), 0)
        for p in polys:
            one = Image.new("1", mask.size, 0)
            ImageDraw.Draw(one).polygon([(x - x0, y - y0) for x, y in p], fill=1)
            mask = ImageChops.logical_xor(mask, one)
        self.im.paste(c, (x0, y0, x1, y1), mask)

    def draw_image(self, image_data, props):
        try:
            import numpy as np
            src = Image.fromarray(np.asarray(image_data.image, dtype=np.uint8))
            pts = image_data.pixel_boundary_path.vertices()
            m = image_data.transform
            corners = [m.transform((0, 0, 0)), m.transform((src.width, 0, 0)), m.transform((src.width, src.height, 0))]
            xs = [p.x for p in corners] + [m.transform((0, src.height, 0)).x]
            ys = [p.y for p in corners] + [m.transform((0, src.height, 0)).y]
            box = (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))
            w, h = box[2] - box[0], box[3] - box[1]
            if w > 2 and h > 2 and w * h < 60_000_000:
                self.im.paste(src.convert("RGB").resize((w, h)), box[:2])
            del pts
        except Exception:  # noqa: BLE001
            pass


def _fonts_ready():
    """글꼴 찾기: 윈도우 글꼴 폴더 + 내장 한글 글꼴. 한글 SHX(whgtxt 등)는 맑은 고딕으로."""
    import ezdxf
    from ezdxf.fonts import fonts
    here = Path(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))))
    dirs = [str(here / "fonts")]
    if os.name == "nt":
        dirs.append(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    env = os.environ.get("BVIEW_PDF_FONT")
    if env:
        dirs.append(os.path.dirname(env))
    try:
        ezdxf.options.set("core", "support_dirs", ";".join(dirs))
    except Exception:  # noqa: BLE001
        pass
    fm = fonts.font_manager
    kr = ""
    for cand in (["malgun.ttf", "gulim.ttc"] if os.name == "nt" else []) + ([Path(env).name] if env else []):
        if not fm.has_font(cand) and env and cand == Path(env).name:
            try:
                fm.scan_folder(Path(env).parent)
            except Exception:  # noqa: BLE001
                pass
        if fm.has_font(cand):
            kr = cand
            break
    return kr


_HANGUL: dict[str, bool] = {}


def _has_hangul(font: str) -> bool:
    """글꼴에 한글(가)이 들어 있는지. SHX·못 찾는 글꼴은 False."""
    key = font.lower()
    if key not in _HANGUL:
        ok = False
        try:
            from ezdxf.fonts import fonts
            fm = fonts.font_manager
            if key.endswith((".ttf", ".ttc", ".otf")) and fm.has_font(font):
                ok = 0xAC00 in (fm.get_ttf_font(font).getBestCmap() or {})
        except Exception:  # noqa: BLE001
            ok = False
        _HANGUL[key] = ok
    return _HANGUL[key]


def _korean_font(doc, kr: str):
    """한글이 안 나오는 글꼴(SHX·영문 TTF)을 쓰는 글자 모양은 한글 글꼴로 바꾼다."""
    if not kr:
        return
    for st in doc.styles:
        try:
            font = st.dxf.get("font", "") or ""
            if st.has_extended_font_data:
                fam = st.get_extended_font_data()[0]
                if fam and any("\uac00" <= ch <= "\ud7a3" for ch in fam):
                    continue  # 글꼴 이름이 한글(굴림·바탕 등) → 그대로
            if not _has_hangul(font):
                st.dxf.font = kr
                if st.has_extended_font_data:
                    st.discard_extended_font_data()
        except Exception:  # noqa: BLE001
            continue


def read_doc(path: Path):
    import ezdxf
    from ezdxf import recover
    p = Path(path)
    if p.suffix.lower() == ".dwg":
        p = dwg_to_dxf(p)
    try:
        doc = ezdxf.readfile(str(p))
    except Exception:  # noqa: BLE001  — 깨진 DXF 는 고쳐 읽기
        try:
            doc, _aud = recover.readfile(str(p))
        except Exception as e:  # noqa: BLE001
            raise CadError(f"도면을 읽지 못했습니다: {e}") from e
    return doc


def _layout(doc):
    msp = doc.modelspace()
    if len(msp):
        return msp
    for name in doc.layout_names_in_taborder():
        if name.lower() != "model" and len(doc.layout(name)):
            return doc.layout(name)
    return msp


def render(path: Path, style: str = DEFAULT_STYLE, long: int = LONG) -> Image.Image:
    """도면 전체를 그림으로. 한 번 그린 것은 보관 폴더에서 바로 꺼낸다."""
    path = Path(path)
    key = _key(path, style, long, 2)
    cached = cache_dir() / f"{key}.png"
    if cached.exists():
        try:
            im = Image.open(cached)
            im.load()
            return im.convert("RGB")
        except Exception:  # noqa: BLE001
            pass
    im = _render(path, style, long)
    try:
        im.save(cached, optimize=False, compress_level=3)
    except OSError:
        pass
    return im


def _render(path: Path, style: str, long: int) -> Image.Image:
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration, LineweightPolicy
    from ezdxf.addons.drawing.recorder import Recorder
    from ezdxf.math import Matrix44

    kr = _fonts_ready()
    doc = read_doc(path)
    _korean_font(doc, kr)
    dark = style == "검은 바탕 색"
    mono = style == "흰 바탕 흑백"
    bg = (0, 0, 0) if dark else (255, 255, 255)
    cfg = Configuration(background_policy=BackgroundPolicy.BLACK if dark else BackgroundPolicy.WHITE,
                        color_policy=ColorPolicy.COLOR,
                        lineweight_policy=LineweightPolicy.ABSOLUTE,
                        min_lineweight=0.05)
    first = _layout(doc)
    layouts = [first] + [doc.layout(n) for n in doc.layout_names_in_taborder()
                         if doc.layout(n) is not first and len(doc.layout(n))]
    player = bb = None
    for lay in layouts:  # 모형 공간이 비어 보이면 배치(종이) 공간을 차례로
        rec = Recorder()
        try:
            Frontend(RenderContext(doc), rec, config=cfg).draw_layout(lay, finalize=True)
        except Exception:  # noqa: BLE001
            continue
        player = rec.player()
        bb = player.bbox()
        if bb.has_data and bb.size.x > 0 and bb.size.y > 0:
            break
    if player is None or not bb.has_data:
        raise CadError("도면에 그릴 것이 없습니다.")
    w, h = max(bb.size.x, 1e-9), max(bb.size.y, 1e-9)
    margin = 0.03
    s = (long * (1 - 2 * margin)) / max(w, h)
    iw, ih = max(64, round(w * s / (1 - 2 * margin))), max(64, round(h * s / (1 - 2 * margin)))
    # 도면 좌표(y 위로) → 그림 좌표(y 아래로)
    ox, oy = (iw - w * s) / 2, (ih - h * s) / 2
    m = Matrix44.translate(-bb.extmin.x, -bb.extmin.y, 0) @ Matrix44.scale(s, -s, 1) @ \
        Matrix44.translate(ox, ih - oy, 0)
    player.transform(m)
    im = Image.new("RGB", (iw, ih), bg)
    # 선 굵기: 종이 A1 폭(841mm)에 그림 긴 변을 맞춘 것처럼 (얇은 선 1px, 굵은 선 2~4px)
    px_per_mm = max(iw, ih) / 841 * 1.6
    player.replay(_PilBackend(im, px_per_mm, mono, bg))
    return im


def thumbnail(path: Path, size: int, style: str = DEFAULT_STYLE) -> Image.Image:
    """작은 사진 줄용. DWG 는 파일 안 미리보기를 먼저 쓴다 (빠름)."""
    path = Path(path)
    im = None
    if path.suffix.lower() == ".dwg":
        im = dwg_thumbnail(path)
    if im is None:
        try:
            im = render(path, style, long=640)  # 작게 따로 그려야 선이 또렷하다
        except Exception:  # noqa: BLE001
            im = placeholder(path, size)
    im = im.copy()
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    return im


def placeholder(path: Path, size: int = 256) -> Image.Image:
    """그릴 수 없을 때 보여 줄 도면 표시 (확장자 글자)."""
    im = Image.new("RGB", (size, int(size * 0.75)), (240, 242, 246))
    d = ImageDraw.Draw(im)
    w, h = im.size
    d.rectangle([w * .12, h * .12, w * .88, h * .88], outline=(150, 156, 168), width=max(1, size // 60))
    d.line([w * .12, h * .5, w * .55, h * .5], fill=(150, 156, 168), width=max(1, size // 60))
    d.line([w * .55, h * .12, w * .55, h * .88], fill=(150, 156, 168), width=max(1, size // 60))
    d.text((w * .62, h * .6), path.suffix.upper().lstrip("."), fill=(90, 96, 110))
    return im


def info(path: Path) -> CadInfo:
    path = Path(path)
    ci = CadInfo(kind=path.suffix.upper().lstrip("."))
    if ci.kind == "DWG":
        ci.version = dwg_version(path)
    try:
        if ci.kind == "DWG" and not has_dwg_tool():
            return ci
        doc = read_doc(path)
        ci.version = ci.version or f"AutoCAD {_ACAD.get(doc.dxfversion, doc.dxfversion)}"
        ci.layers = len(doc.layers)
        lay = _layout(doc)
        ci.entities = len(lay)
        ci.units = _UNITS.get(doc.header.get("$INSUNITS", 0), "")
        try:
            from ezdxf import bbox
            ext = bbox.extents(lay, fast=True)
            if ext.has_data:
                ci.width, ci.height = ext.size.x, ext.size.y
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass
    return ci
