"""이름 일괄 바꾸기 창: 형식대로 또는 사진 내용으로 이름을 짓고, 한꺼번에 바꾸거나 하나씩 확인한다."""
from __future__ import annotations

import threading
import tkinter as tk
import traceback
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import ImageTk

import bfclass as BF
import photocore as P
import photoname as N

F8, F9, F9B, F10 = ("Malgun Gothic", 8), ("Malgun Gothic", 9), ("Malgun Gothic", 9, "bold"), ("Malgun Gothic", 10)
PLAIN = "{현장}_{날짜}_{번호}"
CONTENT = "{날짜}_{내용}_{번호}"
CONTENT_BF = "{내용}_{번호}"
ENGINES = ("PC", "온라인")
ABOUT = {"PC": "사진이 이 PC 밖으로 나가지 않습니다. 건축 현장에서 자주 찍는 주제 {n}가지 중에서 고릅니다.",
         "온라인": "더 자세한 이름을 짓습니다. 고른 사진을 작게 줄여 구글로 보냅니다(촬영 위치·날짜 정보는 빼고)."}
ABOUT_BF = {"PC": "사진이 이 PC 밖으로 나가지 않습니다. 사진 한 장만 보고 고르므로 틀릴 수 있습니다. ? 표시는 꼭 확인해 주세요.",
            "온라인": "앞뒤 사진까지 이어서 보고 고릅니다. 고른 사진을 작게 줄여 구글로 보냅니다(촬영 위치·날짜 정보는 빼고)."}


class RenameDialog:
    def __init__(self, app, files: list[Path], bg: str, name: str):
        self.app, self.bg, self.title = app, bg, name
        self.infos = [app._info(f) for f in files]
        self.contents: dict[Path, N.Suggestion] = {}   # 사진 내용 (지금 고른 이름 종류의 것)
        self._other: dict[Path, N.Suggestion] = {}     # 다른 이름 종류로 읽어 둔 것
        self.manual: dict[Path, str] = {}              # 사용자가 직접 고친 이름
        self.state: dict[Path, str] = {}               # "ok" 확인함, "skip" 그대로 둠
        self.plan: list[tuple[Path, Path]] = []
        self.busy = False
        self._stop = False
        self.review: Review | None = None
        self.v_kind = tk.StringVar(value="일반" if app.v_work.get() != BF.WORK or app.cfg.get("name_kind") == "일반" else "BF")
        self.v_num = tk.BooleanVar(value=bool(app.cfg.get("bf_number", True)))
        self.d, body, foot = app._dialog("이름 일괄 바꾸기", 720, 720 if app.v_work.get() == BF.WORK else 690)
        self.d.bind("<Destroy>", lambda e: e.widget is self.d and setattr(self, "_stop", True), add="+")
        self._build(body, foot)
        self.refresh()

    # ---------------------------------------------------------------- 화면
    def _build(self, body, foot):
        app, bg = self.app, self.bg
        if not app.v_site.get() and app.folder:
            app.v_site.set(app.folder.name)
        self.v_mode = tk.StringVar(value="내용" if "{내용}" in app.v_pattern.get() else "형식")
        eng = app.cfg.get("name_engine")
        self.v_eng = tk.StringVar(value=eng if eng in ENGINES else ENGINES[0])
        self.v_start, self.v_dig, self.v_time = tk.IntVar(value=1), tk.IntVar(value=3), tk.BooleanVar(value=True)
        r = app._label_row(body, "이름 짓기")
        app._choices(r, self.v_mode, ("형식", "내용"), width=16, cols=2, labels=["정해진 형식대로", "사진 내용으로"], bg=bg).pack(side="left")

        self.ai = tk.Frame(body, bg="#eaf1fa", padx=10, pady=8, highlightthickness=1, highlightbackground="#cfdcec")
        ai = self.ai
        if app.v_work.get() == BF.WORK:
            r = tk.Frame(ai, bg=ai["bg"])
            r.pack(fill="x", pady=(0, 6))
            tk.Label(r, text="이름 종류", bg=ai["bg"], fg="#333", font=F9B).pack(side="left", padx=(0, 32))
            app._choices(r, self.v_kind, ("BF", "일반"), width=17, cols=2, labels=["BF 대분류·소분류", "일반 이름"], bg=ai["bg"]).pack(side="left")
            self.num_btn = tk.Checkbutton(r, text="항목 번호도 (1.1)", variable=self.v_num, bg=ai["bg"], activebackground=ai["bg"], font=F9)
            self.num_btn.pack(side="left", padx=8)
        r = tk.Frame(ai, bg=ai["bg"])
        r.pack(fill="x")
        tk.Label(r, text="알아보는 방법", bg=ai["bg"], fg="#333", font=F9B).pack(side="left", padx=(0, 8))
        app._choices(r, self.v_eng, ENGINES, width=17, cols=2, labels=["PC 안에서", "온라인 AI (Gemini)"], bg=ai["bg"]).pack(side="left")
        self.key_btn = ttk.Button(r, text="키 넣기", command=self.ask_key)
        self.about = tk.Label(ai, bg=ai["bg"], fg="#555", font=F8, anchor="w", justify="left", wraplength=640)
        self.about.pack(fill="x", pady=(4, 6))
        r = tk.Frame(ai, bg=ai["bg"])
        r.pack(fill="x")
        self.read_btn = ttk.Button(r, text="사진 내용 읽기", command=self.read)
        self.read_btn.pack(side="left")
        self.set_btn = ttk.Button(r, text="고른 사진 분류 정하기 ▾", command=lambda: self._popup(self.set_btn, self.set_bf))
        self.prog = tk.Label(r, bg=ai["bg"], fg="#1f5aa6", font=F9, anchor="w")
        self.prog.pack(side="left", padx=10, fill="x", expand=True)

        self.after_ai = tk.Frame(body, bg=bg)
        self.after_ai.pack(fill="both", expand=True)
        low = self.after_ai
        app._field(low, "현장 이름", app.v_site)
        r = app._label_row(low, "이름 형식")
        self.cb = ttk.Combobox(r, textvariable=app.v_pattern, font=F10)
        self.cb.pack(side="left", fill="x", expand=True)
        tk.Label(low, text=f"넣을 수 있는 말: {P.RENAME_TOKENS}", bg=bg, fg="#888", font=F8).pack(anchor="w")
        r = app._label_row(low, "번호")
        tk.Label(r, text="시작", bg=bg, font=F9).pack(side="left")
        ttk.Spinbox(r, from_=0, to=99999, textvariable=self.v_start, width=6).pack(side="left", padx=(2, 10))
        tk.Label(r, text="자릿수", bg=bg, font=F9).pack(side="left")
        ttk.Spinbox(r, from_=1, to=6, textvariable=self.v_dig, width=4).pack(side="left", padx=(2, 10))
        tk.Checkbutton(r, text="찍은 순서대로 번호", variable=self.v_time, bg=bg, activebackground=bg, font=F9).pack(side="left")
        self.head = tk.Label(low, bg=bg, fg="#555", font=F9B, anchor="w")
        self.head.pack(fill="x", pady=(8, 2))
        box = tk.Frame(low, bg="white", highlightthickness=1, highlightbackground="#d5d8de")
        box.pack(fill="both", expand=True)
        self.lb = tk.Listbox(box, font=F9, activestyle="none", highlightthickness=0, relief="flat", selectmode="extended",
                             exportselection=False)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.lb.pack(side="left", fill="both", expand=True)
        self.lb.bind("<Double-Button-1>", lambda e: self.lb.curselection() and self.open_review(self.lb.curselection()[0]))

        self.lb.bind("<Button-3>", self._list_menu)

        app._btn(foot, "이름 바꾸기", self.go, primary=True)
        app._btn(foot, "하나씩 확인하기", lambda: self.open_review())
        app._btn(foot, "닫기", self.d.destroy)
        watch = [(app.v_pattern, self.refresh), (app.v_site, self.refresh), (self.v_start, self.refresh), (self.v_dig, self.refresh),
                 (self.v_time, self.refresh), (self.v_mode, self._mode_changed), (self.v_eng, self._engine_changed),
                 (self.v_kind, self._kind_changed), (self.v_num, self._num_changed)]
        ids = [(v, v.trace_add("write", lambda *_a, f=f: self.d.winfo_exists() and f())) for v, f in watch]

        def forget(e):  # 창을 닫으면 프로그램이 계속 쓰는 값에서 떼어 낸다
            if e.widget is self.d:
                for v, i in ids:
                    v.trace_remove("write", i)
        self.d.bind("<Destroy>", forget, add="+")
        self._show_ai()

    def _show_ai(self):
        on = self.v_mode.get() == "내용"
        if on:
            self.ai.pack(fill="x", pady=(4, 6), before=self.after_ai)
        else:
            self.ai.pack_forget()
        self.cb.configure(values=[p for p in P.PATTERNS if ("{내용}" in p) == on])
        eng = self.v_eng.get()
        self.about.configure(text=ABOUT_BF[eng] if self.bf else ABOUT[eng].format(n=len(N.subjects()[0])))
        self.read_btn.configure(text="멈추기" if self.busy else "다시 읽기" if self.contents else "사진 내용 읽기")
        if self.bf:
            self.set_btn.pack(side="left", padx=(6, 0), after=self.read_btn)
            self.num_btn.configure(state="normal")
        else:
            self.set_btn.pack_forget()
            if hasattr(self, "num_btn"):
                self.num_btn.configure(state="disabled")
        if eng == "온라인":
            self.key_btn.pack(side="left", padx=8)
            self.key_btn.configure(text="키 바꾸기" if N.find_key()[0] else "키 넣기")
        else:
            self.key_btn.pack_forget()

    @property
    def bf(self) -> bool:
        return self.v_kind.get() == "BF"

    @property
    def classing(self) -> bool:
        """BF 대분류·소분류로 이름을 짓는 중."""
        return self.bf and "{내용}" in self.app.v_pattern.get()

    def _word(self, s: N.Suggestion) -> str:
        return BF.numbered(s.name) if self.bf and self.v_num.get() else s.name

    def _kind_changed(self):
        """BF 분류와 일반 이름은 따로 읽어 둔다."""
        if self.busy:
            self._stop = True
        self.app.cfg["name_kind"] = self.v_kind.get()
        self.contents, self._other = self._other, self.contents
        self.state = {k: v for k, v in self.state.items() if v == "skip"}
        pat = self.app.v_pattern.get()
        if pat in (CONTENT, CONTENT_BF):
            self.app.v_pattern.set(CONTENT_BF if self.bf else CONTENT)
        self.prog.configure(text="")
        self._show_ai()
        self.refresh()

    def _num_changed(self):
        self.app.cfg["bf_number"] = bool(self.v_num.get())
        self.refresh()

    def _class_menu(self, parent, pick) -> tk.Menu:
        """대분류를 펴면 소분류가 나오는 메뉴."""
        m = tk.Menu(parent, tearoff=0, font=F9)
        for g, (big, subs) in BF.TREE.items():
            k = tk.Menu(m, tearoff=0, font=F9)
            for i, small in enumerate(subs, 1):
                k.add_command(label=f"{g}.{i} {small}", command=lambda c=f"{g}.{i}": pick(BF.NAMES[c]))
            m.add_cascade(label=f"{g}. {big}", menu=k)
        return m

    def _popup(self, w, pick):
        m = self._class_menu(w, pick)
        try:
            m.tk_popup(w.winfo_rootx(), w.winfo_rooty() + w.winfo_height())
        finally:
            m.grab_release()

    def _list_menu(self, e):
        if not self.classing:
            return
        i = self.lb.nearest(e.y)
        if i >= 0 and i not in self.lb.curselection():
            self.lb.selection_clear(0, "end")
            self.lb.selection_set(i)
        m = self._class_menu(self.lb, self.set_bf)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def set_bf(self, name: str):
        """목록에서 고른 사진들의 분류를 한꺼번에 정한다. 사람이 정한 것이므로 확인한 것으로 본다."""
        sel = [self.plan[i][0] for i in self.lb.curselection() if i < len(self.plan)]
        if not sel:
            messagebox.showinfo(self.title, "아래 목록에서 사진을 먼저 골라 주세요.\nShift나 Ctrl을 누르고 누르면 여러 장을 고를 수 있습니다.", parent=self.d)
            return
        for p in sel:
            self._set_name(p, name)
            self.state[p] = "ok"
        self._show_ai()
        self.refresh()

    def _set_name(self, p: Path, name: str):
        s = self.contents.get(p) or N.Suggestion("")
        self.contents[p] = N.Suggestion(name, [x for x in [s.name, *s.others] if x and x != name][:4], True)
        self.manual.pop(p, None)

    def _mode_changed(self):
        pat = self.app.v_pattern.get()
        if self.v_mode.get() == "내용" and "{내용}" not in pat:
            self._plain = pat
            self.app.v_pattern.set(CONTENT_BF if self.bf else CONTENT)
        elif self.v_mode.get() == "형식" and "{내용}" in pat:
            self.app.v_pattern.set(getattr(self, "_plain", PLAIN))
        self._show_ai()

    def _engine_changed(self):
        self.app.cfg["name_engine"] = self.v_eng.get()
        self._show_ai()

    # ---------------------------------------------------------------- 새 이름 계산
    def make_plan(self, only_ok=False):
        skip = {p.path for p in self.infos if self.state.get(p.path) == "skip" or (only_ok and self.state.get(p.path) != "ok")}
        # 아직 읽기 전이면 내용이 들어갈 자리만 보여 준다 (바꾸기 전에 _need_read 가 먼저 읽게 한다)
        contents = {k: self._word(s) for k, s in self.contents.items()} or {p.path: "(사진 내용)" for p in self.infos}
        if self.classing and self.contents:  # 분류하지 않은 사진은 이름을 그대로 둔다
            skip |= {p.path for p in self.infos if not contents.get(p.path) and p.path not in self.manual}
        return P.plan_rename(self.infos, self.app.v_pattern.get(), self.app.v_site.get().strip(), int(self.v_start.get()),
                             int(self.v_dig.get()), bool(self.v_time.get()),
                             contents=contents, names=self.manual, skip=skip, by_content=self.classing)

    def refresh(self):
        try:
            self.plan = self.make_plan()
        except (tk.TclError, ValueError):
            return
        top, sel = self.lb.yview()[0], self.lb.curselection()
        self.lb.delete(0, "end")
        for a, b in self.plan:
            st = self.state.get(a)
            s = self.contents.get(a)
            weak = self.v_mode.get() == "내용" and s is not None and not s.sure and st is None
            mark = "✓ " if st == "ok" else "–  " if st == "skip" else "?  " if weak else "    "
            none = self.classing and bool(self.contents) and a not in self.manual and not (s and s.name)
            self.lb.insert("end", f"{mark}{a.name}   →   {'(그대로)' if st == 'skip' else '(분류 안 함 - 그대로)' if none else b.name}")
            if st or weak:
                self.lb.itemconfigure("end", foreground="#1d7a3a" if st == "ok" else "#999" if st == "skip" else "#b35c00")
        self.lb.yview_moveto(top)
        for i in sel:
            self.lb.selection_set(i)
        n = sum(v == "ok" for v in self.state.values())
        text = f"미리보기  {len(self.plan)}장" + (f" · 확인함 {n}장" if n else "") + "   (줄을 두 번 누르면 사진을 보며 고칩니다)"
        self.head.configure(text=text)

    # ---------------------------------------------------------------- 사진 내용 읽기
    def _call(self, fn):
        """다른 실에서 화면을 바꿀 때."""
        self.app.q.put(("call", lambda: self.d.winfo_exists() and fn()))

    def read(self, then=None):
        if self.busy:  # 읽는 중에는 같은 단추가 [멈추기]
            self._stop = True
            self.prog.configure(text="멈추는 중…")
            return
        eng, bf = self.v_eng.get(), self.bf
        paths = [a for a, _b in self.plan if self.state.get(a) != "skip" and a not in self.manual and not (bf and self.state.get(a) == "ok")]
        if not paths:
            return
        if eng == "온라인":
            if not N.find_key()[0] and not self.ask_key():
                return
            if not messagebox.askyesno(self.title, f"사진 {len(paths)}장을 작게 줄여 구글 Gemini로 보냅니다.\n촬영 위치와 날짜 정보는 빼고 보냅니다.\n\n"
                                       "무료 키로 보낸 내용은 구글이 서비스 개선에 쓸 수 있습니다. 밖으로 나가면 안 되는 사진은 [PC 안에서]를 쓰세요.\n\n"
                                       "보낼까요?", parent=self.d):
                return
        elif not N.model_ready():
            if not messagebox.askyesno(self.title, f"처음 한 번만 사진 인식 파일({N.MODEL_SIZE / 1048576:.0f}MB)을 받아야 합니다.\n"
                                       "huggingface.co 에서 받으며, 사진은 보내지 않습니다.\n\n지금 받을까요?", parent=self.d):
                return
        self.busy, self._stop, self.done_n = True, False, 0
        self.read_btn.configure(text="멈추기")
        self.prog.configure(text="준비하는 중…")

        def got(p, s):
            def show():
                if bf != self.bf or (bf and self.state.get(p) == "ok"):  # 그사이 종류를 바꿨거나 직접 정한 사진
                    return
                self.contents[p] = s
                self.done_n += 1
                self.prog.configure(text=f"{self.done_n} / {len(paths)}장 읽음")
                if self.done_n % 5 == 0:
                    self.refresh()
            self._call(show)

        def work():
            err = None
            try:
                if eng == "PC" and not N.model_ready():
                    last = [-1]

                    def prog(a, b):
                        if a * 100 // b != last[0]:
                            last[0] = a * 100 // b
                            self._call(lambda t=f"인식 파일 받는 중… {a / 1048576:.0f} / {b / 1048576:.0f}MB": self.prog.configure(text=t))
                    if not N.download_model(prog, lambda: self._stop):
                        return
                (N.read_gemini if eng == "온라인" else N.read_local)(paths, got, lambda: self._stop, bf)
            except N.NamingError as e:
                err = e
            except Exception as e:  # noqa: BLE001
                self.app._log_error(traceback.format_exc())
                err = N.NamingError(f"사진을 읽는 중에 문제가 생겼습니다.\n{e}")
            finally:
                self._call(lambda: self._read_done(err, len(paths), then))
        threading.Thread(target=work, daemon=True).start()

    def _read_done(self, err, total, then):
        self.busy = False
        self.read_btn.configure(text="다시 읽기" if self.contents else "사진 내용 읽기")
        weak = sum(not s.sure for s in self.contents.values())
        text = "멈췄습니다" if self._stop else f"{self.done_n}장을 읽었습니다"
        self.prog.configure(text=text + (f" · ? 표시 {weak}장은 확인해 주세요" if weak else ""))
        self.refresh()
        if err is not None:
            self.prog.configure(text=f"{self.done_n} / {total}장까지 읽음")
            messagebox.showwarning(self.title, str(err), parent=self.d)
            if isinstance(err, N.NeedKey):
                self.ask_key()
        elif then and not self._stop:
            then()

    def ask_key(self) -> bool:
        """Gemini 키를 넣는 작은 창. 쓸 수 있는 키가 있으면 True."""
        w = tk.Toplevel(self.d, bg=self.bg, padx=16, pady=14)
        w.title("Gemini 키")
        w.transient(self.d)
        try:
            w.iconbitmap(str(P.resource_dir() / "app.ico"))
        except tk.TclError:
            pass
        w.resizable(False, False)
        where = N.find_key()[1]
        now = {"app": "지금 B급뷰에 저장한 키를 쓰고 있습니다.", "pc": "지금 이 PC에 저장된 GEMINI_API_KEY 를 쓰고 있습니다. 그대로 두셔도 됩니다."}.get(
            where, "온라인 AI를 쓰려면 구글에서 만든 키가 필요합니다. 무료로 만들 수 있습니다.")
        tk.Label(w, text=now, bg=self.bg, fg="#333", font=F9, justify="left", wraplength=380).pack(anchor="w")
        lk = tk.Label(w, text="구글에서 키 만들기", bg=self.bg, fg="#1f5aa6", font=("Malgun Gothic", 9, "underline"), cursor="hand2")
        lk.pack(anchor="w", pady=(4, 8))
        lk.bind("<Button-1>", lambda e: webbrowser.open(N.KEY_PAGE))
        v = tk.StringVar()
        e = ttk.Entry(w, textvariable=v, show="●", width=48, font=F9)
        e.pack(fill="x")
        tk.Label(w, text="키는 이 PC의 내 윈도우 계정으로 잠가서 저장합니다.", bg=self.bg, fg="#888", font=F8).pack(anchor="w", pady=(4, 10))
        f = tk.Frame(w, bg=self.bg)
        f.pack(fill="x")

        def save(text):
            try:
                N.save_key(text)
            except OSError as x:
                messagebox.showerror(self.title, f"키를 저장하지 못했습니다.\n{x}", parent=w)
                return
            w.destroy()
        self.app._btn(f, "저장", lambda: v.get().strip() and save(v.get()), primary=True)
        if where == "app":
            self.app._btn(f, "저장한 키 지우기", lambda: save(""))
        self.app._btn(f, "닫기", w.destroy)
        w.bind("<Escape>", lambda _e: w.destroy())
        e.bind("<Return>", lambda _e: v.get().strip() and save(v.get()))
        w.update_idletasks()
        w.geometry(f"+{self.d.winfo_rootx() + 120}+{self.d.winfo_rooty() + 120}")
        w.grab_set()
        e.focus_set()
        self.d.wait_window(w)
        if not self.d.winfo_exists():
            return False
        self.d.grab_set()
        self._show_ai()
        return bool(N.find_key()[0])

    # ---------------------------------------------------------------- 하나씩 확인, 바꾸기
    def _need_read(self, then) -> bool:
        """사진 내용으로 짓는데 아직 읽지 않았으면 읽을지 묻는다. 여기서 멈춰야 하면 True."""
        if self.busy:
            messagebox.showinfo(self.title, "사진 내용을 읽는 중입니다. 끝난 뒤에 해 주세요.", parent=self.d)
            return True
        if "{내용}" in self.app.v_pattern.get() and not self.contents:
            if messagebox.askyesno(self.title, "아직 사진 내용을 읽지 않았습니다. 지금 읽을까요?", parent=self.d):
                self.read(then)
            return True
        return False

    def open_review(self, at: int | None = None):
        if not self.plan or self._need_read(lambda: self.open_review(at)):
            return
        if at is None:  # 아직 확인하지 않은 첫 사진부터
            at = next((i for i, (a, _b) in enumerate(self.plan) if a not in self.state), 0)
        self.review = Review(self, at)

    def go(self):
        if not self.plan or self._need_read(self.go):
            return
        ok, left = [a for a, _ in self.plan if self.state.get(a) == "ok"], [a for a, _ in self.plan if a not in self.state]
        plan = self.plan
        if ok and left:
            ans = messagebox.askyesnocancel(self.title, f"확인한 {len(ok)}장만 바꿀까요?\n\n[예] 확인한 {len(ok)}장만 바꿉니다\n"
                                            f"[아니요] 아직 확인하지 않은 {len(left)}장도 함께 바꿉니다", parent=self.d)
            if ans is None:
                return
            if ans:
                plan = self.make_plan(only_ok=True)
        todo = sum(a != b for a, b in plan)
        if not todo:
            messagebox.showinfo(self.title, "바꿀 이름이 없습니다.", parent=self.d)
            return
        if not (ok and left):
            blank = sum(not s.name for s in self.contents.values()) if "{내용}" in self.app.v_pattern.get() else 0
            more = f"\n내용을 알아내지 못한 {blank}장은 내용 없이 바뀝니다." if blank and not self.classing else ""
            rest = sum(a == b and self.state.get(a) != "skip" for a, b in plan) if self.classing else 0
            if rest:
                more = f"\n분류하지 않은 {rest}장은 이름을 그대로 둡니다."
            weak = sum(bool(s.name) and not s.sure and k not in self.state for k, s in self.contents.items()) if "{내용}" in self.app.v_pattern.get() else 0
            if weak:
                more += f"\n? 표시가 있는 {weak}장은 이름이 맞지 않을 수 있습니다. [하나씩 확인하기]로 볼 수 있습니다."
            if not messagebox.askyesno(self.title, f"{todo}장의 이름을 바꿉니다. 계속할까요?{more}", parent=self.d):
                return
        self.apply(plan)

    def apply(self, plan):
        app = self.app
        try:
            n = P.apply_rename(plan)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(self.title, f"이름을 바꾸지 못했습니다.\n\n{e}", parent=self.d)
            if getattr(e, "left", None):  # 이름이 달라진 파일이 있으면 목록을 다시 읽는다
                self.d.destroy()
                app._info_cache.clear()
                app.load_folder(app.folder)
            return
        self.d.destroy()
        app._info_cache.clear()
        cur = dict(plan).get(app.files[app.cur]) if 0 <= app.cur < len(app.files) else None
        app.load_folder(app.folder, select=cur)
        app._msg(f"{n}장의 이름을 바꿨습니다.")


class Review:
    """사진을 크게 보며 새 이름을 하나씩 확인하는 창."""

    def __init__(self, owner: RenameDialog, at: int):
        self.o, app, bg = owner, owner.app, owner.bg
        self.order = [a for a, _b in owner.plan]
        self.i = max(0, min(at, len(self.order) - 1))
        self._img = self._src = self._ph = None
        self.w, body, foot = app._dialog("하나씩 확인하기", 900, 720)
        self.w.transient(owner.d)
        self.w.bind("<Destroy>", self._closed, add="+")
        self.head = tk.Label(body, bg=bg, fg="#333", font=F9B, anchor="w")
        self.head.pack(fill="x")
        low = tk.Frame(body, bg=bg)
        low.pack(side="bottom", fill="x")
        self.cv = tk.Canvas(body, bg="#e4e6ea", highlightthickness=0)
        self.cv.pack(fill="both", expand=True, pady=(4, 8))
        self.cv.bind("<Configure>", lambda e: self._draw())
        self.chips = tk.Frame(low, bg=bg)
        self.chips.pack(fill="x")
        r = app._label_row(low, "새 이름")
        self.v = tk.StringVar()
        self.e = ttk.Entry(r, textvariable=self.v, font=("Malgun Gothic", 11))
        self.e.pack(side="left", fill="x", expand=True)
        self.ext = tk.Label(r, bg=bg, fg="#555", font=F10)
        self.ext.pack(side="left", padx=(4, 0))
        tk.Label(low, text="Enter: 확인하고 다음  ·  Page Up / Page Down: 앞뒤 사진 보기", bg=bg, fg="#888", font=F8).pack(anchor="w")
        self.ok_btn = app._btn(foot, "확인하고 다음", self.ok, primary=True)
        app._btn(foot, "이 사진은 그대로 두기", self.skip)
        b = app._btn(foot, "◀ 이전", lambda: self.move(-1))
        b.pack_configure(side="left")
        b = app._btn(foot, "다음 ▶", lambda: self.move(1))
        b.pack_configure(side="left")
        self.w.bind("<Return>", lambda e: self.ok())
        self.w.bind("<Prior>", lambda e: self.move(-1))
        self.w.bind("<Next>", lambda e: self.move(1))
        self.show()

    @property
    def path(self) -> Path:
        return self.order[self.i]

    def _auto(self) -> Path:
        """지금 사진의 새 이름 (그대로 두기로 한 사진은 바꾼다면 될 이름)."""
        o, p = self.o, self.path
        keep = o.state.pop(p, None)
        try:
            return dict(o.make_plan())[p]
        finally:
            if keep:
                o.state[p] = keep

    def show(self):
        o, p = self.o, self.path
        st = {"ok": "  ✓ 확인함", "skip": "  – 그대로 두기로 함"}.get(o.state.get(p), "")
        self.head.configure(text=f"{self.i + 1} / {len(self.order)}    지금 이름: {p.name}{st}")
        new = self._auto()
        self.first = new.stem
        self.v.set(new.stem)
        self.ext.configure(text=new.suffix)
        for c in self.chips.winfo_children():
            c.destroy()
        if o.classing:
            b = tk.Menubutton(self.chips, text="모든 분류 ▾", font=F9, relief="flat", bd=0, padx=8, pady=3, cursor="hand2", bg="#d5e4f7", activebackground="#c3d8f2")
            b["menu"] = o._class_menu(b, self.pick)
            b.pack(side="right", padx=2)
            before = o.contents.get(self.order[self.i - 1]) if self.i else None
            if before and before.name:
                tk.Button(self.chips, text="앞 사진과 같게", font=F9, relief="flat", bd=0, padx=8, pady=2, cursor="hand2", bg="#d5e4f7",
                          command=lambda: self.pick(before.name)).pack(side="right", padx=2)
        s = o.contents.get(p)
        if s is not None and "{내용}" in o.app.v_pattern.get():
            tip = "사진 내용" if s.sure else "사진 내용 (확실하지 않음)"
            tk.Label(self.chips, text=tip, bg=o.bg, fg="#333" if s.sure else "#b35c00", font=F9B).pack(side="left", padx=(0, 8))
            self.w.update_idletasks()
            wide = self.chips.winfo_width() if self.chips.winfo_width() > 50 else 860
            for k, c in enumerate([x for x in [s.name, *s.others] if x]):
                b = tk.Button(self.chips, text=BF.short(c) if o.bf else c, font=F9, relief="flat", bd=0, padx=8, pady=2, cursor="hand2",
                          bg="#ffd9bf" if k == 0 else "#e7e9ee", command=lambda c=c: self.pick(c))
                if o.bf and k and sum(x.winfo_reqwidth() + 8 for x in self.chips.winfo_children()) > wide:
                    b.destroy()  # 자리가 모자라면 뒤 후보는 [모든 분류]에서 고른다
                    break
                b.pack(side="left", padx=2)
            if not s.name:
                tk.Label(self.chips, text="알아내지 못했습니다. 아래에 직접 써 주세요.", bg=o.bg, fg="#b35c00", font=F9).pack(side="left")
        self.ok_btn.configure(text="확인하고 마치기" if self.i == len(self.order) - 1 else "확인하고 다음")
        self._src = None
        self._draw()
        self.e.focus_set()
        self.e.icursor("end")

    def _draw(self):
        if self.cv.winfo_width() < 20:
            return
        if self._src != self.path:
            self._src = self.path
            try:
                self._img = P.thumbnail(self.path, 1400)
            except Exception:  # noqa: BLE001
                self._img = None
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        self.cv.delete("all")
        if self._img is None:
            self.cv.create_text(cw / 2, ch / 2, text="사진을 열 수 없습니다", font=F10, fill="#777")
            return
        k = min(cw / self._img.width, ch / self._img.height)
        self._ph = ImageTk.PhotoImage(self._img.resize((max(1, int(self._img.width * k)), max(1, int(self._img.height * k)))))
        self.cv.create_image(cw / 2, ch / 2, image=self._ph)

    def pick(self, c: str):
        """다른 후보를 누르면 그 말로 이름을 다시 짓는다."""
        self.o._set_name(self.path, c)
        self.show()

    def _keep_text(self) -> bool:
        """칸에 쓴 이름을 적어 둔다. 쓸 수 없는 이름이면 False."""
        t = self.v.get().strip()
        if t == self.first:
            return True
        if not t.strip(" ."):
            messagebox.showinfo(self.o.title, "새 이름을 써 주세요.", parent=self.w)
            return False
        self.o.manual[self.path] = P.safe_name(t)
        return True

    def ok(self):
        if self._keep_text():
            self.o.state[self.path] = "ok"
            self._next()

    def skip(self):
        self.o.state[self.path] = "skip"
        self._next()

    def _next(self):
        if self.i + 1 < len(self.order):
            self.i += 1
            self.show()
            return
        o = self.o
        left = next((k for k, p in enumerate(self.order) if p not in o.state), None)
        if left is not None:
            n = sum(p not in o.state for p in self.order)
            if messagebox.askyesno(o.title, f"아직 확인하지 않은 사진이 {n}장 있습니다. 이어서 볼까요?", parent=self.w):
                self.i = left
                self.show()
                return
            self.w.destroy()
            return
        self.w.destroy()
        o.go()

    def move(self, step: int):
        if 0 <= self.i + step < len(self.order) and self._keep_text():
            self.i += step
            self.show()

    def _closed(self, e):
        if e.widget is self.w and self.o.d.winfo_exists():
            self.o.review = None
            self.o.refresh()
            self.o.d.after(30, lambda: self.o.d.winfo_exists() and self.o.review is None and self.o.d.grab_set())
