# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1455): the window's constraint tools move the line Onshape moves, whether the lines
are picked with the tool or selected before it. An act that adds several constraints solves as before.
The motions themselves are tested in TestSketchNewcomer; here, that each tool asks for them.

Designed geometry: line 0 from (0, 5) to (20, 5) (off the axis, which a
click would find as well), line 1 from (0, 10) to (12, 26), 20 long, at 3-4-5."""

import FreeCAD
import FreeCADGui
import Part
import Sketcher

from SketcherTests.GuiTestCase import QtCore, SketcherGuiTestCase

V = FreeCAD.Vector
LINES = (((0, 5), (20, 5)), ((0, 10), (12, 26)))
CAMERA = """#Inventor V2.1 ascii
OrthographicCamera {
  viewportMapping ADJUST_CAMERA
  position 10 10 100
  orientation 0 0 1 0
  nearDistance 1
  farDistance 200
  aspectRatio 1
  focalDistance 100
  height 60
}
"""


class TestSketchNewcomerGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        self.doc = FreeCAD.newDocument("SketchNewcomerGui")
        self.sketch = None

    def edit(self, lines):
        """A new sketch of these lines, open in the window."""
        if self.sketch:
            FreeCADGui.ActiveDocument.resetEdit()
            self.flush_gui(50)
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        for a, b in lines:
            self.sketch.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)))
        self.doc.recompute()
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.pump(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected sketch edit mode")
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.fix_view_height(self.view)
        self.set_camera(self.view, CAMERA)
        self.viewport = self.view.graphicsView().viewport()

    def screen(self, x, y):
        target = V(x, y, 0)
        guess = V(target)
        for _ in range(20):
            hit = self.view.getPointOnFocalPlane(self.view.getPointOnScreen(guess))
            error = V(target.x - hit.x, target.y - hit.y, 0)
            if error.Length < 1e-6:
                break
            guess += error
        return self.viewport_to_qpoint(self.view, self.viewport, self.view.getPointOnScreen(guess))

    def preselected(self, command, geos):
        FreeCADGui.Selection.clearSelection()
        for geo in geos:
            FreeCADGui.Selection.addSelection(
                self.doc.Name, self.sketch.Name, "Edge{}".format(geo + 1)
            )
        self.flush_gui(50)
        FreeCADGui.runCommand(command)
        self.flush_gui(100)

    def picked(self, command, geos):
        """The tool first, then a click on each line, a third along it (clear of its midpoint)."""
        FreeCADGui.Selection.clearSelection()
        self.flush_gui(50)
        spots = []
        for geo in geos:
            a, b = self.sketch.getPoint(geo, 1), self.sketch.getPoint(geo, 2)
            spots.append(a + (b - a) / 3)
        FreeCADGui.runCommand(command)
        self.flush_gui(100)
        for spot in spots:
            pos = self.screen(spot.x, spot.y)
            self.move(self.viewport, pos)
            self.click(self.viewport, pos)
            self.flush_gui(50)
        self.key_click(self.viewport, QtCore.Qt.Key_Escape)
        self.flush_gui(50)

    def places(self, sketch=None):
        places = []
        for g in (sketch or self.sketch).Geometry:
            ends = (g.StartPoint.x, g.StartPoint.y, g.EndPoint.x, g.EndPoint.y)
            places.append(tuple(round(c, 6) + 0.0 for c in ends))
        return places

    def check(self, command, kind, geos, expected, lines=LINES):
        for how in (self.preselected, self.picked):
            with self.subTest(command=command, how=how.__name__):
                self.edit(lines)
                how(command, geos)
                self.assertEqual([c.Type for c in self.sketch.Constraints], [kind])
                self.assertEqual(self.places(), expected)

    def test_one_line(self):
        first = (0, 5, 20, 5)
        level, upright = (0, 10, 20, 10), (0, 10, 0, 30)
        self.check("Sketcher_ConstrainHorizontal", "Horizontal", [1], [first, level])
        self.check("Sketcher_ConstrainVertical", "Vertical", [1], [first, upright])
        # steeper than 45 degrees: the one tool for both makes it vertical
        self.check("Sketcher_ConstrainHorVer", "Vertical", [1], [first, upright])

    def test_parallel(self):
        self.check(
            "Sketcher_ConstrainParallel", "Parallel", [0, 1], [(0, 5, 20, 5), (0, 10, 20, 10)]
        )

    def test_perpendicular(self):
        # line 1 crosses y = 5 at x = -3.75, 6.25 from its start
        self.check(
            "Sketcher_ConstrainPerpendicular",
            "Perpendicular",
            [0, 1],
            [(0, 5, 20, 5), (-3.75, 11.25, -3.75, 31.25)],
        )

    def test_equal(self):
        self.check(
            "Sketcher_ConstrainEqual",
            "Equal",
            [0, 1],
            [(0, 5, 10, 5), (0, 10, 6, 18)],
            (((0, 5), (10, 5)), LINES[1]),
        )

    def test_several_constraints_in_one_act_solve_as_before(self):
        lines = LINES + (((0, 30), (20, 33)),)
        self.edit(lines)
        self.preselected("Sketcher_ConstrainParallel", [0, 1, 2])
        self.assertEqual([c.Type for c in self.sketch.Constraints], ["Parallel"] * 2)
        script = self.doc.addObject("Sketcher::SketchObject", "Script")
        for a, b in lines:
            script.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)))
        script.addConstraint(Sketcher.Constraint("Parallel", 0, 1))
        script.addConstraint(Sketcher.Constraint("Parallel", 1, 2))
        self.assertEqual(self.places(), self.places(script))
        self.assertNotEqual(self.places()[0], (0, 5, 20, 5), "Expected the motion shared")
