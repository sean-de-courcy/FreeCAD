# SPDX-License-Identifier: LGPL-2.1-or-later
"""Entering and leaving a sketch (design 1.7): the view turns to face the sketch plane when a
sketch opens, and gets its camera back when the sketch closes, so a visit to a sketch does not
change the camera a later save writes.

Off with `BaseApp/Preferences/Shell/SketchFaceCamera` = false."""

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
        if not _is_sketch(vp) or not util.prefs().GetBool("SketchFaceCamera", True):
            return
        view = _view_of(vp)
        if view is None:
            return
        try:
            self._saved = (view, view.getCamera())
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
        if self._saved is None or not self._turned or util.in_edit() is None:
            return
        Gui.SendMsgToActiveView("ViewFit")
        # the dialog card covers the view's left: the sketch goes beside it
        try:
            view = self._saved[0]
            card = self.shell.card
            area = card.parentWidget()
            if not card.isVisible() or area.width() < 200:
                return
            covered = card.geometry().right() + 10
            free = 1.0 - covered / float(area.width())
            if free < 0.35 or covered <= 0:
                return
            cam = view.getCameraNode()
            if not hasattr(cam, "height"):
                return  # a perspective camera: the fit alone
            from pivy import coin

            height = cam.height.getValue() / free
            cam.height.setValue(height)
            width = height * max(1.0, area.width() / float(max(1, area.height())))
            right = cam.orientation.getValue().multVec(coin.SbVec3f(1, 0, 0))
            shift = -width * (covered / float(area.width())) / 2.0
            pos = cam.position.getValue()
            cam.position.setValue(pos[0] + right[0] * shift, pos[1] + right[1] * shift, pos[2] + right[2] * shift)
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
