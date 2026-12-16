"""make_icons.js 다음에 실행: 쓰지 않는 round 시트를 지우고 256색 PNG로 줄인다 (설치 파일 25MB 아래로)."""
import glob
import os

from PIL import Image

d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "icons")
for p in glob.glob(os.path.join(d, "round@*.png")):
    os.remove(p)
for p in glob.glob(os.path.join(d, "*.png")):
    im = Image.open(p).convert("RGBA")
    im.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(p, optimize=True)
print("ok")
