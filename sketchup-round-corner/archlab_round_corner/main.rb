# encoding: UTF-8
# 건축실험실 라운드 코너 - 메뉴·대화상자·모델 적용부
require 'sketchup.rb'
require File.join(File.dirname(__FILE__), 'core.rb')

module ArchLab
  module RoundCorner

    @last = { radius: 50.mm, segs: 6, mode: '라운드', soft: '예', which: '전체 모서리' } unless defined?(@last) && @last

    # 선택 해석: 엣지 / 면(테두리) / 그룹·컴포넌트(내부 전체)
    def self.collect_targets(model)
      sel = model.selection
      edges = sel.grep(Sketchup::Edge).to_a
      sel.grep(Sketchup::Face).each { |f| edges.concat(f.edges) }
      container = nil
      if edges.empty?
        inst = sel.find { |x| x.is_a?(Sketchup::Group) || x.is_a?(Sketchup::ComponentInstance) }
        return nil unless inst
        if inst.is_a?(Sketchup::Group)
          inst.make_unique
          container = inst.entities
        else
          container = inst.definition.entities
        end
        edges = container.grep(Sketchup::Edge).to_a
        return [container, edges, true, inst]
      end
      edges.uniq!
      parents = edges.map(&:parent).uniq
      return :mixed if parents.size > 1
      [parents[0].entities, edges, false, nil]
    end

    def self.run
      model = Sketchup.active_model
      t = collect_targets(model)
      if t.nil?
        UI.messagebox("라운드할 모서리(엣지)나 면, 또는 그룹/컴포넌트를 먼저 선택하세요.\n\n" \
                      "· 엣지 선택: 선택한 모서리만\n· 면 선택: 그 면의 테두리 모서리\n· 그룹/컴포넌트 선택: 안의 모든 모서리")
        return
      end
      if t == :mixed
        UI.messagebox('서로 다른 그룹 안의 모서리가 섞여 있습니다. 한 그룹(또는 같은 편집 상태) 안에서 선택하세요.')
        return
      end
      ents, edges, whole, inst = t

      prompts = ['반경', '분할 수 (라운드 곡선 세그먼트)', '모양', '곡면 경계선 부드럽게(Soften)']
      defaults = [@last[:radius], @last[:segs], @last[:mode], @last[:soft]]
      lists = ['', '', '라운드|베벨(모따기)', '예|아니오']
      prompts[0] = '반경 (베벨은 모따기 거리, 직각 모서리 기준)'
      if whole
        prompts << '대상 모서리'
        defaults << @last[:which]
        lists << '전체 모서리|볼록 모서리만|오목 모서리만'
      end
      res = UI.inputbox(prompts, defaults, lists, '라운드 코너 (건축실험실)')
      return unless res
      radius, segs, mode, soft, which = res
      segs = segs.to_i
      if radius.to_f <= 0 || segs < 1 || segs > 64
        UI.messagebox('반경은 0보다 크게, 분할 수는 1~64 사이로 입력하세요.')
        return
      end
      @last = { radius: radius, segs: segs, mode: mode, soft: soft, which: which || @last[:which] }
      bevel = mode.start_with?('베벨')
      n = bevel ? 1 : segs

      if whole && which != '전체 모서리'
        want_convex = (which == '볼록 모서리만')
        edges = edges.select { |e| eligible?(e) && convex?(e) == want_convex }
      end
      if whole && inst.is_a?(Sketchup::ComponentInstance) && inst.definition.count_instances > 1
        ok = UI.messagebox("이 컴포넌트는 모델에 #{inst.definition.count_instances}개 있습니다. 모두 함께 바뀝니다. 계속할까요?", MB_YESNO)
        return unless ok == IDYES
      end

      begin
        plan = compute(edges, radius.to_f, n)
      rescue CalcError => ex
        UI.messagebox(ex.message)
        return
      end

      model.start_operation('라운드 코너', true)
      begin
        apply(ents, plan, !bevel && soft == '예', bevel)
        model.commit_operation
      rescue => ex
        model.abort_operation
        UI.messagebox("라운드 중 오류가 나서 원래대로 되돌렸습니다.\n#{ex.message}")
        puts ex.backtrace.first(5)
        return
      end

      msg = "#{plan[:done].size}개 모서리를 #{mode.start_with?('베벨') ? '베벨' : '라운드'} 처리했습니다."
      unless plan[:skipped].empty?
        msg += "\n\n제외된 모서리:\n" + plan[:skipped].map { |k, v| "· #{k}: #{v}개" }.join("\n")
      end
      Sketchup.status_text = msg.lines.first
      UI.messagebox(msg) unless plan[:skipped].empty?
    end

    def self.gp(a) Geom::Point3d.new(a[0], a[1], a[2]) end

    def self.copy_style(dst, src)
      return unless src
      dst.layer = src[:layer] if src[:layer]
      dst.material = src[:mat] if src[:mat]
      dst.back_material = src[:bmat] if src[:bmat]
    end

    def self.orient(face, outward)
      face.reverse! if V.dot(face.normal.to_a, outward) < 0
    end

    def self.add_poly(ents, pts)
      pts = dedupe(pts)
      return [] if pts.size < 3
      begin
        f = ents.add_face(pts.map { |p| gp(p) })
        return f ? [f] : []
      rescue ArgumentError
        # 비평면 사각형 → 삼각형 2개
        out = []
        (1...pts.size - 1).each do |i|
          begin
            f = ents.add_face(gp(pts[0]), gp(pts[i]), gp(pts[i + 1]))
            out << f if f
          rescue ArgumentError
          end
        end
        out
      end
    end

    def self.apply(ents, plan, soften, hard = false)
      style = {}
      plan[:erase_faces].each do |f|
        style[f] = { layer: f.layer, mat: f.material, bmat: f.back_material }
      end
      ref_style = ->(f) { style[f] || { layer: f.layer, mat: f.material, bmat: f.back_material } }
      strip_styles = (plan[:strips] + plan[:tris]).map { |s| ref_style.call(s[:ref_face]) }

      old_edges = plan[:erase_faces].flat_map(&:edges).uniq
      ents.erase_entities(plan[:erase_faces])
      orphan = old_edges.select { |e| e.valid? && e.faces.empty? }
      ents.erase_entities(orphan) unless orphan.empty?

      created = []
      holes = []
      plan[:rebuild].each do |rb|
        st = style[rb[:face]]
        fs = add_poly(ents, rb[:loops][0])
        fs.each { |f| orient(f, rb[:normal]); copy_style(f, st) }
        created.concat(fs)
        holes.concat(rb[:loops][1..-1] || [])
      end

      round_faces = []
      (plan[:strips] + plan[:tris]).each_with_index do |s, i|
        fs = add_poly(ents, s[:pts])
        fs.each { |f| orient(f, s[:outward]); copy_style(f, strip_styles[i]) }
        round_faces.concat(fs)
      end
      created.concat(round_faces)

      holes.each do |h|
        fs = add_poly(ents, h)
        fs.each { |f| f.erase! if f.valid? && !created.include?(f) }
      end

      if hard
        # 베벨: 모따기 면과 코너 면 경계를 모두 각진 선으로 표시(곡면처럼 보이지 않게)
        round_faces.flat_map(&:edges).uniq.each do |e|
          next unless e.valid?
          e.soft = false
          e.smooth = false
          e.hidden = false
        end
        return
      end
      return unless soften
      thr = plan[:max_seg] * 1.3 + 1.0.degrees
      round_faces.flat_map(&:edges).uniq.each do |e|
        next unless e.valid? && e.faces.size == 2
        if e.faces[0].normal.angle_between(e.faces[1].normal) <= thr
          e.soft = true
          e.smooth = true
        end
      end
    end

    unless file_loaded?(__FILE__)
      cmd = UI::Command.new('라운드 코너') { run }
      cmd.tooltip = '라운드 코너 (건축실험실)'
      cmd.status_bar_text = '선택한 모서리를 둥글게(라운드) 또는 모따기(베벨) 합니다.'
      icon = File.join(File.dirname(__FILE__), 'icon.png')
      if File.exist?(icon)
        cmd.small_icon = icon
        cmd.large_icon = icon
      end
      UI.menu('Extensions').add_item(cmd)
      UI.add_context_menu_handler do |menu|
        s = Sketchup.active_model.selection
        if s.any? { |x| x.is_a?(Sketchup::Edge) || x.is_a?(Sketchup::Face) || x.is_a?(Sketchup::Group) || x.is_a?(Sketchup::ComponentInstance) }
          menu.add_separator
          menu.add_item(cmd)
        end
      end
      tb = UI::Toolbar.new('라운드 코너')
      tb.add_item(cmd)
      tb.restore
      file_loaded(__FILE__)
    end
  end
end
