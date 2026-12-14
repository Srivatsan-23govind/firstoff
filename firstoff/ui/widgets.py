"""The few controls the program is made of, and the worker that keeps slow jobs away from the window."""
import traceback

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from . import theme

WIDE = 344                          # the column beside the part


# ---------- work off the window's own thread ----------
class Job(QRunnable):
    class Says(QObject):
        done, failed, progress = Signal(object), Signal(object), Signal(str, float)

    def __init__(self, work):
        super().__init__()
        self.work, self.says = work, Job.Says()
        self.setAutoDelete(False)

    def run(self):
        try:
            self.says.done.emit(self.work(self.says.progress.emit))
        except Exception as e:          # shown to the user by whoever started the job
            traceback.print_exc()
            self.says.failed.emit(e)


class Worker:
    """Runs one job at a time, because the CAD kernel should not be used from two threads at once."""
    def __init__(self):
        self.pool, self.live = QThreadPool(), set()
        self.pool.setMaxThreadCount(1)
        self.pool.setStackSize(64 * 1024 * 1024)

    def run(self, work, done, failed, progress=None):
        j = Job(work)
        self.live.add(j)
        j.says.done.connect(lambda r: (self.live.discard(j), done(r)))
        j.says.failed.connect(lambda e: (self.live.discard(j), failed(e)))
        if progress:
            j.says.progress.connect(progress)
        self.pool.start(j)


# ---------- text ----------
class Text(QLabel):
    """Text with a set line height that takes exactly the height it needs."""
    def __init__(self, text="", size=15, medium=False, colour="mute", wide=WIDE, line=None, align=Qt.AlignmentFlag.AlignLeft):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setFont(theme.font(size, medium))
        self.setAlignment(align | Qt.AlignmentFlag.AlignTop)
        self.line, self.wide, self.col = line or round(size * 1.2 if size > 20 else size * 1.47), wide, colour
        self.setStyleSheet(f"color: {theme.now.get(colour, colour)};")
        self.setFixedWidth(wide)
        self.say(text)

    def say(self, text):
        self.words = str(text)
        self.setText(theme.rich(text, self.line))
        self.setAccessibleName(self.words)
        self.setFixedHeight(max(self.heightForWidth(self.wide), self.line))


def plain(text, medium=False, colour="mute", size=15):
    """One line of text, as wide as it is."""
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setFont(theme.font(size, medium))
    w.setStyleSheet(f"color: {theme.now.get(colour, colour)};")
    w.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
    return w


def elide(text, font, wide):
    return QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, wide)


# ---------- buttons ----------
class Go(QPushButton):
    """The one filled button on a screen."""
    def __init__(self, text, click=None, wide=WIDE, kind="go", high=44):
        super().__init__(text)
        self.setObjectName(kind)
        self.setFont(theme.font(15, True))
        self.setFixedHeight(high)
        if wide:
            self.setFixedWidth(wide)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if click:
            self.clicked.connect(lambda *_: click())


class Tabbed:
    """Shows where the keyboard is only when the keyboard put it there."""
    tabbed = False

    def focusInEvent(self, e):
        self.tabbed = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        self.tabbed = False
        super().focusOutEvent(e)
        self.update()


class Word(Tabbed, QAbstractButton):
    """A plain word that can be clicked. It darkens under the pointer and is underlined with the keyboard on it."""
    def __init__(self, text, click=None, size=15, strong=False, underline=False, tip="", dot=False):
        super().__init__()
        self.setText(text)
        self.setFont(theme.font(size, strong))
        self.strong, self.underline, self.dot, self.on, self.bare = strong, underline, dot, False, False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setToolTip(tip)
        self.setAccessibleName(text)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        if click:
            self.clicked.connect(lambda *_: click())

    def sizeHint(self):
        m = QFontMetricsF(theme.font(self.font().pixelSize(), True))
        return QSize(round(m.horizontalAdvance(self.text())) + 2, max(28, round(m.height()) + 6))

    def enterEvent(self, _):
        self.update()

    leaveEvent = enterEvent

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        strong = self.strong or self.on or self.isChecked()
        f = theme.font(self.font().pixelSize(), strong)
        q.setFont(f)
        lit = strong or self.underMouse() or self.tabbed
        q.setPen(theme.colour("ink" if lit and self.isEnabled() else "mute" if self.isEnabled() else "faint"))
        m = QFontMetricsF(f)
        w, y = m.horizontalAdvance(self.text()), (self.height() + m.ascent() - m.descent()) / 2
        x = (self.width() - w) / 2 if self.underline else 0
        q.drawText(QPointF(x, y), self.text())
        if self.underline:
            if self.on or self.isChecked():
                q.fillRect(QRectF(x, self.height() - 2, w, 2), theme.colour("ink"))
            elif lit:
                q.fillRect(QRectF(x, self.height() - 2, w, 2), theme.colour("faint"))
        elif not self.bare or self.tabbed:              # a line under it says it can be pressed
            q.fillRect(QRectF(x, round(y + 4), w, 1), theme.colour("ink" if lit and not self.strong or self.underMouse() or self.tabbed else "line"))
        if self.dot:
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(theme.colour("signal"))
            q.drawEllipse(QPointF(self.width() - 3, y - m.capHeight() + 1), 3, 3)


class Tool(Word):
    """A button of the window itself: along the top, and under the picture. It fills when it is switched on."""
    def __init__(self, text, click=None, menu=False, frame=True, key="", wide=0):
        super().__init__(text, click)
        self.menu, self.frame, self.key, self.wide = menu, frame, key, wide

    def sizeHint(self):
        m = QFontMetricsF(theme.font(15))
        return QSize(self.wide or round(m.horizontalAdvance(self.text())) + 24 + (16 if self.menu else 0), 32)

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = self.underMouse() or self.tabbed
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        q.setPen(QPen(theme.colour("ink" if self.tabbed or self.on else "mute" if lit and self.frame else "line"), 1) if self.frame or self.tabbed else Qt.PenStyle.NoPen)
        q.setBrush(theme.colour("ink") if self.on else theme.colour("soft") if lit else Qt.BrushStyle.NoBrush)
        q.drawRoundedRect(r, 6, 6)
        q.setFont(theme.font(15))
        q.setPen(theme.colour("on" if self.on else "ink"))
        left = Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignLeft if self.menu or self.key else Qt.AlignmentFlag.AlignHCenter)
        q.drawText(r.adjusted(11.5 if self.menu or self.key else 0, 0, 0, 0), left, self.text())
        if self.key:
            q.setPen(theme.colour("mute"))
            q.drawText(r.adjusted(0, 0, -11.5, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.key)
        if self.menu:
            chevron(q, QPointF(self.width() - 14, 17), "down", "ink" if lit else "mute")


class Stage(Word):
    """One stage of the job. A dot beside the name means something is left to do there."""
    def __init__(self, text, click, hint=""):
        super().__init__(text, click, underline=True)
        self.hint = hint
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width() + 18, 34)

    def mark(self, left):
        self.dot = left
        self.setAccessibleName(self.text() + (", work left here" if left else ""))
        self.update()


class Pick(Tabbed, QWidget):
    """Two to five short answers side by side, one of them chosen."""
    def __init__(self, options, value, change, wide=WIDE, high=44):
        super().__init__()
        self.options, self.value, self.change, self.hover = [o if isinstance(o, tuple) else (o, o) for o in options], value, change, None
        self.setFixedSize(wide, high)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Choose one: " + ", ".join(t for _, t in self.options))
        m = QFontMetricsF(theme.font(15, True))
        w = [m.horizontalAdvance(t) + 20 for _, t in self.options]
        even = wide / len(w)
        if max(w) > even:                               # longer words get more room
            spare = max(wide - sum(w), 0) / len(w)
            w = [(x + spare) * wide / (sum(w) + spare * len(w)) for x in w]
        else:
            w = [even] * len(w)
        self.edges = [sum(w[:i]) for i in range(len(w) + 1)]

    def at(self, x):
        return next((i for i in range(len(self.options)) if self.edges[i] <= x < self.edges[i + 1]), None)

    def mouseMoveEvent(self, e):
        self.hover = self.at(e.position().x())
        self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        i = self.at(e.position().x())
        if i is not None and self.rect().contains(e.position().toPoint()):
            self.choose(i)

    def choose(self, i):
        self.value = self.options[i][0]
        self.update()
        self.change(self.value)

    def keyPressEvent(self, e):
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(e.key())
        if step:
            now = next((i for i, (v, _) in enumerate(self.options) if v == self.value), -step)
            self.choose(min(max(now + step, 0), len(self.options) - 1))
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setPen(QPen(theme.colour("ink" if self.tabbed else "faint"), 1))
        q.drawRoundedRect(QRectF(.5, .5, self.width() - 1, self.height() - 1), 6, 6)
        for i, (v, t) in enumerate(self.options):
            r = QRectF(self.edges[i], 0, self.edges[i + 1] - self.edges[i], self.height())
            on = v == self.value
            if on:
                q.setPen(Qt.PenStyle.NoPen)
                q.setBrush(theme.colour("ink"))
                q.drawRoundedRect(r, 6, 6)
            q.setFont(theme.font(15, True))
            q.setPen(theme.colour("on" if on else "ink" if i == self.hover else "mute"))
            q.drawText(r, Qt.AlignmentFlag.AlignCenter, t)


def balloon(q, at, text, filled=True, size=13.0, hot=False):
    """A numbered balloon, as on an inspection drawing."""
    q.setPen(Qt.PenStyle.NoPen if filled else QPen(theme.colour("ink"), 1.25))
    q.setBrush(theme.colour("signal") if filled else theme.colour("page"))
    q.drawEllipse(at, size + (1.5 if hot else 0), size + (1.5 if hot else 0))
    q.setFont(theme.font(round(size), True))
    q.setPen(theme.colour("#FFFFFF" if filled else "ink"))
    q.drawText(QRectF(at.x() - size, at.y() - size, 2 * size, 2 * size), Qt.AlignmentFlag.AlignCenter, str(text))


class Entry(Tabbed, QAbstractButton):
    """One line of a list: an optional balloon or mark, a title, and a sentence under it."""
    hovered = Signal(bool)

    def __init__(self, title, line="", click=None, mark=None, filled=True, value="", wide=WIDE, strong=True, gap=16):
        super().__init__()
        self.title, self.line_, self.mark, self.filled, self.value, self.wide = title, line, mark, filled, value, wide
        self.setFixedWidth(wide)
        self.indent = 26 + gap if mark is not None else 0
        self.more = click is not None and not value and mark not in ("on", "off")       # a chevron: there is more behind it
        room = wide - self.indent - (22 if self.more else 0) - (round(QFontMetricsF(theme.font(15)).horizontalAdvance(value)) + 18 if value else 0)
        self.a = Text(title, 15, strong, "ink", room, 22)
        self.b = Text(line, 15, False, "mute", wide - self.indent - (22 if self.more else 0), 22) if line else None
        for w, y in ((self.a, 2), (self.b, 2 + self.a.height())):
            if w:
                w.setParent(self)
                w.move(self.indent, y)
                w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFixedHeight(max(4 + self.a.height() + (self.b.height() if self.b else 0), 30 if isinstance(mark, int) else 0))
        self.setAccessibleName(f"{mark}. {title}. {line}" if mark else f"{title}. {line} {value}")
        self.live = click is not None
        if click:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.clicked.connect(lambda *_: click())
        else:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def enterEvent(self, _):
        self.hovered.emit(True)
        self.update()

    def leaveEvent(self, _):
        self.hovered.emit(False)
        self.update()

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = self.live and (self.underMouse() or self.tabbed)
        if isinstance(self.mark, int):
            balloon(q, QPointF(14.5, 14), self.mark, self.filled, hot=lit)
        elif self.mark:
            glyph(q, self.mark, QPointF(13, 13))
        if self.value:
            q.setFont(theme.font(15))
            q.setPen(theme.colour("ink" if lit else "mute"))
            q.drawText(QRectF(0, 4, self.width(), 22), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.value)
        if self.more:
            chevron(q, QPointF(self.width() - 7, 14), "right", "ink" if lit else "mute")
        if lit:
            f = theme.font(15, True)
            w = min(QFontMetricsF(f).horizontalAdvance(self.title), self.a.width())
            q.fillRect(QRectF(self.indent, 2 + self.a.height() - 1, w, 1), theme.colour("ink"))


def glyph(q, what, at):
    """pass, fail, open, on, off: small drawn marks, no icon font."""
    pen = QPen(theme.colour("signal" if what in ("fail", "open") else "ink" if what != "none" else "mute"), 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    q.setPen(pen)
    q.setBrush(Qt.BrushStyle.NoBrush)
    x, y = at.x(), at.y()
    if what == "pass":
        q.drawPolyline([QPointF(x - 5, y), QPointF(x - 1.5, y + 3.8), QPointF(x + 5, y - 4)])
    elif what == "fail":
        q.drawLine(QPointF(x - 4, y - 4), QPointF(x + 4, y + 4))
        q.drawLine(QPointF(x - 4, y + 4), QPointF(x + 4, y - 4))
    elif what == "open":
        q.drawEllipse(at, 5, 5)
    elif what == "advice":
        q.drawLine(QPointF(x, y - 5), QPointF(x, y + 1))
        q.drawPoint(QPointF(x, y + 5))
    elif what in ("on", "off"):
        q.setPen(QPen(theme.colour("ink" if what == "on" else "mute"), 1.3))
        q.drawEllipse(at, 7, 7)
        if what == "on":
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(theme.colour("ink"))
            q.drawEllipse(at, 3.6, 3.6)
    else:
        q.drawLine(QPointF(x - 4, y), QPointF(x + 4, y))


class Tick(Tabbed, QAbstractButton):
    """A tick box with its words, and a quiet remark on the right."""
    def __init__(self, text, on, change, note="", wide=WIDE):
        super().__init__()
        self.setText(text)
        self.note = note
        self.setCheckable(True)
        self.setChecked(on)
        self.setFixedSize(wide, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(text)
        if change:
            self.toggled.connect(change)

    def enterEvent(self, _):
        self.update()

    leaveEvent = enterEvent

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, lit = self.isChecked(), self.underMouse() or self.tabbed
        q.setPen(QPen(theme.colour("ink" if on or lit else "mute"), 1.2))
        q.setBrush(theme.colour("ink") if on else Qt.BrushStyle.NoBrush)
        q.drawRoundedRect(QRectF(1, 8, 16, 16), 3, 3)
        if on:
            p = QPen(theme.colour("on"), 1.8)
            p.setCapStyle(Qt.PenCapStyle.RoundCap)
            q.setPen(p)
            q.drawPolyline([QPointF(5, 16), QPointF(8, 19.2), QPointF(13.4, 12.8)])
        q.setFont(theme.font(15))
        q.setPen(theme.colour("ink" if self.isEnabled() else "mute"))
        n = QFontMetricsF(q.font()).horizontalAdvance(self.note) + 12 if self.note else 0
        q.drawText(QRectF(30, 0, self.width() - 30 - n, 32), Qt.AlignmentFlag.AlignVCenter, elide(self.text(), q.font(), self.width() - 30 - n))
        if self.note:
            q.setPen(theme.colour("mute"))
            q.drawText(QRectF(0, 0, self.width(), 32), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.note)


# ---------- typing ----------
class Field(QLineEdit):
    """A value to type. It is taken when you press Enter or leave the box, and Escape puts the old one back."""
    def __init__(self, text="", change=None, hint="", name="", wide=WIDE, value=False):
        super().__init__("" if text is None else str(text))
        self.old, self.change = self.text(), change
        self.setCursorPosition(0)
        self.setPlaceholderText(hint)
        self.setAccessibleName(name or hint)
        self.setFont(theme.font(15, value))
        if wide:
            self.setFixedWidth(wide)
        self.setFixedHeight(34)
        self.setTextMargins(-2, 0, -2, 0)               # in line with the words above it
        if value:
            self.setObjectName("value")
            self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.editingFinished.connect(self.finished)

    def finished(self):
        t = self.text().strip()
        if t != self.old and self.change:
            self.old = t
            self.change(t)

    def mark(self, bad):
        self.setProperty("bad", bool(bad))
        self.style().unpolish(self)
        self.style().polish(self)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self.text() != self.old:
            self.setText(self.old)
        else:
            super().keyPressEvent(e)


class Long(QPlainTextEdit):
    """Several lines of typing."""
    def __init__(self, text, change, name="", high=150, wide=WIDE, hint=""):
        super().__init__(text)
        self.setPlaceholderText(hint)
        self.old, self.change = text, change
        self.setFont(theme.font(15))
        self.setFixedSize(wide, high)
        self.setAccessibleName(name)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(0)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if self.toPlainText() != self.old:
            self.old = self.toPlainText()
            self.change(self.old)


class Menu(Tabbed, QAbstractButton):
    """The chosen value with a small chevron. Clicking it lists the others."""
    def __init__(self, options, value, change, name="", hint="Choose", wide=200):
        super().__init__()
        self.options, self.value, self.change, self.hint = [o if isinstance(o, tuple) else (o, o) for o in options], value, change, hint
        self.setFixedSize(wide, 34)
        self.name = name
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"{name}: {self.shown()}")
        self.clicked.connect(lambda *_: self.drop())

    def shown(self):
        return next((str(o[1]) for o in self.options if o[0] == self.value), "")

    def drop(self):
        m = QMenu(self)
        m.setFont(theme.font(15))
        for o in self.options:
            if o is None or o[1] is None:
                m.addSeparator()
                continue
            a = m.addAction(o[1])
            a.setData(o[0])
            if o[0] == self.value:
                f = theme.font(15, True)
                a.setFont(f)
        m.setMinimumWidth(self.width())
        got = m.exec(self.mapToGlobal(QPoint(self.width() - max(m.sizeHint().width(), self.width()), self.height() + 2)))
        if got and got.data() != self.value:
            self.value = got.data()
            self.update()
            self.change(self.value)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Down):
            self.drop()
        else:
            super().keyPressEvent(e)

    def enterEvent(self, _):
        self.update()

    leaveEvent = enterEvent

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        t, lit = self.shown(), self.underMouse() or self.tabbed
        f = theme.font(15, bool(t))
        q.setFont(f)
        q.setPen(theme.colour("ink" if t or lit else "mute"))
        q.drawText(QRectF(0, 0, self.width() - 16, 34), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, elide(t or self.hint, f, self.width() - 18))
        chevron(q, QPointF(self.width() - 5, 18), "down", "ink" if lit else "mute")
        if self.tabbed:
            q.fillRect(QRectF(0, 33, self.width(), 1), theme.colour("ink"))


def chevron(q, at, way, col="mute"):
    q.setPen(QPen(theme.colour(col), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    q.setBrush(Qt.BrushStyle.NoBrush)
    d = {"down": [(-4, -2), (0, 2), (4, -2)], "left": [(2, -5), (-3, 0), (2, 5)], "right": [(-2, -5), (3, 0), (-2, 5)]}[way]
    q.drawPolyline([at + QPointF(*p) for p in d])


class Nudge(Tabbed, QAbstractButton):
    """A bare chevron, for going back and stepping through a list."""
    def __init__(self, way, tip, click):
        super().__init__()
        self.way = way
        self.setFixedSize(26, 28)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(lambda *_: click())

    def enterEvent(self, _):
        self.update()

    leaveEvent = enterEvent

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        chevron(q, QPointF(7 if self.way == "left" else 14, 14), self.way, "ink" if (self.underMouse() or self.tabbed) and self.isEnabled() else "mute" if self.isEnabled() else "faint")


# ---------- putting things together ----------
def row(*items, gap=8, wide=None):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(gap)
    for i in items:
        h.addStretch(1) if i is None else h.addSpacing(i) if isinstance(i, int) else h.addWidget(i)
    if wide:
        w.setFixedWidth(wide)
    return w


def clear(layout):
    while layout.count():
        i = layout.takeAt(0)
        if i.widget():
            i.widget().hide()
            i.widget().setParent(None)
            i.widget().deleteLater()
        elif i.layout():
            clear(i.layout())


def hairline(wide=WIDE):
    f = QFrame()
    f.setFixedHeight(1)
    if wide:
        f.setFixedWidth(wide)
    f.setStyleSheet(f"background: {theme.now['faint']};")
    return f


class Combo(QComboBox):
    """A list to choose from in a form. The wheel scrolls the page, not the choice."""
    def __init__(self, options, value=None, change=None, name="", wide=None):
        super().__init__()
        self.setFont(theme.font(15))
        self.setFixedHeight(34)
        if wide:
            self.setFixedWidth(wide)
        self.setAccessibleName(name)
        for o in options:
            v, t = o if isinstance(o, tuple) else (o, o)
            self.addItem(t, v)
        i = self.findData(value)
        self.setCurrentIndex(max(i, 0))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if change:
            self.currentIndexChanged.connect(lambda _: change(self.currentData()))

    def wheelEvent(self, e):
        e.ignore()


class Page:
    """Builds one column from top to bottom. The last button and the words under it stay in view when the rest scrolls."""
    def __init__(self, wide=WIDE):
        self.wide = wide
        self.body, self.foot = QWidget(), QWidget()
        self.body.setObjectName("scrolled")
        self.v, self.f = QVBoxLayout(self.body), QVBoxLayout(self.foot)
        for l in (self.v, self.f):
            l.setContentsMargins(0, 0, 0, 0)
            l.setSpacing(0)
        self.shown = []                                 # words on the page, for tests and for reading aloud

    def add(self, w, gap=0):
        if gap:
            self.v.addSpacing(gap)
        self.v.addWidget(w, 0, Qt.AlignmentFlag.AlignLeft)
        if isinstance(w, Go):
            self.shown.append(f"[{w.text()}]")
        return w

    def back(self, text, click, steps=None):
        """The way back, or the place in a list: 2 of 5 with a chevron either side."""
        if steps:
            n, of, before, after = steps
            a, b = Nudge("left", "The one before", before), Nudge("right", "The next one", after)
            b.setEnabled(n < of)
            self.add(row(a, plain(f"{n} of {of}"), b, None, Word("Show all", click), gap=4, wide=self.wide))
        else:
            self.add(row(Nudge("left", text, click), Word(text, click), gap=0))
        self.v.addSpacing(12)

    def h1(self, text):
        self.shown.append(text)
        return self.add(Text(text, 30 if len(text) < 70 else 24, True, "ink", self.wide, 36 if len(text) < 70 else 30))

    def p(self, text, gap=12, colour="mute"):
        self.shown.append(text)
        return self.add(Text(text, 15, False, colour, self.wide, 22), gap)

    def head(self, text, gap=34):
        self.shown.append(text)
        return self.add(Text(text, 15, True, "ink", self.wide, 22), gap)

    def line(self, name, value, gap=0):
        """A name on the left and its value, or a control, on the right."""
        self.shown.append(f"{name}: {value if isinstance(value, str) else ''}")
        m = QFontMetricsF(theme.font(15, True))
        need = QFontMetricsF(theme.font(15)).horizontalAdvance(name) + 4
        has = m.horizontalAdvance(value) + 4 if isinstance(value, str) else value.sizeHint().width() if isinstance(value, Word) else value.width()
        a = Text(name, 15, False, "mute", round(min(max(self.wide - has - 14, 130), max(need, 130))), 22)      # the name gets what the value leaves
        if isinstance(value, str):
            b = Text(value, 15, True, "ink", self.wide - a.width() - 8, 22, Qt.AlignmentFlag.AlignRight)
        else:
            b = value
            if isinstance(b, Word) and not b.toolTip() and not b.property("hint"):
                b.setProperty("hint", f"Opens {name if name[1:2].isupper() or name[1:2].isdigit() else name[0].lower() + name[1:]}, to see it or change it.")
            a.setFixedHeight(a.height() + 4)            # puts both on one baseline
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 6, 0, 6) if isinstance(value, str) else h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(a, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addStretch(1)
        h.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        w.setFixedWidth(self.wide)
        self.add(w, gap)
        return b

    def item(self, title, line, word, fn, gap=12):
        """An entry with its own word on the right, so only the word does anything."""
        b = Word(word, fn, tip=f"{word}: {title}")
        b.setAccessibleName(f"{word} {title}")
        e = Entry(title, line, wide=self.wide - b.sizeHint().width() - 16, strong=False)
        w = row(e, None, gap=0, wide=self.wide)
        w.layout().addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        self.shown.append(f"{title}: {line} ({word})")
        self.add(w, gap)
        return b

    def entry(self, *a, gap=18, **k):
        e = Entry(*a, wide=self.wide, **k)
        self.shown.append(f"{e.title}: {e.line_}{' ' + e.value if e.value else ''}")
        return self.add(e, gap)

    def go(self, text, click, on=True):
        self.f.addSpacing(30)
        b = Go(text, click, self.wide)
        b.setEnabled(on)
        self.f.addWidget(b)
        self.shown.append(f"[{text}]")
        self.main = b
        return b

    def tick(self, text, on, change):
        self.f.addSpacing(16)
        t = Tick(text, on, change, wide=self.wide)
        self.f.addWidget(t)
        self.shown.append(f"({text})")
        return t

    def words(self, *pairs):
        """Quiet choices under the button."""
        pairs = [p for p in pairs if p]
        if not pairs:
            return
        self.f.addSpacing(12)
        m, at, line = QFontMetricsF(theme.font(15, True)), 0, []
        lines = [line]
        for t, fn in pairs:                             # wrapped by hand, so nothing is cut off
            w = m.horizontalAdvance(t) + 26
            if line and at + w > self.wide + 26:
                line, at = [], 0
                lines.append(line)
            line.append(Word(t, fn))
            at += w
            self.shown.append(f"({t})")
        for l in lines:
            self.f.addWidget(row(*l, None, gap=24, wide=self.wide))


class Column(QWidget):
    """Holds the page on show and puts it at the same height every time."""
    def __init__(self, top=150):
        super().__init__()
        self.setFixedWidth(WIDE + 12)
        self.top, self.page, self.key = top, None, None
        self.scroll = QScrollArea(self)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.viewport().setAutoFillBackground(False)
        self.foot = None

    def show_page(self, page, key):
        """Redraws in place: the same page keeps its scroll position and the box being typed in."""
        self.setUpdatesEnabled(False)
        same = key == self.key
        at = self.scroll.verticalScrollBar().value() if same else 0
        w = self.window().focusWidget() if same else None
        name = w.accessibleName() if w is not None and self.isAncestorOf(w) else None
        self.page, self.key = page, key
        page.body.setFixedWidth(WIDE + 10)
        if self.foot:
            self.foot.setParent(None)
            self.foot.deleteLater()
        self.scroll.setWidget(page.body)
        self.foot = page.foot
        self.foot.setParent(self)
        self.foot.show()
        self.place()
        self.scroll.verticalScrollBar().setValue(at)
        if name:
            for x in page.body.findChildren(QWidget) + page.foot.findChildren(QWidget):
                if x.accessibleName() == name and x.focusPolicy() != Qt.FocusPolicy.NoFocus:
                    x.setFocus()
                    break
        self.setUpdatesEnabled(True)

    def place(self):
        if not self.page:
            return
        self.page.body.layout().activate()
        self.page.foot.layout().activate()
        high, foot = self.page.body.sizeHint().height(), self.page.foot.sizeHint().height()
        self.page.body.setFixedHeight(high)
        room = self.height() - foot - 8
        top = max(0, min(self.top, room - high))
        self.scroll.setGeometry(0, top, WIDE + 12, min(high, room - top))
        self.foot.setGeometry(0, top + min(high, room - top), WIDE, foot)

    def resizeEvent(self, _):
        self.top = max(0, round(self.height() * .16))
        self.place()


class Panel(QDialog):
    """A window of its own in the same hand: one page, its button in view, and room for a list on the left."""
    def __init__(self, parent, title, wide, high, left=0):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        room = self.screen().availableGeometry() if self.screen() else None
        high = min(high, room.height() - 80) if room else high
        self.setFixedWidth(wide)
        self.resize(wide, high)
        self.setMinimumHeight(min(480, high))
        self.page_wide = wide - left - 72 - (28 if left else 0)
        self.side, self.hold = QWidget(), QWidget()
        self.side.setFixedWidth(left)
        self.scroll, self.foot, self.key = QScrollArea(), None, None
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.viewport().setAutoFillBackground(False)
        self.hv = QVBoxLayout(self.hold)
        self.hv.setContentsMargins(36 + (28 if left else 0), 40, 20, 32)
        self.hv.setSpacing(0)
        self.hv.addWidget(self.scroll, 1)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        if left:
            h.addWidget(self.side)
        h.addWidget(self.hold, 1)
        theme.frame_colour(self)

    def showEvent(self, e):
        super().showEvent(e)
        self.setFocus()                                 # nothing looks chosen before a key is pressed

    def page(self):
        return Page(self.page_wide)

    def show_page(self, page):
        same = page.shown[:1] == (self.shown[:1] if hasattr(self, "shown") else None)
        at = self.scroll.verticalScrollBar().value() if same else 0
        page.body.setFixedWidth(self.page_wide + 10)
        page.v.addStretch(1)
        self.scroll.setWidget(page.body)
        page.body.layout().activate()
        page.body.setFixedHeight(page.body.sizeHint().height())
        if self.foot:
            self.hv.removeWidget(self.foot)
            self.foot.hide()
            self.foot.deleteLater()
        self.foot, self.main, self.shown, self.now = page.foot, getattr(page, "main", None), page.shown, page
        self.hv.addWidget(self.foot)
        self.scroll.verticalScrollBar().setValue(at)


def unit_text(q):
    """The unit to write after a limit's name. A multiple already says what it multiplies."""
    u = q.get("unit") or ""
    return "" if not u or u.startswith("×") else f", {u}"
