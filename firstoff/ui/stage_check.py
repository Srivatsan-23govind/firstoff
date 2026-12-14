"""What is left to settle, one thing at a time, with the repair shown on the part before it is made."""
import math
import re

from PySide6.QtWidgets import QMenu

from ..core import audit, company, drawing, evidence, fits, health, hold, processes, rules, todo
from ..core.dims import number
from ..core.part import NAMES
from ..core.report import limit_text, shown, unit_of
from ..core.todo import few, words
from . import theme
from .stage_part import PLACE, material_menu
from .viewer import Mark, faces_of, spots_of
from .widgets import Field, Go, Pick, Tick, Word, unit_text

METHOD = {"corner_radius": "Round it", "corner_relief": "Relief cut", "bend_radius": "Bend radius", "hole_size": "Size", "hole_move": "Move it", "draft": "Draft", "outline": "Redraw"}


def target(w, i):
    """(places to point at, faces to colour) for one item."""
    part, r = w.pr.part, i.result
    m = r.rule.measure if r else ""
    if "sharp_corner" in m:
        fs = part.of("sharp_corner")
        return spots_of(part, fs), [x for f in fs for x in f.info.get("walls", ())]
    faces = (w.found.pull.walls if m == "least_draft" else w.found.pull.stuck if m == "undercuts" else []) if w.found.pull else []
    if m == "min_wall" and part.min_wall_at:
        return [part.min_wall_at[0]], list(part.min_wall_faces or ())
    if faces:
        return [part.faces[f].spot() for f in faces], faces
    fs = [f for f in (part.feature(x) for x in i.features) if f]
    return spots_of(part, fs), faces_of(fs)


def root(w, p):
    f = w.found
    marks, paint = [], {}
    for n, i in enumerate(f.items, 1):
        spots, faces = target(w, i)
        if len(spots):
            marks.append(Mark(n, spots, i.must, i.id))
        if i.must and i.kind in ("rule", "size"):
            paint.update({x: theme.now["signal"] for x in faces})
    w.scene(marks=marks, paint=paint)
    done = f.passed
    if not f.items:
        ok = f.ev.verdict == "COMPLIES"
        p.h1("Nothing left to settle" if ok else {"NO RULES": "Nothing to check against yet", "NOTHING TO CHECK": "None of the checks apply"}.get(f.ev.verdict, "Settled, with exceptions"))
        left = f"{words(len(f.left), 'point')} {'is' if len(f.left) == 1 else 'are'} left as drawn. Releasing it needs a name and a reason." if f.left else ""
        p.p(f"All {done} checks passed. The part can be made as it is now." if ok and not f.left else left or ("Choose how it will be made, or add checks of your own." if f.ev.verdict == "NO RULES" else "Add checks of your own if something matters here."))
        p.go("Next: how it is made", lambda: w.go("making"))
        p.words((f"{done} checks passed" if done else "Add a check", (lambda: w.open(every)) if done else (lambda: w.open(every))))
        return
    p.h1(f"{words(len(f.items), 'thing')} to settle")
    for n, i in enumerate(f.items, 1):
        e = p.entry(i.title, "With the designer" if i.id in f.asked else i.line, lambda i=i: w.open(item, i.id), mark=n, filled=i.must and i.id not in f.asked, gap=32 if n == 1 else 20)
        e.hovered.connect(lambda on, i=i: w.viewer.set_hot(i.id if on else None))
    first = next((i for i in f.items if i.id not in f.asked), f.items[0])
    p.go("Start with the first", lambda: w.open(item, first.id))
    p.words((f"{done} checks passed" if done else "All checks", lambda: w.open(every)), (f"{len(f.left)} left as drawn", lambda: w.open(every)) if f.left else None, ("Skip to making", lambda: w.go("making")))


def item(w, p, key):
    items = w.found.items
    i = next((x for x in items if x.id == key), None)
    if i is None:                                               # settled: straight on to the next one
        if not items:
            w.pages = w.pages[:1]
            return root(w, p)
        i = items[min(getattr(w, "place", 0), len(items) - 1)]
        w.pages[-1] = (item, (i.id,))
    n = w.place = items.index(i)
    to = lambda k: w.swap(item, items[k].id)
    p.back("Check", w.back, (n + 1, len(items), lambda: to(n - 1) if n else w.back(), lambda: to(n + 1)))
    {"rule": rule_item, "tight": tight_item, "size": size_item, "limit": limit_item, "sign": sign_item, "question": question_item, "details": question_item, "file": file_item}[i.kind](w, p, i)


def ask_designer(w, i):
    items = w.found.items
    after = next((x for x in items[items.index(i) + 1:] if x.id not in w.found.asked), None)
    w.change(lambda q: (q.answers.__setitem__(f"ask:{i.id}", "asked"), q.files.update(questions_pdf=True)))
    w.say("Added to the question sheet for the designer.")
    if after:
        w.swap(item, after.id)
    else:
        w.back()


def asked(w, i):
    return i.id in w.found.asked


def ask_word(w, i):
    if asked(w, i):
        return "Take off the question sheet", lambda: w.change(lambda q: q.answers.pop(f"ask:{i.id}", None))
    return "Ask the designer", lambda: ask_designer(w, i)


# ---------- a check that is not met ----------
def rule_item(w, p, i):
    r, groups = i.result, todo.steps(i)
    st = w.choice = getattr(w, "choice", None) if getattr(w, "choice", {}).get("id") == i.id else dict(id=i.id, place=0, method=0, value=None)
    st["place"] = min(st["place"], max(len(groups) - 1, 0))
    spots, faces = target(w, i)
    part = w.pr.part
    if not groups:
        worst = r.worst if r else None
        lines = measure_lines(w, r, worst)
        w.scene(features=[f for f in (part.feature(x) for x in i.features) if f], paint={x: theme.now["signal"] for x in faces}, lines=lines, marks=[] if lines or not len(spots) else [Mark(w.place + 1, spots, i.must)])
        p.h1(i.title)
        p.p(f"{i.line}." if i.line and i.line[-1] not in ".?" else i.line)
        if r and r.rule.help:
            p.p(r.rule.help)
        if r and r.rule.source:
            p.p(f"Comes from: {origin(r.rule)}.")
        places(w, p, r)
        if r:
            p.go("Leave it as drawn", lambda: leave(w, i))
            p.words(ask_word(w, i), ("Change the check", lambda: w.open(one_check, r.rule.id)))
        return
    offers = groups[st["place"]]
    st["method"] = min(st["method"], len(offers) - 1)
    o = offers[st["method"]]
    c = next((c for c in o.choices if c.label == st["value"]), None) or next((c for c in o.choices if c.suggested), o.choices[0] if o.choices else None)
    values = st.get("typed") or (c.values if c else {})
    t = w.trial
    if o.choices and not (t and t["step"].get("title") and t["state"] == "failed"):
        w.try_fix({**o.step, **values, "title": title_of(o, c, st)})
        t = w.trial
    ready = t and t["state"] == "ready"
    fs = [f for f in (part.feature(x) for x in o.features) if f]
    if ready:
        new = t["pr"].part
        w.scene(features=fs, paint={x: theme.now["signal"] for x in t["made"].faces if x < len(new.faces)}, close=True)
    else:
        only = [x for x in faces if not fs or x in faces_of(fs) or "sharp_corner" in (r.rule.measure if r else "")]
        w.scene(features=fs, paint={x: theme.now["signal"] for x in only}, close=True)
    p.h1(o.title)
    p.p(o.why if o.choices else f"This cannot be repaired here. {o.why}")

    def choose(**k):
        w.drop_trial()
        st.update(typed=None, **k)
        w.render()
    if len(offers) > 1:
        p.add(Pick([(k, METHOD[x.kind]) for k, x in enumerate(offers)], st["method"], lambda k: choose(method=k, value=None)), 26)
    if len(o.choices) > 1:
        p.add(Pick([(x.label, x.label.replace(" relief", "").replace("Within ", "")) for x in o.choices[:5]], c.label if not st.get("typed") else None, lambda v: choose(value=v)), 26 if len(offers) < 2 else 10)
    if c and not st.get("typed") and c.why:
        p.p(c.why + ("" if c.why[-1] in ".?" else "."), 12)
    if o.ask and o.choices:
        def typed(text):
            try:
                v = float(text.lstrip("ØR").rstrip("°m ").strip())
                assert 0 < v < 1000
            except (ValueError, AssertionError):
                return
            choose(typed=next(iter({k: v} for k in o.choices[0].values if not isinstance(o.choices[0].values[k], (list, tuple))), None), value=None)
        p.line(f"Another {o.ask[0].lower()}{o.ask[1:]}", Field(number(next(iter(st["typed"].values()))) if st.get("typed") else "", typed, "Degrees" if o.kind == "draft" else "mm", o.ask, 110, True), gap=8)
    if t and t["state"] == "failed":
        p.p(t["why"], 18, "ink")
    elif o.choices:
        m = t["made"] if ready else None
        d = (w.pr.material or {}).get("density")
        p.line("Furthest move", f"{number(m.moved, 2)} mm" if m and m.moved is not None else "…", gap=20)
        weight = m.volume * d / 1000 if m and d else None
        if len(groups) > 1:
            p.line("Place", f"{st['place'] + 1} of {len(groups)}")
        p.line("Weight" if d else "Metal", "…" if not m else (f"{weight:+.2f} g".replace("-", "−") if d else f"{m.volume:+.1f} mm³".replace("-", "−")))
    if o.choices:
        p.go("Make the change on a copy", w.keep_trial, ready)
    else:
        p.go("Leave it as drawn", lambda: leave(w, i), bool(r))
    p.words(("Leave it as drawn", lambda: leave(w, i)) if r and o.choices else None, ask_word(w, i), ("Next place", lambda: choose(place=(st["place"] + 1) % len(groups), method=0, value=None)) if len(groups) > 1 else None,
            ("Change the check", lambda: w.open(one_check, r.rule.id)) if r else None)


def tight_item(w, p, i):
    """A size that asks for more than the process holds: ask for less, or finish it another way."""
    key, part, limit = i.id.split(":", 1)[1], w.pr.part, i.result.worst.limit
    c = next(c for c in w.pr.characteristics() if c.key == key)
    where = w.pr.tolerances if key in w.pr.tolerances else w.pr.targets
    t, f = where[key], part.feature(c.feature)
    spots, faces = target(w, i)
    w.scene(features=[f] if f else [], paint={x: theme.now["signal"] for x in faces}, marks=[Mark(w.place + 1, spots, i.must)] if len(spots) else [])
    p.h1(i.title)
    p.p(f"{i.line}. A tolerance the machine cannot hold makes parts that get thrown away.")

    n, fit = number(limit, 4), t.get("fit")
    other = fits.wider(fit, round(c.value, 3), limit) if fit else None
    how = "boring or reaming" if f is not None and f.kind == "hole" else "grinding"
    rows = []
    if other:
        a, b = fits.limits(other, round(c.value, 3))
        rows.append((f"Use {other} in place of {fit}", lambda: w.change(lambda q: q.set_fit(key, other))))
    rows.append((f"Open it to ±{n}", lambda: w.change(lambda q: (q.tolerances if key in q.tolerances else q.targets).__setitem__(key, {**{k: v for k, v in t.items() if k != "fit"}, "plus": limit, "minus": limit}))))
    rows.append((f"Keep it, and finish by {how}", lambda: w.change(lambda q: q.answers.__setitem__(f"finish:{key}", how))))
    for k, (text, act) in enumerate(rows):
        p.add(Go(text, act, kind="plain"), 28 if not k else 10)
    if other:
        p.p(f"{other} is {signed(a)} and {signed(-b)} mm here.", 14)
    p.words(("Leave it as drawn", lambda: leave(w, i)), ask_word(w, i), ("Change the check", lambda: w.open(one_check, i.result.rule.id)))


def signed(v):
    return "0" if abs(v) < 1e-9 else f"{v:+g}".replace("-", "−")


def title_of(o, c, st):
    if st.get("typed"):
        return f"{o.title}, {number(next(iter(st['typed'].values())))}"
    return f"{o.title}, {c.label}" if c else o.title


def leave(w, i):
    w.drop_trial()
    w.change(lambda q: q.answers.__setitem__(todo.left_key(i.result.rule.id), "as drawn"))


def measure_lines(w, r, x):
    """The line that was measured, for the worst place."""
    if not r or not x:
        return []
    measure = next((n for n in re.findall(r"[a-z_]+", r.rule.measure) if evidence.line(w.pr.part, x.feature, n)), None)
    if not measure:
        return []
    v = x.feature.v.get(measure) if x.feature else getattr(w.pr.part, measure, None)
    return [(*evidence.line(w.pr.part, x.feature, measure), number(v) if isinstance(v, float) and math.isfinite(v) else "")]


def places(w, p, r):
    each = [i for i in r.items if i.feature and i.status in ("FAIL", "ADVICE", "OPEN")] if r else []
    if len(each) < 2:
        return
    for n, i in enumerate(each):
        p.line(f"{NAMES[i.feature.kind]} {i.feature.id}", Word(shown(i.measured, unit_of(r.rule)) if i.measured is not None else "Not measured", lambda i=i: w.open(feature, i.feature.id), strong=True), gap=20 if not n else 0)


def size_item(w, p, i):
    key = i.id[5:]
    f = w.pr.part.feature(key.split(".")[0])
    got = evidence.line(w.pr.part, f, key.split(".")[1])
    t = w.pr.targets[key]
    c = next((c for c in w.pr.characteristics() if c.key == key), None)
    w.scene(features=[f] if f else [], lines=[(*got, c.text())] if got and c else [], paint={x: theme.now["signal"] for x in faces_of([f])})
    p.h1(i.title)
    p.p(i.line + ".")
    p.line("Asked for", number(t["nominal"]), gap=24)
    p.line("Allowed", f"+{number(t['plus'])} −{number(t['minus'])}")
    from . import stage_drawing
    p.go("Change what it should be", lambda: w.open(stage_drawing.size, key))
    p.words(("Stop checking it", lambda: w.change(lambda q: q.targets.pop(key, None))), ask_word(w, i))


# ---------- what only the workshop knows ----------
def limit_item(w, p, i):
    w.scene()
    n = len(i.limits)
    p.h1("Ask the workshop for " + ("this limit" if n == 1 else f"{words(n, 'limit', lower=True)}"))
    p.p("Nobody can look " + ("it" if n == 1 else "them") + " up for you, and a check that needs one stays open until it is typed in.")
    keep = getattr(w, "keep_limits", True)

    def typed(k, t):
        w.change(lambda q: q.parameters[k].update(value=t))
        if getattr(w, "keep_limits", True) and w.pr.process:
            w.setup["limits"].setdefault(w.pr.process, {})[k] = t
            save_setup(w, f"{w.pr.parameters[k]['label']} set to {t}")
    for a, k in enumerate(i.limits):
        q = w.pr.parameters[k]
        p.p(q["label"] + unit_text(q), 26 if not a else 16, "ink")
        p.add(Field("", lambda t, k=k: typed(k, t), "A number or a formula", q["label"]))
        why = w.pr.parameter(k)[1]
        if why and str(q["value"]).strip():
            p.p(why, 4, "signal")
    p.add(Tick("Keep in your setup for the next part", keep, lambda on: setattr(w, "keep_limits", on)), 22)
    after(w, p, i)
    p.words(ask_word(w, i), ("All limits", lambda: w.open(limits)))


def after(w, p, i):
    """The button that moves on without settling this one."""
    items = w.found.items
    k = items.index(i)
    p.go("Next" if k + 1 < len(items) else "Back to the list", (lambda: w.swap(item, items[k + 1].id)) if k + 1 < len(items) else w.back)


def save_setup(w, what):
    try:
        w.setup_path().parent.mkdir(parents=True, exist_ok=True)
        company.save(w.setup, w.setup_path(), w.memory["drawn_by"], what)
    except (company.BadSetup, OSError) as e:
        w.say(f"Your setup was not changed. {e}", bad=True)


def sign_item(w, p, i):
    """Things the shape cannot show. One signature at a time."""
    r = i.results[0]
    w.scene()
    p.h1(r.rule.title)
    p.p(r.rule.help or "The shape alone cannot show this, so a person signs for it. The name and the date go into the check report.")
    if r.rule.source:
        p.p(f"Comes from: {origin(r.rule)}.")
    if len(i.results) > 1:
        p.p(f"{words(len(i.results) - 1, 'more signature')} after this.")
    by, what = Field(w.memory["drawn_by"], None, "Your name", "Signed by"), Field("", None, "Such as a calculation, a photo or an email", "What shows it")
    p.p("Signed by", 26, "ink")
    p.add(by)
    p.p("What shows it", 14, "ink")
    p.add(what)

    def sign():
        if not by.text().strip():
            by.mark(True)
            return by.setFocus()
        w.memory.keep(drawn_by=by.text().strip())
        w.change(lambda q: q.confirm(r.rule.id, by.text(), what.text()))
    p.go("Sign", sign)
    p.words(ask_word(w, i), ("Does not apply here", lambda: w.change(lambda q: [setattr(x, "on", False) for x in q.rules if x.id == r.rule.id])))


# ---------- what the workshop would ring up to ask ----------
def question_item(w, p, i):
    q = i.questions[0]
    part = w.pr.part
    fs = [f for f in (part.feature(x) for x in i.features) if f]
    ds = hold.datums(part) if q.id == "datums" else []
    w.scene(features=fs, marks=[Mark(w.place + 1, spots_of(part, fs), i.must)] if fs else [], letters=[(d.letter, d.at, d.normal) for d in ds if d.kind != "axis"])
    p.h1(q.text)
    p.p(q.why + (f" {words(len(i.questions) - 1, 'more detail')} after this." if len(i.questions) > 1 else ""))
    job = {"part_no": "Part number", "quantity": "How many"}
    skip = None if q.must else ("Not needed", lambda: w.change(lambda x: x.answers.__setitem__(q.id, "not needed")))
    if q.id == "material":
        p.line("Material", material_menu(w), gap=24)
    elif q.id in job or not q.options and q.where == "drawing":
        box = p.add(Field("", lambda t: t and w.change(lambda x: x.job.__setitem__(q.id, t)), job.get(q.id, "Type the answer"), q.text), 24)
        if not w.column.isAncestorOf(w.focusWidget() or w):
            box.setFocus()
        p.go("Use this", lambda: box.finished() or (box.setFocus() if not box.text().strip() else None))
    elif q.id == "k_factor":
        now = w.pr.parameters["k_factor"]["value"]
        box = p.add(Field("", lambda t: t and w.change(lambda x: x.parameters["k_factor"].update(value=t)), f"{now} is in use", "K-factor"), 24)
        p.go("Use this", lambda: box.finished() or (box.setFocus() if not box.text().strip() else None))
        skip = (f"Keep {now}", lambda: w.change(lambda x: x.answers.__setitem__(q.id, "kept")))
    elif q.id == "datums":
        for n, d in enumerate(ds):
            p.entry(f"{d.letter}: {d.text}", d.why, gap=24 if not n else 14)
        p.go("Use these", lambda: w.change(lambda x: audit.answer(x, ("datums", None, None))))
        skip = ("Choose others", lambda: (w.change(lambda x: audit.answer(x, ("datums", None, None))), w.go("making"), w.open(__import__("firstoff.ui.stage_making", fromlist=["x"]).measure_from)))
    for n, (t, act) in enumerate(q.options if q.id != "datums" else ()):
        p.add(Go(t, lambda act=act: w.change(lambda x: audit.answer(x, act)), kind="plain"), 28 if not n else 10)
    more = None
    if q.id.startswith(("thread:", "fit:")):
        from . import stage_drawing
        more = ("Something else", lambda: w.open(stage_drawing.size, f"{q.feature}.diameter"))
    elif q.options and q.id in ("roughness", "edges", "grain", "build_way") or q.options and q.where == "drawing" and not q.id.startswith(("thread", "fit", "datums")):
        p.add(Field("", lambda t: t and w.change(lambda x: x.job.__setitem__(q.id, t)), "Or type your own", "Or type your own"), 14)
    p.words(more, skip, ask_word(w, i))


def file_item(w, p, i):
    w.scene()
    if i.id == "file:size":
        big = max(w.pr.part.length, w.pr.part.width, w.pr.part.height)
        p.h1(f"Is it really {number(big)} mm long?")
        p.p("That is an unusual size for a part, which often means the CAD was drawn in another unit.")
        for n, (factor, why) in enumerate(health.odd_size(w.pr.part.original)):
            p.add(Go(f"It should be {number(big * factor)} mm. {why}"[:60], lambda f=factor: w.rework(lambda q: q.rescale(f), "Measuring it again at the right size"), kind="plain"), 28 if not n else 10)
        p.go("The size is right", lambda: w.change(lambda q: q.answers.__setitem__(i.id, "right")))
        return
    p.h1(i.title)
    p.p(i.line)
    if i.finding.level == "bad":
        p.p("Until then the part can be looked at and drawn, but not released.")
        after(w, p, i)
    else:
        p.go("It does not matter here", lambda: w.change(lambda q: q.answers.__setitem__(i.id, "accepted")))
    p.words(ask_word(w, i), ("How it was read", lambda: w.open(__import__("firstoff.ui.stage_part", fromlist=["x"]).mended)))


# ---------- every check ----------
def every(w, p):
    f, pr = w.found, w.pr
    w.scene()
    p.back("Check", w.back)
    p.h1("Every check")
    rank = {"FAIL": 0, "OPEN": 1, "ADVICE": 2, "CONFIRMED": 3, "PASS": 4, "NONE": 5}
    mark = {"FAIL": "fail", "OPEN": "open", "ADVICE": "advice", "CONFIRMED": "pass", "PASS": "pass", "NONE": "none"}
    groups = {"To settle": [r for r in f.ev.rules if r.status in ("FAIL", "OPEN", "ADVICE") and r not in f.left], "Left as drawn": f.left, "Passed": [r for r in f.ev.rules if r.status in ("PASS", "CONFIRMED")], "Nothing on this part to check": [r for r in f.ev.rules if r.status == "NONE"]}
    for name, rs in groups.items():
        if rs:
            p.head(name, 28)
            for r in sorted(rs, key=lambda r: rank[r.status]):
                x = r.worst
                line = ("None found" if not x.measured else f"{number(x.measured)} found") if x and x.measured is not None and r.rule.measure.startswith("count(") else f"{shown(x.measured, unit_of(r.rule))}, wants {limit_text(r.rule, x)}" if x and x.measured is not None else x.why if x and r.status in ("OPEN", "CONFIRMED") else ""
                p.entry(r.rule.title, line if r.status != "NONE" else "", lambda r=r: w.open(one_check, r.rule.id), mark=mark[r.status], gap=14, strong=False, filled=True)
    if f.ev.dimensions:
        p.head("Sizes you set", 28)
        from . import stage_drawing
        for d in f.ev.dimensions:
            p.entry(d.label, f"{number(d.measured) if d.measured is not None else 'Gone'}, wants {number(d.nominal)} +{number(d.plus)} −{number(d.minus)}", lambda d=d: w.open(stage_drawing.size, d.key), mark=mark[d.status], gap=14, strong=False)
    off = [r for r in pr.rules if not r.on]
    if off:
        p.head("Switched off", 28)
        for r in off:
            p.entry(r.title, "Switch on", lambda r=r: switch(w, r.id, True), gap=12, strong=False)
    p.go("Add a check", lambda: edit_check(w, None))
    p.words(("Add a set of checks", lambda: sets(w)), ("Limits", lambda: w.open(limits)))


def origin(rule):
    """Where a check comes from, without the web address. The report prints it in full."""
    return re.sub(r"\s*\([^()]*\.\w{2,}/[^()]*\)", "", rule.source).rstrip(". ")


def switch(w, rid, on):
    w.change(lambda q: [setattr(r, "on", on) for r in q.rules if r.id == rid])


def edit_check(w, rule):
    from .ruleeditor import RuleEditor
    RuleEditor(w, rule).exec()


def sets(w):
    from PySide6.QtWidgets import QFileDialog

    from . import window
    m = QMenu(w)
    m.setFont(theme.font(15))

    def add(s):
        n = []
        w.change(lambda q: n.append(q.add_rule_set(s)))
        w.say(f"{words(n[0], 'check')} added from {s['name']}." if n and n[0] else f"Every check in {s['name']} is already here.")
    for s in rules.library(window.USER / "rulesets"):
        m.addAction(s["name"]).triggered.connect(lambda _=False, s=s: add(s))
    m.addSeparator()

    def load():
        f, _ = QFileDialog.getOpenFileName(w, "Open a set of checks", str(window.USER / "rulesets"), "Sets of checks (*.json)")
        if f:
            try:
                add(rules.load_set(f))
            except (ValueError, KeyError, TypeError):
                w.say("That file is not a set of checks.", bad=True)

    def keep():
        (window.USER / "rulesets").mkdir(parents=True, exist_ok=True)
        f, _ = QFileDialog.getSaveFileName(w, "Save the checks as a set", str(window.USER / "rulesets" / "My checks.json"), "Sets of checks (*.json)")
        if f:
            from pathlib import Path
            mine = [r for r in w.pr.rules if r.origin != "process"]
            rules.save_set(f, Path(f).stem, mine, {k: q for k, q in w.pr.parameters.items() if q.get("group") == "yours" or any(re.search(rf"\b{k}\b", f"{r.measure} {r.limit} {r.upper} {r.where}") for r in mine)})
            w.say(f"{words(len(mine), 'check')} saved as a set.")
    m.addAction("Open a set from a file").triggered.connect(lambda _=False: load())
    a = m.addAction("Save the ones added to this part as a set")
    a.setEnabled(any(r.origin != "process" for r in w.pr.rules))
    a.triggered.connect(lambda _=False: keep())
    from PySide6.QtGui import QCursor
    m.exec(QCursor.pos())


def one_check(w, p, rid):
    r = next((r for r in w.found.ev.rules if r.rule.id == rid), None)
    p.back("Back", w.back)
    if r is None:
        p.h1("This check is switched off")
        return
    fs = [i.feature for i in r.items if i.feature]
    hot = theme.now["signal"] if r.status in ("FAIL", "ADVICE") else PLACE
    w.scene(paint={x: hot for x in faces_of([i.feature for i in r.items if i.feature and i.status == r.status])}, lines=measure_lines(w, r, r.worst))
    p.h1(r.rule.title)
    p.p(f"{r.rule.words()}. " + ("It must be met." if r.rule.severity == "must" else "Advice only."))
    if r.rule.source:
        p.p(f"Comes from: {origin(r.rule)}.")
    if len(fs) > 0:
        for n, i in enumerate(sorted((i for i in r.items if i.feature), key=lambda i: i.margin if i.margin is not None else math.inf)[:40]):
            p.line(f"{NAMES[i.feature.kind]} {i.feature.id}", Word(shown(i.measured, unit_of(r.rule)) if i.measured is not None else i.why[:24] or "–", lambda i=i: w.open(feature, i.feature.id), strong=True), gap=24 if not n else 0)
    elif r.worst:
        x = r.worst
        p.line("Found", "None" if x.measured == 0 and r.rule.measure.startswith("count(") else shown(x.measured, unit_of(r.rule)) if x.measured is not None else "–", gap=24)
        p.line("Wanted", "None" if x.limit == 0 and r.rule.measure.startswith("count(") else limit_text(r.rule, x))
        if x.why:
            p.p(x.why)
    used = [k for k, q in w.pr.parameters.items() if re.search(rf"\b{k}\b", f"{r.rule.measure} {r.rule.limit} {r.rule.upper} {r.rule.where}")]
    if used:
        p.head("The limits it uses")
        for k in used:
            limit_line(w, p, k)
    if r in w.found.left:
        p.go("Settle it after all", lambda: w.change(lambda q: q.answers.pop(todo.left_key(rid), None)))
    if r.rule.kind == "confirm" and r.status == "CONFIRMED":
        p.go("Remove the signature", lambda: w.change(lambda q: q.confirm(rid, "")))
    p.words(("Change the check", lambda: edit_check(w, r.rule)), ("Switch it off", lambda: (switch(w, rid, False), w.back())),
            ("Remove it", lambda: (w.change(lambda q: setattr(q, "rules", [x for x in q.rules if x.id != rid])), w.back())) if r.rule.origin != "process" else None)


def limit_line(w, p, k, gap=8):
    q = w.pr.parameters[k]
    if q.get("choices"):
        from .widgets import Menu
        return p.line(q["label"], Menu(list(q["choices"]), q["value"], lambda v: w.change(lambda x: x.parameters[k].update(value=v)), q["label"], wide=150), gap)
    got, why = w.pr.parameter(k)
    box = Field(q["value"], lambda t: w.change(lambda x: x.parameters[k].update(value=t)), "Ask", q["label"], 130, True)
    box.setToolTip(q.get("source", ""))
    box.setCursorPosition(0)
    unit = q.get("unit", "")
    p.line(q["label"] + unit_text(q), box, gap)
    if why and str(q["value"]).strip():
        box.mark(True)
        p.p(why, 0, "signal")
    elif not re.fullmatch(r"\s*-?[\d.]*\s*", str(q["value"])) and got is not None:
        p.p(f"Works out to {shown(got)} {unit} on this part.", 0)


def limits(w, p):
    """Every limit in use, with where it came from."""
    pr = w.pr
    w.scene()
    p.back("Back", w.back)
    p.h1("Limits")
    p.p("A number, or a formula such as 2 * thickness. Change one and everything that uses it is checked again.")
    names = {"workshop": "From your workshop", "limit": "For this way of making it", "yours": "Your own", "cost": "For the time estimate"}
    for g, t in names.items():
        ks = [k for k, q in pr.parameters.items() if (q.get("group") or "limit") == g or g == "limit" and q.get("group") not in names]
        if ks:
            p.head(t)
            for k in ks:
                limit_line(w, p, k)
    p.head("Add your own")
    name, value = Field("", None, "Name, such as min_gap", "Name of the new limit"), Field("", None, "Number or formula", "Value of the new limit")
    p.add(name, 6)
    p.add(value, 6)
    wrong = p.p(" ", 4, "signal")

    def add():
        n, v = name.text().strip(), value.text().strip()
        bad = ("Use small letters, digits and _ for the name, starting with a letter." if not re.fullmatch(r"[a-z][a-z0-9_]*", n) else f"“{n}” is already in use." if n in pr.names() else "Type a value too." if not v else "")
        if bad:
            return wrong.say(bad)
        w.change(lambda x: x.parameters.update({n: dict(label=n, value=v, unit="", source="Set by you", group="yours")}))
    p.go("Add it", add)
    p.words(("Keep all of these in your setup", lambda: keep_limits(w)))


def keep_limits(w):
    base = processes.all()[w.pr.process].parameters if w.pr.process else {}
    mine = {k: str(q["value"]) for k, q in w.pr.parameters.items() if k in base and str(q["value"]).strip() and str(q["value"]) != str(base[k]["value"])}
    if not mine:
        return w.say("None of them differ from the standard values.")
    w.setup["limits"].setdefault(w.pr.process, {}).update(mine)
    save_setup(w, f"{len(mine)} limits kept from {w.pr.job['title'] or 'a part'}")
    w.say(f"{words(len(mine), 'limit')} kept for the next part.")


# ---------- one feature ----------
def feature(w, p, fid):
    """Everything known about one hole, pocket or bend."""
    f, pr = w.pr.part.feature(fid), w.pr
    p.back("Back", w.back)
    if f is None:
        p.h1(f"{fid} is no longer on the part")
        return
    first = next((n for n in ("diameter", "radius", "width", "length") if evidence.line(pr.part, f, n)), None)
    line = [(*evidence.line(pr.part, f, first), ({"diameter": "Ø", "radius": "R"}.get(first, "")) + number(f.v[first]))] if first else []
    w.scene(features=[f], paint={x: PLACE for x in faces_of([f])}, lines=line)
    p.h1(f"{NAMES[f.kind]} {f.id}")
    if f.kind not in ("corner", "fillet", "round", "bend", "diameter", "sharp_corner", "taper"):
        p.p(drawing.Words(pr).feature(f))
    from . import stage_drawing
    chars = [c for c in pr.characteristics() if c.feature == fid]
    for n, c in enumerate(chars):
        p.line(c.label.split(", ", 1)[-1].capitalize(), Word(c.text(), lambda c=c: w.open(stage_drawing.size, c.key), strong=True), gap=24 if not n else 0)
    mine = [(r, i) for r in w.found.ev.rules for i in r.items if i.feature and i.feature.id == fid and r.status != "NONE"]
    if mine:
        p.head("Checks on it")
        for r, i in mine:
            p.entry(r.rule.title, "", lambda r=r: w.open(one_check, r.rule.id), mark={"FAIL": "fail", "OPEN": "open", "ADVICE": "advice"}.get(i.status, "pass"), gap=10, strong=False)
    if f.kind == "hole" and f.info["type"] == "plain" and pr.part.valid:
        p.words(("Change its size", lambda: w.open(resize, fid)))


def resize(w, p, fid):
    """Any hole can be given another size, whether a check asks for it or not."""
    from ..core import fixes
    f = w.pr.part.feature(fid)
    t = w.trial
    w.scene(features=[f] if f else [], paint={x: theme.now["signal"] for x in t["made"].faces} if t and t["state"] == "ready" else {x: PLACE for x in faces_of([f])})
    p.back("Back", w.back)
    if f is None:
        p.h1(f"{fid} is no longer on the part")
        return
    now = f.v["diameter"]
    p.h1(f"Change hole {fid}")
    p.p(f"It is Ø{number(now)} in the CAD.")

    def typed(text):
        try:
            d = float(text.lstrip("Ø"))
            assert d > 0
        except (ValueError, AssertionError):
            return
        w.drop_trial()
        w.try_fix({**fixes.hole_size(w.pr.part, f, d), "title": f"Hole {fid} made Ø{number(d)}"})
    box = p.line("New diameter, mm", Field(number(t["step"].get("d")) if t else "", typed, number(now), "New diameter", 110, True), gap=24)
    if t and t["state"] == "failed":
        p.p(t["why"], 14, "ink")
    if not t:
        box.setFocus()
    p.go("Make the change on a copy", lambda: (w.keep_trial(), w.back()), bool(t and t["state"] == "ready"))


__all__ = ["root", "item", "feature", "few"]
