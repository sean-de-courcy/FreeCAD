# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1586: an edit of a sketch with a split curve must give the outline that the same sketch gives with the curve in one piece, or say that it can't (notes/split-outline-1586.md)."""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-5


def _line(x1, y1, x2, y2):
    return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))


def _circle(x, y, r):
    return Part.Circle(V(x, y, 0), V(0, 0, 1), r)


def _arc(x, y, r, start, end):
    return Part.ArcOfCircle(_circle(x, y, r), math.radians(start), math.radians(end))


class TestSketchSplitOutline(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchSplitOutline")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- helpers
    def _sketch(self, geometry, constraints, dims, cuts=()):
        """dims: name -> constraint arguments; cuts: points where the Split tool is clicked"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry(geometry)
        sk.addConstraint(constraints)
        for name, args in dims.items():
            sk.renameConstraint(sk.addConstraint(C(*args)), name)
        for x, y in cuts:
            point = V(x, y, 0)
            offsets = [Part.Vertex(point).distToShape(g.toShape())[0] for g in sk.Geometry]
            sk.split(offsets.index(min(offsets)), point)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.ConflictingConstraints), [])
        return sk

    def _set(self, sk, name, value, unit=App.Units.Length):
        sk.setDatum(name, App.Units.Quantity(value, unit))
        self.doc.recompute()

    def _solved(self, sk):
        self.assertEqual(sk.solve(), 0)
        self.assertTrue(sk.isValid())
        self.assertEqual(list(sk.ConflictingConstraints), [])

    def _refused(self, sk, name="h"):
        named = [sk.Constraints[tag - 1].Name for tag in sk.ConflictingConstraints]
        self.assertIn(name, named)

    @staticmethod
    def _sweep(arc):
        return math.degrees(arc.LastParameter - arc.FirstParameter)

    def _arcs(self, sk, geos, start, end, radius, centre=(0, 0), share=0.01):
        """the pieces run from angle start to end (degrees) one after the other, each some of it"""
        at = start
        for geo in geos:
            arc = sk.Geometry[geo]
            self.assertAlmostEqual(arc.Radius, radius, 5)
            self.assertLess((arc.Center - V(*centre, 0)).Length, TOL)
            off = (math.degrees(arc.FirstParameter) - at + 180.0) % 360.0 - 180.0
            self.assertAlmostEqual(off, 0.0, 3)
            self.assertGreater(self._sweep(arc), share * (end - start))
            at += self._sweep(arc)
        self.assertAlmostEqual(at, end, 3)

    # ---- the figures
    def _cap(self, cuts=(60,), height=1.0):
        """a D shape: an arc of radius 10 about the origin over a level line, cut at angles `cuts`"""
        a = math.degrees(math.asin(height / 10))
        x = math.sqrt(100 - height**2)
        return self._sketch(
            [_arc(0, 0, 10, a, 180 - a), _line(-x, height, x, height)],
            [C("Coincident", 0, 3, -1, 1), C("Coincident", 0, 2, 1, 1)]
            + [C("Coincident", 0, 1, 1, 2), C("Horizontal", 1)],
            {"r": ("Radius", 0, 10.0), "h": ("DistanceY", -1, 1, 1, 1, height)},
            [(10 * math.cos(math.radians(c)), 10 * math.sin(math.radians(c))) for c in cuts],
        )

    def _capIs(self, sk, geos, height, radius=10.0):
        a = math.degrees(math.asin(height / radius))
        self._arcs(sk, geos, a, 180 - a, radius)
        x = math.sqrt(radius**2 - height**2)
        line = sk.Geometry[1]
        self.assertLess((line.StartPoint - V(-x, height, 0)).Length, TOL)
        self.assertLess((line.EndPoint - V(x, height, 0)).Length, TOL)
        self.assertEqual([wire.isClosed() for wire in sk.Shape.Wires], [True])
        length = math.radians(180 - 2 * a) * radius + 2 * x
        self.assertAlmostEqual(sk.Shape.Length, length, 4)

    def _arm(self, split=True, cutter=False):
        """a level line from a circle at the origin to one at 45, cut at 23; r1 is the second radius"""
        geometry = [_circle(0, 0, 10), _circle(45, 0, 6), _line(10, 0, 39, 0)]
        constraints = [C("Coincident", 0, 3, -1, 1), C("PointOnObject", 1, 3, -1)]
        constraints += [C("PointOnObject", 2, 1, 0), C("PointOnObject", 2, 2, 1)]
        constraints += [C("Horizontal", 2), C("PointOnObject", 2, 1, -1)]
        constraints += [C("Radius", 0, 10.0)]
        dims = {"D": ("DistanceX", -1, 1, 1, 3, 45.0), "r1": ("Radius", 1, 6.0)}
        sk = self._sketch(geometry, constraints, dims, [(23, 0)] if split else [])
        if cutter:
            foot = len(sk.Geometry)
            sk.addGeometry(_line(33, 0, 33, 20))
            sk.addConstraint([C("Vertical", foot), C("PointOnObject", foot, 1, foot - 1)])
            sk.addConstraint([C("DistanceX", -1, 1, foot, 1, 33.0), C("DistanceY", foot, 1, foot, 2, 20.0)])
            self.doc.recompute()
            self.assertEqual(sk.solve(), 0)
        return sk

    def _armIs(self, sk, start, end, pieces=(2, 3)):
        at = V(start, 0, 0)
        for geo in pieces:
            line = sk.Geometry[geo]
            self.assertLess((line.StartPoint - at).Length, TOL)
            self.assertGreater(line.EndPoint.x - line.StartPoint.x, 0.01 * (end - start))
            at = line.EndPoint
        self.assertLess((at - V(end, 0, 0)).Length, TOL)

    # ---- arcs
    def testAnArcsEndPassesItsSplitPoint(self):
        for height in (9.0, 9.4, 9.9):
            with self.subTest(height=height):
                sk = self._cap()
                self._set(sk, "h", height)
                self._solved(sk)
                self._capIs(sk, (0, 2), height)

    def testThePiecesKeepTheirShares(self):
        sk = self._cap()
        first, second = (self._sweep(sk.Geometry[geo]) for geo in (0, 2))
        self._set(sk, "h", 9.0)
        self._solved(sk)
        now = [self._sweep(sk.Geometry[geo]) for geo in (0, 2)]
        self.assertAlmostEqual(now[0] / sum(now), first / (first + second), 3)

    def testAnEditShortOfTheSplitPointLeavesItAlone(self):
        """right before this change: the split point stays"""
        for height in (-6.0, 5.0, 8.6):
            with self.subTest(height=height):
                sk = self._cap()
                self._set(sk, "h", height)
                self._solved(sk)
                self._capIs(sk, (0, 2), height)
                self.assertLess((sk.Geometry[0].EndPoint - V(5, math.sqrt(75), 0)).Length, 1e-3)

    def testInSmallSteps(self):
        sk = self._cap()
        for height in (3.0, 5.0, 7.0, 8.0, 8.5, 9.0, 9.5):
            self._set(sk, "h", height)
            self._solved(sk)
            self._capIs(sk, (0, 2), height)

    def testThereAndBack(self):
        sk = self._cap()
        for height in (9.0, 1.0, 9.5, 5.0):
            self._set(sk, "h", height)
            self._solved(sk)
            self._capIs(sk, (0, 2), height)

    def testThreePieces(self):
        sk = self._cap((60, 140))
        order = sorted((0, 2, 3), key=lambda geo: sk.Geometry[geo].FirstParameter)
        for height in (8.0, 9.5):  # past one split point, past both
            self._set(sk, "h", height)
            self._solved(sk)
            self._capIs(sk, order, height)

    def testRadius(self):
        sk = self._cap((25,), 4.0)
        self._set(sk, "r", 5.0)
        self._solved(sk)
        self._capIs(sk, (0, 2), 4.0, 5.0)

    def testAFilletCutNearItsEnd(self):
        """a round in a corner of 80 degrees: its ends keep their angles, whatever its radius"""
        t = math.radians(80)
        k = 6 / math.tan(t / 2)
        cut = math.radians(184)
        for radius in (4.7, 3.0, 9.0):
            with self.subTest(radius=radius):
                sk = self._sketch(
                    [_arc(k, 6, 6, 170, 270), _line(k, 0, 30, 0)]
                    + [_line(k * math.cos(t), k * math.sin(t), 30 * math.cos(t), 30 * math.sin(t))],
                    [C("Tangent", 0, 2, 1, 1), C("Tangent", 0, 1, 2, 1), C("PointOnObject", 1, 1, -1)]
                    + [C("PointOnObject", 1, 2, -1), C("PointOnObject", -1, 1, 2)]
                    + [C("DistanceX", -1, 1, 1, 2, 30.0), C("Distance", -1, 1, 2, 2, 30.0)]
                    + [C("Angle", -1, 1, 2, 1, t)],
                    {"r": ("Radius", 0, 6.0)},
                    [(k + 6 * math.cos(cut), 6 + 6 * math.sin(cut))],
                )
                self._set(sk, "r", radius)
                self._solved(sk)
                self._arcs(sk, (0, 3), 170, 270, radius, (radius / math.tan(t / 2), radius))

    def testSomethingTiedToTheSplitPointFollows(self):
        """an upright from the split point to a level at 14: free to move along with it"""
        sk = self._cap()
        point = sk.Geometry[0].EndPoint
        sk.addGeometry(_line(point.x, point.y, point.x, 14))
        sk.addConstraint([C("Coincident", 3, 1, 0, 2), C("Vertical", 3), C("DistanceY", -1, 1, 3, 2, 14.0)])
        self._set(sk, "h", 9.2)
        self._solved(sk)
        self._arcs(sk, (0, 2), math.degrees(math.asin(0.92)), 180 - math.degrees(math.asin(0.92)), 10)
        upright = sk.Geometry[3]
        self.assertLess((upright.StartPoint - sk.Geometry[0].EndPoint).Length, TOL)
        self.assertAlmostEqual(upright.EndPoint.y, 14.0, 5)
        self.assertAlmostEqual(upright.EndPoint.x, upright.StartPoint.x, 5)

    def testAHeldSplitPointIsRefused(self):
        """a spoke at 60 degrees holds the split point: no arc from 67 to 113 degrees goes through it"""
        sk = self._cap()
        point = sk.Geometry[0].EndPoint
        sk.addGeometry(_line(0, 0, point.x, point.y))
        sk.addConstraint([C("Coincident", 3, 1, -1, 1), C("Coincident", 3, 2, 0, 2)])
        sk.addConstraint(C("Angle", -1, 1, 3, 1, math.radians(60)))
        self._set(sk, "h", 9.2)
        with tempfile.TemporaryDirectory() as folder:
            for step in ("edited", "recomputed", "again", "reopened"):
                with self.subTest(step=step):
                    if step == "reopened":
                        path = os.path.join(folder, "held.FCStd")
                        self.doc.saveAs(path)
                        App.closeDocument(self.doc.Name)
                        self.doc = App.openDocument(path)
                        sk = self.doc.getObject("Sketch")
                    if step != "edited":
                        sk.touch()
                        self.doc.recompute()
                    self._refused(sk)
                    self._arcs(
                        sk, (0, 2), math.degrees(math.asin(0.1)), 180 - math.degrees(math.asin(0.1)), 10
                    )
        self._set(sk, "h", 5.0)
        self._solved(sk)
        self._arcs(sk, (0, 2), 30, 150, 10)

    def testAPieceWithItsOwnSweep(self):
        """the first piece is held at 50 degrees: it fits into 74 degrees, not into 46"""
        sk = self._cap((55,))
        sweep = sk.Geometry[0].LastParameter - sk.Geometry[0].FirstParameter
        sk.addConstraint(C("Angle", 0, sweep))
        self._set(sk, "h", 8.0)
        self._solved(sk)
        self._capIs(sk, (0, 2), 8.0)
        self._set(sk, "h", 9.2)
        self._refused(sk)
        self._arcs(sk, (0, 2), math.degrees(math.asin(0.8)), 180 - math.degrees(math.asin(0.8)), 10)

    def testUndoBackToARefusal(self):
        """the figure that was refused stays, with its warning"""
        self.doc.UndoMode = 1
        sk = self._cap()
        point = sk.Geometry[0].EndPoint
        sk.addGeometry(_line(0, 0, point.x, point.y))
        sk.addConstraint([C("Coincident", 3, 1, -1, 1), C("Coincident", 3, 2, 0, 2)])
        sk.addConstraint(C("Angle", -1, 1, 3, 1, math.radians(60)))
        for height in (9.2, 5.0):
            self.doc.openTransaction("edit")
            self._set(sk, "h", height)
            self.doc.commitTransaction()
        self.doc.undo()
        for step in ("undone", "recomputed"):
            with self.subTest(step=step):
                sk.touch()
                self.doc.recompute()
                self._refused(sk)
                self._arcs(sk, (0, 2), math.degrees(math.asin(0.1)), 180 - math.degrees(math.asin(0.1)), 10)

    def testTheLastOfThreePiecesWithItsOwnSweep(self):
        """held at 30 degrees it still fits into 46"""
        sk = self._cap((60, 150 - math.degrees(math.asin(0.1))))
        order = sorted((0, 2, 3), key=lambda geo: sk.Geometry[geo].FirstParameter)
        sk.addConstraint(C("Angle", order[-1], math.radians(30)))
        self.assertAlmostEqual(self._sweep(sk.Geometry[order[-1]]), 30, 4)
        self._set(sk, "h", 9.2)
        self._solved(sk)
        self._capIs(sk, order, 9.2)
        self.assertAlmostEqual(self._sweep(sk.Geometry[order[-1]]), 30, 4)

    def testPiecesTiedOtherwise(self):
        """two arcs drawn end to end: by a Tangent and an Equal, or both on the end of a spoke"""
        a, m = math.asin(0.1), math.radians(60)
        x = 10 * math.cos(a)
        for tie in ("tangent", "spoke"):
            with self.subTest(tie=tie):
                geometry = [_arc(0, 0, 10, math.degrees(a), 60), _line(-x, 1, x, 1)]
                geometry += [_arc(0, 0, 10, 60, 180 - math.degrees(a))]
                constraints = [C("Coincident", 0, 3, -1, 1), C("Coincident", 0, 1, 1, 2)]
                constraints += [C("Coincident", 2, 2, 1, 1), C("Horizontal", 1)]
                if tie == "tangent":
                    constraints += [C("Tangent", 0, 2, 2, 1), C("Equal", 0, 2)]
                else:
                    geometry += [_line(0, 0, 10 * math.cos(m), 10 * math.sin(m))]
                    constraints += [C("Coincident", 2, 3, -1, 1), C("Coincident", 3, 1, -1, 1)]
                    constraints += [C("Coincident", 0, 2, 3, 2), C("Coincident", 2, 1, 3, 2)]
                dims = {"r": ("Radius", 0, 10.0), "h": ("DistanceY", -1, 1, 1, 1, 1.0)}
                sk = self._sketch(geometry, constraints, dims)
                self._set(sk, "h", 9.2)
                self._solved(sk)
                end = math.degrees(math.asin(0.92))
                self._arcs(sk, (0, 2), end, 180 - end, 10)

    def testASplitPointBeyondAngleZero(self):
        """an arc about angle 0, cut beyond it, closed by an upright at x"""
        for cut in (20, -20):
            with self.subTest(cut=cut):
                a = math.acos(0.1)
                y = 10 * math.sin(a)
                sk = self._sketch(
                    [_arc(0, 0, 10, -math.degrees(a), math.degrees(a)), _line(1, y, 1, -y)],
                    [C("Coincident", 0, 3, -1, 1), C("Coincident", 0, 2, 1, 1)]
                    + [C("Coincident", 0, 1, 1, 2), C("Vertical", 1)],
                    {"r": ("Radius", 0, 10.0), "x": ("DistanceX", -1, 1, 1, 1, 1.0)},
                    [(10 * math.cos(math.radians(cut)), 10 * math.sin(math.radians(cut)))],
                )
                for x in (9.8, 1.0, 9.9):
                    self._set(sk, "x", x)
                    self._solved(sk)
                    end = math.degrees(math.acos(x / 10))
                    self._arcs(sk, (0, 2), -end, end, 10)

    def testAReferenceDimensionTellsTheFigure(self):
        sk = self._cap()
        shown = sk.addConstraint(C("DistanceX", 1, 1, 1, 2, 1.0))
        sk.setDriving(shown, False)
        self._set(sk, "h", 9.0)
        self._solved(sk)
        self._capIs(sk, (0, 2), 9.0)
        self.assertAlmostEqual(sk.getDatum(shown).Value, 2 * math.sqrt(19), 5)

    def testARingOfTwoArcs(self):
        """right before this change: two arcs that close on each other go round once"""
        sk = self._sketch(
            [_arc(0, 0, 10, 10, 180), _arc(0, 0, 10, 180, 370)],
            [C("Coincident", 0, 3, -1, 1), C("Coincident", 1, 3, -1, 1)]
            + [C("Coincident", 0, 2, 1, 1), C("Coincident", 1, 2, 0, 1)],
            {"r": ("Radius", 0, 10.0), "h": ("DistanceY", -1, 1, 0, 1, 10 * math.sin(math.radians(10)))},
        )
        for height in (5.0, 9.5, -5.0):
            self._set(sk, "h", height)
            self._solved(sk)
            self.assertAlmostEqual(self._sweep(sk.Geometry[0]) + self._sweep(sk.Geometry[1]), 360, 3)

    def testUndoAndReopen(self):
        self.doc.UndoMode = 1
        sk = self._cap()
        self.doc.openTransaction("edit")
        self._set(sk, "h", 9.0)
        self.doc.commitTransaction()
        self._capIs(sk, (0, 2), 9.0)
        self.doc.undo()
        self.doc.recompute()
        self._capIs(sk, (0, 2), 1.0)
        self.doc.redo()
        self.doc.recompute()
        self._capIs(sk, (0, 2), 9.0)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "split.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            sk = self.doc.getObject("Sketch")
            sk.touch()
            self.doc.recompute()
            self._solved(sk)
            self._capIs(sk, (0, 2), 9.0)

    # ---- a split line that ends on a circle
    def testTheArmKeepsItsSideOfTheCircle(self):
        for radius in (20.0, 25.0, 30.0, 34.0):
            with self.subTest(radius=radius):
                sk = self._arm()
                self._set(sk, "r1", radius)
                self._solved(sk)
                self._armIs(sk, 10, 45 - radius)

    def testTheArmWithALineOnIt(self):
        for radius in (25.0, 30.0, 34.0):
            with self.subTest(radius=radius):
                sk = self._arm(cutter=True)
                self._set(sk, "r1", radius)
                self._solved(sk)
                self._armIs(sk, 10, 45 - radius)

    def testTheArmsCircleComesNearer(self):
        for distance in (33.0, 24.0, 18.0):
            with self.subTest(distance=distance):
                sk = self._arm()
                self._set(sk, "D", distance)
                self._solved(sk)
                self._armIs(sk, 10, distance - 6)

    def testTheArmInOnePiece(self):
        """the same fault without a split"""
        for name, value in (("D", 33.2), ("D", 24.0), ("D", 18.0), ("r1", 25.0), ("r1", 34.0)):
            with self.subTest(name=name, value=value):
                sk = self._arm(split=False)
                self._set(sk, name, value)
                self._solved(sk)
                end = value - 6 if name == "D" else 45 - value
                self._armIs(sk, 10, end, (2,))

    def testTheArmEndsOnAnArc(self):
        """the same with an arc for the second circle, long enough to have both crossings"""
        for name, value in (("D", 24.0), ("D", 18.0), ("r1", 25.0), ("r1", 34.0)):
            with self.subTest(name=name, value=value):
                sk = self._sketch(
                    [_circle(0, 0, 10), _arc(45, 0, 6, -30, 210), _line(10, 0, 39, 0)],
                    [C("Coincident", 0, 3, -1, 1), C("PointOnObject", 1, 3, -1), C("Radius", 0, 10.0)]
                    + [C("PointOnObject", 2, 1, 0), C("PointOnObject", 2, 2, 1), C("Horizontal", 2)]
                    + [C("PointOnObject", 2, 1, -1)],
                    {"D": ("DistanceX", -1, 1, 1, 3, 45.0), "r1": ("Radius", 1, 6.0)},
                )
                self._set(sk, name, value)
                self._solved(sk)
                self._armIs(sk, 10, value - 6 if name == "D" else 45 - value, (2,))

    def testARodThatPassesTheTangentPlace(self):
        """right before this change: a rod of a given length swings past the place where it is tangent"""
        for length in (3.0, 4.0, 6.0, 9.0, 12.0, 15.5):
            with self.subTest(length=length):
                doc = App.newDocument("Rod")
                try:
                    sk = doc.addObject("Sketcher::SketchObject", "Sketch")
                    sk.addGeometry([_circle(0, 0, 10), _line(11.2, 0, 7.5, 3.5)])
                    sk.addConstraint([C("Coincident", 0, 3, -1, 1), C("Radius", 0, 10.0)])
                    sk.addConstraint([C("PointOnObject", 1, 1, -1), C("DistanceX", -1, 1, 1, 1, 11.2)])
                    sk.addConstraint(C("PointOnObject", 1, 2, 0))
                    sk.renameConstraint(sk.addConstraint(C("Distance", 1, 5.1)), "L")
                    self.assertEqual(sk.solve(), 0)
                    sk.setDatum("L", length)
                    doc.recompute()
                    self._solved(sk)
                    end = sk.Geometry[1].EndPoint
                    x = (11.2**2 + 100 - length**2) / 22.4
                    self.assertLess((end - V(x, math.sqrt(100 - x * x), 0)).Length, TOL)
                finally:
                    App.closeDocument(doc.Name)

    def testAnArmDrawnToTheFarSideStaysThere(self):
        """right before this change"""
        sk = self._sketch(
            [_circle(0, 0, 10), _circle(45, 0, 6), _line(10, 0, 51, 0)],
            [C("Coincident", 0, 3, -1, 1), C("PointOnObject", 1, 3, -1), C("PointOnObject", 2, 1, 0)]
            + [C("PointOnObject", 2, 2, 1), C("Horizontal", 2), C("PointOnObject", 2, 1, -1)]
            + [C("Radius", 0, 10.0)],
            {"D": ("DistanceX", -1, 1, 1, 3, 45.0), "r1": ("Radius", 1, 6.0)},
            [(23, 0)],
        )
        for radius in (20.0, 3.0):
            self._set(sk, "r1", radius)
            self._solved(sk)
            self._armIs(sk, 10, 45 + radius)
