"""새 버전 확인과 자동 업데이트 (GitHub 릴리스 사용)."""
from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

OWNER_REPO = "idragons01-collab/archlab-tools"
TAG_PREFIX = "pdf-image-v"
API_URL = f"https://api.github.com/repos/{OWNER_REPO}/releases?per_page=100"
PAGE_URL = f"https://github.com/{OWNER_REPO}/releases"
USER_AGENT = "PDF-Image-Converter-Updater"
SETUP_NAME = "PDF-Image-Converter-Setup-{}.exe"


class UpdateUnavailable(Exception):
    """업데이트 서버에 접근할 수 없음 (인터넷 끊김, 비공개 저장소 등)."""


@dataclass
class Release:
    version: str
    url: str          # 설치 파일 다운로드 주소
    size: int
    notes: str
    page: str


def parse_version(text: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in nums[:3]) or (0,)


def pick_latest(releases: list[dict], prefix: str = TAG_PREFIX) -> Release | None:
    best = None
    for r in releases:
        tag = r.get("tag_name", "")
        if r.get("draft") or r.get("prerelease") or not tag.startswith(prefix):
            continue
        asset = next((a for a in r.get("assets", [])
                      if a.get("name", "").lower().endswith(".exe") and "setup" in a.get("name", "").lower()), None)
        if not asset:
            continue
        ver = tag[len(prefix):]
        if best is None or parse_version(ver) > parse_version(best.version):
            best = Release(ver, asset["browser_download_url"], int(asset.get("size", 0)),
                           (r.get("body") or "").strip(), r.get("html_url") or PAGE_URL)
    return best


def _open(url: str, timeout: float, method: str = "GET"):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "application/vnd.github+json"}, method=method)
    return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())


def fetch_releases(timeout: float = 8) -> list[dict]:
    try:
        with _open(API_URL, timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateUnavailable("업데이트 저장소에 접근할 수 없습니다(비공개 저장소).") from e
        raise UpdateUnavailable(f"업데이트 서버 오류 ({e.code})") from e
    except Exception as e:  # noqa: BLE001
        raise UpdateUnavailable(f"인터넷에 연결할 수 없습니다. ({e})") from e
    return data if isinstance(data, list) else []


def from_tags(current_version: str, timeout: float, prefix: str = TAG_PREFIX, setup_name: str = SETUP_NAME) -> Release | None:
    """GitHub이 조회를 거절할 때 쓰는 다른 길. 버전 목록(태그)은 횟수 제한이 없고, 설치 파일이 실제로 있는지도 본다.

    조회는 인터넷 주소 하나에 한 시간 60번까지라, 사무실에서 여러 대가 함께 쓰면 쉽게 찬다.
    """
    with _open(f"https://github.com/{OWNER_REPO}.git/info/refs?service=git-upload-pack", timeout) as resp:
        text = resp.read().decode("utf-8", "replace")
    vers = set(re.findall(rf"refs/tags/{re.escape(prefix)}(\d+(?:\.\d+)*)(?=\s|$)", text))
    for ver in sorted(vers, key=parse_version, reverse=True):
        if parse_version(ver) <= parse_version(current_version):
            break
        url = f"{PAGE_URL}/download/{prefix}{ver}/{setup_name.format(ver)}"
        try:
            with _open(url, timeout, "HEAD") as resp:
                return Release(ver, url, int(resp.headers.get("Content-Length") or 0), "", f"{PAGE_URL}/tag/{prefix}{ver}")
        except urllib.error.HTTPError as e:
            if e.code != 404:  # 404: 아직 설치 파일을 만드는 중인 버전은 건너뛴다
                raise
    return None


def find_latest(timeout: float = 8, prefix: str = TAG_PREFIX, setup_name: str = SETUP_NAME, newer_than: str = "0") -> Release | None:
    """가장 새 버전. GitHub이 조회를 거절하면 다른 길로 찾는다."""
    try:
        return pick_latest(fetch_releases(timeout), prefix)
    except UpdateUnavailable as e:
        if isinstance(e.__cause__, urllib.error.HTTPError):
            try:
                return from_tags(newer_than, timeout, prefix, setup_name)
            except Exception:  # noqa: BLE001  다른 길도 막혔으면 처음 오류를 알린다
                pass
        raise


def check(current_version: str, timeout: float = 8) -> Release | None:
    """더 새 버전이 있으면 Release, 없으면 None. 확인할 수 없으면 UpdateUnavailable."""
    latest = find_latest(timeout, newer_than=current_version)
    if latest and parse_version(latest.version) > parse_version(current_version):
        return latest
    return None


def download(rel: Release, progress: Callable[[int, int], None] | None = None,
             filename: str | None = None) -> Path:
    folder = Path(tempfile.gettempdir()) / "PDF이미지변환기_업데이트"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (filename or SETUP_NAME.format(rel.version))
    part = target.with_suffix(".part")
    req = urllib.request.Request(rel.url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as resp, \
            open(part, "wb") as f:
        total = int(resp.headers.get("Content-Length") or rel.size or 0)
        done = 0
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if total and part.stat().st_size != total:
        part.unlink(missing_ok=True)
        raise IOError("다운로드한 파일 크기가 맞지 않습니다. 다시 시도해 주세요.")
    with open(part, "rb") as f:
        if f.read(2) != b"MZ":
            part.unlink(missing_ok=True)
            raise IOError("받은 파일이 설치 프로그램이 아닙니다.")
    os.replace(part, target)
    return target


def run_installer(path: Path) -> None:
    """설치 프로그램을 조용히 실행. 설치가 끝나면 설치 프로그램이 이 프로그램을 다시 켠다."""
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                     close_fds=True)
