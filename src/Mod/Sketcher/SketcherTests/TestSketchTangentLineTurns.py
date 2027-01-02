# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH, ops#1625 and ops#1627: a changed dimension that moves the ends of a line beside a round past each other.
# The Tangent at their common point has the sense of the two stored in its value, so the value was refused or, with a
# direction left free, the round went to a far figure without a message. As in Onshape (row st-1) the line turns round
# and the round stays as it is.
import math
import os
import re
import tempfile
import unittest
import zipfile

import FreeCAD as App
import Part
import Sketcher

V, C = App.Vector, Sketcher.Constraint
TOL = 1e-6


def _ls(a, b):
    return Part.LineSegment(V(*a, 0), V(*b, 0))


def _arc(centre, radius, first, last):
    circle = Part.Circle(V(*centre, 0), V(0, 0, 1), radius)
    return Part.ArcOfCircle(circle, math.radians(first), math.radians(last))


class TestSketchTangentLineTurns(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TangentLineTurns")
        self.doc.UndoMode = 1
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- helpers
    def _named(self, **constraints):
        for name, constraint in constraints.items():
            self.sk.renameConstraint(self.sk.addConstraint(constraint), name)

    def _index(self, name):
        return [i for i, c in enumerate(self.sk.Constraints) if c.Name == name][0]

    def _type(self, name, value):
        """the edit alone, as the window does it"""
        self.sk.setDatum(self._index(name), App.Units.Quantity(f"{value!r} mm"))

    def _set(self, name, value):
        self._type(name, value)
        self._healthy()
        self.doc.recompute()
        self._healthy()
        self.assertAlmostEqual(self.sk.getDatum(name).Value, value, 9)

    def _healthy(self):
        self.assertEqual(self.sk.solve(), 0)
        self.assertNotIn("Warning", self.sk.State)
        for name in ("RedundantConstraints", "ConflictingConstraints", "MalformedConstraints"):
            self.assertEqual(list(getattr(self.sk, name)), [])

    def _figure(self):
        found = []
        for g in self.sk.Geometry:
            if hasattr(g, "StartPoint"):
                found += [V(g.StartPoint), V(g.EndPoint)]
            if hasattr(g, "Radius"):
                found += [V(g.Center), V(g.Radius, 0, 0)]
        return found

    def _assertFigure(self, expected, tol=TOL):
        for p, q in zip(self._figure(), expected, strict=True):
            self.assertLess((p - q).Length, tol, f"{self._figure()}, expected {expected}")

    def _assertLine(self, geo, start, end):
        g = self.sk.Geometry[geo]
        self.assertLess((g.StartPoint - V(*start, 0)).Length, TOL, str(g))
        self.assertLess((g.EndPoint - V(*end, 0)).Length, TOL, str(g))

    def _assertArc(self, geo, centre, radius, sweep):
        g = self.sk.Geometry[geo]
        self.assertLess((g.Center - V(*centre, 0)).Length, TOL)
        self.assertAlmostEqual(g.Radius, radius, delta=TOL)
        self.assertAlmostEqual(math.degrees(g.LastParameter - g.FirstParameter), sweep, delta=1e-5)

    def _senses(self):
        """of each Tangent the value stored"""
        return [c.Value for c in self.sk.Constraints if c.Type == "Tangent"]

    # ---- the figures
    def _round(self, level, first=()):
        """st-1: a level line, a half round on from it, a short line back from there and an upright one from its
        end, whose distance from the origin is typed. level: the short line has a Horizontal. first: constraints
        to come before the others, on a loose line (4)"""
        self.sk.addGeometry(
            [_ls((0, 0), (30, 0)), _arc((30, 10), 10, -90, 90), _ls((30, 20), (24, 20)), _ls((24, 20), (24, 35))]
        )
        if first:
            self.sk.addGeometry(_ls((-20, 0), (-10, 5)))
            self.sk.addConstraint(list(first))
        self.sk.addConstraint(
            [
                C("Coincident", 0, 1, -1, 1),
                C("Horizontal", 0),
                C("Tangent", 0, 2, 1, 1),
                C("Tangent", 1, 2, 2, 1),
                C("Coincident", 2, 2, 3, 1),
                C("Vertical", 3),
                C("Distance", 0, 30),
                C("Radius", 1, 10),
                C("Distance", 3, 15),
            ]
        )
        if level:
            self.sk.addConstraint(C("Horizontal", 2))
        self._named(d=C("DistanceX", -1, 1, 3, 1, 24))
        self.doc.recompute()
        self._healthy()
        if not first:
            self.assertEqual(self.sk.DoF, 0 if level else 1)

    def _assertRound(self, d):
        self._assertLine(0, (0, 0), (30, 0))
        self._assertArc(1, (30, 10), 10, 180)
        self._assertLine(2, (30, 20), (d, 20))
        self._assertLine(3, (d, 20), (d, 35))

    def _assertRoundNearly(self, d, within):
        line, arc = self.sk.Geometry[2], self.sk.Geometry[1]
        for p, q in ((line.StartPoint, (30, 20)), (line.EndPoint, (d, 20)), (arc.Center, (30, 10))):
            self.assertLess((p - V(*q, 0)).Length, within, str(line))
        self.assertAlmostEqual(line.EndPoint.x, d, delta=TOL)
        self.assertAlmostEqual(arc.LastParameter - arc.FirstParameter, math.pi, delta=max(within, 1e-7))

    def _same(self, one, other):
        for p, q in zip(one, other, strict=True):
            self.assertLess((p - q).Length, TOL, f"{one}, {other}")

    def _slot(self):
        """a slot on its side: the two sides run between the rounds, both ends of each tied by a Tangent. Its
        rounds' centres are 20 apart; the left one is fixed, the right one's distance from the origin is typed. The
        lower side is held below"""
        self.sk.addGeometry(
            [
                _ls((40, -5), (60, -5)),
                _arc((60, 0), 5, -90, 90),
                _ls((60, 5), (40, 5)),
                _arc((40, 0), 5, 90, 270),
            ]
        )
        self.sk.addConstraint([C("Tangent", i, 2, (i + 1) % 4, 1) for i in range(4)])
        self.sk.addConstraint(
            [
                C("PointOnObject", 3, 3, -1),
                C("DistanceX", -1, 1, 3, 3, 40),
                C("PointOnObject", 1, 3, -1),
                C("DistanceY", 0, 1, -1, 1, 5),
                C("Equal", 1, 3),
            ]
        )
        self._named(d=C("DistanceX", -1, 1, 1, 3, 60))
        self.doc.recompute()
        self._healthy()
        self.assertEqual(self.sk.DoF, 0)

    def _viaAPoint(self):
        """a whole circle and a line over its top, tangent via a point on both. The line's left end is fixed and the
        circle's centre too, so the radius follows; the place of the line's other end is typed"""
        circle, point = Part.Circle(V(30, 10, 0), V(0, 0, 1), 10), Part.Point(V(30, 20, 0))
        self.sk.addGeometry([circle, _ls((24, 20), (34, 20)), point])
        self.sk.addConstraint(
            [
                C("DistanceX", -1, 1, 0, 3, 30),
                C("DistanceY", -1, 1, 0, 3, 10),
                C("DistanceY", -1, 1, 1, 1, 20),
                C("PointOnObject", 2, 1, 0),
                C("PointOnObject", 2, 1, 1),
                C("TangentViaPoint", 0, 1, 2, 1),
                C("DistanceX", -1, 1, 1, 1, 24),
                C("Horizontal", 1),
            ]
        )
        self._named(d=C("DistanceX", -1, 1, 1, 2, 34))
        self.doc.recompute()
        self._healthy()
        self.assertEqual(self.sk.DoF, 0)

    # ---- the edit
    def testTurnsRound(self):
        """refused before (ops#1625); Onshape's figure at 36 and 50"""
        for d in (30.1, 36.0, 50.0, 100.0):
            with self.subTest(d=d):
                self._round(level=True)
                self._set("d", d)
                self._assertRound(d)
            self.sk.deleteAllGeometry()

    def testTurnsRoundWithAFreeDirection(self):
        """ops#1627: the round went to 341 or 18 degrees without a message"""
        for d in (30.1, 36.0, 50.0):
            with self.subTest(d=d):
                self._round(level=False)
                self._set("d", d)
                self._assertRound(d)
            self.sk.deleteAllGeometry()

    def testShortLineStays(self):
        """the ends come close and don't pass each other"""
        for level in (True, False):
            for d in (28.0, 29.9):
                with self.subTest(level=level, d=d):
                    self._round(level)
                    senses = self._senses()
                    self._set("d", d)
                    self._assertRound(d)
                    self.assertEqual(self._senses(), senses)
                self.sk.deleteAllGeometry()

    def testOneEditAfterTheOther(self):
        """whichever way a value is reached it gives the same figure, and the way back is exact"""
        for level in (True, False):
            with self.subTest(level=level):
                self._round(level)
                drawn, senses = self._figure(), self._senses()
                for d in (28.0, 36.0, 50.0, 30.5, 29.0, 36.0, 24.0, 50.0, 10.0, 24.0):
                    self._set("d", d)
                    self._assertRound(d)
                    turned = [self._senses()[0], -self._senses()[1]] if d > 30 else self._senses()
                    self.assertEqual(turned, senses)
                self._assertFigure(drawn)
            self.sk.deleteAllGeometry()

    def testViaAPoint(self):
        """the tangent point stays where it is, outside of the line that has turned"""
        self._viaAPoint()
        drawn, senses = self._figure(), self._senses()
        for d in (20.0, 10.0, 34.0):
            self._set("d", d)
            self._assertLine(1, (24, 20), (d, 20))
            point = self.sk.Geometry[2]
            self.assertLess((V(point.X, point.Y, 0) - V(30, 20, 0)).Length, TOL)
        self._assertFigure(drawn)
        self.assertEqual(self._senses(), senses)

    def testTwoLinesAtOnce(self):
        """a slot whose rounds pass each other: both sides turn, each tied at both its ends"""
        self._slot()
        drawn, senses = self._figure(), self._senses()
        for d in (20.0, 37.0, 60.0):
            self._set("d", d)
            self._assertLine(0, (40, -5), (d, -5))
            self._assertLine(2, (d, 5), (40, 5))
            self._assertArc(1, (d, 0), 5, 180)
            self._assertArc(3, (40, 0), 5, 180)
        self._assertFigure(drawn)
        self.assertEqual(self._senses(), senses)

    def testDistanceFromTheTurnedLine(self):
        """a distance reads its side by the way the line runs: its point stays on the side it is drawn on"""
        for level in (True, False):
            with self.subTest(level=level):
                self._round(level)
                point = self.sk.addGeometry(Part.Point(V(27, 32, 0)))
                self.sk.addConstraint([C("DistanceX", -1, 1, point, 1, 27), C("Distance", point, 1, 2, 12)])
                self.doc.recompute()
                self._healthy()
                for d in (36.0, 24.0, 50.0, 24.0):
                    self._set("d", d)
                    self._assertLine(2, (30, 20), (d, 20))
                    self.assertAlmostEqual(self.sk.Geometry[point].Y, 32, delta=TOL)
            self.sk.deleteAllGeometry()

    # ---- around the edit
    def testUndoAndRedo(self):
        self._round(level=True)
        drawn, senses = self._figure(), self._senses()
        self.doc.openTransaction("edit")
        self._set("d", 36.0)
        self.doc.commitTransaction()
        turned, other = self._figure(), self._senses()
        self.assertNotEqual(senses, other)
        for _ in range(2):
            self.doc.undo()
            self._healthy()
            self._assertFigure(drawn)
            self.assertEqual(self._senses(), senses)
            self.doc.redo()
            self._healthy()
            self._assertFigure(turned)
            self.assertEqual(self._senses(), other)
        self.doc.undo()
        self._set("d", 50.0)
        self._assertRound(50.0)

    def testSavedAndReopened(self):
        for level in (True, False):
            with self.subTest(level=level), tempfile.TemporaryDirectory() as folder:
                self._round(level)
                self._set("d", 36.0)
                path = os.path.join(folder, "turned.FCStd")
                self.doc.saveAs(path)
                App.closeDocument(self.doc.Name)
                self.doc = App.openDocument(path)
                self.sk = self.doc.getObject("Sketch")
                self._healthy()
                self._assertRound(36.0)
                for d in (36.36, 24.0, 36.0):
                    self._set("d", d)
                    self._assertRound(d)
            App.closeDocument(self.doc.Name)
            self.setUp()

    def _strut(self, length):
        """from the upright line's far end to the Y axis: d can be at most as long as it is"""
        down = math.sqrt(length**2 - 24**2)
        strut = self.sk.addGeometry(_ls((24, 35), (0, 35 - down)))
        self.sk.addConstraint([C("Coincident", strut, 1, 3, 2), C("PointOnObject", strut, 2, -2)])
        self.sk.addConstraint(C("Distance", strut, length))
        self.doc.recompute()
        self._healthy()

    def testConstraintsThatSayNothingBefore(self):
        """a Block, and a constraint that is switched off, before the Tangents in the list: the solver has no
        equations for them, but counts them"""
        for level in (True, False):
            for first in ([C("Block", 4)], [C("Distance", 4, math.hypot(10, 5))]):
                with self.subTest(level=level, first=first[0].Type):
                    self._round(level, first)
                    if first[0].Type == "Distance":
                        self.sk.toggleActive(0)
                        self.assertFalse(self.sk.Constraints[0].IsActive)
                    for d in (36.0, 24.0):
                        self._set("d", d)
                        self._assertRound(d)
                self.sk.deleteAllGeometry()

    def testAfterARefusal(self):
        """a value that no figure fits, then one that turns the line: as without the refusal. With a direction
        free the strut pulls at the short line, which doesn't stay quite level then"""
        for level in (True, False):
            with self.subTest(level=level):
                found = []
                for refused in (False, True):
                    self._round(level)
                    self._strut(60)
                    if refused:
                        self._type("d", 70.0)
                        self.doc.recompute()
                        self.assertIn("Warning", self.sk.State)
                    self._set("d", 36.0)
                    found.append(self._figure())
                    self._assertRoundNearly(36.0, TOL if level else 0.01)
                    self._set("d", 24.0)
                    self._assertRoundNearly(24.0, TOL if level else 0.01)
                    if not refused:
                        self.sk.deleteAllGeometry()
                self._same(*found)
            self.sk.deleteAllGeometry()

    def testDrivenByAnExpression(self):
        for level in (True, False):
            with self.subTest(level=level):
                self._round(level)
                sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
                sheet.set("A1", "24 mm")
                self.doc.recompute()
                self.sk.setExpression("Constraints.d", "Sheet.A1")
                self.doc.recompute()
                for d in (36, 24, 50, 24):
                    sheet.set("A1", f"{d} mm")
                    self.doc.recompute()
                    self._healthy()
                    self._assertRound(d)
            App.closeDocument(self.doc.Name)
            self.setUp()

    def testOlderTangentWithoutASense(self):
        """a file with a stored 0: the sense is read from the drawing"""
        self._round(level=True)
        with tempfile.TemporaryDirectory() as folder:
            path, older = os.path.join(folder, "now.FCStd"), os.path.join(folder, "older.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            count = 0
            with zipfile.ZipFile(path) as file, zipfile.ZipFile(older, "w") as other:
                for name in file.namelist():
                    data = file.read(name)
                    if name == "Document.xml":
                        data, count = re.subn(rb'(<Constrain [^>]*Type="5" [^>]*Value=")[^"]*"', rb'\g<1>0"', data)
                    other.writestr(name, data)
            self.doc = App.openDocument(older)
            self.sk = self.doc.getObject("Sketch")
            self.assertEqual(count, 2)
            for d in (36.0, 24.0):
                self._set("d", d)
                self._assertRound(d)

    # ---- what stays refused
    def _refused(self, value):
        figure, senses = self._figure(), self._senses()
        self._type("d", value)
        self.doc.recompute()
        self.assertIn("Warning", self.sk.State)
        self._assertFigure(figure)
        self.assertEqual(self._senses(), senses)

    def testNoLengthAtTheValue(self):
        self._round(level=True)
        self._refused(30.0)
        self._set("d", 36.0)
        self._assertRound(36.0)

    def testNoFigure(self):
        """the line would turn, but the strut is too short for the value"""
        self._round(level=True)
        self._strut(33)
        self._refused(36.0)
        self._set("d", 32.0)
        self._assertLine(2, (30, 20), (32, 20))

    def testHeldSplitPointStaysRefused(self):
        """line to line, as Split leaves it: what Onshape does isn't read yet (row st-2). The point is held by a
        dimension of its own, and the value would take the line's end past it"""
        self.sk.addGeometry([_ls((0, 0), (20, 0)), _ls((20, 0), (30, 0))])
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Horizontal", 0), C("Tangent", 0, 2, 1, 1)])
        self.sk.addConstraint(C("DistanceX", 0, 1, 0, 2, 20))
        self._named(d=C("DistanceX", -1, 1, 1, 2, 30))
        self.doc.recompute()
        self._healthy()
        self._refused(12.0)

    def testFreeSplitPointSlides(self):
        """ops#1455: the same with the point free"""
        self.sk.addGeometry([_ls((0, 0), (20, 0)), _ls((20, 0), (30, 0))])
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Horizontal", 0), C("Tangent", 0, 2, 1, 1)])
        self._named(d=C("DistanceX", -1, 1, 1, 2, 30))
        self.doc.recompute()
        self._set("d", 12.0)
        split = self.sk.Geometry[1].StartPoint.x
        self.assertGreater(split, 0)
        self.assertLess(split, 12)
        self._assertLine(1, (split, 0), (12, 0))
