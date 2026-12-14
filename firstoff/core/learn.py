"""What the workshop really holds, from inspection sheets that have been filled in."""
import json
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path

from openpyxl import load_workbook

from . import inspection


class NotFilled(Exception):
    pass


@dataclass
class Reading:
    part: str
    process: str
    feature: str
    what: str
    size: float
    unit: str
    readings: list


def read(path):
    """The readings in a filled-in inspection sheet."""
    try:
        wb = load_workbook(path, data_only=True)
        ws = wb["Inspection"]
        hidden = json.loads(wb["Job"]["A1"].value) if "Job" in wb.sheetnames else {}
    except Exception:
        raise NotFilled(f"{Path(path).name} is not an inspection sheet from this program.") from None
    first, out, r = len(inspection.HEAD) + 1, [], inspection.TOP + 1
    last = first
    warm = ws[inspection.WARM.replace("$", "")].value
    grown = 1 + hidden.get("expansion", 0) / 1e6 * (warm - 20) if isinstance(warm, (int, float)) else 1      # back to what it would read at 20 °C
    while str(ws.cell(inspection.TOP, last).value or "").startswith("Part "):
        last += 1
    while ws.cell(r, 2).value and ws.cell(r, 3).value is not None:
        got = [ws.cell(r, c).value for c in range(first, last)]
        k = grown if ws.cell(r, 8).value == "mm" else 1
        got = [float(g) / k for g in got if isinstance(g, (int, float))]
        if got:
            out.append(Reading(hidden.get("part", ""), hidden.get("process", ""), str(ws.cell(r, 1).value), ws.cell(r, 2).value, float(ws.cell(r, 3).value), ws.cell(r, 8).value, got))
        r += 1
    if not out:
        raise NotFilled(f"{Path(path).name} has no readings in it yet.")
    return out


def summary(readings, process=None):
    """How far measured sizes land from drawn sizes. Needs ten readings before it says anything."""
    off = [g - r.size for r in readings if r.unit == "mm" and (process is None or r.process == process) for g in r.readings]
    if len(off) < 10:
        return dict(count=len(off), enough=False)
    mean, spread = statistics.fmean(off), statistics.stdev(off)
    holds = max(abs(mean - 2 * spread), abs(mean + 2 * spread))
    return dict(count=len(off), enough=True, mean=mean, spread=spread, holds=holds, worst=max(off, key=abs))


def keep(readings, path):
    """Add readings to the company's history, once each."""
    path = Path(path)
    have = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    seen = {json.dumps(h, sort_keys=True) for h in have}
    new = [asdict(r) for r in readings if json.dumps(asdict(r), sort_keys=True) not in seen]
    path.write_text(json.dumps(have + new, ensure_ascii=False), encoding="utf-8")
    return len(new)


def history(path):
    path = Path(path)
    return [Reading(**d) for d in json.loads(path.read_text(encoding="utf-8"))] if path.exists() else []
