"""Fits, estimates, open questions, company setup, comparison, folder checks and learning from measured parts."""
import json
import math

import pytest
import shapes
from firstoff.core import audit, batch, company, compare, cost, distort, fits, fixes, inspection, learn, step_io
from firstoff.core.geo import volume
from firstoff.core.part import Part
from firstoff.core.project import Project
from openpyxl import load_workbook


def project(shape, process="milling", material="Aluminium 6061-T6"):
    pr = Project()
    pr.set_part(Part("part", shapes.solid(shape)))
    pr.set_process(process)
    pr.set_material(material)
    return pr


# ---------- fits ----------
@pytest.mark.parametrize("code,size,top,low", [("H7", 10, .015, 0), ("H7", 40, .025, 0), ("g6", 40, -.009, -.025), ("g6", 10, -.005, -.014), ("P7", 20, -.014, -.035), ("JS7", 25, .0105, -.0105), ("k6", 50, .018, .002), ("H11", 100, .22, 0)])
def test_fit_limits(code, size, top, low):
    plus, minus = fits.limits(code, size)
    assert plus == pytest.approx(top) and -minus == pytest.approx(low)


def test_fits_follow_the_standards_own_pattern():
    """Width of every band is its grade, the same for holes and shafts, and grows with size."""
    width = lambda c: [round((a - b) * 1000, 3) for a, b in fits.TABLE[c]]
    assert width("H7") == width("G7") == width("K7") == width("N7") == width("P7") == width("JS7") == width("h7") == width("f7")
    assert width("H6") == width("g6") == width("h6") == width("k6") == width("m6") == width("n6") == width("p6")
    assert width("H8") == width("F8") and width("H9") == width("h9") and width("H11") == width("h11")
    assert all(len(v) == len(fits.TOPS) for v in fits.TABLE.values()) and all(width(c) == sorted(width(c)) for c in fits.TABLE)


def test_outside_the_checked_range_is_refused():
    for d in (2.5, 450):
        with pytest.raises(ValueError):
            fits.limits("H7", d)


def test_typed_tolerances_are_understood():
    assert fits.read("H7") == {"fit": "H7"} and fits.read("±0.05") == fits.read("0.05") == {"plus": .05, "minus": .05}
    assert fits.read("+0.1 −0.02") == {"plus": .1, "minus": .02} and fits.read("+0.02 / 0") == {"plus": .02, "minus": 0}
    assert fits.read("-0.01 -0.03") == {"plus": -.01, "minus": .03}
    for bad in ("", "tight", "1 2 3"):
        with pytest.raises(ValueError):
            fits.read(bad)


def test_a_fit_reaches_the_drawing_and_the_inspection_sheet(tmp_path):
    from firstoff.core import drawing
    pr = project(shapes.cut(shapes.box(60, 40, 10), shapes.cyl(5, 20, (30, 20, -5))))
    pr.set_fit("H1.diameter", "H7")
    assert drawing.Words(pr).size("H1.diameter") == "Ø10 H7 (+0.015 0)"
    inspection.make(pr, tmp_path / "i.xlsx")
    ws = load_workbook(tmp_path / "i.xlsx")["Inspection"]
    row = next(r for r in ws.iter_rows(min_row=inspection.TOP + 1) if r[0].value == "H1" and "iameter" in r[1].value)
    assert row[3].value == pytest.approx(.015) and row[4].value == 0


# ---------- estimates ----------
def test_springback_matches_the_formula_by_hand():
    # x = Ri Y / (E T). Choose Ri = 20, T = 1, Y = 250, E = 205 000: x = .0243902; Ri/Rf = 4x³ - 3x + 1 = .926888
    x = 20 * 250 / 205000
    rf = 20 / (4 * x ** 3 - 3 * x + 1)
    ri, ang = distort.springback(rf, 1, 90, 250, 205)
    assert ri == pytest.approx(20, abs=1e-9) and ang == pytest.approx(90 * (rf + .5) / 20.5)


def test_warm_part_and_bending_cutter_by_hand():
    assert distort.growth(100, 30, 23.6) == pytest.approx(.0236)
    assert distort.bending(10, 40, 100, 600) == pytest.approx(100 * 40 ** 3 / (3 * 600e3 * math.pi * 8 ** 4 / 64))


def test_mould_is_larger_by_the_shrinkage():
    s = shapes.solid(shapes.box(98, 49, 9.8))
    assert volume(distort.tool_size(s, 2)) == pytest.approx(100 * 50 * 10, rel=1e-9)


# ---------- questions ----------
def test_questions_disappear_once_answered():
    pr = project(shapes.cut(shapes.box(80, 50, 20), shapes.cyl(2.5, 30, (20, 25, -5)), shapes.cyl(5, 30, (55, 25, -5))))
    ids = [q.id for q in pr.questions()]
    assert "thread:H1" in ids and "fit:H2" in ids and "roughness" in ids and "datums" in ids
    for _ in range(12):
        q = next((q for q in pr.questions() if q.options), None)
        if q:
            audit.answer(pr, q.options[0][1])
    left = [q.id for q in pr.questions()]
    assert left == ["part_no"] and pr.threads["H1"] == "M6" and pr.tolerances["H2.diameter"]["fit"] == "H7" and len(pr.datums) == 3


def test_company_can_ask_its_own_question():
    pr = project(shapes.block())
    c = company.new("Works", "Student team or prototype shop")
    company.apply(c, pr)
    assert any(q.id == "subsystem" for q in pr.questions())
    pr.job["subsystem"] = "Steering"
    assert not any(q.id == "subsystem" for q in pr.questions())


# ---------- company ----------
def test_setup_round_trip_counts_versions_and_fills_limits(tmp_path):
    c = company.new("Sample Works")
    c["limits"] = {"milling": {"wall_min": "1.2"}}
    c["suppliers"] = [dict(name="Supplier One", process="milling", limits={"hole_min": "2"}, files={"drawing_dxf": True})]
    path = tmp_path / ("works" + company.ENDING)
    company.save(c, path, "SG", "first")
    company.save(c, path, "SG", "second")
    c = company.load(path)
    assert c["version"] == 2 and len(c["history"]) == 2
    pr = project(shapes.block())
    pr.parameters["corner_ratio"]["value"] = "1/4"                                  # typed for this job
    company.apply(c, pr, "Supplier One")
    assert pr.parameter("wall_min")[0] == 1.2 and "version 2" in pr.parameters["wall_min"]["source"]
    assert pr.parameter("hole_min")[0] == 2 and pr.files["drawing_dxf"] and pr.parameters["corner_ratio"]["value"] == "1/4"
    company.apply(c, pr)                                                             # back to no supplier
    assert pr.parameters["hole_min"]["value"] == "1.0"


def test_bad_setups_are_refused_in_words(tmp_path):
    (tmp_path / "x.firstoff-setup").write_text("{}")
    with pytest.raises(company.BadSetup):
        company.load(tmp_path / "x.firstoff-setup")
    for change in (dict(limits={"milling": {"nonsense": "1"}}), dict(tools=[dict(d=0, reach=5)]), dict(naming="{oops}"), dict(suppliers=[dict(name="x", process="magic")])):
        assert company.check({**company.new(), **change})
    assert company.file_name(dict(naming="{part}/{rev}:{what}"), "P?1", "A", "drawing") == "P-1-A-drawing"


def test_own_cutters_decide_what_is_reachable():
    pr = project(shapes.block())                                                     # pocket 12 deep, R4
    c = company.new()
    c["tools"] = [dict(d=6, reach=10), dict(d=10, reach=40)]
    company.apply(c, pr)
    k = next(k for k in pr.plan().cutters if k.feature == "P1")
    assert not k.ok and "None of your cutters" in k.text


# ---------- compare ----------
def test_changes_between_versions_are_named():
    a = Part("a", shapes.solid(shapes.cut(shapes.box(80, 50, 10), shapes.cyl(4, 20, (20, 25, -5)), shapes.cyl(4, 20, (60, 25, -5)))))
    b = Part("b", shapes.solid(shapes.cut(shapes.box(80, 50, 10), shapes.cyl(4.5, 20, (20, 25, -5)), shapes.cyl(4, 20, (62, 25, -5)))))
    d = compare.compare(a, b)
    words = " ".join(c.text for c in d.changes)
    assert "8 is now 9" in words and "60 is now 62" in words and not any(c.kind in ("gone", "new") for c in d.changes)
    assert d.removed - d.added == pytest.approx(math.pi * (4.5 ** 2 - 4 ** 2) * 10, abs=1e-4)
    assert compare.compare(a, Part("a", a.original)).same


# ---------- cost ----------
def test_cost_ranks_and_only_prices_with_a_rate():
    pr = project(shapes.block())
    d = cost.drivers(pr)
    assert d and [x.minutes for x in d] == sorted((x.minutes for x in d), reverse=True) and all(x.money is None for x in d)
    pr.parameters["rate"] = dict(label="", value="1200", unit="")
    assert cost.drivers(pr)[0].money == pytest.approx(cost.drivers(pr)[0].minutes * 20)


# ---------- folder and measured parts ----------
def test_folder_check_survives_a_damaged_file(tmp_path):
    step_io.save(shapes.block(), tmp_path / "good.step")
    step_io.save(shapes.sharp_pocket(), tmp_path / "pocket.step")
    (tmp_path / "broken.step").write_text("not a step file")
    rows = batch.run(tmp_path)
    assert [r.file for r in rows] == ["broken.step", "good.step", "pocket.step"]
    assert rows[0].error and rows[2].verdict == "DOES NOT COMPLY" and rows[2].fixable >= 1
    batch.save(rows, tmp_path / "list.xlsx")


def test_measured_parts_show_what_the_workshop_holds(tmp_path):
    pr = project(shapes.block())
    pr.job["quantity"] = "3"
    inspection.make(pr, tmp_path / "i.xlsx")
    wb = load_workbook(tmp_path / "i.xlsx")
    ws, n = wb["Inspection"], 0
    with pytest.raises(learn.NotFilled):
        learn.read(tmp_path / "i.xlsx")
    for r in range(inspection.TOP + 1, ws.max_row):
        if isinstance(ws.cell(r, 3).value, (int, float)) and ws.cell(r, 8).value == "mm":
            for k, e in enumerate((.01, .03, .05)):
                ws.cell(r, len(inspection.HEAD) + 1 + k, ws.cell(r, 3).value + e)
    wb.save(tmp_path / "i.xlsx")
    got = learn.read(tmp_path / "i.xlsx")
    s = learn.summary(got)
    assert s["enough"] and s["mean"] == pytest.approx(.03, abs=1e-4) and s["worst"] == pytest.approx(.05, abs=1e-4)
    assert got[0].process == "milling"
    assert learn.keep(got, tmp_path / "h.json") == len(got) and learn.keep(got, tmp_path / "h.json") == 0


# ---------- saving everything ----------
def test_everything_new_survives_saving_and_undo(tmp_path):
    step_io.save(shapes.sharp_pocket(), tmp_path / "p.step")
    pr = Project.from_step(tmp_path / "p.step")
    pr.set_process("milling")
    before = pr.settings()
    o = next(o for o in fixes.offers(pr) if o.kind == "corner_radius")
    pr.fix({**o.step, "r": 4.0})
    audit.answer(pr, ("datums", None, None))
    v = pr.part.volume
    pr.save(tmp_path / "j.firstoff")
    back = Project.open(tmp_path / "j.firstoff")
    assert back.part.volume == pytest.approx(v) and len(back.datums) == 3 and len(back.fixes) == 1
    pr.restore(before)
    assert not pr.fixes and pr.part.volume < v


def test_a_part_drawn_in_the_wrong_unit_can_be_put_right(tmp_path):
    step_io.save(shapes.solid(shapes.box(2, 1, .5)), tmp_path / "small.step")
    pr = Project.from_step(tmp_path / "small.step")
    pr.rescale(25.4)
    assert pr.part.length == pytest.approx(50.8)
    pr.set_process("milling")
    pr.save(tmp_path / "j.firstoff")
    assert Project.open(tmp_path / "j.firstoff").part.length == pytest.approx(50.8)


# ---------- moulding ----------
def test_straight_walls_are_found_and_given_draft():
    pr = project(shapes.box(60, 40, 20), "moulding", "ABS")
    assert pr.pull().draft == 0 and len(pr.pull().walls) == 4 and not pr.pull().stuck
    o = next(o for o in fixes.offers(pr) if o.kind == "draft")
    m = pr.fix({**o.step, "angle": 2.0})
    assert pr.pull().draft == pytest.approx(2, abs=1e-4)
    s = 2 * 20 * math.tan(math.radians(2))
    assert pr.part.volume == pytest.approx(20 / 6 * (60 * 40 + (60 - s) * (40 - s) + 4 * (60 - s / 2) * (40 - s / 2)), abs=1e-5)


def test_pocket_walls_open_towards_the_pull():
    pr = project(shapes.sharp_pocket(), "moulding", "ABS")
    o = next(o for o in fixes.offers(pr) if o.kind == "draft")
    pr.fix({**o.step, "angle": 1.0})
    assert pr.pull().draft == pytest.approx(1, abs=1e-4) and not pr.pull().stuck


def test_a_side_hole_is_an_undercut():
    pr = project(shapes.cut(shapes.box(60, 40, 20), shapes.cyl(3, 80, (-5, 20, 10), (1, 0, 0)), shapes.cyl(3, 60, (15, -5, 10), (0, 1, 0))), "moulding", "ABS")
    assert len(pr.pull().stuck) >= 1
    assert next(r for r in pr.evaluate().rules if r.rule.id == "undercuts").status == "ADVICE"


# ---------- papers ----------
def everything():
    pr = project(shapes.block())
    pr.job.update(part_no="SM-9", title="Test block", roughness="Ra 3.2", edges="Break all sharp edges 0.2 to 0.5 mm", quantity="4")
    audit.answer(pr, ("datums", None, None))
    holes = [h.id for h in pr.part.of("hole")][:2]
    pr.geometry = [dict(kind="flatness", value=.05, features=[], datums=[]), dict(kind="position", value=.1, features=holes, datums=["A", "B", "C"])]
    pr.revisions = [dict(rev="A", date="14 Dec 2026", text="First issue", by="SG"), dict(rev="B", date="15 Dec 2026", text="Holes larger", by="SG")]
    return pr


def test_drawing_shows_datums_frames_and_revisions_without_overlaps(tmp_path):
    from firstoff.core import drawing, exporters, sheet
    pr = everything()
    c = company.new("Sample Works")
    c["line"] = "Sample Works, Plot 1, Sample Road"
    from PIL import Image
    Image.new("RGBA", (600, 200), (200, 60, 10, 255)).save(tmp_path / "logo.png")
    company.set_logo(c, tmp_path / "logo.png")
    company.apply(c, pr)
    d = drawing.build(pr)
    words = [i.text for i in d.sheets[0].items if i.kind == "text"]
    for t in ("A", "B", "C", "Geometrical tolerances", "Ø0.1", "Revisions", "Holes larger"):
        assert t in [w for s in d.sheets for w in (i.text for i in s.items if i.kind == "text")], t
    assert "Made, Ra 3.2" in " ".join(words).replace("As made", "Made")
    assert all(ok for _, ok in exporters.make_pdf(pr, tmp_path / "d.pdf", d)) and all(ok for _, ok in exporters.make_drawing_dxf(pr, tmp_path / "d.dxf", d))


def test_setup_sheet_and_question_sheet_read_back(tmp_path):
    from firstoff.core import ask, setupsheet
    pr = everything()
    assert all(ok for _, ok in setupsheet.make(pr, tmp_path / "s.pdf")), setupsheet.make(pr, tmp_path / "s.pdf")
    assert all(ok for _, ok in ask.make(project(shapes.sharp_pocket()), tmp_path / "q.pdf"))
    assert all(ok for _, ok in setupsheet.make(project(shapes.shaft(), "turning"), tmp_path / "t.pdf"))


def test_release_writes_the_new_files(tmp_path):
    from firstoff.core import exporters
    pr = everything()
    rel = exporters.release(pr, tmp_path, ["step", "setup_pdf", "questions_pdf", "report_pdf", "drawing_pdf"])
    assert all(f.ok for f in rel.files), [(f.kind, f.problem, f.checks) for f in rel.files if not f.ok]
    pr.set_process("moulding")
    pr.parameters["shrinkage"]["value"] = "0.6"
    rel = exporters.release(pr, tmp_path, ["mould_step"])
    assert rel.files[0].ok


def test_what_was_left_as_drawn_is_named_in_the_report(tmp_path):
    import shapes as S
    from firstoff.core import exporters, pdfread, step_io, todo
    from firstoff.core.project import Project
    step_io.save(S.sharp_pocket(), tmp_path / "a.step", "a")
    p = Project.from_step(tmp_path / "a.step")
    p.set_process("milling")
    p.answers["left:" + next(i for i in todo.look(p).items if i.offers).result.rule.id] = "as drawn"
    r = exporters.release(p, tmp_path / "out", ["report_pdf"], draft=True)
    text = "".join(q.text for q in pdfread.read(next(f.path for f in r.files if "report" in f.kind)))
    assert " ".join(text.split()).count("Seen, and left as drawn.") == 1


def test_no_label_says_a_word_twice(tmp_path):
    import shapes as S
    from openpyxl import load_workbook

    from firstoff.core import inspection, step_io
    from firstoff.core.project import Project
    for n, shape in enumerate((S.block(), S.angle_bracket(), S.shaft(), S.slotted(), S.csk_plate())):
        step_io.save(shape, tmp_path / f"{n}.step", "a")
        p = Project.from_step(tmp_path / f"{n}.step")
        inspection.make(p, tmp_path / f"{n}.xlsx")
        ws = load_workbook(tmp_path / f"{n}.xlsx")["Inspection"]
        for row in range(inspection.TOP + 1, ws.max_row):
            t = str(ws.cell(row, 2).value or "").lower().split()
            assert not any(a == b for a, b in zip(t, t[1:])), t
