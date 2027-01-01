"""B급 프로그램 공통 창 부품 (단추 칸, 묻는 창, 길게 누르면 뜨는 설정, 진행 창, 업데이트). B급zip 1.2.1의 것을 옮겼다."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

import progressdlg
import reccore as R
import updater
import winpos
from iconbutton import INK, IconButton

APP_NAME = "BCAM"
APP_VERSION = "1.0.0"
FONT_UI = ("Malgun Gothic", 10)
# 색은 B급PDF 1.9.6과 같다
BG, ACCENT, ORANGE, LINE = "#f6f7f9", "#1f5aa6", "#ff7a2f", "#c9ccd3"
INK2, SUB, PICK, SOFT = "#202936", "#59677A", "#2F64AD", "#eef3fa"
SEG_LINE, BTN_LINE, CARD_LINE, RED = "#cfd3d9", "#c3c8cf", "#dde2e9", "#c0392b"
LONG_PRESS_MS = 500
HEAD_H = 24
GAP = 17
MAIN_BG, MAIN_INK = "#fdeee3", "#d9530b"


def resource_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def app_data_dir() -> Path:
    d = Path(os.environ.get("APPDATA") or Path.home() / ".config") / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def open_with_windows(p: Path | str):
    if sys.platform == "win32":
        os.startfile(str(p))  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Common:
    """App이 물려받는다. self.cfg, self.q, self.k, self.icons, self._btns, self._descs, self._info 를 쓴다."""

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

    def _head(self, parent):
        h = tk.Frame(parent, bg=BG, height=round(HEAD_H * self.k))
        h.pack(fill="x")
        h.pack_propagate(False)
        return h

    def _reveal(self, p: Path):
        """탐색기에서 그 파일을 골라 보여 준다."""
        if sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{p}"')  # noqa: S603
        else:
            open_with_windows(p.parent)

    def run(self, title, name, work, done):
        """work(job)을 뒤에서 하고 done(결과)."""
        if self._job:
            return
        job = self._job = R.Job()
        prog = self._prog = progressdlg.ProgressWindow(self, title, name, self, BG, job.stop)
        job._step = prog.step

        def end(fn):
            def then():
                self._job = self._prog = None
                fn()
            self.q.put(("call", lambda: prog.close(then)))

        def body():
            try:
                r = work(job)
                end(lambda: done(r))
            except R.Cancelled:
                end(lambda: (self._msg("그만두었습니다. 만들던 파일은 남기지 않았습니다"), self._finish()))
            except Exception as e:  # noqa: BLE001
                if not isinstance(e, R.RecError):
                    self._log(traceback.format_exc())
                end(lambda e=e: self._fail(e))
        threading.Thread(target=body, daemon=True).start()

    def _fail(self, e: Exception):
        text = str(e)
        if isinstance(e, PermissionError):
            text = f"이 폴더에 쓸 수 없거나 파일이 다른 프로그램에서 열려 있습니다.\n{e.filename or ''}"
        elif not isinstance(e, R.RecError):
            text = f"문제가 생겼습니다. (오류기록.txt에 남겼습니다)\n\n{e}"
        messagebox.showerror(APP_NAME, text, parent=self._front())
        self._finish()

    def _front(self) -> tk.Misc:
        p = getattr(self, "_prog", None)
        return p.w if p and p.w.winfo_exists() else self

    def _dialog(self, title, w=520, h=300, parent=None):
        parent = parent or self
        d = tk.Toplevel(self)
        d.withdraw()
        d.title(title)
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

    def _msg(self, text):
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

    def _save_cfg(self):
        try:
            (app_data_dir() / "설정.json").write_text(json.dumps(self.cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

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
