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
