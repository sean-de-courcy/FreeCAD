# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH, ops#1523: a changed dimension that moves the ends of a line with an Angle past each other. The Angle
# has a direction, so the line can't turn round, and the solver used to stop at a line of almost no length, at some
# other length, or refuse the edit, by rounding. The line keeps its length and what is free moves instead.
import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V, C = App.Vector, Sketcher.Constraint
TOL = 1e-5


def _ls(x1, y1, x2, y2):
    return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))


class TestSketchEdgeThroughZero(unittest.TestCase):
    Q = 43.0  # the slanted line's distance from the origin
    CO, SI = math.cos(math.radians(55)), math.sin(math.radians(55))

    def setUp(self):
        self.Doc = App.newDocument("EdgeThroughZero")
        self.Doc.UndoMode = 1
        self.sk = self.Doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.Doc.Name)

    # -- helpers

    def _named(self, **cons):
        for name, c in cons.items():
            self.sk.renameConstraint(self.sk.addConstraint(c), name)

    def _index(self, name):
        return [i for i, c in enumerate(self.sk.Constraints) if c.Name == name][0]

    def _set(self, name, value, unit="mm"):
        self.sk.setDatum(self._index(name), App.Units.Quantity("{!r} {}".format(value, unit)))
        self.Doc.recompute()
        self._healthy()

    def _healthy(self):
        self.assertEqual(self.sk.solve(), 0)
        for name in ("RedundantConstraints", "ConflictingConstraints", "MalformedConstraints"):
            self.assertEqual(list(getattr(self.sk, name)), [])

    def _signed(self, geo, degrees):
        g = self.sk.Geometry[geo]
        d = g.EndPoint - g.StartPoint
        a = math.radians(degrees)
        self.assertAlmostEqual(d.y * math.cos(a) - d.x * math.sin(a), 0.0, delta=TOL)
        return d.x * math.cos(a) + d.y * math.sin(a)

    # the top end of the slanted line, and its signed length, for a width and a height
    def _expected(self, w, h):
        return (h - (self.Q - w * self.CO) / self.SI) / self.CO

    # A rectangle (0, 0)-(44, 26) with its upper right corner cut by a line at 55 + 90 degrees, 43 from the origin.
    # The width is dimensioned, the height free. No Trim: the shape is drawn as it is.
    def _corner(self, w=44.0, h=26.0):
        right, top = (self.Q - w * self.CO) / self.SI, (self.Q - h * self.SI) / self.CO
        for ends in ((0, 0, w, 0), (w, 0, w, right), (w, right, top, h), (top, h, 0, h), (0, h, 0, 0)):
            self.sk.addGeometry(_ls(*ends))
        self.sk.addConstraint([C("Coincident", i, 2, (i + 1) % 5, 1) for i in range(5)])
        self.sk.addConstraint(
            [C("Horizontal", 0), C("Horizontal", 3), C("Vertical", 1), C("Vertical", 4), C("Coincident", 0, 1, -1, 1)]
        )
        self._named(
            w=C("Distance", 0, 1, 0, 2, w),
            q=C("Distance", -1, 1, 2, self.Q),
            ang=C("Angle", 2, math.radians(145)),
        )
        self.Doc.recompute()
        self._healthy()

    def _height(self):
        return self.sk.Geometry[4].StartPoint.y

    def _onLine(self):
        g = self.sk.Geometry[2]
        for p in (g.StartPoint, g.EndPoint):
            self.assertAlmostEqual(p.x * self.CO + p.y * self.SI, self.Q, delta=TOL)

    # -- the edit

    def testKeepsItsLength(self):
        length = self._expected(44, 26)
        for w in (37.5, 36.0, 34.0, 34.001, 31.0):
            with self.subTest(width=w):
                self._corner()
                self.assertLess(self._expected(w, 26), 0)
                self._set("w", w)
                self._onLine()
                self.assertAlmostEqual(self._signed(2, 145), length, delta=TOL)
                self.assertAlmostEqual(self.sk.Geometry[2].StartPoint.x, w, delta=TOL)
                self.assertAlmostEqual(self._expected(w, self._height()), length, delta=TOL)
            self.sk.deleteAllGeometry()

    # Short but right: the ends come close and don't pass each other, and nothing else moves.
    def testShortEdgeStays(self):
        for w in (43.0, 40.0, 38.0, 37.85):
            with self.subTest(width=w):
                self._corner()
                self.assertGreater(self._expected(w, 26), 0)
                self._set("w", w)
                self.assertAlmostEqual(self._signed(2, 145), self._expected(w, 26), delta=TOL)
                self.assertAlmostEqual(self._height(), 26.0, delta=TOL)
            self.sk.deleteAllGeometry()

    def testInSteps(self):
        self._corner()
        w, last = 44.0, self._expected(44, 26)
        while w > 31:
            w -= 1.0
            wanted = self._expected(w, self._height())
            last = wanted if wanted > 0 else last
            self._set("w", w)
            self.assertAlmostEqual(self._signed(2, 145), last, delta=TOL)
        self._set("w", 44.0)
        self.assertGreater(self._signed(2, 145), 1.0)

    # Drawn so that the ends meet exactly halfway.
    def testMeetsHalfway(self):
        self._corner()
        length = self._expected(44, 26)
        self._set("w", 44.0 - 2 * length * self.SI)
        self.assertAlmostEqual(self._signed(2, 145), length, delta=TOL)

    def testUndoRecomputeAndReopen(self):
        self._corner()
        self._set("w", 34.0)
        before = [(g.StartPoint, g.EndPoint) for g in self.sk.Geometry]
        self.sk.touch()
        self.Doc.recompute()
        path = os.path.join(tempfile.mkdtemp(), "edge.FCStd")
        self.Doc.saveAs(path)
        App.closeDocument(self.Doc.Name)
        self.Doc = App.openDocument(path)
        self.sk = self.Doc.getObject("Sketch")
        self.sk.touch()
        self.Doc.recompute()
        self._healthy()
        for g, (start, end) in zip(self.sk.Geometry, before):
            self.assertLess((g.StartPoint - start).Length, 1e-7)
            self.assertLess((g.EndPoint - end).Length, 1e-7)

    # A reference dimension on the line reads the kept length.
    def testReferenceLength(self):
        self._corner()
        self._named(ref=C("Distance", 2, 7.0))
        self.sk.setDriving(self._index("ref"), False)
        self.assertAlmostEqual(self._signed(2, 145), 7.0, delta=TOL)
        self._set("w", 34.0)
        self.assertAlmostEqual(self._signed(2, 145), 7.0, delta=TOL)
        self.assertAlmostEqual(self.sk.Constraints[self._index("ref")].Value, 7.0, delta=TOL)

    # Both upper corners cut, mirrored: both lines pass zero in the same edit.
    def testTwoLinesAtOnce(self):
        w, h = 88.0, 26.0
        right, top = (self.Q - 44 * self.CO) / self.SI, (self.Q - h * self.SI) / self.CO
        points = [(-44, 0), (44, 0), (44, right), (top, h), (-top, h), (-44, right)]
        for i, p in enumerate(points):
            self.sk.addGeometry(_ls(*p, *points[(i + 1) % 6]))
        self.sk.addConstraint([C("Coincident", i, 2, (i + 1) % 6, 1) for i in range(6)])
        self.sk.addConstraint([C("Horizontal", 0), C("Horizontal", 3), C("Vertical", 1), C("Vertical", 5)])
        self.sk.addConstraint([C("Symmetric", 0, 1, 0, 2, -1, 1)])
        self._named(
            w=C("Distance", 0, 1, 0, 2, w),
            q=C("Distance", -1, 1, 2, self.Q),
            p=C("Distance", -1, 1, 4, self.Q),
            a=C("Angle", 2, math.radians(145)),
            b=C("Angle", 4, math.radians(-145)),
        )
        self._healthy()
        self._set("w", 68.0)
        for geo, angle in ((2, 145), (4, -145)):
            self.assertAlmostEqual(self._signed(geo, angle), self._expected(44, 26), delta=TOL)

    # -- edits that are not one of these

    # The length is dimensioned: the constraints decide, as before.
    def testDimensionedLength(self):
        self._corner()
        self._named(length=C("Distance", 2, self._expected(44, 26)))
        self._set("w", 34.0)
        self.assertAlmostEqual(self._signed(2, 145), self._expected(44, 26), delta=TOL)
        self._set("length", 3.0)
        self.assertAlmostEqual(self._signed(2, 145), 3.0, delta=TOL)

    # A line turned by its own Angle, and one turned by its neighbour's.
    def testTurnedByMoreThanARightAngle(self):
        self.sk.addGeometry(_ls(0, 0, 10, 0))
        self.sk.addGeometry(_ls(10, 0, 10, 6))
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Coincident", 0, 2, 1, 1)])
        self._named(
            a=C("Angle", 0, 0.0), b=C("Angle", 0, 2, 1, 1, math.radians(90)),
            l=C("Distance", 0, 10.0), k=C("Distance", 1, 6.0),
        )
        self._healthy()
        for angle in (120.0, -100.0):
            self._set("a", angle, "deg")
            self.assertAlmostEqual(self._signed(0, angle), 10.0, delta=TOL)
            self.assertAlmostEqual(self.sk.Geometry[1].length(), 6.0, delta=TOL)

    # A chord of a circle at a given Angle: pushed out it gets short along the curve, but its ends never pass. One whole
    # linear step overshoots.
    def testChordOfACircle(self):
        for d in (15.0, 19.0, 19.9, 19.99):
            with self.subTest(distance=d):
                x = math.sqrt(400 - 25)
                self.sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 20))
                self.sk.addGeometry(_ls(-x, 5, x, 5))
                self.sk.addConstraint(
                    [C("Coincident", 0, 3, -1, 1), C("PointOnObject", 1, 1, 0), C("PointOnObject", 1, 2, 0)]
                )
                self._named(r=C("Radius", 0, 20.0), a=C("Angle", 1, 0.0), d=C("Distance", -1, 1, 1, 5.0))
                self._healthy()
                self._set("d", d)
                self.assertAlmostEqual(self._signed(1, 0), 2 * math.sqrt(400 - d * d), delta=1e-3)
                self.assertAlmostEqual(self.sk.Geometry[0].Radius, 20.0, delta=TOL)
            self.sk.deleteAllGeometry()

    # The solver moves the dimension's first point and holds the second: so the line gets short, no more. With both
    # points free it would turn, and must not be taken for a line that does.
    def testReferenceOfTheDimensionHeld(self):
        self.sk.addGeometry([Part.Point(V(100, 0, 0)), Part.Point(V(60, 0, 0)), _ls(50, 0, 60, 0)])
        self.sk.addConstraint(
            [C("PointOnObject", 1, 1, -1), C("Coincident", 2, 2, 1, 1), C("Symmetric", -1, 1, 0, 1, 2, 1)]
        )
        self._named(d=C("Distance", 0, 1, 1, 1, 40.0), a=C("Angle", 2, 0.0))
        self._healthy()
        self._set("d", 57.0)
        self.assertAlmostEqual(self.sk.Geometry[1].X, 60.0, delta=TOL)
        self.assertAlmostEqual(self._signed(2, 0), 1.5, delta=TOL)

    def _try(self, name, value):
        try:
            self.sk.setDatum(self._index(name), App.Units.Quantity("{!r} mm".format(value)))
        except ValueError:
            return False
        return True

    # The height can't grow: the top line is blocked, and must not move without a word.
    def testBlockedLineStays(self):
        self._corner()
        self.sk.addGeometry(Part.Point(V(90, 90, 0)), True)
        self.sk.addConstraint(C("Block", 3))
        self._healthy()
        before = self.sk.Geometry[3]
        self._try("w", 34.0)
        after = self.sk.Geometry[3]
        for p, q in ((before.StartPoint, after.StartPoint), (before.EndPoint, after.EndPoint)):
            self.assertLess((p - q).Length, TOL)

    # Kept at its length the edge just fits at 6.2. Narrower it would reach over the left side and turn the top line
    # round: that is not taken (the edit is solved as before, whatever comes of it).
    def testNoOtherLineTurns(self):
        for w, kept in ((8.0, True), (6.2, True), (6.0, False), (5.0, False)):
            with self.subTest(width=w):
                self._corner()
                length = self._signed(2, 145)
                self._try("w", w)
                self.assertEqual(abs(self._signed(2, 145) - length) < TOL, kept)
                if kept:
                    top = self.sk.Geometry[3]
                    self.assertLess(top.EndPoint.x - top.StartPoint.x, 0.0)
            self.sk.deleteAllGeometry()

    # A dimension added to a rough drawing with another value: the drawn length means nothing.
    def testNewDimension(self):
        self._corner()
        length = self._signed(2, 145)
        self.sk.delConstraint(self._index("w"))
        self.sk.renameConstraint(self.sk.addConstraint(C("Distance", 0, 1, 0, 2, 34.0)), "w")
        self.sk.solve()
        self.assertNotAlmostEqual(self._signed(2, 145), length, delta=1e-3)

    # The width comes from a sheet, and the first thing done to the reopened file is to change it.
    def testSheetAfterReopening(self):
        sheet = self.Doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "44 mm")
        sheet.setAlias("A1", "width")
        self.Doc.recompute()
        self._corner()
        self.sk.setExpression("Constraints.w", "Sheet.width")
        self.Doc.recompute()
        length = self._signed(2, 145)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sheet.FCStd")
            self.Doc.saveAs(path)
            App.closeDocument(self.Doc.Name)
            self.Doc = App.openDocument(path)
            self.sk = self.Doc.getObject("Sketch")
            self.Doc.getObject("Sheet").set("A1", "34 mm")
            self.Doc.recompute()
            self.assertAlmostEqual(self.sk.Geometry[2].StartPoint.x, 34.0, delta=TOL)
            self.assertAlmostEqual(self._signed(2, 145), length, delta=TOL)

    # A constraint added to the drawing is no changed dimension: solved as before.
    def testAddedConstraint(self):
        self._corner()
        self.sk.delConstraint(self._index("w"))
        self.sk.addGeometry(Part.Point(V(36, -5, 0)), True)
        self.sk.addConstraint([C("Block", 5)])
        self.sk.addConstraint(C("Vertical", 0, 2, 5, 1))
        self.assertEqual(self.sk.solve(), 0)
        self._onLine()


if __name__ == "__main__":
    unittest.main()
