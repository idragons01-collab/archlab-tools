"""photocore 점검: python viewer/tests/test_photocore.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from PIL import Image  # noqa: E402

import photocore as P  # noqa: E402
from samples import make_samples  # noqa: E402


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
    return f"core=ok sites={len(sites)} sheet_pages={pages}"


if __name__ == "__main__":
    print(run())
