"""B급뷰 - 사진 보기·표시하기·정리·사진대지 만들기 윈도우 프로그램. 업종에 맞춰 기능 이름과 자주 쓰는 말이 바뀐다."""
from __future__ import annotations

import json
import os
import queue
import re
import string
import sys
import threading
import traceback
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import appframe
import cadcore
import fileui
import markdlg
import photocore as P
import formsheet
import photosheet
import progressdlg
import renamedlg
import sheetdlg
import shellicon
import videocore as V
import updater
import winpos
import works
from iconbutton import INK, IconButton, IconSet

APP_NAME = "B급뷰"
APP_VERSION = "1.8.4"
FONT_UI = ("Malgun Gothic", 10)
BG = "#f6f7f9"   # B급PDF 1.9 와 같은 바탕
VIEW_BG = "#e4e6ea"
ACCENT = "#1f5aa6"
ORANGE = "#ff7a2f"
LINE = "#c9ccd3"
# 기능 창 공통 (1.7.7 추천안 C: 연회색 바탕 + 흰 칸, 고른 것은 파랑, 실행은 주황, 나머지 단추는 테두리)
INK2 = "#202936"       # 기본 글자
SUB = "#59677A"        # 설명 글자 (예전 #888 보다 진하게)
PICK = "#2F64AD"       # 고른 것
SOFT = "#eef3fa"       # 마우스를 올렸을 때·후보 단추
SEG_LINE = "#cfd3d9"   # 단추 묶음 테두리
BTN_LINE = "#c3c8cf"   # 보조 단추 테두리
CARD_LINE = "#dde2e9"  # 흰 칸 테두리
LONG_PRESS_MS = 500
TOOL_TINT = {"map": "#d6453d"}  # 기능 줄 아이콘 색 (나머지는 먹색 → 짙은 남회색 입체)
GAP = 16          # 기능 줄 묶음 사이 간격 (B급PDF 편집 줄과 같게)
THUMB = 92
CELL_W, CELL_H = 112, 124

SHEET_PER = sheetdlg.PER
LONG_SIDES = (0, 3840, 2560, 1920, 1280, 1024, 800)
FORMATS = ("원래대로", "JPG", "PNG")
RADII = (100, 300, 500, 1000, 3000)
SHEET_FORMATS = sheetdlg.FORMATS  # PDF, 엑셀, 한글
GROUP_MODES = ("현장+날짜", "현장만", "날짜만")
SLIDE_SECS = (2, 3, 5, 8)


def _untrace(var, tid) -> None:
    try:
        var.trace_remove("write", tid)
    except (tk.TclError, ValueError):
        pass


class LinedButton(tk.Frame):
    """얇은 테두리가 있는 흰 단추. 윈도우의 Tk 단추는 테두리 색을 못 바꿔서 1px 틀로 감싼다.
    글자·상태·누르기(configure, cget, ["text"], invoke)는 안의 단추로 넘긴다."""

    def __init__(self, parent, **kw):
        super().__init__(parent, bg=BTN_LINE, padx=1, pady=1)
        self.btn = tk.Button(self, **kw)
        self.btn.pack(fill="both", expand=True)

    def configure(self, cnf=None, **kw):
        return self.btn.configure(cnf, **kw)

    config = configure

    def cget(self, key):
        return self.btn.cget(key)

    def __getitem__(self, key):
        return self.btn.cget(key)

    def __setitem__(self, key, value):
        self.btn.configure({key: value})

    def invoke(self):
        return self.btn.invoke()


def radius_label(r: int) -> str:
    return f"{r // 1000}km" if r >= 1000 and r % 1000 == 0 else f"{r}m"


def settings_path() -> Path:
    return P.app_data_dir() / "설정.json"


RECENT_MAX = 8  # 최근에 연 폴더를 몇 개까지 보여 줄지


def load_settings() -> dict:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def save_settings(d: dict) -> None:
    try:
        settings_path().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def human_size(n: int) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f}{u}" if u == "B" else f"{n:.1f}{u}"
        n /= 1024
    return ""


class App(fileui.FileUI, tk.Tk):
    cell_size = CELL_W, CELL_H

    def __init__(self, start: str | None = None):
        super().__init__()
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        appframe.color_title(self)
        try:
            self.iconbitmap(str(P.resource_dir() / "app.ico"))
        except Exception:  # noqa: BLE001
            pass
        k = max(1.0, self.winfo_fpixels("1i") / 96)
        w, h = winpos.place(self, int(1360 * k), int(860 * k))
        self.minsize(min(int(1100 * k), w), min(int(640 * k), h))
        self.configure(bg=BG)
        self.q: queue.Queue = queue.Queue()
        self.cfg = load_settings()
        self.folder: Path | None = None
        self.files: list[Path] = []
        self.cur = -1
        self.sel: list[int] = []          # 고른 순서대로 (사진대지 순서)
        self._auto_sel = False            # True = 그냥 클릭으로 한 장만 고른 상태 (기능 대상은 폴더 전체)
        self._anchor = 0                  # Shift+클릭 이어 고르기의 시작점
        self.img: Image.Image | None = None
        self.zoom: float | None = None    # None = 화면 맞춤
        self.pan = [0.0, 0.0]
        self._ph = None
        self._thumbs: dict[int, ImageTk.PhotoImage] = {}
        self._gen = 0
        self._full = False
        self._slide = None
        self._info_cache: dict[Path, P.PhotoInfo] = {}
        self._style()
        self.icons = IconSet(self, style="solid")  # 기능 줄은 꽉 찬 그림 (B급PDF 1.9)
        P.CAD_STYLE = self.cfg.get("cad_style") if self.cfg.get("cad_style") in cadcore.STYLES else cadcore.DEFAULT_STYLE
        self._cad_job = 0
        self._img_lo = None   # 도면: 화면 맞춤용 작은 그림
        self._cad_info: dict[Path, cadcore.CadInfo] = {}
        self._cad_asked = False
        self._vars()
        self._build()
        self._keys()
        self.after(60, self._poll)
        self.after(2500, lambda: self.check_update(manual=False))
        self.protocol("WM_DELETE_WINDOW", self._close)
        st = Path(start) if start else None
        if st and st.exists():
            self.after(50, lambda: self.open_path(st))
        elif self.cfg.get("folder") and Path(self.cfg["folder"]).is_dir():
            self.after(50, lambda: self.load_folder(Path(self.cfg["folder"])))
        else:
            self.after(50, self._draw_empty)

    # ------------------------------------------------------------ 화면 틀
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("vista" if os.name == "nt" else "clam")
        except Exception:  # noqa: BLE001
            pass
        for el in ("TLabel", "TRadiobutton", "TCheckbutton", "TButton", "TCombobox", "TEntry", "TSpinbox"):
            st.configure(el, font=FONT_UI)
        st.configure("TFrame", background=BG)
        st.configure("TLabel", background=BG)
        st.configure("Head.TLabel", font=("Malgun Gothic", 10, "bold"), foreground=ACCENT, background=BG)
        st.configure("Treeview", font=("Malgun Gothic", 9), rowheight=int(22 * max(1, self.winfo_fpixels("1i") / 96)))

    def _vars(self):
        c = self.cfg
        self.v_per = tk.IntVar(value=c.get("sheet_per", 2))
        self.v_land = tk.BooleanVar(value=c.get("sheet_land", False))
        self.v_paper = tk.StringVar(value=c.get("sheet_paper") if c.get("sheet_paper") in ("A4", "A3") else "A4")
        self.v_sfmt = tk.StringVar(value=c.get("sheet_fmt") if c.get("sheet_fmt") in SHEET_FORMATS else SHEET_FORMATS[0])
        self.v_form = tk.StringVar(value=c.get("sheet_form", ""))   # 사진대지 양식 이름 ("" = 기본)
        self.v_project = tk.StringVar(value=c.get("project", ""))
        self.v_long = tk.IntVar(value=c.get("long", 1920))
        self.v_fmt = tk.StringVar(value=c.get("fmt", "원래대로"))
        self.v_quality = tk.IntVar(value=c.get("quality", 90))
        self.v_radius = tk.IntVar(value=c.get("radius", 300))
        self.v_group = tk.StringVar(value=c.get("group", "현장+날짜"))
        self.v_move = tk.BooleanVar(value=False)
        self.v_pattern = tk.StringVar(value=c.get("pattern", P.PATTERNS[0]))
        self.v_site = tk.StringVar(value=c.get("site", ""))
        self.v_work = tk.StringVar(value=works.pick(c))
        self.v_slide = tk.IntVar(value=c.get("slide", 3))
        self.v_sort = tk.StringVar(value=c.get("sort", "이름"))
        for v in (self.v_per, self.v_land, self.v_paper, self.v_sfmt, self.v_form, self.v_long, self.v_fmt, self.v_radius,
                  self.v_group, self.v_pattern, self.v_slide):
            v.trace_add("write", lambda *a: self._refresh_descs())

    def _icon_cell(self, parent, name, label, command, color="black", long_press=None):
        """맨 윗줄: 이름이 위, 얇은 선 아이콘이 아래 (B급PDF 1.9 와 같은 모양)."""
        f = tk.Frame(parent, bg=BG)
        lab = tk.Label(f, text=label, bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold"))
        lab.pack()
        b = IconButton(f, self.icons, name, command, color=color, bg=BG, kind="square",
                       long_press=long_press, long_ms=LONG_PRESS_MS, long_runs=False)
        b.pack()
        lab.bind("<ButtonPress-1>", b._press)
        lab.bind("<ButtonRelease-1>", lambda e, b=b: b._release(self._fake_inside()))
        f.pack(side="left", padx=3)
        return b

    def _vsep(self, parent):
        tk.Frame(parent, bg=LINE, width=1).pack(side="left", fill="y", padx=6, pady=8)

    def _tool_cell(self, parent, key, icon, label, cmd, color="gray", long=None, desc=""):
        """기능 줄: 꽉 찬 그림 + 아래 이름. 마우스를 올리면 설명이 사진 위 안내 줄에 나온다."""
        f = tk.Frame(parent, bg=BG)
        b = IconButton(f, self.icons, icon, cmd, color=color, bg=BG, kind="small",
                       long_press=long, long_ms=LONG_PRESS_MS, long_runs=False)
        b.pack()
        b._ib_zoom = 1.0
        b.set_tint(TOOL_TINT.get(key, INK))  # B급PDF 1.9.6 처럼 빛·그림자 입체 (지도 핀만 빨강)
        lab = tk.Label(f, text=label, bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold"))
        lab.pack()
        lab.bind("<ButtonPress-1>", b._press)
        lab.bind("<ButtonRelease-1>", lambda e, b=b: b._release(self._fake_inside()))
        if key not in self._descs:
            self._descs[key] = tk.StringVar(value=desc)
        v = self._descs[key]
        for w in (b, lab):
            w.bind("<Enter>", lambda e, k=key, v=v, long=long: self._hover_hint(
                self._hint_text(k, v.get(), long is not None)), add="+")
            w.bind("<Leave>", lambda e: self._hover_hint(None), add="+")
        self._btns[key] = b
        return f

    def _hint_text(self, key, desc, has_long):
        name = self.HINT_NAMES.get(key, "")
        t = f"{name}: {desc}" if name and desc else (name or desc)
        t = t.replace("\n", "  ·  ")
        return t + ("   (길게 누르면 설정)" if has_long else "")

    HINT_NAMES = {"organize": "현장별로 폴더 나누기", "rename": "이름 일괄 바꾸기", "rot_left": "왼쪽으로 돌려 저장",
                  "rot_right": "오른쪽으로 돌려 저장", "crop": "자르기", "mark": "사진에 표시하기",
                  "resize": "크기·형식 바꾸기", "sheet": "사진대지 만들기", "video": "동영상 만들기",
                  "map": "찍은 위치 지도", "cad": "캐드 도면 열기 (DWG·DXF)", "work": "업종 고르기"}

    def _hover_hint(self, text):
        """단추에 마우스를 올리면 무엇을 하는지 사진 위 줄에 보여 준다 (떼면 사진 정보로)."""
        if not hasattr(self, "tool_hint"):
            return
        if text:
            self.lbl_info.pack_forget()
            self.tool_hint.configure(text=text)
            self.tool_hint.pack(side="left", fill="x", expand=True, padx=(14, 0))
        else:
            self.tool_hint.pack_forget()
            self.lbl_info.pack(side="left", fill="x", expand=True, padx=(14, 0))

    @staticmethod
    def _fake_inside():
        class _E:
            x = y = 1
        return _E()

    def _build(self):
        self._descs: dict[str, tk.StringVar] = {}
        self._btns: dict[str, IconButton] = {}

        # ---- 맨 윗줄 ----
        self.bar = bar = tk.Frame(self, bg=BG, padx=8, pady=2)
        bar.pack(fill="x")
        self._icon_cell(bar, "open_folder", "폴더", self.ask_folder)
        self._icon_cell(bar, "open_file", "사진", self.ask_file)
        self._vsep(bar)
        self._icon_cell(bar, "prev", "이전", lambda: self.go(-1))
        self._icon_cell(bar, "next", "다음", lambda: self.go(1))
        self._vsep(bar)
        self._icon_cell(bar, "zoom_in", "확대", lambda: self.zoom_by(1.25))
        self._icon_cell(bar, "zoom_out", "축소", lambda: self.zoom_by(0.8))
        self._icon_cell(bar, "fit", "맞춤", self.zoom_fit)
        self._icon_cell(bar, "actual", "원래 크기", lambda: self.zoom_set(1.0))
        self._vsep(bar)
        self._icon_cell(bar, "fullscreen", "전체 화면", self.toggle_full)
        self._icon_cell(bar, "slideshow", "슬라이드쇼", self.slideshow, long_press=self.pop_slide)
        self._vsep(bar)
        self._icon_cell(bar, "trash", "휴지통", self.delete_current)
        f = tk.Frame(bar, bg=BG)
        f.pack(side="right")
        tk.Label(f, text="업데이트", bg=BG, fg=INK, font=("Malgun Gothic", 8, "bold")).pack()
        self.upd_btn = IconButton(f, self.icons, "update", lambda: self.check_update(True), color="black", bg=BG,
                                  kind="square")
        self.upd_btn.pack()
        tip = tk.Label(bar, text="단추를 길게 누르면 설정 창이 열립니다", bg=BG, fg=SUB, font=("Malgun Gothic", 8))
        tip.pack(side="right", padx=10)

        def fit_tip(e):  # 창이 좁으면 잘린 글 대신 안내를 감춘다
            room = e.width - sum(w.winfo_reqwidth() + 8 for w in bar.winfo_children() if w is not tip)
            show = room > tip.winfo_reqwidth() + 30
            if show != bool(tip.winfo_manager()):
                tip.pack(side="right", padx=10) if show else tip.pack_forget()
        bar.bind("<Configure>", fit_tip)
        # ---- 둘째 줄: 사진 기능 (일하는 순서대로 묶음: 정리 | 고치기 | 만들기 | 위치·도면 | 업종) ----
        self.edit_box = tk.Frame(self, bg=BG, padx=8)
        self.edit_box.pack(fill="x")
        self._build_edit_bar()
        self.bar_line = tk.Frame(self, bg=LINE, height=1)
        self.bar_line.pack(fill="x")

        self.status_box, self.status = appframe.make_status(self)

        # ---- 몸통: 왼쪽 폴더 | 가운데 사진 (회색 줄로 폭 조절). 오른쪽 기능 창은 둘째 줄로 옮김 (1.8.0) ----
        self.pw = pw = tk.PanedWindow(self, orient="horizontal", bg=LINE, sashwidth=4, bd=0, sashrelief="flat")
        pw.pack(fill="both", expand=True)
        self.left = self._build_left(pw)
        self.mid = self._build_mid(pw)
        pw.add(self.left, minsize=170, width=240)
        pw.add(self.mid, minsize=420, stretch="always")
        self._refresh_descs()

    # ---- 왼쪽: 폴더 나무 (윈도우 탐색기처럼) ----
    def _build_left(self, pw):
        f = tk.Frame(pw, bg=BG, padx=8, pady=6)
        hd = tk.Frame(f, bg=BG)
        hd.pack(fill="x")
        ttk.Label(hd, text="폴더", style="Head.TLabel").pack(side="left")
        self.fav_btn = tk.Label(hd, bg=BG, fg="#222", font=("Malgun Gothic", 8, "bold"), cursor="hand2")
        self.fav_btn.pack(side="right")
        self.fav_btn.bind("<Button-1>", lambda e: self.folder and self.toggle_fav(self.folder))
        self.recent_btn = tk.Label(hd, text="최근 ▾", bg=BG, fg="#222", font=("Malgun Gothic", 8, "bold"), cursor="hand2")
        self.recent_btn.pack(side="right", padx=(0, 10))
        self.recent_btn.bind("<Button-1>", self._recent_menu)
        self.v_path = tk.StringVar()
        e = ttk.Entry(f, textvariable=self.v_path, font=("Malgun Gothic", 9))
        e.pack(fill="x", pady=(2, 4))
        e.bind("<Return>", lambda _e: self.open_path(Path(self.v_path.get().strip().strip('"'))))
        tf = tk.Frame(f, bg=BG)
        tf.pack(fill="both", expand=True)
        self._tree_style()
        self.tree = ttk.Treeview(tf, show="tree", selectmode="browse", style="Folder.Treeview")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(tf, orient="horizontal", command=self.tree.xview)  # 긴 폴더 이름·깊은 폴더용
        self.tree.configure(yscrollcommand=lambda *a: (sb.set(*a), self._edit_follow()),
                            xscrollcommand=lambda *a: (hsb.set(*a), self._edit_follow()))
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        self.tree.column("#0", stretch=False, width=220, minwidth=220)
        self.tree.tag_configure("hint", foreground="#888")
        self.tree.tag_configure("cut", foreground="#a3a8b0")   # 잘라낸 폴더
        self.tree.tag_configure("menu", background="#e5f3ff")  # 오른쪽 단추로 누른 폴더
        self.tree.bind("<Configure>", lambda e: self._tree_width())
        self.tree.bind("<<TreeviewClose>>", lambda e: self.after(10, self._tree_width))
        self.tree.bind("<Shift-MouseWheel>", lambda e: self.tree.xview_scroll(int(-e.delta / 40), "units"))
        self.tree.bind("<<TreeviewOpen>>", self._tree_open)
        self.tree.bind("<<TreeviewSelect>>", self._tree_select)
        self.tree.bind("<ButtonPress-1>", self._tree_press)
        self.tree.bind("<Button-3>", self._tree_menu)
        self._tree_roots()
        self._fav_mark()
        return f

    def _tree_style(self):
        """탐색기 모양: › 펼침 표시, 폴더 아이콘, 연한 파랑 선택 줄."""
        k = max(1.0, self.winfo_fpixels("1i") / 96)
        self._tree_px = n = int(16 * k)
        ph = lambda im: ImageTk.PhotoImage(im, master=self)  # noqa: E731
        self._tree_img = {"folder": ph(shellicon.folder_icon(n)), "star": ph(shellicon.star_icon(n)),
                          "clock": ph(shellicon.clock_icon(n)),
                          "pc": ph(shellicon.pc_icon(n)), "closed": ph(shellicon.chevron(n, False)),
                          "opened": ph(shellicon.chevron(n, True)), "leaf": ph(shellicon.chevron(n, None))}
        st, im = ttk.Style(self), self._tree_img
        # user2=안에 폴더 없음, user1=펼침. Tk 8.6은 "user1" 조건을 못 알아봐서 "!user1"(접힘)로 나눈다
        st.element_create("Folder.indicator", "image", im["opened"], ("user2", im["leaf"]), ("!user1", im["closed"]))
        st.layout("Folder.Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Folder.indicator", {"side": "left", "sticky": ""}), ("Treeitem.image", {"side": "left", "sticky": ""}),
            ("Treeitem.text", {"side": "left", "sticky": ""})]})])
        st.configure("Folder.Treeview", indent=n, background="white", fieldbackground="white", foreground="#111")
        st.map("Folder.Treeview", background=[("selected", "#cce8ff")], foreground=[("selected", "#000")])

    def _tree_add(self, parent, text, path: Path | None, img=None, inside=True, **kw):
        """폴더 한 줄. 안쪽 폴더는 펼칠 때 읽는다. inside=False면 펼칠 수 없는 바로가기."""
        node = self.tree.insert(parent, "end", text=f" {text}", values=[str(path) if path else ""],
                                image=img or self._tree_img["folder"], **kw)
        if path and inside:
            self.tree.insert(node, "end", text="…")
        return node

    def _node_path(self, node) -> Path | None:
        vals = self.tree.item(node, "values") if node else ()
        return Path(str(vals[0])) if vals and vals[0] else None

    def _tree_roots(self):
        def own(p):  # 그 폴더·드라이브의 실제 아이콘
            im = self._tree_img[str(p)] = ImageTk.PhotoImage(shellicon.path_icon(p, self._tree_px), master=self)
            return im
        self._fav_node = self._tree_add("", "즐겨찾기", None, self._tree_img["star"], open=True)
        self._fav_fill()
        self._recent_node = self._tree_add("", "최근에 연 폴더", None, self._tree_img["clock"],
                                           open=bool(self.cfg.get("recent_open", True)))
        self._recent_fill()
        for nm, p in shellicon.known_folders():
            self._tree_add("", nm, p, own(p))
        self._pc_node = self._tree_add("", "내 PC", None, self._tree_img["pc"], open=True)
        if os.name == "nt":
            for ch in string.ascii_uppercase:
                d = Path(f"{ch}:\\")
                if os.path.exists(str(d)):
                    self._tree_add(self._pc_node, shellicon.drive_label(ch), d, own(d))
        else:
            self._tree_add(self._pc_node, "/", Path("/"))

    def _root_nodes(self):
        """지금 폴더를 찾기 시작할 줄: 즐겨찾기 폴더, 바탕 화면 등, 드라이브."""
        out = []
        for n in self.tree.get_children(""):
            out += self.tree.get_children(n) if n in (self._fav_node, self._pc_node) else (n,)
        return [n for n in out if self._node_path(n)]

    def _tree_fill(self, node):
        kids = self.tree.get_children(node)
        if len(kids) == 1 and self.tree.item(kids[0], "text") == "…":
            self.tree.delete(kids[0])
            for d in self._subfolders(self._node_path(node)):
                self._tree_add(node, d.name, d)

    def _subfolders(self, folder: Path) -> list[Path]:
        """안쪽 폴더를 탐색기 순서로. 숨긴 폴더는 뺀다."""
        subs = []
        try:
            with os.scandir(folder) as it:
                for d in it:
                    try:
                        hidden = getattr(d.stat(follow_symlinks=False), "st_file_attributes", 0) & 2
                        if d.is_dir() and not hidden and not d.name.startswith((".", "$")):
                            subs.append(Path(d.path))
                    except OSError:
                        continue
        except OSError:
            pass
        return sorted(subs, key=lambda d: self._natural(d.name))

    @staticmethod
    def _natural(name: str):
        """탐색기처럼 숫자를 크기대로: 2층이 10층보다 앞."""
        return [(0, int(x), "") if x.isdecimal() else (1, 0, x) for x in re.split(r"(\d+)", name.lower()) if x]

    def _tree_span(self, node, depth=None):
        """그 줄의 아이콘이 시작하는 자리와 글씨가 끝나는 자리 (px)."""
        if depth is None:
            depth, p = 0, self.tree.parent(node)
            while p:
                depth, p = depth + 1, self.tree.parent(p)
        n = self._tree_px
        x = depth * n + n + 4
        return x, x + n + self._tree_font.measure(self.tree.item(node, "text")) + 12

    def _tree_width(self):
        """펼쳐진 폴더 중 가장 긴 줄에 맞춰 칸 폭을 늘린다 (좌우 이동 바가 생김)."""
        import tkinter.font as tkfont
        if not hasattr(self, "_tree_font"):
            self._tree_font = tkfont.Font(root=self, font=ttk.Style(self).lookup("Treeview", "font") or ("Malgun Gothic", 9))
        need = 0

        def walk(node, depth):
            nonlocal need
            for c in self.tree.get_children(node):
                need = max(need, self._tree_span(c, depth)[1])
                if self.tree.item(c, "open"):
                    walk(c, depth + 1)
        walk("", 0)
        w = max(need, self.tree.winfo_width() - 2, 100)
        self.tree.column("#0", width=w, minwidth=w)

    def _tree_reveal(self, folder: Path):
        """폴더 나무에서 지금 폴더를 펼쳐 보여 준다."""
        node = self.tree.focus()
        clicked = bool(node) and self.tree.selection() == (node,) and self._node_path(node) == folder
        if not clicked:  # 이미 그 줄을 눌러 고른 것이면 다른 자리로 옮기지 않는다
            node = self._tree_find(folder)
            if not node:
                return
        self._tree_lock = True
        try:
            self.tree.selection_set(node)
            self.tree.focus(node)
            self.tree.see(node)
            self._tree_width()
            self.update_idletasks()
            h, box = self.tree.winfo_height(), self.tree.bbox(node)
            if not clicked and box and box[1] > h * 2 / 3:  # 맨 아래에 걸리면 아래 폴더도 보이게 조금 올린다
                self.tree.yview_scroll(int(h / 3 / max(1, box[3])), "units")
            x0, x1 = self._tree_span(node)
            total, width = self.tree.column("#0", "width"), self.tree.winfo_width()
            left = self.tree.xview()[0] * total
            if x1 > left + width or x0 < left:  # 이름이 안 보일 때만 옆으로 옮긴다
                self.tree.xview_moveto(max(0, min(x0 - self._tree_px * 2, x1 - width)) / total if x1 > width else 0)
        finally:
            self.after(50, lambda: setattr(self, "_tree_lock", False))

    def _tree_find(self, folder: Path):
        """폴더에 해당하는 줄을 찾는다. 가장 가까운 즐겨찾기·드라이브에서 시작해 펼쳐 내려간다."""
        try:
            target = folder.resolve()
        except OSError:
            return None
        best, broot, blen = None, None, -1
        for node in self._root_nodes():
            try:
                rp = self._node_path(node).resolve()
                target.relative_to(rp)
            except (ValueError, OSError):
                continue
            if len(rp.parts) > blen:
                best, broot, blen = node, rp, len(rp.parts)
        if best is None:
            return None
        node = best
        if self.tree.parent(node):
            self.tree.item(self.tree.parent(node), open=True)
        for part in target.relative_to(broot).parts:
            self._tree_fill(node)
            self.tree.item(node, open=True)
            nxt = next((c for c in self.tree.get_children(node)
                        if self._node_path(c) and self._node_path(c).name.lower() == part.lower()), None)
            if nxt is None:  # 숨김 폴더이거나 방금 생긴 폴더
                nxt = self._tree_add(node, part, self._node_path(node) / part)
            node = nxt
        return node

    def _tree_open(self, _e=None):
        node = self.tree.focus()
        if node:
            self._tree_fill(node)
        self.after(10, self._tree_width)

    def _save_cfg(self):
        save_settings(self.cfg)

    def _tree_press(self, e):
        """› 표시를 누르면 탐색기처럼 펼치고 접기만 한다 (그 폴더의 사진을 열지는 않는다)."""
        if not self.tree.identify_element(e.x, e.y).endswith("indicator"):
            return None
        node = self.tree.identify_row(e.y)
        if self.tree.get_children(node):
            opened = bool(self.tree.item(node, "open"))
            if not opened:
                self._tree_fill(node)
            self.tree.item(node, open=not opened)
            self.after(10, self._tree_width)
        return "break"

    def _tree_select(self, _e=None):
        if getattr(self, "_tree_lock", False):
            return
        node = self.tree.focus()
        p = self._node_path(node)
        if p and p != self.folder:
            if self.tree.parent(node) == self._recent_node:
                self._recent_open(p)
            else:
                self.load_folder(p)

    def _open_explorer(self, p: Path):
        try:
            os.startfile(str(p))  # noqa: S606
        except OSError:
            self._msg("그 위치를 찾을 수 없습니다.")

    def _tree_refresh(self, node):
        """그 폴더 안을 다시 읽는다."""
        opened = self.tree.item(node, "open")
        self._tree_lock = True  # 고른 줄이 잠깐 지워져도 다른 폴더를 열지 않게
        self.tree.delete(*self.tree.get_children(node))
        self.tree.insert(node, "end", text="…")
        if opened:
            self._tree_fill(node)
        self._tree_again()

    def _tree_fold(self):
        """지금 폴더로 가는 길만 남기고 모두 접는다."""
        def fold(n):
            for c in self.tree.get_children(n):
                fold(c)
            self.tree.item(n, open=n in (self._fav_node, self._pc_node))
        for n in self.tree.get_children(""):
            if n != self._recent_node:  # 최근 목록은 한 단계뿐이라 그대로 둔다
                fold(n)
        self._tree_again()

    def _tree_again(self):
        """고른 줄을 지우거나 접은 뒤 지금 폴더를 다시 찾아 보여 준다."""
        self._tree_lock = True
        self.tree.selection_set(())
        if self.folder and self.folder.is_dir():
            self._tree_reveal(self.folder)
        else:
            self._tree_width()
            self.after(50, lambda: setattr(self, "_tree_lock", False))

    # ---- 즐겨찾기 ----
    def _paths(self, key: str) -> list[str]:
        """설정에 저장해 둔 폴더 목록 (favs: 즐겨찾기, recent: 최근에 연 폴더)."""
        v = self.cfg.get(key)
        return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []

    def _favs(self) -> list[str]:
        return self._paths("favs")

    @staticmethod
    def _short_names(paths: list[Path]) -> list[str]:
        """목록에 보일 이름. 이름이 같은 폴더는 위 폴더 이름을 함께 보여 준다."""
        names = [p.name or str(p) for p in paths]
        return [f"{nm} ({p.parent.name})" if names.count(nm) > 1 else nm for p, nm in zip(paths, names)]

    def _is_fav(self, p: Path) -> bool:
        return os.path.normcase(str(p)) in (os.path.normcase(x) for x in self._favs())

    def toggle_fav(self, p: Path):
        key = os.path.normcase(str(p))
        if self._is_fav(p):
            self.cfg["favs"] = [x for x in self._favs() if os.path.normcase(x) != key]
            self._msg(f"즐겨찾기에서 뺐습니다: {p.name or p}")
        else:
            self.cfg["favs"] = self._favs() + [str(p)]
            self._msg(f"즐겨찾기에 넣었습니다: {p.name or p}")
        save_settings(self.cfg)
        self._tree_lock = True
        self._fav_fill()
        self._tree_again()
        self._fav_mark()

    def _fav_fill(self):
        self.tree.delete(*self.tree.get_children(self._fav_node))
        favs = [Path(x) for x in self._favs()]
        for p, nm in zip(favs, self._short_names(favs)):
            self._tree_add(self._fav_node, nm, p)
        if not favs:
            self.tree.insert(self._fav_node, "end", text="(자주 쓰는 폴더를 넣으세요)", values=[""],
                             image=self._tree_img["leaf"], tags=("hint",))

    def _fav_mark(self):
        on = bool(self.folder) and self._is_fav(self.folder)
        self.fav_btn.configure(text="★ 즐겨찾기" if on else "☆ 즐겨찾기", fg="#c98a00" if on else "#222")

    # ---- 최근에 연 폴더 ----
    def _recent_add(self, p: Path):
        """사진이 있는 폴더를 열 때마다 맨 앞에 적어 둔다."""
        key, old = os.path.normcase(str(p)), self._paths("recent")
        new = ([str(p)] + [x for x in old if os.path.normcase(x) != key])[:RECENT_MAX]
        if new != old:
            self.cfg["recent"] = new
            save_settings(self.cfg)
            if getattr(self, "_recent_job", None):
                self.after_cancel(self._recent_job)
            self._recent_job = self.after(700, self._recent_fill)  # 두 번 누르는 사이에 줄이 밀리지 않게 조금 뒤에

    def _recent_fill(self):
        self._recent_job = None
        t, top = self.tree, self._recent_node
        if any(t.parent(n) == top for n in t.selection()):
            return  # 이 목록에서 고른 동안에는 순서를 바꾸지 않는다 (누른 줄이 도망가지 않게)
        old, ps = t.get_children(top), [Path(x) for x in self._paths("recent")]
        first = round(t.yview()[0] * self._tree_rows())  # 맨 위에 보이는 줄 번호
        for p, nm in zip(ps, self._short_names(ps)):
            self._tree_add(top, nm, p, inside=False)
        if not ps:
            t.insert(top, "end", text="(사진 폴더를 열면 여기에 쌓입니다)", values=[""], image=self._tree_img["leaf"],
                     tags=("hint",))
        t.delete(*old)
        more = len(t.get_children(top)) - len(old)
        if first and more and t.item(top, "open"):  # 아래를 보고 있었으면 보던 자리를 지킨다
            t.update_idletasks()
            t.yview_moveto((first + more) / max(1, self._tree_rows()))
        if hasattr(self, "_tree_font"):
            self._tree_width()

    def _recent_open(self, p: Path):
        if p.is_dir():
            self.load_folder(p)
        else:
            self._msg(f"폴더를 찾을 수 없습니다 (옮겼거나 이름이 바뀜): {p}")

    def _recent_menu(self, _e=None):
        """[최근 ▾]: 폴더 목록을 어디까지 내려 보고 있든 바로 고를 수 있게."""
        m, ps = tk.Menu(self, tearoff=0, font=("Malgun Gothic", 9)), [Path(x) for x in self._paths("recent")]
        for p, nm in zip(ps, self._short_names(ps)):
            m.add_command(label=nm, command=lambda p=p: self._recent_open(p))
        if not ps:
            m.add_command(label="(사진 폴더를 열면 여기에 쌓입니다)", state="disabled")
        b = self.recent_btn
        try:
            m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            m.grab_release()

    def _tree_rows(self, node="") -> int:
        """펼쳐져 있는 줄 수."""
        return sum(1 + (self._tree_rows(c) if self.tree.item(c, "open") else 0) for c in self.tree.get_children(node))

    def _recent_drop(self, p: Path | None = None):
        """최근 목록에서 한 줄 또는 모두 지운다 (폴더와 사진은 그대로)."""
        key = os.path.normcase(str(p)) if p else None
        self.cfg["recent"] = [x for x in self._paths("recent") if key and os.path.normcase(x) != key]
        save_settings(self.cfg)
        self._tree_lock = True
        self.tree.selection_set(())
        self._recent_fill()
        self._tree_again()

    # ---- 가운데: 사진 + 아래 작은 사진 줄 ----
    def _build_mid(self, pw):
        f = tk.Frame(pw, bg=BG)
        self.title_bar = tb = tk.Frame(f, bg=BG, padx=10, pady=3)
        tb.pack(fill="x")
        self.lbl_name = tk.Label(tb, bg=BG, fg="#222", font=("Malgun Gothic", 10, "bold"), anchor="w")
        self.lbl_name.pack(side="left")
        self.lbl_zoom = tk.Label(tb, bg=BG, fg="#777", font=("Malgun Gothic", 9))
        self.lbl_zoom.pack(side="right")
        # 사진 정보 (예전 오른쪽 창) — 단추에 마우스를 올리면 그 자리에 단추 설명이 나온다
        self.lbl_info = tk.Label(tb, bg=BG, fg=SUB, font=("Malgun Gothic", 9), anchor="w", cursor="hand2")
        self.lbl_info.pack(side="left", fill="x", expand=True, padx=(14, 0))
        self.lbl_info.bind("<Button-1>", lambda e: self._info_click())
        self.tool_hint = tk.Label(tb, bg=BG, fg=ACCENT, font=("Malgun Gothic", 9, "bold"), anchor="w")
        self.view = tk.Canvas(f, bg=VIEW_BG, highlightthickness=0, cursor="arrow")
        self.view.pack(fill="both", expand=True)
        self.view.bind("<Configure>", lambda e: self.render())
        self.view.bind("<ButtonPress-1>", self._drag_start)
        self.view.bind("<B1-Motion>", self._drag)
        self.view.bind("<Double-Button-1>", lambda e: self.toggle_full())
        self.view.bind("<Button-3>", self._view_menu)
        self.view.bind("<MouseWheel>", self._wheel_view)
        self.view.bind("<Button-4>", self._wheel_view)
        self.view.bind("<Button-5>", self._wheel_view)

        # 작은 사진 줄
        self.strip_box = sbx = tk.Frame(f, bg=BG)
        sbx.pack(fill="x", side="bottom")
        tk.Frame(sbx, bg=LINE, height=1).pack(fill="x")
        hd = tk.Frame(sbx, bg=BG, padx=8, pady=2)
        hd.pack(fill="x")
        self.lbl_count = tk.Label(hd, bg=BG, fg="#444", font=("Malgun Gothic", 9, "bold"))
        self.lbl_count.pack(side="left")
        tk.Label(hd, text="클릭: 한 장 · Shift+클릭: 이어서 · Ctrl+클릭: 하나씩 더하기·빼기 · 끌기: 여러 장", bg=BG, fg="#999",
                 font=("Malgun Gothic", 8)).pack(side="left", padx=10)
        for icon, txt, cmd in (("select_none", "선택 해제", self.select_none), ("select_all", "모두 선택", self.select_all)):
            b = tk.Label(hd, image=self.icons.flat_icon(icon, "gray"), text=f" {txt}", compound="left", bg=BG,
                         fg="#444", font=("Malgun Gothic", 8, "bold"), cursor="hand2")
            b.pack(side="right", padx=4)
            b.bind("<Button-1>", lambda e, c=cmd: c())
        b = tk.Label(hd, image=self.icons.flat_icon("sort", "gray"), textvariable=self.v_sort, compound="left",
                     bg=BG, fg="#444", font=("Malgun Gothic", 8, "bold"), cursor="hand2")
        b.pack(side="right", padx=8)
        b.bind("<Button-1>", lambda e: self.next_sort())
        self.strip = tk.Canvas(sbx, bg="white", height=CELL_H + 4, highlightthickness=0)
        self.strip.pack(fill="x")
        self.strip_sb = ttk.Scrollbar(sbx, orient="horizontal", command=self.strip.xview)
        self.strip_sb.pack(fill="x")
        self.strip.configure(xscrollcommand=self.strip_sb.set)
        self.strip.bind("<Button-1>", lambda e: self._strip_click(e, "one"))
        self.strip.bind("<Control-Button-1>", lambda e: self._strip_click(e, "toggle"))
        # 끌어서 고르기: 그냥 끌기 = 끈 만큼 새로 고름, Ctrl+끌기 = 더하기 (고른 사진에서 시작하면 빼기)
        self.strip.bind("<B1-Motion>", self._strip_drag)
        self.strip.bind("<Control-B1-Motion>", self._strip_drag)
        self.strip.bind("<ButtonRelease-1>", self._strip_drop)
        self.strip.bind("<Shift-Button-1>", lambda e: self._strip_click(e, "range"))
        self.strip.bind("<Control-Shift-Button-1>", lambda e: self._strip_click(e, "range_add"))
        self.strip.bind("<Button-3>", self._strip_menu)
        self.strip.bind("<MouseWheel>", lambda e: self.strip.xview_scroll(int(-e.delta / 40), "units"))
        self.strip.bind("<Button-4>", lambda e: self.strip.xview_scroll(-3, "units"))
        self.strip.bind("<Button-5>", lambda e: self.strip.xview_scroll(3, "units"))
        self.strip.configure(xscrollincrement=20)
        return f

    @property
    def work(self) -> works.Work:
        return works.WORKS[self.v_work.get()]

    def _work_menu(self, _e=None):
        m = tk.Menu(self, tearoff=0)
        for w in works.WORKS:
            m.add_radiobutton(label=w, value=w, variable=self.v_work, command=self._work_changed)
        btn = self._btns.get("work") or self
        m.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())

    def _work_changed(self):
        self.cfg["work"] = self.v_work.get()
        self._build_edit_bar()
        self._refresh_descs()
        self._msg(f"{self.v_work.get()}에 맞게 바꿨습니다. 기능 이름, 사진대지 제목, 자주 쓰는 말이 달라집니다.")

    def _build_edit_bar(self):
        """둘째 줄 기능 단추 (B급PDF 1.9 편집 줄과 같은 모양: 꽉 찬 그림 + 아래 이름, 세로줄 묶음).
        창 폭이 좁으면 다음 줄로 넘어간다. 업종을 바꾸면 다시 만든다."""
        for w in self.edit_box.winfo_children():
            w.destroy()
        self._btns = {}
        w = self.work
        bar = tk.Frame(self.edit_box, bg=BG, height=52)
        bar.pack(fill="x", pady=(0, 3))
        short = {"현장별 정리": "현장별 정리"}
        cells: list[tuple[tk.Frame, bool]] = []

        def cell(key, icon, label, cmd, color="gray", long=None, desc="", gap=False):
            cells.append((self._tool_cell(bar, key, icon, label, cmd, color, long, desc), gap))

        # ① 정리하기
        cell("organize", "organize", short.get(w.organize, w.organize.replace(" 정리하기", " 정리")),
             self.dlg_organize, "orange", self.pop_organize)
        cell("rename", "rename", "이름 바꾸기", self.dlg_rename, "orange", self.pop_rename)
        # ② 사진 고치기
        cell("rot_left", "rot_left", "왼쪽 회전", lambda: self.rotate(False), desc="지금 사진을 왼쪽으로 돌려 파일에 저장", gap=True)
        cell("rot_right", "rot_right", "오른쪽 회전", lambda: self.rotate(True), desc="지금 사진을 오른쪽으로 돌려 파일에 저장")
        cell("crop", "crop", "자르기", lambda: self.dlg_mark("crop"), desc="필요한 부분만 남기기")
        cell("mark", "mark", "표시하기", self.dlg_mark, desc="화살표·글씨·네모·모자이크")
        cell("resize", "resize", "크기·형식", self.dlg_resize, long=self.pop_resize)
        # ③ 만들기
        cell("sheet", "sheet", w.sheet, self.dlg_sheet, "orange", self.pop_sheet, gap=True)
        cell("video", "video", "동영상", self.dlg_video, "orange")
        # ④ 위치·도면
        cell("map", "map", "지도", self.open_map, desc="사진의 GPS 위치를 카카오맵에서", gap=True)
        cell("cad", "cad", "도면", self.ask_cad, long=self.pop_cad)
        # ⑤ 업종
        cell("work", "work", f"{self.v_work.get()} ▾" if self.v_work.get() != works.DEFAULT else "업종 ▾",
             self._work_menu, desc=f"지금: {self.v_work.get()} · 업종에 맞게 기능 이름·사진대지 제목이 바뀝니다", gap=True)

        seps = [ttk.Separator(bar, orient="vertical") if g else None for _f, g in cells]

        def reflow(_e=None):
            if not bar.winfo_exists():
                return
            width = max(bar.winfo_width(), 200)
            x = y = 0
            row_h = max(f.winfo_reqheight() for f, _ in cells) + 2
            for (f, gap), sep in zip(cells, seps):
                wd = f.winfo_reqwidth() + 6 + (GAP if gap else 0)
                if x + wd > width and x > 0:
                    x, y, gap = 0, y + row_h, False
                f.place(x=x + (GAP if gap else 0), y=y)
                if sep is not None:
                    if gap:
                        sep.place(x=x + GAP // 2, y=y + 6, height=row_h - 12)
                    else:
                        sep.place_forget()
                x += wd
            if int(bar.cget("height")) != y + row_h:
                bar.configure(height=y + row_h)
        bar.bind("<Configure>", reflow)
        self.after(30, reflow)

    def _refresh_descs(self):
        d = self._descs
        if not d:
            return
        n = 0 if self._auto_sel else len(self.sel)
        who = f"고른 {n}장" if n else "폴더 전체"
        d["organize"].set(f"{self.v_group.get()} 폴더로 · {self.v_radius.get()}m 안은 한 현장\n대상: {who}")
        d["rename"].set(f"{self.v_pattern.get()}\n대상: {who}")
        form = self.v_form.get()
        d["sheet"].set((f"양식: {form}" if form else f"{self.v_paper.get()} {'가로' if self.v_land.get() else '세로'} · 한 쪽 {self.v_per.get()}장")
                       + f"\n대상: {who}")
        ls = self.v_long.get()
        d["resize"].set(f"긴 변 {ls}px" if ls else "크기 그대로")
        d["resize"].set(d["resize"].get() + f" · {self.v_fmt.get()} · 대상: {who}")
        vc = self.cfg.get("video", {})
        d["video"].set(f"{vc.get('fmt', 'MP4')} · {vc.get('size', '가로 1080p')} · {vc.get('transition', '서서히 바뀜')}\n대상: {who}")

    # ------------------------------------------------------------ 키보드
    def _keys(self):
        b = self.bind
        b("<Left>", lambda e: self._k(lambda: self.go(-1)))
        b("<Right>", lambda e: self._k(lambda: self.go(1)))
        b("<Prior>", lambda e: self._k(lambda: self.go(-1)))
        b("<Next>", lambda e: self._k(lambda: self.go(1)))
        b("<Home>", lambda e: self._k(lambda: self.show(0)))
        b("<End>", lambda e: self._k(lambda: self.show(len(self.files) - 1)))
        b("<plus>", lambda e: self._k(lambda: self.zoom_by(1.25)))
        b("<equal>", lambda e: self._k(lambda: self.zoom_by(1.25)))
        b("<minus>", lambda e: self._k(lambda: self.zoom_by(0.8)))
        b("<Key-0>", lambda e: self._k(self.zoom_fit))
        b("<Key-1>", lambda e: self._k(lambda: self.zoom_set(1.0)))
        b("<F11>", lambda e: self.toggle_full())
        b("<F10>", lambda e: (self.toggle_full(), "break")[1])  # B급PDF 와 같게: F10 = 전체 화면 ↔ 일반 화면
        b("<Escape>", lambda e: self.exit_full())
        b("<Control-a>", lambda e: self._k(self.select_all))
        b("<Control-o>", lambda e: self.ask_folder())
        b("<space>", lambda e: self._k(lambda: self._toggle_sel(self.cur)))
        self._file_keys()

    def _k(self, fn):
        w = self.focus_get()
        if isinstance(w, (tk.Entry, ttk.Entry)):
            return None
        if w is self.tree:  # 사진을 넘기기 시작했으면 Delete·Ctrl+C도 폴더가 아니라 사진에 하도록
            self.view.focus_set()
        fn()
        return "break"

    # ------------------------------------------------------------ 폴더·사진 열기
    def ask_folder(self):
        d = filedialog.askdirectory(title="사진 폴더 고르기", initialdir=str(self.folder or Path.home()))
        if d:
            self.load_folder(Path(d))

    def ask_file(self):
        exts = " ".join(f"*{e}" for e in sorted(P.IMAGE_EXTS))
        cad = " ".join(f"*{e}" for e in sorted(P.CAD_EXTS))
        f = filedialog.askopenfilename(title="사진 열기", initialdir=str(self.folder or Path.home()),
                                       filetypes=[("사진·도면", f"{exts} {cad}"), ("사진", exts),
                                                  ("캐드 도면 (DWG·DXF)", cad), ("모든 파일", "*.*")])
        if f:
            self.open_path(Path(f))

    def open_path(self, p: Path):
        if p.is_dir():
            self.load_folder(p)
        elif p.is_file():
            self.load_folder(p.parent, select=p)
        else:
            self._msg("그 위치를 찾을 수 없습니다.")

    def load_folder(self, folder: Path, select: Path | None = None):
        self.folder = Path(folder)
        self.v_path.set(str(self.folder))
        self.cfg["folder"] = str(self.folder)
        self.files = self._sorted(P.list_images(self.folder, cad=self.cfg.get("show_cad", True)))
        if self.files:
            self._recent_add(self.folder)
        self._tree_reveal(self.folder)
        self._fav_mark()
        self.sel = []
        self._auto_sel = False
        self._thumbs.clear()
        self._gen += 1
        self._draw_strip()
        idx = 0
        if select is not None:
            try:
                idx = [f.resolve() for f in self.files].index(select.resolve())
            except ValueError:
                idx = 0
        if self.files:
            self.show(idx)
        else:
            self.cur = -1
            self.img = None
            self._draw_empty()
            self._show_info(None)
        self._update_count()
        self._start_thumbs()
        nc = sum(1 for f in self.files if P.is_cad(f))
        self._msg(f"{self.folder}  ·  사진 {len(self.files) - nc}장" + (f" · 도면 {nc}개" if nc else ""))

    def _sorted(self, files):
        mode = self.v_sort.get()
        if mode == "촬영 순서":
            return sorted(files, key=lambda f: self._info(f).when)
        if mode == "새것 먼저":
            return sorted(files, key=lambda f: self._info(f).when, reverse=True)
        return files

    def next_sort(self):
        modes = ["이름", "촬영 순서", "새것 먼저"]
        self.v_sort.set(modes[(modes.index(self.v_sort.get()) + 1) % len(modes)] if self.v_sort.get() in modes else "이름")
        if self.folder:
            keep = self.files[self.cur] if 0 <= self.cur < len(self.files) else None
            self.load_folder(self.folder, select=keep)

    def _info(self, f: Path) -> P.PhotoInfo:
        i = self._info_cache.get(f)
        if i is None:
            i = self._info_cache[f] = P.read_info(f)
        return i

    # ------------------------------------------------------------ 큰 사진 보기
    def show(self, idx: int):
        if not self.files:
            return
        idx = max(0, min(idx, len(self.files) - 1))
        self.cur = idx
        f = self.files[idx]
        if self._auto_sel or not self.sel:  # 한 장만 고른 상태면 보는 사진을 따라간다 (탐색기처럼)
            self.sel, self._auto_sel, self._anchor = [idx], True, idx
        self._cad_job += 1
        self._img_lo = None
        if P.is_cad(f):
            self.img = None
            self._show_cad(f)
        else:
            try:
                self.img = P.open_image(f)
            except Exception as e:  # noqa: BLE001
                self.img = None
                self._draw_empty(f"이 사진을 열 수 없습니다\n{e}")
        self.zoom = None
        self.pan = [0.0, 0.0]
        self.render()
        self._show_info(f)
        self._draw_strip_marks()
        self._scroll_strip_to(idx)

    def go(self, step: int):
        if self.files:
            n = len(self.files)
            self.show((self.cur + step) % n)

    def _fit_scale(self):
        cw, ch = max(1, self.view.winfo_width()), max(1, self.view.winfo_height())
        iw, ih = self.img.size
        pad = 0 if self._full else 16
        return min((cw - pad) / iw, (ch - pad) / ih, 1.0 if max(iw, ih) < 400 else 99)

    def render(self):
        v = self.view
        v.delete("all")
        if self.img is None:
            if not self.files:
                self._draw_empty()
            return
        cw, ch = v.winfo_width(), v.winfo_height()
        if cw < 5 or ch < 5:
            return
        iw, ih = self.img.size
        s = self.zoom if self.zoom else self._fit_scale()
        dw, dh = iw * s, ih * s
        # 위치: 화면보다 작으면 가운데, 크면 끌어서 움직인 만큼 (가장자리 넘지 않게)
        x0 = (cw - dw) / 2 if dw <= cw else min(0, max(cw - dw, self.pan[0]))
        y0 = (ch - dh) / 2 if dh <= ch else min(0, max(ch - dh, self.pan[1]))
        self.pan = [x0, y0]
        # 도면을 작게 볼 때는 작게 따로 그린 그림을 쓴다 (큰 그림을 줄이면 가는 선이 흐려짐)
        src, sc = self.img, s
        lo = self._img_lo
        if lo is not None and s * iw <= lo.width * 1.1:
            src, sc = lo, s * iw / lo.width
        siw, sih = src.size
        sx0, sy0 = max(0.0, -x0 / sc), max(0.0, -y0 / sc)
        sx1, sy1 = min(siw, (cw - x0) / sc), min(sih, (ch - y0) / sc)
        box = (int(sx0), int(sy0), int(min(siw, sx1 + 1)), int(min(sih, sy1 + 1)))
        tw, th = max(1, round((box[2] - box[0]) * sc)), max(1, round((box[3] - box[1]) * sc))
        crop = src.crop(box)
        rs = Image.Resampling.LANCZOS if sc < 1 else (Image.Resampling.NEAREST if sc >= 3 else Image.Resampling.BILINEAR)
        crop = crop.resize((tw, th), rs, reducing_gap=2.0 if sc < 0.5 else None)
        self._ph = ImageTk.PhotoImage(crop)
        v.create_image(x0 + box[0] * sc, y0 + box[1] * sc, image=self._ph, anchor="nw")
        v.configure(cursor="fleur" if dw > cw or dh > ch else "arrow")
        if self._full:
            self._draw_full_tip()
        f = self.files[self.cur]
        dims = "" if P.is_cad(f) else f"{iw}×{ih}  ·  "   # 도면은 그림 크기가 의미 없음
        self.lbl_zoom.configure(text=f"{dims}{s * 100:.0f}%{' (화면 맞춤)' if not self.zoom else ''}")
        self.lbl_name.configure(text=f"{f.name}    ({self.cur + 1} / {len(self.files)})")

    def _draw_empty(self, text=None):
        v = self.view
        v.delete("all")
        cw, ch = max(v.winfo_width(), 200), max(v.winfo_height(), 200)
        v.create_image(cw / 2, ch / 2 - 30, image=self.icons.get("open_folder", "orange", "small"))
        v.create_text(cw / 2, ch / 2 + 18, text=text or "왼쪽에서 폴더를 고르거나 [폴더]를 누르세요\n"
                      "사진 파일을 이 프로그램으로 열어도 됩니다", fill="#777", font=("Malgun Gothic", 10),
                      justify="center")
        self.lbl_name.configure(text="")
        self.lbl_zoom.configure(text="")

    def zoom_set(self, z: float, center=None):
        if self.img is None:
            return
        old = self.zoom or self._fit_scale()
        z = max(0.02, min(16.0, z))
        cw, ch = self.view.winfo_width(), self.view.winfo_height()
        cx, cy = center if center else (cw / 2, ch / 2)
        # 가리키는 점이 그대로 있게
        ix, iy = (cx - self.pan[0]) / old, (cy - self.pan[1]) / old
        self.zoom = z
        self.pan = [cx - ix * z, cy - iy * z]
        self.render()

    def zoom_by(self, k: float, center=None):
        if self.img is not None:
            self.zoom_set((self.zoom or self._fit_scale()) * k, center)

    def zoom_fit(self):
        self.zoom = None
        self.render()

    def _drag_start(self, e):
        self.view.focus_set()
        self._d0 = (e.x, e.y, self.pan[0], self.pan[1])

    def _drag(self, e):
        if self.img is None or not hasattr(self, "_d0"):
            return
        x, y, px, py = self._d0
        self.pan = [px + e.x - x, py + e.y - y]
        self.render()

    def _wheel_view(self, e):
        up = (getattr(e, "delta", 0) > 0) or getattr(e, "num", 0) == 4
        if e.state & 0x0004:  # Ctrl + 휠 = 확대·축소
            self.zoom_by(1.2 if up else 1 / 1.2, (e.x, e.y))
        else:  # 휠 = 이전·다음 사진
            self.go(-1 if up else 1)

    # ------------------------------------------------------------ 작은 사진 줄
    def _draw_strip(self):
        s = self.strip
        s.delete("all")
        for i, f in enumerate(self.files):
            x = i * CELL_W + 4
            s.create_rectangle(x, 4, x + CELL_W - 8, CELL_H - 2, outline="#e3e5ea", fill="#f7f8fa", tags=(f"c{i}", "cell"))
            nm = f.name if len(f.name) <= 16 else f.name[:7] + "…" + f.name[-8:]
            s.create_text(x + (CELL_W - 8) / 2, CELL_H - 12, text=nm, fill="#555", font=("Malgun Gothic", 7),
                          tags=(f"t{i}",))
            if i in self._thumbs:
                s.create_image(x + (CELL_W - 8) / 2, 8 + THUMB / 2, image=self._thumbs[i], tags=(f"i{i}",))
        s.configure(scrollregion=(0, 0, max(1, len(self.files) * CELL_W + 4), CELL_H + 2))
        self._draw_strip_marks()

    def _draw_strip_marks(self):
        s = self.strip
        s.delete("mark")
        for i, f in enumerate(self.files if self._cut else ()):  # 잘라낸 사진은 흐리게
            if fileui.F.key(f) in self._cut:
                s.create_rectangle(i * CELL_W + 5, 5, (i + 1) * CELL_W - 5, CELL_H - 3, outline="", fill="white",
                                   stipple="gray50", tags=("mark",))
        for k, i in enumerate(self.sel):
            x = i * CELL_W + 4
            s.create_rectangle(x, 4, x + CELL_W - 8, CELL_H - 2, outline=ORANGE, width=3, tags=("mark",))
            if self._auto_sel:  # 그냥 클릭한 한 장은 테두리만 (번호 없음)
                continue
            s.create_oval(x + 4, 7, x + 22, 25, fill=ORANGE, outline="white", tags=("mark",))
            s.create_text(x + 13, 16, text=str(k + 1), fill="white", font=("Malgun Gothic", 7, "bold"), tags=("mark",))
        if 0 <= self.cur < len(self.files):
            x = self.cur * CELL_W + 4
            s.create_rectangle(x - 1, 3, x + CELL_W - 7, CELL_H - 1, outline=ACCENT, width=2, tags=("mark",))
        self._update_count()

    def _scroll_strip_to(self, idx):
        s = self.strip
        total = max(1, len(self.files) * CELL_W + 4)
        w = s.winfo_width()
        a, b = s.xview()
        x = idx * CELL_W
        if x < a * total or x + CELL_W > b * total:
            s.xview_moveto(max(0, (x - w / 2 + CELL_W / 2) / total))

    def _strip_index(self, e) -> int | None:
        i = int((self.strip.canvasx(e.x) - 4) // CELL_W)
        return i if 0 <= i < len(self.files) else None

    def _strip_click(self, e, mode):
        self.view.focus_set()
        i = self._strip_index(e)
        # 끌기 시작점 기억 (누르기 전 고른 것 기준으로 더하거나 뺀다)
        self._sdrag = None if i is None or mode.startswith("range") else {
            "x": e.x, "start": i, "base": [] if self._auto_sel and mode != "toggle" else list(self.sel),
            "ctrl": mode == "toggle", "remove": mode == "toggle" and i in self.sel and not self._auto_sel,
            "on": False, "last": i}
        if i is None:
            return "break"
        # 윈도우 탐색기처럼: 클릭 = 그 한 장만, Ctrl+클릭 = 한 장씩 더하기·빼기,
        # Shift+클릭 = 시작점부터 이어서 (Ctrl+Shift = 지금 고른 것에 이어서 더하기)
        if mode == "one":
            self.sel, self._auto_sel, self._anchor = [i], True, i
        elif mode == "toggle":
            self._auto_sel = False
            if i in self.sel:
                self.sel.remove(i)
            else:
                self.sel.append(i)
            self._anchor = i
        elif mode in ("range", "range_add"):
            a = self._anchor if 0 <= self._anchor < len(self.files) else max(self.cur, 0)
            step = 1 if i >= a else -1
            span = list(range(a, i + step, step))
            base = [k for k in self.sel if k not in span] if mode == "range_add" and not self._auto_sel else []
            self.sel = base + span
            self._auto_sel = False
        if not self.sel:  # 모두 뺐으면 보는 사진 한 장만 (폴더 전체 대상)
            self._auto_sel = False
        if i != self.cur:
            self.show(i)
        else:
            self._draw_strip_marks()
        self._refresh_descs()
        return "break"

    def _strip_drag(self, e):
        d = getattr(self, "_sdrag", None)
        if not d or not self.files:
            return "break"
        if not d["on"]:
            if abs(e.x - d["x"]) < 8:  # 조금 움직인 것은 그냥 누르기
                return "break"
            d["on"] = True
        w = self.strip.winfo_width()
        if e.x < 20:  # 줄 끝으로 끌면 저절로 넘어간다
            self.strip.xview_scroll(-2, "units")
        elif e.x > w - 20:
            self.strip.xview_scroll(2, "units")
        x = min(max(self.strip.canvasx(e.x) - 4, 0), len(self.files) * CELL_W - 1)
        i = max(0, min(len(self.files) - 1, int(x // CELL_W)))
        d["last"] = i
        a = d["start"]
        step = 1 if i >= a else -1
        span = list(range(a, i + step, step))   # 끈 방향 순서 (고른 순서 번호도 이 순서)
        if not d["ctrl"]:
            sel = span
        elif d["remove"]:
            sel = [k for k in d["base"] if k not in span]
        else:
            sel = d["base"] + [k for k in span if k not in d["base"]]
        if sel != self.sel or self._auto_sel:
            self.sel = sel
            self._auto_sel = False
            self._draw_strip_marks()
            self._refresh_descs()
        return "break"

    def _strip_drop(self, _e=None):
        d = getattr(self, "_sdrag", None)
        self._sdrag = None
        if d and d["on"]:
            n = len(self.sel)
            self._msg(f"끌어서 골랐습니다: {n}장" + ("  (Ctrl을 누른 채 끌면 더하기, 고른 사진에서 시작하면 빼기)" if not d["ctrl"] else ""))
        return "break"

    def _toggle_sel(self, i, redraw=True):
        if not (0 <= i < len(self.files)):
            return
        if self._auto_sel and self.sel == [i]:  # 한 장만 보던 사진을 Space 로 '고른 사진'으로
            self._auto_sel = False
        elif i in self.sel:
            self.sel.remove(i)
        else:
            self.sel.append(i)
        if redraw:
            self._draw_strip_marks()
        self._refresh_descs()

    def select_all(self):
        self.sel = list(range(len(self.files)))
        self._auto_sel = False
        self._draw_strip_marks()
        self._refresh_descs()

    def select_none(self):
        self.sel = [self.cur] if 0 <= self.cur < len(self.files) else []
        self._auto_sel = bool(self.sel)
        self._draw_strip_marks()
        self._refresh_descs()

    def _update_count(self):
        n, k = len(self.files), 0 if self._auto_sel else len(self.sel)
        self.lbl_count.configure(text=f"사진 {n}장" + (f"  ·  고른 사진 {k}장" if k else ""))

    def _start_thumbs(self):
        gen, files = self._gen, list(self.files)

        def run():
            for i, f in enumerate(files):
                if gen != self._gen:
                    return
                try:
                    im = P.thumbnail(f, THUMB)
                except Exception:  # noqa: BLE001
                    im = None
                self.q.put(("thumb", gen, i, im))
        self._thumb_job = threading.Thread(target=run, daemon=True)
        self._thumb_job.start()

    def targets(self, cad: bool = False) -> list[Path]:
        """고른 사진(고른 순서) — 없으면 폴더 전체. 캐드 도면은 사진 기능에서 뺀다 (cad=True: 이름 바꾸기)."""
        if self.sel and not self._auto_sel:
            t = [self.files[i] for i in self.sel if 0 <= i < len(self.files)]
        else:
            t = list(self.files)
        return t if cad else [f for f in t if not P.is_cad(f)]

    def _need_files(self, cad: bool = False) -> list[Path] | None:
        t = self.targets(cad)
        if not t:
            messagebox.showinfo(APP_NAME, "먼저 사진이 있는 폴더를 여세요.", parent=self)
            return None
        return t

    # ------------------------------------------------------------ 사진 정보
    def _show_info(self, f: Path | None):
        """사진 위 줄: 크기 · 촬영 · 카메라 · 위치 (도면은 종류·버전·레이어·크기)."""
        self._info_gps = False
        if f is None:
            self.lbl_info.configure(text="")
            return
        i = self._info(f)
        if P.is_cad(f):
            ci = self._cad_info.get(f)
            parts = [f"도면 {f.suffix.upper().lstrip('.')}", human_size(i.size)]
            if ci:
                parts += [x for x in (ci.version, f"레이어 {ci.layers}개" if ci.layers else "",
                                      f"범위 {ci.width:,.0f} × {ci.height:,.0f} {ci.units}".strip() if ci.width else "") if x]
            self.lbl_info.configure(text="   ·   ".join(parts))
            return
        parts = [human_size(i.size)]
        if i.width:
            parts.append(f"{i.width}×{i.height}")
        parts.append("촬영 " + i.taken.strftime("%Y.%m.%d %H:%M") if i.taken else "촬영일 없음")
        if i.camera:
            parts.append(i.camera)
        if i.has_gps:
            parts.append(f"📍 {i.lat:.5f}, {i.lon:.5f} (누르면 지도)")
            self._info_gps = True
        else:
            parts.append("위치 없음")
        self.lbl_info.configure(text="   ·   ".join(parts))

    def _info_click(self):
        if getattr(self, "_info_gps", False):
            self.open_map()

    # ------------------------------------------------------------ 캐드 도면 (DXF·DWG)
    def ask_cad(self):
        f = filedialog.askopenfilename(title="캐드 도면 열기", initialdir=str(self.folder or Path.home()),
                                       filetypes=[("캐드 도면 (DWG·DXF)", "*.dwg *.dxf"), ("모든 파일", "*.*")])
        if f:
            if not self.cfg.get("show_cad", True):
                self.cfg["show_cad"] = True
            self.open_path(Path(f))

    def pop_cad(self, btn):
        pop, body, close, place = self._popup(btn, "캐드 도면 보기")
        self._sub(body, "바탕·선 색")
        v = tk.StringVar(value=P.CAD_STYLE)
        self._choices(body, v, cadcore.STYLES, width=11, cols=3)
        v.trace_add("write", lambda *a: self._cad_style(v.get()))
        self._sub(body, "폴더에서")
        sc = tk.BooleanVar(value=self.cfg.get("show_cad", True))
        ttk.Checkbutton(body, text="사진과 함께 도면(DWG·DXF)도 보이기", variable=sc,
                        command=lambda: self._cad_show(sc.get())).pack(anchor="w")
        self._sub(body, "DWG 바꾸는 도구")
        tool = ("ODA File Converter (깔려 있음)" if cadcore._oda_converter() else
                "LibreDWG (받아 둠)" if cadcore.find_dwg2dxf() else
                f"아직 없음 — 처음 DWG를 열 때 한 번 받습니다 (약 {cadcore.TOOL_SIZE_MB}MB)")
        tk.Label(body, text=tool, bg="white", fg=INK2, font=("Malgun Gothic", 9)).pack(anchor="w")
        tk.Label(body, text="DXF는 바로 그립니다. DWG는 파일 안 작은 그림을 먼저 보이고 전체를 그립니다.",
                 bg="white", fg=SUB, font=("Malgun Gothic", 8)).pack(anchor="w", pady=(4, 0))
        place()

    def _cad_style(self, style):
        if style not in cadcore.STYLES or style == P.CAD_STYLE:
            return
        P.CAD_STYLE = self.cfg["cad_style"] = style
        save_settings(self.cfg)
        for i, f in enumerate(self.files):
            if P.is_cad(f):
                self._thumbs.pop(i, None)
        self._draw_strip()
        self._start_thumbs()
        if 0 <= self.cur < len(self.files) and P.is_cad(self.files[self.cur]):
            self.show(self.cur)

    def _cad_show(self, on: bool):
        self.cfg["show_cad"] = on
        save_settings(self.cfg)
        if self.folder:
            keep = self.files[self.cur] if 0 <= self.cur < len(self.files) else None
            self.load_folder(self.folder, select=keep)

    def _cad_note(self, text):
        v = self.view
        v.delete("note")
        cw = max(v.winfo_width(), 200)
        t = v.create_text(cw / 2, 26, text=text, fill="#333", font=("Malgun Gothic", 10, "bold"), tags="note")
        x0, y0, x1, y1 = v.bbox(t)
        v.tag_lower(v.create_rectangle(x0 - 12, y0 - 6, x1 + 12, y1 + 6, fill="#fff8e8", outline="#e9c46a",
                                       tags="note"), t)

    def _show_cad(self, f: Path):
        """도면은 그리는 데 시간이 걸리므로 뒤에서 그린다. DWG 는 파일 안 작은 그림을 먼저 보여 준다."""
        job = self._cad_job
        dwg = f.suffix.lower() == ".dwg"
        quick = cadcore.dwg_thumbnail(f) if dwg else None
        self.img = quick
        self.after_idle(self.render)
        if quick is None:
            self.after_idle(lambda: self._draw_empty("도면을 그리는 중입니다…"))
        if dwg and not cadcore.has_dwg_tool():
            self.after(50, lambda: self._cad_need_tool(f, job))
            return
        self.after(30, lambda: self._cad_note("전체 도면을 그리는 중… (처음 한 번만 걸립니다)") if job == self._cad_job and self.img else None)
        style = P.CAD_STYLE

        def run():
            try:
                lo = cadcore.render(f, style, long=1800)
                self.q.put(("call", lambda: self._cad_done(f, job, lo, None, None, final=False)))
                im = cadcore.render(f, style)
                ci = cadcore.info(f)
                self.q.put(("call", lambda: self._cad_done(f, job, im, ci, None, lo=lo)))
            except Exception as e:  # noqa: BLE001
                self.q.put(("call", lambda e=e: self._cad_done(f, job, None, None, e)))
        threading.Thread(target=run, daemon=True).start()

    def _cad_done(self, f, job, im, ci, err, final=True, lo=None):
        if ci:
            self._cad_info[f] = ci
        if job != self._cad_job or not (0 <= self.cur < len(self.files)) or self.files[self.cur] != f:
            return
        if im is not None:
            first = self.img is None or self._img_lo is None and not final
            if self.img is not None and self.zoom:  # 그림 크기가 바뀌어도 보던 배율 그대로
                self.zoom *= self.img.width / im.width
            self.img = im
            self._img_lo = lo if final else None
            if first or not final:
                self.zoom = None
                self.pan = [0.0, 0.0]
            self.render()
            if not final:
                self._cad_note("확대용 큰 그림을 그리는 중…")
        elif self.img is not None:
            self.render()
            self._cad_note(f"전체 도면을 그리지 못해 파일 안 작은 그림을 보여 줍니다  ({str(err).splitlines()[0][:60]})")
        else:
            self._draw_empty(f"이 도면을 그릴 수 없습니다\n{err}")
        self._show_info(f)

    def _cad_need_tool(self, f, job):
        if job != self._cad_job:
            return
        if self._cad_asked:
            if self.img is not None:
                self._cad_note("작은 미리보기입니다. 전체 도면은 DWG 바꾸는 도구를 받아야 보입니다 ([도면] 길게 누르기)")
            else:
                self._draw_empty("DWG 를 그리려면 바꾸는 도구가 필요합니다\n[도면] 단추를 누르면 받을 수 있습니다")
            return
        self._cad_asked = True
        if not messagebox.askyesno(APP_NAME, "DWG 도면 전체를 보려면 무료 변환 도구(LibreDWG, 약 "
                                   f"{cadcore.TOOL_SIZE_MB}MB)를 한 번 받아야 합니다.\n"
                                   "받은 뒤에는 다시 받지 않습니다. 지금 받을까요?\n\n"
                                   "(DXF 도면은 도구 없이 바로 보입니다)", parent=self):
            self._cad_need_tool(f, job)
            return

        def got(_p):
            self.configure(cursor="")
            self._msg("DWG 바꾸는 도구를 받았습니다.")
            if 0 <= self.cur < len(self.files) and self.files[self.cur] == f:
                self.show(self.cur)
        self._run_bg(lambda prog: cadcore.download_tool(lambda a, b: prog(f"{a / 1048576:.0f}MB", f"{b / 1048576:.0f}MB")),
                     got, "DWG 바꾸는 도구 받는 중…")

    def open_map(self):
        if not (0 <= self.cur < len(self.files)):
            return
        i = self._info(self.files[self.cur])
        if not i.has_gps:
            messagebox.showinfo(APP_NAME, "이 사진에는 찍은 위치(GPS)가 없습니다.\n"
                                "휴대폰 카메라 설정에서 '위치 태그'를 켜면 다음부터 기록됩니다.", parent=self)
            return
        webbrowser.open(f"https://map.kakao.com/link/map/{i.path.stem},{i.lat:.6f},{i.lon:.6f}")

    # ------------------------------------------------------------ 회전·삭제·전체 화면
    def rotate(self, clockwise: bool):
        if not (0 <= self.cur < len(self.files)):
            return
        f = self.files[self.cur]
        if P.is_cad(f):
            self._msg("캐드 도면은 돌려 저장하지 않습니다 (보기 전용).")
            return
        try:
            P.rotate_file(f, clockwise)
        except P.MultiPageError as e:
            messagebox.showinfo(APP_NAME, f"{f.name}\n\n{e}\n돌려서 저장하면 첫 장만 남고 나머지가 없어지므로 "
                                "돌리지 않았습니다. 파일은 그대로입니다.", parent=self)
            return
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"돌리지 못했습니다.\n{e}", parent=self)
            return
        self._info_cache.pop(f, None)
        self._thumbs.pop(self.cur, None)
        try:
            th = P.thumbnail(f, THUMB)
            self._thumbs[self.cur] = ImageTk.PhotoImage(th)
        except Exception:  # noqa: BLE001
            pass
        self._draw_strip()
        self.show(self.cur)
        self._msg(f"{f.name} 을(를) {'오른쪽' if clockwise else '왼쪽'}으로 돌려 저장했습니다.")

    def delete_current(self):
        """휴지통 단추·Delete 키: 고른 사진이 여러 장이면 모두, 아니면 보는 사진."""
        if not (0 <= self.cur < len(self.files)):
            return
        fs = self._photo_targets()
        if len(fs) > 1:
            self._delete_photos(fs)
            return
        f = fs[0] if fs else self.files[self.cur]
        bin_ = P.has_recycle_bin(f)
        if bin_:
            ok = messagebox.askyesno(APP_NAME, f"{f.name}\n\n이 사진을 휴지통으로 보낼까요?", parent=self)
        else:  # NAS·USB: 처음 고른 단추는 [아니요]라서 Enter를 눌러도 지워지지 않는다
            ok = messagebox.askyesno(APP_NAME, f"{f.name}\n\n이곳(NAS·USB 등)에는 휴지통이 없어 사진이 바로 지워지고, "
                                     "되살릴 수 없습니다.\n\n정말 지울까요?", icon="warning", default="no", parent=self)
        if not ok:
            return
        try:
            if bin_:
                if not P.recycle([f]):
                    return
            else:
                os.remove(f)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, str(e), parent=self)
            return
        keep = self.cur
        self.load_folder(self.folder)
        if self.files:
            self.show(min(keep, len(self.files) - 1))
        self._msg(f"{f.name} 을(를) {'휴지통으로 보냈습니다' if bin_ else '지웠습니다'}.")

    def toggle_full(self):
        if self._full:
            self.exit_full()
            return
        self._full = True
        for w in (self.bar, self.edit_box, self.bar_line, self.status_box, self.title_bar, self.strip_box):
            w.pack_forget()
        self.pw.forget(self.left)
        self.view.configure(bg="black")
        self.attributes("-fullscreen", True)
        self.after(50, self.render)
        self.after(120, self._full_tip)

    def _full_tip(self):
        """전체 화면에 들어가면 돌아오는 방법을 잠깐 보여 준다."""
        import time as _t
        if not self._full or self._slide:
            return
        self._tip_until = _t.time() + 2.5
        self._draw_full_tip()
        self.after(2600, self._draw_full_tip)

    def _draw_full_tip(self):
        import time as _t
        v = self.view
        v.delete("fulltip")
        if not self._full or _t.time() > getattr(self, "_tip_until", 0):
            return
        cw = max(v.winfo_width(), 200)
        t = v.create_text(cw / 2, 40, text="F10 또는 Esc 를 누르면 일반 화면으로 돌아갑니다", fill="white",
                          font=("Malgun Gothic", 12, "bold"), tags="fulltip")
        x0, y0, x1, y1 = v.bbox(t)
        v.tag_lower(v.create_rectangle(x0 - 16, y0 - 8, x1 + 16, y1 + 8, fill="#333a45", outline="", tags="fulltip"), t)

    def exit_full(self):
        if self._slide:
            self.after_cancel(self._slide)
            self._slide = None
        if not self._full:
            return
        self._full = False
        self.attributes("-fullscreen", False)
        self.view.configure(bg=VIEW_BG)
        self.pw.pack_forget()
        self.bar.pack(fill="x")
        self.edit_box.pack(fill="x")
        self.bar_line.pack(fill="x")
        self.status_box.pack(fill="x", side="bottom")
        self.pw.pack(fill="both", expand=True)
        self.pw.forget(self.mid)
        self.pw.add(self.left, minsize=170, width=240)
        self.pw.add(self.mid, minsize=420, stretch="always")
        self.title_bar.pack(fill="x", before=self.view)
        self.strip_box.pack(fill="x", side="bottom")
        self.after(50, self.render)

    def slideshow(self):
        if not self.files:
            return
        if not self._full:
            self.toggle_full()

        def tick():
            self.go(1)
            self._slide = self.after(self.v_slide.get() * 1000, tick)
        self._slide = self.after(self.v_slide.get() * 1000, tick)
        self._msg("슬라이드쇼: Esc 를 누르면 멈춥니다")

    # ------------------------------------------------------------ 길게 누르면 나오는 설정 창
    def _popup(self, btn, title):
        old = getattr(self, "_settings_pop", None)
        if old is not None and old.winfo_exists():
            old.destroy()
        pop = tk.Toplevel(self)
        self._settings_pop = pop
        pop.wm_overrideredirect(True)
        pop.configure(bg=LINE)
        body = tk.Frame(pop, bg="white", padx=12, pady=10)
        body.pack(padx=1, pady=1)
        tk.Label(body, text=title, bg="white", fg=INK2, font=("Malgun Gothic", 10, "bold")).pack(anchor="w", pady=(0, 4))

        def close(_e=None):
            if pop.winfo_exists():
                pop.grab_release()
                pop.destroy()
            self._settings_pop = None

        def place():
            tk.Label(body, text="창 밖을 누르면 닫힙니다", bg="white", fg="#999",
                     font=("Malgun Gothic", 7)).pack(anchor="e", pady=(8, 0))
            pop.update_idletasks()
            pw_, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
            bx, by = btn.winfo_rootx(), btn.winfo_rooty()
            if by - self.winfo_rooty() < 90:
                x, y = bx - 10, by + btn.winfo_height() + 4
            else:
                x, y = bx - pw_ - 10, by - 10
                if x < self.winfo_rootx():
                    x = bx + btn.winfo_width() + 10
            y = max(self.winfo_rooty(), min(y, self.winfo_rooty() + self.winfo_height() - ph))
            pop.geometry(f"+{x}+{y}")

            def outside(e):
                px, py = pop.winfo_rootx(), pop.winfo_rooty()
                if not (px <= e.x_root < px + pop.winfo_width() and py <= e.y_root < py + pop.winfo_height()):
                    close()
            pop.bind("<ButtonPress-1>", outside, add="+")
            pop.bind("<Escape>", close)
            pop.after(10, lambda: (pop.grab_set(), pop.focus_set()) if pop.winfo_exists() else None)
        return pop, body, close, place

    @staticmethod
    def _sub(body, text):
        tk.Label(body, text=text, bg=body["bg"], fg=SUB, font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 2))

    @staticmethod
    def _choices(body, var, values, width=6, cols=4, labels=None, bg="white"):
        """붙어 있는 단추 묶음. 고른 것은 파랑으로 채운다 (bg 는 예전과 맞추려고 남겨 둔 인자)."""
        f = tk.Frame(body, bg=SEG_LINE)
        f.pack(anchor="w")
        bs = []
        for i, v in enumerate(values):
            b = tk.Radiobutton(f, text=str(labels[i] if labels else v), value=v, variable=var, indicatoron=False,
                               width=width, font=("Malgun Gothic", 9), bg="white", fg=INK2, selectcolor=PICK,
                               activebackground=SOFT, relief="flat", offrelief="flat", bd=0, padx=6, pady=3, cursor="hand2")
            b.grid(row=i // cols, column=i % cols, padx=(1 if i % cols == 0 else 0, 1), pady=(1 if i < cols else 0, 1), sticky="nsew")
            bs.append((b, v))

        def paint(*_a):
            try:
                now = var.get()
            except tk.TclError:
                return
            for b, v in bs:
                if b.winfo_exists():
                    on = now == v
                    b.configure(fg="white" if on else INK2, activeforeground="white" if on else INK2,
                                activebackground=PICK if on else SOFT)
        tid = var.trace_add("write", paint)
        f.bind("<Destroy>", lambda e: e.widget is f and _untrace(var, tid), add="+")
        paint()
        return f

    @staticmethod
    def _card(parent, title: str = "", expand: bool = False, pady=(0, 10)):
        """연회색 바탕 위 흰 칸. 안쪽 틀을 돌려준다 (넣고 빼기는 .outer 로)."""
        outer = tk.Frame(parent, bg=CARD_LINE)
        outer.pack(fill="both" if expand else "x", expand=expand, pady=pady)
        card = tk.Frame(outer, bg="white", padx=14, pady=10)
        card.pack(fill="both", expand=True, padx=1, pady=1)
        card.outer = outer
        if title:
            card.title = tk.Label(card, text=title, bg="white", fg=INK2, font=("Malgun Gothic", 9, "bold"), anchor="w")
            card.title.pack(fill="x", pady=(0, 2))
        return card

    @staticmethod
    def _hint(parent, text: str = "", **pack):
        lb = tk.Label(parent, text=text, bg=parent["bg"], fg=SUB, font=("Malgun Gothic", 8), anchor="w", justify="left")
        lb.pack(fill="x", **(pack or {"pady": (0, 2)}))
        return lb

    def pop_sheet(self, btn):
        pop, body, close, place = self._popup(btn, f"{self.work.sheet} 설정")
        self._sub(body, "저장 형식")
        self._choices(body, self.v_sfmt, SHEET_FORMATS, width=9, cols=3)
        self._sub(body, "한 쪽에 넣을 사진 수")
        self._choices(body, self.v_per, SHEET_PER, width=5, cols=6, labels=[f"{n}장" for n in SHEET_PER])
        self._sub(body, "용지")
        self._choices(body, self.v_paper, ("A4", "A3"), width=9, cols=2)
        self._choices(body, self.v_land, (False, True), width=9, labels=["세로", "가로"])
        names = [f.name for f in formsheet.all_forms()]
        if names:
            self._sub(body, "양식 (양식을 고르면 위 설정 대신 양식대로 PDF를 만듭니다)")
            self._choices(body, self.v_form, ["", *names], width=22, cols=1, labels=["기본 (양식 없음)", *names])
        place()

    def pop_resize(self, btn):
        pop, body, close, place = self._popup(btn, "크기·형식 설정")
        self._sub(body, "긴 변 (px)")
        self._choices(body, self.v_long, LONG_SIDES, width=6, cols=4,
                      labels=["그대로" if n == 0 else n for n in LONG_SIDES])
        self._sub(body, "저장 형식")
        self._choices(body, self.v_fmt, FORMATS, width=8, cols=3)
        place()

    def pop_organize(self, btn):
        pop, body, close, place = self._popup(btn, "현장 사진 정리 설정")
        r = self._label_row(body, "나누는 방법")
        self._choices(r, self.v_group, GROUP_MODES, width=9, cols=3).pack(side="left")
        r = self._label_row(body, "같은 현장 거리")
        self._choices(r, self.v_radius, RADII, width=5, cols=5, labels=[radius_label(x) for x in RADII]).pack(side="left")
        self._hint(body, "이 거리 안에서 찍은 사진을 한 현장으로 봅니다.", pady=(4, 0))
        place()

    def _pattern_example(self, p: str) -> str:
        """이름 형식으로 만들어질 이름 예시."""
        bf = self.v_work.get() == "BF 컨설팅"
        return (p.replace("{현장}", self.v_site.get().strip() or "현장").replace("{날짜}", "20261201").replace("{시각}", "093015")
                .replace("{번호}", "001").replace("{원래이름}", "IMG_0001").replace("{내용}", "1.1" if bf else "출입구")) + ".jpg"

    def pop_rename(self, btn):
        pop, body, close, place = self._popup(btn, "이름 형식")
        rows = []

        def paint(*_a):
            now = self.v_pattern.get()
            for fr, mark, name, ex, p in rows:
                on = p == now
                bg = SOFT if on else "white"
                for w in (fr, mark, name, ex):
                    w.configure(bg=bg)
                mark.configure(text="●" if on else "○", fg=PICK if on else "#9aa1ab")
                name.configure(font=("Malgun Gothic", 9, "bold" if on else "normal"))
        for p in P.PATTERNS:
            fr = tk.Frame(body, bg="white", padx=8, pady=4, cursor="hand2")
            fr.pack(fill="x", pady=1)
            mark = tk.Label(fr, font=("Malgun Gothic", 9))
            mark.pack(side="left")
            name = tk.Label(fr, text=p, fg=INK2, width=20, anchor="w")
            name.pack(side="left", padx=(6, 0))
            ex = tk.Label(fr, text=self._pattern_example(p), fg="#444", font=("Malgun Gothic", 8), anchor="w")
            ex.pack(side="left", padx=(8, 0))
            rows.append((fr, mark, name, ex, p))
            for w in (fr, mark, name, ex):
                w.bind("<Button-1>", lambda e, p=p: self.v_pattern.set(p))
        tid = self.v_pattern.trace_add("write", paint)
        pop.bind("<Destroy>", lambda e: e.widget is pop and _untrace(self.v_pattern, tid), add="+")
        paint()
        place()

    def pop_slide(self, btn):
        pop, body, close, place = self._popup(btn, "슬라이드쇼")
        self._sub(body, "넘기는 간격")
        self._choices(body, self.v_slide, SLIDE_SECS, width=5, cols=4, labels=[f"{s}초" for s in SLIDE_SECS])
        place()

    # ------------------------------------------------------------ 기능 창 공통
    def _dialog(self, title, w=620, h=560):
        d = tk.Toplevel(self)
        d.title(title)
        d.configure(bg=BG)
        d.transient(self)
        k = max(1.0, self.winfo_fpixels("1i") / 96)
        winpos.place(d, int(w * k), int(h * k), (self.winfo_rootx() + 80, self.winfo_rooty() + 60))
        try:
            d.iconbitmap(str(P.resource_dir() / "app.ico"))
        except Exception:  # noqa: BLE001
            pass
        d.bind("<Escape>", lambda e: d.destroy())
        body = tk.Frame(d, bg=BG, padx=14, pady=10)
        body.pack(fill="both", expand=True)
        foot = tk.Frame(d, bg=BG, padx=14, pady=10)
        foot.pack(fill="x", side="bottom", before=body)
        d.after(20, d.grab_set)
        return d, body, foot

    def _field(self, parent, label, var, width=30):
        r = self._label_row(parent, label)
        e = ttk.Entry(r, textvariable=var, width=width, font=("Malgun Gothic", 10))
        e.pack(side="left", fill="x", expand=True)
        r.entry = e
        return e

    def _label_row(self, parent, label):
        bg = parent["bg"]
        r = tk.Frame(parent, bg=bg)
        r.pack(fill="x", pady=3)
        r.label = tk.Label(r, text=label, bg=bg, fg="#444", font=("Malgun Gothic", 9), width=12, anchor="w")
        r.label.pack(side="left")
        return r

    def _folder_row(self, parent, label, var):
        """저장 위치: 긴 경로는 끝부분만 보이고 [바꾸기]로 고른다. 마우스를 올리면 전체 경로."""
        r = self._label_row(parent, label)
        lb = tk.Label(r, bg=r["bg"], fg=INK2, font=("Malgun Gothic", 9), anchor="w")
        lb.pack(side="left", fill="x", expand=True)

        def show(*_a):
            p = var.get()
            lb.configure(text=p if len(p) <= 48 else "…" + p[-47:])
        tid = var.trace_add("write", show)
        r.bind("<Destroy>", lambda e: e.widget is r and _untrace(var, tid), add="+")
        show()
        tip = {}

        def enter(_e):
            t = tk.Toplevel(lb)
            t.wm_overrideredirect(True)
            tk.Label(t, text=var.get(), bg="#ffffe8", fg="#222", font=("Malgun Gothic", 8), bd=1, relief="solid", padx=4).pack()
            t.geometry(f"+{lb.winfo_rootx()}+{lb.winfo_rooty() + lb.winfo_height() + 2}")
            tip["w"] = t

        def leave(_e):
            if tip.get("w") is not None and tip["w"].winfo_exists():
                tip["w"].destroy()
            tip["w"] = None
        lb.bind("<Enter>", enter)
        lb.bind("<Leave>", leave)

        def pick():
            d = filedialog.askdirectory(initialdir=var.get() or str(self.folder or Path.home()), parent=parent)
            if d:
                var.set(d)
        r.pick = self._btn(r, "바꾸기", pick, side="left", small=True)
        r.pick.pack_configure(padx=(6, 0))
        return r

    @staticmethod
    def _btn(parent, text, cmd, primary=False, side="right", small=False):
        """주 단추는 주황, 나머지는 흰 바탕 + 얇은 테두리."""
        size = 9 if small else 10
        if primary:
            b = tk.Button(parent, text=text, command=cmd, font=("Malgun Gothic", size, "bold"), bg=ORANGE, fg="white",
                          activebackground="#ff9150", activeforeground="white", relief="flat", padx=18, pady=5,
                          cursor="hand2", bd=0, highlightthickness=0)
        else:
            b = LinedButton(parent, text=text, command=cmd, font=("Malgun Gothic", size), bg="white", fg=INK2,
                            activebackground=SOFT, activeforeground=INK2, disabledforeground="#b5bac2", relief="flat",
                            padx=10 if small else 14, pady=2 if small else 4, cursor="hand2", bd=0, highlightthickness=0)
        b.pack(side=side, padx=4)
        return b

    def _run_bg(self, work, done, busy_text):
        """오래 걸리는 일을 뒤에서 하고, 끝나면 done(결과) 실행."""
        self._msg(busy_text)
        self.configure(cursor="watch")

        def run():
            try:
                r = work(lambda a, b: self.q.put(("status", f"{busy_text} {a}/{b}")))
                self.q.put(("call", lambda: done(r)))
            except Exception as e:  # noqa: BLE001
                tb = traceback.format_exc()
                self.q.put(("call", lambda: self._bg_error(e, tb)))
        threading.Thread(target=run, daemon=True).start()

    def _run_window(self, work, done, title, total, parent=None):
        """_run_bg 와 같지만 진행 정도를 창으로 보여 주고 도중에 그만둘 수 있다."""
        win = progressdlg.ProgressWindow(self, title, total, parent or self, BG)
        self._msg(f"{title} 중…")

        def end(fn):
            self.q.put(("call", lambda: win.close(fn)))

        def run():
            try:
                r = work(win.step)
                end(lambda: done(r))
            except progressdlg.Stopped:
                end(lambda: self._msg("그만두었습니다. 만들던 파일은 남기지 않았습니다."))
            except Exception as e:  # noqa: BLE001
                tb = traceback.format_exc()
                end(lambda e=e: self._bg_error(e, tb))
        threading.Thread(target=run, daemon=True).start()
        return win

    def _bg_error(self, e, tb):
        self.configure(cursor="")
        self._log_error(tb)
        messagebox.showerror(APP_NAME, f"작업 중 문제가 생겼습니다.\n\n{e}", parent=self)

    # ------------------------------------------------------------ 사진에 표시하기·자르기
    def dlg_mark(self, tool="arrow"):
        if not (0 <= self.cur < len(self.files)):
            messagebox.showinfo(APP_NAME, "먼저 사진을 여세요.", parent=self)
            return None
        f = self.files[self.cur]
        if P.is_cad(f):
            messagebox.showinfo(APP_NAME, "캐드 도면은 보기만 됩니다. 표시하기·자르기는 사진에서 쓰세요.", parent=self)
            return None
        try:
            self._marking = markdlg.MarkDialog(self, f, tool, BG, APP_NAME, self.work.marks)
            return self._marking
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"{f.name}\n\n사진을 열 수 없습니다.\n{e}", parent=self)
            return None

    def marked(self, src: Path, new: Path):
        """표시한 새 사진을 목록에 넣고 보여 준다. 고른 사진에 원본이 있었으면 새 사진으로 바꿔 고른다."""
        chosen = [new if f == src else f for f in (self.files[i] for i in self.sel)]
        self.load_folder(self.folder, select=new)
        self.sel = [self.files.index(f) for f in chosen if f in self.files]
        self._draw_strip_marks()
        self._refresh_descs()
        self._msg(f"새 사진으로 저장했습니다: {new.name}  (원본은 그대로)")

    # ------------------------------------------------------------ 1. 현장 사진 정리
    def dlg_organize(self):
        files = self._need_files()
        if not files:
            return
        infos = [self._info(f) for f in files]
        d, body, foot = self._dialog("현장 사진 정리 - 찍은 위치·날짜로 폴더 나누기", 660, 600)
        top = tk.Frame(body, bg=BG)
        top.pack(fill="x", pady=(0, 10))
        gps = sum(i.has_gps for i in infos)
        tk.Label(top, text=f"사진 {len(files)}장", bg=BG, fg=INK2, font=("Malgun Gothic", 12, "bold")).pack(side="left")
        tk.Label(top, text=f"   위치 있음 {gps}장 · 없음 {len(files) - gps}장", bg=BG, fg=SUB,
                 font=("Malgun Gothic", 9)).pack(side="left", pady=(3, 0))
        c = self._card(body)
        r = self._label_row(c, "나누는 방법")
        self._choices(r, self.v_group, GROUP_MODES, width=9, cols=3).pack(side="left")
        far = self._label_row(c, "같은 현장 거리")
        self._choices(far, self.v_radius, RADII, width=5, cols=5, labels=[radius_label(x) for x in RADII]).pack(side="left")
        sc = self._card(body, "현장", expand=True)
        self._hint(sc, "이름을 고치면 그 이름으로 폴더를 만듭니다. 같은 이름은 한 폴더로 합칩니다.")
        box = tk.Frame(sc, bg="white")
        box.pack(fill="both", expand=True, pady=(4, 0))
        site_vars: list[tuple[P.Site, tk.StringVar]] = []

        def fill(*_a):
            if not d.winfo_exists():
                return
            for w in box.winfo_children():
                w.destroy()
            site_vars.clear()
            sites = P.group_sites(infos, self.v_radius.get())
            sc.title.configure(text=f"현장 {len(sites)}곳")
            hdr = tk.Frame(box, bg="white")
            hdr.pack(fill="x")
            for t, wd in (("현장 이름", 24), ("사진", 6), ("찍은 날짜", 22), ("", 6)):
                tk.Label(hdr, text=t, bg="white", fg=SUB, font=("Malgun Gothic", 8), width=wd,
                         anchor="w").pack(side="left", padx=2)
            tk.Frame(box, bg=CARD_LINE, height=1).pack(fill="x", pady=(2, 4))
            for s in sites:
                row = tk.Frame(box, bg="white")
                row.pack(fill="x", pady=2)
                v = tk.StringVar(value=s.name)
                ttk.Entry(row, textvariable=v, width=24, font=("Malgun Gothic", 9)).pack(side="left", padx=2)
                tk.Label(row, text=f"{len(s.photos)}장", bg="white", fg=INK2, width=6, anchor="w",
                         font=("Malgun Gothic", 9)).pack(side="left", padx=2)
                tk.Label(row, text=s.dates, bg="white", fg=INK2, width=22, anchor="w", font=("Malgun Gothic", 9)).pack(
                    side="left", padx=2)
                if s.lat is not None:
                    lk = tk.Label(row, text="지도", fg=PICK, bg="white", cursor="hand2", font=("Malgun Gothic", 9))
                    lk.pack(side="left", padx=2)
                    lk.bind("<Button-1>", lambda e, s=s: webbrowser.open(
                        f"https://map.kakao.com/link/map/현장,{s.lat:.6f},{s.lon:.6f}"))
                site_vars.append((s, v))

        def mode(*_a):  # 날짜만 나누면 거리는 쓰지 않으므로 숨긴다
            if not d.winfo_exists():
                return
            if self.v_group.get() == "날짜만":
                far.pack_forget()
            else:
                far.pack(fill="x", pady=3)
        ids = [(self.v_radius, self.v_radius.trace_add("write", fill)), (self.v_group, self.v_group.trace_add("write", mode))]
        d.bind("<Destroy>", lambda e: e.widget is d and [_untrace(v, i) for v, i in ids], add="+")
        fill()
        mode()
        dest = tk.StringVar(value=str((self.folder or Path.home()) / "현장별 정리"))
        c = self._card(body)
        self._folder_row(c, "저장 위치", dest)
        r = self._label_row(c, "원본")
        self._choices(r, self.v_move, (False, True), width=14, cols=2,
                      labels=["복사 (원본 유지)", "이동"]).pack(side="left")
        warn = tk.Label(r, text="원본 사진이 새 폴더로 옮겨집니다", bg="white", fg="#b35c00", font=("Malgun Gothic", 8))

        def moving(*_a):
            if d.winfo_exists():
                if self.v_move.get():
                    warn.pack(side="left", padx=8)
                else:
                    warn.pack_forget()
        mid = self.v_move.trace_add("write", moving)
        d.bind("<Destroy>", lambda e: e.widget is d and _untrace(self.v_move, mid), add="+")
        moving()

        def go():
            for s, v in site_vars:
                s.name = v.get().strip() or s.name
            mode = self.v_group.get()
            by_site, by_date = mode != "날짜만", mode != "현장만"
            sites = [s for s, _ in site_vars]
            move = self.v_move.get()
            if move and not messagebox.askyesno(APP_NAME, "원본 사진을 새 폴더로 옮깁니다. 계속할까요?", parent=d):
                return
            out = Path(dest.get())
            d.destroy()

            def done(n):
                self.configure(cursor="")
                self._msg(f"{n}장을 {out} 에 정리했습니다.")
                if move and self.folder:
                    self.load_folder(self.folder)
                if messagebox.askyesno(APP_NAME, f"{n}장을 정리했습니다.\n\n{out}\n\n정리한 폴더를 열까요?", parent=self):
                    self.load_folder(out)
            self._run_bg(lambda prog: P.organize(sites, out, by_site, by_date, move, prog), done, "정리하는 중…")
        self._btn(foot, "정리하기", go, primary=True)
        self._btn(foot, "닫기", d.destroy)

    # ------------------------------------------------------------ 2. 이름 일괄 바꾸기
    def dlg_rename(self):
        files = self._need_files(cad=True)
        if files:
            return renamedlg.RenameDialog(self, files, BG, APP_NAME)

    # ------------------------------------------------------------ 3. 사진대지 만들기
    def dlg_sheet(self):
        files = self._need_files()
        if files:
            return sheetdlg.SheetDialog(self, files, BG, APP_NAME)

    # ------------------------------------------------------------ 크기·형식 바꾸기
    def dlg_resize(self):
        files = self._need_files()
        if not files:
            return
        d, body, foot = self._dialog("크기·형식 바꾸기", 600, 360)
        tk.Label(body, text=f"대상 사진 {len(files)}장  ·  원본은 그대로 두고 새 폴더에 저장합니다", bg=BG, fg="#444",
                 font=("Malgun Gothic", 9, "bold")).pack(anchor="w", pady=(0, 6))
        r = self._label_row(body, "긴 변 (px)")
        self._choices(r, self.v_long, LONG_SIDES, width=6, cols=7,
                      labels=["그대로" if n == 0 else n for n in LONG_SIDES], bg=BG).pack(side="left")
        r = self._label_row(body, "형식")
        self._choices(r, self.v_fmt, FORMATS, width=8, cols=3, bg=BG).pack(side="left")
        r = self._label_row(body, "JPG 품질")
        ttk.Scale(r, from_=50, to=100, variable=self.v_quality, orient="horizontal", length=220).pack(side="left")
        ql = tk.Label(r, bg=BG, font=("Malgun Gothic", 9))
        ql.pack(side="left", padx=6)
        self.v_quality.trace_add("write", lambda *a: ql.configure(text=str(int(self.v_quality.get()))))
        ql.configure(text=str(int(self.v_quality.get())))
        dest = tk.StringVar(value=str((self.folder or Path.home()) / "크기변경"))
        self._folder_row(body, "저장 위치", dest)
        tk.Label(body, text="촬영 날짜·위치 정보는 그대로 남습니다. 보고서·카톡 전송용은 1920 또는 1280을 권합니다.",
                 bg=BG, fg="#888", font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 0))

        def go():
            out, ls, fmt, q = Path(dest.get()), self.v_long.get(), self.v_fmt.get(), int(self.v_quality.get())
            d.destroy()

            def done(res):
                self.configure(cursor="")
                self._msg(f"{len(res)}장을 {out} 에 저장했습니다.")
                if messagebox.askyesno(APP_NAME, f"{len(res)}장을 저장했습니다.\n\n{out}\n\n그 폴더를 열까요?", parent=self):
                    self.load_folder(out)
            self._run_bg(lambda prog: P.resize_batch(files, out, ls, fmt, q, prog), done, "크기 바꾸는 중…")
        self._btn(foot, "바꾸기", go, primary=True)
        self._btn(foot, "닫기", d.destroy)

    # ------------------------------------------------------------ 동영상 만들기
    def dlg_video(self):
        files = self._need_files()
        if not files:
            return
        vc = self.cfg.setdefault("video", {})
        d, body, foot = self._dialog("동영상 만들기 - 사진으로 짧은 영상", 1120, 740)
        d._alive = True
        sp_vars = {
            "size": tk.StringVar(value=vc.get("size", "가로 1080p")),
            "fmt": tk.StringVar(value=vc.get("fmt", "MP4")),
            "transition": tk.StringVar(value=vc.get("transition", "서서히 바뀜")),
            "trans_sec": tk.DoubleVar(value=vc.get("trans_sec", 0.8)),
            "motion": tk.StringVar(value=vc.get("motion", "천천히 확대")),
            "fit": tk.StringVar(value=vc.get("fit", "꽉 채우기")),
            "fade": tk.BooleanVar(value=vc.get("fade", True)),
            "title": tk.StringVar(value=vc.get("title", self.v_project.get())),
            "subtitle": tk.StringVar(value=vc.get("subtitle", "")),
            "title_sec": tk.DoubleVar(value=vc.get("title_sec", 3.0)),
            "end_text": tk.StringVar(value=vc.get("end_text", "")),
            "show_caption": tk.BooleanVar(value=vc.get("show_caption", True)),
            "show_date": tk.BooleanVar(value=vc.get("show_date", False)),
            "office": tk.StringVar(value=vc.get("office", "")),
            "music": tk.StringVar(value=""),
        }
        v_each = tk.DoubleVar(value=vc.get("each", 3.0))
        v_total = tk.DoubleVar(value=30.0)
        clips: list[V.Clip] = [V.Clip(f, "", float(v_each.get()), self._info(f).when.strftime("%Y.%m.%d")) for f in files]

        # ---- 왼쪽: 사진 순서·시간·설명 ----
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True)
        r = tk.Frame(left, bg=BG)
        r.pack(fill="x")
        tk.Label(r, text="사진마다", bg=BG, font=("Malgun Gothic", 9, "bold")).pack(side="left")
        ttk.Spinbox(r, from_=0.5, to=30, increment=0.5, textvariable=v_each, width=5).pack(side="left", padx=2)
        tk.Label(r, text="초", bg=BG, font=("Malgun Gothic", 9)).pack(side="left")
        ttk.Button(r, text="모두 적용", command=lambda: set_all(float(v_each.get()))).pack(side="left", padx=(4, 14))
        tk.Label(r, text="전체 길이", bg=BG, font=("Malgun Gothic", 9, "bold")).pack(side="left")
        ttk.Spinbox(r, from_=3, to=600, increment=5, textvariable=v_total, width=5).pack(side="left", padx=2)
        tk.Label(r, text="초에", bg=BG, font=("Malgun Gothic", 9)).pack(side="left")
        ttk.Button(r, text="맞추기", command=lambda: fit_total()).pack(side="left", padx=4)
        tk.Label(left, text="설명은 사진 아래에 글씨로 나옵니다. ▲▼로 순서를 바꾸고 ✕로 뺍니다.", bg=BG, fg="#888",
                 font=("Malgun Gothic", 8)).pack(anchor="w", pady=(4, 2))
        holder = tk.Frame(left, bg="white", highlightthickness=1, highlightbackground="#d5d8de")
        holder.pack(fill="both", expand=True)
        cv = tk.Canvas(holder, bg="white", highlightthickness=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg="white")
        win = cv.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        thumbs: dict[Path, ImageTk.PhotoImage] = {}
        row_vars: list[tuple[tk.StringVar, tk.DoubleVar]] = []

        def thumb(f):
            if f not in thumbs:
                try:
                    thumbs[f] = ImageTk.PhotoImage(P.thumbnail(f, 44))
                except Exception:  # noqa: BLE001
                    thumbs[f] = None
            return thumbs[f]

        def pull():  # 칸에 쓴 값을 clips 로
            for c, (vcap, vsec) in zip(clips, row_vars):
                c.caption = vcap.get()
                try:
                    c.seconds = max(0.5, float(vsec.get()))
                except (tk.TclError, ValueError):
                    pass

        def draw_rows():
            for w in inner.winfo_children():
                w.destroy()
            row_vars.clear()
            for k, c in enumerate(clips):
                row = tk.Frame(inner, bg="white")
                row.pack(fill="x", pady=1, padx=4)
                tk.Label(row, text=str(k + 1), bg="white", fg="#555", width=3, font=("Malgun Gothic", 9)).pack(side="left")
                ph = thumb(c.path)
                if ph:
                    tk.Label(row, image=ph, bg="white", width=48).pack(side="left")
                vcap = tk.StringVar(value=c.caption)
                ttk.Entry(row, textvariable=vcap, font=("Malgun Gothic", 9)).pack(side="left", fill="x", expand=True, padx=4)
                vsec = tk.DoubleVar(value=c.seconds)
                ttk.Spinbox(row, from_=0.5, to=30, increment=0.5, textvariable=vsec, width=4).pack(side="left")
                tk.Label(row, text="초", bg="white", font=("Malgun Gothic", 8)).pack(side="left", padx=(1, 4))
                for t, fn in (("▲", lambda k=k: move(k, -1)), ("▼", lambda k=k: move(k, 1)), ("✕", lambda k=k: drop(k))):
                    tk.Button(row, text=t, command=fn, relief="flat", bg="#eef0f3", bd=0, width=2,
                              font=("Malgun Gothic", 8), cursor="hand2").pack(side="left", padx=1)
                row_vars.append((vcap, vsec))
                vcap.trace_add("write", lambda *a: changed())
                vsec.trace_add("write", lambda *a: changed())

        def move(k, step):
            pull()
            j = k + step
            if 0 <= j < len(clips):
                clips[k], clips[j] = clips[j], clips[k]
                draw_rows()
                changed()

        def drop(k):
            pull()
            if len(clips) > 1:
                clips.pop(k)
                draw_rows()
                changed()

        def set_all(sec):
            pull()
            for c in clips:
                c.seconds = max(0.5, sec)
            draw_rows()
            changed()

        def fit_total():
            pull()
            extra = (float(sp_vars["title_sec"].get()) if sp_vars["title"].get().strip() else 0) + \
                    (2.5 if sp_vars["end_text"].get().strip() else 0)
            each = max(0.5, (float(v_total.get()) - extra) / max(1, len(clips)))
            v_each.set(round(each, 2))
            set_all(each)

        # ---- 오른쪽: 미리보기 + 설정 ----
        tk.Frame(body, bg=LINE, width=1).pack(side="left", fill="y", padx=10)
        right = tk.Frame(body, bg=BG, width=470)
        right.pack(side="left", fill="y")
        PW, PH = 448, 252
        pv = tk.Canvas(right, width=PW, height=PH, bg="black", highlightthickness=0)
        pv.pack()
        ctl = tk.Frame(right, bg=BG)
        ctl.pack(fill="x", pady=(4, 2))
        play_btn = IconButton(ctl, self.icons, "play", lambda: toggle_play(), color="orange", bg=BG, kind="small")
        play_btn.pack(side="left")
        v_t = tk.DoubleVar(value=0.0)
        scale = ttk.Scale(ctl, from_=0, to=10, variable=v_t, orient="horizontal", command=lambda e: show_t())
        scale.pack(side="left", fill="x", expand=True, padx=6)
        lbl_t = tk.Label(ctl, bg=BG, fg="#444", font=("Malgun Gothic", 9), width=13)
        lbl_t.pack(side="left")

        opts = tk.Frame(right, bg=BG)
        opts.pack(fill="x", pady=(4, 0))

        def orow(label):
            rr = tk.Frame(opts, bg=BG)
            rr.pack(fill="x", pady=2)
            tk.Label(rr, text=label, bg=BG, fg="#333", font=("Malgun Gothic", 9, "bold"), width=9, anchor="w").pack(side="left")
            return rr

        def entry(rr, var, w=None):
            e = ttk.Entry(rr, textvariable=var, font=("Malgun Gothic", 9), **({"width": w} if w else {}))
            e.pack(side="left", fill="x", expand=w is None)
            return e
        self._choices(orow("화면 크기"), sp_vars["size"], list(V.SIZES), width=10, cols=4, bg=BG).pack(side="left")
        self._choices(orow("저장 형식"), sp_vars["fmt"], V.FORMATS, width=6, cols=3, bg=BG).pack(side="left")
        rr = orow("전환 효과")
        self._choices(rr, sp_vars["transition"], V.TRANSITIONS, width=11, cols=2, bg=BG).pack(side="left")
        ttk.Spinbox(rr, from_=0.2, to=2.0, increment=0.1, textvariable=sp_vars["trans_sec"], width=4).pack(side="left", padx=(6, 1))
        tk.Label(rr, text="초", bg=BG, font=("Malgun Gothic", 8)).pack(side="left")
        self._choices(orow("움직임"), sp_vars["motion"], V.MOTIONS, width=8, cols=4, bg=BG).pack(side="left")
        rr = orow("사진 맞춤")
        self._choices(rr, sp_vars["fit"], V.FITS, width=9, cols=2, bg=BG).pack(side="left")
        tk.Checkbutton(rr, text="시작·끝 서서히", variable=sp_vars["fade"], bg=BG, activebackground=BG,
                       font=("Malgun Gothic", 8)).pack(side="left", padx=6)
        rr = orow("제목 화면")
        entry(rr, sp_vars["title"])
        ttk.Spinbox(rr, from_=0, to=10, increment=0.5, textvariable=sp_vars["title_sec"], width=4).pack(side="left", padx=(4, 1))
        tk.Label(rr, text="초", bg=BG, font=("Malgun Gothic", 8)).pack(side="left")
        entry(orow("작은 제목"), sp_vars["subtitle"])
        entry(orow("끝 화면"), sp_vars["end_text"])
        entry(orow("사무소 이름"), sp_vars["office"])
        rr = orow("글씨 넣기")
        for t, k in (("사진 설명", "show_caption"), ("촬영일", "show_date")):
            tk.Checkbutton(rr, text=t, variable=sp_vars[k], bg=BG, activebackground=BG,
                           font=("Malgun Gothic", 8)).pack(side="left")
        rr = orow("배경음악")
        tk.Label(rr, textvariable=sp_vars["music"], bg=BG, fg="#555", font=("Malgun Gothic", 8), anchor="w",
                 width=26).pack(side="left")

        def pick_music():
            f = filedialog.askopenfilename(parent=d, title="배경음악 고르기",
                                           filetypes=[("소리 파일", "*.mp3 *.m4a *.wav *.aac *.ogg"), ("모든 파일", "*.*")])
            if f:
                sp_vars["music"].set(f)
        ttk.Button(rr, text="고르기", command=pick_music, width=6).pack(side="left", padx=2)
        ttk.Button(rr, text="빼기", command=lambda: sp_vars["music"].set(""), width=5).pack(side="left")
        tk.Label(right, text="배경음악은 MP4·AVI에만 들어가고, 영상 끝에서 소리가 서서히 줄어듭니다.", bg=BG, fg="#999",
                 font=("Malgun Gothic", 8)).pack(anchor="w")

        def spec() -> V.VideoSpec:
            kw = {}
            for k, v in sp_vars.items():
                try:
                    kw[k] = v.get()
                except tk.TclError:
                    pass
            kw["title"] = kw.get("title", "").replace("\\n", "\n")
            return V.VideoSpec(**kw)

        state = {"r": None, "play": False, "t0": 0.0, "job": None, "ph": None}

        def rebuild():
            state["job"] = None
            if not d.winfo_exists():
                return
            pull()
            sp = spec()
            fw, fh = V.SIZES.get(sp.size, (1920, 1080))
            sc = min(PW / fw, PH / fh)
            r_ = V.Renderer(list(clips), sp, scale=sc if sp.fmt != "GIF" else sc * fw / min(fw, V.GIF_MAX_W))
            state["r"] = r_
            scale.configure(to=max(0.1, r_.total))
            if v_t.get() > r_.total:
                v_t.set(0)
            if not state.get("shown"):  # 처음엔 검은 화면(서서히 밝아지기) 말고 첫 장면을
                state["shown"] = True
                v_t.set(min(1.5, r_.total * 0.2))
            show_t()

        def changed(*_a):
            if state["job"]:
                d.after_cancel(state["job"])
            state["job"] = d.after(250, rebuild)

        def show_t():
            r_ = state["r"]
            if r_ is None or not d.winfo_exists():
                return
            t = float(v_t.get())
            im = r_.frame_at(min(t, r_.total - 1e-3))
            state["ph"] = ImageTk.PhotoImage(im)
            pv.delete("all")
            pv.create_image(PW / 2, PH / 2, image=state["ph"])
            lbl_t.configure(text=f"{int(t // 60)}:{t % 60:04.1f} / {int(r_.total // 60)}:{r_.total % 60:04.1f}")

        def tick():
            if not state["play"] or not d.winfo_exists():
                return
            import time
            t = time.monotonic() - state["t0"]
            if state["r"] is None or t >= state["r"].total:
                stop()
                return
            v_t.set(t)
            show_t()
            d.after(60, tick)

        def toggle_play():
            import time
            if state["play"]:
                stop()
                return
            if state["r"] is None:
                rebuild()
            if float(v_t.get()) >= state["r"].total - 0.05:
                v_t.set(0)
            state["play"] = True
            state["t0"] = time.monotonic() - float(v_t.get())
            play_btn._ib_name = "stop"
            play_btn._set()
            tick()

        def stop():
            state["play"] = False
            play_btn._ib_name = "play"
            play_btn._set()

        for k, v in sp_vars.items():
            v.trace_add("write", changed)
        draw_rows()
        d.after(100, rebuild)
        d.protocol("WM_DELETE_WINDOW", lambda: (stop(), d.destroy()))

        def save_cfg(sp: V.VideoSpec):
            vc.update(size=sp.size, fmt=sp.fmt, transition=sp.transition, trans_sec=sp.trans_sec, motion=sp.motion,
                      fit=sp.fit, fade=sp.fade, title=sp.title, subtitle=sp.subtitle, title_sec=sp.title_sec,
                      end_text=sp.end_text, show_caption=sp.show_caption, show_date=sp.show_date, office=sp.office,
                      each=float(v_each.get()))
            self._refresh_descs()

        def go():
            stop()
            pull()
            sp = spec()
            save_cfg(sp)
            ext = {"MP4": ".mp4", "AVI": ".avi", "GIF": ".gif"}[sp.fmt]
            base = P.safe_name(sp.title.split("\n")[0].strip() or (self.folder.name if self.folder else "영상"))
            out = filedialog.asksaveasfilename(parent=d, title="동영상 저장", defaultextension=ext,
                                               initialdir=str(self.folder or Path.home()), initialfile=base + ext,
                                               filetypes=[(sp.fmt, "*" + ext)])
            if not out:
                return
            cl = list(clips)

            def start(ff):
                d.destroy()

                def done(sec):
                    self.configure(cursor="")
                    self._msg(f"{int(sec)}초 영상을 만들었습니다: {out}")
                    if messagebox.askyesno(APP_NAME, f"{int(sec)}초 영상을 만들었습니다.\n\n{out}\n\n지금 볼까요?", parent=self):
                        try:
                            if os.name == "nt":
                                os.startfile(out)  # noqa: S606
                            else:
                                webbrowser.open(Path(out).as_uri())
                        except Exception:  # noqa: BLE001
                            pass
                self._run_bg(lambda prog: V.make_video(cl, sp, Path(out), prog, ffmpeg=ff), done,
                             "영상 만드는 중… (장면)")

            if sp.fmt == "GIF":
                start(None)
                return
            ff = V.find_ffmpeg()
            if ff:
                start(ff)
                return
            if not messagebox.askyesno(APP_NAME, "MP4·AVI로 저장하려면 영상 도구(ffmpeg, 약 39MB)를 한 번 받아야 합니다.\n"
                                                 "받은 뒤에는 다시 받지 않습니다. 지금 받을까요?\n\n"
                                                 "(GIF는 영상 도구 없이 바로 만들 수 있습니다)", parent=d):
                return

            def got(path):
                self.configure(cursor="")
                if d.winfo_exists():
                    start(path)
            self._run_bg(lambda prog: V.download_ffmpeg(lambda a, b: prog(f"{a / 1048576:.0f}MB", f"{b / 1048576:.0f}MB")),
                         got, "영상 도구 받는 중…")
        self._btn(foot, "영상 만들기", go, primary=True)
        self._btn(foot, "닫기", lambda: (stop(), d.destroy()))
        tk.Label(foot, text="왼쪽 칸을 고치면 미리보기가 바로 바뀝니다. 제목에 \\n 을 쓰면 줄이 바뀝니다.", bg=BG, fg="#999",
                 font=("Malgun Gothic", 8)).pack(side="left")
        return d

    # ------------------------------------------------------------ B급PDF로 보내기
    def to_pdf(self):
        files = self._need_files()
        if not files:
            return
        out = filedialog.asksaveasfilename(parent=self, title="PDF로 저장", defaultextension=".pdf",
                                           initialdir=str(self.folder or Path.home()),
                                           initialfile=f"{self.folder.name if self.folder else '사진'}.pdf",
                                           filetypes=[("PDF", "*.pdf")])
        if not out:
            return
        items = [P.SheetItem(f) for f in files]

        def work(prog):
            ims = []
            for i, it in enumerate(items):
                im = P.open_image(it.path).convert("RGB")
                im.thumbnail((3000, 3000))
                ims.append(im)
                prog(i + 1, len(items))
            ims[0].save(out, "PDF", save_all=True, append_images=ims[1:], resolution=200)
            return len(ims)

        def done(n):
            self.configure(cursor="")
            self._msg(f"사진 {n}장을 PDF로 묶었습니다: {out}")
            self._open_file(out)
        self._run_bg(work, done, "PDF로 묶는 중…")

    def _open_file(self, path):
        """B급PDF가 깔려 있으면 그것으로, 아니면 기본 프로그램으로 연다."""
        exe = self._bpdf_exe()
        try:
            if exe:
                import subprocess
                subprocess.Popen([exe, str(path)])
            elif os.name == "nt":
                os.startfile(str(path))  # noqa: S606
            else:
                webbrowser.open(Path(path).as_uri())
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"파일을 열지 못했습니다.\n{e}", parent=self)

    @staticmethod
    def _bpdf_exe() -> str | None:
        if os.name != "nt":
            return None
        try:
            import winreg
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for sub in (r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                            r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
                    try:
                        with winreg.OpenKey(root, sub) as k:
                            for i in range(winreg.QueryInfoKey(k)[0]):
                                name = winreg.EnumKey(k, i)
                                with winreg.OpenKey(k, name) as kk:
                                    try:
                                        dn = winreg.QueryValueEx(kk, "DisplayName")[0]
                                    except OSError:
                                        continue
                                    if "B급PDF" in dn or "PDF이미지변환기" in dn or "PDF-Image" in dn:
                                        loc = winreg.QueryValueEx(kk, "InstallLocation")[0]
                                        exe = Path(loc) / "PDF이미지변환기.exe"
                                        if exe.exists():
                                            return str(exe)
                    except OSError:
                        continue
        except Exception:  # noqa: BLE001
            pass
        return None

    # ------------------------------------------------------------ 기타
    def _msg(self, text):
        self.status.configure(text=text)

    def _log_error(self, tb):
        try:
            with open(P.app_data_dir() / "오류기록.txt", "a", encoding="utf-8") as f:
                f.write(tb + "\n")
        except Exception:  # noqa: BLE001
            pass

    def report_callback_exception(self, exc, val, tb):
        text = "".join(traceback.format_exception(exc, val, tb))
        self._log_error(text)
        try:
            messagebox.showerror(APP_NAME, f"문제가 생겼습니다.\n\n{val}\n\n(오류기록.txt에 남겼습니다)", parent=self)
        except Exception:  # noqa: BLE001
            pass

    def _close(self):
        if self._files_busy:
            messagebox.showinfo(APP_NAME, "파일을 옮기거나 복사하는 중입니다.\n끝난 뒤에 닫아 주세요.", parent=self)
            return
        mark = getattr(self, "_marking", None)
        if mark and mark.d.winfo_exists() and not mark.close():  # 표시하던 사진이 있으면 저장할지 먼저 묻는다
            return
        self.cfg.update(sheet_per=self.v_per.get(), sheet_land=bool(self.v_land.get()), sheet_paper=self.v_paper.get(),
                        project=self.v_project.get(), long=self.v_long.get(), fmt=self.v_fmt.get(),
                        quality=int(self.v_quality.get()), radius=self.v_radius.get(), group=self.v_group.get(),
                        pattern=self.v_pattern.get(), sheet_fmt=self.v_sfmt.get(), sheet_form=self.v_form.get(),
                        site=self.v_site.get(), slide=self.v_slide.get(),
                        work=self.v_work.get(), sort=self.v_sort.get())
        self.cfg["recent_open"] = bool(self.tree.item(self._recent_node, "open"))
        save_settings(self.cfg)
        self.destroy()

    # ------------------------------------------------------------ 업데이트
    def check_update(self, manual=False):
        self.upd_btn.configure(state="disabled")

        def run():
            try:
                self.q.put(("upd_found", updater.check(APP_VERSION), manual))
            except updater.UpdateUnavailable as e:
                self.q.put(("upd_err", str(e), manual))
        threading.Thread(target=run, daemon=True).start()

    def _on_update_found(self, rel, manual):
        self.upd_btn.configure(state="normal")
        if rel is None:
            if manual:
                messagebox.showinfo(APP_NAME, f"지금 최신 버전(v{APP_VERSION})을 쓰고 있습니다.", parent=self)
            return
        notes = f"\n\n바뀐 점:\n{rel.notes[:600]}" if rel.notes else ""
        if not messagebox.askyesno(APP_NAME, f"새 버전 v{rel.version}이 나왔습니다. (지금 v{APP_VERSION}){notes}\n\n"
                                             "지금 업데이트할까요? 받은 뒤 프로그램이 잠시 닫혔다가 다시 열립니다.",
                                   parent=self):
            return
        self.upd_btn.configure(state="disabled")

        def run():
            try:
                path = updater.download(rel, lambda dn, t: self.q.put(("status", f"새 버전 받는 중… {dn / 1048576:.1f}MB")))
                self.q.put(("upd_ready", path))
            except Exception as e:  # noqa: BLE001
                self.q.put(("error", f"업데이트를 받지 못했습니다.\n\n{e}"))
        threading.Thread(target=run, daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "thumb":
                    _k, gen, i, im = msg
                    if gen == self._gen and im is not None:
                        self._thumbs[i] = ImageTk.PhotoImage(im)
                        x = i * CELL_W + 4
                        self.strip.create_image(x + (CELL_W - 8) / 2, 8 + THUMB / 2, image=self._thumbs[i])
                        self.strip.tag_raise("mark")
                elif kind == "call":
                    msg[1]()
                elif kind == "upd_found":
                    self._on_update_found(msg[1], msg[2])
                elif kind == "upd_err":
                    self.upd_btn.configure(state="normal")
                    if msg[2] and messagebox.askyesno(APP_NAME, f"{msg[1]}\n\n다운로드 페이지를 열까요?", parent=self):
                        webbrowser.open(updater.PAGE_URL)
                elif kind == "upd_ready":
                    try:
                        updater.run_installer(msg[1])
                        self.after(300, self._close)
                    except Exception as e:  # noqa: BLE001
                        messagebox.showerror(APP_NAME, f"설치 프로그램을 실행하지 못했습니다.\n{e}", parent=self)
                elif kind == "status":
                    self.status.configure(text=msg[1])
                elif kind == "error":
                    self.upd_btn.configure(state="normal")
                    messagebox.showerror(APP_NAME, msg[1], parent=self)
        except queue.Empty:
            pass
        finally:  # 한 작업에서 오류가 나도 다음 소식은 계속 받는다
            self.after(50, self._poll)


# ---------------------------------------------------------------- 자체 점검 (빌드 확인용)
def _selftest(out_file: str) -> None:
    lines = []
    try:
        import tempfile

        import samples
        tmp = Path(tempfile.mkdtemp(prefix="bview_"))
        src = tmp / "현장사진"
        src.mkdir()
        samples.make_samples(src)
        infos = [P.read_info(f) for f in P.list_images(src)]
        sites = P.group_sites(infos)
        n = P.organize(sites, tmp / "정리")
        pages = P.make_photo_sheet([P.SheetItem(i.path, "설명", "2026.12.01") for i in infos], tmp / "대지.pdf",
                                   project="점검", per_page=4)
        for ext in (".xlsx", ".hwpx"):
            assert photosheet.make([P.SheetItem(i.path, "설명", "2026.12.01") for i in infos], tmp / f"대지{ext}", per_page=4) == pages
        import photomark as M
        got = M.save_copy(infos[0].path, [M.Mark("arrow", [(100, 100), (500, 400)], unit=1600), M.Mark("text", [(100, 500)], unit=1600, text="확인")], None)
        assert got.exists() and P.read_info(got).taken == infos[0].taken
        got.unlink()
        res = P.resize_batch([i.path for i in infos], tmp / "작게", 640)
        lines.append(f"core=ok sites={len(sites)} organized={n} pages={pages} resized={len(res)} heic={P.HEIC}")
        old_ad = os.environ.get("APPDATA")   # 시험 양식이 사람의 양식 목록에 섞이지 않게
        os.environ["APPDATA"] = str(tmp / "appdata")
        try:  # PDF 양식 읽기(pypdf)와 화면 그림(pdfium)이 설치 파일에 제대로 들어갔는지
            fm = formsheet.import_form(tmp / "대지.pdf", "점검", 0)
            fm.boxes = [formsheet.Box("photo", 15, 30, 180, 100, 1), formsheet.Box("caption", 15, 135, 180, 10, 1)]
            fm.save()
            fp = formsheet.make([P.SheetItem(i.path, "설명") for i in infos], tmp / "양식대지.pdf", fm, "점검")
            lines.append(f"form=ok pages={fp} render={formsheet.render(fm, 300, 400).width > 100}")
        finally:
            if old_ad is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old_ad
        clips = [V.Clip(i.path, "설명", 1.0, "2026.12.01") for i in infos]
        vs = V.VideoSpec(size="가로 720p", title="점검", end_text="끝", fmt="GIF")
        V.make_video(clips, vs, tmp / "a.gif")
        vid = f"gif={(tmp / 'a.gif').stat().st_size > 10000}"
        if V.find_ffmpeg():
            vs.fmt = "MP4"
            V.make_video(clips, vs, tmp / "a.mp4")
            vid += f" mp4={(tmp / 'a.mp4').stat().st_size > 10000}"
        lines.append("video=ok " + vid)
        import numpy  # noqa: F401  사진 인식에 쓰는 꾸러미가 설치 파일에 제대로 들어갔는지
        import onnxruntime
        import photoname
        names, raw = photoname.subjects()
        lines.append(f"ai=ok subjects={len(names)} bytes={len(raw)} cpu={'CPUExecutionProvider' in onnxruntime.get_available_providers()}")
        # 캐드 도면: ezdxf 가 설치 파일에 들어갔는지, 한글 글자까지 그려지는지, DWG 바꾸는 도구가 도는지
        import ezdxf
        cad_dir = tmp / "도면"
        cad_dir.mkdir()
        doc = ezdxf.new("R2018")
        msp = doc.modelspace()
        msp.add_lwpolyline([(0, 0), (10000, 0), (10000, 7000), (0, 7000)], close=True)
        msp.add_text("거실 평면도", height=500).set_placement((1000, 3000))
        doc.saveas(cad_dir / "평면.dxf")
        old_ad = os.environ.get("APPDATA")
        os.environ["APPDATA"] = str(tmp / "appdata")
        try:
            im = cadcore.render(cad_dir / "평면.dxf", cadcore.DEFAULT_STYLE, long=1200)
            dark = sum(im.convert("L").histogram()[:128])
            cad = f"cad=ok dxf={im.width == 1200 and dark > 2000}"
            dwg = os.environ.get("BVIEW_SAMPLE_DWG")
            if dwg and Path(dwg).exists():
                th = cadcore.dwg_thumbnail(Path(dwg))
                im = cadcore.render(Path(dwg), cadcore.DEFAULT_STYLE, long=1200)
                cad += f" dwg={im.width > 500} thumb={th is not None}"
            lines.append(cad)
        finally:
            if old_ad is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old_ad
        app = App(str(src))
        app.update()
        app.after(100, app.update)
        import time
        t0 = time.time()
        while len(app._thumbs) < 5 and time.time() - t0 < 20:
            app.update()
            time.sleep(0.05)
        app.go(1)
        app.zoom_by(2)
        app.render()
        app.select_all()
        for fn in (app.dlg_mark, app.dlg_sheet, app.dlg_rename, app.dlg_organize, app.dlg_resize, app.dlg_video):
            fn()
            app.update()
            for w in app.winfo_children():
                if isinstance(w, tk.Toplevel):
                    w.destroy()
        lines.append(f"ui=ok files={len(app.files)} thumbs={len(app._thumbs)} shown={app._ph is not None}")
        # 보고 있는 사진을 붙잡고 있지 않은지 (윈도우에서는 잡혀 있으면 이름 바꾸기·지우기가 안 됨)
        cur = app.files[app.cur]
        moved = cur.with_name("_점검" + cur.name)
        try:
            os.rename(cur, moved)
            os.rename(moved, cur)
            free = True
        except OSError:
            free = False
        app._strip_click(type("E", (), {"x": 2 * CELL_W + 20})(), "one")
        one = app.sel == [2] and len(app.targets()) == len(app.files)
        app._strip_click(type("E", (), {"x": 4 * CELL_W + 20})(), "range")
        lines.append(f"pick=ok free={free} one={one} range={app.sel == [2, 3, 4]}")
        app.destroy()
    except Exception:  # noqa: BLE001
        lines.append("error\n" + traceback.format_exc())
    Path(out_file).write_text("\n".join(lines), encoding="utf-8")


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        _selftest(sys.argv[2])
        return
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    App(sys.argv[1] if len(sys.argv) > 1 else None).mainloop()


if __name__ == "__main__":
    main()
