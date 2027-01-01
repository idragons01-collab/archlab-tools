"""윈도우 기능: 모니터·창 목록, 녹화에 안 찍히는 창, 마우스가 통과하는 창, 어디서나 듣는 단축키."""
from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
from dataclasses import dataclass

WIN = sys.platform == "win32"


@dataclass
class Monitor:
    name: str
    rect: tuple            # 왼쪽, 위, 폭, 높이
    main: bool = False
    output: tuple | None = None  # (ddagrab 번호, 왼쪽, 위)


def dpi_aware():
    """모니터마다 배율이 달라도 진짜 픽셀로 셈하게 한다. 창을 만들기 전에 부른다."""
    if WIN:
        try:
            if not ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:  # noqa: BLE001
            pass
        try:  # 실행 파일에 이미 정해져 있으면 이 실(thread)만이라도
            f = ctypes.windll.user32.SetThreadDpiAwarenessContext
            f.restype, f.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
            f(ctypes.c_void_p(-4))
        except Exception:  # noqa: BLE001
            pass


if WIN:
    import ctypes
    from ctypes import wintypes as w

    _u = ctypes.WinDLL("user32")
    _dwm = ctypes.WinDLL("dwmapi")
    _PROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    _MPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)

    class _MONITORINFOEX(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD), ("szDevice", w.WCHAR * 32)]

    class _OUTPUT(ctypes.Structure):
        _fields_ = [("name", w.WCHAR * 32), ("rect", w.RECT), ("on", w.BOOL), ("rotation", w.UINT), ("mon", w.HMONITOR)]

    class _GUID(ctypes.Structure):
        _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]

    _u.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.c_void_p]
    _u.EnumDisplayMonitors.argtypes = [w.HDC, ctypes.c_void_p, _MPROC, w.LPARAM]
    _u.EnumWindows.argtypes = [_PROC, w.LPARAM]
    _u.GetAncestor.argtypes, _u.GetAncestor.restype = [w.HWND, w.UINT], w.HWND
    _u.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
    _u.SetWindowLongW.argtypes = [w.HWND, ctypes.c_int, w.LONG]
    _u.SetWindowDisplayAffinity.argtypes = [w.HWND, w.DWORD]
    _u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    _u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    for _f in ("IsWindow", "IsWindowVisible", "IsIconic", "SetForegroundWindow"):
        getattr(_u, _f).argtypes = [w.HWND]
    _u.GetWindowThreadProcessId.argtypes, _u.GetWindowThreadProcessId.restype = [w.HWND, ctypes.c_void_p], w.DWORD
    _u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    _u.GetWindowRect.argtypes = [w.HWND, ctypes.c_void_p]
    _dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]

    def _box(r) -> tuple:
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def _call(p, i, *args, types=()):
        """COM 물건 p의 i번째 기능."""
        vt = ctypes.cast(p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vt[i])(p, *args)

    def sound_ids() -> tuple:
        """지금 윈도우가 기본으로 쓰는 (스피커, 마이크). 없으면 빈 글자. 찍는 중에 이어폰을 꽂았는지 안다."""
        out, en, ole = [], ctypes.c_void_p(), ctypes.windll.ole32
        cls = _GUID(0xBCDE0395, 0xE52F, 0x467C, (ctypes.c_ubyte * 8)(0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E))
        iid = _GUID(0xA95664D2, 0x9614, 0x4F35, (ctypes.c_ubyte * 8)(0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6))
        ole.CoInitialize(None)  # 이미 되어 있으면 아무 일도 없다
        if ole.CoCreateInstance(ctypes.byref(cls), None, 1, ctypes.byref(iid), ctypes.byref(en)):
            raise OSError("소리 장치 목록을 열 수 없음")
        for flow in (0, 1):
            dev, name = ctypes.c_void_p(), ctypes.c_void_p()
            text = ""
            if not _call(en, 4, flow, 1, ctypes.byref(dev), types=(ctypes.c_int, ctypes.c_int, ctypes.c_void_p)):
                if not _call(dev, 5, ctypes.byref(name), types=(ctypes.c_void_p,)):
                    text = ctypes.wstring_at(name.value)
                    ole.CoTaskMemFree(name)
                _call(dev, 2)
            out.append(text)
        _call(en, 2)
        return tuple(out)

    def keep_awake(on: bool):
        """찍는 동안 화면이 꺼지거나 PC가 잠들지 않게 한다."""
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000003 if on else 0x80000000))

    def _dxgi() -> dict:
        """빠른 화면 받기(ddagrab)가 쓰는 모니터 번호. 첫 그래픽 카드에 물린 모니터만 된다."""
        call = _call
        out, fac, ada = {}, ctypes.c_void_p(), ctypes.c_void_p()
        iid = _GUID(0x770aae78, 0xf26f, 0x4dba, (ctypes.c_ubyte * 8)(0xa8, 0x29, 0x25, 0x3c, 0x83, 0xd1, 0xb3, 0x87))
        if ctypes.WinDLL("dxgi").CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(fac)):
            return out
        pp = (w.UINT, ctypes.c_void_p)
        if not call(fac, 12, 0, ctypes.byref(ada), types=pp):  # EnumAdapters1
            for i in range(16):
                o = ctypes.c_void_p()
                if call(ada, 7, i, ctypes.byref(o), types=pp):  # EnumOutputs
                    break
                d = _OUTPUT()
                if not call(o, 7, ctypes.byref(d), types=(ctypes.c_void_p,)) and d.rotation in (0, 1):  # GetDesc
                    out[_box(d.rect)] = i
                call(o, 2)
            call(ada, 2)
        call(fac, 2)
        return out

    def monitors() -> list[Monitor]:
        try:
            fast = _dxgi()
        except Exception:  # noqa: BLE001
            fast = {}
        got = []

        def each(h, _dc, _r, _l):
            i = _MONITORINFOEX(cbSize=ctypes.sizeof(_MONITORINFOEX))
            if _u.GetMonitorInfoW(h, ctypes.byref(i)):
                r = _box(i.rcMonitor)
                got.append(Monitor("", r, bool(i.dwFlags & 1), (fast[r], r[0], r[1]) if r in fast else None))
            return True
        _u.EnumDisplayMonitors(None, None, _MPROC(each), 0)
        got.sort(key=lambda m: (not m.main, m.rect[0], m.rect[1]))
        for n, m in enumerate(got, 1):
            m.name = f"모니터 {n}" + (" (주)" if m.main else "")
        return got

    def windows(skip: set[int]) -> list[tuple[int, str]]:
        """제목이 있고 화면에 보이는 창 (앞에 있는 것부터)."""
        out = []

        def each(h, _l):
            buf = ctypes.create_unicode_buffer(300)
            _u.GetWindowTextW(h, buf, 300)
            hidden = w.DWORD()
            _dwm.DwmGetWindowAttribute(h, 14, ctypes.byref(hidden), 4)
            tool = _u.GetWindowLongW(h, -20) & 0x80
            if buf.value and _u.IsWindowVisible(h) and not hidden.value and not tool and h not in skip:
                cls = ctypes.create_unicode_buffer(60)
                _u.GetClassNameW(h, cls, 60)
                if cls.value not in ("Progman", "WorkerW", "Shell_TrayWnd"):
                    out.append((h, buf.value))
            return True
        _u.EnumWindows(_PROC(each), 0)
        return out

    def raise_window(h: int):
        if _u.IsIconic(h):
            _u.ShowWindow(h, 9)
        _u.SetForegroundWindow(h)

    def window_rect(h: int) -> tuple | None:
        """그림자를 뺀 진짜 테두리."""
        r = w.RECT()
        if _dwm.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) and not _u.GetWindowRect(h, ctypes.byref(r)):
            return None
        return _box(r)

    def window_now(h: int):
        """창의 지금 자리. 작게 줄였으면 "min", 닫혔으면 None."""
        if not _u.IsWindow(h) or not _u.IsWindowVisible(h):
            return None
        return "min" if _u.IsIconic(h) else window_rect(h)

    def _pid(h: int) -> int:
        n = w.DWORD()
        _u.GetWindowThreadProcessId(h, ctypes.byref(n))
        return n.value

    def covering(h: int, rect: tuple) -> str:
        """h 창을 가리는 다른 프로그램 창의 제목. 없으면 빈 글자."""
        mine = {_pid(h), os.getpid()}
        for o, name in windows(set()):
            if o == h:
                break
            r = window_rect(o)
            if r and not _u.IsIconic(o) and _pid(o) not in mine and min(clip(r, rect)[2:]) > 8:
                return name
        return ""

    def hwnd(win: tk.Misc) -> int:
        win.update_idletasks()
        return _u.GetAncestor(win.winfo_id(), 2)

    def hide_from_video(win: tk.Misc) -> bool:
        """화면에는 보이지만 녹화에는 안 찍히게 한다 (윈도우 10 2004 이상)."""
        if sys.getwindowsversion().build < 19041:
            return False
        return bool(_u.SetWindowDisplayAffinity(hwnd(win), 0x11))

    def no_touch(win: tk.Misc):
        """마우스가 그대로 통과하고, 눌러도 앞으로 나오지 않는 창."""
        h = hwnd(win)
        _u.SetWindowLongW(h, -20, _u.GetWindowLongW(h, -20) | 0x20 | 0x80000 | 0x80 | 0x08000000)

    def mouse_down() -> bool:
        return bool(_u.GetAsyncKeyState(1) & 0x8000 or _u.GetAsyncKeyState(2) & 0x8000)

else:
    def monitors() -> list[Monitor]:
        root = tk._default_root
        return [Monitor("모니터 1 (주)", (0, 0, root.winfo_screenwidth(), root.winfo_screenheight()), True)]

    def windows(skip):
        return []

    def raise_window(h):
        pass

    def sound_ids() -> tuple:
        return "", ""

    def keep_awake(on):
        pass

    def window_rect(h):
        return None

    def window_now(h):
        return None

    def covering(h, rect):
        return ""

    def hwnd(win):
        return win.winfo_id()

    def hide_from_video(win) -> bool:
        return False

    def no_touch(win):
        pass

    def mouse_down() -> bool:
        return False


def whole(mons: list[Monitor]) -> tuple:
    x0, y0 = min(m.rect[0] for m in mons), min(m.rect[1] for m in mons)
    x1, y1 = max(m.rect[0] + m.rect[2] for m in mons), max(m.rect[1] + m.rect[3] for m in mons)
    return x0, y0, x1 - x0, y1 - y0


def clip(rect: tuple, area: tuple) -> tuple:
    """rect에서 area 밖으로 나간 곳을 잘라 낸다."""
    x0, y0 = max(rect[0], area[0]), max(rect[1], area[1])
    x1, y1 = min(rect[0] + rect[2], area[0] + area[2]), min(rect[1] + rect[3], area[1] + area[3])
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


def output_for(rect: tuple, mons: list[Monitor]) -> tuple | None:
    """rect가 모니터 하나에 쏙 들어가고 그 모니터가 빠른 방식을 쓸 수 있으면 그 번호."""
    return next((m.output for m in mons if m.output and clip(rect, m.rect) == tuple(rect)), None)


# ------------------------------------------------------------------ 단축키
MODS = {"Ctrl+Alt": 3, "Ctrl+Shift": 6, "Ctrl+Shift+Alt": 7}
KEYS = {"rec": ("R", "녹화 시작·끝내기"), "pause": ("P", "일시정지·이어서"), "draw": ("D", "그리기 켜기·끄기"), "shot": ("C", "화면 캡처")}


class Hotkeys:
    """다른 프로그램을 쓰는 중에도 듣는다. fire(이름)은 다른 실에서 불린다."""

    def __init__(self, fire, mods: str = "Ctrl+Alt"):
        self.fire, self.failed, self.tid = fire, [], 0
        self.mods = mods if mods in MODS else "Ctrl+Alt"
        self.ready = threading.Event()
        if WIN:
            threading.Thread(target=self._loop, daemon=True).start()
            self.ready.wait(2)

    def _loop(self):
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        names = list(KEYS)
        for i, n in enumerate(names):
            if not _u.RegisterHotKey(None, i + 1, MODS[self.mods] | 0x4000, ord(KEYS[n][0])):
                self.failed.append(f"{self.mods}+{KEYS[n][0]}")
        self.ready.set()
        msg = w.MSG()
        while _u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and 0 < msg.wParam <= len(names):
                self.fire(names[msg.wParam - 1])
        for i in range(len(names)):
            _u.UnregisterHotKey(None, i + 1)

    def close(self):
        if self.tid:
            _u.PostThreadMessageW(self.tid, 0x0012, 0, 0)
            self.tid = 0


def video_folder():
    """윈도우의 '동영상' 폴더."""
    from pathlib import Path
    if WIN:
        try:
            import shellicon
            p = shellicon._known_path("18989B1D-99B5-455B-841C-AB7C74E4DDFC")
            if p:
                return Path(p)
        except Exception:  # noqa: BLE001
            pass
    return Path(os.path.expanduser("~")) / "Videos"
