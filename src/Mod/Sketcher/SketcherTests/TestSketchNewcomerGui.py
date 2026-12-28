# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1455): the window's constraint tools move the entity Onshape moves, whether
the entities are picked with the tool or selected before it. An act that adds several constraints
solves as before.
The motions themselves are tested in TestSketchNewcomer; here, that each tool asks for them.

Designed geometry: line 0 from (0, 5) to (20, 5) (off the axis, which a
click would find as well), line 1 from (0, 10) to (12, 26), 20 long, at 3-4-5."""

import math

import FreeCAD
import FreeCADGui
import Part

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

    @staticmethod
    def geometry(shape):
        """A line by its two ends, a circle by its centre and radius, a point by its place."""
        a, b = shape
        if isinstance(a, tuple) and isinstance(b, tuple):
            return Part.LineSegment(V(*a, 0), V(*b, 0))
        if isinstance(a, tuple):
            return Part.Circle(V(*a, 0), V(0, 0, 1), b)
        return Part.Point(V(a, b, 0))

    def edit(self, lines):
        """A new sketch of these lines, circles and points, open in the window."""
        if self.sketch:
            FreeCADGui.ActiveDocument.resetEdit()
            self.flush_gui(50)
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        for shape in lines:
            self.sketch.addGeometry(self.geometry(shape))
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

    def element(self, geo):
        """The name a pick of this entity has."""
        vertices = 0
        for i, g in enumerate(self.sketch.Geometry):
            vertices += 1
            if i == geo:
                break
            vertices += isinstance(g, Part.LineSegment)
        point = isinstance(self.sketch.Geometry[geo], Part.Point)
        return "Vertex{}".format(vertices) if point else "Edge{}".format(geo + 1)

    def spot(self, geo):
        """On a line a third along (clear of its midpoint), on a circle at 60 degrees, a point."""
        g = self.sketch.Geometry[geo]
        if isinstance(g, Part.Point):
            return V(g.X, g.Y, 0)
        if isinstance(g, Part.Circle):
            return g.value(math.pi / 3)
        return g.StartPoint + (g.EndPoint - g.StartPoint) / 3

    def preselected(self, command, geos):
        FreeCADGui.Selection.clearSelection()
        for geo in geos:
            FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, self.element(geo))
        self.flush_gui(50)
        FreeCADGui.runCommand(command)
        self.flush_gui(100)

    def picked(self, command, geos):
        """The tool first, then a click on each entity."""
        FreeCADGui.Selection.clearSelection()
        self.flush_gui(50)
        spots = [self.spot(geo) for geo in geos]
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
            if isinstance(g, Part.Point):
                place = (g.X, g.Y)
            elif isinstance(g, Part.Circle):
                place = (g.Center.x, g.Center.y, g.Radius)
            else:
                place = (g.StartPoint.x, g.StartPoint.y, g.EndPoint.x, g.EndPoint.y)
            places.append(tuple(round(c, 6) + 0.0 for c in place))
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

    def test_circles_and_points(self):
        line, held = LINES[0], (0, 5, 20, 5)
        circles, tangent = (((0, 20), 3), ((20, 20), 6)), (line, ((10, 20), 5))
        coincident = "Sketcher_ConstrainCoincidentUnified"
        # picked so that the plain solve would move the other point, or circle
        for command, kind, geos, shapes, expected in (
            ("Sketcher_ConstrainEqual", "Equal", [1, 0], circles, [(0, 20, 3), (20, 20, 3)]),
            ("Sketcher_ConstrainTangent", "Tangent", [0, 1], tangent, [held, (10, 10, 5)]),
            (coincident, "Coincident", [1, 0], ((3, 8), (13, 11)), [(3, 8), (3, 8)]),
            (coincident, "PointOnObject", [0, 1], ((8, 20), line), [(8, 5), held]),
        ):
            self.check(command, kind, geos, expected, shapes)

    def as_by_script(self, shapes):
        """The same constraints, one by one from a script, over the same drawing."""
        script = self.doc.addObject("Sketcher::SketchObject", "Script")
        for shape in shapes:
            script.addGeometry(self.geometry(shape))
        for constraint in self.sketch.Constraints:
            script.addConstraint(constraint)
        return self.places(script)

    def test_several_constraints_in_one_act_solve_as_before(self):
        lines = LINES + (((0, 30), (20, 33)),)
        points = ((13, 11), (3, 8), (16, 20))  # placed, the first would go to the second
        by_point = LINES + ((14, 16),)  # three picks: the point is put on both lines first
        for how, command, geos, shapes, several in (
            (self.preselected, "Sketcher_ConstrainParallel", [0, 1, 2], lines, ["Parallel"] * 2),
            (
                self.preselected,
                "Sketcher_ConstrainCoincidentUnified",
                [0, 1, 2],
                points,
                ["Coincident"] * 2,
            ),
            (self.picked, "Sketcher_ConstrainPerpendicular", [2, 0, 1], by_point, None),
        ):
            with self.subTest(command=command, how=how.__name__):
                self.edit(shapes)
                drawn = self.places()
                how(command, geos)
                kinds = [c.Type for c in self.sketch.Constraints]
                if several:
                    self.assertEqual(kinds, several)
                self.assertGreater(len(kinds), 1)
                self.assertEqual(self.places(), self.as_by_script(shapes))
                self.assertNotEqual(self.places(), drawn)
