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
