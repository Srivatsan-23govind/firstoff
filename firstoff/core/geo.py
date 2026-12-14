"""Small wrappers around OpenCASCADE so the rest of the program reads as geometry."""
import math

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeVertex, BRepBuilderAPI_Transform
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepTools import BRepTools
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.GeomAbs import (GeomAbs_Circle, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane, GeomAbs_Sphere,
                         GeomAbs_Torus)
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax3, gp_Dir, gp_Lin, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec

SURFACES = {GeomAbs_Plane: "plane", GeomAbs_Cylinder: "cylinder", GeomAbs_Cone: "cone",
            GeomAbs_Sphere: "sphere", GeomAbs_Torus: "torus"}
TINY = 1e-6


def kernel(e):
    """Did this error come from the geometry library, and not from a mistake in this program? Its error classes share no parent."""
    return type(e).__module__.startswith("OCP") or isinstance(e, RuntimeError)


def explore(shape, kind):
    e = TopExp_Explorer(shape, kind)
    while e.More():
        yield e.Current()
        e.Next()


def vec(v):
    return np.array((v.X(), v.Y(), v.Z()))


def pnt(a):
    return gp_Pnt(float(a[0]), float(a[1]), float(a[2]))


def unit(a):
    return a / np.linalg.norm(a)


def cross(a, b):
    """Cross product of two single vectors. numpy's own is built for tables and takes thirty times as long."""
    (ax, ay, az), (bx, by, bz) = map(float, a), map(float, b)
    return np.array((ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx))


def parallel(a, b, tol=1e-6):
    (ax, ay, az), (bx, by, bz) = a, b
    x, y, z = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
    return x * x + y * y + z * z < tol * tol


def same_line(p1, d1, p2, d2, tol=1e-4):
    return parallel(d1, d2, 1e-5) and np.linalg.norm(np.cross(p2 - p1, d1)) < tol


def _props(shape, how):
    """Volume or surface properties. On freeform faces the plain sum is off by some parts in ten thousand, so those are
    worked out again until the error is below one part in a hundred million."""
    g = GProp_GProps()
    if any(BRepAdaptor_Surface(TopoDS.Face(f), False).GetType() not in SURFACES for f in explore(shape, TopAbs_FACE)):
        how(shape, g, 1e-8)
    else:
        how(shape, g)
    return g


def volume(shape):
    return _props(shape, BRepGProp.VolumeProperties_s).Mass()


def inside_out(shape):
    """Only the sign of the volume, so the quick sum will do."""
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return g.Mass() < 0


def surface(shape):
    return _props(shape, BRepGProp.SurfaceProperties_s).Mass()


def centroid(shape):
    return vec(_props(shape, BRepGProp.VolumeProperties_s).CentreOfMass())


def area(shape):
    return abs(surface(shape))


def bounds(shape):
    """Exact box of the geometry, ignoring modelling tolerance."""
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    b.SetGap(0.0)
    lo, hi = b.CornerMin(), b.CornerMax()
    return vec(lo), vec(hi)


def same_solid(a, b):
    """Is it the same body in the same place? Mass centre and inertia settle it without trusting a box around curved faces."""
    p, q = (_props(s, BRepGProp.VolumeProperties_s) for s in (a, b))
    turn = lambda g: np.array([[g.MatrixOfInertia().Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
    m, n = turn(p), turn(q)
    return bool(np.allclose(vec(p.CentreOfMass()), vec(q.CentreOfMass()), atol=1e-4, rtol=0) and np.abs(m - n).max() <= 1e-5 * max(np.abs(m).max(), 1e-12))


def checked_box(lo, hi, faces, deflection):
    """The box from the geometry kernel, held against the mesh, whose corners lie on the surfaces. On some curved faces the kernel
    is out by a millimetre. Where the two disagree, distances to planes outside the part decide."""
    lo, hi = np.array(lo, float), np.array(hi, float)
    pts = np.concatenate([t for f in faces if len(t := triangles(f.face))]).reshape(-1, 3)
    a, b, slack = pts.min(0), pts.max(0), 4 * deflection + 1e-4
    for k in range(3):
        if not (-1e-4 <= a[k] - lo[k] <= slack and -1e-4 <= hi[k] - b[k] <= slack):
            lo[k], hi[k], _ = ends_by_planes(faces, k)
    return lo, hi


def extent_by_planes(faces, axis):
    """Size along an axis found a second way. Returns the size and how far off it could be."""
    lo, hi, slack = ends_by_planes(faces, axis)
    return float(hi - lo), slack


def ends_by_planes(faces, axis):
    """Where the part ends along an axis: distance from planes placed outside it to the faces that reach furthest."""
    d = np.eye(3)[axis]
    reach = [(f, t[:, :, axis].min(), t[:, :, axis].max()) for f in faces if len(t := triangles(f.face))]
    lo, hi = min(r[1] for r in reach), max(r[2] for r in reach)
    far, mid = 2 * max(float(np.ptp(np.concatenate([triangles(f.face).reshape(-1, 3) for f in faces]), axis=0).max()), 1.0), reach[0][0].spot()
    out, slack = [], 1e-4
    for s, end in ((-1, lo), (1, hi)):
        near = [f for f, a, b in reach if (a < lo + .1 if s < 0 else b > hi - .1)]
        if any(f.kind == "free" for f in near):
            out.append(end)                     # freeform surface: the fine mesh is the second opinion
            slack = .06
            continue
        at = mid.copy()
        at[axis] = end + s * far
        pl = BRepBuilderAPI_MakeFace(gp_Pln(pnt(at), gp_Dir(*map(float, d))), -far, far, -far, far).Face()
        out.append(end + s * far - s * min(BRepExtrema_DistShapeShape(pl, f.face).Value() for f in near))
    return float(out[0]), float(out[1]), slack


def to_frame(shape, origin, z, x):
    """The same shape expressed in a frame with this origin, z and x direction."""
    t = gp_Trsf()
    t.SetTransformation(gp_Ax3(pnt(origin), gp_Dir(*map(float, z)), gp_Dir(*map(float, x))))
    return BRepBuilderAPI_Transform(shape, t, True).Shape(), t


def distance(a, b):
    """Shortest distance between two shapes, with the two points."""
    d = BRepExtrema_DistShapeShape(a, b)
    if not d.IsDone() or not d.NbSolution():
        return None
    return d.Value(), vec(d.PointOnShape1(1)), vec(d.PointOnShape2(1))


def vertex(p):
    return BRepBuilderAPI_MakeVertex(pnt(p)).Vertex()


class Inside:
    def __init__(self, solid):
        self.c = BRepClass3d_SolidClassifier(solid)

    def __call__(self, p, tol=1e-7):
        self.c.Perform(pnt(p), tol)
        return self.c.State() == TopAbs_IN


class Rays:
    """First thing a straight line meets on its way through the part."""
    def __init__(self, shape):
        self.i = IntCurvesFace_ShapeIntersector()
        self.i.Load(shape, 1e-7)

    def hits(self, p, d, far=1e6):
        self.i.Perform(gp_Lin(pnt(p), gp_Dir(*map(float, d))), 0.0, far)
        return sorted(((self.i.WParameter(k), self.i.Face(k)) for k in range(1, self.i.NbPnt() + 1)), key=lambda x: x[0]) if self.i.IsDone() else []

    def blocked(self, p, d):
        return any(w > 1e-5 for w, _ in self.hits(p, d))


class Edge:
    """One edge: its curve, where it is, and how the two faces meet there."""
    __slots__ = ("edge", "kind", "a", "b", "mid", "length", "faces", "meet", "angle", "c", "axis", "r", "normals", "tangent")

    def __init__(self, edge):
        self.edge = TopoDS.Edge(edge)
        k = BRepAdaptor_Curve(self.edge)
        t = k.GetType()
        self.kind = "line" if t == GeomAbs_Line else "circle" if t == GeomAbs_Circle else "curve"
        p, q = k.FirstParameter(), k.LastParameter()
        self.a, self.b, self.mid = vec(k.Value(p)), vec(k.Value(q)), vec(k.Value((p + q) / 2))
        g = GProp_GProps()
        BRepGProp.LinearProperties_s(self.edge, g)
        self.length = g.Mass()
        self.c = self.axis = self.r = None
        if self.kind == "circle":
            k = k.Circle()
            self.c, self.axis, self.r = vec(k.Location()), vec(k.Axis().Direction()), k.Radius()
        self.faces, self.meet, self.angle, self.normals, self.tangent = [], None, None, [], None


def normal_on_edge(edge, face):
    """Outward normal and travel direction at the middle of an edge, as seen from one of its faces."""
    c2 = BRepAdaptor_Curve2d(edge, face)
    m = (c2.FirstParameter() + c2.LastParameter()) / 2
    uv = c2.Value(m)
    p, n = gp_Pnt(), gp_Vec()
    BRepGProp_Face(face).Normal(uv.X(), uv.Y(), p, n)
    if n.Magnitude() < 1e-12:
        return None, None
    q, t = gp_Pnt(), gp_Vec()
    BRepAdaptor_Curve(edge).D1(m, q, t)
    t = vec(t)
    if edge.Orientation() == TopAbs_REVERSED:
        t = -t
    return unit(vec(n)), unit(t)


class Face:
    __slots__ = ("i", "face", "kind", "area", "n", "p", "d", "r", "r2", "semi", "concave", "sweep", "lo", "hi", "edges", "used", "key")

    def __init__(self, i, face):
        self.i, self.face = i, TopoDS.Face(face)
        s = BRepAdaptor_Surface(self.face)
        self.kind = SURFACES.get(s.GetType(), "free")
        self.area = area(self.face)
        self.n = self.p = self.d = self.r = self.r2 = self.semi = self.concave = None
        self.edges, self.used, self.sweep, self.lo, self.hi, self.key = [], None, None, None, None, None
        u0, u1, v0, v1 = BRepTools.UVBounds_s(self.face)
        q, n = gp_Pnt(), gp_Vec()
        BRepGProp_Face(self.face).Normal((u0 + u1) / 2, (v0 + v1) / 2, q, n)
        q, n = vec(q), vec(n)
        n = unit(n) if np.linalg.norm(n) > 1e-12 else n
        if self.kind == "plane":
            self.n, self.p = n, vec(s.Plane().Location())
            return
        if self.kind == "free":
            return
        g = {"cylinder": s.Cylinder, "cone": s.Cone, "sphere": s.Sphere, "torus": s.Torus}[self.kind]()
        self.p = vec(g.Location())
        self.sweep = u1 - u0
        if self.kind == "sphere":
            self.r, self.d = g.Radius(), vec(g.Position().Direction())
            self.concave = float(np.dot(n, q - self.p)) < 0
            return
        self.d = vec(g.Axis().Direction())
        foot = self.p + np.dot(q - self.p, self.d) * self.d
        if self.kind == "torus":
            self.r, self.r2 = g.MinorRadius(), g.MajorRadius()
            ring = self.p + unit(q - foot) * self.r2 if np.linalg.norm(q - foot) > 1e-9 else self.p
            self.concave = float(np.dot(n, q - ring)) < 0
            return
        if self.kind == "cylinder":
            self.r = g.Radius()
        else:
            self.semi = abs(g.SemiAngle())
        self.concave = float(np.dot(n, q - foot)) < 0

    def snap(self, q, n):
        """The point on the true surface nearest a mesh point, and the true outward direction there."""
        if self.kind == "plane":
            return q, self.n
        if self.kind == "cylinder":
            axis = self.p + np.dot(q - self.p, self.d) * self.d
            r = unit(q - axis)
            return axis + self.r * r, -r if self.concave else r
        if self.kind == "sphere":
            r = unit(q - self.p)
            return self.p + self.r * r, -r if self.concave else r
        return q, n

    def normal_at(self, q):
        """Outward direction of the face at a point on it."""
        if self.kind in ("plane", "cylinder", "sphere"):
            return self.snap(q, None)[1]
        k = GeomAPI_ProjectPointOnSurf(pnt(q), BRep_Tool.Surface_s(self.face))
        if not k.NbPoints():
            return None
        p, n = gp_Pnt(), gp_Vec()
        BRepGProp_Face(self.face).Normal(*k.LowerDistanceParameters(), p, n)
        return unit(vec(n)) if n.Magnitude() > 1e-12 else None

    def spot(self):
        """A point that is certainly on the face."""
        return triangles(self.face)[0].mean(axis=0)


def triangles(face):
    """The face's mesh as an (n, 3, 3) array, outward-facing."""
    loc = TopLoc_Location()
    t = BRep_Tool.Triangulation_s(face, loc)
    if t is None:
        return np.zeros((0, 3, 3))
    tr = loc.Transformation()
    pts = np.array([vec(t.Node(k).Transformed(tr)) for k in range(1, t.NbNodes() + 1)])
    idx = np.array([t.Triangle(k).Get() for k in range(1, t.NbTriangles() + 1)]) - 1
    if face.Orientation() == TopAbs_REVERSED:
        idx = idx[:, ::-1]
    return pts[idx]


def edge_points(edge, n=24):
    k = BRepAdaptor_Curve(TopoDS.Edge(edge))
    a, b = k.FirstParameter(), k.LastParameter()
    n = 1 if k.GetType() == GeomAbs_Line else n
    return np.array([vec(k.Value(a + (b - a) * i / n)) for i in range(n + 1)])


def circle_fit(points, axis):
    """Best-fit radius of points around an axis direction. Uses only points, not the surface's own radius."""
    z = unit(np.asarray(axis, float))
    x = unit(np.cross(z, (1, 0, 0) if abs(z[0]) < .9 else (0, 1, 0)))
    y = np.cross(z, x)
    q = np.column_stack((points @ x, points @ y))
    m = q.mean(axis=0)
    q = q - m
    s = np.linalg.lstsq(np.column_stack((2 * q, np.ones(len(q)))), (q ** 2).sum(axis=1), rcond=None)[0]
    return math.sqrt(s[2] + s[0] ** 2 + s[1] ** 2)


def off_axis_distance(a, b):
    """Between two features: centre line to centre line if they are parallel, otherwise point to point."""
    p, q, d, e = (np.array(v) for v in (a.at, b.at, a.axis, b.axis))
    w = q - p
    return float(np.linalg.norm(w - np.dot(w, d) * d if parallel(d, e, 1e-5) else w))
