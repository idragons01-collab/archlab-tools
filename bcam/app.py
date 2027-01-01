"""BCAM - 건축사무소용 화면 녹화 윈도우 프로그램 (화면)."""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import appframe
import draw
import reccore as R
import sound
import winapi
import winpos
from iconbutton import INK, IconButton, IconSet
from ui_common import (ACCENT, APP_NAME, APP_VERSION, BG, FONT_UI, GAP, INK2, LINE, LONG_PRESS_MS, MAIN_INK, ORANGE, PICK, RED, SOFT, SUB,
                       Common, app_data_dir, open_with_windows, resource_dir)

DARK = "#5b6270"     # 미리보기 바탕 (B급PDF와 같은 색)
MODES = (("screen", "screen", "전체 화면", "모니터 전체를 찍습니다. 길게 누르면 모니터 고르기"),
         ("region", "region", "영역", "끌어서 고른 곳만 찍습니다"),
         ("window", "window", "창", "고른 창을 찍습니다. 창을 옮기면 잠깐 멈췄다가 따라가서 이어 찍습니다"),
         ("camera", "camera", "카메라", "카메라만 찍습니다. 길게 누르면 카메라 고르기"),
         ("audio", "wave", "소리만", "화면 없이 소리만 MP3로 녹음합니다"))
USES = {"도면 설명": dict(quality="또렷하게", fps=15, sys=False, mic=True, spot=True),
        "현장 협의": dict(quality="보통", fps=30, sys=True, mic=True, spot=False),
        "직원 교육": dict(quality="또렷하게", fps=30, sys=True, mic=True, spot=True)}
COLORS = ("#e3261b", "#1f5fd0", "#12924a", "#ffd400", "#111111")
DEFAULTS = dict(mode="screen", sys=True, mic=True, cam=False, spot=False, quality="또렷하게", fps=30, count=3, limit=0, monitor=0,
                mic_dev="", cam_dev="", corner="오른쪽 아래", cam_size=20, denoise=True, gain=1.0, mods="Ctrl+Alt", site="", use="",
                small=25)
LOW_DISK = 700 * 1024 * 1024
LATE = 0.5  # 창이 움직인 걸 알아채기까지 걸릴 수 있는 시간(초). 이만큼은 영상에서 버린다


def sessions_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / APP_NAME / "녹화중"


def recycle(p: Path):
    """휴지통으로."""
    if sys.platform != "win32":
        p.unlink()
        return
    import ctypes
    from ctypes import wintypes as w

    class Op(ctypes.Structure):
        _fields_ = [("hwnd", w.HWND), ("func", w.UINT), ("src", w.LPCWSTR), ("dst", w.LPCWSTR), ("flags", ctypes.c_ushort),
                    ("aborted", w.BOOL), ("maps", ctypes.c_void_p), ("title", w.LPCWSTR)]
    op = Op(func=3, src=str(p) + "\0", flags=0x40 | 0x10 | 0x4 | 0x400)
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) or op.aborted:
        raise PermissionError(13, "지울 수 없습니다", str(p))


class App(Common, tk.Tk):
    def __init__(self, offer=True):
        super().__init__()
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        try:
            self.iconbitmap(str(resource_dir() / "app.ico"))
        except Exception:  # noqa: BLE001
            pass
        self.q: queue.Queue = queue.Queue()
        try:
            self.cfg = json.loads((app_data_dir() / "설정.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            self.cfg = {}
        self.v = {}
        for key, val in DEFAULTS.items():
            now = self.cfg.get(key, val)
            now = now if isinstance(now, type(val)) or (isinstance(val, float) and isinstance(now, int)) else val
            self.v[key] = {bool: tk.BooleanVar, int: tk.IntVar, float: tk.DoubleVar, str: tk.StringVar}[type(val)](self, value=now)
        self.folder = Path(self.cfg.get("folder") or winapi.video_folder() / APP_NAME)
        self.k = max(1.0, self.winfo_fpixels("1i") / 96)
        self._job = self._prog = None
        self.rec: R.Recorder | None = None
        self.phase = ""                 # "", arm(준비), rec, save
        self.busy = False               # 일시정지·이어서를 처리하는 중
        self.pen = self.spot = self.edge = self.bar = None
        self.sound = sound.Sound()
        self.cur: Path | None = None
        self.inf = R.Info()
        self.pos = self.a = self.b = 0.0
        self.files: dict[str, Path] = {}
        self._want = None
        self._frame_busy = False
        self.configure(bg=BG)
        self._style()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(50, self._poll)
        appframe.color_title(self)
        w, h = winpos.place(self, int(1080 * self.k), int(700 * self.k))
        self.minsize(min(int(820 * self.k), w), min(int(500 * self.k), h))
        self.icons = IconSet(self, style="solid")
        self._build()
        self._paint()
        self.refresh()
        self._hotkeys()
        for key in ("mode", "sys", "mic", "cam", "spot", "use"):
            self.v[key].trace_add("write", lambda *a: self._paint())
        for key in ("quality", "fps", "sys", "mic", "spot"):  # 직접 바꾸면 용도 표시를 지운다
            self.v[key].trace_add("write", lambda *a: self._use_check())
        threading.Thread(target=self._find_encoder, daemon=True).start()
        if offer:
            self.after(900, self._leftovers)
            self.after(2500, lambda: self.check_update(False))

    # ------------------------------------------------------------ 화면 틀
    def _build(self):
        self._descs = {m: d for m, _i, _n, d in MODES}
        self._descs |= {
            "sys": "컴퓨터에서 나는 소리를 함께 녹음합니다", "mic": "내 목소리를 함께 녹음합니다. 길게 누르면 마이크 고르기와 소리 확인",
            "cam": "화면 구석에 카메라 얼굴을 넣습니다. 길게 누르면 카메라와 자리 고르기",
            "spot": "마우스에 둥근 빛을 붙이고, 누르면 색이 바뀝니다",
            "cut": "아래 막대에서 고른 [여기부터]~[여기까지]만 새 파일로 남깁니다",
            "shrink": "메일이나 카톡으로 보낼 수 있게 파일을 줄입니다. 길게 누르면 크기 고르기",
            "gif": "고른 구간(60초까지)을 움직이는 그림으로 만듭니다", "note": "영상에서 소리만 MP3로 뽑습니다"}
        self._btns: dict[str, IconButton] = {}
        self._names: dict[str, tk.Label] = {}
        self._info = ""
        self._build_top()
        self._build_tools()
        _box, self.status = appframe.make_status(self)
        pw = tk.PanedWindow(self, orient="horizontal", bg=BG, sashwidth=6, bd=0, sashrelief="flat")
        pw.pack(fill="both", expand=True, padx=8)
        pw.add(self._build_left(pw), minsize=180, width=int(330 * self.k), stretch="never")
        pw.add(self._build_mid(pw), minsize=int(360 * self.k), stretch="always")
        self.bind("<Control-o>", lambda e: self.open_folder())
        self.bind("<F5>", lambda e: self.refresh())

    def _build_top(self):
        bar = tk.Frame(self, bg=BG, padx=8, pady=2)
        bar.pack(fill="x")

        def put(*a, side="left", **kw):
            f, b = self._icon_cell(bar, *a, **kw)
            f.pack(side=side, padx=3)
            return b

        def sep():
            ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=4, pady=8)
        put("open_folder", "폴더", self.open_folder, "녹화한 파일이 있는 폴더를 엽니다 (Ctrl+O)")
        self._file_btns = [put("play", "재생", self.play, "고른 파일을 재생합니다 (두 번 눌러도 됩니다)"),
                           put("rename", "이름", self.rename, "고른 파일의 이름을 바꿉니다 (F2)"),
                           put("trash", "지우기", self.delete, "고른 파일을 휴지통으로 보냅니다 (Delete)")]
        sep()
        put("shot", "화면 캡처", self.shot, "끌어서 고른 곳을 그림(PNG)으로 저장합니다. 녹화 중에는 녹화하는 화면을 저장합니다")
        put("keys", "단축키", lambda: self.pop_keys(self.key_btn), "다른 프로그램을 쓰면서도 쓸 수 있는 단축키를 보고 바꿉니다")
        self.key_btn = bar.winfo_children()[-1]
        sep()
        sf = tk.Frame(bar, bg=BG)
        sf.pack(side="left", padx=3)
        tk.Label(sf, text="현장·제목 (파일 이름 앞에 붙습니다)", bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold")).pack(anchor="w")
        e = ttk.Entry(sf, textvariable=self.v["site"], width=28, font=FONT_UI)
        e.pack(pady=(6, 0))
        self._hover("예: '익산 근생 1층 평면' 이라고 쓰면 '익산 근생 1층 평면_2027-01-01_1430.mp4' 로 저장됩니다", e)
        self.upd_btn = put("update", "업데이트", lambda: self.check_update(True), "새 버전이 있는지 봅니다", side="right")

    def _build_tools(self):
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=8, pady=(2, 4))
        v = self.v

        def flip(key):
            return lambda: v[key].set(not v[key].get())
        cell = self._tool_cell
        self._descs["rec"], self._descs["use"] = "", "하는 일을 고르면 화질과 소리를 알맞게 맞춥니다"
        cells = [(cell(bar, "rec", "rec", "녹화 시작", self.toggle_rec, MAIN_INK, self.pop_rec, main=True), False),
                 (cell(bar, "use", "purpose", "용도 ▾", lambda: self.pop_use(self._btns["use"])), False)]
        longs = {"screen": self.pop_monitor, "camera": self.pop_cam}
        for n, (m, icon, name, _d) in enumerate(MODES):
            cells.append((cell(bar, m, icon, name, lambda m=m: v["mode"].set(m), long_press=longs.get(m)), n == 0))
        cells += [(cell(bar, "sys", "speaker", "컴퓨터 소리", flip("sys")), True),
                  (cell(bar, "mic", "mic", "마이크", flip("mic"), long_press=self.pop_mic), False),
                  (cell(bar, "cam", "face", "얼굴 넣기", flip("cam"), long_press=self.pop_cam), False),
                  (cell(bar, "spot", "mouse", "마우스 강조", flip("spot")), False),
                  (cell(bar, "cut", "cut", "자르기", self.do_trim), True),
                  (cell(bar, "shrink", "shrink", "크기 줄이기", self.do_shrink, long_press=self.pop_small), False),
                  (cell(bar, "gif", "gif", "GIF", self.do_gif), False),
                  (cell(bar, "note", "note", "소리 뽑기", self.do_sound), False)]
        seps = [ttk.Separator(bar, orient="vertical") if g else None for _f, g in cells]

        def reflow(_e=None):
            width = max(bar.winfo_width(), 200)
            row_h = max(f.winfo_reqheight() for f, _g in cells) + 4
            x = y = 0
            for (f, gap), line in zip(cells, seps):
                w = f.winfo_reqwidth()
                if x and x + w + (GAP if gap else 0) > width:
                    x, y, gap = 0, y + row_h, False
                if line:
                    line.place_forget()
                    if gap:
                        line.place(x=x + GAP // 2, y=y + 6, height=row_h - 14)
                x += GAP if gap else 0
                f.place(x=x, y=y)
                x += w
            bar.configure(height=y + row_h)
        bar.bind("<Configure>", reflow)
        self._reflow = reflow
        self.update_idletasks()
        reflow()
        tk.Frame(self, bg="#dcdfe5", height=1).pack(fill="x", padx=8, pady=(0, 4))

    def _build_left(self, pw):
        f = tk.Frame(pw, bg=BG)
        h = self._head(f)
        ttk.Label(h, text="녹화한 파일", style="Head.TLabel").pack(side="left")
        b = tk.Label(h, text="저장 위치 ▾", bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold"), cursor="hand2")
        b.pack(side="right", padx=(0, 2))
        b.bind("<Button-1>", lambda e: self.pick_folder())
        self._hover("녹화한 파일을 저장할 폴더를 바꿉니다", b)
        self.where = tk.Label(f, bg=SOFT, fg=SUB, font=("Malgun Gothic", 9), anchor="w", padx=6)
        self.where.pack(fill="x", pady=(0, 4))
        box = tk.Frame(f, bg="white")
        box.pack(fill="both", expand=True)
        self.list = ttk.Treeview(box, columns=("len", "size"), selectmode="browse")
        for c, t, w, a in (("#0", "이름", 190, "w"), ("len", "길이", 52, "e"), ("size", "크기", 64, "e")):
            self.list.heading(c, text=t, anchor=a)
            self.list.column(c, width=int(w * self.k), minwidth=40, anchor=a, stretch=c == "#0")
        sb = ttk.Scrollbar(box, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.list.pack(fill="both", expand=True)
        self.list.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self.list.bind("<Double-1>", lambda e: self.play() if self.list.identify_row(e.y) else None)
        self.list.bind("<Return>", lambda e: self.play())
        self.list.bind("<Delete>", lambda e: self.delete())
        self.list.bind("<F2>", lambda e: self.rename())
        return f

    def _build_mid(self, pw):
        f = tk.Frame(pw, bg=BG)
        h = self._head(f)
        self.head = ttk.Label(h, text="미리보기", style="Head.TLabel")
        self.head.pack(side="left")
        self.tool_hint = tk.Label(h, bg=BG, fg=ACCENT, font=("Malgun Gothic", 9), anchor="e")
        self.tool_hint.pack(side="right", fill="x", expand=True, padx=(12, 0))
        low = tk.Frame(f, bg=BG)
        low.pack(fill="x", side="bottom", pady=(4, 4))
        self.view = tk.Canvas(f, bg=DARK, highlightthickness=0)
        self.view.pack(fill="both", expand=True)
        self.view.bind("<Configure>", lambda e: self._show_frame())
        self.view.bind("<Double-1>", lambda e: self.play())
        self.shown: Image.Image | None = None
        self.line = tk.Canvas(low, bg=BG, height=round(26 * self.k), highlightthickness=0, cursor="hand2")
        self.line.pack(fill="x")
        for ev in ("<ButtonPress-1>", "<B1-Motion>"):
            self.line.bind(ev, self._seek)
        self.line.bind("<Configure>", lambda e: self._draw_line())
        for key, d in (("<Left>", -1), ("<Right>", 1), ("<Shift-Left>", -0.1), ("<Shift-Right>", 0.1)):
            self.line.bind(key, lambda e, d=d: self.seek(self.pos + d))
        r = tk.Frame(low, bg=BG)
        r.pack(fill="x")
        self.t_lb = tk.Label(r, bg=BG, fg=INK2, font=("Malgun Gothic", 9, "bold"), anchor="w")
        self.t_lb.pack(side="left", padx=4)
        for text, cmd in (("전체", lambda: self.mark(all_=True)), ("여기까지", lambda: self.mark(b=self.pos)),
                          ("여기부터", lambda: self.mark(a=self.pos))):
            self._btn(r, text, cmd, small=True)
        self.cut_lb = tk.Label(r, bg=BG, fg=SUB, font=("Malgun Gothic", 9), anchor="e")
        self.cut_lb.pack(side="right", padx=8)
        return f

    def _paint(self):
        """고른 방식과 켜고 끈 것을 단추에 보인다."""
        mode = self.v["mode"].get()
        live = self.phase in ("arm", "rec", "save")
        for m, *_r in MODES:
            self._btns[m].set_active(m == mode)
        for key in ("sys", "mic", "cam", "spot"):
            off = (key == "cam" and mode in ("camera", "audio")) or (key == "spot" and mode in ("camera", "audio"))
            self._btns[key].configure(state="disabled" if off or live else "normal")
            self._btns[key].set_active(self.v[key].get() and not off)
        for m, *_r in MODES:
            self._btns[m].configure(state="disabled" if live else "normal")
        b = self._btns["rec"]
        b._ib_name = "stop" if self.phase == "rec" else "rec"
        b.configure(state="disabled" if self.phase in ("arm", "save") else "normal")
        b.set_tint(MAIN_INK)
        b.name_lb.configure(text="녹화 끝내기" if self.phase == "rec" else "녹화 시작")
        self._btns["use"].name_lb.configure(text=(self.v["use"].get() or "용도") + " ▾")
        self._descs["rec"] = ("지금 녹화를 끝내고 저장합니다" if self.phase == "rec" else
                              f"녹화를 시작합니다 ({self.v['mods'].get()}+R). 길게 누르면 화질·시작 전 세기·저절로 끝내기")
        self._reflow()
        self._file_state()

    def _file_state(self):
        p, sec = self.cur, self.inf.seconds
        ok = p is not None and not self.phase
        video = ok and p.suffix.lower() in R.VIDEO_EXT
        for b in self._file_btns:
            b.configure(state="normal" if ok else "disabled")
        for key, on in (("cut", ok and sec > 0 and p.suffix.lower() != ".gif"), ("shrink", video), ("gif", video), ("note", video and self.inf.audio)):
            self._btns[key].configure(state="normal" if on else "disabled")
            self._btns[key].name_lb.configure(fg=INK if on else "#a9aeb7")

    # ------------------------------------------------------------ 녹화한 파일
    def refresh(self, select: Path | None = None):
        self.where.configure(text=str(self.folder))
        keep = select or self.cur
        try:
            fs = [(p.stat().st_mtime, p.stat().st_size, p) for p in self.folder.iterdir()
                  if p.suffix.lower() in (*R.VIDEO_EXT, *R.AUDIO_EXT, ".gif", ".png") and not p.name.startswith(".")]
        except OSError:
            fs = []
        self.list.delete(*self.list.get_children())
        self.files = {}
        self.lens = getattr(self, "lens", {})
        todo = []
        for m, size, p in sorted(fs, reverse=True):
            got = self.lens.get((str(p), m))
            iid = self.list.insert("", "end", text=p.name, values=(R.clock(got) if got else "", R.human(size)))
            self.files[iid] = p
            if got is None and p.suffix.lower() != ".png":
                todo.append((iid, p, m))
        sel = next((i for i, p in self.files.items() if p == keep), None)
        if sel:
            self.list.selection_set(sel)
            self.list.focus(sel)
            self.list.see(sel)
        else:
            self._load(None)
        self._msg(f"파일 {len(self.files)}개" + ("" if self.files else "  ·  [녹화 시작]을 누르면 여기에 쌓입니다"))

        def measure():
            for iid, p, m in todo[:300]:
                sec = R.info(p).seconds
                self.lens[(str(p), m)] = sec
                self.q.put(("call", lambda i=iid, s=sec: self.list.exists(i) and self.list.set(i, "len", R.clock(s) if s else "")))
        if todo:
            threading.Thread(target=measure, daemon=True).start()

    def _picked(self):
        sel = self.list.selection()
        p = self.files.get(sel[0]) if sel else None
        if p != self.cur or p is None:
            self._load(p)

    def _load(self, p: Path | None):
        self.cur, self.inf, self.shown = p, R.Info(), None
        self.pos = self.a = self.b = 0.0
        self._info = ""
        self.head.configure(text="미리보기" + (f" · {p.name}" if p else ""))
        self._tell("")
        self._file_state()
        self._show_frame()
        self._draw_line()
        if not p:
            return

        def go():
            i = R.info(p)
            self.q.put(("call", lambda: self._loaded(p, i)))
        threading.Thread(target=go, daemon=True).start()

    def _loaded(self, p, i):
        if p != self.cur:
            return
        self.inf, self.b = i, i.seconds
        bits = [f"{i.w}×{i.h}"] if i.w else []
        bits += [f"초당 {round(i.fps)}장"] if i.fps and p.suffix.lower() in R.VIDEO_EXT else []
        bits += ["소리 있음" if i.audio else "소리 없음"] if p.suffix.lower() in R.VIDEO_EXT else []
        self._info = "  ·  ".join(bits)
        self._tell("")
        self._file_state()
        self.seek(0)

    def seek(self, t: float):
        self.pos = max(0.0, min(t, max(0.0, self.inf.seconds - 0.05)))
        self._draw_line()
        if self.cur and self.cur.suffix.lower() not in R.AUDIO_EXT:
            self._want = (self.cur, self.pos)
            self._next_frame()

    def _next_frame(self):
        """장면은 뒤에서 꺼내고, 그새 자리가 바뀌었으면 마지막 자리만 다시 꺼낸다."""
        if self._frame_busy or not self._want:
            return
        (p, t), self._want, self._frame_busy = self._want, None, True

        def go():
            im = R.frame(p, t)

            def put():
                self._frame_busy = False
                if p == self.cur and im:
                    self.shown = im
                    self._show_frame()
                self._next_frame()
            self.q.put(("call", put))
        threading.Thread(target=go, daemon=True).start()

    def _show_frame(self):
        c = self.view
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if self.shown and w > 40 and h > 40:
            im = self.shown
            z = min((w - 24) / im.width, (h - 24) / im.height, 1.0)
            self._ph = ImageTk.PhotoImage(im.resize((max(1, round(im.width * z)), max(1, round(im.height * z))), Image.LANCZOS))
            c.create_image(w / 2, h / 2, image=self._ph)
            return
        mods = self.v["mods"].get()
        text = ("소리 파일입니다. 두 번 누르면 재생합니다" if self.cur and self.cur.suffix.lower() in R.AUDIO_EXT else "" if self.cur else
                f"위에서 찍을 것을 고르고 [녹화 시작]을 누르세요\n\n시작·끝내기  {mods}+R\n일시정지  {mods}+P\n그리기  {mods}+D")
        c.create_text(w / 2, h / 2, text=text, fill="#dfe3ea", font=("Malgun Gothic", 11), justify="center")

    def _seek(self, e):
        if self.inf.seconds:
            self.line.focus_set()
            m = 10
            self.seek((e.x - m) / max(1, self.line.winfo_width() - 2 * m) * self.inf.seconds)

    def _draw_line(self):
        c, sec = self.line, self.inf.seconds
        c.delete("all")
        w, h, m = c.winfo_width(), c.winfo_height(), 10
        x = lambda t: m + (w - 2 * m) * (t / sec if sec else 0)  # noqa: E731
        y = h / 2
        c.create_line(m, y, w - m, y, fill="#cfd5de", width=6, capstyle="round")
        if sec:
            c.create_line(x(self.a), y, max(x(self.a) + 1, x(self.b)), y, fill=PICK, width=6, capstyle="round")
            if self.a > 0 or self.b < sec:
                for t in (self.a, self.b):
                    c.create_line(x(t), y - 10, x(t), y + 10, fill=ORANGE, width=3)
            r = 7 * self.k
            c.create_oval(x(self.pos) - r, y - r, x(self.pos) + r, y + r, fill="white", outline=PICK, width=2)
        part = self.a > 0 or self.b < sec
        self.t_lb.configure(text=f"{R.clock(self.pos)} / {R.clock(sec)}" if sec else "")
        self.cut_lb.configure(text=f"고른 구간 {R.clock(self.a)} ~ {R.clock(self.b)} ({self.b - self.a:.1f}초)" if sec and part else "")

    def mark(self, a=None, b=None, all_=False):
        if all_:
            self.a, self.b = 0.0, self.inf.seconds
        if a is not None:
            self.a = a
            self.b = self.b if self.b > a else self.inf.seconds
        if b is not None and b > 0:
            self.b = b
            self.a = self.a if self.a < b else 0.0
        self._draw_line()

    def play(self):
        if self.cur and not self.phase:
            try:
                open_with_windows(self.cur)
            except OSError as e:
                self._msg(f"열 수 없습니다: {e}")

    def open_folder(self):
        if self.cur and self.cur.exists():
            self._reveal(self.cur)
        else:
            self.folder.mkdir(parents=True, exist_ok=True)
            open_with_windows(self.folder)

    def pick_folder(self):
        d = filedialog.askdirectory(parent=self, title="녹화한 파일을 저장할 폴더", initialdir=str(self.folder if self.folder.is_dir() else ""))
        if d:
            self.folder = Path(d)
            self.cfg["folder"] = d
            self._save()
            self.refresh()

    def rename(self):
        p = self.cur
        if not p or self.phase:
            return
        d, body, foot = self._dialog("이름 바꾸기", 430, 110)
        v = tk.StringVar(value=p.stem)
        e = ttk.Entry(body, textvariable=v, font=FONT_UI)
        e.pack(fill="x")
        e.select_range(0, "end")

        def ok(_e=None):
            name = clean_name(v.get())
            to = p.with_name(name + p.suffix)
            if name and to != p:
                try:
                    if to.exists():
                        raise OSError(f"같은 이름이 있습니다: {to.name}")
                    p.rename(to)
                except OSError as x:
                    self._msg(f"이름을 바꾸지 못했습니다. 재생 중이면 닫아 주세요. ({x.strerror or x})")
                    to = p
                d.destroy()
                self.refresh(to)
            else:
                d.destroy()
        self._btn(foot, "바꾸기", ok, primary=True)
        self._btn(foot, "취소", d.destroy)
        d.bind("<Return>", ok)
        d.after(60, lambda: e.winfo_exists() and e.focus_force())
        d.v, d.ok = v, ok
        self._choice = d

    def delete(self):
        p = self.cur
        if p and not self.phase and messagebox.askyesno(APP_NAME, f"휴지통으로 보낼까요?\n\n{p.name}", parent=self):
            try:
                recycle(p)
            except OSError as e:
                self._msg(f"지우지 못했습니다. 재생 중이면 닫아 주세요. ({e.strerror})")
            self.cur = None
            self.refresh()

    # ---- 녹화한 다음
    def _after_make(self, text):
        def done(p: Path):
            self.refresh(p)
            self._msg(f"{text}: {p.name}  ({R.human(p.stat().st_size)})")
        return done

    def do_trim(self):
        p, a, b = self.cur, self.a, self.b
        if a <= 0 and b >= self.inf.seconds:
            messagebox.showinfo(APP_NAME, "아래 막대에서 장면을 찾아 [여기부터]와 [여기까지]를 누른 다음 [자르기]를 눌러 주세요.", parent=self)
            return
        self.run("자르기", p.name, lambda job: R.trim(p, a, b, job), self._after_make("잘랐습니다"))

    def do_shrink(self):
        p, mb = self.cur, self.v["small"].get()
        self.run("크기 줄이기", f"{p.name} → {mb}MB", lambda job: R.shrink(p, mb, job), self._after_make("줄였습니다"))

    def do_gif(self):
        p, a, b = self.cur, self.a, self.b
        self.run("GIF 만들기", p.name, lambda job: R.gif(p, a, b, job), self._after_make("만들었습니다"))

    def do_sound(self):
        p = self.cur
        self.run("소리 뽑기", p.name, lambda job: R.sound_only(p, job), self._after_make("뽑았습니다"))

    def _finish(self):
        """공통 창 부품이 일을 마치거나 실패했을 때 부른다."""
        if self.phase == "save":
            self._idle()

    # ------------------------------------------------------------ 길게 누르면 뜨는 설정
    def _row(self, body, label, key, values, width=6, cols=4, labels=None):
        r = self._label_row(body, label)
        self._choices(r, self.v[key], values, width, cols, labels)

    def pop_rec(self, btn):
        if self.phase:
            return
        _p, body, place = self._popup(btn, "녹화 설정")
        self._row(body, "화질", "quality", R.QUALITY, 8, 3)
        self._row(body, "초당 장면", "fps", (15, 30, 60), 8, 3, ("15 (도면)", "30 (보통)", "60 (부드럽게)"))
        self._row(body, "시작 전 세기", "count", (0, 3, 5), 8, 3, ("안 셈", "3초", "5초"))
        self._row(body, "저절로 끝", "limit", (0, 10, 30, 60), 6, 4, ("안 끝냄", "10분", "30분", "60분"))
        self._hint(body, f"압축: {self._enc_name()}", pady=(6, 0))
        place()

    def _enc_name(self):
        return {"h264_nvenc": "엔비디아 그래픽 카드", "h264_qsv": "인텔 그래픽", "h264_amf": "AMD 그래픽 카드", "libx264": "CPU"}.get(
            self.cfg.get("encoder"), "확인하는 중")

    def pop_use(self, btn):
        if self.phase:
            return
        pop, body, place = self._popup(btn, "무엇을 찍나요?")
        for name, o in USES.items():
            on = name == self.v["use"].get()
            f = tk.Frame(body, bg=SOFT if on else "white", cursor="hand2", padx=8, pady=4)
            f.pack(fill="x", pady=1)
            a = tk.Label(f, text=name, bg=f["bg"], fg=INK2, font=("Malgun Gothic", 10, "bold"), width=9, anchor="w")
            a.pack(side="left")
            say = f"{o['quality']} · 초당 {o['fps']}장 · " + " + ".join((["컴퓨터 소리"] if o["sys"] else []) + ["마이크"]) + (" · 마우스 강조" if o["spot"] else "")
            b = tk.Label(f, text=say, bg=f["bg"], fg=SUB, font=("Malgun Gothic", 9), anchor="w")
            b.pack(side="left")
            for w in (f, a, b):
                w.bind("<Button-1>", lambda e, n=name: (pop.destroy(), self.set_use(n)))
        place()

    def set_use(self, name):
        self._using = True
        for key, val in USES[name].items():
            self.v[key].set(val)
        self._using = False
        self.v["use"].set(name)
        self._msg(f"'{name}'에 맞췄습니다")

    def _use_check(self):
        if not getattr(self, "_using", False) and self.v["use"].get():
            if any(self.v[k].get() != x for k, x in USES.get(self.v["use"].get(), {}).items()):
                self.v["use"].set("")

    def pop_monitor(self, btn):
        if self.phase:
            return
        _p, body, place = self._popup(btn, "어느 모니터를 찍을까요?")
        ms = winapi.monitors()
        vals = (0, *range(1, len(ms) + 1)) + ((-1,) if len(ms) > 1 else ())
        names = ("이 창이 있는 모니터", *(f"{m.name}  {m.rect[2]}×{m.rect[3]}" for m in ms)) + (("모니터 모두",) if len(ms) > 1 else ())
        self._choices(body, self.v["monitor"], vals, 26, 1, names)
        place()

    def pop_mic(self, btn):
        if self.phase:
            return
        pop, body, place = self._popup(btn, "마이크")
        names = self.sound.mics()
        if names:
            self._choices(body, self.v["mic_dev"], ("", *names), 44, 1, ("윈도우 기본 마이크", *names))
        else:
            self._hint(body, "마이크를 찾지 못했습니다. 꽂고 다시 열어 주세요")
        r = self._label_row(body, "소리 확인")
        m = tk.Canvas(r, width=round(220 * self.k), height=round(12 * self.k), bg="#e6eaf0", highlightthickness=0)
        m.pack(side="left")
        say = tk.Label(r, text="말해 보세요", bg="white", fg=SUB, font=("Malgun Gothic", 9))
        say.pack(side="left", padx=6)
        self._row(body, "크기", "gain", (1.0, 1.5, 2.5), 8, 3, ("그대로", "크게", "아주 크게"))
        self._row(body, "잡음", "denoise", (True, False), 8, 2, ("줄이기", "그대로"))
        place()
        st = {"t": None, "dev": None}

        def shut():
            if st["t"]:
                st["t"].close_device()
                st["t"] = None

        def tick():
            if not pop.winfo_exists():
                shut()
                return
            if st["dev"] != self.v["mic_dev"].get():
                shut()
                st["dev"] = self.v["mic_dev"].get()
                try:
                    st["t"] = self.sound.open("mic", st["dev"])
                except R.RecError:
                    say.configure(text="열 수 없습니다", fg=RED)
            if st["t"]:
                lv = min(1.0, st["t"].level * self.v["gain"].get()) ** 0.5
                m.delete("all")
                m.create_rectangle(0, 0, lv * m.winfo_width(), m.winfo_height(), fill="#18a05c" if lv < 0.95 else RED, width=0)
                st["t"].level *= 0.85
            pop.after(60, tick)
        if names:
            pop.after(80, tick)

    def pop_cam(self, btn):
        if self.phase:
            return
        pop, body, place = self._popup(btn, "카메라")
        slot = tk.Frame(body, bg="white")
        slot.pack(anchor="w")
        self._hint(slot, "카메라를 찾는 중…")
        self._row(body, "얼굴 자리", "corner", tuple(R.CORNERS), 9, 2)
        self._row(body, "얼굴 크기", "cam_size", (14, 20, 28), 8, 3, ("작게", "보통", "크게"))
        place()

        def show(names):
            if not pop.winfo_exists():
                return
            for w in slot.winfo_children():
                w.destroy()
            if names:
                if self.v["cam_dev"].get() not in names:
                    self.v["cam_dev"].set(names[0])
                self._choices(slot, self.v["cam_dev"], names, 40, 1)
            else:
                self._hint(slot, "카메라를 찾지 못했습니다. 꽂고 다시 열어 주세요")

        def go():
            n = R.cameras()
            self.q.put(("call", lambda: show(n)))
        threading.Thread(target=go, daemon=True).start()

    def pop_small(self, btn):
        _p, body, place = self._popup(btn, "몇 MB 안으로 줄일까요?")
        self._choices(body, self.v["small"], (25, 100, 300), 12, 3, ("25MB 메일", "100MB", "300MB 카톡"))
        r = self._label_row(body, "직접")
        sp = ttk.Spinbox(r, from_=5, to=5000, increment=5, width=7, font=FONT_UI)
        sp.set(self.v["small"].get())
        sp.pack(side="left")
        tk.Label(r, text="MB", bg="white", fg=SUB, font=("Malgun Gothic", 9)).pack(side="left", padx=4)

        def use(_e=None):
            if sp.get().isdigit() and int(sp.get()) >= 1:
                self.v["small"].set(int(sp.get()))
        sp.configure(command=use)
        sp.bind("<KeyRelease>", use)
        place()

    def pop_keys(self, btn):
        _p, body, place = self._popup(btn, "단축키 (다른 프로그램을 쓰는 중에도 됩니다)")
        lbs = []
        for key, (ch, name) in winapi.KEYS.items():
            r = self._label_row(body, "")
            r.winfo_children()[0].destroy()
            lb = tk.Label(r, bg="white", fg=PICK, font=("Malgun Gothic", 9, "bold"), width=18, anchor="w")
            lb.pack(side="left")
            tk.Label(r, text=name, bg="white", fg=INK2, font=("Malgun Gothic", 9)).pack(side="left")
            lbs.append((lb, ch))
        self._hint(body, "다른 프로그램과 겹치면 앞 글쇠를 바꾸세요", pady=(8, 2))
        self._choices(body, self.v["mods"], tuple(winapi.MODS), 14, 3)
        bad = self._hint(body, "", pady=(4, 0))
        bad.configure(fg=RED)

        def paint(*_a):
            if not bad.winfo_exists():
                return
            for lb, ch in lbs:
                lb.configure(text=f"{self.v['mods'].get()}+{ch}")
            if self.hot.mods != self.v["mods"].get():
                self._hotkeys()
            bad.configure(text="다른 프로그램이 이미 쓰고 있습니다: " + ", ".join(self.hot.failed) if self.hot.failed else "")
        tid = self.v["mods"].trace_add("write", paint)
        bad.bind("<Destroy>", lambda e: self.v["mods"].trace_remove("write", tid))
        paint()
        place()

    def _hotkeys(self):
        if getattr(self, "hot", None):
            self.hot.close()
            time.sleep(0.05)
        self.hot = winapi.Hotkeys(lambda n: self.q.put(("call", lambda: self._key(n))), self.v["mods"].get())
        if self.hot.failed:
            self._msg("다른 프로그램이 쓰는 단축키가 있습니다: " + ", ".join(self.hot.failed) + "  ·  [단축키]에서 바꿀 수 있습니다")
        self._paint()
        self._show_frame()

    def _key(self, name):
        if name == "rec":
            self.toggle_rec()
        elif name == "pause":
            self.toggle_pause()
        elif name == "draw":
            self.toggle_draw()
        elif name == "shot":
            self.shot()

    # ------------------------------------------------------------ 녹화
    def _find_encoder(self):
        if self.cfg.get("encoder") and self.cfg.get("enc_ver") == APP_VERSION:
            return
        enc = R.find_encoder()

        def put():
            self.cfg.update(encoder=enc, enc_ver=APP_VERSION)
            self._save()
        self.q.put(("call", put))

    def toggle_rec(self):
        if self.phase == "rec":
            self.stop_rec()
        elif not self.phase and not self._job:
            self.start_rec()

    def _here(self, mons) -> winapi.Monitor:
        x, y = self.winfo_rootx() + self.winfo_width() // 2, self.winfo_rooty() + 20
        return next((m for m in mons if winapi.clip((x, y, 1, 1), m.rect)[2]), mons[0])

    def _target(self, mons) -> tuple | None:
        """찍을 자리. 취소하면 None."""
        mode, area = self.v["mode"].get(), winapi.whole(mons)
        self.target, self._moving = 0, None  # 찍는 창, 그 창이 움직여 기다리는 중이면 [자리, 그 자리에 온 시각]
        if mode == "region":
            self.withdraw()
            self.update()
            last = self.cfg.get("region")
            last = last if last and winapi.clip(tuple(last), area) == tuple(last) else None
            try:
                r = draw.pick_region(self, area, self.k, last)
            finally:
                self.deiconify()
            if r:
                self.cfg["region"] = list(r)
            return r
        if mode == "window":
            h = self._ask_window()
            if not h:
                return None
            winapi.raise_window(h)
            self.update()
            time.sleep(0.35)  # 작게 줄였던 창이 펴질 때까지
            r, self.target = winapi.window_rect(h), h
            return winapi.clip(r, area) if r else None
        if mode == "screen":
            n = self.v["monitor"].get()
            return area if n == -1 else mons[n - 1].rect if 0 < n <= len(mons) else self._here(mons).rect
        return 0, 0, 0, 0

    def _ask_window(self) -> int | None:
        ws = winapi.windows({winapi.hwnd(self)})
        if not ws:
            messagebox.showinfo(APP_NAME, "찍을 창이 없습니다. 창을 먼저 열어 주세요.", parent=self)
            return None
        d, body, foot = self._dialog("어느 창을 찍을까요?", 560, 380)
        lb = tk.Listbox(body, font=FONT_UI, activestyle="none", selectbackground=PICK, selectforeground="white", relief="flat",
                        highlightthickness=1, highlightbackground=LINE)
        lb.pack(fill="both", expand=True)
        for _h, name in ws:
            lb.insert("end", "  " + name)
        lb.selection_set(0)
        got = []

        def ok(_e=None):
            if lb.curselection():
                got.append(ws[lb.curselection()[0]][0])
                d.destroy()
        lb.bind("<Double-1>", ok)
        d.bind("<Return>", ok)
        self._btn(foot, "이 창 찍기", ok, primary=True)
        self._btn(foot, "취소", d.destroy)
        d.after(60, lambda: lb.winfo_exists() and lb.focus_force())
        self._wait(d)
        return got[0] if got else None

    def _open_tracks(self, mode) -> list | None:
        tracks = []
        for kind, on in (("sys", self.v["sys"].get()), ("mic", self.v["mic"].get())):
            if not on:
                continue
            try:
                tracks.append(self.sound.open(kind, self.v["mic_dev"].get() if kind == "mic" else ""))
            except R.RecError as e:
                other = mode != "audio" or tracks
                if not other:
                    continue
                if not self.choose("소리를 쓸 수 없습니다", f"{e}\n\n이 소리 없이 녹화할까요?", [("없이 녹화하기", "go")]):
                    for t in tracks:
                        t.close_device()
                    return None
        return tracks

    def start_rec(self):
        mode = self.v["mode"].get()
        self._set_phase("arm")
        tracks = []
        try:
            for d in (sessions_dir(), self.folder):
                d.mkdir(parents=True, exist_ok=True)
                if shutil.disk_usage(d).free < LOW_DISK * 2:
                    raise R.RecError(f"디스크에 빈 곳이 거의 없습니다. 비우고 다시 해 주세요.\n{d}")
            cam = self.v["cam_dev"].get()
            if (mode == "camera" or (self.v["cam"].get() and mode != "audio")) and not os.environ.get("BCAM_FAKE_CAMERA"):
                have = R.cameras()
                if not have:
                    raise R.RecError("카메라를 찾지 못했습니다. 카메라를 꽂거나 [얼굴 넣기]를 꺼 주세요.")
                cam = cam if cam in have else have[0]
            mons = winapi.monitors()
            rect = self._target(mons)
            if not rect:
                self._idle()
                return
            tracks = self._open_tracks(mode)
            if tracks is None:
                self._idle()
                return
            o = R.Options(mode=mode, rect=rect, fps=self.v["fps"].get(), quality=self.v["quality"].get(),
                          encoder=self.cfg.get("encoder") or "libx264", camera=(cam or "가짜") if mode == "camera" or self.v["cam"].get() and
                          mode != "audio" else "", cam_corner=self.v["corner"].get(), cam_size=self.v["cam_size"].get(),
                          denoise=self.v["denoise"].get(), mic_gain=self.v["gain"].get())
            x, y, w, h = o.rect
            o.output = winapi.output_for((x, y, w // 2 * 2, h // 2 * 2), mons) if w else None
            self.rec = R.Recorder(sessions_dir(), o, tracks)
        except Exception as e:  # noqa: BLE001
            for t in tracks or ():
                t.close_device()
            self._idle()
            if not isinstance(e, (R.RecError, OSError)):
                raise
            self._fail(e)
            return
        self.area = rect if rect[2] else self._here(mons).rect
        self.iconify()
        if mode in ("region", "window"):
            self.edge = draw.Edge(self, rect, "#8d96a5")
        sec = self.v["count"].get()
        if sec:
            self._cancel = draw.countdown(self, self.area, sec, self.k, self._go, self._cancel_arm)
        else:
            self._go()

    def _cancel_arm(self):
        rec, self.rec = self.rec, None
        rec.close()
        shutil.rmtree(rec.dir, ignore_errors=True)
        self._idle()
        self._msg("녹화를 취소했습니다")

    def _bg(self, work, done):
        """녹화 기계를 다루는 일은 뒤에서. 끝나면 done(오류 또는 None)."""
        self.busy = True

        def go():
            err = None
            try:
                work()
            except Exception as e:  # noqa: BLE001
                err = e

            def put():
                self.busy = False
                done(err)
            self.q.put(("call", put))
        threading.Thread(target=go, daemon=True).start()

    def _go(self):
        def done(err):
            if err:
                self.rec = None
                self._idle()
                self._fail(err)
                return
            self._set_phase("rec")
            if self.edge:
                self.edge.paint("#e3261b")
            if self.v["spot"].get() and self.rec.opt.mode not in ("camera", "audio"):
                self.spot = draw.Spot(self, self.k)
            self.bar = Bar(self)
            self._loud = {t.name: 0.0 for t in self.rec.tracks}
            self._ears = self._ears_now(self.rec)
            winapi.keep_awake(True)
            self._tick()
        self._bg(self.rec.start, done)

    def _tick(self):
        rec = self.rec
        if self.phase != "rec" or not rec:
            return
        self.bar.show(rec)
        self.title(f"● {R.clock(rec.seconds())} 녹화 중 - {APP_NAME}" if rec.state == "rec" else f"{R.clock(rec.seconds())} 일시정지 - {APP_NAME}")
        for t in rec.tracks:
            self._loud[t.name] = max(self._loud[t.name], t.level)
        if not self.busy:
            n = self._n = getattr(self, "_n", 0) + 1
            limit = self.v["limit"].get() * 60
            if self.target and self._follow(rec):
                pass
            elif rec.broken():
                self.bar.warn("화면이 바뀌어 다시 잇는 중입니다")
                self._bg(rec.mend, lambda err: self.stop_rec(str(err)) if err else self.bar and self.bar.warn(""))
            elif limit and rec.seconds() >= limit:
                self.stop_rec("정한 시간이 되어 녹화를 마쳤습니다")
                return
            elif n % 20 == 0 and min(shutil.disk_usage(d).free for d in (rec.dir, self.folder)) < LOW_DISK + rec.size():
                self.stop_rec("디스크에 빈 곳이 없어 녹화를 마쳤습니다")
                return
            elif n % 20 == 10 and rec.tracks and self._ears_check(rec, n):
                pass
            elif n % 10 == 0:
                mic = next((t for t in rec.tracks if t.name == "mic"), None)
                dead = [t for t in rec.tracks if not t.alive()]
                over = winapi.covering(self.target, self.area) if self.target and rec.state == "rec" else ""
                if over:
                    self.bar.warn(f"다른 창이 위에 있어 같이 찍힙니다: {over[:24]}")
                elif dead:
                    self.bar.warn(("마이크" if dead[0].name == "mic" else "컴퓨터 소리") + " 연결이 끊겼습니다")
                else:
                    self.bar.warn("마이크 소리가 안 들어옵니다" if mic and rec.seconds() > 6 and self._loud["mic"] < 0.004 else "", keep=True)
        self.after(150, self._tick)

    def _ears_now(self, rec) -> tuple:
        """지금 쓰는 소리 장치. 직접 고른 마이크는 기본 장치가 바뀌어도 상관없다."""
        try:
            out, mic = winapi.sound_ids()
        except Exception:  # noqa: BLE001
            return "", ""
        have = {t.name for t in rec.tracks}
        return out if "sys" in have else "", mic if "mic" in have and not self.v["mic_dev"].get() else ""

    def _ears_check(self, rec, n) -> bool:
        """이어폰을 꽂거나 빼면 소리가 조용히 사라진다. 새 장치로 바꿔 잇는다."""
        now = self._ears_now(rec)
        if now == self._ears and (all(t.alive() for t in rec.tracks) or n % 40 != 10):
            return False
        self._ears = now

        def done(_err):
            if self.bar and all(t.alive() for t in rec.tracks):
                self.bar.warn("소리 장치가 바뀌어 새 장치로 이었습니다", ok=True)
        dev = self.v["mic_dev"].get()
        self._bg(lambda: self.sound.reopen(rec.tracks, dev), done)
        return True

    def _follow(self, rec) -> bool:
        """찍는 창을 따라간다. 창이 움직이면 멈추고(움직인 사이 찍힌 것은 버림), 자리를 잡으면 그 자리에서 이어서."""
        mons = winapi.monitors()
        now = winapi.window_now(self.target)
        if now is None:
            self.stop_rec("찍던 창이 닫혀 녹화를 마쳤습니다", LATE)
            return True
        rect = winapi.clip(now, winapi.whole(mons)) if now != "min" else ()
        rect = rect if rect and min(rect[2:]) >= 32 else ()
        if rec.state == "rec" and rect != tuple(self.area):
            self._moving = [rect, time.monotonic()]
            self._bg(lambda: rec.pause(LATE), self._paused)
            return True
        if rec.state != "pause" or not self._moving:
            return False
        self.bar.warn("창이 움직여 잠깐 멈췄습니다" if rect else "찍던 창이 안 보여 멈췄습니다. 다시 펴면 이어 찍습니다")
        if rect != self._moving[0]:
            self._moving = [rect, time.monotonic()]
        elif rect and time.monotonic() - self._moving[1] > 0.5 and not winapi.mouse_down():
            self._moving = None
            x, y, w, h = self.area = rect
            rec.move(rect, winapi.output_for((x, y, w // 2 * 2, h // 2 * 2), mons))
            self.edge.close()
            self.edge = draw.Edge(self, rect, "#f0a020")
            if self.pen:  # 그리던 것은 옛 자리에 맞춘 것이라 지운다
                self.pen.close()
                self.pen = None
                self.bar.paint()
            self.bar.warn("")
            self._bg(rec.resume, self._paused)
        return True

    def toggle_pause(self):
        rec = self.rec
        if self.phase != "rec" or self.busy:
            return
        if self.target and rec.state == "pause":  # 창이 그새 움직였을 수 있으니 자리를 보고 잇는다
            self._moving = None if self._moving else [None, 0.0]
            self.bar.warn("")
            return
        if rec.state == "rec":
            self._bg(rec.pause, self._paused)
        elif rec.state == "pause":
            self._bg(rec.resume, self._paused)

    def _paused(self, err):
        if err:
            self.bar.warn("이어서 찍지 못했습니다. 다시 눌러 주세요")
        if self.edge:
            self.edge.paint("#e3261b" if self.rec.state == "rec" else "#f0a020")
        self.bar.show(self.rec)

    def stop_rec(self, why="", cut=0.0):
        if self.phase != "rec":
            return
        if self.busy:
            self.after(100, lambda: self.stop_rec(why, cut))
            return
        rec = self.rec
        self._set_phase("save")
        self._drop_tools()
        self.deiconify()
        self.lift()

        def done(err):
            self.rec = None
            if err:
                self._idle()
                self._fail(err)
                return
            self._store(rec.dir, rec.opt.mode, why)
        self._bg(lambda: rec.stop(cut), done)

    def _store(self, d: Path, mode: str, why=""):
        stamp = time.strftime("%Y-%m-%d_%H%M", time.localtime(json.loads((d / "녹화.json").read_text(encoding="utf-8"))["made"]))
        head = clean_name(self.v["site"].get()) or {"audio": "녹음", "camera": "카메라"}.get(mode, "화면녹화")
        out = self.folder / f"{head}_{stamp}{'.mp3' if mode == 'audio' else '.mp4'}"

        def done(p: Path):
            self._idle()
            self.refresh(p)
            self._msg((why + "  ·  " if why else "") + f"저장했습니다: {p.name}  ({R.human(p.stat().st_size)})")
        self.run("저장하는 중", out.name, lambda job: R.finish(d, out, job), done)

    def _set_phase(self, p):
        self.phase = p
        self._paint()

    def _drop_tools(self):
        for name in ("pen", "spot", "edge", "bar"):
            x = getattr(self, name)
            if x:
                x.close()
            setattr(self, name, None)

    def _idle(self):
        self._drop_tools()
        winapi.keep_awake(False)
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        self.deiconify()
        self._set_phase("")

    # ---- 그리기·캡처
    def toggle_draw(self):
        if self.phase != "rec" or self.rec.opt.mode in ("camera", "audio"):
            return
        if not self.pen:
            self.pen = draw.Pen(self, self.area, self.k, on_done=self.toggle_draw)
        if self.pen.on:
            self.pen.hide()
        else:
            self.pen.show()
        self.bar.paint()

    def shot(self):
        if self.phase in ("arm", "save") or self._job:
            return
        if self.phase == "rec":
            if self.rec.opt.mode in ("camera", "audio"):
                return
            rect = self.area
        else:
            self.withdraw()
            self.update()
            time.sleep(0.2)
            try:
                rect = draw.pick_region(self, winapi.whole(winapi.monitors()), self.k)
            finally:
                if not sys.platform == "win32":
                    self.update()
            if not rect:
                self.deiconify()
                return
            self.update()
            time.sleep(0.15)
        try:
            im = draw.grab(rect)
        finally:
            if not self.phase:
                self.deiconify()
        self.folder.mkdir(parents=True, exist_ok=True)
        head = clean_name(self.v["site"].get()) or "화면캡처"
        p = R.unique(self.folder / f"{head}_{time.strftime('%Y-%m-%d_%H%M%S')}.png")
        im.convert("RGB").save(p)
        if self.phase == "rec":
            self.bar.warn("화면을 저장했습니다", ok=True)
        else:
            self.refresh(p)
            self._msg(f"저장했습니다: {p}")

    # ---- 끝맺지 못한 녹화
    def _leftovers(self):
        if self.phase or self._job:
            return
        left = R.leftovers(sessions_dir())
        if not left:
            return
        d = left[0]
        try:
            m = json.loads((d / "녹화.json").read_text(encoding="utf-8"))
            when, mode = time.strftime("%m월 %d일 %H:%M", time.localtime(m["made"])), m["opt"]["mode"]
        except (OSError, ValueError, KeyError):
            shutil.rmtree(d, ignore_errors=True)
            return
        size = R.human(sum(f.stat().st_size for f in d.glob("*.*")))
        how = self.choose("저장하지 못한 녹화가 있습니다", f"{when}에 찍던 것입니다. ({size})\n프로그램이나 PC가 갑자기 꺼진 것 같습니다. 그때까지 찍은 것을 살릴 수 있습니다.",
                          [("되살리기", "save"), ("지우기", "drop")], cancel="나중에")
        if how == "save":
            self._set_phase("save")
            self._store(d, mode, "되살렸습니다")
        elif how == "drop":
            shutil.rmtree(d, ignore_errors=True)
            self.after(200, self._leftovers)

    def _fail(self, e):
        if isinstance(e, OSError) and not isinstance(e, PermissionError):
            e = R.RecError(f"파일을 쓸 수 없습니다.\n{e}")
        super()._fail(e)

    # ------------------------------------------------------------ 마무리
    def _save(self):
        self.cfg.update({k: v.get() for k, v in self.v.items()})
        self._save_cfg()

    def _close(self):
        if self.phase in ("arm", "save") or self._job:
            self._msg("지금 하는 일이 끝나면 닫아 주세요")
            return
        if self.phase == "rec":
            if messagebox.askyesno(APP_NAME, "녹화 중입니다. 녹화를 끝내고 저장할까요?", parent=self):
                self.stop_rec()
            return
        self._save()
        self.hot.close()
        self.destroy()


def clean_name(text: str) -> str:
    """파일 이름에 못 쓰는 글자를 뺀다."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", text).strip(" .")[:80]


class Bar:
    """녹화하는 동안 떠 있는 작은 단추 줄. 녹화에는 안 찍힌다."""

    def __init__(self, app: App):
        self.app, k = app, app.k
        t = self.t = tk.Toplevel(app)
        t.withdraw()
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg=LINE)
        box = tk.Frame(t, bg=BG)
        box.pack(padx=1, pady=1)
        top = tk.Frame(box, bg=BG, padx=8, pady=3)
        top.pack(fill="x")
        self.dot = tk.Label(top, text="●", bg=BG, fg="#e3261b", font=("Malgun Gothic", 13))
        self.dot.pack(side="left")
        self.time = tk.Label(top, text="00:00", bg=BG, fg=INK2, font=("Malgun Gothic", 14, "bold"), width=6)
        self.time.pack(side="left", padx=(2, 8))
        self.meters = {}
        for tr in app.rec.tracks:
            f = tk.Frame(top, bg=BG)
            f.pack(side="left", padx=3)
            tk.Label(f, text="마이크" if tr.name == "mic" else "컴퓨터", bg=BG, fg=SUB, font=("Malgun Gothic", 8)).pack()
            c = tk.Canvas(f, width=round(46 * k), height=round(7 * k), bg="#dfe4ec", highlightthickness=0)
            c.pack()
            self.meters[tr.name] = c
        self.b = {}

        def put(parent, key, icon, name, cmd, color=INK):
            f = tk.Frame(parent, bg=BG, padx=3)
            b = IconButton(f, app.icons, icon, cmd, bg=BG, kind="small", long_ms=LONG_PRESS_MS)
            b.pack()
            b.set_tint(color)
            n = tk.Label(f, text=name, bg=BG, fg=color if color == MAIN_INK else INK, font=("Malgun Gothic", 8, "bold"))
            n.pack()
            app._name_press(b, n)
            b.name_lb = n
            f.pack(side="left")
            self.b[key] = b
        tk.Frame(top, bg=BG, width=6).pack(side="left")
        put(top, "pause", "pause", "일시정지", app.toggle_pause)
        put(top, "stop", "stop", "끝내기", app.stop_rec, MAIN_INK)
        if app.rec.opt.mode not in ("camera", "audio"):
            put(top, "draw", "pen", "그리기", app.toggle_draw)
            put(top, "shot", "shot", "캡처", app.shot)
        self.note = tk.Label(box, bg="#fff3e6", fg=MAIN_INK, font=("Malgun Gothic", 9, "bold"), pady=2)
        self.low = low = tk.Frame(box, bg=BG, padx=8, pady=3)
        for key, icon, name in (("pen", "pen", "펜"), ("marker", "marker", "형광펜"), ("arrow", "arrow", "화살표"), ("box", "box", "네모"),
                                ("number", "number", "번호"), ("text", "text", "글자")):
            put(low, key, icon, name, lambda x=key: self.tool(x))
        cols = tk.Frame(low, bg=BG, padx=6)
        cols.pack(side="left")
        n = round(18 * k)
        self.cols = {}
        for i, col in enumerate(COLORS):
            c = tk.Canvas(cols, width=n + 4, height=n + 4, bg=BG, highlightthickness=0, cursor="hand2")
            c.grid(row=i // 3, column=i % 3)
            c.create_oval(3, 3, n, n, fill=col, outline="white")
            c.bind("<Button-1>", lambda e, x=col: self.color(x))
            self.cols[col] = c
        c = self.thick = tk.Canvas(cols, width=n + 4, height=n + 4, bg=BG, highlightthickness=0, cursor="hand2")
        c.grid(row=1, column=2)
        c.bind("<Button-1>", lambda e: self.next_width())
        put(low, "zoom", "zoom", "확대", self.zoom)
        put(low, "undo", "undo", "되돌리기", lambda: app.pen and app.pen.undo())
        put(low, "clear", "clear", "모두 지우기", self.clear)
        for w in (box, top, self.dot, self.time):
            w.bind("<ButtonPress-1>", self._grab)
            w.bind("<B1-Motion>", self._drag)
        t.bind("<Escape>", lambda e: app.pen and app.pen.on and app.toggle_draw())
        self.zid = app.bind("<<Zoomed>>", lambda e: self.paint())
        self._place()
        t.deiconify()
        self.hidden = winapi.hide_from_video(t)
        if sys.platform == "win32" and not self.hidden and app.rec.opt.mode not in ("camera", "audio"):
            t.withdraw()  # 옛 윈도우에서는 찍히므로 감춘다. 작업 표시줄의 BCAM 창에서 끝낼 수 있다

    def _place(self):
        self.t.update_idletasks()
        w, h = self.t.winfo_reqwidth(), self.t.winfo_reqheight()
        x, y, aw, ah = self.app.area
        mon = next((m.rect for m in winapi.monitors() if winapi.clip((x + aw // 2, y + ah // 2, 1, 1), m.rect)[2]), self.app.area)
        bx = max(mon[0], min(x + (aw - w) // 2, mon[0] + mon[2] - w))
        below = y + ah + 10
        by = below if below + h <= mon[1] + mon[3] - 50 else mon[1] + mon[3] - h - round(64 * self.app.k)
        self.t.geometry(f"+{bx}+{by}")

    def _grab(self, e):
        self.at = e.x_root - self.t.winfo_x(), e.y_root - self.t.winfo_y()

    def _drag(self, e):
        self.t.geometry(f"+{e.x_root - self.at[0]}+{e.y_root - self.at[1]}")

    def show(self, rec: R.Recorder):
        on = rec.state == "rec"
        self.time.configure(text=R.clock(rec.seconds()))
        self.dot.configure(fg=("#e3261b" if int(rec.seconds() * 2) % 2 == 0 else "#f2a39d") if on else "#f0a020")
        for tr in rec.tracks:
            c = self.meters[tr.name]
            lv = min(1.0, tr.level) ** 0.5 if on else 0
            c.delete("all")
            c.create_rectangle(0, 0, lv * c.winfo_width(), c.winfo_height(), fill="#18a05c" if lv < 0.95 else RED, width=0)
            tr.level *= 0.7
        b = self.b["pause"]
        want = "resume" if rec.state == "pause" else "pause"
        if b._ib_name != want:
            b._ib_name = want
            b.set_tint(INK)
            b.name_lb.configure(text="이어서" if want == "resume" else "일시정지")

    def warn(self, text, ok=False, keep=False):
        if keep and not text and self.note["text"] and self.note["bg"] == "#e8f6ee":
            return  # "저장했습니다" 같은 초록 알림은 제 시간만큼 둔다
        self.note.configure(text=text, bg="#e8f6ee" if ok else "#fff3e6", fg="#12754a" if ok else MAIN_INK)
        if text:
            self.note.pack(fill="x")
            if ok:
                self.t.after(1800, lambda: self.note["text"] == text and self.warn(""))
        else:
            self.note.pack_forget()

    def tool(self, name):
        self.app.pen.tool = name
        self.paint()

    def color(self, col):
        self.app.pen.color = col
        self.paint()

    def next_width(self):
        p = self.app.pen
        p.width = {3: 5, 5: 9}.get(p.width, 3)
        self.paint()

    def zoom(self):
        p = self.app.pen
        x, y = self.app.winfo_pointerxy()
        ax, ay, w, h = p.rect
        self.t.withdraw() if not self.hidden else None
        p.set_zoom(1.0 if p.zoom > 1 else 2.0, (w / 2, h / 2))
        if not self.hidden:
            self.t.deiconify()
        self.paint()

    def clear(self):
        p = self.app.pen
        p.set_zoom(1.0)
        p.clear()
        self.paint()

    def paint(self):
        p = self.app.pen
        on = bool(p and p.on)
        if "draw" in self.b:
            self.b["draw"].set_active(on)
            self.b["draw"].name_lb.configure(text="그리기 끝" if on else "그리기")
        if on:
            self.low.pack(fill="x")
            for key in draw.TOOLS:
                self.b[key].set_active(key == p.tool)
                self.b[key].set_tint(p.color if key == p.tool else INK)
            for col, c in self.cols.items():
                c.configure(bg="#c9d6e8" if col == p.color else BG)
            c, m = self.thick, int(self.thick["width"]) / 2
            c.delete("all")
            c.create_line(4, m, 2 * m - 4, m, fill=INK2, width=p.width, capstyle="round")
            self.b["zoom"].set_active(p.zoom > 1)
            self.b["zoom"].name_lb.configure(text=f"{p.zoom:.1f}배" if p.zoom > 1 else "확대")
        else:
            self.low.pack_forget()
        self._keep_in()
        self.t.lift()

    def _keep_in(self):
        """그리기 줄이 펴져 화면 아래로 넘치면 위로 올린다."""
        self.t.update_idletasks()
        x, y, h = self.t.winfo_x(), self.t.winfo_y(), self.t.winfo_reqheight()
        mon = next((m.rect for m in winapi.monitors() if winapi.clip((x + 20, y, 1, 1), m.rect)[2]), None)
        if mon and y + h > mon[1] + mon[3] - 50:
            self.t.geometry(f"+{x}+{mon[1] + mon[3] - 50 - h}")

    def close(self):
        self.app.unbind("<<Zoomed>>", self.zid)
        self.t.destroy()


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
        import selftest
        selftest.run(sys.argv[2])
        return
    App().mainloop()


if __name__ == "__main__":
    winapi.dpi_aware()
    main()
