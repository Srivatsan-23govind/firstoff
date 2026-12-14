"""Files: written, read back, compared. And a file that is wrong has to be caught."""
import math
from pathlib import Path

import ezdxf
import pytest
import shapes as S
from openpyxl import load_workbook
from firstoff.core import exporters as E
from firstoff.core import pdfread, step_io
from firstoff.core.part import Part
from firstoff.core.processes import FILES
from firstoff.core.project import Project


def job(tmp_path, shape, process, name="part"):
    """Through a real STEP file, the way the program is used."""
    f = tmp_path / f"{name}.step"
    step_io.save(shape, f)
    pr = Project.from_step(f)
    pr.set_process(process)
    pr.set_material("Mild steel")
    return pr


CASES = [(S.plate, "laser", {"cut_dxf"}), (S.slotted, "laser", {"cut_dxf"}), (S.csk_plate, "laser", {"cut_dxf"}), (S.coped_tab, "laser", {"cut_dxf"}),
         (S.angle_bracket, "sheet", {"flat_dxf"}), (S.channel, "sheet", {"flat_dxf"}), (S.block, "milling", set()), (S.shaft, "turning", set())]


@pytest.mark.parametrize("shape, process, outline", CASES, ids=[c[0].__name__ for c in CASES])
def test_every_file_matches_the_cad(tmp_path, shape, process, outline):
    pr = job(tmp_path, S.tilt(shape()), process)
    kinds = {"step", "3mf", "stl", "drawing_pdf", "drawing_dxf", "inspection_xlsx", "report_pdf"} | outline
    rel = E.release(pr, tmp_path / "out", kinds)
    assert {f.kind for f in rel.files} == kinds
    for f in rel.files:
        assert f.ok, (f.kind, f.problem, [t for t, ok in f.checks if not ok])
        assert Path(f.path).exists() and f.sha256 == step_io.fingerprint(f.path)
    listed = (Path(rel.folder) / "Files.txt").read_text(encoding="utf-8")
    assert all(f.sha256 in listed for f in rel.files)


def test_plate_cut_file_by_hand(tmp_path):
    """S.plate worked out on paper, then compared with what is in the file."""
    pr = job(tmp_path, S.plate(), "laser")
    f = tmp_path / "c.dxf"
    E.make_cut(pr, f)
    got = E.read_outline(f)
    assert got["units"] == 4 and not got["other"]
    assert got["area"] == pytest.approx(pr.part.volume / pr.part.thickness, rel=1e-6)
    kinds = {e.dxftype() for e in ezdxf.readfile(f).modelspace()}
    assert kinds <= {"LWPOLYLINE", "CIRCLE"}        # exact arcs, no strings of tiny lines


def test_arcs_survive_as_arcs(tmp_path):
    """A 40 x 20 plate with R5 corners: 800 - (4 - pi) x 25 = 778.5398 mm2."""
    s = S.box(40, 20, 3)
    for x, y in ((0, 0), (35, 0), (0, 15), (35, 15)):
        corner = S.cut(S.box(5, 5, 9, (x, y, -3)), S.cyl(5, 20, (5 if x == 0 else 35, 5 if y == 0 else 15, -6)))
        s = S.cut(s, corner)
    pr = job(tmp_path, S.solid(s), "laser")
    f = tmp_path / "c.dxf"
    assert all(ok for _, ok in E.make_cut(pr, f))
    got = E.read_outline(f)
    assert got["area"] == pytest.approx(800 - (4 - math.pi) * 25, abs=1e-4)
    assert sum(1 for v in next(iter(ezdxf.readfile(f).modelspace())).get_points("b") if v[0]) == 4


@pytest.mark.parametrize("damage", ["moved hole", "extra line", "wrong units", "smaller hole", "missing hole"])
def test_a_wrong_cut_file_is_caught(tmp_path, monkeypatch, damage):
    pr = job(tmp_path, S.plate(), "laser")
    real = E.outline_dxf

    def broken(loops, path, bends=()):
        real(loops, path, bends)
        doc = ezdxf.readfile(path)
        m = doc.modelspace()
        c = m.query("CIRCLE")[0]
        if damage == "moved hole":
            c.dxf.center = (c.dxf.center.x + .05, c.dxf.center.y)
        elif damage == "smaller hole":
            c.dxf.radius -= .02
        elif damage == "missing hole":
            m.delete_entity(c)
        elif damage == "extra line":
            m.add_line((0, 0), (5, 5), {"layer": "CUT"})
        else:
            doc.header["$INSUNITS"] = 1
        doc.saveas(path)
    monkeypatch.setattr(E, "outline_dxf", broken)
    assert not all(ok for _, ok in E.make_cut(pr, tmp_path / "c.dxf"))


def test_part_that_fails_only_comes_out_as_a_marked_draft(tmp_path):
    pr = job(tmp_path, S.plate(), "laser")
    pr.targets["part.length"] = {"nominal": pr.part.length + 1, "plus": .1, "minus": .1}
    rel = E.release(pr, tmp_path, ["drawing_pdf", "report_pdf", "cut_dxf"])
    assert rel.state == "draft" and rel.folder.endswith("_DRAFT")
    assert all(Path(f.path).name.startswith("DRAFT_") for f in rel.files)
    for f in rel.files:
        if f.path.endswith(".pdf"):
            back = pdfread.read(f.path)
            assert all("Draft, not released" in p.text for p in (back if f.kind == "drawing_pdf" else back[:1]))


def test_concession_needs_a_name_and_a_reason(tmp_path):
    pr = job(tmp_path, S.plate(), "laser")
    assert E.release(pr, tmp_path, ["step"], {"by": "A. Person", "reason": " "}).state == "draft"
    rel = E.release(pr, tmp_path, ["drawing_pdf"], {"by": "A. Person", "reason": "Prototype only"})
    assert rel.state == "concession"
    assert "concession by A. Person: Prototype only" in pdfread.read(rel.files[0].path)[0].text


def test_an_earlier_release_is_never_overwritten(tmp_path):
    pr = job(tmp_path, S.plate(), "laser")
    c = {"by": "A", "reason": "B"}
    a, b = (E.release(pr, tmp_path, ["step"], c).folder for _ in range(2))
    assert a != b and Path(a).is_dir() and Path(b).is_dir()


def test_file_that_cannot_be_made_is_said_so(tmp_path):
    pr = job(tmp_path, S.shaft(), "turning")
    rel = E.release(pr, tmp_path, ["cut_dxf", "step"])
    bad = next(f for f in rel.files if f.kind == "cut_dxf")
    assert bad.problem and not bad.path and not rel.ok
    assert "Not made: Cut file" in (Path(rel.folder) / "Files.txt").read_text(encoding="utf-8")


def test_inspection_limits(tmp_path):
    pr = job(tmp_path, S.plate(), "laser")
    h = pr.part.of("hole")[0]
    pr.tolerances[f"{h.id}.diameter"] = {"plus": .05, "minus": .02}
    E.inspection.make(pr, tmp_path / "i.xlsx")
    ws = load_workbook(tmp_path / "i.xlsx")["Inspection"]
    row = next(r for r in range(9, ws.max_row + 1) if ws.cell(r, 1).value == h.id and "diameter" in ws.cell(r, 2).value)
    assert (ws.cell(row, 4).value, ws.cell(row, 5).value) == (.05, .02)


def test_sign_off_does_not_carry_over_to_changed_cad(tmp_path):
    from firstoff.core.rules import Rule, check
    pr = job(tmp_path, S.plate(), "laser")
    r = Rule("c", "Fits", kind="confirm")
    pr.confirm("c", "A. Person", "seen")
    assert check(pr, r).status == "CONFIRMED"
    step_io.save(S.slotted(), pr.step)
    pr.reload()
    assert check(pr, r).status == "OPEN"


def test_all_kinds_have_names_and_endings():
    from firstoff.core.drawing import SUFFIX
    assert set(SUFFIX) == set(FILES)


def test_sheet_thickness_is_not_held_to_iso_2768(tmp_path):
    """The workshop buys the sheet, so a 4.12 mm reading on 4 mm plate must not turn to Reject."""

    from firstoff.core import inspection
    pr = job(tmp_path, S.plate(), "laser")
    c = next(c for c in pr.characteristics() if c.key == "part.thickness")
    assert pr.tolerance(c) == (None, None, False)
    inspection.make(pr, tmp_path / "i.xlsx")
    ws = load_workbook(tmp_path / "i.xlsx")["Inspection"]
    r = next(r for r in range(9, ws.max_row + 1) if ws.cell(r, 2).value == "Thickness")
    assert ws.cell(r, 6).value == ws.cell(r, 7).value == "As bought" and "Reject" not in ws.cell(r, 11).value
    pr.tolerances["part.thickness"] = {"plus": .05, "minus": .05}      # asked for on purpose, so it counts
    assert pr.tolerance(c) == (.05, .05, True)
    pr.tolerances.clear()
    pr.set_process("milling")                                          # milled to thickness, so ISO 2768 does apply
    assert pr.tolerance(c)[0] == .1


@pytest.mark.parametrize("shape, process, kind", [(S.plate, "laser", "cut_dxf"), (S.angle_bracket, "sheet", "flat_dxf")])
def test_drawing_names_the_file_the_workshop_receives(tmp_path, shape, process, kind):
    """A draft drawing has to point to the DRAFT file, not to a name that does not exist."""
    rel = E.release(job(tmp_path, shape(), process), tmp_path / "out", {kind, "drawing_pdf"})
    names = {Path(f.path).name for f in rel.files}
    text = " ".join(" ".join(p.text for p in pdfread.read(next(f.path for f in rel.files if f.kind == "drawing_pdf"))).split())
    said = [w.strip(".,") for w in text.split() if w.strip(".,").endswith(".dxf")]
    assert said and set(said) <= names, (said, names)


def test_a_font_left_out_of_a_pdf_is_noticed(tmp_path):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(tmp_path / "a.pdf"))
    c.setFont("Helvetica", 12)                          # one of the fonts a PDF may leave out
    c.drawString(50, 50, "Plate")
    c.save()
    page, = pdfread.read(tmp_path / "a.pdf")
    assert page.text.strip() == "Plate" and not page.embedded
