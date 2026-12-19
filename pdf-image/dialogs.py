"""대화상자: 글자 입력, 서명·도장 보관함, 손서명 그리기, 글자 도장, 인쇄."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageTk

import editor as E
import winpos

APP_NAME = "B급PDF"


class _Modal(tk.Toplevel):
    def __init__(self, master, title):
        super().__init__(master)
        self.title(title)
        self.transient(master)
        self.resizable(False, False)
        self.result = None
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda e: self.cancel())

    def show(self):
        self.update_idletasks()
        m = self.master
        x = m.winfo_rootx() + (m.winfo_width() - self.winfo_reqwidth()) // 2
        y = m.winfo_rooty() + (m.winfo_height() - self.winfo_reqheight()) // 3
        winpos.move(self, x, y, (m.winfo_rootx() + m.winfo_width() // 2, m.winfo_rooty() + m.winfo_height() // 2))
        self.grab_set()
        self.focus_set()
        self.wait_window(self)
        return self.result

    def cancel(self):
        self.result = None
        self.destroy()


# ---------------- 글자 입력 ----------------
class TextDialog(_Modal):
    """글자 입력 + 글꼴·정렬·크기·색. 결과: (글자, 크기, 색, 글꼴, 정렬)."""
    ALIGN_LABELS = (("left", "왼쪽"), ("center", "가운데"), ("right", "오른쪽"))

    def __init__(self, master, title="글자 넣기", text="", size=12.0, color="#000000", show_size=True,
                 font=None, align="left"):
        super().__init__(master, title)
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both", expand=True)
        # 글꼴·정렬
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text="글꼴").pack(side="left")
        try:
            self.fonts = E.list_fonts()
        except Exception:  # noqa: BLE001  (글꼴 목록을 못 읽어도 글자는 넣을 수 있게)
            self.fonts = []
        names = [n for n, _ in self.fonts] or ["기본 글꼴"]
        try:
            cur = E.font_name(font) if font else names[0]
        except Exception:  # noqa: BLE001
            cur = names[0]
        self.font_var = tk.StringVar(value=cur if cur in names else names[0])
        cb = ttk.Combobox(top, textvariable=self.font_var, values=names, width=22, state="readonly", height=20)
        cb.pack(side="left", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self._preview())
        ttk.Label(top, text="정렬").pack(side="left")
        self.align = tk.StringVar(value=align if align in E.ALIGNS else "left")
        for val, lab in self.ALIGN_LABELS:
            tk.Radiobutton(top, text=lab, value=val, variable=self.align, indicatoron=False, width=6,
                           font=("Malgun Gothic", 8), bg="#f0f1f4", selectcolor="#ffd9bf", relief="flat",
                           offrelief="flat", bd=1, cursor="hand2", command=self._preview).pack(side="left", padx=1)
        ttk.Label(f, text="넣을 글자 (Enter 줄바꿈, Ctrl+Enter 확인)").pack(anchor="w", pady=(10, 0))
        self.txt = tk.Text(f, width=44, height=5, font=("Malgun Gothic", 11), wrap="none")
        self.txt.pack(fill="both", expand=True, pady=(4, 8))
        self.txt.insert("1.0", text)
        self.txt.bind("<KeyRelease>", lambda e: self._preview())
        row = ttk.Frame(f)
        row.pack(fill="x")
        self.size = tk.StringVar(value=f"{size:g}")
        if show_size:
            ttk.Label(row, text="글자 크기(pt)").pack(side="left")
            ttk.Spinbox(row, from_=4, to=200, textvariable=self.size, width=5).pack(side="left", padx=(4, 12))
        else:
            ttk.Label(row, text="크기는 상자에 맞춰 자동", foreground="#666").pack(side="left", padx=(0, 12))
        self.color = color
        ttk.Label(row, text="색").pack(side="left")
        self.sw = tk.Label(row, width=3, bg=color, relief="solid", bd=1, cursor="hand2")
        self.sw.pack(side="left", padx=4)
        self.sw.bind("<Button-1>", self._pick)
        btns = ttk.Frame(f)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="취소", command=self.cancel).pack(side="right")
        ttk.Button(btns, text="확인", command=self.ok).pack(side="right", padx=6)
        self.txt.bind("<Control-Return>", lambda e: (self.ok(), "break")[1])
        self._preview()
        self.after(50, self.txt.focus_set)

    def _spec(self):
        name = self.font_var.get()
        return next((sp for n, sp in self.fonts if n == name), None)

    def _preview(self):
        """입력 칸에서도 고른 글꼴·정렬로 보여 준다."""
        try:
            name = self.font_var.get()
            self.txt.configure(font=(name if name != "기본 글꼴" else "Malgun Gothic", 12), fg=self.color)
        except tk.TclError:
            pass
        self.txt.tag_configure("al", justify=self.align.get())
        self.txt.tag_add("al", "1.0", "end")

    def _pick(self, _e=None):
        c = colorchooser.askcolor(self.color, parent=self)[1]
        if c:
            self.color = c
            self.sw.configure(bg=c)
            self._preview()

    def ok(self):
        text = self.txt.get("1.0", "end").rstrip("\n")
        if not text.strip():
            self.cancel()
            return
        try:
            size = max(4.0, float(self.size.get()))
        except ValueError:
            size = 12.0
        self.result = (text, size, self.color, self._spec(), self.align.get())
        self.destroy()


# ---------------- 손서명 그리기 ----------------
class DrawSignature(_Modal):
    W, H, K = 640, 260, 2  # 화면 크기, 저장 배율

    def __init__(self, master):
        super().__init__(master, "손서명 그리기")
        f = ttk.Frame(self, padding=12)
        f.pack()
        ttk.Label(f, text="아래 칸에 마우스(또는 펜)로 서명하세요.").pack(anchor="w")
        self.cv = tk.Canvas(f, width=self.W, height=self.H, bg="white", highlightthickness=1,
                            highlightbackground="#999", cursor="pencil")
        self.cv.pack(pady=6)
        self.cv.create_line(30, self.H - 50, self.W - 30, self.H - 50, fill="#ddd", dash=(4, 4))
        row = ttk.Frame(f)
        row.pack(fill="x")
        self.color = tk.StringVar(value="#111111")
        ttk.Label(row, text="색").pack(side="left")
        for name, c in (("검정", "#111111"), ("파랑", "#1a3fa8"), ("빨강", "#c01818")):
            ttk.Radiobutton(row, text=name, variable=self.color, value=c).pack(side="left", padx=2)
        ttk.Label(row, text="   굵기").pack(side="left")
        self.width = tk.IntVar(value=4)
        ttk.Spinbox(row, from_=1, to=12, textvariable=self.width, width=3).pack(side="left", padx=4)
        ttk.Button(row, text="다시 쓰기", command=self.clear).pack(side="left", padx=10)
        ttk.Button(row, text="취소", command=self.cancel).pack(side="right")
        ttk.Button(row, text="저장", command=self.ok).pack(side="right", padx=6)
        self.img = Image.new("RGBA", (self.W * self.K, self.H * self.K), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.img)
        self.last = None
        self.drawn = False
        self.cv.bind("<ButtonPress-1>", self._down)
        self.cv.bind("<B1-Motion>", self._move)
        self.cv.bind("<ButtonRelease-1>", lambda e: setattr(self, "last", None))

    def _down(self, e):
        self.last = (e.x, e.y)

    def _move(self, e):
        if self.last is None:
            self.last = (e.x, e.y)
            return
        w = self.width.get()
        c = self.color.get()
        self.cv.create_line(*self.last, e.x, e.y, fill=c, width=w, capstyle="round", smooth=True)
        k = self.K
        self.draw.line([self.last[0] * k, self.last[1] * k, e.x * k, e.y * k], fill=c, width=w * k)
        r = w * k / 2
        self.draw.ellipse([e.x * k - r, e.y * k - r, e.x * k + r, e.y * k + r], fill=c)
        self.last = (e.x, e.y)
        self.drawn = True

    def clear(self):
        self.cv.delete("all")
        self.cv.create_line(30, self.H - 50, self.W - 30, self.H - 50, fill="#ddd", dash=(4, 4))
        self.img = Image.new("RGBA", self.img.size, (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.img)
        self.drawn = False

    def ok(self):
        if not self.drawn:
            messagebox.showinfo(APP_NAME, "서명을 먼저 그려 주세요.", parent=self)
            return
        self.result = E.save_drawn_signature(self.img)
        self.destroy()


# ---------------- 글자 도장 ----------------
class TextStamp(_Modal):
    def __init__(self, master):
        super().__init__(master, "글자 도장 만들기")
        f = ttk.Frame(self, padding=12)
        f.pack()
        left = ttk.Frame(f)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="도장 글자 (이름, 상호 등)").pack(anchor="w")
        self.text = tk.StringVar(value="")
        e = ttk.Entry(left, textvariable=self.text, width=18, font=("Malgun Gothic", 12))
        e.pack(anchor="w", pady=(4, 10))
        ttk.Label(left, text="모양").pack(anchor="w")
        self.shape = tk.StringVar(value="원")
        r = ttk.Frame(left)
        r.pack(anchor="w")
        ttk.Radiobutton(r, text="원형", variable=self.shape, value="원").pack(side="left")
        ttk.Radiobutton(r, text="사각", variable=self.shape, value="사각").pack(side="left", padx=8)
        ttk.Label(left, text="색").pack(anchor="w", pady=(8, 0))
        self.color = tk.StringVar(value="#d0201b")
        r = ttk.Frame(left)
        r.pack(anchor="w")
        for name, c in (("빨강", "#d0201b"), ("파랑", "#1a3fa8"), ("검정", "#111111")):
            ttk.Radiobutton(r, text=name, variable=self.color, value=c).pack(side="left", padx=(0, 6))
        ttk.Label(left, text="1~2자 가로, 3자 세로, 4자 이상 두 줄로\n배치됩니다.", foreground="#666").pack(
            anchor="w", pady=(10, 0))
        b = ttk.Frame(left)
        b.pack(side="bottom", fill="x", pady=(12, 0))
        ttk.Button(b, text="만들기", command=self.ok).pack(side="left")
        ttk.Button(b, text="취소", command=self.cancel).pack(side="left", padx=6)
        self.prev = tk.Label(f, width=180, height=180, bg="white", relief="solid", bd=1)
        self.prev.pack(side="left", padx=(14, 0))
        self._ph = None
        for v in (self.text, self.shape, self.color):
            v.trace_add("write", lambda *a: self._preview())
        self._preview()
        self.after(50, e.focus_set)
        e.bind("<Return>", lambda ev: self.ok())

    def _render(self):
        return E.render_text_stamp(self.text.get() or "도장", self.shape.get(), self.color.get())

    def _preview(self):
        im = self._render()
        im.thumbnail((170, 170))
        bg = Image.new("RGB", (180, 180), "white")
        bg.paste(im, ((180 - im.width) // 2, (180 - im.height) // 2), im)
        self._ph = ImageTk.PhotoImage(bg)
        self.prev.configure(image=self._ph, width=180, height=180)

    def ok(self):
        if not self.text.get().strip():
            messagebox.showinfo(APP_NAME, "도장에 넣을 글자를 입력하세요.", parent=self)
            return
        self.result = E.make_text_stamp(self.text.get(), self.shape.get(), self.color.get())
        self.destroy()


# ---------------- 서명·도장 보관함 ----------------
class SignatureManager(_Modal):
    CELL = 150

    def __init__(self, master, pages=1, selected=(), scope=("cur", "")):
        super().__init__(master, "서명·도장 추가")
        self.scope = scope
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="넣을 서명이나 도장을 고르고 [페이지에 넣기]를 누르세요. "
                          "그다음 페이지에서 넣을 곳을 클릭합니다.").pack(anchor="w")
        body = ttk.Frame(f)
        body.pack(fill="both", expand=True, pady=8)
        self.cv = tk.Canvas(body, width=self.CELL * 4 + 10, height=self.CELL * 2 + 10, bg="#f3f4f6",
                            highlightthickness=1, highlightbackground="#bbb")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.cv.yview)
        self.cv.configure(yscrollcommand=sb.set)
        self.cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.cv.bind("<Button-1>", self._click)
        self.cv.bind("<Double-Button-1>", lambda e: (self._click(e), self.ok()))
        side = ttk.Frame(body, padding=(10, 0, 0, 0))
        side.pack(side="left", fill="y")
        for text, cmd, tip in (
                ("그림 불러오기", self.load_image, "스캔·촬영한 도장/서명\n(흰 배경은 투명하게)"),
                ("손서명 그리기", self.draw_sig, "마우스로 직접 서명"),
                ("글자 도장 만들기", self.text_stamp, "B급stamp 프로그램으로 만들기\n(다 만들면 여기에 바로 보입니다)"),
                ("삭제", self.delete, "고른 서명을 보관함에서 삭제")):
            ttk.Button(side, text=text, command=cmd, width=16).pack(fill="x")
            ttk.Label(side, text=tip, foreground="#666", font=("Malgun Gothic", 8)).pack(anchor="w", pady=(0, 8))
        self.white = tk.BooleanVar(value=True)
        ttk.Checkbutton(side, text="흰 배경 투명하게", variable=self.white).pack(anchor="w")
        szf = ttk.Frame(f)
        szf.pack(fill="x", pady=(0, 8))
        self.sz = StampSize(szf)
        self.sz.pack(side="left")
        ttk.Label(szf, text="  (한 번 정한 크기는 기억합니다. 페이지마다 클릭하면 같은 크기로 계속 들어갑니다)",
                  foreground="#666", font=("Malgun Gothic", 8)).pack(side="left")
        self.pscope = PageScope(f, pages, selected, scope)
        self.pscope.pack(fill="x", pady=(0, 8))
        btns = ttk.Frame(f)
        btns.pack(fill="x")
        ttk.Label(btns, text=f"보관 위치: {E.data_dir()}", foreground="#888",
                  font=("Malgun Gothic", 8)).pack(side="left")
        self.status = ttk.Label(f, text="", foreground="#1f5aa6", font=("Malgun Gothic", 8))
        self.status.pack(anchor="w", before=btns)
        ttk.Button(btns, text="닫기", command=self.cancel).pack(side="right")
        ttk.Button(btns, text="페이지에 넣기", command=self.ok).pack(side="right", padx=6)
        self.items: list[Path] = []
        self.sel: Path | None = None
        self._imgs = []
        self.refresh()

    def refresh(self, select: Path | None = None):
        self.cv.delete("all")
        self._imgs.clear()
        self.items = E.list_signatures()
        if select is not None:
            self.sel = select
        if self.sel not in self.items:
            self.sel = self.items[0] if self.items else None
        if not self.items:
            self.cv.create_text(self.CELL * 2, self.CELL, fill="#777", justify="center",
                                text="저장된 서명·도장이 없습니다.\n오른쪽 단추로 만들어 주세요.")
        C = self.CELL
        for i, p in enumerate(self.items):
            r, c = divmod(i, 4)
            x, y = 5 + c * C, 5 + r * C
            try:
                im = Image.open(p).convert("RGBA")
                im.thumbnail((C - 24, C - 40))
                bg = Image.new("RGB", (C - 12, C - 30), "white")
                bg.paste(im, ((bg.width - im.width) // 2, (bg.height - im.height) // 2), im)
                ph = ImageTk.PhotoImage(bg)
                self._imgs.append(ph)
                self.cv.create_image(x + 6, y + 6, image=ph, anchor="nw")
            except Exception:
                pass
            self.cv.create_text(x + C / 2, y + C - 14, text=p.stem, fill="#333", font=("Malgun Gothic", 8))
            if p == self.sel:
                self.cv.create_rectangle(x + 2, y + 2, x + C - 2, y + C - 2, outline="#1f5aa6", width=3)
        rows = (len(self.items) + 3) // 4
        self.cv.configure(scrollregion=(0, 0, C * 4 + 10, max(rows * C + 10, C * 2)))
        self._load_size()

    def _load_size(self):
        if getattr(self, "_size_for", None) == self.sel:
            return
        self._size_for = self.sel
        if not self.sel:
            return
        try:
            with Image.open(self.sel) as im:
                aspect = im.width / max(1, im.height)
            nat = E.natural_stamp_mm(self.sel)
            w, _h = E.stamp_size_mm(self.sel)
        except Exception:  # noqa: BLE001
            return
        self.sz.set(aspect, w, nat)

    def _click(self, e):
        x, y = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        i = int((y - 5) // self.CELL) * 4 + int((x - 5) // self.CELL)
        if 0 <= i < len(self.items) and (x - 5) < self.CELL * 4:
            self.sel = self.items[i]
            self.refresh()

    def load_image(self):
        p = filedialog.askopenfilename(parent=self, title="도장·서명 그림 고르기",
                                       filetypes=[("그림 파일", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff"),
                                                  ("모든 파일", "*.*")])
        if p:
            try:
                self.refresh(E.import_signature(p, self.white.get()))
            except Exception as e:  # noqa: BLE001
                messagebox.showerror(APP_NAME, f"그림을 불러오지 못했습니다.\n{e}", parent=self)

    def draw_sig(self):
        p = DrawSignature(self).show()
        if p:
            self.refresh(p)

    def text_stamp(self):
        """B급stamp를 켠다. 설치돼 있지 않으면 받아서 설치하거나, 간단한 글자 도장을 만든다."""
        import stamplink
        exe = stamplink.find_exe()
        if exe:
            try:
                stamplink.launch(exe)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror(APP_NAME, f"B급stamp를 켜지 못했습니다.\n{e}", parent=self)
                return
            self._watch_new()
            self.status.configure(text="B급stamp가 켜졌습니다. 도장을 만들어 '보관함에 넣기'를 누르면 "
                                       "여기에 바로 나타납니다.")
            return
        ans = messagebox.askyesnocancel(
            APP_NAME, "B급stamp(도장 만들기 프로그램)가 설치되어 있지 않습니다.\n\n"
                      "[예] 지금 받아서 설치하기 (무료, 인터넷 필요)\n"
                      "[아니요] 이 창에서 간단한 글자 도장 만들기", parent=self)
        if ans is None:
            return
        if ans is False:
            p = TextStamp(self).show()
            if p:
                self.refresh(p)
            return
        self._download_stamp()

    def _watch_new(self):
        """보관함에 새 도장이 들어오면 목록을 새로 그린다 (창이 열려 있는 동안)."""
        known = {p.name for p in E.list_signatures()}

        def tick():
            if not self.winfo_exists():
                return
            now = E.list_signatures()
            new = [p for p in now if p.name not in known]
            if new:
                known.update(p.name for p in new)
                self.refresh(new[0])
                self.status.configure(text=f"B급stamp에서 '{new[0].stem}'을(를) 받았습니다.")
            self.after(1500, tick)
        self.after(1500, tick)

    def _download_stamp(self):
        import threading
        import webbrowser
        import stamplink
        self.status.configure(text="B급stamp 최신 설치 파일을 찾는 중…")
        box = {"msg": None}

        def work():
            try:
                rel = stamplink.latest_release()
                if not rel:
                    box["msg"] = ("err", "받을 수 있는 B급stamp 설치 파일을 찾지 못했습니다.")
                    return

                def prog(done, total):
                    if total:
                        box["msg"] = ("prog", f"B급stamp {rel.version} 받는 중… {done * 100 // total}%")
                path = stamplink.download(rel, prog)
                box["msg"] = ("done", path)
            except Exception as e:  # noqa: BLE001
                box["msg"] = ("err", f"받지 못했습니다.\n{e}")
        threading.Thread(target=work, daemon=True).start()

        def poll():
            if not self.winfo_exists():
                return
            m = box["msg"]
            if m and m[0] == "prog":
                self.status.configure(text=m[1])
            elif m and m[0] == "done":
                self.status.configure(text="설치 화면이 열립니다. 설치가 끝나면 [글자 도장 만들기]를 다시 누르세요.")
                try:
                    stamplink.run_setup(m[1])
                except Exception as e:  # noqa: BLE001
                    messagebox.showerror(APP_NAME, f"설치 프로그램을 열지 못했습니다.\n{e}", parent=self)
                self._watch_new()
                return
            elif m and m[0] == "err":
                self.status.configure(text="")
                if messagebox.askyesno(APP_NAME, m[1] + "\n\n받는 곳(웹 페이지)을 열까요?", parent=self):
                    webbrowser.open(stamplink.DOWNLOAD_PAGE)
                return
            self.after(200, poll)
        self.after(200, poll)

    def delete(self):
        if self.sel and messagebox.askyesno(APP_NAME, f"'{self.sel.stem}'을(를) 보관함에서 지울까요?", parent=self):
            try:
                self.sel.unlink()
            except Exception:
                pass
            self.sel = None
            self.refresh()

    def ok(self):
        if not self.sel:
            messagebox.showinfo(APP_NAME, "넣을 서명이나 도장을 먼저 만들거나 고르세요.", parent=self)
            return
        v = self.sz.get()
        if not v:
            messagebox.showinfo(APP_NAME, "크기는 1~1000 mm 사이 숫자로 넣어 주세요.", parent=self)
            return
        sc = self.pscope.get()
        if sc is None:
            return
        E.set_stamp_size_mm(self.sel, *v)
        self.scope = sc
        self.result = self.sel
        self.destroy()


# ---------------- 넣을 페이지 고르기 ----------------
def scope_pages(scope, count: int, cur: int, selected=()) -> list[int]:
    """('cur'|'sel'|'all'|'range', 글자) → 넣을 페이지 번호(0부터). 지금 쪽이 맨 앞."""
    mode, text = scope
    if mode == "all":
        pages = list(range(count))
    elif mode == "sel":
        pages = sorted(p for p in selected if 0 <= p < count) or [cur]
    elif mode == "range":
        from converter import parse_page_range
        pages = parse_page_range(text, count)
    else:
        pages = [cur]
    if cur in pages:
        pages.remove(cur)
        pages.insert(0, cur)
    return pages


class PageScope(ttk.Frame):
    """넣을 페이지: 지금 쪽 / 왼쪽에서 고른 쪽 / 모든 쪽 / 쪽 번호."""

    def __init__(self, master, pages=1, selected=(), scope=("cur", "")):
        super().__init__(master)
        self.count = max(1, pages)
        self.selected = sorted(selected)
        self.mode = tk.StringVar(value=scope[0] if scope else "cur")
        self.text = tk.StringVar(value=scope[1] if scope and len(scope) > 1 else "")
        ttk.Label(self, text="넣을 페이지:").pack(side="left")
        n = len(self.selected)
        for val, lab in (("cur", "지금 쪽만"), ("sel", f"고른 쪽 ({n}쪽)"),
                         ("all", f"모든 쪽 ({self.count}쪽)"), ("range", "쪽 번호")):
            ttk.Radiobutton(self, text=lab, value=val, variable=self.mode).pack(side="left", padx=(6, 0))
        self.ent = ttk.Entry(self, textvariable=self.text, width=12)
        self.ent.pack(side="left", padx=(2, 0))
        self.ent.bind("<FocusIn>", lambda e: self.mode.set("range"))
        ttk.Label(self, text=" 예: 1-3, 5", foreground="#666", font=("Malgun Gothic", 8)).pack(side="left")

    def get(self):
        m = self.mode.get()
        if m == "range":
            try:
                from converter import parse_page_range
                if not self.text.get().strip() or not parse_page_range(self.text.get(), self.count):
                    raise ValueError("쪽 번호를 넣어 주세요. 예: 1-3, 5")
            except ValueError as e:
                messagebox.showinfo(APP_NAME, str(e), parent=self)
                return None
        return (m, self.text.get().strip())


# ---------------- 서명·도장 크기 (mm) ----------------
class StampSize(ttk.Frame):
    """가로·세로 mm 입력(비율 고정) + [실제 크기]."""

    def __init__(self, master, aspect=1.0, w_mm=30.0, natural=None):
        super().__init__(master)
        self.aspect = aspect or 1.0
        self.natural = natural
        self.w = tk.StringVar(value=self._fmt(w_mm))
        self.h = tk.StringVar(value=self._fmt(w_mm / self.aspect))
        self._lock = False
        ttk.Label(self, text="크기  가로").pack(side="left")
        self.ew = ttk.Spinbox(self, from_=3, to=300, increment=1, width=6, textvariable=self.w)
        self.ew.pack(side="left", padx=(4, 2))
        ttk.Label(self, text="mm  ×  세로").pack(side="left")
        self.eh = ttk.Spinbox(self, from_=3, to=300, increment=1, width=6, textvariable=self.h)
        self.eh.pack(side="left", padx=(4, 2))
        ttk.Label(self, text="mm").pack(side="left")
        self.nat_btn = ttk.Button(self, text="실제 크기", command=self.reset, width=9)
        self.nat_btn.pack(side="left", padx=(10, 0))
        self.w.trace_add("write", lambda *_: self._sync("w"))
        self.h.trace_add("write", lambda *_: self._sync("h"))

    @staticmethod
    def _fmt(v):
        v = round(float(v), 1)
        return str(int(v)) if v == int(v) else str(v)

    @staticmethod
    def _val(var):
        try:
            v = float(var.get().replace(",", "."))
        except (ValueError, AttributeError):
            return None
        return v if 1 <= v <= 1000 else None

    def _sync(self, which):
        if self._lock:
            return
        src, dst = (self.w, self.h) if which == "w" else (self.h, self.w)
        v = self._val(src)
        if v is None:
            return
        self._lock = True
        dst.set(self._fmt(v / self.aspect if which == "w" else v * self.aspect))
        self._lock = False

    def set(self, aspect, w_mm, natural=None):
        self.aspect = aspect or 1.0
        self.natural = natural
        self._lock = True
        self.w.set(self._fmt(w_mm))
        self.h.set(self._fmt(w_mm / self.aspect))
        self._lock = False

    def reset(self):
        if self.natural:
            self.set(self.aspect, self.natural[0], self.natural)

    def get(self):
        """(가로 mm, 세로 mm) 또는 잘못된 값이면 None."""
        w = self._val(self.w)
        if w is None:
            return None
        return w, w / self.aspect


class StampSizeDialog(_Modal):
    """페이지에 넣은 서명·도장의 크기를 숫자로 고친다."""

    def __init__(self, master, w_mm, aspect, natural, pages=1):
        super().__init__(master, "서명·도장 크기")
        f = ttk.Frame(self, padding=14)
        f.pack()
        self.sz = StampSize(f, aspect, w_mm, natural)
        self.sz.pack(anchor="w")
        self.remember = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="이 크기를 기억해 다음에도 같은 크기로 넣기",
                        variable=self.remember).pack(anchor="w", pady=(10, 0))
        self.all_pages = tk.BooleanVar(value=False)
        if pages > 1:
            ttk.Checkbutton(f, text=f"모든 페이지({pages}쪽)의 같은 자리에도 넣기",
                            variable=self.all_pages).pack(anchor="w", pady=(4, 0))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(12, 0))
        ttk.Button(b, text="취소", command=self.cancel).pack(side="right")
        ttk.Button(b, text="적용", command=self.ok).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.ok())
        self.sz.ew.focus_set()
        self.sz.ew.selection_range(0, "end")

    def ok(self):
        v = self.sz.get()
        if not v:
            messagebox.showinfo(APP_NAME, "크기는 1~1000 mm 사이 숫자로 넣어 주세요.", parent=self)
            return
        self.result = (v[0], v[1], self.remember.get(), self.all_pages.get())
        self.destroy()


# ---------------- 영역 캡처 ----------------
class CaptureDialog(_Modal):
    def __init__(self, master, w_mm, h_mm, fmt, dpi):
        super().__init__(master, "영역 캡처")
        f = ttk.Frame(self, padding=14)
        f.pack()
        ttk.Label(f, text=f"고른 부분: 가로 {w_mm:.0f} × 세로 {h_mm:.0f} mm").pack(anchor="w")
        ttk.Label(f, text="어떻게 저장할까요?").pack(anchor="w", pady=(8, 6))
        b = ttk.Frame(f)
        b.pack(fill="x")
        ttk.Button(b, text=f"이미지로 저장 ({fmt}, {dpi} DPI)", command=lambda: self.done("image")).pack(fill="x")
        ttk.Button(b, text="PDF로 저장 (선·글자 그대로, 확대해도 선명)", command=lambda: self.done("pdf")).pack(
            fill="x", pady=(4, 0))
        ttk.Label(f, text="이미지 형식·DPI는 [영역 캡처] 단추를 길게 눌러 바꿉니다.", foreground="#777",
                  font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 0))
        ttk.Button(f, text="취소", command=self.cancel).pack(anchor="e", pady=(8, 0))

    def done(self, kind):
        self.result = kind
        self.destroy()


class PrintDialog(_Modal):
    def __init__(self, master, printers, default, page_count, cur_page, selected, has_edits, props_cb):
        super().__init__(master, "인쇄")
        f = ttk.Frame(self, padding=14)
        f.pack()
        ttk.Label(f, text="프린터").grid(row=0, column=0, sticky="w")
        self.printer = tk.StringVar(value=default or (printers[0] if printers else ""))
        ttk.Combobox(f, textvariable=self.printer, values=printers, width=36, state="readonly").grid(
            row=0, column=1, sticky="w", padx=6)
        ttk.Button(f, text="프린터 설정…", command=lambda: props_cb(self.printer.get())).grid(row=0, column=2)

        ttk.Label(f, text="인쇄 범위").grid(row=1, column=0, sticky="nw", pady=(10, 0))
        rf = ttk.Frame(f)
        rf.grid(row=1, column=1, columnspan=2, sticky="w", padx=6, pady=(10, 0))
        self.mode = tk.StringVar(value="all")
        ttk.Radiobutton(rf, text=f"전체 ({page_count}쪽)", variable=self.mode, value="all").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(rf, text=f"현재 쪽 ({cur_page + 1}쪽)", variable=self.mode, value="cur").grid(
            row=0, column=1, sticky="w", padx=10)
        sel_txt = f"선택한 페이지 ({len(selected)}쪽)"
        ttk.Radiobutton(rf, text=sel_txt, variable=self.mode, value="sel").grid(row=1, column=0, sticky="w")
        r2 = ttk.Frame(rf)
        r2.grid(row=1, column=1, sticky="w", padx=10)
        ttk.Radiobutton(r2, text="직접", variable=self.mode, value="range").pack(side="left")
        self.range = tk.StringVar()
        en = ttk.Entry(r2, textvariable=self.range, width=12)
        en.pack(side="left", padx=4)
        en.bind("<FocusIn>", lambda e: self.mode.set("range"))
        ttk.Label(rf, text="예) 1-3, 5", foreground="#777").grid(row=2, column=1, sticky="w", padx=10)

        ttk.Label(f, text="매수").grid(row=2, column=0, sticky="w", pady=(10, 0))
        self.copies = tk.StringVar(value="1")
        ttk.Spinbox(f, from_=1, to=99, textvariable=self.copies, width=4).grid(
            row=2, column=1, sticky="w", padx=6, pady=(10, 0))
        ttk.Label(f, text="크기").grid(row=3, column=0, sticky="w", pady=(10, 0))
        self.fit = tk.StringVar(value="맞춤")
        ff = ttk.Frame(f)
        ff.grid(row=3, column=1, columnspan=2, sticky="w", padx=6, pady=(10, 0))
        ttk.Radiobutton(ff, text="용지에 맞춤", variable=self.fit, value="맞춤").pack(side="left")
        ttk.Radiobutton(ff, text="실제 크기(100%)", variable=self.fit, value="실제 크기").pack(side="left", padx=10)
        self.gray = tk.BooleanVar(value=False)
        self.edits = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="흑백으로 인쇄", variable=self.gray).grid(row=4, column=1, sticky="w", padx=6, pady=(10, 0))
        cb = ttk.Checkbutton(f, text="편집한 내용(글자·형광펜·서명 등) 함께 인쇄", variable=self.edits)
        cb.grid(row=5, column=1, columnspan=2, sticky="w", padx=6)
        if not has_edits:
            cb.state(["disabled"])
        ttk.Label(f, text="용지 크기·양면·컬러는 [프린터 설정]에서 바꿉니다. 가로 페이지는 용지 방향에 맞춰 자동으로 돌립니다.",
                  foreground="#777", wraplength=440).grid(row=6, column=0, columnspan=3, sticky="w", pady=(10, 0))
        b = ttk.Frame(f)
        b.grid(row=7, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(b, text="인쇄", command=self.ok).pack(side="left")
        ttk.Button(b, text="취소", command=self.cancel).pack(side="left", padx=6)
        self.page_count, self.cur_page, self.selected = page_count, cur_page, selected

    def ok(self):
        import converter as cv
        m = self.mode.get()
        try:
            if m == "all":
                pages = list(range(self.page_count))
            elif m == "cur":
                pages = [self.cur_page]
            elif m == "sel":
                pages = sorted(self.selected)
            else:
                pages = cv.parse_page_range(self.range.get(), self.page_count)
            copies = max(1, int(self.copies.get()))
        except ValueError as e:
            messagebox.showwarning(APP_NAME, str(e) or "숫자를 확인하세요.", parent=self)
            return
        if not pages:
            messagebox.showwarning(APP_NAME, "인쇄할 페이지가 없습니다.", parent=self)
            return
        if not self.printer.get():
            messagebox.showwarning(APP_NAME, "프린터를 고르세요.", parent=self)
            return
        self.result = dict(printer=self.printer.get(), pages=pages, copies=copies, fit=self.fit.get(),
                           gray=self.gray.get(), edits=self.edits.get())
        self.destroy()
