# encoding: UTF-8
# 건축실험실 라운드 코너 - 형상 계산부
# SketchUp 엔티티(Vertex/Edge/Face)를 읽어서 새로 만들 면 목록(점 좌표)을 계산한다.
# 좌표는 SketchUp 내부 단위(inch) Float 배열 [x,y,z] 로 다룬다.

require 'set'

module ArchLab
  module RoundCorner

    module V
      module_function
      def add(a, b) [a[0] + b[0], a[1] + b[1], a[2] + b[2]] end
      def sub(a, b) [a[0] - b[0], a[1] - b[1], a[2] - b[2]] end
      def mul(a, s) [a[0] * s, a[1] * s, a[2] * s] end
      def dot(a, b) a[0] * b[0] + a[1] * b[1] + a[2] * b[2] end
      def cross(a, b)
        [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
      end
      def len(a) Math.sqrt(dot(a, a)) end
      def norm(a)
        l = len(a)
        l < 1e-12 ? [0.0, 0.0, 0.0] : mul(a, 1.0 / l)
      end
      def angle(a, b)
        c = dot(norm(a), norm(b))
        c = 1.0 if c > 1.0
        c = -1.0 if c < -1.0
        Math.acos(c)
      end
      # 단위벡터 구면 보간 (호 위 등각 분할)
      def slerp(a, b, t)
        w = angle(a, b)
        return norm(add(mul(a, 1 - t), mul(b, t))) if w < 1e-9
        s = Math.sin(w)
        add(mul(a, Math.sin((1 - t) * w) / s), mul(b, Math.sin(t * w) / s))
      end
      # 점 p를 방향 u로 평면(q, m)에 투영
      def project_along(p, u, q, m)
        den = dot(u, m)
        raise CalcError, '끝면과 모서리가 평행합니다' if den.abs < 1e-9
        add(p, mul(u, dot(sub(q, p), m) / den))
      end
      def det3(a, b, c) dot(a, cross(b, c)) end
      # n_i · x = d_i 연립방정식
      def solve3(n, d)
        dt = det3(n[0], n[1], n[2])
        raise CalcError, '세 면이 한 점에서 만나지 않습니다' if dt.abs < 1e-12
        c12 = cross(n[1], n[2]); c20 = cross(n[2], n[0]); c01 = cross(n[0], n[1])
        mul(add(add(mul(c12, d[0]), mul(c20, d[1])), mul(c01, d[2])), 1.0 / dt)
      end
    end

    class CalcError < StandardError; end

    COPLANAR_DEG = 0.5

    def self.pt(v) v.position.to_a.map(&:to_f) end

    def self.face_normal(f) V.norm(f.normal.to_a.map(&:to_f)) end

    # 라운드 가능한 모서리: 평면 2개가 각을 이루며 만나는 엣지
    def self.eligible?(e)
      return false unless e.faces.size == 2
      a = V.angle(face_normal(e.faces[0]), face_normal(e.faces[1]))
      a > COPLANAR_DEG * Math::PI / 180 && a < Math::PI - 1e-3
    end

    # 면 안쪽 방향(엣지에 수직, 면 평면 위)
    def self.inward(face, edge)
      s = pt(edge.start); t = pt(edge.end)
      dir = edge.reversed_in?(face) ? V.sub(s, t) : V.sub(t, s)
      V.norm(V.cross(face_normal(face), dir))
    end

    def self.convex?(e)
      f1, f2 = e.faces
      V.dot(face_normal(f2), inward(f1, e)) < 0
    end

    # ------------------------------------------------------------------
    # 메인 계산
    # edges : 라운드할 엣지 배열, r : 반경(inch), n : 분할 수(1 = 베벨)
    # 반환 : { rebuild: [{face:, loops:[[pt..]..]}], strips: [{pts:, outward:, ref_face:}],
    #          patches: [...], erase_faces: [...], done: [...], skipped: {이유=>개수} }
    # ------------------------------------------------------------------
    def self.compute(edges, r, n)
      skipped = Hash.new(0)
      sel = Set.new
      edges.uniq.each do |e|
        if !eligible?(e)
          skipped['평면 두 개가 각지게 만나는 모서리가 아님'] += 1
        elsif e.reversed_in?(e.faces[0]) == e.reversed_in?(e.faces[1])
          skipped['면 방향 뒤집힘(면 방향 통일 필요)'] += 1
        else
          sel << e
        end
      end

      # 꼭짓점 조건: 면 3개·엣지 3개가 만나는 꼭짓점만 지원
      loop do
        bad = []
        changed = false
        verts = sel.flat_map { |e| [e.start, e.end] }.uniq
        verts.each do |v|
          if v.faces.size != 3 || v.edges.size != 3
            bad << [v, '꼭짓점에 면이 3개가 아님(모서리선이 더 있음)']
            next
          end
          ks = v.edges.select { |e| sel.include?(e) }
          if ks.size == 3 && ks.map { |e| convex?(e) }.uniq.size > 1
            # 볼록·오목 섞인 꼭짓점: 소수 쪽 모서리를 빼고 나머지는 연귀(마이터)로 처리
            cv = ks.select { |e| convex?(e) }
            minority = cv.size >= 2 ? ks - cv : cv
            minority.each { |e| sel.delete(e); skipped['볼록·오목 섞인 꼭짓점의 소수 모서리(각 유지)'] += 1 }
            changed = true
          end
        end
        break if bad.empty? && !changed
        bad.each do |v, why|
          v.edges.each do |e|
            next unless sel.include?(e)
            sel.delete(e)
            skipped[why] += 1
          end
        end
      end
      raise CalcError, '라운드할 수 있는 모서리가 없습니다.' if sel.empty?

      # 엣지별 필렛 데이터
      ed = {}
      sel.each do |e|
        f1, f2 = e.faces
        n1 = face_normal(f1); n2 = face_normal(f2)
        d1 = inward(f1, e); d2 = inward(f2, e)
        s = pt(e.start)
        u = V.norm(V.sub(pt(e.end), s))
        alpha = V.angle(n1, n2)
        t = r * Math.tan(alpha / 2.0)
        sig = convex?(e) ? -1.0 : 1.0
        q1 = V.add(V.add(s, V.mul(d1, t)), V.mul(n1, sig * r))
        q2 = V.add(V.add(s, V.mul(d2, t)), V.mul(n2, sig * r))
        q = V.mul(V.add(q1, q2), 0.5)
        w1 = V.mul(n1, -sig); w2 = V.mul(n2, -sig)
        prof = (0..n).map { |i| V.add(q, V.mul(V.slerp(w1, w2, i.to_f / n), r)) }
        ed[e] = { f1: f1, f2: f2, n1: n1, n2: n2, u: u, sig: sig, q: q, w1: w1, w2: w2, prof: prof, t: t }
      end

      # 꼭짓점별 끝 단면
      profile = {}   # [edge, vertex] => 점 배열 (0번=f1쪽)
      patches = []
      affected = sel.flat_map { |e| [e.start, e.end] }.uniq
      kind = {}
      affected.each do |v|
        ks = v.edges.select { |e| sel.include?(e) }
        kind[v] = ks.size
        vp = pt(v)
        case ks.size
        when 1
          e = ks[0]; d = ed[e]
          f3 = (v.faces - [d[:f1], d[:f2]])[0]
          profile[[e, v]] = d[:prof].map { |p| V.project_along(p, d[:u], vp, face_normal(f3)) }
        when 2
          e1, e2 = ks
          sharp = (v.edges - ks)[0]
          fa, fb = sharp.faces
          m = V.norm(V.sub(face_normal(fa), face_normal(fb)))
          d = ed[e1]
          p1 = d[:prof].map { |p| V.project_along(p, d[:u], vp, m) }
          profile[[e1, v]] = p1
          fc = (e1.faces & e2.faces)[0]
          same = (e1.faces[0] == fc) == (e2.faces[0] == fc)
          profile[[e2, v]] = same ? p1 : p1.reverse
        when 3
          fs = v.faces
          sig = ed[ks[0]][:sig]
          nn = fs.map { |f| face_normal(f) }
          dd = nn.map { |nv| V.dot(nv, vp) + sig * r }
          pc = V.solve3(nn, dd)
          ks.each do |e|
            d = ed[e]
            profile[[e, v]] = d[:prof].map { |p| V.project_along(p, d[:u], pc, d[:u]) }
          end
          dirs = nn.map { |nv| V.mul(nv, -sig) }
          patches << { center: pc, dirs: dirs, sig: sig, face: fs[0] }
        end
      end

      # 꼭짓점-면 별 새 모서리점
      corner = {}
      affected.each do |v|
        v.faces.each do |f|
          es = v.edges.select { |e| sel.include?(e) && e.faces.include?(f) }
          if es.empty?
            corner[[f, v]] = :insert
          else
            e = es[0]; pr = profile[[e, v]]
            corner[[f, v]] = (e.faces[0] == f) ? pr.first : pr.last
          end
        end
      end

      # 다시 만들 면
      faces = affected.flat_map(&:faces).uniq
      rebuild = []
      faces.each do |f|
        loops = []
        lps = f.respond_to?(:outer_loop) ? [f.outer_loop] + (f.loops - [f.outer_loop]) : f.loops
        lps.each do |lp|
          vs = lp.vertices
          groups = []
          vs.each_with_index do |v, k|
            c = corner[[f, v]]
            if c.nil?
              groups << [pt(v)]
            elsif c == :insert
              e = v.edges.find { |x| sel.include?(x) }
              pr = profile[[e, v]]
              ep = v.common_edge(vs[k - 1])
              groups << (ep.faces.include?(e.faces[0]) ? pr : pr.reverse)
            else
              groups << [c]
            end
          end
          # 검증: 원래 변 방향이 뒤집히면 반경 과대
          m = vs.size
          m.times do |k|
            a = groups[k].last; b = groups[(k + 1) % m].first
            od = V.sub(pt(vs[(k + 1) % m]), pt(vs[k]))
            if V.dot(V.sub(b, a), od) <= 1e-6
              raise CalcError, '반경이 너무 큽니다. 면 크기보다 작은 반경을 입력하세요.'
            end
          end
          loops << dedupe(groups.flatten(1))
        end
        rebuild << { face: f, loops: loops, normal: face_normal(f) }
      end

      # 필렛 띠
      strips = []
      sel.each do |e|
        d = ed[e]
        a = profile[[e, e.start]]; b = profile[[e, e.end]]
        (0..n).each do |i|
          if V.dot(V.sub(b[i], a[i]), d[:u]) <= 1e-6
            raise CalcError, '반경이 너무 큽니다. 모서리 길이보다 작은 반경을 입력하세요.'
          end
        end
        n.times do |i|
          mid = V.slerp(d[:w1], d[:w2], (i + 0.5) / n)
          strips << { pts: [a[i], a[i + 1], b[i + 1], b[i]], outward: V.mul(mid, -d[:sig]), ref_face: d[:f1] }
        end
      end

      # 구면 코너 패치(삼각형)
      tris = []
      patches.each do |pa|
        c = pa[:center]; da, db, dc = pa[:dirs]
        grid = (0..n).map do |i|
          if i == 0
            [da]
          else
            l = V.slerp(da, db, i.to_f / n); rr = V.slerp(da, dc, i.to_f / n)
            (0..i).map { |j| V.slerp(l, rr, j.to_f / i) }
          end
        end
        pnt = ->(w) { V.add(c, V.mul(w, r)) }
        (1..n).each do |i|
          (0...i).each do |j|
            t1 = [grid[i - 1][j], grid[i][j], grid[i][j + 1]]
            tris << { pts: t1.map(&pnt), outward: V.mul(V.norm(t1.reduce { |s, w| V.add(s, w) }), -pa[:sig]), ref_face: pa[:face] }
            next unless j < i - 1
            t2 = [grid[i - 1][j], grid[i][j + 1], grid[i - 1][j + 1]]
            tris << { pts: t2.map(&pnt), outward: V.mul(V.norm(t2.reduce { |s, w| V.add(s, w) }), -pa[:sig]), ref_face: pa[:face] }
          end
        end
      end

      max_seg = ed.values.map { |d| V.angle(d[:n1], d[:n2]) / n }.max
      { rebuild: rebuild, strips: strips, tris: tris, erase_faces: faces,
        done: sel.to_a, skipped: skipped, max_seg: max_seg, kind: kind }
    end

    def self.dedupe(pts)
      out = []
      pts.each { |p| out << p if out.empty? || V.len(V.sub(p, out.last)) > 1e-6 }
      out.pop while out.size > 1 && V.len(V.sub(out.first, out.last)) <= 1e-6
      out
    end
  end
end
