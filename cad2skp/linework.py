"""
도면 바탕 모델(2D 선) — 자동 3D 추출이 안 되는 도면용
=====================================================
DXF 모델공간의 선(선·폴리선·호·원·스플라인, 블록은 분해)을 캐드 레이어 이름의 태그로 나눠
스케치업 바닥(Z=0)에 실치수(mm) 선으로 옮긴다. 해치·치수는 넣지 않는다(재질 해치 규칙).
스케치업에서 이 선 위에 바로 밀고 당기기로 모델링할 수 있다.
"""
from __future__ import annotations
import json

SKIP = {"HATCH", "DIMENSION", "MTEXT", "TEXT", "ATTRIB", "ATTDEF", "POINT", "SOLID", "WIPEOUT", "IMAGE", "LEADER",
        "MULTILEADER", "MLEADER", "VIEWPORT", "TOLERANCE"}


def collect(dxf_path, max_segments=400_000):
    import ezdxf
    from ezdxf import path as ezpath
    doc = ezdxf.readfile(dxf_path)
    by = {}
    n = 0

    def add(layer, pts):
        nonlocal n
        if len(pts) < 2:
            return
        by.setdefault(layer, []).append([[round(p[0], 1), round(p[1], 1)] for p in pts])
        n += len(pts) - 1

    def walk(entities, depth=0, parent_layer=None):
        for e in entities:
            if n > max_segments:
                return
            t = e.dxftype()
            lay = e.dxf.get("layer", "0")
            if lay == "0" and parent_layer:
                lay = parent_layer
            if t in SKIP:
                continue
            if t == "INSERT":
                if depth < 6:
                    try:
                        walk(e.virtual_entities(), depth + 1, lay)
                    except Exception:
                        pass
                continue
            if t == "LINE":
                add(lay, [e.dxf.start, e.dxf.end])
                continue
            try:
                p = ezpath.make_path(e)
                for sub in (p.sub_paths() if p.has_sub_paths else [p]):
                    add(lay, list(sub.flattening(distance=5)))
            except Exception:
                continue

    walk(doc.modelspace())
    xs = [q[0] for v in by.values() for pl in v for q in pl]
    ys = [q[1] for v in by.values() for pl in v for q in pl]
    if xs:
        ox, oy = min(xs), min(ys)
        for v in by.values():
            for pl in v:
                for q in pl:
                    q[0] = round(q[0] - ox, 1); q[1] = round(q[1] - oy, 1)
    return by, n, n > max_segments


def emit_ruby_lines(by, title="도면 바탕"):
    data = json.dumps(by, ensure_ascii=False, separators=(",", ":"))
    return f'''# -*- coding: utf-8 -*-
# {title} – 도면 선을 캐드 레이어별 태그로 옮긴 바탕 모델 (단위 mm, 색·재질 없음)
require 'json'
module CAD2SKP_LINES
  DATA = JSON.parse(<<'JSON_END')
{data}
JSON_END
  def self.build
    model = Sketchup.active_model
    model.start_operation("캐드 선 가져오기", true)
    begin
      model.options["UnitsOptions"]["LengthUnit"] = 2
      root = model.active_entities.add_group
      root.name = "도면 바탕"
      DATA.each do |layer, polys|
        g = root.entities.add_group
        g.name = layer
        g.layer = model.layers[layer] || model.layers.add(layer)
        polys.each do |pl|
          pts = pl.map {{ |x, y| Geom::Point3d.new(x.mm, y.mm, 0) }}
          begin
            g.entities.add_edges(pts)
          rescue StandardError
            nil
          end
        end
      end
      model.commit_operation
    rescue => ex
      model.abort_operation
      raise ex
    end
  end
end
CAD2SKP_LINES.build
'''


def emit_ruby_import(cad_path):
    """DWG를 파이썬으로 못 읽을 때: SketchUp 자체 가져오기(DWG/DXF 가져오기)"""
    p = cad_path.replace("\\", "/").replace('"', '\\"')
    return f'''# -*- coding: utf-8 -*-
# SketchUp 자체 DWG 가져오기 (단위는 SketchUp 가져오기 기본값 — 크기를 꼭 확인)
ok = Sketchup.active_model.import("{p}", false)
raise "SketchUp이 이 파일을 가져오지 못했습니다" unless ok
'''
