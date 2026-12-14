"""Every size on a part that someone might specify, tolerate or inspect."""
from dataclasses import dataclass

from .part import NAMES


@dataclass
class Characteristic:
    key: str                    # "H1.diameter", stays the same when the CAD is reloaded
    feature: str                # "H1", or "part"
    label: str
    value: float
    kind: str = "length"        # length, diameter, radius, angle or position
    side: float = None          # shorter side, for the angle tolerance
    how: str = "Caliper"

    @property
    def unit(self):
        return "°" if self.kind == "angle" else "mm"

    def text(self):
        return {"diameter": "Ø", "radius": "R"}.get(self.kind, "") + number(self.value) + ("°" if self.kind == "angle" else "")


def number(v, places=3):
    """Plain engineering number: up to three decimals, no trailing zeros, no minus zero."""
    s = f"{v:.{places}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def characteristics(part, project=None):
    out = []

    def add(f, what, value, kind="length", words=None, how="Caliper", side=None):
        if value is None:
            return
        who = f.id if f else "part"
        label = words if f is None else f"{NAMES[f.kind]} {f.id}, {words or what.replace('_', ' ')}"
        out.append(Characteristic(f"{who}.{what}", who, label, float(value), kind, side, how))

    turned = part.family == "turned"
    if turned:
        add(None, "length", part.length, words="Overall length")
    else:
        add(None, "length", part.length, words="Overall length")
        add(None, "width", part.width, words="Overall width")
        if part.thickness and part.family != "machined":
            add(None, "thickness", part.thickness, words="Thickness", how="Micrometer")
        if part.family != "plate":
            add(None, "height", part.height, words="Overall height")
    threads = project.threads if project else {}
    for f in part.features:
        v, g = f.v, lambda k, f=f: f.v.get(k)
        where = [("x", "from left"), ("y", "from bottom"), ("z", "height")]
        across = [w for w, a in zip(where, f.axis) if abs(a) < .999]
        if f.kind == "hole":
            on_axis = turned and abs(f.axis[0]) > .999 and abs(f.at[1]) + abs(f.at[2]) < 1e-5
            add(f, "diameter", v["diameter"], "diameter", "diameter" + (f" (thread {threads[f.id]})" if threads.get(f.id) else ""), "Bore gauge, pin or caliper")
            if f.info["type"] in ("counterbore", "stepped"):
                add(f, "cbore_diameter", g("cbore_diameter"), "diameter", "counterbore diameter")
                add(f, "cbore_depth", g("cbore_depth"), words="counterbore depth", how="Depth gauge")
            if "csk_diameter" in v:
                add(f, "csk_diameter", g("csk_diameter"), "diameter", "countersink diameter")
                add(f, "csk_angle", g("csk_angle"), "angle", "countersink angle", "Countersink gauge", g("csk_depth"))
            if not f.info["through"]:
                add(f, "depth", v["depth"], words="depth to full diameter", how="Depth gauge")
            if not on_axis:
                for k, w in across:
                    add(f, k, v[k], "position", "centre, " + w, "Caliper from the datum edge, or height gauge")
        elif f.kind == "slot":
            add(f, "width", v["width"], how="Pin or caliper")
            add(f, "length", v["length"])
            if not f.info["through"]:
                add(f, "depth", v["depth"], how="Depth gauge")
            for k, w in across:
                add(f, k, v[k], "position", "centre, " + w, "Caliper from the datum edge, or height gauge")
        elif f.kind in ("pocket", "cutout"):
            add(f, "length", v["length"])
            add(f, "width", v["width"])
            if f.kind == "pocket":
                add(f, "depth", v["depth"], how="Depth gauge")
            if v["corner_radius"]:
                add(f, "corner_radius", v["corner_radius"], "radius", "smallest corner radius", "Radius gauge")
            for k, w in across:
                add(f, k, v[k], "position", "centre, " + w, "Caliper from the datum edge, or height gauge")
        elif f.kind == "bend":
            add(f, "angle", v["angle"], "angle", "bend angle", "Protractor", g("flange"))
            add(f, "radius", v["radius"], "radius", "inside radius", "Radius gauge")
            add(f, "flange_outside", g("flange_outside"), words="shorter flange, to outside of bend")
        elif f.kind == "diameter":
            add(f, "diameter", v["diameter"], "diameter", "diameter", "Micrometer")
            add(f, "length", v["length"])
            if v["start"] > 1e-6:
                add(f, "start", v["start"], "position", "start, from left end", "Depth gauge or caliper")
        elif f.kind == "boss":
            add(f, "diameter", v["diameter"], "diameter")
            add(f, "height", v["height"])
            for k, w in across:
                add(f, k, v[k], "position", "centre, " + w, "Caliper from the datum edge, or height gauge")
        elif f.kind == "taper":
            add(f, "angle", v["angle"], "angle", "included angle", "Protractor", v["length"])
            add(f, "large_diameter", v["large_diameter"], "diameter", "large end")
            add(f, "length", v["length"])
        elif f.kind in ("corner", "fillet", "round"):
            add(f, "radius", v["radius"], "radius", "radius", "Radius gauge")
        elif f.kind == "angled_face":
            add(f, "angle", v["angle"], "angle", "angle to the base", "Protractor")
        elif f.kind == "sphere":
            add(f, "diameter", v["diameter"], "diameter")
    return out
