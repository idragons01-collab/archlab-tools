"""창이 화면 밖으로 나가지 않게 크기와 자리를 정한다. (B급PDF·B급stamp·B급뷰가 똑같은 파일을 쓴다)

자리는 윈도우가 새 창에 정해 주는 곳(여러 모니터 중 어느 쪽인지 포함)을 그대로 쓰고,
작업 표시줄을 뺀 화면을 벗어나는 만큼만 당긴다. 화면보다 큰 창은 화면에 맞게 줄인다.
"""
from __future__ import annotations

import sys
import tkinter as tk


def fit(x: int, y: int, w: int, h: int, area: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """(x, y, w, h) 창을 area(왼쪽, 위, 오른쪽, 아래) 안에 넣은 값. 모두 테두리를 포함한 크기."""
    left, top, right, bottom = area
    w, h = min(w, right - left), min(h, bottom - top)
    return max(left, min(x, right - w)), max(top, min(y, bottom - h)), w, h


def place(win: tk.Wm, w: int, h: int, at: tuple[int, int] | None = None) -> tuple[int, int]:
    """안쪽 크기 w×h 창을 화면 안에 놓고 실제로 정한 안쪽 크기를 돌려준다. at이 없으면 윈도우가 정하는 자리."""
    edge_w, edge_h = 0, 0
    try:
        edge_w, edge_h = _edges()
        if at is None:
            at = _default_pos(w + edge_w, h + edge_h)
        area = _work_area(*at)
    except Exception:  # noqa: BLE001 - 화면 정보를 못 읽으면 주 화면 크기로 어림한다
        at = at or (40, 40)
        area = (0, 0, win.winfo_screenwidth(), win.winfo_screenheight() - 80)
    x, y, fw, fh = fit(*at, w + edge_w, h + edge_h, area)
    w, h = fw - edge_w, fh - edge_h
    win.geometry(f"{w}x{h}+{x}+{y}")
    return w, h


def move(win: tk.Wm, x: int, y: int, near: tuple[int, int]) -> None:
    """크기가 내용으로 정해지는 창을 near 점이 있는 모니터 안의 (x, y)에 놓는다. 크기는 그대로 둔다."""
    try:
        edge_w, edge_h = _edges()
        x, y, _w, _h = fit(x, y, win.winfo_reqwidth() + edge_w, win.winfo_reqheight() + edge_h, _work_area(*near))
    except Exception:  # noqa: BLE001
        pass
    win.geometry(f"+{x}+{y}")


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    _u = ctypes.WinDLL("user32")  # 다른 모듈이 쓰는 windll 과 섞이지 않게 따로 연다
    _u.CreateWindowExW.restype = wintypes.HWND
    _u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] + [
        ctypes.c_int] * 4 + [wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    _u.DestroyWindow.argtypes = [wintypes.HWND]
    _u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _u.MonitorFromPoint.restype = wintypes.HMONITOR
    _u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    _u.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]


def _edges() -> tuple[int, int]:
    """창 테두리와 제목 줄이 안쪽 크기에 더하는 가로, 세로."""
    m = _u.GetSystemMetrics
    pad = m(92)  # SM_CXPADDEDBORDER
    return 2 * (m(32) + pad), 2 * (m(33) + pad) + m(4)  # SM_CXSIZEFRAME, SM_CYSIZEFRAME, SM_CYCAPTION


def _default_pos(w: int, h: int) -> tuple[int, int]:
    """윈도우가 새 창에 정해 주는 자리. 보이지 않는 창을 잠깐 만들어 물어본다."""
    use_default = -0x80000000  # CW_USEDEFAULT
    hwnd = _u.CreateWindowExW(0, "STATIC", None, 0x00CF0000, use_default, 0, w, h, None, None, None, None)
    if not hwnd:
        raise ctypes.WinError()
    try:
        rc = wintypes.RECT()
        _u.GetWindowRect(hwnd, ctypes.byref(rc))
        return rc.left, rc.top
    finally:
        _u.DestroyWindow(hwnd)


def _work_area(x: int, y: int) -> tuple[int, int, int, int]:
    """(x, y)가 있는 모니터에서 작업 표시줄을 뺀 자리. 모니터 밖이면 가장 가까운 모니터."""
    info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
    if not _u.GetMonitorInfoW(_u.MonitorFromPoint(wintypes.POINT(x, y), 2), ctypes.byref(info)):
        raise ctypes.WinError()
    r = info.rcWork
    return r.left, r.top, r.right, r.bottom
