"""한자 필기 인식 자료 만들기 (한 번만 실행).

입력: Make Me a Hanzi 의 graphics.txt (획 가운데선 medians, Arphic Public License)
      Unihan kHangul 한글 독음 (readings.json, Unicode License)
출력: ../data/hanja_strokes.txt  (한 줄에 한 글자: 글자<TAB>한국 한자 1·0<TAB>획들, 획 = 8점 좌표를 0~255로)
      ../data/hanja_readings.txt (글자<TAB>독음, 획 자료가 없는 글자 포함)
"""
import json
import sys
from math import hypot
from pathlib import Path

N = 8
OUT = Path(__file__).resolve().parent.parent / "data"


def resample(pts, n=N):
    if len(pts) == 1:
        return [pts[0]] * n
    d = [0.0]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        d.append(d[-1] + hypot(x1 - x0, y1 - y0))
    total = d[-1] or 1.0
    out, j = [], 0
    for k in range(n):
        t = total * k / (n - 1)
        while j < len(d) - 2 and d[j + 1] < t:
            j += 1
        seg = (d[j + 1] - d[j]) or 1.0
        a = (t - d[j]) / seg
        (x0, y0), (x1, y1) = pts[j], pts[j + 1]
        out.append((x0 + (x1 - x0) * a, y0 + (y1 - y0) * a))
    return out


def euc(c):
    try:
        c.encode("euc-kr")
        return True
    except UnicodeEncodeError:
        return False


def main(graphics, readings):
    rd = json.loads(Path(readings).read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    lines = []
    for line in Path(graphics).read_text(encoding="utf-8").splitlines():
        g = json.loads(line)
        c = g["character"]
        if c not in rd:
            continue
        strokes = []
        for m in g["medians"]:
            pts = resample([(x, 900 - y) for x, y in m])  # 아래쪽이 + 가 되게
            strokes.append("".join(f"{max(0, min(255, round(x / 4))):02x}{max(0, min(255, round(y / 4))):02x}"
                                   for x, y in pts))
        lines.append(f"{c}\t{'1' if euc(c) else '0'}\t{' '.join(strokes)}")
    (OUT / "hanja_strokes.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (OUT / "hanja_readings.txt").write_text(
        "\n".join(f"{c}\t{'1' if euc(c) else '0'}\t{r}" for c, r in sorted(rd.items())) + "\n", encoding="utf-8")
    print(len(lines), len(rd))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
