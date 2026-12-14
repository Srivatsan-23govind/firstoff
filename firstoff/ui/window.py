"""The main window: the part on the left, one thing to deal with on the right, and five stages along the top."""
import json
import os
import sys
import time
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import QFileSystemWatcher, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QFontMetricsF, QIcon, QKeySequence, QPainter
from PySide6.QtWidgets import QAbstractButton, QApplication, QFileDialog, QHBoxLayout, QMainWindow, QMenu, QMessageBox, QSizePolicy, QSlider, QStackedWidget, QVBoxLayout, QWidget

from .. import APP_NAME, __version__
from ..core import advise, company, compare, drawing, exporters, learn, processes, rules, step_io, todo
from ..core.dims import number
from ..core.project import Project, StepMoved
from . import guide, hints, theme
from .sheetview import SheetView
from .viewer import Viewer, mesh_of
from .tour import SAMPLE, Tour
from .widgets import WIDE, Column, Entry, Field, Long, Menu, Nudge, Page, Pick, Stage, Tool, Word, Worker, clear, elide, hairline, plain, row

HOME = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
USER = HOME / "user"                                # settings and the company setup stay next to the program
ENDING = ".firstoff"
OPENS = (".step", ".stp", ".iges", ".igs", ENDING)
STAGES = ("part", "check", "making", "drawing", "files")


class Memory(dict):
    """Settings that outlast the window."""
    file = USER / "settings.json"

    def __init__(self):
        super().__init__(dark=False, recent=[], drawn_by="", out="", setup="", greet="first", hidden=[])
        try:
            self.update(json.loads(self.file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def keep(self, **k):
        self.update(k)
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(self, indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass                                    # a read-only folder: settings last until the window closes


class Toast(QWidget):
    """One line at the foot of the picture: what is happening, or what just happened."""
    def __init__(self, parent):
        super().__init__(parent)
        self.text, self.share, self.act, self.busy, self.extra = "", None, None, False, ""
        self.gone = QTimer(self, interval=7000, singleShot=True)
        self.gone.timeout.connect(self.hide)
        self.turn = QTimer(self, interval=40)
        self.turn.timeout.connect(self.update)
        self.hide()

    def say(self, text, share=None, busy=False, stay=False, act=None):
        self.text, self.share, self.busy, self.act = text, share, busy, act[1] if act else None
        self.turn.start() if busy and share is None else self.turn.stop()
        self.gone.stop() if busy or stay else self.gone.start()
        self.extra = act[0] if act else ""
        self.setAccessibleName(text)
        self.place()
        self.show()
        self.raise_()
        self.update()

    def place(self):
        f = QFontMetricsF(theme.font(15))
        most = max(self.parent().width() - 80, 260)
        more = f.horizontalAdvance(self.extra) + 30 if self.extra else 0
        need = f.horizontalAdvance(self.text) + 40 + more
        w = round(min(need, most))
        box = f.boundingRect(QRectF(0, 0, w - 36 - more, 400), Qt.TextFlag.TextWordWrap, self.text)
        h = max(44, round(box.height()) + 22)
        self.setGeometry((self.parent().width() - w) // 2, self.parent().height() - h - 4, w, h)

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(theme.colour("ink"))
        q.drawRoundedRect(QRectF(self.rect()), 6, 6)
        q.setFont(theme.font(15))
        q.setPen(theme.colour("on"))
        m = QFontMetricsF(theme.font(15, True))
        more = m.horizontalAdvance(self.extra) + 24 if self.extra else 0
        q.drawText(QRectF(18, 0, self.width() - 36 - more, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, self.text)
        if self.extra:
            q.setFont(theme.font(15, True))
            q.drawText(QRectF(0, 0, self.width() - 18, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.extra)
        if self.busy:
            w = self.width() - 36
            if self.share is None:
                x = (time.time() * .7 % 1.3 - .3) * w
                q.fillRect(QRectF(18 + max(x, 0), self.height() - 6, max(min(x + .3 * w, w) - max(x, 0), 0), 1.5), theme.colour("on"))
            else:
                q.fillRect(QRectF(18, self.height() - 6, w * self.share, 1.5), theme.colour("on"))

    def mouseReleaseEvent(self, _):
        if self.act:
            self.act()
            self.hide()
        elif not self.busy:
            self.hide()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.memory, self.work = Memory(), Worker()
        theme.use(self.memory["dark"])
        self.pr = self.found = self.drawing = self.release_made = self.trial = None
        self.undo_, self.redo_, self.saved, self.loading, self.drawing_no, self.seq = [], [], True, 0, 0, 0
        self.measuring, self.first_face, self.stale, self.pick_face = False, None, True, None
        self.stage, self.pages, self.seen, self.tour = "part", [], None, None
        self.watcher = hints.Watcher(self.explain)
        self.setup = self.read_setup()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(1120, 680)
        here = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1500, here.width() - 40), min(940, here.height() - 60))
        self.setAcceptDrops(True)
        self.watch = QFileSystemWatcher(self)
        self.watch.fileChanged.connect(lambda _: self.watch_timer.start())
        self.watch_timer, self.draw_timer, self.render_timer = QTimer(self, interval=900, singleShot=True), QTimer(self, interval=200, singleShot=True), QTimer(self, interval=0, singleShot=True)
        self.watch_timer.timeout.connect(self.reload_if_changed)
        self.draw_timer.timeout.connect(self.draw)
        self.render_timer.timeout.connect(self.render_now)
        self.actions_()
        self.build()
        self.welcome()

    # ---------- putting the window together ----------
    def actions_(self):
        for keys, fn in ((QKeySequence.StandardKey.Open, self.ask_open), (QKeySequence.StandardKey.Save, self.save), (QKeySequence.StandardKey.Undo, self.undo), (QKeySequence.StandardKey.Redo, self.redo),
                         ("F5", lambda: self.reload(True)), ("Ctrl+K", self.find), ("F1", self.find), ("Escape", self.back), ("Alt+Left", self.back)):
            a = QAction(self)
            a.setShortcut(keys)
            a.triggered.connect(lambda _=False, fn=fn: fn())
            self.addAction(a)
        for i, s in enumerate(STAGES):
            a = QAction(self)
            a.setShortcut(f"Ctrl+{i + 1}")
            a.triggered.connect(lambda _=False, s=s: self.pr and self.go(s))
            self.addAction(a)

    def build(self):
        app = QApplication.instance()
        app.setFont(theme.font(15))
        app.setPalette(theme.palette())
        app.setStyleSheet(theme.sheet())
        page = QWidget()
        page.setObjectName("page")
        # along the top
        self.file_word, self.company_word = Tool("File", self.file_menu, menu=True, frame=False), Tool("Company setup", self.open_company, frame=False)
        self.find_word, self.help_word = Tool("Find anything", self.find, key="Ctrl K", wide=182), Tool("Help", self.help_menu, menu=True, frame=False)
        self.stage_words = {s: Stage(f"{n}  {t}", lambda s=s: self.go(s), hints.STAGES[s]) for n, (s, t) in enumerate(zip(STAGES, ("Part", "Check", "Making", "Drawing", "Files")), 1)}
        self.stage_row = row(*self.stage_words.values(), gap=14)
        left = row(self.file_word, self.company_word, None, gap=4, wide=270)
        right = row(None, self.find_word, self.help_word, gap=6, wide=270)
        top = QHBoxLayout()
        top.setContentsMargins(20, 10, 22, 0)
        self.stage_row.setFixedHeight(34)
        for x in (left, None, self.stage_row, None, right):
            top.addStretch(1) if x is None else top.addWidget(x, 0, Qt.AlignmentFlag.AlignVCenter)
        # the picture
        self.sheet_view = SheetView()
        if hasattr(self, "viewer"):
            self.viewer.setParent(None)             # the same view carries on when the colours change
        else:
            self.viewer = Viewer()
            self.viewer.picked.connect(self.face_picked)
            self.viewer.pressed.connect(self.balloon_pressed)
        self.sheet_view.clicked.connect(self.sheet_clicked)
        self.views = QStackedWidget()
        self.views.addWidget(self.viewer)
        self.views.addWidget(self.sheet_view)
        self.toast = Toast(self.views)
        # under it
        self.cap_a, self.cap_b = plain("", True, "ink"), plain("")
        self.slide = QSlider(Qt.Orientation.Horizontal)
        self.slide.setRange(2, 98)
        self.slide.setValue(50)
        self.slide.setFixedWidth(150)
        self.slide.setAccessibleName("Where the part is cut")
        self.slide.valueChanged.connect(lambda v: self.viewer.section(True, v / 100))
        self.slide.hide()
        self.tools = {n: Tool(n, fn, menu=n == "Views") for n, fn in (("Fit", self.fit), ("Views", self.view_menu), ("Numbers", self.toggle_numbers), ("Section", self.toggle_section), ("Measure", self.toggle_measure))}
        self.foot = plain("")                       # what the thing under the pointer does
        self.foot.setFixedHeight(34)
        self.foot.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.foot.setContentsMargins(32, 0, 32, 0)
        for x in (self.file_word, self.company_word, self.find_word, self.help_word, *self.stage_words.values(), *self.tools.values()):
            self.watcher.watch(x, hints.of(x, ""))
        cap = QVBoxLayout()
        cap.setSpacing(0)
        cap.addWidget(self.cap_a)
        cap.addWidget(self.cap_b)
        under = QHBoxLayout()
        under.setContentsMargins(0, 8, 0, 10)
        under.setSpacing(6)
        under.addLayout(cap)
        under.addStretch(1)
        under.addWidget(self.slide, 0, Qt.AlignmentFlag.AlignTop)
        for t in self.tools.values():
            under.addWidget(t, 0, Qt.AlignmentFlag.AlignTop)
        mid = QVBoxLayout()
        mid.setSpacing(0)
        mid.addWidget(self.views, 1)
        mid.addLayout(under)
        # beside it
        self.column = Column()
        body = QHBoxLayout()
        body.setContentsMargins(32, 12, 44, 0)
        body.setSpacing(52)
        body.addLayout(mid, 1)
        body.addWidget(self.column)
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addLayout(top)
        v.addLayout(body, 1)
        v.addWidget(hairline(None))
        v.addWidget(self.foot)
        self.setCentralWidget(page)
        theme.frame_colour(self)
        self.viewer.setFocus()

    def welcome(self):
        """Before a part is open: the sample part stands in the light, ready to be turned."""
        from . import stage_part
        self.stage, self.pages = "part", [(stage_part.start, ())]
        self.stage_row.hide()
        self.render()

        def work(_):
            p = Project.from_step(SAMPLE).part
            return p, mesh_of(p)

        def done(r):
            if not self.pr and not self.loading:
                self.viewer.set_part(*r)
        self.work.run(work, done, lambda e: None)

    # ---------- pages ----------
    def hush(self):
        """A finished message has been read once the user moves on."""
        if self.toast.isVisible() and not self.toast.busy:
            self.toast.hide()

    def go(self, stage):
        """Open a stage at its first page."""
        self.hush()
        from . import stage_check, stage_drawing, stage_files, stage_making, stage_part
        self.stage = stage
        self.drop_trial()
        self.pages = [({"part": stage_part, "check": stage_check, "making": stage_making, "drawing": stage_drawing, "files": stage_files}[stage].root, ())]
        self.measure_off()
        self.views.setCurrentWidget(self.sheet_view if stage == "drawing" else self.viewer)
        self.show_tools()
        if stage == "drawing" and self.stale:
            self.draw()
        self.render()

    def open(self, fn, *a):
        self.hush()
        self.drop_trial()
        self.pages.append((fn, a))
        self.render()

    def swap(self, fn, *a):
        self.drop_trial()
        self.pages[-1] = (fn, a)
        self.render()

    def back(self):
        if self.tour:
            return self.tour.leave()
        self.drop_trial()
        self.pick_face = None
        if len(self.pages) > 1:
            self.pages.pop()
        self.render()

    def render(self):
        self.render_timer.start()

    def render_now(self):
        """Build the page on show again from what is known now."""
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton and self.isActiveWindow():
            return QTimer.singleShot(30, self.render)               # never pull a button away from under a click
        self.headings()
        fn, a = self.pages[-1]
        p = Page(WIDE)
        self.seen = p
        fn(self, p, *a)
        key = hints.page_key(self.stage, fn, bool(self.pr.process)) if self.pr else "start"
        for part in (p.body, p.foot):
            for x in part.findChildren(QWidget):
                if isinstance(x, (QAbstractButton, Field, Long, Pick)) and (said := hints.of(x, key)):
                    self.watcher.watch(x, said)
        self.about = hints.PAGES.get(key, "")
        self.explain(None)
        self.column.show_page(p, (fn.__name__, a))

    def explain(self, words):
        """The line at the foot: what the thing under the pointer does, or what this page is for."""
        words = words or getattr(self, "about", "")
        self.foot.setText(elide(words, theme.font(15), self.width() - 70))
        self.foot.setAccessibleName(words)

    def headings(self):
        on = bool(self.pr)
        self.stage_row.setVisible(on)
        self.show_tools()
        if not on:
            self.cap_a.setText("")
            self.cap_b.setText("")
            self.setWindowTitle(APP_NAME)
            return
        pr, p, f = self.pr, self.pr.part, self.found
        j = pr.job
        self.setWindowTitle(f"{j['title'] or p.name}{'' if self.saved else ', not saved'} – {APP_NAME}")
        self.cap_a.setText(f"{j['title'] or p.name}{', revision ' + j['revision'] if j['revision'] else ''}")
        size = f"Ø{number(p.width, 1)} × {number(p.length, 1)} mm" if p.family == "turned" else f"{number(p.length, 1)} × {number(p.width, 1)} × {number(p.height, 1)} mm"
        self.cap_b.setText(", ".join(x for x in (pr.material and pr.material["name"], pr.process and one(processes.all()[pr.process].name), size) if x))
        for s, w in self.stage_words.items():
            w.setChecked(s == self.stage)
        self.stage_words["part"].mark(not pr.process)
        self.stage_words["check"].mark(bool(f and f.must))
        for s in ("making", "drawing", "files"):
            self.stage_words[s].mark(False)

    def show_tools(self):
        three = self.views.currentWidget() is self.viewer
        for n, t in self.tools.items():
            t.setVisible(bool(self.pr) and (three or n == "Fit"))
        self.tools["Section"].on, self.tools["Numbers"].on = self.viewer.cut is not None, self.viewer.tags
        self.tools["Section"].update()
        self.slide.setVisible(bool(self.pr) and three and self.viewer.cut is not None)

    # ---------- what the picture shows ----------
    def scene(self, features=(), marks=(), lines=(), paint=None, dims=False, letters=(), pose=None, blocks=(), look=None, close=False):
        """Each page says what should be seen. Nothing moves when a page is only drawn again."""
        v = self.viewer
        if not self.pr or not v.part:
            return
        key = (self.stage, len(self.pages), self.pages[-1][0].__name__, repr(self.pages[-1][1]), id(v.part), pose, look)
        fresh = key != getattr(self, "scene_key", None)
        self.scene_key = key
        if pose != getattr(self, "pose", None) and not self.trial:
            self.pose = pose
            v.painted = {}
            v.stand(pose, first=False)
            v.before = None
            v.view("corner", fly=False)
        v.marks, v.lines, v.letters, v.dims = list(marks), list(lines), list(letters), dims
        v.paint(paint or {}, redraw=False)
        if blocks or v.blocks:
            v.set_blocks(list(blocks))
            if fresh:
                v.view("corner", fly=False)
        if fresh:
            (v.look_at(list(features), close) if features else v.back())
        v.refresh()

    def fit(self):
        (self.viewer if self.views.currentWidget() is self.viewer else self.sheet_view).fit()

    def menu_at(self, word, items, up=False):
        m = QMenu(self)
        m.setFont(theme.font(15))
        for i in items:
            if i is None:
                m.addSeparator()
                continue
            if isinstance(i[1], list):
                s = m.addMenu(i[0])
                s.setFont(theme.font(15))
                for t, fn in i[1]:
                    s.addAction(t).triggered.connect(lambda _=False, fn=fn: fn())
                s.setEnabled(bool(i[1]))
                continue
            text, fn, *on = i
            a = m.addAction(text)
            a.setEnabled(not on or bool(on[0]))
            a.triggered.connect(lambda _=False, fn=fn: fn())
        at = word.mapToGlobal(QPoint(-12, -m.sizeHint().height() - 4 if up else word.height() + 4))
        m.exec(at)

    def view_menu(self):
        v = self.viewer
        self.menu_at(self.tools["Views"], [(t, lambda n=n: v.view(n)) for t, n in (("From a corner", "corner"), ("From above", "top"), ("From below", "below"), ("From the front", "front"), ("From the right", "side"), ("From the back", "back"))], up=True)

    def toggle_numbers(self):
        self.viewer.tags = not self.viewer.tags
        self.tools["Numbers"].on = self.viewer.tags
        self.tools["Numbers"].update()
        self.viewer.update()

    def toggle_section(self):
        on = self.viewer.cut is None
        self.tools["Section"].on = on
        self.tools["Section"].update()
        self.viewer.section(on, self.slide.value() / 100)
        self.show_tools()

    def toggle_measure(self):
        if self.measuring:
            self.measure_off()
            self.render()
        else:
            self.measuring, self.first_face = True, None
            self.tools["Measure"].on = True
            self.viewer.note = "Click a face, then another one"
        self.tools["Measure"].update()
        self.viewer.update()

    def measure_off(self):
        if self.measuring:
            self.measuring, self.first_face, self.viewer.note, self.tools["Measure"].on = False, None, "", False
            self.scene_key = None
            self.tools["Measure"].update()

    def balloon_pressed(self, key):
        from . import stage_check
        if self.stage == "check" and isinstance(key, str):
            self.open(stage_check.item, key)

    def face_picked(self, i, _):
        from . import stage_check
        if not self.pr or self.trial:
            return
        if self.measuring:
            return self.measure_face(i)
        if self.pick_face:
            if i >= 0:
                fn, self.pick_face, self.viewer.note = self.pick_face, None, ""
                fn(i)
            return
        own = next((f for f in self.pr.part.features if i >= 0 and i in (*f.faces, *f.info.get("walls", ()))), None)
        if own:
            if self.pages[-1][0] is stage_check.feature:
                self.swap(stage_check.feature, own.id)
            else:
                self.open(stage_check.feature, own.id)

    def measure_face(self, i):
        from ..core.geo import distance
        v = self.viewer
        if i < 0:
            self.first_face, v.lines, v.note = None, [], "Click a face, then another one"
            return v.paint({})
        f = self.pr.part.faces[i]
        if self.first_face is None or self.first_face is f:
            self.first_face, v.lines, v.marks, v.dims = f, [], [], False
            v.note = f"{face_words(f)}. Now click a second face"
            v.paint({f.i: "#9AA0A6"})
        else:
            g, self.first_face = self.first_face, None
            d, a, b = distance(g.face, f.face)
            v.lines, v.note = [(a, b, number(d, 4))], between_words(g, f, d)
            v.paint({g.i: "#9AA0A6", f.i: "#9AA0A6"})
        v.update()

    # ---------- opening ----------
    # ---------- finding the way ----------
    def find(self, text=""):
        if not self.tour:
            guide.find(self, text)

    def help_menu(self):
        always = self.memory["greet"] == "always"
        self.menu_at(self.help_word, [("Take the tour", self.start_tour), ("Find anything\tCtrl+K", self.find), ("Read the full help page", self.help), None,
                                      ("Stop offering the tour at every start" if always else "Offer the tour at every start", lambda: self.memory.keep(greet="never" if always else "always"))])

    def open_sample(self):
        self.open_path(SAMPLE)

    def start_tour(self):
        """Opens the sample, then shows the way round on it."""
        if self.tour:
            return
        if self.pr and not self.may_leave():
            return
        self.saved, self.touring = True, True
        self.open_path(SAMPLE)

    def tour_over(self):
        self.tour, self.saved = None, True          # the sample is nobody's work, so closing it asks nothing
        self.undo_, self.redo_ = [], []
        self.greeted()
        self.render()

    def greeted(self):
        if self.memory["greet"] == "first":
            self.memory.keep(greet="never")

    def suggest(self, p, stage):
        """One thing worth doing on this step, if there is one. It can be waved away."""
        tip = next((t for t in advise.tips(self.pr, self.found, self.setup, self.saved, bool(self.release_made), self.memory["hidden"]) if t.stage == stage), None)
        if not tip or self.tour:
            return
        p.head("Worth doing", 30)
        e = p.entry(tip.title, tip.why, lambda: guide.by_id(tip.topic).act(self), gap=6, strong=False)
        e.setProperty("hint", "Takes you to the place where you can do it.")
        p.add(Word("Not now", lambda: (self.memory.keep(hidden=[*self.memory["hidden"], tip.id]), self.render())), 4)

    def ask_open(self):
        near = str(Path(self.memory["recent"][0]).parent) if self.memory["recent"] else str(Path.home())
        f, _ = QFileDialog.getOpenFileName(self, "Open a part or a saved job", near, f"Parts and jobs (*{' *'.join(OPENS)});;All files (*)")
        if f:
            self.open_path(f)

    def open_path(self, path, step=None):
        if not self.may_leave():
            return
        path = str(path)
        self.load(lambda: Project.open(path, step) if path.lower().endswith(ENDING) else Project.from_step(path), f"Reading {Path(path).name} and measuring every face", path)

    def load(self, make, words, path=None):
        self.loading += 1
        mine = self.loading
        self.busy(words)

        def work(_):
            pr = make()
            return pr, mesh_of(pr.part), todo.look(pr)

        def done(r):
            if mine == self.loading:
                self.opened(*r, path)

        def failed(e):
            self.toast.hide()
            if isinstance(e, StepMoved):
                return self.find_step(e)
            self.say(str(e) if isinstance(e, (step_io.CannotRead, ValueError)) else f"This file could not be opened ({type(e).__name__}). Nothing else has changed.", bad=True)
        self.work.run(work, done, failed)

    def find_step(self, e):
        if QMessageBox.question(self, "The CAD file has moved", f"{e}\n\nThis job was made from {e.step}. Show where the file is now?") == QMessageBox.StandardButton.Yes:
            f, _ = QFileDialog.getOpenFileName(self, "Where is the CAD file now?", "", "CAD files (*.step *.stp *.iges *.igs)")
            if f:
                self.open_path(e.project_file, f)

    def opened(self, pr, mesh, found, path=None):
        self.toast.hide()
        self.pr, self.found, self.drawing, self.release_made, self.undo_, self.redo_, self.stale, self.trial, self.pose, self.scene_key = pr, found, None, None, [], [], True, None, None, None
        if not pr.file and self.memory["drawn_by"]:
            pr.job["drawn_by"] = self.memory["drawn_by"]
        self.saved = bool(pr.file)
        if path and rules.DATA not in Path(path).parents:
            self.memory.keep(recent=([path] + [p for p in self.memory["recent"] if p != path])[:8])
        self.viewer.part = None
        self.viewer.set_part(pr.part, mesh)
        self.tools["Section"].on = False
        self.sheet_view.set_drawing(None)
        self.watch_step()
        self.go("check" if pr.process else "part")
        self.viewer.setFocus()
        if getattr(self, "touring", False):
            self.touring = False
            if path and Path(path) == SAMPLE:
                self.tour = Tour(self)
        elif path:
            self.greeted()                          # someone who opens a part has found the way in
        if getattr(pr, "changed_since_saved", False):
            self.say("The CAD file has changed since this job was saved. Everything has been measured again.")
        if pr.lost_fixes:
            self.say(f"A repair no longer fits the new CAD, so the repairs were taken off. {pr.lost_fixes}", bad=True)

    def choose_body(self, name):
        if name == self.pr.body:
            return
        old = self.pr.snapshot()

        def make():
            old.job = {**old.job, "title": ""}
            for k in ("targets", "tolerances", "threads", "confirmations", "answers", "approval"):
                setattr(old, k, {})                 # these belong to the other part
            old.datums, old.geometry, old.revisions = [], [], []
            old.drawing = {**old.drawing, "extra": [], "notes": None}
            old.file = None
            old.choose_body(name)
            return old
        self.load(make, f"Measuring {name}")

    def watch_step(self):
        if self.watch.files():
            self.watch.removePaths(self.watch.files())
        if self.pr and self.pr.step and Path(self.pr.step).is_file():
            self.watch.addPath(self.pr.step)

    def reload_if_changed(self):
        self.watch_step()                           # many programs save by replacing the file, which ends the old watch
        if self.pr and self.pr.changed_on_disk():
            self.reload()

    def reload(self, asked=False):
        """The CAD was saved again: measure it, keep every setting, and show what is different."""
        from . import stage_part
        if not self.pr or not self.pr.step:
            return
        if asked and not self.pr.changed_on_disk():
            return self.say("The CAD file has not changed since it was read.")
        old, new = self.pr, self.pr.snapshot()
        self.busy("The CAD file changed. Measuring it again")

        def work(_):
            new.reload()
            return compare.compare(old.part, new.part), mesh_of(new.part), todo.look(new)

        def done(r):
            diff, mesh, found = r
            self.toast.hide()
            if self.pr is not old:
                return
            self.pr, self.found, self.stale, self.release_made, self.trial = new, found, True, None, None
            self.undo_, self.redo_, self.saved = [], [], False
            self.viewer.set_part(new.part, mesh, keep_view=True)
            self.pose = None
            if max(abs(a - b) for a, b in zip((*old.part.lo, *old.part.hi), (*new.part.lo, *new.part.hi))) > .02 * max(new.part.hi - new.part.lo):
                self.viewer.fit()
            self.watch_step()
            if new.lost_fixes:
                self.say(f"A repair no longer fits the new CAD, so the repairs were taken off. {new.lost_fixes}", bad=True)
            if diff.same:
                self.say("CAD read again. Nothing about its shape changed.")
                return self.go(self.stage)
            self.go("part")
            self.open(stage_part.changes, diff, "Since it was last read")
        self.work.run(work, done, lambda e: self.say(f"The new CAD file could not be read, so the earlier one is still shown. {e}", bad=True))

    def compare_with(self):
        """Open an earlier version beside this one."""
        from . import stage_part
        f, _ = QFileDialog.getOpenFileName(self, "Choose the earlier version", str(Path(self.pr.step).parent) if self.pr.step else "", "CAD files (*.step *.stp *.iges *.igs)")
        if not f:
            return
        new, body = self.pr.part, self.pr.body
        self.busy(f"Comparing with {Path(f).name}")

        def work(_):
            p = Project()
            p.load_step(f, body)
            now = self.pr.snapshot().part
            kept = [x.id for x in now.features]
            d = compare.compare(p.part, now)
            for x, i in zip(now.features, kept):    # comparing names them after the old part. Put this part's own numbers back
                x.id = i
            return d
        self.work.run(work, lambda d: (self.toast.hide(), self.pr and self.pr.part is new and (self.go("part"), self.open(stage_part.changes, d, f"Since {Path(f).name}"))),
                      lambda e: self.say(f"That file could not be compared. {e}", bad=True))

    # ---------- changing the job ----------
    def change(self, edit, quiet=False):
        """Every edit comes through here."""
        if not self.pr:
            return
        before = self.pr.settings()
        edit(self.pr)
        now = self.pr.settings()
        if now == before:
            return
        if self.pr.approval and any(now[k] != before[k] for k in now if k not in ("approval", "files")):
            self.pr.approval = {}                   # what was approved is no longer what this is
        self.undo_ = (self.undo_ + [before])[-100:]
        self.redo_ = []
        self.touched()

    def touched(self):
        self.saved, self.stale = False, True
        self.headings()
        self.think()

    def think(self):
        """Check everything again away from the window, then show it."""
        self.seq += 1
        mine, pr, copy_ = self.seq, self.pr, self.pr.snapshot()

        def work(_):
            return todo.look(copy_) if mine == self.seq else None

        def done(f):
            if f is None or mine != self.seq or self.pr is not pr:
                return
            self.found = f
            if copy_.part is pr.part:
                pr._plan, pr._pull, pr._flat = copy_._plan, copy_._pull, copy_._flat
            if self.stage == "drawing":
                self.draw_timer.start()
            self.render()
        self.work.run(work, done, lambda e: self.say(f"The checks could not be finished ({type(e).__name__}: {e}).", bad=True))

    def rework(self, make, words, done=None):
        """A change to the shape itself. make(copy) runs away from the window; the result replaces the job."""
        old, new, before = self.pr, self.pr.snapshot(), self.pr.settings()
        self.busy(words)

        def work(_):
            make(new)
            return mesh_of(new.part), todo.look(new)

        def finished(r):
            self.toast.hide()
            if self.pr is not old:
                return
            self.take(new, r[0], r[1])
            self.undo_ = (self.undo_ + [before])[-100:]
            self.redo_ = []
            if done:
                done()
            self.render()
        self.work.run(work, finished, lambda e: self.say(str(e), bad=True))

    def take(self, new, mesh, found):
        new.approval = {}
        self.pr, self.found, self.saved, self.stale, self.trial, self.pose, self.scene_key = new, found, False, True, None, None, None
        self.viewer.set_part(new.part, mesh, keep_view=True)

    # ---------- trying a repair ----------
    def try_fix(self, step):
        """Make the repair on a copy and show it. Nothing is kept until the button is pressed."""
        if self.trial and self.trial.get("step") == step:
            return
        new = self.pr.snapshot()
        self.trial = mine = dict(step=step, state="working")

        def work(_):
            if self.trial is not mine:
                return None
            made = new.fix(step)
            return made, mesh_of(new.part), todo.look(new)

        def done(r):
            if r is None or self.trial is not mine:
                return
            mine.update(state="ready", made=r[0], mesh=r[1], found=r[2], pr=new)
            self.viewer.set_part(new.part, r[1], keep_view=True)
            self.render()

        def failed(e):
            if self.trial is mine:
                mine.update(state="failed", why=str(e))
                self.render()
        self.work.run(work, done, failed)

    def keep_trial(self):
        t, before = self.trial, self.pr.settings()
        if not t or t["state"] != "ready":
            return
        self.trial = None
        self.pr, self.found, self.saved, self.stale, self.scene_key = t["pr"], t["found"], False, True, None
        self.pr.approval = {}
        self.undo_ = (self.undo_ + [before])[-100:]
        self.redo_ = []
        self.say("Changed on a copy. The CAD file itself is untouched.", act=("Undo", self.undo))
        self.render()

    def drop_trial(self):
        if self.trial:
            shown = self.trial.get("state") == "ready"
            self.trial = None
            if shown:
                self.viewer.set_part(self.pr.part, keep_view=True)
            self.scene_key = None

    def undo(self):
        self.step_back(self.undo_, self.redo_, "Nothing to undo.")

    def redo(self):
        self.step_back(self.redo_, self.undo_, "Nothing to redo.")

    def step_back(self, take, give, none):
        w = QApplication.focusWidget()
        if hasattr(w, "undo") and hasattr(w, "isModified") and w.isModified():
            return w.undo() if take is self.undo_ else w.redo()     # typing in a box: undo the typing first
        if not take or not self.pr:
            return self.say(none) if self.pr else None
        self.drop_trial()
        now, then = self.pr.settings(), take.pop()
        give.append(now)
        if [f["step"] for f in now["fixes"]] == [f["step"] for f in then["fixes"]]:
            self.pr.restore(then)
            return self.touched()
        undo, redo = self.undo_, self.redo_                         # the shape changes back, so it is measured again

        def keep():
            self.undo_, self.redo_ = undo, redo
        self.rework(lambda p: p.restore(then), "Putting the shape back", keep)

    # ---------- the drawing ----------
    def draw(self):
        if not self.pr or not self.stale or self.stage != "drawing":
            return
        self.stale = False
        copy_ = self.pr.snapshot()
        mine = self.drawing_no = self.drawing_no + 1
        if not self.drawing:
            self.sheet_view.note = "Drawing the part"
            self.sheet_view.update()

        def done(d):
            if mine == self.drawing_no:
                self.drawing = d
                self.sheet_view.set_drawing(d)
                self.render()

        def failed(e):
            if mine == self.drawing_no:
                self.sheet_view.note = "This part could not be drawn."
                self.sheet_view.set_drawing(None)
                self.say(f"The drawing could not be made ({type(e).__name__}: {e}).", bad=True)
        self.work.run(lambda _: drawing.build(copy_), done, failed)

    def sheet_clicked(self, key):
        from . import stage_drawing
        self.sheet_view.highlight(key)
        if "." in key:
            (self.swap if self.pages[-1][0] is stage_drawing.size else self.open)(stage_drawing.size, key)

    # ---------- the company ----------
    def read_setup(self):
        p = self.memory["setup"] or str(USER / f"company{company.ENDING}")
        try:
            return company.load(p) if Path(p).is_file() else company.new()
        except company.BadSetup as e:
            QTimer.singleShot(0, lambda e=e: self.say(f"Your setup could not be read, so the standard values are used. {e}", bad=True))
            return company.new()

    def setup_path(self):
        return Path(self.memory["setup"] or USER / f"company{company.ENDING}")

    def open_company(self, part=None):
        from .setupview import SetupView
        v = SetupView(self)
        if part:
            v.show_part(part)
        v.exec()

    def set_process(self, pid, supplier=None):
        self.change(lambda p: (p.set_process(pid), company.apply(self.setup, p, supplier)))

    def check_folder(self):
        from .folderview import FolderView
        FolderView(self).exec()

    def read_results(self):
        """A filled-in inspection sheet says what the workshop really holds."""
        from . import stage_files
        f, _ = QFileDialog.getOpenFileName(self, "Open a filled-in inspection sheet", self.memory["out"] or "", "Inspection sheets (*.xlsx)")
        if not f:
            return
        try:
            got = learn.read(f)
            USER.mkdir(parents=True, exist_ok=True)
            learn.keep(got, USER / "measured.json")
        except (learn.NotFilled, OSError) as e:
            return self.say(str(e), bad=True)
        self.open(stage_files.measured, Path(f).name, got)

    # ---------- files ----------
    def out_folder(self):
        if self.memory["out"] and Path(self.memory["out"]).is_dir():
            return self.memory["out"]
        near = Path(self.pr.step).parent if self.pr and self.pr.step else Path.home()
        return str(near if rules.DATA not in near.parents else HOME / "Files for the workshop")

    def release(self, concession=None, draft=False):
        pr, folder = self.pr.snapshot(), self.out_folder()
        pr.files = pr.files or {"step": True, "drawing_pdf": True}
        settings = self.pr.settings()
        self.busy("Writing the files and comparing each one with the CAD")

        def done(r):
            self.toast.hide()
            r.settings = settings
            self.release_made = r
            self.go("files")

        def failed(e):
            self.say(f"The files could not be made. {'The folder cannot be written to. Choose another one.' if isinstance(e, PermissionError) else e}", bad=True)
            self.render()
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return failed(e)
        self.work.run(lambda tell: exporters.release(pr, folder, None, concession, tell, draft), done, failed, lambda t, share: self.busy(t, share))

    def open_outside(self, p):
        os.startfile(p)

    def save(self, anew=False):
        if not self.pr:
            return False
        path = self.pr.file
        if not path or anew:
            near = Path(self.pr.step).parent if self.pr.step and rules.DATA not in Path(self.pr.step).parents else Path.home()
            path, _ = QFileDialog.getSaveFileName(self, "Save this job", str(near / (drawing.safe_name(self.pr) + ENDING)), f"Jobs (*{ENDING})")
            if not path:
                return False
        try:
            self.pr.save(path)
        except OSError as e:
            self.say(f"The job could not be saved. {e}", bad=True)
            return False
        self.saved = True
        self.memory.keep(recent=([path] + [p for p in self.memory["recent"] if p != path])[:8])
        self.headings()
        self.say(f"Saved as {Path(path).name}.")
        return True

    def file_menu(self):
        have = bool(self.pr)
        recent = [(Path(p).name, lambda p=p: self.open_path(p)) for p in self.memory["recent"] if Path(p).is_file()]
        samples = [(p.stem, lambda p=p: self.open_path(p)) for p in sorted((rules.DATA / "samples").glob("*.step"))]
        self.menu_at(self.file_word, [("Open\tCtrl+O", self.ask_open), ("Open again", recent), ("Samples", samples), None,
                                      ("Save\tCtrl+S", self.save, have), ("Save as", lambda: self.save(True), have), None,
                                      ("Undo\tCtrl+Z", self.undo, self.undo_), ("Redo\tCtrl+Y", self.redo, self.redo_), None,
                                      ("Read the CAD file again\tF5", lambda: self.reload(True), have and self.pr.step), ("Compare with an earlier version", self.compare_with, have), ("Read a filled-in inspection sheet", self.read_results, have), None,
                                      ("Check a whole folder", self.check_folder), None,
                                      ("Light page" if theme.dark() else "Dark page", lambda: QTimer.singleShot(0, self.switch_theme)), ("Close this part", self.close_part, have)])

    def help(self):
        p = HOME / "README.html"
        self.open_outside(str(p)) if p.exists() else self.say("The help file is missing from the program folder.", bad=True)

    def close_part(self):
        if self.may_leave():
            self.pr = self.found = self.drawing = None
            self.saved, self.loading = True, 0
            self.watch_step()
            self.views.setCurrentWidget(self.viewer)
            self.viewer.clear()
            self.welcome()

    # ---------- telling the user ----------
    def busy(self, words, share=None):
        self.toast.say(words, share, busy=True)

    def say(self, words, bad=False, act=None):
        self.toast.say(words, stay=bad, act=act)

    def switch_theme(self):
        self.memory.keep(dark=not self.memory["dark"])
        theme.use(self.memory["dark"])
        sheet, stage, pages = self.sheet_view.drawing, self.stage, self.pages
        self.build()
        if self.viewer.part:
            self.viewer.paint({})
        self.sheet_view.set_drawing(sheet)
        self.stage, self.pages, self.scene_key, self.pose = stage, pages, None, None
        self.views.setCurrentWidget(self.sheet_view if stage == "drawing" and self.pr else self.viewer)
        self.render()

    # ---------- window events ----------
    def may_leave(self):
        if not self.pr or self.saved or not self.undo_:
            return True
        b = QMessageBox(self)
        b.setWindowTitle("Save this job?")
        b.setText(f"The settings for {self.pr.job['title'] or self.pr.part.name} have not been saved.")
        keep, drop = b.addButton("Save", QMessageBox.ButtonRole.AcceptRole), b.addButton("Do not save", QMessageBox.ButtonRole.DestructiveRole)
        b.addButton("Stay here", QMessageBox.ButtonRole.RejectRole)
        b.exec()
        return self.save() if b.clickedButton() is keep else b.clickedButton() is drop

    def closeEvent(self, e):
        if self.may_leave():
            self.work.pool.clear()
            self.work.pool.waitForDone(4000)
            self.viewer.free()
            e.accept()
        else:
            e.ignore()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.explain(None)
        if self.toast.isVisible():
            self.toast.place()

    def dragEnterEvent(self, e):
        if any(u.toLocalFile().lower().endswith(OPENS) for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.open_path(next(u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(OPENS)))


def one(name):
    """A name in the middle of a line: CNC keeps its capitals, Bent does not."""
    return name if name[1:2].isupper() else name[0].lower() + name[1:]


def face_words(f):
    import math
    return {"plane": "Flat face", "cylinder": f"Round face, Ø{number(2 * (f.r or 0))}", "cone": f"Cone, {number(math.degrees(2 * (f.semi or 0)))}° across", "sphere": f"Ball face, Ø{number(2 * (f.r or 0))}"}.get(f.kind, "Curved face")


def between_words(g, f, d):
    import math

    from ..core.geo import parallel, same_line
    words = f"{number(d, 4)} mm at the closest"
    if g.kind == f.kind == "plane":
        a = math.degrees(math.acos(min(abs(float(np.dot(g.n, f.n))), 1)))
        words = f"{number(d, 4)} mm apart, parallel" if a < 1e-4 else f"{words}, {number(a)}° between the faces"
    elif g.kind == f.kind == "cylinder" and parallel(g.d, f.d, 1e-6):
        w = f.p - g.p
        gap = float(np.linalg.norm(w - np.dot(w, g.d) * g.d))
        words += ", same axis" if same_line(g.p, g.d, f.p, f.d, 1e-5) else f", {number(gap, 4)} mm between centre lines"
    return words


def crash(kind, value, tb):
    """An unexpected fault: keep the window, save what is open, and say so."""
    text = "".join(traceback.format_exception(kind, value, tb))
    print(text, file=sys.stderr)
    try:
        USER.mkdir(parents=True, exist_ok=True)
        with open(USER / "faults.txt", "a", encoding="utf-8") as f:
            f.write(text + "\n")
        w = next((w for w in QApplication.topLevelWidgets() if isinstance(w, Window)), None)
        if w:
            saved = ""
            if w.pr and w.undo_:
                w.pr.save(USER / f"rescued{ENDING}")
                saved = f" A copy of this job was kept in {USER / ('rescued' + ENDING)}."
            w.say(f"Something went wrong inside the program ({kind.__name__}).{saved} Details are in {USER / 'faults.txt'}.", bad=True)
    except Exception:
        traceback.print_exc()


def self_test(app, folder):
    """Firstoff.exe --self-test FOLDER: make every file for every sample through the real window, and write down how it went."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    lines, good = [], True
    w = Window()
    w.memory.file, w.memory["out"] = folder / "settings.json", str(folder)
    w.show()

    def wait(until):
        settled = 0
        while settled < 30:                         # quiet for a moment, so a picture shows the finished screen
            app.processEvents()
            time.sleep(.01)
            settled = 0 if w.work.live or w.draw_timer.isActive() or w.render_timer.isActive() or w.viewer.fly.state() != w.viewer.fly.State.Stopped or not until() else settled + 1
    for path in sorted((rules.DATA / "samples").glob("*.step")):
        w.saved, w.pr = True, None
        w.open_path(path)
        wait(lambda: w.pr)
        best = processes.suggest(w.pr.part)[0][0]
        w.set_process(best)
        w.change(lambda p: (p.set_material("Mild steel"), p.files.update({k: True for k in ("step", "3mf", "stl", "drawing_pdf", "drawing_dxf", "inspection_xlsx", "report_pdf", "questions_pdf", *(["setup_pdf"] if best in ("milling", "turning") else []))})))
        for i, s in enumerate(STAGES, 1):
            w.go(s)
            wait(lambda: s != "drawing" or w.drawing)
            w.grab().save(str(folder / f"{path.stem} {i}.png"))
        w.release_made = None
        w.release(draft=True)
        wait(lambda: w.release_made)
        for f in w.release_made.files:
            good = good and f.ok
            lines.append(f"{'ok  ' if f.ok else 'BAD '} {path.stem}, {f.kind}: {f.problem or f'{len(f.checks)} comparisons'}")
    w.saved = True
    (folder / "self-test.txt").write_text("\n".join([f"{APP_NAME} {__version__}: {'everything matches' if good else 'PROBLEMS FOUND'}", *lines]), encoding="utf-8")
    w.close()
    return 0 if good else 1


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    sys.excepthook = crash
    icon = Path(__file__).with_name("firstoff.ico")
    app.setWindowIcon(QIcon(str(icon)))
    if "--self-test" in sys.argv:
        sys.exit(self_test(app, sys.argv[sys.argv.index("--self-test") + 1]))
    w = Window()
    w.show()
    theme.frame_colour(w)
    if len(sys.argv) > 1 and Path(sys.argv[1]).is_file():
        w.open_path(sys.argv[1])
    sys.exit(app.exec())


__all__ = ["Window", "main", "clear", "QPointF"]
