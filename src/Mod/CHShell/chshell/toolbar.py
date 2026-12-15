# SPDX-License-Identifier: LGPL-2.1-or-later
"""The context bar: one captioned row of tools per context (design 1.13)."""

import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import tools, util


class ContextBar(QtWidgets.QStackedWidget):
    """The contexts' rows, one tool bar each, built the first time its context shows and kept:
    a change of context only brings another row up. (Building a row anew costs about 30 ms,
    most of it the style's work on some forty new buttons: it was the largest part of a tab
    switch and of leaving a sketch.)"""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("ShellContextBars")
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.ctx = ctx
        self._rows = {}
        self.rebuild = util.Later(self._rebuild, self)
        ctx.changed.connect(self._context_changed)
        util.main_window().workbenchActivated.connect(self._workbench_activated)
        self._rebuild()

    def current(self):
        """The row of the context that is current now (brought up if a change is pending)."""
        row = self.currentWidget()
        if row is None or row.context != self.ctx.name:
            self._rebuild()
            row = self.currentWidget()
        return row

    def forget(self):
        """Every row is built anew when it next shows (the language or the tables changed)."""
        for row in self._rows.values():
            row.missing = True
        self.rebuild()

    def changeEvent(self, event):
        if event.type() == QtCore.QEvent.LanguageChange:
            self.forget()
        super().changeEvent(event)

    # -- triggers ---------------------------------------------------------------
    def _context_changed(self, _name):
        self.rebuild()

    def _workbench_activated(self, _name):
        # a module's commands exist only once it is loaded
        row = self.currentWidget()
        if row is None or row.missing or row.context != self.ctx.name:
            self.rebuild()

    def _rebuild(self):
        name = self.ctx.name
        row = self._rows.get(name)
        if row is None:
            row = self._rows[name] = _Row(name, self)
            self.addWidget(row)
        elif row.missing:
            row.build()
        if self.currentWidget() is not row:
            self.setCurrentWidget(row)
            self.updateGeometry()
        self.setVisible(row.filled)

    def sizeHint(self):
        row = self.currentWidget()
        return row.sizeHint() if row is not None else super().sizeHint()

    def minimumSizeHint(self):
        row = self.currentWidget()
        return row.minimumSizeHint() if row is not None else super().minimumSizeHint()


class _Row(QtWidgets.QToolBar):
    """One context's row of tools."""

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.setObjectName("ShellContextBar")
        self.setMovable(False)
        self.setFloatable(False)
        self.setIconSize(QtCore.QSize(24, 24))
        self.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
        self.setContextMenuPolicy(QtCore.Qt.PreventContextMenu)
        self.context = name
        self.missing = False  # a command of the tables did not exist yet (its module not loaded)
        self.filled = False
        self._owned = []  # widgets and actions this row made, deleted when it is built anew
        self.build()

    @property
    def _missing(self):
        return self.missing

    @_missing.setter
    def _missing(self, value):
        self.missing = value

    # -- building ---------------------------------------------------------------
    def build(self):
        name = self.context
        rows = tools.BAR.get(name, [])
        for act in list(self.actions()):
            self.removeAction(act)
        for thing in self._owned:
            if util.alive(thing):
                thing.deleteLater()
        self._owned = []
        self.missing = False
        self.filled = bool(rows)
        first = True
        for caption, front, more in rows:
            if caption == tools.RIGHT:
                spacer = QtWidgets.QWidget(self)
                spacer.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
                self._own(self.addWidget(spacer), spacer)
            elif not first:
                self._own(self.addSeparator())
            first = False
            if caption and caption != tools.RIGHT:
                label = QtWidgets.QLabel(util.tr(caption), self)
                label.setProperty("class", "ShellCaption")
                self._own(self.addWidget(label), label)
            for cmd in front:
                self._add_command(cmd)
            present = [c for c in more if util.command_exists(c)]
            if len(present) != len(more):
                self._missing = True
            if present:
                self._add_more(caption, present)

    def _own(self, *things):
        self._owned.extend(t for t in things if t is not None)

    def _add_command(self, cmd):
        if not util.command_exists(cmd):
            self._missing = True
            return
        before = self.actions()  # kept alive: the test below is by identity
        try:
            Gui.Shell.addCommandTo(cmd, self)
        except Exception:
            act = util.command_action(cmd)
            if act is None:
                self._missing = True
                return
            self.addAction(act)
        for act in self.actions():
            if any(act is old for old in before):
                continue
            button = self.widgetForAction(act)
            if button is not None:
                button.setProperty("shellCommand", cmd)
                button.installEventFilter(self)

    def _add_more(self, caption, commands):
        button = QtWidgets.QToolButton(self)
        button.setProperty("class", "ShellMore")
        button.setText("▾")
        button.setToolTip(util.tr("More %s tools") % util.tr(caption).lower() if caption else util.tr("More tools"))
        button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        button.setFocusPolicy(QtCore.Qt.NoFocus)
        menu = QtWidgets.QMenu(button)
        menu.setToolTipsVisible(True)
        for cmd in commands:
            info = util.command_info(cmd) or {}
            act = menu.addAction(tools.name_of(cmd, info))
            act.setIcon(util.icon(info.get("pixmap", "")))
            shortcut = info.get("shortcut", "")
            if shortcut:
                act.setText(act.text() + "\t" + shortcut)
            act.setToolTip(info.get("toolTip", ""))
            act.setData(cmd)
            act.triggered.connect(util.guarded(lambda _checked=False, c=cmd: util.run_command(c)))
        menu.aboutToShow.connect(util.guarded(lambda m=menu: self._enable_menu(m)))
        button.setMenu(menu)
        self._own(self.addWidget(button), button)

    @staticmethod
    def _enable_menu(menu):
        for act in menu.actions():
            cmd = act.data()
            if not cmd:
                continue
            try:
                act.setEnabled(bool(Gui.Command.get(cmd).isActive()))
            except Exception:
                act.setEnabled(False)

    # -- the bar's own names in tooltips -------------------------------------------
    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.ToolTip:
            cmd = obj.property("shellCommand")
            if cmd:
                info = util.command_info(cmd) or {}
                name = tools.name_of(cmd, info)
                shortcut = info.get("shortcut", "")
                tip = info.get("toolTip", "")
                text = "<b>%s</b>" % name
                if shortcut:
                    text += " &nbsp;<span style='color:gray'>%s</span>" % shortcut
                if tip and tip.strip().lower() != name.lower():
                    text += "<br>" + tip
                QtWidgets.QToolTip.showText(event.globalPos(), text, obj)
                return True
        return super().eventFilter(obj, event)
