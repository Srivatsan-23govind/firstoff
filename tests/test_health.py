"""Damage a good part in known ways, open it, and see whether it comes back exactly."""
import math

import pytest
import shapes
from firstoff.core import health, step_io
from firstoff.core.geo import Face, explore, volume
from firstoff.core.part import Part
from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
from OCP.IGESControl import IGESControl_Writer
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopAbs import TopAbs_FACE
from OCP.TopoDS import TopoDS_Compound


def faces(shape):
    return list(explore(shape, TopAbs_FACE))


def bag(fs):
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for f in fs:
        b.Add(c, f)
    return c


def step(shape, path, unit="MM"):
    w = STEPControl_Writer()
    Interface_Static.SetCVal_s("write.step.unit", unit)
    w.Transfer(shape, STEPControl_AsIs)
    w.Write(str(path))
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    return path


def iges(shape, path, unit="MM"):
    w = IGESControl_Writer(unit, 1)
    w.AddShape(shape)
    w.ComputeModel()
    w.Write(str(path))
    return path


def sizes(part):
    return sorted((f.kind, tuple(sorted((k, round(v, 4)) for k, v in f.v.items() if v is not None and math.isfinite(v)))) for f in part.features)


def test_splined_faces_become_true_again(tmp_path):
    good = shapes.block()
    bad = BRepBuilderAPI_NurbsConvert(good, True).Shape()
    assert all(Face(i, f).kind == "free" for i, f in enumerate(faces(bad)))
    b = step_io.load(step(bad, tmp_path / "splined.step"))
    (_, s), = b
    assert not any(Face(i, f).kind == "free" for i, f in enumerate(faces(s)))
    assert volume(s) == pytest.approx(volume(good), rel=1e-9)
    assert sizes(Part("a", s)) == sizes(Part("b", good))
    assert b.health.touched


def test_iges_comes_back_as_the_same_part(tmp_path):
    good = shapes.block()
    b = step_io.load(iges(good, tmp_path / "block.igs"))
    (_, s), = b
    assert volume(s) == pytest.approx(volume(good), rel=1e-8)
    assert sizes(Part("a", s)) == sizes(Part("b", good))
    assert b.health.kind == "IGES"


def test_inches_are_read_as_inches(tmp_path):
    good = shapes.solid(shapes.box(25.4, 50.8, 12.7))
    for path in (step(good, tmp_path / "i.step", "INCH"), iges(good, tmp_path / "i.igs", "IN")):
        b = step_io.load(path)
        (_, s), = b
        assert volume(s) == pytest.approx(25.4 * 50.8 * 12.7, rel=1e-9)
        assert b.health.unit == "inch"


def test_loose_surfaces_are_closed_and_the_gap_is_reported(tmp_path):
    good = shapes.sharp_pocket()
    fs = faces(good)
    fs[0] = shapes.move(fs[0], *(.004 * n for n in Face(0, fs[0]).n))         # one face 4 microns off
    b = step_io.load(step(bag(fs), tmp_path / "gap.step"))
    (_, s), = b
    h = b.health
    assert abs(volume(s) - volume(good)) < .004 * 4000
    assert any("Gaps" in f.text and .0005 < f.size < .01 for f in h.findings)


def test_a_wide_gap_is_refused(tmp_path):
    fs = faces(shapes.sharp_pocket())
    fs[0] = shapes.move(fs[0], *(.4 * n for n in Face(0, fs[0]).n))
    with pytest.raises(step_io.CannotRead):
        step_io.load(step(bag(fs), tmp_path / "wide.step"))


def test_a_missing_flat_face_is_put_back(tmp_path):
    good = shapes.sharp_pocket()
    b = step_io.load(step(bag(faces(good)[1:]), tmp_path / "missing.step"))
    (_, s), = b
    assert volume(s) == pytest.approx(volume(good), rel=1e-9)
    assert any("missing" in f.text for f in b.health.findings)


def test_a_missing_curved_face_is_refused_with_its_place(tmp_path):
    good = shapes.solid(shapes.cut(shapes.box(60, 40, 20), shapes.prism([(50, -1, 25), (61, -1, 25), (61, -1, 8)], 50, (0, 1, 0)), shapes.cyl(30, 60, (30, -10, 45), (0, 1, 0))))
    fs = faces(good)
    i = next(i for i, f in enumerate(fs) if Face(i, f).kind == "cylinder")
    with pytest.raises(step_io.CannotRead, match="near x"):
        step_io.load(step(bag(fs[:i] + fs[i + 1:]), tmp_path / "hole.step"))


def test_odd_sizes_are_questioned():
    assert health.odd_size(shapes.solid(shapes.box(2, 1, .5)))[0][0] == 25.4
    assert not health.odd_size(shapes.block())
    assert volume(health.scaled(shapes.solid(shapes.box(2, 1, .5)), 25.4)) == pytest.approx(25.4 ** 3, rel=1e-9)


def test_a_clean_file_has_nothing_to_report(tmp_path):
    b = step_io.load(step(shapes.block(), tmp_path / "ok.step"))
    assert not b.health.findings


def test_volume_is_exact_on_freeform_faces():
    good = shapes.block()
    assert volume(BRepBuilderAPI_NurbsConvert(good, True).Shape()) == pytest.approx(volume(good), rel=1e-7)
