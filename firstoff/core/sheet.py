"""A drawing sheet as plain lines, arcs and text in millimetres. The screen, the PDF and the DXF all come from this one
description, so they always show the same thing."""
import base64
import io
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

PAPER = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594)}
INK, SIGNAL = "#111614", "#D33F08"
COLOURED = {"BEND": 5, "TAG": 5, "MARK": 30}       # layer colours in a DXF, where the line pattern alone is hard to see
# width in mm, dash pattern in mm, colour. Widths follow the ISO 128 thick and thin pair.
PENS = {"edge": (.5, None, INK), "smooth": (.18, None, INK), "hidden": (.25, (2.4, 1.0), INK), "centre": (.18, (6, 1.2, .8, 1.2), INK),
        "dim": (.18, None, INK), "border": (.7, None, INK), "table": (.18, None, INK), "bend": (.25, (6, 1.2, .8, 1.2, .8, 1.2), INK),
        "hatch": (.13, None, INK), "tag": (.18, None, INK), "mark": (.18, None, SIGNAL), "dark": (.0, None, INK)}
FONTS = [("Firstoff", "bahnschrift.ttf", "Bahnschrift"), ("Firstoff", "segoeui.ttf", "Segoe UI"), ("Firstoff", "arial.ttf", "Arial")]


@lru_cache
def font():
    """(name for PDF, family for the screen and DXF, capital height as a share of size)"""
    for name, file, family in FONTS:
        p = Path("C:/Windows/Fonts") / file
        if p.exists():
            t = TTFont(name, str(p))
            pdfmetrics.registerFont(t)
            return name, family, (t.face.capHeight or 700) / 1000
    return "Helvetica", "Arial", .718


def text_width(s, h):
    name, _, cap = font()
    return pdfmetrics.stringWidth(s, name, h / cap)


@dataclass
class Item:
    kind: str                   # line, arc, poly, text
    pen: str
    pts: list = field(default_factory=list)
    c: tuple = None
    r: float = 0
    a0: float = 0
    a1: float = 360
    fill: str = None
    text: str = ""
    h: float = 2.5              # capital height, mm
    align: str = "l"
    rot: float = 0
    key: str = ""               # the dimension or feature this shows, so a click can find it


class Sheet:
    def __init__(self, paper, name=""):
        self.paper, self.name = paper, name
        self.w, self.h = PAPER[paper]
        self.items = []

    def line(self, a, b, pen="edge", key=""):
        self.items.append(Item("line", pen, [tuple(map(float, a)), tuple(map(float, b))], key=key))

    def poly(self, pts, pen="edge", fill=None, key=""):
        self.items.append(Item("poly", pen, [tuple(map(float, p)) for p in pts], fill=fill, key=key))

    def arc(self, c, r, a0=0, a1=360, pen="edge", key="", fill=None):
        self.items.append(Item("arc", pen, c=tuple(map(float, c)), r=float(r), a0=float(a0), a1=float(a1), key=key, fill=fill))

    def rect(self, x, y, w, h, pen="table", fill=None):
        self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], pen, fill)

    def text(self, at, s, h=2.5, align="l", rot=0, key="", pen="dim"):
        """at is the foot of the text: left, centre or right end of its base line."""
        self.items.append(Item("text", pen, [tuple(map(float, at))], text=str(s), h=h, align=align, rot=rot, key=key))

    def image(self, at, w, h, png):
        """A picture (PNG as base64 text) inside a box, lower left corner at at."""
        self.items.append(Item("image", "dim", [tuple(map(float, at))], r=float(w), h=float(h), fill=png))

    def arrow(self, tip, way, size=2.2, pen="dim"):
        """Filled arrow head with its point at tip, pointing along way (degrees)."""
        a = math.radians(way)
        back = (tip[0] - size * math.cos(a), tip[1] - size * math.sin(a))
        n = (-math.sin(a) * size * .16, math.cos(a) * size * .16)
        self.items.append(Item("poly", pen, [tip, (back[0] + n[0], back[1] + n[1]), (back[0] - n[0], back[1] - n[1]), tip], fill=PENS[pen][2]))


def text_box(i, pad=0.0):
    """Corners of the space a piece of text takes up."""
    w = text_width(i.text, i.h)
    x0 = {"l": 0, "c": -w / 2, "r": -w}[i.align]
    c, s = math.cos(math.radians(i.rot)), math.sin(math.radians(i.rot))
    x, y = i.pts[0]
    return [(x + a * c - b * s, y + a * s + b * c) for a, b in
            ((x0 - pad, -.28 * i.h - pad), (x0 + w + pad, -.28 * i.h - pad), (x0 + w + pad, i.h + pad), (x0 - pad, i.h + pad))]


def collisions(sheet):
    """Pairs of texts that overlap, and texts that run off the sheet. A good sheet has none."""
    from shapely.geometry import Polygon
    from shapely.strtree import STRtree
    texts = [i for i in sheet.items if i.kind == "text" and i.text.strip()]
    boxes = [Polygon(text_box(i)) for i in texts]
    out = [(i.text, "off the sheet") for i, b in zip(texts, boxes) if b.bounds[0] < 0 or b.bounds[1] < 0 or b.bounds[2] > sheet.w or b.bounds[3] > sheet.h]
    tree = STRtree(boxes)
    for a, b in enumerate(boxes):
        for c in tree.query(b):
            if c > a and b.intersection(boxes[c]).area > .02:
                out.append((texts[a].text, texts[c].text))
    return out


# ---------- PDF ----------
def to_pdf(sheets, path, title="", author=""):
    name, _, cap = font()
    mm = 72 / 25.4
    cv = canvas.Canvas(str(path), pageCompression=1, initialFontName=name)
    cv.setTitle(title)
    cv.setAuthor(author or "Firstoff")
    for s in sheets:
        cv.setPageSize((s.w * mm, s.h * mm))
        cv.scale(mm, mm)
        cv.setLineCap(1)
        cv.setLineJoin(1)
        for i in s.items:
            w, dash, col = PENS[i.pen]
            if i.kind == "image":
                cv.drawImage(ImageReader(io.BytesIO(base64.b64decode(i.fill))), *i.pts[0], i.r, i.h, mask="auto", preserveAspectRatio=True, anchor="sw")
                continue
            if i.kind == "text":
                cv.saveState()
                cv.setFillColor(HexColor(col))
                cv.translate(*i.pts[0])
                cv.rotate(i.rot)
                cv.setFont(name, i.h / cap)
                {"l": cv.drawString, "c": cv.drawCentredString, "r": cv.drawRightString}[i.align](0, 0, i.text)
                cv.restoreState()
                continue
            cv.setStrokeColor(HexColor(col))
            cv.setLineWidth(w)
            cv.setDash(*((list(dash), 0) if dash else ([], 0)))
            if i.fill:
                cv.setFillColor(HexColor(i.fill))
            if i.kind == "arc":
                if (i.a1 - i.a0) % 360 < 1e-9:
                    cv.circle(*i.c, i.r, stroke=w > 0, fill=bool(i.fill))
                else:
                    p = cv.beginPath()
                    p.arc(i.c[0] - i.r, i.c[1] - i.r, i.c[0] + i.r, i.c[1] + i.r, i.a0, (i.a1 - i.a0) % 360)
                    cv.drawPath(p, stroke=1, fill=0)
                continue
            p = cv.beginPath()
            p.moveTo(*i.pts[0])
            for q in i.pts[1:]:
                p.lineTo(*q)
            if i.pts[0] == i.pts[-1] and len(i.pts) > 2:
                p.close()
            cv.drawPath(p, stroke=w > 0, fill=bool(i.fill))
        cv.showPage()
    cv.save()


# ---------- DXF of the drawing ----------
def to_dxf(sheets, path):
    import ezdxf
    from ezdxf.enums import TextEntityAlignment as A
    doc = ezdxf.new("R2007", setup=False)
    doc.header["$INSUNITS"] = 4
    _, family, _ = font()
    doc.styles.add("FIRSTOFF", font={"Bahnschrift": "bahnschrift.ttf", "Segoe UI": "segoeui.ttf"}.get(family, "arial.ttf"))
    for pen, (w, dash, col) in PENS.items():
        if dash:
            doc.linetypes.add(f"PP_{pen.upper()}", [sum(dash), *(d if k % 2 == 0 else -d for k, d in enumerate(dash))])
        layer = doc.layers.add(pen.upper(), color=COLOURED.get(pen.upper(), 7), linetype=f"PP_{pen.upper()}" if dash else "CONTINUOUS")
        layer.dxf.lineweight = min((0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70), key=lambda x: abs(x - w * 100))
    m, x0 = doc.modelspace(), 0.0
    for s in sheets:
        at = lambda p, x0=x0: (p[0] + x0, p[1])
        for i in s.items:
            if i.kind == "image":
                continue                                    # a DXF cannot carry a picture inside itself
            a = {"layer": i.pen.upper()}
            if i.kind == "line":
                m.add_line(at(i.pts[0]), at(i.pts[1]), a)
            elif i.kind == "arc":
                if (i.a1 - i.a0) % 360 < 1e-9:
                    m.add_circle(at(i.c), i.r, a)
                else:
                    m.add_arc(at(i.c), i.r, i.a0, i.a1, dxfattribs=a)
            elif i.kind == "poly":
                if i.fill and len(i.pts) == 4:
                    m.add_solid([at(i.pts[0]), at(i.pts[1]), at(i.pts[2])], a)
                elif PENS[i.pen][0] > 0:
                    m.add_lwpolyline([at(p) for p in i.pts], dxfattribs=a)
            elif i.text.strip():
                m.add_text(i.text, height=i.h, rotation=i.rot, dxfattribs={**a, "style": "FIRSTOFF"}).set_placement(
                    at(i.pts[0]), align={"l": A.LEFT, "c": A.CENTER, "r": A.RIGHT}[i.align])
        x0 += s.w + 20
    doc.saveas(path)
