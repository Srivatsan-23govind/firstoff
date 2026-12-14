"""Test parts built from scratch, with dimensions chosen by hand."""
import math

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec


def solid(shape):
    u = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
    u.Build()
    e = TopExp_Explorer(u.Shape(), TopAbs_SOLID)
    return TopoDS.Solid(e.Current())


def box(x, y, z, at=(0, 0, 0)):
    return BRepPrimAPI_MakeBox(gp_Pnt(*map(float, at)), float(x), float(y), float(z)).Shape()


def cyl(r, h, at=(0, 0, 0), d=(0, 0, 1)):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*map(float, at)), gp_Dir(*map(float, d))), float(r), float(h)).Shape()


def cone(r1, r2, h, at=(0, 0, 0), d=(0, 0, 1)):
    return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(*map(float, at)), gp_Dir(*map(float, d))), float(r1), float(r2), float(h)).Shape()


cut = lambda a, *b: __import__("functools").reduce(lambda s, t: BRepAlgoAPI_Cut(s, t).Shape(), b, a)
fuse = lambda a, *b: __import__("functools").reduce(lambda s, t: BRepAlgoAPI_Fuse(s, t).Shape(), b, a)


def prism(pts, h, d=(0, 0, 1)):
    p = BRepBuilderAPI_MakePolygon()
    for q in pts:
        p.Add(gp_Pnt(*map(float, q)))
    p.Close()
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(p.Wire()).Face(), gp_Vec(*[h * c for c in d])).Shape()


def tilt(shape):
    """An awkward placement, so nothing can rely on world axes."""
    a, b = gp_Trsf(), gp_Trsf()
    a.SetRotation(gp_Ax1(gp_Pnt(3, 7, 1), gp_Dir(.3, .5, .8)), 1.1)
    b.SetTranslation(gp_Vec(500, -900, 33))
    return BRepBuilderAPI_Transform(shape, b.Multiplied(a), True).Shape()


def move(shape, x, y, z):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(x, y, z))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def plate():
    """100 x 60 x 6 with four 8 mm holes, 15 mm in from each side."""
    return solid(cut(box(100, 60, 6), *[cyl(4, 20, (x, y, -5)) for x in (15, 85) for y in (15, 45)]))


def block():
    """80 x 50 x 30 block: counterbored through hole, countersunk through hole, blind drilled hole,
    and a 30 x 20 x 12 pocket with 4 mm corner radii."""
    s = box(80, 50, 30)
    s = cut(s, cyl(4.5, 40, (15, 12, -5)), cyl(7.5, 10, (15, 12, 21)))                  # D9 thru, D15 x 9 deep
    s = cut(s, cyl(2.75, 40, (15, 38, -5)), cone(2.75, 8.75, 6, (15, 38, 25)))          # D5.5 thru, 90 deg csk
    s = cut(s, cyl(3, 20, (65, 42, 14)), cone(0, 3, 3 / math.tan(math.radians(59)), (65, 42, 14 - 3 / math.tan(math.radians(59)))))
    p = box(30, 20, 20, (30, 10, 18))
    f = BRepFilletAPI_MakeFillet(p)
    e = TopExp_Explorer(p, TopAbs_EDGE)
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    seen = []
    while e.More():
        c = BRepAdaptor_Curve(TopoDS.Edge(e.Current()))
        a, b = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
        if abs(a.X() - b.X()) < 1e-6 and abs(a.Y() - b.Y()) < 1e-6 and (round(a.X()), round(a.Y())) not in seen:
            seen.append((round(a.X()), round(a.Y())))
            f.Add(4.0, TopoDS.Edge(e.Current()))
        e.Next()
    return solid(cut(s, f.Shape()))


def angle_bracket(t=2.0, ri=3.0, a=40.0, b=30.0, w=50.0, hole=True):
    """One 90 degree bend. Outside leg lengths a and b, width w."""
    ro = ri + t
    outer = fuse(box(a - ro, w, t, (ro, 0, 0)), box(t, w, b - ro, (0, 0, ro)))
    ring = cut(cyl(ro, w, (ro, 0, ro), (0, 1, 0)), cyl(ri, w + 2, (ro, -1, ro), (0, 1, 0)))
    s = fuse(outer, BRepAlgoAPI_Common(ring, box(ro, w, ro)).Shape())
    if hole:
        s = cut(s, cyl(2.5, 20, (25, 25, -5)))
    return solid(s)


def shaft():
    """D30 x 20, then D20 x 50, with a 10 mm bore right through."""
    return solid(cut(fuse(cyl(15, 20), cyl(10, 50, (0, 0, 20))), cyl(5, 90, (0, 0, -5))))


def slotted():
    """60 x 40 x 5 plate with one 8 x 24 slot right through."""
    return solid(cut(box(60, 40, 5), fuse(box(16, 8, 9, (22, 16, -2)), cyl(4, 9, (22, 20, -2)), cyl(4, 9, (38, 20, -2)))))


def square_window():
    """60 x 40 x 20 block with a sharp-cornered 20 x 10 window right through."""
    return solid(cut(box(60, 40, 20), box(20, 10, 30, (20, 15, -5))))


def l_step():
    """Block with one step: all inside edges can be milled."""
    return solid(cut(box(60, 40, 20), box(30, 50, 10, (30, -5, 10))))


def thin_wall():
    """50 x 50 x 20 box hollowed from the top, leaving a 1.2 mm wall on one side and 4 mm elsewhere."""
    return solid(cut(box(50, 50, 20), box(44.8, 42, 20, (1.2, 4, 4))))


def upright_plate():
    """80 x 6 x 40 plate standing on its long edge: the thickness is along y."""
    return solid(cut(box(80, 6, 40), cyl(5, 20, (20, -5, 20), (0, 1, 0))))


def tube(L=300, ro=12.7, ri=10.7):
    return solid(cut(cyl(ro, L), cyl(ri, L + 2, (0, 0, -1))))


def coped_tab():
    """60 x 40 x 6 tab whose far end is cut to sit on a 25.4 mm tube lying across the sheet, so that edge is not square."""
    return solid(cut(box(60, 40, 6), cyl(5, 20, (15, 20, -5)), cyl(12.7, 60, (70, -10, 3), (0, 1, 0))))


def thick_sleeve():
    return solid(cut(cyl(20, 40), cyl(15, 50, (0, 0, -5))))


def washer():
    return solid(cut(cyl(20, 3), cyl(8, 9, (0, 0, -3))))


def eccentric():
    """D40 bar, 10 mm long, with a D20 hole 6 mm off centre. Thinnest wall 20 - 10 - 6 = 4."""
    return solid(cut(cyl(20, 60), cyl(10, 80, (6, 0, -5))))


def channel(t=2.0, ri=3.0, base=60.0, up=25.0, w=40.0):
    """U channel: two 90 degree bends, outside sizes."""
    ro = ri + t
    half = angle_bracket(t, ri, base / 2, up, w, False)
    from OCP.gp import gp_Ax2 as A2
    m = gp_Trsf()
    m.SetMirror(A2(gp_Pnt(base / 2, 0, 0), gp_Dir(1, 0, 0)))
    return solid(fuse(half, BRepBuilderAPI_Transform(half, m, True).Shape()))


def csk_plate():
    """60 x 40 x 6 with one 5.5 hole countersunk to 11.5 at 90 degrees, one plain 8 hole, one blind 6 hole 3 deep."""
    return solid(cut(box(60, 40, 6), cyl(2.75, 20, (15, 20, -5)), cone(2.75, 8.75, 6, (15, 20, 3)), cyl(4, 20, (30, 20, -5)), cyl(3, 10, (45, 20, 3))))


def leaning_end(t=2.0, ri=2.0, a=30.0, b=20.0, w=40.0, lean=30.0, outward=True):
    """One 90 degree bend whose upright flange ends in a cut leaning away from square. Its two faces unfold to different lengths.
    The end is cut so the face on one side of the sheet stops at height b and the other stands t x tan(lean) taller."""
    s = angle_bracket(t, ri, a, b + 10, w, False)
    up = t * math.tan(math.radians(lean))
    lo, hi = (b, b + up) if outward else (b + up, b)            # height at x = 0 (outer face) and at x = t (inner face)
    m = (hi - lo) / t
    return solid(cut(s, prism([(-5, -1, lo - 5 * m), (t + 5, -1, lo + (t + 5) * m), (t + 5, -1, b + 40), (-5, -1, b + 40)], w + 2, (0, 1, 0))))


def leaning_both(t=2.0, ri=2.0, a=40.0, b=30.0, w=40.0, lean=30.0):
    """As above but the base flange end leans too, the opposite way, so neither face of the sheet covers the other."""
    s = leaning_end(t, ri, a, b, w, lean, True)
    up = t * math.tan(math.radians(lean))
    return solid(cut(s, prism([(a - 5 + up, -1, 0), (a - 5 - up, -1, 2 * t), (a + 50, -1, 2 * t), (a + 50, -1, -t), (a - 5 + 2 * up, -1, -t)], w + 2, (0, 1, 0))))


def countersunk_bracket():
    """angle_bracket with the 5 mm hole countersunk to 9 at 90 degrees from inside, and a 4 mm blind hole 1 deep beside it."""
    s = angle_bracket(hole=False)
    s = cut(s, cyl(2.5, 20, (25, 25, -5)), cone(2.5, 12.5, 10, (25, 25, 0)), cyl(2, 5, (25, 40, 1)))
    return solid(s)


def sharp_pocket(x=80, y=50, z=20, px=40, py=20, depth=10):
    """Block with one pocket whose four inside corners are knife sharp."""
    return solid(cut(box(x, y, z), box(px, py, depth + 2, (20, 15, z - depth))))


def sharp_angle(t=3.0, a=40.0, b=30.0, w=50.0):
    """Sheet bracket drawn without a bend radius."""
    return solid(prism([(0, 0, 0), (a, 0, 0), (a, 0, t), (t, 0, t), (t, 0, b), (0, 0, b)], w, (0, 1, 0)))


def edge_hole(inset=6.0, d=8.0):
    """60 x 40 x 10 plate with one hole too close to the x = 0 edge, and a counterbored one well inside."""
    s = cut(box(60, 40, 10), cyl(d / 2, 20, (inset, 20, -5)))
    return solid(cut(s, cyl(3.3, 20, (40, 20, -5)), cyl(5.5, 10, (40, 20, 4))))


def ragged_plate(n=240):
    """100 x 60 x 5 plate whose round end came from CAD as hundreds of tiny straight pieces, with a hole."""
    pts = [(0, 0, 0), (70, 0, 0)]
    pts += [(70 + 30 * math.sin(math.pi * i / n), 30 - 30 * math.cos(math.pi * i / n), 0) for i in range(1, n)]
    pts += [(70, 60, 0), (0, 60, 0)]
    return solid(cut(prism(pts, 5), cyl(4, 20, (20, 30, -5))))
