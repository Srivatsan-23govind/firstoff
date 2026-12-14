"""Check every part in a folder, and open the ones that need work."""
from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from ..core import batch, processes
from ..core.todo import few, words
from .widgets import Menu, Panel


class FolderView(Panel):
    def __init__(self, window):
        super().__init__(window, "Check a whole folder", 680, 760)
        self.w, self.folder, self.process, self.rows, self.stop, self.state = window, None, "", [], False, ""
        self.build()

    def build(self):
        p = self.page()
        if self.rows:
            return self.results(p)
        p.h1("Check a whole folder")
        p.p("Every STEP and IGES file in it is measured and checked against your setup. You get one list that says which parts are ready and what the others need.")
        n = len(batch.files(self.folder)) if self.folder else 0
        p.line("Folder", self.folder.name if self.folder else "Not chosen", gap=24)
        if self.folder:
            p.line("Files in it", str(n))
        p.line("Made by", Menu([("", "What suits each part")] + [(k, v.name) for k, v in processes.all().items()], self.process, lambda v: setattr(self, "process", v), "Made by", wide=260))
        self.note = p.p(self.state or " ", 20, "ink")
        if self.folder and n:
            p.go(f"Check {words(n, 'file', lower=True)}", self.start)
            p.words(("Choose another folder", self.choose), ("Close", self.reject))
        else:
            p.go("Choose a folder", self.choose)
            p.words(("Close", self.reject))
        self.show_page(p)

    def choose(self):
        d = QFileDialog.getExistingDirectory(self, "Check every part in")
        if d:
            self.folder = Path(d)
            self.state = "" if batch.files(d) else "There are no STEP or IGES files in that folder."
            self.build()

    def start(self):
        self.stop = False
        self.main.setEnabled(False)

        def done(rows):
            self.rows = rows
            if self.stop and not rows:
                return
            self.build()
        self.w.work.run(lambda tell: batch.run(self.folder, self.w.setup, self.process or None, lambda n, of, name: tell(f"{n + 1} of {of}: {name}" if name else "Finishing", n / max(of, 1)), lambda: self.stop),
                        done, lambda e: self.note.say(f"The folder could not be checked. {e}"), lambda t, share: self.note.say(t))

    def results(self, p):
        good = [r for r in self.rows if r.verdict == "COMPLIES"]
        n = len(self.rows)
        p.h1("Every part is ready" if len(good) == n else f"None of the {n} parts is ready" if not good else f"{len(good)} of {n} parts ready")
        p.p(f"From {self.folder.name}. Click a part to open it.")
        order = sorted(self.rows, key=lambda r: (r.verdict == "COMPLIES", not r.error, r.file))
        for n, r in enumerate(order):
            name = Path(r.file).stem if not r.body or sum(x.file == r.file for x in self.rows) == 1 else f"{Path(r.file).stem}, {r.body}"
            text = r.error or (few(r.problems, 3) if r.problems else "Needs a limit or a signature" if r.verdict != "COMPLIES" else "")
            if r.problems and r.fixable:
                text += f". {words(r.fixable, 'repair')} on offer"
            p.entry(name, text, (lambda r=r: self.open(r)) if not r.error else None, mark="pass" if r.verdict == "COMPLIES" else "open", value=r.process, gap=24 if not n else 14)
        p.go("Save the list", self.save)
        p.words(("Check another folder", lambda: (setattr(self, "rows", []), self.build())), ("Close", self.reject))
        self.show_page(p)

    def open(self, r):
        self.accept()
        self.w.open_path(self.folder / r.file)

    def save(self):
        f, _ = QFileDialog.getSaveFileName(self, "Save the list", str(self.folder / "Parts checked.xlsx"), "Excel (*.xlsx)")
        if f:
            try:
                batch.save(self.rows, f, self.w.setup)
                self.w.open_outside(f)
            except OSError as e:
                self.w.say(f"The list could not be saved. {e}", bad=True)

    def done(self, r):
        self.stop = True
        super().done(r)
