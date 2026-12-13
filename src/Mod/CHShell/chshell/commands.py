# SPDX-License-Identifier: LGPL-2.1-or-later
"""The shell's own commands. They are commands (not bare QActions) so that their keys go
through the application's shortcut rules with everyone else's: one owner per key."""

import FreeCAD as App
import FreeCADGui as Gui

from . import context as C


class _Command:
    name = ""
    text = ""
    tip = ""
    accel = ""
    pixmap = ""

    def __init__(self, shell):
        self.shell = shell

    def GetResources(self):
        res = {"MenuText": self.text, "ToolTip": self.tip or self.text}
        if self.accel:
            res["Accel"] = self.accel
        if self.pixmap:
            res["Pixmap"] = self.pixmap
        return res

    def IsActive(self):
        return True


class Documents(_Command):
    name = "CHShell_Documents"
    text = "Documents"
    tip = "Shows the Documents page: the team folder, recent documents and what is open"
    accel = "Ctrl+Shift+O"

    def Activated(self):
        self.shell.show_documents()


class CloseDocument(_Command):
    name = "CHShell_CloseDocument"
    text = "Close document"
    tip = "Closes the document and all of its tabs"

    def IsActive(self):
        return bool(self.shell.ctx.doc) and self.shell.ctx.name != C.DOCUMENTS

    def Activated(self):
        self.shell.close_active_document()


class SearchTools(_Command):
    name = "CHShell_SearchTools"
    text = "Search tools..."
    tip = "Finds a tool by name and runs it"
    accel = "Alt+C"

    def Activated(self):
        if self.shell.search is not None:
            self.shell.search.open()


class Shortcuts(_Command):
    name = "CHShell_Shortcuts"
    text = "Keyboard shortcuts"
    tip = "Lists the tools that have a key"

    def Activated(self):
        if self.shell.search is not None:
            self.shell.search.open(shortcuts=True)


class MeasurePanel(_Command):
    name = "CHShell_MeasurePanel"
    text = "Measure panel"
    tip = "Opens the Measure panel, which follows the selection"
    accel = "["

    def IsActive(self):
        return self.shell.ctx.name != C.DOCUMENTS and self.shell.rail is not None

    def Activated(self):
        self.shell.rail.toggle("measure")


class VariablesPanel(_Command):
    name = "CHShell_VariablesPanel"
    text = "Variables panel"
    tip = "Opens the document's variables beside the view"

    def IsActive(self):
        return self.shell.ctx.name != C.DOCUMENTS and self.shell.rail is not None

    def Activated(self):
        self.shell.rail.toggle("variables")


class TabManager(_Command):
    name = "CHShell_TabManager"
    text = "Tab manager"
    tip = "Lists the document's tabs, with a search"
    accel = "Alt+T"

    def IsActive(self):
        return bool(self.shell.ctx.doc) and self.shell.ctx.name != C.DOCUMENTS

    def Activated(self):
        self.shell.tab_strip._manager()


class Repeat(_Command):
    """First in the view's right-click menu: runs the last modelling tool again. C++ notes
    which tool that was and renames this command's action to "Repeat <tool>"."""

    name = "CHShell_Repeat"
    text = "Repeat last tool"
    tip = "Runs the last tool again"

    def GetResources(self):
        # read when the action is made, which is the first right-click in a view
        res = super().GetResources()
        try:
            info = Gui.Command.get(self.last()).getInfo()
            res["MenuText"] = "Repeat %s" % info["menuText"].replace("&", "")
        except Exception:
            pass
        return res

    @staticmethod
    def last():
        try:
            return str(Gui.Shell.lastCommand())
        except Exception:
            return ""

    def IsActive(self):
        name = self.last()
        if not name:
            return False
        try:
            cmd = Gui.Command.get(name)
            return bool(cmd and cmd.isActive())
        except Exception:
            return False

    def Activated(self):
        name = self.last()
        if name:
            Gui.runCommand(name, 0)


ALL = (Repeat, Documents, CloseDocument, SearchTools, Shortcuts, MeasurePanel, VariablesPanel, TabManager)


def register(shell):
    for cls in ALL:
        try:
            Gui.addCommand(cls.name, cls(shell))
        except Exception as err:
            App.Console.PrintWarning("chshell: %s: %s\n" % (cls.name, err))
