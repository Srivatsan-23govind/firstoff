"""How it is held, cut, bent or pulled from a mould, what to expect, and where the time goes."""
import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from ..core import drawing, hold
from ..core.dims import number
from ..core.todo import few, words
from . import theme
from .stage_part import PLACE
from .viewer import Mark, faces_of, spots_of
from .widgets import Menu, Text, Word


def root(w, p):
    pr, f = w.pr, w.found
    part = pr.part
    if f.plan:
        machined(w, p)
    elif pr.process == "sheet" or part.family == "sheet" and pr.process in (None, "laser"):
        bent(w, p)
    elif pr.process == "moulding":
        moulded(w, p)
    elif pr.process == "laser":
        w.scene(dims=True)
        cuts = [x for x in part.features if x.kind in ("hole", "slot", "cutout")]
        p.h1("One cut from flat sheet")
        p.p(f"The outline and {words(len(cuts), 'opening', lower=True)} in {number(part.thickness)} mm sheet." if cuts and part.thickness else "The outline is cut in one go.")
        second = pr.facts()["second_operations"]
        if second:
            p.p(f"{words(second, 'feature')} cannot be cut by a laser and {'needs' if second == 1 else 'need'} a drill, a tap or a mill afterwards.")
        size = sorted((part.length, part.width), reverse=True)
        p.line("Sheet it needs", f"{number(size[0], 1)} × {number(size[1], 1)} mm", gap=24)
    else:
        w.scene(dims=True)
        p.h1("Built up in layers" if pr.process == "printing" else "Made another way")
        p.p(pr.job.get("build_way") and f"Print direction: {pr.job['build_way'][0].lower()}{pr.job['build_way'][1:]}." or "The workshop decides how to set it up." if pr.process == "printing" else "Choose how it will be made to see how it can be held and cut.")
    p.go("Next: the drawing", lambda: w.go("drawing"))
    n = len(f.estimates)
    p.words(("What to expect", lambda: w.open(expect)) if n else None, ("Where the time goes", lambda: w.open(time_)) if f.drivers else None,
            ("Measure from", lambda: w.open(measure_from)) if pr.process in ("milling", "turning", "custom", "moulding", "printing") else None)


# ---------- machining ----------
def machined(w, p):
    plan = w.found.plan
    w.scene()
    n = len(plan.setups)
    if not n:
        p.h1("A straight cutter cannot reach it")
        for t in plan.warnings:
            p.p(t)
        p.go("See the drawing", lambda: w.go("drawing"))
        return
    p.h1(f"{words(n, 'set-up')}" + (", at least" if n > 1 else ""))
    p.p("The fewest times it has to be clamped to reach every face." + (f" Start from a bar {' × '.join(number(v, 0) for v in plan.stock)} mm or larger." if len(plan.stock) == 3 else f" Start from round bar Ø{number(plan.stock[0], 0)} mm, {number(plan.stock[1], 0)} mm long, or larger."))
    for s in plan.setups:
        p.entry(s.title, s.grip.text, lambda s=s: w.open(setup, s.n), mark=s.n, filled=False, gap=28 if s.n == 1 else 18)
    for t in plan.warnings:
        p.p(t, 18)


def setup(w, p, n):
    """One clamping, with the part standing in the vice the way it would on the machine."""
    plan, part = w.found.plan, w.pr.part
    if n > len(plan.setups):
        w.pages = w.pages[:1]
        return root(w, p)
    s = plan.setups[n - 1]
    w.scene(pose=tuple(float(v) for v in s.way), blocks=blocks(w, s), look="setup")
    of = len(plan.setups)
    p.back("Making", w.back, (n, of, lambda: w.swap(setup, n - 1) if n > 1 else w.back(), lambda: w.swap(setup, n + 1)) if of > 1 else None)
    p.h1(s.title)
    p.p(s.grip.text)
    for o in s.grip.options:
        p.p(o, 4)
    for t in s.notes:
        p.p(t, 14, "ink")
    say = drawing.Words(w.pr)
    done = [x for x in (part.feature(i) for i in s.features) if x]
    if done:
        p.head("Finished here")
        for k, x in enumerate(done):
            from .stage_check import feature
            p.entry(f"{x.id}, {say.feature(x) if x.kind not in ('bend', 'corner', 'fillet', 'round', 'diameter', 'sharp_corner', 'taper') else 'a sharp inside corner' if x.kind == 'sharp_corner' else 'Ø' + number(x.v['diameter']) if 'diameter' in x.v else ''}", "", lambda x=x: w.open(feature, x.id), gap=10 if not k else 4, strong=False)
    else:
        p.p("Only flat and outside faces are cut here.", 14)
    cut = [c for c in plan.cutters if c.feature in s.features and (not c.ok or c.ratio > 2)]
    if cut:
        p.head("Cutters to watch")
        for c in cut:
            p.entry(c.feature, c.text, gap=10)


def blocks(w, s):
    """Vice jaws, and the bar the part is cut from, as see-through blocks."""
    part, g = w.pr.part, s.grip
    d = np.array(s.way, float)
    if np.abs(d).max() < .999:
        return []                                       # at an angle: jaws square to the part would be wrong
    up = int(np.argmax(np.abs(d)))
    lo, hi = np.array(part.lo, float), np.array(part.hi, float)
    out, size = [], float(np.linalg.norm(hi - lo))
    foot = lo[up] if d[up] > 0 else hi[up]
    sgn = 1.0 if d[up] > 0 else -1.0
    if g.kind == "stock":
        a, b = lo.copy(), hi.copy()
        allow, under = hold.par(w.pr, "stock_allowance", 3.0), hold.par(w.pr, "grip_stock", 4.0)
        if part.family == "turned":
            return []
        a -= allow
        b += allow
        if sgn > 0:
            a[up] = lo[up] - under
        else:
            b[up] = hi[up] + under
        out.append((a, b, .16))
        ax = min((k for k in range(3) if k != up), key=lambda k: hi[k] - lo[k])
        base, tall = (a[up], under * .8) if sgn > 0 else (b[up], -under * .8)
        ja, jb = a[ax], b[ax]
    elif g.kind == "vice":
        n = part.faces[g.faces[0]].n
        ax = int(np.argmax(np.abs(n)))
        at = sorted(float(part.faces[i].edges[0].mid[ax]) for i in g.faces)
        ja, jb = at
        base, tall = foot, sgn * max(g.height * .9, 2)
        a, b = lo, hi
    else:
        return []
    other = next(k for k in range(3) if k not in (up, ax))
    thick, c = .12 * size, (lo[other] + hi[other]) / 2
    long_ = max((hi[other] - lo[other]) * .62, .2 * size) / 2
    for side, at in ((-1, ja), (1, jb)):
        p0, p1 = np.zeros(3), np.zeros(3)
        p0[ax], p1[ax] = at, at + side * thick
        p0[other], p1[other] = c - long_, c + long_
        p0[up], p1[up] = base - sgn * .05 * size, base + tall
        out.append((p0, p1, .30))
    return out


# ---------- bending ----------
def bent(w, p):
    pr, f = w.pr, w.found
    part = pr.part
    bends = part.of("bend")
    marks = [Mark(n, spots_of(part, [b]), False, None) for n, b in enumerate(bends, 1)]
    w.scene(marks=marks)
    if f.flat is None:
        p.h1("It cannot be laid out flat yet")
        p.p(f.flat_problem or "Its walls are not one sheet of even thickness.")
        p.p("The checks show what has to change first.")
        return
    p.h1(f"{number(f.flat.length, 2)} × {number(f.flat.width, 2)} mm laid flat")
    k = pr.parameters.get("k_factor", {}).get("value", "0.4468")
    p.p(f"{words(len(bends), 'bend')} in {number(part.thickness)} mm sheet, unfolded with a K-factor of {k}.")
    back = {e.subject: e for e in f.estimates if e.kind == "springback"}
    for n, b in enumerate(bends, 1):
        e = back.get(b.id)
        p.entry(f"Bend {b.id}, {number(b.v['angle'], 2)}°, inside R{number(b.v['radius'], 2)}", e.title.split(" ", 2)[2][0].upper() + e.title.split(" ", 2)[2][1:] if e else "", lambda: w.open(expect), mark=n, filled=False, gap=28 if n == 1 else 16)


# ---------- moulding ----------
def moulded(w, p):
    pr, q = w.pr, w.found.pull
    part = pr.part
    letter = "XYZ"[int(np.argmax(np.abs(q.way)))] if np.abs(q.way).max() > .999 else "an angle"
    w.scene(paint={i: theme.now["signal"] for i in q.stuck})
    p.h1(f"Pulled out along {letter}")
    p.p("The direction that leaves the fewest faces stuck in the mould." if not pr.job.get("pull") else "The direction you chose.")
    now = next((k for k, v in {"X": [1, 0, 0], "Y": [0, 1, 0], "Z": [0, 0, 1]}.items() if pr.job.get("pull") == v), "")
    p.line("Direction", Menu([("", "Best one"), "X", "Y", "Z"], now, lambda v: w.change(lambda x: x.job.update(pull={"X": [1, 0, 0], "Y": [0, 1, 0], "Z": [0, 0, 1]}.get(v))), "Direction"), gap=24)
    p.line("Least draft on a wall", f"{number(q.draft, 2)}°" if q.draft < 45 else "No upright walls")
    p.line("Faces that get stuck", str(len(q.stuck)) if q.stuck else "None")
    s = pr.parameters.get("shrinkage", {}).get("value")
    from .stage_check import limits
    p.line("Shrinkage", Word(f"{s}%" if str(s or "").strip() else "Type it in", lambda: w.open(limits), strong=True))


# ---------- what to expect, and what it costs ----------
def expect(w, p):
    w.scene()
    p.back("Making", w.back)
    p.h1("What to expect")
    p.p("Worked out from formulas, not measured. They say what to watch, not what you will get.")
    for n, e in enumerate(w.found.estimates):
        p.entry(e.title, e.text, gap=28 if not n else 18)
        p.p(f"From: {e.how}.", 2)


class Bar(QWidget):
    """How long one thing takes beside the others."""
    def __init__(self, share, wide):
        super().__init__()
        self.share = share
        self.setFixedSize(wide, 8)

    def paintEvent(self, _):
        q = QPainter(self)
        q.fillRect(QRectF(0, 3, self.width(), 1), theme.colour("faint"))
        q.fillRect(QRectF(0, 2, max(self.width() * self.share, 2), 3), theme.colour("ink"))


def minutes(m):
    return f"{number(m, 1)} min" if m < 10 else f"{number(m, 0)} min" if m < 90 else f"{number(m / 60, 1)} h"


def time_(w, p):
    w.scene()
    d = w.found.drivers
    p.back("Making", w.back)
    total = sum(x.minutes for x in d)
    p.h1(f"About {minutes(total)} a part" if d else "Where the time goes")
    p.p("A rough split, to show what is worth changing. It is not a quotation.")
    top = max((x.minutes for x in d), default=1)
    for n, x in enumerate(d):
        p.entry(x.title, x.text, value=minutes(x.minutes) if x.money is None else number(x.money, 0), gap=28 if not n else 20)
        p.add(Bar(x.minutes / top, p.wide), 6)
    from .stage_check import limits
    p.words(("Use the workshop's own rates", lambda: w.open(limits)))


# ---------- measuring from ----------
def measure_from(w, p):
    """Faces A, B and C. Suggested, and changed by clicking the part."""
    pr, part = w.pr, w.pr.part
    ds = pr.datums or [vars(d) for d in hold.datums(part)]
    w.scene(letters=[(d["letter"], d["at"], d["normal"]) for d in ds if d["kind"] != "axis"])
    p.back("Making", w.back)
    p.h1("Measure from")
    p.p("Every size on the drawing is measured from these, so two people get the same answer." + ("" if pr.datums else " They are only suggested until you use them."))

    def choose(letter):
        def got(i):
            f = part.faces[i]
            if f.kind != "plane":
                return w.say("Choose a flat face.")
            new = dict(letter=letter, kind="face", text="The face you chose", why="Chosen by hand.", face=i, feature="", normal=tuple(map(float, f.n)), area=f.area, at=tuple(map(float, f.spot())))
            w.change(lambda q: setattr(q, "datums", [new if d["letter"] == letter else d for d in ds]))
        w.pick_face = got
        w.viewer.note = f"Click the flat face to use as {letter}"
        w.viewer.update()
    for n, d in enumerate(ds):
        p.entry(f"{d['letter']}: {d['text']}", d["why"], lambda d=d: choose(d["letter"]), gap=28 if not n else 16)
    if not pr.datums:
        p.go("Use these", lambda: w.change(lambda q: setattr(q, "datums", ds)))
        p.words(("Click one to change it", lambda: choose(ds[0]["letter"])) if ds else None)
    else:
        p.words(("Suggest them again", lambda: w.change(lambda q: setattr(q, "datums", []))))


__all__ = ["root", "setup", "measure_from", "Text", "few", "faces_of", "PLACE"]
