"""B급zip - 압축 풀기·압축하기 윈도우 프로그램 (화면)."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import traceback
import urllib.parse
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageTk

import appframe
import explorer
import fileui
import pick
import progressdlg
import shellicon
import updater
import winpos
import zipcore as Z
from iconbutton import INK, IconButton, IconSet

try:
    from tkinterdnd2 import COPY, DND_FILES, TkinterDnD
    _Tk = TkinterDnD.Tk
except ImportError:
    DND_FILES = None
    _Tk = tk.Tk

APP_NAME = "B급zip"
APP_VERSION = "1.2.1"
FONT_UI = ("Malgun Gothic", 10)
# 색은 B급PDF 1.9.6과 같다
BG, ACCENT, ORANGE, LINE = "#f6f7f9", "#1f5aa6", "#ff7a2f", "#c9ccd3"
INK2, SUB, PICK, SOFT = "#202936", "#59677A", "#2F64AD", "#eef3fa"
SEG_LINE, BTN_LINE, CARD_LINE, RED = "#cfd3d9", "#c3c8cf", "#dde2e9", "#c0392b"
LONG_PRESS_MS = 500
PICK_TIP = "  ·  끌어서 여러 개 고르기, Ctrl을 누르고 끌면 더하거나 빼기"
HEAD_H = 24     # 왼쪽·가운데 머리줄 높이 (두 창 윗선 맞춤)
GAP = 17        # 둘째 줄 묶음 사이 (세로줄 자리)
MAIN_BG, MAIN_INK = "#fdeee3", "#d9530b"  # 알아서 풀기 강조
DIM = "#a9aeb7"  # 못 쓰는 단추 이름
RECENT_MAX = 10
SPLITS = (("안 나눔", 0), ("10MB", 10), ("25MB", 25), ("100MB", 100), ("1GB", 1024), ("직접", -1))
DRAG_LIMIT = 500 * 1024 * 1024  # 끌어서 꺼내기: 이보다 크면 [고른 것 풀기]로


def resource_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def app_data_dir() -> Path:
    d = Path(os.environ.get("APPDATA") or Path.home() / ".config") / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def temp_root() -> Path:
    d = Path(tempfile.gettempdir()) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def open_with_windows(p: Path | str):
    if sys.platform == "win32":
        os.startfile(str(p))  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


natural = explorer.natural


class App(explorer.Explorer, fileui.FileUI, _Tk):
    def __init__(self, mode: str = "open", files: list[str] | None = None):
        super().__init__()
        self.quick = mode != "open"   # 오른쪽 클릭으로 시작: 큰 창 없이 할 일만 하고 끝낸다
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
        self.arc: Z.Archive | None = None
        self.cwd = ""
        self.folder: Path | None = None     # 지금 보는 PC 폴더 (arc가 있으면 그 압축 파일이 있는 폴더)
        self.items: list[explorer.Item] = []
        self.place: Path | None = None      # 풀고 압축할 곳. None이면 현재 폴더
        self._outer: list[tuple] = []       # 압축 안의 압축을 열었을 때, 바깥 압축 파일들
        self._hist: list[Path] = []         # 이전·다음: 다녀온 폴더와 압축 파일
        self._at = -1
        self.rows: dict[str, str] = {}      # 목록 줄 → 압축 안의 이름, 또는 PC 경로
        self.sort = ("name", False)
        self._dragging = False
        self._job: Z.Job | None = None
        self._icons: dict[tuple, ImageTk.PhotoImage] = {}
        self.session = explorer.long_name(tempfile.mkdtemp(prefix="열어보기_", dir=temp_root()))
        self.k = max(1.0, self.winfo_fpixels("1i") / 96)
        self.configure(bg=BG)
        self._style()
        self.v_open = tk.BooleanVar(value=self.cfg.get("open_after", True))
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(50, self._poll)
        if self.quick:
            self.withdraw()
            paths = [Path(f) for f in files or []]
            self.after(10, lambda: self.quick_smart(paths) if mode == "smart" else self.dlg_pack(paths))
            return
        appframe.color_title(self)
        w, h = winpos.place(self, int(1080 * self.k), int(700 * self.k))
        self.minsize(min(int(860 * self.k), w), min(int(520 * self.k), h))
        self.icons = IconSet(self, style="solid")
        self.v_find = tk.StringVar()
        self._build()
        self._keys()
        self._show()
        if DND_FILES:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._dropped)
            self.tree.drop_target_register(DND_FILES)
            self.tree.dnd_bind("<<DropPosition>>", self._tree_drag)
            self.tree.dnd_bind("<<DropLeave>>", lambda e: self._tree_mark(""))
            self.tree.dnd_bind("<<Drop>>", self._tree_dropped)
            for key in ("add", "remove"):  # 단추에 끌어 놓기
                self._btns[key].drop_target_register(DND_FILES)
                self._btns[key].dnd_bind("<<Drop>>", lambda e, k=key: self._btn_dropped(e, k))
        self.after(2500, lambda: self.check_update(False))
        threading.Thread(target=self._sweep, daemon=True).start()
        if files:
            self.after(50, lambda: self.take([Path(f) for f in files]))
        else:
            threading.Thread(target=self._first_folder, daemon=True).start()

    def _first_folder(self):
        """처음 보여 줄 폴더: 지난번 폴더, 없으면 다운로드. 꺼진 NAS를 기다리느라 창이 멈추지 않게 뒤에서 찾는다."""
        for p in [self.cfg.get("folder")] + [str(p) for n, p in sorted(shellicon.known_folders(), key=lambda x: x[0] != "다운로드")]:
            if p and Path(p).is_dir():
                self.q.put(("call", lambda: self.folder or self.arc or self._job or self.load_folder(Path(p))))
                return

    # ------------------------------------------------------------ 화면 틀
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("vista" if os.name == "nt" else "clam")
        except tk.TclError:
            pass
        for el in ("TLabel", "TCheckbutton", "TEntry"):
            st.configure(el, font=FONT_UI)
        st.configure("White.TCheckbutton", background="white", font=("Malgun Gothic", 9))
        st.configure("Head.TLabel", font=("Malgun Gothic", 11, "bold"), foreground=ACCENT, background=BG)
        st.configure("Treeview", font=("Malgun Gothic", 9), rowheight=int(23 * self.k), borderwidth=0)
        st.configure("Treeview.Heading", font=("Malgun Gothic", 9))

    @staticmethod
    def _name_press(b, *widgets):
        """그림 아래 이름을 눌러도 단추와 같게."""
        class _In:
            x = y = 1
        for w in widgets:
            w.bind("<ButtonPress-1>", b._press)
            w.bind("<ButtonRelease-1>", lambda e: b._release(_In()))

    def _icon_cell(self, parent, name, label, command, hint="", long_press=None):
        """맨 윗줄: 이름 위, 얇은 선 아이콘 아래."""
        f = tk.Frame(parent, bg=BG)
        n = tk.Label(f, text=label, bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold"))
        n.pack()
        b = IconButton(f, self.icons, name, command, color="black", bg=BG, kind="square",
                       long_press=long_press, long_ms=LONG_PRESS_MS, long_runs=False)
        b.pack()
        self._name_press(b, n)
        self._hover(hint, b, n)
        b.name_lb, b.name_fg = n, INK
        return f, b

    def _tool_cell(self, parent, key, icon, label, command, color=INK, long_press=None, main=False):
        """둘째 줄: 빛·그림자 입체 아이콘 위, 이름 아래. main: 옅은 바탕으로 강조."""
        bg = MAIN_BG if main else BG
        f = tk.Frame(parent, bg=bg, padx=7 if main else 3)
        b = IconButton(f, self.icons, icon, command, bg=bg, kind="small", long_press=long_press,
                       long_ms=LONG_PRESS_MS, long_runs=False)
        b.pack()
        b.set_tint(color)
        n = tk.Label(f, text=label, bg=bg, fg=color if main else INK, font=("Malgun Gothic", 8, "bold"))
        n.pack()
        self._name_press(b, n)
        self._hover(lambda: self._descs[key], b, n)
        b.name_lb, b.name_fg = n, n["fg"]
        self._btns[key] = b
        return f

    def _hover(self, text, *widgets):
        """단추에 마우스를 올리면 머리줄 오른쪽에 설명을 보여 준다 (떼면 압축 파일 정보로)."""
        for w in widgets:
            w.bind("<Enter>", lambda e: self._tell(text() if callable(text) else text), add="+")
            w.bind("<Leave>", lambda e: self._tell(""), add="+")

    def _tell(self, text):
        self.tool_hint.configure(text=text or self._info, fg="#555" if text else ACCENT)

    def _build(self):
        self._descs = {
            "smart": "", "to": "이번 한 번만 다른 폴더를 골라 모두 풉니다", "pick": "목록에서 고른 것만 풉니다",
            "pack": "목록에서 고른 파일·폴더를 ZIP이나 7Z로 압축합니다 (암호, 나누기, 캐드 임시 파일 빼기)",
            "convert": "알집 ALZ·EGG, RAR 등을 누구나 여는 ZIP으로 바꿉니다",
            "add": "열려 있는 압축 파일에 파일을 넣습니다. 이 단추에 파일을 끌어 놓아도 됩니다", "remove": "고른 것을 압축 파일에서 뺍니다. 이 단추에 끌어 놓아도 됩니다",
            "test": "깨진 파일이 없는지 검사합니다"}
        self._btns: dict[str, IconButton] = {}
        self._info = ""
        self._build_top()
        self._build_tools()
        _box, self.status = appframe.make_status(self)
        pw = tk.PanedWindow(self, orient="horizontal", bg=BG, sashwidth=6, bd=0, sashrelief="flat")
        pw.pack(fill="both", expand=True, padx=8)
        pw.add(self._build_left(pw), minsize=130, width=int(250 * self.k), stretch="never")
        pw.add(self._build_mid(pw), minsize=int(360 * self.k), stretch="always")

    def _build_top(self):
        bar = tk.Frame(self, bg=BG, padx=8, pady=2)
        bar.pack(fill="x")

        def put(*a, **kw):
            f, b = self._icon_cell(bar, *a, **kw)
            f.pack(side="left", padx=3)
            return b

        def sep():
            ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=4, pady=8)
        put("open_folder", "열기", self.ask_open, "압축 파일을 엽니다 (Ctrl+O). 길게 누르면 최근 목록", long_press=self.pop_recent)
        self._btns["prev"] = put("prev", "이전", lambda: self.go_hist(-1), "전에 보던 폴더나 압축 파일로 갑니다 (Alt+←)")
        self._btns["next"] = put("next", "다음", lambda: self.go_hist(1), "이전을 누르기 전에 보던 곳으로 갑니다 (Alt+→)")
        self._btns["up"] = put("up", "위로", self.go_up, "한 단계 위 폴더로 갑니다 (Backspace)")
        sep()
        # 이름 찾기: 이름 위, 칸과 그림 아래
        sf = tk.Frame(bar, bg=BG)
        sf.pack(side="left", padx=3)
        tk.Label(sf, text="검색", bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold")).pack()
        row = tk.Frame(sf, bg=BG)
        row.pack()
        self.find = ttk.Entry(row, textvariable=self.v_find, width=18, font=FONT_UI)
        self.find.pack(side="left")
        b = IconButton(row, self.icons, "search", self.find.focus_set, color="black", bg=BG, kind="square")
        b.pack(side="left")
        self._hover("지금 보는 폴더나 압축 파일에서 이름으로 찾습니다 (Ctrl+F). Esc를 누르면 지웁니다", b, self.find)
        self.v_find.trace_add("write", lambda *a: self._fill())
        self.find.bind("<Escape>", lambda e: self.v_find.set(""))
        f, self.upd_btn = self._icon_cell(bar, "update", "업데이트", lambda: self.check_update(True), "새 버전이 있는지 봅니다")
        f.pack(side="right")
        f, _b = self._icon_cell(bar, "default", "기본 앱", self.make_default, "압축 파일을 더블클릭할 때 B급zip으로 열리게 합니다")
        f.pack(side="right", padx=3)
        if DND_FILES:
            tk.Label(bar, text="파일을 창에 끌어다 놓아도 됩니다", bg=BG, fg=INK, font=FONT_UI).pack(side="right", padx=10)

    def _build_tools(self):
        """둘째 줄 (B급PDF 편집 줄과 같은 모양). 창이 좁으면 다음 줄로 넘어간다."""
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=8, pady=(2, 4))
        cells = [  # (칸, 앞에 세로줄)
            (self._tool_cell(bar, "smart", "extract", "알아서 풀기", self.smart, MAIN_INK, self.pop_extract, main=True), False),
            (self._tool_cell(bar, "to", "extract_to", "폴더 골라 풀기", self.extract_to), False),
            (self._tool_cell(bar, "pick", "pick", "고른 것 풀기", self.extract_picked), False),
            (self._tool_cell(bar, "pack", "pack", "새로 압축", self.ask_pack), True),
            (self._tool_cell(bar, "convert", "convert", "ZIP으로 바꾸기", self.convert), False),
            (self._tool_cell(bar, "add", "add", "파일 넣기", self.ask_add), True),
            (self._tool_cell(bar, "remove", "remove", "빼기", self.remove_picked, "#d0201b"), False),
            (self._tool_cell(bar, "test", "check", "검사", self.test), False)]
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
        self.update_idletasks()
        reflow()
        tk.Frame(self, bg="#dcdfe5", height=1).pack(fill="x", padx=8, pady=(0, 4))

    def _head(self, parent):
        h = tk.Frame(parent, bg=BG, height=round(HEAD_H * self.k))
        h.pack(fill="x")
        h.pack_propagate(False)
        return h

    def _build_left(self, pw):
        f = tk.Frame(pw, bg=BG)
        h = self._head(f)
        ttk.Label(h, text="탐색기", style="Head.TLabel").pack(side="left")
        self.fav_btn = tk.Label(h, bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold"), cursor="hand2")
        self.fav_btn.pack(side="right", padx=(0, 2))
        self.fav_btn.bind("<Button-1>", lambda e: self.folder and self.toggle_fav(self.folder))
        r = tk.Label(h, text="최근 ▾", bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold"), cursor="hand2")
        r.pack(side="right", padx=(0, 10))
        r.bind("<Button-1>", lambda e: self.pop_recent(r))
        self._build_explorer(f)
        return f

    def _build_mid(self, pw):
        f = tk.Frame(pw, bg="white")
        h = self._head(f)
        self.path_lb = ttk.Label(h, style="Head.TLabel")
        self.path_lb.pack(side="left")
        self.tool_hint = tk.Label(h, bg=BG, fg=ACCENT, font=("Malgun Gothic", 9), anchor="e")
        self.tool_hint.pack(side="right", fill="x", expand=True, padx=(12, 0))
        self._build_place(f)
        self.body = tk.Frame(f, bg="white")
        self.body.pack(fill="both", expand=True)
        cols = (("size", "크기", 80, "e"), ("packed", "압축 크기", 80, "e"), ("kind", "종류", 70, "w"),
                ("mtime", "바뀐 날짜", 125, "w"))
        self.list = ttk.Treeview(self.body, columns=[c[0] for c in cols], selectmode="extended")
        self.list.heading("#0", text="이름", anchor="w", command=lambda: self._sort_by("name"))
        self.list.column("#0", width=int(240 * self.k), minwidth=140)
        for key, text, w, anchor in cols:
            self.list.heading(key, text=text, anchor=anchor, command=lambda k=key: self._sort_by(k))
            self.list.column(key, width=int(w * self.k), minwidth=50, anchor=anchor, stretch=False)
        self.list.tag_configure("risky", foreground=RED)
        self.list.tag_configure("cut", foreground="#a3a8b0")
        self.vsb = ttk.Scrollbar(self.body, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=lambda *a: (self.vsb.set(*a), self._edit_follow()))
        self.list.bind("<<TreeviewSelect>>", lambda e: self._refresh())
        self.list.bind("<Double-1>", self._double)
        self.list.bind("<Return>", self._double)
        self.list.bind("<Button-3>", self._menu)
        if DND_FILES:
            self.list.drag_source_register(1, DND_FILES)
            self.list.dnd_bind("<<DragInitCmd>>", self._drag_out)
            self.list.dnd_bind("<<DragEndCmd>>", lambda e: self.after(200, self._drag_end))
        self.pick = pick.DragPick(self.list)
        self.empty = tk.Canvas(self.body, bg="white", highlightthickness=0)
        self.empty.bind("<Configure>", lambda e: self._draw_empty())
        self.empty.bind("<Button-1>", lambda e: self.ask_open())
        return f

    # ---- 푸는 곳·압축할 곳 ----
    def _build_place(self, f):
        """목록 바로 위 한 줄: "현재 폴더에 풀립니다 · 위치 … [다른 폴더 ▾]"."""
        r = self.place_row = tk.Frame(f, bg=SOFT)
        r.pack(fill="x", pady=(0, 4))
        self.place_lb = tk.Label(r, bg=SOFT, fg=INK2, font=("Malgun Gothic", 9, "bold"), padx=6, pady=1)
        self.place_lb.pack(side="left")
        self.place_btn = tk.Label(r, text="다른 폴더 ▾", bg=SOFT, fg=PICK, font=("Malgun Gothic", 9, "bold"), cursor="hand2", padx=8)
        self.place_btn.pack(side="right")
        self.place_btn.bind("<Button-1>", self._place_menu)
        self.home_btn = tk.Label(r, text="현재 폴더로", bg=SOFT, fg=PICK, font=("Malgun Gothic", 9, "bold"), cursor="hand2", padx=8)
        self.home_btn.bind("<Button-1>", lambda e: self.set_place(None))
        self.place_path = tk.Label(r, bg=SOFT, fg=SUB, font=("Malgun Gothic", 9), anchor="w", cursor="hand2")
        self.place_path.pack(side="left", fill="x", expand=True)
        self.place_path.bind("<Button-1>", self._place_menu)
        self.place_path.bind("<Configure>", lambda e: self._place_fit())
        self._place_full = ""

    def _dest(self) -> Path | None:
        """지금 풀거나 압축할 폴더."""
        return self.place or self.folder

    def set_place(self, p: Path | None):
        if p is not None:
            p = explorer.long_name(p)
            if not p.is_dir():
                self._msg(f"폴더를 찾을 수 없습니다: {p}")
                return
            if self.folder and explorer.F.key(p) == explorer.F.key(self.folder):
                p = None
            else:
                old = [x for x in self._paths("places") if explorer.F.key(x) != explorer.F.key(p)]
                self.cfg["places"] = [str(p), *old][:5]
        self.place = p
        self._refresh()

    def _place_known(self) -> list[tuple[str, Path]]:
        """바로 고를 수 있는 곳: 바탕 화면·다운로드, 최근에 고른 폴더."""
        out = [(n, p) for n, p in shellicon.known_folders() if n in ("바탕 화면", "다운로드")]
        seen = {explorer.F.key(p) for _n, p in out}
        return out + [(x, Path(x)) for x in self._paths("places") if explorer.F.key(x) not in seen]

    def _place_menu(self, _e=None):
        m = tk.Menu(self, tearoff=0, font=("Malgun Gothic", 9))
        m.add_command(label="현재 폴더" + ("" if self.place else "  ✓"), command=lambda: self.set_place(None))
        m.add_separator()
        for n, p in self._place_known():
            m.add_command(label=n + ("  ✓" if p == self.place else ""), command=lambda p=p: self.set_place(p))
        m.add_separator()
        m.add_command(label="폴더 직접 고르기…", command=self._place_ask)
        b = self.place_btn
        self._popup_menu(m, b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def _place_ask(self):
        d = filedialog.askdirectory(parent=self, title="풀거나 압축할 폴더", initialdir=str(self._dest() or ""))
        if d:
            self.set_place(Path(d))

    def _place_show(self, arcs):
        """무엇을 하게 되는지에 맞춰 문구를 바꾼다."""
        if self.place and not self.place.is_dir():
            self.place = None  # 그새 없어졌거나 USB를 뺐다
        sel = bool(self.picked())
        do = "풀립니다" if self.arc or arcs else "압축합니다" if sel else "풀고 압축합니다"
        other = self.place is not None
        self.place_lb.configure(text=("다른 폴더에 " if other else "현재 폴더에 ") + do, fg=MAIN_INK if other else INK2)
        self.home_btn.pack(side="right", before=self.place_btn) if other else self.home_btn.pack_forget()
        d = self._dest()
        note = ""
        if d and self.arc and not sel and Z.smart_dest(self.arc, d) != d:
            d = Z.smart_dest(self.arc, d)
            note = "" if d.exists() else "  (새 폴더)"
        self._place_full = str(d or "") + note
        self._place_fit()

    def _place_fit(self):
        """긴 위치는 앞을 줄여 끝 폴더가 보이게."""
        import tkinter.font as tkfont
        f, t, w = tkfont.Font(font=self.place_path["font"]), self._place_full, self.place_path.winfo_width() - 8
        if f.measure(t) > w > 20:
            while t and f.measure("…" + t) > w:
                t = t[1:]
            t = "…" + t
        if self.place_path["text"] != t:
            self.place_path.configure(text=t)

    def _draw_empty(self):
        c = self.empty
        c.delete("all")
        w, h, k = c.winfo_width(), c.winfo_height(), self.k
        x, y = w / 2, h / 2
        bw, bh = min(w * 0.42, 230 * k), min(h * 0.4, 110 * k)
        c.create_rectangle(x - bw, y - bh, x + bw, y + bh, outline="#b9c3d1", dash=(6, 5), width=2)
        c.create_text(x, y - 22 * k, text="여기에 끌어다 놓으세요", font=("Malgun Gothic", 14, "bold"), fill=INK2)
        c.create_text(x, y + 16 * k, justify="center", font=("Malgun Gothic", 10), fill=SUB,
                      text="압축 파일을 놓으면 안을 보여 주고,\n파일이나 폴더를 놓으면 압축합니다.")

    def _keys(self):
        self.bind("<Control-o>", lambda e: self.ask_open())
        self.bind("<Control-n>", lambda e: self.ask_pack())
        self.bind("<Control-f>", lambda e: self.find.focus_set())
        self.list.bind("<Control-a>", lambda e: (self.list.selection_set(self.list.get_children()), "break")[1])
        self.list.bind("<BackSpace>", lambda e: self.go_up())
        self.bind("<Alt-Left>", lambda e: self.go_hist(-1))
        self.bind("<Alt-Right>", lambda e: self.go_hist(1))
        self.list.bind("<ButtonPress-1>", lambda e: self._edit_end(True), add="+")
        self._file_keys()

    # ------------------------------------------------------------ 목록
    def _show(self):
        """연 압축 파일에 맞게 화면을 새로 채운다."""
        a = self.arc
        self.title(f"{a.path.name} - {APP_NAME}" if a else f"{APP_NAME}  v{APP_VERSION}")
        self.dirs: dict[str, dict[str, Z.Entry | None]] = {"": {}}
        self.subdirs: dict[str, set[str]] = {"": set()}
        for e in a.entries if a else ():
            parts = e.name.split("/")
            for i in range(1, len(parts) + (1 if e.is_dir else 0)):
                d, up = "/".join(parts[:i]), "/".join(parts[:i - 1])
                self.subdirs.setdefault(up, set()).add(d)
                self.subdirs.setdefault(d, set())
                self.dirs.setdefault(d, {})
            if not e.is_dir:
                self.dirs["/".join(parts[:-1])][e.name] = e
        if self.cwd not in self.dirs:
            self.cwd = ""
        for w in (self.list, self.vsb, self.empty):
            w.pack_forget()
        if a or self.folder:
            show = ("size", "packed", "kind", "mtime") if a else ("size", "kind", "mtime")
            if tuple(self.list["displaycolumns"]) != show:  # 압축 크기 칸은 압축 파일에서만. 이름 칸이 나머지를 채운다
                self.list.configure(displaycolumns=show)
                rest = self.list.winfo_width() - sum(self.list.column(c, "width") for c in show) - 2
                if rest > 140:
                    self.list.column("#0", width=rest)
            self.vsb.pack(side="right", fill="y")
            self.list.pack(fill="both", expand=True)
        else:
            self.empty.pack(fill="both", expand=True)
        self._show_path()
        self._show_info()
        if a:
            self._arc_place(fresh=True)
        self.v_find.set("")  # 목록도 다시 채워진다
        self._fav_mark()

    def _show_path(self):
        p = self.arc.path if self.arc and not self._borrowed(self.arc.path) else self.folder
        self.v_path.set(str(p) if p else "")

    # ---- PC 폴더 보기 ----
    def load_folder(self, folder: Path, select=(), again=False):
        """PC 폴더를 가운데 목록에 보여 준다. 열려 있던 압축 파일은 닫는다. again: 같은 자리를 다시 읽기."""
        folder = explorer.long_name(folder)
        try:
            self._stamp = folder.stat().st_mtime
            items = explorer.scan(folder)
        except OSError as e:
            self._msg(f"폴더를 열 수 없습니다: {self._plain(e)}  {folder}")
            if not again:
                self._tree_again()
            return
        word, top = self.v_find.get(), self.list.yview()[0]
        self.arc, self.cwd, self._outer = None, "", []
        self.folder, self.items = folder, items
        self.cfg["folder"] = str(folder)
        if not again:
            self._visit(folder)
        self._show()
        if again:
            if word:
                self.v_find.set(word)
            self.list.yview_moveto(top)
        want = {explorer.F.key(p) for p in select}
        got = [iid for iid, p in self.rows.items() if want and explorer.F.key(p) in want]
        if got:
            self.list.selection_set(got)
            self.list.focus(got[0])
            self.list.see(got[0])

    def _kept(self) -> list[Path]:
        return [] if self.arc else [Path(p) for p in self.picked()]

    def open_path(self, text: str):
        """주소 칸에 쓴 곳으로."""
        p = Path(os.path.expandvars(text.strip().strip('"')))
        if not text.strip():
            self._show_path()
        elif p.is_dir():
            self.load_folder(p)
        elif p.is_file() and Z.is_archive_name(p):
            self.open(p)
        elif p.is_file():
            self.load_folder(p.parent, [p])
        else:
            self._msg(f"그 위치를 찾을 수 없습니다: {p}")

    def _open_item(self, p: Path):
        if p.is_dir():
            self.load_folder(p)
        elif p.is_file() and Z.is_archive_name(p):
            self.open(p)
        else:
            try:
                open_with_windows(p)
            except OSError as e:
                self._msg(f"열 수 없습니다: {p.name} ({e.strerror})")

    def picked_arcs(self) -> list[Path]:
        """PC 폴더를 볼 때 고른 압축 파일."""
        sel = set(self.picked())
        return [] if self.arc else [x.path for x in self.items if x.arc and str(x.path) in sel]

    def _visit(self, p: Path):
        if self._at < 0 or self._hist[self._at] != p:
            self._hist = (self._hist[:self._at + 1] + [p])[-50:]
            self._at = len(self._hist) - 1

    def go_hist(self, step: int):
        to = self._at + step
        if self._job or not 0 <= to < len(self._hist):
            return
        p = self._hist[to]
        if not p.exists():
            self._msg(f"그 위치를 찾을 수 없습니다: {p}")
            del self._hist[to]
            self._at -= step < 0
            self._refresh()
            return
        self._at = to
        self.load_folder(p) if p.is_dir() else self.open(p)

    def go(self, folder: str):
        self.cwd = folder
        if self.v_find.get():
            self.v_find.set("")  # 목록도 함께 다시 채워진다
        else:
            self._fill()

    def go_up(self):
        if self.arc and self.cwd:
            old = self.cwd
            self.go(self.cwd.rpartition("/")[0])
            for iid, n in self.rows.items():
                if n == old:
                    self.list.selection_set(iid)
                    self.list.see(iid)
        elif self.arc and self._outer:  # 압축 안의 압축: 바깥 압축 파일로
            path, pw, cwd = self._outer.pop()
            self.open(path, pw, cwd)
        elif self.arc:
            self.load_folder(self.folder, [self.arc.path])
        elif self.folder and self.folder != self.folder.parent:
            self.load_folder(self.folder.parent, [self.folder])

    def _fill(self):
        lst = self.list
        lst.delete(*lst.get_children())
        self.rows = {}
        a = self.arc
        if not a:
            self._fill_folder()
            return
        word = Z.nfc(self.v_find.get().strip().lower())
        if word:
            files = [e for e in a.files if word in e.name.lower()]
            folders = []
        else:
            files = list(self.dirs[self.cwd].values())
            folders = sorted(self.subdirs[self.cwd], key=natural)
        key, back = self.sort
        get = {"name": lambda e: natural(e.name), "size": lambda e: e.size, "packed": lambda e: e.packed or 0,
               "kind": lambda e: Z.ext_of(e.name), "mtime": lambda e: e.mtime}[key]
        files.sort(key=get, reverse=back)
        if key == "name" and back:
            folders.reverse()
        for i, d in enumerate(folders):
            lst.insert("", "end", iid=f"d{i}", text=" " + d.rpartition("/")[2], image=self._icon("folder"),
                       values=("", "", "폴더", ""))
            self.rows[f"d{i}"] = d
        for i, e in enumerate(files):
            name = e.name if word else e.name.rpartition("/")[2]
            ext = Z.ext_of(e.name)
            lst.insert("", "end", iid=f"f{i}", text=" " + name + (" 🔒" if e.encrypted else ""), image=self._icon(ext),
                       values=(Z.human(e.size), Z.human(e.packed) if e.packed is not None else "", ext.upper() or "파일",
                               e.mtime), tags=("risky",) if Z.disguised(e.name) else ())
            self.rows[f"f{i}"] = e.name
        self._tree_reveal()
        self._refresh()

    def _fill_folder(self):
        """PC 폴더의 안."""
        word = Z.nfc(self.v_find.get().strip().lower())
        got = [x for x in self.items if word in Z.nfc(x.path.name.lower())]
        key, back = self.sort
        get = {"size": lambda x: x.size, "kind": lambda x: Z.ext_of(x.path.name), "mtime": lambda x: x.when}.get(key)
        if get:
            got.sort(key=get, reverse=back)
        elif back:
            got.reverse()
        got.sort(key=lambda x: not x.is_dir)  # 폴더는 언제나 위에
        for i, x in enumerate(got):
            iid, ext = f"{'d' if x.is_dir else 'f'}{i}", Z.ext_of(x.path.name)
            self.list.insert("", "end", iid=iid, text=" " + x.path.name, image=self._icon("folder" if x.is_dir else ext),
                             values=("" if x.is_dir else Z.human(x.size), "", "폴더" if x.is_dir else ext.upper() or "파일", x.mtime),
                             tags=("risky",) if not x.is_dir and Z.disguised(x.path.name) else ())
            self.rows[iid] = str(x.path)
        if self.folder:
            self._tree_reveal()
        self._refresh()

    def _sort_by(self, key):
        self.sort = (key, not self.sort[1] if self.sort[0] == key else False)
        self._fill()

    def picked(self) -> list[str]:
        return [self.rows[i] for i in self.list.selection() if i in self.rows]

    def _refresh(self):
        """단추를 쓸 수 있는지와 설명, 아래 정보 줄."""
        a, sel = self.arc, self.picked()
        arcs = self.picked_arcs()
        one = len(arcs) == 1 == len(sel)
        can = {"pick": bool(a and sel), "up": bool(a) or bool(self.folder and self.folder != self.folder.parent),
               "prev": self._at > 0, "next": self._at < len(self._hist) - 1, "test": bool(a) or one,
               "add": bool(a and a.can_edit), "remove": bool(a and a.can_edit and sel), "convert": a.kind != "ZIP" if a else one and Z.ext_of(sel[0]) != "zip"}
        for k, on in can.items():
            b = self._btns[k]
            b.configure(state="normal" if on else "disabled")
            b.name_lb.configure(fg=b.name_fg if on else DIM)
        at = "고른 폴더" if self.place else "현재 폴더"
        if a:
            d = Z.smart_dest(a, self._dest())
            self._descs["smart"] = (f"{at}에 바로 풉니다" if d == self._dest() else f"{at}에 '{d.name}' 폴더를 만들어 풉니다") + \
                ". 길게 누르면 설정"
        elif arcs:
            self._descs["smart"] = (f"고른 압축 파일 {len(arcs)}개를" if len(arcs) > 1 else f"'{arcs[0].name}' 파일을") + \
                f" {at}에 풉니다. 길게 누르면 설정"
        else:
            self._descs["smart"] = "하나면 바로, 여러 개면 폴더를 만들어 풉니다. 길게 누르면 설정"
        self._descs["pick"] = f"목록에서 고른 것만 {at}에 풉니다"
        self._place_show(arcs)
        # 머리줄에는 지금 폴더만 짧게 (전체 길은 왼쪽 나무에 있다). 설명 자리를 남겨 둔다
        where = (self.cwd.rpartition("/")[2] or a.path.name) if a else \
            (self.folder.name or str(self.folder)) if self.folder else "목록"
        self.path_lb.configure(text=where if len(where) <= 28 else where[:14] + "…" + where[-13:])
        if not a and sel:
            has = set(sel)
            fs = [x for x in self.items if str(x.path) in has]
            n = sum(x.is_dir for x in fs)
            self._msg("고른 것: " + ", ".join([f"폴더 {n:,}개"] * bool(n) + [f"파일 {len(fs) - n:,}개, {Z.human(sum(x.size for x in fs))}"]
                                           * bool(len(fs) - n)))
        elif not a and self.folder:
            self._msg(str(self.folder) + PICK_TIP)
        elif not a:
            self._msg("압축 파일을 끌어다 놓거나 [열기]를 누르세요")
        elif sel:
            es = [e for e in Z.select(a, sel) if not e.is_dir]
            self._msg(f"고른 것: 파일 {len(es):,}개, {Z.human(sum(e.size for e in es))}")
        else:
            self._msg(a.warning.replace("\n", " ") or f"파일 {len(a.files):,}개, 원래 크기 {Z.human(a.total)}" + PICK_TIP)

    def _show_info(self):
        """머리줄 오른쪽의 압축 파일 정보 한 줄."""
        a = self.arc
        self._info = ""
        if a:
            try:
                size = a.path.stat().st_size
            except OSError:
                size = 0
            out = [a.kind + (" (나눠진 파일)" if a.split else ""), f"파일 {len(a.files):,}개",
                   Z.human(a.total) if a.split else
                   f"{Z.human(a.total)} → {Z.human(size)}" + (f" ({size * 100 // a.total}%)" if a.total else ""),
                   "암호 있음" if a.encrypted else "암호 없음"]
            old = {949: "옛 윈도우 한글 이름 바르게 읽음", 65001: "맥 한글 이름 바르게 읽음"}.get(a.codepage)
            self._info = " · ".join(out + [old] * bool(old))
        elif self.folder:
            n, z = sum(x.is_dir for x in self.items), sum(x.arc for x in self.items)
            self._info = f"폴더 {n:,}개 · 파일 {len(self.items) - n:,}개" + (f" · 압축 파일 {z:,}개" if z else "")
        self._tell("")

    def _icon(self, ext: str) -> ImageTk.PhotoImage:
        n = round(16 * self.k)
        if (ext, n) not in self._icons:
            im = None
            if ext == "folder":
                im = shellicon.folder_icon(n)
            elif sys.platform == "win32":
                try:  # 윈도우에 등록된 그 종류의 아이콘 (파일이 없어도 확장자로 안다)
                    info = shellicon._info("a." + (ext or "bin"), 0x80, 0x111)
                    im = shellicon._to_image(info.hIcon, n) if info else None
                except Exception:  # noqa: BLE001
                    im = None
            if im is None:
                im = Image.new("RGBA", (n * 4, n * 4))
                d = ImageDraw.Draw(im)
                d.rounded_rectangle((n * .6, n * .2, n * 3.4, n * 3.8), n * .3, fill="white", outline="#8a94a3",
                                    width=max(2, n // 5))
                for y in (1.4, 2.1, 2.8):
                    d.line((n * 1.2, n * y, n * 2.8, n * y), fill="#aab3c0", width=max(2, n // 5))
                im = im.resize((n, n), Image.Resampling.LANCZOS)
            self._icons[ext, n] = ImageTk.PhotoImage(im)
        return self._icons[ext, n]

    def _double(self, _e=None):
        iid = self.list.identify_row(_e.y) if _e is not None and _e.type == tk.EventType.ButtonPress else self.list.focus()
        if iid not in self.rows:
            return "break"
        if not self.arc:
            self._open_item(Path(self.rows[iid]))
        elif iid[0] == "d":
            self.go(self.rows[iid])
        else:
            self.view(self.rows[iid])
        return "break"

    def _menu(self, e):
        iid = self.list.identify_row(e.y)
        if iid and iid not in self.list.selection():
            self.list.selection_set(iid)
        elif not iid:
            self.list.selection_set(())
        self._edit_end(True)
        self.list.focus_set()
        sel, a = self.picked(), self.arc
        if not a:
            self._popup_menu(self._list_menu(), e.x_root, e.y_root)
            return
        m = tk.Menu(self, tearoff=0, font=("Malgun Gothic", 9))
        if len(sel) == 1 and iid and iid[0] == "f":
            m.add_command(label="열어 보기", command=lambda: self.view(sel[0]))
        if sel:
            m.add_command(label="고른 것 풀기…", command=self.extract_picked)
            m.add_command(label="복사", accelerator="Ctrl+C", command=self._copy_inside)
            if a.can_edit:
                m.add_command(label="압축 파일에서 빼기", command=self.remove_picked)
            m.add_separator()
        if a.can_edit:
            m.add_command(label="붙여넣기 (파일 넣기)", accelerator="Ctrl+V", state="normal" if explorer.F.clip_has() else "disabled",
                          command=lambda: self._paste_here(False))
        m.add_command(label="알아서 풀기", command=self.smart)
        m.add_command(label="폴더 골라 풀기…", command=self.extract_to)
        m.tk_popup(e.x_root, e.y_root)

    # ------------------------------------------------------------ 파일 받기
    def take(self, paths: list[Path]):
        """끌어다 놓거나 명령으로 받은 파일들: 압축 파일이면 열고, 아니면 압축한다."""
        paths = [p for p in paths if p.exists()]
        if not paths:
            return
        arcs = [p for p in paths if p.is_file() and Z.is_archive_name(p)]
        if len(paths) == 1 and arcs:
            self.open(arcs[0])
        elif len(arcs) == len(paths):
            how = self.choose("압축 파일을 여러 개 놓았습니다", f"압축 파일 {len(arcs)}개를 어떻게 할까요?",
                              [("모두 풀기", "smart"), ("하나로 압축하기", "pack")])
            if how == "smart":
                self.smart_many(arcs)
            elif how:
                self.dlg_pack(paths)
        elif self.arc and self.arc.can_edit:
            how = self.choose("파일을 놓았습니다", f"'{self.arc.path.name}'에 넣을까요, 새로 압축할까요?",
                              [("여기에 넣기", "add"), ("새로 압축하기", "pack")])
            if how == "add":
                self.add(paths)
            elif how:
                self.dlg_pack(paths)
        else:
            self.dlg_pack(paths)

    def _dropped(self, e):
        if not self._dragging and self._job is None:
            paths = [Path(p) for p in self.tk.splitlist(e.data)]
            self.after(10, lambda: self.take(paths))
        return getattr(e, "action", None)

    def _take_out(self) -> list[Path]:
        """압축 안에서 고른 것을 임시 폴더에 꺼낸다. 못 하면 까닭을 알리고 빈 목록."""
        a, sel = self.arc, self.picked()
        if not a or not sel or self._job:
            return []
        items = Z.select(a, sel)
        if sum(e.size for e in items) > DRAG_LIMIT:
            self._msg("이렇게 꺼내기에는 너무 큽니다. [고른 것 풀기]를 눌러 주세요")
            return []
        if any(e.encrypted for e in items) and not a.password:
            self._msg("암호가 걸려 있습니다. [고른 것 풀기]를 눌러 주세요")
            return []
        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            d = Path(tempfile.mkdtemp(dir=self.session))
            Z.extract(a, d, sel, strip=self._base(sel))
            return list(d.iterdir())
        except Exception as e:  # noqa: BLE001
            self._msg(str(e).replace("\n", " "))
            return []
        finally:
            self.configure(cursor="")

    def _drag_out(self, _e):
        """목록에서 윈도우 탐색기나 왼쪽 탐색기로 끌기. 압축 안의 것은 임시 폴더에 풀어 그 파일을 넘긴다."""
        if not self.pick.dragging_out():  # 끌어서 여러 줄을 고르는 중
            return "refuse_drop"
        ps = self._take_out() if self.arc else [] if self._job or self._editor else self._items()
        if not ps:
            return "refuse_drop"
        self._dragging = True
        return ((COPY,), (DND_FILES,), tuple(str(p) for p in ps))

    # ---- 왼쪽 탐색기의 폴더에 놓기 ----
    def _tree_row(self, e) -> str:
        """놓을 수 있는 폴더 줄 (압축 파일과 그 안은 아님)."""
        node = self.tree.identify_row(e.y_root - self.tree.winfo_rooty())
        return node if node and self._node_path(node) and not self._is_arc(node) else ""

    def _tree_mark(self, node: str):
        old, self._drop_node = getattr(self, "_drop_node", ""), node
        if old != node:
            for n, on in ((old, False), (node, True)):
                if n and self.tree.exists(n):
                    self.tree.item(n, tags=tuple(x for x in self.tree.item(n, "tags") if x != "menu") + (("menu",) if on else ()))

    def _tree_drag(self, e):
        self._tree_mark(self._tree_row(e))
        return COPY

    def _tree_dropped(self, e):
        node, mine = self._tree_row(e), self._dragging
        self._tree_mark("")
        if not node:
            return self._dropped(e)
        if self._job is None:
            dest, paths = self._node_path(node), [Path(p) for p in self.tk.splitlist(e.data)]
            inside = (self.picked(),) if mine and self.arc else None
            self.after(250, lambda: self._put(dest, paths, inside))  # 끌기가 끝난 뒤에
        return COPY

    def _btn_dropped(self, e, key):
        """[파일 넣기]에 놓으면 연 압축 파일에 넣고, 압축 안의 것을 [빼기]에 놓으면 뺀다."""
        a, mine = self.arc, self._dragging
        if a and a.can_edit and self._job is None and mine == (key == "remove"):
            paths = [Path(p) for p in self.tk.splitlist(e.data)]
            self.after(250, self.remove_picked if key == "remove" else lambda: self.add(paths))
        elif key == "add" and not mine:
            self._msg("ZIP이나 7Z 압축 파일을 먼저 열어 주세요")
        return COPY

    def _put(self, dest: Path, paths: list[Path], inside=None):
        if inside:  # 열어 둔 압축 파일에서 끌어온 것: 그 폴더에 푼다
            self._extract(dest, inside[0], self._base(inside[0]))
            return
        name = paths[0].name + (f" 외 {len(paths) - 1}개" if len(paths) > 1 else "")
        how = self.choose("탐색기에 놓았습니다", f"{name}\n→ {dest}\n\n어떻게 할까요?",
                          [("옮기기", "move"), ("복사", "copy"), ("여기에 압축", "pack")])
        if how == "pack":
            self.dlg_pack(paths, dest)
        elif how:
            self._transfer(paths, dest, how == "move")

    def _drag_end(self):
        self._dragging = False

    @staticmethod
    def _base(names: list[str]) -> str:
        """고른 것들이 함께 들어 있는 폴더. 풀 때 이 앞부분은 뗀다."""
        ups = [n.split("/")[:-1] for n in names]
        out = []
        for parts in zip(*ups):
            if len(set(parts)) > 1:
                break
            out.append(parts[0])
        return "/".join(out)

    def ask_open(self, then=None):
        exts = " ".join(f"*.{e}" for e in Z.OPEN_EXTS) + " *.001"
        p = filedialog.askopenfilename(parent=self, title="압축 파일 열기", initialdir=self.cfg.get("folder") or None,
                                       filetypes=[("압축 파일", exts), ("모든 파일", "*.*")])
        if p:
            self.open(Path(p), then=then)

    def open(self, path: Path, password: str | None = None, cwd: str = "", then=None):
        path = explorer.long_name(path)

        def done(a):
            self.arc, self.cwd = a, cwd
            if not self._borrowed(a.path):  # 압축 안에서 꺼낸 압축 파일은 기억하지 않는다
                if self.folder != a.path.parent:
                    self.folder = a.path.parent
                self._outer = []
                self.cfg["folder"] = str(a.path.parent)
                self._visit(a.path)
                self._recent_add(a.path, RECENT_MAX)
            self._show()
            bad = [e.name for e in a.files if Z.disguised(e.name)]
            if bad:
                messagebox.showwarning(APP_NAME, "문서처럼 보이지만 실행 파일입니다. 열지 마세요.\n\n" + "\n".join(bad[:5]),
                                       parent=self)
            if then:
                then()
        self.run("여는 중", path.name, lambda job: Z.open_archive(path, password, job, self.session), done,
                 retry=lambda pw: self.open(path, pw, cwd, then))

    def reopen(self, then=None):
        if self.arc:
            self.open(self.arc.path, self.arc.password, self.cwd, then)

    # ------------------------------------------------------------ 풀기
    def _with_password(self, again):
        """암호를 물어 연 압축 파일에 기억하고 다시 한다."""
        def retry(pw):
            self.arc.password = pw
            again()
        return retry

    def _extract(self, dest: Path, names=None, strip="", then=None):
        a = self.arc

        def work(job):
            return Z.extract(a, dest, names, job, self._ask_clash, self._ask_salvage, strip)

        def done(r: Z.Result):
            text = f"파일 {r.files:,}개를 풀었습니다."
            self._after_extract([r])
            self._files_done({dest, dest.parent})
            self._msg(text + f"  {dest}")
            if self.v_open.get():
                open_with_windows(dest)
        self.run("푸는 중", a.path.name, work, then or done,
                 retry=self._with_password(lambda: self._extract(dest, names, strip, then)))

    def _after_extract(self, rs: list[Z.Result]):
        """깨져서 빠졌거나 안전 때문에 뺀 것이 있으면 알린다."""
        bad, links = [b for r in rs for b in r.bad], sum(r.links for r in rs)
        if bad:
            messagebox.showwarning(APP_NAME, "깨져서 못 푼 파일이 있습니다. 나머지는 풀었습니다.\n\n" + "\n".join(bad[:10])
                                   + (f"\n외 {len(bad) - 10}개" if len(bad) > 10 else ""), parent=self._front())
        if links:
            messagebox.showinfo(APP_NAME, f"다른 폴더를 가리키는 링크 {links}개는 안전을 위해 풀지 않았습니다.", parent=self._front())

    def _borrowed(self, p: Path) -> bool:
        return self.session in p.parents

    def smart(self):
        if self.arc and not self._dest():
            self.extract_to()
        elif self.arc:
            self._extract(Z.smart_dest(self.arc, self._dest()))
        elif self.picked_arcs():
            self.smart_many(self.picked_arcs())
        else:
            self.ask_open(self.smart)

    def _start_dir(self) -> str:
        return str(self._dest() or Path.home())

    def extract_to(self):
        if self.arc:
            d = filedialog.askdirectory(parent=self, title="어느 폴더에 풀까요?", initialdir=self._start_dir())
            if d:
                self._extract(Path(d))
        elif self.picked_arcs():
            self.extract_many(self.picked_arcs())
        else:
            self.ask_open(self.extract_to)

    def extract_many(self, paths: list[Path]):
        d = filedialog.askdirectory(parent=self, title="어느 폴더에 풀까요?", initialdir=str(self.place or paths[0].parent))
        if d:
            self.smart_many(paths, Path(d))

    def extract_picked(self):
        sel = self.picked()
        if self.arc and sel:
            d = self._dest() or filedialog.askdirectory(parent=self, title="고른 것을 어느 폴더에 풀까요?")
            if d:
                self._extract(Path(d), sel, self._base(sel))

    def view(self, name: str):
        """압축을 다 풀지 않고 한 파일만 임시로 꺼내 연다."""
        if Z.is_risky(name) and not messagebox.askyesno(
                APP_NAME, f"실행 파일입니다. 믿을 수 있는 곳에서 받은 것만 여세요.\n\n{name}\n\n정말 열까요?",
                icon="warning", default="no", parent=self):
            return
        d = Path(tempfile.mkdtemp(dir=self.session))

        def done(r):
            f = d / name.rpartition("/")[2]
            f = f if f.exists() else next((p for p in d.iterdir()), None)
            if f is None:
                return
            if Z.is_archive_name(f):
                a, cwd = self.arc, self.cwd  # 압축 안의 압축은 이 창에서 연다. [위로]로 돌아온다
                self.open(f, then=lambda: self._outer.append((a.path, a.password, cwd)))
                return
            try:
                open_with_windows(f)
                self._msg("임시로 꺼내 열었습니다. 고친 내용은 압축 파일에 저장되지 않습니다")
            except OSError as e:
                messagebox.showinfo(APP_NAME, f"이 파일을 열 프로그램이 없습니다.\n{f.name}\n({e.strerror})", parent=self)
        self._extract(d, [name], name.rpartition("/")[0], done)

    def smart_many(self, paths: list[Path], base: Path | None = None):
        """여러 압축 파일을 차례로 알아서 푼다 (base가 있으면 그 폴더에). 못 푼 것은 끝에 모아 알린다."""
        rs, fails = [], []
        base = base or self.place  # 둘 다 없으면 압축 파일이 있는 폴더

        def work(job):
            seen = set()
            for i, p in enumerate(paths):
                p = Z.first_volume(p)
                if p in seen:  # 나눠진 조각을 모두 골랐으면 한 번만 푼다
                    continue
                seen.add(p)
                self._prog.rename(p.name if len(paths) == 1 else f"({i + 1}/{len(paths)}) {p.name}")
                pw = None
                while True:
                    try:
                        a = Z.open_archive(p, pw, job, self.session)
                        a.password = pw
                        rs.append(Z.extract(a, Z.smart_dest(a, base), None, job, self._ask_clash, self._ask_salvage))
                        break
                    except Z.NeedPassword as e:
                        pw = self.ui(lambda e=e, p=p: self.ask_password(p.name, e.wrong))
                        if pw is None:
                            fails.append(f"{p.name}: 암호를 넣지 않았습니다")
                            break
                    except Z.ZipError as e:
                        fails.append(f"{p.name}: {e}")
                        break

        def done(_r):
            self._after_extract(rs)
            if fails:
                messagebox.showerror(APP_NAME, "풀지 못한 압축 파일이 있습니다.\n\n" + "\n\n".join(fails[:6]), parent=self._front())
            made = list(dict.fromkeys(r.dest for r in rs))
            if self.v_open.get() and len(made) == 1 and (not self.quick or made[0] != paths[0].parent):
                open_with_windows(made[0])  # 오른쪽 클릭했던 그 폴더라면 이미 열려 있다
            if not self.quick:
                self._files_done({x for r in rs for x in (r.dest, r.dest.parent)})
                self._msg(f"압축 파일 {len(rs)}개를 풀었습니다")
            self._finish()
        self.run("푸는 중" if base else "현재 폴더에 푸는 중", paths[0].name, work, done)

    def quick_smart(self, paths: list[Path]):
        self.smart_many(paths)

    # ------------------------------------------------------------ 넣기·빼기·검사·바꾸기
    def ask_add(self):
        if self.arc and self.arc.can_edit:
            fs = filedialog.askopenfilenames(parent=self, title="압축 파일에 넣을 파일")
            if fs:
                self.add([Path(f) for f in fs])

    def add(self, paths: list[Path]):
        a = self.arc

        def done(missed):
            self._missed(missed)
            self.cwd = ""
            self.reopen(lambda: self._msg(f"{len(paths)}개를 넣었습니다"))
        self.run("넣는 중", a.path.name, lambda job: Z.add_files(a, paths, job), done,
                 retry=self._with_password(lambda: self.add(paths)))

    def remove_picked(self):
        a, sel = self.arc, self.picked()
        if not (a and sel and a.can_edit):
            return
        n = len([e for e in Z.select(a, sel) if not e.is_dir])
        if messagebox.askyesno(APP_NAME, f"압축 파일에서 파일 {n:,}개를 뺄까요?\n되돌릴 수 없습니다.", icon="warning", default="no",
                               parent=self):
            self.run("빼는 중", a.path.name, lambda job: Z.remove(a, sel, job),
                     lambda _r: self.reopen(lambda: self._msg(f"파일 {n:,}개를 뺐습니다")),
                     retry=self._with_password(self.remove_picked))

    def test(self):
        a = self.arc
        if not a:
            if self.picked_arcs():
                self.open(self.picked_arcs()[0], then=self.test)
            return

        def done(bad):
            if bad:
                messagebox.showwarning(APP_NAME, "깨진 파일이 있습니다.\n\n" + "\n".join(bad[:10]), parent=self)
            else:
                messagebox.showinfo(APP_NAME, f"이상이 없습니다. 파일 {len(a.files):,}개를 모두 확인했습니다.", parent=self)
        self.run("검사하는 중", a.path.name, lambda job: Z.test(a, job), done, retry=self._with_password(self.test))

    def convert(self, out: Path | None = None):
        a = self.arc
        if not a and self.picked_arcs():
            self.open(self.picked_arcs()[0], then=self.convert)
            return
        if not a or a.kind == "ZIP":
            return
        if out is None:
            first = Z.unique(Path(self._start_dir()) / (Z.stem(a.path) + ".zip"))
            p = filedialog.asksaveasfilename(parent=self, title="ZIP으로 바꿔 저장", initialdir=str(first.parent),
                                             initialfile=first.name, defaultextension=".zip", filetypes=[("ZIP", "*.zip")])
            if not p:
                return
            out = Path(p)

        def done(r: Z.Packed):
            self._missed(r.missed)
            self._files_done({out.parent})
            note = "\n\n암호는 옮겨지지 않았습니다. 새 ZIP에는 암호가 없습니다." if a.encrypted else ""
            messagebox.showinfo(APP_NAME, f"ZIP으로 바꿨습니다. 원본은 그대로 두었습니다.\n\n{out.name} ({Z.human(r.size)}){note}",
                                parent=self)
            self.open(out)
        self.run("바꾸는 중", a.path.name, lambda job: Z.convert(a, out, None, job), done,
                 retry=self._with_password(lambda: self.convert(out)))

    # ------------------------------------------------------------ 압축하기
    def ask_pack(self):
        if self._items():
            self.dlg_pack(self._items())
            return
        how = self.choose("새로 압축하기", "무엇을 압축할까요? 창에 바로 끌어다 놓아도 됩니다.", [("파일 고르기", "file"), ("폴더 고르기", "dir")])
        if how == "file":
            fs = list(filedialog.askopenfilenames(parent=self, title="압축할 파일"))
        elif how == "dir":
            fs = [d] if (d := filedialog.askdirectory(parent=self, title="압축할 폴더")) else []
        else:
            return
        if fs:
            self.dlg_pack([Path(f) for f in fs])

    def dlg_pack(self, paths: list[Path], where: Path | None = None):
        paths = [p for p in paths if p.exists()]
        if not paths:
            self._finish()
            return None
        c = self.cfg.get("pack", {})
        d, body, foot = self._dialog("압축하기", 560, 560)
        self._pack_win = d
        one, parent = len(paths) == 1, paths[0].parent
        base = (paths[0].stem if paths[0].is_file() else paths[0].name) if one else (parent.name or "압축")
        v = {"name": tk.StringVar(value=base or "압축"), "dir": tk.StringVar(value=str(where or self.place or parent)),
             "at": tk.StringVar(value="other" if where or self.place else "here"),
             "fmt": tk.StringVar(value=c.get("fmt", "zip")), "level": tk.IntVar(value=c.get("level", 5)),
             "split": tk.IntVar(value=0), "mb": tk.StringVar(value=str(c.get("mb", 50))),
             "pw": tk.StringVar(), "pw2": tk.StringVar(), "see": tk.BooleanVar(value=False),
             "old": tk.BooleanVar(value=False), "hide": tk.BooleanVar(value=True),
             "junk": tk.BooleanVar(value=c.get("junk", False)), "each": tk.BooleanVar(value=False)}
        d.v = v

        what = self._card(body)
        names = ", ".join(p.name for p in paths[:3]) + (f" 외 {len(paths) - 3}개" if len(paths) > 3 else "")
        tk.Label(what, text=names, bg="white", fg=INK2, font=("Malgun Gothic", 10, "bold"), anchor="w", justify="left",
                 wraplength=int(480 * self.k)).pack(fill="x")
        size_lb = self._hint(what, "크기 세는 중…")

        def count():
            n = s = 0
            for p in paths:
                if p.is_file():
                    n, s = n + 1, s + p.stat().st_size
                else:
                    for _x, z in Z._walk(p):
                        n, s = n + 1, s + z
                        if n % 2000 == 0 and not alive[0]:
                            return
            self.q.put(("call", lambda: size_lb.winfo_exists() and size_lb.configure(text=f"파일 {n:,}개, {Z.human(s)}")))
        alive = [True]
        d.bind("<Destroy>", lambda e: e.widget is d and alive.__setitem__(0, False), add="+")
        threading.Thread(target=count, daemon=True).start()

        card = self._card(body)
        r = self._label_row(card, "파일 이름")
        ttk.Entry(r, textvariable=v["name"], font=FONT_UI).pack(side="left", fill="x", expand=True)
        ext_lb = tk.Label(r, bg="white", fg=INK2, font=FONT_UI)
        ext_lb.pack(side="left", padx=(4, 0))
        r = self._label_row(card, "저장 위치")
        desk = next((p for n, p in shellicon.known_folders() if n == "바탕 화면"), None)
        ats = [("here", "현재 폴더")] + [("desk", "바탕 화면")] * bool(desk) + [("other", "다른 폴더…")]
        self._choices(r, v["at"], [x for x, _n in ats], 11, 3, [n for _x, n in ats])
        dir_lb = self._hint(card, pady=(0, 2))
        at_was = [v["at"].get()]

        def pick(*_a):
            """저장 위치 단추. [다른 폴더…]는 누를 때마다 폴더를 고른다."""
            at = v["at"].get()
            if at == "other":
                p = filedialog.askdirectory(parent=d, title="압축 파일을 저장할 폴더", initialdir=v["dir"].get())
                if not p:
                    if at_was[0] != "other":
                        v["at"].set(at_was[0])
                    return
                v["dir"].set(str(Path(p)))
            else:
                v["dir"].set(str(parent if at == "here" else desk))
            at_was[0] = at
        v["at"].trace_add("write", pick)
        r = self._label_row(card, "형식")
        self._choices(r, v["fmt"], ("zip", "7z"), 15, 2, ("ZIP (누구나 열림)", "7Z (더 작게)"))
        r = self._label_row(card, "압축 정도")
        self._choices(r, v["level"], (1, 5, 9), 9, 3, ("빠르게", "보통", "최대로"))
        r = self._label_row(card, "나누기")
        self._choices(r, v["split"], [s for _n, s in SPLITS], 6, 6, [n for n, _s in SPLITS])
        mb_row = self._label_row(card, "")
        ttk.Entry(mb_row, textvariable=v["mb"], width=8, font=FONT_UI, justify="right").pack(side="left")
        tk.Label(mb_row, text="MB씩 나눕니다", bg="white", fg=INK2, font=("Malgun Gothic", 9)).pack(side="left", padx=4)

        lock = self._card(body)
        r = self._label_row(lock, "암호")
        e1 = ttk.Entry(r, textvariable=v["pw"], show="●", width=16, font=FONT_UI)
        e1.pack(side="left")
        tk.Label(r, text="한 번 더", bg="white", fg=SUB, font=("Malgun Gothic", 9)).pack(side="left", padx=(10, 4))
        e2 = ttk.Entry(r, textvariable=v["pw2"], show="●", width=16, font=FONT_UI)
        e2.pack(side="left")
        ttk.Checkbutton(r, text="보기", variable=v["see"], style="White.TCheckbutton").pack(side="left", padx=8)
        opt = tk.Frame(lock, bg="white")
        opt.pack(fill="x")
        old = ttk.Checkbutton(opt, text="윈도우 탐색기에서도 열리게 (보안이 약한 옛 암호)", variable=v["old"], style="White.TCheckbutton")
        hide = ttk.Checkbutton(opt, text="파일 이름도 암호로 숨기기", variable=v["hide"], style="White.TCheckbutton")
        pw_hint = self._hint(lock, "비워 두면 암호 없이 압축합니다.")

        more = self._card(body, pady=(0, 0))
        ttk.Checkbutton(more, text="캐드 백업·임시 파일 빼기 (.bak .dwl .dwl2 .sv$ .ac$, Thumbs.db 등)", variable=v["junk"],
                        style="White.TCheckbutton").pack(anchor="w")
        if not one:
            ttk.Checkbutton(more, text=f"하나씩 따로 압축하기 (압축 파일 {len(paths)}개)", variable=v["each"],
                            style="White.TCheckbutton").pack(anchor="w", pady=(4, 0))

        def paint(*_a):
            ext_lb.configure(text="." + v["fmt"].get() if not v["each"].get() else "(각자 이름)")
            p = v["dir"].get()
            say = {"here": "현재 폴더에 압축합니다", "desk": "바탕 화면에 압축합니다"}.get(v["at"].get(), "고른 폴더에 압축합니다")
            dir_lb.configure(text=f"{say}  ·  {p if len(p) <= 50 else '…' + p[-49:]}")
            mb_row.pack(fill="x", pady=3) if v["split"].get() == -1 else mb_row.pack_forget()
            show = "" if v["see"].get() else "●"
            e1.configure(show=show)
            e2.configure(show=show)
            pw = v["pw"].get()
            for w, on in ((old, pw and v["fmt"].get() == "zip"), (hide, pw and v["fmt"].get() == "7z")):
                w.pack(anchor="w", pady=(2, 0)) if on else w.pack_forget()
            if not pw:
                opt.configure(height=1)
            why = Z.check_password(pw) if pw else ""
            if not pw:
                pw_hint.configure(text="비워 두면 암호 없이 압축합니다.", fg=SUB)
            elif why:
                pw_hint.configure(text="암호는 영문, 숫자, 기호로만 정해 주세요 (한글·빈칸·큰따옴표 안 됨).", fg=RED)
            elif v["pw2"].get() != pw:
                pw_hint.configure(text="두 칸에 같은 암호를 넣어 주세요.", fg=RED if v["pw2"].get() else SUB)
            else:
                pw_hint.configure(text="암호를 잊으면 아무도 풀 수 없습니다. 꼭 적어 두세요.", fg=SUB)
        for x in v.values():
            x.trace_add("write", paint)
        paint()

        def go(_e=None):
            pw = v["pw"].get()
            try:
                mb = float(v["mb"].get()) if v["split"].get() == -1 else v["split"].get()
                if mb < 0 or (v["split"].get() == -1 and mb < 0.1):
                    raise ValueError
            except ValueError:
                messagebox.showinfo(APP_NAME, "나눌 크기를 0.1 이상의 숫자로 넣어 주세요.", parent=d)
                return
            name = v["name"].get().strip().rstrip(".")
            if pw and (Z.check_password(pw) or v["pw2"].get() != pw):
                messagebox.showinfo(APP_NAME, Z.check_password(pw) or "두 칸의 암호가 다릅니다. 다시 넣어 주세요.", parent=d)
                return
            fmt = v["fmt"].get()
            if not v["each"].get() and (not name or Z._BAD_NAME.search(name) or "/" in name or "\\" in name):
                messagebox.showinfo(APP_NAME, '파일 이름을 확인해 주세요. \\ / : * ? " < > | 는 쓸 수 없습니다.', parent=d)
                return
            if name.lower().endswith("." + fmt):
                name = name[:-len(fmt) - 1]
            o = Z.Options(fmt, v["level"].get(), pw, v["old"].get(), v["hide"].get(), mb, v["junk"].get())
            folder = Path(v["dir"].get())
            self.cfg["pack"] = {"fmt": fmt, "level": o.level, "junk": o.skip_junk, "mb": v["mb"].get()}
            if v["each"].get():
                jobs = [(None, [p]) for p in paths]
            else:
                out = folder / f"{name}.{fmt}"
                there = out if out.exists() else out.with_name(out.name + ".001")
                if there.exists():
                    how = self.choose("같은 이름이 있습니다", f"'{there.name}' 파일이 이미 있습니다.",
                                      [("새 이름으로 저장", "new"), ("덮어쓰기", "over")], d)
                    if how is None:
                        return
                    if how == "new":
                        i = 2
                        while any((folder / f"{name} ({i}).{fmt}{x}").exists() for x in ("", ".001")):
                            i += 1
                        out = folder / f"{name} ({i}).{fmt}"
                jobs = [(out, paths)]
            d.done = True
            d.destroy()
            self._pack(jobs, folder, o)
        self._btn(foot, "압축하기", go, primary=True)
        self._btn(foot, "취소", d.destroy)
        d.bind("<Return>", go)
        d.go = go
        d.bind("<Destroy>", lambda e: e.widget is d and not getattr(d, "done", False) and self._finish(), add="+")
        return d

    def _pack(self, jobs, folder: Path, o: Z.Options):
        def work(job):
            rs = []
            for i, (out, files) in enumerate(jobs):
                if out is None:
                    f = files[0]
                    out = Z.unique(folder / f"{f.stem if f.is_file() else f.name}.{o.fmt}")
                    self._prog.rename(f"({i + 1}/{len(jobs)}) {out.name}")
                rs.append(Z.create(out, files, o, job))
            return rs

        def done(rs: list[Z.Packed]):
            self._missed([m for r in rs for m in r.missed])
            self._files_done({folder})
            made = [p for r in rs for p in r.paths]
            text = f"{made[0].name}" + (f" 외 {len(made) - 1}개" if len(made) > 1 else "")
            how = self.choose("압축했습니다", f"{text}\n{Z.human(sum(r.size for r in rs))}  ·  {folder}",
                              [("폴더 열기", "dir")] + ([] if self.quick else [("안을 보기", "view")]), cancel="닫기")
            if how == "dir":
                self._reveal(made[0])
            elif how == "view":
                self.open(made[0], o.password or None)
            self._finish()
        self.run("압축하는 중", jobs[0][0].name if jobs[0][0] else jobs[0][1][0].name, work, done)

    def _reveal(self, p: Path):
        """탐색기에서 그 파일을 골라 보여 준다."""
        if sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{p}"')  # noqa: S603
        else:
            open_with_windows(p.parent)

    def _missed(self, missed: list[str]):
        if missed:
            messagebox.showwarning(APP_NAME, "다른 프로그램이 쓰고 있거나 읽을 수 없어 빠진 파일이 있습니다.\n닫고 다시 압축해 주세요.\n\n"
                                   + "\n".join(missed[:10]), parent=self._front())

    # ------------------------------------------------------------ 오래 걸리는 일
    def run(self, title, name, work, done, retry=None):
        """work(job)을 뒤에서 하고 done(결과). 암호가 필요하면 물어서 retry(암호)."""
        if self._job:
            return
        job = self._job = Z.Job()
        prog = self._prog = progressdlg.ProgressWindow(self, title, name, self, BG, job.stop)
        job._step = prog.step

        def end(fn):
            def then():
                self._job = self._prog = None
                fn()
            self.q.put(("call", lambda: prog.close(then)))

        def need(e):
            pw = self.ask_password(name, e.wrong)
            if pw is None:
                self._finish()
            else:
                retry(pw)

        def body():
            try:
                r = work(job)
                end(lambda: done(r))
            except Z.Cancelled:
                end(lambda: (self._msg("그만두었습니다. 만들던 파일은 남기지 않았습니다"), self._finish()))
            except Z.NeedPassword as e:
                end(lambda e=e: need(e) if retry else self._fail(e))
            except Exception as e:  # noqa: BLE001
                if not isinstance(e, Z.ZipError):
                    self._log(traceback.format_exc())
                end(lambda e=e: self._fail(e))
        threading.Thread(target=body, daemon=True).start()

    def _fail(self, e: Exception):
        text = str(e)
        if isinstance(e, PermissionError):
            text = f"이 폴더에 쓸 수 없거나 파일이 다른 프로그램에서 열려 있습니다.\n{e.filename or ''}"
        elif not isinstance(e, Z.ZipError):
            text = f"문제가 생겼습니다. (오류기록.txt에 남겼습니다)\n\n{e}"
        messagebox.showerror(APP_NAME, text, parent=self._front())
        self._finish()

    def _finish(self):
        """오른쪽 클릭으로 시작했으면 할 일을 마치고 끝낸다."""
        if self.quick and not self._job:
            self.after(10, self._close)
        elif not self.quick and not self._here(self.tree.focus()):  # 열지 못했으면 고른 줄을 되돌린다
            self._tree_again()

    def ui(self, fn):
        """뒤에서 도는 일이 화면에 물어보고 답을 기다린다."""
        box, ev = [], threading.Event()

        def call():
            try:
                box.append(fn())
            finally:
                ev.set()
        self.q.put(("call", call))
        ev.wait()
        return box[0] if box else None

    def _ask_clash(self, names: list[str]) -> str | None:
        first = "\n".join(names[:4]) + (f"\n외 {len(names) - 4}개" if len(names) > 4 else "")
        return self.ui(lambda: self.choose("같은 이름의 파일이 있습니다", f"이미 있는 파일 {len(names):,}개를 어떻게 할까요?\n\n{first}",
                                           [("둘 다 남기기", "both"), ("덮어쓰기", "over"), ("건너뛰기", "skip")]))

    def _ask_salvage(self, bad: list[str]) -> bool:
        first = "\n".join(bad[:5])
        return bool(self.ui(lambda: self.choose("깨진 파일이 있습니다", f"풀지 못한 것:\n{first}\n\n성한 파일이라도 꺼낼까요?",
                                                [("성한 것만 꺼내기", "yes")])))

    # ------------------------------------------------------------ 창 공통
    def _front(self) -> tk.Misc:
        p = getattr(self, "_prog", None)
        return p.w if p and p.w.winfo_exists() else self

    def _dialog(self, title, w=520, h=300, parent=None):
        parent = parent or self
        d = tk.Toplevel(self)
        d.withdraw()
        d.title(title if not self.quick else f"{title} - {APP_NAME}")
        d.configure(bg=BG)
        try:
            d.iconbitmap(str(resource_dir() / "app.ico"))
        except Exception:  # noqa: BLE001
            pass
        w, h = int(w * self.k), int(h * self.k)
        if parent.winfo_viewable():
            d.transient(parent)
            at = parent.winfo_rootx() + max(0, (parent.winfo_width() - w) // 2), parent.winfo_rooty() + int(50 * self.k)
        else:
            at = (d.winfo_screenwidth() - w) // 2, (d.winfo_screenheight() - h) // 3
        winpos.place(d, w, h, at)
        d.bind("<Escape>", lambda e: d.destroy())
        body = tk.Frame(d, bg=BG, padx=14, pady=10)
        foot = tk.Frame(d, bg=BG, padx=14, pady=10)
        foot.pack(fill="x", side="bottom")
        body.pack(fill="both", expand=True)
        d.deiconify()
        if self.quick:
            d.lift()
            d.focus_force()

        def grab():
            try:
                if d.winfo_exists():
                    d.grab_set()
            except tk.TclError:  # 아직 화면에 안 떴다
                d.after(30, grab)
        d.after(20, grab)
        return d, body, foot

    def _wait(self, d):
        """창이 닫힐 때까지 기다리고, 뒤에 있던 진행 창이 다시 잡게 한다."""
        self.wait_window(d)
        p = self._front()
        if p is not self:
            p.grab_set()

    def choose(self, title, text, options, parent=None, cancel="취소"):
        """단추로 고르기. 고른 값이나 None(취소). 첫 단추가 주황."""
        lines = text.count("\n") + 1 + len(text) // 46
        d, body, foot = self._dialog(title, 440, 96 + 20 * lines, parent or self._front())
        d.resizable(False, False)
        tk.Label(body, text=text, bg=BG, fg=INK2, font=FONT_UI, justify="left", anchor="nw",
                 wraplength=int(405 * self.k)).pack(fill="both", expand=True)
        got = []

        def pick(x):
            got.append(x)
            d.destroy()
        self._btn(foot, cancel, d.destroy)
        bs = [self._btn(foot, label, lambda x=val: pick(x), primary=i == 0, side="left") for i, (label, val) in enumerate(options)]
        d.buttons = {val: b for (_l, val), b in zip(options, bs)}
        self._choice = d
        d.bind("<Return>", lambda e: pick(options[0][1]))
        self._wait(d)
        return got[0] if got else None

    def ask_password(self, name: str, wrong: bool = False) -> str | None:
        d, body, foot = self._dialog("암호", 400, 172, self._front())
        d.resizable(False, False)
        tk.Label(body, text=name, bg=BG, fg=INK2, font=("Malgun Gothic", 9, "bold"), anchor="w").pack(fill="x")
        tk.Label(body, text="암호가 맞지 않습니다. 다시 넣어 주세요." if wrong else "암호가 걸려 있습니다. 암호를 넣어 주세요.", bg=BG,
                 fg=RED if wrong else SUB, font=("Malgun Gothic", 9), anchor="w").pack(fill="x", pady=(2, 6))
        v, see, got = tk.StringVar(), tk.BooleanVar(value=False), []
        r = tk.Frame(body, bg=BG)
        r.pack(fill="x")
        e = ttk.Entry(r, textvariable=v, show="●", font=FONT_UI)
        e.pack(side="left", fill="x", expand=True)
        tk.Checkbutton(r, text="보기", variable=see, bg=BG, activebackground=BG, font=("Malgun Gothic", 9),
                       command=lambda: e.configure(show="" if see.get() else "●")).pack(side="left", padx=(6, 0))

        def ok(_e=None):
            if v.get():
                got.append(v.get())
                d.destroy()
        self._btn(foot, "확인", ok, primary=True)
        self._btn(foot, "취소", d.destroy)
        d.bind("<Return>", ok)
        d.v, d.ok = v, ok
        self._choice = d
        d.after(60, lambda: e.winfo_exists() and e.focus_force())
        self._wait(d)
        return got[0] if got else None

    def _popup(self, btn, title):
        pop = tk.Toplevel(self)
        pop.wm_overrideredirect(True)
        pop.configure(bg=LINE)
        body = tk.Frame(pop, bg="white", padx=12, pady=10)
        body.pack(padx=1, pady=1)
        tk.Label(body, text=title, bg="white", fg=INK2, font=("Malgun Gothic", 10, "bold")).pack(anchor="w", pady=(0, 6))

        def place():
            self._hint(body, "창 밖을 누르면 닫힙니다", pady=(8, 0))
            pop.update_idletasks()
            x = btn.winfo_rootx() - 10
            x = min(x, self.winfo_rootx() + self.winfo_width() - pop.winfo_reqwidth() - 8)
            pop.geometry(f"+{x}+{btn.winfo_rooty() + btn.winfo_height() + 4}")

            def outside(e):
                x0, y0 = pop.winfo_rootx(), pop.winfo_rooty()
                if not (x0 <= e.x_root < x0 + pop.winfo_width() and y0 <= e.y_root < y0 + pop.winfo_height()):
                    pop.destroy()
            pop.bind("<ButtonPress-1>", outside, add="+")
            pop.bind("<Escape>", lambda e: pop.destroy())
            pop.after(10, lambda: (pop.grab_set(), pop.focus_set()) if pop.winfo_exists() else None)
        return pop, body, place

    def pop_extract(self, btn):
        _pop, body, place = self._popup(btn, "풀기 설정")
        self._choices(body, self.v_open, (True, False), 18, 1, ("풀고 나서 폴더 열기", "풀기만 하기"))
        place()

    def pop_recent(self, btn):
        pop, body, place = self._popup(btn, "최근에 연 압축 파일")
        rec = [Path(r) for r in self.cfg.get("recent", [])]
        if not rec:
            self._hint(body, "아직 없습니다")
        for p in rec:
            lb = tk.Label(body, text=f"{p.name}    {p.parent}"[:80], bg="white", fg=INK2, font=("Malgun Gothic", 9), anchor="w",
                          cursor="hand2", padx=6, pady=2)
            lb.pack(fill="x")
            lb.bind("<Enter>", lambda e, w=lb: w.configure(bg=SOFT))
            lb.bind("<Leave>", lambda e, w=lb: w.configure(bg="white"))
            lb.bind("<Button-1>", lambda e, p=p: (pop.destroy(), self.open(p)))
        place()

    @staticmethod
    def _choices(body, var, values, width=6, cols=4, labels=None):
        """붙어 있는 단추 묶음. 고른 것은 파랑으로 채운다."""
        f = tk.Frame(body, bg=SEG_LINE)
        f.pack(anchor="w")
        bs = []
        for i, val in enumerate(values):
            b = tk.Radiobutton(f, text=str(labels[i] if labels else val), value=val, variable=var, indicatoron=False,
                               width=width, font=("Malgun Gothic", 9), bg="white", fg=INK2, selectcolor=PICK,
                               activebackground=SOFT, relief="flat", offrelief="flat", bd=0, padx=6, pady=3, cursor="hand2")
            b.grid(row=i // cols, column=i % cols, padx=(1 if i % cols == 0 else 0, 1), pady=(1 if i < cols else 0, 1),
                   sticky="nsew")
            bs.append((b, val))

        def paint(*_a):
            now = var.get()
            for b, val in bs:
                if b.winfo_exists():
                    on = now == val
                    b.configure(fg="white" if on else INK2, activeforeground="white" if on else INK2,
                                activebackground=PICK if on else SOFT)
        tid = var.trace_add("write", paint)
        f.bind("<Destroy>", lambda e: e.widget is f and var.trace_remove("write", tid), add="+")
        paint()
        return f

    @staticmethod
    def _card(parent, pady=(0, 8)):
        outer = tk.Frame(parent, bg=CARD_LINE)
        outer.pack(fill="x", pady=pady)
        card = tk.Frame(outer, bg="white", padx=14, pady=8)
        card.pack(fill="both", expand=True, padx=1, pady=1)
        return card

    @staticmethod
    def _hint(parent, text="", **pack):
        lb = tk.Label(parent, text=text, bg=parent["bg"], fg=SUB, font=("Malgun Gothic", 8), anchor="w", justify="left")
        lb.pack(fill="x", **(pack or {"pady": (0, 2)}))
        return lb

    @staticmethod
    def _label_row(parent, label):
        r = tk.Frame(parent, bg=parent["bg"])
        r.pack(fill="x", pady=3)
        tk.Label(r, text=label, bg=parent["bg"], fg="#444", font=("Malgun Gothic", 9), width=9, anchor="w").pack(side="left")
        return r

    @staticmethod
    def _btn(parent, text, cmd, primary=False, side="right", small=False):
        size = 9 if small else 10
        if primary:
            b = tk.Button(parent, text=text, command=cmd, font=("Malgun Gothic", size, "bold"), bg=ORANGE, fg="white",
                          activebackground="#ff9150", activeforeground="white", relief="flat", padx=18, pady=5,
                          cursor="hand2", bd=0, highlightthickness=0)
            b.pack(side=side, padx=4)
        else:
            f = tk.Frame(parent, bg=BTN_LINE, padx=1, pady=1)  # 얇은 테두리
            b = tk.Button(f, text=text, command=cmd, font=("Malgun Gothic", size), bg="white", fg=INK2,
                          activebackground=SOFT, activeforeground=INK2, relief="flat", padx=10 if small else 14,
                          pady=2 if small else 4, cursor="hand2", bd=0, highlightthickness=0)
            b.pack()
            f.pack(side=side, padx=4)
        return b

    # ------------------------------------------------------------ 기타
    def make_default(self):
        """기본 프로그램은 윈도우가 사람에게만 고르게 한다. 고르는 화면을 열어 준다."""
        if messagebox.askokcancel(APP_NAME, "윈도우 설정의 기본 앱 화면을 엽니다.\n\nB급zip을 고른 뒤 .zip, .7z, .alz, .egg 등을 B급zip으로 바꾸면 "
                                            "더블클릭할 때 B급zip으로 열립니다.", parent=self):
            url = "ms-settings:defaultapps"
            try:
                if sys.getwindowsversion().build >= 22000:
                    import winreg
                    who = "User"
                    try:  # 모든 사용자용으로 설치했는지
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\RegisteredApplications") as k:
                            winreg.QueryValueEx(k, APP_NAME)
                        who = "Machine"
                    except OSError:
                        pass
                    url += f"?registeredApp{who}=" + urllib.parse.quote(APP_NAME)
                open_with_windows(url)
            except (OSError, AttributeError):
                self._msg("윈도우 설정 > 앱 > 기본 앱에서 바꿀 수 있습니다")

    def _msg(self, text):
        if not self.quick:
            self.status.configure(text=text)

    def _log(self, tb):
        try:
            with open(app_data_dir() / "오류기록.txt", "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + APP_VERSION + "\n" + tb + "\n")
        except OSError:
            pass

    def report_callback_exception(self, exc, val, tb):
        self._log("".join(traceback.format_exception(exc, val, tb)))
        try:
            messagebox.showerror(APP_NAME, f"문제가 생겼습니다.\n\n{val}\n\n(오류기록.txt에 남겼습니다)", parent=self._front())
        except tk.TclError:
            pass
        self._finish()

    def _sweep(self):
        """지난번에 열어 본 임시 파일 치우기 (사흘 지난 것)."""
        for d in temp_root().glob("열어보기_*"):
            try:
                if d != self.session and time.time() - d.stat().st_mtime > 3 * 86400:
                    Z.drop(d)
            except OSError:
                pass

    def _save_cfg(self):
        try:
            (app_data_dir() / "설정.json").write_text(json.dumps(self.cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def _close(self):
        if self._files_busy:
            self._msg("파일 작업이 끝나면 닫습니다")
            self.after(200, self._close)
            return
        if self._job:
            self._job.stop()
            self.after(200, self._close)
            return
        self.cfg["open_after"] = bool(self.v_open.get())
        if not self.quick:
            self.cfg["recent_open"] = bool(self.tree.item(self._recent_node, "open"))
        self._save_cfg()
        shutil.rmtree(self.session, ignore_errors=True)  # 아직 열려 있는 파일은 다음에 치운다
        self.destroy()

    # ------------------------------------------------------------ 업데이트
    def check_update(self, manual=False):
        self.upd_btn.configure(state="disabled")

        def go():
            try:
                rel = updater.check(APP_VERSION)
                self.q.put(("call", lambda: self._found(rel, manual)))
            except updater.UpdateUnavailable as e:
                self.q.put(("call", lambda e=e: self._no_update(e, manual)))
        threading.Thread(target=go, daemon=True).start()

    def _no_update(self, e, manual):
        self.upd_btn.configure(state="normal")
        if manual and messagebox.askyesno(APP_NAME, f"{e}\n\n다운로드 페이지를 열까요?", parent=self):
            webbrowser.open(updater.PAGE_URL)

    def _found(self, rel, manual):
        self.upd_btn.configure(state="normal")
        if rel is None:
            if manual:
                messagebox.showinfo(APP_NAME, f"지금 최신 버전(v{APP_VERSION})을 쓰고 있습니다.", parent=self)
            return
        if self._job:  # 일하는 중에는 묻지 않는다
            return
        notes = f"\n\n바뀐 점:\n{rel.notes[:600]}" if rel.notes else ""
        if not messagebox.askyesno(APP_NAME, f"새 버전 v{rel.version}이 나왔습니다. (지금 v{APP_VERSION}){notes}\n\n"
                                             "지금 업데이트할까요? 받은 뒤 프로그램이 잠시 닫혔다가 다시 열립니다.", parent=self):
            return

        def work(job):
            return updater.download(rel, lambda n, t: job.step(n / t if t else None, "새 버전 받는 중"))

        def done(path):
            updater.run_installer(path)
            self.after(300, self._close)
        self.run("업데이트", f"{APP_NAME} {rel.version}", work, done)

    def _poll(self):
        try:
            while True:
                _kind, fn = self.q.get_nowait()
                self.after_idle(fn)  # 묻는 창이 떠 있는 동안에도 다음 소식을 받게 따로 부른다
        except queue.Empty:
            pass
        self.after(40, self._poll)
