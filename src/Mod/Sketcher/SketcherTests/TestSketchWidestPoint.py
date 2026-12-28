# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1455): a slot whose sides end where its arc is widest follows a circle that moves
along them.

The end of an upright line at the arc's outermost point is free along the line to first order, so
the sketch's equations are dependent as drawn. When the circle moves by d, one of them seemed to
miss by d^2/(2 r), and the sketch was called a conflict though it has one exact solution: both
sides end at the circle's new height. All numbers are worked out by hand from the circle.
"""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher
from FreeCAD import Vector as V

C = Sketcher.Constraint
R, TOP = 10.0, 30.0
DRAWN = (0.0, R, R)  # the circle's height and radius, and how far out the sides stand


class TestSketchWidestPoint(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("WidestPoint")
        self.doc.UndoMode = 0
        self.ref = self.doc.addObject("Sketcher::SketchObject", "Ref")
        self.ref.addGeometry(
            [
                Part.Circle(V(0, 0, 0), V(0, 0, 1), R),
                Part.LineSegment(V(-R, TOP, 0), V(-R, 60, 0)),
                Part.LineSegment(V(R, TOP, 0), V(R, 60, 0)),
            ]
        )
        self.ref.addConstraint(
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
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def slot(self, trimmed):
        """two sides down from the used lines to a half circle on the used circle. trimmed: the
        arc's ends lie on the sides, a second arc closes the circle, the centre is tied twice"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Slot")
        self.doc.recompute()
        for edge in ("Edge1", "Edge2", "Edge3"):
            sk.addExternal("Ref", edge)
        self.doc.recompute()
        tops = []
        for i in (3, 4):
            line = sk.ExternalGeo[i]
            tops.append(1 if abs(line.StartPoint.y - TOP) < 1e-6 else 2)
        circle = Part.Circle(V(0, 0, 0), V(0, 0, 1), R)
        sk.addGeometry(
            [
                Part.LineSegment(V(-R, 0, 0), V(-R, TOP, 0)),
                Part.LineSegment(V(R, 0, 0), V(R, TOP, 0)),
                Part.ArcOfCircle(circle, math.pi, 2 * math.pi),
            ]
        )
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
            ]
        )
        if trimmed:
            sk.addGeometry(Part.ArcOfCircle(circle, 0, math.pi), True)
            sk.addConstraint(
                [
                    C("Coincident", -3, 3, 2, 3),
                    C("Coincident", 2, 1, 3, 2),
                    C("Coincident", 3, 1, 2, 2),
                    C("Coincident", 2, 3, 3, 3),
                    C("Equal", 2, 3),
                    C("PointOnObject", 2, 1, 0),
                    C("PointOnObject", 3, 1, 1),
                ]
            )
        else:
            sk.addConstraint([C("Coincident", 2, 1, 0, 1), C("Coincident", 2, 2, 1, 1)])
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        return sk

    def move(self, height, radius, out):
        for index, value in ((3, height), (4, radius), (5, out), (8, out)):
            self.ref.setDatum(index, value)
        self.doc.recompute()

    def worst(self, sk):
        return max(
            abs(sk.calculateConstraintError(i))
            for i, c in enumerate(sk.Constraints)
            if c.Driving
        )

    def follows(self, sk, height, radius):
        """solved whole: both sides end on the circle's level, upright, from the used lines"""
        self.assertNotIn("Warning", sk.State)
        self.assertEqual(sk.ConflictingConstraints, [])
        self.assertLess(self.worst(sk), 1e-7)
        for geo, side in ((0, -1), (1, 1)):
            start, end = sk.Geometry[geo].StartPoint, sk.Geometry[geo].EndPoint
            self.assertAlmostEqual(start.x, side * radius, 6)
            self.assertAlmostEqual(end.x, side * radius, 6)
            self.assertAlmostEqual(end.y, TOP, 6)
            # a touching end is held to second order only: sqrt(2 r * miss)
            self.assertLess(abs(start.y - height), 2e-4)

    def refused(self, sk):
        self.assertIn("Warning", sk.State)
        self.assertNotEqual(sk.ConflictingConstraints, [])

    def testFollowsTheCircle(self):
        for trimmed in (False, True):
            for height, radius in ((0.5, 10.5), (0.01, 10.5), (0.014, 10), (0.5, 10), (5, 11), (-0.5, 9.5)):
                with self.subTest(trimmed=trimmed, height=height, radius=radius):
                    sk = self.slot(trimmed)
                    self.move(height, radius, radius)
                    self.follows(sk, height, radius)
                    self.doc.removeObject(sk.Name)
                    self.move(*DRAWN)

    def testThereAndBack(self):
        """each edit starts from a solution that touches to within rounding only"""
        for trimmed in (False, True):
            with self.subTest(trimmed=trimmed):
                sk = self.slot(trimmed)
                for height, radius in ((0.5, 10.5), (0, 10), (0.5, 10.5), (1, 10.5), (5, 11), (-3, 9), (0, 10)):
                    self.move(height, radius, radius)
                    self.follows(sk, height, radius)
                self.doc.removeObject(sk.Name)

    def testReportsStay(self):
        """what the first solve says is what the next recompute says"""
        sk = self.slot(True)
        self.move(0.5, 10, 10)

        def report():
            return (sk.DoF, sk.FullyConstrained, sk.RedundantConstraints, sk.PartiallyRedundantConstraints)

        first = report()
        self.assertEqual(first[:2], (0, True))
        sk.touch()
        self.doc.recompute()
        self.assertEqual(report(), first)

    def testARealConflictStays(self):
        """sides further out than the arc reaches: by 0.1, and by a thousandth of a micron"""
        for trimmed in (False, True):
            for height, more in ((0, 0.1), (0.5, 0.1), (0.5, 1e-6)):
                with self.subTest(trimmed=trimmed, height=height, more=more):
                    sk = self.slot(trimmed)
                    self.move(height, 10.5, 10.5 + more)
                    self.refused(sk)
                    self.doc.removeObject(sk.Name)
                    self.move(*DRAWN)

    def testNoSideTurnsOver(self):
        """the circle moved above the sides' tops: a solution only with the sides upside down"""
        sk = self.slot(True)
        self.move(40, 10, 10)
        self.refused(sk)
        self.assertGreater(sk.Geometry[0].EndPoint.y, sk.Geometry[0].StartPoint.y)

    def testARepeatThatHoldsToTheBar(self):
        """a width given twice, off by rounding"""
        for off in (5e-11, -5e-11):
            with self.subTest(off=off):
                sk = self.slot(True)
                sk.addConstraint(C("DistanceX", 0, 2, 1, 2, 20.0 + off))
                self.doc.recompute()
                self.assertNotIn("Warning", sk.State)
                self.move(0.5, 10, 10)
                self.follows(sk, 0.5, 10)
                self.tearDown()
                self.setUp()

    # Onshape keeps the side of a figure at a distance from a used circle's centre (row cc1-3). Here
    # the sketch keeps the drawing, with the warning, as in the releases
    @unittest.expectedFailure
    def testAHoleBesideKeepsItsSide(self):
        """a hole held 3 above the circle's centre goes up with it, not to the nearer place 3 below"""
        sk = self.slot(True)
        hole = sk.addGeometry(Part.Circle(V(0, 3, 0), V(0, 0, 1), 1))
        sk.addConstraint(
            [
                C("Radius", hole, 1),
                C("PointOnObject", hole, 3, -2),
                C("Distance", hole, 3, -3, 3, 3),
            ]
        )
        self.doc.recompute()
        self.move(5, 11, 11)
        self.follows(sk, 5, 11)
        self.assertLess((sk.Geometry[hole].Center - V(0, 8, 0)).Length, 1e-6)

    def testAHoleBesideThatWouldChangeSides(self):
        """the same edit is not solved together, which would take the hole below the centre in silence:
        the sketch keeps the conflict's warning"""
        sk = self.slot(True)
        hole = sk.addGeometry(Part.Circle(V(0, 3, 0), V(0, 0, 1), 1))
        sk.addConstraint(
            [
                C("Radius", hole, 1),
                C("PointOnObject", hole, 3, -2),
                C("Distance", hole, 3, -3, 3, 3),
            ]
        )
        self.doc.recompute()
        self.move(5, 11, 11)
        self.refused(sk)

    def testTwoSolutionsTakeTheOneNextToTheDrawing(self):
        """the circle grown past the sides cuts each twice: at 5 +- sqrt(11^2 - 10^2)"""
        sk = self.slot(True)
        self.move(5, 11, 10)
        self.assertNotIn("Warning", sk.State)
        self.assertAlmostEqual(sk.Geometry[0].StartPoint.y, 5 - math.sqrt(21), 6)
        self.assertAlmostEqual(sk.Geometry[1].StartPoint.y, 5 - math.sqrt(21), 6)

    def testCirclesOnAnEdgeThatTurned(self):
        """two circles on an edge turned by 90 degrees could go either way: as drawn, with the
        warning, whether a dimension or a circle holds them apart"""
        for apart in ("dimension", "circle"):
            with self.subTest(apart=apart):
                src = self.doc.addObject("Part::Feature", "Src")
                src.Shape = Part.LineSegment(V(0, 0, 0), V(60, 0, 0)).toShape()
                sk = self.doc.addObject("Sketcher::SketchObject", "Two")
                self.doc.recompute()
                sk.addExternal(src.Name, "Edge1")
                for x in (0, 10):
                    sk.addGeometry(Part.Circle(V(x, 0, 0), V(0, 0, 1), 2))
                sk.addConstraint(
                    [
                        C("Radius", 0, 2),
                        C("Radius", 1, 2),
                        C("Coincident", 0, 3, -3, 1),
                        C("PointOnObject", 1, 3, -3),
                    ]
                )
                if apart == "dimension":
                    sk.addConstraint(C("Distance", 0, 3, 1, 3, 10))
                else:
                    ring = sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10), True)
                    sk.addConstraint(
                        [
                            C("Radius", ring, 10),
                            C("Coincident", ring, 3, 0, 3),
                            C("PointOnObject", 1, 3, ring),
                        ]
                    )
                self.doc.recompute()
                self.assertNotIn("Warning", sk.State)
                src.Placement = App.Placement(V(0, 6, 0), App.Rotation(V(0, 0, 1), 90))
                self.doc.recompute()
                self.refused(sk)
                self.assertLess((sk.Geometry[1].Center - V(10, 0, 0)).Length, 1e-9)

    def testABlockedHoleStays(self):
        """a blocked hole that the circle's centre moves past, to 3 below it, is not carried along"""
        sk = self.slot(True)
        hole = sk.addGeometry(Part.Circle(V(0, 3, 0), V(0, 0, 1), 1))
        sk.addConstraint(
            [
                C("Radius", hole, 1),
                C("PointOnObject", hole, 3, -2),
                C("Distance", hole, 3, -3, 3, 3),
                C("Block", hole),
            ]
        )
        self.doc.recompute()
        self.move(6, 11, 11)
        self.assertLess((sk.Geometry[hole].Center - V(0, 3, 0)).Length, 1e-6)
        self.refused(sk)

    def testABlockedCurveTiedToTheReference(self):
        """goes with the used circle"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Tied")
        self.doc.recompute()
        sk.addExternal("Ref", "Edge1")
        disc = sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 2))
        hole = sk.addGeometry(Part.Circle(V(0, 3, 0), V(0, 0, 1), 1))
        sk.addConstraint(
            [
                C("Radius", disc, 2),
                C("Coincident", disc, 3, -3, 3),
                C("Block", disc),
                C("Radius", hole, 1),
                C("PointOnObject", hole, 3, -2),
                C("Distance", hole, 3, -3, 3, 3),
            ]
        )
        self.doc.recompute()
        self.move(5, R, R)
        self.assertNotIn("Warning", sk.State)
        self.assertLess((sk.Geometry[disc].Center - V(0, 5, 0)).Length, 1e-6)
        # (0, 8) in Onshape (row cc1-3); the place nearest the drawing here, silently (ops#1512)
        self.assertLess((sk.Geometry[hole].Center - V(0, 2, 0)).Length, 1e-6)

    def testReferenceDimension(self):
        """reads the new length when solved, and still the drawn one when refused"""
        sk = self.slot(True)
        index = sk.addConstraint(C("Distance", 0, 20.0))
        sk.setDriving(index, False)
        self.doc.recompute()
        self.assertAlmostEqual(sk.Constraints[index].Value, 30, 6)
        self.move(40, 10, 10)
        self.refused(sk)
        self.assertAlmostEqual(sk.Constraints[index].Value, sk.Geometry[0].length(), 9)
        self.move(0.5, 10, 10)
        self.follows(sk, 0.5, 10)
        self.assertLess(abs(sk.Constraints[index].Value - 29.5), 2e-4)

    def testDragRightAfter(self):
        """nothing dependent is left in the solver for the drag"""
        sk = self.slot(True)
        free = sk.addGeometry(Part.LineSegment(V(-10, 30, 0), V(-20, 40, 0)))
        sk.addConstraint(C("Coincident", free, 1, 0, 2))
        self.doc.recompute()
        self.move(0.5, 10, 10)
        sk.moveGeometry(free, 2, V(-25, 45, 0), False)
        end = sk.Geometry[free].EndPoint
        self.assertAlmostEqual(end.x, -25, 6)
        self.assertAlmostEqual(end.y, 45, 6)
        self.follows(sk, 0.5, 10)


if __name__ == "__main__":
    unittest.main()
