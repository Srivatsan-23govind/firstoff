"""Exact 2D outlines made of lines, arcs and, only where the CAD has free curves, short straight pieces."""
import math
from dataclasses import dataclass, field

import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepTools import BRepTools
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.TopAbs import TopAbs_EDGE, TopAbs_WIRE
from shapely.geometry import Polygon

from .dims import number
from .geo import explore, parallel, vec
from .part import SHARP

CURVE_ERROR = .002              # mm between a free curve and the straight pieces that stand in for it
JOIN = 2e-3                     # ends closer than this are the same point


class CannotCut(Exception):
    pass


@dataclass
class Seg:
    kind: str                   # line, arc, circle or poly
    pts: list                   # end points, or all points of a poly
    c: tuple = None
    r: float = None
    a0: float = None            # degrees, always running counter-clockwise from a0 to a1
    a1: float = None
    ccw: bool = True            # direction of travel from pts[0] to pts[-1]

    def turned(self):
        return Seg(self.kind, self.pts[::-1], self.c, self.r, self.a0, self.a1, not self.ccw)

    def sweep(self):
        return 360.0 if self.kind == "circle" else (self.a1 - self.a0) % 360 or 360.0

    def sample(self, step=3.0):
        if self.kind in ("line", "poly"):
            return list(self.pts)
        n = max(2, math.ceil(self.sweep() / step))
        out = [(self.c[0] + self.r * math.cos(t), self.c[1] + self.r * math.sin(t))
               for t in (math.radians(self.a0 + self.sweep() * i / n) for i in range(n + 1))]
        return out if self.ccw else out[::-1]

    def green(self):
        """This piece's exact share of the enclosed area."""
        if self.kind in ("line", "poly"):
            return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(self.pts, self.pts[1:])) / 2
        s = math.radians(self.sweep())
        (x0, y0), (x1, y1) = self.sample()[0], self.sample()[-1]
        chord = x0 * y1 - x1 * y0
        bulge = self.r ** 2 * (s - math.sin(s)) * (1 if self.ccw else -1)
        return (chord + bulge) / 2


def make_seg(edge, flat):
    """One CAD edge as a 2D piece. flat() takes a 3D point to 2D and must keep lengths."""
    k = BRepAdaptor_Curve(edge.edge)
    a, b = k.FirstParameter(), k.LastParameter()
    p, q = flat(edge.a), flat(edge.b)
    if edge.kind == "line":
        return Seg("line", [p, q])
    if edge.kind == "circle":
        c = flat(edge.c)
        around = [math.degrees(math.atan2(y - c[1], x - c[0])) for x, y in (p, flat(edge.mid), q)]
        if all(abs(math.dist(c, flat(w)) - edge.r) < 1e-6 for w in (edge.a, edge.mid, edge.b)):     # lies flat in this view
            if abs(b - a) > 2 * math.pi - 1e-9:
                return Seg("circle", [p, p], c, edge.r, 0.0, 360.0)
            ccw = (around[1] - around[0]) % 360 < (around[2] - around[0]) % 360
            return Seg("arc", [p, q], c, edge.r, *((around[0], around[2]) if ccw else (around[2], around[0])), ccw)
    g = GCPnts_QuasiUniformDeflection(k, CURVE_ERROR)
    return Seg("poly", [p] + [flat(vec(g.Value(i))) for i in range(2, g.NbPoints())] + [q])


def chain(segs):
    """Join pieces end to end into closed loops, largest first. Raises if anything is left open or doubled."""
    left, loops = list(segs), []
    while left:
        run = [left.pop(0)]
        while run[0].kind != "circle" and math.dist(run[0].pts[0], run[-1].pts[-1]) > JOIN or len(run) == 1 and run[0].kind in ("line", "arc"):
            end = run[-1].pts[-1]
            near = min(((min(math.dist(end, s.pts[0]), math.dist(end, s.pts[-1])), i) for i, s in enumerate(left) if s.kind != "circle"), default=(math.inf, -1))
            if near[0] > JOIN:
                raise CannotCut("The outline has a gap in it. Repair the part in CAD.")
            s = left.pop(near[1])
            run.append(s if math.dist(end, s.pts[0]) <= math.dist(end, s.pts[-1]) else s.turned())
        loops.append(tidy(run))
    loops.sort(key=lambda l: -abs(loop_area(l)))
    return [[s.turned() for s in l[::-1]] if (loop_area(l) < 0) == (i == 0) and l[0].kind != "circle" else l for i, l in enumerate(loops)]


def tidy(run):
    """Arcs of one circle become that circle; pieces of one straight line become one line."""
    if run[0].kind == "arc" and all(s.kind == "arc" and math.dist(s.c, run[0].c) < 1e-5 and abs(s.r - run[0].r) < 1e-6 for s in run):
        if abs(sum(s.sweep() for s in run) - 360) < 1e-3:
            p = (run[0].c[0] + run[0].r, run[0].c[1])
            return [Seg("circle", [p, p], run[0].c, run[0].r, 0.0, 360.0)]
    out = []
    for s in run:
        if out and s.kind == out[-1].kind == "line":
            a, b, c = np.array(out[-1].pts[0]), np.array(out[-1].pts[1]), np.array(s.pts[1])
            u, w = b - a, c - b
            if abs(u[0] * w[1] - u[1] * w[0]) < 1e-9 * max(1.0, np.linalg.norm(u) * np.linalg.norm(w)) and u @ w > 0:
                out[-1] = Seg("line", [out[-1].pts[0], s.pts[1]])
                continue
        out.append(s)
    return out


def loop_area(loop):
    if loop[0].kind == "circle":
        return math.pi * loop[0].r ** 2
    return sum(s.green() for s in loop)


def total_area(loops):
    return abs(loop_area(loops[0])) - sum(abs(loop_area(l)) for l in loops[1:])


def polygon(loops, step=2.0):
    ring = lambda l: [p for s in l for p in s.sample(step)[:-1]]
    return Polygon(ring(loops[0]), [ring(l) for l in loops[1:]])


@dataclass
class Cut:
    loops: list                 # outside first, then every hole
    length: float
    width: float
    area: float
    second: list = field(default_factory=list)      # work left for another machine, in words
    square: bool = True
    of: list = field(default_factory=list)          # feature number for each loop, "" for the outside


def second_step(f, thread=None):
    """What is left to do to a hole after the through cut, or None."""
    v, d = f.v, number
    bits = []
    if f.info["type"] in ("counterbore", "stepped"):
        bits.append(f"counterbore Ø{d(v['cbore_diameter'])} × {d(v['cbore_depth'])} deep")
    if "csk_diameter" in v:
        bits.append(f"countersink Ø{d(v['csk_diameter'])} × {d(v['csk_angle'])}°")
    if not f.info["through"]:
        bits.append(f"drill Ø{d(v['diameter'])} × {d(v['depth'])} deep")
    if thread:
        bits.append(f"tap {thread}")
    if not bits:
        return None
    side = "" if abs(f.axis[2]) < .999 or bits == [f"tap {thread}"] else ", from the side shown" if f.axis[2] > 0 else ", from the far side"
    return f"{f.id}: {' and '.join(bits)}{side}"


def cut_profile(part, threads=None):
    """The full-size outline to cut, seen from the top of the part."""
    if part.family != "plate" and not part.prismatic:
        raise CannotCut(f"This looks like bent sheet with perfectly sharp corners. {SHARP}" if part.sharp_sheet else "This part is not flat with one thickness, so there is no single outline to cut.")
    flat = lambda p: (float(p[0]), float(p[1]))
    threads = threads or {}
    sides = []
    for z, s in ((part.hi[2], 1), (part.lo[2], -1)):
        for f in part.faces:
            if f.kind == "plane" and f.n[2] * s > 1 - 1e-9 and abs(f.edges[0].mid[2] - z) < 1e-5:
                outer = BRepTools.OuterWire_s(f.face)
                rings = []
                for w in explore(f.face, TopAbs_WIRE):
                    es = [part.edges[part.edge_no.FindIndex(e) - 1] for e in explore(w, TopAbs_EDGE)]
                    loops = chain([make_seg(e, flat) for e in es])
                    if len(loops) != 1:
                        raise CannotCut("The outline crosses itself. Repair the part in CAD.")
                    rings.append((loops[0], es, w.IsSame(outer)))
                sides.append((f, rings))
    if len(sides) != 2:
        n = len(part.slivers)
        raise CannotCut("The top or bottom face is in separate pieces" + (f", and {n} tiny faces were left over from cuts. Clean that edge" if n else ". Merge them") + " in CAD and export again.")
    sides.sort(key=lambda s: -abs(loop_area(next(l for l, _, o in s[1] if o))))
    face, rings = sides[0]
    outside, loops, names, second = next(l for l, _, o in rings if o), [], [], []
    if part.odd_edges:
        big, small = (polygon([next(l for l, _, o in s[1] if o)]) for s in sides)
        if not big.buffer(.02).contains(small):
            raise CannotCut("Two or more edges slope in different directions, so no single outline covers the part. Make the edges square in CAD, or choose milling.")
        n = len(part.odd_edges)
        second.append(f"{n} edge{'s are' if n > 1 else ' is'} not square to the sheet. Cut to the larger outline, then shape to the STEP file.")
    for side, rs in sides:
        for loop, es, is_outer in rs:
            if is_outer:
                continue
            f = next((part.faces[i].used for e in es for i in e.faces if i != side.i and part.faces[i].used is not None), None)
            if f is None:
                f = next((q for q in part.features if q.kind in ("cutout", "pocket") and set(q.info["walls"]) & {i for e in es for i in e.faces}), None)
            if f is None:
                raise CannotCut("There is an opening in this part that could not be identified.")
            if f.id in names or any(s.startswith(f.id + ":") for s in second) and (f.kind == "pocket" or not f.info["through"]):
                continue
            if f.kind == "hole":
                more = second_step(f, threads.get(f.id))
                if more:
                    second.append(more)
                if f.info["through"]:
                    if not parallel(np.array(f.axis), np.array((0., 0., 1.))):
                        raise CannotCut(f"{f.name} is not square to the sheet.")
                    c, r = (f.at[0], f.at[1]), f.v["diameter"] / 2
                    loops.append([Seg("circle", [(c[0] + r, c[1])] * 2, c, r, 0.0, 360.0)])
                    names.append(f.id)
            elif f.kind == "pocket" or not f.info.get("through", True):
                second.append(f"{f.id}: mill {f.kind} {number(f.v['length'])} × {number(f.v['width'])} × {number(f.v['depth'])} deep")
            else:
                loops.append(loop)
                names.append(f.id)
    all_loops = [outside] + loops
    pts = np.array([p for s in outside for p in s.sample()])
    if part.prismatic and not second:
        if abs(total_area(all_loops) - face.area) > 1e-6 * face.area + .01 * sum(s.kind == "poly" for l in all_loops for s in l):
            raise CannotCut("The outline does not add up to the area of the CAD face, so it was not written. Please report this part.")
    return Cut(all_loops, float(np.ptp(pts[:, 0])), float(np.ptp(pts[:, 1])), total_area(all_loops), second, part.prismatic, [""] + names)
