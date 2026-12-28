# SPDX-License-Identifier: LGPL-2.1-or-later
# ops#1455, rule G (notes/sketcher-trim-edit-1455.md): an end that Trim cuts away stays as a point. The first point
# Coincident with it takes what sat on it; where there is none, a construction point (the orphan) is left there.
# Either is put on the trimmed curve's carrier, so later edits move the pieces as they moved the whole curves.
# Designed geometry only; the expected results are computed from the drawing, never from a solver run.

import math
import os
import random
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-6


def _ls(x1, y1, x2, y2):
    return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))


def _arc(x, y, r, a, b):
    return Part.ArcOfCircle(Part.Circle(V(x, y, 0), V(0, 0, 1), r), math.radians(a), math.radians(b))


def _circle(x, y, r):
    return Part.Circle(V(x, y, 0), V(0, 0, 1), r)


class TestSketchTrimOrphan(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("TrimOrphan")
        self.Doc.UndoMode = 1
        self.sk = self.Doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.Doc.Name)

    # -- helpers

    def _add(self, *geos):
        return [self.sk.addGeometry(g) for g in geos]

    def _named(self, **cons):
        for name, c in cons.items():
            self.sk.renameConstraint(self.sk.addConstraint(c), name)

    def _index(self, name):
        found = [i for i, c in enumerate(self.sk.Constraints) if c.Name == name]
        self.assertEqual(len(found), 1, "constraint {} is gone".format(name))
        return found[0]

    def _get(self, name):
        return self.sk.Constraints[self._index(name)]

    def _names(self):
        return {c.Name for c in self.sk.Constraints if c.Name}

    def _set(self, name, value, unit="mm"):
        self.sk.setDatum(self._index(name), App.Units.Quantity("{!r} {}".format(value, unit)))
        self.Doc.recompute()
        self._healthy()

    def _healthy(self, dof=None):
        self.assertEqual(self.sk.solve(), 0)
        self.assertEqual(list(self.sk.RedundantConstraints), [])
        self.assertEqual(list(self.sk.ConflictingConstraints), [])
        self.assertEqual(list(self.sk.MalformedConstraints), [])
        if dof is not None:
            self.assertEqual(self.sk.DoF, dof)

    def _trim(self, geo, x, y):
        self.Doc.recompute()
        self.assertEqual(self.sk.solve(), 0)
        self.sk.trim(geo, V(x, y, 0))
        self.Doc.recompute()
        self._healthy()

    def _points(self):
        return [i for i, g in enumerate(self.sk.Geometry) if isinstance(g, Part.Point)]

    def _orphan(self):
        points = self._points()
        self.assertEqual(len(points), 1, "one orphan point expected")
        self.assertTrue(self.sk.getConstruction(points[0]))
        return points[0]

    def _ends(self, geo, start, end, tol=TOL):
        g = self.sk.Geometry[geo]
        for got, want in ((g.StartPoint, start), (g.EndPoint, end)):
            self.assertLess((got - V(want[0], want[1], 0)).Length, tol, "{} is not at {}".format(got, want))

    def _on(self, point, curve):
        return any(
            c.Type == "PointOnObject" and (c.First, c.FirstPos, c.Second) == (point[0], point[1], curve)
            for c in self.sk.Constraints
        )

    # a line from the origin along x, cut at x = 20 by a Blocked line
    def _cutLine(self, *more):
        ids = self._add(_ls(0, 0, 30, 0), _ls(20, -10, 20, 10), *more)
        self.sk.addConstraint([C("Block", 1), C("Horizontal", 0), C("Coincident", 0, 1, -1, 1)])
        return ids

    # -- a. a dimension on an end with no partner

    # A slanted line dimensioned at both ends, both cut away: it still turns about the undimensioned crossing.
    def testDimensionedOverhangs(self):
        self._add(_ls(-25, 0, 25, 0), _ls(15, -5, 8, 30), _ls(-25, 25, 25, 25))
        self.sk.addConstraint([C("Block", 0), C("Block", 2)])
        self._named(
            w=C("DistanceX", -1, 1, 1, 1, 15.0),
            yb=C("DistanceY", 1, 1, -1, 1, 5.0),
            w2=C("DistanceX", -1, 1, 1, 2, 8.0),
            yt=C("DistanceY", -1, 1, 1, 2, 30.0),
        )
        self.Doc.recompute()
        self._healthy(0)
        shape = len(self.sk.Shape.Vertexes), len(self.sk.Shape.Edges)
        self._trim(1, 14.5, -2.5)
        self._trim(1, 8.5, 27.5)
        self._healthy(0)
        self.assertEqual(len(self._points()), 2)
        # the orphans are no part of the sketch's shape
        self.assertEqual((len(self.sk.Shape.Vertexes), len(self.sk.Shape.Edges)), shape)

        def x(y, w, w2):
            return w + (w2 - w) * (y + 5) / 35.0

        for w, w2 in ((15, 8), (18, 8), (18, 3), (6, 12), (15, 8)):
            self._set("w", w)
            self._set("w2", w2)
            self._ends(1, (x(0, w, w2), 0), (x(25, w, w2), 25))

    # The same with the upper end free (skeptic X1): the piece must not flip, and w moves the removed end's place.
    def testDimensionedOverhangOtherEndFree(self):
        self._add(_ls(-25, 0, 25, 0), _ls(15, -5, 8, 30))
        self.sk.addConstraint(C("Block", 0))
        self._named(w=C("DistanceX", -1, 1, 1, 1, 15.0), yb=C("DistanceY", 1, 1, -1, 1, 5.0))
        self.Doc.recompute()
        self._healthy(2)
        self._trim(1, 14.5, -2.5)
        self._healthy(2)
        p = self._orphan()
        self._ends(1, (14, 0), (8, 30))
        for w in (15.5, 16.0, 15.0):
            self._set("w", w)
            g, q = self.sk.Geometry[1], self.sk.Geometry[p]
            self.assertAlmostEqual(q.X, w, delta=TOL)
            self.assertAlmostEqual(q.Y, -5.0, delta=TOL)
            self.assertGreater(g.EndPoint.y, 20.0, "the piece flipped")
            # the piece, its line and the point stay on one line
            d = g.EndPoint - g.StartPoint
            self.assertAlmostEqual(d.x * (q.Y - g.StartPoint.y) - d.y * (q.X - g.StartPoint.x), 0.0, delta=1e-5)

    # Two circles and a line whose height is dimensioned at an overhanging end.
    def testTwoCirclesHeightOnOverhang(self):
        self._add(_circle(0, 0, 10), _circle(15, 0, 10), _ls(-20, 5, 35, 5))
        self.sk.addConstraint([C("Block", 0), C("Block", 1), C("Horizontal", 2)])
        self._named(h=C("DistanceY", -1, 1, 2, 1, 5.0))
        self._trim(2, -15, 5)
        self._trim(2, 30, 5)
        # the only freedom is the orphan's, along the line
        self._healthy(1)
        for h in (3.0, 6.0, 0.5, 5.0):
            self._set("h", h)
            s = math.sqrt(100 - h * h)
            self._ends(2, (-s, h), (15 + s, h))

    # The twin with the line free to turn: nothing is lost or gained by the cuts but the ends' own freedoms.
    def testTwoCirclesHeightOnOverhangFreeSlope(self):
        self._add(_circle(0, 0, 10), _circle(15, 0, 10), _ls(-20, 5, 35, 5))
        self.sk.addConstraint([C("Block", 0), C("Block", 1)])
        self._named(h=C("DistanceY", -1, 1, 2, 1, 5.0))
        self.Doc.recompute()
        self._healthy(3)
        self._trim(2, -15, 5)
        self._healthy(3)
        self._set("h", 5.5)
        self.assertAlmostEqual(self.sk.Geometry[self._orphan()].Y, 5.5, delta=TOL)
        self.assertAlmostEqual(self.sk.Geometry[2].StartPoint.Length, 10.0, delta=TOL)
        self.assertLess(self.sk.Geometry[2].StartPoint.x, 0.0)

    # Chain dimensions between lines, stored end to line, on a square cut out of a grid.
    def _grid(self, horizontal=True):
        self._add(_ls(0, 10, 40, 10), _ls(0, 20, 40, 20), _ls(10, 0, 10, 40), _ls(20, 0, 20, 40))
        self.sk.addConstraint([C("Horizontal", 0), C("Vertical", 2), C("Vertical", 3)])
        if horizontal:
            self.sk.addConstraint(C("Horizontal", 1))
        self._named(
            y1=C("Distance", -1, 1, 0, 10.0),
            y2=C("Distance", 1, 1, 0, 10.0),
            x1=C("Distance", -1, 1, 2, 10.0),
            x2=C("Distance", 3, 1, 2, 10.0),
        )
        for geo, x, y in ((0, 5, 10), (0, 30, 10), (1, 5, 20), (1, 30, 20)):
            self._trim(geo, x, y)
        for geo, x, y in ((2, 10, 5), (2, 10, 30), (3, 20, 5), (3, 20, 30)):
            self._trim(geo, x, y)

    def testChainDimensions(self):
        self._grid()
        self.assertTrue({"x1", "x2", "y1", "y2"} <= self._names())
        self._healthy(2)  # the two orphans, each along its line
        x1 = x2 = y1 = y2 = 10.0
        for name, value in (("y2", 14.0), ("x2", 6.0), ("x1", 13.0), ("y1", 7.0), ("y2", 4.0)):
            self._set(name, value)
            x1, x2 = (value if name == "x1" else x1), (value if name == "x2" else x2)
            y1, y2 = (value if name == "y1" else y1), (value if name == "y2" else y2)
            a, b, c, d = x1, x1 + x2, y1, y1 + y2
            self._ends(0, (a, c), (b, c))
            self._ends(1, (a, d), (b, d))
            self._ends(2, (a, c), (a, d))
            self._ends(3, (b, c), (b, d))

    # The twin whose second rail may turn: y2 still holds the place of its removed end.
    def testChainDimensionsFreeSlope(self):
        self._grid(horizontal=False)
        self.assertTrue({"x1", "x2", "y1", "y2"} <= self._names())
        self._set("x1", 11.0)
        self.assertAlmostEqual(self.sk.Geometry[2].StartPoint.x, 11.0, delta=TOL)
        self.assertAlmostEqual(self.sk.Geometry[3].StartPoint.x, 21.0, delta=TOL)
        self._set("y2", 11.0)

    # -- b. an edge dimension on the edge that is cut

    # Two overlapping rectangles made one outline (Onshape's row T3): the lengths of the cut edges go, those of the
    # whole edges and the places of B's corner stay.
    def testEdgeDimensionsOfRectangles(self):
        a = self._add(_ls(0, 0, 30, 0), _ls(30, 0, 30, 20), _ls(30, 20, 0, 20), _ls(0, 20, 0, 0))
        b = self._add(_ls(20, 10, 45, 10), _ls(45, 10, 45, 28), _ls(45, 28, 20, 28), _ls(20, 28, 20, 10))
        for r in (a, b):
            self.sk.addConstraint([C("Coincident", r[i], 2, r[(i + 1) % 4], 1) for i in range(4)])
            self.sk.addConstraint([C("Horizontal", r[0]), C("Horizontal", r[2]), C("Vertical", r[1]), C("Vertical", r[3])])
        self.sk.addConstraint(C("Coincident", a[0], 1, -1, 1))
        self._named(
            wa=C("DistanceX", a[0], 1, a[0], 2, 30.0),
            ha=C("DistanceY", a[1], 1, a[1], 2, 20.0),
            wb=C("DistanceX", b[0], 1, b[0], 2, 25.0),
            hb=C("DistanceY", b[1], 1, b[1], 2, 18.0),
            bx=C("DistanceX", -1, 1, b[0], 1, 20.0),
            by=C("DistanceY", -1, 1, b[0], 1, 10.0),
        )
        self.Doc.recompute()
        self._healthy(0)
        for geo, x, y in ((a[1], 30, 15), (a[2], 25, 20), (b[3], 20, 15), (b[0], 25, 10)):
            self._trim(geo, x, y)
        self._healthy(2)  # A's top is free in y, B's right side in x
        self.assertEqual({"wa", "hb", "bx", "by"}, self._names())
        p = dict(wa=30.0, hb=18.0, bx=20.0, by=10.0)
        for name, value in (("by", 4.0), ("wa", 35.0), ("bx", 22.0), ("hb", 25.0), ("wa", 21.0)):
            p[name] = value
            self._set(name, value)
            top, upper = self.sk.Geometry[a[2]].EndPoint.y, p["by"] + p["hb"]
            right = self.sk.Geometry[b[0]].EndPoint.x
            self._ends(a[1], (p["wa"], 0), (p["wa"], p["by"]))
            self._ends(a[2], (p["bx"], top), (0, top))
            self._ends(b[0], (p["wa"], p["by"]), (right, p["by"]))
            self._ends(b[3], (p["bx"], upper), (p["bx"], top))

    # A dimension between the ends of a cut line is its length: it goes, and leaves no point (Onshape's row T3).
    def testEdgeDimensionOnOverhangReleased(self):
        self._cutLine()
        self._named(len=C("DistanceX", 0, 1, 0, 2, 30.0))
        self._trim(0, 25, 0)
        self._healthy(0)
        self.assertNotIn("len", self._names())
        self.assertEqual(self._points(), [])

    # The same on an end that an earlier cut tied to its cutter: that tie alone leaves no point.
    def testEdgeDimensionOnASecondCut(self):
        self._add(_ls(0, 0, 40, 0), _ls(30, -5, 30, 15), _ls(15, -5, 15, 15))
        self.sk.addConstraint(
            [C("Block", 1), C("Block", 2), C("Coincident", 0, 1, -1, 1), C("Horizontal", 0)]
        )
        self._trim(0, 35, 0)
        self.sk.setDriving(self.sk.addConstraint(C("DistanceX", 0, 1, 0, 2, 30.0)), False)
        self.sk.renameConstraint(self.sk.ConstraintCount - 1, "len")
        self._trim(0, 20, 0)
        self._healthy(0)
        self.assertNotIn("len", self._names())
        self.assertEqual(self._points(), [])
        self._ends(0, (0, 0), (15, 0))

    # Between the ends of an arc it is a dimension of two points, no length: it stays, on the orphan.
    def testArcsEndToEndDimensionStays(self):
        self._add(_arc(0, 0, 10, -30, 30), _ls(5, 0, 15, 0))
        self.sk.addConstraint([C("Block", 1), C("Coincident", 0, 3, -1, 1)])
        self._named(r=C("Radius", 0, 10.0), chord=C("DistanceY", 0, 1, 0, 2, 10.0))
        self._trim(0, 10 * math.cos(0.25), 10 * math.sin(0.25))
        self.assertIn((self._orphan(), 1), {(self._get("chord").First, self._get("chord").FirstPos),
                                            (self._get("chord").Second, self._get("chord").SecondPos)})

    # A line's own length has no end to stay on (skeptic X2): it is released.
    def testOwnLengthReleased(self):
        self._cutLine()
        self._named(len=C("Distance", 0, 30.0))
        self._trim(0, 25, 0)
        self.assertNotIn("len", self._names())
        self.assertEqual(self._points(), [])
        self._healthy(0)

    # -- c. a tie on the removed end that held the whole line

    # A radial line drawn from a circle's centre, its inner end cut off by that circle: it stays radial, tied to the
    # centre (Onshape's row T4b).
    def testRadialLineKeepsTheCentre(self):
        a = math.radians(60)
        self._add(_ls(0, 0, 30, 0), _ls(0, 0, 20 * math.cos(a), 20 * math.sin(a)), _circle(0, 0, 10))
        self.sk.addConstraint(
            [C("Horizontal", 0), C("Coincident", 0, 1, -1, 1), C("Coincident", 1, 1, 2, 3), C("Coincident", 2, 3, -1, 1)]
        )
        self._named(
            L0=C("DistanceX", -1, 1, 0, 2, 30.0),
            R=C("Distance", -1, 1, 1, 2, 20.0),
            r=C("Radius", 2, 10.0),
            ang=C("Angle", 0, 1, 1, 1, a),
        )
        self.Doc.recompute()
        self._healthy(0)
        self._trim(1, 5 * math.cos(a), 5 * math.sin(a))
        self._healthy(0)
        self.assertEqual(self._points(), [])
        for deg in (75, 90, 100, 60, 45):
            self._set("ang", deg, "deg")
            t = math.radians(deg)
            self._ends(1, (10 * math.cos(t), 10 * math.sin(t)), (20 * math.cos(t), 20 * math.sin(t)))
        self._set("r", 12)
        t = math.radians(45)
        self._ends(1, (12 * math.cos(t), 12 * math.sin(t)), (20 * math.cos(t), 20 * math.sin(t)))

    # Drawn from the origin instead, it loses that tie, also when the centre is on the origin too (Onshape's row T4).
    def testRadialLineLosesTheOrigin(self):
        a = math.radians(60)
        self._add(_ls(0, 0, 30, 0), _ls(0, 0, 20 * math.cos(a), 20 * math.sin(a)), _circle(0, 0, 10))
        self.sk.addConstraint(
            [C("Horizontal", 0), C("Coincident", 0, 1, -1, 1), C("Coincident", 1, 1, -1, 1), C("Coincident", 2, 3, -1, 1)]
        )
        self._named(L0=C("DistanceX", -1, 1, 0, 2, 30.0), r=C("Radius", 2, 10.0), ang=C("Angle", 0, 1, 1, 1, a))
        self.Doc.recompute()
        self._healthy(1)
        self._trim(1, 5 * math.cos(a), 5 * math.sin(a))
        self._healthy(2)  # its length, and its place beside the centre
        self.assertEqual(self._points(), [])
        self.assertFalse(any(c.Type == "PointOnObject" and c.Second == 1 for c in self.sk.Constraints))
        self._set("ang", 90, "deg")
        g = self.sk.Geometry[1]
        self.assertAlmostEqual(g.StartPoint.x, g.EndPoint.x, delta=TOL)
        self.assertAlmostEqual(g.StartPoint.Length, 10.0, delta=TOL)

    # A corner on the origin: the other line's end, which the cut line's end held there, stays on it.
    def testCornerOnTheOriginStaysThere(self):
        for held in (0, 1):  # the tie to the origin is on the cut line's end, on the other's
            with self.subTest(held=held):
                self.tearDown()
                self.setUp()
                self._add(_ls(0, 0, 30, 0), _ls(0, 20, 0, 0), _ls(10, -5, 10, 15))
                self.sk.addConstraint(
                    [C("Block", 2), C("Horizontal", 0), C("Vertical", 1), C("Coincident", 0, 1, 1, 2)]
                )
                self.sk.addConstraint(C("Coincident", held, held + 1, -1, 1))
                self._named(w=C("DistanceX", -1, 1, 0, 2, 30.0), h=C("DistanceY", -1, 1, 1, 1, 20.0))
                self.Doc.recompute()
                self._healthy(0)
                self._trim(0, 5, 0)
                self._healthy(0)
                self.assertEqual(self._points(), [])
                self._set("h", 25)
                self._ends(1, (0, 25), (0, 0))
                self._ends(0, (10, 0), (30, 0))

    # A dimension on that end stays, on the orphan, which has no tie to the origin either.
    def testDimensionOnEndAtTheOrigin(self):
        self._add(_ls(0, 0, 30, 0), _ls(10, -5, 10, 15), Part.Point(V(-20, 7, 0)))
        self.sk.addConstraint([C("Block", 1), C("Block", 2), C("Coincident", 0, 1, -1, 1)])
        self.Doc.recompute()
        self.sk.setDriving(self.sk.addConstraint(C("DistanceX", 2, 1, 0, 1, 20.0)), False)
        self.sk.renameConstraint(self.sk.ConstraintCount - 1, "d")
        self._trim(0, 5, 0)
        d = self._get("d")
        point = d.Second
        self.assertEqual(self._points(), [2, point])
        self.assertTrue(self._on((point, 1), 0))
        self.assertFalse(any(c.Type == "Coincident" and point in (c.First, c.Second) for c in self.sk.Constraints))

    # An end held on an axis by a Point on object: the orphan stays on the axis.
    def testEndOnAnAxis(self):
        self._add(_ls(0, 4, 30, 10), _ls(10, -5, 10, 20))
        self.sk.addConstraint([C("Block", 1), C("PointOnObject", 0, 1, -2)])
        self._named(x=C("DistanceX", -1, 1, 0, 2, 30.0), y=C("DistanceY", -1, 1, 0, 2, 10.0), s=C("DistanceY", -1, 1, 0, 1, 4.0))
        self._trim(0, 5, 5)
        self._healthy(0)
        self._orphan()
        self._set("s", 1)
        self._ends(0, (10, 4), (30, 10))
        self._set("y", 13)
        self._ends(0, (10, 5), (30, 13))

    # Two mirrored lines, the dimensioned and Symmetric ends cut away on one of them and then on both.
    def _mirror(self, height=True):
        self._add(_ls(-25, 0, 25, 0), _ls(15, -5, 8, 30), _ls(-15, -5, -8, 30))
        self.sk.addConstraint([C("Block", 0), C("Symmetric", 1, 1, 2, 1, -2), C("Symmetric", 1, 2, 2, 2, -2)])
        self._named(w=C("DistanceX", -1, 1, 1, 1, 15.0), w2=C("DistanceX", -1, 1, 1, 2, 8.0), yb=C("DistanceY", 1, 1, -1, 1, 5.0))
        if height:
            self._named(yt=C("DistanceY", -1, 1, 1, 2, 30.0))

    def testMirroredLines(self):
        self._mirror()
        self.Doc.recompute()
        self._healthy(0)
        self._trim(1, 14.5, -2.5)
        self._healthy(0)
        self._trim(2, -14.5, -2.5)
        self._healthy(0)
        self.assertEqual(len([c for c in self.sk.Constraints if c.Type == "Symmetric"]), 2)
        for w, w2 in ((18, 8), (18, 4), (10, 9), (15, 8)):
            self._set("w", w)
            self._set("w2", w2)
            x = w + (w2 - w) / 7.0
            self._ends(1, (x, 0), (w2, 30))
            self._ends(2, (-x, 0), (-w2, 30))

    # The twin with the top height free: the pieces stay mirrored.
    def testMirroredLinesUnderConstrained(self):
        self._mirror(height=False)
        self.Doc.recompute()
        self._healthy(1)
        self._trim(1, 14.5, -2.5)
        self._trim(2, -14.5, -2.5)
        self._healthy(1)
        for w in (15.5, 16.5, 15.0):
            self._set("w", w)
            a, b = self.sk.Geometry[1], self.sk.Geometry[2]
            for p, q in ((a.StartPoint, b.StartPoint), (a.EndPoint, b.EndPoint)):
                self.assertAlmostEqual(p.x, -q.x, delta=TOL)
                self.assertAlmostEqual(p.y, q.y, delta=TOL)
            self.assertAlmostEqual(a.EndPoint.x, 8.0, delta=TOL)
            self.assertGreater(a.EndPoint.y, 20.0, "the piece flipped")

    # Two points kept level (Horizontal between points), one of them cut away.
    def testPointsKeptLevel(self):
        ids = self._add(_ls(15, -5, 8, 30), _ls(-25, 0, 25, 0), _ls(30, -5, 40, 10))
        self.sk.addConstraint([C("Block", ids[1]), C("Horizontal", ids[0], 1, ids[2], 1)])
        self._named(
            x=C("DistanceX", -1, 1, 0, 1, 15.0),
            x2=C("DistanceX", -1, 1, 0, 2, 8.0),
            y2=C("DistanceY", -1, 1, 0, 2, 30.0),
            d=C("DistanceY", 2, 1, -1, 1, 5.0),
        )
        self._trim(0, 14.5, -2.5)
        p = self._orphan()
        self._set("d", 6)
        self.assertAlmostEqual(self.sk.Geometry[p].Y, -6.0, delta=TOL)
        self._ends(0, (15 - 7 * 6 / 36.0, 0), (8, 30))

    # A semicircle by Symmetric(start, end, centre): the cut end must not be made the mirror of the kept one.
    def testSymmetricAboutTheCentre(self):
        self._add(_arc(0, 0, 10, 0, 180), _ls(5, -5, 5, 15))
        self.sk.addConstraint([C("Block", 1), C("Coincident", 0, 3, -1, 1), C("Symmetric", 0, 1, 0, 2, 0, 3)])
        self._named(r=C("Radius", 0, 10.0), y=C("DistanceY", -1, 1, 0, 2, 0.0))
        a = math.radians(30)
        self._trim(0, 10 * math.cos(a), 10 * math.sin(a))
        self._ends(0, (5, math.sqrt(75)), (-10, 0))
        self._set("r", 12)
        self._ends(0, (5, math.sqrt(119)), (-12, 0))

    # -- d. a corner with nothing on it

    # Onshape's row T7: the surviving end stays on the trimmed line.
    def testBareCorner(self):
        self._add(_ls(0, 0, 30, 0), _ls(20, -10, 20, 10), _ls(30, 0, 30, 20))
        self.sk.addConstraint(
            [C("Block", 1), C("Horizontal", 0), C("Coincident", 0, 1, -1, 1), C("Coincident", 0, 2, 2, 1), C("Vertical", 2)]
        )
        self._named(l=C("DistanceY", 2, 1, 2, 2, 20.0))
        self._trim(0, 25, 0)
        self.assertEqual(self._points(), [])
        self.assertTrue(self._on((2, 1), 0))
        self._healthy(1)
        self.sk.moveGeometry(2, 1, V(32, 5, 0), False)
        self.Doc.recompute()
        self.assertAlmostEqual(self.sk.Geometry[2].StartPoint.y, 0.0, delta=TOL)

    # -- constraints that need a curve at the end

    # A slot side cut next to its arc (skeptic X3): the arc stays tangent to the side's line, at its own end.
    def testEndTangentArc(self):
        self._cutLine(_arc(30, 5, 5, -90, 90))
        self.sk.addConstraint(C("Tangent", 0, 2, 2, 1))
        self._named(r=C("Radius", 2, 5.0), cx=C("DistanceX", -1, 1, 2, 3, 30.0))
        self.sk.addConstraint(C("Vertical", 2, 3, 2, 2))
        self.Doc.recompute()
        self._healthy(0)
        self._trim(0, 25, 0)
        self._healthy(0)
        self.assertEqual(self._points(), [])
        for r, cx in ((7, 30), (7, 26), (4, 35), (5, 30)):
            self._set("r", r)
            self._set("cx", cx)
            self._ends(2, (cx, 0), (cx, 2 * r))
            self._ends(0, (0, 0), (20, 0))
            self.assertAlmostEqual(self.sk.Geometry[2].Center.y, r, delta=TOL)

    # A dimension on that corner follows the arc's end.
    def testDimensionOnEndTangentCorner(self):
        self._cutLine(_arc(30, 5, 5, -90, 0))
        self.sk.addConstraint(C("Tangent", 0, 2, 2, 1))
        self._named(r=C("Radius", 2, 5.0), cx=C("DistanceX", -1, 1, 0, 2, 30.0))
        self._trim(0, 25, 0)
        c = self._get("cx")
        self.assertIn((2, 1), [(c.First, c.FirstPos), (c.Second, c.SecondPos)])
        self._set("cx", 34)
        arc = self.sk.Geometry[2]
        self.assertLess((arc.StartPoint - V(34, 0, 0)).Length, TOL)
        self.assertLess((arc.Center - V(34, 5, 0)).Length, TOL)

    # An end Perpendicular to a circle it ends on: the line still points at the circle's centre.
    def testEndPerpendicularToCurve(self):
        self._add(_ls(0, 0, 30, 0), _ls(20, -10, 20, 10), _circle(40, 0, 10))
        self.sk.addConstraint([C("Block", 1), C("Coincident", 0, 1, -1, 1), C("Perpendicular", 0, 2, 2)])
        self._named(r=C("Radius", 2, 10.0), x=C("DistanceX", -1, 1, 2, 3, 40.0), y=C("DistanceY", -1, 1, 2, 3, 0.0))
        self.Doc.recompute()
        self._healthy(0)
        self._trim(0, 25, 0)
        self._healthy(0)
        self._set("y", 6)
        self._ends(0, (0, 0), (20, 3))
        self._set("r", 12)
        self._ends(0, (0, 0), (20, 3))

    # Two arcs of one circle joined end to end by a Tangent (Split's joint): nothing becomes redundant.
    def testEndTangentArcsOfOneCircle(self):
        self._add(_arc(0, 0, 10, 0, 90), _arc(0, 0, 10, 90, 180), _ls(4, -5, 4, 15))
        self.sk.addConstraint([C("Block", 2), C("Coincident", 0, 3, -1, 1), C("Coincident", 1, 3, 0, 3)])
        self.sk.addConstraint(C("Tangent", 0, 2, 1, 1))
        self._named(r=C("Radius", 0, 10.0))
        a = math.radians(80)
        self._trim(0, 10 * math.cos(a), 10 * math.sin(a))
        self._set("r", 12)
        self.assertAlmostEqual(self.sk.Geometry[0].Radius, 12.0, delta=TOL)
        self.assertAlmostEqual(self.sk.Geometry[1].Radius, 12.0, delta=TOL)

    # -- arcs

    # An arc dimensioned at an end that is cut away (skeptic X5).
    def testArcEnd(self):
        self._add(_arc(0, 0, 10, 30, 150), _ls(5, -15, 5, 15))
        self.sk.addConstraint([C("Block", 1), C("Coincident", 0, 3, -1, 1)])
        self._named(r=C("Radius", 0, 10.0), ys=C("DistanceY", -1, 1, 0, 1, 5.0), ye=C("DistanceY", -1, 1, 0, 2, 5.0))
        self._trim(0, 10 * math.cos(0.7), 10 * math.sin(0.7))
        self._healthy(0)
        p = self._orphan()
        self._set("ys", 3)
        self.assertAlmostEqual(self.sk.Geometry[p].Y, 3.0, delta=TOL)
        self._ends(0, (5, math.sqrt(75)), (-math.sqrt(75), 5))
        self._set("r", 12)
        self._ends(0, (5, math.sqrt(119)), (-math.sqrt(119), 5))

    def testEllipseArcEnd(self):
        e = Part.Ellipse(V(0, 0, 0), 20, 10)
        self._add(Part.ArcOfEllipse(e, math.radians(30), math.radians(150)), _ls(5, -15, 5, 15))
        self.sk.exposeInternalGeometry(0)
        n = len(self._points())
        self.sk.addConstraint([C("Block", 1), C("Coincident", 0, 3, -1, 1)])
        self._named(ys=C("DistanceY", -1, 1, 0, 1, 5.0))
        self.Doc.recompute()
        self._healthy()
        dof = self.sk.DoF
        self._trim(0, 20 * math.cos(1.0), 10 * math.sin(1.0))
        self._healthy(dof)
        self.assertEqual(len(self._points()), n + 1)
        self._get("ys")
        self._set("ys", 4)

    # -- names, expressions, indices, undo, files

    def testNameExpressionAndIndex(self):
        self._add(_ls(0, 0, 30, 0), _ls(20, -10, 20, 10))
        # before the Horizontal, which every trim writes again at the end of the list
        self.sk.addConstraint([C("Block", 1), C("Coincident", 0, 1, -1, 1)])
        self._named(first=C("DistanceX", -1, 1, 0, 2, 30.0))
        self.sk.addConstraint(C("Horizontal", 0))
        i = self._index("first")
        varset = self.Doc.addObject("App::VarSet", "VarSet")
        varset.addProperty("App::PropertyLength", "X")
        varset.X = 30
        self.sk.setExpression(".Constraints.first", "VarSet.X")
        self._trim(0, 25, 0)
        self.assertEqual(self._index("first"), i, "the dimension moved in the list")
        self.assertEqual(self.sk.ExpressionEngine, [(".Constraints.first", "VarSet.X")])
        varset.X = 42
        self.Doc.recompute()
        self.assertAlmostEqual(self.sk.Geometry[self._orphan()].X, 42.0, delta=TOL)

    def testReferenceDimensionStaysReference(self):
        self._cutLine()
        self._named(ref=C("DistanceX", -1, 1, 0, 2, 30.0))
        self.sk.setDriving(self._index("ref"), False)
        self._trim(0, 25, 0)
        self.assertFalse(self._get("ref").Driving)
        self.assertAlmostEqual(self.sk.Geometry[self._orphan()].X, 30.0, delta=TOL)

    def _snap(self):
        return (
            [(c.Type, c.First, c.FirstPos, c.Second, c.SecondPos, c.Third, c.ThirdPos, c.Value, c.Name, c.Driving) for c in self.sk.Constraints],
            [(g.TypeId, g.toShape().exportBrepToString()) for g in self.sk.Geometry],
        )

    def testUndoRedo(self):
        self._cutLine()
        self._named(x=C("DistanceX", -1, 1, 0, 2, 30.0))
        self.Doc.recompute()
        before = self._snap()
        self.Doc.openTransaction("Trim")
        self.sk.trim(0, V(25, 0, 0))
        self.Doc.commitTransaction()
        self.Doc.recompute()
        after = self._snap()
        self.assertNotEqual(before, after)
        for _ in range(2):
            self.Doc.undo()
            self.Doc.recompute()
            self.assertEqual(self._snap(), before)
            self.Doc.redo()
            self.Doc.recompute()
            self.assertEqual(self._snap(), after)
        self._set("x", 33)

    # A saved, trimmed sketch opens and recomputes to the same result, and its orphan is still known as one.
    def testSavedAndReopened(self):
        self._cutLine()
        self._named(x=C("DistanceX", -1, 1, 0, 2, 30.0))
        self._trim(0, 25, 0)
        snap = self._snap()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "trimmed.FCStd")
            self.Doc.saveAs(path)
            App.closeDocument(self.Doc.Name)
            self.Doc = App.openDocument(path)
            self.sk = self.Doc.getObject("Sketch")
            self.sk.touch()
            self.Doc.recompute()
            self.assertEqual(self._snap(), snap)
            self.sk.delGeometries([0])
            self.assertEqual(self._points(), [])

    # -- a second cut, and the clean-up

    # The kept piece is cut again, at the same side and in the middle: the orphan stays on its line.
    def testCutAgain(self):
        self._add(_ls(0, 0, 40, 20), _ls(30, -10, 30, 30), _ls(20, -10, 20, 30), _ls(5, -10, 5, 30), _ls(10, -10, 10, 30))
        self.sk.addConstraint([C("Block", i) for i in (1, 2, 3, 4)] + [C("Coincident", 0, 1, -1, 1)])
        self._named(x=C("DistanceX", -1, 1, 0, 2, 40.0), y=C("DistanceY", -1, 1, 0, 2, 20.0))
        self._trim(0, 35, 17.5)
        self._trim(0, 25, 12.5)
        self._healthy(0)
        self.assertEqual(len(self._points()), 1)
        self._trim(0, 7.5, 3.75)
        self._healthy(0)
        self.assertEqual(len(self._points()), 1)
        self._set("y", 28)
        lines = [g for g in self.sk.Geometry if isinstance(g, Part.LineSegment) and abs(g.StartPoint.x - g.EndPoint.x) > 1]
        self.assertEqual(len(lines), 2)
        for g in lines:
            for p in (g.StartPoint, g.EndPoint):
                self.assertAlmostEqual(p.y, 0.7 * p.x, delta=TOL)

    # An end that carries only the tie an earlier cut gave it leaves no point when it is cut away in turn
    # (Onshape's row T1); one the user put on a line does.
    def testCuttingBackStepByStep(self):
        self._add(_ls(0, 0, 40, 0), _circle(30, 0, 5), _ls(15, -10, 15, 10), _ls(8, -10, 8, 10))
        self.sk.addConstraint([C("Block", i) for i in (1, 2, 3)] + [C("Coincident", 0, 1, -1, 1), C("Horizontal", 0)])
        for x in (38, 30, 20, 10):
            self._trim(0, x, 0)
            self.assertEqual(self._points(), [])
            self._healthy(0)
        self._ends(0, (0, 0), (8, 0))
        self.sk.delGeometry(3)
        self.sk.addGeometry(_ls(8, -10, 8, 10))
        self.sk.addConstraint([C("Block", 3), C("PointOnObject", 0, 2, 3)])
        self.sk.addGeometry(_ls(4, -10, 4, 10))
        self.sk.addConstraint(C("Block", 4))
        self._trim(0, 6, 0)
        self._orphan()

    # An angle at the removed point survives a second cut of the same end.
    def testAngleAtTheOrphanSurvivesASecondCut(self):
        self._cutLine(_circle(30, 10, 10), _ls(12, -10, 12, 10))
        self.sk.addConstraint([C("Block", 3), C("PointOnObject", 0, 2, 2)])
        self._named(a=C("AngleViaPoint", 0, 2, 0, 2, 0.0))
        self._named(r=C("Radius", 2, 10.0), cx=C("DistanceX", -1, 1, 2, 3, 30.0))
        self.Doc.recompute()
        dof = self.sk.solve() or self.sk.DoF
        self._trim(0, 25, 0)
        self.assertEqual(self.sk.DoF, dof)
        self._trim(0, 16, 0)
        self._get("a")
        self.assertEqual(self.sk.DoF, dof)

    # A line drawn to the orphan is the user's: deleting the orphan and then the trimmed line leaves it.
    def testLineDrawnToTheOrphanStays(self):
        self._cutAndDimensioned()
        ln = self.sk.addGeometry(_ls(30, 0, 40, 9))
        self.sk.addConstraint(C("Coincident", ln, 1, self._orphan(), 1))
        self.sk.delGeometry(self._orphan())
        self.assertIn("x", self._names())
        self.sk.delGeometries([0])
        self.Doc.recompute()
        self.assertTrue(any((g.EndPoint - V(40, 9, 0)).Length < 1 for g in self.sk.Geometry))
        self.assertEqual(len(self.sk.Geometry), 3)

    def testJoinTakesTheOrphan(self):
        self._add(_ls(0, 0, 30, 0), _ls(20, -10, 20, 10), _ls(0, 0, -10, 5))
        self.sk.addConstraint([C("Block", 1), C("Coincident", 0, 1, 2, 1)])
        self._named(x=C("DistanceX", -1, 1, 0, 2, 30.0))
        self._trim(0, 25, 0)
        self._orphan()
        self.sk.join(0, 1, 2, 1)
        self.Doc.recompute()
        self.assertFalse(any(abs(g.X - 30) < 1e-6 for g in self.sk.Geometry if isinstance(g, Part.Point)))

    def _cutAndDimensioned(self):
        self._cutLine(_ls(-5, 30, 5, 30))
        self._named(x=C("DistanceX", -1, 1, 0, 2, 30.0))
        self._trim(0, 25, 0)
        self._orphan()

    # An Angle at the end's line sense stays on the line: it alone leaves no point when that end is cut again.
    def testAngleOnTheLineLeavesNoPoint(self):
        self._add(_ls(0, 0, 30, 0), _ls(20, -10, 20, 10), _ls(10, -10, 10, 10), _ls(0, 0, 0, 20))
        self.sk.addConstraint([C("Block", i) for i in (1, 2, 3)])
        self._trim(0, 25, 0)
        self._named(a=C("Angle", 0, 2, 3, 1, -math.pi / 2))
        self.Doc.recompute()
        self._trim(0, 15, 0)
        self._get("a")
        self.assertEqual(self._points(), [])

    # delGeometry takes exactly one index away, so a script's loop over indices stays right.
    def testDelGeometryDeletesOne(self):
        self._cutAndDimensioned()
        n = len(self.sk.Geometry)
        self.sk.delGeometry(0)
        self.assertEqual(len(self.sk.Geometry), n - 1)
        self.assertEqual(len(self._points()), 1)

    # Deleting the kept piece deletes the point and its dimension, as does a trim with nothing left to cut at.
    def testDeletingThePieceDeletesThePoint(self):
        def trimWhole():
            self.sk.delGeometries([1])  # the cutter
            self.sk.trim(0, V(10, 0, 0))

        for left, call in ((2, lambda: self.sk.delGeometries([0])), (1, trimWhole)):
            self._cutAndDimensioned()
            call()
            self.Doc.recompute()
            self.assertEqual(self._points(), [])
            self.assertNotIn("x", self._names())
            self.assertEqual(len(self.sk.Geometry), left)
            self._healthy()
            self.sk.deleteAllGeometry()

    # A point the user put on the line is not taken for one Trim left.
    def testUsersPointStays(self):
        self._cutAndDimensioned()
        p = self.sk.addGeometry(Part.Point(V(10, 0, 0)), True)
        self.sk.addConstraint(C("PointOnObject", p, 1, 0))
        self.sk.delGeometries([0])
        self.Doc.recompute()
        points = self._points()
        self.assertEqual(len(points), 1)
        self.assertAlmostEqual(self.sk.Geometry[points[0]].X, 10.0, delta=TOL)

    # Deleting a dimension by index never renumbers the geometry.
    def testDeletingTheDimensionKeepsIndices(self):
        self._cutAndDimensioned()
        n = len(self.sk.Geometry)
        self.sk.delConstraint(self._index("x"))
        self.assertEqual(len(self.sk.Geometry), n)

    # -- g. a corner cut off by a slanted line whose own end is dimensioned

    # A rectangle at the origin, its far corner cut off by a line at `q` from the origin (normal at 55 degrees);
    # the line's right end, 32 along it, is dimensioned from the origin and is cut away.
    # `nudge` (relative) moves the drawn ends as rounding on another machine would.
    def _cutCorner(self, w=44.0, h=26.0, q=43.0, nudge=0.0, seed=0):
        noise = random.Random(seed)

        def line(*ends):
            return _ls(*(v * (1 + nudge * noise.uniform(-1, 1)) for v in ends))

        c, s = math.cos(math.radians(55)), math.sin(math.radians(55))
        self._add(
            line(0, 0, w, 0), line(w, 0, w, h), line(w, h, 0, h), line(0, h, 0, 0),
            line(q * c + 32 * s, q * s - 32 * c, q * c - 32 * s, q * s + 32 * c),
        )
        self.sk.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
        self.sk.addConstraint(
            [C("Horizontal", 0), C("Horizontal", 2), C("Vertical", 1), C("Vertical", 3), C("Coincident", 0, 1, -1, 1)]
        )
        self._named(
            w=C("Distance", 0, 1, 0, 2, w),
            q=C("Distance", -1, 1, 4, q),
            ang=C("Angle", 4, math.radians(145)),
            far=C("Distance", -1, 1, 4, 1, math.hypot(q, 32)),
        )
        self._trim(1, w, h - 0.2)
        self._trim(2, w - 0.2, h)
        self._trim(4, q * c + 31 * s, q * s - 31 * c)
        self._trim(4, q * c - 31 * s, q * s + 31 * c)
        return c, s

    # Both edges of the corner are cut back to the line: only the dimensioned end leaves a point (oracle row T1),
    # none is left where the corner was.
    def testCornerCutFromBothSidesLeavesNoPoint(self):
        c, s = self._cutCorner()
        point = self.sk.Geometry[self._orphan()]
        self.assertAlmostEqual(math.hypot(point.X, point.Y), math.hypot(43, 32), delta=TOL)

    # Three lines from one point, all cut back by a fourth: Trim's own ties pass from end to end and leave no
    # point behind with the last one.
    def testThreeLinesCutBackLeaveNoPoint(self):
        self._add(_ls(0, 0, 30, 5), _ls(0, 0, 28, 14), _ls(0, 0, 22, 24), _ls(12, -5, 3, 20))
        self.sk.addConstraint([C("Coincident", 0, 1, 1, 1), C("Coincident", 1, 1, 2, 1), C("Block", 3)])
        for geo, x, y in ((0, 3.0, 0.5), (1, 2.8, 1.4), (2, 2.2, 2.4)):
            self._trim(geo, x, y)
            self.assertEqual(self._points(), [])
        self.assertEqual(len(self.sk.Geometry), 4)

    # The width goes under the point where the slanted line met the top edge: in one step the slanted edge would
    # shrink to nothing on the way. The top edge's height is free, so the edit has a solution: it is found, with
    # the dimension on the cut-away end kept.
    def testLargeEditWithADimensionedCutEnd(self):
        for width in (34.0, 31.0):
            c, s = self._cutCorner()
            self._set("w", width)
            self._healthy()
            line = self.sk.Geometry[4]
            for p in (line.StartPoint, line.EndPoint):
                self.assertAlmostEqual(p.x * c + p.y * s, 43.0, delta=1e-5)
            self.assertAlmostEqual(line.StartPoint.x, width, delta=1e-5)
            # past the edited side: the line is turned round, its upper end stays (ops#1523)
            self.assertAlmostEqual(line.EndPoint.x, (43.0 - 26.0 * s) / c, delta=1e-5)
            self.assertAlmostEqual(self._get("far").Value, math.hypot(43, 32), delta=TOL)
            point = self.sk.Geometry[self._points()[-1]]
            self.assertAlmostEqual(math.hypot(point.X, point.Y), math.hypot(43, 32), delta=1e-5)
            self.sk.deleteAllGeometry()

    # The same edit from starts that differ by rounding, and at other widths: that used to decide whether the edit was
    # refused, since the solver could shrink the slanted edge to a point and the edited width was then left out.
    def testLargeEditDoesNotDependOnRounding(self):
        for width in (36.0, 34.0, 31.0, 30.0):
            for seed, nudge in enumerate((0.0, 1e-12, 1e-12, 1e-11, 1e-10, 1e-10, 1e-9, 1e-9)):
                with self.subTest(width=width, seed=seed, nudge=nudge):
                    c, s = self._cutCorner(nudge=nudge, seed=seed)
                    self._set("w", width)
                    line, point = self.sk.Geometry[4], self.sk.Geometry[-1]
                    self.assertAlmostEqual(line.StartPoint.x, width, delta=1e-5)
                    # turned round, its upper end stays (ops#1523)
                    self.assertAlmostEqual(line.EndPoint.x, (43.0 - 26.0 * s) / c, delta=1e-5)
                    self.assertGreater(line.length(), 1e-3)
                    self.assertAlmostEqual(math.hypot(point.X, point.Y), math.hypot(43, 32), delta=1e-5)
                self.sk.deleteAllGeometry()

    # Two horizontal lines made perpendicular can only be met by a line of no length. The constraint is left out, and
    # the lines keep their lengths: in a sketch with no point left by Trim, and beside one where that point's line
    # could be solved on its own.
    def testConflictBesideADimensionedCutEndIsStillNamed(self):
        for cut in (False, True):
            with self.subTest(cut=cut):
                if cut:
                    self._cutCorner()
                    self.assertEqual(self.sk.solve(), 0)
                corner = [(g.StartPoint, g.EndPoint) for g in self.sk.Geometry if hasattr(g, "EndPoint")]
                a, b = self._add(_ls(60, 0, 70, 0), _ls(60, 5, 72, 5))
                self.sk.addConstraint([C("Horizontal", a), C("Horizontal", b)])
                self.assertEqual(self.sk.solve(), 0)
                self.sk.addConstraint(C("Perpendicular", a, b))
                self.sk.solve()
                self.Doc.recompute()
                self.assertNotEqual(list(self.sk.ConflictingConstraints), [])
                self.assertAlmostEqual(self.sk.Geometry[a].length(), 10, delta=1e-5)
                self.assertAlmostEqual(self.sk.Geometry[b].length(), 12, delta=1e-5)
                for (start, end), g in zip(corner, self.sk.Geometry):
                    self.assertLess(g.StartPoint.distanceToPoint(start), 1e-6)
                    self.assertLess(g.EndPoint.distanceToPoint(end), 1e-6)
                self.sk.deleteAllGeometry()

    # A dimension no geometry can meet is still refused: the line cannot be further off than the dimensioned point.
    def testImpossibleEditWithADimensionedCutEndIsRefused(self):
        self._cutCorner()
        self.sk.setDatum(self._index("q"), App.Units.Quantity("54 mm"))
        self.assertNotEqual(self.sk.solve(), 0)
        self.assertNotEqual(list(self.sk.ConflictingConstraints), [])

    # The retry without the points solves from another start than the drawing. What the sketch says of itself after it
    # (the degrees of freedom, the repeats, a reference dimension) is that solve's, as a solve of the result says it.
    def testRetrySaysWhatItSolved(self):
        for width in (36.0, 34.0, 31.0, 30.0):
            with self.subTest(width=width):
                self._cutCorner()
                self._named(ref=C("Distance", 4, 1, 4, 2, self.sk.Geometry[4].length()))
                self.sk.setDriving(self._index("ref"), False)
                self.sk.setDatum(self._index("w"), App.Units.Quantity(width, App.Units.Length))
                # read before anything solves again
                said = (self.sk.DoF, list(self.sk.RedundantConstraints), list(self.sk.ConflictingConstraints))
                self.assertAlmostEqual(self._get("ref").Value, self.sk.Geometry[4].length(), delta=1e-6)
                self._healthy()
                self.assertEqual(
                    said, (self.sk.DoF, list(self.sk.RedundantConstraints), list(self.sk.ConflictingConstraints))
                )
            self.sk.deleteAllGeometry()

    # An edit no geometry can meet (the line further off than the dimensioned point): the sketch stays as drawn, and a
    # reference dimension with the drawing's value, not one of the tried solutions'.
    def testRefusedEditKeepsTheReference(self):
        self._cutCorner()
        self._named(ref=C("Distance", 4, 1, 4, 2, self.sk.Geometry[4].length()))
        self.sk.setDriving(self._index("ref"), False)
        self.assertEqual(self.sk.solve(), 0)
        self.sk.setDatum(self._index("q"), App.Units.Quantity("54 mm"))
        self.assertNotEqual(list(self.sk.ConflictingConstraints), [])
        self.assertAlmostEqual(self._get("ref").Value, self.sk.Geometry[4].length(), delta=1e-6)
