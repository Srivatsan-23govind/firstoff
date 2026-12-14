"""Find anything: type what you want in your own words, read the answer, and be taken there."""
import re
from dataclasses import dataclass
from difflib import get_close_matches

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit

from ..core import advise
from ..core.part import NAMES
from . import theme
from .widgets import Go, Panel


@dataclass
class Topic:
    id: str
    title: str
    answer: str
    words: str = ""                 # other words people use for the same thing
    label: str = ""                 # what the button says. Blank: an answer only
    act: object = None
    part: bool = False              # it needs an open part
    stage: str = ""                 # offered first on this stage

    @property
    def line(self):
        """The first sentence, or as many as it takes to say something."""
        out = ""
        for s in re.split(r"(?<=[.?]) ", self.answer):
            out = f"{out} {s}".strip()
            if len(out) > 30:
                break
        return out


def at(stage, page=None):
    """Go to a stage, and to a page inside it."""
    def go(w):
        w.go(stage)
        if page:
            mod, name = page.split(".")
            w.open(getattr(__import__(f"firstoff.ui.stage_{mod}", fromlist=["x"]), name))
    return go


def company(part):
    def go(w):
        w.open_company(part)
    return go


def new_check(w):
    from . import stage_check
    at("check", "check.every")(w)
    stage_check.edit_check(w, None)


TOPICS = [
    # starting
    Topic("open", "Open a part", "Drop a STEP or IGES file anywhere on the window, or choose it from a list. The file is only read, never changed.", "file load import start cad step iges stp igs", "Choose a file", lambda w: w.ask_open(), stage="start"),
    Topic("types", "Which files can I open?", "STEP and IGES, which every CAD program can write. In Fusion use File, Export, STEP. In SolidWorks use File, Save as, STEP. SolidWorks and CATIA files themselves cannot be opened.", "solidworks fusion catia sldprt inventor onshape format export step stl dxf", "Choose a file", lambda w: w.ask_open(), stage="start"),
    Topic("sample", "Try a sample part", "Four example parts come with the program: milled, laser cut and bent. Nothing you do to them matters.", "example demo practice play test", "Open the motor mount", lambda w: w.open_sample(), stage="start"),
    Topic("tour", "Take the tour", "Two minutes on a sample part, showing where everything is.", "tutorial guide learn how to begin help beginner first time lost", "Start the tour", lambda w: w.start_tour(), stage="start"),
    Topic("several", "My file has several parts in it", "One part is checked at a time. Open the file, then choose the part in the line that says One of so many in this file. To check them all in one go, export each part to its own file and check the folder.", "assembly bodies multiple body components", "Go to the part", at("part"), part=True),
    Topic("changed", "I changed my CAD. What now?", "Export it again over the same file. Firstoff notices, measures it again, keeps your settings and lists what is different. F5 does it by hand.", "update new version revision reload refresh again modified", "Read the file again", lambda w: w.reload(True), part=True, stage="part"),
    Topic("safe", "Does it change my CAD file?", "No. Repairs are made on a copy, and the changed shape is written as a new STEP file beside the drawing.", "original overwrite modify damage danger safe where", stage="check"),
    Topic("private", "Is my part sent anywhere?", "No. Everything happens on this computer, and it works without the internet.", "cloud internet upload privacy secret confidential online data"),
    # the part
    Topic("process", "Choose how the part is made", "Milled, laser cut, bent, turned, printed or moulded. It decides which checks are run and which files are made.", "process cnc mill milling laser sheet bend lathe turning printing 3d moulding way manufacture method", "Choose the way", at("part", "part.ways"), part=True, stage="part"),
    Topic("material", "Choose the material", "It is needed for the weight, the estimates and some checks. Add your own under Company setup.", "aluminium steel metal plastic density weight mass", "Go to the part", at("part"), part=True, stage="part"),
    Topic("quantity", "Say how many you need", "The time for setting up is shared between them, and the number is printed on the drawing.", "quantity number batch pieces amount", "Go to the part", at("part"), part=True, stage="part"),
    Topic("accuracy", "How accurate are the measurements?", "Sizes come from the exact CAD surfaces, not from a picture. The main ones are measured again by a second method, and you can see both.", "accurate precise trust correct exact error verify", "See both measurements", at("part", "part.measured"), part=True),
    Topic("inches", "My part was drawn in inches", "The unit is read from the file and everything is shown in millimetres. If the size looks wrong, Check asks you about it.", "inch units mm scale size wrong imperial", "See how the file was read", at("part", "part.mended"), part=True),
    # looking at it
    Topic("turn", "Turn and zoom the part", "Drag to turn it, roll the wheel to come closer, hold Shift and drag to slide. Double-click shows the whole part again.", "rotate move pan view orbit mouse wheel drag look", stage="part"),
    Topic("measure", "Measure between two faces", "Click one face, then another. The distance and the angle are shown on the part.", "distance ruler gap length between", "Measure now", lambda w: (w.go(w.stage if w.stage != "drawing" else "part"), w.measuring or w.toggle_measure()), part=True, stage="part"),
    Topic("section", "Look inside the part", "Cuts the picture open. The slider under it moves the cut. Nothing is really cut.", "section cut inside internal hidden cross", "Cut it open", lambda w: (w.go(w.stage if w.stage != "drawing" else "part"), w.viewer.cut is None and w.toggle_section()), part=True),
    Topic("numbers", "What do H1, P1 and R1 mean?", "Every feature gets a number: H for a hole, P for a pocket, S for a slot, W for a cut-out, C or R for an inside corner, E for an outside one. The same numbers are on the drawing and the inspection sheet.", "label name tag id letter feature", "Show them on the part", lambda w: (w.go(w.stage if w.stage != "drawing" else "part"), w.viewer.tags or w.toggle_numbers()), part=True),
    # checking
    Topic("orange", "What does orange mean?", "Work that is left for you. An orange number has to be settled before the part can be released. A number with only a ring round it is advice. When nothing is orange, you are done.", "colour color red circle balloon number dot warning", "See what is left", at("check"), part=True, stage="check"),
    Topic("left", "What is left to do?", "Check lists everything that still has to be settled, the most important first.", "todo next remaining finish problems issues errors wrong fail", "See what is left", at("check"), part=True, stage="check"),
    Topic("repair", "Put a problem right", "Open it in Check. The repair is shown on the part before you keep it, with how far any surface moves. Undo takes it back exactly.", "fix repair corner radius change solve correct fillet", "Go to Check", at("check"), part=True, stage="check"),
    Topic("leave", "Leave something as it is", "Every problem has the words Leave it as drawn. The part can then only be released with a name and a reason, which are printed on every sheet.", "ignore skip accept waive allow exception anyway", "Go to Check", at("check"), part=True, stage="check"),
    Topic("questions", "Ask the designer something", "Every problem has the words Ask the designer. Those go on a one-page question sheet with a picture and boxes for the answer. You send it yourself.", "query question sheet ask email send customer rfi", "Go to the files", at("files"), part=True, stage="check"),
    Topic("limits", "Type in my workshop's limits", "What your machines hold, how far your cutters reach, how big your machine is. Type them once and every part is checked against them.", "tolerance capability machine travel reach limit supplier shop hold wrong", "Open Company setup", company("limits"), stage="check"),
    Topic("check", "Add a check of my own", "Choose what to measure and a limit, such as every hole at least twice the thickness from the edge.", "rule custom own formula requirement standard add", "Add a check", new_check, part=True, stage="check"),
    Topic("every", "See every check that was made", "Passed, failed and not measured, with the limit and where it comes from.", "list passed all rules checks result", "See them", at("check", "check.every"), part=True),
    Topic("strong", "Is the part strong enough?", "Firstoff cannot say. It checks whether the part can be made, not whether it will hold. Use a calculation or a simulation for that.", "strength stress fea load safe break fail force simulation"),
    # making
    Topic("clamp", "How should it be clamped?", "Making shows the fewest set-ups that reach every face, with the jaws drawn on the part. The machinist has the last word.", "vice vise hold fixture workholding setup set-up jaws", "Go to Making", at("making"), part=True, stage="making"),
    Topic("datums", "Choose the faces to measure from", "Two people measuring from different faces get different answers. Pick a main face and one or two more. Inspectors call them datums A, B and C.", "datum reference origin zero faces abc", "Choose them", at("making", "making.measure_from"), part=True, stage="making"),
    Topic("warp", "Will it warp or spring back?", "Making has estimates for springback, heat and bending under the cutter, each with its formula. Warping is pointed out, not simulated.", "distortion warp bend springback heat thermal deflection estimate", "See what to expect", at("making", "making.expect"), part=True, stage="making"),
    Topic("cost", "What makes it expensive?", "Making shows which features take the most machine time, so you know what is worth changing.", "price money cheap time cost expensive quote", "See where the time goes", at("making", "making.time_"), part=True, stage="making"),
    # the drawing
    Topic("tolerance", "Give a size a tolerance or a fit", "Click the size on the drawing. Type ±0.05, or choose a fit such as H7 for a bearing. Leave the rest alone, because close sizes cost money.", "tolerance fit h7 bearing pin plus minus close precise limit shaft press", "See every size", at("drawing", "drawing.sizes"), part=True, stage="drawing"),
    Topic("thread", "Say that a hole is threaded", "Click the hole's size on the drawing, then choose the thread. A STEP file does not say whether a hole is threaded.", "thread tap tapped screw bolt m3 m4 m5 m6 m8 m10", "See every size", at("drawing", "drawing.sizes"), part=True, stage="drawing"),
    Topic("gdt", "Add flatness, position or squareness", "They are drawn as frames on the drawing. Position needs the faces to measure from first.", "gd&t gdt geometric geometry flat parallel perpendicular square true position tolerance", "Add one", at("drawing", "drawing.geometry"), part=True, stage="drawing"),
    Topic("name", "Put my name and a part number on the drawing", "Title, part number, revision, finish and your name are typed beside the drawing.", "drawn by title block name author part number finish", "Go to the drawing", at("drawing"), part=True, stage="drawing"),
    Topic("notes", "Change the notes on the drawing", "They are written for you. You can change any of them, or have them written again.", "note text wording remark deburr", "Change the notes", at("drawing", "drawing.notes"), part=True, stage="drawing"),
    Topic("revision", "Add a revision", "Write what changed. It is added to the table on the drawing.", "revision rev version history change table", "Go to the revisions", at("drawing", "drawing.revisions"), part=True),
    Topic("paper", "Paper size and scale", "It picks the smallest paper that fits. You can choose A4 to A1, the scale and the views.", "paper a4 a3 a2 scale sheet layout projection first third angle view", "Change the sheet", at("drawing", "drawing.layout"), part=True),
    Topic("logo", "Put our logo on every drawing", "Add your company name and a picture once. They are printed on every drawing from then on.", "logo brand company name picture header", "Open Company setup", company("you")),
    # files
    Topic("make", "Make the files for the workshop", "The drawing, the STEP file, the inspection sheet and more. Each one is opened again and compared with the CAD.", "export create pdf dxf output generate save print finish release", "Go to the files", at("files"), part=True, stage="files"),
    Topic("choose", "Choose which files are made", "Tick the ones the workshop asked for. The usual ones for your process are ticked already.", "pdf dxf step stl 3mf xlsx which files select", "Choose files", at("files", "files.choose"), part=True, stage="files"),
    Topic("draft", "Why does it say Draft?", "Something is still open in Check. Drafts are for looking at and for asking a price. Every page says Draft, so nobody makes the part from them by mistake.", "draft release released not finished watermark why cannot wont blocked", "See what is left", at("check"), part=True, stage="files"),
    Topic("inspect", "Check a real part when it arrives", "Make the inspection sheet. It is an Excel file with every size and its limits. Type in what you measured and it says PASS or FAIL.", "inspection sheet measure quality qc first article caliper excel xlsx pass fail report", "Choose files", at("files", "files.choose"), part=True, stage="files"),
    Topic("readings", "Use the readings from the workshop", "Open the filled-in inspection sheet here. After ten readings Firstoff knows what the workshop really holds and offers to use it.", "filled inspection sheet readings results learn measured excel", "Open a filled-in sheet", lambda w: w.read_results(), part=True),
    Topic("save", "Save the job", "All your choices go into one small file. Open it later and you carry on where you stopped.", "save keep store project job later", "Save it", lambda w: w.save(), part=True, stage="files"),
    Topic("undo", "Undo something", "Ctrl Z takes back one step at a time, up to a hundred. Ctrl Y puts it back.", "undo redo mistake back revert wrong cancel", "Undo the last step", lambda w: w.undo(), part=True),
    # more than one
    Topic("folder", "Check a whole folder of parts", "Every STEP and IGES file in it is checked, and you get one list of what is ready and what needs work.", "batch many multiple folder all parts bulk", "Choose a folder", lambda w: w.check_folder(), stage="start"),
    Topic("compare", "Compare with an earlier version", "Choose the older file. What changed is numbered on the part and listed.", "compare difference diff old version revision before", "Choose the older file", lambda w: w.compare_with(), part=True),
    Topic("company", "Set it up for my company", "Limits, cutters, materials, the workshops you buy from, the drawing sheet, file names and who approves.", "customise customize settings preferences options setup company configure", "Open Company setup", company("you")),
    Topic("share", "Give our setup to the team", "Company setup is one file. Send it, and everyone checks parts the same way.", "share team colleague send copy setup same", "Open Company setup", company("you")),
    Topic("approve", "Make releases need an approval", "Write down who may approve. Files can then only be released with one of those names.", "approval approve sign manager permission release", "Open Company setup", company("people")),
    Topic("dark", "Switch between a light and a dark page", "Nothing else changes.", "dark light theme mode colour night", "Switch it", lambda w: w.switch_theme()),
    Topic("help", "Read the full help page", "Everything on one page, with pictures, keys and what the program cannot do.", "manual documentation keys shortcuts keyboard instructions", "Open it", lambda w: w.help()),
]


# ---------- finding ----------
SMALL = set("a an and any are as at be by can could do does for from get give have how i if in is it its me my need of on or our set should so some that the there this to us use want was we made cant now please show tell what when where which why will with would you your".split())


def split(text):
    return [t for t in re.findall(r"[a-z0-9&]+", text.lower().replace("-", " ")) if t not in SMALL]


def near(word, others):
    """Is the word, or nearly the word, among these? Typing half of it counts, and so does a slip of the finger."""
    if word in others:
        return 1.0
    if any(o.startswith(word) or len(o) > 3 and word.startswith(o) for o in others):
        return .8 if len(word) > 1 else .3
    return .55 if len(word) > 4 and get_close_matches(word, others, 1, .8) else 0


def search(text, w=None, most=8):
    """The topics, and the features of the open part, that fit what was typed. Best first."""
    asked = split(text)
    out = []
    if w is not None and w.pr:
        for f in w.pr.part.features:
            if f.id.lower() == text.strip().lower():
                out.append(feature_topic(f))
    table = []
    for t in TOPICS:
        title, more, body = split(t.title), split(t.words), split(t.answer)
        table.append([max(1.0 * near(a, title), .9 * near(a, more), .35 * near(a, body)) for a in asked])
    worth = [1 / max(sum(g[k] for g in table), 1) for k in range(len(asked))]           # a word that fits everything says little
    for n, (t, got) in enumerate(zip(TOPICS, table)):
        if got and sum(g > .25 for g in got) * 2 >= len(got):
            out.append((sum(g * w_ for g, w_ in zip(got, worth)) / sum(worth), -n, t))
    return [x if isinstance(x, Topic) else x[2] for x in sorted(out, key=lambda x: (1, 2, 0) if isinstance(x, Topic) else (0, x[0], x[1]), reverse=True)][:most]


def feature_topic(f):
    def go(w):
        from . import stage_check
        w.go("check")
        w.open(stage_check.feature, f.id)
    return Topic(f"feature:{f.id}", f"{NAMES[f.kind]} {f.id}", "Show it on the part, with its sizes and its checks.", "", "", go, True)


def by_id(i):
    return next(t for t in TOPICS if t.id == i)


def ready(t, w):
    return bool(w.pr) or not t.part


class Finder(Panel):
    """A box to type in, and what fits under it. Enter takes the first."""
    def __init__(self, w, text=""):
        super().__init__(w, "Find anything", 640, 700)
        self.w, self.topic, self.after, self.found = w, None, None, []
        self.box = QLineEdit(text)
        self.box.setFont(theme.font(22))
        self.box.setPlaceholderText("Type what you want to do, such as thread")
        self.box.setAccessibleName("Find anything")
        self.box.setClearButtonEnabled(False)
        self.hv.insertWidget(0, self.box)
        self.box.textChanged.connect(lambda _: self.build())
        self.box.returnPressed.connect(self.first)
        self.build()

    def showEvent(self, e):
        super().showEvent(e)
        self.box.setFocus()

    def build(self):
        self.topic = None
        p, text = self.page(), self.box.text().strip()
        p.v.setContentsMargins(0, 20, 0, 0)
        if text:
            self.found = search(text, self.w)
            if not self.found:
                p.p(f"Nothing fits “{text[:40]}”. Try one plain word, such as hole, price or print. The full help page has everything on one page.", 8, "ink")
                self.found = [by_id("help"), by_id("tour")]
            self.list(p, self.found)
        else:
            w = self.w
            tips = advise.tips(w.pr, w.found, w.setup, w.saved, bool(w.release_made))
            if tips:
                p.head("Worth doing now", 4)
                for n, t in enumerate(tips[:3]):
                    p.entry(t.title, t.why, lambda t=t: self.run(by_id(t.topic)), gap=12 if not n else 14, strong=False)
            stage = w.stage if w.pr else "start"
            self.found = [t for t in TOPICS if t.stage == stage][:7]
            p.head({"start": "To begin", "part": "About this step", "check": "About this step", "making": "About this step", "drawing": "About this step", "files": "About this step"}[stage], 30 if tips else 4)
            self.list(p, self.found)
        self.show_page(p)

    def list(self, p, topics):
        for n, t in enumerate(topics):
            p.entry(t.title, t.line if ready(t, self.w) else "Open a part first. " + t.line, lambda t=t: self.show_topic(t), gap=12 if not n else 14, strong=False)

    def first(self):
        if self.topic:
            self.run(self.topic)
        elif self.found:
            self.show_topic(self.found[0])

    def show_topic(self, t):
        """The whole answer, and a button that goes there."""
        if t.id.startswith("feature:"):
            return self.run(t)
        self.topic = t
        p = self.page()
        p.v.setContentsMargins(0, 20, 0, 0)
        p.back("Everything found", self.build)
        p.h1(t.title)
        p.p(t.answer)
        if t.act:
            if not ready(t, self.w):
                p.p("This needs an open part.", 14, "ink")
            b = p.add(Go(t.label, lambda: self.run(t), 260), 26)
            b.setEnabled(ready(t, self.w))
        self.show_page(p)

    def run(self, t):
        if t.act and ready(t, self.w):
            self.after = t.act                  # runs once this window is out of the way
            self.accept()


def find(w, text=""):
    f = Finder(w, text)
    f.exec()
    if f.after:
        f.after(w)
