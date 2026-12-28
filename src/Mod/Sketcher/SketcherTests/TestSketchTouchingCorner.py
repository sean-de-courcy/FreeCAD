# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1557: a profile corner whose two ends are not tied, each held on the other's curve where the
curves only touch, stays closed after an edit. The solver finds such an end to sqrt(8 r * 1e-10)
along the curves, some 1e-5, and the wire builder joins ends up to 1e-7 apart: the profile opened."""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher
from SketcherTests import TestSketchFalseConflict as FalseConflict

V = App.Vector
C = Sketcher.Constraint
JOINED = 1e-7  # the wire builder's


def line(ax, ay, bx, by):
    return Part.LineSegment(V(ax, ay, 0), V(bx, by, 0))


def arc(x, y, r, a, b):
    return Part.ArcOfCircle(Part.Circle(V(x, y, 0), V(0, 0, 1), r), a, b)


class TestSketchTouchingCorner(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TouchingCorner")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def sizes(self, **values):
        self.p = self.doc.addObject("App::VarSet", "P")
        for name, value in values.items():
            self.p.addProperty("App::PropertyLength", name)
            setattr(self.p, name, value)

    def dimension(self, sketch, constraint, expression):
        i = sketch.addConstraint(constraint)
        sketch.renameConstraint(i, "d%d" % i)
        sketch.setExpression("Constraints.d%d" % i, expression)

    def edit(self, sketch, **values):
        for name, value in values.items():
            setattr(self.p, name, value)
        self.doc.recompute()
        self.assertTrue(sketch.isValid(), sketch.getStatusString())
        self.assertEqual(sketch.ConflictingConstraints, [])

    # --- a half circle under two vertical lines, which end on it where it is widest

    def placeHalfCircle(self, s, r, cy, h, arcId, left, right):
        s.addConstraint(C("PointOnObject", arcId, 3, -2))
        self.dimension(s, C("DistanceY", -1, 1, arcId, 3, cy), "P.cy")
        self.dimension(s, C("Radius", arcId, r), "P.r")
        self.dimension(s, C("DistanceX", *left, -1, 1, r), "P.r")
        self.dimension(s, C("DistanceY", -1, 1, *left, cy + h), "P.cy + P.h")
        self.dimension(s, C("DistanceX", -1, 1, *right, r), "P.r")
        self.dimension(s, C("DistanceY", -1, 1, *right, cy + h), "P.cy + P.h")

    def halfCircle(self, r, outside=False, held=True):
        """`outside`: placed by another sketch, not by dimensions. `held`: the left line ends on the arc"""
        cy, h = 2.2 * r, 1.2 * r
        self.sizes(r=r, cy=cy, h=h)
        bottom = arc(0, cy, r, math.pi, 2 * math.pi)
        if outside:
            m = self.doc.addObject("Sketcher::SketchObject", "Master")
            m.addGeometry([bottom, line(-r, cy + h, r, cy + h)], False)
            self.placeHalfCircle(m, r, cy, h, 0, (1, 1), (1, 2))
            self.doc.recompute()
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        sides = [line(-r, cy, -r, cy + h), line(r, cy, r, cy + h), line(-r, cy + h, r, cy + h)]
        s.addGeometry([*sides, bottom], False)
        if outside:
            s.addExternal("Master", "Edge1")
            s.addExternal("Master", "Edge2")
            s.addConstraint([C("Coincident", 3, 3, -3, 3), C("Equal", -3, 3)])
            s.addConstraint([C("Coincident", 0, 2, -4, 1), C("Coincident", 1, 2, -4, 2)])
        else:
            self.placeHalfCircle(s, r, cy, h, 3, (0, 2), (1, 2))
        s.addConstraint([C("Vertical", 0), C("Vertical", 1)])
        s.addConstraint([C("PointOnObject", 3, 1, 0), C("PointOnObject", 3, 2, 1)])
        s.addConstraint([C("PointOnObject", 0, 1, 3)] if held else [])
        s.addConstraint(C("PointOnObject", 1, 1, 3))
        s.addConstraint([C("Coincident", 2, 1, 0, 2), C("Coincident", 2, 2, 1, 2)])
        self.doc.recompute()
        self.assertTrue(s.isValid())
        return s

    def assertHalfCircle(self, s, others=0):
        """`others`: how many open wires the sketch has besides"""
        r, cy, h = self.p.r.Value, self.p.cy.Value, self.p.h.Value
        for got, want in (
            (s.getPoint(0, 1), V(-r, cy, 0)),
            (s.getPoint(3, 1), V(-r, cy, 0)),
            (s.getPoint(1, 1), V(r, cy, 0)),
            (s.getPoint(3, 2), V(r, cy, 0)),
            (s.getPoint(3, 3), V(0, cy, 0)),
            (s.getPoint(0, 2), V(-r, cy + h, 0)),
        ):
            self.assertLess((got - want).Length, JOINED / 2)
        wires = sorted(s.Shape.Wires, key=lambda w: not w.isClosed())
        self.assertEqual([w.isClosed() for w in wires], [True] + [False] * others)
        area = Part.Face(wires[0]).Area
        self.assertAlmostEqual(area / (2 * r * h + math.pi * r * r / 2), 1, delta=1e-9)

    def halfCircleThereAndBack(self, outside):
        for r in (1.0, 10.0, 100.0, 1000.0):
            s = self.halfCircle(r, outside)
            self.assertHalfCircle(s)
            old = {"r": r, "cy": 2.2 * r}
            for names, step in (("r", 0.05), ("cy", 1e-3), ("cy", 0.1), (("r", "cy"), -0.05)):
                names = (names,) if isinstance(names, str) else names
                for f in (1 + step, 1):
                    with self.subTest(r=r, names=names, step=step, f=f):
                        self.edit(s, **{n: old[n] * f for n in names})
                        self.assertHalfCircle(s)
            for name in ("S", "Master", "P"):
                if self.doc.getObject(name):
                    self.doc.removeObject(name)

    def testHalfCircleByDimensions(self):
        self.halfCircleThereAndBack(False)

    def testHalfCircleByAnotherSketch(self):
        self.halfCircleThereAndBack(True)

    # --- two arcs

    def twoArcs(self, r, q, inside):
        """a quarter of radius r about the origin and one of radius q that touches it at (r, 0)"""
        self.sizes(r=r, q=q)
        x = r - q if inside else r + q
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        ends = (1.5 * math.pi, 2 * math.pi) if inside else (math.pi, 1.5 * math.pi)
        s.addGeometry([arc(0, 0, r, 0, math.pi / 2), arc(x, 0, q, *ends)], False)
        near, other = (2, 1) if inside else (1, 2)
        s.addConstraint([C("Coincident", 0, 3, -1, 1), C("PointOnObject", 0, 2, -2)])
        s.addConstraint([C("PointOnObject", 1, 3, -1), C("Vertical", 1, 3, 1, other)])
        s.addConstraint([C("PointOnObject", 0, 1, 1), C("PointOnObject", 1, near, 0)])
        self.dimension(s, C("Radius", 0, r), "P.r")
        self.dimension(s, C("Radius", 1, q), "P.q")
        self.dimension(s, C("DistanceX", -1, 1, 1, 3, x), "P.r - P.q" if inside else "P.r + P.q")
        self.doc.recompute()
        self.assertTrue(s.isValid())
        return s, near

    def testTwoArcs(self):
        for r, q, inside in ((10.0, 4.0, False), (10.0, 4.0, True), (10.0, 9.8, True), (1e3, 4e2, False)):
            s, near = self.twoArcs(r, q, inside)
            for size in (r * 1.05, r, r * 1.3, r):
                with self.subTest(r=r, q=q, inside=inside, size=size):
                    self.edit(s, r=size)
                    for end in (s.getPoint(0, 1), s.getPoint(1, near)):
                        self.assertLess((end - V(size, 0, 0)).Length, JOINED / 2)
                    self.assertEqual(len(s.Shape.Wires), 1)
            self.doc.removeObject("S")
            self.doc.removeObject("P")

    # --- a line a metre long whose angle makes it touch: the solver's bar on it is 1e-7 at the end

    def testALongLever(self):
        lever = 1000.0
        self.sizes(r=10.0)

        def touch(r):
            a = math.asin(r / lever)
            return V(-r * math.sin(a), r * math.cos(a), 0)

        s = self.doc.addObject("Sketcher::SketchObject", "S")
        at = touch(10.0)
        s.addGeometry([line(-lever, 0, at.x, at.y), arc(0, 0, 10, 0, math.atan2(at.y, at.x))], False)
        s.addConstraint([C("Coincident", 1, 3, -1, 1), C("PointOnObject", 1, 1, -1)])
        s.addConstraint([C("PointOnObject", 0, 1, -1), C("DistanceX", 0, 1, -1, 1, lever)])
        s.addConstraint([C("PointOnObject", 0, 2, 1), C("PointOnObject", 1, 2, 0)])
        self.dimension(s, C("Radius", 1, 10), "P.r")
        self.dimension(s, C("Angle", -1, 1, 0, 1, math.asin(10 / lever)), "asin(P.r / 1000 mm)")
        self.doc.recompute()
        self.assertTrue(s.isValid())
        for r in (10.5, 10.0, 13.0, 10.0):
            with self.subTest(r=r):
                self.edit(s, r=r)
                for end in (s.getPoint(0, 2), s.getPoint(1, 2)):
                    self.assertLess((end - touch(r)).Length, 2 * JOINED)
                self.assertLess((s.getPoint(0, 2) - s.getPoint(1, 2)).Length, JOINED / 2)
                self.assertEqual(len(s.Shape.Wires), 1)

    # --- what is free, where the equations of such an end repeat to first order

    def assertNothingFree(self, s, what):
        self.assertEqual(s.solve(), 0, what)
        self.assertEqual(s.RedundantConstraints, [], what)
        self.assertEqual(s.getGeometryWithDependentParameters(), [], what)
        self.assertTrue(s.FullyConstrained, what)

    def testNothingFreeAfterAnEdit(self):
        for r in (1.0, 1000.0, 10.0):
            s = self.halfCircle(r)
            self.assertNothingFree(s, "as drawn")
            for cy in (2.5 * r, 2.2 * r):
                self.edit(s, cy=cy)
                self.assertNothingFree(s, "edited")
                s.touch()
                self.doc.recompute()
                self.assertNothingFree(s, "recomputed")
            if r != 10.0:
                self.doc.removeObject("S")
                self.doc.removeObject("P")
        s.addGeometry(line(50, 0, 60, 5), False)
        s.solve()
        self.assertFalse(s.FullyConstrained)
        self.assertEqual({g for g, _ in s.getGeometryWithDependentParameters()}, {4})

    # --- what must stay as it is

    def testAFreeCornerIsNotClosed(self):
        """case 2: nothing asks the left line to end on the arc, so its end stays where it is"""
        s = self.halfCircle(10.0, held=False)
        end = s.getPoint(0, 1)
        cy = self.p.cy.Value
        for off in (0.5, 0.01, 1.0):
            with self.subTest(off=off):
                self.edit(s, cy=cy + off)
                self.assertLess((s.getPoint(0, 1) - end).Length, 1e-9)
                self.assertAlmostEqual((s.getPoint(3, 1) - end).Length, off, delta=1e-4)

    def testAFreeCornerIsNotOpened(self):
        """the arc's end alone could be placed, 2e-5 away from the line's: together they stay"""
        s = self.halfCircle(10.0, held=False)
        end = s.getPoint(0, 1)
        self.edit(s, cy=self.p.cy.Value + 2e-5)
        self.assertLess((s.getPoint(0, 1) - end).Length, 1e-9)
        self.assertLess((s.getPoint(3, 1) - end).Length, JOINED)
        self.assertEqual([w.isClosed() for w in s.Shape.Wires], [True])

    def testAnOutsideVertexStays(self):
        """a circle through another sketch's vertex, on whose tangent there a line ends"""
        self.sizes(r=10.0)
        m = self.doc.addObject("Sketcher::SketchObject", "Master")
        m.addGeometry([line(0, 30, 40, 30)], False)
        m.addConstraint([C("Block", 0)])
        self.doc.recompute()
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        s.addExternal("Master", "Edge1")
        s.addGeometry([Part.Circle(V(0, 20, 0), V(0, 0, 1), 10), line(-15, 30, 0, 30)], False)
        s.addConstraint([C("PointOnObject", 0, 3, -2), C("PointOnObject", -3, 1, 0)])
        s.addConstraint([C("Coincident", 1, 2, -3, 1), C("Horizontal", 1), C("DistanceX", 1, 1, 1, 2, 15)])
        self.dimension(s, C("Radius", 0, 10), "P.r")
        self.doc.recompute()
        for r in (10.5, 10.0, 14.0, 10.0):
            with self.subTest(r=r):
                self.edit(s, r=r)
                self.assertLess((s.getPoint(1, 2) - V(0, 30, 0)).Length, 1e-9)
                self.assertLess((s.getPoint(0, 3) - V(0, 30 - r, 0)).Length, 1e-9)

    def testAGroupedLineStays(self):
        """the solver does not move what is in a group, nor ask what is asked of it"""
        self.sizes(r=10.0)
        off = 2e-5
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        s.addGeometry([arc(0, 0, 10, off / 10, 2), line(10, off, 10, 30), line(40, 0, 50, 0)], False)
        s.addConstraint([C("Coincident", 0, 3, -1, 1), C("PointOnObject", 0, 1, 1)])
        s.addConstraint([C("Vertical", 1), C("Coincident", 1, 1, 0, 1), C("PointOnObject", 1, 1, 0)])
        s.addConstraint(C("Group", [2, 0, 1, 0]))
        self.dimension(s, C("Radius", 0, 10), "P.r")
        self.doc.recompute()
        was = s.Geometry[1]
        for r in (10.5, 10.0):
            self.edit(s, r=r)
            now = s.Geometry[1]
            self.assertEqual((now.StartPoint, now.EndPoint), (was.StartPoint, was.EndPoint))
            self.assertAlmostEqual(s.Geometry[0].Radius, r, delta=1e-9)

    def testAReferenceReadsWhatIsDrawn(self):
        """placed, and where a dimension holds the end beside the place so that placing is refused"""
        for off in (0.0, 2e-5):
            self.sizes(r=10.0)
            s = self.doc.addObject("Sketcher::SketchObject", "S")
            s.addGeometry([arc(0, 0, 10, off / 10, 2), line(10, off, 10, 30)], False)
            s.addConstraint([C("Coincident", 0, 3, -1, 1), C("Coincident", 0, 1, 1, 1)])
            s.addConstraint([C("Vertical", 1), C("DistanceY", 1, 1, 1, 2, 30 - off)])
            if off:
                s.addConstraint(C("DistanceY", 0, 3, 0, 1, off))
            else:
                self.dimension(s, C("DistanceX", 0, 3, 1, 2, 10), "P.r")
            self.dimension(s, C("Radius", 0, 10), "P.r")
            i = s.addConstraint(C("DistanceY", -1, 1, 1, 2, 30.0))
            s.setDriving(i, False)
            self.doc.recompute()
            for r in (10.5, 10.0):
                with self.subTest(off=off, r=r):
                    self.edit(s, r=r)
                    self.assertAlmostEqual(s.getPoint(0, 1).y, off, delta=1e-9)
                    self.assertAlmostEqual(s.getDatum(i).Value, s.getPoint(1, 2).y, delta=1e-12)
            self.doc.removeObject("S")
            self.doc.removeObject("P")

    def testAShortLineKeepsItsLength(self):
        """no end is placed from farther off than a thousandth of the shortest curve there: whichever
        it is, the short line keeps its length and its end stays on the circle"""
        self.sizes(r=1000.0)
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        s.addGeometry([arc(0, 0, 1000, 0, 1), line(1000, 0, 1000, 0.01)], False)
        s.addConstraint([C("Coincident", 0, 3, -1, 1), C("PointOnObject", 1, 1, 0)])
        s.addConstraint([C("PointOnObject", 0, 1, 1), C("Vertical", 1), C("DistanceY", 1, 1, 1, 2, 0.01)])
        self.dimension(s, C("Radius", 0, 1000), "P.r")
        self.dimension(s, C("DistanceX", -1, 1, 1, 2, 1000), "P.r")
        self.doc.recompute()
        for r in (1050.0, 1000.0):
            with self.subTest(r=r):
                self.edit(s, r=r)
                a, b = s.getPoint(1, 1), s.getPoint(1, 2)
                self.assertAlmostEqual((b - a).Length, 0.01, delta=JOINED)
                self.assertAlmostEqual(a.Length, r, delta=JOINED)
                self.assertAlmostEqual(a.x, r, delta=JOINED)

    def testBesideARepeatSolvedByEquation(self):
        """TestSketchFalseConflict's sector, whose edit only the retry by equations solves (B2,
        ops#1455), with a touching corner in the same sketch that the same edit moves"""
        sector = FalseConflict.TestSketchFalseConflict("testB2SmallRadiusChangeSolves")
        sector.doc = self.doc
        s0, s = sector._t3()
        s0.renameConstraint(2, "rout")
        n = s.addGeometry([arc(100, 0, 32, 0, 1), line(132, 0, 132, 20)], False)[0]
        s.addConstraint([C("PointOnObject", n, 3, -1), C("DistanceX", -1, 1, n, 3, 100)])
        s.addConstraint([C("PointOnObject", n + 1, 1, n), C("PointOnObject", n, 1, n + 1)])
        s.addConstraint([C("Vertical", n + 1), C("DistanceY", -1, 1, n + 1, 2, 20)])
        self.dimension(s, C("Radius", n, 32), "S0.Constraints.rout")
        self.dimension(s, C("DistanceX", n, 3, n + 1, 2, 32), "S0.Constraints.rout")
        self.doc.recompute()
        for rout in (32.032, 32.0):
            with self.subTest(rout=rout):
                sector._t3_edit(s0, rout)
                self.assertTrue(s.isValid(), s.getStatusString())
                self.assertEqual(s.ConflictingConstraints, [])
                sector._check_t3(s, rout)
                for end in (s.getPoint(n, 1), s.getPoint(n + 1, 1)):
                    self.assertLess((end - V(100 + rout, 0, 0)).Length, JOINED / 2)

    def testTangentCornersAtOneMetre(self):
        """a slot whose ends are tangent at their points: exact by itself, and nothing to place"""
        r, length = 1000.0, 3000.0
        self.sizes(r=r)
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        up = math.pi / 2
        s.addGeometry([arc(0, 0, r, up, 3 * up), arc(length, 0, r, -up, up)], False)
        s.addGeometry([line(0, r, length, r), line(0, -r, length, -r)], False)
        s.addConstraint([C("Tangent", 0, 1, 2, 1), C("Tangent", 0, 2, 3, 1)])
        s.addConstraint([C("Tangent", 1, 2, 2, 2), C("Tangent", 1, 1, 3, 2), C("Equal", 0, 1)])
        s.addConstraint([C("Coincident", 0, 3, -1, 1), C("PointOnObject", 1, 3, -1)])
        s.addConstraint(C("DistanceX", 0, 3, 1, 3, length))
        self.dimension(s, C("Radius", 0, r), "P.r")
        self.doc.recompute()
        for size in (1050.0, 1000.0, 1300.0, 1000.0):
            with self.subTest(size=size):
                self.edit(s, r=size)
                self.assertLess((s.getPoint(2, 1) - V(0, size, 0)).Length, JOINED / 2)
                self.assertLess((s.getPoint(1, 1) - V(length, -size, 0)).Length, JOINED / 2)
                self.assertEqual([w.isClosed() for w in s.Shape.Wires], [True])

    def testADragElsewhereMovesNothingHere(self):
        s = self.halfCircle(10.0)
        s.addGeometry(line(50, 0, 60, 5), False)
        s.solve()
        self.edit(s, cy=23.0)
        points = [(0, 1), (0, 2), (1, 1), (3, 1), (3, 2), (3, 3)]
        was = [s.getPoint(*p) for p in points]
        s.moveGeometry(4, 2, V(70, 15, 0), False)
        self.assertLess((s.getPoint(4, 2) - V(70, 15, 0)).Length, 1e-6)
        for p, at in zip(points, was):
            self.assertLess((s.getPoint(*p) - at).Length, 1e-9)

    def testTwoLoopsThatTouchMayPart(self):
        """a square's side against the widest point of a disc drawn as two halves"""
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        s.addGeometry([arc(0, 0, 10, 0, math.pi), arc(0, 0, 10, math.pi, 2 * math.pi)], False)
        s.addGeometry([line(10, 0, 10, 8), line(10, 8, 18, 8), line(18, 8, 18, 0), line(18, 0, 10, 0)], False)
        s.addConstraint([C("Coincident", 0, 2, 1, 1), C("Coincident", 0, 1, 1, 2)])
        s.addConstraint([C("Coincident", 0, 3, -1, 1), C("Coincident", 1, 3, -1, 1)])
        s.addConstraint([C("PointOnObject", 0, 1, -1), C("PointOnObject", 0, 2, -1), C("Radius", 0, 10)])
        s.addConstraint([C("Coincident", i, 2, 2 + (i - 1) % 4, 1) for i in (2, 3, 4, 5)])
        s.addConstraint([C("Vertical", 2), C("Horizontal", 3), C("Vertical", 4), C("Horizontal", 5)])
        s.addConstraint([C("DistanceY", 2, 1, 2, 2, 8), C("DistanceX", 3, 1, 3, 2, 8)])
        s.addConstraint(C("PointOnObject", 2, 1, -1))
        i = s.addConstraint(C("DistanceX", -1, 1, 2, 1, 10))
        self.doc.recompute()
        disc = [(g.StartPoint, g.EndPoint, g.Center, g.Radius) for g in s.Geometry[:2]]
        for x in (10 + 2e-5, 10.0, 12.0, 10.0):
            s.setDatum(i, App.Units.Quantity(x, App.Units.Length))
            self.doc.recompute()
            self.assertTrue(s.isValid())
            self.assertAlmostEqual(s.getPoint(2, 1).x, x, delta=1e-9)
            now = [(g.StartPoint, g.EndPoint, g.Center, g.Radius) for g in s.Geometry[:2]]
            self.assertEqual(now, disc)  # to the bit

    # --- before constraints are left out

    def testALineTurnsAfterAnEdit(self):
        """ops#1523: nothing free, so the slanted line can only turn when the width takes its ends
        past each other. A touching end on its place must not stand in the way"""
        co, si, q = math.cos(math.radians(55)), math.sin(math.radians(55)), 43.0
        s = self.halfCircle(10.0)
        w, h = 44.0, 26.0
        right, top = (q - w * co) / si, (q - h * si) / co
        ends = [(0, 0, w, 0), (w, 0, w, right), (w, right, top, h), (top, h, 0, h), (0, h, 0, 0)]
        s.addGeometry([line(*e) for e in ends], False)
        s.addConstraint([C("Coincident", 4 + i, 2, 4 + (i + 1) % 5, 1) for i in range(5)])
        s.addConstraint([C("Horizontal", 4), C("Horizontal", 7), C("Vertical", 5), C("Vertical", 8)])
        s.addConstraint([C("Coincident", 4, 1, -1, 1), C("Distance", -1, 1, 6, q)])
        angle = s.addConstraint(C("Angle", 6, math.radians(145)))
        s.addConstraint(C("Distance", 8, h))
        width = s.addConstraint(C("Distance", 4, 1, 4, 2, w))
        self.doc.recompute()
        self.assertTrue(s.isValid())
        for cy, x in ((22.0, 34.0), (25.0, 44.0), (25.0, 31.0), (22.0, 44.0)):
            with self.subTest(cy=cy, width=x):
                self.edit(s, cy=cy)
                s.setDatum(width, App.Units.Quantity(x, App.Units.Length))
                self.doc.recompute()
                self.assertTrue(s.isValid())
                self.assertEqual(s.ConflictingConstraints, [])
                d = s.getPoint(6, 2) - s.getPoint(6, 1)
                length = (h - (q - x * co) / si) / co
                self.assertAlmostEqual(d.y * co - d.x * si, length, delta=1e-5)
                self.assertEqual(s.Constraints[angle].HalfTurn, length < 0)

    def bar(self, s, free=False):
        """TestSketchEndsPass's bar between two uprights, held to its side by a distance alone"""
        n = s.addGeometry([line(20, 0, 20, 10), line(30, 0, 30, 10), line(20, 10, 30, 10)], False)[0]
        s.addConstraint([C("Vertical", n), C("Vertical", n + 1), C("Horizontal", n + 2)])
        s.addConstraint([C("PointOnObject", n, 1, -1), C("PointOnObject", n + 1, 1, -1)])
        s.addConstraint([C("Coincident", n, 2, n + 2, 1), C("Coincident", n + 1, 2, n + 2, 2)])
        left = s.addConstraint(C("DistanceX", -1, 1, n, 1, 20))
        s.addConstraint([C("DistanceX", -1, 1, n + 1, 1, 30), C("Distance", -1, 1, n + 2, 10)])
        if free:
            s.addGeometry(line(50, 0, 60, 5), False)
        self.doc.recompute()
        self.assertTrue(s.isValid())
        return n, left

    def testABarHeldByADistanceTurns(self):
        """ops#1455's turn by the side: a touching end elsewhere in the sketch must not prevent it, with
        freedom left or without. `length`: the left side has a length, which ends on the touching point"""
        for r, free, length in (
            (10.0, False, False),
            (10.0, True, False),
            (200.0, False, False),
            (10.0, False, True),
            (200.0, False, True),
            (1000.0, True, True),
        ):
            s = self.halfCircle(r)
            if length:
                s.delConstraint(4)  # the height of its upper end
                s.addConstraint(C("Distance", 0, 1.2 * r))
            n, left = self.bar(s, free)
            self.assertEqual(s.ConflictingConstraints, [])
            for x, f in ((40, 1), (20, 1), (45, 1.05), (20, 1), (31, 1.05), (31, 1)):
                with self.subTest(r=r, free=free, length=length, left=x, f=f):
                    self.p.cy = 2.2 * r * f
                    s.setDatum(left, App.Units.Quantity(x, App.Units.Length))
                    self.doc.recompute()
                    self.assertTrue(s.isValid())
                    self.assertEqual(s.ConflictingConstraints, [])
                    for pos, want in ((1, V(x, 10, 0)), (2, V(30, 10, 0))):
                        self.assertLess((s.getPoint(n + 2, pos) - want).Length, 1e-6)
                    self.assertHalfCircle(s, 1 + free)
            self.doc.removeObject("S")
            self.doc.removeObject("P")

    def testAnImpossibleValueIsStillLeftOut(self):
        """a line whose ends are held 5 and about 8 from the origin can't be 9 from it, turned or not"""
        s = self.halfCircle(10.0)
        n = s.addGeometry(line(3, 4, -4, 7), False)
        s.addConstraint([C("Distance", -1, 1, n, 1, 5), C("Distance", -1, 1, n, 2, math.sqrt(65))])
        away = 37 / math.sqrt(58)
        q = s.addConstraint(C("Distance", -1, 1, n, away))
        self.doc.recompute()
        self.assertEqual(s.ConflictingConstraints, [])
        for value, possible in ((9, False), (away, True)):
            with self.subTest(value=value):
                s.setDatum(q, App.Units.Quantity(value, App.Units.Length))
                self.doc.recompute()
                self.assertEqual(s.ConflictingConstraints == [], possible)
                self.assertHalfCircle(s, 1)

    def testABarWithItsLengthHeldIsStillLeftOut(self):
        """its length, measured to the right, contradicts the edit"""
        s = self.halfCircle(10.0)
        n, left = self.bar(s)
        s.addConstraint(C("DistanceX", n + 2, 1, n + 2, 2, 10))
        self.doc.recompute()
        for x, possible in ((40, False), (20, True)):
            with self.subTest(left=x):
                s.setDatum(left, App.Units.Quantity(x, App.Units.Length))
                self.doc.recompute()
                self.assertEqual(s.ConflictingConstraints == [], possible)
                self.assertLess((s.getPoint(n + 2, 2) - V(30, 10, 0)).Length, 1e-6)
                self.assertHalfCircle(s, 1)
