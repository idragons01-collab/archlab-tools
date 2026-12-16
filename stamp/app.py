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

import fontscan
import stampcore as S
import updater

APP_NAME = "B급stamp"
APP_VERSION = "1.4.1"
FONT_UI = ("Malgun Gothic", 10)
PREVIEW = 380

NAME_SIZES = (10.5, 12.0, 13.5, 15.0, 18.0)
OFFICE_SIZES = (18.0, 21.0, 24.0, 27.0)
ROUND_SIZES = (12.0, 13.5, 15.0, 18.0, 21.0)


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
        try:
            self.iconbitmap(str(S.resource_dir() / "app.ico"))
        except Exception:
            pass
        k = max(1.0, self.winfo_fpixels("1i") / 96)
        sh = self.winfo_screenheight() - 80
        self.geometry(f"{int(1000 * k)}x{min(int(790 * k), sh)}")
        self.minsize(int(920 * k), min(int(760 * k), sh))
        self.configure(bg="#f4f5f7")
        self.q: queue.Queue = queue.Queue()
        self.fonts: list[fontscan.FontInfo] = []
        self.cfg = load_settings()
        self._ph = None
        self._after = None
        self._style()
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
        for el in ("TLabel", "TRadiobutton", "TCheckbutton", "TButton", "TLabelframe.Label", "TCombobox"):
            st.configure(el, font=FONT_UI)
        st.configure("Head.TLabel", font=("Malgun Gothic", 15, "bold"), background="#f4f5f7")
        st.configure("Sub.TLabel", font=("Malgun Gothic", 9), foreground="#666", background="#f4f5f7")
        st.configure("Big.TButton", font=("Malgun Gothic", 11, "bold"), padding=(10, 8))
        st.configure("TFrame", background="#f4f5f7")
        st.configure("Card.TFrame", background="white")
        st.configure("TLabelframe", background="#f4f5f7")
        st.configure("TLabelframe.Label", background="#f4f5f7", foreground="#333")
        st.configure("TRadiobutton", background="#f4f5f7")
        st.configure("TCheckbutton", background="#f4f5f7")
        st.configure("TLabel", background="#f4f5f7")

    def _build(self):
        top = ttk.Frame(self, padding=(14, 10, 14, 4))
        top.pack(fill="x")
        ttk.Label(top, text="B급stamp", style="Head.TLabel").pack(side="left")
        ttk.Label(top, text="도장 만들기 · 막도장, 원형 도장, 사무소 도장, 원본대조필을 PNG·PDF로", style="Sub.TLabel").pack(
            side="left", padx=12, pady=(6, 0))
        self.upd_btn = ttk.Button(top, text="업데이트 확인", command=lambda: self.check_update(True))
        self.upd_btn.pack(side="right")
        ttk.Label(top, text=f"v{APP_VERSION}", style="Sub.TLabel").pack(side="right", padx=8)

        body = ttk.Frame(self, padding=(14, 4, 14, 10))
        body.pack(fill="both", expand=True)
        louter = ttk.Frame(body)
        louter.pack(side="left", fill="y")
        self.lcanvas = tk.Canvas(louter, highlightthickness=0, bg="#f4f5f7", width=470)
        lsb = ttk.Scrollbar(louter, orient="vertical", command=self.lcanvas.yview)
        self.lcanvas.configure(yscrollcommand=lsb.set)
        self.lcanvas.pack(side="left", fill="y")
        lsb.pack(side="left", fill="y")
        left = ttk.Frame(self.lcanvas)
        self.lcanvas.create_window((0, 0), window=left, anchor="nw")

        def _fit(_e=None):
            self.lcanvas.configure(scrollregion=self.lcanvas.bbox("all"), width=left.winfo_reqwidth())
        left.bind("<Configure>", _fit)

        def _wheel(e):
            if left.winfo_reqheight() > self.lcanvas.winfo_height():
                self.lcanvas.yview_scroll(int(-e.delta / 120) or (-1 if getattr(e, "num", 0) == 4 else 1), "units")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.lcanvas.bind_all(seq, lambda e: _wheel(e) if str(e.widget).startswith(str(self.lcanvas)) else None)
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))

        # 종류
        self.kind = tk.StringVar(value=S.KIND_NAME)
        lf = ttk.LabelFrame(left, text=" 1. 도장 종류 ", padding=8)
        lf.pack(fill="x")
        for i, (k, tip) in enumerate(((S.KIND_NAME, "목도장, 이름만"), (S.KIND_ROUND, "이름 + 인, 네 글자"),
                                      (S.KIND_OFFICE, "상호 + 가운데 글자"), (S.KIND_COPY, "51×11mm 스탬프"),
                                      (S.KIND_PLATE, "사업자 정보 여러 줄"))):
            r = ttk.Frame(lf)
            r.grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 30), pady=(0, 4))
            ttk.Radiobutton(r, text=k, value=k, variable=self.kind, command=self._kind_changed).pack(anchor="w")
            ttk.Label(r, text=tip, style="Sub.TLabel").pack(anchor="w", padx=(20, 0))

        # 글자
        self.txt_frame = ttk.LabelFrame(left, text=" 2. 도장 글자 ", padding=8)
        self.txt_frame.pack(fill="x", pady=(8, 0))
        self.name = tk.StringVar(value="홍길동")
        self.ring = tk.StringVar(value="○○건축사사무소")
        self.center = tk.StringVar(value="건축사인")
        self.name_row = ttk.Frame(self.txt_frame)
        ttk.Label(self.name_row, text="이름", width=9).pack(side="left")
        ttk.Entry(self.name_row, textvariable=self.name, width=22, font=("Malgun Gothic", 12)).pack(side="left")
        self.ring_row = ttk.Frame(self.txt_frame)
        ttk.Label(self.ring_row, text="바깥 글자", width=9).pack(side="left")
        ttk.Entry(self.ring_row, textvariable=self.ring, width=22, font=("Malgun Gothic", 12)).pack(side="left")
        self.center_row = ttk.Frame(self.txt_frame)
        ttk.Label(self.center_row, text="가운데 글자", width=9).pack(side="left")
        ttk.Entry(self.center_row, textvariable=self.center, width=22, font=("Malgun Gothic", 12)).pack(side="left")
        self.mark = tk.StringVar(value=S.MARK_DOT)
        self.mark_n = tk.IntVar(value=1)
        self.mark_row = ttk.Frame(self.txt_frame)
        ttk.Label(self.mark_row, text="맨 위 표시", width=9).pack(side="left")
        ttk.Combobox(self.mark_row, textvariable=self.mark, values=S.MARKS, state="readonly",
                     width=8).pack(side="left")
        self.mark_n_lbl = ttk.Label(self.mark_row, text="개수")
        self.mark_n_lbl.pack(side="left", padx=(10, 4))
        ttk.Spinbox(self.mark_row, from_=1, to=9, increment=1, textvariable=self.mark_n, width=4,
                    state="readonly", command=self.refresh_preview).pack(side="left")
        ttk.Label(self.mark_row, text="(1~9)", style="Sub.TLabel").pack(side="left", padx=4)
        self._build_plate()
        self.copy_tip = ttk.Label(self.txt_frame, text="글자는 '원본대조필'로 정해져 있습니다. 글씨체와 색만 고르세요.")
        self.center_tip = ttk.Label(self.txt_frame, style="Sub.TLabel",
                                    text="가운데 글자에 / 를 넣으면 줄을 나눕니다 (예: 대표/이사인)")
        self.layout = tk.StringVar(value=S.LAYOUT_AUTO)
        self.layout_row = ttk.Frame(self.txt_frame)
        ttk.Label(self.layout_row, text="글자 배치", width=9).pack(side="left")
        ttk.Combobox(self.layout_row, textvariable=self.layout, values=S.LAYOUTS, state="readonly",
                     width=22).pack(side="left")
        self.add_in = tk.BooleanVar(value=True)
        self.order = tk.StringVar(value=S.ORDER_AUTO)
        self.round_row = ttk.Frame(self.txt_frame)
        ttk.Label(self.round_row, text="읽는 순서", width=9).pack(side="left")
        ttk.Combobox(self.round_row, textvariable=self.order, values=S.ORDERS, state="readonly",
                     width=26).pack(side="left")
        self.round_row2 = ttk.Frame(self.txt_frame)
        ttk.Checkbutton(self.round_row2, text="이름 끝에 '인' 붙이기 (한자 이름이면 印)", variable=self.add_in,
                        command=self.refresh_preview).pack(side="left", padx=(66, 0))

        # 글씨체
        lf = ttk.LabelFrame(left, text=" 3. 글씨체 ", padding=8)
        lf.pack(fill="x", pady=(8, 0))
        self.style_var = tk.StringVar(value=S.JEONSEO)
        r = ttk.Frame(lf)
        r.pack(fill="x")
        for s_ in S.STYLES:
            ttk.Radiobutton(r, text=s_, value=s_, variable=self.style_var,
                            command=self._style_changed).pack(side="left", padx=(0, 10))
        r = ttk.Frame(lf)
        r.pack(fill="x", pady=(6, 0))
        ttk.Label(r, text="쓸 글꼴").pack(side="left")
        self.font_var = tk.StringVar(value=S.BUILTIN)
        self.font_box = ttk.Combobox(r, textvariable=self.font_var, state="readonly", width=26)
        self.font_box.pack(side="left", padx=6)
        self.font_box.bind("<<ComboboxSelected>>", lambda e: self._font_changed())
        ttk.Button(r, text="글꼴 파일 추가", command=self.add_font).pack(side="left")
        self.font_tip = ttk.Label(lf, style="Sub.TLabel", text="PC 글꼴을 찾는 중…", wraplength=420,
                                  justify="left")
        self.font_tip.pack(anchor="w", pady=(4, 0))

        # 크기·모양
        lf = ttk.LabelFrame(left, text=" 4. 크기·모양·색 ", padding=8)
        lf.pack(fill="x", pady=(8, 0))
        r = ttk.Frame(lf)
        r.pack(fill="x")
        self.size_lbl = ttk.Label(r, text="지름(mm)")
        self.size_lbl.pack(side="left")
        self.size = tk.DoubleVar(value=12.0)
        self.size_spin = ttk.Spinbox(r, from_=6, to=60, increment=0.5, textvariable=self.size, width=6,
                                     command=self.refresh_preview)
        self.size_spin.pack(side="left", padx=6)
        self.size_fixed = ttk.Label(r, text="가로 51 × 세로 11 mm (정해진 크기)")
        self.size_btns = ttk.Frame(r)
        self.size_btns.pack(side="left")
        ps = self.plate_size = ttk.Frame(r)
        ttk.Label(ps, text="가로").pack(side="left")
        ttk.Spinbox(ps, from_=10, to=200, increment=1, width=6, textvariable=self.plate_w,
                    command=self.refresh_preview).pack(side="left", padx=4)
        ttk.Label(ps, text="× 세로").pack(side="left")
        ttk.Spinbox(ps, from_=5, to=150, increment=1, width=6, textvariable=self.plate_h,
                    command=self.refresh_preview).pack(side="left", padx=4)
        ttk.Label(ps, text="mm").pack(side="left")
        ttk.Button(ps, text="65×30", width=6, command=lambda: (self.plate_w.set(65), self.plate_h.set(30))).pack(
            side="left", padx=6)
        r = ttk.Frame(lf)
        r.pack(fill="x", pady=(6, 0))
        self.plate_border_chk = ttk.Checkbutton(r, text="사각 테두리 넣기", variable=self.plate_border,
                                                command=self.refresh_preview)
        self.oval = tk.BooleanVar(value=True)
        self.oval_chk = ttk.Checkbutton(r, text="타원형 (세로로 길게)", variable=self.oval, command=self.refresh_preview)
        self.fill = tk.BooleanVar(value=True)
        self.fill_chk = ttk.Checkbutton(r, text="테두리에 꽉 채우기", variable=self.fill, command=self.refresh_preview)

        self.double = tk.BooleanVar(value=False)
        self.double_chk = ttk.Checkbutton(r, text="바깥 테두리 두 줄", variable=self.double,
                                          command=self.refresh_preview)
        self.inner = tk.BooleanVar(value=True)
        self.inner_chk = ttk.Checkbutton(r, text="가운데 구분 원", variable=self.inner,
                                         command=self.refresh_preview)

        r = ttk.Frame(lf)
        r.pack(fill="x", pady=(6, 0))
        ttk.Label(r, text="테두리 굵기").pack(side="left")
        self.border = tk.DoubleVar(value=0.0)
        ttk.Scale(r, from_=0.0, to=2.0, variable=self.border, length=150,
                  command=lambda v: self.refresh_preview()).pack(side="left", padx=6)
        self.border_lbl = ttk.Label(r, text="자동", style="Sub.TLabel", width=8)
        self.border_lbl.pack(side="left")
        ttk.Button(r, text="자동", width=5, command=lambda: (self.border.set(0), self.refresh_preview())).pack(
            side="left")
        r = ttk.Frame(lf)
        r.pack(fill="x", pady=(6, 0))
        ttk.Label(r, text="색").pack(side="left")
        self.color = tk.StringVar(value=S.COLORS["인주 빨강"])
        for nm, c in S.COLORS.items():
            ttk.Radiobutton(r, text=nm, value=c, variable=self.color, command=self.refresh_preview).pack(
                side="left", padx=(6, 0))
        r = ttk.Frame(lf)
        r.pack(fill="x", pady=(6, 0))
        self.worn = tk.BooleanVar(value=False)
        ttk.Checkbutton(r, text="실제로 찍은 느낌 (인주 번짐)", variable=self.worn,
                        command=self.refresh_preview).pack(side="left")
        self.seed = 7
        ttk.Button(r, text="다시 찍기", command=self._reseed).pack(side="left", padx=8)

        # 미리보기
        card = tk.Frame(right, bg="white", highlightthickness=1, highlightbackground="#d5d8de")
        card.pack(fill="both", expand=True)
        self.prev = tk.Label(card, bg="white")
        self.prev.pack(expand=True)
        self.real_lbl = ttk.Label(right, style="Sub.TLabel", text="")
        self.real_lbl.pack(anchor="w", pady=(4, 0))
        real = tk.Frame(right, bg="#f4f5f7")
        real.pack(fill="x")
        ttk.Label(real, text="실제 크기 느낌:", style="Sub.TLabel").pack(side="left")
        self.small = tk.Label(real, bg="#f4f5f7")
        self.small.pack(side="left", padx=6)
        self._small_ph = None

        # 저장 단추
        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(10, 0))
        ttk.Button(bar, text="PNG 그림 저장", style="Big.TButton", command=self.save_png).pack(
            side="left", fill="x", expand=True)
        ttk.Button(bar, text="PDF 저장", style="Big.TButton", command=self.save_pdf).pack(
            side="left", fill="x", expand=True, padx=6)
        ttk.Button(bar, text="BPDF 보관함에 넣기", style="Big.TButton", command=self.to_bpdf).pack(
            side="left", fill="x", expand=True)
        bar2 = ttk.Frame(right)
        bar2.pack(fill="x", pady=(6, 0))
        self.a4 = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar2, text="PDF를 A4 한 장 가운데에 실제 크기로 (인쇄해서 크기 확인용)",
                        variable=self.a4).pack(side="left")
        self.status = ttk.Label(self, style="Sub.TLabel", text="", padding=(14, 0, 14, 8))
        self.status.pack(fill="x")

        self.mark.trace_add("write", lambda *a: self.mark_n_lbl.configure(
            text="숫자" if self.mark.get() == S.MARK_NUM else "개수"))
        for v in (self.name, self.ring, self.center, self.layout, self.size, self.mark, self.mark_n):
            v.trace_add("write", lambda *a: self.refresh_preview())
        self._kind_changed(first=True)

    # ------------------------------------------------------------ 명판
    def _build_plate(self):
        f = self.plate_frame = ttk.Frame(self.txt_frame)
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text="줄 수").pack(side="left")
        self.plate_n = tk.IntVar(value=len(S.PLATE_DEFAULT))
        ttk.Spinbox(top, from_=1, to=8, increment=1, width=4, textvariable=self.plate_n, state="readonly",
                    command=self._plate_rows).pack(side="left", padx=6)
        ttk.Label(top, text="줄마다 항목, 글자, 크기(mm), 정렬을 고르세요", style="Sub.TLabel").pack(side="left", padx=6)
        hdr = ttk.Frame(f)
        hdr.pack(fill="x", pady=(6, 0))
        for t, w in (("항목", 14), ("글자", 30), ("크기", 7), ("정렬", 7)):
            ttk.Label(hdr, text=t, style="Sub.TLabel", width=w).pack(side="left", padx=1)
        self.plate_box = ttk.Frame(f)
        self.plate_box.pack(fill="x")
        self.plate_vars: list[dict] = []
        defaults = list(S.PLATE_DEFAULT)
        for i in range(8):
            fld, txt, sz, al = defaults[i] if i < len(defaults) else ("직접 입력", "", 3.2, S.ALIGN_LEFT)
            v = {"field": tk.StringVar(value=fld), "text": tk.StringVar(value=txt),
                 "size": tk.DoubleVar(value=sz), "align": tk.StringVar(value=al)}
            row = ttk.Frame(self.plate_box)
            cb = ttk.Combobox(row, textvariable=v["field"], values=S.PLATE_FIELDS, state="readonly", width=11)
            cb.pack(side="left", padx=1)
            cb.bind("<<ComboboxSelected>>", lambda e, vv=v: self._plate_field(vv))
            ttk.Entry(row, textvariable=v["text"], width=24).pack(side="left", padx=1)
            ttk.Spinbox(row, from_=1.5, to=15, increment=0.2, width=5, textvariable=v["size"],
                        command=self.refresh_preview).pack(side="left", padx=1)
            ttk.Combobox(row, textvariable=v["align"], values=S.ALIGNS, state="readonly", width=6).pack(
                side="left", padx=1)
            v["row"] = row
            for key in ("text", "size", "align"):
                v[key].trace_add("write", lambda *a: self.refresh_preview())
            self.plate_vars.append(v)
        self._plate_rows()
        self.plate_border = tk.BooleanVar(value=False)
        self.plate_w = tk.DoubleVar(value=S.PLATE_SIZE_MM[0])
        self.plate_h = tk.DoubleVar(value=S.PLATE_SIZE_MM[1])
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
        def num(var, dflt, lo, hi):
            try:
                return min(hi, max(lo, float(var.get())))
            except Exception:
                return dflt
        return num(self.plate_w, 65.0, 10, 200), num(self.plate_h, 30.0, 5, 150)

    # ------------------------------------------------------------ 상태
    def _kind_changed(self, first=False):
        office = self.kind.get() == S.KIND_OFFICE
        rnd = self.kind.get() == S.KIND_ROUND
        copy = self.kind.get() == S.KIND_COPY
        plate = self.kind.get() == S.KIND_PLATE
        for w in (self.plate_frame, self.plate_size, self.plate_border_chk, self.mark_row, self.copy_tip, self.size_fixed, self.size_spin, self.size_btns, self.name_row, self.ring_row, self.center_row, self.center_tip, self.layout_row,
                  self.round_row, self.round_row2, self.oval_chk, self.fill_chk, self.double_chk, self.inner_chk):
            w.pack_forget()
        self.size_lbl.configure(text="크기" if (copy or plate) else "지름(mm)")
        if copy:
            self.copy_tip.pack(anchor="w", pady=4)
            self.size_fixed.pack(side="left", padx=6)
        elif plate:
            self.plate_size.pack(side="left", padx=6)
            self.plate_border_chk.pack(side="left")
        else:
            self.size_spin.pack(side="left", padx=6)
            self.size_btns.pack(side="left")
        if copy:
            pass
        elif plate:
            self.plate_frame.pack(fill="x")
        elif rnd:
            self.name_row.pack(fill="x", pady=2)
            self.round_row2.pack(fill="x", pady=2)
            self.round_row.pack(fill="x", pady=(4, 0))
        elif office:
            self.ring_row.pack(fill="x", pady=2)
            self.center_row.pack(fill="x", pady=2)
            self.center_tip.pack(anchor="w")
            self.mark_row.pack(fill="x", pady=(4, 0))
            self.layout_row.pack(fill="x", pady=(4, 0))
            self.oval_chk.pack_forget()
            self.fill_chk.pack_forget()
            self.double_chk.pack(side="left")
            self.inner_chk.pack(side="left", padx=(12, 0))

        else:
            self.name_row.pack(fill="x", pady=2)
            self.layout_row.pack(fill="x", pady=(4, 0))
            self.double_chk.pack_forget()
            self.inner_chk.pack_forget()
            self.oval_chk.pack(side="left")
            self.fill_chk.pack(side="left", padx=(12, 0))

        for w in self.size_btns.winfo_children():
            w.destroy()
        sizes = OFFICE_SIZES if office else ROUND_SIZES if rnd else NAME_SIZES
        for s_ in sizes:
            ttk.Button(self.size_btns, text=f"{s_:g}", width=4,
                       command=lambda v=s_: self.size.set(v)).pack(side="left", padx=1)
        if not first:
            cur = self._size()
            if office and cur < 16:
                self.size.set(21.0)
            elif rnd and not (12 <= cur <= 21):
                self.size.set(15.0)
            elif not office and not rnd and cur > 20:
                self.size.set(12.0)
        self.refresh_preview()

    def _style_changed(self):
        self._fill_font_box()
        self.refresh_preview()

    def _font_changed(self):
        self.cfg.setdefault("font_by_style", {})[self.style_var.get()] = self.font_var.get()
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
        return S.StampSpec(
            kind=self.kind.get(), name=self.name.get(), ring_text=self.ring.get(), center_text=center,
            style=self.style_var.get(), font_path=f.path if f else "", font_index=f.index if f else 0,
            size_mm=self._size(), oval=self.oval.get(), fill_border=self.fill.get(), layout=self.layout.get(),
            border_mm=round(b, 2) if b >= 0.2 else 0.0, double_ring=self.double.get(), inner_ring=self.inner.get(), color=self.color.get(),
            worn=self.worn.get(), seed=self.seed, mark=self.mark.get(), mark_n=self._mark_n(), add_in=self.add_in.get(), order=self.order.get(),
            plate_lines=self._plate_lines(), plate_w=self._plate_dim()[0], plate_h=self._plate_dim()[1],
            plate_border=self.plate_border.get())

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

    def _fill_font_box(self):
        style = self.style_var.get()
        match = [f for f in self.fonts if f.style_hint == style]
        others = [f for f in self.fonts if f.style_hint != style]
        values = [f"{S.BUILTIN} ({style} 느낌)"] + [f"★ {f.name}" for f in match] + [f.name for f in others]
        self.font_box.configure(values=values, height=20)
        want = self.cfg.get("font_by_style", {}).get(style)
        if want and want in values:
            self.font_var.set(want)
        elif match:
            self.font_var.set(f"★ {match[0].name}")
        else:
            self.font_var.set(values[0])
        if match:
            self.font_tip.configure(text=f"PC에서 {style} 글꼴 {len(match)}개를 찾았습니다 (★ 표시). "
                                         f"다른 글꼴도 목록에서 고를 수 있습니다.")
        elif self.fonts:
            self.font_tip.configure(text=f"PC에 {style} 글꼴이 없어 내장 무료 글꼴로 {style} 느낌을 냅니다. "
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
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(120, self._draw_preview)

    def _draw_preview(self):
        self._after = None
        b = float(self.border.get() or 0)
        self.border_lbl.configure(text="자동" if b < 0.2 else f"{b:.1f} mm")
        sp = self.spec()
        try:
            h_mm = sp.size_mm * (S.OVAL_RATIO if sp.oval and sp.kind == S.KIND_NAME else 1)
            w_mm = S.COPY_SIZE_MM[0] if sp.kind == S.KIND_COPY else sp.size_mm
            if sp.kind == S.KIND_COPY:
                h_mm = S.COPY_SIZE_MM[1]
            if sp.kind == S.KIND_PLATE:
                w_mm, h_mm = sp.plate_w, sp.plate_h
            ppm = (PREVIEW - 20) / max(w_mm, h_mm)
            im = S.render(sp, ppm)
        except Exception as e:  # noqa: BLE001
            self.status.configure(text=f"미리보기 오류: {e}")
            return
        bg = Image.new("RGB", (PREVIEW + 20, PREVIEW + 20), "white")
        bg.paste(im, ((bg.width - im.width) // 2, (bg.height - im.height) // 2), im)
        self._ph = ImageTk.PhotoImage(bg)
        self.prev.configure(image=self._ph)
        # 화면에서 대략 실제 크기 (96dpi 기준)
        sm = S.render(sp, 96 / 25.4 * 1.0)
        sbg = Image.new("RGB", (sm.width + 6, sm.height + 6), "#f4f5f7")
        sbg.paste(sm, (3, 3), sm)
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
        self.real_lbl.configure(text=f"{sp.kind} · {shape} {dim} · {sp.style} · {fname}")

    # ------------------------------------------------------------ 저장
    def _label(self) -> str:
        sp = self.spec()
        if sp.kind == S.KIND_PLATE:
            t = next((ln[0] for ln, v in zip(sp.plate_lines, self.plate_vars) if v["field"].get() == "상호"),
                     "명판")
        else:
            t = sp.name if sp.kind in (S.KIND_NAME, S.KIND_ROUND) else S.COPY_TEXT if sp.kind == S.KIND_COPY else (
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
            S.save_png(self.spec(), p, dpi=600)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"저장하지 못했습니다.\n{e}")
            return
        self._saved(p, "투명 배경 PNG (600dpi, 실제 크기)")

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
        self.status.configure(text=f"BPDF 편집기 보관함에 넣었습니다: {out.name}")
        messagebox.showinfo(APP_NAME, "BPDF 편집기의 서명·도장 보관함에 넣었습니다.\n\n"
                                      "BPDF 편집기에서 [서명·도장] 단추를 누르면 바로 고를 수 있습니다.\n"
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
        if c.get("mark_n"):
            self.mark_n.set(int(c["mark_n"]))
        if c.get("size"):
            try:
                self.size.set(float(c["size"]))
            except Exception:
                pass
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
        self.cfg.update(kind=sp.kind, style=sp.style, name=self.name.get(), ring=self.ring.get(),
                        center=self.center.get(), color=sp.color, layout=sp.layout, oval=sp.oval,
                        double2=sp.double_ring, inner2=sp.inner_ring, fill=sp.fill_border, add_in=sp.add_in, order=sp.order, mark=sp.mark, mark_n=sp.mark_n, size=sp.size_mm)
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
