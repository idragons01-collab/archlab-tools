"""도장 그림 만들기 핵심 기능 (화면과 분리: B급PDF에서도 그대로 쓸 수 있게).

- 막도장(목도장): 원형·타원형 테두리 안에 이름
- 사무소 원형 도장: 바깥 고리에 상호, 가운데에 '건축사인' 같은 글자
- 글씨체: 전서체, 고인체, 해서체, 초서체
  (PC에 깔린 해당 글꼴을 고를 수 있고, 없으면 내장 무료 글꼴로 비슷하게 만든다)
- 결과: 투명 배경 PNG, 도장 크기 PDF
"""
from __future__ import annotations

import math
import os
import random
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

JEONSEO = "전서체"
GOIN = "고인체"
HAESEO = "해서체"
CHOSEO = "초서체"
STYLES = (JEONSEO, GOIN, HAESEO, CHOSEO)
# 내장 글꼴: (파일, 가변 굵기)  - 모두 SIL OFL 무료 글꼴
BUILTIN_FONTS = {
    JEONSEO: ("NotoSansKR.ttf", 420),
    GOIN: ("NotoSansKR.ttf", 620),
    HAESEO: ("SongMyung-Regular.ttf", None),
    CHOSEO: ("NanumBrushScript-Regular.ttf", None),
}
# PC에 깔린 글꼴 이름에서 글씨체를 알아보는 낱말
STYLE_KEYWORDS = {
    JEONSEO: ("전서", "篆", "jeonseo", "jeon seo", "seal", "인장", "injang"),
    GOIN: ("고인", "古印", "goin", "koin"),
    HAESEO: ("해서", "楷", "haeseo", "궁서", "gungsuh", "kaishu"),
    CHOSEO: ("초서", "草書", "choseo", "흘림", "붓글씨", "brush", "cursive"),
}
BUILTIN = "기본 내장 글꼴"

KIND_NAME = "막도장"
KIND_ROUND = "원형 도장"
KIND_OFFICE = "사무소 원형 도장"
MARK_NONE = "없음"
MARK_DOT = "점 ∙"
MARK_STAR = "별 ★"
MARK_NUM = "숫자"
MARKS = (MARK_DOT, MARK_STAR, MARK_NUM, MARK_NONE)

KIND_PLATE = "명판"
ALIGN_LEFT = "왼쪽"
ALIGN_JUSTIFY = "배분"
ALIGN_RIGHT = "오른쪽"
ALIGNS = (ALIGN_LEFT, ALIGN_JUSTIFY, ALIGN_RIGHT)
PLATE_FIELDS = ("사업자등록번호", "상호", "대표", "성명", "주소", "업태·종목", "전화", "직접 입력")
PLATE_DEFAULT = [
    ("사업자등록번호", "등록번호 : 000-00-00000", 3.6, ALIGN_LEFT),
    ("상호", "○○건축사사무소", 5.0, ALIGN_JUSTIFY),
    ("대표", "대표 : 홍 길 동", 3.6, ALIGN_LEFT),
    ("주소", "서울특별시 ○○구 ○○로 00", 3.2, ALIGN_LEFT),
    ("업태·종목", "업태 : 서비스   종목 : 건축설계", 3.2, ALIGN_LEFT),
]
PLATE_SIZE_MM = (65.0, 30.0)

KIND_COPY = "원본대조필"
KIND_REUSE = "이면지 재활용"
KINDS = (KIND_NAME, KIND_ROUND, KIND_OFFICE, KIND_COPY, KIND_PLATE, KIND_REUSE)
COPY_TEXT = "원본대조필"
COPY_SIZE_MM = (51.0, 11.0)  # 가로, 세로
REUSE_TEXT = "이면지 재활용"
REUSE_RATIO = 0.22           # 세로/가로
REUSE_W_MM = (20.0, 180.0)   # 가로 크기 범위

ORDER_AUTO = "자동 (한글 가로, 한자 세로)"
ORDER_ROW = "가로로 읽기 (김철/수인)"
ORDER_COL = "세로로 읽기 (오른쪽 줄부터)"
ORDERS = (ORDER_AUTO, ORDER_ROW, ORDER_COL)

LAYOUT_AUTO = "자동"
LAYOUT_COL = "세로 한 줄"
LAYOUT_TWO = "세로 두 줄 (오른쪽부터)"
LAYOUT_ROW = "가로 한 줄"
LAYOUTS = (LAYOUT_AUTO, LAYOUT_COL, LAYOUT_TWO, LAYOUT_ROW)

OVAL_RATIO = 1.5  # 타원형 막도장 세로/가로

COLORS = {"인주 빨강": "#c8161d", "주황 빨강": "#e0301e", "검정": "#111111", "파랑": "#1a3fa8"}


def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def builtin_font_path(style: str = JEONSEO) -> Path:
    return resource_dir() / "fonts" / BUILTIN_FONTS.get(style, BUILTIN_FONTS[JEONSEO])[0]


# ---------------------------------------------------------------- 설정 묶음
@dataclass
class StampSpec:
    kind: str = KIND_NAME
    name: str = "홍길동"                 # 막도장 글자
    ring_text: str = "○○건축사사무소"     # 사무소 도장 바깥 글자
    center_text: str = "건축사인"         # 사무소 도장 가운데 글자 (줄바꿈 가능)
    style: str = JEONSEO
    font_path: str = ""                  # 비우면 내장 글꼴
    font_index: int = 0
    size_mm: float = 12.0                # 지름(타원이면 가로)
    oval: bool = False                   # 막도장 타원형
    mark: str = MARK_DOT                 # 사무소 도장 맨 위 표시 (점, 별, 숫자, 없음)
    mark_n: int = 1                      # 점·별이면 개수, 숫자면 그 숫자 (1~9)
    plate_lines: list = field(default_factory=lambda: [(t, sz, al) for _f, t, sz, al in PLATE_DEFAULT])
    plate_w: float = PLATE_SIZE_MM[0]
    plate_h: float = PLATE_SIZE_MM[1]
    plate_border: bool = False
    reuse_w: float = 60.0                # 이면지 재활용 도장 가로
    angle: float = 15.0                  # 이면지 재활용 도장 기울기(도). +는 오른쪽 위로
    add_in: bool = True                  # 원형 도장 끝에 '인' 붙이기
    order: str = ORDER_AUTO              # 원형 도장 글자 읽는 순서
    fill_border: bool = True             # 막도장 글자를 테두리 모양에 맞춰 꽉 채우기
    layout: str = LAYOUT_AUTO
    border_mm: float = 0.0               # 0이면 크기에 맞춰 자동
    double_ring: bool = False            # 사무소 도장 바깥 이중 테두리
    inner_ring: bool = True              # 사무소 도장 고리 글자와 가운데 글자 사이 구분 원
    color: str = "#c8161d"
    worn: bool = False                   # 실제 찍은 듯한 인주 느낌
    seed: int = 7
    extra: dict = field(default_factory=dict)

    def copy(self, **kw) -> "StampSpec":
        return replace(self, **kw)


# ---------------------------------------------------------------- 글꼴
_font_cache: dict = {}


def _load_font(path: str, index: int, px: int, weight: int | None) -> ImageFont.FreeTypeFont:
    key = (path, index, px, weight)
    f = _font_cache.get(key)
    if f is None:
        f = ImageFont.truetype(path, px, index=index)
        if weight is not None:
            try:
                f.set_variation_by_axes([weight])
            except Exception:  # 가변 글꼴이 아니면 무시
                pass
        if len(_font_cache) > 64:
            _font_cache.clear()
        _font_cache[key] = f
    return f


def _is_builtin(spec: StampSpec) -> bool:
    return not spec.font_path or not Path(spec.font_path).exists()


GLYPH_SCALE = 0.98  # 칸보다 조금 작게 (도장 윤곽에 덜 잘리게, 사용자 요청 2026-12-31)
_REF_BOX: dict = {}


def _ref_box(f, big: int):
    """글자 틀: 받침까지 꽉 찬 한글과 한자를 그렸을 때의 자리 (글꼴·크기마다 한 번)."""
    key = (id(f), big)
    hit = _REF_BOX.get(key)
    rb = hit[1] if hit and hit[0] is f else None  # 같은 글꼴 개체일 때만 (id는 다시 쓰일 수 있다)
    if rb is None:
        canvas = Image.new("L", (big * 2, big * 2), 0)
        d = ImageDraw.Draw(canvas)
        boxes = []
        for ch in ("뷁", "國", "횡"):
            if _has_glyph(f, ch):
                canvas.paste(0, (0, 0, big * 2, big * 2))
                d.text((big, big), ch, font=f, fill=255, anchor="mm")
                b = canvas.getbbox()
                if b:
                    boxes.append(b)
        if boxes:
            rb = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        else:
            rb = (big, big, big, big)
        if len(_REF_BOX) > 128:
            _REF_BOX.clear()
        _REF_BOX[key] = (f, rb)
    return rb


def glyph_mask(ch: str, spec: StampSpec, cell_w: int, cell_h: int, fill: bool = True,
               stretch_limit: float | None = None) -> Image.Image:
    """한 글자를 칸 크기(cell_w x cell_h)에 꽉 채운 흑백 마스크(L)."""
    builtin = _is_builtin(spec)
    path = str(builtin_font_path(spec.style)) if builtin else spec.font_path
    index = 0 if builtin else spec.font_index
    big = max(64, int(max(cell_w, cell_h) * 1.6))
    weight = BUILTIN_FONTS.get(spec.style, (None, None))[1] if builtin else None
    f = _load_font(path, index, big, weight)
    if not _has_glyph(f, ch):
        f = _load_font(str(builtin_font_path(JEONSEO)), 0, big, 500)
    canvas = Image.new("L", (big * 2, big * 2), 0)
    d = ImageDraw.Draw(canvas)
    d.text((big, big), ch, font=f, fill=255, anchor="mm")
    bb = canvas.getbbox()
    if not bb:
        return Image.new("L", (cell_w, cell_h), 0)
    if fill:
        # 모든 글자를 같은 틀(꽉 찬 글자 '뷁·國'의 자리)로 잘라 같은 배율로 늘인다.
        # 글자마다 제 크기에 맞춰 늘이면 '이'와 '김'의 초성·중성·종성 비율이 달라지기 때문이다.
        rb = _ref_box(f, big)
        bb = (min(bb[0], rb[0]), min(bb[1], rb[1]), max(bb[2], rb[2]), max(bb[3], rb[3]))
    g = canvas.crop(bb)
    if builtin and spec.style == JEONSEO:
        g = _jeonseo_effect(g)
    elif builtin and spec.style == GOIN:
        g = _goin_effect(g, ord(ch))
    elif builtin and spec.style == CHOSEO:
        g = _thicken(g, 0.045)
    if fill:
        # 도장 글씨처럼 칸을 꽉 채운다. 너무 좁은 글자(ㅣ 등)는 지나치게 늘이지 않는다.
        gw, gh = g.size
        sx, sy = cell_w * GLYPH_SCALE / gw, cell_h * GLYPH_SCALE / gh
        lim = stretch_limit or (2.6 if spec.style in (JEONSEO, GOIN) else 1.8)
        if sx > sy * lim:
            sx = sy * lim
        if sy > sx * lim:
            sy = sx * lim
        nw, nh = max(1, round(gw * sx)), max(1, round(gh * sy))
        g = g.resize((nw, nh), Image.LANCZOS)
    else:
        g.thumbnail((cell_w, cell_h), Image.LANCZOS)
    out = Image.new("L", (cell_w, cell_h), 0)
    out.paste(g, ((cell_w - g.width) // 2, (cell_h - g.height) // 2))
    return out


def _odd(n: float) -> int:
    n = max(3, int(n))
    return n if n % 2 else n + 1


def _jeonseo_effect(g: Image.Image) -> Image.Image:
    """내장 글꼴로 전서 느낌: 획 굵기를 고르게, 끝과 꺾임을 둥글게."""
    k = _odd(max(g.size) * 0.05)
    g = g.filter(ImageFilter.GaussianBlur(k / 2.0))
    g = g.point(lambda v: 255 if v > 118 else 0)
    g = g.filter(ImageFilter.GaussianBlur(1.2))
    return g


def _thicken(g: Image.Image, ratio: float) -> Image.Image:
    k = _odd(max(g.size) * ratio)
    pad = k
    big = Image.new("L", (g.width + 2 * pad, g.height + 2 * pad), 0)
    big.paste(g, (pad, pad))
    return big.filter(ImageFilter.MaxFilter(k))


def _goin_effect(g: Image.Image, seed: int) -> Image.Image:
    """내장 글꼴로 고인(古印) 느낌: 모서리가 닳아 둥글고 획 가장자리가 고르지 않게."""
    w, h = g.size
    rnd = random.Random(seed)
    k = max(w, h) * 0.03
    soft = g.filter(ImageFilter.GaussianBlur(k))
    small = Image.new("L", (max(4, w // 14), max(4, h // 14)))
    small.putdata([rnd.randint(0, 255) for _ in range(small.width * small.height)])
    noise = small.resize((w, h), Image.BICUBIC)
    mixed = Image.blend(soft, noise, 0.22)
    out = mixed.point(lambda v: 255 if v > 112 else 0)
    return out.filter(ImageFilter.GaussianBlur(1.0))


# ---------------------------------------------------------------- 글자 배치
def _grid(chars: list[str], layout: str) -> list[list[str]]:
    """세로 줄(column) 목록, 오른쪽 줄부터. 각 줄은 위→아래 글자."""
    n = len(chars)
    if layout == LAYOUT_AUTO:
        layout = LAYOUT_COL if n <= 3 else LAYOUT_TWO
    if layout == LAYOUT_ROW:
        return [[c] for c in reversed(chars)]  # 가로: 각 글자가 한 줄, 왼쪽부터 읽히게
    if layout == LAYOUT_COL or n <= 1:
        return [chars]
    if n == 3:  # 성은 오른쪽 한 칸 크게, 이름 두 자는 왼쪽 위아래
        return [chars[:1], chars[1:]]
    half = (n + 1) // 2
    return [chars[:half], chars[half:]]


def _fit_cells(cols: list[list[str]], rx: float, ry: float, span: float = 0.84, slack: float = 1.12):
    """타원(rx, ry) 안에 칸 위치를 정한다. 반환: [(글자, x0, y0, x1, y1)] (중심 0,0 기준)."""
    ncol = len(cols)
    W = 2 * rx * (span if ncol > 1 else 1)
    # 줄 너비: 한 줄이면 타원 폭 대부분, 여러 줄이면 고르게
    cells = []
    gap = 0.09 * rx
    col_w = (2 * rx * span) / ncol if ncol > 1 else 2 * rx
    for ci, col in enumerate(cols):
        # 오른쪽 줄부터
        x1 = rx * span - ci * col_w if ncol > 1 else rx
        x0 = x1 - col_w
        if ncol == 1:
            x0, x1 = -rx, rx
        nrow = len(col)
        H = 2 * ry * span
        row_h = H / nrow
        for ri, ch in enumerate(col):
            y0 = -H / 2 + ri * row_h
            y1 = y0 + row_h
            cells.append([ch, x0 + gap / 2, y0 + gap / 2, x1 - gap / 2, y1 - gap / 2])
    # 각 칸을 타원 안으로 줄인다: 먼저 가로, 그다음 세로
    out = []

    def inside(x0, y0, x1, y1):
        for px in (x0, x1):
            for py in (y0, y1):
                if (px / (rx * slack)) ** 2 + (py / (ry * slack)) ** 2 > 1:
                    return False
        return True

    def shrink(a0, a1, f):
        """가운데 쪽 변은 두고 바깥쪽 변만 줄인다 (칸이 가운데를 걸치면 양쪽)."""
        L = (a1 - a0) * f
        eps = 1e-6
        if a0 >= -eps:
            return a0, a0 + L
        if a1 <= eps:
            return a1 - L, a1
        m = (a0 + a1) / 2
        return m - L / 2, m + L / 2

    for ch, x0, y0, x1, y1 in cells:
        w0 = x1 - x0
        while not inside(x0, y0, x1, y1) and (x1 - x0) > w0 * 0.45:
            x0, x1 = shrink(x0, x1, 0.97)
        while not inside(x0, y0, x1, y1) and (y1 - y0) > 4:
            y0, y1 = shrink(y0, y1, 0.97)
        out.append((ch, x0, y0, x1, y1))
    _ = W
    return out


# ---------------------------------------------------------------- 그리기
def mm_to_px(mm: float, ppm: float) -> int:
    return max(1, round(mm * ppm))


def _auto_border(size_mm: float) -> float:
    return max(0.45, min(1.2, size_mm * 0.055))


def render_mask(spec: StampSpec, ppm: float = 40.0) -> Image.Image:
    """도장 모양 마스크(L, 255=잉크). ppm = 1mm 당 픽셀 수."""
    if spec.kind == KIND_OFFICE:
        return _render_office(spec, ppm)
    if spec.kind == KIND_ROUND:
        return _render_round(spec, ppm)
    if spec.kind == KIND_COPY:
        return _render_copy(spec, ppm)
    if spec.kind == KIND_PLATE:
        return _render_plate(spec, ppm)
    if spec.kind == KIND_REUSE:
        return _render_reuse(spec, ppm)
    return _render_name(spec, ppm)


def _render_name(spec: StampSpec, ppm: float) -> Image.Image:
    W = mm_to_px(spec.size_mm, ppm)
    H = mm_to_px(spec.size_mm * (OVAL_RATIO if spec.oval else 1.0), ppm)
    pad = max(2, int(ppm * 0.3))
    im = Image.new("L", (W + 2 * pad, H + 2 * pad), 0)
    d = ImageDraw.Draw(im)
    bw = max(1, round((spec.border_mm or _auto_border(spec.size_mm)) * ppm))
    d.ellipse([pad, pad, pad + W - 1, pad + H - 1], outline=255, width=bw)
    chars = [c for c in (spec.name or "").strip() if not c.isspace()] or ["인"]
    cols = _grid(chars, spec.layout)
    inner_gap = bw * 1.3 + ppm * 0.25
    rx, ry = W / 2 - bw - inner_gap, H / 2 - bw - inner_gap
    cx, cy = pad + W / 2, pad + H / 2
    if spec.fill_border and len(cols) == 1:
        rx = W / 2 - bw - (bw * 0.9 + ppm * 0.15)
        ry = H / 2 - bw * 1.6 - ppm * 0.1
        layer = _fill_layer(cols, spec, rx, ry)
        full = Image.new("L", im.size, 0)
        full.paste(layer, (int(cx - layer.width / 2), int(cy - layer.height / 2)))
        clip = Image.new("L", im.size, 0)  # 테두리 바깥으로는 나가지 않게
        ImageDraw.Draw(clip).ellipse([pad + bw * 0.5, pad + bw * 0.5, pad + W - 1 - bw * 0.5, pad + H - 1 - bw * 0.5],
                                     fill=255)
        im.paste(255, (0, 0), ImageChops.multiply(full, clip))
        return im
    span = 0.92 if len(cols) > 1 else 0.90
    _place(im, spec, _fit_cells(cols, rx, ry, span), cx, cy, rx, ry)
    return im


def _fill_layer(cols: list[list[str]], spec: StampSpec, rx: float, ry: float) -> Image.Image:
    """한 줄로 세운 글자를 테두리 안 높이에 꽉 채운다 (목도장처럼).
    모든 글자를 같은 크기의 네모 칸에 넣고 찌그러뜨리지 않는다.
    맨 위·아래 글자의 모서리는 테두리에 닿거나 겹쳐도 된다."""
    Wd, Hd = max(4, int(2 * rx)), max(4, int(2 * ry))
    col = cols[0]
    n = len(col)
    gy = Hd * (0.025 if n > 1 else 0)
    row_h = (Hd - gy * (n - 1)) / n
    w = int(Wd * (0.80 if n > 1 else 0.78))
    layer = Image.new("L", (Wd, Hd), 0)
    for ri, ch in enumerate(col):
        y0 = ri * (row_h + gy)
        g = glyph_mask(ch, spec, max(2, w), max(2, int(row_h)), stretch_limit=2.6)
        layer.paste(255, ((Wd - w) // 2, int(y0)), g)
    return layer


def _place(im: Image.Image, spec: StampSpec, cells, cx: float, cy: float, rx: float, ry: float,
           clip_e: float = 1.04) -> None:
    """글자를 그리고 안쪽 타원 밖으로 나간 부분은 잘라 테두리에 닿지 않게 한다."""
    layer = Image.new("L", im.size, 0)
    for ch, x0, y0, x1, y1 in cells:
        w, h = int(x1 - x0), int(y1 - y0)
        if w < 2 or h < 2:
            continue
        g = glyph_mask(ch, spec, w, h)
        layer.paste(255, (int(cx + x0), int(cy + y0)), g)
    clip = Image.new("L", im.size, 0)
    e = clip_e
    ImageDraw.Draw(clip).ellipse([cx - rx * e, cy - ry * e, cx + rx * e, cy + ry * e], fill=255)
    im.paste(255, (0, 0), ImageChops.multiply(layer, clip))


_glyph_cache: dict = {}


def _has_glyph(f: ImageFont.FreeTypeFont, ch: str) -> bool:
    key = (id(f), ch)
    v = _glyph_cache.get(key)
    if v is None:
        try:
            a, b = f.getmask(ch), f.getmask("\uffff")
            v = bool(a.getbbox()) and (a.size != b.size or bytes(a) != bytes(b))
        except Exception:
            v = False
        _glyph_cache[key] = v
    return v


def _char_tile(ch: str, spec: StampSpec, size_px: int):
    """한 글자를 글꼴 본래 비율 그대로 그린 조각. 반환: (마스크, 글자 폭, 위쪽 기준선 거리)."""
    builtin = _is_builtin(spec)
    path = str(builtin_font_path(spec.style)) if builtin else spec.font_path
    index = 0 if builtin else spec.font_index
    weight = BUILTIN_FONTS.get(spec.style, (None, None))[1] if builtin else None
    fpx = max(6, int(size_px * 1.12))
    f = _load_font(path, index, fpx, weight)
    if ch.strip() and not _has_glyph(f, ch):  # 이 글꼴에 없는 글자(○ 등)는 내장 고딕으로
        f = _load_font(str(builtin_font_path(JEONSEO)), 0, fpx, 500)
    ref = f.getbbox("가", anchor="ls")       # 한글 높이를 기준으로 줄 높이를 맞춘다
    asc = -ref[1]
    adv = f.getlength(ch) if ch.strip() else fpx * 0.35
    pad = int(fpx * 0.3)
    W, H = int(adv + 2 * pad) + 1, int(fpx * 1.5) + 2 * pad
    g = Image.new("L", (W, H), 0)
    base = pad + asc
    if ch.strip():
        ImageDraw.Draw(g).text((pad, base), ch, font=f, fill=255, anchor="ls")
        if builtin and spec.style == JEONSEO:
            k = _odd(size_px * 0.06)
            g = g.filter(ImageFilter.GaussianBlur(k / 3.0)).point(lambda v: 255 if v > 95 else 0)
            g = g.filter(ImageFilter.GaussianBlur(1.0))
        elif builtin and spec.style == GOIN:
            rnd = random.Random(ord(ch))
            soft = g.filter(ImageFilter.GaussianBlur(size_px * 0.035))
            sm = Image.new("L", (max(4, W // 10), max(4, H // 10)))
            sm.putdata([rnd.randint(0, 255) for _ in range(sm.width * sm.height)])
            g = Image.blend(soft, sm.resize((W, H), Image.BICUBIC), 0.2).point(lambda v: 255 if v > 112 else 0)
            g = g.filter(ImageFilter.GaussianBlur(1.0))
        elif builtin and spec.style == CHOSEO:
            g = g.filter(ImageFilter.MaxFilter(_odd(size_px * 0.05)))
    return g, adv, pad, base, asc


def _render_plate(spec: StampSpec, ppm: float) -> Image.Image:
    """명판: 사각형(테두리는 선택) 안에 여러 줄. 줄마다 글자 크기·정렬(왼쪽, 배분, 오른쪽)."""
    Wmm = max(10.0, float(spec.plate_w or PLATE_SIZE_MM[0]))
    Hmm = max(5.0, float(spec.plate_h or PLATE_SIZE_MM[1]))
    W, H = mm_to_px(Wmm, ppm), mm_to_px(Hmm, ppm)
    pad = max(2, int(ppm * 0.3))
    im = Image.new("L", (W + 2 * pad, H + 2 * pad), 0)
    d = ImageDraw.Draw(im)
    bw = max(1, round((spec.border_mm or 0.45) * ppm))
    if spec.plate_border:
        d.rectangle([pad, pad, pad + W - 1, pad + H - 1], outline=255, width=bw)
    margin_x = ppm * (2.2 if spec.plate_border else 1.2)
    margin_y = ppm * (1.6 if spec.plate_border else 0.8)
    lines = [(str(t or ""), float(sz or 3.5), al) for t, sz, al in (spec.plate_lines or [])]
    if not lines:
        return im
    sizes = [max(1.0, sz) * ppm for _t, sz, _a in lines]
    avail_h = H - 2 * margin_y
    k = min(1.0, avail_h * 0.92 / sum(sizes))  # 줄이 넘치면 모두 같은 비율로 줄인다
    sizes = [sz * k for sz in sizes]
    gap = (avail_h - sum(sizes)) / max(1, len(lines) - 1) if len(lines) > 1 else 0
    y = pad + margin_y + (avail_h - sum(sizes)) / 2 if len(lines) == 1 else pad + margin_y
    left, right = pad + margin_x, pad + W - margin_x
    avail_w = right - left
    for (text, _sz, align), spx in zip(lines, sizes):
        text = text.rstrip()
        if text:
            tiles = [_char_tile(ch, spec, int(spx)) for ch in text]
            if align == ALIGN_JUSTIFY:
                tiles2 = [t for t, ch in zip(tiles, text) if ch.strip()]
                total = sum(t[1] for t in tiles2)
                n = len(tiles2)
                g_ = (avail_w - total) / (n - 1) if n > 1 else 0
                sx = 1.0
                if g_ < spx * 0.02:
                    g_ = spx * 0.02
                    sx = avail_w / (total + g_ * max(0, n - 1))
                xs, x = [], 0.0
                for t in tiles2:
                    xs.append(x)
                    x += t[1] + g_ / sx
                line_w, use = x - g_ / sx, tiles2
                if n == 1:
                    xs = [(avail_w / sx - total) / 2]
            else:
                total = sum(t[1] for t in tiles)
                sx = min(1.0, avail_w / max(1.0, total))
                xs, x = [], 0.0
                for t in tiles:
                    xs.append(x)
                    x += t[1]
                line_w, use = total, tiles
            lw = int(max(line_w, max((xx + t[0].width) for xx, t in zip(xs, use))) + 4)
            th = max(t[0].height for t in use)
            row = Image.new("L", (lw + max(t[2] for t in use) * 2, th), 0)
            base = max(t[3] for t in use)
            for xx, (g, adv, p_, b_, asc) in zip(xs, use):
                row.paste(255, (int(xx), int(base - b_)), g)
            ox = max(t[2] for t in use)
            asc = use[0][4]
            if sx < 1.0:
                row = row.resize((max(1, int(row.width * sx)), row.height), Image.LANCZOS)
                ox = int(ox * sx)
                line_w *= sx
            if align == ALIGN_RIGHT:
                x0 = right - line_w
            elif align == ALIGN_JUSTIFY:
                x0 = left
            else:
                x0 = left
            # 줄 칸의 위쪽(y)에 한글 윗선이 오도록
            im.paste(255, (int(x0 - ox), int(y + spx - (base) - (spx - asc) * 0)), row)
        y += spx + gap
    return im


def _render_copy(spec: StampSpec, ppm: float) -> Image.Image:
    """원본대조필 스탬프: 가로 51mm × 세로 11mm 사각 테두리, 왼쪽에 글자, 오른쪽 끝에 날인용 빈 칸."""
    Wmm, Hmm = COPY_SIZE_MM
    W, H = mm_to_px(Wmm, ppm), mm_to_px(Hmm, ppm)
    pad = max(2, int(ppm * 0.3))
    im = Image.new("L", (W + 2 * pad, H + 2 * pad), 0)
    d = ImageDraw.Draw(im)
    bw = max(1, round((spec.border_mm or 0.55) * ppm))
    x0, y0, x1, y1 = pad, pad, pad + W - 1, pad + H - 1
    d.rectangle([x0, y0, x1, y1], outline=255, width=bw)
    box = H  # 오른쪽 정사각 칸 (세로와 같은 폭)
    xd = x1 - box + bw
    d.rectangle([xd - bw + 1, y0, xd, y1], fill=255)  # 나눔선
    # 글자: 왼쪽 칸에 다섯 글자를 고르게
    chars = list(COPY_TEXT)
    left, right = x0 + bw + ppm * 1.6, xd - bw - ppm * 1.6
    gh = int((H - 2 * bw) * 0.66)
    step = (right - left) / len(chars)
    gw = int(min(step * 0.86, gh * 1.0))
    cy = (y0 + y1) / 2
    for i, ch in enumerate(chars):
        g = glyph_mask(ch, spec, max(2, gw), max(2, gh), fill=False)
        cx = left + step * (i + 0.5)
        im.paste(255, (int(cx - gw / 2), int(cy - gh / 2)), g)
    return im


def reuse_box(spec: StampSpec) -> tuple[float, float]:
    """이면지 재활용 도장을 기울였을 때 차지하는 가로, 세로 (mm)."""
    w, h, t = spec.reuse_w, spec.reuse_w * REUSE_RATIO, math.radians(spec.angle)
    return (w * abs(math.cos(t)) + h * abs(math.sin(t)), w * abs(math.sin(t)) + h * abs(math.cos(t)))


def _render_reuse(spec: StampSpec, ppm: float) -> Image.Image:
    """이면지 재활용 스탬프: 모서리가 둥근 네모 안에 글자 한 줄. 크기를 바꾸면 전체가 같은 비율로, 각도만큼 기울인다."""
    k = 3 if ppm < 15 else 1  # 화면용 작은 그림은 크게 그렸다 줄여 매끈하게
    p = ppm * k
    W, H = mm_to_px(spec.reuse_w, p), mm_to_px(spec.reuse_w * REUSE_RATIO, p)
    pad = max(2, int(p * 0.3))
    im = Image.new("L", (W + 2 * pad, H + 2 * pad), 0)
    bw = max(1, round((spec.border_mm or max(0.4, spec.reuse_w * 0.012)) * p))
    ImageDraw.Draw(im).rounded_rectangle([pad, pad, pad + W - 1, pad + H - 1], radius=H * 0.18, outline=255, width=bw)
    # 글자: 글꼴 본래 비율로 한 줄. 남는 폭은 글자 사이에 고르게 나눈다
    want = max(6, int(H * 0.56))
    z = max(1.0, want / 400)  # 아주 큰 글자는 작게 그려 키운다 (초서체 획 굵게 하기가 크기에 따라 몹시 느려진다)
    tiles = [_char_tile(ch, spec, int(want / z)) for ch in REUSE_TEXT]
    avail = (W - 2 * bw - H * 0.5) / z
    gap = max(0.0, (avail - sum(t[1] for t in tiles)) / len(tiles))
    ox, base = max(t[2] for t in tiles), max(t[3] for t in tiles)
    row = Image.new("L", (int(sum(t[1] + gap for t in tiles)) + 3 * ox, max(t[0].height for t in tiles)), 0)
    x = float(ox)
    for g, adv, tp, tb, _asc in tiles:
        row.paste(255, (int(x - tp), int(base - tb)), g)
        x += adv + gap
    row = row.crop(row.getbbox() or (0, 0, 1, 1))
    f = min(1.0, avail / row.width, H * 0.72 / z / row.height) * z
    if f != 1:
        row = row.resize((max(1, int(row.width * f)), max(1, int(row.height * f))), Image.LANCZOS)
    im.paste(255, ((im.width - row.width) // 2, (im.height - row.height) // 2), row)
    if spec.angle % 360:
        im = im.rotate(spec.angle, resample=Image.BICUBIC, expand=True)
    return im.resize((max(1, round(im.width / k)), max(1, round(im.height / k))), Image.BOX) if k > 1 else im


def _is_hanja(ch: str) -> bool:
    o = ord(ch)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF


def round_chars(spec: StampSpec) -> list[str]:
    chars = [c for c in (spec.name or "").strip() if not c.isspace()] or ["인"]
    hanja = all(_is_hanja(c) for c in chars)
    if spec.add_in and chars[-1] not in ("인", "印", "之印"):
        chars.append("印" if hanja else "인")
    return chars


def round_grid(spec: StampSpec) -> list[list[str]]:
    """원형 도장 글자 배치. 반환: 줄(row) 목록, 각 줄은 왼쪽→오른쪽 칸. 빈 칸은 ''."""
    chars = round_chars(spec)
    n = len(chars)
    order = spec.order
    if order == ORDER_AUTO:
        order = ORDER_COL if all(_is_hanja(c) for c in chars) else ORDER_ROW
    if n == 1:
        return [[chars[0]]]
    if n == 2:
        return [[chars[0]], [chars[1]]] if order == ORDER_COL else [[chars[0], chars[1]]]
    if n == 3:  # 첫 글자(성)는 오른쪽에 길게, 나머지 두 글자는 왼쪽 위아래
        return [[chars[1], chars[0]], [chars[2], ""]]
    cols = 2 if n <= 6 else 3
    rows = -(-n // cols)
    grid = [["" for _ in range(cols)] for _ in range(rows)]
    for i, ch in enumerate(chars):
        if order == ORDER_COL:  # 오른쪽 줄부터 위→아래
            c, r = cols - 1 - i // rows, i % rows
        else:                   # 위 줄부터 왼쪽→오른쪽
            r, c = divmod(i, cols)
        if r < rows and 0 <= c < cols:
            grid[r][c] = ch
    return grid


def _render_round(spec: StampSpec, ppm: float) -> Image.Image:
    """원형 도장: 원 하나에 이름(+인)을 2×2 등으로 꽉 채운다. 글자 모서리는 테두리에 겹쳐도 된다."""
    D = mm_to_px(spec.size_mm, ppm)
    pad = max(2, int(ppm * 0.3))
    S_ = D + 2 * pad
    im = Image.new("L", (S_, S_), 0)
    d = ImageDraw.Draw(im)
    c = S_ / 2
    R = D / 2
    bw = max(1, round((spec.border_mm or _auto_border(spec.size_mm) * 0.6) * ppm))
    d.ellipse([c - R, c - R, c + R - 1, c + R - 1], outline=255, width=bw)
    grid = round_grid(spec)
    rows, cols = len(grid), max(len(r) for r in grid)
    ri = R - bw
    k = 0.86 if rows * cols > 1 else 0.80
    side_w = 2 * ri * k
    side_h = 2 * ri * k
    if rows != cols:  # 1×2, 2×1 은 원 안에서 조금 더 길게
        if rows > cols:
            side_h = 2 * ri * 0.94
            side_w = 2 * ri * (0.70 if cols == 1 else 0.86)
        else:
            side_w = 2 * ri * 0.94
            side_h = 2 * ri * (0.70 if rows == 1 else 0.86)
    gap = ri * 0.06
    cw = (side_w - gap * (cols - 1)) / cols
    chh = (side_h - gap * (rows - 1)) / rows
    layer = Image.new("L", im.size, 0)
    x0 = c - side_w / 2
    y0 = c - side_h / 2
    for r, row in enumerate(grid):
        for ci, ch in enumerate(row):
            if not ch:
                continue
            w, h = int(cw), int(chh)
            # 3글자일 때 한 줄에 글자가 하나뿐이면 그 칸을 세로로 길게(위아래 두 칸) 쓴다
            x = x0 + ci * (cw + gap)
            if rows == 2 and cols == 2 and r == 0 and not grid[1][ci]:
                h = int(side_h)
            elif rows > 2 and sum(1 for t in row if t) == 1 and cols > 1:  # 한 줄에 한 글자뿐이면 가로로 넓게
                w, x = int(side_w), x0
            g = glyph_mask(ch, spec, max(2, w), max(2, h), stretch_limit=2.6)
            layer.paste(255, (int(x), int(y0 + r * (chh + gap))), g)
    clip = Image.new("L", im.size, 0)
    e = R - bw * 0.5
    ImageDraw.Draw(clip).ellipse([c - e, c - e, c + e, c + e], fill=255)
    im.paste(255, (0, 0), ImageChops.multiply(layer, clip))
    return im


def _render_office(spec: StampSpec, ppm: float) -> Image.Image:
    D = mm_to_px(spec.size_mm, ppm)
    pad = max(2, int(ppm * 0.3))
    S = D + 2 * pad
    im = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(im)
    c = S / 2
    R = D / 2
    auto_bw = _auto_border(spec.size_mm) * (0.9 if spec.double_ring else 0.62)
    bw = max(1, round((spec.border_mm or auto_bw) * ppm))
    d.ellipse([c - R, c - R, c + R - 1, c + R - 1], outline=255, width=bw)
    r_out = R - bw - ppm * 0.15
    if spec.double_ring:
        thin = max(1, round(bw * 0.45))
        g2 = bw * 0.9
        r2 = R - bw - g2
        d.ellipse([c - r2, c - r2, c + r2, c + r2], outline=255, width=thin)
        r_out = r2 - thin - ppm * 0.1
    # 고리 글자 띠
    band = R * 0.30
    r_in = r_out - band
    thin = max(1, round(bw * 0.5))
    if spec.inner_ring:
        d.ellipse([c - r_in, c - r_in, c + r_in, c + r_in], outline=255, width=thin)
    else:
        thin = 0
    # 바깥 고리 글자: 맨 위 표시(점·별·숫자)에서 시작해 시계 방향으로 고르게
    ring = [ch for ch in (spec.ring_text or "") if not ch.isspace()]
    mark = spec.mark if spec.mark in MARKS else MARK_DOT
    mn = max(1, min(9, int(spec.mark_n or 1)))
    if mark == MARK_NONE:
        slots = 0
    elif mark == MARK_NUM:
        slots = 1
    else:
        slots = 1 + (mn - 1) // 3   # 점·별이 많으면 자리를 더 쓴다
    if ring:
        n = len(ring)
        total = n + slots if slots else n
        step = 360 / total
        r_mid = (r_out + r_in + thin) / 2
        ch_h = int((r_out - r_in - thin) * 0.96)
        arc = 2 * math.pi * r_mid * step / 360
        ch_w = int(min(ch_h * 1.1, arc * 0.90))
        first = step * slots / 2 + step / 2 if slots else 0  # 표시가 없으면 첫 글자가 맨 위
        for i, ch in enumerate(ring):
            ang = (first + step * i) % 360
            g = glyph_mask(ch, spec, max(2, ch_w), max(2, ch_h))
            _paste_on_ring(im, g, c, r_mid, ang, ch_h)
        # 맨 위 표시
        band_h = r_out - r_in - thin
        span = step * slots  # 표시에 쓰는 각도
        if mark == MARK_NUM:
            g = glyph_mask(str(mn), spec.copy(font_path="", style=GOIN), max(2, int(ch_w * 0.7)),
                           max(2, int(ch_h * 0.75)), fill=False)
            _paste_on_ring(im, g, c, r_mid, 0, ch_h)
        elif mark in (MARK_DOT, MARK_STAR):
            gap = min(span / mn, 14 if mark == MARK_DOT else 18)
            for k in range(mn):
                a = (k - (mn - 1) / 2) * gap
                t = math.radians(a)
                x, y = c + r_mid * math.sin(t), c - r_mid * math.cos(t)
                if mark == MARK_DOT:
                    dr = max(1.5, band_h * 0.14)
                    d.ellipse([x - dr, y - dr, x + dr, y + dr], fill=255)
                else:
                    _star(d, x, y, max(2.0, band_h * (0.34 if mn <= 3 else 0.26)), rot=a)
    # 가운데 글자
    center = (spec.center_text or "").strip()
    if center:
        lines = [ln.strip() for ln in center.splitlines() if ln.strip()]
        if len(lines) == 1:
            chars = [ch for ch in lines[0] if not ch.isspace()]
            cols = _grid(chars, spec.layout if spec.layout != LAYOUT_AUTO else
                         (LAYOUT_COL if len(chars) <= 2 else LAYOUT_TWO))
        else:  # 줄마다 오른쪽부터 세로 한 줄
            cols = [[ch for ch in ln if not ch.isspace()] for ln in lines]
        if spec.inner_ring:
            # 가운데 글자를 구분 원까지 꽉 채운다 (모서리는 구분 원에 겹쳐도 됨)
            rr = r_in
            _place(im, spec, _fit_cells(cols, rr, rr, 0.95, slack=1.16), c, c, rr, rr, clip_e=1.0)  # 구분 원 바깥으로 나간 부분은 지운다
        else:
            rr = r_in - ppm * 0.3 - (r_out - r_in) * 0.12
            _place(im, spec, _fit_cells(cols, rr, rr, 0.94, slack=1.1), c, c, rr, rr)
    return im


def _paste_on_ring(im: Image.Image, g: Image.Image, c: float, r_mid: float, ang: float, ch_h: int) -> None:
    big = Image.new("L", (int(ch_h * 2.2), int(ch_h * 2.2)), 0)
    big.paste(g, ((big.width - g.width) // 2, (big.height - g.height) // 2))
    rot = big.rotate(-ang, resample=Image.BICUBIC)
    t = math.radians(ang)
    px, py = c + r_mid * math.sin(t), c - r_mid * math.cos(t)
    im.paste(255, (int(px - rot.width / 2), int(py - rot.height / 2)), rot)


def _star(d: ImageDraw.ImageDraw, x: float, y: float, r: float, rot: float = 0.0) -> None:
    pts = []
    for k in range(10):
        a = math.radians(-90 + rot + k * 36)
        rr = r if k % 2 == 0 else r * 0.42
        pts.append((x + rr * math.cos(a), y + rr * math.sin(a)))
    d.polygon(pts, fill=255)


def _worn(mask: Image.Image, seed: int, ppm: float) -> Image.Image:
    """2~3년 쓴 도장처럼 인주가 살짝 고르지 않게 묻은 느낌 (거칠지 않게)."""
    rnd = random.Random(seed)
    w, h = mask.size
    # 큰 얼룩: 인주가 조금 덜 묻은 곳 (완전히 비지 않고 옅게만)
    cell = max(4, int(ppm * 1.2))
    small = Image.new("L", (max(4, w // cell), max(4, h // cell)))
    small.putdata([rnd.randint(0, 255) for _ in range(small.width * small.height)])
    noise = small.resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(ppm * 0.5))
    shade = noise.point(lambda v: 255 if v < 160 else max(185, 255 - (v - 160) * 2))
    # 작은 점: 아주 드물게 인주가 빠진 자리
    dots = Image.new("L", (w, h), 255)
    dd = ImageDraw.Draw(dots)
    for _ in range(int(w * h / (ppm * ppm) * 0.08)):
        x, y = rnd.uniform(0, w), rnd.uniform(0, h)
        r = rnd.uniform(0.04, 0.12) * ppm
        dd.ellipse([x - r, y - r, x + r, y + r], fill=rnd.randint(60, 170))
    dots = dots.filter(ImageFilter.GaussianBlur(max(0.5, ppm * 0.02)))
    # 가장자리를 아주 살짝 부드럽게 (인주가 종이에 스민 느낌)
    m = mask.filter(ImageFilter.GaussianBlur(max(0.4, ppm * 0.025)))
    m = ImageChops.multiply(m, shade)
    return ImageChops.multiply(m, dots)


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def render(spec: StampSpec, ppm: float = 40.0) -> Image.Image:
    """투명 배경 RGBA 도장 그림."""
    m = render_mask(spec, ppm)
    if spec.worn:
        m = _worn(m, spec.seed, ppm)
    rgba = Image.new("RGBA", m.size, hex_rgb(spec.color) + (0,))
    rgba.putalpha(m)
    return rgba


def size_mm_of(img: Image.Image, ppm: float) -> tuple[float, float]:
    return img.width / ppm, img.height / ppm


# ---------------------------------------------------------------- 저장
def save_png(spec: StampSpec, path, dpi: int = 600) -> Path:
    ppm = dpi / 25.4
    im = render(spec, ppm)
    path = Path(path)
    im.save(path, dpi=(dpi, dpi))
    return path


def save_pdf(spec: StampSpec, path, dpi: int = 1200, a4: bool = False) -> Path:
    """도장 크기 그대로의 PDF. a4=True면 A4 한가운데에 실제 크기로."""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas

    ppm = dpi / 25.4
    im = render(spec, ppm)
    wmm, hmm = size_mm_of(im, ppm)
    pt = 72 / 25.4
    path = Path(path)
    if a4:
        pw, ph = 210 * pt, 297 * pt
    else:
        pw, ph = wmm * pt, hmm * pt
    c = rl_canvas.Canvas(str(path), pagesize=(pw, ph))
    c.setTitle("도장")
    c.drawImage(ImageReader(im), (pw - wmm * pt) / 2, (ph - hmm * pt) / 2, wmm * pt, hmm * pt, mask="auto")
    if a4 and spec.kind != KIND_REUSE:  # 이면지 도장은 종이에 바로 찍어 쓰므로 치수 글자를 넣지 않는다
        c.setFont("Helvetica", 8)
        c.setFillGray(0.5)
        c.drawCentredString(pw / 2, 20 * pt, f"{spec.size_mm:g} mm")
    c.showPage()
    c.save()
    return path


# ---------------------------------------------------------------- B급PDF 서명 보관함
def bpdf_signature_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    return Path(base) / "PDF이미지변환기" / "서명"


def save_to_bpdf(spec: StampSpec, label: str = "") -> Path:
    d = bpdf_signature_dir()
    d.mkdir(parents=True, exist_ok=True)
    base = "".join(ch for ch in (label or "도장") if ch not in '\\/:*?"<>|').strip() or "도장"
    n = 1
    while (d / f"{base}_{n}.png").exists():
        n += 1
    out = d / f"{base}_{n}.png"
    im = render(spec, 600 / 25.4)
    bb = im.getchannel("A").getbbox()
    if bb:
        im = im.crop(bb)
    im.save(out, dpi=(600, 600))
    return out
