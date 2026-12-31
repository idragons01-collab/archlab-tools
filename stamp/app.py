"""B급stamp (도장 만들기) - 막도장·사무소 원형 도장을 PNG/PDF로 만드는 윈도우 프로그램."""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import appframe
import fontscan
import lineicon
import stampcore as S
import updater
import winpos
from iconbutton import INK, IconButton, IconSet

APP_NAME = "B급stamp"
APP_VERSION = "1.7.0"
FONT_UI = ("Malgun Gothic", 10)
PREVIEW = 440
BG = "#f6f7f9"  # 화면 바탕 (B급PDF 1.9와 같게)
STAMP_BG, STAMP_INK = "#fdecea", "#c8281e"  # B급PDF로 보내는 단추 강조 (인주색)
PREVIEW_BG = "#5b6070"  # 미리보기 바탕 (B급PDF와 같은 어두운 회색)
GAP = 16  # 편집 줄 묶음 사이 간격
KIND_ZOOM = 1.18  # 도장 종류 아이콘을 조금 크게 (사용자 요청)
HEAD_H = 24  # 왼쪽·미리보기 머리줄 높이
ACCENT = "#1f5aa6"
LONG_PRESS_MS = 500

NAME_SIZES = (10.5, 12.0, 13.5, 15.0, 18.0)
OFFICE_SIZES = (18.0, 21.0, 24.0, 27.0)
ROUND_SIZES = (12.0, 13.5, 15.0, 18.0, 21.0)
REUSE_SIZES = (40, 60, 80, 100, 120, 150)
REUSE_ANGLES = (-45, -30, -15, 0, 15, 30, 45, 90)
# 그림 파일에 없는 이 프로그램만의 선 아이콘
lineicon._ICONS.update(
    k_reuse=[[(1, 9), (17, 3), (19, 11), (3, 17), (1, 9)], [(6, 12), (14, 8)]],
    angle=[[(18, 17), (2, 17), (14, 3)], lineicon._arc(2, 17, 10, 0, -49)])


def settings_path() -> Path:
    return fontscan.app_data_dir() / "설정.json"


def load_settings() -> dict:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(d: dict) -> None:
    try:
        settings_path().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        appframe.color_title(self)
        try:
            self.iconbitmap(str(S.resource_dir() / "app.ico"))
        except Exception:
            pass
        k = max(1.0, self.winfo_fpixels("1i") / 96)
        w, h = winpos.place(self, int(1180 * k), int(800 * k))
        self.minsize(min(int(1080 * k), w), min(int(640 * k), h))
        self.configure(bg=BG)
        self.q: queue.Queue = queue.Queue()
        self.fonts: list[fontscan.FontInfo] = []
        self.cfg = load_settings()
        self._ph = None
        self._after = None
        self._style()
        self.icons = IconSet(self, style="solid")
        self._build()
        self._load_cfg()
        self.after(60, self._poll)
        self.after(100, self.refresh_preview)
        threading.Thread(target=self._scan_fonts, daemon=True).start()
        self.after(2500, lambda: self.check_update(manual=False))
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ------------------------------------------------------------ 화면
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("vista" if os.name == "nt" else "clam")
        except Exception:
            pass
        for el in ("TLabel", "TRadiobutton", "TCheckbutton", "TButton", "TCombobox", "TEntry", "TSpinbox"):
            st.configure(el, font=FONT_UI)
        st.configure("TFrame", background=BG)
        st.configure("TLabel", background=BG)
        st.configure("Sub.TLabel", font=("Malgun Gothic", 9), foreground="#666", background=BG)
        st.configure("Head.TLabel", font=("Malgun Gothic", 10, "bold"), foreground=ACCENT, background=BG)

    def _icon_cell(self, parent, name, label, command, color="gray", kind="square", long_press=None,
                   label_top=False, bg=None, fg=None):
        """아이콘 단추 + 이름 (B급PDF 1.9.6과 같은 모양). label_top: 이름이 위, 그림이 아래 (맨 윗줄)."""
        bg = bg or BG
        f = tk.Frame(parent, bg=bg)
        lab = tk.Label(f, text=label, bg=bg, fg=fg or INK, font=("Malgun Gothic", 8, "bold"))
        if label_top:
            lab.pack()
        b = IconButton(f, self.icons, name, command, color=color, bg=bg, kind=kind,
                       long_press=long_press, long_ms=LONG_PRESS_MS, long_runs=False)
        b.pack()
        if not label_top:
            lab.pack()
        lab.bind("<ButtonPress-1>", b._press)  # 이름을 눌러도 단추와 같게 (길게 누르기 포함)
        lab.bind("<ButtonRelease-1>", lambda e, b=b: b._release(self._fake_inside()))
        if kind == "small":
            b._ib_zoom = 1.0
            b.set_tint(INK)  # 색을 고르는 단추(색)만 나중에 그 색으로 칠한다
        return f, b, lab

    @staticmethod
    def _fake_inside():
        class _E:  # 글씨 위에서 뗀 것도 단추 안에서 뗀 것으로
            x = y = 1
        return _E()

    def _build(self):
        self._descs: dict[str, tk.StringVar] = {}
        self._rows: dict[str, tk.Frame] = {}
        self._btns: dict[str, IconButton] = {}
        self._names: dict[str, tk.Label] = {}
        self._vars()
        self._build_toolbar()
        self._build_edit_bar()
        self.status_box, self.status = appframe.make_status(self)

        body = tk.Frame(self, bg=BG, padx=8)
        body.pack(fill="both", expand=True, pady=(0, 6))

        # ---- 왼쪽: 도장 글자 (B급PDF의 '열린 파일' 자리) ----
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="y", padx=(0, 8))
        hdr = tk.Frame(left, bg=BG, height=HEAD_H)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)
        self.txt_head = ttk.Label(hdr, style="Head.TLabel")
        self.txt_head.pack(side="left")
        self.txt_frame = tk.Frame(left, bg=BG)
        self.txt_frame.pack(fill="x")
        self._build_text_inputs()
        tk.Frame(left, bg="#dcdfe5", height=1).pack(fill="x", pady=8)
        rs = tk.Frame(left, bg=BG)
        rs.pack(fill="x")
        rh = tk.Frame(rs, bg=BG)
        rh.pack(fill="x")
        tk.Label(rh, image=self.icons.flat_icon("real_size", "gray"), bg=BG).pack(side="left")
        self.small_lbl = tk.Label(rh, bg=BG, fg=ACCENT, font=("Malgun Gothic", 9))
        self.small_lbl.pack(side="left", padx=(2, 6))
        self.small = tk.Label(rs, bg=BG)
        self.small.pack(anchor="w", pady=(4, 0))
        self._small_ph = None

        # ---- 오른쪽: 미리보기 (어두운 바탕 위 흰 종이) ----
        mid = tk.Frame(body, bg=BG)
        mid.pack(side="left", fill="both", expand=True)
        mh = tk.Frame(mid, bg=BG, height=HEAD_H)  # 왼쪽 머리줄과 같은 높이 → 윗선이 맞는다
        mh.pack(fill="x")
        mh.pack_propagate(False)
        # 안내 줄을 먼저 놓아 창이 좁으면 미리보기 설명 쪽이 줄어든다
        self.tool_hint = tk.Label(mh, bg=BG, fg=ACCENT, font=("Malgun Gothic", 9), anchor="e")
        self.tool_hint.pack(side="right", padx=(12, 0))
        self.real_lbl = tk.Label(mh, bg=BG, fg=ACCENT, font=("Malgun Gothic", 10), anchor="w")
        self.real_lbl.pack(side="left", fill="x", expand=True)
        card = tk.Frame(mid, bg=PREVIEW_BG)
        card.pack(fill="both", expand=True)
        self.prev = tk.Label(card, bg=PREVIEW_BG)
        self.prev.pack(expand=True)
        self._hover_hint(None)

        for v in (self.name, self.ring, self.center, self.layout, self.size, self.mark, self.mark_n,
                  self.order, self.add_in, self.color, self.worn, self.oval, self.fill, self.double,
                  self.inner, self.border, self.plate_border, self.reuse_w, self.angle, self.sq_text, self.grid,
                  self.grid_lines, self.seal_shape, self.seal_style, self.seal_rough, self.frame_path, self.frame_knock,
                  *self.fbox):
            v.trace_add("write", lambda *a: self.refresh_preview())
        for v in (self.layout, self.size, self.mark, self.mark_n, self.order, self.add_in, self.color,
                  self.worn, self.oval, self.fill, self.double, self.inner, self.border, self.plate_border,
                  self.plate_w, self.plate_h, self.reuse_w, self.angle, self.png_dpi, self.a4, self.font_var, self.style_var,
                  self.sq_text, self.grid, self.grid_lines, self.seal_shape, self.seal_style, self.seal_rough,
                  self.frame_path, self.frame_knock, *self.fbox):
            v.trace_add("write", lambda *a: self._refresh_descs())
        self._kind_changed(first=True)

    # ---- 맨 윗줄: 얇은 선 아이콘, 이름이 위 ----
    def _build_toolbar(self):
        bar = tk.Frame(self, bg=BG, padx=8, pady=2)
        bar.pack(fill="x")

        def put(name, label, cmd, long=None):
            f, b, _l = self._icon_cell(bar, name, label, cmd, "black", kind="square", long_press=long,
                                       label_top=True)
            f.pack(side="left", padx=3)
            return b
        put("png", "PNG", self.save_png, self.pop_png)
        put("pdf", "PDF", self.save_pdf, self.pop_pdf)
        put("to_bpdf", "B급PDF", self.to_bpdf)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=4, pady=8)
        put("font_add", "글꼴 추가", self.add_font)
        put("reseed", "다시 찍기", self._reseed)
        f, self.upd_btn, _l = self._icon_cell(bar, "update", "업데이트", lambda: self.check_update(True), "black",
                                              kind="square", label_top=True)
        f.pack(side="right")

    # ---- 편집 줄: 빛·그림자 입체 아이콘, 이름이 아래 ----
    KIND_ITEMS = ((S.KIND_NAME, "k_mak", "막도장", "막도장 (목도장) · 이름 세 글자, 세로 타원"),
                  (S.KIND_ROUND, "k_round", "원형", "원형 도장 · 이름 + 인, 네 글자"),
                  (S.KIND_OFFICE, "k_office", "사무소", "사무소 원형 도장 · 바깥에 상호, 가운데 글자"),
                  (S.KIND_COPY, "k_copy", "원본대조필", "원본대조필 · 51×11mm 스탬프"),
                  (S.KIND_PLATE, "k_plate", "명판", "명판 · 사업자 정보 여러 줄"),
                  (S.KIND_REUSE, "k_reuse", "이면지", "이면지 재활용 도장 · 크기·각도 조정"),
                  (S.KIND_SQUARE, "k_square", "사각", "사각 도장 · 4자(2×2)·9자(3×3)·16자(4×4), 오른쪽 위부터 세로로"),
                  (S.KIND_SEAL, "k_seal", "서예", "서예 도장(낙관) · 사각·원·타원·육각·긴 네모·호리병·자연석, 주문/백문"),
                  (S.KIND_FRAME, "k_frame", "내 도장틀", "내 도장틀 · 도장틀 그림을 불러와 그 안에 글자 넣기"))

    def _build_edit_bar(self):
        outer = tk.Frame(self, bg=BG, padx=8)
        outer.pack(fill="x")
        bar = tk.Frame(outer, bg=BG, height=60)
        bar.pack(fill="x", pady=(2, 4))
        self._cells: list[tuple[str, tk.Frame, bool]] = []

        def cell(key, icon, label, cmd, long=None, gap=False, hint=None):
            f, b, lab = self._icon_cell(bar, icon, label, cmd, "gray", kind="small", long_press=long)
            self._descs.setdefault(key, tk.StringVar(value=hint or ""))
            for w in (b, lab):
                w.bind("<Enter>", lambda e, k=key: self._hover_hint(self._descs[k].get()), add="+")
                w.bind("<Leave>", lambda e: self._hover_hint(None), add="+")
            self._rows[key], self._btns[key], self._names[key] = f, b, lab
            self._cells.append((key, f, gap))
            return b

        self._kind_btns = {}
        for i, (k, icon, label, hint) in enumerate(self.KIND_ITEMS):
            self._kind_btns[k] = cell("kind:" + k, icon, label, lambda k=k: self._set_kind(k), gap=False,
                                      hint=hint)
            self._kind_btns[k].set_tint(STAMP_INK, zoom=KIND_ZOOM)  # 도장 종류는 인주색, 도장처럼 조금 크게
        first = True
        for key, icon, label, cmd, long in (
                ("style", "font", "글씨체", self._next_style, self.pop_style),
                ("size", "size", "크기", lambda: self.pop_size(self._btns["size"]), self.pop_size),
                ("frame", "frame", "틀 그림", self.load_frame, self.pop_frame),
                ("tbox", "tbox", "글자 자리", lambda: self.pop_tbox(self._btns["tbox"]), self.pop_tbox),
                ("seal_shape", "seal_shape", "틀 모양", lambda: self._cycle(self.seal_shape, S.SEAL_SHAPES),
                 self.pop_seal_shape),
                ("seal_style", "seal_style", "주문/백문", lambda: self._cycle(self.seal_style, S.SEAL_STYLES), None),
                ("grid", "grid", "칸", lambda: self.pop_grid(self._btns["grid"]), self.pop_grid),
                ("angle", "angle", "각도", lambda: self.pop_angle(self._btns["angle"]), self.pop_angle),
                ("shape", "shape", "모양", lambda: self.pop_shape(self._btns["shape"]), self.pop_shape),
                ("layout", "layout", "배치", lambda: self._cycle(self.layout, S.LAYOUTS), self.pop_layout),
                ("mark", "mark", "맨 위 표시", lambda: self._cycle(self.mark, S.MARKS), self.pop_mark),
                ("order", "order", "읽는 순서", lambda: self._cycle(self.order, S.ORDERS), self.pop_order),
                ("add_in", "add_in", "'인' 붙이기", lambda: self._toggle(self.add_in), None),
                ("border", "border", "테두리", lambda: self.pop_border(self._btns["border"]), self.pop_border),
                ("color", "color", "색", lambda: self._cycle(self.color, list(S.COLORS.values())), self.pop_color),
                ("worn", "worn", "인주 느낌", lambda: self._toggle(self.worn), self.pop_worn)):
            cell(key, icon, label, cmd, long, gap=first)
            first = False
        cell("png", "png", "PNG 저장", self.save_png, self.pop_png, gap=True)
        cell("pdf", "pdf", "PDF 저장", self.save_pdf, self.pop_pdf)
        # B급PDF 보관함: B급PDF와 이어지는 중요한 단추 → 맨 끝에 따로, 인주색 바탕 (B급PDF의 서명·도장과 같게)
        f, b, lab = self._icon_cell(bar, "to_bpdf", "B급PDF에 넣기", self.to_bpdf, "gray", kind="small",
                                    bg=STAMP_BG, fg=STAMP_INK)
        f.configure(padx=7)
        b.set_tint(STAMP_INK)
        self._descs["bpdf"] = tk.StringVar(value="B급PDF 서명·도장 보관함에 넣기 · B급PDF [서명·도장]에서 바로 고릅니다")
        for w in (b, lab):
            w.bind("<Enter>", lambda e: self._hover_hint(self._descs["bpdf"].get()), add="+")
            w.bind("<Leave>", lambda e: self._hover_hint(None), add="+")
        self._rows["bpdf"], self._btns["bpdf"] = f, b
        self._cells.append(("bpdf", f, True))
        self._seps = {key: ttk.Separator(bar, orient="vertical") for key, _f, g in self._cells if g}
        self._edit_bar = bar
        bar.bind("<Configure>", lambda e: self._reflow())
        self.after(50, self._reflow)
        tk.Frame(self, bg="#dcdfe5", height=1).pack(fill="x", padx=8, pady=(0, 4))

    def _reflow(self):
        """창 폭에 맞춰 편집 줄 단추를 놓는다 (넘치면 다음 줄). 이 도장에 없는 설정은 숨긴다."""
        bar = self._edit_bar
        show = set(self.ROWS_BY_KIND.get(self.kind.get(), ()))
        width = max(bar.winfo_width(), 200)
        cells = [(k, f, g) for k, f, g in self._cells
                 if not (k in self.OPT_KEYS and k not in show)]
        for k, f, g in self._cells:
            if (k, f, g) not in cells:
                f.place_forget()
        for s in self._seps.values():
            s.place_forget()
        row_h = max(f.winfo_reqheight() for _k, f, _g in cells) + 4
        x = y = 0
        last_group = None
        for k, f, g in cells:
            group = self._group(k)
            gap = last_group is not None and group != last_group
            last_group = group
            w = f.winfo_reqwidth() + (GAP if gap else 0)
            if x + w > width and x > 0:
                x, y, gap = 0, y + row_h, False
                w = f.winfo_reqwidth()
            f.place(x=x + (GAP if gap else 0), y=y)
            if gap:
                sep = self._seps.get(k) or self._seps.setdefault(k, ttk.Separator(bar, orient="vertical"))
                sep.place(x=x + GAP // 2, y=y + 6, height=row_h - 14)
            x += w
        bar.configure(height=y + row_h)

    OPT_KEYS = ("style", "size", "frame", "tbox", "seal_shape", "seal_style", "grid", "angle", "shape", "layout",
                "mark", "order", "add_in", "border", "color", "worn")

    def _group(self, key):
        if key.startswith("kind:"):
            return "kind"
        if key in self.OPT_KEYS:
            return "opt"
        return "save" if key in ("png", "pdf") else key

    def _hover_hint(self, text):
        """단추에 마우스를 올리면 무엇을 하는지 안내 줄에 보여 준다 (떼면 기본 안내로)."""
        if not hasattr(self, "tool_hint"):
            return
        if text:
            self.tool_hint.configure(text=text, fg="#555")
        else:
            self.tool_hint.configure(text="누르면 바로 바뀌고, 길게 누르면 설정 창", fg=ACCENT)

    def _vars(self):
        self.kind = tk.StringVar(value=S.KIND_NAME)
        self.name = tk.StringVar(value="홍길동")
        self.ring = tk.StringVar(value="○○건축사사무소")
        self.center = tk.StringVar(value="건축사인")
        self.mark = tk.StringVar(value=S.MARK_DOT)
        self.mark_n = tk.IntVar(value=1)
        self.layout = tk.StringVar(value=S.LAYOUT_AUTO)
        self.add_in = tk.BooleanVar(value=True)
        self.order = tk.StringVar(value=S.ORDER_AUTO)
        self.style_var = tk.StringVar(value=S.JEONSEO)
        # 이면지 재활용은 읽기 쉬워야 하므로 글씨체를 이름 도장과 따로 기억한다
        self._is_reuse, self._other_style = False, S.JEONSEO
        self.font_var = tk.StringVar(value=S.BUILTIN)
        self.font_values: list[str] = [S.BUILTIN]
        self.font_tip = ""
        self.size = tk.DoubleVar(value=12.0)
        self.oval = tk.BooleanVar(value=True)
        self.fill = tk.BooleanVar(value=True)
        self.double = tk.BooleanVar(value=False)
        self.inner = tk.BooleanVar(value=True)
        self.border = tk.DoubleVar(value=0.0)
        self.color = tk.StringVar(value=S.COLORS["인주 빨강"])
        self.worn = tk.BooleanVar(value=False)
        self.seed = 7
        self.plate_border = tk.BooleanVar(value=False)
        self.plate_w = tk.DoubleVar(value=S.PLATE_SIZE_MM[0])
        self.plate_h = tk.DoubleVar(value=S.PLATE_SIZE_MM[1])
        self.plate_n = tk.IntVar(value=len(S.PLATE_DEFAULT))
        self.reuse_w = tk.DoubleVar(value=60)
        self.angle = tk.DoubleVar(value=15)
        self.png_dpi = tk.IntVar(value=600)
        self.sq_text = tk.StringVar(value="吉祥如意")
        self.grid = tk.IntVar(value=0)
        self.grid_lines = tk.BooleanVar(value=False)
        self.seal_shape = tk.StringVar(value=S.SEAL_SQUARE)
        self.seal_style = tk.StringVar(value=S.SEAL_RED)
        self.seal_rough = tk.BooleanVar(value=True)
        self.frame_path = tk.StringVar(value="")
        self.fbox = [tk.DoubleVar(value=v) for v in (50.0, 50.0, 62.0, 62.0)]
        self.frame_knock = tk.BooleanVar(value=False)
        self.a4 = tk.BooleanVar(value=False)

    def _entry(self, parent, label, var, width=26):
        row = tk.Frame(parent, bg=BG)
        tk.Label(row, text=label, bg=BG, fg="#333", font=("Malgun Gothic", 9, "bold"), width=9,
                 anchor="w").pack(side="left")
        e = ttk.Entry(row, textvariable=var, width=width, font=("Malgun Gothic", 12))
        e.pack(side="left")
        self._hanja_btn(row, e, label).pack(side="left", padx=(4, 0))
        return row

    def _hanja_btn(self, parent, entry, label):
        """글자 칸 옆 [漢] 단추: 마우스로 한자를 그리거나 음으로 찾아 넣는다."""
        b = tk.Label(parent, text="漢", bg="white", fg=STAMP_INK, font=("Malgun Gothic", 10, "bold"), padx=5,
                     highlightthickness=1, highlightbackground="#c9ccd3", cursor="hand2")
        b.bind("<Button-1>", lambda e: self.open_hanja(entry, label))
        b.bind("<Enter>", lambda e: (b.configure(highlightbackground="#ff8a3d"),
                                     self._hover_hint("한자 넣기 · 마우스로 그리면 닮은 한자를 찾아 줍니다 (음으로도 찾기)")))
        b.bind("<Leave>", lambda e: (b.configure(highlightbackground="#c9ccd3"), self._hover_hint(None)))
        return b

    def open_hanja(self, entry, label=""):
        import hanjapad
        pad = getattr(self, "_hanja_pad", None)
        if pad is None or not pad.winfo_exists():
            pad = self._hanja_pad = hanjapad.HanjaPad(self, entry, bg=BG)
        pad.retarget(entry, label)
        pad.deiconify()
        pad.lift()
        entry.focus_set()
        entry.icursor("end")
        return pad

    def _build_text_inputs(self):
        tf = self.txt_frame
        self.name_row = self._entry(tf, "이름", self.name)
        self.ring_row = self._entry(tf, "바깥 글자", self.ring)
        self.center_row = self._entry(tf, "가운데 글자", self.center)
        self.sq_row = self._entry(tf, "도장 글자", self.sq_text)
        self.sq_tip = tk.Label(tf, bg=BG, fg="#888", font=("Malgun Gothic", 8), justify="left",
                               text="4자 = 2×2, 9자 = 3×3, 16자 = 4×4 칸 · 오른쪽 위부터 세로로 읽습니다\n"
                                    "(가로로 읽으려면 [읽는 순서]) · 漢 단추로 한자를 그려 넣을 수 있습니다")
        self.center_tip = tk.Label(tf, bg=BG, fg="#888", font=("Malgun Gothic", 8),
                                   text="가운데 글자에 / 를 넣으면 줄을 나눕니다 (예: 대표/이사인)")
        self.copy_tip = tk.Label(tf, bg=BG, fg="#555", font=("Malgun Gothic", 9),
                                 text="글자는 '원본대조필'로 정해져 있습니다. 위 줄에서 글씨체와 색만 고르세요.")
        rf = self.reuse_frame = tk.Frame(tf, bg=BG)
        self._slider(rf, "크기", self.reuse_w, *S.REUSE_W_MM, "mm").pack(fill="x", pady=2)
        self._slider(rf, "각도", self.angle, -90, 90, "도").pack(fill="x", pady=2)
        self._build_plate()

    def _slider(self, parent, label, var, lo, hi, unit):
        """밀어서 조절하는 막대 + 숫자 칸."""
        row = tk.Frame(parent, bg=BG)
        tk.Label(row, text=label, bg=BG, fg="#333", font=("Malgun Gothic", 9, "bold"), width=5,
                 anchor="w").pack(side="left")
        sc = tk.Scale(row, from_=lo, to=hi, orient="horizontal", showvalue=False, resolution=1, length=260, bd=0,
                      width=14, sliderlength=22, sliderrelief="flat", bg=ACCENT, activebackground="#3a78c8",
                      troughcolor="#dfe3ea", highlightthickness=0, cursor="hand2", command=lambda v: self._slid(var, v))
        sc.pack(side="left", fill="x", expand=True)
        ttk.Spinbox(row, from_=lo, to=hi, increment=1, width=6, textvariable=var).pack(side="left", padx=(8, 2))
        tk.Label(row, text=unit, bg=BG, fg="#555", font=("Malgun Gothic", 9), width=3, anchor="w").pack(side="left")

        def follow(*_a):  # 숫자 칸·빠른 고르기로 바꾸면 막대도 따라간다
            sc.set(self._num(var, sc.get(), lo, hi))
        var.trace_add("write", follow)
        follow()
        return row

    def _slid(self, var, v):
        if round(self._num(var, 1e9, -1e9, 1e9)) != int(float(v)):
            var.set(int(float(v)))

    @staticmethod
    def _num(var, dflt, lo, hi):
        try:
            return min(hi, max(lo, float(var.get())))
        except Exception:  # 숫자 칸을 지우는 중
            return dflt

    # ------------------------------------------------------------ 명판
    def _build_plate(self):
        f = self.plate_frame = tk.Frame(self.txt_frame, bg=BG)
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x")
        tk.Label(top, image=self.icons.flat_icon("lines", "gray"), bg=BG).pack(side="left")
        tk.Label(top, text="줄 수", bg=BG, fg="#333", font=("Malgun Gothic", 9, "bold")).pack(side="left", padx=(2, 6))
        nb = tk.Frame(top, bg=BG)
        nb.pack(side="left")
        for i in range(1, 9):
            tk.Radiobutton(nb, text=str(i), value=i, variable=self.plate_n, indicatoron=False, width=2,
                           font=("Malgun Gothic", 8), bg="#e7e9ee", selectcolor="#ffd9bf", relief="flat",
                           offrelief="flat", bd=1, cursor="hand2", command=self._plate_rows).pack(side="left", padx=1)
        tk.Label(top, text="줄마다 항목·글자·크기(mm)·정렬", bg=BG, fg="#888", font=("Malgun Gothic", 8)).pack(
            side="left", padx=8)
        hdr = tk.Frame(f, bg=BG)
        hdr.pack(fill="x", pady=(4, 0))
        for t, w in (("항목", 13), ("글자", 34), ("크기", 7), ("정렬", 7)):
            tk.Label(hdr, text=t, bg=BG, fg="#888", font=("Malgun Gothic", 8), width=w, anchor="w").pack(
                side="left", padx=1)
        self.plate_box = tk.Frame(f, bg=BG)
        self.plate_box.pack(fill="x")
        self.plate_vars: list[dict] = []
        defaults = list(S.PLATE_DEFAULT)
        for i in range(8):
            fld, txt, sz, al = defaults[i] if i < len(defaults) else ("직접 입력", "", 3.2, S.ALIGN_LEFT)
            v = {"field": tk.StringVar(value=fld), "text": tk.StringVar(value=txt),
                 "size": tk.DoubleVar(value=sz), "align": tk.StringVar(value=al)}
            row = tk.Frame(self.plate_box, bg=BG)
            cb = ttk.Combobox(row, textvariable=v["field"], values=S.PLATE_FIELDS, state="readonly", width=11)
            cb.pack(side="left", padx=1)
            cb.bind("<<ComboboxSelected>>", lambda e, vv=v: self._plate_field(vv))
            pe = ttk.Entry(row, textvariable=v["text"], width=24)
            pe.pack(side="left", padx=1)
            self._hanja_btn(row, pe, f"명판 {i + 1}째 줄").pack(side="left", padx=(0, 2))
            ttk.Spinbox(row, from_=1.5, to=15, increment=0.2, width=5, textvariable=v["size"],
                        command=self.refresh_preview).pack(side="left", padx=1)
            ttk.Combobox(row, textvariable=v["align"], values=S.ALIGNS, state="readonly", width=6).pack(
                side="left", padx=1)
            v["row"] = row
            for key in ("text", "size", "align"):
                v[key].trace_add("write", lambda *a: self.refresh_preview())
            self.plate_vars.append(v)
        self._plate_rows()
        for v in (self.plate_w, self.plate_h):
            v.trace_add("write", lambda *a: self.refresh_preview())

    PLATE_TEMPLATES = {"사업자등록번호": "등록번호 : ", "상호": "", "대표": "대표 : ", "성명": "성명 : ",
                       "주소": "", "업태·종목": "업태 :    종목 : ", "전화": "전화 : ", "직접 입력": ""}

    def _plate_field(self, v):
        t = v["text"].get().strip()
        if not t or any(t == x.strip() for x in self.PLATE_TEMPLATES.values()):
            v["text"].set(self.PLATE_TEMPLATES.get(v["field"].get(), ""))
        self.refresh_preview()

    def _plate_rows(self):
        try:
            n = max(1, min(8, int(self.plate_n.get())))
        except Exception:
            n = 5
        for i, v in enumerate(self.plate_vars):
            if i < n:
                v["row"].pack(fill="x", pady=1)
            else:
                v["row"].pack_forget()
        self.refresh_preview()

    def _plate_lines(self):
        try:
            n = max(1, min(8, int(self.plate_n.get())))
        except Exception:
            n = 5
        out = []
        for v in self.plate_vars[:n]:
            try:
                sz = float(v["size"].get())
            except Exception:
                sz = 3.2
            out.append((v["text"].get(), sz, v["align"].get()))
        return out

    def _plate_dim(self):
        return self._num(self.plate_w, 65.0, 10, 200), self._num(self.plate_h, 30.0, 5, 150)

    def _reuse(self):
        return self._num(self.reuse_w, 60.0, *S.REUSE_W_MM), self._num(self.angle, 0.0, -90, 90)

    # ------------------------------------------------------------ 상태
    ROWS_BY_KIND = {
        S.KIND_NAME: ("style", "size", "shape", "layout", "border", "color", "worn"),
        S.KIND_ROUND: ("style", "size", "order", "add_in", "border", "color", "worn"),
        S.KIND_OFFICE: ("style", "size", "shape", "mark", "layout", "border", "color", "worn"),
        S.KIND_COPY: ("style", "size", "border", "color", "worn"),
        S.KIND_PLATE: ("style", "size", "shape", "color", "worn"),
        S.KIND_REUSE: ("style", "size", "angle", "border", "color", "worn"),
        S.KIND_SQUARE: ("style", "size", "grid", "order", "shape", "border", "color", "worn"),
        S.KIND_SEAL: ("style", "size", "seal_shape", "seal_style", "grid", "order", "border", "color", "worn"),
        S.KIND_FRAME: ("style", "size", "frame", "tbox", "grid", "order", "color", "worn"),
    }

    def _set_kind(self, k):
        self.kind.set(k)
        self._kind_changed()

    def _kind_changed(self, first=False):
        k = self.kind.get()
        office, rnd = k == S.KIND_OFFICE, k == S.KIND_ROUND
        copy, plate = k == S.KIND_COPY, k == S.KIND_PLATE
        if self._is_reuse != (k == S.KIND_REUSE):
            self._is_reuse = not self._is_reuse
            cur, other = self.style_var.get(), self._other_style
            self._other_style = cur
            self.style_var.set(other)
            self._fill_font_box()
        self.txt_head.configure(text="크기와 각도" if self._is_reuse else "도장 글자")
        for kk, b in self._kind_btns.items():
            b.set_active(kk == k)
        for w in (self.plate_frame, self.reuse_frame, self.copy_tip, self.name_row, self.ring_row, self.center_row,
                  self.center_tip, self.sq_row, self.sq_tip):
            w.pack_forget()
        if k in (S.KIND_SQUARE, S.KIND_SEAL, S.KIND_FRAME):
            self.sq_row.pack(fill="x", pady=2)
            self.sq_tip.pack(anchor="w", padx=(72, 0))
        elif copy:
            self.copy_tip.pack(anchor="w", pady=4)
        elif plate:
            self.plate_frame.pack(fill="x", pady=(2, 0))
        elif k == S.KIND_REUSE:
            self.reuse_frame.pack(fill="x", pady=(2, 0))
        elif office:
            self.ring_row.pack(fill="x", pady=2)
            self.center_row.pack(fill="x", pady=2)
            self.center_tip.pack(anchor="w", padx=(72, 0))
        else:
            self.name_row.pack(fill="x", pady=2)
        if hasattr(self, "_edit_bar"):
            self._reflow()
        if not first:
            cur = self._size()
            if office and cur < 16:
                self.size.set(21.0)
            elif rnd and not (12 <= cur <= 21):
                self.size.set(15.0)
            elif k == S.KIND_NAME and cur > 20:
                self.size.set(12.0)
            elif k == S.KIND_SQUARE and not (10 <= cur <= 40):
                self.size.set(15.0)
            elif k == S.KIND_SEAL and not (6 <= cur <= 40):
                self.size.set(14.0)
            elif k == S.KIND_FRAME and not (8 <= cur <= 60):
                self.size.set(20.0)
        self._refresh_descs()
        self.refresh_preview()

    def _cycle(self, var, values):
        values = list(values)
        cur = var.get()
        i = values.index(cur) if cur in values else -1
        var.set(values[(i + 1) % len(values)])

    @staticmethod
    def _toggle(var):
        var.set(not var.get())

    def _next_style(self):
        self._cycle(self.style_var, S.STYLES)
        self._style_changed()

    def _color_name(self, c=None):
        c = c or self.color.get()
        return next((n for n, v in S.COLORS.items() if v == c), c)

    def _refresh_descs(self):
        d = self._descs
        if not d or not hasattr(self, "_btns"):
            return
        hold = " · 길게 눌러 설정"
        k = self.kind.get()
        f = self._font_info()
        fname = f.name if f else "내장 글꼴"
        d["style"].set(f"{self.style_var.get()} · {fname}{hold}")
        sz = self._size()
        if k == S.KIND_COPY:
            d["size"].set("가로 51 × 세로 11 mm (정해진 크기)")
        elif k == S.KIND_PLATE:
            w, h = self._plate_dim()
            d["size"].set(f"가로 {w:g} × 세로 {h:g} mm")
        elif k == S.KIND_REUSE:
            w, a = self._reuse()
            d["size"].set(f"가로 {w:g} × 세로 {w * S.REUSE_RATIO:.1f} mm")
            d["angle"].set(self._angle_text(a))
        elif k == S.KIND_NAME and self.oval.get():
            d["size"].set(f"{sz:g} × {sz * S.OVAL_RATIO:g} mm (타원)")
        else:
            d["size"].set(f"지름 {sz:g} mm")
        if k == S.KIND_OFFICE:
            shp = ["바깥 두 줄" if self.double.get() else "바깥 한 줄",
                   "구분 원 있음" if self.inner.get() else "구분 원 없음"]
        elif k == S.KIND_PLATE:
            shp = ["사각 테두리 있음" if self.plate_border.get() else "테두리 없음"]
        elif k == S.KIND_SQUARE:
            shp = ["테두리 두 줄" if self.double.get() else "테두리 한 줄"]
        else:
            shp = ["타원형" if self.oval.get() else "원형", "꽉 채우기" if self.fill.get() else "여백 두기"]
        d["shape"].set(" · ".join(shp))
        d["layout"].set(f"{self.layout.get()}{hold}")
        m = self.mark.get()
        mn = "" if m == S.MARK_NONE else (f" {self._mark_n()}" if m == S.MARK_NUM else f" {self._mark_n()}개")
        d["mark"].set(f"{m}{mn}{hold}")
        d["order"].set(f"{self.order.get()}{hold}")
        d["add_in"].set(("켬: 이름 끝에 '인'(한자 이름은 印)" if self.add_in.get() else "끔: 이름만"))
        b = float(self.border.get() or 0)
        d["border"].set(("자동" if b < 0.2 else f"{b:.1f} mm"))
        d["color"].set(f"{self._color_name()}{hold}")
        d["worn"].set(("켬: 실제로 찍은 느낌" if self.worn.get() else "끔: 깨끗한 선") + hold)
        n = len([c for c in self.sq_text.get() if not c.isspace()])
        g = int(self.grid.get() or 0)
        if g:
            gt = f"{g}×{g} 칸"
        else:
            nc, nr = S.square_grid(max(1, n))
            gt = f"자동 ({n}자 → {nr}×{nc})"
        d["grid"].set(gt + (" · 칸 나눔 선" if self.grid_lines.get() else "") + hold)
        d["seal_shape"].set(f"{self.seal_shape.get()}{hold}")
        d["seal_style"].set(f"{self.seal_style.get()} · 누르면 바뀜")
        fp = self.frame_path.get()
        d["frame"].set((f"{Path(fp).name}" if fp else "그림을 아직 안 넣음") + " · 눌러서 불러오기" + hold)
        fx, fy, fw, fh = (self._num(v, 50, 5, 100) for v in self.fbox)
        d["tbox"].set(f"가운데 {fx:g}%, {fy:g}% · 크기 {fw:g}×{fh:g}%" + (" · 흰 글자" if self.frame_knock.get() else ""))
        sb = self._btns.get("seal_style")
        if sb is not None:
            sb.set_active(self.seal_style.get() == S.SEAL_WHITE)
        d["png"].set(f"투명 배경 · {self.png_dpi.get()} DPI{hold}")
        d["pdf"].set(("A4 한 장 가운데에 실제 크기" if self.a4.get() else "도장 크기 그대로") + hold)
        cb = self._btns.get("color")
        if cb is not None:
            cb.set_tint(self.color.get())
        wb = self._btns.get("worn")
        if wb is not None:
            wb.set_active(self.worn.get())
        ab = self._btns.get("add_in")
        if ab is not None:
            ab.set_active(self.add_in.get())

    @staticmethod
    def _angle_text(a):
        return "0도 (반듯하게)" if not a else f"{abs(a):g}도 · 오른쪽 {'위로' if a > 0 else '아래로'}"

    # ---------- 길게 누르면 나오는 설정 창 (B급PDF와 같은 모양) ----------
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
            x = btn.winfo_rootx()  # 단추 바로 아래에 (B급PDF 1.9와 같게)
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
    def _choices(body, var, values, width=6, cols=4, labels=None, command=None):
        """눌러서 고르는 단추 묶음 (드롭다운 대신)."""
        f = tk.Frame(body, bg="white")
        f.pack(anchor="w")
        for i, v in enumerate(values):
            tk.Radiobutton(f, text=str(labels[i] if labels else v), value=v, variable=var, indicatoron=False,
                           width=width, font=("Malgun Gothic", 8), bg="#f0f1f4", selectcolor="#ffd9bf",
                           relief="flat", offrelief="flat", bd=1, padx=2, pady=2, cursor="hand2", command=command
                           ).grid(row=i // cols, column=i % cols, padx=1, pady=1, sticky="ew")
        return f

    @staticmethod
    def _checks(body, items):
        f = tk.Frame(body, bg="white")
        f.pack(anchor="w")
        for text, var in items:
            tk.Checkbutton(f, text=text, variable=var, bg="white", activebackground="white",
                           font=("Malgun Gothic", 9), cursor="hand2").pack(anchor="w")
        return f

    def pop_style(self, btn):
        pop, body, close, place = self._popup(btn, "글씨체와 글꼴")
        self._sub(body, "글씨체")
        self._choices(body, self.style_var, S.STYLES, width=7, cols=4, command=self._style_changed)
        self._sub(body, "쓸 글꼴 (★ = 이 글씨체에 맞는 PC 글꼴)")
        lf = tk.Frame(body, bg="white")
        lf.pack(anchor="w", fill="x")
        lb = tk.Listbox(lf, height=9, width=34, activestyle="none", exportselection=False,
                        font=("Malgun Gothic", 9))
        sb = ttk.Scrollbar(lf, orient="vertical", command=lb.yview)
        lb.configure(yscrollcommand=sb.set)
        lb.pack(side="left")
        sb.pack(side="left", fill="y")
        tip = tk.Label(body, bg="white", fg="#888", font=("Malgun Gothic", 8), wraplength=290, justify="left")
        tip.pack(anchor="w", pady=(4, 0))

        def fill():
            lb.delete(0, "end")
            for v in self.font_values:
                lb.insert("end", v)
            cur = self.font_var.get()
            if cur in self.font_values:
                i = self.font_values.index(cur)
                lb.selection_set(i)
                lb.see(i)
            tip.configure(text=self.font_tip)
        fill()
        self.style_var.trace_add("write", lambda *a: pop.after(10, fill) if pop.winfo_exists() else None)

        def pick(_e=None):
            sel = lb.curselection()
            if sel:
                self.font_var.set(self.font_values[sel[0]])
                self._font_changed()
        lb.bind("<<ListboxSelect>>", pick)
        ttk.Button(body, text="글꼴 파일 추가…", command=lambda: (close(), self.add_font())).pack(anchor="w", pady=(6, 0))
        place()

    def pop_size(self, btn):
        k = self.kind.get()
        pop, body, close, place = self._popup(btn, "크기")
        if k == S.KIND_COPY:
            self._sub(body, "원본대조필은 가로 51 × 세로 11 mm 로 정해져 있습니다.")
        elif k == S.KIND_PLATE:
            self._sub(body, "가로 × 세로 (mm)")
            f = tk.Frame(body, bg="white")
            f.pack(anchor="w")
            ttk.Spinbox(f, from_=10, to=200, increment=1, width=6, textvariable=self.plate_w).pack(side="left")
            tk.Label(f, text=" × ", bg="white").pack(side="left")
            ttk.Spinbox(f, from_=5, to=150, increment=1, width=6, textvariable=self.plate_h).pack(side="left")
            tk.Label(f, text=" mm", bg="white").pack(side="left")
            self._sub(body, "많이 쓰는 크기")
            pv = tk.StringVar(value=f"{self._plate_dim()[0]:g}×{self._plate_dim()[1]:g}")
            vals = ("65×30", "70×35", "80×40", "90×45", "60×25", "100×50")

            def setp():
                w, h = pv.get().split("×")
                self.plate_w.set(float(w))
                self.plate_h.set(float(h))
            self._choices(body, pv, vals, width=7, cols=3, command=setp)
        elif k == S.KIND_REUSE:
            self._sub(body, "가로 (mm) · 세로는 같은 비율로")
            self._choices(body, self.reuse_w, REUSE_SIZES, width=5, cols=3)
        else:
            sizes = (OFFICE_SIZES if k == S.KIND_OFFICE else ROUND_SIZES if k == S.KIND_ROUND else
                     (12.0, 15.0, 18.0, 21.0, 24.0, 30.0) if k in (S.KIND_SQUARE, S.KIND_SEAL, S.KIND_FRAME) else NAME_SIZES)
            self._sub(body, "지름 (mm)" + (" · 세로는 1.5배 (타원)" if k == S.KIND_NAME and self.oval.get() else ""))
            f = tk.Frame(body, bg="white")
            f.pack(anchor="w")
            ttk.Spinbox(f, from_=6, to=60, increment=0.5, width=7, textvariable=self.size).pack(side="left")
            tk.Label(f, text=" mm", bg="white").pack(side="left")
            self._sub(body, "많이 쓰는 크기")
            self._choices(body, self.size, sizes, width=5, cols=5, labels=[f"{s:g}" for s in sizes])
        place()

    def pop_angle(self, btn):
        pop, body, close, place = self._popup(btn, "각도")
        self._sub(body, "+ 는 오른쪽 위로, − 는 오른쪽 아래로")
        self._choices(body, self.angle, REUSE_ANGLES, width=5, cols=4, labels=[f"{a}도" for a in REUSE_ANGLES])
        place()

    def pop_shape(self, btn):
        k = self.kind.get()
        pop, body, close, place = self._popup(btn, "모양")
        if k == S.KIND_OFFICE:
            self._checks(body, (("바깥 테두리 두 줄", self.double), ("가운데 구분 원", self.inner)))
        elif k == S.KIND_PLATE:
            self._checks(body, (("사각 테두리 넣기", self.plate_border),))
        elif k == S.KIND_SQUARE:
            self._checks(body, (("안쪽 테두리 한 줄 더", self.double),))
        else:
            self._checks(body, (("타원형 (세로로 길게)", self.oval), ("테두리에 꽉 채우기", self.fill)))
        place()

    def pop_grid(self, btn):
        pop, body, close, place = self._popup(btn, "칸 나누기")
        self._sub(body, "칸 수 (자동 = 글자 수에 맞춰: 4자 2×2, 9자 3×3, 16자 4×4)")
        self._choices(body, self.grid, (0, 2, 3, 4, 5), width=6, cols=5, labels=("자동", "2×2", "3×3", "4×4", "5×5"))
        self._sub(body, "선")
        self._checks(body, (("칸 사이에 나눔 선 넣기", self.grid_lines),))
        place()

    def pop_seal_shape(self, btn):
        pop, body, close, place = self._popup(btn, "서예 도장 틀")
        self._sub(body, "틀 모양")
        self._choices(body, self.seal_shape, S.SEAL_SHAPES, width=7, cols=4)
        self._sub(body, "글자")
        self._choices(body, self.seal_style, S.SEAL_STYLES, width=26, cols=1)
        self._sub(body, "느낌")
        self._checks(body, (("돌 도장처럼 거친 가장자리", self.seal_rough),))
        tk.Label(body, text="자연석 모양은 [다시 찍기]를 누를 때마다 바뀝니다", bg="white", fg="#999",
                 font=("Malgun Gothic", 8)).pack(anchor="w", pady=(4, 0))
        place()

    def load_frame(self):
        init = self.cfg.get("last_dir") or str(Path.home() / "Desktop")
        p = filedialog.askopenfilename(title="도장틀 그림 고르기", initialdir=init,
                                       filetypes=[("그림 파일", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"),
                                                  ("모든 파일", "*.*")])
        if not p:
            return
        try:
            if S.frame_image(p) is None:
                raise ValueError("그림을 읽지 못했습니다")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"도장틀 그림을 불러오지 못했습니다.\n{e}")
            return
        self.cfg["last_dir"] = str(Path(p).parent)
        self.frame_path.set(p)
        self.status.configure(text=f"도장틀을 불러왔습니다: {Path(p).name} · [글자 자리]로 글자 위치와 크기를 맞추세요")

    def pop_frame(self, btn):
        pop, body, close, place = self._popup(btn, "내 도장틀")
        self._sub(body, "도장틀 그림 (PNG·JPG). 흰 바탕은 빼고 진한 곳·색 있는 곳을 도장으로 씁니다.")
        ttk.Button(body, text="그림 불러오기…", command=lambda: (close(), self.load_frame())).pack(anchor="w")
        self._sub(body, "글자")
        self._checks(body, (("속이 꽉 찬 틀: 글자를 비워 흰 글자로", self.frame_knock),
                            ("돌 도장처럼 거친 가장자리", self.seal_rough)))
        place()

    def pop_tbox(self, btn):
        pop, body, close, place = self._popup(btn, "글자 자리 (틀 안에서 %)")
        for label, var, lo, hi in (("가로 위치", self.fbox[0], 0, 100), ("세로 위치", self.fbox[1], 0, 100),
                                   ("너비", self.fbox[2], 5, 100), ("높이", self.fbox[3], 5, 100)):
            row = tk.Frame(body, bg="white")
            row.pack(fill="x", pady=1)
            tk.Label(row, text=label, bg="white", width=7, anchor="w", font=("Malgun Gothic", 9)).pack(side="left")
            tk.Scale(row, from_=lo, to=hi, orient="horizontal", variable=var, showvalue=True, resolution=1,
                     length=220, bg="white", highlightthickness=0, bd=0, sliderlength=18, troughcolor="#dfe3ea",
                     font=("Malgun Gothic", 7)).pack(side="left")
        ttk.Button(body, text="가운데로 되돌리기",
                   command=lambda: [v.set(d) for v, d in zip(self.fbox, (50, 50, 62, 62))]).pack(anchor="w", pady=(6, 0))
        self._checks(body, (("글자를 비워 흰 글자로 (꽉 찬 틀)", self.frame_knock),))
        place()

    def pop_layout(self, btn):
        pop, body, close, place = self._popup(btn, "글자 배치")
        self._choices(body, self.layout, S.LAYOUTS, width=20, cols=1)
        place()

    def pop_order(self, btn):
        pop, body, close, place = self._popup(btn, "읽는 순서")
        self._choices(body, self.order, S.ORDERS, width=26, cols=1)
        place()

    def pop_mark(self, btn):
        pop, body, close, place = self._popup(btn, "맨 위 표시 (상호 앞)")
        self._choices(body, self.mark, S.MARKS, width=6, cols=4)
        self._sub(body, "개수 · 숫자 (1~9)")
        self._choices(body, self.mark_n, list(range(1, 10)), width=2, cols=9)
        place()

    def pop_border(self, btn):
        pop, body, close, place = self._popup(btn, "테두리 굵기")
        bv = tk.StringVar(value="자동" if float(self.border.get() or 0) < 0.2 else f"{float(self.border.get()):.1f}")
        vals = ("자동", "0.3", "0.5", "0.8", "1.0", "1.2", "1.5", "2.0")

        def setb():
            self.border.set(0.0 if bv.get() == "자동" else float(bv.get()))
        self._choices(body, bv, vals, width=4, cols=4, command=setb)
        self._sub(body, "직접 조절 (mm)")
        ttk.Scale(body, from_=0.0, to=2.0, variable=self.border, length=200).pack(anchor="w")
        place()

    def pop_color(self, btn):
        pop, body, close, place = self._popup(btn, "색")
        f = tk.Frame(body, bg="white")
        f.pack(anchor="w")
        for i, (nm, c) in enumerate(S.COLORS.items()):
            cell = tk.Frame(f, bg="white")
            cell.grid(row=0, column=i, padx=4)
            sw = tk.Label(cell, bg=c, width=4, height=2, cursor="hand2", highlightthickness=2,
                          highlightbackground=ACCENT if self.color.get() == c else "#dddddd")
            sw.pack()
            tk.Label(cell, text=nm, bg="white", font=("Malgun Gothic", 8)).pack()
            sw.bind("<Button-1>", lambda e, c=c: (self.color.set(c), close()))
        place()

    def pop_worn(self, btn):
        pop, body, close, place = self._popup(btn, "인주 느낌")
        wv = tk.StringVar(value="켬" if self.worn.get() else "끔")
        self._choices(body, wv, ("끔", "켬"), width=10, cols=2, labels=("깨끗한 선", "찍은 느낌"),
                      command=lambda: self.worn.set(wv.get() == "켬"))
        self._sub(body, "번진 모양을 바꾸고 싶으면")
        ttk.Button(body, text="다시 찍기", command=self._reseed).pack(anchor="w")
        place()

    def pop_png(self, btn):
        pop, body, close, place = self._popup(btn, "PNG 저장 설정")
        self._sub(body, "해상도 (DPI) · 높을수록 선명, 파일이 큼")
        self._choices(body, self.png_dpi, (300, 600, 1200), width=6, cols=3)
        place()

    def pop_pdf(self, btn):
        pop, body, close, place = self._popup(btn, "PDF 저장 설정")
        av = tk.StringVar(value="a4" if self.a4.get() else "stamp")
        self._choices(body, av, ("stamp", "a4"), width=28, cols=1,
                      labels=("도장 크기 그대로", "A4 한 장 가운데에 실제 크기 (인쇄해서 확인용)"),
                      command=lambda: self.a4.set(av.get() == "a4"))
        place()

    def _style_changed(self):
        self._fill_font_box()
        self.refresh_preview()

    def _font_changed(self):
        self.cfg.setdefault(self._font_key(), {})[self.style_var.get()] = self.font_var.get()
        self.refresh_preview()

    def _reseed(self):
        self.seed += 1
        self.worn.set(True)
        self.refresh_preview()

    def _size(self) -> float:
        try:
            v = float(self.size.get())
        except Exception:
            v = 12.0
        return min(60.0, max(6.0, v))

    def spec(self) -> S.StampSpec:
        f = self._font_info()
        center = self.center.get().replace("/", "\n")
        b = float(self.border.get() or 0)
        k = self.kind.get()
        sq = k in (S.KIND_SQUARE, S.KIND_SEAL, S.KIND_FRAME)
        return S.StampSpec(
            kind=k, name=self.sq_text.get() if sq else self.name.get(), ring_text=self.ring.get(), center_text=center,
            style=self.style_var.get(), font_path=f.path if f else "", font_index=f.index if f else 0,
            size_mm=self._size(), oval=self.oval.get(), fill_border=self.fill.get(), layout=self.layout.get(),
            border_mm=round(b, 2) if b >= 0.2 else 0.0, double_ring=self.double.get(), inner_ring=self.inner.get(), color=self.color.get(),
            worn=self.worn.get(), seed=self.seed, mark=self.mark.get(), mark_n=self._mark_n(), add_in=self.add_in.get(), order=self.order.get(),
            plate_lines=self._plate_lines(), plate_w=self._plate_dim()[0], plate_h=self._plate_dim()[1],
            plate_border=self.plate_border.get(), reuse_w=self._reuse()[0], angle=self._reuse()[1],
            grid=int(self.grid.get() or 0), grid_lines=self.grid_lines.get(), seal_shape=self.seal_shape.get(),
            seal_style=self.seal_style.get(), seal_rough=self.seal_rough.get(), frame_path=self.frame_path.get(),
            frame_box=tuple(self._num(v, d, 5, 100) for v, d in zip(self.fbox, (50, 50, 62, 62))),
            frame_knock=self.frame_knock.get())

    def _mark_n(self) -> int:
        try:
            return max(1, min(9, int(self.mark_n.get())))
        except Exception:
            return 1

    def _font_info(self) -> fontscan.FontInfo | None:
        name = self.font_var.get()
        if not name or name.startswith(S.BUILTIN):
            return None
        for f in self.fonts:
            if f.name == name.lstrip("★ ").strip():
                return f
        return None

    # ------------------------------------------------------------ 글꼴
    def _scan_fonts(self):
        try:
            fonts = fontscan.scan()
        except Exception:
            fonts = []
        self.q.put(("fonts", fonts))

    def _font_key(self):
        return "font_by_style_reuse" if self._is_reuse else "font_by_style"

    def _fill_font_box(self):
        style = self.style_var.get()
        match = [f for f in self.fonts if f.style_hint == style]
        others = [f for f in self.fonts if f.style_hint != style]
        values = [f"{S.BUILTIN} ({style} 느낌)"] + [f"★ {f.name}" for f in match] + [f.name for f in others]
        self.font_values = values
        want = self.cfg.get(self._font_key(), {}).get(style)
        if want and want in values:
            self.font_var.set(want)
        elif match and not self._is_reuse:
            self.font_var.set(f"★ {match[0].name}")
        else:
            self.font_var.set(values[0])
        if match:
            self.font_tip = (f"PC에서 {style} 글꼴 {len(match)}개를 찾았습니다 (★ 표시). "
                                         f"다른 글꼴도 목록에서 고를 수 있습니다.")
        elif self.fonts:
            self.font_tip = (f"PC에 {style} 글꼴이 없어 내장 무료 글꼴로 {style} 느낌을 냅니다. "
                                         f"{style} 글꼴 파일(ttf·otf)이 있으면 [글꼴 파일 추가]로 넣으세요.")

    def add_font(self):
        p = filedialog.askopenfilename(title="글꼴 파일 고르기",
                                       filetypes=[("글꼴 파일", "*.ttf *.otf *.ttc"), ("모든 파일", "*.*")])
        if not p:
            return
        try:
            infos = fontscan.add_font_file(p)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"글꼴을 추가하지 못했습니다.\n{e}")
            return
        names = {f.name for f in self.fonts}
        for f in infos:
            if f.name not in names:
                self.fonts.append(f)
        self.fonts.sort(key=lambda x: x.name)
        style = infos[0].style_hint or self.style_var.get()
        self.style_var.set(style)
        self._fill_font_box()
        label = f"★ {infos[0].name}" if infos[0].style_hint == style else infos[0].name
        self.font_var.set(label)
        self._font_changed()
        self.status.configure(text=f"글꼴을 추가했습니다: {infos[0].name}")

    # ------------------------------------------------------------ 미리보기
    def refresh_preview(self):
        if not self._after:  # 막대를 미는 동안에도 계속 따라 그린다
            self._after = self.after(120, self._draw_preview)

    def _draw_preview(self):
        self._after = None
        sp = self.spec()
        try:
            w_mm, h_mm = S.stamp_size_mm(sp)
            wide = sp.kind in (S.KIND_COPY, S.KIND_PLATE) or (h_mm < w_mm * 0.6)
            bw, bh = PREVIEW + 20, (int((PREVIEW + 20) * 0.62) if wide else PREVIEW + 20)
            ppm = min((bw - 40) / w_mm, (bh - 40) / h_mm)
            im = S.render(sp, ppm)
        except Exception as e:  # noqa: BLE001
            self.status.configure(text=f"미리보기 오류: {e}")
            return
        bg = Image.new("RGB", (bw, bh), "white")
        bg.paste(im, ((bg.width - im.width) // 2, (bg.height - im.height) // 2), im)
        self._ph = ImageTk.PhotoImage(bg)
        self.prev.configure(image=self._ph)
        if sp.kind == S.KIND_REUSE:  # 커서 실제 크기로는 다 못 보여 준다: A4에 찍은 모습으로
            sbg = Image.new("RGB", (84, 119), "#b9bec8")
            sbg.paste("white", (1, 1, 83, 118))
            sm = S.render(sp, 84 / 210)
            sbg.paste(sm, ((84 - sm.width) // 2, (119 - sm.height) // 2), sm)
        else:  # 화면에서 대략 실제 크기 (96dpi 기준)
            sm = S.render(sp, 96 / 25.4 * 1.0)
            sbg = Image.new("RGB", (sm.width + 6, sm.height + 6), BG)
            sbg.paste(sm, (3, 3), sm)
        self.small_lbl.configure(text="A4에 찍으면" if sp.kind == S.KIND_REUSE else "실제 크기 느낌")
        self._small_ph = ImageTk.PhotoImage(sbg)
        self.small.configure(image=self._small_ph)
        f = self._font_info()
        fname = f.name if f else f"내장 글꼴({sp.style} 느낌)"
        shape = "타원" if sp.oval and sp.kind == S.KIND_NAME else "원형"
        dim = f"{sp.size_mm:g} × {sp.size_mm * S.OVAL_RATIO:g} mm" if shape == "타원" else f"지름 {sp.size_mm:g} mm"
        if sp.kind == S.KIND_COPY:
            shape, dim = "사각", "51 × 11 mm"
        if sp.kind == S.KIND_PLATE:
            shape, dim = "사각", f"{sp.plate_w:g} × {sp.plate_h:g} mm"
        if sp.kind == S.KIND_REUSE:
            shape, dim = "사각", f"{sp.reuse_w:g} × {sp.reuse_w * S.REUSE_RATIO:.1f} mm · {self._angle_text(sp.angle)}"
        if sp.kind in (S.KIND_SQUARE, S.KIND_SEAL, S.KIND_FRAME):
            w_mm, h_mm = S.stamp_size_mm(sp)
            shape = {S.KIND_SQUARE: "사각", S.KIND_SEAL: sp.seal_shape, S.KIND_FRAME: "내 틀"}[sp.kind]
            dim = f"{w_mm:g} × {h_mm:.1f} mm"
        self.real_lbl.configure(text=f"미리보기 · {sp.kind} · {shape} {dim} · {sp.style} · {fname}")

    # ------------------------------------------------------------ 저장
    def _label(self) -> str:
        sp = self.spec()
        if sp.kind == S.KIND_PLATE:
            t = next((ln[0] for ln, v in zip(sp.plate_lines, self.plate_vars) if v["field"].get() == "상호"),
                     "명판")
        else:
            t = sp.name if sp.kind in (S.KIND_NAME, S.KIND_ROUND) else S.COPY_TEXT if sp.kind == S.KIND_COPY else (
                S.REUSE_TEXT if sp.kind == S.KIND_REUSE else
                sp.ring_text or sp.center_text)
        t = "".join(ch for ch in t if ch not in '\\/:*?"<>|\n').strip() or "도장"
        return f"{t}_{sp.style}"

    def _ask_path(self, ext: str, kind: str):
        init = self.cfg.get("last_dir") or str(Path.home() / "Desktop")
        p = filedialog.asksaveasfilename(title=f"{kind} 저장", defaultextension=ext, initialdir=init,
                                         initialfile=f"{self._label()}{ext}",
                                         filetypes=[(kind, f"*{ext}")])
        if p:
            self.cfg["last_dir"] = str(Path(p).parent)
        return p

    def save_png(self):
        p = self._ask_path(".png", "PNG 그림")
        if not p:
            return
        try:
            S.save_png(self.spec(), p, dpi=int(self.png_dpi.get() or 600))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"저장하지 못했습니다.\n{e}")
            return
        self._saved(p, f"투명 배경 PNG ({int(self.png_dpi.get() or 600)}dpi, 실제 크기)")

    def save_pdf(self):
        p = self._ask_path(".pdf", "PDF 파일")
        if not p:
            return
        try:
            S.save_pdf(self.spec(), p, dpi=1200, a4=self.a4.get())
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"저장하지 못했습니다.\n{e}")
            return
        self._saved(p, "A4 PDF (실제 크기)" if self.a4.get() else "도장 크기 PDF")

    def _saved(self, p, what):
        self.status.configure(text=f"저장했습니다: {p}")
        if messagebox.askyesno(APP_NAME, f"{what}로 저장했습니다.\n{p}\n\n저장한 폴더를 열까요?"):
            self._open_folder(Path(p).parent)

    def to_bpdf(self):
        try:
            out = S.save_to_bpdf(self.spec(), self._label())
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"보관함에 넣지 못했습니다.\n{e}")
            return
        self.status.configure(text=f"B급PDF 보관함에 넣었습니다: {out.name}")
        messagebox.showinfo(APP_NAME, "B급PDF의 서명·도장 보관함에 넣었습니다.\n\n"
                                      "B급PDF에서 [서명·도장] 단추를 누르면 바로 고를 수 있습니다.\n"
                                      f"({out})")

    @staticmethod
    def _open_folder(path: Path):
        try:
            if os.name == "nt":
                os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception:
            pass

    # ------------------------------------------------------------ 설정
    def _load_cfg(self):
        c = self.cfg
        for key, var in (("kind", self.kind), ("style", self.style_var), ("name", self.name),
                         ("ring", self.ring), ("center", self.center), ("color", self.color),
                         ("layout", self.layout), ("order", self.order),
                         ("mark", self.mark)):
            if c.get(key):
                var.set(c[key])
        for key, var in (("oval2", self.oval), ("double2", self.double), ("inner2", self.inner), ("fill", self.fill),
                         ("add_in", self.add_in)):
            if key in c:
                var.set(bool(c[key]))
        if c.get("png_dpi") in (300, 600, 1200):
            self.png_dpi.set(int(c["png_dpi"]))
        if "a4" in c:
            self.a4.set(bool(c["a4"]))
        for key, var in (("sq_text", self.sq_text), ("seal_shape", self.seal_shape), ("seal_style", self.seal_style),
                         ("frame_path", self.frame_path)):
            if c.get(key):
                var.set(c[key])
        for key, var in (("grid_lines", self.grid_lines), ("seal_rough", self.seal_rough),
                         ("frame_knock", self.frame_knock)):
            if key in c:
                var.set(bool(c[key]))
        if c.get("grid") in (0, 2, 3, 4, 5):
            self.grid.set(int(c["grid"]))
        if isinstance(c.get("fbox"), list) and len(c["fbox"]) == 4:
            for var, v in zip(self.fbox, c["fbox"]):
                var.set(f"{v:g}")
        if c.get("mark_n"):
            self.mark_n.set(int(c["mark_n"]))
        if c.get("size"):
            try:
                self.size.set(float(c["size"]))
            except Exception:
                pass
        if isinstance(c.get("reuse"), list) and len(c["reuse"]) == 2:
            for var, v in zip((self.reuse_w, self.angle), c["reuse"]):
                var.set(f"{v:g}")  # 80.0 이 아니라 80 으로 보이게
        self._other_style = c.get("reuse_style") or self._other_style
        pl = c.get("plate")
        if isinstance(pl, dict):
            try:
                self.plate_n.set(int(pl.get("n", 5)))
                self.plate_w.set(float(pl.get("w", 65)))
                self.plate_h.set(float(pl.get("h", 30)))
                self.plate_border.set(bool(pl.get("border", False)))
                for v, row in zip(self.plate_vars, pl.get("rows", [])):
                    v["field"].set(row[0]); v["text"].set(row[1]); v["size"].set(float(row[2])); v["align"].set(row[3])
                self._plate_rows()
            except Exception:
                pass
        self._kind_changed(first=True)
        self._fill_font_box()

    def _close(self):
        sp = self.spec()
        mine, reuse = (self._other_style, sp.style) if self._is_reuse else (sp.style, self._other_style)
        self.cfg.update(kind=sp.kind, style=mine, reuse_style=reuse, name=self.name.get(), ring=self.ring.get(),
                        center=self.center.get(), color=sp.color, layout=sp.layout, oval=sp.oval,
                        double2=sp.double_ring, inner2=sp.inner_ring, fill=sp.fill_border, add_in=sp.add_in, order=sp.order, mark=sp.mark, mark_n=sp.mark_n, size=sp.size_mm,
                        png_dpi=int(self.png_dpi.get() or 600), a4=bool(self.a4.get()), reuse=list(self._reuse()),
                        sq_text=self.sq_text.get(), grid=sp.grid, grid_lines=sp.grid_lines, seal_shape=sp.seal_shape,
                        seal_style=sp.seal_style, seal_rough=sp.seal_rough, frame_path=sp.frame_path,
                        fbox=list(sp.frame_box), frame_knock=sp.frame_knock)
        try:
            self.cfg["plate"] = {"n": int(self.plate_n.get()), "w": self._plate_dim()[0], "h": self._plate_dim()[1],
                                 "border": bool(self.plate_border.get()),
                                 "rows": [[v["field"].get(), v["text"].get(), float(v["size"].get()), v["align"].get()]
                                          for v in self.plate_vars]}
        except Exception:
            pass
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
                messagebox.showinfo(APP_NAME, f"지금 최신 버전(v{APP_VERSION})을 쓰고 있습니다.")
            return
        notes = f"\n\n바뀐 점:\n{rel.notes[:600]}" if rel.notes else ""
        if not messagebox.askyesno(APP_NAME, f"새 버전 v{rel.version}이 나왔습니다. (지금 v{APP_VERSION}){notes}\n\n"
                                             "지금 업데이트할까요? 받은 뒤 프로그램이 잠시 닫혔다가 다시 열립니다."):
            return
        self.upd_btn.configure(state="disabled")

        def run():
            try:
                path = updater.download(rel, lambda d, t: self.q.put(
                    ("status", f"새 버전 받는 중… {d / 1048576:.1f}MB")))
                self.q.put(("upd_ready", path))
            except Exception as e:  # noqa: BLE001
                self.q.put(("error", f"업데이트를 받지 못했습니다.\n\n{e}"))
        threading.Thread(target=run, daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "fonts":
                    self.fonts = msg[1]
                    self._fill_font_box()
                    self.refresh_preview()
                elif kind == "upd_found":
                    self._on_update_found(msg[1], msg[2])
                elif kind == "upd_err":
                    self.upd_btn.configure(state="normal")
                    if msg[2] and messagebox.askyesno(APP_NAME, f"{msg[1]}\n\n다운로드 페이지를 열까요?"):
                        import webbrowser
                        webbrowser.open(updater.PAGE_URL)
                elif kind == "upd_ready":
                    try:
                        updater.run_installer(msg[1])
                        self.after(300, self._close)
                    except Exception as e:  # noqa: BLE001
                        messagebox.showerror(APP_NAME, f"설치 프로그램을 실행하지 못했습니다.\n{e}")
                elif kind == "status":
                    self.status.configure(text=msg[1])
                elif kind == "error":
                    self.upd_btn.configure(state="normal")
                    messagebox.showerror(APP_NAME, msg[1])
        except queue.Empty:
            pass
        self.after(80, self._poll)


# ---------------------------------------------------------------- 자체 점검 (빌드 확인용)
def _selftest(out_file: str) -> None:
    lines = []
    try:
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="stamp_"))
        png = pdf = 0
        for st in S.STYLES:
            for sp in (S.StampSpec(kind=S.KIND_NAME, name="홍길동", style=st),
                       S.StampSpec(kind=S.KIND_ROUND, name="김철수", style=st, size_mm=15),
                       S.StampSpec(kind=S.KIND_COPY, style=st),
                       S.StampSpec(kind=S.KIND_PLATE, style=st, plate_border=True),
                       S.StampSpec(kind=S.KIND_OFFICE, ring_text="아크랩건축사사무소", center_text="건축사인",
                                   style=st, size_mm=21, worn=True)):
                p = S.save_png(sp, tmp / f"{st}_{sp.kind}.png")
                im = Image.open(p)
                if im.getchannel("A").getbbox():
                    png += 1
                q = S.save_pdf(sp, tmp / f"{st}_{sp.kind}.pdf")
                if q.stat().st_size > 1000 and q.read_bytes()[:5] == b"%PDF-":
                    pdf += 1
        fonts = fontscan.scan(use_cache=False)
        lines.append(f"styles={len(S.STYLES)} png={png} pdf={pdf} fonts={len(fonts)}")
        app = App()
        app.update()
        app._draw_preview()
        app.kind.set(S.KIND_OFFICE)
        app._kind_changed()
        app._draw_preview()
        lines.append(f"ui=ok preview={app._ph is not None}")
        import hanjarec
        pad = app.open_hanja(app._hanja_test_entry() if hasattr(app, "_hanja_test_entry") else app.name_row.winfo_children()[1])
        pad.strokes = [[(40, 130), (220, 130)]]  # 一
        pad.recognize()
        lines.append(f"hanja={'一' in pad._hits[:5]} reading={hanjarec.by_reading('철')[:2] != []}")
        app.destroy()
    except Exception:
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
        except Exception:
            pass
    App().mainloop()


if __name__ == "__main__":
    main()
