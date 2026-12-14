# Build with packaging/build.ps1
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

here = Path(SPECPATH).parent
a = Analysis(
    [str(here / "packaging" / "start.py")], pathex=[str(here)],
    binaries=collect_dynamic_libs("OCP"),
    datas=[(str(here / "firstoff" / "data"), "firstoff/data"), (str(here / "firstoff" / "ui" / "*.svg"), "firstoff/ui"), (str(here / "firstoff" / "ui" / "*.png"), "firstoff/ui"), (str(here / "firstoff" / "ui" / "*.ico"), "firstoff/ui"), (str(here / "firstoff" / "ui" / "fonts"), "firstoff/ui/fonts")]
    + collect_data_files("ezdxf"),
    hiddenimports=collect_submodules("vtkmodules") + collect_submodules("firstoff") + collect_submodules("reportlab.graphics.barcode"),
    excludes=["fitz", "pymupdf", "tkinter", "matplotlib", "scipy", "pandas", "IPython", "pytest", "PyQt5", "PyQt6", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Firstoff", console=False, icon=str(here / "packaging" / "firstoff.ico"), upx=False)
COLLECT(exe, a.binaries, a.datas, name="Firstoff", upx=False)
