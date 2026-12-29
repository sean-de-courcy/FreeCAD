# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1614: a point on a pitch circle keeps its side of the circle when the reference edge that carries the circle moves (notes/reference-jumps-1614.md)."""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-6
CX, CY, R = 60.0, 40.0, 20.0


class TestSketchReferenceJumps(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchReferenceJumps")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- helpers
    def _base(self, kind):
        """A sheet (A1: x, B1: y, C1: a value beside) and a sketch whose one curve follows x and y: a level line
        that ends at (x, y), or a circle or an arc of radius 20 about it"""
        self.sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        self._put(CX, CY, 10)
        base = self.doc.addObject("Sketcher::SketchObject", "Base")
        if kind == "line":
            base.addGeometry(Part.LineSegment(V(CX - 40, CY, 0), V(CX, CY, 0)))
            base.addConstraint([C("Horizontal", 0), C("Distance", 0, 40)])
            pos = 2
        else:
            circle = Part.Circle(V(CX, CY, 0), V(0, 0, 1), R)
            pos = 3
            if kind == "arc":
                base.addGeometry(Part.ArcOfCircle(circle, -math.pi / 2, math.pi / 2))
                base.addConstraint([C("Vertical", 0, 1, 0, 3), C("Vertical", 0, 2, 0, 3)])
            else:
                base.addGeometry(circle)
            base.addConstraint(C("Radius", 0, R))
        for name, across, cell, value in (("X", "DistanceX", "A1", CX), ("Y", "DistanceY", "B1", CY)):
            base.renameConstraint(base.addConstraint(C(across, -1, 1, 0, pos, value)), name)
            base.setExpression(f"Constraints.{name}", f"{self.sheet.Name}.{cell}")
        self.doc.recompute()
        self.assertEqual(base.solve(), 0)
        self.assertEqual(base.DoF, 0)
        return base

    def _put(self, x, y, beside):
        for cell, value in (("A1", x), ("B1", y), ("C1", beside)):
            self.sheet.set(cell, f"{value:.12g} mm")
        self.doc.recompute()

    def _sketch(self, edge, degrees, thing="point", hold="x"):
        """On the reference: a pitch circle of radius 20 (its own on a line's end, or the reference itself), and for
        each angle of `degrees` a point, a hole or a line's end on it, held by its x (or its distance from
        the origin) alone. Beside it a point at a level that the sheet gives"""
        base = self._base(edge)
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addExternal(base.Name, "Edge1")
        self.doc.recompute()
        pitch = -3
        if edge == "line":
            pitch = sk.addGeometry(Part.Circle(V(CX, CY, 0), V(0, 0, 1), R))
            end = 1 if sk.ExternalGeo[2].StartPoint.x > CX - 20 else 2
            sk.addConstraint([C("Coincident", pitch, 3, -3, end), C("Radius", pitch, R)])
        points = []
        for angle in degrees:
            t = math.radians(angle)
            at = V(CX + R * math.cos(t), CY + R * math.sin(t), 0)
            if thing == "hole":
                geo, pos = sk.addGeometry(Part.Circle(at, V(0, 0, 1), 2)), 3
                sk.addConstraint(C("Radius", geo, 2))
            elif thing == "line":
                geo, pos = sk.addGeometry(Part.LineSegment(at, at + V(12, 0, 0))), 1
                sk.addConstraint([C("Horizontal", geo), C("Distance", geo, 12)])
            else:
                geo, pos = sk.addGeometry(Part.Point(at)), 1
            sk.addConstraint(C("PointOnObject", geo, pos, pitch))
            sk.addConstraint(C("DistanceX", -1, 1, geo, pos, at.x) if hold == "x"
                             else C("Distance", -1, 1, geo, pos, at.Length))
            points.append((geo, pos, at))
        beside = sk.addGeometry(Part.Point(V(100, 10, 0)))
        sk.addConstraint(C("DistanceX", -1, 1, beside, 1, 100))
        sk.renameConstraint(sk.addConstraint(C("DistanceY", -1, 1, beside, 1, 10)), "Beside")
        sk.setExpression("Constraints.Beside", f"{self.sheet.Name}.C1")
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 0)
        return sk, points, beside

    def _assertPoint(self, point, x, y, what):
        self.assertLess((point - V(x, y, 0)).Length, TOL, f"{what}: {point}, expected ({x}, {y})")

    def _assertHeldByX(self, sk, points, x, y):
        """each point at its own x, on the side of the circle about (x, y) it was drawn on"""
        self.assertTrue(sk.isValid())
        self.assertEqual(sk.DoF, 0)
        for geo, pos, at in points:
            over = math.copysign(math.sqrt(R * R - (at.x - x) ** 2), at.y - CY)
            self._assertPoint(sk.getPoint(geo, pos), at.x, y + over, f"curve {geo}")

    # ---- tests
    def testAPointKeepsItsSideOnAStraightEdge(self):
        """the edge moves to the point's side by more than the point stands over the centre"""
        for thing in ("point", "hole", "line"):
            for degrees, move in ((5, 12), (12, 12), (-5, -9)):
                with self.subTest(thing=thing, degrees=degrees, move=move):
                    sk, points, _ = self._sketch("line", (degrees,), thing)
                    self._put(CX, CY + move, 10)
                    self._assertHeldByX(sk, points, CX, CY + move)

    def testAPointKeepsItsSideOnARoundEdge(self):
        for edge in ("circle", "arc"):
            for degrees, move in ((5, 12), (12, 12), (-5, -9)):
                with self.subTest(edge=edge, degrees=degrees, move=move):
                    sk, points, _ = self._sketch(edge, (degrees,))
                    self._put(CX, CY + move, 10)
                    self._assertHeldByX(sk, points, CX, CY + move)

    def testTwoPointsOnOneCircle(self):
        """both turn, so that the sketch as a whole doesn't tell"""
        for edge in ("line", "circle"):
            with self.subTest(edge=edge):
                sk, points, _ = self._sketch(edge, (5, 8))
                self._put(CX, CY + 12, 10)
                self._assertHeldByX(sk, points, CX, CY + 12)

    def testAPointKeepsItsSideAcrossAndUp(self):
        """the edge moves at a slant, so the point moves on the circle as well"""
        for edge in ("line", "circle"):
            with self.subTest(edge=edge):
                sk, points, _ = self._sketch(edge, (12,))
                self._put(CX + 5, CY + 14, 10)
                self._assertHeldByX(sk, points, CX + 5, CY + 14)

    def testThereAndBack(self):
        sk, points, _ = self._sketch("line", (5,))
        for y in (CY + 12, CY, CY - 12, CY + 9, CY):
            self._put(CX, y, 10)
            self._assertHeldByX(sk, points, CX, y)

    def testADimensionChangesInTheSameRecompute(self):
        for edge in ("line", "circle"):
            with self.subTest(edge=edge):
                sk, points, beside = self._sketch(edge, (5,))
                self._put(CX, CY + 12, 13)
                self._assertHeldByX(sk, points, CX, CY + 12)
                self._assertPoint(sk.getPoint(beside, 1), 100, 13, "the point beside")

    def testAPointHeldByItsDistance(self):
        """held by its distance from the origin: of the two places on the circle the one it moves to steadily"""
        for edge in ("line", "circle"):
            with self.subTest(edge=edge):
                sk, points, _ = self._sketch(edge, (42,), hold="distance")
                geo, pos, at = points[0]
                self._put(CX, CY + 14, 10)
                centre = V(CX, CY + 14, 0)
                there = sk.getPoint(geo, pos)
                self.assertAlmostEqual(there.Length, at.Length, delta=TOL)
                self.assertAlmostEqual((there - centre).Length, R, delta=TOL)
                side = lambda c, p: c.x * p.y - c.y * p.x  # of the line from the origin through the centre
                self.assertGreater(side(V(CX, CY, 0), at) * side(centre, there), 0)

    def testRightTodayStaysRight(self):
        """the edge moves away from the point's side, or the point stands well over the centre"""
        for edge in ("line", "circle"):
            for degrees, move in ((5, -12), (50, 9), (-12, 5), (12, -25)):
                with self.subTest(edge=edge, degrees=degrees, move=move):
                    sk, points, _ = self._sketch(edge, (degrees,))
                    self._put(CX, CY + move, 10)
                    self._assertHeldByX(sk, points, CX, CY + move)

    def testAnEdgeOutOfReachIsStillRefused(self):
        """no place on the circle has the point's x any more: the sketch says so, and comes back as it was"""
        sk, points, _ = self._sketch("circle", (12,))
        self._put(CX - 12, CY, 10)
        self.assertNotEqual(sk.solve(), 0)
        self._put(CX, CY, 10)
        self._assertHeldByX(sk, points, CX, CY)
