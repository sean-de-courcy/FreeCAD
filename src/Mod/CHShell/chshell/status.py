# SPDX-License-Identifier: LGPL-2.1-or-later
"""The status bar (design 1.9): the selection readout stays where it is, and a click on it
opens the Measure panel."""

import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import util


class Status(QtCore.QObject):
    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self.label = None
        self._hook()
        # the readout label is made by the Measure module, which may load later
        self._retry = QtCore.QTimer(self)
        self._retry.setInterval(2000)
        self._retry.timeout.connect(self._hook)
        self._retry.start()

    @util.guarded
    def _hook(self):
        if self.label is not None and util.alive(self.label):
            self._retry.stop()
            return
        bar = util.main_window().statusBar()
        for label in bar.findChildren(QtWidgets.QLabel):
            if label.objectName() == "rightSideLabel" or label.property("quickMeasure"):
                self.label = label
                label.setCursor(QtCore.Qt.PointingHandCursor)
                label.installEventFilter(self)
                if not label.toolTip():
                    label.setToolTip(util.tr("Click to open the Measure panel"))
                return

    def eventFilter(self, obj, event):
        if obj is self.label and event.type() == QtCore.QEvent.MouseButtonRelease:
            if event.button() == QtCore.Qt.LeftButton and self.shell.rail is not None:
                if not self.shell.rail.is_open("measure"):
                    self.shell.rail.open("measure")
        return False
