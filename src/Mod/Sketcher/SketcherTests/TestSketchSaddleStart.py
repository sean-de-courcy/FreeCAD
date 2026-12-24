# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1455, saddle start; notes/sketcher-saddle-start-plan-1455.md in the ops repo):
# a line-line Parallel added between lines drawn exactly perpendicular (or a Perpendicular between
# lines drawn exactly parallel) starts on the saddle of its error. The diagnosis called the group
# conflicting and the sketch was solved around it, the line left as drawn; Onshape turns the line.
# The solve now retries from the line turned a right angle. Step 0 (sk14, 12-22): the conflict was
# named up to about 1e-12 rad off the right angle and solved from 1e-11 on. Designed geometry: two
# joined lines, the expected result defined by the constraints (angles 1e-9, lengths 1e-7).

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint


def _ends(sk, geo):
    g = sk.Geometry[geo]
    return g.StartPoint, g.EndPoint


class TestSketchSaddleStart(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchSaddleStart")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def assertAt(self, got, x, y, tol=1e-7):
        self.assertLess((got - V(x, y, 0)).Length, tol, "%s is not (%g, %g)" % (got, x, y))

    def _pair(self, end, lengths=True, frame=True, name="Sketch"):
        """L0 (0,0)-(10,0); L1 from L0's end to \\a end, Coincident to it. With frame, L0 is
        Coincident to the origin and Horizontal; with lengths, Distance 10 on L0 and 8 on L1."""
        sk = self.doc.addObject("Sketcher::SketchObject", name)
        sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)))
        sk.addGeometry(Part.LineSegment(V(10, 0, 0), V(end[0], end[1], 0)))
        cs = [C("Coincident", 1, 1, 0, 2)]
        if frame:
            cs += [C("Coincident", 0, 1, -1, 1), C("Horizontal", 0)]
        if lengths:
            cs += [C("Distance", 0, 10), C("Distance", 1, 8)]
        sk.addConstraint(cs)
        return sk

    def _accepted(self, sk):
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self.doc.recompute()
        self.assertTrue(sk.isValid())

    # T1: Parallel added between lines drawn perpendicular turns L1 onto the unfolded branch
    def testT1ParallelTurnsTheLine(self):
        for end in ((10, 8), (10, -8)):
            with self.subTest(drawn=end):
                sk = self._pair(end, name="T1")
                self.assertEqual(sk.solve(), 0)
                sk.addConstraint(C("Parallel", 1, 0))
                self._accepted(sk)
                self.assertTrue(sk.FullyConstrained)
                start, stop = _ends(sk, 1)
                self.assertAt(start, 10, 0)
                self.assertAt(stop, 18, 0)  # not (2, 0), folded back on L0
                self.assertAt(_ends(sk, 0)[1], 10, 0)
                self.doc.removeObject(sk.Name)

    # T2: Perpendicular(L1, L0) added between lines drawn parallel (or folded): round 2 (R1) turns
    # L1 to the side of the pick order, cross(First, Second) > 0, as Onshape does (O1c, O1d)
    def testT2PerpendicularTurnsTheLine(self):
        for end, want in (((18, 0), (10, -8)), ((2, 0), (10, -8))):
            with self.subTest(drawn=end):
                sk = self._pair(end, name="T2")
                self.assertEqual(sk.solve(), 0)
                sk.addConstraint(C("Perpendicular", 1, 0))
                self._accepted(sk)
                start, stop = _ends(sk, 1)
                self.assertAt(start, 10, 0)
                self.assertAt(stop, *want)
                self.doc.removeObject(sk.Name)

    def _external(self, kind="Parallel"):
        src = self.doc.addObject("Part::Feature", "Src")
        src.Shape = Part.LineSegment(V(0, 0, 0), V(10, 0, 0)).toShape()
        sk = self.doc.addObject("Sketcher::SketchObject", "Ext")
        self.doc.recompute()
        sk.addExternal(src.Name, "Edge1")
        drawn = V(10, 0, 0) if kind == "Parallel" else V(0, 10, 0)
        sk.addGeometry(Part.LineSegment(V(0, 0, 0), drawn))
        sk.addConstraint([C("Coincident", 0, 1, -3, 1), C(kind, 0, -3), C("Distance", 0, 10)])
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        return src, sk

    def _turn(self, src, deg):
        src.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), deg))
        self.doc.recompute()

    # T3: an external line turned 90 or 270 degrees: the line held to it follows the source's turn
    def testT3ExternalTurn(self):
        cases = (
            ("Parallel", 90, (0, 10)),
            ("Parallel", 270, (0, -10)),
            ("Perpendicular", 90, (-10, 0)),
            ("Perpendicular", 270, (10, 0)),
        )
        for kind, deg, want in cases:
            with self.subTest(kind=kind, turn=deg):
                src, sk = self._external(kind)
                self._turn(src, deg)
                self._accepted(sk)
                start, stop = _ends(sk, 0)
                self.assertAt(start, 0, 0)
                self.assertAt(stop, *want)
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(src.Name)

    # T4: the neighbours off the band solve as before (the solve the change never reaches)
    def testT4Neighbours(self):
        for deg in (89.9, 60.0):
            with self.subTest(drawn=deg):
                t = math.radians(deg)
                sk = self._pair((10 + 8 * math.cos(t), 8 * math.sin(t)), name="T4")
                sk.addConstraint(C("Parallel", 1, 0))
                self._accepted(sk)
                self.assertAt(_ends(sk, 1)[1], 18, 0, 1e-9)
                self.doc.removeObject(sk.Name)
        # recorded: just past 90 the line reverses (today's), exactly 90 follows the turn (T3)
        for deg, sign in ((89.999, 1), (90.001, -1)):
            with self.subTest(turn=deg):
                src, sk = self._external()
                self._turn(src, deg)
                self._accepted(sk)
                t = math.radians(deg)
                want = V(10 * math.cos(t), 10 * math.sin(t), 0) * sign
                self.assertLess((_ends(sk, 0)[1] - want).Length, 1e-9)
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(src.Name)

    # T5: a true conflict (Vertical on L1 against the Parallel) stays solved around, as drawn:
    # with both lengths over-constrained (-4), with L1's length free a conflict (-3)
    def testT5TrueConflictUnchanged(self):
        for length, code in ((True, -4), (False, -3)):
            with self.subTest(length=length):
                sk = self._pair((10, 8), lengths=False, name="T5")
                cs = [C("Distance", 0, 10)] + ([C("Distance", 1, 8)] if length else [])
                sk.addConstraint(cs + [C("Vertical", 1)])
                self.assertEqual(sk.solve(), 0)
                sk.addConstraint(C("Parallel", 1, 0))
                self.assertEqual(sk.solve(), code)
                self.assertNotEqual(list(sk.ConflictingConstraints), [])
                start, stop = _ends(sk, 1)
                self.assertAt(start, 10, 0)
                self.assertAt(stop, 10, 8)
                self.doc.removeObject(sk.Name)

    # T5b: the saddle pair with an unrelated true conflict: today's solve around, the line as drawn
    def testT5bSaddleBesideAConflict(self):
        sk = self._pair((10, 8))
        other = sk.addGeometry(Part.LineSegment(V(30, 30, 0), V(40, 35, 0)))
        sk.addConstraint([C("Horizontal", other), C("Vertical", other)])
        sk.addConstraint(C("Parallel", 1, 0))
        self.assertEqual(sk.solve(), -3)
        start, stop = _ends(sk, 1)
        self.assertAt(start, 10, 0)
        self.assertAt(stop, 10, 8)

    # T11 (R1): the reversed order, Perpendicular(L0, L1): L1 turns up (O1c-rev, O1d-rev)
    def testT11PerpendicularFollowsThePickOrder(self):
        for end in ((18, 0), (2, 0)):
            with self.subTest(drawn=end):
                sk = self._pair(end, name="T11")
                self.assertEqual(sk.solve(), 0)
                sk.addConstraint(C("Perpendicular", 0, 1))
                self._accepted(sk)
                start, stop = _ends(sk, 1)
                self.assertAt(start, 10, 0)
                self.assertAt(stop, 10, 8)
                self.assertAt(_ends(sk, 0)[1], 10, 0)
                self.doc.removeObject(sk.Name)

    # T11b (R1): a pair not sharing a point: L1 (20,0)-(28,0), its start held at (20, 0), length 8
    def testT11bPairNotSharingAPoint(self):
        for order, want in (((1, 0), (20, -8)), ((0, 1), (20, 8))):
            with self.subTest(order=order):
                sk = self.doc.addObject("Sketcher::SketchObject", "T11b")
                sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)))
                sk.addGeometry(Part.LineSegment(V(20, 0, 0), V(28, 0, 0)))
                sk.addConstraint(
                    [
                        C("Coincident", 0, 1, -1, 1),
                        C("Horizontal", 0),
                        C("Distance", 0, 10),
                        C("PointOnObject", 1, 1, -1),
                        C("DistanceX", 1, 1, 20),
                        C("Distance", 1, 8),
                    ]
                )
                self.assertEqual(sk.solve(), 0)
                sk.addConstraint(C("Perpendicular", *order))
                self._accepted(sk)
                start, stop = _ends(sk, 1)
                self.assertAt(start, 20, 0)
                self.assertAt(stop, *want)
                self.assertAt(_ends(sk, 0)[1], 10, 0)
                self.doc.removeObject(sk.Name)

    # T13 (R2, O1f): free lengths. The plain solve shrank L1 to (9.36,0)-(10,0) with no conflict;
    # Onshape turns L1 and keeps its length. Parallel: L1 to (18, 0); Perpendicular(L1, L0) from
    # L1 drawn straight on: L1 to (10, -8) (R1's side). L0 unmoved, L1's length kept.
    def testT13FreeLengthsTurnTheLine(self):
        for drawn, kind, want in (((10, 8), "Parallel", (18, 0)),
                                  ((18, 0), "Perpendicular", (10, -8))):
            with self.subTest(kind=kind):
                sk = self._pair(drawn, lengths=False, name="T13")
                self.assertEqual(sk.solve(), 0)
                sk.addConstraint(C(kind, 1, 0))
                self._accepted(sk)
                start, stop = _ends(sk, 1)
                self.assertAt(start, 10, 0)
                self.assertAt(stop, *want)
                self.assertAlmostEqual((stop - start).Length, 8, delta=1e-7)
                a0, b0 = _ends(sk, 0)
                self.assertAt(a0, 0, 0, 1e-9)
                self.assertAt(b0, 10, 0, 1e-9)
                self.doc.removeObject(sk.Name)

    # T13c (R2, review sk12 r1): a saddle pair with free lengths added in the same recompute as a
    # datum only the ramp reaches (an arc of r 4000 from 270 to 72 degrees, ops#658): R2 does not
    # fire after the ramp, so the Angle is met and nothing is reported solved that was not
    def testT13cRampedDatumKeepsItsSolve(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "T13c")
        a = sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 4000), 0, math.radians(270)), False
        )
        sk.addConstraint(
            [C("Coincident", a, 3, -1, 1), C("PointOnObject", a, 1, -1), C("Radius", a, 4000)]
        )
        angle = sk.addConstraint(C("Angle", a, math.radians(270)))
        l0 = sk.addGeometry(Part.LineSegment(V(5000, 5000, 0), V(5010, 5000, 0)))
        l1 = sk.addGeometry(Part.LineSegment(V(5010, 5000, 0), V(5010, 5008, 0)))
        sk.addConstraint(
            [
                C("Horizontal", l0),
                C("DistanceX", -1, 1, l0, 1, 5000),
                C("DistanceY", -1, 1, l0, 1, 5000),
                C("Coincident", l1, 1, l0, 2),
            ]
        )
        self.doc.recompute()
        cs = list(sk.Constraints)
        cs[angle] = C("Angle", a, math.radians(72))
        cs.append(C("Parallel", l1, l0))
        sk.Constraints = cs
        self.doc.recompute()
        g = sk.Geometry[a]
        sweep = math.degrees(g.LastParameter - g.FirstParameter)
        if abs(sweep - 72) > 1e-7:
            # not solved: then it must say so
            self.assertTrue("Warning" in sk.State or not sk.isValid(), (sweep, sk.State))

    # T13b (R2): free lengths with the lines drawn off the saddle: R2 does not fire, the plain solve
    # stands (L1 already met: nothing moves)
    def testT13bOffTheSaddleUnchanged(self):
        sk = self._pair((18, 0), lengths=False, name="T13b")
        sk.addConstraint(C("Parallel", 1, 0))
        self._accepted(sk)
        self.assertAt(_ends(sk, 1)[1], 18, 0, 1e-9)

    # T7: both lines free (DoF > 0) with an unrelated free line: the pair solves, the other stays
    def testT7FreePairUnrelatedLineStays(self):
        sk = self._pair((10, 8), frame=False)
        other = sk.addGeometry(Part.LineSegment(V(30, 30, 0), V(40, 35, 0)))
        self.assertEqual(sk.solve(), 0)
        sk.addConstraint(C("Parallel", 1, 0))
        self._accepted(sk)
        self.assertFalse(sk.FullyConstrained)
        a0, b0 = _ends(sk, 0)
        a1, b1 = _ends(sk, 1)
        u, w = b0 - a0, b1 - a1
        self.assertLess(abs(u.x * w.y - u.y * w.x) / (u.Length * w.Length), 1e-9)
        self.assertAlmostEqual(u.Length, 10, delta=1e-7)
        self.assertAlmostEqual(w.Length, 8, delta=1e-7)
        self.assertLess((b0 - a1).Length, 1e-7)
        self.assertGreater(u.dot(w), 0)  # unfolded
        a2, b2 = _ends(sk, other)
        self.assertAt(a2, 30, 30, 1e-9)
        self.assertAt(b2, 40, 35, 1e-9)

    # T8: a Block'd line of the pair stays; only the other turns (onto the unfolded branch)
    def testT8BlockedLineStays(self):
        sk = self._pair((10, 8), frame=False)
        sk.addConstraint(C("Block", 1))
        self.assertEqual(sk.solve(), 0)
        sk.addConstraint(C("Parallel", 1, 0))
        self._accepted(sk)
        start, stop = _ends(sk, 1)
        self.assertAt(start, 10, 0)
        self.assertAt(stop, 10, 8)
        start, stop = _ends(sk, 0)
        self.assertAt(start, 10, -10)
        self.assertAt(stop, 10, 0)

    # T9: a source re-made (a Part Line recomputed from its parameters, a new shape each time)
    # turned 90: the stash is by geometry id
    def testT9RemadeSource(self):
        src = self.doc.addObject("Part::Line", "Src")
        src.X1, src.Y1, src.Z1, src.X2, src.Y2, src.Z2 = 0, 0, 0, 10, 0, 0
        sk = self.doc.addObject("Sketcher::SketchObject", "Ext")
        self.doc.recompute()
        sk.addExternal(src.Name, "Edge1")
        sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)))
        sk.addConstraint([C("Coincident", 0, 1, -3, 1), C("Parallel", 0, -3), C("Distance", 0, 10)])
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        src.X2, src.Y2 = 0, 10
        self.doc.recompute()
        self._accepted(sk)
        self.assertAt(_ends(sk, 0)[1], 0, 10)

    # T10: undo and redo of the add; save, reopen and recompute keep the geometry
    def testT10UndoRedoSaveReopen(self):
        self.doc.UndoMode = 1
        sk = self._pair((10, 8))
        self.doc.recompute()
        self.doc.openTransaction("Parallel")
        sk.addConstraint(C("Parallel", 1, 0))
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertAt(_ends(sk, 1)[1], 18, 0)
        self.doc.undo()
        self.doc.recompute()
        self.assertAt(_ends(sk, 1)[1], 10, 8)
        self.doc.redo()
        self.doc.recompute()
        self.assertAt(_ends(sk, 1)[1], 18, 0)
        path = os.path.join(tempfile.mkdtemp(), "saddle.FCStd")
        name = sk.Name
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)  # tearDown closes it
        try:
            s2 = self.doc.getObject(name)
            s2.touch()
            self.doc.recompute()
            self.assertEqual(s2.solve(), 0)
            self.assertAt(_ends(s2, 1)[1], 18, 0)
        finally:
            os.remove(path)
