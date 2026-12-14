"""Where the time goes. A rough model with the workshop's own numbers, for ranking what to change, never for a quotation."""
import math
from dataclasses import dataclass

from . import hold
from .dims import number


@dataclass
class Driver:
    title: str
    text: str
    minutes: float
    money: float = None


def drivers(project):
    """Largest first."""
    pr, p = project, project.part
    v = lambda k, d: hold.par(pr, k, d)
    rate, out = v("rate", 0.0), []
    add = lambda title, text, minutes: out.append(Driver(title, text, minutes, minutes / 60 * rate if rate else None)) if minutes > 0 else None
    n = max(1, int(float(pr.job["quantity"]))) if str(pr.job["quantity"]).replace(".", "", 1).isdigit() else 1
    if pr.process in ("milling", "turning"):
        plan = pr.plan()
        s = len(plan.setups)
        each = v("setup_minutes", 30.0)
        add(f"{s} set-up{'s' * (s != 1)}", f"{number(each)} minutes each, shared by {n} part{'s' * (n != 1)}", s * each / n)
        stock = math.prod(plan.stock) if len(plan.stock) == 3 else math.pi / 4 * plan.stock[0] ** 2 * plan.stock[1]
        gone = (stock - p.volume) / 1000
        add(f"{number(gone, 1)} cm³ cut away", f"{number(100 * gone * 1000 / stock, 0)}% of the bar, at {number(v('removal_rate', 10.0))} cm³ a minute", gone / v("removal_rate", 10.0))
        hard = [c for c in plan.cutters if c.ratio > 3]
        if hard:
            add("Deep, narrow cuts", f"{', '.join(c.feature for c in hard)} need long thin cutters that run slowly", sum(c.reach * c.diameter * 2 / 60 for c in hard) + 2 * len(hard))
    holes = p.of("hole")
    if holes and pr.process in ("milling", "turning"):
        sizes = len({round(h.v["diameter"], 2) for h in holes})
        add(f"{len(holes)} hole{'s' * (len(holes) != 1)} in {sizes} size{'s' * (sizes != 1)}", "Half a minute a hole, and a tool change for each size", .5 * len(holes) + .3 * sizes + .7 * len(pr.threads))
    tight = [k for k, t in pr.tolerances.items() if (t["plus"] + t["minus"]) / 2 < .02]
    if tight:
        add(f"{len(tight)} tight size{'s' * (len(tight) != 1)}", "Under ±0.02 mm needs extra passes and measuring on the machine", 3.0 * len(tight))
    if pr.process in ("laser", "sheet"):
        flat = pr.flat() if p.family == "sheet" else None
        cut = flat.cut_length if flat and hasattr(flat, "cut_length") else sum(e.length for f in p.faces if f.kind == "plane" and abs(f.n[2]) > 1 - 1e-6 and f.n[2] > 0 for e in f.edges) if p.family == "plate" else 0
        add(f"{number(cut / 1000, 2)} m of cutting", f"At {number(v('cut_speed', 2.0))} m a minute", cut / 1000 / v("cut_speed", 2.0))
        b = len(p.of("bend"))
        if b:
            add(f"{b} bend{'s' * (b != 1)}", f"{number(v('bend_minutes', 1.0))} minute each, and 15 to set the brake, shared by {n}", b * v("bend_minutes", 1.0) + 15 / n)
    return sorted(out, key=lambda d: -d.minutes)
