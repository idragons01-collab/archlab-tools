"""PDF 편집: 주석(글자, 글씨 수정, 지우기, 형광펜, 밑줄, 중간선, 펜, 서명·도장)을
화면에 그리고, PDF에 덮어 저장한다.

좌표는 모두 페이지 기준 pt(1/72인치), 왼쪽 위가 원점, 아래로 갈수록 y가 커진다.
"""
from __future__ import annotations

import copy
import json
import io
import os
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

TOOLS_BOX = ("whiteout", "retext", "highlight", "underline", "strike")
LINE_H = 1.25      # 줄 간격 (글자 크기 배수)
BASE = 0.92        # 줄 윗변에서 글자 기준선까지 (글자 크기 배수)


# ---------------- 글꼴 ----------------
def _font_candidates():
    win = os.environ.get("WINDIR", r"C:\Windows")
    return [
        os.path.join(win, "Fonts", "malgun.ttf"),
        os.path.join(win, "Fonts", "gulim.ttc"),
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    ]


def font_path() -> str | None:
    return next((p for p in _font_candidates() if os.path.exists(p)), None)


_pil_fonts: dict[int, ImageFont.FreeTypeFont] = {}


def pil_font(px: int):
    px = max(4, int(px))
    if px not in _pil_fonts:
        fp = font_path()
        _pil_fonts[px] = ImageFont.truetype(fp, px) if fp else ImageFont.load_default()
    return _pil_fonts[px]


def text_size_pt(text: str, size: float) -> tuple[float, float]:
    """글자 상자 크기(pt)."""
    lines = (text or " ").split("\n")
    f = pil_font(size * 4)
    w = max(f.getlength(line) for line in lines) / 4
    return w + size * 0.2, len(lines) * size * LINE_H


def hex_rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


# ---------------- 주석 모델 ----------------
def make(kind: str, **kw) -> dict:
    a = {"kind": kind}
    a.update(kw)
    return a


def norm_rect(r):
    x0, y0, x1, y1 = r
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def bbox(a: dict) -> tuple[float, float, float, float]:
    k = a["kind"]
    if k == "pen":
        xs = [p[0] for p in a["points"]]
        ys = [p[1] for p in a["points"]]
        w = a.get("width", 1.5)
        return min(xs) - w, min(ys) - w, max(xs) + w, max(ys) + w
    if k == "text":
        w, h = text_size_pt(a["text"], a["size"])
        return a["x"], a["y"], a["x"] + w, a["y"] + h
    return norm_rect(a["rect"])


def move(a: dict, dx: float, dy: float) -> None:
    k = a["kind"]
    if k == "pen":
        a["points"] = [(x + dx, y + dy) for x, y in a["points"]]
    elif k == "text":
        a["x"] += dx
        a["y"] += dy
    else:
        x0, y0, x1, y1 = a["rect"]
        a["rect"] = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)


def resize(a: dict, x1: float, y1: float) -> None:
    """오른쪽 아래 모서리를 (x1, y1)로 옮긴다."""
    k = a["kind"]
    if k == "text":
        _w, h = text_size_pt(a["text"], a["size"])
        a["size"] = max(4.0, a["size"] * max(0.2, (y1 - a["y"]) / h))
        return
    if k == "pen":
        bx0, by0, bx1, by1 = bbox(a)
        sx = max(0.05, (x1 - bx0) / max(1e-6, bx1 - bx0))
        sy = max(0.05, (y1 - by0) / max(1e-6, by1 - by0))
        a["points"] = [(bx0 + (x - bx0) * sx, by0 + (y - by0) * sy) for x, y in a["points"]]
        return
    x0, y0, _, _ = norm_rect(a["rect"])
    w, h = max(4.0, x1 - x0), max(4.0, y1 - y0)
    if k == "stamp":  # 비율 유지
        ar = a.get("aspect", 1.0)
        h = w / ar
    a["rect"] = (x0, y0, x0 + w, y0 + h)


def fit_text_size(text: str, rect) -> float:
    """글씨 수정 상자 안에 들어가는 글자 크기."""
    x0, y0, x1, y1 = norm_rect(rect)
    lines = max(1, len((text or " ").split("\n")))
    size = (y1 - y0) / (lines * LINE_H) * 0.98
    w, _ = text_size_pt(text, size)
    if w > (x1 - x0) and w > 0:
        size *= (x1 - x0) / w
    return max(3.0, size)


# ---------------- 화면에 그리기 (PIL) ----------------
def draw_overlay(img: Image.Image, annots: list[dict], scale: float) -> Image.Image:
    """페이지 그림 위에 주석을 그린 새 그림을 돌려준다. scale = 픽셀/pt."""
    if not annots:
        return img
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    S = lambda v: v * scale  # noqa: E731
    for a in annots:
        k = a["kind"]
        col = hex_rgb(a.get("color", "#000000"))
        if k in ("whiteout", "retext"):
            x0, y0, x1, y1 = norm_rect(a["rect"])
            d.rectangle([S(x0), S(y0), S(x1), S(y1)], fill=(255, 255, 255, 255))
            if k == "retext" and a.get("text"):
                size = fit_text_size(a["text"], a["rect"])
                _draw_text(d, a["text"], x0 + size * 0.1, y0, size, col, scale)
        elif k == "highlight":
            x0, y0, x1, y1 = norm_rect(a["rect"])
            d.rectangle([S(x0), S(y0), S(x1), S(y1)], fill=col + (int(255 * a.get("alpha", 0.35)),))
        elif k in ("underline", "strike"):
            x0, y0, x1, y1 = norm_rect(a["rect"])
            y = y1 if k == "underline" else (y0 + y1) / 2
            d.line([S(x0), S(y), S(x1), S(y)], fill=col + (255,), width=max(1, round(S(a.get("width", 1.2)))))
        elif k == "pen":
            pts = [(S(x), S(y)) for x, y in a["points"]]
            if len(pts) > 1:
                d.line(pts, fill=col + (255,), width=max(1, round(S(a.get("width", 1.5)))), joint="curve")
        elif k == "text":
            _draw_text(d, a["text"], a["x"], a["y"], a["size"], col, scale)
        elif k == "stamp":
            x0, y0, x1, y1 = norm_rect(a["rect"])
            try:
                st = load_stamp(a["image"]).resize((max(1, round(S(x1 - x0))), max(1, round(S(y1 - y0)))),
                                                   Image.LANCZOS)
                layer.alpha_composite(st, (round(S(x0)), round(S(y0))))
            except Exception:
                d.rectangle([S(x0), S(y0), S(x1), S(y1)], outline=(255, 0, 0, 255), width=2)
    base.alpha_composite(layer)
    return base.convert("RGB")


def _draw_text(d, text, x, y, size, col, scale):
    f = pil_font(size * scale)
    for i, line in enumerate((text or "").split("\n")):
        by = (y + i * size * LINE_H + size * BASE) * scale
        d.text((x * scale, by), line, font=f, fill=col + (255,), anchor="ls")


_stamp_cache: dict[str, Image.Image] = {}


def load_stamp(path: str) -> Image.Image:
    key = f"{path}:{os.path.getmtime(path) if os.path.exists(path) else 0}"
    if key not in _stamp_cache:
        _stamp_cache[key] = Image.open(path).convert("RGBA")
    return _stamp_cache[key]


# ---------------- PDF에 저장 ----------------
_RL_FONT = None


def _rl_font():
    global _RL_FONT
    if _RL_FONT is None:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        fp = font_path()
        if fp:
            kw = {"subfontIndex": 0} if fp.lower().endswith(".ttc") else {}
            pdfmetrics.registerFont(TTFont("KFont", fp, **kw))
            _RL_FONT = "KFont"
        else:
            _RL_FONT = "Helvetica"
    return _RL_FONT


def _overlay_pdf(annots: list[dict], w: float, h: float) -> bytes:
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rlc

    buf = io.BytesIO()
    c = rlc.Canvas(buf, pagesize=(w, h))
    fy = lambda y: h - y  # noqa: E731  (위→아래 좌표를 PDF 좌표로)
    for a in annots:
        k = a["kind"]
        r, g, b = (v / 255 for v in hex_rgb(a.get("color", "#000000")))
        c.saveState()
        if k in ("whiteout", "retext"):
            x0, y0, x1, y1 = norm_rect(a["rect"])
            c.setFillColorRGB(1, 1, 1)
            c.rect(x0, fy(y1), x1 - x0, y1 - y0, stroke=0, fill=1)
            if k == "retext" and a.get("text"):
                size = fit_text_size(a["text"], a["rect"])
                _rl_text(c, a["text"], x0 + size * 0.1, y0, size, (r, g, b), fy)
        elif k == "highlight":
            x0, y0, x1, y1 = norm_rect(a["rect"])
            c.setFillColorRGB(r, g, b)
            c.setFillAlpha(a.get("alpha", 0.35))
            c.rect(x0, fy(y1), x1 - x0, y1 - y0, stroke=0, fill=1)
        elif k in ("underline", "strike"):
            x0, y0, x1, y1 = norm_rect(a["rect"])
            y = y1 if k == "underline" else (y0 + y1) / 2
            c.setStrokeColorRGB(r, g, b)
            c.setLineWidth(a.get("width", 1.2))
            c.line(x0, fy(y), x1, fy(y))
        elif k == "pen":
            pts = a["points"]
            if len(pts) > 1:
                c.setStrokeColorRGB(r, g, b)
                c.setLineWidth(a.get("width", 1.5))
                c.setLineCap(1)
                c.setLineJoin(1)
                p = c.beginPath()
                p.moveTo(pts[0][0], fy(pts[0][1]))
                for x, y in pts[1:]:
                    p.lineTo(x, fy(y))
                c.drawPath(p, stroke=1, fill=0)
        elif k == "text":
            _rl_text(c, a["text"], a["x"], a["y"], a["size"], (r, g, b), fy)
        elif k == "stamp":
            x0, y0, x1, y1 = norm_rect(a["rect"])
            c.drawImage(ImageReader(load_stamp(a["image"])), x0, fy(y1), x1 - x0, y1 - y0, mask="auto")
        c.restoreState()
    c.showPage()
    c.save()
    return buf.getvalue()


def _rl_text(c, text, x, y, size, rgb, fy):
    c.setFillColorRGB(*rgb)
    c.setFont(_rl_font(), size)
    for i, line in enumerate((text or "").split("\n")):
        c.drawString(x, fy(y + i * size * LINE_H + size * BASE), line)


def save_with_annotations(src_pdf, annots_by_page: dict[int, list[dict]], out_pdf,
                          password: str | None = None) -> Path:
    """원본 PDF 위에 주석을 덮어 새 PDF로 저장."""
    from pypdf import PdfReader, PdfWriter, Transformation

    reader = PdfReader(str(src_pdf))
    if reader.is_encrypted:
        reader.decrypt(password or "")
    writer = PdfWriter()
    writer.append(reader)
    for idx, page in enumerate(writer.pages):
        annots = annots_by_page.get(idx) or []
        if not annots:
            continue
        if page.get("/Rotate", 0) % 360:
            page.transfer_rotation_to_content()
        box = page.cropbox
        llx, lly = float(box.left), float(box.bottom)
        w, h = float(box.width), float(box.height)
        from pypdf import PdfReader as _R
        ov = _R(io.BytesIO(_overlay_pdf(annots, w, h))).pages[0]
        if llx or lly:
            ov.add_transformation(Transformation().translate(llx, lly))
            ov.mediabox.lower_left = (llx, lly)
            ov.mediabox.upper_right = (llx + w, lly + h)
        page.merge_page(ov)
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_pdf.with_name(out_pdf.name + ".tmp")
    with open(tmp, "wb") as f:
        writer.write(f)
    os.replace(tmp, out_pdf)
    return out_pdf


def snapshot(annots_by_page):
    return copy.deepcopy(annots_by_page)


# ---------------- 서명·도장 보관함 ----------------
def data_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    d = Path(base) / "PDF이미지변환기" / "서명"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_signatures() -> list[Path]:
    return sorted(data_dir().glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)


# ---- 서명·도장 크기 (mm) ----
MM = 72 / 25.4  # 1mm = 2.8346pt


def _sizes_file() -> Path:
    return data_dir().parent / "서명크기.json"


def _load_sizes() -> dict:
    try:
        return json.loads(_sizes_file().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def natural_stamp_mm(path) -> tuple[float, float]:
    """그림에 담긴 실제 크기(dpi)로 mm 크기를 구한다. dpi가 없으면 도장 30mm, 가로 서명 50mm."""
    with Image.open(path) as im:
        w, h = im.size
        dpi = im.info.get("dpi")
    try:
        dx, dy = float(dpi[0]), float(dpi[1])
    except Exception:  # noqa: BLE001
        dx = dy = 0.0
    if dx >= 100 and dy >= 100:
        mw, mh = w / dx * 25.4, h / dy * 25.4
        if 3 <= mw <= 300 and 3 <= mh <= 300:
            return round(mw, 1), round(mh, 1)
    aspect = w / max(1, h)
    mw = 30.0 if aspect <= 1.6 else 50.0
    return mw, round(mw / aspect, 1)


def stamp_size_mm(path) -> tuple[float, float]:
    """마지막으로 정한 크기(없으면 실제 크기)."""
    v = _load_sizes().get(Path(path).name)
    if isinstance(v, list) and len(v) == 2:
        try:
            return float(v[0]), float(v[1])
        except (TypeError, ValueError):
            pass
    return natural_stamp_mm(path)


def set_stamp_size_mm(path, w_mm: float, h_mm: float) -> None:
    d = _load_sizes()
    d[Path(path).name] = [round(float(w_mm), 1), round(float(h_mm), 1)]
    try:
        _sizes_file().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def _next_name(prefix: str) -> Path:
    d = data_dir()
    n = 1
    while (d / f"{prefix}{n}.png").exists():
        n += 1
    return d / f"{prefix}{n}.png"


def trim(img: Image.Image, pad: int = 4) -> Image.Image:
    bb = img.getchannel("A").getbbox()
    if not bb:
        return img
    x0, y0, x1, y1 = bb
    return img.crop((max(0, x0 - pad), max(0, y0 - pad), min(img.width, x1 + pad), min(img.height, y1 + pad)))


def import_signature(path, remove_white=True, threshold=230) -> Path:
    """스캔한 도장·서명 그림을 불러와 흰 배경을 투명하게 만들어 보관."""
    src = Image.open(path)
    dpi = src.info.get("dpi")
    im = src.convert("RGBA")
    if max(im.size) > 1600:
        r = 1600 / max(im.size)
        im.thumbnail((1600, 1600), Image.LANCZOS)
        if dpi:
            dpi = (dpi[0] * r, dpi[1] * r)
    if remove_white:
        px = im.load()
        for y in range(im.height):
            for x in range(im.width):
                r, g, b, a = px[x, y]
                lum = (r + g + b) / 3
                if lum >= threshold:
                    px[x, y] = (r, g, b, 0)
                elif lum > threshold - 40:  # 가장자리 부드럽게
                    px[x, y] = (r, g, b, int(a * (threshold - lum) / 40))
    im = trim(im)
    out = _next_name("불러온서명")
    if dpi and float(dpi[0]) >= 100:
        im.save(out, dpi=(float(dpi[0]), float(dpi[1])))
    else:
        im.save(out)
    return out


def save_drawn_signature(img: Image.Image) -> Path:
    out = _next_name("손서명")
    trim(img.convert("RGBA")).save(out)
    return out


def make_text_stamp(text: str, shape: str = "원", color: str = "#d0201b") -> Path:
    """이름 도장(원형·사각) 그림을 만들어 보관함에 저장한다."""
    out = _next_name("도장")
    render_text_stamp(text, shape, color).save(out)
    return out


def render_text_stamp(text: str, shape: str = "원", color: str = "#d0201b") -> Image.Image:
    text = (text or "").strip() or "인"
    S = 600
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    col = hex_rgb(color) + (255,)
    lw = 26
    if shape == "원":
        d.ellipse([lw, lw, S - lw, S - lw], outline=col, width=lw)
    else:
        d.rounded_rectangle([lw, lw, S - lw, S - lw], radius=30, outline=col, width=lw)
    chars = list(text.replace(" ", ""))
    n = len(chars)
    # 글자 배치: 1~2자 가로, 3자 세로, 4자 2x2, 그 이상 세로 2줄
    if n <= 2:
        grid = [chars]
    elif n == 3:
        grid = [[c] for c in chars]
    elif n == 4:
        grid = [chars[:2], chars[2:]]
    else:
        half = (n + 1) // 2
        grid = [chars[:half], chars[half:]]
    rows = len(grid)
    cols = max(len(r) for r in grid)
    inner = S - 2 * lw - (90 if shape == "원" else 60)
    cell = inner / max(rows, cols)
    f = pil_font(int(cell * 0.92))
    oy = (S - cell * rows) / 2
    for ri, row in enumerate(grid):
        ox = (S - cell * len(row)) / 2
        for ci, ch in enumerate(row):
            cx, cy = ox + cell * (ci + 0.5), oy + cell * (ri + 0.5)
            d.text((cx, cy), ch, font=f, fill=col, anchor="mm")
    return im


def flatten_to_temp(doc_path, annots_by_page, password=None, is_pdf=True) -> Path:
    """편집 내용을 반영한 임시 PDF (인쇄용)."""
    import converter as cv
    tmpdir = Path(tempfile.mkdtemp(prefix="pdfimg_"))
    src = Path(doc_path)
    if not is_pdf:
        src = cv.images_to_pdf([doc_path], tmpdir / "src.pdf")
        password = None
    if not any(annots_by_page.values()):
        if is_pdf:
            return Path(doc_path)
        return src
    return save_with_annotations(src, annots_by_page, tmpdir / "print.pdf", password)
