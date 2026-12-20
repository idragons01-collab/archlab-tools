"""폴더 목록과 사진 줄에서 쓰는 탐색기 기본 기능: 잘라내기·복사·붙여넣기·새 폴더·이름 바꾸기·삭제·되돌리기·속성.

App에 섞어 쓰는 조각(mixin)이다. 실제 파일 작업은 fileops.py가 한다.
"""
from __future__ import annotations

import os
import subprocess
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import messagebox, ttk

import fileops as F
import photocore as P

APP_NAME = "B급뷰"
MENU_FONT = ("Malgun Gothic", 9)


class FileUI:
    _cut: set[str] = set()      # 잘라내기 해 둔 것 (흐리게 보여 준다)
    _cut_seq = 0
    _undo = None                # (무엇을 했는지, [(지금 자리, 원래 자리)])
    _undo_rest = None
    _files_busy = False
    _editor = None              # 이름을 고치는 칸

    # ------------------------------------------------------------ 단축키
    def _file_keys(self):
        def b(seqs, fn):
            for s in seqs.split():
                self.bind(s, lambda e: self._file_key(e.widget, fn))
        b("<Control-c> <Control-C>", lambda t: self._copy(t, False))
        b("<Control-x> <Control-X>", lambda t: self._copy(t, True))
        b("<Control-v> <Control-V>", lambda t: self._paste(self._node_path(self.tree.focus()) if t else self.folder))
        b("<Control-z> <Control-Z>", lambda t: self._undo_last())
        b("<Control-Shift-n> <Control-Shift-N>", lambda t: self._new_folder(self.tree.focus() if t else None))
        b("<F2>", lambda t: self._rename_folder(self.tree.focus()) if t else self._rename_photo(self.cur))
        b("<F5>", lambda t: self._refresh_all())
        b("<Delete>", lambda t: self._delete_folder(self.tree.focus()) if t else self.delete_current())
        b("<Alt-Return>", lambda t: self._props(self._node_path(self.tree.focus()) if t else self._photo()))
        self.bind("<FocusIn>", self._cut_check, add="+")

    def _file_key(self, w, fn):
        """폴더 목록을 누른 뒤면 폴더에, 사진을 누른 뒤면 사진에 한다. 글 쓰는 칸에서는 원래 뜻대로 둔다."""
        if isinstance(w, (tk.Entry, ttk.Entry)):
            return None
        fn(w is self.tree and not self._full)
        return "break"

    def _hwnd(self) -> int:
        try:
            return int(self.wm_frame(), 16)
        except (ValueError, tk.TclError):
            return 0

    def _photo(self) -> Path | None:
        return self.files[self.cur] if 0 <= self.cur < len(self.files) else None

    def _photo_targets(self) -> list[Path]:
        """고른 사진들, 없으면 지금 보는 사진."""
        if self.sel:
            return [self.files[i] for i in self.sel if 0 <= i < len(self.files)]
        return [self._photo()] if self._photo() else []

    # ------------------------------------------------------------ 오른쪽 단추 메뉴
    def _popup_menu(self, m: tk.Menu, x: int, y: int):
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    def _add_undo(self, m: tk.Menu):
        if self._undo:
            m.add_command(label=f"{self._undo[0]} 되돌리기", accelerator="Ctrl+Z", command=self._undo_last)

    def _folder_menu(self, node, p: Path | None) -> tk.Menu:
        self._cut_check()
        t, st = self.tree, lambda ok: "normal" if ok else "disabled"  # noqa: E731
        recent = bool(node) and t.parent(node) == self._recent_node
        m = tk.Menu(self, tearoff=0, font=MENU_FONT)
        if p:
            free = self._why_not(node, p) is None
            m.add_command(label="잘라내기", accelerator="Ctrl+X", state=st(free), command=lambda: self._clip([p], True))
            m.add_command(label="복사", accelerator="Ctrl+C", command=lambda: self._clip([p], False))
            m.add_command(label="붙여넣기", accelerator="Ctrl+V", state=st(F.clip_has()), command=lambda: self._paste(p))
            m.add_separator()
            m.add_command(label="새 폴더", accelerator="Ctrl+Shift+N", command=lambda: self._new_folder(node))
            m.add_command(label="이름 바꾸기", accelerator="F2", state=st(free), command=lambda: self._rename_folder(node))
            m.add_command(label="삭제", accelerator="Delete", state=st(self._why_not(node, p, True) is None),
                          command=lambda: self._delete_folder(node))
            self._add_undo(m)
            m.add_separator()
            m.add_command(label="즐겨찾기에서 빼기" if self._is_fav(p) else "즐겨찾기에 넣기", command=lambda: self.toggle_fav(p))
            if recent:
                m.add_command(label="최근 목록에서 지우기 (폴더는 그대로)", command=lambda: self._recent_drop(p))
            m.add_separator()
            m.add_command(label="윈도우 탐색기에서 열기", command=lambda: self._open_explorer(p))
            m.add_command(label="경로 복사", command=lambda: self._copy_path([p]))
            if not recent:
                m.add_command(label="새로 고침", accelerator="F5", command=lambda: self._tree_refresh(node))
        else:
            self._add_undo(m)
        if (recent or node == self._recent_node) and self._paths("recent"):
            m.add_command(label="최근 목록 모두 지우기", command=self._recent_drop)
        m.add_command(label="다른 폴더 모두 접기", command=self._tree_fold)
        if p:
            m.add_separator()
            m.add_command(label="속성", accelerator="Alt+Enter", command=lambda: self._props(p))
        return m

    def _tree_menu(self, e):
        """폴더를 오른쪽 단추로 눌렀을 때. 메뉴가 떠 있는 동안 어느 폴더인지 칠해 둔다."""
        self._edit_end(True)
        self.tree.focus_set()
        node = self.tree.identify_row(e.y)
        tags = self.tree.item(node, "tags") if node else ()
        if node:
            self.tree.item(node, tags=(*tags, "menu"))
        try:
            self._popup_menu(self._folder_menu(node, self._node_path(node)), e.x_root, e.y_root)
        finally:
            if node and self.tree.exists(node):
                self.tree.item(node, tags=tuple(x for x in self.tree.item(node, "tags") if x != "menu"))

    def _photo_menu(self, on_photo: bool) -> tk.Menu:
        self._cut_check()
        fs, cur = (self._photo_targets(), self._photo()) if on_photo else ([], None)
        if cur and cur not in fs:  # 고르지 않은 사진을 눌렀으면 그 사진만
            fs = [cur]
        n, m = f" (고른 사진 {len(fs)}장)" if len(fs) > 1 else "", tk.Menu(self, tearoff=0, font=MENU_FONT)
        if fs:
            m.add_command(label=f"잘라내기{n}", accelerator="Ctrl+X", command=lambda: self._clip(fs, True))
            m.add_command(label=f"복사{n}", accelerator="Ctrl+C", command=lambda: self._clip(fs, False))
        m.add_command(label="붙여넣기", accelerator="Ctrl+V", state="normal" if self.folder and F.clip_has() else "disabled",
                      command=lambda: self._paste(self.folder))
        if fs:
            m.add_separator()
            m.add_command(label="이름 바꾸기", accelerator="F2", command=lambda: self._rename_photo(self.cur))
            m.add_command(label=f"삭제{n}", accelerator="" if n else "Delete", command=lambda: self._delete_photos(fs))
        self._add_undo(m)
        m.add_separator()
        if cur:
            m.add_command(label="윈도우 탐색기에서 보기", command=lambda: self._show_in_explorer(cur))
            m.add_command(label="경로 복사", command=lambda: self._copy_path(fs))
        m.add_command(label="새로 고침", accelerator="F5", command=self._refresh_all)
        if cur:
            m.add_separator()
            m.add_command(label="속성", accelerator="Alt+Enter", command=lambda: self._props(cur))
        return m

    def _strip_menu(self, e):
        self._edit_end(True)
        self.view.focus_set()
        i = self._strip_index(e)
        if i is not None and i != self.cur:
            self.show(i)
        self._popup_menu(self._photo_menu(i is not None), e.x_root, e.y_root)

    def _view_menu(self, e):
        self._edit_end(True)
        self.view.focus_set()
        self._popup_menu(self._photo_menu(self._photo() is not None), e.x_root, e.y_root)

    def _show_in_explorer(self, p: Path):
        try:
            subprocess.Popen(f'explorer /select,"{p}"')
        except OSError:
            self._msg("윈도우 탐색기를 열지 못했습니다.")

    def _copy_path(self, ps: list[Path]):
        self.clipboard_clear()
        self.clipboard_append("\n".join(map(str, ps)))
        self._msg(f"경로를 복사했습니다: {ps[0]}" + (f" 외 {len(ps) - 1}개" if len(ps) > 1 else ""))

    def _props(self, p: Path | None):
        if p and not F.properties(p, self._hwnd()):
            self._msg("속성을 볼 수 없습니다 (옮겼거나 지운 것일 수 있습니다).")

    # ------------------------------------------------------------ 잘라내기·복사·붙여넣기
    def _why_not(self, node, p: Path, delete=False) -> str | None:
        """옮기기·이름 바꾸기·삭제를 막는 까닭."""
        if delete and node and self.tree.parent(node) in (self._fav_node, self._recent_node):  # '목록에서 빼기'로 잘못 알고 지우지 않게
            return "즐겨찾기와 최근 목록에서는 폴더를 지울 수 없습니다. 아래 실제 폴더 자리에서 지워 주세요."
        if F.protected(p):
            return "드라이브나 바탕 화면·문서 같은 윈도우 기본 폴더라서 할 수 없습니다."
        return None

    def _copy(self, on_tree: bool, cut: bool):
        if on_tree:
            node = self.tree.focus()
            p = self._node_path(node)
            why = cut and p and self._why_not(node, p)
            if why:
                self._msg(why)
            elif p:
                self._clip([p], cut)
        elif self._photo_targets():
            self._clip(self._photo_targets(), cut)

    def _clip(self, ps: list[Path], cut: bool):
        try:
            F.clip_set(ps, cut, self._hwnd())
        except OSError as e:
            self._msg(str(e))
            return
        self._cut, self._cut_seq = ({F.key(p) for p in ps} if cut else set()), F.clip_seq()
        self._cut_show()
        what = ps[0].name or str(ps[0])
        what = f"{what} 외 {len(ps) - 1}개" if len(ps) > 1 else what
        self._msg(f"{'잘라냈습니다' if cut else '복사했습니다'}: {what}  ·  붙여넣을 폴더에서 Ctrl+V (윈도우 탐색기에서도 됩니다)")

    def _cut_show(self):
        """잘라낸 폴더와 사진을 흐리게."""
        def walk(n):
            for c in self.tree.get_children(n):
                p, tags = self._node_path(c), self.tree.item(c, "tags")
                on = bool(p and self._cut) and F.key(p) in self._cut
                if on != ("cut" in tags):
                    self.tree.item(c, tags=tuple(x for x in tags if x != "cut") + (("cut",) if on else ()))
                walk(c)
        walk("")
        self._draw_strip_marks()

    def _cut_check(self, _e=None):
        """다른 곳에서 새로 복사했거나 탐색기에서 붙여넣었으면 흐린 표시를 지운다."""
        if self._cut and not self._files_busy:
            gone = [Path(p) for p in self._cut if not os.path.lexists(p)]
            if not gone and F.clip_seq() == self._cut_seq:
                return
            self._cut = set()
            self._cut_show()
            if gone:
                self._files_done({p.parent for p in gone}, "탐색기에서 옮긴 것을 목록에 반영했습니다.")

    def _paste(self, dest: Path | None):
        if not dest:
            return
        try:
            srcs, cut = F.clip_get(self._hwnd())
        except OSError as e:
            self._msg(str(e))
            return
        if not srcs:
            self._msg("붙여넣을 것이 없습니다. 먼저 폴더나 사진을 복사하세요.")
            return
        self._transfer(srcs, Path(dest), cut, from_clip=True)

    def _transfer(self, srcs: list[Path], dest: Path, move: bool, from_clip=False, undoing=False):
        if not dest.is_dir():
            messagebox.showerror(APP_NAME, f"붙여넣을 폴더를 찾을 수 없습니다.\n{dest}", parent=self)
            return
        if move:
            srcs = [s for s in srcs if F.key(s.parent) != F.key(dest)]
            if not srcs:
                self._msg("이미 그 폴더에 있습니다.")
                return
        lost = [s for s in srcs if not os.path.lexists(s)]
        if lost:
            messagebox.showerror(APP_NAME, f"복사해 둔 것을 찾을 수 없습니다. 옮겼거나 지운 것 같습니다.\n\n{lost[0]}", parent=self)
            return
        for s in srcs:
            if s.is_dir() and F.inside(os.path.realpath(dest), os.path.realpath(s)):
                messagebox.showerror(APP_NAME, f"폴더를 자기 자신 안에 붙여넣을 수는 없습니다.\n\n{s.name}", parent=self)
                return
            if move and F.protected(s):
                messagebox.showerror(APP_NAME, f"윈도우 기본 폴더는 옮길 수 없습니다.\n\n{s}", parent=self)
                return
        before = {F.key(x) for x in dest.iterdir()}
        clash = any(F.key(dest / s.name) in before for s in srcs if F.key(s.parent) != F.key(dest))
        hwnd, verb = self._hwnd(), "옮기" if move else "복사하"
        if move:
            self._let_go(srcs)

        def after(ok, err):
            pairs, moved = [(dest / s.name, s) for s in srcs], []
            if move:
                moved = [(n, s) for n, s in pairs if not os.path.lexists(s) and os.path.lexists(n)]
                for new, old in moved:
                    self._path_changed(old, new)
                if from_clip and ok and not err:  # 탐색기처럼 잘라낸 것은 한 번만 붙여넣는다
                    self._cut = set()
                    if F.clip_seq() == seq:
                        try:
                            F.clip_clear(hwnd)
                        except OSError:
                            pass
                self._undo = ("옮기기", moved) if moved and not clash and not undoing else None
            else:
                self._undo = None
            new = sorted((x for x in dest.iterdir() if F.key(x) not in before), key=lambda x: x.name)
            msg = f"{len(srcs)}개를 {verb}지 않았거나 도중에 멈췄습니다." if not ok else \
                f"{srcs[0].name}{f' 외 {len(srcs) - 1}개를' if len(srcs) > 1 else ' 을(를)'} " \
                f"{'되돌렸습니다' if undoing else '옮겼습니다' if move else '복사했습니다'} → {dest}"
            if ok and not err and any(x.is_file() and not P.is_image(x) for x in new):
                msg += "  (사진이 아닌 파일은 사진 줄에 보이지 않습니다)"
            self._files_done({dest} | ({s.parent for s in srcs} if move else set()), msg,
                             next((x for x in new if P.is_image(x) and x.is_file()), None), [(s, n) for n, s in moved])
            if err:
                messagebox.showerror(APP_NAME, f"끝까지 {verb}지 못했습니다.\n\n{err}", parent=self)
        seq = F.clip_seq()
        self._file_work(f"{verb}는 중…", lambda: F.transfer(srcs, dest, move, hwnd), after)

    # ------------------------------------------------------------ 새 폴더·이름 바꾸기
    def _new_folder(self, node=None):
        """그 폴더 안에 새 폴더를 만들고 바로 이름을 쓰게 한다."""
        parent = self._node_path(node) if node else self.folder
        if not parent or self._busy():
            return
        try:
            p = F.new_folder(parent)
        except OSError as e:
            messagebox.showerror(APP_NAME, f"새 폴더를 만들지 못했습니다.\n{self._plain(e)}", parent=self)
            return
        self._undo = None
        self._files_done({parent}, f"새 폴더를 만들었습니다: {p.name}", reload=False)
        kid = None
        if node and self.tree.exists(node) and self.tree.parent(node) != self._recent_node:
            self._tree_fill(node)
            self.tree.item(node, open=True)
            kid = next((c for c in self.tree.get_children(node) if self._node_path(c) == p), None)
        kid = kid or self._tree_find(p)
        if kid:
            self._tree_width()
            self._rename_folder(kid)

    def _rename_folder(self, node):
        p = self._node_path(node)
        if not p or self._busy():
            return
        why = self._why_not(node, p)
        if why:
            self._msg(why)
            return
        t = self.tree
        t.see(node)
        t.update_idletasks()

        def place(e):
            box = t.bbox(node) if t.exists(node) else None
            if not box:
                e.place(x=0, y=-200)
                return
            x = self._tree_span(node)[0] + self._tree_px - int(t.xview()[0] * t.column("#0", "width"))
            x = max(0, min(x, t.winfo_width() - 90))
            e.place(x=x, y=box[1], width=max(90, t.winfo_width() - x - 2), height=box[3])
        self._edit_start(t, place, p.name, len(p.name), lambda nm: self._rename(p, nm, t))

    def _rename_photo(self, i: int):
        if not (0 <= i < len(self.files)) or self._busy() or self._full:
            return
        f, s, (cw, ch) = self.files[i], self.strip, self.cell_size
        self._scroll_strip_to(i)

        def place(e):
            w = max(cw - 10, 190)
            x = min(i * cw + 5, max(0, s.canvasx(s.winfo_width()) - w - 4))
            s.create_window(x, ch - 25, window=e, anchor="nw", width=w, height=23, tags=("edit",))
        self._edit_start(s, place, f.stem, len(f.stem), lambda nm: self._rename(f, nm + f.suffix, self.view))

    def _edit_start(self, parent, place, text: str, stem: int, done):
        """그 자리에서 이름을 고치는 칸. Enter나 다른 곳을 누르면 바꾸고 Esc는 그만둔다."""
        self._edit_end(False)
        e = tk.Entry(parent, font=MENU_FONT, relief="solid", bd=1)
        e.insert(0, text)
        self._editor, e.asking = e, False
        place(e)
        e.reposition = (lambda: place(e)) if parent is self.tree else None

        def finish(ok, stay):
            if self._editor is not e or e.asking:
                return "break"
            name = e.get().strip()
            if ok and name and name != text:
                err = F.name_error(name)
                if err and stay:
                    e.asking = True
                    messagebox.showerror(APP_NAME, err, parent=self)
                    e.asking = False
                    e.focus_force()
                    return "break"
                self._editor = None
                e.destroy()
                if err:
                    self._msg(f"이름을 바꾸지 않았습니다. {err.splitlines()[0]}")
                else:
                    done(name)
            else:
                self._editor = None
                e.destroy()
                if stay:
                    (self.tree if parent is self.tree else self.view).focus_set()
            return "break"
        e.finish = finish
        e.bind("<Return>", lambda _e: finish(True, True))
        e.bind("<KP_Enter>", lambda _e: finish(True, True))
        e.bind("<Escape>", lambda _e: finish(False, True))
        e.bind("<FocusOut>", lambda _e: finish(True, False))
        e.select_range(0, stem)
        e.icursor(stem)
        e.focus_set()

    def _edit_end(self, ok: bool):
        if self._editor:
            self._editor.finish(ok, False)

    def _edit_follow(self):
        """목록이 움직이면 이름 고치는 칸도 따라간다."""
        e = self._editor
        if e and e.reposition:
            self.after_idle(lambda: self._editor is e and e.reposition())

    def _rename(self, old: Path, name: str, focus, undoing=False):
        self._let_go([old])
        try:
            new = F.rename(old, name)
        except OSError as e:
            self._files_done({old.parent}, "이름을 바꾸지 않았습니다.")
            focus.focus_set()
            messagebox.showerror(APP_NAME, f"이름을 바꾸지 못했습니다.\n\n{self._plain(e)}", parent=self)
            return
        self._undo = None if undoing else ("이름 바꾸기", [(new, old)])
        self._path_changed(old, new)
        self._files_done({old.parent}, f"이름을 {'되돌렸습니다' if undoing else '바꿨습니다'}: {old.name} → {new.name}", moved=[(old, new)])
        focus.focus_set()

    @staticmethod
    def _plain(e: OSError) -> str:
        if isinstance(e, FileExistsError):
            return "같은 이름이 이미 있습니다. 다른 이름을 써 주세요."
        if isinstance(e, FileNotFoundError):
            return "찾을 수 없습니다. 옮겼거나 지운 것 같습니다."
        if isinstance(e, PermissionError):
            return "권한이 없거나, 안에 든 파일을 다른 프로그램에서 쓰고 있습니다. 그 프로그램을 닫고 다시 해 주세요."
        return str(e)

    # ------------------------------------------------------------ 삭제
    def _delete_folder(self, node):
        p = self._node_path(node)
        if not p or self._busy():
            return
        why = self._why_not(node, p, True)
        if why:
            self._msg(why)
            return
        if not p.is_dir():
            self._files_done({p.parent}, "이미 없는 폴더입니다.")
            return
        d, f, all_ = F.count_inside(p)
        more = "" if all_ else " 이상"
        inside = f"안에 든 것: 폴더 {d}개{more}, 파일 {f}개{more}" if d or f else "빈 폴더입니다."
        self._delete([p], f"[폴더] {p.name}\n{p}\n\n{inside}", "이 폴더를 통째로")

    def _delete_photos(self, fs: list[Path]):
        if fs and not self._busy():
            more = f"\n… 외 {len(fs) - 5}장" if len(fs) > 5 else ""
            self._delete(fs, "\n".join(f.name for f in fs[:5]) + more, "이 사진을" if len(fs) == 1 else f"사진 {len(fs)}장을")

    def _delete(self, ps: list[Path], text: str, what: str):
        bin_ = all(map(P.has_recycle_bin, ps))
        ask = f"{what} 휴지통으로 보낼까요?" if bin_ else \
            f"이곳(NAS·USB 등)에는 휴지통이 없어 바로 지워지고, 되살릴 수 없습니다.\n\n정말 {what} 지울까요?"
        if not messagebox.askyesno(APP_NAME, f"{text}\n\n{ask}", icon="warning", default="no", parent=self):
            return
        self._let_go(ps)
        hwnd = self._hwnd()

        def after(ok, err):
            gone = [p for p in ps if not os.path.lexists(p)]
            for p in gone:
                self._path_changed(p, None)
            if gone:
                self._undo = None
            nm = f"{ps[0].name} 외 {len(ps) - 1}개를" if len(ps) > 1 else f"{ps[0].name} 을(를)"
            msg = f"{nm} {'휴지통으로 보냈습니다' if bin_ else '지웠습니다'}." if len(gone) == len(ps) else \
                f"{len(ps)}개 중 {len(gone)}개만 지웠습니다." if gone else "지우지 않았습니다."
            self._files_done({p.parent for p in ps}, msg)
            if err:
                messagebox.showerror(APP_NAME, f"지우지 못한 것이 있습니다.\n\n{err}", parent=self)
        self._file_work("지우는 중…", lambda: F.remove(ps, bin_, hwnd), after)

    # ------------------------------------------------------------ 되돌리기·새로 고침
    def _undo_last(self):
        if not self._undo:
            self._msg("되돌릴 것이 없습니다. (옮기기와 이름 바꾸기만 되돌릴 수 있고, 지운 것은 휴지통에서 되살립니다)")
            return
        if self._busy():
            return
        what, pairs = self._undo
        if any(not os.path.lexists(now) or (os.path.lexists(old) and F.key(now) != F.key(old)) for now, old in pairs):
            self._undo = None
            messagebox.showinfo(APP_NAME, f"{what}를 되돌릴 수 없습니다.\n그 뒤에 파일이 바뀌었거나 원래 자리에 같은 이름이 있습니다.", parent=self)
            return
        if what == "이름 바꾸기":
            now, old = pairs[0]
            self._rename(now, old.name, self.focus_get() or self.view, undoing=True)
            return
        parents = {F.key(old.parent): old.parent for _n, old in pairs}
        rest = None
        if len(parents) > 1:  # 여러 폴더에서 모아 옮긴 것: 원래 폴더별로 차례로
            rest = [(n, o) for n, o in pairs if F.key(o.parent) != next(iter(parents))]
        first = next(iter(parents))
        self._transfer([n for n, o in pairs if F.key(o.parent) == first], parents[first], True, undoing=True)
        self._undo_rest = rest if self._files_busy else None

    def _refresh_all(self):
        """F5: 지금 폴더의 사진과 왼쪽 목록을 다시 읽는다."""
        node = self.tree.focus()
        p = self._node_path(node) or self.folder
        self._info_cache.clear()
        self._files_done({x for x in (p, self.folder, p and p.parent) if x}, "새로 고쳤습니다.")

    # ------------------------------------------------------------ 속에서 쓰는 것
    def _busy(self) -> bool:
        if self._files_busy:
            self._msg("앞의 파일 작업이 아직 끝나지 않았습니다. 끝난 뒤 다시 하세요.")
        return self._files_busy

    def _let_go(self, ps: list[Path]):
        """옮기거나 지울 것을 이 프로그램이 붙잡고 있지 않게 한다."""
        if self.folder and any(F.inside(self.folder, p) or F.key(p.parent) == F.key(self.folder) for p in ps):
            self._gen += 1
            th = getattr(self, "_thumb_job", None)
            if th and th.is_alive():
                th.join(2)
        try:  # 파일 고르기 창이 작업 폴더를 그 안으로 바꿔 두었을 수 있다
            os.chdir(Path.home())
        except OSError:
            pass

    def _file_work(self, text: str, work, after):
        """윈도우 파일 작업을 뒤에서 하고, 끝나면 after(끝까지 했는지, 오류 글)."""
        if self._busy():
            return
        self._files_busy = True
        self._msg(text)
        self.configure(cursor="watch")

        def run():
            ok, err = False, None
            try:
                ok = work()
            except Exception as e:  # noqa: BLE001
                err = str(e)
                self._log_error(traceback.format_exc())

            def end():
                self._files_busy = False
                self.configure(cursor="")
                after(ok, err)
                rest, self._undo_rest = self._undo_rest, None
                if rest and ok:
                    self._undo = ("옮기기", rest)
                    self._undo_last()
            self.q.put(("call", end))
        threading.Thread(target=run, daemon=False).start()  # 프로그램을 닫아도 복사는 끝까지 한다

    def _path_changed(self, old: Path, new: Path | None):
        """옮기거나 지운 폴더가 즐겨찾기·최근 목록에 있으면 함께 고친다."""
        change = False
        for k in ("favs", "recent"):
            out = []
            for x in self._paths(k):
                if F.inside(x, old):
                    change, x = True, str(F.moved_path(x, old, new)) if new else None
                if x and x not in out:
                    out.append(x)
            if out != self._paths(k):
                self.cfg[k] = out
        if self.folder and new:
            at = F.moved_path(self.folder, old, new)
            if at:
                self.folder = at
        if change:
            self._save_cfg()
            self._tree_lock = True
            self.tree.selection_set(())
            self._fav_fill()
            self._recent_fill()

    def _files_done(self, dirs, msg: str, select: Path | None = None, moved=None, reload=True):
        """파일이 바뀐 뒤 폴더 목록과 사진 줄을 맞춘다. 보던 사진과 고른 사진은 되도록 지킨다."""
        self._tree_lock = True
        self._tree_sync(dirs)
        self._cut_show()
        here = self.folder
        while here and not here.is_dir() and here != here.parent:
            here = here.parent
        if here and reload and (here != self.folder or F.key(here) in {F.key(d) for d in dirs}
                                or F.key(here) != F.key(self.v_path.get() or here)):
            def swap(f):  # 이름이 바뀌었거나 폴더째 옮겨진 사진의 새 자리
                return next((n for n in (F.moved_path(f, a, b) for a, b in moved or ()) if n), f)
            keep, at = [swap(self.files[i]) for i in self.sel if i < len(self.files)], self.cur
            cur, was = (swap(self.files[at]), self.files[at].parent) if 0 <= at < len(self.files) else (None, None)
            for f in dirs:
                for k in [k for k in self._info_cache if k.parent == f]:
                    self._info_cache.pop(k, None)
            self.load_folder(here, select=select if select and F.key(select.parent) == F.key(here) else cur)
            if self.files and not select and cur and cur not in self.files and was == here:
                self.show(min(at, len(self.files) - 1))  # 보던 사진이 없어졌으면 그다음 사진
            self.sel = [self.files.index(f) for f in keep if f in self.files]
            self._draw_strip_marks()
            self._refresh_descs()
        self._tree_again()
        self._fav_mark()
        self._msg(msg)

    def _tree_sync(self, dirs):
        """펼쳐 둔 모양을 지키면서, 그 폴더들의 안쪽 줄만 실제와 맞춘다."""
        keys, t = {F.key(d) for d in dirs}, self.tree

        def walk(n):
            for c in t.get_children(n):
                if c == self._recent_node:
                    continue
                p, kids = self._node_path(c), t.get_children(c)
                if p and F.key(p) in keys and not (len(kids) == 1 and t.item(kids[0], "text") == "…"):
                    have = {F.key(self._node_path(k)): k for k in kids if self._node_path(k)}
                    subs = self._subfolders(p)
                    names = {F.key(d) for d in subs}
                    for k, kid in have.items():
                        if k not in names and not os.path.isdir(k):
                            t.delete(kid)
                    for i, d in enumerate(subs):
                        kid = have.get(F.key(d))
                        if kid is None:
                            kid = self._tree_add(c, d.name, d)
                        elif t.item(kid, "text") != f" {d.name}":  # 대소문자만 바뀐 이름
                            t.item(kid, text=f" {d.name}", values=[str(d)])
                        t.move(kid, c, i)
                walk(c)
        walk("")
