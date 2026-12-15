"""
건물 스펙(JSON) → 솔리드 목록(프리즘)
=====================================
모든 부재를 '평면 다각형(구멍 포함)을 한 방향으로 밀어낸 프리즘'으로 표현한다.
이렇게 하면 스케치업 Ruby(pushpull), Trimble 커넥터(GeometryInput) 어느 쪽으로도 똑같이 만들 수 있다.

좌표: mm, X=장변(동쪽+), Y=단변(북쪽+), Z=GL 기준 높이.

스펙 주요 키
- ground_to_floor : GL→FL (기초 높이)
- wall_height     : FL→처마(벽 상단)
- walls[]         : side(S/N/E/W), x0,x1,y0,y1 (평면 외곽), gable(박공벽 여부), openings[]
    openings[]    : s0,s1 (벽 길이방향 좌표), sill, head (FL 기준), mullions[] (길이방향 좌표), transoms[] (개구부 하단 기준)
- columns[]       : x,y (좌하단), size
- canopies[]      : outline[[x,y]...], z0,z1 (GL 기준)
- roof            : type=gable, ridge_axis='x', ridge_y, x0,x1,y0,y1, slope, ridge_top, ridge_bottom (GL 기준)
- frame           : face(60), depth(150), glass(24)
"""
from __future__ import annotations
import math


def prism(path, name, tag, origin, u, v, w, outer, holes=()):
    """origin + a*u + b*v 평면 위 다각형(outer, holes: [(a,b)...])을 w 벡터만큼 밀어낸 솔리드"""
    return {"path": list(path), "name": name, "tag": tag, "origin": list(origin), "u": list(u), "v": list(v),
            "w": list(w), "outer": [list(p) for p in outer], "holes": [[list(p) for p in h] for h in holes]}


def box(path, name, tag, x0, y0, z0, x1, y1, z1):
    return prism(path, name, tag, (x0, y0, z0), (1, 0, 0), (0, 1, 0), (0, 0, z1 - z0),
                 [(0, 0), (x1 - x0, 0), (x1 - x0, y1 - y0), (0, y1 - y0)])


def _area(poly):
    return 0.5 * sum(poly[i - 1][0] * poly[i][1] - poly[i][0] * poly[i - 1][1] for i in range(len(poly)))


def roof_underside(spec, y):
    r = spec["roof"]
    return r["ridge_bottom"] - r["slope"] * abs(y - r["ridge_y"])


def build_solids(spec):
    out = []
    FL = spec["ground_to_floor"]
    fr = spec.get("frame", {"face": 60, "depth": 150, "glass": 24})
    F, Dp, G = fr["face"], fr["depth"], fr["glass"]
    roof = spec.get("roof")
    B = ["Building"]

    # 기초(GL~FL)
    s = spec["slab"]
    out.append(box(B, "Foundation_GL_FL", "기초", s["x0"], s["y0"], 0, s["x1"], s["y1"], FL))

    # 벽 + 창호
    win_no = {"N": 0, "S": 0, "E": 0, "W": 0}
    for w in spec["walls"]:
        side = w["side"]
        horiz = side in ("S", "N")
        # 벽 상단: 박공이 아니면 지붕 하단(외부면)에 맞춤
        top = FL + spec["wall_height"]
        if roof and roof["type"] == "gable" and not w.get("gable"):
            yo = w["y0"] if side == "S" else w["y1"]
            top = min(top, roof_underside(spec, yo)) if side in ("S", "N") else top
        if horiz:
            a0, a1 = w["x0"], w["x1"]
            t0, t1 = w["y0"], w["y1"]
            outer = [(a0, FL), (a1, FL), (a1, top), (a0, top)]
        else:
            a0, a1 = w["y0"], w["y1"]
            t0, t1 = w["x0"], w["x1"]
            if w.get("gable") and roof:
                rp = [(a0, FL), (a1, FL), (a1, roof_underside(spec, a1))]
                if a0 < roof["ridge_y"] < a1:
                    rp.append((roof["ridge_y"], roof["ridge_bottom"]))
                rp.append((a0, roof_underside(spec, a0)))
                outer = rp
            else:
                outer = [(a0, FL), (a1, FL), (a1, top), (a0, top)]
        holes = []
        for o in w["openings"]:
            z0, z1 = FL + o["sill"], FL + o["head"]
            holes.append([(o["s0"], z0), (o["s0"], z1), (o["s1"], z1), (o["s1"], z0)])  # CW
        if horiz:
            org, u, v, wv = (0, t0, 0), (1, 0, 0), (0, 0, 1), (0, t1 - t0, 0)
        else:
            org, u, v, wv = (t0, 0, 0), (0, 1, 0), (0, 0, 1), (t1 - t0, 0, 0)
        out.append(prism(B + ["Walls"], f"Wall_{side}", "벽체", org, u, v, wv, outer, holes))

        # 창호: 프레임 보이는 폭 60 x 깊이 150, 벽 중심에 맞춰 내외부로 돌출
        tc = (t0 + t1) / 2
        d0 = tc - Dp / 2
        for o in w["openings"]:
            win_no[side] += 1
            wp = B + ["Windows", f"Window_{side}{win_no[side]}"]
            z0, z1 = FL + o["sill"], FL + o["head"]
            s0, s1 = o["s0"], o["s1"]
            members = []  # (name, a0, a1, zlo, zhi)
            members.append(("Frame_Jamb_L", s0, s0 + F, z0, z1))
            members.append(("Frame_Jamb_R", s1 - F, s1, z0, z1))
            members.append(("Frame_Head", s0 + F, s1 - F, z1 - F, z1))
            members.append(("Frame_Sill", s0 + F, s1 - F, z0, z0 + F))
            # 세로 멀리언
            xs = [s0 + F]
            for i, m in enumerate(sorted(o.get("mullions", []))):
                members.append((f"Mullion_V{i+1}", m - F / 2, m + F / 2, z0 + F, z1 - F))
                xs += [m - F / 2, m + F / 2]
            xs.append(s1 - F)
            cols = [(xs[i], xs[i + 1]) for i in range(0, len(xs), 2)]
            # 가로 트랜섬 (멀리언 사이로 분할)
            zs = [z0 + F]
            for j, t in enumerate(sorted(o.get("transoms", []))):
                zc = z0 + t
                for ci, (ca, cb) in enumerate(cols):
                    members.append((f"Transom_H{j+1}_{ci+1}", ca, cb, zc - F / 2, zc + F / 2))
                zs += [zc - F / 2, zc + F / 2]
            zs.append(z1 - F)
            rows = [(zs[i], zs[i + 1]) for i in range(0, len(zs), 2)]
            for (nm, a, b, zl, zh) in members:
                if horiz:
                    out.append(box(wp, nm, "창호-프레임", a, d0, zl, b, d0 + Dp, zh))
                else:
                    out.append(box(wp, nm, "창호-프레임", d0, a, zl, d0 + Dp, b, zh))
            gk = 0
            for (ca, cb) in cols:
                for (zl, zh) in rows:
                    gk += 1
                    g0 = tc - G / 2
                    if horiz:
                        out.append(box(wp, f"Glass_{gk}", "창호-유리", ca, g0, zl, cb, g0 + G, zh))
                    else:
                        out.append(box(wp, f"Glass_{gk}", "창호-유리", g0, ca, zl, g0 + G, cb, zh))

    # 기둥
    top_c = FL + spec["wall_height"]
    for i, c in enumerate(spec.get("columns", [])):
        zt = min(top_c, roof_underside(spec, c["y"] + c["size"] / 2)) if roof and roof["type"] == "gable" else top_c
        out.append(box(B + ["Columns"], f"Column_{i+1:02d}", "기둥", c["x"], c["y"], FL, c["x"] + c["size"], c["y"] + c["size"], zt))

    # 캐노피
    for i, c in enumerate(spec.get("canopies", [])):
        pts = [tuple(p) for p in c["outline"]]
        if _area(pts) < 0:
            pts = pts[::-1]
        out.append(prism(B, f"Canopy_{i+1}", "캐노피", (0, 0, c["z0"]), (1, 0, 0), (0, 1, 0), (0, 0, c["z1"] - c["z0"]), pts))

    # 지붕 (박공): 단면을 X방향으로 밀어냄
    if roof and roof["type"] == "gable":
        y0, y1, yr = roof["y0"], roof["y1"], roof["ridge_y"]
        sl = roof["slope"]
        rt, rb = roof["ridge_top"], roof["ridge_bottom"]
        prof = [(y0, rb - sl * (yr - y0)), (y1, rb - sl * (y1 - yr)), (y1, rt - sl * (y1 - yr)),
                (yr, rt), (y0, rt - sl * (yr - y0)), (yr, rb)]
        # 순서 정리: 바깥 윤곽 (반시계) – 하단 V자 포함
        prof = [(y0, rt - sl * (yr - y0)), (y0, rb - sl * (yr - y0)), (yr, rb),
                (y1, rb - sl * (y1 - yr)), (y1, rt - sl * (y1 - yr)), (yr, rt)]
        out.append(prism(B, "Roof_Gable", "지붕", (roof["x0"], 0, 0), (0, 1, 0), (0, 0, 1),
                         (roof["x1"] - roof["x0"], 0, 0), prof))
    if roof and roof["type"] == "flat":
        out.append(box(B, "Roof_Flat", "지붕", roof["x0"], roof["y0"], roof["z"], roof["x1"], roof["y1"], roof["z"] + roof.get("thickness", 200)))
    # 층 슬래브 (기획안 다층 매스)
    if spec.get("floor_slabs"):
        wd = {w["side"]: w for w in spec["walls"]}
        ix0, ix1, iy0, iy1 = wd["W"]["x1"], wd["E"]["x0"], wd["S"]["y1"], wd["N"]["y0"]
        for i, fz in enumerate(spec["floor_slabs"]):
            out.append(box(B + ["Floors"], f"Slab_{i+2}F", "슬래브", ix0, iy0, fz - 200, ix1, iy1, fz))
    return out


def summarize(solids):
    from collections import Counter
    return dict(Counter(s["tag"] for s in solids))


def normalize(solids):
    """외곽선은 w 방향에서 볼 때 반시계, 구멍은 시계방향이 되도록 정리 (면 방향이 바깥을 향하게)"""
    for s in solids:
        u, v, w = s["u"], s["v"], s["w"]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        sgn = 1 if (n[0] * w[0] + n[1] * w[1] + n[2] * w[2]) > 0 else -1
        if _area(s["outer"]) * sgn < 0:
            s["outer"] = s["outer"][::-1]
        s["holes"] = [h if _area(h) * sgn < 0 else h[::-1] for h in s["holes"]]
    return solids


def to_world(s, a, b, top=False):
    o, u, v, w = s["origin"], s["u"], s["v"], s["w"]
    k = 1 if top else 0
    return [o[i] + a * u[i] + b * v[i] + k * w[i] for i in range(3)]
