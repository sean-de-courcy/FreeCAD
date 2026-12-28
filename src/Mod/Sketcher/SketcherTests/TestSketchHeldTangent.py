# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1471, notes/fillet-runon-arc-in-pieces-1471.md, design D0): a tangency at a point
# both curves are held at that is an end of neither. A circle goes through an outside vertex V that
# lies on the extension of an outside line, and is Tangent to that line: it touches the line at V.
# The edge form of the Tangent is there a combination of V's own row, so the diagnosis called it
# redundant and the solve left it out: after an edit of the outside geometry the circle came back a
# micrometre across the line. The solver now gets the tangency at V; the saved constraint stays.
# Designed geometry. The wall is the line x = 0 from (0, -5) to (0, -1) with V at the origin; the circle
# goes through V and through a second outside point Q = (w, h). Touching x = 0 at V, its centre is
# (r, 0) with r = (w^2 + h^2) / 2w. The pair form adds a second circle of the same radius through
# (10, 2) and (10, -2), whose centre is then (10 + sqrt(r^2 - 4), 0).

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint

EXACT = 1e-9  # where a consistent edit must put the geometry
AT_REST = 1e-11  # what a recompute at rest must not move


class TestSketchHeldTangent(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchHeldTangent")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _again(self):
        self.tearDown()
        self.setUp()

    # helpers

    def _feature(self, name, shape):
        feature = self.doc.addObject("Part::Feature", name)
        feature.Shape = shape
        return feature

    def _sketch(self, q=(4, 2), pair=False):
        """Outside geometry: -3 the wall, -4 V, -5 Q, and for the pair -6 and -7. The wall and V
        move together (self.wall), the other points together (self.far). Circle 0 is drawn at the
        solution, with the pair circle 1 too; no constraints on circle 0 yet."""
        w, h = q
        points = [V(w, h, 0)] + ([V(10, 2, 0), V(10, -2, 0)] if pair else [])
        line = self._feature("Wall", Part.LineSegment(V(0, -5, 0), V(0, -1, 0)).toShape())
        vertex = self._feature("Vertex", Part.Vertex(V(0, 0, 0)))
        self.wall = [line, vertex]
        self.far = [self._feature("Far%d" % i, Part.Vertex(p)) for i, p in enumerate(points)]
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal("Wall", "Edge1")
        for feature in [vertex] + self.far:
            sk.addExternal(feature.Name, "Vertex1")
        r = self._radius(w, h)
        sk.addGeometry(Part.Circle(V(r, 0, 0), V(0, 0, 1), r), False)
        if pair:
            center = V(10 + math.sqrt(r * r - 4), 0, 0)
            sk.addGeometry(Part.Circle(center, V(0, 0, 1), r), False)
            sk.addConstraint(
                [C("Equal", 1, 0), C("PointOnObject", -6, 1, 1), C("PointOnObject", -7, 1, 1)]
            )
        return sk

    @staticmethod
    def _radius(w, h):
        return (w * w + h * h) / (2 * w)

    def _tangentCircle(self, q=(4, 2), pair=False, atPoint=False):
        sk = self._sketch(q, pair)
        tangent = C("TangentViaPoint", -3, 0, -4, 1) if atPoint else C("Tangent", -3, 0)
        sk.addConstraint([C("PointOnObject", -4, 1, 0), C("PointOnObject", -5, 1, 0), tangent])
        self.doc.recompute()
        return sk

    def _move(self, features, placement):
        for feature in features:
            feature.Placement = placement
        self.doc.recompute()

    def _assertClean(self, sk, redundant=()):
        self.assertEqual(sk.State, ["Up-to-date"], sk.getStatusString())
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self.assertEqual(list(sk.RedundantConstraints), list(redundant))
        self.assertEqual(list(sk.MalformedConstraints), [])

    def _assertCircle(self, sk, index, center, radius, tol=EXACT):
        circle = sk.Geometry[index]
        self.assertLess((circle.Center - center).Length, tol, "centre of circle %d" % index)
        self.assertLess(abs(circle.Radius - radius), tol, "radius of circle %d" % index)

    def _assertTouchesAtV(self, sk, q, d, movedQ, pair):
        """The wall is at x = -d; Q (and the pair's points) moved with it or stayed."""
        x = 0.0 if not movedQ else -d
        r = self._radius(q[0] + x + d, q[1])
        self._assertCircle(sk, 0, V(r - d, 0, 0), r)
        self.assertLess(abs(sk.Geometry[0].Center.x + d - sk.Geometry[0].Radius), EXACT)
        if pair:
            self._assertCircle(sk, 1, V(10 + x + math.sqrt(r * r - 4), 0, 0), r)

    # at rest

    def testAtRestNothingMovesAndNothingIsRedundant(self):
        for q in ((4, 2), (1, 2), (1, 3)):
            for pair in (False, True):
                with self.subTest(q=q, pair=pair):
                    sk = self._tangentCircle(q, pair)
                    self._assertClean(sk)
                    self.assertEqual(sk.solve(), 0)
                    self.assertEqual(sk.DoF, 0)
                    r = self._radius(*q)
                    self._assertCircle(sk, 0, V(r, 0, 0), r, AT_REST)
                    if pair:
                        self._assertCircle(sk, 1, V(10 + math.sqrt(r * r - 4), 0, 0), r, AT_REST)
                self._again()

    def testTheSavedConstraintStaysAnEdgeTangent(self):
        sk = self._tangentCircle((1, 2))
        self._move(self.wall, App.Placement(V(-0.005, 0, 0), App.Rotation()))
        tangent = sk.Constraints[2]
        self.assertEqual(tangent.Type, "Tangent")
        self.assertEqual((tangent.First, tangent.Second, tangent.Third), (-3, 0, -2000))

    # the edits: the wall alone, or everything outside, moves along the wall's normal

    def _edits(self, moves, atPoint=False):
        for q in ((1, 2), (1, 3), (4, 2), (2, 2)):
            for pair in (False, True):
                for all_ in (False, True):
                    for d in moves:
                        if pair and min(self._radius(q[0] + d, q[1]), self._radius(*q)) < 2.1:
                            continue  # the second circle would not reach its points
                        with self.subTest(q=q, pair=pair, all=all_, d=d):
                            sk = self._tangentCircle(q, pair, atPoint)
                            features = self.wall + (self.far if all_ else [])
                            self._move(features, App.Placement(V(-d, 0, 0), App.Rotation()))
                            self._assertClean(sk)
                            self._assertTouchesAtV(sk, q, d, all_, pair)
                        self._again()

    def testSmallEditKeepsTheCircleTouching(self):
        self._edits((0.005,))

    def testLargeEditKeepsTheCircleTouching(self):
        self._edits((0.1, 1.0))

    def testControlTangentWrittenAtThePoint(self):
        self._edits((0.005,), atPoint=True)

    def testFollowsATurn(self):
        turn = App.Placement(V(0.1, -0.2, 0), App.Rotation(V(0, 0, 1), 3))
        for q in ((1, 2), (4, 2)):
            with self.subTest(q=q):
                sk = self._tangentCircle(q, pair=q[0] == 1)
                self._move(self.wall + self.far, turn)
                self._assertClean(sk)
                r = self._radius(*q)
                self._assertCircle(sk, 0, turn.multVec(V(r, 0, 0)), r)
            self._again()

    # the point may be held through a Coincident, and by an arc or an inside line too

    def testPointHeldThroughACoincident(self):
        sk = self._sketch((1, 2))
        point = sk.addGeometry(Part.Point(V(0, 0, 0)), False)
        sk.addConstraint(
            [
                C("Coincident", point, 1, -4, 1),
                C("PointOnObject", point, 1, 0),
                C("PointOnObject", -5, 1, 0),
                C("Tangent", 0, -3),
            ]
        )
        self._move(self.wall, App.Placement(V(-0.005, 0, 0), App.Rotation()))
        self._assertClean(sk)
        self._assertTouchesAtV(sk, (1, 2), 0.005, False, False)

    def testInsideLineAndPointFollowARadius(self):
        """A point on both an inside line and a circle that is Tangent to it is where they touch."""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry(
            [
                Part.LineSegment(V(-10, 0, 0), V(10, 0, 0)),
                Part.Circle(V(2, 3, 0), V(0, 0, 1), 3),
                Part.Point(V(2, 0, 0)),
            ]
        )
        sk.addConstraint(
            [
                C("Horizontal", 0),
                C("PointOnObject", -1, 1, 0),
                C("DistanceX", -1, 1, 2, 1, 2.0),
                C("PointOnObject", 2, 1, 0),
                C("PointOnObject", 2, 1, 1),
                C("Radius", 1, 3.0),
                C("Tangent", 0, 1),
            ]
        )
        self.doc.recompute()
        self._assertClean(sk)
        for radius in (3.01, 5.0, 1.0):
            with self.subTest(radius=radius):
                sk.setDatum(5, radius)
                self.doc.recompute()
                self._assertClean(sk)
                self._assertCircle(sk, 1, V(2, radius, 0), radius)

    def testTwoCirclesTouchAtAnOutsidePoint(self):
        """Circle -3 (outside, radius 3 at (-3, 0)) and an inside circle through (0, 0) and (1, 2)."""
        ring = self._feature("Ring", Part.Circle(V(-3, 0, 0), V(0, 0, 1), 3).toShape())
        vertex = self._feature("Vertex", Part.Vertex(V(0, 0, 0)))
        far = self._feature("Far", Part.Vertex(V(1, 2, 0)))
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal("Ring", "Edge1")
        sk.addExternal("Vertex", "Vertex1")
        sk.addExternal("Far", "Vertex1")
        sk.addGeometry(Part.Circle(V(2.5, 0, 0), V(0, 0, 1), 2.5), False)
        sk.addConstraint(
            [C("PointOnObject", -4, 1, 0), C("PointOnObject", -5, 1, 0), C("Tangent", 0, -3)]
        )
        self.doc.recompute()
        self._assertClean(sk)
        self._move([ring, vertex], App.Placement(V(-0.005, 0, 0), App.Rotation()))
        self._assertClean(sk)
        r = self._radius(1.005, 2)
        self._assertCircle(sk, 0, V(r - 0.005, 0, 0), r)

    def testArcThroughThePoint(self):
        """An arc through V that ends elsewhere: its ends stay free along it."""
        sk = self._sketch((1, 2))
        sk.delGeometry(0)
        circle = Part.Circle(V(2.5, 0, 0), V(0, 0, 1), 2.5)
        sk.addGeometry(Part.ArcOfCircle(circle, math.radians(100), math.radians(250)), False)
        sk.addConstraint(
            [C("PointOnObject", -4, 1, 0), C("PointOnObject", -5, 1, 0), C("Tangent", -3, 0)]
        )
        self._move(self.wall, App.Placement(V(-0.005, 0, 0), App.Rotation()))
        self._assertClean(sk)
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 2)
        r = self._radius(1.005, 2)
        self._assertCircle(sk, 0, V(r - 0.005, 0, 0), r)

    def testArcGrowsPastAHalfTurn(self):
        """An arc held at V alone, its radius and both ends free. As the wall moves out the arc grows
        past a half turn: no flip, so no warning. The first move of a pair settles the arc; fork-2.4.0
        solved the second one of those pairs and warned at the single moves."""
        for angles, moves in (
            ((122.7, 262.6), (0.001, -1.2)),
            ((122.7, 262.6), (-1.2,)),
            ((122.7, 262.6), (-5,)),
            ((122.7, 300), (0.001, -1.2)),
            ((122.7, 300), (0.001, -0.15)),
            ((130, 262.6), (0.001, -1.5)),
            ((130, 262.6), (-5,)),
        ):
            with self.subTest(angles=angles, moves=moves):
                sk = self._sketch((1, 2))
                sk.delGeometry(0)
                first, last = [math.radians(a) for a in angles]
                circle = Part.Circle(V(2.5, 0, 0), V(0, 0, 1), 2.5)
                sk.addGeometry(Part.ArcOfCircle(circle, first, last), False)
                sk.addConstraint([C("PointOnObject", -4, 1, 0), C("Tangent", -3, 0)])
                for x in moves:
                    self._move(self.wall, App.Placement(V(x, 0, 0), App.Rotation()))
                    self._assertClean(sk)
                    self.assertEqual(sk.DoF, 3)
                    arc = sk.Geometry[0]
                    self._assertCircle(sk, 0, V(x + arc.Radius, 0, 0), arc.Radius)
                sweep = arc.LastParameter - arc.FirstParameter
                self.assertGreater(sweep, last - first)
                if moves[-1] != -0.15:  # there it is only just over
                    self.assertGreater(sweep, math.pi)
            self._again()

    def testArcWithHeldEndsDoesNotFlip(self):
        """Arcs held at V whose ends lie on outside curves. At V the solver also finds the figure with
        an end on the far crossing of its line, or with the two ends past each other: it meets every
        constraint, but the arc has flipped to the long way round. The short way is kept."""

        def lineThrough(p, x, y):
            to = p - V(x, y, 0)
            return Part.LineSegment(V(x, y, 0), V(x, y, 0) + to * (7 / to.Length)).toShape()

        def circleThrough(p, x, y):
            return Part.Circle(V(x, y, 0), V(0, 0, 1), (p - V(x, y, 0)).Length).toShape()

        base = Part.Circle(V(2.5, 0, 0), V(0, 0, 1), 2.5)
        wall = Part.LineSegment(V(0, -5, 0), V(0, -1, 0)).toShape()
        round_ = Part.Circle(V(-4, 0, 0), V(0, 0, 1), 4).toShape()
        for angles, fixed, touched, starts, endsOn, ends, move in (
            ((153.9, 268.1), True, wall, (2.69, 2.86), lineThrough, (5.42, -2.53), V(-1.5, -1.05)),
            ((114.8, 191.1), False, round_, (-1.55, 2.4), circleThrough, (2.3, 1.5), V(-3, 0, 0)),
        ):
            with self.subTest(angles=angles):
                first, last = [math.radians(a) for a in angles]
                outside = [
                    self._feature("Touched", touched),
                    self._feature("Vertex", Part.Vertex(V(0, 0, 0))),
                    self._feature("Starts", circleThrough(base.value(first), *starts)),
                    self._feature("Ends", endsOn(base.value(last), *ends)),
                ]
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                self.doc.recompute()
                for feature in outside:
                    sk.addExternal(feature.Name, "Vertex1" if feature.Name == "Vertex" else "Edge1")
                sk.addGeometry(Part.ArcOfCircle(base, first, last), False)
                sk.addConstraint(
                    [
                        C("PointOnObject", -4, 1, 0), C("Tangent", -3, 0),
                        C("PointOnObject", 0, 1, -5), C("PointOnObject", 0, 2, -6),
                    ]
                    + ([C("Radius", 0, 2.5)] if fixed else [])
                )
                self.doc.recompute()
                self._assertClean(sk)
                self._move(outside[:2], App.Placement(move, App.Rotation()))
                self._assertClean(sk)
                arc = sk.Geometry[0]
                self.assertLess(abs((arc.Center - move).Length - arc.Radius), EXACT)
                self.assertLess(arc.LastParameter - arc.FirstParameter, math.pi)
            self._again()

    def testAnotherArcGrowsPastAHalfTurn(self):
        """The circle held at V and Q, and apart from it an arc through three outside points. One
        edit moves the wall with V and takes the arc's middle point out, so that the arc grows past a
        half turn: its three points give it, and the circle's tangency must not end in a warning."""
        for wall, middle in ((-0.3, -3), (0, -3)):
            with self.subTest(wall=wall, middle=middle):
                sk = self._tangentCircle((1, 2))
                a = Part.ArcOfCircle(
                    Part.Circle(V(30, 0, 0), V(0, 0, 1), 5), math.radians(100), math.radians(260)
                )
                start, end = a.StartPoint, a.EndPoint
                points = [
                    self._feature(name, Part.Vertex(p))
                    for name, p in (("A", start), ("B", end), ("M", V(25, 0, 0)))
                ]
                for feature in points:
                    sk.addExternal(feature.Name, "Vertex1")
                sk.addGeometry(a, False)
                sk.addConstraint(
                    [
                        C("Coincident", 1, 1, -6, 1), C("Coincident", 1, 2, -7, 1),
                        C("PointOnObject", -8, 1, 1),
                    ]
                )
                self._move(self.wall, App.Placement(V(0.001, 0, 0), App.Rotation()))
                self._assertClean(sk)
                for feature in self.wall:
                    feature.Placement = App.Placement(V(wall, 0, 0), App.Rotation())
                self._move(points[2:], App.Placement(V(middle, 0, 0), App.Rotation()))
                self._assertClean(sk)
                r = self._radius(1 - wall, 2)
                self._assertCircle(sk, 0, V(r + wall, 0, 0), r)
                x = 25 + middle
                r = ((start.x - x) ** 2 + start.y**2) / (2 * (start.x - x))
                self._assertCircle(sk, 1, V(x + r, 0, 0), r)
            self._again()

    def testCircleInsideAnOutsideCircle(self):
        """The outside circle, radius 8 about (8, 0), has the inside one within it, touching at V."""
        ring = self._feature("Ring", Part.Circle(V(8, 0, 0), V(0, 0, 1), 8).toShape())
        vertex = self._feature("Vertex", Part.Vertex(V(0, 0, 0)))
        self._feature("Far", Part.Vertex(V(1, 2, 0)))
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal("Ring", "Edge1")
        sk.addExternal("Vertex", "Vertex1")
        sk.addExternal("Far", "Vertex1")
        sk.addGeometry(Part.Circle(V(2.5, 0, 0), V(0, 0, 1), 2.5), False)
        sk.addConstraint(
            [C("PointOnObject", -4, 1, 0), C("PointOnObject", -5, 1, 0), C("Tangent", 0, -3)]
        )
        self.doc.recompute()
        self._assertClean(sk)
        self._move([ring, vertex], App.Placement(V(-0.005, 0, 0), App.Rotation()))
        self._assertClean(sk)
        r = self._radius(1.005, 2)
        self._assertCircle(sk, 0, V(r - 0.005, 0, 0), r)

    # a sketch saved before this rule: the circle slid along the wall, across it by under 1e-7

    def _slid(self, s):
        """The sketch of the circle through V and Q = (1, 2) with its centre slid by s along the
        wall, and two parallel lines 10 apart. Written without a solve, as a file has it."""
        sk = self._sketch((1, 2))
        center = V(2.5 - 2 * s, s, 0)
        lines = [
            Part.LineSegment(V(0, 100, 0), V(20, 100, 0)),
            Part.LineSegment(V(0, 110, 0), V(20, 110, 0)),
        ]
        sk.Geometry = [Part.Circle(center, V(0, 0, 1), center.Length)] + lines
        sk.Constraints = [
            C("PointOnObject", -4, 1, 0),
            C("PointOnObject", -5, 1, 0),
            C("Tangent", -3, 0),
            C("Parallel", 1, 2),
            C("Distance", 1, 1, 2, 10.0),
        ]
        return sk, center

    def testAnEditElsewhereLeavesASlidCircle(self):
        """The edit of the lines' distance moves the line named first and nothing else. A recompute may
        settle the circle, as before this rule, by no more than it had slid."""
        for s in (1e-6, 1e-4, 3e-4):
            with self.subTest(s=s):
                sk, center = self._slid(s)
                sk.setDatum(4, 15.0)
                self._assertCircle(sk, 0, center, center.Length, 1e-12)
                for i in range(2):
                    self.doc.recompute()
                    self.assertEqual(sk.State, ["Up-to-date"], sk.getStatusString())
                    self._assertCircle(sk, 0, center, center.Length, 3 * s)
                    for line, y in ((1, 95), (2, 110)):
                        ends = (sk.Geometry[line].StartPoint, sk.Geometry[line].EndPoint)
                        self.assertLess((ends[0] - V(0, y, 0)).Length, 1e-9)
                        self.assertLess((ends[1] - V(20, y, 0)).Length, 1e-9)
            self._again()

    def testAnEditOfTheWallSettlesASlidCircle(self):
        for s in (1e-6, 3e-4):
            with self.subTest(s=s):
                sk, _ = self._slid(s)
                self._move(self.wall, App.Placement(V(-0.005, 0, 0), App.Rotation()))
                self._assertClean(sk)
                self._assertTouchesAtV(sk, (1, 2), 0.005, False, False)
            self._again()

    # what solved before still solves: the rule steps back

    def testNearlyTangentPinnedCircleIsNotRefused(self):
        """A circle pinned by its radius and its centre's height s, through V: it crosses the wall by
        s^2 / 2r, under the bar of 1e-7, so the Tangent agrees as a repeat. At V it is s / r off the
        tangent direction, far over the bar: the edge form has to answer."""
        r = 2.5
        for s in (1e-6, 2e-4, 5e-4):
            with self.subTest(s=s):
                sk = self._sketch((4, 2))
                sk.addConstraint(
                    [
                        C("PointOnObject", -4, 1, 0),
                        C("Radius", 0, r),
                        C("DistanceY", -4, 1, 0, 3, s),
                        C("Tangent", -3, 0),
                    ]
                )
                self.doc.recompute()
                self.assertEqual(sk.State, ["Up-to-date"], sk.getStatusString())
                self.assertEqual(sk.solve(), 0)
                self.assertEqual(list(sk.ConflictingConstraints), [])
                self._assertCircle(sk, 0, V(math.sqrt(r * r - s * s), s, 0), r, 1e-7)
            self._again()

    def testSteppingBackKeepsWhatElseSolves(self):
        """Beside the nearly tangent circle, which only the edge form solves: a square whose side
        shrinks to 0.1 and 0.01 and grows again, with a reference dimension on it."""
        r, s = 2.5, 2e-4
        sk = self._sketch((4, 2))
        corners = [V(100, 0, 0), V(200, 0, 0), V(200, 100, 0), V(100, 100, 0)]
        sk.addGeometry([Part.LineSegment(corners[i], corners[(i + 1) % 4]) for i in range(4)])
        sk.addConstraint([C("Coincident", 1 + i, 2, 1 + (i + 1) % 4, 1) for i in range(4)])
        sk.addConstraint([C("Perpendicular", 1 + i, 2 + i) for i in range(3)])
        width = sk.addConstraint(C("Distance", 1, 100.0))
        sk.addConstraint(C("Distance", 2, 100.0))
        reference = sk.addConstraint(C("Distance", 3, 100.0))
        sk.setDriving(reference, False)
        sk.addConstraint(
            [
                C("PointOnObject", -4, 1, 0),
                C("Radius", 0, r),
                C("DistanceY", -4, 1, 0, 3, s),
                C("Tangent", -3, 0),
            ]
        )
        self.doc.recompute()
        for value in (0.1, 0.01, 50.0):
            with self.subTest(value=value):
                sk.setDatum(width, value)
                self.doc.recompute()
                self.assertEqual(sk.State, ["Up-to-date"], sk.getStatusString())
                self.assertEqual(list(sk.ConflictingConstraints), [])
                self.assertLess(abs(sk.Geometry[1].length() - value), 1e-7)
                self.assertLess(abs(sk.Geometry[2].length() - 100), 1e-7)
                self.assertLess(abs(sk.Constraints[reference].Value - value), 1e-7)
                self._assertCircle(sk, 0, V(math.sqrt(r * r - s * s), s, 0), r, 1e-7)

    def testPointBesideTheLineIsNotTheContact(self):
        """V a tenth beside the wall: the circle touches the wall at another place, as any Tangent."""
        sk = self._sketch((4, 2))
        self._move(self.wall[:1], App.Placement(V(-0.1, 0, 0), App.Rotation()))
        # through (0, 0) and (4, 2): centre (2.5 - t, 2 t), tangent to x = -0.1: its radius is 2.6 - t
        t = (-0.2 + math.sqrt(0.04 + 16 * 0.51)) / 8
        sk.delGeometry(0)
        sk.addGeometry(Part.Circle(V(2.5 - t, 2 * t, 0), V(0, 0, 1), 2.6 - t), False)
        sk.addConstraint(
            [C("PointOnObject", -4, 1, 0), C("PointOnObject", -5, 1, 0), C("Tangent", -3, 0)]
        )
        self.doc.recompute()
        self._assertClean(sk)
        self._assertCircle(sk, 0, V(2.5 - t, 2 * t, 0), 2.6 - t)
        self.wall[0].Placement = App.Placement(V(-0.105, 0, 0), App.Rotation())
        self._move(self.wall[1:] + self.far, App.Placement(V(-0.005, 0, 0), App.Rotation()))
        self._assertClean(sk)
        self._assertCircle(sk, 0, V(2.495 - t, 2 * t, 0), 2.6 - t)

    def testContradictionIsStillNamed(self):
        """Through V, Tangent to the wall at V, with a radius the second point Q does not allow."""
        sk = self._tangentCircle((4, 2))
        sk.addConstraint(C("Radius", 0, 3.0))
        self.doc.recompute()
        self.assertTrue(list(sk.ConflictingConstraints))
        self.assertNotEqual(sk.State, ["Up-to-date"])

    def testDragKeepsTheCircleTouching(self):
        """Without Q the circle has one freedom: a drag of its centre keeps it touching at V."""
        sk = self._sketch((4, 2))
        sk.addConstraint([C("PointOnObject", -4, 1, 0), C("Tangent", -3, 0)])
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 1)
        sk.moveGeometry(0, 3, V(4, 1, 0), False)  # raises ValueError when it fails
        circle = sk.Geometry[0]
        self.assertLess(abs(circle.Center.y), 1e-7)
        self.assertLess(abs(circle.Center.x - circle.Radius), 1e-7)
        self.assertGreater(circle.Radius, 3.0)
