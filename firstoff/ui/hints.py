"""What every control does, in one sentence. Shown along the foot of the window and beside the pointer.

A test walks through every page and fails if anything that can be clicked has no sentence here.
"""
import re

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractButton

# What each page is for: shown while the pointer is not on anything.
PAGES = {
    "start": "Start here. Open a part of your own, or try a sample first. Your CAD file is never changed.",
    "ways": "Step 1 of 5. Choose how the part will be made. This decides which checks are run. You can change it later.",
    "root part": "Step 1 of 5. Say what the part is made of and how many you need, then press the big button.",
    "measured": "Every hole, slot and edge that was measured. Click one to see it on the part.",
    "mended": "What happened to the file as it was read, and anything changed since.",
    "wall": "The thinnest place is marked on the part.",
    "changes": "What is different from the earlier version. The numbers match the part.",
    "root check": "Step 2 of 5. Orange numbers have to be settled before the part can be released. The others are advice.",
    "item": "One thing to settle. Choose a way out below, or use the arrows at the top to look at the next one first.",
    "every": "Every check that was made. Click one to see what it measured and where the limit comes from.",
    "one_check": "One check: what it measures, its limit, and where the limit comes from.",
    "limits": "The limits the checks use. Change one here for this part, or keep them all in Company setup.",
    "resize": "Type the size it should be. The change is made on a copy and shown before you keep it.",
    "expect": "Estimates from handbook formulas. Each one shows how it was worked out.",
    "time_": "Where the machine time goes, the dearest first.",
    "feature": "One feature, and everything known about it.",
    "root making": "Step 3 of 5. How the part can be held and cut, and what to expect. Nothing here has to be filled in.",
    "setup": "One clamping of the part. The see-through blocks are the jaws of the vice.",
    "measure_from": "The faces that sizes are measured from. Inspectors call them datums A, B and C.",
    "root drawing": "Step 4 of 5. The drawing is already made. Click any size on it to give it a tolerance, a fit or a thread.",
    "sizes": "Every size on the drawing. Click one to change its tolerance.",
    "size": "One size. Leave it alone unless the part stops working when it is slightly out.",
    "geometry": "Flatness, position and squareness. Only ask for what the part needs.",
    "notes": "The notes printed on the drawing, one on each line.",
    "revisions": "What changed and when, printed on the drawing.",
    "layout": "Paper size, scale and which views are drawn.",
    "root files": "Step 5 of 5. Makes the files for the workshop, then opens each one again and compares it with the CAD.",
    "choose": "Tick the files the workshop should get.",
    "concession": "Use this when someone accepts the part as it is. The name and reason are printed on every sheet.",
    "one_file": "Everything that was compared in this file.",
    "readings": "What the workshop measured, compared with the drawing.",
}

# What clicking a line of a list does, page by page.
ENTRIES = {
    "start": "Opens this part where you left it.",
    "ways": "Chooses this way of making it and runs the checks that go with it.",
    "measured": "Shows it on the part, with all its sizes.",
    "root check": "Opens it: what is wrong, where it is, and the ways to put it right.",
    "item": "Opens this one.",
    "every": "Shows what was measured and where the limit comes from.",
    "root making": "Opens it, with a picture on the part.",
    "measure_from": "Chooses another face for it. You then click the face on the part.",
    "root files": "Shows everything that was compared in this file.",
    "feature": "Opens it.",
    "estimates": "Shows how this estimate was worked out.",
}

# What a button or word does, by what is written on it. The first that fits is used.
WORDS = [(re.compile(f"^(?:{a})$"), b) for a, b in (
    (r"File", "Open, save, undo, and compare with an earlier version."),
    (r"Company setup", "Type in your workshop's limits, cutters, materials and logo once. Every part then uses them."),
    (r"Help", "The tour, the search box and the full help page."),
    (r"Find anything", "Type what you want to do, in your own words. It takes you there. Ctrl K opens it from anywhere."),
    (r"Fit", "Shows the whole part again. Double-clicking does the same."),
    (r"Views", "Looks at the part from a corner, above, the front or the side."),
    (r"Numbers", "Shows the number of every hole, slot and pocket on the part."),
    (r"Section", "Cuts the part open so you can see inside. Nothing is really cut."),
    (r"Measure", "Click two faces on the part to get the distance between them."),
    (r"Show me around", "Starts the tour on a sample part. It takes about two minutes and you can leave at any time."),
    (r"Take the tour", "Shows you around on a sample part. It takes about two minutes."),
    (r"Skip it", "Goes straight to opening a part. The tour stays under Help."),
    (r"Choose a file|Open a file", "Opens a STEP or IGES file, or a job you saved. The file itself is only read."),
    (r"Try a sample", "Opens one of four example parts, so you can look around without a file of your own."),
    (r"Check a whole folder", "Checks every part in a folder in one go and lists which ones need work."),
    (r"Next: how it is made", "Goes to step 3, Making."),
    (r"Next: the drawing", "Goes to step 4, Drawing."),
    (r"Next: the files", "Goes to step 5, Files."),
    (r"Next: .*", "Goes to step 2, Check, and lists what is left to settle."),
    (r"Skip to making", "Goes on without settling these. They stay on the list."),
    (r"Everything measured", "Lists every hole, slot, edge and thickness, with sizes."),
    (r"How it was read", "Shows whether the CAD file came through clean, and anything that was mended."),
    (r"[A-Z][a-z]+ more ways? that do(?:es)? not suit it", "Shows the other ways too, with the reason each one does not suit this shape."),
    (r"Take back the last change", "Puts the shape back as it was before the last repair."),
    (r"Write this into the revision table", "Adds these changes to the revision table on the drawing."),
    (r"Start with the first", "Opens number 1. When it is settled, the next one opens by itself."),
    (r"\d+ checks passed|All checks|Add a check", "Lists every check, passed or not. You can also add checks of your own there."),
    (r"\d+ left as drawn", "Lists what you decided to leave as it is."),
    (r"Make the change on a copy", "Keeps this repair on a copy. Your CAD file is not touched, and Undo takes it back."),
    (r"Leave it as drawn", "Accepts it as it is. Releasing the part then needs a name and a reason."),
    (r"Check it again", "Takes back the decision to leave it as drawn."),
    (r"Ask the designer", "Puts it on a one-page question sheet you can send to the designer. Nothing is sent by itself."),
    (r"Take off the question sheet", "Removes it from the question sheet."),
    (r"Next place", "Shows the next place on the part with the same fault."),
    (r"Change the check", "Opens the check, so you can correct its limit."),
    (r"Show all|Show every .*|Back to the list", "Goes back to the list."),
    (r"Use .* in place of .*", "Changes to a wider fit that the machine can hold."),
    (r"Open it to .*", "Asks for a looser tolerance that the machine can hold."),
    (r"Keep it, and finish by .*", "Keeps the close tolerance and adds a note to the drawing for a second operation."),
    (r"Stop checking it", "Removes the size you asked for, so it is no longer compared."),
    (r"Change what it should be", "Opens the size, so you can correct what it should be."),
    (r"See the drawing", "Goes to the drawing."),
    (r"Sizes.*", "Lists every size, so you can give one a tolerance, a fit or a thread."),
    (r"Geometry", "Adds flatness, position or squareness to the drawing."),
    (r"Notes", "Changes the notes printed on the drawing."),
    (r"Revisions", "Adds or removes a line of the revision table."),
    (r"Sheet", "Chooses paper size, scale and views."),
    (r"Write them for me again", "Throws your wording away and writes the notes from the settings."),
    (r"Use the general tolerance", "Removes this size's own tolerance."),
    (r"Use the suggested ones|Use these", "Accepts these faces. They are marked A, B and C on the drawing."),
    (r"Faces to measure from", "Chooses faces A, B and C, which sizes are measured from."),
    (r"Choose files", "Ticks which files are made."),
    (r"Choose folder", "Chooses where the files are put."),
    (r"Release the files", "Makes the finished files. Each one is opened again and compared with the CAD."),
    (r"Release with a name on it|Release anyway", "Makes finished files although something is open. It asks for a name and a reason first."),
    (r"Make drafts", "Makes the files with Draft on every page, so nobody makes the part from them by mistake."),
    (r"Make them again", "Goes back one step, so the files can be made again."),
    (r"Open the folder", "Opens the folder with the files in Windows."),
    (r"Open it", "Opens the file in the program Windows uses for it."),
    (r"Sign", "Records the name and today's date for this check."),
    (r"Remove", "Takes it off. Undo brings it back."),
    (r"Add it", "Adds it to the list."),
    (r"What to expect.*|.*estimates?", "Springback, heat growth, bending and other estimates, each with how it was worked out."),
    (r"Where the time goes", "Shows which features cost the most machine time."),
    (r"Switch it off", "Stops this check for this part. It stays under Every check, switched off."),
    (r"Does not apply here|Not needed|It does not matter here", "Takes it off the list for this part."),
    (r"Something else", "Opens the size, so you can choose another fit, tolerance or thread."),
    (r"Next", "Keeps what you typed and goes to the next thing to settle."),
    (r"Use this", "Keeps this answer and goes on."),
    (r"Yes, .*", "Yes. It is written on the drawing."),
    (r"No, .*|No", "No. You are not asked again for this part."),
    (r"The size is right", "Keeps the size as it is and takes this off the list."),
    (r"Make it .*", "Changes the size of the whole part, on a copy."),
    (r"Settle it after all", "Puts it back on the list."),
    (r"Remove .*", "Takes it off. Undo brings it back."),
    (r"Change its size", "Changes the size of this feature on a copy and shows you the result first."),
    (r"Add a set of checks", "Adds several checks at once from a file, such as a competition rule set."),
    (r"Limits|All limits", "Lists every limit the checks use."),
    (r"Keep all of these in your setup", "Saves these limits in Company setup, so every new part starts with them."),
    (r"Click one to change it|Choose others", "Lets you choose the faces yourself."),
    (r"Suggest them again", "Goes back to the faces Firstoff suggests."),
    (r"Use the workshop's own rates", "Opens the figures this estimate is worked out from."),
    (r"Measure from", "Chooses faces A, B and C, which sizes are measured from."),
    (r"Add a revision", "Adds a line to the revision table on the drawing."),
    (r"Take back the last one", "Removes the last line of the revision table."),
    (r"Use ±.* as what they hold", "Uses the measured figure as the workshop's limit from now on."),
    (r"Not now", "Hides this suggestion."),
    (r"Back|Part|Check|Making|Drawing|Files|The one before|The next one", ""),       # filled in below
)]
STAGES = {"part": "Step 1. What the part is, what it is made of and how many.", "check": "Step 2. What would go wrong in the workshop, and how to put it right.",
          "making": "Step 3. How the part can be held and made, and what to expect.", "drawing": "Step 4. The drawing, made for you. Change tolerances and notes here.",
          "files": "Step 5. Make the files for the workshop and see that each one matches the CAD."}
BACK = {"Back": "One page back. Esc does the same.", "The one before": "Looks at the one before.", "The next one": "Looks at the next one. Nothing is decided by looking."}


def page_key(stage, fn, chosen=True):
    n = fn.__name__
    if n == "root" and stage == "part" and not chosen:
        return "ways"
    if n == "measured" and fn.__module__.endswith("stage_files"):
        return "readings"
    return f"root {stage}" if n == "root" else n


def of(widget, key):
    """The sentence for one control on the page with this key."""
    from .widgets import Entry, Field, Long, Menu, Nudge, Pick, Stage, Tick
    if own := widget.property("hint"):
        return own
    if isinstance(widget, Stage):
        return widget.hint
    if isinstance(widget, Entry):
        return ENTRIES.get(key, "Opens it.") if widget.live else ""
    if isinstance(widget, Menu):
        return f"Shows the choices for {widget.name[0].lower()}{widget.name[1:]}. Nothing changes until you pick one." if widget.name else "Shows the choices. Nothing changes until you pick one."
    if isinstance(widget, Tick):
        return widget.toolTip() or "Click to switch it on or off."
    if isinstance(widget, Pick):
        return "Click one to try it. The part shows the result straight away."
    if isinstance(widget, (Field, Long)):
        return "Click and type, then press Enter. Undo takes it back."
    if isinstance(widget, Nudge):
        return BACK.get(widget.accessibleName(), BACK["Back"])
    if isinstance(widget, QAbstractButton):
        t = widget.text()
        if t in BACK or t in ("Part", "Check", "Making", "Drawing", "Files", "Workshops"):
            return BACK["Back"]
        for pattern, words in WORDS:
            if words and pattern.match(t):
                return words
    return widget.toolTip()


class Watcher(QObject):
    """Tells the line at the foot of the window what the pointer is on."""
    def __init__(self, say):
        super().__init__()
        self.say = say

    def eventFilter(self, o, e):
        t = e.type()
        if t == QEvent.Type.Enter:
            self.say(o.property("says"))
        elif t in (QEvent.Type.Leave, QEvent.Type.Hide):
            self.say(None)
        return False

    def watch(self, widget, words):
        widget.setProperty("says", words)
        widget.setToolTip(words)
        widget.installEventFilter(self)
