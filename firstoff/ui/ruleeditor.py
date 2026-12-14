"""Write or change a check, and see straight away how the part does against it."""
import re
from dataclasses import replace

from PySide6.QtCore import Qt

from ..core import rules
from ..core.report import result_words, where_text
from .widgets import Combo, Field, Panel, Pick, Text, Word, row


class RuleEditor(Panel):
    def __init__(self, window, rule=None):
        super().__init__(window, "Add a check" if rule is None else "Change the check", 620, 720)
        self.w, self.new = window, rule is None
        self.rule = replace(rule) if rule else rules.Rule("", "", "hole", "", "diameter", ">=", "")
        self.more = bool(rule and (rule.source or rule.help or rule.where))
        self.build()

    def build(self):
        """The form is made again when a choice changes what else has to be asked."""
        r, p = self.rule, self.page()
        say = lambda k: lambda t: (setattr(r, k, t.strip()), self.preview())
        p.h1(self.windowTitle())
        p.add(Pick([("measure", "Measured on the part"), ("confirm", "Signed for by a person")], r.kind, lambda v: (setattr(r, "kind", v), self.build()), p.wide), 22)
        p.p("What it says", 22, "ink")
        self.title = p.add(Field(r.title, None, "Such as: holes are at least 5 mm from a bend", "What the check says", p.wide))
        self.title.textChanged.connect(say("title"))
        if r.kind == "measure":
            p.p("What to measure", 22, "ink")
            names = rules.MEASURES.get(r.scope, {})
            scope = Combo(rules.SCOPES.items(), r.scope, lambda v: (setattr(r, "scope", v), setattr(r, "measure", next(iter(rules.MEASURES.get(v, {})), "")), self.build()), "Applies to", 220)
            self.measure = Combo([(k, v) for k, v in names.items()], None, None, "What to measure", p.wide - 236)
            self.measure.setEditable(True)
            self.measure.setCurrentText(names.get(r.measure, r.measure))
            self.measure.lineEdit().setPlaceholderText("Choose, or type a formula")
            back = {v: k for k, v in names.items()}
            self.measure.currentTextChanged.connect(lambda t: (setattr(r, "measure", back.get(t, t).strip()), self.preview()))
            p.add(row(scope, self.measure, None, gap=16, wide=p.wide), 4)
            self.limit, self.upper = Field(r.limit, None, "5, or 2 * thickness", "Limit", 170), Field(r.upper, None, "Upper limit", "Upper limit", 150)
            self.limit.textChanged.connect(say("limit"))
            self.upper.textChanged.connect(say("upper"))
            line = [Combo(rules.OPS.items(), r.op, lambda v: (setattr(r, "op", v), self.build()), "Condition", 150), self.limit]
            if r.op == "between":
                line += [Text("and", wide=30), self.upper]
            p.add(row(*line, None, gap=16, wide=p.wide), 12)
        p.add(Pick([("must", "Must be met"), ("should", "Advice only")], r.severity, lambda v: (setattr(r, "severity", v), self.preview()), p.wide), 22)
        if self.more:
            for k, t, hint in (("where", "Only where", "Every one. Or a condition, such as diameter > 8"), ("source", "Where it comes from", "Rule book and number, standard, or drawing"), ("help", "What to do about it", "Shown when it is not met")):
                if k != "where" or r.kind == "measure":
                    p.p(t, 18, "ink")
                    f = p.add(Field(getattr(r, k), None, hint, t, p.wide))
                    f.textChanged.connect(say(k))
            if r.kind == "measure":
                limits = [k for k, q in self.w.pr.parameters.items() if not q.get("choices")]
                mine = "" if r.scope == "part" else f"{', '.join(rules.MEASURES.get(r.scope, {}))}. "
                p.p(f"A formula can use: {mine}For the whole part: length, width, height, thickness, min_wall, mass. " + (f"Limits: {', '.join(limits[:10])}. " if limits else "") + 'Also max(a, b), min(a, b), count("hole") and distance("H1", "H2").', 18)
        self.result = p.p(" ", 24, "ink")
        self.save = p.go("Add it" if self.new else "Save it", self.finish)
        self.save.setDefault(True)
        p.words(("Cancel", self.reject), None if self.more else ("More about it", lambda: (setattr(self, "more", True), self.build())))
        self.show_page(p)
        self.preview()

    def complete(self):
        r = self.rule
        return bool(r.title) and (r.kind == "confirm" or bool(r.measure and r.limit and (r.op != "between" or r.upper)))

    def preview(self):
        r = self.rule
        self.save.setEnabled(self.complete())
        if r.kind == "confirm":
            return self.result.say("Stays open on every part until someone signs for it.")
        if not (r.measure and r.limit and (r.op != "between" or r.upper)):
            return self.result.say("Choose what to measure and type a limit to see how this part does.")
        res = rules.check(self.w.pr, r)
        x = res.worst
        word = {"PASS": "This part passes", "FAIL": "This part does not pass", "ADVICE": "This part falls short", "OPEN": "Cannot be checked yet", "NONE": "Nothing on this part to check"}.get(res.status, res.status)
        self.result.say(f"{word}. " + (f"{result_words(r, x)}. {where_text(res)}." if x and x.measured is not None else x.why if x else ""))

    def finish(self):
        r = self.rule
        if not self.complete():
            return
        if not r.id:
            base = re.sub(r"[^a-z0-9]+", "_", r.title.lower()).strip("_")[:40] or "check"
            have, n, rid = {x.id for x in self.w.pr.rules}, 2, base
            while rid in have:
                rid, n = f"{base}_{n}", n + 1
            r.id = rid
        if self.new:
            self.w.change(lambda p: p.rules.append(r))
        else:
            self.w.change(lambda p: setattr(p, "rules", [r if x.id == r.id else x for x in p.rules]))
        self.accept()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.save.isEnabled():
            return                                      # Enter in a half-filled form must not close it
        super().keyPressEvent(e)


__all__ = ["RuleEditor", "Word"]
