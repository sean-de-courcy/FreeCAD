# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1455 group D): an edit must not open a profile corner whose mirrored twin is tied.
# Designed profile (notes/profile-corner-retry-1455.md), symmetric about the y axis: a half circle
# of radius R about the origin, two horizontals of length d running in from its ends, two verticals
# of length L down from those, two short lines of length e running in, and an arc of radius r below
# that joins them. A construction line between the tops of the verticals is Symmetric about the
# origin, so it may turn: one free DoF. The left corner of vertical and short line has a Coincident,
# its right twin has none and meets by the numbers. Expected: after each size is changed, and after
# it is set back, one closed profile, its mirror image itself, with the closed-form area.

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint

EXACT = 1e-7
SIZES = {"R": 10.0, "d": 2.0, "L": 12.0, "e": 1.5, "r": 8.0}
DATUM = {"R": 1, "d": 8, "L": 11, "e": 16, "r": 20}  # the size's constraint
TWIN = 25  # the constraint at the right corner
HEIGHT = 5.0


def _area(s):
    w = s["R"] - s["d"]
    c = w - s["e"]
    segment = s["r"] ** 2 * math.asin(c / s["r"]) - c * math.sqrt(s["r"] ** 2 - c**2)
    return math.pi * s["R"] ** 2 / 2 + 2 * w * s["L"] + segment


def _ends(sketch):
    return [p for g in sketch.Geometry for p in (g.StartPoint, g.EndPoint)]


class TestSketchTwinCorner(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchTwinCorner")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _profile(self, tied=False, repeated=False):
        """`tied`: the right corner has its Coincident too. `repeated`: one constraint more, that
        repeats the others (the solve then accepts an agreeing repeat, ops#656)."""
        s = SIZES
        w, r, low = s["R"] - s["d"], s["r"], -s["L"]
        c = w - s["e"]
        half = math.asin(c / r)
        z = V(0, 0, 1)
        line = Part.LineSegment
        bottom = Part.Circle(V(0, low + math.sqrt(r**2 - c**2), 0), z, r)
        sk = self.doc.addObject("Sketcher::SketchObject", "Profile")
        sk.addGeometry(
            [
                Part.ArcOfCircle(Part.Circle(V(0, 0, 0), z, s["R"]), 0, math.pi),
                line(V(-s["R"], 0, 0), V(-w, 0, 0)),
                line(V(s["R"], 0, 0), V(w, 0, 0)),
                line(V(-w, low, 0), V(-w, 0, 0)),
                line(V(w, low, 0), V(w, 0, 0)),
                line(V(-w, low, 0), V(-c, low, 0)),
                line(V(w, low, 0), V(c, low, 0)),
                Part.ArcOfCircle(bottom, 1.5 * math.pi - half, 1.5 * math.pi + half),
            ],
            False,
        )
        sk.addGeometry(line(V(-w, 0, 0), V(w, 0, 0)), True)
        constraints = [
            C("Coincident", 0, 3, -1, 1),
            C("Radius", 0, s["R"]),
            C("Coincident", 1, 1, 0, 2),
            C("Coincident", 2, 1, 0, 1),
            C("Horizontal", 1),
            C("Horizontal", 2),
            C("Coincident", 1, 2, 3, 2),
            C("Coincident", 2, 2, 4, 2),
            C("Distance", 1, s["d"]),
            C("Vertical", 3),
            C("Vertical", 4),
            C("Distance", 3, s["L"]),
            C("Equal", 3, 4),
            C("Coincident", 3, 1, 5, 1),
            C("Horizontal", 5),
            C("Horizontal", 6),
            C("Distance", 5, s["e"]),
            C("Equal", 5, 6),
            C("Coincident", 5, 2, 7, 1),
            C("Coincident", 6, 2, 7, 2),
            C("Radius", 7, r),
            C("PointOnObject", 7, 3, -2),
            C("Coincident", 8, 1, 3, 2),
            C("Coincident", 8, 2, 4, 2),
            C("Symmetric", 8, 1, 8, 2, -1, 1),
            C("Coincident", 6, 1, 4, 1) if tied else C("PointOnObject", 6, 1, 4),
        ]
        if repeated:
            constraints.append(C("PointOnObject", 1, 1, 0))
        sk.addConstraint(constraints)
        self.assertEqual(sk.solve(), 0)
        return sk

    def _pad(self, sketch):
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.addObject(sketch)
        pad = self.doc.addObject("PartDesign::Pad", "Pad")
        body.addObject(pad)
        pad.Profile = sketch
        pad.Length = HEIGHT
        self.doc.recompute()
        return pad

    def _gap(self, sk):
        return (sk.Geometry[4].StartPoint - sk.Geometry[6].StartPoint).Length

    def _check(self, sk, pad, sizes, step):
        self.assertEqual(sk.solve(), 0, step)
        self.assertEqual(list(sk.ConflictingConstraints), [], step)
        self.assertLess(self._gap(sk), EXACT, step)
        points = _ends(sk)
        for p in points:
            mirror = V(-p.x, p.y, 0)
            self.assertLess(min((mirror - q).Length for q in points), EXACT, step)
        self.assertTrue(sk.isValid(), step)
        self.assertTrue(pad.isValid(), step)
        self.assertEqual(len(sk.Shape.Wires), 1, step)
        self.assertTrue(sk.Shape.Wires[0].isClosed(), step)
        self.assertAlmostEqual(pad.Shape.Volume, HEIGHT * _area(sizes), delta=1e-4, msg=step)

    def _editAndBack(self, name, repeated=False):
        sk = self._profile(repeated=repeated)
        count = sk.ConstraintCount
        pad = self._pad(sk)
        self._check(sk, pad, SIZES, "as drawn")
        drawn = _ends(sk)
        for factor, step in ((1.05, "%s x1.05" % name), (1.0, "%s back" % name)):
            sizes = dict(SIZES, **{name: SIZES[name] * factor})
            sk.setDatum(DATUM[name], sizes[name])
            self.doc.recompute()
            self._check(sk, pad, sizes, step)
        self.assertLess(max((a - b).Length for a, b in zip(drawn, _ends(sk))), EXACT)
        self.assertEqual(sk.ConstraintCount, count)  # the tie never enters the document
        self.assertFalse(sk.FullyConstrained)

    def testOuterRadius(self):
        self._editAndBack("R")

    def testShoulder(self):
        self._editAndBack("d")

    def testLength(self):
        self._editAndBack("L")

    def testShortLine(self):
        self._editAndBack("e")

    def testInnerRadius(self):
        self._editAndBack("r")

    def testWithARepeatedConstraint(self):
        """The same edits, the diagnosis naming an agreeing repeat."""
        for name in ("R", "L", "e"):
            with self.subTest(size=name):
                self._editAndBack(name, repeated=True)

    def testNoClosedSolution(self):
        """A dimension that sets how far apart the ends are: the corner opens by exactly that,
        every size holds and a reference dimension reads the drawn value."""
        sk = self._profile()
        # a line of its own keeps the sketch under-constrained
        sk.addGeometry(Part.LineSegment(V(30, 0, 0), V(35, 3, 0)), False)
        apart = sk.addConstraint(C("DistanceY", 6, 1, 4, 1, 0.0))
        reference = sk.addConstraint(C("DistanceY", 5, 1, 6, 1, 0.0))
        sk.setDriving(reference, False)
        self.assertEqual(sk.solve(), 0)
        free = (sk.Geometry[9].StartPoint, sk.Geometry[9].EndPoint)
        sk.setDatum(apart, 1.0)
        self.assertEqual(sk.solve(), 0)
        self.assertAlmostEqual(self._gap(sk), 1.0, delta=EXACT)
        for index, size in ((3, SIZES["L"]), (4, SIZES["L"]), (5, SIZES["e"]), (6, SIZES["e"])):
            self.assertAlmostEqual(sk.Geometry[index].length(), size, delta=EXACT)
        between = sk.Geometry[6].StartPoint.y - sk.Geometry[5].StartPoint.y
        self.assertAlmostEqual(sk.Constraints[reference].Value, between, delta=EXACT)
        self.assertLess((sk.Geometry[9].StartPoint - free[0]).Length, EXACT)
        self.assertLess((sk.Geometry[9].EndPoint - free[1]).Length, EXACT)

    def testDeletedTie(self):
        """The right Coincident deleted, the left one kept: still the twin of a tied corner, so a
        size edit keeps it closed."""
        sk = self._profile(tied=True)
        sk.delConstraint(TWIN)
        self.assertEqual(sk.solve(), 0)
        for length in (SIZES["L"] * 1.05, SIZES["L"]):
            sk.setDatum(DATUM["L"], length)
            self.assertEqual(sk.solve(), 0)
            self.assertLess(self._gap(sk), EXACT)

    def testDragOpensTheCorner(self):
        """A drag may open the corner, and an open corner is not closed by a later solve."""
        sk = self._profile(tied=True)
        sk.delConstraint(TWIN)
        self.assertEqual(sk.solve(), 0)
        sk.moveGeometry(6, 1, V(0, 1, 0), True)
        gap = self._gap(sk)
        self.assertGreater(gap, 1e-3)
        self.assertEqual(sk.solve(), 0)
        self.assertAlmostEqual(self._gap(sk), gap, delta=1e-5)

    def testTouchingLoopsPart(self):
        """Two closed squares that touch at (10, 10) with nothing joining them there, their sides
        Equal in a chain that makes the touching sides partners of a joined pair (2 and 3). The
        first square's size changes: the second, free to stay, is not pulled along."""
        sk = self.doc.addObject("Sketcher::SketchObject", "Squares")
        constraints = []
        for first, low in ((0, 0.0), (4, 10.0)):
            high = low + 10
            p = [V(low, low, 0), V(high, low, 0), V(high, high, 0), V(low, high, 0)]
            for i in range(4):
                sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]), False)
                constraints.append(C("Coincident", first + i, 2, first + (i + 1) % 4, 1))
                constraints.append(C("Vertical" if i % 2 else "Horizontal", first + i))
        constraints += [C("Equal", 1, 2), C("Equal", 3, 4), C("Equal", 4, 5)]
        constraints += [C("Coincident", 0, 1, -1, 1), C("Distance", 0, 10.0)]
        sk.addConstraint(constraints)
        self.assertEqual(sk.solve(), 0)
        sk.setDatum(len(constraints) - 1, 9.0)
        self.assertEqual(sk.solve(), 0)
        self.assertLess((sk.Geometry[1].EndPoint - V(9, 9, 0)).Length, EXACT)
        for line in sk.Geometry:
            self.assertAlmostEqual(line.length(), 9.0, delta=EXACT)
        self.assertGreater((sk.Geometry[4].StartPoint - V(9, 9, 0)).Length, 0.1)

    def _house(self):
        """Walls 0 (left) and 2 (right) Equal, roof lines 1 and 3 Equal, the base Symmetric about
        the origin; the left eave has a Coincident, the right one meets by the numbers."""
        sk = self.doc.addObject("Sketcher::SketchObject", "House")
        line = Part.LineSegment
        sk.addGeometry(
            [
                line(V(-10, 0, 0), V(-10, 10, 0)),
                line(V(-10, 10, 0), V(0, 15, 0)),
                line(V(10, 0, 0), V(10, 10, 0)),
                line(V(10, 10, 0), V(0, 15, 0)),
                line(V(-10, 0, 0), V(10, 0, 0)),
            ],
            False,
        )
        sk.addConstraint(
            [
                C("Coincident", 0, 2, 1, 1),
                C("Coincident", 1, 2, 3, 2),
                C("Coincident", 4, 1, 0, 1),
                C("Coincident", 4, 2, 2, 1),
                C("Horizontal", 4),
                C("Symmetric", 4, 1, 4, 2, -1, 1),
                C("Equal", 0, 2),
                C("Equal", 1, 3),
                C("Distance", 2, 10.0),
            ]
        )
        self.assertEqual(sk.solve(), 0)
        return sk

    def testBlockedCurveIsNotMoved(self):
        """The right roof line blocked: a longer wall opens the eave, as nothing else is allowed."""
        sk = self._house()
        sk.addConstraint(C("Block", 3))
        self.assertEqual(sk.solve(), 0)
        sk.setDatum(8, 13.0)
        self.assertEqual(sk.solve(), 0)
        self.assertLess((sk.Geometry[3].StartPoint - V(10, 10, 0)).Length, EXACT)
        self.assertLess((sk.Geometry[3].EndPoint - V(0, 15, 0)).Length, EXACT)
        self.assertAlmostEqual(sk.Geometry[2].length(), 13.0, delta=EXACT)

    def testAddedDimensionKeepsTheCorner(self):
        """Not only a size edit: a dimension added to the eave's roof end takes the wall along."""
        sk = self._house()
        sk.delConstraint(8)
        sk.addConstraint(C("DistanceY", -1, 1, 3, 1, 14.0))
        self.assertEqual(sk.solve(), 0)
        self.assertAlmostEqual(sk.Geometry[3].StartPoint.y, 14.0, delta=EXACT)
        self.assertLess((sk.Geometry[2].EndPoint - sk.Geometry[3].StartPoint).Length, EXACT)
        self.assertAlmostEqual(sk.Geometry[0].length(), sk.Geometry[2].length(), delta=EXACT)

    def testImpliedCornerIsNotTied(self):
        """The house on a lower storey. Its right corner between the walls has no Coincident
        either, but is implied by points on the x axis and on the lower wall. Only the eave opens
        and only it is held: the walls stay upright, and come back when the size does."""
        sk = self.doc.addObject("Sketcher::SketchObject", "Storeys")
        line = Part.LineSegment
        sk.addGeometry(
            [
                line(V(-10, 0, 0), V(-10, 10, 0)),
                line(V(-10, 10, 0), V(0, 15, 0)),
                line(V(10, 0, 0), V(10, 10, 0)),
                line(V(10, 10, 0), V(0, 15, 0)),
                line(V(-10, 0, 0), V(-10, -6, 0)),
                line(V(10, 0, 0), V(10, -6, 0)),
                line(V(-10, -6, 0), V(10, -6, 0)),
            ],
            False,
        )
        sk.addConstraint(
            [
                C("Coincident", 0, 2, 1, 1),
                C("Coincident", 1, 2, 3, 2),
                C("Coincident", 0, 1, 4, 1),
                C("Coincident", 4, 2, 6, 1),
                C("Coincident", 5, 2, 6, 2),
                C("Horizontal", 6),
                C("DistanceX", 6, 1, -1, 1, 10.0),
                C("DistanceX", -1, 1, 6, 2, 10.0),
                C("DistanceY", 6, 1, -1, 1, 6.0),
                C("Equal", 0, 2),
                C("Equal", 1, 3),
                C("Equal", 4, 5),
                C("PointOnObject", 2, 1, -1),
                C("PointOnObject", 5, 1, -1),
                C("Vertical", 5),
                C("PointOnObject", 2, 1, 5),
                C("Distance", 2, 10.0),
            ]
        )
        self.assertEqual(sk.solve(), 0)
        for wall in (13.0, 10.0):
            sk.setDatum(16, wall)
            self.assertEqual(sk.solve(), 0)
            right = sk.Geometry[2]
            self.assertLess((right.StartPoint - V(10, 0, 0)).Length, EXACT)
            self.assertLess((right.EndPoint - V(10, wall, 0)).Length, EXACT)
            self.assertLess((right.EndPoint - sk.Geometry[3].StartPoint).Length, EXACT)

    def testSeveralCorners(self):
        """A stair of 3 or 4 steps a side, its left corners tied and its right ones not: every
        right corner stays closed, also when the first solution opens only one of them."""
        for steps, width in ((3, 20.2), (4, 20.2), (4, 24.0)):
            with self.subTest(steps=steps, width=width):
                sk = self.doc.addObject("Sketcher::SketchObject", "Stair")
                count = 2 * steps
                geometry, constraints, tops = [], [], []
                for side in (-1, 1):
                    at = V(side * 10, 0, 0)
                    for i in range(count):
                        to = at + (V(-side, 0, 0) if i % 2 else V(0, 3, 0))
                        geometry.append(Part.LineSegment(at, to))
                        at = to
                    tops.append(at)
                geometry.append(Part.LineSegment(*tops))
                geometry.append(Part.LineSegment(V(-10, 0, 0), V(10, 0, 0)))
                sk.addGeometry(geometry, False)
                top, base = 2 * count, 2 * count + 1
                for i in range(count):
                    for line in (i, count + i):
                        constraints.append(C("Horizontal" if i % 2 else "Vertical", line))
                    constraints.append(C("Equal", i, count + i))
                    if i + 1 < count:
                        constraints.append(C("Coincident", i, 2, i + 1, 1))
                constraints += [
                    C("Coincident", top, 1, count - 1, 2),
                    C("Coincident", top, 2, 2 * count - 1, 2),
                    C("Coincident", base, 1, 0, 1),
                    C("Coincident", base, 2, count, 1),
                    C("Horizontal", base),
                    C("Symmetric", base, 1, base, 2, -1, 1),
                    C("Distance", 0, 3.0),
                    C("Distance", 1, 1.0),
                    C("Distance", base, 20.0),
                ]
                sk.addConstraint(constraints)
                self.assertEqual(sk.solve(), 0)
                sk.setDatum(len(constraints) - 1, width)
                self.assertEqual(sk.solve(), 0)
                self.assertAlmostEqual(sk.Geometry[count].StartPoint.x, width / 2, delta=EXACT)
                for i in range(count, 2 * count - 1):
                    gap = (sk.Geometry[i].EndPoint - sk.Geometry[i + 1].StartPoint).Length
                    self.assertLess(gap, EXACT, "corner %d" % (i - count))
