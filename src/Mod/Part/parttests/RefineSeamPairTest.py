# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine merges walls that a cut splits on their surface's seam (FreeCAD-CH ops#1223, BACKUP - FM
Otw Plug #19).

A cut through a revolved wall away from its seam leaves the wall as faces that meet on the seam. On
BACKUP - FM Otw Plug #19 three such pairs stayed split (a cylinder, a cone, a torus) where Onshape has
one face each. Three causes, each with its model here:

- A cone notched up to its end circle: a frustum (radius 6 at z = 0, 5 at z = 3) cut by a wedge whose
  two planes meet on a line through a point of the top circle, so the notch's sides rise from the
  bottom circle to meet the top circle at one vertex. The wall's boundary is then two loops round
  the axis touching there, which the cone path built as a band (an invalid face); the cylinder path
  joins them (class T), now the cone path too.
- A rounded rim cut through by a slot: a disc of radius 8 and height 4, its top rim rounded with
  radius 2 (a torus), cut by a tilted slot across the whole disc. The round is left as two pieces,
  each a C going round the axis but for the slot. OCCT's default area integration of the merged
  piece, bounded by approximated edges, was off by more than the refine's slack, so it was refused;
  the refine now reads a refused face's area again adaptively.
- A cylinder cut through by a tilted slot: the wall's two C-shaped pieces, each across the seam,
  with approximated edges. The test whether a boundary goes round the axis now measures the turn
  along each edge in its own direction.

Expected, geometrically: the notched wall is one face; the slotted round and the slotted wall are
two faces each, one per piece. Each shape is valid, with the unrefined shape's volume and area."""

import math
import unittest

import FreeCAD as App
import Part

from parttests.RefineNotchedBandTest import wedge

V = App.Vector

ANGLES = (-90, 45, 180)


def relativelyEqual(a, b, tolerance=1e-6):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def holedHalfTubeVolume(s):
    """Exact volume of half a tube (radii 3s and 2.7s, height 4s, x >= 0) less a round hole of
    radius 0.8s along x at z = 2s: the hole takes, at each y, the wall's x-extent over a chord of
    the hole's disc (Simpson in the disc's angle, where the integrand is smooth)."""
    r, outer, inner, n = 0.8 * s, 9.0 * s * s, 7.29 * s * s, 2000
    step = math.pi / n
    total = 0.0
    for i in range(n + 1):
        t = -math.pi / 2 + i * step
        y, c = r * math.sin(t), math.cos(t)
        value = 2 * r * r * c * c * (math.sqrt(outer - y * y) - math.sqrt(inner - y * y))
        total += value * (1 if i in (0, n) else (4 if i % 2 else 2))
    return math.pi * (outer - inner) * 4 * s / 2 - total * step / 3


def faces(shape, kind):
    return [f for f in shape.Faces if isinstance(f.Surface, kind)]


def turned(shape, angle):
    shape.rotate(V(), V(0, 0, 1), angle)
    return shape


def slot(angle, height=20.0):
    """A slot 1.2 wide across the whole part, tilted 15 degrees about Y, turned by `angle` about Z"""
    box = Part.makeBox(1.2, 20, height, V(-0.6, -10, -5))
    box.rotate(V(), V(0, 1, 0), 15)
    return turned(box, angle)


def groove(apexX, apexZ, k=0.5, depth=6.0, length=8.0):
    """A V groove along Y: |x - apexX| < (apexZ - z) k below z = apexZ, `depth` deep"""
    points = [
        V(apexX, 0, apexZ),
        V(apexX - depth * k, 0, apexZ - depth),
        V(apexX + depth * k, 0, apexZ - depth),
    ]
    solid = Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0, length, 0))
    solid.translate(V(0, -length / 2, 0))
    return solid


def roundedDisc():
    disc = Part.makeCylinder(8, 4)
    rim = [e for e in disc.Edges if abs(e.BoundBox.ZMin - 4) < 1e-9]
    return disc.makeFillet(2.0, rim)


class RefineSeamPairTest(unittest.TestCase):
    def refined(self, raw, kind, before, after):
        self.assertGreaterEqual(len(faces(raw, kind)), before)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(faces(refined, kind)), after)
        self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))
        self.assertTrue(relativelyEqual(refined.Area, raw.Area))
        return refined

    def testConeNotchedUpToItsCircle(self):
        for angle in ANGLES:
            with self.subTest(angle=angle):
                raw = Part.makeCone(6, 5, 3).cut(turned(wedge(1.5, 1.0), angle))
                self.refined(raw, Part.Cone, 2, 1)

    def testConeNotchedBore(self):
        block = Part.makeBox(20, 20, 3, V(-10, -10, 0))
        raw = block.cut(Part.makeCone(6, 5, 3).cut(turned(wedge(1.5, 1.0), 45)))
        self.refined(raw, Part.Cone, 2, 1)

    def testConeGroovedUpToItsCircle(self):
        # review pr622-r1 T1 (at 135 degrees the joined loop on the group's cone failed and the band
        # merged with curves off its edges); ops#1297: the joined loop built on the cone turned to
        # have its seam at the pinch is one face at every turn, valid and clean
        for angle in range(-180, 180, 15):
            with self.subTest(angle=angle):
                raw = Part.makeCone(6, 5, 3).cut(turned(groove(5.0, 3.0), angle))
                # at 0 the notch is on the cone's own seam: OCCT's cut is one face already
                self.refined(raw, Part.Cone, 1, 1).check(True)

    def slabCut(self, solid, scale, angle):
        """The wall `solid` (a cone or a cylinder at `scale`) grooved up to its top circle at
        `angle`, refined, then cut by a slab across the band (z from 1.2 to 2.2, scaled): the
        refined shape's cut must be valid, clean and the unrefined shape's, to 1e-7"""
        s = scale
        raw = solid.cut(turned(groove(5.0 * s, 3.0 * s, 0.5, 6.0 * s, 8.0 * s), angle))
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        slab = Part.makeBox(20 * s, 20 * s, 1.0 * s, V(-10 * s, -10 * s, 1.2 * s))
        expected = raw.cut(slab).Volume
        cut = refined.cut(slab)
        self.assertTrue(cut.isValid())
        cut.check(True)
        self.assertTrue(relativelyEqual(cut.Volume, expected, 1e-7), (cut.Volume, expected))
        return cut.Volume / s**3

    def testFollowOnSlabCut(self):
        # ops#1297 (PR 622's skeptic a2): a band notched up to its circle off the seam, merged into
        # one face that spanned u0 .. u0 + 2 pi across its surface's seam, passed BRepCheck, but a
        # slab cut across it came out invalid (the cylinder, integration's class T since
        # ba3629d1ae) or off in volume (the cone: 124.449 against 177.975). Built on the surface
        # turned to its pinch, with the circles' leftover vertices fused, the cut is exact
        for angle in list(range(-180, 180, 30)) + [-37, 45, 135, 100]:
            with self.subTest(kind="cone", angle=angle):
                volume = self.slabCut(Part.makeCone(6, 5, 3), 1.0, angle)
                self.assertTrue(relativelyEqual(volume, 177.975098, 1e-7), volume)
            with self.subTest(kind="cylinder", angle=angle):
                volume = self.slabCut(Part.makeCylinder(5, 3), 1.0, angle)
                self.assertTrue(relativelyEqual(volume, 150.292765, 1e-7), volume)

    def testFollowOnSlabCutAtScales(self):
        # the pinch's curves end on the turned seam exactly (pinchOnTheSeam()): a few 1e-9 of a
        # turn past it made a cylinder of radius 500 cut invalid at -105 degrees (ops#1297); where
        # the fuse of the circles' leftover vertices is refused (a cone of radius 6000 at -37
        # degrees) the group stays unmerged, and the cut is exact
        for scale in (0.001, 10.0, 100.0, 1000.0):
            for angle in (-90, 45, 135, -105, -37):
                with self.subTest(kind="cone", scale=scale, angle=angle):
                    if (scale, angle) == (0.001, -37):
                        continue  # a 6 micrometre cone: off by 10 percent, filed on ops#1297
                    volume = self.slabCut(Part.makeCone(6 * scale, 5 * scale, 3 * scale), scale, angle)
                    self.assertTrue(relativelyEqual(volume, 177.975098, 1e-6), volume)
            for angle in (-90, 45, -105):
                with self.subTest(kind="cylinder", scale=scale, angle=angle):
                    if scale == 0.001:
                        continue  # a 5 micrometre cylinder: invalid cuts at most turns, ops#1297
                    volume = self.slabCut(Part.makeCylinder(5 * scale, 3 * scale), scale, angle)
                    self.assertTrue(relativelyEqual(volume, 150.292765, 1e-6), volume)

    def testCylinderNotchedUpToItsCircle(self):
        # class T's case, the pin in one piece notched off its seam
        for angle in ANGLES:
            with self.subTest(angle=angle):
                raw = Part.makeCylinder(5, 3).cut(turned(wedge(1.5, 1.0), angle))
                self.refined(raw, Part.Cylinder, 2, 1)

    def testRoundCutThroughBySlot(self):
        for angle in (-90, 30, 180):
            with self.subTest(angle=angle):
                raw = roundedDisc().cut(slot(angle))
                self.refined(raw, Part.Toroid, 3, 2)

    def testWallCutThroughBySlot(self):
        for angle in (-90, 30, 180):
            with self.subTest(angle=angle):
                raw = Part.makeCylinder(5, 6).cut(slot(angle))
                self.refined(raw, Part.Cylinder, 2, 2)

    def testHalfWallSplitAndHoledMergesClean(self):
        # review pr622-r3 T1: half a cylinder wall (radius 3s, s 667) in two faces split at x = 0,
        # a round hole through the split line. The merged wall takes its pcurves from its pieces:
        # one face, its curves on its edges (BRepAlgoAPI_Check). The face fix's own pcurves lay off
        # past growthAllowed() (integration's merged face fails the check; 05b7dd285f refused it)
        s = 667.0
        wall = Part.makeCylinder(3 * s, 4 * s, V(0, 0, -2 * s), V(0, 0, 1), 180)
        wall.translate(V(0, -3 * s, 0))
        box = lambda x: Part.makeBox(20 * s, 20 * s, 20 * s, V(x, -10 * s, -10 * s))
        halves = wall.common(box(0)).fuse(wall.common(box(-20 * s)))
        for angle in (23, 67):
            with self.subTest(angle=angle):
                rotation = App.Rotation(V(0, 0, 1), angle)
                along = rotation.multVec(V(0, 1, 0))
                hole = Part.makeCylinder(0.8 * s, 10 * s, along * (-5 * s), along)
                raw = halves.cut(hole)
                wallFaces = lambda shape: [
                    f for f in faces(shape, Part.Cylinder) if abs(f.Surface.Radius - 3 * s) < 1e-6 * s
                ]
                self.assertEqual(len(wallFaces(raw)), 2)
                refined = raw.removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertEqual(len(wallFaces(refined)), 1)
                self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))
                refined.check(True)


    def testSeamSplitHoledTubeInputUnchanged(self):
        # review pr622-r4 T1: refine never changes its input. Half a tube (x >= 0) split on its
        # seam (y = 0), a hole along X through the split line: after removeSplitter the input is
        # as before (the merged face's pcurves are copies of the pieces', not the same objects)
        for s in (10.0, 100.0):
            with self.subTest(s=s):
                tube = Part.makeCylinder(3 * s, 4 * s).cut(Part.makeCylinder(2.7 * s, 4 * s))
                half = tube.common(Part.makeBox(4 * s, 8 * s, 4 * s, V(0, -4 * s, 0)))
                hole = Part.makeCylinder(0.8 * s, 10 * s, V(-5 * s, 0, 2 * s), V(1, 0, 0))
                raw = half.cut(hole)
                self.assertTrue(raw.isValid())
                volume, area = raw.Volume, raw.Area
                ranges = [f.ParameterRange for f in raw.Faces]
                refined = raw.removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertTrue(raw.isValid())
                self.assertEqual([f.ParameterRange for f in raw.Faces], ranges)
                self.assertTrue(relativelyEqual(raw.Volume, volume))
                self.assertTrue(relativelyEqual(raw.Area, area))
                # against the exact volume: the cut's own volume reads 3.5e-6 low at s 100 (GProp over
                # its approximated hole edges), the merged result's within 3e-8 here and 1.02e-7 at
                # s 6.67 (review pr622-r5); round 4's corrupted input moved it by about half
                self.assertTrue(relativelyEqual(refined.Volume, holedHalfTubeVolume(s), 1e-6))

if __name__ == "__main__":
    unittest.main()
