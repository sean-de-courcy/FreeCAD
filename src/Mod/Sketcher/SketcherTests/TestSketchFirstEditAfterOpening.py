# SPDX-License-Identifier: LGPL-2.1-or-later

"""The first edit after opening a file gives what the same edit gives in the session that solved the
sketch (FreeCAD-CH ops#1554).

A dimension change that the solver can't reach at once is solved in steps from the value the figure was
last solved with (ops#658). Only a solve in the session noted those values, so the same edit was refused
as the first one after opening: the sketch stayed as drawn, with a warning.

Designed geometry; every result is judged by the figure, and against the same edit in the session."""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher
from FreeCAD import Vector as V

from SketcherTests import TestSketchFollowingConstraint as Following

C = Sketcher.Constraint


def _deg(value):
    return App.Units.Quantity("%.12g deg" % value)


def _mm(value):
    return App.Units.Quantity("%.12g mm" % value)


class TestSketchFirstEditAfterOpening(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="firstedit")
        self.files = 0
        self.doc = None

    def tearDown(self):
        self.close()

    def close(self):
        if self.doc is not None:
            App.closeDocument(self.doc.Name)
            self.doc = None

    @property
    def sk(self):
        return self.doc.getObject("Sketch")

    def reopen(self):
        self.files += 1
        path = os.path.join(self.dir, "file%d.FCStd" % self.files)
        self.doc.saveAs(path)
        self.close()
        self.doc = App.openDocument(path)
        self.doc.UndoMode = 1

    # -- the figures: each returns the index of the dimension to change

    def new(self):
        self.doc = App.newDocument("FirstEdit")
        self.doc.UndoMode = 1
        return self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def newOnALine(self):
        """an empty sketch that uses a line outside it, drawn along the X axis from the origin: GeoId -3"""
        sk = self.new()
        line = self.doc.addObject("Part::Line", "Line")
        line.X2, line.Y2, line.Z2 = 200, 0, 0
        self.doc.recompute()
        sk.addExternal("Line", "Edge1")
        return sk

    def arc(self, r, angle, on=-1):
        """an arc about the origin, its start on the X axis; or (on=-3) both by a line outside the sketch"""
        sk = self.new() if on == -1 else self.newOnALine()
        g = sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), r), 0, math.radians(angle))
        )
        sk.addConstraint(
            [C("Coincident", g, 3, on, 1), C("PointOnObject", g, 1, on), C("Radius", g, r)]
        )
        return sk.addConstraint(C("Angle", g, math.radians(angle)))

    def bars(self, count=8, length=1000.0, turn=40.0, on=-1):
        """bars end to end, each turned from the one before by an Angle; the first turn is changed"""
        sk = self.new() if on == -1 else self.newOnALine()
        p, a, first = V(0, 0, 0), 0.0, None
        for i in range(count):
            a += turn if i else 0
            q = p + V(length * math.cos(math.radians(a)), length * math.sin(math.radians(a)), 0)
            g = sk.addGeometry(Part.LineSegment(p, q))
            if i == 0:
                sk.addConstraint([C("Coincident", g, 1, on, 1), C("Horizontal", g)])
            else:
                sk.addConstraint(C("Coincident", g, 1, g - 1, 2))
                turned = sk.addConstraint(C("Angle", g - 1, 2, g, 1, math.radians(180 - turn)))
                first = turned if first is None else first
            sk.addConstraint(C("Distance", g, length))
            p = q
        return first

    def triangle(self):
        """base 50, sides 40 and 30; the side of 40 is changed"""
        sk = self.new()
        p = [V(0, 0, 0), V(50, 0, 0), V(32, 24, 0)]
        for i in range(3):
            sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 3]))
        sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Horizontal", 0)])
        sk.addConstraint([C("Coincident", i, 2, (i + 1) % 3, 1) for i in range(3)])
        sk.addConstraint([C("Distance", 0, 50), C("Distance", 1, 30)])
        return sk.addConstraint(C("Distance", 2, 40))

    def arm(self):
        """a level line from a circle at the origin to one at 45; that one's radius or its place (the index before)"""
        sk = self.new()
        sk.addGeometry(
            [
                Part.Circle(V(0, 0, 0), V(0, 0, 1), 10),
                Part.Circle(V(45, 0, 0), V(0, 0, 1), 6),
                Part.LineSegment(V(10, 0, 0), V(39, 0, 0)),
            ]
        )
        sk.addConstraint([C("Coincident", 0, 3, -1, 1), C("PointOnObject", 1, 3, -1)])
        sk.addConstraint([C("PointOnObject", 2, 1, 0), C("PointOnObject", 2, 2, 1)])
        sk.addConstraint([C("Horizontal", 2), C("PointOnObject", 2, 1, -1), C("Radius", 0, 10)])
        sk.addConstraint(C("DistanceX", -1, 1, 1, 3, 45))
        return sk.addConstraint(C("Radius", 1, 6))

    def drive(self, index, value, unit):
        """a spreadsheet cell drives the dimension"""
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=%.12g %s" % (value, unit))
        sheet.setAlias("A1", "v")
        self.doc.recompute()
        self.sk.setExpression("Constraints[%d]" % index, "Sheet.v")
        self.doc.recompute()

    # -- what came out

    def figure(self):
        numbers = []
        for g in self.sk.Geometry:
            if hasattr(g, "StartPoint"):  # not a full circle
                numbers += [g.StartPoint.x, g.StartPoint.y, g.EndPoint.x, g.EndPoint.y]
            if hasattr(g, "Radius"):
                numbers += [g.Center.x, g.Center.y, g.Radius, g.FirstParameter, g.LastParameter]
        return numbers

    def assertSame(self, figure, other, delta=1e-5):
        self.assertEqual(len(figure), len(other))
        for a, b in zip(figure, other):
            self.assertAlmostEqual(a, b, delta=delta)

    def assertClean(self):
        self.assertTrue(self.sk.isValid())
        self.assertNotIn("Warning", self.sk.State)

    def sweep(self):
        g = self.sk.Geometry[0]
        return math.degrees(g.LastParameter - g.FirstParameter)

    def turnAt(self, first, second):
        a, b = (self.sk.Geometry[i] for i in (first, second))
        return math.degrees((a.EndPoint - a.StartPoint).getAngle(b.EndPoint - b.StartPoint))

    def pair(self, make, value, quantity):
        """the edit in the session, then the same one as the first after opening"""
        figures = []
        for opened in (False, True):
            index = make()
            self.doc.recompute()
            self.assertClean()
            if opened:
                self.reopen()
            self.sk.setDatum(index, quantity(value))
            self.doc.recompute()
            self.assertClean()
            figures.append(self.figure())
            if not opened:
                self.close()
        self.assertSame(*figures)

    # -- the edits that need the steps

    def testArcTyped(self):
        for r, angle, to in ((4000, 270, 72), (4000, 90, 20), (1000, 90, 240), (1000, 200, 330)):
            with self.subTest(r=r, angle=angle, to=to):
                self.close()
                self.pair(lambda: self.arc(r, angle), to, _deg)
                self.assertAlmostEqual(self.sweep(), to, delta=1e-6)
                self.assertAlmostEqual(self.sk.Geometry[0].Radius, r, delta=1e-6)

    def testArcThroughASpreadsheet(self):
        index = self.arc(4000, 270)
        self.drive(index, 270, "deg")
        self.assertClean()
        self.reopen()
        self.doc.Sheet.set("A1", "=72 deg")
        self.doc.recompute()
        self.assertClean()
        self.assertAlmostEqual(self.sweep(), 72, delta=1e-6)

    def testBarsThroughASpreadsheet(self):
        figures = []
        for opened in (False, True):
            index = self.bars()
            self.drive(index, 140, "deg")
            self.assertClean()
            if opened:
                self.reopen()
            self.doc.Sheet.set("A1", "=100 deg")
            self.doc.recompute()
            self.assertClean()
            self.assertAlmostEqual(self.turnAt(0, 1), 80, delta=1e-6)
            figures.append(self.figure())
            if not opened:
                self.close()
        self.assertSame(*figures)

    def shiftLine(self, value, unit, slide):
        """the cell that drives the dimension shifts the outside line too, by slide mm for each unit"""
        shift = "(Sheet.v - %.12g %s) / (1 %s) * %.12g mm" % (value, unit, unit, slide)
        for name, expression in (("X1", shift), ("X2", "200 mm + " + shift), ("Y1", shift), ("Y2", shift)):
            self.doc.Line.setExpression(name, expression)
        self.doc.recompute()

    def testOneCellMovesTheOutsideGeometryToo(self):
        """ops#1616: the line outside that the figure hangs on goes along in the same recompute"""
        arc, bars = (lambda: self.arc(4000, 270, -3)), (lambda: self.bars(on=-3))
        for make, value, to in ((arc, 270, 72), (arc, 270, 150), (bars, 140, 100), (bars, 140, 60)):
            for slide in (0.001, 0.1, -0.1, 1):
                with self.subTest(value=value, to=to, slide=slide):
                    figures = []
                    for opened in (False, True):
                        self.close()
                        self.drive(make(), value, "deg")
                        self.shiftLine(value, "deg", slide)
                        self.assertClean()
                        if opened:
                            self.reopen()
                        self.doc.Sheet.set("A1", "=%d deg" % to)
                        self.doc.recompute()
                        self.assertClean()
                        figures.append(self.figure())
                    self.assertSame(*figures)
                    moved = (to - value) * slide
                    corner = self.sk.getPoint(0, 3 if make is arc else 1)
                    self.assertLess((corner - V(moved, moved, 0)).Length, 1e-6)
                    turn = self.sweep() if make is arc else 180 - self.turnAt(0, 1)
                    self.assertAlmostEqual(turn, to, delta=1e-6)

    def testUndoAndRedoOfTheFirstEdit(self):
        index = self.arc(4000, 270)
        self.doc.recompute()
        self.reopen()
        saved = self.figure()
        self.doc.openTransaction("edit")
        self.sk.setDatum(index, _deg(72))
        self.doc.recompute()
        self.doc.commitTransaction()
        self.assertClean()
        edited = self.figure()
        self.assertAlmostEqual(self.sweep(), 72, delta=1e-6)
        self.doc.undo()
        self.doc.recompute()
        self.assertClean()
        self.assertSame(self.figure(), saved)
        self.doc.redo()
        self.doc.recompute()
        self.assertClean()
        self.assertSame(self.figure(), edited)
        # and another edit after both
        self.sk.setDatum(index, _deg(240))
        self.doc.recompute()
        self.assertClean()
        self.assertAlmostEqual(self.sweep(), 240, delta=1e-6)

    def testALineKeepsItsSideOfTheCircle(self):
        """solved at once, but at the circle's far side: the check that keeps the end (ops#1586) asks for
        an edited value too"""
        for distance in (33, 24, 18):
            with self.subTest(distance=distance):
                self.close()
                self.pair(lambda: self.arm() - 1, distance, _mm)
                line = self.sk.Geometry[2]
                self.assertAlmostEqual(line.StartPoint.x, 10, delta=1e-6)
                self.assertAlmostEqual(line.EndPoint.x, distance - 6, delta=1e-6)

    # -- what stays as it was

    def testEditsSolvedAtOnce(self):
        for r in (1, 10, 100):
            with self.subTest(r=r):
                self.close()
                self.pair(lambda: self.arc(r, 270), 72, _deg)
        self.close()
        self.pair(self.triangle, 45, _mm)

    def testUnchangedSketchStaysExactly(self):
        for make in (lambda: self.arc(4000, 270), self.bars, self.triangle):
            self.close()
            make()
            self.doc.recompute()
            self.reopen()
            opened = self.figure()
            self.sk.touch()
            self.doc.recompute()
            self.assertClean()
            # the first solve may polish the last digits the file rounded, no more
            self.assertSame(self.figure(), opened, 1e-9)
            again = self.figure()
            self.sk.touch()
            self.doc.recompute()
            self.assertEqual(self.figure(), again)

    def testValueNothingMeets(self):
        """refused as in the session: the sketch stays as drawn, with a warning"""
        index = self.triangle()
        self.doc.recompute()
        self.reopen()
        drawn = self.figure()
        self.sk.setDatum(index, _mm(95))
        self.doc.recompute()
        self.assertIn("Warning", self.sk.State)
        self.assertSame(self.figure(), drawn)

    def testSavedWithARefusedValue(self):
        """the values in the file are not those of its figure: nothing starts from them. The other side
        changes nothing while the refused value stands; a value that fits is met"""
        results = []
        for opened in (False, True):
            index = self.triangle()
            self.doc.recompute()
            self.sk.setDatum(index, _mm(95))
            self.doc.recompute()
            self.assertIn("Warning", self.sk.State)
            if opened:
                self.reopen()
            self.sk.setDatum(index - 1, _mm(35))
            self.doc.recompute()
            self.assertIn("Warning", self.sk.State)
            standing = self.figure()
            self.sk.setDatum(index, _mm(45))
            self.doc.recompute()
            self.assertClean()
            self.assertAlmostEqual(self.sk.Geometry[1].length(), 35, delta=1e-6)
            self.assertAlmostEqual(self.sk.Geometry[2].length(), 45, delta=1e-6)
            results.append((standing, self.figure()))
            if not opened:
                self.close()
        self.assertSame(results[0][0], results[1][0])
        self.assertSame(results[0][1], results[1][1])

    def testSavedWithARefusedValueAndTheLineMoves(self):
        """an arc saved with a value left out, by a bar that doesn't reach: the outside line moves and the value
        stays out of reach. The figure goes with the line as it was, with the warning"""
        r = 4000
        for opened in (False, True):
            with self.subTest(opened=opened):
                self.close()
                index = self.arc(r, 250, -3)
                end = V(r * math.cos(math.radians(250)), r * math.sin(math.radians(250)), 0)
                foot = V(end.x - math.sqrt((0.975 * r) ** 2 - end.y**2), 0, 0)
                bar = self.sk.addGeometry(Part.LineSegment(end, foot))
                self.sk.addConstraint([C("Coincident", 0, 2, bar, 1), C("PointOnObject", bar, 2, -3)])
                self.sk.addConstraint(C("Distance", bar, 0.975 * r))
                self.drive(index, 250, "deg")
                self.shiftLine(250, "deg", 0.1)
                self.assertClean()
                for to in (270, 272):
                    self.doc.Sheet.set("A1", "=%d deg" % to)
                    self.doc.recompute()
                    self.assertIn("Warning", self.sk.State)
                    self.assertAlmostEqual(self.sweep(), 250, delta=0.1)  # nothing holds it exactly
                    self.assertAlmostEqual(self.sk.Geometry[1].length(), 0.975 * r, delta=1e-4)
                    if opened and to == 270:
                        self.reopen()

    def testAfterARefusedFirstEdit(self):
        """the first edit after opening is refused, the second is one that needs the steps: an arc from 0
        to 250 degrees, a bar of 0.975 r from its end to the X axis; at 270 the bar doesn't reach the axis"""
        r = 4000
        for to in (240, 150):
            with self.subTest(to=to):
                self.close()
                angle = self.arc(r, 250)
                end = V(r * math.cos(math.radians(250)), r * math.sin(math.radians(250)), 0)
                foot = V(end.x - math.sqrt((0.975 * r) ** 2 - end.y**2), 0, 0)
                bar = self.sk.addGeometry(Part.LineSegment(end, foot))
                self.sk.addConstraint([C("Coincident", 0, 2, bar, 1), C("PointOnObject", bar, 2, -1)])
                self.sk.addConstraint(C("Distance", bar, 0.975 * r))
                self.doc.recompute()
                self.assertClean()
                self.reopen()
                self.sk.setDatum(angle, _deg(270))
                self.doc.recompute()
                self.assertIn("Warning", self.sk.State)
                self.assertAlmostEqual(self.sweep(), 250, delta=1e-6)
                self.sk.setDatum(angle, _deg(to))
                self.doc.recompute()
                self.assertClean()
                self.assertAlmostEqual(self.sweep(), to, delta=1e-6)
                self.assertAlmostEqual(self.sk.Geometry[1].length(), 0.975 * r, delta=1e-5)

    def testAConstraintThatFollows(self):
        """a sketch with ties that follow from the others (ops#1601): the first edit after opening, by hand and
        by a formula, is taken as in the session"""
        for formula in (False, True):
            for recompute in (False, True):
                with self.subTest(formula=formula, recompute=recompute):
                    self.close()
                    slot = Following.TestSketchFollowingConstraint("testByAFormula")
                    slot.setUp()
                    self.doc = slot.doc
                    slot._notched_slot()
                    if formula:
                        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
                        sheet.set("A1", "42.5 mm")
                        self.doc.recompute()
                        self.sk.setExpression("Constraints.gap", "Sheet.A1")
                        self.doc.recompute()
                    self.reopen()
                    if recompute:
                        self.doc.recompute()
                    self.assertAlmostEqual(self.gap(), 42.5, delta=1e-5)
                    if formula:
                        self.doc.getObject("Sheet").set("A1", "25.5 mm")
                    else:
                        self.sk.setDatum("gap", _mm(25.5))
                    self.doc.recompute()
                    self.assertAlmostEqual(self.gap(), 25.5, delta=1e-5)
                    self.assertEqual(list(self.sk.ConflictingConstraints), [])
                    self.assertClean()

    def gap(self):
        return (self.sk.getPoint(6, 1) - self.sk.getPoint(8, 2)).Length

    def testConstraintDeletedBeforeTheFirstSolve(self):
        """a constraint deleted first moves the others up: the edit after it is met"""
        index = self.arc(100, 270)
        self.doc.recompute()
        self.reopen()
        self.sk.delConstraint(index - 1)  # the Radius
        self.sk.setDatum(index - 1, _deg(72))
        self.doc.recompute()
        self.assertClean()
        self.assertAlmostEqual(self.sweep(), 72, delta=1e-6)

    def testTheSameValueWrittenAnotherWay(self):
        """a neighbouring double is no edit"""
        index = self.triangle()
        self.doc.recompute()
        self.reopen()
        drawn = self.figure()
        self.sk.setDatum(index, 40 + 7.2e-15)
        self.assertNotEqual(self.sk.Constraints[index].Value, 40.0)
        self.doc.recompute()
        self.assertClean()
        self.assertSame(self.figure(), drawn, 1e-9)
