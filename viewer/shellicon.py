"""윈도우 탐색기가 쓰는 작은 아이콘과 이름을 가져온다. 못 가져오면 비슷하게 그린 그림을 쓴다."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw

# 화면에 보이는 이름, 윈도우에 등록된 폴더 번호, 못 읽을 때 쓸 이름
KNOWN = (("바탕 화면", "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "Desktop"),
         ("다운로드", "374DE290-123F-4565-9164-39C4925E467B", "Downloads"),
         ("문서", "FDD39AD0-238F-46AF-ADB4-6C85480369C7", "Documents"),
         ("사진", "33E28130-4E1E-4676-835A-98395C3BC3BB", "Pictures"))


def known_folders() -> list[tuple[str, Path]]:
    """바탕 화면·다운로드·문서·사진. 다른 곳으로 옮겨 둔 폴더(OneDrive 등)도 실제 자리를 찾는다."""
    out = []
    for label, guid, name in KNOWN:
        p = None
        if sys.platform == "win32":
            try:
                p = _known_path(guid)
            except Exception:  # noqa: BLE001
                p = None
        p = p or Path.home() / name
        if p.is_dir():
            out.append((label, p))
    return out


def folder_icon(size: int) -> Image.Image:
    """보통 폴더 아이콘 (디스크를 읽지 않는다)."""
    return _shell("folder", size, by_type=True) or _draw_folder(size)


def path_icon(path: Path, size: int) -> Image.Image:
    """그 폴더·드라이브의 실제 아이콘."""
    return _shell(str(path), size) or folder_icon(size)


def pc_icon(size: int) -> Image.Image:
    if sys.platform == "win32":
        try:
            im = _stock(94, size)  # SIID_DESKTOPPC
            if im:
                return im
        except Exception:  # noqa: BLE001
            pass
    return folder_icon(size)


def drive_label(letter: str) -> str:
    """탐색기에 보이는 드라이브 이름. 예: 로컬 디스크 (C:)"""
    if sys.platform == "win32":
        try:
            info = _info(f"{letter}:\\", 0, 0x200)  # SHGFI_DISPLAYNAME
            if info and info.szDisplayName:
                return info.szDisplayName
        except Exception:  # noqa: BLE001
            pass
    return f"드라이브 ({letter}:)"


def star_icon(size: int, color: str = "#f5b301") -> Image.Image:
    from math import cos, pi, sin
    n = size * 8
    im = Image.new("RGBA", (n, n))
    pts = []
    for i in range(10):
        r = n * (0.47 if i % 2 == 0 else 0.2)
        a = -pi / 2 + i * pi / 5
        pts.append((n / 2 + r * cos(a), n * 0.53 + r * sin(a)))
    ImageDraw.Draw(im).polygon(pts, fill=color)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def clock_icon(size: int, color: str = "#3b78c4") -> Image.Image:
    """최근에 연 폴더 표시: 시계."""
    n = size * 8
    im = Image.new("RGBA", (n, n))
    d = ImageDraw.Draw(im)
    d.ellipse((n * .08, n * .08, n * .92, n * .92), fill="white", outline=color, width=int(n * .1))
    d.line([(n * .5, n * .26), (n * .5, n * .53), (n * .68, n * .64)], fill=color, width=int(n * .09), joint="curve")
    return im.resize((size, size), Image.Resampling.LANCZOS)


def chevron(size: int, opened: bool | None) -> Image.Image:
    """탐색기처럼 › (접힘), ⌄ (펼침). None이면 빈 그림."""
    n = size * 8
    im = Image.new("RGBA", (n, n))
    if opened is not None:
        a, b, c = n * 0.28, n * 0.5, n * 0.14
        pts = [(b - a, b - c), (b, b + c), (b + a, b - c)] if opened else [(b - c, b - a), (b + c, b), (b - c, b + a)]
        ImageDraw.Draw(im).line(pts, fill="#404040" if opened else "#808080", width=int(n * 0.1), joint="curve")
    return im.resize((size, size), Image.Resampling.LANCZOS)


def _draw_folder(size: int) -> Image.Image:
    n = size * 8
    im = Image.new("RGBA", (n, n))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((n * .06, n * .16, n * .48, n * .5), n * .05, fill="#e0a526")
    d.rounded_rectangle((n * .06, n * .25, n * .94, n * .86), n * .05, fill="#ffd765")
    return im.resize((size, size), Image.Resampling.LANCZOS)


def _shell(path: str, size: int, by_type: bool = False) -> Image.Image | None:
    if sys.platform != "win32":
        return None
    try:
        info = _info(path, 0x10, 0x101 | (0x10 if by_type else 0))  # SHGFI_ICON | SMALLICON (| USEFILEATTRIBUTES)
        return _to_image(info.hIcon, size) if info else None
    except Exception:  # noqa: BLE001
        return None


if sys.platform == "win32":
    import ctypes
    import uuid
    from ctypes import wintypes as w

    class _SHFILEINFO(ctypes.Structure):
        _fields_ = [("hIcon", w.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", w.DWORD),
                    ("szDisplayName", w.WCHAR * 260), ("szTypeName", w.WCHAR * 80)]

    class _SHSTOCKICONINFO(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("hIcon", w.HICON), ("iSysImageIndex", ctypes.c_int),
                    ("iIcon", ctypes.c_int), ("szPath", w.WCHAR * 260)]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD),
                    ("biBitCount", w.WORD), ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                    ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                    ("biClrImportant", w.DWORD)]

    # 다른 모듈이 쓰는 windll 과 섞이지 않게 따로 연다
    _sh, _us, _gd, _ole = (ctypes.WinDLL(n) for n in ("shell32", "user32", "gdi32", "ole32"))

    def _api(lib, name, res, *args):
        f = getattr(lib, name)
        f.restype, f.argtypes = res, args
        return f

    _int, _ptr = ctypes.c_int, ctypes.c_void_p
    _SHGetFileInfo = _api(_sh, "SHGetFileInfoW", ctypes.c_size_t, w.LPCWSTR, w.DWORD, _ptr, w.UINT, w.UINT)
    _SHGetStockIconInfo = _api(_sh, "SHGetStockIconInfo", w.LONG, _int, w.UINT, _ptr)
    _SHGetKnownFolderPath = _api(_sh, "SHGetKnownFolderPath", w.LONG, _ptr, w.DWORD, w.HANDLE, _ptr)
    _CoTaskMemFree = _api(_ole, "CoTaskMemFree", None, _ptr)
    _DestroyIcon = _api(_us, "DestroyIcon", w.BOOL, w.HICON)
    _DrawIconEx = _api(_us, "DrawIconEx", w.BOOL, w.HDC, _int, _int, w.HICON, _int, _int, w.UINT, w.HBRUSH, w.UINT)
    _CreateCompatibleDC = _api(_gd, "CreateCompatibleDC", w.HDC, w.HDC)
    _CreateDIBSection = _api(_gd, "CreateDIBSection", w.HBITMAP, w.HDC, _ptr, w.UINT, _ptr, w.HANDLE, w.DWORD)
    _SelectObject = _api(_gd, "SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ)
    _DeleteObject = _api(_gd, "DeleteObject", w.BOOL, w.HGDIOBJ)
    _DeleteDC = _api(_gd, "DeleteDC", w.BOOL, w.HDC)
    _ole.CoInitialize(None)

    def _info(path: str, attr: int, flags: int):
        info = _SHFILEINFO()
        return info if _SHGetFileInfo(path, attr, ctypes.byref(info), ctypes.sizeof(info), flags) else None

    def _stock(sid: int, size: int):
        info = _SHSTOCKICONINFO(cbSize=ctypes.sizeof(_SHSTOCKICONINFO))
        return _to_image(info.hIcon, size) if _SHGetStockIconInfo(sid, 0x101, ctypes.byref(info)) == 0 else None

    def _known_path(guid: str) -> Path | None:
        gid, out = (ctypes.c_ubyte * 16)(*uuid.UUID(guid).bytes_le), ctypes.c_void_p()
        if _SHGetKnownFolderPath(gid, 0, None, ctypes.byref(out)) != 0:
            return None
        try:
            return Path(ctypes.wstring_at(out.value))
        finally:
            _CoTaskMemFree(out)

    def _to_image(hicon, size: int) -> Image.Image | None:
        """아이콘을 투명도까지 살려 그림으로 바꾼다."""
        if not hicon:
            return None
        dc = _CreateCompatibleDC(None)
        head = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), size, -size, 1, 32)
        bits = ctypes.c_void_p()
        bmp = _CreateDIBSection(dc, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
        prev = _SelectObject(dc, bmp)
        try:
            _DrawIconEx(dc, 0, 0, hicon, size, size, 0, None, 3)
            _gd.GdiFlush()
            im = Image.frombytes("RGBA", (size, size), ctypes.string_at(bits, size * size * 4), "raw", "BGRa")
        finally:
            _SelectObject(dc, prev)
            _DeleteObject(bmp)
            _DeleteDC(dc)
            _DestroyIcon(hicon)
        return im if im.getchannel("A").getextrema()[1] else None
