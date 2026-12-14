"""Opening a part, saying how it will be made, and looking at everything that was measured."""
from pathlib import Path

from ..core import company, drawing, processes, rules
from ..core.dims import number
from ..core.part import NAMES
from ..core.todo import words
from .viewer import Mark, faces_of, spots_of
from .widgets import Field, Menu, Word

KIND = {"plate": "Flat plate", "sheet": "Bent sheet", "turned": "Round part", "machined": "Solid part"}
PLACE = "#9AA0A6"                       # a face being pointed out, with nothing wrong with it


def greet(w, p):
    """The very first time, or every time if the person wants it so."""
    p.h1("Is this your first time here?")
    p.p("The tour shows where everything is, on a sample part. It takes about two minutes, and you can leave it at any point.")
    p.go("Show me around", w.start_tour)
    p.words(("Skip it", lambda: (w.memory.keep(greet="never") if w.memory["greet"] == "first" else None, setattr(w, "greet_done", True), w.render())), ("Open a file", w.ask_open))
    p.tick("Offer the tour every time I start", w.memory["greet"] == "always", lambda on: w.memory.keep(greet="always" if on else "first"))


def start(w, p):
    if w.memory["greet"] != "never" and not getattr(w, "greet_done", False):
        return greet(w, p)
    p.h1("Open a part")
    p.p("Drop a STEP or IGES file anywhere in this window. It is measured, checked against what your workshop can do, and turned into everything the workshop needs.")
    recent = [r for r in w.memory["recent"] if Path(r).is_file()][:5]
    if recent:
        p.head("Carry on with")
        for n, r in enumerate(recent):
            p.entry(Path(r).stem, "", lambda r=r: w.open_path(r), strong=False, gap=8 if n else 10)
    p.go("Choose a file", w.ask_open)
    p.words(("Try a sample", lambda: w.menu_at(w.file_word if not w.seen else w.seen.f.itemAt(w.seen.f.count() - 1).widget(), [(s.stem, lambda s=s: w.open_path(s)) for s in sorted((rules.DATA / "samples").glob("*.step"))])),
            ("Check a whole folder", w.check_folder), ("Take the tour", w.start_tour))


def grams(kg):
    return "–" if kg is None else f"{number(kg, 3)} kg" if kg >= 1 else f"{number(kg * 1000, 1)} g"


def root(w, p):
    pr = w.pr
    if not pr.process:
        return ways(w, p, first=True)
    part = pr.part
    w.scene(dims=True)
    p.h1(pr.job["title"] or part.name)
    health = pr.health.about(pr.body) if pr.health else []
    loud = [h for h in health if h.level in ("bad", "ask")]
    p.p(f"{KIND[part.family]}. " + ("The file needs a decision first." if loud else "The file was mended as it was read." if any(h.level == "fixed" for h in health) else "The file came through clean."))
    which(w, p)
    p.line("Made by", Word(processes.all()[pr.process].name, lambda: w.open(ways), strong=True), gap=26 if len(pr.bodies) < 2 else 0)
    own = [s["name"] for s in w.setup["suppliers"] if s.get("process") == pr.process]
    if own:
        p.line("Workshop", Menu([("", "Any")] + own, pr.supplier, lambda s: w.change(lambda q: company.apply(w.setup, q, s or None)), "Workshop"))
    p.line("Material", material_menu(w))
    p.line("How many", Field(pr.job["quantity"], lambda t: w.change(lambda q: q.job.update(quantity=t)), "1", "How many", 110, True))
    if pr.mass():
        p.line("Weight", grams(pr.mass()), gap=18)
    if part.min_wall:
        p.line("Thinnest wall", Word(f"{number(part.min_wall)} mm", lambda: w.open(wall), strong=True), gap=0 if pr.mass() else 18)
    f = w.found
    n = len(f.items)
    p.go("Next: check it" if not n else f"Next: {words(n, 'thing', lower=True)} to settle", lambda: w.go("check"))
    p.words(("Everything measured", lambda: w.open(measured)), ("How it was read", lambda: w.open(mended)) if health or pr.health else None)


def material_menu(w):
    pr = w.pr
    have = company.materials(w.setup)
    now = (pr.material or {}).get("name", "")
    names = [m["name"] for m in have]
    if now and now not in names:
        names.append(now)

    def choose(name):
        m = next((m for m in have if m["name"] == name), None)
        w.change(lambda q: setattr(q, "material", dict(m)) if m else None)
    return Menu(names, now, choose, "Material", "Choose one")


def which(w, p):
    """A file can hold several parts. Say so before anything else, and let the person pick."""
    if len(w.pr.bodies) > 1:
        p.line(f"One of {len(w.pr.bodies)} in this file", Menu([n for n, _ in w.pr.bodies], w.pr.body, w.choose_body, "Part in this file"), gap=26)


def ways(w, p, first=False, all_=False):
    """How it will be made: the ways that suit the shape first."""
    pr = w.pr
    w.scene(dims=True)
    if not first:
        p.back("Part", w.back)
    p.h1("How will it be made?")
    got = processes.suggest(pr.part)
    p.p("The ways that suit its shape come first. You decide.")
    if first:
        which(w, p)

    def choose(pid):
        w.set_process(pid)
        if not first:
            w.back()
        elif all_:
            w.go("part")
    suits = [g for g in got if g[1] == "suits"]
    others = [g for g in got if g[1] != "suits" and (g[1] != "no" or all_ or g[0] == pr.process)]
    rest = len(got) - len(suits) - len(others)
    for n, (pid, fit, why) in enumerate(suits):
        p.entry(processes.all()[pid].name, why, lambda pid=pid: choose(pid), mark="on" if pid == pr.process else "off", gap=28 if not n else 16)
    if others:
        p.head("Also possible" if suits else "Possible", 30)
        for n, (pid, fit, why) in enumerate(others):
            p.entry(processes.all()[pid].name, why if fit != "no" else f"Does not suit it. {why}", lambda pid=pid: choose(pid), mark="on" if pid == pr.process else "off", gap=14, strong=False)
    if rest:
        p.words((f"{words(rest, 'more way')} that {'do' if rest > 1 else 'does'} not suit it", lambda: w.swap(ways, first, True)))


def wall(w, p):
    part = w.pr.part
    w.scene(lines=[(*part.min_wall_at, number(part.min_wall))] if part.min_wall_at else [], paint={i: PLACE for i in part.min_wall_faces or ()})
    p.back("Part", w.back)
    p.h1(f"The thinnest wall is {number(part.min_wall)} mm")
    p.p("Measured straight through the metal from face to face, over the whole part.")
    if part.min_wall_at:
        w.viewer.look_from(__import__("numpy").array(part.min_wall_at), None) if w.viewer.before is None else None


def measured(w, p):
    pr, part = w.pr, w.pr.part
    w.scene()
    say = drawing.Words(pr)
    p.back("Part", w.back)
    p.h1("Everything measured")
    size = lambda f: (f"R{number(f.v['radius'])}" if f.kind in ("corner", "fillet", "round") else f"{number(f.v['angle'])}°, inside R{number(f.v['radius'])}" if f.kind == "bend"
                      else f"Ø{number(f.v['diameter'])} × {number(f.v['length'])}" if f.kind == "diameter" else say.feature(f))
    p.p(f"{len(part.faces) - len(part.unrecognised)} of {len(part.faces)} faces recognised. Click one, or click the part itself.")
    from . import stage_check
    for n, f in enumerate(part.features):
        t = size(f)
        short = len(t) < 24
        p.entry(f"{NAMES[f.kind]} {f.id}", "" if short else t[0].upper() + t[1:], lambda f=f: w.open(stage_check.feature, f.id), gap=26 if not n else 8, strong=False, value=t if short else "")
    p.head("Measured twice")
    p.p("Key sizes are measured again by a second method. The difference should be close to nothing.", 4)
    for n, c in enumerate(part.crosschecks):
        p.line(c.name, f"{number(c.first, 4)}", gap=10 if not n else 0)
        if not c.ok:
            p.p(f"The second method says {number(c.second, 4)}. Check this one by hand in CAD.", 0)
    if part.crosschecks:
        p.p(f"Largest difference {max(abs(c.first - c.second) for c in part.crosschecks):.6f}.", 10)


def mended(w, p):
    """What happened to the file on its way in."""
    pr = w.pr
    w.scene()
    h = pr.health
    p.back("Part", w.back)
    p.h1("How the file was read")
    p.p(f"{h.kind}, drawn in {({'mm': 'millimetres', 'inch': 'inches', 'in': 'inches'}).get(h.unit, h.unit)}." + (" Every size here is in millimetres." if h.unit != "mm" else ""))
    for n, f in enumerate(h.about(pr.body)):
        p.entry({"ok": "Sound", "fixed": "Mended", "ask": "Look at this", "bad": "Fault"}[f.level], f.text, mark={"ok": "pass", "fixed": "pass", "ask": "open", "bad": "fail"}[f.level], gap=26 if not n else 16)
    if pr.fixes:
        p.head("Changed since")
        for f in pr.fixes:
            p.entry(f["title"] or "Repair", f"{f['volume']:+.2f} mm³, furthest move {number(f['moved'])} mm", gap=10, strong=False)
        p.words(("Take back the last change", lambda: w.rework(lambda q: q.unfix(1), "Putting the shape back")))


def changes(w, p, diff, title):
    """What is different from an earlier version."""
    part = w.pr.part
    marks = []
    for n, c in enumerate(diff.changes, 1):
        f = part.feature(c.feature) if c.feature else None
        if f:
            marks.append(Mark(n, spots_of(part, [f]), False, None))
    w.scene(marks=marks[:14], paint={i: PLACE for i in diff.faces})
    p.back("Part", w.back)
    p.h1("Nothing changed" if diff.same else f"{words(len(diff.changes), 'change')}")
    p.p(title + "." + ("" if diff.same else f" {number(diff.added, 1)} mm³ added, {number(diff.removed, 1)} mm³ taken away."))
    for n, c in enumerate(diff.changes, 1):
        p.entry(c.text, "", mark=n, filled=False, gap=24 if n == 1 else 12, strong=False)
    if diff.changes and not any(r.get("changed") == [c.text for c in diff.changes] for r in w.pr.revisions):
        from .stage_drawing import add_revision
        p.go("Write this into the revision table", lambda: (add_revision(w, "; ".join(c.text for c in diff.changes[:3]) + (f"; and {len(diff.changes) - 3} more" if len(diff.changes) > 3 else ""), [c.text for c in diff.changes]),
                                                          w.say("Added to the revision table on the drawing.")))


__all__ = ["start", "root", "ways", "measured", "mended", "changes", "faces_of"]
