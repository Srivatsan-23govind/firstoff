"""How the part would be held and cut: set-ups, where the jaws go, which faces to measure from, and how far cutters reach.

A set-up count from geometry is the fewest possible. The workshop may well choose more, so it is always worded "at least".
"""
import itertools
import math
from dataclasses import dataclass, field

import numpy as np
import shapely

from .dims import number
from .geo import Rays, parallel, triangles, unit

AXES = [(0, 0, 1), (0, 0, -1), (0, 1, 0), (0, -1, 0), (1, 0, 0), (-1, 0, 0)]
WORDS = {(0, 0, 1): "from above", (0, 0, -1): "from below", (0, 1, 0): "from the back", (0, -1, 0): "from the front", (1, 0, 0): "from the right", (-1, 0, 0): "from the left"}
THIN = 3.0                          # mm: a wall thinner than this bends when a vice closes on it


@dataclass
class Grip:
    kind: str                       # "stock", "vice", "chuck" or "other"
    text: str
    faces: tuple = ()
    across: float = None            # how far apart the jaws are
    area: float = None
    height: float = None            # how high up from the rest they may reach
    wall: float = None              # thinnest metal behind a jaw
    options: list = field(default_factory=list)


@dataclass
class Setup:
    n: int
    way: tuple                      # the direction the spindle looks from
    title: str
    faces: list                     # faces finished in this set-up
    rest: list
    rest_area: float
    grip: Grip
    features: list
    notes: list = field(default_factory=list)


@dataclass
class Datum:
    letter: str
    kind: str                       # "face", "hole" or "axis"
    text: str
    why: str
    face: int = None
    feature: str = ""
    normal: tuple = (0, 0, 1)
    area: float = None
    at: tuple = (0, 0, 0)


@dataclass
class Cutter:
    feature: str
    diameter: float                 # the largest that fits
    reach: float
    ok: bool
    text: str

    @property
    def ratio(self):
        return self.reach / self.diameter


@dataclass
class Plan:
    setups: list
    stock: tuple
    datums: list
    cutters: list
    unreachable: list
    warnings: list


def par(project, name, default):
    if name not in project.parameters:
        return default
    v, _ = project.parameter(name)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


# ---------- what can be seen from where ----------
def ways(part):
    """The directions worth looking from: the six straight ones, and square to anything tilted."""
    out = [np.array(a, float) for a in AXES]
    tilted = [f.n for f in part.faces if f.kind == "plane" and f.area > 4] + [s * np.array(f.axis, float) for f in part.of("hole") for s in (1, -1) if not f.info["through"] or s > 0]
    for d in tilted:
        if not any(np.dot(d, o) > 1 - 1e-6 for o in out) and len(out) < 14:
            out.append(unit(d))
    return out


def seen(part, look, longest=50.0):
    """{face number: the directions from which a straight cutter reaches all of it}. A wall cut with the side of the
    cutter can be no taller than the cutter is long; a drilled or bored hole has no such limit here."""
    rays, out = Rays(part.solid), {}
    for f in part.faces:
        t = triangles(f.face)
        if not len(t):
            continue
        size = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
        pick = np.argsort(-size)[:8].tolist() + np.linspace(0, len(t) - 1, min(len(t), 8)).astype(int).tolist()
        pts = []
        for i in dict.fromkeys(pick):
            q = t[i].mean(axis=0)
            q, n = f.snap(q, None) if f.kind in ("plane", "cylinder", "sphere") else (q, f.normal_at(q))
            if n is not None:
                pts.append((q, n))
        can, corners_ = set(), t.reshape(-1, 3)
        for k, d in enumerate(look):
            side = all(abs(np.dot(n, d)) < 1e-6 for _, n in pts)
            if side and not (f.kind == "cylinder" and f.concave and f.sweep > 6.2) and np.ptp(corners_ @ d) > longest + 1e-6:
                continue
            if pts and all(np.dot(n, d) > -1e-6 and not rays.blocked(q + 1e-3 * n, d) for q, n in pts):
                can.add(k)
        out[f.i] = can
    return out


def fewest(part, look, can):
    """The smallest set of directions that reaches every face that can be reached."""
    need = {i: c for i, c in can.items() if c}
    if not need:
        return []
    area = {f.i: f.area for f in part.faces}
    weight = [sum(area[i] for i, c in need.items() if k in c) for k in range(len(look))]
    useful = [k for k in range(len(look)) if weight[k]]
    for n in range(1, 6):
        good = [c for c in itertools.combinations(useful, n) if all(v & set(c) for v in need.values())]
        if good:
            # straight directions before tilted ones, then one side and its opposite (a plain turn-over is the truest
            # second set-up), then the set that looks most squarely at the flat faces
            flips = lambda c: sum(np.dot(look[i], look[j]) < -1 + 1e-9 for i, j in itertools.combinations(c, 2))
            flat = [f for f in part.faces if f.kind == "plane" and f.i in need]
            square = lambda c: sum(f.area * max(float(np.dot(f.n, look[k])) for k in c) for f in flat)
            best = max(good, key=lambda c: (-sum(k >= 6 for k in c), min(flips(c), 1), round(square(c), 3), round(sum(weight[k] for k in c), 3), [-k for k in c]))
            return sorted(best, key=lambda k: (-round(weight[k], 3), k))
    left, out = dict(need), []
    while left:
        k = max(useful, key=lambda k: sum(area[i] for i, c in left.items() if k in c))
        out.append(k)
        left = {i: c for i, c in left.items() if k not in c}
    return out


# ---------- holding ----------
def patch(f, u, v):
    """A flat face as a polygon in the plane of u and v."""
    t = np.round(np.stack((triangles(f.face) @ u, triangles(f.face) @ v), axis=-1), 7)
    size = np.abs((t[:, 1, 0] - t[:, 0, 0]) * (t[:, 2, 1] - t[:, 0, 1]) - (t[:, 2, 0] - t[:, 0, 0]) * (t[:, 1, 1] - t[:, 0, 1]))
    return shapely.coverage_union_all(shapely.polygons(t[size > 1e-9])).buffer(0)      # the triangles share their edges exactly


def jaws(part, d, top):
    """Pairs of opposite flat sides standing upright in this set-up, best first."""
    out = []
    flats = [f for f in part.faces if f.kind == "plane" and abs(np.dot(f.n, d)) < 1e-6 and f.area > 20]
    rays, low = Rays(part.solid), min(float((triangles(f.face) @ d).min()) for f in part.faces if f.area > 0)
    flats = [f for f in flats if not rays.blocked(f.spot() + 1e-3 * f.n, f.n)]         # a jaw has to get at it from outside
    for a, b in itertools.combinations(flats, 2):
        if np.dot(a.n, b.n) > -1 + 1e-6:
            continue
        pa, pb = a.edges[0].mid, b.edges[0].mid
        gap = float(np.dot(pa - pb, a.n))
        if gap <= 0:
            continue                                                # they face each other across a gap: inside a slot
        u = np.cross(d, a.n)
        both = patch(a, u, d).intersection(patch(b, u, d))
        if both.area < 20:
            continue
        x0, y0, x1, y1 = both.bounds
        if y0 - low > 15 or x1 - x0 < 8:
            continue                                                # too high up or too narrow for a jaw
        q = both.representative_point()
        walls = []
        for f, p in ((a, pa), (b, pb)):
            for x, y in [(q.x, q.y)] + [((x0 * (1 - s) + x1 * s), (y0 + min(y1, top)) / 2) for s in (.25, .5, .75)]:
                o = x * u + y * d + float(np.dot(p, f.n)) * f.n
                hit = [w for w, _ in rays.hits(o - 1e-4 * f.n, -f.n) if w > 1e-3]
                if hit:
                    walls.append(hit[0] + 1e-4)
        out.append((both.area, gap, a, b, min(walls, default=gap), y0 - low, y1 - low))
    # a wide contact low down, with solid metal behind it
    return sorted(out, key=lambda j: -(j[0] * (1 if j[4] >= THIN else .3) * (1 if j[5] < 1e-3 else .5)))


def held(part, d, mine, first, stock_grip):
    lows = {f.i: float((triangles(f.face) @ d).min()) for f in part.faces if f.area > 0}
    low = min(lows.values())
    rest = [f for f in part.faces if f.kind == "plane" and np.dot(f.n, d) < -1 + 1e-6 and abs(lows[f.i] - low) < 1e-3]
    area = sum(f.area for f in rest)
    if first:
        return Grip("stock", f"Grip the bar on its lowest {number(stock_grip)} mm, below the finished part."), rest, area
    cut_low = min((lows[i] for i in mine), default=math.inf) - low
    found = jaws(part, d, low + max(cut_low, 1.0))
    if found:
        contact, gap, a, b, wall, y0, y1 = found[0]
        room = min(y1, cut_low - 2) if math.isfinite(cut_low) else y1      # the cutter must clear the jaws
        if room - y0 >= 2:
            return Grip("vice", f"Close the vice on two flat sides {number(gap)} mm apart, no higher than {number(math.floor(room * 10) / 10)} mm above the bottom.", (a.i, b.i), gap, contact, room, wall), rest, area
    through = [f.id for f in part.of("hole") if f.info["through"] and parallel(f.axis, d, 1e-6)]
    options = ["Soft jaws cut to the shape of the part."]
    if len(through) >= 2:
        options.append(f"Screws through {through[0]} and {through[1]} into a plate.")
    options.append("Two small tabs left joining it to the bar, cut off at the end.")
    if area > 2500:
        options.append("A vacuum plate under the flat face.")
    return Grip("other", "It has no two opposite flat sides that a plain vice can close on here.", options=options), rest, area


# ---------- measuring from ----------
def datums(part):
    """Three faces, or a face and holes, to measure everything else from. The order is the order the part is stopped in."""
    if part.family == "turned":
        big = max(part.of("diameter"), key=lambda f: f.v["length"] * f.v["diameter"], default=None)
        ends = [f for f in part.faces if f.kind == "plane" and parallel(f.n, (0, 0, 1))]
        out = [Datum("A", "axis", f"The axis of {big.id}, Ø{number(big.v['diameter'])}" if big else "The turning axis", "The part spins about it, so every diameter is true to it.", feature=big.id if big else "", at=big.at if big else (0, 0, 0))]
        if ends:
            e = max(ends, key=lambda f: f.area)
            out.append(Datum("B", "face", "The larger flat end", "Lengths are measured from it.", e.i, normal=tuple(e.n), area=e.area, at=tuple(e.spot())))
        return out
    flats = [f for f in part.faces if f.kind == "plane"]
    if not flats:
        return []
    def extent(f):
        t = triangles(f.face).reshape(-1, 3)
        s = np.sort(np.ptp(t, axis=0))
        return float(s[-1]), float(s[-2])
    axes = [np.array(f.axis) for f in part.features if f.kind in ("hole", "slot", "pocket", "cutout")]
    score = lambda f: f.area * (1 + .5 * (sum(parallel(a, f.n, 1e-6) for a in axes) / max(len(axes), 1)))
    a = max(flats, key=lambda f: (round(score(f), 3), -f.n[2]))
    out = [Datum("A", "face", "The largest flat face", "It is what the part stands on, and the holes are square to it." if axes else "It is what the part stands on.", a.i, normal=tuple(a.n), area=a.area, at=tuple(a.spot()))]
    side = [f for f in flats if abs(np.dot(f.n, a.n)) < 1e-6 and extent(f)[0] >= 10 and outside(part, f)]
    if side:
        b = max(side, key=lambda f: (round(extent(f)[0], 2), round(f.area, 2), -f.n[1], -f.n[0]))
        out.append(Datum("B", "face", "The longest straight side", "Long, so it stops the part from turning.", b.i, normal=tuple(b.n), area=b.area, at=tuple(b.spot())))
        rest = [f for f in side if abs(np.dot(f.n, b.n)) < 1e-6]
        if rest:
            c = max(rest, key=lambda f: (round(extent(f)[0], 2), round(f.area, 2), -f.n[0]))
            out.append(Datum("C", "face", "A side square to B", "It fixes the last direction.", c.i, normal=tuple(c.n), area=c.area, at=tuple(c.spot())))
            return out
    used = len(out)
    bores = sorted((f for f in part.of("hole") if f.info["through"] and parallel(f.axis, a.n, 1e-6)), key=lambda f: (-round(f.v["diameter"], 4), math.hypot(f.at[0] - part.length / 2, f.at[1] - part.width / 2)))
    for k, h in enumerate(bores[:3 - used]):
        out.append(Datum("ABC"[used + k], "hole", f"Hole {h.id}, Ø{number(h.v['diameter'])}", "The edge is not straight, so the largest hole centres the part." if used + k == 1 else "It stops the part from turning.", h.faces[0], h.id, tuple(h.axis), at=tuple(h.at)))
    return out


def outside(part, f):
    """Is this side on the outside of the part, where a stop can touch it?"""
    t = triangles(f.face).reshape(-1, 3) @ f.n
    ax = int(np.argmax(abs(f.n)))
    if abs(f.n[ax]) < 1 - 1e-6:
        return True
    edge = part.hi[ax] if f.n[ax] > 0 else -part.lo[ax]
    return abs(float(t.max()) - edge) < 1e-3


# ---------- cutters ----------
def cutters(project):
    part, out = project.part, []
    most, own = par(project, "reach_ratio", 4.0), project.tools
    for f in part.features:
        if f.kind not in ("pocket", "cutout", "slot"):
            continue
        r = f.v.get("corner_radius") or 0
        if f.kind == "slot":
            r = f.v["width"] / 2
        if r <= 0:
            continue
        d, deep = 2 * r, f.v.get("depth") or part.height
        if f.kind != "slot":
            d = min(d, f.v["width"])
        mine = [t for t in own if t["d"] <= d + 1e-6]
        reach = [t for t in mine if t["reach"] >= deep - 1e-6]
        if own:
            ok = bool(reach)
            t = max(reach, key=lambda t: t["d"]) if reach else None
            text = (f"Your Ø{number(t['d'])} cutter reaches {number(t['reach'])} mm, so it gets to the bottom." if t else
                    f"None of your cutters under Ø{number(d, 2)} reaches {number(deep, 2)} mm." if mine else f"You have no cutter as small as Ø{number(d, 2)}.")
        else:
            ok = deep <= most * d + 1e-6
            text = f"A Ø{number(d, 2)} cutter has to reach {number(deep, 2)} mm, {number(deep / d, 1)} times its width." + ("" if ok else f" Past {number(most)} times it bends and chatters.")
        out.append(Cutter(f.id, d, deep, ok, text))
    return out


# ---------- the plan ----------
def plan(project):
    part, warnings = project.part, []
    ds = datums(part)
    if part.family == "turned" or project.process == "turning":
        return turned(project, ds)
    look = ways(part)
    can = seen(part, look, par(project, "side_reach", 75.0))
    unreachable = [i for i, c in can.items() if not c]
    order = fewest(part, look, can)
    allow, grip = par(project, "stock_allowance", 3.0), par(project, "grip_stock", 4.0)
    setups, done = [], set()
    for n, k in enumerate(order, 1):
        d = look[k]
        mine = [i for i, c in can.items() if k in c and i not in done]
        done |= set(mine)
        g, rest, area = held(part, d, mine, n == 1, grip)
        way = tuple(int(round(v)) if abs(v - round(v)) < 1e-9 else round(float(v), 6) for v in d)
        feats = [f.id for f in part.features if f.faces and all(i in mine or i in done for i in f.faces) and any(i in mine for i in f.faces) and f.kind not in ("corner", "fillet", "round")]
        notes = []
        if g.kind == "vice" and g.wall < THIN:
            notes.append(f"The wall behind a jaw is {number(g.wall, 2)} mm and will bend. Close the vice lightly, fill the pocket with a block, or do this set-up before the pocket is cut.")
        if g.kind == "vice" and g.height < 5:
            notes.append(f"Only {number(g.height, 1)} mm of height to grip. Take light cuts.")
        if n > 1 and area < 100:
            notes.append("There is little or nothing flat to stand it on here, so it needs a fixture.")
        setups.append(Setup(n, way, f"Cut {WORDS.get(way, 'at an angle')}", mine, [f.i for f in rest], area, g, feats, notes))
    if unreachable:
        area = {f.i: f.area for f in part.faces}
        warnings.append(f"{len(unreachable)} face{'s' * (len(unreachable) != 1)} ({number(sum(area[i] for i in unreachable), 0)} mm²) cannot be reached by a straight cutter from any side. An undercut needs a T-slot cutter, spark erosion or a redesign.")
    if any(k >= 6 for k in order):
        warnings.append("Part of it is at an angle, so it needs an angled vice, a tilting table or a sine plate.")
    if len(setups) > 3:
        warnings.append(f"At least {len(setups)} set-ups. Every time it is clamped again adds cost and a few hundredths of a millimetre.")
    stock = (part.length + 2 * allow, part.width + 2 * allow, part.height + allow + grip)
    return Plan(setups, stock, ds, cutters(project), unreachable, warnings)


def turned(project, ds):
    part, warnings = project.part, []
    size = sorted((part.length, part.width, part.height))
    long_, round_ = part.length, max((f.v["diameter"] for f in part.of("diameter")), default=size[-1])
    allow = par(project, "stock_allowance", 3.0)
    ratio = long_ / round_
    notes = []
    if ratio > 10:
        notes.append(f"It is {number(ratio, 1)} times as long as it is wide. Support the far end and the middle, or it whips.")
    elif ratio > 3:
        notes.append(f"It is {number(ratio, 1)} times as long as it is wide. Support the far end with a live centre.")
    wall = part.min_wall
    if wall and wall < THIN:
        notes.append(f"The wall is {number(wall, 2)} mm. Three jaws will squeeze it out of round: use soft jaws or a mandrel.")
    off = [f.id for f in part.features if f.kind in ("slot", "pocket", "cutout") or f.kind == "hole" and (abs(f.axis[0]) < .99999 or math.hypot(f.at[1], f.at[2]) > 1e-4)]
    one = Setup(1, (1, 0, 0), "Turn the first end", [], [], 0, Grip("chuck", f"Hold Ø{number(round_ + 2 * allow)} bar in the chuck."), [f.id for f in part.features if f.id not in off and f.kind in ("diameter", "hole", "taper")], notes)
    big = max(part.of("diameter"), key=lambda f: f.v["length"], default=None)
    two = Setup(2, (-1, 0, 0), "Turn it round and finish the other end", [], [], 0, Grip("chuck", f"Hold it on {big.id}, Ø{number(big.v['diameter'])}, in soft jaws so it runs true." if big else "Hold it in soft jaws."), [], [])
    setups = [one, two]
    if off:
        setups.append(Setup(3, (0, 0, 1), "Mill what is off the axis", [], [], 0, Grip("other", "Hold it in V-blocks, or on the lathe if it has driven tools."), off, []))
    return Plan(setups, (round_ + 2 * allow, long_ + 2 * allow), ds, cutters(project), [], warnings)
