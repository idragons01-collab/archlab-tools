"""B급 프로그램 공통 틀: 파랑 제목 줄과 맨 아래 연한 파랑 정보 줄.

B급PDF·B급stamp·B급뷰가 똑같은 파일을 쓴다. 색을 바꿀 때는 세 곳을 함께 바꾼다.
(2026-12-20: 밝은 제목 줄 색과 픽셀 그라데이션은 B급뷰에서 먼저 시험하는 중)

제목 줄 색
  윈도우 11: 윈도우가 제공하는 제목 줄 색 기능을 쓴다. 한 가지 색만 되므로 픽셀 무늬는 나오지 않는다.
  윈도우 10: 그 기능이 없어 제목 줄 자리를 직접 칠한다. 창 종류(스타일)는 그대로 두므로
             이동·크기 조절·두 번 눌러 최대화·화면 반쪽 붙이기·오른쪽 단추 메뉴는 윈도우가 처리한다.
"""
from __future__ import annotations

import random
import sys
import tkinter as tk

TITLE_BG = "#2F64AD"       # 제목 줄
TITLE_BG_OFF = "#6E8DB8"   # 다른 창을 쓰는 동안의 제목 줄
TITLE_FG = "#FFFFFF"
# 오른쪽으로 갈수록 픽셀이 흩어지며 바뀌는 색 (윈도우 10)
TITLE_STEPS = ("#4F8BDA", "#8DB7EC", "#C7D9F0", "#E5E7EB")
TITLE_STEPS_OFF = ("#8CA9D0", "#B2C7E2", "#D5DFED", "#EAEBEE")
FADE_FROM = 0.55           # 창 너비의 이 자리에서 시작해 창 단추 앞에서 끝난다
BTN_FG = "#1C2B44"         # 밝은 끝 색 위의 창 단추
BTN_FG_OFF = "#7D8796"
BTN_HOVER = "#CDD2DA"
BTN_PRESS = "#B9C0CB"
CLOSE_HOVER = "#E81123"
CLOSE_PRESS = "#B50D1B"
STATUS_BG = "#E3EBF5"      # 맨 아래 정보 줄
STATUS_FG = "#2B4364"
STATUS_LINE = "#C9D6E6"


def make_status(win: tk.Misc) -> tuple[tk.Frame, tk.Label]:
    """연한 파랑 정보 줄을 창 맨 아래에 붙인다. (줄 전체, 글씨 라벨)을 돌려준다."""
    box = tk.Frame(win, bg=STATUS_BG)
    box.pack(fill="x", side="bottom")
    tk.Frame(box, bg=STATUS_LINE, height=1).pack(fill="x")
    label = tk.Label(box, bg=STATUS_BG, fg=STATUS_FG, font=("Malgun Gothic", 9), anchor="w", padx=14, pady=4)
    label.pack(side="left", fill="x", expand=True)
    return box, label


def color_title(win: tk.Tk) -> None:
    """창 제목 줄을 파랑으로. 안 되는 환경이면 윈도우 기본 제목 줄을 그대로 쓴다."""
    if sys.platform != "win32":
        return
    try:
        if sys.getwindowsversion().build >= 22000:
            win.after(10, lambda: _dwm_color(win))
        else:
            win._blue_title = _PaintedTitle(win)
    except Exception:  # noqa: BLE001 - 색은 꾸밈일 뿐이라 프로그램을 막지 않는다
        pass


def _rgb(color: str) -> int:
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return r | g << 8 | b << 16


def fade_cells(cols: int, rows: int, span: int, steps: int) -> list[list[int]]:
    """픽셀 무늬. 칸마다 몇 번째 색인지(0=바탕 파랑). span칸에 걸쳐 바뀌고 그 뒤는 마지막 색이다."""
    order = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
    rnd = random.Random(7)  # 늘 같은 무늬가 나오게
    out = [[0] * cols for _ in range(rows)]
    for x in range(cols):
        t = min(1.0, x / max(1, span)) * steps
        for y in range(rows):
            mix = (order[y % 4][x % 4] + 0.5) / 16 * 0.6 + rnd.random() * 0.4  # 규칙 무늬 + 흩어진 느낌
            out[y][x] = min(steps, int(t) + (t - int(t) > mix))
    return out


def _dwm_color(win: tk.Tk) -> None:
    try:
        import ctypes
        from ctypes import wintypes
        user32, dwmapi = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
        user32.GetParent.argtypes, user32.GetParent.restype = [wintypes.HWND], wintypes.HWND
        hwnd = wintypes.HWND(user32.GetParent(win.winfo_id()))
        for attr, color in ((35, TITLE_BG), (36, TITLE_FG)):  # 제목 줄 배경, 제목 글씨
            val = wintypes.DWORD(_rgb(color))
            dwmapi.DwmSetWindowAttribute(hwnd, wintypes.DWORD(attr), ctypes.byref(val), ctypes.sizeof(val))
    except Exception:  # noqa: BLE001
        pass


if sys.platform == "win32":
    import atexit
    import ctypes
    from ctypes import wintypes as w

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class _PAINTSTRUCT(ctypes.Structure):
        _fields_ = [("hdc", w.HDC), ("fErase", w.BOOL), ("rcPaint", w.RECT), ("fRestore", w.BOOL),
                    ("fIncUpdate", w.BOOL), ("rgbReserved", ctypes.c_byte * 32)]

    class _TRACKMOUSEEVENT(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("dwFlags", w.DWORD), ("hwndTrack", w.HWND), ("dwHoverTime", w.DWORD)]

    class _LOGFONT(ctypes.Structure):
        _fields_ = [(n, w.LONG) for n in ("lfHeight", "lfWidth", "lfEscapement", "lfOrientation", "lfWeight")] + [
            (n, ctypes.c_ubyte) for n in ("lfItalic", "lfUnderline", "lfStrikeOut", "lfCharSet", "lfOutPrecision",
                                          "lfClipPrecision", "lfQuality", "lfPitchAndFamily")] + [
            ("lfFaceName", w.WCHAR * 32)]

    class _NONCLIENTMETRICS(ctypes.Structure):
        _fields_ = [("cbSize", w.UINT), ("a", ctypes.c_int * 5), ("lfCaptionFont", _LOGFONT),
                    ("b", ctypes.c_int * 2), ("lfSmCaptionFont", _LOGFONT), ("c", ctypes.c_int * 2),
                    ("lfMenuFont", _LOGFONT), ("lfStatusFont", _LOGFONT), ("lfMessageFont", _LOGFONT),
                    ("iPaddedBorderWidth", ctypes.c_int)]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD),
                    ("biBitCount", w.WORD), ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                    ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                    ("biClrImportant", w.DWORD), ("colors", w.DWORD * 1)]

    # 다른 모듈이 쓰는 windll 과 섞이지 않게 따로 연다
    _u, _g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")

    def _api(lib, name, res, *args):
        f = getattr(lib, name)
        f.restype, f.argtypes = res, args
        return f

    _int, _ptr = ctypes.c_int, ctypes.c_void_p
    GetParent = _api(_u, "GetParent", w.HWND, w.HWND)
    SetWindowLongPtr = _api(_u, "SetWindowLongPtrW", LRESULT, w.HWND, _int, _ptr)
    GetWindowLong = _api(_u, "GetWindowLongW", w.LONG, w.HWND, _int)
    GetClassLongPtr = _api(_u, "GetClassLongPtrW", ctypes.c_size_t, w.HWND, _int)
    CallWindowProc = _api(_u, "CallWindowProcW", LRESULT, _ptr, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    SendMessage = _api(_u, "SendMessageW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    PostMessage = _api(_u, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    RegisterWindowMessage = _api(_u, "RegisterWindowMessageW", w.UINT, w.LPCWSTR)
    SetWindowPos = _api(_u, "SetWindowPos", w.BOOL, w.HWND, w.HWND, _int, _int, _int, _int, w.UINT)
    IsWindow = _api(_u, "IsWindow", w.BOOL, w.HWND)
    IsZoomed = _api(_u, "IsZoomed", w.BOOL, w.HWND)
    IsIconic = _api(_u, "IsIconic", w.BOOL, w.HWND)
    GetSystemMetrics = _api(_u, "GetSystemMetrics", _int, _int)
    SystemParametersInfo = _api(_u, "SystemParametersInfoW", w.BOOL, w.UINT, w.UINT, _ptr, w.UINT)
    ScreenToClient = _api(_u, "ScreenToClient", w.BOOL, w.HWND, _ptr)
    GetClientRect = _api(_u, "GetClientRect", w.BOOL, w.HWND, _ptr)
    InvalidateRect = _api(_u, "InvalidateRect", w.BOOL, w.HWND, _ptr, w.BOOL)
    TrackMouseEvent = _api(_u, "TrackMouseEvent", w.BOOL, _ptr)
    GetWindowText = _api(_u, "GetWindowTextW", _int, w.HWND, w.LPWSTR, _int)
    BeginPaint = _api(_u, "BeginPaint", w.HDC, w.HWND, _ptr)
    EndPaint = _api(_u, "EndPaint", w.BOOL, w.HWND, _ptr)
    FillRect = _api(_u, "FillRect", _int, w.HDC, _ptr, w.HBRUSH)
    DrawText = _api(_u, "DrawTextW", _int, w.HDC, w.LPCWSTR, _int, _ptr, w.UINT)
    DrawIconEx = _api(_u, "DrawIconEx", w.BOOL, w.HDC, _int, _int, w.HICON, _int, _int, w.UINT, w.HBRUSH, w.UINT)
    CreateSolidBrush = _api(_g, "CreateSolidBrush", w.HBRUSH, w.DWORD)
    CreateFontIndirect = _api(_g, "CreateFontIndirectW", w.HFONT, _ptr)
    SelectObject = _api(_g, "SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ)
    DeleteObject = _api(_g, "DeleteObject", w.BOOL, w.HGDIOBJ)
    SetBkMode = _api(_g, "SetBkMode", _int, w.HDC, _int)
    SetTextColor = _api(_g, "SetTextColor", w.DWORD, w.HDC, w.DWORD)
    GetDeviceCaps = _api(_g, "GetDeviceCaps", _int, w.HDC, _int)
    CreateCompatibleDC = _api(_g, "CreateCompatibleDC", w.HDC, w.HDC)
    CreateCompatibleBitmap = _api(_g, "CreateCompatibleBitmap", w.HBITMAP, w.HDC, _int, _int)
    BitBlt = _api(_g, "BitBlt", w.BOOL, w.HDC, _int, _int, _int, _int, w.HDC, _int, _int, w.DWORD)
    SetStretchBltMode = _api(_g, "SetStretchBltMode", _int, w.HDC, _int)
    StretchDIBits = _api(_g, "StretchDIBits", _int, w.HDC, _int, _int, _int, _int, _int, _int, _int, _int,
                         ctypes.c_char_p, _ptr, w.UINT, w.DWORD)
    DeleteDC = _api(_g, "DeleteDC", w.BOOL, w.HDC)

    GWL_STYLE, GWLP_WNDPROC = -16, -4
    WS_CAPTION, WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00C00000, 0x00040000, 0x00020000, 0x00010000
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 1, 2, 4, 16, 32
    HT_CAPTION, HT_SYSMENU, HT_MIN, HT_MAX, HT_TOP, HT_TOPLEFT, HT_TOPRIGHT, HT_CLOSE = 2, 3, 8, 9, 12, 13, 14, 20
    BUTTONS = (HT_MIN, HT_MAX, HT_CLOSE)

    class _PaintedTitle:
        """윈도우 10용: 제목 줄 자리를 안쪽 영역으로 바꾸고 직접 칠한다.

        맨 위에 제목 줄 높이의 빈 틀(bar)을 두어 자리를 잡고, 그 위에 이름·아이콘·단추를 그린다.
        마우스는 바깥 창으로 넘겨 윈도우가 진짜 제목 줄처럼 다루게 한다.
        창 처리 함수 안에서는 Tk를 부르지 않는다(다시 들어오면 멈출 수 있다).
        """

        def __init__(self, win: tk.Tk):
            self.win = win
            self.frame = 0       # 바깥 창 (제목 줄이 있는 창)
            self.strip = 0       # 제목 줄 높이(px)
            self.scale = 1.0
            self.hover = self.press = 0
            self.active = True
            self.hooks: dict[int, tuple] = {}
            self.fade = (None, None)  # 마지막으로 만든 픽셀 무늬 (조건, 그림)
            self.shown = 0       # 지금 잡아 둔 제목 줄 자리(px)
            self.normal = ""     # 보통 크기일 때의 크기와 자리 (Tk geometry)
            self.fix = ""        # 보통 크기로 돌아오면 맞출 값
            self.waiting = False
            self.min_h = 0       # 프로그램이 정한 최소 높이 (제목 줄 빼고)
            self.ready = False
            self.bar = tk.Frame(win, bg="", height=1)  # bg="": Tk가 칠하지 않는다
            self.bar_id = self.bar.winfo_id()
            self._hook(self.bar_id, self._on_bar)
            self.msg_init = RegisterWindowMessage("BAppsBlueTitleInit")
            tag = f"BlueTitle{id(self)}"
            win.bindtags((tag,) + win.bindtags())
            for ev in ("<Map>", "<Configure>"):  # 전체 화면 전환 등으로 바깥 창이 새로 만들어져도 다시 붙는다
                win.bind_class(tag, ev, self._on_tk)
            atexit.register(self._detach)

        # ---- 붙이기·떼기 ----
        def _on_tk(self, _e=None):
            child = self.win.winfo_id()
            frame = GetParent(child) or 0
            if frame and frame != self.frame and self.win.winfo_ismapped():
                if self.normal:
                    self._attach(child, frame)
                elif not self.waiting:  # 처음에는 Tk가 창 크기를 정한 다음에 붙인다
                    self.waiting = True
                    self.win.after_idle(self._first)
            elif self.ready:
                self._sync()

        def _first(self):
            child = self.win.winfo_id()
            self._attach(child, GetParent(child))

        def _attach(self, child, frame):
            first, want = not self.normal, self.win.winfo_height()
            self.ready = False
            if child not in self.hooks:
                self._hook(child, self._on_child)
            self.frame, self.strip = frame, 0
            self._hook(frame, self._on_frame)
            PostMessage(frame, self.msg_init, 0, 0)  # 자리 다시 잡기는 창 처리 함수 안에서
            self.win.after(1, self._settle, frame, first, want, 100)

        def _settle(self, frame, first, want, tries):
            """제목 줄 높이가 정해지면 내용이 줄어들지 않게 창 크기를 맞춘다."""
            if frame != self.frame:
                return
            captioned = GetWindowLong(frame, GWL_STYLE) & WS_CAPTION == WS_CAPTION
            if captioned and not self.strip and tries:
                self.win.after(5, self._settle, frame, first, want, tries - 1)
                return
            if captioned and self.strip:
                if first:
                    self.min_h = self.win.minsize()[1]
                    self.normal = f"{self.win.winfo_width()}x{want + self.strip}"
                self.fix = self.normal
            self.ready = True
            self._sync()

        def _sync(self):
            """제목 줄 자리를 지금 높이에 맞춘다 (전체 화면이면 없앤다)."""
            if self.strip != self.shown:
                self.shown = self.strip
                if self.strip:
                    self.bar.configure(height=self.strip)
                    others = [c for c in self.win.pack_slaves() if c is not self.bar]
                    self.bar.pack(fill="x", side="top", **({"before": others[0]} if others else {}))
                else:
                    self.bar.pack_forget()
            if self.strip and self.win.state() == "normal":
                now, self.fix = self.fix, ""
                if now and not self.win.geometry().startswith(now):
                    self.win.geometry(now)
                else:
                    self.normal = self.win.geometry()

        def _hook(self, hwnd, handler):
            def proc(h, msg, wp, lp):
                try:
                    r = handler(h, msg, wp, lp)
                    if r is not None:
                        return r
                except Exception:  # noqa: BLE001
                    pass
                return self._old(h, msg, wp, lp)
            cb = WNDPROC(proc)
            old = SetWindowLongPtr(hwnd, GWLP_WNDPROC, ctypes.cast(cb, _ptr))
            self.hooks[hwnd] = (old, cb)

        def _old(self, h, msg, wp, lp):
            return CallWindowProc(self.hooks[h][0], h, msg, wp, lp)

        def _detach(self):
            for hwnd, (old, _cb) in self.hooks.items():
                if IsWindow(hwnd):
                    SetWindowLongPtr(hwnd, GWLP_WNDPROC, old)

        # ---- 창 처리 ----
        def _on_child(self, h, msg, wp, lp):
            if msg == 0x0084 and self.strip:  # WM_NCHITTEST: 제목 줄 자리는 바깥 창이 받게 넘긴다
                pt = w.POINT(ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short(lp >> 16 & 0xFFFF).value)
                ScreenToClient(h, ctypes.byref(pt))
                if pt.y < self.strip:
                    return -1
            return None

        def _on_bar(self, h, msg, wp, lp):
            if msg == 0x0084:
                return -1
            if msg == 0x000F:  # WM_PAINT
                self._paint(h)
                return 0
            if msg == 0x0014:  # WM_ERASEBKGND (칠하기는 WM_PAINT에서 한 번에)
                return 1
            return None

        def _on_frame(self, h, msg, wp, lp):
            if h != self.frame:
                return None
            if msg == 0x0083 and wp:  # WM_NCCALCSIZE: 제목 줄만 안쪽 영역으로
                return self._calc(h, msg, wp, lp)
            if msg == self.msg_init:
                SetWindowPos(h, None, 0, 0, 0, 0,
                             SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
                self._redraw()
                return 0
            if msg == 0x0024 and self.min_h:  # WM_GETMINMAXINFO: 최소 높이에 제목 줄을 더한다
                r = self._old(h, msg, wp, lp)
                border = GetSystemMetrics(33) + GetSystemMetrics(92)
                w.POINT.from_address(lp + 24).y = self.min_h + GetSystemMetrics(4) + border * 2
                return r
            if msg == 0x0082:  # WM_NCDESTROY
                self.frame = self.strip = 0
                return None
            if not self.strip:
                return None
            if msg == 0x0084:  # WM_NCHITTEST
                return self._hit(h, lp)
            if msg == 0x0086:  # WM_NCACTIVATE (-1: 기본 제목 줄을 덧그리지 않게)
                self.active = bool(wp)
                r = self._old(h, msg, wp, -1)
                self._redraw()
                return r
            if msg in (0x000C, 0x0080, 0x0047):  # WM_SETTEXT, WM_SETICON, WM_WINDOWPOSCHANGED
                r = self._old(h, msg, wp, lp)
                self._redraw()
                return r
            if msg == 0x00A0:  # WM_NCMOUSEMOVE
                self._set_hover(h, wp if wp in BUTTONS else 0)
                return 0 if wp in BUTTONS else None
            if msg == 0x02A2:  # WM_NCMOUSELEAVE
                self._set_hover(h, 0)
                return None
            if msg in (0x00A1, 0x00A3) and wp in BUTTONS:  # WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK
                self.press = wp
                self._redraw()
                return 0
            if msg == 0x00A2 and wp in BUTTONS:  # WM_NCLBUTTONUP
                hit, self.press = self.press == wp, 0
                self._redraw()
                if hit:
                    cmd = {HT_MIN: 0xF020, HT_MAX: 0xF120 if IsZoomed(h) else 0xF030, HT_CLOSE: 0xF060}[wp]
                    PostMessage(h, 0x0112, cmd, 0)  # WM_SYSCOMMAND: 최소화·최대화·닫기는 윈도우가 처리
                return 0
            return None

        def _calc(self, h, msg, wp, lp):
            if IsIconic(h):
                return None
            if GetWindowLong(h, GWL_STYLE) & WS_CAPTION != WS_CAPTION:  # 전체 화면
                self.strip = 0
                return None
            rc = w.RECT.from_address(lp)
            top = rc.top
            r = self._old(h, msg, wp, lp)
            normal_top = rc.top
            if IsZoomed(h):  # 최대화하면 테두리만큼 화면 밖으로 나가므로 그만큼 뺀다
                top += GetSystemMetrics(33) + GetSystemMetrics(92)
            self.strip = max(0, normal_top - top)
            rc.top = top
            return r

        def _layout(self, h):
            rc = w.RECT()
            GetClientRect(h, ctypes.byref(rc))
            style = GetWindowLong(h, GWL_STYLE)
            bw, x, boxes = round(46 * self.scale), rc.right, {}
            for code, need in ((HT_CLOSE, 0), (HT_MAX, WS_MAXIMIZEBOX), (HT_MIN, WS_MINIMIZEBOX)):
                if not need or style & need:
                    boxes[code] = (x - bw, x)
                    x -= bw
            return rc.right, boxes

        def _hit(self, h, lp):
            pt = w.POINT(ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short(lp >> 16 & 0xFFFF).value)
            ScreenToClient(h, ctypes.byref(pt))
            width, boxes = self._layout(h)
            if not (0 <= pt.y < self.strip and 0 <= pt.x < width):
                return None
            if pt.y < 4 * self.scale and not IsZoomed(h) and GetWindowLong(h, GWL_STYLE) & WS_THICKFRAME:
                edge = 8 * self.scale
                return HT_TOPLEFT if pt.x < edge else HT_TOPRIGHT if pt.x >= width - edge else HT_TOP
            for code, (x0, x1) in boxes.items():
                if x0 <= pt.x < x1:
                    return code
            return HT_SYSMENU if pt.x < 28 * self.scale else HT_CAPTION

        def _set_hover(self, h, code):
            if code:
                ev = _TRACKMOUSEEVENT(ctypes.sizeof(_TRACKMOUSEEVENT), 0x12, h, 0)  # TME_LEAVE | TME_NONCLIENT
                TrackMouseEvent(ctypes.byref(ev))
            if code != self.press:
                self.press = 0
            if code != self.hover:
                self.hover = code
                self._redraw()

        # ---- 칠하기 ----
        def _redraw(self):
            if self.strip:
                InvalidateRect(self.bar_id, None, False)

        def _paint(self, h):
            ps = _PAINTSTRUCT()
            hdc = BeginPaint(h, ctypes.byref(ps))
            try:
                self.scale = GetDeviceCaps(hdc, 88) / 96
                width, boxes = self._layout(self.frame)
                if width > 0 and self.strip:
                    mem = CreateCompatibleDC(hdc)
                    bmp = CreateCompatibleBitmap(hdc, width, self.strip)
                    prev = SelectObject(mem, bmp)
                    try:
                        self._draw(self.frame, mem, width, boxes)
                        BitBlt(hdc, 0, 0, width, self.strip, mem, 0, 0, 0x00CC0020)
                    finally:
                        SelectObject(mem, prev)
                        DeleteObject(bmp)
                        DeleteDC(mem)
            finally:
                EndPaint(h, ctypes.byref(ps))

        def _fill(self, dc, x0, x1, color):
            brush, rc = CreateSolidBrush(_rgb(color)), w.RECT(x0, 0, x1, self.strip)
            FillRect(dc, ctypes.byref(rc), brush)
            DeleteObject(brush)

        def _fade(self, dc, width, end):
            """오른쪽 절반에 픽셀 그라데이션을 칠하고 시작한 자리를 돌려준다."""
            cell = max(2, round(5 * self.scale))
            x0 = round(width * FADE_FROM) // cell * cell
            cols, rows = (width - x0 + cell - 1) // cell, max(1, round(self.strip / cell))
            span = (end - x0) // cell
            if cols < 1 or span < 8:  # 창이 아주 좁으면 바탕색만
                return width
            key = (cols, rows, span, self.active)
            if self.fade[0] != key:
                pal = (TITLE_BG, *TITLE_STEPS) if self.active else (TITLE_BG_OFF, *TITLE_STEPS_OFF)
                px = [bytes((int(c[5:7], 16), int(c[3:5], 16), int(c[1:3], 16), 0)) for c in pal]
                cells = fade_cells(cols, rows, span, len(pal) - 1)
                self.fade = key, b"".join(px[i] for row in cells for i in row)
            head = _BITMAPINFO(40, cols, -rows, 1, 32)
            SetStretchBltMode(dc, 3)  # 번지지 않게 네모를 그대로 키운다
            StretchDIBits(dc, x0, 0, cols * cell, self.strip, 0, 0, cols, rows, self.fade[1], ctypes.byref(head), 0,
                          0x00CC0020)
            return x0

        def _text(self, dc, font, text, x0, x1, flags):
            handle = CreateFontIndirect(ctypes.byref(font))
            prev, rc = SelectObject(dc, handle), w.RECT(x0, 0, x1, self.strip)
            DrawText(dc, text, -1, ctypes.byref(rc), flags | 0x4 | 0x20 | 0x800)  # 세로 가운데, 한 줄, & 그대로
            SelectObject(dc, prev)
            DeleteObject(handle)

        def _draw(self, h, dc, width, boxes):
            s = self.scale
            self._fill(dc, 0, width, TITLE_BG if self.active else TITLE_BG_OFF)
            left = min(b[0] for b in boxes.values())
            fade = self._fade(dc, width, left - round(7 * s))
            SetBkMode(dc, 1)
            SetTextColor(dc, _rgb(TITLE_FG))
            size = GetSystemMetrics(49)  # 작은 아이콘 크기
            x = round(8 * s)
            icon = SendMessage(h, 0x007F, 0, 0) or SendMessage(h, 0x007F, 1, 0) or GetClassLongPtr(h, -34)
            if icon:
                DrawIconEx(dc, x, (self.strip - size) // 2, icon, size, size, 0, None, 3)
                x += size + round(5 * s)
            ncm = _NONCLIENTMETRICS(cbSize=ctypes.sizeof(_NONCLIENTMETRICS))
            SystemParametersInfo(0x29, ncm.cbSize, ctypes.byref(ncm), 0)
            buf = ctypes.create_unicode_buffer(512)
            GetWindowText(h, buf, 512)
            self._text(dc, ncm.lfCaptionFont, buf.value, x, min(fade, left - round(8 * s)), 0x8000)
            ink = TITLE_FG if fade >= width else BTN_FG if self.active else BTN_FG_OFF
            glyph = _LOGFONT(lfHeight=-round(10 * s), lfWeight=400, lfCharSet=1, lfFaceName="Segoe MDL2 Assets")
            marks = {HT_MIN: "\uE921", HT_MAX: "\uE923" if IsZoomed(h) else "\uE922", HT_CLOSE: "\uE8BB"}
            for code, (x0, x1) in boxes.items():
                if code == self.press:
                    self._fill(dc, x0, x1, CLOSE_PRESS if code == HT_CLOSE else BTN_PRESS)
                elif code == self.hover:
                    self._fill(dc, x0, x1, CLOSE_HOVER if code == HT_CLOSE else BTN_HOVER)
                red = code == HT_CLOSE and code in (self.press, self.hover)
                SetTextColor(dc, _rgb(TITLE_FG if red else BTN_FG if code in (self.press, self.hover) else ink))
                self._text(dc, glyph, marks[code], x0, x1, 0x1)
