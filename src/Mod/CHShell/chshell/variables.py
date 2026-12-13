# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Variables panel of the rail (design 1.10). The table itself is the application's
variables view (names, expressions, uses, imports): the shell gives it a place that opens
and closes on a click instead of a dock."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import util


def variables_widget():
    try:
        w = Gui.Shell.variablesView()
        if w is not None:
            return w
    except Exception:
        pass
    mw = util.main_window()
    for w in mw.findChildren(QtWidgets.QWidget, "Variables"):
        if not isinstance(w, QtWidgets.QDockWidget):
            return w
    return None


class VariablesPanel(QtWidgets.QWidget):
    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.view = None
        self.missing = QtWidgets.QLabel(util.tr("The variables view is not available."), self)
        self.missing.setProperty("class", "ShellMuted")
        self.missing.setContentsMargins(8, 8, 8, 8)
        self.lay.addWidget(self.missing)
        self.lay.addStretch(1)

    def opened(self):
        if self.view is not None and util.alive(self.view):
            return
        view = variables_widget()
        if view is None:
            return
        self.view = view
        self.missing.hide()
        view.setParent(self)
        view.setMinimumWidth(0)
        self.lay.insertWidget(0, view, 1)
        view.show()
