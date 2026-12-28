# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1455: an edit that takes a line's ends past each other is solved. Onshape turns the line round and says nothing (work/ora27/result.md T10, ops#1523)."""

import os
import re
import tempfile
import unittest
import zipfile

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-6


def _line(x1, y1, x2, y2):
    return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))


class TestSketchEndsPass(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchEndsPass")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- the figure: uprights at x = a and x = 30, a bar between their tops, `h` over the origin
    def _bar(self, hold="Horizontal", byLine=True):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry([_line(20, 0, 20, 10), _line(30, 0, 30, 10), _line(20, 10, 30, 10)])
        sk.addConstraint(
            [
                C("Vertical", 0),
                C("Vertical", 1),
                C("PointOnObject", 0, 1, -1),
                C("PointOnObject", 1, 1, -1),
                C("Coincident", 0, 2, 2, 1),
                C("Coincident", 1, 2, 2, 2),
            ]
        )
        self._dim(sk, "a", "DistanceX", -1, 1, 0, 1, 20.0)
        self._dim(sk, "b", "DistanceX", -1, 1, 1, 1, 30.0)
        if byLine:
            self._dim(sk, "h", "Distance", -1, 1, 2, 10.0)
        else:
            self._dim(sk, "h", "DistanceY", 0, 1, 0, 2, 10.0)
        if hold == "Parallel":
            other = sk.addGeometry(_line(0, -5, 40, -5))
            sk.addConstraint([C("Block", other), C("Parallel", other, 2)])
        else:
            sk.addConstraint(C(hold, 2))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        return sk

    @staticmethod
    def _dim(sk, name, *args):
        sk.renameConstraint(sk.addConstraint(C(*args)), name)

    def _set(self, sk, name, value):
        sk.setDatum(name, App.Units.Quantity(value, App.Units.Length))
        self.doc.recompute()

    def _solved(self, sk):
        """accepted, nothing left out, every driving constraint met"""
        self.assertEqual(sk.solve(), 0)
        self.assertTrue(sk.isValid())
        self.assertEqual(list(sk.ConflictingConstraints), [])

    def _at(self, sk, geo, start, end):
        g = sk.Geometry[geo]
        for got, want in ((g.StartPoint, start), (g.EndPoint, end)):
            self.assertLess((got - V(*want, 0)).Length, TOL, f"{got} is not {want}")

    def testAHorizontalBarAtADistanceTurnsRound(self):
        sk = self._bar()
        for a in (40.0, 31.0, 20.0, 45.0, 20.0):
            with self.subTest(a=a):
                self._set(sk, "a", a)
                self._solved(sk)
                self._at(sk, 2, (a, 10), (30, 10))

    def testAParallelBarAtADistanceTurnsRound(self):
        sk = self._bar("Parallel")
        self._set(sk, "a", 40.0)
        self._solved(sk)
        self._at(sk, 2, (40, 10), (30, 10))

    def testTheDistanceKeepsItsSideAfterTheTurn(self):
        sk = self._bar()
        self._set(sk, "a", 40.0)
        self._set(sk, "h", 12.0)
        self._solved(sk)
        self._at(sk, 2, (40, 12), (30, 12))

    def testATurnedBarIsTheSameAfterSaveAndUndo(self):
        self.doc.UndoMode = 1
        sk = self._bar()
        self.doc.openTransaction("edit")
        self._set(sk, "a", 40.0)
        self.doc.commitTransaction()
        self._at(sk, 2, (40, 10), (30, 10))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "turned.FCStd")
            self.doc.saveCopy(path)
            again = App.openDocument(path, True)
            try:
                copy = again.getObject(sk.Name)
                copy.touch()
                again.recompute()
                self._solved(copy)
                self._at(copy, 2, (40, 10), (30, 10))
            finally:
                App.closeDocument(again.Name)
        self.doc.undo()
        self.doc.recompute()
        self._solved(sk)
        self._at(sk, 2, (20, 10), (30, 10))

    def testFourCrossingLinesWithNothingFree(self):
        """rb1-cross: x1 goes past x2 = 34; every overhang trimmed, no freedom left"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry([_line(14, 12, 34, 12), _line(34, 12, 34, 30), _line(34, 30, 14, 30), _line(14, 30, 14, 12)])
        sk.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
        sk.addConstraint([C("Horizontal", 0), C("Vertical", 1), C("Horizontal", 2), C("Vertical", 3)])
        for name, geo, value in (("y1", 0, 12.0), ("x2", 1, 34.0), ("y2", 2, 30.0), ("x1", 3, 14.0)):
            self._dim(sk, name, "Distance", -1, 1, geo, value)
        self.doc.recompute()
        self.assertEqual(sk.DoF, 0)
        self._set(sk, "x1", 40.0)
        self._solved(sk)
        self._at(sk, 0, (40, 12), (34, 12))
        self._at(sk, 2, (34, 30), (40, 30))
        self._set(sk, "x1", 14.0)
        self._solved(sk)
        self._at(sk, 0, (14, 12), (34, 12))

    def testAnOverlappingRectangleWithFreedomLeft(self):
        """rb1-rects: the corner of one outline passes the far side of the other, the far top free"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry([_line(30, 0, 30, 10), _line(30, 10, 45, 10), _line(45, 10, 45, 28)])
        sk.addConstraint([C("Coincident", 0, 2, 1, 1), C("Coincident", 1, 2, 2, 1)])
        sk.addConstraint([C("Vertical", 0), C("Horizontal", 1), C("Vertical", 2), C("PointOnObject", 0, 1, -1)])
        self._dim(sk, "wa", "Distance", -1, 1, 0, 30.0)
        self._dim(sk, "by", "Distance", -1, 1, 1, 10.0)
        self._dim(sk, "far", "Distance", -1, 1, 2, 45.0)
        self.doc.recompute()
        self.assertEqual((sk.solve(), sk.DoF), (0, 1))
        self._set(sk, "wa", 47.0)
        self._solved(sk)
        self._at(sk, 1, (47, 10), (45, 10))
        self._at(sk, 2, (45, 10), (45, 28))

    def testTheWholeOutlineOfTwoRectangles(self):
        """rb1-rects as trimmed: three directions left free"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        corners = [(0, 0), (30, 0), (30, 10), (45, 10), (45, 28), (20, 28), (20, 20), (0, 20)]
        sk.addGeometry([_line(*corners[i], *corners[(i + 1) % 8]) for i in range(8)])
        sk.addConstraint([C("Coincident", i, 2, (i + 1) % 8, 1) for i in range(8)])
        sk.addConstraint([C("Vertical" if i % 2 else "Horizontal", i) for i in range(8)])
        sk.addConstraint(C("Coincident", 0, 1, -1, 1))
        for name, geo, value in (("wa", 1, 30.0), ("by", 2, 10.0), ("far", 3, 45.0)):
            self._dim(sk, name, "Distance", -1, 1, geo, value)
        self.doc.recompute()
        self.assertEqual((sk.solve(), sk.DoF), (0, 3))
        for wa in (47.0, 30.0):
            with self.subTest(wa=wa):
                self._set(sk, "wa", wa)
                self._solved(sk)
                self._at(sk, 1, (wa, 0), (wa, 10))
                self._at(sk, 2, (wa, 10), (45, 10))
                self._at(sk, 4, (45, 28), (20, 28))
                self._at(sk, 6, (20, 20), (0, 20))

    def testASolidOnTheTurnedBar(self):
        """the box between the uprights, closed below: 10 wide and 10 high before and after"""
        sk = self._bar()
        base = sk.addGeometry(_line(20, 0, 30, 0))
        sk.addConstraint([C("Coincident", base, 1, 0, 1), C("Coincident", base, 2, 1, 1)])
        solid = self.doc.addObject("Part::Extrusion", "Solid")
        solid.Base = sk
        solid.DirMode = "Normal"
        solid.LengthFwd = 5.0
        solid.Solid = True
        self.doc.recompute()
        self.assertAlmostEqual(solid.Shape.Volume, 500.0, 6)
        self._set(sk, "a", 40.0)
        self._solved(sk)
        self.assertTrue(solid.isValid())
        self.assertAlmostEqual(solid.Shape.Volume, 500.0, 6)

    # ---- what stays as it is
    def testAnEditThatPassesNothingIsUnchanged(self):
        sk = self._bar()
        self._set(sk, "a", 28.0)
        self._solved(sk)
        self._at(sk, 2, (28, 10), (30, 10))

    def testAnImpossibleValueIsStillRefused(self):
        """a line held at two points 5 and 8 from the origin can't be 9 from it"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry(_line(3, 4, -4, 7))
        end = sk.Geometry[0].EndPoint
        sk.addConstraint([C("Distance", -1, 1, 0, 1, 5.0), C("Distance", -1, 1, 0, 2, end.Length)])
        g = sk.Geometry[0]
        d = g.EndPoint - g.StartPoint
        self._dim(sk, "q", "Distance", -1, 1, 0, abs(g.StartPoint.x * d.y - g.StartPoint.y * d.x) / d.Length)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self._set(sk, "q", 9.0)
        self.assertNotEqual(list(sk.ConflictingConstraints), [])

    def testAnImpossibleValueWithTheDirectionHeldIsStillRefused(self):
        """the bar is Horizontal and its upright 10 high: it can't be 12 from the origin"""
        sk = self._bar(byLine=False)
        self._dim(sk, "h2", "Distance", -1, 1, 2, 10.0)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self._set(sk, "h2", 12.0)
        self.assertNotEqual(list(sk.ConflictingConstraints) + list(sk.RedundantConstraints), [])
        self._at(sk, 2, (20, 10), (30, 10))

    def testALineThroughAHeldPointIsStillRefused(self):
        """rb1-corner q 52: a line through a point 50 from the origin can't be 52 away; 48 it can"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry(_line(30, 40, 60, 40))
        sk.addConstraint([C("DistanceX", -1, 1, 0, 1, 30.0), C("DistanceY", -1, 1, 0, 1, 40.0)])
        self._dim(sk, "q", "Distance", -1, 1, 0, 40.0)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self._set(sk, "q", 52.0)
        self.assertNotEqual(list(sk.ConflictingConstraints), [])
        self._at(sk, 0, (30, 40), (60, 40))
        self._set(sk, "q", 48.0)
        self._solved(sk)

    def testAFileSavedWithTheValueLeftOutStaysAsItIs(self):
        """an earlier release refused a = 40 and saved it: drawn at 20, the value in the file 40. Nobody
        has edited it since, so neither opening nor recomputing turns the bar"""
        self._bar()
        with tempfile.TemporaryDirectory() as folder:
            drawn, saved = os.path.join(folder, "drawn.FCStd"), os.path.join(folder, "saved.FCStd")
            self.doc.saveCopy(drawn)
            with zipfile.ZipFile(drawn) as source, zipfile.ZipFile(saved, "w") as target:
                for item in source.infolist():
                    data = source.read(item)
                    if item.filename == "Document.xml":
                        text = data.decode("utf-8")
                        text, count = re.subn(
                            r'(<Constrain Name="a"[^>]*? Value=")[^"]*"', r'\g<1>40.0"', text
                        )
                        self.assertEqual(count, 1)
                        data = text.encode("utf-8")
                    target.writestr(item, data)
            again = App.openDocument(saved, True)
            try:
                copy = again.getObject("Sketch")
                self.assertAlmostEqual(copy.getDatum("a").Value, 40.0, 9)
                for _ in range(2):
                    self._at(copy, 2, (20, 10), (30, 10))
                    copy.touch()
                    again.recompute()
                self._at(copy, 2, (20, 10), (30, 10))
            finally:
                App.closeDocument(again.Name)
