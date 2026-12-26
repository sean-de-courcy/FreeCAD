# SPDX-License-Identifier: LGPL-2.1-or-later
# ops#1455 part 4a: Trim keeps a dimension whose end is cut away (notes/sketcher-trim-dimensions-1455.md).
# Designed geometry only. Rule: a Distance*/PointOnObject on a trimmed-away end E moves to E's first Coincident
# survivor S0 (GeoId >= 0 first); hub survivors are re-tied; S0 is put on the trimmed curve's carrier (rev 3, 4b,
# Onshape O1/O2); the rest is released (and reported, GUI test T9). Rule G (TestSketchTrimOrphan.py) widened it:
# without a survivor a point takes S0's place; edge dimensions, Symmetric and tangent corners follow too.
# Prepared by sk8 against integration dfb44a96 (today: T1, T4, T5 x2, T6, T8, T12, T13, T15 fail; T2, T3, T7, T10, T11, T16 pass).

import unittest
import FreeCAD
import Part
import Sketcher

App = FreeCAD
V = App.Vector
C = Sketcher.Constraint
TOL = 1e-9


def _line(sk, a, b):
    return sk.addGeometry(Part.LineSegment(V(a[0], a[1], 0), V(b[0], b[1], 0)))


def _find_line(sk, start, tol=1e-7):
    """GeoId of the line segment whose start point is `start` (trim may renumber pieces)."""
    for i, g in enumerate(sk.Geometry):
        if isinstance(g, Part.LineSegment) and (g.StartPoint - V(start[0], start[1], 0)).Length < tol:
            return i
    return None


def _named(sk, name):
    for i, c in enumerate(sk.Constraints):
        if c.Name == name:
            return i, c
    return None, None


def _refs(c):
    return {(c.First, c.FirstPos), (c.Second, c.SecondPos), (c.Third, c.ThirdPos)}


class TestSketchTrimDimensions(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("TrimDimensions")
        self.sk = self.Doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.Doc.Name)

    # L0 (0,0)-(30,0) from the origin, Horizontal; V at x = 20 fully fixed; L0 is trimmed at x = 25.
    def _base(self, cx_driving=True, cx=True):
        sk = self.sk
        self.L0 = _line(sk, (0, 0), (30, 0))
        self.V = _line(sk, (20, -5), (20, 15))
        cs = [C("Coincident", self.L0, 1, -1, 1), C("Horizontal", self.L0),
              C("Vertical", self.V), C("DistanceX", -1, 1, self.V, 1, 20.0),
              C("DistanceY", -1, 1, self.V, 1, -5.0), C("Distance", self.V, 20.0)]
        sk.addConstraint(cs)
        if cx:
            i = sk.addConstraint(C("DistanceX", -1, 1, self.L0, 2, 30.0))
            sk.renameConstraint(i, "cx")
            if not cx_driving:
                sk.setDriving(i, False)
        return sk

    def _corner(self, **kw):
        sk = self._base(**kw)
        self.L1 = _line(sk, (30, 0), (30, 10))
        sk.addConstraint([C("Coincident", self.L0, 2, self.L1, 1), C("Vertical", self.L1),
                          C("Distance", self.L1, 10.0)])
        return sk

    def _trim(self, pick=(25, 0)):
        self.Doc.recompute()  # survivors are matched against the drawn positions
        self.sk.trim(self.L0, V(pick[0], pick[1], 0))
        self.Doc.recompute()

    def _on(self, geo, pos, crv):
        return any(c.Type == "PointOnObject" and (c.First, c.FirstPos, c.Second) == (geo, pos, crv)
                   for c in self.sk.Constraints)

    def _set(self, name, val):
        i, _ = _named(self.sk, name)
        self.sk.setDatum(i, App.Units.Quantity("%g mm" % val))
        self.Doc.recompute()

    # T1 corner: the dimension lands on L1's start; DoF 1 (L1's height was held by the dropped Coincident; today 2).
    def testT1Corner(self):
        sk = self._corner()
        self.assertEqual(sk.solve(), 0)
        self._trim()
        _, c = _named(sk, "cx")
        self.assertIsNotNone(c, "cx released")
        l1 = _find_line(sk, (30, 0))
        self.assertIn((l1, 1), _refs(c))
        self.assertTrue(self._on(l1, 1, self.L0), "no carrier tie (4b)")
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 0)  # Onshape O1: nothing left free
        self._set("cx", 28)
        self.assertAlmostEqual(sk.Geometry[l1].StartPoint.x, 28.0, delta=TOL)
        self.assertAlmostEqual(sk.Geometry[l1].StartPoint.y, 0.0, delta=TOL)

    # T2 overhang: nothing at L0's end, the dimension stays on a point left there (rule G); DoF 0.
    def testT2Overhang(self):
        sk = self._base()
        self._trim()
        _, c = _named(sk, "cx")
        self.assertIsNotNone(c, "cx released")
        p = c.First if c.First >= 0 else c.Second
        self.assertIsInstance(sk.Geometry[p], Part.Point)
        self.assertTrue(self._on(p, 1, self.L0))
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 0)

    # T3 middle: a second crossing at x = 25, the piece 20..25 goes; L0's end survives on the new piece (today too).
    def testT3Middle(self):
        sk = self._base()
        W = _line(sk, (25, -5), (25, 15))
        sk.addConstraint([C("Vertical", W), C("DistanceX", -1, 1, W, 1, 25.0), C("DistanceY", -1, 1, W, 1, -5.0),
                          C("Distance", W, 20.0)])
        self._trim((22, 0))
        _, c = _named(sk, "cx")
        self.assertIsNotNone(c)
        piece = _find_line(sk, (25, 0))
        self.assertIn((piece, 2), _refs(c))
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 0)

    # T4 hub: L0's end, L1's start and L2's start meet at a three-way joint held only through L0's end.
    def testT4Hub(self):
        sk = self._corner()
        L2 = _line(sk, (30, 0), (38, 6))
        sk.addConstraint([C("Coincident", self.L0, 2, L2, 1), C("Distance", L2, 10.0)])
        self.assertEqual(sk.solve(), 0)
        dof0 = sk.DoF
        self._trim()
        l1 = [i for i, g in enumerate(sk.Geometry) if isinstance(g, Part.LineSegment)
              and abs(g.StartPoint.x - 30) < 1e-7 and abs(g.EndPoint.x - 30) < 1e-7][0]
        l2 = [i for i, g in enumerate(sk.Geometry) if isinstance(g, Part.LineSegment)
              and abs(g.EndPoint.x - 38) < 1e-7][0]
        tied = any(c.Type == "Coincident" and {(c.First, c.FirstPos), (c.Second, c.SecondPos)} == {(l1, 1), (l2, 1)}
                   for c in sk.Constraints)
        self.assertTrue(tied, "hub not re-tied")
        self.assertEqual(sk.solve(), 0)
        self.assertTrue(self._on(l1, 1, self.L0), "no carrier tie on S0 (4b)")
        self.assertFalse(self._on(l2, 1, self.L0), "carrier tie on S0 only (Onshape O2)")
        # dropped: Coincident L0-L1, L0-L2 (4 rows); kept: cx on S0; added: the joint tie (2) and the carrier tie (1)
        self.assertEqual(sk.DoF, dof0)
        self._set("cx", 28)
        self.assertAlmostEqual(sk.Geometry[l1].StartPoint.x, 28.0, delta=TOL)
        self.assertAlmostEqual((sk.Geometry[l2].StartPoint - sk.Geometry[l1].StartPoint).Length, 0.0, delta=TOL)

    # T5 expression: a named binding (.Constraints.cx) and an index binding (Constraints[i]) both follow the retarget.
    def testT5ExpressionNamed(self):
        sk = self._corner()
        vs = self.Doc.addObject("App::VarSet", "VarSet")
        vs.addProperty("App::PropertyLength", "X")
        vs.X = 30
        sk.setExpression(".Constraints.cx", "VarSet.X")
        self._trim()
        vs.X = 28
        self.Doc.recompute()
        l1 = _find_line(sk, (28, 0))
        self.assertIsNotNone(l1, "L1 did not follow the VarSet")

    def testT5ExpressionIndex(self):
        sk = self._corner()
        i, _ = _named(sk, "cx")
        sk.renameConstraint(i, "")
        vs = self.Doc.addObject("App::VarSet", "VarSet")
        vs.addProperty("App::PropertyLength", "X")
        vs.X = 30
        sk.setExpression("Constraints[%d]" % i, "VarSet.X")
        self._trim()
        vs.X = 28
        self.Doc.recompute()
        self.assertIsNotNone(_find_line(sk, (28, 0)), "index binding lost")

    # T6 + T14 (one test) fixed: E's only survivor is the origin; moved there every reference is < 0, so it is released and the
    # diagnosis is unchanged (a reference dimension, since a driving one would be redundant before the trim).
    def testT6AllFixedReleased(self):
        sk = self.sk
        L0 = _line(sk, (-30, 0), (0, 0))
        Vv = _line(sk, (-10, -5), (-10, 15))
        sk.addConstraint([C("Horizontal", L0), C("Coincident", L0, 2, -1, 1), C("DistanceX", L0, 1, -1, 1, 30.0),
                          C("Vertical", Vv), C("DistanceX", -1, 1, Vv, 1, -10.0), C("DistanceY", -1, 1, Vv, 1, -5.0),
                          C("Distance", Vv, 20.0)])
        i = sk.addConstraint(C("Distance", L0, 2, -1, 0.0))
        sk.setDriving(i, False)
        sk.renameConstraint(i, "ref")
        self.L0 = L0
        self._trim((-5, 0))
        self.assertEqual(_named(sk, "ref"), (None, None))
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.RedundantConstraints), [])
        self.assertEqual(list(sk.ConflictingConstraints), [])
        # rule G: the origin stays on L0's line, which it held through E
        self.assertEqual(sk.DoF, 0)

    # T7 undo: the trim undoes exactly.
    def testT7Undo(self):
        self.Doc.UndoMode = 1
        sk = self._corner()
        self.Doc.recompute()
        snap = lambda: ([(c.Type, c.First, c.FirstPos, c.Second, c.SecondPos, c.Third, c.ThirdPos, c.Value, c.Name,
                          c.Driving) for c in sk.Constraints], [g.toShape().exportBrepToString() for g in sk.Geometry])
        before = snap()
        self.Doc.openTransaction("trim")
        self.sk.trim(self.L0, V(25, 0, 0))
        self.Doc.commitTransaction()
        self.Doc.recompute()
        self.Doc.undo()
        self.Doc.recompute()
        self.assertEqual(snap(), before)

    # T8 order: E is Coincident with the origin and with L1's start; the GeoId >= 0 survivor (L1) is chosen.
    # (The second half, internal-alignment geometry of the trimmed curve is never chosen, needs an ellipse arc:
    # left to the C++ side or a later revision of this file.)
    def testT8SurvivorOrder(self):
        sk = self.sk
        L0 = _line(sk, (-30, 0), (0, 0))
        Vv = _line(sk, (-10, -5), (-10, 15))
        L1 = _line(sk, (0, 0), (0, 10))
        P = sk.addGeometry(Part.Point(V(-40, 7, 0)))
        sk.addConstraint([C("Horizontal", L0), C("Coincident", L0, 2, -1, 1), C("Coincident", L0, 2, L1, 1),
                          C("DistanceX", L0, 1, -1, 1, 30.0), C("Vertical", L1), C("Distance", L1, 10.0),
                          C("Vertical", Vv), C("DistanceX", -1, 1, Vv, 1, -10.0), C("DistanceY", -1, 1, Vv, 1, -5.0),
                          C("Distance", Vv, 20.0), C("DistanceY", -1, 1, P, 1, 7.0)])
        i = sk.addConstraint(C("DistanceX", P, 1, L0, 2, 40.0))
        sk.renameConstraint(i, "px")
        self.assertEqual(sk.solve(), 0)
        self.L0 = L0
        self._trim((-5, 0))
        _, c = _named(sk, "px")
        self.assertIsNotNone(c)
        l1 = _find_line(sk, (0, 0))
        self.assertIn((l1, 1), _refs(c))
        self.assertNotIn((-1, 1), _refs(c))

    # T10 edge dimension DistanceX(L0 start, L0 end) at a corner: it goes on measuring to the corner (rule G).
    def testT10EdgeDimensionKept(self):
        sk = self._corner(cx=False)
        i = sk.addConstraint(C("DistanceX", self.L0, 1, self.L0, 2, 30.0))
        sk.renameConstraint(i, "edge")
        self._trim()
        _, c = _named(sk, "edge")
        self.assertIsNotNone(c, "edge released")
        self.assertEqual({(c.First, c.FirstPos), (c.Second, c.SecondPos)}, {(self.L0, 1), (_find_line(sk, (30, 0)), 1)})
        self._set("edge", 28)
        self.assertIsNotNone(_find_line(sk, (28, 0)))

    # T11 Symmetric with a point at E: it follows L1's start (rule G).
    def testT11SymmetricFollows(self):
        sk = self._corner(cx=False)
        P = sk.addGeometry(Part.Point(V(-30, 0, 0)))
        i = sk.addConstraint(C("Symmetric", self.L0, 2, P, 1, -1, 1))
        sk.renameConstraint(i, "sym")
        self._trim()
        _, c = _named(sk, "sym")
        self.assertIsNotNone(c, "sym released")
        self.assertIn((_find_line(sk, (30, 0)), 1), _refs(c))

    # T12 PointOnObject of E on a third curve W: moved to S, and S stays on W after an edit.
    def testT12PointOnObjectRetargeted(self):
        sk = self._corner()
        W = _line(sk, (25, -5), (35, 5))
        sk.addConstraint([C("DistanceX", -1, 1, W, 1, 25.0), C("DistanceY", -1, 1, W, 1, -5.0), C("Distance", W, 14.0)])
        i = sk.addConstraint(C("PointOnObject", self.L0, 2, W))
        sk.renameConstraint(i, "on")
        self.assertEqual(sk.solve(), 0)
        self._trim()
        _, c = _named(sk, "on")
        self.assertIsNotNone(c, "PointOnObject released")
        l1 = [k for k, g in enumerate(sk.Geometry) if isinstance(g, Part.LineSegment)
              and abs(g.StartPoint.x - 30) < 1e-7 and abs(g.EndPoint.x - 30) < 1e-7][0]
        self.assertIn((l1, 1), _refs(c))
        self._set("cx", 28)
        w = [k for k, g in enumerate(sk.Geometry) if isinstance(g, Part.LineSegment)
             and (g.StartPoint - V(25, -5, 0)).Length < 1e-7][0]
        d = sk.Geometry[w].toShape().distToShape(Part.Vertex(sk.Geometry[l1].StartPoint))[0]
        self.assertAlmostEqual(d, 0.0, delta=TOL)
        self.assertAlmostEqual(sk.Geometry[l1].StartPoint.x, 28.0, delta=TOL)

    # T13 an arc with a deleted end at a corner: arc (r 30, centre at the origin) from (30,0) to (0,30); V at x = 20.
    def testT13ArcCorner(self):
        import math
        sk = self.sk
        A = sk.addGeometry(Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 30), 0, math.pi / 2))
        Vv = _line(sk, (20, -5), (20, 35))
        L1 = _line(sk, (30, 0), (30, -10))
        sk.addConstraint([C("Coincident", A, 3, -1, 1), C("Radius", A, 30.0), C("PointOnObject", A, 2, -2),
                          C("Vertical", Vv), C("DistanceX", -1, 1, Vv, 1, 20.0), C("DistanceY", -1, 1, Vv, 1, -5.0),
                          C("Distance", Vv, 40.0), C("Coincident", A, 1, L1, 1), C("Vertical", L1),
                          C("Distance", L1, 10.0)])
        i = sk.addConstraint(C("DistanceY", -1, 1, A, 1, 0.0))  # a DistanceX would be singular at angle 0
        sk.renameConstraint(i, "cy")
        self.assertEqual(sk.solve(), 0)
        self.Doc.recompute()
        a20 = math.radians(10)
        sk.trim(A, V(30 * math.cos(a20), 30 * math.sin(a20), 0))
        self.Doc.recompute()
        _, c = _named(sk, "cy")
        self.assertIsNotNone(c, "cy released")
        l1 = _find_line(sk, (30, 0))
        self.assertIn((l1, 1), _refs(c))
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 0)  # S0 on the arc's circle (4b)
        self._set("cy", 2)
        self.assertAlmostEqual(sk.Geometry[l1].StartPoint.y, 2.0, delta=TOL)

    # T15 a reference (non-driving) DistanceX is moved and stays non-driving.
    def testT15ReferenceStaysReference(self):
        sk = self._corner(cx_driving=False)
        self._trim()
        _, c = _named(sk, "cx")
        self.assertIsNotNone(c, "reference dimension released")
        self.assertFalse(c.Driving)
        l1 = [k for k, g in enumerate(sk.Geometry) if isinstance(g, Part.LineSegment)
              and abs(g.StartPoint.x - 30) < 1e-7 and abs(g.EndPoint.x - 30) < 1e-7][0]
        self.assertIn((l1, 1), _refs(c))

    # T16 a fillet corner (end-to-end Tangent, no Coincident): the tangency joins the ends, so the arc's end is a
    # survivor: the dimension follows it, and it stays on L0's line, tangent to it (rule G).
    def testT16TangentCornerFollows(self):
        import math
        sk = self._base()
        A = sk.addGeometry(Part.ArcOfCircle(Part.Circle(V(30, 5, 0), V(0, 0, 1), 5), -math.pi / 2, 0))
        sk.addConstraint([C("Tangent", self.L0, 2, A, 1), C("Radius", A, 5.0)])
        self._trim()
        _, c = _named(sk, "cx")
        self.assertIsNotNone(c, "cx released")
        self.assertIn((A, 1), _refs(c))
        self.assertTrue(self._on(A, 1, self.L0))
        self.assertTrue(any(c.Type == "Tangent" and A in (c.First, c.Second) for c in sk.Constraints))

    # T17 (review pr4a-r1, F1) an end-to-end Angle at the corner is carried to the piece by the existing path,
    # not by rule 2: it stays, the dimension still follows L1's start, and the sketch stays solved. (That it is
    # not named in the "removed" report is read from the code: FreeCADCmd shows no userWarning.)
    def testT17AngleAtCornerKept(self):
        import math
        sk = self._corner()
        iv = [i for i, c in enumerate(sk.Constraints) if c.Type == "Vertical" and c.First == self.L1][0]
        sk.delConstraint(iv)
        ia = sk.addConstraint(C("Angle", self.L0, 2, self.L1, 1, math.radians(120)))
        sk.renameConstraint(ia, "ang")
        self.assertEqual(sk.solve(), 0)
        self._trim()
        _, a = _named(sk, "ang")
        self.assertIsNotNone(a, "the corner angle was dropped")
        _, c = _named(sk, "cx")
        self.assertIsNotNone(c, "cx released")
        self.assertEqual(sk.solve(), 0)
