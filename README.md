# Firstoff

Open a CAD part, find out what would go wrong in the workshop, fix it, and get every file the workshop needs.

Firstoff is a free Windows program. It works offline, and your CAD file is never changed.

![A repair shown on the part before it is kept](docs/repair.png)

## What it does

1. **Part.** Reads STEP and IGES files, mends small faults and measures every hole, pocket, edge and wall.
2. **Check.** Lists what cannot be made as drawn, such as square inside corners a round cutter cannot reach. Most problems come with repairs to choose from. Each repair is made on a copy and shown before you keep it.
3. **Making.** Works out how the part can be clamped and in how many set-ups, or its flat size and bends. It also estimates springback, heat growth and where the machine time goes.
4. **Drawing.** Makes the drawing, with tolerances, ISO 286 fits, threads and datums.
5. **Files.** Writes the STEP, DXF, drawing, set-up sheet and inspection sheet, then opens each one again and compares it with the CAD.

It covers milling, turning, laser cutting, sheet metal, 3D printing and moulding. Each company can type in its own limits, cutters, materials and checks.

| How to hold it | The drawing |
|---|---|
| ![A set-up with the vice jaws drawn on the part](docs/setup.png) | ![The drawing made from the part](docs/drawing.png) |

## Get it

Download the zip from [Releases](../../releases/latest), unpack it and start `Firstoff.exe`. There is nothing to install. Windows may warn you, because the program is not signed: choose **More info**, then **Run anyway**.

The first start offers a two-minute tour. After that, press **Ctrl K** and type what you want in your own words.

## What it cannot do

- **It does not say a part is strong or safe.** A part can pass every check and still break.
- Springback, heat and time are handbook estimates. Warping is pointed out, not simulated.
- It reads STEP and IGES. SolidWorks and CATIA files have to be exported first.
- It handles one part at a time. Fits and clashes inside an assembly are not checked.
- It is new. Read the drawing yourself before you send it to anyone.

## Run it from source

You need Windows and Python 3.14.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m firstoff
```

Run the tests with `.venv\Scripts\python -m pytest -q tests`. They include the real window, driven by its own buttons. `packaging\build.ps1` builds the standalone program, and [SPEC.md](SPEC.md) explains the rules it keeps. There is a worked example in [example](example).

## Tell me what is wrong

If it gets a part wrong, please [open an issue](../../issues) and attach the STEP file if you may share it. That helps more than anything else.

## Who made it

Srivatsan Govindan, a mechanical and aerospace engineering student in Bengaluru. I decide what it should do and test it. Most of the code was written with Claude, Anthropic's AI model.

## Licence

[AGPL-3.0](LICENSE). You may use, change and share Firstoff for free, at work too. If you give a changed version to others, or run one for them over a network, you have to share your source code under the same licence.

It is built on Open CASCADE (LGPL 2.1 with exception), Qt and PySide6 (LGPL 3), VTK, NumPy, Shapely, ReportLab, Pillow, PDFium, ezdxf and openpyxl. The typeface is Geist, under the SIL Open Font License.
