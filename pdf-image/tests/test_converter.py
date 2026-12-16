"""변환 기능 점검 (python pdf-image/tests/test_converter.py)."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image  # noqa: E402

import converter as c  # noqa: E402

with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    imgs = []
    for i, (w, h, mode) in enumerate([(800, 600, "RGBA"), (600, 900, "RGB"), (300, 300, "L")]):
        p = d / f"이미지{i}.png"
        Image.new(mode, (w, h), "white").save(p)
        imgs.append(p)
    one = c.images_to_pdf(imgs, d / "합본.pdf")
    a4 = c.images_to_pdf(imgs, d / "a4.pdf", paper="A4", margin_mm=10)
    assert c.pdf_page_count(one) == 3 and c.pdf_page_count(a4) == 3
    out = c.pdf_to_images(a4, d / "out", "JPG", 150, "2-")
    assert len(out) == 2 and all(p.exists() for p in out)
    assert len(c.pdf_to_images(one, d / "png", "PNG", 72)) == 3
    m = c.merge_pdfs([one, a4], d / "m.pdf")
    assert c.pdf_page_count(m) == 6
    assert len(c.split_pdf(m, d / "each")) == 6
    ex = c.split_pdf(m, d / "ex", "extract", "2-3, 6")
    assert len(ex) == 1 and c.pdf_page_count(ex[0]) == 3
    ev = c.split_pdf(m, d / "ev", "every", "", 4)
    assert [c.pdf_page_count(x) for x in ev] == [4, 2]
    assert c.parse_page_range("1,3-", 5) == [0, 2, 3, 4]
print("모든 테스트 통과")

# 화면용(페이지 번호 기반) 기능
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    pics = []
    for i in range(3):
        p = d / f"사진{i}.jpg"
        Image.new("RGB", (400 + i * 100, 300), "gray").save(p)
        pics.append(p)
    pdf = c.images_to_pdf(pics, d / "doc.pdf")
    assert len(c.export_pages_as_images(pdf, [0, 2], d / "img", "JPG", 100)) == 2
    assert len(c.export_pages_as_images(pics[0], [0], d / "img", "PNG")) == 1
    e = c.extract_pages_to_pdf(pdf, [2, 0], d / "e.pdf")
    assert c.pdf_page_count(e) == 2
    e2 = c.extract_pages_to_pdf(pics[1], [0], d / "e2.pdf", paper="A4")
    assert c.pdf_page_count(e2) == 1
    sp = c.split_pages_to_pdfs(pdf, [[0], [1, 2]], d / "sp")
    assert [c.pdf_page_count(x) for x in sp] == [1, 2]
    mg = c.merge_files([pdf, pics[0], e], d / "mg.pdf")
    assert c.pdf_page_count(mg) == 6
    assert c.unique_path(mg).name == "mg (2).pdf"
print("화면용 기능 테스트 통과")

# 업데이트 버전 비교
import updater as u  # noqa: E402
rels = [
    {"tag_name": "pdf-image-v1.1.0", "assets": [{"name": "PDF-Image-Converter-Setup-1.1.0.exe",
                                                  "browser_download_url": "x1", "size": 1}]},
    {"tag_name": "pdf-image-v1.10.0", "assets": [{"name": "PDF-Image-Converter-Setup-1.10.0.exe",
                                                   "browser_download_url": "x10", "size": 1}]},
    {"tag_name": "pdf-image-v2.0.0", "draft": True, "assets": []},
    {"tag_name": "office-v9.0.0", "assets": [{"name": "Setup.exe", "browser_download_url": "z"}]},
    {"tag_name": "pdf-image-v1.9.0", "assets": [{"name": "PDF-Image-Converter-Portable.zip",
                                                  "browser_download_url": "zip"}]},
]
latest = u.pick_latest(rels)
assert latest.version == "1.10.0" and latest.url == "x10", latest
assert u.parse_version("1.10.0") > u.parse_version("1.9.9")
print("업데이트 테스트 통과")
