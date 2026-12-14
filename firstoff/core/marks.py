"""Datum letters, geometrical tolerances and the revision table on a drawing."""
import math

import numpy as np
from shapely.geometry import LineString, Polygon

from .dims import number

KINDS = {"position": "Position", "flatness": "Flatness", "perpendicularity": "Square to", "parallelism": "Parallel to", "runout": "Runout"}


def symbol(sheet, kind, x, y, h=2.6, pen="dim"):
    """The ISO 1101 symbol, drawn, centred on x, y."""
    r = h / 2
    if kind == "position":
        sheet.arc((x, y), r * .62, pen=pen)
        sheet.line((x - r, y), (x + r, y), pen)
        sheet.line((x, y - r), (x, y + r), pen)
    elif kind == "flatness":
        sheet.poly([(x - r * 1.1, y - r * .6), (x + r * .5, y - r * .6), (x + r * 1.1, y + r * .6), (x - r * .5, y + r * .6), (x - r * 1.1, y - r * .6)], pen)
    elif kind == "perpendicularity":
        sheet.line((x - r, y - r * .8), (x + r, y - r * .8), pen)
        sheet.line((x, y - r * .8), (x, y + r), pen)
    elif kind == "parallelism":
        for d in (-.4, .4):
            sheet.line((x + d * r - r * .4, y - r), (x + d * r + r * .4, y + r), pen)
    elif kind == "runout":
        sheet.line((x - r * .8, y - r), (x + r * .8, y + r), pen)
        sheet.arrow((x + r * .8, y + r), 51, 1.1, pen)


def listed(ids):
    from .drawing import run
    by = {}
    for i in ids:
        by.setdefault(i[0], []).append(i)
    return ", ".join(run(v) for v in by.values())


def words(g):
    """One tolerance in plain words, for lists and notes."""
    who = listed(g.get("features") or []) or "datum face A"
    base = " ".join(g.get("datums") or ())
    return f"{KINDS[g['kind']]} {'Ø' if g['kind'] == 'position' else ''}{number(g['value'])}" + (f" from {base}" if base else "") + f", {who}"


def frames(page, project):
    """Tolerance frames for the column beside the views. Returns the ones that did not fit, as plain notes."""
    from .sheet import text_width
    s, left = page.sheet, []
    if not project.geometry:
        return left
    if page.room() < 14:
        return [words(g) for g in project.geometry]
    s.text((page.col_x, page.y - 3), "Geometrical tolerances", 2.4)
    page.y -= 6.5
    for g in project.geometry:
        if page.room() < 7:
            left.append(words(g))
            continue
        x, y, h = page.col_x, page.y - 5.2, 5.2
        for c in [None, ("Ø" if g["kind"] == "position" else "") + number(g["value"]), *(g.get("datums") or ())]:
            w = 7 if c is None else max(5.2, text_width(c, 2.4) + 2.6)
            s.rect(x, y, w, h, "dim")
            if c is None:
                symbol(s, g["kind"], x + w / 2, y + h / 2)
            else:
                s.text((x + w / 2, y + 1.4), c, 2.4, "c")
            x += w
        s.text((x + 2.5, y + 1.5), listed(g.get("features") or []) or "datum face A", 2.1)
        page.y -= h + 2
    page.y -= 2.5
    return left


def datum_marks(sheet, project, views, busy):
    """A triangle on each datum with its letter in a box, in a view where the face shows as a line. Returns the letters drawn."""
    part, drawn = project.part, set()
    for d in project.datums:
        n, best = np.array(d["normal"], float), None
        if d["kind"] == "face" and d["face"] is not None:
            f = face_now(part, d)
            if f is None:
                continue
            pts = np.concatenate([np.array([e.a, e.b]) for e in f.edges])
            for v in views:
                if abs(np.dot(n, v.n)) > 1e-3:
                    continue
                q = np.array([v.at(p) for p in pts])
                out = np.array((np.dot(n, v.u), np.dot(n, v.v)))
                t = q @ np.array((-out[1], out[0]))
                a, b = q[t.argmin()], q[t.argmax()]
                for where in (.5, .3, .7, .15, .85):
                    for far in (6, 10, 14.5, 19, 25, 32):
                        best = place(a + (b - a) * where, out, far, busy, best, where)
        elif d["kind"] == "hole":
            f = part.feature(d["feature"])
            v = next((v for v in views if f and abs(np.dot(f.axis, v.n)) > .999), None)
            if v:
                c, r = np.array(v.at(f.at)), f.v["diameter"] / 2 * v.s
                for deg in range(0, 360, 30):
                    out = np.array((math.cos(math.radians(deg)), math.sin(math.radians(deg))))
                    for far in (5, 9, 13):
                        best = place(c + r * out, out, far, busy, best, .5)
        elif d["kind"] == "axis":
            lo, hi = np.array(views[0].box[:2]), np.array(views[0].box[2:])
            for far in (8, 12, 17):
                best = place(np.array((lo[0], (lo[1] + hi[1]) / 2)), np.array((-1.0, 0)), far, busy, best, .5)
        if best is None:
            continue
        _, p, out, far = best
        along, c = np.array((-out[1], out[0])), p + out * far
        sheet.poly([tuple(p), tuple(p + out * 2.2 + along * 1.4), tuple(p + out * 2.2 - along * 1.4), tuple(p)], "tag", fill="#111614")
        sheet.line(tuple(p + out * 2.2), tuple(c - out * 2.2), "tag")
        sheet.rect(c[0] - 2.2, c[1] - 2.2, 4.4, 4.4, "tag")
        sheet.text((c[0], c[1] - 1.25), d["letter"], 2.5, "c", pen="tag")
        busy.add(square_at(c, 2.6))
        drawn.add(d["letter"])
    return drawn


def face_now(part, d):
    """The datum's face on the part as it is now. Face numbers change when the part is repaired, so go by where it is."""
    n, at = np.array(d["normal"], float), np.array(d["at"], float)
    best = [f for f in part.faces if f.kind == "plane" and f.edges and np.dot(f.n, n) > 1 - 1e-5 and abs(np.dot(f.edges[0].mid - at, n)) < .01]
    return max(best, key=lambda f: f.area, default=None)


def square_at(c, r):
    return Polygon([(c[0] - r, c[1] - r), (c[0] + r, c[1] - r), (c[0] + r, c[1] + r), (c[0] - r, c[1] + r)])


def place(p, out, far, busy, best, where):
    c = p + out * far
    box, stem = square_at(c, 2.8), LineString([tuple(p + out * .3), tuple(c)])
    hit = sum(box.intersection(b).area * 20 if isinstance(b, Polygon) else box.intersection(b).length * 3 for b in busy.near(box))
    hit += sum(stem.intersection(b).length * 8 for b in busy.near(stem) if isinstance(b, Polygon))
    cost = hit + far * .12 + abs(where - .5)
    return (cost, p, out, far) if best is None or cost < best[0] else best


def revision_rows(project):
    return [("", (r["rev"], r["date"], r["text"], r.get("by", ""))) for r in project.revisions]
