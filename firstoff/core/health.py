"""What happened to a part on its way from CAD, and putting right what can be put right exactly.

Translation between CAD programs loses things: gaps open between faces, round holes turn into freeform patches, a face goes
missing, inches get read as millimetres. Everything here works on a copy. Every change is measured and reported, and a body
that cannot be made sound is refused with the place that is wrong.
"""
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire, BRepBuilderAPI_Sewing, BRepBuilderAPI_Transform
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepLib import BRepLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.Geom import Geom_Circle, Geom_ConicalSurface, Geom_CylindricalSurface, Geom_Line, Geom_Plane, Geom_SphericalSurface
from OCP.GeomLProp import GeomLProp_SLProps
from OCP.ShapeAnalysis import ShapeAnalysis_CanonicalRecognition, ShapeAnalysis_FreeBounds, ShapeAnalysis_ShapeTolerance
from OCP.ShapeFix import ShapeFix_Edge, ShapeFix_Shape, ShapeFix_Solid
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FORWARD, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_VERTEX, TopAbs_WIRE
from OCP.TopExp import TopExp
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax1, gp_Ax2, gp_Ax3, gp_Circ, gp_Cone, gp_Cylinder, gp_Dir, gp_Lin, gp_Pln, gp_Pnt, gp_Sphere, gp_Trsf

from .part import ShapeMap
from .geo import SURFACES, Face, bounds, explore, kernel, inside_out, unit, vec, volume

CLOSE = .01                     # gaps wider than this are not closed by themselves
TRUE = 1e-3                     # a freeform patch this close to a true cylinder is taken to be one


class NotSound(Exception):
    pass


@dataclass
class Finding:
    level: str                  # "ok", "fixed", "ask", "bad"
    text: str
    size: float = None          # how far anything moved, mm
    body: str = ""              # which body, when the file holds several


@dataclass
class Health:
    unit: str = "mm"
    kind: str = "STEP"
    findings: list = field(default_factory=list)

    def add(self, level, text, size=None, body=""):
        self.findings.append(Finding(level, text, size, body))

    def about(self, body):
        """What concerns one body, worst first. The same remark is made once."""
        out = {f.text: f for f in self.findings if f.body in ("", body)}
        return sorted(out.values(), key=lambda f: ("bad", "ask", "fixed", "ok").index(f.level))

    @property
    def moved(self):
        return max((f.size or 0 for f in self.findings), default=0.0)

    @property
    def touched(self):
        return any(f.level == "fixed" for f in self.findings)


# ---------- units ----------
def units_of(path):
    """The length unit written in the file."""
    head = Path(path).read_bytes()
    if Path(path).suffix.lower() in (".igs", ".iges"):
        glob = b"".join(l[:72] for l in head.splitlines()[:400] if l[72:73] == b"G").decode("latin1")
        parts, i, sep = [], 0, ","
        if m := re.match(r"1H(.),", glob):
            sep, i = m[1], 4
        while i < len(glob) and len(parts) < 16:            # Hollerith strings may hold the separator
            m = re.match(r"\s*(\d+)H", glob[i:])
            if m:
                n = i + m.end() + int(m[1])
                parts.append(glob[i + m.end():n])
                i = n + 1
            else:
                n = glob.find(sep, i)
                n = len(glob) if n < 0 else n
                parts.append(glob[i:n].strip())
                i = n + 1
        flag = next((p for p in parts[12:16] if p.isdigit() and 1 <= int(p) <= 11), "2")
        return {"1": "inch", "2": "mm", "4": "foot", "6": "m", "10": "cm"}.get(flag, "mm")
    text = head.decode("latin1")
    if re.search(r"CONVERSION_BASED_UNIT\s*\(\s*'INCH'", text, re.I):
        return "inch"
    m = re.search(r"LENGTH_UNIT\s*\(\s*\).{0,200}?SI_UNIT\s*\(\s*(\$|\.\w+\.)\s*,\s*\.METRE\.", text, re.S) or re.search(r"SI_UNIT\s*\(\s*(\$|\.\w+\.)\s*,\s*\.METRE\.", text)
    return {".MILLI.": "mm", ".CENTI.": "cm", "$": "m", ".MICRO.": "µm"}.get(m[1].upper(), "mm") if m else "mm"


def odd_size(solid):
    """If the part is an unlikely size, the sizes it may have been meant to be: [(factor, why)]."""
    lo, hi = bounds(solid)
    big = float(max(hi - lo))
    if big < 3:
        return [(25.4, "drawn in inches and saved as millimetres"), (1000, "drawn in metres and saved as millimetres"), (10, "drawn in centimetres and saved as millimetres")]
    if big > 4000:
        return [(1 / 25.4, "drawn in millimetres and saved as inches"), (1e-3, "drawn in millimetres and saved as metres")]
    return []


def scaled(solid, factor):
    t = gp_Trsf()
    t.SetScaleFactor(float(factor))
    return TopoDS.Solid(BRepBuilderAPI_Transform(solid, t, True).Shape())


# ---------- closing a skin ----------
def close_up(shape, health):
    """Sound solids from loose faces, closing gaps no wider than CLOSE."""
    faces = list(explore(shape, TopAbs_FACE))
    if not faces:
        raise NotSound("It has no faces in it, only sketches or points. Export the solid part.")
    for tol in (1e-5, 1e-4, 1e-3, CLOSE):
        sew = BRepBuilderAPI_Sewing(tol)
        sew.Add(shape)
        sew.Perform()
        if sew.NbFreeEdges() == 0:
            break
    skin, gap = sew.SewedShape(), widest(sew, tol)
    if sew.NbFreeEdges():
        skin, put_back = cap(skin, tol)
        if put_back:
            health.add("fixed", f"{put_back} flat face{'s were' if put_back > 1 else ' was'} missing and {'have' if put_back > 1 else 'has'} been put back. Check {'them' if put_back > 1 else 'it'} against your CAD.", 0.0)
    out = []
    for s in explore(skin, TopAbs_SHELL):
        solid = ShapeFix_Solid().SolidFromShell(TopoDS.Shell(s))
        if solid.IsNull() or abs(volume(solid)) < 1e-6:
            lo, hi = bounds(s)
            mid = (lo + hi) / 2
            raise NotSound(f"A face near x {mid[0]:.1f}, y {mid[1]:.1f}, z {mid[2]:.1f} does not touch the rest of the part. Nothing wider than {CLOSE:g} mm is closed by guesswork. Put it right in CAD and export again.")
        BRepLib.OrientClosedSolid_s(solid)
        out.append(solid)
    if gap > CLOSE:
        health.add("ask", f"Some edges in the file only meet within {gap:.3f} mm. Nothing smaller than that can be trusted there, so export again with a finer setting if it matters.", gap)
    elif gap > 1e-4:
        health.add("fixed", f"Gaps between faces were closed. The widest was {gap:.4f} mm.", gap)
    return out


def widest(sew, tol):
    """The widest gap that was closed: how far each sewn edge had to reach."""
    t = ShapeAnalysis_ShapeTolerance()
    return float(t.Tolerance(sew.SewedShape(), 1, TopAbs_EDGE)) if tol > 1e-5 else 0.0


def open_loops(shape, tol):
    b = ShapeAnalysis_FreeBounds(shape, tol, False, False)
    return [TopoDS.Wire(w) for c in (b.GetClosedWires(), b.GetOpenWires()) for w in explore(c, TopAbs_WIRE)]


def cap(skin, tol):
    """Put back a missing flat face. Anything else that is missing has no one right answer."""
    made, wrong = [], []
    for w in open_loops(skin, tol):
        f = BRepBuilderAPI_MakeFace(w, True)
        if f.IsDone():
            made.append(f.Face())
        else:
            lo, hi = bounds(w)
            a, b = sorted(hi - lo)[-1:-3:-1]
            mid = (lo + hi) / 2
            wrong.append(f"{a:.1f} × {b:.1f} mm near x {mid[0]:.1f}, y {mid[1]:.1f}, z {mid[2]:.1f}")
    if wrong:
        more = f" and {len(wrong) - 3} more" if len(wrong) > 3 else ""
        raise NotSound(f"The outside skin has {len(wrong)} hole{'s' * (len(wrong) != 1)} in it that cannot be closed safely: {'; '.join(wrong[:3])}{more}. Close {'them' if len(wrong) > 1 else 'it'} in CAD and export again.")
    sew = BRepBuilderAPI_Sewing(max(tol, 1e-3))
    sew.Add(skin)
    for f in made:
        sew.Add(f)
    sew.Perform()
    if sew.NbFreeEdges():
        raise NotSound("The faces do not close up into a solid body. Export it again as a solid, not as surfaces.")
    return sew.SewedShape(), len(made)


# ---------- true shapes ----------
def true_faces(solid):
    """Planes, cylinders, cones, spheres, lines and circles that a translator wrote as freeform patches, made true again.
    Returns (solid, faces changed, furthest any of them was from true), or the same solid if it cannot be proved."""
    if not any(kind_of(f) is None for f in explore(solid, TopAbs_FACE)):
        return solid, 0, 0.0
    for edges_too in (True, False):
        try:
            done = make_true(solid, edges_too)
        except Exception as e:
            if not kernel(e):
                raise
            done = None
        if done:
            return done
    return solid, 0, 0.0


def make_true(solid, edges_too):
    new = TopoDS.Solid(BRepBuilderAPI_Copy(solid).Shape())
    b, fix, far, n = BRep_Builder(), ShapeFix_Edge(), 0.0, 0
    BRepMesh_IncrementalMesh(new, .1, False, .3, True)         # a point on each face is needed to tell its two sides apart
    faces = [TopoDS.Face(f) for f in explore(new, TopAbs_FACE)]
    plan = [(f, *recognise(f)) for f in faces]
    if not any(p[1] for p in plan):
        return None
    area = sum(Face(i, f).area for i, f in enumerate(faces))
    edges = ShapeMap()
    TopExp.MapShapes_s(new, TopAbs_EDGE, edges)
    seams = {(edges.FindIndex(e), i) for i, f in enumerate(faces) for e in explore(f, TopAbs_EDGE) if BRepTools.IsReallyClosed_s(TopoDS.Edge(e), f)}
    if edges_too:
        for i in range(1, edges.Extent() + 1):
            e = TopoDS.Edge(edges.FindKey(i).Oriented(TopAbs_FORWARD))
            if not BRep_Tool.Degenerated_s(e):
                far = max(far, true_edge(b, e))
    for i, (f, surf, gap) in enumerate(plan):
        if surf is None:
            continue
        es = [TopoDS.Edge(e) for e in explore(f, TopAbs_EDGE)]
        for e in es:
            fix.FixRemovePCurve(e, f)
        b.UpdateFace(f, surf, TopLoc_Location(), 1e-7)
        for e in es:
            fix.FixAddPCurve(e, f, (edges.FindIndex(e), i) in seams, 1e-7)
        far, n = max(far, gap), n + 1
    BRepLib.SameParameter_s(new, 1e-6, True)
    BRepTools.Clean_s(new)
    s = ShapeFix_Shape(new)
    s.Perform()
    done = [TopoDS.Solid(x) for x in explore(s.Shape(), TopAbs_SOLID)]
    if len(done) != 1 or not BRepCheck_Analyzer(done[0]).IsValid():
        return None
    if abs(volume(done[0]) - volume(solid)) > area * max(far, 1e-6) + 1e-6 * abs(volume(solid)):
        return None                                         # a face came out on the wrong side: keep what came from CAD
    return done[0], n, far


def kind_of(f):
    return SURFACES.get(BRepAdaptor_Surface(TopoDS.Face(f), False).GetType())


def natural(surf, p):
    """The surface's own normal at the point nearest p."""
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    u, v = GeomAPI_ProjectPointOnSurf(p, surf).LowerDistanceParameters()
    l = GeomLProp_SLProps(surf, u, v, 1, 1e-9)
    return vec(l.Normal()) if l.IsNormalDefined() else None


def recognise(f):
    """(true surface, distance from true) for a freeform face, or (None, 0)."""
    if kind_of(f) is not None:
        return None, 0.0
    r = ShapeAnalysis_CanonicalRecognition(f)
    tries = (("IsPlane", gp_Pln(), Geom_Plane), ("IsCylinder", gp_Cylinder(), Geom_CylindricalSurface), ("IsCone", gp_Cone(), Geom_ConicalSurface), ("IsSphere", gp_Sphere(), Geom_SphericalSurface))
    for how, g, make in tries:
        if getattr(r, how)(TRUE, g):
            gap = max(0.0, r.GetGap())
            old = BRep_Tool.Surface_s(f)
            p = gp_Pnt(*map(float, Face(0, f).spot()))
            a, b = natural(old, p), natural(make(g), p)
            if a is None or b is None:
                return None, 0.0
            if float(a @ b) < 0:
                ax = g.Position()
                ax.YReverse()                               # a left-handed frame turns the surface to face the other way
                g.SetPosition(ax)
            return make(g), gap
        r.ClearStatus()
    return None, 0.0


def true_edge(b, e):
    """Make a freeform edge a true line or circle where it already is one. Returns how far it was from true."""
    a = BRepAdaptor_Curve(e)
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    if a.GetType() in (GeomAbs_Line, GeomAbs_Circle):
        return 0.0
    t0, t1 = a.FirstParameter(), a.LastParameter()
    p, q, m = (vec(a.Value(t)) for t in (t0, t1, (t0 + t1) / 2))
    r, l, c = ShapeAnalysis_CanonicalRecognition(e), gp_Lin(), gp_Circ()
    if r.IsLine(TRUE, l) and np.linalg.norm(q - p) > 1e-7:
        b.UpdateEdge(e, Geom_Line(gp_Pnt(*map(float, p)), gp_Dir(*map(float, unit(q - p)))), TopLoc_Location(), max(1e-7, r.GetGap()))
        b.Range(e, 0.0, float(np.linalg.norm(q - p)))
        return max(0.0, r.GetGap())
    r.ClearStatus()
    if r.IsCircle(TRUE, c):
        o, n = vec(c.Location()), vec(c.Axis().Direction())
        x = unit(p - o - ((p - o) @ n) * n)
        turn = lambda w, n: math.atan2(float((w - o) @ np.cross(n, x)), float((w - o) @ x)) % (2 * math.pi)
        whole = np.linalg.norm(q - p) < 1e-6
        quarter = vec(a.Value(t0 + (t1 - t0) / 4))
        end = 2 * math.pi if whole else turn(q, n)
        if turn(quarter, n) > turn(m, n) if whole else turn(m, n) > end:
            n = -n
            end = 2 * math.pi if whole else turn(q, n)
        b.UpdateEdge(e, Geom_Circle(gp_Ax2(gp_Pnt(*map(float, o)), gp_Dir(*map(float, n)), gp_Dir(*map(float, x))), c.Radius()), TopLoc_Location(), max(1e-7, r.GetGap()))
        b.Range(e, 0.0, float(end))
        return max(0.0, r.GetGap())
    return 0.0


# ---------- the whole visit ----------
def mend(solid, health, name=""):
    """One body from a file: checked, and put right where there is exactly one right answer."""
    if not BRepCheck_Analyzer(solid).IsValid():
        before = volume(solid)
        f = ShapeFix_Shape(solid)
        f.Perform()
        made = [TopoDS.Solid(s) for s in explore(f.Shape(), TopAbs_SOLID)]
        good = len(made) == 1 and BRepCheck_Analyzer(made[0]).IsValid()
        if not good:
            try:
                made = close_up(solid, health)
                good = len(made) == 1 and BRepCheck_Analyzer(made[0]).IsValid()
            except NotSound:
                good = False
        if good and abs(volume(made[0]) - before) <= 1e-4 * abs(before) + 1e-3:
            off = abs(volume(made[0]) - before)
            health.add("fixed", f"The body had faults in its edges and has been mended. The volume changed by {off:.4f} mm³.", 0.0, body=name)
            solid = made[0]
        else:
            health.add("bad", f"The body has faults this program cannot mend safely. Sizes are measured, but repairs are switched off and a workshop's software may reject it. Export it again from CAD.", body=name)
    if inside_out(solid):
        solid = TopoDS.Solid(solid.Reversed())
        health.add("fixed", f"The body was inside out and has been turned the right way.", 0.0, body=name)
    new, n, far = true_faces(solid)
    if n:
        health.add("fixed", f"{n} face{'s' * (n != 1)} came through as freeform patches and {'are' if n != 1 else 'is'} true flat or round again. None was more than {max(far, 1e-6):.6f} mm from true.", far, body=name)
        solid = new
    left = sum(kind_of(f) is None for f in explore(solid, TopAbs_FACE))
    if left:
        health.add("ok", f"{left} face{'s are' if left != 1 else ' is'} freeform. Holes and walls there are measured from a fine mesh.", body=name)
    t = float(ShapeAnalysis_ShapeTolerance().Tolerance(solid, 1, TopAbs_VERTEX))
    if t > CLOSE:
        health.add("ask", f"Some edges only meet within {t:.3f} mm. Nothing smaller than that can be trusted, so export again with a finer setting if it matters.", t, body=name)
    return solid
