"""솔리드 목록 → Trimble SketchUp 커넥터(build_model)용 Python 코드
커넥터의 sandbox 규칙(import 금지, inch 단위)을 따른다."""
import json


def emit_connector_code(solids, chunk=None):
    data = json.dumps(solids, ensure_ascii=False, separators=(",", ":"))
    return '''
DATA = ''' + data + '''
set_display_units("mm")
cache = {}
def group_for(path):
    ents = model.get_entities(); key = ""
    for nm in path:
        key = key + "/" + nm
        g = cache.get(key)
        if g is None:
            g = Group(); ents.add_group(g); g.set_name(nm); cache[key] = g
        ents = g.get_entities()
    return ents
def W(s, a, b, top):
    o, u, v, w = s["origin"], s["u"], s["v"], s["w"]
    k = 1.0 if top else 0.0
    return SUPoint3D(mm(o[0]+a*u[0]+b*v[0]+k*w[0]), mm(o[1]+a*u[1]+b*v[1]+k*w[1]), mm(o[2]+a*u[2]+b*v[2]+k*w[2]))
def loop(idx):
    L = LoopInput()
    for i in idx: L.add_vertex_index(i)
    return L
made = 0
for s in DATA:
    rings = [s["outer"]] + s["holes"]
    verts, starts = [], []
    for r in rings:
        starts.append(len(verts))
        for a, b in r: verts.append(W(s, a, b, False))
        for a, b in r: verts.append(W(s, a, b, True))
    geom = GeometryInput(); geom.set_vertices(verts)
    n0 = len(rings[0]); st0 = starts[0]
    top, geom = geom.add_face(loop([st0 + n0 + i for i in range(n0)]))
    bot, geom = geom.add_face(loop([st0 + i for i in reversed(range(n0))]))
    for r, st in zip(rings[1:], starts[1:]):
        n = len(r)
        geom = geom.face_add_inner_loop(top, loop([st + n + i for i in range(n)]))
        geom = geom.face_add_inner_loop(bot, loop([st + i for i in reversed(range(n))]))
    for r, st in zip(rings, starts):
        n = len(r)
        for i in range(n):
            j = (i + 1) % n
            _, geom = geom.add_face(loop([st + i, st + j, st + n + j, st + n + i]))
    parent = group_for(s["path"])
    g = Group(); parent.add_group(g); g.get_entities().fill(geom, weld_vertices=True); g.set_name(s["name"])
    made += 1
# 태그(레이어) 지정 – 재질 색상은 지정하지 않음
tags = {}
newl = []
for s in DATA:
    if s["tag"] not in tags:
        L = Layer(); L.set_name(s["tag"]); tags[s["tag"]] = L; newl.append(L)
model.add_layers(newl)
bytag = {}
for s in DATA:
    bytag["/" + "/".join(s["path"]) + "/" + s["name"]] = s["tag"]
def walk(ents, prefix):
    for g in ents.get_groups():
        k = prefix + "/" + g.get_name()
        if k in bytag: g.set_layer(tags[bytag[k]])
        walk(g.get_entities(), k)
walk(model.get_entities(), "")
result = {"made": made, "tags": list(tags.keys())}
'''
