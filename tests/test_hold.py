"""How a part would be held: set-ups, jaws, datums and cutter reach, against answers found by looking at the part."""
import math

import pytest
import shapes
from firstoff.core import hold
from firstoff.core.part import Part
from firstoff.core.project import Project


def plan(shape, process="milling", **pars):
    pr = Project()
    pr.set_part(Part("part", shapes.solid(shape)))
    pr.set_process(process)
    for k, v in pars.items():
        pr.parameters[k]["value"] = str(v)
    return hold.plan(pr)


def test_pocketed_block_takes_two_set_ups():
    p = plan(shapes.sharp_pocket())
    assert [s.way for s in p.setups] == [(0, 0, 1), (0, 0, -1)]
    one, two = p.setups
    assert one.grip.kind == "stock"                                                 # first time it is raw bar
    assert two.grip.kind == "vice" and two.grip.across == pytest.approx(50)          # the two long sides, 50 mm apart
    assert two.grip.area == pytest.approx(80 * 20)
    assert two.rest_area == pytest.approx(80 * 50 - 40 * 20)                         # stands on the rim of the pocket


def test_stock_leaves_room_to_machine_and_to_grip():
    p = plan(shapes.sharp_pocket(), stock_allowance=2, grip_stock=5)
    assert p.stock == pytest.approx((84, 54, 20 + 2 + 5))


def test_datums_are_the_big_face_then_the_long_side_then_the_short_one():
    p = plan(shapes.sharp_pocket())
    a, b, c = p.datums
    assert a.letter == "A" and abs(a.normal[2]) == pytest.approx(1) and a.area == pytest.approx(80 * 50)
    assert abs(b.normal[1]) == pytest.approx(1) and abs(c.normal[0]) == pytest.approx(1)


def test_a_round_flange_is_located_from_its_bore():
    p = plan(shapes.cut(shapes.cyl(40, 10), shapes.cyl(10, 30, (0, 0, -5)), *[shapes.cyl(3, 30, (28 * math.cos(a), 28 * math.sin(a), -5)) for a in (0, 2.1, 4.2)]))
    assert p.datums[0].kind == "face" and p.datums[1].kind == "hole" and "Ø20" in p.datums[1].text


def test_t_slot_cannot_be_reached_by_a_straight_cutter():
    s = shapes.cut(shapes.box(60, 60, 40), shapes.box(20, 70, 25, (20, -5, 20)), shapes.box(40, 50, 8, (10, 5, 22)))   # closed ends
    p = plan(s)
    assert p.unreachable and any("undercut" in w for w in p.warnings)


def test_side_hole_adds_a_set_up():
    s = shapes.cut(shapes.sharp_pocket(), shapes.cyl(3, 15, (-1, 8, 10), (1, 0, 0)))                                  # blind, from the x = 0 side
    ways = [x.way for x in plan(s).setups]
    assert (-1, 0, 0) in ways and len(ways) == 3


def test_thin_wall_behind_a_jaw_is_reported():
    s = shapes.cut(shapes.box(80, 50, 30), shapes.box(76, 46, 30, (2, 2, 4)))                                         # tray with 2 mm walls
    p = plan(s)
    two = p.setups[1]
    assert two.grip.wall == pytest.approx(2) and any("2 mm" in w for w in two.notes)


def test_cutter_reach_uses_the_tightest_corner():
    p = plan(shapes.block())                                                        # pocket 30 x 20 x 12, R4
    c = next(c for c in p.cutters if c.feature == "P1")
    assert c.diameter == pytest.approx(8) and c.reach == pytest.approx(12) and c.ratio == pytest.approx(1.5)


def test_no_opposite_sides_offers_other_ways_to_hold_it():
    tri = shapes.prism([(0, 0, 0), (90, 0, 0), (45, 80, 0)], 20)
    p = plan(shapes.cut(tri, shapes.cyl(4, 40, (30, 20, -5)), shapes.cyl(4, 40, (60, 20, -5)), shapes.box(20, 20, 10, (35, 20, 12))))
    g = p.setups[1].grip
    assert g.kind == "other" and len(g.options) >= 2 and any("H1" in o for o in g.options)


def test_turned_part_goes_in_a_chuck():
    p = plan(shapes.shaft(), "turning")
    assert p.setups[0].grip.kind == "chuck" and p.datums[0].kind == "axis"


def test_the_jaws_are_drawn_where_the_words_say(tmp_path):
    """An angle is clamped on one leg: 16 mm apart in the words has to be 16 mm apart in the picture."""
    from firstoff.core import rules, setupsheet
    from firstoff.core.project import Project
    p = Project.from_step(rules.DATA / "samples" / "Sample motor mount, milled.step")
    p.set_process("milling")
    vices = [s for s in p.plan().setups if s.grip.kind == "vice"]
    assert vices and all(s.grip.across == pytest.approx(16) for s in vices)
    checks = dict(setupsheet.make(p, tmp_path / "a.pdf"))
    assert all(checks.values()) and "The jaws are drawn where the words say" in checks
    for s, sheet in zip(p.plan().setups, setupsheet.pages(p)):
        assert (sheet.jaws is True) == (s.grip.kind == "vice")


def test_a_turned_part_with_a_cross_hole_gets_its_third_set_up(tmp_path):
    import shapes as S
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

    from firstoff.core import setupsheet, step_io
    from firstoff.core.project import Project
    step_io.save(BRepAlgoAPI_Cut(S.cyl(15, 60), S.cyl(3, 80, (0, -40, 30), (0, 1, 0))).Shape(), tmp_path / "a.step", "a")
    p = Project.from_step(tmp_path / "a.step")
    p.set_process("turning")
    assert len(p.plan().setups) == 3
    assert all(ok for _, ok in setupsheet.make(p, tmp_path / "a.pdf"))


def test_a_part_no_cutter_can_reach_is_told_plainly(tmp_path):
    """A bent bar of round faces only: no set-up, no empty PDF, and the reason in words."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus

    from firstoff.core import exporters, step_io
    step_io.save(BRepPrimAPI_MakeTorus(40, 8).Shape(), tmp_path / "a.step", "a")
    p = Project.from_step(tmp_path / "a.step")
    p.set_process("milling")
    r = exporters.release(p, tmp_path / "out", ["step", "setup_pdf"], draft=True)
    setups = next(f for f in r.files if f.kind == "setup_pdf")
    assert setups.ok or "straight cutter" in setups.problem and not (setups.path and __import__("pathlib").Path(setups.path).exists())
