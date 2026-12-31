"""마우스로 그린 한자 알아보기 + 한글 독음으로 한자 찾기.

자료 (data/):
- hanja_strokes.txt : 글자, 한국 한자 여부(KS X 1001), 획 가운데선 8점씩 (Make Me a Hanzi, Arphic Public License)
- hanja_readings.txt: 글자, 한국 한자 여부, 한글 독음 (Unicode Unihan kHangul, Unicode License)

알아보는 방법: 그린 획과 글자 획을 같은 크기로 맞춘 뒤, 획 순서대로 짝지어(빠진 획·더 그은 획은 벌점)
점 사이 거리를 더해 가장 가까운 글자부터 보여 준다. 먼저 시작·가운데·끝 3점으로 빠르게 고르고,
남은 글자만 8점으로 다시 견준다.
"""
from __future__ import annotations

import sys
from math import hypot
from pathlib import Path

N = 8
SKIP = 0.30       # 획 하나를 건너뛸 때 벌점 (빠뜨렸거나 더 그음)
KOREAN_BONUS = 0.06  # 한국에서 쓰는 한자(KS X 1001)를 앞으로

_DATA = None
_READ = None


def _data_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / "data" if base else Path(__file__).resolve().parent / "data"


def _resample(pts, n=N):
    if len(pts) == 1:
        return [pts[0]] * n
    d = [0.0]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        d.append(d[-1] + hypot(x1 - x0, y1 - y0))
    total = d[-1]
    if total <= 0:
        return [pts[0]] * n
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


def _normalize(strokes):
    """글자 전체를 가운데에 놓고 긴 쪽이 1이 되게 (짧은 쪽 비율은 지킨다)."""
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    size = max(x1 - x0, y1 - y0, 1e-6)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return [[((x - cx) / size, (y - cy) / size) for x, y in s] for s in strokes]


def _load():
    global _DATA
    if _DATA is None:
        items = []
        for line in (_data_dir() / "hanja_strokes.txt").read_text(encoding="utf-8").splitlines():
            ch, ko, raw = line.split("\t")
            strokes = []
            for s in raw.split(" "):
                strokes.append([(int(s[i:i + 2], 16), int(s[i + 2:i + 4], 16)) for i in range(0, len(s), 4)])
            ns = _normalize(strokes)
            coarse = [(s[0][0], s[0][1], s[N // 2][0], s[N // 2][1], s[-1][0], s[-1][1]) for s in ns]
            items.append((ch, ko == "1", ns, coarse))
        _DATA = items
    return _DATA


def readings() -> dict[str, tuple[bool, str]]:
    """글자 → (한국 한자 여부, 독음들)"""
    global _READ
    if _READ is None:
        r = {}
        for line in (_data_dir() / "hanja_readings.txt").read_text(encoding="utf-8").splitlines():
            ch, ko, rd = line.split("\t")
            r[ch] = (ko == "1", rd)
        _READ = r
    return _READ


def reading_of(ch: str) -> str:
    return readings().get(ch, (False, ""))[1]


def by_reading(syllable: str, limit: int = 80) -> list[str]:
    """한글 한 글자 독음으로 한자 찾기. 한국 한자, 그 소리가 첫 독음인 글자부터."""
    syllable = syllable.strip()[:1]
    if not syllable:
        return []
    hits = []
    for ch, (ko, rd) in readings().items():
        if syllable in rd:
            hits.append((0 if ko else 1, rd.index(syllable), ord(ch), ch))
    hits.sort()
    return [h[3] for h in hits[:limit]]


def _seq_cost(cost, n, m, band=None):
    """획 순서대로 짝짓기 (건너뛰기 허용). cost(i, j) = 그린 i번 획과 글자 j번 획의 차이.
    band: 대각선에서 이만큼 떨어진 짝만 본다 (빠르게)."""
    INF = 1e9
    prev = [j * SKIP for j in range(m + 1)]
    for i in range(1, n + 1):
        cur = [i * SKIP] + [INF] * m
        if band is None:
            j0, j1 = 1, m
        else:
            c = i * m / n
            j0, j1 = max(1, int(c - band)), min(m, int(c + band) + 1)
            if j0 > 1:
                cur[j0 - 1] = INF
        for j in range(j0, j1 + 1):
            a = prev[j - 1] + cost(i - 1, j - 1)
            b = prev[j] + SKIP
            d = cur[j - 1] + SKIP
            cur[j] = a if a <= b and a <= d else (b if b <= d else d)
        if band is not None:  # 띠 밖은 건너뛰기만으로
            for j in range(j1 + 1, m + 1):
                cur[j] = cur[j - 1] + SKIP
        prev = cur
    return prev[m]


def _fine(a, b):
    t = 0.0
    for (ax, ay), (bx, by) in zip(a, b):
        t += hypot(ax - bx, ay - by)
    return t / N


def recognize(strokes: list[list[tuple[float, float]]], limit: int = 24) -> list[str]:
    """그린 획들(화면 좌표 점 목록) → 닮은 한자 목록."""
    strokes = [s for s in strokes if len(s) >= 1]
    if not strokes:
        return []
    ns = _normalize([_resample(s) for s in strokes])
    n = len(ns)
    ci = [(s[0][0], s[0][1], s[N // 2][0], s[N // 2][1], s[-1][0], s[-1][1]) for s in ns]
    lo, hi = max(1, n - 2), n + 3
    first = []
    for ch, ko, tpl, coarse in _load():
        m = len(tpl)
        if m < lo or m > hi:
            continue

        def cost(i, j, ci=ci, coarse=coarse):
            a, b = ci[i], coarse[j]
            return (abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2]) + abs(a[3] - b[3])
                    + abs(a[4] - b[4]) + abs(a[5] - b[5])) / 4.2
        sc = _seq_cost(cost, n, m, band=2.5) / max(n, m) - (KOREAN_BONUS if ko else 0)
        first.append((sc, ch, ko, tpl))
    first.sort(key=lambda t: t[0])
    final = []
    for _sc, ch, ko, tpl in first[:150]:
        m = len(tpl)
        cache = {}

        def cost(i, j, tpl=tpl, cache=cache):
            k = (i, j)
            v = cache.get(k)
            if v is None:
                v = cache[k] = _fine(ns[i], tpl[j])
            return v
        final.append((_seq_cost(cost, n, m, band=4) / max(n, m) - (KOREAN_BONUS if ko else 0), ch))
    final.sort()
    return [ch for _s, ch in final[:limit]]
