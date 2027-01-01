"""왼쪽 탐색기: 즐겨찾기 · 최근 압축 파일 · 바탕 화면 등 · 내 PC. B급뷰 탐색기를 가져와 압축 파일까지 펼치게 했다.

App에 섞어 쓰는 조각(mixin)이다. 줄은 세 가지다.
  폴더        values=[경로]
  압축 파일   values=[경로], tags=("arc",)   열면 안쪽 폴더가 그 아래에 펼쳐진다
  안쪽 폴더   values=["", 압축 안 이름], tags=("inner",)
"""
from __future__ import annotations

import os
import re
import stat
import string
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk
from typing import NamedTuple

from PIL import ImageTk

import fileops as F
import shellicon
import zipcore as Z

MENU_FONT = ("Malgun Gothic", 9)


class Item(NamedTuple):
    """PC 폴더 안의 한 줄."""
    path: Path
    is_dir: bool
    size: int
    when: float
    arc: bool

    @property
    def mtime(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.when)) if self.when else ""


def natural(name: str):
    """탐색기처럼 숫자를 크기대로: 2층이 10층보다 앞."""
    return [(0, int(x), "") if x.isdecimal() else (1, 0, x) for x in re.split(r"(\d+)", name.lower()) if x]


def long_name(p) -> Path:
    """C:\\Users\\HONG~1 같은 옛 짧은 이름을 원래 이름으로 (탐색기 줄과 견줄 수 있게)."""
    return Path(os.path.realpath(p)) if "~" in str(p) else Path(p)


def scan(folder: Path) -> list[Item]:
    """폴더 안의 폴더와 파일. 숨긴 것은 뺀다. 폴더를 읽을 수 없으면 OSError."""
    out = []
    with os.scandir(folder) as it:
        for d in it:
            try:
                s = d.stat(follow_symlinks=False)
                if getattr(s, "st_file_attributes", 0) & 2 or d.name.startswith((".", "$")):
                    continue
                is_dir, p = d.is_dir(), Path(d.path)
                # 나눠진 압축은 첫 조각만 압축 파일로 본다
                arc = not is_dir and stat.S_ISREG(s.st_mode) and Z.is_archive_name(p) and Z.first_volume(p) == p
                out.append(Item(p, is_dir, 0 if is_dir else s.st_size, s.st_mtime, arc))
            except (OSError, ValueError):
                continue
    return sorted(out, key=lambda x: (not x.is_dir, natural(x.path.name)))


class Explorer:
    _tree_lock = None
    _arc_node = ""              # 지금 연 압축 파일의 줄
    _arc_for: Path | None = None
    _inner: dict[str, str] = {}  # 압축 안 폴더 이름 → 줄

    def _build_explorer(self, f):
        """주소 칸과 폴더 나무."""
        self.v_path = tk.StringVar()
        e = self.addr = ttk.Entry(f, textvariable=self.v_path, font=("Malgun Gothic", 9))
        e.pack(fill="x", pady=(0, 4))
        e.bind("<Return>", lambda _e: self.open_path(self.v_path.get()))
        e.bind("<Escape>", lambda _e: self._show_path())
        tf = tk.Frame(f, bg=f["bg"])
        tf.pack(fill="both", expand=True)
        self._tree_style()
        self.tree = ttk.Treeview(tf, show="tree", selectmode="browse", style="Folder.Treeview")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(tf, orient="horizontal", command=self.tree.xview)  # 긴 폴더 이름·깊은 폴더용
        self.tree.configure(yscrollcommand=lambda *a: (sb.set(*a), self._edit_follow()),
                            xscrollcommand=lambda *a: (hsb.set(*a), self._edit_follow()))
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        self.tree.column("#0", stretch=False, width=220, minwidth=220)
        self.tree.tag_configure("hint", foreground="#888")
        self.tree.tag_configure("cut", foreground="#a3a8b0")   # 잘라낸 폴더
        self.tree.tag_configure("inner", foreground="#1f5aa6")  # 압축 파일 안의 폴더
        self.tree.tag_configure("menu", background="#e5f3ff")  # 오른쪽 단추로 누른 폴더
        self.tree.bind("<Configure>", lambda e: self._tree_width())
        self.tree.bind("<<TreeviewClose>>", lambda e: self.after(10, self._tree_width))
        self.tree.bind("<Shift-MouseWheel>", lambda e: self.tree.xview_scroll(int(-e.delta / 40), "units"))
        self.tree.bind("<<TreeviewOpen>>", self._tree_open)
        self.tree.bind("<<TreeviewSelect>>", self._tree_select)
        self.tree.bind("<ButtonPress-1>", self._tree_press)
        self.tree.bind("<Button-3>", self._tree_menu)
        self.tree.bind("<BackSpace>", lambda e: self.go_up())
        self._tree_roots()
        self._fav_mark()

    def _tree_style(self):
        """탐색기 모양: › 펼침 표시, 폴더 아이콘, 연한 파랑 선택 줄."""
        k = max(1.0, self.winfo_fpixels("1i") / 96)
        self._tree_px = n = int(16 * k)
        ph = lambda im: ImageTk.PhotoImage(im, master=self)  # noqa: E731
        self._tree_img = {"folder": ph(shellicon.folder_icon(n)), "star": ph(shellicon.star_icon(n)),
                          "clock": ph(shellicon.clock_icon(n)),
                          "pc": ph(shellicon.pc_icon(n)), "closed": ph(shellicon.chevron(n, False)),
                          "opened": ph(shellicon.chevron(n, True)), "leaf": ph(shellicon.chevron(n, None))}
        st, im = ttk.Style(self), self._tree_img
        # user2=안에 폴더 없음, user1=펼침. Tk 8.6은 "user1" 조건을 못 알아봐서 "!user1"(접힘)로 나눈다
        st.element_create("Folder.indicator", "image", im["opened"], ("user2", im["leaf"]), ("!user1", im["closed"]))
        st.layout("Folder.Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Folder.indicator", {"side": "left", "sticky": ""}), ("Treeitem.image", {"side": "left", "sticky": ""}),
            ("Treeitem.text", {"side": "left", "sticky": ""})]})])
        st.configure("Folder.Treeview", indent=n, background="white", fieldbackground="white", foreground="#111")
        st.map("Folder.Treeview", background=[("selected", "#cce8ff")], foreground=[("selected", "#000")])

    def _tree_add(self, parent, text, path: Path | None, img=None, inside=True, at="end", **kw):
        """폴더나 압축 파일 한 줄. 안쪽은 펼칠 때 읽는다. inside=False면 펼칠 수 없는 바로가기."""
        node = self.tree.insert(parent, at, text=f" {text}", values=[str(path) if path else ""],
                                image=img or self._tree_img["folder"], **kw)
        if path and inside:
            self.tree.insert(node, "end", text="…")
        return node

    def _tree_add_arc(self, parent, p: Path, at="end", text=None, inside=True):
        return self._tree_add(parent, text or p.name, p, self._icon(Z.ext_of(p.name)), inside, at, tags=("arc",))

    def _node_path(self, node) -> Path | None:
        """그 줄의 폴더나 압축 파일. 압축 안쪽 폴더는 None."""
        vals = self.tree.item(node, "values") if node and self.tree.exists(node) else ()
        return Path(str(vals[0])) if vals and vals[0] else None

    def _is_arc(self, node) -> bool:
        return bool(node) and "arc" in self.tree.item(node, "tags")

    def _node_inner(self, node) -> str | None:
        """압축 안쪽 폴더 이름. 압축 파일 줄이면 ""(맨 위), 아니면 None."""
        if node and "inner" in self.tree.item(node, "tags"):
            return next((k for k, n in self._inner.items() if n == node), None)
        return "" if node and node == self._arc_node else None

    def _tree_roots(self):
        def own(p):  # 그 폴더·드라이브의 실제 아이콘
            im = self._tree_img[str(p)] = ImageTk.PhotoImage(shellicon.path_icon(p, self._tree_px), master=self)
            return im
        self._fav_node = self._tree_add("", "즐겨찾기", None, self._tree_img["star"], open=True)
        self._fav_fill()
        self._recent_node = self._tree_add("", "최근 압축 파일", None, self._tree_img["clock"],
                                           open=bool(self.cfg.get("recent_open", True)))
        self._recent_fill()
        for nm, p in shellicon.known_folders():
            self._tree_add("", nm, p, own(p))
        self._pc_node = self._tree_add("", "내 PC", None, self._tree_img["pc"], open=True)
        if os.name == "nt":
            for ch in string.ascii_uppercase:
                d = Path(f"{ch}:\\")
                if os.path.exists(str(d)):
                    self._tree_add(self._pc_node, shellicon.drive_label(ch), d, own(d))
        else:
            self._tree_add(self._pc_node, "/", Path("/"))

    def _root_nodes(self):
        """지금 폴더를 찾기 시작할 줄: 즐겨찾기 폴더, 바탕 화면 등, 드라이브."""
        out = []
        for n in self.tree.get_children(""):
            out += self.tree.get_children(n) if n in (self._fav_node, self._pc_node) else (n,)
        return [n for n in out if self._node_path(n)]

    def _tree_fill(self, node):
        """처음 펼칠 때 안쪽을 읽는다. 압축 파일이면 연다."""
        kids = self.tree.get_children(node)
        if len(kids) == 1 and self.tree.item(kids[0], "text") == "…":
            p = self._node_path(node)
            if self._is_arc(node):
                self.tree.item(node, open=False)
                self.after(1, lambda: self._tree_open_arc(node, p))
                return
            self.tree.delete(kids[0])
            for x in self._tree_items(p):
                self._tree_kid(node, x)

    def _tree_kid(self, parent, x: Item):
        return self._tree_add_arc(parent, x.path) if x.arc else self._tree_add(parent, x.path.name, x.path)

    @staticmethod
    def _tree_items(folder: Path) -> list[Item]:
        """나무에 보일 것: 폴더, 그다음 압축 파일."""
        try:
            return [x for x in scan(folder) if x.is_dir or x.arc]
        except OSError:
            return []

    def _tree_open_arc(self, node, p: Path):
        if self.tree.exists(node):
            self._tree_hold()
            self.tree.focus(node)
            self.tree.selection_set(node)
            self.open(p)

    def _tree_hold(self):
        """프로그램이 줄을 고르는 동안에는 사람이 누른 것으로 여기지 않는다. 마지막으로 부른 뒤 잠깐까지."""
        if self._tree_lock:
            self.after_cancel(self._tree_lock)
        self._tree_lock = self.after(50, self._tree_unlock)

    def _tree_unlock(self):
        self._tree_lock = None

    def _tree_span(self, node, depth=None):
        """그 줄의 아이콘이 시작하는 자리와 글씨가 끝나는 자리 (px)."""
        if depth is None:
            depth, p = 0, self.tree.parent(node)
            while p:
                depth, p = depth + 1, self.tree.parent(p)
        n = self._tree_px
        x = depth * n + n + 4
        return x, x + n + self._tree_font.measure(self.tree.item(node, "text")) + 12

    def _tree_width(self):
        """펼쳐진 폴더 중 가장 긴 줄에 맞춰 칸 폭을 늘린다 (좌우 이동 바가 생김)."""
        if not hasattr(self, "_tree_font"):
            self._tree_font = tkfont.Font(root=self, font=ttk.Style(self).lookup("Treeview", "font") or ("Malgun Gothic", 9))
        need = 0

        def walk(node, depth):
            nonlocal need
            for c in self.tree.get_children(node):
                need = max(need, self._tree_span(c, depth)[1])
                if self.tree.item(c, "open"):
                    walk(c, depth + 1)
        walk("", 0)
        w = max(need, self.tree.winfo_width() - 2, 100)
        self.tree.column("#0", width=w, minwidth=w)

    def _here(self, node) -> bool:
        """그 줄이 지금 보고 있는 자리인지."""
        if self.arc:
            return node in self._inner.values() and self._node_inner(node) == self.cwd
        p = self._node_path(node)
        return bool(p and self.folder) and not self._is_arc(node) and F.key(p) == F.key(self.folder)

    def _tree_reveal(self):
        """나무에서 지금 자리(폴더, 또는 압축 안 폴더)를 펼쳐 보여 준다."""
        self._arc_place()
        node = self.tree.focus()
        clicked = bool(node) and self.tree.exists(node) and self.tree.selection() == (node,) and self._here(node)
        if not clicked:  # 이미 그 줄을 눌러 고른 것이면 다른 자리로 옮기지 않는다
            node = self._inner.get(self.cwd) if self.arc else self.folder and self._tree_find(self.folder)
            if not node:
                self.tree.selection_set(())
                return
        self._tree_hold()
        try:
            self.tree.selection_set(node)
            self.tree.focus(node)
            self.tree.see(node)
            self._tree_width()
            self.update_idletasks()
            h, box = self.tree.winfo_height(), self.tree.bbox(node)
            if not clicked and box and box[1] > h * 2 / 3:  # 맨 아래에 걸리면 아래 폴더도 보이게 조금 올린다
                self.tree.yview_scroll(int(h / 3 / max(1, box[3])), "units")
            x0, x1 = self._tree_span(node)
            total, width = self.tree.column("#0", "width"), self.tree.winfo_width()
            left = self.tree.xview()[0] * total
            if x1 > left + width or x0 < left:  # 이름이 안 보일 때만 옆으로 옮긴다
                self.tree.xview_moveto(max(0, min(x0 - self._tree_px * 2, x1 - width)) / total if x1 > width else 0)
        finally:
            self._tree_hold()

    # ---- 연 압축 파일의 안쪽 폴더 ----
    def _arc_place(self, fresh=False):
        """연 압축 파일 줄 아래에 안쪽 폴더를 펼친다. 닫았으면 접는다."""
        t, old = self.tree, self._arc_node
        have = bool(old) and t.exists(old)
        if self.arc and have and not fresh and (self._arc_for == self.arc.path):
            return
        self._tree_hold()
        if have:
            if t.parent(old):
                t.delete(*t.get_children(old))
                t.insert(old, "end", text="…")
                t.item(old, open=False)
            else:
                t.delete(old)
        self._arc_node, self._inner = "", {}
        a = self.arc
        if not a:
            return
        node, up = t.focus(), None
        mine = node and t.exists(node) and self._is_arc(node) and t.parent(node) not in ("", self._recent_node) \
            and F.key(self._node_path(node)) == F.key(a.path)
        if not mine:
            up = None if self._borrowed(a.path) else self._tree_find(a.path.parent)
            if up:
                self._tree_fill(up)
                t.item(up, open=True)
                node = next((c for c in t.get_children(up) if self._is_arc(c)
                             and self._node_path(c).name.lower() == a.path.name.lower()), None) or self._tree_add_arc(up, a.path)
            else:  # 압축 안에서 꺼낸 압축 파일: 맨 위에 따로
                node = self._tree_add("", a.path.name, None, self._icon(Z.ext_of(a.path.name)), at=0, tags=("arc",))
        t.delete(*t.get_children(node))
        self._arc_node, self._arc_for, self._inner = node, a.path, {"": node}
        for d in sorted((d for d in self.subdirs if d), key=lambda d: (d.count("/"), natural(d))):
            self._inner[d] = t.insert(self._inner[d.rpartition("/")[0]], "end", text=" " + d.rpartition("/")[2],
                                      values=["", d], image=self._tree_img["folder"], tags=("inner",))
        t.item(node, open=True)

    def _tree_find(self, folder: Path):
        """폴더에 해당하는 줄을 찾는다. 가장 가까운 즐겨찾기·드라이브에서 시작해 펼쳐 내려간다."""
        try:
            target = folder.resolve()
        except OSError:
            return None
        best, broot, blen = None, None, -1
        for node in self._root_nodes():
            try:
                rp = self._node_path(node).resolve()
                target.relative_to(rp)
            except (ValueError, OSError):
                continue
            if len(rp.parts) > blen:
                best, broot, blen = node, rp, len(rp.parts)
        if best is None:  # 드라이브로 잡지 않은 NAS(서버 공유 폴더): 내 PC 아래에 붙인다
            if not target.anchor:
                return None
            broot = Path(target.anchor)
            best = self._tree_add(self._pc_node, str(broot).rstrip("\\"), broot)
        node = best
        if self.tree.parent(node):
            self.tree.item(self.tree.parent(node), open=True)
        for part in target.relative_to(broot).parts:
            self._tree_fill(node)
            self.tree.item(node, open=True)
            nxt = next((c for c in self.tree.get_children(node)
                        if self._node_path(c) and self._node_path(c).name.lower() == part.lower()), None)
            if nxt is None:  # 숨김 폴더이거나 방금 생긴 폴더
                nxt = self._tree_add(node, part, self._node_path(node) / part)
            node = nxt
        return node

    def _tree_open(self, _e=None):
        node = self.tree.focus()
        if node:
            self._tree_fill(node)
        self.after(10, self._tree_width)

    def _tree_press(self, e):
        """› 표시를 누르면 탐색기처럼 펼치고 접기만 한다 (그 폴더의 안을 보여 주지는 않는다)."""
        if not self.tree.identify_element(e.x, e.y).endswith("indicator"):
            return None
        node = self.tree.identify_row(e.y)
        if self.tree.get_children(node):
            opened = bool(self.tree.item(node, "open"))
            if not opened:
                self._tree_fill(node)
                if self._is_arc(node) and node != self._arc_node:
                    return "break"  # 압축 파일은 열리면서 펼쳐진다
            self.tree.item(node, open=not opened)
            self.after(10, self._tree_width)
        return "break"

    def _tree_select(self, _e=None):
        if self._tree_lock:
            return
        node = self.tree.focus()
        if not node or not self.tree.exists(node) or self._here(node):
            return
        inner, p = self._node_inner(node), self._node_path(node)
        if inner is not None:
            self.go(inner)
        elif p and self._is_arc(node):
            self._open_known(p)
        elif p:
            self.load_folder(p)

    def _open_known(self, p: Path):
        """나무나 최근 목록의 압축 파일을 연다. 이미 연 것이면 맨 위로."""
        if self.arc and F.key(self.arc.path) == F.key(p):
            self.go("")
        elif p.is_file():
            self.open(p)
        else:
            self._msg(f"압축 파일을 찾을 수 없습니다 (옮겼거나 이름이 바뀜): {p}")
            self._tree_again()

    def _open_explorer(self, p: Path):
        try:
            os.startfile(str(p))  # noqa: S606
        except (OSError, AttributeError):
            self._msg("그 위치를 찾을 수 없습니다.")

    def _tree_refresh(self, node):
        """그 폴더 안을 다시 읽는다."""
        if node == self._arc_node:
            self.reopen()
            return
        opened = self.tree.item(node, "open")
        self._tree_hold()  # 고른 줄이 잠깐 지워져도 다른 폴더를 열지 않게
        self.tree.delete(*self.tree.get_children(node))
        self.tree.insert(node, "end", text="…")
        if opened:
            self._tree_fill(node)
        self._tree_again()

    def _tree_fold(self):
        """지금 자리로 가는 길만 남기고 모두 접는다."""
        def fold(n):
            for c in self.tree.get_children(n):
                fold(c)
            self.tree.item(n, open=n in (self._fav_node, self._pc_node))
        for n in self.tree.get_children(""):
            if n != self._recent_node:  # 최근 목록은 한 단계뿐이라 그대로 둔다
                fold(n)
        self._tree_again()

    def _tree_again(self):
        """고른 줄을 지우거나 접은 뒤 지금 자리를 다시 찾아 보여 준다."""
        self._tree_hold()
        self.tree.selection_set(())
        if self.arc or (self.folder and self.folder.is_dir()):
            self._tree_reveal()
        self._tree_width()

    # ---- 즐겨찾기 ----
    def _paths(self, key: str) -> list[str]:
        """설정에 저장해 둔 폴더 목록 (favs: 즐겨찾기 폴더, recent: 최근에 연 압축 파일)."""
        v = self.cfg.get(key)
        return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []

    def _favs(self) -> list[str]:
        return self._paths("favs")

    @staticmethod
    def _short_names(paths: list[Path]) -> list[str]:
        """목록에 보일 이름. 이름이 같은 폴더는 위 폴더 이름을 함께 보여 준다."""
        names = [p.name or str(p) for p in paths]
        return [f"{nm} ({p.parent.name})" if names.count(nm) > 1 else nm for p, nm in zip(paths, names)]

    def _is_fav(self, p: Path) -> bool:
        return os.path.normcase(str(p)) in (os.path.normcase(x) for x in self._favs())

    def toggle_fav(self, p: Path):
        key = os.path.normcase(str(p))
        if self._is_fav(p):
            self.cfg["favs"] = [x for x in self._favs() if os.path.normcase(x) != key]
            self._msg(f"즐겨찾기에서 뺐습니다: {p.name or p}")
        else:
            self.cfg["favs"] = self._favs() + [str(p)]
            self._msg(f"즐겨찾기에 넣었습니다: {p.name or p}")
        self._save_cfg()
        self._tree_hold()
        self._fav_fill()
        self._tree_again()
        self._fav_mark()

    def _fav_fill(self):
        self.tree.delete(*self.tree.get_children(self._fav_node))
        favs = [Path(x) for x in self._favs()]
        for p, nm in zip(favs, self._short_names(favs)):
            self._tree_add(self._fav_node, nm, p)
        if not favs:
            self.tree.insert(self._fav_node, "end", text="(자주 쓰는 폴더를 넣으세요)", values=[""],
                             image=self._tree_img["leaf"], tags=("hint",))

    def _fav_mark(self):
        on = bool(self.folder) and self._is_fav(self.folder)
        self.fav_btn.configure(text="★ 즐겨찾기" if on else "☆ 즐겨찾기", fg="#c98a00" if on else "#222")

    # ---- 최근에 연 압축 파일 ----
    def _recent_add(self, p: Path, most: int):
        key, old = os.path.normcase(str(p)), self._paths("recent")
        new = ([str(p)] + [x for x in old if os.path.normcase(x) != key])[:most]
        if new != old:
            self.cfg["recent"] = new
            self._save_cfg()
            if getattr(self, "_recent_job", None):
                self.after_cancel(self._recent_job)
            self._recent_job = self.after(700, self._recent_fill)  # 두 번 누르는 사이에 줄이 밀리지 않게 조금 뒤에

    def _recent_fill(self):
        self._recent_job = None
        t, top = self.tree, self._recent_node
        if any(t.parent(n) == top for n in t.selection()):
            return  # 이 목록에서 고른 동안에는 순서를 바꾸지 않는다 (누른 줄이 도망가지 않게)
        old, ps = t.get_children(top), [Path(x) for x in self._paths("recent")]
        first = round(t.yview()[0] * self._tree_rows())  # 맨 위에 보이는 줄 번호
        for p, nm in zip(ps, self._short_names(ps)):
            self._tree_add_arc(top, p, text=nm, inside=False)
        if not ps:
            t.insert(top, "end", text="(압축 파일을 열면 여기에 쌓입니다)", values=[""], image=self._tree_img["leaf"],
                     tags=("hint",))
        t.delete(*old)
        more = len(t.get_children(top)) - len(old)
        if first and more and t.item(top, "open"):  # 아래를 보고 있었으면 보던 자리를 지킨다
            t.update_idletasks()
            t.yview_moveto((first + more) / max(1, self._tree_rows()))
        if hasattr(self, "_tree_font"):
            self._tree_width()

    def _tree_rows(self, node="") -> int:
        """펼쳐져 있는 줄 수."""
        return sum(1 + (self._tree_rows(c) if self.tree.item(c, "open") else 0) for c in self.tree.get_children(node))

    def _recent_drop(self, p: Path | None = None):
        """최근 목록에서 한 줄 또는 모두 지운다 (파일은 그대로)."""
        key = os.path.normcase(str(p)) if p else None
        self.cfg["recent"] = [x for x in self._paths("recent") if key and os.path.normcase(x) != key]
        self._save_cfg()
        self._tree_hold()
        self.tree.selection_set(())
        self._recent_fill()
        self._tree_again()
