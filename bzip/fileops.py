"""윈도우 탐색기와 함께 쓰는 파일 기능 (화면과 분리): 클립보드, 복사·옮기기, 지우기, 이름 검사, 속성.

복사·옮기기·지우기는 탐색기와 같은 윈도우 기능을 부른다. 진행 창, 같은 이름이 있을 때 묻는 창도 윈도우 것이 나온다.
"""
from __future__ import annotations

import os
import re
import struct
import sys
import time
from pathlib import Path

WIN = sys.platform == "win32"
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul"} | {f"{a}{i}" for a in ("com", "lpt") for i in range(1, 10)}


def key(p) -> str:
    """같은 자리인지 견줄 때 쓰는 글자 (대소문자 무시)."""
    return os.path.normcase(os.path.abspath(str(p)))


def inside(p, folder) -> bool:
    """p가 folder이거나 그 안에 있는지."""
    a, b = key(p), key(folder)
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def moved_path(p, old, new) -> Path | None:
    """old를 new로 옮겼을 때 p가 있을 자리. 상관없으면 None."""
    if not inside(p, old):
        return None
    rest = os.path.abspath(str(p))[len(os.path.abspath(str(old)).rstrip("\\/")):].lstrip("\\/")
    return Path(new) / rest if rest else Path(new)


# ------------------------------------------------------------------ 이름
def name_error(name: str) -> str | None:
    """쓸 수 없는 이름이면 까닭."""
    if not name.strip():
        return "이름을 써 주세요."
    if _BAD.search(name):
        return '이름에는 다음 글자를 쓸 수 없습니다.\n\\  /  :  *  ?  "  <  >  |'
    if name[-1] in ". ":
        return "이름 끝에는 점이나 빈칸을 쓸 수 없습니다."
    if name.split(".")[0].strip().lower() in _RESERVED:
        return "윈도우가 따로 쓰는 이름이라 쓸 수 없습니다."
    if len(name) > 200:
        return "이름이 너무 깁니다."
    return None


def copy_name(folder: Path, name: str, taken=(), is_dir: bool = False) -> str:
    """같은 폴더에 붙여넣을 때의 이름: '사진 - 복사본.jpg', '사진 - 복사본 (2).jpg'."""
    stem, ext = (name, "") if is_dir else os.path.splitext(name)
    used, n = {t.lower() for t in taken}, 1
    while True:
        new = f"{stem} - 복사본{f' ({n})' if n > 1 else ''}{ext}"
        if new.lower() not in used and not os.path.lexists(Path(folder) / new):
            return new
        n += 1


def new_folder(parent: Path) -> Path:
    """'새 폴더', '새 폴더 (2)' …를 만든다."""
    n = 1
    while True:
        p = Path(parent) / ("새 폴더" if n == 1 else f"새 폴더 ({n})")
        try:
            p.mkdir()
            return p
        except FileExistsError:
            n += 1


def rename(old: Path, name: str) -> Path:
    """이름만 바꾼다. 같은 이름이 이미 있으면 덮어쓰지 않고 FileExistsError."""
    old, new = Path(old), Path(old).with_name(name)
    if os.path.lexists(new) and key(new) != key(old):
        raise FileExistsError(f"같은 이름이 이미 있습니다: {name}")
    os.rename(old, new)
    return new


def protected(p: Path) -> bool:
    """옮기거나 지우거나 이름을 바꾸면 안 되는 자리: 드라이브, 바탕 화면·문서 같은 기본 폴더, 윈도우 폴더."""
    p = Path(os.path.abspath(p))
    if p == p.parent or p == Path(p.anchor):
        return True
    import shellicon
    env = [os.environ.get(x) for x in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData",
                                       "APPDATA", "LOCALAPPDATA", "OneDrive")]
    keep = [Path.home(), Path(sys.executable).parent] + [f for _n, f in shellicon.known_folders()] + [Path(x) for x in env if x]
    if any(inside(k, p) for k in keep):  # 그 자리이거나 그것을 담고 있는 폴더
        return True
    win = os.environ.get("SystemRoot")
    return bool(win) and inside(p, win)


def count_inside(folder: Path, seconds: float = 0.8) -> tuple[int, int, bool]:
    """안에 든 폴더 수, 파일 수, 끝까지 셌는지 (오래 걸리면 중간에 그만 센다)."""
    end, dirs, files = time.monotonic() + seconds, 0, 0
    for _root, ds, fs in os.walk(folder):
        dirs, files = dirs + len(ds), files + len(fs)
        if time.monotonic() > end:
            return dirs, files, False
    return dirs, files, True


# ------------------------------------------------------------------ 복사·옮기기·지우기
_ERRORS = {0x05: "권한이 없습니다.", 0x20: "다른 프로그램에서 쓰고 있는 파일이 있습니다.",
           0x78: "권한이 없습니다.", 0x79: "이름까지 합친 위치가 너무 깁니다.", 0x7C: "위치를 찾을 수 없거나 이름이 너무 깁니다.",
           0x71: "같은 파일입니다.", 0x7D: "자기 안으로는 옮길 수 없습니다.", 0x80: "같은 이름의 파일이 이미 있습니다.",
           0x82: "쓸 수 없는 디스크입니다.", 0x85: "파일이 너무 큽니다.", 0x02: "파일을 찾을 수 없습니다.", 0x03: "위치를 찾을 수 없습니다."}
_MOVE, _COPY, _DELETE = 1, 2, 3
_QUIET = 0x0004 | 0x0010 | 0x0400  # SILENT | NOCONFIRMATION | NOERRORUI


def transfer(srcs: list[Path], dest: Path, move: bool, hwnd: int = 0, quiet: bool = False) -> bool:
    """srcs를 dest 안으로 복사하거나 옮긴다. 다른 일꾼(스레드)에서 불러도 된다. 사용자가 그만두면 False."""
    dest = Path(os.path.abspath(dest))
    same = [s for s in srcs if key(Path(s).parent) == key(dest)]
    others = [s for s in srcs if s not in same]
    ok = True
    if same and not move:  # 같은 폴더에 붙여넣기: '- 복사본'
        names: list[str] = []
        for s in same:
            names.append(copy_name(dest, Path(s).name, names, Path(s).is_dir()))
        ok = _shell_op(_COPY, same, [dest / n for n in names], 0x0001, hwnd, quiet)  # MULTIDESTFILES
    if others and ok:
        ok = _shell_op(_MOVE if move else _COPY, others, [dest], 0, hwnd, quiet)
    return ok


def has_recycle_bin(path: Path) -> bool:
    """지운 파일이 윈도우 휴지통에 남는 곳인지. NAS·네트워크 드라이브와 USB 메모리는 남지 않는다. 모르면 False."""
    if os.name != "nt":
        return False
    import ctypes
    k = ctypes.windll.kernel32
    root = ctypes.create_unicode_buffer(1024)
    if not k.GetVolumePathNameW(ctypes.c_wchar_p(os.path.abspath(path)), root, 1024):
        return False
    return k.GetDriveTypeW(root) == 3  # DRIVE_FIXED: PC 안의 디스크


def remove(paths: list[Path], to_bin: bool, hwnd: int = 0, quiet: bool = False) -> bool:
    """to_bin이면 휴지통으로, 아니면 바로 지운다. 묻는 것은 부르는 쪽에서 먼저 한다."""
    if to_bin:
        if not all(map(has_recycle_bin, paths)):
            raise OSError("이 위치에는 휴지통이 없습니다.")
    # 휴지통에 담지 못하고 바로 지워질 때는 윈도우가 따로 묻는다 (WANTNUKEWARNING)
    return _shell_op(_DELETE, paths, [], 0x0010 | (0x4040 if to_bin else 0), hwnd, quiet)


def _shell_op(func: int, srcs, dests, flags: int, hwnd: int, quiet: bool) -> bool:
    if not WIN:
        raise OSError("윈도우에서만 쓸 수 있습니다.")
    if not srcs:
        return True
    op = _FILEOP(hwnd=hwnd or None, wFunc=func)
    op.pFrom = "\0".join(os.path.abspath(p) for p in srcs) + "\0\0"
    if dests:
        op.pTo = "\0".join(str(p) for p in dests) + "\0\0"
    op.fFlags = flags | 0x0040 * (func != _DELETE) | (_QUIET if quiet else 0)
    com = _ole.CoInitialize(None)
    try:
        r = _SHFileOperation(ctypes.byref(op))
    finally:
        if com in (0, 1):
            _ole.CoUninitialize()
    if op.fAnyOperationsAborted or r in (1223, 0x75):
        return False
    if r:
        raise OSError(_ERRORS.get(r, f"윈도우가 작업을 마치지 못했습니다 (코드 {r})."))
    return True


# ------------------------------------------------------------------ 클립보드 (탐색기와 서로 통한다)
def drop_bytes(paths) -> bytes:
    """탐색기가 알아보는 파일 목록(CF_HDROP)."""
    return struct.pack("<IiiII", 20, 0, 0, 0, 1) + ("\0".join(str(p) for p in paths) + "\0\0").encode("utf-16-le")


def clip_set(paths, cut: bool, hwnd: int) -> None:
    """파일을 클립보드에 올린다. 탐색기에서 Ctrl+V로 붙여넣을 수 있다."""
    with _Clipboard(hwnd):
        _EmptyClipboard()
        _put(15, drop_bytes(os.path.abspath(p) for p in paths))  # CF_HDROP
        _put(_EFFECT, struct.pack("<I", 2 if cut else 5))         # 옮기기 / 복사


def clip_get(hwnd: int = 0) -> tuple[list[Path], bool]:
    """클립보드의 파일들과, 잘라낸 것인지."""
    if not clip_has():
        return [], False
    with _Clipboard(hwnd):
        h = _GetClipboardData(15)
        if not h:
            return [], False
        out = []
        for i in range(_DragQueryFile(h, 0xFFFFFFFF, None, 0)):
            n = _DragQueryFile(h, i, None, 0)
            buf = ctypes.create_unicode_buffer(n + 1)
            _DragQueryFile(h, i, buf, n + 1)
            out.append(Path(buf.value))
        cut, e = False, _GetClipboardData(_EFFECT)
        if e:
            ptr = _GlobalLock(e)
            if ptr:
                v = struct.unpack("<I", ctypes.string_at(ptr, 4))[0]
                _GlobalUnlock(e)
                cut = bool(v & 2) and not v & 1
        return out, cut


def clip_has() -> bool:
    return WIN and bool(_IsClipboardFormatAvailable(15))


def clip_clear(hwnd: int) -> None:
    with _Clipboard(hwnd):
        _EmptyClipboard()


def clip_seq() -> int:
    """클립보드 내용이 바뀔 때마다 커지는 번호."""
    return _GetClipboardSequenceNumber() if WIN else 0


def properties(p: Path, hwnd: int) -> bool:
    """윈도우 [속성] 창."""
    return WIN and bool(_SHObjectProperties(hwnd or None, 2, str(p), None))


if WIN:
    import ctypes
    from ctypes import wintypes as w

    class _FILEOP(ctypes.Structure):
        _fields_ = [("hwnd", w.HWND), ("wFunc", w.UINT), ("pFrom", w.LPCWSTR), ("pTo", w.LPCWSTR), ("fFlags", w.WORD),
                    ("fAnyOperationsAborted", w.BOOL), ("hNameMappings", w.LPVOID), ("lpszProgressTitle", w.LPCWSTR)]

    _sh, _us, _ke, _ole = (ctypes.WinDLL(n) for n in ("shell32", "user32", "kernel32", "ole32"))

    def _api(lib, name, res, *args):
        f = getattr(lib, name)
        f.restype, f.argtypes = res, args
        return f

    _SHFileOperation = _api(_sh, "SHFileOperationW", ctypes.c_int, w.LPVOID)
    _SHObjectProperties = _api(_sh, "SHObjectProperties", w.BOOL, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR)
    _DragQueryFile = _api(_sh, "DragQueryFileW", w.UINT, w.HANDLE, w.UINT, w.LPWSTR, w.UINT)
    _OpenClipboard = _api(_us, "OpenClipboard", w.BOOL, w.HWND)
    _CloseClipboard = _api(_us, "CloseClipboard", w.BOOL)
    _EmptyClipboard = _api(_us, "EmptyClipboard", w.BOOL)
    _SetClipboardData = _api(_us, "SetClipboardData", w.HANDLE, w.UINT, w.HANDLE)
    _GetClipboardData = _api(_us, "GetClipboardData", w.HANDLE, w.UINT)
    _IsClipboardFormatAvailable = _api(_us, "IsClipboardFormatAvailable", w.BOOL, w.UINT)
    _GetClipboardSequenceNumber = _api(_us, "GetClipboardSequenceNumber", w.DWORD)
    _GlobalAlloc = _api(_ke, "GlobalAlloc", w.HGLOBAL, w.UINT, ctypes.c_size_t)
    _GlobalLock = _api(_ke, "GlobalLock", w.LPVOID, w.HGLOBAL)
    _GlobalUnlock = _api(_ke, "GlobalUnlock", w.BOOL, w.HGLOBAL)
    _GlobalFree = _api(_ke, "GlobalFree", w.HGLOBAL, w.HGLOBAL)
    _EFFECT = _api(_us, "RegisterClipboardFormatW", w.UINT, w.LPCWSTR)("Preferred DropEffect")

    class _Clipboard:
        """클립보드를 잠깐 연다. 다른 프로그램이 쓰는 중이면 조금 기다린다."""

        def __init__(self, hwnd: int):
            self.hwnd = hwnd or None

        def __enter__(self):
            for _ in range(20):
                if _OpenClipboard(self.hwnd):
                    return self
                time.sleep(0.02)
            raise OSError("다른 프로그램이 클립보드를 쓰고 있습니다. 잠시 뒤 다시 해 주세요.")

        def __exit__(self, *_a):
            _CloseClipboard()

    def _put(fmt: int, data: bytes) -> None:
        h = _GlobalAlloc(0x0042, len(data))  # 움직일 수 있는 메모리, 0으로 채움
        if not h:
            raise MemoryError
        ctypes.memmove(_GlobalLock(h), data, len(data))
        _GlobalUnlock(h)
        if not _SetClipboardData(fmt, h):
            _GlobalFree(h)
            raise OSError("클립보드에 넣지 못했습니다.")
