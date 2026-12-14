# SPDX-License-Identifier: LGPL-2.1-or-later
# /**************************************************************************
#                                                                           *
#    Copyright (c) 2023 Ondsel <development@ondsel.com>                     *
#                                                                           *
#    This file is part of FreeCAD.                                          *
#                                                                           *
#    FreeCAD is free software: you can redistribute it and/or modify it     *
#    under the terms of the GNU Lesser General Public License as            *
#    published by the Free Software Foundation, either version 2.1 of the   *
#    License, or (at your option) any later version.                        *
#                                                                           *
#    FreeCAD is distributed in the hope that it will be useful, but         *
#    WITHOUT ANY WARRANTY; without even the implied warranty of             *
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU       *
#    Lesser General Public License for more details.                        *
#                                                                           *
#    You should have received a copy of the GNU Lesser General Public       *
#    License along with FreeCAD. If not, see                                *
#    <https://www.gnu.org/licenses/>.                                       *
#                                                                           *
# **************************************************************************/


class AssemblyCommandGroup:
    def __init__(self, cmdlist, menu, tooltip=None):
        self.cmdlist = cmdlist
        self.menu = menu
        if tooltip is None:
            self.tooltip = menu
        else:
            self.tooltip = tooltip

    def GetCommands(self):
        return tuple(self.cmdlist)

    def GetResources(self):
        return {"MenuText": self.menu, "ToolTip": self.tooltip}

    def IsActive(self):
        if FreeCAD.ActiveDocument is not None:
            return True
        return False


class AssemblyWorkbench(Workbench):
    "Assembly workbench"

    def __init__(self):
        self.__class__.Icon = (
            FreeCAD.getResourceDir() + "Mod/Assembly/Resources/icons/AssemblyWorkbench.svg"
        )
        self.__class__.MenuText = "Assembly"
        self.__class__.ToolTip = "Assembly workbench"

    def Initialize(self):
        global AssemblyCommandGroup

        translate = FreeCAD.Qt.translate

        # load the builtin modules
        import AssemblyGui
        from PySide import QtCore, QtGui
        from PySide.QtCore import QT_TRANSLATE_NOOP
        import CommandCreateAssembly
        import CommandInsertLink
        import CommandInsertNewPart
        import CommandCreateJoint
        import CommandSolveAssembly
        import CommandExportASMT
        import CommandCreateView
        import CommandCreateSimulation
        import CommandCreateSnapshot
        import CommandCreateBom
        import CommandSnapMode  # FreeCAD-CH (ops#640, design C9)
        import CommandShowMatesMode  # FreeCAD-CH (ops#640, gaps3 row 8: Onshape's h)
        import AssemblyPattern  # FreeCAD-CH (asm-patterns): instance patterns
        import Preferences

        FreeCADGui.addLanguagePath(":/translations")
        FreeCADGui.addIconPath(":/icons")

        FreeCADGui.addPreferencePage(
            Preferences.PreferencesPage, QT_TRANSLATE_NOOP("QObject", "Assembly")
        )

        # FreeCAD-CH (ops#1419): no toolbars, menus or task watchers here. The shell package
        # (src/Mod/CHShell) shows the tools and names this context's commands (chshell.tools)

    def Activated(self):
        # update the translation engine
        FreeCADGui.updateLocale()

    def Deactivated(self):
        pass

    def ContextMenu(self, recipient):
        import UtilsAssembly

        assembly = UtilsAssembly.activeAssembly()
        if assembly is None:
            return

        selection = Gui.Selection.getSelectionEx("*", 0)
        if not selection:
            return

        for sel in selection:
            for sub_name in sel.SubElementNames:
                comp, new_sub = UtilsAssembly.getComponentReference(assembly, sel.Object, sub_name)
                if comp:
                    self.appendContextMenu("", ["Assembly_SelectJointsOfComponent"])
                    return


Gui.addWorkbench(AssemblyWorkbench())

# FreeCAD-CH (ops#640): the GUI tests
FreeCAD.__unit_test__ += ["TestAssemblyWorkbenchGui"]
