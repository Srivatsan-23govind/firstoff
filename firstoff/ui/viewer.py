"""The part, photographed: metal under soft lights on a seamless floor, with numbered balloons and dimensions drawn over it.

VTK lights the solid off screen. Qt lays the backdrop, the floor shadow, the part and the drawn lines on top of each
other, so lines and figures stay sharp at any size and the picture fades exactly into the page.
"""
import math

import numpy as np
import shapely
import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  (registers the renderer)
from PIL import Image, ImageDraw, ImageFilter
from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget
from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy
from vtkmodules.vtkCommonCore import mutable, vtkPoints, vtkUnsignedCharArray
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkImageData, vtkPlane, vtkPolyData, vtkStaticCellLocator
from vtkmodules.vtkFiltersCore import vtkCleanPolyData, vtkCutter
from vtkmodules.vtkFiltersGeneral import vtkContourTriangulator
from vtkmodules.vtkFiltersSources import vtkPlaneSource
from vtkmodules.vtkRenderingCore import vtkActor, vtkLight, vtkPolyDataMapper, vtkRenderer, vtkRenderWindow, vtkTexture
from vtkmodules.vtkRenderingOpenGL2 import vtkRenderStepsPass, vtkSSAAPass, vtkSSAOPass

from ..core.geo import edge_points, triangles, unit
from . import theme
from .widgets import balloon

LENS = math.tan(math.radians(9))            # half the angle of a long lens
VIEWS = {"corner": (-50, 32), "top": (-90, 89.9), "front": (-90, 0), "side": (0, 0), "below": (-90, -89.9), "back": (90, 0)}


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def cells(flat):
    c = vtkCellArray()
    c.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.asarray(flat, dtype=np.int64), deep=1))
    return c


def mesh_of(part):
    """Triangles of every face with the true direction of the surface at each corner. Safe to call from another thread."""
    pts, nrm, tri, owner, at = [], [], [], [], 0
    for f in part.faces:
        t = triangles(f.face)
        if not len(t):
            continue
        p, idx = np.unique(np.round(t.reshape(-1, 3), 6), axis=0, return_inverse=True)
        idx = idx.reshape(-1, 3)
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        acc = np.zeros_like(p)
        for k in range(3):
            np.add.at(acc, idx[:, k], n)
        acc /= np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-30)
        if f.kind == "cylinder":                        # exactly square to the axis, so reflections run straight
            w = p - f.p
            w = w - np.outer(w @ f.d, f.d)
            w /= np.maximum(np.linalg.norm(w, axis=1, keepdims=True), 1e-30)
            acc = w * np.where(np.sum(w * acc, axis=1, keepdims=True) < 0, -1, 1)
        pts.append(p)
        nrm.append(acc)
        tri.append(idx + at)
        owner.append(np.full(len(idx), f.i))
        at += len(p)
    edges = [edge_points(e.edge, 72) for e in part.edges if e.meet not in ("seam", "smooth") and e.length > 1e-6]
    return dict(pts=np.concatenate(pts), nrm=np.concatenate(nrm), tri=np.concatenate(tri), owner=np.concatenate(owner), edges=edges)


def floor_shadow(pts, tri, most=420):
    """Shadow on the floor: dark and tight where metal touches, wide and faint where it is high."""
    t = pts[tri]
    lo, hi = pts.min(0), pts.max(0)
    size = float(np.linalg.norm(hi - lo)) or 1.0
    pad, k = .55 * size, size / 165
    res = most / max(hi[0] - lo[0] + 2 * pad, hi[1] - lo[1] + 2 * pad)
    w, h = (max(int((hi[a] - lo[a] + 2 * pad) * res), 2) for a in (0, 1))
    out, top = np.zeros((h, w)), t[:, :, 2].max(1)
    for a, sg, dark in ((0, 1.2, .62), (3, 5, .38), (14, 13, .30), (40, 26, .22)):
        use = t[top <= lo[2] + .01 * k] if a == 0 else t[top >= lo[2] + a * k]
        if len(use) > 30000:
            use = use[:: len(use) // 30000 + 1]
        if not len(use):
            continue
        im = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(im)
        s = .10 * (use[:, :, 2] - lo[2])
        xs, ys = (use[:, :, 0] - lo[0] + pad + s) * res, (use[:, :, 1] - lo[1] + pad - .4 * s) * res
        for x, y in zip(xs.tolist(), ys.tolist()):
            d.polygon(list(zip(x, y)), fill=255)
        out = 1 - (1 - out) * (1 - dark * np.asarray(im.filter(ImageFilter.GaussianBlur(float(sg * k * res))), float) / 255)
    return out, (lo[0] - pad, lo[1] - pad, lo[2] - .0015 * size, hi[0] + pad, hi[1] + pad)


def studio():
    """A lighting studio: pale room, one big soft box above, a strip to the side, a darker floor."""
    h, w = 128, 256
    y, x = np.linspace(1, -1, h)[:, None], np.linspace(-math.pi, math.pi, w)[None, :]
    soft = lambda cx, cy, sx, sy, k: k * np.exp(-(((x - cx) / sx) ** 4 + ((y - cy) / sy) ** 4))
    im = np.clip(.50 + .36 * y, .20, .95) * (1 + .16 * np.cos(x + .9)) + soft(-.9, .62, .62, .26, 2.3) + soft(1.9, .30, .28, .55, 1.5) + soft(-2.7, .1, .22, .6, .8)
    g = vtkImageData()
    g.SetDimensions(w, h, 1)
    a = numpy_to_vtk(np.stack([im * .985, im, im * 1.02], -1).astype(np.float32)[::-1].reshape(-1, 3).copy(), deep=True)
    g.GetPointData().SetScalars(a)
    t = vtkTexture()
    t.SetColorModeToDirectScalars()
    t.MipmapOn()
    t.InterpolateOn()
    t.SetInputData(g)
    return t


def grab(win, w, h):
    buf = vtkUnsignedCharArray()
    win.GetRGBACharPixelData(0, 0, w - 1, h - 1, 0, buf)
    return np.ascontiguousarray(vtk_to_numpy(buf).reshape(h, w, 4)[::-1])


def picture(px, ratio):
    im = QImage(px.data, px.shape[1], px.shape[0], 4 * px.shape[1], QImage.Format.Format_RGBA8888).copy()
    im.setDevicePixelRatio(ratio)
    return im


class Mark:
    """A numbered balloon pointing at one place on the part."""
    def __init__(self, n, at, filled=True, key=None, faces=()):
        self.n, self.filled, self.key, self.faces = n, filled, key, faces
        self.spots = np.atleast_2d(np.asarray(at, float))       # places to point at; the first one that can be seen is used
        self.spot, self.hidden, self.box = self.spots[0], False, None


def spots_of(part, features):
    """Places on these features a balloon may point at: their rims first, which can be seen from most sides."""
    out = []
    for f in features:
        if f is None:
            continue
        if f.info.get("line") is not None:
            out += [np.asarray(p, float) for p in f.info["line"]]
            continue
        rims = [edge_points(e.edge, 24) for i in (*f.faces, *f.info.get("walls", ())) for e in part.faces[i].edges if e.meet not in ("seam", "smooth")]
        out += [r[k] for k in (0, 12, 6, 18) for r in rims if k < len(r)] or [np.asarray(f.at, float)]
    return out


def faces_of(features):
    return [i for f in features if f for i in (*f.faces, *f.info.get("walls", ()))]


class Viewer(QWidget):
    picked = Signal(int, object)        # face number, or -1 for empty space, and the point on it
    pressed = Signal(object)            # the key of a balloon that was clicked
    turned = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(320, 260)
        self.setMouseTracking(True)
        self.setAccessibleName("3D view of the part")
        self.part = self.image = self.mesh = self.locator = self.shadow_px = None
        self.marks, self.lines, self.tags, self.letters, self.dims, self.note, self.hot = [], [], False, [], False, "", None
        self.drag, self.was, self.button, self.before = None, False, None, None
        self.R, self.size_ = np.eye(3), 100.0
        self.az, self.el, self.focus, self.s = -50.0, 32.0, np.zeros(3), 60.0
        self.painted, self.blocks, self.cut, self.cut_at = {}, [], None, .5
        self.metal = False
        # the part
        self.ren, self.win = vtkRenderer(), vtkRenderWindow()
        self.floor_ren, self.floor_win = vtkRenderer(), vtkRenderWindow()
        for r, w in ((self.ren, self.win), (self.floor_ren, self.floor_win)):
            w.SetOffScreenRendering(1)
            w.SetAlphaBitPlanes(1)
            w.SetMultiSamples(0)
            w.AddRenderer(r)
            r.SetBackground(0, 0, 0)
            r.SetBackgroundAlpha(0)
            r.AutomaticLightCreationOff()
        self.ren.UseImageBasedLightingOn()
        self.ren.SetEnvironmentTexture(studio(), False)
        self.key = vtkLight()
        self.key.SetLightTypeToCameraLight()
        self.key.SetPosition(-.6, 1, .8)
        self.key.SetIntensity(.8)
        self.ren.AddLight(self.key)
        self.ssao = vtkSSAOPass()
        self.ssao.SetKernelSize(96)
        self.ssao.BlurOn()
        self.ssao.SetDelegatePass(vtkRenderStepsPass())
        self.fine = vtkSSAAPass()
        self.fine.SetDelegatePass(self.ssao)
        self.actors, self.wires, self.cap = [], [], None
        # movement
        self.fly = QVariantAnimation(self)
        self.fly.setDuration(420)
        self.fly.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.fly.setStartValue(0.0)
        self.fly.setEndValue(1.0)
        self.fly.valueChanged.connect(self.fly_step)
        self.rest = QTimer(self, interval=140, singleShot=True)
        self.rest.timeout.connect(lambda: self.refresh(True))

    def free(self):
        """Give the graphics card back what this view holds. Windows allows only so many at once."""
        self.fly.stop()
        self.rest.stop()
        self.part = self.image = None
        for r, w in ((self.ren, self.win), (self.floor_ren, self.floor_win)):
            r.SetPass(None)
            r.RemoveAllViewProps()
            w.RemoveRenderer(r)
            w.Finalize()

    # ---------- the part ----------
    def clear(self):
        self.part = self.image = self.mesh = self.before = None
        self.marks, self.lines, self.letters, self.blocks, self.dims, self.note = [], [], [], [], False, ""
        self.update()

    def set_part(self, part, mesh=None, keep_view=False, pose=None):
        """Show a part. pose turns it so that a given direction points up, as it stands in the machine."""
        first = self.part is None or not keep_view
        self.part, self.raw = part, mesh or mesh_of(part)
        self.lines, self.letters, self.blocks, self.painted, self.hot = [], [], [], {}, None
        self.marks, self.before = ([], None) if first else (self.marks, self.before)
        cut, self.cut = self.cut if not first else None, None
        self.stand(pose, first)
        if cut is not None:
            self.section(True, self.cut_at)

    def stand(self, up=None, first=True):
        """Turn the part so that up (in part coordinates) points to the ceiling."""
        if up is None:
            self.R = np.eye(3)
        else:
            z = unit(np.asarray(up, float))
            x = np.array((1.0, 0, 0)) if abs(z[0]) < .9 else np.array((0, 1.0, 0))
            x = unit(x - (x @ z) * z)
            self.R = np.array([x, np.cross(z, x), z])
        m = self.raw
        self.mesh = m if up is None else dict(m, pts=m["pts"] @ self.R.T, nrm=m["nrm"] @ self.R.T, edges=[e @ self.R.T for e in m["edges"]])
        p = self.mesh["pts"]
        self.lo, self.hi = p.min(0), p.max(0)
        self.size_ = max(float(np.linalg.norm(self.hi - self.lo)), 1e-3)
        self.cloud = p[:: max(len(p) // 1500, 1)]
        self.ssao.SetRadius(.09 * self.size_)
        self.ssao.SetBias(.002 * self.size_)
        full = self.surface(self.mesh["tri"])
        self.locator = vtkStaticCellLocator()
        self.locator.SetDataSet(full)
        self.locator.BuildLocator()
        self.full = full
        self.set_floor()
        self.build()
        if first:
            self.view("corner", fly=False)
        self.refresh()

    def surface(self, tri):
        poly, vp = vtkPolyData(), vtkPoints()
        vp.SetData(numpy_to_vtk(self.mesh["pts"], deep=1))
        poly.SetPoints(vp)
        poly.SetPolys(cells(np.column_stack((np.full(len(tri), 3), tri)).ravel()))
        poly.GetPointData().SetNormals(numpy_to_vtk(self.mesh["nrm"], deep=1))
        return poly

    def set_floor(self):
        self.floor_ren.RemoveAllViewProps()
        pts = self.mesh["pts"]
        if self.cut is not None:                        # what has been cut away casts no shadow
            a, sign = self.cut
            at, pts = self.lo[a] + (self.hi[a] - self.lo[a]) * self.cut_at, pts.copy()
            pts[:, a] = np.maximum(pts[:, a], at) if sign > 0 else np.minimum(pts[:, a], at)
        sh, (x0, y0, z, x1, y1) = floor_shadow(pts, self.mesh["tri"])
        px = np.zeros((*sh.shape, 4), np.uint8)
        px[..., 3] = (sh * 255).astype(np.uint8)
        g = vtkImageData()
        g.SetDimensions(sh.shape[1], sh.shape[0], 1)
        g.GetPointData().SetScalars(numpy_to_vtk(px.reshape(-1, 4).copy(), deep=True))
        tx, pl, mp, ac = vtkTexture(), vtkPlaneSource(), vtkPolyDataMapper(), vtkActor()
        tx.SetInputData(g)
        tx.InterpolateOn()
        pl.SetOrigin(x0, y0, z)
        pl.SetPoint1(x1, y0, z)
        pl.SetPoint2(x0, y1, z)
        mp.SetInputConnection(pl.GetOutputPort())
        ac.SetMapper(mp)
        ac.SetTexture(tx)
        ac.GetProperty().SetLighting(False)
        self.floor_ren.AddActor(ac)

    def build(self):
        """The actors: metal, one more for each colour in use, edges, blocks beside the part, and the cut face."""
        self.ren.RemoveAllViewProps()
        self.actors, self.wires = [], []
        m, plane = self.mesh, self.plane()
        owner = m["owner"]
        hue = np.full(int(owner.max()) + 1, -1)
        names = list(dict.fromkeys(self.painted.values()))
        for i, c in self.painted.items():
            if i < len(hue):
                hue[i] = names.index(c)
        k = hue[owner]
        for n in range(-1, len(names)):
            tri = m["tri"][k == n]
            if not len(tri):
                continue
            mp, a = vtkPolyDataMapper(), vtkActor()
            mp.SetInputData(self.surface(tri))
            mp.ScalarVisibilityOff()
            mp.SetResolveCoincidentTopologyToPolygonOffset()
            mp.SetRelativeCoincidentTopologyPolygonOffsetParameters(2, 2)
            if plane:
                mp.AddClippingPlane(plane)
            a.SetMapper(mp)
            q = a.GetProperty()
            if n < 0:
                q.SetInterpolationToPBR()
                q.SetMetallic(.92)
                q.SetRoughness(.40)
            else:
                c = [v / 255 for v in rgb(names[n])]
                q.SetInterpolationToPhong()
                q.SetColor(*c)
                q.SetAmbient(.70)
                q.SetDiffuse(.34)
                q.SetSpecular(0)
            self.ren.AddActor(a)
            self.actors.append((a, n < 0))
        runs = m["edges"]
        if runs:
            conn, at = [], 0
            for r in runs:
                conn += [len(r), *range(at, at + len(r))]
                at += len(r)
            self.wire(np.concatenate(runs), conn, (.16, .17, .19), 1.15, plane)
        for pts, polys, alpha in self.blocks:
            pd, vp = vtkPolyData(), vtkPoints()
            vp.SetData(numpy_to_vtk(pts @ self.R.T, deep=1))
            pd.SetPoints(vp)
            pd.SetPolys(cells(np.column_stack((np.full(len(polys), 4), polys)).ravel()))
            mp, a = vtkPolyDataMapper(), vtkActor()
            mp.SetInputData(pd)
            a.SetMapper(mp)
            q = a.GetProperty()
            q.SetColor(*((.36, .38, .41) if alpha > .3 else (.62, .64, .66)))
            q.SetAmbient(.45)
            q.SetDiffuse(.6)
            q.SetSpecular(0)
            q.SetOpacity(alpha)
            self.ren.AddActor(a)
            ring = np.array([p for f in polys for p in (f[0], f[1], f[1], f[2], f[2], f[3], f[3], f[0])]).reshape(-1, 2)
            self.wire(pts @ self.R.T, np.column_stack((np.full(len(ring), 2), ring)).ravel(), (.30, .31, .33), .8, None)
        if plane:
            self.fill_cut(plane)

    def wire(self, pts, conn, colour, wide, plane):
        vp, pd, mp, a = vtkPoints(), vtkPolyData(), vtkPolyDataMapper(), vtkActor()
        vp.SetData(numpy_to_vtk(pts, deep=1))
        pd.SetPoints(vp)
        pd.SetLines(cells(conn))
        mp.SetInputData(pd)
        mp.SetResolveCoincidentTopologyToPolygonOffset()
        mp.SetRelativeCoincidentTopologyLineOffsetParameters(-1, -4)
        if plane:
            mp.AddClippingPlane(plane)
        a.SetMapper(mp)
        a.GetProperty().SetColor(*colour)
        a.GetProperty().SetLighting(False)
        self.wires.append((a, wide))
        self.ren.AddActor(a)

    # ---------- cutting it open ----------
    def plane(self):
        if self.cut is None:
            return None
        a, sign = self.cut
        o = np.zeros(3)
        o[a] = self.lo[a] + (self.hi[a] - self.lo[a]) * self.cut_at
        n = np.zeros(3)
        n[a] = sign
        p = vtkPlane()
        p.SetOrigin(*o)
        p.SetNormal(*n)
        return p

    def fill_cut(self, plane):
        clean, cut, tri = vtkCleanPolyData(), vtkCutter(), vtkContourTriangulator()
        clean.SetInputData(self.full)
        clean.SetTolerance(1e-7)
        cut.SetInputConnection(clean.GetOutputPort())
        cut.SetCutFunction(plane)
        tri.SetInputConnection(cut.GetOutputPort())
        mp, a = vtkPolyDataMapper(), vtkActor()
        mp.SetInputConnection(tri.GetOutputPort())
        mp.ScalarVisibilityOff()
        a.SetMapper(mp)
        a.GetProperty().SetColor(*(v / 255 for v in rgb("#8B9095")))
        a.GetProperty().SetLighting(False)
        self.ren.AddActor(a)
        em, e = vtkPolyDataMapper(), vtkActor()
        em.SetInputConnection(cut.GetOutputPort())
        em.ScalarVisibilityOff()
        e.SetMapper(em)
        e.GetProperty().SetColor(.1, .1, .11)
        e.GetProperty().SetLighting(False)
        self.wires.append((e, 1.6))
        self.ren.AddActor(e)

    def section(self, on, at=.5):
        """Cut the part open across the direction that faces you most."""
        if on and self.cut is None and self.part:
            way = self.way()
            a = int(np.argmax(np.abs(way) * np.array((1, 1, .55))))
            self.cut = (a, -1.0 if way[a] > 0 else 1.0)
        elif not on:
            self.cut = None
        self.cut_at = at
        if self.part:
            self.set_floor()
            self.build()
            self.refresh()

    # ---------- colour ----------
    def paint(self, roles, redraw=True):
        """Colour faces: {face number: "#rrggbb"}. Everything else is metal."""
        if self.mesh is None or roles == self.painted:
            return
        self.painted = dict(roles)
        self.build()
        if redraw:
            self.refresh()

    def set_blocks(self, boxes):
        """Vice jaws and bar stock: [(corner, corner, opacity)] in part coordinates, square to the part's axes."""
        out = []
        for a, b, alpha in boxes:
            a, b = np.minimum(a, b), np.maximum(a, b)
            c = np.array([(x, y, z) for z in (a[2], b[2]) for y in (a[1], b[1]) for x in (a[0], b[0])], float)
            out.append((c, np.array([(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]), alpha))
        self.blocks = out
        self.build()
        self.refresh()

    # ---------- camera ----------
    def way(self):
        a, e = math.radians(self.az), math.radians(self.el)
        return np.array((math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)))

    def frame(self):
        """(direction towards the eye, right, up)"""
        a, w = math.radians(self.az), self.way()
        right = np.array((-math.sin(a), math.cos(a), 0.0))
        return w, right, np.cross(w, right)

    def state(self):
        return self.az, self.el, self.focus.copy(), self.s

    def fitted(self, az, el, pts=None, room=1.30):
        """The state that shows the given points with space around them for balloons."""
        keep = self.state()
        self.az, self.el = az, el
        pts = self.mesh["pts"] if pts is None else np.atleast_2d(pts)
        w, r, u = self.frame()
        a, b = pts @ r, pts @ u
        shape = max(self.width(), 1) / max(self.height(), 1)
        s = max(np.ptp(b) / 2, np.ptp(a) / 2 / shape, 1e-3) * room
        f = (a.max() + a.min()) / 2 * r + (b.max() + b.min()) / 2 * u + (pts @ w).mean() * w
        self.az, self.el, self.focus, self.s = keep
        return az, el, f, s

    def everything(self):
        """The part, with the jaws and the bar when they are on show."""
        around = [c @ self.R.T for c, *_ in self.blocks]
        if self.part.family == "turned":                # sizes are drawn at the corners of the box around it, which stand clear of a round part
            lo, hi = self.part.lo, self.part.hi
            around.append(np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) @ self.R.T)
        return np.concatenate([self.mesh["pts"]] + around)

    def view(self, name="corner", fly=True):
        self.before = None
        if self.part:
            self.go(*self.fitted(*VIEWS[name], self.everything()), fly=fly)

    def fit(self):
        self.before = None
        if self.part:
            self.go(*self.fitted(self.az, self.el, self.everything()))

    def look_at(self, features, close=False):
        """Fly to one or more features, from a side they can be seen from."""
        features = [f for f in features if f]
        if not features or not self.part:
            return
        pts = [edge_points(e.edge) for f in features for i in f.faces for e in self.part.faces[i].edges] or [np.array([f.at for f in features], float)]
        self.look_from(np.concatenate(pts), features[0], close)

    def look_from(self, pts, f=None, close=False):
        pts = pts @ self.R.T
        az, el = self.az, self.el
        if f is not None and f.kind not in ("bend", "corner", "fillet", "round", "diameter", "taper", "sharp_corner"):
            axis = self.R @ unit(np.array(f.axis, float))
            here = self.way()
            if f.info.get("through") and axis @ here < 0:
                axis = -axis
            if axis @ here < .35:                       # it faces away: walk round to it
                az = math.degrees(math.atan2(axis[1], axis[0])) + 28 if math.hypot(axis[0], axis[1]) > .2 else self.az
                el = min(max(math.degrees(math.asin(axis[2])) * .65 + (18 if abs(axis[2]) < .5 else 0), -65), 60)
        a, e, c, s = self.fitted(az, el, pts, 2.6 if close else 4.0)
        _, _, mid, whole = self.fitted(az, el)
        s = min(max(s, whole * (.30 if close else .42)), whole)
        t = min((1 - s / whole) / .45, 1)                   # little zoom, little shift: the part must not slide out of the picture
        c = t * c + (1 - t) * mid
        self.before = self.before or (self.end if self.fly.state() == self.fly.State.Running else self.state())     # a flight cut short must not become the place to return to
        self.go(a, e, c, s)

    def back(self):
        """Return to where the view was before it flew to a feature, unless the user has moved it since."""
        if self.before:
            self.go(*self.before)
            self.before = None

    def go(self, az, el, focus, s, fly=True):
        self.fly.stop()
        if not fly or not self.isVisible() or not theme.moving():
            self.az, self.el, self.focus, self.s = az, el, np.asarray(focus, float), s
            self.refresh()
            return
        turn = (az - self.az + 180) % 360 - 180
        self.start, self.end = self.state(), (self.az + turn, el, np.asarray(focus, float), s)
        self.fly.start()

    def fly_step(self, t):
        a, b = self.start, self.end
        mix = lambda p, q: (1 - t) * p + t * q
        self.az, self.el, self.focus, self.s = mix(a[0], b[0]), mix(a[1], b[1]), mix(a[2], b[2]), math.exp(mix(math.log(a[3]), math.log(b[3])))
        self.refresh(t >= 1)

    def project(self, pts):
        """Part coordinates to window coordinates, and pixels per millimetre at each point."""
        p = np.atleast_2d(np.asarray(pts, float)) @ self.R.T
        w, r, u = self.frame()
        d = p - self.focus
        k = self.height() / 2 / LENS / np.maximum(self.s / LENS - d @ w, self.s * .02)
        return np.column_stack((self.width() / 2 + (d @ r) * k, self.height() / 2 - (d @ u) * k)), k

    def to_screen(self, p):
        return QPointF(*map(float, self.project(p)[0][0]))

    # ---------- rendering ----------
    def refresh(self, good=None):
        """Draw the part again. While it moves the shading is quick, and it is done properly as soon as it stops."""
        if not self.part:
            return self.update()
        good = good if good is not None else self.drag is None and self.fly.state() != QVariantAnimation.State.Running
        ratio = self.devicePixelRatioF()
        w, h = max(round(self.width() * ratio), 8), max(round(self.height() * ratio), 8)
        way, _, up = self.frame()
        night = theme.dark()
        shine = min(max((self.el - 40) / 30, 0), 1)                     # a face looking straight up would glare
        tone = np.array((.74, .75, .765) if night else (.70, .712, .725)) * (1 - .22 * shine)
        self.key.SetIntensity(.80 - .40 * shine)
        for a, metal in self.actors:
            if metal:
                a.GetProperty().SetColor(*tone)
        for a, wide in self.wires:
            a.GetProperty().SetLineWidth(wide * ratio)
        self.ren.SetPass(self.fine if good else None)
        self.ren.SetEnvironmentUp(0, 0, 1)
        self.ren.SetEnvironmentRight(*np.cross((0, 0, 1), self.frame()[0] if abs(self.el) < 89 else (1, 0, 0)))
        eye = self.focus + way * self.s / LENS
        for ren in (self.ren, self.floor_ren):
            c = ren.GetActiveCamera()
            c.SetFocalPoint(*self.focus)
            c.SetPosition(*eye)
            c.SetViewUp(*up)
            c.SetViewAngle(18)
            ren.ResetCameraClippingRange()
        for win, show in ((self.floor_win, self.el > 2), (self.win, True)):
            if win.GetSize() != (w, h):
                win.SetSize(w, h)
            if show:
                win.Render()
        px = grab(self.win, w, h)
        self.image = picture(px, ratio)
        self.shadow_px = None
        if self.el > 2:
            sh = grab(self.floor_win, w, h)
            self.shadow_px = picture(sh, ratio)
        if not good:
            self.rest.start()
        self.see()
        self.update()

    def resizeEvent(self, _):
        self.refresh(False)

    def see(self):
        """Which place each balloon should point at, so that it touches metal you can see."""
        eye = self.focus + self.way() * self.s / LENS
        for m in self.marks:
            m.hidden, m.spot = True, m.spots[0]
            for s in m.spots[:40]:
                if self.clear_to(self.R @ s, eye):
                    m.hidden, m.spot = False, s
                    break

    def clear_to(self, p, eye):
        t, x, pc, sub, cell = mutable(0.0), [0.0] * 3, [0.0] * 3, mutable(0), mutable(0)
        d = eye - p
        a = p + d / np.linalg.norm(d) * self.size_ * 2e-3
        return not self.locator.IntersectWithLine(a, eye, 1e-9, t, x, pc, sub, cell)

    def backdrop(self):
        """Lit in the middle and exactly the page colour at the frame, so the frame only shows where the part crosses it."""
        key = (self.width(), self.height(), theme.dark())
        if getattr(self, "back_key", None) != key:
            w, h = max(self.width() // 2, 2), max(self.height() // 2, 2)
            y, x = np.mgrid[0:h, 0:w]
            r = ((abs(x / (w - 1) - .5) * 2) ** 2.6 + (abs(y / (h - 1) - .5) * 2) ** 2.6) ** (1 / 2.6)
            r = r.clip(0, 1)
            r = (r * r * (3 - 2 * r))[..., None]
            a, b = np.array(rgb(theme.now["lit"])), np.array(rgb(theme.now["page"]))
            px = np.full((h, w, 4), 255, np.uint8)
            px[..., :3] = (a * (1 - r) + b * r + np.random.default_rng(1).normal(0, .5, (h, w, 1)) * (1 - r)).round().clip(0, 255)
            self.back_px, self.back_key = picture(px, 1.0), key
        return self.back_px

    # ---------- painting ----------
    def melt(self, q, e):
        """Everything fades into the page at the frame, so a part that runs past it is never cut off hard."""
        page, w, h = theme.colour("page"), float(self.width()), float(self.height())
        none = QColor(page)
        none.setAlpha(0)
        for box, a, b in ((QRectF(0, 0, e, h), QPointF(0, 0), QPointF(e, 0)), (QRectF(w - e, 0, e, h), QPointF(w, 0), QPointF(w - e, 0)),
                          (QRectF(0, 0, w, e), QPointF(0, 0), QPointF(0, e)), (QRectF(0, h - e, w, e), QPointF(0, h), QPointF(0, h - e))):
            g = QLinearGradient(a, b)
            g.setColorAt(0, page)
            g.setColorAt(1, none)
            q.fillRect(box, g)

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        full = QRectF(self.rect())
        q.drawImage(full, self.backdrop())
        if not self.part or not self.image:
            return
        if self.shadow_px:
            q.setOpacity(.80 if theme.dark() else .62)
            q.drawImage(full, self.shadow_px)
            q.setOpacity(1)
            self.melt(q, 60.0)
        q.drawImage(full, self.image)
        self.melt(q, 34.0)
        if self.dims:
            self.overall(q)
        self.metal = True
        for a, b, text, *_ in self.lines:
            self.measured(q, a, b, text)
        if self.tags:
            for f in self.part.features:
                if f.kind not in ("corner", "fillet", "round", "sharp_corner"):
                    self.words(q, self.to_screen(f.at) + QPointF(8, -8), f.id, 13)
        self.metal = False
        for text, at, way in self.letters:
            self.letter(q, text, at, way)
        self.balloons(q)
        if self.note:
            self.bar(q, self.note)

    def pens(self):
        """(line, halo). Beside the part lines are in the page's ink; on the metal they are always dark."""
        return (QColor(theme.INK), QColor("#F4F5F5")) if self.metal else (theme.colour("ink"), QColor(theme.now["page"]))

    def stroke(self, q, *pts, wide=1.0):
        """A thin line that stays readable over light and dark."""
        ink, halo = self.pens()
        halo.setAlphaF(.6)
        path = QPolygonF([p if isinstance(p, QPointF) else QPointF(*map(float, p)) for p in pts])
        q.setBrush(Qt.BrushStyle.NoBrush)
        for pen in (QPen(halo, 3.6), QPen(ink, wide)):
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            q.setPen(pen)
            q.drawPolyline(path)

    def words(self, q, at, text, size=15, centre=False, medium=True):
        f = theme.font(size, medium)
        m = QFontMetricsF(f)
        x = at.x() - (m.horizontalAdvance(text) / 2 if centre else 0)
        x = min(max(x, 6), max(self.width() - m.horizontalAdvance(text) - 6, 6))
        p = QPainterPath()
        p.addText(x, min(max(at.y() + m.capHeight() / 2, 16), self.height() - 6), f, text)
        ink, halo = self.pens()
        halo.setAlphaF(.82)
        pen = QPen(halo, 5)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        q.setPen(pen)
        q.setBrush(Qt.BrushStyle.NoBrush)
        q.drawPath(p)
        q.fillPath(p, ink)

    def head(self, q, tip, way, size=11):
        """A drafting arrow: long, thin and filled."""
        t = math.atan2(way.y(), way.x())
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(self.pens()[0])
        q.drawPolygon(QPolygonF([tip, *(tip - QPointF(size * math.cos(t + s), size * math.sin(t + s)) for s in (.16, -.16))]))

    def dimension(self, q, p, r, text, side):
        d = r - p
        n = math.hypot(d.x(), d.y())
        if n < 4:
            return self.words(q, p + QPointF(0, -18), text, centre=True) if text else None
        self.stroke(q, p, r)
        if n > 30:
            self.head(q, p, p - r)
            self.head(q, r, d)
        else:
            e = QPointF(d.x() / n * 16, d.y() / n * 16)
            self.stroke(q, p - e, p)
            self.stroke(q, r + e, r)
            self.head(q, p, e)
            self.head(q, r, -e)
        if text:
            w = QFontMetricsF(theme.font(15, True)).horizontalAdvance(text)
            away = QPointF(-d.y() / n, d.x() / n)
            if away.x() * side.x() + away.y() * side.y() < 0:
                away = -away
            self.words(q, (p + r) / 2 + away * (12 + abs(away.x()) * w / 2), text, centre=True)

    def measured(self, q, a, b, text):
        p, r = self.to_screen(a), self.to_screen(b)
        self.dimension(q, p, r, text, (p + r) / 2 - QPointF(self.width() / 2, self.height() / 2) + QPointF(0, -1))

    def overall(self, q):
        """Length, width and height around the outside, where a draughtsman would put them."""
        from ..core.dims import number
        lo, hi = self.part.lo, self.part.hi
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        mid = self.project(corners.mean(0))[0][0]
        axis = next((int(np.argmax(np.abs(f.axis))) for f in self.part.of("diameter")), None) if self.part.family == "turned" else None
        across = None
        for a in range(3):
            others, best = [b for b in range(3) if b != a], None
            if axis is not None and a != axis and across is not None:
                continue                                # a round part has one diameter, not a width and a height
            for i in (lo, hi):
                for j in (lo, hi):
                    for k, base in ((0, i), (1, j)):
                        p = lo.copy()
                        p[others[0]], p[others[1]] = i[others[0]], j[others[1]]
                        r = p.copy()
                        r[a] = hi[a]
                        out = np.zeros(3)
                        out[others[k]] = 1.0 if base is hi else -1.0
                        (s0, s1, t0, t1), _ = self.project([p, r, p + out, r + out])
                        step = (t0 + t1 - s0 - s1) / 2
                        ln = math.hypot(*step)
                        if math.hypot(*(s1 - s0)) < 36 or ln < 1e-6:
                            continue
                        c = (s0 + s1) / 2 - mid
                        lean = float(step @ c) / ln                     # how squarely it points away from the part
                        flat = ln / max(self.project([p])[1][0], 1e-9)  # how much of the offset can be seen
                        if flat < .28 or lean <= 0:
                            continue
                        z = (self.R @ out)[2]
                        score = lean + (60 if a != 2 and c[1] > 0 else 0) + (40 if a == 2 and c[0] > 0 else 0) - 30 * abs(z)
                        if best is None or score > best[0]:
                            best = (score, p, r, out, ln)
            if not best:
                continue
            _, p, r, out, ln = best
            if a != axis:
                across = a
            mm = lambda px: out * px / ln
            s = self.project([p + mm(5), p + mm(46), r + mm(5), r + mm(46), p + mm(38), r + mm(38)])[0]
            self.stroke(q, s[0], s[1])
            self.stroke(q, s[2], s[3])
            self.dimension(q, QPointF(*s[4]), QPointF(*s[5]), ("Ø" if axis is not None and a != axis else "") + number(hi[a] - lo[a], 2), QPointF(*(s[1] - s[0])))

    def letter(self, q, text, at, way):
        """A datum letter in its box on a short stem."""
        (p, e), k = self.project([at, np.asarray(at, float) + np.asarray(way, float)])
        d = e - p
        n = math.hypot(*d)
        d = d / n if n > .15 * k[0] else np.array((.6, -.8))
        c = p + d * 44
        self.stroke(q, p, c)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(theme.colour("ink"))
        s = np.array((-d[1], d[0]))
        q.drawPolygon(QPolygonF([QPointF(*p), QPointF(*(p + d * 10 + s * 6)), QPointF(*(p + d * 10 - s * 6))]))
        box = QRectF(c[0] - 12, c[1] - 12, 24, 24)
        q.setPen(QPen(theme.colour("ink"), 1.25))
        q.setBrush(theme.colour("page"))
        q.drawRect(box)
        q.setFont(theme.font(14, True))
        q.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def balloons(self, q):
        """Balloons stand clear of the part, each on a straight leader."""
        if not self.marks:
            return
        cloud = self.project(self.cloud @ self.R)[0]
        hull = shapely.convex_hull(shapely.multipoints(cloud))
        c = np.array(hull.centroid.coords[0])
        spots = [self.project(m.spot)[0][0] for m in self.marks]
        places = []
        for p in spots:
            d = p - c
            n = math.hypot(*d)
            d = d / n if n > 8 else np.array((0, -1.0))
            ray = hull.intersection(shapely.linestrings([p, p + d * 4000]))
            out = ray.length if not ray.is_empty else 0.0
            places.append(p + d * (out + 44))
        for _ in range(60):                             # push apart any that would touch
            moved = False
            for i in range(len(places)):
                for j in range(i):
                    d = places[i] - places[j]
                    n = math.hypot(*d)
                    if n < 42:
                        lead = places[i] + places[j] - spots[i] - spots[j]
                        side = np.array((-lead[1], lead[0])) / max(math.hypot(*lead), 1e-6)     # fan them out, so no leader runs through a balloon
                        side = side if side @ d > 1e-6 or abs(side @ d) <= 1e-6 and side[1] > 0 else -side
                        places[i], places[j], moved = places[i] + side * (43 - n) / 2, places[j] - side * (43 - n) / 2, True
                        for b in (places[i], places[j]):
                            b[0], b[1] = min(max(b[0], 22), self.width() - 22), min(max(b[1], 22), self.height() - 22)
            if not moved:
                break
        for m, p, b in zip(self.marks, spots, places):
            b[0], b[1] = min(max(b[0], 22), self.width() - 22), min(max(b[1], 22), self.height() - 22)
            m.box = QPointF(*b)
            self.stroke(q, p, b)
            q.setPen(QPen(theme.colour("page"), 1))
            q.setBrush(theme.colour("page" if m.hidden else "ink"))
            q.drawEllipse(QPointF(*p), 3, 3)
            if m.hidden:
                q.setPen(QPen(theme.colour("ink"), 1))
                q.drawEllipse(QPointF(*p), 2.5, 2.5)
            balloon(q, m.box, m.n, m.filled, hot=self.hot is not None and m.key == self.hot)

    def bar(self, q, text):
        f = theme.font(15)
        w = QFontMetricsF(f).horizontalAdvance(text)
        box = QRectF((self.width() - w) / 2 - 16, self.height() - 60, w + 32, 40)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(theme.colour("ink"))
        q.drawRoundedRect(box, 6, 6)
        q.setFont(f)
        q.setPen(theme.colour("on"))
        q.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    # ---------- mouse and keys ----------
    def hit(self, pos):
        """(face number, point in part coordinates) under the pointer."""
        if self.locator is None or not self.part:
            return -1, None
        way, right, up = self.frame()
        eye = self.focus + way * self.s / LENS
        k = 2 * self.s / max(self.height(), 1)
        at = self.focus + right * (pos.x() - self.width() / 2) * k - up * (pos.y() - self.height() / 2) * k
        far = eye + (at - eye) / np.linalg.norm(at - eye) * (self.s / LENS + self.size_ * 4)
        near = eye
        for _ in range(12):                             # past anything that has been cut away
            t, x, pc, sub, cell = mutable(0.0), [0.0] * 3, [0.0] * 3, mutable(0), mutable(0)
            if not self.locator.IntersectWithLine(near, far, 1e-9, t, x, pc, sub, cell):
                return -1, None
            x = np.array(x)
            if self.cut is None or (x[self.cut[0]] - self.lo[self.cut[0]] - (self.hi - self.lo)[self.cut[0]] * self.cut_at) * self.cut[1] >= -1e-6:
                return int(self.mesh["owner"][int(cell)]), self.R.T @ x
            near = x + (far - eye) / np.linalg.norm(far - eye) * self.size_ * 1e-4
        return -1, None

    def over(self, pos):
        return next((m for m in self.marks if m.box is not None and math.hypot(m.box.x() - pos.x(), m.box.y() - pos.y()) < 16), None)

    def set_hot(self, key):
        if key != self.hot:
            self.hot = key
            self.update()

    def mousePressEvent(self, e):
        self.drag, self.was, self.button = e.position(), False, e.button()
        self.fly.stop()

    def mouseMoveEvent(self, e):
        if self.drag is None or not self.part:
            m = self.over(e.position())
            self.set_hot(m.key if m else None)
            self.setCursor(Qt.CursorShape.PointingHandCursor if m else Qt.CursorShape.ArrowCursor)
            return
        d = e.position() - self.drag
        if not self.was and math.hypot(d.x(), d.y()) < 4:
            return
        self.was, self.drag, self.before = True, e.position(), None
        if self.button == Qt.MouseButton.LeftButton and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.az -= d.x() * .35
            self.el = min(max(self.el + d.y() * .35, -89.9), 89.9)
        else:
            k = 2 * self.s / max(self.height(), 1)
            _, right, up = self.frame()
            self.focus = self.focus - right * d.x() * k + up * d.y() * k
        self.refresh(False)
        self.turned.emit()

    def mouseReleaseEvent(self, e):
        moved, pressed = self.was, self.drag is not None
        self.drag = None
        if pressed and not moved and e.button() == Qt.MouseButton.LeftButton and self.part:
            m = self.over(e.position())
            if m and m.key is not None:
                self.pressed.emit(m.key)
            else:
                self.picked.emit(*self.hit(e.position()))

    def leaveEvent(self, _):
        self.set_hot(None)

    def mouseDoubleClickEvent(self, _):
        self.fit()

    def wheelEvent(self, e):
        if not self.part:
            return
        self.before = None
        new = min(max(self.s * .9985 ** e.angleDelta().y(), self.size_ * .004), self.size_ * 3)
        p, m = e.position(), 2 * (self.s - new) / max(self.height(), 1)
        _, right, up = self.frame()
        self.focus = self.focus + right * (p.x() - self.width() / 2) * m - up * (p.y() - self.height() / 2) * m       # what is under the pointer stays there
        self.s = new
        self.refresh(False)

    def keyPressEvent(self, e):
        step = {Qt.Key.Key_Left: (-7, 0), Qt.Key.Key_Right: (7, 0), Qt.Key.Key_Up: (0, 7), Qt.Key.Key_Down: (0, -7)}.get(e.key())
        if step and self.part:
            self.az += step[0]
            self.el = min(max(self.el + step[1], -89.9), 89.9)
            self.refresh(False)
        elif e.key() == Qt.Key.Key_F:
            self.fit()
        else:
            super().keyPressEvent(e)
