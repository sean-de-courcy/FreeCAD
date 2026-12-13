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
