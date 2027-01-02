# SPDX-License-Identifier: LGPL-2.1-or-later

"""A drag in a sketch moves what Onshape moves (ops#1455, audit row 9).

A drag is SketchObject.moveGeometries, which the window runs at the mouse release. Every figure is
designed, and every expected position is geometry: a dragged line keeps its direction and its
length and goes sideways as far as its constraints allow, and an arc's other end stays.
"""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
CURVE, START, END, MID = 0, 1, 2, 3


class TestSketchDrag(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchDrag")
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # -- figures ----------------------------------------------------------------------------
    def line(self, x1, y1, x2, y2, construction=False):
        return self.sk.addGeometry(Part.LineSegment(V(x1, y1), V(x2, y2)), construction)

    def arc(self, x, y, r, a1, a2):
        circle = Part.Circle(V(x, y), V(0, 0, 1), r)
        return self.sk.addGeometry(
            Part.ArcOfCircle(circle, math.radians(a1), math.radians(a2)), False
        )

    def con(self, *args):
        return self.sk.addConstraint(Sketcher.Constraint(*args))

    def held(self, x, y):
        point = self.sk.addGeometry(Part.Point(V(x, y)), True)
        self.con("Block", point)
        return point

    def rectangle(self, sized):
        """20 x 10 at (80, 0) with the rectangle tool's constraints; bottom, right, top, left"""
        b = self.line(80, 0, 100, 0)
        r = self.line(100, 0, 100, 10)
        t = self.line(100, 10, 80, 10)
        left = self.line(80, 10, 80, 0)
        for one, other in ((b, r), (r, t), (t, left), (left, b)):
            self.con("Coincident", one, END, other, START)
        self.con("Parallel", b, t)
        self.con("Parallel", r, left)
        self.con("Perpendicular", b, r)
        self.con("Horizontal", b)
        if sized:
            self.con("Distance", b, 20.0)
            self.con("Distance", r, 10.0)
        return b, r, t, left

    # -- the act and the check ----------------------------------------------------------------
    def drag(self, geo, pos, x, y, relative=False, steps=1):
        """steps: only for a relative drag, one after the other"""
        self.assertEqual(self.sk.solve(), 0)
        for _ in range(steps):
            self.sk.moveGeometries([(geo, pos)], V(x / steps, y / steps), relative)

    def assertAt(self, geo, pos, x, y, places=5):
        p = self.sk.getPoint(geo, pos)
        for got, want in ((p.x, x), (p.y, y)):
            self.assertAlmostEqual(got, want, places, f"({geo}, {pos}) at {p}, not ({x}, {y})")

    # -- a line by its body: its direction stays, it goes sideways as far as it may -----------------
    def testLineWithAHeldStartStays(self):
        """it cannot go sideways without turning, so nothing moves (Onshape SF-A2)"""
        for x, y in ((60, 0), (57, 6)):
            with self.subTest(end=(x, y)):
                a = self.line(40, 0, x, y)
                self.con("Coincident", a, START, self.held(40, 0), START)
                self.drag(a, CURVE, 0, 5, True)
                self.assertAt(a, START, 40, 0)
                self.assertAt(a, END, x, y)

    def testLineFromTheOriginStays(self):
        """the origin is no unknown of the solver: an end on it can't move either"""
        a = self.line(0, 0, 20, 5)
        self.con("Coincident", a, START, -1, START)
        self.drag(a, CURVE, 3, 5, True)
        self.assertAt(a, START, 0, 0)
        self.assertAt(a, END, 20, 5)

    def testLineOnARailSlides(self):
        """its start rides a held line: the shift (-5, -1) becomes (-5, 0) (Onshape SF-A8)"""
        for steps in (1, 20):
            with self.subTest(steps=steps):
                rail = self.line(100, 40, 140, 40, True)
                self.con("Block", rail)
                a = self.line(120, 40, 120, 50)
                self.con("PointOnObject", a, START, rail)
                self.drag(a, CURVE, -5, -1, True, steps)
                self.assertAt(a, START, 115, 40)
                self.assertAt(a, END, 115, 50)

    def testHorizontalLineOnARailSlides(self):
        """the same turned by 90 degrees, with Horizontal, which the solver takes out beforehand"""
        rail = self.line(40, 100, 40, 140, True)
        self.con("Block", rail)
        a = self.line(40, 120, 50, 120)
        self.con("Horizontal", a)
        self.con("PointOnObject", a, START, rail)
        self.drag(a, CURVE, -1, -5, True)
        self.assertAt(a, START, 40, 115)
        self.assertAt(a, END, 50, 115)

    def testLadderSlides(self):
        """an end on each of two walls: it could only go sideways by turning, so it turns, as before"""
        wall = self.line(0, -10, 0, 60, True)
        floor = self.line(-10, 0, 80, 0, True)
        self.con("Block", wall)
        self.con("Block", floor)
        a = self.line(0, 30, 40, 0)
        self.con("PointOnObject", a, START, wall)
        self.con("PointOnObject", a, END, floor)
        self.con("Distance", a, 50.0)
        self.drag(a, CURVE, 3, -3, True)
        p, q = self.sk.getPoint(a, START), self.sk.getPoint(a, END)
        self.assertAlmostEqual(p.distanceToPoint(q), 50, 6)
        self.assertLess(p.y, 28)
        self.assertGreater(q.x, 41)

    def testRodAtItsDeadCentreStillMoves(self):
        """crank, rod and slider in one line: the slider's end moves, though not at first"""
        crank = self.line(0, 0, 10, 0)
        rod = self.line(10, 0, 30, 0)
        self.con("Coincident", crank, START, -1, START)
        self.con("Coincident", crank, END, rod, START)
        self.con("Distance", crank, 10.0)
        self.con("Distance", rod, 20.0)
        self.con("PointOnObject", rod, END, -1)
        self.drag(rod, CURVE, 0, 6, True)
        pin, slider = self.sk.getPoint(rod, START), self.sk.getPoint(rod, END)
        self.assertGreater(pin.y, 2)
        self.assertAlmostEqual(math.hypot(pin.x, pin.y), 10, 6)
        self.assertAlmostEqual(pin.distanceToPoint(slider), 20, 6)
        self.assertAlmostEqual(slider.y, 0, 6)

    def testLineBetweenTwoHeldLinesFollows(self):
        """its length has to change as it goes: that waits for Onshape's rows, so it is as before"""
        low = self.line(0, 0, 40, 0, True)
        high = self.line(0, 20, 40, 40, True)
        self.con("Block", low)
        self.con("Block", high)
        a = self.line(10, 0, 10, 25)
        self.con("PointOnObject", a, START, low)
        self.con("PointOnObject", a, END, high)
        self.drag(a, CURVE, 10, 0, True)
        p, q = self.sk.getPoint(a, START), self.sk.getPoint(a, END)
        self.assertAlmostEqual(p.y, 0, 6)
        self.assertAlmostEqual(q.y, 20 + q.x / 2, 6)
        self.assertGreater(min(p.x, q.x), 15)

    def testAFarDragOfAChainSolves(self):
        """ten bars of 10, the middle one dragged far: every bar keeps its length"""
        for y in (15, 30, 60):
            with self.subTest(by=y):
                at = [(8 * i, 6 * (i % 2)) for i in range(11)]
                bars = [self.line(*p, *q) for p, q in zip(at, at[1:])]
                for one, other in zip(bars, bars[1:]):
                    self.con("Coincident", one, END, other, START)
                for bar in bars:
                    self.con("Distance", bar, 10.0)
                self.assertEqual(self.sk.solve(), 0)
                self.sk.moveGeometries([(bars[5], CURVE)], V(0, y), True)
                self.assertEqual(self.sk.solve(), 0)
                ends = [(self.sk.getPoint(k, START), self.sk.getPoint(k, END)) for k in bars]
                for p, q in ends:
                    self.assertAlmostEqual(p.distanceToPoint(q), 10, 6)
                self.assertGreater(ends[5][0].y + ends[5][1].y, y)

    # -- an arc -----------------------------------------------------------------------------------
    def testArcsOtherEndStays(self):
        """one end of a free arc: the other stays, centre and radius change (Onshape GA3-20)"""
        for pos, other, target in ((END, START, (2, 14)), (START, END, (14, 2))):
            with self.subTest(dragged=pos):
                a = self.arc(0, 0, 10, 0, 90)
                stays = self.sk.getPoint(a, other)
                self.drag(a, pos, *target)
                self.assertAt(a, pos, *target)
                self.assertAt(a, other, stays.x, stays.y)

    def testArcWithARadiusKeepsItsOtherEnd(self):
        """as far as the radius reaches; further out the arc follows, as before"""
        a = self.arc(0, 0, 10, 0, 90)
        self.con("Radius", a, 10.0)
        self.drag(a, END, 2, 12)
        self.assertAt(a, START, 10, 0)
        self.assertAt(a, END, 2, 12)
        self.assertAlmostEqual(self.sk.Geometry[a].Radius, 10, 6)
        self.drag(a, END, 10, 60)  # 60 from the other end, 20 is the most
        self.assertAt(a, END, 10, 60, 1)  # the cursor pulls softly
        self.assertAlmostEqual(self.sk.Geometry[a].Radius, 10, 6)

    def testArcByItsBodyKeepsItsAngles(self):
        """the centre and the sweep stay, the radius goes from 10 to 15 (Onshape SF-A7)"""
        a = self.arc(80, 40, 10, 45, 135)
        self.drag(a, CURVE, 80, 55)
        c = 15 * math.sqrt(0.5)
        self.assertAt(a, MID, 80, 40)
        self.assertAt(a, START, 80 + c, 40 + c)
        self.assertAt(a, END, 80 - c, 40 + c)

    def testArcWithHeldPartsStillFollows(self):
        """held ends: the body's drag changes the bulge; held centre: an end's drag the radius"""
        a = self.arc(0, 0, 10, 0, 90)
        self.con("Coincident", a, START, self.held(10, 0), START)
        self.con("Coincident", a, END, self.held(0, 10), START)
        self.drag(a, CURVE, 8, 8)
        self.assertAt(a, START, 10, 0)
        self.assertAt(a, END, 0, 10)
        self.assertGreater(abs(self.sk.Geometry[a].Radius - 10), 0.5)
        b = self.arc(100, 0, 10, 0, 90)
        self.con("Coincident", b, MID, self.held(100, 0), START)
        self.drag(b, END, 100, 14)
        self.assertAt(b, END, 100, 14, 3)
        self.assertAt(b, MID, 100, 0)

    # -- as Onshape already, and to stay so -------------------------------------------------------
    def testFreeSizedLineShifts(self):
        a = self.line(0, 0, 20, 0)
        self.con("Distance", a, 20.0)
        self.drag(a, CURVE, 0, 5, True)
        self.assertAt(a, START, 0, 5)
        self.assertAt(a, END, 20, 5)
        self.drag(a, CURVE, 5, 0, True)  # along itself too
        self.assertAt(a, START, 5, 5)
        self.assertAt(a, END, 25, 5)

    def testHeldLineByItsFreeEndTurns(self):
        a = self.line(40, 0, 60, 0)
        self.con("Coincident", a, START, self.held(40, 0), START)
        self.drag(a, END, 57.83, 6.22)
        self.assertAt(a, START, 40, 0)
        self.assertAt(a, END, 57.83, 6.22)

    def testRectangle(self):
        """a corner takes its two sides along, a side only itself; sized, all shifts (SF-A3, SF-A4)"""
        # left, bottom, right, top afterwards, by what is dragged
        rows = (
            (False, END, (105, 15), False, (80, 0, 105, 15)),
            (False, CURVE, (5, 0), True, (80, 0, 105, 10)),
            (True, END, (105, 15), False, (85, 5, 105, 15)),
            (True, CURVE, (5, 0), True, (85, 0, 105, 10)),
            (True, CURVE, (0, 5), True, (80, 5, 100, 15)),
        )
        for sized, pos, to, relative, (x1, y1, x2, y2) in rows:
            with self.subTest(sized=sized, dragged="side" if pos == CURVE else "corner"):
                b, r, t, _ = self.rectangle(sized)
                self.drag(r, pos, *to, relative)
                self.assertAt(b, START, x1, y1)
                self.assertAt(b, END, x2, y1)
                self.assertAt(t, START, x2, y2)
                self.assertAt(t, END, x1, y2)

    def testCircleByItsRim(self):
        """free: the radius follows (GA3-20); with a diameter: the circle shifts (SF-A6)"""
        for sized, x, r in ((False, 50, 10), (True, 55, 5)):
            with self.subTest(sized=sized):
                k = self.sk.addGeometry(Part.Circle(V(50, 50), V(0, 0, 1), 5), False)
                if sized:
                    self.con("Diameter", k, 10.0)
                self.drag(k, CURVE, 60, 50)
                self.assertAt(k, MID, x, 50, 3)
                self.assertAlmostEqual(self.sk.Geometry[k].Radius, r, 3)

    def testASolveAfterTheDragMovesNothing(self):
        """what a drag leaves is a solution: a solve and a recompute keep it"""
        a = self.line(0, 0, 20, 0)
        self.con("Distance", a, 20.0)
        self.drag(a, END, 18, 12)
        self.assertAt(a, END, 18, 12)
        before = [self.sk.getPoint(a, p) for p in (START, END)]
        self.assertEqual(self.sk.solve(), 0)
        self.doc.recompute()
        for pos, p in zip((START, END), before):
            self.assertAt(a, pos, p.x, p.y, 9)

    def testSlotSwingsByItsCap(self):
        """one cap's centre held, the width sized: the other cap goes sideways, not only out"""
        left = self.arc(0, 0, 5, 90, 270)
        right = self.arc(30, 0, 5, -90, 90)
        top = self.line(30, 5, 0, 5)
        low = self.line(0, -5, 30, -5)
        self.con("Tangent", left, START, top, END)
        self.con("Tangent", left, END, low, START)
        self.con("Tangent", right, START, low, END)
        self.con("Tangent", right, END, top, START)
        self.con("Coincident", left, MID, -1, START)
        self.con("Radius", right, 5.0)
        self.drag(right, CURVE, 30, 15)
        centre = self.sk.getPoint(right, MID)
        self.assertGreater(centre.y, 5)
        self.assertAt(left, MID, 0, 0)

    def testADragLeavesNothingBehind(self):
        """what one drag held is free for the next one, and the freedom counted is the same"""
        a = self.arc(0, 0, 10, 0, 90)
        self.assertEqual(self.sk.solve(), 0)
        free = self.sk.DoF
        self.drag(a, END, 2, 14)
        self.assertEqual(self.sk.solve(), 0)
        self.assertEqual(self.sk.DoF, free)
        self.drag(a, START, 14, 2)
        self.assertAt(a, START, 14, 2)
        self.assertAt(a, END, 2, 14)
        self.assertEqual(self.sk.FullyConstrained, False)

    def testSeveralThingsDraggedTogether(self):
        """each goes where the cursor takes it: a held line's other end too"""
        a = self.line(40, 0, 60, 0)
        self.con("Coincident", a, START, self.held(40, 0), START)
        b = self.line(0, 30, 20, 30)
        self.assertEqual(self.sk.solve(), 0)
        self.sk.moveGeometries([(a, CURVE), (b, CURVE)], V(0, 5), True)
        self.assertAt(a, START, 40, 0)
        self.assertAt(a, END, 60, 5)
        self.assertAt(b, START, 0, 35)
        self.assertAt(b, END, 20, 35)

    def testMoveGeometryIsNoDrag(self):
        """a command's or a script's moveGeometry keeps its result: both ends as near as they can"""
        a = self.line(40, 0, 60, 0)
        self.con("Coincident", a, START, self.held(40, 0), START)
        self.assertEqual(self.sk.solve(), 0)
        self.sk.moveGeometry(a, CURVE, V(0, 5), True)
        self.assertAt(a, START, 40, 0)
        self.assertAt(a, END, 60, 5)

    # -- past what the sketch allows (ops#1623) ---------------------------------------------------
    def bars(self, *lengths):
        """bars along x, one after the other from the origin, each of a set length"""
        lines, x = [], 0
        for length in lengths:
            a = self.line(x, 0, x + length, 0)
            self.con("Coincident", a, START, *((lines[-1], END) if lines else (-1, START)))
            self.con("Distance", a, float(length))
            lines.append(a)
            x += length
        return lines

    def testAPointGoesAsFarAsItMay(self):
        """the end of a bar about the origin goes to the place on its circle nearest to the mouse"""
        for far in (1.5, 5, 50):
            with self.subTest(far=far):
                self.setUp()
                (a,) = self.bars(20)
                self.drag(a, END, 12 * far, 16 * far)
                self.assertAt(a, START, 0, 0)
                self.assertAt(a, END, 12, 16, 3)
                self.assertEqual(self.sk.solve(), 0)
                App.closeDocument(self.doc.Name)
        self.setUp()

    def testTwoBarsStretchOut(self):
        """bent, then pulled far along y: both bars upright, to a hundredth of their length"""
        a, b = self.bars(20, 10)
        self.drag(b, END, 20, 10)
        self.drag(b, END, 0, 200)
        end = self.sk.getPoint(b, END)
        self.assertGreater(end.y, 29.7)
        self.assertLess(math.hypot(end.x, end.y), 30.0001)
        self.assertAlmostEqual(self.sk.getPoint(a, START).distanceToPoint(V()), 0, 7)
        self.assertEqual(self.sk.solve(), 0)

    # -- two circles' outer outline, dragged by a crossing (ops#1621) -------------------------------
    def outline(self):
        """radius 20 about the origin and 15 about (25, 0), without the parts inside each other;
        only the radii are set, and the first centre"""
        self.sk.deleteAllGeometry()
        at = math.degrees(math.atan2(12, 16))
        to = math.degrees(math.atan2(12, -9))
        a = self.arc(0, 0, 20, at, 360 - at)
        b = self.arc(25, 0, 15, -to, to)
        self.con("Coincident", a, START, b, END)
        self.con("Coincident", a, END, b, START)
        self.con("Coincident", a, MID, -1, START)
        self.con("Radius", a, 20.0)
        self.con("Radius", b, 15.0)
        return a, b

    def testAnOutlinesCrossingKeepsItsArcs(self):
        """the outer part stays the outer part, however far the crossing is pulled"""
        for pos, by in ((START, (5, -28)), (END, (-5, 28)), (START, (2, -9)), (START, (-28, 5))):
            with self.subTest(pos=pos, by=by):
                a, b = self.outline()
                self.drag(a, pos, *by, True)
                self.assertEqual(self.sk.solve(), 0)
                one, other = (self.sk.Geometry[g] for g in (a, b))
                apart = (other.Center - one.Center).Length
                self.assertGreater(apart, 4.9)
                for arc, r, rest in ((one, 20, 15), (other, 15, 20)):
                    cos = (apart**2 + r**2 - rest**2) / (2 * apart * r)
                    half = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
                    sweep = math.degrees(arc.LastParameter - arc.FirstParameter)
                    self.assertAlmostEqual(sweep, 360 - 2 * half, 1)
