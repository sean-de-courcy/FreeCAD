# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH, ops#1523: a changed dimension that moves the ends of a line with an Angle past each other. The Angle
# has a direction, so the solver used to stop at a line of almost no length, at some other length, or refuse the
# edit, by rounding. As in Onshape the line turns round instead (its Angle says so: HalfTurn) and the rest stays.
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

    # the slanted line's length for a width and a height, less than zero where it is turned round
    def _expected(self, w, h, q=Q):
        return (h - (q - w * self.CO) / self.SI) / self.CO

    def _half(self, name="ang"):
        return self.sk.Constraints[self._index(name)].HalfTurn

    # the slanted line runs as the width, the height and the distance say; turned or not
    def _edge(self, w, q=Q, h=26.0):
        length = self._expected(w, h, q)
        self.assertAlmostEqual(self._signed(2, 145), length, delta=TOL)
        self.assertAlmostEqual(self.sk.Geometry[2].StartPoint.x, w, delta=TOL)
        self.assertAlmostEqual(self._height(), h, delta=TOL)
        self._onLine(q)
        return length

    def _figure(self):
        return [V(p) for g in self.sk.Geometry for p in (g.StartPoint, g.EndPoint)]

    def _sameFigure(self, before, tol=1e-7):
        for p, q in zip(self._figure(), before, strict=True):
            self.assertLess((p - q).Length, tol)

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

    def _onLine(self, q=Q):
        g = self.sk.Geometry[2]
        for p in (g.StartPoint, g.EndPoint):
            self.assertAlmostEqual(p.x * self.CO + p.y * self.SI, q, delta=TOL)

    # -- the edit

    def testTurnsRound(self):
        for w in (37.5, 36.0, 34.0, 34.001, 31.0, 8.0, 6.2, 6.0, 5.0, 3.0, 1.0):
            with self.subTest(width=w):
                self._corner()
                self.assertFalse(self._half())
                self._set("w", w)
                self.assertLess(self._edge(w), 0)
                self.assertTrue(self._half())
                self.assertAlmostEqual(
                    self.sk.Constraints[self._index("ang")].Value, math.radians(145), delta=1e-12
                )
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
                self.assertFalse(self._half())
            self.sk.deleteAllGeometry()

    # Whichever way a width is reached, it gives the same figure.
    def testInSteps(self):
        self._corner()
        first = self._figure()
        for w in [44.0 - i for i in range(1, 14)] + [5.0, 34.0, 43.0, 34.0, 38.0, 44.0]:
            self._set("w", w)
            self.assertEqual(self._half(), self._edge(w) < 0)
        self._sameFigure(first, 1e-6)

    # Drawn so that the ends meet exactly halfway.
    def testMeetsHalfway(self):
        self._corner()
        length = self._expected(44, 26)
        w = 44.0 - 2 * length * self.SI
        self._set("w", w)
        self.assertAlmostEqual(self._edge(w), -length, delta=TOL)

    def testUndoAndRedo(self):
        self._corner()
        drawn = self._figure()
        self.Doc.openTransaction("width")
        self._set("w", 34.0)
        self.Doc.commitTransaction()
        turned = self._figure()
        for _ in range(2):
            self.Doc.undo()
            self.assertFalse(self._half())
            self._sameFigure(drawn)
            self._healthy()
            self._sameFigure(drawn)
            self.Doc.redo()
            self.assertTrue(self._half())
            self._sameFigure(turned)
            self._healthy()
            self._sameFigure(turned)

    def _reopen(self, folder):
        path = os.path.join(folder, "edge.FCStd")
        self.Doc.saveAs(path)
        App.closeDocument(self.Doc.Name)
        self.Doc = App.openDocument(path)
        self.sk = self.Doc.getObject("Sketch")

    def testRecomputeAndReopen(self):
        self._corner()
        self._set("w", 34.0)
        before = self._figure()
        with tempfile.TemporaryDirectory() as folder:
            for reopen in (False, False, True, True):
                if reopen:
                    self._reopen(folder)
                self.sk.touch()
                self.Doc.recompute()
                self._healthy()
                self.assertTrue(self._half())
                self._sameFigure(before)
            self._set("w", 44.0)
            self.assertFalse(self._half())
            self._edge(44.0)

    # A reference dimension on the line reads its length, turned or not.
    def testReferenceLength(self):
        self._corner()
        self._named(ref=C("Distance", 2, self._expected(44, 26)))
        self.sk.setDriving(self._index("ref"), False)
        self._set("w", 34.0)
        length = self._edge(34.0)
        self.assertAlmostEqual(self.sk.Constraints[self._index("ref")].Value, -length, delta=TOL)

    # Both upper corners cut, mirrored: both lines pass zero in the same edit.
    def testTwoLinesAtOnce(self):
        for between in (False, True):  # the Angles from the bottom side: two of them in one connected part
            with self.subTest(between=between):
                self._twoLinesAtOnce((0,) if between else ())
            self.sk.deleteAllGeometry()

    def _twoLinesAtOnce(self, side):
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
            a=C("Angle", *side, 2, math.radians(145)),
            b=C("Angle", *side, 4, math.radians(-145)),
        )
        self._healthy()
        self._set("w", 68.0)
        for geo, angle in ((2, 145), (4, -145)):
            self.assertAlmostEqual(self._signed(geo, angle), self._expected(34, 26), delta=TOL)
        self.assertTrue(self._half("a") and self._half("b"))
        self.assertAlmostEqual(self.sk.Geometry[3].StartPoint.y, 26.0, delta=TOL)

    # With the height dimensioned too nothing is free, and the turned line is the only solution.
    def testNothingFree(self):
        self._corner()
        self._named(h=C("Distance", 4, 26.0))
        self._healthy()
        for w in (34.0, 5.0, 44.0, 31.0):
            self._set("w", w)
            self.assertEqual(self._half(), self._edge(w) < 0)

    # The Angle between the slanted line and the bottom side, measured from either end of each, or with no ends given.
    def testAngleBetweenTwoLines(self):
        for first, second in ((0, 0), (1, 1), (1, 2), (2, 1), (2, 2)):
            for swapped in (False, True):
                with self.subTest(first=first, second=second, swapped=swapped):
                    self._corner()
                    self.sk.delConstraint(self._index("ang"))
                    value = 145.0 + (180.0 if (first == 2) != (second == 2) else 0.0)
                    if swapped:
                        value = -value
                    value = math.radians(value - 360.0 if value > 180.0 else value + 360.0 if value < -180.0 else value)
                    ends = (0, first, 2, second) if first else (0, 2)
                    if swapped:
                        ends = ends[2:] + ends[:2] if first else (2, 0)
                    self._named(ang=C("Angle", *ends, value))
                    self._healthy()
                    for w in (34.0, 31.0, 44.0, 5.0, 40.0):
                        self._set("w", w)
                        self.assertEqual(self._half(), self._edge(w) < 0)
                    self.assertAlmostEqual(self.sk.Constraints[self._index("ang")].Value, value, delta=1e-12)
                self.sk.deleteAllGeometry()

    # The line's distance from the origin edited, more than doubled too, drawn either way.
    # The height is free and moves with the distance, so the length is the one for the height it takes.
    def testDistanceEdited(self):
        for w, qs in ((34.0, (90.0, 43.0, 40.0, 43.0)), (44.0, (90.0, 43.0, 47.0, 43.0))):
            self._corner()
            self._set("w", w)
            for q in qs:
                with self.subTest(width=w, distance=q):
                    self._set("q", q)
                    self.assertEqual(self._half(), self._edge(w, q, self._height()) < 0)
            self.sk.deleteAllGeometry()

    # The angle edited while the line is turned: it stays turned, and the value stays the one typed.
    def testAngleEditedWhileTurned(self):
        self._corner()
        self._set("w", 34.0)
        self._set("ang", 140.0, "deg")
        self.assertLess(self._signed(2, 140), -1.0)
        self.assertTrue(self._half())
        self.assertAlmostEqual(self.sk.Constraints[self._index("ang")].Value, math.radians(140), delta=1e-12)

    def testExpressionOnTheAngle(self):
        self._corner()
        self.sk.setExpression("Constraints.ang", "140 deg + 5 deg")
        self.Doc.recompute()
        self._set("w", 34.0)
        for _ in range(2):
            self.sk.touch()
            self.Doc.recompute()
            self._healthy()
            self._edge(34.0)
            self.assertTrue(self._half())

    # A reference Angle reads the drawing; made driving again it holds what it reads.
    def testAngleMadeReference(self):
        self._corner()
        self._set("w", 34.0)
        before = self._figure()
        for driving in (False, True):
            self.sk.setDriving(self._index("ang"), driving)
            self._healthy()
            self.assertFalse(self._half())
            self._sameFigure(before, 1e-6)
            value = self.sk.Constraints[self._index("ang")].Value
            self.assertAlmostEqual(math.sin(value), -self.CO, delta=1e-7)
            self.assertAlmostEqual(math.cos(value), self.SI, delta=1e-7)

    # The same before anything is solved in between.
    def testAngleMadeReferenceAndBack(self):
        self._corner()
        self._set("w", 34.0)
        before = self._figure()
        self.sk.setDriving(self._index("ang"), False)
        self.sk.setDriving(self._index("ang"), True)
        self.Doc.recompute()
        self._healthy()
        self._sameFigure(before, 1e-6)

    # The sides held by Parallel and Perpendicular: the check for lines shrunk to meet one knows of the turned line.
    def testSidesByPerpendicular(self):
        for w in (34.0, 12.0, 5.0, 3.0):
            with self.subTest(width=w):
                self._corner()
                old = [i for i, c in enumerate(self.sk.Constraints) if c.Type in ("Horizontal", "Vertical")]
                self.sk.delConstraints(old)
                self.sk.addConstraint(
                    [C("Horizontal", 0), C("Perpendicular", 0, 1), C("Parallel", 1, 4), C("Parallel", 0, 3)]
                )
                self._healthy()
                self._set("w", w)
                self.assertLess(self._edge(w), 0)
                self.assertTrue(self._half())
            self.sk.deleteAllGeometry()

    # What keeps a distance from the line stays on its side of it, as the origin does.
    def testSidesStay(self):
        for offset in (-5.0, 5.0):
            for circle in (False, True):
                with self.subTest(offset=offset, circle=circle):
                    self._corner()
                    q = self.Q + offset
                    at = V(q * self.CO, q * self.SI, 0)
                    if circle:
                        self.sk.addGeometry(Part.Circle(at, V(0, 0, 1), 5))
                        self._named(r=C("Radius", 5, 5.0), t=C("Tangent", 5, 2))
                    else:
                        self.sk.addGeometry(Part.Point(at))
                        self._named(d=C("Distance", 5, 1, 2, 5.0))
                    self._healthy()
                    for w in (34.0, 44.0, 34.0):
                        self._set("w", w)
                        self.assertEqual(self._half(), self._edge(w) < 0)
                        g = self.sk.Geometry[5]
                        p = g.Center if circle else V(g.X, g.Y, 0)
                        self.assertAlmostEqual(p.x * self.CO + p.y * self.SI, q, delta=TOL)
                    self._set("q", 90.0)
                    self.assertEqual(self._half(), self._edge(34.0, 90.0, self._height()) < 0)
                self.sk.deleteAllGeometry()

    # a circle's distance counts from its edge, whether the line passes it by or cuts it
    def testCircleAtADistance(self):
        for offset, distance in ((-7.0, 4.0), (7.0, 4.0), (-2.0, 1.0), (2.0, 1.0)):
            for pinned in (False, True):
                with self.subTest(offset=offset, pinned=pinned):
                    self._corner()
                    q = self.Q + offset
                    self.sk.addGeometry(Part.Circle(V(q * self.CO, q * self.SI, 0), V(0, 0, 1), 3))
                    self._named(r=C("Radius", 5, 3.0), d=C("Distance", 5, 2, distance))
                    if pinned:
                        self._named(cx=C("DistanceX", -1, 1, 5, 3, q * self.CO))
                    self._healthy()
                    for w in (34.0, 44.0, 34.0):
                        self._set("w", w)
                        self.assertEqual(self._half(), self._edge(w) < 0)
                        p = self.sk.Geometry[5].Center
                        self.assertAlmostEqual(p.x * self.CO + p.y * self.SI, q, delta=TOL)
                        self.assertAlmostEqual(p.x, q * self.CO, delta=TOL)
                self.sk.deleteAllGeometry()

    # an arc, beside a line whose Angle is measured from the bottom side; then the line's own distance edited
    def testArcAtADistance(self):
        for offset, distance in ((-7.0, 4.0), (2.0, 1.0)):
            with self.subTest(offset=offset):
                self._corner()
                self.sk.delConstraint(self._index("ang"))
                self._named(ang=C("Angle", 0, 2, math.radians(145)))
                q = self.Q + offset
                circle = Part.Circle(V(q * self.CO, q * self.SI, 0), V(0, 0, 1), 3)
                self.sk.addGeometry(Part.ArcOfCircle(circle, 0.5, 2.5))
                self._named(r=C("Radius", 5, 3.0), d=C("Distance", 5, 2, distance))
                self._healthy()
                for w in (34.0, 44.0, 34.0):
                    self._set("w", w)
                    self.assertEqual(self._half(), self._edge(w) < 0)
                    p = self.sk.Geometry[5].Center
                    self.assertAlmostEqual(p.x * self.CO + p.y * self.SI, q, delta=TOL)
                self._set("q", 90.0)
                self.assertEqual(self._half(), self._edge(34.0, 90.0, self._height()) < 0)
                p = self.sk.Geometry[5].Center
                self.assertAlmostEqual(p.x * self.CO + p.y * self.SI, 90.0 + offset, delta=TOL)
            self.sk.deleteAllGeometry()

    # the distance decides the radius
    def testCircleOfFreeRadiusAtADistance(self):
        self._corner()
        q = self.Q - 9
        self.sk.addGeometry(Part.Circle(V(q * self.CO, q * self.SI, 0), V(0, 0, 1), 5))
        self._named(
            cx=C("DistanceX", -1, 1, 5, 3, q * self.CO),
            cy=C("DistanceY", -1, 1, 5, 3, q * self.SI),
            d=C("Distance", 5, 2, 4.0),
        )
        self._healthy()
        for w in (34.0, 44.0):
            self._set("w", w)
            self._edge(w)
            self.assertAlmostEqual(self.sk.Geometry[5].Radius, 5.0, delta=TOL)

    def testPointOnTheLine(self):
        self._corner()
        self.sk.addGeometry(Part.Point(V(self.Q * self.CO, self.Q * self.SI, 0)))
        self.sk.addConstraint(C("PointOnObject", 5, 1, 2))
        self._healthy()
        for w in (34.0, 44.0):
            self._set("w", w)
            self._edge(w)
            g = self.sk.Geometry[5]
            self.assertAlmostEqual(g.X * self.CO + g.Y * self.SI, self.Q, delta=TOL)

    # -- a turned line in other operations

    def _turned(self):
        self._corner()
        self._set("w", 34.0)

    def testFilletAndTrim(self):
        self._turned()
        g = self.sk.Geometry[2]
        middle = (g.StartPoint + g.EndPoint) * 0.5
        self.sk.fillet(2, 3, middle, V(20, 26, 0), 0.5, True, False)
        self._healthy()
        self.assertTrue(self._half())
        self._onLine()
        self.assertLess(self._signed(2, 145), 0.0)
        self.sk.deleteAllGeometry()

        self._turned()
        cut = middle + V(self.CO, self.SI, 0) * 5
        self.sk.addGeometry(_ls(*(middle - V(self.CO, self.SI, 0) * 5)[:2], *cut[:2]))
        g = self.sk.Geometry[2]
        self.sk.trim(2, (middle + g.EndPoint) * 0.5)
        self._healthy()
        self._onLine()
        self.assertTrue(self._half())
        self.assertLess(self._signed(2, 145), 0.0)

    def testCopyAndMirror(self):
        self._turned()
        before = self._figure()
        self.sk.addCopy([2], V(80, 0, 0))
        self.sk.addSymmetric([2], -2, 0, True)
        self._healthy()
        self._sameFigure(before + self._figure()[len(before):], 1e-6)
        copy, mirrored = 5, 7  # 6: the line that holds the copy's distance
        self.assertAlmostEqual(self._signed(copy, 145), self._signed(2, 145), delta=TOL)
        self.assertAlmostEqual(abs(self._signed(mirrored, 35)), -self._signed(2, 145), delta=TOL)

    # A script can't write the half turn: the value takes it, for the same drawing.
    def testScript(self):
        self._turned()
        before = self._figure()
        commands = "\n".join(self.sk.toPythonCommands())
        self.sk = self.Doc.addObject("Sketcher::SketchObject", "Again")
        names = {"ActiveSketch": self.sk, "App": App, "Part": Part, "Sketcher": Sketcher}
        names["exposeInternalGeometry"] = lambda geo: None  # the commands call it without its object
        exec(commands, names)
        self._healthy()
        self._sameFigure(before, 1e-5)
        self.assertFalse(any(c.HalfTurn for c in self.sk.Constraints))

    # The outline crosses itself: two solids, the rectangle's and the small triangle's.
    def testPad(self):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.addObject(self.sk)
        self._corner()
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = self.sk, 10
        self.Doc.recompute()
        self._set("w", 34.0)
        right, top = (self.Q - 34 * self.CO) / self.SI, (self.Q - 26 * self.SI) / self.CO
        self.assertTrue(pad.isValid())
        self.assertEqual(len(pad.Shape.Solids), 2)
        volume = 10 * (34 * 26 + (right - 26) * (top - 34) / 2)
        self.assertAlmostEqual(pad.Shape.Volume, volume, delta=1e-3)

    # The same in a Body that allows one solid only: the Pad refuses, and the width put back, by Undo or typed,
    # brings the one solid back.
    def testPadOfOneSolidOnly(self):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.AllowCompound = False
        body.addObject(self.sk)
        self._corner()
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = self.sk, 10
        self.Doc.recompute()
        drawn = self._figure()

        def oneSolid():
            self.assertFalse(self._half())
            self._sameFigure(drawn, 1e-6)
            self.assertTrue(pad.isValid(), pad.getStatusString())
            self.assertEqual(len(pad.Shape.Solids), 1)
            self.assertAlmostEqual(pad.Shape.Volume, volume, delta=1e-3)

        volume = pad.Shape.Volume
        oneSolid()
        for undo in (True, False):
            with self.subTest(undo=undo):
                self.Doc.openTransaction("width")
                self._set("w", 34.0)
                self.Doc.commitTransaction()
                self._edge(34.0)
                self.assertTrue(self._half())
                self.assertFalse(pad.isValid())
                self.assertIn("multiple solids", pad.getStatusString())
                if undo:
                    self.Doc.undo()
                    self.Doc.recompute()
                else:
                    self._set("w", 44.0)
                oneSolid()

    # A line drawn against its Angle is still a conflict, before and after reopening: only an edit turns a line.
    def testDrawnAgainstItsAngle(self):
        self.sk.addGeometry(_ls(0, 0, 10, 0))
        self.sk.addConstraint([C("Horizontal", 0), C("Angle", 0, math.pi)])
        self.sk.solve()
        said = [list(getattr(self.sk, n)) for n in ("ConflictingConstraints", "RedundantConstraints")]
        self.assertTrue(any(said))
        with tempfile.TemporaryDirectory() as folder:
            self._reopen(folder)
            self.sk.solve()
            self.assertEqual(
                [list(getattr(self.sk, n)) for n in ("ConflictingConstraints", "RedundantConstraints")], said
            )
            self.assertFalse(self.sk.Constraints[1].HalfTurn)

    # -- edits that are not one of these

    # The length is dimensioned: the constraints decide, as before.
    def testDimensionedLength(self):
        self._corner()
        self._named(length=C("Distance", 2, self._expected(44, 26)))
        self._set("w", 34.0)
        self.assertFalse(self._half())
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

    # Two lines at an Angle to each other that can turn together do so: no line passes through zero length.
    def testPairThatTurnsTogether(self):
        for angle, length in ((100.0, 20.0), (92.0, 30.0), (120.0, 20.0)):
            with self.subTest(angle=angle, length=length):
                a = math.radians(angle)
                x = 50 + length * math.cos(a)
                self.sk.addGeometry([_ls(0, 0, 50, 0), _ls(50, 0, x, length * math.sin(a))])
                self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Coincident", 0, 2, 1, 1)])
                self._named(l=C("Distance", 0, 50.0), a=C("Angle", 0, 1, a), x=C("DistanceX", -1, 1, 1, 2, x))
                self._healthy()
                before = self.sk.Geometry[1]
                self._set("x", x + 4.0)
                self.assertFalse(self._half("a"))
                after = self.sk.Geometry[1]
                self.assertGreater((after.EndPoint - after.StartPoint) * (before.EndPoint - before.StartPoint), 0.0)
                self.assertGreater(after.length(), 1.0)
            self.sk.deleteAllGeometry()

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

    # The top line is blocked, and must not move without a word: the slanted one turns below it.
    def testBlockedLineStays(self):
        self._corner()
        self.sk.addGeometry(Part.Point(V(90, 90, 0)), True)
        self.sk.addConstraint(C("Block", 3))
        self._healthy()
        before = self.sk.Geometry[3]
        self._set("w", 34.0)
        self.assertAlmostEqual(self._signed(2, 145), self._expected(34, 26), delta=TOL)
        after = self.sk.Geometry[3]
        for p, q in ((before.StartPoint, after.StartPoint), (before.EndPoint, after.EndPoint)):
            self.assertLess((p - q).Length, TOL)

    # A dimension added to a rough drawing with another value: the drawing says nothing about the way there.
    def testNewDimension(self):
        self._corner()
        self.sk.delConstraint(self._index("w"))
        self.sk.renameConstraint(self.sk.addConstraint(C("Distance", 0, 1, 0, 2, 34.0)), "w")
        self.sk.solve()
        self.assertFalse(self._half())

    # The width comes from a sheet, and the first thing done to the reopened file is to change it.
    def testSheetAfterReopening(self):
        sheet = self.Doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "44 mm")
        sheet.setAlias("A1", "width")
        self.Doc.recompute()
        self._corner()
        self.sk.setExpression("Constraints.w", "Sheet.width")
        self.Doc.recompute()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sheet.FCStd")
            self.Doc.saveAs(path)
            App.closeDocument(self.Doc.Name)
            self.Doc = App.openDocument(path)
            self.sk = self.Doc.getObject("Sketch")
            self.Doc.getObject("Sheet").set("A1", "34 mm")
            self.Doc.recompute()
            self._edge(34.0)
            self.assertTrue(self._half())

    # Saved in conflict and reopened: solving it again is no edit, nor is the same width written another way, which
    # differs in the last digit. Only a real edit turns the line.
    def testConflictReopenedIsNoEdit(self):
        value = 20.1 * 1.02
        self._corner()
        self._named(h=C("Distance", 4, 26.0))
        self.sk.delConstraint(self._index("w"))
        self._named(w=C("Distance", 0, 1, 0, 2, value))
        self.sk.setExpression("Constraints.w", "20.1 mm * 1.02")
        self.Doc.recompute()
        self.assertEqual(self.sk.Constraints[self._index("w")].Value, value)
        drawn = self._figure()
        self.assertGreater(abs(self.sk.Geometry[0].length() - value), 1.0)  # not met, so saved in conflict
        self.assertFalse(self._half())
        with tempfile.TemporaryDirectory() as folder:
            for _ in range(2):
                self._reopen(folder)
                self.sk.touch()
                self.Doc.recompute()
                self.assertEqual(self.sk.Constraints[self._index("w")].Value, value)
                self.assertFalse(self._half())
                self._sameFigure(drawn)
            # the figure shown, typed for the product: another last digit, the same dimension
            self.assertNotEqual(20.502, value)
            self._reopen(folder)
            self.sk.setExpression("Constraints.w", "20.502 mm")
            self.Doc.recompute()
            self.assertEqual(self.sk.Constraints[self._index("w")].Value, 20.502)
            self.assertFalse(self._half())
            self._sameFigure(drawn)
            self._reopen(folder)
            self.sk.setExpression("Constraints.w", "20.2 mm * 1.02")
            self.Doc.recompute()
            self._edge(20.2 * 1.02)
            self.assertTrue(self._half())

    # Once a sketch has solved, the file's values say nothing about it: a width added in conflict after an accepted
    # edit is no edit of the width in the file, however often the sketch is solved.
    def testConflictAfterAnEditOfAnOpenedFile(self):
        self._corner()
        self._named(h=C("Distance", 4, 26.0))
        self.sk.delConstraint(self._index("w"))
        self._named(w=C("Distance", 0, 1, 0, 2, 44.0))  # the last one, as the one added below
        self.Doc.recompute()
        self._healthy()
        with tempfile.TemporaryDirectory() as folder:
            self._reopen(folder)
            self._set("w", 40.0)
            self._edge(40.0)
            self.sk.delConstraint(self._index("w"))
            self.Doc.recompute()
            self._healthy()
            self._named(w=C("Distance", 0, 1, 0, 2, 20.5))
            drawn = None
            for _ in range(3):
                self.sk.touch()
                self.Doc.recompute()
                self.assertFalse(self._half())
                self.assertGreater(abs(self.sk.Geometry[0].length() - 20.5), 1.0)
                drawn = drawn or self._figure()
                self._sameFigure(drawn)

    # An undo gives a width in conflict back as it was: the undone width is no value to compare it with.
    def testUndoBackIntoAConflict(self):
        self._corner()
        self._named(h=C("Distance", 4, 26.0))
        self.sk.delConstraint(self._index("w"))
        self._named(w=C("Distance", 0, 1, 0, 2, 20.5))
        self.Doc.recompute()
        drawn = self._figure()
        self.assertGreater(abs(self.sk.Geometry[0].length() - 20.5), 1.0)
        self.Doc.openTransaction("width")
        self._set("w", 40.0)
        self.Doc.commitTransaction()
        self._edge(40.0)
        for _ in range(2):
            self.Doc.undo()
            for _ in range(2):
                self.assertFalse(self._half())
                self._sameFigure(drawn)
                self.sk.touch()
                self.Doc.recompute()
            self.Doc.redo()
            self._edge(40.0)
            self.assertFalse(self._half())

    # A width in conflict with the height, left out with a warning: drawn 44, drawn further as it is.
    def _leftOut(self, w):
        self._corner()
        self._named(h=C("Distance", 4, 26.0))
        self.sk.delConstraint(self._index("w"))
        self._named(w=C("Distance", 0, 1, 0, 2, w))
        self.Doc.recompute()

    def _takeAway(self, name, how):
        index = self._index(name)
        if how == "deleted":
            self.sk.delConstraint(index)
        elif how == "off":
            self.sk.setActive(index, False)
        else:
            self.sk.setDriving(index, False)

    def _again(self):
        App.closeDocument(self.Doc.Name)
        self.setUp()

    # ops#1555: what was in the width's way is taken away. The figure is the one of the width typed after that: the
    # line turns round and the height stays. It shrank to 0.004 mm, and the height went from 26 to 28.7, silently.
    def testLeftOutThenMet(self):
        for w in (40.0, 37.0, 34.0, 20.5, 5.0):
            for how in ("deleted", "off", "reference"):
                for opened in (False, True):
                    with self.subTest(width=w, how=how, opened=opened), tempfile.TemporaryDirectory() as folder:
                        self._leftOut(w)
                        if w < 37.8:
                            self.assertIn("Warning", self.sk.State)
                            self.assertAlmostEqual(self.sk.Geometry[0].length(), 44.0, delta=TOL)
                        if opened:
                            self._reopen(folder)
                        self._takeAway("h", how)
                        self.Doc.recompute()
                        self._healthy()
                        self._edge(w)
                        self.assertEqual(self._half(), w < 37.8)
                        after = self._figure()
                        self.sk.touch()
                        self.Doc.recompute()
                        self._sameFigure(after)
                    self._again()

    # The same where the line's distance from the origin is taken away: as the width typed after that.
    def testLeftOutThenTheDistanceDeleted(self):
        for w in (34.0, 20.5, 5.0):
            with self.subTest(width=w):
                figures = []
                for typed in (False, True):
                    self._leftOut(44.0 if typed else w)
                    self._takeAway("q", "deleted")
                    self.Doc.recompute()
                    if typed:
                        self._set("w", w)
                    self._healthy()
                    figures.append(self._figure())
                    self._again()
                for p, q in zip(*figures, strict=True):
                    self.assertLess((p - q).Length, TOL)

    # A plate 60 x 30 with both upper corners cut, every line with a direction. One length is left free.
    def _plate(self, free):
        p = [(0, 0), (60, 0), (60, 20), (50, 30), (12, 30), (0, 22)]
        for i in range(6):
            self.sk.addGeometry(_ls(*p[i], *p[(i + 1) % 6]))
        self.sk.addConstraint([C("Coincident", i, 2, (i + 1) % 6, 1) for i in range(6)])
        self.sk.addConstraint(
            [C("Coincident", 0, 1, -1, 1), C("Horizontal", 0), C("Vertical", 1), C("Horizontal", 3), C("Vertical", 5)]
            + [C("Angle", 2, math.radians(135)), C("Angle", 4, math.atan2(-8, -12))]
        )
        self._named(**{n: c for n, c in self._plateDims().items() if n != free})
        self.Doc.recompute()
        self._healthy()

    def _plateDims(self, **values):
        v = dict(width=60, right=20, height=30, top=38, left=22) | values
        height = C("DistanceY", -1, 1, 3, 1, v["height"])
        return dict(height=height) | {
            n: C("Distance", i, v[n]) for n, i in (("width", 0), ("right", 1), ("top", 3), ("left", 5))
        }

    # A value left out is also met where the plain solve still found it in conflict, though nothing was in its way
    # any more: a line has to turn round. It stayed left out, with the warning.
    def testLeftOutThenFreed(self):
        for free, name, value, other in (
            ("left", "width", 30, "right"),
            ("left", "width", 30, "height"),
            ("left", "right", 32, "width"),
            ("left", "right", 44, "height"),
            ("top", "right", 32, "left"),
            ("top", "right", 44, "height"),
            ("top", "height", 15, "width"),
        ):
            with self.subTest(free=free, name=name, value=value, other=other):
                figures = []
                for typed in (False, True):
                    self._again()
                    self._plate(free)
                    if not typed:
                        self.sk.delConstraint(self._index(name))
                        self._named(**{name: self._plateDims(**{name: value})[name]})
                        self.Doc.recompute()
                        self.assertIn("Warning", self.sk.State)
                    self._takeAway(other, "deleted")
                    self.Doc.recompute()
                    if typed:
                        self._set(name, float(value))
                    self.assertNotIn("Warning", self.sk.State)
                    self._healthy()
                    figures.append(self._figure())
                for p, q in zip(*figures, strict=True):
                    self.assertLess((p - q).Length, TOL)

    # Undone, the sketch is as it was left: the width left out, with the warning. Redone, the same figure.
    def testLeftOutThenMetUndone(self):
        self._leftOut(34.0)
        drawn = self._figure()
        self.Doc.openTransaction("delete")
        self._takeAway("h", "deleted")
        self.Doc.recompute()
        self.Doc.commitTransaction()
        self._edge(34.0)
        for _ in range(2):
            self.Doc.undo()
            self._sameFigure(drawn)
            self.sk.touch()
            self.Doc.recompute()
            self._sameFigure(drawn)
            self.assertFalse(self._half())
            self.Doc.redo()
            self.Doc.recompute()
            self._edge(34.0)
            self.assertTrue(self._half())

    # Something is added elsewhere, or taken away that was not in the way: the height still is, and nothing moves.
    def testLeftOutStaysLeftOut(self):
        self._leftOut(34.0)
        drawn = self._figure()
        a, b = self.sk.addGeometry([_ls(80, 0, 90, 5), _ls(90, 5, 95, 0)])
        self._named(
            length=C("Distance", a, 15), tie=C("Coincident", a, 2, b, 1), level=C("Horizontal", b), read=C("Distance", 1, 5)
        )
        self.sk.setDriving(self._index("read"), False)
        for name in ("", "read", "length", "level", "tie"):
            with self.subTest(deleted=name):
                if name:
                    self.sk.delConstraint(self._index(name))
                self.Doc.recompute()
                self.assertIn("Warning", self.sk.State)
                self.assertFalse(self._half())
                for p, q in zip(self._figure()[:10], drawn, strict=True):
                    self.assertLess((p - q).Length, 1e-7)

    # A constraint added to the drawing is no changed dimension: solved as before.
    def testAddedConstraint(self):
        self._corner()
        self.sk.delConstraint(self._index("w"))
        self.sk.addGeometry(Part.Point(V(36, -5, 0)), True)
        self.sk.addConstraint([C("Block", 5)])
        self.sk.addConstraint(C("Vertical", 0, 2, 5, 1))
        self.assertEqual(self.sk.solve(), 0)
        self._onLine()
        self.assertFalse(self._half())


if __name__ == "__main__":
    unittest.main()
