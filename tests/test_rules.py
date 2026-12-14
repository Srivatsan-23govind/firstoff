"""Rules, expressions, tolerances and verdicts."""
import math

import pytest
import shapes as S
from firstoff.core import expr, processes, rules, tolerances
from firstoff.core.part import Part
from firstoff.core.project import Project


@pytest.fixture(scope="module")
def plate():
    return Part("plate", S.plate())


@pytest.fixture(scope="module")
def block():
    return Part("block", S.block())


def run(part, rule, **names):
    pr = Project()
    pr.set_part(part)
    pr.parameters.update({k: {"value": v, "label": k} for k, v in names.items()})
    return rules.check(pr, rules.Rule(**{"id": "X", "title": "t", "scope": "part", "measure": "1", "op": ">=", "limit": "1", **rule}))


# ---------- expressions ----------
def test_expressions():
    names = {"thickness": 3.0, "ratio": 1.5}
    assert expr.value("ratio * thickness + 1", names) == 5.5
    assert expr.value("max(2, thickness) if thickness > 2 else 0", names) == 3.0
    assert expr.value("diameter == 8 or diameter == 10", {"diameter": 10.0}) is True


@pytest.mark.parametrize("bad", ["__import__('os')", "thickness.__class__", "(lambda: 1)()", "[1, 2]", "open('x')", "9 ** 9 ** 9", "thickness = 2", "1 +"])
def test_expressions_refuse_anything_that_is_not_arithmetic(bad):
    with pytest.raises(expr.BadExpression):
        expr.value(bad, {"thickness": 3.0})


def test_unknown_name_suggests_the_right_one():
    with pytest.raises(expr.BadExpression, match="thickness"):
        expr.value("thicknes * 2", {"thickness": 3.0})


# ---------- rules ----------
def test_pass_fail_and_advice(plate):
    r = run(plate, dict(scope="hole", measure="edge_distance", limit="2 * thickness"))          # 11 against 12
    assert r.status == "FAIL" and len(r.items) == 4
    assert r.items[0].measured == pytest.approx(11) and r.items[0].limit == pytest.approx(12) and r.items[0].margin == pytest.approx(-1)
    assert run(plate, dict(scope="hole", measure="edge_distance", limit="2 * thickness", severity="should")).status == "ADVICE"
    assert run(plate, dict(scope="hole", measure="edge_distance", limit="factor * thickness"), factor="1.5").status == "PASS"


def test_exactly_on_the_limit_passes(plate):
    assert run(plate, dict(scope="hole", measure="diameter", op=">=", limit="8")).status == "PASS"
    assert run(plate, dict(scope="hole", measure="diameter", op="<=", limit="8")).status == "PASS"
    assert run(plate, dict(scope="hole", measure="diameter", op="=", limit="8")).status == "PASS"
    assert run(plate, dict(scope="hole", measure="diameter", op="=", limit="8.02")).status == "FAIL"
    assert run(plate, dict(scope="hole", measure="diameter", op="between", limit="7", upper="8")).status == "PASS"


def test_where_narrows_the_rule(block):
    r = run(block, dict(scope="hole", where="not through", measure="depth / diameter", op="<=", limit="4"))
    assert len(r.items) == 1 and r.items[0].measured == pytest.approx(16 / 6)


def test_nothing_to_check_and_not_checked_are_not_passes(plate):
    assert run(plate, dict(scope="bend", measure="radius", limit="thickness")).status == "NONE"
    assert run(plate, dict(scope="hole", measure="bend_distance", limit="5")).status == "NONE"          # there is no bend to measure to
    r = run(Part("s", S.shaft()), dict(scope="part", measure="thickness", limit="1"))                   # a shaft has no thickness
    assert r.status == "OPEN" and "thickness" in r.items[0].why.lower()
    assert run(plate, dict(scope="hole", measure="diametre", limit="1")).status == "OPEN"


def test_counts_and_distances_between_named_features(plate):
    assert run(plate, dict(measure='count("hole", "diameter == 8")', op="=", limit="4")).status == "PASS"
    r = run(plate, dict(measure='distance("H1", "H4")', op="=", limit="sqrt(70**2 + 30**2)"))
    assert r.status == "PASS" and r.items[0].measured == pytest.approx(math.hypot(70, 30))
    assert run(plate, dict(measure="H1.diameter", op="=", limit="8")).status == "PASS"


def test_words_can_be_compared(plate):
    pr = Project()
    pr.set_part(plate)
    pr.set_material("Mild steel")
    r = rules.Rule(id="m", title="", scope="part", measure="material_group", op="is", limit='"steel"')
    assert rules.check(pr, r).status == "PASS"
    pr.set_material("Aluminium 5052-H32")
    assert rules.check(pr, r).status == "FAIL"


def test_things_geometry_cannot_show_stay_open_until_someone_signs(plate):
    pr = Project()
    pr.set_part(plate)
    r = rules.Rule(id="L", title="Supports 13 kN", kind="confirm")
    pr.rules = [r]
    assert rules.check(pr, r).status == "OPEN"
    pr.confirm("L", by="A. Person", evidence="Test report 4")
    assert rules.check(pr, r).status == "CONFIRMED"


def test_overall_verdict(plate):
    pr = Project()
    pr.set_part(plate)
    pr.process = None
    assert pr.evaluate().verdict == "NO RULES"
    good = rules.Rule(id="a", title="", scope="hole", measure="diameter", op=">=", limit="1")
    bad = rules.Rule(id="b", title="", scope="hole", measure="diameter", op=">=", limit="100")
    lost = rules.Rule(id="c", title="", scope="hole", measure="nonsense", op=">=", limit="1")
    pr.rules = [good]
    assert pr.evaluate().verdict == "COMPLIES"
    pr.rules = [good, lost]
    assert pr.evaluate().verdict == "NOT FULLY CHECKED"
    pr.rules = [good, lost, bad]
    assert pr.evaluate().verdict == "DOES NOT COMPLY"


# ---------- parameters ----------
def test_parameters_can_depend_on_each_other_but_not_in_a_circle(plate):
    r = dict(scope="part", measure="thickness", op=">=", limit="need")
    assert run(plate, r, need="base * 2", base="3").status == "PASS"
    out = run(plate, r, need="base * 2", base="need / 2")
    assert out.status == "OPEN" and "circle" in out.items[0].why


# ---------- dimensions against what was asked for ----------
def test_dimension_targets(plate):
    pr = Project()
    pr.set_part(plate)
    pr.targets["H1.diameter"] = {"nominal": 8.0, "plus": .1, "minus": .1}
    pr.targets["part.length"] = {"nominal": 99.5, "plus": .2, "minus": .2}
    pr.targets["H9.diameter"] = {"nominal": 8.0, "plus": .1, "minus": .1}
    got = {t.key: t.status for t in pr.evaluate().dimensions}
    assert got == {"H1.diameter": "PASS", "part.length": "FAIL", "H9.diameter": "OPEN"}
    assert pr.evaluate().verdict == "DOES NOT COMPLY"


# ---------- ISO 2768-1, values as printed on amesweb.info and wevolver.com ----------
@pytest.mark.parametrize("size,grade,want", [(3, "f", .05), (6, "m", .1), (6.001, "m", .2), (30, "c", .5), (120, "m", .3), (400, "f", .2), (401, "m", .8),
                                             (1500, "c", 3), (3000, "m", 2), (3000, "f", None), (2, "v", None), (100, "v", 1.5)])
def test_linear(size, grade, want):
    assert tolerances.linear(size, grade) == want


def test_radius_and_angle():
    assert [tolerances.radius(r, "m") for r in (3, 5, 20)] == [.2, .5, 1]
    assert tolerances.angle(45, "m") == pytest.approx(.5) and tolerances.angle(8, "c") == pytest.approx(1.5)


# ---------- processes ----------
def test_every_process_and_rule_set_loads_and_runs(plate, block):
    assert set(processes.all()) >= {"laser", "sheet", "milling", "turning", "printing", "custom"}
    for pid, p in processes.all().items():
        for part in (plate, block, Part("b", S.angle_bracket()), Part("s", S.shaft())):
            pr = Project()
            pr.set_part(part)
            pr.set_process(pid)
            for r in pr.evaluate().rules:
                assert not any("not a name" in i.why or "cannot be read" in i.why for i in r.items), (pid, r.rule.id, [i.why for i in r.items])
        assert all(q.source for q in p.rules), f"{pid}: every limit names its source"
    for rs in rules.library():
        assert rs["rules"] and all(r.source for r in rs["rules"])


def test_advice_matches_the_geometry(plate, block):
    best = lambda part: processes.suggest(part)[0][0]
    assert best(plate) == "laser"
    assert best(block) == "milling"
    assert best(Part("b", S.angle_bracket())) == "sheet"
    assert best(Part("s", S.shaft())) == "turning"


def test_a_countersink_is_flagged_for_laser_cutting(block):
    pr = Project()
    pr.set_part(Part("c", S.solid(S.cut(S.box(60, 40, 6), S.cyl(2.75, 20, (20, 20, -5)), S.cone(2.75, 8.75, 6, (20, 20, 3))))))
    pr.set_process("laser")
    assert any(r.status in ("FAIL", "ADVICE") and r.rule.id == "second_operations" for r in pr.evaluate().rules)


# ---------- saving ----------
def test_save_and_open_again(tmp_path, plate):
    from firstoff.core import step_io
    step_io.save(plate.original, tmp_path / "plate.step")
    pr = Project.from_step(tmp_path / "plate.step")
    pr.set_process("laser")
    pr.parameters["my_gap"] = {"value": "2 * thickness", "label": "Gap"}
    pr.rules.append(rules.Rule(id="u1", title="Gap", scope="hole", measure="edge_distance", limit="my_gap"))
    pr.targets["H1.diameter"] = {"nominal": 8.0, "plus": .1, "minus": .1}
    pr.save(tmp_path / "job.firstoff")
    again = Project.open(tmp_path / "job.firstoff")
    a, b = pr.evaluate(), again.evaluate()
    assert a.verdict == b.verdict == "DOES NOT COMPLY"
    assert [(r.rule.id, r.status) for r in a.rules] == [(r.rule.id, r.status) for r in b.rules]
