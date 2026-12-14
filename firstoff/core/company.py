"""A company's own setup: limits, cutters, materials, suppliers, approvers, drawing sheet and questions, in one file that can
be shared. Every saved change gets a new version number, and reports say which version was used."""
import base64
import json
import re
from copy import deepcopy
from datetime import date
from pathlib import Path

from . import processes, rules

FORMAT = 1
ENDING = ".firstoff-setup"
BLANK = dict(format=FORMAT, name="", version=0, saved="", line="", logo="", grade={}, drawing={}, limits={}, tools=[], materials=[], suppliers=[], approvers=[],
             fields=[], rules=[], files={}, naming="{part}_{rev}_{what}", notes=[], needs_approval=False, history=[])
STARTERS = {
    "Laser cutting and bending": dict(grade={"laser": "m", "sheet": "m"}, files={"laser": {"cut_dxf": True, "step": True}, "sheet": {"flat_dxf": True, "step": True}},
                                      notes=["Cut files are at finished size. The workshop allows for its own kerf."]),
    "CNC milling and turning": dict(grade={"milling": "f", "turning": "f"}, files={"milling": {"drawing_dxf": False}},
                                    tools=[dict(d=d, reach=3 * d) for d in (3, 4, 5, 6, 8, 10, 12, 16, 20)], fields=[dict(id="heat", label="Heat treatment", required=False, choices=["None", "Hardened", "Stress relieved"])]),
    "Student team or prototype shop": dict(grade={}, fields=[dict(id="subsystem", label="Subsystem", required=True, ask="Which subsystem is it for?", why="Parts from different subsystems get mixed up in the workshop.", choices=[])], needs_approval=True, approvers=[]),
}


class BadSetup(Exception):
    pass


def new(name="", starter=None):
    c = deepcopy(BLANK)
    c["name"] = name
    for k, v in deepcopy(STARTERS.get(starter, {})).items():
        c[k] = v
    return c


def load(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(d, dict) or d["format"] > FORMAT:
            raise BadSetup(f"{Path(path).name} was made by a newer version of this program.")
    except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise BadSetup(f"{Path(path).name} is not a setup file, or it is damaged.") from None
    out = {**deepcopy(BLANK), **d}
    problems = check(out)
    if problems:
        raise BadSetup(f"{Path(path).name}: {problems[0]}")
    return out


def save(setup, path, who="", what=""):
    """Writes a new version and reads it back."""
    problems = check(setup)
    if problems:
        raise BadSetup(problems[0])
    setup["version"] += 1
    setup["saved"] = date.today().isoformat()
    setup["history"] = (setup["history"] + [dict(version=setup["version"], on=setup["saved"], by=who, what=what)])[-200:]
    path = Path(path)
    near = path.with_name(path.name + ".part")
    near.write_text(json.dumps(setup, indent=1, ensure_ascii=False), encoding="utf-8")
    if json.loads(near.read_text(encoding="utf-8")) != setup:
        raise BadSetup("The setup did not read back the same, so the old one was kept.")
    near.replace(path)
    return setup


def check(setup):
    """What is wrong with it, in words."""
    out, known = [], processes.all()
    for pid, limits in setup["limits"].items():
        if pid not in known:
            out.append(f"There is no process called {pid}.")
            continue
        for k in limits:
            if k not in known[pid].parameters:
                out.append(f"{known[pid].name} has no limit called {k}.")
    for t in setup["tools"]:
        if not (isinstance(t.get("d"), (int, float)) and t["d"] > 0 and isinstance(t.get("reach"), (int, float)) and t["reach"] > 0):
            out.append("Every cutter needs a diameter and a reach in millimetres.")
            break
    for m in setup["materials"]:
        if not m.get("name") or not isinstance(m.get("density"), (int, float)) or m["density"] <= 0:
            out.append(f"Material “{m.get('name') or 'without a name'}” needs a density.")
    ids = [f["id"] for f in setup["fields"]]
    if len(ids) != len(set(ids)) or any(not re.fullmatch(r"[a-z][a-z0-9_]*", i) for i in ids):
        out.append("Two of your own questions have the same name, or a name with odd characters.")
    for s in setup["suppliers"]:
        if not s.get("name") or s.get("process") not in known:
            out.append(f"Supplier “{s.get('name') or 'without a name'}” needs a process.")
    try:
        file_name(setup, "P-1", "A", "drawing", "Bracket")
    except (KeyError, IndexError, ValueError):
        out.append("File names may use {part}, {title}, {rev} and {what}.")
    try:
        [rules.Rule(**r) for r in setup["rules"]]
    except TypeError:
        out.append("One of your own checks is damaged.")
    return out


def file_name(setup, part, rev, what, title=""):
    s = (setup or {}).get("naming") or BLANK["naming"]
    s = s.format(part=part or title, title=title, rev=rev, what=what)
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", s).strip(" .-_") or "part"


def set_logo(setup, path):
    raw = Path(path).read_bytes()
    if len(raw) > 2_000_000:
        raise BadSetup("The logo file is over 2 MB. Use a smaller picture.")
    import io
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception:
        raise BadSetup("That is not a picture this program can read. Use PNG or JPG.") from None
    im.thumbnail((900, 300))
    b = io.BytesIO()
    im.save(b, "PNG")
    setup["logo"] = base64.b64encode(b.getvalue()).decode()


def materials(setup):
    own = (setup or {}).get("materials", [])
    names = {m["name"] for m in own}
    return own + [m for m in processes.materials() if m["name"] not in names]


def apply(setup, project, supplier=None):
    """Put the company's values into a job. What the user typed into this job already is left alone."""
    pid = project.process
    if not pid:
        return
    base = processes.all()[pid]
    old = project.setup or {}
    sup = next((s for s in setup["suppliers"] if s["name"] == supplier), None) if supplier else None
    values = {**setup["limits"].get(pid, {}), **((sup or {}).get("limits", {}))}
    came = f"{setup['name'] or 'Your setup'}, version {setup['version']}"
    before = old.get("values", {})
    for k, p in base.parameters.items():
        mine = project.parameters.setdefault(k, dict(p))
        if str(mine["value"]) not in (str(p["value"]), str(before.get(k, p["value"]))):
            continue                                        # typed by hand for this job
        new_ = values.get(k, p["value"])
        mine["value"] = str(new_)
        mine["source"] = (f"{sup['name']}, in {came}" if sup and k in sup.get("limits", {}) else came) if k in values else p.get("source", "")
    if setup["tools"] and pid in ("milling", "turning"):
        project.tools = [dict(t) for t in setup["tools"]]
    if pid in setup["grade"]:
        project.grade = setup["grade"][pid]
    for k, v in {**setup["files"].get(pid, {}), **((sup or {}).get("files", {}))}.items():
        project.files[k] = v
    project.drawing.update(setup["drawing"])
    have = {r.id for r in project.rules}
    project.rules += [rules.Rule(**{**r, "origin": "company"}) for r in setup["rules"] if r["id"] not in have]
    project.fields = deepcopy(setup["fields"])
    for f in project.fields:
        project.job.setdefault(f["id"], f.get("value", ""))
    project.supplier = supplier or ""
    project.setup = dict(name=setup["name"], version=setup["version"], values=values, notes=list(setup["notes"]), naming=setup["naming"], line=setup["line"], logo=setup["logo"],
                         needs_approval=setup["needs_approval"], approvers=list(setup["approvers"]))
