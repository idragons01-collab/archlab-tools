"""B급zip 시작점.

  launch.py [압축 파일]          창을 열고 목록을 보여 준다
  launch.py --smart 파일…        오른쪽 클릭 > 알아서 풀기
  launch.py --compress 파일…     오른쪽 클릭 > 압축하기
  launch.py --selftest 결과.txt  빌드 점검

탐색기는 여러 개를 골라도 파일마다 프로그램을 따로 띄운다. 그래서 화면을 만들기 전에(가벼울 때)
한 프로그램으로 모은다: 저마다 이름을 적어 두고, 먼저 자물쇠를 잡은 쪽이 잠깐 기다렸다가 모두 가져간다.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import uuid
from pathlib import Path


def spool_dir(mode: str) -> Path:
    d = Path(tempfile.gettempdir()) / "B급zip" / "모으기" / mode
    d.mkdir(parents=True, exist_ok=True)
    return d


def _try_lock(f) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def gather(mode: str, files: list[str], quiet: float = 0.6) -> list[str]:
    """같이 고른 파일들을 모은다. 다른 쪽이 이미 가져갔으면 빈 목록 (이 프로그램은 그냥 끝난다)."""
    d = spool_dir(mode)
    tmp = d / f"{uuid.uuid4().hex}.tmp"
    tmp.write_text("\n".join(files), encoding="utf-8")
    mine = tmp.with_suffix(".txt")
    os.replace(tmp, mine)
    with open(d / "lock", "a+b") as lock:
        until = time.monotonic() + 30
        while not _try_lock(lock):
            if not mine.exists():
                return []
            if time.monotonic() > until:
                break
            time.sleep(0.03)
        if not mine.exists():
            return []
        count, since = -1, time.monotonic()
        while time.monotonic() - since < quiet:  # 새 이름이 더 안 올 때까지
            n = len(list(d.glob("*.txt")))
            if n != count:
                count, since = n, time.monotonic()
            time.sleep(0.05)
        out = []
        for p in sorted(d.glob("*.txt"), key=lambda p: p.stat().st_mtime_ns):
            try:
                if time.time() - p.stat().st_mtime < 60:  # 예전에 남은 찌꺼기는 버린다
                    out += p.read_text(encoding="utf-8").splitlines()
                p.unlink()
            except OSError:
                pass
        return list(dict.fromkeys(out))


def main():
    args = sys.argv[1:]
    if args[:1] == ["--selftest"]:
        import selftest
        selftest.run(args[1])
        return
    mode, files = "open", args
    if args[:1] in (["--smart"], ["--compress"]):
        mode, files = args[0][2:], [os.path.abspath(a) for a in args[1:]]
        files = gather(mode, files) if files else []
        if not files:
            return
    import app
    app.App(mode, files).mainloop()


if __name__ == "__main__":
    main()
