"""A bent sheet whose end is not square to it unfolds to two different lengths, one for each face. The blank has to cover both."""
import math

import pytest
import shapes
from firstoff.core.flat import CannotUnfold, unfold
from firstoff.core.part import Part
from firstoff.core.project import Project
from firstoff.core import exporters
from firstoff.core.profile import polygon

K, T, RI = .4, 2.0, 2.0
BEND = math.pi / 2 * (RI + K * T)                       # 4.39823 mm
RISE = T * math.tan(math.radians(30))                   # 1.15470 mm


def flat(solid):
    return unfold(Part("part", solid), K)


def test_square_end_is_unchanged():
    f = flat(shapes.angle_bracket(T, RI, 30, 20, 40, False))
    assert sorted((f.length, f.width)) == pytest.approx(sorted((26 + 16 + BEND, 40)), abs=1e-6)
    assert f.extra == 0 and not any("both faces" in s for s in f.second)


@pytest.mark.parametrize("outward", [True, False])
def test_the_longer_face_decides(outward):
    f = flat(shapes.leaning_end(outward=outward))
    taller = 20 + RISE
    by_hand = (30 - 4) + BEND + (taller - 4)            # flat base + bend + flat part of the taller face
    assert max(f.length, f.width) == pytest.approx(by_hand, abs=1e-6)
    assert f.extra == pytest.approx(RISE, abs=1e-3)     # how much the workshop has to dress off the short side
    assert any("1.15" in s for s in f.second)


def test_tilted_in_space_gives_the_same_answer():
    a, b = flat(shapes.leaning_end()), flat(shapes.solid(shapes.tilt(shapes.leaning_end())))
    assert (a.length, a.width) == pytest.approx((b.length, b.width), abs=1e-6)


def test_neither_face_covers_the_other():
    f = flat(shapes.leaning_both())
    # the base runs 35 on the outer face and 35 + rise on the inner; the upright is taller on the inner face too or not: cover both
    want = (35 + RISE - 4) + BEND + (30 + RISE - 4)
    assert max(f.length, f.width) == pytest.approx(want, abs=1e-6)


def test_files_say_so(tmp_path):
    pr = Project()
    pr.set_part(Part("Leaning tab", shapes.leaning_end()))
    pr.set_process("sheet")
    pr.parameters["k_factor"] = {"label": "K", "value": ".4"}
    checks = exporters.make_flat(pr, tmp_path / "f.dxf")
    assert all(ok for _, ok in checks), checks
    assert any("cover" in w for w, _ in checks)


def test_a_countersink_or_blind_hole_is_not_cut_at_its_mouth():
    part = Part("part", shapes.countersunk_bracket())
    f = unfold(part, K)
    assert [round(2 * l[0].r, 6) for l in f.loops[1:]] == [5.0]         # the 9 mm mouth and the blind hole are not cut
    assert any("countersink" in s.lower() for s in f.second) and any("1 deep" in s for s in f.second)
