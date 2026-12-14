"""Drives the real window, without showing it, the way a person would: by clicking what is written on it."""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
import shapes as S
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QMessageBox, QWidget

from firstoff.core import company, learn, rules, step_io
from firstoff.ui import folderview, ruleeditor, setupview, stage_check, stage_drawing, stage_files, stage_making, stage_part, theme, widgets, window


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    return a


@pytest.fixture
def w(app, tmp_path, monkeypatch):
    monkeypatch.setattr(window.Memory, "file", tmp_path / "settings.json")
    monkeypatch.setattr(window, "USER", tmp_path / "user")
    faults = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: faults.append(a))
    win = window.Window()
    win.memory["out"] = str(tmp_path)

    def wait(until=lambda: True, most=40):
        end, calm = time.time() + most, 0
        while time.time() < end and calm < 8:
            app.processEvents()
            time.sleep(.004)
            busy = win.work.live or win.draw_timer.isActive() or win.render_timer.isActive() or win.viewer.fly.state() == win.viewer.fly.State.Running
            calm = 0 if busy or not until() else calm + 1
        assert calm, "the window did not finish in time"
        assert not faults, faults

    def buttons():
        return [b for part in (win.column.page.body, win.column.page.foot) for b in part.findChildren(QAbstractButton)]

    def press(text):
        hits = [b for b in buttons() if (b.title if isinstance(b, widgets.Entry) else b.text()) == text]
        assert hits, f"{text!r} is not on the page. There is: {win.column.page.shown}"
        assert hits[0].isEnabled(), f"{text!r} is switched off"
        hits[0].click()
        wait()

    def fill(name, text):
        f = next(f for f in win.column.page.body.findChildren(widgets.Field) if f.accessibleName() == name)
        f.setText(text)
        f.finished()
        wait()
    win.wait, win.press, win.type, win.text = wait, press, fill, lambda: "\n".join(win.column.page.shown)
    win.show()
    win.resize(1400, 880)
    wait()
    yield win
    win.saved = True
    win.close()
    win.work.pool.waitForDone(20000)
    assert not faults, faults
    win.deleteLater()


def show(w, tmp_path, shape, name="part", process=None, material=None):
    w.saved, p = True, tmp_path / f"{name}.step"
    step_io.save(shape, p, name)
    w.open_path(p)
    w.wait(lambda: w.pr and w.pr.step == str(p))
    if process:
        w.set_process(process)
    if material:
        w.change(lambda q: q.set_material(material))
    w.wait()
    return p


def settle(w, most=40):
    """Answer everything the way a person in a hurry would, only through what is on the screen."""
    for _ in range(most):
        w.go("check")
        w.wait()
        items = [i for i in w.found.items if i.must]
        if not items:
            return
        i = items[0]
        w.open(stage_check.item, i.id)
        w.wait()
        if i.kind == "limit":
            for k in i.limits:
                w.type(w.pr.parameters[k]["label"], "5000")
        elif i.kind == "rule":
            w.press("Make the change on a copy" if i.offers and i.offers[0].choices else "Leave it as drawn")
        elif i.kind == "sign":
            w.type("Signed by", "Asha")
            w.press("Sign")
        else:
            q = i.questions[0]
            if q.id == "material":
                w.change(lambda p: p.set_material("Mild steel"))
            elif q.id == "datums":
                w.press("Use these")
            elif q.options:
                w.press(q.options[0][0])
            elif q.id == "k_factor":
                w.press([t[1:-1] for t in w.column.page.shown if t.startswith("(Keep")][0])
            else:
                f = next(f for f in w.column.page.body.findChildren(widgets.Field))
                f.setText("7")
                w.press("Use this")
        w.wait()
    raise AssertionError(f"still left: {[i.id for i in w.found.items]}")


def test_from_a_dropped_file_to_released_files(w, tmp_path):
    """The whole job with a sharp pocket in it, through the buttons only."""
    show(w, tmp_path, S.sharp_pocket(), "Pocket block")
    assert w.stage == "part" and "How will it be made?" in w.text()
    w.press("CNC milling")
    assert w.pr.process == "milling" and "Pocket block" in w.text()
    w.press(next(t[1:-1] for t in w.column.page.shown if "to settle]" in t))
    assert w.stage == "check"
    settle(w)
    assert w.pr.fixes and not w.found.must and "Nothing left" in w.text() or w.found.items
    for s in ("making", "drawing"):
        w.go(s)
        w.wait(lambda: s != "drawing" or w.drawing)
    w.go("files")
    w.wait()
    assert "Ready to make" in w.text()
    w.press("Release the files")
    w.wait(lambda: w.release_made)
    assert w.release_made.state == "release" and all(f.ok for f in w.release_made.files), [(f.kind, f.problem, f.checks) for f in w.release_made.files if not f.ok]
    assert "All of them match" in w.text()


def test_a_repair_is_shown_before_it_is_kept(w, tmp_path):
    show(w, tmp_path, S.sharp_pocket(), process="milling", material="Mild steel")
    rule = next(i for i in w.found.items if i.offers)
    before = w.pr.part
    w.go("check")
    w.open(stage_check.item, rule.id)
    w.wait()
    assert w.trial["state"] == "ready" and w.viewer.part is w.trial["pr"].part and w.pr.part is before          # on show, not kept
    w.go("part")
    w.wait()
    assert w.trial is None and w.viewer.part is before and not w.pr.fixes                                        # walking away drops it
    w.go("check")
    w.open(stage_check.item, rule.id)
    w.wait()
    w.press("Make the change on a copy")
    assert len(w.pr.fixes) == 1 and not w.pr.part.of("sharp_corner") and w.viewer.part is w.pr.part
    w.undo()
    w.wait()
    assert not w.pr.fixes and len(w.pr.part.of("sharp_corner")) == 4 and w.viewer.part is w.pr.part
    w.redo()
    w.wait()
    assert len(w.pr.fixes) == 1 and not w.pr.part.of("sharp_corner")


def test_left_as_drawn_needs_a_name(w, tmp_path):
    show(w, tmp_path, S.sharp_pocket(), process="milling", material="Mild steel")
    rule = next(i for i in w.found.items if i.offers)
    w.go("check")
    w.open(stage_check.item, rule.id)
    w.wait()
    w.press("Leave it as drawn")
    settle(w)
    w.go("files")
    w.wait()
    assert "Ready, with exceptions" in w.text()
    w.press("Release with a name on it")
    w.press("Release the files")
    assert w.release_made is None                                                                               # no name, no release
    w.type("Who answers for it", "Asha")
    w.type("Reason", "The mating part clears it")
    w.press("Release the files")
    w.wait(lambda: w.release_made)
    assert w.release_made.state == "concession"


def test_undo_goes_back_exactly(w, tmp_path):
    show(w, tmp_path, S.block(), process="milling")
    start = w.pr.settings()
    w.change(lambda p: p.job.update(title="Other"))
    w.change(lambda p: setattr(p, "grade", "f"))
    w.undo()
    w.undo()
    assert w.pr.settings() == start
    w.redo()
    assert w.pr.job["title"] == "Other"


def test_a_tolerance_is_typed_as_people_write_it(w, tmp_path):
    show(w, tmp_path, S.block(), process="milling")
    h = w.pr.part.of("hole")[0]
    w.go("drawing")
    w.wait(lambda: w.drawing)
    w.sheet_clicked(f"{h.id}.diameter")
    w.wait()
    w.type("Tolerance", "H7")
    assert w.pr.tolerances[f"{h.id}.diameter"]["fit"] == "H7"
    w.type("Tolerance", "+0.1 -0.02")
    t = w.pr.tolerances[f"{h.id}.diameter"]
    assert (t["plus"], t["minus"]) == (.1, .02) and "fit" not in t
    w.type("Tolerance", "nonsense")
    assert w.pr.tolerances[f"{h.id}.diameter"] == t
    w.press("Use the general tolerance")
    assert not w.pr.tolerances


def test_a_check_of_your_own(w, tmp_path):
    show(w, tmp_path, S.block(), process="milling")
    n = len(w.pr.rules)
    e = ruleeditor.RuleEditor(w)
    assert not e.save.isEnabled()
    e.title.setText("Holes are at least 4 mm")
    e.limit.setText("4")
    assert e.save.isEnabled() and ("passes" in e.result.words or "does not pass" in e.result.words)
    e.finish()
    w.wait()
    assert len(w.pr.rules) == n + 1 and w.pr.rules[-1].id == "holes_are_at_least_4_mm"
    w.go("check")
    w.open(stage_check.every)
    w.wait()
    assert "Holes are at least 4 mm" in w.text()


def test_job_comes_back_as_it_was_saved(w, tmp_path, monkeypatch):
    show(w, tmp_path, S.sharp_pocket(), process="milling", material="Mild steel")
    rule = next(i for i in w.found.items if i.offers)
    w.open(stage_check.item, rule.id)
    w.wait()
    w.keep_trial()
    w.wait()
    w.change(lambda p: p.job.update(part_no="SM-7"))
    w.wait()
    settings, shape = w.pr.settings(), w.pr.part.volume
    f = tmp_path / "job.firstoff"
    w.pr.file = str(f)
    assert w.save()
    w.pr = None
    w.open_path(f)
    w.wait(lambda: w.pr)
    assert w.pr.settings() == settings and w.pr.part.volume == pytest.approx(shape, abs=1e-6) and w.saved


def test_cad_saved_again_is_measured_again(w, tmp_path):
    p = show(w, tmp_path, S.box(40, 30, 10), process="milling")
    w.change(lambda q: q.job.update(part_no="SM-8"))
    w.wait()
    time.sleep(.05)
    step_io.save(S.box(40, 30, 12), p, "part")
    w.reload(True)
    w.wait(lambda: w.pr.part.height == pytest.approx(12))
    assert w.pr.job["part_no"] == "SM-8" and "change" in w.text()
    w.press("Write this into the revision table")
    assert [r["rev"] for r in w.pr.revisions] == ["A", "B"] and w.pr.job["revision"] == "B"


def test_a_broken_file_leaves_the_part_alone(w, tmp_path):
    show(w, tmp_path, S.block())
    part = w.pr.part
    bad = tmp_path / "bad.step"
    bad.write_text("not a part")
    w.open_path(bad)
    w.wait()
    assert w.pr.part is part and w.toast.isVisible()


def test_measure_between_two_faces(w, tmp_path):
    show(w, tmp_path, S.box(40, 30, 10), process="milling")
    top, bottom = (next(f.i for f in w.pr.part.faces if f.n is not None and f.n[2] * s > .9) for s in (1, -1))
    w.toggle_measure()
    w.face_picked(top, None)
    w.face_picked(bottom, None)
    assert "10 mm apart, parallel" in w.viewer.note and w.viewer.lines
    w.toggle_measure()
    w.wait()
    assert not w.viewer.lines and not w.viewer.note


def test_clicking_the_part_finds_the_feature(w, tmp_path):
    """A real click at the place on the screen where the hole is."""
    show(w, tmp_path, S.box(60, 40, 10), process="milling")
    v = w.viewer
    v.view("top", fly=False)
    at = v.to_screen((0, 0, 10) if v.hi[0] < 40 else (30, 20, 10))
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(at.x()), round(at.y())))
    face, point = v.hit(at)
    assert w.pr.part.faces[face].n[2] == pytest.approx(1, abs=1e-6)


def test_set_ups_show_the_jaws_outside_the_part(w, tmp_path):
    show(w, tmp_path, S.block(), process="milling", material="Mild steel")
    w.go("making")
    w.wait()
    for s in w.found.plan.setups:
        w.open(stage_making.setup, s.n)
        w.wait()
        assert s.title in w.text()
        for a, b, _ in stage_making.blocks(w, s):
            lo, hi = [min(x, y) for x, y in zip(a, b)], [max(x, y) for x, y in zip(a, b)]
            inside = [min(h, ph) - max(l, pl) for l, h, pl, ph in zip(lo, hi, w.pr.part.lo, w.pr.part.hi)]
            if s.grip.kind == "vice":
                assert min(inside) < 1e-6 or s.grip.gap < min(w.pr.part.length, w.pr.part.width, w.pr.part.height) - 1e-6
    w.go("part")
    w.wait()
    assert not w.viewer.blocks


def test_every_page_opens_for_every_kind_of_part(w, tmp_path):
    for name, shape, pid in (("a", S.angle_bracket(), "sheet"), ("b", S.plate(), "laser"), ("c", S.shaft(), "turning"), ("d", S.block(), "moulding"), ("e", S.block(), "printing"), ("f", S.block(), "custom")):
        show(w, tmp_path, shape, name, pid, "Mild steel")
        first = w.pr.part.features[0].id
        for stage, pages in (("part", [(stage_part.ways,), (stage_part.measured,), (stage_part.mended,), (stage_part.wall,)]),
                             ("check", [(stage_check.every,), (stage_check.limits,), (stage_check.feature, first), *[(stage_check.item, i.id) for i in w.found.items], *[(stage_check.one_check, r.rule.id) for r in w.found.ev.rules]]),
                             ("making", [(stage_making.expect,), (stage_making.time_,), (stage_making.measure_from,)]),
                             ("drawing", [(stage_drawing.sizes,), (stage_drawing.geometry,), (stage_drawing.notes,), (stage_drawing.revisions,), (stage_drawing.layout,), (stage_drawing.size, w.pr.characteristics()[0].key)]),
                             ("files", [(stage_files.choose,), (stage_files.concession,)])):
            w.go(stage)
            w.wait(lambda: stage != "drawing" or w.drawing)
            for page in pages:
                w.go(stage)
                w.open(*page)
                w.wait()
                assert w.column.page.shown, page


def test_nothing_on_a_page_is_wider_than_the_page(w, tmp_path):
    """No control hangs over the edge and no two overlap, at the smallest size."""
    show(w, tmp_path, S.sharp_pocket(), process="milling")
    w.resize(1120, 680)
    for stage, pages in (("part", [(stage_part.root,), (stage_part.measured,)]), ("check", [(stage_check.root,), (stage_check.limits,), *[(stage_check.item, i.id) for i in w.found.items]]), ("drawing", [(stage_drawing.root,), (stage_drawing.layout,), (stage_drawing.sizes,)]),
                         ("files", [(stage_files.root,), (stage_files.choose,)])):
        w.go(stage)
        w.wait(lambda: stage != "drawing" or w.drawing)
        for fn, *a in pages:
            w.swap(fn, *a)
            w.wait()
            for part in (w.column.page.body, w.column.page.foot):
                for x in part.findChildren(QWidget):
                    if x.isVisible() and x.parentWidget() is part:
                        assert x.x() + x.width() <= widgets.WIDE + 1, (fn.__name__, x, x.accessibleName())
            tops = sorted((x.y(), x.y() + x.height()) for x in w.column.page.body.children() if isinstance(x, QWidget) and x.isVisible())
            assert all(a[1] <= b[0] for a, b in zip(tops, tops[1:])), fn.__name__


def test_both_themes_keep_the_part_and_the_page(w, tmp_path):
    show(w, tmp_path, S.block(), process="milling")
    w.go("check")
    w.wait()
    part, shown = w.viewer.part, w.text()
    w.switch_theme()
    w.wait()
    assert theme.dark() and w.viewer.part is part and w.text() == shown
    w.switch_theme()
    w.wait()
    assert not theme.dark()


def test_the_company_setup_reaches_the_part(w, tmp_path, monkeypatch):
    show(w, tmp_path, S.block(), process="milling", material="Mild steel")
    s = setupview.SetupView(w)
    for k, _ in setupview.PARTS:
        s.show_part(k)
    s.put("name", "Example works")
    s.c["limits"]["milling"] = {"cutter_min": "4"}
    s.c["fields"].append(dict(id="heat", label="Heat treatment", required=True, choices=["None", "Hardened"]))
    s.c["suppliers"].append(dict(name="Fine shop", process="milling", limits={"cutter_min": "2"}, files={}))
    s.keep()
    w.wait()
    assert company.load(w.setup_path())["version"] == 1 and w.pr.parameters["cutter_min"]["value"] == "4"
    assert any(f["id"] == "heat" for f in w.pr.fields)
    w.change(lambda q: company.apply(w.setup, q, "Fine shop"))
    w.wait()
    assert w.pr.parameters["cutter_min"]["value"] == "2" and w.pr.supplier == "Fine shop"


def test_a_release_that_needs_approval(w, tmp_path):
    show(w, tmp_path, S.box(40, 30, 10), process="milling", material="Mild steel")
    w.setup["needs_approval"], w.setup["approvers"] = True, []
    w.change(lambda q: company.apply(w.setup, q))
    settle(w)
    w.go("files")
    w.wait()
    assert "[Make drafts]" in w.text() and "[Release the files]" not in w.text()
    w.type("Approved by", "Asha")
    assert w.pr.approval["by"] == "Asha" and "[Release the files]" in w.text()
    w.change(lambda q: q.job.update(title="Changed afterwards"))
    w.wait()
    assert not w.pr.approval and "[Release the files]" not in w.text()                                          # approval was for what it was then


def test_a_folder_is_checked_in_one_go(w, tmp_path):
    d = tmp_path / "parts"
    d.mkdir()
    step_io.save(S.box(40, 30, 10), d / "one.step", "one")
    step_io.save(S.sharp_pocket(), d / "two.step", "two")
    (d / "three.step").write_text("broken")
    f = folderview.FolderView(w)
    f.folder = d
    f.build()
    f.start()
    w.wait(lambda: f.rows)
    assert len(f.rows) == 3 and any(r.error for r in f.rows) and "ready" in " ".join(f.shown)


def test_the_shape_on_show_always_belongs_to_the_job(w, tmp_path):
    """Changes made quickly one after another end in the last one, checked."""
    show(w, tmp_path, S.block(), process="milling")
    for n in range(12):
        w.change(lambda q: q.job.update(quantity=str(n + 1)))
    w.wait()
    assert w.pr.job["quantity"] == "12" and w.viewer.part is w.pr.part and w.found.ev


def test_learning_from_a_filled_in_sheet(w, tmp_path, monkeypatch):
    from openpyxl import load_workbook

    from firstoff.core import inspection
    show(w, tmp_path, S.block(), process="milling", material="Aluminium 6061-T6")
    f = tmp_path / "sheet.xlsx"
    inspection.make(w.pr, f)
    wb = load_workbook(f)
    ws = wb["Inspection"]
    ws["B5"] = 30                                       # the part is warm, so every length reads a little large
    for r in range(inspection.TOP + 1, ws.max_row):
        if isinstance(ws.cell(r, 3).value, (int, float)):
            grow = 1 + 23.6e-6 * 10 if ws.cell(r, 8).value == "mm" else 1
            ws.cell(r, len(inspection.HEAD) + 1, ws.cell(r, 3).value * grow + .02)
    wb.save(f)
    got = learn.read(f)
    for g in got:
        if g.unit == "mm":
            assert g.readings[0] - g.size == pytest.approx(.02, abs=1e-4), g.what                              # the warmth has been taken out again
    monkeypatch.setattr(window.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(f), "")))
    w.read_results()
    w.wait()
    assert "readings from the workshop" in w.text()


def test_closing_asks_before_anything_is_lost(w, tmp_path, monkeypatch):
    show(w, tmp_path, S.block(), process="milling")
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: asked.append(self.text()))
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: None)
    assert not w.may_leave() and asked


def test_a_way_that_does_not_suit_can_still_be_chosen(w, tmp_path):
    show(w, tmp_path, S.block(), "Odd block")
    assert "[CNC turning]" not in w.text() and "Does not suit it" not in w.text()
    w.press(next(t.strip("[]()") for t in w.column.page.shown if "more ways" in t))
    w.press("CNC turning")
    assert w.pr.process == "turning" and "Made by" in w.text() and "How will it be made?" not in w.text()


def test_a_file_with_several_parts_says_so_first(w, tmp_path):
    from OCP.BRep import BRep_Builder
    from OCP.STEPControl import STEPControl_StepModelType, STEPControl_Writer
    from OCP.TopoDS import TopoDS_Compound
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for s in (S.box(40, 30, 10), S.box(20, 20, 30, (60, 0, 0))):
        b.Add(c, s)
    out = STEPControl_Writer()
    out.Transfer(c, STEPControl_StepModelType.STEPControl_AsIs)
    out.Write(str(tmp_path / "two.step"))
    w.open_path(tmp_path / "two.step")
    w.wait(lambda: w.pr)
    assert "One of 2 in this file" in w.text() and [n for n, _ in w.pr.bodies] == ["two (1)", "two (2)"]
    w.choose_body("two (2)")
    w.wait(lambda: w.pr.body == "two (2)")
    assert w.pr.part.volume == pytest.approx(12000)


def test_each_way_out_of_a_tolerance_that_is_too_close(w, tmp_path):
    show(w, tmp_path, S.block(), process="milling", material="Aluminium 6061-T6")
    key = next(f"{f.id}.diameter" for f in w.pr.part.of("hole") if f.v["diameter"] > 3)
    for pick, check in (("Use H", lambda t: t["fit"][0] == "H" and t["fit"] != "H7"), ("Open it to", lambda t: t["plus"] == t["minus"] == .02 and "fit" not in t), ("Keep it, and finish by", lambda t: t["fit"] == "H7")):
        w.change(lambda q: q.set_fit(key, "H7"))
        w.wait()
        i = next(i for i in w.found.items if i.kind == "tight")
        w.go("check")
        w.open(stage_check.item, i.id)
        w.wait()
        w.press(next(t[1:-1] for t in w.column.page.shown if t.startswith(f"[{pick}")))
        assert check(w.pr.tolerances[key]) and not [x for x in w.found.items if x.kind == "tight"]


# ---------- finding the way ----------
def test_the_first_start_offers_the_tour_and_only_the_first(app, w, tmp_path):
    assert "[Show me around]" in w.text()
    w.press("Skip it")
    assert "[Choose a file]" in w.text() and w.memory["greet"] == "never"
    again = window.Window()
    assert again.memory["greet"] == "never"
    again.memory.keep(greet="always")                   # someone who wants it every time
    third = window.Window()
    third.show()
    for _ in range(40):
        app.processEvents()
        time.sleep(.005)
    assert "[Show me around]" in third.column.page.shown
    for x in (again, third):
        x.work.pool.waitForDone(20000)
        x.close()


def tour_step(w):
    """Wait until the light has settled on this step's target."""
    end = time.time() + 20
    while time.time() < end:
        QApplication.instance().processEvents()
        time.sleep(.005)
        t = w.tour
        if t and not t.busy() and t.slide.state() != t.slide.State.Running and t.was == t.target() and (not t.step or t.hole is not None):
            return t
    raise AssertionError("the tour did not settle")


def test_the_tour_can_be_done_by_hand(w):
    """Each step lights the thing it talks about, lets only that be pressed, and goes on when it has been pressed."""
    from firstoff.ui import tour
    w.resize(1255, 690)
    w.press("Show me around")
    w.wait(lambda: w.tour)
    for n, s in enumerate(tour.STEPS):
        t = tour_step(w)
        assert t.n == n, s.title
        assert not t.hole.intersects(t.card.geometry()), s.title
        under = w.childAt(t.hole.center())
        assert under is not t and not t.isAncestorOf(under), f"{s.title}: the lit place cannot be pressed"
        dark = QPoint(t.hole.right() + 30, t.hole.bottom() + 30) if n == 2 else None
        assert dark is None or w.childAt(dark) is t
        if s.done is None:
            t.main.click()
        elif s.title == "Then what it is made of":
            w.change(lambda q: q.set_material("Aluminium 6061-T6"))
        else:
            b = under if isinstance(under, QAbstractButton) else next(x for x in (under.parent(), under) if isinstance(x, QAbstractButton))
            end = time.time() + 20
            while not b.isEnabled() and time.time() < end:
                QApplication.instance().processEvents()
            QTest.mouseClick(b, Qt.MouseButton.LeftButton)
    t = tour_step(w)
    assert t.n == len(tour.STEPS) and len(w.pr.fixes) == 1
    t.finish(False)
    w.wait()
    assert w.tour is None and w.saved and w.memory["greet"] == "never" and not w.memory["recent"]


def test_the_tour_does_every_step_by_itself_and_can_be_left(w):
    from firstoff.ui import tour
    w.start_tour()
    w.wait(lambda: w.tour)
    for n in range(len(tour.STEPS)):
        assert tour_step(w).n == n
        end = time.time() + 20
        while not w.tour.main.isEnabled() and time.time() < end:
            QApplication.instance().processEvents()
        w.tour.main.click()
        while w.tour.n == n and time.time() < end:
            QApplication.instance().processEvents()
    tour_step(w)
    w.back()                                            # Esc leaves it at any point
    w.wait()
    assert w.tour is None


def test_everything_that_can_be_pressed_says_what_it_does(w):
    """A person who does not know the program can point at anything and read what will happen."""
    missing = set()

    def look():
        w.wait()
        for part in (w.column.page.body, w.column.page.foot):
            for x in part.findChildren(QWidget):
                if isinstance(x, (QAbstractButton, widgets.Field, widgets.Long, widgets.Pick)) and not (isinstance(x, widgets.Entry) and not x.live) and not x.property("says"):
                    missing.add((w.pages[-1][0].__name__, x.text() if hasattr(x, "text") else x.accessibleName()))
        assert w.foot.text(), w.pages[-1][0].__name__
    look()
    for name, process in (("Sample motor mount, milled", "milling"), ("Sample bracket, bent sheet", "sheet"), ("Sample plate, laser cut", "laser")):
        w.saved = True
        w.open_path(rules.DATA / "samples" / f"{name}.step")
        w.wait(lambda: w.pr and name in w.pr.step)
        look()
        w.set_process(process)
        for s in window.STAGES:
            w.go(s)
            look()
        for s, fns in (("part", (stage_part.ways, stage_part.measured, stage_part.mended)), ("check", (stage_check.every, stage_check.limits)), ("making", (stage_making.expect, stage_making.time_, stage_making.measure_from)),
                       ("drawing", (stage_drawing.sizes, stage_drawing.geometry, stage_drawing.notes, stage_drawing.revisions, stage_drawing.layout)), ("files", (stage_files.choose, stage_files.concession))):
            for fn in fns:
                w.go(s)
                w.open(fn)
                look()
        for i in list(w.found.items):
            w.go("check")
            w.open(stage_check.item, i.id)
            look()
        for r in w.found.ev.rules[:8]:
            w.go("check")
            w.open(stage_check.one_check, r.rule.id)
            look()
        for c in w.pr.characteristics()[:6]:
            w.go("drawing")
            w.open(stage_drawing.size, c.key)
            look()
    w.go("files")
    w.release(draft=True)
    w.wait(lambda: w.release_made)
    look()
    assert not missing, sorted(missing)
    for x in (w.file_word, w.company_word, w.find_word, w.help_word, *w.stage_words.values(), *w.tools.values()):
        assert x.property("says"), x.text()


def test_pointing_at_a_button_explains_it_along_the_foot(app, w, tmp_path):
    show(w, tmp_path, S.block(), process="milling")
    w.go("files")
    w.wait()
    from PySide6.QtCore import QEvent
    before = w.foot.text()
    b = next(b for b in w.column.page.foot.findChildren(QAbstractButton) if b.text() == "Make drafts")
    app.sendEvent(b, QEvent(QEvent.Type.Enter))
    assert "Draft on every page" in w.foot.text()
    app.sendEvent(b, QEvent(QEvent.Type.Leave))
    assert w.foot.text() == before


@pytest.mark.parametrize("asked, first", [("bearing", "tolerance"), ("how do I tap a hole", "thread"), ("threed", "thread"), ("solidworks", "types"), ("is it strong", "strong"), ("price", "cost"), ("datum", "datums"),
                                          ("I made a mistake", "undo"), ("change material", "material"), ("warping", "warp"), ("what does orange mean", "orange"), ("logo", "logo"), ("who is it sent to", "private"), ("inches", "inches")])
def test_plain_words_find_the_right_answer(asked, first):
    from firstoff.ui import guide
    assert guide.search(asked)[0].id == first


def test_every_answer_leads_somewhere(w, tmp_path, monkeypatch):
    """Press the button of every answer. None may fail, with a part open or without one."""
    from PySide6.QtWidgets import QDialog, QFileDialog
    from firstoff.ui import guide
    opened = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    monkeypatch.setattr(QDialog, "exec", lambda self: opened.append(type(self).__name__))
    monkeypatch.setattr(w, "open_outside", lambda p: opened.append(p))
    for have in (False, True):
        if have:
            show(w, tmp_path, S.block(), process="milling", material="Mild steel")
        for t in guide.TOPICS:
            if t.act and guide.ready(t, w) and t.id not in ("tour", "sample", "dark"):
                t.act(w)
                w.wait()
    assert {"SetupView", "FolderView"} <= set(opened)
    f = guide.Finder(w, "h1")
    f.first()
    f.after(w)
    w.wait()
    assert w.pages[-1][0] is stage_check.feature
