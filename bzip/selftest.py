"""빌드한 실행 파일이 제대로 도는지 스스로 점검한다 (화면까지)."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path


def run(out_file: str) -> None:
    lines = []
    try:
        tmp = Path(tempfile.mkdtemp(prefix="bzip_self_"))
        os.environ["APPDATA"] = str(tmp / "appdata")  # 사람의 설정에 섞이지 않게
        lines.append(core(tmp))
        lines.append(ui(tmp))
    except Exception:  # noqa: BLE001
        lines.append("ERROR\n" + traceback.format_exc())
    Path(out_file).write_text("\n".join(lines), encoding="utf-8")


def _samples(tmp: Path) -> Path:
    d = tmp / "근린생활시설 도면"
    (d / "평면").mkdir(parents=True)
    for i in range(1, 4):
        (d / "평면" / f"{i}층 평면도.dwg").write_bytes(os.urandom(200_000))
    (d / "평면" / "1층 평면도.bak").write_bytes(b"0" * 1000)
    (d / "내역서.xlsx").write_bytes(b"abc" * 100_000)
    return d


def core(tmp: Path) -> str:
    import zipcore as Z
    d = _samples(tmp)
    got = []
    for fmt in ("zip", "7z"):
        for pw in ("", "Abc123!"):
            p = Z.create(tmp / f"a{bool(pw)}.{fmt}", [d], Z.Options(fmt, password=pw, skip_junk=True)).paths[0]
            r = Z.extract(Z.open_archive(p, pw or None), tmp / f"o{fmt}{bool(pw)}")
            got.append(r.files)
    tools = {n: Path(Z.tool(n)).stat().st_size > 100_000 for n in ("7z", "unalz", "unegg")}
    data = Path(__file__).resolve().parent / "tests" / "data"
    old = "none"
    if os.environ.get("BZIP_SAMPLES"):
        data = Path(os.environ["BZIP_SAMPLES"])
    if data.is_dir():
        old = ",".join(str(Z.extract(Z.open_archive(data / n), tmp / n).files)
                       for n in ("normal.alz", "split_store.alz", "azo.egg", "split_store.vol1.egg", "solid.egg",
                                 "rar5.rar"))
    return f"core=ok files={got} tools={all(tools.values())} old={old}"


def pump(app, until, sec=20.0) -> bool:
    t = time.monotonic()
    while time.monotonic() - t < sec:
        app.update()
        if until():
            return True
        time.sleep(0.01)
    return False


def ui(tmp: Path) -> str:
    import app as A
    A.open_with_windows = lambda p: opened.append(str(p))
    opened: list[str] = []
    d = tmp / "근린생활시설 도면"
    w = A.App("open", [str(tmp / "aFalse.zip")])
    ok_open = pump(w, lambda: w.arc is not None and len(w.rows) == 1)
    w.go("근린생활시설 도면/평면")
    rows = len(w.rows)
    w.v_find.set("내역")
    found = len(w.rows)
    # 압축하기 창으로 새 ZIP을 만들고 [안을 보기]
    w.dlg_pack([d])
    w.update()
    w._pack_win.v["name"].set("창에서 만듦")
    w._pack_win.v["fmt"].set("7z")
    w._pack_win.v["pw"].set("a1b2")
    w._pack_win.v["pw2"].set("a1b2")
    w._choice = None

    def press():  # 끝났다고 묻는 창이 뜨면 [안을 보기]를 누른다
        if w._choice is not None and "view" in getattr(w._choice, "buttons", {}):
            w._choice.buttons["view"].invoke()
        else:
            w.after(50, press)
    w.after(50, press)
    w._pack_win.go()
    ok_pack = pump(w, lambda: w._job is None and w.arc.path.name == "창에서 만듦.7z")
    before = set(tmp.iterdir())
    w.arc.path.rename(tmp / "옮김.7z")
    w.open(tmp / "옮김.7z", "a1b2")
    pump(w, lambda: w._job is None and w.arc.path.name == "옮김.7z")
    w._ask_clash = lambda names: "both"
    w.smart()
    ok_ext = pump(w, lambda: w._job is None and bool(opened))
    drag = w.list.selection_set(w.list.get_children()) or w._drag_out(None)
    w._dragging = False
    line = (f"ui=ok open={ok_open} rows={rows} found={found} pack={ok_pack} extract={ok_ext} "
            f"drag={isinstance(drag, tuple) and len(drag[2]) == 1} dnd={A.DND_FILES is not None} left={len(set(tmp.iterdir()) - before)}")
    w._close()
    return line


if __name__ == "__main__":
    run(sys.argv[1])
