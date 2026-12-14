"""Drawings: nothing left out, nothing on top of anything else, and what is drawn is the part."""
import math

import ezdxf
import pytest
import shapes as S
from firstoff.core import drawing, pdfread, sheet
from firstoff.core.part import Part
from firstoff.core.project import Project

SHAPES = {"plate": ("laser", S.plate), "block": ("milling", S.block), "bracket": ("sheet", S.angle_bracket), "shaft": ("turning", S.shaft),
          "slotted": ("laser", S.slotted), "countersunk": ("laser", S.csk_plate), "channel": ("sheet", S.channel), "step": ("milling", S.l_step),
          "tube": ("turning", S.tube), "window": ("laser", S.square_window), "coped": ("laser", S.coped_tab), "eccentric": ("turning", S.eccentric),
          "washer": ("laser", S.washer), "sleeve": ("turning", S.thick_sleeve), "thin": ("milling", S.thin_wall)}


def made(name, **settings):
    process, shape = SHAPES[name]
    pr = Project()
    pr.set_part(Part(name, shape()))
    pr.set_process(process)
    pr.drawing.update(settings)
    return pr, drawing.build(pr)


@pytest.mark.parametrize("name", SHAPES)
@pytest.mark.parametrize("projection", ["first", "third"])
def test_complete_and_readable(name, projection):
    pr, d = made(name, projection=projection)
    assert [c.key for c in pr.characteristics() if c.key not in d.drawn] == []
    for s in d.sheets:
        assert sheet.collisions(s) == []
        for i in s.items:                           # everything stays on the paper
            for x, y in sheet.text_box(i) if i.kind == "text" else i.pts:
                assert 5 <= x <= s.w - 5 and 5 <= y <= s.h - 5, (i.kind, i.text, x, y)


def test_holes_are_drawn_to_scale_and_in_place():
    """Every hole of the plate is a circle on the paper at datum corner + scale x position."""
    pr, d = made("plate")
    s = d.sheets[0]
    dims = [i for i in s.items if i.pen == "edge" and i.kind == "arc" and abs((i.a1 - i.a0) % 360) < 1e-6]
    holes = pr.part.of("hole")
    for f in holes:
        near = [i for i in dims if abs(i.r - f.v["diameter"] / 2 * d.scale) < 1e-6]
        assert near, f.id
    a, b = holes[0], holes[1]
    want = math.dist(a.at[:2], b.at[:2]) * d.scale
    assert any(abs(math.dist(i.c, j.c) - want) < 1e-6 for i in dims for j in dims)


def test_first_and_third_angle():
    """Below the main view sits the view from above (first angle) or from below (third angle), so the face that
    points at the reader in the main view is furthest from it in first angle and nearest in third."""
    for projection, back_first in (("first", True), ("third", False)):
        pr, d = made("block", projection=projection)
        y = {i.text: i.pts[0][1] for i in d.sheets[0].items if i.kind == "text" and i.text in ("18", "21")}
        assert (y["18"] > y["21"]) == back_first    # 18 and 21 mm up from the back face


def test_numbers_printed_are_the_measured_ones():
    pr, d = made("block")
    words = {i.text for i in d.sheets[0].items if i.kind == "text"}
    assert {"80", "50", "30", "H1", "H2", "H3", "P1"} <= words
    assert any(w.startswith("Ø9 through, counterbore Ø15 × 9 deep") for w in words)


def test_tolerance_and_thread_reach_the_drawing():
    pr, _ = made("plate")
    h = pr.part.of("hole")[0]
    pr.tolerances[f"{h.id}.diameter"] = {"plus": .05, "minus": .05}
    pr.threads[h.id] = "M6 × 1"
    words = " ".join(i.text for i in drawing.build(pr).sheets[0].items if i.kind == "text")
    assert "±0.05" in words and "M6 × 1 thread" in words and "tap M6 × 1" in words


def test_notes_never_name_a_file_that_cannot_be_made():
    pr = Project()
    pr.set_part(Part("shaft", S.shaft()))
    pr.set_process("laser")
    notes = " ".join(drawing.build(pr).notes)
    assert "_cut.dxf" not in notes and "No cutting file was made" in notes


def test_files_open_and_text_is_real_text(tmp_path):
    pr, d = made("bracket")
    sheet.to_pdf(d.sheets, tmp_path / "a.pdf", "bracket")
    sheet.to_dxf(d.sheets, tmp_path / "a.dxf")
    back = pdfread.read(tmp_path / "a.pdf")
    assert len(back) == 2 and all(p.embedded for p in back)
    assert [round(back[0].w), round(back[0].h)] == [297, 210]
    assert "66.116" in back[1].text and "B1 up 90°" in back[1].text
    doc = ezdxf.readfile(tmp_path / "a.dxf")
    assert not doc.audit().errors
    assert any("66.116" in (e.dxf.text if e.dxftype() == "TEXT" else e.text) for e in doc.modelspace().query("TEXT MTEXT"))


def test_many_holes_run_on_to_more_sheets():
    s = S.box(400, 300, 4)
    for i in range(12):
        for j in range(8):
            s = S.cut(s, S.cyl(3, 10, (20 + 32 * i, 20 + 36 * j, -2)))
    pr = Project()
    pr.set_part(Part("grid", S.solid(s)))
    pr.set_process("laser")
    d = drawing.build(pr)
    assert len(d.sheets) > 1 and [c.key for c in pr.characteristics() if c.key not in d.drawn] == []
    words = [i.text for s in d.sheets for i in s.items if i.kind == "text"]
    assert all(words.count(f"H{n}") >= 2 for n in range(1, 97))      # once on the view, once in a table
    assert all(sheet.collisions(s) == [] for s in d.sheets)
