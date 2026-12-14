# Firstoff 2.1 specification

The name is set in `firstoff/__init__.py`.

## What it must do
1. Check any CAD part against rules the user sets, case by case, as accurately as possible.
2. Solve the usual trouble between design and workshop inside the program, with choices: shapes that cannot
   be made, clamping and datums, distortion, missing tolerances and drafting, and damaged files.
3. Make the drawing and files for the chosen process.
4. Be easy to set up for each company. Look and feel like an industrial product, and never cluttered.

## How it looks
- One thing at a time. A page has one heading, one filled button, and quiet words for everything else.
- Orange means work left to do. Nothing else is orange.
- The numbers in the list are the balloons on the part.
- No cards, badges, decorative icons or panels. The part is shown like a photograph on the page itself.
- Light and dark have the same layout. The typeface is Geist.

## Finding the way
- The five steps are numbered, and the filled button is always the next one.
- Anything that can be pressed looks like it: a line under a word, an arrow on a list, a frame round a tool.
- Pointing at a control says what it will do, along the foot of the window. A test fails if any control has no sentence.
- Find anything (Ctrl K) answers questions in plain words and goes to the place. It works offline from a written list.
- The tour runs in the real program on a sample part. Each step can be done by hand or done for you.
- Suggestions are never in the way of a check, and can be waved off for good.

## Rules the program keeps
- A check ends as passed, failed, advice, nothing to check, or not checked. What could not be measured is not
  checked, and is never a pass.
- Every face belongs to a recognised feature or is listed as not recognised.
- Key sizes are measured twice by different methods and the difference is in the report.
- A repair is made on a copy, proved by subtracting one body from the other, and refused with a reason if
  anything moved outside the place named. The CAD file is never written to.
- Every file made is read back from disk and compared with the CAD before it is called good.
- Estimates (springback, heat, bending under the cutter, time) are always called estimates and name their formula.
- Files are released only when every "must" check passes and nothing is left to settle. Otherwise every sheet and
  file name says draft, unless a named person releases it with a reason, which is printed on it.
- If the company asks for approval, an approval lapses as soon as anything changes.
- A signature lapses when the CAD changes. An earlier release is never overwritten.
- The program never says a part is safe or strong.

## What each problem became
| Problem | In the program |
|---|---|
| Design and workshop do not match | Checks per process, repairs to choose from (rounding, relief cuts, standard sizes, flat-bottom cones, shallower holes, tapers for moulds), the workshop's real cutters, a one-page question sheet for the designer |
| Clamping, datums | Fewest set-ups that reach every face, what to clamp on and how far the jaws open, a set-up sheet, datum faces suggested with the reason, geometry frames on the drawing with their inspection rows |
| Distortion | Springback and overbend, heat growth, how far a wall bends under the cutter, warning where a part is likely to warp, inspection limits that move with the temperature of the part |
| Missing tolerances and drafting | Limits and fits to ISO 286, general tolerance to ISO 2768-1, threads, notes, revisions, questions for whatever the drawing would leave open |
| File trouble | STEP and IGES, units noticed, gaps and loose faces closed, tiny edges and slivers found, every repair listed, exports read back |
| Every company is different | One setup file: limits, cutters, materials, suppliers, sheet and logo, file names, approval, extra questions, checks written as formulas, custom process. Versioned, and named in every report |

## Processes and files
| Process | Files | Why |
|---|---|---|
| Laser, waterjet, plasma | DXF at 1:1 with cut lines only, drawing | Notes in the DXF would be cut |
| Bent sheet metal | Flat DXF with bend lines on their own layer, STEP, drawing with bend table | Cut flat, then bent |
| CNC milling, turning | STEP, drawing, set-up sheet | STEP gives shape; the drawing gives tolerance, thread and finish |
| 3D printing | 3MF, STL, STEP, drawing | Slicers read a mesh |
| Moulding or casting | STEP, drawing | Draft, walls and undercuts are checked in the pull direction |
| Something else | Any | Limits and files chosen by the user |

Each also gets an inspection sheet, a check report and a list of files with fingerprints.

## Run, test, build
- From source: `.venv\Scripts\python -m firstoff`
- Tests: `.venv\Scripts\python -m pytest -q tests` (under 4 minutes). They include the real window, driven by its buttons.
- Build: `packaging\build.ps1` writes `dist\Firstoff-app` and first saves the source to `backup\`. The output must
  never be called `Firstoff` here: Windows would treat it as the source folder `firstoff`.
- Check a build: `Firstoff.exe --self-test FOLDER` takes the samples from file to finished files.
- Icon: `packaging\icon.py`. Help page: `packaging\help.py CHECK.png FIX.png`.

## Structure
- `firstoff/core` measures, checks, repairs, draws and writes. It never imports the window toolkit.
- `firstoff/ui` is the window (PySide6, VTK). `window.py` holds the state; one `stage_*.py` per stage holds its pages.
- `firstoff/data` holds processes, materials, rule sets and samples.
- `tests` holds expected values worked out by hand, not copied from the program.

## Licences, if it is ever sold
PySide6 and Qt are LGPL 3 and Open CASCADE is LGPL 2.1 with an exception: both allow a closed program if they stay
replaceable files, which they are in the build folder, and if their notices go with it. Everything else is MIT, BSD, Apache or
SIL OFL. PyMuPDF (AGPL) was taken out on 14 December 2026 because it would have forced the source to be published.
Have a professional confirm this before selling.

## Sources for default limits (read 13 December 2026)
hubs.com (CNC and sheet metal guides), protolabs.com (sheet metal and 3D printing guides), ponoko.com (DXF).
ISO 2768-1 values from amesweb.info and wevolver.com, which agree.

## Not in 2.0
Native SolidWorks and CATIA files, warping simulation, strength, tool paths, assemblies, bent tube and welded frames,
tolerances read from AP242 files.
