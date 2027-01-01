"""가운데 목록에서 마우스로 끌어 여러 줄을 고르기 (윈도우 탐색기처럼).

  안 고른 줄이나 빈 곳에서 끌기   지나간 줄을 모두 고른다 (되돌아오면 줄어든다)
  Ctrl + 안 고른 줄에서 끌기      고른 것에 더한다
  Ctrl + 고른 줄에서 끌기         고른 것에서 뺀다
  고른 줄에서 끌기                파일을 밖으로 끌어낸다 (tkdnd가 맡는다)
"""
from __future__ import annotations

from tkinter import ttk

TAG = "ZipPick"
SHIFT, CTRL = 0x0001, 0x0004
START = 5      # 이만큼(px) 움직여야 끌기로 본다
SCROLL_MS = 60


class DragPick:
    def __init__(self, tree: ttk.Treeview):
        self.t = tree
        self.band = None    # 끌어 고르는 중: (시작 줄 번호, 처음에 고른 것, set·add·remove)
        self.later = None   # 고른 줄을 눌렀다: 끌지 않고 떼면 그 줄만 남긴다
        self.mark = None    # Shift로 이어 고를 때의 시작 줄
        self.moved = False
        self._job = None
        # tkdnd(끌어내기) 다음, 원래 동작(Treeview) 앞에 끼어든다
        tags = list(tree.bindtags())
        tags.insert(tags.index("Treeview"), TAG)
        tree.bindtags(tags)
        tree.bind_class(TAG, "<ButtonPress-1>", self._press)
        tree.bind_class(TAG, "<B1-Motion>", self._move)
        tree.bind_class(TAG, "<ButtonRelease-1>", self._release)

    def dragging_out(self) -> bool:
        """지금 끌기가 파일을 밖으로 내는 것이면 True. 그러면 떼어도 고른 것을 그대로 둔다."""
        if self.band:
            return False
        self.later = None
        return True

    def _press(self, e):
        t = self.t
        self._stop()
        self.band = self.later = None
        self.moved = False
        if t.identify_region(e.x, e.y) in ("heading", "separator"):
            return None  # 제목 줄: 순서 바꾸기, 칸 너비
        t.focus_set()
        rows, row, sel = t.get_children(), t.identify_row(e.y), set(t.selection())
        self.at = (e.x, e.y)
        if row:
            t.focus(row)
        if e.state & SHIFT and row:
            a = rows.index(self.mark) if self.mark in rows else 0
            self._set(rows, a, rows.index(row), sel if e.state & CTRL else set(), "add")
            return "break"
        self.mark = row or None
        i = rows.index(row) if row else len(rows)
        if e.state & CTRL:
            self.band = (i, sel, "remove" if row in sel else "add")
            if row:
                t.selection_toggle(row)
        elif row in sel:
            self.later = row
        else:
            self.band = (i, set(), "set")
            t.selection_set([row] if row else [])
        return "break"

    def _set(self, rows, a, b, base, how):
        a, b = sorted((a, b))
        run = set(rows[a:b + 1])
        want = base - run if how == "remove" else base | run
        new = [r for r in rows if r in want]
        if new != list(self.t.selection()):
            self.t.selection_set(new)

    def _move(self, e):
        if not self.band:
            return "break" if self.later else None
        if not self.moved and abs(e.x - self.at[0]) < START and abs(e.y - self.at[1]) < START:
            return "break"
        self.moved, self.y = True, e.y
        self._reach()
        if self._job is None and self._outside():
            self._job = self.t.after(SCROLL_MS, self._scroll)
        return "break"

    def _top(self) -> int:
        """제목 줄 아래, 첫 줄이 시작하는 높이."""
        return next((y for y in range(0, 80) if self.t.identify_region(5, y) != "heading"), 0)

    def _outside(self) -> int:
        return -1 if self.y < self._top() else 1 if self.y >= self.t.winfo_height() else 0

    def _reach(self):
        """마우스가 있는 줄까지 고른다."""
        t, rows = self.t, self.t.get_children()
        if not rows:
            return
        top = self._top()
        y = min(max(self.y, top + 1), t.winfo_height() - 3)
        row = t.identify_row(y)
        i = rows.index(row) if row else len(rows)
        self._set(rows, self.band[0], i, self.band[1], self.band[2])
        if row:
            t.focus(row)

    def _scroll(self):
        """목록 밖으로 끌고 있으면 그쪽으로 계속 넘긴다."""
        self._job = None
        way = self._outside() if self.band else 0
        if way:
            self.t.yview_scroll(way, "units")
            self._reach()
            self._job = self.t.after(SCROLL_MS, self._scroll)

    def _stop(self):
        if self._job:
            self.t.after_cancel(self._job)
            self._job = None

    def _release(self, _e):
        self._stop()
        busy = self.band or self.later
        if self.later and self.t.exists(self.later):
            self.t.selection_set([self.later])
        self.band = self.later = None
        return "break" if busy else None
