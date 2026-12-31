"""둥근 입체 단추 아이콘 (assets/icons 의 스프라이트를 잘라 쓴다). B급PDF·B급stamp·B급뷰가 똑같은 파일을 쓴다."""
from __future__ import annotations

import json
import os
import sys
import tkinter as tk

from PIL import Image, ImageTk

import lineicon

INK = "#111111"  # 맨 윗줄 아이콘과 글씨 색
LINE_COLORS = {"active": "#F26A1B", "disabled": "#BFC3C9"}  # 얇은 선 아이콘: 누를 때, 못 쓸 때


def _asset_dir() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", "icons")


class IconSet:
    def __init__(self, root: tk.Misc, style: str | None = None):
        """style="solid": B급PDF 1.9의 꽉 찬 그림 아이콘 (solid_*.png). 없으면 예전 그림 (B급stamp·B급뷰)."""
        d = _asset_dir()
        self.solid = style == "solid" and os.path.exists(os.path.join(d, "solid.json"))
        pre = "solid_" if self.solid else ""
        with open(os.path.join(d, "solid.json" if self.solid else "index.json"), encoding="utf-8") as f:
            self.idx = json.load(f)
        try:
            want = root.winfo_fpixels("1i") / 96.0
        except Exception:
            want = 1.0
        self.scale = min(self.idx["scales"], key=lambda s: abs(s - want))
        self.flat = Image.open(os.path.join(d, f"{pre}flat@{self.scale}.png")).convert("RGBA")
        # B급stamp 는 small·square 만 쓴다 (설치 파일 크기를 줄이려고 round 시트는 넣지 않음)
        self.sheets = {k: Image.open(os.path.join(d, f"{pre}{k}@{self.scale}.png")).convert("RGBA")
                       for k in ("round", "small", "square") if os.path.exists(os.path.join(d, f"{pre}{k}@{self.scale}.png"))}
        if self.solid:
            self.sheets.setdefault("round", self.sheets["small"])
        self.cells = {"round": round(self.idx["cell"] * self.scale), "small": round(self.idx["small_cell"] * self.scale),
                      "square": round(self.idx["square_cell"] * self.scale)}
        mp = os.path.join(d, f"{pre}small_mask@{self.scale}.png")
        self.mask = Image.open(mp).convert("RGBA") if os.path.exists(mp) else None
        # 1.9.6 빛·그림자 입체 (반사광·그림자 시트). 없으면 예전처럼 한 색으로 칠한다.
        self.gloss = {}
        for k in ("spec", "shadow"):
            gp = os.path.join(d, f"{pre}small_{k}@{self.scale}.png")
            if self.solid and os.path.exists(gp):
                self.gloss[k] = Image.open(gp).convert("RGBA")
        if len(self.gloss) < 2:
            self.gloss = {}
        self.names = self.idx["names"]
        self._cache: dict[tuple, ImageTk.PhotoImage] = {}
        self.cell = round(self.idx["cell"] * self.scale)
        self.fcell = round(self.idx["flat_cell"] * self.scale)

    def get(self, name: str, variant: str, kind: str = "round") -> ImageTk.PhotoImage:
        """kind: round(둥근), small(작은 둥근), square(모서리 둥근 사각)"""
        line = kind == "square" and lineicon.has(name)  # 맨 윗줄은 얇은 선 아이콘 (B급PDF 1.9.2에서 되돌림)
        if self.solid and not line and variant.startswith("black"):  # 꽉 찬 그림은 처음부터 진한 색
            variant = "gray" + variant[5:]
        key = (kind, name, variant)
        if key not in self._cache:
            if line:
                im = self._line(name, variant)
            elif self.solid and name in self.names:
                im = self._crop(self.sheets[kind], kind, name, variant)
            elif kind == "square" and lineicon.has(name):
                im = self._line(name, variant)
            elif name not in self.names and lineicon.has(name):
                im = self._line_round(name, variant, kind)
            elif variant.startswith("black"):
                im = self._black(name, variant)
            else:
                im = self._crop(self.sheets[kind], kind, name, variant)
            self._cache[key] = ImageTk.PhotoImage(im)
        return self._cache[key]

    def _line(self, name: str, variant: str) -> Image.Image:
        """맨 윗줄용 얇은 선 아이콘. 마우스를 올리거나 누르면 옅은 바탕을 깐다."""
        n = self.cells["square"]
        im = Image.new("RGBA", (n, n), LINE_COLORS.get(variant, INK))
        im.putalpha(lineicon.mask(name, n, self.scale))
        if variant == "active" or variant.endswith("_hover"):
            im = Image.alpha_composite(self._crop(self.sheets["square"], "square", "blank", "gray_hover"), im)
        return im

    def _line_round(self, name: str, variant: str, kind: str) -> Image.Image:
        """그림 파일에 없는 아이콘: 빈 둥근 단추 위에 선 아이콘을 작게 얹는다."""
        n = self.cells[kind]
        on = variant.startswith("orange") or variant == "active"
        im = Image.new("RGBA", (n, n), "#F5762A" if on else "#8E9198")
        a = lineicon.mask(name, n, self.scale * (0.8 if kind == "small" else 1))
        im.putalpha(a.point(lambda p: p // 2) if variant == "disabled" else a)
        return Image.alpha_composite(self._crop(self.sheets[kind], kind, "blank", variant), im)

    def _black(self, name: str, variant: str) -> Image.Image:
        """맨 윗줄용 검정 아이콘: 회색 그림의 선만 검정으로 바꾼다. 가장자리도 조금 진하게 해 또렷하게 보인다."""
        sheet = self.sheets["square"]
        im = Image.new("RGBA", (self.cells["square"],) * 2, INK)
        im.putalpha(self._crop(sheet, "square", name, "gray").getchannel("A").point(lambda v: min(255, v * 14 // 10)))
        if variant == "black_hover":
            im = Image.alpha_composite(self._crop(sheet, "square", "blank", "gray_hover"), im)
        return im

    def _crop(self, sheet, kind, name, variant):
        r = self.names.index(name)
        c = self.idx["variants"].index(variant)
        n = self.cells[kind]
        return sheet.crop((c * n, r * n, (c + 1) * n, (r + 1) * n))

    def get_colored(self, name: str, variant: str, color: str, kind: str = "small",
                    zoom: float = 1.0) -> ImageTk.PhotoImage:
        """아이콘 선을 color 로 칠한 작은 둥근 단추 (편집 도구의 현재 색 표시). zoom: 크게 (강조 단추)."""
        if self.mask is None or kind != "small" or "blank" not in self.names:
            return self.get(name, variant, kind)
        key = (kind, name, variant, color, zoom)
        if key not in self._cache:
            base = self._crop(self.sheets[kind], kind, "blank", variant)
            a = self._crop(self.mask, kind, name, variant).getchannel("A")
            rgb = tuple(int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
            if self.solid:  # 가장자리 흐림을 줄여 또렷하게 (반투명 가장자리를 1픽셀 안쪽으로 모은다)
                a = a.point(lambda v: max(0, min(255, (v - 128) * 17 // 10 + 128)) if v else 0)
            if variant == "disabled":
                a = a.point(lambda v: v * 45 // 100)
            if self.gloss:
                im = self._glossy(base, a, rgb, name, variant)
            else:
                lay = Image.new("RGBA", base.size, rgb + (0,))
                lay.putalpha(a)
                # 아주 밝은 색(노랑 형광펜 등)은 밝은 단추 위에서 잘 보이도록 옅은 테두리
                if sum(rgb) > 600:
                    from PIL import ImageFilter
                    edge = a.filter(ImageFilter.MaxFilter(3)).point(lambda v: v * 35 // 100)
                    shadow = Image.new("RGBA", base.size, (90, 90, 90, 0))
                    shadow.putalpha(edge)
                    base = Image.alpha_composite(base, shadow)
                im = Image.alpha_composite(base, lay)
            if zoom != 1.0:
                im = im.resize((round(im.width * zoom), round(im.height * zoom)), Image.LANCZOS)
            self._cache[key] = ImageTk.PhotoImage(im)
        return self._cache[key]

    def _gradient(self, rgb: tuple, n: int) -> Image.Image:
        """위는 밝게, 아래는 어둡게 (왼쪽 위 → 오른쪽 아래로 비스듬히). 아이콘 칸 크기 n."""
        key = ("grad", rgb, n)
        g = self._cache.get(key)
        if g is None:
            ic = 21 * self.scale  # 아이콘 크기 (make_solid_icons.js SIZES.small)
            k = ic / 24
            x0 = (n - ic) / 2 + 4 * k
            y0 = (n - ic) / 2 + 1 * k
            dx, dy = 10 * k, 22 * k
            dd = dx * dx + dy * dy

            def sh(c, f):
                return max(0, min(255, round(c + (255 - c) * f if f > 0 else c * (1 + f))))
            g = Image.new("RGB", (n, n))
            px = []
            for y in range(n):
                for x in range(n):
                    t = min(1.0, max(0.0, ((x - x0) * dx + (y - y0) * dy) / dd))
                    f = 0.45 * (1 - t / 0.55) if t < 0.55 else -0.45 * (t - 0.55) / 0.45
                    px.append(tuple(sh(c, f) for c in rgb))
            g.putdata(px)
            self._cache[key] = g
        return g

    def _glossy(self, base, a, rgb, name, variant) -> Image.Image:
        """빛·그림자 입체 아이콘: 그림자 → 위아래 밝기가 다른 몸통 → 반사광."""
        if rgb == (17, 17, 17):  # 검정 그림은 짙은 남회색으로 (빛이 보이도록)
            rgb = (0x3a, 0x41, 0x50)
        dis = variant == "disabled"
        shadow = self._crop(self.gloss["shadow"], "small", name, variant)
        spec = self._crop(self.gloss["spec"], "small", name, variant).getchannel("A")
        if dis:
            shadow.putalpha(shadow.getchannel("A").point(lambda v: v * 4 // 10))
            spec = spec.point(lambda v: v * 4 // 10)
        im = Image.alpha_composite(base, shadow)
        body = self._gradient(rgb, base.width).convert("RGBA")
        body.putalpha(a)
        im = Image.alpha_composite(im, body)
        lit = Image.new("RGBA", base.size, (255, 255, 255, 0))
        lit.putalpha(spec.point(lambda v: v * 6 // 10))
        return Image.alpha_composite(im, lit)

    def flat_icon(self, name: str, color: str = "orange") -> ImageTk.PhotoImage:
        key = ("f", name, color)
        if key not in self._cache:
            r = self.names.index(name)
            c = self.idx["flat_variants"].index(color)
            n = self.fcell
            self._cache[key] = ImageTk.PhotoImage(self.flat.crop((c * n, r * n, (c + 1) * n, (r + 1) * n)))
        return self._cache[key]


class IconButton(tk.Label):
    """둥근 입체 단추. color: 'gray'(보조), 'orange'(주요), 'black'(맨 윗줄, square만). set_active(True)면 눌린 주황 모양."""

    def __init__(self, master, icons: IconSet, name: str, command=None, color: str = "gray",
                 bg: str | None = None, tooltip: str | None = None, kind: str = "round",
                 long_press=None, long_ms: int = 500, long_runs: bool = True):
        self._ib_icons, self._ib_name, self._ib_color = icons, name, color
        self._ib_kind = kind
        self._ib_long, self._ib_long_ms = long_press, long_ms
        self._ib_long_runs = long_runs  # 길게 누를 때 단추 기능도 실행할지
        self._ib_timer = None
        self._ib_fired = False
        self._ib_command = command
        self._ib_tint = None  # 선 색 (편집 도구의 현재 색)
        self._enabled, self._active, self._hover, self._down = True, False, False, False
        super().__init__(master, image=icons.get(name, color, kind), bd=0, highlightthickness=0,
                         cursor="hand2", **({"bg": bg} if bg else {}))
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False, down=False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self._ib_tip = None
        if tooltip:
            self.bind("<Enter>", lambda e: (self._set(hover=True), self._show_tip(tooltip)), add="")
            self.bind("<Leave>", lambda e: (self._set(hover=False, down=False), self._hide_tip()), add="")

    def _variant(self) -> str:
        if not self._enabled:
            return "disabled"
        if self._active or self._down:
            return "active"
        base = self._ib_color
        return f"{base}_hover" if self._hover else base

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, f"_{k}", v)  # _hover, _down, _active
        v = self._variant()
        if self._ib_tint:
            img = self._ib_icons.get_colored(self._ib_name, v, self._ib_tint, self._ib_kind,
                                             getattr(self, "_ib_zoom", 1.0))
        else:
            img = self._ib_icons.get(self._ib_name, v, self._ib_kind)
        super().configure(image=img)

    def set_tint(self, color: str | None, zoom: float | None = None):
        self._ib_tint = color
        if zoom:
            self._ib_zoom = zoom
        self._set()

    def _press(self, _e):
        self._set(down=True)
        self._ib_fired = False
        if self._ib_long and self._enabled:
            self._ib_timer = self.after(self._ib_long_ms, self._fire_long)

    def _fire_long(self):
        """길게 누름: 먼저 단추 기능(도구 선택)을 실행하고 설정 창을 연다."""
        self._ib_timer = None
        self._ib_fired = True
        self._set(down=False)
        if self._ib_command and self._ib_long_runs:
            self._ib_command()
        self._ib_long(self)

    def _release(self, e):
        if self._ib_timer:
            self.after_cancel(self._ib_timer)
            self._ib_timer = None
        if self._ib_fired:  # 길게 눌러 이미 처리함
            self._ib_fired = False
            return
        was_down = self._down
        self._set(down=False)
        inside = 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
        if was_down and inside and self._enabled and self._ib_command:
            self._ib_command()

    def set_active(self, on: bool):
        self._set(active=bool(on))

    def configure(self, cnf=None, **kw):  # state="disabled"/"normal" 지원
        if "state" in kw:
            self._enabled = kw.pop("state") != "disabled"
            self._set()
            self.configure_cursor()
        if cnf or kw:
            return super().configure(cnf, **kw)
        return None

    config = configure

    def configure_cursor(self):
        super().configure(cursor="hand2" if self._enabled else "arrow")

    def _show_tip(self, text):
        self._hide_tip()
        x, y = self.winfo_rootx() + self.winfo_width() // 2, self.winfo_rooty() + self.winfo_height() + 2
        t = tk.Toplevel(self)
        t.wm_overrideredirect(True)
        t.wm_geometry(f"+{x - 40}+{y}")
        tk.Label(t, text=text, bg="#ffffe6", relief="solid", bd=1, font=("Malgun Gothic", 9),
                 padx=4, pady=1).pack()
        self._ib_tip = t

    def _hide_tip(self):
        if self._ib_tip is not None:
            self._ib_tip.destroy()
            self._ib_tip = None
