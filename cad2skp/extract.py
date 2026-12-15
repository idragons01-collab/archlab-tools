"""
DXF 도면 → 건물 스펙(JSON) 추출기
=================================
한 장의 DXF(모델공간에 평면도/입면도/단면도 시트가 함께 배치된 실시도면)를 읽어
스케치업 모델링에 필요한 '건물 스펙'을 만든다.

원칙
- 단위는 mm (DXF $INSUNITS=4, 도면은 1:1 로 그려지고 시트 도곽만 축척 배율로 확대된 형태를 가정)
- 시트 구분은 도곽 블록(속성값에 도면명이 들어 있는 INSERT)의 속성값으로 한다.
  (예: '1층평면도', '지붕층평면도', '정면도', '배면도', '좌측면도', '우측면도', '횡단면도', '종단면도')
- 입면의 재질 해치(HAT/HATCH, 징크패널 줄눈 등)는 읽지 않는다.
- 도면만으로 판단할 수 없는 값은 config(레이어 매핑, 기본값)로 받는다.

출력 스펙(JSON) 구조는 geometry.py 의 docstring 참고.
"""
from __future__ import annotations
import json, math, re, sys
from collections import defaultdict

import ezdxf
from ezdxf import bbox as ezbbox

DEFAULT_CONFIG = {
    "wall_layers": ["COL", "WALL-PANEL", "A-벽체"],   # 평면 벽체 외곽선 레이어 (이 도면은 COL 레이어에 패널벽이 그려짐)
    "window_layers": ["A-창호", "A-도어"],             # 평면 창호
    "column_block_layers": ["HAT2"],                   # 평면 기둥(해치 블록) 레이어
    "column_size": 100,
    "canopy_layers": ["HAT2"],                         # 평면 캐노피 외곽 폴리라인
    "elev_window_layers": ["WID"],                     # 입면 창호 레이어
    "elev_outline_layers": ["STEEL_1", "0"],           # 입면 외곽(벽/지붕) 레이어
    "ground_layers": ["WALL"],
    "floor_layers": ["A-재료-단면선", "STEEL_1", "0"],   # 입면 FL(바닥/기초 상단) 선                         # 입면 GL 선 레이어
    "wall_thickness_range": [50, 400],
    "default_sill": 900, "default_head": 2100,         # 입면에서 못 찾았을 때
    "default_wall_height": 3000,
    "default_plinth": 300,
    "frame_face": 60, "frame_depth": 150,              # 창호 프레임 60x150 (사용자 기본값)
    "glass_thickness": 24,
}

SHEET_KINDS = [
    ("roof", ["지붕"]),
    ("site", ["배치"]),
    ("plan", ["평면도"]),
    ("elev_front", ["정면도"]),
    ("elev_rear", ["배면도"]),
    ("elev_left", ["좌측면도"]),
    ("elev_right", ["우측면도"]),
    ("section", ["단면도"]),
    ("area", ["면적", "산출"]),
]


# ---------------------------------------------------------------- utils
def _bb(e):
    try:
        b = ezbbox.extents([e])
        return (b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y) if b.has_data else None
    except Exception:
        return None


def _inside(b, r, tol=0.0):
    return b and r[0] - tol <= b[0] and b[2] <= r[2] + tol and r[1] - tol <= b[1] and b[3] <= r[3] + tol


def _segments(e):
    """LINE / LWPOLYLINE → 선분 리스트"""
    t = e.dxftype()
    if t == "LINE":
        return [((e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y))]
    if t == "LWPOLYLINE":
        pts = [(p[0], p[1]) for p in e.get_points()]
        segs = list(zip(pts, pts[1:]))
        if e.closed and len(pts) > 2:
            segs.append((pts[-1], pts[0]))
        return segs
    return []


def _cluster_boxes(boxes, gap=30):
    """겹치거나 gap 이내로 붙은 bbox 들을 묶는다"""
    boxes = [list(b) for b in boxes]
    changed = True
    while changed:
        changed = False
        out = []
        while boxes:
            a = boxes.pop()
            i = 0
            while i < len(boxes):
                b = boxes[i]
                if a[0] - gap <= b[2] and b[0] - gap <= a[2] and a[1] - gap <= b[3] and b[1] - gap <= a[3]:
                    a = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    boxes.pop(i)
                    changed = True
                else:
                    i += 1
            out.append(a)
        boxes = out
    return [tuple(b) for b in boxes]


# ---------------------------------------------------------------- sheets
def find_sheets(doc):
    msp = doc.modelspace()
    sheets = []
    for ins in msp.query("INSERT"):
        vals = [a.dxf.text for a in ins.attribs]
        if not vals:
            continue
        b = _bb(ins)
        if not b or (b[2] - b[0]) < 2000:
            continue
        kind, title = None, None
        # 도곽 블록은 축척('1/40') 속성을 가진다
        scale = next((v for v in vals if re.fullmatch(r"1/\d+", v.strip())), None)
        if not scale:
            continue
        for v in vals:
            for k, keys in SHEET_KINDS:
                if any(key in v for key in keys):
                    kind, title = k, v
                    break
            if kind:
                break
        if kind:
            sheets.append({"kind": kind, "title": title, "scale": scale, "bbox": b})
    # 같은 도면명이 여러 블록(도곽, 도면명 심볼)에 있으면 가장 큰 것(도곽)만 남긴다
    best = {}
    for s in sheets:
        area = (s["bbox"][2] - s["bbox"][0]) * (s["bbox"][3] - s["bbox"][1])
        key = (s["title"], round(s["bbox"][0], -3) if False else s["title"])
        if s["title"] not in best or area > best[s["title"]][0]:
            best[s["title"]] = (area, s)
    return [v[1] for v in best.values()]


# ---------------------------------------------------------------- plan
def _axis_lines(entities, layers, rect):
    hs, vs = [], []
    for e in entities:
        if e.dxf.layer not in layers:
            continue
        for (x1, y1), (x2, y2) in _segments(e):
            if not (_inside((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)), rect)):
                continue
            if abs(y1 - y2) < 1 and abs(x1 - x2) > 1:
                hs.append((round(y1), min(x1, x2), max(x1, x2)))
            elif abs(x1 - x2) < 1 and abs(y1 - y2) > 1:
                vs.append((round(x1), min(y1, y2), max(y1, y2)))
    return hs, vs


def _pair_walls(lines, trange):
    """같은 방향 선들 중 간격이 벽두께 범위인 쌍을 찾아 벽 띠로 만든다.
    반환: [(c_lo, c_hi, s_lo, s_hi)]  c=두께방향 좌표, s=길이방향 범위"""
    byc = defaultdict(list)
    for c, a, b in lines:
        byc[c].append((a, b))
    cs = sorted(byc)
    walls = []
    used = set()
    for i, c1 in enumerate(cs):
        for c2 in cs[i + 1:]:
            t = c2 - c1
            if t < trange[0]:
                continue
            if t > trange[1]:
                break
            # 길이방향 겹침
            ov = []
            for a1, b1 in byc[c1]:
                for a2, b2 in byc[c2]:
                    lo, hi = max(a1, a2), min(b1, b2)
                    if hi - lo > 50:
                        ov.append((lo, hi))
            if not ov:
                continue
            total = sum(h - l for l, h in ov)
            if total < 600:
                continue
            s_lo = min(min(a for a, b in byc[c1]), min(a for a, b in byc[c2]))
            s_hi = max(max(b for a, b in byc[c1]), max(b for a, b in byc[c2]))
            walls.append((c1, c2, s_lo, s_hi, total))
    # 가장 긴 겹침을 가진 쌍을 우선, 같은 선을 두 번 쓰지 않음
    walls.sort(key=lambda w: -w[4])
    out = []
    for c1, c2, lo, hi, tot in walls:
        if c1 in used or c2 in used:
            continue
        used.update([c1, c2])
        out.append((c1, c2, lo, hi))
    return out


def extract_plan(msp, sheet, cfg):
    rect = sheet["bbox"]
    ents = [e for e in msp if e.dxftype() in ("LINE", "LWPOLYLINE")]
    hs, vs = _axis_lines(ents, cfg["wall_layers"], rect)
    hwalls = _pair_walls(hs, cfg["wall_thickness_range"])
    vwalls = _pair_walls(vs, cfg["wall_thickness_range"])
    # 주 외벽 4개만 사용 (가장 바깥쪽)
    hwalls.sort(key=lambda w: w[0])
    vwalls.sort(key=lambda w: w[0])
    if len(hwalls) < 2 or len(vwalls) < 2:
        raise RuntimeError("평면에서 외벽 4면을 찾지 못했습니다. wall_layers 설정을 확인하세요.")
    S, N = hwalls[0], hwalls[-1]
    W, E = vwalls[0], vwalls[-1]
    walls = {
        # 장변벽이 모서리를 소유, 단변벽은 장변벽 안쪽면 사이에서 끊는다
        "S": {"x0": S[2], "x1": S[3], "y0": S[0], "y1": S[1]},
        "N": {"x0": N[2], "x1": N[3], "y0": N[0], "y1": N[1]},
        "W": {"x0": W[0], "x1": W[1], "y0": S[1], "y1": N[0]},
        "E": {"x0": E[0], "x1": E[1], "y0": S[1], "y1": N[0]},
    }
    # 창호 클러스터
    wboxes = []
    for e in msp:
        if e.dxf.layer in cfg["window_layers"] and e.dxftype() in ("LINE", "LWPOLYLINE"):
            b = _bb(e)
            if _inside(b, rect):
                wboxes.append(b)
    clusters = _cluster_boxes(wboxes, gap=5)
    openings = []
    for c in clusters:
        best = None
        for side, w in walls.items():
            horiz = side in ("S", "N")
            # 클러스터 중심이 벽 띠 근처인지
            cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
            if horiz:
                ov = min(c[3], w["y1"]) - max(c[1], w["y0"])
                if w["x0"] - 10 <= cx <= w["x1"] + 10 and ov > 0:
                    d = -ov
                    if best is None or d < best[0]:
                        best = (d, side, c[0], c[2])
            else:
                ov = min(c[2], w["x1"]) - max(c[0], w["x0"])
                if w["y0"] - 200 <= cy <= w["y1"] + 200 and ov > 0:
                    d = -ov
                    if best is None or d < best[0]:
                        best = (d, side, c[1], c[3])
        if best:
            _, side, a, b = best
            openings.append({"wall": side, "s0": a, "s1": b, "mullions": []})
    # 클러스터는 문 스윙 호까지 포함하므로 벽선 갭으로 폭을 보정
    for op in openings:
        w = walls[op["wall"]]
        horiz = op["wall"] in ("S", "N")
        lines = hs if horiz else vs
        cpos = (w["y0"], w["y1"]) if horiz else (w["x0"], w["x1"])
        segs = sorted((a, b) for c, a, b in lines if c in cpos)
        # 벽선이 끊긴 구간(갭) 중 opening 과 가장 많이 겹치는 갭
        merged = []
        for a, b in segs:
            if merged and a <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        gaps = [(merged[i][1], merged[i + 1][0]) for i in range(len(merged) - 1)]
        bestg = None
        for g in gaps:
            ov = min(g[1], op["s1"]) - max(g[0], op["s0"])
            if ov > 100 and (bestg is None or ov > bestg[0]):
                bestg = (ov, g)
        if bestg:
            op["s0"], op["s1"] = bestg[1]
    # 연속된 창호(창+문)를 하나의 개구부로 합치고 경계를 멀리언으로
    openings.sort(key=lambda o: (o["wall"], o["s0"]))
    merged = []
    for op in openings:
        if merged and merged[-1]["wall"] == op["wall"] and op["s0"] <= merged[-1]["s1"] + 60:
            m = merged[-1]
            m["mullions"].append((max(m["s1"], op["s0"]) + min(m["s1"], op["s0"])) / 2)
            m["s1"] = max(m["s1"], op["s1"])
        else:
            merged.append(op)
    openings = merged
    # 평면 창호 내부의 프레임 박스(짧은 선 쌍) → 중간 멀리언
    for op in openings:
        w = walls[op["wall"]]
        horiz = op["wall"] in ("S", "N")
        cand = defaultdict(int)
        for e in msp:
            if e.dxf.layer not in cfg["window_layers"] or e.dxftype() != "LINE":
                continue
            (x1, y1), (x2, y2) = _segments(e)[0]
            if horiz and abs(x1 - x2) < 1 and abs(y1 - y2) > 80:
                if (w["y0"] - 80 <= min(y1, y2) and max(y1, y2) <= w["y1"] + 80):
                    cand[round(x1)] += 1
            if not horiz and abs(y1 - y2) < 1 and abs(x1 - x2) > 80:
                if (w["x0"] - 80 <= min(x1, x2) and max(x1, x2) <= w["x1"] + 80):
                    cand[round(y1)] += 1
        ks = sorted(k for k in cand if op["s0"] + 200 < k < op["s1"] - 200)
        # 40~70 간격의 쌍 → 멀리언 중심
        i = 0
        while i < len(ks) - 1:
            if 30 <= ks[i + 1] - ks[i] <= 80:
                c = (ks[i] + ks[i + 1]) / 2
                if all(abs(c - m) > 100 for m in op["mullions"]):
                    op["mullions"].append(c)
                i += 2
            else:
                i += 1
        op["mullions"].sort()
    # 기둥
    cols = []
    for ins in msp.query("INSERT"):
        if ins.dxf.layer in cfg["column_block_layers"]:
            b = _bb(ins)
            if _inside(b, rect) and abs((b[2] - b[0]) - cfg["column_size"]) < 5 and abs((b[3] - b[1]) - cfg["column_size"]) < 5:
                cols.append((b[0], b[1]))
    # 캐노피: 외벽 밖으로 나간 폴리라인
    canopies = []
    xs = [walls["W"]["x0"], walls["E"]["x1"]]
    ys = [walls["S"]["y0"], walls["N"]["y1"]]
    for e in msp.query("LWPOLYLINE"):
        if e.dxf.layer not in cfg["canopy_layers"]:
            continue
        b = _bb(e)
        if not _inside(b, rect):
            continue
        pts = [(p[0], p[1]) for p in e.get_points()]
        if len(pts) >= 4 and (b[2] > max(xs) + 100 or b[3] > max(ys) + 100 or b[0] < min(xs) - 100 or b[1] < min(ys) - 100):
            canopies.append(pts)
    return {"walls": walls, "openings": openings, "columns": cols, "canopies": canopies,
            "grid_bbox": (min(xs), min(ys), max(xs), max(ys))}


# ---------------------------------------------------------------- elevations
def extract_elevation(msp, sheet, cfg):
    rect = sheet["bbox"]
    gl = None
    for e in msp.query("LINE"):
        if e.dxf.layer in cfg["ground_layers"]:
            b = _bb(e)
            if _inside(b, rect) and abs(b[1] - b[3]) < 1:
                if gl is None or (b[2] - b[0]) > gl[1]:
                    gl = (b[1], b[2] - b[0])
    gl = gl[0] if gl else None
    # 창호 (닫힌 폴리라인) 클러스터
    wboxes, inner = [], []
    for e in msp:
        if e.dxf.layer in cfg["elev_window_layers"]:
            b = _bb(e)
            if _inside(b, rect):
                wboxes.append(b)
                inner.append((e, b))
    clusters = _cluster_boxes(wboxes, gap=5)
    wins = []
    for c in clusters:
        # 클러스터 내부의 수평/수직선 쌍 → 트랜섬/멀리언
        hy, vx = defaultdict(int), defaultdict(int)
        for e, b in inner:
            if not _inside(b, c, 1):
                continue
            for (x1, y1), (x2, y2) in _segments(e):
                if abs(y1 - y2) < 1 and abs(x1 - x2) > 0.6 * (c[2] - c[0]):
                    hy[round(y1)] += 1
                if abs(x1 - x2) < 1 and abs(y1 - y2) > 0.6 * (c[3] - c[1]):
                    vx[round(x1)] += 1
        def pairs(d, lo, hi):
            ks = sorted(k for k in d if lo + 150 < k < hi - 150)
            out, i = [], 0
            while i < len(ks) - 1:
                if 30 <= ks[i + 1] - ks[i] <= 80:
                    out.append((ks[i] + ks[i + 1]) / 2); i += 2
                else:
                    i += 1
            return out
        wins.append({"x0": c[0], "x1": c[2], "y0": c[1], "y1": c[3],
                     "transoms": pairs(hy, c[1], c[3]), "mullions": pairs(vx, c[0], c[2])})
    # 외곽선(지붕) : 경사선
    slopes, horiz = [], []
    for e in msp:
        if e.dxf.layer not in cfg["elev_outline_layers"] or e.dxftype() not in ("LINE", "LWPOLYLINE"):
            continue
        b = _bb(e)
        if not _inside(b, rect):
            continue
        for (x1, y1), (x2, y2) in _segments(e):
            dx, dy = x2 - x1, y2 - y1
            L = math.hypot(dx, dy)
            if L < 300:
                continue
            if abs(dx) > 1 and abs(dy) > 1:
                slopes.append(((x1, y1), (x2, y2)))
            elif abs(dy) < 1:
                horiz.append((y1, min(x1, x2), max(x1, x2)))
    floor_h = []
    for e in msp:
        if e.dxf.layer in cfg["floor_layers"] and e.dxftype() in ("LINE", "LWPOLYLINE"):
            b = _bb(e)
            if _inside(b, rect):
                for (x1, y1), (x2, y2) in _segments(e):
                    if abs(y1 - y2) < 1:
                        floor_h.append((y1, min(x1, x2), max(x1, x2)))
    return {"gl": gl, "windows": wins, "slopes": slopes, "horiz": horiz, "floor_h": floor_h, "bbox": rect}


# ---------------------------------------------------------------- assemble spec
def build_spec(path, cfg=None):
    cfg = {**DEFAULT_CONFIG, **(cfg or {})}
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    sheets = find_sheets(doc)
    by = defaultdict(list)
    for s in sheets:
        by[s["kind"]].append(s)
    log = [f"시트 {len(sheets)}개: " + ", ".join(f"{s['title']}({s['scale']})" for s in sheets)]
    if not by["plan"]:
        raise RuntimeError("평면도 시트를 찾지 못했습니다.")
    plan = extract_plan(msp, by["plan"][0], cfg)
    gx0, gy0, gx1, gy1 = plan["grid_bbox"]
    W, D = gx1 - gx0, gy1 - gy0
    elev = {k: extract_elevation(msp, by[k][0], cfg) for k in ("elev_front", "elev_rear", "elev_left", "elev_right") if by[k]}

    # --- 정면 방향 판단: 문(개구부 가장 넓은) 이 있는 벽 = 정면
    walls = plan["walls"]
    widest = max(plan["openings"], key=lambda o: o["s1"] - o["s0"]) if plan["openings"] else None
    front = widest["wall"] if widest else "S"
    opp = {"S": "N", "N": "S", "E": "W", "W": "E"}
    # 정면을 바라볼 때 왼쪽/오른쪽 벽
    left_of = {"N": "E", "S": "W", "E": "S", "W": "N"}
    side_map = {"elev_front": front, "elev_rear": opp[front], "elev_left": left_of[front], "elev_right": opp[left_of[front]]}
    log.append(f"정면 = {front}벽 (가장 넓은 개구부 기준)")

    # --- 높이 정보
    FL = None
    plinth = cfg["default_plinth"]
    wall_h = cfg["default_wall_height"]
    roof = None
    for k, e in elev.items():
        if e["gl"] is None:
            continue
        side = side_map[k]
        # 지붕 경사선 → 박공 (측면 입면에서)
        if e["slopes"] and side in ("E", "W") and roof is None:
            ys = [p[1] for s in e["slopes"] for p in s]
            top = max(ys)
            # 상단선(가장 높이 닿는 선들)과 하단선 구분
            by_top = sorted(e["slopes"], key=lambda s: -max(s[0][1], s[1][1]))
            s_top = by_top[0]
            (x1, y1), (x2, y2) = s_top
            slope = abs((y2 - y1) / (x2 - x1))
            # 같은 기울기의 평행선 중 아래쪽 → 지붕 하단
            par = [s for s in e["slopes"] if abs(abs((s[1][1] - s[0][1]) / (s[1][0] - s[0][0])) - slope) < 0.02]
            ridge_top = max(max(s[0][1], s[1][1]) for s in par)
            ridge_bot = sorted(set(round(max(s[0][1], s[1][1])) for s in par))[0]
            xs_all = [p[0] for s in par for p in s]
            eave_ext = (min(xs_all), max(xs_all))
            eave_top = min(min(s[0][1], s[1][1]) for s in par if max(s[0][1], s[1][1]) >= ridge_top - 1)
            roof = {"type": "gable", "slope": slope, "ridge_top_gl": ridge_top - e["gl"],
                    "ridge_bot_gl": ridge_bot - e["gl"], "eave_top_gl": eave_top - e["gl"],
                    "eave_span": eave_ext[1] - eave_ext[0], "_side": side}
    # 장변 입면: 벽 최상단 수평선, FL
    for k, e in elev.items():
        side = side_map[k]
        if side in ("N", "S") and e["gl"] is not None:
            hz = [h for h in e["horiz"] if h[0] > e["gl"] + 1]
            fl_c = sorted(h[0] for h in e["floor_h"] if 0 < h[0] - e["gl"] <= 900 and h[2] - h[1] > 0.8 * W)
            if fl_c:
                plinth = round(fl_c[0] - e["gl"])
            # 지붕 하단(처마) 가로선: 가장 긴 수평선 중 GL+2000 이상
            long = sorted([h for h in hz if h[2] - h[1] > 0.8 * W and h[0] - e["gl"] > 2000], key=lambda h: h[0])
            if long:
                wall_h = round(long[0][0] - e["gl"] - plinth)
                roof_len = (long[0][1], long[0][2])
                if roof is not None:
                    roof["length_ext"] = roof_len
                    roof["_long_elev"] = k
            break
    FL = plinth
    log.append(f"GL→FL {plinth}mm, 벽높이(FL~처마) {wall_h}mm")

    # --- 입면 창호 높이 매칭
    def to_plan_s(k, x):
        """입면 x → 평면 해당 벽의 길이방향 좌표 (바라보는 방향 고려 미러)"""
        e = elev[k]; side = side_map[k]
        # 입면 내 건물 외곽: 벽 외곽 수평범위 = 입면 GL선 위 외벽선. 그리드 기준으로 맞춘다.
        return x
    for op in plan["openings"]:
        op["sill"], op["head"], op["transoms"] = cfg["default_sill"], cfg["default_head"], []
        op["_matched"] = False
    for k, e in elev.items():
        side = side_map[k]
        ops = [o for o in plan["openings"] if o["wall"] == side]
        if not ops or not e["windows"]:
            continue
        # 입면에서 건물폭(그리드) 위치 찾기: 창호들의 폭 패턴으로 미러/오프셋 결정
        horiz_wall = side in ("N", "S")
        g0, g1 = (gx0, gx1) if horiz_wall else (gy0, gy1)
        # 후보 변환: s = a*x + b, a=±1. 개구부 폭 매칭 오차가 최소인 것
        best = None
        for a in (1, -1):
            for w in e["windows"]:
                for o in ops:
                    if abs((w["x1"] - w["x0"]) - (o["s1"] - o["s0"])) > 150:
                        continue
                    b = (o["s0"] - w["x0"]) if a == 1 else (o["s0"] + w["x1"])
                    err, pairs = 0, []
                    for o2 in ops:
                        cands = []
                        for w2 in e["windows"]:
                            s0, s1 = sorted((a * w2["x0"] + b, a * w2["x1"] + b))
                            cands.append((abs(s0 - o2["s0"]) + abs(s1 - o2["s1"]), w2))
                        c = min(cands, key=lambda t: t[0])
                        err += c[0]; pairs.append((o2, c[1]))
                    if best is None or err < best[0]:
                        best = (err, a, b, pairs)
        if best is None:
            continue
        err, a, b, pairs = best
        for o, w in pairs:
            if abs((w["x1"] - w["x0"]) - (o["s1"] - o["s0"])) > 200:
                continue
            o["sill"] = round(w["y0"] - e["gl"] - plinth)
            o["head"] = round(w["y1"] - e["gl"] - plinth)
            o["transoms"] = [round(t - w["y0"]) for t in w["transoms"]]
            for m in w["mullions"]:
                s = a * m + b
                if all(abs(s - mm) > 100 for mm in o["mullions"]):
                    o["mullions"].append(s)
            o["mullions"].sort()
            o["_matched"] = k
        log.append(f"{sheet_title(by, k)} → {side}벽 창호 {len(pairs)}개 높이 매칭 (오차 {err:.0f}mm)")

    # --- 캐노피 높이 (장변 입면에서 벽 밖으로 튀어나온 얇은 수평 박스)
    canopies = []
    for pts in plan["canopies"]:
        z = None
        for k, e in elev.items():
            hz = sorted(set(round(h[0]) for h in e["horiz"] if e["gl"] is not None and plinth + 1500 < h[0] - e["gl"] < plinth + wall_h))
            for i in range(len(hz) - 1):
                if 100 <= hz[i + 1] - hz[i] <= 300:
                    z = (hz[i] - e["gl"], hz[i + 1] - e["gl"]); break
            if z:
                break
        if z:
            p0, p1 = pts[0], pts[-1]
            if abs(p0[0] - p1[0]) > 1 and abs(p0[1] - p1[1]) > 1:
                # 열린 폴리라인: 외벽 모서리를 지나 닫는다
                bx = plan["grid_bbox"]
                for cand in ((p1[0], p0[1]), (p0[0], p1[1])):
                    onb = (abs(cand[0] - bx[0]) < 2 or abs(cand[0] - bx[2]) < 2) and (abs(cand[1] - bx[1]) < 2 or abs(cand[1] - bx[3]) < 2)
                    if onb:
                        pts = pts + [cand]; break
            # 중복점 제거
            clean = []
            for p in pts:
                if not clean or math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 1:
                    clean.append(p)
            # 일직선 위 중간점 제거
            pts2 = []
            n = len(clean)
            for i in range(n):
                a, b, c = clean[i - 1], clean[i], clean[(i + 1) % n]
                cr = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
                if abs(cr) > 1e-3 * max(1, math.hypot(b[0] - a[0], b[1] - a[1]) * math.hypot(c[0] - b[0], c[1] - b[1])):
                    pts2.append(b)
            canopies.append({"outline": pts2, "z0": z[0], "z1": z[1]})

    # --- 좌표를 그리드 원점 기준으로 이동
    ox, oy = gx0, gy0
    def tx(v): return round(v - ox, 1)
    def ty(v): return round(v - oy, 1)
    spec = {
        "units": "mm",
        "source": path.split("/")[-1],
        "origin_dxf": [ox, oy],
        "ground_to_floor": plinth,
        "wall_height": wall_h,
        "frame": {"face": cfg["frame_face"], "depth": cfg["frame_depth"], "glass": cfg["glass_thickness"]},
        "slab": {"x0": tx(walls["S"]["x0"]), "x1": tx(walls["S"]["x1"]), "y0": ty(walls["S"]["y0"]), "y1": ty(walls["N"]["y1"])},
        "walls": [],
        "columns": [{"x": tx(x), "y": ty(y), "size": cfg["column_size"]} for x, y in plan["columns"]],
        "canopies": [{"outline": [[tx(x), ty(y)] for x, y in c["outline"]], "z0": c["z0"], "z1": c["z1"]} for c in canopies],
        "roof": None,
        "log": log,
    }
    for side, w in walls.items():
        horiz = side in ("S", "N")
        wall = {"side": side, "x0": tx(w["x0"]), "x1": tx(w["x1"]), "y0": ty(w["y0"]), "y1": ty(w["y1"]),
                "gable": (roof is not None and roof["type"] == "gable" and side in ("E", "W")), "openings": []}
        for o in plan["openings"]:
            if o["wall"] != side:
                continue
            f = tx if horiz else ty
            wall["openings"].append({"s0": f(o["s0"]), "s1": f(o["s1"]), "sill": o["sill"], "head": o["head"],
                                     "mullions": [f(m) for m in o["mullions"]], "transoms": o["transoms"],
                                     "from_elevation": bool(o["_matched"])})
        spec["walls"].append(wall)
    if roof:
        # 처마 내민: 측면 입면 경사 폭에서 계산
        mid = (spec["slab"]["y0"] + spec["slab"]["y1"]) / 2 if roof["_side"] in ("E", "W") else None
        mid = D / 2
        half = roof["eave_span"] / 2
        r = {"type": "gable", "ridge_axis": "x", "ridge_y": round(mid, 1),
             "y0": round(mid - half, 1), "y1": round(mid + half, 1),
             "slope": round(roof["slope"], 4),
             "ridge_top": round(roof["ridge_top_gl"], 1), "ridge_bottom": round(roof["ridge_bot_gl"], 1),
             "eave_top": round(roof["eave_top_gl"], 1)}
        if "length_ext" in roof:
            # 장변 입면은 미러될 수 있으므로 길이방향 내민은 대칭으로 본다
            L = roof["length_ext"][1] - roof["length_ext"][0]
            r["x0"], r["x1"] = round(W / 2 - L / 2, 1), round(W / 2 + L / 2, 1)
        else:
            r["x0"], r["x1"] = -300, W + 300
        spec["roof"] = r
    return spec


def sheet_title(by, k):
    return by[k][0]["title"] if by.get(k) else k


if __name__ == "__main__":
    s = build_spec(sys.argv[1])
    out = sys.argv[2] if len(sys.argv) > 2 else None
    txt = json.dumps(s, ensure_ascii=False, indent=1)
    if out:
        open(out, "w", encoding="utf-8").write(txt)
    print(txt)
