"""자체 점검·테스트용 견본 사진 (촬영 날짜와 GPS 위치가 들어간 JPG)."""
from pathlib import Path

from PIL import Image


def _scene(size, color):
    """건물 현장처럼 보이는 간단한 그림 (하늘, 땅, 건물, 창)."""
    from PIL import ImageDraw
    w, h = size
    im = Image.new("RGB", size)
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / h
        if t < 0.62:
            c = tuple(int(a + (b - a) * t / 0.62) for a, b in zip((150, 190, 235), (225, 235, 245)))
        else:
            c = tuple(int(v * (1.05 - (t - 0.62))) for v in (150, 135, 110))
        d.line([(0, y), (w, y)], fill=c)
    bx, by, bw, bh = int(w * 0.22), int(h * 0.22), int(w * 0.5), int(h * 0.45)
    d.rectangle([bx, by, bx + bw, by + bh], fill=color, outline=(70, 70, 70), width=max(2, w // 400))
    cols, rows = 5, 4
    for r in range(rows):
        for c in range(cols):
            x = bx + bw * (c + 0.2) / cols
            y = by + bh * (r + 0.2) / rows
            d.rectangle([x, y, x + bw * 0.6 / cols, y + bh * 0.55 / rows], fill=(60, 80, 110))
    d.rectangle([bx - w * 0.06, by + bh, bx + bw + w * 0.06, by + bh + h * 0.03], fill=(110, 110, 110))
    return im


def make_sample(folder: Path, name: str, when: str, gps=None, size=(1600, 1200), color=(120, 150, 200)):
    im = _scene(size, color)
    ex = Image.Exif()
    ex[0x010F] = "Samsung"
    ex[0x0110] = "Galaxy S24"
    sub = ex.get_ifd(0x8769)
    sub[0x9003] = when
    if gps:
        lat, lon = gps

        def dms(v):
            v = abs(v)
            d = int(v)
            m = int((v - d) * 60)
            s = round(((v - d) * 60 - m) * 60 * 100)
            from fractions import Fraction
            return (Fraction(d), Fraction(m), Fraction(s, 100))
        g = ex.get_ifd(0x8825)
        g[1], g[2], g[3], g[4] = "N", dms(lat), "E", dms(lon)
    p = folder / name
    im.save(p, "JPEG", exif=ex.tobytes(), quality=85)
    return p


def make_samples(folder: Path) -> list[Path]:
    a, b = (37.5665, 126.9780), (37.4979, 127.0276)  # 서울시청, 강남역 (약 8km)
    return [
        make_sample(folder, "IMG_0001.jpg", "2026:12:01 09:10:00", a),
        make_sample(folder, "IMG_0002.jpg", "2026:12:01 09:12:30", (a[0] + 0.0005, a[1] + 0.0004)),
        make_sample(folder, "IMG_0003.jpg", "2026:12:03 14:00:00", b, size=(1200, 1600), color=(200, 160, 120)),
        make_sample(folder, "IMG_0004.jpg", "2026:12:05 11:00:00", None),
        make_sample(folder, "IMG_0005.jpg", "2026:12:05 11:30:00", (b[0] + 0.001, b[1])),
    ]
