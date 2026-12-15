# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************

"""The Part Studio's tools in Onshape's order, and Onshape's words (FreeCAD-CH, ops#605 brief C;
the shell's bar since ops#1419).

A Part Studio has one bar of tools, the shell's context bar (chshell/toolbar.py), in captioned
groups: the tools used most in front, the rest of a group under its "more" button. Groove and the
subtractive Pipe and Loft are off it (ops#796): Remove is in the dialogs of Revolve, Pipe and
Loft. Pocket is off it (ops#640, rank 22: Onshape's one Extrude removes too), and Onshape's
Variable tool (Std_AddVariable, rank 15) is on it. The workbench builds no toolbars of its own any
more. Pad, Pocket, Thickness, Mirrored, LinearPattern and PolarPattern read "Extrude", "Extrude
(remove)", "Shell", "Mirror", "Linear pattern" and "Circular pattern" in menus and tooltips; the
command names, the object types and the saved files keep FreeCAD's names.

The oracles are written out here, independently of the shell's tables, and read from the bar the
shell built in the main window for a new document's Part Studio."""

import time
import unittest

import FreeCAD as App
import FreeCADGui as Gui

from PySide import QtGui, QtWidgets

RIGHT = ">"  # the group at the bar's right end (chshell.tools.RIGHT)

# The Part Studio's bar: (caption, the tools in front, the tools under the group's "more" button)
FEATURES = [
    ("", ["Std_Undo", "Std_Redo"], []),
    ("", ["PartDesign_NewSketch"], []),
    (
        "Create",
        [
            "PartDesign_Pad",
            "PartDesign_Revolution",
            "PartDesign_AdditivePipe",
            "PartDesign_AdditiveLoft",
        ],
        # lane solid-ops: Thicken; the primitives' drop-down
        ["PartDesign_AdditiveHelix", "PartDesign_Thicken", "PartDesign_CompPrimitiveAdditive"],
    ),
    (
        "Modify",
        ["PartDesign_Fillet", "PartDesign_Chamfer", "PartDesign_Hole"],
        [
            "PartDesign_Thickness",
            "PartDesign_Draft",
            "PartDesign_ScalePart",  # lane solid-ops: Scale, Offset surface
            "PartDesign_OffsetSurface",
            "PartDesign_TransformParts",
        ],
    ),
    (
        "Pattern",
        ["PartDesign_PolarPattern", "PartDesign_Mirrored"],
        [
            "PartDesign_LinearPattern",
            "PartDesign_CurvePattern",
            "PartDesign_FaceLinearPattern",
            "PartDesign_FacePolarPattern",
            "PartDesign_FaceMirrored",
            "PartDesign_MultiTransform",
        ],
    ),
    # Onshape's Derived (ops#640 round 6)
    (
        "Parts",
        ["PartDesign_Boolean"],
        ["PartDesign_Split", "PartDesign_MergeParts", "PartDesign_Derived"],
    ),
    (
        "Construct",
        ["PartDesign_Plane", "Std_AddVariable"],  # Onshape's Variable tool (ops#640, rank 15)
        ["PartDesign_Line", "PartDesign_Point", "PartDesign_CoordinateSystem"],
    ),
    (
        RIGHT,
        ["Std_ViewFitAll", "Std_ViewGroup", "Std_DrawStyle"],
        ["Part_SectionCut", "Std_OrthographicCamera", "Std_PerspectiveCamera"],
    ),
]

# Off the bar: Remove is in the additive tools' dialogs (ops#796, ops#640 rank 22)
OFF_THE_BAR = [
    "PartDesign_Pocket",
    "PartDesign_Groove",
    "PartDesign_SubtractivePipe",
    "PartDesign_SubtractiveLoft",
]

# What a user reads in the menus: the menu text, as Onshape words it
TEXTS = {
    "PartDesign_Pad": "Extrude",
    "PartDesign_Pocket": "Extrude (remove)",
    "PartDesign_Thickness": "Shell",
    "PartDesign_Mirrored": "Mirror",
    "PartDesign_LinearPattern": "Linear pattern",
    "PartDesign_PolarPattern": "Circular pattern",
    "PartDesign_CurvePattern": "Curve pattern",
    # ops#796, the terminology pass
    "PartDesign_NewSketch": "Sketch",
    "PartDesign_Groove": "Revolve (remove)",
    "PartDesign_AdditivePipe": "Sweep",
    "PartDesign_SubtractivePipe": "Sweep (remove)",
    "PartDesign_AdditiveLoft": "Loft",
    "PartDesign_SubtractiveLoft": "Loft (remove)",
    "PartDesign_Boolean": "Boolean",
    "PartDesign_Split": "Split",
    "PartDesign_Body": "New part",
}

# ops#796: commands that need not have an action in the main window: read from the command itself
COMMAND_TEXTS = {
    "PartDesign_Plane": "Plane",
    "PartDesign_Defeaturing": "Delete face",
    "Sketcher_NewSketch": "Sketch",
    "Sketcher_ToggleConstruction": "Construction",
    "Sketcher_ConstrainCoincidentUnified": "Coincident",
    "Sketcher_ConstrainHorizontal": "Horizontal",
    "Sketcher_ConstrainVertical": "Vertical",
    "Sketcher_ConstrainParallel": "Parallel",
    "Sketcher_ConstrainPerpendicular": "Perpendicular",
    "Sketcher_ConstrainEqual": "Equal",
    "Sketcher_ConstrainSymmetric": "Symmetric",
    "Sketcher_ConstrainBlock": "Fix",
    "Sketcher_CreateArc": "Center point arc",
    "Sketcher_Create3PointArc": "3 point arc",
    "Sketcher_CreateCircle": "Center point circle",
    "Sketcher_Create3PointCircle": "3 point circle",
    "Sketcher_CreateRectangle": "Corner rectangle",
    "Sketcher_CreateRectangle_Center": "Center point rectangle",
    "Sketcher_Trimming": "Trim",
    "Sketcher_Extend": "Extend",
    "Sketcher_Split": "Split",
    "Sketcher_Projection": "Use",
    "Sketcher_Intersection": "Intersect",
}


def pump(seconds=0.1):
    end = time.monotonic() + seconds
    while True:
        QtWidgets.QApplication.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.01)


def waitFor(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        pump(0.05)
    return bool(condition())


def shell():
    import chshell

    return chshell.get()


def shown(bar):
    """What the bar shows, written as FEATURES is: a separator (or the spacer before the group
    at the right end) starts a group, a label is its caption, a button without a command and
    with a menu is its "more" button (each entry of the menu names its command in its data), and
    every other button is a command's: its action is named after the command, or else (Undo and
    Redo name theirs otherwise) the button names it in its property shellCommand."""
    names = set(Gui.listCommands())
    rows = []

    def group(caption=""):
        rows.append((caption, [], []))

    for action in bar.actions():
        widget = bar.widgetForAction(action)
        command = action.objectName()
        if command not in names:
            command = widget.property("shellCommand") if widget is not None else None
        if action.isSeparator():
            group()
        elif command:
            if not rows:
                group()
            rows[-1][1].append(command)
        elif isinstance(widget, QtWidgets.QLabel):
            if not rows or rows[-1][1] or rows[-1][2]:
                group()
            rows[-1] = (widget.text(), rows[-1][1], rows[-1][2])
        elif isinstance(widget, QtWidgets.QToolButton) and widget.menu() is not None:
            rows[-1][2].extend(entry.data() for entry in widget.menu().actions())
        else:
            group(RIGHT)  # the spacer
    return rows


class TestToolbarsGui(unittest.TestCase):
    def setUp(self):
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        self.doc = App.newDocument("ToolbarsGui")
        QtGui.QApplication.processEvents()

    def tearDown(self):
        App.closeDocument(self.doc.Name)
        pump()

    def bar(self):
        """The shell's bar, built for the new document's Part Studio (the shell rebuilds it a
        turn of the event loop after the context changed)."""
        import chshell.context

        self.assertIsNotNone(shell(), "the shell")
        self.assertTrue(
            waitFor(
                lambda: shell().ctx.name == chshell.context.PART_STUDIO
                and shell().ctx.doc == self.doc.Name
            ),
            "the new document is no Part Studio",
        )
        bar = shell().bar
        waitFor(lambda: shown(bar) == FEATURES, 3.0)
        return bar

    def test_features_toolbar_is_onshapes_order(self):
        import chshell.context
        import chshell.tools

        self.assertEqual(chshell.tools.RIGHT, RIGHT)
        self.assertEqual(chshell.tools.BAR[chshell.context.PART_STUDIO], FEATURES)
        bar = self.bar()
        self.assertEqual(bar.objectName(), "ShellContextBar")
        self.assertEqual(shown(bar), FEATURES)
        on = [c for _, front, more in FEATURES for c in front + more]
        self.assertEqual([c for c in OFF_THE_BAR if c in on], [])

    def test_features_toolbar_is_shown_on_a_fresh_settings_folder(self):
        """The bar has no saved visibility to lose: it shows whenever a Part Studio does. It is the
        window's only tool bar: the workbenches build none."""
        bar = self.bar()
        self.assertFalse(bar.isHidden(), "Expected the Part Studio's bar to be shown")
        self.assertTrue(bar.isVisible())
        others = [
            t.objectName()
            for t in Gui.getMainWindow().findChildren(QtWidgets.QToolBar)
            if t.objectName() != bar.objectName()
            and t.isVisible()
            # (Draft and BIM, once another test loaded them, put small widgets in the status bar)
            and not isinstance(t.parentWidget(), QtWidgets.QStatusBar)
        ]
        self.assertEqual(others, [], "a tool bar beside the shell's")

    def test_menu_texts_are_onshapes_words(self):
        actions = {}
        for action in Gui.getMainWindow().findChildren(QtGui.QAction):
            actions.setdefault(action.objectName(), action)
        for name, text in TEXTS.items():
            with self.subTest(name):
                self.assertIn(name, actions)
                self.assertEqual(actions[name].text().replace("&", ""), text)

    def test_tooltips_use_onshapes_words(self):
        actions = {a.objectName(): a for a in Gui.getMainWindow().findChildren(QtGui.QAction)}
        self.assertIn("Shell", actions["PartDesign_Thickness"].toolTip())
        self.assertIn("circular pattern", actions["PartDesign_PolarPattern"].toolTip().lower())

    def test_command_menu_texts_are_onshapes_words(self):
        """ops#796: the commands' own menu texts, for tools not on a main-window toolbar."""
        import SketcherGui  # noqa: F401  (registers the Sketcher commands)

        for name, text in COMMAND_TEXTS.items():
            with self.subTest(name):
                command = Gui.Command.get(name)
                self.assertIsNotNone(command, name)
                self.assertEqual(command.getInfo()["menuText"].replace("&", ""), text)

    def test_command_names_are_unchanged(self):
        """The words change in menus only: the commands keep their names."""
        for name in TEXTS:
            self.assertIsNotNone(Gui.Command.get(name), name)


if __name__ == "__main__":
    unittest.main()
