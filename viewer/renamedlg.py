"""이름 일괄 바꾸기 창: 형식대로 또는 사진 내용으로 이름을 짓고, 한꺼번에 바꾸거나 하나씩 확인한다."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import bfclass as BF
import photocore as P
import photoname as N
from readpanel import ENGINES, F8, F9, F9B, F10, PhotoReader, PhotoReview  # noqa: F401

PLAIN = "{현장}_{날짜}_{번호}"
CONTENT = "{날짜}_{내용}_{번호}"
CONTENT_BF = "{내용}"              # BF: 평가범주 번호(1.1), 같은 이름은 뒤에 (1), (2)
OLD_BF = "{내용}_{번호}"            # 1.7.5까지 BF에 쓰던 형식


class RenameDialog(PhotoReader):
    def __init__(self, app, files: list[Path], bg: str, name: str):
        self._init_reader(app, bg, name)
        self.infos = [app._info(f) for f in files]
        self.manual: dict[Path, str] = {}              # 사용자가 직접 고친 이름
        self.plan: list[tuple[Path, Path]] = []
        d, body, foot = app._dialog("이름 일괄 바꾸기", 720, 720 if self.can_bf else 690)
        self._watch(d)
        self._build(body, foot)
        if self.bf and app.v_pattern.get() == OLD_BF:
            app.v_pattern.set(CONTENT_BF)
        self.refresh()

    # ---------------------------------------------------------------- 화면
    def _build(self, body, foot):
        app, bg = self.app, self.bg
        if not app.v_site.get() and app.folder:
            app.v_site.set(app.folder.name)
        self.v_mode = tk.StringVar(value="내용" if "{내용}" in app.v_pattern.get() else "형식")
        self.v_start, self.v_dig, self.v_time = tk.IntVar(value=1), tk.IntVar(value=3), tk.BooleanVar(value=True)
        rc = app.cfg.get("rename_rules", {})
        self.v_find, self.v_repl = tk.StringVar(value=rc.get("find", "")), tk.StringVar(value=rc.get("repl", ""))
        self.v_pre, self.v_suf = tk.StringVar(value=rc.get("prefix", "")), tk.StringVar(value=rc.get("suffix", ""))
        self.v_space = tk.StringVar(value=rc.get("space", "그대로") if rc.get("space") in P.SPACE_MODES else "그대로")
        r = tk.Frame(body, bg=bg)
        r.pack(fill="x", pady=(0, 10))
        app._choices(r, self.v_mode, ("형식", "내용"), width=14, cols=2, labels=["형식으로", "사진 내용으로"]).pack(side="left")

        ai = app._card(body)
        self.ai = ai.outer   # 사진 내용으로 지을 때만 보인다
        self.ai.pack_forget()
        self._build_ai(ai)
        if self.can_bf:  # 파일 이름에는 평가범주 번호(1.1)만 넣으므로 항목 번호 칸은 쓰지 않는다 (사진대지에는 그대로)
            self.num_btn.pack_forget()

        self.after_ai = tk.Frame(body, bg=bg)
        self.after_ai.pack(fill="both", expand=True)
        low = self.after_ai
        nc = app._card(low)
        self.site_row = app._label_row(nc, "현장 이름")
        ttk.Entry(self.site_row, textvariable=app.v_site, font=F10).pack(side="left", fill="x", expand=True)
        self.pat_row = r = app._label_row(nc, "이름 형식")
        self.cb = ttk.Combobox(r, textvariable=app.v_pattern, font=F10)
        self.cb.pack(side="left", fill="x", expand=True)
        save = tk.Label(r, text="형식 저장", bg="white", fg="#2F64AD", font=F9, cursor="hand2")
        save.pack(side="left", padx=(8, 0))
        save.bind("<Button-1>", lambda e: self._save_preset())
        # 넣을 말 단추: 누르면 이름 형식 칸의 글자 놓는 자리에 들어간다 ({날짜}를 직접 칠 필요 없음)
        self.chips = tk.Frame(nc, bg="white")
        tk.Label(self.chips, text="", bg="white", width=12).pack(side="left")
        for label, tok in P.TOKEN_CHIPS:
            c = tk.Label(self.chips, text=f"+ {label}", bg="#eef3fa", fg="#2F64AD", font=F9, padx=6, pady=1, cursor="hand2")
            c.pack(side="left", padx=(4, 0))
            c.bind("<Button-1>", lambda e, t=tok: self._insert(t))
        self.pat_tip = app._hint(nc, f"넣을 수 있는 말: {P.RENAME_TOKENS}")
        self.num_row = r = app._label_row(nc, "번호")   # 평소에는 한 줄 요약, [바꾸기]를 누르면 칸이 열린다
        self.num_sum = tk.Label(r, bg="white", fg="#202936", font=F9)
        self.num_sum.pack(side="left")
        self.num_link = tk.Label(r, text="바꾸기", bg="white", fg="#2F64AD", font=F9, cursor="hand2")
        self.num_link.pack(side="left", padx=(10, 0))
        self.num_link.bind("<Button-1>", lambda e: self._toggle_num())
        self.num_box = tk.Frame(nc, bg="white")
        tk.Label(self.num_box, text="시작", bg="white", font=F9, width=12, anchor="e").pack(side="left")
        ttk.Spinbox(self.num_box, from_=0, to=99999, textvariable=self.v_start, width=6).pack(side="left", padx=(4, 10))
        tk.Label(self.num_box, text="자릿수", bg="white", font=F9).pack(side="left")
        ttk.Spinbox(self.num_box, from_=1, to=6, textvariable=self.v_dig, width=4).pack(side="left", padx=(2, 10))
        tk.Checkbutton(self.num_box, text="찍은 순서대로 번호", variable=self.v_time, bg="white", activebackground="white", font=F9).pack(side="left")
        self._num_open = False
        # 빠르게 고치기: 찾아 바꾸기 · 앞뒤에 붙이기 · 띄어쓰기 (평소에는 한 줄 요약)
        self.rule_row = r = app._label_row(nc, "더 고치기")
        self.rule_sum = tk.Label(r, bg="white", fg="#202936", font=F9)
        self.rule_sum.pack(side="left")
        self.rule_link = tk.Label(r, text="열기", bg="white", fg="#2F64AD", font=F9, cursor="hand2")
        self.rule_link.pack(side="left", padx=(10, 0))
        self.rule_link.bind("<Button-1>", lambda e: self._toggle_rule())
        self.rule_box = tk.Frame(nc, bg="white")
        r1 = tk.Frame(self.rule_box, bg="white")
        r1.pack(fill="x", pady=1)
        tk.Label(r1, text="찾을 말", bg="white", font=F9, width=12, anchor="e").pack(side="left")
        ttk.Entry(r1, textvariable=self.v_find, width=14, font=F9).pack(side="left", padx=(4, 4))
        tk.Label(r1, text="→ 바꿀 말", bg="white", font=F9).pack(side="left")
        ttk.Entry(r1, textvariable=self.v_repl, width=14, font=F9).pack(side="left", padx=(4, 0))
        r2 = tk.Frame(self.rule_box, bg="white")
        r2.pack(fill="x", pady=1)
        tk.Label(r2, text="앞에 붙이기", bg="white", font=F9, width=12, anchor="e").pack(side="left")
        ttk.Entry(r2, textvariable=self.v_pre, width=14, font=F9).pack(side="left", padx=(4, 4))
        tk.Label(r2, text="뒤에 붙이기", bg="white", font=F9).pack(side="left")
        ttk.Entry(r2, textvariable=self.v_suf, width=14, font=F9).pack(side="left", padx=(4, 0))
        r3 = tk.Frame(self.rule_box, bg="white")
        r3.pack(fill="x", pady=(1, 2))
        tk.Label(r3, text="띄어쓰기", bg="white", font=F9, width=12, anchor="e").pack(side="left", padx=(0, 4))
        app._choices(r3, self.v_space, P.SPACE_MODES, width=7, cols=3)
        clear = tk.Label(r3, text="모두 비우기", bg="white", fg="#2F64AD", font=F9, cursor="hand2")
        clear.pack(side="left", padx=(12, 0))
        clear.bind("<Button-1>", lambda e: [v.set("") for v in (self.v_find, self.v_repl, self.v_pre, self.v_suf)]
                   + [self.v_space.set("그대로")])
        self._rule_open = any(rc.get(k) for k in ("find", "prefix", "suffix")) or rc.get("space", "그대로") != "그대로"
        self._name_rows = [self.site_row, self.pat_row, self.chips, self.pat_tip, self.num_row, self.num_box,
                           self.rule_row, self.rule_box]
        pc = app._card(low, "미리보기", expand=True)
        self.head = pc.title
        app._hint(pc, "줄을 두 번 누르면 사진을 보며 고칩니다.")
        box = tk.Frame(pc, bg="white", highlightthickness=1, highlightbackground="#d5d8de")
        box.pack(fill="both", expand=True, pady=(4, 0))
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
        undo = P.load_undo(app.folder)
        if undo:  # 마지막으로 바꾼 이름을 원래대로 (한 번)
            self.undo_btn = app._btn(foot, f"되돌리기 ({len(undo[1])}장)", self.undo, side="left")
        watch = [(app.v_pattern, self.refresh), (app.v_site, self.refresh), (self.v_start, self.refresh), (self.v_dig, self.refresh),
                 (self.v_time, self.refresh), (self.v_mode, self._mode_changed), (self.v_find, self.refresh),
                 (self.v_repl, self.refresh), (self.v_pre, self.refresh), (self.v_suf, self.refresh), (self.v_space, self.refresh)]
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
            self.ai.pack(fill="x", pady=(0, 10), before=self.after_ai)
        else:
            self.ai.pack_forget()
        mine = [p for p in self.app.cfg.get("rename_presets", []) if ("{내용}" in p) == on]
        self.cb.configure(values=mine + [p for p in P.PATTERNS if ("{내용}" in p) == on and p not in mine])
        super()._show_ai()

    def _insert(self, tok: str):
        """넣을 말 단추: 형식 칸의 글자 놓는 자리에 넣고, 앞에 글자가 있으면 _ 로 잇는다."""
        e = self.cb
        try:
            i = e.index("insert")
        except tk.TclError:
            i = len(e.get())
        text = e.get()
        before = text[:i]
        add = ("_" if before and not before.endswith(("_", "-", " ")) else "") + tok
        e.insert(i, add)
        e.icursor(i + len(add))
        e.focus_set()

    def _save_preset(self):
        pat = self.app.v_pattern.get().strip()
        if not pat:
            return
        ps = [p for p in self.app.cfg.get("rename_presets", []) if p != pat]
        self.app.cfg["rename_presets"] = [pat] + ps[:9]
        self._show_ai()
        self.app._msg(f"이름 형식 '{pat}' 을(를) 저장했습니다. 다음에는 형식 목록 맨 위에 있습니다.")

    def _toggle_rule(self):
        self._rule_open = not self._rule_open
        self._name_layout()

    def _rules(self) -> dict:
        return {"find": self.v_find.get(), "repl": self.v_repl.get(), "prefix": self.v_pre.get(),
                "suffix": self.v_suf.get(), "space": self.v_space.get()}

    def undo(self):
        got = P.load_undo(self.app.folder)
        if not got:
            messagebox.showinfo(self.title, "되돌릴 이름 바꾸기가 없습니다.", parent=self.d)
            return
        when, pairs = got
        ex = "\n".join(f"{a.name}  →  {b.name}" for a, b in pairs[:6]) + (f"\n… 외 {len(pairs) - 6}장" if len(pairs) > 6 else "")
        if not messagebox.askyesno(self.title, f"{when}에 바꾼 {len(pairs)}장의 이름을 원래대로 돌릴까요?\n\n{ex}", parent=self.d):
            return
        try:
            n = P.undo_rename()
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(self.title, f"되돌리지 못했습니다.\n\n{e}", parent=self.d)
            return
        app = self.app
        self.d.destroy()
        app._info_cache.clear()
        app.load_folder(app.folder)
        app._msg(f"{n}장의 이름을 원래대로 돌렸습니다.")

    def _toggle_num(self):
        self._num_open = not self._num_open
        self._name_layout()

    def _name_layout(self):
        """이름 형식에 쓰지 않는 칸은 숨긴다: {현장}이 없으면 현장 이름, {번호}가 없으면 번호."""
        pat = self.app.v_pattern.get()
        show = {self.site_row: "{현장}" in pat, self.pat_row: True, self.chips: self.v_mode.get() == "형식",
                self.pat_tip: False, self.num_row: "{번호}" in pat, self.num_box: "{번호}" in pat and self._num_open,
                self.rule_row: True, self.rule_box: self._rule_open}
        for w in self._name_rows:
            w.pack_forget()
        for w in self._name_rows:
            if show[w]:
                w.pack(fill="x", pady=3 if w is not self.pat_tip else (0, 2))
        try:
            start, dig = int(self.v_start.get()), int(self.v_dig.get())
        except (tk.TclError, ValueError):
            return
        order = "찍은 순서" if self.v_time.get() else "지금 순서"
        self.num_sum.configure(text=f"{str(start).zfill(dig)}부터  ·  {order}")
        self.num_link.configure(text="접기" if self._num_open else "바꾸기")
        r = self._rules()
        bits = [f"'{r['find']}' → '{r['repl']}'" if r["find"] else "", f"앞에 '{r['prefix']}'" if r["prefix"] else "",
                f"뒤에 '{r['suffix']}'" if r["suffix"] else "", f"띄어쓰기 {r['space']}" if r["space"] != "그대로" else ""]
        bits = [b for b in bits if b]
        self.rule_sum.configure(text="  ·  ".join(bits) if bits else "찾아 바꾸기 · 앞뒤에 붙이기 · 띄어쓰기",
                                fg="#202936" if bits else "#8a93a0")
        self.rule_link.configure(text="접기" if self._rule_open else "열기")
        if self.classing:
            self.pat_tip.configure(text="같은 번호가 여럿이면 1.1(1), 1.1(2)처럼 뒤에 번호를 붙입니다.")
            self.pat_tip.pack(fill="x", pady=(0, 2), after=self.pat_row)
        else:
            self.pat_tip.configure(text=f"넣을 수 있는 말: {P.RENAME_TOKENS}")

    @property
    def classing(self) -> bool:
        """BF 평가항목으로 이름을 짓는 중."""
        return self.bf and "{내용}" in self.app.v_pattern.get()

    def _word(self, s: N.Suggestion) -> str:
        return BF.file_word(s.name) if self.bf else s.name

    def _list_menu(self, e):
        if not self.classing:
            return
        i = self.lb.nearest(e.y)
        if i >= 0 and i not in self.lb.curselection():
            self.lb.selection_clear(0, "end")
            self.lb.selection_set(i)
        m = self._class_menu(self.lb, self.set_bf, self.set_group)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def _selected(self) -> list[Path]:
        sel = [self.plan[i][0] for i in self.lb.curselection() if i < len(self.plan)]
        if not sel:
            messagebox.showinfo(self.title, "아래 목록에서 사진을 먼저 골라 주세요.\nShift나 Ctrl을 누르고 누르면 여러 장을 고를 수 있습니다.", parent=self.d)
        return sel

    def _drop_text(self, p: Path):
        self.manual.pop(p, None)

    def _to_read(self, bf: bool) -> list[Path]:
        return [a for a, _b in self.plan if self.state.get(a) != "skip" and a not in self.manual and not (bf and self.state.get(a) == "ok")]

    def _kind_reset(self):
        super()._kind_reset()
        if self.app.v_pattern.get() in (CONTENT, CONTENT_BF, OLD_BF):
            self.app.v_pattern.set(CONTENT_BF if self.bf else CONTENT)

    def _mode_changed(self):
        pat = self.app.v_pattern.get()
        if self.v_mode.get() == "내용" and "{내용}" not in pat:
            self._plain = pat
            self.app.v_pattern.set(CONTENT_BF if self.bf else CONTENT)
        elif self.v_mode.get() == "형식" and "{내용}" in pat:
            self.app.v_pattern.set(getattr(self, "_plain", PLAIN))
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
                             contents=contents, names=self.manual, skip=skip, by_content=self.classing,
                             rules=self._rules())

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
            same = a == b and not st
            self.lb.insert("end", f"{mark}{a.name}   →   {'(그대로)' if st == 'skip' else '(분류 안 함 - 그대로)' if none else '(같은 이름)' if same else b.name}")
            if st or weak or same:
                self.lb.itemconfigure("end", foreground="#1d7a3a" if st == "ok" else "#999" if st == "skip" or same else "#b35c00")
        self.lb.yview_moveto(top)
        for i in sel:
            self.lb.selection_set(i)
        n = sum(v == "ok" for v in self.state.values())
        ch = sum(a != b for a, b in self.plan)
        self.head.configure(text=f"미리보기 {len(self.plan)}장  ·  바뀌는 것 {ch}장" + (f"  ·  확인함 {n}장" if n else ""))
        self._name_layout()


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
        app.cfg["rename_rules"] = self._rules()
        try:
            n = P.apply_rename(plan)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(self.title, f"이름을 바꾸지 못했습니다.\n\n{e}", parent=self.d)
            if getattr(e, "left", None):  # 이름이 달라진 파일이 있으면 목록을 다시 읽는다
                self.d.destroy()
                app._info_cache.clear()
                app.load_folder(app.folder)
            return
        P.save_undo(plan)
        self.d.destroy()
        app._info_cache.clear()
        cur = dict(plan).get(app.files[app.cur]) if 0 <= app.cur < len(app.files) else None
        app.load_folder(app.folder, select=cur)
        app._msg(f"{n}장의 이름을 바꿨습니다. 잘못 바꿨으면 [이름 바꾸기] 창의 [되돌리기]로 원래대로 돌릴 수 있습니다.")


class Review(PhotoReview):
    """사진을 크게 보며 새 이름을 하나씩 확인하는 창."""

    def __init__(self, owner: RenameDialog, at: int):
        super().__init__(owner, [a for a, _b in owner.plan], at, "하나씩 확인하기", "새 이름")
        self.show()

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
        self.head.configure(text=f"지금 이름: {p.name}{st}")
        new = self._auto()
        self.first = new.stem
        self.v.set(new.stem)
        self.ext.configure(text=new.suffix)
        self._clear_chips()
        self._side_chip("그대로 두기 취소" if o.state.get(p) == "skip" else "이름 그대로 두기", self.skip)
        if o.classing:
            self._class_chip()
            before = o.contents.get(self.order[self.i - 1]) if self.i else None
            if before and before.name:
                self._side_chip("앞 사진과 같게", lambda: self.pick(before.name))
        s = o.contents.get(p)
        if s is not None and "{내용}" in o.app.v_pattern.get():
            self._show_candidates(s, "아래에 직접 써 주세요.", o.classing and s.name in BF.CODES)
        self._shown()

    def _keep_text(self) -> bool:
        """칸에 쓴 이름을 적어 둔다. 쓸 수 없는 이름이면 False."""
        t = self.v.get().strip()
        if t == self.first:
            return True
        if not t.strip(" ."):
            messagebox.showinfo(self.o.title, "새 이름을 써 주세요.", parent=self.w)
            return False
        self.o.manual[self.path] = P.safe_name(t)
        if self.o.state.get(self.path) == "skip":  # 그대로 두기로 했다가 이름을 쓴 사진
            del self.o.state[self.path]
        return True

    def skip(self):
        """이 사진의 이름은 바꾸지 않기로 하고 다음으로 간다. 다시 누르면 취소한다."""
        o, p = self.o, self.path
        if o.state.get(p) == "skip":
            del o.state[p]
        else:
            o.state[p] = "skip"
            self.i += not self.last
        self.show()

    def ok(self):
        if self._confirm():
            self.w.destroy()
            self.o.go()
