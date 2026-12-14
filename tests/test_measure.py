"""Measuring that has to survive a mistake in the geometry kernel itself."""
import pytest
import shapes as S

from firstoff.core.part import Part


def test_a_wrong_box_from_the_kernel_is_put_right(monkeypatch):
    """The kernel's box was a millimetre out on a real wishbone bracket. The mesh notices, and planes outside the part decide."""
    from firstoff.core import part as module
    right = Part("a", S.block())
    real = module.bounds
    monkeypatch.setattr(module, "bounds", lambda s: (real(s)[0] - (1.0, 0, 0), real(s)[1] + (0, .7, 0)))
    wrong = Part("a", S.block())
    assert (wrong.length, wrong.width, wrong.height) == pytest.approx((right.length, right.width, right.height), abs=1e-6)
    assert [(f.id, f.v.get("x"), f.v.get("y")) for f in wrong.of("hole")] == [(f.id, pytest.approx(f.v.get("x"), abs=1e-6), pytest.approx(f.v.get("y"), abs=1e-6)) for f in right.of("hole")]


def test_same_solid_notices_a_small_move():
    from firstoff.core.geo import same_solid
    assert same_solid(S.block(), S.block())
    assert not same_solid(S.block(), S.move(S.block(), .01, 0, 0))
    assert not same_solid(S.box(40, 30, 10), S.box(40, 30.01, 10))
