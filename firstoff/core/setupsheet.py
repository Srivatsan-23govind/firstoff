"""The set-up sheet: one page for each time the part is clamped, with what it stands on, where the jaws go, and what is cut."""
import numpy as np

from . import drawing, hold, pdfread, sheet
from .dims import number
from .drawing import Page, View, Words, fit, title_block, wrap
from .views import project as view_lines


def hatch(s, x0, y0, x1, y1, pitch=2.4):
    """45 degree lines inside a block: something that holds the part, not the part."""
    k = x0 - (y1 - y0)
    while k < x1:
        a, b = max(k, x0), min(k + (y1 - y0), x1)
        if b > a:
            s.line((a, y0 + a - k), (b, y0 + b - k), "hatch")
        k += pitch
    s.rect(x0, y0, x1 - x0, y1 - y0, "dim")


def pages(project):
    plan, p, out = project.plan(), project.part, []
    size = max(p.length, p.width, p.height)
    allow, under = hold.par(project, "stock_allowance", 3.0), hold.par(project, "grip_stock", 4.0)
    for st in plan.setups:
        page = Page("A4", f"Set-up {st.n}", project)
        s, d, g = page.sheet, np.array(st.way, float), st.grip
        if g.kind == "vice":
            jaw = p.faces[g.faces[0]].n
        else:
            box = np.array([(x, y, z) for x in (p.lo[0], p.hi[0]) for y in (p.lo[1], p.hi[1]) for z in (p.lo[2], p.hi[2])])
            ways = [a for a in np.eye(3) if abs(np.dot(a, d)) < 1e-6]
            jaw = min(ways, key=lambda a: np.ptp(box @ a)) if ways else np.cross(d, (1, 0, 0) if abs(d[0]) < .9 else (0, 1, 0))
        jaw = jaw / np.linalg.norm(jaw)
        side = np.cross(jaw, d)                                     # looking along this: jaws left and right, spindle above
        front = View(view_lines(p.solid, jaw, side, True, size), jaw, d, side)
        top = View(view_lines(p.solid, jaw, d, False, size), jaw, np.cross(d, jaw), d)
        x0, y0, x1, y1 = page.space
        raw = g.kind == "stock"
        pad, block = (allow, under) if raw else (0, 0)
        w = (front.hi - front.lo)[0] + 2 * pad
        h1, h2 = (front.hi - front.lo)[1] + pad + block, (top.hi - top.lo)[1] + 2 * pad
        k = min((x1 - x0 - 46) / w, (y1 - y0 - 52) / (h1 + h2))
        k = min(k, 4)
        cx, half = (x0 + x1) / 2, w * k / 2
        left, right, s.jaws = -half, half, None                     # where the jaws close, from the middle
        if g.kind == "vice":
            mid = (front.lo[0] + front.hi[0]) / 2
            left, right = sorted(k * (float(np.dot(p.faces[i].spot(), jaw)) - mid) for i in g.faces)
            s.jaws = bool(abs((right - left) / k - g.across) < 1e-4)      # the picture has to show the distance the words give
        for v in (front, top):
            v.s = k
            v.x = cx - k * (v.lo[0] + v.hi[0]) / 2
        foot = y0 + 12
        front.y = foot + k * block - k * front.lo[1]
        base = foot + k * h1 + 20
        top.y = base + k * pad - k * top.lo[1]
        front.draw(s)
        top.draw(s)
        if raw:                                                     # the bar it starts from
            s.rect(cx - half, foot, 2 * half, k * h1, "centre")
            s.rect(cx - half, base, 2 * half, k * h2, "centre")
        if g.kind in ("vice", "stock"):
            tall = max(k * (block if raw else g.height or 0), 2.0)
            for at, sign in ((left, -1), (right, 1)):
                a, b = sorted((cx + at, cx + at + sign * 13))
                hatch(s, a, foot - 6, b, foot + tall)
                clear = max(half, sign * at)                          # seen from above, part of a jaw can be under the part
                seen = sorted((cx + sign * clear, cx + at + sign * 13))
                if sign * (at + sign * 13) > clear:
                    hatch(s, seen[0], base, seen[1], base + k * h2)
                if clear > sign * at + .5:
                    e = cx + sign * min(clear, sign * at + 13)
                    for q0, q1 in (((cx + at, base), (cx + at, base + k * h2)), ((e, base), (e, base + k * h2)), ((cx + at, base), (e, base)), ((cx + at, base + k * h2), (e, base + k * h2))):
                        s.line(q0, q1, "hidden")
            gap = min(2.0, (right - left) / 6)
            s.rect(cx + left + gap, foot - 4, right - left - 2 * gap, 4, "dim")             # parallels under it
        elif g.kind == "chuck":
            for sign in (-1, 1):
                a, b = sorted((cx + sign * half, cx + sign * (half + 11)))
                hatch(s, a, foot, b, foot + min(12, k * h1 / 2))
        else:
            s.rect(cx - half - 8, foot - 5, 2 * half + 16, 5, "dim")
        ty = foot + k * h1
        s.line((cx, ty + 13), (cx, ty + 4), "tag")
        s.arrow((cx, ty + 4), -90, pen="tag")
        s.text((cx + 2.5, ty + 8), "Spindle", 2.2, pen="tag")
        n = len(plan.setups)
        s.text((x0 + 2, y1 - 4), f"Set-up {st.n} of {'at least ' if n > 1 else ''}{n}. {st.title}", 3.2)
        s.text((x0 + 2, y1 - 8.5), "Upper view: seen from the spindle. Lower view: seen along the jaws.", 1.9)

        def para(title, lines):
            s.text((page.col_x, page.y - 3), title, 2.4)
            page.y -= 7.5
            for t in lines:
                for row in wrap(t, 2.1, page.col - 4):
                    s.text((page.col_x, page.y), row, 2.1)
                    page.y -= 3.5
                page.y -= .8
            page.y -= 2.5
        para("Hold it", [g.text, *(f"Or: {o[0].lower()}{o[1:]}" for o in g.options)])
        if st.n == 1:
            para("Bar to start from", [(" × ".join(number(v, 1) for v in plan.stock) if len(plan.stock) == 3 else f"Ø{number(plan.stock[0], 1)} × {number(plan.stock[1], 1)}") + " mm, or the next size up"])
        if st.notes:
            para("Watch for", st.notes)
        ds = project.datums or [vars(d) for d in plan.datums]
        if ds and page.room() > 24:
            para("Measure from", [f"{d['letter']}: {d['text']}" for d in ds])
        if st.features and page.room() > 24:
            rows = [f"{i}  {Words(project).feature(f)}" for i in st.features if (f := p.feature(i))]
            most = max(2, int((page.room() - 12) / 5.2))
            para("Finished here", rows if len(rows) <= most else rows[:most - 1] + [f"and {len(rows) - most + 1} more, on the drawing"])
        elif not st.features and page.room() > 15:
            para("Finished here", ["The face towards the spindle" + (", and the sides" if len(st.faces) > 1 else "")])
        near = [f"{c.feature}: {c.text}" for c in plan.cutters if c.feature in st.features]
        if near and page.room() > 22:
            para("Cutters", near[:max(1, int((page.room() - 12) / 12))])
        out.append(page)
    for i, page in enumerate(out, 1):
        title_block(page, i, len(out), "As shown")
        s = page.sheet
        s.line((page.left, page.bottom + drawing.STRIP), (page.right - page.block, page.bottom + drawing.STRIP), "table")
        y = page.bottom + drawing.STRIP - 5
        for t in ("The fewest set-ups the shape allows.", "The workshop decides how it is really made."):
            for row in wrap(t, 1.9, page.right - page.block - page.left - 6):
                s.text((page.left + 2.5, y), *fit(row, 1.9, page.right - page.block - page.left - 5))
                y -= 3.2
    return [q.sheet for q in out]


def make(project, path):
    if not project.plan().setups:
        raise ValueError("No face can be reached by a straight cutter, so there is no set-up to draw.")
    sheets = pages(project)
    sheet.to_pdf(sheets, path, f"Set-up sheet {project.job['title']}", project.job["drawn_by"])
    flat = pdfread.flat
    read = [flat(p.text) for p in pdfread.read(path)]
    whole = len(read) == len(sheets) and all(flat(i.text) in t for s, t in zip(sheets, read) for i in s.items if i.kind == "text")
    plan = project.plan()
    by_face = any(st.faces for st in plan.setups)
    covered = not by_face or len({i for st in plan.setups for i in st.faces}) + len(plan.unreachable) >= len(project.part.faces)
    return [(f"{len(sheets)} set-up{'s' * (len(sheets) != 1)}, every word reads back", whole), ("Every face is cut in one of them or listed as out of reach", covered),
            ("The jaws are drawn where the words say", all(getattr(s, "jaws", None) is not False for s in sheets)), ("No text overlaps", not any(sheet.collisions(s) for s in sheets))]
