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
and a part of the wall across the seam (the prism cut by a box parallel to d's plane).

Not one surface, and left as they are: the walls of a prism and its mirror across its base plane
(two elliptic cylinders, RefineCircularExtrusionTest.testNotACylinder)."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector

R = 5.0
LENGTH = 10.0
TILT = math.radians(35.0)
D = V(0, math.sin(TILT), math.cos(TILT)) * LENGTH
PLACED = App.Placement(V(5, -3, 2), App.Rotation(V(1, 1, 0), 30))


def relativelyEqual(a, b, tolerance=1e-6):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def sector(start, end):
    """The prism of the disc's sector from `start` to `end` degrees, extruded along D"""
    arc = Part.ArcOfCircle(
        Part.Circle(V(), V(0, 0, 1), R), math.radians(start), math.radians(end)
    ).toShape()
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


class RefineObliqueExtrusionTest(unittest.TestCase):
    def merged(self, raw, faces=1, volume=None):
        self.assertEqual(len(extrusionFaces(raw)), 2)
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
            self.assertTrue(surface.Direction.cross(D).Length <= 1e-9 * D.Length)
        return refined

    def testOnTheSeam(self):
        # the two faces meet on the circle's seam (0 degrees) and at 100 degrees
        self.merged(prism(), volume=math.pi * R * R * LENGTH * math.cos(TILT))

    def testOffTheSeam(self):
        # the two faces meet at 100 and 250 degrees
        raw = sector(100.0, 250.0).fuse(sector(250.0, 460.0))
        self.merged(raw, volume=math.pi * R * R * LENGTH * math.cos(TILT))

    def testPlaced(self):
        raw = prism()
        raw.Placement = PLACED
        self.merged(raw, volume=math.pi * R * R * LENGTH * math.cos(TILT))

    def testBore(self):
        block = Part.makeBox(30, 30, 8, V(-15, -15, 0.5))
        raw = block.cut(prism())
        self.merged(raw)

    def testAcrossTheSeamPartly(self):
        # a box removes y < -3: what is left of the wall is one piece across the seam, in two faces
        raw = prism().cut(Part.makeBox(40, 40, 40, V(-20, -43, -10)))
        self.merged(raw)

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
