"""
dxf2skp – 도면(DXF)을 넣으면 스케치업 모델까지
사용법:
  python dxf2skp.py 도면.dxf  [-o 출력폴더] [--config config.json] [--spec spec.json]
결과:
  출력폴더/spec.json        추출된 건물 스펙 (검토·수정 후 --spec 로 다시 넣을 수 있음)
  출력폴더/model.rb         SketchUp 데스크톱 Ruby 콘솔에서 load 하면 모델 생성
  출력폴더/connector.py     Trimble SketchUp 커넥터(build_model)용 코드
  출력폴더/report.txt       추출 로그
  --skp 결과.skp            설치된 SketchUp을 새 창으로 열어 model.rb를 실행하고 .skp로 저장(덮어쓰지 않음)
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from extract import build_spec
from geometry import build_solids, normalize, summarize
from emit_ruby import emit_ruby
from emit_connector import emit_connector_code


def run(dxf=None, outdir="out", config=None, spec=None):
    os.makedirs(outdir, exist_ok=True)
    if spec is None:
        spec = build_spec(dxf, config)
    solids = normalize(build_solids(spec))
    with open(os.path.join(outdir, "spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=1)
    with open(os.path.join(outdir, "model.rb"), "w", encoding="utf-8") as f:
        f.write(emit_ruby(solids, spec.get("source", "model")))
    with open(os.path.join(outdir, "connector.py"), "w", encoding="utf-8") as f:
        f.write(emit_connector_code(solids))
    with open(os.path.join(outdir, "report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(spec.get("log", [])) + "\n부재: " + json.dumps(summarize(solids), ensure_ascii=False) + "\n")
    return spec, solids


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dxf", nargs="?")
    ap.add_argument("-o", "--out", default="out")
    ap.add_argument("--config")
    ap.add_argument("--spec")
    ap.add_argument("--skp", help="결과 .skp 경로 — SketchUp을 실행해 저장")
    ap.add_argument("--sketchup", help="SketchUp.exe 경로(기본: 자동 탐색)")
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding="utf-8")) if a.config else None
    sp = json.load(open(a.spec, encoding="utf-8")) if a.spec else None
    spec, solids = run(a.dxf, a.out, cfg, sp)
    print("\n".join(spec.get("log", [])))
    print("부재:", summarize(solids))
    if a.skp:
        import skp_launch
        skp_launch.launch(os.path.join(a.out, "model.rb"), a.skp, a.sketchup)
