# SPDX-License-Identifier: LGPL-2.1-or-later
"""The menu bar: File, Edit, View, <context>, Tools, Help (design 1.13, 1.14).

The menus are short on purpose. A command keeps its shortcut whether or not a menu shows
it: the C++ layer attaches the active workbench's commands to the main window."""

import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import context as C
from . import tools, util


class Menus(QtCore.QObject):
    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self.ctx = shell.ctx
        self.bar = util.main_window().menuBar()
        self._missing = False
        self._built_for = None
        self.rebuild = util.Later(self._rebuild, self)
        self.ctx.changed.connect(self._context_changed)
        util.main_window().workbenchActivated.connect(self._workbench_activated)
        self.rebuild.now()

    def _context_changed(self, name):
        # the menus depend on the context's kind alone: another tab of the same kind keeps them
        if self._missing or self._built_for != name:
            self.rebuild()

    def _workbench_activated(self, _name):
        if self._missing or self._built_for != self.ctx.name:
            self.rebuild()

    def _rebuild(self):
        bar = self.bar
        if not util.alive(bar):
            return
        for act in list(bar.actions()):
            menu = act.menu()
            bar.removeAction(act)
            if menu is not None and menu.property("shellMenu"):
                menu.deleteLater()
        self._missing = False
        self._built_for = self.ctx.name
        self._menu(util.tr("&File"), tools.FILE_MENU)
        self._menu(util.tr("&Edit"), tools.EDIT_MENU)
        self._menu(util.tr("&View"), tools.VIEW_MENU)
        title = tools.context_title(self.ctx.name)
        if title:
            self._context_menu(title)
        self._menu(util.tr("T&ools"), tools.TOOLS_MENU)
        self._menu(util.tr("&Help"), tools.HELP_MENU)

    def _new_menu(self, title, parent=None):
        menu = QtWidgets.QMenu(title, parent or self.bar)
        menu.setProperty("shellMenu", True)
        # a menu without data is renamed to "" when the language changes (MenuManager::retranslate)
        menu.menuAction().setData(title)
        menu.setToolTipsVisible(True)
        return menu

    def _menu(self, title, items):
        menu = self._new_menu(title)
        self._fill(menu, items)
        self.bar.addMenu(menu)
        return menu

    def _context_menu(self, title):
        menu = self._new_menu("&" + util.tr(title))
        menu.setObjectName("ShellContextMenu")
        first = True
        for caption, front, more in tools.BAR.get(self.ctx.name, []):
            if caption in ("", tools.RIGHT) and front and front[0] in ("Std_Undo", "Std_ViewFitAll", "Sketcher_ViewSketchNormal"):
                continue  # history and view tools live in Edit and View
            cmds = [c for c in front + more]
            if not cmds:
                continue
            if not first:
                menu.addSeparator()
            first = False
            self._fill(menu, cmds, named=True)
        self.bar.addMenu(menu)

    def _fill(self, menu, items, named=False):
        for item in items:
            if item == tools.SEP:
                menu.addSeparator()
            elif isinstance(item, tuple):
                sub = self._new_menu(util.tr(item[0]), menu)
                self._fill(sub, item[1])
                if sub.actions():
                    menu.addMenu(sub)
            elif item.startswith("@"):
                self._special(menu, item[1:])
            else:
                self._command(menu, item, named)

    def _command(self, menu, cmd, named):
        if not util.command_exists(cmd):
            self._missing = True
            return
        if named and cmd in tools.NAMES:
            # the shell's own word for the tool; the command's action keeps its key
            info = util.command_info(cmd) or {}
            act = menu.addAction(tools.NAMES[cmd])
            src = util.command_action(cmd)
            if src is not None:
                act.setIcon(src.icon())
            if info.get("shortcut"):
                act.setText(act.text() + "\t" + info["shortcut"])
            act.setData(cmd)
            act.triggered.connect(util.guarded(lambda _c=False, c=cmd: util.run_command(c)))
            menu.aboutToShow.connect(util.guarded(lambda a=act, c=cmd: self._enable(a, c)))
            return
        try:
            Gui.Shell.addCommandTo(cmd, menu)
        except Exception:
            act = util.command_action(cmd)
            if act is not None:
                menu.addAction(act)

    @staticmethod
    def _enable(act, cmd):
        if not util.alive(act):
            return
        try:
            act.setEnabled(bool(Gui.Command.get(cmd).isActive()))
        except Exception:
            act.setEnabled(False)

    def _special(self, menu, what):
        shell = self.shell
        if what == "recent":
            self._command(menu, "Std_RecentFiles", False)
        elif what == "export_parts":
            if self.ctx.name in (C.PART_STUDIO, C.SKETCH):
                act = menu.addAction(util.tr("Export parts..."))
                act.setData("CHShell_ExportParts")
                act.triggered.connect(util.guarded(lambda _c=False: self.shell.left.parts.export_all()))
        elif what == "panels":
            for dock in util.main_window().findChildren(QtWidgets.QDockWidget):
                if dock.windowTitle():
                    menu.addAction(dock.toggleViewAction())
