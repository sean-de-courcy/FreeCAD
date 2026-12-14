# SPDX-License-Identifier: LGPL-2.1-or-later
"""Entering and leaving a sketch (design 1.7). By default the camera stays where it is, as in
Onshape (ops#1397 V4, Ward 12-11: "No, as Onshape"): View normal to sketch (N, the sketch bar, a
sketch row's menu) turns the view on demand.

An option, `BaseApp/Preferences/Shell/SketchFaceCamera` = true: the view turns to face the
sketch plane when a sketch opens, fits the sketch beside the card, and gets its camera back
when the sketch closes."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore

from . import util


def _is_sketch(vp):
    try:
        return vp.Object.isDerivedFrom("Sketcher::SketchObject")
    except Exception:
        return False


def _view_of(vp):
    try:
        # the view the edit runs in: the top parent's document when the sketch is edited
        # through a link from another document
        gdoc = None
        try:
            gdoc = Gui.editDocument()
        except Exception:
            gdoc = None
        if gdoc is None:
            gdoc = Gui.getDocument(vp.Object.Document.Name)
        view = gdoc.ActiveView
        return view if hasattr(view, "getCamera") else None
    except Exception:
        return None


class _Observer:
    def __init__(self, flow):
        self.flow = flow

    def slotInEdit(self, vp):
        self.flow.entered(vp)

    def slotResetEdit(self, vp):
        self.flow.left(vp)


class SketchFlow(QtCore.QObject):
    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self._saved = None  # (view, camera text) of the sketch being edited
        self._sketch = None
        self._turned = False
        self._observer = _Observer(self)
        Gui.addDocumentObserver(self._observer)
        QtCore.QCoreApplication.instance().aboutToQuit.connect(self._quit)

    def _quit(self):
        try:
            Gui.removeDocumentObserver(self._observer)
        except Exception:
            pass

    @util.guarded
    def entered(self, vp):
        if not _is_sketch(vp) or not util.prefs().GetBool("SketchFaceCamera", False):
            return
        view = _view_of(vp)
        if view is None:
            return
        try:
            self._saved = (view, view.getCamera())
            self._sketch = vp.Object
        except Exception:
            self._saved = None
            return
        self._turned = False
        # after the edit is set up (its dialog, its own camera rules)
        QtCore.QTimer.singleShot(0, self._turn)

    @util.guarded
    def _turn(self):
        if self._saved is None or util.in_edit() is None:
            return
        if util.command_exists("Sketcher_ViewSketchNormal"):
            try:
                if Gui.Command.get("Sketcher_ViewSketchNormal").isActive():
                    Gui.runCommand("Sketcher_ViewSketchNormal", 0)
                    self._turned = True
                    # and the whole sketch in view (the camera comes back on leaving)
                    QtCore.QTimer.singleShot(900, self._fit)  # after the turn's animation
            except Exception:
                pass

    @util.guarded
    def _fit(self):
        """The sketch's own geometry in view, beside the dialog card (not the whole model:
        a small sketch on a large part stays large)."""
        if self._saved is None or not self._turned or util.in_edit() is None:
            return
        view, sketch = self._saved[0], self._sketch
        try:
            from pivy import coin

            cam = view.getCameraNode()
            if not hasattr(cam, "height"):
                return  # a perspective camera: Sketcher's own placing
            box = sketch.Shape.BoundBox
            if not box.isValid() or max(box.XLength, box.YLength, box.ZLength) < 1e-6:
                return  # nothing drawn yet
            to_world = sketch.getGlobalPlacement().multiply(sketch.Placement.inverse())
            rot = cam.orientation.getValue()
            right = rot.multVec(coin.SbVec3f(1, 0, 0))
            up = rot.multVec(coin.SbVec3f(0, 1, 0))
            xs, ys = [], []
            for x in (box.XMin, box.XMax):
                for y in (box.YMin, box.YMax):
                    for z in (box.ZMin, box.ZMax):
                        p = to_world.multVec(App.Vector(x, y, z))
                        xs.append(p.x * right[0] + p.y * right[1] + p.z * right[2])
                        ys.append(p.x * up[0] + p.y * up[1] + p.z * up[2])
            wide, tall = max(xs) - min(xs), max(ys) - min(ys)
            card = self.shell.card
            area = card.parentWidget()
            aspect = area.width() / float(max(1, area.height()))
            covered = (card.geometry().right() + 10) / float(max(1, area.width())) if card.isVisible() else 0.0
            if covered > 0.65:
                covered = 0.0
            free, margin = 1.0 - covered, 0.8
            if aspect >= 1.0:
                height = max(tall / margin, wide / (aspect * free * margin))
                seen = height * aspect
            else:
                height = max(tall * aspect / margin, wide / (free * margin))
                seen = height
            if height < 1e-6:
                return
            cx = (max(xs) + min(xs)) / 2.0 - seen * covered / 2.0
            cy = (max(ys) + min(ys)) / 2.0
            pos = cam.position.getValue()
            dx = cx - (pos[0] * right[0] + pos[1] * right[1] + pos[2] * right[2])
            dy = cy - (pos[0] * up[0] + pos[1] * up[1] + pos[2] * up[2])
            cam.position.setValue(
                pos[0] + right[0] * dx + up[0] * dy, pos[1] + right[1] * dx + up[1] * dy, pos[2] + right[2] * dx + up[2] * dy
            )
            cam.height.setValue(height)
        except Exception:
            pass

    @util.guarded
    def left(self, vp):
        # in this call, not later: a script may save right after it leaves the sketch
        saved, self._saved = self._saved, None
        if saved is None or not self._turned or not _is_sketch(vp):
            return
        view, camera = saved
        try:
            if util.alive(view) if hasattr(view, "metaObject") else True:
                view.setCamera(camera)
        except Exception:
            pass
