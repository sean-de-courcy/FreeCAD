# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH: a fillet on an arc whose end lies a sub-resolution bulge past a wall it should be
# tangent to (ops#1471 F081 lens, notes/fillet-lens-span-cut-1471-f081.md).
#
# Designed geometry: a T pad (z -2..0; stem x 0..3, y 0..5; bar y 5..9, x -2..5), a lip on the stem's
# top (x 0..3, y 4.6..5, z 0..1), and a ThroughAll pocket of two circles R 3.4 whose centres are
# moved a distance d outward, so that each arc ends a bulge d past the stem's wall (x = 0 or x = 3):
# the arc crosses the wall at y = 5 and at y = 5 - 2h, h = sqrt(2 R d - d^2), at about h / R rad.
# The fillet r 0.4 on the two front arcs (z = 0, y >= 5). Onshape treats the bulge as none: the
# round ends on its natural section y = 5, the lip's back face (Parasolid's resolution, oracle
# ora20). Before the fix the route under an overhang counted the wall as a face the arc ends
# against too and the round ended on the wall's plane (0.2282 removed instead of 0.2775), or the
# fillet failed.
#
# The expected solid, built here by Booleans: the pocket less each arc's spandrel (the ring R to
# R + r, z -r..0, less the round's torus), the spandrel bounded beyond the wall only where y >= 5;
# below d 5e-7 the pocket has no lens (the Boolean merges the chord's ends into one vertex of
# tolerance 5e-4) and the spandrel is bounded by y >= 5 alone. Below 5e-7 whole volumes are noise
# of about 2e-4 there (that vertex), so the solids are compared by Boolean differences and tori.

import math
import os
import tempfile
import unittest

import FreeCAD
import Part

from PartDesignTests.Scenarios import models

App = FreeCAD
V = App.Vector
R = 3.4
r = 0.4
# The d list of the design's gate 1 (round 4): with a lens from 5e-7 up
LENS_DS = (0.0, 2e-8, 2e-7, 5e-7, 2e-6, 2e-5, 5e-5, 1.6e-4)
NO_LENS_BELOW = 5e-7


def box(x0, x1, y0, y1, z0=-5, z1=5):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def spandrel(centre):
    ring = Part.makeCylinder(R + r, r, V(centre.x, centre.y, -r)).cut(
        Part.makeCylinder(R, r, V(centre.x, centre.y, -r))
    )
    return ring.cut(Part.makeTorus(R + r, r, V(centre.x, centre.y, -r)))


def tori(shape):
    return sorted(f.Area for f in shape.Faces if isinstance(f.Surface, Part.Toroid))


# A block with one rounded corner (a cylinder of radius CORNER tangent to two walls) and a scoop
# with a wavy free-form wall cut across that corner under a lip: the scoop's flat ceiling at z
# CEILING faces down. The scoop's rim on the cylinder is one edge; both its ends lie on the
# ceiling, a tenth of the round's radius short of a wall, so that OCCT's round fails on the whole
# block and the route under an overhang builds it. The wavy wall gives the ceiling an edge of many
# spans, on which OCCT's default integration is 3e-4 off in area
CORNER = 10.0
CEILING = 20.0
WAVY_R = 0.6
CORNER_AXIS = V(30, 30, 0)
OUTWARD = V(1, 1, 0) * (1 / math.sqrt(2))
ACROSS = V(-1, 1, 0) * (1 / math.sqrt(2))


def wavyScoop():
    """The block and the scoop's wall face"""
    corner = CORNER_AXIS + OUTWARD * CORNER
    profile = Part.Wire(
        [
            Part.makePolygon([V(0, 0, 0), V(40, 0, 0), V(40, 30, 0)]),
            Part.Arc(V(40, 30, 0), corner, V(30, 40, 0)).toShape(),
            Part.makePolygon([V(30, 40, 0), V(0, 40, 0), V(0, 0, 0)]),
        ]
    )
    block = Part.Face(profile).extrude(V(0, 0, CEILING + 2))
    angle = math.pi / 4 - 0.1 * WAVY_R / CORNER
    half = CORNER * math.sin(angle)
    bend = 0.75 / half
    start = CORNER * math.cos(angle) - bend * half**2
    close = (CORNER - start - 0.09 * 12) / 12**2

    def point(i, j):
        across = -12 + 24 * i / 36
        z = 4 + 18 * j / 6
        down = CEILING - z
        out = start + bend * across**2 + 0.09 * down + close * down**2
        out += 0.15 * math.sin(2 * math.pi * i / 6)
        return CORNER_AXIS + OUTWARD * out + ACROSS * across + V(0, 0, z)

    surface = Part.BSplineSurface()
    surface.interpolate([[point(i, j) for j in range(7)] for i in range(37)])
    wall = surface.toShape()
    below = Part.makeBox(200, 200, CEILING - 4, V(-50, -50, 4))
    return block.cut(wall.extrude(OUTWARD * 40).common(below)), wall


class TestFilletLensEnd(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("PartDesignTestFilletLensEnd")
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def model(self, d, curvedLip=False):
        body = self.body
        t = models.sketch(
            self.doc,
            "T",
            models.polygon([(0, 0), (3, 0), (3, 5), (5, 5), (5, 9), (-2, 9), (-2, 5), (0, 5)]),
            body,
            z=-2,
        )
        models.pad(body, t, 2, "TPad")
        if curvedLip:
            # The lip's back face a cylinder through the arcs' ends, bulging to y 5.3
            lip = [
                Part.LineSegment(V(0, 4.6, 0), V(3, 4.6, 0)),
                Part.LineSegment(V(3, 4.6, 0), V(3, 5, 0)),
                Part.Arc(V(3, 5, 0), V(1.5, 5.3, 0), V(0, 5, 0)),
                Part.LineSegment(V(0, 5, 0), V(0, 4.6, 0)),
            ]
        else:
            lip = models.rectangle(0, 4.6, 3, 5)
        models.pad(body, models.sketch(self.doc, "Lip", lip, body, z=0), 1, "LipPad")
        h = math.sqrt(2 * R * d - d * d)
        self.d = d
        self.h = h
        self.centres = (V(-(R - d), 5 - h, 0), V(3 + R - d, 5 - h, 0))
        self.cutSketch = models.sketch(
            self.doc,
            "Cut",
            [models.circle(c.x, c.y, R) for c in self.centres],
            body,
            z=0,
        )
        pocket = models.pocketThroughAll(body, self.cutSketch, "Cutouts")
        self.doc.recompute()
        self.assertTrue(pocket.Shape.isValid())
        return pocket

    def frontArcs(self, shape):
        names = [
            "Edge%d" % (i + 1)
            for i, e in enumerate(shape.Edges)
            if isinstance(e.Curve, Part.Circle)
            and abs(e.Curve.Radius - R) < 1e-9
            and abs(e.BoundBox.ZMax) < 1e-9
            and abs(e.BoundBox.ZMin) < 1e-9
            and e.Length > 0.1
        ]
        self.assertEqual(len(names), 2, names)
        return names

    def fillet(self, pocket, edges, propagation=True):
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pocket, edges)
        fillet.Radius = r
        fillet.TangentPropagation = propagation
        self.doc.recompute()
        return fillet

    def expected(self, pocket):
        """The solid Onshape's round gives (see the header)"""
        left, right = self.centres
        if self.d < NO_LENS_BELOW:
            tools = [spandrel(left).common(box(-10, 10, 5, 20)), spandrel(right).common(box(-10, 20, 5, 20))]
        else:
            tools = [
                spandrel(left).common(box(-10, 0, -20, 20).fuse(box(-10, 10, 5, 20))),
                spandrel(right).common(box(3, 20, -20, 20).fuse(box(-10, 20, 5, 20))),
            ]
        result = pocket.Shape.cut(Part.makeCompound(tools))
        self.assertEqual(len(result.Solids), 1)
        return result.Solids[0]

    def checkOnshapes(self, base, result, expected, what):
        self.assertTrue(result.isValid(), what)
        self.assertEqual(len(result.Solids), 1, what)
        self.assertLess(expected.cut(result).Volume, 1e-7, what + ": expected less result")
        self.assertLess(result.cut(expected).Volume, 1e-7, what + ": result less expected")
        mine = tori(result)
        theirs = tori(expected)
        self.assertEqual(len(mine), 2, what)
        self.assertEqual(len(theirs), 2, what)
        for a, b in zip(mine, theirs):
            self.assertAlmostEqual(a, b, delta=1e-5, msg=what)
        if self.d >= NO_LENS_BELOW:
            self.assertAlmostEqual(
                base.Volume - result.Volume, base.Volume - expected.Volume, delta=1e-6, msg=what
            )

    def testLensEnds(self):
        """At every d of the list, propagation on and off: Onshape's round, ended on y = 5"""
        for d in LENS_DS:
            for propagation in (True, False):
                with self.subTest(d=d, propagation=propagation):
                    self.tearDown()
                    self.setUp()
                    pocket = self.model(d)
                    self.assertEqual(len(pocket.Shape.Faces), 14 if d < NO_LENS_BELOW else (15 if d < 1e-6 else 16))
                    fillet = self.fillet(pocket, self.frontArcs(pocket.Shape), propagation)
                    self.assertTrue(fillet.isValid(), fillet.getStatusString())
                    self.checkOnshapes(
                        pocket.Shape, fillet.Shape, self.expected(pocket), "d=%g prop=%s" % (d, propagation)
                    )

    def testNamesKeptOverAnEdit(self):
        """The bulge edited in the sketch: both arcs stay, without a warning, and the round is Onshape's.
        The left circle's seam lies on its lens, so its arc is a numbered piece (ops#1502)"""
        for before, after in ((2e-6, 2e-5), (2e-5, 5e-5), (5e-5, 1.6e-4), (5e-5, 2e-6)):
            with self.subTest(before=before, after=after):
                self.tearDown()
                self.setUp()
                pocket = self.model(before)
                fillet = self.fillet(pocket, self.frontArcs(pocket.Shape))
                self.d = after
                self.h = math.sqrt(2 * R * after - after * after)
                self.centres = (V(-(R - after), 5 - self.h, 0), V(3 + R - after, 5 - self.h, 0))
                for i, centre in enumerate(self.centres):
                    self.cutSketch.moveGeometry(i, 3, centre)
                self.doc.recompute()
                self.assertEqual(sorted(fillet.Base[1]), sorted(self.frontArcs(pocket.Shape)))
                self.assertEqual(fillet.getStatusString(), "Valid")
                self.checkOnshapes(
                    pocket.Shape, fillet.Shape, self.expected(pocket), "%g to %g" % (before, after)
                )

    def testOneOverhangCounted(self):
        """The route under an overhang counts the lip's face alone: the wall the arc only grazes is
        skipped (its log line)"""
        pocket = self.model(2e-6)
        out = self.withLog(lambda: self.fillet(pocket, self.frontArcs(pocket.Shape)))
        counts = [line for line in out.splitlines() if "under an overhang: " in line and "overhang plane(s)" in line]
        self.assertTrue(counts, out[-2000:])
        for line in counts:
            self.assertIn("under an overhang: 1 overhang plane(s)", line)
            self.assertNotIn("a grazed plane 0 time(s)", line)

    def withLog(self, action):
        """What `action()` prints at FilletFallback's log level through the console's std observer"""
        if "Console" not in App.Console.GetObservers():
            self.skipTest("no console observer to catch the log (the GUI)")
        status = App.Console.GetStatus("Console", "Log")
        App.Console.SetStatus("Console", "Log", True)
        level = App.getLogLevel("FilletFallback")
        App.setLogLevel("FilletFallback", "Log")
        saved = os.dup(2)
        with tempfile.TemporaryFile() as caught:
            os.dup2(caught.fileno(), 2)
            try:
                action()
            finally:
                os.dup2(saved, 2)
                os.close(saved)
                App.Console.SetStatus("Console", "Log", bool(status))
                App.setLogLevel("FilletFallback", level)
            caught.seek(0)
            return caught.read().decode("utf-8", "replace")

    def skipsLogged(self, pocket):
        """The route's count lines while the fillet on the front arcs recomputes, and the fillet"""
        made = []
        out = self.withLog(lambda: made.append(self.fillet(pocket, self.frontArcs(pocket.Shape))))
        counts = [line for line in out.splitlines() if "overhang plane(s)" in line]
        return counts, made[0]

    def testPastTheBand(self):
        """At d 2e-4 the arc crosses the wall at 1.085e-2 rad, past the grazing band (1e-2): the
        wall is never skipped, so the route's planes are today's, and the round is not Onshape's
        y = 5 one"""
        pocket = self.model(2e-4)
        counts, fillet = self.skipsLogged(pocket)
        for line in counts:
            self.assertIn("a grazed plane 0 time(s) skipped", line)
        if fillet.isValid() and not fillet.Shape.isNull():
            expected = self.expected(pocket)
            self.assertGreater(
                expected.cut(fillet.Shape).Volume + fillet.Shape.cut(expected).Volume, 1e-4
            )

    def testCurvedLip(self):
        """A lip whose back face is curved: the grazed wall is the only planar face the arc's end
        meets, so it is not skipped (the guard: no group loses its every overhang) and the route's
        planes are today's"""
        pocket = self.model(2e-6, curvedLip=True)
        counts, fillet = self.skipsLogged(pocket)
        for line in counts:
            self.assertIn("a grazed plane 0 time(s) skipped", line)

    def testSliverPickedRefuses(self):
        """The lens's own short arc picked: the fillet still fails"""
        pocket = self.model(2e-6)
        shape = pocket.Shape
        slivers = [
            "Edge%d" % (i + 1)
            for i, e in enumerate(shape.Edges)
            if isinstance(e.Curve, Part.Circle)
            and abs(e.Curve.Radius - R) < 1e-9
            and abs(e.BoundBox.ZMax) < 1e-9
            and e.Length < 0.1
        ]
        self.assertTrue(slivers)
        fillet = self.fillet(pocket, slivers[:1])
        self.assertFalse(fillet.isValid())

    def testPartLevel(self):
        """Part's makeFillet on the same pocket gives the same round"""
        for d in (2e-6, 5e-5):
            with self.subTest(d=d):
                self.tearDown()
                self.setUp()
                pocket = self.model(d)
                shape = pocket.Shape
                result = shape.makeFillet(r, [shape.getElement(n) for n in self.frontArcs(shape)])
                self.checkOnshapes(shape, result, self.expected(pocket), "Part d=%g" % d)

    def roundNames(self, fillet):
        shape = fillet.Shape
        found = []
        for i, face in enumerate(shape.Faces):
            if isinstance(face.Surface, Part.Toroid):
                mapped = shape.ElementReverseMap.get("Face%d" % (i + 1))
                found.append(sorted([mapped] if isinstance(mapped, str) else (mapped or [])))
        self.assertEqual(len(found), 2)
        return sorted(found)

    def testWavyWallUnderALip(self):
        """A right round under an overhang whose ceiling has an edge of many spans is not refused
        for a change of area that only OCCT's default integration sees"""
        block, wall = wavyScoop()

        def isRim(edge):
            kinds = [f.Surface for f in block.Faces if any(e.isSame(edge) for e in f.Edges)]
            return any(isinstance(k, Part.Cylinder) for k in kinds) and any(
                isinstance(k, Part.BSplineSurface) for k in kinds
            )

        rim = [e for e in block.Edges if isRim(e)]
        self.assertEqual(len(rim), 1)
        result = block.makeFillet(WAVY_R, rim)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        # (the volume of the round built before the area check came, not an independent value)
        self.assertAlmostEqual(block.Volume - result.Volume, 1.9739, delta=5e-3)
        ceilings = [
            f
            for f in result.Faces
            if isinstance(f.Surface, Part.Plane) and abs(f.CenterOfMass.z - CEILING) < 1e-6
        ]
        self.assertEqual(len(ceilings), 1, "the round's caps are part of the ceiling")
        # The round's own faces: every point is a ball's radius from a centre that lies that
        # radius inside the block's rounded side and off the scoop's wall
        points = 0
        for face in result.Faces:
            if isinstance(face.Surface, (Part.Plane, Part.Cylinder)):
                continue
            u0, u1, v0, v1 = face.ParameterRange
            for i in range(1, 8):
                for j in range(1, 4):
                    u, v = u0 + (u1 - u0) * i / 8, v0 + (v1 - v0) * j / 4
                    point = face.valueAt(u, v)
                    if not face.isPartOfDomain(u, v):
                        continue
                    if wall.distToShape(Part.Vertex(point))[0] < 1e-4:
                        continue
                    centre = point - face.normalAt(u, v) * WAVY_R
                    # (past the corner's end the ball lies on the flat wall)
                    x, y = centre.x - CORNER_AXIS.x, centre.y - CORNER_AXIS.y
                    out = math.hypot(x, y) if min(x, y) > 0 else max(x, y)
                    self.assertAlmostEqual(out, CORNER - WAVY_R, delta=1e-3)
                    self.assertAlmostEqual(
                        wall.distToShape(Part.Vertex(centre))[0], WAVY_R, delta=1e-3
                    )
                    points += 1
        self.assertGreater(points, 10)

    def testNamesKept(self):
        """The round's faces keep their names across a save and restore and a recompute, on OCCT's
        round (d 2e-6) and on the ball's own (d 5e-5, where OCCT's end vertex grows). (An edit of d
        is not tested: the pocket itself loses the lens side's arc name on any edit of d, before
        and after this route: a defect of its own)"""
        for d in (2e-6, 5e-5):
            with self.subTest(d=d):
                self.tearDown()
                self.setUp()
                self.namesKeptAt(d)

    def namesKeptAt(self, d):
        pocket = self.model(d)
        fillet = self.fillet(pocket, self.frontArcs(pocket.Shape))
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        before = self.roundNames(fillet)
        self.assertTrue(all(before))
        name = fillet.Name
        handle, path = tempfile.mkstemp(suffix=".FCStd", prefix="FilletLensEnd")
        os.close(handle)
        try:
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            fillet = self.doc.getObject(name)
            self.assertEqual(self.roundNames(fillet), before, "as loaded")
            fillet.touch()
            self.doc.recompute()
            self.assertEqual(self.roundNames(fillet), before, "recomputed")
        finally:
            App.closeDocument(self.doc.Name)
            os.remove(path)
            self.doc = App.newDocument("PartDesignTestFilletLensEnd")
            self.body = models.body(self.doc)
