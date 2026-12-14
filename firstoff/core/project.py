"""One job: the part, the process, the rules, the sizes asked for, and everything the user has set.

Nothing is cached between changes. Change a parameter and the next evaluate() works it all out again.
"""
import copy
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from . import dims, expr, fits, fixes, processes, rules, step_io, tolerances
from .geo import off_axis_distance
from .part import NAMES, Part

# ISO metric coarse pitches for the sizes people use most
THREADS = {"M2": .4, "M2.5": .45, "M3": .5, "M4": .7, "M5": .8, "M6": 1.0, "M8": 1.25, "M10": 1.5, "M12": 1.75, "M16": 2.0, "M20": 2.5}
PART_WORDS = {"length", "width", "height", "thickness", "min_wall", "volume", "area", "family", "mass"}


class StepMoved(Exception):
    """The saved job is fine but its STEP file is not where it was."""
    def __init__(self, project_file, step):
        self.project_file, self.step = project_file, step
        super().__init__(f"{Path(step).name} has moved. Show where it is now.")


@dataclass
class DimResult:
    key: str
    label: str
    measured: float
    nominal: float
    plus: float
    minus: float
    status: str
    unit: str = "mm"

    @property
    def off(self):
        return None if self.measured is None else self.measured - self.nominal


@dataclass
class Evaluation:
    verdict: str
    rules: list
    dimensions: list
    warnings: list = field(default_factory=list)

    def count(self, status):
        return sum(r.status == status for r in self.rules) + sum(d.status == status for d in self.dimensions)


class Lazy(dict):
    """Facts about the part. The slow ones are only worked out when a rule asks for them."""
    def __init__(self, project, **have):
        super().__init__(have)
        self.pr = project

    SLOW = {"least_draft": lambda pr: pr.pull().draft, "undercuts": lambda pr: len(pr.pull().stuck), "setups": lambda pr: len(pr.plan().setups)}

    def __contains__(self, k):
        return super().__contains__(k) or k in self.SLOW

    def __iter__(self):
        return iter([*super().keys(), *self.SLOW])

    def __missing__(self, k):
        self[k] = self.SLOW[k](self.pr)
        return self[k]


class Names:
    """Everything a rule or parameter may mention, looked up only when it is asked for."""
    def __init__(self, project, feature):
        self.pr, self.f, self.busy = project, feature, []
        self.own = {}
        if feature is not None:
            self.own = {k: None for k in rules.MEASURES.get(feature.kind, {})}
            self.own.update(feature.v)
            self.own.update({k: v for k, v in feature.info.items() if isinstance(v, (str, bool))})
            if feature.kind == "hole":
                t = project.threads.get(feature.id)
                self.own.update(thread_size=float(t[1:]) if t else 0.0, thread=t or "")
        self.part = project.facts()
        self.calls = {"count": self.count, "distance": self.distance}
        self.features = {f.id: f for f in project.part.features}

    def __iter__(self):
        return iter([*self.own, *self.pr.parameters, *self.part, *self.calls, *self.features])

    def __contains__(self, k):
        return k in self.own or k in self.pr.parameters or k in self.part or k in self.calls or k in self.features

    def __getitem__(self, k):
        if k in self.own:
            return self.own[k]
        if k in self.pr.parameters:
            p = self.pr.parameters[k]
            if p.get("choices"):
                return p["value"]
            if not str(p["value"]).strip():
                raise expr.NotMeasured(f"“{p['label']}” is blank. Ask the workshop and type it in")
            if k in self.busy:
                raise expr.BadExpression(f"These parameters go round in a circle: {', '.join(self.busy)}.")
            self.busy.append(k)
            try:
                return expr.value(p["value"], self)
            finally:
                self.busy.remove(k)
        if k in self.part:
            return self.part[k]
        if k in self.calls:
            return self.calls[k]
        f = self.features[k]
        return {**{m: None for m in rules.MEASURES.get(f.kind, {})}, **f.v, **{a: b for a, b in f.info.items() if isinstance(b, (str, bool))}}

    # dict unpacking is used by the expression reader to list functions
    def keys(self):
        return [k for k in self.calls]

    def count(self, kind, where=""):
        if kind not in NAMES:
            raise expr.BadExpression(f"“{kind}” is not a kind of feature. Use one of: {', '.join(NAMES)}.")
        return sum(1 for f in self.pr.part.of(kind) if not where or expr.value(where, Names(self.pr, f)))

    def distance(self, a, b):
        for k in (a, b):
            if k not in self.features:
                raise expr.NotMeasured(f"there is no {k} on this part")
        return off_axis_distance(self.features[a], self.features[b])


class Project:
    exact = .005                # "equal to" means within this many mm of the number typed

    def __init__(self):
        self.file = self.step = self.step_print = None
        self.bodies, self.body = [], None
        self.part = self.process = None
        self.material = None
        self.parameters, self.rules, self.confirmations = {}, [], {}
        self.targets, self.tolerances, self.threads = {}, {}, {}
        self.files = {}
        self.fixes, self.original = [], None            # repairs to a copy, in order; the part as it came from CAD
        self.lost_fixes = None
        self.health = None                              # what the file was like when it was opened
        self.answers, self.fields = {}, []              # questions settled in words; the company's own job fields
        self.datums, self.geometry = [], []             # faces to measure from; flatness, position and the like
        self.revisions, self.setup = [], None           # [{rev, date, text, by, changed}]; which company setup and version was used
        self.supplier, self.approval = "", {}
        self.tools, self.scale = [], 1.0                # the company's cutters [{d, reach}]; correction when the CAD was in another unit
        self._plan = self._pull = None
        self.job = dict(part_no="", title="", revision="A", quantity="1", finish="As made", drawn_by="", customer="", note="")
        self.grade = "m"
        self.drawing = dict(paper="auto", scale="auto", projection="first", hidden=True, iso=True, dims=True, tags=True, section=True, extra=[], notes=None)

    # ---------- part ----------
    @classmethod
    def from_step(cls, path, body=None):
        pr = cls()
        pr.load_step(path, body)
        return pr

    def load_step(self, path, body=None):
        self.bodies = step_io.load(path)
        self.health = self.bodies.health
        if self.scale != 1.0:
            self.bodies = self._scaled(self.scale)
        self.step, self.step_print = str(Path(path).resolve()), step_io.fingerprint(path)
        names = [n for n, _ in self.bodies]
        self.choose_body(body if body in names else names[0])

    def choose_body(self, name):
        self.body, self.fixes = name, []
        self.original = Part(name, dict(self.bodies)[name])
        self.set_part(self.original)

    # ---------- repairs ----------
    def fix(self, step):
        """Repair the working copy. The CAD file and the original body stay as they are."""
        if self.original is None:
            self.original = self.part
        made = fixes.make(self.part, step)
        self._swap(Part(self.part.name, made.solid))
        self.fixes.append({"step": step, "volume": made.volume, "moved": made.moved, "title": step.get("title", "")})
        return made

    def unfix(self, n=1):
        """Take back the last repairs by replaying the ones before them on the original body."""
        keep = self.fixes[:len(self.fixes) - n]
        self._replay([f["step"] for f in keep])
        self.fixes = keep

    def _replay(self, steps):
        part = self.original
        for s in steps:
            part = Part(part.name, fixes.make(part, s).solid)
        self._swap(part)

    def rescale(self, factor):
        """The CAD was drawn in another unit. Everything is measured again at the right size."""
        self.bodies = self._scaled(factor)
        self.scale *= factor
        self.choose_body(self.body)

    def _scaled(self, factor):
        from . import health
        return [(n, health.scaled(s, factor)) for n, s in self.bodies]

    def _swap(self, part):
        if part is not self.part:
            part.keep_ids(self.part)
        self.set_part(part)

    def set_part(self, part):
        self.part = part
        self.body = self.body or part.name
        self._flat = self._plan = self._pull = None
        if not self.job["title"]:
            self.job["title"] = part.name

    def reload(self):
        """The STEP file was saved again. Returns (features gone, features new)."""
        old, steps = self.part, [f["step"] for f in self.fixes]
        kept = self.fixes
        self.load_step(self.step, self.body)
        lost = None
        try:
            if steps:
                self._replay(steps)
                self.fixes = kept
        except fixes.CannotFix as e:                    # the place that was repaired has changed in CAD
            self.set_part(self.original)
            lost = str(e)
        self.lost_fixes = lost
        return self.part.keep_ids(old)

    def changed_on_disk(self):
        try:
            return self.step and step_io.fingerprint(self.step) != self.step_print
        except OSError:
            return False

    # ---------- choices ----------
    def set_process(self, pid):
        old = self.process and processes.all()[self.process]
        new = processes.all()[pid] if pid else None
        if old:
            for k, p in old.parameters.items():
                mine = self.parameters.get(k)
                if mine and (not new or k not in new.parameters) and mine["value"] == p["value"]:
                    del self.parameters[k]
            self.rules = [r for r in self.rules if r.origin != "process"]
        self.process = pid
        if new:
            for k, p in new.parameters.items():
                if k not in self.parameters or old and self.parameters[k]["value"] == old.parameters.get(k, {}).get("value"):
                    self.parameters[k] = dict(p)
            self.rules = [rules.Rule(**asdict(r)) for r in new.rules] + self.rules
            self.files = {f["kind"]: f["on"] for f in new.files}
            self.grade = new.grade

    def set_material(self, name, group=None, density=None):
        m = next((m for m in processes.materials() if m["name"] == name), None) or dict(name=name, group=group or "other", density=density)
        self.material = dict(m)

    def add_rule_set(self, s):
        have = {r.id for r in self.rules}
        for k, p in s.get("parameters", {}).items():
            self.parameters.setdefault(k, dict(p))
        added = [rules.Rule(**asdict(r)) for r in s["rules"] if r.id not in have]
        self.rules += added
        return len(added)

    def confirm(self, rule_id, by, evidence=""):
        if by.strip():
            self.confirmations[rule_id] = {"by": by.strip(), "evidence": evidence.strip(), "on": datetime.now().strftime("%d %b %Y"), "step": self.step_print}
        else:
            self.confirmations.pop(rule_id, None)

    # ---------- fits, datums, setup ----------
    def held(self, all_=False):
        """[(size, half its tolerance)] for sizes with their own tolerance. One that gets a finishing step of its own is not the process's to hold."""
        return [(k, (t["plus"] + t["minus"]) / 2) for d in (self.tolerances, self.targets) for k, t in d.items() if t["plus"] + t["minus"] > 0 and (all_ or f"finish:{k}" not in self.answers)]

    def finishes(self):
        """[(size, how)] for sizes the process cannot hold, that are finished another way."""
        return [(k, self.answers[f"finish:{k}"]) for k in dict.fromkeys(k for k, _ in self.held(True)) if f"finish:{k}" in self.answers]

    def set_fit(self, key, code):
        c = next(c for c in self.characteristics() if c.key == key)
        plus, minus = fits.limits(code, round(c.value, 3))
        self.tolerances[key] = {"plus": plus, "minus": minus, "fit": code}

    def plan(self):
        """How it would be held and cut. Worked out again whenever the part or a limit changes."""
        from . import hold
        key = (id(self.part), self.process, json.dumps([{k: v["value"] for k, v in self.parameters.items()}, self.tools], sort_keys=True, default=str))
        if self._plan is None or self._plan[0] != key:
            self._plan = (key, hold.plan(self))
        return self._plan[1]

    def pull(self):
        """Which way it would leave a mould."""
        from . import mould
        key = (id(self.part), str(self.job.get("pull")))
        if self._pull is None or self._pull[0] != key:
            self._pull = (key, mould.pull(self))
        return self._pull[1]

    def questions(self):
        from . import audit
        return audit.questions(self)

    def estimates(self):
        from . import distort
        return distort.estimates(self)

    # ---------- what is known about the part ----------
    def flat(self):
        """The unfolded shape of a bent part, or None."""
        from .flat import CannotUnfold, unfold
        if self.part.family != "sheet":
            return None
        k = self.parameters.get("k_factor", {"value": "0.4468"})["value"]
        made_for = (k, tuple(sorted(self.threads.items())))
        if self._flat is None or self._flat[0] != made_for:
            try:
                self._flat = (made_for, unfold(self.part, float(expr.value(k, {})), self.threads))
            except (CannotUnfold, expr.BadExpression, expr.NotMeasured) as e:
                self._flat = (made_for, str(e))
        return self._flat[1] if not isinstance(self._flat[1], str) else None

    def flat_problem(self):
        self.flat()
        return self._flat[1] if self._flat and isinstance(self._flat[1], str) else None

    def mass(self):
        d = self.material and self.material.get("density")
        return self.part.volume * float(d) * 1e-6 if d else None

    def facts(self):
        p = self.part
        size = sorted((p.length, p.width, p.height), reverse=True)
        second = [f for f in p.of("hole") if not f.info["through"] or f.info["type"] != "plain" or self.threads.get(f.id)]
        second += [f for f in p.features if f.kind == "pocket" or f.kind == "slot" and not f.info["through"]]
        off = [f for f in p.features if f.kind in ("slot", "pocket", "cutout") or f.kind == "hole" and (abs(f.axis[0]) < .99999 or math.hypot(f.at[1], f.at[2]) > 1e-4)]
        flat = self.flat() if p.family == "sheet" else None
        tight = [half for _, half in self.held()]
        return Lazy(self, length=p.length, width=p.width, height=p.height, thickness=p.thickness, min_wall=p.min_wall, volume=p.volume, area=p.area,
                    mass=self.mass(), family=p.family, longest=size[0], middle_size=size[1], shortest=size[2],
                    material=self.material and self.material["name"], material_group=self.material and self.material["group"],
                    flat_part=p.family == "plate" or p.prismatic, odd_edges=len(p.odd_edges), second_operations=len(second), off_axis_features=len(off),
                    closed_cavities=sum(f.info.get("type") == "closed cavity" for f in p.features) + p.hidden_voids,
                    unfolds=flat is not None, flat_length=flat and flat.length, flat_width=flat and flat.width,
                    largest_diameter=max((f.v["diameter"] for f in p.of("diameter")), default=None), tightest_tolerance=min(tight, default=math.inf), pi=math.pi)

    def names(self, feature=None):
        return Names(self, feature)

    def parameter(self, name):
        """(value, problem) for showing next to what was typed."""
        try:
            return Names(self, None)[name], None
        except (expr.BadExpression, expr.NotMeasured) as e:
            return None, str(e)

    # ---------- tolerances ----------
    def characteristics(self):
        return dims.characteristics(self.part, self)

    def bought(self, c):
        """Sheet comes from the mill at its own thickness, which the workshop does not make and ISO 2768 does not cover."""
        return c.key == "part.thickness" and self.process in ("laser", "sheet") and c.key not in self.tolerances

    def tolerance(self, c):
        """(plus, minus, set by hand?) for one dimension. None where the standard gives no value."""
        t = self.tolerances.get(c.key)
        if t:
            return t["plus"], t["minus"], True
        if self.bought(c):
            return None, None, False
        g = (tolerances.angle(c.side or 100, self.grade) if c.kind == "angle" else tolerances.radius(c.value, self.grade) if c.kind == "radius"
             else tolerances.linear(abs(c.value), self.grade))
        return g, g, False

    # ---------- the answer ----------
    def evaluate(self):
        p = self.part
        out = [rules.check(self, r) for r in self.rules if r.on]
        have = {c.key: c for c in self.characteristics()}
        sized = []
        for key, t in self.targets.items():
            c = have.get(key)
            if c is None:
                sized.append(DimResult(key, f"{key} is no longer on the part", None, t["nominal"], t["plus"], t["minus"], "OPEN"))
                continue
            off = c.value - t["nominal"]
            ok = -t["minus"] - expr.SAME <= off <= t["plus"] + expr.SAME
            sized.append(DimResult(key, c.label, c.value, t["nominal"], t["plus"], t["minus"], "PASS" if ok else "FAIL", c.unit))
        warn = list(p.notes)
        bad = [c for c in p.crosschecks if not c.ok]
        if bad:
            warn.append("Two ways of measuring disagree for " + ", ".join(c.name.lower() for c in bad) + ". Check these by hand in CAD.")
        if p.unrecognised:
            n = len(p.unrecognised)
            warn.append(f"{n} curved face{'s are' if n > 1 else ' is'} not a shape this program recognises, so no rule covers {'them' if n > 1 else 'it'}. The 3D view shows {'them' if n > 1 else 'it'}.")
        status = {r.status for r in out} | {d.status for d in sized}
        if "FAIL" in status:
            verdict = "DOES NOT COMPLY"
        elif not status - {"NONE"} and not (bad or p.unrecognised):
            verdict = "NO RULES" if not status else "NOTHING TO CHECK"
        elif "OPEN" in status or bad or p.unrecognised or not p.valid:
            verdict = "NOT FULLY CHECKED"
        else:
            verdict = "COMPLIES"
        return Evaluation(verdict, out, sized, warn)

    # ---------- saving ----------
    KEEP = ("body", "process", "material", "parameters", "confirmations", "targets", "tolerances", "threads", "files", "job", "grade", "drawing", "fixes",
            "answers", "fields", "datums", "geometry", "revisions", "setup", "supplier", "approval", "tools")

    def settings(self):
        """Everything the user can change, copied, for undo and for work in the background."""
        return copy.deepcopy({k: getattr(self, k) for k in (*self.KEEP[1:], "rules")})

    def restore(self, settings):
        steps = [f["step"] for f in self.fixes]
        for k, v in copy.deepcopy(settings).items():
            setattr(self, k, v)
        if [f["step"] for f in self.fixes] != steps:    # undo reached back past a repair
            self._replay([f["step"] for f in self.fixes])

    def snapshot(self):
        """A copy that later edits do not touch. The part itself is shared, since nothing changes it."""
        new = copy.copy(self)
        new.restore(self.settings())
        return new

    def save(self, path):
        path = Path(path).resolve()
        d = {k: getattr(self, k) for k in self.KEEP}
        try:
            near = str(Path(self.step).relative_to(path.parent))
        except ValueError:
            near = None
        d.update(format=1, scale=self.scale, step=self.step, step_near=near, step_print=self.step_print, rules=[asdict(r) for r in self.rules],
                 features={f.id: dict(kind=f.kind, at=f.at, axis=f.axis, v={k: v for k, v in f.v.items() if math.isfinite(v)}) for f in self.part.features})
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)                               # never leaves half a file behind
        self.file = str(path)

    @classmethod
    def open(cls, path, step=None):
        path = Path(path)
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if d["format"] != 1:
                raise step_io.CannotRead(f"{path.name} was saved by a newer version of this program.")
        except (ValueError, KeyError, UnicodeDecodeError):
            raise step_io.CannotRead(f"{path.name} is damaged or is not a job file.") from None
        tries = [step, d["step_near"] and path.parent / d["step_near"], d["step"]]
        found = next((Path(t) for t in tries if t and Path(t).is_file()), None)
        if not found:
            raise StepMoved(str(path), d["step"])
        pr = cls()
        pr.job = d["job"]
        pr.scale = d.get("scale", 1.0)
        pr.load_step(found, d["body"])
        for k in cls.KEEP:
            if k == "drawing":
                pr.drawing.update(d[k])
            elif k not in ("body", "fixes") and k in d:
                setattr(pr, k, d[k])
        pr.lost_fixes = None
        if d.get("fixes"):
            try:
                pr._replay([f["step"] for f in d["fixes"]])
                pr.fixes = d["fixes"]
            except fixes.CannotFix as e:                # the CAD changed where the repair was
                pr.set_part(pr.original)
                pr.lost_fixes = str(e)
        pr.rules = [rules.Rule(**r) for r in d["rules"]]
        pr.file = str(path.resolve())
        pr.part.keep_ids(Remembered(d["features"]))
        pr.changed_since_saved = pr.step_print != d["step_print"]
        return pr


class Remembered:
    """Features as they were when the job was saved, enough to keep their numbers."""
    def __init__(self, d):
        from .part import Feature
        self.features = [Feature(f["kind"], f["v"], {}, [], tuple(f["at"]), tuple(f["axis"]), k) for k, f in d.items()]
