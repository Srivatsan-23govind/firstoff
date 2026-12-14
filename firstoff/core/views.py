"""Projected views of a part, with hidden lines worked out exactly from the solid."""
import math

import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepLib import BRepLib
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_WIRE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

from .geo import Edge, Face, edge_points, explore, unit, vec

X, Y, Z = np.eye(3)


def project(solid, u, n, hidden=True, size=100.0):
    """Lines of a view. u points right on the paper, n points at the reader.
    Returns [(pen, kind, data)] in part millimetres: line (a, b), arc (c, r, a0, a1) or poly [points]."""
    algo = HLRBRep_Algo()
    algo.Add(solid)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*map(float, n)), gp_Dir(*map(float, u)))))
    algo.Update()
    algo.Hide()
    to = HLRBRep_HLRToShape(algo)
    out = []
    groups = [("edge", to.VCompound), ("edge", to.OutLineVCompound), ("smooth", to.Rg1LineVCompound)]
    if hidden:
        groups += [("hidden", to.HCompound), ("hidden", to.OutLineHCompound)]
    for pen, get in groups:
        c = get()
        if c is None or c.IsNull():
            continue
        BRepLib.BuildCurves3d_s(c)
        out += [(pen, *s) for e in explore(c, TopAbs_EDGE) if (s := piece(e, size))]
    return tidy(out)


def piece(edge, size):
    k = BRepAdaptor_Curve(TopoDS.Edge(edge))
    a, b = k.FirstParameter(), k.LastParameter()
    p, q = vec(k.Value(a))[:2], vec(k.Value(b))[:2]
    if k.GetType() == GeomAbs_Line:
        return ("line", (p, q)) if np.linalg.norm(q - p) > 1e-6 * size else None
    if k.GetType() == GeomAbs_Circle:
        g = k.Circle()
        if abs(abs(g.Axis().Direction().Z()) - 1) < 1e-9:
            c = vec(g.Location())[:2]
            if b - a > 2 * math.pi - 1e-9:
                return "arc", (c, g.Radius(), 0.0, 360.0)
            m = vec(k.Value((a + b) / 2))[:2]
            t = [math.degrees(math.atan2(*(w - c)[::-1])) for w in (p, m, q)]
            return "arc", (c, g.Radius(), *((t[0], t[2]) if (t[1] - t[0]) % 360 < (t[2] - t[0]) % 360 else (t[2], t[0])))
    d = GCPnts_QuasiUniformDeflection(k, size * 2e-4)
    pts = [vec(d.Value(i))[:2] for i in range(1, d.NbPoints() + 1)]
    if max(np.linalg.norm(w - pts[0]) for w in pts) < 1e-6 * size:
        return None
    way = pts[-1] - pts[0]
    ln = np.linalg.norm(way)
    if ln > 1e-9 and max(abs(way[0] * (w - pts[0])[1] - way[1] * (w - pts[0])[0]) / ln for w in pts) < size * 1e-5:
        return "line", (pts[0], pts[-1])
    return "poly", pts


def tidy(items):
    """Drop lines that lie exactly on top of a stronger one."""
    rank, seen, out = {"edge": 0, "smooth": 1, "hidden": 2}, set(), []
    r = lambda p: (round(float(p[0]), 4) + 0.0, round(float(p[1]), 4) + 0.0)
    for pen, kind, d in sorted(items, key=lambda i: rank[i[0]]):
        key = (kind, tuple(sorted((r(d[0]), r(d[1]))))) if kind == "line" else (kind, r(d[0]), round(d[1], 4), round(d[2] % 360, 2), round(d[3] % 360, 2)) if kind == "arc" \
            else (kind, *sorted((r(d[0]), r(d[-1]))), r(d[len(d) // 2]))
        if key not in seen:
            seen.add(key)
            out.append((pen, kind, d))
    return out


def half(part):
    """The part with the half nearest the reader cut away at z = 0, and the cut faces as 2D rings."""
    big = 4 * max(part.length, part.width, part.height) + 10
    box = BRepPrimAPI_MakeBox(gp_Pnt(-big, -big, 0), big * 3, big * 2, big).Shape()
    cut = BRepAlgoAPI_Cut(part.solid, box).Shape()
    rings = []
    for i, f in enumerate(explore(cut, TopAbs_FACE)):
        g = Face(i, f)
        if g.kind == "plane" and g.n[2] > 1 - 1e-9 and abs(g.p[2]) < 1e-6:
            face = []
            for w in explore(g.face, TopAbs_WIRE):
                left = [edge_points(e, 48)[:, :2] for e in explore(w, TopAbs_EDGE) if Edge(e).length > 1e-9]
                ring = list(left.pop(0))
                while left:
                    j = min(range(len(left)), key=lambda k: min(np.linalg.norm(left[k][0] - ring[-1]), np.linalg.norm(left[k][-1] - ring[-1])))
                    s = left.pop(j)
                    ring += list(s if np.linalg.norm(s[0] - ring[-1]) <= np.linalg.norm(s[-1] - ring[-1]) else s[::-1])[1:]
                face.append(ring)
            rings.append(face)
    return cut, rings


def extents(items):
    pts = []
    for _, kind, d in items:
        if kind == "arc":
            c, r, a0, a1 = d
            s = (a1 - a0) % 360 or 360
            pts += [(c[0] + r * math.cos(math.radians(a0 + s * k / 24)), c[1] + r * math.sin(math.radians(a0 + s * k / 24))) for k in range(25)]
        else:
            pts += list(d)
    p = np.array(pts)
    return p.min(axis=0), p.max(axis=0)


def iso_frame(u, v, n):
    """Right and towards-the-reader directions for a view from the front, right and above."""
    look = unit(u * .9 + v * .75 + n)
    return unit(np.cross(v, look)), look
