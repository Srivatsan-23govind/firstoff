"""Reading STEP and IGES files, and writing STEP."""
import hashlib
from pathlib import Path

from OCP.BRep import BRep_Builder
from OCP.IFSelect import IFSelect_RetDone
from OCP.IGESCAFControl import IGESCAFControl_Reader
from OCP.Interface import Interface_Static
from OCP.STEPCAFControl import STEPCAFControl_Reader, STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.collections import Sequence_TDF_Label

from .geo import explore


KINDS = (".step", ".stp", ".igs", ".iges")
NATIVE = {".sldprt": "SolidWorks", ".sldasm": "SolidWorks", ".f3d": "Fusion", ".f3z": "Fusion", ".ipt": "Inventor", ".iam": "Inventor", ".prt": "NX or Creo", ".catpart": "CATIA", ".catproduct": "CATIA",
          ".par": "Solid Edge", ".x_t": "Parasolid", ".x_b": "Parasolid", ".sat": "ACIS", ".stl": "a mesh", ".3mf": "a mesh", ".obj": "a mesh"}


class CannotRead(Exception):
    pass


class Bodies(list):
    """[(name, solid)], and what the file was like."""
    health = None


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    """Every solid body in a STEP or IGES file, in millimetres, as [(name, solid)]. Loose faces are closed into solids where that is safe."""
    path = Path(path)
    if not path.is_file():
        raise CannotRead(f"{path.name} is not there any more. Choose the file again.")
    end = path.suffix.lower()
    if end in NATIVE:
        raise CannotRead(f"{path.name} is {NATIVE[end]}, which has no exact faces to measure. Ask for the STEP file." if NATIVE[end] == "a mesh" else
                         f"{path.name} is {NATIVE[end]}'s own format, which only {NATIVE[end]} reads correctly. Export the part from there as .step and open that.")
    if end not in KINDS:
        raise CannotRead(f"{path.name} is not a STEP or IGES file. Export the part from your CAD program as .step and open that.")
    from . import health as doctor
    health = doctor.Health(doctor.units_of(path), "IGES" if end in (".igs", ".iges") else "STEP")
    found = _iges(path) if health.kind == "IGES" else _step(path)
    out, skins = Bodies(), []
    for name, shape in found:
        solids = list(explore(shape, TopAbs_SOLID))
        for i, s in enumerate(solids, 1):
            out.append((name + (f" body {i}" if len(solids) > 1 else ""), TopoDS.Solid(s)))
        if not solids:
            skins.append((name, shape))
    if not out and skins:                                   # only faces: one skin per part, or one part per face
        try:
            each = []
            for name, shape in skins:
                trial = doctor.Health()
                try:
                    each += [(name, s) for s in doctor.close_up(shape, trial)]
                    for f in trial.findings:
                        f.body = name if len(skins) > 1 else ""
                    health.findings += trial.findings
                except doctor.NotSound:
                    if len(skins) == 1:
                        raise
                    each = []
                    break
            if not each:
                each = [(path.stem, s) for s in doctor.close_up(_together([s for _, s in skins]), health)]
            out.extend((n + (f" body {i}" if len(each) > 1 else ""), s) for i, (n, s) in enumerate(each, 1))
        except doctor.NotSound as e:
            raise CannotRead(f"{path.name}: {e}") from None
        if out:
            health.add("fixed", f"The file held loose faces and no solid. They were joined into {len(out)} solid bod{'ies' if len(out) > 1 else 'y'}.", 0.0)
    if not out:
        raise CannotRead(f"{path.name} has no solid bodies in it, only surfaces or sketches. Export the solid part.")
    names, count = [n for n, _ in out], {}
    for k, (n, s) in enumerate(out):
        if names.count(n) > 1:
            count[n] = count.get(n, 0) + 1
            n = f"{n} ({count[n]})"
        out[k] = (n, doctor.mend(s, health, n if len(out) > 1 else ""))
    out.health = health
    return out


def _together(shapes):
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def _iges(path):
    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    r = IGESCAFControl_Reader()
    r.SetNameMode(True)
    if r.ReadFile(str(path)) != IFSelect_RetDone or not r.Transfer(doc):
        raise CannotRead(f"{path.name} could not be read. Export it again, as STEP if you can.")
    return _walk(doc, path)


def _step(path):
    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    if reader.ReadFile(str(path)) != IFSelect_RetDone or not reader.Transfer(doc):
        raise CannotRead(f"{path.name} could not be read. Export it again from your CAD program as STEP AP214 or AP242.")
    return _walk(doc, path)


def _walk(doc, path):
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    found = []

    def name_of(label):
        a = TDataStd_Name()
        return a.Get().ToExtString().strip() if label.FindAttribute(TDataStd_Name.GetID_s(), a) else ""

    def walk(label, loc, name):
        own = name_of(label)
        own = name if own.startswith("=>") or own.strip("()").upper() in ("", "SOLID", "COMPOUND", "UNIDENTIFIED_PRODUCT", "UNSAVED", "UNTITLED") or own.isdigit() or own.startswith("Open CASCADE STEP translator") else own
        if tool.IsReference_s(label):
            ref = label.__class__()
            tool.GetReferredShape_s(label, ref)
            return walk(ref, loc.Multiplied(tool.GetLocation_s(label)), own)
        if tool.IsAssembly_s(label):
            kids = Sequence_TDF_Label()
            tool.GetComponents_s(label, kids)
            for i in range(1, kids.Length() + 1):
                walk(kids.Value(i), loc, own)
            return
        found.append((own or path.stem, tool.GetShape_s(label).Moved(loc)))

    roots = Sequence_TDF_Label()
    tool.GetFreeShapes(roots)
    for i in range(1, roots.Length() + 1):
        walk(roots.Value(i), TopLoc_Location(), "")
    return found


def save(solid, path, name=""):
    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    TDataStd_Name.Set_s(tool.AddShape(solid, False), TCollection_ExtendedString(name or Path(path).stem, True))
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    XCAFDoc_DocumentTool.SetLengthUnit_s(doc, .001)
    w = STEPCAFControl_Writer()
    w.SetNameMode(True)
    if not w.Transfer(doc, STEPControl_AsIs) or w.Write(str(path)) != IFSelect_RetDone:
        raise OSError(f"Could not write {path}")


def read_back(path):
    r = STEPControl_Reader()
    if r.ReadFile(str(path)) != IFSelect_RetDone:
        raise CannotRead(f"{path} cannot be read back")
    r.TransferRoots()
    return [TopoDS.Solid(s) for s in explore(r.OneShape(), TopAbs_SOLID)]
