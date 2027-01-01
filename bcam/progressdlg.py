"""압축하고 푸는 동안 얼마나 됐는지 보여 주는 창. (B급뷰의 진행 창을 바탕으로 만들었다)"""
from __future__ import annotations

import time
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk


def spell(sec: float) -> str:
    sec = max(1, round(sec))
    return f"{sec}초" if sec < 60 else f"{sec // 60}분 {sec % 60}초" if sec % 60 else f"{sec // 60}분"


class GradientBar(tk.Canvas):
    """양 끝이 둥근 가는 막대. 채운 만큼 진한 파랑에서 밝은 하늘색으로 이어진다."""
    FROM, TO, BACK = (47, 100, 173), (120, 196, 250), (225, 230, 238)
    _SS = 4

    def __init__(self, master, bg: str, height: int):
        super().__init__(master, bg=bg, height=height, highlightthickness=0, bd=0)
        self.h, self.value, self._drawn = height, 0.0, None
        self.bind("<Configure>", lambda e: self.draw())

    def set(self, value: float):
        self.value = min(1.0, max(0.0, value))
        self.draw()

    def picture(self, wide: int) -> Image.Image:
        s, h = self._SS, self.h * self._SS
        im = Image.new("RGB", (wide * s, h), self["bg"])
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, wide * s - 1, h - 1), h // 2, fill=self.BACK)
        fill = round(wide * s * self.value)
        if fill > 0:
            fill = max(fill, h)  # 조금 찼을 때도 둥근 모양이 남게
            line = Image.new("RGB", (fill, 1))
            line.putdata([tuple(round(a + (b - a) * x / fill) for a, b in zip(self.FROM, self.TO)) for x in range(fill)])
            mask = Image.new("L", (fill, h))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, fill - 1, h - 1), h // 2, fill=255)
            im.paste(line.resize((fill, h)), (0, 0), mask)
        return im.resize((wide, self.h), Image.Resampling.LANCZOS)

    def draw(self):
        wide = self.winfo_width()
        now = (wide, round(wide * self.value))
        if wide > 10 and now != self._drawn:
            self._drawn = now
            self._ph = ImageTk.PhotoImage(self.picture(wide))
            self.delete("all")
            self.create_image(0, 0, image=self._ph, anchor="nw")


class ProgressWindow:
    """step(0~1 또는 None, 글)은 일하는 실에서 부르고, 화면은 스스로 고친다."""

    def __init__(self, app, title: str, name: str, parent: tk.Misc, bg: str, stop):
        self.parent, self.part, self.text, self._stop = parent, None, "준비하는 중", stop
        self.stopped = False
        self.t0 = self.mark = time.monotonic()
        self.w, body, foot = app._dialog(title, 380, 116)
        foot.destroy()
        self.w.resizable(False, False)
        k = max(1.0, self.w.winfo_fpixels("1i") / 96)
        self.name = tk.Label(body, text=name, bg=bg, fg="#202936", font=("Malgun Gothic", 9, "bold"), anchor="w")
        top, low = tk.Frame(body, bg=bg), tk.Frame(body, bg=bg)
        self.head = tk.Label(top, bg=bg, fg="#333", font=("Malgun Gothic", 9), anchor="w")
        self.pct = tk.Label(top, bg=bg, fg="#2F64AD", font=("Malgun Gothic", 9, "bold"), anchor="e")
        self.sub = tk.Label(low, bg=bg, fg="#59677A", font=("Malgun Gothic", 8), anchor="w")
        self.stop_btn = tk.Button(low, text="그만두기", command=self.stop, font=("Malgun Gothic", 8), bg=bg, fg="#444",
                                  activebackground=bg, activeforeground="#222", disabledforeground="#b9bdc5",
                                  relief="flat", bd=0, padx=0, pady=0, cursor="hand2")
        self.bar = GradientBar(body, bg, round(6 * k))
        self.pct.pack(side="right")
        self.head.pack(side="left")
        self.stop_btn.pack(side="right")
        self.sub.pack(side="left")
        self.name.pack(fill="x")
        top.pack(fill="x")
        self.bar.pack(fill="x", pady=round(5 * k))
        low.pack(fill="x")
        self.w.protocol("WM_DELETE_WINDOW", self.stop)
        self.w.bind("<Escape>", lambda e: self.stop())
        self._tick()

    def step(self, part: float | None, text: str):
        if text and text != self.text:
            self.text, self.mark = text, time.monotonic()
        self.part = part

    def rename(self, name: str):
        self._name = name

    def stop(self):
        if not self.stopped:
            self.stopped = True
            self.stop_btn.configure(state="disabled")
            self._stop()
            self._show()

    def _show(self):
        now, part = time.monotonic(), self.part
        if getattr(self, "_name", None):
            self.name.configure(text=self._name)
        self.head.configure(text="그만두는 중…" if self.stopped else self.text + "…")
        self.pct.configure(text="" if part is None else f"{int(part * 100)}%")
        goal = part or 0.0
        gap = goal - self.bar.value
        self.bar.set(goal if gap < 0.004 else self.bar.value + gap * 0.35)  # 뚝뚝 끊기지 않고 미끄러지듯
        t = now - self.mark
        known = part is not None and 0.03 <= part < 1 and t >= 2 and not self.stopped
        self.sub.configure(text=f"남은 시간 약 {spell(t / part * (1 - part))}" if known else f"지난 시간 {spell(now - self.t0)}")

    def _tick(self):
        if self.w.winfo_exists():
            self._show()
            self.w.after(40, self._tick)

    def close(self, then):
        """창을 닫고 then 을 부른다. 금방 끝난 일은 창이 번쩍이지 않게 잠깐 보여 준다."""
        def end():
            if self.w.winfo_exists():
                self.w.destroy()
            then()
        self.parent.nametowidget(".").after(max(0, round(300 - (time.monotonic() - self.t0) * 1000)), end)
