# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1512): a figure held to a used edge keeps its own solution when the edge moves
past it.

A distance between two points has no sign, so a figure held by one has a mirror image that meets
the same constraints. The right solution is the one reached when the edge goes from its old place
to the new one without a jump: worked out by hand in each test. The side of the edge does not
tell which it is.
"""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher
from FreeCAD import Vector as V

from SketcherTests import TestSketchTwinCorner as TwinCorner

C = Sketcher.Constraint
A, B = (100.0, 20.0), (140.0, 20.0)
R = 20.3
# how far above the edge's start a point 20 to its right and R from it is
H = math.sqrt(R * R - 400)


def turned(point, centre, degrees):
    a = math.radians(degrees)
    x, y = point[0] - centre[0], point[1] - centre[1]
    return (
        centre[0] + x * math.cos(a) - y * math.sin(a),
        centre[1] + x * math.sin(a) + y * math.cos(a),
    )


class TestSketchMovedReference(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("MovedReference")
        self.edge = self.doc.addObject("Sketcher::SketchObject", "Edge")
        self.edge.addGeometry(Part.LineSegment(V(*A, 0), V(*B, 0)))
        self.edge.addConstraint(
            [
                C("DistanceX", -1, 1, 0, 1, A[0]),
                C("DistanceY", -1, 1, 0, 1, A[1]),
                C("DistanceX", -1, 1, 0, 2, B[0]),
                C("DistanceY", -1, 1, 0, 2, B[1]),
            ]
        )
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Figure")
        self.doc.recompute()
        self.sketch.addExternal("Edge", "Edge1")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def move(self, a, b):
        for index in (1, 3, 0, 2):  # the heights first: in between the edge has no zero length
            self.edge.setDatum(index, (*a, *b)[index])
        self.doc.recompute()

    def lift(self, by):
        self.move((A[0], A[1] + by), (B[0], B[1] + by))

    def circle(self, x, y, constraints):
        """a circle of radius 1 whose centre is held by constraints(its GeoId)"""
        g = self.sketch.addGeometry(Part.Circle(V(x, y, 0), V(0, 0, 1), 1))
        self.sketch.addConstraint([C("Radius", g, 1.0)] + constraints(g))
        return g

    def at_distance(self, y=20 + H):
        return self.circle(
            120, y, lambda g: [C("DistanceX", -1, 1, g, 3, 120.0), C("Distance", g, 3, -3, 1, R)]
        )

    def assertAt(self, g, x, y, pos=3, quiet=True):
        point = self.sketch.getPoint(g, pos)
        self.assertAlmostEqual(point.x, x, 5)
        self.assertAlmostEqual(point.y, y, 5)
        if quiet:
            self.assertNotIn("Warning", self.sketch.State)
            self.assertNotIn("Invalid", self.sketch.State)
            self.assertEqual(self.sketch.solve(), 0)
            again = self.sketch.getPoint(g, pos)
            self.assertAlmostEqual((again - point).Length, 0, 6)

    # ---- the figure follows ----

    def testEdgeLiftedPastACircle(self):
        g = self.at_distance()
        self.doc.recompute()
        for by in (2, 3.4, 10, 27, 60, 200, 0):
            with self.subTest(by=by):
                self.lift(by)
                self.assertAt(g, 120, 20 + by + H)
        for by in (3.5, 28, 60, 200):
            with self.subTest(fromTheStart=by):
                self.lift(by)
                self.assertAt(g, 120, 20 + by + H)
                self.lift(0)
                self.assertAt(g, 120, 20 + H)

    def testEdgeLoweredPastACircleBelow(self):
        g = self.at_distance(20 - H)
        self.doc.recompute()
        for by in (-10, -60, 0):
            with self.subTest(by=by):
                self.lift(by)
                self.assertAt(g, 120, 20 + by - H)

    def testEdgeLiftedPastALineAndABox(self):
        for sides in (1, 4):
            with self.subTest(sides=sides):
                o = V(120, 20 + H, 0)
                corners = [o, o + V(6, 0, 0), o + V(6, 4, 0), o + V(0, 4, 0)]
                lines = [Part.LineSegment(corners[i], corners[(i + 1) % 4]) for i in range(sides)]
                g = self.sketch.addGeometry(lines)[0]
                held = [C("Horizontal", g), C("Distance", g, 1, g, 2, 6.0)]
                if sides == 4:
                    held += [C("Coincident", g + i, 2, g + (i + 1) % 4, 1) for i in range(4)]
                    held += [C("Horizontal", g + 2), C("Vertical", g + 1), C("Vertical", g + 3)]
                    held += [C("Distance", g + 1, 1, g + 1, 2, 4.0)]
                held += [C("DistanceX", -1, 1, g, 1, 120.0), C("Distance", g, 1, -3, 1, R)]
                self.sketch.addConstraint(held)
                self.doc.recompute()
                self.lift(10)
                self.assertAt(g, 120, 30 + H, 1)
                self.assertAlmostEqual(self.sketch.Geometry[g].EndPoint.x, 126, 5)
                self.lift(0)
                self.assertAt(g, 120, 20 + H, 1)

    def testCircleHeldToBothEnds(self):
        g = self.circle(
            118,
            29,
            lambda g: [
                C("Distance", g, 3, -3, 1, math.hypot(18, 9)),
                C("Distance", g, 3, -3, 2, math.hypot(22, 9)),
            ],
        )
        self.doc.recompute()
        self.lift(10)
        self.assertAt(g, 118, 39)
        self.lift(0)
        # the edge turned 60 degrees about its start: the triangle turns with it
        self.move(A, turned(B, A, 60))
        self.assertAt(g, *turned((118, 29), A, 60))

    def testEdgeShiftedAndSwung(self):
        """swung, the circle is on the same side of the edge in both places"""
        g = self.at_distance()
        self.doc.recompute()
        self.move((103, 30), (143, 30))
        self.assertAt(g, 120, 30 + math.sqrt(R * R - 17 * 17))
        self.move(A, B)
        self.move((100, 32), B)
        self.assertAt(g, 120, 32 + H)

    def testManyFiguresAlongside(self):
        """figures that simply follow the edge don't hide the one that would flip"""
        g = self.at_distance()
        others = [
            self.circle(
                105 + k,
                30,
                lambda c: [C("DistanceX", -3, 1, c, 3, 5.0 + k), C("DistanceY", -3, 1, c, 3, 10.0)],
            )
            for k in range(20)
        ]
        below = self.at_distance(20 - H)
        self.doc.recompute()
        self.lift(10)
        self.assertAt(g, 120, 30 + H)
        self.assertAt(below, 120, 30 - H)
        for k, other in enumerate(others):
            self.assertAt(other, 105 + k, 40, quiet=False)

    def testDimensionChangesInTheSameRecompute(self):
        g = self.at_distance()
        self.doc.recompute()
        last = len(self.sketch.Constraints) - 1
        variables = self.doc.addObject("App::VarSet", "Variables")
        variables.addProperty("App::PropertyFloat", "f")
        self.sketch.setExpression(f"Constraints[{last}]", "20.3 mm + Variables.f * 2 mm")
        self.edge.setExpression("Constraints[1]", "20 mm + Variables.f * 10 mm")
        self.edge.setExpression("Constraints[3]", "20 mm + Variables.f * 10 mm")
        self.doc.recompute()
        variables.f = 1
        self.doc.recompute()
        self.assertAt(g, 120, 30 + math.sqrt(22.3**2 - 400))

    def testCornerClosedInTheSameRecompute(self):
        """the profile corner that the size opens is closed as well, though a circle was followed"""
        self.sketch = TwinCorner.TestSketchTwinCorner._profile(self)
        self.sketch.addExternal("Edge", "Edge1")
        g = self.at_distance()
        variables = self.doc.addObject("App::VarSet", "Variables")
        variables.addProperty("App::PropertyFloat", "f")
        radius = f"Constraints[{TwinCorner.DATUM['R']}]"
        self.sketch.setExpression(radius, "10 mm + Variables.f * 0.5 mm")
        self.edge.setExpression("Constraints[1]", "20 mm + Variables.f * 10 mm")
        self.edge.setExpression("Constraints[3]", "20 mm + Variables.f * 10 mm")
        self.doc.recompute()
        for f in (1, 0):
            with self.subTest(f=f):
                variables.f = f
                self.doc.recompute()
                self.assertAlmostEqual(self.sketch.Geometry[0].Radius, 10 + f / 2, 6)
                corner = self.sketch.Geometry[4].StartPoint - self.sketch.Geometry[6].StartPoint
                self.assertLess(corner.Length, TwinCorner.EXACT)
                self.assertAt(g, 120, 20 + 10 * f + H)

    def testUndoAndRedo(self):
        self.doc.UndoMode = 1
        g = self.at_distance()
        self.doc.recompute()
        self.doc.openTransaction("lift")
        self.lift(10)
        self.doc.commitTransaction()
        self.assertAt(g, 120, 30 + H, quiet=False)
        self.doc.undo()
        self.doc.recompute()
        self.assertAt(g, 120, 20 + H, quiet=False)
        self.doc.redo()
        self.doc.recompute()
        self.assertAt(g, 120, 30 + H)

    def testSavedAndOpened(self):
        g = self.at_distance()
        self.doc.recompute()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "moved.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.edge = self.doc.getObject("Edge")
            self.sketch = self.doc.getObject("Figure")
            self.assertAt(g, 120, 20 + H, quiet=False)
            self.lift(10)
            self.assertAt(g, 120, 30 + H)

    # ---- the figure must not change, or must change side ----

    def testPlacedFromTheOrigin(self):
        """the user's own dimensions put the circle there: it ends beyond the edge"""
        g = self.circle(
            120,
            24,
            lambda g: [C("DistanceX", -1, 1, g, 3, 120.0), C("DistanceY", -1, 1, g, 3, 24.0)],
        )
        measured = self.sketch.addConstraint(C("Distance", g, 3, -3, 1, math.hypot(20, 4)))
        self.sketch.setDriving(measured, False)
        self.doc.recompute()
        for by in (2, 10, 60):
            with self.subTest(by=by):
                self.lift(by)
                self.assertAt(g, 120, 24)
                self.assertAlmostEqual(
                    self.sketch.Constraints[measured].Value, math.hypot(20, 4 - by), 5
                )

    def testHeldAtAHeight(self):
        """a height from the origin and a distance to the edge: it slides to beyond the edge"""
        g = self.circle(
            120,
            20 + H,
            lambda g: [C("DistanceY", -1, 1, g, 3, 20 + H), C("Distance", g, 3, -3, 1, R)],
        )
        self.doc.recompute()
        self.lift(10)
        self.assertAt(g, 100 + math.sqrt(R * R - (10 - H) ** 2), 20 + H)

    def testEdgeTurnsUnderACircle(self):
        """the edge's start stays, and the circle is held to nothing else of it: it stays"""
        g = self.at_distance()
        self.doc.recompute()
        for degrees in (20, 60, -20):
            with self.subTest(degrees=degrees):
                self.move(A, turned(B, A, degrees))
                self.assertAt(g, 120, 20 + H)

    def testEdgeTurnedAndCarriedAway(self):
        """held to both ends of an edge that keeps its length: the triangle goes with it. Its mirror
        image meets every constraint too, and one long step along the path can land on it"""
        for centre, start, degrees in (((148, 40), (140, -19), 75), ((154, 27), (93, -21), 29)):
            with self.subTest(degrees=degrees):
                self.move(A, B)
                g = self.circle(
                    *centre,
                    lambda g: [
                        C("Distance", g, 3, -3, 1, math.dist(centre, A)),
                        C("Distance", g, 3, -3, 2, math.dist(centre, B)),
                    ],
                )
                self.doc.recompute()
                by = (start[0] - A[0], start[1] - A[1])
                end = turned(B, A, degrees)
                self.move(start, (end[0] + by[0], end[1] + by[1]))
                x, y = turned(centre, A, degrees)
                self.assertAt(g, x + by[0], y + by[1])
                self.sketch.delGeometry(g)

    def testSignedDimensions(self):
        g = self.circle(
            120,
            24,
            lambda g: [C("DistanceX", -1, 1, g, 3, 120.0), C("DistanceY", -3, 1, g, 3, 4.0)],
        )
        self.doc.recompute()
        self.lift(10)
        self.assertAt(g, 120, 34)
        self.sketch.setDatum(len(self.sketch.Constraints) - 1, -4.0)
        self.doc.recompute()
        self.assertAt(g, 120, 26)

    def testNoWayThere(self):
        """the edge goes where the circle can't be: the sketch says so, as before"""
        g = self.at_distance()
        self.doc.recompute()
        self.move((85, 20), (125, 20))
        self.assertAt(g, 120, 20 + H, quiet=False)
        self.assertIn("Warning", self.sketch.State)
        self.move(A, B)
        self.assertAt(g, 120, 20 + H)

    def testFreeCircle(self):
        """with freedom left the solve's own place stays, the one nearest the drawn circle"""
        g = self.circle(120, 20 + H, lambda g: [C("Distance", g, 3, -3, 1, R)])
        self.doc.recompute()
        self.lift(10)
        centre = self.sketch.getPoint(g, 3)
        self.assertAlmostEqual((centre - V(100, 30, 0)).Length, R, 5)
        self.assertEqual(self.sketch.DoF, 1)
        self.assertLess((centre - V(120, 20 + H, 0)).Length, 1.0)
