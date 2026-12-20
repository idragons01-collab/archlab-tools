"""도장 그리기 기본 점검: python stamp/tests/test_stampcore.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import stampcore as S  # noqa: E402
from PIL import Image  # noqa: E402


def main():
    tmp = Path(tempfile.mkdtemp())
    for f in S.BUILTIN_FONTS.values():
        assert (S.resource_dir() / "fonts" / f[0]).exists(), f
    for style in S.STYLES:
        for spec in (
            S.StampSpec(kind=S.KIND_NAME, name="홍길동", style=style, size_mm=12),
            S.StampSpec(kind=S.KIND_NAME, name="남궁민수", style=style, oval=True, layout=S.LAYOUT_TWO),
            S.StampSpec(kind=S.KIND_NAME, name="김", style=style, layout=S.LAYOUT_ROW),
            S.StampSpec(kind=S.KIND_ROUND, name="김철수", style=style, size_mm=15),
            S.StampSpec(kind=S.KIND_ROUND, name="金惠元", style=style, size_mm=15),
            S.StampSpec(kind=S.KIND_ROUND, name="홍길", style=style, size_mm=15),
            S.StampSpec(kind=S.KIND_OFFICE, ring_text="아크랩건축사사무소", center_text="대표\n이사인",
                        style=style, size_mm=21, worn=True),
        ):
            im = S.render(spec, 20)
            assert im.mode == "RGBA"
            a = im.getchannel("A")
            ink = sum(a.histogram()[129:]) / (a.width * a.height)
            assert 0.08 < ink < 0.7, (style, spec.kind, ink)
            # 지름(mm)이 그림 크기와 맞는지 (여백 0.3mm 포함)
            assert abs(im.width / 20 - (spec.size_mm + 0.6)) < 0.2, im.size
        p = S.save_png(S.StampSpec(style=style), tmp / f"{style}.png", dpi=600)
        assert Image.open(p).info.get("dpi", (0,))[0] > 590
        q = S.save_pdf(S.StampSpec(style=style), tmp / f"{style}.pdf")
        assert q.read_bytes()[:5] == b"%PDF-"
        q = S.save_pdf(S.StampSpec(style=style), tmp / f"{style}_a4.pdf", a4=True)
        assert q.stat().st_size > 1000
    for m in S.MARKS:
        for k in (1, 5, 9):
            S.render(S.StampSpec(kind=S.KIND_OFFICE, mark=m, mark_n=k), 10)
    for al in S.ALIGNS:
        lines = [(t, sz, al) for _f, t, sz, _a in S.PLATE_DEFAULT]
        im = S.render(S.StampSpec(kind=S.KIND_PLATE, plate_lines=lines, plate_border=True), 20)
        assert abs(im.width / 20 - 65.6) < 0.2 and abs(im.height / 20 - 30.6) < 0.2, im.size
        assert im.getchannel("A").getbbox()
    im = S.render(S.StampSpec(kind=S.KIND_COPY), 20)
    assert abs(im.width / 20 - 51.6) < 0.2 and abs(im.height / 20 - 11.6) < 0.2, im.size
    assert S.round_grid(S.StampSpec(kind=S.KIND_ROUND, name="김철수")) == [["김", "철"], ["수", "인"]]
    assert S.round_grid(S.StampSpec(kind=S.KIND_ROUND, name="金惠元")) == [["元", "金"], ["印", "惠"]]
    # 맨 윗줄의 얇은 선 아이콘: 화면 배율마다 칸 안에 제대로 그려지는지
    import lineicon as L  # noqa: E402
    for k, n in ((1, 46), (1.25, 57), (1.5, 69), (2, 92)):
        for name in L._ICONS:
            m = L.mask(name, n, k)
            box = m.getbbox()
            assert m.size == (n, n) and m.getextrema()[1] > 200 and min(box[:2]) >= 8 and max(box[2:]) <= n - 8, (name, k, box)
    print("얇은 아이콘 테스트 통과")
    print("stampcore ok:", ", ".join(S.STYLES))


if __name__ == "__main__":
    main()
