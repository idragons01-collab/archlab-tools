"""사진대지 양식 넣기와 칸 정하기 창: 양식 그림 위에 마우스로 사진·설명 칸을 긋는다."""
from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import ImageTk

import formsheet as F
import markform as M

FORM_HELP = ("사무소 양식을 넣는 방법은 두 가지입니다.\n\n"
             "① 칸 긋기 (PDF·그림·한글·엑셀)\n"
             "양식을 넣으면 화면에 띄웁니다. 그 위에 마우스로 사진·설명 칸을 그으면, 양식 모양 그대로 PDF를 만듭니다.\n\n"
             "② 표시 글자 (한글·엑셀)\n"
             "양식의 칸에 아래 글자를 적어 저장한 뒤 넣으면, 그 자리를 채운 한글·엑셀 파일을 만듭니다. 결과를 그 프로그램에서 고칠 수 있습니다.\n"
             "   {사진1} {사진2} …  사진이 들어갈 칸\n"
             "   {설명1} {설명2} …  그 사진의 설명\n"
             "   {번호1} {번호2} …  사진 번호 (1, 2, 3 …)\n"
             "   {공사명}  {쪽}  {전체쪽}\n"
             "사진 칸이 2개면 한 쪽에 2장씩 넣고, 사진이 많으면 양식을 이어 붙입니다.\n"
             "한글은 hwpx·hwp, 엑셀은 xlsx·xls를 넣을 수 있습니다 (hwp·xls는 이 PC의 한글·엑셀로 한 번 바꿉니다).\n"
             "표시 글자가 있으면 ②, 없으면 ①로 저절로 고릅니다.")

F8, F9, F9B = ("Malgun Gothic", 8), ("Malgun Gothic", 9), ("Malgun Gothic", 9, "bold")
COLORS = {"photo": "#1f6fd1", "caption": "#1d8a4a", "no": "#e06a00", "project": "#8a3fc4", "page": "#6b7280"}
HELP = ("① 오른쪽에서 칸 종류를 고르고 양식 위에서 끌어 그으세요.\n"
        "② 사진 칸마다 번호가 붙습니다. 같은 번호의 설명·번호 칸에 그 사진의 글이 들어갑니다.\n"
        "③ 그은 칸은 끌어 옮기고, 오른쪽 아래 모서리를 끌어 크기를 바꿉니다. Delete로 지웁니다.")


# ------------------------------------------------------------------ 양식 넣기
def import_form(app, parent, title: str, paper: str = "A4", done=None) -> None:
    """양식 파일을 골라 넣고 칸 정하기 창을 연다. 다 되면 done(form)."""
    src = filedialog.askopenfilename(
        parent=parent, title="사진대지 양식 넣기", initialdir=str(app.folder or Path.home()),
        filetypes=[("양식 파일", " ".join(f"*{e}" for e in sorted(F.FORM_EXTS))), ("PDF", "*.pdf"),
                   ("그림", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff"), ("한글", "*.hwp *.hwpx"), ("엑셀", "*.xls *.xlsx *.xlsm"),
                   ("모든 파일", "*.*")])
    if not src:
        return
    src = Path(src)
    ext = src.suffix.lower()
    if ext not in F.FORM_EXTS:
        messagebox.showinfo(title, f"{src.suffix} 파일은 양식으로 쓸 수 없습니다.\nPDF, 그림(JPG·PNG), 한글(hwp·hwpx), 엑셀(xls·xlsx)을 넣어 주세요.", parent=parent)
        return

    def finish(pdf: Path | None):
        page = 0
        try:
            if pdf is not None:
                n = F.page_count(pdf)
                if n > 1:
                    got = simpledialog.askinteger(title, f"이 파일은 {n}쪽입니다.\n양식으로 쓸 쪽 번호를 넣어 주세요 (1~{n}).",
                                                  parent=parent, minvalue=1, maxvalue=n, initialvalue=1)
                    if not got:
                        return
                    page = got - 1
            size = paper
            if ext in F.IMG_EXTS:
                ans = messagebox.askyesnocancel(title, "그림 양식을 어떤 종이에 맞출까요?\n\n[예] A4\n[아니요] A3\n\n(가로·세로는 그림 모양을 따릅니다)", parent=parent)
                if ans is None:
                    return
                size = "A4" if ans else "A3"
            form = F.import_form(src, src.stem, page, size, converted=pdf if pdf != src else None)
        except F.FormError as e:
            messagebox.showwarning(title, str(e), parent=parent)
            return
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(title, f"양식을 넣지 못했습니다.\n\n{e}", parent=parent)
            return
        FormEditor(app, form, parent, title, done, new=True)

    def marks(native: Path) -> bool:
        """표시 글자가 있으면 그 양식으로 넣는다. 넣었거나 그만두었으면 True, 표시 글자가 없으면 False."""
        try:
            m = M.scan(native)
        except F.FormError:
            return False
        if not m.per:
            return False
        fmt, kind = M.NATIVE[native.suffix.lower()], native.suffix.lower()
        warn = "".join(f"\n· {w}" for w in m.warnings())
        name = simpledialog.askstring(title, f"표시 글자를 찾았습니다.\n{m.describe()}\n\n한 쪽에 사진 {m.per}장씩 채워 {fmt} 파일({kind})로 만듭니다."
                                      f"{warn}\n\n양식 이름:", initialvalue=src.stem, parent=parent)
        if name is None:
            return True
        try:
            form = F.import_mark(native, name.strip() or src.stem, src.name)
        except Exception as e:  # noqa: BLE001
            messagebox.showwarning(title, str(e) if isinstance(e, F.FormError) else f"양식을 넣지 못했습니다.\n\n{e}", parent=parent)
            return True
        if done:
            done(form)
        return True

    def converted(pdf: Path, native: Path | None):
        try:
            if native is not None and marks(native):
                if pdf != src:
                    Path(pdf).unlink(missing_ok=True)
                return
        finally:
            if native is not None and native != src:
                native.unlink(missing_ok=True)
        finish(pdf)

    if ext in F.HWP_EXTS | F.XLS_EXTS:
        if ext in M.NATIVE and marks(src):   # 표시 글자 양식이면 한글·엑셀을 켤 필요가 없다
            return
        _busy(app, parent, title, "한글" if ext in F.HWP_EXTS else "엑셀", src, converted)
    elif ext in F.PDF_EXTS:
        finish(src)
    else:
        finish(None)


def _busy(app, parent, title, prog, src, then):
    """한글·엑셀로 양식을 바꾸는 동안 작은 창을 띄운다. 다 되면 then(pdf, 표시 글자를 찾을 파일)."""
    w = tk.Toplevel(parent)
    w.title(title)
    w.configure(bg="white")
    w.transient(parent)
    w.resizable(False, False)
    tk.Label(w, text=f"{prog}(으)로 양식을 여는 중입니다…\n{prog}이(가) 보안 확인을 물으면 [허용]을 눌러 주세요.",
             bg="white", font=F9, justify="left", padx=20, pady=16).pack()
    w.protocol("WM_DELETE_WINDOW", lambda: None)
    w.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width() - w.winfo_width()) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - w.winfo_height()) // 3
    w.geometry(f"+{max(0, x)}+{max(0, y)}")
    w.grab_set()
    box: dict = {}
    work = Path(F.forms_dir()) / "_변환"

    def run():
        try:
            work.mkdir(exist_ok=True)
            box["res"] = F.convert(src, work)
        except Exception as e:  # noqa: BLE001
            box["err"] = e

    th = threading.Thread(target=run, daemon=True)
    th.start()

    def poll():
        if th.is_alive():
            w.after(150, poll)
            return
        w.grab_release()
        w.destroy()
        if parent.winfo_exists():
            parent.grab_set()
        if "err" in box:
            e = box["err"]
            messagebox.showwarning(title, str(e) if isinstance(e, F.FormError) else f"양식을 바꾸지 못했습니다.\n\n{e}", parent=parent)
            return
        then(*box["res"])
    w.after(150, poll)


# ------------------------------------------------------------------ 칸 정하기
class FormEditor:
    def __init__(self, app, form: F.Form, parent, title: str, done=None, new=False):
        self.app, self.form, self.parent, self.title, self.done, self.new = app, form, parent, title, done, new
        self.boxes = [F.Box(**vars(b)) for b in form.boxes]
        self.history: list[list[F.Box]] = []
        self.sel: F.Box | None = None
        self.drag = None
        self.k = 1.0          # 화면 px / mm
        self.ox = self.oy = 0
        self._ph = None
        self._job = None
        self.d, body, foot = app._dialog(f"양식 칸 정하기 - {form.name}", 1000, 900)
        d = self.d
        d.minsize(720, 560)
        d.protocol("WM_DELETE_WINDOW", self.close)
        d.bind("<Escape>", lambda e: self.close())
        d.bind("<Destroy>", lambda e: e.widget is d and parent.winfo_exists() and parent.grab_set(), add="+")
        bg = d["bg"]

        side = tk.Frame(body, bg=bg, width=250)
        side.pack(side="right", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        holder = tk.Frame(body, bg="#c9ced6")
        holder.pack(side="left", fill="both", expand=True)
        cv = self.cv = tk.Canvas(holder, bg="#c9ced6", highlightthickness=0, cursor="crosshair")
        cv.pack(fill="both", expand=True)
        cv.bind("<Configure>", lambda e: self._later())
        cv.bind("<ButtonPress-1>", self._press)
        cv.bind("<B1-Motion>", self._move)
        cv.bind("<ButtonRelease-1>", self._release)
        cv.bind("<Motion>", self._hover)

        tk.Label(side, text="양식 이름", bg=bg, font=F9B).pack(anchor="w")
        self.v_name = tk.StringVar(value=form.name)
        ttk.Entry(side, textvariable=self.v_name, font=F9).pack(fill="x", pady=(2, 4))
        tk.Label(side, text=f"{form.paper()}  ·  {form.source}", bg=bg, fg="#888", font=F8, anchor="w", wraplength=240,
                 justify="left").pack(anchor="w")

        tk.Label(side, text="그을 칸", bg=bg, font=F9B).pack(anchor="w", pady=(12, 2))
        self.v_kind = tk.StringVar(value="photo")
        for kind, name in F.KINDS.items():
            r = tk.Frame(side, bg=bg)
            r.pack(fill="x", pady=1)
            tk.Frame(r, bg=COLORS[kind], width=12, height=12).pack(side="left", padx=(2, 6))
            tk.Radiobutton(r, text=name + ("" if kind in F.NUMBERED else "  (쪽마다 하나)"), value=kind, variable=self.v_kind,
                           bg=bg, activebackground=bg, font=F9, anchor="w").pack(side="left", fill="x")

        tk.Label(side, text="고른 칸", bg=bg, font=F9B).pack(anchor="w", pady=(12, 2))
        r = tk.Frame(side, bg=bg)
        r.pack(fill="x")
        self.sel_lbl = tk.Label(r, text="없음", bg=bg, font=F9, width=10, anchor="w")
        self.sel_lbl.pack(side="left")
        tk.Label(r, text="번호", bg=bg, font=F9).pack(side="left")
        self.v_n = tk.IntVar(value=1)
        self.spin = ttk.Spinbox(r, from_=1, to=40, width=4, textvariable=self.v_n, command=self._set_n, font=F9)
        self.spin.pack(side="left", padx=4)
        self.spin.bind("<Return>", lambda e: self._set_n())
        self.spin.bind("<FocusOut>", lambda e: self._set_n())
        r = tk.Frame(side, bg=bg)
        r.pack(fill="x", pady=(4, 0))
        ttk.Button(r, text="칸 지우기", command=self.remove).pack(side="left")
        ttk.Button(r, text="모두 지우기", command=self.clear).pack(side="left", padx=4)
        ttk.Button(r, text="되돌리기", command=self.undo).pack(side="left")

        tk.Label(side, text="그은 칸", bg=bg, font=F9B).pack(anchor="w", pady=(12, 2))
        self.lst = tk.Listbox(side, height=9, font=F9, activestyle="none", exportselection=False)
        self.lst.pack(fill="x")
        self.lst.bind("<<ListboxSelect>>", self._list_pick)
        self.info = tk.Label(side, bg=bg, fg="#333", font=F9, justify="left", anchor="w", wraplength=240)
        self.info.pack(anchor="w", fill="x", pady=(6, 0))
        tk.Label(side, text=HELP, bg=bg, fg="#888", font=F8, justify="left", anchor="w", wraplength=240).pack(anchor="w", pady=(10, 0))

        app._btn(foot, "저장", self.save, primary=True)
        app._btn(foot, "닫기", self.close)
        for key in ("<Delete>", "<BackSpace>"):
            d.bind(key, lambda e: None if isinstance(e.widget, (tk.Entry, ttk.Entry, ttk.Spinbox)) else self.remove())
        d.bind("<Control-z>", lambda e: self.undo())
        for key, (dx, dy) in {"<Left>": (-1, 0), "<Right>": (1, 0), "<Up>": (0, -1), "<Down>": (0, 1)}.items():
            d.bind(key, lambda e, dx=dx, dy=dy: None if isinstance(e.widget, (tk.Entry, ttk.Entry, ttk.Spinbox)) else self.nudge(dx, dy))
        self.saved = self._sig()
        self._refresh()

    # ---------------------------------------------------------------- 그림
    def _later(self):
        if self._job:
            self.d.after_cancel(self._job)
        self._job = self.d.after(120, self._render)

    def _render(self):
        self._job = None
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        if cw < 50 or ch < 50:
            return
        pad = 16
        try:
            im = F.render(self.form, cw - 2 * pad, ch - 2 * pad)
        except Exception as e:  # noqa: BLE001
            self.cv.delete("all")
            self.cv.create_text(cw / 2, ch / 2, text=f"양식을 그리지 못했습니다.\n{e}", font=F9)
            return
        self._ph = ImageTk.PhotoImage(im)
        self.k = im.width / self.form.w
        self.ox, self.oy = (cw - im.width) // 2, (ch - im.height) // 2
        self.cv.delete("all")
        self.cv.create_rectangle(self.ox + 3, self.oy + 3, self.ox + im.width + 3, self.oy + im.height + 3, fill="#9aa1ab", outline="")
        self.cv.create_image(self.ox, self.oy, image=self._ph, anchor="nw", tags="page")
        self._draw_boxes()

    def _px(self, b: F.Box) -> tuple[float, float, float, float]:
        return (self.ox + b.x * self.k, self.oy + b.y * self.k, self.ox + (b.x + b.w) * self.k, self.oy + (b.y + b.h) * self.k)

    def _mm(self, x: float, y: float) -> tuple[float, float]:
        return (min(self.form.w, max(0.0, (x - self.ox) / self.k)), min(self.form.h, max(0.0, (y - self.oy) / self.k)))

    def _draw_boxes(self):
        cv = self.cv
        cv.delete("box")
        for b in self.boxes:
            x0, y0, x1, y1 = self._px(b)
            col, on = COLORS[b.kind], b is self.sel
            cv.create_rectangle(x0, y0, x1, y1, outline=col, width=3 if on else 2, fill=col, stipple="gray12", tags="box",
                                dash=(6, 3) if on else ())
            t = cv.create_text(x0 + 4, y0 + 3, text=b.label(), anchor="nw", fill="white", font=F8, tags="box")
            bb = cv.bbox(t)
            r = cv.create_rectangle(bb[0] - 3, bb[1] - 1, bb[2] + 3, bb[3] + 1, fill=col, outline="", tags="box")
            cv.tag_lower(r, t)
            if on:
                cv.create_rectangle(x1 - 5, y1 - 5, x1 + 5, y1 + 5, fill="white", outline=col, width=2, tags="box")

    # ---------------------------------------------------------------- 마우스
    def _hit(self, x, y) -> F.Box | None:
        for b in reversed(self.boxes):
            x0, y0, x1, y1 = self._px(b)
            if x0 - 2 <= x <= x1 + 2 and y0 - 2 <= y <= y1 + 2:
                return b
        return None

    def _corner(self, x, y) -> bool:
        if not self.sel:
            return False
        _x0, _y0, x1, y1 = self._px(self.sel)
        return abs(x - x1) <= 8 and abs(y - y1) <= 8

    def _hover(self, e):
        self.cv.configure(cursor="size_nw_se" if self._corner(e.x, e.y) else "fleur" if self._hit(e.x, e.y) else "crosshair")

    def _press(self, e):
        self.cv.focus_set()
        if self._corner(e.x, e.y):
            self.drag = ("size", self.sel, e.x, e.y, F.Box(**vars(self.sel)))
            return
        b = self._hit(e.x, e.y)
        if b:
            self.sel = b
            self.drag = ("move", b, e.x, e.y, F.Box(**vars(b)))
            self._refresh()
            return
        self.drag = ("new", None, e.x, e.y, None)

    def _move(self, e):
        if not self.drag:
            return
        mode, b, x0, y0, orig = self.drag
        if mode == "new":
            self.cv.delete("rubber")
            col = COLORS[self.v_kind.get()]
            self.cv.create_rectangle(x0, y0, e.x, e.y, outline=col, width=2, dash=(4, 2), tags="rubber")
            return
        dx, dy = (e.x - x0) / self.k, (e.y - y0) / self.k
        if mode == "move":
            b.x = min(self.form.w - b.w, max(0.0, orig.x + dx))
            b.y = min(self.form.h - b.h, max(0.0, orig.y + dy))
        else:
            b.w = min(self.form.w - b.x, max(3.0, orig.w + dx))
            b.h = min(self.form.h - b.y, max(3.0, orig.h + dy))
        self._draw_boxes()

    def _release(self, e):
        if not self.drag:
            return
        mode, b, x0, y0, orig = self.drag
        self.drag = None
        self.cv.delete("rubber")
        if mode == "new":
            (ax, ay), (bx, by) = self._mm(x0, y0), self._mm(e.x, e.y)
            x, y, w, h = min(ax, bx), min(ay, by), abs(bx - ax), abs(by - ay)
            if w < 3 or h < 3:   # 그냥 누른 것: 고른 칸을 푼다
                self.sel = None
                self._refresh()
                return
            self._remember()
            kind = self.v_kind.get()
            nb = F.Box(kind, round(x, 2), round(y, 2), round(w, 2), round(h, 2), self._next_n(kind))
            self.boxes.append(nb)
            self.sel = nb
            self._refresh()
            return
        if (b.x, b.y, b.w, b.h) != (orig.x, orig.y, orig.w, orig.h):
            self.history.append([orig if x is b else F.Box(**vars(x)) for x in self.boxes])
            b.x, b.y, b.w, b.h = (round(v, 2) for v in (b.x, b.y, b.w, b.h))
        self._refresh()

    def _next_n(self, kind: str) -> int:
        if kind not in F.NUMBERED:
            return 1
        used = {b.n for b in self.boxes if b.kind == kind}
        if kind != "photo":
            free = sorted(b.n for b in self.boxes if b.kind == "photo" and b.n not in used)
            if free:
                return free[0]
        return next(n for n in range(1, 999) if n not in used)

    # ---------------------------------------------------------------- 고치기
    def _remember(self):
        self.history.append([F.Box(**vars(b)) for b in self.boxes])
        del self.history[:-50]

    def undo(self):
        if self.history:
            self.boxes = self.history.pop()
            self.sel = None
            self._refresh()

    def remove(self):
        if self.sel:
            self._remember()
            self.boxes.remove(self.sel)
            self.sel = None
            self._refresh()

    def clear(self):
        if self.boxes and messagebox.askyesno(self.title, "그은 칸을 모두 지울까요?", parent=self.d):
            self._remember()
            self.boxes = []
            self.sel = None
            self._refresh()

    def nudge(self, dx, dy):
        b = self.sel
        if b:
            self._remember()
            b.x = min(self.form.w - b.w, max(0.0, round(b.x + dx * 0.5, 2)))
            b.y = min(self.form.h - b.h, max(0.0, round(b.y + dy * 0.5, 2)))
            self._refresh()

    def _set_n(self):
        b = self.sel
        try:
            n = int(self.v_n.get())
        except (tk.TclError, ValueError):
            return
        if b and b.kind in F.NUMBERED and n >= 1 and n != b.n:
            self._remember()
            b.n = n
            self._refresh()

    def _list_pick(self, _e=None):
        got = self.lst.curselection()
        if got:
            self.sel = self._order()[got[0]]
            self._refresh(keep_list=True)

    def _order(self) -> list[F.Box]:
        rank = list(F.KINDS)
        return sorted(self.boxes, key=lambda b: (b.n if b.kind in F.NUMBERED else 999, rank.index(b.kind)))

    def _refresh(self, keep_list=False):
        b = self.sel
        self.sel_lbl.configure(text=b.label() if b else "없음", fg=COLORS[b.kind] if b else "#888")
        self.spin.configure(state="normal" if b and b.kind in F.NUMBERED else "disabled")
        if b:
            self.v_n.set(b.n)
        if not keep_list:
            order = self._order()
            self.lst.delete(0, "end")
            for x in order:
                self.lst.insert("end", f"{x.label()}   {x.w:.0f}×{x.h:.0f}mm")
                self.lst.itemconfigure("end", fg=COLORS[x.kind])
            if b in order:
                self.lst.selection_set(order.index(b))
                self.lst.see(order.index(b))
        self.info.configure(text=self._summary())
        self._draw_boxes()

    def _summary(self) -> str:
        photos = sorted(b.n for b in self.boxes if b.kind == "photo")
        if not photos:
            return "사진 칸을 하나 이상 그어 주세요."
        lines = [f"사진 칸 {len(photos)}개 → 한 쪽에 사진 {len(photos)}장"]
        dup = sorted({n for n in photos if photos.count(n) > 1})
        if dup:
            lines.append(f"⚠ 사진 {', '.join(map(str, dup))} 칸이 겹칩니다. 번호를 바꿔 주세요.")
        lone = sorted({b.n for b in self.boxes if b.kind in ("caption", "no") and b.n not in photos})
        if lone:
            lines.append(f"⚠ 번호 {', '.join(map(str, lone))}의 사진 칸이 없어 그 글은 들어가지 않습니다.")
        miss = [n for n in photos if not any(b.kind == "caption" and b.n == n for b in self.boxes)]
        if miss:
            lines.append(f"설명 칸 없는 사진: {', '.join(map(str, miss))}")
        return "\n".join(lines)

    # ---------------------------------------------------------------- 저장·닫기
    def _sig(self):
        return [tuple(vars(b).values()) for b in self.boxes], self.v_name.get().strip()

    def save(self) -> bool:
        photos = [b.n for b in self.boxes if b.kind == "photo"]
        if not photos:
            messagebox.showinfo(self.title, "사진 칸을 하나 이상 그어 주세요.\n오른쪽에서 [사진]을 고르고 양식 위에서 끌어 그으면 됩니다.", parent=self.d)
            return False
        if len(set(photos)) < len(photos):
            messagebox.showinfo(self.title, "번호가 같은 사진 칸이 있습니다.\n칸을 고른 뒤 오른쪽 [번호]를 바꿔 주세요.", parent=self.d)
            return False
        name = self.v_name.get().strip() or self.form.name
        if name != self.form.name:
            if F.find(name):
                messagebox.showinfo(self.title, f"[{name}] 양식이 이미 있습니다. 다른 이름을 써 주세요.", parent=self.d)
                return False
            self.form.name = name
        # 사진 번호는 1부터 빈틈없이 (사진 1, 3 → 1, 2)
        remap = {n: k for k, n in enumerate(sorted(set(photos)), 1)}
        for b in self.boxes:
            if b.kind in F.NUMBERED and b.n in remap:
                b.n = remap[b.n]
        self.form.boxes = [F.Box(**vars(b)) for b in self.boxes]
        self.form.save()
        self.saved = self._sig()
        self.new = False
        d = self.d
        d.destroy()
        if self.done:
            self.done(self.form)
        return True

    def close(self):
        if self._sig() != self.saved:
            ans = messagebox.askyesnocancel(self.title, "고친 칸을 저장할까요?", parent=self.d)
            if ans is None:
                return
            if ans:
                self.save()
                return
        if self.new:   # 새로 넣고 한 번도 저장하지 않은 양식은 남기지 않는다
            F.delete(self.form)
        self.d.destroy()
