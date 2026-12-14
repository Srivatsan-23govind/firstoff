"""What the program measures, against numbers worked out by hand."""
import math

import pytest
import shapes as S
from firstoff.core.part import Part


def feats(p, kind):
    return [f for f in p.features if f.kind == kind]


@pytest.mark.parametrize("place", [lambda s: s, S.tilt], ids=["square to axes", "tilted"])
def test_plate(place):
    p = Part("plate", place(S.plate()))
    assert p.family == "plate"
    assert (p.length, p.width, p.height) == pytest.approx((100, 60, 6), abs=1e-6)
    assert p.thickness == pytest.approx(6, abs=1e-9)
    assert p.volume == pytest.approx(100 * 60 * 6 - 4 * math.pi * 16 * 6, rel=1e-9)
    h = feats(p, "hole")
    assert len(h) == 4
    for f in h:
        assert f.v["diameter"] == pytest.approx(8, abs=1e-9)
        assert f.v["depth"] == pytest.approx(6, abs=1e-6)
        assert f.info["through"] is True
        assert f.v["edge_distance"] == pytest.approx(11, abs=1e-6)       # 15 - 4
        assert f.v["hole_distance"] == pytest.approx(22, abs=1e-6)       # 30 - 8
    assert sorted((round(f.v["x"], 4), round(f.v["y"], 4)) for f in h) == [(15, 15), (15, 45), (85, 15), (85, 45)]
    assert not p.unrecognised


@pytest.mark.parametrize("place", [lambda s: s, S.tilt], ids=["square to axes", "tilted"])
def test_block_holes_and_pocket(place):
    p = Part("block", place(S.block()))
    assert p.family == "machined"
    h = {f.info["type"]: f for f in feats(p, "hole")}
    assert set(h) == {"counterbore", "countersink", "plain"}
    cb = h["counterbore"]
    assert (cb.v["diameter"], cb.v["cbore_diameter"], cb.v["cbore_depth"]) == pytest.approx((9, 15, 9), abs=1e-6)
    assert cb.info["through"] and cb.v["depth"] == pytest.approx(30, abs=1e-6)
    cs = h["countersink"]
    assert cs.v["diameter"] == pytest.approx(5.5, abs=1e-9)
    assert cs.v["csk_angle"] == pytest.approx(90, abs=1e-6)
    assert cs.v["csk_diameter"] == pytest.approx(15.5, abs=1e-6)         # 5.5 + 2 x 5 at 45 deg, cut at the top face
    b = h["plain"]
    assert b.info["through"] is False
    assert b.v["depth"] == pytest.approx(16, abs=1e-6)                   # to the full diameter, not the drill tip
    assert b.v["diameter"] == pytest.approx(6, abs=1e-9)
    c = feats(p, "corner")
    assert len(c) == 4 and all(f.v["radius"] == pytest.approx(4, abs=1e-9) for f in c)
    assert all(f.v["depth"] == pytest.approx(12, abs=1e-6) for f in c)
    assert not feats(p, "sharp_corner")
    assert not p.unrecognised


@pytest.mark.parametrize("place", [lambda s: s, S.tilt], ids=["square to axes", "tilted"])
def test_bend(place):
    p = Part("bracket", place(S.angle_bracket()))
    assert p.family == "sheet"
    assert p.thickness == pytest.approx(2, abs=1e-9)
    b = feats(p, "bend")
    assert len(b) == 1
    assert (b[0].v["radius"], b[0].v["angle"], b[0].v["length"]) == pytest.approx((3, 90, 50), abs=1e-6)
    h = feats(p, "hole")
    assert len(h) == 1
    # hole centre 25 from the outside of the bend, bend ends at 5, radius 2.5
    assert h[0].v["bend_distance"] == pytest.approx(17.5, abs=1e-6)
    assert b[0].v["flange"] == pytest.approx(25, abs=1e-6)               # shorter straight leg: 30 - 5


def test_shaft():
    p = Part("shaft", S.tilt(S.shaft()))
    assert p.family == "turned"
    assert sorted((round(f.v["diameter"], 6), round(f.v["length"], 6)) for f in feats(p, "diameter")) == [(20, 50), (30, 20)]
    assert [round(f.v["diameter"], 6) for f in feats(p, "hole")] == [10]
    assert p.length == pytest.approx(70, abs=1e-6)


def test_slot():
    p = Part("slotted", S.tilt(S.slotted()))
    s = feats(p, "slot")
    assert len(s) == 1 and not feats(p, "corner")
    assert (s[0].v["width"], s[0].v["length"], s[0].v["depth"]) == pytest.approx((8, 24, 5), abs=1e-6)
    assert s[0].v["edge_distance"] == pytest.approx(16, abs=1e-6)


def test_sharp_window_corners_are_found_but_a_step_is_fine():
    assert len(feats(Part("w", S.square_window()), "sharp_corner")) == 4
    assert not feats(Part("s", S.l_step()), "sharp_corner")


def test_thin_wall():
    p = Part("t", S.tilt(S.thin_wall()))
    assert p.min_wall == pytest.approx(1.2, abs=1e-6)


def test_sizes_are_checked_twice():
    p = Part("block", S.tilt(S.block()))
    assert p.crosschecks and all(c.ok for c in p.crosschecks)
    assert {c.name for c in p.crosschecks} >= {"Length", "Width", "Height", "Volume"}


def test_plate_standing_on_edge():
    p = Part("p", S.upright_plate())
    assert p.family == "plate" and (p.length, p.width, p.height) == pytest.approx((80, 40, 6), abs=1e-6)
    q = Part("q", S.box(6, 80, 40))         # thickness along x
    assert (q.length, q.width, q.height) == pytest.approx((80, 40, 6), abs=1e-6)


def test_tube_wall_is_exact():
    p = Part("t", S.tilt(S.tube()))
    assert p.family == "turned"
    assert p.min_wall == pytest.approx(2.0, abs=1e-6)
    assert Part("e", S.eccentric()).min_wall == pytest.approx(4.0, abs=1e-4)


def test_tab_with_a_saddle_cut_edge_is_a_plate_but_not_square():
    p = Part("c", S.tilt(S.coped_tab()))
    assert p.family == "plate" and p.thickness == pytest.approx(6, abs=1e-6)
    assert p.prismatic is False and len(p.odd_edges) == 1


def test_sleeve_is_turned_but_a_washer_is_a_plate():
    assert Part("s", S.thick_sleeve()).family == "turned"
    assert Part("w", S.washer()).family == "plate"


def test_ids_survive_a_cad_change():
    a, b = Part("a", S.plate()), Part("b", S.solid(S.cut(S.plate(), S.cyl(2, 20, (5, 30, -5)))))
    assert a.feature("H1").v["x"] == pytest.approx(15) and b.feature("H1").v["x"] == pytest.approx(5)
    gone, new = b.keep_ids(a)
    assert not gone and [f.id for f in new] == ["H5"]
    assert b.feature("H1").v["x"] == pytest.approx(15)


def test_knife_edge_is_not_a_wall():
    """A plate with a 45 degree bevelled end comes to a point; the thinnest wall is still the plate."""
    p = Part("k", S.solid(S.prism([(0, 0, 0), (60, 0, 0), (60, 0, .05), (54.05, 0, 6), (0, 0, 6)], 30, (0, 1, 0))))
    assert p.min_wall == pytest.approx(6, abs=1e-6)


def test_hole_close_to_an_edge_sets_the_wall():
    p = Part("h", S.solid(S.cut(S.box(60, 40, 10), S.cyl(5, 20, (30, 6.5, -5)))))
    assert p.min_wall == pytest.approx(1.5, abs=1e-6)


def test_sheet_with_sharp_corners_is_named_as_such():
    """Seen on real firewall tabs: drawn as two flat walls with no bend radius, so there is nothing to unfold."""
    v = S.solid(S.prism([(0, 0, 0), (40, 0, 0), (40, 2, 0), (2, 2, 0), (2, 30, 0), (0, 30, 0)], 20))
    p = Part("sharp", v)
    assert p.family == "machined" and p.sharp_sheet == 2.0
    assert any("bend radius" in n for n in p.notes)
    assert not any("equally thick" in n for n in p.notes)
    q = Part("uneven", S.solid(S.prism([(0, 0, 0), (40, 0, 0), (40, 2, 0), (1.97, 2, 0), (1.97, 30, 0), (0, 30, 0)], 20)))
    assert q.sharp_sheet and any("1.970 to 2.000 mm" in n for n in q.notes)         # seen on a real tab: 1.968 and 2.000
    for other in (S.block(), S.plate(), S.angle_bracket(), S.l_step(), S.shaft()):
        q = Part("x", other)
        assert q.sharp_sheet is None and not q.slivers, q.notes


def test_leftover_slivers_are_pointed_out():
    """Seen on real lap belt tabs: repeated cuts left a staircase of 0.3 mm faces along one edge."""
    s = S.box(60, 40, 6)
    for k in (1, 2):
        s = S.cut(s, S.box(.3 * k, .3 * (3 - k), 2, (0, 0, 0)))
    p = Part("stairs", S.solid(s))
    assert len(p.slivers) >= 3 and any("tiny face" in n for n in p.notes)
