"""The drawing: what it says, and each size on it."""
from datetime import date

from PySide6.QtWidgets import QWidget

from ..core import audit, drawing, fits, marks, sheet, tolerances
from ..core.dims import number
from ..core.project import THREADS
from ..core.todo import few, words
from .stage_part import PLACE
from .widgets import Field, Long, Menu, Pick, Tick, Word


def put(w, k, t):
    w.change(lambda q: q.job.__setitem__(k, t))
    if k == "drawn_by":
        w.memory.keep(drawn_by=t)


def root(w, p):
    pr, d = w.pr, w.drawing
    j = pr.job
    p.h1("Drawing")
    p.p(f"{d.paper}, {d.scale_text}, {words(len(d.sheets), 'sheet', lower=True)}. Click a size on it to change its tolerance." if d else "Placing every size so that none of them touch.")
    box = lambda k, hint="Add": Field(j.get(k, ""), lambda t, k=k: put(w, k, t), hint, k, 190, True)
    for n, (k, t) in enumerate((("title", "Title"), ("part_no", "Part number"), ("revision", "Revision"), ("finish", "Finish"), ("roughness", "Cut surfaces"), ("edges", "Edges"), ("drawn_by", "Drawn by"))):
        p.line(t, box(k), gap=22 if not n else 0)
    for f in pr.fields:
        opts = f.get("choices") or []
        p.line(f["label"], Menu(list(opts), j.get(f["id"], ""), lambda v, f=f: put(w, f["id"], v), f["label"]) if opts else box(f["id"]))
    p.line("General tolerance", Menu([(k, f"ISO 2768-{k}, {v}") for k, v in tolerances.GRADES.items()], pr.grade, lambda k: w.change(lambda q: setattr(q, "grade", k)), "General tolerance"))
    n = len(pr.tolerances) + len(pr.threads)
    p.go("Next: the files", lambda: w.go("files"))
    p.words((f"Sizes{f', {n} set' if n else ''}", lambda: w.open(sizes)), ("Geometry", lambda: w.open(geometry)), ("Notes", lambda: w.open(notes)), ("Revisions", lambda: w.open(revisions)), ("Sheet", lambda: w.open(layout)))


def sizes(w, p):
    pr = w.pr
    say = drawing.Words(pr)
    p.back("Drawing", w.back)
    p.h1("Sizes")
    p.p("Give a size its own tolerance only where it matters, such as a hole for a bearing. The rest follow the general tolerance, and tight ones cost money.")
    for n, c in enumerate(pr.characteristics()):
        p.line(c.label, Word(say.size(c.key)[:26], lambda c=c: w.open(size, c.key), strong=c.key in pr.tolerances or c.key in pr.targets), gap=20 if not n else 0)


def size(w, p, key):
    """One size: thread, fit or tolerance, and what it should be."""
    pr = w.pr
    c = next((c for c in pr.characteristics() if c.key == key), None)
    if w.stage == "drawing":
        w.sheet_view.highlight(key)
    else:
        from ..core import evidence
        f = pr.part.feature(key.split(".")[0])
        got = evidence.line(pr.part, f, key.split(".")[1])
        w.scene(features=[f] if f else [], lines=[(*got, c.text())] if got and c else [], paint={i: PLACE for i in f.faces} if f else {})
    p.back("Back", lambda: (w.sheet_view.highlight(""), w.back()))
    if c is None:
        p.h1("That size is no longer on the part")
        return
    plus, minus, own = pr.tolerance(c)
    p.h1(f"{c.label}, {c.text()}")
    t = pr.tolerances.get(key, {})
    p.p("The sheet as bought. The supplier's standard sets its tolerance, not ISO 2768." if pr.bought(c) else (f"{t['fit']} fit. " if t.get("fit") else "Its own tolerance. " if own else f"General tolerance ISO 2768-{pr.grade}. ")
        + (f"From {number(c.value - minus, 4)} to {number(c.value + plus, 4)} {c.unit}." if plus is not None else "The standard gives no value for this size."))
    f = pr.part.feature(c.feature)
    if f and f.kind == "hole" and key.endswith(".diameter") and f.info["type"] == "plain":
        d = f.v["diameter"]
        near = [n for n, q in THREADS.items() if any(abs(d - x) < .16 for x in (float(n[1:]) - q, float(n[1:]) - 1.0825 * q, float(n[1:]))) or abs(audit.TAP.get(n, 0) - d) < .011]
        now = pr.threads.get(f.id, "")
        rest = [n for n in THREADS if n not in near]
        p.line("Thread", Menu([("", "None")] + [(n, f"{n}, fits this hole") for n in near] + ([None] if near else []) + [(n, n) for n in rest], now.split(" ")[0] if now else "", lambda n: w.change(lambda q: q.threads.update({f.id: n}) if n else q.threads.pop(f.id, None)), "Thread"), gap=24)
    if c.kind == "diameter" and 3 < c.value <= 400:
        hole = f is not None and f.kind == "hole" or f is not None and "bore" in str(f.info.get("type", ""))
        codes = fits.HOLES if hole else fits.SHAFTS
        use = {}
        for pair, why in fits.USES.items():
            use.setdefault(pair.split("/")[0 if hole else 1], why)
        p.line("Fit", Menu([("", "None")] + [(k, f"{k}, {use[k][0].lower()}{use[k][1:]}" if k in use else k) for k in codes], t.get("fit", ""), lambda k: w.change(lambda q: q.set_fit(key, k) if k else q.tolerances.pop(key, None)), "Fit"), gap=0 if f and f.kind == "hole" else 24)

    def typed(text):
        if not text:
            return w.change(lambda q: q.tolerances.pop(key, None))
        try:
            got = fits.read(text)
        except ValueError as e:
            return w.say(str(e))
        if not got:
            return w.say("Type it as ±0.05, +0.1 −0.02, or a fit such as H7.")
        w.change(lambda q: q.set_fit(key, got["fit"]) if "fit" in got else q.tolerances.update({key: got}))
    shown = (f"±{number(plus, 4)}" if abs(plus - minus) < 1e-9 else f"{plus:+g} {-minus:+g}".replace("-", "−")) if own else ""
    p.line("Tolerance", Field(shown, typed, "±0.05 or +0.1 −0.02", "Tolerance", 190, True))
    want = pr.targets.get(key)

    def should(text):
        if not text:
            return w.change(lambda q: q.targets.pop(key, None))
        try:
            v = float(text.lstrip("ØR").rstrip("°m "))
        except ValueError:
            return w.say("Type the size as a number.")
        w.change(lambda q: q.targets.update({key: dict(nominal=v, plus=plus if plus is not None else .1, minus=minus if minus is not None else .1)}))
    p.line("It should be", Field(number(want["nominal"], 4) if want else "", should, "Not checked", "It should be", 190, True))
    if want:
        p.p(f"Checked against {number(want['nominal'], 4)}, +{number(want['plus'])} −{number(want['minus'])}.", 6)
    if own:
        p.words(("Use the general tolerance", lambda: w.change(lambda q: q.tolerances.pop(key, None))))


KINDS = [("position", "Position"), ("flatness", "Flatness"), ("perpendicularity", "Square"), ("parallelism", "Parallel")]


def geometry(w, p):
    """Flatness, position and the like, as frames on the drawing."""
    pr = w.pr
    p.back("Drawing", w.back)
    p.h1("Geometry")
    p.p("How flat, how square, and how true to their places. Only ask for it where the part stops working without it.")
    for n, g in enumerate(pr.geometry):
        p.item(marks.words(g), "", "Remove", lambda n=n: w.change(lambda q: q.geometry.pop(n)), gap=24 if not n else 8)
    st = w.geo = getattr(w, "geo", None) or dict(kind="position", value="", features="")
    p.head("Add one")
    p.add(Pick(KINDS, st["kind"], lambda k: (st.update(kind=k), w.render())), 10)
    value = p.add(Field(st["value"], lambda t: st.update(value=t), "Tolerance in mm, such as 0.1", "Tolerance in mm"), 10)
    holes = [f.id for f in pr.part.of("hole")]
    which = None
    if st["kind"] == "position":
        which = p.add(Field(st["features"], lambda t: st.update(features=t), f"For which holes: {few(holes, 3)}" if holes else "For which features", "For which features"), 8)
    letters = [d["letter"] for d in pr.datums]
    if st["kind"] != "flatness" and not letters:
        p.p("Choose the faces to measure from first. A position means nothing without them.", 12, "ink")

    def add():
        try:
            v = float(value.text().replace("Ø", ""))
            assert v > 0
        except (ValueError, AssertionError):
            return value.mark(True)
        ids = [x for x in (which.text().replace(",", " ").split() if which else []) if pr.part.feature(x)]
        if which and not ids:
            return which.mark(True)
        base = [] if st["kind"] == "flatness" else letters if st["kind"] == "position" else letters[:1]
        w.geo = None
        w.change(lambda q: q.geometry.append(dict(kind=st["kind"], value=v, features=ids, datums=base)))
    p.go("Add it", add, st["kind"] == "flatness" or bool(letters))
    from .stage_making import measure_from
    p.words(("Faces to measure from", lambda: (w.go("making"), w.open(measure_from))))


def notes(w, p):
    pr = w.pr
    p.back("Drawing", w.back)
    p.h1("Notes")
    p.p("One on each line. They are written from what you have set, and you can change any of them.")
    text = "\n".join(drawing.all_notes(pr, pr.flat()))

    def keep(t):
        lines = [x.strip() for x in t.splitlines() if x.strip()]
        w.change(lambda q: q.drawing.update(notes=lines))
    p.add(Long(text, keep, "Notes on the drawing", 300), 22)
    if pr.drawing.get("notes") is not None:
        p.words(("Write them for me again", lambda: w.change(lambda q: q.drawing.update(notes=None))))


def add_revision(w, text, changed=()):
    old = [r["rev"] for r in w.pr.revisions]
    now = w.pr.job["revision"].strip() or "A"
    new = now if now not in old and not old else chr(ord(now[-1]) + 1) if len(now) == 1 and now.isalpha() and now.upper() != "Z" else str(int(now) + 1) if now.isdigit() else now + "1"

    def edit(q):
        if not q.revisions:
            q.revisions.append(dict(rev=now, date=date.today().strftime("%d %b %Y"), text="First issue", by=q.job["drawn_by"]))
            rev = chr(ord(now[-1]) + 1) if len(now) == 1 and now.isalpha() else new if new != now else now + "1"
        else:
            rev = new
        q.revisions.append(dict(rev=rev, date=date.today().strftime("%d %b %Y"), text=text, by=q.job["drawn_by"], changed=list(changed)))
        q.job["revision"] = rev
    w.change(edit)


def revisions(w, p):
    pr = w.pr
    p.back("Drawing", w.back)
    p.h1("Revisions")
    p.p("What changed each time the drawing was issued. It is printed on the sheet." if pr.revisions else "Nothing has been written down yet. Add a line when you change a part that is already with someone.")
    for n, r in enumerate(pr.revisions):
        p.entry(f"{r['rev']}  {r['text']}", ", ".join(x for x in (r["date"], r.get("by", "")) if x), gap=24 if not n else 12, strong=False)
    box = p.add(Field("", None, "What changed", "What changed"), 24)
    p.go("Add a revision", lambda: add_revision(w, box.text().strip()) if box.text().strip() else box.mark(True))
    p.words(("Take back the last one", lambda: w.change(lambda q: (q.revisions.pop(), q.job.update(revision=q.revisions[-1]["rev"] if q.revisions else q.job["revision"])))) if pr.revisions else None)


def layout(w, p):
    pr = w.pr
    d = pr.drawing
    put_ = lambda **k: w.change(lambda q: q.drawing.update(k))
    p.back("Drawing", w.back)
    p.h1("Sheet")
    p.line("Paper", Menu([("auto", "Smallest that fits")] + [(k, k) for k in sheet.PAPER], d["paper"], lambda v: put_(paper=v), "Paper"), gap=22)
    p.line("Scale", Menu([("auto", "Largest that fits")] + [(s, drawing.scale_text(s)) for s in drawing.SCALES], d["scale"], lambda v: put_(scale=v), "Scale"))
    p.line("Views", Menu([("first", "First angle, India and Europe"), ("third", "Third angle, USA")], d["projection"], lambda v: put_(projection=v), "Views", wide=260))
    p.add(QWidget(), 8)
    for k, t in (("dims", "Dimensions"), ("tags", "Feature numbers"), ("hidden", "Hidden lines"), ("iso", "Picture from a corner"), ("section", "Cut round parts open")):
        p.add(Tick(t, d[k], lambda on, k=k: put_(**{k: on})))
    ids = [f.id for f in pr.part.features if f.kind in ("hole", "slot", "pocket", "cutout", "boss")]
    if len(ids) > 1:
        p.head("Extra dimension")
        p.p("Straight from the middle of one feature to another, such as H1 H4.", 4)
        for n, (a, b) in enumerate(d["extra"]):
            p.item(f"{a} to {b}", "", "Remove", lambda n=n: w.change(lambda q: q.drawing["extra"].pop(n)), gap=8)

        def add(t):
            got = [x for x in t.upper().replace(",", " ").replace("TO", " ").split() if x in ids]
            if len(got) == 2 and got[0] != got[1]:
                w.change(lambda q: q.drawing["extra"].append(got))
            elif t:
                w.say(f"Type two of these: {few(ids, 8)}.")
        p.add(Field("", add, "H1 H4", "Extra dimension"), 8)
