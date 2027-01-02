# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automatic constraints of a drawing tool in a sketch the solver already finds redundant
(ops#199).

The tool diagnoses the sketch with its new automatic constraints appended and drops those the
solver names as redundant. When the solver named a constraint that was already in the sketch,
it dropped every automatic constraint and threw: in a sketch that was already redundant, no
drawing tool kept its automatic constraints. Now only the automatic constraints that bring a new
redundancy are dropped.

Each test draws a line with Sketcher_CreateLine, two clicks, the first on an end point of line 0
(an automatic Coincident), the second where the new line is vertical or horizontal (an
automatic Vertical or Horizontal); A6 starts on a line's extension, and A7 draws an arc by its
centre, start and end.
"""

import math

import FreeCAD
import Part
import Sketcher
from PySide import QtGui
from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase

V = FreeCAD.Vector

SKETCHER_PARAMS = "User parameter:BaseApp/Preferences/Mod/Sketcher"
TOOLS_PARAMS = SKETCHER_PARAMS + "/Tools"

# A top view centred on (5, 5) of the sketch (XY plane), 30 mm high, as in
# TestDimensionInPlaceGui.
TOP_VIEW_CAMERA = """#Inventor V2.1 ascii
OrthographicCamera {
  viewportMapping ADJUST_CAMERA
  position 5 5 100
  orientation 0 0 1 0
  nearDistance 1
  farDistance 200
  aspectRatio 1
  focalDistance 100
  height 30
}
"""


class TestAutoConstraintsGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        if not QtGui.QFontDatabase.families():
            # Off screen without QT_QPA_FONTDIR: drawing the constraint icons throws
            # (notes/build.md).
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")

        self.saved_params = []
        self.set_param(SKETCHER_PARAMS, "Bool", "ContinuousCreationMode", False)
        self.set_param(TOOLS_PARAMS, "Int", "OnViewParameterVisibility", 0)  # no OVP fields

        FreeCADGui.activateWorkbench("SketcherWorkbench")
        self.doc = FreeCAD.newDocument("TestAutoConstraintsGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()

    def tearDown(self):
        try:
            super().tearDown()
        finally:
            for path, kind, name, had, value in reversed(getattr(self, "saved_params", [])):
                group = FreeCAD.ParamGet(path)
                if had:
                    getattr(group, "Set" + kind)(name, value)
                else:
                    getattr(group, "Rem" + kind)(name)

    def set_param(self, path, kind, name, value):
        group = FreeCAD.ParamGet(path)
        had = name in getattr(group, "Get" + kind + "s")()
        old = getattr(group, "Get" + kind)(name) if had else None
        self.saved_params.append((path, kind, name, had, old))
        getattr(group, "Set" + kind)(name, value)

    # The sketch editor -----------------------------------------------------------------------

    def start_edit(self):
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.pump(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected sketch edit mode")
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.fix_view_height(self.view)
        self.set_camera(self.view, TOP_VIEW_CAMERA)
        self.viewport = self.view.graphicsView().viewport()

    def screen_point(self, x, y):
        """The viewport point (widget coordinates) of sketch point (x, y), mapped now: the
        viewport changes size when a tool's panel opens or closes.

        getPointOnScreen and the mouse events disagree in a viewport taller than wide (off
        screen, 534 x 641: ADJUST_CAMERA widens the view by the aspect ratio): correct the
        point until a click there lands on (x, y), as the events map it."""
        target = V(x, y, 0)
        guess = V(target)
        for _ in range(20):
            hit = self.view.getPointOnFocalPlane(self.view.getPointOnScreen(guess))
            error = V(target.x - hit.x, target.y - hit.y, 0)
            if error.Length < 1e-6:
                break
            guess += error
        return self.viewport_to_qpoint(self.view, self.viewport, self.view.getPointOnScreen(guess))

    def draw_line(self, start, end):
        """Sketcher_CreateLine from sketch point start to end, by two clicks."""
        self.draw("Sketcher_CreateLine", (start, end), "a line")

    def draw(self, command, points, what):
        """Run a drawing tool and click at each sketch point in turn."""
        before = self.sketch.GeometryCount
        FreeCADGui.runCommand(command)
        self.flush_gui(150)
        for x, y in points:
            # The first move can change the tool's panel and with it the viewport's size: map
            # again after it settles.
            self.move(self.viewport, self.screen_point(x, y))
            self.flush_gui(200)
            point = self.screen_point(x, y)
            self.move(self.viewport, point)
            self.click(self.viewport, point)
            self.flush_gui(200)
        self.assertTrue(
            self.wait_until(lambda: self.sketch.GeometryCount == before + 1, 2000),
            f"Expected {command} to add {what}",
        )
        self.flush_gui(150)

    # Reading the result ----------------------------------------------------------------------

    def has_constraint(self, kind, first, first_pos=None, second=None, second_pos=None):
        """Whether the sketch has a constraint of this kind on these elements, in either order
        for a Coincident."""
        wanted = [(first, first_pos, second, second_pos)]
        if kind == "Coincident":
            wanted.append((second, second_pos, first, first_pos))
        for c in self.sketch.Constraints:
            if c.Type != kind:
                continue
            for f, fp, s, sp in wanted:
                if c.First != f or (fp is not None and c.FirstPos != fp):
                    continue
                if s is not None and (c.Second != s or (sp is not None and c.SecondPos != sp)):
                    continue
                return True
        return False

    def describe(self):
        """The constraints and the curves' ends (a circle itself), for failure messages."""
        return [
            (c.Type, c.First, c.FirstPos, c.Second, c.SecondPos) for c in self.sketch.Constraints
        ] + [
            (g.StartPoint, g.EndPoint) if hasattr(g, "StartPoint") else g
            for g in self.sketch.Geometry
        ]

    # Models ----------------------------------------------------------------------------------

    def add_horizontal_line(self, horizontal_constraints):
        """Line 0 from (0, 2) to (10, 2) with this many Horizontal constraints (two make the
        sketch redundant)."""
        self.sketch.addGeometry(Part.LineSegment(V(0, 2, 0), V(10, 2, 0)), False)
        for _ in range(horizontal_constraints):
            self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.doc.recompute()

    # Tests -----------------------------------------------------------------------------------

    def check_vertical_line_from_the_end(self):
        """Line 1 from line 0's end (10, 2) up to (10, 9): it starts on that end (Coincident)
        and is vertical (Vertical), and both automatic constraints are in the sketch."""
        self.start_edit()
        self.draw_line((10, 2), (10, 9))

        line = self.sketch.Geometry[1]
        self.assertLess((line.StartPoint - V(10, 2, 0)).Length, 1e-7, "Line 1's start")
        self.assertTrue(
            self.has_constraint("Coincident", 1, 1, 0, 2),
            f"Expected line 1's start coincident with line 0's end, got {self.describe()}",
        )
        self.assertTrue(
            self.has_constraint("Vertical", 1),
            f"Expected line 1 vertical, got {self.describe()}",
        )

    def test_a1_autoconstraints_in_a_sound_sketch(self):
        """A1: the reference case, a sketch with no redundancy: the automatic constraints are
        added (this passed before the fix too)."""
        self.add_horizontal_line(1)
        self.check_vertical_line_from_the_end()
        self.assertEqual(len(self.sketch.Constraints), 3)

    def test_a2_autoconstraints_in_an_already_redundant_sketch(self):
        """A2: line 0 has two Horizontal constraints, so the sketch is redundant before the
        tool runs. The new line's Coincident and Vertical bring no new redundancy and are
        added; the sketch keeps its own (old) redundancy, nothing more."""
        self.add_horizontal_line(2)
        self.assertEqual(len(self.sketch.RedundantConstraints), 1)
        old_redundant = list(self.sketch.RedundantConstraints)

        self.check_vertical_line_from_the_end()
        self.assertEqual(len(self.sketch.Constraints), 4)
        self.sketch.solve()
        self.assertEqual(list(self.sketch.RedundantConstraints), old_redundant)

    def test_a3_redundant_autoconstraint_is_dropped_alone(self):
        """A3: line 0 with one Horizontal, then line 1 drawn over it from its start (0, 2) to
        its end (10, 2): two automatic Coincidents and an automatic Horizontal. With the
        Horizontal on line 0, the two Coincidents make line 1 horizontal already, so one of
        the two Horizontal constraints is redundant. The solver names line 1's (an automatic
        constraint, so this passed before the fix too): only it is dropped, the Coincidents
        are added, and the sketch ends without redundancy."""
        self.add_horizontal_line(1)
        self.start_edit()
        self.draw_line((0, 2), (10, 2))

        self.assertTrue(
            self.has_constraint("Coincident", 1, 1, 0, 1),
            f"Expected line 1's start on line 0's start, got {self.describe()}",
        )
        self.assertTrue(
            self.has_constraint("Coincident", 1, 2, 0, 2),
            f"Expected line 1's end on line 0's end, got {self.describe()}",
        )
        self.assertFalse(self.has_constraint("Horizontal", 1), f"Got {self.describe()}")
        self.sketch.solve()
        self.assertEqual(list(self.sketch.RedundantConstraints), [])

    def test_a4_redundant_autoconstraint_dropped_in_an_already_redundant_sketch(self):
        """A4 (ops#204): line 0 with two Horizontal constraints (redundant before the tool
        runs), then line 1 drawn over it from (0, 2) to (10, 2): two automatic Coincidents and
        an automatic Horizontal. The solver names an old Horizontal, so the tool tries the
        automatic constraints one at a time, the one-equation Horizontal last: both Coincidents
        are kept, the Horizontal brings a new redundancy and is dropped, and the sketch keeps
        its own (old) redundancy, nothing more."""
        self.add_horizontal_line(2)
        old_redundant = list(self.sketch.RedundantConstraints)
        self.assertEqual(len(old_redundant), 1)
        self.start_edit()
        self.draw_line((0, 2), (10, 2))

        self.assertTrue(
            self.has_constraint("Coincident", 1, 1, 0, 1),
            f"Expected line 1's start on line 0's start, got {self.describe()}",
        )
        self.assertTrue(
            self.has_constraint("Coincident", 1, 2, 0, 2),
            f"Expected line 1's end on line 0's end, got {self.describe()}",
        )
        self.assertFalse(self.has_constraint("Horizontal", 1), f"Got {self.describe()}")
        self.assertEqual(len(self.sketch.Constraints), 4, f"Got {self.describe()}")
        self.sketch.solve()
        self.assertEqual(list(self.sketch.RedundantConstraints), old_redundant)

    def test_a5_single_autoconstraint_in_an_already_redundant_sketch(self):
        """A5 (ops#223, the one-diagnosis skip of ops#204): line 0 with two Horizontal
        constraints, then a vertical line 1 from (15, 3) to (15, 9), away from line 0: one
        automatic Vertical. The solver names only the old Horizontal and the DoF falls, so it
        is kept without trying it alone; the sketch keeps its own redundancy."""
        self.add_horizontal_line(2)
        old_redundant = list(self.sketch.RedundantConstraints)
        self.start_edit()
        self.draw_line((15, 3), (15, 9))

        self.assertTrue(self.has_constraint("Vertical", 1), f"Got {self.describe()}")
        self.assertEqual(len(self.sketch.Constraints), 3, f"Got {self.describe()}")
        self.sketch.solve()
        self.assertEqual(list(self.sketch.RedundantConstraints), old_redundant)

    def test_a6_independent_point_on_object_kept_when_the_solver_renames_an_old_redundancy(self):
        """A6 (ops#223, item 2 of the PR 203 review): line 0 from (0, 2) to (10, 2) with three
        Horizontal constraints (the solver names one of them redundant), then line 1 from
        (13, 2), on line 0's extension, to (16, 8): an automatic PointOnObject of line 1's start
        on line 0 (the line-extension hint). It fixes the start's height, an equation of its own
        (the DoF falls by one), but with it the solver names another of line 0's Horizontals
        than the sketch alone does. The tool kept an autoconstraint only if the solver named
        nothing but the old redundant constraints, so it dropped this one; a one-equation
        autoconstraint that lowers the DoF by one is now kept whatever old constraint the
        solver names."""
        self.add_horizontal_line(3)
        self.assertEqual(len(self.sketch.RedundantConstraints), 1)
        self.start_edit()
        self.draw_line((13, 2), (16, 8))

        line = self.sketch.Geometry[1]
        # the hint snaps the start onto the extension's line; along it, the click lands near
        # x = 13 (12.98 off screen), past line 0's end, which is what moves the solver's choice
        self.assertAlmostEqual(line.StartPoint.y, 2, delta=1e-7, msg="Line 1's start")
        self.assertAlmostEqual(line.StartPoint.x, 13, delta=0.5, msg="Line 1's start")
        self.assertTrue(
            self.has_constraint("PointOnObject", 1, 1, 0),
            f"Expected line 1's start on line 0's extension, got {self.describe()}",
        )
        self.assertEqual(len(self.sketch.Constraints), 4, f"Got {self.describe()}")
        self.sketch.solve()
        self.assertEqual(len(self.sketch.RedundantConstraints), 1, f"Got {self.describe()}")
        self.assertEqual(list(self.sketch.ConflictingConstraints), [])

    def test_a7_coincident_kept_before_a_point_on_object_sharing_its_dependency(self):
        """A7 (ops#223, L3 of ops#204): line 0 with two Horizontal constraints (redundant before
        the tool runs); arc 1, centre (5, 9), radius 4 (a Radius), from 60 to 180 degrees; point
        2 at (9, 9), 4 from arc 1's centre (a Distance), off the arc. Then an arc by its centre
        (arc 1's centre), its start (5, 13) on arc 1 and its end at point 2: an automatic
        Coincident of the centres, a PointOnObject of the start on arc 1 and a Coincident of
        the end with point 2, in that order. Each of the PointOnObject and the end's Coincident
        sets the new radius to 4, so one equation is redundant. Tried in their order, the
        PointOnObject is kept and the solver then blames it for the end's Coincident, which is
        dropped; the tool tries the two-equation Coincidents first, so both are kept, only the
        PointOnObject is dropped, and the sketch keeps only its own (old) redundancy."""
        self.add_horizontal_line(2)
        circle = Part.Circle(V(5, 9, 0), V(0, 0, 1), 4)
        self.sketch.addGeometry(Part.ArcOfCircle(circle, math.radians(60), math.pi), False)
        self.sketch.addConstraint(Sketcher.Constraint("Radius", 1, 4))
        self.sketch.addGeometry(Part.Point(V(9, 9, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 2, 1, 1, 3, 4))
        self.doc.recompute()
        old_redundant = list(self.sketch.RedundantConstraints)
        self.assertEqual(len(old_redundant), 1)
        self.start_edit()
        self.draw("Sketcher_CreateArc", ((5, 9), (5, 13), (9, 9)), "an arc")

        self.assertTrue(self.has_constraint("Coincident", 3, 3, 1, 3), f"Got {self.describe()}")
        ends = [pos for pos in (1, 2) if (self.sketch.getPoint(3, pos) - V(9, 9, 0)).Length < 1e-6]
        self.assertEqual(len(ends), 1, f"Expected an arc end at (9, 9), got {self.describe()}")
        self.assertTrue(
            self.has_constraint("Coincident", 3, ends[0], 2, 1),
            f"Expected the arc's end on point 2, got {self.describe()}",
        )
        self.assertFalse(
            any(c.Type == "PointOnObject" and c.First == 3 for c in self.sketch.Constraints),
            f"Got {self.describe()}",
        )
        self.assertEqual(len(self.sketch.Constraints), 6, f"Got {self.describe()}")
        self.sketch.solve()
        self.assertEqual(list(self.sketch.RedundantConstraints), old_redundant)
        self.assertEqual(list(self.sketch.ConflictingConstraints), [])

    # ops#656: the middle of an arc is inferred while drawing, as a line's middle is -------------

    def add_blocked_arc(self):
        """Arc 0: centre (5, 0), radius 5, from 30 to 150 degrees (its middle at (5, 5)), blocked."""
        arc = Part.ArcOfCircle(
            Part.Circle(V(5, 0, 0), V(0, 0, 1), 5), math.radians(30), math.radians(150))
        self.sketch.addGeometry(arc, False)
        self.sketch.addConstraint(Sketcher.Constraint("Block", 0))
        self.doc.recompute()

    def test_m1_a_line_started_at_an_arcs_middle(self):
        """M1: a line started at the arc's middle gets Midpoint (not Point on object), and its
        start is exactly there."""
        self.add_blocked_arc()
        self.start_edit()
        self.draw_line((5, 5), (8.7, 8.3))
        self.assertTrue(
            self.has_constraint("Midpoint", 1, 1, 0), f"Expected a Midpoint, got {self.describe()}")
        self.assertFalse(
            self.has_constraint("PointOnObject", 1, 1, 0), f"Got {self.describe()}")
        self.sketch.solve()
        self.assertLess((self.sketch.Geometry[1].StartPoint - V(5, 5, 0)).Length, 1e-7)

    def test_m2_a_line_started_elsewhere_on_the_arc(self):
        """M2: started at 60 degrees on the arc, the line gets Point on object, no Midpoint."""
        self.add_blocked_arc()
        self.start_edit()
        a = math.radians(60)
        self.draw_line((5 + 5 * math.cos(a), 5 * math.sin(a)), (8.7, 8.3))
        self.assertTrue(
            self.has_constraint("PointOnObject", 1, 1, 0), f"Got {self.describe()}")
        self.assertFalse(
            any(c.Type == "Midpoint" for c in self.sketch.Constraints), f"Got {self.describe()}")

    # A hole on its pitch circle (ops#1632) ---------------------------------------------------

    def draw_circle(self, centre, rim):
        self.start_edit()
        self.draw("Sketcher_CreateCircle", (centre, rim), "a circle")
        return self.sketch.Geometry[-1]

    def test_b1_a_hole_on_a_pitch_circle_keeps_its_radius(self):
        """B1: circle 0, radius 8 about (5, 5); a hole centred on it, its rim clicked where it
        crosses circle 0, 2 from the centre: on a circle of radius R a chord of 2 spans the angle
        2 asin(2 / 2R). The centre is on circle 0 and the radius is the one clicked; the automatic
        Tangent to circle 0 gave it radius 0."""
        for degrees in (30, 120, 200, 300):
            with self.subTest(degrees):
                self.sketch.deleteAllGeometry()
                self.sketch.addGeometry(Part.Circle(V(5, 5, 0), V(0, 0, 1), 8), False)
                self.doc.recompute()
                angle = math.radians(degrees)
                other = angle + 2 * math.asin(2 / 16)
                points = [(5 + 8 * math.cos(a), 5 + 8 * math.sin(a)) for a in (angle, other)]
                hole = self.draw_circle(*points)
                self.assertAlmostEqual(hole.Radius, 2.0, delta=0.3, msg=f"{self.describe()}")
                self.assertTrue(self.has_constraint("PointOnObject", 1, 3, 0), f"{self.describe()}")
                self.assertFalse(
                    any(c.Type == "Tangent" for c in self.sketch.Constraints), f"{self.describe()}"
                )
                FreeCADGui.ActiveDocument.resetEdit()

    def test_b2_a_circle_beside_a_curve_still_gets_its_tangent(self):
        """B2: a rim clicked on a line below the centre, and on circle 0 from inside, gives the
        automatic Tangent as before; so does the circle that touches circle 0 (radius 5) from
        outside with its centre on it, at twice the radius."""
        cases = (
            (Part.LineSegment(V(0, 2, 0), V(12, 2, 0)), (4, 7), (4, 2), 5.0),
            (Part.Circle(V(5, 5, 0), V(0, 0, 1), 8), (8, 5), (13, 5), 5.0),
            (Part.Circle(V(5, 5, 0), V(0, 0, 1), 5), (10, 5), (0, 5), 10.0),
        )
        for curve, centre, rim, radius in cases:
            with self.subTest(f"{type(curve).__name__}, centre {centre}"):
                self.sketch.deleteAllGeometry()
                self.sketch.addGeometry(curve, False)
                self.doc.recompute()
                circle = self.draw_circle(centre, rim)
                self.assertTrue(
                    any(c.Type == "Tangent" for c in self.sketch.Constraints), f"{self.describe()}"
                )
                self.assertAlmostEqual(circle.Radius, radius, delta=0.3)
                FreeCADGui.ActiveDocument.resetEdit()
