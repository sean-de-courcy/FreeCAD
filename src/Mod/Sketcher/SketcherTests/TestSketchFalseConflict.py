# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1455 group A): a solvable sketch the diagnosis called conflicting.
# The diagnosis tries each dependent group without the equations it picks. It picked every
# equation of the winning constraint, so a two-row Coincident of which only one row was dependent
# was left out whole: the freed point slid in the trial solve, the Coincident then failed its
# check, and a solvable sketch was called conflicting (the edited dimension was then dropped).
# Designed case T2 (notes/sketcher-b2-break-causes-1455.md): lines A (6) and B (25) meet at P, B
# at -135 deg; C (4, along +x) starts at P. Coincident(C.start, B.start), Tangent(A, B) edge to
# edge (two point-on-line rows), Coincident(A.end, B.start) and Distance(A.start, line C) changed
# from its drawn value. Expected geometrically: A and B stay collinear and joined at C's start,
# and A.start lies at the new distance from line C.

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector

EXACT = 1e-7


def _unit(deg):
    return V(math.cos(math.radians(deg)), math.sin(math.radians(deg)), 0)


def _line_distance(point, line):
    u = (line.EndPoint - line.StartPoint).normalize()
    return abs((point - line.StartPoint).cross(u).z)


class TestSketchFalseConflict(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchFalseConflict")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _t2(self, factor, dir_b=-135.0, extra=None, others=0):
        """T2 at P (40, 25), C turned 135 deg from B; the Distance at `factor` x its drawn value;
        `others` horizontal lines of their own after it. Returns (sketch, target distance)."""
        p = V(40, 25, 0)
        ub, uc = _unit(dir_b), _unit(dir_b + 135.0)
        sk = self.doc.addObject("Sketcher::SketchObject", "T2")
        a = sk.addGeometry(Part.LineSegment(p - ub * 6, p), False)
        b = sk.addGeometry(Part.LineSegment(p, p + ub * 25), False)
        c = sk.addGeometry(Part.LineSegment(p, p + uc * 4), False)
        drawn = 6 * ub.cross(uc).Length
        target = drawn * factor
        constraints = [
            Sketcher.Constraint("Coincident", c, 1, b, 1),
            Sketcher.Constraint("Tangent", a, b),
            Sketcher.Constraint("Coincident", a, 2, b, 1),
            Sketcher.Constraint("Distance", a, 1, c, target),
        ]
        if extra is not None:
            constraints.append(Sketcher.Constraint("Distance", a, 1, c, drawn * extra))
        for k in range(others):
            line = sk.addGeometry(Part.LineSegment(V(0, -10 - k, 0), V(5, -10 - k, 0)), False)
            constraints.append(Sketcher.Constraint("Horizontal", line))
        sk.addConstraint(constraints)
        return sk, target

    def _check_solved(self, factor, dir_b=-135.0, redundant=(), partial=(3,), others=0):
        """Solved with every constraint kept, and the reports: the Coincident(A.end, B.start)
        (constraint 3) is redundant in one row (`partial`), or whole (`redundant`)."""
        sk, target = self._t2(factor, dir_b, others=others)
        self.assertEqual(sk.solve(), 0, "T2 x%g at %g deg" % (factor, dir_b))
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self.assertEqual(list(sk.RedundantConstraints), list(redundant))
        self.assertEqual(list(sk.PartiallyRedundantConstraints), list(partial))
        self.doc.recompute()
        self.assertNotIn("Invalid", sk.State)
        self.assertNotIn("Warning", sk.State)
        a, b, c = sk.Geometry[:3]
        self.assertLess((a.EndPoint - b.StartPoint).Length, EXACT)
        self.assertLess((c.StartPoint - b.StartPoint).Length, EXACT)
        self.assertLess(_line_distance(b.EndPoint, a), EXACT)
        self.assertAlmostEqual(_line_distance(a.StartPoint, c), target, delta=EXACT)

    def testFivePercentSolves(self):
        """The B2 edit: +5 % (outside the trial's first trust radius)."""
        self._check_solved(1.05)

    def testEitherSideOfTheTrustRadius(self):
        """+2 % stays inside the trial's first step (solved before the change, the whole
        Coincident called redundant: unchanged), +3 % does not: both solve."""
        self._check_solved(1.02, redundant=(3,), partial=())
        self._check_solved(1.03)

    def testTurnedFigureSolves(self):
        """B at 1 deg: both rows of the Coincident enter the dependent group."""
        self._check_solved(1.05, 1.0)

    def testAxisFigureStillSolves(self):
        """B along +x, or 1e-3 deg off it: solved before the change too, same reports."""
        self._check_solved(1.05, 0.0)
        self._check_solved(1.05, 1e-3)

    def testSmallEditKeepsItsReport(self):
        """x1.01 solved before the change, the whole Coincident called redundant: unchanged
        (the first trial settles its group, so the second never runs)."""
        self._check_solved(1.01, redundant=(3,), partial=())

    def testBlockDiagnosisSolves(self):
        """With 60 more lines (over 200 parameters) the diagnosis goes by blocks."""
        self._check_solved(1.05, others=60)

    def testRealConflictStays(self):
        """Two distances from A.start to line C, at different values: a real conflict, and only
        the two distances are in it."""
        sk, _ = self._t2(1.05, extra=1.10)
        self.assertNotEqual(sk.solve(), 0)
        self.assertEqual(list(sk.ConflictingConstraints), [4, 5])

    # FreeCAD-CH (ops#1455 B2): a Coincident called fully redundant whose freed point then misses
    # the 1e-7 bar. Designed case T3 (notes/sketcher-b2-break-causes-1455.md): S0 holds two
    # circles at the origin, radius 32 and 30; S1 draws the annular sector between them (both as
    # external geometry) whose outer chord is 2, with its mid-line and mid-arc. Changing the outer
    # radius scales the sector: a solution exists for every radius.

    def _t3(self, rot=0.0, rout=32.0, rin=30.0, w=2.0, arc_radius=None):
        """T3 turned `rot` degrees about the origin; `arc_radius` adds a Radius on arc 2."""
        C = Sketcher.Constraint
        s0 = self.doc.addObject("Sketcher::SketchObject", "S0")
        s0.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), rout))
        s0.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), rin))
        s0.addConstraint(
            [
                C("Coincident", 0, 3, -1, 1),
                C("Coincident", 1, 3, -1, 1),
                C("Radius", 0, rout),
                C("Radius", 1, rin),
            ]
        )
        self.doc.recompute()
        sk = self.doc.addObject("Sketcher::SketchObject", "S1")
        r = math.radians(rot)
        th = 2 * math.asin(w / (2 * rout))
        rm = (rin + rout) / 2
        u, v = _unit(rot + math.degrees(th)), _unit(rot)
        o = V(0, 0, 0)
        sk.addGeometry(Part.LineSegment(u * rin, u * rout))  # 0
        sk.addGeometry(Part.LineSegment(v * rin, v * rout))  # 1
        sk.addGeometry(Part.ArcOfCircle(Part.Circle(o, V(0, 0, 1), rout), r, r + th))  # 2
        sk.addGeometry(Part.ArcOfCircle(Part.Circle(o, V(0, 0, 1), rm), r, r + th))  # 3
        sk.addGeometry(Part.LineSegment(o, u * rin))  # 4
        sk.addGeometry(Part.LineSegment(o, v * rin))  # 5
        sk.addGeometry(Part.LineSegment(u * rm, v * rm))  # 6
        sk.addExternal(s0.Name, "Edge1")
        sk.addExternal(s0.Name, "Edge2")
        constraints = [
            C("Coincident", 4, 1, -3, 3),
            C("PointOnObject", 4, 2, -4),
            C("Coincident", 5, 1, 4, 1),
            C("PointOnObject", 5, 2, -4),
            C("Coincident", 0, 1, 4, 2),
            C("Parallel", 0, 4),
            C("PointOnObject", 0, 2, -3),
            C("Coincident", 1, 1, 5, 2),
            C("PointOnObject", 1, 2, -3),
            C("Parallel", 1, 5),
            C("Coincident", 2, 3, 5, 1),
            C("Coincident", 2, 1, 1, 2),
            C("Coincident", 2, 2, 0, 2),
            C("Horizontal", 5) if rot == 0 else C("Angle", 5, r),
            C("Coincident", 3, 3, 4, 1),
            C("Symmetric", 0, 1, 0, 2, 6, 1),
            C("PointOnObject", 6, 2, 1),
            C("Symmetric", 1, 1, 1, 2, 6, 2),
            C("Coincident", 3, 1, 6, 2),
            C("Coincident", 3, 2, 6, 1),
            C("Distance", 0, 2, 1, 2, w),
        ]
        if arc_radius is not None:
            constraints.append(C("Radius", 2, arc_radius))
        sk.addConstraint(constraints)
        self.doc.recompute()
        return s0, sk

    def _t3_edit(self, s0, rout):
        s0.setDatum(2, App.Units.Quantity("%.9g mm" % rout))
        self.doc.recompute()

    def _check_t3(self, sk, rout, w=2.0):
        """The sector at the outer radius `rout`: corners on the circle, chord `w`, arc 2 on them."""
        g = sk.Geometry
        e0, e1 = g[0].EndPoint, g[1].EndPoint
        self.assertAlmostEqual(e0.Length, rout, delta=EXACT)
        self.assertAlmostEqual(e1.Length, rout, delta=EXACT)
        self.assertAlmostEqual((e0 - e1).Length, w, delta=EXACT)
        self.assertAlmostEqual(g[2].Radius, rout, delta=EXACT)
        self.assertLess((g[2].EndPoint - e0).Length, EXACT)
        self.assertLess((g[2].StartPoint - e1).Length, EXACT)

    def _check_t3_solves(self, rout, rot=0.0):
        """Read after the recompute (the retry's redundancy lists are not pinned: skeptic 3)."""
        s0, sk = self._t3(rot)
        self._t3_edit(s0, rout)
        what = "T3 at %g, turned %g deg" % (rout, rot)
        self.assertNotIn("Warning", sk.State, what)
        self.assertNotIn("Invalid", sk.State, what)
        self.assertEqual(list(sk.ConflictingConstraints), [], what)
        self._check_t3(sk, rout)
        return sk

    def testB2SmallRadiusChangeSolves(self):
        """The B2 edit: outer radius 32 to 32.032 (Warning, conflicting [7, 9] before the fix)."""
        sk = self._check_t3_solves(32.032)
        # a drag right after the retry, before any other solve, keeps the solution (DoF 0); so
        # does a second solve
        sk.moveGeometry(6, 1, V(0.1, 0.1, 0), True)
        self._check_t3(sk, 32.032)
        self.assertEqual(sk.solve(), 0)
        self._check_t3(sk, 32.032)

    def testB2BandSolves(self):
        """The rest of the band that broke (0.0032 to 0.11), and the figure turned 90 deg."""
        for rout in (32.0032, 32.09, 32.11):
            self._check_t3_solves(rout)
        self._check_t3_solves(32.032, rot=90.0)

    def testB2GuardsKeepSolving(self):
        """Solved before the fix: the base (Coincident 13 and PointOnObject 17 redundant), a
        change of 0.2 and the figure turned 86.5 deg (both on the trial's 1e-5 threshold: only
        "solves" is pinned)."""
        s0, sk = self._t3()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.RedundantConstraints), [13, 17])
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self._check_t3(sk, 32.0)
        self._check_t3_solves(32.2)
        self._check_t3_solves(32.032, rot=86.5)

    def testB2RejectedRetryChangesNothing(self):
        """The chord dimensioned twice, 1e-6 apart: DoF 0 and no conflict, but the repeat misses
        the 1e-7 bar, so the retry runs and must be rejected. The second chord is left out with a
        Warning, as before the fix; its report is the first diagnosis's."""
        s0, sk = self._t3()
        sk.addConstraint(Sketcher.Constraint("Distance", 0, 2, 1, 2, 2.0 + 1e-6))
        self.doc.recompute()
        self.assertIn("Warning", sk.State)
        self.assertEqual(sk.solve(), -2)
        self.assertEqual(sk.DoF, 0)
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self.assertEqual(list(sk.RedundantConstraints), [13, 17, 22])
        self.assertEqual(list(sk.PartiallyRedundantConstraints), [])
        self._check_t3(sk, 32.0)

    def _t3_grown(self, sk, s0, d):
        """Both circles of T3 grown by `d` in one step; solved on the drawn side, every constraint
        kept: the corners, the chord, the inner ends, and both arcs sweeping the sector."""
        s0.setDatum(2, App.Units.Quantity("%.9g mm" % (32.0 + d)))
        s0.setDatum(3, App.Units.Quantity("%.9g mm" % (30.0 + d)))
        self.doc.recompute()
        self.assertNotIn("Warning", sk.State)
        self.assertNotIn("Invalid", sk.State)
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self._check_t3(sk, 32.0 + d)
        g = sk.Geometry
        self.assertAlmostEqual(g[0].StartPoint.Length, 30.0 + d, delta=EXACT)
        self.assertAlmostEqual(g[1].StartPoint.Length, 30.0 + d, delta=EXACT)
        self.assertGreater(g[0].EndPoint.y, 0)
        self.assertGreater(g[1].EndPoint.x, 0)
        self.assertAlmostEqual(g[1].EndPoint.y, 0, delta=EXACT)
        sweep = 2 * math.asin(2.0 / (2 * (32.0 + d)))
        for arc in (g[2], g[3]):
            self.assertAlmostEqual(arc.LastParameter - arc.FirstParameter, sweep, delta=EXACT)

    def testB2FailedFirstSolveIsRetried(self):
        """Both circles grow in one step: with both equations of Coincident 13 left out its gap is
        over 1e-5 and the first solve fails. Red before (Warning, nothing moved) at 1.2, 1.25,
        1.45, 1.5 and 3.9 on Windows; which sizes fail follows the solver's path, so a grid."""
        for d in (0.5, 1.2, 1.25, 1.45, 1.5, 2.5, 3.9, 5.0):
            with self.subTest(d=d):
                s0, sk = self._t3()
                self._t3_grown(sk, s0, d)
                self.assertEqual(sk.solve(), 0)
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(s0.Name)

    def testB2FailedFirstSolveKeepsTheRestOnItsSide(self):
        """The same retry beside a free triangle, one side of it changed just before: the triangle
        keeps its sizes and its apex stays above its base."""
        for d in (1.2, 1.45, 3.9):
            with self.subTest(d=d):
                s0, sk = self._t3()
                o, p, q = V(200, 0, 0), V(210, 0, 0), V(204, 9, 0)
                a, b, c = (
                    sk.addGeometry(Part.LineSegment(m, n)) for m, n in ((o, p), (p, q), (q, o))
                )
                sk.addConstraint(
                    [
                        Sketcher.Constraint("Coincident", a, 2, b, 1),
                        Sketcher.Constraint("Coincident", b, 2, c, 1),
                        Sketcher.Constraint("Coincident", c, 2, a, 1),
                        Sketcher.Constraint("Horizontal", a),
                        Sketcher.Constraint("Distance", a, 1, a, 2, 10.0),
                        Sketcher.Constraint("Distance", c, 1, c, 2, (q - o).Length),
                    ]
                )
                side = sk.addConstraint(Sketcher.Constraint("Distance", b, 1, b, 2, (q - p).Length))
                self.doc.recompute()
                sk.setDatum(side, 18.0)
                self._t3_grown(sk, s0, d)
                self.assertAlmostEqual(sk.Geometry[b].length(), 18.0, delta=EXACT)
                self.assertAlmostEqual(sk.Geometry[a].length(), 10.0, delta=EXACT)
                self.assertGreater(sk.Geometry[b].EndPoint.y, sk.Geometry[a].EndPoint.y + 1.0)
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(s0.Name)

    def testB2FailedFirstSolveNeverFlipsSilently(self):
        """A box hung on T3's outer corner jumps in the same solve as the circles. The solver can
        then land on the mirrored sector, both arcs the long way round, which meets every
        constraint: such a retry is refused. Each size ends on the drawn side, or with a Warning
        and the sector as drawn."""
        w0, h0, w1, h1 = 10.005, 26.158, 35.579, 88.435
        for d in (1.8, 1.9, 2.3, 2.4, 2.5, 2.6, 2.8, 3.0, 3.2):
            with self.subTest(d=d):
                s0, sk = self._t3()
                o = sk.Geometry[0].EndPoint
                p = [o, o + V(w0, 0, 0), o + V(w0, h0, 0), o + V(0, h0, 0)]
                g = [sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4])) for i in range(4)]
                sk.addConstraint(
                    [Sketcher.Constraint("Coincident", g[i], 2, g[(i + 1) % 4], 1) for i in range(4)]
                    + [
                        Sketcher.Constraint("Horizontal", g[0]),
                        Sketcher.Constraint("Horizontal", g[2]),
                        Sketcher.Constraint("Vertical", g[1]),
                        Sketcher.Constraint("Vertical", g[3]),
                        Sketcher.Constraint("Coincident", g[0], 1, 0, 2),
                    ]
                )
                wide = sk.addConstraint(Sketcher.Constraint("Distance", g[0], 1, g[0], 2, w0))
                high = sk.addConstraint(Sketcher.Constraint("Distance", g[1], 1, g[1], 2, h0))
                sizes = self.doc.addObject("App::VarSet", "Sizes")
                for name, value in (("wide", w0), ("high", h0)):
                    sizes.addProperty("App::PropertyLength", name)
                    setattr(sizes, name, value)
                sk.setExpression("Constraints[%d]" % wide, "Sizes.wide")
                sk.setExpression("Constraints[%d]" % high, "Sizes.high")
                self.doc.recompute()
                self.assertNotIn("Warning", sk.State)
                sizes.wide, sizes.high = w1, h1
                s0.setDatum(2, App.Units.Quantity("%.9g mm" % (32.0 + d)))
                s0.setDatum(3, App.Units.Quantity("%.9g mm" % (30.0 + d)))
                self.doc.recompute()
                geo = sk.Geometry
                self.assertGreater(geo[0].EndPoint.y, 0)
                for arc in (geo[2], geo[3]):
                    self.assertLess(arc.LastParameter - arc.FirstParameter, 0.1)
                if "Warning" not in sk.State:
                    self._check_t3(sk, 32.0 + d)
                for name in (sk.Name, sizes.Name, s0.Name):
                    self.doc.removeObject(name)

    def testB2FailedFirstSolveThatHasNoSolution(self):
        """Lengths no triangle has (10, 9 and 30) beside T3: the retry fails too, and the sketch
        is solved around with a Warning as before; the sector stays right."""
        s0, sk = self._t3()
        o, p, q = V(200, 0, 0), V(210, 0, 0), V(203, 8, 0)
        a, b, c = (sk.addGeometry(Part.LineSegment(m, n)) for m, n in ((o, p), (p, q), (q, o)))
        sk.addConstraint(
            [
                Sketcher.Constraint("Coincident", a, 2, b, 1),
                Sketcher.Constraint("Coincident", b, 2, c, 1),
                Sketcher.Constraint("Coincident", c, 2, a, 1),
                Sketcher.Constraint("Distance", a, 1, a, 2, 10.0),
                Sketcher.Constraint("Distance", c, 1, c, 2, 9.0),
                Sketcher.Constraint("Distance", b, 1, b, 2, 30.0),
            ]
        )
        self.doc.recompute()
        self.assertIn("Warning", sk.State)
        self.assertNotEqual(sk.solve(), 0)
        self._check_t3(sk, 32.0)

    def _t3_with_angle_cycle(self, eps):
        """T3 and, apart from it, three lines of 10 from (0, -50) at 0, 30 and 90 deg whose angles
        disagree by `eps` deg (ops#656's cycle): Horizontal, 30, 60 + eps, Perpendicular."""
        s0, sk = self._t3()
        o = V(0, -50, 0)
        a, b, c = (sk.addGeometry(Part.LineSegment(o, o + _unit(d) * 10)) for d in (0, 30, 90))
        sk.addConstraint(
            [
                Sketcher.Constraint("Horizontal", a),
                Sketcher.Constraint("Angle", a, 1, b, 1, math.radians(30)),
                Sketcher.Constraint("Angle", b, 1, c, 1, math.radians(60 + eps)),
                Sketcher.Constraint("Perpendicular", a, c),
            ]
        )
        self.doc.recompute()
        self.assertNotIn("Warning", sk.State)
        return s0, sk, (a, b, c)

    def testB2RetryWithAnAngleMetByShrinking(self):
        """The retry's solve meets the cycle's Perpendicular by shrinking a line: the angle is
        left out and holds within 1e-7 rad (the cycle is 1.7e-8 and 5.2e-8 off). Solved with no
        warning, the sector at the new radius and every line its length. Before the fix: Warning,
        the sector at the old radius and a line under 0.04."""
        for eps, rout in ((1e-6, 32.032), (1e-6, 32.09), (3e-6, 32.0032), (3e-6, 32.032), (3e-6, 32.09)):
            with self.subTest(eps=eps, rout=rout):
                s0, sk, lines = self._t3_with_angle_cycle(eps)
                self._t3_edit(s0, rout)
                self.assertNotIn("Warning", sk.State)
                self.assertEqual(list(sk.ConflictingConstraints), [])
                self._check_t3(sk, rout)
                for line in lines:
                    self.assertAlmostEqual(sk.Geometry[line].length(), 10.0, delta=1e-5)
                a, c = sk.Geometry[lines[0]], sk.Geometry[lines[2]]
                turned = (a.EndPoint - a.StartPoint).getAngle(c.EndPoint - c.StartPoint)
                self.assertAlmostEqual(turned, math.pi / 2, delta=EXACT)
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(s0.Name)

    def testB2DisagreeingRepeatRefused(self):
        """A Radius on arc 2 at the circle's radius + 1e-6 repeats the circle through the
        two-equation Coincident and disagrees: refused by the diagnosis, as before the fix. A
        conflict is found either way, so the retry is never reached (it is asked only at -2, with
        no conflict). Which code names it differs by platform: -4 on Windows (DoF below 0), -3 on
        macOS (not below 0); both take the same path. At -4 every constraint of the sector but the
        two Parallels, Horizontal(5) and the chord is in conflict. The sketch goes on with a
        Warning, drawn as it was."""
        s0, sk = self._t3(arc_radius=32.0 + 1e-6)
        drawn = self._points(sk)
        code = sk.solve()
        self.assertIn(code, (-3, -4))
        conflicting = list(sk.ConflictingConstraints)
        self.assertNotEqual(conflicting, [])
        if code == -4:
            self.assertEqual(
                conflicting,
                [1, 2, 3, 4, 5, 7, 8, 9, 11, 12, 13, 15, 16, 17, 18, 19, 20, 22],
            )
        self.doc.recompute()
        self.assertIn("Warning", sk.State)
        self.assertNotIn("Invalid", sk.State)
        # nothing moves by more than the disagreement (1e-6) could ask for
        for before, after in zip(drawn, self._points(sk), strict=True):
            self.assertLess((after - before).Length, 1e-5)

    def _points(self, sk):
        """The start and end of every line and arc of the sketch."""
        return [
            point
            for g in sk.Geometry
            if hasattr(g, "StartPoint")
            for point in (g.StartPoint, g.EndPoint)
        ]
