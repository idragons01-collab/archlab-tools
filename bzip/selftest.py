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
        lines.append(tree(tmp))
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


def _mouse(w, ls, a, b, state=0):
    """a 줄에서 눌러 b 줄까지 끌고 뗀다."""
    (x, y, _w, h), (_x, y2, *_r) = ls.bbox(a, "#0"), ls.bbox(b, "#0")
    y, y2 = y + h // 2, y2 + h // 2
    ls.event_generate("<ButtonPress-1>", x=x + 30, y=y, state=state)
    for i in range(1, 5):
        ls.event_generate("<B1-Motion>", x=x + 30, y=y + (y2 - y) * i // 4, state=state | 0x100)
    ls.event_generate("<ButtonRelease-1>", x=x + 30, y=y2, state=state | 0x100)
    w.update()


def tree(tmp: Path) -> str:
    """왼쪽 탐색기: 폴더 보기, 압축 파일 펼치기, 이전·위로, 새 폴더·이름 바꾸기, 복사·옮기기·되돌리기·삭제."""
    import shutil
    import app as A
    import fileops as F
    import fileui
    import zipcore as Z
    A.open_with_windows = lambda p: None
    fileui.messagebox.askyesno = lambda *a, **k: True
    said: list[str] = []
    fileui.messagebox.showerror = lambda *a, **k: said.append(a[1])
    given = tmp / "탐색기"            # 짧은 이름(RUNNER~1)일 수 있다
    tmp = Path(os.path.realpath(tmp))
    top = tmp / "탐색기"
    (top / "받은 것").mkdir(parents=True)
    (top / "메모.txt").write_text("가", encoding="utf-8")
    d = tmp / "근린생활시설 도면"
    inner = Z.create(top / "받은 것" / "안쪽.zip", [d / "내역서.xlsx"]).paths[0]
    arc = Z.create(top / "납품.zip", [d, inner]).paths[0]
    w = A.App("open", [])
    w.load_folder(given)
    names = [Path(x).name for x in w.rows.values()]
    ok = {"list": w.folder == top and names == ["받은 것", "납품.zip", "메모.txt"]}

    def loc():
        n = w.tree.focus()
        return w._here(n) and w.tree.selection() == (n,)
    ok["find"] = bool(loc())
    w._tree_fill(w.tree.focus())
    node = next(c for c in w.tree.get_children(w.tree.focus()) if w._node_path(c) == arc)
    pump(w, lambda: not w._tree_lock)
    w.tree.focus(node)
    w.tree.selection_set(node)       # 탐색기에서 압축 파일을 누름
    ok["open"] = pump(w, lambda: w._job is None and w.arc is not None and w.arc.path == arc)
    pump(w, lambda: not w._tree_lock)
    sub = w._inner["근린생활시설 도면/평면"]
    w.tree.focus(sub)
    w.tree.selection_set(sub)        # 압축 안 폴더를 누름
    ok["inner"] = pump(w, lambda: w.cwd == "근린생활시설 도면/평면") and len(w.rows) >= 4 and bool(loc())
    w.go("")
    w.view("안쪽.zip")
    ok["nest"] = pump(w, lambda: w._job is None and w.arc.path.name == "안쪽.zip" and len(w._outer) == 1)
    w.go_up()
    ok["back"] = pump(w, lambda: w._job is None and w.arc.path == arc and not w._outer)
    w.go_up()
    ok["up"] = w.arc is None and w.folder == top and w.picked() == [str(arc)]
    w.go_hist(-1)
    ok["hist"] = pump(w, lambda: w._job is None and w.arc is not None)
    w.go_hist(-1)
    w.list.selection_set(next(i for i, x in w.rows.items() if x == str(arc)))
    w.smart()                        # 목록에서 고른 압축 파일을 바로 풀기
    ok["smart"] = pump(w, lambda: w._job is None and (top / "납품" / "안쪽.zip").exists()
                       and str(top / "납품") in w.rows.values())
    # 푸는 곳: 다른 폴더로 바꿨다가 되돌리기
    w.set_place(top / "받은 것")
    say = w.place_lb["text"]
    w.list.selection_set(next(i for i, x in w.rows.items() if x == str(arc)))
    w.smart()
    there = pump(w, lambda: w._job is None and (top / "받은 것" / "납품" / "안쪽.zip").exists())
    Z.drop(top / "받은 것" / "납품")
    w.set_place(None)
    ok["place"] = there and say.startswith("다른 폴더에") and w.place_lb["text"] == "현재 폴더에 풀립니다"
    dlg = w.dlg_pack([top / "메모.txt"])
    ok["packat"] = dlg.v["dir"].get() == str(top) and dlg.v["at"].get() == "here"
    dlg.destroy()
    w._new_folder()
    w._editor.delete(0, "end")
    w._editor.insert(0, "새 이름")
    w._editor.finish(True, True)
    ok["new"] = (top / "새 이름").is_dir() and w.picked() == [str(top / "새 이름")]
    w._undo_last()
    ok["undo"] = (top / "새 폴더").is_dir()
    w.toggle_fav(top / "받은 것")
    ok["fav"] = [str(w._node_path(c)) for c in w.tree.get_children(w._fav_node)] == [str(top / "받은 것")]
    (top / "밖에서 생김").mkdir()
    os.utime(top, (1, 1))
    w._look_again()
    ok["watch"] = str(top / "밖에서 생김") in w.rows.values()
    for i in range(40):
        (top / "새 폴더" / f"{i:02}.txt").write_bytes(b"1")
    w.load_folder(top / "새 폴더")
    w.update()
    ls, ids = w.list, w.list.get_children()
    drag = lambda a, b, state=0: _mouse(w, ls, ids[a], ids[b], state)  # noqa: E731
    got = lambda: [ids.index(i) for i in ls.selection()]  # noqa: E731
    drag(1, 4)
    seen = [got()]
    drag(6, 7, 4)                    # Ctrl: 더하기
    seen.append(got())
    drag(2, 3, 4)                    # Ctrl, 고른 줄에서: 빼기
    seen.append(got())
    _mouse(w, ls, ids[1], ids[1])    # 고른 줄을 끌지 않고 떼면 그것만
    seen.append(got())
    ok["band"] = seen == [[1, 2, 3, 4], [1, 2, 3, 4, 6, 7], [1, 4, 6, 7], [1]]
    w.load_folder(top)
    for p in (top / "새 폴더").iterdir():
        p.unlink()
    if F.WIN:
        idle = lambda: not w._files_busy  # noqa: E731
        memo = top / "메모.txt"
        w._clip([memo], False)
        w._paste(top / "새 폴더")
        pump(w, idle)
        ok["copy"] = memo.exists() and (top / "새 폴더" / "메모.txt").exists()
        w._clip([top / "새 폴더"], True)
        w._paste(top / "받은 것")
        pump(w, idle)
        ok["move"] = (top / "받은 것" / "새 폴더" / "메모.txt").exists() and not (top / "새 폴더").exists()
        w._undo_last()
        pump(w, idle)
        ok["moveback"] = (top / "새 폴더" / "메모.txt").exists()
        F.has_recycle_bin = lambda p: False  # 점검 컴퓨터에서 휴지통을 묻는 창이 뜨지 않게
        w._delete([memo], "", "")
        pump(w, idle)
        ok["delete"] = not memo.exists() and str(memo) not in w.rows.values()
        w.open(arc)
        pump(w, lambda: w._job is None and w.arc is not None)
        w.list.selection_set(next(i for i, x in w.rows.items() if x == "안쪽.zip"))
        w._copy_inside()
        w._paste(top / "새 폴더")
        pump(w, idle)
        ok["copyout"] = (top / "새 폴더" / "안쪽.zip").exists()
    w._close()
    shutil.rmtree(top, ignore_errors=True)
    bad = [k for k, v in ok.items() if not v]
    return f"tree={'ok' if not bad and not said else 'FAIL'} {len(ok)} bad={bad} said={said}"


if __name__ == "__main__":
    run(sys.argv[1])
