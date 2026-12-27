# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1455, saddle start round 2; notes/sketcher-saddle-start-2-1455.md in the ops repo):
# a Perpendicular added between two lines in the GUI stores them in pick order (First = the first
# line picked), so the turned start's side follows the pick order as Onshape's does (oracle O1c:
# picks (L1, L0) give L1 down, (L0, L1) up; the solved directions satisfy cross(pick 1, pick 2) > 0).
# A line and a curve keep the curve First, as before. Designed geometry: two joined lines.

import FreeCAD
import Part
import Sketcher
from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase

TOP_VIEW_CAMERA = """#Inventor V2.1 ascii
OrthographicCamera {
  viewportMapping ADJUST_CAMERA
  position 14 5 100
  orientation 0 0 1 0
  nearDistance 1
  farDistance 200
  aspectRatio 1
  focalDistance 100
  height 40
}
"""

V = FreeCAD.Vector
C = Sketcher.Constraint


class TestSketchSaddleStartGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        self.doc = FreeCAD.newDocument(type(self).__name__)
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        # L0 (0,0)-(10,0) held (origin, Horizontal, length 10); L1 drawn straight on from L0's end
        # (on the saddle of a Perpendicular), length 8
        self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)))
        self.sketch.addGeometry(Part.LineSegment(V(10, 0, 0), V(18, 0, 0)))
        self.sketch.addConstraint(
            [
                C("Coincident", 1, 1, 0, 2),
                C("Coincident", 0, 1, -1, 1),
                C("Horizontal", 0),
                C("Distance", 0, 10),
                C("Distance", 1, 8),
            ]
        )
        self.doc.recompute()

    def constrain(self, *subs):
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected sketch edit mode")
        FreeCADGui.Selection.clearSelection()
        for sub in subs:
            FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, sub)
        FreeCADGui.runCommand("Sketcher_ConstrainPerpendicular")
        self.flush_gui(300)
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(100)
        self.doc.recompute()

    def perpendicular(self):
        found = [c for c in self.sketch.Constraints if c.Type == "Perpendicular"]
        self.assertEqual(len(found), 1, [c.Type for c in self.sketch.Constraints])
        return found[0]

    def assertEnd(self, x, y):
        end = self.sketch.Geometry[1].EndPoint
        self.assertLess((end - V(x, y, 0)).Length, 1e-7, "L1 ends at %s, not (%g, %g)" % (end, x, y))
        self.assertLess((self.sketch.Geometry[1].StartPoint - V(10, 0, 0)).Length, 1e-7)
        self.assertEqual(list(self.sketch.ConflictingConstraints), [])

    # T12: picks (L1, L0): First is L1 and L1 turns down; picks (L0, L1): First is L0, L1 turns up
    def test_picks_L1_then_L0_turn_L1_down(self):
        self.constrain("Edge2", "Edge1")
        c = self.perpendicular()
        self.assertEqual((c.First, c.Second), (1, 0))
        self.assertEnd(10, -8)

    def test_picks_L0_then_L1_turn_L1_up(self):
        self.constrain("Edge1", "Edge2")
        c = self.perpendicular()
        self.assertEqual((c.First, c.Second), (0, 1))
        self.assertEnd(10, 8)

    # T12b: the tool's other path: the command run with nothing selected, then two clicks in the view.
    # The lines lie off the sketch's axes, so that a click can only hit them
    def clicked(self, *points):
        sketch = self.doc.addObject("Sketcher::SketchObject", "Clicked")
        sketch.addGeometry(Part.LineSegment(V(5, 5, 0), V(15, 5, 0)))
        sketch.addGeometry(Part.LineSegment(V(15, 5, 0), V(23, 5, 0)))
        sketch.addConstraint(
            [
                C("Coincident", 1, 1, 0, 2),
                C("DistanceX", 0, 1, 5),
                C("DistanceY", 0, 1, 5),
                C("Horizontal", 0),
                C("Distance", 0, 10),
                C("Distance", 1, 8),
            ]
        )
        self.doc.recompute()
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(sketch.Name)
        self.flush_gui(200)
        view = FreeCADGui.ActiveDocument.ActiveView
        self.fix_view_height(view)
        self.set_camera(view, TOP_VIEW_CAMERA)
        viewport = view.graphicsView().viewport()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.runCommand("Sketcher_ConstrainPerpendicular")
        self.flush_gui(300)
        for x, y in points:
            # the view and the events disagree in a tall viewport: correct until they agree
            guess = V(x, y, 0)
            for _ in range(20):
                hit = view.getPointOnFocalPlane(view.getPointOnScreen(guess))
                guess += V(x - hit.x, y - hit.y, 0)
            at = self.viewport_to_qpoint(view, viewport, view.getPointOnScreen(guess))
            self.move(viewport, at)
            self.flush_gui(200)
            self.click(viewport, at)
            self.flush_gui(200)
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(100)
        self.doc.recompute()
        found = [c for c in sketch.Constraints if c.Type == "Perpendicular"]
        self.assertEqual(len(found), 1, [c.Type for c in sketch.Constraints])
        return (found[0].First, found[0].Second), sketch.Geometry[1].EndPoint

    def test_clicks_follow_the_pick_order(self):
        for picks, stored, y in (
            (((20, 5), (9, 5)), (1, 0), -3),
            (((9, 5), (20, 5)), (0, 1), 13),
        ):
            with self.subTest(picks=picks):
                order, end = self.clicked(*picks)
                self.assertEqual(order, stored)
                self.assertLess((end - V(15, y, 0)).Length, 1e-7, end)

    # a line and an arc: the arc stays First (the line is GeoId2), whichever is picked first
    def test_a_line_and_an_arc_keep_the_arc_first(self):
        arc = self.sketch.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(30, 10, 0), V(0, 0, 1), 3), 0.5, 2.5)
        )
        line = self.sketch.addGeometry(Part.LineSegment(V(20, -10, 0), V(25, -5, 0)))
        self.doc.recompute()
        for picks in (("Edge%d" % (line + 1), "Edge%d" % (arc + 1)),
                      ("Edge%d" % (arc + 1), "Edge%d" % (line + 1))):
            with self.subTest(picks=picks):
                before = self.sketch.ConstraintCount
                self.constrain(*picks)
                added = self.sketch.Constraints[before:]
                self.assertEqual([c.Type for c in added], ["Perpendicular"])
                self.assertEqual((added[0].First, added[0].Second), (arc, line))
                self.sketch.delConstraint(before)
                self.doc.recompute()
