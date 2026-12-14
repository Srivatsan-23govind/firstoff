"""One solid part: what kind of part it is, its features, and its sizes.

The part is moved into its own frame first (largest flat face down, longest straight sides along x), so
every position reported is measured from the part's own lower-left corner.

A value missing from Feature.v could not be measured. math.inf means there is nothing to measure to,
such as the distance to the next hole on a part with one hole.
"""
import math
from dataclasses import dataclass, field

import numpy as np
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_WIRE
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS
from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as EdgeMap
from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as ShapeMap

from .geo import (Edge, Face, Inside, Rays, bounds, centroid, checked_box, circle_fit, distance, edge_points, explore, extent_by_planes,
                  normal_on_edge, parallel, same_line, surface, to_frame, triangles, unit, vertex, volume)

NAMES = {"hole": "Hole", "slot": "Slot", "pocket": "Pocket", "cutout": "Cut-out", "corner": "Inside corner",
         "sharp_corner": "Sharp inside corner", "fillet": "Inside radius", "round": "Outside radius", "bend": "Bend",
         "diameter": "Outside diameter", "boss": "Boss", "taper": "Taper", "angled_face": "Angled face", "sphere": "Ball surface"}
LETTER = {"hole": "H", "slot": "S", "pocket": "P", "cutout": "W", "corner": "C", "sharp_corner": "K", "fillet": "R", "round": "E",
          "bend": "B", "diameter": "D", "boss": "M", "taper": "T", "angled_face": "A", "sphere": "Q"}
X, Y, Z = np.eye(3)
FULL = math.radians(359)


@dataclass(eq=False)
class Feature:
    kind: str
    v: dict                                     # measured values in mm or degrees
    info: dict = field(default_factory=dict)    # words and flags
    faces: list = field(default_factory=list)   # face numbers, for highlighting
    at: tuple = (0, 0, 0)
    axis: tuple = (0, 0, 1)
    id: str = ""

    @property
    def name(self):
        return f"{NAMES[self.kind]} {self.id}"


@dataclass
class CrossCheck:
    name: str
    first: float
    second: float
    tol: float
    how: str

    @property
    def ok(self):
        return abs(self.first - self.second) <= self.tol


def span(edges, p, d):
    """How far a set of edges reaches along a line."""
    s = np.concatenate([(edge_points(e) - p) @ d for e in edges])
    return float(s.min()), float(s.max())


def off_axis(q, p, d):
    return float(np.linalg.norm(q - p - np.dot(q - p, d) * d))


def merged(solid):
    """The same body with faces and edges that CAD left split joined up again, if that changes nothing else."""
    u = ShapeUpgrade_UnifySameDomain(solid, True, True, False)
    u.Build()
    found = list(explore(u.Shape(), TopAbs_SOLID))
    if len(found) != 1:
        return solid
    new = TopoDS.Solid(found[0])
    count = lambda q: sum(1 for _ in explore(q, TopAbs_FACE))
    if count(new) >= count(solid) or not BRepCheck_Analyzer(new).IsValid():
        return solid
    same = abs(volume(new) - volume(solid)) <= 1e-9 * volume(solid) and abs(surface(new) - surface(solid)) <= 1e-9 * surface(solid)
    return new if same and np.allclose(bounds(new), bounds(solid), atol=1e-6, rtol=0) else solid


SHARP = "A real bend has an inside radius, and the flat size depends on it. Add the bend radius in CAD and it can be unfolded."


class Part:
    def __init__(self, name, solid):
        self.name, self.given = name, solid     # given: the body exactly as it came from CAD
        self.notes = []
        if volume(solid) <= 0:
            raise ValueError(f"{name} is not a closed solid, so nothing can be measured on it. Repair it in CAD first.")
        self.valid = BRepCheck_Analyzer(solid).IsValid()
        self.original = solid = merged(solid) if self.valid else solid
        self._place(*self._frame(solid))
        if self._openings_face_down():
            self._place(self.origin, -self.z, self.x)
        self._spacing()                         # slow, so only once the part is the right way up
        self._walls()
        self._oddities()
        if not self.valid:
            self.notes.append("The CAD model has geometry faults, such as edges that do not meet. Repair it in CAD before release.")
        self._number()
        self._crosscheck()

    def _oddities(self):
        """Things that are legal in CAD but cause trouble in a workshop."""
        # tiny faces, nearly always left behind by repeated cuts. Twice the area over the outline is the width of a thin strip.
        self.slivers = [f.i for f in self.faces if f.area < 4 and 2 * f.area / max(sum(e.length for e in f.edges), 1e-9) < .4]
        if self.slivers:
            n = len(self.slivers)
            self.notes.append(f"{n} tiny face{'s' * (n > 1)}, narrower than about 0.4 mm. {'These are' if n > 1 else 'This is'} usually left over from cuts in CAD. Shown in violet.")
        # sheet drawn with knife-sharp corners: flat walls of one thickness in two or more directions, and nothing else
        self.sharp_sheet = None
        if self.family == "machined":
            flats = sorted((f for f in self.faces if f.kind == "plane"), key=lambda f: -f.area)
            on = lambda f: f.edges[0].mid           # a point on the face itself: walls in real CAD can be a hair out of parallel
            for f in flats[:1]:
                for t in sorted({round(abs(float(np.dot(on(g) - on(f), f.n))), 2) for g in flats if np.dot(g.n, f.n) < -1 + 1e-6}):
                    if not 0 < t <= 8:
                        continue
                    paired, ways, walls = [], [], []
                    for a in flats:
                        gaps = [g for g in (abs(float(np.dot(on(b) - on(a), a.n))) for b in flats if np.dot(a.n, b.n) < -1 + 1e-6 and min(a.area, b.area) > 4 * t * t) if abs(g - t) < .05 * t]
                        if gaps:
                            paired.append(a)
                            walls.append(min(gaps))
                            if not any(parallel(a.n, w, 1e-4) for w in ways):
                                ways.append(a.n)
                    if len(ways) > 1 and abs(t * sum(a.area for a in paired) / 2 - self.volume) < .05 * self.volume:
                        self.sharp_sheet = t
                        self.notes.append(f"This looks like {t:g} mm sheet with perfectly sharp corners. {SHARP}")
                        if max(walls) - min(walls) > .005:
                            self.notes.append(f"Its walls are not equally thick: {min(walls):.3f} to {max(walls):.3f} mm. One sheet has one thickness, so correct this in CAD.")
                        return

    # ---------- frame ----------
    def _frame(self, solid):
        faces = [Face(i, f) for i, f in enumerate(explore(solid, TopAbs_FACE))]
        lo, _ = bounds(solid)
        self.turn_axis = self._turned_axis(faces)
        if self.turn_axis:
            p, d = self.turn_axis
            side = next((f.d for f in faces if f.kind == "cylinder" and f.concave and abs(np.dot(f.d, d)) < 1e-6), None)
            return p, side if side is not None else unit(np.cross(d, X if abs(d[0]) < .9 else Y)), d
        # z: the direction with the most flat area. Ties go to the CAD's own axes, so a cube stays as drawn.
        z = self._best([(f.n, f.area) for f in faces if f.kind == "plane"], (Z, Y, X), lambda a, b: parallel(a, b, 1e-5))
        z = Z if z is None else z
        # x: the direction, or the one square to it, with the greatest length of straight edge lying flat
        runs = []
        for e in self._unique_edges(solid):
            if e.kind == "line" and e.length > 1e-6:
                d = unit(e.b - e.a)
                if abs(np.dot(d, z)) < 1e-6:
                    runs.append((d, e.length))
        x = self._best(runs, [a for a in (X, Y, Z) if abs(np.dot(a, z)) < 1e-6], lambda a, b: parallel(a, b, 1e-5) or abs(np.dot(a, b)) < 1e-5)
        if x is None:                           # no straight sides: use a line between two holes
            holes = [f.p for f in faces if f.kind == "cylinder" and f.concave and parallel(f.d, z, 1e-5)]
            gaps = [(b - a) - np.dot(b - a, z) * z for a in holes for b in holes]
            x = next((unit(w) for w in gaps if np.linalg.norm(w) > 1e-3), unit(np.cross(z, X if abs(z[0]) < .9 else Y)))
        s, _ = to_frame(solid, lo, z, x)
        a, b = bounds(s)
        if (b - a)[0] < (b - a)[1] - 1e-6:
            x = np.cross(z, x)
        return lo, z, x

    @staticmethod
    def _unique_edges(shape):
        m = ShapeMap()
        TopExp.MapShapes_s(shape, TopAbs_EDGE, m)
        return [Edge(m.FindKey(i)) for i in range(1, m.Extent() + 1)]

    @staticmethod
    def _best(items, prefer, same):
        groups = []
        for d, w in items:
            g = next((g for g in groups if same(g[0], d)), None)
            if g:
                g[1] += w
            else:
                groups.append([d, w])
        if not groups:
            return None
        top = max(w for _, w in groups)
        good = [d for d, w in groups if w > .99 * top]
        for axis in prefer:
            if any(same(d, axis) for d in good):
                return axis.copy()
        d = good[0]
        return d if d[np.argmax(abs(d))] > 0 else -d

    @staticmethod
    def _turned_axis(faces):
        """The axis of a part that is round about one line, or None."""
        round_ = [f for f in faces if f.kind in ("cylinder", "cone", "torus")]
        groups = []
        for f in round_:
            g = next((g for g in groups if same_line(g[0], g[1], f.p, f.d)), None)
            if g:
                g[2] += f.area
            else:
                groups.append([f.p, unit(f.d), f.area])
        if not groups:
            return None
        p, d, a = max(groups, key=lambda g: g[2])
        mine = [f for f in round_ if same_line(p, d, f.p, f.d)]
        ends = [f for f in faces if f.kind == "plane" and parallel(f.n, d, 1e-5)]
        total, flat = sum(f.area for f in faces), sum(f.area for f in ends)
        outside = [f for f in mine if not f.concave and f.kind != "torus"]
        if a + flat < .85 * total or a < .25 * total or sum(f.sweep for f in outside) < math.pi:
            return None
        d = d if d[np.argmax(abs(d))] > 0 else -d
        lo, hi = span([e for f in mine for e in explore(f.face, TopAbs_EDGE)], p, d)
        widest = max((f.r for f in outside if f.kind == "cylinder"), default=0)
        if hi - lo <= .5 * widest and len({round(float(np.dot(f.p - p, d)), 5) for f in ends}) == 2:
            if all(f in ends or f.kind == "cylinder" and parallel(f.d, d, 1e-5) or f.kind == "plane" and abs(np.dot(f.n, d)) < 1e-6 for f in faces):
                return None                     # a washer or disc: a flat plate, not a turned part
        return p + lo * d, d

    def _place(self, origin, z, x, again=False):
        z = unit(z)
        x = unit(x - np.dot(x, z) * z)
        s, _ = to_frame(self.original, origin, z, x)
        lo = np.zeros(3) if again else bounds(s)[0]
        if self.turn_axis:
            lo[1:] = 0                          # a turned part keeps its axis at y = z = 0
        self.origin = np.asarray(origin) + lo[0] * x + lo[1] * np.cross(z, x) + lo[2] * z
        self.z, self.x = z, x
        s, self.trsf = to_frame(self.original, self.origin, z, x)
        self.solid = TopoDS.Solid(s)
        self._measure()
        off = self.lo.copy()
        if self.turn_axis:
            off[1:] = 0
        if not again and np.abs(off).max() > 1e-4:          # the first box was wrong: start from the true corner
            self._place(self.origin + off[0] * x + off[1] * np.cross(z, x) + off[2] * z, z, x, True)

    # ---------- measuring ----------
    def _measure(self):
        s = self.solid
        self.notes = []
        self.lo, self.hi = bounds(s)
        self.length, self.width, self.height = (float(v) for v in self.hi - self.lo)
        self.deflection = float(min(max(max(self.hi - self.lo) * 1e-4, .005), .05))
        BRepTools.Clean_s(s)
        BRepMesh_IncrementalMesh(s, self.deflection, False, .15, True)
        self.volume, self.centroid = volume(s), centroid(s)
        self.faces = [Face(i, f) for i, f in enumerate(explore(s, TopAbs_FACE))]
        self.lo, self.hi = checked_box(self.lo, self.hi, self.faces, self.deflection)
        self.length, self.width, self.height = (float(v) for v in self.hi - self.lo)
        self.area = sum(f.area for f in self.faces)
        self.inside, self.rays = Inside(s), Rays(s)
        self.hidden_voids = sum(1 for _ in explore(s, TopAbs_SHELL)) - 1
        self.features, self.thickness, self.sheet_sides, self.bends = [], None, None, []
        self._link()
        self._family()
        self._holes()
        self._slots()
        if self.family == "sheet":
            self._bends()
        self._openings()
        self._rest()
        self.unrecognised = [f.i for f in self.faces if f.kind == "free" and f.used is None and f.i not in self._upright_free]

    def _link(self):
        """Which faces meet at which edges, and whether they meet outwards, inwards or smoothly."""
        index = EdgeMap()
        TopExp.MapShapesAndAncestors_s(self.solid, TopAbs_EDGE, TopAbs_FACE, index)
        self.edges, self.edge_no = [], ShapeMap()
        for k in range(1, index.Extent() + 1):
            e = Edge(index.FindKey(k))
            self.edge_no.Add(e.edge)
            self.edges.append(e)
        for f in self.faces:
            for raw in explore(f.face, TopAbs_EDGE):
                e = self.edges[self.edge_no.FindIndex(raw) - 1]
                if f.i in e.faces:
                    continue
                n, t = normal_on_edge(TopoDS.Edge(raw), f.face) if e.length > 1e-9 else (None, None)
                if not e.faces:
                    e.tangent = t
                e.faces.append(f.i)
                e.normals.append(n)
                f.edges.append(e)
        for e in self.edges:
            if len(e.faces) < 2 or any(n is None for n in e.normals[:2]):
                e.meet = "seam"
                continue
            n1, n2 = e.normals[:2]
            e.angle = math.degrees(math.atan2(np.linalg.norm(np.cross(n1, n2)), float(np.dot(n1, n2))))
            e.meet = "smooth" if e.angle < .5 else "concave" if np.dot(np.cross(n1, e.tangent), n2) > 0 else "convex"
        for f in self.faces:
            if f.kind in ("cylinder", "cone"):
                real = [e.edge for e in f.edges if e.length > 1e-9]
                f.lo, f.hi = span(real, f.p, f.d) if real else (0.0, 0.0)

    def other(self, e, f):
        return next((self.faces[j] for j in e.faces if j != f.i), None)

    def next_to(self, f, meet=None):
        return [(e, self.other(e, f)) for e in f.edges if len(e.faces) > 1 and (meet is None or e.meet in meet)]

    # ---------- plate, bent sheet, turned or machined ----------
    def _family(self):
        planes = [f for f in self.faces if f.kind == "plane"]
        self.prismatic, self.walls, self._upright_free, self.odd_edges = False, [], set(), []
        if self.turn_axis:
            self.family = "turned"
            return
        ends = [[f for f in planes if np.dot(f.n, s * Z) > 1 - 1e-9 and abs(f.edges[0].mid[2] - z) < 1e-5]
                for s, z in ((1, self.hi[2]), (-1, self.lo[2]))]
        if all(ends):
            base = {f.i for side in ends for f in side}
            self.walls = [f for f in self.faces if f.i not in base]
            odd = [f for f in self.walls if not self._upright(f)]
            self.prismatic = not odd
            self._upright_free = {f.i for f in self.walls if f.kind == "free" and f not in odd}
            flat = sum(f.area for side in ends for f in side)
            filled = self.volume / (sum(f.area for f in ends[0]) * self.height)
            thin = self.height <= .5 * min(self.length, self.width) + 1e-9
            if self.prismatic:
                self.thickness = self.height
            # countersinks, blind holes and sloping cut edges are allowed on a plate; anything else is machining
            self.odd_edges = [f.i for f in odd if not self._hole_like(f)]
            if thin and (not odd or flat > .5 * self.area and .9 < filled < 1.1 and all(self._edge_like(self.faces[i]) for i in self.odd_edges)):
                self.family, self.thickness = "plate", self.height
                return
        self.family = "sheet" if self._sheet() else "machined"

    def _upright(self, f):
        if f.kind == "plane":
            ok = abs(f.n[2]) < 1e-6
        elif f.kind == "cylinder":
            ok = parallel(f.d, Z)
        else:
            t = triangles(f.face)
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            ln = np.linalg.norm(n, axis=1)
            keep = ln > 1e-9
            ok = f.kind == "free" and bool(keep.any()) and float(abs(n[keep, 2] / ln[keep]).max()) < 1e-3
        if not ok:
            return False
        z = np.concatenate([edge_points(e.edge)[:, 2] for e in f.edges])
        return abs(z.min() - self.lo[2]) < 1e-5 and abs(z.max() - self.hi[2]) < 1e-5

    def _edge_like(self, f):
        """A cut edge that slopes or curves, such as a tab shaped to sit on a tube. The floor of a pocket is not one."""
        return f.area < .25 * self.area and not (f.kind == "plane" and parallel(f.n, Z, 1e-4))

    def _hole_like(self, f):
        if f.kind in ("cylinder", "cone"):
            return f.concave and parallel(f.d, Z) and f.sweep > math.pi - 1e-3
        return f.kind == "plane" and parallel(f.n, Z) and all(e.kind == "circle" for e in f.edges)

    def _sheet(self):
        """Constant thickness with round bends. Sets the thickness and which faces are on each side."""
        cyl = [f for f in self.faces if f.kind == "cylinder" and f.sweep < FULL]
        pairs = [(a, b, b.r - a.r) for a in cyl if a.concave for b in cyl
                 if not b.concave and b.r > a.r + 1e-6 and same_line(a.p, a.d, b.p, b.d, 1e-3) and abs(a.sweep - b.sweep) < 1e-3
                 and abs((a.hi - a.lo) - (b.hi - b.lo)) < 1e-2]
        if not pairs:
            return False
        ts = {}
        for a, _, t in pairs:
            ts[round(t, 4)] = ts.get(round(t, 4), 0) + a.area
        t = max(ts, key=ts.get)
        pairs = [p for p in pairs if abs(p[2] - t) < 1e-3]
        big = {f.i for p in pairs for f in p[:2]}
        start = max((f for f in self.faces if f.kind == "plane" and any(g.i in big for _, g in self.next_to(f, ("smooth",)))),
                    key=lambda f: f.area, default=None)
        if start is None:
            return False

        def spread(f):
            seen, todo = {f.i}, [f]
            while todo:
                for _, h in self.next_to(todo.pop(), ("smooth",)):
                    if h.i not in seen and (h.kind == "plane" or h.i in big):
                        seen.add(h.i)
                        todo.append(h)
            return seen
        a = spread(start)
        back = [f for f in self.faces if f.kind == "plane" and f.i not in a and np.dot(f.n, start.n) < -1 + 1e-6
                and abs(abs(np.dot(f.p - start.p, start.n)) - t) < 1e-3]
        if not back:
            return False
        b = spread(max(back, key=lambda f: f.area))
        half = t * sum(self.faces[i].area for i in a | b) / 2
        if a & b or abs(half - self.volume) > .02 * self.volume:
            return False
        if abs(half - self.volume) > 1e-4 * self.volume:
            self.notes.append("Some cut edges or holes are not square to the sheet. Check them with the workshop.")
        self.thickness = float(np.mean([p[2] for p in pairs]))
        self.sheet_sides, self._bend_pairs = (a, b), pairs
        if abs(half - self.volume) <= 1e-4 * self.volume:       # every remaining face is a square-cut edge
            self._upright_free = {f.i for f in self.faces if f.kind == "free" and f.i not in a | b}
        return True

    # ---------- holes ----------
    def _merge_round(self, concave):
        """Cylinder faces on one axis with one radius, joined into whole surfaces."""
        out = []
        for f in (f for f in self.faces if f.kind == "cylinder" and f.concave is concave and f.used is None):
            for g in out:
                h = g["faces"][0]
                if abs(h.r - f.r) < 1e-5 and same_line(h.p, h.d, f.p, f.d) and any(
                        self._overlap(f, k) or any(o is k for _, o in self.next_to(f)) for k in g["faces"]):
                    g["faces"].append(f)
                    break
            else:
                out.append({"faces": [f]})
        for g in out:
            h = g["faces"][0]
            g.update(p=h.p, d=unit(h.d), r=h.r, turn=self._turn(g["faces"]))
            g["lo"], g["hi"] = span([e.edge for f in g["faces"] for e in f.edges if e.length > 1e-9], g["p"], g["d"])
        return out

    @staticmethod
    def _turn(faces):
        """Total angle covered, counting faces stacked along the axis once."""
        spans, d = [], faces[0].d
        for f in faces:
            lo, hi = (f.lo, f.hi) if np.dot(f.d, d) > 0 else (-f.hi, -f.lo)
            spans.append((lo + np.dot(f.p, d), hi + np.dot(f.p, d), f.sweep))
        tall = max(spans, key=lambda s: s[1] - s[0])
        m = (tall[0] + tall[1]) / 2
        return sum(s[2] for s in spans if s[0] - 1e-6 <= m <= s[1] + 1e-6)

    @staticmethod
    def _overlap(f, g):
        s = 1 if np.dot(f.d, g.d) > 0 else -1
        off = float(np.dot(g.p - f.p, f.d))
        lo, hi = sorted((off + s * g.lo, off + s * g.hi))
        return min(f.hi, hi) - max(f.lo, lo) > 1e-6

    def _holes(self):
        """Join bores, counterbores, countersinks and drill points that share an axis into whole holes."""
        bores = [g for g in self._merge_round(True) if g["turn"] > math.radians(200)]
        owner = {f.i: k for k, g in enumerate(bores) for f in g["faces"]}
        link = {("bore", k): set() for k in range(len(bores))}
        link |= {("cone", f.i): set() for f in self.faces if f.kind == "cone" and f.concave and f.sweep > FULL}

        def tag(f):
            return ("bore", owner[f.i]) if f.i in owner else ("cone", f.i) if ("cone", f.i) in link else None

        def line(t):
            g = bores[t[1]] if t[0] == "bore" else None
            return (g["p"], g["d"]) if g else (self.faces[t[1]].p, unit(self.faces[t[1]].d))

        def join(a, b):
            if a and b and a != b and same_line(*line(a), *line(b)):
                link[a].add(b)
                link[b].add(a)
                return True
        for e in self.edges:
            if len(e.faces) > 1:
                join(tag(self.faces[e.faces[0]]), tag(self.faces[e.faces[1]]))
        steps = {}
        for f in self.faces:                    # a ring between two diameters, such as the floor of a counterbore
            if f.kind == "plane" and f.edges and all(e.kind == "circle" and same_line(f.edges[0].c, f.n, e.c, e.axis) for e in f.edges):
                near = list({tag(g) for _, g in self.next_to(f) if tag(g)})
                for a in near:
                    for b in near:
                        if join(a, b):
                            steps.setdefault(a, set()).add(f.i)
        done = set()
        for t in link:
            if t in done:
                continue
            stack, todo = set(), [t]
            while todo:
                a = todo.pop()
                if a not in stack:
                    stack.add(a)
                    todo += link[a]
            done |= stack
            if any(a[0] == "bore" for a in stack):
                self._hole(stack, bores, {i for a in stack for i in steps.get(a, ())})

    def _hole(self, stack, bores, ring_faces):
        g0 = min((bores[k] for c, k in stack if c == "bore"), key=lambda g: g["r"])
        p, d = g0["p"], g0["d"]
        segs = []
        for c, k in stack:
            fs = bores[k]["faces"] if c == "bore" else [self.faces[k]]
            edges = [e.edge for f in fs for e in f.edges if e.length > 1e-9]
            lo, hi = span(edges, p, d)
            if c == "bore":
                segs.append(dict(kind="cyl", lo=lo, hi=hi, rlo=bores[k]["r"], rhi=bores[k]["r"], faces=fs))
                continue
            q = np.concatenate([edge_points(e) for e in edges])
            s, r = (q - p) @ d, np.array([off_axis(x, p, d) for x in q])
            if hi - lo < 1e-6:                  # a cone closed to a point has only one rim
                h = r.max() / math.tan(fs[0].semi)
                up = not self.inside(p + (lo + h / 2) * d)
                segs.append(dict(kind="tip", lo=lo if up else lo - h, hi=hi + h if up else hi, rlo=r.max() if up else 0.0,
                                 rhi=0.0 if up else r.max(), semi=fs[0].semi, faces=fs))
            else:
                rlo, rhi = float(r[s < lo + 1e-4].max()), float(r[s > hi - 1e-4].max())
                segs.append(dict(kind="tip" if min(rlo, rhi) < 1e-3 else "cone", lo=lo, hi=hi, rlo=rlo, rhi=rhi, semi=fs[0].semi, faces=fs))
        segs.sort(key=lambda s: s["lo"])
        lo, hi = segs[0]["lo"], segs[-1]["hi"]
        shut_lo, shut_hi = self.inside(p + (lo - .01) * d), self.inside(p + (hi + .01) * d)
        core = min((s for s in segs if s["kind"] == "cyl"), key=lambda s: s["rlo"])
        through = not (shut_lo or shut_hi)
        faces = [f.i for s in segs for f in s["faces"]] + list(ring_faces)
        v, info = {"diameter": 2 * core["rlo"]}, {"through": through, "type": "plain"}
        v["depth"] = hi - lo if through else core["hi"] - lo if shut_hi else hi - core["lo"]
        tip = next((s for s in segs if s["kind"] == "tip"), None)
        if not through:
            info["bottom"] = "drill point" if tip else "flat"
            if tip:
                v["tip_angle"] = 2 * math.degrees(tip["semi"])
            for s in segs:                      # a flat bottom belongs to the hole
                for f in s["faces"]:
                    for _, g in self.next_to(f, ("concave",)):
                        if g.kind == "plane" and parallel(g.n, d, 1e-5) and all(q.kind == "circle" and abs(q.r - s["rlo"]) < 1e-5 for q in g.edges):
                            faces.append(g.i)
        sink = [s for s in segs if s["kind"] == "cone"]
        wide = [s for s in segs if s["kind"] == "cyl" and s is not core]
        if wide:
            b = max(wide, key=lambda s: s["rlo"])
            info["type"] = "counterbore" if len(wide) == 1 and not sink else "stepped"
            v["cbore_diameter"], v["cbore_depth"] = 2 * b["rlo"], b["hi"] - b["lo"]
        if sink:
            c = max(sink, key=lambda s: max(s["rlo"], s["rhi"]))
            info["type"] = info["type"] if wide else "countersink"
            v["csk_diameter"], v["csk_angle"], v["csk_depth"] = 2 * max(c["rlo"], c["rhi"]), 2 * math.degrees(c["semi"]), c["hi"] - c["lo"]
        if shut_lo and shut_hi:
            info["type"] = "closed cavity"
        if min(self._turn(s["faces"]) for s in segs if s["kind"] == "cyl") < FULL:
            info["type"], info["open_side"] = "open-sided", True
        # shown from its open end: the wider one if it is open both ways, otherwise the one facing up
        top = d[np.argmax(abs(d))] > 0
        use_hi = not shut_hi and (shut_lo or segs[-1]["rhi"] > segs[0]["rlo"] + 1e-9 or abs(segs[-1]["rhi"] - segs[0]["rlo"]) < 1e-9 and top)
        at, out = (p + hi * d, d) if use_hi else (p + lo * d, -d)
        self._add("hole", v, info, faces, at, out)

    def _add(self, kind, v, info, faces, at, axis):
        f = Feature(kind, {k: float(x) for k, x in v.items()}, info, sorted(set(faces)), tuple(map(float, at)), tuple(map(float, axis)))
        f.v.update(x=f.at[0], y=f.at[1], z=f.at[2])
        for i in f.faces:
            self.faces[i].used = f
        self.features.append(f)
        return f

    def _slots(self):
        ends = [g for g in self._merge_round(True) if abs(g["turn"] - math.pi) < 2e-3]
        while ends:
            a = ends.pop()
            for b in ends:
                d = a["d"]
                w = b["p"] - a["p"]
                w = w - np.dot(w, d) * d
                gap = float(np.linalg.norm(w))
                if abs(a["r"] - b["r"]) > 1e-5 or not parallel(d, b["d"], 1e-5) or gap < 1e-4:
                    continue
                sides = [{g.i for f in e["faces"] for _, g in self.next_to(f, ("smooth",)) if g.kind == "plane"} for e in (a, b)]
                both = sides[0] & sides[1]
                if len(both) < 2:
                    continue
                fs = [f for e in (a, b) for f in e["faces"]] + [self.faces[i] for i in both]
                lo, hi = span([e.edge for f in fs for e in f.edges], a["p"], d)
                mid = a["p"] + w / 2
                shut_lo, shut_hi = self.inside(mid + (lo - .01) * d), self.inside(mid + (hi + .01) * d)
                up = not shut_hi and (shut_lo or d[np.argmax(abs(d))] > 0)
                faces = [f.i for f in fs]
                if shut_lo or shut_hi:
                    faces += [g.i for f in fs for _, g in self.next_to(f, ("concave",)) if g.kind == "plane" and parallel(g.n, d, 1e-5)]
                self._add("slot", {"width": 2 * a["r"], "length": gap + 2 * a["r"], "depth": hi - lo, "centres": gap},
                          {"through": not (shut_lo or shut_hi), "along": tuple(map(float, w / gap))}, faces, mid + (hi if up else lo) * d, d if up else -d)
                ends.remove(b)
                break

    # ---------- sheet metal ----------
    def _bends(self):
        for a, b, _ in self._bend_pairs:
            flanges = []
            for e, g in self.next_to(a, ("smooth",)):
                if g.kind == "plane":
                    s = np.concatenate([(edge_points(q.edge) - e.mid) @ unit(np.cross(a.d, g.n)) for q in g.edges])
                    flanges.append(float(max(s.max(), -s.min())))
            v = {"radius": a.r, "angle": math.degrees(a.sweep), "length": a.hi - a.lo}
            if flanges:
                v["flange"] = min(flanges)
                if a.sweep < math.radians(179):
                    v["flange_outside"] = min(flanges) + b.r * math.tan(a.sweep / 2)
            f = self._add("bend", v, {"outside_radius": b.r}, [a.i, b.i], a.p + (a.lo + a.hi) / 2 * a.d, a.d)
            self.bends.append((f, a, b))

    # ---------- pockets and cut-outs ----------
    def _openings(self):
        for f in (f for f in self.faces if f.kind == "plane"):
            outer = BRepTools.OuterWire_s(f.face)
            for w in explore(f.face, TopAbs_WIRE):
                if w.IsSame(outer) or self.sheet_sides and f.i not in self.sheet_sides[0]:
                    continue
                es = [self.edges[self.edge_no.FindIndex(e) - 1] for e in explore(w, TopAbs_EDGE)]
                walls = [self.other(e, f) for e in es]
                if any(e.meet != "convex" for e in es) or any(g is None or g.used is not None for g in walls):
                    continue
                group, todo, floors, far = set(), list(walls), set(), False
                while todo:
                    g = todo.pop()
                    if g.i in group:
                        continue
                    group.add(g.i)
                    for e, h in self.next_to(g):
                        if h.i in group or h is f or h.used is not None:
                            continue
                        along = float(np.dot(h.n, f.n)) if h.kind == "plane" else 0.0
                        if along > 1 - 1e-6:
                            floors.add(h.i)
                        elif along < -1 + 1e-6:
                            far = far or e.meet == "convex"
                        elif e.meet in ("smooth", "concave"):
                            todo.append(h)
                through = far and not floors
                if through and any(q.kind == "cutout" and set(q.info["walls"]) & group for q in self.features):
                    continue                    # the same cut-out, seen from the far side
                deep = max(float(np.dot(f.p - q, f.n)) for i in group for e in self.faces[i].edges for q in (e.a, e.b))
                pts = np.concatenate([edge_points(e.edge) for e in es])
                x = X if abs(f.n[0]) < .9 else Y
                x = unit(x - np.dot(x, f.n) * f.n)
                y = np.cross(f.n, x)
                u, t = pts @ x, pts @ y
                size = sorted((float(np.ptp(u)), float(np.ptp(t))), reverse=True)
                centre = (u.min() + u.max()) / 2 * x + (t.min() + t.max()) / 2 * y + np.dot(f.p, f.n) * f.n
                radii = [self.faces[i].r for i in group if self.faces[i].kind == "cylinder" and self.faces[i].concave and parallel(self.faces[i].d, f.n, 1e-5)]
                sharp = any(e.meet == "concave" and e.kind == "line" and all(j in group for j in e.faces) for i in group for e in self.faces[i].edges)
                v = {"length": size[0], "width": size[1], "depth": deep, "size_x": float(np.ptp(u)), "size_y": float(np.ptp(t)),
                     "corner_radius": 0.0 if sharp else min(radii, default=0.0)}
                q = self._add("cutout" if through else "pocket", v, {"through": through, "walls": sorted(group)}, sorted(floors), centre, f.n)
                q.info["shown"] = sorted(group | floors)

    # ---------- everything else ----------
    def _rest(self):
        for g in self._merge_round(True):
            f = max(g["faces"], key=lambda f: f.area)
            # could a cutter come in from either side, rather than along the corner itself?
            t = triangles(f.face)
            c, n = t.mean(axis=1), np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            n /= np.linalg.norm(n, axis=1)[:, None]
            k = int(np.argmin(np.linalg.norm(n - unit(n.mean(axis=0)), axis=1)))
            ways = [m for e in f.edges if e.kind == "line" and len(e.faces) > 1 and (m := e.normals[e.faces.index(f.i)]) is not None][:2]
            closed = len(ways) == 2 and all(self.rays.blocked(c[k] + 1e-3 * n[k], w) for w in ways)
            v = {"radius": g["r"], "depth" if closed else "length": g["hi"] - g["lo"], "angle": math.degrees(g["turn"])}
            self._add("corner" if closed else "fillet", v, {}, [x.i for x in g["faces"]], g["p"] + (g["lo"] + g["hi"]) / 2 * g["d"], g["d"])
        for g in self._merge_round(False):
            at, ids, size = g["p"] + (g["lo"] + g["hi"]) / 2 * g["d"], [x.i for x in g["faces"]], g["hi"] - g["lo"]
            if self.turn_axis and same_line(g["p"], g["d"], np.zeros(3), X) and g["turn"] > math.pi:
                self._add("diameter", {"diameter": 2 * g["r"], "length": size, "start": at[0] - size / 2}, {}, ids, at, X)
            elif g["turn"] > FULL:
                self._add("boss", {"diameter": 2 * g["r"], "height": size}, {}, ids, at, g["d"])
            else:
                self._add("round", {"radius": g["r"], "length": size, "angle": math.degrees(g["turn"])}, {}, ids, at, g["d"])
        for f in self.faces:
            if f.used is not None:
                continue
            if f.kind == "cone":
                r = sorted(round(off_axis(q, f.p, f.d), 7) for e in f.edges for q in (e.a, e.b))
                self._add("taper", {"angle": 2 * math.degrees(f.semi), "small_diameter": 2 * r[0] if r[0] < r[-1] else 0.0, "large_diameter": 2 * r[-1],
                                    "length": f.hi - f.lo}, {"inside": bool(f.concave)}, [f.i], f.p + (f.lo + f.hi) / 2 * f.d, f.d)
            elif f.kind == "torus":
                self._add("fillet" if f.concave else "round", {"radius": f.r}, {"ring": True}, [f.i], f.p, f.d)
            elif f.kind == "sphere":
                self._add("sphere", {"diameter": 2 * f.r}, {"inside": bool(f.concave)}, [f.i], f.p, f.d)
            elif f.kind == "plane" and self.family == "machined" and max(abs(f.n)) < 1 - 1e-9:
                self._add("angled_face", {"angle": math.degrees(math.acos(min(1.0, float(abs(f.n[2])))))}, {}, [f.i], f.spot(), f.n)
        if self.family != "sheet":
            for e in self.edges:
                if e.meet == "concave" and e.kind == "line" and not any(self.faces[i].used is not None and self.faces[i].used.kind == "hole" for i in e.faces):
                    n1, n2 = e.normals[:2]
                    start = e.mid + 1e-3 * (n1 + n2)
                    if self.rays.blocked(start, n1) and self.rays.blocked(start, n2):
                        self._add("sharp_corner", {"depth": e.length, "angle": 180 - e.angle}, {"walls": list(e.faces), "ways": [tuple(map(float, n)) for n in (n1, n2)], "line": (
                            tuple(map(float, e.a)), tuple(map(float, e.b)))}, [], e.mid, unit(e.b - e.a))

    # ---------- spacing between features ----------
    def _spacing(self):
        openings = [f for f in self.features if f.kind in ("hole", "slot", "cutout", "pocket")]
        bend_faces = {i for f in self.features if f.kind == "bend" for i in f.faces}
        mouth = {}                              # for each opening: flat face -> the edges where it breaks through
        for f in openings:
            own = set(f.faces) | set(f.info.get("walls", ()))
            for e in self.edges:
                if len(e.faces) > 1 and e.meet == "convex":
                    for a, b in (e.faces[:2], e.faces[1::-1]):
                        if a in own and b not in own and self.faces[b].kind == "plane":
                            mouth.setdefault(f, {}).setdefault(b, []).append(e)
        for f in openings:
            rims = mouth.get(f, {})
            if not rims:
                continue                        # opens onto a curved face: not measured, and reported so
            edge, hole, bend, centre = ([(math.inf, None, None)] for _ in range(4))      # (distance, from, to)
            for i, rim in rims.items():
                face, mine = self.faces[i], {id(e) for e in rim}
                theirs = {id(e) for g in openings if g is not f for e in mouth.get(g, {}).get(i, ())}
                at, axis = np.array(f.at), np.array(f.axis)
                middle = vertex(at + np.dot(face.edges[0].mid - at, axis) * axis)
                for e in face.edges:
                    if id(e) in mine or e.meet == "seam":
                        continue
                    near, other = min((distance(r.edge, e.edge) for r in rim), key=lambda d: d[0]), self.other(e, face)
                    if other is not None and other.i in bend_faces:
                        bend.append(near)
                    elif id(e) in theirs:
                        hole.append(near)
                    else:
                        edge.append(near)
                        if f.kind == "hole" and parallel(face.n, axis, 1e-5):
                            centre.append(distance(middle, e.edge))
            f.info["between"] = between = {}        # the two points each distance was measured between
            for k, found in (("edge_distance", edge), ("hole_distance", hole), ("bend_distance", bend), ("edge_to_centre", centre)):
                if k == "edge_to_centre" and f.kind != "hole":
                    continue
                w, a, b = min(found, key=lambda d: d[0])
                f.v[k] = w
                if a is not None:
                    between[k] = (tuple(map(float, a)), tuple(map(float, b)))
        holes = [f for f in self.features if f.kind == "hole"]
        for f in holes:
            near = [off_axis(np.array(g.at), np.array(f.at), np.array(f.axis)) for g in holes
                    if g is not f and parallel(np.array(f.axis), np.array(g.axis), 1e-5)]
            f.v["pitch"] = min((w for w in near if w > 1e-6), default=math.inf)

    # ---------- thinnest wall ----------
    def _walls(self):
        """Thinnest material between two faces that do not touch each other.

        Lines shot inwards from every face find which faces are opposite. The exact distance
        between each such pair is then taken, and kept only if it runs through material."""
        touching, number = {}, ShapeMap()
        for e in self.edges:
            for a in e.faces:
                touching.setdefault(a, set()).update(e.faces)
        for f in self.faces:
            number.Add(f.face)
        seen, best = {}, (math.inf, None, None, ())
        for f in self.faces:
            t = triangles(f.face)
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            ln = np.linalg.norm(n, axis=1)
            t, n, ln = t[ln > 1e-10], n[ln > 1e-10], ln[ln > 1e-10]
            if not len(t):
                continue
            n = n / ln[:, None]
            c = np.concatenate((t.mean(axis=1), .8 * t[:, 0] + .1 * t[:, 1] + .1 * t[:, 2]))
            n = np.concatenate((n, n))
            for k in np.linspace(0, len(c) - 1, min(len(c), 48)).astype(int):
                # the mesh sits a hair off a curved face, so start on the face itself, square to it
                at, out = f.snap(c[k], n[k])
                hit = next(((w, g) for w, g in self.rays.hits(at - 1e-4 * out, -out) if w > 1e-5), None)
                j = number.FindIndex(hit[1]) - 1 if hit else -1
                if j < 0 or j == f.i or j in touching.get(f.i, ()):
                    continue
                facing = self.faces[j].normal_at(at - (hit[0] + 1e-4) * out)
                if facing is None or np.dot(facing, -out) < .8:
                    continue                    # the two faces run together to an edge: not a wall
                w, key = hit[0] + 1e-4, (min(f.i, j), max(f.i, j))
                if key not in seen or w < seen[key][0]:
                    seen[key] = (w, at, at - w * out)
        for (i, j), (w, a, b) in sorted(seen.items(), key=lambda s: s[1][0])[:400]:
            f, g = self.faces[i], self.faces[j]
            if f.kind == g.kind == "cylinder" and same_line(f.p, f.d, g.p, g.d, 1e-5):
                w = abs(f.r - g.r)              # one wall round one axis: the same thickness everywhere
                if w < best[0]:
                    best = (w, tuple(map(float, a)), tuple(map(float, b)), (i, j))
                continue
            d = distance(f.face, g.face)
            if d and 1e-6 < d[0] <= w + 1e-6:
                way, n1, n2 = (d[2] - d[1]) / d[0], self.faces[i].normal_at(d[1]), self.faces[j].normal_at(d[2])
                if n1 is not None and n2 is not None and np.dot(way, -n1) > .8 and np.dot(way, n2) > .8:
                    w, a, b = d
            if w < best[0]:
                best = (float(w), tuple(map(float, a)), tuple(map(float, b)), (i, j))
        self.min_wall = best[0] if math.isfinite(best[0]) else None
        self.min_wall_at, self.min_wall_faces = best[1:3] if self.min_wall else None, list(best[3])

    # ---------- names ----------
    def _openings_face_down(self):
        score = 0
        for f in self.features if not self.turn_axis else ():
            special = f.kind == "pocket" or f.kind in ("hole", "slot") and (not f.info["through"] or f.info.get("type", "plain") != "plain")
            if special and abs(f.axis[2]) > .999:
                score += 1 if f.axis[2] > 0 else -1
        return score < 0

    def _number(self):
        order = list(NAMES)
        self.features.sort(key=lambda f: (order.index(f.kind), round(f.at[2], 2) if abs(f.axis[2]) < .999 else 0, round(f.at[0], 2), round(f.at[1], 2)))
        count = {}
        for f in self.features:
            count[f.kind] = count.get(f.kind, 0) + 1
            f.id = f"{LETTER[f.kind]}{count[f.kind]}"

    def keep_ids(self, old):
        """After the CAD file changes, a feature that is still there keeps its number."""
        gone, new, taken = [], [], {f.id for f in old.features}
        for f in self.features:
            f.id = ""
        for g in old.features:
            near = [(math.dist(f.at, g.at) + sum(abs(f.v[k] - g.v[k]) for k in ("diameter", "radius", "length") if k in f.v and k in g.v), k, f)
                    for k, f in enumerate(self.features) if f.kind == g.kind and not f.id and parallel(np.array(f.axis), np.array(g.axis), 1e-3)]
            hit = min(near, key=lambda n: n[:2], default=None)
            if hit and hit[0] < .25 * max(self.length, self.width, self.height):
                hit[2].id = g.id
            else:
                gone.append(g)
        for f in self.features:
            if not f.id:
                k = 1
                while f"{LETTER[f.kind]}{k}" in taken:
                    k += 1
                f.id = f"{LETTER[f.kind]}{k}"
                taken.add(f.id)
                new.append(f)
        kinds = list(dict.fromkeys(f.kind for f in self.features))
        self.features.sort(key=lambda f: (kinds.index(f.kind), int(f.id[len(LETTER[f.kind]):])))     # lists and tables stay in number order
        return gone, new

    def feature(self, fid):
        return next((f for f in self.features if f.id == fid), None)

    def of(self, kind):
        return [f for f in self.features if f.kind == kind]

    # ---------- the second opinion ----------
    def _crosscheck(self):
        c = self.crosschecks = []
        for k, name in enumerate(("Length", "Width", "Height")):
            size, slack = extent_by_planes(self.faces, k)
            c.append(CrossCheck(name, float((self.hi - self.lo)[k]), size, slack,
                                "Box around the geometry, and distance to planes placed outside the part" if slack < .01 else "Box around the geometry, and the triangle mesh"))
        t = np.concatenate([triangles(f.face) for f in self.faces])
        mesh = float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)
        c.append(CrossCheck("Volume", self.volume, mesh, max(self.area * self.deflection, 1e-6), "Exact surfaces, and the triangle mesh"))
        if self.thickness:
            side = [f for f in self.faces if f.kind == "plane" and (f.i in self.sheet_sides[0] if self.sheet_sides else np.dot(f.n, Z) > .999)]
            f = max(side, key=lambda f: f.area)
            hit = [w for w, _ in self.rays.hits(f.spot() + f.n, -f.n)]
            if len(hit) >= 2:
                c.append(CrossCheck("Thickness", self.thickness, hit[1] - hit[0], 1e-4, "Offset between surfaces, and a line through the part"))
        for f in self.of("hole"):
            r = f.v["diameter"] / 2
            pts = [edge_points(e.edge) for i in f.faces if self.faces[i].kind == "cylinder" and abs(self.faces[i].r - r) < 1e-6
                   for e in self.faces[i].edges if e.kind == "circle" and parallel(e.axis, np.array(f.axis), 1e-5)]
            if pts:
                c.append(CrossCheck(f"Diameter of {f.id}", 2 * r, 2 * circle_fit(np.concatenate(pts), f.axis), 1e-3, "Surface radius, and a circle fitted to its edge"))
