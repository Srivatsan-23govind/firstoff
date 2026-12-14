"""A company's own setup: what its workshop holds, buys, asks for and prints. Typed once, used on every part, one file to share."""
import re
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core import company, processes, rules, sheet, tolerances
from ..core.dims import number
from ..core.todo import words
from .widgets import Combo, Field, Long, Panel, Text, Tick, Word, row, unit_text

PARTS = (("you", "Your company"), ("limits", "Limits"), ("tools", "Cutters"), ("materials", "Materials"), ("suppliers", "Workshops"), ("fields", "Your questions"),
         ("checks", "Your checks"), ("drawing", "Drawing sheet"), ("files", "Files and names"), ("people", "Approval"), ("history", "Versions"))
GROUPS = ("steel", "stainless", "aluminium", "titanium", "copper", "cast iron", "plastic")


class SetupView(Panel):
    def __init__(self, window):
        super().__init__(window, "Your company setup", 940, 760, left=200)
        self.w = window
        self.c, self.at, self.pid, self.open_ = deepcopy(window.setup), "you", (window.pr.process if window.pr else None) or "milling", None
        self.names = {}
        side = QVBoxLayout(self.side)
        side.setContentsMargins(36, 44, 0, 36)
        side.setSpacing(4)
        for k, t in PARTS:
            b = self.names[k] = Word(t, lambda k=k: self.show_part(k))
            b.bare = True
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            side.addWidget(b)
        side.addStretch(1)
        self.build()

    def show_part(self, k):
        self.at, self.open_ = k, None
        self.build()

    def put(self, k, v):
        self.c[k] = v

    def changed(self):
        return any(self.c[k] != self.w.setup[k] for k in self.c if k not in ("version", "saved", "history"))

    def build(self):
        for k, b in self.names.items():
            b.on = k == self.at
            b.update()
        p = self.page()
        getattr(self, f"part_{self.at}")(p)
        self.wrong = p.p(" ", 12, "signal")
        p.go("Save", self.keep)
        p.words(("Open a setup file", self.load), ("Send a copy to someone", self.share), ("Close without saving", self.reject))
        self.show_page(p)

    # ---------- the pages ----------
    def part_you(self, p):
        fresh = not self.c["version"] and not self.c["name"]
        p.h1("Your company")
        p.p("Set it once and every part starts from it. It is one file, so the whole team can use the same one.")
        p.p("Name", 24, "ink")
        p.add(Field(self.c["name"], lambda t: self.put("name", t), "Printed on every drawing", "Name", p.wide))
        p.p("Second line", 16, "ink")
        p.add(Field(self.c["line"], lambda t: self.put("line", t), "Such as a department or a website", "Second line", p.wide))
        p.p("Logo", 16, "ink")
        if self.c["logo"]:
            pic = QLabel()
            m = QPixmap()
            import base64
            m.loadFromData(base64.b64decode(self.c["logo"]))
            pic.setPixmap(m.scaled(220, 70, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            pic.setAccessibleName("Your logo")
            p.add(pic, 8)
        p.add(row(Word("Choose another" if self.c["logo"] else "Choose a picture", self.logo), *([Word("Remove it", lambda: (self.put("logo", ""), self.build()))] if self.c["logo"] else []), None, gap=24, wide=p.wide), 4)
        if fresh:
            p.head("Start from")
            for n, k in enumerate(company.STARTERS):
                p.entry(k, {0: "Cut files at finished size, medium tolerance", 1: "A set of end mills, fine tolerance, heat treatment asked", 2: "Asks for a subsystem, and someone approves each release"}[n], lambda k=k: self.start(k), gap=10 if not n else 14, strong=False)

    def start(self, k):
        self.c = {**company.new(self.c["name"], k), "line": self.c["line"], "logo": self.c["logo"]}
        self.build()
        self.wrong.say(f"Started from {k}. Look through the pages on the left.")

    def logo(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose a logo", "", "Pictures (*.png *.jpg *.jpeg)")
        if f:
            try:
                company.set_logo(self.c, f)
            except (company.BadSetup, OSError) as e:
                return self.wrong.say(str(e))
            self.build()

    def process_pick(self, p, gap=22):
        p.add(Combo([(k, v.name) for k, v in processes.all().items()], self.pid, lambda v: (setattr(self, "pid", v), self.build()), "Made by", 260), gap)

    def part_limits(self, p):
        p.h1("Limits")
        p.p("What your machines, or your supplier's, can hold. Leave a box as it is to use the standard value. A blank one is asked for on every part.")
        self.process_pick(p)
        mine = self.c["limits"].get(self.pid, {})

        def typed(k, t, standard):
            own = self.c["limits"].setdefault(self.pid, {})
            if t and t != standard:
                own[k] = t
            else:
                own.pop(k, None)
        for g, t in (("workshop", "From the workshop"), ("limit", "For this way of making it"), ("cost", "For the time estimate")):
            ks = [(k, q) for k, q in processes.all()[self.pid].parameters.items() if (q.get("group") or "limit") == g]
            if ks:
                p.head(t, 28)
            for k, q in ks:
                std, name = str(q["value"]), q["label"] + unit_text(q)
                box = Combo(q["choices"], mine.get(k, std), lambda v, k=k, s=std: typed(k, v, s), q["label"], 200) if q.get("choices") else Field(mine.get(k, std), lambda v, k=k, s=std: typed(k, v, s), "Ask the workshop", q["label"], 200, True)
                box.setToolTip(q.get("source", ""))
                self.pair(p, name, box)

    def pair(self, p, name, box, gap=0):
        """A wide name and its box."""
        a = Text(name, wide=p.wide - box.width() - 20, line=22)
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 2, 0, 2)
        a.setFixedHeight(a.height() + 4)
        h.addWidget(a, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addStretch(1)
        h.addWidget(box)
        w.setFixedWidth(p.wide)
        p.add(w, gap)

    def part_tools(self, p):
        p.h1("Cutters")
        p.p("The end mills on the shelf. Deep pockets and tight corners are checked against the ones you really have. With none listed, a reach of three diameters is assumed.")
        for n, t in enumerate(self.c["tools"]):
            p.item(f"Ø{number(t['d'])}", f"Reaches {number(t['reach'])} mm", "Remove", lambda n=n: (self.c["tools"].pop(n), self.build()), gap=24 if not n else 8)
        d, r = Field("", None, "Diameter, mm", "Diameter", 150), Field("", None, "Reach, mm", "Reach", 150)

        def add():
            try:
                a, b = float(d.text()), float(r.text() or 3 * float(d.text()))
                assert 0 < a < 500 and 0 < b < 2000
            except (ValueError, AssertionError):
                return self.wrong.say("Type a diameter and a reach in millimetres.")
            self.c["tools"] = sorted(self.c["tools"] + [dict(d=a, reach=b)], key=lambda t: t["d"])
            self.build()
        p.add(row(d, r, Word("Add it", add, strong=True), None, gap=20, wide=p.wide), 24)

    def part_materials(self, p):
        p.h1("Materials")
        p.p(f"{len(processes.materials())} common ones are built in. Add the ones on your own certificates and they come first in the list.")
        for n, m in enumerate(self.c["materials"]):
            p.item(m["name"], f"{number(m['density'])} g/cm³" + (f", yields at {number(m['yield_mpa'])} MPa" if m.get("yield_mpa") else ""), "Remove", lambda n=n: (self.c["materials"].pop(n), self.build()), gap=24 if not n else 10)
        p.head("Add one")
        boxes = {k: Field("", None, h, t, 220) for k, t, h in (("name", "Name", "Name, such as 6082-T6"), ("density", "Density", "Density, g/cm³"), ("yield_mpa", "Yield strength", "Yield strength, MPa"), ("modulus_gpa", "Stiffness", "Stiffness, GPa"), ("expansion", "Expansion", "Growth, millionths per °C"))}
        kind = Combo([(g, g.capitalize()) for g in GROUPS], "steel", None, "Kind", 220)
        p.add(row(boxes["name"], kind, None, gap=20, wide=p.wide), 6)
        p.add(row(boxes["density"], boxes["yield_mpa"], None, gap=20, wide=p.wide), 8)
        p.add(row(boxes["modulus_gpa"], boxes["expansion"], None, gap=20, wide=p.wide), 8)

        def add():
            try:
                m = dict(name=boxes["name"].text().strip(), group=kind.currentData(), **{k: float(b.text()) for k, b in boxes.items() if k != "name" and b.text().strip()})
                assert m["name"] and m.get("density", 0) > 0
            except (ValueError, AssertionError):
                return self.wrong.say("A material needs a name and a density. The other boxes take numbers, or stay empty.")
            self.c["materials"].append(m)
            self.build()
        p.add(Word("Add it", add, strong=True), 12)

    def part_suppliers(self, p):
        known = processes.all()
        if self.open_ is not None:
            return self.one_supplier(p, self.c["suppliers"][self.open_])
        p.h1("Workshops")
        p.p("Each place you send work to, with its own limits. Choose one on a part and the checks follow what that workshop can do.")
        for n, s in enumerate(self.c["suppliers"]):
            k = len(s.get("limits", {}))
            p.entry(s["name"], f"{known[s['process']].name}" + (f", {words(k, 'limit', lower=True)} of its own" if k else ""), lambda n=n: (setattr(self, "open_", n), self.build()), gap=24 if not n else 12, strong=False)
        name = Field("", None, "Name of the workshop", "Name of the workshop", 240)
        kind = Combo([(k, v.name) for k, v in known.items()], self.pid, None, "What it does", 180)

        def add():
            t = name.text().strip()
            if not t or any(s["name"] == t for s in self.c["suppliers"]):
                return self.wrong.say("Give it a name that is not in the list yet.")
            self.c["suppliers"].append(dict(name=t, process=kind.currentData(), limits={}, files={}))
            self.open_ = len(self.c["suppliers"]) - 1
            self.build()
        p.add(row(name, kind, Word("Add it", add, strong=True), None, gap=20, wide=p.wide), 24)

    def one_supplier(self, p, s):
        p.back("Workshops", lambda: self.show_part("suppliers"))
        p.h1(s["name"])
        p.p(f"{processes.all()[s['process']].name}. Type only what differs from your own limits.")
        own = self.c["limits"].get(s["process"], {})
        for n, (k, q) in enumerate(processes.all()[s["process"]].parameters.items()):
            if q.get("choices"):
                continue
            box = Field(s["limits"].get(k, ""), lambda t, k=k: s["limits"].update({k: t}) if t else s["limits"].pop(k, None), str(own.get(k, q["value"])) or "Ask them", q["label"], 180, True)
            self.pair(p, q["label"] + unit_text(q), box, 20 if not n else 0)
        p.add(Word("Remove this workshop", lambda: (self.c["suppliers"].pop(self.open_), self.show_part("suppliers"))), 20)

    def part_fields(self, p):
        p.h1("Your questions")
        p.p("Things you always need to know about a part, such as a subsystem or a heat treatment. They are asked on every part and printed in the notes of its drawing.")
        for n, f in enumerate(self.c["fields"]):
            p.item(f["label"], ", ".join(x for x in ("Must be answered" if f.get("required") else "Optional", f"choose from {', '.join(f['choices'])}" if f.get("choices") else "") if x), "Remove", lambda n=n: (self.c["fields"].pop(n), self.build()), gap=24 if not n else 12)
        p.head("Add one")
        name, choices = Field("", None, "Name, such as Heat treatment", "Name of the question", p.wide), Field("", None, "Answers to choose from, with commas. Leave empty for free text", "Answers", p.wide)
        must = Tick("It must be answered", False, None, wide=p.wide)
        p.add(name, 6)
        p.add(choices, 8)
        p.add(must, 8)

        def add():
            t = name.text().strip()
            i = re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_")
            if not i or not i[0].isalpha() or any(f["id"] == i for f in self.c["fields"]):
                return self.wrong.say("Give it a name that starts with a letter and is not in the list yet.")
            self.c["fields"].append(dict(id=i, label=t, required=must.isChecked(), choices=[x.strip() for x in choices.text().split(",") if x.strip()]))
            self.build()
        p.add(Word("Add it", add, strong=True), 12)

    def part_checks(self, p):
        p.h1("Your checks")
        p.p("Checks that go onto every new part, on top of the ones for the way it is made. Write one on a part first, then keep it here.")
        for n, r in enumerate(self.c["rules"]):
            p.item(r["title"], rules.Rule(**r).words(), "Remove", lambda n=n: (self.c["rules"].pop(n), self.build()), gap=24 if not n else 12)
        have = {r["id"] for r in self.c["rules"]}
        mine = [r for r in (self.w.pr.rules if self.w.pr else []) if r.origin not in ("process", "company") and r.id not in have]
        if mine:
            p.head("On the open part")
            for n, r in enumerate(mine):
                p.item(r.title, "", "Keep for every part", lambda r=r: (self.c["rules"].append({**asdict(r), "origin": "company"}), self.build()), gap=10)
        elif not self.c["rules"]:
            p.p("The open part has no checks of its own yet. Add one under Check, then come back." if self.w.pr else "Open a part, add a check under Check, then come back.", 20, "ink")

    def part_drawing(self, p):
        d = self.c["drawing"]
        p.h1("Drawing sheet")
        p.p("How a new drawing starts. Each one can still be changed.")

        def put(k, v):
            d.pop(k, None) if v == "" else d.__setitem__(k, v)
        first = True
        for k, t, opts in (("paper", "Paper", [("", "Smallest that fits")] + [(x, x) for x in sheet.PAPER]), ("projection", "Views", [("", "First angle, India and Europe"), ("third", "Third angle, USA")])):
            self.pair(p, t, Combo(opts, d.get(k, ""), lambda v, k=k: put(k, v), t, 260), 22 if first else 0)
            first = False
        p.head("General tolerance")
        for pid, q in processes.all().items():
            self.pair(p, q.name, Combo([("", "Standard for it")] + [(k, f"ISO 2768-{k}, {v}") for k, v in tolerances.GRADES.items()], self.c["grade"].get(pid, ""), lambda v, pid=pid: self.c["grade"].pop(pid, None) if v == "" else self.c["grade"].update({pid: v}), f"Tolerance for {q.name}", 260))
        p.head("Notes on every drawing")
        p.add(Long("\n".join(self.c["notes"]), lambda t: self.put("notes", [x.strip() for x in t.splitlines() if x.strip()]), "Notes on every drawing", 100, p.wide, "One note on each line"), 8)

    def part_files(self, p):
        p.h1("Files and names")
        p.p("What a workshop gets, and what each file is called.")
        p.p("File names", 24, "ink")
        shown = Text(" ", wide=p.wide)

        def example(t):
            try:
                shown.say("Looks like: " + company.file_name({"naming": t or company.BLANK["naming"]}, "SM-104", "A", "drawing", "Motor mount") + ".pdf")
            except (KeyError, IndexError, ValueError):
                shown.say("Use {part}, {title}, {rev} and {what}.")
        box = p.add(Field(self.c["naming"], lambda t: self.put("naming", t or company.BLANK["naming"]), company.BLANK["naming"], "File names", p.wide))
        box.textChanged.connect(example)
        p.add(shown, 6)
        example(self.c["naming"])
        self.process_pick(p, 26)
        std = {f["kind"]: f["on"] for f in processes.all()[self.pid].files}
        mine = self.c["files"].get(self.pid, {})
        for k, (name, kind) in processes.FILES.items():
            p.add(Tick(name, bool(mine.get(k, std.get(k, False))), lambda on, k=k: self.c["files"].setdefault(self.pid, {}).update({k: on}), kind, p.wide), 6 if k == next(iter(processes.FILES)) else 0)

    def part_people(self, p):
        p.h1("Approval")
        p.p("When this is on, a part is only released after one of these people has put their name to it. Any later change takes the approval away again.")
        p.add(Tick("Every release needs approval", self.c["needs_approval"], lambda on: self.put("needs_approval", on), wide=p.wide), 20)
        p.p("Who may approve, one name on each line", 18, "ink")
        p.add(Long("\n".join(self.c["approvers"]), lambda t: self.put("approvers", [x.strip() for x in t.splitlines() if x.strip()]), "Who may approve", 110, p.wide, "Nobody yet"), 6)
        p.p("This records a name. It is not a password, so anyone at this computer can choose one.")

    def part_history(self, p):
        p.h1("Versions")
        p.p("Every save gets a number, and every report says which one was used." if self.c["history"] else "Nothing has been saved yet.")
        for n, h in enumerate(reversed(self.c["history"][-60:])):
            p.entry(f"Version {h['version']}", ", ".join(x for x in (h.get("what"), h.get("by")) if x), gap=24 if not n else 12, strong=False, value=h["on"])
        if self.w.setup_path().exists():
            p.add(Word("Show the file", lambda: self.w.open_outside(str(self.w.setup_path().parent)), tip=str(self.w.setup_path())), 20)

    # ---------- keeping it ----------
    def keep(self):
        problems = company.check(self.c)
        if problems:
            return self.wrong.say(problems[0])
        if not self.changed():
            return self.accept()
        names = dict(name="company details", line="company details", logo="logo", grade="tolerances", drawing="drawing sheet", limits="limits", tools="cutters", materials="materials", suppliers="workshops",
                     approvers="approval", needs_approval="approval", fields="questions", rules="checks", files="files", naming="file names", notes="notes")
        what = list(dict.fromkeys(names[k] for k in names if self.c[k] != self.w.setup[k]))
        try:
            self.w.setup_path().parent.mkdir(parents=True, exist_ok=True)
            company.save(self.c, self.w.setup_path(), self.w.memory["drawn_by"], "Changed " + ", ".join(what))
        except (company.BadSetup, OSError) as e:
            return self.wrong.say(f"It was not saved. {e}")
        self.w.setup = self.c
        if self.w.pr and self.w.pr.process:
            self.w.change(lambda q: company.apply(self.c, q, q.supplier or None))
        self.w.say(f"Saved as version {self.c['version']}. New parts start from it.")
        self.accept()

    def load(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open a setup file", "", f"Setups (*{company.ENDING})")
        if f:
            try:
                got = company.load(f)
            except company.BadSetup as e:
                return self.wrong.say(str(e))
            self.c = {**got, "version": max(got["version"], self.w.setup["version"])}
            self.build()
            self.wrong.say(f"Read {Path(f).name}. Save to start using it.")

    def share(self):
        problems = company.check(self.c)
        if problems:
            return self.wrong.say(problems[0])
        f, _ = QFileDialog.getSaveFileName(self, "Save a copy to send", str(Path.home() / f"{self.c['name'] or 'Company'} setup{company.ENDING}"), f"Setups (*{company.ENDING})")
        if f:
            try:
                company.save(deepcopy(self.c), f, self.w.memory["drawn_by"], "Copy to share")
            except (company.BadSetup, OSError) as e:
                return self.wrong.say(f"The copy was not saved. {e}")
            self.wrong.say(f"Saved {Path(f).name}. The other person opens it here with Open a setup file.")

    def reject(self):
        from PySide6.QtWidgets import QApplication
        w = QApplication.focusWidget()
        if w is not None and self.isAncestorOf(w):
            w.clearFocus()                                  # take what is still being typed
        if self.changed():
            from PySide6.QtWidgets import QMessageBox
            if QMessageBox.question(self, "Close without saving?", "Your changes to the setup have not been saved.", QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Discard:
                return
        super().reject()
