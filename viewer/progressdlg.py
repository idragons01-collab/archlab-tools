"""오래 걸리는 일을 하는 동안 몇 장째인지, 얼마나 남았는지 보여 주는 창."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk


class Stopped(Exception):
    """사람이 [그만두기]를 눌렀다."""


def spell(sec: float) -> str:
    sec = max(1, round(sec))
    return f"{sec}초" if sec < 60 else f"{sec // 60}분 {sec % 60}초" if sec % 60 else f"{sec // 60}분"


class ProgressWindow:
    """step 은 일하는 실에서 부르고, 화면은 0.1초마다 스스로 고친다 (사진 한 장이 오래 걸려도 지난 시간이 계속 움직인다)."""

    def __init__(self, app, title: str, total: int, parent: tk.Misc, bg: str):
        self.parent, self.now, self.total = parent, 0, total
        self.stopped = False
        self.t0 = time.monotonic()
        self.w, body, foot = app._dialog(title, 460, 200)
        self.w.transient(parent)
        self.w.resizable(False, False)
        self.head = tk.Label(body, bg=bg, fg="#222", font=("Malgun Gothic", 11, "bold"), anchor="w")
        self.head.pack(fill="x", pady=(6, 8))
        self.bar = ttk.Progressbar(body, maximum=max(1, total))
        self.bar.pack(fill="x", ipady=3)
        self.sub = tk.Label(body, bg=bg, fg="#666", font=("Malgun Gothic", 9), anchor="w")
        self.sub.pack(fill="x", pady=(8, 0))
        self.stop_btn = app._btn(foot, "그만두기", self.stop)
        self.w.protocol("WM_DELETE_WINDOW", self.stop)
        self.w.bind("<Escape>", lambda e: self.stop())
        self.w.bind("<Destroy>", lambda e: e.widget is self.w and setattr(self, "stopped", True), add="+")
        self._tick()

    def step(self, n: int, total: int):
        self.now, self.total = n, total
        if self.stopped:
            raise Stopped

    def stop(self):
        self.stopped = True
        self.stop_btn.configure(state="disabled")
        self._show()

    def _show(self):
        n, total, t = self.now, max(1, self.total), time.monotonic() - self.t0
        if self.stopped:
            text = "그만두는 중…"
        elif n >= total:
            text = "사진을 다 넣었습니다. 파일을 저장하는 중…"
            self.stop_btn.configure(state="disabled")  # 거의 끝나 멈출 자리가 없다
        else:
            text = f"사진 {total}장 중 {n}장 넣음  ({n * 100 // total}%)"
        self.head.configure(text=text)
        self.bar.configure(value=n)
        left = f"  ·  남은 시간 약 {spell(t / n * (total - n))}" if n >= 2 and t >= 1.5 and n < total and not self.stopped else ""
        self.sub.configure(text=f"지난 시간 {spell(t)}{left}")

    def _tick(self):
        if self.w.winfo_exists():
            self._show()
            self.w.after(100, self._tick)

    def close(self, then):
        """창을 닫고 then 을 부른다. 금방 끝난 일은 창이 번쩍이지 않게 잠깐 보여 준다."""
        def end():
            if self.w.winfo_exists():
                self.w.destroy()
            if self.parent.winfo_exists() and self.parent.winfo_toplevel() is not self.parent.nametowidget("."):
                self.parent.grab_set()  # 뒤에 있던 창을 다시 쓸 수 있게
            then()
        self.parent.nametowidget(".").after(max(0, round(400 - (time.monotonic() - self.t0) * 1000)), end)
