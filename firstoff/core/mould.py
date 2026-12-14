"""Can it come out of a mould: which way to pull, how much draft the walls have, and what would stop it."""
import math
from dataclasses import dataclass

import numpy as np

from .geo import parallel
from .hold import seen

STRAIGHT = 45.0                     # steeper than this to the pull is a floor, not a wall


@dataclass
class Pull:
    way: tuple
    draft: float                    # least draft on any wall, degrees
    walls: list                     # faces at that draft
    stuck: list                     # faces no straight pull can reach


def draft_of(f, d):
    """Draft of one face for a pull along d, or None if it is not a wall."""
    if f.kind == "plane":
        a = math.degrees(math.asin(min(1.0, abs(float(np.dot(f.n, d))))))
        return a if a < STRAIGHT else None
    if f.kind == "cylinder":
        return 0.0 if parallel(f.d, d, 1e-6) else None
    if f.kind == "cone" and parallel(f.d, d, 1e-6):
        a = math.degrees(f.semi)
        return a if a < STRAIGHT else None
    return None


def pull(project):
    part, best = project.part, None
    asked = project.job.get("pull")
    for d in np.eye(3)[::-1] if not asked else [np.array(asked, float)]:
        can = seen(part, [d, -d], math.inf)
        stuck = [i for i, c in can.items() if not c]
        drafts = {f.i: a for f in part.faces if f.i not in stuck and (a := draft_of(f, d)) is not None}
        flat = sum(f.area for f in part.faces if f.kind == "plane" and abs(np.dot(f.n, d)) > .99)
        least = round(min(drafts.values(), default=90.0), 4)
        p = Pull(tuple(float(v) for v in d), least, [i for i, a in drafts.items() if a < least + .01], stuck)
        if best is None or (len(stuck), -flat) < best[0]:
            best = (len(stuck), -flat), p
    return best[1]
