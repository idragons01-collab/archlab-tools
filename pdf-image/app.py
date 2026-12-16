"""PDF·이미지 변환기 - 윈도우용 데스크톱 프로그램."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import converter as cv

APP_NAME = "PDF·이미지 변환기"
APP_VERSION = "1.0.0"

try:  # 끌어다 놓기(드래그앤드롭) 지원. 없으면 버튼으로만 추가.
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


class FileList(ttk.Frame):
    """파일 목록 + 추가/삭제/순서 변경 버튼."""

    def __init__(self, master, filetypes, accept, hint):
        super().__init__(master)
        self.filetypes = filetypes
        self.accept = accept
        self.files: list[str] = []

        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text=hint, foreground="#555").pack(side="left")
        self.count = ttk.Label(top, text="0개")
        self.count.pack(side="right")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(4, 0))
        self.lb = tk.Listbox(body, selectmode="extended", activestyle="none", height=12,
                             font=("Malgun Gothic", 10))
        sb = ttk.Scrollbar(body, orient="vertical", command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")

        btns = ttk.Frame(body)
        btns.pack(side="left", fill="y", padx=(8, 0))
        for text, cmd in [("파일 추가", self.add_files), ("폴더 추가", self.add_folder),
                          ("위로", lambda: self.move(-1)), ("아래로", lambda: self.move(1)),
                          ("이름순 정렬", self.sort), ("선택 삭제", self.remove), ("모두 지우기", self.clear)]:
            ttk.Button(btns, text=text, command=cmd, width=12).pack(fill="x", pady=2)

        self.lb.bind("<Delete>", lambda e: self.remove())
        if HAS_DND:
            for w in (self, top, body, self.lb, btns):
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self._on_drop)
        self.refresh()

    def _on_drop(self, event):
        paths = self.tk.splitlist(event.data)
        before = len(self.files)
        expanded = []
        for p in paths:
            if os.path.isdir(p):
                expanded.extend(sorted(str(x) for x in Path(p).iterdir() if x.is_file()))
            else:
                expanded.append(p)
        if self.add(expanded) == 0 and len(self.files) == before:
            messagebox.showinfo(APP_NAME, "이 탭에서 쓸 수 없는 파일이거나 이미 목록에 있습니다.")
        return event.action

    def add(self, paths):
        added = 0
        for p in paths:
            p = os.path.normpath(p)
            if self.accept(p) and p not in self.files:
                self.files.append(p)
                added += 1
        self.refresh()
        return added

    def add_files(self):
        paths = filedialog.askopenfilenames(filetypes=self.filetypes)
        if paths:
            self.add(paths)

    def add_folder(self):
        d = filedialog.askdirectory()
        if d:
            n = self.add(sorted(str(x) for x in Path(d).iterdir() if x.is_file()))
            if n == 0:
                messagebox.showinfo(APP_NAME, "이 폴더에는 추가할 파일이 없습니다.")

    def selected(self):
        return [i for i in self.lb.curselection() if i < len(self.files)]

    def move(self, step):
        sel = self.selected()
        if not sel:
            return
        order = sel if step < 0 else list(reversed(sel))
        for i in order:
            j = i + step
            if 0 <= j < len(self.files):
                self.files[i], self.files[j] = self.files[j], self.files[i]
        self.refresh()
        for i in sel:
            j = min(max(i + step, 0), len(self.files) - 1)
            self.lb.selection_set(j)

    def sort(self):
        self.files.sort(key=lambda p: os.path.basename(p).lower())
        self.refresh()

    def remove(self):
        for i in reversed(self.selected()):
            del self.files[i]
        self.refresh()

    def clear(self):
        self.files.clear()
        self.refresh()

    def refresh(self):
        self.lb.delete(0, "end")
        if not self.files:
            tip = "여기에 파일을 끌어다 놓거나(드래그앤드롭) 오른쪽 [파일 추가]를 누르세요." if HAS_DND \
                else "오른쪽 [파일 추가] 또는 [폴더 추가]를 누르세요."
            self.lb.insert("end", "")
            self.lb.insert("end", "      " + tip)
            self.lb.itemconfig(1, foreground="#999")
            self.count.configure(text="0개")
            return
        for i, p in enumerate(self.files, 1):
            self.lb.insert("end", f"{i:>3}.  {os.path.basename(p)}    —  {os.path.dirname(p)}")
        self.count.configure(text=f"{len(self.files)}개")


class App(_BaseTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        self.geometry("860x620")
        self.minsize(720, 540)
        try:
            self.iconbitmap(resource_path("app.ico"))
        except Exception:
            pass
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        default_font = ("Malgun Gothic", 10)
        self.option_add("*Font", default_font)
        style.configure(".", font=default_font)
        style.configure("Big.TButton", font=("Malgun Gothic", 11, "bold"), padding=8)

        self.q: queue.Queue = queue.Queue()
        self.busy = False

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        nb.add(self._build_pdf2img(nb), text="  PDF → 이미지  ")
        nb.add(self._build_img2pdf(nb), text="  이미지 → PDF  ")
        nb.add(self._build_merge(nb), text="  PDF 합치기  ")
        nb.add(self._build_split(nb), text="  PDF 분리·추출  ")

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=10, pady=10)
        self.status = ttk.Label(bottom, text="파일을 추가하세요." + ("  (목록에 끌어다 놓아도 됩니다)" if HAS_DND else ""))
        self.status.pack(fill="x")
        self.bar = ttk.Progressbar(bottom, mode="determinate")
        self.bar.pack(fill="x", pady=(4, 0))
        self.after(100, self._poll)

    # ---------- PDF → 이미지 ----------
    def _build_pdf2img(self, master):
        f = ttk.Frame(master, padding=10)
        self.pdf_list = FileList(f, [("PDF 파일", "*.pdf"), ("모든 파일", "*.*")], cv.is_pdf,
                                 "변환할 PDF 파일 (여러 개 가능)")
        self.pdf_list.pack(fill="both", expand=True)

        opt = ttk.LabelFrame(f, text="설정", padding=10)
        opt.pack(fill="x", pady=(10, 0))

        self.p_fmt = tk.StringVar(value="PNG")
        self.p_dpi = tk.StringVar(value="200")
        self.p_range = tk.StringVar(value="")
        self.p_quality = tk.IntVar(value=92)
        self.p_sub = tk.BooleanVar(value=True)
        self.p_outmode = tk.StringVar(value="same")
        self.p_outdir = tk.StringVar(value="")

        ttk.Label(opt, text="이미지 형식").grid(row=0, column=0, sticky="w")
        ttk.Combobox(opt, textvariable=self.p_fmt, values=["PNG", "JPG", "TIFF", "BMP"], width=8,
                     state="readonly").grid(row=0, column=1, sticky="w", padx=(6, 20))
        ttk.Label(opt, text="해상도(DPI)").grid(row=0, column=2, sticky="w")
        ttk.Combobox(opt, textvariable=self.p_dpi, values=["72", "150", "200", "300", "400", "600"],
                     width=8).grid(row=0, column=3, sticky="w", padx=(6, 20))
        ttk.Label(opt, text="JPG 품질").grid(row=0, column=4, sticky="w")
        ttk.Spinbox(opt, from_=50, to=100, textvariable=self.p_quality, width=6).grid(row=0, column=5, sticky="w", padx=6)

        ttk.Label(opt, text="페이지").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(opt, textvariable=self.p_range, width=20).grid(row=1, column=1, columnspan=2, sticky="w",
                                                                 padx=(6, 0), pady=(8, 0))
        ttk.Label(opt, text="비우면 전체  예) 1-3, 5, 8-", foreground="#777").grid(
            row=1, column=3, columnspan=3, sticky="w", padx=6, pady=(8, 0))

        ttk.Label(opt, text="저장 위치").grid(row=2, column=0, sticky="w", pady=(8, 0))
        loc = ttk.Frame(opt)
        loc.grid(row=2, column=1, columnspan=5, sticky="we", pady=(8, 0), padx=(6, 0))
        ttk.Radiobutton(loc, text="PDF와 같은 폴더", variable=self.p_outmode, value="same").pack(side="left")
        ttk.Radiobutton(loc, text="지정 폴더", variable=self.p_outmode, value="custom").pack(side="left", padx=(12, 4))
        ttk.Entry(loc, textvariable=self.p_outdir, width=30).pack(side="left", fill="x", expand=True)
        ttk.Button(loc, text="찾아보기", command=lambda: self._pick_dir(self.p_outdir, self.p_outmode)).pack(side="left", padx=4)
        ttk.Checkbutton(opt, text="PDF 이름으로 하위 폴더 만들기", variable=self.p_sub).grid(
            row=3, column=1, columnspan=4, sticky="w", padx=(6, 0), pady=(6, 0))
        ttk.Label(opt, text="도면 출력용은 300 DPI 이상을 권장합니다. A1 도면 600 DPI는 파일이 매우 큽니다.",
                  foreground="#777").grid(row=4, column=0, columnspan=6, sticky="w", pady=(6, 0))

        self.btn_p2i = ttk.Button(f, text="이미지로 변환", style="Big.TButton", command=self.run_pdf2img)
        self.btn_p2i.pack(fill="x", pady=(10, 0))
        return f

    # ---------- 이미지 → PDF ----------
    def _build_img2pdf(self, master):
        f = ttk.Frame(master, padding=10)
        exts = " ".join(f"*{e}" for e in sorted(cv.IMAGE_EXTS))
        self.img_list = FileList(f, [("이미지 파일", exts), ("모든 파일", "*.*")], cv.is_image,
                                 "PDF로 만들 이미지 (목록 순서대로 페이지가 됩니다)")
        self.img_list.pack(fill="both", expand=True)

        opt = ttk.LabelFrame(f, text="설정", padding=10)
        opt.pack(fill="x", pady=(10, 0))
        self.i_mode = tk.StringVar(value="merge")
        self.i_paper = tk.StringVar(value="원본 크기")
        self.i_orient = tk.StringVar(value="자동")
        self.i_margin = tk.StringVar(value="0")

        ttk.Label(opt, text="만들기").grid(row=0, column=0, sticky="w")
        m = ttk.Frame(opt)
        m.grid(row=0, column=1, columnspan=5, sticky="w", padx=6)
        ttk.Radiobutton(m, text="하나의 PDF로 합치기", variable=self.i_mode, value="merge").pack(side="left")
        ttk.Radiobutton(m, text="이미지마다 PDF 따로", variable=self.i_mode, value="each").pack(side="left", padx=12)

        ttk.Label(opt, text="용지 크기").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(opt, textvariable=self.i_paper, values=list(cv.PAPER_SIZES_MM), width=10,
                     state="readonly").grid(row=1, column=1, sticky="w", padx=(6, 20), pady=(8, 0))
        ttk.Label(opt, text="방향").grid(row=1, column=2, sticky="w", pady=(8, 0))
        ttk.Combobox(opt, textvariable=self.i_orient, values=["자동", "세로", "가로"], width=6,
                     state="readonly").grid(row=1, column=3, sticky="w", padx=(6, 20), pady=(8, 0))
        ttk.Label(opt, text="여백(mm)").grid(row=1, column=4, sticky="w", pady=(8, 0))
        ttk.Spinbox(opt, from_=0, to=50, textvariable=self.i_margin, width=6).grid(
            row=1, column=5, sticky="w", padx=6, pady=(8, 0))
        ttk.Label(opt, text="원본 크기는 이미지 해상도 그대로, A4 등은 용지에 맞춰 축소·가운데 정렬합니다.",
                  foreground="#777").grid(row=2, column=0, columnspan=6, sticky="w", pady=(6, 0))

        self.btn_i2p = ttk.Button(f, text="PDF로 만들기", style="Big.TButton", command=self.run_img2pdf)
        self.btn_i2p.pack(fill="x", pady=(10, 0))
        return f

    # ---------- PDF 합치기 ----------
    def _build_merge(self, master):
        f = ttk.Frame(master, padding=10)
        self.merge_list = FileList(f, [("PDF 파일", "*.pdf"), ("모든 파일", "*.*")], cv.is_pdf,
                                   "합칠 PDF 파일 (목록 순서대로 이어 붙입니다. 위로/아래로로 순서 변경)")
        self.merge_list.pack(fill="both", expand=True)
        ttk.Label(f, text="예) 표지.pdf → 배치도.pdf → 평면도.pdf 순서로 두면 그 순서대로 한 파일이 됩니다.",
                  foreground="#777").pack(anchor="w", pady=(8, 0))
        self.btn_merge = ttk.Button(f, text="PDF 합치기", style="Big.TButton", command=self.run_merge)
        self.btn_merge.pack(fill="x", pady=(10, 0))
        return f

    def run_merge(self):
        files = list(self.merge_list.files)
        if len(files) < 2:
            messagebox.showinfo(APP_NAME, "합칠 PDF를 2개 이상 추가하세요.")
            return
        first = Path(files[0])
        out = filedialog.asksaveasfilename(
            defaultextension=".pdf", filetypes=[("PDF 파일", "*.pdf")],
            initialdir=str(first.parent), initialfile=f"{first.stem}_합본.pdf")
        if not out:
            return
        if os.path.normpath(out) in files:
            messagebox.showwarning(APP_NAME, "합칠 원본 파일과 다른 이름으로 저장하세요.")
            return

        def job():
            cv.merge_pdfs(files, out, progress=self._report)
            pages = cv.pdf_page_count(out)
            self.q.put(("done", f"완료: PDF {len(files)}개 → {Path(out).name} ({pages}쪽)", Path(out).parent))
        self._start(job)

    # ---------- PDF 분리·추출 ----------
    def _build_split(self, master):
        f = ttk.Frame(master, padding=10)
        self.split_list = FileList(f, [("PDF 파일", "*.pdf"), ("모든 파일", "*.*")], cv.is_pdf,
                                   "분리하거나 페이지를 뽑아낼 PDF (여러 개 가능)")
        self.split_list.pack(fill="both", expand=True)

        opt = ttk.LabelFrame(f, text="설정", padding=10)
        opt.pack(fill="x", pady=(10, 0))
        self.s_mode = tk.StringVar(value="each")
        self.s_range = tk.StringVar(value="")
        self.s_n = tk.StringVar(value="2")
        self.s_outmode = tk.StringVar(value="same")
        self.s_outdir = tk.StringVar(value="")
        self.s_sub = tk.BooleanVar(value=True)

        ttk.Label(opt, text="방식").grid(row=0, column=0, sticky="nw")
        m = ttk.Frame(opt)
        m.grid(row=0, column=1, columnspan=5, sticky="w", padx=6)
        ttk.Radiobutton(m, text="한 쪽씩 모두 분리", variable=self.s_mode, value="each").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(m, text="지정한 페이지만 뽑아 PDF 하나로", variable=self.s_mode, value="extract").grid(
            row=0, column=1, sticky="w", padx=12)
        r = ttk.Frame(m)
        r.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Radiobutton(r, text="", variable=self.s_mode, value="every").pack(side="left")
        ttk.Spinbox(r, from_=1, to=999, textvariable=self.s_n, width=5).pack(side="left")
        ttk.Label(r, text=" 쪽마다 나누기").pack(side="left")

        ttk.Label(opt, text="페이지").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(opt, textvariable=self.s_range, width=20).grid(row=1, column=1, sticky="w", padx=6, pady=(8, 0))
        ttk.Label(opt, text="비우면 전체  예) 1-3, 5, 8-", foreground="#777").grid(
            row=1, column=2, columnspan=4, sticky="w", pady=(8, 0))

        ttk.Label(opt, text="저장 위치").grid(row=2, column=0, sticky="w", pady=(8, 0))
        loc = ttk.Frame(opt)
        loc.grid(row=2, column=1, columnspan=5, sticky="we", pady=(8, 0), padx=(6, 0))
        ttk.Radiobutton(loc, text="PDF와 같은 폴더", variable=self.s_outmode, value="same").pack(side="left")
        ttk.Radiobutton(loc, text="지정 폴더", variable=self.s_outmode, value="custom").pack(side="left", padx=(12, 4))
        ttk.Entry(loc, textvariable=self.s_outdir, width=30).pack(side="left", fill="x", expand=True)
        ttk.Button(loc, text="찾아보기", command=lambda: self._pick_dir(self.s_outdir, self.s_outmode)).pack(side="left", padx=4)
        ttk.Checkbutton(opt, text="PDF 이름으로 하위 폴더 만들기 (한 쪽씩·N쪽마다 분리할 때)",
                        variable=self.s_sub).grid(row=3, column=1, columnspan=5, sticky="w", padx=(6, 0), pady=(6, 0))

        self.btn_split = ttk.Button(f, text="PDF 분리·추출", style="Big.TButton", command=self.run_split)
        self.btn_split.pack(fill="x", pady=(10, 0))
        return f

    def run_split(self):
        files = list(self.split_list.files)
        if not files:
            messagebox.showinfo(APP_NAME, "PDF 파일을 먼저 추가하세요.")
            return
        mode, rng = self.s_mode.get(), self.s_range.get()
        if mode == "extract" and not rng.strip():
            messagebox.showwarning(APP_NAME, "뽑아낼 페이지를 입력하세요. 예) 2-4, 7")
            return
        try:
            n = int(self.s_n.get())
            assert n >= 1
        except Exception:
            messagebox.showwarning(APP_NAME, "나눌 쪽 수는 1 이상의 숫자로 입력하세요.")
            return
        custom = self.s_outmode.get() == "custom"
        outroot = self.s_outdir.get().strip()
        if custom and not outroot:
            messagebox.showwarning(APP_NAME, "저장할 폴더를 지정하세요.")
            return
        sub = self.s_sub.get() and mode != "extract"

        def job():
            count, last_dir = 0, None
            for k, path in enumerate(files, 1):
                base = Path(outroot) if custom else Path(path).parent
                out = base / Path(path).stem if sub else base
                saved = cv.split_pdf(path, out, mode, rng, n,
                                     progress=lambda d, t, m, k=k: self._report(d, t, f"[{k}/{len(files)}] {m}"))
                count += len(saved)
                last_dir = out
            self.q.put(("done", f"완료: PDF {len(files)}개 → 새 PDF {count}개", last_dir))
        self._start(job)

    # ---------- 공통 ----------
    def _pick_dir(self, var, mode_var):
        d = filedialog.askdirectory()
        if d:
            var.set(d)
            mode_var.set("custom")

    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.btn_p2i.configure(state=state)
        self.btn_i2p.configure(state=state)
        self.btn_merge.configure(state=state)
        self.btn_split.configure(state=state)

    def _report(self, done, total, msg):
        self.q.put(("progress", done, total, msg))

    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "progress":
                    _, done, total, msg = item
                    self.bar.configure(maximum=max(total, 1), value=done)
                    self.status.configure(text=msg)
                elif kind == "done":
                    _, msg, folder = item
                    self._set_busy(False)
                    self.bar.configure(value=self.bar["maximum"])
                    self.status.configure(text=msg)
                    if folder and messagebox.askyesno(APP_NAME, msg + "\n\n저장된 폴더를 열까요?"):
                        open_folder(folder)
                elif kind == "error":
                    self._set_busy(False)
                    self.status.configure(text="오류가 발생했습니다.")
                    messagebox.showerror(APP_NAME, item[1])
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _start(self, target):
        def runner():
            try:
                target()
            except Exception as e:  # noqa: BLE001
                detail = "".join(traceback.format_exception_only(type(e), e)).strip()
                self.q.put(("error", f"변환하지 못했습니다.\n\n{detail}"))
        self._set_busy(True)
        threading.Thread(target=runner, daemon=True).start()

    def run_pdf2img(self):
        files = list(self.pdf_list.files)
        if not files:
            messagebox.showinfo(APP_NAME, "PDF 파일을 먼저 추가하세요.")
            return
        try:
            dpi = int(self.p_dpi.get())
            assert 30 <= dpi <= 1200
        except Exception:
            messagebox.showwarning(APP_NAME, "해상도는 30~1200 사이 숫자로 입력하세요.")
            return
        custom = self.p_outmode.get() == "custom"
        outroot = self.p_outdir.get().strip()
        if custom and not outroot:
            messagebox.showwarning(APP_NAME, "저장할 폴더를 지정하세요.")
            return
        fmt, rng, quality, sub = self.p_fmt.get(), self.p_range.get(), int(self.p_quality.get()), self.p_sub.get()

        def job():
            total_imgs, last_dir = 0, None
            for n, path in enumerate(files, 1):
                base = Path(outroot) if custom else Path(path).parent
                out = base / Path(path).stem if sub else base
                pwd = None
                try:
                    cv.pdf_page_count(path)
                except Exception as e:
                    if "password" in str(e).lower():
                        pwd = self._ask_password(Path(path).name)
                        if pwd is None:
                            continue
                    else:
                        raise
                saved = cv.pdf_to_images(
                    path, out, fmt, dpi, rng, quality, pwd,
                    progress=lambda d, t, m, n=n: self._report(d, t, f"[{n}/{len(files)}] {m}"))
                total_imgs += len(saved)
                last_dir = out
            self.q.put(("done", f"완료: PDF {len(files)}개 → 이미지 {total_imgs}장", last_dir))

        self._start(job)

    def _ask_password(self, name):
        result: dict = {}
        ev = threading.Event()

        def ask():
            from tkinter import simpledialog
            result["v"] = simpledialog.askstring(APP_NAME, f"{name}\n암호가 걸린 PDF입니다. 암호를 입력하세요.",
                                                 show="*", parent=self)
            ev.set()
        self.after(0, ask)
        ev.wait()
        return result.get("v")

    def run_img2pdf(self):
        files = list(self.img_list.files)
        if not files:
            messagebox.showinfo(APP_NAME, "이미지 파일을 먼저 추가하세요.")
            return
        try:
            margin = float(self.i_margin.get() or 0)
        except ValueError:
            messagebox.showwarning(APP_NAME, "여백은 숫자로 입력하세요.")
            return
        paper, orient = self.i_paper.get(), self.i_orient.get()
        if self.i_mode.get() == "merge":
            first = Path(files[0])
            out = filedialog.asksaveasfilename(
                defaultextension=".pdf", filetypes=[("PDF 파일", "*.pdf")],
                initialdir=str(first.parent), initialfile=f"{first.stem}_합본.pdf")
            if not out:
                return

            def job():
                cv.images_to_pdf(files, out, paper, orient, margin, progress=self._report)
                self.q.put(("done", f"완료: 이미지 {len(files)}개 → {Path(out).name}", Path(out).parent))
        else:
            outdir = filedialog.askdirectory(title="PDF를 저장할 폴더 선택",
                                             initialdir=str(Path(files[0]).parent))
            if not outdir:
                return

            def job():
                for i, p in enumerate(files):
                    self._report(i, len(files), f"{Path(p).name} 변환 중")
                    cv.images_to_pdf([p], Path(outdir) / f"{Path(p).stem}.pdf", paper, orient, margin)
                self.q.put(("done", f"완료: PDF {len(files)}개를 만들었습니다.", Path(outdir)))

        self._start(job)


def main():
    if sys.platform.startswith("win"):
        try:  # 고해상도 모니터에서 글자가 흐려지지 않게
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        # 빌드 확인용: 창을 띄웠다 닫고 결과를 파일로 남긴다.
        app = App()
        app.update()
        Path(sys.argv[2]).write_text(f"ok dnd={HAS_DND} tabs=4", encoding="utf-8")
        app.destroy()
        return
    app = App()
    # 실행 인자로 받은 파일(“보내기” 메뉴 등)을 알맞은 탭에 추가
    args = sys.argv[1:]
    if args:
        app.pdf_list.add([a for a in args if cv.is_pdf(a)])
        app.img_list.add([a for a in args if cv.is_image(a)])
    app.mainloop()


if __name__ == "__main__":
    main()
