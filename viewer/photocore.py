"""B급뷰 핵심 기능 (화면과 분리): 사진 목록, 촬영 정보, 현장별 정리, 이름 일괄 변경, 크기 변경, 사진대지 PDF."""
from __future__ import annotations

import math
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from PIL import Image, ImageOps

try:  # 아이폰 HEIC 사진
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIC = True
except Exception:  # noqa: BLE001
    HEIC = False

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp"}
if HEIC:
    IMAGE_EXTS |= {".heic", ".heif"}

import cadcore  # 캐드 도면(DXF·DWG) 미리보기 (ezdxf 는 도면을 열 때만 불러온다)

CAD_EXTS = cadcore.CAD_EXTS
CAD_STYLE = cadcore.DEFAULT_STYLE   # 화면에서 고른 도면 바탕·색 (App 이 바꾼다)

Progress = Callable[[int, int], None] | None


def resource_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))))


def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "B급뷰"
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_image(p: Path) -> bool:
    return p.suffix.lower() in IMAGE_EXTS


def is_cad(p: Path) -> bool:
    return p.suffix.lower() in CAD_EXTS


def list_images(folder: Path, cad: bool = False) -> list[Path]:
    """폴더의 사진 (cad=True 면 캐드 도면 DXF·DWG 도 함께)."""
    try:
        items = [p for p in Path(folder).iterdir() if p.is_file() and (is_image(p) or (cad and is_cad(p)))]
    except OSError:
        return []
    return sorted(items, key=lambda p: _natural(p.name))


def _natural(s: str):
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


# ------------------------------------------------------------------ 촬영 정보
@dataclass
class PhotoInfo:
    path: Path
    width: int = 0
    height: int = 0
    taken: datetime | None = None
    lat: float | None = None
    lon: float | None = None
    camera: str = ""
    size: int = 0

    @property
    def when(self) -> datetime:
        """촬영 시각이 없으면 파일 수정 시각."""
        if self.taken:
            return self.taken
        try:
            return datetime.fromtimestamp(self.path.stat().st_mtime)
        except OSError:
            return datetime(1970, 1, 1)

    @property
    def has_gps(self) -> bool:
        return self.lat is not None and self.lon is not None


def _ratio(v) -> float:
    try:
        return float(v)
    except Exception:  # noqa: BLE001
        try:
            return v[0] / v[1]
        except Exception:  # noqa: BLE001
            return 0.0


def _dms(vals, ref) -> float | None:
    try:
        d, m, s = (_ratio(x) for x in vals)
        v = d + m / 60 + s / 3600
        if str(ref).upper().startswith(("S", "W")):
            v = -v
        return v if v else None
    except Exception:  # noqa: BLE001
        return None


def read_info(path: Path) -> PhotoInfo:
    info = PhotoInfo(Path(path))
    try:
        info.size = info.path.stat().st_size
    except OSError:
        pass
    if is_cad(info.path):  # 도면: 크기·버전은 cadcore.info 로 (그릴 때 함께 읽음)
        return info
    try:
        with Image.open(path) as im:
            info.width, info.height = im.size
            ex = im.getexif()
            if ex:
                if ex.get(0x0112) in (5, 6, 7, 8):
                    info.width, info.height = info.height, info.width
                sub = ex.get_ifd(0x8769)
                ts = sub.get(0x9003) or sub.get(0x9004) or ex.get(0x0132)
                if ts:
                    try:
                        info.taken = datetime.strptime(str(ts).strip()[:19], "%Y:%m:%d %H:%M:%S")
                    except ValueError:
                        pass
                make, model = str(ex.get(0x010F) or "").strip(), str(ex.get(0x0110) or "").strip()
                info.camera = model if make and model.startswith(make.split()[0]) else f"{make} {model}".strip()
                g = ex.get_ifd(0x8825)
                if g and 2 in g and 4 in g:
                    info.lat = _dms(g[2], g.get(1, "N"))
                    info.lon = _dms(g[4], g.get(3, "E"))
                    if info.lat is None or info.lon is None:
                        info.lat = info.lon = None
    except Exception:  # noqa: BLE001
        pass
    return info


def open_image(path: Path) -> Image.Image:
    """회전 정보(EXIF)를 반영해 연다. 캐드 도면은 그림으로 그려서."""
    if is_cad(Path(path)):
        return cadcore.render(Path(path), CAD_STYLE)
    # 파일을 끝까지 읽고 바로 닫는다 (보고 있는 사진을 붙잡고 있으면 윈도우에서 지우기·옮기기가 안 됨)
    with Image.open(path) as src:
        src.load()
        try:
            im = ImageOps.exif_transpose(src)
        except Exception:  # noqa: BLE001
            im = None
        if im is None or im is src:
            im = src.copy()
    if im.mode not in ("RGB", "RGBA", "L"):
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    return im


def thumbnail(path: Path, size: int) -> Image.Image:
    if is_cad(Path(path)):
        return cadcore.thumbnail(Path(path), size, CAD_STYLE)
    with Image.open(path) as src:  # 읽고 바로 닫는다 (지우기·옮기기를 막지 않게)
        try:
            src.draft("RGB", (size * 2, size * 2))  # JPEG는 줄여서 읽어 빠름
        except Exception:  # noqa: BLE001
            pass
        src.load()
        try:
            im = ImageOps.exif_transpose(src)
        except Exception:  # noqa: BLE001
            im = None
        im = (src if im is None else im).convert("RGB")
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    return im


# TIFF에서 옮겨 적을 설명 정보. 크기·압축처럼 그림 구조를 적은 값까지 옮기면 돌린 그림이 깨진다.
_TIFF_KEEP = {270, 271, 272, 274, 282, 283, 296, 305, 306, 315, 700, 33432, 34675, 0x8769, 0x8825}


class MultiPageError(ValueError):
    """여러 장이 든 파일이라 돌려 저장하면 나머지 장이 없어지는 경우."""


def rotate_file(path: Path, clockwise: bool) -> None:
    """사진 파일 자체를 90° 돌려 저장 (촬영 정보 유지). 여러 장짜리 파일은 건드리지 않는다."""
    path = Path(path)
    with Image.open(path) as src:
        fmt = src.format
        pages = getattr(src, "n_frames", 1)
        if fmt == "MPO":  # 보조 사진이 붙은 휴대폰 JPG: 보이는 사진만 보통 JPG로 저장
            fmt = "JPEG"
        elif pages > 1:
            raise MultiPageError(f"{pages}장이 들어 있는 파일입니다.")
        exif = src.getexif()
        im = ImageOps.exif_transpose(src)
        im = im.transpose(Image.Transpose.ROTATE_270 if clockwise else Image.Transpose.ROTATE_90)
    if 0x0112 in exif:
        exif[0x0112] = 1
    if fmt == "TIFF":
        for tag in [t for t in exif if t not in _TIFF_KEEP]:
            del exif[tag]
        if 282 in exif and 283 in exif:  # 가로·세로 해상도도 함께 바뀐다
            exif[282], exif[283] = exif[283], exif[282]
    kw = {}
    if fmt == "JPEG":
        kw = dict(quality=95, subsampling=0, exif=exif.tobytes())
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
    elif fmt in ("PNG", "WEBP", "TIFF"):
        kw = {"exif": exif.tobytes()} if len(exif) else {}
    tmp = _unique(path.with_name(path.stem + ".~rot" + path.suffix))
    try:
        im.save(tmp, format=fmt, **kw)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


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


def recycle(paths: Iterable[Path]) -> bool:
    """휴지통으로 보낸다. 휴지통이 없는 곳이면 지우지 않고 오류를 낸다. 사용자가 윈도우 물음에서 그만두면 False."""
    paths = [os.path.abspath(p) for p in paths]
    if not paths:
        return False
    if not all(map(has_recycle_bin, paths)):
        raise OSError("이 위치에는 휴지통이 없습니다.")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", ctypes.c_uint), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        op = SHFILEOPSTRUCTW()
        op.wFunc = 3  # FO_DELETE
        op.pFrom = "\0".join(paths) + "\0\0"
        # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI | WANTNUKEWARNING(휴지통이 꺼져 있거나 파일이 너무 커 바로 지워질 때는 윈도우가 묻는다)
        op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400 | 0x4000
        r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if op.fAnyOperationsAborted or r == 1223:
            return False
        if r:
            raise OSError(f"휴지통으로 보내지 못했습니다 (코드 {r})")
    return True


# ------------------------------------------------------------------ 현장별·날짜별 정리
def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    r = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


@dataclass
class Site:
    name: str
    photos: list[PhotoInfo] = field(default_factory=list)
    lat: float | None = None
    lon: float | None = None

    def add(self, p: PhotoInfo):
        self.photos.append(p)
        if p.has_gps:
            pts = [(q.lat, q.lon) for q in self.photos if q.has_gps]
            self.lat = sum(x for x, _ in pts) / len(pts)
            self.lon = sum(y for _, y in pts) / len(pts)

    @property
    def dates(self) -> str:
        ds = sorted(p.when.date() for p in self.photos)
        if not ds:
            return ""
        a, b = ds[0].strftime("%Y.%m.%d"), ds[-1].strftime("%Y.%m.%d")
        return a if a == b else f"{a} ~ {b}"


NO_GPS = "위치 없음"


def group_sites(infos: list[PhotoInfo], radius_m: float = 300) -> list[Site]:
    """GPS 위치가 radius_m 안에 있는 사진끼리 한 현장으로 묶는다. 위치 없는 사진은 '위치 없음'."""
    sites: list[Site] = []
    nogps = Site(NO_GPS)
    for p in sorted(infos, key=lambda x: x.when):
        if not p.has_gps:
            nogps.add(p)
            continue
        best, bd = None, radius_m
        for s in sites:
            d = distance_m((p.lat, p.lon), (s.lat, s.lon))
            if d <= bd:
                best, bd = s, d
        if best is None:
            best = Site(f"현장{len(sites) + 1}")
            sites.append(best)
        best.add(p)
    if nogps.photos:
        sites.append(nogps)
    return sites


def _unique(target: Path) -> Path:
    if not target.exists():
        return target
    i = 2
    while True:
        t = target.with_name(f"{target.stem} ({i}){target.suffix}")
        if not t.exists():
            return t
        i += 1


def safe_name(s: str) -> str:
    bad = '<>:"/\\|?*'
    s = "".join("_" if c in bad or ord(c) < 32 else c for c in s).strip(" .")
    return s or "이름없음"


def organize(sites: list[Site], dest: Path, by_site: bool = True, by_date: bool = True,
             move: bool = False, progress: Progress = None) -> int:
    """현장/날짜 폴더로 복사(또는 이동). 옮긴 사진 수를 돌려준다."""
    dest = Path(dest)
    todo = [(s, p) for s in sites for p in s.photos]
    n = 0
    for i, (s, p) in enumerate(todo):
        folder = dest
        if by_site:
            folder = folder / safe_name(s.name)
        if by_date:
            folder = folder / p.when.strftime("%Y-%m-%d")
        folder.mkdir(parents=True, exist_ok=True)
        target = _unique(folder / p.path.name)
        if move:
            shutil.move(str(p.path), str(target))
        else:
            shutil.copy2(str(p.path), str(target))
        n += 1
        if progress:
            progress(i + 1, len(todo))
    return n


# ------------------------------------------------------------------ 이름 일괄 바꾸기
RENAME_TOKENS = "{현장} {날짜} {시각} {번호} {원래이름} {폴더} {내용}"
TOKEN_CHIPS = (("현장", "{현장}"), ("날짜", "{날짜}"), ("시각", "{시각}"), ("번호", "{번호}"),
               ("원래 이름", "{원래이름}"), ("폴더 이름", "{폴더}"))
SPACE_MODES = ("그대로", "_ 로", "없애기")


def apply_rules(name: str, rules: dict | None) -> str:
    """이름 빠르게 고치기 (Advanced Renamer·PowerRename 의 규칙처럼 차례로):
    찾아 바꾸기 → 앞에 붙이기 → 뒤에 붙이기 → 띄어쓰기 처리."""
    if not rules:
        return name
    find = rules.get("find", "")
    if find:
        name = name.replace(find, rules.get("repl", ""))
    name = rules.get("prefix", "") + name + rules.get("suffix", "")
    sp = rules.get("space", "그대로")
    if sp == "_ 로":
        name = re.sub(r"\s+", "_", name.strip())
    elif sp == "없애기":
        name = re.sub(r"\s+", "", name)
    return name


def undo_file() -> Path:
    return app_data_dir() / "이름되돌리기.json"


def save_undo(plan: list[tuple[Path, Path]]) -> None:
    """마지막 이름 바꾸기를 적어 둔다 (되돌리기용). 바뀐 것만."""
    import json
    pairs = [[str(b), str(a)] for a, b in plan if a != b]
    try:
        undo_file().write_text(json.dumps({"when": datetime.now().strftime("%Y-%m-%d %H:%M"), "pairs": pairs},
                                          ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def load_undo(folder: Path | None = None) -> tuple[str, list[tuple[Path, Path]]] | None:
    """되돌릴 수 있는 마지막 이름 바꾸기 (지금 이름, 원래 이름). 파일이 옮겨졌으면 None."""
    import json
    try:
        d = json.loads(undo_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    pairs = [(Path(a), Path(b)) for a, b in d.get("pairs", [])]
    pairs = [(a, b) for a, b in pairs if a.exists() and not b.exists()]
    if not pairs or (folder and all(a.parent != Path(folder) for a, _b in pairs)):
        return None
    return d.get("when", ""), pairs


def undo_rename() -> int:
    got = load_undo()
    if not got:
        return 0
    n = apply_rename(got[1])
    try:
        undo_file().unlink()
    except OSError:
        pass
    return n
PATTERNS = ("{현장}_{날짜}_{번호}", "{날짜}_{현장}_{번호}", "{현장}_{번호}", "{날짜}_{시각}", "{원래이름}_{날짜}",
            "{날짜}_{내용}_{번호}", "{현장}_{내용}_{번호}", "{내용}_{번호}", "{내용}")  # {내용} = 사진에 찍힌 것


def plan_rename(infos: list[PhotoInfo], pattern: str, site: str = "", start: int = 1,
                digits: int = 3, sort_by_time: bool = True, contents: dict[Path, str] | None = None,
                names: dict[Path, str] | None = None, skip: set[Path] | None = None,
                by_content: bool = False, rules: dict | None = None) -> list[tuple[Path, Path]]:
    """contents: 사진 내용, names: 직접 정한 이름(확장자 빼고), skip: 이름을 그대로 둘 사진, by_content: 내용마다 번호를 새로.
    rules: 빠르게 고치기 (apply_rules)."""
    contents, names, skip = contents or {}, names or {}, skip or set()
    items = sorted(infos, key=lambda x: x.when) if sort_by_time else list(infos)
    out: list[tuple[Path, Path]] = []
    used: set[str] = {p.path.name.lower() for p in items if p.path in skip}
    count: dict[str, int] = {}
    for i, p in enumerate(items):
        if by_content:
            key = contents.get(p.path, "")
            i = count.get(key, 0)
            count[key] = i + 1
        if p.path in skip:
            out.append((p.path, p.path))
            continue
        w = p.when
        name = (pattern.replace("{현장}", site).replace("{날짜}", w.strftime("%Y%m%d"))
                .replace("{시각}", w.strftime("%H%M%S")).replace("{번호}", str(start + i).zfill(digits))
                .replace("{원래이름}", p.path.stem).replace("{폴더}", p.path.parent.name))
        if "{내용}" in name:
            c = contents.get(p.path, "")
            name = name.replace("{내용}", c)
            if not c:  # 내용을 모르면 빈자리의 줄표까지 지운다
                while "__" in name:
                    name = name.replace("__", "_")
                name = name.strip("_")
        out.append((p.path, p.path.with_name(safe_name(names.get(p.path) or apply_rules(name, rules)) + p.path.suffix.lower())))
    # 같은 이름이 여러 장이면 첫 장부터 뒤에 (1), (2)… (띄어쓰기 없이). 한 장뿐이면 그대로.
    many: dict[str, int] = {}
    for a, b in out:
        if a not in skip:
            many[b.name.lower()] = many.get(b.name.lower(), 0) + 1
    final: list[tuple[Path, Path]] = []
    for a, b in out:
        if a in skip:
            final.append((a, b))
            continue
        cand, k = b.stem, 1
        if many[b.name.lower()] > 1 or (cand + b.suffix).lower() in used:
            cand = f"{b.stem}({k})"
        while (cand + b.suffix).lower() in used:
            k += 1
            cand = f"{b.stem}({k})"
        used.add((cand + b.suffix).lower())
        final.append((a, b.with_name(cand + b.suffix)))
    return final


class RenameError(OSError):
    """이름 바꾸기 실패. left = 원래 이름으로 되돌리지 못한 (지금 파일, 원래 파일) 목록."""

    def __init__(self, text: str, left: list[tuple[Path, Path]]):
        super().__init__(text)
        self.left = left

    def __str__(self):
        return self.args[0]


def apply_rename(plan: list[tuple[Path, Path]]) -> int:
    """두 단계(임시 이름 → 새 이름)로 바꿔 이름이 겹쳐도 안전하게. 중간에 실패하면 모두 되돌린다."""
    plan = [(a, b) for a, b in plan if a != b]
    log: list[tuple[Path, Path]] = []  # 실제로 바꾼 순서 (전, 후)
    name = ""

    def move(a: Path, b: Path):
        os.rename(a, b)  # os.replace와 달리 이미 있는 파일을 덮어쓰지 않는다
        log.append((a, b))

    try:
        temps = []
        for i, (a, b) in enumerate(plan):
            name = a.name
            t = _unique(a.with_name(f".~bview{i}{a.suffix}"))
            move(a, t)
            temps.append((t, b, a))
        for t, b, a in temps:
            name = a.name
            move(t, _unique(b))
    except OSError as e:
        first: dict[Path, Path] = {}  # 지금 파일 → 맨 처음 이름
        for a, b in log:
            first[b] = first.pop(a, a)
        for a, b in reversed(log):
            try:
                os.rename(b, a)
                orig = first.pop(b)
                if a != orig:
                    first[a] = orig
            except OSError:
                pass
        left = list(first.items())
        why = "다른 프로그램이 이 파일을 쓰고 있습니다." if isinstance(e, PermissionError) else str(e)
        text = f"{name}: {why}\n\n"
        if left:
            text += "아래 파일은 원래 이름으로 되돌리지 못했습니다. 사진 내용은 그대로입니다.\n"
            text += "\n".join(f"{now.name}  (원래 이름: {orig.name})" for now, orig in left[:15])
            if len(left) > 15:
                text += f"\n… 외 {len(left) - 15}장"
        else:
            text += "사진 이름은 모두 원래대로 두었습니다. 그 프로그램을 닫고 다시 해 주세요."
        raise RenameError(text, left) from e
    return len(plan)


# ------------------------------------------------------------------ 크기·형식 바꾸기
def resize_batch(paths: list[Path], out_dir: Path, long_side: int = 1920, fmt: str = "원래대로",
                 quality: int = 90, progress: Progress = None) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    res = []
    for i, p in enumerate(paths):
        src = Image.open(p)
        exif = src.getexif()
        im = open_image(p)
        if long_side and max(im.size) > long_side:
            im.thumbnail((long_side, long_side), Image.Resampling.LANCZOS)
        ext = {"JPG": ".jpg", "PNG": ".png"}.get(fmt, Path(p).suffix.lower())
        if ext in (".heic", ".heif", ".bmp", ".gif", ".tif", ".tiff", ".webp") and fmt == "원래대로":
            ext = ".jpg"
        target = _unique(out_dir / (Path(p).stem + ext))
        if 0x0112 in exif:
            exif[0x0112] = 1
        if ext in (".jpg", ".jpeg"):
            if im.mode != "RGB":
                bg = Image.new("RGB", im.size, "white")
                bg.paste(im, mask=im.getchannel("A") if "A" in im.getbands() else None)
                im = bg
            im.save(target, "JPEG", quality=quality, optimize=True, exif=exif.tobytes())
        else:
            im.save(target, "PNG", optimize=True)
        src.close()
        res.append(target)
        if progress:
            progress(i + 1, len(paths))
    return res


# ------------------------------------------------------------------ 사진대지 PDF
@dataclass
class SheetItem:
    path: Path
    caption: str = ""
    date: str = ""


SHEET_LAYOUTS = {1: (1, 1), 2: (1, 2), 3: (1, 3), 4: (2, 2), 6: (2, 3), 8: (2, 4)}


def _pdf_font() -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    cands = [("Malgun", fonts / "malgun.ttf"), ("Gulim", fonts / "gulim.ttc")]
    if os.environ.get("BVIEW_PDF_FONT"):
        cands.insert(0, ("Custom", Path(os.environ["BVIEW_PDF_FONT"])))
    for nm, p in cands:
        if p.exists():
            try:
                if nm not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(nm, str(p), subfontIndex=0))
                return nm
            except Exception:  # noqa: BLE001
                pass
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    if "HYGothic-Medium" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont("HYGothic-Medium"))
    return "HYGothic-Medium"


def fit_caption(text: str, avail: float, width: Callable[[str, float], float]) -> tuple[float, list[str]]:
    """설명을 칸에 맞춘다: 한 줄(9~7.5pt) → 두 줄(7.5~5pt). 그래도 길면 끝을 줄인다. (글자 크기, 줄들)"""
    for size in (9.0, 8.5, 8.0, 7.5):
        if width(text, size) <= avail:
            return size, [text]
    # 띄어쓰기나 밑줄(파일 이름) 자리에서 나눈다
    cuts = sorted((k + (ch == "_") for k, ch in enumerate(text) if ch in " _"), key=lambda k: abs(k - len(text) / 2)) or [len(text) // 2]
    for size in (7.5, 7.0, 6.5, 6.0, 5.5, 5.0):
        for k in cuts:
            two = [text[:k].strip(), text[k:].strip()]
            if max(width(t, size) for t in two) <= avail:
                return size, two
    k = next((k for k in range(len(text), 0, -1) if width(text[:k], 5.0) <= avail), 0)
    rest = text[k:].strip()
    while rest and width(rest, 5.0) > avail:
        rest = rest[:-1]
    return 5.0, [text[:k], rest]


def make_photo_sheet(items: list[SheetItem], out: Path, title: str = "사 진 대 지", project: str = "",
                     per_page: int = 2, landscape: bool = False, show_date: bool = True,
                     max_px: int = 2000, progress: Progress = None, label: str = "공 사 명", paper: str = "A4") -> int:
    """사진대지 PDF 만들기. 만든 쪽 수를 돌려준다."""
    import io

    from reportlab.lib.pagesizes import A3, A4
    from reportlab.lib.pagesizes import landscape as _land
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    font = _pdf_font()
    size = A3 if paper == "A3" else A4
    pw, ph = _land(size) if landscape else size
    cols, rows = SHEET_LAYOUTS.get(per_page, (1, 2))
    if landscape and cols < rows:
        cols, rows = rows, cols
    c = canvas.Canvas(str(out), pagesize=(pw, ph))
    c.setTitle(title.replace(" ", ""))
    mx, top, bottom = 15 * mm, 30 * mm, 15 * mm
    gap = 5 * mm
    cap_h = 9 * mm
    cw = (pw - 2 * mx - gap * (cols - 1)) / cols
    ch = (ph - top - bottom - gap * (rows - 1)) / rows
    pages = max(1, math.ceil(len(items) / (cols * rows)))
    for pg in range(pages):
        # 머리글
        c.setFont(font, 18)
        c.drawCentredString(pw / 2, ph - 15 * mm, title)
        c.setFont(font, 9.5)
        if project:
            c.drawString(mx, ph - 23 * mm, f"{label} :  {project}")
        c.drawRightString(pw - mx, ph - 23 * mm, f"{pg + 1} / {pages}")
        c.setLineWidth(0.8)
        c.line(mx, ph - 25 * mm, pw - mx, ph - 25 * mm)
        for k in range(cols * rows):
            idx = pg * cols * rows + k
            r, col = divmod(k, cols)
            x = mx + col * (cw + gap)
            y = ph - top - (r + 1) * ch - r * gap
            c.setLineWidth(0.6)
            c.rect(x, y, cw, ch)
            c.line(x, y + cap_h, x + cw, y + cap_h)
            if idx >= len(items):
                continue
            it = items[idx]
            # 사진 (칸 안에 비율 유지)
            try:
                im = open_image(it.path)
                if im.mode != "RGB":
                    im = im.convert("RGB")
                im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=88)
                buf.seek(0)
                bw, bh = cw - 4 * mm, ch - cap_h - 4 * mm
                s = min(bw / im.width, bh / im.height)
                iw, ih = im.width * s, im.height * s
                c.drawImage(ImageReader(buf), x + (cw - iw) / 2, y + cap_h + (ch - cap_h - ih) / 2, iw, ih)
            except Exception:  # noqa: BLE001
                c.setFont(font, 9)
                c.drawCentredString(x + cw / 2, y + ch / 2, "사진을 열 수 없습니다")
            # 설명 줄: 번호 | 설명 | 촬영일
            c.setFont(font, 9)
            nw = 13 * mm
            c.line(x + nw, y, x + nw, y + cap_h)
            c.drawCentredString(x + nw / 2, y + cap_h / 2 - 3, f"No.{idx + 1}")
            dw = 26 * mm if (show_date and it.date) else 0
            if dw:
                c.line(x + cw - dw, y, x + cw - dw, y + cap_h)
                c.drawCentredString(x + cw - dw / 2, y + cap_h / 2 - 3, it.date)
            text = it.caption
            avail = cw - nw - dw - 4 * mm
            size, lines = fit_caption(text, avail, lambda t, s: c.stringWidth(t, font, s))
            c.setFont(font, size)
            for n, line in enumerate(lines):
                c.drawString(x + nw + 2 * mm, y + cap_h / 2 - size / 3 + (len(lines) - 1 - 2 * n) * size * 0.6, line)
            if progress:
                progress(idx + 1, len(items))
        c.showPage()
    c.save()
    return pages
