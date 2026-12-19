"""B급 프로그램 공통 틀: 맨 위 진한 파랑 띠와 맨 아래 연한 파랑 정보 줄.

B급PDF·B급stamp·B급뷰가 똑같은 파일을 쓴다. 색을 바꿀 때는 세 곳을 함께 바꾼다.
"""
from __future__ import annotations

import sys
import tkinter as tk

HEAD_BG = "#2F4F7A"      # 맨 위 띠
HEAD_FG = "#FFFFFF"
HEAD_SUB = "#C9D7EA"     # 띠 안의 버전·안내 글씨
STATUS_BG = "#E3EBF5"    # 맨 아래 정보 줄
STATUS_FG = "#2B4364"
STATUS_LINE = "#C9D6E6"

_FONT = "Malgun Gothic"


def make_head(win: tk.Misc, name: str, version: str, hint: str = "") -> tk.Frame:
    """프로그램 이름·버전·안내를 담은 파랑 띠를 창 맨 위에 붙인다."""
    head = tk.Frame(win, bg=HEAD_BG, padx=12, pady=4)
    head.pack(fill="x")
    tk.Label(head, text=name, bg=HEAD_BG, fg=HEAD_FG, font=(_FONT, 12, "bold")).pack(side="left")
    tk.Label(head, text=f"v{version}", bg=HEAD_BG, fg=HEAD_SUB, font=(_FONT, 9)).pack(side="left", padx=(8, 0))
    if hint:
        tk.Label(head, text=hint, bg=HEAD_BG, fg=HEAD_SUB, font=(_FONT, 9)).pack(side="right")
    _color_caption(win)
    return head


def make_status(win: tk.Misc) -> tuple[tk.Frame, tk.Label]:
    """연한 파랑 정보 줄을 창 맨 아래에 붙인다. (줄 전체, 글씨 라벨)을 돌려준다."""
    box = tk.Frame(win, bg=STATUS_BG)
    box.pack(fill="x", side="bottom")
    tk.Frame(box, bg=STATUS_LINE, height=1).pack(fill="x")
    label = tk.Label(box, bg=STATUS_BG, fg=STATUS_FG, font=(_FONT, 9), anchor="w", padx=14, pady=4)
    label.pack(side="left", fill="x", expand=True)
    return box, label


def _color_caption(win: tk.Misc) -> None:
    """윈도우 11이면 창 제목 줄도 같은 파랑으로. 윈도우 10은 지원하지 않아 그대로 둔다."""
    if sys.platform != "win32" or sys.getwindowsversion().build < 22000:
        return

    def apply():
        try:
            import ctypes
            from ctypes import wintypes
            user32, dwmapi = ctypes.windll.user32, ctypes.windll.dwmapi
            user32.GetParent.argtypes, user32.GetParent.restype = [wintypes.HWND], wintypes.HWND
            hwnd = wintypes.HWND(user32.GetParent(win.winfo_id()))
            for attr, color in ((35, HEAD_BG), (36, HEAD_FG)):  # 제목 줄 배경, 제목 글씨
                r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
                val = wintypes.DWORD(r | g << 8 | b << 16)
                dwmapi.DwmSetWindowAttribute(hwnd, wintypes.DWORD(attr), ctypes.byref(val), ctypes.sizeof(val))
        except Exception:  # noqa: BLE001 - 색을 못 바꿔도 프로그램은 그대로 쓸 수 있다
            pass
    win.after(10, apply)
