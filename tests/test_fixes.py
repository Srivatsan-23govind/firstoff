"""Repairs: the answer is worked out by hand, and nothing outside the repaired place may move."""
import math

import numpy as np
import pytest
import shapes
from firstoff.core import fixes
from firstoff.core.geo import volume
from firstoff.core.part import Part
from firstoff.core.project import Project


def project(shape, process="milling"):
    pr = Project()
    pr.set_part(Part("part", shape))
    pr.set_process(process)
    return pr


def step(pr, kind, **kw):
    """The offered fix of one kind, with the chosen values."""
    offer = next(o for o in fixes.offers(pr) if o.kind == kind)
    return {**offer.step, **kw}


# ---------- pocket corners ----------
def test_sharp_pocket_corners_become_round():
    pr = project(shapes.sharp_pocket())
    m = fixes.make(pr.part, step(pr, "corner_radius", r=4.0))
    assert m.volume == pytest.approx(4 * (1 - math.pi / 4) * 16 * 10, abs=1e-6)        # metal left in four corners, 10 deep
    assert m.moved == pytest.approx(4 * (math.sqrt(2) - 1), abs=2e-3)                   # corner to arc
    after = Part("after", m.solid)
    assert not after.of("sharp_corner") and after.of("pocket")[0].v["corner_radius"] == pytest.approx(4)
    assert len(m.faces) == 4                                                            # only the four new faces are new


def test_awkward_placement_makes_no_difference():
    pr = project(shapes.solid(shapes.tilt(shapes.sharp_pocket())))
    m = fixes.make(pr.part, step(pr, "corner_radius", r=4.0))
    assert m.volume == pytest.approx(4 * (1 - math.pi / 4) * 16 * 10, abs=1e-5)


def test_radius_that_does_not_fit_is_refused():
    pr = project(shapes.sharp_pocket())
    with pytest.raises(fixes.CannotFix):
        fixes.make(pr.part, step(pr, "corner_radius", r=10.5))                          # the pocket is only 20 wide


def test_corner_relief_lets_a_square_part_drop_in():
    pr = project(shapes.sharp_pocket())
    m = fixes.make(pr.part, step(pr, "corner_relief", r=3.0))
    assert m.volume == pytest.approx(-4 * 9 * (math.pi / 2 - 1) * 10, abs=1e-5)          # two circle segments cut from each corner
    after = Part("after", m.solid)
    assert not after.of("sharp_corner")


def test_small_radius_becomes_larger():
    pr = project(shapes.block())                                                        # pocket 30 x 20 x 12 with R4
    assert not fixes.offers(pr)                                                         # R4 is exactly a third of the depth: nothing wrong
    pr.parameters["corner_ratio"]["value"] = "1/2"
    s = step(pr, "corner_radius", r=6.0)
    m = fixes.make(pr.part, s)
    assert m.volume == pytest.approx(4 * (1 - math.pi / 4) * (36 - 16) * 12, abs=1e-5)
    assert Part("after", m.solid).of("pocket")[0].v["corner_radius"] == pytest.approx(6)


# ---------- sheet ----------
def test_sharp_bend_gets_a_radius_and_unfolds():
    pr = project(shapes.sharp_angle(), "sheet")
    m = fixes.make(pr.part, step(pr, "bend_radius", r=3.0))
    pr.set_part(Part("after", m.solid))
    assert pr.part.family == "sheet" and pr.part.thickness == pytest.approx(3)
    pr.parameters["k_factor"]["value"] = "0.44"
    hand = (40 - 6) + (30 - 6) + math.pi / 2 * (3 + .44 * 3)
    f = pr.flat()
    assert max(f.length, f.width) == pytest.approx(hand, abs=1e-6)
    # outside corner loses (1 - pi/4) R^2, inside gains (1 - pi/4) r^2, over 50 mm
    assert m.volume == pytest.approx((1 - math.pi / 4) * (9 - 36) * 50, abs=1e-5)


# ---------- holes ----------
def test_hole_to_a_standard_size():
    pr = project(shapes.edge_hole(d=8.3))
    at = next(f for f in pr.part.of("hole") if abs(f.v["diameter"] - 8.3) < 1e-6)
    m = fixes.make(pr.part, fixes.hole_size(pr.part, at, 8.0))
    assert m.volume == pytest.approx(math.pi / 4 * (8.3 ** 2 - 8 ** 2) * 10, abs=1e-6)
    m = fixes.make(pr.part, fixes.hole_size(pr.part, at, 8.5))
    assert m.volume == pytest.approx(math.pi / 4 * (8.3 ** 2 - 8.5 ** 2) * 10, abs=1e-6)


def test_hole_moved_away_from_the_edge():
    pr = project(shapes.edge_hole(inset=6))
    h = next(f for f in pr.part.of("hole") if abs(f.v["diameter"] - 8) < 1e-6)
    m = fixes.make(pr.part, fixes.hole_move(pr.part, h, (6, 0, 0)))
    assert m.volume == pytest.approx(0, abs=1e-6)                                       # moving a hole neither adds nor removes metal
    after = Part("after", m.solid)
    h2 = next(f for f in after.of("hole") if abs(f.v["diameter"] - 8) < 1e-6)
    assert h2.v["edge_distance"] == pytest.approx(8)                                    # 12 to the centre, less the 4 mm radius
    with pytest.raises(fixes.CannotFix):
        fixes.make(pr.part, fixes.hole_move(pr.part, h, (30, 0, 0)))                    # runs into the other hole


# ---------- draft ----------
def test_draft_matches_the_tapered_block_formula():
    pr = project(shapes.solid(shapes.box(60, 40, 20)))
    m = fixes.make(pr.part, dict(kind="draft", angle=2.0, pull=(0, 0, 1), base=(0, 0, 0)))
    s = 2 * 20 * math.tan(math.radians(2))
    want = 20 / 6 * (60 * 40 + (60 - s) * (40 - s) + 4 * (60 - s / 2) * (40 - s / 2))
    assert volume(m.solid) == pytest.approx(want, abs=1e-6)
    assert m.moved == pytest.approx(math.hypot(1, 1) * s / 2, abs=.05)


# ---------- outline ----------
def test_ragged_outline_is_rebuilt_from_lines_and_arcs():
    pr = project(shapes.ragged_plate(), "laser")
    m = fixes.make(pr.part, step(pr, "outline", tol=.02))
    after = Part("after", m.solid)
    assert len(after.faces) <= 8 and after.family == "plate"
    assert m.moved <= .02
    assert volume(m.solid) == pytest.approx((70 * 60 + math.pi * 450 - math.pi * 16) * 5, rel=2e-4)


# ---------- offers ----------
def test_offers_are_about_real_problems_and_name_a_suggestion():
    pr = project(shapes.sharp_pocket())
    o = next(o for o in fixes.offers(pr) if o.kind == "corner_radius")
    assert o.features and sum(c.suggested for c in o.choices) == 1
    assert all(c.values["r"] > 0 for c in o.choices)
    assert not fixes.offers(project(shapes.plate(), "laser"))                           # nothing wrong, nothing offered


def test_recipe_replays_on_the_original_and_undoes():
    pr = project(shapes.sharp_pocket())
    before = pr.part.volume
    m = pr.fix(step(pr, "corner_radius", r=4.0))
    assert pr.part.volume == pytest.approx(before + m.volume)
    assert len(pr.fixes) == 1 and pr.original.volume == pytest.approx(before)
    pr.unfix()
    assert pr.part.volume == pytest.approx(before) and not pr.fixes


def test_uneven_walls_are_refused_with_the_reason():
    t = 2.0
    s = shapes.solid(shapes.prism([(0, 0, 0), (40, 0, 0), (40, 0, t), (t + .04, 0, t), (t + .04, 0, 30), (0, 0, 30)], 20, (0, 1, 0)))
    pr = project(s, "sheet")
    o = next(o for o in fixes.offers(pr) if o.kind == "bend_radius")
    assert not o.choices and "equally thick" in o.why


def test_only_the_new_faces_count_on_a_part_with_other_curves():
    s = shapes.solid(shapes.cut(shapes.sharp_pocket(), shapes.cyl(4, 30, (10, 10, -5)), shapes.cyl(6, 30, (70, 40, -5))))
    pr = project(s)
    assert len(fixes.make(pr.part, step(pr, "corner_radius", r=4.0)).faces) == 4
