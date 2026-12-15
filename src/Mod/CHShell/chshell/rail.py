# SPDX-License-Identifier: LGPL-2.1-or-later
"""The right-edge rail (design 1.10, 1.9): a stack of icons; a click opens that panel beside
the view and a second click gives the width back."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import util
from . import context as C


class _Panel(QtWidgets.QWidget):
    """The area the rail's panels open in: a title row and the panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ShellRightPanel")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setMinimumWidth(220)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(0, 0, 4, 0)
        self.title = QtWidgets.QLabel(self)
        self.title.setProperty("class", "ShellHeader")
        head.addWidget(self.title, 1)
        self.close_button = QtWidgets.QToolButton(self)
        self.close_button.setProperty("class", "ShellFlat")
        self.close_button.setText("✕")
        self.close_button.setToolTip(util.tr("Close the panel"))
        head.addWidget(self.close_button)
        lay.addLayout(head)
        self.stack = QtWidgets.QStackedWidget(self)
        lay.addWidget(self.stack, 1)


class Rail(QtWidgets.QWidget):
    def __init__(self, shell):
        super().__init__(shell.workspace)
        self.setObjectName("ShellRail")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setFixedWidth(34)
        self.shell = shell
        self.ctx = shell.ctx
        self.panel = _Panel(shell.splitter)
        self.panel.hide()
        self.panel.close_button.clicked.connect(util.guarded(lambda _c=False: self.close()))
        self.buttons = {}
        self.pages = {}
        self.makers = {}
        self.titles = {}
        self.current = ""
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(3, 6, 3, 6)
        lay.setSpacing(4)
        self._add("variables", "x=", util.tr("Variables"), util.tr("The document's variables"), self._make_variables)
        self._add("measure", "↦", util.tr("Measure"), util.tr("Measure the selection ([)"), self._make_measure)
        self._add(
            "configurations",
            "▤",
            util.tr("Configurations"),
            util.tr("The part studio's configurations: its inputs and the values they configure"),
            self._make_configurations,
        )
        lay.addStretch(1)
        self.ctx.changed.connect(self._context_changed)

    def _add(self, name, glyph, title, tip, maker):
        b = QtWidgets.QToolButton(self)
        b.setProperty("class", "ShellFlat")
        b.setObjectName("ShellRail_" + name)
        b.setText(glyph)
        b.setToolTip(tip)
        b.setCheckable(True)
        b.setFixedSize(28, 28)
        b.clicked.connect(util.guarded(lambda _c=False, n=name: self.toggle(n)))
        self.layout().addWidget(b)
        self.buttons[name] = b
        self.makers[name] = maker
        self.titles[name] = title

    # -- panels ---------------------------------------------------------------------------
    def _make_variables(self):
        from . import variables

        return variables.VariablesPanel(self.shell, self.panel.stack)

    def _make_measure(self):
        from . import measure

        return measure.MeasurePanel(self.shell, self.panel.stack)

    def _make_configurations(self):
        from . import configurations

        return configurations.ConfigurationsPage(self.shell, self.panel.stack)

    def page(self, name):
        """The panel of `name` if it was made and is alive, else None."""
        page = self.pages.get(name)
        return page if page is not None and util.alive(page) else None

    def toggle(self, name):
        if self.current == name and self.panel.isVisible():
            self.close()
        else:
            self.open(name)

    def open(self, name):
        if name not in self.makers:
            return
        page = self.pages.get(name)
        if page is None or not util.alive(page):
            try:
                page = self.makers[name]()
            except Exception as err:
                import traceback

                App.Console.PrintError("chshell: " + traceback.format_exc() + "\n")
                util.status(str(err))
                self.buttons[name].setChecked(False)
                return
            self.pages[name] = page
            self.panel.stack.addWidget(page)
        self.current = name
        self.panel.title.setText(self.titles[name])
        self.panel.stack.setCurrentWidget(page)
        for n, b in self.buttons.items():
            b.setChecked(n == name)
        first = not self.panel.isVisible()
        self.panel.show()
        if first:
            self.shell._restore_widths()
        if hasattr(page, "opened"):
            page.opened()

    def close(self):
        page = self.pages.get(self.current)
        self.panel.hide()
        for b in self.buttons.values():
            b.setChecked(False)
        if page is not None and util.alive(page) and hasattr(page, "closed"):
            page.closed()
        self.current = ""

    def is_open(self, name):
        return self.current == name and self.panel.isVisible()

    @util.guarded
    def _context_changed(self, name):
        self.setVisible(name != C.DOCUMENTS)
        # configurations are a Part Studio's
        studio = name in (C.PART_STUDIO, C.SKETCH)
        self.buttons["configurations"].setVisible(studio)
        if not studio and self.current == "configurations" and self.panel.isVisible():
            self.close()
