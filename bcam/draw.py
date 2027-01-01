"""녹화하는 화면 위에 그리기, 화면 확대, 마우스 강조, 영역 고르기, 시작 전 숫자 세기.

그리기는 세 겹이다.
  받는 창: 거의 투명해서 안 보이지만 마우스를 받는다. 녹화에는 안 찍힌다.
  형광펜 창: 반투명. 글씨가 비쳐 보인다.
  펜 창: 바탕색(KEY)만 투명. 펜·화살표·네모·번호·글자와 확대한 그림.
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageGrab, ImageTk

import winapi

KEY = "#010203"  # 이 색은 투명하게 보인다
TOOLS = ("pen", "marker", "arrow", "box", "number", "text")
MAX_ZOOM = 6.0


def grab(rect: tuple) -> Image.Image:
    """화면 그대로 (그린 것까지)."""
    x, y, w, h = rect
    kw = {"all_screens": True, "include_layered_windows": True} if sys.platform == "win32" else {}
    return ImageGrab.grab((x, y, x + w, y + h), **kw)


def _sheet(root, rect, alpha=None, key=False, bg=KEY) -> tk.Toplevel:
    t = tk.Toplevel(root)
    t.withdraw()
    t.overrideredirect(True)
    t.configure(bg=bg)
    t.geometry(f"{rect[2]}x{rect[3]}+{rect[0]}+{rect[1]}")
    t.attributes("-topmost", True)
    if alpha is not None:
        t.attributes("-alpha", alpha)
    if key and sys.platform == "win32":
        t.attributes("-transparentcolor", KEY)
    return t


class Pen:
    """그리기 판. rect는 녹화하는 자리."""

    def __init__(self, root, rect, k: float = 1.0, on_done=None):
        self.root, self.rect, self.k = root, rect, k
        self.tool, self.color, self.width = "pen", "#e3261b", 5
        self.on = False
        self.done: list[list[tuple]] = []      # 되돌리기용: 한 번에 그린 것들 [(판, 번호)]
        self.now: list[tuple] = []
        self.count, self.zoom, self.still = 0, 1.0, None
        self.focus = (rect[2] / 2, rect[3] / 2)
        self.entry = None
        self.on_done = on_done or (lambda: None)
        self.tk_low = _sheet(root, rect, 0.42, True)
        self.tk_top = _sheet(root, rect, None, True)
        self.tk_in = _sheet(root, rect, 0.01, bg="#808080")
        mk = lambda t, bg: tk.Canvas(t, bg=bg, highlightthickness=0, bd=0, cursor="pencil")  # noqa: E731
        self.low, self.top, self.pad = mk(self.tk_low, KEY), mk(self.tk_top, KEY), mk(self.tk_in, "#808080")
        for c in (self.low, self.top, self.pad):  # 이미 그린 것 위에서 눌러도 똑같이
            c.pack(fill="both", expand=True)
            c.bind("<ButtonPress-1>", self._press)
            c.bind("<B1-Motion>", self._move)
            c.bind("<ButtonRelease-1>", self._release)
            c.bind("<ButtonPress-3>", lambda e: self.undo())
            c.bind("<MouseWheel>", self._wheel)
            c.bind("<Button-4>", self._wheel)
            c.bind("<Button-5>", self._wheel)
        for t in (self.tk_low, self.tk_top, self.tk_in):
            t.bind("<Escape>", lambda e: self.on_done())
            t.bind("<Control-z>", lambda e: self.undo())

    # ---- 켜고 끄기
    def show(self):
        """그리기 시작. 그린 것이 남아 있으면 그대로 둔다."""
        self.on = True
        for t in (self.tk_in, self.tk_low, self.tk_top):
            t.deiconify()
            t.lift()
        winapi.hide_from_video(self.tk_in)
        self.tk_in.focus_force()

    def hide(self, clear=True):
        self._text_end(True)
        self.on = False
        self.tk_in.withdraw()
        if clear:
            self.clear()
            for t in (self.tk_low, self.tk_top):
                t.withdraw()

    def close(self):
        for t in (self.tk_in, self.tk_low, self.tk_top):
            t.destroy()

    def clear(self):
        self.low.delete("all")
        self.top.delete("all")
        self.done, self.now, self.count, self.zoom, self.still = [], [], 0, 1.0, None

    def undo(self):
        self._text_end(False)
        if self.done:
            for c, i in self.done.pop():
                if "number" in c.gettags(i) and "disc" in c.gettags(i):
                    self.count -= 1
                c.delete(i)

    # ---- 그리기
    def _add(self, c, i):
        self.now.append((c, i))
        return i

    def _press(self, e):
        self._text_end(True)
        self.now = []
        self.x, self.y, self.pts = e.x, e.y, [e.x, e.y]
        w, t, col = self.width * self.k, self.top, self.color
        if self.tool == "pen":
            self.item = self._add(t, t.create_line(e.x, e.y, e.x + 1, e.y, fill=col, width=w, capstyle="round", joinstyle="round", smooth=True))
        elif self.tool == "marker":
            self.item = self._add(self.low, self.low.create_line(e.x, e.y, e.x + 1, e.y, fill=col, width=w * 5, capstyle="round", joinstyle="round"))
        elif self.tool == "arrow":
            self.item = self._add(t, t.create_line(e.x, e.y, e.x, e.y, fill=col, width=w, arrow="last", arrowshape=(w * 4, w * 5, w * 2)))
        elif self.tool == "box":
            self.item = self._add(t, t.create_rectangle(e.x, e.y, e.x, e.y, outline=col, width=w))
        elif self.tool == "number":
            self.count += 1
            r = (11 + self.width) * self.k
            self._add(t, t.create_oval(e.x - r, e.y - r, e.x + r, e.y + r, fill=col, outline="white", width=2, tags=("number", "disc")))
            self._add(t, t.create_text(e.x, e.y, text=str(self.count), fill="white", font=("Malgun Gothic", -round(r * 1.2), "bold"), tags="number"))
        elif self.tool == "text":
            self._text_begin(e.x, e.y)

    def _move(self, e):
        if self.tool in ("pen", "marker") and self.now:
            if abs(e.x - self.pts[-2]) + abs(e.y - self.pts[-1]) >= 2:
                self.pts += [e.x, e.y]
                if e.state & 1:  # Shift: 반듯하게
                    flat = abs(e.x - self.x) >= abs(e.y - self.y)
                    self.pts = [self.x, self.y, e.x if flat else self.x, self.y if flat else e.y]
                (self.low if self.tool == "marker" else self.top).coords(self.item, *self.pts)
        elif self.tool in ("arrow", "box") and self.now:
            self.top.coords(self.item, self.x, self.y, e.x, e.y)

    def _release(self, e):
        if self.tool in ("arrow", "box") and abs(e.x - self.x) + abs(e.y - self.y) < 5:
            for c, i in self.now:  # 그냥 눌렀다 뗀 것은 그리지 않는다
                c.delete(i)
        elif self.now:
            self.done.append(self.now)
        self.now = []

    # ---- 글자
    def _text_begin(self, x, y):
        size = round((14 + self.width * 2) * self.k)
        self.entry = en = tk.Entry(self.tk_top, font=("Malgun Gothic", -size, "bold"), fg=self.color, bg="white", relief="solid", bd=1,
                                   width=16, insertbackground=self.color)
        en.at, en.size = (x, y), size
        self.top.create_window(x, y - size, window=en, anchor="nw", tags="entry")
        en.bind("<Return>", lambda e: self._text_end(True))
        en.bind("<Escape>", lambda e: (self._text_end(False), "break")[1])
        self.tk_top.focus_force()
        en.focus_set()

    def _text_end(self, keep):
        en, self.entry = self.entry, None
        if not en:
            return
        text, (x, y) = en.get().strip(), en.at
        font = tkfont.Font(family="Malgun Gothic", size=-en.size, weight="bold")
        self.top.delete("entry")
        en.destroy()
        if text and keep:  # 도면 선 위에서도 읽히게 흰 바탕을 깐다
            t = self.top.create_text(x + 4, y - en.size, text=text, font=font, fill=self.color, anchor="nw")
            x0, y0, x1, y1 = self.top.bbox(t)
            b = self.top.create_rectangle(x0 - 4, y0 - 1, x1 + 4, y1 + 1, fill="white", outline=self.color)
            self.top.tag_raise(t, b)
            self.done.append([(self.top, b), (self.top, t)])

    # ---- 확대: 지금 화면을 멈춰 놓고 크게 보여 준다
    def set_zoom(self, z: float, at=None):
        z = max(1.0, min(MAX_ZOOM, z))
        if z == 1.0:
            self.top.delete("zoom")
            self.zoom, self.still = 1.0, None
            return
        if self.still is None:
            for t in (self.tk_low, self.tk_top):
                t.withdraw()
            self.root.update_idletasks()
            self.root.update()
            self.still = grab(self.rect).convert("RGB")
            for t in (self.tk_low, self.tk_top):
                t.deiconify()
                t.lift()
            self.low.delete("all")
            self.top.delete("all")
            self.done, self.count = [], 0
        w, h = self.rect[2:]
        fx, fy = at or (w / 2, h / 2)
        # 마우스가 가리키던 점이 확대한 뒤에도 그 자리에 있게
        ox, oy = getattr(self, "_org", (0, 0)) if self.zoom > 1 else (0, 0)
        px, py = ox + fx / self.zoom, oy + fy / self.zoom
        self.zoom = z
        vw, vh = w / z, h / z
        self._org = ox, oy = max(0, min(w - vw, px - fx / z)), max(0, min(h - vh, py - fy / z))
        im = self.still.resize((w, h), Image.LANCZOS, (ox, oy, ox + vw, oy + vh))
        self._ph = ImageTk.PhotoImage(im)
        self.top.delete("zoom")
        self.top.create_image(0, 0, image=self._ph, anchor="nw", tags="zoom")
        self.top.tag_lower("zoom")
        for c in (self.low, self.top):  # 배율이 바뀌면 먼저 그린 것은 자리가 안 맞으므로 지운다
            for g in self.done:
                for cc, i in g:
                    if cc is c:
                        c.delete(i)
        self.done, self.count = [], 0

    def _wheel(self, e):
        up = e.num == 4 or getattr(e, "delta", 0) > 0
        self.set_zoom(self.zoom * (1.25 if up else 0.8) if self.zoom * (1.25 if up else 0.8) > 1.05 else 1.0, (e.x, e.y))
        self.root.event_generate("<<Zoomed>>")


class Spot:
    """마우스를 따라다니는 둥근 빛. 누르면 색이 바뀐다."""

    def __init__(self, root, k: float, color="#ffd400", size=56):
        self.root, self.n = root, round(size * k)
        self.color = color
        self.t = _sheet(root, (-200, -200, self.n, self.n), 0.38, True)
        self.c = tk.Canvas(self.t, bg=KEY, highlightthickness=0, bd=0)
        self.c.pack(fill="both", expand=True)
        self.o = self.c.create_oval(1, 1, self.n - 2, self.n - 2, fill=color, outline="")
        self.down, self.live = False, True
        self.t.deiconify()
        winapi.no_touch(self.t)
        self._tick()

    def _tick(self):
        if not self.live:
            return
        x, y = self.root.winfo_pointerxy()
        self.t.geometry(f"+{x - self.n // 2}+{y - self.n // 2}")
        down = winapi.mouse_down()
        if down != self.down:
            self.down = down
            m = self.n // 6 if down else 1
            self.c.coords(self.o, m, m, self.n - m, self.n - m)
            self.c.itemconfigure(self.o, fill="#ff5a1f" if down else self.color)
            self.t.lift()
        self.t.after(12, self._tick)

    def close(self):
        self.live = False
        self.t.destroy()


class Edge:
    """녹화하는 자리를 알리는 붉은 테두리. 자리 바깥에 두고 녹화에는 안 찍힌다."""

    def __init__(self, root, rect, color="#e3261b"):
        x, y, w, h = rect
        self.ts = []
        for r in ((x - 3, y - 3, w + 6, 3), (x - 3, y + h, w + 6, 3), (x - 3, y, 3, h), (x + w, y, 3, h)):
            t = _sheet(root, r, bg=color)
            t.deiconify()
            winapi.no_touch(t)
            winapi.hide_from_video(t)
            self.ts.append(t)

    def paint(self, color):
        for t in self.ts:
            t.configure(bg=color)

    def close(self):
        for t in self.ts:
            t.destroy()


def pick_region(root, area: tuple, k: float, last: tuple | None = None) -> tuple | None:
    """화면을 어둡게 하고 끌어서 영역을 고른다. Enter는 지난번 자리, Esc·오른쪽 단추는 취소."""
    t = _sheet(root, area, 0.35, bg="black")
    c = tk.Canvas(t, bg="black", highlightthickness=0, cursor="crosshair")
    c.pack(fill="both", expand=True)
    got, st = [], {}
    mx, my = root.winfo_pointerxy()
    mon = next((m.rect for m in winapi.monitors() if winapi.clip((mx, my, 1, 1), m.rect)[2]), area)
    cx, cy = mon[0] - area[0] + mon[2] / 2, mon[1] - area[1] + mon[3] / 2
    text = "녹화할 곳을 끌어서 고르세요" + ("\nEnter: 지난번 자리 그대로" if last else "") + "\nEsc: 취소"
    c.create_text(cx, cy, text=text, fill="white", font=("Malgun Gothic", 20, "bold"), justify="center", tags="tip")
    if last:
        x, y = last[0] - area[0], last[1] - area[1]
        c.create_rectangle(x, y, x + last[2], y + last[3], outline="#ffb020", dash=(6, 4), width=2, tags="tip")

    def press(e):
        st.update(x=e.x, y=e.y)
        c.delete("tip")
        st["r"] = c.create_rectangle(e.x, e.y, e.x, e.y, outline="white", fill="#8a8a8a", width=2)
        st["t"] = c.create_text(e.x, e.y, fill="white", anchor="sw", font=("Malgun Gothic", 13, "bold"))

    def move(e):
        if "r" in st:
            c.coords(st["r"], st["x"], st["y"], e.x, e.y)
            c.coords(st["t"], min(st["x"], e.x) + 4, min(st["y"], e.y) - 4 * k)
            c.itemconfigure(st["t"], text=f"{abs(e.x - st['x'])} × {abs(e.y - st['y'])}")

    def release(e):
        if "r" not in st:
            return
        w, h = abs(e.x - st["x"]), abs(e.y - st["y"])
        if w >= 64 and h >= 64:
            got.append((min(st["x"], e.x) + area[0], min(st["y"], e.y) + area[1], w, h))
            t.destroy()
        else:
            c.delete(st.pop("r"), st.pop("t"))

    def end(use=None):
        if use:
            got.append(tuple(use))
        t.destroy()
    c.bind("<ButtonPress-1>", press)
    c.bind("<B1-Motion>", move)
    c.bind("<ButtonRelease-1>", release)
    c.bind("<ButtonPress-3>", lambda e: end())
    t.bind("<Escape>", lambda e: end())
    t.bind("<Return>", lambda e: last and end(last))
    t.deiconify()
    t.lift()
    t.focus_force()
    t.after(50, lambda: t.winfo_exists() and t.focus_force())
    root._region = t
    root.wait_window(t)
    return got[0] if got else None


def countdown(root, rect, sec: int, k: float, done, stop):
    """가운데에 큰 숫자. 다 세면 done(), 눌러서 그만두면 stop()."""
    n = round(190 * k)
    x, y = rect[0] + (rect[2] - n) // 2, rect[1] + (rect[3] - n) // 2
    t = _sheet(root, (x, y, n, n), 0.88, True)
    c = tk.Canvas(t, bg=KEY, highlightthickness=0, cursor="hand2")
    c.pack(fill="both", expand=True)
    c.create_oval(4, 4, n - 4, n - 4, fill="#2F64AD", outline="white", width=4)
    num = c.create_text(n / 2, n / 2 - 8 * k, fill="white", font=("Malgun Gothic", -round(90 * k), "bold"))
    c.create_text(n / 2, n * 0.82, text="누르면 취소", fill="#dbe7f7", font=("Malgun Gothic", -round(14 * k)))
    t.deiconify()
    winapi.hide_from_video(t)
    st = {"on": True}

    def quit_(_e=None):
        if st["on"]:
            st["on"] = False
            t.destroy()
            stop()

    def tick(s):
        if not st["on"]:
            return
        if s <= 0:
            st["on"] = False
            t.destroy()
            root.update_idletasks()
            done()
            return
        c.itemconfigure(num, text=str(s))
        t.after(1000, tick, s - 1)
    c.bind("<Button-1>", quit_)
    t.bind("<Escape>", quit_)
    tick(sec)
    return quit_
