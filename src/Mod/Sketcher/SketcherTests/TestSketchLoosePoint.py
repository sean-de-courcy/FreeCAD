# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1455: an edit that takes a corner along its line past a point where Split cut the line. Nothing holds that point, so it slides: the pieces keep their shares of the line (notes/loose-point-slides-1455.md)."""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-6


def _line(x1, y1, x2, y2):
    return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))


def _arc(x, y, r, start, end):
    circle = Part.Circle(V(x, y, 0), V(0, 0, 1), r)
    return Part.ArcOfCircle(circle, math.radians(start), math.radians(end))


class TestSketchLoosePoint(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchLoosePoint")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- helpers
    def _sketch(self, geometry, constraints):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry(geometry)
        sk.addConstraint(constraints)
        return sk

    def _ready(self, sk, dof=None):
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.ConflictingConstraints), [])
        if dof is not None:
            self.assertEqual(sk.DoF, dof)
        return sk

    @staticmethod
    def _dim(sk, name, *args):
        sk.renameConstraint(sk.addConstraint(C(*args)), name)

    def _set(self, sk, name, value):
        sk.setDatum(name, App.Units.Quantity(value, App.Units.Length))
        self.doc.recompute()

    def _solved(self, sk):
        self.assertEqual(sk.solve(), 0)
        self.assertTrue(sk.isValid())
        self.assertEqual(list(sk.ConflictingConstraints), [])

    def _refused(self, sk):
        self.assertNotEqual(list(sk.ConflictingConstraints) + list(sk.RedundantConstraints), [])

    def _at(self, sk, geo, start, end):
        g = sk.Geometry[geo]
        for got, want in ((g.StartPoint, start), (g.EndPoint, end)):
            self.assertLess((got - V(*want, 0)).Length, TOL, f"{got} is not {want}")

    def _pieces(self, sk, geos, start, end):
        """in one line from start to end, end to end, each some of it and none turned round"""
        way = V(*end, 0) - V(*start, 0)
        at = V(*start, 0)
        for geo in geos:
            g = sk.Geometry[geo]
            self.assertLess((g.StartPoint - at).Length, TOL)
            run = g.EndPoint - g.StartPoint
            self.assertGreater(run * way, 0.01 * way.Length**2)
            self.assertAlmostEqual(run.Length * way.Length, run * way, 5)
            at = g.EndPoint
        self.assertLess((at - V(*end, 0)).Length, TOL)

    # ---- the figures
    def _rectangle(self, joints, width=20.0):
        """width x 12 from the origin, the bottom cut at `joints`: pieces first, then right, top, left"""
        x = [0.0, *joints, width]
        n = len(x) - 1
        sk = self._sketch(
            [_line(x[i], 0, x[i + 1], 0) for i in range(n)]
            + [_line(width, 0, width, 12), _line(width, 12, 0, 12), _line(0, 12, 0, 0)],
            [C("Coincident", 0, 1, -1, 1), C("Horizontal", 0)]
            + [C("Tangent", i, 2, i + 1, 1) for i in range(n - 1)]
            + [C("Coincident", n - 1, 2, n, 1), C("Coincident", n, 2, n + 1, 1)]
            + [C("Coincident", n + 1, 2, n + 2, 1), C("Coincident", n + 2, 2, 0, 1)]
            + [C("Vertical", n), C("Horizontal", n + 1), C("Vertical", n + 2)]
            + [C("DistanceY", n, 1, n, 2, 12.0)],
        )
        self._dim(sk, "w", "DistanceX", 0, 1, n - 1, 2, width)
        return sk

    def _chord(self):
        """a D shape: an arc of radius r over a chord cut near its left end, the right piece L long"""
        height = math.sqrt(100.0 - 8.5**2)
        angle = math.degrees(math.asin(height / 10.0))
        sk = self._sketch(
            [
                _arc(0, 0, 10, 180 - angle, 360 + angle),
                _line(-8.5, height, -7.5, height),
                _line(-7.5, height, 8.5, height),
            ],
            [
                C("Coincident", 0, 3, -1, 1),
                C("Coincident", 1, 1, 0, 1),
                C("Coincident", 2, 2, 0, 2),
                C("Horizontal", 1),
                C("Tangent", 1, 2, 2, 1),
            ],
        )
        self._dim(sk, "r", "Radius", 0, 10.0)
        self._dim(sk, "L", "DistanceX", 2, 1, 2, 2, 16.0)
        return self._ready(sk)

    # ---- what slides
    def testTheCornerPassesTheSplitPoint(self):
        for width in (12.0, 5.0):
            with self.subTest(width=width):
                sk = self._ready(self._rectangle([12.0]), 1)
                self._set(sk, "w", width)
                self._solved(sk)
                self._pieces(sk, (0, 1), (0, 0), (width, 0))
                self._at(sk, 2, (width, 0), (width, 12))
                self._at(sk, 3, (width, 12), (0, 12))

    def testTwoSplitPointsOnOneLine(self):
        for width in (14.0, 10.0, 5.0):
            with self.subTest(width=width):
                sk = self._ready(self._rectangle([12.0, 16.0]), 2)
                self._set(sk, "w", width)
                self._solved(sk)
                self._pieces(sk, (0, 1, 2), (0, 0), (width, 0))

    def testALineThatSplitCut(self):
        """as the user makes it, and by the other end of the line and the other axis"""
        sk = self._rectangle([])
        sk.split(1, V(20, 7, 0))
        self._ready(sk)
        height = [c.Name or i for i, c in enumerate(sk.Constraints) if c.Type == "DistanceY"][0]
        pieces = [i for i, g in enumerate(sk.Geometry) if abs(g.StartPoint.x + g.EndPoint.x - 40) < TOL]
        self.assertEqual(len(pieces), 2)
        self._set(sk, height, 4.0)
        self._solved(sk)
        pieces.sort(key=lambda g: sk.Geometry[g].StartPoint.y)
        self._pieces(sk, pieces, (20, 0), (20, 4))

    def testTheEditBackInTheFileOpenedAgain(self):
        """without the figures a sketch remembers while it is open"""
        sk = self._ready(self._rectangle([12.0]))
        self._set(sk, "w", 5.0)
        self._solved(sk)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "slid.FCStd")
            self.doc.saveCopy(path)
            again = App.openDocument(path, True)
            try:
                copy = again.getObject(sk.Name)
                self._pieces(copy, (0, 1), (0, 0), (5, 0))
                copy.setDatum("w", App.Units.Quantity(20.0, App.Units.Length))
                again.recompute()
                self._solved(copy)
                self._pieces(copy, (0, 1), (0, 0), (20, 0))
            finally:
                App.closeDocument(again.Name)

    def testAFilletKeepsItsSide(self):
        """20 x 12, r 2 at the bottom right, the bottom cut at 12"""
        for width in (8.0, 3.0):
            with self.subTest(width=width):
                sk = self._sketch(
                    [
                        _line(0, 0, 12, 0),
                        _line(12, 0, 18, 0),
                        _arc(18, 2, 2, -90, 0),
                        _line(20, 2, 20, 12),
                        _line(20, 12, 0, 12),
                        _line(0, 12, 0, 0),
                    ],
                    [
                        C("Coincident", 0, 1, -1, 1),
                        C("Horizontal", 0),
                        C("Tangent", 0, 2, 1, 1),
                        C("Tangent", 1, 2, 2, 1),
                        C("Tangent", 2, 2, 3, 1),
                        C("Coincident", 3, 2, 4, 1),
                        C("Coincident", 4, 2, 5, 1),
                        C("Coincident", 5, 2, 0, 1),
                        C("Vertical", 3),
                        C("Horizontal", 4),
                        C("Vertical", 5),
                        C("DistanceY", -1, 1, 3, 2, 12.0),
                        C("Radius", 2, 2.0),
                    ],
                )
                self._dim(sk, "w", "DistanceX", -1, 1, 3, 2, 20.0)
                self._ready(sk)
                self._set(sk, "w", width)
                self._solved(sk)
                fillet = sk.Geometry[2]
                self.assertLess((fillet.Center - V(width - 2, 2, 0)).Length, TOL)
                self.assertAlmostEqual(fillet.length(), math.pi, 6)
                self._pieces(sk, (0, 1), (0, 0), (width - 2, 0))

    def testASlotKeepsItsEnds(self):
        """r 4, centres 20 apart, the top side cut in the middle"""
        sk = self._sketch(
            [
                _line(0, 4, 10, 4),
                _line(10, 4, 20, 4),
                _line(0, -4, 20, -4),
                _arc(0, 0, 4, 90, 270),
                _arc(20, 0, 4, -90, 90),
            ],
            [
                C("Coincident", 3, 3, -1, 1),
                C("Tangent", 0, 1, 3, 1),
                C("Tangent", 0, 2, 1, 1),
                C("Tangent", 1, 2, 4, 2),
                C("Tangent", 2, 1, 3, 2),
                C("Tangent", 2, 2, 4, 1),
                C("Horizontal", 2),
                C("Radius", 3, 4.0),
                C("Equal", 3, 4),
            ],
        )
        self._dim(sk, "L", "DistanceX", 3, 3, 4, 3, 20.0)
        self._ready(sk)
        self._set(sk, "L", 9.0)
        self._solved(sk)
        self._at(sk, 2, (0, -4), (9, -4))
        self._pieces(sk, (0, 1), (0, 4), (9, 4))
        for end in sk.Geometry[3:5]:
            self.assertAlmostEqual(end.length(), 4 * math.pi, 5)

    def testARingBetweenTwoArcs(self):
        """a sector from r to r + t, both its sides cut where the inner arc passes"""
        for name, value, inner, outer in (("r", 16.0, 16, 21), ("t", 2.0, 10, 12)):
            with self.subTest(name=name):
                half = math.sqrt(3) / 2
                sk = self._sketch(
                    [
                        _arc(0, 0, 10, 0, 60),
                        _arc(0, 0, 15, 0, 60),
                        _line(10, 0, 12.25, 0),
                        _line(12.25, 0, 15, 0),
                        _line(5, 10 * half, 6.125, 12.25 * half),
                        _line(6.125, 12.25 * half, 7.5, 15 * half),
                    ],
                    [
                        C("Coincident", 0, 3, -1, 1),
                        C("Coincident", 1, 3, 0, 3),
                        C("Coincident", 2, 1, 0, 1),
                        C("Coincident", 4, 1, 0, 2),
                        C("Coincident", 3, 2, 1, 1),
                        C("Coincident", 5, 2, 1, 2),
                        C("Tangent", 2, 2, 3, 1),
                        C("Tangent", 4, 2, 5, 1),
                        C("Horizontal", 2),
                        C("Angle", 2, 1, 4, 1, math.pi / 3),
                        C("PointOnObject", 2, 1, -1),
                        C("PointOnObject", -1, 1, 4),
                    ],
                )
                self._dim(sk, "r", "Radius", 0, 10.0)
                self._dim(sk, "t", "Distance", 0, 1, 5.0)
                self._ready(sk)
                self._set(sk, name, value)
                self._solved(sk)
                for geo, radius in ((0, inner), (1, outer)):
                    self.assertAlmostEqual(sk.Geometry[geo].Radius, radius, 6)
                    self.assertAlmostEqual(sk.Geometry[geo].length(), radius * math.pi / 3, 5)
                for first, last in ((2, 3), (4, 5)):
                    lengths = [sk.Geometry[g].length() for g in (first, last)]
                    self.assertGreater(min(lengths), 0.1)
                    self.assertAlmostEqual(sum(lengths), outer - inner, 6)

    def testAnArmBetweenTwoCircles(self):
        """from circle to circle on the axis: a wider circle shortens it, and it stays on its side"""
        sk = self._sketch(
            [
                Part.Circle(V(0, 0, 0), V(0, 0, 1), 10),
                Part.Circle(V(45, 0, 0), V(0, 0, 1), 6),
                _line(10, 0, 23, 0),
                _line(23, 0, 39, 0),
            ],
            [
                C("Coincident", 0, 3, -1, 1),
                C("PointOnObject", 1, 3, -1),
                C("Radius", 0, 10.0),
                C("Distance", -1, 1, 1, 3, 45.0),
                C("PointOnObject", 2, 1, 0),
                C("PointOnObject", 3, 2, 1),
                C("Tangent", 2, 2, 3, 1),
                C("Horizontal", 2),
                C("PointOnObject", 2, 1, -1),
            ],
        )
        self._dim(sk, "r1", "Radius", 1, 6.0)
        self._ready(sk)
        self._set(sk, "r1", 25.0)
        self._solved(sk)
        self._pieces(sk, (2, 3), (10, 0), (20, 0))

    def testAPieceWithItsOwnLength(self):
        """the long piece has a dimension: the short one takes less of the line where its share has no room"""
        for name, value in (("r", 9.0), ("r", 8.4), ("L", 18.0), ("L", 19.2)):
            with self.subTest(name=name, value=value):
                sk = self._chord()
                self._set(sk, name, value)
                self._solved(sk)
                radius, length = (value, 16.0) if name == "r" else (10.0, value)
                arc, short, long = sk.Geometry
                self.assertAlmostEqual(arc.Radius, radius, 6)
                self.assertAlmostEqual(long.EndPoint.x - long.StartPoint.x, length, 6)
                left, right = short.StartPoint, long.EndPoint
                self._pieces(sk, (1, 2), (left.x, left.y), (right.x, right.y))
                self.assertGreater(left.y, 0.0)
                self.assertGreater(arc.length(), math.pi * radius)

    # ---- what stays as it is
    def testAnEditThatPassesNothingLeavesThePointWhereItIs(self):
        sk = self._ready(self._rectangle([12.0]))
        for width in (15.0, 30.0):
            self._set(sk, "w", width)
            self._solved(sk)
            self._at(sk, 0, (0, 0), (12, 0))
            self._at(sk, 1, (12, 0), (width, 0))

    def testAnEditThatSolvesKeepsItsFigure(self):
        """a rectangle that nothing holds in place, its width on the side that is not cut: solved without
        moving the point, by the whole sketch at once"""
        sk = self._sketch(
            [_line(0, 0, 15.73, 0), _line(15.73, 0, 20, 0), _line(20, 0, 20, 12), _line(20, 12, 0, 12), _line(0, 12, 0, 0)],
            [C("Horizontal", 0), C("Tangent", 0, 2, 1, 1), C("Coincident", 1, 2, 2, 1)]
            + [C("Coincident", 2, 2, 3, 1), C("Coincident", 3, 2, 4, 1), C("Coincident", 4, 2, 0, 1)]
            + [C("Vertical", 2), C("Horizontal", 3), C("Vertical", 4), C("DistanceY", 2, 1, 2, 2, 12.0)],
        )
        self._dim(sk, "w", "DistanceX", 3, 2, 3, 1, 20.0)
        self._ready(sk)
        self._set(sk, "w", 8.75)
        self._solved(sk)
        self.assertLess((sk.Geometry[0].EndPoint - V(15.73, 0, 0)).Length, 1e-3)
        self._pieces(sk, (0, 1), tuple(sk.Geometry[4].EndPoint)[:2], tuple(sk.Geometry[2].StartPoint)[:2])

    def testAPointWithADimensionIsStillRefused(self):
        sk = self._rectangle([12.0])
        sk.addConstraint(C("DistanceX", 0, 1, 0, 2, 12.0))
        self._ready(sk, 0)
        self._set(sk, "w", 10.0)
        self._refused(sk)
        self._at(sk, 0, (0, 0), (12, 0))
        self._at(sk, 1, (12, 0), (20, 0))

    def testAPointOnAFixedLineIsStillRefused(self):
        sk = self._rectangle([12.0])
        rib = sk.addGeometry(_line(12, 0, 12, 5))
        sk.addConstraint([C("Coincident", 0, 2, rib, 1), C("Vertical", rib), C("DistanceY", rib, 1, rib, 2, 5.0)])
        sk.addConstraint(C("Distance", -1, 1, rib, 12.0))
        self._ready(sk, 0)
        self._set(sk, "w", 10.0)
        self._refused(sk)
        self._at(sk, 0, (0, 0), (12, 0))

    def testAnArmKeepsItsCrossings(self):
        """its height is free, so it could go over the top of a circle to the other crossing: a refusal
        is better than that"""
        r0, r1, apart, height = 9.299, 10.602, 35.674, 8.683
        left, right = math.sqrt(r0**2 - height**2), apart - math.sqrt(r1**2 - height**2)
        sk = self._sketch(
            [
                Part.Circle(V(0, 0, 0), V(0, 0, 1), r0),
                Part.Circle(V(apart, 0, 0), V(0, 0, 1), r1),
                _line(left, height, 10.336, height),
                _line(10.336, height, right, height),
            ],
            [
                C("Coincident", 0, 3, -1, 1),
                C("PointOnObject", 1, 3, -1),
                C("PointOnObject", 2, 1, 0),
                C("PointOnObject", 3, 2, 1),
                C("Tangent", 2, 2, 3, 1),
                C("Radius", 1, r1),
                C("DistanceX", -1, 1, 1, 3, apart),
                C("Horizontal", 2),
            ],
        )
        self._dim(sk, "r", "Radius", 0, r0)
        self._ready(sk)
        self._set(sk, "r", 18.468)
        self._crosses(sk, left, right, apart, 18.468)

    def _crosses(self, sk, left, right, apart, radius):
        """refused and as drawn, or solved with each end at the crossing it was drawn at"""
        start, end = sk.Geometry[2].StartPoint, sk.Geometry[3].EndPoint
        if list(sk.ConflictingConstraints):
            self.assertLess(abs(start.x - left) + abs(end.x - right), 1e-5)
            return
        self.assertAlmostEqual(sk.Geometry[0].Radius, radius, 6)
        self.assertGreater(start.x, 0.0)
        self.assertLess(end.x, apart)

    def testAnArmKeepsItsCrossingsByTheNextLine(self):
        """the same, where the circle holds the end of the line that goes on at the arm's corner"""
        r0, r1, apart, height = 9.299, 10.602, 35.674, 8.683
        left, right = math.sqrt(r0**2 - height**2), apart - math.sqrt(r1**2 - height**2)
        sk = self._sketch(
            [
                Part.Circle(V(0, 0, 0), V(0, 0, 1), r0),
                Part.Circle(V(apart, 0, 0), V(0, 0, 1), r1),
                _line(left, height, 10.336, height),
                _line(10.336, height, right, height),
                _line(right, height, right, height + 20),
            ],
            [
                C("Coincident", 0, 3, -1, 1),
                C("PointOnObject", 1, 3, -1),
                C("PointOnObject", 2, 1, 0),
                C("PointOnObject", 4, 1, 1),
                C("Coincident", 3, 2, 4, 1),
                C("Tangent", 2, 2, 3, 1),
                C("Radius", 1, r1),
                C("DistanceX", -1, 1, 1, 3, apart),
                C("Horizontal", 2),
                C("Vertical", 4),
                C("DistanceY", 4, 1, 4, 2, 20.0),
            ],
        )
        self._dim(sk, "r", "Radius", 0, r0)
        self._ready(sk)
        self._set(sk, "r", 18.468)
        self._crosses(sk, left, right, apart, 18.468)

    def testALineThatWouldTurnIsStillRefused(self):
        """its end goes past its start: the whole line would run the other way"""
        sk = self._sketch(
            [_line(10, 0, 23, 0), _line(23, 0, 39, 0)],
            [C("PointOnObject", 0, 1, -1), C("Tangent", 0, 2, 1, 1), C("Horizontal", 0)],
        )
        self._dim(sk, "a", "DistanceX", -1, 1, 0, 1, 10.0)
        self._dim(sk, "b", "DistanceX", -1, 1, 1, 2, 39.0)
        self._ready(sk, 1)
        self._set(sk, "b", 7.0)
        self._refused(sk)
        self._at(sk, 0, (10, 0), (23, 0))
