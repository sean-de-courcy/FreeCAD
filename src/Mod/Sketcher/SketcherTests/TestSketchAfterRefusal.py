# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1617: after a value that no figure fits was refused, the next edit gives the same figure as
without the refusal: in the session and after opening, by hand and by a formula."""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

# the modules, not their classes: a class named here would run its own tests again
from SketcherTests import TestSketchEdgeThroughZero as Edge
from SketcherTests import TestSketchEditJumps as Jumps
from SketcherTests import TestSketchFirstEditAfterOpening as FirstEdit
from SketcherTests import TestSketchSideTurns as Sides

V = App.Vector
C = Sketcher.Constraint


class TestSketchAfterRefusal(unittest.TestCase):
    def setUp(self):
        self.doc = None

    def tearDown(self):
        self._close()

    def _close(self):
        if self.doc is not None:
            App.closeDocument(self.doc.Name)
            self.doc = None

    def _take(self, other):
        """the document that another module's test case made"""
        self._close()
        self.doc = other.doc

    @property
    def sk(self):
        return self.doc.getObject("Sketch")

    def _reopen(self, folder):
        path = os.path.join(folder, "refused.FCStd")
        self.doc.saveAs(path)
        self._close()
        self.doc = App.openDocument(path)

    # ---- the figures: each returns the name of the dimension to edit
    def _pitchCircle(self, kind, over=-5):
        other = Jumps.TestSketchEditJumps("testToothStays")
        other.setUp()
        self._take(other)
        other._onAPitchCircle(kind, over, 50)
        self.sk.renameConstraint(2, "Turn")
        return "Height"

    def _turnedPitchCircle(self, kind):
        """the same with the point 5 degrees over the centre; the angle of the line to the centre is edited"""
        self._pitchCircle(kind, 5)
        return "Turn"

    def _stair(self):
        """a strut from the top to the X axis lets the stair be at most as high as the strut is long"""
        other = Sides.TestSketchSideTurns("testLevelStep")
        other.setUp()
        self._take(other)
        sk = other._outline(Sides._stair(Sides.HEIGHT), (0, 2, 3), Sides.HEIGHT)
        strut = sk.addGeometry(Part.LineSegment(V(0, Sides.HEIGHT, 0), V(-40, 0, 0)))
        sk.addConstraint([C("Coincident", strut, 1, 4, 2), C("PointOnObject", strut, 2, -1)])
        sk.addConstraint(C("Distance", strut, math.hypot(40, Sides.HEIGHT)))
        return "Height"

    def _arm(self):
        """two struts from (20, 100) to the second circle's centre don't reach further than their lengths"""
        other = FirstEdit.TestSketchFirstEditAfterOpening("testArcTyped")
        self._close()
        place = other_arm(other)
        self.doc = other.doc
        sk = self.sk
        first = sk.addGeometry(Part.LineSegment(V(20, 100, 0), V(45, 50, 0)))
        second = sk.addGeometry(Part.LineSegment(V(45, 50, 0), V(45, 0, 0)))
        sk.addConstraint([C("DistanceX", -1, 1, first, 1, 20), C("DistanceY", -1, 1, first, 1, 100)])
        sk.addConstraint([C("Coincident", first, 2, second, 1), C("Coincident", second, 2, 1, 3)])
        sk.addConstraint([C("Distance", first, math.hypot(25, 50)), C("Distance", second, 50)])
        sk.renameConstraint(place, "Place")
        return "Place"

    def _cutCorner(self):
        """ops#1523's rectangle with its corner cut at 145 degrees, its height free; a strut from the width's
        end to the Y axis lets the width be at most as long as the strut"""
        other = Edge.TestSketchEdgeThroughZero("testTurnsRound")
        other.setUp()
        self._close()
        other._corner()
        self.doc, sk = other.Doc, other.sk
        strut = sk.addGeometry(Part.LineSegment(V(44, 0, 0), V(0, -30, 0)))
        sk.addConstraint([C("Coincident", strut, 1, 0, 2), C("PointOnObject", strut, 2, -2)])
        sk.addConstraint(C("Distance", strut, math.hypot(44, 30)))
        return "w"

    # ---- the edits
    def _edit(self, name, value, formula):
        unit = "deg" if name == "Turn" else "mm"
        if formula:
            self.doc.getObject("Sheet").set("A1", f"{value!r} {unit}")
        else:
            self.sk.setDatum(name, App.Units.Quantity(f"{value!r} {unit}"))
        self.doc.recompute()

    def _afterRefusal(self, make, refused, value, check):
        with tempfile.TemporaryDirectory() as folder:
            for before in (None, refused):
                for formula in (False, True):
                    for opened in (False, True):
                        with self.subTest(refused=before, value=value, formula=formula, opened=opened):
                            name = make()
                            self.doc.recompute()
                            if formula:
                                sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
                                unit = "deg" if name == "Turn" else "mm"
                                sheet.set("A1", f"{self.sk.getDatum(name).Value!r} {unit}")
                                self.doc.recompute()
                                self.sk.setExpression("Constraints." + name, "Sheet.A1")
                                self.doc.recompute()
                            self.assertNotIn("Warning", self.sk.State)
                            if before is not None:
                                self._edit(name, before, formula)
                                self.assertIn("Warning", self.sk.State)
                            if opened:
                                self._reopen(folder)
                            self._edit(name, value, formula)
                            self.assertNotIn("Warning", self.sk.State)
                            self.assertEqual(self.sk.solve(), 0)
                            self.assertAlmostEqual(self.sk.getDatum(name).Value, value, 9)
                            check(value)
                            self._close()

    def _assertPoint(self, point, x, y):
        self.assertLess((point - V(x, y, 0)).Length, 1e-6, f"{point}, expected ({x}, {y})")

    def testAPointStaysUnderItsPitchCircle(self):
        """the circle's centre is the end of a line at 50 degrees; the point keeps its x and its side"""
        slope = math.radians(50)
        foot = V(60 - 30 * math.cos(slope), 40 - 30 * math.sin(slope), 0)
        x = 60 + 20 * math.cos(math.radians(-5))

        def check(value):
            centre = foot + V(math.cos(slope), math.sin(slope), 0) * value
            self._assertPoint(self.sk.getPoint(1, 3), centre.x, centre.y)
            self._assertPoint(self.sk.getPoint(2, 1), x, centre.y - math.sqrt(400 - (x - centre.x) ** 2))

        for kind in ("point", "distance"):
            for refused in (120, 300):
                with self.subTest(kind=kind, first=refused):
                    self._afterRefusal(lambda: self._pitchCircle(kind), refused, 33.0, check)

    def testAPointStaysOverItsPitchCircleWhenTheLineTurns(self):
        """an angle that is refused: from 50.2 degrees on the point is out of the circle's reach"""
        foot = V(60 - 30 * math.cos(math.radians(50)), 40 - 30 * math.sin(math.radians(50)), 0)
        x = 60 + 20 * math.cos(math.radians(5))

        def check(value):
            turn = math.radians(value)
            centre = foot + V(math.cos(turn), math.sin(turn), 0) * 30
            self._assertPoint(self.sk.getPoint(1, 3), centre.x, centre.y)
            self._assertPoint(self.sk.getPoint(2, 1), x, centre.y + math.sqrt(400 - (x - centre.x) ** 2))

        for kind in ("point", "distance"):
            for refused, value in ((80.0, 40.0), (170.0, 37.0), (80.0, 45.0)):
                with self.subTest(kind=kind, first=refused):
                    self._afterRefusal(lambda: self._turnedPitchCircle(kind), refused, value, check)

    def testAStepStaysUp(self):
        def check(value):
            for geo, corner in zip(self.sk.Geometry, Sides._stair(value)):
                self._assertPoint(geo.StartPoint, *corner)

        for value in (18.0, 10.0):
            self._afterRefusal(self._stair, 300.0, value, check)

    def testALineKeepsItsSideOfTheCircle(self):
        def check(value):
            line = self.sk.Geometry[2]
            self._assertPoint(line.StartPoint, 10, 0)
            self._assertPoint(line.EndPoint, value - 6, 0)

        for value in (33.0, 24.0):
            self._afterRefusal(self._arm, 400.0, value, check)

    def testALineStillTurnsRound(self):
        """narrower than 37.8 the cut's ends pass each other: the line turns round and the free height stays"""

        def check(value):
            line, q = self.sk.Geometry[2], Edge.TestSketchEdgeThroughZero
            self._assertPoint(line.StartPoint, value, (q.Q - value * q.CO) / q.SI)
            self._assertPoint(line.EndPoint, (q.Q - 26 * q.SI) / q.CO, 26)

        for value in (40.0, 34.0, 31.0, 6.0):
            self._afterRefusal(self._cutCorner, 300.0, value, check)

    def testNothingTurnsWhileTheWidthIsRefused(self):
        """with the width still refused, another angle moves the cut and leaves the width; then the width fits"""
        for angle in (143.0, 147.0):
            with self.subTest(angle=angle):
                self._cutCorner()
                self._edit("w", 300.0, False)
                self.sk.setDatum("ang", App.Units.Quantity(angle, App.Units.Angle))
                self.doc.recompute()
                self.assertIn("Warning", self.sk.State)
                line, way = self.sk.Geometry[2], math.radians(angle)
                self.assertAlmostEqual(line.StartPoint.x, 44, 3)  # nothing holds it while 300 is left out
                along = line.EndPoint - line.StartPoint
                self.assertAlmostEqual(along.x / along.Length, math.cos(way), 6)
                self.assertAlmostEqual(along.y / along.Length, math.sin(way), 6)
                self._edit("w", 43.0, False)
                self.assertNotIn("Warning", self.sk.State)
                self.assertEqual(self.sk.solve(), 0)
                self.assertAlmostEqual(self.sk.Geometry[2].StartPoint.x, 43, 6)
            self._close()

    def _steps(self, *steps):
        """the stair after steps that are each (dimension, value, whether it is refused), or None for an undo"""
        for formula in (False, True):
            with self.subTest(steps=steps, formula=formula):
                self._stair()
                sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
                names = {"Height": "A1", "Strut": "A2"}
                self.sk.renameConstraint(len(self.sk.Constraints) - 1, "Strut")
                for name, cell in names.items():
                    sheet.set(cell, f"{self.sk.getDatum(name).Value!r} mm")
                self.doc.recompute()
                for name, cell in names.items() if formula else ():
                    self.sk.setExpression("Constraints." + name, "Sheet." + cell)
                self.doc.recompute()
                self.doc.UndoMode = 1
                for step in steps:
                    if step is None:
                        self.doc.undo()
                        self.doc.recompute()
                        continue
                    name, value, refused = step
                    self.doc.openTransaction("edit")
                    if formula:
                        sheet.set(names[name], f"{value!r} mm")
                    else:
                        self.sk.setDatum(name, App.Units.Quantity(value, App.Units.Length))
                    self.doc.recompute()
                    self.doc.commitTransaction()
                    self.assertEqual("Warning" in self.sk.State, refused, step)
                self.assertEqual(self.sk.solve(), 0)
                for geo, corner in zip(self.sk.Geometry, Sides._stair(self.sk.getDatum("Height").Value)):
                    self._assertPoint(geo.StartPoint, *corner)
            self._close()

    def testTheValueFromBefore(self):
        self._steps(("Height", 300.0, True), ("Height", Sides.HEIGHT, False))

    def testUndoneThenEdited(self):
        for value in (18.0, 10.0):
            self._steps(("Height", 300.0, True), None, ("Height", value, False))
            self._steps(("Height", 30.0, False), None, ("Height", value, False))

    def testAnotherDimensionMakesRoom(self):
        """the strut is made longer while the height is still refused: both values then fit"""
        self._steps(("Height", 60.0, True), ("Strut", 80.0, False))

    # ---- what stays as it was
    def testARecomputeAfterARefusalIsNoEdit(self):
        """the refused value stands and nothing moves, also where the sketch is computed again"""
        for make, refused in ((lambda: self._pitchCircle("point"), 300.0), (self._stair, 300.0), (self._arm, 400.0)):
            name = make()
            self.doc.recompute()
            ends = lambda: [self.sk.getPoint(i, 1) for i in range(len(self.sk.Geometry)) if i != 1]
            before = ends()
            self._edit(name, refused, False)
            for _ in range(2):
                self.sk.touch()
                self.doc.recompute()
                self.assertIn("Warning", self.sk.State)
                for now, drawn in zip(ends(), before):
                    self.assertLess((now - drawn).Length, 1e-6)
            self._close()


def other_arm(other):
    """the figure of TestSketchFirstEditAfterOpening, whose setUp() makes a folder that nothing removes"""
    other.doc = None
    return other.arm() - 1
