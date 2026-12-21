"""사진을 읽어 이름이나 설명을 얻는 칸과, 한 장씩 크게 보며 확인하는 창. 이름 바꾸기와 사진대지가 함께 쓴다."""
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
PICK, SOFT = "#2F64AD", "#eef3fa"   # 고른 후보, 다른 후보 (app.py 기능 창 색과 같음)
ENGINES = ("PC", "온라인")
ABOUT = {"PC": "사진이 이 PC 밖으로 나가지 않습니다. 건축 현장에서 자주 찍는 주제 {n}가지 중에서 고릅니다.",
         "온라인": "더 자세한 {what}을 짓습니다. 고른 사진을 작게 줄여 구글로 보냅니다(촬영 위치·날짜 정보는 빼고)."}
ABOUT_BF = {"PC": "내 PC에서 분석합니다(사진이 밖으로 나가지 않음). 틀릴 수 있으니 결과를 확인해 주세요. 평가범주를 정해 주면 항목은 훨씬 잘 고릅니다.",
            "온라인": "앞뒤 사진까지 이어서 보고 고릅니다. 고른 사진을 작게 줄여 구글로 보냅니다(촬영 위치·날짜 정보는 빼고)."}


class PhotoReader:
    """사진 내용을 읽는 칸이 있는 창. 이어받는 쪽은 refresh, _selected, _to_read, _drop_text 를 채운다."""
    READ = "사진 분석하기"
    AGAIN = "다시 분석하기"
    WHAT = "이름"

    def _init_reader(self, app, bg: str, name: str):
        self.app, self.bg, self.title = app, bg, name
        self.contents: dict[Path, N.Suggestion] = {}   # 사진 내용 (지금 고른 이름 종류의 것)
        self._other: dict[Path, N.Suggestion] = {}     # 다른 이름 종류로 읽어 둔 것
        self.pins: dict[Path, str] = {}                # 사람이 정한 BF 평가범주 (항목은 사진을 보고 고른다)
        self.state: dict[Path, str] = {}               # "ok" 확인함, "skip" 그대로 둠
        self.busy = False
        self._stop = False
        self.review: PhotoReview | None = None
        self.can_bf = app.v_work.get() == BF.WORK
        self.v_kind = tk.StringVar(value="일반" if not self.can_bf or app.cfg.get("name_kind") == "일반" else "BF")
        self.v_num = tk.BooleanVar(value=bool(app.cfg.get("bf_number", True)))
        eng = app.cfg.get("name_engine")
        self.v_eng = tk.StringVar(value=eng if eng in ENGINES else ENGINES[0])

    def _watch(self, d: tk.Toplevel):
        self.d = d
        d.bind("<Destroy>", lambda e: e.widget is d and setattr(self, "_stop", True), add="+")

    def _build_ai(self, ai):
        app = self.app
        if self.can_bf:
            r = app._label_row(ai, "분류 기준")
            app._choices(r, self.v_kind, ("BF", "일반"), width=12, cols=2, labels=["BF 평가항목", "일반 이름"]).pack(side="left")
            self.num_btn = tk.Checkbutton(r, text="항목 번호도 (1.1.1)", variable=self.v_num, bg=ai["bg"], activebackground=ai["bg"], font=F9)
            self.num_btn.pack(side="left", padx=8)
        r = app._label_row(ai, "분석 방법")
        app._choices(r, self.v_eng, ENGINES, width=12, cols=2, labels=["내 PC", "Gemini (온라인)"]).pack(side="left")
        self.key_btn = app._btn(r, "키 넣기", self.ask_key, side="left", small=True)
        self.key_btn.pack_forget()
        r = tk.Frame(ai, bg=ai["bg"])
        r.pack(fill="x", pady=(6, 0))
        self.read_btn = app._btn(r, self.READ, self.read, side="left", small=True)
        self.read_btn.pack_configure(padx=(0, 4))
        self.set_btn = app._btn(r, "직접 분류 ▾", lambda: self._popup(self.set_btn, self.set_bf, self.set_group), side="left", small=True)
        self.prog = tk.Label(r, bg=ai["bg"], fg="#1f5aa6", font=F9, anchor="w")
        self.prog.pack(side="left", padx=10, fill="x", expand=True)
        self.about = tk.Label(ai, bg=ai["bg"], fg="#59677A", font=F8, anchor="w", justify="left", wraplength=640)
        self.about.pack(fill="x", pady=(4, 0))
        for v, f in ((self.v_eng, lambda: self._engine_changed()), (self.v_kind, lambda: self._kind_changed()), (self.v_num, lambda: self._num_changed())):
            v.trace_add("write", lambda *_a, f=f: self.d.winfo_exists() and f())

    def _show_ai(self):
        eng = self.v_eng.get()
        self.about.configure(text=ABOUT_BF[eng] if self.bf else ABOUT[eng].format(n=len(N.subjects()[0]), what=self.WHAT))
        self.read_btn.configure(text="멈추기" if self.busy else self.AGAIN if self.contents else self.READ)
        if self.bf:
            self.set_btn.pack(side="left", padx=(6, 0), after=self.read_btn)
        else:
            self.set_btn.pack_forget()
        if self.can_bf:
            self.num_btn.configure(state="normal" if self.bf else "disabled")
        if eng == "온라인":
            self.key_btn.pack(side="left", padx=8)
            self.key_btn.configure(text="키 바꾸기" if N.find_key()[0] else "키 넣기")
        else:
            self.key_btn.pack_forget()

    @property
    def bf(self) -> bool:
        return self.v_kind.get() == "BF"

    def _kind_changed(self):
        """BF 분류와 일반 이름은 따로 읽어 둔다."""
        if self.busy:
            self._stop = True
        self.app.cfg["name_kind"] = self.v_kind.get()
        self.contents, self._other = self._other, self.contents
        self._kind_reset()
        self.prog.configure(text="")
        self._show_ai()
        self.refresh()

    def _kind_reset(self):
        self.state = {k: v for k, v in self.state.items() if v == "skip"}

    def _num_changed(self):
        self.app.cfg["bf_number"] = bool(self.v_num.get())
        self.refresh()

    def _engine_changed(self):
        self.app.cfg["name_engine"] = self.v_eng.get()
        self._show_ai()

    def _class_menu(self, parent, pick, pick_group) -> tk.Menu:
        """평가부문 → 평가범주 → 평가항목으로 펴지는 메뉴."""
        m = tk.Menu(parent, tearoff=0, font=F9)
        for a, (part, _subs) in BF.TREE.items():
            k = tk.Menu(m, tearoff=0, font=F9)
            for g, (p, name) in BF.GROUPS.items():
                if p != part:
                    continue
                j, codes = tk.Menu(k, tearoff=0, font=F9), BF.group_items(g)
                if len(codes) > 1:
                    j.add_command(label="항목은 사진을 보고 고르기", command=lambda g=g: pick_group(g))
                    j.add_separator()
                for c in codes:
                    j.add_command(label=f"{c} {BF.ITEMS[c][2]}", command=lambda c=c: pick(BF.NAMES[c]))
                k.add_cascade(label=f"{g} {name}", menu=j)
            m.add_cascade(label=f"{a}. {part}", menu=k)
        return m

    def _popup(self, w, pick, pick_group):
        m = self._class_menu(w, pick, pick_group)
        try:
            m.tk_popup(w.winfo_rootx(), w.winfo_rooty() + w.winfo_height())
        finally:
            m.grab_release()

    def set_bf(self, name: str):
        """목록에서 고른 사진들의 평가항목을 한꺼번에 정한다. 사람이 정한 것이므로 확인한 것으로 본다."""
        sel = self._selected()
        if not sel:
            return
        for p in sel:
            self._set_name(p, name)
            self.state[p] = "ok"
        self._show_ai()
        self.refresh()

    def set_group(self, g: str, sel: list[Path] | None = None):
        """평가범주만 정하고 평가항목은 사진마다 그 안에서 고르게 한다."""
        if self.busy:
            messagebox.showinfo(self.title, "사진 내용을 읽는 중입니다. 끝난 뒤에 해 주세요.", parent=self.d)
            return
        sel = self._selected() if sel is None else sel
        left = []
        for p in sel:
            s = self.contents.get(p)
            got = s.inside(g) if s and s.within else None
            if got is None:  # 아직 PC 안에서 읽지 않은 사진
                left.append(p)
                continue
            self._pin(p, g, got)
        if left:
            self.read(paths=left, pin=g)
        self._show_ai()
        self.refresh()

    def _pin(self, p: Path, g: str, s: N.Suggestion):
        self.pins[p] = g
        self.contents[p] = s
        self.state.pop(p, None)
        self._drop_text(p)

    def _set_name(self, p: Path, name: str):
        s = self.contents.get(p) or N.Suggestion("")
        self.contents[p] = N.Suggestion(name, [x for x in [s.name, *s.others] if x and x != name][:4], True, s.within)
        self.pins.pop(p, None)
        self._drop_text(p)

    # ---------------------------------------------------------------- 사진 내용 읽기
    def _call(self, fn):
        """다른 실에서 화면을 바꿀 때."""
        self.app.q.put(("call", lambda: self.d.winfo_exists() and fn()))

    def read(self, then=None, paths: list[Path] | None = None, pin: str = ""):
        """사진 내용을 읽는다. pin 이 있으면 paths 만 PC 안에서 읽어 그 평가범주 안에서 항목을 고른다."""
        if self.busy:  # 읽는 중에는 같은 단추가 [멈추기]
            self._stop = True
            self.prog.configure(text="멈추는 중…")
            return
        eng, bf = "PC" if pin else self.v_eng.get(), self.bf
        paths = paths or self._to_read(bf)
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
                if bf != self.bf or (bf and not pin and self.state.get(p) == "ok"):  # 그사이 종류를 바꿨거나 직접 정한 사진
                    return
                g = pin or (self.pins.get(p, "") if bf else "")
                if g:  # 평가범주는 사람이 정한 대로 둔다
                    inside = s.inside(g)
                    if inside:
                        self._pin(p, g, inside)
                else:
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
        self.read_btn.configure(text=self.AGAIN if self.contents else self.READ)
        text = "멈췄습니다" if self._stop else f"{self.done_n}장을 읽었습니다"
        self.refresh()
        weak = self._weak_count()
        self.prog.configure(text=text + (f" · ? 표시 {weak}장은 확인해 주세요" if weak else ""))
        if err is not None:
            self.prog.configure(text=f"{self.done_n} / {total}장까지 읽음")
            messagebox.showwarning(self.title, str(err), parent=self.d)
            if isinstance(err, N.NeedKey):
                self.ask_key()
        elif then and not self._stop:
            then()

    def _weak_count(self) -> int:
        return sum(not s.sure for s in self.contents.values())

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
        now = {"app": "B급뷰에 저장한 키를 쓰고 있습니다. 바꿀 때만 넣어 주세요.",
               "pc": "이 PC에 저장된 키(GEMINI_API_KEY)를 쓰고 있습니다. 바꿀 때만 넣어 주세요."}.get(
            where, "온라인 AI를 쓰려면 구글에서 만든 키가 필요합니다. 무료로 만들 수 있습니다.")
        tk.Label(w, text=now, bg=self.bg, fg="#202936", font=F9, justify="left", wraplength=380).pack(anchor="w", pady=(0, 8))
        v = tk.StringVar()
        e = ttk.Entry(w, textvariable=v, show="●", width=48, font=F9)
        e.pack(fill="x", ipady=2)
        r = tk.Frame(w, bg=self.bg)
        r.pack(fill="x", pady=(6, 12))
        lk = tk.Label(r, text="구글에서 키 만들기", bg=self.bg, fg="#2F64AD", font=F9, cursor="hand2")
        lk.pack(side="left")
        lk.bind("<Button-1>", lambda e: webbrowser.open(N.KEY_PAGE))
        tk.Label(r, text="내 윈도우 계정으로 잠가 저장합니다", bg=self.bg, fg="#59677A", font=F8).pack(side="right")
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


class PhotoReview:
    """사진을 크게 보며 하나씩 확인하는 창의 바탕. 이어받는 쪽은 show, _keep_text 를 채운다.

    [다음]과 [확인(OK)]은 지금 사진을 확인한 것으로 적는다. [다음]은 다음 사진으로, [확인(OK)]은 창을 닫고 끝낸다.
    """

    def __init__(self, owner: PhotoReader, order: list[Path], at: int, title: str, label: str):
        self.o, app, bg = owner, owner.app, owner.bg
        self.app, self.order = app, order
        self.i = max(0, min(at, len(self.order) - 1))
        self._img = self._src = self._ph = None
        self.w, body, foot = app._dialog(title, 900, 720)
        self.foot = foot
        self.w.transient(owner.d)
        self.w.bind("<Destroy>", self._closed, add="+")
        top = tk.Frame(body, bg=bg)
        top.pack(fill="x")
        self.count = tk.Label(top, bg=bg, fg=PICK, font=("Malgun Gothic", 11, "bold"))
        self.count.pack(side="left")
        self.head = tk.Label(top, bg=bg, fg="#59677A", font=F9, anchor="w")
        self.head.pack(side="left", fill="x", expand=True, padx=(12, 0), pady=(2, 0))
        self.bar = tk.Frame(top, bg="#dde2e9", height=4, width=200)
        self.bar.pack(side="right", pady=(6, 0))
        self.bar.pack_propagate(False)
        self.bar_fill = tk.Frame(self.bar, bg=PICK, width=1)
        self.bar_fill.pack(side="left", fill="y")
        low = tk.Frame(body, bg=bg)
        low.pack(side="bottom", fill="x")
        self.cv = tk.Canvas(body, bg="#e9ebee", highlightthickness=0)
        self.cv.pack(fill="both", expand=True, pady=(4, 8))
        self.cv.bind("<Configure>", lambda e: self._draw())
        self.chips = tk.Frame(low, bg=bg)
        self.chips.pack(fill="x")
        self.items = tk.Frame(low, bg=bg)   # BF: 같은 평가범주의 평가항목
        self.items.pack(fill="x")
        r = app._label_row(low, label)
        self.v = tk.StringVar()
        self.e = ttk.Entry(r, textvariable=self.v, font=("Malgun Gothic", 11))
        self.e.pack(side="left", fill="x", expand=True)
        self.ext = tk.Label(r, bg=bg, fg="#555", font=F10)
        self.ext.pack(side="left", padx=(4, 0))
        tk.Label(low, text="Enter: 다음 (마지막 사진에서는 확인)  ·  Page Up / Page Down: 이전 / 다음", bg=bg, fg="#59677A", font=F8).pack(anchor="w")
        self.ok_btn = app._btn(foot, "확인(OK)", self.ok, primary=True)
        self.prev_btn, self.next_btn = app._btn(foot, "◀ 이전", self.prev), app._btn(foot, "다음 ▶", self.next)
        for b in (self.prev_btn, self.next_btn):
            b.pack_configure(side="left")
        self.w.bind("<Return>", lambda e: self.ok() if self.last else self.next())
        self.w.bind("<Prior>", lambda e: self.prev())
        self.w.bind("<Next>", lambda e: self.next())

    @property
    def path(self) -> Path:
        return self.order[self.i]

    @property
    def last(self) -> bool:
        return self.i == len(self.order) - 1

    def _clear_chips(self):
        for c in [*self.chips.winfo_children(), *self.items.winfo_children()]:
            c.destroy()
        self.items.configure(height=1)

    def _side_chip(self, text: str, command):
        tk.Button(self.chips, text=text, font=F9, relief="flat", bd=0, padx=8, pady=2, cursor="hand2", bg="white", fg="#202936",
                  activebackground=SOFT, highlightthickness=1, highlightbackground="#c3c8cf", highlightcolor="#c3c8cf",
                  command=command).pack(side="right", padx=2)

    def _menu_chip(self, text: str) -> tk.Menubutton:
        b = tk.Menubutton(self.chips, text=text, font=F9, relief="flat", bd=0, padx=8, pady=3, cursor="hand2", bg=SOFT, activebackground="#dbe7f7")
        b.pack(side="right", padx=2)
        return b

    def _class_chip(self):
        b = self._menu_chip("모든 분류 ▾")
        b["menu"] = self.o._class_menu(b, self.pick, self.pick_group)

    def _show_candidates(self, s: N.Suggestion, hint: str, items: bool):
        """AI가 고른 것과 다른 후보를 단추로. items 이면 같은 평가범주의 항목을 아랫줄에 모두 보여 준다."""
        o = self.o
        if items:
            now = BF.CODES[s.name]
            tk.Label(self.items, text=f"{BF.group(now)} {BF.ITEMS[now][1]}", bg=o.bg, fg="#333", font=F9B).pack(side="left", padx=(0, 6), pady=(4, 2))
            for c in BF.group_items(BF.group(now)):
                tk.Button(self.items, text=BF.ITEMS[c][2], font=F8, relief="flat", bd=0, padx=5, pady=2, cursor="hand2",
                          bg=PICK if c == now else SOFT, fg="white" if c == now else "#234", activebackground="#dbe7f7",
                          command=lambda c=c: self.pick(BF.NAMES[c])).pack(side="left", padx=1, pady=(4, 2))
        tip = "사진 내용" if s.sure else "사진 내용 (확실하지 않음)"
        tk.Label(self.chips, text=tip, bg=o.bg, fg="#333" if s.sure else "#b35c00", font=F9B).pack(side="left", padx=(0, 8))
        self.w.update_idletasks()
        wide = self.chips.winfo_width() if self.chips.winfo_width() > 50 else 860
        cand = [x for x in [s.name, *s.others] if x]
        if o.bf and s.name in BF.CODES:  # 같은 범주의 항목은 아랫줄에 다 있다
            g = BF.group(BF.CODES[s.name])
            cand = [s.name, *(x for x in cand[1:] if x in BF.CODES and BF.group(BF.CODES[x]) != g)]
        for k, c in enumerate(cand):
            b = tk.Button(self.chips, text=BF.short(c) if o.bf else c, font=F9, relief="flat", bd=0, padx=8, pady=2, cursor="hand2",
                          bg=PICK if k == 0 else SOFT, fg="white" if k == 0 else "#234", activebackground="#dbe7f7",
                          command=lambda c=c: self.pick(c))
            if k and sum(x.winfo_reqwidth() + 8 for x in self.chips.winfo_children()) > wide:
                b.destroy()  # 자리가 모자라면 뒤 후보는 메뉴에서 고른다
                break
            b.pack(side="left", padx=2)
        if not s.name:
            tk.Label(self.chips, text=f"알아내지 못했습니다. {hint}", bg=o.bg, fg="#b35c00", font=F9).pack(side="left")

    def _shown(self):
        n = len(self.order)
        self.count.configure(text=f"{self.i + 1} / {n}")
        self.bar_fill.configure(width=max(1, round(200 * (self.i + 1) / max(1, n))))
        self.prev_btn.configure(state="normal" if self.i else "disabled")
        self.next_btn.configure(state="disabled" if self.last else "normal")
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
        if self.o.state.get(self.path) == "skip":  # 그대로 두기로 했다가 이름을 고른 사진
            del self.o.state[self.path]
        self.show()

    def pick_group(self, g: str):
        s = self.o.contents.get(self.path)
        got = s.inside(g) if s else None
        if got is None:  # 온라인으로 읽었거나 아직 읽지 않은 사진은 첫 항목으로 두고 아랫줄에서 고르게 한다
            self.pick(BF.NAMES[BF.group_items(g)[0]])
            return
        self.o._pin(self.path, g, got)
        self.show()

    def _confirm(self) -> bool:
        """지금 사진을 확인한 것으로 적는다. 그대로 두기로 한 사진은 그대로 둔다."""
        if not self._keep_text():
            return False
        if self.o.state.get(self.path) != "skip":
            self.o.state[self.path] = "ok"
        return True

    def prev(self):
        if self.i and self._keep_text():
            self.i -= 1
            self.show()

    def next(self):
        if not self.last and self._confirm():
            self.i += 1
            self.show()

    def ok(self):
        if self._confirm():
            self.w.destroy()

    def _closed(self, e):
        if e.widget is self.w and self.o.d.winfo_exists():
            self.o.review = None
            self.o.refresh()
            self.o.d.after(30, lambda: self.o.d.winfo_exists() and self.o.review is None and self.o.d.grab_set())
