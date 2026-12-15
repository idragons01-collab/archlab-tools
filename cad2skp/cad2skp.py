r"""
캐드 → 스케치업 변환기 (독립 실행)
==================================
캐드 도면(DWG, DXF, PDF)을 넣으면 스케치업 모델(.skp)을 만든다.
  - 더블클릭: 파일 선택 창이 뜸 (여러 개 고를 수 있음)
  - 끌어놓기: 도면 파일을 '변환하기.bat' 위에 끌어다 놓기
  - 명령: python cad2skp.py 도면.dxf [도면2.dwg 도면3.pdf ...] [--scale 100] [--base] [--no-launch]

변환 방식(자동 선택)
  1) 3D 모델: 사무소 도면 규칙(도곽 블록의 도면명·축척, 벽 COL / 창호 A-창호 / 입면 창호 WID 등 레이어)을 따르면
     평면·입면에서 벽체·창호·기둥·캐노피·지붕을 읽어 3D로 만든다.
  2) 도면 바탕: 규칙이 안 맞아 3D를 못 읽으면, 도면 선을 캐드 레이어별 태그로 스케치업 바닥에 실치수로 옮긴다
     (해치·치수 제외). 그 선 위에서 바로 밀고 당기기로 모델링한다. --base 로 이 방식을 직접 고를 수 있다.
  - PDF: 캐드에서 출력한 벡터 PDF의 선·문자를 DXF로 바꾼 뒤 위와 같이 처리. 축척은 PDF 안 '1/100' 문자로 찾고,
    없으면 1/100(--scale). 스캔한 그림 PDF는 선이 없어 변환할 수 없다.

결과(도면과 같은 폴더, 같은 이름이 있으면 _2, _3…):
  <도면이름>.skp               SketchUp이 새 창으로 열려 모델을 만들고 저장
  <도면이름>_스케치업\          spec.json(추출 스펙), model.rb(생성 스크립트), report.txt(추출 로그)

모델링 규칙(dxf2skp 엔진): 입면 재질 해치는 읽지 않음, 색·재질 지정 없이 태그로만 구분,
창호 프레임 60x150(외부·내부 모두), 유리 24. 재질은 창호 유리(창호_유리, 반투명)·창틀(창호_창틀)에만 넣는다.
DWG는 ODA File Converter(무료, opendesign.com)가 설치되어 있으면 DXF로 바꿔서 1)·2)로 처리한다.
없으면 SketchUp 자체 DWG 가져오기로 바탕 선을 넣는다(이때 크기 단위를 꼭 확인).
"""
from __future__ import annotations
import json, os, sys, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def pick_files():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        files = filedialog.askopenfilenames(title="스케치업으로 바꿀 캐드 도면을 고르세요",
                                            filetypes=[("캐드 도면", "*.dwg *.dxf *.pdf"), ("DWG", "*.dwg"), ("DXF", "*.dxf"), ("PDF", "*.pdf")])
        root.destroy()
        return list(files)
    except Exception:
        p = input("도면 파일 경로를 붙여넣으세요: ").strip().strip('"')
        return [p] if p else []


def unique_dir(path):
    if not os.path.exists(path):
        return path
    i = 2
    while os.path.exists(f"{path}_{i}"):
        i += 1
    return f"{path}_{i}"


def dwg_to_dxf(dwg, out_dir):
    try:
        from ezdxf.addons import odafc
    except Exception as e:
        raise RuntimeError(f"DWG 변환 모듈을 불러오지 못했습니다: {e}")
    if not odafc.is_installed():
        return None
    dxf = os.path.join(out_dir, os.path.splitext(os.path.basename(dwg))[0] + ".dxf")
    odafc.convert(dwg, dxf, version="R2018", replace=False)
    return dxf


def convert(path, launch=True, sketchup=None, scale=None, base=False):
    import dxf2skp
    from geometry import summarize
    import linework
    import skp_launch
    path = os.path.abspath(path)
    stem, ext = os.path.splitext(path)
    ext = ext.lower()
    if ext not in (".dxf", ".dwg", ".pdf"):
        raise RuntimeError("DWG, DXF, PDF 파일만 넣을 수 있습니다.")
    out = unique_dir(stem + "_스케치업")
    os.makedirs(out)
    rb = os.path.join(out, "model.rb")
    print(f"\n▶ {os.path.basename(path)}")
    report = []
    dxf = path
    if ext == ".pdf":
        import pdf2dxf
        dxf = os.path.join(out, os.path.basename(stem) + "_PDF변환.dxf")
        _, nseg = pdf2dxf.pdf_to_dxf(path, dxf, scale, log=lambda m: (print(m), report.append(m)))
        if nseg == 0:
            raise RuntimeError("PDF에 벡터 선이 없습니다(스캔 그림 PDF).")
    elif ext == ".dwg":
        dxf = dwg_to_dxf(path, out)
        if dxf:
            report.append(f"DWG → DXF (ODA File Converter): {dxf}")
        else:
            msg = "ODA File Converter가 없어 SketchUp 자체 DWG 가져오기로 도면 선을 넣습니다(크기 단위 확인 필요)."
            print("  " + msg); report.append(msg)
            with open(rb, "w", encoding="utf-8") as f:
                f.write(linework.emit_ruby_import(path))
    mode = None
    if dxf and not base:
        try:
            spec, solids = dxf2skp.run(dxf, out)
            mode = "3D"
            for line in spec.get("log", []):
                print("  " + line)
            print(f"  3D 모델 부재 {len(solids)}개: {summarize(solids)}")
            report.append("3D 모델: " + json.dumps(summarize(solids), ensure_ascii=False))
        except Exception as e:
            msg = f"3D 자동 추출 안 됨({e}) → 도면 바탕(선) 모델로 만듭니다."
            print("  " + msg); report.append(msg)
    if dxf and mode is None:
        by, n, capped = linework.collect(dxf)
        with open(rb, "w", encoding="utf-8") as f:
            f.write(linework.emit_ruby_lines(by, os.path.basename(path)))
        mode = "바탕"
        msg = f"도면 바탕: 레이어(태그) {len(by)}개, 선 {n}개" + (" — 너무 많아 일부만 넣음" if capped else "")
        print("  " + msg); report.append(msg)
    with open(os.path.join(out, "변환기록.txt"), "w", encoding="utf-8") as f:
        f.write(f"원본: {path}\n방식: {mode or 'SketchUp DWG 가져오기'}\n" + "\n".join(report) + "\n")
    print(f"  생성 스크립트: {rb}")
    if not launch:
        return None
    _, skp, log = skp_launch.launch(rb, stem + ".skp", sketchup)
    print(f"  결과(.skp): {skp}")
    return skp


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*")
    ap.add_argument("--no-launch", action="store_true", help=".rb까지만 만들고 SketchUp은 실행하지 않음")
    ap.add_argument("--sketchup", help="SketchUp.exe 경로(기본: 자동 탐색)")
    ap.add_argument("--scale", type=int, help="PDF 축척 분모(기본: PDF 안 '1/N' 문자, 없으면 100)")
    ap.add_argument("--base", action="store_true", help="3D 추출 없이 도면 바탕(선) 모델로")
    a = ap.parse_args()
    files = a.files or pick_files()
    if not files:
        print("고른 파일이 없습니다.")
        return 1
    print("캐드(DWG·DXF·PDF) → 스케치업 변환 (재질 해치·색 없음, 태그 구분, 창호 프레임 60x150, 재질은 창호 유리·창틀만)")
    fails = 0
    for f in files:
        try:
            convert(f, not a.no_launch, a.sketchup, a.scale, a.base)
        except Exception as e:
            fails += 1
            print(f"\n✖ {os.path.basename(f)}: {e}")
            traceback.print_exc(limit=2)
    print(f"\n완료: {len(files) - fails}개 성공, {fails}개 실패. SketchUp 창에서 모델이 만들어지고 .skp로 저장됩니다.")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
