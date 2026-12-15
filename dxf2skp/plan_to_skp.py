"""
④ 스케치업 모델링: 지번 + 계획 조건 → 기획 매스 스케치업(.skp)
==============================================================
③ 지적도(계획안 작성)와 같은 계산(parcel_plan.compute: 최대 매스·정북 일조·주차)을 쓰고,
층별 다각형으로 벽체·창호(프레임 60x150 내외부)·슬래브·필로티 기둥을 만들어 SketchUp .skp로 저장한다.

  python plan_to_skp.py --addr "익산시 부송동 1287" --use 다가구 --area 333.1 --coverage 60 --far 230 --floors 4 --height 15
  python plan_to_skp.py --pnu 5214013400112870000 --geojson 지적.geojson ...   (저장한 지적, 키 불필요)
  python plan_to_skp.py --scheme 기획안.json                                    (직사각형 기획안 JSON, 지적 없이)

결과(같은 이름이 있으면 _2, _3…):
  <out-dir>/스케치업_계획안_<동><지번>.skp   ← SketchUp이 새 창으로 열려 만들고 저장
  <out-dir>/스케치업_계획안_<동><지번>.rb    ← 같은 모델 생성 스크립트(수동: Ruby 콘솔에서 load)
  <out-dir>/스케치업_계획안_<동><지번>_로그.txt
"""
from __future__ import annotations
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.abspath(os.path.join(HERE, ".."))                     # 클로드 폴더
PARCEL = os.path.join(ROOT, "AI협업", "tools", "parcel")
sys.path.insert(0, PARCEL)

from geometry import normalize, summarize  # noqa: E402
from emit_ruby import emit_ruby  # noqa: E402
from plan_mass import plan_solids  # noqa: E402
import skp_launch  # noqa: E402


def from_parcel(a):
    import parcel_plan as PP
    P = PP.P
    if a.geojson:
        feats = json.load(open(a.geojson, encoding="utf-8"))["features"]
        pnu = a.pnu or feats[0]["properties"].get("pnu")
        target = next(f for f in feats if f["properties"].get("pnu") == pnu)
    else:
        key = P.get_key()
        pnu = a.pnu
        if not pnu:
            if not a.addr:
                sys.exit("--addr 또는 --pnu가 필요합니다.")
            pnu, _ = P.find_pnu(a.addr, key, a.domain)
        tf = P.get_features({"attrFilter": f"pnu:=:{pnu}"}, key, a.domain)
        if not tf:
            sys.exit(f"PNU {pnu} 필지를 찾지 못했습니다.")
        target = tf[0]
        ring = P.rings_of(target["geometry"])[0]
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        r = a.radius
        feats = P.get_features({"geomFilter": f"BOX({min(xs) - r},{min(ys) - r},{max(xs) + r},{max(ys) + r})"},
                               key, a.domain)
        if not any(f["properties"].get("pnu") == pnu for f in feats):
            feats.append(target)
    neighbors = [f for f in feats if f["properties"].get("pnu") != pnu]
    props = target["properties"]
    title = props.get("addr") or a.addr or pnu
    jibun = (props.get("jibun") or "").split()[0] if props.get("jibun") else pnu[-8:]
    dong = (title.split()[-2] if len(title.split()) >= 2 else "")
    R = PP.compute(target, neighbors, a)
    return R, f"{dong}{jibun}", title


def from_scheme(path):
    """직사각형 기획안 JSON(planning_bridge 형식) → compute()와 같은 floors 구조"""
    sc = json.load(open(path, encoding="utf-8"))
    W, D = sc["footprint"]["width"], sc["footprint"]["depth"]
    nf, fh = sc.get("floors", 1), sc.get("floor_height", 3300)
    poly = [[0, 0], [W, 0], [W, D], [0, D]]
    m = 3000
    site = sc.get("site") or [[-m, -m], [W + m, -m], [W + m, D + m], [-m, D + m]]
    floors = [(i + 1, W * D / 1e6, not (i == 0 and sc.get("piloti")), (i + 1) * fh, 0, [poly]) for i in range(nf)]
    return {"site": site, "floors": floors, "park": [], "rows": []}, sc.get("name", "기획안"), sc.get("name", "기획안")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--addr")
    ap.add_argument("--pnu")
    ap.add_argument("--geojson")
    ap.add_argument("--scheme", help="직사각형 기획안 JSON(planning_bridge 형식)")
    ap.add_argument("--radius", type=float, default=40.0)
    ap.add_argument("--domain", default="http://localhost")
    ap.add_argument("--out-dir", default=os.path.join(os.path.expanduser("~"), "Desktop", "토지이용계획원"))
    ap.add_argument("--use", default="다가구", choices=["다가구", "단독", "근생", "다세대"])
    ap.add_argument("--zone", default="제2종일반주거지역")
    ap.add_argument("--coverage", type=float, default=60)
    ap.add_argument("--far", type=float, default=230)
    ap.add_argument("--floors", type=int, default=4)
    ap.add_argument("--height", type=float, default=15)
    ap.add_argument("--area", type=float)
    ap.add_argument("--side", type=float, default=0.5)
    ap.add_argument("--front", type=float, default=0.0)
    ap.add_argument("--floor-heights")
    ap.add_argument("--parapet", type=float, default=0.6)
    ap.add_argument("--sun-rule", default="old", choices=["old", "2026"])
    ap.add_argument("--no-sun", action="store_true")
    ap.add_argument("--stalls", type=int)
    ap.add_argument("--sketchup", help="SketchUp.exe 경로(기본: 자동 탐색)")
    ap.add_argument("--no-launch", action="store_true", help=".rb만 만들고 SketchUp은 실행하지 않음")
    a = ap.parse_args()

    if a.scheme:
        R, tag, title = from_scheme(a.scheme)
    else:
        R, tag, title = from_parcel(a)
    solids, n_win = plan_solids(R["site"], R["floors"], R.get("park"))
    solids = normalize(solids)

    os.makedirs(a.out_dir, exist_ok=True)
    skp = skp_launch.unique_path(os.path.join(a.out_dir, f"스케치업_계획안_{tag}.skp"))
    base = os.path.splitext(skp)[0]
    rb = base + ".rb"
    with open(rb, "w", encoding="utf-8") as f:
        f.write(emit_ruby(solids, f"스케치업 계획안 {title}"))
    with open(base + "_요약.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(R.get("rows", [])) + "\n\n부재: " + json.dumps(summarize(solids), ensure_ascii=False) + "\n")

    print(f"대상: {title}")
    for fno, ar, fc, zt, sd, polys in R["floors"]:
        print(f"  {fno}F {ar:,.2f}㎡ {'필로티' if (fno == 1 and not fc) else ''} 상단 {zt / 1000:.2f}m")
    print(f"부재 {len(solids)}개, 창호 {n_win}개: {summarize(solids)}")
    print(f"생성 스크립트: {rb}")
    if a.no_launch:
        return
    skp_launch.launch(rb, skp, a.sketchup)


if __name__ == "__main__":
    main()
