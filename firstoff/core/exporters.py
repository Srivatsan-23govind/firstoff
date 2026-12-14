"""Writes the files a workshop needs, then reads every one back from disk and compares it with the CAD.

A file that does not match is reported, never passed over. Sign-off rules:
    the part complies                      -> a release
    it does not, or is not fully checked   -> a draft, marked as one on every page and in the file names
    someone takes responsibility by name   -> a release under concession, with the name and reason printed
"""
import hashlib
import math
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

import ezdxf
import numpy as np
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL
from OCP.TopoDS import TopoDS

from . import ask, drawing, inspection, pdfread, report, setupsheet, sheet, step_io
from .dims import number
from .drawing import file_name, safe_name
from .geo import bounds, distance, explore, same_solid, surface, triangles, vertex, volume
from .processes import FILES
from .profile import CannotCut, cut_profile

NEEDS_PART = "Choose a part first."


@dataclass
class Made:
    kind: str
    path: str = ""
    checks: list = field(default_factory=list)      # (what was compared, came out right?)
    sha256: str = ""
    problem: str = ""                               # why it could not be made

    @property
    def name(self):
        return FILES[self.kind][0]

    @property
    def ok(self):
        return not self.problem and all(good for _, good in self.checks)


@dataclass
class Release:
    folder: str
    state: str                                      # release, draft or concession
    files: list
    when: str

    @property
    def ok(self):
        return all(f.ok for f in self.files)


# ---------- outlines ----------
def outline_dxf(loops, path, bends=()):
    """Closed outlines on layer CUT, bend lines on layer BEND, nothing else. Full size, millimetres."""
    doc = ezdxf.new("R2000", setup=False)
    doc.header["$INSUNITS"], doc.header["$MEASUREMENT"], doc.header["$LUNITS"] = 4, 1, 2
    doc.layers.add("CUT", color=7)
    m = doc.modelspace()
    for loop in loops:
        if loop[0].kind == "circle":
            m.add_circle(loop[0].c, loop[0].r, {"layer": "CUT"})
            continue
        pts = []
        for s in loop:
            if s.kind == "poly":
                pts += [(*p, 0.0) for p in s.pts[:-1]]
            else:
                pts.append((*s.pts[0], math.tan(math.radians(s.sweep()) / 4) * (1 if s.ccw else -1) if s.kind == "arc" else 0.0))
        m.add_lwpolyline(pts, format="xyb", close=True, dxfattribs={"layer": "CUT"})
    if bends:
        doc.linetypes.add("BENDLINE", [6.0, 4.0, -2.0])
        doc.layers.add("BEND", color=5, linetype="BENDLINE")
        for b in bends:
            m.add_line(b["a"], b["b"], {"layer": "BEND"})
    doc.header["$EXTMIN"], doc.header["$EXTMAX"] = (0, 0, 0), (*np.max([p for l in loops for s in l for p in s.sample()], axis=0), 0)
    doc.saveas(path)


def read_outline(path):
    """What another program will find in the file: areas, sizes, circles and bend lines, worked out from the file alone."""
    doc = ezdxf.readfile(path)
    shapes, circles, bends, other = [], [], [], []
    for e in doc.modelspace():
        kind, layer = e.dxftype(), e.dxf.layer
        if kind == "CIRCLE" and layer == "CUT":
            c, r = e.dxf.center, e.dxf.radius
            circles.append((c.x, c.y, r))
            shapes.append((math.pi * r * r, [(c.x + r * math.cos(t), c.y + r * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 361)]))
        elif kind == "LWPOLYLINE" and layer == "CUT" and e.closed:
            v = list(e.get_points("xyb"))
            area, pts = 0.0, []
            for (x0, y0, b), (x1, y1, _) in zip(v, v[1:] + v[:1]):
                area += (x0 * y1 - x1 * y0) / 2
                pts.append((x0, y0))
                if b:                               # an arc: add the piece between it and its chord
                    s, ch = 4 * math.atan(b), math.hypot(x1 - x0, y1 - y0)
                    r = ch / 2 / math.sin(abs(s) / 2)
                    area += math.copysign(r * r * (abs(s) - math.sin(abs(s))) / 2, b)
                    mx, my, h = (x0 + x1) / 2, (y0 + y1) / 2, r * math.cos(abs(s) / 2)
                    nx, ny = -(y1 - y0) / ch, (x1 - x0) / ch
                    cx, cy = mx + nx * h * np.sign(b), my + ny * h * np.sign(b)
                    a0 = math.atan2(y0 - cy, x0 - cx)
                    pts += [(cx + r * math.cos(a0 + s * k / 48), cy + r * math.sin(a0 + s * k / 48)) for k in range(1, 48)]
            shapes.append((abs(area), pts))
        elif kind == "LINE" and layer == "BEND":
            bends.append((tuple(e.dxf.start)[:2], tuple(e.dxf.end)[:2]))
        else:
            other.append(f"{kind} on {layer}")
    shapes.sort(key=lambda s: -s[0])
    return dict(shapes=shapes, circles=circles, bends=bends, other=other, units=doc.header.get("$INSUNITS"), errors=len(doc.audit().errors),
                area=shapes[0][0] - sum(s[0] for s in shapes[1:]) if shapes else 0.0)


def outline_checks(path, loops, area, length, width, others=()):
    from shapely.geometry import Polygon
    got = read_outline(path)
    pts = np.array([p for _, q in got["shapes"] for p in q])
    size = np.ptp(pts, axis=0)
    rings = [Polygon(q) for _, q in got["shapes"]]
    apart = all(r.is_valid for r in rings) and all(rings[0].buffer(1e-3).contains(r) for r in rings[1:]) and not any(
        a.intersects(b) for i, a in enumerate(rings[1:]) for b in rings[i + 2:])
    out = [("Opens cleanly, units are millimetres", not got["errors"] and got["units"] == 4),
           ("Nothing in the file but closed outlines" + (" and bend lines" if others else ""), not got["other"]),
           (f"{len(loops)} outline{'s' * (len(loops) != 1)}, none crossing or doubled", len(got["shapes"]) == len(loops) and apart),
           (f"Size {number(length)} × {number(width)} mm", abs(size[0] - length) < 2e-3 and abs(size[1] - width) < 2e-3),
           (f"Area {number(area, 2)} mm²", abs(got["area"] - area) < 2e-5 * area + .01)]
    if others:
        out.append((f"{len(others)} bend line{'s' * (len(others) != 1)}", len(got["bends"]) == len(others)))
    return out, got


def on_the_part(part, got, most=160):
    """Largest distance between the outline in the file and the surface of the CAD part, at the best of five depths."""
    shell = next(explore(part.solid, TopAbs_SHELL))
    pts = [p for _, q in got["shapes"] for p in q[::max(1, sum(len(q) for _, q in got["shapes"]) // most)]]
    worst = 0.0
    levels = [part.hi[2], part.lo[2], *(part.lo[2] + part.height * t for t in (.5, .25, .75))]
    for x, y in pts:
        best = math.inf
        for z in levels:
            best = min(best, distance(vertex((x, y, z)), shell)[0])
            if best < 1e-3:
                break
        worst = max(worst, best)
    return worst


def make_cut(project, path):
    p = project.part
    c = cut_profile(p, project.threads)
    outline_dxf(c.loops, path)
    checks, got = outline_checks(path, c.loops, c.area, c.length, c.width)
    off = on_the_part(p, got)
    checks.append((f"Every line lies on the CAD part (furthest {off:.4f} mm)", off < .01))
    if c.square and not c.second:
        v = p.volume / p.thickness
        checks.append(("Area times thickness equals the CAD volume", abs(got["area"] - v) < 2e-5 * v + .01))
    holes = [f for f in p.of("hole") if f.info["through"]]
    found = [any(math.dist(f.at[:2], q[:2]) < 1e-3 and abs(2 * q[2] - f.v["diameter"]) < 1e-3 for q in got["circles"]) for f in holes]
    if holes:
        checks.append((f"{len(holes)} through hole{'s' * (len(holes) != 1)}, right place and diameter", all(found)))
    return checks


def make_flat(project, path):
    f = project.flat()
    if f is None:
        raise CannotCut(project.flat_problem() or "This part has no bends, so there is no flat shape to work out.")
    outline_dxf(f.loops, path, f.bends)
    checks, got = outline_checks(path, f.loops, f.area, f.length, f.width, f.bends)
    holes = [(q, project.part.feature(i)) for i, q in f.places.items() if project.part.feature(i).kind == "hole"]
    if holes:
        checks.append((f"{len(holes)} hole{'s' * (len(holes) != 1)}, right place and diameter",
                       all(any(math.dist(q[:2], c[:2]) < 1e-3 and abs(2 * c[2] - h.v["diameter"]) < 1e-3 for c in got["circles"]) for q, h in holes)))
    # flat material can only differ from the formed part by the bends: each is an arc at the K line
    t = project.part.thickness
    want = project.part.volume
    for b in project.part.of("bend"):
        r, a = b.v["radius"], math.radians(b.v["angle"])
        want += a * b.v["length"] * ((r + f.k * t) * t - ((r + t) ** 2 - r ** 2) / 2)
    if f.second:                                            # trimming, countersinking or drilling is still to come off
        slack = f.extra * t * (f.length + f.width) * 2 + sum(volume_left(project.part, q) for q in project.part.features)
        checks.append(("The blank covers both faces of the sheet, with nothing missing", -2e-3 * want < got["area"] * t - want <= slack + 2e-3 * want))
    else:
        checks.append(("Flat material adds up to the CAD volume, allowing for the bends", abs(got["area"] * t - want) < 2e-3 * want))
    return checks


def volume_left(part, f):
    """Most material a later operation on this feature could still remove."""
    d = max(f.v.get("cbore_diameter", 0), f.v.get("csk_diameter", 0), 0 if f.info.get("through", True) else f.v.get("diameter", 0))
    if f.kind == "pocket" or f.kind == "slot" and not f.info["through"]:
        return f.v["length"] * f.v["width"] * part.thickness
    return math.pi * d * d / 4 * part.thickness if f.kind == "hole" else 0.0


# ---------- solids and meshes ----------
def make_step(project, path):
    src = project.part.given
    step_io.save(src, path, project.job["title"])
    back = step_io.read_back(path)
    one = len(back) == 1
    checks = [("One solid body", one)]
    if one:
        b = back[0]
        faces = lambda s: sum(1 for _ in explore(s, TopAbs_FACE))
        checks += [("Volume and surface area match the CAD", abs(volume(b) - volume(src)) < 1e-6 * volume(src) and abs(surface(b) - surface(src)) < 1e-6 * surface(src)),
                   ("Size and position match the CAD", same_solid(b, src)),
                   (f"All {faces(src)} faces are there", faces(b) == faces(src))]
    return checks


def make_mould(project, path):
    """The part made larger so that it comes out right after shrinking."""
    from .distort import tool_size
    s = project.parameter("shrinkage")[0] if "shrinkage" in project.parameters else (project.material or {}).get("shrinkage")
    if not s:
        raise ValueError("The shrinkage of the material is not typed in yet. Ask the foundry or the moulder.")
    part, k = project.part, 1 / (1 - float(s) / 100)
    step_io.save(tool_size(part.original, float(s)), path, f"{project.job['title']} enlarged for {number(s)}% shrinkage")
    back = step_io.read_back(path)
    size = lambda q: bounds(q)[1] - bounds(q)[0]
    return [(f"Every size is {number(k, 5)} times the part, for {number(s)}% shrinkage", len(back) == 1 and (np.allclose(size(back[0]), size(part.original) * k, rtol=1e-6) or same_solid(back[0], tool_size(part.original, float(s))))),
            ("The volume agrees", len(back) == 1 and abs(volume(back[0]) / (part.volume * k ** 3) - 1) < 1e-6)]


def mesh(part, tolerance=.02):
    """Triangles of the whole part, standing on its largest flat face, corner at zero. (points, faces)"""
    s = BRepBuilderAPI_Copy(part.solid).Shape()
    BRepTools.Clean_s(s)
    BRepMesh_IncrementalMesh(s, tolerance, False, .1, True)
    t = np.concatenate([triangles(TopoDS.Face(f)) for f in explore(s, TopAbs_FACE)])
    t = t - t.reshape(-1, 3).min(axis=0)
    _, first, index = np.unique(np.round(t.reshape(-1, 3) / 1e-5).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    tri = index.reshape(-1, 3)
    tri = tri[(tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 2] != tri[:, 0])]
    return t.reshape(-1, 3)[first], tri


def mesh_checks(pts, tri, part, tolerance):
    v = np.asarray(pts, float)[tri]
    vol = float(np.einsum("ij,ij->i", v[:, 0], np.cross(v[:, 1], v[:, 2])).sum() / 6)
    e = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    way = {}
    for a, b in e.tolist():
        way[a, b] = way.get((a, b), 0) + 1
    closed = all(n == 1 and way.get((b, a)) == 1 for (a, b), n in way.items())
    size = np.ptp(np.asarray(pts, float), axis=0)
    slack = part.area * tolerance + 1e-6 * part.volume
    return [(f"{len(tri):,} triangles with no gaps, all facing out", closed and vol > 0),
            (f"Volume within {100 * abs(vol - part.volume) / part.volume:.3f}% of the CAD", abs(vol - part.volume) <= slack),
            (f"Size {' × '.join(number(s, 2) for s in size)} mm", np.allclose(size, (part.length, part.width, part.height), atol=2 * tolerance + 1e-3))]


def fineness(project):
    v, _ = project.parameter("mesh_error") if "mesh_error" in project.parameters else (None, None)
    return float(v) if isinstance(v, (int, float)) and .001 <= v <= 1 else .02


CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


def make_3mf(project, path):
    tol = fineness(project)
    pts, tri = mesh(project.part, tol)
    body = "".join(f'<vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}"/>' for x, y, z in pts)
    faces = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tri)
    title = project.job["title"].replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    model = (f'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en" xmlns="{CORE}"><metadata name="Title">{title}</metadata>'
             f'<resources><object id="1" type="model"><mesh><vertices>{body}</vertices><triangles>{faces}</triangles></mesh></object></resources>'
             f'<build><item objectid="1"/></build></model>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", model)
    with zipfile.ZipFile(path) as z:
        root = ElementTree.fromstring(z.read("3D/3dmodel.model"))
    ns = {"m": CORE}
    got = np.array([[float(v.get(k)) for k in "xyz"] for v in root.iterfind(".//m:vertex", ns)])
    idx = np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")] for t in root.iterfind(".//m:triangle", ns)])
    return [("Units are millimetres", root.get("unit") == "millimeter"), *mesh_checks(got, idx, project.part, tol)]


def make_stl(project, path):
    tol = fineness(project)
    pts, tri = mesh(project.part, tol)
    v = pts[tri].astype("<f4")
    n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    rec = np.zeros(len(tri), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, v
    Path(path).write_bytes(b"Units: millimetres".ljust(80) + np.uint32(len(tri)).tobytes() + rec.tobytes())
    raw = Path(path).read_bytes()
    count = int(np.frombuffer(raw[80:84], "<u4")[0])
    back = np.frombuffer(raw[84:], rec.dtype, count)["v"].reshape(-1, 3)
    p, idx = np.unique(back, axis=0, return_inverse=True)
    return [("File length matches its triangle count", len(raw) == 84 + 50 * count), *mesh_checks(p, idx.reshape(-1, 3), project.part, tol)]


# ---------- drawings ----------
def make_pdf(project, path, dwg):
    j = project.job
    sheet.to_pdf(dwg.sheets, path, " ".join(x for x in (j["part_no"], j["title"], "rev " + j["revision"]) if x), j["drawn_by"])
    missing = [c.label for c in project.characteristics() if c.key not in dwg.drawn]
    back = pdfread.read(path)
    flat = pdfread.flat
    right = len(back) == len(dwg.sheets)
    sizes = all(abs(p.w - s.w) < .1 and abs(p.h - s.h) < .1 for p, s in zip(back, dwg.sheets))
    lost = [i.text for s, p in zip(dwg.sheets, back) for i in s.items if i.kind == "text" and flat(i.text) not in flat(p.text)]
    fonts = all(p.embedded for p in back)
    return [(f"{len(dwg.sheets)} page{'s' * (len(dwg.sheets) != 1)} at true paper size, {dwg.paper}", right and sizes),
            ("Every size of every recognised feature is on it" if not missing else f"Missing: {', '.join(missing[:4])}", not missing),
            ("Every word and number can be read back", not lost),
            ("No text overlaps", not any(sheet.collisions(s) for s in dwg.sheets)),
            ("Fonts are inside the file", fonts)]


def make_drawing_dxf(project, path, dwg):
    sheet.to_dxf(dwg.sheets, path)
    doc = ezdxf.readfile(path)
    texts = sum(1 for _ in doc.modelspace().query("TEXT"))
    want = sum(1 for s in dwg.sheets for i in s.items if i.kind == "text" and i.text.strip())
    return [("Opens cleanly, units are millimetres", not doc.audit().errors and doc.header.get("$INSUNITS") == 4), (f"All {want} texts are there", texts == want)]


# ---------- the whole set ----------
def state_of(evaluation, concession=None, draft=False):
    if draft:
        return "draft"
    if evaluation.verdict == "COMPLIES":
        return "release"
    return "concession" if concession and concession.get("by", "").strip() and concession.get("reason", "").strip() else "draft"


def stamp(state, evaluation, concession=None):
    if state == "draft":
        return f"Draft, not released for manufacture. Checks: {evaluation.verdict.lower()}."
    if state == "concession":
        return f"Released under concession by {concession['by'].strip()}: {concession['reason'].strip()}"
    return ""


def release(project, folder, kinds=None, concession=None, progress=None, draft=False):
    """Write the chosen files into a new folder inside folder. Returns a Release. draft marks them as drafts even when every check passed."""
    if project.part is None:
        raise ValueError(NEEDS_PART)
    kinds = kinds if kinds is not None else [k for k in FILES if project.files.get(k)]
    say = progress or (lambda text, share: None)
    ev = project.evaluate()
    state = state_of(ev, concession, draft)
    when = datetime.now()
    base = Path(folder) / (safe_name(project) + ("_DRAFT" if state == "draft" else ""))
    out, n = base, 2
    while out.exists() and (state != "draft" or not out.is_dir()):      # an earlier release is never overwritten
        out, n = base.with_name(f"{base.name}_{n}"), n + 1
    out.mkdir(parents=True, exist_ok=True)
    mark = stamp(state, ev, concession)
    prefix = "DRAFT_" if state == "draft" else ""
    dwg = drawing.build(project, mark, prefix) if {"drawing_pdf", "drawing_dxf"} & set(kinds) else None
    work = {"cut_dxf": make_cut, "flat_dxf": make_flat, "step": make_step, "3mf": make_3mf, "stl": make_stl, "inspection_xlsx": inspection.make, "setup_pdf": setupsheet.make, "questions_pdf": ask.make, "mould_step": make_mould,
            "drawing_pdf": lambda p, f: make_pdf(p, f, dwg), "drawing_dxf": lambda p, f: make_drawing_dxf(p, f, dwg)}
    files = []
    for i, k in enumerate(k for k in FILES if k in kinds and k != "report_pdf"):
        say(f"Writing the {FILES[k][0].lower()}", i / len(kinds))
        name = file_name(project, k)
        path = out / (prefix + name)
        made = Made(k, str(path))
        try:
            made.checks = work[k](project, path)
            made.sha256 = step_io.fingerprint(path)
        except Exception as e:                              # one file that fails must not take the others with it, and is never passed over
            path.unlink(missing_ok=True)
            made.path, made.problem = "", str(e) or type(e).__name__
        files.append(made)
    rel = Release(str(out), state, files, when.strftime("%d %b %Y, %H:%M"))
    if "report_pdf" in kinds:
        say("Writing the check report", (len(kinds) - 1) / len(kinds))
        path = out / (prefix + file_name(project, "report_pdf"))
        made = Made("report_pdf", str(path))
        made.checks = report.make(project, path, ev, rel, mark)
        made.sha256 = step_io.fingerprint(path)
        files.append(made)
    lines = [f"{project.job['title']}, revision {project.job['revision'] or 'not set'}", f"{'Draft' if state == 'draft' else 'Released'} {rel.when}. {mark}".strip(),
             f"CAD file {Path(project.step).name if project.step else project.part.name}, SHA-256 {project.step_print or 'not from a file'}", "",
             "Each file's SHA-256 fingerprint. If even one character of a file changes, its fingerprint no longer matches.", ""]
    lines += [f"{listed(f)}  {Path(f.path).name}" for f in files if f.path]
    lines += [f"Not made: {f.name}. {f.problem}" for f in files if f.problem]
    (out / "Files.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    say("Done", 1.0)
    return rel


def listed(f):
    """Fingerprint read from disk once more, so the list describes the files that are really there."""
    now = hashlib.sha256(Path(f.path).read_bytes()).hexdigest()
    if now != f.sha256:
        raise OSError(f"{Path(f.path).name} changed while it was being written.")
    return now

