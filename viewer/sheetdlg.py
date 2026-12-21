"""사진대지 만들기 창: 사진 설명을 자동으로 채우고, 골라 넣거나 직접 쓴 뒤 PDF·엑셀·한글로 저장한다."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

import bfclass as BF
import formdlg
import formsheet
import photocore as P
import photoname as N
import photosheet
import works
from readpanel import F8, F9, PhotoReader, PhotoReview

PER = (1, 2, 3, 4, 6, 8)
FORMATS = tuple(photosheet.FORMATS)  # PDF, 엑셀, 한글
PAPERS = tuple(photosheet.PAPERS)    # A4, A3
FORMAT_TIPS = {"PDF": "인쇄·제출용", "엑셀": "엑셀에서 설명을 고칠 수 있습니다", "한글": "한글에서 설명을 고칠 수 있습니다 (hwpx)"}
PICKED = "#d5e4f7"


class Row:
    """사진 한 장: 번호, 설명, 날짜."""

    def __init__(self, path: Path, date: str):
        self.path = path
        self.text, self.date = tk.StringVar(), tk.StringVar(value=date)
        self.auto = ""        # 프로그램이 마지막으로 써 넣은 설명. 지금 글과 다르면 사람이 고친 것이다
        self.frame = self.mark = self.box = None
        self.parts: list[tk.Widget] = []

    @property
    def mine(self) -> bool:
        """사람이 쓴 글이 아니라서 프로그램이 바꿔도 되는지."""
        return self.text.get() == self.auto


class SheetDialog(PhotoReader):
    READ, WHAT = "사진 읽어 설명 넣기", "설명"

    def __init__(self, app, files: list[Path], bg: str, name: str):
        self.work, self.wname = app.work, app.v_work.get()
        self.noun = self.work.sheet
        self.rows = [Row(f, app._info(f).when.strftime("%Y.%m.%d")) for f in files]
        self.by_path = {r.path: r for r in self.rows}
        self.sel: set[int] = set()
        self._last = 0
        self.v_part = tk.BooleanVar(value=bool(app.cfg.get("bf_part", True)))
        self._init_reader(app, bg, name)
        d, body, foot = app._dialog(f"{self.noun} 만들기", 760, 836 if self.can_bf else 796)
        self._watch(d)
        self._build(body, foot)
        self.refresh()

    # ---------------------------------------------------------------- 화면
    def _build(self, body, foot):
        app, bg, w = self.app, self.bg, self.work
        self.titles = app.cfg.setdefault("sheet_titles", {})  # 업종마다 마지막에 쓴 제목
        old = app.cfg.get("sheet_title") if self.wname == "건축사사무소" else None
        self.v_title = tk.StringVar(value=self.titles.get(self.wname) or old or w.title)
        app._field(body, "제목", self.v_title)
        app._field(body, w.project, app.v_project)
        r = app._label_row(body, "양식")
        self.form_box = ttk.Combobox(r, state="readonly", width=26, font=F9)
        self.form_box.pack(side="left")
        self.form_box.bind("<<ComboboxSelected>>", lambda e: self._form_picked())
        ttk.Button(r, text="양식 넣기", command=self.add_form).pack(side="left", padx=(6, 0))
        self.edit_form_btn = ttk.Button(r, text="칸 고치기", command=self.edit_form)
        self.edit_form_btn.pack(side="left", padx=(4, 0))
        self.del_form_btn = ttk.Button(r, text="지우기", command=self.del_form)
        self.del_form_btn.pack(side="left", padx=(4, 0))
        ttk.Button(r, text="?", width=2, command=lambda: messagebox.showinfo(self.title, formdlg.FORM_HELP, parent=self.d)).pack(
            side="left", padx=(4, 0))
        self.form_row = r = app._label_row(body, "")      # 양식을 고르면 아래 세 줄 대신 보인다
        self.form_tip = tk.Label(r, bg=bg, fg="#1f5aa6", font=F9)
        self.form_tip.pack(side="left")
        r = app._label_row(body, "저장 형식")
        self.set_rows = [r]
        app._choices(r, app.v_sfmt, FORMATS, width=9, cols=3, bg=bg).pack(side="left")
        self.fmt_tip = tk.Label(r, bg=bg, fg="#888", font=F8)
        self.fmt_tip.pack(side="left", padx=8)
        r = app._label_row(body, "한 쪽 사진")
        self.set_rows.append(r)
        app._choices(r, app.v_per, PER, width=5, cols=6, labels=[f"{n}장" for n in PER], bg=bg).pack(side="left")
        r = app._label_row(body, "용지")
        self.set_rows.append(r)
        app._choices(r, app.v_paper, PAPERS, width=5, cols=2, bg=bg).pack(side="left")
        app._choices(r, app.v_land, (False, True), width=5, cols=2, labels=["세로", "가로"], bg=bg).pack(side="left", padx=(12, 0))

        self.ai = tk.Frame(body, bg="#eaf1fa", padx=10, pady=8, highlightthickness=1, highlightbackground="#cfdcec")
        self.ai.pack(fill="x", pady=(6, 6))
        self._build_ai(self.ai)
        if self.can_bf:
            self.part_btn = tk.Checkbutton(self.num_btn.master, text="평가부문도", variable=self.v_part, bg=self.ai["bg"],
                                           activebackground=self.ai["bg"], font=F9, command=self._part_changed)
            self.part_btn.pack(side="left")

        r = app._label_row(body, "같은 설명")
        self.v_all = tk.StringVar()
        ttk.Combobox(r, textvariable=self.v_all, values=w.captions, height=14, font=F9).pack(side="left", fill="x", expand=True)
        self.all_btn = ttk.Button(r, text="모든 사진에 넣기", command=self.put_all)
        self.all_btn.pack(side="left", padx=(4, 0))
        self.name_btn = ttk.Button(r, text="파일명(설명)", command=self.put_names)
        self.name_btn.pack(side="left", padx=(4, 0))
        tk.Label(body, text=f"[파일명(설명)]은 사진 파일 이름을 그대로 설명으로 넣습니다. 설명은 직접 쓰거나 ▾에서 골라도 됩니다 (예: {w.example}).\n번호나 사진을 누르면 여러 장을 고를 수 있고, 두 번 누르면 크게 보며 고칩니다.",
                 bg=bg, fg="#888", font=F8, justify="left").pack(anchor="w", pady=(6, 2))
        holder = tk.Frame(body, bg="white", highlightthickness=1, highlightbackground="#d5d8de")
        holder.pack(fill="both", expand=True)
        cv = self.cv = tk.Canvas(holder, bg="white", highlightthickness=0, height=120)
        sb = ttk.Scrollbar(holder, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg="white")
        win = cv.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        cv.bind_all("<MouseWheel>", lambda e: cv.yview_scroll(int(-e.delta / 120), "units") if cv.winfo_exists() else None)
        self._thumbs = []
        for k, row in enumerate(self.rows):
            self._add_row(inner, k, row)

        self.make_btn = app._btn(foot, "", self.go, primary=True)
        app._btn(foot, "한 장씩 확인하기", lambda: self.open_review())
        app._btn(foot, "닫기", self.d.destroy)
        tr = app.v_sfmt.trace_add("write", lambda *_a: self._format_changed())
        self.d.bind("<Destroy>", lambda e: e.widget is self.d and app.v_sfmt.trace_remove("write", tr), add="+")
        self._format_changed()
        self._show_ai()
        self._load_forms()

    # ---------------------------------------------------------------- 양식
    BASIC = "기본 (양식 없음)"

    def _load_forms(self, pick: str | None = None):
        self.forms = {f.name: f for f in formsheet.all_forms()}
        app = self.app
        if pick is not None:
            app.v_form.set(pick)
        if app.v_form.get() not in self.forms:
            app.v_form.set("")
        self.form_box.configure(values=[self.BASIC, *self.forms])
        self.form_box.set(app.v_form.get() or self.BASIC)
        self._form_changed()

    @property
    def form(self) -> formsheet.Form | None:
        return self.forms.get(self.app.v_form.get())

    def _form_picked(self):
        v = self.form_box.get()
        self.app.v_form.set("" if v == self.BASIC else v)
        self._form_changed()

    def _form_changed(self):
        f = self.form
        for r in (self.form_row, *self.set_rows):
            r.pack_forget()
        for r in ([self.form_row] if f else self.set_rows):
            r.pack(fill="x", pady=3, before=self.ai)
        for b in (self.edit_form_btn, self.del_form_btn):
            b.configure(state="normal" if f else "disabled")
        self.form_tip.configure(text=f"양식대로 만듭니다:  {f.summary()}" if f else "")
        self.edit_form_btn.configure(text="표시 글자" if f and f.mode == "mark" else "칸 고치기")
        self._format_changed()

    def add_form(self):
        formdlg.import_form(self.app, self.d, self.title, self.app.v_paper.get(), lambda f: self._load_forms(f.name))

    def edit_form(self):
        f = self.form
        if f and f.mode == "mark":
            messagebox.showinfo(self.title, f"[{f.name}]은(는) {f.out_fmt} 양식 칸에 적힌 표시 글자를 채웁니다.\n\n찾은 표시 글자: "
                                f"{', '.join('{' + m + '}' for m in f.marks)}\n\n표시 글자를 바꾸려면 {f.out_fmt}에서 원래 양식 파일을 "
                                "고쳐 저장한 뒤 [양식 넣기]로 다시 넣어 주세요.", parent=self.d)
        elif f:
            formdlg.FormEditor(self.app, f, self.d, self.title, lambda f: self._load_forms(f.name))

    def del_form(self):
        f = self.form
        if f and messagebox.askyesno(self.title, f"[{f.name}] 양식을 지울까요?\n(양식으로 만든 사진대지 파일은 그대로 남습니다)", parent=self.d):
            formsheet.delete(f)
            self._load_forms("")

    def _add_row(self, inner, k: int, row: Row):
        f = row.frame = tk.Frame(inner, bg="white")
        f.pack(fill="x", pady=1, padx=4)
        row.mark = tk.Label(f, bg="white", width=2, font=F9)
        row.mark.pack(side="left")
        no = tk.Label(f, text=f"No.{k + 1}", bg="white", fg="#555", width=6, font=F9, cursor="hand2")
        no.pack(side="left")
        row.parts = [f, row.mark, no]
        app = self.app
        i = app.files.index(row.path) if row.path in app.files else -1
        if i in app._thumbs:
            try:
                ph = ImageTk.PhotoImage(P.thumbnail(row.path, 40))
                self._thumbs.append(ph)
                pic = tk.Label(f, image=ph, bg="white", width=44, cursor="hand2")
                pic.pack(side="left")
                row.parts.append(pic)
            except Exception:  # noqa: BLE001
                pass
        for w in row.parts:
            w.bind("<Button-1>", lambda e, k=k: self._click(k, e.state))
            w.bind("<Double-Button-1>", lambda e, k=k: self.open_review(k))
        cb = row.box = ttk.Combobox(f, textvariable=row.text, values=self.work.captions, height=16, font=F9)
        cb.pack(side="left", fill="x", expand=True, padx=4)
        # 휠로 목록을 넘길 때 칸의 글이 바뀌지 않게 하고, 목록만 움직인다
        cb.bind("<MouseWheel>", lambda e: self.cv.yview_scroll(int(-e.delta / 120), "units") or "break")
        cb.bind("<<ComboboxSelected>>", lambda e: self._box_picked(row))
        row.text.trace_add("write", lambda *_a: row.mark.winfo_exists() and self._mark(row))

    def _format_changed(self):
        form = self.form if getattr(self, "forms", None) else None
        fmt = form.out_fmt if form else self.app.v_sfmt.get()
        self.make_btn.configure(text=f"{fmt} 만들기" if fmt == "PDF" else f"{fmt} 파일 만들기")
        self.fmt_tip.configure(text=FORMAT_TIPS[self.app.v_sfmt.get()])

    def _show_ai(self):
        super()._show_ai()
        if self.can_bf:
            self.part_btn.configure(state="normal" if self.bf else "disabled")

    # ---------------------------------------------------------------- 사진 고르기
    def _click(self, k: int, state: int):
        if state & 0x1:      # Shift
            self.sel |= set(range(min(self._last, k), max(self._last, k) + 1))
        elif state & 0x4:    # Ctrl
            self.sel ^= {k}
        else:
            self.sel = set() if self.sel == {k} else {k}
        self._last = k
        self._show_sel()

    def _show_sel(self):
        for k, row in enumerate(self.rows):
            for w in row.parts:
                w.configure(bg=PICKED if k in self.sel else "white")
        self.all_btn.configure(text=f"고른 {len(self.sel)}장에 넣기" if self.sel else "모든 사진에 넣기")

    def _selected(self) -> list[Path]:
        if not self.sel:
            messagebox.showinfo(self.title, "아래 목록에서 사진을 먼저 골라 주세요.\n번호나 사진을 누르면 골라집니다. Shift나 Ctrl을 누르고 누르면 여러 장을 고를 수 있습니다.", parent=self.d)
        return [self.rows[k].path for k in sorted(self.sel)]

    def put_all(self):
        for k, row in enumerate(self.rows):
            if not self.sel or k in self.sel:
                row.text.set(self.v_all.get())

    def put_names(self):
        """사진 파일 이름(확장자 빼고)을 그대로 설명으로. 사진을 골라 두었으면 고른 사진에만."""
        rows = [r for k, r in enumerate(self.rows) if (not self.sel or k in self.sel) and r.text.get() != r.path.stem]
        kept = [r for r in rows if r.text.get().strip() and (not r.mine or self.state.get(r.path) == "ok")]
        if kept:
            ans = messagebox.askyesnocancel(self.title, f"직접 쓰거나 확인한 설명이 {len(kept)}장 있습니다. 이것도 파일명으로 바꿀까요?\n\n"
                                            "[예] 모두 파일명으로 바꿉니다\n[아니요] 그 설명은 두고 나머지만 바꿉니다", parent=self.d)
            if ans is None:
                return
            if not ans:
                rows = [r for r in rows if r not in kept]
        for r in rows:
            r.text.set(r.path.stem)

    # ---------------------------------------------------------------- 설명
    def word(self, name: str) -> str:
        """설명 칸에 넣을 글: 1.1.2 매개시설 - 접근로 - 유효폭"""
        if name not in BF.CODES:
            return name
        code = BF.CODES[name]
        text = " - ".join(BF.ITEMS[code][0 if self.v_part.get() else 1:])
        return f"{code} {text}" if self.v_num.get() else text

    def _write(self, row: Row):
        s = self.contents.get(row.path)
        if s is not None:
            row.auto = self.word(s.name)
            row.text.set(row.auto)

    def _drop_text(self, p: Path):
        self._write(self.by_path[p])

    def refresh(self):
        """읽은 내용을 설명 칸에 넣는다. 사람이 쓴 설명과 확인한 설명은 건드리지 않는다."""
        for row in self.rows:
            s = self.contents.get(row.path)
            if s is not None and row.mine and self.state.get(row.path) != "ok":
                self._write(row)
            cand = [self.word(x) for x in [s.name, *s.others] if x] if s else []
            row.box.configure(values=[*cand, *(c for c in self.work.captions if c not in cand)])
            self._mark(row)

    def _weak(self, row: Row) -> bool:
        s = self.contents.get(row.path)
        return s is not None and not s.sure and row.mine and self.state.get(row.path) != "ok"

    def _mark(self, row: Row):
        ok = self.state.get(row.path) == "ok"
        row.mark.configure(text="✓" if ok else "?" if self._weak(row) else "", fg="#1d7a3a" if ok else "#d06a00")

    def _weak_count(self) -> int:
        return sum(self._weak(r) for r in self.rows)

    def _to_read(self, bf: bool) -> list[Path]:
        return [r.path for r in self.rows if r.mine and self.state.get(r.path) != "ok"]

    def read(self, then=None, paths=None, pin=""):
        if not self.busy and not paths and not self._to_read(self.bf):
            messagebox.showinfo(self.title, "모든 사진에 설명이 있습니다.\n직접 쓰거나 확인한 설명은 바꾸지 않습니다. 다시 읽으려면 그 칸을 지워 주세요.", parent=self.d)
            return
        super().read(then, paths, pin)

    def _box_picked(self, row: Row):
        """▾에서 고른 것이 후보이면 그 후보로 정한 것으로 본다 (번호 표시 같은 설정을 계속 따르게)."""
        s = self.contents.get(row.path)
        name = next((x for x in [s.name, *s.others] if x and self.word(x) == row.text.get()), None) if s else None
        if name:
            self._set_name(row.path, name)
        self.state[row.path] = "ok"
        self.refresh()

    def _kind_reset(self):
        pass  # 이미 확인한 설명은 이름 종류를 바꿔도 그대로 둔다

    def _num_changed(self):
        self.app.cfg["bf_number"] = bool(self.v_num.get())
        self._reword()

    def _part_changed(self):
        self.app.cfg["bf_part"] = bool(self.v_part.get())
        self._reword()

    def _reword(self):
        for row in self.rows:
            s = self.contents.get(row.path)
            if s is not None and s.name in BF.CODES and row.mine and row.auto:
                self._write(row)
        self.refresh()

    # ---------------------------------------------------------------- 한 장씩 확인, 만들기
    def open_review(self, at: int | None = None):
        if self.busy:
            messagebox.showinfo(self.title, "사진 내용을 읽는 중입니다. 끝난 뒤에 해 주세요.", parent=self.d)
            return
        if not self.contents and not any(r.text.get().strip() for r in self.rows):
            ans = messagebox.askyesnocancel(self.title, "사진 내용을 읽어 설명을 먼저 채울까요?\n\n[예] 읽은 뒤에 한 장씩 봅니다\n[아니요] 바로 직접 씁니다", parent=self.d)
            if ans is None:
                return
            if ans:
                self.read(lambda: self.open_review(at))
                return
        if at is None:  # 아직 확인하지 않은 첫 사진부터
            at = next((k for k, r in enumerate(self.rows) if self.state.get(r.path) != "ok"), 0)
        self.review = CaptionReview(self, at)

    def go(self):
        app, d = self.app, self.d
        if self.busy:
            messagebox.showinfo(self.title, "사진 내용을 읽는 중입니다. 끝난 뒤에 해 주세요.", parent=d)
            return
        weak = self._weak_count()
        if weak and not messagebox.askyesno(self.title, f"? 표시가 있는 {weak}장은 설명이 맞지 않을 수 있습니다.\n[한 장씩 확인하기]로 볼 수 있습니다.\n\n그대로 만들까요?", parent=d):
            return
        items = [P.SheetItem(r.path, r.text.get().strip(), r.date.get().strip()) for r in self.rows]
        form = self.form
        if form and not form.per_page:
            messagebox.showinfo(self.title, f"[{form.name}] 양식에 사진 칸이 없습니다.\n[칸 고치기]에서 사진 칸을 그어 주세요.", parent=d)
            return
        noun, proj, fmt = self.noun, app.v_project.get().strip(), form.out_fmt if form else app.v_sfmt.get()
        name = f"{noun.replace(' ', '')}_{proj or (app.folder.name if app.folder else '')}".rstrip("_")
        ext = form.out_ext if form else photosheet.FORMATS[fmt]
        out = filedialog.asksaveasfilename(parent=d, title=f"{noun} 저장", defaultextension=ext, initialdir=str(app.folder or Path.home()),
                                           initialfile=P.safe_name(name) + ext, filetypes=[(fmt, f"*{ext}")])
        if not out:
            return
        if not out.lower().endswith(ext):  # 고른 형식과 파일 이름이 어긋나지 않게
            out += ext
        title = self.titles[self.wname] = self.v_title.get()
        per, land, paper, label = app.v_per.get(), app.v_land.get(), app.v_paper.get(), works.spaced(self.work.project)

        def done(pages):  # 그만두거나 실패하면 쓰던 설명이 남도록 이 창은 다 만든 뒤에 닫는다
            if d.winfo_exists():
                d.destroy()
            app._msg(f"{noun} {pages}쪽을 만들었습니다: {out}")
            if messagebox.askyesno(self.title, f"{noun} {pages}쪽을 만들었습니다.\n\n{out}\n\n지금 열어 볼까요?", parent=app):
                app._open_file(out)
        if form:
            work = lambda prog: formsheet.make(items, Path(out), form, proj, prog)
        else:
            work = lambda prog: photosheet.make(items, Path(out), title, proj, per, land, False, prog, label, paper)
        self.making = app._run_window(work, done, f"{noun} {fmt} 파일 만들기", len(items), d)


class CaptionReview(PhotoReview):
    """사진을 크게 보며 설명을 하나씩 정하는 창."""

    def __init__(self, owner: SheetDialog, at: int):
        super().__init__(owner, [r.path for r in owner.rows], at, "한 장씩 확인하기", "설명")
        ttk.Button(self.ext.master, text="파일명(설명)", command=lambda: self.say(self.path.stem)).pack(side="left", padx=(4, 0))
        self.show()

    @property
    def row(self) -> Row:
        return self.o.rows[self.i]

    def show(self):
        o, p, row = self.o, self.path, self.row
        self.head.configure(text=f"{p.name}{'  ✓ 확인함' if o.state.get(p) == 'ok' else ''}")
        self.first = row.text.get()
        self.v.set(self.first)
        self._clear_chips()
        b = self._menu_chip("자주 쓰는 말 ▾")
        m = tk.Menu(b, tearoff=0, font=F9)
        b["menu"] = m
        for c in o.work.captions:
            m.add_command(label=c, command=lambda c=c: self.say(c))
        if o.bf:
            self._class_chip()
        if self.i and o.rows[self.i - 1].text.get().strip():
            self._side_chip("앞 사진과 같게", self.same)
        s = o.contents.get(p)
        if s is not None:
            self._show_candidates(s, "직접 써 주세요", o.bf and s.name in BF.CODES and row.mine)
        else:
            tk.Label(self.chips, text="아직 읽지 않은 사진입니다. 아래에 쓰거나 오른쪽에서 고르세요.", bg=o.bg, fg="#777", font=F9).pack(side="left")
        self._shown()

    def say(self, text: str):
        """칸에 글을 넣는다. [다음]이나 [확인]을 눌러야 정해진다."""
        self.v.set(text)
        self.e.focus_set()
        self.e.icursor("end")

    def same(self):
        o, before = self.o, self.o.rows[self.i - 1]
        s = o.contents.get(before.path)
        if s is not None and s.name and before.mine:
            self.pick(s.name)
        else:
            self.say(before.text.get())

    def _keep_text(self) -> bool:
        t = self.v.get().strip()
        if t != self.first.strip():
            self.row.text.set(t)
        return True

    def _confirm(self) -> bool:
        done = super()._confirm()
        self.o._mark(self.row)
        return done
