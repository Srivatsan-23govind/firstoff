"""The check report: what was checked, against which limit, how it came out, and what nobody has checked."""
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table, TableStyle

from .. import APP_NAME, __version__
from . import pdfread
from .dims import number
from .rules import WORDS
from .sheet import font
from .views import extents, iso_frame, project as view_lines

INK, GREY, RULE, SIGNAL = "#17181A", "#5C5F62", "#C9CBCB", "#C23A07"         # orange only for what is left to do, as in the window
COLOUR = {"PASS": INK, "CONFIRMED": INK, "FAIL": SIGNAL, "ADVICE": INK, "OPEN": SIGNAL, "NONE": GREY}
VERDICT = {"COMPLIES": ("Complies", INK), "DOES NOT COMPLY": ("Does not comply", SIGNAL), "NOT FULLY CHECKED": ("Not fully checked", SIGNAL),
           "NO RULES": ("No rules set", GREY), "NOTHING TO CHECK": ("Nothing to check", GREY)}
X, Y, Z = np.eye(3)
MM = 72 / 25.4


def unit_of(rule):
    """Unit of what a rule measures, where that is plain from the name."""
    m = rule.measure.strip()
    if "angle" in m or "draft" in m:
        return "°"
    if m in ("volume",):
        return " mm³"
    if m == "mass":
        return " kg"
    words = {"diameter", "depth", "length", "width", "height", "thickness", "min_wall", "radius", "flange", "flange_outside", "longest", "middle_size", "shortest",
             "largest_diameter", "flat_length", "flat_width", "pitch", "hole_distance", "edge_distance", "edge_to_centre", "bend_distance", "corner_radius",
             "cbore_diameter", "cbore_depth", "csk_diameter", "tightest_tolerance"}
    return " mm" if m in words else ""


def shown(v, unit=""):
    if v is None:
        return "–"
    if isinstance(v, bool) or str(v) in ("True", "False"):
        return "Yes" if str(v) == "True" else "No"
    return str(v) if isinstance(v, str) else number(float(v)) + unit


def counted(rule):
    return rule.measure.strip().startswith("count(") or rule.measure.strip() in ("closed_cavities", "odd_edges", "undercuts")


def measured_text(rule, item):
    if counted(rule) and item.measured is not None:
        return f"{number(float(item.measured))} found" if item.measured else "none found"
    return shown(item.measured, unit_of(rule))


def limit_text(rule, item, parameters=None):
    u = unit_of(rule)
    if rule.kind == "confirm":
        return "Signed for by a person"
    if item is None:
        return "–"
    if item.limit is None:
        name = next((v["label"] for k, v in (parameters or {}).items() if k == str(rule.limit).strip()), None)
        return {">=": "at least ", "<=": "at most "}.get(rule.op, "") + name[0].lower() + name[1:] if name else rule.words()
    if counted(rule) and item.limit == 0 and rule.op in ("=", "<="):
        return "none"
    if isinstance(item.limit, (str, bool)):
        return shown(item.limit)
    return {">=": "at least ", "<=": "at most ", "=": "", "between": "", "is": ""}[rule.op] + shown(item.limit, u) + (f" to {shown(item.upper, u)}" if rule.op == "between" else "")


def result_words(rule, item):
    """One line that says what was found and what was wanted."""
    got, u = shown(item.measured, unit_of(rule)), unit_of(rule)
    if isinstance(item.measured, (str, bool)) or isinstance(item.limit, (str, bool)):
        return got if item.status == "PASS" else f"{got}, and {shown(item.limit, u).lower() if isinstance(item.limit, bool) else shown(item.limit, u)} is needed"
    return f"{got} measured, {limit_text(rule, item)} needed"


def where_text(result, most=14, project=None):
    """Which features the result is about: the ones that failed, or how many passed."""
    if project and result.rule.measure.strip() == "tightest_tolerance" and result.status in ("FAIL", "ADVICE"):
        tight = [k for k, half in project.held() if half < result.worst.limit]
        return ", ".join(dict.fromkeys(k.split(".")[0] if k.split(".")[0] != "part" else k.split(".")[1].replace("_", " ") for k in tight)) or "–"
    bad = [i for i in result.items if i.status == result.status and i.feature]
    if result.status in ("FAIL", "ADVICE", "OPEN") and bad:
        ids = [i.feature.id for i in bad]
        return ", ".join(ids[:most]) + (f" and {len(ids) - most} more" if len(ids) > most else "")
    n = len([i for i in result.items if i.feature])
    return f"{n} checked" if n else "Whole part" if result.items else "–"


class Picture(Flowable):
    """The part drawn from a corner."""
    def __init__(self, part, w, h):
        super().__init__()
        self.width, self.height, self.part = w, h, part

    def draw(self):
        right, look = iso_frame(X, Y, Z)
        lines = view_lines(self.part.solid, right, look, False, max(self.part.length, self.part.width, self.part.height))
        lo, hi = extents(lines)
        s = min(self.width / (hi - lo)[0], self.height / (hi - lo)[1])
        at = lambda p: ((self.width - (hi - lo)[0] * s) / 2 + s * (p[0] - lo[0]), (self.height - (hi - lo)[1] * s) / 2 + s * (p[1] - lo[1]))
        c = self.canv
        c.setStrokeColor(HexColor(INK))
        c.setLineCap(1)
        for pen, kind, d in lines:
            c.setLineWidth(1.0 if pen == "edge" else .4)
            p = c.beginPath()
            if kind == "arc":
                (x, y), r = at(d[0]), d[1] * s
                p.arc(x - r, y - r, x + r, y + r, d[2], (d[3] - d[2]) % 360 or 360)
            else:
                p.moveTo(*at(d[0]))
                for q in d[1:]:
                    p.lineTo(*at(q))
            c.drawPath(p)


def make(project, path, ev, release, mark=""):
    name, _, cap = font()
    body = lambda size=8.6, color=INK, **k: ParagraphStyle(f"s{size}{color}{k}", fontName=name, fontSize=size, leading=size * 1.35, textColor=HexColor(color), **k)
    n, small, h2 = body(), body(7.6, GREY), body(12.5, INK, spaceBefore=12, spaceAfter=4)
    P = lambda t, s=n: Paragraph(escape(str(t)), s)
    p, j, W = project.part, project.job, A4[0] - 36 * MM
    word, colour = VERDICT[ev.verdict]
    out = []

    facts = [("Part number", j["part_no"]), ("Revision", j["revision"]), ("Process", project_process(project)), ("Material", project.material["name"] if project.material else ""),
             ("Overall size", " × ".join(number(v) for v in (p.length, p.width, p.height)) + " mm"), ("CAD file", Path(project.step).name if project.step else p.name),
             ("CAD fingerprint", (project.step_print or "")[:24]), ("Checked", release.when)]
    if project.approval.get("by"):
        facts.append(("Approved by", f"{project.approval['by']}, {project.approval.get('on', '')}"))
    if project.setup and project.setup.get("version"):
        facts.append(("Limits from", f"{project.setup['name'] or 'Company setup'}, version {project.setup['version']}" + (f", for {project.supplier}" if project.supplier else "")))
    facts = Table([[P(k, small), P(v or "–")] for k, v in facts], colWidths=[30 * MM, W - 30 * MM - 62 * MM], style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)])
    out.append(P(j["title"] or p.name, body(19)))
    out.append(Spacer(1, 5))
    out.append(Table([[facts, Picture(p, 60 * MM, 42 * MM)]], colWidths=[W - 62 * MM, 62 * MM], style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    out.append(Spacer(1, 6))
    counts = [(ev.count(s), w) for s, w in (("FAIL", "failed"), ("ADVICE", "advice"), ("OPEN", "not checked"), ("PASS", "passed"), ("CONFIRMED", "signed off"), ("NONE", "nothing to check"))]
    big = ParagraphStyle("v", fontName=name, fontSize=15, leading=19, textColor=HexColor(colour))
    out.append(Table([[Paragraph(word, big), Paragraph(", ".join(f"{c} {w}" for c, w in counts if c) or "No rules or sizes were set for this part.", ParagraphStyle("c", parent=big, fontSize=9, leading=12, textColor=HexColor(INK)))]],
                     colWidths=[W * .42, W * .58], style=[("LINEABOVE", (0, 0), (-1, 0), .9, HexColor(INK)), ("LINEBELOW", (0, 0), (-1, 0), .9, HexColor(INK)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (0, 0), 0), ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    if mark:
        out += [Spacer(1, 4), P(mark, body(9, SIGNAL))]

    grid = [("FONT", (0, 0), (-1, -1), name, 8), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, 0), .9, HexColor(INK)), ("LINEBELOW", (0, 1), (-1, -1), .3, HexColor(RULE)),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]

    def table(head, widths, rows):
        total = sum(widths)
        return Table([[P(h, small) for h in head]] + rows, colWidths=[w / total * W for w in widths], repeatRows=1, style=TableStyle(grid))
    status = lambda s: P(WORDS[s], body(8.6, COLOUR[s]))

    if project.fixes:
        out.append(P("Changed from the CAD file", h2))
        out.append(P("These changes were made to a copy. Each was proved by subtracting one body from the other: nothing moved outside the place named. The CAD file itself was not touched.", small))
        out.append(table(("Change", "Metal added or removed", "Furthest any surface moved"), (90, 40, 44), [[P(f["title"] or f["step"]["kind"]), P(f"{f['volume']:+.3f} mm³"), P(f"{number(f['moved'])} mm")] for f in project.fixes]))
    health = project.health
    found = health.about(project.body) if health else []
    if found or health and health.unit != "mm":
        out.append(P("How the file came through", h2))
        if health.unit != "mm":
            out.append(P(f"The file was drawn in {health.unit}. All sizes here are millimetres."))
        out += [P("• " + f.text) for f in found]
    if ev.rules:
        out.append(P("Rules", h2))
        rank = {"FAIL": 0, "OPEN": 1, "ADVICE": 2, "CONFIRMED": 3, "PASS": 4, "NONE": 5}
        rows = []
        for r in sorted(ev.rules, key=lambda r: rank[r.status]):
            w = r.worst
            why = [escape(r.rule.title)]
            if r.rule.source:
                why.append(f'<font size="6.8" color="#5C5F62">{escape(r.rule.source)}</font>')
            if r.status in ("FAIL", "ADVICE") and r.rule.help:
                why.append(f'<font size="7.4">{escape(r.rule.help)}</font>')
            if r.rule.measure.strip() == "tightest_tolerance" and project.finishes():
                why.append(f'<font size="7.4">{escape("Finished separately: " + ", ".join(f"{k.split(chr(46))[0]} by {how}" for k, how in project.finishes()) + ".")}</font>')
            if r.status in ("FAIL", "ADVICE", "OPEN") and f"left:{r.rule.id}" in project.answers:
                why.append('<font size="7.4" color="#C23A07">Seen, and left as drawn.</font>')
            if r.status in ("OPEN", "CONFIRMED") and w and w.why:
                why.append(f'<font size="7.4">{escape(w.why)}</font>')
            rows.append([status(r.status), Paragraph("<br/>".join(why), n), P(measured_text(r.rule, w) if w else "–"), P(limit_text(r.rule, w, project.parameters)), P(where_text(r, project=project))])
        out.append(table(("Result", "Rule and source", "Worst measured", "Limit", "Where"), (21, 76, 24, 28, 25), rows))
        out.append(P("A “should” rule that is not met shows as Advice and does not fail the part.", small))
    if ev.dimensions:
        out.append(P("Sizes asked for", h2))
        out.append(table(("Result", "Size", "Asked for", "Allowed", "Measured in CAD", "Off by"), (19, 66, 24, 28, 28, 22),
                         [[status(d.status), P(d.label), P(number(d.nominal)), P(f"{-d.minus:+g} to {d.plus:+g}".replace("-", "−")), P(shown(d.measured)), P(shown(d.off))] for d in ev.dimensions]))
    if ev.warnings:
        out.append(P("Read these", h2))
        out += [P("• " + w) for w in ev.warnings]

    guess = project.estimates()
    if guess:
        out.append(P("Estimates, not measurements", h2))
        out.append(table(("Expect", "What to do", "Worked out from"), (48, 80, 46), [[P(g.title), P(g.text), P(g.how, small)] for g in guess]))
    out.append(P("How far the measuring can be trusted", h2))
    out.append(P("Key sizes are measured a second time by a different method. Differences should be close to zero.", small))
    out.append(table(("Size", "First", "Second", "Difference", "Two methods"), (36, 26, 26, 24, 66),
                     [[P(c.name), P(number(c.first, 4)), P(number(c.second, 4)), P(f"{abs(c.first - c.second):.5f}", body(8.6, INK if c.ok else COLOUR["FAIL"])), P(c.how, small)] for c in p.crosschecks]))
    known = len(p.faces) - len(p.unrecognised)
    out.append(P(f"{known} of {len(p.faces)} faces of the part were recognised."))
    if release.files:
        rows = []
        for f in release.files:
            lines = [f"{'Matches' if ok else 'DOES NOT MATCH'}: {escape(t)}" for t, ok in f.checks] or [escape(f"Not made. {f.problem}")]
            rows.append([P(Path(f.path).name if f.path else f.name), Paragraph("<br/>".join(lines), body(7.8)), P(f.sha256[:16] or "–", small)])
        out.append(P("Files made, read back from disk and compared", h2))
        out.append(table(("File", "Compared with the CAD", "Fingerprint starts"), (72, 80, 26), rows))
    out.append(KeepTogether([P("What this report does not say", h2), P(
        "It covers the shape of the CAD model against the rules listed above, and nothing else. It does not show that the part is strong enough, safe, or right for its job, "
        "and it does not cover a finished part: use the inspection sheet for that. Results marked Not checked still need a person.")]))

    def page(c, doc):
        c.setFont(name, 7.2)
        c.setFillColor(HexColor(GREY))
        c.drawString(18 * MM, 10 * MM, f"Check report, {j['title']}, revision {j['revision'] or '–'}")
        c.drawRightString(A4[0] - 18 * MM, 10 * MM, f"{APP_NAME} {__version__}, page {doc.page}")
    doc = BaseDocTemplate(str(path), pagesize=A4, leftMargin=18 * MM, rightMargin=18 * MM, topMargin=15 * MM, bottomMargin=17 * MM, title=f"Check report {j['title']}", author=j["drawn_by"] or APP_NAME, initialFontName=name)
    doc.addPageTemplates(PageTemplate(frames=[Frame(doc.leftMargin, doc.bottomMargin, W, A4[1] - 32 * MM, 0, 0, 0, 0)], onPage=page))
    doc.build(out)
    text = pdfread.flat("".join(p.text for p in pdfread.read(path)))
    return [("Verdict and every rule are in it", "".join(word.split()) in text and all("".join(r.rule.title.split()) in text for r in ev.rules))]


def project_process(project):
    from . import processes
    q = processes.all().get(project.process)
    return q.name if q else ""
