"""
기획안 매스(층별 다각형) → 솔리드 목록(프리즘)
==============================================
③ 지적도(계획안 작성)와 같은 계산(parcel_plan.compute)의 층별 다각형을 받아
스케치업에서 벽체·창호·슬래브·필로티 기둥이 있는 기획 매스를 만든다.

모델링 규칙(dxf2skp와 같음)
- 재질 해치·색 지정 없음. 태그로만 구분: 대지, 주차, 기둥, 벽체, 창호-프레임, 창호-유리, 슬래브, 지붕
- 창호 프레임: 보이는 폭 60 x 깊이 150, 벽 중심에 맞춰 외부·내부로 돌출(외부/내부 모두 보임), 유리 24
좌표: mm, 대상 필지 왼쪽 아래(정수 m) 원점, Z=GL.
"""
from __future__ import annotations
import math

from geometry import prism, box, _area

WALL_T = 200       # 벽 두께
SLAB_T = 200       # 슬래브 두께
COL = 400          # 필로티 기둥 각
WIN = {"width": 1800, "sill": 900, "head": 2400, "spacing": 3000, "min_edge": 2400}
FR = {"face": 60, "depth": 150, "glass": 24}


def _ccw(poly):
    pts = [tuple(map(float, p[:2])) for p in poly]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts if _area(pts) > 0 else pts[::-1]


def _edge_frame(A, B):
    L = math.hypot(B[0] - A[0], B[1] - A[1])
    u = ((B[0] - A[0]) / L, (B[1] - A[1]) / L)
    n = (-u[1], u[0])  # 반시계 다각형에서 왼쪽 = 안쪽
    return L, u, n


def _window_slots(L, win):
    """벽 길이 L에 창 중심 위치 목록(가운데 정렬, 간격 spacing)"""
    if L < win["min_edge"]:
        return []
    n = max(1, int((L - 600) // win["spacing"]))
    w = min(win["width"], L - 600)
    return [(L / 2 + (i - (n - 1) / 2) * win["spacing"], w) for i in range(n)]


def _wall_with_windows(out, path, name, A, B, z0, z1, win, t=WALL_T, fr=FR):
    """다각형 변 A→B 위에 두께 t 벽(안쪽으로)과 창호(프레임 60x150, 유리 24)"""
    L, u, n = _edge_frame(A, B)
    if L < 50:
        return 0
    F, Dp, G = fr["face"], fr["depth"], fr["glass"]
    h = z1 - z0
    slots = _window_slots(L, win) if h >= win["head"] + 100 else []
    holes, wins = [], []
    for c, w in slots:
        s0, s1 = c - w / 2, c + w / 2
        zl, zh = z0 + win["sill"], z0 + win["head"]
        holes.append([(s0, zl), (s0, zh), (s1, zh), (s1, zl)])
        wins.append((s0, s1, zl, zh))
    org = (A[0], A[1], 0)
    out.append(prism(path + ["Walls"], name, "벽체", org, (u[0], u[1], 0), (0, 0, 1),
                     (n[0] * t, n[1] * t, 0), [(0, z0), (L, z0), (L, z1), (0, z1)], holes))
    tc = t / 2
    for k, (s0, s1, zl, zh) in enumerate(wins, 1):
        wp = path + ["Windows", f"{name}_W{k}"]
        members = [("Frame_Jamb_L", s0, s0 + F, zl, zh), ("Frame_Jamb_R", s1 - F, s1, zl, zh),
                   ("Frame_Head", s0 + F, s1 - F, zh - F, zh), ("Frame_Sill", s0 + F, s1 - F, zl, zl + F)]
        mid = (s0 + s1) / 2
        if s1 - s0 > 1500:  # 넓은 창은 가운데 멀리언
            members.append(("Mullion_V1", mid - F / 2, mid + F / 2, zl + F, zh - F))
            cols = [(s0 + F, mid - F / 2), (mid + F / 2, s1 - F)]
        else:
            cols = [(s0 + F, s1 - F)]
        d0 = tc - Dp / 2
        for nm, a0, a1, b0, b1 in members:
            o = (A[0] + u[0] * a0 + n[0] * d0, A[1] + u[1] * a0 + n[1] * d0, 0)
            out.append(prism(wp, nm, "창호-프레임", o, (u[0], u[1], 0), (0, 0, 1), (n[0] * Dp, n[1] * Dp, 0),
                             [(0, b0), (a1 - a0, b0), (a1 - a0, b1), (0, b1)]))
        g0 = tc - G / 2
        for gi, (a0, a1) in enumerate(cols, 1):
            o = (A[0] + u[0] * a0 + n[0] * g0, A[1] + u[1] * a0 + n[1] * g0, 0)
            out.append(prism(wp, f"Glass_{gi}", "창호-유리", o, (u[0], u[1], 0), (0, 0, 1), (n[0] * G, n[1] * G, 0),
                             [(0, zl + F), (a1 - a0, zl + F), (a1 - a0, zh - F), (0, zh - F)]))
    return len(wins)


def _flat(path, name, tag, poly, z0, z1):
    return prism(path, name, tag, (0, 0, z0), (1, 0, 0), (0, 1, 0), (0, 0, z1 - z0), poly)


def plan_solids(site, floors, park=(), win=None, piloti_cols=True):
    """site: 대지 다각형 [[x,y]...] (mm)
    floors: [(fno, area, far_counted, z_top, sun_dist, polys), ...]  (parcel_plan.compute()['floors'])
    park: 주차 구획 다각형 목록"""
    win = win or WIN
    out, B = [], ["Building"]
    out.append(_flat(["Site"], "대지", "대지", _ccw(site), -50, 0))
    for i, pg in enumerate(park or [], 1):
        out.append(_flat(["Site", "Parking"], f"주차_{i}", "주차", _ccw(pg), 0, 10))
    z_bot, n_win = 0.0, 0
    for idx, (fno, ar, fc, zt, sd, polys) in enumerate(floors):
        zt = float(zt)
        fp = B + [f"{fno}F"]
        pil = (fno == 1 and not fc)
        for j, pg in enumerate(polys, 1):
            pts = _ccw(pg)
            sfx = "" if len(polys) == 1 else f"_{j}"
            if pil and piloti_cols:
                # 필로티: 꼭짓점 기둥 + 위층 바닥 슬래브만
                for k, (x, y) in enumerate(pts, 1):
                    # 기둥은 꼭짓점에서 안쪽으로 붙임(두 변의 안쪽 방향 평균)
                    A, P, C = pts[k - 2], (x, y), pts[k % len(pts)]
                    _, u1, n1 = _edge_frame(A, P)
                    _, u2, n2 = _edge_frame(P, C)
                    cx = x + (n1[0] + n2[0]) * COL / 2
                    cy = y + (n1[1] + n2[1]) * COL / 2
                    out.append(box(fp + ["Columns"], f"Column_{k:02d}{sfx}", "기둥",
                                   cx - COL / 2, cy - COL / 2, z_bot, cx + COL / 2, cy + COL / 2, zt - SLAB_T))
            else:
                for k in range(len(pts)):
                    A, Bp = pts[k], pts[(k + 1) % len(pts)]
                    n_win += _wall_with_windows(out, fp, f"Wall_{fno}F_{k + 1}{sfx}", A, Bp, z_bot, zt - SLAB_T, win)
            last = idx == len(floors) - 1
            out.append(_flat(fp + ["Slab"], f"Slab_{fno}F_top{sfx}", "지붕" if last else "슬래브", pts, zt - SLAB_T, zt))
        z_bot = zt
    return out, n_win
