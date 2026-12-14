# SPDX-License-Identifier: LGPL-2.1-or-later
"""The left panel: lists only, one set per context (design 1.3). Never the tree."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import assembly, drawing, features, parts, util
from . import context as C


class _SelectionObserver:
    def __init__(self, panel):
        self.panel = panel

    def addSelection(self, *_a):
        self.panel.selection_changed()

    def removeSelection(self, *_a):
        self.panel.selection_changed()

    def setSelection(self, *_a):
        self.panel.selection_changed()

    def clearSelection(self, *_a):
        self.panel.selection_changed()


class LeftPanel(QtWidgets.QWidget):
    def __init__(self, shell):
        super().__init__(shell.splitter)
        self.setObjectName("ShellLeftPanel")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setMinimumWidth(180)
        self.shell = shell
        self.ctx = shell.ctx
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.stack = QtWidgets.QStackedWidget(self)
        lay.addWidget(self.stack)

        self.studio_page = QtWidgets.QSplitter(QtCore.Qt.Vertical, self.stack)
        self.studio_page.setChildrenCollapsible(False)
        self.studio_page.setHandleWidth(1)
        self.features = features.FeaturesView(shell, self.studio_page)
        self.parts = parts.PartsView(shell, self.studio_page)
        self.studio_page.addWidget(self.features)
        self.studio_page.addWidget(self.parts)
        self.studio_page.setStretchFactor(0, 3)
        self.studio_page.setStretchFactor(1, 1)
        self.stack.addWidget(self.studio_page)

        self.assembly = assembly.AssemblyView(shell, self.stack)
        self.stack.addWidget(self.assembly)
        self.drawing = drawing.DrawingView(shell, self.stack)
        self.stack.addWidget(self.drawing)
        drawing.register_commands(shell)

        self.sync = util.Later(self._sync_selection, self, 0)
        self._observer = _SelectionObserver(self)
        try:
            Gui.Selection.addObserver(self._observer, 0)
        except Exception:
            Gui.Selection.addObserver(self._observer)
        self.ctx.changed.connect(self.follow)
        self.ctx.stateChanged.connect(self._rebuild_current)
        self.ctx.dirty.connect(self._dirty)
        self.follow()

    @util.guarded
    def follow(self, *_a):
        ctx = self.ctx
        name = ctx.name
        if name in (C.PART_STUDIO, C.SKETCH):
            studio = "" if ctx.tab in ("", "*") else ctx.tab
            self.stack.setCurrentWidget(self.studio_page)
            self.setVisible(True)
            self.features.set_studio(ctx.doc, studio)
            self.parts.set_studio(ctx.doc, studio)
        elif name == C.ASSEMBLY:
            self.stack.setCurrentWidget(self.assembly)
            self.setVisible(True)
            self.assembly.set_assembly(ctx.doc, ctx.tab)
        elif name == C.DRAWING:
            self.stack.setCurrentWidget(self.drawing)
            self.setVisible(True)
            self.drawing.set_page(ctx.doc, ctx.tab)
        else:
            self.setVisible(False)

    def _dirty(self, doc_name):
        if doc_name and doc_name != self.ctx.doc:
            return
        self._rebuild_current()

    def _rebuild_current(self):
        if not self.isVisible():
            return
        current = self.stack.currentWidget()
        if current is self.studio_page:
            self.features.rebuild()
            self.parts.rebuild()
        elif current is self.assembly:
            self.assembly.rebuild()
        elif current is self.drawing:
            self.drawing.rebuild()

    def showEvent(self, event):
        super().showEvent(event)
        self._rebuild_current()

    def selection_changed(self):
        self.sync()

    def _selected_names(self):
        doc = self.ctx.document()
        names = set()
        if doc is None:
            return names
        try:
            for sel in Gui.Selection.getSelectionEx(doc.Name, 0):
                names.add(sel.Object.Name)
                for sub in sel.SubElementNames or []:
                    for part in sub.split(".")[:-1]:
                        if part:
                            names.add(part)
        except Exception:
            pass
        return names

    def _part_names(self):
        """The parts the selection highlights in the Parts list: a face, an edge or a vertex
        highlights its part; a whole feature does not, a whole part does."""
        doc = self.ctx.document()
        names = set()
        if doc is None:
            return names
        try:
            for sel in Gui.Selection.getSelectionEx(doc.Name, 0):
                subs = [s for s in (sel.SubElementNames or []) if s]
                if not subs:
                    names.add(sel.Object.Name)
                for sub in subs:
                    path = sub.split(".")
                    if path[-1]:  # an element: every object on the way to it
                        names.add(sel.Object.Name)
                        names.update(p for p in path[:-1] if p)
                    else:  # a whole object: itself only
                        inner = [p for p in path if p]
                        names.add(inner[-1] if inner else sel.Object.Name)
        except Exception:
            pass
        return names

    def _sync_selection(self):
        if not self.isVisible():
            return
        current = self.stack.currentWidget()
        if current is self.studio_page:
            self.features.sync_selection()
            self.parts.sync_selection(self._part_names())
        elif current is self.assembly:
            self.assembly.sync_selection(self._selected_names())
        elif current is self.drawing:
            self.drawing.sync_selection(self._selected_names())
