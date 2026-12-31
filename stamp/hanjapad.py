"""한자 넣기 창: 마우스로 그리면 닮은 한자를 보여 주고, 고르면 글자 칸에 넣는다. 한글 음으로도 찾는다."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import hanjarec

BG = "#f6f7f9"
ACCENT = "#1f5aa6"
PAD = 260        # 그리는 칸 크기
COLS, ROWS = 6, 4


class HanjaPad(tk.Toplevel):
    def __init__(self, master, target: tk.Entry, bg: str = BG):
        super().__init__(master)
        self.title("한자 넣기 - 마우스로 그리거나 음으로 찾기")
        self.configure(bg=bg, padx=12, pady=10)
        self.resizable(False, False)
        self.transient(master)
        self.target = target
        self.strokes: list[list[tuple[float, float]]] = []
        self._cur: list[tuple[float, float]] | None = None
        self._ids: list[list[int]] = []

        top = tk.Frame(self, bg=bg)
        top.pack(fill="x")
        self.where = tk.Label(top, bg=bg, fg=ACCENT, font=("Malgun Gothic", 9), anchor="w")
        self.where.pack(side="left")

        body = tk.Frame(self, bg=bg)
        body.pack(fill="both", pady=(6, 0))
        left = tk.Frame(body, bg=bg)
        left.pack(side="left", anchor="n")
        tk.Label(left, text="여기에 마우스로 한자를 쓰세요 (획 순서대로)", bg=bg, fg="#555",
                 font=("Malgun Gothic", 8)).pack(anchor="w")
        self.cv = tk.Canvas(left, width=PAD, height=PAD, bg="white", highlightthickness=1,
                            highlightbackground="#c9ccd3", cursor="pencil")
        self.cv.pack(pady=(2, 4))
        for i in (1, 2, 3):
            if i == 2:
                self.cv.create_line(PAD * i / 4, 0, PAD * i / 4, PAD, fill="#d9dde4", dash=(4, 3))
                self.cv.create_line(0, PAD * i / 4, PAD, PAD * i / 4, fill="#d9dde4", dash=(4, 3))
        self.cv.bind("<ButtonPress-1>", self._down)
        self.cv.bind("<B1-Motion>", self._move)
        self.cv.bind("<ButtonRelease-1>", self._up)
        btns = tk.Frame(left, bg=bg)
        btns.pack(fill="x")
        ttk.Button(btns, text="한 획 지우기", command=self.undo).pack(side="left")
        ttk.Button(btns, text="모두 지우기", command=self.clear).pack(side="left", padx=4)
        self.count = tk.Label(btns, text="", bg=bg, fg="#777", font=("Malgun Gothic", 8))
        self.count.pack(side="left", padx=4)

        right = tk.Frame(body, bg=bg)
        right.pack(side="left", anchor="n", padx=(12, 0))
        sr = tk.Frame(right, bg=bg)
        sr.pack(fill="x")
        tk.Label(sr, text="음으로 찾기", bg=bg, fg="#333", font=("Malgun Gothic", 9, "bold")).pack(side="left")
        self.q = tk.StringVar()
        e = ttk.Entry(sr, textvariable=self.q, width=6, font=("Malgun Gothic", 11))
        e.pack(side="left", padx=6)
        e.bind("<Return>", lambda _e: self.search())
        ttk.Button(sr, text="찾기", width=5, command=self.search).pack(side="left")
        tk.Label(sr, text="예: 철 → 哲 鐵 …", bg=bg, fg="#999", font=("Malgun Gothic", 8)).pack(side="left", padx=6)
        self.head = tk.Label(right, text="", bg=bg, fg=ACCENT, font=("Malgun Gothic", 9), anchor="w")
        self.head.pack(fill="x", pady=(8, 2))
        self.grid_f = tk.Frame(right, bg=bg)
        self.grid_f.pack(anchor="w")
        self.cells = []
        for i in range(COLS * ROWS):
            f = tk.Frame(self.grid_f, bg="white", highlightthickness=1, highlightbackground="#dcdfe5",
                         width=56, height=58, cursor="hand2")
            f.grid(row=i // COLS, column=i % COLS, padx=2, pady=2)
            f.pack_propagate(False)
            ch = tk.Label(f, text="", bg="white", fg="#111", font=("Malgun Gothic", 20))
            ch.pack(pady=(2, 0))
            rd = tk.Label(f, text="", bg="white", fg="#888", font=("Malgun Gothic", 7))
            rd.pack()
            for w in (f, ch, rd):
                w.bind("<Button-1>", lambda _e, k=i: self.pick(k))
                w.bind("<Enter>", lambda _e, w=f: w.configure(highlightbackground="#ff8a3d"))
                w.bind("<Leave>", lambda _e, w=f: w.configure(highlightbackground="#dcdfe5"))
            self.cells.append((f, ch, rd))
        self.more = tk.Label(right, text="", bg=bg, fg="#777", font=("Malgun Gothic", 8), anchor="w")
        self.more.pack(fill="x", pady=(4, 0))
        self._hits: list[str] = []
        self._page = 0
        nav = tk.Frame(right, bg=bg)
        nav.pack(fill="x")
        ttk.Button(nav, text="◀ 앞", width=6, command=lambda: self._flip(-1)).pack(side="left")
        ttk.Button(nav, text="뒤 ▶", width=6, command=lambda: self._flip(1)).pack(side="left", padx=4)
        ttk.Button(nav, text="닫기", width=6, command=self.destroy).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self.retarget(target)
        self._show([], "그리면 닮은 한자가 여기에 나옵니다. 누르면 글자 칸에 들어갑니다.")
        self.after(50, self._place)

    # ---------- 자리 ----------
    def _place(self):
        m = self.master
        self.update_idletasks()
        x = m.winfo_rootx() + 60
        y = m.winfo_rooty() + 140
        self.geometry(f"+{x}+{y}")
        self.lift()

    def retarget(self, target: tk.Entry, label: str = ""):
        self.target = target
        self.where.configure(text=f"넣을 곳: {label}" if label else "")

    # ---------- 그리기 ----------
    def _down(self, e):
        self._cur = [(e.x, e.y)]
        self._ids.append([])

    def _move(self, e):
        if self._cur is None:
            return
        x0, y0 = self._cur[-1]
        if abs(e.x - x0) + abs(e.y - y0) < 2:
            return
        self._ids[-1].append(self.cv.create_line(x0, y0, e.x, e.y, width=6, fill="#222", capstyle="round",
                                                 smooth=True))
        self._cur.append((e.x, e.y))

    def _up(self, _e):
        if self._cur is None:
            return
        if len(self._cur) == 1:  # 점 하나 (콕 찍기)
            x, y = self._cur[0]
            self._ids[-1].append(self.cv.create_oval(x - 3, y - 3, x + 3, y + 3, fill="#222", outline=""))
            self._cur.append((x + 1, y + 1))
        self.strokes.append(self._cur)
        self._cur = None
        self.recognize()

    def undo(self):
        if self.strokes:
            self.strokes.pop()
            for i in self._ids.pop():
                self.cv.delete(i)
        self.recognize()

    def clear(self):
        self.strokes.clear()
        for ids in self._ids:
            for i in ids:
                self.cv.delete(i)
        self._ids.clear()
        self.recognize()

    def recognize(self):
        n = len(self.strokes)
        self.count.configure(text=f"{n}획" if n else "")
        if not n:
            self._show([], "그리면 닮은 한자가 여기에 나옵니다. 누르면 글자 칸에 들어갑니다.")
            return
        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            hits = hanjarec.recognize(self.strokes, limit=48)
        finally:
            self.configure(cursor="")
        self._show(hits, f"그린 {n}획과 닮은 한자 (누르면 넣기)")

    def search(self):
        q = self.q.get().strip()
        if not q:
            return
        hits = hanjarec.by_reading(q[0], limit=240)
        self._show(hits, f"'{q[0]}' 음의 한자 {len(hits)}개 (자주 쓰는 한국 한자부터)" if hits
                   else f"'{q[0]}' 음의 한자를 찾지 못했습니다")

    # ---------- 고르기 ----------
    def _show(self, hits, head):
        self._hits, self._page = hits, 0
        self.head.configure(text=head)
        self._draw_page()

    def _flip(self, d):
        per = COLS * ROWS
        pages = max(1, (len(self._hits) + per - 1) // per)
        self._page = max(0, min(pages - 1, self._page + d))
        self._draw_page()

    def _draw_page(self):
        per = COLS * ROWS
        part = self._hits[self._page * per:(self._page + 1) * per]
        for i, (f, ch, rd) in enumerate(self.cells):
            c = part[i] if i < len(part) else ""
            ch.configure(text=c)
            rd.configure(text=hanjarec.reading_of(c)[:4] if c else "")
            f.configure(bg="white" if c else "#eef0f3")
            ch.configure(bg="white" if c else "#eef0f3")
            rd.configure(bg="white" if c else "#eef0f3")
        pages = max(1, (len(self._hits) + per - 1) // per)
        self.more.configure(text=f"{self._page + 1} / {pages} 쪽" if len(self._hits) > per else "")

    def pick(self, k):
        per = COLS * ROWS
        i = self._page * per + k
        if i >= len(self._hits):
            return
        ch = self._hits[i]
        t = self.target
        try:
            if t.selection_present():
                t.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        t.insert("insert", ch)
        self.head.configure(text=f"'{ch}'({hanjarec.reading_of(ch)[:1]})를 넣었습니다. 다음 글자를 그리세요.")
        self.clear_strokes_only()

    def clear_strokes_only(self):
        self.strokes.clear()
        for ids in self._ids:
            for i in ids:
                self.cv.delete(i)
        self._ids.clear()
        self.count.configure(text="")
