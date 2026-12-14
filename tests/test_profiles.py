"""Outlines for cutting, and bent sheet laid flat. Lengths worked out by hand."""
import math

import pytest
import shapes as S
from firstoff.core.flat import unfold
from firstoff.core.part import Part
from firstoff.core.profile import CannotCut, cut_profile

BA = math.pi / 2 * (3 + .4468 * 2)                  # 6.1161 for a 90 degree bend, 3 mm inside radius, 2 mm sheet


def box_of(loop):
    pts = [p for s in loop for p in s.sample()]
    return max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts)


@pytest.mark.parametrize("place", [lambda s: s, S.tilt], ids=["square to axes", "tilted"])
def test_plate_outline(place):
    c = cut_profile(Part("p", place(S.plate())))
    assert len(c.loops) == 5 and not c.second
    assert box_of(c.loops[0]) == pytest.approx((100, 60), abs=1e-6)
    assert c.area == pytest.approx(6000 - 4 * math.pi * 16, rel=1e-9)
    assert sorted(round(l[0].r, 6) for l in c.loops[1:]) == [4, 4, 4, 4]
    assert all(len(l) == 1 and l[0].kind == "circle" for l in c.loops[1:])


def test_countersinks_and_blind_holes_are_not_cut_but_called_out():
    c = cut_profile(Part("c", S.tilt(S.csk_plate())))
    assert sorted(round(2 * l[0].r, 6) for l in c.loops[1:]) == [5.5, 8]
    assert len(c.second) == 2
    assert any("countersink" in s.lower() for s in c.second) and any("3 deep" in s for s in c.second)


def test_tab_with_saddle_edge_uses_the_larger_face_and_says_so():
    c = cut_profile(Part("t", S.coped_tab()))
    assert not c.square and any("not square" in s for s in c.second)


def test_parts_that_cannot_be_cut_flat_are_refused():
    for s in (S.block(), S.thin_wall(), S.shaft(), S.angle_bracket()):
        with pytest.raises(CannotCut):
            cut_profile(Part("x", s))


@pytest.mark.parametrize("place", [lambda s: s, S.tilt], ids=["square to axes", "tilted"])
def test_bracket_laid_flat(place):
    f = unfold(Part("b", place(S.angle_bracket())), .4468)
    assert (f.length, f.width) == pytest.approx((35 + 25 + BA, 50), abs=1e-6)
    assert len(f.loops) == 2 and f.loops[1][0].r == pytest.approx(2.5)
    x, y = f.places["H1"]
    # 25 from the outside of the bend on the 40 leg: 15 from that end of the flat shape
    assert min(x, f.length - x) == pytest.approx(15, abs=1e-6) and y == pytest.approx(25, abs=1e-6)
    b = f.bends[0]
    assert b["angle"] == pytest.approx(90) and math.dist(b["a"], b["b"]) == pytest.approx(50, abs=1e-6)
    at = b["a"][0]
    assert sorted((at, f.length - at)) == pytest.approx([25 + BA / 2, 35 + BA / 2], abs=1e-6)
    assert f.area == pytest.approx(50 * (60 + BA) - math.pi * 2.5 ** 2, rel=1e-7)


def test_channel_laid_flat():
    f = unfold(Part("u", S.tilt(S.channel())), .4468)
    assert (f.length, f.width) == pytest.approx((20 + 50 + 20 + 2 * BA, 40), abs=1e-6)
    assert len(f.bends) == 2 and len({b["way"] for b in f.bends}) == 1


def test_k_factor_changes_the_length():
    p = Part("b", S.angle_bracket())
    assert unfold(p, .5).length - unfold(p, .3).length == pytest.approx(math.pi / 2 * .2 * 2, abs=1e-9)


def test_split_faces_are_joined():
    """CAD often leaves a face in pieces where two bodies were joined. It is still one flat part."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    raw = BRepAlgoAPI_Fuse(S.box(40, 20, 6), S.box(30, 20, 6, (40, 0, 0))).Shape()
    from firstoff.core.geo import explore
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    raw = TopoDS.Solid(next(explore(raw, TopAbs_SOLID)))
    assert sum(1 for _ in explore(raw, TopAbs_FACE)) > 6
    p = Part("joined", raw)
    assert len(p.faces) == 6 and p.given is raw
    cut = cut_profile(p)
    assert (round(cut.length, 6), round(cut.width, 6), round(cut.area, 4)) == (70, 20, 1400)
