"""
SketchUp으로 .rb를 실행해 .skp 파일로 저장
==========================================
.skp는 SketchUp 전용 형식이라 파이썬만으로는 쓸 수 없다. 그래서 설치된 SketchUp을 새 창으로 열고
(-RubyStartup) 생성 스크립트(model.rb)를 실행한 뒤 .skp로 저장한다. 사용자가 열어 둔 다른 모델은 건드리지 않는다.

  python skp_launch.py model.rb 결과.skp [--sketchup "C:/Program Files/SketchUp/SketchUp 2026/SketchUp.exe"]

- 같은 이름의 .skp가 있으면 덮어쓰지 않고 _2, _3…을 붙인다.
- 끝나면 결과.skp 옆에 <이름>_로그.txt를 남긴다(성공/실패, 부재 수).
"""
from __future__ import annotations
import glob, os, subprocess, sys


def unique_path(path):
    if not os.path.exists(path):
        return path
    b, e = os.path.splitext(path)
    i = 2
    while os.path.exists(f"{b}_{i}{e}"):
        i += 1
    return f"{b}_{i}{e}"


def find_sketchup(explicit=None):
    if explicit and os.path.isfile(explicit):
        return explicit
    env = os.environ.get("SKETCHUP_EXE")
    if env and os.path.isfile(env):
        return env
    pats = [r"C:\Program Files\SketchUp\SketchUp 20*\SketchUp.exe",
            r"C:\Program Files\SketchUp\SketchUp*\SketchUp.exe",
            r"C:\Program Files (x86)\SketchUp\SketchUp 20*\SketchUp.exe"]
    found = []
    for p in pats:
        found += glob.glob(p)
    return sorted(set(found))[-1] if found else None


def _rb(s):
    return s.replace("\\", "/").replace('"', '\\"')


def write_startup(rb_path, skp_path):
    """SketchUp 시작 후 model.rb를 불러 모델을 만들고 .skp로 저장하는 시작 스크립트"""
    log = os.path.splitext(skp_path)[0] + "_로그.txt"
    st = os.path.splitext(skp_path)[0] + "_시작.rb"
    code = f'''# encoding: utf-8
# 자동 생성: SketchUp 시작 → 모델 생성 → .skp 저장 (dxf2skp/skp_launch.py)
module SkpLaunch
  RB  = "{_rb(os.path.abspath(rb_path))}"
  SKP = "{_rb(os.path.abspath(skp_path))}"
  LOG = "{_rb(os.path.abspath(log))}"
  @tries = 0
  def self.log(msg)
    File.open(LOG, "a:UTF-8") {{ |f| f.puts("#{{Time.now.strftime('%H:%M:%S')}} #{{msg}}") }}
  rescue StandardError
    nil
  end
  def self.run
    m = Sketchup.active_model
    if m.nil?
      @tries += 1
      return UI.start_timer(1.0, false) {{ run }} if @tries < 60
      return log("실패: 열린 모델이 없습니다(시작 화면에서 템플릿을 고른 뒤 다시 실행)")
    end
    skp = SKP
    i = 2
    while File.exist?(skp)
      skp = SKP.sub(/\\.skp\\z/i, "_#{{i}}.skp")
      i += 1
    end
    load RB
    begin
      Sketchup.send_action("viewIso:")
    rescue StandardError
      nil
    end
    m.active_view.zoom_extents
    groups = m.entities.grep(Sketchup::Group).size
    ok = m.save(skp)
    log(ok ? "저장 완료: #{{skp}} (최상위 그룹 #{{groups}}개, 태그 #{{m.layers.size}}개)" : "실패: 저장하지 못했습니다 #{{skp}}")
    Sketchup.status_text = "스케치업 모델 저장: #{{skp}}"
  rescue StandardError => e
    log("실패: #{{e.class}}: #{{e.message}} #{{(e.backtrace || []).first(3).join(' | ')}}")
    UI.messagebox("스케치업 모델 생성 실패: #{{e.message}}")
  end
end
UI.start_timer(2.0, false) {{ SkpLaunch.run }}
'''
    with open(st, "w", encoding="utf-8") as f:
        f.write(code)
    return st, log


def launch(rb_path, skp_path, sketchup=None, wait=False):
    exe = find_sketchup(sketchup)
    skp_path = unique_path(os.path.abspath(skp_path))
    st, log = write_startup(rb_path, skp_path)
    if not exe:
        print("SketchUp.exe를 찾지 못했습니다. --sketchup 으로 경로를 주거나 환경변수 SKETCHUP_EXE를 설정하세요.")
        print(f"수동: SketchUp에서 창 > Ruby 콘솔 → load \"{_rb(st)}\"")
        return None, skp_path, log
    print(f"SketchUp 실행: {exe}")
    print(f"저장 예정: {skp_path}")
    p = subprocess.Popen([exe, "-RubyStartup", os.path.abspath(st)])
    if wait:
        p.wait()
    return p, skp_path, log


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rb")
    ap.add_argument("skp")
    ap.add_argument("--sketchup")
    a = ap.parse_args()
    launch(a.rb, a.skp, a.sketchup)
