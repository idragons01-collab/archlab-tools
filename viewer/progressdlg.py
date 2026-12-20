"""오래 걸리는 일을 하는 동안 몇 장째인지, 얼마나 남았는지 보여 주는 창."""
from __future__ import annotations

import time
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk


class Stopped(Exception):
    """사람이 [그만두기]를 눌렀다."""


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
    """step 은 일하는 실에서 부르고, 화면은 스스로 고친다 (사진 한 장이 오래 걸려도 시간이 계속 움직인다)."""

    def __init__(self, app, title: str, total: int, parent: tk.Misc, bg: str):
        self.parent, self.now, self.total = parent, 0, total
        self.stopped = False
        self.t0 = time.monotonic()
        self.w, body, foot = app._dialog(title, 320, 92)
        foot.destroy()
        self.w.transient(parent)
        self.w.resizable(False, False)
        k = max(1.0, self.w.winfo_fpixels("1i") / 96)
        top, low = tk.Frame(body, bg=bg), tk.Frame(body, bg=bg)
        self.head = tk.Label(top, bg=bg, fg="#333", font=("Malgun Gothic", 9), anchor="w")
        self.pct = tk.Label(top, bg=bg, fg="#2F64AD", font=("Malgun Gothic", 9, "bold"), anchor="e")
        self.sub = tk.Label(low, bg=bg, fg="#8a8f98", font=("Malgun Gothic", 8), anchor="w")
        self.stop_btn = tk.Button(low, text="그만두기", command=self.stop, font=("Malgun Gothic", 8), bg=bg, fg="#666", activebackground=bg,
                                  activeforeground="#222", disabledforeground="#b9bdc5", relief="flat", bd=0, padx=0, pady=0, cursor="hand2")
        self.bar = GradientBar(body, bg, round(6 * k))
        self.pct.pack(side="right")
        self.head.pack(side="left")
        self.stop_btn.pack(side="right")
        self.sub.pack(side="left")
        top.pack(fill="x")
        self.bar.pack(fill="x", pady=round(5 * k))
        low.pack(fill="x")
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
            text = "파일을 저장하는 중…"
            self.stop_btn.configure(state="disabled")  # 거의 끝나 멈출 자리가 없다
        else:
            text = f"사진 {total}장 중 {n}장"
        self.head.configure(text=text)
        self.pct.configure(text=f"{n * 100 // total}%")
        gap = n / total - self.bar.value
        self.bar.set(n / total if abs(gap) < 0.004 else self.bar.value + gap * 0.35)  # 뚝뚝 끊기지 않고 미끄러지듯
        known = n >= 2 and t >= 1.5 and n < total and not self.stopped
        self.sub.configure(text=f"남은 시간 약 {spell(t / n * (total - n))}" if known else f"지난 시간 {spell(t)}")

    def _tick(self):
        if self.w.winfo_exists():
            self._show()
            self.w.after(40, self._tick)

    def close(self, then):
        """창을 닫고 then 을 부른다. 금방 끝난 일은 창이 번쩍이지 않게 잠깐 보여 준다."""
        def end():
            if self.w.winfo_exists():
                self.w.destroy()
            if self.parent.winfo_exists() and self.parent.winfo_toplevel() is not self.parent.nametowidget("."):
                self.parent.grab_set()  # 뒤에 있던 창을 다시 쓸 수 있게
            then()
        self.parent.nametowidget(".").after(max(0, round(400 - (time.monotonic() - self.t0) * 1000)), end)
