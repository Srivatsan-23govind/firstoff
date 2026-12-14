"""Everything found out about a job, boiled down to one ordered list of things a person still has to settle."""
import re
from dataclasses import dataclass, field

from . import cost, fixes
from .dims import number
from .health import odd_size

COUNT = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve")


@dataclass
class Item:
    id: str
    kind: str                       # file, rule, limit, sign, size, question, details
    title: str
    line: str = ""                  # one short sentence under the title
    must: bool = True               # the part cannot be released as finished without it
    features: list = field(default_factory=list)
    result: object = None           # the rule result it came from
    results: list = field(default_factory=list)
    offers: list = field(default_factory=list)
    questions: list = field(default_factory=list)
    finding: object = None
    limits: list = field(default_factory=list)      # names of the blank limits


@dataclass
class Found:
    ev: object
    items: list = field(default_factory=list)
    left: list = field(default_factory=list)        # results someone decided to leave as drawn
    asked: set = field(default_factory=set)         # item ids sent to the designer
    plan: object = None
    estimates: list = field(default_factory=list)
    drivers: list = field(default_factory=list)
    pull: object = None
    flat: object = None
    flat_problem: str = ""
    settings: object = None

    @property
    def must(self):
        return [i for i in self.items if i.must]

    @property
    def passed(self):
        return self.ev.count("PASS") + self.ev.count("CONFIRMED")


def words(n, one, many=None, lower=False):
    """Four things. Numbers up to twelve are written out."""
    w = COUNT[n] if n < len(COUNT) else str(n)
    return f"{w.lower() if lower else w} {one if n == 1 else many or one + 's'}"


def listed(ids):
    """H1, H2 and H3."""
    ids = list(ids)
    return ids[0] if len(ids) == 1 else ", ".join(ids[:-1]) + f" and {ids[-1]}" if ids else ""


def start(text):
    """With a capital to begin."""
    return text[:1].upper() + text[1:]


def few(ids, most=4):
    ids = list(dict.fromkeys(ids))
    return listed(ids) if len(ids) <= most else f"{', '.join(ids[:most - 1])} and {len(ids) - most + 1} more"


def blank_limits(project, r):
    """The limits that have to be typed in before this rule can be checked, if that is all that is missing."""
    if not any("is blank" in (i.why or "") for i in r.items):
        return []
    text = " ".join((r.rule.measure, r.rule.limit, r.rule.upper, r.rule.where))
    return [k for k, p in project.parameters.items() if not p.get("choices") and not str(p["value"]).strip() and (re.search(rf"\b{k}\b", text) or any(f"“{p['label']}” is blank" in (i.why or "") for i in r.items))]


def line_of(project, r):
    """One sentence with the numbers in it."""
    from .report import limit_text, shown, unit_of
    w = r.worst
    if w is None:
        return ""
    if w.measured is None:
        return w.why
    unit = unit_of(r.rule)
    if r.rule.measure.startswith("count(") or r.rule.measure == "undercuts":
        n = int(w.measured)
        return f"{words(n, 'place')} on the part"
    got = shown(w.measured, unit)
    bad = [i for i in r.items if i.status in ("FAIL", "ADVICE")]
    where = f" at {w.feature.id}" if w.feature and len(bad) > 1 else ""
    return f"{got}{where}, wants {limit_text(r.rule, w)}"


def title_of(r):
    """The rule in words, with the features that break it."""
    ids = [i.feature.id for i in r.items if i.feature and i.status in ("FAIL", "ADVICE")]
    return r.rule.title + (f": {few(ids)}" if ids else "")


def left_key(rule_id):
    return f"left:{rule_id}"


def look(project):
    """Work everything out once. Slow parts included, so call it away from the window."""
    pr = project
    ev = pr.evaluate()
    f = Found(ev)
    offers = fixes.offers(pr, ev)
    f.asked = {k[4:] for k in pr.answers if k.startswith("ask:")}
    health = pr.health.about(pr.body) if pr.health else []
    out = f.items
    for n, h in enumerate(h for h in health if h.level in ("bad", "ask")):
        key = f"file:{h.text[:60]}"
        if h.level == "bad" or key not in pr.answers:
            out.append(Item(key, "file", "The file has a fault" if h.level == "bad" else "Something in the file needs a decision", h.text, h.level == "bad", finding=h))
    if pr.scale == 1.0 and "file:size" not in pr.answers and (sizes := odd_size(pr.part.original)):
        out.append(Item("file:size", "file", "The size looks unusual", f"{number(max(pr.part.length, pr.part.width, pr.part.height))} mm. {sizes[0][1]}", True))
    fails, opens, signs, advice, waits = [], {}, [], [], []
    for r in ev.rules:
        mine = [o for o in offers if o.rule == r.rule.id]
        if r.status in ("FAIL", "ADVICE", "OPEN") and left_key(r.rule.id) in pr.answers:
            f.left.append(r)
            continue
        if r.status in ("FAIL", "ADVICE") and r.rule.measure.strip() == "tightest_tolerance" and r.worst and isinstance(r.worst.limit, (int, float)):
            for k, half in pr.held():
                if half < r.worst.limit:
                    c = next((c for c in pr.characteristics() if c.key == k), None)
                    if c:
                        (fails if r.status == "FAIL" else advice).append(Item(f"tight:{k}", "tight", f"{start(name_of(c))} is closer than {NAMES.get(pr.process, 'the process')} holds",
                                                                              f"±{number(half, 4)} asked for, ±{number(r.worst.limit, 4)} held", r.status == "FAIL", [c.feature] if c.feature != "part" else [], r))
            continue
        if r.status in ("FAIL", "ADVICE"):
            ids = [i.feature.id for i in r.items if i.feature and i.status == r.status]
            for o in mine:
                ids += [x for x in o.features if x not in ids]
            i = Item(f"rule:{r.rule.id}", "rule", r.rule.title, line_of(pr, r), r.status == "FAIL", ids, r, offers=mine)
            (fails if r.status == "FAIL" else advice).append(i)
        elif r.status == "OPEN":
            blank = blank_limits(pr, r)
            if r.rule.kind == "confirm":
                signs.append(r)
            elif pr.material is None and any("Choose a material" in (x.why or "") for x in r.items):
                waits.append(r)
            elif blank:
                for k in blank:
                    opens.setdefault(k, []).append(r)
            else:
                fails.append(Item(f"rule:{r.rule.id}", "rule", r.rule.title, line_of(pr, r) or "Could not be measured", True, [x.feature.id for x in r.items if x.feature], r))
    for d in ev.dimensions:
        if d.status in ("FAIL", "OPEN"):
            fid = d.key.split(".")[0]
            text = f"{number(d.measured)} in the CAD, {number(d.nominal)} asked for" if d.measured is not None else "It is no longer on the part"
            fails.append(Item(f"size:{d.key}", "size", d.label, text, True, [fid] if fid != "part" else []))
    loose = [o for o in offers if not o.rule]
    for o in loose:
        fails.append(Item(f"fix:{o.kind}:{','.join(o.features)}", "rule", o.title, o.why, o.kind == "bend_radius", list(o.features), offers=[o]))
    questions = pr.questions()
    if pr.material is None and (q := next((q for q in questions if q.id == "material"), None)):     # first, because other checks wait for it
        questions = [x for x in questions if x is not q]
        out.append(Item("ask:material", "question", q.text, f"{words(len(waits), 'check')} {'waits' if len(waits) == 1 else 'wait'} for it." if waits else q.why, True, questions=[q], results=waits))
    out += fails
    if opens:
        names = [pr.parameters[k]["label"] for k in opens]
        out.append(Item("limits", "limit", f"{words(len(opens), 'limit')} only the workshop knows", start(few(dict.fromkeys(n.split(",")[0][0].lower() + n.split(",")[0][1:] for n in names), 3)), True, limits=list(opens), results=[r for rs in opens.values() for r in rs]))
    if signs:
        out.append(Item("sign", "sign", f"{words(len(signs), 'thing')} a person has to sign for", "The shape alone cannot show " + ("it" if len(signs) == 1 else "them"), True, results=signs))
    details = []
    for q in questions:
        if q.feature:
            holes = re.findall(r"\b[A-Z]+\d+\b", q.text)
            out.append(Item(f"ask:{q.id}", "question", q.text, q.why, q.must, [h for h in holes if pr.part.feature(h)] or [q.feature], questions=[q]))
        else:
            details.append(q)
    if details:
        names = [SHORT.get(q.id) or q.text.rstrip("?").lower() for q in details]
        out.append(Item("details", "details", f"{words(len(details), 'detail')} the workshop will ask for", start(few(names, 5)), any(q.must for q in details), questions=details))
    out += advice
    f.items = sorted(out, key=lambda i: (i.id in f.asked, not i.must))
    if pr.process in ("milling", "turning", "custom") or pr.part.family == "machined" and pr.process is None:
        f.plan = pr.plan()
    if pr.process == "moulding":
        f.pull = pr.pull()
    if pr.part.family == "sheet":
        f.flat, f.flat_problem = pr.flat(), pr.flat_problem() or ""
    f.estimates = pr.estimates()
    f.drivers = cost.drivers(pr)
    return f


NAMES = {"milling": "ordinary milling", "turning": "ordinary turning", "laser": "cutting", "sheet": "bending", "printing": "printing", "moulding": "moulding"}


def name_of(c):
    """hole H5, or overall length"""
    return c.label.split(", ")[0] if c.feature != "part" else c.label


SHORT = {"material": "material", "part_no": "part number", "quantity": "how many", "roughness": "surface finish", "edges": "sharp edges", "datums": "faces to measure from", "k_factor": "K-factor",
         "grain": "grain direction", "build_way": "print direction"}


def settled(found):
    """Can it be released as finished?"""
    return found.ev.verdict == "COMPLIES" and not found.must


def steps(item):
    """An item's repairs, grouped: alternatives for the same place go together, different places follow each other."""
    out = []
    for o in item.offers:
        key = tuple(o.features)
        hit = next((g for g in out if g[0] == key), None)
        if hit:
            hit[1].append(o)
        else:
            out.append((key, [o]))
    return [g for _, g in out]
