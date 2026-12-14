"""The line drawn for a size has to be as long as the size."""
import math

import pytest
import shapes as S
from firstoff.core import evidence
from firstoff.core.part import Part


@pytest.mark.parametrize("shape", [S.plate, S.block, S.slotted, S.square_window, S.csk_plate, S.angle_bracket, S.l_step], ids=lambda s: s.__name__)
def test_line_is_as_long_as_the_size(shape):
    p = Part("p", shape())
    seen = 0
    for f in p.features:
        for k, v in f.v.items():
            got = evidence.line(p, f, k)
            if got and not (k == "length" and f.kind == "slot"):
                assert math.dist(*got) == pytest.approx(v, abs=1e-5), (f.id, k)
                seen += 1
    for k in ("length", "width", "height", "min_wall"):
        assert math.dist(*evidence.line(p, None, k)) == pytest.approx(getattr(p, k), abs=1e-5)
    assert seen or not p.of("hole") + p.of("slot") + p.of("pocket")
