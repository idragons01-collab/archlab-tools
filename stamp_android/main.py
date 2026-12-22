"""B급stamp 안드로이드판 - 막도장·원형 도장·사무소 도장·원본대조필·명판·이면지 재활용 도장을
휴대폰에서 만들어 PNG/PDF로 저장하고 카카오톡 등으로 보낸다.

도장 그리기는 PC판과 같은 stampcore.py 를 그대로 쓴다 (화면만 휴대폰용).
"""
from __future__ import annotations

__version__ = "1.0.0"

import datetime
import json
import os
import sys
import threading
import traceback
from pathlib import Path

os.environ.setdefault("KIVY_NO_ARGS", "1")

from kivy.config import Config  # noqa: E402

SELFTEST = os.environ.get("BSTAMP_SELFTEST", "")
if sys.platform.startswith("win") or sys.platform == "darwin":  # PC에서 시험할 때 휴대폰 크기 창
    Config.set("graphics", "width", os.environ.get("BSTAMP_W", "412"))
    Config.set("graphics", "height", os.environ.get("BSTAMP_H", "860"))
    if SELFTEST:
        Config.set("graphics", "window_state", "hidden")
Config.set("input", "mouse", "mouse,disable_multitouch")

from kivy.app import App  # noqa: E402
from kivy.clock import Clock, mainthread  # noqa: E402
from kivy.core.text import DEFAULT_FONT, LabelBase  # noqa: E402
from kivy.core.window import Window  # noqa: E402
from kivy.graphics import Color, Line, RoundedRectangle, Rectangle  # noqa: E402
from kivy.graphics.texture import Texture  # noqa: E402
from kivy.metrics import dp, sp  # noqa: E402
from kivy.uix.boxlayout import BoxLayout  # noqa: E402
from kivy.uix.button import Button  # noqa: E402
from kivy.uix.gridlayout import GridLayout  # noqa: E402
from kivy.uix.image import Image as KImage  # noqa: E402
from kivy.uix.label import Label  # noqa: E402
from kivy.uix.scrollview import ScrollView  # noqa: E402
from kivy.uix.slider import Slider  # noqa: E402
from kivy.uix.textinput import TextInput  # noqa: E402
from kivy.uix.togglebutton import ToggleButton  # noqa: E402
from kivy.utils import get_color_from_hex, platform  # noqa: E402
from PIL import Image  # noqa: E402

import androidio  # noqa: E402
import stampcore as S  # noqa: E402

APP_NAME = "B급stamp"
INK2, SUB, PICK, SOFT = "#202936", "#59677A", "#2F64AD", "#eef3fa"
BG, LINE, PAPER = "#f4f5f7", "#dde2e9", "#ffffff"

NAME_SIZES = (10.5, 12.0, 13.5, 15.0, 18.0)
OFFICE_SIZES = (18.0, 21.0, 24.0, 27.0)
ROUND_SIZES = (12.0, 13.5, 15.0, 18.0, 21.0)
REUSE_SIZES = (40, 60, 80, 100, 120, 150)
REUSE_ANGLES = (-45, -30, -15, 0, 15, 30, 45, 90)
PLATE_SIZES = ("65×30", "70×35", "80×40", "90×45", "60×25", "100×50")
BORDERS = ("자동", "0.3", "0.5", "0.8", "1.0", "1.2", "1.5", "2.0")
KIND_LABELS = {S.KIND_NAME: "막도장", S.KIND_ROUND: "원형 도장", S.KIND_OFFICE: "사무소 도장",
               S.KIND_COPY: "원본대조필", S.KIND_PLATE: "명판", S.KIND_REUSE: "이면지 재활용"}
ROWS_BY_KIND = {  # PC판과 같은 순서
    S.KIND_NAME: ("style", "size", "shape", "layout", "border", "color", "worn"),
    S.KIND_ROUND: ("style", "size", "order", "add_in", "border", "color", "worn"),
    S.KIND_OFFICE: ("style", "size", "shape", "mark", "layout", "border", "color", "worn"),
    S.KIND_COPY: ("style", "size", "border", "color", "worn"),
    S.KIND_PLATE: ("style", "size", "shape", "color", "worn"),
    S.KIND_REUSE: ("style", "size", "angle", "border", "color", "worn"),
}
MAX_PX = 5000  # 휴대폰 메모리를 생각해 저장 그림의 긴 변을 이만큼으로 묶는다

DEFAULTS = {
    "kind": S.KIND_NAME, "name": "홍길동", "ring": "○○건축사사무소", "center": "건축사인",
    "mark": S.MARK_DOT, "mark_n": 1, "layout": S.LAYOUT_AUTO, "add_in": True, "order": S.ORDER_AUTO,
    "style": S.JEONSEO, "other_style": S.GOIN, "size": 12.0, "oval": True, "fill": True,
    "double": False, "inner": True, "border": 0.0, "color": S.COLORS["인주 빨강"], "worn": False, "seed": 7,
    "plate_border": False, "plate_w": S.PLATE_SIZE_MM[0], "plate_h": S.PLATE_SIZE_MM[1],
    "plate_n": len(S.PLATE_DEFAULT),
    "plate_lines": [[t, sz, al] for _f, t, sz, al in S.PLATE_DEFAULT] + [["", 3.2, S.ALIGN_LEFT]] * 3,
    "reuse_w": 60.0, "angle": 15.0, "png_dpi": 600, "a4": False,
}


def rgba(h: str, a: float = 1.0):
    c = get_color_from_hex(h)
    return [c[0], c[1], c[2], a]


def clamp(v, lo, hi, dflt):
    try:
        return min(hi, max(lo, float(v)))
    except Exception:
        return dflt


def stamp_dims(spec: S.StampSpec) -> tuple[float, float]:
    """도장이 차지하는 가로, 세로 (mm)."""
    k = spec.kind
    if k == S.KIND_COPY:
        return S.COPY_SIZE_MM
    if k == S.KIND_PLATE:
        return spec.plate_w, spec.plate_h
    if k == S.KIND_REUSE:
        return S.reuse_box(spec)
    if k == S.KIND_NAME and spec.oval:
        return spec.size_mm, spec.size_mm * S.OVAL_RATIO
    return spec.size_mm, spec.size_mm


def safe_dpi(spec: S.StampSpec, want: int) -> int:
    w, h = stamp_dims(spec)
    longest = max(w, h) / 25.4 + 0.1
    return int(max(150, min(want, MAX_PX / longest)))


def size_text(spec: S.StampSpec) -> str:
    k = spec.kind
    if k == S.KIND_COPY:
        return "가로 51 × 세로 11 mm (정해진 크기)"
    if k == S.KIND_PLATE:
        return f"가로 {spec.plate_w:g} × 세로 {spec.plate_h:g} mm"
    if k == S.KIND_REUSE:
        return f"가로 {spec.reuse_w:g} × 세로 {spec.reuse_w * S.REUSE_RATIO:.1f} mm · {angle_text(spec.angle)}"
    if k == S.KIND_NAME and spec.oval:
        return f"{spec.size_mm:g} × {spec.size_mm * S.OVAL_RATIO:g} mm (타원)"
    return f"지름 {spec.size_mm:g} mm"


def angle_text(a: float) -> str:
    return "0도 (반듯하게)" if not a else f"{abs(a):g}도 · 오른쪽 {'위로' if a > 0 else '아래로'}"


def file_label(spec: S.StampSpec) -> str:
    k = spec.kind
    if k in (S.KIND_NAME, S.KIND_ROUND):
        base = spec.name
    elif k == S.KIND_OFFICE:
        base = spec.ring_text
    elif k == S.KIND_PLATE:
        base = next((t for t, _s, _a in spec.plate_lines if str(t).strip()), "명판")
    else:
        base = KIND_LABELS[k]
    base = "".join(ch for ch in str(base) if ch not in '\\/:*?"<>|\n\r\t○')
    base = " ".join(base.split())[:20] or "도장"
    return f"{base}_{KIND_LABELS[k].replace(' ', '')}_{datetime.datetime.now():%Y%m%d_%H%M%S}"


# ---------------------------------------------------------------- 화면 조각
class Card(BoxLayout):
    """흰 바탕 칸. 맨 위에 작은 제목."""

    def __init__(self, title="", **kw):
        super().__init__(orientation="vertical", padding=[dp(14), dp(10), dp(14), dp(12)], spacing=dp(8),
                         size_hint_y=None, **kw)
        self.bind(minimum_height=self.setter("height"))
        with self.canvas.before:
            Color(*rgba(LINE))
            self._edge = RoundedRectangle(radius=[dp(10)])
            Color(*rgba("#ffffff"))
            self._bg = RoundedRectangle(radius=[dp(9)])
        self.bind(pos=self._paint, size=self._paint)
        self.title = None
        if title:
            self.title = text_label(title, color=SUB, bold=True, font_size=sp(13))
            self.add_widget(self.title)

    def _paint(self, *_a):
        self._edge.pos, self._edge.size = self.pos, self.size
        self._bg.pos = (self.x + 1, self.y + 1)
        self._bg.size = (self.width - 2, self.height - 2)


def text_label(text, color=INK2, bold=False, font_size=None, halign="left"):
    lb = Label(text=text, color=rgba(color), bold=bold, font_size=font_size or sp(14), halign=halign,
               valign="middle", size_hint_y=None)
    lb.bind(width=lambda w, v: setattr(w, "text_size", (v, None)),
            texture_size=lambda w, v: setattr(w, "height", max(dp(18), v[1] + dp(2))))
    return lb


def grid(cols: int, row_h: float = 42):
    g = GridLayout(cols=cols, spacing=dp(6), size_hint_y=None, row_default_height=dp(row_h), row_force_default=True)
    g.bind(minimum_height=g.setter("height"))
    return g


class Chip(ToggleButton):
    """눌러서 고르는 단추. 고른 것은 파랑으로 채운다."""

    def __init__(self, **kw):
        kw.setdefault("font_size", sp(14))
        super().__init__(background_normal="", background_down="", **kw)
        self.bind(state=self._paint)
        self._paint()

    def _paint(self, *_a):
        down = self.state == "down"
        self.background_color = rgba(PICK if down else SOFT)
        self.color = rgba("#ffffff" if down else INK2)


def flat_button(text, cb, primary=False, **kw):
    kw.setdefault("font_size", sp(15))
    b = Button(text=text, background_normal="", background_down="", bold=primary,
               background_color=rgba(PICK if primary else SOFT), color=rgba("#ffffff" if primary else INK2), **kw)
    b.bind(on_release=lambda *_a: cb())
    return b


class Field(TextInput):
    def __init__(self, **kw):
        kw.setdefault("font_size", sp(18))
        super().__init__(multiline=False, size_hint_y=None, height=dp(46), padding=[dp(10), dp(11)],
                         background_normal="", background_active="", background_color=rgba(SOFT),
                         foreground_color=rgba(INK2), cursor_color=rgba(PICK), write_tab=False, **kw)


# ---------------------------------------------------------------- 앱
class StampApp(App):
    title = APP_NAME

    # ------------------------------------------------------------ 설정
    def settings_path(self) -> Path:
        return Path(self.user_data_dir) / "settings.json"

    def load_settings(self) -> dict:
        st = json.loads(json.dumps(DEFAULTS))
        try:
            saved = json.loads(self.settings_path().read_text(encoding="utf-8"))
            for k, v in saved.items():
                if k in st and type(v) is type(st[k]) or (k in st and isinstance(st[k], float) and isinstance(v, int)):
                    st[k] = v
        except Exception:
            pass
        if st["kind"] not in S.KINDS:
            st["kind"] = S.KIND_NAME
        while len(st["plate_lines"]) < 8:
            st["plate_lines"].append(["", 3.2, S.ALIGN_LEFT])
        return st

    def save_settings(self, *_a) -> None:
        try:
            self.settings_path().write_text(json.dumps(self.st, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def spec(self) -> S.StampSpec:
        s = self.st
        b = clamp(s["border"], 0, 2, 0.0)
        n = int(clamp(s["plate_n"], 1, 8, 5))
        return S.StampSpec(
            kind=s["kind"], name=s["name"], ring_text=s["ring"], center_text=s["center"].replace("/", "\n"),
            style=s["style"], font_path="", size_mm=clamp(s["size"], 6, 60, 12.0), oval=bool(s["oval"]),
            fill_border=bool(s["fill"]), layout=s["layout"], border_mm=round(b, 2) if b >= 0.2 else 0.0,
            double_ring=bool(s["double"]), inner_ring=bool(s["inner"]), color=s["color"], worn=bool(s["worn"]),
            seed=int(s["seed"]), mark=s["mark"], mark_n=int(clamp(s["mark_n"], 1, 9, 1)), add_in=bool(s["add_in"]),
            order=s["order"],
            plate_lines=[(str(t), clamp(sz, 1.5, 15, 3.2), al) for t, sz, al in s["plate_lines"][:n]],
            plate_w=clamp(s["plate_w"], 10, 200, 65.0), plate_h=clamp(s["plate_h"], 5, 150, 30.0),
            plate_border=bool(s["plate_border"]), reuse_w=clamp(s["reuse_w"], *S.REUSE_W_MM, 60.0),
            angle=clamp(s["angle"], -90, 90, 0.0))

    # ------------------------------------------------------------ 화면
    def build(self):
        LabelBase.register(DEFAULT_FONT, str(S.builtin_font_path(S.JEONSEO)))
        Window.clearcolor = rgba(BG)
        Window.softinput_mode = "below_target"
        self.st = self.load_settings()
        self._sync: dict[str, list] = {}
        self._gen = 0
        self._busy = False
        self._ev_preview = self._ev_save = None

        root = BoxLayout(orientation="vertical")
        # 제목 줄 (PC판과 같은 파랑)
        bar = BoxLayout(size_hint_y=None, height=dp(50), padding=[dp(16), 0])
        with bar.canvas.before:
            Color(*rgba(PICK))
            r = Rectangle()
        bar.bind(pos=lambda w, v: setattr(r, "pos", v), size=lambda w, v: setattr(r, "size", v))
        bar.add_widget(Label(text=f"[b]{APP_NAME}[/b]  [size={int(sp(12))}]도장 만들기 · {__version__}[/size]",
                             markup=True, color=rgba("#ffffff"), font_size=sp(19), halign="left", valign="middle",
                             size_hint_x=1, text_size=(None, None)))
        bar.children[0].bind(size=lambda w, v: setattr(w, "text_size", v))
        root.add_widget(bar)

        # 미리보기
        pv = BoxLayout(orientation="vertical", size_hint_y=0.34, padding=[dp(12), dp(10), dp(12), dp(4)])
        with pv.canvas.before:
            Color(*rgba(PAPER))
            pr = Rectangle()
        pv.bind(pos=lambda w, v: setattr(pr, "pos", v), size=lambda w, v: setattr(pr, "size", v))
        self.preview = KImage(fit_mode="contain")
        self.preview.bind(size=lambda *_a: self.refresh(0.05))
        pv.add_widget(self.preview)
        self.size_label = text_label("", color=SUB, font_size=sp(13), halign="center")
        pv.add_widget(self.size_label)
        root.add_widget(pv)

        # 고르는 칸들
        sv = ScrollView(do_scroll_x=False, bar_width=dp(4), scroll_type=["bars", "content"])
        self.panel = BoxLayout(orientation="vertical", size_hint_y=None, padding=[dp(10), dp(10)], spacing=dp(10))
        self.panel.bind(minimum_height=self.panel.setter("height"))
        sv.add_widget(self.panel)
        root.add_widget(sv)

        kc = Card("도장 종류")
        g = grid(3, 46)
        self._kind_chips = {}
        for k in S.KINDS:
            c = Chip(text=KIND_LABELS[k], group="kind", allow_no_selection=False,
                     state="down" if k == self.st["kind"] else "normal")
            c.bind(on_release=lambda w, k=k: self.set_kind(k))
            self._kind_chips[k] = c
            g.add_widget(c)
        kc.add_widget(g)
        self.panel.add_widget(kc)
        self.text_card = Card("도장 글자")
        self.panel.add_widget(self.text_card)
        self.opt_card = Card("모양과 글씨")
        self.panel.add_widget(self.opt_card)
        self.panel.add_widget(self._build_save_card())

        # 맨 아래: 알림 줄과 단추
        self.status = Label(text="", color=rgba(SUB), font_size=sp(12), halign="center", valign="middle",
                            shorten=True, shorten_from="left", max_lines=1)
        self.status.bind(size=lambda w, v: setattr(w, "text_size", v))
        st_box = BoxLayout(size_hint_y=None, height=dp(30), padding=[dp(10), 0])
        st_box.add_widget(self.status)
        root.add_widget(st_box)
        btns = BoxLayout(size_hint_y=None, height=dp(58), spacing=dp(8), padding=[dp(10), dp(4), dp(10), dp(8)])
        btns.add_widget(flat_button("PNG 저장", lambda: self.save("png"), primary=True))
        btns.add_widget(flat_button("PDF 저장", lambda: self.save("pdf")))
        btns.add_widget(flat_button("보내기", lambda: self.save("png", share=True)))
        root.add_widget(btns)

        self._kind_changed(first=True)
        self.root_box = root
        if SELFTEST:
            Clock.schedule_once(lambda dt: threading.Thread(target=self._selftest, daemon=True).start(), 0.8)
        return root

    # ------------------------------------------------------------ 값 바꾸기
    def put(self, key, value, rebuild_opts=False, rebuild_text=False):
        self.st[key] = value
        for f in self._sync.get(key, ()):
            f(value)
        if rebuild_opts:
            self._build_opts()
        if rebuild_text:
            self._build_text()
        self.refresh()
        if self._ev_save:
            self._ev_save.cancel()
        self._ev_save = Clock.schedule_once(self.save_settings, 1.5)

    def on_sync(self, key, f):
        self._sync.setdefault(key, []).append(f)

    def set_kind(self, k):
        if k == self.st["kind"]:
            return
        if (k == S.KIND_REUSE) != (self.st["kind"] == S.KIND_REUSE):
            # 이면지 재활용은 읽기 쉬워야 하므로 글씨체를 다른 도장과 따로 기억한다
            self.st["style"], self.st["other_style"] = self.st["other_style"], self.st["style"]
        self.st["kind"] = k
        cur = clamp(self.st["size"], 6, 60, 12.0)
        if k == S.KIND_OFFICE and cur < 16:
            self.st["size"] = 21.0
        elif k == S.KIND_ROUND and not (12 <= cur <= 21):
            self.st["size"] = 15.0
        elif k == S.KIND_NAME and cur > 20:
            self.st["size"] = 12.0
        self._kind_changed()

    def _kind_changed(self, first=False):
        for k, c in self._kind_chips.items():
            c.state = "down" if k == self.st["kind"] else "normal"
        self._build_text()
        self._build_opts()
        self.refresh(0.05)
        if not first:
            self.save_settings()

    # ------------------------------------------------------------ 칸 만들기
    def _choices(self, parent, key, values, labels=None, cols=4, row_h=42, conv=None, after=None, title=None):
        """눌러서 고르는 단추 묶음. 값이 바뀌면 put(key)."""
        if title:
            parent.add_widget(text_label(title, color=SUB, font_size=sp(12)))
        g = grid(cols, row_h)
        group = f"g{id(g)}"
        chips = []
        cur = self.st[key]
        for i, v in enumerate(values):
            val = conv(v) if conv else v
            c = Chip(text=str(labels[i] if labels else v), group=group, allow_no_selection=False,
                     state="down" if val == cur else "normal")
            c.value = val
            c.bind(on_release=lambda w: (self.put(w.key, w.value), after and after(w.value)))
            c.key = key
            chips.append(c)
            g.add_widget(c)

        def sync(v):
            for c in chips:
                c.state = "down" if c.value == v else "normal"
        self.on_sync(key, sync)
        parent.add_widget(g)
        return g

    def _switch(self, parent, key, label):
        """켜고 끄는 단추 (체크 칸 대신)."""
        c = Chip(text=label, state="down" if self.st[key] else "normal")
        c.bind(on_release=lambda w: self.put(key, w.state == "down"))
        self.on_sync(key, lambda v: setattr(c, "state", "down" if v else "normal"))
        parent.add_widget(c)
        return c

    def _slider(self, parent, key, label, lo, hi, unit, step=1.0):
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        row.add_widget(Label(text=label, color=rgba(INK2), font_size=sp(14), size_hint_x=None, width=dp(44)))
        sl = Slider(min=lo, max=hi, step=step, value=clamp(self.st[key], lo, hi, lo),
                    value_track=True, value_track_color=rgba(PICK), cursor_size=(dp(26), dp(26)))
        val = Label(text=f"{sl.value:g}{unit}", color=rgba(INK2), font_size=sp(14), size_hint_x=None, width=dp(64))
        busy = {"v": False}

        def moved(_w, v):
            val.text = f"{v:g}{unit}"
            if not busy["v"]:
                busy["v"] = True
                self.put(key, float(v))
                busy["v"] = False

        def sync(v):
            if not busy["v"]:
                busy["v"] = True
                sl.value = clamp(v, lo, hi, lo)
                val.text = f"{sl.value:g}{unit}"
                busy["v"] = False
        sl.bind(value=moved)
        self.on_sync(key, sync)
        row.add_widget(sl)
        row.add_widget(val)
        parent.add_widget(row)
        return sl

    def _field(self, parent, key, hint="", label=None):
        if label:
            parent.add_widget(text_label(label, color=SUB, font_size=sp(12)))
        f = Field(text=str(self.st[key]), hint_text=hint)
        f.bind(text=lambda w, v: self.put(key, v))
        parent.add_widget(f)
        return f

    def _reset_sync(self, keys):
        for k in keys:
            self._sync.pop(k, None)

    def _build_text(self):
        card = self.text_card
        for w in list(card.children):
            if w is not card.title:
                card.remove_widget(w)
        self._reset_sync(("name", "ring", "center", "reuse_w", "angle", "plate_n"))
        k = self.st["kind"]
        card.title.text = "크기와 각도" if k == S.KIND_REUSE else "도장 글자"
        if k in (S.KIND_NAME, S.KIND_ROUND):
            self._field(card, "name", "이름 (예: 홍길동)")
        elif k == S.KIND_OFFICE:
            self._field(card, "ring", "바깥 고리 글자", label="바깥 글자 (상호)")
            self._field(card, "center", "가운데 글자", label="가운데 글자")
            card.add_widget(text_label("가운데 글자에 / 를 넣으면 줄을 나눕니다 (예: 대표/이사인)", color=SUB,
                                       font_size=sp(12)))
        elif k == S.KIND_COPY:
            card.add_widget(text_label("글자는 '원본대조필'로 정해져 있습니다. 아래에서 글씨체와 색만 고르세요."))
        elif k == S.KIND_REUSE:
            self._slider(card, "reuse_w", "크기", *S.REUSE_W_MM, " mm")
            self._slider(card, "angle", "각도", -90, 90, "도")
        elif k == S.KIND_PLATE:
            self._choices(card, "plate_n", range(1, 9), cols=8, row_h=38, title="줄 수",
                          after=lambda v: self._build_text())
            card.add_widget(text_label("줄마다 글자 · 크기(mm) · 정렬", color=SUB, font_size=sp(12)))
            for i in range(int(clamp(self.st["plate_n"], 1, 8, 5))):
                card.add_widget(self._plate_row(i))

    def _plate_row(self, i):
        line = self.st["plate_lines"][i]
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(6))
        t = Field(text=str(line[0]), font_size=sp(15))
        z = Field(text=f"{float(line[1]):g}", input_filter="float", font_size=sp(15), size_hint_x=None, width=dp(58))
        a = flat_button(line[2], lambda: None, font_size=sp(13), size_hint_x=None, width=dp(66))

        def put_line():
            self.put("plate_lines", self.st["plate_lines"])

        def on_text(_w, v):
            self.st["plate_lines"][i][0] = v
            put_line()

        def on_size(_w, v):
            self.st["plate_lines"][i][1] = clamp(v, 1.5, 15, 3.2)
            put_line()

        def on_align(*_a):
            al = S.ALIGNS[(S.ALIGNS.index(line[2]) + 1) % len(S.ALIGNS)] if line[2] in S.ALIGNS else S.ALIGN_LEFT
            self.st["plate_lines"][i][2] = al
            a.text = al
            put_line()
        t.bind(text=on_text)
        z.bind(text=on_size)
        a.bind(on_release=on_align)
        for w in (t, z, a):
            row.add_widget(w)
        return row

    def _build_opts(self):
        card = self.opt_card
        for w in list(card.children):
            if w is not card.title:
                card.remove_widget(w)
        keep = ("kind", "png_dpi", "a4")
        for k in list(self._sync):
            if k not in keep and k not in ("name", "ring", "center", "reuse_w", "angle", "plate_n"):
                self._sync.pop(k)
        k = self.st["kind"]
        for row in ROWS_BY_KIND[k]:
            getattr(self, f"_opt_{row}")(card, k)

    def _opt_style(self, card, k):
        self._choices(card, "style", S.STYLES, cols=4, title="글씨체")

    def _opt_size(self, card, k):
        if k == S.KIND_COPY:
            card.add_widget(text_label("크기: 가로 51 × 세로 11 mm (정해진 크기)", color=SUB, font_size=sp(12)))
        elif k == S.KIND_PLATE:
            card.add_widget(text_label("크기 (가로×세로 mm)", color=SUB, font_size=sp(12)))
            g = grid(3, 40)
            cur = f"{clamp(self.st['plate_w'], 10, 200, 65):g}×{clamp(self.st['plate_h'], 5, 150, 30):g}"
            for v in PLATE_SIZES:
                c = Chip(text=v, group="plate_size", allow_no_selection=True, state="down" if v == cur else "normal")
                c.bind(on_release=lambda w: self._set_plate_size(w.text))
                g.add_widget(c)
            card.add_widget(g)
            row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(6))
            for key, lo, hi in (("plate_w", 10, 200), ("plate_h", 5, 150)):
                f = Field(text=f"{clamp(self.st[key], lo, hi, lo):g}", input_filter="float", font_size=sp(16))
                f.bind(text=lambda w, v, key=key, lo=lo, hi=hi: self.put(key, clamp(v, lo, hi, self.st[key])))
                self.on_sync(key, lambda v, f=f: setattr(f, "text", f"{v:g}") if f.text != f"{v:g}" else None)
                row.add_widget(f)
                if key == "plate_w":
                    row.add_widget(Label(text="×", color=rgba(INK2), size_hint_x=None, width=dp(20)))
            row.add_widget(Label(text="mm", color=rgba(SUB), size_hint_x=None, width=dp(36)))
            card.add_widget(row)
            self._switch(card, "plate_border", "사각 테두리 넣기").size_hint_y = None
        elif k == S.KIND_REUSE:
            self._choices(card, "reuse_w", REUSE_SIZES, cols=6, conv=float, labels=[f"{s}" for s in REUSE_SIZES],
                          title="많이 쓰는 크기 (가로 mm)")
        else:
            sizes = OFFICE_SIZES if k == S.KIND_OFFICE else ROUND_SIZES if k == S.KIND_ROUND else NAME_SIZES
            card.add_widget(text_label("크기 (지름 mm" + (", 세로는 1.5배)" if k == S.KIND_NAME else ")"),
                                       color=SUB, font_size=sp(12)))
            self._slider(card, "size", "", 6, 60, " mm", step=0.5)
            self._choices(card, "size", sizes, cols=len(sizes), labels=[f"{s:g}" for s in sizes])

    def _set_plate_size(self, text):
        w, h = (float(x) for x in text.split("×"))
        self.put("plate_w", w)
        self.put("plate_h", h)

    def _opt_angle(self, card, k):
        self._choices(card, "angle", REUSE_ANGLES, cols=4, conv=float, labels=[f"{a}도" for a in REUSE_ANGLES],
                      title="각도 (+ 는 오른쪽 위로)")

    def _opt_shape(self, card, k):
        card.add_widget(text_label("모양", color=SUB, font_size=sp(12)))
        g = grid(2, 42)
        if k == S.KIND_OFFICE:
            self._switch(g, "double", "바깥 테두리 두 줄")
            self._switch(g, "inner", "가운데 구분 원")
        elif k == S.KIND_PLATE:
            return
        else:
            self._switch(g, "oval", "타원형 (세로로 길게)")
            self._switch(g, "fill", "테두리에 꽉 채우기")
        card.add_widget(g)

    def _opt_layout(self, card, k):
        self._choices(card, "layout", S.LAYOUTS, cols=2, title="글자 배치")

    def _opt_order(self, card, k):
        self._choices(card, "order", S.ORDERS, cols=1, title="읽는 순서")

    def _opt_add_in(self, card, k):
        self._choices(card, "add_in", (True, False), labels=("끝에 '인' 붙이기", "이름만"), cols=2, title="'인' 글자")

    def _opt_mark(self, card, k):
        self._choices(card, "mark", S.MARKS, cols=4, title="맨 위 표시 (상호 앞)")
        self._choices(card, "mark_n", range(1, 10), cols=9, row_h=38, title="개수 · 숫자")

    def _opt_border(self, card, k):
        vals = [0.0] + [float(b) for b in BORDERS[1:]]
        cur = clamp(self.st["border"], 0, 2, 0.0)
        if cur < 0.2:
            self.st["border"] = 0.0
        self._choices(card, "border", vals, labels=BORDERS, cols=4, title="테두리 굵기 (mm)")

    def _opt_color(self, card, k):
        card.add_widget(text_label("색", color=SUB, font_size=sp(12)))
        g = grid(4, 46)
        chips = []
        for nm, c in S.COLORS.items():
            b = ToggleButton(text=nm, group="color", allow_no_selection=False, background_normal="",
                             background_down="", background_color=rgba(c), color=rgba("#ffffff"), font_size=sp(13),
                             bold=True, state="down" if self.st["color"] == c else "normal")
            b.value = c
            b.bind(on_release=lambda w: self.put("color", w.value))
            chips.append(b)
            g.add_widget(b)

        def sync(v):
            for b in chips:
                b.state = "down" if b.value == v else "normal"
                b.text = ("✓ " if b.value == v else "") + next(n for n, c in S.COLORS.items() if c == b.value)
        self.on_sync("color", sync)
        sync(self.st["color"])
        card.add_widget(g)

    def _opt_worn(self, card, k):
        row = grid(3, 42)
        self._choices_into(row, "worn", (False, True), ("깨끗한 선", "찍은 느낌"))
        row.add_widget(flat_button("다시 찍기", self._reseed, font_size=sp(14)))
        card.add_widget(text_label("인주 느낌", color=SUB, font_size=sp(12)))
        card.add_widget(row)

    def _choices_into(self, g, key, values, labels):
        group = f"g{id(g)}{key}"
        chips = []
        for v, lb in zip(values, labels):
            c = Chip(text=lb, group=group, allow_no_selection=False, state="down" if self.st[key] == v else "normal")
            c.value = v
            c.bind(on_release=lambda w: self.put(key, w.value))
            chips.append(c)
            g.add_widget(c)
        self.on_sync(key, lambda v: [setattr(c, "state", "down" if c.value == v else "normal") for c in chips])

    def _reseed(self):
        self.st["seed"] = int(self.st["seed"]) + 1
        self.put("worn", True)

    def _build_save_card(self):
        card = Card("저장 설정")
        self._choices(card, "png_dpi", (300, 600, 1200), labels=("300 DPI", "600 DPI", "1200 DPI"), cols=3,
                      title="PNG 해상도 (높을수록 선명, 파일이 큼) · 투명 배경")
        self._choices(card, "a4", (False, True), labels=("도장 크기 그대로", "A4 가운데 실제 크기"), cols=2,
                      title="PDF 모양")
        card.add_widget(text_label("PNG는 사진 › B급stamp, PDF는 다운로드 › B급stamp 폴더에 저장됩니다.",
                                   color=SUB, font_size=sp(12)))
        return card

    # ------------------------------------------------------------ 미리보기
    def refresh(self, delay=0.15):
        if self._ev_preview:
            self._ev_preview.cancel()
        self._ev_preview = Clock.schedule_once(lambda dt: self._start_preview(), delay)

    def _start_preview(self):
        self._gen += 1
        gen, spec = self._gen, self.spec()
        self.size_label.text = f"{size_text(spec)} · {spec.style}"
        tw, th = max(60, self.preview.width * 0.92), max(60, self.preview.height * 0.92)
        threading.Thread(target=self._render_preview, args=(gen, spec, tw, th), daemon=True).start()

    def _render_preview(self, gen, spec, tw, th):
        try:
            w, h = stamp_dims(spec)
            ppm = max(3.0, min(60.0, tw / (w + 1.2), th / (h + 1.2)))
            # 작은 화면 그림은 글자가 뭉개지므로 크게 그려서 줄인다 (긴 변 1600 픽셀까지)
            big = max(ppm, min(24.0, 1600 / max(w, h, 1)))
            im = S.render(spec, big)
            if big > ppm:
                im = im.resize((max(1, round(im.width * ppm / big)), max(1, round(im.height * ppm / big))),
                               Image.LANCZOS)
        except Exception:
            traceback.print_exc()
            return
        if gen == self._gen:
            self._show_preview(gen, im.transpose(Image.FLIP_TOP_BOTTOM))

    @mainthread
    def _show_preview(self, gen, im):
        if gen != self._gen:
            return
        tex = Texture.create(size=im.size, colorfmt="rgba")
        tex.blit_buffer(im.tobytes(), colorfmt="rgba", bufferfmt="ubyte")
        self.preview.texture = tex
        self.preview_ready = True

    # ------------------------------------------------------------ 저장·보내기
    def save(self, what: str, share: bool = False):
        if self._busy:
            return
        self._busy = True
        self.say("만드는 중…")
        spec = self.spec()
        threading.Thread(target=self._save_worker, args=(what, share, spec), daemon=True).start()

    def _save_worker(self, what, share, spec):
        try:
            label = file_label(spec)
            tmp = androidio.cache_dir(self)
            for old in tmp.glob("*"):
                try:
                    old.unlink()
                except Exception:
                    pass
            if what == "png":
                dpi = safe_dpi(spec, int(self.st["png_dpi"]))
                src = S.save_png(spec, tmp / "stamp.png", dpi=dpi)
                where, uri = androidio.save_file(src, f"{label}.png", "image/png")
            else:
                dpi = safe_dpi(spec, 1200)
                src = S.save_pdf(spec, tmp / "stamp.pdf", dpi=dpi, a4=bool(self.st["a4"]))
                where, uri = androidio.save_file(src, f"{label}.pdf", "application/pdf")
            note = f" ({dpi} DPI)" if what == "png" and dpi < int(self.st["png_dpi"]) else ""
            self._done(f"저장했습니다{note}: {where}", uri if share else None, "image/png")
            self.last_saved = where
        except Exception as e:
            traceback.print_exc()
            self._done(f"저장하지 못했습니다: {e}", None, "")

    @mainthread
    def _done(self, msg, share_uri, mime):
        self._busy = False
        self.say(msg)
        if share_uri is not None:
            try:
                androidio.share(share_uri, mime)
            except Exception as e:
                self.say(f"보내기 창을 열지 못했습니다: {e}")

    def say(self, msg):
        self.status.text = msg

    def on_pause(self):
        self.save_settings()
        return True

    def on_stop(self):
        self.save_settings()

    # ------------------------------------------------------------ 자체 점검 (PC에서)
    def _selftest(self):
        import time
        out = Path(SELFTEST)
        shots = Path(os.environ.get("BSTAMP_SHOTS", out.parent))
        lines, ok = [], True
        try:
            for k in S.KINDS:
                Clock.schedule_once(lambda dt, k=k: (self.set_kind(k), self.say("")), 0)
                time.sleep(1.5)
                self._wait_preview()
                self._shot(shots / f"kind_{S.KINDS.index(k)}.png")
                for what in ("png", "pdf"):
                    Clock.schedule_once(lambda dt, w=what: self.save(w), 0)
                    time.sleep(0.3)
                    t0 = time.time()
                    while self._busy and time.time() - t0 < 60:
                        time.sleep(0.2)
                    msg = self.status.text
                    good = msg.startswith("저장했습니다")
                    ok &= good
                    lines.append(f"{k} {what} {'ok' if good else 'FAIL'} {msg}")
            lines.append(f"preview={getattr(self, 'preview_ready', False)}")
        except Exception:
            ok = False
            lines.append(traceback.format_exc())
        lines.append("RESULT " + ("OK" if ok else "FAIL"))
        out.write_text("\n".join(lines), encoding="utf-8")
        os._exit(0)  # 시험이 끝나면 바로 닫는다 (윈도우 펜 입력 정리 오류를 피함)

    def _wait_preview(self):
        import time
        g = self._gen
        t0 = time.time()
        while time.time() - t0 < 10:
            tex = self.preview.texture
            if tex is not None and g == self._gen:
                time.sleep(0.3)
                return
            time.sleep(0.1)

    def _shot(self, path: Path):
        done = threading.Event()

        def grab(dt):
            try:
                self.root_box.export_to_png(str(path))
            finally:
                done.set()
        Clock.schedule_once(grab, 0)
        done.wait(10)


if __name__ == "__main__":
    StampApp().run()
