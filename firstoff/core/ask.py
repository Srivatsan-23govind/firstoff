"""A short sheet to send back to the designer: what is missing, what cannot be made as drawn, and what is suggested instead."""
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table

from . import fixes, pdfread
from .report import MM, Picture, limit_text, shown, unit_of, where_text
from .sheet import font


def points(project, ev=None):
    """[(question, why, [choices])], what blocks manufacture first."""
    ev, out = ev or project.evaluate(), []
    offers = fixes.offers(project, ev)
    for r in ev.rules:
        if r.status not in ("FAIL", "ADVICE"):
            continue
        w = r.worst
        mine = [o for o in offers if o.rule == r.rule.id]
        choices = [f"{o.title}: {c.label}" + (" (suggested)" if c.suggested and o is mine[0] else "") for o in mine for c in o.choices]
        facts, place = "", where_text(r, project=project)
        if w and w.measured is not None:
            facts = f"{'Found' if r.rule.measure.startswith('count') else 'Measured'} {shown(w.measured, unit_of(r.rule))}, wanted {limit_text(r.rule, w)}" + ("." if place.lower() == "whole part" else f", at {place}.")
        out.append((f"“{r.rule.title}” is not met as drawn.", " ".join(x for x in (facts, mine[0].why if mine else r.rule.help) if x), choices + ([f"Open it to ±{shown(w.limit)}"] if r.rule.measure.strip() == "tightest_tolerance" and w and w.limit else []) + ["Leave it as drawn"]))
    for q in project.questions():
        out.append((q.text, q.why, [o[0] for o in q.options if q.id != "datums"]))
    return out


def make(project, path, ev=None):
    name, _, _ = font()
    S = lambda size, color="#17181A": ParagraphStyle(f"a{size}{color}", fontName=name, fontSize=size, leading=size * 1.4, textColor=HexColor(color))
    P = lambda t, s: Paragraph(escape(str(t)), s)
    ink, grey = HexColor("#17181A"), "#5C5F62"
    j, W, todo = project.job, A4[0] - 40 * MM, points(project, ev)
    none = [("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    about = ", ".join(x for x in (j["part_no"] and f"Part {j['part_no']}", f"revision {j['revision']}" if j["revision"] else "", Path(project.step).name if project.step else "") if x)
    count = f"{len(todo)} point{'s' * (len(todo) != 1)} to settle before this can be made. Tick a box or write the answer, and send it back." if todo else "Nothing is open. It can be made as drawn."
    head = [P(f"Questions about {j['title'] or project.part.name}", S(19)), Spacer(1, 4), P(about, S(9, grey)), Spacer(1, 10), P(count, S(10))]
    out = [Table([[head, Picture(project.part, 58 * MM, 42 * MM)]], colWidths=[W - 60 * MM, 60 * MM], style=none), Spacer(1, 14)]
    for n, (text, why, choices) in enumerate(todo, 1):
        body = [P(text, S(11)), Spacer(1, 2), P(why, S(8.8, grey)), Spacer(1, 5)]
        for c in choices:
            body.append(Table([["", P(c, S(9.4))]], colWidths=[4 * MM, W - 16 * MM], rowHeights=[4 * MM], hAlign="LEFT",
                              style=[("BOX", (0, 0), (0, 0), .7, ink), ("LEFTPADDING", (1, 0), (1, 0), 7), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            body.append(Spacer(1, 3.5))
        body += [Spacer(1, 14), Table([[""]], colWidths=[W - 9 * MM], rowHeights=[8], style=[("LINEABOVE", (0, 0), (-1, 0), .5, HexColor("#C9CBCB"))])]
        out.append(KeepTogether(Table([[P(n, S(11)), body]], colWidths=[9 * MM, W - 9 * MM], style=none)))
    out.append(KeepTogether([Spacer(1, 10), Table([[P("Answered by", S(8.5, grey)), P("Date", S(8.5, grey))]], colWidths=[W * .6, W * .4], rowHeights=[26], style=none + [("LINEABOVE", (0, 0), (-1, 0), .7, ink)])]))

    def page(c, doc):
        c.setFont(name, 7.2)
        c.setFillColor(HexColor(grey))
        c.drawString(20 * MM, 10 * MM, f"Questions, {j['title']}, revision {j['revision'] or '–'}")
        c.drawRightString(A4[0] - 20 * MM, 10 * MM, f"Page {doc.page}")
    doc = BaseDocTemplate(str(path), pagesize=A4, leftMargin=20 * MM, rightMargin=20 * MM, topMargin=18 * MM, bottomMargin=17 * MM, title=f"Questions {j['title']}", initialFontName=name)
    doc.addPageTemplates(PageTemplate(frames=[Frame(doc.leftMargin, doc.bottomMargin, W, A4[1] - 35 * MM, 0, 0, 0, 0)], onPage=page))
    doc.build(out)
    squash = pdfread.flat
    text = squash("".join(p.text for p in pdfread.read(path)))
    return [(f"All {len(todo)} questions are in it", all(squash(t) in text for t, _, _ in todo))]
