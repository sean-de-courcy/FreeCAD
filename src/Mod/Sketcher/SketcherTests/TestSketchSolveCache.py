# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1471 item 3): a fully constrained sketch gives back its base's bits after an edit
# and its undo (notes/sketch-solve-cache-1471.md). Without the solve cache, a DoF 0 solve keeps the
# geometry wherever it is within the solver's bar, so the undo lands 1e-11..1e-14 off the base
# (on a fillet tangent to a hole that flipped the topology, ops#1471). Designed geometry only:
# - Triangle: three lines, A = Vars.w (an expression), B 30, C 35; the apex above A.
# - Arc: a line A = Vars.w, an arc r 12 tangent at its end, a line C 35 back to the root.
# Each records the raw bits of every coordinate and of the Shape's vertexes. The danger cases are
# the ones where the cache must not answer: the user moved the geometry (a drag, or a solve at
# DoF 1) before the same constraints came back.

import math
import os
import struct
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector


def bits(x):
    return struct.pack("<d", x)


def buildTriangle(doc, reference=False, repeat=False):
    """A = Vars.w, B 30, C 35 (named cd), drawn about 1 off the solution, apex above A."""
    vars_ = doc.addObject("App::VarSet", "Vars")
    vars_.addProperty("App::PropertyLength", "w")
    vars_.w = 40
    sk = doc.addObject("Sketcher::SketchObject", "Sketch")
    p0, p1, p2 = V(0, 0, 0), V(40.8, 0.6, 0), V(23.2, 26.1, 0)
    a = sk.addGeometry(Part.LineSegment(p0, p1))
    b = sk.addGeometry(Part.LineSegment(p1, p2))
    c = sk.addGeometry(Part.LineSegment(p2, p0))
    sk.addConstraint(Sketcher.Constraint("Coincident", a, 1, -1, 1))
    sk.addConstraint(Sketcher.Constraint("Horizontal", a))
    sk.addConstraint(Sketcher.Constraint("Coincident", a, 2, b, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", b, 2, c, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", c, 2, a, 1))
    sk.renameConstraint(sk.addConstraint(Sketcher.Constraint("Distance", a, 40.0)), "wd")
    sk.addConstraint(Sketcher.Constraint("Distance", b, 30.0))
    sk.renameConstraint(sk.addConstraint(Sketcher.Constraint("Distance", c, 35.0)), "cd")
    if reference:
        # the apex's height, a reference dimension: its value is the solve's output
        i = sk.addConstraint(Sketcher.Constraint("DistanceY", -1, 1, b, 2, 25.0))
        sk.setDriving(i, False)
        sk.renameConstraint(i, "ref")
    if repeat:
        # A's start on the X axis, which its coincidence with the root already imposes: a
        # repeated constraint that agrees (ops#656), as converted sketches often hold
        sk.addConstraint(Sketcher.Constraint("PointOnObject", a, 1, -1))
    sk.setExpression("Constraints.wd", "Vars.w")
    return vars_, sk


def buildArc(doc):
    """A = Vars.w, an arc r 12 tangent at A's end, C 35 from the arc's end back to the root."""
    vars_ = doc.addObject("App::VarSet", "Vars")
    vars_.addProperty("App::PropertyLength", "w")
    vars_.w = 40
    sk = doc.addObject("Sketcher::SketchObject", "Sketch")
    th = math.radians(147.0)
    a = sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(40.7, 0.4, 0)))
    r = sk.addGeometry(
        Part.ArcOfCircle(Part.Circle(V(40.5, 12.6, 0), V(0, 0, 1), 12.3), math.radians(-90), th)
    )
    end = V(40.5 + 12.3 * math.cos(th), 12.6 + 12.3 * math.sin(th), 0)
    c = sk.addGeometry(Part.LineSegment(end, V(0.3, -0.2, 0)))
    sk.addConstraint(Sketcher.Constraint("Coincident", a, 1, -1, 1))
    sk.addConstraint(Sketcher.Constraint("Horizontal", a))
    sk.addConstraint(Sketcher.Constraint("Tangent", a, 2, r, 1))
    sk.addConstraint(Sketcher.Constraint("Radius", r, 12.0))
    sk.addConstraint(Sketcher.Constraint("Coincident", r, 2, c, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", c, 2, a, 1))
    sk.renameConstraint(sk.addConstraint(Sketcher.Constraint("Distance", a, 40.0)), "wd")
    sk.renameConstraint(sk.addConstraint(Sketcher.Constraint("Distance", c, 35.0)), "cd")
    sk.setExpression("Constraints.wd", "Vars.w")
    return vars_, sk


def record(sk):
    """Every coordinate of the geometry, the Shape's vertexes, the reference values."""
    values = []
    for g in sk.Geometry:
        if isinstance(g, Part.ArcOfCircle):
            values += [g.Center.x, g.Center.y, g.Radius, g.FirstParameter, g.LastParameter]
        else:
            values += [g.StartPoint.x, g.StartPoint.y, g.EndPoint.x, g.EndPoint.y]
    for p in sorted((v.X, v.Y) for v in sk.Shape.Vertexes):
        values += list(p)
    values += [c.Value for c in sk.Constraints if not c.Driving]
    return values


def apexY(sk):
    return sk.Geometry[1].EndPoint.y


class TestSketchSolveCache(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SolveCache")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def assertBits(self, base, got, what):
        differing = [i for i, (x, y) in enumerate(zip(base, got)) if bits(x) != bits(y)]
        worst = max((abs(base[i] - got[i]) for i in differing), default=0.0)
        self.assertEqual(len(base), len(got), what)
        self.assertEqual(differing, [], "%s: %d values moved, up to %.3g" % (what, len(differing), worst))

    def base(self, sk):
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertTrue(sk.FullyConstrained)
        self.doc.recompute()
        return record(sk)

    def editsAndUndos(self, vars_, sk, base):
        for w in (42, 40.4, 38.8):
            vars_.w = w
            self.doc.recompute()
            vars_.w = 40
            self.doc.recompute()
            self.assertBits(base, record(sk), "w %s and back" % w)
        sk.touch()
        self.doc.recompute()
        self.assertBits(base, record(sk), "touched")

    def testTriangleEditAndUndo(self):
        vars_, sk = buildTriangle(self.doc)
        base = self.base(sk)
        self.editsAndUndos(vars_, sk, base)
        self.assertGreater(apexY(sk), 1)

    def testRepeatedConstraintEditAndUndo(self):
        vars_, sk = buildTriangle(self.doc, repeat=True)
        base = self.base(sk)
        self.assertTrue(sk.RedundantConstraints)
        self.editsAndUndos(vars_, sk, base)

    def testArcCornerEditAndUndo(self):
        vars_, sk = buildArc(self.doc)
        self.editsAndUndos(vars_, sk, self.base(sk))

    def testReferenceDimension(self):
        vars_, sk = buildTriangle(self.doc, reference=True)
        base = self.base(sk)
        self.assertAlmostEqual(sk.getDatum("ref").Value, apexY(sk), places=9)
        self.editsAndUndos(vars_, sk, base)

    def testBranchKept(self):
        # C 36 and back is an edit too: the base's bits, and the apex stays above A
        vars_, sk = buildTriangle(self.doc)
        base = self.base(sk)
        sk.setDatum("cd", App.Units.Quantity("36 mm"))
        self.doc.recompute()
        sk.setDatum("cd", App.Units.Quantity("35 mm"))
        self.doc.recompute()
        self.assertBits(base, record(sk), "C 36 and back")
        self.assertGreater(apexY(sk), 1)

    def testReopen(self):
        # the cache is in memory: a reopen solves from the file's bits, and two reopens agree;
        # the writer keeps 16 digits, so the file's bits are within an ulp of the saved ones
        vars_, sk = buildTriangle(self.doc)
        base = self.base(sk)
        path = os.path.join(tempfile.mkdtemp(), "SolveCache.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = None
        reopened = []
        for _ in range(2):
            doc = App.openDocument(path)
            s = doc.getObject("Sketch")
            s.touch()
            doc.recompute()
            reopened.append(record(s))
            App.closeDocument(doc.Name)
        self.doc = App.newDocument("SolveCache")
        self.assertBits(reopened[0], reopened[1], "reopen against reopen")
        for x, y in zip(base, reopened[0]):
            self.assertLessEqual(abs(x - y), math.ulp(x), "reopen against the base")

    def removeC(self, sk):
        index = [c.Name for c in sk.Constraints].index("cd")
        sk.delConstraint(index)
        self.doc.recompute()
        self.assertFalse(sk.FullyConstrained)

    def addC(self, sk):
        sk.renameConstraint(sk.addConstraint(Sketcher.Constraint("Distance", 2, 35.0)), "cd")
        self.doc.recompute()
        self.assertTrue(sk.FullyConstrained)

    def testDraggedBelowStaysBelow(self):
        # danger: without C the apex is dragged below A; C back gives the base's constraints, but
        # the geometry was moved, so the solve starts from where it is: the apex stays below
        vars_, sk = buildTriangle(self.doc)
        self.base(sk)
        self.removeC(sk)
        sk.moveGeometry(1, 2, V(20, -20, 0), False)
        self.doc.recompute()
        self.assertLess(apexY(sk), -1)
        self.addC(sk)
        self.assertLess(apexY(sk), -1)

    def testSolvedBelowStaysBelow(self):
        # danger: without C a DistanceY takes the apex below A (a solve at DoF 0 on other
        # constraints), it is removed (DoF 1), and C comes back: the apex stays below
        vars_, sk = buildTriangle(self.doc)
        self.base(sk)
        self.removeC(sk)
        i = sk.addConstraint(Sketcher.Constraint("DistanceY", -1, 1, 1, 2, -20.0))
        self.doc.recompute()
        self.assertLess(apexY(sk), -1)
        sk.delConstraint(i)
        self.doc.recompute()
        self.addC(sk)
        self.assertLess(apexY(sk), -1)

    def testSwappedBelowStaysBelow(self):
        # danger, with no write between the swaps (a script): C swapped for a DistanceY that takes
        # the apex below A (a solve at DoF 0 on other constraints), then the base's constraints
        # back in one assignment: the apex stays below (review r1 finding 1)
        vars_, sk = buildTriangle(self.doc)
        self.base(sk)
        original = sk.Constraints
        below = Sketcher.Constraint("DistanceY", -1, 1, 1, 2, -20.0)
        sk.Constraints = [c for c in original if c.Name != "cd"] + [below]
        self.doc.recompute()
        self.assertTrue(sk.FullyConstrained)
        self.assertLess(apexY(sk), -1)
        sk.Constraints = original
        self.doc.recompute()
        self.assertTrue(sk.FullyConstrained)
        self.assertLess(apexY(sk), -1)

    def testUnderConstrainedControl(self):
        # DoF 1: no cache; an edit and its undo still solve, wherever least motion puts them
        vars_, sk = buildTriangle(self.doc)
        self.base(sk)
        self.removeC(sk)
        for w in (42, 40):
            vars_.w = w
            self.doc.recompute()
            self.assertEqual(sk.solve(), 0)
            self.assertFalse(sk.FullyConstrained)
        self.assertAlmostEqual(sk.Geometry[0].EndPoint.x, 40, places=9)
