# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine merges the pieces of one wall extruded from a circle off its normal (FreeCAD-CH ops#1303,
site U, u2).

A circle extruded along a direction off its normal is an elliptic cylinder, which OCCT keeps as a
Geom_SurfaceOfLinearExtrusion. The refine has no type for it (ops#1223 class M takes only a circle
extruded along its normal, as a cylinder), and OCCT's UnifySameDomain does not merge it either: a
wall of it in pieces stays in pieces, where Onshape has one face (a subtractive pipe along a straight
path, its circular profile 35 degrees off the path, cut a bore whose wall stayed two faces split on
the surface's seam).

The models: a disc of radius 5 about Z at the origin, extruded along d = 10 (0, sin 35, cos 35), built
as two sector prisms fused (so its wall is two faces on one surface meeting along two lines).
Expected, geometrically: the wall is one face on that surface (an extrusion of the circle along d);
the shape is valid, with the volume pi r^2 |d| cos 35 and the unrefined shape's area. The same for
the sectors split away from the seam, the prism placed off the axes, the prism as a bore in a block,
the wall notched from below by a box (still a full turn), and a part of the wall across the seam (the
prism cut by a slab along d, so both end circles are cut). A whole turn has one seam edge, and boxes
cut from it and kept of it, at the seam, at the removed split lines and across both, have the volumes
they have from the unrefined shape.

Not merged into one (valid, the volume kept): the walls of a prism and its mirror across its base
plane (two elliptic cylinders, RefineCircularExtrusionTest.testNotACylinder); the prism and the prism
along -d fused, the prism and its copy moved by d, and sectors of a circle whose X direction is turned
30 degrees fused with the first's (the same surface in another parametrization: not taken, each
parametrization's pieces merge into one face, two in all; Onshape would have one); and the
wall notched up to its top circle, whose one face would have a boundary that touches itself there
(ops#1223 class T)."""

import math
import unittest

import FreeCAD as App
import Part

from parttests.RefineNotchedBandTest import wedge

V = App.Vector

R = 5.0
LENGTH = 10.0
TILT = math.radians(35.0)
D = V(0, math.sin(TILT), math.cos(TILT)) * LENGTH
PLACED = App.Placement(V(5, -3, 2), App.Rotation(V(1, 1, 0), 30))


def relativelyEqual(a, b, tolerance=1e-6):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def sector(start, end, circle=None):
    """The prism of the disc's sector from `start` to `end` degrees, extruded along D"""
    circle = circle or Part.Circle(V(), V(0, 0, 1), R)
    arc = Part.ArcOfCircle(circle, math.radians(start), math.radians(end)).toShape()
    wire = Part.Wire(
        [
            Part.makeLine(V(), arc.Vertexes[0].Point),
            arc,
            Part.makeLine(arc.Vertexes[-1].Point, V()),
        ]
    )
    return Part.Face(wire).extrude(D)


def prism(split=100.0, start=0.0):
    """The disc's prism along D, its wall in two faces meeting on the lines at `start` and `split`"""
    return sector(start, split).fuse(sector(split, start + 360.0))


def extrusionFaces(shape):
    return [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomSurfaceOfExtrusion"]


def seamEdges(face):
    return [e for e in face.Edges if e.isSeam(face)]


def slab(y):
    """The points below y = `y` measured across D: a box in z = -1 for y below `y`, swept along D"""
    rectangle = Part.makePolygon(
        [V(-20, -40, 0), V(20, -40, 0), V(20, y, 0), V(-20, y, 0), V(-20, -40, 0)]
    )
    return Part.Face(rectangle).translate(D * -0.5).extrude(D * 2.0)


def probes():
    """Boxes at the seam line (0 degrees), at the split lines removed (100 and 250 degrees) and
    across them all"""
    def at(degrees):
        p = V(R * math.cos(math.radians(degrees)), R * math.sin(math.radians(degrees)), 0)
        return Part.makeBox(3, 3, 20, p - V(1.5, 1.5, 5))

    return {
        "seam": at(0),
        "100": at(100),
        "250": at(250),
        "across": Part.makeBox(12, 6, 20, V(-6, -3, -5)),
    }


class RefineObliqueExtrusionTest(unittest.TestCase):
    def merged(self, raw, faces=1, volume=None, pieces=2, direction=D):
        self.assertEqual(len(extrusionFaces(raw)), pieces)
        self.assertTrue(raw.isValid())
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(extrusionFaces(refined)), faces)
        self.assertTrue(relativelyEqual(abs(refined.Volume), abs(raw.Volume)))
        self.assertTrue(relativelyEqual(refined.Area, raw.Area))
        if volume is not None:
            self.assertTrue(relativelyEqual(abs(refined.Volume), volume))
        for face in extrusionFaces(refined):
            surface = face.Surface
            self.assertTrue(surface.Direction.cross(direction).Length <= 1e-9 * direction.Length)
        return refined

    def wholeTurn(self, raw, volume=None):
        # one face, its seam edge, and booleans on it as on the unrefined shape
        refined = self.merged(raw, volume=volume)
        self.assertEqual(len(seamEdges(extrusionFaces(refined)[0])), 1)
        for solid in refined.Solids:
            self.assertTrue(solid.isClosed())
        for name, box in probes().items():
            for op in ("cut", "common"):
                with self.subTest(probe=name, op=op):
                    want = getattr(raw, op)(box)
                    got = getattr(refined, op)(box)
                    self.assertTrue(got.isValid())
                    self.assertTrue(relativelyEqual(abs(got.Volume), abs(want.Volume), 1e-7))
                    self.assertTrue(relativelyEqual(got.Area, want.Area, 1e-7))
        return refined

    def stays(self, raw, after=2):
        # `after` faces: one per parametrization (pieces of each still merge)
        self.assertGreaterEqual(len(extrusionFaces(raw)), after)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(extrusionFaces(refined)), after)
        self.assertTrue(relativelyEqual(abs(refined.Volume), abs(raw.Volume)))

    def testOnTheSeam(self):
        # the two faces meet on the circle's seam (0 degrees) and at 100 degrees
        self.wholeTurn(prism(), volume=math.pi * R * R * LENGTH * math.cos(TILT))

    def testOffTheSeam(self):
        # the two faces meet at 100 and 250 degrees
        raw = sector(100.0, 250.0).fuse(sector(250.0, 460.0))
        self.wholeTurn(raw, volume=math.pi * R * R * LENGTH * math.cos(TILT))

    def testPlaced(self):
        raw = prism()
        raw.Placement = PLACED
        self.merged(raw, direction=PLACED.Rotation.multVec(D), volume=math.pi * R * R * LENGTH * math.cos(TILT))

    def testBore(self):
        block = Part.makeBox(30, 30, 8, V(-15, -15, 0.5))
        raw = block.cut(prism())
        self.wholeTurn(raw)

    def testNotchedFromBelow(self):
        # a box removes y < -3: the bottom circle is cut, the top one (y >= 0.7) is whole, so the
        # wall is still a whole turn, in two faces
        raw = prism().cut(Part.makeBox(40, 40, 40, V(-20, -43, -10)))
        self.merged(raw)

    def testAcrossTheSeamPartly(self):
        # a slab along D removes the wall's points below 5 sin t = -3 (t from 216.9 to 323.1
        # degrees): the wall left runs from 323.1 degrees across the seam to 216.9, in three faces
        raw = prism().cut(slab(-3.0))
        refined = self.merged(raw, pieces=3)
        face = extrusionFaces(refined)[0]
        self.assertEqual(len(seamEdges(face)), 0)
        u0, u1, _, _ = face.ParameterRange
        self.assertLess(u1 - u0, 2 * math.pi - 0.1)

    def testNotchedUpToTheCircle(self):
        # class T: the wall notched from below up to its top circle at 0 degrees stays two faces
        # (as one, its boundary would touch itself at the notch's apex)
        for split in (270.0, 90.0):
            with self.subTest(split=split):
                tool = wedge(1.5, 1.0).translate(V(0, D.y, D.z - 3.0))
                raw = prism(split).cut(tool)
                self.assertEqual(len(extrusionFaces(raw)), 2)
                one, two = extrusionFaces(raw)
                shared = {v.hashCode() for v in one.Vertexes} & {v.hashCode() for v in two.Vertexes}
                self.assertTrue(shared)
                self.stays(raw)

    def testOtherParametrizationsStay(self):
        turned = Part.Circle(V(), V(0, 0, 1), R)
        turned.rotate(App.Placement(V(), App.Rotation(V(0, 0, 1), 30)))
        cases = {
            "along -D": prism().fuse(Part.Face(Part.Wire(Part.makeCircle(R))).extrude(D * -1.0)),
            "moved by D": prism().fuse(prism().translate(D)),
            "turned X": sector(0.0, 100.0).fuse(sector(70.0, 330.0, turned)),
        }
        for name, raw in cases.items():
            with self.subTest(case=name):
                self.stays(raw)

    def testMirroredStays(self):
        # two elliptic cylinders, mirrored across the base plane: not one surface, left as they are
        one = Part.Face(Part.Wire(Part.makeCircle(R))).extrude(D)
        raw = one.fuse(one.mirror(V(), V(0, 0, 1)))
        before = len(extrusionFaces(raw))
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(extrusionFaces(refined)), before)
        self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))


if __name__ == "__main__":
    unittest.main()
