"""B급zip 핵심 기능 (화면과 분리): 목록 읽기, 풀기, 압축하기, 넣기·빼기, 검사, 형식 바꾸기.

실제 압축·풀기는 검증된 도구에 맡긴다.
  7z.exe (7-Zip)  : ZIP, 7Z, RAR, TAR, GZ, ISO 등
  unalz.exe, unegg.exe : 알집 ALZ, EGG (MIT 라이선스)

풀 때는 언제나 대상 폴더 안의 숨은 임시 폴더에 먼저 풀고, 다 풀린 뒤에 제자리로 옮긴다.
도중에 멈추거나 암호가 틀려도 반쯤 풀린 파일이 남지 않고, 압축 파일이 폴더 밖에 파일을 쓰지 못한다.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

WIN = sys.platform == "win32"
STAGE_PREFIX = ".B급zip_"
NO_PASSWORD = "-B-none-"  # 암호를 모를 때 넘기는 값 (도구가 암호를 물으며 기다리지 않게)

OPEN_EXTS = ("zip", "7z", "rar", "alz", "egg", "tar", "gz", "tgz", "bz2", "tbz", "tbz2", "xz", "txz", "zst", "tzst",
             "lzh", "lha", "cab", "iso", "arj", "z", "wim", "zipx", "jar", "cbz", "cbr")
_TARS = re.compile(r"\.(tar\.(gz|bz2|xz|zst|z)|tgz|tbz2?|txz|tzst)$", re.I)
_PARTS = (  # 나눠진 압축 파일: (둘째 이후 조각 모양, 첫 조각 이름들)
    (re.compile(r"^(?P<a>.+\.)\d{3,}$"), ("{a}001", "{a}0001")),
    (re.compile(r"^(?P<a>.+\.part)\d+(?P<b>\.rar)$", re.I), ("{a}1{b}", "{a}01{b}", "{a}001{b}")),
    (re.compile(r"^(?P<a>.+\.vol)\d+(?P<b>\.egg)$", re.I), ("{a}1{b}", "{a}01{b}")),
    (re.compile(r"^(?P<a>.+\.)z\d{2,}$", re.I), ("{a}zip",)),
    (re.compile(r"^(?P<a>.+\.)r\d{2,}$", re.I), ("{a}rar",)),
    (re.compile(r"^(?P<a>.+\.)[a-j]\d{2}$", re.I), ("{a}alz",)),
)
# 도면 폴더에 쌓이는 캐드 백업·잠금·자동 저장 파일과 윈도우가 만드는 파일
JUNK = ("*.bak", "*.dwl", "*.dwl2", "*.sv$", "*.ac$", "~$*", "Thumbs.db", "desktop.ini", ".DS_Store")
RISKY = ("exe", "scr", "com", "bat", "cmd", "pif", "js", "jse", "vbs", "vbe", "wsf", "wsh", "hta", "lnk", "ps1", "msi",
         "reg", "cpl", "url", "iso", "img", "vhd", "vhdx", "jar", "chm", "dll", "application", "appref-ms")
_BAD_NAME = re.compile(r'[<>:"|?*\x00-\x1f]')


class ZipError(Exception):
    """사람에게 그대로 보여 줄 수 있는 오류."""


class NeedPassword(ZipError):
    def __init__(self, wrong: bool = False):
        self.wrong = wrong
        super().__init__("암호가 맞지 않습니다." if wrong else "암호가 걸린 압축 파일입니다.")


class Cancelled(Exception):
    """사람이 [그만두기]를 눌렀거나 묻는 창에서 취소했다."""


@dataclass
class Entry:
    name: str            # 보여 줄 이름 (/ 로 나눔, 자소 분리된 한글은 합침)
    raw: str             # 도구에 넘길 이름
    is_dir: bool = False
    size: int = 0
    packed: int | None = None
    mtime: str = ""
    encrypted: bool = False

    @property
    def risky(self) -> bool:
        return not self.is_dir and is_risky(self.name)


@dataclass
class Archive:
    path: Path                       # 사람이 연 파일 (나눠진 것은 첫 조각)
    kind: str                        # ZIP, 7Z, RAR, ALZ, EGG …
    engine: str                      # 7z, alz, egg
    entries: list[Entry] = field(default_factory=list)
    password: str | None = None
    codepage: int | None = None      # ZIP 이름을 읽은 글자 표 (949=옛 한글, 65001=맥)
    work: Path | None = None         # .tar.gz 처럼 두 겹일 때 안쪽 .tar 를 풀어 둔 자리
    warning: str = ""
    split: bool = False

    @property
    def source(self) -> Path:
        return self.work or self.path

    @property
    def files(self) -> list[Entry]:
        return [e for e in self.entries if not e.is_dir]

    @property
    def encrypted(self) -> bool:
        return any(e.encrypted for e in self.entries)

    @property
    def total(self) -> int:
        return sum(e.size for e in self.files)

    @property
    def can_edit(self) -> bool:
        return self.kind in ("ZIP", "7Z") and not self.split and not self.work

    @property
    def tops(self) -> list[str]:
        return list(dict.fromkeys(e.name.split("/")[0] for e in self.entries if e.name))


class Job:
    """진행 정도를 알리고 도중에 멈춘다. step(0~1 또는 None, 글)."""

    def __init__(self, step: Callable[[float | None, str], None] | None = None):
        self._step = step
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self.stopped = False

    def step(self, part: float | None, text: str = ""):
        if self.stopped:
            raise Cancelled
        if self._step:
            self._step(part, text)

    def stop(self):
        with self._lock:
            self.stopped = True
            if self._proc and self._proc.poll() is None:
                self._proc.kill()

    def hold(self, proc):
        with self._lock:
            self._proc = proc
            if self.stopped and proc is not None:
                proc.kill()


# ---------------------------------------------------------------- 도구 실행
def tool(name: str) -> str:
    """같이 설치된 도구의 자리. 개발할 때는 환경변수 BZIP_TOOLS 폴더에서 찾는다."""
    exe = name + (".exe" if WIN else "")
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    for d in (os.environ.get("BZIP_TOOLS"), here / "engine"):
        if d and (Path(d) / exe).is_file():
            return str(Path(d) / exe)
    raise ZipError(f"압축 도구({exe})를 찾을 수 없습니다. B급zip을 다시 설치해 주세요.")


def _popen(args: list[str], **kw) -> subprocess.Popen:
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if WIN else {}
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            **flags, **kw)


_PCT = re.compile(rb"(\d{1,3})%")


def _run(args: list[str], job: Job | None = None, text: str = "", watch: Callable[[], float] | None = None,
         cwd: str | None = None) -> tuple[int, str, str]:
    """도구를 돌리고 (끝난 값, 출력, 오류 글)을 돌려준다. 진행률은 7z가 찍는 %나 watch()로 안다."""
    job = job or Job()
    job.step(None, text)
    proc = _popen(args, cwd=cwd)
    job.hold(proc)
    out, err = bytearray(), bytearray()
    pct = [None]

    def read(pipe, box, look):
        while chunk := pipe.read1(65536):
            if look:
                found = _PCT.findall(chunk)
                if found:
                    pct[0] = min(100, int(found[-1])) / 100
            box.extend(chunk)
    ts = [threading.Thread(target=read, args=a, daemon=True) for a in
          ((proc.stdout, out, watch is None), (proc.stderr, err, False))]
    for t in ts:
        t.start()
    try:
        while proc.poll() is None:
            job.step(watch() if watch else pct[0], text)
            try:
                proc.wait(0.1)
            except subprocess.TimeoutExpired:
                pass
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    finally:
        for t in ts:
            t.join(5)
        job.hold(None)
    if job.stopped:
        raise Cancelled
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def _seven(*args: str) -> list[str]:
    return [tool("7z"), *args, "-sccUTF-8", "-scsUTF-8", "-y"]


def _pw(password: str | None) -> str:
    return "-p" + (password or NO_PASSWORD)


# ---------------------------------------------------------------- 경로·이름
def long_path(p: str | Path) -> str:
    """윈도우에서 260자가 넘는 경로도 다룰 수 있는 모양."""
    s = os.path.abspath(str(p))
    if not WIN or s.startswith("\\\\?\\"):
        return s
    return "\\\\?\\UNC" + s[1:] if s.startswith("\\\\") else "\\\\?\\" + s


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def ext_of(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name.rsplit("/", 1)[-1] else ""


def is_risky(name: str) -> bool:
    return ext_of(name) in RISKY


def disguised(name: str) -> bool:
    """'도면.pdf.exe' 처럼 문서인 척하는 실행 파일인지."""
    parts = name.rsplit("/", 1)[-1].lower().split(".")
    return len(parts) > 2 and parts[-1].strip() in RISKY and re.sub(r"\s", "", parts[-2]) in (
        "pdf", "hwp", "hwpx", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "jpg", "jpeg", "png", "dwg", "txt", "zip")


def first_volume(path: Path) -> Path:
    """나눠진 압축의 둘째 조각을 열어도 첫 조각을 찾아 준다."""
    for pat, firsts in _PARTS:
        m = pat.match(path.name)
        if m:
            for f in firsts:
                p = path.with_name(f.format(**m.groupdict()))
                if p.is_file():
                    return p
    return path


def is_archive_name(path: Path) -> bool:
    if ext_of(path.name) in OPEN_EXTS:
        return True
    return any(pat.match(path.name) for pat, _f in _PARTS) and path.is_file() and sniff(first_volume(path)) != ""


def stem(path: Path) -> str:
    """압축 파일 이름에서 확장자를 뗀 이름. 폴더 이름으로 쓴다."""
    n = re.sub(r"\.\d{3,}$", "", path.name)
    n = _TARS.sub("", n) if _TARS.search(n) else (n.rsplit(".", 1)[0] if "." in n else n)
    n = re.sub(r"\.(part|vol)\d+$", "", n, flags=re.I).strip().rstrip(". ")
    return nfc(n) or "압축풀기"


def unique(p: Path) -> Path:
    """이미 있으면 '이름 (2)' 처럼 비어 있는 이름을 찾는다."""
    if not os.path.lexists(long_path(p)):
        return p
    base, ext = (p.stem, p.suffix) if p.suffix else (p.name, "")
    i = 2
    while os.path.lexists(long_path(p.with_name(f"{base} ({i}){ext}"))):
        i += 1
    return p.with_name(f"{base} ({i}){ext}")


def sniff(path: Path) -> str:
    """파일 앞머리로 종류를 안다 (확장자가 틀려도 연다)."""
    try:
        with open(long_path(path), "rb") as f:
            head = f.read(8)
    except OSError as e:
        raise ZipError(f"파일을 열 수 없습니다.\n{path.name}\n({e.strerror or e})") from e
    for sig, kind in ((b"ALZ\x01", "ALZ"), (b"EGGA", "EGG"), (b"PK\x03\x04", "ZIP"), (b"PK\x05\x06", "ZIP"),
                      (b"PK\x07\x08", "ZIP"), (b"7z\xbc\xaf\x27\x1c", "7Z"), (b"Rar!", "RAR")):
        if head.startswith(sig):
            return kind
    return ""


def zip_codepage(path: Path) -> int | None:
    """ZIP 안의 한글 이름이 어느 글자 표로 적혔는지 짐작한다.

    옛 한국 윈도우 프로그램은 949, 맥은 UTF-8로 적으면서 표시를 빼먹는다.
    """
    try:
        with zipfile.ZipFile(long_path(path)) as z:
            raws = {i.orig_filename.encode("cp437") for i in z.infolist() if not i.flag_bits & 0x800}
    except Exception:  # noqa: BLE001 - 나눠졌거나 살짝 깨진 ZIP: 한국에서 가장 흔한 949로 읽는다
        return 949
    raws = [r for r in raws if any(b > 127 for b in r)]
    if not raws:
        return None
    for name, cp in (("utf-8", 65001), ("cp949", 949), ("cp932", 932)):
        try:
            for r in raws:
                r.decode(name)
            return cp
        except UnicodeDecodeError:
            continue
    return 949


# ---------------------------------------------------------------- 목록 읽기
def open_archive(path: str | Path, password: str | None = None, job: Job | None = None,
                 temp: Path | None = None) -> Archive:
    """압축 파일 목록을 읽는다. 이름까지 암호로 잠겼으면 NeedPassword."""
    asked = Path(os.path.abspath(str(path)))
    path = first_volume(asked)
    if not path.is_file():
        raise ZipError(f"파일을 찾을 수 없습니다.\n{path}")
    kind = sniff(path)
    if kind in ("ALZ", "EGG"):
        a = _list_alz(path, job) if kind == "ALZ" else _list_egg(path, job)
    else:
        a = _list_seven(path, path, password, zip_codepage(path) if kind == "ZIP" else None, job)
        if _TARS.search(path.name) and len(a.entries) <= 1 and temp:
            a = _open_inner_tar(path, a, temp, job)
    a.password = password
    if path != asked:
        a.split = True
    return a


def _open_inner_tar(path: Path, outer: Archive, temp: Path, job: Job | None) -> Archive:
    """.tar.gz: 겉을 임시로 풀고 안쪽 .tar 목록을 보여 준다."""
    _check_space(temp, max(outer.total, path.stat().st_size))
    d = Path(tempfile.mkdtemp(prefix="tar_", dir=temp))
    code, _o, err = _run([*_seven("x", "-bso0", "-bse2", "-bsp1", f"-o{d}"), "--", str(path)], job, "여는 중")
    inner = [p for p in d.iterdir() if p.is_file()]
    if code > 1 or len(inner) != 1:
        raise ZipError(_explain(err))
    a = _list_seven(inner[0], path, None, None, job)
    if a.kind != "TAR":
        return outer
    a.kind, a.work = "TAR." + outer.kind, inner[0]
    return a


_KINDS = {"zip": "ZIP", "7z": "7Z", "rar": "RAR", "rar5": "RAR", "tar": "TAR", "gzip": "GZ", "bzip2": "BZ2", "xz": "XZ",
          "zstd": "ZST", "iso": "ISO", "udf": "ISO", "cab": "CAB", "lzh": "LZH"}


def _list_seven(src: Path, shown: Path, password: str | None, cp: int | None, job: Job | None) -> Archive:
    args = _seven("l", "-slt", _pw(password))
    if cp:
        args.append(f"-mcp={cp}")
    code, out, err = _run([*args, "--", str(src)], job, "목록 읽는 중")
    if "encrypted archive" in out + err or "Wrong password" in out + err:
        raise NeedPassword(wrong=bool(password))
    head, _sep, body = out.replace("\r\n", "\n").partition("\n----------\n")
    types = re.findall(r"^Type = (.+)$", head, re.M)
    if not types or (code > 1 and not body.strip()):
        raise ZipError(_explain(out + err))
    inner = [t for t in types if t.lower() != "split"]
    a = Archive(shown, _KINDS.get((inner or types)[-1].lower(), (inner or types)[-1].upper()), "7z", codepage=cp)
    a.split = "Split" in types or bool(re.search(r"^(Volumes = ([2-9]|\d\d+)|Multivolume = \+)$", head, re.M))
    for block in re.split(r"\n\n+", body):
        d = dict(ln.split(" = ", 1) for ln in block.split("\n") if " = " in ln)
        if "Path" not in d:
            continue
        raw = d["Path"]
        size, packed = d.get("Size", ""), d.get("Packed Size", "")
        name = nfc(raw.replace("\\", "/") if WIN else raw).strip("/")
        is_dir = d.get("Folder") == "+" or d.get("Attributes", "").startswith("D")
        a.entries.append(Entry(name, raw, is_dir, int(size) if size.isdigit() else 0,
                               int(packed) if packed.isdigit() else None, d.get("Modified", "")[:16],
                               d.get("Encrypted") == "+"))
    if code > 1 or re.search(r"^(ERRORS|Unexpected end)", out, re.M):
        a.warning = _explain(out + err)
    return a


_ALZ_LINE = re.compile(r"^([A_])([D_])([R_])([H_])([S_]) +(\d+) +(\d+) (\S+) +(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d  (.+?)(\*?)$")
_EGG_LINE = re.compile(r"^([D ])([* ]) +(\d+)  (\S+) +(?:(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d| {19})  (.+)$")


def _list_alz(path: Path, job: Job | None) -> Archive:
    code, out, err = _run([tool("unalz"), "-l", str(path)], job, "목록 읽는 중")
    if code:
        raise ZipError(_explain(out + err))
    a = Archive(path, "ALZ", "alz")
    for ln in out.splitlines():
        m = _ALZ_LINE.match(ln)
        if m:
            raw = m[10]
            a.entries.append(Entry(nfc(raw.replace("\\", "/")).strip("/"), raw, m[2] == "D", int(m[6]), int(m[7]), m[9],
                                   bool(m[11])))
    a.split = path.with_suffix(".a00").exists()
    return a


def _list_egg(path: Path, job: Job | None) -> Archive:
    code, out, err = _run([tool("unegg"), "-l", str(path)], job, "목록 읽는 중")
    if code:
        raise ZipError(_explain(out + err))
    a = Archive(path, "EGG", "egg", split="[split archive]" in err)
    for ln in out.splitlines():
        m = _EGG_LINE.match(ln)
        if m:
            a.entries.append(Entry(nfc(m[6]).strip("/"), m[6], m[1] == "D" or m[6].endswith("/"), int(m[3]), None,
                                   m[5] or "", m[2] == "*"))
    return a


def _explain(text: str) -> str:
    """도구가 낸 영어 오류를 알아듣기 쉽게."""
    low = text.lower()
    for keys, msg in (
            (("no space", "not enough space", "os error 112", "os error 28"), "디스크에 빈자리가 모자랍니다."),
            (("not enough memory", "can't allocate"), "메모리가 모자랍니다. 다른 프로그램을 닫고 다시 해 보세요."),
            (("missing volume", "missing split volume"), "나눠진 압축 파일의 조각이 모자랍니다. 모든 조각을 같은 폴더에 두세요."),
            (("unsupported method", "unknown compression", "unsupported encryption"),
             "아직 지원하지 않는 압축 방식입니다."),
            (("path traversal",), "압축 파일이 다른 폴더에 파일을 쓰려고 해서 막았습니다. 믿을 수 없는 파일입니다."),
            (("unexpected end",), "압축 파일이 끝까지 받아지지 않았거나 조각이 모자랍니다."),
            (("as archive", "cannot open the file as", "not an egg", "not an alz"),
             "압축 파일이 아니거나 앞부분이 깨졌습니다."),
            (("crc", "data error", "headers error", "corrupted", "hmac", "inflate", "bzip2", "lzma", "azo"),
             "압축 파일 일부가 깨졌습니다."),
            (("access is denied", "permission denied", "being used by another"),
             "파일을 쓰거나 읽을 수 없습니다. 다른 프로그램에서 열려 있거나 권한이 없는 폴더입니다.")):
        if any(k in low for k in keys):
            return msg
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "압축 도구에서 오류가 났습니다." + (f"\n{lines[-1][:200]}" if lines else "")


# ---------------------------------------------------------------- 풀기
@dataclass
class Result:
    dest: Path                                   # 결과를 볼 폴더
    files: int = 0
    bad: list[str] = field(default_factory=list)       # 깨져서 못 푼 파일
    skipped: list[str] = field(default_factory=list)   # 이미 있어서 건너뛴 파일
    links: int = 0                               # 안전을 위해 뺀 바로가기 링크


def smart_dest(a: Archive, base: Path | None = None) -> Path:
    """알아서 풀기: 안에 든 것이 하나면 바로, 여러 개면 압축 파일 이름의 폴더를 만들어 푼다."""
    base = base or a.path.parent
    return base if len(a.tops) == 1 else base / stem(a.path)


def _check_space(where: Path, need: int):
    p = where
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        free = shutil.disk_usage(p).free
    except OSError:
        return
    if need > free:
        raise ZipError(f"디스크에 빈자리가 모자랍니다.\n필요한 크기 {human(need)}, 빈자리 {human(free)}")


def human(n: int) -> str:
    v = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if v < 1024 or u == "TB":
            return f"{v:.0f}{u}" if u == "B" else f"{v:.1f}{u}"
        v /= 1024
    return ""


def make_stage(folder: Path) -> Path:
    os.makedirs(long_path(folder), exist_ok=True)
    s = Path(tempfile.mkdtemp(prefix=STAGE_PREFIX, dir=folder))
    if WIN:
        import ctypes
        ctypes.windll.kernel32.SetFileAttributesW(str(s), 2)  # 숨김
    return s


def drop(path: Path):
    """임시 폴더 지우기. 읽기 전용 파일도 지운다."""
    def retry(fn, p, _e):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            fn(p)
        except OSError:
            pass
    if sys.version_info >= (3, 12):
        shutil.rmtree(long_path(path), onexc=retry)
    else:
        shutil.rmtree(long_path(path), onerror=retry)


def select(a: Archive, names: Iterable[str]) -> list[Entry]:
    """고른 이름(폴더면 그 안까지)에 드는 항목."""
    names = {n.strip("/") for n in names}

    def hit(n: str) -> bool:
        while n:
            if n in names:
                return True
            n = n.rpartition("/")[0]
        return False
    return [e for e in a.entries if hit(e.name)]


def _unpack(a: Archive, stage: Path, picked: list[Entry] | None, job: Job) -> list[str]:
    """stage 에 푼다. 깨진 파일 이름들을 돌려준다."""
    items = picked if picked is not None else a.entries
    need = sum(e.size for e in items if not e.is_dir)
    if any(e.encrypted for e in items) and not a.password:
        raise NeedPassword
    if a.engine == "7z":
        args = _seven("x", "-bso0", "-bse2", "-bsp1", _pw(a.password), f"-o{stage}")
        if a.codepage:
            args.append(f"-mcp={a.codepage}")
        listing = None
        try:
            if picked is not None:
                fd, listing = tempfile.mkstemp(suffix=".txt")
                with open(fd, "w", encoding="utf-8", newline="\n") as f:
                    f.write("\n".join(e.raw for e in picked) + "\n")
                args += ["-spd", f"-i@{listing}"]
            code, _out, err = _run([*args, "--", str(a.source)], job, "푸는 중")
        finally:
            if listing:
                os.unlink(listing)
        if "Wrong password" in err:
            raise NeedPassword(wrong=True)
        if code == 0:
            return []
        bad = [nfc(m.strip().replace("\\", "/") if WIN else m.strip()) for m in
               re.findall(r"^ERROR: (?:CRC Failed|Data Error|Unexpected end of data|Unsupported Method|Headers Error)"
                          r"[^:\n]*: (.+)$", err, re.M)]
        for b in bad:  # 깨진 채로 풀린 파일은 남기지 않는다
            for cand in (stage / b, stage / unicodedata.normalize("NFD", b)):
                if stage in cand.parents and os.path.isfile(long_path(cand)):
                    os.unlink(long_path(cand))
        if code == 1 and not bad:
            return []
        if not bad:
            msg = _explain(err)
            if "조각이 모자랍니다" not in msg and "깨졌" not in msg:
                raise ZipError(msg)
            bad = [msg]
        return bad

    # ALZ·EGG: 진행률은 풀린 크기로 안다
    exe, pw_opt = (tool("unalz"), "-P") if a.engine == "alz" else (tool("unegg"), "--pwd")
    args = [exe, "-d", str(stage)]
    if a.password:
        args += [pw_opt, a.password]
    names = [e.raw for e in picked if not e.is_dir] if picked is not None else []
    if picked is not None and not names:
        for e in picked:
            os.makedirs(long_path(stage / e.name), exist_ok=True)
        return []
    if sum(len(n) + 3 for n in names) > 20000:  # 윈도우 명령 길이 한도: 다 풀고 고른 것만 남긴다
        names = []
    seen = {"t": 0.0, "v": 0.0}

    def watch():
        if time.monotonic() - seen["t"] > 0.5:
            seen["v"] = min(1.0, _tree_size(stage) / need) if need else 0.0
            seen["t"] = time.monotonic()
        return seen["v"]
    code, out, err = _run([*args, "--", str(a.path), *names], job, "푸는 중", watch)
    text = out + err
    if "invalid password" in text or "password not set" in text or "password was not set" in text:
        raise NeedPassword(wrong=bool(a.password))
    if picked is not None and not names:
        keep = {e.name for e in picked}
        for root, _d, fs in os.walk(long_path(stage)):
            for f in fs:
                rel = nfc(os.path.relpath(os.path.join(root, f), long_path(stage)).replace("\\", "/"))
                if rel not in keep:
                    os.unlink(os.path.join(root, f))
    if "path traversal" in text:
        raise ZipError(_explain(text))
    # 도구가 성공이라고 해도 크기가 목록과 다르면 믿지 않는다
    have = {nfc(p): (p, size) for p, size in _walk(stage)}
    lost = [e.name for e in items if not e.is_dir and have.get(e.name, ("", -1))[1] != e.size]
    for n in lost:
        if n in have:
            os.unlink(long_path(stage / have[n][0]))
    if code and not lost:
        return [_explain(text)] if "truncated" in text else _fail(text)
    return lost


def _fail(text: str):
    raise ZipError(_explain(text))


def _walk(folder: Path):
    """(폴더에서 본 이름, 크기). 링크는 따라가지 않는다."""
    root = long_path(folder)
    for d, _ds, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            try:
                yield os.path.relpath(p, root).replace("\\", "/"), os.lstat(p).st_size
            except OSError:
                pass


def _tree_size(folder: Path) -> int:
    return sum(s for _p, s in _walk(folder))


def _is_link(p: str) -> bool:
    return os.path.islink(p) or (hasattr(os.path, "isjunction") and os.path.isjunction(p))


def _zone(path: Path) -> bytes | None:
    """인터넷에서 받은 파일이라는 윈도우 표시."""
    if not WIN:
        return None
    try:
        with open(str(path) + ":Zone.Identifier", "rb") as f:
            return f.read(4096)
    except OSError:
        return None


def _move(src: str, dst: str):
    try:
        os.replace(src, dst)
    except PermissionError:
        if not os.path.isfile(dst):
            raise
        os.chmod(dst, stat.S_IWRITE | stat.S_IREAD)  # 읽기 전용 파일 위에 덮어쓰기
        os.replace(src, dst)


def settle(stage: Path, dest: Path, ask: Callable[[list[str]], str | None] | None, zone: bytes | None,
           job: Job) -> Result:
    """임시 폴더에 푼 것을 제자리로 옮긴다. ask(겹치는 이름들) → 'over' | 'both' | 'skip' | None(취소)."""
    root, res = long_path(stage), Result(dest)
    dirs, files = [], []
    for d, ds, fs in os.walk(root):
        for n in list(ds):
            p = os.path.join(d, n)
            if _is_link(p):
                ds.remove(n)
                res.links += 1
            else:
                dirs.append(p)
        for n in fs:
            p = os.path.join(d, n)
            if _is_link(p):
                res.links += 1
            else:
                files.append(p)

    def target(p: str) -> Path:
        return dest / nfc(os.path.relpath(p, root))
    clash = [p for p in files if os.path.lexists(long_path(target(p)))]
    how = "over"
    if clash:
        how = ask([str(target(p).relative_to(dest)) for p in clash]) if ask else "both"
        if how is None:
            raise Cancelled
    hit = set(clash)
    for p in dirs:
        t = long_path(target(p))
        if os.path.isfile(t):
            raise ZipError(f"같은 이름의 파일이 있어 폴더를 만들 수 없습니다.\n{target(p)}")
        os.makedirs(t, exist_ok=True)
    for i, p in enumerate(files):
        if i % 50 == 0:
            job.step(1.0, "옮기는 중")
        t = target(p)
        if p in hit or os.path.lexists(long_path(t)):
            if how == "skip":
                res.skipped.append(str(t.relative_to(dest)))
                continue
            if how == "both" or os.path.isdir(long_path(t)):
                t = unique(t)
        os.makedirs(long_path(t.parent), exist_ok=True)
        _move(p, long_path(t))
        res.files += 1
        if zone:
            try:
                with open(long_path(t) + ":Zone.Identifier", "wb") as f:
                    f.write(zone)
            except OSError:
                pass
    return res


def extract(a: Archive, dest: Path, names: Iterable[str] | None = None, job: Job | None = None,
            ask: Callable[[list[str]], str | None] | None = None,
            salvage: Callable[[list[str]], bool] | None = None, strip: str = "") -> Result:
    """dest 폴더에 푼다. names 를 주면 그것만. strip 은 결과에서 뗄 앞쪽 폴더 (목록에서 보고 있던 자리).

    깨진 파일이 있으면 salvage(깨진 이름들)에 물어 나머지라도 꺼낸다.
    """
    job = job or Job()
    picked = select(a, names) if names is not None else None
    if picked is not None and not picked:
        raise ZipError("풀 파일이 없습니다.")
    items = picked if picked is not None else a.entries
    _check_space(dest, sum(e.size for e in items if not e.is_dir))
    fresh = not dest.exists()
    stage = make_stage(dest)
    ok = False
    try:
        bad = _unpack(a, stage, picked, job)
        if bad and not (salvage and any(True for _ in _walk(stage)) and salvage(bad)):
            why = "나눠진 조각이 모자라거나 일부가 깨져" if a.split else "압축 파일 일부가 깨져"
            raise ZipError(f"{why} 풀지 못했습니다.\n" + "\n".join(bad[:5]))
        top = stage
        for part in [p for p in strip.split("/") if p]:
            top = next((p for p in top.iterdir() if nfc(p.name) == part), top)
        res = settle(top, dest, ask, _zone(a.path), job)
        res.bad = bad
        ok = True
        return res
    finally:
        drop(stage)
        if fresh and not ok:  # 우리가 만든 빈 폴더만 지운다
            try:
                os.rmdir(long_path(dest))
            except OSError:
                pass


def test(a: Archive, job: Job | None = None) -> list[str]:
    """이상 검사. 깨진 파일 이름들(없으면 빈 목록)."""
    d = Path(tempfile.mkdtemp(prefix="bzip_test_"))
    try:
        if a.engine == "7z":
            args = _seven("t", "-bso0", "-bse2", "-bsp1", _pw(a.password))
            if a.encrypted and not a.password:
                raise NeedPassword
            code, _o, err = _run([*args, "--", str(a.path)], job, "검사하는 중")
            if "Wrong password" in err:
                raise NeedPassword(wrong=True)
            if not code:
                return []
            return re.findall(r"^ERROR: [^:\n]+: (.+)$", err, re.M) or [_explain(err)]
        _check_space(d, a.total)
        return _unpack(a, d, None, job or Job())
    finally:
        drop(d)


# ---------------------------------------------------------------- 압축하기
LEVELS = {"저장만": 0, "빠르게": 1, "보통": 5, "최대로": 9}


@dataclass
class Options:
    fmt: str = "zip"            # zip, 7z
    level: int = 5
    password: str = ""
    old_crypt: bool = False     # ZIP: 윈도우 탐색기도 여는 옛 암호 방식 (약함)
    hide_names: bool = True     # 7Z: 파일 이름도 암호로 잠그기
    split_mb: float = 0         # 나누기 (0 = 안 나눔)
    skip_junk: bool = False     # 캐드 백업·임시 파일 빼기


def check_password(pw: str) -> str:
    """압축 암호로 쓸 수 없으면 이유를, 괜찮으면 빈 글을 돌려준다."""
    if any(not 33 <= ord(c) <= 126 for c in pw) or '"' in pw:
        return "암호는 영문, 숫자, 기호로만 정해 주세요. (한글, 빈칸, 큰따옴표는 다른 프로그램에서 안 열릴 수 있습니다)"
    return ""


def _pack_args(o: Options, new: bool = True) -> list[str]:
    args = [f"-t{o.fmt}", f"-mx={o.level}", "-ssw", "-bso0", "-bse2", "-bsp1", f"-xr!{STAGE_PREFIX}*"]
    if o.fmt == "zip":
        args.append("-mcu=on")  # 한글 이름을 유니코드로 적어 맥·외국 PC에서도 안 깨지게
    if o.password:
        why = check_password(o.password)
        if why:
            raise ZipError(why)
        args.append("-p" + o.password)
        if o.fmt == "zip":
            args.append("-mem=ZipCrypto" if o.old_crypt else "-mem=AES256")
        elif new:
            args.append("-mhe=on" if o.hide_names else "-mhe=off")
    if o.skip_junk:
        args += [f"-xr!{j}" for j in JUNK]
    return args


def _inputs(files: Iterable[str | Path]) -> list[Path]:
    fs = [Path(os.path.abspath(str(f))) for f in dict.fromkeys(str(f) for f in files)]
    for f in fs:
        if not os.path.exists(long_path(f)):
            raise ZipError(f"파일을 찾을 수 없습니다.\n{f}")
    seen: dict[str, Path] = {}
    for f in fs:
        k = f.name.lower()
        if k in seen:
            raise ZipError(f"이름이 같은 파일이 둘 있어 함께 압축할 수 없습니다.\n{seen[k]}\n{f}")
        seen[k] = f
    if not fs:
        raise ZipError("압축할 파일이 없습니다.")
    return fs


def _add(args: list[str], target: Path, files: list[Path], job: Job, text: str) -> list[str]:
    """7z a. 열 수 없어 빠진 파일 이름들을 돌려준다."""
    fd, listing = tempfile.mkstemp(suffix=".txt")
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(str(p) for p in files) + "\n")
        code, _o, err = _run([*_seven("a", *args), f"-i@{listing}", "--", str(target)], job, text)
    finally:
        os.unlink(listing)
    if code > 1:
        raise ZipError(_explain(err))
    if code == 1:
        return [m.strip() for m in re.findall(r"^WARNING: [^\n]*?: *\n?(.+)$", err, re.M)] or [_explain(err)]
    return []


@dataclass
class Packed:
    paths: list[Path]            # 만든 파일 (나눴으면 여러 개)
    size: int
    missed: list[str]            # 다른 프로그램이 잡고 있어 빠진 파일


def create(out: str | Path, files: Iterable[str | Path], o: Options | None = None, job: Job | None = None) -> Packed:
    """새 압축 파일을 만든다. 다 만들어진 다음에 제자리로 옮기므로 도중에 멈춰도 찌꺼기가 없다."""
    o, job = o or Options(), job or Job()
    out, fs = Path(os.path.abspath(str(out))), _inputs(files)
    args = _pack_args(o)
    if o.split_mb:
        args.append(f"-v{max(1, round(o.split_mb * 1024))}k")
    stage = make_stage(out.parent)
    try:
        missed = _add(args, stage / out.name, fs, job, "압축하는 중")
        made = sorted(stage.iterdir())
        if not made:
            raise ZipError("압축할 파일이 없습니다. (모두 빼기로 한 파일입니다)")
        if len(made) == 1 and re.search(r"\.001$", made[0].name):  # 나눌 만큼 크지 않으면 그냥 한 파일로
            made = [made[0].rename(stage / out.name)]
        size, paths = 0, []
        for p in made:
            size += p.stat().st_size
            _move(long_path(p), long_path(out.parent / p.name))
            paths.append(out.parent / p.name)
        return Packed(paths, size, missed)
    finally:
        drop(stage)


def add_files(a: Archive, files: Iterable[str | Path], job: Job | None = None, skip_junk: bool = False) -> list[str]:
    """열려 있는 ZIP·7Z 맨 위에 파일을 넣는다 (같은 이름은 새것으로 바꾼다)."""
    _editable(a)
    fs = _inputs(files)
    if a.path in fs:
        raise ZipError("압축 파일을 자기 자신 안에 넣을 수는 없습니다.")
    o = Options(fmt=a.kind.lower(), password=a.password if a.encrypted and a.password else "", skip_junk=skip_junk)
    if a.encrypted and not a.password:
        raise NeedPassword
    return _add(_pack_args(o, new=False), a.path, fs, job or Job(), "넣는 중")


def remove(a: Archive, names: Iterable[str], job: Job | None = None):
    """압축 파일에서 고른 것을 뺀다."""
    _editable(a)
    picked = select(a, names)
    if not picked:
        raise ZipError("뺄 파일을 고르세요.")
    if len({e.name for e in picked}) == len({e.name for e in a.entries}):
        raise ZipError("안에 든 것을 모두 뺄 수는 없습니다. 압축 파일을 지우려면 탐색기에서 지워 주세요.")
    fd, listing = tempfile.mkstemp(suffix=".txt")
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(e.raw for e in picked) + "\n")
        args = _seven("d", "-bso0", "-bse2", "-bsp1", _pw(a.password), "-spd", f"-i@{listing}")
        if a.codepage:
            args.append(f"-mcp={a.codepage}")
        code, _o, err = _run([*args, "--", str(a.path)], job or Job(), "빼는 중")
    finally:
        os.unlink(listing)
    if code > 1:
        raise ZipError(_explain(err))


def _editable(a: Archive):
    if not a.can_edit:
        raise ZipError(f"{a.kind} 파일은 안을 고칠 수 없습니다. [ZIP으로 바꾸기]로 바꾼 뒤에 해 주세요."
                       if not a.split else "나눠진 압축 파일은 안을 고칠 수 없습니다.")


def convert(a: Archive, out: Path, o: Options | None = None, job: Job | None = None) -> Packed:
    """ALZ·EGG·RAR 등을 ZIP(또는 7Z)으로 바꾼다. 원본은 그대로 둔다."""
    o, job = o or Options(), job or Job()
    _check_space(out.parent, a.total * 2)
    stage = make_stage(out.parent)
    try:
        inner = stage / "in"
        inner.mkdir()
        bad = _unpack(a, inner, None, job)
        if bad:
            raise ZipError("압축 파일 일부가 깨져 바꿀 수 없습니다.\n" + "\n".join(bad[:5]))
        clean = stage / "out"
        settle(inner, clean, None, None, job)  # 자소 분리된 이름을 바로잡고 링크를 뺀다
        items = sorted(clean.iterdir()) if clean.exists() else []
        return create(out, items, o, job)
    finally:
        drop(stage)
