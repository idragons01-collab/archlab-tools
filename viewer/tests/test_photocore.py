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


def title_pixels() -> None:
    """제목 줄 픽셀 무늬: 왼쪽은 바탕색, 오른쪽 끝은 마지막 색, 크기가 달라도 문제없이."""
    import appframe as F
    for cols, span in ((123, 93), (200, 170), (40, 8)):
        c = F.fade_cells(cols, 6, span, 4)
        assert len(c) == 6 and all(len(r) == cols and r[0] == 0 and set(r[span:]) == {4} for r in c), (cols, span)
        assert {i for r in c for i in r} == {0, 1, 2, 3, 4}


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
    window_fits()
    folder_icons()
    title_pixels()
    return f"core=ok sites={len(sites)} sheet_pages={pages}"


if __name__ == "__main__":
    print(run())
