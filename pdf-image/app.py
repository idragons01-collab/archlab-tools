"""B급PDF - 윈도우용 데스크톱 프로그램.

화면 구성
  왼쪽   : 열린 파일 목록, 페이지 썸네일
  가운데 : 선택한 페이지 크게 미리보기
  오른쪽 : 기능 단추 (이미지로 저장, PDF 추출·분리, 합치기)
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk

import appframe
import converter as cv
import dialogs
from iconbutton import INK, IconButton, IconSet
import editor as E
import printing
import updater
import winpos

APP_NAME = "B급PDF"
APP_VERSION = "1.10.1"
THUMB_W = 120
ACCENT = "#1f5aa6"

try:  # 끌어다 놓기(드래그앤드롭)
    from tkinterdnd2 import DND_FILES, TkinterDnD
    _BaseTk = TkinterDnD.Tk
    HAS_DND = True
except Exception:  # pragma: no cover
    _BaseTk = tk.Tk
    HAS_DND = False


def resource_path(name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def open_folder(path: Path) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


def pages_label(pages: list[int]) -> str:
    """[0,1,2,4] → '1-3, 5'"""
    if not pages:
        return "없음"
    nums = sorted(p + 1 for p in pages)
    out, start, prev = [], nums[0], nums[0]
    for n in nums[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        out.append(str(start) if start == prev else f"{start}-{prev}")
        if n is not None:
            start = prev = n
    return ", ".join(out)


class Doc:
    """열린 파일 하나 (PDF 또는 이미지). 이미지는 보기·편집용 임시 PDF를 함께 만든다."""

    def __init__(self, path: str, password: str | None = None):
        import tempfile
        self.path = Path(path)
        self.password = password
        self.is_pdf = cv.is_pdf(path)
        self.annots: dict[int, list[dict]] = {}
        self.undo: list[dict] = []
        self.redo: list[dict] = []
        self.dirty = False
        if self.is_pdf:
            self.src_pdf = self.path
            self.src_pwd = password
        else:
            tmp = Path(tempfile.mkdtemp(prefix="pdfimg_")) / f"{self.path.stem}.pdf"
            cv._frames_to_pdf(cv._load_frames(self.path), tmp)
            self.src_pdf, self.src_pwd = tmp, None
        self.pdf = cv.open_pdf(self.src_pdf, self.src_pwd)
        with cv.PDFIUM_LOCK:
            self.count = len(self.pdf)
        self._sizes: dict[int, tuple[float, float]] = {}
        self._chars: dict[int, list] = {}
        self._images: dict[int, list] = {}

    def turns(self, idx: int) -> int:
        """편집으로 더 돌린 횟수 (시계 방향 90도 단위)."""
        return E.page_turns(self.annots.get(idx))

    def _turn_boxes(self, idx, boxes, keep_first=False):
        """돌리기 전 화면 좌표의 상자들을 돌린 뒤 화면 좌표로."""
        W, H = self.base_size(idx)
        out = []
        for item in boxes:
            head, b = (item[:1], item[1:]) if keep_first else ((), item)
            x0, y0, x1, y1 = b
            w, h = W, H
            for _ in range(self.turns(idx)):
                (x0, y0), (x1, y1) = E._rot_pt(x0, y0, w, h), E._rot_pt(x1, y1, w, h)
                x0, y0, x1, y1 = E.norm_rect((x0, y0, x1, y1))
                w, h = h, w
            out.append(head + (x0, y0, x1, y1))
        return out

    def chars(self, idx: int) -> list:
        """이 쪽의 PDF 글자 (글자 맞춤용, 한 번 읽으면 기억)."""
        key = (idx, self.turns(idx))
        if key not in self._chars:
            try:
                base = cv.page_chars(self.pdf, idx) if self.is_pdf else []
                self._chars[key] = self._turn_boxes(idx, base, keep_first=True) if key[1] else base
            except Exception:  # noqa: BLE001
                self._chars[key] = []
        return self._chars[key]

    def images(self, idx: int) -> list:
        """이 쪽의 그림 자리 (쪽 전체를 덮는 스캔 그림은 뺀다)."""
        key = (idx, self.turns(idx))
        if key not in self._images:
            try:
                W, H = self.base_size(idx)
                boxes = cv.page_images(self.pdf, idx) if self.is_pdf else []
                boxes = [b for b in boxes if (b[2] - b[0]) * (b[3] - b[1]) < 0.6 * W * H]
                self._images[key] = self._turn_boxes(idx, boxes) if key[1] else boxes
            except Exception:  # noqa: BLE001
                self._images[key] = []
        return self._images[key]

    def vertical(self, idx: int) -> bool:
        try:
            return (cv.page_rotation(self.pdf, idx) + 90 * self.turns(idx)) % 180 == 90
        except Exception:  # noqa: BLE001
            return False

    def base_size(self, idx: int) -> tuple[float, float]:
        if idx not in self._sizes:
            with cv.PDFIUM_LOCK:
                self._sizes[idx] = tuple(self.pdf[idx].get_size())  # pt
        return self._sizes[idx]

    def page_size(self, idx: int) -> tuple[float, float]:
        w, h = self.base_size(idx)
        return (h, w) if self.turns(idx) % 2 else (w, h)

    def render_base(self, idx: int, scale: float) -> Image.Image:
        with cv.PDFIUM_LOCK:
            page = self.pdf[idx]
            img = page.render(scale=scale, rotation=90 * self.turns(idx),
                              fill_color=(255, 255, 255, 255)).to_pil()
            page.close()
        return img.convert("RGB")

    def rotate_cw(self, idx: int) -> None:
        """이 쪽을 시계 방향으로 90도 (편집 내용도 함께). 되돌리기 가능."""
        W, H = self.page_size(idx)
        lst = self.annots.setdefault(idx, [])
        E.rotate_annots_cw(lst, W, H)
        lst.insert(0, {"kind": "rotate"})

    def render(self, idx: int, max_w: int, max_h: int, with_annots=True) -> Image.Image:
        w, h = self.page_size(idx)
        scale = min(max_w / w, max_h / h)
        img = self.render_base(idx, scale)
        if with_annots and self.annots.get(idx):
            img = E.draw_overlay(img, self.annots[idx], scale)
        return img

    def has_edits(self) -> bool:
        return any(self.annots.values())

    def push_undo(self):
        self.undo.append(E.snapshot(self.annots))
        del self.undo[:-100]
        self.redo.clear()
        self.dirty = True

    def close(self):
        if self.pdf is not None:
            with cv.PDFIUM_LOCK:
                self.pdf.close()
            self.pdf = None

    @property
    def kind(self):
        return "PDF" if self.is_pdf else "이미지"


EDIT_TOOLS = [
    # (키, 아이콘, 이름, 설명)
    ("select", "👆", "선택", "이동·크기\nDel 삭제"),
    ("text", "T", "글자 넣기", "클릭해서\n입력"),
    ("retext", "✎", "글씨 수정", "덮고 새로\n쓰기"),
    ("highlight", "🖍", "형광펜", "끌어서\n칠하기"),
    ("whiteout", "▭", "지우기", "흰색으로\n가리기"),
    ("underline", "U̲", "밑줄", "끌어서\n긋기"),
    ("strike", "S̶", "중간선", "가운데\n줄 긋기"),
    ("pen", "✒", "펜", "자유롭게\n그리기"),
    ("stamp", "🖋", "서명·도장", "서명 추가\n도장 찍기"),
]
# 길게 누름으로 보는 시간(ms). 휴대폰·윈도우 터치의 일반적인 길게 누르기(약 0.4~0.5초)에 맞춤.
LONG_PRESS_MS = 500
# 도구별 설정 창에 보일 항목: 색 종류(pen/hl), 선 굵기, 글자 크기
TOOL_SETTINGS = {
    "text": ("pen", False, True),
    "retext": ("pen", False, False),
    "highlight": ("hl", False, False),
    "underline": ("pen", True, False),
    "strike": ("pen", True, False),
    "pen": ("pen", True, False),
}
PEN_COLORS = ["#111111", "#d0201b", "#1a3fa8", "#1d8a3a", "#e07b00", "#7b2fb5", "#7a7a7a", "#ffffff"]
HL_COLORS = ["#ffe600", "#9cf06b", "#7fe3ff", "#ff9ad5", "#ffb347", "#c7a6ff"]
RECENT_MAX = 8  # 최근에 연 파일·폴더를 몇 개까지 보여 줄지
TOOL_CURSOR = {"select": "arrow", "text": "xterm", "pen": "pencil", "stamp": "hand2"}


def _merge_line_boxes(boxes):
    """글자 상자들을 줄마다 하나로 합친다 (검색 표시용)."""
    out = []
    for b in boxes:
        if out and abs((out[-1][1] + out[-1][3]) / 2 - (b[1] + b[3]) / 2) < max(2.0, (b[3] - b[1]) * 0.6) \
                and b[0] >= out[-1][0] - 2:
            o = out[-1]
            out[-1] = (min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3]))
        else:
            out.append(tuple(b))
    return out


BG = "#f6f7f9"  # 화면 바탕 (예전보다 밝게)
STAMP_BG, STAMP_LINE, STAMP_INK = "#fdecea", "#efb3ac", "#c8281e"  # 서명·도장 강조 (인주색)
EDIT_ZOOM = 1.0  # 편집 줄 아이콘: 그림 파일을 95% 크기(21px)로 바로 그려 둠 → 다시 줄이지 않아 번지지 않는다
GAP = 16       # 편집 줄 묶음 사이 간격
HEAD_H = 24     # 열린 파일·미리보기 머리줄 높이 (두 창 윗선 맞춤)


class App(_BaseTk):
    def report_callback_exception(self, exc, val, tb):  # noqa: D401
        """단추·마우스 처리 중 오류가 나면 조용히 멈추지 말고 알리고 기록한다."""
        import traceback
        text = "".join(traceback.format_exception(exc, val, tb))
        try:
            log = E.data_dir().parent / "오류기록.txt"
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"--- {APP_NAME} {APP_VERSION}\n{text}\n")
        except Exception:  # noqa: BLE001
            log = None
        try:
            messagebox.showerror(APP_NAME, f"작업 중 오류가 났습니다.\n\n{val}\n\n"
                                           + (f"기록: {log}" if log else ""))
        except Exception:  # noqa: BLE001
            pass

    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        appframe.color_title(self)
        w, h = winpos.place(self, 1280, 800)
        self.minsize(min(1000, w), min(620, h))
        try:
            self.iconbitmap(resource_path("app.ico"))
        except Exception:
            pass

        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        font = ("Malgun Gothic", 10)
        self.option_add("*Font", font)
        style.configure(".", font=font)
        # 화면 바탕: 더 밝은 회색
        self.configure(bg=BG)
        for st in ("TFrame", "TLabel", "TPanedwindow", "TCheckbutton", "TRadiobutton", "TLabelframe",
                   "TLabelframe.Label", "TSeparator"):
            style.configure(st, background=BG)
        style.configure("Act.TButton", font=("Malgun Gothic", 10, "bold"), padding=(6, 6))
        style.configure("Head.TLabel", font=("Malgun Gothic", 11, "bold"), foreground=ACCENT)
        style.configure("Sub.TLabel", foreground="#666")

        self.docs: list[Doc] = []
        self.cur: Doc | None = None
        self.cur_page = 0
        self.selected: set[int] = set()
        self.anchor = 0
        self.zoom = 1.0  # 1.0 = 창에 맞춤
        self.thumb_imgs: dict[int, ImageTk.PhotoImage] = {}
        self.thumb_items: dict[int, tuple[int, int]] = {}
        self._thumb_layout: list[tuple[float, float, float, int]] = []
        self._thumb_queue: list[int] = []
        self._thumb_doc = None
        self.thumb_job = None
        self.preview_imgs: list = []
        self._preview_job = None
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.action_buttons: list[ttk.Button] = []
        self.tool = "select"
        self.tool_btns: dict[str, tk.Widget] = {}
        self.sel_annot: dict | None = None
        self.pending_stamp: Path | None = None
        self._drag = None
        self._base_cache = {}
        self._scale = 1.0
        self._origin = (0.0, 0.0)
        # 도구마다 따로 쓰는 색·선 굵기 (한 도구의 색을 바꿔도 다른 도구는 그대로)
        self.tool_colors = {"text": "#d0201b", "retext": "#111111", "highlight": "#ffe600",
                            "underline": "#d0201b", "strike": "#d0201b", "pen": "#d0201b"}
        self.tool_widths = {"underline": 1.5, "strike": 1.5, "pen": 1.5}
        # 글자 넣기·글씨 수정의 마지막 글꼴·정렬 (다음에도 그대로)
        self.tool_fonts: dict[str, str | None] = {"text": None, "retext": None}
        self.tool_aligns = {"text": "left", "retext": "left"}
        self.stamp_scope = ("cur", "")  # 서명·도장 넣을 페이지
        self.two_up = False  # 미리보기 두 쪽 보기
        self._layout: list[tuple[int, float, float]] = []  # 보이는 쪽: (쪽, x, y)
        self._find = {"q": "", "hits": [], "i": -1, "doc": None}  # 글자 검색
        self.rot_turns, self.rot_scope = 1, "cur"  # 회전 단추: 오른쪽 90°, 지금 쪽
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.icons = IconSet(self, style="solid")  # 꽉 찬 그림 아이콘 (B급PDF 1.9)
        self._bg = BG
        self._init_settings()
        self._build_toolbar()
        self._build_edit_bar(self)
        self._build_statusbar()
        self._build_body()
        self._bind_keys()
        if HAS_DND:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._on_drop)
        self._build_thumbs()
        self._update_info()
        self.after(100, self._poll)

    # ================= 화면 만들기 =================
    def _icon_cell(self, parent, name, label, command, color="gray", tip=None, kind="round",
                   long_press=None, swatch=None, label_top=False, long_runs=True):
        """아이콘 단추 + 이름 묶음 (label_top: 이름이 위, 그림이 아래). swatch: 아이콘을 현재 색으로."""
        bg = self._bg
        f = tk.Frame(parent, bg=bg)
        lab = tk.Label(f, text=label, bg=bg, fg=INK, font=("Malgun Gothic", 8, "bold"))
        if label_top:
            lab.pack()
        b = IconButton(f, self.icons, name, command, color=color, bg=bg, kind=kind, tooltip=tip,
                       long_press=long_press, long_ms=LONG_PRESS_MS, long_runs=long_runs)
        b.pack()
        if not label_top:
            lab.pack()
        lab.bind("<ButtonPress-1>", b._press)  # 이름을 눌러도 단추와 같게
        lab.bind("<ButtonRelease-1>", lambda e, b=b: b._release(self._fake_inside(b)))
        if kind == "small":
            b._ib_zoom = EDIT_ZOOM  # 편집 줄 아이콘은 조금 작게
        if swatch:  # 현재 색은 아이콘 선 색으로 보여 준다
            b.set_tint(swatch)
        elif kind == "small":  # 편집 줄에서 색을 고르지 않는 단추는 검정
            b.set_tint(INK)
        return f, b

    def _build_toolbar(self):
        bar = tk.Frame(self, bg=self._bg, padx=8, pady=2)
        bar.pack(fill="x")
        self._top_bar = bar

        def put(name, label, cmd, color="black", padx=(3, 3)):  # 맨 윗줄: 얇은 선 아이콘, 검정
            f, b = self._icon_cell(bar, name, label, cmd, "black", kind="square", label_top=True)
            f.pack(side="left", padx=padx)
            return b
        put("open_doc", "파일", self.open_files)
        put("open_folder", "폴더", self.open_folder, "orange")
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=4, pady=8)
        put("undo", "취소", self.undo)
        put("redo", "복구", self.redo)
        put("clear", "비우기", self.clear_page_edits)
        self.action_buttons.append(put("save", "저장", self.save_edits, "orange"))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=4, pady=8)
        put("prev", "이전", lambda: self.page_step(-1))
        # 페이지 칸: 아이콘 칸과 같은 높이에 세로 가운데 맞춤, 아래에 이름
        pg = tk.Frame(bar, bg=self._bg)
        pg.pack(side="left", padx=3)
        tk.Label(pg, text="페이지", bg=self._bg, fg=INK, font=("Malgun Gothic", 8, "bold")).pack()
        ih = self.icons.cells["square"]
        row = tk.Frame(pg, bg=self._bg, height=ih)
        row.pack(fill="x")
        row.pack_propagate(False)
        inner = tk.Frame(row, bg=self._bg)
        inner.place(relx=0.5, rely=0.5, anchor="center")
        self.page_var = tk.StringVar(value="")
        ent = ttk.Entry(inner, textvariable=self.page_var, width=4, justify="center")
        ent.pack(side="left")
        ent.bind("<Return>", self._on_page_entry)
        self.page_total = tk.Label(inner, text="/ 0", bg=self._bg, fg=INK, font=("Malgun Gothic", 9))
        self.page_total.pack(side="left", padx=(3, 0))
        inner.update_idletasks()
        row.configure(width=max(inner.winfo_reqwidth() + 4, 70))
        put("next", "다음", lambda: self.page_step(1))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=4, pady=8)
        put("zoom_out", "축소", lambda: self.set_zoom(self.zoom / 1.25))
        put("zoom_in", "확대", lambda: self.set_zoom(self.zoom * 1.25))
        put("fit", "화면 맞춤", lambda: self.set_zoom(1.0))
        self.view_btn = put("one_page", "한 쪽", self.toggle_two_up)
        self.view_lbl = self.view_btn.master.winfo_children()[0]
        put("fullscreen", "전체 화면", self.toggle_focus)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=4, pady=8)
        # 글자 검색: 이름 위, 칸과 단추 아래
        sf = tk.Frame(bar, bg=self._bg)
        sf.pack(side="left", padx=3)
        tk.Label(sf, text="검색", bg=self._bg, fg=INK, font=("Malgun Gothic", 8, "bold")).pack()
        srow = tk.Frame(sf, bg=self._bg, height=self.icons.cells["square"])
        srow.pack(fill="x")
        sin = tk.Frame(srow, bg=self._bg)
        sin.place(relx=0, rely=0.5, anchor="w")
        self.find_var = tk.StringVar()
        self.find_ent = ttk.Entry(sin, textvariable=self.find_var, width=16)
        self.find_ent.pack(side="left")
        self.find_ent.bind("<Return>", lambda e: self.find_step(-1 if e.state & 0x0001 else 1))
        self.find_ent.bind("<Escape>", lambda e: self.find_clear())
        IconButton(sin, self.icons, "search", lambda: self.find_step(1), color="black", bg=self._bg,
                   kind="square").pack(side="left")
        self.find_lbl = tk.Label(sin, text="", bg=self._bg, fg="#666", font=("Malgun Gothic", 8))
        self.find_lbl.pack(side="left", padx=(2, 0))
        sin.update_idletasks()
        srow.configure(width=sin.winfo_reqwidth() + 70)
        f, self.upd_btn = self._icon_cell(bar, "update", "업데이트", lambda: self.check_update(manual=True),
                                          "black", kind="square", label_top=True)
        f.pack(side="right")
        hint = "파일을 창에 끌어다 놓아도 열립니다" if HAS_DND else ""
        ttk.Label(bar, text=hint, foreground=INK).pack(side="right", padx=10)

    def _build_body(self):
        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=8)
        self._pw = pw

        # ---- 왼쪽: 파일 목록 + 썸네일 ----
        # 위(열린 파일)와 아래(페이지) 사이 경계를 끌어 크기를 조절한다
        left = tk.PanedWindow(pw, orient="vertical", sashwidth=9, sashrelief="raised", showhandle=False,
                              sashcursor="sb_v_double_arrow", bd=0, bg="#c9ccd3", opaqueresize=True)
        pw.add(left, weight=0)
        self._left = left
        top = ttk.Frame(left)
        left.add(top, minsize=80, height=210, stretch="never")
        hdr = ttk.Frame(top, height=HEAD_H)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)
        ttk.Label(hdr, text="열린 파일", style="Head.TLabel").pack(side="left")
        self.recent_btn = tk.Label(hdr, text="최근 ▾", bg=self._bg, fg=INK, font=("Malgun Gothic", 8, "bold"),
                                   cursor="hand2")
        self.recent_btn.pack(side="right", padx=(8, 2))
        self.recent_btn.bind("<Button-1>", self._recent_menu)
        ttk.Label(hdr, text="↕ 아래 회색 줄을 끌어 크기 조절", style="Sub.TLabel",
                  font=("Malgun Gothic", 8)).pack(side="right")
        flf = ttk.Frame(top)
        flf.pack(fill="both", expand=True)
        self.file_lb = tk.Listbox(flf, height=7, width=30, selectmode="extended", activestyle="none",
                                  exportselection=False)
        fsb = ttk.Scrollbar(flf, orient="vertical", command=self.file_lb.yview)
        self.file_lb.configure(yscrollcommand=fsb.set)
        self.file_lb.pack(side="left", fill="both", expand=True)
        fsb.pack(side="left", fill="y")
        self.file_lb.bind("<<ListboxSelect>>", self._on_file_select)
        fb = ttk.Frame(top)
        fb.pack(fill="x", pady=(3, 6))
        for t, c in [("▲", lambda: self.move_file(-1)), ("▼", lambda: self.move_file(1)),
                     ("닫기", self.close_selected_files), ("모두 닫기", self.close_all)]:
            ttk.Button(fb, text=t, command=c, width=(3 if len(t) == 1 else 8)).pack(side="left", padx=(0, 2))

        bottom = ttk.Frame(left)
        left.add(bottom, minsize=120, stretch="always")
        ph = ttk.Frame(bottom)
        ph.pack(fill="x")
        ttk.Label(ph, text="페이지", style="Head.TLabel").pack(side="left")
        self.sel_lbl = tk.Label(ph, text="", bg=BG, fg=ACCENT, font=("Malgun Gothic", 8))
        self.sel_lbl.pack(side="left", padx=(6, 0))
        tk.Label(bottom, text="클릭 · Ctrl/Shift로 여러 쪽 · Ctrl+A 전체", bg=BG, fg="#888",
                 font=("Malgun Gothic", 8)).pack(anchor="w")
        tf = ttk.Frame(bottom)
        tf.pack(fill="both", expand=True)
        self.thumb_cv = tk.Canvas(tf, width=THUMB_W + 40, bg="#eef0f4", highlightthickness=0)
        tsb = ttk.Scrollbar(tf, orient="vertical", command=self.thumb_cv.yview)
        self.thumb_cv.configure(yscrollcommand=tsb.set)
        self.thumb_cv.pack(side="left", fill="both", expand=True)
        tsb.pack(side="left", fill="y")
        self.thumb_cv.bind("<Button-1>", self._on_thumb_click)
        self.thumb_cv.bind("<MouseWheel>", lambda e: self.thumb_cv.yview_scroll(int(-e.delta / 120), "units"))
        self.thumb_cv.bind("<Button-4>", lambda e: self.thumb_cv.yview_scroll(-1, "units"))
        self.thumb_cv.bind("<Button-5>", lambda e: self.thumb_cv.yview_scroll(1, "units"))

        # ---- 가운데: 미리보기 ----
        mid = ttk.Frame(pw)
        pw.add(mid, weight=1)
        mh = ttk.Frame(mid, height=HEAD_H)  # 열린 파일 머리줄과 같은 높이 → 두 창의 윗선이 맞는다
        mh.pack(fill="x")
        mh.pack_propagate(False)
        self._prev_head = mh
        self.prev_title = ttk.Label(mh, text="미리보기", style="Head.TLabel")
        self.prev_title.pack(side="left")
        self.tool_hint = ttk.Label(mh, text="", style="Cap.TLabel", foreground=ACCENT, anchor="e")
        self.tool_hint.pack(side="right", fill="x", expand=True, padx=(12, 0))
        pf = ttk.Frame(mid)
        pf.pack(fill="both", expand=True)
        self._prev_body = pf
        self.prev_cv = tk.Canvas(pf, bg="#5b6270", highlightthickness=0)
        # 세로 막대 = 문서 전체: 끌면 쪽이 넘어가고, 확대했을 때는 쪽 안에서도 움직인다
        vsb = ttk.Scrollbar(pf, orient="vertical", command=self._doc_scroll)
        hsb = ttk.Scrollbar(pf, orient="horizontal", command=self.prev_cv.xview)
        self.prev_vsb = vsb
        self.prev_cv.configure(yscrollcommand=self._doc_scroll_set, xscrollcommand=hsb.set)
        self.prev_cv.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        pf.rowconfigure(0, weight=1)
        pf.columnconfigure(0, weight=1)
        self.prev_cv.bind("<Configure>", lambda e: self._schedule_preview())
        self.prev_cv.bind("<MouseWheel>", self._on_preview_wheel)
        self.prev_cv.bind("<Button-4>", lambda e: self.page_step(-1))
        self.prev_cv.bind("<Button-5>", lambda e: self.page_step(1))
        self.prev_cv.bind("<ButtonPress-1>", self._p_down)
        self.prev_cv.bind("<B1-Motion>", self._p_move)
        self.prev_cv.bind("<ButtonRelease-1>", self._p_up)
        self.prev_cv.bind("<Double-Button-1>", self._p_double)
        self.prev_cv.bind("<ButtonPress-2>", lambda e: self.prev_cv.scan_mark(e.x, e.y))
        self.prev_cv.bind("<B2-Motion>", lambda e: self.prev_cv.scan_dragto(e.x, e.y, gain=1))
        self.prev_cv.bind("<ButtonPress-3>", lambda e: self.prev_cv.scan_mark(e.x, e.y))
        self.prev_cv.bind("<B3-Motion>", lambda e: self.prev_cv.scan_dragto(e.x, e.y, gain=1))

        self.set_tool("select")

    def _act_btn(self, parent, text, cmd, icon=None):
        kw = {"image": self.icons.flat_icon(icon), "compound": "left"} if icon else {}
        b = ttk.Button(parent, text=text, style="Act.TButton", command=cmd, **kw)
        b.pack(fill="x", pady=2)
        self.action_buttons.append(b)
        return b

    def _init_settings(self):
        """변환 기능 설정 값 (단추를 길게 누르면 나오는 창에서 바꾼다)."""
        self.fmt_var = tk.StringVar(value="PNG")
        self.dpi_var = tk.StringVar(value="200")
        self.q_var = tk.StringVar(value="92")
        self.n_var = tk.StringVar(value="2")
        self.paper_var = tk.StringVar(value="원본 크기")
        self.orient_var = tk.StringVar(value="자동")
        self.margin_var = tk.StringVar(value="0")
        self.out_mode = tk.StringVar(value="same")
        self.out_dir = tk.StringVar(value="")
        self.sub_var = tk.BooleanVar(value=True)
        self._descs: dict[str, tk.StringVar] = {}
        for k in ("img_sel", "img_all", "extract", "split_each", "split_n", "merge", "capture", "img_pdf", "out"):
            self._descs[k] = tk.StringVar(value="")
        for v in (self.fmt_var, self.dpi_var, self.q_var, self.n_var, self.paper_var,
                  self.orient_var, self.margin_var, self.out_mode, self.out_dir, self.sub_var):
            v.trace_add("write", lambda *_: self._refresh_descs())
        self._refresh_descs()

    # 편집 줄 오른쪽에 놓는 변환 기능: (키, 아이콘, 이름, 할 일, 길게 누르면)
    def _convert_items(self):
        return [
            ("img_sel", "to_image", "쪽→이미지", lambda: self.do_images(False), self.pop_image_opts),
            ("img_all", "all_images", "전체→이미지", lambda: self.do_images(True), self.pop_image_opts),
            ("extract", "extract", "쪽 뽑기", self.do_extract, None),
            ("split_each", "split_each", "한 쪽씩", self.do_split_each, None),
            ("split_n", "split_n", "나누기", self.do_split_every, self.pop_split_n),
            ("merge", "merge", "합치기", self.do_merge, self.pop_paper),
            ("capture", "capture", "영역 캡처", self.start_capture, self.pop_image_opts),
            ("img_pdf", "img_to_pdf", "이미지→PDF", self.do_image_pdfs, self.pop_paper),
            ("out", "save_to", "저장 위치", lambda: self.pop_out(self._out_btn), self.pop_out),
        ]

    @staticmethod
    def _fake_inside(btn):
        class _E:  # 글씨 위에서 뗀 것도 단추 안에서 뗀 것으로
            x = y = 1
        return _E()

    def _refresh_descs(self):
        d = self._descs
        if not d:
            return
        hold = " · 길게 눌러 설정"
        fmt = self.fmt_var.get()
        q = f" · 품질 {self.q_var.get()}" if fmt == "JPG" else ""
        img = f"{fmt} · {self.dpi_var.get()} DPI{q}{hold}"
        d["img_sel"].set(f"고른 페이지 → 이미지 · {img}")
        d["img_all"].set(f"전체 페이지 → 이미지 · {img}")
        d["extract"].set("고른 페이지를 PDF 한 개로 뽑기")
        d["split_each"].set("고른 페이지를 쪽마다 따로 PDF로 저장")
        d["capture"].set(f"미리보기에서 끌어 고른 부분만 저장 · 이미지 {fmt} {self.dpi_var.get()} DPI{hold}")
        d["split_n"].set(f"전체를 {self.n_var.get()}쪽마다 PDF로 나누기{hold}")
        paper = self.paper_var.get()
        if paper == "원본 크기":
            ps = "용지: 원본 크기"
        else:
            ps = f"용지: {paper} · {self.orient_var.get()} · 여백 {self.margin_var.get()}mm"
        d["merge"].set(f"열린 파일을 열린 순서대로 PDF 하나로 합치기 · {ps}{hold}")
        d["img_pdf"].set(f"이미지 한 장 = PDF 한 개 · {ps}{hold}")
        if self.out_mode.get() == "custom" and self.out_dir.get():
            out = f"지정 폴더: {self.out_dir.get()}"
        else:
            out = "원본과 같은 폴더"
        if self.sub_var.get():
            out += " · 여러 파일은 하위 폴더에"
        d["out"].set(f"저장 위치: {out}")

    # ---------- 길게 누르면 나오는 설정 창 ----------
    def _popup(self, btn, title):
        old = getattr(self, "_settings_pop", None)
        if old is not None and old.winfo_exists():
            old.destroy()
        pop = tk.Toplevel(self)
        self._settings_pop = pop
        pop.wm_overrideredirect(True)
        pop.configure(bg="#c9ccd3")
        body = tk.Frame(pop, bg="white", padx=12, pady=10)
        body.pack(padx=1, pady=1)
        tk.Label(body, text=title, bg="white", fg=ACCENT, font=("Malgun Gothic", 9, "bold")).pack(anchor="w")

        def close(_e=None):
            if pop.winfo_exists():
                pop.grab_release()
                pop.destroy()
            self._settings_pop = None

        def place():
            tk.Label(body, text="창 밖을 누르면 닫힙니다", bg="white", fg="#999",
                     font=("Malgun Gothic", 7)).pack(anchor="e", pady=(8, 0))
            pop.update_idletasks()
            pw, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
            x = btn.winfo_rootx()  # 단추 바로 아래에
            x = max(self.winfo_rootx(), min(x, self.winfo_rootx() + self.winfo_width() - pw - 4))
            y = btn.winfo_rooty() + btn.winfo_height() + 4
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
        tk.Label(body, text=text, bg="white", fg="#555", font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 2))

    @staticmethod
    def _choices(body, var, values, width=6, cols=4):
        """눌러서 고르는 단추 묶음 (드롭다운 대신)."""
        f = tk.Frame(body, bg="white")
        f.pack(anchor="w")
        for i, v in enumerate(values):
            tk.Radiobutton(f, text=str(v), value=str(v), variable=var, indicatoron=False, width=width,
                           font=("Malgun Gothic", 8), bg="#f0f1f4", selectcolor="#ffd9bf", relief="flat",
                           offrelief="flat", bd=1, padx=2, pady=2, cursor="hand2"
                           ).grid(row=i // cols, column=i % cols, padx=1, pady=1, sticky="ew")
        return f

    def pop_image_opts(self, btn):
        pop, body, close, place = self._popup(btn, "이미지 저장 설정")
        self._sub(body, "형식")
        self._choices(body, self.fmt_var, ["PNG", "JPG", "TIFF", "BMP"])
        self._sub(body, "해상도 (DPI)  · 도면 출력용은 300 이상 권장")
        self._choices(body, self.dpi_var, [72, 150, 200, 300, 400, 600], width=5, cols=6)
        f = tk.Frame(body, bg="white")
        f.pack(anchor="w", pady=(3, 0))
        tk.Label(f, text="직접", bg="white", fg="#555", font=("Malgun Gothic", 8)).pack(side="left")
        ttk.Spinbox(f, from_=36, to=1200, increment=50, textvariable=self.dpi_var, width=6).pack(side="left", padx=4)
        self._sub(body, "JPG 품질 (50~100)")
        ttk.Spinbox(body, from_=50, to=100, textvariable=self.q_var, width=6).pack(anchor="w")
        place()

    def pop_split_n(self, btn):
        pop, body, close, place = self._popup(btn, "전체를 나누기")
        self._sub(body, "몇 쪽마다 나눌까요?")
        self._choices(body, self.n_var, [1, 2, 3, 4, 5, 10], width=4, cols=6)
        f = tk.Frame(body, bg="white")
        f.pack(anchor="w", pady=(3, 0))
        tk.Label(f, text="직접", bg="white", fg="#555", font=("Malgun Gothic", 8)).pack(side="left")
        ttk.Spinbox(f, from_=1, to=999, textvariable=self.n_var, width=6).pack(side="left", padx=4)
        tk.Label(f, text="쪽마다", bg="white", fg="#555", font=("Malgun Gothic", 8)).pack(side="left")
        place()

    def pop_paper(self, btn):
        pop, body, close, place = self._popup(btn, "용지 설정 (이미지를 PDF로 만들 때)")
        self._sub(body, "용지")
        self._choices(body, self.paper_var, list(cv.PAPER_SIZES_MM), width=7)
        self._sub(body, "방향")
        self._choices(body, self.orient_var, ["자동", "세로", "가로"], width=7)
        self._sub(body, "여백 (mm)")
        ttk.Spinbox(body, from_=0, to=50, textvariable=self.margin_var, width=6).pack(anchor="w")
        tk.Label(body, text="PDF 파일은 원래 크기 그대로 합칩니다.", bg="white", fg="#999",
                 font=("Malgun Gothic", 8)).pack(anchor="w", pady=(6, 0))
        place()

    def pop_out(self, btn):
        pop, body, close, place = self._popup(btn, "저장 위치")
        for text, val in (("원본과 같은 폴더", "same"), ("지정 폴더", "custom")):
            tk.Radiobutton(body, text=text, value=val, variable=self.out_mode, bg="white",
                           activebackground="white", highlightthickness=0, font=("Malgun Gothic", 9)).pack(anchor="w")
        f = tk.Frame(body, bg="white")
        f.pack(anchor="w", padx=(22, 0))
        lbl = tk.Label(f, textvariable=self.out_dir, bg="white", fg="#777", font=("Malgun Gothic", 8),
                       wraplength=220, justify="left")

        def pick():
            pop.grab_release()
            self.pick_out_dir()
            if pop.winfo_exists():
                pop.grab_set()
        ttk.Button(f, text="폴더 고르기…", command=pick).pack(anchor="w")
        lbl.pack(anchor="w")
        tk.Checkbutton(body, text="여러 파일이 나올 때 하위 폴더 만들기", variable=self.sub_var, bg="white",
                       activebackground="white", highlightthickness=0, font=("Malgun Gothic", 9)).pack(anchor="w", pady=(8, 0))
        place()

    def _build_statusbar(self):
        self.status_box, self.status = appframe.make_status(self)
        self.bar = ttk.Progressbar(self.status_box, mode="determinate", length=260)
        self.bar.pack(side="right", padx=(0, 10), before=self.status)

    def _bind_keys(self):
        self.bind("<Control-o>", lambda e: self.open_files())
        self.bind("<Control-a>", lambda e: self._ctrl_a(e))
        self.bind("<Prior>", lambda e: self.page_step(-1))
        self.bind("<Next>", lambda e: self.page_step(1))
        self.bind("<Control-f>", lambda e: (self.find_ent.focus_set(), self.find_ent.select_range(0, "end")))
        self.bind("<F3>", lambda e: self.find_step(-1 if e.state & 0x0001 else 1))
        for key, step in (("<Left>", -1), ("<Up>", -1), ("<Right>", 1), ("<Down>", 1)):
            self.bind(key, lambda e, s=step: self._key_nav(e, s))
        self.bind("<Delete>", self.delete_selected)
        self.bind("<Control-z>", self.undo)
        self.bind("<Control-y>", self.redo)
        self.bind("<Escape>", self._on_escape)
        self.bind("<F10>", lambda e: (self.toggle_focus(), "break")[1])
        self.bind("<F9>", lambda e: (self.toggle_two_up(), "break")[1])  # 한 쪽 ↔ 두 쪽 (전체 화면에서도)
        self.bind("<F8>", lambda e: (self.doc_step(1), "break")[1])  # 다음 파일 (끝에서 맨 앞으로)
        self.bind("<F7>", lambda e: (self.doc_step(-1), "break")[1])  # 이전 파일 (맨 앞에서 끝으로)
        self.bind("<Control-p>", lambda e: self.print_doc())
        self.bind("<Control-s>", lambda e: self.save_edits())
        self.bind("<Home>", lambda e: self._key_nav(e, -10 ** 6))
        self.bind("<End>", lambda e: self._key_nav(e, 10 ** 6))

    @staticmethod
    def _typing(widget) -> bool:
        return widget is not None and isinstance(widget, (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox, tk.Listbox))

    def _ctrl_a(self, event):
        if self._typing(event.widget):
            return None
        self.select_all()
        return "break"

    def _key_nav(self, event, step):
        if self._typing(event.widget):
            return
        shift = bool(event.state & 0x0001)
        self.goto(self.cur_page + step, extend=shift)

    # ================= 파일 열기/닫기 =================
    def open_files(self):
        exts = " ".join(f"*{e}" for e in sorted(cv.IMAGE_EXTS))
        paths = filedialog.askopenfilenames(
            title="PDF 또는 이미지 열기",
            filetypes=[("PDF·이미지", f"*.pdf {exts}"), ("PDF", "*.pdf"), ("이미지", exts), ("모든 파일", "*.*")])
        if paths:
            self.add_paths(paths)

    def open_folder(self):
        d = filedialog.askdirectory(title="폴더 안의 PDF·이미지 모두 열기")
        if d:
            n = self.add_paths(sorted(str(x) for x in Path(d).iterdir() if x.is_file()), recent=[d])
            if n == 0:
                messagebox.showinfo(APP_NAME, "이 폴더에는 새로 열 PDF나 이미지 파일이 없습니다.")

    def _on_drop(self, event):
        paths = []
        for p in self.tk.splitlist(event.data):
            if os.path.isdir(p):
                paths.extend(sorted(str(x) for x in Path(p).iterdir() if x.is_file()))
            else:
                paths.append(p)
        dirs = [p for p in self.tk.splitlist(event.data) if os.path.isdir(p)]
        if self.add_paths(paths, recent=dirs or None) == 0:
            messagebox.showinfo(APP_NAME, "PDF나 이미지 파일이 아니거나 이미 열려 있습니다.")
        return event.action

    def add_paths(self, paths, recent=None) -> int:
        """recent: 최근 목록에 파일 대신 적을 것 (폴더를 통째로 열었을 때는 그 폴더)."""
        opened = 0
        names = []
        first_new = None
        existing = {str(d.path) for d in self.docs}
        for p in paths:
            p = os.path.normpath(p)
            if p in existing or not (cv.is_pdf(p) or cv.is_image(p)):
                continue
            try:
                doc = self._open_doc(p)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror(APP_NAME, f"{os.path.basename(p)} 파일을 열 수 없습니다.\n\n{e}")
                continue
            if doc is None:
                continue
            self.docs.append(doc)
            existing.add(p)
            names.append(p)
            opened += 1
            if first_new is None:
                first_new = doc
        if first_new is not None:
            self._recent_add(recent or names)
            self.show_doc(first_new)
        else:
            self._refresh_file_list()
        return opened

    # ---- 최근에 연 파일·폴더 ----
    @staticmethod
    def _recent_file() -> Path:
        return E.data_dir().parent / "최근목록.json"

    def _recent_list(self) -> list[str]:
        try:
            v = json.loads(self._recent_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [x for x in v if isinstance(x, str) and x][:RECENT_MAX] if isinstance(v, list) else []

    def _recent_save(self, items: list[str]):
        try:
            self._recent_file().write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass  # 목록을 못 적어도 파일은 그대로 열린다

    def _recent_add(self, paths):
        """방금 연 것을 맨 앞에 적는다."""
        out, seen = [], set()
        for x in [os.path.normpath(p) for p in paths] + self._recent_list():
            if os.path.normcase(x) not in seen:
                seen.add(os.path.normcase(x))
                out.append(x)
        self._recent_save(out[:RECENT_MAX])

    def _recent_open(self, p: str):
        if os.path.isdir(p):
            files, recent = sorted(str(x) for x in Path(p).iterdir() if x.is_file()), [p]
        elif os.path.isfile(p):
            files, recent = [p], None
        else:
            messagebox.showinfo(APP_NAME, f"찾을 수 없습니다. 옮겼거나 이름이 바뀌었을 수 있습니다.\n\n{p}")
            return
        if self.add_paths(files, recent=recent) == 0:
            same = {os.path.normcase(f) for f in files}
            doc = next((d for d in self.docs if os.path.normcase(str(d.path)) in same), None)
            if doc is not None:  # 이미 열려 있으면 그 파일을 보여 준다
                self.show_doc(doc)
            elif recent:
                messagebox.showinfo(APP_NAME, "이 폴더에는 열 수 있는 PDF나 이미지 파일이 없습니다.")

    def _recent_menu(self, _e=None):
        m, items = tk.Menu(self, tearoff=0, font=("Malgun Gothic", 9)), self._recent_list()
        for p in items:
            folder = os.path.basename(os.path.dirname(p)) or os.path.dirname(p)
            name = os.path.basename(p) or p
            label = f"{name}   ({folder})" if os.path.splitext(p)[1].lower() in {".pdf", *cv.IMAGE_EXTS} else f"[폴더] {name}"
            m.add_command(label=label, command=lambda p=p: self._recent_open(p))
        if items:
            m.add_separator()
            m.add_command(label="최근 목록 모두 지우기", command=lambda: self._recent_save([]))
        else:
            m.add_command(label="(파일을 열면 여기에 쌓입니다)", state="disabled")
        b = self.recent_btn
        try:
            m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            m.grab_release()

    def _open_doc(self, p):
        try:
            return Doc(p)
        except Exception as e:  # noqa: BLE001
            if cv.is_pdf(p) and "password" in str(e).lower():
                while True:
                    pwd = simpledialog.askstring(APP_NAME, f"{os.path.basename(p)}\n암호를 입력하세요.",
                                                 show="*", parent=self)
                    if pwd is None:
                        return None
                    try:
                        return Doc(p, pwd)
                    except Exception:
                        messagebox.showwarning(APP_NAME, "암호가 맞지 않습니다.")
            raise

    def _refresh_file_list(self, select: list[int] | None = None):
        self.file_lb.delete(0, "end")
        for i, d in enumerate(self.docs, 1):
            mark = " ✎" if d.has_edits() else ""
            self.file_lb.insert("end", f"{i}. [{d.kind}] {d.path.name}  ({d.count}쪽){mark}")
        if select is None and self.cur in self.docs:
            select = [self.docs.index(self.cur)]
        for i in select or []:
            self.file_lb.selection_set(i)
            self.file_lb.see(i)

    def _doc_spread(self):
        """(지금 칸 번호, 칸 수): 두 쪽 보기면 두 쪽이 한 칸."""
        n = self.cur.count
        if self.two_up and n > 1:
            return self.cur_page // 2, (n + 1) // 2
        return self.cur_page, n

    def _doc_scroll_set(self, lo, hi):
        """미리보기 세로 위치를 문서 전체 기준 막대 위치로 바꿔 보여 준다."""
        lo, hi = float(lo), float(hi)
        if not self.cur or self.cur.count < 1:
            self.prev_vsb.set(lo, hi)
            return
        p, n = self._doc_spread()
        self.prev_vsb.set((p + lo) / n, (p + hi) / n)

    def _doc_scroll(self, *args):
        """세로 막대를 끌거나 누를 때: 문서 전체 안의 자리로 옮긴다."""
        c = self.prev_cv
        if not self.cur:
            return c.yview(*args)
        p, n = self._doc_spread()
        lo, hi = c.yview()
        vis = max(1e-6, hi - lo)
        if args[0] == "moveto":
            t = max(0.0, min(1.0, float(args[1]))) * n
            q = min(n - 1, int(t))
            y0 = max(0.0, min(t - q, 1 - vis)) if vis < 0.999 else 0.0
            if q != p:
                self._restore_prev = (c.xview()[0], y0)
                self.goto(q * 2 if self.two_up and self.cur.count > 1 else q)
            else:
                c.yview_moveto(y0)
        elif args[0] == "scroll":
            k, what = int(args[1]), args[2]
            if what == "units" and vis < 0.999:
                if (k < 0 and lo <= 0.0001 and p > 0) or (k > 0 and hi >= 0.9999 and p < n - 1):
                    self._restore_prev = (c.xview()[0], 1 - vis if k < 0 else 0.0)
                    self.page_step(-1 if k < 0 else 1)
                else:
                    c.yview_scroll(k, "units")
            else:
                self.page_step(-1 if k < 0 else 1)

    def doc_step(self, step: int):
        """열린 파일 중 다음(1)·이전(-1) 파일을 보여 준다. 끝에 닿으면 반대쪽 끝으로 돈다."""
        if len(self.docs) < 2:
            return
        i = self.docs.index(self.cur) if self.cur in self.docs else -step
        self.file_lb.selection_clear(0, "end")
        self.show_doc(self.docs[(i + step) % len(self.docs)])
        self._update_info()

    def _on_file_select(self, _e=None):
        sel = self.file_lb.curselection()
        if len(sel) == 1 and self.docs[sel[0]] is not self.cur:
            self.show_doc(self.docs[sel[0]], refresh_list=False)
        self._update_info()

    def move_file(self, step):
        sel = list(self.file_lb.curselection())
        if not sel:
            return
        order = sel if step < 0 else list(reversed(sel))
        for i in order:
            j = i + step
            if 0 <= j < len(self.docs):
                self.docs[i], self.docs[j] = self.docs[j], self.docs[i]
        new_sel = [min(max(i + step, 0), len(self.docs) - 1) for i in sel]
        self._refresh_file_list(new_sel)

    def close_selected_files(self):
        sel = list(self.file_lb.curselection())
        if not sel and self.cur in self.docs:
            sel = [self.docs.index(self.cur)]
        for i in sorted(sel, reverse=True):
            self.docs.pop(i).close()
        self.show_doc(self.docs[0] if self.docs else None)

    def close_all(self):
        for d in self.docs:
            d.close()
        self.docs.clear()
        self.show_doc(None)

    # ================= 미리보기 =================
    def show_doc(self, doc: Doc | None, refresh_list=True):
        old = self.cur
        if old is not None and old is not doc:  # 보던 쪽·확대·스크롤을 파일마다 기억한다
            old.view = {"page": self.cur_page, "selected": set(self.selected), "anchor": self.anchor,
                        "zoom": self.zoom, "prev": (self.prev_cv.xview()[0], self.prev_cv.yview()[0]),
                        "thumb": self.thumb_cv.yview()[0]}
        self.sel_annot = None
        self._base_cache = {}
        self.cur = doc
        v = getattr(doc, "view", None) if (doc is not None and doc is not old) else None
        if v and v["page"] < doc.count:
            self.cur_page = v["page"]
            self.selected = {p for p in v["selected"] if p < doc.count} or {v["page"]}
            self.anchor = min(v["anchor"], doc.count - 1)
            self.set_zoom(v["zoom"], redraw=False)
            self._restore_prev = v["prev"]
        else:
            self.cur_page = 0
            self.selected = {0} if doc else set()
            self.anchor = 0
            self.set_zoom(1.0, redraw=False)
            self._restore_prev = None
        if refresh_list:
            self._refresh_file_list()
        self._build_thumbs()
        if v:
            self.thumb_cv.yview_moveto(v["thumb"])
        self._schedule_preview()
        self._update_info()

    def _build_thumbs(self):
        cvs = self.thumb_cv
        cvs.delete("all")
        self.thumb_imgs.clear()
        self.thumb_items.clear()
        self._thumb_layout = []
        self._thumb_queue = []
        if self.thumb_job:
            self.after_cancel(self.thumb_job)
            self.thumb_job = None
        doc = self.cur
        if not doc:
            cvs.create_text(80, 60, text="파일을 열면\n페이지가\n여기에 보입니다", fill="#777",
                            justify="center", font=("Malgun Gothic", 10))
            cvs.configure(scrollregion=(0, 0, 0, 0))
            return
        y, x = 10, 20
        for i in range(doc.count):
            w, h = doc.page_size(i)
            th = min(int(THUMB_W * h / w) if w else THUMB_W, THUMB_W * 2)
            rect = cvs.create_rectangle(x - 5, y - 5, x + THUMB_W + 5, y + th + 5, outline="", width=3)
            ph = cvs.create_rectangle(x, y, x + THUMB_W, y + th, fill="white", outline="#bbb")
            cvs.create_text(x + THUMB_W / 2, y + th + 14, text=str(i + 1), fill="#333")
            self.thumb_items[i] = (rect, ph)
            self._thumb_layout.append((y, y + th + 26, x, th))
            y += th + 34
        cvs.configure(scrollregion=(0, 0, THUMB_W + 40, y))
        cvs.yview_moveto(0)
        self._paint_selection()
        self._thumb_queue = list(range(doc.count))
        self._thumb_doc = doc
        self.thumb_job = self.after(10, self._render_next_thumb)

    def _render_next_thumb(self):
        self.thumb_job = None
        doc = self._thumb_doc
        if doc is not self.cur or not self._thumb_queue:
            return
        if self.busy:  # 변환 중에는 잠시 멈춤
            self.thumb_job = self.after(300, self._render_next_thumb)
            return
        # 화면에 보이는 페이지부터 먼저 그린다
        top, bottom = self.thumb_cv.canvasy(0), self.thumb_cv.canvasy(self.thumb_cv.winfo_height())
        pick = next((i for i in self._thumb_queue
                     if self._thumb_layout[i][1] >= top and self._thumb_layout[i][0] <= bottom),
                    self._thumb_queue[0])
        self._thumb_queue.remove(pick)
        try:
            y0, _, x, th = self._thumb_layout[pick]
            ph = ImageTk.PhotoImage(doc.render(pick, THUMB_W, th))
            self.thumb_imgs[pick] = ph
            self.thumb_cv.create_image(x, y0, image=ph, anchor="nw", tags=(f"img{pick}",))
        except Exception:
            pass
        self.thumb_job = self.after(5, self._render_next_thumb)

    def _paint_selection(self):
        for i, (rect, _ph) in self.thumb_items.items():
            if i == self.cur_page:
                color = "#e8590c"
            elif i in self.selected:
                color = ACCENT
            else:
                color = ""
            self.thumb_cv.itemconfigure(rect, outline=color, fill=("#cfe0f7" if i in self.selected else ""))

    def _on_thumb_click(self, event):
        if not self.cur:
            return
        y = self.thumb_cv.canvasy(event.y)
        idx = next((i for i, (a, b, _x, _t) in enumerate(self._thumb_layout) if a - 6 <= y <= b), None)
        if idx is None:
            return
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        if shift:
            a, b = sorted((self.anchor, idx))
            if not ctrl:
                self.selected = set()
            self.selected |= set(range(a, b + 1))
        elif ctrl:
            self.selected ^= {idx}
            self.anchor = idx
        else:
            self.selected = {idx}
            self.anchor = idx
        self.cur_page = idx
        self._paint_selection()
        self._schedule_preview()
        self._update_info()

    def goto(self, idx, extend=False):
        if not self.cur:
            return
        self.sel_annot = None
        idx = max(0, min(self.cur.count - 1, idx))
        self.cur_page = idx
        if extend:
            a, b = sorted((self.anchor, idx))
            self.selected = set(range(a, b + 1))
        else:
            self.selected = {idx}
            self.anchor = idx
        self._paint_selection()
        a, b, _x, _t = self._thumb_layout[idx]
        total = self._thumb_layout[-1][1] + 10
        top, bottom = self.thumb_cv.canvasy(0), self.thumb_cv.canvasy(self.thumb_cv.winfo_height())
        if a < top or b > bottom:
            self.thumb_cv.yview_moveto(max(0.0, (a - 20) / total))
        self._schedule_preview()
        self._update_info()

    def _on_page_entry(self, _e):
        try:
            self.goto(int(self.page_var.get()) - 1)
        except ValueError:
            pass

    def set_zoom(self, z, redraw=True):
        self.zoom = max(0.25, min(8.0, z))
        if redraw:
            self._schedule_preview()

    def _on_preview_wheel(self, e):
        if e.state & 0x0004:  # Ctrl+휠 = 확대/축소
            self.set_zoom(self.zoom * (1.15 if e.delta > 0 else 1 / 1.15))
        elif self.zoom > 1.0:
            self.prev_cv.yview_scroll(int(-e.delta / 120) * 3, "units")
        else:
            self.page_step(-1 if e.delta > 0 else 1)

    def _schedule_preview(self):
        if self._preview_job:
            self.after_cancel(self._preview_job)
        self._preview_job = self.after(60, self._render_preview)

    def _render_preview(self):
        self._preview_job = None
        c = self.prev_cv
        c.delete("all")
        W, H = max(c.winfo_width(), 50), max(c.winfo_height(), 50)
        doc = self.cur
        if not doc:
            c.create_text(W / 2, H / 2, fill="#e6e9ef", justify="center", font=("Malgun Gothic", 14),
                          text="PDF나 이미지 파일을 여기에 끌어다 놓거나\n맨 위의 [파일]을 누르세요\n\n"
                               "왼쪽에서 페이지를 고르고, 위쪽 두 번째 줄 단추로 편집·변환합니다")
            c.configure(scrollregion=(0, 0, W, H))
            self.prev_title.configure(text="미리보기")
            return
        if self.busy:
            c.create_text(W / 2, H / 2, fill="#e6e9ef", text="작업 중입니다… 끝나면 미리보기가 다시 나옵니다")
            return
        pad, gap = 16, 14
        pages = self.visible_pages()
        sizes = [doc.page_size(p) for p in pages]
        tw = sum(sw for sw, _ in sizes)
        th = max(sh for _, sh in sizes)
        avail_w = W - 2 * pad - gap * (len(pages) - 1)
        scale = min(avail_w * self.zoom / tw, (H - 2 * pad) * self.zoom / th)
        imgs = []
        try:
            for p in pages:
                key = (id(doc), p, round(scale, 4))
                if key not in self._base_cache:
                    if len(self._base_cache) > 6:
                        self._base_cache.clear()
                    self._base_cache[key] = doc.render_base(p, scale)
                img = self._base_cache[key]
                if doc.annots.get(p):
                    img = E.draw_overlay(img, doc.annots[p], scale)
                imgs.append(img)
        except Exception as e:  # noqa: BLE001
            c.create_text(W / 2, H / 2, fill="white", text=f"미리보기를 만들 수 없습니다\n{e}")
            return
        self.preview_imgs = [ImageTk.PhotoImage(im) for im in imgs]
        totw = sum(im.width for im in imgs) + gap * (len(imgs) - 1)
        toth = max(im.height for im in imgs)
        cw, ch = max(W, totw + 2 * pad), max(H, toth + 2 * pad)
        x = (cw - totw) / 2
        self._scale = scale
        self._layout = []
        for p, im, ph in zip(pages, imgs, self.preview_imgs):
            y = (ch - im.height) / 2
            c.create_rectangle(x + 4, y + 4, x + im.width + 4, y + im.height + 4, fill="#3b404a", outline="")
            c.create_image(x, y, image=ph, anchor="nw")
            if len(pages) > 1 and p == self.cur_page:  # 두 쪽 보기: 편집하는 쪽 표시
                c.create_rectangle(x - 3, y - 3, x + im.width + 3, y + im.height + 3, outline="#ff8a3d", width=2)
            self._layout.append((p, x, y, im.width, im.height))
            if p == self.cur_page:
                self._origin = (x, y)
            x += im.width + gap
        c.configure(scrollregion=(0, 0, cw, ch))
        rp = getattr(self, "_restore_prev", None)
        if rp:  # 다른 파일을 보고 돌아왔을 때 보던 자리로
            self._restore_prev = None
            c.xview_moveto(rp[0])
            c.yview_moveto(rp[1])
        self._draw_find()
        w, h = doc.page_size(self.cur_page)
        self._draw_selection()
        size = f"{w / 72 * 25.4:.0f}×{h / 72 * 25.4:.0f} mm"
        edited = " · ✎편집 중" if doc.has_edits() else ""
        shown = "·".join(str(p + 1) for p, *_ in self._layout) if len(self._layout) > 1 else str(self.cur_page + 1)
        self.prev_title.configure(text=f"미리보기 · {doc.path.name} · {shown}쪽 · {size}"
                                       f"{'' if abs(self.zoom - 1) < 1e-6 else f' · {int(self.zoom * 100)}%'}{edited}")

    # ---------- 한 쪽 / 두 쪽 보기 ----------
    def visible_pages(self) -> list[int]:
        doc = self.cur
        if not doc:
            return []
        if not self.two_up or doc.count < 2:
            return [self.cur_page]
        s = self.cur_page - self.cur_page % 2
        return [p for p in (s, s + 1) if p < doc.count]

    def _on_escape(self, e=None):
        if getattr(self, "focus_mode", False):
            self.toggle_focus()
        else:
            self.set_tool("select")

    def toggle_focus(self):
        """전체 화면(F10): 단추 줄·왼쪽 창·아래 정보 줄을 숨기고 문서만 크게. F10 또는 Esc로 돌아온다."""
        self.focus_mode = not getattr(self, "focus_mode", False)
        if self.focus_mode:
            try:
                self._focus_sash = self._pw.sashpos(0)
            except Exception:  # noqa: BLE001
                self._focus_sash = None
            self._focus_state = self.state()
            for w in (self._top_bar, self._edit_outer, self.status_box, self._prev_head):
                w.pack_forget()
            self._pw.forget(self._left)
            self._pw.pack_configure(padx=0)
            if self._focus_state == "normal":
                try:
                    self.state("zoomed")
                except tk.TclError:
                    pass
            self._focus_zoom = self.zoom
            self.set_zoom(1.0)
            self.after(400, self._focus_tip)
        else:
            self._prev_head.pack(fill="x", before=self._prev_body)
            self._pw.insert(0, self._left, weight=0)
            self._pw.pack_configure(padx=8)
            self.status_box.pack(fill="x", side="bottom", before=self._pw)
            self._top_bar.pack(fill="x", before=self._pw)
            self._edit_outer.pack(fill="x", before=self._pw)
            if getattr(self, "_focus_state", "zoomed") == "normal":
                self.state("normal")
            if getattr(self, "_focus_sash", None):
                self.after(50, lambda: self._pw.sashpos(0, self._focus_sash))
            self.prev_cv.delete("focustip")
            self.set_zoom(getattr(self, "_focus_zoom", 1.0))

    def _focus_tip(self):
        """전체 화면에 들어가면 돌아오는 방법을 잠깐 보여 준다."""
        c = self.prev_cv
        c.delete("focustip")
        if not getattr(self, "focus_mode", False):
            return
        x, y = c.canvasx(c.winfo_width() / 2), c.canvasy(18)
        t = c.create_text(x, y + 12, text="F7·F8: 이전·다음 파일   ·   F9: 한 쪽 ↔ 두 쪽   ·   F10 또는 Esc: 단추 다시 보기", fill="white",
                          font=("Malgun Gothic", 11, "bold"), tags="focustip")
        x0, y0, x1, y1 = c.bbox(t)
        c.tag_lower(c.create_rectangle(x0 - 14, y0 - 7, x1 + 14, y1 + 7, fill="#2b2f36", outline="", tags="focustip"), t)
        self.after(2500, lambda: c.delete("focustip"))

    def toggle_two_up(self):
        self.two_up = not self.two_up
        name, label = ("two_page", "두 쪽") if self.two_up else ("one_page", "한 쪽")
        self.view_btn._ib_name = name
        self.view_btn._set()
        self.view_lbl.configure(text=label)
        self._schedule_preview()

    def page_step(self, step):
        """이전·다음: 두 쪽 보기에서는 두 쪽씩 넘긴다."""
        if not self.cur:
            return
        if self.two_up and self.cur.count > 1:
            s = self.cur_page - self.cur_page % 2
            self.goto(max(0, s + 2 * step))
        else:
            self.goto(self.cur_page + step)

    def _pick_page_at(self, e):
        """두 쪽 보기에서 누른 쪽을 편집할 쪽으로 (다시 그리지 않고 좌표만 바꾼다)."""
        if len(self._layout) < 2:
            return
        cx, cy = self.prev_cv.canvasx(e.x), self.prev_cv.canvasy(e.y)
        for p, x, y, w, h in self._layout:
            if x - 7 <= cx <= x + w + 7 and p != self.cur_page:
                self.cur_page = p
                self._origin = (x, y)
                self.selected = {p}
                self.anchor = p
                self.sel_annot = None
                self._paint_selection()
                self._update_info()
                self._schedule_preview()
                return

    # ---------- 글자 검색 ----------
    def _find_build(self, q):
        """문서 모든 쪽에서 q 를 찾는다 (띄어쓰기·대소문자 무시). [(쪽, [상자...])]"""
        doc = self.cur
        key = q.replace(" ", "").lower()
        hits = []
        if not key or not doc or not doc.is_pdf:
            return hits, False
        any_text = False
        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            for p in range(doc.count):
                chars = [c for c in doc.chars(p) if str(c[0]).strip()]
                if chars:
                    any_text = True
                text = "".join(str(c[0]) for c in chars).lower()
                start = text.find(key)
                while start >= 0:
                    boxes = [c[1:] for c in chars[start:start + len(key)]]
                    hits.append((p, _merge_line_boxes(boxes)))
                    start = text.find(key, start + max(1, len(key)))
        finally:
            self.configure(cursor="")
        return hits, any_text

    def find_step(self, step=1):
        doc = self.cur
        q = self.find_var.get().strip()
        if not doc or not q:
            self.find_clear()
            return
        f = self._find
        if f["q"] != q or f["doc"] is not doc:
            if not doc.is_pdf:
                self.find_lbl.configure(text="이미지 파일은 검색 안 됨")
                return
            hits, any_text = self._find_build(q)
            f.update(q=q, hits=hits, doc=doc, i=-1)
            if not any_text:
                self.find_lbl.configure(text="글자 없는 PDF(스캔본)")
                self.tool_hint.configure(text="이 PDF에는 글자 정보가 없습니다 (스캔한 그림). 검색할 수 없습니다.")
                return
            # 지금 보는 쪽부터 찾는다
            f["i"] = next((k - 1 for k, (p, _b) in enumerate(hits) if p >= self.cur_page), len(hits) - 1) \
                if step > 0 else next((k + 1 for k in range(len(hits) - 1, -1, -1) if hits[k][0] <= self.cur_page), 0)
        if not f["hits"]:
            self.find_lbl.configure(text="찾는 글자 없음")
            self._schedule_preview()
            return
        f["i"] = (f["i"] + step) % len(f["hits"])
        p = f["hits"][f["i"]][0]
        self.find_lbl.configure(text=f"{f['i'] + 1}/{len(f['hits'])}")
        if p not in self.visible_pages() or p != self.cur_page:
            self.goto(p)
        else:
            self._schedule_preview()

    def find_clear(self):
        self._find.update(q="", hits=[], i=-1, doc=None)
        self.find_lbl.configure(text="")
        self._schedule_preview()

    def _draw_find(self):
        f = self._find
        if not f["hits"] or f["doc"] is not self.cur:
            return
        c = self.prev_cv
        sc = self._scale
        for k, (p, boxes) in enumerate(f["hits"]):
            lay = next((l for l in self._layout if l[0] == p), None)
            if not lay:
                continue
            _p, ox, oy, _w, _h = lay
            cur = k == f["i"]
            for x0, y0, x1, y1 in boxes:
                c.create_rectangle(ox + x0 * sc - 2, oy + y0 * sc - 2, ox + x1 * sc + 2, oy + y1 * sc + 2,
                                   outline="#ff6a1f" if cur else "#f5a623", width=3 if cur else 2,
                                   fill="#ff6a1f" if cur else "", stipple="gray25" if cur else "", tags="find")
        if 0 <= f["i"] < len(f["hits"]) and self.zoom > 1.0:  # 확대 중이면 찾은 곳이 보이게
            p, boxes = f["hits"][f["i"]]
            lay = next((l for l in self._layout if l[0] == p), None)
            if lay:
                x0, y0 = lay[1] + boxes[0][0] * sc, lay[2] + boxes[0][1] * sc
                sr = [float(v) for v in str(c.cget("scrollregion")).split()]
                if len(sr) == 4 and sr[2] > 0:
                    c.xview_moveto(max(0, (x0 - c.winfo_width() / 2) / sr[2]))
                    c.yview_moveto(max(0, (y0 - c.winfo_height() / 2) / sr[3]))

    # ================= 편집 =================
    def _build_edit_bar(self, parent):
        # 창 폭에 따라 단추가 다음 줄로 넘어가도록 배치한다
        outer = tk.Frame(parent, bg=BG, padx=8)
        outer.pack(fill="x")
        self._edit_outer = outer
        bar = ttk.Frame(outer, padding=(0, 2, 0, 4))
        bar.pack(fill="x")
        style = ttk.Style(self)
        style.configure("Tool.TButton", font=("Segoe UI Symbol", 13), padding=(2, 0))
        style.configure("ToolOn.TButton", font=("Segoe UI Symbol", 13, "bold"), padding=(2, 0),
                        foreground=ACCENT)
        style.configure("Cap.TLabel", font=("Malgun Gothic", 8), foreground="#555")
        cells: list[tuple[tk.Frame, bool]] = []
        bar.configure(style="TFrame")

        def cell(key, name, label, tip, cmd, gap=False, color="gray"):
            st = TOOL_SETTINGS.get(key)
            sw = self.tool_colors.get(key) if st else None
            f, b = self._icon_cell(bar, name, label, cmd, color, kind="small",
                                   long_press=(lambda btn, k=key: self.open_tool_settings(k, btn)) if st else None,
                                   swatch=sw)
            ht = self.HINTS.get(key) if key else tip
            b.bind("<Enter>", lambda e, t=ht: self._hover_hint(t), add="+")
            b.bind("<Leave>", lambda e: self._hover_hint(None), add="+")
            if key:
                self.tool_btns[key] = b
            cells.append((f, gap))
            return b

        for key, icon, label, tip in EDIT_TOOLS:
            if key == "stamp":  # 펜 다음: 쪽 돌리기. 서명·도장은 줄 맨 끝에 따로 (강조)
                f, rb = self._icon_cell(bar, "rotate", "회전", self.rotate_click, "gray", kind="small",
                                        long_press=lambda btn: self.pop_rotate(btn))
                cells.append((f, False))
                self.rotate_btn = rb
                continue
            cell(key, key, label, tip, lambda k=key: self.set_tool(k))
        # 서명·도장과 인쇄 사이: 편집한 PDF 저장
        b = cell(None, "save", "저장", "편집한 PDF를 새 파일로 저장 (Ctrl+S)", self.save_edits, gap="space", color="orange")
        self.action_buttons.append(b)
        self.edit_save_btn = b
        b = cell(None, "print", "인쇄", "인쇄 (편집한 내용 포함 여부를 고를 수 있습니다)", self.print_doc, color="orange")
        self.action_buttons.append(b)
        # 예전 오른쪽 창의 변환 기능 (같은 줄 오른쪽에 이어서)
        first = True
        for key, icon, label, cmd, long in self._convert_items():
            f, b = self._icon_cell(bar, icon, label, cmd, "orange", kind="small",
                                   long_press=long, long_runs=False)
            b.bind("<Enter>", lambda e, k=key: self._hover_hint(self._descs[k].get()), add="+")
            b.bind("<Leave>", lambda e: self._hover_hint(None), add="+")
            # 묶음 나누는 세로줄: 이미지 묶음 앞, 쪽 뽑기 앞 (사용자가 그은 자리)
            cells.append((f, True if first or key == "extract" else False))
            first = False
            if key == "out":
                self._out_btn = b
            else:
                self.action_buttons.append(b)
        # 서명·도장: B급stamp와 이어지는 중요한 단추 → 맨 끝에 따로, 인주색 바탕·큰 그림
        sf = tk.Frame(bar, bg=STAMP_BG, padx=7, pady=0)  # 그림·글씨 줄은 옆 단추와 같은 높이
        sb = IconButton(sf, self.icons, "stamp", lambda: self.set_tool("stamp"), color="gray", bg=STAMP_BG,
                        kind="small", long_ms=LONG_PRESS_MS)
        sb.pack()
        sb.set_tint(STAMP_INK, zoom=EDIT_ZOOM)
        sl = tk.Label(sf, text="서명·도장", bg=STAMP_BG, fg=STAMP_INK, font=("Malgun Gothic", 8, "bold"))
        sl.pack()
        sl.bind("<ButtonPress-1>", sb._press)
        sl.bind("<ButtonRelease-1>", lambda e, b=sb: b._release(self._fake_inside(b)))
        for w in (sb, sl):
            w.bind("<Enter>", lambda e: self._hover_hint(self.HINTS.get("stamp")), add="+")
            w.bind("<Leave>", lambda e: self._hover_hint(None), add="+")
        self.tool_btns["stamp"] = sb
        cells.append((sf, True))

        # gap: True = 세로줄로 묶음을 나눈다, "space" = 줄 없이 띄우기만
        seps = [ttk.Separator(bar, orient="vertical") if g is True else None for _f, g in cells]

        def reflow(_e=None):
            width = max(bar.winfo_width(), 200)
            x = y = 0
            f0 = cells[0][0]
            f0.update_idletasks()
            row_h = max(f.winfo_reqheight() for f, _ in cells) + 4
            for (f, gap), sep in zip(cells, seps):
                w = f.winfo_reqwidth() + (GAP if gap else 0)
                if x + w > width and x > 0:
                    x, y = 0, y + row_h
                    gap = False
                f.place(x=x + (GAP if gap else 0), y=y)
                if sep is not None:
                    if gap:
                        sep.place(x=x + GAP // 2, y=y + 6, height=row_h - 14)
                    else:
                        sep.place_forget()
                x += w
            bar.configure(height=y + row_h)
        bar.bind("<Configure>", reflow)
        self.after(50, reflow)

        self.line_w = tk.StringVar(value="1.5")
        self.font_size = tk.StringVar(value="12")
        tk.Frame(parent, bg="#dcdfe5", height=1).pack(fill="x", padx=8, pady=(0, 4))

    def _hover_hint(self, text):
        """단추에 마우스를 올리면 무엇을 하는지 안내 줄에 보여 준다 (떼면 도구 안내로)."""
        if not hasattr(self, "tool_hint"):
            return
        if text:
            self.tool_hint.configure(text=text, foreground="#555")
        else:
            self.tool_hint.configure(text=self.HINTS.get(self.tool, ""), foreground=ACCENT)

    # ---------- 쪽 돌리기 ----------
    def rotate_click(self):
        self.rotate_pages(self.rot_turns, self.rot_scope)

    def _rot_targets(self, scope):
        doc = self.cur
        if scope == "all":
            return list(range(doc.count))
        if scope == "sel" and self.selected:
            return sorted(self.selected)
        return [self.cur_page]

    def rotate_pages(self, turns, scope="cur"):
        """turns: 1=오른쪽 90°, 2=180°, 3=왼쪽 90°."""
        doc = self.cur
        if not doc:
            messagebox.showinfo(APP_NAME, "먼저 파일을 열어 주세요.")
            return
        pages = self._rot_targets(scope)
        doc.push_undo()
        for i in pages:
            for _ in range(turns % 4):
                doc.rotate_cw(i)
        self.sel_annot = None
        self._after_edit(all_thumbs=len(pages) > 1)
        self._schedule_preview()
        what = {1: "오른쪽으로 90°", 2: "180°", 3: "왼쪽으로 90°"}[turns % 4]
        self.tool_hint.configure(text=f"{len(pages)}쪽을 {what} 돌렸습니다. (되돌리기 Ctrl+Z, 저장하면 PDF에 반영)")

    def pop_rotate(self, btn):
        pop, body, close, place = self._popup(btn, "쪽 돌리기")
        self._sub(body, "방향 (단추를 짧게 누르면 이 방향으로 돌립니다)")
        tv = tk.StringVar(value=str(self.rot_turns))
        sv = tk.StringVar(value=self.rot_scope)
        f = tk.Frame(body, bg="white")
        f.pack(anchor="w")
        for val, lab in (("3", "↺ 왼쪽 90°"), ("1", "↻ 오른쪽 90°"), ("2", "180°")):
            tk.Radiobutton(f, text=lab, value=val, variable=tv, indicatoron=False, width=10,
                           font=("Malgun Gothic", 8), bg="#f0f1f4", selectcolor="#ffd9bf", relief="flat",
                           offrelief="flat", bd=1, cursor="hand2").pack(side="left", padx=1)
        self._sub(body, "돌릴 쪽")
        f2 = tk.Frame(body, bg="white")
        f2.pack(anchor="w")
        for val, lab in (("cur", "지금 쪽"), ("sel", "고른 쪽"), ("all", "모든 쪽")):
            tk.Radiobutton(f2, text=lab, value=val, variable=sv, indicatoron=False, width=10,
                           font=("Malgun Gothic", 8), bg="#f0f1f4", selectcolor="#ffd9bf", relief="flat",
                           offrelief="flat", bd=1, cursor="hand2").pack(side="left", padx=1)

        def save(*_):
            self.rot_turns, self.rot_scope = int(tv.get()), sv.get()
        tv.trace_add("write", save)
        sv.trace_add("write", save)

        def go():
            save()
            close()
            self.rotate_pages(self.rot_turns, self.rot_scope)
        tk.Button(body, text="지금 돌리기", command=go, relief="flat", bg="#ff8a3d", fg="white",
                  activebackground="#ff6a1f", font=("Malgun Gothic", 9, "bold"), padx=10).pack(anchor="e", pady=(10, 0))
        place()

    def set_color(self, key, c):
        """key 도구 하나의 색만 바꾼다."""
        self.tool_colors[key] = c
        b = self.tool_btns.get(key)
        if b is not None:
            b.set_tint(c)
        a = self.sel_annot
        if a and self.cur and a["kind"] == key:  # 고른 편집 항목이 같은 도구로 만든 것이면 그 색도
            self.cur.push_undo()
            a["color"] = c
            self._after_edit()

    def _col(self, key):
        return self.tool_colors.get(key, "#d0201b")

    def _width(self, key):
        return float(self.tool_widths.get(key, 1.5))

    def _apply_width(self, key=None):
        if key:
            self.tool_widths[key] = self._num(self.line_w, 1.5)
        a = self.sel_annot
        if a and self.cur and a["kind"] in ("underline", "strike", "pen") and (key is None or a["kind"] == key):
            a["width"] = self._num(self.line_w, 1.5)
            self._after_edit()

    def _apply_size(self):
        a = self.sel_annot
        if a and self.cur and a["kind"] == "text":
            a["size"] = self._num(self.font_size, 12)
            self._after_edit()

    def _font_align_settings(self, body, key):
        """글자 넣기·글씨 수정: 글꼴 목록과 정렬 (길게 누른 설정 창 안)."""
        fonts = E.list_fonts()
        tk.Label(body, text="글꼴", bg="white", fg="#555", font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 2))
        fr = tk.Frame(body, bg="white")
        fr.pack(anchor="w")
        lb = tk.Listbox(fr, height=7, width=24, exportselection=False, activestyle="none",
                        font=("Malgun Gothic", 9), selectbackground="#ffd9bf", selectforeground="#222",
                        highlightthickness=1, highlightcolor="#c9ccd3", relief="flat")
        sb = ttk.Scrollbar(fr, orient="vertical", command=lb.yview)
        lb.configure(yscrollcommand=sb.set)
        lb.pack(side="left")
        sb.pack(side="left", fill="y")
        for n, _sp in fonts:
            lb.insert("end", n)
        cur = self.tool_fonts.get(key)
        idx = next((i for i, (_n, sp) in enumerate(fonts) if sp == cur), 0 if cur is None else None)
        if idx is not None and fonts:
            lb.selection_set(idx)
            lb.see(idx)
        sample = tk.Label(body, text="가나다 ABC 123", bg="white", fg=self._col(key), anchor="w")
        sample.pack(fill="x", pady=(4, 0))

        def show_sample():
            sel = lb.curselection()
            name = fonts[sel[0]][0] if sel else E.font_name(None)
            try:
                sample.configure(font=(name, 12))
            except tk.TclError:
                pass

        def pick(_e=None):
            sel = lb.curselection()
            if not sel:
                return
            spec = fonts[sel[0]][1]
            self.tool_fonts[key] = spec
            show_sample()
            a = self.sel_annot
            if a and self.cur and a["kind"] == key:
                self.cur.push_undo()
                a["font"] = spec
                self._after_edit()
        lb.bind("<<ListboxSelect>>", pick)
        show_sample()

        tk.Label(body, text="정렬" + (" (클릭한 점 기준)" if key == "text" else " (상자 안에서)"), bg="white",
                 fg="#555", font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 2))
        av = tk.StringVar(value=self.tool_aligns.get(key, "left"))

        def set_align():
            self.tool_aligns[key] = av.get()
            a = self.sel_annot
            if a and self.cur and a["kind"] == key:
                self.cur.push_undo()
                a["align"] = av.get()
                self._after_edit()
        row = tk.Frame(body, bg="white")
        row.pack(anchor="w")
        for val, lab in (("left", "왼쪽"), ("center", "가운데"), ("right", "오른쪽")):
            tk.Radiobutton(row, text=lab, value=val, variable=av, indicatoron=False, width=6,
                           font=("Malgun Gothic", 8), bg="#f0f1f4", selectcolor="#ffd9bf", relief="flat",
                           offrelief="flat", bd=1, cursor="hand2", command=set_align).pack(side="left", padx=1)

    def open_tool_settings(self, key, btn):
        """편집 단추를 길게 누르면 나오는 색·굵기·글자 크기 창."""
        which, show_w, show_size = TOOL_SETTINGS[key]
        if getattr(self, "_settings_pop", None) is not None:
            self._settings_pop.destroy()
        pop = tk.Toplevel(self)
        self._settings_pop = pop
        pop.wm_overrideredirect(True)
        pop.configure(bg="#c9ccd3")
        body = tk.Frame(pop, bg="white", padx=10, pady=8)
        body.pack(padx=1, pady=1)
        names = {"text": "글자 넣기", "retext": "글씨 수정", "highlight": "형광펜", "underline": "밑줄",
                 "strike": "중간선", "pen": "펜"}
        tk.Label(body, text=f"{names[key]} 설정", bg="white", fg=ACCENT,
                 font=("Malgun Gothic", 9, "bold")).pack(anchor="w")
        tk.Label(body, text="형광펜 색" if which == "hl" else "펜·글자 색", bg="white", fg="#555",
                 font=("Malgun Gothic", 8)).pack(anchor="w", pady=(6, 2))
        grid = tk.Frame(body, bg="white")
        grid.pack(anchor="w")
        cur = self._col(key)
        palette = HL_COLORS if which == "hl" else PEN_COLORS
        cells = []

        def choose(c):
            self.set_color(key, c)
            for cc, w in cells:
                w.configure(highlightbackground=ACCENT if cc == c else "#cccccc",
                            highlightthickness=2 if cc == c else 1)

        for i, c in enumerate(palette):
            w = tk.Label(grid, bg=c, width=3, height=1, cursor="hand2", highlightthickness=1,
                         highlightbackground="#cccccc")
            w.grid(row=i // 4, column=i % 4, padx=2, pady=2)
            w.bind("<Button-1>", lambda e, c=c: choose(c))
            cells.append((c, w))
        choose(cur)

        def other():
            from tkinter import colorchooser
            pop.grab_release()
            c = colorchooser.askcolor(self._col(key), parent=self)[1]
            if c:
                choose(c)
            if pop.winfo_exists():
                pop.grab_set()
        tk.Button(body, text="다른 색…", command=other, relief="flat", bg="#f0f1f4",
                  font=("Malgun Gothic", 8)).pack(anchor="w", pady=(4, 0))

        if show_w:
            tk.Label(body, text="선 굵기 (pt)", bg="white", fg="#555", font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 0))
            sc = tk.Scale(body, from_=0.5, to=8, resolution=0.5, orient="horizontal", length=170, bg="white",
                          highlightthickness=0, variable=tk.DoubleVar(value=self._width(key)),
                          command=lambda v: (self.line_w.set(v), self._apply_width(key)))
            sc.pack(anchor="w")
        if show_size:
            tk.Label(body, text="글자 크기 (pt)", bg="white", fg="#555", font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 0))
            row = tk.Frame(body, bg="white")
            row.pack(anchor="w")
            for v in (8, 10, 12, 14, 18, 24, 36):
                tk.Button(row, text=str(v), width=3, relief="flat", bg="#f0f1f4", font=("Malgun Gothic", 8),
                          command=lambda v=v: (self.font_size.set(str(v)), self._apply_size(), refresh_size())
                          ).pack(side="left", padx=1)
            sp = ttk.Spinbox(body, from_=4, to=200, textvariable=self.font_size, width=5,
                             command=self._apply_size)
            sp.pack(anchor="w", pady=(4, 0))

            def refresh_size():
                sp.set(self.font_size.get())
        if key in ("text", "retext"):
            self._font_align_settings(body, key)
        tk.Label(body, text="창 밖을 누르면 닫힙니다", bg="white", fg="#999", font=("Malgun Gothic", 7)).pack(anchor="e", pady=(6, 0))

        pop.update_idletasks()
        x = btn.winfo_rootx() + btn.winfo_width() // 2 - pop.winfo_reqwidth() // 2
        y = btn.winfo_rooty() + btn.winfo_height() + 18
        x = max(self.winfo_rootx(), min(x, self.winfo_rootx() + self.winfo_width() - pop.winfo_reqwidth()))
        y = max(0, min(y, self.winfo_screenheight() - pop.winfo_reqheight() - 40))
        pop.geometry(f"+{x}+{y}")

        def close(_e=None):
            if pop.winfo_exists():
                pop.grab_release()
                pop.destroy()
            self._settings_pop = None

        def outside(e):
            px, py = pop.winfo_rootx(), pop.winfo_rooty()
            if not (px <= e.x_root < px + pop.winfo_width() and py <= e.y_root < py + pop.winfo_height()):
                close()
        pop.bind("<ButtonPress-1>", outside, add="+")
        pop.bind("<Escape>", close)
        pop.after(10, lambda: (pop.grab_set(), pop.focus_set()) if pop.winfo_exists() else None)

    def _num(self, var, default):
        try:
            return max(0.1, float(var.get()))
        except ValueError:
            return default

    HINTS = {
        "select": "편집한 것을 클릭해 옮기거나, 파란 네모(오른쪽 아래)를 끌어 크기 조절. 두 번 클릭하면 글자 고치기.",
        "text": "글자를 넣을 곳을 클릭하세요.  (단추를 길게 누르면 색·굵기 설정)",
        "retext": "고칠 글씨 위를 끌면 PDF 글자를 읽어 와 입력 칸에 넣습니다. 고쳐 쓰고 확인.  (길게 누르면 색·글꼴·정렬)",
        "whiteout": "지울 글자나 그림 위를 끌면 그 크기에 맞춰 흰색으로 가립니다. (Shift+끌기: 끈 상자 그대로)",
        "highlight": "칠할 글씨 위를 끌면 PDF 글자 줄에 딱 맞춰 칠합니다. (Shift+끌기: 끈 상자 그대로)",
        "underline": "밑줄 그을 글씨 위를 끌면 글자 줄마다 맞춰 긋습니다. (Shift+끌기: 끈 상자 그대로)",
        "strike": "가운데 줄을 그을 글씨 위를 끌면 글자 줄마다 맞춰 긋습니다. (Shift+끌기: 끈 상자 그대로)",
        "pen": "마우스를 누른 채로 그립니다.  (단추를 길게 누르면 색·굵기 설정)",
        "capture": "캡처할 부분을 미리보기에서 끌어 주세요. 다 하면 [선택] 또는 Esc.",
        "stamp": "넣을 곳을 클릭하세요. 페이지마다 클릭하면 같은 크기로 계속 들어갑니다. 두 번 클릭하면 크기를 숫자로 고칩니다.",
    }

    def set_tool(self, key):
        if key == "stamp":
            dlg = dialogs.SignatureManager(self, pages=self.cur.count if self.cur else 1,
                                           selected=self.selected, scope=self.stamp_scope)
            p = dlg.show()
            if not p:
                key = "select"
            else:
                self.pending_stamp = Path(p)
                self.stamp_scope = dlg.scope
        self.tool = key
        for k, b in self.tool_btns.items():
            b.set_active(k == key)
        cursor = TOOL_CURSOR.get(key, "crosshair")
        self.prev_cv.configure(cursor=cursor)
        hint = self.HINTS.get(key, "")
        if key == "stamp" and self.stamp_scope[0] != "cur":
            where = {"sel": "고른 쪽", "all": "모든 쪽", "range": f"{self.stamp_scope[1]}쪽"}[self.stamp_scope[0]]
            hint = f"넣을 곳을 클릭하면 {where}의 같은 자리에 한 번에 들어갑니다. 두 번 클릭하면 크기를 숫자로 고칩니다."
        self.tool_hint.configure(text=hint)
        if key != "select":
            self.sel_annot = None
            self._draw_selection()

    # 좌표 변환
    def _to_pt(self, e):
        cx, cy = self.prev_cv.canvasx(e.x), self.prev_cv.canvasy(e.y)
        ox, oy = self._origin
        return (cx - ox) / self._scale, (cy - oy) / self._scale

    def _to_cv(self, x, y):
        ox, oy = self._origin
        return ox + x * self._scale, oy + y * self._scale

    def _page_annots(self):
        if not self.cur:
            return []
        return self.cur.annots.setdefault(self.cur_page, [])

    def _hit(self, x, y):
        tol = 4 / self._scale
        for a in reversed(self._page_annots()):
            if a["kind"] == "rotate":
                continue
            x0, y0, x1, y1 = E.bbox(a)
            if x0 - tol <= x <= x1 + tol and y0 - tol <= y <= y1 + tol:
                return a
        return None

    def _on_handle(self, x, y):
        a = self.sel_annot
        if not a:
            return False
        _, _, x1, y1 = E.bbox(a)
        tol = 7 / self._scale
        return abs(x - x1) <= tol and abs(y - y1) <= tol

    def _draw_selection(self):
        c = self.prev_cv
        c.delete("sel")
        a = self.sel_annot
        if not a or not self.cur or a not in self.cur.annots.get(self.cur_page, []):
            return
        x0, y0, x1, y1 = E.bbox(a)
        X0, Y0 = self._to_cv(x0, y0)
        X1, Y1 = self._to_cv(x1, y1)
        c.create_rectangle(X0 - 2, Y0 - 2, X1 + 2, Y1 + 2, outline="#1f8ef1", dash=(4, 3), width=1.5, tags="sel")
        c.create_rectangle(X1 - 5, Y1 - 5, X1 + 5, Y1 + 5, fill="#1f8ef1", outline="white", tags="sel")

    def _p_down(self, e):
        self.prev_cv.focus_set()
        if not self.cur:
            return
        self._pick_page_at(e)
        x, y = self._to_pt(e)
        t = self.tool
        if t == "select":
            if self._on_handle(x, y):
                self.cur.push_undo()
                self._drag = ("resize", self.sel_annot)
                return
            a = self._hit(x, y)
            self.sel_annot = a
            self._draw_selection()
            if a:
                self.cur.push_undo()
                self._drag = ("move", a, x, y, False)
            else:
                self.prev_cv.scan_mark(e.x, e.y)
                self._drag = ("pan",)
        elif t in E.TOOLS_BOX or t == "capture":
            self._drag = ("box", x, y)
        elif t == "pen":
            self._drag = ("pen", [(x, y)])
        elif t == "text":
            res = dialogs.TextDialog(self, "글자 넣기", size=self._num(self.font_size, 12), color=self._col("text"),
                                     font=self.tool_fonts["text"], align=self.tool_aligns["text"]).show()
            if res:
                text, size, color, font, align = res
                self.tool_fonts["text"], self.tool_aligns["text"] = font, align
                self.cur.push_undo()
                a = E.make("text", x=x, y=y - size * 0.6, text=text, size=size, color=color, font=font, align=align)
                self._page_annots().append(a)
                self.sel_annot = a
                self._after_edit()
        elif t == "stamp" and self.pending_stamp:
            # 이미 넣은 것을 누르면 옮기기·크기 조절
            if self._on_handle(x, y):
                self.cur.push_undo()
                self._drag = ("resize", self.sel_annot)
                return
            hit = self._hit(x, y)
            if hit is not None:
                self.sel_annot = hit
                self._draw_selection()
                self.cur.push_undo()
                self._drag = ("move", hit, x, y, False)
                return
            try:
                im = E.load_stamp(str(self.pending_stamp))
                w_mm, _h = E.stamp_size_mm(self.pending_stamp)
            except Exception as ex:  # noqa: BLE001
                messagebox.showerror(APP_NAME, f"서명 그림을 열 수 없습니다.\n{ex}")
                return
            aspect = im.width / max(1, im.height)
            w = w_mm * E.MM
            h = w / aspect
            self.cur.push_undo()
            a = E.make("stamp", rect=(x - w / 2, y - h / 2, x + w / 2, y + h / 2),
                       image=str(self.pending_stamp), aspect=aspect)
            self._page_annots().append(a)
            self.sel_annot = a
            more = self._stamp_copies(a)
            if more:
                self._after_edit(all_thumbs=True)
                self.tool_hint.configure(
                    text=f"{len(more) + 1}개 페이지 같은 자리에 넣었습니다 (가로 {w_mm:g}mm). "
                         "되돌리기 한 번이면 모두 빠집니다. 끝내려면 [선택].")
                return
            self.tool_hint.configure(
                text=f"넣었습니다 (가로 {w_mm:g}mm). 다른 곳·다른 페이지를 클릭하면 같은 크기로 또 들어갑니다. "
                     "두 번 클릭하면 크기를 숫자로 고칩니다. 끝내려면 [선택].")
            self._after_edit()

    def _p_move(self, e):
        d = self._drag
        if not d or not self.cur:
            return
        x, y = self._to_pt(e)
        c = self.prev_cv
        if d[0] == "pan":
            c.scan_dragto(e.x, e.y, gain=1)
        elif d[0] == "move":
            _, a, lx, ly, _moved = d
            E.move(a, x - lx, y - ly)
            self._drag = ("move", a, x, y, True)
            self._schedule_light()
        elif d[0] == "resize":
            E.resize(d[1], x, y)
            self._schedule_light()
        elif d[0] == "box":
            c.delete("tmp")
            X0, Y0 = self._to_cv(d[1], d[2])
            X1, Y1 = self._to_cv(x, y)
            col = "#ff6a1f" if self.tool == "capture" else self.tool_colors.get(self.tool, "#333")
            snaps = self._snap(self.tool, E.norm_rect((d[1], d[2], x, y)), bool(e.state & 0x0001))
            if snaps:  # 알아본 글자 줄·그림을 미리 보여 준다
                c.create_rectangle(X0, Y0, X1, Y1, outline="#9aa3b2", dash=(2, 3), width=1, tags="tmp")
                for _t, a0, b0, a1, b1 in snaps:
                    P0, Q0 = self._to_cv(a0, b0)
                    P1, Q1 = self._to_cv(a1, b1)
                    c.create_rectangle(P0 - 1, Q0 - 1, P1 + 1, Q1 + 1, outline=col if col != "#ffffff" else "#1f5aa6",
                                       width=2, tags="tmp")
            else:
                c.create_rectangle(X0, Y0, X1, Y1, outline=col, dash=(4, 2), width=2, tags="tmp")
        elif d[0] == "pen":
            pts = d[1]
            lx, ly = self._to_cv(*pts[-1])
            X, Y = self._to_cv(x, y)
            w = max(1, self._width("pen") * self._scale)
            c.create_line(lx, ly, X, Y, fill=self._col("pen"), width=w, capstyle="round", tags="tmp")
            pts.append((x, y))

    def _schedule_light(self):
        """끌기 중에는 가볍게(기본 그림 캐시 + 주석만) 다시 그린다."""
        if self._preview_job:
            return
        self._preview_job = self.after(30, self._render_preview)

    SNAP_TOOLS = ("highlight", "underline", "strike", "retext", "whiteout")

    def _snap(self, t, rect, shift=False):
        """PDF 글자·그림을 알아봐 맞춘 상자들. 맞출 것이 없으면 빈 목록 (그냥 끈 상자 사용).
        돌려주는 값: [(글자, x0, y0, x1, y1)] (그림이면 글자는 '')"""
        doc = self.cur
        if shift or t not in self.SNAP_TOOLS or not doc or not doc.is_pdf:
            return []
        vertical = doc.vertical(self.cur_page)
        if vertical and t in ("underline", "strike"):
            return []
        lines = cv.chars_in_rect(doc.chars(self.cur_page), rect, vertical)
        if lines:
            return lines
        if t == "whiteout":
            x0, y0, x1, y1 = rect
            return [("", *b) for b in doc.images(self.cur_page)
                    if x0 <= (b[0] + b[2]) / 2 <= x1 and y0 <= (b[1] + b[3]) / 2 <= y1]
        return []

    def _retext_info(self, snaps):
        """알아본 글자 줄들의 (크기, 맞는 PC 글꼴, PDF 글꼴 이름, 장평). 알 수 없으면 None.
        크기·장평은 PDF 글자 모양(높이·폭)과 PC 글꼴로 쓴 모양을 견줘 눈에 같게 맞춘다."""
        doc = self.cur
        rows = [r for r in snaps if r[0] and getattr(r[0], "size", 0) > 0]
        if not rows or doc.turns(self.cur_page) or doc.vertical(self.cur_page):
            return None
        from collections import Counter
        size = Counter(round(r[0].size * 2) / 2 for r in rows).most_common(1)[0][0]
        fname = Counter(r[0].font for r in rows if r[0].font).most_common(1)
        fname = fname[0][0] if fname else ""
        try:
            spec = E.match_font(fname)
        except Exception:  # noqa: BLE001
            spec = None
        spec = spec or self.tool_fonts.get("retext")  # 맞는 글꼴이 없으면 쓰던 글꼴로 견준다
        hs = 1.0
        try:
            lt, x0, y0, x1, y1 = max(rows, key=lambda r: len(r[0].strip()))
            txt = str(lt).strip()
            f = E.pil_font(size * 8, spec)
            _l, t, _r, b = f.getbbox(txt, anchor="ls")
            ours_h = (b - t) / 8
            orig_h = y1 - y0
            if ours_h > 0 and orig_h > 0 and len(txt) >= 2:
                k = orig_h / ours_h
                if abs(k - 1) > 0.06:  # 글꼴이 달라 키가 다르면 크기를 맞춘다
                    size = round(size * max(0.6, min(1.6, k)) * 2) / 2
            ours_w = E.pil_font(size * 8, spec).getlength(txt) / 8
            orig_w = x1 - lt.left
            if ours_w > 0 and orig_w > 0 and len(txt) >= 2:
                k = orig_w / ours_w
                if abs(k - 1) > 0.03:  # 장평(가로 배율)이 다르면
                    hs = round(max(0.4, min(2.0, k)), 3)
        except Exception:  # noqa: BLE001
            pass
        return size, spec, fname, hs

    def _retext_annot(self, snaps, union, res, hs=1.0):
        """원래 글자의 첫 줄 기준선·왼쪽에 맞춰 같은 크기·장평으로 다시 쓰는 글씨 수정 주석."""
        text, size, color, spec, align = res
        lines = [t for t, *_ in snaps if t and getattr(t, "size", 0) > 0]
        first = lines[0]
        lh = E.LINE_H
        if len(lines) > 1 and size:
            gap = (lines[-1].base - first.base) / (len(lines) - 1)
            if gap > 0:
                lh = gap / size
        tx, ty = first.left, first.base - E.BASE * size
        rows = text.split("\n")
        w = max(E.text_size_pt(r, size, spec)[0] for r in rows) * hs if rows else 0
        x0 = min(union[0], tx - 0.5)
        y0 = min(union[1], ty)
        x1 = max(union[2], tx + w + 1)
        y1 = max(union[3], ty + (len(rows) - 1) * size * lh + size * 1.15)
        a = E.make("retext", rect=(x0, y0, x1, y1), text=text, color=color, font=spec, align=align, size=size)
        a["ox"], a["oy"] = tx - x0, ty - y0
        if abs(lh - E.LINE_H) > 1e-3:
            a["lh"] = lh
        if abs(hs - 1) > 1e-3:
            a["hs"] = hs
        return a

    def _p_up(self, e):
        d, self._drag = self._drag, None
        if not d or not self.cur:
            return
        self.prev_cv.delete("tmp")
        x, y = self._to_pt(e)
        if d[0] == "move":
            if not d[4]:  # 움직이지 않았으면 되돌리기 기록 취소
                self.cur.undo.pop()
            self._after_edit()
        elif d[0] == "resize":
            a = d[1]
            if a and a.get("kind") == "stamp" and a.get("image"):
                x0, y0, x1, y1 = E.norm_rect(a["rect"])
                E.set_stamp_size_mm(a["image"], (x1 - x0) / E.MM, (y1 - y0) / E.MM)
            self._after_edit()
        elif d[0] == "box":
            x0, y0, x1, y1 = E.norm_rect((d[1], d[2], x, y))
            if (x1 - x0) < 3 or (y1 - y0) < 2:
                return
            t = self.tool
            if t == "capture":
                self._finish_capture((x0, y0, x1, y1))
                return
            lw = self._width(t)
            snaps = self._snap(t, (x0, y0, x1, y1), bool(e.state & 0x0001))
            P = 1.0  # 알아본 글자 둘레 여유 (pt)
            rects = [(a0 - P, b0 - P, a1 + P, b1 + P) for _t, a0, b0, a1, b1 in snaps]
            union = (min(r[0] for r in rects), min(r[1] for r in rects),
                     max(r[2] for r in rects), max(r[3] for r in rects)) if rects else (x0, y0, x1, y1)
            new = []
            if t == "retext":
                found = "\n".join(tx for tx, *_ in snaps if tx)
                info = self._retext_info(snaps)
                if info:  # PDF 글자의 글꼴·크기를 알아봐 그대로 쓴다
                    size0, spec0, fname, hs0 = info
                    res = dialogs.TextDialog(self, "글씨 수정 (같은 글꼴·크기)", text=found, size=size0,
                                             color=self._col("retext"), show_size=True,
                                             font=spec0 or self.tool_fonts["retext"],
                                             align=self.tool_aligns["retext"]).show()
                else:
                    res = dialogs.TextDialog(self, "글씨 수정 (덮어쓰기)", text=found, color=self._col("retext"),
                                             show_size=False, font=self.tool_fonts["retext"],
                                             align=self.tool_aligns["retext"]).show()
                if not res:
                    return
                self.tool_aligns["retext"] = res[4]
                if not info:
                    self.tool_fonts["retext"] = res[3]
                if info:
                    a = self._retext_annot(snaps, union, res, hs0 if res[3] == spec0 else 1.0)
                    new.append(a)
                    self.cur.push_undo()
                    self._page_annots().extend(new)
                    self.tool_hint.configure(
                        text=f"원래 글자: {fname or '글꼴 이름 없음'} {size0:g}pt"
                             + (f" (장평 {hs0 * 100:.0f}%)" if abs(hs0 - 1) > 1e-3 else "")
                             + f" → {E.font_name(res[3])} {res[1]:g}pt 로 고쳤습니다.")
                    self._after_edit()
                    return
                rr = union
                if snaps and any(tx for tx, *_ in snaps):  # 원래 글자 크기에 맞춘 상자
                    hs = sorted(b1 - b0 for _t, a0, b0, a1, b1 in snaps)
                    size = hs[len(hs) // 2] * 1.3  # 글자 상자 높이 ≈ 글자 크기의 0.75
                    top = snaps[0][4] - 0.05 * size - E.BASE * size
                    n = max(len(snaps), len(res[0].split("\n")))
                    rr = (union[0], min(union[1], top), union[2], max(union[3], top + n * size * E.LINE_H))
                new.append(E.make("retext", rect=rr, text=res[0], color=res[2], font=res[3], align=res[4]))
            elif t == "whiteout":
                new.append(E.make("whiteout", rect=union))
            elif t == "highlight":
                for r in rects or [(x0, y0, x1, y1)]:
                    new.append(E.make("highlight", rect=r, color=self._col("highlight"), alpha=0.35))
            else:  # 밑줄·중간선: 줄마다
                for r in ([(a0, b0, a1, b1 + 0.8) for _t, a0, b0, a1, b1 in snaps] or [(x0, y0, x1, y1)]):
                    new.append(E.make(t, rect=r, color=self._col(t), width=lw))
            self.cur.push_undo()
            self._page_annots().extend(new)
            if snaps:
                kind = "그림" if not any(tx for tx, *_ in snaps) else f"글자 {len(snaps)}줄"
                self.tool_hint.configure(text=f"PDF의 {kind}을(를) 알아봐 맞췄습니다. (Shift를 누른 채 끌면 맞추지 않고 그대로)")
            self._after_edit()
        elif d[0] == "pen":
            pts = d[1]
            if len(pts) >= 2:
                self.cur.push_undo()
                self._page_annots().append(E.make("pen", points=pts, color=self._col("pen"),
                                                  width=self._width("pen")))
                self._after_edit()

    def _p_double(self, e):
        if self.tool not in ("select", "stamp") or not self.cur:
            return
        x, y = self._to_pt(e)
        a = self._hit(x, y)
        if a and a["kind"] == "stamp":
            self._drag = None
            self.edit_stamp_size(a)
            return
        if self.tool != "select" or not a or a["kind"] not in ("text", "retext"):
            return
        self._drag = None
        res = dialogs.TextDialog(self, "글자 고치기", text=a.get("text", ""), size=a.get("size", 12),
                                 color=a.get("color", "#000000"), show_size=a["kind"] == "text" or "size" in a,
                                 font=a.get("font"), align=a.get("align", "left")).show()
        if res:
            self.cur.push_undo()
            a["text"], a["color"], a["font"], a["align"] = res[0], res[2], res[3], res[4]
            if a["kind"] == "text" or "size" in a:
                a["size"] = res[1]
            self.sel_annot = a
            self._after_edit()

    def _stamp_copies(self, a) -> list[int]:
        """고른 범위(고른 쪽·모든 쪽·쪽 번호)의 다른 페이지에도 같은 자리·크기로 넣는다."""
        doc = self.cur
        try:
            pages = dialogs.scope_pages(self.stamp_scope, doc.count, self.cur_page, self.selected)
        except ValueError:
            return []
        W, H = doc.page_size(self.cur_page)
        x0, y0, x1, y1 = E.norm_rect(a["rect"])
        cx, cy, w, h = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
        done = []
        for i in pages:
            if i == self.cur_page:
                continue
            Wi, Hi = doc.page_size(i)
            # 쪽 크기가 다르면 같은 비율 자리에
            nx, ny = cx * Wi / W, cy * Hi / H
            doc.annots.setdefault(i, []).append(
                E.make("stamp", rect=(nx - w / 2, ny - h / 2, nx + w / 2, ny + h / 2),
                       image=a["image"], aspect=a.get("aspect")))
            done.append(i)
        return done

    def edit_stamp_size(self, a):
        """넣은 서명·도장의 크기를 mm 숫자로 고친다 (가운데 기준)."""
        x0, y0, x1, y1 = E.norm_rect(a["rect"])
        aspect = a.get("aspect") or (x1 - x0) / max(1e-6, y1 - y0)
        try:
            nat = E.natural_stamp_mm(a["image"])
        except Exception:  # noqa: BLE001
            nat = None
        res = dialogs.StampSizeDialog(self, (x1 - x0) / E.MM, aspect, nat,
                                      pages=self.cur.count).show()
        if not res:
            return
        w_mm, h_mm, remember, all_pages = res
        self.cur.push_undo()
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        w, h = w_mm * E.MM, w_mm * E.MM / aspect
        a["rect"] = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        if remember:
            E.set_stamp_size_mm(a["image"], w_mm, h_mm)
        if all_pages:
            for i in range(self.cur.count):
                if i == self.cur_page:
                    continue
                lst = self.cur.annots.setdefault(i, [])
                lst.append(E.make("stamp", rect=a["rect"], image=a["image"], aspect=aspect))
        self.sel_annot = a
        self._after_edit(all_thumbs=all_pages)
        self.tool_hint.configure(text=f"크기를 가로 {w_mm:g} × 세로 {h_mm:g} mm로 맞췄습니다."
                                 + (" 모든 페이지에 넣었습니다." if all_pages else ""))

    def delete_selected(self, _e=None):
        if self._typing(_e.widget if _e else None):
            return
        a = self.sel_annot
        if a and self.cur and a in self._page_annots():
            self.cur.push_undo()
            self._page_annots().remove(a)
            self.sel_annot = None
            self._after_edit()

    def undo(self, _e=None):
        doc = self.cur
        if _e is not None and self._typing(_e.widget):
            return
        if doc and doc.undo:
            doc.redo.append(E.snapshot(doc.annots))
            doc.annots = doc.undo.pop()
            doc.dirty = True
            self.sel_annot = None
            self._after_edit(all_thumbs=True)

    def redo(self, _e=None):
        doc = self.cur
        if _e is not None and self._typing(_e.widget):
            return
        if doc and doc.redo:
            doc.undo.append(E.snapshot(doc.annots))
            doc.annots = doc.redo.pop()
            doc.dirty = True
            self.sel_annot = None
            self._after_edit(all_thumbs=True)

    def clear_page_edits(self):
        if self.cur and self._page_annots():
            if messagebox.askyesno(APP_NAME, f"{self.cur_page + 1}쪽의 편집 내용을 모두 지울까요?\n(실행 취소로 되돌릴 수 있습니다)"):
                self.cur.push_undo()
                self.cur.annots[self.cur_page] = []
                self.sel_annot = None
                self._after_edit()

    def _after_edit(self, all_thumbs=False):
        self._schedule_preview()
        self._update_thumb(None if all_thumbs else self.cur_page)
        self._refresh_file_list()

    def _update_thumb(self, idx=None):
        doc = self.cur
        if not doc:
            return
        pages = range(doc.count) if idx is None else [idx]
        for i in pages:
            if i >= len(self._thumb_layout):
                continue
            y0, _, x, th = self._thumb_layout[i]
            try:
                ph = ImageTk.PhotoImage(doc.render(i, THUMB_W, th))
            except Exception:
                continue
            self.thumb_imgs[i] = ph
            self.thumb_cv.delete(f"img{i}")
            self.thumb_cv.create_image(x, y0, image=ph, anchor="nw", tags=(f"img{i}",))
            if i in self._thumb_queue:
                self._thumb_queue.remove(i)

    def _edited_source(self, doc: Doc):
        """편집 내용이 있으면 반영한 임시 PDF, 없으면 원본 파일. (작업 스레드에서 호출)"""
        if doc.has_edits():
            return E.flatten_to_temp(doc.src_pdf, E.snapshot(doc.annots), doc.src_pwd), None
        return doc.path, doc.password

    def save_edits(self):
        doc = self.cur
        if not doc:
            messagebox.showinfo(APP_NAME, "먼저 파일을 열어 주세요.")
            return
        if not doc.has_edits():
            messagebox.showinfo(APP_NAME, "저장할 편집 내용이 없습니다.\n위쪽 편집 단추로 글자·형광펜·서명 등을 넣어 보세요.")
            return
        base = self._out_base(doc)
        if base is None:
            return
        target = filedialog.asksaveasfilename(
            title="편집한 PDF 저장", defaultextension=".pdf", filetypes=[("PDF 파일", "*.pdf")],
            initialdir=str(base), initialfile=f"{doc.path.stem}_편집.pdf")
        if not target:
            return
        target = Path(target)
        if os.path.normcase(str(target)) in {os.path.normcase(str(d.path)) for d in self.docs}:
            messagebox.showwarning(APP_NAME, "열려 있는 파일과 다른 이름으로 저장하세요.\n(원본은 그대로 두는 것이 안전합니다)")
            return
        annots = E.snapshot(doc.annots)

        def job():
            E.save_with_annotations(doc.src_pdf, annots, target, doc.src_pwd)
            return f"편집한 PDF를 {target.name} 로 저장했습니다.", target.parent

        def after():
            doc.dirty = False
            self._refresh_file_list()
        self._start(job, after)

    def print_doc(self):
        doc = self.cur
        if not doc:
            messagebox.showinfo(APP_NAME, "먼저 파일을 열어 주세요.")
            return
        if not printing.available():
            if sys.platform.startswith("win") and messagebox.askyesno(
                    APP_NAME, "인쇄 모듈을 불러올 수 없습니다. 윈도우 기본 PDF 프로그램으로 인쇄할까요?"):
                src, _ = self._edited_source(doc)
                printing.print_with_default_app(src)
            elif not sys.platform.startswith("win"):
                messagebox.showinfo(APP_NAME, "인쇄는 윈도우에서만 지원합니다.")
            return
        try:
            names, default = printing.printers()
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"프린터 목록을 가져오지 못했습니다.\n{e}")
            return
        if not names:
            messagebox.showinfo(APP_NAME, "설치된 프린터가 없습니다.")
            return

        def props(name):
            try:
                printing.printer_properties(name, self.winfo_id())
            except Exception as e:  # noqa: BLE001
                messagebox.showwarning(APP_NAME, f"프린터 설정 창을 열지 못했습니다.\n{e}")
        opts = dialogs.PrintDialog(self, names, default, doc.count, self.cur_page, sorted(self.selected) or [self.cur_page],
                                   doc.has_edits(), props).show()
        if not opts:
            return
        annots = E.snapshot(doc.annots)

        def job():
            if opts["edits"] and any(annots.values()):
                src, pwd = E.flatten_to_temp(doc.src_pdf, annots, doc.src_pwd), None
            else:
                src, pwd = doc.src_pdf, doc.src_pwd
            n = printing.print_pdf(src, opts["pages"], opts["printer"], opts["copies"], opts["fit"],
                                   opts["gray"], pwd, doc.path.name, progress=self._report)
            return f"{opts['printer']}(으)로 {n}쪽을 보냈습니다.", None
        self._start(job)

    def on_close(self):
        dirty = [d for d in self.docs if d.dirty and d.has_edits()]
        if dirty:
            names = "\n".join(f"· {d.path.name}" for d in dirty[:5])
            ans = messagebox.askyesnocancel(
                APP_NAME, f"저장하지 않은 편집 내용이 있습니다.\n{names}\n\n저장하고 닫을까요?\n\n"
                          "예: 저장하고 닫기\n아니요: 저장하지 않고 닫기\n취소: 닫지 않고 돌아가기")
            if ans is None:
                return
            if ans and not self._save_before_close(dirty):
                return
        self.destroy()

    def _save_before_close(self, docs) -> bool:
        """닫기 전에 편집한 PDF를 하나씩 저장한다. 저장 창에서 취소하면 False (닫지 않음)."""
        open_paths = {os.path.normcase(str(d.path)) for d in self.docs}
        for doc in docs:
            base = self._out_base(doc) or doc.path.parent
            while True:
                target = filedialog.asksaveasfilename(
                    title=f"편집한 PDF 저장 - {doc.path.name}", defaultextension=".pdf",
                    filetypes=[("PDF 파일", "*.pdf")], initialdir=str(base),
                    initialfile=f"{doc.path.stem}_편집.pdf")
                if not target:
                    return False
                if os.path.normcase(str(Path(target))) in open_paths:
                    messagebox.showwarning(APP_NAME, "열려 있는 파일과 다른 이름으로 저장하세요.\n(원본은 그대로 두는 것이 안전합니다)")
                    continue
                break
            try:
                self.configure(cursor="watch")
                self.update()
                E.save_with_annotations(doc.src_pdf, E.snapshot(doc.annots), Path(target), doc.src_pwd)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror(APP_NAME, f"저장하지 못했습니다.\n{e}")
                return False
            finally:
                self.configure(cursor="")
            doc.dirty = False
        return True

    def _update_info(self):
        doc = self.cur
        if not doc:
            self.sel_lbl.configure(text="")
            self.page_var.set("")
            self.page_total.configure(text="/ 0")
            if not self.busy:
                self.status.configure(text="파일을 열어 주세요." + ("  (창에 끌어다 놓아도 됩니다)" if HAS_DND else ""))
            return
        sel = sorted(self.selected)
        self.sel_lbl.configure(text=f"전체 {doc.count}쪽 · 선택 {len(sel)}쪽 ({pages_label(sel)})")
        self.page_var.set(str(self.cur_page + 1))
        self.page_total.configure(text=f"/ {doc.count}")
        if not self.busy:
            self.status.configure(text=f"{len(self.docs)}개 파일 열림 · 현재 {doc.path.name} ({doc.kind} {doc.count}쪽)")

    # ================= 페이지 선택 =================
    def _after_select(self):
        self._paint_selection()
        self._update_info()

    def select_all(self):
        if self.cur:
            self.selected = set(range(self.cur.count))
            self._after_select()

    def select_none(self):
        if self.cur:
            self.selected = set()
            self._after_select()

    # ================= 기능 실행 =================
    def pick_out_dir(self):
        d = filedialog.askdirectory(title="저장할 폴더 선택")
        if d:
            self.out_dir.set(d)
            self.out_mode.set("custom")

    def _out_base(self, doc: Doc) -> Path | None:
        if self.out_mode.get() == "custom":
            if not self.out_dir.get():
                self.pick_out_dir()
            if not self.out_dir.get():
                return None
            return Path(self.out_dir.get())
        return doc.path.parent

    def _need_pages(self, all_pages=False) -> list[int] | None:
        if not self.cur:
            messagebox.showinfo(APP_NAME, "먼저 파일을 열어 주세요.")
            return None
        pages = list(range(self.cur.count)) if all_pages else sorted(self.selected)
        if not pages:
            messagebox.showinfo(APP_NAME, "왼쪽에서 페이지를 하나 이상 선택하세요.")
            return None
        return pages

    def _paper_opts(self):
        try:
            margin = float(self.margin_var.get() or 0)
        except ValueError:
            margin = 0
        return dict(paper=self.paper_var.get(), orientation=self.orient_var.get(), margin_mm=margin)

    def do_images(self, all_pages):
        pages = self._need_pages(all_pages)
        if pages is None:
            return
        try:
            dpi = int(self.dpi_var.get())
            quality = int(self.q_var.get())
            assert 30 <= dpi <= 1200 and 1 <= quality <= 100
        except Exception:
            messagebox.showwarning(APP_NAME, "DPI는 30~1200, 품질은 50~100 사이 숫자로 입력하세요.")
            return
        doc = self.cur
        base = self._out_base(doc)
        if base is None:
            return
        out = base / doc.path.stem if (self.sub_var.get() and len(pages) > 1) else base
        fmt = self.fmt_var.get()

        def job():
            src, pwd = self._edited_source(doc)
            saved = cv.export_pages_as_images(src, pages, out, fmt, dpi, quality, pwd,
                                              progress=self._report)
            return f"이미지 {len(saved)}장을 저장했습니다.", out
        self._start(job)

    def do_extract(self):
        pages = self._need_pages()
        if pages is None:
            return
        doc = self.cur
        base = self._out_base(doc)
        if base is None:
            return
        label = pages_label(pages).replace(", ", "_").replace(" ", "")
        if len(label) > 40:
            label = f"{len(pages)}쪽"
        target = cv.unique_path(base / f"{doc.path.stem}_추출_{label}.pdf")
        opts = self._paper_opts()

        def job():
            src, pwd = self._edited_source(doc)
            cv.extract_pages_to_pdf(src, pages, target, pwd, **opts)
            return f"{len(pages)}쪽을 뽑아 {target.name} 로 저장했습니다.", target.parent
        self._start(job)

    def do_split_each(self):
        pages = self._need_pages()
        if pages is not None:
            self._split([[p] for p in pages])

    def do_split_every(self):
        if not self.cur:
            messagebox.showinfo(APP_NAME, "먼저 파일을 열어 주세요.")
            return
        try:
            n = int(self.n_var.get())
            assert n >= 1
        except Exception:
            messagebox.showwarning(APP_NAME, "나눌 쪽 수는 1 이상의 숫자로 입력하세요.")
            return
        pages = list(range(self.cur.count))
        self._split([pages[i:i + n] for i in range(0, len(pages), n)])

    def _split(self, groups):
        doc = self.cur
        base = self._out_base(doc)
        if base is None:
            return
        out = base / doc.path.stem if (self.sub_var.get() and len(groups) > 1) else base
        opts = self._paper_opts()

        def job():
            src, pwd = self._edited_source(doc)
            saved = cv.split_pages_to_pdfs(src, groups, out, pwd, progress=self._report, **opts)
            return f"PDF {len(saved)}개로 나눴습니다.", out
        self._start(job)

    def do_merge(self):
        sel = list(self.file_lb.curselection())
        docs = [self.docs[i] for i in sel] if len(sel) > 1 else list(self.docs)
        if len(docs) < 2:
            messagebox.showinfo(APP_NAME, "합칠 파일을 2개 이상 열어 주세요.\n(파일 열기 또는 끌어다 놓기)")
            return
        base = self._out_base(docs[0])
        if base is None:
            return
        target = filedialog.asksaveasfilename(
            title="합친 PDF 저장", defaultextension=".pdf", filetypes=[("PDF 파일", "*.pdf")],
            initialdir=str(base), initialfile=f"{docs[0].path.stem}_합본.pdf")
        if not target:
            return
        target = Path(target)
        if any(os.path.normcase(str(d.path)) == os.path.normcase(str(target)) for d in docs):
            messagebox.showwarning(APP_NAME, "합칠 원본 파일과 다른 이름으로 저장하세요.")
            return
        opts = self._paper_opts()

        def job():
            paths, pwds = [], {}
            for d in docs:
                src, pwd = self._edited_source(d)
                paths.append(src)
                if pwd:
                    pwds[str(src)] = pwd
            cv.merge_files(paths, target, pwds, progress=self._report, **opts)
            n = cv.pdf_page_count(target)
            return f"파일 {len(paths)}개를 합쳐 {target.name} ({n}쪽)로 저장했습니다.", target.parent
        self._start(job)

    def start_capture(self):
        if not self.cur:
            messagebox.showinfo(APP_NAME, "먼저 파일을 열어 주세요.")
            return
        self.set_tool("capture")

    def _finish_capture(self, rect):
        doc, page = self.cur, self.cur_page
        W, H = doc.page_size(page)
        x0, y0, x1, y1 = rect
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1 - x0 < 3 or y1 - y0 < 3:
            return
        rect = (x0, y0, x1, y1)
        mm = 25.4 / 72
        res = dialogs.CaptureDialog(self, (x1 - x0) * mm, (y1 - y0) * mm, self.fmt_var.get(),
                                    self.dpi_var.get()).show()
        if not res:
            return
        as_pdf = res == "pdf"
        base = self._out_base(doc)
        if base is None:
            return
        fmt = self.fmt_var.get()
        ext = ".pdf" if as_pdf else {"JPG": ".jpg", "TIFF": ".tif", "BMP": ".bmp"}.get(fmt, ".png")
        target = filedialog.asksaveasfilename(
            title="캡처 저장", defaultextension=ext, initialdir=str(base),
            initialfile=cv.unique_path(base / f"{doc.path.stem}_{page + 1}쪽_캡처{ext}").name,
            filetypes=[("PDF 파일", "*.pdf")] if as_pdf else [(f"{fmt} 그림", f"*{ext}")])
        if not target:
            return
        target = Path(target)
        try:
            dpi = int(float(self.dpi_var.get()))
            quality = int(float(self.q_var.get()))
        except ValueError:
            dpi, quality = 300, 92

        def job():
            src, pwd = self._edited_source(doc)
            if not cv.is_pdf(src):
                src, pwd = doc.src_pdf, doc.src_pwd
            cv.capture_region(src, page, rect, target, pwd, as_pdf=as_pdf, fmt=fmt, dpi=dpi, quality=quality)
            kind = "PDF" if as_pdf else f"{fmt} 이미지"
            return f"고른 부분을 {kind}로 저장했습니다: {target.name}", target.parent
        self._start(job)

    def do_image_pdfs(self):
        """이미지 파일을 한 장씩 PDF 한 개로 저장 (목록에서 여러 개 고르면 고른 이미지 모두)."""
        sel = list(self.file_lb.curselection())
        docs = [self.docs[i] for i in sel] if len(sel) > 1 else ([self.cur] if self.cur else [])
        docs = [d for d in docs if not d.is_pdf]
        if not docs:
            imgs = [d for d in self.docs if not d.is_pdf]
            if not imgs:
                messagebox.showinfo(APP_NAME, "PDF로 만들 이미지 파일을 열어 주세요.")
                return
            messagebox.showinfo(APP_NAME, "왼쪽 '열린 파일'에서 PDF로 만들 이미지를 골라 주세요.\n"
                                          "(여러 개를 고르면 한 장씩 각각 PDF로 만듭니다)")
            return
        base = self._out_base(docs[0])
        if base is None:
            return
        opts = self._paper_opts()
        custom = self.out_mode.get() == "custom"

        def job():
            saved = []
            for i, d in enumerate(docs):
                self._report(i, len(docs), f"{d.path.name} → PDF")
                src, pwd = self._edited_source(d)
                folder = base if custom else d.path.parent
                target = cv.unique_path(folder / f"{d.path.stem}.pdf")
                cv.merge_files([src], target, {str(src): pwd} if pwd else None, **opts)
                saved.append(target)
            self._report(len(docs), len(docs), "완료")
            if len(saved) == 1:
                return f"{saved[0].name} 로 저장했습니다.", saved[0].parent
            return f"이미지 {len(saved)}장을 PDF {len(saved)}개로 저장했습니다.", saved[0].parent
        self._start(job)

    # ================= 업데이트 =================
    def check_update(self, manual=False):
        self.upd_btn.configure(state="disabled")

        def run():
            try:
                rel = updater.check(APP_VERSION)
                self.q.put(("upd_found", rel, manual))
            except updater.UpdateUnavailable as e:
                self.q.put(("upd_err", str(e), manual))
        threading.Thread(target=run, daemon=True).start()

    def _on_update_found(self, rel, manual):
        self.upd_btn.configure(state="normal")
        if rel is None:
            if manual:
                messagebox.showinfo(APP_NAME, f"지금 최신 버전(v{APP_VERSION})을 쓰고 있습니다.")
            return
        notes = f"\n\n바뀐 점:\n{rel.notes[:600]}" if rel.notes else ""
        size = f" ({rel.size / 1048576:.0f}MB)" if rel.size else ""
        if not messagebox.askyesno(
                APP_NAME, f"새 버전 v{rel.version}이 나왔습니다. (지금 v{APP_VERSION}){notes}\n\n"
                          f"지금 업데이트할까요?{size}\n받은 뒤 프로그램이 잠시 닫혔다가 새 버전으로 다시 열립니다."):
            return
        if self.busy:
            messagebox.showinfo(APP_NAME, "작업이 끝난 뒤 [업데이트 확인]을 다시 눌러 주세요.")
            return
        self._set_busy(True)
        self.upd_btn.configure(state="disabled")

        def run():
            try:
                path = updater.download(rel, lambda d, t: self.q.put(
                    ("progress", d, max(t, 1), f"새 버전 받는 중… {d / 1048576:.1f}MB")))
                self.q.put(("upd_ready", path))
            except Exception as e:  # noqa: BLE001
                self.q.put(("error", f"업데이트를 받지 못했습니다.\n\n{e}"))
        threading.Thread(target=run, daemon=True).start()

    def _on_update_error(self, msg, manual):
        self.upd_btn.configure(state="normal")
        if manual and messagebox.askyesno(APP_NAME, f"{msg}\n\n다운로드 페이지를 브라우저로 열까요?"):
            import webbrowser
            webbrowser.open(updater.PAGE_URL)

    def _on_update_ready(self, path):
        self.status.configure(text="새 버전을 설치합니다…")
        try:
            updater.run_installer(path)
        except Exception as e:  # noqa: BLE001
            self._set_busy(False)
            self.upd_btn.configure(state="normal")
            messagebox.showerror(APP_NAME, f"설치 프로그램을 실행하지 못했습니다.\n\n{e}\n\n파일 위치: {path}")
            return
        self.after(300, self.destroy)

    # ================= 작업 스레드 =================
    def _report(self, done, total, msg):
        self.q.put(("progress", done, total, msg))

    def _set_busy(self, busy):
        self.busy = busy
        for b in self.action_buttons:
            b.configure(state="disabled" if busy else "normal")
        self.configure(cursor="watch" if busy else "")

    def _start(self, job, after=None):
        def runner():
            try:
                msg, folder = job()
                self.q.put(("done", msg, folder, after))
            except Exception as e:  # noqa: BLE001
                detail = "".join(traceback.format_exception_only(type(e), e)).strip()
                self.q.put(("error", f"작업하지 못했습니다.\n\n{detail}"))
        self._set_busy(True)
        self.bar.configure(value=0)
        threading.Thread(target=runner, daemon=True).start()

    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "progress":
                    _, done, total, msg = item
                    self.bar.configure(maximum=max(total, 1), value=done)
                    self.status.configure(text=msg)
                elif item[0] == "done":
                    _, msg, folder, after = item
                    self._set_busy(False)
                    if after:
                        after()
                    self.bar.configure(value=self.bar["maximum"])
                    self.status.configure(text=msg)
                    self._schedule_preview()
                    if folder and messagebox.askyesno(APP_NAME, msg + "\n\n저장된 폴더를 열까요?"):
                        open_folder(folder)
                elif item[0] == "upd_found":
                    self._on_update_found(item[1], item[2])
                elif item[0] == "upd_err":
                    self._on_update_error(item[1], item[2])
                elif item[0] == "upd_ready":
                    self._on_update_ready(item[1])
                elif item[0] == "error":
                    self._set_busy(False)
                    self.upd_btn.configure(state="normal")
                    self.status.configure(text="오류가 발생했습니다.")
                    self._schedule_preview()
                    messagebox.showerror(APP_NAME, item[1])
        except queue.Empty:
            pass
        self.after(100, self._poll)


def _selftest(out_file: str, files: list[str]) -> None:
    """빌드 점검용: 창을 만들고 파일을 열어 미리보기·썸네일을 그리고, 기능을 한 번씩 실행한 뒤 닫는다."""
    import tempfile
    log: list[str] = []

    def fake(kind):
        def f(*a, **k):
            log.append(f"{kind}:{' | '.join(str(x) for x in a)[:300]}")
            return None
        return f
    for name in ("showinfo", "showwarning", "showerror", "askyesno"):
        setattr(messagebox, name, fake(name))
    try:
        _selftest_body(out_file, files, log)
    except Exception:
        Path(out_file).write_text("FAIL\n" + traceback.format_exc() + "\n" + "\n".join(log), encoding="utf-8")


def _selftest_body(out_file, files, log):
    import tempfile
    app = App()
    app.add_paths(files)
    app.update()
    app._render_preview()
    while app._thumb_queue:
        app._render_next_thumb()
    app.update()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        app.out_mode.set("custom")
        app.out_dir.set(tmp)
        actions = [lambda: app.do_images(True), app.do_extract, app.do_split_each, app.do_split_every,
                   lambda: (app.show_doc(app.docs[-1]), app.do_image_pdfs())]
        for act in actions:
            app.select_all()
            act()
            # 작업 스레드 완료 대기 (_poll 이 결과를 처리하고, 알림창은 기록만 남긴다)
            import time
            while app.busy:
                app.update()
                time.sleep(0.02)
            results.append("error" if app.status.cget("text").startswith("오류") else "done")
        # 영역 캡처 (이미지·PDF)
        app.show_doc(app.docs[0])
        app.update()
        cap_ok = []
        for kind in ("image", "pdf"):
            dialogs.CaptureDialog = type("C", (), {"__init__": lambda self, *a, **k: None,
                                                    "show": lambda self, k=kind: k})
            tgt = Path(tmp) / f"캡처.{'pdf' if kind == 'pdf' else 'png'}"
            filedialog.asksaveasfilename = lambda t=tgt, **k: str(t)
            app._finish_capture((50, 50, 250, 200))
            import time
            while app.busy:
                app.update()
                time.sleep(0.02)
            cap_ok.append(tgt.exists() and tgt.stat().st_size > 0)
        log.append(f"capture={all(cap_ok)}")
        fonts = E.list_fonts()
        fl = dict(fonts)
        ko = "맑은 고딕" in fl
        if ko:  # 고른 글꼴·가운데 정렬로 저장되는지
            t = [E.make("text", x=60, y=60, text="가운데\n정렬 시험", size=14, color="#000000",
                        font=fl.get("바탕", fl["맑은 고딕"]), align="center")]
            d0 = app.docs[0]
            E.save_with_annotations(d0.src_pdf, {0: t}, Path(tmp) / "글꼴.pdf", d0.src_pwd)
        log.append(f"fonts={len(fonts)} ko={ko}")
        # 실제 글자 입력 창을 열어 글자 넣기·글씨 수정이 되는지 (마우스로)
        errs = []
        app.report_callback_exception = lambda exc, val, tb: errs.append(f"{exc.__name__}: {val}")
        real_show = dialogs.TextDialog.show

        def auto_show(dlg):
            dlg.update()
            dlg.txt.insert("1.0", "자체 점검 글자")
            dlg.align.set("center")
            dlg._preview()
            dlg.ok()
            return dlg.result
        dialogs.TextDialog.show = auto_show
        c = app.prev_cv
        app.show_doc(app.docs[0])
        app._render_preview()
        app.update()
        ox, oy = app._origin
        sc = app._scale
        n0 = len(app.cur.annots.get(0, []))
        app.set_tool("text")
        c.event_generate("<ButtonPress-1>", x=int(ox + 100 * sc), y=int(oy + 600 * sc))
        c.event_generate("<ButtonRelease-1>", x=int(ox + 100 * sc), y=int(oy + 600 * sc))
        app.update()
        app.set_tool("retext")
        c.event_generate("<ButtonPress-1>", x=int(ox + 100 * sc), y=int(oy + 650 * sc))
        c.event_generate("<B1-Motion>", x=int(ox + 300 * sc), y=int(oy + 680 * sc))
        c.event_generate("<ButtonRelease-1>", x=int(ox + 300 * sc), y=int(oy + 680 * sc))
        app.update()
        app._render_preview()
        app.update()
        dialogs.TextDialog.show = real_show
        app.set_tool("select")
        added = [a["kind"] for a in app.cur.annots.get(0, [])[n0:]]
        # PDF 글자 알아보기
        try:
            from reportlab.pdfgen import canvas as _rc
            tp = Path(tmp) / "글자인식.pdf"
            cc = _rc.Canvas(str(tp), pagesize=(600, 800))
            cc.setFont("Helvetica", 20)
            cc.drawString(100, 700, "Recognize me")
            cc.showPage()
            cc.save()
            with cv.PDFIUM_LOCK:
                _pd = cv.pdfium.PdfDocument(str(tp))
            got = cv.chars_in_rect(cv.page_chars(_pd, 0), (90, 80, 400, 120))
            with cv.PDFIUM_LOCK:
                _pd.close()
            log.append(f"recognize={got[0][0] if got else 'none'}")
            # 글씨 수정: 원래 글꼴·크기 알아보기 → 같은 크기·기준선으로 다시 쓰기
            app.show_doc(app.docs[0])
            sn = [(t, *b) for t, *b in got]
            info = app._retext_info(sn)
            ra = app._retext_annot(sn, sn[0][1:], ("Fixed", info[0], "#000000", info[1], "left"), info[3]) if info else None
            ok_rf = bool(info) and abs(info[0] - 20) < 0.6 and ra is not None and abs(
                E.norm_rect(ra["rect"])[0] + ra["ox"] - 100) < 1.5 and abs(
                E.norm_rect(ra["rect"])[1] + ra["oy"] + E.BASE * 20 - 100) < 1.5
            log.append(f"retextfont={ok_rf} font={info[1] and E.font_name(info[1]) if info else None}")
        except Exception as ex:  # noqa: BLE001
            log.append(f"recognize=error {ex}")
        # 쪽 돌리기 → 저장하면 가로·세로가 바뀌는지, 되돌리기
        try:
            d0 = app.docs[0]
            w0, h0 = d0.page_size(0)
            app.show_doc(d0)
            app.rotate_pages(1, "cur")
            rp = Path(tmp) / "회전.pdf"
            E.save_with_annotations(d0.src_pdf, d0.annots, rp, d0.src_pwd)
            with cv.PDFIUM_LOCK:
                _pd = cv.pdfium.PdfDocument(str(rp))
                rw, rh = _pd[0].get_size()
                _pd.close()
            app.undo()
            ok_rot = abs(rw - h0) < 1 and abs(rh - w0) < 1 and d0.page_size(0) == (w0, h0)
            log.append(f"rotate={ok_rot}")
        except Exception as ex:  # noqa: BLE001
            log.append(f"rotate=error {ex}")
        log.append(f"typing={','.join(added) or 'none'} errors={len(errs)} {' | '.join(errs)[:300]}")
        try:
            import stamplink
            rel = stamplink.latest_release()
            log.append(f"stamprel={rel.version if rel else None} installed={bool(stamplink.find_exe())}")
        except Exception as ex:  # noqa: BLE001
            log.append(f"stamprel=error {ex}")
        made = sum(1 for _ in Path(tmp).rglob("*.*"))
        # 편집: 미리보기에서 마우스로 형광펜·지우기·밑줄을 긋고, 글자·도장을 넣어 저장
        app.show_doc(app.docs[0])
        app.update()
        app._render_preview()
        c = app.prev_cv
        ox, oy = app._origin
        sc = app._scale
        for tool in ("highlight", "whiteout", "underline", "strike", "pen"):
            app.set_tool(tool)
            y = 60 + 40 * ("highlight", "whiteout", "underline", "strike", "pen").index(tool)
            X0, Y0, X1, Y1 = ox + 50 * sc, oy + y * sc, ox + 250 * sc, oy + (y + 20) * sc
            c.event_generate("<ButtonPress-1>", x=int(X0), y=int(Y0))
            c.event_generate("<B1-Motion>", x=int((X0 + X1) / 2), y=int(Y1))
            c.event_generate("<B1-Motion>", x=int(X1), y=int(Y1))
            c.event_generate("<ButtonRelease-1>", x=int(X1), y=int(Y1))
            app.update()
        stamp = E.make_text_stamp("시험", "원")
        doc = app.docs[0]
        doc.annots[0].append(E.make("text", x=60, y=300, text="글자 넣기 시험", size=14, color="#d0201b"))
        doc.annots[0].append(E.make("retext", rect=(60, 330, 260, 350), text="수정한 글씨", color="#000000"))
        doc.annots[0].append(E.make("stamp", rect=(300, 300, 380, 380), image=str(stamp), aspect=1.0))
        # 선택 도구로 도장 옮기기
        app.set_tool("select")
        app._render_preview()
        app.update()
        ox, oy = app._origin
        sc = app._scale
        c.event_generate("<ButtonPress-1>", x=int(ox + 340 * sc), y=int(oy + 340 * sc))
        c.event_generate("<B1-Motion>", x=int(ox + 360 * sc), y=int(oy + 360 * sc))
        c.event_generate("<ButtonRelease-1>", x=int(ox + 360 * sc), y=int(oy + 360 * sc))
        app.update()
        moved = abs(doc.annots[0][-1]["rect"][0] - 320) < 2
        # 도장 도구: 정한 크기(mm)로 클릭해서 넣기, 계속 같은 크기
        E.set_stamp_size_mm(stamp, 25, 25)
        app.pending_stamp = stamp
        app.tool = "stamp"
        before = len(doc.annots[0])
        c.event_generate("<ButtonPress-1>", x=int(ox + 120 * sc), y=int(oy + 520 * sc))
        c.event_generate("<ButtonRelease-1>", x=int(ox + 120 * sc), y=int(oy + 520 * sc))
        app.update()
        st_a = doc.annots[0][-1]
        sw = (st_a["rect"][2] - st_a["rect"][0]) / E.MM
        stamp_mm = len(doc.annots[0]) == before + 1 and abs(sw - 25) < 0.2
        # 여러 페이지에 한 번에 넣기 (모든 쪽)
        import types
        app.stamp_scope = ("all", "")
        counts = [len(doc.annots.get(i, [])) for i in range(doc.count)]
        ev = types.SimpleNamespace(x=int(ox + 450 * sc), y=int(oy + 650 * sc), state=0)
        app._p_down(ev)
        app._p_up(ev)
        app.update()
        multi = all(len(doc.annots.get(i, [])) == counts[i] + 1 for i in range(doc.count))
        app.undo()
        multi = multi and all(len(doc.annots.get(i, [])) == counts[i] for i in range(doc.count))
        app.stamp_scope = ("cur", "")
        log.append(f"stampmulti={multi} pages={doc.count}")
        log.append(f"editsave={getattr(app, 'edit_save_btn', None) is not None}")
        # 두 쪽 보기 + 글자 검색
        try:
            app.show_doc(app.docs[0])
            app.toggle_two_up()
            app._render_preview()
            app.update()
            two = len(app._layout) == min(2, app.cur.count)
            app.toggle_two_up()
            from reportlab.pdfgen import canvas as _rc2
            fp = Path(tmp) / "검색.pdf"
            cc = _rc2.Canvas(str(fp), pagesize=(600, 800))
            for k in range(3):
                cc.setFont("Helvetica", 14)
                cc.drawString(80, 700, f"page {k + 1} permit")
                cc.showPage()
            cc.save()
            app.add_paths([str(fp)])
            app.find_var.set("permit")
            app.find_step(1)
            app.find_step(1)
            found = len(app._find["hits"]) == 3 and app.cur_page == 1
            app.find_clear()
            extra = app.docs.pop()
            extra.close()
            app.show_doc(app.docs[0])
            log.append(f"twoup={two} find={found} stampend={'stamp' in app.tool_btns}")
        except Exception as ex:  # noqa: BLE001
            log.append(f"twoup=error {ex}")
        # 전체 화면 (F10 / Esc)
        try:
            app.toggle_focus()
            app.update()
            hid = not app._top_bar.winfo_ismapped() and not app._left.winfo_ismapped()
            t0 = app.two_up
            app.event_generate("<F9>")
            app.update()
            hid = hid and app.two_up != t0
            app.event_generate("<F9>")
            app.update()
            hid = hid and app.two_up == t0
            app._on_escape()
            app.update()
            back = app._top_bar.winfo_ismapped() and app._edit_outer.winfo_ismapped() and app._left.winfo_ismapped()
            log.append(f"focus={bool(hid and back)}")
        except Exception as ex:  # noqa: BLE001
            log.append(f"focus=error {ex}")
        # 다른 파일을 보고 돌아와도 보던 쪽 그대로
        try:
            d0 = next((d for d in app.docs if d.count >= 2), None)
            d1 = next((d for d in app.docs if d is not d0), None)
            if d0 and d1:
                app.show_doc(d0)
                app.goto(1)
                app.set_zoom(1.5, redraw=False)
                app.show_doc(d1)
                p1 = app.cur_page
                app.show_doc(d0)
                keep = app.cur_page == 1 and p1 == 0 and abs(app.zoom - 1.5) < 1e-6
                app.set_zoom(1.0, redraw=False)
                app.goto(0)
                app.show_doc(app.docs[0])
            else:
                keep = "skip"
            n = len(app.docs)
            if n >= 2:
                app.show_doc(app.docs[-1])
                app.doc_step(1)
                wrap = app.cur is app.docs[0]
                app.doc_step(-1)
                wrap = wrap and app.cur is app.docs[-1]
                app.show_doc(app.docs[0])
            else:
                wrap = "skip"
            d = next((d for d in app.docs if d.count >= 3), None)
            if d:
                app.show_doc(d)
                app._render_preview()
                app.update()
                app._doc_scroll("moveto", "0.7")
                app.update()
                want = min(d.count - 1, int(0.7 * d.count))
                bar = app.cur_page == want
                app._doc_scroll("scroll", "-1", "pages")
                bar = bar and app.cur_page == want - 1
                app.goto(0)
                app.show_doc(app.docs[0])
            else:
                bar = "skip"
            log.append(f"keeppage={keep} filestep={wrap} docbar={bar}")
        except Exception as ex:  # noqa: BLE001
            log.append(f"keeppage=error {ex}")
        app.set_tool("select")
        kinds = sorted({a["kind"] for a in doc.annots[0]})
        out_pdf = Path(tmp) / "편집.pdf"
        E.save_with_annotations(doc.src_pdf, doc.annots, out_pdf, doc.src_pwd)
        app.undo()
        stamp.unlink()
        log.append(f"edit:{','.join(kinds)} moved={moved} saved={out_pdf.exists() and cv.pdf_page_count(out_pdf)}"
                   f" stampmm={stamp_mm}")
        if printing.available():
            try:
                log.append(f"printers:{len(printing.printers()[0])}")
            except Exception as e:  # noqa: BLE001
                log.append(f"printers:error {e}")
        else:
            log.append("printers:unavailable")
    try:
        r = updater.check("0.0.1", timeout=10)
        upd = f"latest={r.version if r else 'none'}"
    except updater.UpdateUnavailable as e:
        upd = f"unavailable({str(e)[:40]})"
    log.append("update:" + upd)
    Path(out_file).write_text(
        f"ok dnd={HAS_DND} docs={len(app.docs)} thumbs={len(app.thumb_imgs)} "
        f"preview={bool(app.preview_imgs)} actions={','.join(results)} files={made}\n" + "\n".join(log),
        encoding="utf-8")
    app.destroy()


def main():
    if sys.platform.startswith("win"):
        try:  # 고해상도 모니터에서 글자가 흐려지지 않게
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        _selftest(sys.argv[2], sys.argv[3:])
        return
    app = App()
    app.after(2000, app.check_update)  # 켤 때 조용히 새 버전 확인
    if sys.argv[1:]:  # 보내기 메뉴·아이콘에 끌어다 놓기로 받은 파일
        app.after(200, lambda: app.add_paths(sys.argv[1:]))
    app.mainloop()


if __name__ == "__main__":
    main()
