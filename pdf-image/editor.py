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


KO_NAMES = {"Malgun Gothic": "맑은 고딕", "Gulim": "굴림", "GulimChe": "굴림체", "Dotum": "돋움",
            "DotumChe": "돋움체", "Batang": "바탕", "BatangChe": "바탕체", "Gungsuh": "궁서", "GungsuhChe": "궁서체",
            "NanumGothic": "나눔고딕", "NanumMyeongjo": "나눔명조", "NanumBarunGothic": "나눔바른고딕",
            "NanumSquare": "나눔스퀘어", "NanumPen": "나눔손글씨 펜", "NanumBrush": "나눔손글씨 붓",
            "HYGothic-Medium": "HY중고딕", "HYHeadLine-Medium": "HY헤드라인M", "HYMyeongJo-Extra": "HY견명조"}
FAVORITES = ["맑은 고딕", "굴림", "돋움", "바탕", "궁서", "나눔고딕", "나눔명조", "나눔바른고딕", "굴림체", "돋움체", "바탕체", "궁서체"]
ALIGNS = ("left", "center", "right")
_font_list: list[tuple[str, str]] | None = None


def _font_dirs():
    win = os.environ.get("WINDIR", r"C:\Windows")
    dirs = [os.path.join(win, "Fonts")]
    la = os.environ.get("LOCALAPPDATA")
    if la:
        dirs.append(os.path.join(la, "Microsoft", "Windows", "Fonts"))
    if sys.platform != "win32":
        dirs += ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts")]
    return dirs


def _registry_fonts() -> dict[str, str]:
    """윈도우 레지스트리에 등록된 글꼴 {보이는 이름: '경로|번호'} (글꼴 파일을 열지 않아 빠르다)."""
    import re
    import winreg
    out: dict[str, str] = {}
    fonts_dir = _font_dirs()[0]
    skip = re.compile(r"\b(bold|italic|oblique|light|semilight|semibold|black|heavy|thin|extra|ultra|demi|"
                      r"condensed|narrow|medium|symbol)\b", re.I)
    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            k = winreg.OpenKey(hive, key)
        except OSError:
            continue
        with k:
            i = 0
            while True:
                try:
                    name, val, _t = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                if not isinstance(val, str) or not val.lower().endswith((".ttf", ".ttc")):
                    continue
                path = val if os.path.isabs(val) else os.path.join(fonts_dir, val)
                if not os.path.exists(path):
                    continue
                base = re.sub(r"\s*\((TrueType|OpenType)\)\s*$", "", name, flags=re.I)
                for idx, fam in enumerate(x.strip() for x in base.split("&")):
                    if not fam or skip.search(fam) or fam.startswith("@"):
                        continue
                    out.setdefault(KO_NAMES.get(fam, fam), f"{path}|{idx}")
    return out


def _scan_fonts() -> dict[str, str]:
    found: dict[str, str] = {}
    for d in _font_dirs():
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for fn in files:
                low = fn.lower()
                if not low.endswith((".ttf", ".ttc")):
                    continue
                path = os.path.join(root, fn)
                for idx in range(8 if low.endswith(".ttc") else 1):
                    try:
                        fam, style = ImageFont.truetype(path, 12, index=idx).getname()
                    except Exception:  # noqa: BLE001
                        break
                    if (style or "").lower() not in ("regular", "normal", "book", "roman", "medium", ""):
                        continue
                    found.setdefault(KO_NAMES.get(fam, fam), f"{path}|{idx}")
    return found


def list_fonts() -> list[tuple[str, str]]:
    """PC에 설치된 글꼴 [(보이는 이름, '경로|번호')]. 굵게·기울임 같은 변형은 빼고 보통 글꼴만."""
    global _font_list
    if _font_list is not None:
        return _font_list
    found: dict[str, str] = {}
    if sys.platform == "win32":
        try:
            found = _registry_fonts()
        except Exception:  # noqa: BLE001
            found = {}
    if not found:
        found = _scan_fonts()
    fav = [n for n in FAVORITES if n in found]
    rest = sorted((n for n in found if n not in fav), key=str.lower)
    _font_list = [(n, found[n]) for n in fav + rest]
    return _font_list


def _norm_font(n: str) -> str:
    import re
    n = n.split("+", 1)[1] if re.match(r"^[A-Z]{6}\+", n or "") else (n or "")
    n = re.sub(r"[,\-_ ]?(bold|italic|oblique|regular|roman|medium|light|semibold|black|mt|ps|std|pro)$", "", n, flags=re.I)
    n = re.sub(r"[,\-_ ]?(bold|italic|oblique|regular|mt|ps)$", "", n, flags=re.I)
    return re.sub(r"[\s\-_,.]", "", n).lower()


ALIASES = {"helvetica": "Arial", "arialmt": "Arial", "timesnewromanpsmt": "Times New Roman", "times": "Times New Roman",
           "timesroman": "Times New Roman", "courier": "Courier New", "malgungothicbold": "맑은 고딕"}


def match_font(pdf_font: str) -> str | None:
    """PDF 글자의 글꼴 이름에 맞는, PC에 설치된 글꼴 '경로|번호' (못 찾으면 None)."""
    if not pdf_font:
        return None
    n = _norm_font(pdf_font)
    if not n:
        return None
    rev = {v: k for k, v in KO_NAMES.items()}
    fonts = list_fonts()
    keys = []
    for disp, spec in fonts:
        keys.append((_norm_font(disp), spec))
        if disp in rev:
            keys.append((_norm_font(rev[disp]), spec))
    alias = ALIASES.get(n)
    if alias:
        hit = next((sp for d, sp in fonts if d == alias), None)
        if hit:
            return hit
    for k, sp in keys:
        if k == n:
            return sp
    best = None
    for k, sp in keys:
        if len(k) >= 4 and (n.startswith(k) or k.startswith(n)) and (best is None or len(k) > len(best[0])):
            best = (k, sp)
    return best[1] if best else None


def font_name(spec: str | None) -> str:
    """'경로|번호' → 보이는 이름 (없으면 기본 글꼴 이름)."""
    if spec:
        for n, sp in list_fonts():
            if sp == spec:
                return n
        try:
            p, i = _split_spec(spec)
            fam = ImageFont.truetype(p, 12, index=i).getname()[0]
            return KO_NAMES.get(fam, fam)
        except Exception:  # noqa: BLE001
            pass
    fp = font_path()
    if fp:
        try:
            fam = ImageFont.truetype(fp, 12).getname()[0]
            return KO_NAMES.get(fam, fam)
        except Exception:  # noqa: BLE001
            pass
    return "기본 글꼴"


def _split_spec(spec: str | None) -> tuple[str | None, int]:
    if not spec:
        return font_path(), 0
    p, _, i = spec.partition("|")
    if not os.path.exists(p):
        return font_path(), 0
    try:
        return p, int(i or 0)
    except ValueError:
        return p, 0


_pil_fonts: dict[tuple, ImageFont.FreeTypeFont] = {}


def pil_font(px: int, spec: str | None = None):
    px = max(4, int(px))
    key = (spec, px)
    if key not in _pil_fonts:
        fp, idx = _split_spec(spec)
        try:
            _pil_fonts[key] = ImageFont.truetype(fp, px, index=idx) if fp else ImageFont.load_default()
        except Exception:  # noqa: BLE001
            dp = font_path()
            _pil_fonts[key] = ImageFont.truetype(dp, px) if dp else ImageFont.load_default()
    return _pil_fonts[key]


def _line_widths(text: str, size: float, spec=None) -> list[float]:
    f = pil_font(size * 4, spec)
    return [f.getlength(line) / 4 for line in (text or " ").split("\n")]


def text_size_pt(text: str, size: float, spec: str | None = None) -> tuple[float, float]:
    """글자 상자 크기(pt)."""
    ws = _line_widths(text, size, spec)
    return max(ws) + size * 0.2, len(ws) * size * LINE_H


def _line_xs(text, size, spec, left, width, align):
    """정렬에 맞춘 줄마다의 시작 x."""
    k = {"center": 0.5, "right": 1.0}.get(align or "left", 0.0)
    return [left + (width - w) * k for w in _line_widths(text, size, spec)]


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


def page_turns(annots) -> int:
    """이 쪽에 쌓인 회전 (90도 단위 시계 방향 횟수, 0~3)."""
    return sum(1 for a in annots or [] if a.get("kind") == "rotate") % 4


def _rot_pt(x, y, W, H):  # 시계 방향 90도: W×H 쪽 → H×W 쪽
    return H - y, x


def rotate_annots_cw(annots: list[dict], W: float, H: float) -> None:
    """쪽을 시계 방향으로 90도 돌릴 때 편집 내용도 같이 옮긴다 (W, H: 돌리기 전 화면 크기)."""
    out = []
    for a in annots:
        k = a["kind"]
        if k == "rotate":
            out.append(a)
            continue
        if k in ("underline", "strike"):  # 돌리면 세로선이 되므로 펜 선으로 바꿔 그대로 보이게
            x0, y0, x1, y1 = norm_rect(a["rect"])
            y = y1 if k == "underline" else (y0 + y1) / 2
            a = make("pen", points=[(x0, y), (x1, y)], color=a.get("color", "#000000"), width=a.get("width", 1.2))
            k = "pen"
        if k == "pen":
            a["points"] = [_rot_pt(x, y, W, H) for x, y in a["points"]]
        elif k == "text":
            bx0, by0, bx1, by1 = bbox(a)
            cx, cy = _rot_pt((bx0 + bx1) / 2, (by0 + by1) / 2, W, H)
            a["x"] += cx - (bx0 + bx1) / 2
            a["y"] = cy - (by1 - by0) / 2
        elif k == "stamp":  # 그림은 돌리지 않고 가운데만 옮긴다
            x0, y0, x1, y1 = norm_rect(a["rect"])
            cx, cy = _rot_pt((x0 + x1) / 2, (y0 + y1) / 2, W, H)
            w, h = x1 - x0, y1 - y0
            a["rect"] = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        else:
            x0, y0, x1, y1 = norm_rect(a["rect"])
            p0, p1 = _rot_pt(x0, y0, W, H), _rot_pt(x1, y1, W, H)
            a["rect"] = norm_rect((p0[0], p0[1], p1[0], p1[1]))
            a.pop("ox", None)
            a.pop("oy", None)
        out.append(a)
    annots[:] = out


def bbox(a: dict) -> tuple[float, float, float, float]:
    k = a["kind"]
    if k == "rotate":
        return (-1e9, -1e9, -1e9, -1e9)
    if k == "pen":
        xs = [p[0] for p in a["points"]]
        ys = [p[1] for p in a["points"]]
        w = a.get("width", 1.5)
        return min(xs) - w, min(ys) - w, max(xs) + w, max(ys) + w
    if k == "text":
        w, h = text_size_pt(a["text"], a["size"], a.get("font"))
        x0 = text_left(a)
        return x0, a["y"], x0 + w, a["y"] + h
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
        _w, h = text_size_pt(a["text"], a["size"], a.get("font"))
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


def fit_text_size(text: str, rect, spec: str | None = None) -> float:
    """글씨 수정 상자 안에 들어가는 글자 크기."""
    x0, y0, x1, y1 = norm_rect(rect)
    lines = max(1, len((text or " ").split("\n")))
    size = (y1 - y0) / (lines * LINE_H) * 0.98
    w, _ = text_size_pt(text, size, spec)
    if w > (x1 - x0) and w > 0:
        size *= (x1 - x0) / w
    return max(3.0, size)


def text_layout(a: dict):
    """(줄들, 줄마다 x, 맨 윗줄 y, 크기, 글꼴) — 화면과 PDF가 똑같이 쓰는 배치."""
    spec, align = a.get("font"), a.get("align", "left")
    if a["kind"] == "retext":
        x0, y0, x1, y1 = norm_rect(a["rect"])
        if a.get("size"):  # 원래 글자의 크기·자리를 알아본 경우 그대로
            size = float(a["size"])
            tx = x0 + a.get("ox", size * 0.1)
            if align == "left":
                xs = [tx] * len(a["text"].split("\n"))
            else:
                k = {"center": 0.5, "right": 1.0}.get(align, 0.0)
                hs = a.get("hs", 1.0)
                xs = [x0 + (x1 - x0 - w * hs) * k for w in _line_widths(a["text"], size, spec)]
            return a["text"].split("\n"), xs, y0 + a.get("oy", 0.0), size, spec
        size = fit_text_size(a["text"], a["rect"], spec)
        pad = size * 0.1
        xs = _line_xs(a["text"], size, spec, x0 + pad, (x1 - x0) - 2 * pad, align)
        return a["text"].split("\n"), xs, y0, size, spec
    size = a["size"]
    ws = _line_widths(a["text"], size, spec)
    left = text_left(a)  # 정렬은 클릭한 점(a["x"]) 기준: 왼쪽=점에서 시작, 가운데=점이 가운데, 오른쪽=점에서 끝
    xs = _line_xs(a["text"], size, spec, left + size * 0.1, max(ws), align)
    return a["text"].split("\n"), xs, a["y"], size, spec


def text_left(a: dict) -> float:
    """글자 넣기 상자의 왼쪽 x (정렬 기준점 a["x"]에서 계산)."""
    w, _h = text_size_pt(a["text"], a["size"], a.get("font"))
    k = {"center": 0.5, "right": 1.0}.get(a.get("align") or "left", 0.0)
    return a["x"] - w * k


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
                _draw_text(d, a, col, scale)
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
            _draw_text(d, a, col, scale)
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


def _draw_text(d, a, col, scale):
    lines, xs, y, size, spec = text_layout(a)
    f = pil_font(size * scale, spec)
    lh = a.get("lh", LINE_H)
    hs = a.get("hs", 1.0)
    for i, (line, x) in enumerate(zip(lines, xs)):
        by = (y + i * size * lh + size * BASE) * scale
        if abs(hs - 1) < 1e-3 or not line.strip():
            d.text((x * scale, by), line, font=f, fill=col + (255,), anchor="ls")
            continue
        # 장평(가로 배율): 줄을 따로 그려 가로로 늘이거나 줄여 붙인다
        l, t, r, b = f.getbbox(line, anchor="ls")
        w, h = max(1, int(r - min(0, l)) + 2), max(1, int(b - t) + 2)
        tmp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(tmp).text((-min(0, l), -t), line, font=f, fill=col + (255,), anchor="ls")
        tmp = tmp.resize((max(1, round(w * hs)), h), Image.LANCZOS)
        d._image.alpha_composite(tmp, (int(round(x * scale + min(0, l) * hs)), int(round(by + t))))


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
                _rl_text(c, a, (r, g, b), fy)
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
            _rl_text(c, a, (r, g, b), fy)
        elif k == "stamp":
            x0, y0, x1, y1 = norm_rect(a["rect"])
            c.drawImage(ImageReader(load_stamp(a["image"])), x0, fy(y1), x1 - x0, y1 - y0, mask="auto")
        c.restoreState()
    c.showPage()
    c.save()
    return buf.getvalue()


_rl_fonts: dict[str, str] = {}


def _rl_font_for(spec: str | None) -> str:
    """고른 글꼴을 reportlab에 등록 (안 되는 글꼴이면 기본 글꼴)."""
    if not spec:
        return _rl_font()
    if spec not in _rl_fonts:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        p, idx = _split_spec(spec)
        name = f"F{len(_rl_fonts) + 1}"
        try:
            kw = {"subfontIndex": idx} if p.lower().endswith(".ttc") else {}
            pdfmetrics.registerFont(TTFont(name, p, **kw))
            _rl_fonts[spec] = name
        except Exception:  # noqa: BLE001
            _rl_fonts[spec] = _rl_font()
    return _rl_fonts[spec]


def _rl_text(c, a, rgb, fy):
    lines, xs, y, size, spec = text_layout(a)
    c.setFillColorRGB(*rgb)
    c.setFont(_rl_font_for(spec), size)
    lh = a.get("lh", LINE_H)
    hs = a.get("hs", 1.0)
    for i, (line, x) in enumerate(zip(lines, xs)):
        if abs(hs - 1) < 1e-3:
            c.drawString(x, fy(y + i * size * lh + size * BASE), line)
        else:
            t = c.beginText(x, fy(y + i * size * lh + size * BASE))
            t.setFont(_rl_font_for(spec), size)
            t.setHorizScale(hs * 100)
            t.textOut(line)
            c.drawText(t)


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
        turns = page_turns(annots)
        if turns:
            page.rotate(90 * turns)
        annots = [a for a in annots if a.get("kind") != "rotate"]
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
