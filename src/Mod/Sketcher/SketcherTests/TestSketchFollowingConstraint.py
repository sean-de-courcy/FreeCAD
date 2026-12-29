# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1601: a sketch in which a constraint already follows from the others, as after Trim and Split.
An edited dimension and a drag go as if that constraint were not there, and it holds all the same
(notes/following-constraint-1601.md)."""

import math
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


class TestSketchFollowingConstraint(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchFollowingConstraint")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- helpers
    def _sketch(self, geometry, constraints):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry(geometry)
        sk.addConstraint(constraints)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.ConflictingConstraints), [])
        return sk

    def _set(self, sk, name, value):
        sk.setDatum(name, App.Units.Quantity(value, App.Units.Length))
        self.doc.recompute()

    def _solved(self, sk):
        self.assertEqual(sk.solve(), 0)
        self.assertTrue(sk.isValid())
        self.assertEqual(list(sk.ConflictingConstraints), [])

    def _direction(self, sk, geo, pos):
        """the way the curve runs at its start (1) or end (2)"""
        g = sk.Geometry[geo]
        if isinstance(g, Part.LineSegment):
            way = g.EndPoint - g.StartPoint
        else:
            radius = sk.getPoint(geo, pos) - g.Center
            way = V(-radius.y, radius.x, 0)
        return way.normalize()

    def _holds(self, sk):
        """the ties of the figure, measured: nothing is asked of the solver"""
        for c in sk.Constraints:
            if c.Type in ("Coincident", "Tangent") and c.SecondPos:
                gap = sk.getPoint(c.First, c.FirstPos) - sk.getPoint(c.Second, c.SecondPos)
                self.assertLess(gap.Length, TOL, c)
            if c.Type == "Tangent" and c.SecondPos:
                a = self._direction(sk, c.First, c.FirstPos)
                b = self._direction(sk, c.Second, c.SecondPos)
                self.assertGreater(a * b, 1 - TOL, c)  # on along the outline, no cusp
            if c.Type == "Horizontal":
                self.assertLess(abs(self._direction(sk, c.First, 1).y), TOL, c)
            if c.Type == "Equal":
                self.assertAlmostEqual(sk.Geometry[c.First].Radius, sk.Geometry[c.Second].Radius, 6)
            if c.Type == "PointOnObject":
                line = sk.Geometry[c.Second]
                off = (sk.getPoint(c.First, c.FirstPos) - line.StartPoint).cross(
                    self._direction(sk, c.Second, 1)
                )
                self.assertLess(off.Length, TOL, c)

    def _ways(self, sk):
        return [
            self._direction(sk, i, 1) for i, g in enumerate(sk.Geometry) if isinstance(g, Part.LineSegment)
        ]

    def _figure(self, sk):
        return [sk.getPoint(i, pos) for i in range(len(sk.Geometry)) for pos in (1, 2)]

    def _same(self, got, want):
        for a, b in zip(got, want):
            self.assertLess((a - b).Length, 1e-5)

    # ---- the figures
    def _notched_slot(self):
        """A slot 16 high with a notch in its upper side, its lines cut in pieces. The pieces of the upper side
        are tied to each other and to the ends more often than needed. `gap` goes from the notch to a line
        that nothing else holds, (44.5, 15) to (60, 15)"""
        sk = self._sketch(
            [
                _arc(0, 0, 8, 90, 270),
                _arc(55.5, 0, 8, 270, 450),
                _line(0, -8, 24.975, -8),
                _line(55.5, 8, 48.5, 8),
                _arc(2, 11.5, 3.5, 90, 270),
                _line(4, 8, 14, 8),
                _line(44.5, 15, 60, 15),
                _line(14, 8, 4, 8),
                _line(4, 15, 2, 15),
                _line(2, 8, 0, 8),
                _line(24.975, -8, 55.5, -8),
            ],
            [
                C("Tangent", 0, 2, 2, 1),
                C("Tangent", 10, 2, 1, 1),
                C("Tangent", 1, 2, 3, 1),
                C("Tangent", 9, 2, 0, 1),
                C("Equal", 0, 1),
                C("Tangent", 8, 2, 4, 1),
                C("Horizontal", 5),
                C("PointOnObject", 4, 2, 5),
                C("TangentViaPoint", 4, 5, 4, 2),
                C("Coincident", 5, 2, 7, 1),
                C("Tangent", 3, 7),
                C("Coincident", 9, 1, 4, 2),
                C("Tangent", 7, 9),
                C("Horizontal", 2),
                C("Tangent", 2, 2, 10, 1),
            ],
        )
        sk.renameConstraint(sk.addConstraint(C("Distance", 6, 1, 8, 2, 42.5)), "gap")
        self.doc.recompute()
        self.assertNotEqual(list(sk.RedundantConstraints), [], "no constraint follows from the others")
        return sk

    def _slot_with_ends_on_a_line(self):
        """_notched_slot(), where the line of the gap goes on to the notch by a second one, 11, and two short lines
        end on that: at (23, 15) and (14, 15)"""
        sk = self._notched_slot()
        geometry = sk.Geometry
        geometry[6] = _line(44.5, 15, 29.425, 15)
        sk.Geometry = geometry
        sk.addGeometry([_line(29.425, 15, 11, 15), _line(23, 15, 23, 12), _line(14, 15, 14, 18)])
        sk.addConstraint(
            [
                C("Tangent", 6, 2, 11, 1),
                C("PointOnObject", 12, 1, 11),
                C("PointOnObject", 13, 1, 11),
                C("Vertical", 12),
                C("Vertical", 13),
                C("Distance", 6, 15.075),
                C("Tangent", 6, 8),
            ]
        )
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertNotEqual(list(sk.RedundantConstraints), [], "no constraint follows from the others")
        return sk

    def _crossed_slot(self):
        """a slot 16 high that two U-shaped cuts cross at its left end; the inner end of one piece, (2, 15) on
        line 7, is held by nothing"""
        sk = self._sketch(
            [
                _arc(0, 0, 8, 90, 270),
                _arc(56, 0, 8, 270, 450),
                _line(0, -8, 2, -8),
                _line(56, 8, 48, 8),
                _arc(5.5, -17.5, 3.5, 180, 360),
                _arc(5.5, 16.5, 3.5, 0, 180),
                _line(9, -17.5, 9, -8),
                _line(2, 16.5, 2, 15),
                _line(-2.5, 8, 0, 8),
                _line(9, 8, 2, 8),
                _line(48, -8, 56, -8),
                _line(9, 8, 9, 16.5),
            ],
            [
                C("Tangent", 0, 2, 2, 1),
                C("Tangent", 10, 2, 1, 1),
                C("Tangent", 1, 2, 3, 1),
                C("Equal", 0, 1),
                C("Tangent", 11, 2, 5, 1),
                C("Tangent", 5, 2, 7, 1),
                C("PointOnObject", 0, 1, 9),
                C("Tangent", 3, 9),
                C("Coincident", 9, 1, 11, 1),
                C("Horizontal", 2),
                C("Tangent", 2, 10),
                C("Horizontal", 8),
                C("PointOnObject", 11, 1, 8),
                C("Coincident", 8, 2, 0, 1),
                C("PointOnObject", 9, 2, 8),
            ],
        )
        self.assertNotEqual(list(sk.RedundantConstraints), [], "no constraint follows from the others")
        return sk

    def _trimmed_slot(self):
        """as the user makes it: a slot 14 high, a line across it and one through its smooth corner, and Trim there
        twice. One constraint too many is left, and does no harm"""
        sk = self._sketch(
            [
                _arc(0, 0, 7, 90, 270),
                _arc(56, 0, 7, 270, 450),
                _line(0, -7, 56, -7),
                _line(56, 7, 0, 7),
                _line(10, -20, 10, 20),
                _line(0, -20, 0, 20),
            ],
            [
                C("Tangent", 0, 2, 2, 1),
                C("Tangent", 2, 2, 1, 1),
                C("Tangent", 1, 2, 3, 1),
                C("Tangent", 3, 2, 0, 1),
                C("Equal", 0, 1),
                C("Horizontal", 2),
                C("Vertical", 4),
                C("Vertical", 5),
                C("Coincident", 0, 3, -1, 1),
                C("DistanceX", 0, 3, 1, 3, 56.0),
                C("DistanceX", -1, 1, 4, 1, 10.0),
            ],
        )
        sk.renameConstraint(sk.addConstraint(C("Radius", 0, 7.0)), "r")
        for x, y in ((5, 7), (0, 0)):
            cut = min(
                range(len(sk.Geometry)),
                key=lambda i: sk.Geometry[i].toShape().distToShape(Part.Vertex(V(x, y, 0)))[0],
            )
            sk.trim(cut, V(x, y, 0))
            self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertNotEqual(list(sk.RedundantConstraints), [], "no constraint follows from the others")
        return sk

    def _on_projected_lines(self):
        """ops#1453: a round of r 5 on the ends of two projected lines and tangent to both, and
        a line along each of two more. The tangencies and directions say it twice"""
        base = self.doc.addObject("Sketcher::SketchObject", "Base")
        base.addGeometry(
            [_line(5, 0, 40, 0), _line(40, 0, 40, 30), _line(40, 30, 0, 30), _line(0, 30, 0, 5)]
        )
        self.doc.recompute()
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        for i in range(1, 5):
            sk.addExternal("Base", f"Edge{i}")
        sk.addGeometry([_arc(5, 5, 5, 180, 270), _line(40, 0, 40, 20), _line(40, 30, 10, 30)])
        sk.addConstraint(
            [
                C("Tangent", 0, -6),
                C("Tangent", 0, -3),
                C("Coincident", 0, 1, -6, 2),
                C("Coincident", 0, 2, -3, 1),
                C("Coincident", 1, 1, -4, 1),
                C("Parallel", 1, -4),
                C("PointOnObject", 1, 2, -4),
                C("Coincident", 2, 1, -5, 1),
                C("Parallel", 2, -5),
                C("PointOnObject", 2, 2, -5),
                C("Perpendicular", 1, 2),
            ]
        )
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 2)
        self.assertNotEqual(list(sk.RedundantConstraints), [], "no constraint follows from the others")
        return base, sk

    # ---- the edited dimension
    def testTheEditArrives(self):
        for value in (34.0, 25.5, 20.0, 55.0):
            with self.subTest(gap=value):
                sk = self._notched_slot()
                before, ways = self._figure(sk), self._ways(sk)
                self._set(sk, "gap", value)
                self._solved(sk)
                self.assertAlmostEqual((sk.getPoint(6, 1) - sk.getPoint(8, 2)).Length, value, 6)
                self._holds(sk)
                for now, drawn in zip(self._ways(sk), ways):
                    self.assertGreater(now * drawn, 0.5)  # no line turned round
                self._set(sk, "gap", 42.5)
                self._solved(sk)
                self._same(self._figure(sk), before)

    def testTheLineEndPassesPointsOnIt(self):
        """line 11 gets shorter until the points that lie on it, at 23 and 14, are past its end"""
        for value in (35.0, 30.0, 25.5):
            with self.subTest(gap=value):
                sk = self._slot_with_ends_on_a_line()
                before = self._figure(sk)
                self._set(sk, "gap", value)
                self._solved(sk)
                self._holds(sk)
                moved = {(6, 1), (6, 2), (11, 1)}  # by as much as the gap shrinks; the rest stays
                by = V(value - 42.5, 0, 0)
                points = [(i, pos) for i in range(len(sk.Geometry)) for pos in (1, 2)]
                want = [p + by if at in moved else p for at, p in zip(points, before)]
                self._same(self._figure(sk), want)
                self._set(sk, "gap", 42.5)
                self._solved(sk)
                self._same(self._figure(sk), before)

    def testByAFormula(self):
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "42.5 mm")
        self.doc.recompute()
        sk = self._notched_slot()
        sk.setExpression("Constraints.gap", "Sheet.A1")
        self.doc.recompute()
        sheet.set("A1", "25.5 mm")
        self.doc.recompute()
        self._solved(sk)
        self.assertAlmostEqual((sk.getPoint(6, 1) - sk.getPoint(8, 2)).Length, 25.5, 6)
        self._holds(sk)

    def testARecomputeAloneChangesNothing(self):
        sk = self._notched_slot()
        before = self._figure(sk)
        for _ in range(3):
            sk.touch()
            self.doc.recompute()
        self.assertEqual([tuple(p) for p in self._figure(sk)], [tuple(p) for p in before])

    def testADimensionThatOnlyRepeatsIsAConflict(self):
        """the same width twice: no figure has both, so the edit is refused and named, and the figure stays"""
        sk = self._sketch(
            [_line(0, 0, 40, 0), _line(40, 0, 40, 12), _line(40, 12, 0, 12), _line(0, 12, 0, 0)],
            [C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)]
            + [C("Coincident", 0, 1, -1, 1), C("Horizontal", 0), C("Horizontal", 2)]
            + [C("Vertical", 1), C("Vertical", 3), C("DistanceY", 1, 1, 1, 2, 12.0)],
        )
        sk.renameConstraint(sk.addConstraint(C("DistanceX", 0, 1, 0, 2, 40.0)), "below")
        sk.renameConstraint(sk.addConstraint(C("DistanceX", 2, 2, 2, 1, 40.0)), "above")
        self.doc.recompute()
        for name in ("below", "above"):
            with self.subTest(name=name):
                try:
                    self._set(sk, name, 30.0)
                except ValueError:
                    pass
                sk.solve()
                self.assertNotEqual(list(sk.ConflictingConstraints), [])
                self._set(sk, name, 40.0)
                self._solved(sk)
                self.assertLess((sk.getPoint(0, 2) - V(40, 0, 0)).Length, TOL)

    def testAnExtraConstraintThatDoesNoHarm(self):
        sk = self._trimmed_slot()
        for value in (9.0, 5.0, 7.0):
            self._set(sk, "r", value)
            self._solved(sk)
            self.assertAlmostEqual(sk.Geometry[0].Radius, value, 6)
            self.assertAlmostEqual(sk.getPoint(2, 1).y, -value, 6)
        sk.delConstraint([c.Name for c in sk.Constraints].index("r"))
        self.doc.recompute()
        self.assertLess(self._dragged(sk, 2, 1, V(0, -2, 0), 5), 1e-3)
        self.assertAlmostEqual(sk.Geometry[0].Radius, 9.0, 3)

    def testTheProjectedLinesMove(self):
        """ops#1453: no dimension changes, so nothing of ops#1601 takes part"""
        base, sk = self._on_projected_lines()
        by = V(0.1, 0.1, 0)
        base.Placement = App.Placement(by, App.Rotation())
        self.doc.recompute()
        self._solved(sk)
        arc = sk.Geometry[0]
        self.assertLess((arc.StartPoint - V(0, 5, 0) - by).Length, TOL)
        self.assertLess((arc.EndPoint - V(5, 0, 0) - by).Length, TOL)
        self.assertAlmostEqual(arc.Radius, 5.0, 6)

    def testADimensionOnAProjectedLine(self):
        _, sk = self._on_projected_lines()
        sk.renameConstraint(sk.addConstraint(C("Distance", 1, 1, 1, 2, 20.0)), "l")
        self.doc.recompute()
        for value in (12.0, 28.0, 20.0):
            self._set(sk, "l", value)
            self._solved(sk)
            self.assertLess((sk.getPoint(1, 2) - V(40, value, 0)).Length, TOL)
            self.assertAlmostEqual(sk.Geometry[0].Radius, 5.0, 6)

    # ---- the drag
    def _dragged(self, sk, geo, pos, by, steps=1):
        start = sk.getPoint(geo, pos)
        for i in range(1, steps + 1):
            sk.moveGeometries([(geo, pos)], start + by * (i / steps))
        return (sk.getPoint(geo, pos) - start - by).Length

    def testAFreeEndFollows(self):
        sk = self._crossed_slot()
        self.assertLess(self._dragged(sk, 7, 2, V(0.3, 0.2, 0)), 1e-3)
        self._holds(sk)
        self._solved(sk)

    def testThirtySteps(self):
        sk = self._crossed_slot()
        self.assertLess(self._dragged(sk, 7, 2, V(3.0, 2.0, 0), 30), 1e-3)
        self._holds(sk)
        self._solved(sk)

    def testAFullyConstrainedFigureStays(self):
        """with a constraint that follows from the others too: nothing moves, and nothing gives way"""
        sk = self._sketch(
            [_line(0, 0, 40, 0), _line(40, 0, 40, 12), _line(40, 12, 0, 12), _line(0, 12, 0, 0)],
            [C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)]
            + [C("Coincident", 0, 1, -1, 1), C("Horizontal", 0), C("Horizontal", 2)]
            + [C("Vertical", 1), C("Vertical", 3), C("DistanceY", 1, 1, 1, 2, 12.0)]
            + [C("DistanceX", 0, 1, 0, 2, 40.0), C("Parallel", 0, 2), C("Perpendicular", 0, 1)],
        )
        self.assertNotEqual(list(sk.RedundantConstraints), [])
        before = self._figure(sk)
        try:
            self._dragged(sk, 1, 2, V(5, 3, 0), 4)
        except (ValueError, RuntimeError):
            pass
        self._same(self._figure(sk), before)
        self._solved(sk)
