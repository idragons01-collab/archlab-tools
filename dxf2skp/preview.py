"""솔리드 목록 → 미리보기 PNG (matplotlib, 확인용)"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from geometry import to_world

COL = {"기초": "#bbbbbb", "벽체": "#e8e4dc", "창호-프레임": "#444444", "창호-유리": "#9ec9e8",
       "기둥": "#777777", "캐노피": "#999999", "지붕": "#8a8f96"}


def faces_of(s):
    rings = [s["outer"]] + s["holes"]
    fs = []
    fs.append([to_world(s, a, b, False) for a, b in s["outer"]])
    fs.append([to_world(s, a, b, True) for a, b in s["outer"]])
    for r in rings:
        n = len(r)
        for i in range(n):
            a, b = r[i], r[(i + 1) % n]
            fs.append([to_world(s, *a, False), to_world(s, *b, False), to_world(s, *b, True), to_world(s, *a, True)])
    return fs


def render(solids, path, views=((25, 50), (25, 230))):
    fig = plt.figure(figsize=(8 * len(views), 7))
    for k, (el, az) in enumerate(views):
        ax = fig.add_subplot(1, len(views), k + 1, projection="3d")
        for s in solids:
            alpha = 0.45 if s["tag"] == "창호-유리" else 1.0
            pc = Poly3DCollection(faces_of(s), facecolor=COL.get(s["tag"], "#cccccc"), edgecolor="#222222", linewidths=0.3, alpha=alpha)
            ax.add_collection3d(pc)
        xs = [p[0] for s in solids for f in faces_of(s) for p in f]
        ys = [p[1] for s in solids for f in faces_of(s) for p in f]
        zs = [p[2] for s in solids for f in faces_of(s) for p in f]
        ax.set_xlim(min(xs), max(xs)); ax.set_ylim(min(ys), max(ys)); ax.set_zlim(0, max(zs))
        ax.set_box_aspect((max(xs) - min(xs), max(ys) - min(ys), max(zs)))
        ax.view_init(el, az); ax.set_axis_off()
    fig.tight_layout(); fig.savefig(path, dpi=90)
