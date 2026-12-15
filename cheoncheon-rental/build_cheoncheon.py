"""천천면 공공임대 101동·102동 외부 투시도용 모델 생성 (도면 치수 수동 해독 + 입면 창호 좌표 추출값)
출력: model.rb (cad2skp\\emit_ruby 사용, 창호 유리·창틀만 재질)
좌표: mm, X=정면 좌→우, Y=정면(0)→배면, Z=GL 기준. 외벽 외곽면 기준."""
import json, math, os, sys
from shapely.geometry import Polygon
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "cad2skp"))
from emit_ruby import emit_ruby

T = 250            # 외벽 두께
F, DP, G = 60, 150, 24   # 창틀 60x150, 유리 24
FLS = [600, 3800, 7000]
ROOF = 10400
OV = 300           # 처마 내밀기
BRICK_TOP = 950    # 점토벽돌 치장쌓기 상단(GL 기준, 입면도 AR-BRSTD 해치)

def prism(path, name, tag, o, u, v, w, outer, holes=()):
    return {"path": path, "name": name, "tag": tag, "origin": list(o), "u": list(u), "v": list(v), "w": list(w),
            "outer": [list(p) for p in outer], "holes": [[list(p) for p in h] for h in holes]}

def rect(a0, b0, a1, b1):
    return [(a0, b0), (a1, b0), (a1, b1), (a0, b1)]

def add(v, k, s=1.0):
    return tuple(v[i] + k[i] * s for i in range(3))


class Building:
    def __init__(self, name, ox, outline_grid, off, roof):
        self.name, self.ox, self.off, self.roof = name, ox, off, roof
        P = Polygon(outline_grid)
        if not P.exterior.is_ccw:
            P = Polygon(list(P.exterior.coords)[::-1])
        self.P = P.buffer(off, join_style=2)
        self.solids = []
        self.edges = []
        c = list(self.P.exterior.coords)[:-1]
        if not Polygon(c).exterior.is_ccw:
            c = c[::-1]
        for i in range(len(c)):
            p, q = c[i], c[(i + 1) % len(c)]
            L = math.dist(p, q)
            if L < 1:
                continue
            u = ((q[0] - p[0]) / L, (q[1] - p[1]) / L, 0)
            n = (-u[1], u[0], 0)   # CCW → 왼쪽이 내부
            self.edges.append({"p": (p[0] + ox, p[1], 0), "q": q, "u": u, "n": n, "L": L, "holes": [], "i": i,
                               "side": "S" if n[1] > 0.9 else "N" if n[1] < -0.9 else "W" if n[0] > 0.9 else "E"})
        self.cnt = {}

    def B(self, *p):
        return [self.name] + list(p)

    def find_edge(self, side, a0, a1):
        """side 면에서 a(가로: S/N는 X, E/W는 Y, 그리드 좌표) 범위를 덮는 가장 바깥 벽"""
        m = (a0 + a1) / 2
        best = None
        for e in self.edges:
            if e["side"] != side:
                continue
            p, q = e["p"], e["q"]
            if side in "SN":
                lo, hi = sorted((p[0] - self.ox, q[0]))
                key = p[1] if side == "S" else -p[1]
            else:
                lo, hi = sorted((p[1], q[1]))
                key = -(p[0] - self.ox) if side == "E" else (p[0] - self.ox)
            if lo - 1 <= a0 and a1 <= hi + 1 and (best is None or key < best[0]):
                best = (key, e)
        if best is None:
            raise ValueError(f"{self.name}: {side} {a0}-{a1} 벽 없음")
        return best[1]

    def s_of(self, e, a):
        p = e["p"]
        coord = (p[0] - self.ox) if e["side"] in "SN" else p[1]
        return abs(a - coord)

    # ---------- 개구부 ----------
    def opening(self, kind, side, a0_out, a1_out, z0, z1, mull=(), trans=(), rail=False):
        a0, a1 = a0_out - self.off, a1_out - self.off      # 외곽(입면) 좌표 → 그리드
        e = self.find_edge(side, a0, a1)
        s0, s1 = sorted((self.s_of(e, a0), self.s_of(e, a1)))
        e["holes"].append(rect(s0, z0, s1, z1))
        self.cnt[side] = self.cnt.get(side, 0) + 1
        wn = f"{kind}_{side}{self.cnt[side]:02d}"
        grp = {"창": "Windows", "문": "Doors", "루버": "Louvers"}[kind]
        path = self.B(grp, wn)
        u, n, p = e["u"], e["n"], e["p"]
        up = (0, 0, 1)
        d_frame = T / 2 - DP / 2

        def member(nm, tag, a, b, za, zb, d0, dep):
            o = add(add(p, u, a), n, d0)
            o = (o[0], o[1], za)
            self.solids.append(prism(path, nm, tag, o, u, up, tuple(x * dep for x in n), rect(0, 0, b - a, zb - za)))

        if kind == "루버":
            ft = "루버"
            member("Frame_L", ft, s0, s0 + F, z0, z1, d_frame, DP)
            member("Frame_R", ft, s1 - F, s1, z0, z1, d_frame, DP)
            member("Frame_T", ft, s0 + F, s1 - F, z1 - F, z1, d_frame, DP)
            member("Frame_B", ft, s0 + F, s1 - F, z0, z0 + F, d_frame, DP)
            k, z = 0, z0 + F + 40
            while z + 20 < z1 - F:
                k += 1
                member(f"Slat_{k:02d}", ft, s0 + F, s1 - F, z, z + 20, d_frame + 20, 100)
                z += 100
            return
        ftag, gtag = ("창호-프레임", "창호-유리") if kind == "창" else ("문", "문")
        member("Frame_L", ftag, s0, s0 + F, z0, z1, d_frame, DP)
        member("Frame_R", ftag, s1 - F, s1, z0, z1, d_frame, DP)
        member("Frame_T", ftag, s0 + F, s1 - F, z1 - F, z1, d_frame, DP)
        if kind == "창":
            member("Frame_B", ftag, s0 + F, s1 - F, z0, z0 + F, d_frame, DP)
        xs = [s0 + F]
        for i, m in enumerate(sorted(mull)):
            member(f"Mullion_{i+1}", ftag, s0 + m - F / 2, s0 + m + F / 2, z0 + F, z1 - F, d_frame, DP)
            xs += [s0 + m - F / 2, s0 + m + F / 2]
        xs.append(s1 - F)
        cols = [(xs[i], xs[i + 1]) for i in range(0, len(xs), 2)]
        zb = z0 + F if kind == "창" else z0
        zs = [zb]
        for j, t in enumerate(sorted(trans)):
            for ci, (ca, cb) in enumerate(cols):
                member(f"Transom_{j+1}_{ci+1}", ftag, ca, cb, z0 + t - F / 2, z0 + t + F / 2, d_frame, DP)
            zs += [z0 + t - F / 2, z0 + t + F / 2]
        zs.append(z1 - F)
        rows = [(zs[i], zs[i + 1]) for i in range(0, len(zs), 2)]
        k = 0
        for ca, cb in cols:
            for ra, rb in rows:
                k += 1
                if kind == "창":
                    member(f"Glass_{k}", gtag, ca, cb, ra, rb, T / 2 - G / 2, G)
                else:
                    member(f"Leaf_{k}", gtag, ca, cb, ra, rb, T / 2 - 20, 40)
        if rail:   # 프랑스창 난간(창 하부 고정창 앞, 외벽면 밖 60)
            rp = self.B("Railings", wn)
            zt = z0 + trans[0] if trans else z0 + 900
            def rbar(nm, a, b, za, zb2, d0, dep):
                o = add(add(p, u, a), n, d0)
                o = (o[0], o[1], za)
                self.solids.append(prism(rp, nm, "난간", o, u, up, tuple(x * dep for x in n), rect(0, 0, b - a, zb2 - za)))
            rbar("Rail_Top", s0, s1, zt - 40, zt + 10, -90, 50)
            rbar("Rail_Bot", s0, s1, z0 + 60, z0 + 100, -80, 40)
            k, a = 0, s0 + 60
            while a + 20 < s1 - 40:
                k += 1
                rbar(f"Bar_{k:02d}", a, a + 20, z0 + 100, zt - 40, -75, 20)
                a += 110

    # ---------- 줄눈(입면도 H 레이어 선 → 벽면 위 10mm 띠, 5mm 돌출) ----------
    def joints(self, side, segs, zones=(), jw=10, jd=5):
        edges = [e for e in self.edges if e["side"] == side]
        def rng(e):
            p, q = e["p"], e["q"]
            if side in "SN":
                lo, hi = sorted((p[0] - self.ox, q[0]))
                key = p[1] if side == "S" else -p[1]
            else:
                lo, hi = sorted((p[1], q[1]))
                key = -(p[0] - self.ox) if side == "E" else (p[0] - self.ox)
            return lo, hi, key
        R = [(rng(e), e) for e in edges]
        def outer_at(a):
            best = None
            for (lo, hi, key), e in R:
                if lo + 20 < a < hi - 20 and (best is None or key < best[0]):
                    best = (key, e)
            return best[1] if best else None
        def place(e, s0, s1, z0, z1, nm):
            push = OV if (side != "S" and (z0 + z1) / 2 > ROOF + 50) else 0
            u, n, p = e["u"], e["n"], e["p"]
            o = add(add(p, u, s0), n, -jd - push)
            o = (o[0], o[1], z0)
            self.solids.append(prism(self.B("Joints", side), nm, "줄눈", o, u, (0, 0, 1), tuple(x * jd for x in n), rect(0, 0, s1 - s0, z1 - z0)))
        def cut(lo, hi, holes):
            parts = [(lo, hi)]
            for a, b in holes:
                nxt = []
                for x, y in parts:
                    if b <= x or a >= y:
                        nxt.append((x, y)); continue
                    if a > x: nxt.append((x, a))
                    if b < y: nxt.append((b, y))
                parts = nxt
            return [(x, y) for x, y in parts if y - x > 30]
        k = 0
        zoneS = {}      # edge id -> [(s0,s1,z0,z1)] 사이딩 구간(줄눈 없음)
        for a0, z0, a1, z1 in zones:
            g0, g1 = a0 - self.off, a1 - self.off
            for (lo, hi, _), e in R:
                x, y = max(lo, g0), min(hi, g1)
                if y - x > 50 and outer_at((x + y) / 2) is e:
                    s0, s1 = sorted((self.s_of(e, x), self.s_of(e, y)))
                    zoneS.setdefault(id(e), []).append((s0, s1, z0, z1))
        levels = {}     # (edge id, z) -> 원본 조각들
        for a0, z0, a1, z1 in segs:
            if abs(z0 - z1) < 1 and abs(a1 - a0) >= 150:          # 가로 줄눈
                z = z0
                a0, a1 = sorted((a0, a1))
                g0, g1 = a0 - self.off, a1 - self.off
                cuts = sorted(set([g0, g1] + [v for (lo, hi, _), _ in R for v in (lo, hi) if g0 < v < g1]))
                for x, y in zip(cuts, cuts[1:]):
                    e = outer_at((x + y) / 2)
                    if e is None: continue
                    s0, s1 = sorted((self.s_of(e, x), self.s_of(e, y)))
                    levels.setdefault((id(e), round(z)), [e, []])[1].append((s0, s1))
            elif abs(a0 - a1) < 1 and abs(z1 - z0) >= 150:        # 세로 줄눈
                g = a0 - self.off
                e = outer_at(g)
                if e is None: continue
                sc = self.s_of(e, g)
                z0, z1 = sorted((z0, z1))
                holes = [(h[0][1] - 20, h[2][1] + 20) for h in e["holes"] if h[0][0] - 20 < sc < h[1][0] + 20]
                holes += [(zz0, zz1) for (q0, q1, zz0, zz1) in zoneS.get(id(e), []) if q0 < sc < q1]
                holes.append((-1e9, BRICK_TOP + 5))          # 점토벽돌 치장쌓기 구간 안쪽 줄눈 없음
                for c0, c1 in cut(z0, z1, holes):
                    k += 1; place(e, sc - jw / 2, sc + jw / 2, c0, c1, f"J{k:04d}")
        for (eid, z), (e, pieces) in levels.items():
            if z < BRICK_TOP + 5:
                continue
            if z < ROOF - 20:     # 벽면: 입면도처럼 벽 끝까지 이어진 줄눈(창·사이딩 구간 제외)
                spans = [(0, e["L"])]
            else:                 # 박공면: 도면 선 그대로 (박공면이 있는 벽만)
                lo, hi, _ = rng(e)
                if side in "EW" and lo > 1000:        # 계단실 옆면 위는 경사지붕 → 박공면 없음
                    continue
                if side == "N" and e["p"][1] < max(x["p"][1] for x in edges) - 1:   # 배면은 계단실 박공만
                    continue
                spans = pieces
            holes = [(h[0][0] - 20, h[1][0] + 20) for h in e["holes"] if h[0][1] - 20 < z < h[2][1] + 20]
            holes += [(q0, q1) for (q0, q1, zz0, zz1) in zoneS.get(eid, []) if zz0 - 5 < z < zz1 + 5]
            for lo, hi in spans:
                for c0, c1 in cut(lo, hi, holes):
                    k += 1; place(e, c0, c1, z - jw / 2, z + jw / 2, f"J{k:04d}")
        # 점토벽돌 치장쌓기(GL~+950) 윗선 = 재료 경계 줄눈
        for (lo_, hi_, _), e in R:
            z = BRICK_TOP
            holes = [(h[0][0] - 20, h[1][0] + 20) for h in e["holes"] if h[0][1] - 20 < z < h[2][1] + 20]
            for c0, c1 in cut(0, e["L"], holes):
                k += 1; place(e, c0, c1, z - jw / 2, z + jw / 2, f"J{k:04d}")
        # 고밀도 섬유패널(8_줄눈 해치) 구간: 안쪽 줄눈 없이 다른 재료와의 경계선만
        for (lo_, hi_, _), e in R:
            for (q0, q1, zz0, zz1) in zoneS.get(id(e), []):
                hz = lambda z: [(h[0][0] - 20, h[1][0] + 20) for h in e["holes"] if h[0][1] - 20 < z < h[2][1] + 20]
                for z in (zz0, zz1):
                    for c0, c1 in cut(q0, q1, hz(z)):
                        k += 1; place(e, c0, c1, z - jw / 2, z + jw / 2, f"J{k:04d}")
                for sc in (q0, q1):
                    holes = [(h[0][1] - 20, h[2][1] + 20) for h in e["holes"] if h[0][0] - 20 < sc < h[1][0] + 20]
                    for c0, c1 in cut(zz0, zz1, holes):
                        k += 1; place(e, sc - jw / 2, sc + jw / 2, c0, c1, f"J{k:04d}")
        return k

    # ---------- 벽·바닥 ----------
    def walls(self, height_fn):
        for e in self.edges:
            H = height_fn(e)
            self.solids.append(prism(self.B("Walls"), f"Wall_{e['side']}{e['i']:02d}", "벽체", e["p"], e["u"], (0, 0, 1),
                                     tuple(x * T for x in e["n"]), rect(0, 0, e["L"], H), e["holes"]))

    def slabs(self):
        inner = self.P.buffer(-T + 1, join_style=2)
        pts = [(x + self.ox, y) for x, y in list(inner.exterior.coords)[:-1]]
        for z in FLS + [ROOF]:
            self.solids.append(prism(self.B("Slabs"), f"Slab_{z}", "슬래브", (0, 0, z - 200), (1, 0, 0), (0, 1, 0), (0, 0, 200), pts))

    # ---------- 지붕 ----------
    def gable_y(self, nm, x0, x1, ya, yb, yr, zr, slope, zw=ROOF, fascia=200):
        """용마루가 X방향인 박공(단면 YZ, X로 밀어냄). ya/yb=벽 외곽면, 처마 OV"""
        z = lambda y: zr - slope * abs(y - yr)
        za, zb = z(ya - OV), z(yb + OV)
        pts = [(ya - OV, za), (yr, zr), (yb + OV, zb), (yb + OV, zb - fascia), (yb, zb - fascia), (yb, zw), (ya, zw),
               (ya, za - fascia), (ya - OV, za - fascia)]
        pts = _clean(pts)
        self.solids.append(prism(self.B("Roof"), nm, "지붕", (x0 + self.ox, 0, 0), (0, 1, 0), (0, 0, 1), (x1 - x0, 0, 0), pts))

    def gable_x(self, nm, xa, xb, y0, y1, zp, ze_eave, zw=ROOF, ov=OV, fascia=200):
        """용마루가 Y방향인 박공(단면 XZ, Y로 밀어냄). xa/xb=벽 외곽면"""
        xc = (xa + xb) / 2
        slope = (zp - ze_eave) / ((xb - xa) / 2 + ov)
        z = lambda x: zp - slope * abs(x - xc)
        pts = [(xa - ov, z(xa - ov)), (xc, zp), (xb + ov, z(xb + ov)), (xb + ov, z(xb + ov) - fascia), (xb, z(xb + ov) - fascia),
               (xb, zw), (xa, zw), (xa, z(xa - ov) - fascia), (xa - ov, z(xa - ov) - fascia)]
        pts = [(x + self.ox, zz) for x, zz in _clean(pts)]
        self.solids.append(prism(self.B("Roof"), nm, "지붕", (0, y0, 0), (1, 0, 0), (0, 0, 1), (0, y1 - y0, 0), pts))


def _clean(pts):
    out = []
    for p in pts:
        if not out or math.dist(out[-1], p) > 1:
            out.append(p)
    if math.dist(out[0], out[-1]) < 1:
        out.pop()
    return out


JOINTS = json.load(open(os.path.join(HERE, "joints_from_elev.json"), encoding="utf-8"))
ZONES = json.load(open(os.path.join(HERE, "siding_zones.json"), encoding="utf-8"))


def add_joints(b, key):
    """입면도 줄눈: 정면(S)·우측면(E)·배면(N). 좌측면도가 없어 좌측면(W)은 우측면 줄눈을 그대로 적용"""
    J = JOINTS[key]
    for side, src in (("S", "S"), ("E", "E"), ("N", "N"), ("W", "E")):
        b.joints(side, J[src], ZONES[key][src])


def floors(fn):
    for k, fl in enumerate(FLS):
        fn(k, fl)


# ======================= 101동 =======================
def b101(ox=0):
    off = 197
    g = [(0, 0), (3900, 0), (3900, 1500), (8100, 1500), (8100, 0), (16200, 0), (16200, 1500), (20400, 1500), (20400, 0),
         (24300, 0), (24300, 11900), (16600, 11900), (16600, 14900), (7700, 14900), (7700, 11900), (0, 11900)]
    b = Building("101동", ox, g, off, None)
    WIN_Z = (425, 2615)
    def front(k, fl):
        for a0, a1 in [(529, 1159), (15329, 15959), (23429, 24059)]:
            b.opening("루버", "S", a0, a1, fl + 385, fl + 2615)
        for a0, a1 in [(1979, 3809), (12679, 14509), (20779, 22609)]:
            b.opening("창", "S", a0, a1, fl + 425, fl + 2615, mull=[915], trans=[885], rail=True)
        for a0, a1 in [(4929, 7359), (9129, 11559), (17229, 19659)]:
            b.opening("창", "S", a0, a1, fl + 425, fl + 2615, mull=[765, 1665], trans=[885], rail=True)
    def back(k, fl):
        for a0, a1 in [(21785, 23415), (1385, 3015)]:
            b.opening("창", "N", a0, a1, fl + 430, fl + 2615, mull=[815], trans=[890], rail=True)
        for a0, a1 in [(18035, 19865), (5135, 6965)]:
            b.opening("창", "N", a0, a1, fl + 1385, fl + 2615, mull=[908])
        if k == 0:
            b.opening("문", "N", 10235, 12665, fl, fl + 2515, mull=[600, 1830], trans=[2100])
        else:
            b.opening("창", "N", 10715, 12185, fl + 625, fl + 2575, trans=[1180])
    floors(front); floors(back)
    for z0, z1 in [(2800, 4800), (6000, 8000)]:      # 우측면 계단실 창
        b.opening("창", "E", 13045, 14565, z0, z1, trans=[1000])
    yf, yb = -off, 11900 + off
    yr, zr, sl = (yf + yb) / 2, 12794, 0.4
    def hfn(e):
        y = e["p"][1]
        if e["side"] == "S" and y > 0:      # 오목부 정면: 지붕 밑까지
            return ROOF
        return ROOF
    b.walls(hfn); b.slabs()
    add_joints(b, "101")
    xs = [(-off - OV, 3900 + off, yf), (3900 + off, 8100 - off, 1500 - off), (8100 - off, 16200 + off, yf),
          (16200 + off, 20400 - off, 1500 - off), (20400 - off, 24300 + off + OV, yf)]
    for i, (x0, x1, ya) in enumerate(xs):
        b.gable_y(f"Roof_Main_{i+1}", x0, x1, ya, yb, yr, zr, sl)
    b.gable_x("Roof_FrontGable", 8100 - off, 16200 + off, yf, yr, 12710, 10840)
    b.gable_x("Roof_Core", 7700 - off, 16600 + off, yb - 2500, 14900 + off + OV, 10400 + 0.4 * (4450 + off), 10400 - 0.4 * OV)
    return b


# ======================= 102동 =======================
def b102(ox):
    off = 55
    g = [(0, 0), (3300, 0), (3300, 1500), (10500, 1500), (10500, 0), (13800, 0), (13800, 11800), (10500, 11800),
         (10500, 14800), (2550, 14800), (2550, 11800), (0, 11800)]
    b = Building("102동", ox, g, off, None)
    def front(k, fl):
        for a0, a1 in [(1290, 3120), (10790, 12620)]:
            b.opening("창", "S", a0, a1, fl + 425, fl + 2615, mull=[915], trans=[885], rail=True)
        for a0, a1 in [(3940, 6370), (7540, 9970)]:
            b.opening("창", "S", a0, a1, fl + 425, fl + 2615, mull=[765, 1665], trans=[885], rail=True)
    def back(k, fl):
        for a0, a1 in [(11590, 13220), (690, 2320)]:
            b.opening("창", "N", a0, a1, fl + 430, fl + 2615, mull=[815], trans=[890], rail=True)
        if k == 0:
            b.opening("문", "N", 4890, 7320, fl, fl + 2515, mull=[600, 1830], trans=[2100])
        else:
            b.opening("창", "N", 5370, 6840, fl + 625, fl + 2575, trans=[1180])
    def right(k, fl):
        b.opening("루버", "E", 855, 1455, fl + 385, fl + 2615)
    floors(front); floors(back); floors(right)
    for z0, z1 in [(2800, 4800), (6000, 8000)]:
        b.opening("창", "E", 12945, 14465, z0, z1, trans=[1000])
    yf, yb = -off, 11800 + off
    yr, zr, sl = (yf + yb) / 2, 12794, 0.4
    b.walls(lambda e: ROOF); b.slabs()
    add_joints(b, "102")
    xs = [(-off - OV, 3300 + off, yf), (3300 + off, 10500 - off, 1500 - off), (10500 - off, 13800 + off + OV, yf)]
    for i, (x0, x1, ya) in enumerate(xs):
        b.gable_y(f"Roof_Main_{i+1}", x0, x1, ya, yb, yr, zr, sl)
    b.gable_x("Roof_FrontGable", 3300 + off, 10500 - off, 1500 - off, yr, 12370, 10800)
    b.gable_x("Roof_Core", 2550 - off, 10500 + off, yb - 2500, 14800 + off + OV, 10400 + 0.4 * (3975 + off), 10400 - 0.4 * OV)
    return b


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "model.rb")
    A = b101(0)
    Bb = b102(24300 + 197 * 2 + 15000)
    solids = A.solids + Bb.solids
    from collections import Counter
    print(len(solids), Counter(s["tag"] for s in solids))
    with open(out, "w", encoding="utf-8") as f:
        f.write(emit_ruby(solids, "천천면 공공임대 101동·102동"))
    json.dump(solids, open(os.path.splitext(out)[0] + "_solids.json", "w", encoding="utf-8"), ensure_ascii=False)
