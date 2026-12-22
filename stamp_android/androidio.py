"""휴대폰에 파일 저장·보내기.

안드로이드 10 이상은 MediaStore 로 '사진/B급stamp'(PNG), '다운로드/B급stamp'(PDF)에 저장한다.
이 방식은 저장 권한을 묻지 않는다. PC에서 시험할 때는 사용자 폴더 아래 B급stamp 폴더에 저장한다.
"""
from __future__ import annotations

import os
from pathlib import Path

try:
    from kivy.utils import platform
except Exception:  # 시험에서 kivy 없이 불러올 때
    platform = "win"

ANDROID = platform == "android"
FOLDER = "B급stamp"


def _activity():
    from jnius import autoclass
    return autoclass("org.kivy.android.PythonActivity").mActivity


def save_file(src: Path, name: str, mime: str):
    """src 파일을 공용 폴더에 name 으로 저장. 반환: (보여 줄 위치 글, 안드로이드 content URI 또는 None)."""
    data = Path(src).read_bytes()
    if not ANDROID:
        sub = "Pictures" if mime == "image/png" else "Downloads"
        d = Path(os.environ.get("BSTAMP_OUT") or Path.home()) / sub / FOLDER
        d.mkdir(parents=True, exist_ok=True)
        out = d / name
        n = 1
        while out.exists():
            out = d / f"{Path(name).stem}({n}){Path(name).suffix}"
            n += 1
        out.write_bytes(data)
        return str(out), None

    from jnius import autoclass
    ContentValues = autoclass("android.content.ContentValues")
    Columns = autoclass("android.provider.MediaStore$MediaColumns")
    Environment = autoclass("android.os.Environment")
    if mime == "image/png":
        base = autoclass("android.provider.MediaStore$Images$Media").EXTERNAL_CONTENT_URI
        rel, shown = Environment.DIRECTORY_PICTURES, "사진"
    else:
        base = autoclass("android.provider.MediaStore$Downloads").EXTERNAL_CONTENT_URI
        rel, shown = Environment.DIRECTORY_DOWNLOADS, "다운로드"
    cv = ContentValues()
    cv.put(Columns.DISPLAY_NAME, name)
    cv.put(Columns.MIME_TYPE, mime)
    cv.put(Columns.RELATIVE_PATH, f"{rel}/{FOLDER}")
    resolver = _activity().getContentResolver()
    uri = resolver.insert(base, cv)
    if uri is None:
        raise OSError("저장할 자리를 만들지 못했습니다.")
    out = resolver.openOutputStream(uri)
    try:
        step = 1 << 20  # 1MB씩 넘긴다 (한 번에 큰 배열을 넘기면 느리다)
        for i in range(0, len(data), step):
            out.write(bytearray(data[i:i + step]))
    finally:
        out.close()
    return f"{shown} › {FOLDER} › {name}", uri


def share(uri, mime: str, title: str = "도장 보내기") -> bool:
    """저장한 파일을 카카오톡·메일 등으로 보내는 창을 연다."""
    if not ANDROID or uri is None:
        return False
    from jnius import autoclass, cast
    Intent = autoclass("android.content.Intent")
    JString = autoclass("java.lang.String")
    it = Intent(Intent.ACTION_SEND)
    it.setType(mime)
    it.putExtra(Intent.EXTRA_STREAM, cast("android.os.Parcelable", uri))
    it.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    chooser = Intent.createChooser(it, cast("java.lang.CharSequence", JString(title)))
    _activity().startActivity(chooser)
    return True


def cache_dir(app) -> Path:
    d = Path(getattr(app, "user_data_dir", None) or os.getcwd()) / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d
