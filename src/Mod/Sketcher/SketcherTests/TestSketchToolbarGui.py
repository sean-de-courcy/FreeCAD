# SPDX-License-Identifier: LGPL-2.1-or-later

"""The sketch's tools on the shell's bar, in Onshape's order (FreeCAD-CH, ops#605 brief C;
ops#1419).

Inside a sketch the shell's context bar (chshell/toolbar.py) shows the sketch's tools in captioned
groups: Draw, Edit, Constrain, each with its less used tools behind a "more" button, then Finish
with Extrude and Revolve, and the view's tools at the right end. Outside a sketch none of the
sketch's tools is on the bar.

The oracle is written out here, independently of the shell's table (chshell.tools.BAR), and read
from the bar's buttons in the main window."""

import FreeCAD
import FreeCADGui
import Part

from PySide import QtWidgets

from SketcherTests.GuiTestCase import SketcherGuiTestCase

# The caption of the group at the bar's right end, which has none
RIGHT = ">"

# (caption, the buttons, the tools behind the group's "more" button), in Onshape's order
SKETCH = [
    ("", ["Std_Undo", "Std_Redo"], []),
    (
        "Draw",
        [
            "Sketcher_CreateLine",
            "Sketcher_CompCreateRectangles",
            "Sketcher_CreateCircle",
            "Sketcher_CreateArc",
        ],
        [
            "Sketcher_Create3PointArc",
            "Sketcher_CreatePolyline",
            "Sketcher_CompCreateConic",
            "Sketcher_CompCreateRegularPolygon",
            "Sketcher_CompSlot",
            "Sketcher_CompCreateBSpline",
            "Sketcher_CreatePoint",
            "Sketcher_CreateText",
        ],
    ),
    (
        "Edit",
        [
            "Sketcher_CompCreateFillets",
            "Sketcher_Trimming",
            "Sketcher_Offset",
            "Sketcher_Symmetry",
            "Sketcher_CompExternal",
            "Sketcher_ToggleConstruction",
        ],
        [
            "Sketcher_Extend",
            "Sketcher_Split",
            "Sketcher_CircularPattern",
            "Sketcher_LinearPattern",
            "Sketcher_CompCurveEdition",
            "Sketcher_InsertDxf",  # FreeCAD-CH, the DXF lane's command
        ],
    ),
    (
        "Constrain",
        [
            "Sketcher_Dimension",
            "Sketcher_ConstrainCoincidentUnified",
            "Sketcher_CompHorVer",
            "Sketcher_ConstrainParallel",
            "Sketcher_ConstrainPerpendicular",
            "Sketcher_ConstrainTangent",
            "Sketcher_ConstrainEqual",
        ],
        [
            "Sketcher_ConstrainConcentric",  # ops#640, rank 44
            "Sketcher_ConstrainMidpoint",
            "Sketcher_ConstrainPierce",  # Onshape's Pierce
            "Sketcher_ConstrainSymmetric",
            "Sketcher_ConstrainBlock",
            "Sketcher_ConstrainLock",
        ],
    ),
    # Extrude and Revolve, Part Design's (ops#640, rank 73, gap W7); setUp loads Part Design's
    # commands
    ("Finish", ["PartDesign_Pad", "PartDesign_Revolution"], []),
    (RIGHT, ["Sketcher_ViewSketchNormal", "Std_ViewFitAll", "Std_ViewGroup"], []),
]


def bar():
    """The shell's context bar, or None without a shell."""
    import chshell

    shell = chshell.get()
    return shell.bar if shell is not None else None


def groups(tb):
    """[(caption, buttons' commands, the "more" menu's commands)] as the bar shows them. A group
    starts at a separator, and the right-hand one at the spacer before it."""
    found = []

    def start(caption=""):
        found.append([caption, [], []])

    start()
    for action in tb.actions():
        widget = tb.widgetForAction(action)
        if action.isSeparator():
            start()
        elif isinstance(widget, QtWidgets.QLabel):
            found[-1][0] = widget.text()
        elif isinstance(widget, QtWidgets.QToolButton):
            command = widget.property("shellCommand")
            if command:
                found[-1][1].append(command)
            elif widget.menu() is not None:
                found[-1][2].extend(a.data() for a in widget.menu().actions() if a.data())
        else:
            start(RIGHT)
    return [tuple(group) for group in found]


def commands(tb):
    """Every command of the bar: each group's buttons, then its "more" menu."""
    out = []
    for _caption, front, more in groups(tb):
        out.extend(front)
        out.extend(more)
    return out


def button(tb, name):
    """The bar's action of a command that has a button, or None."""
    for action in tb.actions():
        widget = tb.widgetForAction(action)
        if widget is not None and widget.property("shellCommand") == name:
            return action
    return None


class TestSketchToolbarGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        import PartDesignGui  # noqa: F401  the Extrude and Revolve buttons' commands

        self.doc = FreeCAD.newDocument("TestSketchToolbarGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sketch.addGeometry(
            Part.LineSegment(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(10, 0, 0)), False
        )
        self.doc.recompute()
        FreeCADGui.getMainWindow().show()
        self.flush_gui(100)
        self.assertIsNotNone(bar(), "Expected the shell and its bar")

    def tearDown(self):
        super().tearDown()
        self.flush_gui(100)

    def edit(self):
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(300)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected sketch edit mode")

    def test_the_sketch_toolbar_is_onshapes_order(self):
        self.edit()
        tb = bar()
        self.assertEqual(groups(tb), SKETCH)
        self.assertFalse(tb.isHidden(), "Expected the bar shown in a sketch")
        for name in commands(tb):
            if name.startswith("Sketcher_") and button(tb, name) is not None:
                with self.subTest(name):
                    self.assertTrue(
                        button(tb, name).isEnabled(), f"Expected {name} enabled in a sketch"
                    )

    def test_nothing_of_it_is_available_outside_a_sketch(self):
        sketch_only = [
            name
            for _caption, front, more in SKETCH
            for name in front + more
            if name.startswith("Sketcher_")
        ]

        def assert_none_of_it(when):
            shown = commands(bar())
            self.assertTrue(shown, f"Expected the Part Studio's tools on the bar {when}")
            self.assertEqual([name for name in shown if name in sketch_only], [], when)
            self.assertEqual([name for name in shown if name.startswith("Sketcher_")], [], when)

        assert_none_of_it("before a sketch is opened")
        self.edit()
        self.assertIn("Sketcher_CreateLine", commands(bar()))
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(300)
        assert_none_of_it("after the sketch is closed")
