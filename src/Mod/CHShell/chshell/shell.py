# SPDX-License-Identifier: LGPL-2.1-or-later
"""The shell: the window's layout around the 3D view (design note section 1).

    document strip
    Documents page | context bar + (left panel | view area | right panel | rail)
    tab strip

`Shell` builds the layout once, puts the main window's MDI area inside it and owns the
pieces. A piece that fails to build is left out and reported; the window still comes up."""

import traceback

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import context as C
from . import style, util


class ViewArea(QtWidgets.QWidget):
    """Holds the MDI area. Tells the card where the view's top-left corner is."""

    moved = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ShellViewArea")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.moved.emit()

    def moveEvent(self, event):
        super().moveEvent(event)
        self.moved.emit()

    def showEvent(self, event):
        super().showEvent(event)
        self.moved.emit()


class Shell(QtCore.QObject):
    def __init__(self):
        mw = util.main_window()
        super().__init__(mw)
        self.mw = mw
        self.card = self.rail = self.left = self.documents = self.search = self.menus = self.status = None
        self.ctx = C.Context(self)
        self.pieces = {}
        self._build()
        self.ctx.changed.connect(self._context_changed)
        self.ctx.stateChanged.connect(self._state_changed)
        QtWidgets.QApplication.instance().aboutToQuit.connect(self._quit)
        self.ctx.refresh()
        self._context_changed(self.ctx.name)

    # -- construction -------------------------------------------------------------
    def _piece(self, name, make):
        try:
            self.pieces[name] = make()
        except Exception:
            self.pieces[name] = None
            App.Console.PrintError("chshell: %s failed to build:\n%s\n" % (name, traceback.format_exc()))
        return self.pieces[name]

    def _build(self):
        from . import strips, toolbar

        mw = self.mw
        mdi = mw.centralWidget()
        self.mdi = mdi

        self.root = QtWidgets.QWidget()
        self.root.setObjectName("ShellRoot")
        self.root.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        outer = QtWidgets.QVBoxLayout(self.root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.doc_strip = strips.DocumentStrip(self.ctx, self.root)
        self.doc_strip.homeRequested.connect(self.show_documents)
        outer.addWidget(self.doc_strip)

        # Both pages stay shown and the current one is raised: a new 3D view is activated by
        # being shown, so the MDI area must never be hidden behind the Documents page
        self.stack = QtWidgets.QStackedWidget(self.root)
        self.stack.layout().setStackingMode(QtWidgets.QStackedLayout.StackAll)
        outer.addWidget(self.stack, 1)

        # the workspace
        self.workspace = QtWidgets.QWidget(self.stack)
        self.workspace.setObjectName("ShellWorkspace")
        self.workspace.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        work = QtWidgets.QVBoxLayout(self.workspace)
        work.setContentsMargins(0, 0, 0, 0)
        work.setSpacing(0)
        self.bar = toolbar.ContextBar(self.ctx, self.workspace)
        work.addWidget(self.bar)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        work.addLayout(row, 1)
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal, self.workspace)
        self.splitter.setObjectName("ShellSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(1)
        row.addWidget(self.splitter, 1)

        self.left = self._piece("left panel", lambda: self._make_left())
        if self.left is not None:
            self.splitter.addWidget(self.left)

        self.view_area = ViewArea(self.splitter)
        self.splitter.addWidget(self.view_area)

        self.rail = self._piece("rail", lambda: self._make_rail())
        if self.rail is not None:
            self.splitter.addWidget(self.rail.panel)
            row.addWidget(self.rail)

        self.splitter.setStretchFactor(self.splitter.indexOf(self.view_area), 1)

        # the Documents page
        self.documents = self._piece("documents page", lambda: self._make_documents())
        if self.documents is not None:
            self.stack.addWidget(self.documents)
        self.stack.addWidget(self.workspace)

        self.tab_strip = strips.TabStrip(self.ctx, self.root)
        outer.addWidget(self.tab_strip)

        # the main window's own widgets: out with the old layout
        direct = QtCore.Qt.FindDirectChildrenOnly
        for tb in mw.findChildren(QtWidgets.QToolBar, options=direct):
            if hasattr(Gui, "Shell"):
                mw.removeToolBar(tb)
            tb.hide()
            tb.toggleViewAction().setVisible(False)
        for dock in mw.findChildren(QtWidgets.QDockWidget, options=direct):
            dock.hide()

        # the MDI area moves from the main window into the view area
        taken = mw.takeCentralWidget()
        if taken is not None:
            mdi = taken
        self.view_area.layout().addWidget(mdi)
        mdi.show()
        mw.setCentralWidget(self.root)
        try:
            mdi.subWindowActivated.connect(self.ctx.poke)
        except Exception:
            pass

        self.apply_style()

        from . import commands, menus, search

        commands.register(self)
        self.search = self._piece("search", lambda: search.CommandSearch(self))
        self.menus = self._piece("menus", lambda: menus.Menus(self))
        if self.search is not None:
            bar = mw.menuBar()
            if bar.isNativeMenuBar() and QtCore.QSysInfo.productType() in ("macos", "osx"):
                self.doc_strip.layout().addWidget(self.search.edit)
            else:
                holder = QtWidgets.QWidget(bar)
                h = QtWidgets.QHBoxLayout(holder)
                h.setContentsMargins(0, 2, 8, 2)
                h.addWidget(self.search.edit)
                for corner in (QtCore.Qt.TopLeftCorner, QtCore.Qt.TopRightCorner):
                    old = bar.cornerWidget(corner)
                    if old is not None:
                        old.hide()
                bar.setCornerWidget(holder, QtCore.Qt.TopRightCorner)
                holder.show()

        self.card = self._piece("dialog card", lambda: self._make_card())
        self.status = self._piece("status", lambda: self._make_status())
        self._piece("sketch", lambda: self._make_sketch())
        self._restore_widths()
        self.splitter.splitterMoved.connect(lambda *_a: self._save_widths())

    def _make_left(self):
        from . import panel

        return panel.LeftPanel(self)

    def _make_rail(self):
        from . import rail

        return rail.Rail(self)

    def _make_documents(self):
        from . import documents

        return documents.DocumentsPage(self)

    def _make_card(self):
        from . import card

        return card.Card(self)

    def _make_status(self):
        from . import status

        return status.Status(self)

    def _make_sketch(self):
        from . import sketch

        return sketch.SketchFlow(self)

    def apply_style(self):
        sheet = style.sheet()
        self.root.setStyleSheet(sheet)
        self.mw.menuBar().setStyleSheet(
            "#ShellSearch { border: 1px solid %(line)s; border-radius: 4px; padding: 3px 8px;"
            " background: %(bg)s; color: %(text)s; min-width: 240px; }"
            "#ShellSearch:focus { border-color: %(accent)s; }" % style.colors()
        )

    # -- layout memory (user.cfg only) ------------------------------------------------
    def _restore_widths(self):
        p = util.prefs()
        left = max(180, min(600, p.GetInt("LeftWidth", 250)))
        right = max(220, min(700, p.GetInt("RightWidth", 320)))
        sizes = []
        for i in range(self.splitter.count()):
            w = self.splitter.widget(i)
            if w is self.left:
                sizes.append(left)
            elif self.rail is not None and w is self.rail.panel:
                sizes.append(right)
            else:
                sizes.append(2000)
        self.splitter.setSizes(sizes)

    def _save_widths(self):
        p = util.prefs()
        if self.left is not None and self.left.isVisible():
            p.SetInt("LeftWidth", self.left.width())
        if self.rail is not None and self.rail.panel.isVisible():
            p.SetInt("RightWidth", self.rail.panel.width())

    # -- reactions ---------------------------------------------------------------------
    @util.guarded
    def _context_changed(self, name):
        documents = name == C.DOCUMENTS
        if documents and self.documents is not None:
            self.documents.show()
            self.stack.setCurrentWidget(self.documents)
            self.documents.shown()
        else:
            self.stack.setCurrentWidget(self.workspace)
            if self.documents is not None:
                self.documents.left()
                self.documents.hide()
        self.tab_strip.setVisible(not documents)
        self._title()
        if self.card is not None:
            self.card.sync()

    def workspace_shown(self):
        return self.stack.currentWidget() is self.workspace

    @util.guarded
    def _state_changed(self):
        self._title()

    def _title(self):
        doc = self.ctx.document()
        app = QtWidgets.QApplication.applicationName() or "FreeCAD-CH"
        if doc is None or self.ctx.name == C.DOCUMENTS:
            self.mw.setWindowTitle(app)
            return
        try:
            modified = bool(Gui.getDocument(doc.Name).Modified)
        except Exception:
            modified = False
        self.mw.setWindowTitle("%s%s - %s" % ("* " if modified else "", doc.Label, app))

    # -- actions the menus and strips call -----------------------------------------------
    @util.guarded
    def show_documents(self):
        if util.in_edit() is not None or Gui.Control.activeDialog():
            util.status(util.tr("Finish the open dialog first"))
            return
        self.ctx.set_home(True)

    @util.guarded
    def show_workspace(self):
        self.ctx.set_home(False)

    @util.guarded
    def close_active_document(self):
        from . import strips

        if self.ctx.doc and self.ctx.name != C.DOCUMENTS:
            strips.close_document(self.ctx.doc)
            self.ctx.poke()

    def dock_of(self, name):
        return self.mw.findChild(QtWidgets.QDockWidget, name)

    def _quit(self):
        self.ctx.shutdown()
