"""맨 윗줄 메뉴의 얇은 선 아이콘.

그림 파일을 줄이거나 깎으면 선이 픽셀 사이에 걸려 흐려진다. 그래서 선의 자리를 픽셀에 맞춰 직접 그린다.
좌표는 21x21 칸(0~20)의 칸 번호이고 가운데는 10이다.
"""
from __future__ import annotations

from math import cos, hypot, pi, sin

from PIL import Image, ImageDraw

_SS = 8  # 몇 배로 크게 그린 뒤 줄일지


def _arc(cx, cy, r, a0, a1, n=48):
    """a0→a1 (도). 0=오른쪽, 90=아래."""
    return [(cx + r * cos(pi * (a0 + (a1 - a0) * i / n) / 180), cy + r * sin(pi * (a0 + (a1 - a0) * i / n) / 180))
            for i in range(n + 1)]


def _mirror(*paths):
    return [[(20 - x, y) for x, y in p] for p in paths]


def _corners(a, b, n):
    """네 모서리 표시: a~b 네모에서 길이 n."""
    return [[(a, a + n), (a, a), (a + n, a)], [(b - n, a), (b, a), (b, a + n)],
            [(b, b - n), (b, b), (b - n, b)], [(a + n, b), (a, b), (a, b - n)]]


def _box(x0, y0, x1, y1, c=1):
    """모서리를 살짝 깎은 네모."""
    return [(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1), (x0, y1 - c),
            (x0, y0 + c), (x0 + c, y0)]


class _Bend(tuple):
    """(x, y0, y1): 두 가로선의 오른쪽 끝을 잇는 반원. 양 끝이 선의 픽셀 자리에 꼭 맞는다."""


_PAGE = [[(3, 0), (12, 0), (17, 5), (17, 20), (3, 20), (3, 0)], [(12, 0), (12, 5), (17, 5)]]
_PHOTO = [_box(0, 2, 20, 18), _arc(14, 7, 2, 0, 360), [(0, 16), (6, 10), (11, 15), (14, 12), (19, 17)]]
_TRASH = [[(1, 4), (19, 4)], [(7, 4), (7, 1), (13, 1), (13, 4)],
          [(3, 4), (3, 19), (4, 20), (16, 20), (17, 19), (17, 4)], [(8, 8), (8, 16)], [(12, 8), (12, 16)]]
_AGAIN = [_arc(10, 10, 9, 180, 322) + [(19, 6)], [(19, 1), (19, 6), (14, 6)]]
_TURN = [_arc(10, 10, 9, 180, -142) + [(1, 6)], [(1, 1), (1, 6), (6, 6)]]
_LENS = [_arc(8, 8, 7.5, 0, 360), [(13.4, 13.4), (20, 20)], [(5, 8), (11, 8)]]
_ICONS = {
    "open_folder": [[(1, 3), (7, 3), (9, 5), (19, 5), (20, 6), (20, 17), (19, 18), (1, 18), (0, 17), (0, 4), (1, 3)],
                    [(0, 9), (20, 9)]],
    "open_file": _PHOTO,
    "prev": [[(14, 2), (6, 10), (14, 18)]],
    "next": [[(6, 2), (14, 10), (6, 18)]],
    "zoom_in": _LENS + [[(8, 5), (8, 11)]],
    "zoom_out": _LENS,
    "fit": _corners(0, 20, 5) + [_box(5, 5, 15, 15)],
    "actual": [_box(0, 1, 20, 19), [(4, 8), (6, 6), (6, 14)], [(13, 8), (15, 6), (15, 14)],
               [(10, 8), (10, 8)], [(10, 12), (10, 12)]],
    "rot_left": _TURN,
    "rot_right": _mirror(*_TURN),
    "fullscreen": _corners(1, 19, 6),
    "slideshow": [_box(0, 1, 20, 15), [(6, 19), (14, 19)], [(8, 5), (8, 11), (13, 8), (8, 5)]],
    "video": [_box(0, 3, 13, 17), [(13, 9), (20, 5), (20, 15), (13, 11)], [(5, 7), (5, 13), (9, 10), (5, 7)]],
    "trash": _TRASH,
    "crop": [[(5, 0), (5, 15), (20, 15)], [(0, 5), (15, 5), (15, 20)]],
    "mark": [[(1, 19), (2, 14), (14, 2), (18, 6), (6, 18), (1, 19)], [(11, 5), (15, 9)]],
    "update": _mirror(*_TURN) + [[(10, 5), (10, 10), (13, 12)]],
    # B급PDF
    "open_doc": _PAGE + [[(10, 17), (10, 9)], [(7, 12), (10, 9), (13, 12)]],
    "undo": [[(5, 2), (1, 6), (5, 10)], [(1, 6), (14, 6)], _Bend((14, 6, 18)), [(14, 18), (7, 18)]],
    "redo": [[(15, 2), (19, 6), (15, 10)], [(19, 6), (6, 6)], _Bend((6, 18, 6)), [(6, 18), (13, 18)]],
    "clear": _TRASH,
    "save": [[(1, 1), (15, 1), (19, 5), (19, 19), (1, 19), (1, 1)], [(5, 1), (5, 6), (13, 6), (13, 1)],
             [(5, 19), (5, 12), (15, 12), (15, 19)]],
    # B급stamp
    "png": _PHOTO,
    "pdf": _PAGE + [[(7, 9), (13, 9)], [(7, 12), (13, 12)], [(7, 15), (11, 15)]],
    "to_bpdf": [[(1, 20), (19, 20)],
                [(1, 16), (1, 12), (2, 11), (7, 11), (8, 10), (8, 6), (7, 4), (7, 1), (8, 0), (12, 0), (13, 1), (13, 4),
                 (12, 6), (12, 10), (13, 11), (18, 11), (19, 12), (19, 16), (1, 16)]],
    "font_add": [[(0, 18), (6, 2), (12, 18)], [(2, 12), (10, 12)], [(17, 7), (17, 13)], [(14, 10), (20, 10)]],
    "search": [_arc(8, 8, 7.5, 0, 360), [(13.4, 13.4), (20, 20)]],
    # B급zip
    "extract": [[(1, 12), (1, 19), (19, 19), (19, 12)], [(10, 14), (10, 1)], [(5, 6), (10, 1), (15, 6)]],
    "pack": [[(1, 12), (1, 19), (19, 19), (19, 12)], [(10, 1), (10, 14)], [(5, 9), (10, 14), (15, 9)]],
    "extract_to": [[(1, 3), (7, 3), (9, 5), (19, 5), (20, 6), (20, 17), (19, 18), (1, 18), (0, 17), (0, 4), (1, 3)],
                   [(10, 8), (10, 15)], [(6, 11), (10, 15), (14, 11)]],
    "add": [_box(1, 1, 19, 19), [(10, 5), (10, 15)], [(5, 10), (15, 10)]],
    "remove": [_box(1, 1, 19, 19), [(5, 10), (15, 10)]],
    "check": [_box(1, 1, 19, 19), [(5, 10), (9, 14), (15, 6)]],
    "convert": [[(1, 6), (18, 6)], [(14, 2), (18, 6), (14, 10)], [(19, 14), (2, 14)], [(6, 10), (2, 14), (6, 18)]],
    "up": [[(10, 19), (10, 2)], [(3, 9), (10, 2), (17, 9)]],
    "default": [_arc(10, 10, 9, 0, 360), [(6, 10), (9, 13), (14, 7)]],
    "reseed": _AGAIN + [[(20 - x, 20 - y) for x, y in p] for p in _AGAIN],
}


def _bend(x, y0, y1):
    r = (y1 - y0) / 2  # 음수면 왼쪽으로 볼록하다
    return [(x + r * cos(pi * i / 24), y0 + r + r * sin(pi * i / 24)) for i in range(-12, 13)]


def has(name: str) -> bool:
    return name in _ICONS


def mask(name: str, cell: int, scale: float) -> Image.Image:
    """cell x cell 크기의 흑백 그림(흰 곳=선)."""
    w = max(1, int(1.1 * scale + 0.45))  # 선 두께: 화면 배율 100%·125%는 1픽셀, 150%·200%는 2픽셀
    off = (cell - 21 * scale) / 2

    def at(v):  # 칸 번호 → 픽셀 자리. 반듯한 선이 픽셀에 꼭 맞게 놓인다
        p = off + (v + 0.5) * scale
        return int(p) + 0.5 if w % 2 else round(p)

    im = Image.new("L", (cell * _SS,) * 2)
    d = ImageDraw.Draw(im)
    for path in _ICONS[name]:
        curve = len(path) > 20 or isinstance(path, _Bend)
        pts = _bend(at(path[0]), at(path[1]), at(path[2])) if isinstance(path, _Bend) else [
               ((off + (x + 0.5) * scale), (off + (y + 0.5) * scale)) if curve and i < 49 else (at(x), at(y))
               for i, (x, y) in enumerate(path)]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            straight = x0 == x1 or y0 == y1
            t = w if straight and not curve else w * 1.25  # 빗금·곡선은 흐려 보이므로 조금 굵게
            n = hypot(x1 - x0, y1 - y0)
            ex, ey = ((x1 - x0) / n * t / 2, (y1 - y0) / n * t / 2) if n else (t / 2, 0)  # 길이 0 = 점
            # 반듯한 선은 끝까지 각지게, 나머지는 끝을 둥글게
            q = [(x0 - ex + ey, y0 - ey - ex), (x1 + ex + ey, y1 + ey - ex), (x1 + ex - ey, y1 + ey + ex),
                 (x0 - ex - ey, y0 - ey + ex)] if straight and not curve else \
                [(x0 + ey, y0 - ex), (x1 + ey, y1 - ex), (x1 - ey, y1 + ex), (x0 - ey, y0 + ex)]
            d.polygon([(round(x * _SS), round(y * _SS)) if not straight or curve else
                       (round(x * _SS) - (x > (x0 + x1) / 2), round(y * _SS) - (y > (y0 + y1) / 2)) for x, y in q], fill=255)
            if not straight or curve:
                r = t / 2 * _SS
                for x, y in ((x0, y0), (x1, y1)):
                    d.ellipse((x * _SS - r, y * _SS - r, x * _SS + r - 1, y * _SS + r - 1), fill=255)
    return im.resize((cell, cell), Image.Resampling.BOX)
