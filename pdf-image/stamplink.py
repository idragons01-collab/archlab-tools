"""B급stamp(도장 만들기 프로그램) 연동: 설치 확인, 실행, 내려받기.

받는 곳은 이 파일 한 곳에서만 정한다. 나중에 홈페이지·블로그로 옮기면
DOWNLOAD_PAGE 와 (필요하면) latest_release() 만 바꾸면 된다.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import updater

APP_NAME = "B급stamp"
EXE_NAME = "도장만들기.exe"
INNO_APP_ID = "{4E8A2C71-9B3D-4F6A-A1E5-2D7C9B04F3A8}"
TAG_PREFIX = "stamp-v"
SETUP_NAME = "Bstamp-Setup-{}.exe"
# 사람이 직접 받을 때 여는 주소 (지금은 GitHub 릴리스)
DOWNLOAD_PAGE = f"https://github.com/{updater.OWNER_REPO}/releases?q={TAG_PREFIX}&expanded=true"


def _from_registry() -> list[Path]:
    if sys.platform != "win32":
        return []
    import winreg
    out = []
    key = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{INNO_APP_ID}_is1"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as k:
                    for name in ("InstallLocation", "Inno Setup: App Path"):
                        try:
                            v, _ = winreg.QueryValueEx(k, name)
                            out.append(Path(v) / EXE_NAME)
                        except OSError:
                            pass
            except OSError:
                continue
    return out


def find_exe() -> Path | None:
    """설치된 B급stamp 실행 파일. 없으면 None."""
    cands = _from_registry()
    for env in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env)
        if base:
            sub = Path(base) / ("Programs" if env == "LOCALAPPDATA" else "") / "도장만들기" / EXE_NAME
            cands.append(sub)
    for p in cands:
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    return None


def launch(exe: Path) -> None:
    subprocess.Popen([str(exe)], cwd=str(exe.parent), close_fds=True)


def latest_release() -> updater.Release | None:
    return updater.find_latest(prefix=TAG_PREFIX, setup_name=SETUP_NAME)


def download(rel: updater.Release, progress=None) -> Path:
    return updater.download(rel, progress, filename=SETUP_NAME.format(rel.version))


def run_setup(path: Path) -> None:
    """설치 화면을 보여 주며 실행 (설치가 끝나면 '지금 실행'으로 바로 켤 수 있다)."""
    subprocess.Popen([str(path)], close_fds=True)
