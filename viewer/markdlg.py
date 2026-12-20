"""사진에 표시하기·자르기 창. 그리기와 저장은 photomark.py."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

import photomark as M

F8, F9, F9B = ("Malgun Gothic", 8), ("Malgun Gothic", 9), ("Malgun Gothic", 9, "bold")
TOOLS = (("move", "옮기기·고치기"), ("arrow", "화살표"), ("oval", "동그라미"), ("box", "네모"), ("text", "글씨"), ("num", "번호"),
         ("mosaic", "모자이크"), ("crop", "자르기"))
HINT = {"move": "표시를 누르면 옮기거나 색·크기를 바꿀 수 있습니다. Delete: 지우기",
        "arrow": "가리킬 곳까지 끌어 주세요", "oval": "표시할 곳을 끌어서 둘러 주세요", "box": "표시할 곳을 끌어서 둘러 주세요",
        "text": "글을 쓰고, 사진에서 놓을 자리를 누르세요", "num": "누르는 곳마다 1, 2, 3 … 번호가 붙습니다",
        "mosaic": "가릴 곳을 끌어 주세요 (얼굴, 자동차 번호 등). 저장한 사진에서는 되살릴 수 없습니다",
        "crop": "모서리를 끌거나 새로 끌어서 남길 곳을 고르세요"}
RATIOS = (("자유", None), ("원래 비율", 0), ("4:3", 4 / 3), ("3:4", 3 / 4), ("1:1", 1.0), ("16:9", 16 / 9))
PAD = 14


class MarkDialog:
    def __init__(self, app, path: Path, tool: str, bg: str, name: str, phrases=()):
        self.app, self.path, self.bg, self.title = app, Path(path), bg, name
        self.im = M.load(path)
        self.marks: list[M.Mark] = []
        self.crop: M.Rect | None = None
        self.box = None                      # 자르기 도구에서 고르는 중인 네모
        self.sel: M.Mark | None = None
        self.live: M.Mark | None = None      # 지금 그리는 중인 표시
        self.undo_, self.redo_ = [], []
        self.saved = 0                       # 저장(또는 처음) 때의 undo 길이
        self._drag = self._base = self._key = self._ph = self._wait = None
        self._quiet = False
        self._typed = None                   # 글을 고치는 동안은 한 번에 되돌린다
        self.d, body, foot = app._dialog("사진에 표시하기 · 자르기", 1060, 780)
        self._build(body, foot, phrases)
        self.v_tool.set(tool)
        self.d.protocol("WM_DELETE_WINDOW", self.close)
        for k, f in (("<Escape>", self.close), ("<Control-z>", self.undo), ("<Control-y>", self.redo), ("<Delete>", self.delete),
                     ("<Return>", self.enter)):
            self.d.bind(k, lambda e, k=k, f=f: self._key_ok(k) and f())

    def _key_ok(self, k) -> bool:
        """글 칸에 쓰는 중이면 Delete·Ctrl+Z 는 글 칸의 것."""
        return k == "<Escape>" or not isinstance(self.d.focus_get(), (tk.Entry, ttk.Entry))

    # ---------------------------------------------------------------- 화면
    def _build(self, body, foot, phrases):
        app, bg = self.app, self.bg
        self.v_tool = tk.StringVar(value="arrow")
        self.v_color, self.v_level = tk.StringVar(value=M.COLORS["빨강"]), tk.IntVar(value=1)
        self.v_text, self.v_ratio = tk.StringVar(), tk.StringVar(value="자유")
        app._choices(body, self.v_tool, [k for k, _ in TOOLS], width=11, cols=len(TOOLS), labels=[n for _, n in TOOLS], bg=bg)
        opt = tk.Frame(body, bg=bg, height=34)
        opt.pack(fill="x", pady=(6, 2))
        opt.pack_propagate(False)
        self.g_color = g = tk.Frame(opt, bg=bg)
        for n, c in M.COLORS.items():
            tk.Radiobutton(g, value=c, variable=self.v_color, indicatoron=False, bg=c, selectcolor=c, activebackground=c, width=2,
                           relief="flat", offrelief="flat", overrelief="flat", bd=3, cursor="hand2",
                           highlightthickness=1, highlightbackground="#c9ccd3").pack(side="left", padx=2)
        self.dots = dict(zip(M.COLORS.values(), g.winfo_children()))
        self.g_level = tk.Frame(opt, bg=bg)
        app._choices(self.g_level, self.v_level, (0, 1, 2), width=5, cols=3, labels=M.LEVELS, bg=bg)
        self.g_text = g = tk.Frame(opt, bg=bg)
        tk.Label(g, text="쓸 글", bg=bg, font=F9B).pack(side="left", padx=(0, 4))
        self.e_text = ttk.Combobox(g, textvariable=self.v_text, values=list(phrases), width=24, font=F9)
        self.e_text.pack(side="left")
        self.g_crop = g = tk.Frame(opt, bg=bg)
        app._choices(g, self.v_ratio, [n for n, _ in RATIOS], width=8, cols=len(RATIOS), bg=bg).pack(side="left")
        ttk.Button(g, text="자르기", command=self.apply_crop).pack(side="left", padx=(10, 2))
        ttk.Button(g, text="자르기 취소", command=self.clear_crop).pack(side="left", padx=2)
        self.hint = tk.Label(body, bg=bg, fg="#666", font=F8, anchor="w")
        self.hint.pack(fill="x")
        self.cv = tk.Canvas(body, bg="#e4e6ea", highlightthickness=0)
        self.cv.pack(fill="both", expand=True, pady=(4, 0))
        self.cv.bind("<Configure>", lambda e: self.redraw())
        self.cv.bind("<ButtonPress-1>", self.press)
        self.cv.bind("<B1-Motion>", self.motion)
        self.cv.bind("<ButtonRelease-1>", self.release)
        self.cv.bind("<Motion>", self._cursor)

        self.b_save = app._btn(foot, "저장하고 닫기", self.save, primary=True)
        app._btn(foot, "닫기", self.close)
        self.b_undo, self.b_redo, self.b_del = (app._btn(foot, t, f) for t, f in (
            ("되돌리기", self.undo), ("다시 하기", self.redo), ("고른 표시 지우기", self.delete)))
        for b in (self.b_undo, self.b_redo, self.b_del):
            b.pack_configure(side="left")
            b.configure(font=F9, padx=10)
        tk.Label(foot, text="원본은 남기고 이름 뒤에 번호를 붙여 저장합니다 (이름_1)", bg=bg, fg="#888", font=F8).pack(side="right", padx=8)
        self.v_tool.trace_add("write", lambda *a: self._tool_changed())
        self.v_color.trace_add("write", lambda *a: self._style_changed())
        self.v_level.trace_add("write", lambda *a: self._style_changed())
        self.v_text.trace_add("write", lambda *a: self._text_changed())
        self.v_ratio.trace_add("write", lambda *a: self._ratio_changed())

    def _tool_changed(self):
        t = self.v_tool.get()
        if t != "crop" and self.box is not None:
            self.apply_crop(stay=True)
        if t != "move":
            self.sel = None
        if t == "crop":
            self.box = tuple(map(float, self.crop or (0, 0, *self.im.size)))
        self._options()
        if t == "text":
            self.e_text.focus_set()
        else:
            self.cv.focus_set()
        self.redraw()

    def _options(self):
        t = self.v_tool.get()
        shown = (self.sel.kind if self.sel else "") if t == "move" else t
        for g in (self.g_color, self.g_level, self.g_text, self.g_crop):
            g.pack_forget()
        if shown in ("arrow", "oval", "box", "text", "num"):
            self.g_color.pack(side="left", padx=(0, 14))
            self.g_level.pack(side="left", padx=(0, 14))
        if shown == "text":
            self.g_text.pack(side="left")
        if t == "crop":
            self.g_crop.pack(side="left")
        self.say()
        for c, b in self.dots.items():
            b.configure(highlightbackground="#111111" if c == self.v_color.get() else "#c9ccd3",
                        highlightthickness=2 if c == self.v_color.get() else 1)

    def say(self, text: str = ""):
        self.hint.configure(text=text or HINT[self.v_tool.get()], fg="#b35c00" if text else "#666")

    # ---------------------------------------------------------------- 자리 계산
    def _view(self):
        """(보이는 네모, 배율, 왼쪽 위 자리)"""
        r = (0, 0, *self.im.size) if self.v_tool.get() == "crop" or not self.crop else self.crop
        w, h = r[2] - r[0], r[3] - r[1]
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        s = max(1e-4, min((cw - 2 * PAD) / w, (ch - 2 * PAD) / h))
        return r, s, ((cw - w * s) / 2, (ch - h * s) / 2)

    def _at(self, e, clamp=True):
        r, s, (x, y) = self._view()
        a, b = r[0] + (e.x - x) / s, r[1] + (e.y - y) / s
        return (min(max(a, r[0]), r[2]), min(max(b, r[1]), r[3])) if clamp else (a, b)

    def _xy(self, p):
        r, s, (x, y) = self._view()
        return x + (p[0] - r[0]) * s, y + (p[1] - r[1]) * s

    def _unit(self) -> float:
        r = self.crop or (0, 0, *self.im.size)
        return max(r[2] - r[0], r[3] - r[1])

    # ---------------------------------------------------------------- 그리기
    def redraw(self, changed=True):
        if changed:
            self._key = None
        if self._wait is None:
            self._wait = self.d.after_idle(self._draw)

    def _draw(self):
        self._wait = None
        if not self.cv.winfo_exists() or self.cv.winfo_width() < 60 or self.cv.winfo_height() < 60:
            return
        r, s, (x, y) = self._view()
        size = (max(1, round((r[2] - r[0]) * s)), max(1, round((r[3] - r[1]) * s)))
        nums = {id(m): k for k, m in enumerate((m for m in self.marks if m.kind == "num"), 1)}
        active = self.live or (self.sel if self._drag and self._drag[0] in ("mark", "end") else None)
        key = (r, size, id(active) if active else None)
        if self._key != key:  # 움직이는 표시를 뺀 나머지는 한 번만 그려 둔다
            if getattr(self, "_photo_key", None) != (r, size):
                self._photo = self.im.resize(size, Image.Resampling.LANCZOS if s < 1 else Image.Resampling.BICUBIC, r, reducing_gap=2.0)
                self._photo_key = (r, size)
            rest = [m for m in self.marks if m is not active]
            self._base = M.render(self._photo.copy(), rest, s, r[:2], [nums[id(m)] for m in rest if m.kind == "num"])
            self._key = key
        im = self._base
        if active:
            im = M.render(im.copy(), [active], s, r[:2], [nums.get(id(active), len(nums) + 1)])
        if self.box:
            im = self._dim(im, s)
        self._ph = ImageTk.PhotoImage(im)
        c = self.cv
        c.delete("all")
        c.create_image(x, y, image=self._ph, anchor="nw")
        if self.box:
            a, b = self._xy(self.box[:2]), self._xy(self.box[2:])
            c.create_rectangle(*a, *b, outline="white", width=2)
            for k in (1, 2):
                gx, gy = a[0] + (b[0] - a[0]) * k / 3, a[1] + (b[1] - a[1]) * k / 3
                c.create_line(gx, a[1], gx, b[1], fill="#e8e8e8", dash=(3, 4))
                c.create_line(a[0], gy, b[0], gy, fill="#e8e8e8", dash=(3, 4))
            for _n, (hx, hy) in self._handles():
                c.create_rectangle(hx - 5, hy - 5, hx + 5, hy + 5, fill="#ff7a2f", outline="white")
            self.say_size()
        elif self.sel:
            a, b, e, f = M.box_of(self.sel)
            (x0, y0), (x1, y1) = self._xy((a, b)), self._xy((e, f))
            c.create_rectangle(x0 - 6, y0 - 6, x1 + 6, y1 + 6, outline="#ff7a2f", dash=(4, 3), width=2)
            for hx, hy in self._ends():
                c.create_rectangle(hx - 5, hy - 5, hx + 5, hy + 5, fill="#ff7a2f", outline="white")
        self.b_undo.configure(state="normal" if self.undo_ else "disabled")
        self.b_redo.configure(state="normal" if self.redo_ else "disabled")
        self.b_del.configure(state="normal" if self.sel else "disabled")

    def say_size(self):
        x0, y0, x1, y1 = self.box
        self.hint.configure(text=f"{HINT['crop']}   ·   남는 크기 {round(x1 - x0)} × {round(y1 - y0)} px", fg="#666")

    def _dim(self, im, s):
        dark = Image.blend(im.convert("RGB"), Image.new("RGB", im.size, "#20242c"), .6)
        b = [max(0, round(v * s)) for v in self.box]
        if b[2] > b[0] and b[3] > b[1]:
            dark.paste(im.convert("RGB").crop(b), (b[0], b[1]))
        return dark

    def _handles(self):
        (x0, y0), (x1, y1) = self._xy(self.box[:2]), self._xy(self.box[2:])
        hs = [("nw", (x0, y0)), ("ne", (x1, y0)), ("se", (x1, y1)), ("sw", (x0, y1))]
        if self._ratio() is None:
            hs += [("n", ((x0 + x1) / 2, y0)), ("s", ((x0 + x1) / 2, y1)), ("w", (x0, (y0 + y1) / 2)), ("e", (x1, (y0 + y1) / 2))]
        return hs

    def _ends(self):
        return [self._xy(p) for p in self.sel.pts] if self.sel and self.sel.kind in M.DRAG else []

    # ---------------------------------------------------------------- 되돌리기
    def _push(self):
        self.undo_.append(([m.copy() for m in self.marks], self.crop))
        self.redo_.clear()
        if self.saved >= len(self.undo_):
            self.saved = -1
        self._typed = None

    def _swap(self, a, b):
        if not a or self._drag:
            return
        i = self.marks.index(self.sel) if self.sel in self.marks else None
        b.append(([m.copy() for m in self.marks], self.crop))
        self.marks, self.crop = a.pop()
        self.sel = self.marks[i] if i is not None and i < len(self.marks) else None
        self._typed = None
        if self.box:
            self.box = tuple(map(float, self.crop or (0, 0, *self.im.size)))
        self._load_style()
        self.redraw()

    def undo(self):
        self._swap(self.undo_, self.redo_)

    def redo(self):
        self._swap(self.redo_, self.undo_)

    def delete(self):
        if self.sel in self.marks:
            self._push()
            self.marks = [m for m in self.marks if m is not self.sel]
            self._select(None)

    # ---------------------------------------------------------------- 고른 표시의 모양
    def _select(self, m):
        self.sel = m
        self._typed = None
        self._load_style()
        self.redraw()

    def _load_style(self):
        if self.sel and self.sel.kind != "mosaic":
            self._quiet = True
            self.v_color.set(self.sel.color)
            self.v_level.set(self.sel.level)
            if self.sel.kind == "text":
                self.v_text.set(self.sel.text)
            self._quiet = False
        self._options()

    def _style_changed(self):
        if self._quiet:
            return
        if self.sel and (self.sel.color, self.sel.level) != (self.v_color.get(), self.v_level.get()):
            self._push()
            self.sel.color, self.sel.level = self.v_color.get(), self.v_level.get()
        self._options()
        self.redraw()

    def _text_changed(self):
        t = self.v_text.get()
        if self._quiet or not self.sel or self.sel.kind != "text" or not t.strip() or t == self.sel.text:
            return
        if self._typed is not self.sel:
            m = self.sel
            self._push()
            self._typed = m
        self.sel.text = t
        self.redraw()

    # ---------------------------------------------------------------- 마우스
    def _near(self, e, pts):
        return next((k for k, (x, y) in enumerate(pts) if abs(e.x - x) <= 9 and abs(e.y - y) <= 9), None)

    def _pick(self, e):
        p, s = self._at(e, False), self._view()[1]
        order = [m for m in reversed(self.marks) if m.kind != "mosaic"] + [m for m in reversed(self.marks) if m.kind == "mosaic"]
        return next((m for m in order if M.hit(m, *p, 6 / s)), None)

    def _crop_part(self, e):
        hs = self._handles()
        k = self._near(e, [p for _n, p in hs])
        if k is not None:
            return hs[k][0]
        x, y = self._at(e, False)
        b = self.box
        full = M.to_crop(b, self.im.size) is None
        return "in" if not full and b[0] < x < b[2] and b[1] < y < b[3] else "new"

    def _cursor(self, e):
        t = self.v_tool.get()
        if t == "crop":
            cur = {"nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw", "n": "size_ns", "s": "size_ns",
                   "w": "size_we", "e": "size_we", "in": "fleur"}.get(self._crop_part(e), "crosshair")
        elif t == "move":
            cur = "crosshair" if self._near(e, self._ends()) is not None else "fleur" if self._pick(e) else "arrow"
        else:
            cur = "crosshair"
        self.cv.configure(cursor=cur)

    def press(self, e):
        self.cv.focus_set()
        t, p = self.v_tool.get(), self._at(e)
        r, s, (x, y) = self._view()
        if t == "crop":
            part = self._crop_part(e)
            b = self.box
            anchor = {"nw": b[2:], "se": b[:2], "ne": (b[0], b[3]), "sw": (b[2], b[1]), "new": p}.get(part)
            self._drag = ("crop", part, anchor, p, b)
            return
        if t == "move":
            k = self._near(e, self._ends())
            if k is not None:
                self._drag = ("end", k, self._at(e, False), [m.copy() for m in self.marks], False)
                return
            self._select(self._pick(e))
            if self.sel:
                self._drag = ("mark", None, self._at(e, False), [m.copy() for m in self.marks], False)
            return
        if not (x <= e.x <= x + (r[2] - r[0]) * s and y <= e.y <= y + (r[3] - r[1]) * s):
            return
        new = M.Mark(t, [p], self.v_color.get(), self.v_level.get(), self._unit())
        if t in M.DRAG:
            new.pts = [p, p]
            self.live, self._drag = new, ("new", (e.x, e.y))
            return
        if t == "text":
            new.text = self.v_text.get().strip()
            if not new.text:
                self.say("먼저 쓸 글을 적거나 골라 주세요")
                self.e_text.focus_set()
                return
            a, b, c, d = M.box_of(new)
            new.move(0, p[1] - (b + d) / 2)           # 누른 높이에 글이 놓이게
        self._push()
        self.marks.append(new)
        self._options()
        self.redraw()

    def motion(self, e):
        if not self._drag:
            return
        k = self._drag[0]
        if k == "new":
            self.live.pts = [self.live.pts[0], self._at(e)]
        elif k == "crop":
            self._drag_crop(e)
        else:
            _k, end, last, before, moved = self._drag
            p = self._at(e, False)
            if not moved and abs(p[0] - last[0]) * self._view()[1] < 3 and abs(p[1] - last[1]) * self._view()[1] < 3:
                return                                 # 살짝 떨린 것은 옮긴 것으로 치지 않는다
            if k == "end":
                self.sel.pts[end] = self._at(e)
            else:
                self.sel.move(p[0] - last[0], p[1] - last[1])
            self._drag = (k, end, p, before, True)
        self.redraw(changed=False)

    def _drag_crop(self, e):
        _k, part, anchor, p0, b = self._drag
        p, size = self._at(e), self.im.size
        if part == "in":
            dx = min(max(p[0] - p0[0], -b[0]), size[0] - b[2])
            dy = min(max(p[1] - p0[1], -b[1]), size[1] - b[3])
            self.box = (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
        elif part in ("n", "s", "w", "e"):
            v = list(b)
            i = "wnes".index(part)
            lim = 16
            v[i] = min(p[i % 2], v[i + 2] - lim) if i < 2 else max(p[i % 2], v[i - 2] + lim)
            self.box = tuple(v)
        else:
            r = M.drag_rect(anchor, p, size, self._ratio())
            if r[2] - r[0] >= 16 and r[3] - r[1] >= 16:
                self.box = r

    def release(self, e):
        drag, self._drag = self._drag, None
        if not drag:
            return
        if drag[0] == "new":
            m, self.live = self.live, None
            if max(abs(e.x - drag[1][0]), abs(e.y - drag[1][1])) >= 6:
                self._push()
                self.marks.append(m)
        elif drag[0] in ("mark", "end") and drag[4]:
            now, self.marks = self.marks, drag[3]      # 옮기기 전 모습을 되돌리기에 넣는다
            self._push()
            self.marks = now
        self._options()
        self.redraw()

    # ---------------------------------------------------------------- 자르기
    def _ratio(self):
        r = dict(RATIOS)[self.v_ratio.get()]
        return self.im.width / self.im.height if r == 0 else r

    def _ratio_changed(self):
        if self.box and self._ratio():
            self.box = M.ratio_rect(self.im.size, self._ratio())
            self.redraw()

    def apply_crop(self, stay=False):
        """고른 네모로 자른다. stay=False면 잘린 모습을 보여 주려고 옮기기 도구로 바꾼다."""
        if self.box is None:
            return
        c, self.box = M.to_crop(self.box, self.im.size), None
        if c != self.crop:
            self._push()
            self.crop = c
        if not stay:
            self.v_tool.set("move")

    def clear_crop(self):
        self.box = (0.0, 0.0, *map(float, self.im.size))
        self._quiet = True
        self.v_ratio.set("자유")
        self._quiet = False
        if self.crop:
            self._push()
            self.crop = None
        self.redraw()

    def enter(self):
        if self.v_tool.get() == "crop":
            self.apply_crop()

    # ---------------------------------------------------------------- 저장·닫기
    def _pending(self) -> bool:
        return self.box is not None and M.to_crop(self.box, self.im.size) != self.crop

    def dirty(self) -> bool:
        crop = M.to_crop(self.box, self.im.size) if self.box is not None else self.crop
        return bool(self.marks or crop) and (self._pending() or len(self.undo_) != self.saved)

    def save(self) -> bool:
        """저장하고 창을 닫는다. 저장하지 못했으면 False (창은 그대로)."""
        if self.box is not None:
            self.apply_crop(stay=True)
            self.v_tool.set("move")
        if not (self.marks or self.crop):
            messagebox.showinfo(self.title, "아직 표시하거나 자른 것이 없습니다.", parent=self.d)
            return False
        self.say("저장하는 중…")
        self.d.configure(cursor="watch")
        self.d.update_idletasks()
        try:
            out = M.save_copy(self.path, self.marks, self.crop)
        except Exception as e:  # noqa: BLE001
            self.d.configure(cursor="")
            self.say()
            messagebox.showerror(self.title, f"저장하지 못했습니다. 원본 사진은 그대로입니다.\n\n{e}", parent=self.d)
            return False
        self.d.destroy()
        self.app.marked(self.path, out)
        return True

    def close(self) -> bool:
        """창을 닫는다. 돌아가기를 골랐거나 저장하지 못했으면 False."""
        if self.dirty():
            ans = messagebox.askyesnocancel(
                self.title, "저장하고 닫을까요?\n\n예: 저장하고 닫기 (원본은 남기고 번호를 붙입니다)\n아니요: 저장 없이 닫기\n취소: 닫지 않고 돌아가기", parent=self.d)
            if ans is None:
                return False
            if ans:
                return self.save()
        self.d.destroy()
        return True
