"""Makes the dimensioned drawing of a part.

Sizes of holes and other features go in tables next to numbered tags, positions are measured from one corner,
and every recognised feature ends up either dimensioned or in a table (Drawing.drawn says which).
"""
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from . import marks as signs, tolerances
from .dims import number
from .geo import unit
from .part import NAMES
from .sheet import Sheet, text_box, text_width
from .views import extents, half, iso_frame, project as view_lines

X, Y, Z = np.eye(3)
SCALES = [50, 20, 10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100]
STRIP, EDGE = 40, 10            # height of the bottom strip, width of the border
LANE = 6.5                      # distance between rows of dimensions
H = 2.5                         # dimension text height


@dataclass
class Drawing:
    sheets: list
    scale: float
    paper: str
    drawn: set = field(default_factory=set)
    notes: list = field(default_factory=list)

    @property
    def scale_text(self):
        return scale_text(self.scale)


def scale_text(s):
    return f"{number(s)}:1" if s >= 1 else f"1:{number(1 / s)}"


class View:
    """One projected view: its lines in part millimetres and where it sits on the sheet."""
    def __init__(self, items, u, v, n, title=""):
        self.items, self.u, self.v, self.n, self.title = items, u, v, n, title
        self.lo, self.hi = extents(items)
        self.x = self.y = 0.0
        self.s = 1.0

    def at(self, p):
        return self.flat((np.dot(p, self.u), np.dot(p, self.v)))

    def flat(self, q):
        return (self.x + self.s * float(q[0]), self.y + self.s * float(q[1]))

    @property
    def box(self):
        return (*self.flat(self.lo), *self.flat(self.hi))

    def draw(self, sheet):
        for pen, kind, d in self.items:
            if kind == "line":
                sheet.line(self.flat(d[0]), self.flat(d[1]), pen)
            elif kind == "arc":
                sheet.arc(self.flat(d[0]), d[1] * self.s, d[2], d[3], pen)
            else:
                sheet.poly([self.flat(p) for p in d], pen)


# ---------- text for sizes ----------
class Words:
    def __init__(self, project):
        self.pr = project
        self.chars = {c.key: c for c in project.characteristics()}
        self.drawn = set()

    def tol(self, key):
        t = self.pr.tolerances.get(key)
        if not t:
            return ""
        a, b = t["plus"], t["minus"]
        sign = lambda v: "0" if abs(v) < 5e-7 else f"{'+' if v > 0 else '−'}{number(abs(v))}"
        return f" ±{number(a)}" if abs(a - b) < 1e-9 else f" {t['fit']} ({sign(a)} {sign(-b)})" if t.get("fit") else f" {sign(a)} {sign(-b)}"

    def size(self, key, value=None, mark=True):
        c = self.chars.get(key)
        if mark:
            self.drawn.add(key)
        if c is None:
            return number(value) if value is not None else ""
        return c.text() + self.tol(key)

    def feature(self, f):
        """The size of a feature in words, for its table row."""
        k, v, g = (lambda m: f"{f.id}.{m}"), f.v, lambda m: self.size(f"{f.id}.{m}")
        if f.kind == "hole":
            th = self.pr.threads.get(f.id)
            out = [(f"{th} thread, modelled {g('diameter')}" if th else g("diameter")) + (" through" if f.info["through"] else f" × {g('depth')} deep")]
            if k("cbore_diameter") in self.chars:
                out.append(f"counterbore {g('cbore_diameter')} × {g('cbore_depth')} deep")
            if k("csk_diameter") in self.chars:
                out.append(f"countersink {g('csk_diameter')} × {g('csk_angle')}")
            if not f.info["through"] and f.info.get("bottom") == "flat":
                out.append("flat bottom")
            if f.info.get("open_side"):
                out.append("open at one side")
            return ", ".join(out)
        if f.kind == "slot":
            way = math.degrees(math.atan2(f.info["along"][1], f.info["along"][0])) % 180 if abs(f.axis[2]) > .999 else None
            turn = "" if way is None or way < .01 or way > 179.99 else f", at {number(way, 2)}°"
            return f"slot {g('width')} × {g('length')}" + (" through" if f.info["through"] else f" × {g('depth')} deep") + turn
        if f.kind in ("pocket", "cutout"):
            return f"{NAMES[f.kind].lower()} {g('length')} × {g('width')}" + (f" × {g('depth')} deep" if f.kind == "pocket" else " through") + (
                f", corners {g('corner_radius')}" if v["corner_radius"] else ", sharp corners")
        if f.kind == "boss":
            return f"boss {g('diameter')} × {g('height')} high"
        if f.kind == "taper":
            return f"taper {g('angle')} over {g('length')}, large end {g('large_diameter')}"
        if f.kind == "angled_face":
            return f"face at {g('angle')} to the base"
        if f.kind == "sphere":
            return f"ball surface {g('diameter')}"
        return NAMES[f.kind].lower()


# ---------- dimension lines ----------
def spread(want, gap):
    """Positions as close as possible to the wanted ones, in order, at least gap apart."""
    blocks = []
    for i, w in enumerate(want):
        blocks.append([w - i * gap, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            b, a = blocks.pop(), blocks.pop()
            blocks.append([(a[0] * a[1] + b[0] * b[1]) / (a[1] + b[1]), a[1] + b[1]])
    out = []
    for v, n in blocks:
        out += [v] * n
    return [v + i * gap for i, v in enumerate(out)]


def across(sheet, a, b, y, text, key="", start=None):
    """Horizontal dimension at height y between x = a and x = b. start: where the extension lines begin."""
    a, b = sorted((a, b))
    if start is not None:
        for x in (a, b):
            s = start(x) if callable(start) else start
            way = 1 if y > s else -1
            sheet.line((x, s + way), (x, y + 1.5 * way), "dim", key)
    w = text_width(text, H)
    if b - a >= w + 2:
        sheet.line((a, y), (b, y), "dim", key)
        sheet.arrow((a, y), 180)
        sheet.arrow((b, y), 0)
        sheet.text(((a + b) / 2, y + .9), text, H, "c", key=key)
    else:
        sheet.line((a - 5, y), (b + 5 + w, y), "dim", key)
        sheet.arrow((a, y), 0)
        sheet.arrow((b, y), 180)
        sheet.text((b + 4, y + .9), text, H, "l", key=key)


def up(sheet, a, b, x, text, key="", start=None):
    """Vertical dimension at x between y = a and y = b, text reading from the right."""
    a, b = sorted((a, b))
    if start is not None:
        for y in (a, b):
            way = 1 if x > start else -1
            sheet.line((start + way, y), (x + 1.5 * way, y), "dim", key)
    w = text_width(text, H)
    if b - a >= w + 2:
        sheet.line((x, a), (x, b), "dim", key)
        sheet.arrow((x, a), -90)
        sheet.arrow((x, b), 90)
        sheet.text((x - .9, (a + b) / 2), text, H, "c", 90, key)
    else:
        sheet.line((x, a - 5), (x, b + 5 + w), "dim", key)
        sheet.arrow((x, a), 90)
        sheet.arrow((x, b), -90)
        sheet.text((x - .9, b + 4), text, H, "l", 90, key)


def ordinates(sheet, marks, base, below=True):
    """Positions from one datum. marks: {part value: (place on paper, start on paper, [keys])}. Returns the room used."""
    if not marks:
        return 0
    vals = sorted(marks, key=lambda v: marks[v][0])
    put = spread([marks[v][0] for v in vals], H * 1.75)
    widest = max(text_width(number(v), H) for v in vals)
    for v, q in zip(vals, put):
        p, start, keys = marks[v]
        key = keys[0] if keys else ""
        bend, foot = base - 3, base - 6.5
        path = [(p, start - 1 if start <= base + .01 else start), (p, bend), (q, foot + 1), (q, foot)] if abs(p - q) > .05 else [(p, start - 1 if start <= base + .01 else start), (p, foot)]
        if not below:
            path = [(b, a) for a, b in path]
        sheet.poly(path, "dim", key=key)
        if below:
            sheet.text((q + H / 2, foot - .8), number(v), H, "r", 90, key)
        else:
            sheet.text((foot - .8, q - H / 2), number(v), H, "r", 0, key)
    return 6.5 + .8 + widest


# ---------- the sheet around the views ----------
class Page:
    """Border, title block, notes and a right-hand column for tables."""
    def __init__(self, paper, name, project):
        self.sheet = Sheet(paper, name)
        s = self.sheet
        self.left, self.right, self.bottom, self.top = 20, s.w - EDGE, EDGE, s.h - EDGE
        s.rect(self.left, self.bottom, self.right - self.left, self.top - self.bottom, "border")
        self.col = 96 if paper == "A4" else 112
        self.block = 180
        self.y = self.top - 4                       # next free height in the table column
        self.pr = project

    @property
    def space(self):
        """Room for views: x0, y0, x1, y1."""
        return self.left + 3, self.bottom + STRIP + 3, self.right - self.col - 4, self.top - 3

    @property
    def col_x(self):
        return self.right - self.col

    def room(self):
        return self.y - (self.bottom + STRIP + 3)


def fit(text, h, width, least=1.5):
    """Largest height up to h at which the text fits, and the text, cut short if it must be."""
    text = str(text)
    w = text_width(text, h)
    if w <= width:
        return text, h
    if h * width / w >= least:
        return text, h * width / w
    while text and text_width(text + "…", least) > width:
        text = text[:-1]
    return text + "…", least


def wrap(text, h, width):
    out, line = [], ""
    for word in text.split():
        t = f"{line} {word}".strip()
        if text_width(t, h) > width and line:
            out.append(line)
            line = word
        else:
            line = t
    return out + [line] if line else out


def title_block(page, number_of, total, scale):
    s, pr, j = page.sheet, page.pr, page.pr.job
    w, x, y = page.block, page.right - page.block, page.bottom
    s.rect(x, y, w, STRIP, "border")
    rows = [(13, [(120, "Title", j["title"], 4.2), (38, "Part number", j["part_no"] or "–", 3), (22, "Revision", j["revision"], 3)]),
            (9, [(75, "Material", pr.material["name"] if pr.material else "–", 2.6), (60, "Finish", ", ".join(x for x in (j["finish"], j.get("roughness")) if x), 2.6), (45, "Quantity", j["quantity"], 2.6)]),
            (9, [(75, "General tolerance", f"ISO 2768-{pr.grade} ({tolerances.GRADES[pr.grade]})", 2.6), (30, "Scale", scale, 2.6), (30, "Units", "mm", 2.6), (45, "Sheet", f"{number_of} of {total}, {s.paper}", 2.6)]),
            (9, [(40, "Drawn by", j["drawn_by"] or "–", 2.4), (35, "Date", date.today().strftime("%d %b %Y"), 2.4),
                 (78, "CAD file and fingerprint", f"{Path(pr.step).name if pr.step else pr.part.name}  {(pr.step_print or '')[:10]}", 2.2), (27, "", "", 2)])]
    top = y + STRIP
    for h, cells in rows:
        top -= h
        left = x
        for cw, label, value, size in cells:
            s.rect(left, top, cw, h, "table")
            s.text((left + 1.5, top + h - 2.6), label, 1.5)
            own = (pr.setup or {}) if label == "Title" else {}       # the company's name shares the box with the title
            taken = 34 if own.get("logo") else 0
            if taken:
                s.image((left + cw - 33, top + 3.6), 31.5, 8.4, own["logo"])
            t, th = fit(value, size, cw - 3 - taken)
            s.text((left + 1.5, top + (3.6 if own.get("line") else 1.9)), t, th)
            if own.get("line"):
                s.text((left + cw - 1.5, top + 1.2), *fit(own["line"], 1.5, cw - 4, 1.1), "r")
            left += cw
    # projection symbol: a cone seen from the side and from its end
    cx, cy = x + w - 13.5, y + 4.5
    cone = -5 if pr.drawing["projection"] == "first" else 5
    s.poly([(cx + cone - 3.2, cy - 1.5), (cx + cone + 3.2, cy - 2.8), (cx + cone + 3.2, cy + 2.8), (cx + cone - 3.2, cy + 1.5), (cx + cone - 3.2, cy - 1.5)], "table")
    s.arc((cx - cone, cy), 2.8, pen="table")
    s.arc((cx - cone, cy), 1.5, pen="table")


def notes_box(page, notes, more):
    s, x, y = page.sheet, page.left + 2.5, page.bottom + STRIP - 4.5
    width = page.right - page.block - x - 3
    s.line((page.left, page.bottom + STRIP), (page.right - page.block, page.bottom + STRIP), "table")
    s.text((x, y), "Notes", 2.4)
    y -= 3.9
    lines = []
    for i, n in enumerate(notes, 1):
        for k, t in enumerate(wrap(n, 1.9, width - 4)):
            lines.append((f"{i}" if k == 0 else "", t))
    fits = int((y - page.bottom) / 3.15)
    if len(lines) > fits:
        more.append(("Notes", notes))
        lines = lines[:fits - 1] + [("", "Continued with the tables")]
    for n, t in lines:
        s.text((x, y), n, 1.9)
        s.text((x + 4, y), t, 1.9)
        y -= 3.15


ROW, TH = 4.7, 2.0


def table(page, x, y, width, title, head, cols, rows):
    """Draws as many rows as fit above the title block. Returns (y below the table, rows left over)."""
    s = page.sheet
    floor = page.bottom + STRIP + 3
    total = sum(cols)
    cols = [c * width / total for c in cols]
    made, n = [], 0
    for key, cells in rows:
        lines = [wrap(str(c), TH, w - 2) or [""] for c, w in zip(cells, cols)]
        made.append((key, lines, ROW + (max(map(len, lines)) - 1) * 3.1))
    need = 10.5
    while n < len(made) and y - need - made[n][2] >= floor:
        need += made[n][2]
        n += 1
    if n == 0:
        return y, rows
    s.text((x, y - 3), title, 2.4)
    y -= 5
    top = y
    left = x
    for c, w in zip(head, cols):
        s.text((left + 1, y - 3.2), c, 1.7)
        left += w
    y -= ROW - .2
    s.line((x, y), (x + width, y), "edge")
    for key, lines, h in made[:n]:
        left = x
        for cell, w in zip(lines, cols):
            for k, t in enumerate(cell):
                t, th = fit(t, TH, w - 1.6, 1.4)
                s.text((left + 1, y - 3.3 - k * 3.1), t, th, key=key, pen="tag" if left == x and key else "dim")
            left += w
        y -= h
        s.line((x, y), (x + width, y), "table")
    left = x
    for w in [0] + cols:
        left += w
        s.line((left, top), (left, y), "table")
    s.line((x, top), (x + width, top), "table")
    return y - 5, rows[n:]


# ---------- tags ----------
def tag(sheet, text, c, r, busy, key):
    """Put a feature number beside the feature where it covers nothing."""
    best = None
    for far in (1.4, 4, 7.5, 12):
        for deg in (45, 135, -45, -135, 0, 180, 90, -90):
            a = math.radians(deg)
            p = (c[0] + (r + far) * math.cos(a), c[1] + (r + far) * math.sin(a) - (H / 2 if abs(deg) in (0, 180) else H if deg < 0 else 0))
            align = "l" if abs(deg) < 90 else "r" if abs(deg) > 90 else "c"
            t = type("T", (), dict(text=text, h=H, align=align, rot=0, pts=[p]))
            box = Polygon(text_box(t, .5))
            hit = sum(box.intersection(b).area * 20 if isinstance(b, Polygon) else box.intersection(b).length for b in busy.near(box))
            if best is None or hit + far * .25 < best[0]:
                best = (hit + far * .25, p, align, box, far, a)
    _, p, align, box, far, a = best
    sheet.text(p, text, H, align, key=key, pen="tag")
    if far > 2:
        sheet.line((c[0] + r * math.cos(a), c[1] + r * math.sin(a)), (c[0] + (r + far - .6) * math.cos(a), c[1] + (r + far - .6) * math.sin(a)), "tag", key)
    busy.add(box)


class Busy:
    """What is already on the paper, so tags can avoid it."""
    def __init__(self, sheet):
        self.parts = []
        for i in sheet.items:
            if i.kind == "text":
                self.parts.append(Polygon(text_box(i, .4)))
            elif i.kind == "arc":
                s = (i.a1 - i.a0) % 360 or 360
                self.parts.append(LineString([(i.c[0] + i.r * math.cos(math.radians(i.a0 + s * k / 24)), i.c[1] + i.r * math.sin(math.radians(i.a0 + s * k / 24))) for k in range(25)]))
            elif len(i.pts) > 1:
                self.parts.append(LineString(i.pts))

    def near(self, box):
        b = box.bounds
        return [p for p in self.parts if not (p.bounds[2] < b[0] or p.bounds[0] > b[2] or p.bounds[3] < b[1] or p.bounds[1] > b[3])]

    def add(self, p):
        self.parts.append(p)


def footprint(f, u, v):
    """Half-size of a feature as seen in a view, for keeping its tag clear."""
    if f.kind in ("pocket", "cutout", "slot"):
        return f.v["width"] / 2
    return max(f.v.get("csk_diameter", 0), f.v.get("cbore_diameter", 0), f.v.get("diameter", 0)) / 2


def reach(f, a):
    """How far a feature extends from its centre along x (0) or y (1) of the main view."""
    if f.kind in ("pocket", "cutout"):
        return f.v["size_x" if a == 0 else "size_y"] / 2
    if f.kind == "slot":
        return f.v["width"] / 2 + abs(f.info["along"][a]) * f.v["centres"] / 2
    return footprint(f, X, Y)


def centre_mark(sheet, c, r):
    for a in (0, 90):
        x, y = math.cos(math.radians(a)) * (r + 1.5), math.sin(math.radians(a)) * (r + 1.5)
        sheet.line((c[0] - x, c[1] - y), (c[0] + x, c[1] + y), "centre")


# ---------- putting it together ----------
def choose(project, needs):
    """Smallest paper and largest standard scale at which the views fit. needs(scale) -> (width, height) on paper."""
    d = project.drawing
    papers = ["A4", "A3", "A2", "A1"] if d["paper"] == "auto" else [d["paper"]]
    scales = SCALES if d["scale"] == "auto" else [float(d["scale"])]
    last = None
    for paper in papers:
        x0, y0, x1, y1 = Page(paper, "", project).space
        for s in scales:
            w, h = needs(s)
            if w <= x1 - x0 and h <= y1 - y0:
                last = (paper, s)
                biggest = max(project.part.length, project.part.width, project.part.height) * s
                if s >= 1 or biggest >= 110 or d["paper"] != "auto":
                    return paper, s
                break
    return last or (papers[-1], scales[-1])


def build(project, mark="", prefix=""):
    """mark: a line printed above the border of every sheet, such as "Draft". prefix: what the names of the other files start with."""
    def named(notes):
        """The file names in the notes have to be the names the workshop receives."""
        for k in ("cut_dxf", "flat_dxf", "step") if prefix else ():
            notes = [n.replace(file_name(project, k), prefix + file_name(project, k)) for n in notes]
        return notes
    p, d = project.part, project.drawing
    words = Words(project)
    pages, more = [], []
    if p.family == "turned":
        scale = turned(project, words, pages)
    else:
        scale = square(project, words, pages)
    flat = project.flat() if p.family == "sheet" else None
    if flat:
        flat_page(project, words, pages, flat)
    notes = named(all_notes(project, flat))
    notes += signs.frames(pages[0], project)
    left = tables(project, words, pages[0], more)
    notes_box(pages[0], notes, more)
    for page in pages[1:]:
        if page.sheet.name == "Flat shape":
            notes_box(page, named(flat_notes(project, flat)), [])
    while left or more:                             # whatever did not fit beside the views goes on sheets of its own
        page = Page(pages[0].sheet.paper, "Tables", project)
        x, y = page.left + 5, page.top - 5
        width = min(150, (page.right - page.left - 15) / (2 if page.sheet.w > 400 else 1))
        for title, lines in more:
            page.sheet.text((x, y - 3), title, 2.4)
            y -= 8
            for i, n in enumerate(lines, 1):
                for k, t in enumerate(wrap(n, 2.1, width - 6)):
                    if k == 0:
                        page.sheet.text((x, y), str(i), 2.1)
                    page.sheet.text((x + 5, y), t, 2.1)
                    y -= 3.6
            y -= 4
        more, rest, start = [], [], len(left)
        for t in left:
            y, over = table(page, x, y, width, *t)
            if over and x + 2 * width + 5 < page.right:
                x, y = x + width + 5, page.top - 5
                y, over = table(page, x, y, width, *t[:3], over)
            if over:
                rest.append((*t[:3], over))
        pages.append(page)
        if rest == left and start:
            break
        left = rest
    for i, page in enumerate(pages, 1):
        title_block(page, i, len(pages), scale_text(scale))
        if mark:
            t, h = fit(mark, 3, page.right - page.left)
            page.sheet.text((page.left, page.top + 3), t, h, pen="mark")
    return Drawing([q.sheet for q in pages], scale, pages[0].sheet.paper, words.drawn, notes)


def neighbours(project):
    """Which side views to add, as directions towards the reader, from where features open."""
    p, first = project.part, project.drawing["projection"] == "first"
    usual_u, usual_v = (-X, Y) if first else (X, -Y)
    open_to = lambda a: any(np.dot(f.axis, a) > .999 for f in p.features if f.kind in ("hole", "slot", "pocket") and not (f.info["through"] and f.info.get("type", "plain") == "plain"))
    plain = lambda a: any(abs(np.dot(f.axis, a)) > .999 for f in p.features if f.kind in ("hole", "slot", "pocket", "cutout", "boss"))
    out = []
    for axis, usual in ((X, usual_u), (Y, usual_v)):
        sides = [s * axis for s in (1, -1) if open_to(s * axis)]
        if p.family == "plate" and axis is X and not plain(X):
            continue                                # thickness shows once, in the view below
        out += sides or [usual]
    return out, first


def square(project, words, pages):
    """Plates, machined blocks and bent sheet: a main view, side views, and positions from the lower left corner."""
    p, d = project.part, project.drawing
    size = max(p.length, p.width, p.height)
    ways, first = neighbours(project)
    bent = p.family == "sheet"
    views = {"main": View(view_lines(p.solid, X, Z, d["hidden"] and not bent, size), X, Y, Z)}
    for n in ways:
        side = "right" if n[0] else "below"
        if (n[0] > 0 or n[1] > 0) == first:
            side = {"right": "left", "below": "below"}[side] if n[0] else "below"
        elif n[1] > 0:
            side = "above"
        elif n[0]:
            side = "right" if n[0] > 0 or first else "left"
        elif n[1] < 0:
            side = "above" if first else "below"
        u, v = (X, np.cross(n, X)) if n[1] else (np.cross(Y, n), Y)
        views[side] = View(view_lines(p.solid, u, n, d["hidden"], size), u, v, n)
    main = views["main"]

    # values to dimension along each edge of the main view
    marks = {a: defaultdict(list) for a in range(3)}
    for f in p.features:
        if f.kind in ("hole", "slot", "pocket", "cutout", "boss") and abs(f.axis[2]) > .999:
            for a, k in enumerate("xy"):
                marks[a][round(f.at[a], 3)].append(f)
    if bent:
        for a, s in enumerate((p.length, p.width)):
            if marks[a]:
                marks[a][0.0] += []
                marks[a][round(s, 3)] += []
    else:
        for f in p.faces:
            if f.kind == "plane" and max(abs(f.n)) > 1 - 1e-9:
                a = int(np.argmax(abs(f.n)))
                marks[a][round(float(f.edges[0].mid[a]), 3)] += []
        if p.family == "plate" or p.prismatic:          # corners of a plate whose sides are not square to each other
            ends = {tuple(round(float(c), 3) for c in q[:2]) for e in p.edges if e.kind == "line" and abs(e.mid[2] - p.hi[2]) < 1e-5 and min(abs(unit(e.b - e.a)[:2])) > 1e-6 for q in (e.a, e.b)}
            if len(ends) <= 12:
                for q in ends:
                    marks[0][q[0]] += []
                    marks[1][q[1]] += []
        for a, s in enumerate((p.length, p.width, p.height)):
            marks[a][0.0] += []
            marks[a][round(s, 3)] += []
        for a in (0, 1):
            if len(marks[a]) > 36:                      # too many to read along an edge; the table still has them
                marks[a] = defaultdict(list, {v: f for v, f in marks[a].items() if not f})
    show = d["dims"]
    room = {a: 9 + max((text_width(number(v), H) for v in marks[a]), default=0) if show and marks[a] else 4 for a in range(3)}
    crowd = {a: max(0.0, len(marks[a]) * H * 1.75) for a in range(3)}
    low, side_room = room[1] + LANE + 3, 4
    under = room[0] + LANE + 4
    gap = 12

    def needs(s, place=None):
        mw, mh = max(p.length * s, crowd[0] if show else 0), max(p.width * s, crowd[1] if show else 0)
        depth = p.height * s
        left = low + (depth + gap if "left" in views else 0)
        right = side_room + (gap + depth if "right" in views else 0)
        below = under + (depth + 4 if "below" in views else 0)
        above = 4 + (depth + gap if "above" in views else 0)
        if place:
            x0, y0, x1, y1 = place
            x = x0 + left + (x1 - x0 - left - right - mw) / 2 + (mw - p.length * s) / 2
            y = y0 + below + (y1 - y0 - below - above - mh) / 2 + (mh - p.width * s) / 2
            return x, y, depth
        return left + mw + right, below + mh + above

    paper, s = choose(project, needs)
    page = Page(paper, "Drawing", project)
    pages.append(page)
    sh = page.sheet
    x, y, depth = needs(s, page.space)
    for k, v in views.items():
        v.s = s
        if k in ("main", "below", "above"):
            v.x = x - s * main.lo[0]
        if k in ("main", "left", "right"):
            v.y = y - s * main.lo[1]
        if k == "right":
            v.x = x + p.length * s + gap - s * v.lo[0]
        if k == "left":
            v.x = x - low - depth - s * v.lo[0] - 2
        if k == "below":
            v.y = y - under - depth - s * v.lo[1]
        if k == "above":
            v.y = y + p.width * s + gap - s * v.lo[1]
        v.draw(sh)

    bx0, by0, bx1, by1 = main.box
    if show:
        for a, base in ((0, by0), (1, bx0)):
            m = {}
            for val, fs in marks[a].items():
                paper_at = main.flat((val, 0))[0] if a == 0 else main.flat((0, val))[1]
                start = max(base, min(main.at(f.at)[1 - a] - reach(f, 1 - a) * s for f in fs) - 1.5) if fs else base
                m[val] = (paper_at, start, [f"{f.id}.{'xy'[a]}" for f in fs])
                for f in fs:
                    words.drawn.add(f"{f.id}.{'xy'[a]}")
            used = ordinates(sh, m, base, below=a == 0)
            off = used + LANE - (1.5 if a == 0 else 3) if used else 7
            if a == 0:
                across(sh, bx0, bx1, by0 - off, words.size("part.length"), "part.length", by0 - used - 1 if used else by0)
            else:
                up(sh, by0, by1, bx0 - off, words.size("part.width"), "part.width", bx0 - used - 1 if used else bx0)
    if show:
        side = next((k for k in ("below", "above", "right", "left") if k in views), None)
        v = views[side]
        key = "part.thickness" if p.family == "plate" else "part.height"
        x0, y0, x1, y1 = v.box
        if side in ("below", "above"):
            if len(marks[2]) > 2 and not bent:
                m = {val: (v.at((0, 0, val))[1], x0, []) for val in marks[2]}
                used = ordinates(sh, m, x0, below=False)
                up(sh, y0, y1, x0 - used - LANE + 3, words.size(key), key, x0 - used - 1)
            else:
                up(sh, y0, y1, x0 - 7, words.size(key), key, x0)
        else:
            across(sh, x0, x1, y0 - 7, words.size(key), key, y0)
        if bent:
            words.size("part.thickness")
    marks_and_tags(sh, views.values(), p, words, d, bent)
    signs.datum_marks(sh, project, list(views.values()), Busy(sh))
    for a, b in d["extra"]:
        between(sh, main, p, a, b)
    if d["iso"]:
        small_iso(page, p, X, Y, Z)
    return s


def marks_and_tags(sh, views, p, words, d, bent=False):
    """Centre marks and numbers, each feature numbered once, in the view that looks straight at it."""
    if not d["tags"]:
        return
    busy, named = Busy(sh), set()
    ring = [f for f in p.features if f.kind in ("hole", "slot", "pocket", "cutout", "boss")]
    for straight in (1, -1):                        # views it opens towards first, then views from behind
        for v in views:
            for f in ring:
                if f.id in named or np.dot(f.axis, v.n) * straight < .999:
                    continue
                named.add(f.id)
                c, r = v.at(f.at), footprint(f, v.u, v.v) * v.s
                if f.kind in ("hole", "boss"):
                    centre_mark(sh, c, r)
                elif f.kind == "slot":
                    for k in (-1, 1):
                        centre_mark(sh, v.at(np.array(f.at) + k * f.v["centres"] / 2 * np.array(f.info["along"])), r)
                tag(sh, f.id, c, r, busy, f.id)
    for f in p.features:                            # bends, tapers, angled faces and holes at odd angles
        if f.id in named or f.kind not in ("bend", "taper", "angled_face", "hole", "slot", "boss", "sphere"):
            continue
        v = max(views, key=lambda v: 1 - abs(np.dot(f.axis, v.n)) if f.kind in ("bend", "taper") else abs(np.dot(f.axis, v.n)))
        if f.kind == "bend":                        # a bend is clearest seen end-on
            v = max(views, key=lambda v: abs(np.dot(f.axis, v.n)))
        tag(sh, f.id, v.at(f.at), 0.5 if f.kind != "bend" else f.v["radius"] * v.s, busy, f.id)


def between(sh, v, p, a, b):
    """A dimension the user asked for, straight from one feature centre to another."""
    f, g = p.feature(a), p.feature(b)
    if not f or not g:
        return
    q, r = np.array(v.at(f.at)), np.array(v.at(g.at))
    ln = float(np.linalg.norm(r - q))
    if ln < 1e-6:
        return
    w = (r - q) / ln
    nrm = np.array((-w[1], w[0]))
    nrm = nrm if nrm[1] > 0 or nrm[1] == 0 and nrm[0] < 0 else -nrm
    off = nrm * 8
    deg = math.degrees(math.atan2(w[1], w[0]))
    for e in (q, r):
        sh.line(e + nrm, e + off + nrm * 1.2, "dim")
    sh.line(q + off, r + off, "dim")
    sh.arrow(tuple(r + off), deg)
    sh.arrow(tuple(q + off), deg + 180)
    turn = deg if -90 < deg <= 90 else deg + 180
    sh.text(tuple((q + r) / 2 + off + nrm * .9), number(ln / v.s), H, "c", turn, f"{a}|{b}")


def small_iso(page, p, u, v, n):
    right, look = iso_frame(u, v, n)
    g = View(view_lines(p.solid, right, look, False, max(p.length, p.width, p.height)), right, np.cross(look, right), look)
    w, h = g.hi - g.lo
    tall = min(58 if page.sheet.paper == "A4" else 78, page.room() * .45)
    g.s = min((page.col - 10) / w, (tall - 8) / h)
    g.x = page.col_x + (page.col - w * g.s) / 2 - g.s * g.lo[0]
    g.y = page.y - 4 - h * g.s - g.s * g.lo[1]
    g.draw(page.sheet)
    page.sheet.text((page.col_x + page.col / 2, page.y - 4 - h * g.s - 4.5), "Not to scale", 1.8, "c")
    page.y -= h * g.s + 12


def hatch(sh, v, rings, pitch=2.2):
    """45 degree lines inside the cut faces."""
    shape = unary_union([Polygon([v.flat(q) for q in f[0]], [[v.flat(q) for q in h] for h in f[1:]]).buffer(0) for f in rings])
    if shape.is_empty:
        return
    x0, y0, x1, y1 = shape.bounds
    k = x0 - (y1 - y0)
    step = pitch * math.sqrt(2)
    while k < x1:
        cut = shape.intersection(LineString([(k, y0), (k + y1 - y0, y1)]))
        for g in getattr(cut, "geoms", [cut]):
            if g.geom_type == "LineString" and g.length > .05:
                sh.line(g.coords[0], g.coords[-1], "hatch")
        k += step


def turned(project, words, pages):
    """Round parts: the axis lies across the sheet, diameters at the ends, shoulders from the left face."""
    p, d = project.part, project.drawing
    size = max(p.length, p.width)
    inner = [f for f in p.of("hole") if abs(f.axis[0]) > .999 and math.hypot(f.at[1], f.at[2]) < 1e-4]
    off = [f for f in p.features if f.kind in ("hole", "slot", "pocket", "cutout", "boss") and f not in inner]
    rings = None
    if d["section"] and (inner or any(f.kind == "corner" for f in p.features)):
        cut, rings = half(p)
        main = View(view_lines(cut, X, Z, False, size), X, Y, Z)
    else:
        main = View(view_lines(p.solid, X, Z, d["hidden"], size), X, Y, Z)
    end = None
    if off:
        first = project.drawing["projection"] == "first"
        n = -X if first else X
        lean = [f.axis[0] for f in off if abs(f.axis[0]) > .999 and (not f.info.get("through", True) or f.info.get("type", "plain") != "plain")]
        n = X if lean and sum(lean) > 0 else -X if lean else n
        end = View(view_lines(p.solid, np.cross(Y, n), n, d["hidden"], size), np.cross(Y, n), Y, n)
        end_right = (n[0] > 0) != first

    # every diameter: (size, from, to, key, inside?)
    runs = [(f.v["diameter"], f.v["start"], f.v["start"] + f.v["length"], f"{f.id}.diameter", False) for f in p.of("diameter")]
    for f in inner:
        for i in f.faces:
            g = p.faces[i]
            if g.kind == "cylinder":
                xs = [q[0] for e in g.edges for q in (e.a, e.b)]
                key = next((f"{f.id}.{k}" for k in ("diameter", "cbore_diameter") if abs(f.v.get(k, 0) - 2 * g.r) < 1e-6), f.id)
                runs.append((2 * g.r, min(xs), max(xs), key, True))
    runs = sorted({(round(a, 6), round(b, 5), round(c, 5), k, i) for a, b, c, k, i in runs})
    sides = {"left": [], "right": [], "above": []}
    total = p.length
    for r in runs:
        dia, a, b, key, inside = r
        others = [q for q in runs if q[4] == inside and q is not r]
        clear = {"right": not any((q[0] > dia if not inside else q[0] < dia) and q[2] > b + 1e-6 for q in others), "left": not any((q[0] > dia if not inside else q[0] < dia) and q[1] < a - 1e-6 for q in others)}
        if inside:
            clear["right"] &= max(q[2] for q in runs if q[4]) > total - 1e-4
            clear["left"] &= min(q[1] for q in runs if q[4]) < 1e-4
        near = sorted(("left", "right"), key=lambda s: (len(sides[s]) // 4, a if s == "left" else total - b))
        sides[next((s for s in near if clear[s]), "above")].append(r)
    xs = defaultdict(list)
    for f in p.faces:
        if f.kind == "plane" and abs(f.n[0]) > 1 - 1e-9:
            xs[round(float(f.edges[0].mid[0]), 3)] += []
    for f in off:
        if abs(f.axis[0]) < .999:
            xs[round(f.at[0], 3)].append(f)
    for f in p.of("taper"):
        for q in (f.at[0] - f.v["length"] / 2, f.at[0] + f.v["length"] / 2):
            xs[round(q, 3)] += []
    xs[0.0] += []
    xs[round(total, 3)] += []
    show = d["dims"]
    lanes = {k: (4 + LANE * len(v) + 3 if v and show else 3) for k, v in sides.items()}
    under = 9 + max(text_width(number(v), H) for v in xs) + LANE + 4 if show else 4
    over = 16 if sides["above"] and show else 5

    def needs(s, place=None):
        w = max(total * s, len(xs) * H * 1.75 if show else 0)
        extra = (p.width * s + 12) if end else 0
        if place:
            x0, y0, x1, y1 = place
            left = lanes["left"] + (extra if end and not end_right else 0)
            full = lanes["left"] + lanes["right"] + w + extra
            return x0 + (x1 - x0 - full) / 2 + left + (w - total * s) / 2, y0 + under + (y1 - y0 - under - over - p.width * s) / 2
        return lanes["left"] + lanes["right"] + w + extra, under + over + p.width * s

    paper, s = choose(project, needs)
    page = Page(paper, "Drawing", project)
    pages.append(page)
    sh = page.sheet
    x, y = needs(s, page.space)
    main.s, main.x, main.y = s, x, y - s * main.lo[1]
    main.draw(sh)
    if rings:
        hatch(sh, main, rings)
    axis_y = main.flat((0, 0))[1]
    sh.line((x - 4, axis_y), (x + total * s + 4, axis_y), "centre")
    bx0, by0, bx1, by1 = main.box
    views = [main]
    if end:
        end.s, end.y = s, main.y
        end.x = (bx1 + lanes["right"] + 10 if end_right else bx0 - lanes["left"] - 10 - p.width * s) - s * end.lo[0]
        end.draw(sh)
        centre_mark(sh, end.flat((0, 0)), p.width / 2 * s)
        views.append(end)
    if rings:
        sh.text(((bx0 + bx1) / 2, by1 + (over - 4.5 if sides["above"] and show else 2)), "Section through the axis", 2.2, "c")
    if show:
        for k, way in (("left", -1), ("right", 1)):
            base = bx0 if way < 0 else bx1
            for i, (dia, a, b, key, inside) in enumerate(sorted(sides[k])):
                at = main.flat((a if way < 0 else b, 0))[0]
                r = dia / 2 * s
                at_x = base + way * (4 + LANE * (i + 1) - 1.5)
                text = words.size(key) if key in words.chars else "Ø" + number(dia)
                for e in (-r, r):
                    sh.line((at + way, axis_y + e), (at_x + 1.5 * way, axis_y + e), "dim", key)
                up(sh, axis_y - r, axis_y + r, at_x, text, key)
        tops = sorted(sides["above"], key=lambda r: r[1] + r[2])
        if tops:
            texts = [words.size(r[3]) if r[3] in words.chars else "Ø" + number(r[0]) for r in tops]
            wide = max(text_width(t, H) for t in texts) + 3
            for (dia, a, b, key, inside), q, t in zip(tops, spread([main.flat(((r[1] + r[2]) / 2, 0))[0] for r in tops], wide), texts):
                foot = main.flat(((a + b) / 2, dia / 2))
                sh.line((q, by1 + 6), foot, "dim", key)
                sh.arrow(foot, math.degrees(math.atan2(foot[1] - by1 - 6, foot[0] - q)))
                sh.text((q, by1 + 7), t, H, "c", key=key)
        m = {v: (main.flat((v, 0))[0], by0, [f"{f.id}.x" for f in fs]) for v, fs in xs.items()}
        used = ordinates(sh, m, by0)
        across(sh, bx0, bx1, by0 - used - LANE + 1.5, words.size("part.length"), "part.length", by0 - used - 1)
        for f in p.of("diameter"):
            words.drawn |= {f"{f.id}.length", f"{f.id}.start"}
        for f in inner:
            if f.info["through"] or len(p.of("hole")) == 1:
                words.drawn |= {f"{f.id}.{k}" for k in ("cbore_depth", "depth") if f"{f.id}.{k}" in words.chars}
    marks_and_tags(sh, views, p, words, {**d, "tags": d["tags"] and bool(off or p.of("taper"))})
    if d["iso"]:
        small_iso(page, p, X, Y, Z)
    return s


def flat_page(project, words, pages, flat):
    """The unfolded outline of a bent part, with bend lines."""
    d = project.drawing
    items = []
    for l in flat.loops:
        for s in l:
            items.append(("edge", "line", tuple(map(np.array, s.pts))) if s.kind == "line" else
                         ("edge", "poly", [np.array(q) for q in s.pts]) if s.kind == "poly" else ("edge", "arc", (np.array(s.c), s.r, s.a0, s.a0 + s.sweep())))
    for b in flat.bends:
        items.append(("bend", "line", (np.array(b["a"]), np.array(b["b"]))))
    marks = [defaultdict(list), defaultdict(list)]
    for fid, q in flat.places.items():
        for a in (0, 1):
            marks[a][round(q[a], 3)].append(fid)
    for b in flat.bends:
        for a in (0, 1):
            if abs(b["a"][a] - b["b"][a]) < 1e-6:
                marks[a][round(b["a"][a], 3)] += []
    for a, size in ((0, flat.length), (1, flat.width)):
        marks[a][0.0] += []
        marks[a][round(size, 3)] += []
    room = [9 + max(text_width(number(v), H) for v in m) for m in marks]

    def needs(s):
        return max(flat.length * s, len(marks[0]) * H * 1.75) + room[1] + LANE + 8, max(flat.width * s, len(marks[1]) * H * 1.75) + room[0] + LANE + 8
    paper, s = choose(project, needs)
    page = Page(pages[0].sheet.paper if needs_fit(project, pages[0].sheet.paper, needs, s) else paper, "Flat shape", project)
    pages.append(page)
    sh, v = page.sheet, View(items, X, Y, Z)
    x0, y0, x1, y1 = page.space
    v.s = s
    v.x = x0 + room[1] + LANE + (x1 - x0 - room[1] - LANE - flat.length * s) / 2
    v.y = y0 + room[0] + LANE + (y1 - y0 - room[0] - LANE - flat.width * s) / 2
    v.draw(sh)
    bx0, by0, bx1, by1 = v.box
    sh.text((x0 + 2, y1 - 4), "Flat shape, seen from the side the “up” bends fold towards", 2.6)
    for a, base in ((0, by0), (1, bx0)):
        m = {val: (v.flat((val, 0))[0] if a == 0 else v.flat((0, val))[1], base, list(k)) for val, k in marks[a].items()}
        used = ordinates(sh, m, base, below=a == 0)
        if a == 0:
            across(sh, bx0, bx1, by0 - used - LANE + 1.5, number(flat.length), "", by0 - used - 1)
        else:
            up(sh, by0, by1, bx0 - used - LANE + 3, number(flat.width), "", bx0 - used - 1)
    busy = Busy(sh)
    for fid, q in flat.places.items():
        f = project.part.feature(fid)
        c, r = v.flat(q), footprint(f, X, Y) * s
        if f.kind == "hole":
            centre_mark(sh, c, r)
        tag(sh, fid, c, r, busy, fid)
    for b in flat.bends:
        mid = ((b["a"][0] + b["b"][0]) / 2, (b["a"][1] + b["b"][1]) / 2)
        tag(sh, f"{b['id']} {b['way']} {number(b['angle'], 2)}°", v.flat(mid), .5, busy, b["id"])
    rows = [(fid, (fid, number(q[0]), number(q[1]), words.feature(project.part.feature(fid)))) for fid, q in sorted(flat.places.items())]
    if rows:
        page.y, left = table(page, page.col_x, page.y, page.col - 3, "Openings, on the flat shape", ("No.", "x", "y", "Size"), (9, 14, 14, 50), rows)


def needs_fit(project, paper, needs, s):
    x0, y0, x1, y1 = Page(paper, "", project).space
    w, h = needs(s)
    return w <= x1 - x0 and h <= y1 - y0


def flat_notes(project, flat):
    return [f"Cut to file {file_name(project, 'flat_dxf')}. Full size, millimetres. Bend lines are on their own layer, not for cutting.",
            f"Worked out with K-factor {number(flat.k, 4)}. If the workshop uses another value, it should unfold the STEP file with its own.",
            *flat.second]


def tables(project, words, page, more):
    """Feature tables for the column beside the views. Returns those that did not fit."""
    p, out = project.part, []
    W = page.col - 3
    if project.revisions:
        out.append(("Revisions", ("Rev", "Date", "What changed", "By"), (9, 20, 48, 12), signs.revision_rows(project)))
    turned_ = p.family == "turned"
    bent = p.family == "sheet"
    axis_hole = lambda f: turned_ and f.kind == "hole" and abs(f.axis[0]) > .999 and math.hypot(f.at[1], f.at[2]) < 1e-4
    ring = [f for f in p.features if f.kind in ("hole", "slot", "pocket", "cutout", "boss") and not axis_hole(f)]
    if ring:
        deep = any(abs(f.axis[2]) < .999 for f in ring)
        rows = []
        for f in ring:
            pos = []
            for a, k in enumerate("xyz" if deep or turned_ else "xy"):
                pos.append("–" if abs(f.axis[a]) > .999 else number(f.at[a]) + words.tol(f"{f.id}.{k}"))
                words.drawn.add(f"{f.id}.{k}")
            rows.append((f.id, (f.id, *pos, words.feature(f))))
        n = 3 if deep or turned_ else 2
        out.append(("Holes and openings" + (", y and z from the axis" if turned_ else ", from the lower left corner"), ("No.", *"xyz"[:n], "Size"), (9, *([13] * n), 62 - 10 * (n - 2)), rows))
    for f in p.of("hole"):
        if axis_hole(f):
            out.append(("Bore on the axis", ("No.", "Size"), (9, 78), [(f.id, (f.id, words.feature(f)))]))
    if p.of("bend"):
        rows = [(f.id, (f.id, words.size(f"{f.id}.angle"), words.size(f"{f.id}.radius"), number(f.v["length"]), words.size(f"{f.id}.flange_outside", f.v.get("flange_outside")), f.info.get("way", "–")))
                for f in p.of("bend")]
        out.append(("Bends", ("No.", "Angle", "Inside R", "Length", "Short side", "Fold"), (9, 16, 16, 16, 18, 12), rows))
    radii = defaultdict(list)
    for f in p.features:
        if f.kind == "corner" and f"{f.id}.radius" not in project.tolerances and any(
                q.kind in ("pocket", "cutout") and set(f.faces) <= set(q.info["walls"]) and abs(q.v["corner_radius"] - f.v["radius"]) < 1e-6 for q in p.features):
            words.drawn.add(f"{f.id}.radius")       # its pocket's row already gives the corner radius
            continue
        if f.kind in ("corner", "fillet", "round"):
            radii[(words.size(f"{f.id}.radius"), NAMES[f.kind])].append(f.id)
    rows = [("", (r, len(ids), kind.lower() + ("" if len(ids) == 1 else "s" if kind != "Outside radius" and kind != "Inside radius" else ""), run(ids))) for (r, kind), ids in radii.items()]
    if rows:
        out.append(("Radii", ("Radius", "Count", "Where", "Numbers"), (20, 11, 30, 30), rows))
    rows = [(f.id, (f.id, words.feature(f))) for f in p.features if f.kind in ("taper", "angled_face", "sphere")]
    if rows:
        out.append(("Other faces", ("No.", "Size"), (9, 78), rows))
    left = []
    for t in out:
        if left:
            left.append(t)
            continue
        page.y, over = table(page, page.col_x, page.y, W, *t)
        if over:
            left.append((*t[:3], over))
    return left


def run(ids):
    """H1, H2, H3, H7 -> H1 to H3, H7"""
    n, out = sorted(int(i[1:]) for i in ids), []
    for i in n:
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    c = ids[0][0]
    return ", ".join(f"{c}{a}" if a == b else f"{c}{a}{',' if b == a + 1 else ' to'} {c}{b}" for a, b in out)


def safe_name(project):
    j = project.job
    own = (project.setup or {}).get("naming")
    if own and own != "{part}_{rev}_{what}":
        from .company import file_name as named
        return "".join(c if c.isalnum() or c in "-_" else "_" for c in named(dict(naming=own), j["part_no"], j["revision"], "", j["title"])).strip("_-")[:80] or "part"
    raw = "_".join(x for x in (j["part_no"], j["title"]) if x) or "part"
    return ("".join(c if c.isalnum() or c in "-_" else "_" for c in raw).strip("_")[:60] or "part") + (f"_rev{j['revision']}" if j["revision"] else "")


SUFFIX = {"cut_dxf": "_cut.dxf", "flat_dxf": "_flat.dxf", "step": ".step", "drawing_pdf": "_drawing.pdf", "drawing_dxf": "_drawing.dxf", "3mf": ".3mf", "stl": ".stl",
          "inspection_xlsx": "_inspection.xlsx", "report_pdf": "_check_report.pdf", "setup_pdf": "_setups.pdf", "questions_pdf": "_questions.pdf",
          "mould_step": "_enlarged_for_shrinkage.step"}


def file_name(project, kind):
    return safe_name(project) + SUFFIX[kind]


def circles(p):
    """Holes that share a circle about the axis of a turned part."""
    if p.family != "turned":
        return []
    groups = defaultdict(list)
    for f in p.of("hole"):
        r = math.hypot(f.at[1], f.at[2])
        if abs(f.axis[0]) > .999 and r > 1e-4:
            groups[round(2 * r, 3), round(f.v["diameter"], 4)].append(f)
    out = []
    for (d, _), fs in groups.items():
        if len(fs) > 2:
            t = sorted(math.degrees(math.atan2(f.at[2], f.at[1])) % 360 for f in fs)
            gaps = [(b - a) % 360 for a, b in zip(t, t[1:] + t[:1])]
            even = max(gaps) - min(gaps) < 1e-3
            out.append(f"{run([f.id for f in fs])}: {len(fs)} holes on a Ø{number(d)} circle" + (", equally spaced." if even else "."))
    return out


def all_notes(project, flat=None):
    from . import processes
    from .profile import CannotCut, cut_profile
    p = project.part
    if project.drawing["notes"] is not None:
        return list(project.drawing["notes"])
    out = [f"All sizes in millimetres. Tolerances not shown: ISO 2768-{project.grade}. Do not scale."]
    pack = processes.all().get(project.process)
    k = project.parameters.get("k_factor", {}).get("value", "")
    fill = dict(cut_file=file_name(project, "cut_dxf"), flat_file=file_name(project, "flat_dxf"), step_file=file_name(project, "step"), k_factor=k)
    second, missing = [], {}                        # a note must not point the workshop to a file that cannot be made
    if p.family != "sheet":
        try:
            second = [s + ("" if s.endswith(".") else ".") for s in cut_profile(p, project.threads).second]
        except CannotCut as e:
            missing["{cut_file}"] = f"No cutting file was made. {e}"
    if p.family != "sheet" or flat is None:
        missing["{flat_file}"] = f"No flat shape was made. {project.flat_problem() or ''}".strip()
    for n in pack.notes if pack else []:
        if project.job.get("edges") and n.lower().startswith("break sharp edges"):
            continue                                # said once, in the words that were chosen
        lack = next((why for mark, why in missing.items() if mark in n), None)
        if lack is None:
            out.append(n.format(**fill))
        elif lack not in out:
            out.append(lack)
    if pack and any("{cut_file}" in n for n in pack.notes) or p.family == "plate":
        out += second
    for f in circles(p):
        out.append(f)
    if p.unrecognised:
        out.append(f"{len(p.unrecognised)} curved faces are not dimensioned here. The STEP file governs them.")
    j, lower = project.job, lambda t: t[:1].lower() + t[1:]
    if j.get("edges"):
        out.append(j["edges"].rstrip(".") + ".")
    if j.get("grain"):
        out.append(f"Grain direction: {lower(j['grain'])}.")
    if j.get("build_way"):
        out.append(f"Print direction: {lower(j['build_way'])}.")
    out += [f"Finish {k.split('.')[0] if k.split('.')[0] != 'part' else k.split('.')[1].replace('_', ' ')} by {how}, to the tolerance shown." for k, how in project.finishes()]
    out += [f"{f['label']}: {j[f['id']]}." for f in project.fields if str(j.get(f["id"], "")).strip()]
    if project.datums:
        out.append("Measure from " + ", ".join(f"{d['letter']} ({lower(d['text']) if d['kind'] == 'face' else d['text']})" for d in project.datums) + ".")
    if project.fixes:
        out.append("Changed from the designer's CAD file: " + "; ".join(lower(f["title"]) for f in project.fixes if f["title"]) + ". The STEP file sent with this drawing has the changes in it.")
    out += list((project.setup or {}).get("notes", ()))
    if project.job["note"]:
        out += [t.strip() for t in project.job["note"].splitlines() if t.strip()]
    return [n for n in out if n]


__all__ = ["build", "Drawing", "file_name", "safe_name"]
