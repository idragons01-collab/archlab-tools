"""
기획업무 프로그램 연결부 (대지 → 법규검토 → 기획안 → [스케치업] 버튼)
=====================================================================
기획 프로그램이 만든 '기획안 매스' 를 dxf2skp 스펙으로 바꿔 같은 형상 생성기로 스케치업을 만든다.
기획 프로그램 쪽에서는 아래 둘 중 하나만 호출하면 된다.

  1) 파이썬에서:   from planning_bridge import scheme_to_skp
                   scheme_to_skp(scheme_dict, out_dir)
  2) 다른 언어/웹:  기획안 JSON 파일을 저장한 뒤
                   python planning_bridge.py scheme.json -o out

scheme(기획안) JSON 예시
{
  "name": "익산 금강동 기획안 A",
  "footprint": {"width": 12000, "depth": 9000},   # mm, 건축면적 직사각형 (다각형은 추후)
  "floors": 3, "floor_height": 3300,
  "ground_to_floor": 300,
  "roof": "flat",                                    # flat | gable
  "wall_thickness": 200,
  "window": {"width": 1800, "sill": 900, "head": 2400, "spacing": 3000},
  "entrance": {"side": "S", "width": 1800}           # 주출입구
}
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def scheme_to_spec(sc):
    W, D = sc["footprint"]["width"], sc["footprint"]["depth"]
    t = sc.get("wall_thickness", 200)
    nf, fh = sc.get("floors", 1), sc.get("floor_height", 3300)
    FL = sc.get("ground_to_floor", 300)
    win = sc.get("window", {"width": 1800, "sill": 900, "head": 2400, "spacing": 3000})
    ent = sc.get("entrance", {"side": "S", "width": 1800})
    H = nf * fh
    walls = {
        "S": {"x0": 0, "x1": W, "y0": 0, "y1": t},
        "N": {"x0": 0, "x1": W, "y0": D - t, "y1": D},
        "W": {"x0": 0, "x1": t, "y0": t, "y1": D - t},
        "E": {"x0": W - t, "x1": W, "y0": t, "y1": D - t},
    }
    spec_walls = []
    for side, w in walls.items():
        L0, L1 = (w["x0"], w["x1"]) if side in ("S", "N") else (w["y0"], w["y1"])
        L = L1 - L0
        n = max(0, int((L - 600) // win["spacing"]))
        ops = []
        for f in range(nf):
            base = f * fh
            centers = [L0 + L / 2 + (i - (n - 1) / 2) * win["spacing"] for i in range(n)]
            for k, c in enumerate(centers):
                if f == 0 and side == ent["side"] and k == len(centers) // 2:
                    ops.append({"s0": c - ent["width"] / 2, "s1": c + ent["width"] / 2, "sill": 30, "head": 2400,
                                "mullions": [c], "transoms": []})
                    continue
                ops.append({"s0": c - win["width"] / 2, "s1": c + win["width"] / 2,
                            "sill": base + win["sill"], "head": base + win["head"], "mullions": [], "transoms": []})
        gable = sc.get("roof") == "gable" and side in ("E", "W")
        spec_walls.append({"side": side, **w, "gable": gable, "openings": ops})
    spec = {"units": "mm", "source": sc.get("name", "기획안"), "ground_to_floor": FL, "wall_height": H,
            "frame": {"face": 60, "depth": 150, "glass": 24},
            "slab": {"x0": 0, "x1": W, "y0": 0, "y1": D}, "walls": spec_walls, "columns": [], "canopies": [],
            "floor_slabs": [FL + f * fh for f in range(1, nf)],
            "log": [f"기획안 매스 {W}x{D}, {nf}층, 층고 {fh}"]}
    if sc.get("roof") == "gable":
        slope = sc.get("roof_slope", 0.5)
        over = 300
        rb = FL + H + slope * (D / 2)
        spec["roof"] = {"type": "gable", "ridge_axis": "x", "ridge_y": D / 2, "x0": -over, "x1": W + over,
                        "y0": -over, "y1": D + over, "slope": slope, "ridge_bottom": rb, "ridge_top": rb + 250}
    else:
        spec["roof"] = {"type": "flat", "x0": 0, "y0": 0, "x1": W, "y1": D, "z": FL + H, "thickness": 200}
    return spec


def scheme_to_skp(scheme, out_dir="out"):
    from dxf2skp import run
    return run(spec=scheme_to_spec(scheme), outdir=out_dir)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("scheme"); ap.add_argument("-o", "--out", default="out")
    a = ap.parse_args()
    spec, solids = scheme_to_skp(json.load(open(a.scheme, encoding="utf-8")), a.out)
    print("\n".join(spec["log"]), len(solids), "부재")
