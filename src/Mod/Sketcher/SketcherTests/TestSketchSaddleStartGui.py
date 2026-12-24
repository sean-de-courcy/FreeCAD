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
