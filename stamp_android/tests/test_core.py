"""휴대폰판 도장 그리기 점검 (kivy 없이 돈다). python tests/test_core.py"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import stampcore as S  # noqa: E402


def dims(spec):  # main.stamp_dims 와 같은 계산 (kivy 를 불러오지 않으려고 따로 둠)
    if spec.kind == S.KIND_COPY:
        return S.COPY_SIZE_MM
    if spec.kind == S.KIND_PLATE:
        return spec.plate_w, spec.plate_h
    if spec.kind == S.KIND_REUSE:
        return S.reuse_box(spec)
    return spec.size_mm, spec.size_mm


def main():
    out = Path(tempfile.mkdtemp())
    n = 0
    for k in S.KINDS:
        for style in S.STYLES:
            spec = S.StampSpec(kind=k, style=style, name="홍길동", ring_text="○○건축사사무소",
                               center_text="건축사인", size_mm=21 if k == S.KIND_OFFICE else 12, worn=n % 2 == 1)
            im = S.render(spec, 8)
            assert im.mode == "RGBA" and im.getbbox(), (k, style)
            w, h = dims(spec)
            assert w > 0 and h > 0
            png = S.save_png(spec, out / f"{n}.png", dpi=300)
            pdf = S.save_pdf(spec, out / f"{n}.pdf", dpi=600, a4=n % 3 == 0)
            assert Path(png).stat().st_size > 500 and Path(pdf).read_bytes()[:5] == b"%PDF-"
            n += 1
    print(f"ok kinds={len(S.KINDS)} styles={len(S.STYLES)} files={n * 2}")


if __name__ == "__main__":
    main()
