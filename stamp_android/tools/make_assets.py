"""앱 아이콘·시작 화면·Play 스토어 그림을 만든다.

python tools/make_assets.py <데스크톱판 app.ico>
결과: assets/icon.png(512), assets/presplash.png, store/icon-512.png, store/feature-1024x500.png
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import stampcore as S  # noqa: E402

BLUE, SOFT = (0x2F, 0x64, 0xAD, 255), (0xEE, 0xF3, 0xFA, 255)


def pixel_stamp(ico: Path, cell: int) -> Image.Image:
    im = Image.open(ico)
    im.size = max(im.info["sizes"])
    im.load()
    im = im.convert("RGBA")
    small = im.resize((16, 16), Image.NEAREST)  # 원래 16칸 픽셀 그림
    return small.resize((16 * cell, 16 * cell), Image.NEAREST)


def icon(ico: Path) -> Image.Image:
    bg = Image.new("RGBA", (512, 512), SOFT)
    st = pixel_stamp(ico, 20)  # 320px: 안드로이드 아이콘 안전 영역 안
    bg.alpha_composite(st, ((512 - st.width) // 2, (512 - st.height) // 2 + 6))
    return bg


def feature() -> Image.Image:
    W, H = 1024, 500
    im = Image.new("RGBA", (W, H), BLUE)
    d = ImageDraw.Draw(im)
    f_b = ImageFont.truetype(str(S.builtin_font_path(S.JEONSEO)), 78)
    f_b.set_variation_by_axes([700])
    f_s = ImageFont.truetype(str(S.builtin_font_path(S.JEONSEO)), 34)
    f_s.set_variation_by_axes([420])
    d.text((64, 120), "B급stamp", font=f_b, fill="white")
    d.text((66, 232), "막도장 · 사무소 도장 · 명판", font=f_s, fill="white")
    d.text((66, 284), "PNG · PDF로 저장하고 바로 보내기", font=f_s, fill=(220, 230, 245))
    # 오른쪽: 흰 종이 위 도장 두 개
    d.rounded_rectangle((600, 60, 980, 440), 28, fill="white")
    a = S.render(S.StampSpec(kind=S.KIND_OFFICE, ring_text="○○건축사사무소", center_text="건축사인", size_mm=24), 9)
    b = S.render(S.StampSpec(kind=S.KIND_NAME, name="홍길동", size_mm=12, oval=True), 9.5)
    im.alpha_composite(a, (622, 84))
    im.alpha_composite(b, (950 - b.width, 420 - b.height))
    return im


def main():
    ico = Path(sys.argv[1])
    (HERE / "assets").mkdir(exist_ok=True)
    (HERE / "store").mkdir(exist_ok=True)
    ic = icon(ico)
    ic.save(HERE / "assets" / "icon.png")
    ic.convert("RGB").save(HERE / "store" / "icon-512.png")
    pre = pixel_stamp(ico, 16)  # 파란 바탕(presplash_color) 위에 뜬다
    pre.save(HERE / "assets" / "presplash.png")
    feature().convert("RGB").save(HERE / "store" / "feature-1024x500.png")
    print("ok")


if __name__ == "__main__":
    main()
