"""솔리드 목록 → SketchUp Ruby 스크립트 (.rb)
SketchUp 데스크톱: 창 > Ruby 콘솔 에서  load 'C:/경로/model.rb'  실행  (또는 Extension 로 등록)"""
import json


def emit_ruby(solids, title="DXF2SKP"):
    data = json.dumps(solids, ensure_ascii=False)
    return f'''# -*- coding: utf-8 -*-
# {title} – 자동 생성 스크립트 (단위 mm). 태그로 부재 구분. 재질은 창호 유리·창틀에만 넣고 나머지는 지정하지 않음.
require 'json'
module DXF2SKP
  DATA = JSON.parse(<<'JSON_END')
{data}
JSON_END

  # 재질은 창호(유리·창틀)와 줄눈(요청 시)에만 (태그 → [재질 이름, R, G, B, 불투명도])
  MATS = {{
    "창호-유리"   => ["창호_유리", 168, 204, 230, 0.35],
    "창호-프레임" => ["창호_창틀", 150, 155, 160, 1.0],
    "줄눈"        => ["줄눈", 64, 64, 64, 1.0],
  }}

  def self.material_for(model, tag)
    m = MATS[tag]
    return nil unless m
    mat = model.materials[m[0]]
    unless mat
      mat = model.materials.add(m[0])
      mat.color = Sketchup::Color.new(m[1], m[2], m[3])
      mat.alpha = m[4]
    end
    mat
  end

  def self.pt(s, a, b, top)
    o, u, v, w = s["origin"], s["u"], s["v"], s["w"]
    k = top ? 1.0 : 0.0
    Geom::Point3d.new(*(0..2).map {{ |i| (o[i] + a*u[i] + b*v[i] + k*w[i]).mm }})
  end

  def self.group_for(root, path, cache)
    ents = root
    key = []
    path.each do |nm|
      key << nm
      g = cache[key.join("/")]
      unless g
        g = ents.add_group
        g.name = nm
        cache[key.join("/")] = g
      end
      ents = g.entities
    end
    ents
  end

  def self.build
    model = Sketchup.active_model
    model.start_operation("DXF2SKP build", true)
    begin
      model.options["UnitsOptions"]["LengthUnit"] = 2   # mm
      cache = {{}}
      DATA.each do |s|
        parent = group_for(model.active_entities, s["path"], cache)
        g = parent.add_group
        g.name = s["name"]
        tag = model.layers[s["tag"]] || model.layers.add(s["tag"])
        g.layer = tag
        e = g.entities
        bot = s["outer"].map {{ |a, b| pt(s, a, b, false) }}
        f = e.add_face(bot)
        s["holes"].each do |h|
          hf = e.add_face(h.map {{ |a, b| pt(s, a, b, false) }})
          hf.erase! if hf && hf.valid?
        end
        wv = Geom::Vector3d.new(*s["w"].map {{ |x| x.mm }})
        f = e.grep(Sketchup::Face).max_by(&:area) unless f && f.valid?
        f.reverse! if f.normal.dot(wv) < 0
        f.pushpull(wv.length)
        mat = material_for(model, s["tag"])
        if mat
          e.grep(Sketchup::Face).each {{ |fc| fc.material = mat; fc.back_material = mat }}
        end
      end
      model.commit_operation
    rescue => ex
      model.abort_operation
      raise ex
    end
    Sketchup.active_model.active_view.zoom_extents
  end
end
DXF2SKP.build
'''
