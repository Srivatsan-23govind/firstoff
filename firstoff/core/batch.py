"""Check every part in a folder at once, and write one list."""
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from . import company, processes, step_io
from .project import Project


@dataclass
class Row:
    file: str
    body: str
    process: str = ""
    verdict: str = ""
    size: str = ""
    problems: tuple = ()
    questions: int = 0
    fixable: int = 0
    error: str = ""


def files(folder):
    return sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in step_io.KINDS)


def run(folder, setup=None, process=None, progress=None, stop=lambda: False):
    from . import fixes
    out, todo = [], files(folder)
    for n, path in enumerate(todo):
        if stop():
            break
        if progress:
            progress(n, len(todo), path.name)
        try:
            bodies = step_io.load(path)
        except step_io.CannotRead as e:
            out.append(Row(path.name, "", error=str(e)))
            continue
        for name, solid in bodies:
            if stop():
                break
            try:
                pr = Project()
                pr.bodies, pr.step, pr.step_print, pr.health = [(name, solid)], str(path), step_io.fingerprint(path), bodies.health
                pr.choose_body(name)
                pid = process or processes.suggest(pr.part)[0][0]
                pr.set_process(pid)
                if setup:
                    company.apply(setup, pr)
                ev = pr.evaluate()
                bad = [r.rule.title for r in ev.rules if r.status in ("FAIL", "ADVICE")]
                p = pr.part
                out.append(Row(path.name, name, processes.all()[pid].name, ev.verdict, " × ".join(f"{v:.4g}" for v in (p.length, p.width, p.height)), tuple(bad),
                               len(pr.questions()), sum(bool(o.choices) for o in fixes.offers(pr, ev))))
            except Exception as e:                          # one bad body must not stop the other hundred
                out.append(Row(path.name, name, error=f"Could not be measured: {e}"))
    if progress:
        progress(len(todo), len(todo), "")
    return out


def save(rows, path, setup=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Parts"
    ws["A1"] = f"{len(rows)} parts checked on {date.today():%d %b %Y}" + (f" against {setup['name'] or 'your setup'}, version {setup['version']}" if setup else "")
    ws["A1"].font = Font(size=14, bold=True)
    for c, (t, w) in enumerate([("File", 34), ("Body", 30), ("Process", 18), ("Result", 22), ("Size, mm", 24), ("What to change", 70), ("Open questions", 11), ("Fixable here", 11)], 1):
        x = ws.cell(3, c, t)
        x.font, x.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="17181A")
        ws.column_dimensions[x.column_letter].width = w
    for r, q in enumerate(rows, 4):
        for c, v in enumerate([q.file, q.body, q.process, q.verdict or "Not checked", q.size, q.error or "; ".join(q.problems), q.questions, q.fixable], 1):
            ws.cell(r, c, v).alignment = Alignment(vertical="top", wrap_text=c == 6)
    ws.freeze_panes = "C4"
    ws.auto_filter.ref = f"A3:H{3 + len(rows)}"
    wb.save(path)
    back = load_workbook(path)["Parts"]
    if back.max_row != 3 + len(rows) and rows:
        raise OSError("The list did not read back complete.")
