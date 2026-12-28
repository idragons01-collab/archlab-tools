"""B급zip 핵심 기능 시험. BZIP_TOOLS 에 7z, unalz, unegg 가 있는 폴더를 주고 실행한다.

tests/data 의 ALZ·EGG 견본은 alkegi 의 unalz·unegg 저장소(MIT)에서 가져온 진짜 알집 파일이다.
"""
import io
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import zipcore as Z  # noqa: E402

DATA = HERE / "data"


def craft_zip(path, names, flag=False):
    """이름 바이트를 그대로 적은 ZIP (유니코드 표시 없음)."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i, (raw, data) in enumerate(names):
            z.writestr(zipfile.ZipInfo(chr(65 + i) * len(raw)), data)
    v = b.getvalue()
    for i, (raw, _d) in enumerate(names):
        v = v.replace((chr(65 + i) * len(raw)).encode(), raw)
    path.write_bytes(v)


def tree(d):
    return sorted(p.relative_to(d).as_posix() for p in Path(d).rglob("*") if p.is_file())


def project(t):
    """건축사무소 폴더 흉내."""
    d = t / "익산 근린생활시설"
    (d / "도면" / "평면").mkdir(parents=True)
    (d / "빈폴더").mkdir()
    (d / "도면" / "평면" / "1층 평면도.dwg").write_bytes(os.urandom(300_000))
    (d / "도면" / "1층 평면도.bak").write_bytes(b"x" * 1000)
    (d / "도면" / "a.dwl2").write_bytes(b"x")
    (d / "-앞이 이상한 이름.txt").write_text("하나", encoding="utf-8")
    (d / "@골뱅이 [대괄호].txt").write_text("둘", encoding="utf-8")
    (d / "내역서.xlsx").write_bytes(b"abc" * 90000)
    return d


def clean(d):
    assert not [p for p in Path(d).rglob("*") if p.name.startswith(Z.STAGE_PREFIX)], "임시 폴더가 남음"


def raises(kind, fn):
    try:
        fn()
    except kind as e:
        return e
    raise AssertionError(f"{kind.__name__} 이 나야 함")


def test_round_trip(t):
    d = project(t)
    for fmt in ("zip", "7z"):
        for pw in ("", "Ab1!\\x"):
            out = t / f"묶음{fmt}{bool(pw)}.{fmt}"
            r = Z.create(out, [d], Z.Options(fmt=fmt, password=pw))
            assert r.paths == [out] and not r.missed, r
            if pw and fmt == "7z":
                assert not raises(Z.NeedPassword, lambda: Z.open_archive(out)).wrong
                assert raises(Z.NeedPassword, lambda: Z.open_archive(out, "no")).wrong
            a = Z.open_archive(out, pw or None)
            assert a.kind == fmt.upper() and a.encrypted == bool(pw) and a.can_edit
            assert a.tops == [d.name] and len(a.files) == 6, a.entries
            if pw:
                a.password = "틀린암호"
                assert raises(Z.NeedPassword, lambda: Z.extract(a, t / "틀림")).wrong
                assert not (t / "틀림").exists()
                a.password = pw
            assert Z.test(a) == []
            o = t / f"풀기{fmt}{bool(pw)}"
            res = Z.extract(a, o)
            assert res.files == 6 and tree(o / d.name) == tree(d) and (o / d.name / "빈폴더").is_dir()
            assert (o / d.name / "도면/평면/1층 평면도.dwg").read_bytes() == (d / "도면/평면/1층 평면도.dwg").read_bytes()
    clean(t)


def test_options(t):
    d = project(t)
    r = Z.create(t / "a.zip", [d], Z.Options(skip_junk=True))
    assert sorted(Path(e.name).suffix for e in Z.open_archive(r.paths[0]).files) == [".dwg", ".txt", ".txt", ".xlsx"]
    r = Z.create(t / "나눔.zip", [d], Z.Options(split_mb=0.1))
    assert len(r.paths) >= 3 and r.paths[0].name == "나눔.zip.001", r.paths
    a = Z.open_archive(r.paths[1])
    assert a.path == r.paths[0] and a.split and not a.can_edit and Z.stem(a.path) == "나눔"
    assert Z.extract(a, t / "나눔풀기").files == 6
    r.paths[-1].unlink()
    raises(Z.ZipError, lambda: Z.extract(Z.open_archive(r.paths[0]), t / "모자람"))
    r = Z.create(t / "안나눔.zip", [d], Z.Options(split_mb=100))
    assert [p.name for p in r.paths] == ["안나눔.zip"]
    r = Z.create(t / "옛암호.zip", [d], Z.Options(password="abc", old_crypt=True))
    with zipfile.ZipFile(r.paths[0]) as z:
        assert z.read(f"{d.name}/내역서.xlsx", b"abc") == b"abc" * 90000
    raises(Z.ZipError, lambda: Z.create(t / "x.zip", [d], Z.Options(password="한글암호")))
    raises(Z.ZipError, lambda: Z.create(t / "x.zip", [d / "내역서.xlsx", t / "없음.txt"]))
    assert not (t / "x.zip").exists()
    clean(t)


def test_mac_names(t):
    craft_zip(t / "맥.zip", [(unicodedata.normalize("NFD", "현장사진/입면도.jpg").encode(), b"c")])
    a = Z.open_archive(t / "맥.zip")
    assert a.codepage == 65001 and [e.name for e in a.files] == ["현장사진/입면도.jpg"]
    Z.extract(a, t / "o2")
    assert tree(t / "o2") == ["현장사진/입면도.jpg"]  # 자소가 합쳐진 이름
    r = Z.convert(a, t / "고침.zip")
    with zipfile.ZipFile(r.paths[0]) as z:
        assert "현장사진/입면도.jpg" in z.namelist()


def test_korean_names(t):
    if not Z.WIN:
        return  # 949 글자 표는 윈도우용 7z 만 읽는다
    craft_zip(t / "옛한글.zip", [("도면/평면도.dwg".encode("cp949"), b"a"), ("도면/뷁.txt".encode("cp949"), b"b")])
    a = Z.open_archive(t / "옛한글.zip")
    assert a.codepage == 949 and [e.name for e in a.files] == ["도면/평면도.dwg", "도면/뷁.txt"], a.entries
    Z.extract(a, t / "o1", ["도면/평면도.dwg"])
    assert tree(t / "o1") == ["도면/평면도.dwg"]
    Z.remove(Z.open_archive(t / "옛한글.zip"), ["도면/뷁.txt"])
    assert [e.name for e in Z.open_archive(t / "옛한글.zip").files] == ["도면/평면도.dwg"]


def test_select_and_strip(t):
    d = project(t)
    a = Z.open_archive(Z.create(t / "a.7z", [d]).paths[0])
    Z.extract(a, t / "o", [f"{d.name}/도면/평면", f"{d.name}/@골뱅이 [대괄호].txt"], strip=d.name)
    assert tree(t / "o") == ["@골뱅이 [대괄호].txt", "도면/평면/1층 평면도.dwg"], tree(t / "o")


def test_conflicts(t):
    d = project(t)
    a = Z.open_archive(Z.create(t / "a.zip", [d / "내역서.xlsx", d / "도면"]).paths[0])
    o = t / "o"
    Z.extract(a, o)
    n = len(tree(o))
    seen = []
    os.chmod(o / "내역서.xlsx", 0o444)
    (o / "도면" / "a.dwl2").write_bytes(b"mine")
    r = Z.extract(a, o, ask=lambda c: seen.extend(c) or "skip")
    assert len(seen) == n and len(r.skipped) == n and (o / "도면/a.dwl2").read_bytes() == b"mine"
    Z.extract(a, o, ask=lambda c: "over")
    assert (o / "도면/a.dwl2").read_bytes() == b"x" and len(tree(o)) == n
    Z.extract(a, o, ask=lambda c: "both")
    assert len(tree(o)) == 2 * n and (o / "내역서 (2).xlsx").exists()
    raises(Z.Cancelled, lambda: Z.extract(a, o, ask=lambda c: None))
    assert len(tree(o)) == 2 * n
    clean(t)


def test_edit(t):
    d = project(t)
    p = Z.create(t / "a.zip", [d / "내역서.xlsx"], Z.Options(password="pw1")).paths[0]
    a = Z.open_archive(p, "pw1")
    assert not Z.add_files(a, [d / "도면"])
    a = Z.open_archive(p, "pw1")
    assert len(a.files) == 4 and all(e.encrypted for e in a.files), a.entries
    Z.remove(a, ["도면"])
    assert [e.name for e in Z.open_archive(p).files] == ["내역서.xlsx"]
    raises(Z.ZipError, lambda: Z.remove(Z.open_archive(p), ["내역서.xlsx"]))


def test_smart(t):
    d = project(t)
    one = Z.open_archive(Z.create(t / "하나.zip", [d]).paths[0])
    many = Z.open_archive(Z.create(t / "여럿.zip", [d / "내역서.xlsx", d / "도면"]).paths[0])
    assert Z.smart_dest(one) == t and Z.smart_dest(many) == t / "여럿"
    for n, s in (("a.tar.gz", "a"), ("a.part01.rar", "a"), ("b.vol1.egg", "b"), ("제1.2차 납품.zip", "제1.2차 납품")):
        assert Z.stem(Path(n)) == s, n
    assert Z.disguised("x/도면.pdf   .exe") and Z.disguised("a.hwp.scr") and not Z.disguised("a.v2.dwg")


def test_evil(t):
    with zipfile.ZipFile(t / "evil.zip", "w") as z:
        z.writestr("../../나감.txt", "x")
        z.writestr("ok.txt", "x")
        zi = zipfile.ZipInfo("링크")
        zi.create_system, zi.external_attr = 3, 0o120777 << 16
        z.writestr(zi, "/etc/passwd")
    try:
        Z.extract(Z.open_archive(t / "evil.zip"), t / "a" / "b" / "c")
    except Z.ZipError:
        pass
    assert not (t / "a" / "나감.txt").exists() and not (t / "나감.txt").exists()
    assert not [p for p in t.rglob("*") if p.is_symlink()]
    (t / "가짜.zip").write_bytes(b"hello world, not a zip")
    assert "압축 파일이 아니" in str(raises(Z.ZipError, lambda: Z.open_archive(t / "가짜.zip")))


def test_broken(t):
    d = project(t)
    p = Z.create(t / "a.zip", [d / "내역서.xlsx", d / "도면"], Z.Options(level=0)).paths[0]
    v = bytearray(p.read_bytes())
    i = v.find(b"abcabc")
    v[i + 500] ^= 0xFF
    p.write_bytes(v)
    a = Z.open_archive(p)
    assert Z.test(a) == ["내역서.xlsx"], Z.test(a)
    raises(Z.ZipError, lambda: Z.extract(a, t / "o"))
    assert not (t / "o").exists()
    r = Z.extract(a, t / "o", salvage=lambda bad: True)
    assert r.bad == ["내역서.xlsx"] and len(tree(t / "o")) == 3 and not (t / "o" / "내역서.xlsx").exists()


def test_tar(t):
    import tarfile
    d = project(t)
    with tarfile.open(t / "묶음.tar.gz", "w:gz") as z:
        z.add(d, d.name)
    tmp = t / "tmp"
    tmp.mkdir()
    a = Z.open_archive(t / "묶음.tar.gz", temp=tmp)
    assert a.kind == "TAR.GZ" and len(a.files) == 6 and Z.extract(a, t / "o").files == 6


def test_alz_egg(t):
    for name, n in (("normal.alz", 10), ("dir_tree.alz", 4), ("zip20.alz", 10), ("azo.egg", None), ("aes256.egg", 10),
                    ("solid.egg", 5), ("split_store.alz", None), ("split_store.vol1.egg", None)):
        a = Z.open_archive(DATA / name)
        assert a.kind == name[-3:].upper() and a.files and (n is None or len(a.files) == n), (name, a.entries)
        if a.encrypted:
            raises(Z.NeedPassword, lambda: Z.extract(a, t / name))
            a.password = "wrong"
            assert raises(Z.NeedPassword, lambda: Z.extract(a, t / name)).wrong
            assert not (t / name).exists()
            a.password = "test1234"  # 견본을 만든 곳에서 밝힌 시험용 암호
        r = Z.extract(a, t / name)
        assert r.files == len(a.files), name
        for e in a.files:
            assert (t / name / e.name).stat().st_size == e.size, (name, e)
        assert Z.test(a) == []
        assert a.split == ("split" in name)
    assert (t / "normal.alz" / "한글파일.txt").exists()
    a = Z.open_archive(DATA / "normal.alz")
    Z.extract(a, t / "고른", ["subdir"])
    assert tree(t / "고른") == ["subdir/inner.txt", "subdir/nested/deep.txt"]
    r = Z.convert(a, t / "바꿈.zip")
    assert sorted(e.name for e in Z.open_archive(r.paths[0]).files) == sorted(e.name for e in a.files)
    assert Z.open_archive(DATA / "split_store.a00").path.name == "split_store.alz"
    assert Z.open_archive(DATA / "split_store.vol2.egg").path.name == "split_store.vol1.egg"
    clean(t)


def test_rar(t):
    """견본은 libarchive 시험 자료(BSD). RAR4, RAR5, 나눠진 RAR5."""
    a = Z.open_archive(DATA / "rar4.rar")
    assert a.kind == "RAR" and not a.can_edit and "表だよ/ファイル" in [e.name for e in a.files]
    r = Z.extract(a, t / "4")
    assert r.files + r.links == 4 and not [p for p in (t / "4").rglob("*") if p.is_symlink()]  # 하나는 링크라 뺀다
    a = Z.open_archive(DATA / "rar5.rar")
    assert Z.extract(a, t / "5").files == 4 and (t / "5" / "test1.bin").stat().st_size == 4096
    a = Z.open_archive(DATA / "split5.part03.rar")
    assert a.path.name == "split5.part01.rar" and a.split and Z.stem(a.path) == "split5"
    Z.extract(a, t / "s")
    assert (t / "s" / a.files[0].name).stat().st_size == a.files[0].size and Z.test(a) == []
    r = Z.convert(Z.open_archive(DATA / "rar4.rar"), t / "바꿈.zip")
    assert len(Z.open_archive(r.paths[0]).files) >= 3


def test_stop(t):
    d = t / "큰것"
    d.mkdir()
    for i in range(6):
        (d / f"{i}.bin").write_bytes(os.urandom(12_000_000))
    parts = []
    job = Z.Job(lambda p, s: parts.append(p))
    threading.Timer(0.8, job.stop).start()
    raises(Z.Cancelled, lambda: Z.create(t / "a.7z", [d], Z.Options(fmt="7z", level=9), job))
    assert not (t / "a.7z").exists()
    for _ in range(20):
        if not [p for p in t.iterdir() if p.name.startswith(Z.STAGE_PREFIX)]:
            break
        time.sleep(0.1)
    clean(t)
    parts.clear()
    Z.create(t / "b.zip", [d], Z.Options(), Z.Job(lambda p, s: parts.append(p)))
    assert any(p and 0 < p <= 1 for p in parts), parts


def test_long_path(t):
    d = t
    for i in range(12):
        d = d / f"아주 길고 긴 폴더 이름 {i:02d} 도면 모음"
    os.makedirs(Z.long_path(d))
    with open(Z.long_path(d / "끝.txt"), "w") as f:
        f.write("ok")
    p = Z.create(t / "긴.zip", [t / "아주 길고 긴 폴더 이름 00 도면 모음"]).paths[0]
    Z.extract(Z.open_archive(p), t / "푼 곳")
    assert os.path.isfile(Z.long_path(t / "푼 곳" / d.relative_to(t) / "끝.txt"))
    clean(t / "긴.zip")


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and (len(sys.argv) < 2 or name in sys.argv[1:]):
            t = Path(tempfile.mkdtemp(prefix="bziptest_"))
            try:
                fn(t)
                print("ok  ", name)
            except Exception:  # noqa: BLE001
                failed += 1
                print("FAIL", name)
                traceback.print_exc()
            finally:
                shutil.rmtree(Z.long_path(t), ignore_errors=True)
    print("모두 통과" if not failed else f"{failed}개 실패")
    sys.exit(bool(failed))
