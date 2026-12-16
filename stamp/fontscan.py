"""PC에 깔린 한글 글꼴 찾기 (윈도우 글꼴 폴더, 한컴오피스 글꼴 폴더, 직접 추가한 글꼴)."""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import ImageFont

import stampcore as S

FONT_EXT = (".ttf", ".otf", ".ttc")


@dataclass
class FontInfo:
    name: str
    path: str
    index: int = 0
    style_hint: str = ""   # 이름으로 짐작한 글씨체 (전서체 등), 모르면 ""

    @property
    def label(self) -> str:
        return self.name


def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    d = Path(base) / "도장만들기"
    d.mkdir(parents=True, exist_ok=True)
    return d


def user_font_dir() -> Path:
    d = app_data_dir() / "글꼴"
    d.mkdir(parents=True, exist_ok=True)
    return d


def font_dirs() -> list[Path]:
    dirs: list[Path] = [user_font_dir()]
    win = os.environ.get("WINDIR")
    if win:
        dirs.append(Path(win) / "Fonts")
    la = os.environ.get("LOCALAPPDATA")
    if la:
        dirs.append(Path(la) / "Microsoft" / "Windows" / "Fonts")
    # 한컴오피스는 글꼴을 따로 둔다 (예: C:\Program Files (x86)\Hnc\Office 2022\HOffice120\Shared\TTF)
    for pf in {os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")}:
        if not pf:
            continue
        hnc = Path(pf) / "Hnc"
        if hnc.is_dir():
            for root, subdirs, _files in os.walk(hnc):
                depth = len(Path(root).relative_to(hnc).parts)
                if depth > 5:
                    subdirs[:] = []
                    continue
                if Path(root).name.upper() in ("TTF", "FONTS", "FONT"):
                    dirs.append(Path(root))
                    subdirs[:] = []
    if os.name != "nt":  # 개발·점검용
        dirs += [Path("/usr/share/fonts"), Path.home() / ".fonts"]
    return [d for d in dirs if d.is_dir()]


def guess_style(name: str, filename: str) -> str:
    text = f"{name} {filename}".lower()
    for style, words in S.STYLE_KEYWORDS.items():
        if any(w.lower() in text for w in words):
            return style
    return ""


def _supports_hangul(f: ImageFont.FreeTypeFont) -> bool:
    try:
        a = f.getmask("가").getbbox()
        b = f.getmask("\uffff").getbbox()
        if not a:
            return False
        ma, mb = f.getmask("가"), f.getmask("\uffff")
        return a != b or bytes(ma) != bytes(mb)
    except Exception:
        return False


def _scan_file(path: Path) -> list[FontInfo]:
    out = []
    count = 1
    if path.suffix.lower() == ".ttc":
        count = 8
    for i in range(count):
        try:
            f = ImageFont.truetype(str(path), 24, index=i)
        except Exception:
            break
        if not _supports_hangul(f):
            continue
        fam, sty = f.getname()
        name = fam if not sty or sty.lower() in ("regular", "normal", "medium") else f"{fam} {sty}"
        out.append(FontInfo(name, str(path), i, guess_style(name, path.name)))
    return out


def _cache_file() -> Path:
    return app_data_dir() / "글꼴목록.json"


def scan(use_cache: bool = True) -> list[FontInfo]:
    files = []
    for d in font_dirs():
        try:
            for p in d.rglob("*") if d.name == "fonts" and os.name != "nt" else d.iterdir():
                if p.suffix.lower() in FONT_EXT and p.is_file():
                    files.append(p)
        except Exception:
            continue
    sig = {str(p): int(p.stat().st_mtime) for p in files}
    cache = {}
    if use_cache:
        try:
            cache = json.loads(_cache_file().read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    result: list[FontInfo] = []
    new_cache = {}
    for p in files:
        key = str(p)
        ent = cache.get(key)
        if ent and ent.get("mtime") == sig[key]:
            infos = [FontInfo(**x) for x in ent.get("fonts", [])]
        else:
            infos = _scan_file(p)
        new_cache[key] = {"mtime": sig[key], "fonts": [asdict(x) for x in infos]}
        result.extend(infos)
    try:
        _cache_file().write_text(json.dumps(new_cache, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    seen = set()
    uniq = []
    for f in sorted(result, key=lambda x: x.name):
        k = (f.name, Path(f.path).name)
        if k in seen:
            continue
        seen.add(k)
        uniq.append(f)
    return uniq


def add_font_file(src: str) -> list[FontInfo]:
    """글꼴 파일을 프로그램 글꼴 폴더로 복사해 쓸 수 있게 한다."""
    p = Path(src)
    if p.suffix.lower() not in FONT_EXT:
        raise ValueError("ttf, otf, ttc 글꼴 파일만 추가할 수 있습니다.")
    dst = user_font_dir() / p.name
    if p.resolve() != dst.resolve():
        shutil.copy2(p, dst)
    infos = _scan_file(dst)
    if not infos:
        dst.unlink(missing_ok=True)
        raise ValueError("이 글꼴에는 한글 글자가 없어 도장에 쓸 수 없습니다.")
    return infos
