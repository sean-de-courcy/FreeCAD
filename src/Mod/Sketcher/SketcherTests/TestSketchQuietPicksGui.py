# SPDX-License-Identifier: LGPL-2.1-or-later

"""A wrong or repeated pick, and a cut, say nothing loud (FreeCAD-CH, ops#1455).

Counted: the notifications behind the bubbles (the notification area's own list), and the text of the
tool's hint area. Under Onshape's keymap a pick a tool cannot use is one line in the hint area, a pick
that asks for what is so already says nothing, and a cut raises one bubble at most; under FreeCAD's
keymap a wrong pick is still a bubble.

Designed geometry: lines 0 (0, 0)-(10, 0), 1 (0, 4)-(10, 5), 2 (0, 8)-(10, 10), and what a test adds.
"""

import re

import FreeCAD
import Part
import Sketcher
from PySide import QtWidgets

from SketcherTests.GuiTestCase import FreeCADGui
from SketcherTests.TestSketchOnshapeToolsGui import SKETCHER, SketchToolsTestCase

V = FreeCAD.Vector
GENERAL = "User parameter:BaseApp/Preferences/General"


def line(x1, y1, x2, y2):
    return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))


class QuietTestCase(SketchToolsTestCase):
    """Counts the notifications an action raises, and reads the hint area."""

    markers = 0

    def setUp(self):
        super().setUp()
        self.menu = self.tree = None
        for button in FreeCADGui.getMainWindow().statusBar().findChildren(QtWidgets.QPushButton):
            trees = button.menu().findChildren(QtWidgets.QTreeWidget) if button.menu() else []
            if trees:
                self.menu, self.tree = button.menu(), trees[0]
        if self.tree is None:
            self.skipTest("no notification area in this window")

    def use_freecad_keymap(self):
        self.set_param(GENERAL, "String", "Keymap", "FreeCAD")

    def bubbles(self):
        """Every notification of this sketch in the area's list, newest first."""
        self.menu.aboutToShow.emit()
        items = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        texts = [item.data(2, 0) for item in items if self.doc.Name in str(item.data(1, 0))]
        self.menu.aboutToHide.emit()
        return texts

    def new_bubbles(self, action):
        # The area counts a text equal to its newest one on that entry: put another in between
        QuietTestCase.markers += 1
        FreeCAD.Console.PrintUserWarning("Marker", f"marker {QuietTestCase.markers}\n")
        self.pump(300)
        before = len(self.bubbles())
        action()
        self.pump(450)  # past the area's 250 ms inhibit timer
        after = self.bubbles()
        return after[: len(after) - before]

    def hint_area(self):
        return FreeCADGui.getMainWindow().statusBar().findChild(QtWidgets.QLabel, "hintLabel")

    def hint(self):
        return re.sub("<[^>]+>", "", self.hint_area().text())

    def run_on(self, command, *names):
        self.select(*names)
        FreeCADGui.runCommand(command)

    def assert_quiet(self, command, *names):
        self.assertEqual(self.new_bubbles(lambda: self.run_on(command, *names)), [])


class TestSketchQuietPicksGui(QuietTestCase):
    def build(self):
        self.sketch.addGeometry([line(0, 0, 10, 0), line(0, 4, 10, 5), line(0, 8, 10, 10)], False)

    # --- what holds already: nothing at all ---

    def test_horizontal_again_says_nothing(self):
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainHorizontal", "Edge1")
        self.assertEqual(self.hint(), "")
        self.assertEqual(self.sketch.ConstraintCount, 1)

    def test_a_switched_off_horizontal_does_not_hold(self):
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 1))
        self.sketch.setActive(0, False)
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainHorizontal", "Edge2")
        self.assertIn("already has a horizontal constraint", self.hint())

    def test_a_switched_off_fix_does_not_hold(self):
        self.sketch.addConstraint(Sketcher.Constraint("Block", 1))
        self.sketch.setActive(0, False)
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainBlock", "Edge2")
        self.assertIn("already has a block constraint", self.hint())

    def test_concentric_on_a_switched_off_coincidence_is_a_hint_line(self):
        circle = lambda x, r: Part.Circle(V(x, 20, 0), V(0, 0, 1), r)
        self.sketch.addGeometry([circle(0, 2), circle(0, 3)], False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 3, 3, 4, 3))
        self.sketch.setActive(0, False)
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainConcentric", "Edge4", "Edge5")
        self.assertIn("No concentric constraint was added", self.hint())

    def test_a_vertex_beside_a_horizontal_line_is_told(self):
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainHorizontal", "Edge1", "Vertex3")
        self.assertIn("cannot be constrained horizontally or vertically", self.hint())

    def test_fix_again_still_fixes_the_others(self):
        self.sketch.addConstraint(Sketcher.Constraint("Block", 0))
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainBlock", "Edge1", "Edge2")
        self.assertEqual(self.hint(), "")
        self.assertEqual([(c.Type, c.First) for c in self.sketch.Constraints], [("Block", 0), ("Block", 1)])

    def test_concentric_again_says_nothing(self):
        circle = lambda x, r: Part.Circle(V(x, 20, 0), V(0, 0, 1), r)
        self.sketch.addGeometry([circle(0, 2), circle(0, 3)], False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 3, 3, 4, 3))
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainConcentric", "Edge4", "Edge5")
        self.assertEqual(self.hint(), "")
        self.assertEqual(self.sketch.ConstraintCount, 1)

    # --- a refusal: one line in the hint area ---

    def test_vertical_on_a_horizontal_line_is_a_hint_line(self):
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainVertical", "Edge1")
        self.assertIn("already has a horizontal constraint", self.hint())
        self.assertEqual(self.sketch.ConstraintCount, 1)

    def test_a_wrong_selection_is_a_hint_line_until_the_next_selection(self):
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainEqual", "Edge1")
        self.assertIn("Select at least two lines", self.hint())
        self.select("Edge1", "Edge2")
        self.assertEqual(self.hint(), "")
        FreeCADGui.runCommand("Sketcher_ConstrainEqual")
        self.assertEqual([c.Type for c in self.sketch.Constraints], ["Equal"])

    def test_a_refused_model_pick_keeps_its_line(self):
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        along_x = [
            f"Edge{i}"
            for i, edge in enumerate(box.Shape.Edges, 1)
            if abs(edge.tangentAt(edge.FirstParameter).x) > 0.9
        ]
        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, box.Name, along_x[0])
        new = self.new_bubbles(lambda: FreeCADGui.runCommand("Sketcher_ConstrainEqual"))
        self.assertEqual(new, [])
        self.assertIn("Select at least two lines", self.hint())
        self.assertEqual([s.ObjectName for s in FreeCADGui.Selection.getSelectionEx()], [box.Name])
        self.assertEqual(len(self.sketch.ExternalGeometry), 0)

    def test_two_fixed_lines_show_the_first_sentence(self):
        self.sketch.addConstraint([Sketcher.Constraint("Block", 0), Sketcher.Constraint("Block", 1)])
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainParallel", "Edge1", "Edge2")
        self.assertEqual(self.hint(), "Cannot add a constraint between two fixed geometries")
        self.assertEqual(self.sketch.ConstraintCount, 2)

    def test_the_line_goes_with_the_sketch(self):
        self.start_edit()
        self.run_on("Sketcher_ConstrainEqual", "Edge1")
        self.assertNotEqual(self.hint(), "")
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(100)
        self.assertEqual(self.hint(), "")

    def test_coincident_goes_on_after_a_fixed_pair(self):
        self.sketch.addConstraint([Sketcher.Constraint("Block", 0), Sketcher.Constraint("Block", 1)])
        self.start_edit()
        self.assert_quiet("Sketcher_ConstrainCoincidentUnified", "Vertex1", "Vertex3", "Vertex5")
        self.assertEqual(self.hint(), "Cannot add a constraint between two fixed geometries")
        added = [c for c in self.sketch.Constraints if c.Type == "Coincident"]
        self.assertEqual([(c.First, c.Second) for c in added], [(0, 2)])

    def test_the_tool_shows_it_before_its_step_until_the_next_click(self):
        self.set_param(SKETCHER, "Bool", "ContinuousConstraintMode", True)
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.runCommand("Sketcher_ConstrainVertical")
        self.flush_gui(100)
        step = self.hint()
        self.assertNotEqual(step, "")
        self.assertEqual(self.new_bubbles(lambda: self.click_at(4, 0)), [])
        self.assertIn("already has a horizontal constraint", self.hint())
        self.assertTrue(self.hint().endswith(step), self.hint())
        self.click_at(4, -4)  # empty space
        self.assertEqual(self.hint(), step)

    def test_a_refusal_is_a_bubble_when_the_hint_area_is_hidden(self):
        self.start_edit()
        area = self.hint_area()
        area.setVisible(False)
        self.addCleanup(area.setVisible, True)
        new = self.new_bubbles(lambda: self.run_on("Sketcher_ConstrainEqual", "Edge1"))
        self.assertEqual(len(new), 1, new)

    # --- the substitution box ---

    def test_tangent_on_joined_ends_opens_no_box(self):
        self.sketch.addGeometry(line(10, 0, 18, 6), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 3, 1))
        self.start_edit()
        state = self.answer_modals()
        self.run_on("Sketcher_ConstrainTangent", "Edge1", "Edge4")
        self.pump(300)
        state["stop"] = True
        self.assertEqual(state["seen"], [])
        self.assertEqual([c.Type for c in self.sketch.Constraints], ["Tangent"])

    def test_the_box_opens_when_its_own_preference_is_on(self):
        self.set_param(SKETCHER + "/General", "Bool", "NotifyConstraintSubstitutionsOnshape", True)
        self.sketch.addGeometry(line(10, 0, 18, 6), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 3, 1))
        self.start_edit()
        state = self.answer_modals()
        self.run_on("Sketcher_ConstrainTangent", "Edge1", "Edge4")
        self.pump(300)
        state["stop"] = True
        self.assertEqual(len(state["seen"]), 1)

    # --- FreeCAD's keymap: as before, but the untrue second text ---

    def test_a_command_outside_the_constraints_is_a_hint_line_too(self):
        """Raising the degree of a B-spline and a line, which is none; under FreeCAD's keymap, a
        bubble."""
        curve = Part.BSplineCurve([V(0, 15, 0), V(4, 18, 0), V(8, 12, 0), V(12, 15, 0)])
        self.sketch.addGeometry(curve, False)
        self.start_edit()
        self.assert_quiet("Sketcher_BSplineIncreaseDegree", "Edge4", "Edge1")
        self.assertIn("not a B-spline", self.hint())
        self.use_freecad_keymap()
        new = self.new_bubbles(lambda: self.run_on("Sketcher_BSplineIncreaseDegree", "Edge4", "Edge1"))
        self.assertEqual(len(new), 1, new)
        self.assertIn("not a B-spline", new[0])

    def test_freecad_keymap_keeps_one_bubble(self):
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.use_freecad_keymap()
        self.start_edit()
        new = self.new_bubbles(lambda: self.run_on("Sketcher_ConstrainHorizontal", "Edge1"))
        self.assertEqual(len(new), 1, new)
        self.assertIn("already has a horizontal constraint", new[0])
        new = self.new_bubbles(lambda: self.run_on("Sketcher_ConstrainEqual", "Edge1"))
        self.assertEqual(len(new), 1, new)
        self.assertEqual(self.hint(), "")


class TestSketchQuietCutsGui(QuietTestCase):
    """Line 0 (0, 0)-(20, 0) and, across it at x = 12, line 1; the cut takes x > 12."""

    def build(self):
        self.sketch.addGeometry([line(0, 0, 20, 0), line(12, -5, 12, 5), line(0, 9, 20, 9)], False)

    def trim(self):
        return self.new_bubbles(lambda: self.sketch.trim(0, V(16, 0, 0)))

    def test_the_cut_line_s_own_length_goes_without_a_word(self):
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 20.0))
        self.start_edit()
        self.assertEqual(self.trim(), [])
        self.assertNotIn("Distance", [c.Type for c in self.sketch.Constraints])

    def test_a_level_or_upright_line_s_own_length_goes_without_a_word(self):
        """As the Dimension tool stores it: DistanceX or DistanceY between the line's ends
        (ops#1581)."""
        self.sketch.addGeometry([line(40, 0, 40, 20), line(35, 12, 45, 12)], False)
        self.sketch.addConstraint(
            [
                Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 20.0),
                Sketcher.Constraint("DistanceY", 3, 1, 3, 2, 20.0),
            ]
        )
        self.start_edit()
        self.assertEqual(self.trim(), [])
        self.assertNotIn("DistanceX", [c.Type for c in self.sketch.Constraints])
        upright = next(
            i for i, g in enumerate(self.sketch.Geometry) if abs(g.StartPoint.x - g.EndPoint.x) < 1e-9 and g.StartPoint.x > 39
        )
        self.assertEqual(self.new_bubbles(lambda: self.sketch.trim(upright, V(40, 16, 0))), [])
        self.assertNotIn("DistanceY", [c.Type for c in self.sketch.Constraints])

    def test_a_named_level_length_is_told(self):
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 20.0))
        self.sketch.renameConstraint(0, "Width")
        self.start_edit()
        new = self.trim()
        self.assertEqual(len(new), 1, new)
        self.assertIn("Trim removed 1 constraint.", new[0])

    def test_a_slanted_line_s_width_is_told(self):
        """Not its length: DistanceX between the ends of a line that isn't level."""
        self.sketch.addGeometry([line(40, 0, 60, 10), line(52, -5, 52, 15)], False)
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 3, 1, 3, 2, 20.0))
        self.start_edit()
        new = self.new_bubbles(lambda: self.sketch.trim(3, V(56, 8, 0)))
        self.assertNotIn("DistanceX", [c.Type for c in self.sketch.Constraints])
        self.assertEqual(len(new), 1, new)

    def test_a_named_length_is_told(self):
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 20.0))
        self.sketch.renameConstraint(0, "Width")
        self.start_edit()
        new = self.trim()
        self.assertEqual(len(new), 1, new)
        self.assertIn("Trim removed 1 constraint.", new[0])

    def test_what_else_a_cut_drops_is_one_bubble_with_a_count(self):
        self.sketch.addConstraint(
            [Sketcher.Constraint("Distance", 0, 20.0), Sketcher.Constraint("Equal", 0, 2)]
        )
        self.start_edit()
        new = self.trim()
        self.assertNotIn("Equal", [c.Type for c in self.sketch.Constraints])
        self.assertEqual(len(new), 1, new)
        self.assertIn("Trim removed 1 constraint.", new[0])

