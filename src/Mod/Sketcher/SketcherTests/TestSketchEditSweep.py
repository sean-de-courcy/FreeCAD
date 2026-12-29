# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1455 part 2, B1): sweeps of dimension edits on designed sketches.
# Each sketch is swept twice: every step from the base (a fresh edit of the drawn sketch) and
# cumulatively (each step from the previous one). A step passes when the solve returns 0, the
# profile keeps its topology (one closed wire, the same edge count) and every defining point is
# where the geometry puts it, within 1e-6. Designed geometry only
# (notes/sketcher-robustness-1455.md):
# - TwoCircles: two circles (r 10 at x 0 and 15) and a line at height h, trimmed to one closed
#   profile (an arc of each circle and the line); r1, r2 and h are edited.
# - Slot: two circles and two edge-tangent lines trimmed to a slot; r1, r2 and the centre distance.
# - Probe A: an arc tangent to two lines with its ends on theirs (a tangency at a held point):
#   as sketch lines with dimensions (edited), and as externals moved rigidly.
# A failing class known today is an expected failure with its cause on one line.

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
TOL = 1e-6


def _q(value):
    return App.Units.Quantity("%.12g mm" % value)


def _wireKept(sk, closed):
    """One connected wire of the sketch's edges, closed when the profile is."""
    edges = [g.toShape() for i, g in enumerate(sk.Geometry) if not sk.getConstruction(i)]
    try:
        clusters = Part.sortEdges(edges)
        return len(clusters) == 1 and (not closed or Part.Wire(clusters[0]).isClosed())
    except Exception:
        return False


def _endsAt(sk, points):
    """The worst distance from each expected joint to the second-nearest edge end: every joint
    must be met by two ends."""
    ends = [p for g in sk.Geometry for p in (g.StartPoint, g.EndPoint)]
    worst = 0.0
    for x, y in points:
        ds = sorted((p - V(x, y, 0)).Length for p in ends)
        worst = max(worst, ds[1])
    return worst


def _label(edit):
    if isinstance(edit, App.Placement):
        turn = math.degrees(edit.Rotation.Angle) * (1 if edit.Rotation.Axis.z >= 0 else -1)
        return "move ({:g}, {:g}) turn {:g}".format(edit.Base.x, edit.Base.y, turn)
    return str(edit)


def _arcOff(arc, centre, radius, start, end):
    """How far an arc is from the one with this centre and radius from `start` to `end`."""
    return max(
        (arc.Center - centre).Length,
        abs(arc.Radius - radius),
        (arc.StartPoint - V(start[0], start[1], 0)).Length,
        (arc.EndPoint - V(end[0], end[1], 0)).Length,
    )


def _nearest(sk, x, y):
    best = None
    for i, g in enumerate(sk.Geometry):
        d = g.toShape().distToShape(Part.Vertex(V(x, y, 0)))[0]
        if best is None or d < best[0]:
            best = (d, i)
    return best


class _EditSweepCase(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchEditSweep")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # the sweep

    def _run(self, sk, edits, apply, check, base, cumulative, closed=True):
        """Apply each edit (from the base, or after the previous one); return the failing steps as
        (edit, solve code, offset, wire kept, edge count). `closed`: the edges form one closed wire
        (True), one open wire (False), or a T-joint the point checks cover (None)."""
        bad = []
        edges = len(sk.Geometry)
        for edit in edits:
            try:
                apply(sk, edit)
                self.doc.recompute()
                rc = sk.solve()
                worst = check(sk, edit)
                kept = closed is None or _wireKept(sk, closed)
                if rc != 0 or not worst < TOL or not kept or len(sk.Geometry) != edges:
                    bad.append((_label(edit), rc, worst, kept, len(sk.Geometry)))
            except Exception as e:
                bad.append((_label(edit), repr(e)[:120], None, None, None))
            if not cumulative:
                apply(sk, base)
                self.doc.recompute()
        return bad

    def _sweep(self, *args, **kwargs):
        bad = self._run(*args, **kwargs)
        self.maxDiff = None
        self.assertEqual(
            ["{}: solve {}, off {}, wire {}, edges {}".format(*b) for b in bad],
            [],
            "{} of {} steps fail".format(len(bad), len(args[1])),
        )

    def _trim(self, sk, picks):
        for x, y in picks:
            d, gi = _nearest(sk, x, y)
            self.assertLess(d, 0.05, "pick ({}, {})".format(x, y))
            sk.trim(gi, V(x, y, 0))
            self.doc.recompute()

    # Sean's first test: two circles and a line trimmed to one closed profile

    TWO_CIRCLES_BASE = (10.0, 10.0, 5.0)

    def _twoCircles(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        c1 = sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10))
        c2 = sk.addGeometry(Part.Circle(V(15, 0, 0), V(0, 0, 1), 10))
        ln = sk.addGeometry(Part.LineSegment(V(-20, 5, 0), V(35, 5, 0)))
        C = Sketcher.Constraint
        sk.addConstraint(
            [
                C("Coincident", c1, 3, -1, 1),
                C("PointOnObject", c2, 3, -1),
                C("DistanceX", -1, 1, c2, 3, 15.0),
                C("Radius", c1, 10.0),
                C("Radius", c2, 10.0),
                C("Horizontal", ln),
                C("Distance", -1, 1, ln, 5.0),
            ]
        )
        self.doc.recompute()
        # the overhangs, the arcs above the line, the arcs inside the other circle
        self._trim(sk, [(-15, 5), (30, 5), (0, 10), (8.2, 5.75), (15, 10), (10, 0), (5, 0)])
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(len(sk.Geometry), 3)
        self.assertTrue(_wireKept(sk, True))
        rads = [i for i, c in enumerate(sk.Constraints) if c.Type == "Radius"]
        dist = [i for i, c in enumerate(sk.Constraints) if c.Type == "Distance"]
        self.assertEqual((len(rads), len(dist)), (2, 1))
        self._tc = (rads[0], rads[1], dist[0])
        return sk

    def _twoCirclesApply(self, sk, edit):
        for index, value in zip(self._tc, edit):
            sk.setDatum(index, _q(value))

    @staticmethod
    def _twoCirclesCheck(sk, edit, d=15.0):
        r1, r2, h = edit
        xi = (d * d + r1 * r1 - r2 * r2) / (2 * d)
        joints = [
            (-math.sqrt(r1 * r1 - h * h), h),
            (d + math.sqrt(r2 * r2 - h * h), h),
            (xi, -math.sqrt(r1 * r1 - xi * xi)),
        ]
        worst = _endsAt(sk, joints)
        # each arc by its own ends (counter-clockwise), so its complement cannot pass
        arcs = {
            True: (V(0, 0, 0), r1, joints[0], joints[2]),
            False: (V(d, 0, 0), r2, joints[2], joints[1]),
        }
        for g in sk.Geometry:
            if isinstance(g, Part.ArcOfCircle):
                worst = max(worst, _arcOff(g, *arcs[g.Center.x < d / 2]))
        return worst

    @staticmethod
    def _twoCirclesEdits():
        edits = []
        for r1 in (7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 14.0):
            for r2 in (8.0, 10.0, 12.0):
                for h in (0.5, 3.0, 5.0, 6.0):
                    if h >= min(r1, r2) - 0.2:
                        continue
                    xi = (225 + r1 * r1 - r2 * r2) / 30.0
                    if abs(xi) >= r1 or r1 + r2 <= 15.2:
                        continue
                    if h >= math.sqrt(r1 * r1 - xi * xi) - 0.2:  # below the upper intersection
                        continue
                    edits.append((r1, r2, h))
        return edits


class TestSketchEditSweep(_EditSweepCase):
    def testTwoCirclesFromBase(self):
        sk = self._twoCircles()
        edits = self._twoCirclesEdits()
        self.assertEqual(len(edits), 66)
        self._sweep(
            sk, edits, self._twoCirclesApply, self._twoCirclesCheck, self.TWO_CIRCLES_BASE, False
        )

    def testTwoCirclesCumulative(self):
        sk = self._twoCircles()
        self._sweep(
            sk, self._twoCirclesEdits(), self._twoCirclesApply, self._twoCirclesCheck, None, True
        )

    # Sean's second test: a slot from two circles and two tangent lines

    SLOT_BASE = (5.0, 5.0, 30.0)
    SLOT_EDITS = [
        (5, 5, 25),
        (5, 5, 40),
        (6, 6, 30),
        (4, 4, 30),
        (5, 6, 30),
        (6, 4, 30),
        (8, 3, 30),
        (3, 8, 20),
        (5, 5, 12),
    ]

    def _slot(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        c1 = sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 5))
        c2 = sk.addGeometry(Part.Circle(V(30, 0, 0), V(0, 0, 1), 5))
        l1 = sk.addGeometry(Part.LineSegment(V(-10, 5, 0), V(40, 5, 0)))
        l2 = sk.addGeometry(Part.LineSegment(V(-10, -5, 0), V(40, -5, 0)))
        C = Sketcher.Constraint
        sk.addConstraint(
            [
                C("Coincident", c1, 3, -1, 1),
                C("PointOnObject", c2, 3, -1),
                C("DistanceX", -1, 1, c2, 3, 30.0),
                C("Radius", c1, 5.0),
                C("Radius", c2, 5.0),
            ]
            + [C("Tangent", ln, c) for ln in (l1, l2) for c in (c1, c2)]
        )
        self.doc.recompute()
        # the line overhangs, then the circles' inner halves
        self._trim(sk, [(-8, 5), (38, 5), (-8, -5), (38, -5), (5, 0), (25, 0)])
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(len(sk.Geometry), 4)
        self.assertTrue(_wireKept(sk, True))
        rads = [i for i, c in enumerate(sk.Constraints) if c.Type == "Radius"]
        dx = [i for i, c in enumerate(sk.Constraints) if c.Type == "DistanceX"]
        self._sl = (rads[0], rads[1], dx[0])
        return sk

    def _slotApply(self, sk, edit):
        for index, value in zip(self._sl, edit):
            sk.setDatum(index, _q(value))

    @staticmethod
    def _slotCheck(sk, edit):
        r1, r2, d = edit
        s = (r1 - r2) / d
        c = math.sqrt(1 - s * s)
        joints = [(r1 * s, r1 * c), (d + r2 * s, r2 * c), (r1 * s, -r1 * c), (d + r2 * s, -r2 * c)]
        worst = _endsAt(sk, joints)
        # each arc by its own ends (counter-clockwise), so its complement cannot pass
        arcs = {
            True: (V(0, 0, 0), r1, joints[0], joints[2]),
            False: (V(d, 0, 0), r2, joints[3], joints[1]),
        }
        for g in sk.Geometry:
            if isinstance(g, Part.ArcOfCircle):
                worst = max(worst, _arcOff(g, *arcs[g.Center.x < d / 2]))
        return worst

    def testSlotFromBase(self):
        sk = self._slot()
        self._sweep(sk, self.SLOT_EDITS, self._slotApply, self._slotCheck, self.SLOT_BASE, False)

    def testSlotCumulative(self):
        sk = self._slot()
        self._sweep(sk, self.SLOT_EDITS, self._slotApply, self._slotCheck, None, True)

    # Probe A with dimensions: L1 from the origin along x (length a), an arc of radius r from L1's
    # end, tangent to L1 and to L2, L2 going up from the arc's end (length b). Every joint is a
    # Coincident (or a PointOnObject) plus an edge Tangent: a tangency at a held point.

    A_BASE = (10.0, 10.0, 10.0)
    A_EDITS = [
        (12, 10, 10),
        (8, 10, 10),
        (10, 6, 10),
        (10, 15, 10),
        (10, 10, 4),
        (10, 10, 25),
        (20, 3, 7),
        (5, 20, 15),
    ]

    def _probeA(self, variant):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        l1 = sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)))
        arc = sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(10, 10, 0), V(0, 0, 1), 10), -math.pi / 2, 0.0)
        )
        l2 = sk.addGeometry(Part.LineSegment(V(20, 10, 0), V(20, 20, 0)))
        C = Sketcher.Constraint
        cs = [
            C("Coincident", l1, 1, -1, 1),
            C("Horizontal", l1),
            C("Vertical", l2),
            C("Radius", arc, 10.0),
            C("DistanceY", l2, 1, l2, 2, 10.0),
            C("Tangent", arc, l1),
            C("Coincident", arc, 2, l2, 1),
            C("Tangent", arc, l2),
        ]
        if variant == "coincident":
            cs += [C("Coincident", arc, 1, l1, 2), C("DistanceX", l1, 1, l1, 2, 10.0)]
        else:  # the arc's start on L1 (as Trim leaves it), placed by its own dimension
            cs += [
                C("PointOnObject", arc, 1, l1),
                C("DistanceX", -1, 1, arc, 1, 10.0),
                C("DistanceX", l1, 1, l1, 2, 25.0),
            ]
        sk.addConstraint(cs)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 0)
        self._a = (
            [i for i, c in enumerate(sk.Constraints) if c.Type == "DistanceX"][0],
            [i for i, c in enumerate(sk.Constraints) if c.Type == "Radius"][0],
            [i for i, c in enumerate(sk.Constraints) if c.Type == "DistanceY"][0],
        )
        return sk

    def _aApply(self, sk, edit):
        for index, value in zip(self._a, edit):
            sk.setDatum(index, _q(value))

    @staticmethod
    def _aCheck(sk, edit):
        a, r, b = edit
        arc = sk.Geometry[1]
        want = [
            (arc.Center, V(a, r, 0)),
            (arc.StartPoint, V(a, 0, 0)),
            (arc.EndPoint, V(a + r, r, 0)),
            (sk.Geometry[2].StartPoint, V(a + r, r, 0)),
            (sk.Geometry[2].EndPoint, V(a + r, r + b, 0)),
        ]
        return max([(got - exp).Length for got, exp in want] + [abs(arc.Radius - r)])

    def _aSweep(self, variant, cumulative):
        sk = self._probeA(variant)
        wire = False if variant == "coincident" else None  # pointon: the arc starts inside L1
        self._sweep(
            sk, self.A_EDITS, self._aApply, self._aCheck, self.A_BASE, cumulative, closed=wire
        )

    def testProbeAFromBase(self):
        self._aSweep("coincident", False)

    def testProbeACumulative(self):
        self._aSweep("coincident", True)

    def testProbeAPointOnFromBase(self):
        self._aSweep("pointon", False)

    def testProbeAPointOnCumulative(self):
        self._aSweep("pointon", True)

    # Probe A with externals: the lines are another feature's edges, moved rigidly (the edit is
    # the motion); the arc must follow by the same motion.

    MOVES = [
        App.Placement(V(0.1, 0.05, 0), App.Rotation()),
        App.Placement(V(3.0, -2.0, 0), App.Rotation()),
        App.Placement(V(2.0, 0, 0), App.Rotation()),
        App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), 2)),
        App.Placement(V(0.1, 0.1, 0), App.Rotation(V(0, 0, 1), 1)),
        App.Placement(V(-4.0, 6.0, 0), App.Rotation(V(0, 0, 1), -15)),
    ]
    TURNS = [App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), deg)) for deg in (30, 60, 89)]
    WIDE_TURNS = [
        App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), deg)) for deg in (90, 135, 180)
    ]

    def _probeAExternal(self, variant):
        self._src = []
        for name, a, b in (("L1", V(0, 0, 0), V(10, 0, 0)), ("L2", V(20, 10, 0), V(20, 20, 0))):
            f = self.doc.addObject("Part::Feature", name)
            f.Shape = Part.LineSegment(a, b).toShape()
            self._src.append(f)
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(self._src[0].Name, "Edge1")
        sk.addExternal(self._src[1].Name, "Edge1")
        sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(10, 10, 0), V(0, 0, 1), 10), -math.pi / 2, 0.0)
        )
        C = Sketcher.Constraint
        first = (
            C("Coincident", 0, 1, -3, 2)
            if variant == "coincident"
            else C("PointOnObject", 0, 1, -3)
        )
        sk.addConstraint(
            [first, C("Tangent", 0, -3), C("Coincident", 0, 2, -4, 1), C("Tangent", 0, -4)]
        )
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self._at = App.Placement()
        return sk

    def _extApply(self, cumulative):
        def apply(sk, move):
            self._at = move.multiply(self._at) if cumulative else move
            for f in self._src:
                f.Placement = self._at

        return apply

    def _extCheck(self, sk, move):
        arc = sk.Geometry[0]
        want = [
            (arc.Center, V(10, 10, 0)),
            (arc.StartPoint, V(10, 0, 0)),
            (arc.EndPoint, V(20, 10, 0)),
        ]
        return max(
            [(got - self._at.multVec(exp)).Length for got, exp in want] + [abs(arc.Radius - 10)]
        )

    def _extSweep(self, variant, moves, cumulative):
        sk = self._probeAExternal(variant)
        self._sweep(
            sk,
            moves,
            self._extApply(cumulative),
            self._extCheck,
            App.Placement(),
            cumulative,
            closed=False,
        )

    def testProbeAExternalFromBase(self):
        for variant in ("coincident", "pointon"):
            with self.subTest(variant=variant):
                self._extSweep(variant, self.MOVES, False)

    def testProbeAExternalCumulative(self):
        for variant in ("coincident", "pointon"):
            with self.subTest(variant=variant):
                self._extSweep(variant, self.MOVES, True)

    def testProbeAExternalTurns(self):
        for variant in ("coincident", "pointon"):
            with self.subTest(variant=variant):
                self._extSweep(variant, self.TURNS, False)

    # ops#1455 1b: an external line turned by more than 90 degrees used to read as reversed, its
    # Tangent's side read again from the arc's old place, and the solve reported -3 or -4. Since
    # revision 3 a source moved by its Placement decides the side from the move, and the arc placed
    # at the solution solves exactly (testProbeAExternalWideTurnsSidesKept). The solve
    # from the arc's old place failed still: 135 (coincident) gave -4, 180 (pointon) -3, and 90
    # (pointon) solved 1.6e-5 off. Since ops#1509 the arc is carried along by the turn.
    def _wideTurns(self, variant):
        sk = self._probeAExternal(variant)
        return self._run(
            sk,
            self.WIDE_TURNS,
            self._extApply(False),
            self._extCheck,
            App.Placement(),
            False,
            False,
        )

    def testProbeAExternalWideTurnsAreLoud(self):
        """A failure is a reported conflict or the diagnosis drift, never a mirrored solve."""
        for variant in ("coincident", "pointon"):
            with self.subTest(variant=variant):
                for label, rc, worst, kept, edges in self._wideTurns(variant):
                    self.assertTrue(rc in (-3, -4) or worst < 1e-4, (label, rc, worst))

    def testProbeAExternalWideTurnsSidesKept(self):
        """The sides after a wide turn are the turn's: the arc placed at the solution solves exactly"""
        for variant in ("coincident", "pointon"):
            for move in self.WIDE_TURNS:
                with self.subTest(variant=variant, turn=move.Rotation.Angle):
                    sk = self._probeAExternal(variant)
                    self._extApply(False)(sk, move)
                    self.doc.recompute()
                    deg = math.degrees(move.Rotation.Angle) * (1 if move.Rotation.Axis.z > 0 else -1)
                    g = sk.Geometry
                    g[0] = Part.ArcOfCircle(
                        Part.Circle(move.multVec(V(10, 10, 0)), V(0, 0, 1), 10),
                        math.radians(deg - 90),
                        math.radians(deg),
                    )
                    sk.Geometry = g
                    self.assertEqual(sk.solve(), 0)
                    self.assertLess(self._extCheck(sk, move), 1e-9)
                    for name in [sk.Name] + [f.Name for f in self._src]:
                        self.doc.removeObject(name)

    def testProbeAExternalWideTurnsCoincident(self):
        self.assertEqual(self._wideTurns("coincident"), [])

    def testProbeAExternalWideTurnsPointOn(self):
        self.assertEqual(self._wideTurns("pointon"), [])

    # The same flip with one free DoF was silent: an arc from an external line's end, Coincident,
    # Tangent and a Radius (its end free), the line moved (7, 3) and turned -90 or 180 degrees
    # about (10, 0), solved 0 with the arc mirrored across the line (ops#1455 1b; fixed by 1b r3).
    def _freeEndTurns(self, degrees):
        src = self.doc.addObject("Part::Feature", "L1")
        src.Shape = Part.LineSegment(V(0, 0, 0), V(10, 0, 0)).toShape()
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(src.Name, "Edge1")
        sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(10, 10, 0), V(0, 0, 1), 10), -math.pi / 2, 0.0)
        )
        C = Sketcher.Constraint
        sk.addConstraint([C("Coincident", 0, 1, -3, 2), C("Tangent", 0, -3), C("Radius", 0, 10)])
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        bad = []
        for deg in degrees:
            at = App.Placement(V(7, 3, 0), App.Rotation(V(0, 0, 1), deg), V(10, 0, 0))
            src.Placement = at
            self.doc.recompute()
            rc = sk.solve()
            arc = sk.Geometry[0]
            off = max(
                (arc.Center - at.multVec(V(10, 10, 0))).Length,
                (arc.StartPoint - at.multVec(V(10, 0, 0))).Length,
                abs(arc.Radius - 10),
            )
            if rc != 0 or not off < 1e-6:
                bad.append((deg, rc, round(off, 3)))
        return bad

    def testProbeAExternalFreeEndTurnsSameSide(self):
        """Turns that leave the arc's old place on its side (120: reversed, not crossed) solve."""
        self.assertEqual(self._freeEndTurns((30, 120)), [])

    def testProbeAExternalFreeEndTurns(self):
        self.assertEqual(self._freeEndTurns((-90, 180)), [])


# FreeCAD-CH (ops#1509, notes/sketcher-carried-start-1455.md): references that all turn by one rigid
# motion carry a fully defined sketch along, where the plain solve took a mirrored solution, silently,
# or none. Every turn is one edit from the drawn sketch, about a point off the sketch's origin.
class TestSketchCarriedStart(unittest.TestCase):
    PIVOT = V(7, 3, 0)
    TURNS = (30, 60, 85, 89, 90, 91, 120, 135, 150, 179, 180, -60, -89, -90, -135, -150)

    def setUp(self):
        self.doc = App.newDocument("SketchCarriedStart")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _turn(self, deg):
        return App.Placement(V(), App.Rotation(V(0, 0, 1), deg), self.PIVOT)

    def _sketch(self, *edges):
        """a sketch on one external line per edge (GeoIds -3, -4, ...), each its own object's"""
        self.src = []
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        for a, b in edges:
            f = self.doc.addObject("Part::Feature", "Src")
            f.Shape = Part.LineSegment(V(*a, 0), V(*b, 0)).toShape()
            self.src.append(f)
            self.doc.recompute()
            sk.addExternal(f.Name, "Edge1")
        return sk

    def _solved(self, sk):
        self.doc.recompute()
        self.assertEqual(sk.getStatusString(), "Valid")
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self.assertEqual(sk.DoF, 0)

    def _place(self, move):
        for f in self.src:
            f.Placement = move

    def _points(self, sk):
        points = []
        for g in sk.Geometry:
            if isinstance(g, Part.Point):
                points.append(V(g.X, g.Y, 0))
                continue
            points += [g.StartPoint, g.EndPoint]
            if hasattr(g, "Center"):
                points.append(g.Center)
        return points

    def _isAt(self, sk, want, tol=2e-6):
        got = self._points(sk)
        self.assertEqual(len(got), len(want))
        for g, w in zip(got, want):
            self.assertLess((g - w).Length, tol, (got, want))

    def _follows(self, sk, turns=TURNS):
        drawn = self._points(sk)
        for deg in turns:
            with self.subTest(turn=deg):
                move = self._turn(deg)
                self._place(move)
                self._solved(sk)
                self._isAt(sk, [move.multVec(p) for p in drawn])
                self._place(App.Placement())
                self._solved(sk)
                self._isAt(sk, drawn)

    def _arc(self, *held, radius=True):
        """r 10 about (10, 10) from the end of -3 to the line -4, tangent there: the twin's centre
        is (-10, 10)"""
        sk = self._sketch(((-5, 10), (0, 10)), ((0, 0), (25, 0)))
        sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(10, 10, 0), V(0, 0, 1), 10), math.pi, 1.5 * math.pi)
        )
        C = Sketcher.Constraint
        sk.addConstraint([C("Coincident", 0, 1, -3, 2), *held])
        if radius:
            sk.addConstraint(C("Radius", 0, 10.0))
        self._solved(sk)
        return sk

    def _tangentArc(self):
        return self._arc(Sketcher.Constraint("Tangent", 0, 2, -4))

    def testArcToATangentLine(self):
        self._follows(self._tangentArc())

    def testArcToATangentEdge(self):
        C = Sketcher.Constraint
        self._follows(self._arc(C("Tangent", 0, -4), C("PointOnObject", 0, 2, -4)))

    def _circleBesideALine(self, circle, tied):
        """a line on the edge's ends and a circle at two distances from them: of the edge's own points,
        or of two points of the sketch that lie on those"""
        sk = self._sketch(((0, 0), (60, 0)))
        x, y = circle
        C = Sketcher.Constraint
        sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(60, 0, 0)))
        sk.addGeometry(Part.Circle(V(x, y, 0), V(0, 0, 1), 1))
        a, b = ((0, 1), (0, 2)) if tied == "line" else ((-3, 1), (-3, 2))
        sk.addConstraint(
            [
                C("Coincident", 0, 1, -3, 1),
                C("Coincident", 0, 2, -3, 2),
                C("Radius", 1, 1.0),
                C("Distance", 1, 3, *a, math.hypot(x, y)),
                C("Distance", 1, 3, *b, math.hypot(60 - x, y)),
            ]
        )
        self._solved(sk)
        return sk

    def testHeldAtDistancesFromAnEdgeIsNotCarried(self):
        """A circle at two distances from the edge's ends takes the place nearest its drawing however
        far the edge turns, as in Onshape (ops#1512, row xl2-6)"""
        for deg, place in ((60, (22.990, 9.821)), (89, (15.347, 19.735)), (135, (-3.536, 24.749))):
            with self.subTest(turn=deg):
                sk = self._circleBesideALine((20, 15), "edge")
                self._place(App.Placement(V(), App.Rotation(V(0, 0, 1), deg)))
                self._solved(sk)
                self.assertLess((sk.Geometry[1].Center - V(*place, 0)).Length, 1e-3)

    def testShiftAndSmallTurnStayAsSolved(self):
        """Below 60 degrees the plain solve's place stays, as in the releases. Held by the sketch's own
        line it is not read in Onshape; there a shift takes the circle along already"""
        for tied, shifted in (("edge", (20, 1)), ("line", (20, 19))):
            for deg, up, place in ((0, 10, shifted), (45, 0, (20.506, 7.778))):
                with self.subTest(tied=tied, turn=deg, up=up):
                    sk = self._circleBesideALine((20, 9), tied)
                    self._place(App.Placement(V(0, up, 0), App.Rotation(V(0, 0, 1), deg)))
                    self._solved(sk)
                    self.assertLess((sk.Geometry[1].Center - V(*place, 0)).Length, 1e-3)

    def testTurnThenTurnOn(self):
        """Each turn from the last one's result: the drawing is the one last solved"""
        sk = self._tangentArc()
        drawn = self._points(sk)
        for deg in (100, 260, 80, -90, 0):
            self._place(self._turn(deg))
            self._solved(sk)
            self._isAt(sk, [self._turn(deg).multVec(p) for p in drawn])
            sk.touch()  # nothing moved: nothing to carry
            self._solved(sk)
            self._isAt(sk, [self._turn(deg).multVec(p) for p in drawn])

    def testUndoThenAnotherTurn(self):
        """With no recompute between: the source's last seen place is the undone one"""
        sk = self._tangentArc()
        drawn = self._points(sk)
        self.doc.UndoMode = 1
        self.doc.openTransaction("turn")
        self._place(self._turn(135))
        self._solved(sk)
        self.doc.commitTransaction()
        self.doc.undo()
        self._place(self._turn(120))
        self._solved(sk)
        self._isAt(sk, [self._turn(120).multVec(p) for p in drawn])

    def testCircleThatShiftsBesideATurn(self):
        """A circle's centre goes where the turn takes it though its source does not spin"""
        cyl = self.doc.addObject("Part::Cylinder", "Cylinder")
        cyl.Placement.Base = V(0, 10, 0)
        sk = self._sketch(((0, 0), (25, 0)))
        self.doc.recompute()
        rim = next(
            i + 1
            for i, e in enumerate(cyl.Shape.Edges)
            if isinstance(e.Curve, Part.Circle) and abs(e.Curve.Center.z) < 1e-9
        )
        sk.addExternal(cyl.Name, "Edge%d" % rim)
        sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(10, 10, 0), V(0, 0, 1), 10), math.pi, 1.5 * math.pi)
        )
        C = Sketcher.Constraint
        sk.addConstraint(
            [C("Coincident", 0, 1, -4, 3), C("Tangent", 0, 2, -3), C("Radius", 0, 10.0)]
        )
        self._solved(sk)
        drawn = self._points(sk)
        move = self._turn(120)
        self._place(move)
        cyl.Placement.Base = move.multVec(V(0, 10, 0))
        self._solved(sk)
        self._isAt(sk, [move.multVec(p) for p in drawn])

    def testUndoRedoSaveReopen(self):
        sk = self._tangentArc()
        drawn = self._points(sk)
        self.doc.UndoMode = 1
        self.doc.openTransaction("turn")
        self._place(self._turn(135))
        self._solved(sk)
        self.doc.commitTransaction()
        turned = [self._turn(135).multVec(p) for p in drawn]
        self._isAt(sk, turned)
        self.doc.undo()
        self._solved(sk)
        self._isAt(sk, drawn)
        self.doc.redo()
        self._solved(sk)
        self._isAt(sk, turned)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "carried.FCStd")
            self.doc.saveAs(path)
            names = [f.Name for f in self.src]
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
        self.src = [self.doc.getObject(name) for name in names]
        sk = self.doc.getObject("Sketch")
        self._isAt(sk, turned)
        # the first edit after an open is carried too
        self._place(self._turn(-90))
        self._solved(sk)
        self._isAt(sk, [self._turn(-90).multVec(p) for p in drawn])

    def testRemadeSource(self):
        """The references re-made in their turned place, not moved, as after an upstream edit: carried
        up to a right angle. Past it the sides of the constraints on them are read again from the
        sketch's place, so the arc may fail, but it does not end on the twin"""
        C = Sketcher.Constraint
        ends = (V(-5, 10, 0), V(0, 10, 0)), (V(0, 0, 0), V(25, 0, 0))
        lines = [self.doc.addObject("Part::Line", "Line") for _ in ends]

        def place(move):
            for line, (a, b) in zip(lines, ends):
                a, b = move.multVec(a), move.multVec(b)
                line.X1, line.Y1, line.X2, line.Y2 = a.x, a.y, b.x, b.y

        place(App.Placement())
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        for line in lines:
            sk.addExternal(line.Name, "Edge1")
        sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(10, 10, 0), V(0, 0, 1), 10), math.pi, 1.5 * math.pi)
        )
        sk.addConstraint(
            [C("Coincident", 0, 1, -3, 2), C("Tangent", 0, 2, -4), C("Radius", 0, 10.0)]
        )
        self._solved(sk)
        drawn = self._points(sk)
        for deg in (60, 85, 89, -89, 120, 150):
            with self.subTest(turn=deg):
                place(self._turn(deg))
                self.doc.recompute()
                if abs(deg) < 90 or sk.solve() == 0:
                    self._isAt(sk, [self._turn(deg).multVec(p) for p in drawn])
                place(App.Placement())
                self._solved(sk)
                self._isAt(sk, drawn)

    def _besideALine(self, l0, tie):
        """L0 Parallel to a sketch line P whose ends are the external line's (ops#1507, case 2)"""
        sk = self._sketch(((0, 0), (10, 0)))
        sk.addGeometry([Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in (l0, ((0, 0), (10, 0)))])
        C = Sketcher.Constraint
        sk.addConstraint(
            [
                C("Coincident", 0, tie[0], -3, tie[1]),
                C("Distance", 0, 10.0),
                C("Coincident", 1, 1, -3, 1),
                C("Coincident", 1, 2, -3, 2),
            ]
        )
        return sk

    def testLineParallelToASketchLine(self):
        for tie in ((1, 2), (2, 1)):
            with self.subTest(tie=tie):
                sk = self._besideALine(((10, 0), (0, 0)), tie)
                sk.addConstraint(Sketcher.Constraint("Parallel", 0, 1))
                self._solved(sk)
                self._follows(sk)

    # What is not carried: today's result, which is Onshape's where it was read

    def testParallelToTheEdgeTakesTheSmallerTurn(self):
        """T4: the drawn direction is kept at 180 degrees, though the sketch changes shape"""
        sk = self._besideALine(((10, 0), (0, 0)), (1, 2))
        sk.addConstraint(Sketcher.Constraint("Parallel", 0, -3))
        self._solved(sk)
        self._place(App.Placement(V(), App.Rotation(V(0, 0, 1), 180)))
        self._solved(sk)
        self._isAt(sk, [V(-10, 0, 0), V(-20, 0, 0), V(0, 0, 0), V(-10, 0, 0)])

    def testHorizontalLineIsNotReversed(self):
        """A Horizontal holds on the line turned half round too: the sketch's own direction stays"""
        sk = self._besideALine(((10, 0), (20, 0)), (1, 2))
        sk.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self._solved(sk)
        self._place(App.Placement(V(), App.Rotation(V(0, 0, 1), 180)))
        self._solved(sk)
        self._isAt(sk, [V(-10, 0, 0), V(0, 0, 0), V(0, 0, 0), V(-10, 0, 0)])

    def testPointOnTheEdgeStays(self):
        """T5's kind: a point on the edge's line still meets it after half a turn"""
        sk = self._sketch(((0, 0), (10, 0)))
        sk.addGeometry([Part.Point(V(0, 0, 0)), Part.Point(V(6, 0, 0))])
        C = Sketcher.Constraint
        sk.addConstraint(
            [
                C("Coincident", 0, 1, -3, 1),
                C("PointOnObject", 1, 1, -3),
                C("Distance", 0, 1, 1, 1, 6.0),
            ]
        )
        self._solved(sk)
        self._place(App.Placement(V(), App.Rotation(V(0, 0, 1), 180)))
        self._solved(sk)
        self._isAt(sk, [V(0, 0, 0), V(6, 0, 0)])

    def testHeldAlongTheEdgeBesideAnotherLine(self):
        """T5's kind: what slides on the edge's line takes the smaller turn whatever else the sketch
        holds"""
        for deg, want in ((120, (3, -5.196152)), (135, (4.242641, -4.242641)), (180, (6, 0))):
            with self.subTest(turn=deg):
                sk = self._sketch(((0, 0), (10, 0)))
                sk.addGeometry([Part.Point(V(6, 0, 0)), Part.LineSegment(V(0, 0, 0), V(10, 0, 0))])
                C = Sketcher.Constraint
                sk.addConstraint(
                    [
                        C("Coincident", 1, 1, -3, 1),
                        C("Coincident", 1, 2, -3, 2),
                        C("PointOnObject", 0, 1, -3),
                        C("Distance", 0, 1, 1, 1, 6.0),
                    ]
                )
                self._solved(sk)
                move = App.Placement(V(), App.Rotation(V(0, 0, 1), deg))
                self._place(move)
                self._solved(sk)
                self._isAt(sk, [V(*want, 0), V(), move.multVec(V(10, 0, 0))])

    def testAlongTheEdgeByOtherMeans(self):
        """T5's kind held otherwise: a line through the edge's two vertices, and two circles tangent
        to the edge. Past a right angle both take the smaller turn"""
        C = Sketcher.Constraint
        for deg in (120, 180):
            move = App.Placement(V(), App.Rotation(V(0, 0, 1), deg))
            back = App.Placement(V(), App.Rotation(V(0, 0, 1), deg - 180))
            with self.subTest(turn=deg, held="line through vertices"):
                f = self.doc.addObject("Part::Feature", "Src")
                f.Shape = Part.LineSegment(V(0, 0, 0), V(10, 0, 0)).toShape()
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                self.doc.recompute()
                sk.addExternal(f.Name, "Vertex1")
                sk.addExternal(f.Name, "Vertex2")
                sk.addGeometry(
                    [Part.LineSegment(V(2, 0, 0), V(8, 0, 0)), Part.LineSegment(V(), V(10, 0, 0))]
                )
                sk.addConstraint(
                    [
                        C("Coincident", 1, 1, -3, 1),
                        C("Coincident", 1, 2, -4, 1),
                        C("PointOnObject", -3, 1, 0),
                        C("PointOnObject", -4, 1, 0),
                        C("Distance", 0, 1, -3, 1, 2.0),
                        C("Distance", 0, 6.0),
                    ]
                )
                self._solved(sk)
                f.Placement = move
                self._solved(sk)
                self._isAt(
                    sk,
                    [back.multVec(V(2, 0, 0)), back.multVec(V(8, 0, 0)), V(), move.multVec(V(10, 0, 0))],
                )
            with self.subTest(turn=deg, held="tangent circles"):
                sk = self._sketch(((0, 0), (10, 0)))
                sk.addGeometry(
                    [
                        Part.Circle(V(1, 3, 0), V(0, 0, 1), 3),
                        Part.Circle(V(7, 3, 0), V(0, 0, 1), 3),
                        Part.LineSegment(V(0, 0, 0), V(10, 0, 0)),
                    ]
                )
                sk.addConstraint(
                    [
                        C("Coincident", 2, 1, -3, 1),
                        C("Coincident", 2, 2, -3, 2),
                        C("Radius", 0, 3.0),
                        C("Equal", 0, 1),
                        C("Tangent", 0, -3),
                        C("Tangent", 1, -3),
                        C("Distance", 0, 3, -3, 1, math.sqrt(10)),
                        C("Distance", 0, 3, 1, 3, 6.0),
                    ]
                )
                self._solved(sk)
                self._place(move)
                self._solved(sk)
                # the second circle lies the way the drawn one did, not the way the edge turned
                along = sk.Geometry[1].Center - sk.Geometry[0].Center
                self.assertLess((along - back.multVec(V(6, 0, 0))).Length, 2e-6)

    def testSourceTurnedOverIsNoTurn(self):
        """A lone edge whose source is turned over about the edge's middle has its ends exchanged and
        did not turn; nor one re-made reversed beside a reference on its end"""
        C = Sketcher.Constraint

        def triangle(sk):
            apex = V(6.4, 4.8, 0)
            sk.addGeometry([Part.LineSegment(V(0, 0, 0), apex), Part.LineSegment(V(10, 0, 0), apex)])
            sk.addConstraint(
                [
                    C("Coincident", 0, 1, -3, 1),
                    C("Coincident", 1, 1, -3, 2),
                    C("Coincident", 0, 2, 1, 2),
                    C("Distance", 0, 8.0),
                    C("Distance", 1, 6.0),
                ]
            )

        sk = self._sketch(((0, 0), (10, 0)))
        triangle(sk)
        self._solved(sk)
        self._place(App.Placement(V(), App.Rotation(V(0, 1, 0), 180), V(5, 0, 0)))
        self._solved(sk)
        self.assertLess((sk.Geometry[0].EndPoint - V(3.6, 4.8, 0)).Length, 2e-6)

        # over an axis at 42 degrees, which reads as a turn of 84
        self._place(App.Placement())
        self._solved(sk)
        axis = V(math.cos(math.radians(42)), math.sin(math.radians(42)), 0)
        over = App.Placement(V(), App.Rotation(axis, 180))
        self._place(over)
        self._solved(sk)
        self.assertLess((sk.Geometry[0].EndPoint - over.multVec(V(6.4, 4.8, 0))).Length, 2e-6)

        # two edges in one line, which don't look the same turned half round
        sk = self._sketch(((0, 0), (10, 0)), ((15, 0), (20, 0)))
        triangle(sk)
        sk.addGeometry(Part.Point(V(20, 0, 0)))
        sk.addConstraint(C("Coincident", 2, 1, -4, 2))
        self._solved(sk)
        self._place(App.Placement(V(), App.Rotation(V(0, 1, 0), 180)))
        self._solved(sk)
        self.assertLess((sk.Geometry[0].EndPoint - V(-6.4, 4.8, 0)).Length, 2e-6)

        line = self.doc.addObject("Part::Line", "Line")
        line.X2 = 10
        line.X1 = line.Y1 = line.Z1 = line.Y2 = line.Z2 = 0
        vertex = self.doc.addObject("Part::Vertex", "Vertex")
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(line.Name, "Edge1")
        sk.addExternal(vertex.Name, "Vertex1")
        triangle(sk)
        sk.addGeometry(Part.Point(V(0, 0, 0)))
        sk.addConstraint(C("Coincident", 2, 1, -4, 1))
        self._solved(sk)
        line.X1, line.X2, vertex.X = 10, 0, 10
        self._solved(sk)
        self.assertLess((sk.Geometry[0].EndPoint - V(3.6, 4.8, 0)).Length, 2e-6)

    def testReversedEdgeIsNoTurn(self):
        """An edge re-made in place with its ends exchanged is not one turned half round: a triangle
        on it stays on its side. One that did turn half round takes the triangle along"""
        C = Sketcher.Constraint
        line = self.doc.addObject("Part::Line", "Line")
        line.X1, line.X2 = 0, 10
        line.Y1 = line.Z1 = line.Y2 = line.Z2 = 0
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(line.Name, "Edge1")
        apex = V(6.4, 4.8, 0)
        sk.addGeometry([Part.LineSegment(V(0, 0, 0), apex), Part.LineSegment(V(10, 0, 0), apex)])
        sk.addConstraint(
            [
                C("Coincident", 0, 1, -3, 1),
                C("Coincident", 1, 1, -3, 2),
                C("Coincident", 0, 2, 1, 2),
                C("Distance", 0, 8.0),
                C("Distance", 1, 6.0),
            ]
        )
        self._solved(sk)
        line.Placement = App.Placement(V(), App.Rotation(V(0, 0, 1), 180), V(5, 0, 0))
        self._solved(sk)
        self.assertLess((sk.Geometry[0].EndPoint - V(3.6, -4.8, 0)).Length, 2e-6)
        line.Placement = App.Placement()
        self._solved(sk)
        self.assertLess((sk.Geometry[0].EndPoint - apex).Length, 2e-6)
        line.X1, line.X2 = 10, 0
        self._solved(sk)
        self.assertLess((sk.Geometry[0].EndPoint - V(3.6, 4.8, 0)).Length, 2e-6)

    def testRedrawnLineAfterAWayBack(self):
        """The line redrawn from its other end lies as one turned half round. The triangle on it stays on
        its side, whatever the line did before: a figure it had on the turned line does not come back
        (ops#1551)"""
        C = Sketcher.Constraint
        turned = App.Placement(V(), App.Rotation(V(0, 0, 1), 180), V(5, 0, 0))

        def reopened(folder):
            path = os.path.join(folder, "line.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)  # tearDown closes it
            return self.doc.getObject(line), self.doc.getObject(sketch)

        for turns, reopenWhen in (
            (0, None), (1, None), (2, None), (0, "back"), (1, "back"), (1, "turned"), (1, "redrawn")
        ):
            with self.subTest(turns=turns, reopened=reopenWhen), tempfile.TemporaryDirectory() as folder:
                src = self.doc.addObject("Part::Line", "Line")
                src.X1, src.X2 = 0, 10
                src.Y1 = src.Z1 = src.Y2 = src.Z2 = 0
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                line, sketch = src.Name, sk.Name
                self.doc.recompute()
                sk.addExternal(line, "Edge1")
                apex = V(6.4, 4.8, 0)
                sk.addGeometry([Part.LineSegment(V(0, 0, 0), apex), Part.LineSegment(V(10, 0, 0), apex)])
                sk.addConstraint(
                    [
                        C("Coincident", 0, 1, -3, 1),
                        C("Coincident", 1, 1, -3, 2),
                        C("Coincident", 0, 2, 1, 2),
                        C("Distance", 0, 8.0),
                        C("Distance", 1, 6.0),
                    ]
                )
                self._solved(sk)
                for _ in range(turns):
                    src.Placement = turned
                    self._solved(sk)
                    self.assertLess((sk.Geometry[0].EndPoint - V(3.6, -4.8, 0)).Length, 2e-6)
                    if reopenWhen == "turned":
                        src, sk = reopened(folder)
                    src.Placement = App.Placement()
                    self._solved(sk)
                    self.assertLess((sk.Geometry[0].EndPoint - apex).Length, 2e-6)
                if reopenWhen == "back":
                    src, sk = reopened(folder)
                src.X1, src.X2 = 10, 0
                self._solved(sk)
                self.assertLess((sk.Geometry[0].EndPoint - V(3.6, 4.8, 0)).Length, 2e-6)
                if reopenWhen == "redrawn":
                    src, sk = reopened(folder)
                src.X1, src.X2 = 0, 10
                self._solved(sk)
                self.assertLess((sk.Geometry[0].EndPoint - apex).Length, 2e-6)

    def testChangedDimensionIsNotCarried(self):
        """A dimension edited in the same recompute has no carried sketch: the new value holds"""
        sk = self._tangentArc()
        sk.setDatum(2, _q(12))
        self._place(self._turn(40))
        self._solved(sk)
        self.assertAlmostEqual(sk.Geometry[0].Radius, 12.0, 6)

    def testTurnedOverSourceIsNotCarried(self):
        """The references turned over: no turn in the plane fits. The arc mirrors with them or the
        solve says so"""
        sk = self._tangentArc()
        self._place(App.Placement(V(), App.Rotation(V(1, 0, 0), 180)))
        self.doc.recompute()
        if sk.solve() == 0:
            self.assertLess((sk.Geometry[0].Center - V(10, -10, 0)).Length, 2e-6)
        else:
            self.assertLess((sk.Geometry[0].Center - V(10, 10, 0)).Length, 2e-6)

    def testFreeSketchIsNotCarried(self):
        """With freedom left the solver's own result stands"""
        sk = self._sketch(((0, 0), (10, 0)))
        sk.addGeometry([Part.LineSegment(V(10, 0, 0), V(15, 5, 0))])
        sk.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -3, 2))
        self.doc.recompute()
        self._place(App.Placement(V(), App.Rotation(V(0, 0, 1), 180)))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self._isAt(sk, [V(-10, 0, 0), V(15, 5, 0)])


if __name__ == "__main__":
    unittest.main()


class TestSketchTrimBranch(_EditSweepCase):
    """After a trim, an edit keeps every end on the crossing it was cut at (ops#1455 part 4b,
    notes/sketcher-trim-branch-tests-plan-1455.md)."""

    def _line(self, x1, y1, x2, y2):
        return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))

    # B1: the closed profile, the line taken through the circles' centres and back
    def _signed(self):
        sk = self._twoCircles()
        self.assertEqual(sum(1 for c in sk.Constraints if c.Type == "Coincident"), 4)  # 3 joints, 1 centre
        ln = [i for i, g in enumerate(sk.Geometry) if isinstance(g, Part.LineSegment)][0]
        sk.delConstraint(self._tc[2])
        h = sk.addConstraint(Sketcher.Constraint("DistanceY", -1, 1, ln, 1, 5.0))
        rads = [i for i, c in enumerate(sk.Constraints) if c.Type == "Radius"]
        self._tc = (rads[0], rads[1], h)
        self.doc.recompute()
        return sk

    def testHeightThroughZero(self):
        sk = self._signed()
        hs = [float(h) for h in list(range(5, -6, -1)) + list(range(-4, 6))]
        self._sweep(sk, [(10.0, 10.0, h) for h in hs], self._twoCirclesApply, self._twoCirclesCheck, None, True)

    def testDistanceNearZero(self):
        sk = self._twoCircles()
        hs = [5 - 0.5 * i for i in range(10)] + [0.5 + 0.5 * i for i in range(10)]
        self._sweep(sk, [(10.0, 10.0, h) for h in hs], self._twoCirclesApply, self._twoCirclesCheck, None, True)

    def testDistanceZeroRefused(self):
        sk = self._twoCircles()
        before = [g.toShape().exportBrepToString() for g in sk.Geometry]
        with self.assertRaises(ValueError):
            sk.setDatum(self._tc[2], _q(0.0))
        self.assertEqual([g.toShape().exportBrepToString() for g in sk.Geometry], before)

    # B2: ends that are Points on whole circles
    def _wholeCircles(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        C = Sketcher.Constraint
        c1 = sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10))
        c2 = sk.addGeometry(Part.Circle(V(15, 0, 0), V(0, 0, 1), 10))
        ln = sk.addGeometry(self._line(-20, 5, 35, 5))
        sk.addConstraint(
            [
                C("Coincident", c1, 3, -1, 1),
                C("PointOnObject", c2, 3, -1),
                C("DistanceX", -1, 1, c2, 3, 15.0),
                C("Radius", c1, 10.0),
                C("Radius", c2, 10.0),
                C("Horizontal", ln),
                C("Distance", -1, 1, ln, 5.0),
            ]
        )
        self.doc.recompute()
        self._trim(sk, [(-15, 5), (30, 5)])
        on = {(c.First, c.FirstPos, c.Second) for c in sk.Constraints if c.Type == "PointOnObject"}
        self.assertTrue({(ln, 1, c1), (ln, 2, c2)} <= on)
        sk.delConstraint([i for i, c in enumerate(sk.Constraints) if c.Type == "Distance"][0])
        h = sk.addConstraint(C("DistanceY", -1, 1, ln, 1, 5.0))
        rads = [i for i, c in enumerate(sk.Constraints) if c.Type == "Radius"]
        self._tc = (rads[0], rads[1], h)
        self.doc.recompute()
        return sk

    @staticmethod
    def _wholeCheck(sk, edit):
        r1, r2, h = edit
        g = [g for g in sk.Geometry if isinstance(g, Part.LineSegment)][0]
        start = V(-math.sqrt(r1 * r1 - h * h), h, 0)
        end = V(15 + math.sqrt(r2 * r2 - h * h), h, 0)
        return max((g.StartPoint - start).Length, (g.EndPoint - end).Length)

    def testWholeCirclesKeepTheirCrossings(self):
        sk = self._wholeCircles()
        base = (10.0, 10.0, 5.0)
        edits = [(10.0, 10.0, float(h)) for h in (4, 3, 2, 1, -1, -3, 6, 7, 8, 9, 9.5)]
        edits += [(6.0, 10.0, 5.0), (6.5, 10.0, 5.0), (8.0, 10.0, 5.0), (14.0, 10.0, 5.0)]
        self._sweep(sk, edits, self._twoCirclesApply, self._wholeCheck, base, False, closed=None)

    # B4: after four of the seven trims, some arc ends are still Points on objects
    def testHalfTrimmedProfile(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        C = Sketcher.Constraint
        c1 = sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10))
        c2 = sk.addGeometry(Part.Circle(V(15, 0, 0), V(0, 0, 1), 10))
        ln = sk.addGeometry(self._line(-20, 5, 35, 5))
        sk.addConstraint(
            [
                C("Coincident", c1, 3, -1, 1),
                C("PointOnObject", c2, 3, -1),
                C("DistanceX", -1, 1, c2, 3, 15.0),
                C("Radius", c1, 10.0),
                C("Radius", c2, 10.0),
                C("Horizontal", ln),
                C("Distance", -1, 1, ln, 5.0),
            ]
        )
        self.doc.recompute()
        self._trim(sk, [(-15, 5), (30, 5), (0, 10), (8.2, 5.75)])

        def sides():
            out = []
            for g in sk.Geometry:
                if isinstance(g, Part.Circle):
                    continue
                for p in (g.StartPoint, g.EndPoint):
                    cx = 0.0 if not hasattr(g, "Center") else g.Center.x
                    out.append((p.x > cx, p.y > 0))
            return out

        want = sides()
        index = {"h": [i for i, c in enumerate(sk.Constraints) if c.Type == "Distance"][0]}
        index["r"] = [i for i, c in enumerate(sk.Constraints) if c.Type == "Radius"][0]
        for name, values in (("h", (4, 3, 2, 3, 4, 5)), ("r", (9.5, 9, 8.5, 8, 9, 10))):
            for value in values:
                sk.setDatum(index[name], _q(value))
                self.doc.recompute()
                self.assertEqual(sk.solve(), 0, "{} = {}".format(name, value))
                self.assertEqual(sides(), want, "{} = {}".format(name, value))

    # C3: an arc cut where a line crosses it, and tangent there to a third line that then moves
    def testArcFollowsTheThirdLine(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        C = Sketcher.Constraint
        m = sk.addGeometry(self._line(0, 0, 25, 0))
        ln = sk.addGeometry(self._line(10, 8, 10, 0))
        arc = sk.addGeometry(Part.ArcOfCircle(Part.Circle(V(10, 10, 0), V(0, 0, 1), 10), math.pi, 1.5 * math.pi))
        sk.addConstraint(
            [
                C("Horizontal", m),
                C("DistanceX", -1, 1, m, 1, 0.0),
                C("DistanceX", -1, 1, m, 2, 25.0),
                C("Vertical", ln),
                C("Distance", ln, 8.0),
                C("Coincident", ln, 2, arc, 2),
                C("PointOnObject", ln, 2, m),
                C("Radius", arc, 10.0),
                C("DistanceX", -1, 1, arc, 1, 0.0),
                C("DistanceY", -1, 1, arc, 1, 10.0),
                C("Tangent", arc, m),
            ]
        )
        h = sk.addConstraint(C("DistanceY", -1, 1, m, 1, 0.0))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        for i in range(1, 7):
            y = 0.5 * i
            sk.setDatum(h, _q(y))
            self.doc.recompute()
            self.assertEqual(sk.solve(), 0)
            x = math.sqrt(100 - y * y)
            g = sk.Geometry[arc]
            self.assertLess((g.Center - V(x, y + 10, 0)).Length, TOL)
            self.assertLess((g.EndPoint - V(x, y, 0)).Length, TOL)
            self.assertLess((sk.Geometry[ln].EndPoint - V(x, y, 0)).Length, TOL)

    # B2b: an external circle that moves a little takes the line's end with it, on the same crossing
    def testExternalCircleMovesNear(self):
        src = self.doc.addObject("Part::Feature", "Circle")
        src.Shape = Part.Circle(V(0, 0, 0), V(0, 0, 1), 10).toShape()
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(src.Name, "Edge1")
        C = Sketcher.Constraint
        sk.addGeometry(self._line(-20, 5, 35, 5))
        sk.addConstraint([C("Horizontal", 0), C("DistanceX", -1, 1, 0, 2, 35.0)])
        sk.addConstraint(C("DistanceY", -1, 1, 0, 2, 5.0))
        self.doc.recompute()
        self._trim(sk, [(-15, 5)])
        for dx in (-2.0, 0.0, 2.0, 0.0):
            src.Placement = App.Placement(V(dx, 0, 0), App.Rotation())
            self.doc.recompute()
            self.assertEqual(sk.solve(), 0)
            g = sk.Geometry[0]
            self.assertLess((g.StartPoint - V(dx - math.sqrt(75), 5, 0)).Length, TOL)
            self.assertLess((g.EndPoint - V(35, 5, 0)).Length, TOL)

    # C1, C2: an arc from P (0, 10) to T (10, 0), tangent at T to M, where L crosses it. P, M and L are external.
    def _third(self, order="ML", l_end=(10, 5), sweep=90):
        lines = {
            "P": (V(-5, 10, 0), V(0, 10, 0)),
            "M": (V(0, 0, 0), V(25, 0, 0)),
            "L": (V(10, -5, 0), V(10, l_end[1], 0)) if l_end[1] else (V(10, 8, 0), V(10, 0, 0)),
        }
        self._src = {}
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        ids = {}
        for k, name in enumerate("P" + order):
            f = self.doc.addObject("Part::Feature", name)
            f.Shape = Part.LineSegment(*lines[name]).toShape()
            self._src[name] = f
            self.doc.recompute()
            sk.addExternal(f.Name, "Edge1")
            ids[name] = -3 - k
        circle = Part.Circle(V(10, 10, 0), V(0, 0, 1), 10)
        sk.addGeometry(Part.ArcOfCircle(circle, math.pi, math.pi + math.radians(sweep)))
        r = sk.addConstraint(Sketcher.Constraint("Radius", 0, 10.0))
        sk.renameConstraint(r, "r")
        sk.addConstraint(Sketcher.Constraint("Coincident", 0, 1, ids["P"], 2))
        return sk, ids

    def _arcAt(self, sk, centre, end, at=None):
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.RedundantConstraints), [])
        self.assertEqual(sk.DoF, 0)
        at = at or App.Placement()
        g = sk.Geometry[0]
        for got, want in ((g.Center, centre), (g.StartPoint, (0, 10)), (g.EndPoint, end)):
            self.assertLess((got - at.multVec(V(want[0], want[1], 0))).Length, 2e-6)

    def _rigid(self, sk, turns=TestSketchEditSweep.TURNS):
        for move in TestSketchEditSweep.MOVES + turns:
            for at in (move, App.Placement()):
                for f in self._src.values():
                    f.Placement = at
                self._arcAt(sk, (10, 10), (10, 0), at)

    def testTrimAtATangentLine(self):
        for order in ("ML", "LM"):
            with self.subTest(order=order):
                sk, ids = self._third(order, sweep=180)
                sk.addConstraint(Sketcher.Constraint("Tangent", 0, ids["M"]))
                self.doc.recompute()
                sk.trim(0, V(10 + 10 * math.sqrt(0.5), 10 - 10 * math.sqrt(0.5), 0))
                self._arcAt(sk, (10, 10), (10, 0))
                cons = [(c.Type, c.First, c.FirstPos, c.Second, c.SecondPos) for c in sk.Constraints]
                on_l = ("PointOnObject", 0, 2, ids["L"], 0) in cons
                on_m = ("Tangent", 0, 2, ids["M"], 0) in cons
                self.assertTrue(on_l != on_m, cons)

    # cut by L: the end on L, the edges tangent
    def testArcCutByTheCrossingLine(self):
        sk, ids = self._third()
        C = Sketcher.Constraint
        sk.addConstraint([C("PointOnObject", 0, 2, ids["L"]), C("Tangent", 0, ids["M"])])
        self._arcAt(sk, (10, 10), (10, 0))
        self._rigid(sk)
        self._src["L"].Placement = App.Placement(V(2, 0, 0), App.Rotation())
        self._arcAt(sk, (10, 10), (12, 10 - math.sqrt(96)))
        self._src["L"].Placement = App.Placement()
        self._arcAt(sk, (10, 10), (10, 0))
        sk.setDatum("r", _q(8))
        x = math.sqrt(60)
        self._arcAt(sk, (x, 8), (10, 8 - math.sqrt(64 - (10 - x) ** 2)))

    # cut by M: the end tangent to M
    def testArcCutByTheTangentLine(self):
        sk, ids = self._third()
        sk.addConstraint(Sketcher.Constraint("Tangent", 0, 2, ids["M"]))
        self._arcAt(sk, (10, 10), (10, 0))
        self._rigid(sk, TestSketchEditSweep.TURNS[:2])
        sk.setDatum("r", _q(8))
        self._arcAt(sk, (math.sqrt(60), 8), (math.sqrt(60), 0))

    # Not Trim's: after one turn of 89 degrees the plain solve puts the arc on the other side of P, where it is
    # tangent to M too, with no message (ops#1455): the sketch turns with its edges (ops#1509).
    def testArcCutByTheTangentLineWideTurn(self):
        sk, ids = self._third()
        sk.addConstraint(Sketcher.Constraint("Tangent", 0, 2, ids["M"]))
        self._arcAt(sk, (10, 10), (10, 0))
        self._rigid(sk, TestSketchEditSweep.TURNS[2:])

    # L ends on M: the arc's end is held at a point of M, and the edges are tangent there (1a's case). No radius:
    # the two points and the tangency place the arc.
    def testArcEndHeldOnTheTangentLine(self):
        sk, ids = self._third(l_end=(10, 0))
        C = Sketcher.Constraint
        sk.delConstraint(0)
        sk.addConstraint([C("Coincident", 0, 2, ids["L"], 2), C("Tangent", 0, ids["M"])])
        self._arcAt(sk, (10, 10), (10, 0))
        self._rigid(sk)
