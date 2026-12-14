"""The drawing on screen. It paints the same lines and text that go into the PDF."""
import base64
import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from ..core.sheet import PENS, font, text_box, text_width
from . import theme

GAP = 14                # mm between sheets


@lru_cache(maxsize=4000)
def glyphs(text):
    """Outline of a piece of text, 100 units high per unit of size, upright, starting at 0,0."""
    f = QFont(font()[1])
    f.setPixelSize(100)
    p = QPainterPath()
    p.addText(0, 0, f, text)
    return p


class SheetView(QWidget):
    clicked = Signal(str)               # the dimension or feature under the pointer, "" for none

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(320, 260)
        self.setAccessibleName("The drawing")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.drawing, self.key, self.s, self.off = None, "", 1.0, QPointF(0, 0)
        self.fitted, self.drag, self.moved, self.note = True, None, False, ""

    def set_drawing(self, d):
        same = self.drawing and d and [s.paper for s in d.sheets] == [s.paper for s in self.drawing.sheets]
        self.drawing = d
        if not same:
            self.fitted = True
        if self.fitted:
            self.fit()
        self.update()

    def highlight(self, key):
        self.key = key or ""
        self.update()

    # ---------- where things are ----------
    def tops(self):
        """Upper edge of each sheet, in mm down from the first."""
        y, out = 0, []
        for s in self.drawing.sheets:
            out.append(y)
            y += s.h + GAP
        return out

    def fit(self):
        if not self.drawing:
            return
        s = self.drawing.sheets[0]
        self.s = max(min((self.width() - 16) / s.w, (self.height() - 16) / s.h), .05)
        self.off = QPointF((self.width() - s.w * self.s) / 2, (self.height() - s.h * self.s) / 2 if len(self.drawing.sheets) == 1 else 8)
        self.fitted = True
        self.update()

    def resizeEvent(self, _):
        if self.fitted:
            self.fit()

    def to_sheet(self, pos):
        """(sheet number, x, y) in paper millimetres, or None."""
        x, y = (pos.x() - self.off.x()) / self.s, (pos.y() - self.off.y()) / self.s
        for k, (s, top) in enumerate(zip(self.drawing.sheets, self.tops())):
            if 0 <= x <= s.w and top <= y <= top + s.h:
                return k, x, s.h - (y - top)
        return None

    # ---------- painting ----------
    def paintEvent(self, _):
        q = QPainter(self)
        q.fillRect(self.rect(), theme.colour("page"))
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.drawing:
            q.setPen(theme.colour("mute"))
            q.setFont(theme.font(15))
            q.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.note)
            return
        for s, top in zip(self.drawing.sheets, self.tops()):
            x, y = self.off.x(), self.off.y() + top * self.s
            if y > self.height() or y + s.h * self.s < 0:
                continue
            q.resetTransform()
            q.fillRect(QRectF(x, y, s.w * self.s, s.h * self.s), QColor("white"))
            q.setTransform(QTransform(self.s, 0, 0, -self.s, x, y + s.h * self.s))
            self.sheet(q, s)
        q.resetTransform()

    def sheet(self, q, s):
        _, _, cap = font()
        feature = self.key.split(".")[0]
        for i in s.items:
            w, dash, col = PENS[i.pen]
            if i.kind == "image":
                q.save()
                q.translate(i.pts[0][0], i.pts[0][1])
                q.scale(1, -1)
                im = QImage.fromData(base64.b64decode(i.fill))
                k = min(i.r / max(im.width(), 1), i.h / max(im.height(), 1))
                q.drawImage(QRectF(0, -im.height() * k, im.width() * k, im.height() * k), im)
                q.restore()
                continue
            lit = bool(self.key) and bool(i.key) and (i.key == self.key or (i.key == feature and i.pen == "tag"))
            c = QColor("#D33F08" if lit else col)
            if i.kind == "text":
                k = i.h / cap / 100
                x0 = {"l": 0, "c": -.5, "r": -1}[i.align] * text_width(i.text, i.h)
                q.save()
                q.translate(*i.pts[0])
                q.rotate(i.rot)
                if lit:
                    tw = text_width(i.text, i.h)
                    q.fillRect(QRectF(x0 - .8, -.9, tw + 1.6, i.h + 1.8), QColor("#FBE4DB"))
                q.translate(x0, 0)
                q.scale(k, -k)
                q.fillPath(glyphs(i.text), c)
                q.restore()
                continue
            wide = max(w * (2.2 if lit else 1), (1.5 if w >= .5 else .7) / self.s)      # thick and thin stay apart when zoomed out
            pen = QPen(c, wide)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap if dash else Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            if dash:
                pen.setDashPattern([d / wide for d in dash])
            q.setPen(pen if w else Qt.PenStyle.NoPen)
            q.setBrush(QColor(c if lit else i.fill) if i.fill else Qt.BrushStyle.NoBrush)
            if i.kind == "line":
                q.drawLine(QPointF(*i.pts[0]), QPointF(*i.pts[1]))
            elif i.kind == "poly":
                pts = QPolygonF([QPointF(*p) for p in i.pts])
                q.drawPolygon(pts) if i.fill else q.drawPolyline(pts)
            else:
                box = QRectF(i.c[0] - i.r, i.c[1] - i.r, 2 * i.r, 2 * i.r)
                sweep = (i.a1 - i.a0) % 360
                if sweep < 1e-9:
                    q.drawEllipse(box)
                else:                               # y runs upwards here, so Qt's clockwise is our counter-clockwise
                    q.drawArc(box, round(-i.a0 * 16), round(-sweep * 16))

    # ---------- mouse and keys ----------
    def mousePressEvent(self, e):
        self.drag, self.moved = e.position(), False
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.drag is None:
            return
        d = e.position() - self.drag
        if self.moved or math.hypot(d.x(), d.y()) > 4:
            self.off += d
            self.drag, self.moved, self.fitted = e.position(), True, False
            self.update()

    def mouseReleaseEvent(self, e):
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self.drag is not None and not self.moved and self.drawing:
            self.clicked.emit(self.key_at(e.position()))
        self.drag = None

    def mouseDoubleClickEvent(self, _):
        self.fit()

    def key_at(self, pos):
        at = self.to_sheet(pos)
        if not at:
            return ""
        k, x, y = at
        near = (3.0, "")
        for i in self.drawing.sheets[k].items:
            if not i.key:
                continue
            if i.kind == "text":
                if QPolygonF([QPointF(*p) for p in text_box(i, 1.2)]).containsPoint(QPointF(x, y), Qt.FillRule.OddEvenFill):
                    return i.key
            elif i.kind in ("line", "poly"):
                for (ax, ay), (bx, by) in zip(i.pts, i.pts[1:]):
                    n = (bx - ax) ** 2 + (by - ay) ** 2
                    t = min(max(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / n, 0), 1) if n else 0
                    near = min(near, (math.hypot(x - ax - t * (bx - ax), y - ay - t * (by - ay)), i.key))
        return near[1]

    def wheelEvent(self, e):
        if not self.drawing:
            return
        k, p = 1.0015 ** e.angleDelta().y(), e.position()
        new = min(max(self.s * k, .2), 60)
        self.off = p - (p - self.off) * (new / self.s)
        self.s, self.fitted = new, False
        self.update()

    def keyPressEvent(self, e):
        move = {Qt.Key.Key_Up: 60, Qt.Key.Key_Down: -60, Qt.Key.Key_PageUp: self.height() * .8, Qt.Key.Key_PageDown: -self.height() * .8}.get(e.key())
        if move:
            self.off += QPointF(0, move)
            self.fitted = False
            self.update()
        elif e.key() == Qt.Key.Key_F:
            self.fit()
        else:
            super().keyPressEvent(e)
