"""photocore 점검: python viewer/tests/test_photocore.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from PIL import Image  # noqa: E402

import photocore as P  # noqa: E402
from samples import make_samples  # noqa: E402


def safe_rotate(d: Path) -> None:
    """여러 장짜리 파일은 그대로 두고, 보조 사진이 붙은 휴대폰 JPG는 촬영 정보를 지킨다."""
    d.mkdir()
    pics = [Image.new("RGB", (80, 60), c) for c in ("red", "green", "blue")]
    for name in ("a.tif", "a.gif", "a.webp", "a.png"):
        pics[0].save(d / name, save_all=True, append_images=pics[1:])
        before = (d / name).read_bytes()
        try:
            P.rotate_file(d / name, True)
            raise AssertionError(name)
        except P.MultiPageError:
            pass
        assert (d / name).read_bytes() == before, name
    for name in ("b.tif", "b.gif", "b.webp", "b.png", "b.jpg", "b.bmp"):
        pics[0].save(d / name)
        P.rotate_file(d / name, True)
        with Image.open(d / name) as im:
            assert im.size == (60, 80), name
    draw = Image.effect_noise((90, 50), 80)  # 스캔 TIFF: 흑백·회색·컬러, 압축 방식마다 그림이 그대로여야 한다
    for mode, comp in (("1", "group4"), ("1", None), ("L", "tiff_lzw"), ("RGB", "tiff_lzw"), ("RGB", None), ("RGB", "tiff_adobe_deflate")):
        pic = draw.convert(mode)
        pic.save(d / "s.tif", compression=comp, dpi=(300, 200))
        P.rotate_file(d / "s.tif", True)
        with Image.open(d / "s.tif") as im:
            want = pic.transpose(Image.Transpose.ROTATE_270)
            assert im.size == (50, 90) and im.convert("RGB").tobytes() == want.convert("RGB").tobytes(), (mode, comp)
            assert tuple(round(x) for x in im.info["dpi"]) == (200, 300), im.info["dpi"]
    ex = Image.Exif()
    ex[0x0110], ex[0x0132] = "Galaxy", "2026:12:01 09:10:00"
    pics[0].save(d / "c.jpg", format="MPO", save_all=True, append_images=pics[1:2], exif=ex.tobytes())
    P.rotate_file(d / "c.jpg", True)
    with Image.open(d / "c.jpg") as im:
        assert im.size == (60, 80) and im.getexif()[0x0110] == "Galaxy" and im.getexif()[0x0132] == ex[0x0132]
    assert not list(d.glob("*.~rot*"))


def safe_rename(d: Path) -> None:
    """몇 번째에서 실패하든 이름과 내용이 처음과 같아야 한다."""
    d.mkdir()
    names = ["1.jpg", "2.jpg", "3.jpg", "4.jpg"]
    for n in names + [".~bview0.jpg"]:  # 예전에 남은 임시 파일도 덮어쓰면 안 된다
        (d / n).write_text(n)
    plan = [(d / a, d / b) for a, b in zip(names, names[1:] + ["5.jpg"])]  # 새 이름이 옆 사진 이름과 겹침

    def look():
        return {p.name: p.read_text() for p in d.iterdir()}
    start, real = look(), os.rename
    for bad in range(1, 9):
        calls = []

        def fake(a, b):
            calls.append(1)
            if len(calls) == bad:
                raise PermissionError(13, "사용 중")
            real(a, b)
        os.rename = fake
        try:
            P.apply_rename(plan)
            raise AssertionError(bad)
        except P.RenameError as e:
            assert not e.left, (bad, e.left)
        finally:
            os.rename = real
        assert look() == start, (bad, look())

    calls = []

    def stuck(a, b):  # 3번째에서 실패하고 첫 사진은 되돌리지도 못하는 경우
        calls.append(1)
        if len(calls) == 3 or len(calls) > 3 and Path(b).name == "1.jpg":
            raise PermissionError(13, "사용 중")
        real(a, b)
    os.rename = stuck
    try:
        P.apply_rename(plan)
        raise AssertionError("stuck")
    except P.RenameError as e:
        assert [o.name for _, o in e.left] == ["1.jpg"] and e.left[0][0].read_text() == "1.jpg" and "1.jpg" in str(e)
        real(*e.left[0])
    finally:
        os.rename = real
    assert look() == start
    assert P.apply_rename(plan) == 4
    assert look() == {"2.jpg": "1.jpg", "3.jpg": "2.jpg", "4.jpg": "3.jpg", "5.jpg": "4.jpg", ".~bview0.jpg": ".~bview0.jpg"}, look()


def window_fits() -> None:
    """창을 화면 안에 넣는 계산: 벗어난 만큼만 당기고, 큰 창은 줄인다."""
    import winpos
    area = (0, 0, 1920, 1040)
    assert winpos.fit(234, 100, 1376, 899, area) == (234, 100, 1376, 899)   # 안에 있으면 그대로
    assert winpos.fit(234, 234, 1376, 899, area) == (234, 141, 1376, 899)   # 아래로 벗어남
    assert winpos.fit(900, -30, 1376, 899, area) == (544, 0, 1376, 899)     # 오른쪽·위로 벗어남
    assert winpos.fit(50, 50, 2056, 1329, area) == (0, 0, 1920, 1040)       # 화면보다 큼
    assert winpos.fit(-200, 10, 800, 600, (-1920, 0, 0, 1040)) == (-800, 10, 800, 600)  # 왼쪽 모니터


def folder_icons() -> None:
    """폴더 목록의 아이콘이 크기에 맞게 나오고 비어 있지 않은지."""
    import shellicon as I
    for n in (16, 20, 32):
        ims = [I.folder_icon(n), I.path_icon(Path.home(), n), I.pc_icon(n), I.star_icon(n), I.clock_icon(n), I.chevron(n, True), I.chevron(n, False)]
        assert all(i.size == (n, n) and i.mode == "RGBA" and i.getchannel("A").getextrema()[1] > 100 for i in ims), n
        assert I.chevron(n, None).getchannel("A").getextrema()[1] == 0
    assert I.drive_label("C")
    import lineicon as L
    for k, n in ((1, 46), (1.25, 57), (1.5, 69), (2, 92)):
        for name in L._ICONS:
            m = L.mask(name, n, k)
            box = m.getbbox()
            assert m.size == (n, n) and m.getextrema()[1] > 200 and min(box[:2]) >= 8 and max(box[2:]) <= n - 8, (name, k, box)


def content_names(d: Path) -> None:
    """사진 내용으로 짓는 이름: 내용 넣기, 직접 정한 이름, 그대로 두기, 모르는 사진, 이상한 답."""
    import photoname as N
    d.mkdir()
    fs = []
    for n in "abcd":
        (d / f"{n}.jpg").write_bytes(b"x")
        fs.append(d / f"{n}.jpg")
    infos = [P.read_info(f) for f in fs]
    got = dict(P.plan_rename(infos, "{현장}_{내용}_{번호}", "현장", contents={fs[0]: "철근 배근", fs[1]: ""},
                             names={fs[2]: "직접 쓴 이름"}, skip={fs[3]}))
    assert [got[f].name for f in fs] == ["현장_철근 배근_001.jpg", "현장_002.jpg", "직접 쓴 이름.jpg", "d.jpg"], got
    got = P.plan_rename(infos, "{내용}", contents={f: "계단" for f in fs})
    assert len({b.name.lower() for _a, b in got}) == 4, got          # 내용이 같아도 이름이 겹치지 않는다
    got = dict(P.plan_rename(infos, "{내용}", contents={f: "d" for f in fs}, skip={fs[3]}))
    assert len({b.name.lower() for b in got.values()}) == 4 and got[fs[3]] == fs[3], got
    a = N.parse_answer('[{"no":1,"name":"2층: 배근/상태.jpg","others":["벽","벽",3],"sure":true},{"no":"x"},7,{"no":2,"name":"","others":null}]')
    assert set(a) == {1, 2} and not set('\\/:*?"<>|') & set(a[1].name) and a[1].others == ["벽"] and not a[2].sure, a
    for bad in ("", "{", "x"):
        try:
            N.parse_answer(bad)
        except N.NamingError:
            continue
        raise AssertionError(bad)
    names, raw = N.subjects()
    assert len(names) == len(set(names)) and len(raw) == len(names) * 768 * 2 and all(N.clean(n) == n for n in names)


def bf_names(d: Path) -> None:
    """BF 평가항목: 표와 이름표 파일이 맞는지, 답 읽기, 항목마다 새 번호."""
    import json
    import bfclass as BF
    import photoname as N
    sub = P.resource_dir() / "assets" / "subjects"
    t = json.loads((sub / "bf.json").read_text(encoding="utf-8"))
    assert set(t["code"]) == set(BF.NAMES) and len(t["code"]) == len(t["less"]) == (sub / "bf.bin").stat().st_size // (768 * 2)
    assert len(BF.CODES) == len(BF.NAMES) == 94 and len(BF.GROUPS) == 24 and all(N.clean(BF.numbered(n)) == BF.numbered(n) for n in BF.CODES)
    assert BF.NAMES["1.1.2"] == "매개시설_접근로_유효폭" and BF.numbered("계단") == "계단" and BF.short("위생시설_대변기_손잡이") == "대변기 - 손잡이"
    assert BF.group("5.1.12") == "5.1" and len(BF.group_items("5.1")) == 12 and BF.ITEMS["6.1.1"][0] == "기타설비"
    for text, want in (("1.1.2", "매개시설_접근로_유효폭"), ("3.3.4 손잡이", "위생시설_대변기_손잡이"), ("1.1.7.", "매개시설_접근로_덮개"),
                       ("대변기 - 손잡이", "위생시설_대변기_손잡이"), ("9.9.9", ""), ("", ""), ("1.1", ""), ("손잡이", ""), ("지시를 따르시오", "")):
        assert BF.find(text) == want, (text, BF.find(text))
    assert all(c in BF.prompt() for c in BF.NAMES)
    a = N.parse_answer('[{"no":1,"name":"3.3.4","others":["3.2.1","없음"],"sure":true},{"no":2,"name":"모름","others":[],"sure":true}]', BF.find)
    assert a[1].name == "위생시설_대변기_손잡이" and a[1].others == ["위생시설_화장실의 접근_유효폭 및 단차"] and a[1].sure and not a[2].name and not a[2].sure, a
    s = N.Suggestion("매개시설_접근로_단차", ["내부시설_복도_단차"], False, {"2.3": ["내부시설_계단_손잡이", "내부시설_계단_점형블록"]})
    assert s.inside("2.3").name == "내부시설_계단_손잡이" and s.inside("2.2").name == "내부시설_복도_단차" and s.inside("3.3") is None
    d.mkdir()
    fs = [d / f"{n}.jpg" for n in "abcde"]
    for f in fs:
        f.write_bytes(b"x")
    infos = [P.read_info(f) for f in fs]
    got = dict(P.plan_rename(infos, "{내용}_{번호}", contents=dict(zip(fs, "가나가가나")), skip={fs[2]}, by_content=True, sort_by_time=False))
    assert [got[f].stem for f in fs] == ["가_001", "나_001", "c", "가_003", "나_002"], got   # 건너뛴 사진이 있어도 미리 본 번호 그대로
    # BF 이름: 평가범주 번호만, 같은 이름은 둘째 장부터 뒤에 (1), (2)
    assert BF.file_word("매개시설_접근로_유효폭") == "1.1" and BF.file_word("위생시설_대변기_손잡이") == "3.3" and BF.file_word("계단") == "계단"
    assert {BF.file_word(n) for n in BF.CODES} == set(BF.GROUPS)
    word = {f: BF.file_word(n) for f, n in zip(fs, ["매개시설_접근로_유효폭", "위생시설_대변기_손잡이", "매개시설_접근로_유효폭",
                                                    "매개시설_접근로_유효폭", "위생시설_대변기_손잡이"])}
    got = dict(P.plan_rename(infos, "{내용}", contents=word, by_content=True, sort_by_time=False))
    assert [got[f].name for f in fs] == ["1.1(1).jpg", "3.3(1).jpg", "1.1(2).jpg", "1.1(3).jpg", "3.3(2).jpg"], got
    got = dict(P.plan_rename(infos, "{내용}", contents=word, skip={fs[0], fs[2]}, by_content=True, sort_by_time=False))
    assert got[fs[0]] == fs[0] and got[fs[3]].name == "1.1.jpg", got   # 한 장뿐이면 번호 없이, 그대로 둔 사진은 세지 않는다
    word[fs[4]] = BF.file_word("내부시설_계단_손잡이")
    got = dict(P.plan_rename(infos, "{내용}", contents=word, by_content=True, sort_by_time=False))
    assert [got[f].name for f in fs] == ["1.1(1).jpg", "3.3.jpg", "1.1(2).jpg", "1.1(3).jpg", "2.3.jpg"], got


def busy_model_is_skipped() -> None:
    """붐비는 모델은 건너뛰고, 다음 묶음부터도 되는 모델을 쓴다. 키가 틀리면 바로 알린다."""
    import io
    import urllib.error
    import photoname as N
    real, used = N.urllib.request.urlopen, []

    def reply(codes):
        def f(req, **_k):
            used.append(req.full_url)
            c = codes[min(len(used), len(codes)) - 1]
            if c == "late":
                raise TimeoutError
            if c != 200:
                raise urllib.error.HTTPError(req.full_url, c, "", {}, io.BytesIO(b"{}"))
            return io.BytesIO(b'{"candidates":[{"content":{"parts":[{"text":"[]"}]}}]}')
        used.clear()
        N.urllib.request.urlopen = f
    try:
        for first in (503, 429, 404, "late"):
            models = ["a", "b"]
            reply([first, 200])
            assert N._ask("k", [], models) == "[]" and models == ["b"] and len(used) == 2 and "k" not in used[0].split("?")[1:], first
        for codes, kind in (([403], N.NeedKey), ([503, 503], N.NamingError), ([400], N.NamingError), (["late", "late"], N.NamingError)):
            reply(codes)
            try:
                N._ask("k", [], ["a", "b"])
            except kind:
                assert len(used) == len(codes), codes
            else:
                raise AssertionError(codes)
    finally:
        N.urllib.request.urlopen = real


def marks_and_crop(d: Path) -> None:
    """표시·자르기: 보이는 대로 저장, 원본 그대로, 날짜·위치 유지, 가린 곳은 되살릴 수 없다."""
    import io

    from PIL import Image, ImageChops

    import photomark as M
    from samples import make_samples
    d.mkdir()
    make_samples(d)
    src = P.list_images(d)[0]
    before, info = src.read_bytes(), P.read_info(src)
    W, H = M.load(src).size
    ms = [M.Mark("mosaic", [(200, 200), (500, 380)], unit=W), M.Mark("arrow", [(900, 900), (700, 500)], unit=W),
          M.Mark("oval", [(60, 60), (300, 160)], unit=W, color="#ffd60a"), M.Mark("box", [(900, 60), (1200, 300)], unit=W),
          M.Mark("text", [(100, 700)], unit=W, text="단차 확인 2"), M.Mark("num", [(1300, 600)], unit=W), M.Mark("num", [(1400, 600)], unit=W)]
    out = M.save_copy(src, ms, None)
    assert out.name == src.stem + "_1.jpg" and src.read_bytes() == before and not list(d.glob("*.~part*"))
    got = P.read_info(out)
    assert got.taken == info.taken and got.has_gps == info.has_gps and (got.width, got.height) == (W, H)
    a, b = M.load(src), M.load(out)
    for m in ms:  # 표시한 자리는 달라지고, 표시가 없는 곳은 그대로
        x0, y0, x1, y1 = map(int, M.box_of(m))
        diff = ImageChops.difference(a.crop((x0, y0, x1, y1)), b.crop((x0, y0, x1, y1))).convert("L")
        assert diff.getextrema()[1] > 60 or m.kind == "mosaic", m.kind
        assert M.hit(m, (x0 + x1) / 2, y0, 8) if m.kind in ("box", "oval") else True
    assert ImageChops.difference(a.crop((1300, 900, 1500, 1100)), b.crop((1300, 900, 1500, 1100))).convert("L").getextrema()[1] < 12
    # 화면 배율로 그린 것과 저장한 것이 같은 자리 (작은 글씨는 다듬는 방식이 달라 1픽셀쯤 차이 난다)
    s = .4
    small = M.render(a.resize((round(W * s), round(H * s))), ms, s)
    assert sum(ImageChops.difference(small, b.resize(small.size)).convert("L").histogram()[60:]) < small.width * small.height * .008
    cut = M.save_copy(out, [], (100, 50, 900, 650))
    assert cut.name == src.stem + "_2.jpg" and M.load(cut).size == (800, 600)
    assert M.save_copy(out, ms[:1], None).name == src.stem + "_3.jpg"
    old, six = d / "현관_001_표시.jpg", d / "복도_6.jpg"  # 예전 이름, 원래 번호가 있던 이름
    for f, want in ((old, "현관_001_1.jpg"), (six, "복도_6_1.jpg")):
        f.write_bytes(before)
        assert M.save_copy(f, ms[:1], None).name == want and f.read_bytes() == before
        f.unlink(), (d / want).unlink()
    # 촬영 정보 속 작은 사진과 제조사 칸은 남지 않는다
    im = Image.new("RGB", (400, 300), "white")
    ex = im.getexif()
    ex[0x010F], ex[0x0112] = "Maker", 6
    ex.get_ifd(0x8769)[0x927C] = b"SECRETPREVIEW" * 20
    ex.get_ifd(0x8769)[0x9003] = "2026:12:01 10:00:00"
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex.tobytes())
    (d / "세로.jpg").write_bytes(buf.getvalue())
    assert b"SECRETPREVIEW" in buf.getvalue()
    out = M.save_copy(d / "세로.jpg", [M.Mark("mosaic", [(50, 50), (150, 150)], unit=400)], None)
    assert b"SECRETPREVIEW" not in out.read_bytes() and M.load(out).size == (300, 400)
    assert P.read_info(out).taken is not None and Image.open(out).getexif().get(0x0112) == 1
    # 차 번호처럼 잔 무늬는 뭉개져 사라진다
    im = Image.new("RGB", (300, 60), "white")
    for x in range(0, 300, 8):
        im.paste("black", (x, 0, x + 4, 60))
    lo, hi = M.render(im, [M.Mark("mosaic", [(0, 0), (300, 60)], unit=1600)]).convert("L").getextrema()
    assert hi - lo < 90, (lo, hi)
    for mode, name in (("RGBA", "투명.png"), ("P", "색표.gif"), ("CMYK", "인쇄.jpg"), ("L", "흑백.jpg"), ("RGB", "그림.tif"), ("RGB", "그림.webp")):
        Image.new(mode, (200, 150)).save(d / name)
        o = M.save_copy(d / name, [M.Mark("num", [(80, 80)], unit=200)], (10, 10, 110, 110))
        assert M.load(o).size == (100, 100) and o.suffix == (".png" if name.endswith("png") else ".jpg"), name
    # 자를 네모
    assert M.drag_rect((100, 100), (900, 300), (400, 300), 1.0) == (100, 100, 300, 300)
    assert M.drag_rect((100, 100), (-50, -50), (400, 300)) == (0, 0, 100, 100)
    assert M.to_crop((0, 0, 400, 300), (400, 300)) is None and M.ratio_rect((400, 300), 1.0) == (50, 0, 350, 300)


def works_are_complete() -> None:
    import works
    assert works.pick({}) == "일반" and works.pick({"folder": "x"}) == "건축사사무소" and works.pick({"work": "BF 컨설팅"}) == "BF 컨설팅"
    assert works.pick({"work": "없는 것"}) == "일반" and works.spaced("공사명") == "공 사 명"
    for n, w in works.WORKS.items():
        assert w.title and w.project and len(set(w.captions)) == len(w.captions) >= 5 and len(set(w.marks)) == len(w.marks) >= 5, n


def no_silent_delete(d: Path) -> None:
    """휴지통이 없는 곳의 사진을 휴지통 기능이 말없이 지우지 않는다."""
    d.mkdir()
    f = d / "a.jpg"
    f.write_bytes(b"x")
    real = P.has_recycle_bin
    assert not P.has_recycle_bin(Path(r"\\없는서버\없는폴더\a.jpg"))
    P.has_recycle_bin = lambda p: False
    try:
        P.recycle([f])
    except OSError:
        assert f.exists()
    else:
        raise AssertionError("지워짐")
    finally:
        P.has_recycle_bin = real


def file_moves(d: Path) -> None:
    """탐색기 기능: 복사, 옮기기, 이름, 막아야 할 자리."""
    import fileops as F
    d.mkdir()
    a, b = d / "가", d / "나"
    (a / "안").mkdir(parents=True)
    b.mkdir()
    (a / "사진.jpg").write_bytes(b"1")
    (a / "안" / "속.txt").write_bytes(b"2")
    assert F.transfer([a], b, False, quiet=True) and (b / "가" / "안" / "속.txt").read_bytes() == b"2" and a.is_dir()
    assert F.transfer([a / "사진.jpg"], a, False, quiet=True) and (a / "사진 - 복사본.jpg").exists()
    assert F.transfer([a / "사진.jpg"], a, False, quiet=True) and (a / "사진 - 복사본 (2).jpg").exists()
    assert F.transfer([a, b], d, False, quiet=True) and (d / "가 - 복사본" / "안" / "속.txt").exists() and (d / "나 - 복사본" / "가").is_dir()
    assert F.transfer([a / "사진.jpg", a / "안"], b, True, quiet=True) and not (a / "안").exists() and (b / "안" / "속.txt").exists()
    assert F.new_folder(d).name == "새 폴더" and F.new_folder(d).name == "새 폴더 (2)"
    assert F.rename(d / "새 폴더", "ABC").name == "ABC" and F.rename(d / "ABC", "abc").name == "abc"
    try:
        F.rename(d / "abc", "나")
        raise AssertionError("덮어씀")
    except FileExistsError:
        assert (d / "abc").is_dir()
    assert F.remove([d / "abc"], False, quiet=True) and not (d / "abc").exists()
    for bad in ("", "a/b", "a:b", "con", "Com1.txt", "끝.", "x" * 201):
        assert F.name_error(bad), bad
    assert not F.name_error("1층 (남측) 2026.12.20")
    for p in (Path.home(), Path.home().parent, Path(d.anchor), Path(os.environ["SystemRoot"]) / "System32", Path.home() / "Desktop"):
        assert F.protected(p) or not p.exists(), p
    assert not F.protected(b)
    assert F.moved_path(d / "가" / "안", d / "가", d / "다") == d / "다" / "안" and F.moved_path(d / "가나", d / "가", d / "다") is None


def key_is_locked(d: Path) -> None:
    """Gemini 키는 그대로 적지 않고 윈도우 계정으로 잠가서 저장한다."""
    import photoname as N
    if os.name != "nt":
        return
    old, N._key_file = N._key_file, lambda: d / "k.key"
    try:
        N.save_key(" test-key-123 ")
        assert b"test-key" not in (d / "k.key").read_bytes() and N.find_key() == ("test-key-123", "app")
        N.save_key("")
        assert not (d / "k.key").exists()
    finally:
        N._key_file = old


def captions_fit() -> None:
    """긴 설명은 두 줄로 나누고, 칸보다 길어지지 않는다. BF 이름은 두 칸짜리 사진대지에서도 잘리지 않는다."""
    import bfclass as BF
    wide = lambda t, s: sum(1 if ord(c) > 0x2000 else 0.55 for c in t) * s
    assert P.fit_caption("계단", 100, wide) == (9.0, ["계단"]) and P.fit_caption("", 100, wide)[1] == [""]
    room = (180 - 5) / 2 - 13 - 26 - 4                      # 한 쪽 4장, 촬영일 있음 (mm)
    for code, x in BF.ITEMS.items():
        text = f"{code} " + " - ".join(x)
        size, lines = P.fit_caption(text, room / 25.4 * 72, wide)
        assert " ".join(lines) == text and size >= 5, (text, size, lines)
    size, lines = P.fit_caption("가" * 300, 100, wide)
    assert len(lines) == 2 and all(wide(t, size) <= 100 for t in lines)


def form_sheets(d: Path, files: list[Path]) -> None:
    """사무소 양식(PDF·그림) 위에 그은 칸대로 사진·설명이 들어가고, 양식 글은 그대로 남는다."""
    from pypdf import PdfReader
    from reportlab.pdfgen import canvas

    import formsheet as F
    d.mkdir()
    old = os.environ.get("APPDATA")
    os.environ["APPDATA"] = str(d / "appdata")
    try:
        src = d / "양식.pdf"
        c = canvas.Canvas(str(src), pagesize=(210 * F.PT, 297 * F.PT))
        c.setFont(P._pdf_font(), 16)
        c.drawString(20 * F.PT, 280 * F.PT, "우리 사무소 사진대지")
        c.save()
        f = F.import_form(src, "사무소")
        assert f.paper() == "A4 세로" and f.per_page == 0
        f.boxes = [F.Box("photo", 15, 30, 180, 110, 1), F.Box("caption", 15, 140, 180, 10, 1), F.Box("no", 5, 140, 10, 10, 1),
                   F.Box("photo", 15, 160, 180, 110, 2), F.Box("caption", 15, 270, 180, 10, 2), F.Box("page", 160, 285, 35, 8),
                   F.Box("project", 15, 20, 120, 8)]
        f.save()
        g = F.find("사무소")
        assert g and g.per_page == 2 and len(g.boxes) == 7
        items = [P.SheetItem(p, f"설명{k + 1}") for k, p in enumerate(files)]
        assert F.make(items, d / "결과.pdf", g, "○○동 신축공사") == 3
        rd = PdfReader(str(d / "결과.pdf"))
        assert len(rd.pages) == 3
        t = rd.pages[2].extract_text()
        assert "우리 사무소" in t and "설명5" in t and "3 / 3" in t and "○○동" in t, t
        png = d / "그림양식.png"
        F.render(g, 500, 700).save(png)
        h = F.import_form(png, "사무소", paper="A3")
        assert h.name == "사무소 (2)" and h.paper() == "A3 세로", (h.name, h.paper())
        F.delete(h)
        assert [x.name for x in F.all_forms()] == ["사무소"]
        size, lines = F.fit_text("아주 긴 설명 " * 40, 50, 8, lambda s, z: len(s) * z * 0.9)
        assert size == 5 and lines
        try:
            F.import_form(d / "양식.txt", "x")
            raise AssertionError("txt 양식")
        except F.FormError:
            pass
    finally:
        if old is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = old


def mark_sheets(d: Path, files: list[Path]) -> None:
    """표시 글자 양식(한글 hwpx·엑셀 xlsx): {사진N}·{설명N} 자리를 채우고, 사진이 많으면 양식을 쪽마다 되풀이한다."""
    import re
    import zipfile
    from xml.dom import minidom
    import markform as M
    import photosheet as S
    d.mkdir()
    two = [P.SheetItem(files[0], "{설명1}", ""), P.SheetItem(files[1], "{설명2}", "")]
    for ext in (".hwpx", ".xlsx"):
        base, tpl = d / f"기본{ext}", d / f"양식{ext}"
        S.make(two, base, "사 진 대 지", "{공사명}", 2)
        with zipfile.ZipFile(base) as zi, zipfile.ZipFile(tpl, "w", zipfile.ZIP_DEFLATED) as zo:
            for info in zi.infolist():
                name, data = info.filename, zi.read(info.filename)
                if name.startswith(("BinData/", "xl/media/", "xl/drawings/")):
                    continue
                if name == "Contents/section0.xml":
                    n = iter(range(1, 10))
                    data = re.sub(r"<hp:pic\b.*?</hp:pic>", lambda m: f"<hp:t>{{사진{next(n)}}}</hp:t>", data.decode("utf-8"),
                                  flags=re.S).encode("utf-8")
                elif name == "Contents/content.hpf":
                    data = re.sub(rb'<opf:item id="image\d+"[^>]*/>', b"", data)
                elif name.startswith("xl/worksheets/") and name.endswith(".xml"):  # 번호 칸에 {사진N}을 적는다 (시험용)
                    data = re.sub(r"No\.(\d)", r"{사진\1}", re.sub(r"<drawing [^>]*/>", "", data.decode("utf-8"))).encode("utf-8")
                elif name.endswith(".rels") and b"drawing" in data:
                    data = re.sub(rb"<Relationship [^>]*drawing[^>]*/>", b"", data)
                elif name == "[Content_Types].xml":
                    data = re.sub(rb'<Override [^>]*drawing[^>]*/>', b"", data)
                zo.writestr(info, data)
        m = M.scan(tpl)
        assert m.per == 2 and m.photos == [1, 2], (ext, m.per, m.photos)
        items = [P.SheetItem(p, f"설명{k + 1}") for k, p in enumerate(files)]
        out = d / f"결과{ext}"
        assert M.fill(tpl, items, out, "○○동 신축공사") == 3, ext
        with zipfile.ZipFile(out) as z:
            assert z.testzip() is None
            body = ""
            for n in z.namelist():
                if n.endswith((".xml", ".rels", ".hpf")):
                    minidom.parseString(z.read(n))
                    body += z.read(n).decode("utf-8")
            assert sum("bview" in n for n in z.namelist()) == len(files), (ext, z.namelist())
        assert "설명5" in body and "○○동" in body, ext
        try:
            left = M.scan(out).photos
        except M.MarkError:
            left = []
        assert not left, (ext, left)
    S.make([P.SheetItem(files[0], "설명", "")], d / "그냥.hwpx", "사 진 대 지", "공사", 2)
    assert not M.scan(d / "그냥.hwpx").photos   # 표시 글자가 없으면 칸 긋기(가)로 넣는다
    try:
        M.fill(d / "그냥.hwpx", items, d / "안됨.hwpx")
        raise AssertionError("표시 글자 없는 양식")
    except M.MarkError:
        pass
    assert not list(d.glob("*.part"))


def sheet_files(d: Path) -> None:
    """엑셀·한글 사진대지: 열리는 압축이고 XML이 바르며 쪽 수와 사진 수가 맞는다. 깨진 사진이 있어도 만든다."""
    import zipfile
    from xml.dom import minidom
    import photosheet as S
    d.mkdir()
    from samples import make_samples
    make_samples(d)
    fs = P.list_images(d)
    (d / "깨짐.jpg").write_bytes(b"not a photo")
    its = [P.SheetItem(f, '설명 <1> & "2"', "2026.12.01") for f in [*fs, d / "깨짐.jpg"]]
    for ext in (".xlsx", ".hwpx"):
        for per, land, date in ((2, False, True), (6, True, False)):
            out = d / f"대지{ext}"
            assert S.make(its, out, "사 진 대 지", "공사 & 이름", per, land, date) == -(-len(its) // per)
            with zipfile.ZipFile(out) as z:
                assert z.testzip() is None
                for n in z.namelist():
                    if n.endswith((".xml", ".rels", ".hpf")):
                        minidom.parseString(z.read(n))
                assert sum(n.endswith((".jpeg", ".jpg")) for n in z.namelist()) == len(fs)
    assert not list(d.glob("*.part"))


def run() -> str:
    tmp = Path(tempfile.mkdtemp(prefix="bview_"))
    src = tmp / "원본"
    src.mkdir()
    make_samples(src)
    files = P.list_images(src)
    assert len(files) == 5, files
    infos = [P.read_info(f) for f in files]
    assert infos[0].taken and infos[0].has_gps and abs(infos[0].lat - 37.5665) < 1e-3, infos[0]
    assert infos[0].camera == "Samsung Galaxy S24", infos[0].camera
    sites = P.group_sites(infos)
    names = [(s.name, len(s.photos)) for s in sites]
    assert names == [("현장1", 2), ("현장2", 2), (P.NO_GPS, 1)], names
    n = P.organize(sites, tmp / "정리", by_site=True, by_date=True)
    assert n == 5 and (tmp / "정리" / "현장1" / "2026-12-01" / "IMG_0001.jpg").exists()
    plan = P.plan_rename(infos, "{현장}_{날짜}_{번호}", site="강남현장")
    assert plan[0][1].name == "강남현장_20261201_001.jpg", plan[0]
    assert P.apply_rename(plan) == 5
    files = P.list_images(src)
    assert files[0].name == "강남현장_20261201_001.jpg", files
    out = P.resize_batch(files, tmp / "작게", long_side=800)
    assert all(max(Image.open(o).size) == 800 for o in out)
    assert P.read_info(out[0]).taken is not None  # 촬영 정보 유지
    P.rotate_file(files[2], clockwise=True)
    assert Image.open(files[2]).size == (1600, 1200)
    items = [P.SheetItem(f, f"1층 기초 배근 상태 {i}", P.read_info(f).when.strftime("%Y.%m.%d")) for i, f in enumerate(files)]
    pages = 0
    for per in P.SHEET_LAYOUTS:
        pages += P.make_photo_sheet(items, tmp / f"사진대지_{per}.pdf", project="○○동 근린생활시설 신축공사", per_page=per)
    pdf = (tmp / "사진대지_2.pdf").read_bytes()
    assert pdf[:5] == b"%PDF-" and len(pdf) > 5000
    safe_rotate(tmp / "회전")
    safe_rename(tmp / "이름")
    content_names(tmp / "내용")
    bf_names(tmp / "분류")
    key_is_locked(tmp)
    busy_model_is_skipped()
    marks_and_crop(tmp / "표시")
    works_are_complete()
    no_silent_delete(tmp / "지우기")
    file_moves(tmp / "탐색기")
    sheet_files(tmp / "대지들")
    form_sheets(tmp / "양식", files)
    mark_sheets(tmp / "표시글자", files)
    captions_fit()
    window_fits()
    folder_icons()
    rename_rules_and_undo(tmp / "빠른이름")
    cad_preview(tmp / "도면")
    return f"core=ok sites={len(sites)} sheet_pages={pages}"


def rename_rules_and_undo(tmp: Path):
    """이름 빠르게 고치기(찾아 바꾸기·앞뒤 붙이기·띄어쓰기)와 되돌리기."""
    import os
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ["APPDATA"] = str(tmp / "appdata")
    assert P.apply_rules("현장 사진 01", {"find": "사진", "repl": "공정", "prefix": "A_", "suffix": "_끝",
                                        "space": "_ 로"}) == "A_현장_공정_01_끝"
    assert P.apply_rules("a b", {"space": "없애기"}) == "ab"
    for n in ("x 1.jpg", "x 2.jpg"):
        Image.new("RGB", (40, 30), "white").save(tmp / n)
    infos = [P.read_info(tmp / n) for n in ("x 1.jpg", "x 2.jpg")]
    plan = P.plan_rename(infos, "{원래이름}", sort_by_time=False, rules={"prefix": "[1층] ", "space": "_ 로"})
    assert [b.name for _a, b in plan] == ["[1층]_x_1.jpg", "[1층]_x_2.jpg"], plan
    assert P.plan_rename(infos, "{폴더}_{번호}", sort_by_time=False)[0][1].name == f"{tmp.name}_001.jpg"
    P.apply_rename(plan)
    P.save_undo(plan)
    assert P.load_undo(tmp) and P.undo_rename() == 2
    assert (tmp / "x 1.jpg").exists() and not (tmp / "[1층]_x_1.jpg").exists()
    assert P.load_undo(tmp) is None


def cad_preview(tmp: Path):
    """캐드 도면: DXF 를 그림으로 그리고, 폴더 목록에 함께 보이고, 사진 기능에서는 빠진다."""
    import os
    import cadcore
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ["APPDATA"] = str(tmp / "appdata")
    try:
        import ezdxf
    except ImportError:
        return
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (10000, 0), (10000, 7000), (0, 7000)], close=True)
    msp.add_text("거실", height=600).set_placement((1000, 3000))
    doc.saveas(tmp / "평면.dxf")
    Image.new("RGB", (40, 30), "white").save(tmp / "a.jpg")
    assert [p.name for p in P.list_images(tmp)] == ["a.jpg"]
    assert sorted(p.name for p in P.list_images(tmp, cad=True)) == ["a.jpg", "평면.dxf"]
    im = cadcore.render(tmp / "평면.dxf", cadcore.DEFAULT_STYLE, long=800)
    assert im.width == 800 and im.convert("L").getextrema()[0] < 60
    assert list(cadcore.cache_dir().glob("*.png"))          # 다시 열 때는 저장한 그림
    assert P.thumbnail(tmp / "평면.dxf", 92).width <= 92
    ci = cadcore.info(tmp / "평면.dxf")
    assert ci.kind == "DXF" and ci.width > 9000
    assert cadcore.dwg_thumbnail(tmp / "평면.dxf") is None


if __name__ == "__main__":
    print(run())
