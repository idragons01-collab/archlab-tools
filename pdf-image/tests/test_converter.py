"""변환 기능 점검 (python pdf-image/tests/test_converter.py)."""
import sys
import os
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

# 편집 내용 저장
import editor as ed  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    Image.new("RGB", (800, 600), "white").save(d / "p.png")
    src = c.images_to_pdf([d / "p.png"] * 2, d / "src.pdf", paper="A4")
    stamp_img = ed.render_text_stamp("배철용", "원")
    stamp_img.save(d / "st.png")
    an = {0: [ed.make("highlight", rect=(50, 50, 300, 80), color="#ffe600"),
              ed.make("text", x=60, y=100, text="글자\n두 줄", size=20, color="#d0201b"),
              ed.make("retext", rect=(50, 150, 400, 190), text="수정", color="#000000"),
              ed.make("whiteout", rect=(50, 200, 200, 260)),
              ed.make("underline", rect=(50, 270, 300, 290), width=2),
              ed.make("strike", rect=(50, 300, 300, 320), width=2),
              ed.make("pen", points=[(60, 340), (90, 370), (130, 345)], width=2),
              ed.make("stamp", rect=(300, 350, 400, 450), image=str(d / "st.png"), aspect=1.0)]}
    out = ed.save_with_annotations(src, an, d / "out.pdf")
    assert c.pdf_page_count(out) == 2
    img = c.export_pages_as_images(out, [0], d / "chk", "PNG", 72)[0]
    px = Image.open(img).convert("RGB").getpixel((100, 65))  # 형광펜 자리
    assert px[2] < 200 and px[0] > 200, px
print("편집 테스트 통과")

# 서명·도장 크기 (mm)
with tempfile.TemporaryDirectory() as t:
    os.environ["APPDATA"] = t
    p = ed.data_dir() / "도장1.png"
    Image.new("RGBA", (472, 472), (200, 0, 0, 255)).save(p, dpi=(600, 600))  # 20mm
    assert ed.natural_stamp_mm(p) == (20.0, 20.0), ed.natural_stamp_mm(p)
    assert ed.stamp_size_mm(p) == (20.0, 20.0)
    ed.set_stamp_size_mm(p, 15, 15)
    assert ed.stamp_size_mm(p) == (15.0, 15.0)
    q = ed.data_dir() / "손서명1.png"
    Image.new("RGBA", (400, 100), (0, 0, 0, 255)).save(q)  # dpi 없음 → 가로 50mm
    assert ed.natural_stamp_mm(q) == (50.0, 12.5), ed.natural_stamp_mm(q)
    r = ed.import_signature(p)
    assert abs(ed.natural_stamp_mm(r)[0] - 20) < 1.0, ed.natural_stamp_mm(r)
    assert [x.name for x in ed.list_signatures()].count("서명크기.json") == 0
print("도장 크기 테스트 통과")

# B급stamp 연동: 릴리스 고르기
import updater as up  # noqa: E402
import stamplink  # noqa: E402
rels = [{"tag_name": "pdf-image-v1.7.3", "assets": [{"name": "PDF-Image-Converter-Setup-1.7.3.exe", "browser_download_url": "u1", "size": 1}]},
        {"tag_name": "stamp-v1.4.1", "assets": [{"name": "Bstamp-Portable.zip", "browser_download_url": "z", "size": 1},
                                                {"name": "Bstamp-Setup-1.4.1.exe", "browser_download_url": "u2", "size": 1}]},
        {"tag_name": "stamp-v1.3.0", "assets": [{"name": "Bstamp-Setup-1.3.0.exe", "browser_download_url": "u3", "size": 1}]}]
r = up.pick_latest(rels, stamplink.TAG_PREFIX)
assert r.version == "1.4.1" and r.url == "u2", r
assert up.pick_latest(rels).version == "1.7.3"
if sys.platform != "win32":
    assert stamplink.find_exe() is None
print("B급stamp 연동 테스트 통과")

# 글꼴·정렬 배치
a1 = ed.make("text", x=100, y=100, text="ab\nabcdef", size=20, color="#000000", align="right")
lines, xs, y, size, spec = ed.text_layout(a1)
assert xs[0] > xs[1], xs  # 짧은 줄이 오른쪽으로
a2 = ed.make("retext", rect=(0, 0, 400, 30), text="mid", color="#000000", align="center")
_, xs2, *_ = ed.text_layout(a2)
assert 150 < xs2[0] < 200, xs2
print("글꼴·정렬 테스트 통과")

# PDF 글자·그림 알아보기
with tempfile.TemporaryDirectory() as t:
    from reportlab.pdfgen import canvas as rc
    pth = os.path.join(t, "t.pdf")
    cc = rc.Canvas(pth, pagesize=(600, 800))
    cc.setFont("Helvetica", 20)
    cc.drawString(100, 700, "Hello World")
    cc.drawString(100, 670, "Second line")
    Image.new("RGB", (20, 20), "red").save(os.path.join(t, "r.png"))
    cc.drawImage(os.path.join(t, "r.png"), 300, 400, 100, 80)
    cc.showPage(); cc.save()
    pd = c.pdfium.PdfDocument(pth)
    lines = c.chars_in_rect(c.page_chars(pd, 0), (90, 80, 400, 140))
    assert [l[0] for l in lines] == ["Hello World", "Second line"], lines
    ims = c.page_images(pd, 0)
    assert len(ims) == 1 and abs(ims[0][0] - 300) < 1 and abs(ims[0][1] - 320) < 1, ims
    pd.close()
print("글자 인식 테스트 통과")

# 쉼표·소수점·위첨자(㎡)까지 한 줄로
with tempfile.TemporaryDirectory() as t:
    from reportlab.pdfgen import canvas as rc
    pth = os.path.join(t, "n.pdf")
    cc = rc.Canvas(pth, pagesize=(600, 800))
    cc.setFont("Helvetica", 14); cc.drawString(100, 700, "1,427.82 m")
    cc.setFont("Helvetica", 9); cc.drawString(172, 706, "2")
    cc.setFont("Helvetica", 14); cc.drawString(100, 682, "second 3,000.5")
    cc.showPage(); cc.save()
    pd = c.pdfium.PdfDocument(pth)
    ch = c.page_chars(pd, 0)
    for r in ((95, 90, 200, 105), (95, 96, 200, 100), (95, 80, 200, 130)):
        ls = c.chars_in_rect(ch, r)
        assert ls[0][0].startswith("1,427.82 m") and ls[0][1] < 102, (r, ls)
        assert all("," not in l[0] or "427" in l[0] or "3,000" in l[0] for l in ls), ls
    pd.close()
print("쉼표·단위 테스트 통과")

# 글씨 수정: 글자 크기·글꼴·기준선 알아보기, PC 글꼴 맞추기
with tempfile.TemporaryDirectory() as t:
    from reportlab.pdfgen import canvas as rc
    pth = os.path.join(t, "f.pdf")
    cc = rc.Canvas(pth, pagesize=(600, 800))
    cc.setFont("Helvetica", 14); cc.drawString(100, 700, "Line one")
    cc.drawString(100, 680, "Line two")
    cc.showPage(); cc.save()
    pd = c.pdfium.PdfDocument(pth)
    ls = c.chars_in_rect(c.page_chars(pd, 0), (90, 80, 300, 130))
    pd.close()
    assert len(ls) == 2 and abs(ls[0][0].size - 14) < 0.5 and "Helvetica" in ls[0][0].font, ls
    assert abs(ls[0][0].base - 100) < 0.5 and abs(ls[1][0].base - 120) < 0.5 and abs(ls[0][0].left - 100) < 0.5
# 행렬로 크기를 준 글자 (CAD PDF: Tf 1 + 행렬 14배), 장평 70%
with tempfile.TemporaryDirectory() as t:
    pth = os.path.join(t, "m.pdf")
    cc = rc.Canvas(pth, pagesize=(600, 800))
    tx = cc.beginText(); tx.setTextTransform(14, 0, 0, 14, 100, 700); tx.setFont("Helvetica", 1); tx.textOut("Matrix"); cc.drawText(tx)
    cc.saveState(); cc.transform(2, 0, 0, 2, 0, 0); cc.setFont("Helvetica", 7); cc.drawString(50, 300, "CTM"); cc.restoreState()
    cc.showPage(); cc.save()
    pd = c.pdfium.PdfDocument(pth)
    ch = c.page_chars(pd, 0)
    pd.close()
    for r in ((90, 85, 300, 105), (90, 185, 300, 205)):
        ls = c.chars_in_rect(ch, r)
        assert abs(ls[0][0].size - 14) < 0.2, (r, ls[0][0].size)
import editor as E  # noqa: E402
E._font_list = [("Arial", "/f/arial.ttf|0"), ("맑은 고딕", "/f/malgun.ttf|0"), ("Times New Roman", "/f/times.ttf|0")]
assert E.match_font("ABCDEF+MalgunGothic") == "/f/malgun.ttf|0"
assert E.match_font("Helvetica") == "/f/arial.ttf|0"
assert E.match_font("TimesNewRomanPSMT") == "/f/times.ttf|0"
assert E.match_font("ArialMT,Bold") == "/f/arial.ttf|0"
assert E.match_font("NoSuchFont") is None
E._font_list = None
a = E.make("retext", rect=(90, 80, 300, 130), text="A\nB", size=14, ox=10, oy=8, lh=20 / 14)
lines, xs, y, size, _spec = E.text_layout(a)
assert size == 14 and xs == [100, 100] and y == 88
print("글씨 수정 글꼴·크기 테스트 통과")

# 서명·도장 여러 페이지
import dialogs  # noqa: E402
assert dialogs.scope_pages(("cur", ""), 5, 2) == [2]
assert dialogs.scope_pages(("all", ""), 3, 1) == [1, 0, 2]
assert dialogs.scope_pages(("sel", ""), 5, 0, {3, 1}) == [1, 3]
assert dialogs.scope_pages(("range", "2-3,5"), 5, 0) == [1, 2, 4]
print("여러 페이지 도장 테스트 통과")

# 맨 윗줄의 얇은 선 아이콘: 화면 배율마다 칸 안에 제대로 그려지는지
import lineicon as L  # noqa: E402
for k, n in ((1, 46), (1.25, 57), (1.5, 69), (2, 92)):
    for name in L._ICONS:
        m = L.mask(name, n, k)
        box = m.getbbox()
        assert m.size == (n, n) and m.getextrema()[1] > 200 and min(box[:2]) >= 8 and max(box[2:]) <= n - 8, (name, k, box)
print("얇은 아이콘 테스트 통과")
