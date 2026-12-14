"""Rules: what is checked, against what limit, and what came out.

    PASS        every item meets the limit
    FAIL        an item breaks a "must" rule
    ADVICE      an item breaks a "should" rule
    NONE        the part has nothing this rule applies to
    OPEN        something could not be measured or read, so nobody knows. Never counted as a pass.
    CONFIRMED   a person signed for something geometry cannot show
"""
import json
import re
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import expr

DATA = Path(__file__).resolve().parents[1] / "data"
WORDS = {"PASS": "Pass", "FAIL": "Fail", "ADVICE": "Advice", "NONE": "Nothing to check", "OPEN": "Not checked", "CONFIRMED": "Signed off"}
SCOPES = {"part": "The whole part", "hole": "Every hole", "slot": "Every slot", "pocket": "Every pocket", "cutout": "Every cut-out",
          "corner": "Every inside corner", "sharp_corner": "Every sharp inside corner", "fillet": "Every inside radius", "round": "Every outside radius",
          "bend": "Every bend", "diameter": "Every outside diameter", "boss": "Every boss", "taper": "Every taper", "angled_face": "Every angled face"}
OPS = {">=": "at least", "<=": "at most", "=": "equal to", "between": "between", "is": "is"}
MEASURES = {
    "part": {"length": "Length", "width": "Width", "height": "Height", "thickness": "Thickness", "min_wall": "Thinnest wall", "volume": "Volume (mm³)",
             "mass": "Mass (kg)", "material_group": "Material group", "largest_diameter": "Largest diameter",
             "longest": "Longest side", "middle_size": "Middle side", "shortest": "Shortest side", "area": "Surface area (mm²)", "flat_length": "Flat shape length",
             "flat_width": "Flat shape width", "flat_part": "Flat with one thickness", "odd_edges": "Edges not square to the sheet",
             "second_operations": "Openings needing a second step", "off_axis_features": "Features away from the axis", "closed_cavities": "Closed cavities",
             "unfolds": "Unfolds to one flat piece", "tightest_tolerance": "Tightest tolerance set", "least_draft": "Least draft along the pull (°)", "undercuts": "Faces that stop it leaving a mould", "setups": "Fewest set-ups", "family": "Kind of part"},
    "hole": {"diameter": "Diameter", "depth": "Depth", "edge_distance": "Hole edge to part edge", "edge_to_centre": "Hole centre to part edge",
             "hole_distance": "Edge to next hole", "pitch": "Centre to next hole centre", "bend_distance": "Hole edge to bend",
             "cbore_diameter": "Counterbore diameter", "cbore_depth": "Counterbore depth", "csk_diameter": "Countersink diameter", "csk_angle": "Countersink angle"},
    "slot": {"width": "Width", "length": "Length", "depth": "Depth", "edge_distance": "Slot edge to part edge", "hole_distance": "Edge to next opening", "bend_distance": "Slot edge to bend"},
    "pocket": {"width": "Width", "length": "Length", "depth": "Depth", "corner_radius": "Corner radius", "edge_distance": "Pocket edge to part edge"},
    "cutout": {"width": "Width", "length": "Length", "corner_radius": "Corner radius", "edge_distance": "Edge to part edge", "hole_distance": "Edge to next opening", "bend_distance": "Edge to bend"},
    "corner": {"radius": "Radius", "depth": "Depth"}, "sharp_corner": {"depth": "Depth", "angle": "Angle"},
    "fillet": {"radius": "Radius"}, "round": {"radius": "Radius"},
    "bend": {"radius": "Inside radius", "angle": "Angle", "length": "Length", "flange": "Shorter flange, flat part", "flange_outside": "Shorter flange, to outside of bend"},
    "diameter": {"diameter": "Diameter", "length": "Length"}, "boss": {"diameter": "Diameter", "height": "Height"},
    "taper": {"angle": "Included angle", "length": "Length"}, "angled_face": {"angle": "Angle to the base"},
}


@dataclass
class Rule:
    id: str
    title: str
    scope: str = "part"
    where: str = ""                 # only features for which this is true
    measure: str = ""
    op: str = ">="
    limit: str = ""
    upper: str = ""                 # second limit for "between"
    severity: str = "must"          # or "should"
    source: str = ""
    help: str = ""                  # what to do when it fails
    kind: str = "measure"           # or "confirm": a person signs, geometry cannot show it
    on: bool = True
    origin: str = ""                # "process" for rules that came with a process

    def words(self):
        if self.kind == "confirm":
            return "Signed off by a person"
        m = MEASURES.get(self.scope, {}).get(self.measure, self.measure)
        if c := re.fullmatch(r'count\("(\w+)"\)', self.measure.strip()):
            m = f"Number of: {SCOPES.get(c[1], c[1]).lower().removeprefix('every ')},"
        tail = f"{self.limit} and {self.upper}" if self.op == "between" else self.limit
        return f"{m} {OPS.get(self.op, self.op)} {tail}" + (f", where {self.where}" if self.where else "")


@dataclass
class Item:
    feature: object                 # None for the whole part
    status: str
    measured: object = None
    limit: object = None
    upper: object = None
    margin: float = None            # how far inside (+) or outside (-) the limit
    why: str = ""


@dataclass
class Result:
    rule: Rule
    status: str
    items: list = field(default_factory=list)

    @property
    def worst(self):
        rank = {"FAIL": 0, "ADVICE": 1, "OPEN": 2, "CONFIRMED": 3, "PASS": 4, "NONE": 5}
        return min(self.items, key=lambda i: (rank[i.status], i.margin if i.margin is not None else math.inf), default=None)


def check(project, rule):
    if rule.kind == "confirm":
        c = project.confirmations.get(rule.id)
        if c and c.get("by") and c.get("step") != project.step_print:
            return Result(rule, "OPEN", [Item(None, "OPEN", why=f"{c['by']} signed for an earlier version of the CAD. Sign again for this one.")])
        if c and c.get("by"):
            return Result(rule, "CONFIRMED", [Item(None, "CONFIRMED", why=f"{c['by']}: {c.get('evidence') or 'no evidence noted'}")])
        return Result(rule, "OPEN", [Item(None, "OPEN", why="Geometry cannot show this. Someone has to sign for it.")])
    part = project.part
    broken = "FAIL" if rule.severity == "must" else "ADVICE"
    subjects = [None] if rule.scope == "part" else part.of(rule.scope)
    items = []
    for f in subjects:
        names = project.names(f)
        try:
            if rule.where.strip() and not expr.value(rule.where, names):
                continue
            got = expr.value(rule.measure, names)
            if isinstance(got, float) and math.isinf(got):
                continue                                # no neighbour to measure to
            lim = expr.value(rule.limit, names)
            up = expr.value(rule.upper, names) if rule.op == "between" else None
        except expr.BadExpression as e:
            items.append(Item(f, "OPEN", why=str(e)))
            continue
        except expr.NotMeasured as e:
            s = str(e)
            items.append(Item(f, "OPEN", why=s[0].upper() + s[1:] + "."))
            continue
        if rule.op == "is" or isinstance(got, (str, bool)) or isinstance(lim, str):
            ok = str(got).lower() == str(lim).lower()
            items.append(Item(f, "PASS" if ok else broken, got, lim))
            continue
        tol = expr.SAME * max(1.0, abs(lim))            # rounding in the CAD must not turn "exactly on the limit" into a failure
        if rule.op == ">=":
            margin = got - lim
        elif rule.op == "<=":
            margin = lim - got
        elif rule.op == "=":
            margin, tol = -abs(got - lim), project.exact
        else:
            margin = min(got - lim, up - got)
        margin = 0.0 if abs(margin) <= expr.SAME else margin
        items.append(Item(f, "PASS" if margin >= -tol else broken, got, lim, up, margin))
    got = {i.status for i in items}
    status = next((s for s in ("FAIL", "ADVICE", "OPEN", "PASS") if s in got), "NONE")
    if status == "ADVICE" and "OPEN" in got:
        status = "OPEN"
    return Result(rule, status, items)


def load_set(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    d["rules"] = [Rule(**r) for r in d["rules"]]
    d["path"] = str(path)
    return d


def save_set(path, name, rules, parameters, note=""):
    Path(path).write_text(json.dumps({"name": name, "note": note, "parameters": parameters, "rules": [asdict(r) for r in rules]},
                                     indent=1, ensure_ascii=False), encoding="utf-8")


def library(extra=None):
    """Rule sets that come with the program, then the user's own."""
    folders = [DATA / "rulesets"] + ([Path(extra)] if extra else [])
    return [load_set(p) for f in folders if f.is_dir() for p in sorted(f.glob("*.json"))]
