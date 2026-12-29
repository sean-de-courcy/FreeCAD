# SPDX-License-Identifier: LGPL-2.1-or-later

"""A sketch saved with constraints left out stays as saved until something it depends on changes
(FreeCAD-CH, ops#1557).

A release before this one could not apply an edit, left the constraints in conflict out with a warning,
and the file was saved like that. A later release that can apply it must not do so because the file is
opened or recomputed: only a change does. The same for the state an undo or an aborted step brings back.

The figure: a slot from y = 30 down to a half circle, 20 wide, closed by a line across its top whose
right end is NOT tied to the side, and a solid on it. The used circle and the used lines beside it then
go to 21 wide and up by 0.5. As saved, the slot is still the drawn one, closed, with the volume of a
20 x 30 rectangle and a half circle. With the edit applied the sides stand 21 apart, the top line is
still 20 long, the outline is open and the solid fails. All numbers are worked out by hand."""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher
from FreeCAD import Vector as V

C = Sketcher.Constraint
R, TOP, THICK = 10.0, 30.0, 5.0
UP, WIDER = 0.5, 10.5  # where the used circle went, and its radius and the used lines' distance
VOLUME = THICK * (2 * R * TOP + math.pi * R * R / 2)
KEPT = "stays as it is. Change a dimension or a constraint"


class TestSketchHeldAsSaved(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="heldassaved")
        self.files = 0
        self.doc = None

    def tearDown(self):
        self.close()

    def close(self):
        if self.doc is not None:
            App.closeDocument(self.doc.Name)
            self.doc = None

    # -- the document

    def used(self):
        """the circle and the two lines the slot is held to, each with its dimensions"""
        ref = self.doc.addObject("Sketcher::SketchObject", "Ref")
        ref.addGeometry(
            [
                Part.Circle(V(0, 0, 0), V(0, 0, 1), R),
                Part.LineSegment(V(-R, TOP, 0), V(-R, 60, 0)),
                Part.LineSegment(V(R, TOP, 0), V(R, 60, 0)),
            ]
        )
        ref.addConstraint(
            [
                C("PointOnObject", 0, 3, -2),
                C("Vertical", 1),
                C("Vertical", 2),
                C("DistanceY", -1, 1, 0, 3, 0.0),
                C("Radius", 0, R),
                C("DistanceX", 1, 1, -1, 1, R),
                C("DistanceY", -1, 1, 1, 1, TOP),
                C("DistanceY", 1, 1, 1, 2, 30.0),
                C("DistanceX", -1, 1, 2, 1, R),
                C("DistanceY", -1, 1, 2, 1, TOP),
                C("DistanceY", 2, 1, 2, 2, 30.0),
            ]
        )

    def move(self, up, wider):
        for index, value in ((3, up), (4, wider), (5, wider), (8, wider)):
            self.doc.Ref.setDatum(index, value)

    def draw(self):
        """the slot as drawn, on the used geometry where it was first, and the solid"""
        self.doc = App.newDocument("HeldAsSaved")
        self.doc.UndoMode = 1
        self.used()
        sk = self.doc.addObject("Sketcher::SketchObject", "Slot")
        self.doc.recompute()
        for edge in ("Edge1", "Edge2", "Edge3"):
            sk.addExternal("Ref", edge)
        self.doc.recompute()
        tops = [1 if abs(sk.ExternalGeo[i].StartPoint.y - TOP) < 1e-6 else 2 for i in (3, 4)]
        circle = Part.Circle(V(0, 0, 0), V(0, 0, 1), R)
        sk.addGeometry(
            [
                Part.LineSegment(V(-R, 0, 0), V(-R, TOP, 0)),
                Part.LineSegment(V(R, 0, 0), V(R, TOP, 0)),
                Part.ArcOfCircle(circle, math.pi, 2 * math.pi),
                Part.LineSegment(V(-R, TOP, 0), V(R, TOP, 0)),
            ]
        )
        sk.addGeometry(Part.ArcOfCircle(circle, 0, math.pi), True)
        sk.addConstraint(
            [
                C("Coincident", 0, 2, -4, tops[0]),
                C("Coincident", 1, 2, -5, tops[1]),
                C("Vertical", 0),
                C("Vertical", 1),
                C("Coincident", 2, 3, -3, 3),
                C("Equal", 2, -3),
                C("PointOnObject", 0, 1, 2),
                C("PointOnObject", 1, 1, 2),
                C("Coincident", -3, 3, 2, 3),
                C("Coincident", 2, 1, 4, 2),
                C("Coincident", 4, 1, 2, 2),
                C("Coincident", 2, 3, 4, 3),
                C("Equal", 2, 4),
                C("PointOnObject", 2, 1, 0),
                C("PointOnObject", 4, 1, 1),
                C("Coincident", 3, 1, 0, 2),
                C("Horizontal", 3),
            ]
        )
        sk.renameConstraint(sk.addConstraint(C("DistanceX", 3, 1, 3, 2, 2 * R)), "across")
        solid = self.doc.addObject("Part::Extrusion", "Solid")
        solid.Base = sk
        solid.DirMode = "Normal"
        solid.LengthFwd = THICK
        solid.Solid = True
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertNotIn("Warning", sk.State)
        self.assertAlmostEqual(solid.Shape.Volume, VOLUME, 6)

    def reopen(self, *left_touched):
        self.files += 1
        path = os.path.join(self.dir, "slot%d.FCStd" % self.files)
        for obj in self.doc.Objects:
            if obj.Name not in left_touched:
                obj.purgeTouched()
        self.doc.saveAs(path)
        self.close()
        self.doc = App.openDocument(path)
        self.doc.UndoMode = 1

    def beside(self):
        """a circle and a line that touch at a point which lies on both"""
        sk = self.doc.Slot
        circle = sk.addGeometry(Part.Circle(V(50, 0, 0), V(0, 0, 1), 5), True)
        line = sk.addGeometry(Part.LineSegment(V(40, 5, 0), V(60, 5, 0)), True)
        point = sk.addGeometry(Part.Point(V(50, 5, 0)), True)
        sk.addConstraint(
            [
                C("PointOnObject", circle, 3, -1),
                C("DistanceX", -1, 1, circle, 3, 50.0),
                C("Radius", circle, 5.0),
                C("DistanceX", -1, 1, line, 1, 40.0),
                C("DistanceX", line, 1, line, 2, 20.0),
                C("DistanceX", -1, 1, point, 1, 50.0),
                C("PointOnObject", point, 1, circle),
                C("PointOnObject", point, 1, line),
                C("Tangent", line, circle),
            ]
        )
        self.doc.recompute()

    def older(self, *left_touched, expression=None, beside=False):
        """The file as the release before saved it: the used geometry moved, the slot as drawn. (That
        release leaves the slot exactly there: read on fork-2.4.1.) Written without a solve."""
        self.draw()
        sk = self.doc.Slot
        if expression:
            values = self.doc.addObject("App::FeaturePython", "Values")
            values.addProperty("App::PropertyFloat", "Across")
            values.Across = 2 * R
            sk.setExpression("Constraints.across", expression)
            self.doc.recompute()
        if beside:
            self.beside()
        drawn = sk.Geometry
        self.move(UP, WIDER)
        self.doc.recompute()
        sk.Geometry = drawn
        if left_touched:
            sk.touch()
        self.reopen(*left_touched)

    def recompute(self):
        """all of it, as Refresh does"""
        for obj in self.doc.Objects:
            obj.touch()
        self.doc.recompute()

    def across(self):
        return [i for i, c in enumerate(self.doc.Slot.Constraints) if c.Name == "across"][0]

    def set(self, value):
        self.doc.Slot.setDatum(self.across(), App.Units.Quantity("%r mm" % value))

    # -- what must hold

    def isAsSaved(self):
        """the drawn slot to the last digits, with the warning, and its solid"""
        sk = self.doc.Slot
        self.assertIn("Warning", sk.State)
        self.assertIn(KEPT, sk.getStatusString())
        self.assertNotEqual(sk.ConflictingConstraints, [])
        left, right, arc, top = sk.Geometry[:4]
        for point, x, y in (
            (left.StartPoint, -R, 0),
            (left.EndPoint, -R, TOP),
            (right.StartPoint, R, 0),
            (right.EndPoint, R, TOP),
            (top.StartPoint, -R, TOP),
            (top.EndPoint, R, TOP),
            (arc.Center, 0, 0),
        ):
            self.assertLess((point - V(x, y, 0)).Length, 1e-9)
        self.assertAlmostEqual(arc.Radius, R, 9)
        self.assertTrue(self.doc.Solid.isValid(), self.doc.Solid.getStatusString())
        self.assertAlmostEqual(self.doc.Solid.Shape.Volume, VOLUME, 6)

    def isApplied(self, up=UP, wider=WIDER, across=2 * R):
        """every constraint met, as without the hold: the sides on the used lines, the outline open"""
        sk = self.doc.Slot
        self.assertNotIn("Warning", sk.State, sk.getStatusString())
        self.assertEqual(sk.ConflictingConstraints, [])
        for i, c in enumerate(sk.Constraints):
            if c.Driving and c.IsActive:
                self.assertLess(abs(sk.calculateConstraintError(i)), 1e-7)
        left, right, arc, top = sk.Geometry[:4]
        for line, x in ((left, -wider), (right, wider)):
            self.assertAlmostEqual(line.StartPoint.x, x, 6)
            self.assertAlmostEqual(line.EndPoint.x, x, 6)
            self.assertAlmostEqual(line.EndPoint.y, TOP, 6)
            self.assertLess(abs(line.StartPoint.y - up), 2e-4)  # sqrt(2 r * miss), as touching ends are
        self.assertLess((arc.Center - V(0, up, 0)).Length, 1e-6)
        self.assertAlmostEqual(arc.Radius, wider, 6)
        self.assertAlmostEqual(top.EndPoint.x, across - wider, 6)

    # -- it stays

    def testWithoutTheHold(self):
        """the same edit in a document that was not saved with it left out is applied"""
        self.draw()
        self.move(UP, WIDER)
        self.doc.recompute()
        self.isApplied()

    def testOpenAndRecompute(self):
        self.older()
        for _ in range(2):
            self.recompute()
            self.isAsSaved()

    def testSavedAgain(self):
        self.older()
        for _ in range(2):
            self.recompute()
            self.reopen()
            self.isAsSaved()
            self.recompute()
            self.isAsSaved()

    def testAFreeLineAndADrag(self):
        """no constraint is added: the slot stays"""
        self.older()
        sk = self.doc.Slot
        free = sk.addGeometry(Part.LineSegment(V(50, 0, 0), V(60, 0, 0)), True)
        self.recompute()
        self.isAsSaved()
        sk.moveGeometry(free, 2, V(60, 9, 0), False)
        self.assertLess((sk.Geometry[free].EndPoint - V(60, 9, 0)).Length, 1e-6)
        self.doc.recompute()
        self.isAsSaved()

    def testTheSameValueWrittenAnotherWay(self):
        """an expression that gives the double beside it"""
        self.older(expression="Values.Across")
        self.recompute()
        self.isAsSaved()
        self.doc.Values.Across = 2 * R * (1 + 1e-15)
        self.assertNotEqual(self.doc.Values.Across, 2 * R)
        self.recompute()
        self.isAsSaved()

    def testSolvedAgain(self):
        """asked to solve by hand, before any recompute and after one"""
        self.older()
        for _ in range(2):
            self.doc.Slot.solve()
            self.recompute()
            self.isAsSaved()

    def testAValueRefused(self):
        """a radius of 0 is not taken, so it is no edit"""
        self.older(beside=True)
        self.recompute()
        sk = self.doc.Slot
        radius = [i for i, c in enumerate(sk.Constraints) if c.Type == "Radius"][0]
        with self.assertRaises(ValueError):
            sk.setDatum(radius, App.Units.Quantity("0 mm"))
        self.assertEqual(sk.getDatum(radius).Value, 5.0)
        self.recompute()
        self.isAsSaved()

    def testTheUsedSketchRebuilt(self):
        """more is drawn there and more is used here; what the slot is held to lies where it was"""
        self.older()
        self.recompute()
        self.doc.Ref.addGeometry(Part.LineSegment(V(80, 0, 0), V(90, 0, 0)))
        self.recompute()
        self.isAsSaved()
        self.doc.Slot.addExternal("Ref", "Edge4")
        self.recompute()
        self.isAsSaved()

    def testATangencyAtAPoint(self):
        """a circle and a line that touch at a point on both, met as drawn, beside the slot"""
        self.older(beside=True)
        for _ in range(2):
            self.recompute()
            self.isAsSaved()
            circle, line, point = self.doc.Slot.Geometry[5:8]
            self.assertLess((circle.Center - V(50, 0, 0)).Length, 1e-9)
            self.assertAlmostEqual(line.StartPoint.y, 5, 9)
            self.assertLess((V(point.X, point.Y, 0) - V(50, 5, 0)).Length, 1e-9)

    # -- a change applies the edit

    def testTheSameValueTypedAgain(self):
        self.older()
        self.recompute()
        self.isAsSaved()
        self.set(2 * R)
        self.recompute()
        self.isApplied()
        self.recompute()
        self.isApplied()

    def testAnotherValue(self):
        """before any recompute, and after one"""
        for first in (False, True):
            with self.subTest(recomputed=first):
                self.older()
                if first:
                    self.recompute()
                self.set(18.0)
                self.recompute()
                self.isApplied(across=18.0)
            self.close()

    def testBackToTheSavedValue(self):
        """another value, then the saved one: the saved drawing (ops#1551). The same value once more is an
        edit, as before"""
        self.older()
        self.recompute()
        self.set(18.0)
        self.recompute()
        self.isApplied(across=18.0)
        self.set(2 * R)
        for _ in range(2):
            self.recompute()
            self.isAsSaved()
        self.set(2 * R)
        for _ in range(2):
            self.recompute()
            self.isApplied()

    def testAnotherConstraint(self):
        self.older()
        self.recompute()
        sk = self.doc.Slot
        circle = sk.addGeometry(Part.Circle(V(50, 0, 0), V(0, 0, 1), 3))
        sk.addConstraint(C("Radius", circle, 4.0))
        self.recompute()
        self.isApplied()
        self.assertAlmostEqual(sk.Geometry[circle].Radius, 4, 6)

    def testAConstraintOffAndOn(self):
        self.older()
        self.recompute()
        for _ in range(2):
            self.doc.Slot.toggleActive(self.across())
            self.recompute()
        self.assertTrue(self.doc.Slot.Constraints[self.across()].IsActive)
        self.isApplied()

    def testAReferenceMoved(self):
        self.older()
        self.recompute()
        self.isAsSaved()
        self.move(1.0, WIDER)
        self.recompute()
        self.isApplied(up=1.0)

    def testAnExpressionWithAnotherValue(self):
        self.older(expression="Values.Across")
        self.recompute()
        self.isAsSaved()
        self.doc.Values.Across = 18.0
        self.recompute()
        self.isApplied(across=18.0)

    def testSavedTouched(self):
        """the edit was still waiting for its recompute when the file was saved"""
        self.older("Slot")
        self.assertIn("Touched", self.doc.Slot.State)
        self.doc.recompute()
        self.isApplied()

    # -- steps

    def testTypedAndGivenUp(self):
        """a value typed, the step aborted (Esc): not an edit"""
        for value in (18.0, 2 * R):
            with self.subTest(value=value):
                self.older()
                self.recompute()
                self.doc.openTransaction("Dimension")
                self.set(value)
                self.doc.recompute()
                self.isApplied(across=value)
                self.doc.abortTransaction()
                for _ in range(2):
                    self.recompute()
                    self.isAsSaved()
            self.close()

    def testUndoAndRedo(self):
        self.older()
        self.recompute()
        self.doc.openTransaction("Dimension")
        self.set(18.0)
        self.recompute()
        self.doc.commitTransaction()
        self.isApplied(across=18.0)
        for _ in range(2):
            self.doc.undo()
            self.recompute()
            self.isAsSaved()
            self.doc.redo()
            self.recompute()
            self.isApplied(across=18.0)

    # -- a sketch that misses nothing, and one that can't be solved

    def testNothingMissing(self):
        """solved, saved and opened: it stays solved, says nothing, and follows the next edit"""
        self.draw()
        self.move(UP, WIDER)
        self.doc.recompute()
        self.isApplied()
        self.reopen()
        for _ in range(2):
            self.recompute()
            self.isApplied()
        self.move(1.0, WIDER)
        self.recompute()
        self.isApplied(up=1.0)

    def testAConflictOfItsOwn(self):
        """two widths that disagree stay a conflict; once one is deleted, all is solved"""
        self.draw()
        extra = self.doc.Slot.addConstraint(C("DistanceX", 3, 1, 3, 2, 25.0))
        self.doc.recompute()
        self.assertNotIn(KEPT, self.doc.Slot.getStatusString())
        self.reopen()
        self.recompute()
        self.assertNotEqual(self.doc.Slot.ConflictingConstraints, [])
        self.assertIn(KEPT, self.doc.Slot.getStatusString())
        self.doc.Slot.delConstraint(extra)
        self.recompute()
        self.isApplied(up=0, wider=R)
        self.assertAlmostEqual(self.doc.Solid.Shape.Volume, VOLUME, 6)

    def testAMarkedLineKeepsItsNote(self):
        """The same slot, and beside it a line held along a used edge that turned a right angle: the line
        turned with it to a side nobody chose, and has a mark that says so (ops#1486). The mark is of a
        constraint that holds, so the slot that stays as saved must not silence it: both are told at every
        recompute, also after another save. Accepting it is no edit of the slot, and a later edit is
        applied. With that line in the sketch the release before leaves out only the two ties of the arc's
        centre: the slot it saves has the new width and is not moved up (read on fork-2.4.1)."""
        note = "turned a right angle to be parallel to ExternalEdge4. It could have turned either way"
        self.draw()
        sk = self.doc.Slot
        source = self.doc.addObject("Part::Feature", "Turning")
        source.Shape = Part.LineSegment(V(0, 0, 0), V(10, 0, 0)).toShape()
        source.Placement.Base = V(80, 0, 0)
        self.doc.recompute()
        sk.addExternal("Turning", "Edge1")
        line = sk.addGeometry(Part.LineSegment(V(90, 0, 0), V(80, 0, 0)), True)
        far = 2 if abs(sk.ExternalGeo[5].EndPoint.x - 90) < 1e-6 else 1
        pair = sk.ConstraintCount + 1
        sk.addConstraint(
            [
                C("Coincident", line, 1, -6, far),
                C("Parallel", line, -6),
                C("Distance", line, 10.0),
            ]
        )
        self.doc.recompute()
        self.assertNotIn("Warning", sk.State)
        source.Placement = App.Placement(V(80, 0, 0), App.Rotation(V(0, 0, 1), 90))
        self.doc.recompute()
        self.assertIn(note, sk.getStatusString())
        self.assertEqual(sk.getTurnedConstraints(), [pair])
        drawn = sk.Geometry
        start, end = drawn[line].StartPoint, drawn[line].EndPoint
        self.assertLess((start - V(80, 10, 0)).Length, 1e-6)
        self.assertLess(abs(end.x - 80), 1e-6)
        self.move(UP, WIDER)
        self.doc.recompute()
        ends = [
            (V(-WIDER, 0, 0), V(-WIDER, TOP, 0)),
            (V(WIDER, 0, 0), V(WIDER, TOP, 0)),
            (V(-WIDER, 0, 0), V(WIDER, 0, 0)),
            (V(-WIDER, TOP, 0), V(2 * R - WIDER, TOP, 0)),
            (V(WIDER, 0, 0), V(-WIDER, 0, 0)),
            (start, end),
        ]
        for geo, (a, b) in zip(drawn, ends):
            if hasattr(geo, "Radius"):
                geo.Radius = WIDER
            else:
                geo.StartPoint, geo.EndPoint = a, b
        sk.Geometry = drawn

        def staysAsSaved():
            sk = self.doc.Slot
            self.assertIn("Warning", sk.State)
            self.assertIn(KEPT, sk.getStatusString())
            self.assertEqual(len(sk.Geometry), len(ends))
            for geo, (a, b) in zip(sk.Geometry, ends):
                self.assertLess((geo.StartPoint - a).Length, 1e-9)
                self.assertLess((geo.EndPoint - b).Length, 1e-9)

        for _ in range(2):
            self.reopen()
            for _ in range(2):
                self.recompute()
                staysAsSaved()
                self.assertEqual(self.doc.Slot.getStatusString().count(note), 1)
                self.assertEqual(self.doc.Slot.getTurnedConstraints(), [pair])
        self.doc.Slot.acceptTurnedConstraints([pair])
        for _ in range(2):
            self.recompute()
            staysAsSaved()
            self.assertNotIn(note, self.doc.Slot.getStatusString())
            self.assertEqual(self.doc.Slot.getTurnedConstraints(), [])
        self.set(2 * WIDER)
        self.doc.recompute()
        self.isApplied(across=2 * WIDER)

    def testALineOnATurnedEdge(self):
        """A line held along a used edge that then turned a right angle, its end at 5 from another used
        point that moved: no solution has both. The release before left both out, so the line was saved as
        drawn. The way found since leaves only the pair out and moves the line's end (ops#1486): not
        for a line nothing was changed for; and it still does once something is."""
        for kind in ("Parallel", "Perpendicular"):
            for touched in ((), ("Line",)):
                with self.subTest(kind=kind, saved_touched=bool(touched)):
                    self.lineOnATurnedEdge(kind, *touched)
                    sk = self.doc.Line
                    for _ in range(3):
                        self.recompute()
                        self.lineEndsAt(12 if touched else 10)
                        self.assertEqual(KEPT in sk.getStatusString(), not touched)
                    self.doc.Beside.setDatum(3, 9.0)
                    self.doc.recompute()
                    self.lineEndsAt(14)
                    self.assertNotIn(KEPT, sk.getStatusString())
                    self.close()

    def lineEndsAt(self, x):
        sk = self.doc.Line
        self.assertIn("Warning", sk.State)
        self.assertNotEqual(sk.ConflictingConstraints, [])
        self.assertLess(sk.Geometry[0].StartPoint.Length, 1e-9)
        self.assertLess((sk.Geometry[0].EndPoint - V(x, 0, 0)).Length, 1e-9 if x == 10 else 1e-6)

    def lineOnATurnedEdge(self, kind, *left_touched):
        """saved as the release before did: the line from the origin to (10, 0) as drawn, the edge turned
        by 90 degrees and the point gone from x = 5 to 7"""
        self.doc = App.newDocument("HeldAsSaved")
        along = kind == "Parallel"
        edge = self.doc.addObject("Sketcher::SketchObject", "Edge")
        edge.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0) if along else V(0, 10, 0)))
        edge.addConstraint(
            [
                C("Coincident", 0, 1, -1, 1),
                C("Horizontal" if along else "Vertical", 0),
                C("Distance", 0, 10.0),
            ]
        )
        beside = self.doc.addObject("Sketcher::SketchObject", "Beside")
        beside.addGeometry(Part.LineSegment(V(5, 20, 0), V(5, 30, 0)))
        beside.addConstraint(
            [
                C("Vertical", 0),
                C("Distance", 0, 10.0),
                C("DistanceY", -1, 1, 0, 1, 20.0),
                C("DistanceX", -1, 1, 0, 1, 5.0),
            ]
        )
        sk = self.doc.addObject("Sketcher::SketchObject", "Line")
        self.doc.recompute()
        sk.addExternal("Edge", "Edge1")
        sk.addExternal("Beside", "Edge1")
        sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)))
        sk.addConstraint(
            [
                C("Coincident", 0, 1, -3, 1),
                C(kind, 0, -3),
                C("DistanceX", -4, 1, 0, 2, 5.0),
            ]
        )
        self.doc.recompute()
        self.assertNotIn("Warning", sk.State)
        self.assertEqual(sk.DoF, 0)
        drawn = sk.Geometry
        edge.Placement = App.Placement(V(), App.Rotation(V(0, 0, 1), 90))
        beside.setDatum(3, 7.0)
        self.doc.recompute()
        sk.Geometry = drawn
        if left_touched:
            sk.touch()
        self.reopen(*left_touched)


if __name__ == "__main__":
    unittest.main()
