# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1539: a circle must not shrink to nothing when the line it touches moves past its centre.

Designed geometry only. Sketch A: two vertical lines of length 10 that meet at P = (d, 0), d = 0.
Sketch S uses the lower line and P. Its circle has centre (2.5, 0) and radius 2.5, goes through P
and touches the used line. With d = 3 the circle that keeps its size and its side of the line has
centre (5.5, 0); the solver's least change is radius 0 at (3, 0).
"""

import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
RADIUS = 2.5


class TestSketchCircleCollapse(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("CircleCollapse")
        self.doc.UndoMode = 1

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def fresh(self):
        App.closeDocument(self.doc.Name)
        self.setUp()

    # -- the model ---------------------------------------------------------------------------

    def build(self, *hold):
        """Sketches A and S; `hold` are further constraints of S, on its circle (geometry 0)."""
        a = self.doc.addObject("Sketcher::SketchObject", "A")
        a.addGeometry(Part.LineSegment(V(0, -10, 0), V(0, 0, 0)))
        a.addGeometry(Part.LineSegment(V(0, 0, 0), V(0, 10, 0)))
        a.addConstraint(
            [
                C("Coincident", 0, 2, 1, 1),
                C("Vertical", 0),
                C("Vertical", 1),
                C("Distance", 0, 10.0),
                C("Distance", 1, 10.0),
                C("DistanceY", -1, 1, 0, 2, 0.0),
            ]
        )
        self.e = 5
        self.d = a.addConstraint(C("DistanceX", -1, 1, 0, 2, 0.0))
        self.doc.recompute()
        [vertex] = [
            "Vertex%d" % (i + 1) for i, v in enumerate(a.Shape.Vertexes) if v.Point.Length < 1e-9
        ]
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        s.addExternal("A", "Edge1")
        s.addExternal("A", vertex)
        s.addGeometry(Part.Circle(V(RADIUS, 0, 0), V(0, 0, 1), RADIUS))
        s.addConstraint(C("PointOnObject", -4, 1, 0))
        s.addConstraint(C("Tangent", 0, -3))
        for constraint in hold:
            s.addConstraint(constraint)
        self.doc.recompute()
        self.a, self.s = a, s
        self.assertCircle(RADIUS, RADIUS)
        return s

    def move(self, d, e=None):
        """P to (d, e)"""
        if e is not None:
            self.a.setDatum(self.e, App.Units.Quantity("%.9g mm" % e))
        self.a.setDatum(self.d, App.Units.Quantity("%.9g mm" % d))
        self.doc.recompute()

    def assertCircle(self, x, radius, warned=False, y=0.0):
        circle = self.s.Geometry[0]
        self.assertAlmostEqual(circle.Radius, radius, delta=1e-6)
        self.assertAlmostEqual(circle.Center.x, x, delta=1e-6)
        self.assertAlmostEqual(circle.Center.y, y, delta=1e-6)
        self.assertEqual("Warning" in self.s.State, warned, self.s.getStatusString())
        self.assertEqual(self.s.ConflictingConstraints, [])
        self.assertEqual(self.s.RedundantConstraints, [])

    # -- red before the fix ------------------------------------------------------------------

    def testBlockedCircleKeepsItsSizePastTheCentre(self):
        self.build(C("Block", 0))
        for d in (2.6, 3.0, 6.0):
            with self.subTest(d=d):
                self.move(d)
                self.assertCircle(d + RADIUS, RADIUS)
                self.move(0)
                self.assertCircle(RADIUS, RADIUS)

    def testFreeCircleKeepsItsSizePastTheCentre(self):
        """Holds if Onshape keeps it too (row i1503-2)."""
        for d in (2.6, 3, 6):  # each from a new model: on the way back nothing holds the radius
            with self.subTest(d=d):
                self.fresh()
                self.build()
                self.move(d)
                self.assertCircle(d + RADIUS, RADIUS)
                self.move(0)
                self.assertGreater(self.s.Geometry[0].Radius, 0.1 * RADIUS)
                self.assertNotIn("Warning", self.s.State)

    def testMovedAlongTheLineToo(self):
        """P slides along the line as well: the solver's least change is a small circle, not a point."""
        for d, e in ((3, 0.01), (3, 0.1), (6, 0.01), (6, 0.1), (6, 0.4), (6, -0.1)):
            with self.subTest(d=d, e=e):
                self.fresh()
                self.build()
                self.move(d, e)
                self.assertCircle(d + RADIUS, RADIUS, y=e)

    def testAnotherCircleMadeSmallInTheSameEdit(self):
        """A radius dimension changed from 5 to 0.3 with the move is no shrinking and no obstacle."""
        s = self.build()
        s.addGeometry(Part.Circle(V(30, 30, 0), V(0, 0, 1), 5))
        k = s.addConstraint(C("Radius", 1, 5.0))
        self.a.renameConstraint(self.d, "shift")
        s.setExpression("Constraints[%d]" % k, "5 mm - <<A>>.Constraints.shift * 4.7 / 3")
        self.doc.recompute()
        self.assertAlmostEqual(s.Geometry[1].Radius, 5, delta=1e-6)
        self.move(3)
        self.assertCircle(3 + RADIUS, RADIUS)
        self.assertAlmostEqual(s.Geometry[1].Radius, 0.3, delta=1e-6)

    def testACircleDimensionedSmallAtTheSameLine(self):
        """The line passes the centre of both. The second one's radius goes from 5 to 0.3 by its
        dimension and is not held; the first one keeps its size beside it."""
        s = self.build()
        s.addGeometry(Part.Circle(V(5, 20, 0), V(0, 0, 1), 5))
        s.addConstraint(C("Tangent", 1, -3))
        s.addConstraint(C("DistanceY", -1, 1, 1, 3, 20.0))
        k = s.addConstraint(C("Radius", 1, 5.0))
        self.a.renameConstraint(self.d, "shift")
        s.setExpression("Constraints[%d]" % k, "5 mm - <<A>>.Constraints.shift * 4.7 / 6")
        self.doc.recompute()
        self.assertCircle(RADIUS, RADIUS)
        self.assertAlmostEqual(s.Geometry[1].Radius, 5, delta=1e-6)
        self.move(6)
        self.assertCircle(6 + RADIUS, RADIUS)
        self.assertAlmostEqual(s.Geometry[1].Radius, 0.3, delta=1e-6)
        self.assertAlmostEqual(abs(s.Geometry[1].Center.x - 6), 0.3, delta=1e-6)

    def testAnotherCircleAtTheSameLine(self):
        """A circle of radius 1 above, at the same line: it is on its side in the plain solution too, and
        has to stay there while the first one gets its size back."""
        for d in (3, 6):
            with self.subTest(d=d):
                self.fresh()
                s = self.build()
                s.addGeometry(Part.Circle(V(1, 3, 0), V(0, 0, 1), 1))
                s.addConstraint([C("Radius", 1, 1.0), C("Tangent", 1, -3), C("DistanceY", 0, 3, 1, 3, 3.0)])
                self.doc.recompute()
                self.assertCircle(RADIUS, RADIUS)
                self.move(d)
                self.assertCircle(d + RADIUS, RADIUS)
                self.assertBeside(d + 1, 3)

    def testACircleThatTouchesBoth(self):
        """The second circle touches the line and the first circle. Beside a point it slides down to
        its height; with the size it goes back up."""
        s = self.build(C("Block", 0))
        y = (3.5**2 - 1.5**2) ** 0.5
        s.addGeometry(Part.Circle(V(1, y, 0), V(0, 0, 1), 1))
        s.addConstraint([C("Radius", 1, 1.0), C("Tangent", 1, -3), C("Tangent", 0, 1)])
        self.doc.recompute()
        self.assertCircle(RADIUS, RADIUS)
        self.move(4)
        self.assertCircle(4 + RADIUS, RADIUS)
        self.assertBeside(5, y)

    def assertBeside(self, x, y):
        circle = self.s.Geometry[1]
        self.assertAlmostEqual(circle.Radius, 1, delta=1e-6)
        self.assertAlmostEqual(circle.Center.x, x, delta=1e-6)
        self.assertAlmostEqual(circle.Center.y, y, delta=1e-6)

    def testTwoEqualCircles(self):
        """The second circle touches no line and shrinks with the first."""
        s = self.build()
        s.addGeometry(Part.Circle(V(20, 20, 0), V(0, 0, 1), RADIUS))
        s.addConstraint(C("Equal", 0, 1))
        self.doc.recompute()
        self.move(3)
        self.assertCircle(3 + RADIUS, RADIUS)
        self.assertAlmostEqual(s.Geometry[1].Radius, RADIUS, delta=1e-6)

    def testUndoIsOneStep(self):
        s = self.build(C("Block", 0))
        self.doc.openTransaction("move")
        self.move(3)
        self.doc.commitTransaction()
        self.assertCircle(3 + RADIUS, RADIUS)
        self.doc.undo()
        self.doc.recompute()
        self.assertCircle(RADIUS, RADIUS)
        self.assertEqual(s.solve(), 0)

    def testNothingIsAddedToTheSketch(self):
        """The radius is held for a trial only."""
        s = self.build(C("Block", 0))
        before = [(c.Type, c.First, c.Second) for c in s.Constraints]
        self.move(3)
        self.assertCircle(3 + RADIUS, RADIUS)
        self.assertEqual([(c.Type, c.First, c.Second) for c in s.Constraints], before)
        self.assertEqual(s.solve(), 0)
        self.assertCircle(3 + RADIUS, RADIUS)

    # -- as today ------------------------------------------------------------------------------

    def testCircleWithARadiusDimension(self):
        """Cured in train 13: pinned, since the fix rests on the same solve."""
        self.build(C("Radius", 0, RADIUS))
        self.move(3)
        self.assertCircle(3 + RADIUS, RADIUS)

    def testMovesThatDoNotPassTheCentre(self):
        self.build(C("Block", 0))
        for d in (0.3, 2.4, -3.0):
            with self.subTest(d=d):
                self.move(d)
                self.assertCircle(d + RADIUS, RADIUS)
                self.move(0)

    def testShrunkToAThirdIsLeft(self):
        """Above a tenth of its size the circle is what the solver gives: 0.83 here."""
        self.build()
        self.move(3, 0.5)
        radius = self.s.Geometry[0].Radius
        self.assertGreater(radius, 0.1 * RADIUS)
        self.assertLess(radius, 0.5 * RADIUS)
        self.assertNotIn("Warning", self.s.State)

    def testASmallRadiusIsLegal(self):
        """A radius set to 0.0005, and the circle that is Equal to it, are not collapsed. The first one
        touches a line."""
        s = self.doc.addObject("Sketcher::SketchObject", "Small")
        for x in (0, 10):
            s.addGeometry(Part.Circle(V(x, 0, 0), V(0, 0, 1), RADIUS))
        s.addGeometry(Part.LineSegment(V(-RADIUS, -10, 0), V(-RADIUS, 10, 0)))
        s.addConstraint([C("Block", 2), C("Tangent", 0, 2)])
        s.addConstraint(C("Equal", 0, 1))
        k = s.addConstraint(C("Radius", 0, RADIUS))
        self.doc.recompute()
        s.setDatum(k, App.Units.Quantity("0.0005 mm"))
        self.doc.recompute()
        self.assertEqual(s.solve(), 0)
        self.assertNotIn("Warning", s.State)
        for circle in s.Geometry[:2]:
            self.assertAlmostEqual(circle.Radius, 0.0005, delta=1e-9)
