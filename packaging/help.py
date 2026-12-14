"""Writes README.html, the help page the program opens. Pictures go inside the file, so it can be copied anywhere."""
import base64
import io
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent.parent


def picture(path, wide=1400):
    im = Image.open(path).convert("RGB")
    im = im.resize((wide, round(im.height * wide / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "WEBP", quality=82)
    return "data:image/webp;base64," + base64.b64encode(b.getvalue()).decode()


def font(name):
    return "data:font/ttf;base64," + base64.b64encode((HERE / "firstoff" / "ui" / "fonts" / name).read_bytes()).decode()


PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Firstoff help</title>
<style>
@font-face { font-family:Geist; font-weight:400; src:url(%(regular)s) }
@font-face { font-family:Geist; font-weight:500; src:url(%(medium)s) }
:root { --page:#E6E7E7; --ink:#17181A; --mute:#5C5F62; --faint:#C9CBCB; color-scheme:light }
@media (prefers-color-scheme: dark) { :root { --page:#1F2022; --ink:#F0F0EE; --mute:#A3A6A8; --faint:#4A4C4F; color-scheme:dark } }
* { box-sizing:border-box }
body { margin:0; background:var(--page); color:var(--ink); font:400 16px/1.6 Geist, "Segoe UI", system-ui, sans-serif }
main { max-width:1080px; margin:0 auto; padding:72px 32px 120px }
h1 { font-size:52px; line-height:1.1; font-weight:500; letter-spacing:-.02em; margin:0 0 16px; text-wrap:balance }
h2 { font-size:27px; line-height:1.25; font-weight:500; letter-spacing:-.01em; margin:72px 0 12px; text-wrap:balance }
p, li, dd { max-width:66ch; color:var(--mute); text-wrap:pretty }
b, dt, strong { color:var(--ink); font-weight:500 }
p { margin:0 0 14px }
img { width:100%%; height:auto; display:block; margin:40px 0 0; border-radius:6px }
dl { display:grid; grid-template-columns:220px 1fr; gap:14px 40px; margin:20px 0 0 }
dt, dd { margin:0 }
code { font:inherit; color:var(--ink); font-weight:500 }
a { color:inherit }
@media (max-width:640px) { main { padding:40px 20px 80px } h1 { font-size:38px } dl { grid-template-columns:1fr; gap:2px } dd { margin-bottom:14px } }
</style>
<main>
<h1>Firstoff</h1>
<p>Open a part from CAD, settle what would go wrong in the workshop, and get every file the workshop needs. It all happens on this computer. Nothing is sent anywhere, and your CAD file is never changed.</p>
<img src="%(check)s" alt="A milled part with two numbered balloons, and the same numbers in a list of things to settle">

<h2>New here?</h2>
<p>The program offers a tour the first time it starts. It takes about two minutes, on a sample part. You can take it again under Help at any time, or have it offered at every start.</p>
<dl>
<dt>What do I do next?</dt><dd>Press the big button on the right. It is always the next step.</dd>
<dt>What does this do?</dt><dd>Point at anything. The line along the foot of the window says what will happen if you press it.</dd>
<dt>Where do I find it?</dt><dd>Press Ctrl K and type it in your own words, such as <code>bearing</code> or <code>why does it say draft</code>. You get an answer and a button that takes you there.</dd>
</dl>

<h2>The five steps</h2>
<dl>
<dt>Part</dt><dd>Drop a STEP or IGES file on the window. In Fusion that is File, Export, STEP. Small faults in the file are mended and listed. Say how the part will be made and what from.</dd>
<dt>Check</dt><dd>A short list of what is left to settle. The numbers match the balloons on the part. Orange means it has to be settled before the part can be released.</dd>
<dt>Making</dt><dd>How it can be clamped and in how many set-ups, or its flat size and bends, or how it leaves a mould. Also what to expect, such as springback, and where the time goes.</dd>
<dt>Drawing</dt><dd>The drawing is made for you. Click a size on it to give it a tolerance, a fit such as H7, or a thread. Geometry, notes and revisions are under the button.</dd>
<dt>Files</dt><dd>Each file is written, opened again and compared with the CAD before it is called good.</dd>
</dl>

<h2>Settling something</h2>
<p>Most items offer a repair. It is made on a copy and shown on the part, in orange, before you keep it. You see how far any surface moves and what it does to the weight. Undo takes it back exactly.</p>
<img src="%(fix)s" alt="A repair on show: the corners of a pocket rounded, with radii to choose from">
<p style="margin-top:28px">You always have three other ways out:</p>
<dl>
<dt>Leave it as drawn</dt><dd>The part can then only be released with a name and a reason, which are printed on every sheet.</dd>
<dt>Ask the designer</dt><dd>It goes onto a one-page question sheet with a picture, and boxes for the answer.</dd>
<dt>Change the check</dt><dd>If the limit is wrong for your workshop, correct the limit.</dd>
</dl>

<h2>Make it yours</h2>
<p>Under Company setup you type in what your workshop can hold, the cutters on the shelf, your own materials, the workshops you buy from and their limits, your drawing sheet and logo, file names, who approves a release, and questions you always ask. It is saved as one file with a version number. Send that file to your team and everyone checks parts the same way. Every report says which version was used.</p>
<p>You can also write checks of your own. Choose what to measure and a limit, which can be a formula:</p>
<dl>
<dt>Clear of the edge</dt><dd>Every hole, distance to the edge, at least <code>2 * thickness</code></dd>
<dt>Not too deep</dt><dd>Every hole, <code>depth / diameter</code>, at most <code>4</code></dd>
<dt>Matches a bought part</dt><dd>The whole part, <code>distance("H1", "H2")</code>, between <code>59.9</code> and <code>60.1</code></dd>
</dl>

<h2>After the parts come back</h2>
<p>The inspection sheet is an Excel file with boxes for the readings. Type the temperature of the part and its limits move to match. Open the filled-in sheet here (File, Read a filled-in inspection sheet) and Firstoff learns what that workshop really holds. After ten readings it offers to use that figure as the limit.</p>

<h2>What the results mean</h2>
<dl>
<dt>Passed</dt><dd>Measured, and it meets the limit.</dd>
<dt>To settle</dt><dd>It breaks a limit, or something is missing, such as a figure from the workshop or a signature. What could not be measured never counts as passed.</dd>
<dt>Left as drawn</dt><dd>Someone decided to accept it. It is named in the report.</dd>
<dt>Draft</dt><dd>Files made before everything is settled. Every page says so.</dd>
</dl>

<h2>What it cannot do</h2>
<p><b>It does not say a part is strong or safe.</b> A part can pass every check here and still break.</p>
<p><b>Estimates are formulas.</b> Springback, heat growth, bending under the cutter and time are worked out from handbook formulas and are labelled as estimates. Warping is pointed out, not simulated.</p>
<p><b>Set-ups are the fewest possible, not a tool path.</b> The machinist decides how to hold and cut the part.</p>
<p><b>It reads STEP and IGES.</b> SolidWorks and CATIA files have to be exported to STEP first.</p>
<p><b>One part at a time.</b> Fits and clashes between parts in an assembly are not checked. Bent tube and welded frames can be measured, but there is no process for them yet.</p>
<p><b>Free-form surfaces</b> are shown but not checked, and the program says so.</p>
<p>Read the drawing yourself before you send it. The files are compared with the CAD, but no program can know whether the CAD is the part you meant.</p>

<h2>Keys and mouse</h2>
<dl>
<dt>Ctrl O, Ctrl S</dt><dd>Open, save the job</dd>
<dt>Ctrl Z, Ctrl Y</dt><dd>Undo, redo</dd>
<dt>Ctrl K, or F1</dt><dd>Find anything</dd>
<dt>Ctrl 1 to Ctrl 5</dt><dd>Go to a step</dd>
<dt>Esc</dt><dd>One page back</dd>
<dt>F5</dt><dd>Read the CAD file again. Saving over the same file in CAD is noticed by itself.</dd>
<dt>F, or double-click</dt><dd>Show the whole part</dd>
<dt>Drag, wheel</dt><dd>Turn, zoom. Hold Shift to slide.</dd>
</dl>

<h2>Where the limits come from</h2>
<p>Every built-in check names its source when you open it. They are general guides from Protolabs and Hubs, read on 13 December 2026. General tolerances follow ISO 2768-1 and fits follow ISO 286. Your own workshop always comes first, which is why figures only the workshop knows start blank.</p>

<h2>Made with</h2>
<p>Open CASCADE (LGPL 2.1 with exception), Qt and PySide6 (LGPL 3), VTK (BSD), ezdxf and openpyxl (MIT), Shapely and NumPy (BSD), ReportLab (BSD), Pillow and PDFium (BSD). The typeface is Geist by Vercel, under the SIL Open Font License, which is kept beside the font files.</p>
<p>Firstoff %(version)s</p>
</main></html>
"""

if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    from firstoff import __version__
    html = PAGE % dict(regular=font("Geist-Regular.ttf"), medium=font("Geist-Medium.ttf"), check=picture(sys.argv[1]), fix=picture(sys.argv[2]), version=__version__)
    (HERE / "README.html").write_text(html, encoding="utf-8")
    print(f"{len(html) / 1e6:.1f} MB")
