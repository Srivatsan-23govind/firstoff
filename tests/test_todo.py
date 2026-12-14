"""The list of things left to settle: nothing that matters is missing, nothing is asked twice."""
import pytest
import shapes as S

from firstoff.core import exporters, todo
from firstoff.core.project import Project


def job(shape, process, material="Mild steel"):
    p = Project.from_shape(shape, "part") if hasattr(Project, "from_shape") else None
    if p is None:
        import tempfile
        from pathlib import Path

        from firstoff.core import step_io
        f = Path(tempfile.mkdtemp()) / "part.step"
        step_io.save(shape, f, "part")
        p = Project.from_step(f)
    p.set_process(process)
    if material:
        p.set_material(material)
    return p


def kinds(f):
    return [i.kind for i in f.items]


def test_every_open_or_failed_check_is_on_the_list():
    for shape, process in ((S.sharp_pocket(), "milling"), (S.block(), "milling"), (S.angle_bracket(), "sheet"), (S.plate(), "laser"), (S.block(), "moulding"), (S.shaft(), "turning")):
        for material in ("Mild steel", None):
            f = todo.look(job(shape, process, material))
            listed = {r.rule.id for i in f.items for r in (*i.results, i.result) if r}
            wanted = {r.rule.id for r in f.ev.rules if r.status in ("FAIL", "ADVICE", "OPEN")}
            assert wanted <= listed, (process, wanted - listed)
            assert len({i.id for i in f.items}) == len(f.items)


def test_the_material_is_asked_once_and_first():
    f = todo.look(job(S.block(), "milling", None))
    assert f.items[0].id == "ask:material" and f.items[0].results
    assert not any("material" in i.line.lower() for i in f.items[1:] if i.kind == "rule")


def test_left_as_drawn_and_settled():
    p = job(S.sharp_pocket(), "milling")
    i = next(i for i in todo.look(p).items if i.offers)
    p.answers[todo.left_key(i.result.rule.id)] = "as drawn"
    f = todo.look(p)
    assert i.id not in [x.id for x in f.items] and [r.rule.id for r in f.left] == [i.result.rule.id] and not todo.settled(f)


def test_repairs_for_one_place_go_together():
    i = next(i for i in todo.look(job(S.sharp_pocket(), "milling")).items if i.offers)
    groups = todo.steps(i)
    assert len(groups) == 1 and {o.kind for o in groups[0]} == {"corner_radius", "corner_relief"}


def test_asking_the_designer_moves_it_down_not_away():
    p = job(S.sharp_pocket(), "milling")
    first = todo.look(p).items[0]
    p.answers[f"ask:{first.id}"] = "asked"
    f = todo.look(p)
    assert f.items[-1].id == first.id and first.id in f.asked and not todo.settled(f)


def test_a_part_in_the_wrong_unit_is_noticed():
    f = todo.look(job(S.box(2.0, 1.5, .4), "milling"))
    size = [i for i in f.items if i.id == "file:size"]
    assert size and size[0].must


def test_a_draft_can_always_be_asked_for(tmp_path):
    p = job(S.box(40, 30, 10), "milling")
    r = exporters.release(p, tmp_path, ["step"], draft=True)
    assert r.state == "draft"


@pytest.mark.parametrize("n, text", [(0, "No things"), (1, "One thing"), (4, "Four things"), (13, "13 things")])
def test_numbers_in_words(n, text):
    assert todo.words(n, "thing") == text


def test_a_tolerance_that_is_too_close_has_ways_out(tmp_path):
    p = job(S.block(), "milling", "Aluminium 6061-T6")
    hole = next(f for f in p.part.of("hole") if f.v["diameter"] > 3)
    key = f"{hole.id}.diameter"
    p.tolerances[key] = {"plus": .01, "minus": 0.0}                     # ±0.005, and the workshop holds ±0.02
    item = next(i for i in todo.look(p).items if i.kind == "tight")
    assert item.features == [hole.id] and item.must and "±0.005 asked for, ±0.02 held" == item.line
    p.answers[f"finish:{key}"] = "boring or reaming"
    f = todo.look(p)
    assert not [i for i in f.items if i.kind == "tight"] and next(r for r in f.ev.rules if r.rule.id == "tolerance").status in ("PASS", "NONE")
    from firstoff.core import drawing
    assert any(n == f"Finish {hole.id} by boring or reaming, to the tolerance shown." for n in drawing.all_notes(p))


def test_the_wider_fit_keeps_its_letter_and_is_wide_enough():
    from firstoff.core import fits
    assert fits.wider("H7", 44, .02) == "H9"            # H8 is 0.039 wide there, which is ±0.0195
    assert fits.wider("H7", 44, .0195) == "H8"
    assert fits.wider("g6", 44, .02) is None
    assert fits.wider("h6", 20, .02) == "h9"
