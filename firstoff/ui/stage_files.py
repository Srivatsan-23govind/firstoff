"""Making the files, and showing that each one matches the CAD."""
from datetime import date
from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from ..core import drawing, learn, processes, todo
from ..core.dims import number
from ..core.todo import words
from .widgets import Field, Menu, Tick, Word


def suits(pr, k):
    """Some files only make sense for some parts."""
    return not (k == "flat_dxf" and pr.part.family != "sheet" or k == "cut_dxf" and pr.part.family != "plate" or k == "mould_step" and pr.process not in ("moulding", "custom") or k == "setup_pdf" and pr.process not in ("milling", "turning", "custom"))


def needs_name(w):
    s = w.pr.setup or {}
    return bool(s.get("needs_approval")) and not w.pr.approval.get("by")


def root(w, p):
    pr, f, r = w.pr, w.found, w.release_made
    w.scene(dims=True)
    if r and r.settings == pr.settings():
        return made(w, p)
    ok = todo.settled(f)
    kinds = [k for k, on in (pr.files or {"step": True, "drawing_pdf": True}).items() if on and suits(pr, k)]
    must, left = len(f.must), len(f.left)
    if ok and not left:
        p.h1("Ready to make")
        p.p(f"All {f.passed} checks passed. Every file is opened again after it is written and compared with the CAD.")
    elif not must:
        p.h1("Ready, with exceptions")
        p.p(f"{words(left, 'point')} {'was' if left == 1 else 'were'} left as drawn, so someone has to put their name to it." if left else "Not every check could be made, so someone has to put their name to it.")
    else:
        p.h1("Not finished yet")
        p.p(f"{words(must, 'thing')} still to settle. You can make drafts now. Every file is marked as one.")
    for n, k in enumerate(kinds[:8]):
        name, kind = processes.FILES[k]
        p.line(name, kind, gap=22 if not n else 0)
    if r:
        p.p("The files made earlier no longer match these settings.", 14)
    approve = ok and needs_name(w)
    if approve:
        who = (pr.setup or {}).get("approvers") or []
        yes = lambda n: w.change(lambda q: q.approval.update(by=n, on=date.today().strftime("%d %b %Y")))
        p.line("Approved by", Menu(list(who), "", yes, "Approved by", "Waiting") if who else Field("", yes, "Name", "Approved by", 190, True), gap=14)
    elif pr.approval.get("by"):
        p.line("Approved by", pr.approval["by"], gap=14)
    draft = not ok
    w.suggest(p, "files")
    if ok and not left:
        p.go("Release the files" if not approve else "Make drafts", lambda: w.release(draft=approve), bool(kinds))
    elif not must:
        p.go("Release with a name on it", lambda: w.open(concession), bool(kinds))
    else:
        p.go("Make drafts", lambda: w.release(draft=draft), bool(kinds))
    p.words(("Choose files", lambda: w.open(choose)), ("Choose folder", lambda: folder(w)), ("Make drafts", lambda: w.release(draft=True)) if not must and not (ok and not left) else ("Release anyway", lambda: w.open(concession)) if must else None)


def folder(w):
    d = QFileDialog.getExistingDirectory(w, "Put the files in", w.out_folder())
    if d:
        w.memory.keep(out=d)
        w.say(f"Files go into {d}")


def choose(w, p):
    pr = w.pr
    w.scene(dims=True)
    p.back("Files", w.back)
    p.h1("Which files?")
    p.p(processes.all()[pr.process].wants if pr.process else "Choose what the workshop should get.")
    own = {f["kind"]: f["why"] for f in processes.all()[pr.process].files} if pr.process else {}
    n = 0
    for group in ([k for k in processes.FILES if k in own and suits(pr, k)], [k for k in processes.FILES if k not in own and suits(pr, k)]):
        for k in group:
            name, kind = processes.FILES[k]
            t = p.add(Tick(name, bool(pr.files.get(k)), lambda on, k=k: w.change(lambda q: q.files.update({k: on})), kind), 22 if not n else 0)
            t.setToolTip(own.get(k, ""))
            n += 1
    p.line("Folder", Word(Path(w.out_folder()).name or w.out_folder(), lambda: folder(w), strong=True, tip=w.out_folder()), gap=18)
    p.line("Name", drawing.safe_name(pr))


def concession(w, p):
    w.scene(dims=True)
    f = w.found
    p.back("Files", w.back)
    p.h1("Release it with a name on it")
    p.p("The name and the reason are printed on every sheet, so nobody can say they were not told.")
    for n, r in enumerate(f.left[:5]):
        p.entry(r.rule.title, "Left as drawn", mark="advice", gap=20 if not n else 10, strong=False)
    for n, i in enumerate(f.must[:5]):
        p.entry(i.title, i.line, mark="open", gap=20 if not n and not f.left else 10, strong=False)
    by, why = Field(w.memory["drawn_by"], None, "Your name", "Who answers for it"), Field("", None, "Why it is all right", "Reason")
    p.p("Who answers for it", 24, "ink")
    p.add(by)
    p.p("Reason", 14, "ink")
    p.add(why)

    def go():
        for b in (by, why):
            b.mark(not b.text().strip())
        if by.text().strip() and why.text().strip():
            w.release(concession=dict(by=by.text().strip(), reason=why.text().strip()))
    p.go("Release the files", go)


def made(w, p):
    """What was written and whether each file matches."""
    r = w.release_made
    bad = [f for f in r.files if not f.ok]
    good = len(r.files) - len(bad)
    p.h1("Look at " + ("one file" if len(bad) == 1 else f"{words(len(bad), 'file', lower=True)}") if bad else {"draft": "Drafts made", "release": "Released", "concession": "Released with a name on it"}[r.state])
    p.p(f"{words(good, 'file')} opened again and compared with the CAD. " + ("All of them match." if not bad else "The rest need a look."))
    for n, f in enumerate(r.files):
        k = sum(ok for _, ok in f.checks)
        line = f.problem if f.problem else f"{len(f.checks) - k} of {len(f.checks)} comparisons do not match" if not f.ok else ""
        p.entry(f.name, line, lambda f=f: w.open(one_file, f.kind), mark="pass" if f.ok else "fail", value=processes.FILES[f.kind][1], gap=26 if not n else 10, strong=False)
    w.suggest(p, "files")
    p.go("Open the folder", lambda: w.open_outside(r.folder))
    p.words(("Make them again", lambda: again(w)), ("Choose files", lambda: w.open(choose)))


def again(w):
    w.release_made = None
    w.render()


def one_file(w, p, kind):
    r = w.release_made
    f = next((f for f in r.files if f.kind == kind), None) if r else None
    w.scene(dims=True)
    p.back("Files", w.back)
    if f is None:
        p.h1("That file was not made")
        return
    p.h1(f.name)
    p.p(f.problem or Path(f.path).name)
    for n, (t, ok) in enumerate(f.checks):
        p.entry(t, "" if ok else "Does not match", mark="pass" if ok else "fail", gap=22 if not n else 8, strong=False)
    if f.path:
        p.go("Open it", lambda: w.open_outside(f.path))


def measured(w, p, name, readings):
    """What a filled-in inspection sheet says about this part and about the workshop."""
    from . import window
    w.scene(dims=True)
    p.back("Back", w.back)
    out = []
    for r in readings:
        if r.unit != "mm":
            continue
        for k, g in enumerate(r.readings, 1):
            out.append((abs(g - r.size), r, g, k))
    p.h1(f"{words(sum(len(r.readings) for r in readings), 'reading')} from the workshop")
    s = learn.summary(learn.history(window.USER / "measured.json"), w.pr.process)
    p.p((f"Over {s['count']} readings so far they land within ±{number(s['holds'], 3)} mm of the drawing, {number(abs(s['mean']), 3)} mm {'large' if s['mean'] > 0 else 'small'} on average." if s["enough"] else f"{s['count']} readings so far. It takes ten to say what the workshop really holds."))
    p.head(f"Furthest out in {name[:34]}")
    for n, (d, r, g, k) in enumerate(sorted(out, key=lambda x: -x[0])[:8]):
        p.line(f"{r.feature} {r.what.split(', ', 1)[-1]}" if r.feature not in ("None", "–", "part") else r.what, f"{number(g, 3)}, drawn {number(r.size, 3)}", gap=8 if not n else 0)
    if s["enough"] and "process_tolerance" in w.pr.parameters:
        v = number(s["holds"], 3)
        p.go(f"Use ±{v} as what they hold", lambda: (w.change(lambda q: q.parameters["process_tolerance"].update(value=v, source=f"Measured, {s['count']} readings")), w.setup["limits"].setdefault(w.pr.process, {}).__setitem__("process_tolerance", v), __import__("firstoff.ui.stage_check", fromlist=["x"]).save_setup(w, f"Holds ±{v}, from {s['count']} readings"), w.back()))
