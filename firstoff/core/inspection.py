"""The inspection sheet: every size with its limits, boxes for readings, and a result that fills itself in."""
import json
from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as col
from openpyxl.worksheet.datavalidation import DataValidation

HEAD = ["Drawing no.", "What to measure", "Size", "Plus", "Minus", "Smallest allowed", "Largest allowed", "Unit", "Measure with"]
TOP = 8                                             # row of the table heading
BLUE, PALE, LINE = "17181A", "F1F2F1", "C9CBCB"
WARM = "$B$5"                                       # the part's temperature when it is measured


def rows(project):
    """[(characteristic, plus, minus)] in the order an inspector would work."""
    return [(c, *project.tolerance(c)[:2]) for c in project.characteristics()]


def samples(project):
    q = str(project.job["quantity"]).strip()
    return min(max(int(q), 1), 10) if q.isdigit() else 5


def make(project, path):
    n, data = samples(project), rows(project)
    wb = Workbook()
    ws = wb.active
    ws.title = "Inspection"
    j = project.job
    ws["A1"] = f"Inspection sheet: {j['title']}"
    ws["A1"].font = Font(name="Segoe UI Semibold", size=16, bold=True, color=BLUE)
    facts = [("Part number", j["part_no"] or "–"), ("Revision", j["revision"] or "–"), ("Material", project.material["name"] if project.material else "–"),
             ("Tolerance not shown", f"ISO 2768-{project.grade}"), ("CAD file", Path(project.step).name if project.step else project.part.name),
             ("Fingerprint", (project.step_print or "–")[:16]), ("Made on", date.today().strftime("%d %b %Y")), ("Inspected by", "")]
    for i, (k, v) in enumerate(facts):
        r, c = 3 + i // 4, 1 + 2 * (i % 4)
        ws.cell(r, c, k).font = Font(name="Segoe UI", size=8, color="5C6763")
        ws.cell(r, c + 1, v).font = Font(name="Segoe UI", size=9, bold=True)
    grow = (project.material or {}).get("expansion")
    if grow:
        ws["A5"], ws["B5"], ws["C5"] = "Part temperature, °C", 20, "Sizes on the drawing belong to 20 °C. Type the real temperature and the limits move with it."
        ws["A5"].font, ws["B5"].font, ws["C5"].font = Font(name="Segoe UI", size=8, color="5C6763"), Font(name="Segoe UI", size=9, bold=True), Font(name="Segoe UI", size=9)
        ws["B5"].fill, ws["B5"].alignment = PatternFill("solid", fgColor=PALE), Alignment(horizontal="left")
    ws["A6"] = ("Type each reading in its box. The result turns to Accept or Reject once every box in the row has a number. "
                "Numbers such as H1 match the drawing. Positions are to hole centres from the lower left corner.")
    ws["A6"].font = Font(name="Segoe UI", size=9)
    thin = Side(style="thin", color=LINE)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    heads = HEAD + [f"Part {i + 1}" for i in range(n)] + ["Result"]
    for c, t in enumerate(heads, 1):
        x = ws.cell(TOP, c, t)
        x.font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
        x.fill = PatternFill("solid", fgColor=BLUE)
        x.alignment = Alignment(wrap_text=True, vertical="center")
        x.border = box
    first, last = col(len(HEAD) + 1), col(len(HEAD) + n)
    end = col(len(heads))
    for r, (c, plus, minus) in enumerate(data, TOP + 1):
        size = round(c.value, 4)
        none = "As bought" if project.bought(c) else "No limit"
        limits = (f"=C{r}-E{r}", f"=C{r}+D{r}") if plus is not None and minus is not None else (none, none)
        if grow and c.unit == "mm" and plus is not None and minus is not None:
            limits = (f"=ROUND((C{r}-E{r})*(1+{grow}/1000000*({WARM}-20)),4)", f"=ROUND((C{r}+D{r})*(1+{grow}/1000000*({WARM}-20)),4)")
        what = c.label.split(", ", 1)[-1] if c.feature != "part" else c.label
        kind = c.label.split(f" {c.feature}")[0] + " " if c.feature != "part" else ""
        if kind.lower().split()[-1:] == what.lower().split()[:1]:       # "Inside radius radius"
            what = what.split(" ", 1)[1] if " " in what else ""
        cells = [c.feature if c.feature != "part" else "–", (kind + what).strip()[:1].upper() + (kind + what).strip()[1:], size, plus, minus, *limits, c.unit, c.how]
        for k, v in enumerate(cells + [None] * n, 1):
            x = ws.cell(r, k, v)
            x.font = Font(name="Segoe UI", size=9, bold=k in (1, 3))
            x.border = box
            x.alignment = Alignment(vertical="center", wrap_text=k in (2, 9))
            if 3 <= k <= 7 or k > len(HEAD):
                x.number_format = "0.0##" if k <= len(HEAD) else "General"      # a reading shows every digit that was typed
            if k > len(HEAD):
                x.fill = PatternFill("solid", fgColor=PALE)
        span = f"{first}{r}:{last}{r}"
        judge = (f'=IF(COUNT({span})<{n},"",IF(OR(ROUND(MIN({span}),4)<ROUND(F{r},4),ROUND(MAX({span}),4)>ROUND(G{r},4)),"Reject","Accept"))'
                 if plus is not None and minus is not None else f'=IF(COUNT({span})<{n},"","{none}")')
        x = ws.cell(r, len(heads), judge)
        x.font, x.border = Font(name="Segoe UI", size=9, bold=True), box
    bottom = TOP + len(data)
    total = ws.cell(bottom + 2, len(heads) - 1, "Whole batch")
    total.font = Font(name="Segoe UI", size=10, bold=True)
    res = f"{end}{TOP + 1}:{end}{bottom}"
    x = ws.cell(bottom + 2, len(heads), f'=IF(COUNTIF({res},"Reject")>0,"Reject",IF(COUNTBLANK({res})>0,"Not finished","Accept"))')
    x.font = Font(name="Segoe UI", size=10, bold=True)
    good, bad = PatternFill("solid", bgColor="D3EBDB"), PatternFill("solid", bgColor="F6D5D1")
    area = f"{end}{TOP + 1}:{end}{bottom + 2}"
    ws.conditional_formatting.add(area, FormulaRule(formula=[f'{end}{TOP + 1}="Accept"'], fill=good))
    ws.conditional_formatting.add(area, FormulaRule(formula=[f'{end}{TOP + 1}="Reject"'], fill=bad))
    boxes = f"{first}{TOP + 1}:{last}{bottom}"
    ws.conditional_formatting.add(boxes, FormulaRule(
        formula=[f"AND(ISNUMBER({first}{TOP + 1}),ISNUMBER($F{TOP + 1}),OR(ROUND({first}{TOP + 1},4)<ROUND($F{TOP + 1},4),ROUND({first}{TOP + 1},4)>ROUND($G{TOP + 1},4)))"], fill=bad))
    dv = DataValidation(type="decimal", operator="between", formula1="-100000", formula2="100000", allow_blank=True, showErrorMessage=True,
                        errorTitle="A number is needed", error="Type the reading as a plain number, for example 12.05")
    ws.add_data_validation(dv)
    dv.add(boxes)
    for k, w in enumerate([11, 34, 10, 8, 8, 10, 10, 6, 30] + [9] * n + [12], 1):
        ws.column_dimensions[col(k)].width = w
    ws.row_dimensions[TOP].height = 30
    ws.freeze_panes = f"C{TOP + 1}"
    ws.page_setup.orientation, ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 9, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{TOP}:{TOP}"
    h = wb.create_sheet("Job")                                  # lets the program read the filled-in sheet later
    h["A1"] = json.dumps(dict(part=j["part_no"] or j["title"], revision=j["revision"], process=project.process or "", step=project.step_print or "", expansion=grow or 0))
    h.sheet_state = "hidden"
    wb.save(path)

    back = load_workbook(path)["Inspection"]
    got = [(back.cell(r, 3).value, back.cell(r, 4).value, back.cell(r, 5).value) for r in range(TOP + 1, bottom + 1)]
    near = lambda a, b: a == b or a is not None and b is not None and abs(a - b) < 1e-9     # Excel keeps 15 digits
    same = all(abs(g[0] - c.value) < 1e-4 and near(g[1], p) and near(g[2], m) for g, (c, p, m) in zip(got, data))
    return [(f"{len(data)} sizes, the same as on the drawing", len(got) == len(data) and same),
            ("Every row has limits or says it has none", all(back.cell(r, 6).value for r in range(TOP + 1, bottom + 1)))]
