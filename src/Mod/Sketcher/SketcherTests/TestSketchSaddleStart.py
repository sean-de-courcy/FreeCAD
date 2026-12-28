# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1455, saddle start; notes/sketcher-saddle-start-plan-1455.md in the ops repo):
# a line-line Parallel added between lines drawn exactly perpendicular (or a Perpendicular between
# lines drawn exactly parallel) starts on the saddle of its error. The diagnosis called the group
# conflicting and the sketch was solved around it, the line left as drawn; Onshape turns the line.
# The solve now retries from the line turned a right angle. Step 0 (sk14, 12-22): the conflict was
# named up to about 1e-12 rad off the right angle and solved from 1e-11 on. Designed geometry: two
# joined lines, the expected result defined by the constraints (angles 1e-9, lengths 1e-7).

import itertools
import math
import os
import subprocess
import sys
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


def _freecadCmd():
    names = ("FreeCADCmd.exe", "FreeCADCmd") if sys.platform == "win32" else ("FreeCADCmd",)
    if os.path.basename(sys.executable).lower().startswith("freecadcmd"):
        return sys.executable
    for folder in ("bin", "MacOS", ""):
        for name in names:
            path = os.path.join(App.getHomePath(), folder, name)
            if os.path.isfile(path):
                return path
    raise FileNotFoundError("FreeCADCmd next to " + App.getHomePath())


# T29's child: a bare Part edge turned before PartDesign is loaded, then a Pad's edge
_PART_EDGE_FIRST = """\
import os, sys, traceback
out = []
try:
    import FreeCAD as App
    from SketcherTests.TestSketchSaddleStart import C, TestSketchSaddleStart, _ends
    test = TestSketchSaddleStart("testT3ExternalTurn")
    test.setUp()
    src, sk = test._external()
    out.append("PartDesign first: %s" % ("PartDesign" in sys.modules))
    test._turn(src, 90)
    out.append("bare: %s" % ("Warning" in sk.State))
    profile, pad = test._pad()
    sk = test._onXZ(pad, (0, 0), (10, 0))
    test._hold(sk, (0, 0), (10, 0), 1, 1, C("Parallel", 0, -3))
    test._turnPad(profile, 90)
    end = _ends(sk, 0)[1]
    out.append("pad: %s %.6f %.6f" % ("Warning" in sk.State, end.x + 0.0, end.y + 0.0))
except Exception:
    out.append(traceback.format_exc())
with open(os.environ["SADDLE_START_TEST_OUT"], "w", encoding="utf-8") as fh:
    fh.write("\\n".join(out))
os._exit(0)
"""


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

    # T1: Parallel added between lines drawn perpendicular turns L1 to run as L0 is stored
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

    def _externalPair(self, *lines):
        """An external line (0,0)-(10,0) and joined lines, the first on its start, lengths held."""
        src = self.doc.addObject("Part::Feature", "Src")
        src.Shape = Part.LineSegment(V(0, 0, 0), V(10, 0, 0)).toShape()
        sk = self.doc.addObject("Sketcher::SketchObject", "Ext")
        self.doc.recompute()
        sk.addExternal(src.Name, "Edge1")
        for geo, (start, stop) in enumerate(lines):
            sk.addGeometry(Part.LineSegment(V(*start, 0), V(*stop, 0)))
            joint = (-3, 1) if geo == 0 else (geo - 1, 2)
            length = math.dist(start, stop)
            sk.addConstraint([C("Coincident", geo, 1, *joint), C("Distance", geo, length)])
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        return src, sk

    def _turn(self, src, deg):
        src.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), deg))
        self.doc.recompute()

    def _solvedAround(self, sk, *drawn):
        """The sketch is left as drawn, with the conflict named and the recompute's warning."""
        self.doc.recompute()
        self.assertTrue(sk.isValid())
        self.assertIn("Warning", sk.State)
        self.assertEqual(sk.solve(), -3)
        self.assertNotEqual(list(sk.ConflictingConstraints), [])
        for geo, (start, stop) in enumerate(drawn):
            self.assertAt(_ends(sk, geo)[0], *start)
            self.assertAt(_ends(sk, geo)[1], *stop)

    # T3: an external line of a bare Part shape, turned 90 or 270 degrees: which way Onshape would run
    # it is not known, so it is solved around with a warning, as in 2.4.0, never turned silently
    def testT3ExternalTurn(self):
        cases = (
            ("Parallel", 90, (10, 0)),
            ("Parallel", 270, (10, 0)),
            ("Perpendicular", 90, (0, 10)),
            ("Perpendicular", 270, (0, 10)),
        )
        for kind, deg, drawn in cases:
            with self.subTest(kind=kind, turn=deg):
                src, sk = self._external(kind)
                self._turn(src, deg)
                self._solvedAround(sk, ((0, 0), drawn))
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(src.Name)

    # T3b: the same for a constraint just added to an external line, in both orders, and for a
    # sketch pair whose turn would settle the external pair too
    def testT3bExternalJustAdded(self):
        for kind, drawn in (("Parallel", (0, 10)), ("Perpendicular", (10, 0))):
            for order in ((0, -3), (-3, 0)):
                with self.subTest(kind=kind, order=order):
                    src, sk = self._externalPair(((0, 0), drawn))
                    sk.addConstraint(C(kind, *order))
                    self._solvedAround(sk, ((0, 0), drawn))
                    self.doc.removeObject(sk.Name)
                    self.doc.removeObject(src.Name)
        up, along = ((0, 0), (0, 10)), ((0, 10), (8, 10))
        src, sk = self._externalPair(up, along)
        sk.addConstraint([C("Parallel", 0, -3), C("Parallel", 1, 0)])
        self._solvedAround(sk, up, along)

    # T3c: beside a constraint on an external line that is met, a sketch pair still turns
    def testT3cSketchPairBesideAMetExternal(self):
        src, sk = self._externalPair(((0, 0), (10, 0)), ((10, 0), (10, 8)))
        sk.addConstraint(C("Parallel", 0, -3))
        self.assertEqual(sk.solve(), 0)
        sk.addConstraint(C("Parallel", 1, 0))
        self._accepted(sk)
        self.assertAt(_ends(sk, 0)[1], 10, 0)
        self.assertAt(_ends(sk, 1)[1], 18, 0)

    # ---- external edges whose direction is known: a Pad's. The Pad stands on XY, the sketch on XZ, so
    # the profile's line (0,0)-(10,0), its copy on the far cap and the edge swept from its start all lie
    # in the sketch, and the Pad's turn about the origin turns them in it.

    @staticmethod
    def _rectangle(sketch, x0, x1, y1=10):
        """Four lines from (x0, 0) to (x1, y1): opposite sides run the same way, as in Onshape's
        rectangles (O3i); FreeCAD's tools draw them head to tail (T26d)"""
        corners = [(x0, 0), (x1, 0), (x1, y1), (x0, y1)]
        for i in range(4):
            a, b = corners[i], corners[(i + 1) % 4]
            if i > 1:
                a, b = b, a
            sketch.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)))

    def _pad(self, line=((0, 0), (10, 0)), cls="PartDesign::Pad", draw=None, **options):
        body = self.doc.addObject("PartDesign::Body", "Body")
        profile = body.newObject("Sketcher::SketchObject", "Profile")
        (x0, _), (x1, _) = line
        if draw:
            draw(profile)
        else:
            self._rectangle(profile, x0, x1)
        pad = body.newObject(cls, "Pad")
        pad.Profile = profile
        pad.Length = 10
        for name, value in options.items():
            setattr(pad, name, value)
        self.doc.recompute()
        self.assertTrue(pad.isValid(), pad.State)
        return profile, pad

    def _onXZ(self, source, start, stop):
        """A sketch on XZ with the edge of \a source from start to stop, in either direction."""
        sk = self.doc.addObject("Sketcher::SketchObject", "Ext")
        sk.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 90))
        self.doc.recompute()
        ends = [V(x, 0, z) for x, z in (start, stop)]
        for i, edge in enumerate(source.Shape.Edges):
            points = [v.Point for v in edge.Vertexes]
            if len(points) == 2 and any(
                (p - ends[0]).Length < 1e-6 and (q - ends[1]).Length < 1e-6
                for p, q in (points, points[::-1])
            ):
                sk.addExternal(source.Name, "Edge%d" % (i + 1))
                return sk
        self.fail("no edge %s to %s" % (start, stop))

    def _stored(self, sk, start, stop):
        g = sk.ExternalGeo[2]
        self.assertAt(g.StartPoint, *start)
        self.assertAt(g.EndPoint, *stop)

    def _turnPad(self, profile, deg):
        profile.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, -1, 0), deg))
        self.doc.recompute()

    def _hold(self, sk, start, stop, own, edge, *constraints, held=True):
        """One line from start to stop, its end \a own on the edge's end \a edge."""
        sk.addGeometry(Part.LineSegment(V(*start, 0), V(*stop, 0)))
        length = [C("Distance", 0, math.dist(start, stop))] if held else []
        sk.addConstraint([C("Coincident", 0, own, -3, edge)] + length)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        for constraint in constraints:
            sk.addConstraint(constraint)
        self.doc.recompute()

    # T3p, T23 (O3a, O3c): the line follows the edge's direction, however the line was drawn: a Parallel
    # with it, a Perpendicular so that cross(First, Second) > 0. On the near cap (the sketch line itself)
    # and the far one (its copy), 10 up, and from the profile sketch as the source
    def testT23PadEdgeTurned(self):
        along, back, up = ((0, 0), (10, 0)), ((10, 0), (0, 0)), ((0, 0), (0, 10))
        rows = (
            (along, 1, 1, ("Parallel", 0, -3), 90, ((0, 0), (0, 10))),
            (along, 1, 1, ("Parallel", -3, 0), 270, ((0, 0), (0, -10))),
            (up, 1, 1, ("Perpendicular", 0, -3), 90, ((0, 0), (10, 0))),
            (up, 1, 1, ("Perpendicular", 0, -3), 270, ((0, 0), (-10, 0))),
            (up, 1, 1, ("Perpendicular", -3, 0), 90, ((0, 0), (-10, 0))),
            (up, 1, 1, ("Perpendicular", -3, 0), 270, ((0, 0), (10, 0))),
            (back, 2, 1, ("Parallel", 0, -3), 90, ((0, -10), (0, 0))),
            (back, 2, 1, ("Parallel", -3, 0), 90, ((0, -10), (0, 0))),
            (back, 2, 1, ("Parallel", 0, -3), 270, ((0, 10), (0, 0))),
            (((10, 0), (3, 0)), 1, 2, ("Parallel", 0, -3), 90, ((0, 10), (0, 17))),
            (((10, 0), (3, 0)), 1, 2, ("Parallel", 0, -3), 270, ((0, -10), (0, -17))),
        )
        for kind in ("cap", "sketch"):
            for (start, stop), own, edge, constraint, deg, want in rows:
                with self.subTest(source=kind, drawn=(start, stop), constraint=constraint, turn=deg):
                    profile, pad = self._pad()
                    sk = self._onXZ(pad if kind == "cap" else profile, (0, 0), (10, 0))
                    self._stored(sk, (0, 0), (10, 0))
                    self._hold(sk, start, stop, own, edge, C(*constraint))
                    self._turnPad(profile, deg)
                    self._accepted(sk)
                    self._assertLines(sk, want)
        # the far cap's copy, (0,10)-(10,10): turned 90 about the origin it runs (-10,0)-(-10,10)
        profile, pad = self._pad()
        sk = self._onXZ(pad, (0, 10), (10, 10))
        self._hold(sk, (0, 10), (10, 10), 1, 1, C("Parallel", 0, -3))
        self._turnPad(profile, 90)
        self._accepted(sk)
        self._assertLines(sk, ((-10, 0), (-10, 10)))
        # a profile line drawn the other way: the edge runs back, and so does the line
        profile, pad = self._pad(((10, 0), (0, 0)))
        sk = self._onXZ(pad, (0, 0), (10, 0))
        self._stored(sk, (10, 0), (0, 0))
        self._hold(sk, (0, 0), (10, 0), 1, 2, C("Parallel", 0, -3))
        self._turnPad(profile, 90)
        self._accepted(sk)
        self._assertLines(sk, ((0, 0), (0, -10)))

    # T23b: off the right angle the nearer branch, as before
    def testT23bOffTheRightAngle(self):
        r = 10 * math.sqrt(0.5)
        for deg, want in ((45, (r, r)), (135, (r, -r)), (180, (10, 0))):
            with self.subTest(turn=deg):
                profile, pad = self._pad()
                sk = self._onXZ(pad, (0, 0), (10, 0))
                self._hold(sk, (10, 0), (0, 0), 2, 1, C("Parallel", 0, -3))
                self._turnPad(profile, deg)
                self._accepted(sk)
                self._assertLines(sk, (want, (0, 0)))

    # T23c (R2): the same with the length free: the line turns and keeps its length
    def testT23cFreeLength(self):
        for deg, want in ((90, (0, 10)), (270, (0, -10))):
            with self.subTest(turn=deg):
                profile, pad = self._pad()
                sk = self._onXZ(pad, (0, 0), (10, 0))
                self._hold(sk, (0, 0), (10, 0), 1, 1, C("Parallel", 0, -3), held=False)
                self._turnPad(profile, deg)
                self._accepted(sk)
                self._assertLines(sk, ((0, 0), want))

    # T24 (O3e, O3f): the edge swept from a corner is stored up the extrude and runs down it in Onshape,
    # so a Parallel ends against the stored line and a Perpendicular on the other side. Just added and
    # turned, the line drawn from the edge's start and to it
    def testT24SweptEdge(self):
        edge = ((0, 0), (0, 10))
        out, into = ((0, 0), (10, 0)), ((10, 0), (0, 0))
        added = (
            (out, 1, ("Parallel", 0, -3), ((0, 0), (0, -10))),
            (out, 1, ("Parallel", -3, 0), ((0, 0), (0, -10))),
            (into, 2, ("Parallel", 0, -3), ((0, 10), (0, 0))),
            (edge, 1, ("Perpendicular", 0, -3), ((0, 0), (-10, 0))),
            (edge, 1, ("Perpendicular", -3, 0), ((0, 0), (10, 0))),
        )
        for (start, stop), own, constraint, want in added:
            with self.subTest(drawn=(start, stop), constraint=constraint):
                _, pad = self._pad()
                sk = self._onXZ(pad, *edge)
                self._stored(sk, *edge)
                self._hold(sk, start, stop, own, 1, C(*constraint))
                self._accepted(sk)
                self._assertLines(sk, want)
        for deg, want in ((90, (10, 0)), (270, (-10, 0))):
            with self.subTest(turn=deg):
                profile, pad = self._pad()
                sk = self._onXZ(pad, *edge)
                self._hold(sk, *edge, 1, 1, C("Parallel", 0, -3))
                self._turnPad(profile, deg)
                self._accepted(sk)
                self._assertLines(sk, ((0, 0), want))

    # T24b: the source's Body turned about the origin, the sketch outside it, the Body or its Pad as the
    # source: the stored line and Onshape's side turn with it (review, PR 1)
    def testT24bTurnedBody(self):
        rows = ((((0, 0), (10, 0)), 1), (((0, 0), (0, 10)), -1))
        for deg in (90, 180, 270):
            for edge, sense in rows:
                for whole in (False, True):
                    with self.subTest(turn=deg, edge=edge, body=whole):
                        _, pad = self._pad()
                        body = pad.getParentGeoFeatureGroup()
                        body.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, -1, 0), deg))
                        self.doc.recompute()
                        index = [
                            i
                            for i, e in enumerate(pad.Shape.Edges)
                            if all(
                                min((v.Point - V(x, 0, z)).Length for x, z in edge) < 1e-6
                                for v in e.Vertexes
                            )
                        ]
                        self.assertEqual(len(index), 1)
                        if whole:
                            want = pad.Shape.Edges[index[0]].copy()
                            want.Placement = body.Placement.multiply(want.Placement)
                            index = [
                                i
                                for i, e in enumerate(body.Shape.Edges)
                                if (e.CenterOfMass - want.CenterOfMass).Length < 1e-6
                            ]
                        sk = self.doc.addObject("Sketcher::SketchObject", "Ext")
                        sk.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 90))
                        self.doc.recompute()
                        sk.addExternal((body if whole else pad).Name, "Edge%d" % (index[0] + 1))
                        t = math.radians(deg)
                        u = V(edge[1][0], edge[1][1], 0)
                        u = V(
                            u.x * math.cos(t) - u.y * math.sin(t),
                            u.x * math.sin(t) + u.y * math.cos(t),
                            0,
                        )
                        self._stored(sk, (0, 0), (u.x, u.y))
                        self._hold(sk, (0, 0), (-u.y, u.x), 1, 1, C("Parallel", 0, -3))
                        self._accepted(sk)
                        self._assertLines(sk, ((0, 0), (sense * u.x, sense * u.y)))

    # T25: the same on a Pad turned over, a two-sided and a symmetric one, and on a Pocket's edge: the
    # line ends against the stored edge
    def testT25SweptEdgeOfOtherPrisms(self):
        def pocket():
            _, pad = self._pad(((-10, 0), (20, 0)), Reversed=True)
            body = pad.getParentGeoFeatureGroup()
            profile = body.newObject("Sketcher::SketchObject", "Hole")
            corners = [(0, 0), (5, 0), (5, 5), (0, 5)]
            for i in range(4):
                a, b = corners[i], corners[(i + 1) % 4]
                profile.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)))
            profile.Placement = App.Placement(V(0, 2, 0), App.Rotation())
            cut = body.newObject("PartDesign::Pocket", "Pocket")
            cut.Profile = profile
            cut.Length = 6
            self.doc.recompute()
            self.assertTrue(cut.isValid(), cut.State)
            return cut

        cases = (
            ("reversed", lambda: self._pad(Reversed=True)[1], 0, (0, -10), 0),
            ("two sides", lambda: self._pad(SideType="Two sides", Length2=4)[1], -4, (0, 10), 0),
            ("symmetric", lambda: self._pad(SideType="Symmetric")[1], -5, (0, 5), 0),
            ("pocket", pocket, 0, (0, -6), 2),
        )
        for name, make, low, high, y in cases:
            with self.subTest(prism=name):
                source = make()
                sk = self.doc.addObject("Sketcher::SketchObject", "Ext")
                sk.Placement = App.Placement(V(0, y, 0), App.Rotation(V(1, 0, 0), 90))
                ends = [V(0, y, low), V(0, y, high[1])]
                index = [
                    i
                    for i, e in enumerate(source.Shape.Edges)
                    if all(min((v.Point - p).Length for p in ends) < 1e-6 for v in e.Vertexes)
                ]
                self.assertEqual(len(index), 1)
                self.doc.recompute()
                sk.addExternal(source.Name, "Edge%d" % (index[0] + 1))
                edge = sk.ExternalGeo[2]
                x, z = edge.StartPoint.x, edge.StartPoint.y
                self._hold(sk, (x, z), (x + 10, z), 1, 1, C("Parallel", 0, -3))
                self._accepted(sk)
                a, b = _ends(sk, 0)
                self.assertAt(a, x, z)
                self.assertLess((b - a).dot(edge.EndPoint - edge.StartPoint), 0)
                self.assertAlmostEqual((b - a).Length, 10, delta=1e-7)

    # T26: an edge whose direction in Onshape is not known keeps the line as drawn, with the warning: a
    # drafted Pad's, one along a custom direction, a fillet's, a loft's cap on a sketch line
    def testT26UnknownEdges(self):
        def fillet():
            _, pad = self._pad()
            made = pad.getParentGeoFeatureGroup().newObject("PartDesign::Fillet", "Fillet")
            corner = [
                i
                for i, e in enumerate(pad.Shape.Edges)
                if all(abs(v.X) < 1e-6 and abs(v.Y) < 1e-6 for v in e.Vertexes)
            ]
            made.Base = (pad, ["Edge%d" % (corner[0] + 1)])
            made.Radius = 2
            self.doc.recompute()
            self.assertTrue(made.isValid(), made.State)
            return made

        def loft():
            body = self.doc.addObject("PartDesign::Body", "Body")
            profiles = []
            for z in (0, 10):
                profile = body.newObject("Sketcher::SketchObject", "Section")
                self._rectangle(profile, 0, 10)
                profile.Placement = App.Placement(V(0, 0, z), App.Rotation())
                profiles.append(profile)
            made = body.newObject("PartDesign::AdditiveLoft", "Loft")
            made.Profile = profiles[0]
            made.Sections = [profiles[1]]
            self.doc.recompute()
            self.assertTrue(made.isValid(), made.State)
            return made

        def mirrored():
            # the near cap's edge and its image are one edge, named after the profile's line and
            # running against it
            _, pad = self._pad()
            body = pad.getParentGeoFeatureGroup()
            made = body.newObject("PartDesign::Mirrored", "Mirrored")
            made.Originals = [pad]
            made.MirrorPlane = (body.Origin.OriginFeatures[5], [""])
            made.Refine = True
            body.Tip = made
            self.doc.recompute()
            self.assertTrue(made.isValid(), made.State)
            return made

        def partMirror():
            _, pad = self._pad()
            made = self.doc.addObject("Part::Mirroring", "Mirror")
            made.Source = pad.getParentGeoFeatureGroup()
            made.Normal = V(1, 0, 0)
            self.doc.recompute()
            self.assertTrue(made.isValid(), made.State)
            return made

        def symmetricPocket():
            _, pad = self._pad(((-10, 0), (20, 0)), SideType="Symmetric", Length=40)
            body = pad.getParentGeoFeatureGroup()
            profile = body.newObject("Sketcher::SketchObject", "Hole")
            corners = [(0, 0), (5, 0), (5, 5), (0, 5)]
            for i in range(4):
                a, b = corners[i], corners[(i + 1) % 4]
                profile.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)))
            cut = body.newObject("PartDesign::Pocket", "Pocket")
            cut.Profile = profile
            cut.SideType = "Symmetric"
            cut.Length = 60
            self.doc.recompute()
            self.assertTrue(cut.isValid(), cut.State)
            return cut

        cases = (
            ("mirrored, refined", mirrored, (-10, 0), (10, 0)),
            ("Part mirror", partMirror, (-10, 0), (0, 0)),
            ("symmetric pocket", symmetricPocket, (0, -20), (0, 20)),
            ("taper", lambda: self._pad(TaperAngle=5)[1], (0, 0), (10, 0)),
            (
                "custom",
                lambda: self._pad(UseCustomVector=True, Direction=V(0, 0, 1))[1],
                (0, 0),
                (0, 10),
            ),
            ("fillet", fillet, (2, 0), (2, 10)),
            ("loft", loft, (0, 0), (10, 0)),
        )
        for name, make, start, stop in cases:
            with self.subTest(edge=name):
                sk = self._onXZ(make(), start, stop)
                edge = sk.ExternalGeo[2]
                a, b = edge.StartPoint, edge.EndPoint
                across = V(-(b - a).y, (b - a).x, 0)
                p, q = (a.x, a.y), (a.x + across.x, a.y + across.y)
                self._hold(sk, p, q, 1, 1, C("Parallel", 0, -3))
                self._solvedAround(sk, (p, q))

    # T26d (O3i): a rectangle drawn head to tail, as FreeCAD's tools draw it, either way round and its
    # corners rounded or not: which of its sides run as Onshape's is not known. The same lines with one
    # more corner are a drawn outline: known
    @staticmethod
    def _outline(points, rounded=0):
        def draw(profile):
            count = len(points)
            for i in range(count):
                a, b = V(*points[i], 0), V(*points[(i + 1) % count], 0)
                c = V(*points[(i + 2) % count], 0)
                u, w = (b - a).normalize() * rounded, (c - b).normalize() * rounded
                profile.addGeometry(Part.LineSegment(a + u, b - u))
                if rounded:
                    middle = b - u + w + (u - w) * math.sqrt(0.5)
                    profile.addGeometry(Part.Arc(b - u, middle, b + w))

        return draw

    def testT26dLoopedRectangle(self):
        loop = [(0, 0), (10, 0), (10, 10), (0, 10)]
        cases = (
            ("loop", loop, 0, (0, 0), (10, 0), 0),
            ("clockwise", loop[::-1], 0, (0, 0), (10, 0), 0),
            ("rounded", loop, 2, (2, 0), (8, 0), 0),
            ("rounded, clockwise", loop[::-1], 2, (2, 0), (8, 0), 0),
            ("L", [(0, 0), (10, 0), (10, 10), (5, 10), (5, 5), (0, 5)], 0, (0, 0), (10, 0), 1),
        )
        for name, points, rounded, start, stop, sense in cases:
            for source in ("cap", "copy", "sketch"):
                with self.subTest(profile=name, source=source):
                    profile, pad = self._pad(draw=self._outline(points, rounded))
                    z = 10 if source == "copy" else 0
                    sk = self._onXZ(
                        profile if source == "sketch" else pad, (start[0], z), (stop[0], z)
                    )
                    edge = sk.ExternalGeo[2]
                    a, u = edge.StartPoint, edge.EndPoint - edge.StartPoint
                    p, q = (a.x, a.y), (a.x - u.y, a.y + u.x)
                    self._hold(sk, p, q, 1, 1, C("Parallel", 0, -3))
                    if sense:
                        self._accepted(sk)
                        self._assertLines(sk, (p, (a.x + u.x, a.y + u.y)))
                    else:
                        self._solvedAround(sk, (p, q))
        # turned with the Pad: as drawn, with the warning. An edge swept from a corner is known still
        for deg in (90, 270):
            with self.subTest(turn=deg):
                profile, pad = self._pad(draw=self._outline(loop))
                sk = self._onXZ(pad, (0, 0), (10, 0))
                self._hold(sk, (0, 0), (10, 0), 1, 1, C("Parallel", 0, -3))
                self._turnPad(profile, deg)
                self._solvedAround(sk, ((0, 0), (10, 0)))
        _, pad = self._pad(draw=self._outline(loop))
        sk = self._onXZ(pad, (0, 0), (0, 10))
        self._hold(sk, (0, 0), (10, 0), 1, 1, C("Parallel", 0, -3))
        self._accepted(sk)
        self._assertLines(sk, ((0, 0), (0, -10)))

    # T26c: a line held to an edge that is known and to one that is not: not turned
    def testT26cKnownBesideUnknown(self):
        _, pad = self._pad()
        sk = self._onXZ(pad, (0, 0), (10, 0))
        bare = self.doc.addObject("Part::Feature", "Bare")
        bare.Shape = Part.LineSegment(V(0, 0, 20), V(10, 0, 20)).toShape()
        sk.addExternal(bare.Name, "Edge1")
        self._hold(sk, (0, 0), (0, 10), 1, 1, C("Parallel", 0, -4), C("Parallel", 0, -3))
        self._solvedAround(sk, ((0, 0), (0, 10)))

    # T26b: a line with another hung on it is not turned alone on an edge: Onshape carries both, a
    # single turn could mirror the second one silently. Solved around with the warning
    def testT26bHungLineIsNotTurned(self):
        for deg in (90, 270):
            with self.subTest(turn=deg):
                profile, pad = self._pad()
                sk = self._onXZ(pad, (0, 0), (10, 0))
                self._hold(sk, (0, 0), (10, 0), 1, 1, C("Parallel", 0, -3))
                sk.addGeometry(Part.LineSegment(V(10, 0, 0), V(10, 6, 0)))
                sk.addConstraint(
                    [C("Coincident", 1, 1, 0, 2), C("Perpendicular", 1, 0), C("Distance", 1, 6)]
                )
                self._accepted(sk)
                self._turnPad(profile, deg)
                self._solvedAround(sk, ((0, 0), (10, 0)), ((10, 0), (10, 6)))

    # ---- ops#1486: a line on the used edge's FAR end, which the turn takes 14 mm away. E runs
    # (0,0)-(10,0), its source turns 90 or 270 about the origin

    def _farLine(self, source, kind, length, order="FPD", *more):
        """A line from E's far end, back along E (or up from it for a Perpendicular), with its tie F, its
        pair P and its length D added in this order; its source's turn, and the sketch"""
        if source == "part":
            src = self.doc.addObject("Part::Feature", "Src")
            src.Shape = Part.LineSegment(V(0, 0, 0), V(10, 0, 0)).toShape()
            sk = self.doc.addObject("Sketcher::SketchObject", "Ext")
            self.doc.recompute()
            sk.addExternal(src.Name, "Edge1")
            turn = lambda deg: self._turn(src, deg)
        else:
            loop = [(0, 0), (10, 0), (10, 10), (0, 10)]
            draw = self._outline(loop) if source == "loop" else None
            profile, pad = self._pad(draw=draw)
            sk = self._onXZ(pad, (0, 0), (10, 0))
            turn = lambda deg: self._turnPad(profile, deg)
        self._stored(sk, (0, 0), (10, 0))
        stop = V(10 - length, 0, 0) if kind[0] == "Parallel" else V(10, length, 0)
        sk.addGeometry(Part.LineSegment(V(10, 0, 0), stop))
        parts = {
            "F": C("Coincident", 0, 1, -3, 2),
            "P": C(*kind),
            "D": C("Distance", 0, length),
        }
        for letter in order:
            sk.addConstraint(parts[letter])
        for geo, constraints in more:
            sk.addGeometry(geo)
            sk.addConstraint(constraints)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertTrue(sk.isValid())
        self.assertNotIn("Warning", sk.State)
        return turn, sk

    _along = ("Parallel", 0, -3)
    _edgeFirst = ("Perpendicular", -3, 0)
    _lineFirst = ("Perpendicular", 0, -3)

    def _again(self, sk):
        sk.touch()
        self.doc.recompute()

    def _staysAround(self, sk, *lines):
        """The pair is left out with its warning, at every recompute, and the lines are there."""
        for _ in range(3):
            self.assertIn("Warning", sk.State)
            self.assertIn("Sketch could not be solved", sk.getStatusString())
            self._assertLines(sk, *lines)
            self._again(sk)

    # T30: E's direction is known: the line follows it whatever its length and the order its constraints
    # came in, and stays (Onshape O2a, O3a)
    def testT30FarEndFollowsTheEdge(self):
        for kind, want in (
            (self._along, lambda n: (0, 10 + n)),
            (self._edgeFirst, lambda n: (-n, 10)),
            (self._lineFirst, lambda n: (n, 10)),
        ):
            for length in (3, 6, 10):
                for order in itertools.permutations("DFP") if length == 10 else ("DFP", "FPD"):
                    for deg, s in ((90, 1), (270, -1)):
                        with self.subTest(kind=kind, length=length, order=order, turn=deg):
                            turn, sk = self._farLine("cap", kind, length, order)
                            turn(deg)
                            x, y = want(length)
                            for _ in range(2):
                                self._accepted(sk)
                                self.assertNotIn("Warning", sk.State)
                                self._assertLines(sk, ((0, 10 * s), (x * s, y * s)))
                                self._again(sk)

    # T31: E's direction is not known, and the turn leaves a conflict: the line goes along with its tied
    # end, not turned, and the warning stays until the user settles it. (The old solve tilted the line:
    # the next recompute turned it to one side, silently.) A new length is taken
    def testT31UnknownEdgeKeepsTheWarning(self):
        for source in ("part", "loop"):
            for kind, way in ((self._along, V(-1, 0, 0)), (self._edgeFirst, V(0, 1, 0))):
                for order in itertools.permutations("DFP"):
                    for deg, s in ((90, 1), (270, -1)):
                        with self.subTest(source=source, kind=kind, order=order, turn=deg):
                            turn, sk = self._farLine(source, kind, 6, order)
                            turn(deg)
                            start = V(0, 10 * s, 0)
                            stop = start + way * 6
                            self._staysAround(sk, ((start.x, start.y), (stop.x, stop.y)))
                            sk.setDatum(order.index("D"), 12)
                            self.doc.recompute()
                            stop = start + way * 12
                            self._staysAround(sk, ((start.x, start.y), (stop.x, stop.y)))

    # T31b: an oblique edge, near the origin and far from it, short lines and long ones
    def testT31bObliqueEdge(self):
        c, s = math.cos(math.radians(37)), math.sin(math.radians(37))
        for x, y in ((0, 0), (1000, -700)):
            for length in (0.1, 10):
                with self.subTest(at=(x, y), length=length):
                    a, b = V(x, y, 0), V(x + 10 * c, y + 10 * s, 0)
                    src = self.doc.addObject("Part::Feature", "Src")
                    src.Shape = Part.LineSegment(a, b).toShape()
                    sk = self.doc.addObject("Sketcher::SketchObject", "Ext")
                    self.doc.recompute()
                    sk.addExternal(src.Name, "Edge1")
                    back = V(-c, -s, 0) * length
                    sk.addGeometry(Part.LineSegment(b, b + back))
                    sk.addConstraint([C("Distance", 0, length), C("Coincident", 0, 1, -3, 2)])
                    sk.addConstraint(C(*self._along))
                    self.doc.recompute()
                    self.assertNotIn("Warning", sk.State)
                    tip = V(x - 10 * s, y + 10 * c, 0)
                    turned = App.Rotation(V(0, 0, 1), 90)
                    src.Placement = App.Placement(a - turned.multVec(a), turned)
                    self.doc.recompute()
                    stop = tip + back
                    self._staysAround(sk, ((tip.x, tip.y), (stop.x, stop.y)))

    # T31c: undo, redo, and a file saved in that state
    def testT31cUndoRedoSaveReopen(self):
        self.doc.UndoMode = 1
        turn, sk = self._farLine("part", self._along, 6)
        self.doc.openTransaction("Turn")
        turn(90)
        self.doc.commitTransaction()
        there = ((0, 10), (-6, 10))
        self._staysAround(sk, there)
        self.doc.undo()
        self.doc.recompute()
        self._assertLines(sk, ((10, 0), (4, 0)))
        self.assertNotIn("Warning", sk.State)
        self.doc.redo()
        self._again(sk)
        self._staysAround(sk, there)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "far.FCStd")
            name = sk.Name
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)  # tearDown closes it
            sk = self.doc.getObject(name)
            self._again(sk)
            self._staysAround(sk, there)

    # T32: E's direction is known, but another line hangs on the line: neither is turned alone (T26b).
    # Both go along with the tied end and the warning stays. (They tilted, then folded over, silently)
    def testT32HungLineGoesAlong(self):
        for deg, s in ((90, 1), (270, -1)):
            with self.subTest(turn=deg):
                hung = (
                    Part.LineSegment(V(0, 0, 0), V(0, 6, 0)),
                    [C("Coincident", 1, 1, 0, 2), C("Perpendicular", 1, 0), C("Distance", 1, 6)],
                )
                turn, sk = self._farLine("cap", self._along, 10, "FPD", hung)
                turn(deg)
                y = 10 * s
                self._staysAround(sk, ((0, y), (-10, y)), ((-10, y), (-10, y + 6)))

    # T32b: the same through another line's end on E's far vertex, the tie written edge first, and with an
    # arc joined by a Tangent
    def testT32bTiedThroughAnotherLine(self):
        turn, sk = self._farLine("part", self._along, 6, "PD")
        sk.addGeometry(Part.LineSegment(V(10, -5, 0), V(10, 0, 0)))
        sk.addConstraint([C("Coincident", 0, 1, 1, 2), C("Coincident", -3, 2, 1, 2)])
        self.doc.recompute()
        turn(90)
        for _ in range(3):
            self.assertIn("Sketch could not be solved", sk.getStatusString())
            self.assertAt(_ends(sk, 0)[0], 0, 10)
            self.assertAt(_ends(sk, 0)[1], -6, 10)
            self._again(sk)

    def testT32cTangentArcGoesAlong(self):
        circle = Part.Circle(V(4, 2, 0), V(0, 0, 1), 2)
        arc = Part.ArcOfCircle(circle, math.pi, 1.5 * math.pi)  # from (2,2) to (4,0)
        more = (arc, [C("Tangent", 1, 2, 0, 2), C("Radius", 1, 2)])
        turn, sk = self._farLine("part", self._along, 6, "FPD", more)
        turn(90)
        for _ in range(3):
            self.assertIn("Sketch could not be solved", sk.getStatusString())
            self.assertAt(_ends(sk, 0)[0], 0, 10)
            self.assertAt(_ends(sk, 0)[1], -6, 10)
            self.assertAt(_ends(sk, 1)[1], -6, 10)
            self._again(sk)

    # T33: E's direction is not known and the solve finds no conflict to name (the line as long as E, its
    # length added last): it lands on a side by chance. Said, and still said at the next recomputes
    def testT33GuessedSideIsTold(self):
        for source in ("part", "loop"):
            for kind in (self._along, self._edgeFirst):
                for deg in (90, 270):
                    with self.subTest(source=source, kind=kind, turn=deg):
                        turn, sk = self._farLine(source, kind, 10, "FPD")
                        turn(deg)
                        self.assertEqual(sk.solve(), 0)
                        self.assertIn("Warning", sk.State)
                        self.assertIn("Edge1 turned a right angle", sk.getStatusString())
                        self.assertIn("ExternalEdge1. It could have", sk.getStatusString())
                        there = _ends(sk, 0)
                        text = sk.getStatusString()
                        for _ in range(2):
                            self._again(sk)
                            self.assertTrue(sk.isValid())
                            self.assertEqual(sk.getStatusString(), text)
                            self.assertEqual(text.count("turned a right angle"), 1)
                        for before, after in zip(there, _ends(sk, 0)):
                            self.assertAt(after, before.x, before.y)

    # T33b: known, no conflict to name, and a line hung on it, so it is not turned alone: told
    def testT33bAgainstAKnownEdgeIsTold(self):
        turn, sk = self._farLine("cap", self._along, 10, "FP")
        sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(0, 6, 0)))
        sk.addConstraint([C("Coincident", 1, 1, 0, 2), C("Perpendicular", 1, 0), C("Distance", 1, 6)])
        sk.addConstraint(C("Distance", 0, 10))
        self.doc.recompute()
        turn(90)
        a, b = _ends(sk, 0)
        self.assertAt(a, 0, 10)
        if abs(b.x) < 1e-7:  # turned: against the edge, or it needs no word
            self.assertAt(b, 0, 0)
            self.assertIn("but runs against that edge", sk.getStatusString())
        else:
            self._staysAround(sk, ((0, 10), (-10, 10)), ((-10, 10), (-10, 16)))

    # ---- ops#1486: the mark of a line turned to a guessed side stays until it is seen to

    _told = "Edge1 turned a right angle to be parallel to ExternalEdge1. It could have"

    def _guessed(self, *more):
        """T33's line from a Part edge, turned 90 to a guessed side: marked"""
        turn, sk = self._farLine("part", self._along, 10, "FPD", *more)
        turn(90)
        self._marked(sk)
        return turn, sk

    def _marked(self, sk, text=None):
        self.assertTrue(sk.isValid())
        self.assertIn("Warning", sk.State)
        self.assertEqual(sk.getStatusString().count(text or self._told), 1, sk.getStatusString())
        self.assertIn(True, [c.Turned for c in sk.Constraints])

    def _unmarked(self, sk):
        self.assertTrue(sk.isValid())
        self.assertNotIn("Warning", sk.State)
        self.assertNotIn(True, [c.Turned for c in sk.Constraints])

    def _reopened(self, sk):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "turned.FCStd")
            name = sk.Name
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)  # tearDown closes it
            return self.doc.getObject(name)

    # T35: through a save and a reopen, twice; a sketch in which nothing turned saves nothing new
    def testT35MarkIsSaved(self):
        _, sk = self._farLine("part", self._along, 10, "FPD")
        self.assertNotIn(b"Turned=", sk.dumpPropertyContent("Constraints", Compression=0))
        self.doc.removeObject(sk.Name)
        _, sk = self._guessed()
        there = _ends(sk, 0)
        for _ in range(2):
            sk = self._reopened(sk)
            self._again(sk)
            self._marked(sk)
            for before, after in zip(there, _ends(sk, 0)):
                self.assertAt(after, before.x, before.y)

    # T36: the source back at its old place: the mark goes when the line is back too, and stays when it
    # landed on the other side. After a reopen the old directions are not known: it stays
    def testT36SourceGoesBack(self):
        turn, sk = self._guessed()
        turn(0)
        self.assertTrue(sk.isValid())
        a, b = _ends(sk, 0)
        self.assertAt(a, 10, 0)
        if b.x < 10:
            self._unmarked(sk)
        else:
            self._marked(sk)
        turn, sk = self._guessed()
        name = self.doc.getObject("Src001").Name
        sk = self._reopened(sk)
        self._turn(self.doc.getObject(name), 0)
        self._marked(sk)

    # T37: Undo takes the mark off with the turn, Redo puts it back
    def testT37UndoRedo(self):
        self.doc.UndoMode = 1
        turn, sk = self._farLine("part", self._along, 10, "FPD")
        self.doc.openTransaction("Turn")
        turn(90)
        self.doc.commitTransaction()
        self._marked(sk)
        self.doc.undo()
        self._again(sk)
        self._unmarked(sk)
        self.doc.redo()
        self._again(sk)
        self._marked(sk)

    # T38: an edit of the line or of its constraint ends it; one elsewhere in the sketch doesn't, and the
    # text has the line's new number
    def testT38EditsThatEndIt(self):
        def drag(sk):
            end = _ends(sk, 0)[1]
            sk.moveGeometry(0, 2, end)  # raises if it is refused

        def switchOffAndOn(sk):
            sk.toggleActive(1)
            sk.toggleActive(1)

        def accept(sk):
            self.assertEqual(sk.getTurnedConstraints(), [1])
            with self.assertRaises(ValueError):
                sk.acceptTurnedConstraints([1, 99])
            self.assertEqual(sk.getTurnedConstraints(), [1])
            sk.acceptTurnedConstraints([1])

        def delete(sk):
            sk.delConstraint(1)

        for edit in (drag, switchOffAndOn, accept, delete):
            with self.subTest(edit=edit.__name__):
                _, sk = self._guessed()
                edit(sk)
                self.doc.recompute()
                self._unmarked(sk)
                self._again(sk)
                self._unmarked(sk)

    def testT38bEditsElsewhere(self):
        _, sk = self._guessed()
        sk.addGeometry(Part.LineSegment(V(20, 20, 0), V(30, 25, 0)))
        sk.addConstraint(C("Distance", 1, 12))
        self.doc.recompute()
        self._marked(sk)
        sk.setDatum(sk.ConstraintCount - 1, 15)
        self.doc.recompute()
        self._marked(sk)
        sk.moveGeometry(1, 2, V(33, 27, 0))  # raises if it is refused
        self.doc.recompute()
        self._marked(sk)
        sk.delGeometry(1)
        self.doc.recompute()
        self._marked(sk)

    # T41 (ops#1551): a figure that comes back brings its mark, unless that was accepted
    def testT41MarkComesBackWithItsFigure(self):
        turn, sk = self._guessed()
        there = _ends(sk, 0)
        for _ in range(2):
            turn(0)
            self._unmarked(sk)
            for got, x in zip(_ends(sk, 0), (10, 0)):
                self.assertAt(got, x, 0)
            turn(90)
            self._marked(sk)
            for got, want in zip(_ends(sk, 0), there):
                self.assertAt(got, want.x, want.y)
            self._again(sk)
            self._marked(sk)

    def testT41bAcceptedMarkStaysAway(self):
        for returned in (False, True):
            with self.subTest(returned=returned):
                turn, sk = self._guessed()
                there = _ends(sk, 0)
                if returned:
                    turn(0)
                    turn(90)
                    self._marked(sk)
                sk.acceptTurnedConstraints(sk.getTurnedConstraints())
                self.doc.recompute()
                self._unmarked(sk)
                turn(0)
                turn(90)
                self._unmarked(sk)
                for got, want in zip(_ends(sk, 0), there):
                    self.assertAt(got, want.x, want.y)

    def testT41dUndoneAcceptance(self):
        """a returned figure's mark is accepted: undone it is marked, done again it is not, at each recompute"""
        for recomputed in (True, False):
            with self.subTest(recomputed=recomputed):
                turn, sk = self._guessed()
                turn(0)
                turn(90)
                self._marked(sk)
                self.doc.UndoMode = 1
                self.doc.openTransaction("Accept")
                sk.acceptTurnedConstraints(sk.getTurnedConstraints())
                if recomputed:
                    self.doc.recompute()
                self.doc.commitTransaction()
                for step, check in (
                    (self.doc.undo, self._marked),
                    (self.doc.redo, self._unmarked),
                    (self.doc.undo, self._marked),
                ):
                    step()
                    for _ in range(2):
                        self._again(sk)
                        check(sk)
                self.doc.UndoMode = 0

    def testT41cAcceptedAtAnotherValue(self):
        """marked at two radii of a circle beside it, accepted at the second: gone at the first too"""
        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                _, sk = self._guessed()
                sk.addGeometry(Part.Circle(V(30, 30, 0), V(0, 0, 1), 3))
                radius = sk.addConstraint(C("Radius", 1, 3))
                self.doc.recompute()
                self._marked(sk)
                sk.setDatum(radius, 4)
                self.doc.recompute()
                self._marked(sk)
                if accepted:
                    sk.acceptTurnedConstraints(sk.getTurnedConstraints())
                sk.setDatum(radius, 3)
                self.doc.recompute()
                (self._unmarked if accepted else self._marked)(sk)

    # T39: two lines on one edge have a mark each; the text follows the line's number
    def testT39TwoLinesOnOneEdge(self):
        second = (
            Part.LineSegment(V(10, 0, 0), V(0, 0, 0)),
            [C("Coincident", 1, 1, -3, 2), C("Parallel", 1, -3), C("Distance", 1, 10)],
        )
        _, sk = self._guessed(second)
        self._marked(sk, "Edge2 turned a right angle to be parallel to ExternalEdge1. It could have")
        self.assertEqual([c.Turned for c in sk.Constraints].count(True), 2)
        sk.delGeometry(0)
        self.doc.recompute()
        self._marked(sk)
        self.assertNotIn("Edge2", sk.getStatusString())

    # T40: a copy of the sketch has not turned; nor has a sketch that is opened and only recomputed
    def testT40CopyAndOldFile(self):
        _, sk = self._guessed()
        copy = self.doc.copyObject(sk, False)
        self.assertNotIn(True, [c.Turned for c in copy.Constraints])
        self.assertIn(True, [c.Turned for c in sk.Constraints])
        sk.toggleActive(1)
        sk.toggleActive(1)  # turned, and without its mark: as an older release saved it
        self.doc.recompute()
        sk = self._reopened(sk)
        for _ in range(2):
            self._again(sk)
            self._unmarked(sk)

    # T34: a tenth of a degree off the right angle nothing is said and nothing left out
    def testT34OffTheRightAngleIsQuiet(self):
        for source in ("part", "cap"):
            for deg in (89.9, 90.1, 269.9, 270.1):
                with self.subTest(source=source, turn=deg):
                    turn, sk = self._farLine(source, self._along, 6)
                    turn(deg)
                    self.assertEqual(sk.solve(), 0)
                    self.assertTrue(sk.isValid())
                    self.assertNotIn("Warning", sk.State)

    # T27, T28: a line tied to the turned edge by a Tangent, or by both its ends on it, has no side to
    # read; a Parallel then added to a second sketch line must not settle it silently (2.4.1 did)
    def testT27OtherTiesToATurnedEdge(self):
        ties = {"Tangent": C("Tangent", 0, -3), "PointOnObject": C("PointOnObject", 0, 2, -3)}
        drawn = ((0, 0), (10, 0)), ((10, 0), (10, 8))
        for name, tie in ties.items():
            for source in ("bare", "pad"):
                for deg in (90, 270):
                    with self.subTest(tie=name, source=source, turn=deg):
                        if source == "bare":
                            src, sk = self._externalPair(*drawn)
                        else:
                            profile, pad = self._pad()
                            sk = self._onXZ(pad, (0, 0), (10, 0))
                            self._hold(sk, *drawn[0], 1, 1)
                            sk.addGeometry(Part.LineSegment(V(10, 0, 0), V(10, 8, 0)))
                            sk.addConstraint([C("Coincident", 1, 1, 0, 2), C("Distance", 1, 8)])
                        sk.addConstraint(tie)
                        sk.addConstraint(C("Perpendicular", 1, 0))
                        self.assertEqual(sk.solve(), 0)
                        if source == "bare":
                            self._turn(src, deg)
                        else:
                            self._turnPad(profile, deg)
                        self._solvedAround(sk, *drawn)
                        sk.delConstraint(sk.ConstraintCount - 1)
                        sk.addConstraint(C("Parallel", 1, 0))
                        self._solvedAround(sk, *drawn)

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
        # recorded: just past 90 the line reverses (today's), exactly 90 is solved around (T3)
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
    # fire after the ramp, so the Angle is met (before the fix: reported solved at 270)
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
        self.assertAlmostEqual(sweep, 72, delta=1e-7)
        self.assertTrue(sk.isValid())

    # T13b (R2): free lengths with the lines drawn off the saddle: R2 does not fire, the plain solve
    # stands (L1 already met: nothing moves)
    def testT13bOffTheSaddleUnchanged(self):
        sk = self._pair((18, 0), lengths=False, name="T13b")
        sk.addConstraint(C("Parallel", 1, 0))
        self._accepted(sk)
        self.assertAt(_ends(sk, 1)[1], 18, 0, 1e-9)

    def _lines(self, lines, constraints, name="Lines"):
        sk = self.doc.addObject("Sketcher::SketchObject", name)
        for start, stop in lines:
            sk.addGeometry(Part.LineSegment(V(*start, 0), V(*stop, 0)))
        sk.addConstraint(constraints)
        self.assertEqual(sk.solve(), 0)
        return sk

    def _assertLines(self, sk, *lines):
        for geo, (start, stop) in enumerate(lines):
            self.assertAt(_ends(sk, geo)[0], *start)
            self.assertAt(_ends(sk, geo)[1], *stop)

    # T19 (O2c): off the saddle the geometry decides, whatever the pick order
    def testT19OffTheSaddleGeometryDecides(self):
        for deg in (1, 10, 45, -1, -10, -45):
            for order in ((1, 0), (0, 1)):
                with self.subTest(drawn=deg, order=order):
                    t = math.radians(deg)
                    sk = self._pair((10 + 8 * math.cos(t), 8 * math.sin(t)), name="T19")
                    sk.addConstraint(C("Perpendicular", *order))
                    self._accepted(sk)
                    self.assertAt(_ends(sk, 1)[1], 10, math.copysign(8, deg))
                    self.doc.removeObject(sk.Name)

    # T20 (O2f, O2g): the side is read on the stored directions, not on the joint
    def testT20StoredDirections(self):
        out, back = ((0, 0), (10, 0)), ((10, 0), (0, 0))
        away, toward = ((10, 0), (18, 0)), ((18, 0), (10, 0))
        up, down = ((10, 0), (10, 8)), ((10, 0), (10, -8))
        for l0, l1, order, want in (
            (out, toward, (1, 0), up[::-1]),
            (out, toward, (0, 1), down[::-1]),
            (back, away, (1, 0), up),
            (back, away, (0, 1), down),
            (back, toward, (1, 0), down[::-1]),
            (back, toward, (0, 1), up[::-1]),
        ):
            with self.subTest(l0=l0, l1=l1, order=order):
                origin, joint = (1, 2) if l0 is out else (2, 1)
                sk = self._lines(
                    (l0, l1),
                    [
                        C("Coincident", 1, 1 if l1 is away else 2, 0, joint),
                        C("Coincident", 0, origin, -1, 1),
                        C("Horizontal", 0),
                        C("Distance", 0, 10),
                        C("Distance", 1, 8),
                    ],
                    "T20",
                )
                sk.addConstraint(C("Perpendicular", *order))
                self._accepted(sk)
                self._assertLines(sk, l0, want)
                self.doc.removeObject(sk.Name)

    # T21 (O2e): a Parallel from an exact right angle makes the stored directions equal, even folded
    # onto the other line; off the right angle the nearer branch
    def testT21ParallelMakesTheStoredDirectionsEqual(self):
        for y in (8, -8):
            for order in ((1, 0), (0, 1)):
                with self.subTest(y=y, order=order):
                    sk = self._lines(
                        (((0, 0), (10, 0)), ((10, y), (10, 0))),
                        [
                            C("Coincident", 1, 2, 0, 2),
                            C("Coincident", 0, 1, -1, 1),
                            C("Horizontal", 0),
                            C("Distance", 0, 10),
                            C("Distance", 1, 8),
                        ],
                        "T21",
                    )
                    sk.addConstraint(C("Parallel", *order))
                    self._accepted(sk)
                    self._assertLines(sk, ((0, 0), (10, 0)), ((2, 0), (10, 0)))
                    self.doc.removeObject(sk.Name)
        sk = self._lines(
            (((10, 0), (0, 0)), ((10, 0), (10, 8))),
            [
                C("Coincident", 1, 1, 0, 1),
                C("Coincident", 0, 2, -1, 1),
                C("Horizontal", 0),
                C("Distance", 0, 10),
                C("Distance", 1, 8),
            ],
            "T21",
        )
        sk.addConstraint(C("Parallel", 1, 0))
        self._accepted(sk)
        self._assertLines(sk, ((10, 0), (0, 0)), ((10, 0), (2, 0)))
        for deg, x in ((91, 2), (100, 2), (89, 18), (80, 18)):
            with self.subTest(drawn=deg):
                t = math.radians(deg)
                sk = self._pair((10 + 8 * math.cos(t), 8 * math.sin(t)), name="T21off")
                sk.addConstraint(C("Parallel", 1, 0))
                self._accepted(sk)
                self.assertAt(_ends(sk, 1)[1], x, 0)
                self.doc.removeObject(sk.Name)

    # T22 (O2d): two free lines drawn straight: one turns and keeps its length, the other does not
    # move; the one further along +x (+y) turns, to the side of the pick order. Lengths free and held.
    # The last three are not joined: the line turns about its stored start
    def testT22TwoFreeLines(self):
        joined = [C("Coincident", 1, 1, 0, 2)]
        rows = (
            (((0, 0), (10, 0)), ((10, 0), (18, 0)), joined, (1, 0), 1, ((10, 0), (10, -8))),
            (((0, 0), (10, 0)), ((10, 0), (18, 0)), joined, (0, 1), 1, ((10, 0), (10, 8))),
            (((4, 0), (10, 0)), ((10, 0), (18, 0)), joined, (1, 0), 1, ((10, 0), (10, -8))),
            (((4, 0), (10, 0)), ((10, 0), (18, 0)), joined, (0, 1), 1, ((10, 0), (10, 8))),
            (((2, 0), (10, 0)), ((10, 0), (18, 0)), joined, (1, 0), 1, ((10, 0), (10, -8))),
            (((2, 0), (10, 0)), ((10, 0), (18, 0)), joined, (0, 1), 1, ((10, 0), (10, 8))),
            (((0, 0), (-10, 0)), ((-10, 0), (-18, 0)), joined, (1, 0), 0, ((-10, 10), (-10, 0))),
            (((30, 4), (20, 4)), ((20, 4), (12, 4)), joined, (1, 0), 0, ((20, 14), (20, 4))),
            (((0, 0), (0, 10)), ((0, 10), (0, 18)), joined, (1, 0), 1, ((0, 10), (8, 10))),
            (((0, 0), (0, 10)), ((0, 10), (0, 18)), joined, (0, 1), 1, ((0, 10), (-8, 10))),
            (((0, 0), (0, -10)), ((0, -10), (0, -18)), joined, (1, 0), 0, ((-10, -10), (0, -10))),
            (((0, 0), (0, -10)), ((0, -10), (0, -18)), joined, (0, 1), 0, ((10, -10), (0, -10))),
            (((0, 0), (10, 0)), ((20, 0), (28, 0)), [], (1, 0), 1, ((20, 0), (20, -8))),
            (((0, 0), (10, 0)), ((20, 0), (28, 0)), [], (0, 1), 1, ((20, 0), (20, 8))),
            (((30, 4), (20, 4)), ((12, 4), (4, 4)), [], (1, 0), 0, ((30, 4), (30, -6))),
        )
        for l0, l1, ties, order, turned, want in rows:
            for held in (False, True):
                with self.subTest(l0=l0, l1=l1, order=order, held=held):
                    lengths = [C("Distance", 0, math.dist(*l0)), C("Distance", 1, math.dist(*l1))]
                    sk = self._lines((l0, l1), ties + (lengths if held else []), "T22")
                    sk.addConstraint(C("Perpendicular", *order))
                    self._accepted(sk)
                    self._assertLines(sk, *((want, l1) if turned == 0 else (l0, want)))
                    self.doc.removeObject(sk.Name)

    # T22b (R2b): the pair touches with no Coincident, L1's start on L0's end. Recorded, no Onshape
    # row: L1 turns about the touch, lengths free or held
    def testT22bTouchingWithoutACoincident(self):
        l0, l1 = ((0, 0), (10, 0)), ((10, 0), (18, 0))
        for held in (False, True):
            with self.subTest(held=held):
                lengths = [C("Distance", 0, 10), C("Distance", 1, 8)] if held else []
                sk = self._lines((l0, l1), lengths, "T22b")
                sk.addConstraint(C("Perpendicular", 1, 0))
                self._accepted(sk)
                self._assertLines(sk, l0, ((10, 0), (10, -8)))
                self.doc.removeObject(sk.Name)

    # T14 (R2 guard): a side set from 100 to 0.1 shrinks lines too, but no pair is on the saddle
    def testT14NotASaddle(self):
        corners = ((0, 0), (100, 0), (100, 100), (0, 100))
        sides = [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
        sk = self._lines(
            sides,
            [C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)]
            + [
                C("Coincident", 0, 1, -1, 1),
                C("Horizontal", 0),
                C("Perpendicular", 1, 0),
                C("Parallel", 2, 0),
                C("Parallel", 3, 1),
                C("Distance", 0, 100),
                C("Distance", 1, 100),
            ],
            "T14",
        )
        sk.setDatum(sk.ConstraintCount - 1, App.Units.Quantity("0.1 mm"))
        self._accepted(sk)
        self._assertLines(
            sk,
            ((0, 0), (100, 0)),
            ((100, 0), (100, 0.1)),
            ((100, 0.1), (0, 0.1)),
            ((0, 0.1), (0, 0)),
        )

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
        self.assertGreater(u.dot(w), 0)  # equal stored directions
        self._assertLines(sk, ((0, 0), (10, 0)), ((10, 0), (18, 0)))  # which line turns: least motion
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
    # turned 90: solved around with a warning, as T3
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
        self._solvedAround(sk, ((0, 0), (10, 0)))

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

    # T29 (ops#1486): the first used edge of a session read before PartDesign is loaded does not leave
    # every Pad's edge unknown until the program ends
    def testT29PartEdgeBeforePartDesign(self):
        with tempfile.TemporaryDirectory() as folder:
            script = os.path.join(folder, "child.py")
            out = os.path.join(folder, "out.txt")
            home = os.path.join(folder, "home")
            os.mkdir(home)
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(_PART_EDGE_FIRST)
            env = dict(os.environ, SADDLE_START_TEST_OUT=out, FREECAD_USER_HOME=home)
            subprocess.run(
                [_freecadCmd(), script],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=300,
                check=False,
            )
            with open(out, encoding="utf-8") as fh:
                got = fh.read().splitlines()
        self.assertEqual(
            got,
            ["PartDesign first: False", "bare: True", "pad: False 0.000000 10.000000"],
        )
