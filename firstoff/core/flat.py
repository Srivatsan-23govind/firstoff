"""Lays a bent sheet part flat.

Flat faces keep their exact lines and arcs. Each bend becomes a strip whose width is
angle x (inside radius + K x thickness). The result is refused unless its area adds up.

Both faces of the sheet are unfolded. They agree when every cut edge is square to the sheet. Where
they do not, such as a tab end cut at an angle, the blank covers both: outside edges take the larger
outline and openings the smaller, so there is always metal to trim and never metal missing.
"""
import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import Polygon

from .dims import number
from .geo import distance, edge_points, parallel, unit
from .profile import CannotCut, Seg, chain, loop_area, make_seg, polygon, second_step, total_area

X, Y, Z = np.eye(3)


class CannotUnfold(Exception):
    pass


@dataclass
class Flat:
    loops: list
    bends: list                 # dict(id, a, b, angle, radius, way)
    places: dict                # feature number -> (x, y) of its centre
    k: float
    length: float = 0.0
    width: float = 0.0
    area: float = 0.0
    second: list = field(default_factory=list)
    of: list = field(default_factory=list)
    extra: float = 0.0          # how far the blank stands proud of the shorter face, to be trimmed after bending


AGREE = 2e-3                    # mm: outlines of the two faces closer than this are the same


def unfold(part, k, threads=None):
    if part.family != "sheet":
        raise CannotUnfold("This part has no rounded bends to unfold.")
    if not 0 < k <= .5:
        raise CannotUnfold("The K-factor has to be between 0 and 0.5.")
    side = part.sheet_sides[0]
    root = max((part.faces[i] for i in side if part.faces[i].kind == "plane"), key=lambda f: f.area)
    u = X - np.dot(X, root.n) * root.n if abs(root.n[0]) < .9 else Y - np.dot(Y, root.n) * root.n
    u = unit(u)
    v, o = np.cross(root.n, u), root.edges[0].mid
    loops, strips, maps = _lay(part, k, side, root, o, u, v)
    back = [f for f in (part.faces[i] for i in part.sheet_sides[1]) if f.kind == "plane" and np.dot(f.n, root.n) < -1 + 1e-6]
    under = min(back, key=lambda f: (round(distance(f.face, root.face)[0], 4), -f.area), default=None)
    if under is None:
        raise CannotUnfold("The two faces of the sheet could not be matched up, so the part was not unfolded.")
    loops, second, extra = _cover(part, loops, _lay(part, k, part.sheet_sides[1], under, o, u, v)[0], maps, threads or {})
    return _finish(part, k, loops, strips, maps, second, extra)


def _lay(part, k, side, root, o, u, v):
    """One face of the sheet, unfolded about its root face. (closed outlines, bend strips, where each flat face went)"""
    t = part.thickness
    cyl = {}                                                # face on this side -> (bend feature, angle, strip width)
    for f, a, b in part.bends:
        face = a if a.i in side else b
        cyl[face.i] = (f, math.radians(f.v["angle"]), math.radians(f.v["angle"]) * (f.v["radius"] + k * t))
    flats = [part.faces[i] for i in side if part.faces[i].kind == "plane"]
    maps = {root.i: lambda p: np.array((np.dot(p - o, u), np.dot(p - o, v)))}
    strips, todo = {}, [root]
    while todo:
        f = todo.pop()
        here = maps[f.i]
        for e, g in part.next_to(f, ("smooth",)):
            if g.i not in cyl or g.i in strips:
                continue
            feature, angle, wide = cyl[g.i]
            d = unit(g.d)
            away = unit(np.cross(d, f.n))
            mid = np.mean([p for q in f.edges for p in edge_points(q.edge)], axis=0)
            if np.dot(away, e.mid - mid) < 0:
                away = -away
            base, d2, w2 = here(e.mid), here(e.mid + d) - here(e.mid), here(e.mid + away) - here(e.mid)
            start, along = e.mid, float(np.dot(e.mid, d))
            spoke = unit((start - g.p) - np.dot(start - g.p, d) * d)
            side_way = unit(np.cross(d, spoke))
            side_way = side_way if np.dot(side_way, away) > 0 else -side_way

            def strip(p, g=g, d=d, base=base, d2=d2, w2=w2, along=along, spoke=spoke, side_way=side_way, angle=angle, wide=wide):
                r = p - g.p
                a = math.atan2(np.dot(r, side_way), np.dot(r, spoke))
                return base + (np.dot(p, d) - along) * d2 + a / angle * wide * w2
            strips[g.i] = strip
            s = [np.dot(p, d) - along for q in g.edges for p in edge_points(q.edge)]
            line = [base + x * d2 + wide / 2 * w2 for x in (min(s), max(s))]
            if side is part.sheet_sides[0]:
                feature.info["way"] = "up" if g.concave else "down"
            strips[g.i].line = dict(id=feature.id, a=line[0], b=line[1], angle=feature.v["angle"], radius=feature.v["radius"], way=feature.info["way"])
            for e2, h in part.next_to(g, ("smooth",)):
                if h is f or h.kind != "plane" or h.i not in side:
                    continue
                if h.i in maps:
                    raise CannotUnfold("The flanges join up into a closed shape, so it cannot be one flat sheet.")
                far = unit(np.cross(d, h.n))
                mid2 = np.mean([p for q in h.edges for p in edge_points(q.edge)], axis=0)
                far = far if np.dot(far, mid2 - e2.mid) > 0 else -far
                maps[h.i] = lambda p, base=base, d=d, d2=d2, w2=w2, along=along, wide=wide, far=far, m=e2.mid: (
                    base + (np.dot(p, d) - along) * d2 + (wide + np.dot(p - m, far)) * w2)
                todo.append(h)
    missing = len(flats) - len(maps) + len(cyl) - len(strips)
    if missing:
        raise CannotUnfold("Some flanges do not connect to the rest through a bend, so the part was not unfolded.")

    segs, want = [], 0.0
    for i in [*maps, *strips]:
        f = part.faces[i]
        place = maps.get(i) or strips[i]
        flat = lambda p, m=place: tuple(float(x) for x in m(p))
        want += f.area if i in maps else f.area / (f.sweep * f.r) * cyl[i][2]
        for e in f.edges:
            if all(j in side for j in e.faces) and len(e.faces) > 1:
                continue                                    # a fold, not an edge of the sheet
            if i in maps:
                segs.append(make_seg(e, flat))
            elif e.kind == "line" or e.kind == "circle" and parallel(e.axis, f.d, 1e-6):
                segs.append(Seg("line", [flat(e.a), flat(e.b)]))
            else:
                segs.append(Seg("poly", [flat(p) for p in edge_points(e.edge, 96)]))
    try:
        loops = chain(segs)
    except CannotCut:
        raise CannotUnfold("The unfolded outline does not close, so it was not used. The edges next to a bend may need a relief cut.") from None
    if abs(total_area(loops) - want) > 2e-4 * want:
        raise CannotUnfold("The unfolded shape overlaps itself or does not add up, so it was not used.")
    if not polygon(loops).is_valid:
        raise CannotUnfold("The unfolded shape overlaps itself. Shorten a flange or split the part.")

    return loops, strips, maps


def _cover(part, one, two, maps, threads):
    """The outlines to cut, from those of the two faces, with what is left to do afterwards."""
    outside, extra = _both(one[0], two[0], True)
    middle = lambda l: np.array([p for s in l for p in s.sample()]).mean(axis=0)
    reach = lambda l: float(np.ptp(np.array([p for s in l for p in s.sample()]), axis=0).max())
    loops, left, second = [outside], list(two[1:]), []
    slant = 0.0
    for a in one[1:]:
        b = min(left, key=lambda l: math.dist(middle(l), middle(a)), default=None)
        if b is None or math.dist(middle(a), middle(b)) > min(reach(a), reach(b)) / 2 + part.thickness:
            continue                                        # on one face only, so it does not go through
        left = [l for l in left if l is not b]
        hole, more = _both(a, b, False)
        if hole is None:
            raise CannotUnfold("A hole goes through the sheet at such an angle that nothing can be cut straight through. Drill it after bending, and leave it out of the CAD for the flat shape.")
        loops.append(hole)
        if hole[0].kind != "circle":
            slant = max(slant, more)
        elif more and not any("csk_diameter" in f.v and abs(f.v["diameter"] / 2 - hole[0].r) < AGREE for f in part.of("hole")):
            wide = max(a[0].r, b[0].r)                      # a countersink as deep as the sheet has no straight part, so it is not listed as a hole
            second.append(f"Countersink one Ø{number(2 * hole[0].r)} hole to Ø{number(2 * wide)} × {number(2 * math.degrees(math.atan((wide - hole[0].r) / part.thickness)), 1)}°")
    for f in part.features:
        if f.kind == "hole" and (todo := second_step(f, threads.get(f.id))):
            second.append(todo.split(", from the")[0])
        elif f.kind == "pocket" or f.kind == "slot" and not f.info["through"]:
            second.append(f"{f.id}: mill {f.kind} {number(f.v['length'])} × {number(f.v['width'])} × {number(f.v['depth'])} deep")
    if extra:
        second.append(f"A cut edge is not square to the sheet, so its two faces unfold to different sizes. The blank covers both faces and is up to {number(extra, 2)} mm proud. Dress that edge to the STEP file after bending.")
    if slant:
        second.append(f"An opening is not square to the sheet. It is cut up to {number(slant, 2)} mm small. Open it to the STEP file after bending.")
    return loops, second, extra


def _both(a, b, outside):
    """One closed outline covering both (outside edges) or inside both (openings), and how far the two differ."""
    if all(len(l) == 1 and l[0].kind == "circle" for l in (a, b)) and math.dist(a[0].c, b[0].c) < AGREE:
        return min(a, b, key=lambda l: l[0].r), abs(a[0].r - b[0].r) if abs(a[0].r - b[0].r) > AGREE else 0.0
    ring = lambda l: Polygon([p for s in l for p in (s.pts[:-1] if s.kind in ("line", "poly") else s.sample(.5)[:-1])])
    p, q = ring(a), ring(b)
    apart = max(p.difference(q.buffer(AGREE, join_style=2)).area, q.difference(p.buffer(AGREE, join_style=2)).area)
    if apart < 1e-6 and p.boundary.hausdorff_distance(q.boundary) < 10 * AGREE:
        return a, 0.0
    off = float(p.boundary.hausdorff_distance(q.boundary))
    if (p if outside else q).buffer(AGREE, join_style=2).contains(q if outside else p):
        return a, off
    if (q if outside else p).buffer(AGREE, join_style=2).contains(p if outside else q):
        return (b if (loop_area(a) > 0) == (loop_area(b) > 0) else [s.turned() for s in b[::-1]]), off
    m = p.union(q) if outside else p.intersection(q)
    if m.geom_type != "Polygon" or m.is_empty or len(m.interiors):
        if outside:
            raise CannotUnfold("The two faces of the sheet unfold to shapes that do not overlap properly. Make the cut edges square to the sheet in CAD.")
        return None, off
    return _pieces(list(m.exterior.coords)[:-1], [s for s in a + b if s.kind in ("arc", "circle")], (loop_area(a) > 0)), off


def _pieces(pts, arcs, ccw):
    """Lines and arcs again from a joined outline. A step between two points on one of the original arcs is that arc."""
    if (Polygon(pts).exterior.is_ccw) != ccw:
        pts = pts[::-1]
    runs = []
    for p, q in zip(pts, pts[1:] + pts[:1]):
        on = next((s for s in arcs if math.dist(p, q) < 2 * s.r * math.sin(math.radians(.3)) and all(abs(math.dist(x, s.c) - s.r) < 1e-4 * max(1, s.r) for x in (p, q))), None)
        if runs and on is not None and runs[-1][0] is on:
            runs[-1][1].append(q)
        else:
            runs.append([on, [p, q]])
    if len(runs) > 1 and runs[0][0] is not None and runs[0][0] is runs[-1][0]:
        runs[0][1] = runs.pop()[1] + runs[0][1][1:]
    out = []
    for s, way in runs:
        if s is None:
            out.append(Seg("line", [tuple(way[0]), tuple(way[1])]))
            continue
        at = [math.degrees(math.atan2(p[1] - s.c[1], p[0] - s.c[0])) % 360 for p in (way[0], way[len(way) // 2], way[-1])]
        left = (at[1] - at[0]) % 360 < (at[2] - at[0]) % 360 if len(way) > 2 else (at[2] - at[0]) % 360 < 180
        out.append(Seg("arc", [tuple(way[0]), tuple(way[-1])], s.c, s.r, *((at[0], at[2]) if left else (at[2], at[0])), left))
    return [s for s in chain(out)[0]]


def _finish(part, k, loops, strips, maps, second, extra):
    # lay it with its long side along x and its corner at zero
    pts = np.array([p for s in loops[0] for p in s.sample()])
    lo, size = pts.min(axis=0), np.ptp(pts, axis=0)
    spin = size[1] > size[0] + 1e-9
    hi = pts.max(axis=0)
    move = (lambda p: (float(hi[1] - p[1]), float(p[0] - lo[0]))) if spin else (lambda p: (float(p[0] - lo[0]), float(p[1] - lo[1])))
    swing = 90.0 if spin else 0.0
    for l in loops:
        for s in l:
            s.pts = [move(p) for p in s.pts]
            if s.c is not None:
                s.c, s.a0, s.a1 = move(s.c), s.a0 + swing, s.a1 + swing
    bends = [{**strips[i].line, "a": move(strips[i].line["a"]), "b": move(strips[i].line["b"])} for i in strips]
    bends.sort(key=lambda b: (round(min(b["a"][0], b["b"][0]), 3), b["a"][1]))

    places, names = {}, {}
    for f in part.features:
        if f.kind not in ("hole", "slot", "cutout"):
            continue
        for i, m in maps.items():
            own = set(f.faces) | set(f.info.get("walls", ()))
            if any(j in own for e in part.faces[i].edges for j in e.faces):
                c = np.array(f.at)
                places[f.id] = move(m(c + np.dot(part.faces[i].edges[0].mid - c, part.faces[i].n) * part.faces[i].n))
                break
    for n, l in enumerate(loops[1:], 1):
        q = np.array([p for s in l for p in s.sample()])
        c = (q.min(axis=0) + q.max(axis=0)) / 2
        names[n] = min(places, key=lambda i: math.dist(places[i], c), default="")
    length, width = (size[1], size[0]) if spin else (size[0], size[1])
    return Flat(loops, bends, places, k, float(length), float(width), total_area(loops), second, [""] + [names[n] for n in range(1, len(loops))], extra)
