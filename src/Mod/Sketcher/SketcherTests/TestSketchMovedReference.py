# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1512): a figure held to a used edge when the edge moves past it.

A distance between two points has no sign, so a figure held by one has a mirror image that meets
the same constraints. It takes the place nearest the drawing, silently: on the other side of the edge
once the edge passed it. Onshape does the same for a used line (read: rows xl1-1, xl1-6, cc1-2, cc1-4,
xl2-1 to xl2-7), but not at the centre of a used circle (cc1-3, ops#1538). Expected places are worked
out by hand. Where a test does not name a row or a read place, its place follows from that rule and
was not read in Onshape.
"""

import math
import os
import re
import tempfile
import unittest
import zipfile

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


def nearest(was, base, height):
    """of the two places a height above and below base, the one on the side where was lies"""
    return base + height if was > base else base - height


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

    # ---- the edge moves past the figure ----

    def testEdgeLiftedPastACircle(self):
        g = self.at_distance()
        self.doc.recompute()
        y = 20 + H
        for by in (2, 3.4, 10, 27, 60, 200, 0):
            with self.subTest(by=by):
                self.lift(by)
                y = nearest(y, 20 + by, H)
                self.assertAt(g, 120, y)
        for by in (3.4, 3.5, 28, 60, 200):
            with self.subTest(fromTheStart=by):
                self.lift(by)
                self.assertAt(g, 120, nearest(20 + H, 20 + by, H))
                self.lift(0)
                self.assertAt(g, 120, 20 + H)

    def testEdgeLoweredPastACircleBelow(self):
        g = self.at_distance(20 - H)
        self.doc.recompute()
        y = 20 - H
        for by in (-10, -60, 0):
            with self.subTest(by=by):
                self.lift(by)
                y = nearest(y, 20 + by, H)
                self.assertAt(g, 120, y)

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
                self.assertAt(g, 120, 30 - H, 1)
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
        self.assertAt(g, 118, 21)
        self.lift(0)
        self.assertAt(g, 118, 29)
        # the edge turned 60 degrees about its start, past the circle: the triangle is mirrored
        self.move(A, turned(B, A, 60))
        self.assertAt(g, *turned((118, 11), A, 60))

    def testEdgeShiftedAndSwung(self):
        g = self.at_distance()
        self.doc.recompute()
        self.move((103, 30), (143, 30))
        low = 30 - math.sqrt(R * R - 17 * 17)
        self.assertAt(g, 120, low)
        # near its first place, where it has never been: the solution nearer to the last drawing
        self.move((100.5, 20), (140.5, 20))
        h = math.sqrt(R * R - 19.5 * 19.5)
        self.assertEqual(nearest(low, 20, h), 20 - h)
        self.assertAt(g, 120, 20 - h)
        self.move(A, B)
        # back at its first place, and so is the circle (ops#1551), though 20 - H is nearer to low
        self.assertAt(g, 120, 20 + H)
        self.move((100, 32), B)
        self.assertAt(g, 120, 32 - H)

    def testManyFiguresAlongside(self):
        """figures that simply follow the edge don't change where the one with a choice goes"""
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
        self.assertAt(g, 120, 30 - H)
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
        self.assertAt(g, 120, 30 - math.sqrt(22.3**2 - 400))

    def testCornerClosedInTheSameRecompute(self):
        """the profile corner that the size opens is closed as well, beside a circle that changes side"""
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
                self.assertAt(g, 120, 30 - H if f else 20 + H)

    def testUndoAndRedo(self):
        self.doc.UndoMode = 1
        g = self.at_distance()
        self.doc.recompute()
        self.doc.openTransaction("lift")
        self.lift(10)
        self.doc.commitTransaction()
        self.assertAt(g, 120, 30 - H, quiet=False)
        self.doc.undo()
        self.doc.recompute()
        self.assertAt(g, 120, 20 + H, quiet=False)
        self.doc.redo()
        self.doc.recompute()
        self.assertAt(g, 120, 30 - H)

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
            self.assertAt(g, 120, 30 - H)

    # Onshape keeps the side here (row cc1-3): (120, 33.477) after the lift. We land at 26.523, silently
    # (ops#1538)
    @unittest.expectedFailure
    def testUsedCircleLiftedPastACircle(self):
        used = self.doc.addObject("Sketcher::SketchObject", "Used")
        used.addGeometry(Part.Circle(V(*A, 0), V(0, 0, 1), 3))
        used.addConstraint(
            [
                C("Radius", 0, 3.0),
                C("DistanceX", -1, 1, 0, 3, A[0]),
                C("DistanceY", -1, 1, 0, 3, A[1]),
            ]
        )
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Around")
        self.doc.recompute()
        self.sketch.addExternal("Used", "Edge1")
        g = self.circle(
            120,
            20 + H,
            lambda g: [C("DistanceX", -1, 1, g, 3, 120.0), C("Distance", g, 3, -3, 3, R)],
        )
        self.doc.recompute()
        for by in (10, 0):
            with self.subTest(by=by):
                used.setDatum(2, A[1] + by)
                self.doc.recompute()
                self.assertAt(g, 120, 20 + by + H)

    def vee(self, tip):
        """two lines of 25 from the used edge's ends to one tip; the tip is point 2 of the first"""
        t = V(*tip, 0)
        lines = [Part.LineSegment(V(*A, 0), t), Part.LineSegment(t, V(*B, 0))]
        g = self.sketch.addGeometry(lines)[0]
        self.sketch.addConstraint(
            [
                C("Coincident", g, 1, -3, 1),
                C("Coincident", g + 1, 2, -3, 2),
                C("Coincident", g, 2, g + 1, 1),
                C("Distance", g, 1, g, 2, 25.0),
                C("Distance", g + 1, 1, g + 1, 2, 25.0),
            ]
        )
        return g

    def testTipOverALiftedEdge(self):
        """lines that start at the edge's ends are carried with it (not read in Onshape for a shift)"""
        g = self.vee((120, 35))
        self.doc.recompute()
        for by in (20, 0):
            with self.subTest(by=by):
                self.lift(by)
                self.assertAt(g, 120, 35 + by, 2)

    def testTipsOnBothSidesOfAGrowingEdge(self):
        above = self.vee((120, 35))
        below = self.vee((120, 5))
        self.doc.recompute()
        self.move(A, (149.999, B[1]))
        self.move(A, B)
        self.assertAt(above, 120, 35, 2)
        self.assertAt(below, 120, 5, 2)

    def testSymmetricPairLifted(self):
        g = self.at_distance()
        other = self.circle(120, 20 - H, lambda c: [C("Symmetric", g, 3, c, 3, -3)])
        self.doc.recompute()
        self.lift(10)
        self.assertAt(g, 120, 30 + H)
        self.assertAt(other, 120, 30 - H)

    def testArcsBulgingBothWaysLifted(self):
        a = math.atan2(15, 20)
        arcs = []
        for y, start, end in ((5, a, math.pi - a), (35, math.pi + a, 2 * math.pi - a)):
            circle = Part.Circle(V(120, y, 0), V(0, 0, 1), 25)
            arcs.append(self.sketch.addGeometry(Part.ArcOfCircle(circle, start, end)))
        up, down = arcs
        self.sketch.addConstraint(
            [
                C("Coincident", up, 1, -3, 2),
                C("Coincident", up, 2, -3, 1),
                C("Coincident", down, 1, -3, 1),
                C("Coincident", down, 2, -3, 2),
                C("Radius", up, 25.0),
                C("Radius", down, 25.0),
            ]
        )
        self.doc.recompute()
        self.lift(20)
        self.assertAt(up, 120, 25)
        self.assertAt(down, 120, 55)

    def testDimensionChangesRightAfterOpening(self):
        """a dimension and the edge change in the first recompute after opening"""
        g = self.at_distance()
        self.doc.recompute()
        last = len(self.sketch.Constraints) - 1
        variables = self.doc.addObject("App::VarSet", "Variables")
        variables.addProperty("App::PropertyFloat", "f")
        self.sketch.setExpression(f"Constraints[{last}]", "20.3 mm + Variables.f * 2 mm")
        self.edge.setExpression("Constraints[1]", "20 mm + Variables.f * 10 mm")
        self.edge.setExpression("Constraints[3]", "20 mm + Variables.f * 10 mm")
        self.doc.recompute()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "moved.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.sketch = self.doc.getObject("Figure")
            self.doc.getObject("Variables").f = 1
            self.doc.recompute()
            self.assertAt(g, 120, 30 - math.sqrt(22.3**2 - 400))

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
        """held to both ends of an edge that keeps its length: the nearer of the two places"""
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
                there = [turned(p, A, degrees) for p in (centre, (centre[0], 40 - centre[1]))]
                there = [(x + by[0], y + by[1]) for x, y in there]
                self.assertAt(g, *min(there, key=lambda p: math.dist(p, centre)))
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
        # row xl1-7's read place; ours slides 0.11 along the circle around the end from it
        self.assertLess((centre - V(119.2995, 23.7055, 0)).Length, 0.2)


def dimensionedLine(sketch):
    """the line A-B held at both ends; datums 1 and 3 are its heights"""
    sketch.addGeometry(Part.LineSegment(V(*A, 0), V(*B, 0)))
    sketch.addConstraint(
        [
            C("DistanceX", -1, 1, 0, 1, A[0]),
            C("DistanceY", -1, 1, 0, 1, A[1]),
            C("DistanceX", -1, 1, 0, 2, B[0]),
            C("DistanceY", -1, 1, 0, 2, B[1]),
        ]
    )


class TestSolidOnAMovedReference(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("MovedReferenceSolid")
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        self.plate = self.newSketch("Plate")
        corners = [V(80, 0, 0), V(160, 0, 0), V(160, 60, 0), V(80, 60, 0)]
        self.plate.addGeometry(
            [Part.LineSegment(corners[i], corners[(i + 1) % 4]) for i in range(4)]
        )
        # datums 0 to 3: the front left corner's x and y, then the back right corner's
        self.plate.addConstraint(
            [
                C("DistanceX", -1, 1, 0, 1, 80.0),
                C("DistanceY", -1, 1, 0, 1, 0.0),
                C("DistanceX", -1, 1, 1, 2, 160.0),
                C("DistanceY", -1, 1, 1, 2, 60.0),
            ]
            + [C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)]
            + [C("Horizontal", 0), C("Vertical", 1), C("Horizontal", 2), C("Vertical", 3)]
        )
        self.pad = self.body.newObject("PartDesign::Pad", "Pad")
        self.pad.Profile = self.plate
        self.pad.Length = 5
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def newSketch(self, name):
        return self.body.newObject("Sketcher::SketchObject", name)

    def pocket(self, sketch):
        pocket = self.body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = sketch
        pocket.Type = "ThroughAll"
        pocket.SideType = "Symmetric"
        self.doc.recompute()
        return pocket

    def assertHole(self, pocket, x, y):
        self.assertTrue(pocket.isValid())
        self.assertNotIn("Warning", pocket.State)
        holes = [f for f in pocket.Shape.Faces if isinstance(f.Surface, Part.Cylinder)]
        self.assertEqual(len(holes), 1)
        self.assertAlmostEqual(holes[0].Surface.Center.x, x, 5)
        self.assertAlmostEqual(holes[0].Surface.Center.y, y, 5)

    def testHoleGoesBelowAnEdgeThatPassedIt(self):
        line = self.newSketch("Line")
        dimensionedLine(line)
        self.doc.recompute()
        sketch = self.newSketch("Hole")
        sketch.addExternal("Line", "Edge1")
        g = sketch.addGeometry(Part.Circle(V(120, 20 + H, 0), V(0, 0, 1), 1))
        sketch.addConstraint(
            [
                C("Radius", g, 1.0),
                C("DistanceX", -1, 1, g, 3, 120.0),
                C("Distance", g, 3, -3, 1, R),
            ]
        )
        pocket = self.pocket(sketch)
        self.assertHole(pocket, 120, 20 + H)
        for index in (1, 3):
            line.setDatum(index, 30.0)
        self.doc.recompute()
        self.assertHole(pocket, 120, 30 - H)

    def testHoleHeldToThePlatesOwnCorner(self):
        """the edge passes the hole, which goes off the plate: the pocket fails with a message (what
        Onshape says there was not read)"""

        def front(edge):
            return all(abs(v.Y) < 1e-6 and abs(v.Z) < 1e-6 for v in edge.Vertexes)

        names = [f"Edge{i}" for i, e in enumerate(self.pad.Shape.Edges, 1) if front(e)]
        self.assertEqual(len(names), 1)
        sketch = self.newSketch("Hole")
        sketch.addExternal("Pad", names[0])
        self.doc.recompute()
        corner = [p for p in (1, 2) if abs(sketch.getPoint(-3, p).x - 80) < 1e-6]
        self.assertEqual(len(corner), 1)
        g = sketch.addGeometry(Part.Circle(V(100, H, 0), V(0, 0, 1), 1))
        sketch.addConstraint(
            [
                C("Radius", g, 1.0),
                C("DistanceX", -1, 1, g, 3, 100.0),
                C("Distance", g, 3, -3, corner[0], R),
            ]
        )
        pocket = self.pocket(sketch)
        self.assertHole(pocket, 100, H)
        self.plate.setDatum(1, 10.0)
        self.doc.recompute()
        self.assertAlmostEqual(sketch.getPoint(g, 3).y, 10 - H, 5)
        self.assertIn("Warning", pocket.State)
        self.plate.setDatum(1, 0.0)
        self.doc.recompute()
        self.assertHole(pocket, 100, H)


class TestSketchReferenceAsOnshape(unittest.TestCase):
    """places read in Onshape (ops#1531, ops#1534; rows xl2-1 to xl2-7), each one edit from the
    drawing: the place nearest it, on the side of the line that a distance to the line keeps"""

    def setUp(self):
        self.doc = App.newDocument("ReferenceAsOnshape")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def use(self, source, edge):
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Figure")
        self.doc.recompute()
        self.sketch.addExternal(source.Name, edge)

    def circle(self, x, y, held):
        line = self.sketch.ExternalGeo[2]
        to, start, end = V(x, y, 0), line.StartPoint, line.EndPoint
        along = (end - start).normalize()
        height = abs(along.x * (y - start.y) - along.y * (x - start.x))
        g = self.sketch.addGeometry(Part.Circle(to, V(0, 0, 1), 2))
        first = C("Distance", g, 3, -3, 1, (to - start).Length)
        last = C("Distance", g, 3, -3, 2, (to - end).Length)
        self.sketch.addConstraint(
            [C("Radius", g, 2.0)]
            + {
                "on it": [C("PointOnObject", g, 3, -3), first],
                "line and start": [C("Distance", g, 3, -3, height), first],
                "line and end": [C("Distance", g, 3, -3, height), last],
                "ends": [first, last],
            }[held]
        )
        self.doc.recompute()
        self.assertAt(g, x, y)
        return g

    def assertAt(self, g, x, y, warned=False):
        centre = self.sketch.Geometry[g].Center
        self.assertAlmostEqual(centre.x, x, 2)
        self.assertAlmostEqual(centre.y, y, 2)
        (self.assertIn if warned else self.assertNotIn)("Warning", self.sketch.State)
        self.assertNotIn("Invalid", self.sketch.State)
        self.assertEqual(self.sketch.solve(), 0)

    def testUsedLineTurned(self):
        turns = ((45, 0), (60, 0), (89, 0), (100, 0), (135, 0), (180, 0), (90, 6))
        read = {
            ("on it", 10, 0): (
                (7.071, 7.071),
                (5, 8.660),
                (0.175, 9.998),
                (1.736, -9.848),
                (7.071, -7.071),
                (10, 0),
                (0, -4),
            ),
            ("line and start", 20, 5): (
                (10.607, 17.678),
                (5.670, 19.821),
                (-4.650, 20.084),
                (-8.397, 18.828),
                (10.607, -17.678),
                (20, -5),
                (-5, -14),
            ),
            ("ends", 20, 15): (
                (24.749, 3.536),
                (22.990, 9.821),
                (15.347, 19.735),
                (11.299, 22.301),
                (-3.536, 24.749),
                (-20, 15),
                (15, 26),
            ),
        }
        for (held, x, y), places in read.items():
            for (degrees, up), place in zip(turns, places):
                with self.subTest(held=held, degrees=degrees, up=up):
                    source = self.doc.addObject("Part::Feature", "Source")
                    source.Shape = Part.LineSegment(V(0, 0, 0), V(60, 0, 0)).toShape()
                    self.use(source, "Edge1")
                    g = self.circle(x, y, held)
                    source.Placement = App.Placement(V(0, up, 0), App.Rotation(V(0, 0, 1), degrees))
                    self.doc.recompute()
                    self.assertAt(g, *place)

    def redrawn(self, solid, compound=False):
        """the line (0,0)-(60,0) in a sketch, or the edge of a solid on it, each corner dimensioned.
        compound: the solid is used through a Part::Compound"""
        self.corners = [(0, 0), (60, 0), (60, -30), (0, -30)][: 4 if solid else 2]
        n = len(self.corners)
        self.source = self.doc.addObject("Sketcher::SketchObject", "Drawn")
        points = [V(*corner, 0) for corner in self.corners]
        lines = n if solid else 1
        self.source.addGeometry(
            [Part.LineSegment(points[i], points[(i + 1) % n]) for i in range(lines)]
        )
        if solid:
            self.source.addConstraint([C("Coincident", i, 2, (i + 1) % n, 1) for i in range(n)])
        self.datums = []
        for i, (x, y) in enumerate(self.corners):
            at = (i, 1) if solid else (0, i + 1)
            self.datums.append(
                self.source.addConstraint(
                    [C("DistanceX", -1, 1, *at, x), C("DistanceY", -1, 1, *at, y)]
                )
            )
        if not solid:
            self.use(self.source, "Edge1")
            return
        pad = self.doc.addObject("Part::Extrusion", "Solid")
        pad.Base = self.source
        pad.DirMode = "Custom"
        pad.Dir = V(0, 0, 1)
        pad.LengthFwd = 10
        pad.Solid = True
        used = pad
        if compound:
            used = self.doc.addObject("Part::Compound", "Compound")
            used.Links = [pad]
        self.doc.recompute()
        there = [
            i
            for i, edge in enumerate(used.Shape.Edges, 1)
            if all(abs(v.Y) < 1e-6 and abs(v.Z) < 1e-6 for v in edge.Vertexes)
        ]
        self.assertEqual(len(there), 1)
        self.solid = pad.Name
        self.use(used, f"Edge{there[0]}")

    def turn(self, degrees, longer=0):
        for (x, y), datums in zip(self.corners, self.datums):
            place = turned((x + longer if x else x, y), (0, 0), degrees)
            for datum, value in zip(datums, place):
                self.source.setDatum(datum, value)
        self.doc.recompute()

    def besideTheLine(self):
        """5 from the line, 20.616 from the point (0,0), whichever end of the used line that is"""
        start = self.sketch.ExternalGeo[2].StartPoint
        g = self.sketch.addGeometry(Part.Circle(V(20, 5, 0), V(0, 0, 1), 2))
        self.sketch.addConstraint(
            [
                C("Radius", g, 2.0),
                C("Distance", g, 3, -3, 5.0),
                C("Distance", g, 3, -3, 1 if start.Length < 1 else 2, math.hypot(20, 5)),
            ]
        )
        self.doc.recompute()
        self.assertAt(g, 20, 5)
        return g

    def testUsedLineRedrawn(self):
        """a sketch line or a solid's edge that its dimensions turn, not a placement (ops#1531)"""
        for solid in (False, True):
            for degrees, place in (
                (89, (-4.650, 20.084)),
                (90, (-5, 20)),
                (100, (-8.397, 18.828)),
                (135, (10.607, -17.678)),
                (180, (20, -5)),
            ):
                with self.subTest(solid=solid, degrees=degrees):
                    self.redrawn(solid)
                    g = self.besideTheLine()
                    self.turn(degrees)
                    self.assertAt(g, *place)

    def testUsedLineRedrawnAndBack(self):
        """typing the old value back gives the drawing back (ops#1551), as in Onshape (row xl2-5), also
        from 89, 90 and 100, where (-20, 5) is nearer to where the circle is then"""
        for solid in (False, True):
            for degrees in (89, 90, 100, 135, 180):
                with self.subTest(solid=solid, degrees=degrees):
                    self.redrawn(solid)
                    g = self.besideTheLine()
                    self.turn(degrees)
                    self.turn(0)
                    self.assertAt(g, 20, 5)

    def testEdgeTurnedRoundInItsOwnSketch(self):
        """the cut corner of TestSketchEdgeThroughZero, narrowed until the cut edge's ends have passed each
        other (ops#1523), and a second sketch's circle 5 from that edge. It takes the edge's other side.
        Not read in Onshape: row I6, (35, 34.090) as here or (35, 21.882)"""
        co, si = math.cos(math.radians(55)), math.sin(math.radians(55))
        width, height, away = 44.0, 26.0, 43.0
        right, top = (away - width * co) / si, (away - height * si) / co
        corners = [(0, 0), (width, 0), (width, right), (top, height), (0, height)]
        source = self.doc.addObject("Sketcher::SketchObject", "Cut")
        source.addGeometry(
            [Part.LineSegment(V(*corners[i], 0), V(*corners[(i + 1) % 5], 0)) for i in range(5)]
        )
        source.addConstraint([C("Coincident", i, 2, (i + 1) % 5, 1) for i in range(5)])
        source.addConstraint([C("Horizontal", 0), C("Horizontal", 3), C("Vertical", 1)])
        source.addConstraint([C("Vertical", 4), C("Coincident", 0, 1, -1, 1)])
        driven = source.addConstraint(C("Distance", 0, 1, 0, 2, width))
        source.addConstraint([C("Distance", -1, 1, 2, away), C("Angle", 2, math.radians(145))])
        self.doc.recompute()
        there = [
            i
            for i, edge in enumerate(source.Shape.Edges, 1)
            if all(abs(v.X * co + v.Y * si - away) < 1e-6 for v in edge.Vertexes)
        ]
        self.assertEqual(len(there), 1)
        self.use(source, f"Edge{there[0]}")
        g = self.sketch.addGeometry(Part.Circle(V(35, 21.882, 0), V(0, 0, 1), 2))
        self.sketch.addConstraint(
            [C("Radius", g, 2.0), C("DistanceX", -1, 1, g, 3, 35), C("Distance", g, 3, -3, 5.0)]
        )
        self.doc.recompute()
        self.assertAt(g, 35, 21.882)
        for value, y in ((34, 34.090), (44, 21.882)):
            source.setDatum(driven, value)
            self.doc.recompute()
            self.assertAt(g, 35, y)

    def testUsedLineRedrawnOnOtherPlanes(self):
        """the same with both sketches upright, or tilted"""
        for axis, angle in ((V(1, 0, 0), 90), (V(0, 1, 0), 90), (V(1, 1, 1), 120), (V(1, 0, 0), 45)):
            with self.subTest(axis=axis, angle=angle):
                self.redrawn(False)
                place = App.Placement(V(0, 0, 0), App.Rotation(axis, angle))
                self.source.Placement = place
                self.sketch.Placement = place
                self.doc.recompute()
                g = self.besideTheLine()
                self.turn(135)
                self.assertAt(g, 10.607, -17.678)

    def drawnTheOtherWay(self, beside, longer=0, y=5):
        """the used line between two others, deleted and drawn again from its other end; longer: that
        end also moved, before the sketch that uses the line is computed again"""
        source = self.doc.addObject("Sketcher::SketchObject", "Drawn")
        for a, b, helper in (
            ((0, -10), (0, 0), beside),
            ((0, 0), (60, 0), False),
            ((60, 0), (60, -10), beside),
        ):
            source.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)), helper)
        source.addConstraint([C("Coincident", 0, 2, 1, 1), C("Coincident", 1, 2, 2, 1)])
        self.doc.recompute()
        used = [
            i
            for i, edge in enumerate(source.Shape.Edges, 1)
            if all(abs(v.Y) < 1e-6 for v in edge.Vertexes)
        ]
        self.assertEqual(len(used), 1)
        self.use(source, f"Edge{used[0]}")
        g = self.besideTheLine()
        source.delGeometry(1)
        source.addGeometry(Part.LineSegment(V(60, 0, 0), V(0, 0, 0)))
        source.addConstraint([C("Coincident", 2, 1, 1, 1), C("Coincident", 2, 2, 0, 2)])
        if longer:
            source.addConstraint(
                [
                    C("Coincident", 2, 2, -1, 1),
                    C("DistanceX", -1, 1, 2, 1, 60.0 + longer),
                    C("DistanceY", -1, 1, 2, 1, 0.0),
                ]
            )
        self.doc.recompute()
        self.assertAlmostEqual(self.sketch.ExternalGeo[2].StartPoint.x, 60 + longer, 5)
        self.assertAt(g, 40 + longer, y)

    def testUsedLineDrawnTheOtherWay(self):
        """not a turn: the side is read again from where the figure is. With helper lines beside it the
        new line gets the old one's name, its ends' names included"""
        for beside in (False, True):
            with self.subTest(beside=beside):
                self.drawnTheOtherWay(beside)

    def testUsedLineDrawnTheOtherWayAndMoved(self):
        """a known limit, not the wanted place: with the old line's name and other places for its ends the
        new line can't be told from one that turned, so the figure goes to its other side"""
        for beside, y in ((False, 5), (True, -5)):
            with self.subTest(beside=beside):
                self.drawnTheOtherWay(beside, longer=1, y=y)

    def testUsedLinesEndsTypedOver(self):
        """nor is that one, or it can't be told from a turn about the middle"""
        self.redrawn(False)
        g = self.besideTheLine()
        start, end = self.datums
        for datum, value in ((end[1], 9), (start[0], 60), (end[0], 0), (end[1], 0)):
            self.source.setDatum(datum, value)  # the 9: it has no zero length in between
        self.doc.recompute()
        self.assertGreater(self.sketch.ExternalGeo[2].StartPoint.x, 59)
        self.assertAt(g, 40, 5)

    def reopened(self, change=lambda text: text):
        """the document saved, its Document.xml changed, and opened again"""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "saved.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            with zipfile.ZipFile(path) as packed:
                parts = [(item, packed.read(item)) for item in packed.infolist()]
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as packed:
                for item, data in parts:
                    if item.filename == "Document.xml":
                        data = change(data.decode("utf-8")).encode("utf-8")
                    packed.writestr(item, data)
            self.doc = App.openDocument(path)
        self.source = self.doc.getObject("Drawn")
        self.sketch = self.doc.getObject("Figure")

    def testUsedLineRedrawnAfterOpening(self):
        """the ends' names are in the file; one without them, as every older one, computes as before: on
        the other side than Onshape, and the sketch is marked with a warning (ops#1455, S26)"""

        removed = []

        def without(text):
            bare, count = re.subn(' EndNames="[^"]*"', "", text)
            removed.append(count)
            return bare

        for change, place, warned in (
            (lambda text: text, (10.607, -17.678), False),
            (without, (17.678, -10.607), True),
        ):
            with self.subTest(place=place):
                self.redrawn(False)
                g = self.besideTheLine()
                self.reopened(change)
                self.turn(135)
                self.assertAt(g, *place, warned)
                self.tearDown()
                self.setUp()
        self.assertEqual(removed, [1])

    def testSketchTurnedOverWithItsLineRedrawn(self):
        """the line runs the other way because the sketch looks at it from behind: the figure stays"""
        self.redrawn(False)
        g = self.besideTheLine()
        self.sketch.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 1, 0), 180))
        self.turn(0, longer=1)
        self.assertLess(self.sketch.ExternalGeo[2].EndPoint.x, -60)
        self.assertAt(g, 20, 5)

    def testBothSketchesTurnedOverWithTheLineRedrawn(self):
        """turned over together they see each other as before: only the line's own turn counts"""
        self.redrawn(False)
        g = self.besideTheLine()
        over = App.Placement(V(0, 0, 0), App.Rotation(V(0, 1, 0), 180))
        self.source.Placement = over
        self.sketch.Placement = over
        self.turn(135)
        self.assertAt(g, 10.607, -17.678)

    def testAnotherLineTheOtherWay(self):
        """really exchanged ends: the same place drawn from the other end leaves the figure there"""
        source = self.doc.addObject("Part::Feature", "Source")
        source.Shape = Part.LineSegment(V(0, 0, 0), V(60, 0, 0)).toShape()
        self.use(source, "Edge1")
        g = self.besideTheLine()
        source.Shape = Part.LineSegment(V(60, 0, 0), V(0, 0, 0)).toShape()
        self.doc.recompute()
        self.assertGreater(self.sketch.ExternalGeo[2].StartPoint.x, 59)
        self.assertAlmostEqual(self.sketch.Geometry[g].Center.y, 5, 5)

    def plate(self):
        """60 x 30, its corner at the origin; the edge at x 60 used"""
        self.source = self.doc.addObject("Sketcher::SketchObject", "Plate")
        corners = [V(0, 0, 0), V(60, 0, 0), V(60, 30, 0), V(0, 30, 0)]
        self.source.addGeometry(
            [Part.LineSegment(corners[i], corners[(i + 1) % 4]) for i in range(4)]
        )
        pad = self.doc.addObject("Part::Extrusion", "Solid")
        pad.Base = self.source
        pad.DirMode = "Custom"
        pad.Dir = V(0, 0, 1)
        pad.LengthFwd = 10
        pad.Solid = True
        self.doc.recompute()
        there = [
            i
            for i, edge in enumerate(pad.Shape.Edges, 1)
            if all(abs(v.X - 60) < 1e-6 and abs(v.Z) < 1e-6 for v in edge.Vertexes)
        ]
        self.assertEqual(len(there), 1)
        self.use(pad, f"Edge{there[0]}")

    def testPlateTurnedOver(self):
        """not the mirror image: a circle drawn outside comes in, one held to the line goes out"""
        for held, x, place in (("ends", 45, -45), ("ends", 75, -45), ("line and end", 45, -75)):
            with self.subTest(held=held, x=x):
                self.plate()
                g = self.circle(x, 10, held)
                self.source.Placement.Rotation = App.Rotation(V(0, 1, 0), 180)
                self.doc.recompute()
                self.assertAt(g, place, 10)

    def testPlateTurnedOverUnderItsLongEdge(self):
        """the circle 5 above the used edge from the corner (0,0), the plate below it: the edge runs the
        other way after the turn, so the circle is below it. Read: row xl2-8, the plate's sketch turned.
        The solid turned by its own Placement: as in the releases, not read (ExternalSideFromFrame)"""
        for moved, y, edited, compound in (
            ("sketch", -5, False, False),
            ("solid", 5, False, False),
            ("solid", 5, True, False),
            ("solid", 5, True, True),
        ):
            with self.subTest(moved=moved, edited=edited, compound=compound):
                self.redrawn(True, compound)
                g = self.besideTheLine()
                if edited:  # from then on the link is not decided by its source's frame
                    self.turn(0, longer=1)
                turnedOne = self.source if moved == "sketch" else self.doc.getObject(self.solid)
                turnedOne.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 1, 0), 180))
                self.doc.recompute()
                self.assertAt(g, 20, y)
                turnedOne.Placement = App.Placement()
                self.doc.recompute()
                self.assertAt(g, 20, 5)

    def testPlateShifted(self):
        """the edge passes the circle drawn 15 inside it between a shift of 14 and one of 16"""
        for held, shift, place in (
            ("ends", -10, 35),
            ("ends", -14, 31),
            ("ends", -16, 59),
            ("ends", -120, -45),
            ("line and end", -16, 29),
            ("line and end", -120, -75),
        ):
            with self.subTest(held=held, shift=shift):
                self.plate()
                g = self.circle(45, 10, held)
                self.source.Placement.Base = V(shift, 0, 0)
                self.doc.recompute()
                self.assertAt(g, place, 10)
