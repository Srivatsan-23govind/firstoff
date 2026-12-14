"""The tour: the real program on a sample part, one thing lit at a time. The person does each step, or lets it be done."""
from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QAbstractButton, QVBoxLayout, QWidget

from ..core import rules
from . import theme
from .widgets import Entry, Go, Menu, Text, Word, plain, row

WIDE = 330


@dataclass
class Step:
    title: str
    text: str
    target: object                  # window -> the widget, or widgets, to light
    come: object = None             # window -> None: bring the program to where this step makes sense
    done: object = None             # window -> True once the person has done it
    do: object = None               # window -> None: do it for them
    part: bool = False              # the part is lit as well, and the card keeps to its corner


def on_page(w, text):
    """A button or an entry on the page by what is written on it."""
    for part in (w.column.page.body, w.column.page.foot):
        for b in part.findChildren(QAbstractButton):
            if (b.title if isinstance(b, Entry) else b.name if isinstance(b, Menu) else b.text()) == text:
                return b


def main_button(w):
    return getattr(w.column.page, "main", None)


def repair(w):
    return next((i for i in w.found.items if i.offers and i.offers[0].choices), None) if w.found else None


def to(stage):
    def come(w):
        if w.stage != stage or len(w.pages) > 1:
            w.go(stage)
    return come


def open_repair(w):
    from . import stage_check
    i = repair(w)
    if i and not (w.stage == "check" and w.pages[-1] == (stage_check.item, (i.id,))):
        w.go("check")
        w.open(stage_check.item, i.id)


def first_entry(w):
    i = repair(w)
    return on_page(w, i.title) if i else None


def made_by(w):
    if not w.pr.process:
        w.set_process("milling")


def made_of(w):
    made_by(w)
    if not w.pr.material:
        w.change(lambda q: q.set_material("Aluminium 6061-T6"))


def keep_repair(w):
    if w.trial and w.trial["state"] == "ready":
        w.keep_trial()


STEPS = [
    Step("This is your part", "Drag to turn it. Roll the wheel to come closer. Double-click to see all of it again. It is a sample, so you cannot break anything.", lambda w: w.viewer, to("part")),
    Step("Five steps, left to right", "Part, Check, Making, Drawing, Files. An orange dot means something is left to do in that step. You can go to any of them at any time.", lambda w: w.stage_row),
    Step("First, say how it will be made", "The ways that suit the shape come first. Press CNC milling.", lambda w: on_page(w, "CNC milling"), to("part"), lambda w: bool(w.pr.process), made_by),
    Step("Then what it is made of", "A small arrow means there is a list to choose from. Press this one and pick a metal.", lambda w: getattr(on_page(w, "Material"), "parentWidget", lambda: None)(), lambda w: (made_by(w), to("part")(w)), lambda w: bool(w.pr.material), made_of),
    Step("The big button is always the next step", "If you are ever unsure what to do, press it. Press it now.", main_button, lambda w: (made_of(w), to("part")(w)), lambda w: w.stage == "check", lambda w: w.go("check")),
    Step("What would go wrong in the workshop", "Every number in the list is the same number on the part. Orange ones have to be settled. The others are advice.", lambda w: [w.column.scroll], to("check"), part=True),
    Step("Open one to see what is wrong", "Press this one.", first_entry, to("check"), lambda w: w.stage == "check" and len(w.pages) > 1, open_repair),
    Step("The repair is shown before you keep it", "The changed metal is orange on the part. It is made on a copy, so your CAD file is never touched. Press the button.", main_button, open_repair, lambda w: bool(w.pr.fixes), keep_repair, part=True),
    Step("How it can be held and cut", "The fewest times it has to be clamped, and what to expect. There is nothing to fill in here. Press a line to see it on the part.", lambda w: [w.column.scroll], to("making")),
    Step("The drawing is already made", "Click any size on it to give it a tolerance, a fit for a bearing, or a thread. Leave the others alone.", lambda w: w.sheet_view, to("drawing")),
    Step("Make the files", "Everything the workshop needs. Each file is opened again and compared with the CAD. Until everything is settled, every page says Draft.", main_button, to("files")),
    Step("Make it yours once", "Type in your workshop's limits, cutters, materials and logo here. Every part after that uses them.", lambda w: w.company_word),
    Step("Stuck? Ask here", "Type what you want in your own words, such as thread or bearing, and it takes you there. You can also point at anything and read what it does along the foot of the window.", lambda w: w.find_word),
]


class Tour(QWidget):
    def __init__(self, w):
        super().__init__(w)
        self.w, self.n, self.hole, self.was, self.came, self.ended = w, -1, None, None, False, False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Tour")
        self.card = None
        self.slide = QVariantAnimation(self, duration=260, startValue=0.0, endValue=1.0, easingCurve=QEasingCurve.Type.OutCubic)
        self.slide.valueChanged.connect(self.move_hole)
        self.look = QTimer(self, interval=60)
        self.look.timeout.connect(self.watch)
        self.setGeometry(w.rect())
        self.go(0)
        self.show()
        self.raise_()
        self.look.start()

    @property
    def step(self):
        return STEPS[self.n] if self.n < len(STEPS) else None

    # ---------- moving on ----------
    def go(self, n):
        self.n, self.came = max(n, 0), False
        if self.step and self.step.come:
            self.step.come(self.w)
        self.write()

    def forward(self):
        s = self.step
        if s and s.done and not s.done(self.w):
            return s.do(self.w)                     # watch() sees that it is done, and goes on
        self.go(self.n + 1)

    def back(self):
        """One step back that can still be looked at. What has been done stays done."""
        n = self.n - 1
        while n > 0 and STEPS[n].done:
            n -= 1
        self.go(n)

    def leave(self):
        if not self.ended:
            self.ended = True
            self.look.stop()
            self.slide.stop()
            self.hide()
            self.deleteLater()
            self.w.tour_over()

    def finish(self, open_own):
        self.leave()
        if open_own:
            self.w.ask_open()

    # ---------- what is lit ----------
    def target(self):
        s = self.step
        if not s:
            return None
        got = s.target(self.w)
        got = [x for x in (got if isinstance(got, list) else [got]) if x is not None and x.isVisible()]
        if not got:
            return None
        r = QRect()
        for x in got:
            r = r.united(QRect(x.mapTo(self.w, QPoint(0, 0)), x.size()))
        return r.adjusted(-10, -5, 10, 5).intersected(self.w.rect().adjusted(6, 6, -6, -6))

    def other(self):
        """The part, when it is lit too."""
        v = self.w.viewer
        return QRect(v.mapTo(self.w, QPoint(0, 0)), v.size()).adjusted(-10, -2, 10, 2) if self.step and self.step.part and v.isVisible() else None

    def busy(self):
        w = self.w
        return bool(w.work.live) or w.render_timer.isActive() or w.draw_timer.isActive()

    def watch(self):
        w = self.w
        if not w.pr:
            return self.leave()
        if self.size() != w.size():
            self.setGeometry(w.rect())
        s = self.step
        if s and s.done and s.done(w) and not self.busy():
            return self.go(self.n + 1)
        r = self.target()
        if r is None and s and not self.busy() and not self.came:
            self.came = True                        # the person went somewhere else: bring them back once
            if s.come:
                s.come(w)
        if r != self.was:
            self.was = r
            if r is None or self.hole is None:
                self.hole = r
                self.place()
            else:
                self.from_ = QRect(self.hole)
                self.slide.stop()
                self.slide.start() if theme.moving() and self.isVisible() else self.move_hole(1.0)
        if self.card and getattr(self, "main", None):
            self.main.setEnabled(not (s and s.do is keep_repair and not (w.trial and w.trial["state"] == "ready") and not w.pr.fixes))
        self.raise_()

    def move_hole(self, t):
        a, b = getattr(self, "from_", None), self.was
        if b is None:
            return
        mix = lambda x, y: round(x + (y - x) * t)
        self.hole = QRect(mix(a.x(), b.x()), mix(a.y(), b.y()), mix(a.width(), b.width()), mix(a.height(), b.height())) if a and t < 1 else QRect(b)
        self.place()

    # ---------- the card ----------
    def write(self):
        if self.card:
            self.card.hide()
            self.card.deleteLater()
        c = self.card = QWidget(self)
        v = QVBoxLayout(c)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(0)
        s = self.step
        title, text = (s.title, s.text) if s else ("That is all of it", "Now try a part of your own. The tour stays under Help, and Ctrl K finds anything.")
        v.addWidget(plain(f"{self.n + 1} of {len(STEPS)}") if s else plain("Done"))
        v.addSpacing(6)
        v.addWidget(Text(title, 21, True, "ink", WIDE - 48, 27))
        v.addSpacing(8)
        v.addWidget(Text(text, 15, False, "mute", WIDE - 48, 22))
        v.addSpacing(20)
        if s:
            self.main = Go("Do it for me" if s.done else "Next", self.forward, 0, "plain" if s.done else "go", 40)
            self.main.setMinimumWidth(96)
            v.addWidget(row(Word("Leave", self.leave), *([Word("Back", self.back)] if self.n else []), None, self.main, gap=18, wide=WIDE - 48))
        else:
            self.main = Go("Open my own part", lambda: self.finish(True), WIDE - 48, high=40)
            v.addWidget(self.main)
            v.addSpacing(8)
            v.addWidget(Word("Keep looking at the sample", lambda: self.finish(False)))
        c.setFixedWidth(WIDE)
        c.adjustSize()
        c.setAccessibleName(f"{title}. {text}")
        c.show()
        self.was = self.hole = None if not s else self.target() or self.hole
        self.place()

    def place(self):
        """Beside what is lit, where there is most room, and never over it."""
        c, r, W, H = self.card, self.hole, self.width(), self.height()
        w, h, gap = c.width(), c.height(), 18
        mid = lambda lo, size, most: round(min(max(lo, 14), most - size - 14))
        also = self.other()
        if r is None:
            at = QPoint((W - w) // 2, (H - h) // 2)
        elif also is not None:
            at = QPoint(also.left() + 10, also.top() + 10)
        else:
            x, y = mid(r.center().x() - w / 2, w, W), mid(r.center().y() - h / 2, h, H)
            spots = [(r.left() - 14, w + gap, QPoint(r.left() - gap - w, y)), (W - r.right() - 14, w + gap, QPoint(r.right() + gap, y)),
                     (H - r.bottom() - 14, h + gap, QPoint(x, r.bottom() + gap)), (r.top() - 14, h + gap, QPoint(x, r.top() - gap - h))]
            at = next((p for room, need, p in spots if room >= need), None) or QPoint(r.left() + 20, r.bottom() - h - 20)      # no room anywhere: inside, low on the left
        c.move(at)
        free = QRegion(self.rect())
        for x in (r, also):
            if x is not None and r is not None:
                free = free.subtracted(QRegion(x.adjusted(2, 2, -2, -2)))
        self.setMask(free.united(QRegion(c.geometry())))
        self.update()

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        for x in (self.hole, self.other()):
            if x is not None and self.hole is not None:
                lit = QPainterPath()
                lit.addRoundedRect(QRectF(x), 8, 8)
                shade = shade.subtracted(lit)
        q.fillPath(shade, QColor(0, 0, 0, 120 if theme.dark() else 84))
        if self.card:
            q.setPen(QPen(theme.colour("faint"), 1))
            q.setBrush(theme.colour("lit" if not theme.dark() else "field"))
            q.drawRoundedRect(QRectF(self.card.geometry()).adjusted(.5, .5, -.5, -.5), 8, 8)

    def mousePressEvent(self, e):
        e.accept()                                  # only what is lit can be pressed


SAMPLE = rules.DATA / "samples" / "Sample motor mount, milled.step"
__all__ = ["Tour", "STEPS", "SAMPLE", "QPointF"]
