"""사진에 표시하기(화살표·동그라미·네모·글씨·번호·모자이크)와 자르기. 화면과 분리된 그리기·저장.

표시는 원본 사진의 픽셀 자리로 적어 둔다. 화면 미리보기와 저장이 같은 render()를 쓰므로 보이는 대로 저장된다.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache
from math import hypot
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import photocore as P

COLORS = {"빨강": "#e5252a", "노랑": "#ffd60a", "파랑": "#1769e0", "초록": "#17a34a", "검정": "#111111", "흰색": "#ffffff"}
LEVELS = ("작게", "보통", "크게")
_SIZE = {"line": (.004, .007, .012), "text": (.026, .040, .062), "num": (.026, .038, .056)}  # 보이는 긴 변에 대한 비율
AREA = ("oval", "box", "mosaic")
DRAG = ("arrow", *AREA)  # 끌어서 그리는 것
Rect = tuple[int, int, int, int]


@dataclass
class Mark:
    kind: str                           # arrow oval box text num mosaic
    pts: list[tuple[float, float]]      # arrow: 꼬리, 머리 / oval·box·mosaic: 두 모서리 / text: 왼쪽 위 / num: 가운데
    color: str = COLORS["빨강"]
    level: int = 1
    unit: float = 1000                  # 그릴 때 보이던 사진의 긴 변
    text: str = ""

    @property
    def size(self) -> float:
        return self.unit * _SIZE.get(self.kind, _SIZE["line"])[self.level]

    def copy(self) -> "Mark":
        return Mark(self.kind, list(self.pts), self.color, self.level, self.unit, self.text)

    def move(self, dx: float, dy: float):
        self.pts = [(x + dx, y + dy) for x, y in self.pts]


def _light(color: str) -> bool:
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return r * .3 + g * .59 + b * .11 > 160


def _halo(color: str) -> str:
    """어떤 바탕에서도 보이게 두르는 테두리 색."""
    return "#222222" if _light(color) else "#ffffff"


@lru_cache(64)
def _font(px: int):
    d = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for n in ("malgunbd.ttf", "malgun.ttf", "gulim.ttc"):
        try:
            return ImageFont.truetype(str(d / n), max(6, px))
        except OSError:
            continue
    return ImageFont.load_default(max(6, px))


def box_of(m: Mark) -> tuple[float, float, float, float]:
    """표시가 차지하는 네모 (원본 픽셀)."""
    if m.kind == "text":
        x, y = m.pts[0]
        a, b, c, d = _font(round(m.size)).getbbox(m.text or " ")
        return x + a, y + b, x + c, y + d
    if m.kind == "num":
        (x, y), r = m.pts[0], m.size * .8
        return x - r, y - r, x + r, y + r
    xs, ys = [p[0] for p in m.pts], [p[1] for p in m.pts]
    return min(xs), min(ys), max(xs), max(ys)


def hit(m: Mark, x: float, y: float, tol: float) -> bool:
    """(x, y)가 이 표시 위인지. 동그라미·네모는 선 위만 본다 (안쪽의 다른 표시를 고를 수 있게)."""
    a, b, c, d = box_of(m)
    if not (a - tol <= x <= c + tol and b - tol <= y <= d + tol):
        return False
    t = tol + m.size / 2
    if m.kind == "box":
        return min(abs(x - a), abs(x - c), abs(y - b), abs(y - d)) <= t
    if m.kind == "oval":
        rx, ry = max(1.0, (c - a) / 2), max(1.0, (d - b) / 2)
        k = hypot((x - (a + c) / 2) / rx, (y - (b + d) / 2) / ry)
        return abs(k - 1) * min(rx, ry) <= t
    if m.kind == "arrow":
        (x0, y0), (x1, y1) = m.pts
        n = (x1 - x0) ** 2 + (y1 - y0) ** 2
        k = max(0.0, min(1.0, ((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / n)) if n else 0
        return hypot(x - x0 - k * (x1 - x0), y - y0 - k * (y1 - y0)) <= t * 1.6
    return True


# ------------------------------------------------------------------ 그리기
def render(im: Image.Image, marks: list[Mark], scale: float = 1.0, origin: tuple[float, float] = (0, 0),
           numbers: list[int] | None = None) -> Image.Image:
    """im(원본에서 origin부터 scale 배로 보이는 그림) 위에 표시를 그린다. im 자체를 바꾼다."""
    nums = iter(numbers if numbers is not None else range(1, len(marks) + 1))
    for m in marks:  # 가리는 것이 먼저, 화살표와 글씨는 그 위에
        if m.kind == "mosaic":
            _mosaic(im, m, scale, origin)
    for m in marks:
        if m.kind != "mosaic":
            _shape(im, m, scale, origin, next(nums) if m.kind == "num" else 0)
    return im


def _mosaic(im, m, s, o):
    a, b, c, d = box_of(m)
    x0, y0 = max(0, int((a - o[0]) * s)), max(0, int((b - o[1]) * s))
    x1, y1 = min(im.width, round((c - o[0]) * s)), min(im.height, round((d - o[1]) * s))
    if x1 - x0 < 1 or y1 - y0 < 1:
        return
    # 짧은 쪽을 5칸 이하로 뭉갠다: 차 번호나 얼굴을 다시 알아볼 수 없게
    n = max(min(c - a, d - b) / 5, m.unit / 90) * s
    cols, rows = max(1, round((x1 - x0) / n)), max(1, round((y1 - y0) / n))
    part = im.crop((x0, y0, x1, y1))
    im.paste(part.resize((cols, rows), Image.Resampling.BOX).resize(part.size, Image.Resampling.NEAREST), (x0, y0))


def _shape(im, m, s, o, number):
    pts = [((x - o[0]) * s, (y - o[1]) * s) for x, y in m.pts]
    w = max(1.2, m.size * s)
    halo = _halo(m.color)
    if m.kind == "text":
        f = _font(round(w))
        ImageDraw.Draw(im).text(pts[0], m.text, font=f, fill=m.color, stroke_width=max(1, round(w * .09)), stroke_fill=halo)
        return
    r = w * .8 if m.kind == "num" else 0
    g = max(1.0, (r * .12 if r else w * .3))             # 테두리 굵기
    pad = (r or w * 3) + g + 2
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    bx = (max(0, int(min(xs) - pad)), max(0, int(min(ys) - pad)),
          min(im.width, int(max(xs) + pad) + 1), min(im.height, int(max(ys) + pad) + 1))
    bw, bh = bx[2] - bx[0], bx[3] - bx[1]
    if bw < 1 or bh < 1:
        return
    k = 4 if bw * bh < 1_500_000 else 2 if bw * bh < 25_000_000 else 1  # 크게 그린 뒤 줄여 가장자리를 매끈하게
    q = [((x - bx[0]) * k, (y - bx[1]) * k) for x, y in pts]
    for grow, color in ((g, halo), (0, m.color)):
        a = Image.new("L", (bw * k, bh * k))
        d = ImageDraw.Draw(a)
        if m.kind == "num":
            t = (r + grow) * k
            d.ellipse((q[0][0] - t, q[0][1] - t, q[0][0] + t, q[0][1] + t), fill=255)
        elif m.kind == "arrow":
            poly = _arrow(q[0], q[1], w * k)
            if grow:
                d.line([*poly, poly[0], poly[1]], fill=255, width=max(1, round(grow * 2 * k)), joint="curve")
            d.polygon(poly, fill=255)
        else:
            t = (w / 2 + grow) * k
            xa, xb, ya, yb = min(q[0][0], q[1][0]), max(q[0][0], q[1][0]), min(q[0][1], q[1][1]), max(q[0][1], q[1][1])
            (d.ellipse if m.kind == "oval" else d.rectangle)((xa - t, ya - t, xb + t, yb + t), outline=255, width=max(1, round(t * 2)))
        im.paste(color, (bx[0], bx[1]), a.resize((bw, bh), Image.Resampling.BOX) if k > 1 else a)
    if m.kind == "num":
        ImageDraw.Draw(im).text(pts[0], str(number), font=_font(round(w * (1.0 if number < 10 else .8))), fill=halo, anchor="mm")


def _arrow(a, b, w):
    """꼬리 a, 머리 b, 굵기 w 인 화살표의 꼭짓점."""
    n = hypot(b[0] - a[0], b[1] - a[1]) or 1
    ux, uy = (b[0] - a[0]) / n, (b[1] - a[1]) / n
    h = min(w * 4.2, n * .7)                              # 머리 길이
    hw, t = h * .52, min(w / 2, h * .2)
    cx, cy = b[0] - ux * h, b[1] - uy * h
    at = lambda x, y, k: (x - uy * k, y + ux * k)
    return [at(*a, t * .6), at(cx, cy, t), at(cx, cy, hw), b, at(cx, cy, -hw), at(cx, cy, -t), at(*a, -t * .6)]


# ------------------------------------------------------------------ 자르기
def drag_rect(a: tuple[float, float], p: tuple[float, float], size: tuple[int, int], ratio: float | None = None):
    """a에서 p까지 끈 네모. 사진 밖으로 나가지 않고, ratio(가로/세로)가 있으면 그 비율을 지킨다."""
    right, down = p[0] >= a[0], p[1] >= a[1]
    mw, mh = (size[0] - a[0] if right else a[0]), (size[1] - a[1] if down else a[1])
    w, h = min(abs(p[0] - a[0]), mw), min(abs(p[1] - a[1]), mh)
    if ratio:
        w = min(max(w, h * ratio), mw, mh * ratio)
        h = w / ratio
    x, y = (a[0] if right else a[0] - w), (a[1] if down else a[1] - h)
    return x, y, x + w, y + h


def ratio_rect(size: tuple[int, int], ratio: float):
    """사진 가운데에 그 비율로 가장 크게."""
    w = min(size[0], size[1] * ratio)
    h = w / ratio
    x, y = (size[0] - w) / 2, (size[1] - h) / 2
    return x, y, x + w, y + h


def to_crop(r, size: tuple[int, int]) -> Rect | None:
    """저장할 정수 네모. 사진 전체와 같으면 None."""
    a, b = max(0, round(r[0])), max(0, round(r[1]))
    c = (a, b, min(size[0], max(a + 1, round(r[2]))), min(size[1], max(b + 1, round(r[3]))))
    return None if c == (0, 0, *size) else c


# ------------------------------------------------------------------ 저장
def load(path: Path) -> Image.Image:
    """표시할 사진 (똑바로 세운 RGB/RGBA)."""
    im = P.open_image(path)
    if im.mode == "L":
        im = im.convert("RGB")
    im.load()
    return im


def _base_stem(stem: str) -> str:
    for t in ("_표시", "_자름"):
        if stem.endswith(t) and len(stem) > len(t):
            return stem[:-len(t)]
    return stem


def copy_path(path: Path, ext: str) -> Path:
    """원본 이름 뒤에 번호를 붙인 새 이름: 현관.jpg → 현관_1.jpg, 현관_2.jpg … 이미 있는 이름은 건너뛴다."""
    used = {f.stem.lower() for f in path.parent.iterdir()}
    stem = _base_stem(path.stem)
    m = re.fullmatch(r"(.+)_[1-9]\d{0,2}", stem)
    if m and m[1].lower() in used:  # 이미 번호를 붙여 저장한 사진을 또 고치면 다음 번호로
        stem = m[1]
    n = 1
    while f"{stem}_{n}".lower() in used:
        n += 1
    return path.with_name(f"{stem}_{n}{ext}")


def save_copy(path: Path, marks: list[Mark], crop: Rect | None) -> Path:
    """원본은 그대로 두고 같은 폴더에 번호를 붙인 새 사진으로 저장한다. 촬영 날짜·위치는 남긴다."""
    path = Path(path)
    im = render(load(path), marks)
    if crop:
        im = im.crop(crop)
    ext = path.suffix.lower() if path.suffix.lower() in (".jpg", ".jpeg", ".png") else ".jpg"
    kw: dict = {}
    with Image.open(path) as src:
        if src.mode in ("RGB", "RGBA") and src.info.get("icc_profile"):
            kw["icc_profile"] = src.info["icc_profile"]
        if src.format == "TIFF":  # 그림 구조를 적은 값까지 옮기면 안 된다
            old = src.getexif()
            for t in [t for t in old if t not in P._TIFF_KEEP]:
                del old[t]
        else:
            old = src.getexif()
        kw["exif"] = _clean_exif(old, im.size)
    if ext != ".png":
        if "A" in im.getbands():
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        kw.update(quality=95, subsampling=0)
    out = copy_path(path, ext)
    part = P._unique(out.with_name(out.stem + ".~part" + ext))
    try:
        try:
            im.save(part, "PNG" if ext == ".png" else "JPEG", **kw)
        except Exception:  # noqa: BLE001  촬영 정보가 이상한 사진은 정보를 빼고 저장
            kw.pop("exif")
            im.save(part, "PNG" if ext == ".png" else "JPEG", **kw)
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)
    return out


def _clean_exif(old: Image.Exif, size: tuple[int, int]) -> bytes:
    """날짜·위치·카메라는 남기고, 원래 모습의 작은 사진이 들어 있을 수 있는 칸은 버린다."""
    try:
        if 0x0112 in old:
            old[0x0112] = 1
        sub = old.get_ifd(0x8769)
        for t in (0x927C, 0x9286):       # 제조사 전용 칸(미리보기 사진이 든 기종이 있음), 메모
            sub.pop(t, None)
        if 0xA002 in sub:
            sub[0xA002], sub[0xA003] = size
        return old.tobytes() if len(old) else b""
    except Exception:  # noqa: BLE001
        return b""
