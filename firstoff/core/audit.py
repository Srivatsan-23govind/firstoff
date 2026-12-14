"""What a workshop would ring up to ask, worked out before it is sent."""
import math
from dataclasses import dataclass

from .dims import number

# tapping drill for ISO metric coarse threads, and clearance holes (ISO 273 fine and medium)
TAP = {"M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2, "M6": 5.0, "M8": 6.8, "M10": 8.5, "M12": 10.2, "M16": 14.0, "M20": 17.5}
CLEAR = {"M3": (3.2, 3.4), "M4": (4.3, 4.5), "M5": (5.3, 5.5), "M6": (6.4, 6.6), "M8": (8.4, 9.0), "M10": (10.5, 11.0), "M12": (13.0, 13.5), "M16": (17.0, 17.5), "M20": (21.0, 22.0)}


@dataclass
class Question:
    id: str
    text: str                       # What is it made of?
    why: str
    feature: str = ""
    options: tuple = ()             # [(label, action)] where action is (what, value)
    must: bool = True
    where: str = "drawing"          # which page answers it


def questions(project):
    """Everything still open. An answer given anywhere in the program takes its question off the list."""
    pr, p, out, j = project, project.part, [], project.job
    said = pr.answers
    ask = lambda *a, **k: out.append(Question(*a, **k))
    if not pr.material:
        ask("material", "What is it made of?", "Price, cutting speed and strength all depend on it.", where="part")
    if not j["part_no"].strip():
        ask("part_no", "What is its part number?", "Without one, two versions get mixed up in the workshop.")
    if not str(j["quantity"]).strip() or str(j["quantity"]) in ("0",):
        ask("quantity", "How many are needed?", "One part and a hundred are made in different ways.")
    if pr.process != "printing" and not j.get("roughness") and pr.process in ("milling", "turning", "custom"):
        ask("roughness", "How smooth do the cut faces have to be?", "If it is not said, you get whatever the machine leaves.", options=(("Ra 3.2, ordinary machining", ("job", "roughness", "Ra 3.2")), ("Ra 1.6, fine finishing cut", ("job", "roughness", "Ra 1.6")), ("Ra 6.3, rough is fine", ("job", "roughness", "Ra 6.3"))))
    if not j.get("edges"):
        ask("edges", "What should happen to sharp edges?", "Cut edges are sharp enough to cut a hand.", options=(("Break all edges 0.2 to 0.5 mm", ("job", "edges", "Break all sharp edges 0.2 to 0.5 mm")), ("Leave edges sharp", ("job", "edges", "Leave edges sharp"))), must=False)
    groups = {}
    for h in p.of("hole"):
        if h.id in pr.threads or f"thread:{h.id}" in said or h.info["type"] not in ("plain", "counterbore"):
            continue
        groups.setdefault(round(h.v["diameter"], 3), []).append(h)
    for d, hs in groups.items():
        ids = [h.id for h in hs]
        name = f"{'hole' if len(ids) == 1 else 'holes'} {', '.join(ids)}"
        tap = next((t for t, x in TAP.items() if abs(x - d) < .011), None)
        if tap and pr.process not in ("laser", "sheet") or tap and any(not h.info["through"] for h in hs):
            ask(f"thread:{ids[0]}", f"Is there a thread in {name}?", f"Ø{number(d)} is the drill for {tap}, and a STEP file cannot say whether it is tapped.", ids[0],
                ((f"Yes, {tap}", ("thread", ids, tap)), ("No, plain", ("say", [f"thread:{i}" for i in ids], "plain"))))
        elif pr.process in ("milling", "turning") and not tap and abs(d - round(d)) < 1e-3 and 3 < d <= 400 and not any(d in c for c in CLEAR.values()) and f"fit:{ids[0]}" not in said and not any(f"{i}.diameter" in pr.tolerances for i in ids):
            ask(f"fit:{ids[0]}", f"Does anything fit closely into {name}?", f"Ø{number(d)} is an exact size, the sort used for pins and bearings.", ids[0],
                (("Yes, H7", ("fit", ids, "H7")), ("No, loose is fine", ("say", [f"fit:{i}" for i in ids], "loose"))), must=False)
    if pr.process in ("milling", "turning", "custom") and not pr.datums and "datums" not in said:
        ask("datums", "Which faces are the sizes measured from?", "Two people measuring from different faces get different answers.", options=(("Use the suggested ones", ("datums", None, None)),))
    if pr.process == "sheet":
        k = pr.parameters.get("k_factor", {})
        if k and k.get("value") == _default(pr, "k_factor"):
            ask("k_factor", "Which K-factor does the workshop use?", "It decides the flat size. The one in use is a common starting value, not theirs.", where="limits", must=False)
        if not j.get("grain"):
            ask("grain", "Does the grain direction matter?", "Hard sheet can crack when it is bent along the grain.", options=(("Any direction", ("job", "grain", "Any direction")), ("Bends across the grain", ("job", "grain", "Bends across the grain"))), must=False)
    if pr.process == "printing" and not j.get("build_way"):
        ask("build_way", "Which way up should it be printed?", "A print is weakest between its layers.", options=(("As drawn", ("job", "build_way", "As drawn")), ("The workshop may choose", ("job", "build_way", "The workshop may choose"))), must=False)
    for f in pr.fields:                                         # the company's own questions
        if f.get("required") and not str(j.get(f["id"], "")).strip():
            ask(f["id"], f.get("ask") or f"{f['label']}?", f.get("why", "Your setup asks for it on every part."), options=tuple((o, ("job", f["id"], o)) for o in f.get("choices", ())))
    return [q for q in out if q.id not in said]


def _default(pr, name):
    from . import processes
    return processes.all()[pr.process].parameters.get(name, {}).get("value")


def answer(project, action):
    """Apply one of a question's answers."""
    what, where, value = action
    if what == "job":
        project.job[where] = value
    elif what == "thread":
        for i in where:
            project.threads[i] = value
    elif what == "fit":
        for i in where:
            project.set_fit(f"{i}.diameter", value)
    elif what == "datums":
        from . import hold
        project.datums = [vars(d) for d in hold.datums(project.part)]
    elif what == "say":
        for i in where:
            project.answers[i] = value
