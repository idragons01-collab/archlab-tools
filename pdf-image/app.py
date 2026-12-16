"""PDF·이미지 변환기 - 윈도우용 데스크톱 프로그램.

화면 구성
  왼쪽   : 열린 파일 목록, 페이지 썸네일
  가운데 : 선택한 페이지 크게 미리보기
  오른쪽 : 기능 단추 (이미지로 저장, PDF 추출·분리, 합치기)
"""
from __future__ import annotations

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

import converter as cv
import updater

APP_NAME = "PDF·이미지 변환기"
APP_VERSION = "1.2.0"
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
    """열린 파일 하나 (PDF 또는 이미지)."""

    def __init__(self, path: str, password: str | None = None):
        self.path = Path(path)
        self.password = password
        self.is_pdf = cv.is_pdf(path)
        self.pdf = None
        self.frames: list[Image.Image] = []
        if self.is_pdf:
            self.pdf = cv.open_pdf(path, password)
            with cv.PDFIUM_LOCK:
                self.count = len(self.pdf)
        else:
            self.frames = cv._load_frames(self.path)
            self.count = len(self.frames)

    def page_size(self, idx: int) -> tuple[float, float]:
        if self.is_pdf:
            with cv.PDFIUM_LOCK:
                return tuple(self.pdf[idx].get_size())  # pt
        im = self.frames[idx]
        return float(im.width), float(im.height)

    def render(self, idx: int, max_w: int, max_h: int) -> Image.Image:
        w, h = self.page_size(idx)
        ratio = min(max_w / w, max_h / h)
        if self.is_pdf:
            with cv.PDFIUM_LOCK:
                page = self.pdf[idx]
                img = page.render(scale=ratio, fill_color=(255, 255, 255, 255)).to_pil()
                page.close()
            return img
        im = cv._to_rgb(self.frames[idx])
        return im.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.LANCZOS)

    def close(self):
        if self.pdf is not None:
            with cv.PDFIUM_LOCK:
                self.pdf.close()
            self.pdf = None

    @property
    def kind(self):
        return "PDF" if self.is_pdf else "이미지"


class App(_BaseTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        self.geometry("1280x800")
        self.minsize(1000, 620)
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
        self.preview_img = None
        self._preview_job = None
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.action_buttons: list[ttk.Button] = []

        self._build_toolbar()
        self._build_body()
        self._build_statusbar()
        self._bind_keys()
        if HAS_DND:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._on_drop)
        self._build_thumbs()
        self._update_info()
        self.after(100, self._poll)

    # ================= 화면 만들기 =================
    def _build_toolbar(self):
        bar = ttk.Frame(self, padding=(8, 6))
        bar.pack(fill="x")
        ttk.Button(bar, text="📂 파일 열기", command=self.open_files).pack(side="left")
        ttk.Button(bar, text="📁 폴더 열기", command=self.open_folder).pack(side="left", padx=4)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(bar, text="◀ 이전", command=lambda: self.goto(self.cur_page - 1)).pack(side="left")
        self.page_var = tk.StringVar(value="")
        ent = ttk.Entry(bar, textvariable=self.page_var, width=5, justify="center")
        ent.pack(side="left", padx=4)
        ent.bind("<Return>", self._on_page_entry)
        self.page_total = ttk.Label(bar, text="/ 0")
        self.page_total.pack(side="left")
        ttk.Button(bar, text="다음 ▶", command=lambda: self.goto(self.cur_page + 1)).pack(side="left", padx=4)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(bar, text="－", width=3, command=lambda: self.set_zoom(self.zoom / 1.25)).pack(side="left")
        self.zoom_lbl = ttk.Label(bar, text="맞춤", width=6, anchor="center")
        self.zoom_lbl.pack(side="left")
        ttk.Button(bar, text="＋", width=3, command=lambda: self.set_zoom(self.zoom * 1.25)).pack(side="left")
        ttk.Button(bar, text="화면 맞춤", command=lambda: self.set_zoom(1.0)).pack(side="left", padx=4)
        self.upd_btn = ttk.Button(bar, text="업데이트 확인", command=lambda: self.check_update(manual=True))
        self.upd_btn.pack(side="right")
        ttk.Label(bar, text=f"v{APP_VERSION}", style="Sub.TLabel").pack(side="right", padx=6)
        hint = "파일을 창에 끌어다 놓아도 열립니다" if HAS_DND else ""
        ttk.Label(bar, text=hint, style="Sub.TLabel").pack(side="right", padx=10)

    def _build_body(self):
        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=8)

        # ---- 왼쪽: 파일 목록 + 썸네일 ----
        left = ttk.Frame(pw)
        pw.add(left, weight=0)
        ttk.Label(left, text="열린 파일", style="Head.TLabel").pack(anchor="w")
        flf = ttk.Frame(left)
        flf.pack(fill="x")
        self.file_lb = tk.Listbox(flf, height=7, width=30, selectmode="extended", activestyle="none",
                                  exportselection=False)
        fsb = ttk.Scrollbar(flf, orient="vertical", command=self.file_lb.yview)
        self.file_lb.configure(yscrollcommand=fsb.set)
        self.file_lb.pack(side="left", fill="x", expand=True)
        fsb.pack(side="left", fill="y")
        self.file_lb.bind("<<ListboxSelect>>", self._on_file_select)
        fb = ttk.Frame(left)
        fb.pack(fill="x", pady=(3, 6))
        for t, c in [("▲", lambda: self.move_file(-1)), ("▼", lambda: self.move_file(1)),
                     ("닫기", self.close_selected_files), ("모두 닫기", self.close_all)]:
            ttk.Button(fb, text=t, command=c, width=(3 if len(t) == 1 else 8)).pack(side="left", padx=(0, 2))

        ttk.Label(left, text="페이지  (클릭 · Ctrl/Shift로 여러 쪽)", style="Head.TLabel").pack(anchor="w")
        tf = ttk.Frame(left)
        tf.pack(fill="both", expand=True)
        self.thumb_cv = tk.Canvas(tf, width=THUMB_W + 40, bg="#e9ecf1", highlightthickness=0)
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
        self.prev_title = ttk.Label(mid, text="미리보기", style="Head.TLabel")
        self.prev_title.pack(anchor="w")
        pf = ttk.Frame(mid)
        pf.pack(fill="both", expand=True)
        self.prev_cv = tk.Canvas(pf, bg="#5b6270", highlightthickness=0)
        vsb = ttk.Scrollbar(pf, orient="vertical", command=self.prev_cv.yview)
        hsb = ttk.Scrollbar(pf, orient="horizontal", command=self.prev_cv.xview)
        self.prev_cv.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.prev_cv.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        pf.rowconfigure(0, weight=1)
        pf.columnconfigure(0, weight=1)
        self.prev_cv.bind("<Configure>", lambda e: self._schedule_preview())
        self.prev_cv.bind("<MouseWheel>", self._on_preview_wheel)
        self.prev_cv.bind("<Button-4>", lambda e: self.goto(self.cur_page - 1))
        self.prev_cv.bind("<Button-5>", lambda e: self.goto(self.cur_page + 1))
        self.prev_cv.bind("<ButtonPress-1>", lambda e: self.prev_cv.scan_mark(e.x, e.y))
        self.prev_cv.bind("<B1-Motion>", lambda e: self.prev_cv.scan_dragto(e.x, e.y, gain=1))

        # ---- 오른쪽: 기능 ----
        right = ttk.Frame(pw, width=350)
        pw.add(right, weight=0)
        self._build_actions(right)

    def _act_btn(self, parent, text, cmd):
        b = ttk.Button(parent, text=text, style="Act.TButton", command=cmd)
        b.pack(fill="x", pady=2)
        self.action_buttons.append(b)
        return b

    def _build_actions(self, root):
        # 화면이 낮은 노트북에서도 모든 단추가 보이도록 세로 스크롤
        holder = tk.Canvas(root, highlightthickness=0, width=340)
        vsb = ttk.Scrollbar(root, orient="vertical", command=holder.yview)
        holder.configure(yscrollcommand=vsb.set)
        holder.pack(side="left", fill="both", expand=True)
        r = ttk.Frame(holder, padding=(8, 0, 4, 8))
        win = holder.create_window(0, 0, window=r, anchor="nw")

        def on_conf(_e=None):
            holder.configure(scrollregion=(0, 0, r.winfo_reqwidth(), r.winfo_reqheight()))
            holder.itemconfigure(win, width=holder.winfo_width())
            need = r.winfo_reqheight() > holder.winfo_height()
            if need and not vsb.winfo_ismapped():
                vsb.pack(side="left", fill="y")
            elif not need and vsb.winfo_ismapped():
                vsb.pack_forget()
                holder.yview_moveto(0)
        r.bind("<Configure>", on_conf)
        holder.bind("<Configure>", on_conf)
        holder.bind_all("<MouseWheel>", lambda e: self._right_wheel(e, holder), add="+")

        # ① 페이지 선택
        sel = ttk.LabelFrame(r, text=" ① 페이지 선택 ", padding=8)
        sel.pack(fill="x")
        self.info_lbl = ttk.Label(sel, text="", wraplength=300, justify="left")
        self.info_lbl.pack(anchor="w")
        self.sel_lbl = ttk.Label(sel, text="", wraplength=300, justify="left", foreground=ACCENT)
        self.sel_lbl.pack(anchor="w", pady=(2, 4))
        row = ttk.Frame(sel)
        row.pack(fill="x")
        ttk.Button(row, text="전체 선택", command=self.select_all).pack(side="left", expand=True, fill="x")
        ttk.Button(row, text="선택 해제", command=self.select_none).pack(side="left", expand=True, fill="x", padx=2)
        ttk.Button(row, text="홀/짝", command=self.select_odd_even).pack(side="left", expand=True, fill="x")
        row2 = ttk.Frame(sel)
        row2.pack(fill="x", pady=(4, 0))
        ttk.Label(row2, text="범위").pack(side="left")
        self.range_var = tk.StringVar()
        e = ttk.Entry(row2, textvariable=self.range_var, width=14)
        e.pack(side="left", padx=4, fill="x", expand=True)
        e.bind("<Return>", lambda ev: self.select_range())
        ttk.Button(row2, text="적용", command=self.select_range, width=5).pack(side="left")
        ttk.Label(sel, text="예) 1-3, 5, 8-", style="Sub.TLabel").pack(anchor="w")

        # ② 이미지로 저장
        img = ttk.LabelFrame(r, text=" ② 이미지로 저장 ", padding=8)
        img.pack(fill="x", pady=(8, 0))
        row = ttk.Frame(img)
        row.pack(fill="x")
        ttk.Label(row, text="형식").pack(side="left")
        self.fmt_var = tk.StringVar(value="PNG")
        ttk.Combobox(row, textvariable=self.fmt_var, values=["PNG", "JPG", "TIFF", "BMP"], width=6,
                     state="readonly").pack(side="left", padx=(4, 10))
        ttk.Label(row, text="DPI").pack(side="left")
        self.dpi_var = tk.StringVar(value="200")
        ttk.Combobox(row, textvariable=self.dpi_var, values=["72", "150", "200", "300", "400", "600"],
                     width=5).pack(side="left", padx=(4, 10))
        ttk.Label(row, text="품질").pack(side="left")
        self.q_var = tk.StringVar(value="92")
        ttk.Spinbox(row, from_=50, to=100, textvariable=self.q_var, width=4).pack(side="left", padx=4)
        self._act_btn(img, "🖼  선택 페이지 → 이미지", lambda: self.do_images(False))
        self._act_btn(img, "🖼  전체 페이지 → 이미지", lambda: self.do_images(True))
        ttk.Label(img, text="도면 출력용은 300 DPI 이상 권장", style="Sub.TLabel").pack(anchor="w")

        # ③ PDF 추출·분리
        ext = ttk.LabelFrame(r, text=" ③ PDF 추출·분리 ", padding=8)
        ext.pack(fill="x", pady=(8, 0))
        self._act_btn(ext, "📄  선택 페이지 → PDF 하나로 추출", self.do_extract)
        self._act_btn(ext, "✂  선택 페이지 → 한 쪽씩 PDF 분리", self.do_split_each)
        row = ttk.Frame(ext)
        row.pack(fill="x", pady=(2, 0))
        self.n_var = tk.StringVar(value="2")
        ttk.Spinbox(row, from_=1, to=999, textvariable=self.n_var, width=4).pack(side="left")
        ttk.Label(row, text="쪽마다").pack(side="left", padx=(4, 6))
        b = ttk.Button(row, text="✂ 전체를 나누기", style="Act.TButton", command=self.do_split_every)
        b.pack(side="left", fill="x", expand=True)
        self.action_buttons.append(b)

        # ④ 합치기 / PDF 만들기
        mg = ttk.LabelFrame(r, text=" ④ 합치기 · PDF 만들기 ", padding=8)
        mg.pack(fill="x", pady=(8, 0))
        row = ttk.Frame(mg)
        row.pack(fill="x")
        ttk.Label(row, text="용지").pack(side="left")
        self.paper_var = tk.StringVar(value="원본 크기")
        ttk.Combobox(row, textvariable=self.paper_var, values=list(cv.PAPER_SIZES_MM), width=8,
                     state="readonly").pack(side="left", padx=(4, 6))
        self.orient_var = tk.StringVar(value="자동")
        ttk.Combobox(row, textvariable=self.orient_var, values=["자동", "세로", "가로"], width=4,
                     state="readonly").pack(side="left", padx=(0, 6))
        ttk.Label(row, text="여백").pack(side="left")
        self.margin_var = tk.StringVar(value="0")
        ttk.Spinbox(row, from_=0, to=50, textvariable=self.margin_var, width=3).pack(side="left", padx=2)
        ttk.Label(row, text="mm").pack(side="left")
        self._act_btn(mg, "🔗  열린 파일 합치기 → PDF 하나", self.do_merge)
        ttk.Label(mg, text="'열린 파일' 순서대로 합칩니다(▲▼로 순서 변경). 목록에서 여러 개를 "
                           "골라 두면 고른 것만 합칩니다. 용지 설정은 이미지에만 적용.",
                  style="Sub.TLabel", wraplength=300, justify="left").pack(anchor="w")

        # 저장 위치
        out = ttk.LabelFrame(r, text=" 저장 위치 ", padding=8)
        out.pack(fill="x", pady=(8, 0))
        self.out_mode = tk.StringVar(value="same")
        row = ttk.Frame(out)
        row.pack(fill="x")
        ttk.Radiobutton(row, text="원본과 같은 폴더", variable=self.out_mode, value="same").pack(side="left")
        ttk.Radiobutton(row, text="지정 폴더", variable=self.out_mode, value="custom").pack(side="left", padx=(8, 0))
        ttk.Button(row, text="선택…", width=6, command=self.pick_out_dir).pack(side="right")
        self.out_dir = tk.StringVar(value="")
        ttk.Label(out, textvariable=self.out_dir, style="Sub.TLabel", wraplength=300).pack(anchor="w")
        self.sub_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(out, text="여러 파일이 나올 때 하위 폴더 만들기", variable=self.sub_var).pack(anchor="w")

    def _right_wheel(self, e, holder):
        # 오른쪽 기능 영역 위에서 휠을 돌리면 그 영역만 스크롤
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None and w is not holder:
            w = getattr(w, "master", None)
        if w is holder and holder.yview() != (0.0, 1.0):
            holder.yview_scroll(int(-e.delta / 120), "units")

    def _build_statusbar(self):
        bar = ttk.Frame(self, padding=(8, 4))
        bar.pack(fill="x")
        self.status = ttk.Label(bar, text="")
        self.status.pack(side="left", fill="x", expand=True)
        self.bar = ttk.Progressbar(bar, mode="determinate", length=260)
        self.bar.pack(side="right")

    def _bind_keys(self):
        self.bind("<Control-o>", lambda e: self.open_files())
        self.bind("<Control-a>", lambda e: self._ctrl_a(e))
        self.bind("<Prior>", lambda e: self.goto(self.cur_page - 1))
        self.bind("<Next>", lambda e: self.goto(self.cur_page + 1))
        for key, step in (("<Left>", -1), ("<Up>", -1), ("<Right>", 1), ("<Down>", 1)):
            self.bind(key, lambda e, s=step: self._key_nav(e, s))
        self.bind("<Home>", lambda e: self._key_nav(e, -10 ** 6))
        self.bind("<End>", lambda e: self._key_nav(e, 10 ** 6))

    @staticmethod
    def _typing(widget) -> bool:
        return isinstance(widget, (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox, tk.Listbox))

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
            n = self.add_paths(sorted(str(x) for x in Path(d).iterdir() if x.is_file()))
            if n == 0:
                messagebox.showinfo(APP_NAME, "이 폴더에는 새로 열 PDF나 이미지 파일이 없습니다.")

    def _on_drop(self, event):
        paths = []
        for p in self.tk.splitlist(event.data):
            if os.path.isdir(p):
                paths.extend(sorted(str(x) for x in Path(p).iterdir() if x.is_file()))
            else:
                paths.append(p)
        if self.add_paths(paths) == 0:
            messagebox.showinfo(APP_NAME, "PDF나 이미지 파일이 아니거나 이미 열려 있습니다.")
        return event.action

    def add_paths(self, paths) -> int:
        opened = 0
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
            opened += 1
            if first_new is None:
                first_new = doc
        if first_new is not None:
            self.show_doc(first_new)
        else:
            self._refresh_file_list()
        return opened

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
            self.file_lb.insert("end", f"{i}. [{d.kind}] {d.path.name}  ({d.count}쪽)")
        if select is None and self.cur in self.docs:
            select = [self.docs.index(self.cur)]
        for i in select or []:
            self.file_lb.selection_set(i)
            self.file_lb.see(i)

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
        self.cur = doc
        self.cur_page = 0
        self.selected = {0} if doc else set()
        self.anchor = 0
        self.set_zoom(1.0, redraw=False)
        if refresh_list:
            self._refresh_file_list()
        self._build_thumbs()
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
        if self.busy and doc.is_pdf:  # 변환 중에는 잠시 멈춤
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
            self.thumb_cv.create_image(x, y0, image=ph, anchor="nw")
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
        self.zoom_lbl.configure(text="맞춤" if abs(self.zoom - 1) < 1e-6 else f"{int(self.zoom * 100)}%")
        if redraw:
            self._schedule_preview()

    def _on_preview_wheel(self, e):
        if e.state & 0x0004:  # Ctrl+휠 = 확대/축소
            self.set_zoom(self.zoom * (1.15 if e.delta > 0 else 1 / 1.15))
        elif self.zoom > 1.0:
            self.prev_cv.yview_scroll(int(-e.delta / 120) * 3, "units")
        else:
            self.goto(self.cur_page + (-1 if e.delta > 0 else 1))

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
                          text="PDF나 이미지 파일을 여기에 끌어다 놓거나\n위의 [📂 파일 열기]를 누르세요\n\n"
                               "왼쪽에서 페이지를 고르고, 오른쪽 단추로 변환·추출합니다")
            c.configure(scrollregion=(0, 0, W, H))
            self.prev_title.configure(text="미리보기")
            return
        if self.busy and doc.is_pdf:
            c.create_text(W / 2, H / 2, fill="#e6e9ef", text="작업 중입니다… 끝나면 미리보기가 다시 나옵니다")
            return
        pad = 16
        bw, bh = (W - 2 * pad) * self.zoom, (H - 2 * pad) * self.zoom
        try:
            img = doc.render(self.cur_page, int(bw), int(bh))
        except Exception as e:  # noqa: BLE001
            c.create_text(W / 2, H / 2, fill="white", text=f"미리보기를 만들 수 없습니다\n{e}")
            return
        self.preview_img = ImageTk.PhotoImage(img)
        cw, ch = max(W, img.width + 2 * pad), max(H, img.height + 2 * pad)
        x, y = (cw - img.width) / 2, (ch - img.height) / 2
        c.create_rectangle(x + 4, y + 4, x + img.width + 4, y + img.height + 4, fill="#3b404a", outline="")
        c.create_image(x, y, image=self.preview_img, anchor="nw")
        c.configure(scrollregion=(0, 0, cw, ch))
        w, h = doc.page_size(self.cur_page)
        size = f"{w / 72 * 25.4:.0f}×{h / 72 * 25.4:.0f} mm" if doc.is_pdf else f"{int(w)}×{int(h)} px"
        self.prev_title.configure(text=f"미리보기 · {doc.path.name} · {self.cur_page + 1}쪽 · {size}")

    def _update_info(self):
        doc = self.cur
        if not doc:
            self.info_lbl.configure(text="열린 파일이 없습니다.")
            self.sel_lbl.configure(text="")
            self.page_var.set("")
            self.page_total.configure(text="/ 0")
            if not self.busy:
                self.status.configure(text="파일을 열어 주세요." + ("  (창에 끌어다 놓아도 됩니다)" if HAS_DND else ""))
            return
        self.info_lbl.configure(text=f"{doc.path.name}\n{doc.kind} · 전체 {doc.count}쪽")
        sel = sorted(self.selected)
        self.sel_lbl.configure(text=f"선택: {len(sel)}쪽  ({pages_label(sel)})")
        self.page_var.set(str(self.cur_page + 1))
        self.page_total.configure(text=f"/ {doc.count}")
        if not self.busy:
            self.status.configure(text=f"{len(self.docs)}개 파일 열림 · 현재 {doc.path.name}")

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

    def select_odd_even(self):
        if not self.cur:
            return
        odd = set(range(0, self.cur.count, 2))
        self.selected = set(range(1, self.cur.count, 2)) if self.selected == odd else odd
        self._after_select()

    def select_range(self):
        if not self.cur:
            return
        try:
            self.selected = set(cv.parse_page_range(self.range_var.get(), self.cur.count))
        except ValueError as e:
            messagebox.showwarning(APP_NAME, str(e))
            return
        if self.selected:
            self.cur_page = self.anchor = min(self.selected)
        self._after_select()
        self._schedule_preview()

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
            saved = cv.export_pages_as_images(doc.path, pages, out, fmt, dpi, quality, doc.password,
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
            cv.extract_pages_to_pdf(doc.path, pages, target, doc.password, **opts)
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
            saved = cv.split_pages_to_pdfs(doc.path, groups, out, doc.password, progress=self._report, **opts)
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
        paths = [d.path for d in docs]
        pwds = {str(d.path): d.password for d in docs if d.password}
        opts = self._paper_opts()

        def job():
            cv.merge_files(paths, target, pwds, progress=self._report, **opts)
            n = cv.pdf_page_count(target)
            return f"파일 {len(paths)}개를 합쳐 {target.name} ({n}쪽)로 저장했습니다.", target.parent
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

    def _start(self, job):
        def runner():
            try:
                msg, folder = job()
                self.q.put(("done", msg, folder))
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
                    _, msg, folder = item
                    self._set_busy(False)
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
        actions = [lambda: app.do_images(True), app.do_extract, app.do_split_each, app.do_split_every]
        for act in actions:
            app.select_all()
            act()
            # 작업 스레드 완료 대기 (완료 알림창 없이)
            while app.busy:
                app.update()
                try:
                    item = app.q.get(timeout=0.05)
                except queue.Empty:
                    continue
                if item[0] in ("done", "error"):
                    app._set_busy(False)
                    results.append(item[0])
        made = sum(1 for _ in Path(tmp).rglob("*.*"))
    try:
        r = updater.check("0.0.1", timeout=10)
        upd = f"latest={r.version if r else 'none'}"
    except updater.UpdateUnavailable as e:
        upd = f"unavailable({str(e)[:40]})"
    log.append("update:" + upd)
    Path(out_file).write_text(
        f"ok dnd={HAS_DND} docs={len(app.docs)} thumbs={len(app.thumb_imgs)} "
        f"preview={app.preview_img is not None} actions={','.join(results)} files={made}\n" + "\n".join(log),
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
