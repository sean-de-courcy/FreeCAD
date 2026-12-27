# SPDX-License-Identifier: LGPL-2.1-or-later

"""The sketch works as Onshape's does (FreeCAD-CH, ops#640, the sketch area).

- Esc with no tool running keeps the sketch open: Onshape's Esc leaves the running tool only, and
  the sketch closes with its check (preference LeaveSketchWithEscape, now off by default).
- Midpoint (ops#645, the user's report 14): a point and a line, in either order, or two points and
  then the point between them. The point is kept at the middle; a point and an arc of circle keep
  the point at the arc's own middle (Sketcher's Midpoint, ops#656).

Designed geometry: a line from (0, 0) to (10, 4) and a free point at (3, 7), in an unattached
sketch; the midpoint is (5, 2)."""

import math

import FreeCAD
import Part
import Sketcher

from SketcherTests.GuiTestCase import FreeCADGui, QtCore, QtGui, SketcherGuiTestCase

V = FreeCAD.Vector
SKETCHER = "User parameter:BaseApp/Preferences/Mod/Sketcher"
KEYMAP = "User parameter:BaseApp/Preferences/General"  # the fork keymap (ForkKeymap)
SKETCHER_VIEW = "User parameter:BaseApp/Preferences/Mod/Sketcher/View"


class SketchOnshapeTestCase(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        self.doc = FreeCAD.newDocument(type(self).__name__)
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 4, 0)), False)
        self.sketch.addGeometry(Part.Point(V(3, 7, 0)), False)
        self.doc.recompute()

    def tearDown(self):
        FreeCADGui.Selection.clearSelection()
        super().tearDown()

    def edit(self):
        FreeCADGui.getMainWindow().show()  # as the first GUI test of a process too
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(100)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit())

    def in_edit(self):
        return FreeCADGui.ActiveDocument.getInEdit() is not None

    def select(self, *names):
        FreeCADGui.Selection.clearSelection()
        for name in names:
            FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, name)


class TestSketchEscapeGui(SketchOnshapeTestCase):
    def tearDown(self):
        FreeCAD.ParamGet(SKETCHER).RemBool("LeaveSketchWithEscape")
        super().tearDown()

    def press_escape_in_view(self):
        view = FreeCADGui.ActiveDocument.ActiveView
        self.key_click(view.graphicsView(), QtCore.Qt.Key_Escape)
        self.flush_gui(100)

    def test_escape_with_no_tool_keeps_the_sketch_open(self):
        """No tool running: Esc in the 3D view leaves the sketch open and its dialog shown."""
        self.edit()
        self.press_escape_in_view()
        self.assertTrue(self.in_edit())
        self.assertIsNotNone(FreeCADGui.Control.activeDialog())

    def test_escape_leaves_the_sketch_with_the_preference_on(self):
        """The preference still works: with LeaveSketchWithEscape on, Esc closes the sketch (the
        check that the key reaches the sketch at all)."""
        FreeCAD.ParamGet(SKETCHER).SetBool("LeaveSketchWithEscape", True)
        self.edit()
        self.press_escape_in_view()
        self.assertTrue(self.wait_until(lambda: not self.in_edit(), timeout_ms=1000))


class TestSketchMidpointGui(SketchOnshapeTestCase):
    # Edge1 is the line; Vertex1 and Vertex2 its ends; Vertex3 the free point
    def run_midpoint(self, *names):
        self.edit()
        self.select(*names)
        FreeCADGui.runCommand("Sketcher_ConstrainMidpoint")
        self.flush_gui(100)
        self.assertEqual(self.sketch.solve(), 0)

    def assert_point_at_the_middle(self):
        self.assertEqual(self.sketch.ConstraintCount, 1)
        point = self.sketch.getPoint(1, 1)
        self.assertAlmostEqual(point.x, 5, places=6)
        self.assertAlmostEqual(point.y, 2, places=6)
        line = self.sketch.Geometry[0]
        middle = (line.StartPoint + line.EndPoint) * 0.5
        self.assertAlmostEqual((point - middle).Length, 0, places=6)

    def test_the_command_exists(self):
        self.assertIsNotNone(FreeCADGui.Command.get("Sketcher_ConstrainMidpoint"))

    def test_point_then_line(self):
        self.run_midpoint("Vertex3", "Edge1")
        self.assert_point_at_the_middle()

    def test_line_then_point(self):
        self.run_midpoint("Edge1", "Vertex3")
        self.assert_point_at_the_middle()

    def test_two_points_then_the_midpoint(self):
        """Onshape's three-point way: the line's start, its end, then the point between."""
        self.run_midpoint("Vertex1", "Vertex2", "Vertex3")
        self.assert_point_at_the_middle()

    def test_the_point_stays_at_the_middle_when_the_line_moves(self):
        self.run_midpoint("Vertex3", "Edge1")
        self.sketch.moveGeometry(0, 2, V(20, 10, 0), False)  # the line's end, by the solver
        self.assertEqual(self.sketch.solve(), 0)
        point = self.sketch.getPoint(1, 1)
        line = self.sketch.Geometry[0]
        middle = (line.StartPoint + line.EndPoint) * 0.5
        self.assertAlmostEqual((point - middle).Length, 0, places=6)

    def test_one_undo_step(self):
        self.doc.UndoMode = 1
        self.run_midpoint("Vertex3", "Edge1")
        self.assertEqual(self.doc.UndoNames[0], "Add midpoint constraint")
        self.doc.undo()
        self.assertEqual(self.sketch.ConstraintCount, 0)

    def test_an_arcs_middle(self):
        """A point and an arc (ops#656): the point goes to the middle of the arc itself, at the mean
        of its end angles (not the middle of its chord), and the arc stays; it follows when an end
        of the arc moves. The arc: centre (0, -20), radius 5, from 0.5 to 2.5 rad."""
        arc = Part.ArcOfCircle(Part.Circle(V(0, -20, 0), V(0, 0, 1), 5), 0.5, 2.5)
        self.sketch.addGeometry(arc, False)
        self.doc.recompute()
        self.run_midpoint("Vertex3", "Edge3")
        self.assertEqual(self.sketch.ConstraintCount, 1)
        self.assertEqual(self.sketch.Constraints[0].Type, "Midpoint")
        point = self.sketch.getPoint(1, 1)
        self.assertAlmostEqual(point.x, 5 * math.cos(1.5), places=6)
        self.assertAlmostEqual(point.y, -20 + 5 * math.sin(1.5), places=6)
        self.assertAlmostEqual(self.sketch.Geometry[2].Radius, 5, places=6)
        self.sketch.moveGeometry(2, 1, V(5, -20, 0), False)  # the arc's start, by the solver
        self.assertEqual(self.sketch.solve(), 0)
        g = self.sketch.Geometry[2]
        u = (g.FirstParameter + g.LastParameter) / 2
        point = self.sketch.getPoint(1, 1)
        self.assertAlmostEqual((point - g.value(u)).Length, 0, places=6)

    def test_a_lines_own_end_is_refused(self):
        self.run_midpoint("Vertex1", "Edge1")
        self.assertEqual(self.sketch.ConstraintCount, 0)


class TestSketchOverdefiningDimensionGui(SketchOnshapeTestCase):
    """A new dimension that would overdefine the sketch is made driven, as Onshape does: the line
    already has its horizontal distance 10, and a second one is placed on it."""

    def setUp(self):
        super().setUp()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 10))
        self.doc.recompute()
        params = FreeCAD.ParamGet(SKETCHER)
        self.show = params.GetBool("ShowDialogOnDistanceConstraint", True)
        params.SetBool("ShowDialogOnDistanceConstraint", False)

    def tearDown(self):
        FreeCAD.ParamGet(SKETCHER).SetBool("ShowDialogOnDistanceConstraint", self.show)
        super().tearDown()

    def dimension(self, command, *names):
        self.edit()
        self.select(*names)
        FreeCADGui.runCommand(command)
        self.flush_gui(100)

    def test_a_second_horizontal_distance_is_driven(self):
        self.dimension("Sketcher_ConstrainDistanceX", "Edge1")
        self.assertEqual(self.sketch.ConstraintCount, 2)
        self.assertFalse(self.sketch.Constraints[1].Driving)
        self.assertEqual(self.sketch.solve(), 0)

    def test_a_dimension_that_adds_a_constraint_stays_driving(self):
        self.dimension("Sketcher_ConstrainDistanceY", "Edge1")
        self.assertEqual(self.sketch.ConstraintCount, 2)
        self.assertTrue(self.sketch.Constraints[1].Driving)
        self.assertEqual(self.sketch.solve(), 0)

    def test_an_already_overdefined_sketch_keeps_the_new_dimension_driving(self):
        """The sketch is redundant before (two horizontal distances); a vertical distance adds a
        constraint, so it stays driving, and the old redundancy is left as it was."""
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 10))
        self.doc.recompute()
        self.dimension("Sketcher_ConstrainDistanceY", "Edge1")
        self.assertEqual(self.sketch.ConstraintCount, 3)
        self.assertTrue(self.sketch.Constraints[2].Driving)

    def slanted_rectangle(self):
        """The setUp sketch emptied, then a 20 x 10 rectangle turned 17.3 degrees: right angles,
        lengths on the bottom (Edge1) and the right side (Edge2); the top (Edge3) follows"""
        self.sketch.deleteAllGeometry()
        turn = math.radians(17.3)
        along, up = V(math.cos(turn), math.sin(turn), 0), V(-math.sin(turn), math.cos(turn), 0)
        corners = [V(), along * 20, along * 20 + up * 10, up * 10]
        for i in range(4):
            self.sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
        con = Sketcher.Constraint
        self.sketch.addConstraint([con("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
        self.sketch.addConstraint([con("Perpendicular", i, i + 1) for i in range(3)])
        self.sketch.addConstraint([con("Distance", 0, 20.0), con("Distance", 1, 10.0)])
        self.doc.recompute()
        self.assertEqual(self.sketch.solve(), 0)

    def assert_the_top_is_driven(self, *extra):
        """With `extra` in the slanted rectangle, a dimension on its top edge comes out driven"""
        self.slanted_rectangle()
        if extra:
            self.sketch.addConstraint(list(extra))
            self.doc.recompute()
        count, solved = self.sketch.ConstraintCount, self.sketch.solve()
        self.dimension("Sketcher_ConstrainDistance", "Edge3")
        self.assertEqual(self.sketch.ConstraintCount, count + 1)
        self.assertFalse(self.sketch.Constraints[-1].Driving)
        self.assertAlmostEqual(self.sketch.Constraints[-1].Value, 20, places=6)
        self.assertEqual(self.sketch.solve(), solved)

    def test_an_implied_length_on_a_slanted_edge_is_driven(self):
        self.assert_the_top_is_driven()

    def test_an_implied_length_beside_a_quiet_repeat_is_driven(self):
        """The sketch already repeats itself (its opposite sides parallel and equal)"""
        self.assert_the_top_is_driven(
            Sketcher.Constraint("Parallel", 0, 2), Sketcher.Constraint("Equal", 1, 3)
        )

    def test_an_implied_length_in_a_conflicting_sketch_is_driven(self):
        """The left side dimensioned 12 against the right side's 10: that conflict stays, and the
        top's length does not join it"""
        self.assert_the_top_is_driven(Sketcher.Constraint("Distance", 3, 12.0))

    def test_the_driven_dimension_is_one_undo_step(self):
        self.doc.UndoMode = 1
        self.dimension("Sketcher_ConstrainDistanceX", "Edge1")
        self.doc.undo()
        self.assertEqual(self.sketch.ConstraintCount, 1)
        self.assertTrue(self.sketch.Constraints[0].Driving)


class TestSketchDeleteGui(SketcherGuiTestCase):
    """Deleting a line deletes the constraints on it alone, as Onshape does (blind test F14): its
    own horizontal distance doesn't move onto the neighbours' points. Designed geometry: a bottom
    line from (0, 0) to (32, 0) between two upright side lines, joined at the bottom corners."""

    def setUp(self):
        super().setUp()
        self.doc = FreeCAD.newDocument("TestSketchDeleteGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(32, 0, 0)), False)
        self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(0, 10, 0)), False)
        self.sketch.addGeometry(Part.LineSegment(V(32, 0, 0), V(32, 10, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, 1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 2, 1))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 32))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 1))
        self.doc.recompute()

    def tearDown(self):
        FreeCADGui.Selection.clearSelection()
        super().tearDown()

    def delete_bottom_line(self):
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(100)
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Edge1")
        FreeCADGui.runCommand("Std_Delete")
        self.flush_gui(100)

    def test_the_lines_own_dimension_goes_with_it(self):
        self.delete_bottom_line()
        self.assertEqual(self.sketch.GeometryCount, 2)
        types = [c.Type for c in self.sketch.Constraints]
        self.assertNotIn("DistanceX", types)
        self.assertEqual(types, ["Vertical"])

    def test_redrawing_and_dimensioning_the_line_solves(self):
        """The journey of F14: the line is drawn again and dimensioned 32; the sketch solves with no
        redundancy (it went redundant when the old dimension had moved onto the side lines)."""
        self.delete_bottom_line()
        self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(32, 0, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 2, 1, 0, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 2, 2, 1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 2, 1, 2, 2, 32))
        self.assertEqual(self.sketch.solve(), 0)


# A top view centred on (5, 5) of the sketch (XY plane), 30 mm high, as in TestAutoConstraintsGui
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


class TestSketchShiftInferenceGui(SketcherGuiTestCase):
    """Shift held while drawing suppresses the inferences, as in Onshape: a line drawn from the
    end of line 0 to the right, level with it, gets a Coincident at its start and a Horizontal
    without Shift, and neither with Shift. Designed geometry: line 0 from (0, 2) to (4, 2)."""

    def setUp(self):
        super().setUp()
        if not QtGui.QFontDatabase.families():
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")
        self.params = []
        self.set_param(SKETCHER, "Bool", "ContinuousCreationMode", False)
        self.set_param(SKETCHER + "/Tools", "Int", "OnViewParameterVisibility", 0)
        FreeCADGui.activateWorkbench("SketcherWorkbench")
        self.doc = FreeCAD.newDocument("TestSketchShiftInferenceGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sketch.addGeometry(Part.LineSegment(V(0, 2, 0), V(4, 2, 0)), False)
        self.doc.recompute()

    def tearDown(self):
        from PySide6 import QtTest

        # a release without modifiers clears the application's modifier state, which a QTest press
        # with a modifier leaves "held" for every later test of the process (notes/build.md)
        QtTest.QTest.keyRelease(FreeCADGui.getMainWindow().windowHandle(), QtCore.Qt.Key_Shift)
        FreeCADGui.Selection.clearSelection()
        try:
            super().tearDown()
        finally:
            for path, kind, name, had, value in reversed(self.params):
                group = FreeCAD.ParamGet(path)
                if had:
                    getattr(group, "Set" + kind)(name, value)
                else:
                    getattr(group, "Rem" + kind)(name)

    def set_param(self, path, kind, name, value):
        group = FreeCAD.ParamGet(path)
        had = name in getattr(group, "Get" + kind + "s")()
        old = getattr(group, "Get" + kind)(name) if had else None
        self.params.append((path, kind, name, had, old))
        getattr(group, "Set" + kind)(name, value)

    def start_edit(self):
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.pump(200)
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.fix_view_height(self.view)
        self.set_camera(self.view, TOP_VIEW_CAMERA)
        self.viewport = self.view.graphicsView().viewport()

    def screen_point(self, x, y):
        """The viewport point of sketch point (x, y), corrected until the events map it there
        (TestAutoConstraintsGui.screen_point)."""
        target = V(x, y, 0)
        guess = V(target)
        for _ in range(20):
            hit = self.view.getPointOnFocalPlane(self.view.getPointOnScreen(guess))
            error = V(target.x - hit.x, target.y - hit.y, 0)
            if error.Length < 1e-6:
                break
            guess += error
        return self.viewport_to_qpoint(self.view, self.viewport, self.view.getPointOnScreen(guess))

    def draw_line(self, points):
        FreeCADGui.runCommand("Sketcher_CreateLine")
        self.flush_gui(150)
        for x, y in points:
            self.move(self.viewport, self.screen_point(x, y))
            self.flush_gui(200)
            point = self.screen_point(x, y)
            self.move(self.viewport, point)
            self.click(self.viewport, point)
            self.flush_gui(200)
        self.assertTrue(self.wait_until(lambda: self.sketch.GeometryCount == 2, 2000))
        self.flush_gui(150)

    def types(self):
        return sorted(c.Type for c in self.sketch.Constraints)

    def test_without_shift_the_line_is_inferred(self):
        self.start_edit()
        self.draw_line([(4, 2), (9, 2.05)])
        self.assertIn("Coincident", self.types())
        self.assertIn("Horizontal", self.types())

    def test_shift_held_suppresses_the_inferences(self):
        """Shift is held through the whole line: the Sketcher reads the application's modifier
        state (QGuiApplication.keyboardModifiers), which a QTest press of Shift with the Shift
        modifier sets off screen too; the synthetic mouse events carry no modifier."""
        from PySide6 import QtTest

        self.start_edit()
        QtTest.QTest.keyPress(
            FreeCADGui.getMainWindow().windowHandle(), QtCore.Qt.Key_Shift, QtCore.Qt.ShiftModifier
        )
        self.assertTrue(
            QtGui.QGuiApplication.keyboardModifiers() & QtCore.Qt.ShiftModifier,
            "Expected the application to see Shift held",
        )
        self.draw_line([(4, 2), (9, 2.05)])
        self.assertEqual(self.types(), [])


VIEW = "User parameter:BaseApp/Preferences/View"


class TestSketchColoursGui(SketcherGuiTestCase):
    """Onshape's sketch colours, with no colour set in the preferences (a theme pack sets its own):
    an under-constrained line is blue, a fully constrained sketch black on a light 3D view
    background and white on a dark one. Designed geometry: one line, blocked to constrain it."""

    BLUE = (0.24, 0.55, 1.0)
    BLACK = (0.13, 0.15, 0.16)
    WHITE = (0.95, 0.95, 0.96)

    def setUp(self):
        super().setUp()
        self.view_params = FreeCAD.ParamGet(VIEW)
        self.saved = {
            "Gradient": ("Bool", "Gradient" in self.view_params.GetBools(), self.view_params.GetBool("Gradient", True)),
            "RadialGradient": ("Bool", "RadialGradient" in self.view_params.GetBools(), self.view_params.GetBool("RadialGradient", False)),
            "BackgroundColor": ("Unsigned", "BackgroundColor" in self.view_params.GetUnsigneds(), self.view_params.GetUnsigned("BackgroundColor", 0)),
        }
        for name in ("EditedEdgeColor", "FullyConstrainedColor", "FullyConstraintElementColor"):
            if name in self.view_params.GetUnsigneds():
                self.skipTest("a colour is set in the preferences: " + name)
        self.doc = FreeCAD.newDocument("TestSketchColoursGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 4, 0)), False)
        self.doc.recompute()

    def tearDown(self):
        try:
            super().tearDown()
        finally:
            for name, (kind, had, value) in self.saved.items():
                if had:
                    getattr(self.view_params, "Set" + kind)(name, value)
                else:
                    getattr(self.view_params, "Rem" + kind)(name)

    def background(self, packed):
        self.view_params.SetBool("Gradient", False)
        self.view_params.SetBool("RadialGradient", False)
        self.view_params.SetUnsigned("BackgroundColor", packed)

    def line_colour(self):
        from pivy import coin

        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(150)
        search = coin.SoSearchAction()
        search.setName("CurvesMaterials0")
        search.setSearchingAll(True)
        view = FreeCADGui.ActiveDocument.ActiveView
        search.apply(view.getViewer().getSoRenderManager().getSceneGraph())
        path = search.getPath()
        self.assertIsNotNone(path, "Expected the sketch's curve materials")
        colour = path.getTail().diffuseColor.getValues()[0]
        return tuple(colour.getValue())

    def assert_colour(self, actual, expected):
        for a, e in zip(actual, expected):
            self.assertAlmostEqual(a, e, delta=0.01, msg=(actual, expected))

    def test_an_under_constrained_line_is_blue(self):
        self.assert_colour(self.line_colour(), self.BLUE)

    def test_fully_constrained_is_black_on_a_light_background(self):
        self.background(0xFFFFFFFF)
        self.sketch.addConstraint(Sketcher.Constraint("Block", 0))
        self.doc.recompute()
        self.assert_colour(self.line_colour(), self.BLACK)

    def test_fully_constrained_is_white_on_a_dark_background(self):
        self.background(0x1F1F1FFF)
        self.sketch.addConstraint(Sketcher.Constraint("Block", 0))
        self.doc.recompute()
        self.assert_colour(self.line_colour(), self.WHITE)

    # Onshape's dimensions (PL1c): black text and arrows, white on a dark background like the
    # fully constrained curves; a driven dimension grey.
    GREY = (0.525, 0.557, 0.588)

    def dimension_colours(self):
        from pivy import coin

        for name in ("ConstrainedDimColor", "NonDrivingConstrDimColor", "ExprBasedConstrDimColor"):
            if name in self.view_params.GetUnsigneds():
                self.skipTest("a colour is set in the preferences: " + name)
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(150)
        datum_type = coin.SoType.fromName("SoDatumLabel")
        labels = []

        def visit(node):
            if node.isOfType(datum_type):
                labels.append(node)
            if node.isOfType(coin.SoGroup.getClassTypeId()):
                for index in range(node.getNumChildren()):
                    visit(node.getChild(index))

        visit(FreeCADGui.ActiveDocument.ActiveView.getViewer().getSoRenderManager().getSceneGraph())
        return [tuple(label.textColor.getValue().getValue()) for label in labels]

    def test_a_dimension_is_black_on_a_light_background(self):
        self.background(0xFFFFFFFF)
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 10.0))
        self.doc.recompute()
        colours = self.dimension_colours()
        self.assertEqual(len(colours), 1, colours)
        self.assert_colour(colours[0], self.BLACK)

    def test_a_dimension_is_white_on_a_dark_background(self):
        self.background(0x1F1F1FFF)
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 10.0))
        self.doc.recompute()
        colours = self.dimension_colours()
        self.assertEqual(len(colours), 1, colours)
        self.assert_colour(colours[0], self.WHITE)

    def test_a_driven_dimension_is_grey(self):
        self.background(0xFFFFFFFF)
        index = self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 10.0))
        self.sketch.setDriving(index, False)
        self.doc.recompute()
        colours = self.dimension_colours()
        self.assertEqual(len(colours), 1, colours)
        self.assert_colour(colours[0], self.GREY)


class TestSketchDimensionLookGui(SketcherGuiTestCase):
    """Onshape's dimension look (ops#1422, GUI V6; onshape-facts PL1c): under the fork's keymap a
    dimension's number is upright on the screen, at the application's text size (the chips'),
    with one-pixel lines and filled arrowheads; under the FreeCAD keymap the label is as before
    (along its line, at the Sketcher's font size, the preferred line width). The look is drawn
    only: the sketch's constraints are the same either way. Designed geometry: a 50 mm line at
    30 degrees with its Distance, and a 60 mm horizontal line with a driven DistanceX. Off screen
    the view never renders, so the test reads the label nodes' fields; the drawn result is in the
    lane's before/after screenshots."""

    PREFS = (
        (KEYMAP, "String", "Keymap"),
        (VIEW, "Int", "EditSketcherFontSize"),
        (SKETCHER_VIEW, "Int", "DimensionalConstraintLineWidth"),
        (VIEW, "Float", "ViewScalingFactor"),
    )

    def setUp(self):
        super().setUp()
        self.saved = []
        for path, kind, name in self.PREFS:
            group = FreeCAD.ParamGet(path)
            had = name in getattr(group, "Get" + kind + "s")()
            self.saved.append((group, kind, name, had, getattr(group, "Get" + kind)(name)))
        # A Sketcher font size the application's text is not, and the stock line width
        FreeCAD.ParamGet(VIEW).SetInt("EditSketcherFontSize", 31)
        FreeCAD.ParamGet(SKETCHER_VIEW).SetInt("DimensionalConstraintLineWidth", 2)
        FreeCAD.ParamGet(VIEW).SetFloat("ViewScalingFactor", 1.0)
        self.doc = FreeCAD.newDocument("TestSketchDimensionLookGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        slanted = self.sketch.addGeometry(
            Part.LineSegment(V(0, 0, 0), V(25 * math.sqrt(3), 25, 0)), False
        )
        level = self.sketch.addGeometry(Part.LineSegment(V(0, -20, 0), V(60, -20, 0)), False)
        self.sketch.addConstraint(Sketcher.Constraint("Distance", slanted, 50.0))
        driven = self.sketch.addConstraint(Sketcher.Constraint("DistanceX", level, 1, level, 2, 60.0))
        self.sketch.setDriving(driven, False)
        self.doc.recompute()
        self.before = [(c.Type, c.Driving, c.Value) for c in self.sketch.Constraints]

    def tearDown(self):
        try:
            if FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.getInEdit():
                FreeCADGui.ActiveDocument.resetEdit()
                self.flush_gui(100)
            super().tearDown()
        finally:
            for group, kind, name, had, value in self.saved:
                if had:
                    getattr(group, "Set" + kind)(name, value)
                else:
                    getattr(group, "Rem" + kind)(name)

    def labels(self, keymap):
        """The sketch's dimension labels in edit under `keymap`."""
        from pivy import coin

        FreeCAD.ParamGet(KEYMAP).SetString("Keymap", keymap)
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(150)
        datum_type = coin.SoType.fromName("SoDatumLabel")
        found = []

        def visit(node):
            if node.isOfType(datum_type):
                found.append(node)
            if node.isOfType(coin.SoGroup.getClassTypeId()):
                for index in range(node.getNumChildren()):
                    visit(node.getChild(index))

        visit(FreeCADGui.ActiveDocument.ActiveView.getViewer().getSoRenderManager().getSceneGraph())
        self.assertEqual(len(found), 2, "expected the Distance and the driven DistanceX labels")
        look = [
            (bool(label.upright.getValue()), label.lineWidth.getValue(), label.size.getValue())
            for label in found
        ]
        self.view_dpr = self.dpr()
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(100)
        return look

    def dpr(self):
        """The 3D view's device pixel ratio, as the Sketcher scales its sizes."""
        return self.device_pixel_ratio(
            FreeCADGui.ActiveDocument.ActiveView.graphicsView().viewport()
        )

    def points(self, pixels, dpr):
        """SoDatumLabel's size for a text `pixels` high (EditModeCoinManager's conversion, its
        std::lround rounding half away from zero)."""
        dpi = int(QtGui.QGuiApplication.primaryScreen().logicalDotsPerInchX())
        return math.floor(pixels * dpr * 72.0 / dpi + 0.5)

    def test_a_dimension_is_upright_thin_at_the_text_size_under_the_fork_keymap(self):
        look = self.labels("Onshape")
        dpr = self.view_dpr
        text = int(QtGui.QFontMetricsF(QtGui.QGuiApplication.font()).height())
        self.assertNotEqual(self.points(text, dpr), self.points(31, dpr), "sizes must differ")
        for upright, width, size in look:
            self.assertTrue(upright)
            self.assertAlmostEqual(width, 1.0 * dpr, places=5)
            self.assertEqual(size, self.points(text, dpr))
        self.assertEqual([(c.Type, c.Driving, c.Value) for c in self.sketch.Constraints], self.before)

    def test_the_freecad_keymap_keeps_its_dimensions(self):
        look = self.labels("FreeCAD")
        dpr = self.view_dpr
        for upright, width, size in look:
            self.assertFalse(upright)
            self.assertAlmostEqual(width, 2.0 * dpr, places=5)
            self.assertEqual(size, self.points(31, dpr))
        self.assertEqual([(c.Type, c.Driving, c.Value) for c in self.sketch.Constraints], self.before)


class TestSketchUprightPickGui(SketcherGuiTestCase):
    """The whole upright number of a dimension is pickable (ops#1422, V6 review F1). A vertical
    distance's number is upright under the fork's keymap, so its width runs across the line. Coin
    culls a pick against each constraint's bounding box, and that box used to hold the text along
    the line only. On the side away from the line that box reached only a quarter of the label
    image's height (about half the drawn text's) past its centre, so most of that half of the
    upright number could not be picked.
    Designed geometry: a vertical 123.45 mm line with its Distance, its number 30 mm to the +x
    side. A row of picks through the number must reach as far on both sides of its centre, and a
    click on the side away from the line selects the dimension. The view must have drawn the
    label: off screen it never renders, so the test skips there."""

    def setUp(self):
        super().setUp()
        self.keymap = FreeCAD.ParamGet(KEYMAP)
        had = "Keymap" in self.keymap.GetStrings()
        saved = self.keymap.GetString("Keymap")
        self.addCleanup(
            lambda: self.keymap.SetString("Keymap", saved)
            if had
            else self.keymap.RemString("Keymap")
        )
        self.keymap.SetString("Keymap", "Onshape")
        self.doc = FreeCAD.newDocument("TestSketchUprightPickGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.length = 123.45
        line = self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(0, self.length, 0)), False)
        self.dimension = self.sketch.addConstraint(Sketcher.Constraint("Distance", line, self.length))
        # the label's normal is (-dir.y, dir.x) = (-1, 0): a negative distance puts it at +x
        self.sketch.setLabelDistance(self.dimension, -30.0)
        self.sketch.setLabelPosition(self.dimension, 0.0)
        self.doc.recompute()

    def tearDown(self):
        try:
            FreeCADGui.Selection.clearPreselection()
            FreeCADGui.Selection.clearSelection()
            if FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.getInEdit():
                FreeCADGui.ActiveDocument.resetEdit()
                self.flush_gui(100)
        finally:
            super().tearDown()

    def picks_dimension(self, point):
        import SketcherGui

        info = SketcherGui.getActiveSketchPreselection(point)
        names = (info or {}).get("SubElementNames") or []
        return "Constraint%d" % (self.dimension + 1) in names

    def test_the_whole_upright_number_of_a_vertical_distance_is_picked(self):
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(150)
        view = FreeCADGui.ActiveDocument.ActiveView
        self.fix_view_height(view)
        view.viewTop()
        view.fitAll()
        self.flush_gui(300)
        viewport = view.graphicsView().viewport()
        viewport.repaint()
        self.flush_gui(200)

        # The number's centre: the line's midpoint plus LabelDistance along the line's normal
        # (SoDatumLabel's calculateDistanceGeometry: normal = (-dir.y, dir.x) = (-1, 0))
        centre = [int(v) for v in view.getPointOnViewport(V(30.0, self.length / 2, 0))]
        if not self.picks_dimension(tuple(centre)):
            if QtGui.QGuiApplication.platformName() == "offscreen":
                self.skipTest("off screen the view never draws the label's text")
            self.fail("the number's centre %s does not pick the dimension" % (centre,))

        # Walk out from the centre along the screen row until the picks stop, both ways
        reach = {}
        for sign in (-1, 1):
            offset = 0
            while offset < 200 and self.picks_dimension((centre[0] + sign * (offset + 1), centre[1])):
                offset += 1
            reach[sign] = offset
        self.assertGreater(min(reach.values()), 0, reach)
        self.assertGreaterEqual(
            min(reach.values()),
            0.8 * max(reach.values()),
            "the number is picked further on one side than the other: %s" % (reach,),
        )

        # A click on the number's side away from the line (+x on the screen) selects the dimension
        away = (centre[0] + int(0.75 * reach[1]), centre[1])
        FreeCADGui.Selection.clearSelection()
        self.click(viewport, self.viewport_to_qpoint(view, viewport, away))
        picked = [
            sub
            for sel in FreeCADGui.Selection.getSelectionEx(self.doc.Name)
            for sub in sel.SubElementNames
        ]
        self.assertIn("Constraint%d" % (self.dimension + 1), picked)


class TestSketchClosestMatchGui(SketcherGuiTestCase):
    """A missing sketch reference offers its closest match from inside the sketch (ops#644, the
    user's report 13), as Onshape's repair does: the sketch's status line says so, and its link
    (the command Sketcher_UseClosestReferenceMatches) takes the match in one undo step.

    Designed geometry, as TestSketchMissingExternal.testUnmappedSlotClosedFloor: a 30 x 30 U
    face, its slot (10..20) from y = 10 to the back, taken whole as external geometry; then the
    slot's mouth is closed, a square with a 10 x 15 hole. The link breaks with the face as its
    candidate."""

    def setUp(self):
        super().setUp()
        self.doc = FreeCAD.newDocument("TestSketchClosestMatchGui")
        self.doc.UndoMode = 1
        self.plate = self.doc.addObject("Part::Feature", "Plate")
        self.plate.Shape = Part.Face(
            self.wire([(0, 0), (30, 0), (30, 30), (20, 30), (20, 10), (10, 10), (10, 30), (0, 30)])
        )
        self.doc.recompute()
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "OnPlate")
        self.sketch.addExternal(self.plate.Name, "Face1")
        self.doc.recompute()
        self.plate.Shape = Part.makeFace(
            [
                self.wire([(0, 0), (30, 0), (30, 30), (0, 30)]),
                self.wire([(10, 10), (20, 10), (20, 25), (10, 25)]),
            ],
            "Part::FaceMakerBullseye",
        )
        self.doc.recompute()

    def tearDown(self):
        FreeCADGui.Selection.clearSelection()
        super().tearDown()

    @staticmethod
    def wire(points):
        return Part.makePolygon([V(x, y, 10) for x, y in points + points[:1]])

    def status_texts(self):
        from PySide import QtWidgets

        return [
            label.text()
            for label in FreeCADGui.getMainWindow().findChildren(QtWidgets.QLabel)
            if label.isVisible() or label.text()
        ]

    def test_the_status_line_offers_the_closest_match(self):
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())
        self.assertIn("Warning", self.sketch.State)
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(150)
        texts = self.status_texts()
        self.assertTrue(any("Missing references" in t for t in texts), texts)
        self.assertTrue(any("Use the closest match" in t for t in texts), texts)

    def test_the_closest_match_repairs_the_sketch_in_one_step(self):
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(150)
        FreeCADGui.runCommand("Sketcher_UseClosestReferenceMatches")
        self.flush_gui(150)
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())
        self.assertEqual(self.doc.UndoNames[0], "Use closest reference matches")
        texts = self.status_texts()
        self.assertFalse(any("Missing references" in t for t in texts), texts)
