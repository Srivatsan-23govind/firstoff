"""What changed between two versions of a part, for the revision note and so that nothing changes unnoticed."""
from dataclasses import dataclass, field

import numpy as np

from .dims import characteristics, number
from .geo import volume
from .part import NAMES


@dataclass
class Change:
    feature: str
    text: str
    kind: str                       # "gone", "new", "size", "moved"


@dataclass
class Difference:
    changes: list = field(default_factory=list)
    added: float = 0.0              # mm3
    removed: float = 0.0
    faces: list = field(default_factory=list)      # new or moved faces of the new part
    moved: float = None

    @property
    def same(self):
        return not self.changes and self.added < 1e-2 and self.removed < 1e-2


def compare(old, new):
    """old and new are Parts in the same CAD coordinates. Gives new the same feature names as old first."""
    from . import fixes
    new.keep_ids(old)
    was, now = ({f.id: f for f in p.features} for p in (old, new))
    d = Difference()
    sizes = lambda p: {c.key: c for c in characteristics(p)}
    a, b = sizes(old), sizes(new)
    for i, f in was.items():
        if i not in now and f.kind not in ("corner", "fillet", "round", "sharp_corner"):
            d.changes.append(Change(i, f"{NAMES[f.kind]} {i} is gone", "gone"))
    for i, f in now.items():
        if i not in was and f.kind not in ("corner", "fillet", "round", "sharp_corner"):
            d.changes.append(Change(i, f"{NAMES[f.kind]} {i} is new", "new"))
    for k, c in b.items():
        o = a.get(k)
        if o and abs(o.value - c.value) > 5e-4:
            moved = c.kind == "position"
            d.changes.append(Change(c.feature, f"{c.label}: {number(o.value)} is now {number(c.value)}", "moved" if moved else "size"))
    try:
        d.added, d.removed, d.moved = fixes.prove(old.original, new.original, None)
        d.faces = fixes.changed_faces(old.original, new.original)
    except fixes.CannotFix:
        d.added, d.removed = max(0.0, new.volume - old.volume), max(0.0, old.volume - new.volume)
    if not d.changes and (d.added > 1e-2 or d.removed > 1e-2):
        d.changes.append(Change("", f"The shape changed without any listed size changing: {number(d.added, 2)} mm³ added, {number(d.removed, 2)} mm³ removed", "size"))
    return d
