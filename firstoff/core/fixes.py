"""Repairs to a copy of the part. The file from CAD is never changed.

Every repair is a short recipe: what, where (points in the CAD file's own coordinates) and which values.
Recipes are replayed on the original body, so the same job always gives the same part.

A repair is handed back only after it has been proved:
    the result is one sound solid
    the metal added and removed, found by subtracting one body from the other, adds up to the change in volume
    all of it lies where the repair was asked for, so nothing else moved
Otherwise CannotFix says why.
"""
import math
from dataclasses import dataclass, field

import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Defeaturing, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.GC import GC_MakeArcOfCircle
from OCP.GProp import GProp_GProps
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pln, gp_Pnt, gp_Vec

from .dims import number
from .geo import Edge, Face, distance, explore, kernel, parallel, pnt, triangles, unit, vertex, volume

NEAR = 1e-4                     # mm: closer than this is the same place


class CannotFix(Exception):
    pass


@dataclass
class Choice:
    label: str                  # R4
    values: dict                # {"r": 4.0}
    why: str = ""
    suggested: bool = False


@dataclass
class Offer:
    kind: str
    title: str                  # Round the corners of pocket P2
    why: str
    step: dict                  # recipe without the chosen values
    choices: list
    features: list = field(default_factory=list)    # no choices means it cannot be repaired here, and why says the reason
    rule: str = ""              # the check it settles
    ask: str = ""               # what the typed value is called, if any value may be typed


@dataclass
class Made:
    solid: object
    step: dict
    volume: float               # mm3 added (+) or removed (-)
    moved: float                # furthest any surface moved
    added: float
    removed: float
    faces: list                 # numbers of the faces that are new or changed


# ---------- helpers ----------
def to_cad(part, p):
    """A point in the part's own frame, in the coordinates of the CAD file."""
    y = np.cross(part.z, part.x)
    return part.origin + p[0] * part.x + p[1] * y + p[2] * part.z


def way(part, d):
    y = np.cross(part.z, part.x)
    return d[0] * part.x + d[1] * y + d[2] * part.z


def xyz(p):
    return [round(float(v), 7) for v in p]


def one(shape, why="The repair did not leave one solid body."):
    u = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
    u.Build()
    found = [TopoDS.Solid(s) for s in explore(u.Shape(), TopAbs_SOLID)]
    if len(found) != 1:
        raise CannotFix(why)
    if not BRepCheck_Analyzer(found[0]).IsValid() or volume(found[0]) <= 0:
        raise CannotFix("The repaired body is not sound, so it was not used. Change it in CAD instead.")
    return found[0]


def edges_at(solid, points):
    """The edges whose middles are at these points."""
    have, out = {}, []
    for e in explore(solid, TopAbs_EDGE):
        k = Edge(e)
        have.setdefault(tuple(np.round(k.mid, 4)), k)
    mids = np.array(list(have))
    for p in points:
        d = np.linalg.norm(mids - np.array(p), axis=1)
        if d.min() > 5 * NEAR:
            raise CannotFix("The place to repair is not on the part any more. Run the checks again.")
        out.append(have[tuple(mids[d.argmin()])])
    return out


def cylinder(p, d, r, h):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(pnt(p), gp_Dir(*map(float, d))), float(r), float(h)).Shape()


def prove(before, after, zones, expected=None, what="the place being repaired"):
    """Where metal was added and removed, and how far the surface moved. Raises if anything outside the zones changed."""
    gone, came = BRepAlgoAPI_Cut(before, after), BRepAlgoAPI_Cut(after, before)
    if not gone.IsDone() or not came.IsDone():
        raise CannotFix("The repair could not be proved, so it was not used.")
    gone, came = gone.Shape(), came.Shape()
    v0, v1, minus, plus = volume(before), volume(after), abs(volume(gone)), abs(volume(came))
    slack = 1e-7 * v0 + 1e-5
    if abs((plus - minus) - (v1 - v0)) > 10 * slack:
        raise CannotFix("The metal added and removed does not add up, so the repair was not used.")
    if expected is not None and abs((v1 - v0) - expected) > 1e-6 * abs(expected) + 10 * slack:
        raise CannotFix("The repair did not come out at the size worked out for it, so it was not used.")
    shells = [TopoDS.Solid(s) for s in (before, after)]
    moved = 0.0
    for d in (gone, came):
        if abs(volume(d)) < slack / 10:
            continue
        BRepMesh_IncrementalMesh(d, .02, False, .2, True)
        pts = np.concatenate([triangles(TopoDS.Face(f)).reshape(-1, 3) for f in explore(d, TopAbs_FACE)] or [np.zeros((0, 3))])
        pts = np.unique(np.round(pts, 5), axis=0)
        if zones is not None and len(pts):
            inside = np.zeros(len(pts), bool)
            for lo, hi in zones:
                inside |= ((pts > np.array(lo) - 1e-3) & (pts < np.array(hi) + 1e-3)).all(axis=1)
            if not inside.all():
                raise CannotFix(f"The repair would change the part away from {what}, so it was not used.")
        for q in pts[np.linspace(0, len(pts) - 1, min(len(pts), 60)).astype(int)] if len(pts) else ():
            # each point is on the old surface or the new one: the other is how far the surface went
            moved = max([moved] + [far(q, s) for s in shells])
    return plus, minus, moved


def far(q, solid):
    from OCP.TopAbs import TopAbs_SHELL
    shell = next(explore(solid, TopAbs_SHELL))
    d = distance(vertex(q), shell)
    return d[0] if d else 0.0


def box_about(points, r):
    p = np.array(points, float)
    return p.min(axis=0) - r, p.max(axis=0) + r


def changed_faces(before, after):
    """Faces of the new body that do not lie on the old one."""
    from OCP.TopAbs import TopAbs_SHELL
    shell = next(explore(before, TopAbs_SHELL))
    BRepMesh_IncrementalMesh(after, .02, False, .2, True)
    same = {sign(f) for f in explore(before, TopAbs_FACE)}
    out = []
    for i, f in enumerate(explore(after, TopAbs_FACE)):
        if sign(f) in same:
            continue
        k, t = Face(i, f), triangles(TopoDS.Face(f))
        mid = t.mean(axis=1)[np.linspace(0, len(t) - 1, min(len(t), 5)).astype(int)] if len(t) else []
        exact = k.kind in ("plane", "cylinder", "sphere")
        if any(distance(vertex(k.snap(q, None)[0] if exact else q), shell)[0] > (.0005 if exact else .05) for q in mid):
            out.append(i)
    return out


def sign(face):
    """Enough about a face to recognise it unchanged on another body."""
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, g)
    c = g.CentreOfMass()
    return round(g.Mass(), 5), round(c.X(), 4), round(c.Y(), 4), round(c.Z(), 4)


# ---------- the repairs ----------
def corner_radius(solid, s):
    r, grew = float(s["r"]), 0.0
    if r <= 0:
        raise CannotFix("The radius has to be more than zero.")
    base = solid
    if s.get("old"):                                        # a radius that is too small: take it off first
        base = without_rounds(solid, s["at"], s["old"])
        es = edges_at(base, s["sharp"])
    else:
        es = edges_at(base, s["at"])
    mk = BRepFilletAPI_MakeFillet(base)
    zones = []
    for e in es:
        mk.Add(r, e.edge)
        turn = corner_angle(base, e)
        reach = r / math.tan(turn / 2)                      # from the corner to where the arc starts
        old = float(s.get("old") or 0)
        grew += (r * r - old * old) * (1 / math.tan(turn / 2) - (math.pi - turn) / 2) * e.length
        zones.append(box_about([e.a, e.b], reach))
    return round_off(mk, "This radius does not fit in the corner. Choose a smaller one."), zones, grew


def round_off(mk, why):
    try:
        mk.Build()
        if not mk.IsDone():
            raise CannotFix(why)
        return one(mk.Shape(), why)
    except Exception as e:
        raise (CannotFix(why) if kernel(e) else e) from None


def corner_angle(solid, e):
    """Angle of the open space between the two walls at an inside corner, in radians."""
    from .geo import normal_on_edge
    n = []
    for f in explore(solid, TopAbs_FACE):
        for x in explore(f, TopAbs_EDGE):
            if x.IsSame(e.edge):
                n.append(normal_on_edge(TopoDS.Edge(x), TopoDS.Face(f))[0])
    if len(n) < 2:
        raise CannotFix("This edge does not have two walls.")
    return math.pi - math.acos(max(-1.0, min(1.0, float(np.dot(n[0], n[1])))))


def without_rounds(solid, spots, old):
    """The same body with these corner radii taken out, leaving the corners sharp."""
    from OCP.collections import List_TopoDS_Shape
    d = BRepAlgoAPI_Defeaturing()
    d.SetShape(solid)
    take = List_TopoDS_Shape()
    n = 0
    for i, f in enumerate(explore(solid, TopAbs_FACE)):
        k = Face(i, f)
        if k.kind == "cylinder" and k.concave and abs(k.r - old) < 1e-5 and any(distance(vertex(p), k.face)[0] < 5 * NEAR for p in spots):
            take.Append(k.face)
            n += 1
    if n < len(spots):
        raise CannotFix("The old radius could not be found on the part.")
    d.AddFacesToRemove(take)
    d.Build()
    if not d.IsDone():
        raise CannotFix("The old radius could not be taken out cleanly. Change it in CAD.")
    out = one(d.Shape())
    left = sum(1 for i, f in enumerate(explore(out, TopAbs_FACE)) if (k := Face(i, f)).kind == "cylinder" and k.concave and abs(k.r - old) < 1e-5
               and any(distance(vertex(p), k.face)[0] < 5 * NEAR for p in spots))
    if left:
        raise CannotFix("The old radius could not be taken out cleanly. Change it in CAD.")
    return out


def corner_relief(solid, s):
    """A round notch through the point of each corner, so a square-cornered part still drops in."""
    r, out, zones, gone = float(s["r"]), solid, [], 0.0
    for p, ways in zip(s["at"], s["ways"]):
        e = edges_at(solid, [p])[0]
        mid = unit(np.array(ways[0]) + np.array(ways[1]))
        d = unit(e.b - e.a)
        c = e.a + r * mid
        out = BRepAlgoAPI_Cut(out, cylinder(c, d, r, e.length)).Shape()
        half = math.acos(max(-1.0, min(1.0, float(np.dot(ways[0], ways[1]))))) / 2
        a = math.pi / 2 - half                              # half the corner's opening
        gone += r * r * (2 * (math.pi / 2 - a) - math.sin(2 * (math.pi / 2 - a))) * e.length
        zones.append(box_about([c, c + e.length * d], r))
    return one(out, "The relief breaks through the part. Choose a smaller cutter."), zones, -gone


def bend_radius(solid, s):
    r, t = float(s["r"]), float(s["t"])
    mk, zones, grew = BRepFilletAPI_MakeFillet(solid), [], 0.0
    for a, b in s["at"]:
        inner, outer = edges_at(solid, [a, b])
        mk.Add(r, inner.edge)
        mk.Add(r + t, outer.edge)
        turn = corner_angle(solid, inner)
        piece = 1 / math.tan(turn / 2) - (math.pi - turn) / 2
        grew += piece * (r * r * inner.length - (r + t) ** 2 * outer.length)
        zones += [box_about([inner.a, inner.b, outer.a, outer.b], (r + t) / math.tan(turn / 2) + t)]
    done = round_off(mk, "The bend radius does not fit. A flange may be too short, or the walls are not equally thick.")
    from .flat import CannotUnfold, unfold
    from .part import Part
    try:
        unfold(Part("sheet", done), .4)                     # a rounded bend that still cannot be laid flat has fixed nothing
    except CannotUnfold as e:
        raise CannotFix(f"With the bends rounded it still cannot be laid flat. {e}") from None
    return done, zones, grew if s.get("square") else None


def hole_tool(h, at, axis):
    """The shape a hole takes out, from its measured sizes. at: middle of its open end; axis points out of the part."""
    a, d = np.array(at, float), -unit(np.array(axis, float))
    s = cylinder(a, d, h["diameter"] / 2, h["depth"])
    if h.get("cbore_diameter"):
        s = BRepAlgoAPI_Fuse(s, cylinder(a, d, h["cbore_diameter"] / 2, h["cbore_depth"])).Shape()
    return s


def hole_size(part, f, d):
    if f.info["type"] != "plain":
        raise CannotFix("Only plain holes can be resized here. Change this one in CAD.")
    return dict(kind="hole_size", at=xyz(to_cad(part, f.at)), axis=xyz(way(part, f.axis)), hole={k: f.v[k] for k in ("diameter", "depth")}, d=float(d), through=f.info["through"], name=f.id)


def hole_move(part, f, by):
    if f.info["type"] not in ("plain", "counterbore") or not f.info["through"] and f.info.get("bottom") != "flat":
        raise CannotFix("Only plain and counterbored holes can be moved here. Move this one in CAD.")
    return dict(kind="hole_move", at=xyz(to_cad(part, f.at)), axis=xyz(way(part, f.axis)), hole={k: f.v[k] for k in ("diameter", "depth", "cbore_diameter", "cbore_depth") if k in f.v},
                by=xyz(way(part, by)), name=f.id)


def resize_hole(solid, s):
    h, new = s["hole"], float(s["d"])
    if new <= 0:
        raise CannotFix("The diameter has to be more than zero.")
    full = one(BRepAlgoAPI_Fuse(solid, hole_tool(h, s["at"], s["axis"])).Shape()) if new < h["diameter"] else solid
    if full is not solid and abs(volume(full) - volume(solid) - math.pi / 4 * h["diameter"] ** 2 * h["depth"]) > 1e-4:
        raise CannotFix("This hole does not start and end on flat faces, so it was not resized. Change it in CAD.")
    out = one(BRepAlgoAPI_Cut(full, hole_tool({**h, "diameter": new}, s["at"], s["axis"])).Shape())
    end = np.array(s["at"]) - h["depth"] * np.array(s["axis"])
    return out, [box_about([s["at"], end], max(new, h["diameter"]) / 2)], math.pi / 4 * (h["diameter"] ** 2 - new ** 2) * h["depth"]


def move_hole(solid, s):
    h, at, by = s["hole"], np.array(s["at"]), np.array(s["by"])
    tool, there = hole_tool(h, at, s["axis"]), hole_tool(h, at + by, s["axis"])
    size = volume(tool)
    full = one(BRepAlgoAPI_Fuse(solid, tool).Shape())
    if abs(volume(full) - volume(solid) - size) > 1e-4:
        raise CannotFix("This hole does not start and end on flat faces, so it was not moved. Move it in CAD.")
    if abs(volume(BRepAlgoAPI_Common(full, there).Shape()) - size) > 1e-4:
        raise CannotFix("The hole would break into another hole or out of the part there. Move it less.")
    r, end = max(h["diameter"], h.get("cbore_diameter", 0)) / 2, at - h["depth"] * np.array(s["axis"])
    return one(BRepAlgoAPI_Cut(full, there).Shape()), [box_about([at, end], r), box_about([at + by, end + by], r)], 0.0


def draft(solid, s):
    pull, base, a = unit(np.array(s["pull"], float)), np.array(s["base"], float), math.radians(float(s["angle"]))
    if not 0 < s["angle"] <= 15:
        raise CannotFix("Draft is normally between 0.5 and 5 degrees.")
    mk, n = BRepOffsetAPI_DraftAngle(solid), 0
    for i, f in enumerate(explore(solid, TopAbs_FACE)):
        k = Face(i, f)
        if (k.kind == "plane" and abs(np.dot(k.n, pull)) < 1e-6 or k.kind == "cylinder" and parallel(k.d, pull)) and (
                not s.get("only") or any(distance(vertex(p), k.face)[0] < 5 * NEAR for p in s["only"])):
            mk.Add(k.face, gp_Dir(*map(float, pull)), a, gp_Pln(pnt(base), gp_Dir(*map(float, pull))))
            if not mk.AddDone():
                raise CannotFix("One of the walls cannot be given draft. Fillets usually have to come after draft, so do this one in CAD.")
            n += 1
    if not n:
        raise CannotFix("There are no straight walls along this direction.")
    return round_off(mk, "Draft could not be applied to these walls. Do it in CAD before the fillets."), None, None


def outline(solid, s, p=None):
    """A flat plate whose edge is made of hundreds of scraps, rebuilt from as few lines and arcs as stay within the tolerance."""
    from .part import Part
    from .profile import CannotCut, loop_area
    tol = float(s["tol"])
    p = p or Part("plate", solid)
    if p.family != "plate" or not p.thickness:
        raise CannotFix("Only flat plates can have their outline rebuilt.")
    try:
        loops = outlines(p)
    except CannotCut as e:
        raise CannotFix(str(e)) from None
    new = [tidy_loop(l, tol) for l in loops]
    y = np.cross(p.z, p.x)
    at = lambda q: p.origin + q[0] * p.x + q[1] * y
    wires = []
    for l in new:
        w = BRepBuilderAPI_MakeWire()
        for k in l:
            if k.kind == "circle":
                w.Add(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(pnt(at(k.c)), gp_Dir(*map(float, p.z))), k.r)).Edge())
            elif k.kind == "arc":
                w.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(pnt(at(k.pts[0])), pnt(at(k.sample(k.sweep() / 2)[1])), pnt(at(k.pts[-1]))).Value()).Edge())
            else:
                for a, b in zip(k.pts, k.pts[1:]):
                    w.Add(BRepBuilderAPI_MakeEdge(pnt(at(a)), pnt(at(b))).Edge())
        if not w.IsDone():
            raise CannotFix("The rebuilt outline does not close, so it was not used.")
        wires.append(w.Wire())
    up = gp_Vec(*map(float, p.thickness * p.z))
    blocks = [BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(w, True).Face(), up).Shape() for w in wires]
    out = blocks[0]
    for b in blocks[1:]:
        out = BRepAlgoAPI_Cut(out, b).Shape()
    out = one(out)
    # proof: every point of the old outline lies on the new one within tol, and every point of the new one on the old
    from shapely import Polygon, distance as apart, points
    from shapely.geometry import LineString
    fine = lambda l: np.concatenate([np.array(q.sample(.25))[:-1] if q.kind != "poly" else np.array(q.pts)[:-1] for q in l])
    closed = lambda a: LineString(np.vstack([a, a[:1]]))
    moved, plus, minus = 0.0, 0.0, 0.0
    for i, (l, n) in enumerate(zip(loops, new)):
        if len(l) == len(n) and all(q is w for q, w in zip(l, n)):
            continue
        a, b = fine(l), fine(n)
        moved = max(moved, float(apart(points(a), closed(b)).max()), float(apart(points(b), closed(a)).max()))
        a, b = Polygon(a), Polygon(b)
        grew, shrank = b.difference(a).area * p.thickness, a.difference(b).area * p.thickness
        plus, minus = plus + (shrank if i else grew), minus + (grew if i else shrank)
    if moved > tol * 1.01:
        raise CannotFix(f"The outline could not be rebuilt within {number(tol)} mm.")
    want = (abs(loop_area(new[0])) - sum(abs(loop_area(l)) for l in new[1:])) * p.thickness
    if abs(volume(out) - want) > 1e-7 * want + 1e-5:
        raise CannotFix("The rebuilt plate does not match its outline, so it was not used.")
    return out, plus, minus, moved


def outlines(p):
    """Every closed outline of a plate, ignoring names and second operations."""
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_WIRE
    from .profile import CannotCut, chain, loop_area, make_seg
    flat = lambda q: (float(q[0]), float(q[1]))
    tops = [f for f in p.faces if f.kind == "plane" and f.n[2] > 1 - 1e-9 and abs(f.edges[0].mid[2] - p.hi[2]) < 1e-5]
    if len(tops) != 1 or not all(f.kind != "plane" or abs(f.n[2]) < 1e-6 or abs(f.n[2]) > 1 - 1e-9 for f in p.faces):
        raise CannotCut("The plate's edges are not square to it, or its top is in separate pieces.")
    loops = []
    for w in explore(tops[0].face, TopAbs_WIRE):
        es = [p.edges[p.edge_no.FindIndex(e) - 1] for e in explore(w, TopAbs_EDGE)]
        loops += chain([make_seg(e, flat) for e in es])
    return sorted(loops, key=lambda l: -abs(loop_area(l)))


def tidy_loop(loop, tol):
    """Runs of short pieces become one line or one arc, as long as every original point stays within the tolerance."""
    from .profile import Seg
    if loop[0].kind == "circle":
        return loop
    long_ = 20 * tol
    pts, keep = [], []                                      # corner points, and whether the piece after each must be kept as it is
    for s in loop:
        if s.kind == "poly":
            for a, b in zip(s.pts, s.pts[1:]):
                pts.append(a)
                keep.append(None)
        else:
            pts.append(s.pts[0])
            size = math.dist(s.pts[0], s.pts[-1]) if s.kind == "line" else s.r * math.radians(s.sweep())
            keep.append(s if size > max(long_, 2.5) or s.kind == "arc" and s.sweep() > 20 else None)
    n = len(pts)
    first = next((i for i, k in enumerate(keep) if k is not None), 0)
    pts, keep = pts[first:] + pts[:first] + [pts[first]], keep[first:] + keep[:first]
    out, i = [], 0
    while i < n:
        if keep[i] is not None:
            out.append(keep[i])
            i += 1
            continue
        end = i + 1
        while end < n and keep[end] is None:
            end += 1
        run = [np.array(q) for q in pts[i:end + 1]]
        out += fit(run, tol)
        i = end
    return out


def fit(run, tol):
    """As few lines and arcs as keep every point, and every middle between points, within tol."""
    from .profile import Seg
    a, b = run[0], run[-1]
    tup = lambda q: (float(q[0]), float(q[1]))
    if len(run) == 2:
        return [Seg("line", [tup(a), tup(b)])]
    pts = np.array(run + [(p + q) / 2 for p, q in zip(run, run[1:])])
    d = b - a
    L = np.linalg.norm(d)
    if L > 1e-9:
        off = abs(d[0] * (pts[:, 1] - a[1]) - d[1] * (pts[:, 0] - a[0])) / L
        if off.max() <= tol:
            return [Seg("line", [tup(a), tup(b)])]
        # the arc through both ends whose middle best fits the points
        m, nrm = (a + b) / 2, np.array((-d[1], d[0])) / L
        u, v = (pts - m) @ (d / L), (pts - m) @ nrm
        away = abs(v) > 1e-6
        if away.any():
            h = float(np.median((u[away] ** 2 + v[away] ** 2 - (L / 2) ** 2) / (2 * v[away])))    # centre on the line halfway between the ends
            c, r = m + h * nrm, math.hypot(h, L / 2)
            if r < 1e5 and abs(np.linalg.norm(pts - c, axis=1) - r).max() <= tol:
                ang = np.unwrap(np.arctan2(*(np.array(run) - c).T[::-1]))
                turn = ang[-1] - ang[0]
                if 1e-6 < abs(turn) < 2 * math.pi - 1e-3 and (np.diff(ang) * np.sign(turn) > -1e-9).all():
                    s, e = math.degrees(ang[0]) % 360, math.degrees(ang[-1]) % 360
                    return [Seg("arc", [tup(a), tup(b)], tup(c), float(r), *((s, e) if turn > 0 else (e, s)), turn > 0)]
        k = int(np.argmax(off[1:len(run) - 1])) + 1
    else:
        k = len(run) // 2
    k = len(run) // 2 if L > 1e-9 and len(run) > 8 and corner_free(run, k) else k
    return fit(run[:k + 1], tol) + fit(run[k:], tol)


def corner_free(run, k):
    """No visible corner at the furthest point, so split a long curve in the middle and not there."""
    p, q = run[k] - run[k - 1], run[k + 1] - run[k]
    return abs(math.atan2(p[0] * q[1] - p[1] * q[0], float(p @ q))) < math.radians(12)


WORK = dict(corner_radius=corner_radius, corner_relief=corner_relief, bend_radius=bend_radius, hole_size=resize_hole, hole_move=move_hole, draft=draft)


def run(solid, step, part=None):
    """One recipe step on a body in CAD coordinates, proved."""
    try:
        if step["kind"] == "outline":                       # a flat plate is proved in two dimensions
            after, plus, minus, moved = outline(solid, step, part)
        else:
            after, zones, expected = WORK[step["kind"]](solid, step)
            plus, minus, moved = prove(solid, after, zones, expected)
    except Exception as e:
        if not kernel(e):
            raise
        raise CannotFix("The geometry is too tangled for this repair. Do it in CAD.") from e
    return Made(after, step, volume(after) - volume(solid), moved, plus, minus, changed_faces(solid, after))


def make(part, step):
    return run(part.original, step, part)


# ---------- what to offer ----------
STEPS = (.5, 1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 16, 20, 25)


def offers(project, evaluation=None):
    """Every repair worth offering for the problems the checks found. Nothing is offered where nothing is wrong."""
    p, out = project.part, []
    if not p.valid:
        return out                                          # nothing can be proved on a body that is not sound
    ev = evaluation or project.evaluate()
    bad = [(r.rule, i) for r in ev.rules for i in r.items if i.status in ("FAIL", "ADVICE")]
    if any(r.measure == 'count("sharp_corner")' or r.scope == "corner" for r, _ in bad):
        out += corners(project, bad)
    if p.sharp_sheet and (project.process in ("sheet", None) or any(r.measure == "unfolds" for r, _ in bad)):
        out += bends(p)
    for rule, item in bad:
        f = item.feature
        if f is not None and f.kind == "hole" and rule.measure in ("edge_distance", "bend_distance") and rule.op == ">=":
            out += away(p, f, rule, item)
        elif f is not None and f.kind == "hole" and rule.measure == "diameter" and rule.op == ">=" and f.info["type"] == "plain":
            out.append(Offer("hole_size", f"Make hole {f.id} larger", "It is smaller than the limit.", {**hole_size(p, f, item.limit), "d": None},
                             [Choice(f"Ø{number(item.limit)}", {"d": float(item.limit)}, "The smallest the limit allows", True)], [f.id], rule.id, "Diameter"))
    short = next((i for r, i in bad if r.measure == "least_draft"), None)
    if short:
        out.append(tilt(project, short))
    if p.family == "plate" and p.prismatic and (n := ragged(p)):
        out.append(Offer("outline", "Rebuild the ragged outline", f"The edge is made of {n} tiny pieces. A machine stutters along it, and it cannot be dimensioned.", dict(kind="outline", tol=.02),
                         [Choice("Within 0.02 mm", {"tol": .02}, "Closer than any cutting process holds", True), Choice("Within 0.05 mm", {"tol": .05}, "Fewer pieces")], [], "", "Furthest the edge may move"))
    return out


def tilt(project, item):
    """Draft on every wall along the pull, measured from the face it stands on."""
    p, q, need = project.part, project.pull(), float(item.limit)
    d, n = np.array(q.way), len(q.walls)
    low = min(float((triangles(f.face) @ d).min()) for f in p.faces if f.area > 0)
    s = dict(kind="draft", pull=xyz(way(p, d)), base=xyz(to_cad(p, low * d)), only=[xyz(to_cad(p, p.faces[i].snap(p.faces[i].spot(), None)[0])) for i in q.walls])
    sizes = sorted({need, need + .5, need + 1, need + 2})
    return Offer("draft", f"Give {n} wall{'s' * (n != 1)} draft", f"Walls at {number(q.draft, 2)}° drag on the mould and scrape as the part comes out.", s,
                 [Choice(f"{number(a)}°", {"angle": float(a)}, "The least the limit allows" if a == need else "Leaves the mould more easily", a == need) for a in sizes], [], item_rule(project), "Angle")


def item_rule(project):
    return next((r.id for r in project.rules if r.measure == "least_draft"), "")


def ragged(p):
    """How many scraps the plate's edge is made of, if that is far more than it needs."""
    small = [f for f in p.walls if f.kind in ("plane", "free") and f.area / p.height < 2.0]
    return len(small) if len(small) >= 12 else 0


def home(p, faces):
    """The pocket or cut-out these walls belong to."""
    return next((q for q in p.features if q.kind in ("pocket", "cutout") and set(q.info["walls"]) & set(faces)), None)


def corners(project, bad):
    p, groups = project.part, {}
    least = smallest_cutter(project) / 2
    for f in p.of("sharp_corner"):
        q = home(p, f.info["walls"])
        groups.setdefault(q.id if q else f.id, [q, [], []])[1].append(f)
    for rule, i in bad:
        if rule.scope == "corner" and i.feature is not None and i.feature.kind == "corner":
            q = home(p, i.feature.faces)
            groups.setdefault(q.id if q else i.feature.id, [q, [], []])[2].append((i.feature, i.limit))
    out = []
    for key, (q, sharp, small) in groups.items():
        where = f"pocket {q.id}" if q and q.kind == "pocket" else f"cut-out {q.id}" if q else "this inside corner"
        depth = max([f.v["depth"] for f in sharp] + [f.v["depth"] for f, _ in small])
        room = min((q.v["width"],) if q else (f.v["depth"] * 4 for f in sharp), default=math.inf) / 2
        good = max([least] + [float(l) for _, l in small] + [ratio(project) * depth])
        others = sorted({round(f.v["corner_radius"], 3) for f in p.features if f.kind in ("pocket", "cutout") and f is not q and f.v["corner_radius"] >= least})
        match = next((r for r in others if r >= good - 1e-9 and r < room), None)
        sizes = {r for r in STEPS if least <= r < room and r <= 2.5 * max(good, least)} | ({match} if match else set())
        if not sizes:
            sizes = {round(min(good, room * .9), 1)}
        best = match or min((r for r in sizes if r >= good - 1e-9), default=max(sizes))
        pick = sorted(sorted(sizes, key=lambda r: abs(r - best))[:4])
        why = lambda r: (f"Matches {next(f.id for f in p.features if f.kind in ('pocket', 'cutout') and f is not q and abs(f.v['corner_radius'] - r) < 1e-3)}, so one tool cuts both" if r == match
                         else f"The least a {number(2 * r)} mm cutter leaves, so it has to stop in the corner" if abs(r - least) < 1e-9
                         else "Deep for this radius, so it cuts slowly" if r < good - 1e-9 else "Lets a stiffer cutter in")
        choices = [Choice(f"R{number(r)}", {"r": float(r)}, why(r), r == best) for r in pick]
        ids = [q.id] if q else [f.id for f in sharp]
        if sharp:
            at = [xyz(to_cad(p, f.at)) for f in sharp]
            ways = [[xyz(way(p, n)) for n in f.info["ways"]] for f in sharp]
            out.append(Offer("corner_radius", f"Round the corners of {where}" if q else "Round this inside corner", f"A round cutter cannot leave a square corner. Your smallest is {number(2 * least)} mm, so R{number(least)} is the least it can cut.",
                             dict(kind="corner_radius", at=at), choices, ids, "sharp_corners", "Radius"))
            notch = [r for r in pick if r * 2 < room] or pick[:1]
            out.append(Offer("corner_relief", f"Cut reliefs in the corners of {where}", "A square-cornered part still drops in.", dict(kind="corner_relief", at=at, ways=ways),
                             [Choice(f"Ø{number(2 * r)} relief", {"r": float(r)}, "", r == notch[0]) for r in notch[:2]], ids, "sharp_corners", "Cutter radius"))
        by_size = {}
        for f, _ in small:
            by_size.setdefault(round(f.v["radius"], 5), []).append(f)
        for old, fs in by_size.items():
            spots, points = [], []
            for f in fs:
                k = p.faces[f.faces[0]]
                walls = [p.other(e, k) for e in k.edges if e.kind == "line"]
                walls = [w for w in walls if w is not None and w.kind == "plane"]
                if len(walls) != 2:
                    continue
                c, d = np.array(f.at), unit(k.d)
                points.append(xyz(to_cad(p, c + np.linalg.solve(np.array([walls[0].n, walls[1].n, d]), [-k.r, -k.r, 0.0]))))
                spots.append(xyz(to_cad(p, k.snap(k.spot(), None)[0])))
            bigger = [c for c in choices if c.values["r"] > old + 1e-6]
            if spots and bigger:
                if not any(c.suggested for c in bigger):
                    bigger[0].suggested = True
                out.append(Offer("corner_radius", f"Open the corners of {where}", f"R{number(old)} is small for a corner {number(depth)} mm deep. The thin cutter bends and chatters.",
                                 dict(kind="corner_radius", at=spots, old=old, sharp=points), bigger, ids, "corner_radius", "Radius"))
    return out


def smallest_cutter(project):
    if project.tools:
        return min(t["d"] for t in project.tools)
    v, _ = project.parameter("cutter_min") if "cutter_min" in project.parameters else (None, None)
    return float(v) if isinstance(v, (int, float)) and v > 0 else 6.0


def ratio(project):
    v, _ = project.parameter("corner_ratio") if "corner_ratio" in project.parameters else (None, None)
    return float(v) if isinstance(v, (int, float)) else 1 / 3


def bend_lines(p):
    """Each inside corner line of a sheet drawn sharp, with the outside corner line one thickness behind it."""
    t, out, square = p.sharp_sheet, [], True
    lines = [e for e in p.edges if e.kind == "line" and len(e.faces) == 2]
    for e in (e for e in lines if e.meet == "concave"):
        a, b = (p.faces[i] for i in e.faces)
        if a.kind != "plane" or b.kind != "plane":
            continue
        d = unit(e.b - e.a)
        back = e.mid + np.linalg.solve(np.array([a.n, b.n, d]), [-t, -t, 0.0])
        near = min((x for x in lines if x.meet == "convex" and parallel(unit(x.b - x.a), d, 1e-2)), key=lambda x: np.linalg.norm(np.cross(x.mid - back, d)), default=None)
        if near is None or np.linalg.norm(np.cross(near.mid - back, d)) > .05 * t:
            return [], False                                # walls of unequal thickness, or three walls meeting
        out.append((e, near))
        square = square and abs(near.length - e.length) < 1e-4 and np.linalg.norm(np.cross(near.mid - back, d)) < 1e-4 and abs(np.dot(near.mid - back, d)) < 1e-4
    return out, square


def bends(p):
    pairs, square = bend_lines(p)
    t = p.sharp_sheet
    uneven = next((n for n in p.notes if "not equally thick" in n), None)
    if not pairs or uneven:
        return [Offer("bend_radius", "Give the bends a radius", uneven or "Three walls meet at a corner, which one sheet cannot do without a cut-out there. Change it in CAD.", {}, [], [], "unfolds")]
    s = dict(kind="bend_radius", t=t, square=square, at=[[xyz(to_cad(p, a.mid)), xyz(to_cad(p, b.mid))] for a, b in pairs])
    n = len(pairs)
    sizes = sorted({round(t * k, 2) for k in (1, 1.5, 2)} | {r for r in (1, 2, 3) if r >= t - 1e-9})[:4]
    return [Offer("bend_radius", f"Give the {'bend' if n == 1 else f'{n} bends'} a radius", "Metal cannot fold to a sharp line, and the flat size depends on the radius.", s,
                  [Choice(f"R{number(r)}", {"r": float(r)}, "One sheet thickness, which most steels and 5000-series aluminium take" if r == round(t, 2) else "Gentler, for harder alloys", r == round(t, 2)) for r in sizes],
                  [], "unfolds", "Inside radius")]


def away(p, f, rule, item):
    """Move a hole straight away from the edge or bend it crowds."""
    two = f.info.get("between", {}).get(rule.measure)
    if not two or f.info["type"] not in ("plain", "counterbore") or not f.info["through"] and f.info.get("bottom") != "flat":
        return []
    a, b = np.array(two[0]), np.array(two[1])
    d = a - b - np.dot(a - b, np.array(f.axis)) * np.array(f.axis)
    if np.linalg.norm(d) < 1e-6:
        return []
    need = float(item.limit) - float(item.measured)
    by = unit(d) * math.ceil((need - 1e-9) * 100) / 100
    return [Offer("hole_move", f"Move hole {f.id} {number(np.linalg.norm(by))} mm inwards", f"It is {number(item.measured, 2)} mm from the {'bend' if rule.measure == 'bend_distance' else 'edge'} and {number(item.limit, 2)} mm is asked for. Whatever bolts to it has to move as well.",
                  hole_move(p, f, by), [Choice(f"{number(np.linalg.norm(by))} mm", {}, "Just enough", True)], [f.id], rule.id)]
