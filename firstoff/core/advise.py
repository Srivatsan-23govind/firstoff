"""Things worth doing that nobody has to do. At most a handful, the most useful first."""
from dataclasses import dataclass


@dataclass
class Tip:
    id: str
    title: str
    why: str
    stage: str          # where it belongs
    topic: str          # the entry in the guide that takes the user there


def tips(pr, found, setup, saved=True, released=False, hidden=()):
    out = []
    say = lambda *a: out.append(Tip(*a))
    if not pr:
        return out
    if pr.process and not setup["version"] and not setup["limits"].get(pr.process):
        say("limits", "Type in your workshop's limits", "Until then the checks use general guide figures. You only do it once.", "making", "limits")
    if pr.process and found and not found.must and not pr.tolerances and pr.part.of("hole"):
        say("fits", "Does anything fit into a hole?", "A bearing or a pin needs a closer size than the rest. Give that hole a fit, such as H7.", "drawing", "tolerance")
    if pr.process and not pr.job["drawn_by"]:
        say("name", "Put your name on the drawing", "Whoever makes the part then knows whom to ask.", "drawing", "name")
    if found and found.asked:
        n = len(found.asked)
        say("questions", "Send the designer your questions", f"{n} {'is' if n == 1 else 'are'} waiting on the question sheet. Make the files, then send that one.", "files", "questions")
    if released:
        say("readings", "Keep the inspection sheet", "When the parts come back, type the readings in and open it here. Firstoff learns what the workshop really holds.", "files", "readings")
    if not saved and pr.process:
        say("save", "Save this job", "Your choices are kept in one file, so you can carry on later.", "files", "save")
    return [t for t in out if t.id not in hidden]
