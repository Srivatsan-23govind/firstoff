"""Estimates of how a part changes shape while it is made and measured. Every result here is an estimate from a textbook
formula with typical material values. It is always shown as one, with the numbers that went in."""
import math
from dataclasses import dataclass

from .dims import number
from .geo import to_frame

REFERENCE = 20.0                    # °C, the temperature every drawing size belongs to (ISO 1)


@dataclass
class Estimate:
    kind: str
    subject: str
    title: str
    text: str
    how: str
    value: float = None


def springback(r, t, angle, strength, modulus):
    """(tool radius, angle to bend to) that should spring back to inside radius r and the wanted angle.
    Ri/Rf = 4x³ - 3x + 1 with x = Ri Y / (E T), and the middle of the sheet keeps its length. Strength in MPa, modulus in GPa."""
    k = strength / (modulus * 1000 * t)
    lo, hi = 0.0, r
    after = lambda ri: ri / (4 * (ri * k) ** 3 - 3 * ri * k + 1)
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if after(mid) < r else (lo, mid)
    ri = (lo + hi) / 2
    return ri, angle * (r + t / 2) / (ri + t / 2)


def growth(size, degrees, per_million):
    """How much longer a size reads when the part is this warm."""
    return size * per_million * 1e-6 * (degrees - REFERENCE)


def bending(dia, reach, force=100.0, modulus=600.0):
    """Sideways bend of a solid end mill at its tip, mm. F L³ / 3 E I, with the flutes counted as 80% of the diameter."""
    return force * reach ** 3 / (3 * modulus * 1000 * math.pi * (.8 * dia) ** 4 / 64)


def tool_size(solid, shrinkage):
    """The part made larger, so that it comes out right after shrinking by this many per cent (ISO 294-4: of the mould size)."""
    from .health import scaled
    if not 0 < shrinkage < 10:
        raise ValueError("Shrinkage is a percentage between 0 and 10.")
    return scaled(solid, 1 / (1 - shrinkage / 100))


def estimates(project):
    """Everything worth saying about this part."""
    p, m, out = project.part, project.material or {}, []
    y, e, a = (m.get(k) for k in ("yield_mpa", "modulus_gpa", "expansion"))
    if p.family == "sheet" and y and e:
        for b in p.of("bend"):
            ri, ang = springback(b.v["radius"], p.thickness, b.v["angle"], y, e)
            out.append(Estimate("springback", b.id, f"Bend {b.id} springs back about {number(ang - b.v['angle'], 1)}°",
                                f"Bend to about {number(ang, 1)}° over a {number(ri, 2)} mm radius to finish at {number(b.v['angle'], 2)}° and {number(b.v['radius'], 2)} mm. Try it on scrap first.",
                                f"Springback formula with {m['name']}, {number(y)} MPa and {number(e)} GPa", ang - b.v["angle"]))
    big = max(p.length, p.width, p.height)
    if a:
        d = growth(big, 30, a)
        if d > .005:
            out.append(Estimate("warmth", "part", f"{number(d, 3)} mm longer at 30 °C", f"Drawing sizes belong to 20 °C. Type the temperature in the inspection sheet and its limits move to match.", f"{number(a)} millionths per degree over {number(big, 1)} mm", d))
    if p.family == "machined":
        from . import hold
        stock = (p.length + 6) * (p.width + 6) * (p.height + 7)
        gone = 1 - p.volume / stock
        if gone > .6 and p.min_wall and p.min_wall < 4:
            out.append(Estimate("relax", "part", f"{number(100 * gone, 0)}% of the bar is cut away", f"With walls down to {number(p.min_wall, 2)} mm it is likely to move as the bar relaxes. Rough both sides first, unclamp it, then take the finishing cuts.", "Share of the bar removed, and the thinnest wall", gone))
        force = hold.par(project, "cut_force", 100.0)
        for c in hold.cutters(project):
            if c.ratio > 2.5:
                b = bending(c.diameter, c.reach, force)
                out.append(Estimate("cutter", c.feature, f"The cutter bends about {number(b, 3)} mm in {c.feature}", f"Ø{number(c.diameter, 2)} reaching {number(c.reach, 2)} mm. The walls come out leaning by about this much unless the last cut is light.", f"Solid carbide, {number(force)} N sideways at the tip", b))
    return out
