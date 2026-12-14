"""Manufacturing processes: what each one needs, its limits, and which suits a part."""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .rules import DATA, Rule

FILES = {"cut_dxf": ("Cut file", "DXF"), "flat_dxf": ("Flat shape with bend lines", "DXF"), "step": ("Solid part", "STEP"), "drawing_pdf": ("Drawing", "PDF"),
         "drawing_dxf": ("Drawing in CAD form", "DXF"), "3mf": ("Mesh with units", "3MF"), "stl": ("Mesh", "STL"),
         "inspection_xlsx": ("Inspection sheet", "Excel"), "report_pdf": ("Check report", "PDF"),
         "setup_pdf": ("Set-up sheet", "PDF"), "mould_step": ("Enlarged for shrinkage", "STEP"), "questions_pdf": ("Questions for the designer", "PDF")}


@dataclass(frozen=True)
class Process:
    id: str
    name: str
    blurb: str
    icon: str
    wants: str
    files: list
    parameters: dict
    rules: list
    notes: list
    grade: str
    order: int


@lru_cache
def all():
    out = {}
    for p in sorted((DATA / "processes").glob("*.json")):
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        d["rules"] = [Rule(**r) for r in d["rules"]]
        out[d["id"]] = Process(**d)
    return out


@lru_cache
def materials():
    return json.loads((DATA / "materials.json").read_text(encoding="utf-8"))["materials"]


def suggest(part):
    """[(process, 'suits' | 'possible' | 'no', reason)], best first. Geometry only; price and quantity are the user's call."""
    n = {k: len(part.of(k)) for k in ("pocket", "angled_face", "bend", "corner", "fillet", "round", "slot")}
    second = [f for f in part.of("hole") if not f.info["through"] or f.info["type"] != "plain"]
    out = {}
    if part.prismatic and part.family == "plate":
        out["laser"] = ("suits", f"Flat, one thickness ({part.thickness:g} mm), every edge square")
    elif part.family == "plate":
        more = "some holes need a second step" if not part.odd_edges else "one or more edges are not square and need finishing by hand"
        out["laser"] = ("suits" if not part.odd_edges else "possible", f"Flat, {part.thickness:g} mm thick, but {more}")
    elif part.prismatic:
        out["laser"] = ("possible", f"Square-edged, but {part.thickness:g} mm is thick for its size. Ask about waterjet.")
    else:
        out["laser"] = ("no", "Not a flat part")
    out["sheet"] = ("suits", f"One thickness ({part.thickness:g} mm) with {n['bend']} bend{'s' * (n['bend'] != 1)}") if part.family == "sheet" else ("no", "Corners are perfectly sharp. Add a bend radius in CAD" if part.sharp_sheet else "No rounded bends found")
    out["turning"] = ("suits", "Round about one axis") if part.family == "turned" else ("no", "Not round about one axis")
    if part.family == "machined":
        out["milling"] = ("suits", "Solid shape with " + (", ".join(f"{v} {k.replace('_', ' ')}{'s' * (v != 1)}" for k, v in n.items() if v and k in ("pocket", "slot", "angled_face")) or "flat faces and holes"))
    elif part.family == "sheet":
        out["milling"] = ("no", "Bent sheet would waste almost all of the block")
    else:
        out["milling"] = ("possible", "Can be milled" + (", and these holes need it anyway" if second else ""))
    out["printing"] = ("possible", "Any closed shape can be printed. Check strength yourself.")
    out["moulding"] = ("possible", "For many of the same part, once a mould pays for itself") if part.family == "machined" else ("no", "Other ways are cheaper for this shape")
    out["custom"] = ("possible", "Use the workshop's own limits")
    rank = {"suits": 0, "possible": 1, "no": 2}
    return [(k, *out[k]) for k in sorted(out, key=lambda k: (rank[out[k][0]], k == "custom", all()[k].order))]
