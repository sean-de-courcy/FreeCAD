# SPDX-License-Identifier: LGPL-2.1-or-later
# ops#1455, rule G's part 4 (notes/sketcher-trim-edit-1455.md): a sketch fillet or chamfer that does not keep the
# corner's stubs keeps the corner as a point on both curves, with everything that sat on it (Onshape's visualSharp,
# oracle row T8), so later edits move the filleted outline as they moved the sharp one.
# Designed geometry only; the expected results are computed from the drawing, never from a solver run.

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-6


def _ls(x1, y1, x2, y2):
    return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))


def _arc(x, y, r, a, b):
    return Part.ArcOfCircle(Part.Circle(V(x, y, 0), V(0, 0, 1), r), math.radians(a), math.radians(b))


class TestSketchFilletCornerPoint(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("FilletCorner")
        self.Doc.UndoMode = 1
        self.sk = self.Doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.Doc.Name)

    # -- helpers

    def _add(self, *geos):
        return [self.sk.addGeometry(g) for g in geos]

    def _named(self, **cons):
        for name, c in cons.items():
            self.sk.renameConstraint(self.sk.addConstraint(c), name)

    def _index(self, name):
        found = [i for i, c in enumerate(self.sk.Constraints) if c.Name == name]
        self.assertEqual(len(found), 1, "constraint {} is gone".format(name))
        return found[0]

    def _names(self):
        return {c.Name for c in self.sk.Constraints if c.Name}

    def _healthy(self, dof=None):
        self.Doc.recompute()
        self.assertEqual(self.sk.solve(), 0)
        self.assertEqual(list(self.sk.RedundantConstraints), [])
        self.assertEqual(list(self.sk.ConflictingConstraints), [])
        self.assertEqual(list(self.sk.MalformedConstraints), [])
        if dof is not None:
            self.assertEqual(self.sk.DoF, dof)

    def _set(self, name, value, unit="mm"):
        self.sk.setDatum(self._index(name), App.Units.Quantity("{!r} {}".format(value, unit)))
        self._healthy()

    def _fillet(self, a, b, pa, pb, r, name=None, chamfer=False):
        """The unticked "keep corner": fillet(..., trim, createCorner=False, chamfer). Gives the arc's index."""
        self._healthy()
        arc = len(self.sk.Geometry)
        self.sk.fillet(a, b, V(*pa, 0), V(*pb, 0), r, True, False, chamfer)
        if name:
            self._named(**{name: C("Radius", arc, r)})
        self._healthy()
        return arc

    def _points(self):
        return [i for i, g in enumerate(self.sk.Geometry) if isinstance(g, Part.Point)]

    def _corner(self):
        points = self._points()
        self.assertEqual(len(points), 1, "one corner point expected")
        self.assertTrue(self.sk.getConstruction(points[0]))
        return points[0]

    def _at(self, point, x, y):
        g = self.sk.Geometry[point]
        self.assertLess(math.hypot(g.X - x, g.Y - y), TOL, "({}, {}) is not ({}, {})".format(g.X, g.Y, x, y))

    def _ends(self, geo, *want):
        g = self.sk.Geometry[geo]
        for got, w in zip((g.StartPoint, g.EndPoint), want):
            self.assertLess((got - V(w[0], w[1], 0)).Length, TOL, "{} is not {}".format(got, w))

    def _touch(self, corner, to, other, r):
        """Where a fillet of radius r at `corner` between the lines to `to` and to `other` leaves the first line."""
        p, a, b = (V(*q, 0) for q in (corner, to, other))
        u = (a - p).normalize()
        t = r / math.tan(u.getAngle(b - p) / 2)
        return p + u * t

    # T8's sketch: La (0,0)-(40,0) with its length, Lb (0,0)-(0,30), Lc (40,0)-(0,30); both on the origin.
    def _t8(self, length=None):
        self._add(_ls(0, 0, 40, 0), _ls(0, 0, 0, 30), _ls(40, 0, 0, 30))
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Coincident", 1, 1, 0, 1), C("Horizontal", 0), C("Vertical", 1)])
        self.sk.addConstraint([C("Coincident", 0, 2, 2, 1), C("Coincident", 1, 2, 2, 2)])
        self._named(A=length or C("Distance", 0, 40.0), B=C("DistanceY", -1, 1, 2, 2, 30.0))
        self._healthy(0)

    def _t8Is(self, A, B, r1, r2=None):
        """The outline with the corners (0,0), (A,0), (0,B): r1 at (A,0), r2 at (0,0)."""
        o, a, b = (0, 0), (A, 0), (0, B)
        ta, tc = self._touch(a, o, b, r1), self._touch(a, b, o, r1)
        sa = self._touch(o, a, b, r2) if r2 else V(0, 0, 0)
        sb = self._touch(o, b, a, r2) if r2 else V(0, 0, 0)
        self._ends(0, sa, ta)
        self._ends(1, sb, b)
        self._ends(2, tc, b)
        arc = self.sk.Geometry[self.arc1]
        self.assertLess((arc.Center - V(ta.x, r1, 0)).Length, TOL)

    # -- the oracle's row

    def _t8Edits(self, length):
        self._t8(length)
        self.arc1 = self._fillet(0, 2, (30, 0), (24, 12), 4.0, "r1")
        self._healthy(0)
        self._at(self._corner(), 40, 0)
        self._t8Is(40, 30, 4)
        self._fillet(0, 1, (10, 0), (0, 10), 3.0, "r2")
        self._healthy(0)
        self._t8Is(40, 30, 4, 3)
        for name, value, want in (("A", 50, (50, 30, 4, 3)), ("A", 40, (40, 30, 4, 3)), ("r1", 8, (40, 30, 8, 3)),
                                  ("r1", 4, (40, 30, 4, 3)), ("B", 36, (40, 36, 4, 3)), ("B", 30, (40, 30, 4, 3))):
            self._set(name, value)
            self._t8Is(*want)
        # Onshape's own numbers for A = 50 (ops#1455 comment 8100797972)
        self._set("A", 50)
        self.assertAlmostEqual(self.sk.Geometry[0].EndPoint.x, 35.558731, delta=2e-6)

    def testOnshapeT8LineLength(self):
        self._t8Edits(C("Distance", 0, 40.0))

    def testOnshapeT8EndToEnd(self):
        self._t8Edits(C("DistanceX", 0, 1, 0, 2, 40.0))

    # -- what may sit on a corner

    # an L with its corner at (40, 0): line 0 along x from the origin, line 1 up to (40, 30)
    def _ell(self, *more):
        self._add(_ls(0, 0, 40, 0), _ls(40, 0, 40, 30), *more)
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Coincident", 0, 2, 1, 1), C("Horizontal", 0), C("Vertical", 1)])

    def _filletEll(self, r=4.0, **kw):
        return self._fillet(0, 1, (30, 0), (40, 10), r, "r", **kw)

    # nothing on the corner: no point is left, as Trim leaves none
    def testBareCornerLeavesNoPoint(self):
        self._ell()
        self._filletEll()
        self.assertEqual(self._points(), [])
        self._healthy(2)

    # dimensions on either line's end, one of them to other geometry
    def testDimensionsOnBothEnds(self):
        self._ell(Part.Point(V(60, 20, 0)))
        self.sk.addConstraint(C("Block", 2))
        self._named(x=C("DistanceX", 0, 2, 2, 1, 20.0), h=C("DistanceY", 1, 1, 1, 2, 30.0))
        self._filletEll()
        self._healthy(0)
        self._set("x", 15)
        self._ends(0, (0, 0), (41, 0))
        self._ends(1, (45, 4), (45, 30))
        self._set("h", 25)
        self._ends(1, (45, 4), (45, 25))

    # a circle centred on the corner takes the corner's place: no second point
    def testCentreOnTheCorner(self):
        self._ell(Part.Circle(V(40, 0, 0), V(0, 0, 1), 2))
        self.sk.addConstraint([C("Coincident", 2, 3, 0, 2), C("Radius", 2, 2.0)])
        self._named(w=C("DistanceX", 0, 1, 0, 2, 40.0), h=C("DistanceY", 1, 1, 1, 2, 30.0))
        self._filletEll()
        self.assertEqual(self._points(), [])
        self._healthy(0)
        self._set("w", 50)
        self.assertLess((self.sk.Geometry[2].Center - V(50, 0, 0)).Length, TOL)
        self._ends(0, (0, 0), (46, 0))
        self._ends(1, (50, 4), (50, 30))

    # a dimension on the circle's centre, and the circle joined to the other line's end
    def testCentreJoinedToTheOtherLine(self):
        self._ell(Part.Circle(V(40, 0, 0), V(0, 0, 1), 2))
        self.sk.addConstraint([C("Coincident", 2, 3, 1, 1), C("Radius", 2, 2.0)])
        self._named(w=C("DistanceX", -1, 1, 2, 3, 40.0), h=C("DistanceY", 1, 1, 1, 2, 30.0))
        self._filletEll()
        self.assertEqual(self._points(), [])
        self._healthy(0)
        self._set("w", 50)
        self._ends(0, (0, 0), (46, 0))
        self._ends(1, (50, 4), (50, 30))

    # a third line ending on the corner stays there
    def testThirdLineOnTheCorner(self):
        self._ell(_ls(40, 0, 60, -20))
        self.sk.addConstraint(C("Coincident", 2, 1, 1, 1))
        self._named(w=C("DistanceX", 0, 1, 0, 2, 40.0), h=C("DistanceY", 1, 1, 1, 2, 30.0),
                    ex=C("DistanceX", -1, 1, 2, 2, 60.0), ey=C("DistanceY", 2, 2, -1, 1, 20.0))
        self._filletEll()
        self._healthy(0)
        self._set("w", 45)
        self._ends(2, (45, 0), (60, -20))
        self._ends(1, (45, 4), (45, 30))

    # a corner on a fixed line of the sketch
    def testCornerOnACurve(self):
        self._ell(_ls(20, -20, 60, 20))
        self.sk.addConstraint([C("Block", 2), C("PointOnObject", 0, 2, 2)])
        self._named(h=C("DistanceY", 1, 1, 1, 2, 30.0))
        self._healthy(0)
        self._filletEll()
        self._healthy(0)
        self._at(self._corner(), 40, 0)

    # a mirrored corner: the point is the pair's half
    def testSymmetricCorner(self):
        self._ell(_ls(-40, 0, -50, 20))
        self.sk.addConstraint([C("Symmetric", 0, 2, 2, 1, -2), C("DistanceX", 2, 2, -1, 1, 50.0), C("DistanceY", -1, 1, 2, 2, 20.0)])
        self._named(w=C("DistanceX", 0, 1, 0, 2, 40.0), h=C("DistanceY", 1, 1, 1, 2, 30.0))
        self._filletEll()
        self._healthy(0)
        self._set("w", 45)
        self._ends(2, (-45, 0), (-50, 20))

    # a corner made square end to end (Perpendicular of the two ends) stays square
    def testPerpendicularEndToEnd(self):
        a = math.radians(30)
        ux, uy = math.cos(a), math.sin(a)
        x, y = 40 * ux, 40 * uy
        self._add(_ls(0, 0, x, y), _ls(x, y, x - 30 * uy, y + 30 * ux))
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Coincident", 0, 2, 1, 1)])
        self.sk.addConstraint(C("Perpendicular", 0, 1))
        self._named(l=C("Distance", 0, 40.0), m=C("Distance", 1, 30.0), a=C("Angle", 0, a))
        self._healthy(0)
        self._fillet(0, 1, (30 * ux, 30 * uy), (x - 10 * uy, y + 10 * ux), 4.0, "r")
        self._healthy(0)
        self._set("a", 50, "deg")
        b = math.radians(50)
        ux, uy = math.cos(b), math.sin(b)
        self._ends(0, (0, 0), (36 * ux, 36 * uy))
        self._ends(1, (40 * ux - 4 * uy, 40 * uy + 4 * ux), (40 * ux - 30 * uy, 40 * uy + 30 * ux))

    def testPerpendicularAtTheEnds(self):
        self._add(_ls(0, 0, 40, 0), _ls(40, 0, 40, 30))
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Horizontal", 0)])
        self.sk.addConstraint([C("Coincident", 0, 2, 1, 1), C("PerpendicularViaPoint", 0, 1, 0, 2)])
        self._named(w=C("DistanceX", 0, 1, 0, 2, 40.0), m=C("Distance", 1, 30.0))
        self._healthy(0)
        self._filletEll()
        self._healthy(0)
        self._set("w", 50)
        self._ends(0, (0, 0), (46, 0))
        self._ends(1, (50, 4), (50, 30))

    # a half disc whose line and arc are joined at one end by the constraint that makes them square there
    def testPerpendicularJoiningTheEnds(self):
        self._add(_ls(0, 0, 40, 0), _arc(20, 0, 20, 0, 180))
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Horizontal", 0), C("Coincident", 0, 1, 1, 2), C("Perpendicular", 0, 2, 1, 1)])
        self._named(w=C("Distance", 0, 40.0))
        self._healthy(0)
        a = math.radians(30)
        self._fillet(0, 1, (30, 0), (20 + 20 * math.cos(a), 20 * math.sin(a)), 4.0, "r")
        self._healthy(0)
        point = self._corner()
        for w in (40, 60, 30, 40):
            self._set("w", w)
            self._at(point, w, 0)
            x = w / 2 + math.sqrt((w / 2 - 4) ** 2 - 16)  # the fillet's centre: 4 over the line, 4 inside the arc
            self._ends(0, (0, 0), (x, 0))
            self.assertLess((self.sk.Geometry[1].Center - V(w / 2, 0, 0)).Length, TOL)

    # a line and an arc
    def testLineAndArcCorner(self):
        # the arc about (0, 0), radius 50, from (40, -30) up to (40, 30); the line from there to (0, 30)
        a = math.degrees(math.atan2(30, 40))
        self._add(_ls(0, 30, 40, 30), _arc(0, 0, 50, -a, a))
        self.sk.addConstraint([C("Coincident", 0, 2, 1, 2), C("Horizontal", 0), C("PointOnObject", 0, 1, -2), C("Coincident", 1, 3, -1, 1)])
        self._named(y=C("DistanceY", -1, 1, 0, 2, 30.0), R=C("Radius", 1, 50.0), s=C("DistanceY", 1, 1, -1, 1, 30.0))
        self._healthy(0)
        self._fillet(0, 1, (30, 30), (50, 0), 4.0, "r")
        self._healthy(0)
        point = self._corner()
        for y in (35, 25, 30):
            self._set("y", y)
            self._at(point, math.sqrt(2500 - y * y), y)
            # the fillet's centre: 4 under the line, 46 from the arc's centre
            arc = [g for g in self.sk.Geometry if isinstance(g, Part.ArcOfCircle) and abs(g.Radius - 4) < 1e-6][0]
            self.assertLess((arc.Center - V(math.sqrt(46**2 - (y - 4) ** 2), y - 4, 0)).Length, TOL)

    # an Equal of the shortened line has nothing to hold any more: it goes, and nothing moves
    def testEqualIsReleasedAndNothingMoves(self):
        self._ell(_ls(0, 50, 40, 50))
        self.sk.addConstraint([C("Equal", 0, 2), C("DistanceX", 2, 1, 2, 2, 40.0), C("DistanceX", -1, 1, 2, 1, 0.0), C("DistanceY", -1, 1, 2, 1, 50.0)])
        self._filletEll()
        self.assertNotIn("Equal", [c.Type for c in self.sk.Constraints])
        self._ends(0, (0, 0), (36, 0))
        self._ends(1, (40, 4))

    # a third line that goes on from the corner, smooth end to end with line 0: it stays in line with it
    def testThirdLineTangentEndToEnd(self):
        self._add(_ls(0, 0, 40, 0), _ls(40, 0, 40, 30), _ls(40, 0, 60, 0))
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Coincident", 0, 2, 1, 1), C("Perpendicular", 0, 1), C("Tangent", 0, 2, 2, 1)])
        self._named(w=C("Distance", 0, 40.0), h=C("Distance", 1, 30.0), e=C("Distance", 2, 20.0), a=C("Angle", 0, 0.0))
        self._healthy(0)
        self._filletEll()
        self._healthy(0)
        self.assertEqual(self._points(), [])
        self._set("w", 45)
        self._set("a", 20, "deg")
        ux, uy = math.cos(math.radians(20)), math.sin(math.radians(20))
        self._ends(0, (0, 0), (41 * ux, 41 * uy))
        self._ends(2, (45 * ux, 45 * uy), (65 * ux, 65 * uy))

    # the angle between a line and an arc, measured at the corner (AngleViaPoint)
    def testAngleViaTheCorner(self):
        # the arc about (40, 20), radius 20, leaves the corner (40, 0) along the line, turned by the angle: 90 at (60, 20)
        turn = -1.2
        self._add(_ls(60, 60, 60, 20), _arc(40, 20, 20, -90, 0))
        self.sk.addConstraint([C("Coincident", 0, 2, 1, 2), C("Vertical", 0)])
        self.sk.addConstraint(C("Radius", 1, 20.0))
        value = self.sk.calculateAngleViaPoint(0, 1, 60, 20)
        self._named(v=C("AngleViaPoint", 0, 1, 0, 2, value))
        before = self.sk.DoF
        self._healthy()
        self.assertAlmostEqual(abs(math.sin(value)), 0, delta=1e-9)
        self.sk.setDatum(self._index("v"), App.Units.Quantity("{!r} rad".format(value + turn)))
        self._healthy(before)
        corner = self.sk.getPoint(0, 2)
        mid = self.sk.getPoint(0, 1) * 0.5 + corner * 0.5
        arc = self.sk.Geometry[1]
        self._fillet(0, 1, (mid.x, mid.y), tuple(arc.value((arc.FirstParameter + arc.LastParameter) / 2))[:2], 1.0, "r")
        self._healthy(before)
        self.assertLess((V(*[getattr(self.sk.Geometry[self._corner()], k) for k in "XYZ"]) - corner).Length, TOL)
        self.sk.setDatum(self._index("v"), App.Units.Quantity("{!r} rad".format(value + turn - 0.2)))
        self._healthy(before)
        p = self.sk.Geometry[self._corner()]
        self.assertAlmostEqual(self.sk.calculateAngleViaPoint(0, 1, p.X, p.Y), value + turn - 0.2, delta=1e-6)

    # an arc's own sweep has nothing to measure on the shortened arc: it goes, and the arc's other end stays
    def testArcSweepIsReleasedAndNothingMoves(self):
        a = math.degrees(math.atan2(30, 40))
        self._add(_ls(0, 30, 40, 30), _arc(0, 0, 50, -a, a))
        self.sk.addConstraint([C("Coincident", 0, 2, 1, 2), C("Horizontal", 0), C("Coincident", 1, 3, -1, 1), C("Radius", 1, 50.0)])
        self._named(sweep=C("Angle", 1, math.radians(2 * a)), y=C("DistanceY", -1, 1, 0, 2, 30.0))
        self._fillet(0, 1, (30, 30), (50, 0), 4.0, "r")
        self.assertNotIn("sweep", self._names())
        self.assertIn("y", self._names())
        self.assertLess((self.sk.Geometry[1].StartPoint - V(40, -30, 0)).Length, TOL)

    # a Blocked line isn't trimmed, as before: the corner and what sits on it stay
    def testBlockedLineIsUnchanged(self):
        self._ell()
        self._named(h=C("DistanceY", 1, 1, 1, 2, 30.0))
        self.sk.addConstraint(C("Block", 0))
        self.sk.fillet(0, 1, V(30, 0, 0), V(40, 10, 0), 4.0, True, False)
        self.assertEqual(self._points(), [])
        self._ends(0, (0, 0), (40, 0))
        self._ends(1, (40, 0), (40, 30))
        self.assertIn("h", self._names())

    def testChamfer(self):
        self._ell()
        self._named(w=C("DistanceX", 0, 1, 0, 2, 40.0), h=C("DistanceY", 1, 1, 1, 2, 30.0))
        self._filletEll(chamfer=True)
        self._healthy(0)
        self._corner()
        self._set("w", 50)
        self._ends(0, (0, 0), (46, 0))
        self._ends(1, (50, 4), (50, 30))
        line = self.sk.Geometry[-1]
        self.assertIsInstance(line, Part.LineSegment)
        self.assertEqual({(round(p.x, 5), round(p.y, 5)) for p in (line.StartPoint, line.EndPoint)}, {(46, 0), (50, 4)})

    # -- names, formulas, undo, files, the clean-up

    def testNameExpressionAndReference(self):
        self._ell()
        self._named(w=C("DistanceX", 0, 1, 0, 2, 40.0), h=C("DistanceY", 1, 1, 1, 2, 30.0), ref=C("DistanceX", -1, 1, 1, 1, 40.0))
        self.sk.setDriving(self._index("ref"), False)
        self.sk.setExpression("Constraints.w", "4 * 10 mm")
        self._filletEll()
        self.assertEqual([(p.lstrip("."), e) for p, e in self.sk.ExpressionEngine], [("Constraints.w", "4 * 10 mm")])
        self.assertFalse(self.sk.Constraints[self._index("ref")].Driving)
        self.sk.setExpression("Constraints.w", "45 mm")
        self._healthy(0)
        self._ends(0, (0, 0), (41, 0))
        self.assertAlmostEqual(self.sk.Constraints[self._index("ref")].Value, 45, delta=TOL)

    def _snap(self):
        geo = [[round(x, 6) for p in g.discretize(3) for x in p] if not isinstance(g, Part.Point) else [round(g.X, 6), round(g.Y, 6)]
               for g in self.sk.Geometry]
        return geo, [(c.Type, c.Name, c.First, c.FirstPos, c.Second, c.SecondPos) for c in self.sk.Constraints]

    def testUndoRedo(self):
        self._t8()
        before = self._snap()
        self.Doc.openTransaction("fillet")
        self.sk.fillet(0, 2, V(30, 0, 0), V(24, 12, 0), 4.0, True, False)
        self.Doc.commitTransaction()
        self._healthy(1)
        after = self._snap()
        for _ in range(2):
            self.Doc.undo()
            self._healthy(0)
            self.assertEqual(self._snap(), before)
            self.Doc.redo()
            self._healthy(1)
            self.assertEqual(self._snap(), after)

    def testSavedAndReopened(self):
        self._t8()
        self.arc1 = self._fillet(0, 2, (30, 0), (24, 12), 4.0, "r1")
        snap = self._snap()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "fillet.FCStd")
            self.Doc.saveAs(path)
            App.closeDocument(self.Doc.Name)
            self.Doc = App.openDocument(path)
            self.sk = self.Doc.getObject("Sketch")
            self.sk.touch()
            self._healthy(0)
            self.assertEqual(self._snap(), snap)
            self._set("A", 50)
            self._t8Is(50, 30, 4)

    # the point goes when both its lines go, not with the first one
    def testDeletingTheLinesDeletesThePoint(self):
        self._t8()
        self._fillet(0, 2, (30, 0), (24, 12), 4.0, "r1")
        self.sk.delGeometries([2])
        self._healthy()
        self.assertEqual(len(self._points()), 1)
        self.sk.delGeometries([0])
        self._healthy()
        self.assertEqual(self._points(), [])

    # a trim of the filleted line's other end, and the corner point stays the corner's
    def testTrimAfterTheFillet(self):
        self._t8()
        self.arc1 = self._fillet(0, 2, (30, 0), (24, 12), 4.0, "r1")
        cut = self.sk.addGeometry(_ls(10, -10, 10, 10))
        self.sk.addConstraint(C("Block", cut))
        self._healthy(0)
        self.sk.trim(0, V(5, 0, 0))
        self._healthy(0)
        self._set("A", 50)
        self._ends(0, (10, 0), self._touch((50, 0), (0, 0), (0, 30), 4))

    # both lines free to turn: the dimensioned corner still pulls the outline along, never a flip
    def testUnderConstrained(self):
        self._add(_ls(0, 0, 40, 0), _ls(40, 0, 45, 30))
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Coincident", 0, 2, 1, 1)])
        self._named(x=C("DistanceX", -1, 1, 1, 1, 40.0))
        self._fillet(0, 1, (30, 0), (42, 12), 4.0, "r")
        dof = self.sk.DoF
        point = self._corner()
        for x in (45, 55, 35, 40):
            self._set("x", x)
            self.assertEqual(self.sk.DoF, dof)
            self.assertAlmostEqual(self.sk.Geometry[point].X, x, delta=TOL)
            self.assertGreater(self.sk.Geometry[1].EndPoint.y, self.sk.Geometry[1].StartPoint.y)
            self.assertLess(self.sk.Geometry[0].StartPoint.x, self.sk.Geometry[0].EndPoint.x)

    # with the corner kept (the tool's default) nothing changes: the stubs hold the corner, no point
    def testCornerKeptIsUnchanged(self):
        self._t8()
        self.sk.fillet(0, 2, V(30, 0, 0), V(24, 12, 0), 4.0, True, True)
        self._healthy(1)
        self.assertEqual(self._points(), [])
        self.assertEqual(len(self.sk.Geometry), 6)
