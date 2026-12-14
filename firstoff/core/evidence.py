"""Where a size was measured: the two points to draw a line between on the 3D view."""
import math

import numpy as np

from .geo import unit

X, Y, Z = np.eye(3)


def line(part, feature, measure):
    """(point, point) for one measure of a feature, or of the whole part when feature is None. None if a line would not help."""
    if feature is None:
        return whole(part, measure)
    v, at, axis = feature.v, np.array(feature.at, float), unit(np.array(feature.axis, float))
    got = feature.info.get("between", {}).get(measure)
    if got:
        return got
    across = feature.info.get("along")
    u = unit(np.array(across, float)) if across is not None else unit(np.cross(axis, Y) if abs(axis[1]) < .9 else np.cross(axis, X))
    w = np.cross(axis, u)
    value = v.get(measure)
    if value is None or not math.isfinite(value):
        return None
    if measure in ("diameter", "cbore_diameter", "csk_diameter", "large_diameter"):
        if feature.kind == "diameter":
            at = at.copy()
        return pair(at - u * value / 2, at + u * value / 2)
    if measure == "length" and feature.kind in ("slot", "pocket", "cutout"):
        return pair(at - u * value / 2, at + u * value / 2)
    if measure == "width":
        return pair(at - w * value / 2, at + w * value / 2)
    if measure in ("depth", "cbore_depth"):
        side = u * (v.get("cbore_diameter" if measure == "cbore_depth" else "diameter", v.get("width", 0)) / 2)
        return pair(at + side, at + side - axis * value)
    if measure == "pitch":
        near = min((g for g in part.of("hole") if g is not feature), key=lambda g: abs(gap(feature, g) - value), default=None)
        return pair(at, at + flat(np.array(near.at) - at, axis)) if near else None
    return None


def flat(d, axis):
    return d - np.dot(d, axis) * axis


def gap(f, g):
    return float(np.linalg.norm(flat(np.subtract(g.at, f.at), unit(np.array(f.axis, float)))))


def whole(part, measure):
    if measure == "min_wall":
        return part.min_wall_at
    size = {"length": 0, "width": 1, "height": 2}
    order = sorted(range(3), key=lambda a: -(part.hi - part.lo)[a])
    a = size.get(measure, {"longest": order[0], "middle_size": order[1], "shortest": order[2]}.get(measure))
    if measure == "thickness" and part.thickness:
        if part.family == "plate":
            a = 2
        else:
            return part.min_wall_at if part.min_wall and abs(part.min_wall - part.thickness) < 1e-3 else None
    if a is None:
        return None
    p = np.array([part.lo[0], part.lo[1], part.hi[2]], float)
    if a == 2:
        p = np.array([part.hi[0], part.lo[1], part.lo[2]], float)
    q = p.copy()
    q[a] = part.hi[a]
    off = {0: -Y, 1: -X, 2: -Y + X}[a] * .06 * float(max(part.hi - part.lo))
    return pair(p + off, q + off)


def pair(a, b):
    return tuple(map(float, a)), tuple(map(float, b))
