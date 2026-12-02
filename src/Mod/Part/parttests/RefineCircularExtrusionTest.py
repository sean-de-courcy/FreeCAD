# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine merges walls extruded from a circle-like curve as cylinder faces (FreeCAD-CH ops#1223,
class M).

A sketch's ellipse whose two radii are equal is a circle, but a prism of it keeps an extrusion
surface (OCCT gives a circle's prism a cylinder, an ellipse's a Geom_SurfaceOfLinearExtrusion), and
the refine had no type for such faces. A pad of it mirrored across its end plane is then two full
turns of one wall that stayed two faces where Onshape has one.

The models: a disc of radius 5 drawn as an ellipse with equal radii, extruded 3 along its normal
(+Z), and its mirror across z = 0, fused. Expected, geometrically: the wall of the round prism of
height 6 is one face on the cylinder of radius 5 about Z; the shape is valid, with the volume
pi r^2 2h and area 2 pi r^2 + 2 pi r 2h; no edge or vertex tolerance past 1e-5, the seam's that the
face fix adds to a full turn (the same model from a true cylinder has it too). The same for
the ellipse drawn as two arcs, a prism stacked on a coaxial cylinder of the same radius, the shape as
a bore in a block, a band notched up to its end circle (class T's path) and a fillet on the merged
face's rim afterwards.

Not a cylinder, and left as they are (their faces keep their extrusion surface, the shape its
volume): an ellipse with unequal radii (radii apart by 1e-6, past the 1e-7 of
FaceTypedCylinder::isEqual(), included), and a circle or round ellipse extruded off its normal (an
elliptic cylinder)."""

import math
import unittest

import FreeCAD as App
import Part

from parttests.RefineNotchedBandTest import wedge

V = App.Vector

R = 5.0
H = 3.0
PLACED = App.Placement(V(5, -3, 2), App.Rotation(V(1, 1, 0), 30))


def relativelyEqual(a, b, tolerance=1e-6):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def ellipse(major=R, minor=R):
    """An ellipse about Z at the origin, its major axis on X"""
    curve = Part.Ellipse()
    curve.MajorRadius = major
    curve.MinorRadius = minor
    return curve


def prism(wire, direction=V(0, 0, H)):
    return Part.Face(wire).extrude(direction)


def mirrored(solid):
    """The solid and its mirror across z = 0, fused (not refined)"""
    return solid.fuse(solid.mirror(V(), V(0, 0, 1)))


def roundPrism():
    return prism(Part.Wire(ellipse().toShape()))


def arcsPrism(split=180):
    """The round ellipse as two arcs, 0 to `split` degrees and on round to 360"""
    curve = ellipse()
    cut = math.radians(split)
    one = Part.ArcOfEllipse(curve, 0.0, cut).toShape()
    two = Part.ArcOfEllipse(curve, cut, 2 * math.pi).toShape()
    return prism(Part.Wire([one, two]))


def extrusionFaces(shape):
    return [f for f in shape.Faces if isinstance(f.Surface, Part.SurfaceOfExtrusion)]


def wall(shape):
    return [
        f
        for f in shape.Faces
        if isinstance(f.Surface, Part.Cylinder)
        and abs(f.Surface.Radius - R) < 1e-7
        and f.Surface.Axis.cross(V(0, 0, 1)).Length < 1e-9
    ]


def maxTolerance(shape):
    return max(
        [e.Tolerance for e in shape.Edges] + [v.Tolerance for v in shape.Vertexes]
    )


class RefineCircularExtrusionTest(unittest.TestCase):
    def merged(self, raw, height, faces):
        """Refine `raw`, whose wall about Z is two or more faces (at least one an extrusion); the
        wall comes out one cylinder face of the given height, the shape `faces` faces"""
        self.assertGreaterEqual(len(extrusionFaces(raw)), 1)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(wall(refined)), 1)
        self.assertEqual(len(extrusionFaces(refined)), 0)
        self.assertEqual(len(refined.Faces), faces)
        self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))
        self.assertTrue(relativelyEqual(refined.Area, raw.Area))
        self.assertTrue(relativelyEqual(wall(refined)[0].Area, 2 * math.pi * R * height))
        # a full turn's merged face gets its seam from the face fix at 1e-5, as a true
        # cylinder's does (Part.makeCylinder mirrored and fused: the same 1e-5)
        self.assertLessEqual(maxTolerance(refined), 1e-5)
        return refined

    def testMirrored(self):
        # Runner #14's shape: two full turns meeting on the mirror plane
        raw = mirrored(roundPrism())
        self.assertEqual(len(extrusionFaces(raw)), 2)
        refined = self.merged(raw, 2 * H, 3)
        self.assertTrue(relativelyEqual(refined.Volume, math.pi * R * R * 2 * H))
        self.assertTrue(
            relativelyEqual(refined.Area, 2 * math.pi * R * R + 2 * math.pi * R * 2 * H)
        )

    def testPlaced(self):
        raw = mirrored(roundPrism())
        raw.Placement = PLACED
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(refined.Faces), 3)
        self.assertEqual(len(extrusionFaces(refined)), 0)
        self.assertTrue(relativelyEqual(refined.Volume, math.pi * R * R * 2 * H))

    def testArcs(self):
        # the round ellipse drawn as two arcs: one wall of two faces before any mirror
        for split in (180, 90, 270):
            with self.subTest(split=split):
                raw = arcsPrism(split)
                self.assertEqual(len(extrusionFaces(raw)), 2)
                self.merged(raw, H, 3)
                self.merged(mirrored(raw), 2 * H, 3)

    def testOnACylinder(self):
        # the round prism stacked on a cylinder of the same radius and axis
        raw = roundPrism().fuse(Part.makeCylinder(R, H, V(0, 0, -H), V(0, 0, 1)))
        self.merged(raw, 2 * H, 3)

    def testBore(self):
        block = Part.makeBox(20, 20, 2 * H, V(-10, -10, -H))
        refined = self.merged(block.cut(mirrored(roundPrism())), 2 * H, 7)
        face = wall(refined)[0]
        # the wall faces the axis
        u, v = face.Surface.parameter(V(-R, 0, 0))
        self.assertGreater(face.normalAt(u, v).x, 0.99)

    def testNotchedUpToTheCircle(self):
        # class T on the converted surface: the wall in two arcs' faces, notched from the bottom up
        # to the top circle at (R, 0, H). It stays two faces on the extrusion surface, as on a
        # cylinder (ops#1297: as one face its boundary touches itself at the notch's apex, and
        # OCCT's booleans on it go wrong)
        for split in (270, 90):
            with self.subTest(split=split):
                raw = arcsPrism(split).cut(wedge(1.5, 1.0))
                refined = raw.removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertEqual(len(wall(refined)), 0)
                curved = [f for f in refined.Faces if not isinstance(f.Surface, Part.Plane)]
                self.assertEqual(len(curved), 2)
                self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))

    def testFilletAfter(self):
        # the next feature on the merged face: a round on its top rim
        refined = mirrored(roundPrism()).removeSplitter()
        rim = [e for e in refined.Edges if abs(e.BoundBox.ZMin - H) < 1e-7 and e.isClosed()]
        self.assertEqual(len(rim), 1)
        filleted = refined.makeFillet(1.0, rim)
        self.assertTrue(filleted.isValid())
        self.assertEqual(len(filleted.Faces), 4)
        # the round removes (1 - pi/4) r^2 of section along the rim, at its centroid's radius (Pappus)
        rf = 1.0
        section = (1 - math.pi / 4) * rf * rf
        centroid = R - rf * (10 - 3 * math.pi) / (12 - 3 * math.pi)
        removed = section * 2 * math.pi * centroid
        self.assertTrue(
            relativelyEqual(filleted.Volume, math.pi * R * R * 2 * H - removed, 1e-5)
        )

    def testNotACylinder(self):
        # each is left as it was: its walls keep their extrusion surfaces, the shape its volume
        cases = {
            "unequal radii": prism(Part.Wire(ellipse(R, 4.0).toShape())),
            "radii 1e-6 apart": prism(Part.Wire(ellipse(R, R - 1e-6).toShape())),
            "round ellipse off its normal": prism(
                Part.Wire(ellipse().toShape()), V(1.0, 0, H)
            ),
            "circle off its normal": prism(
                Part.Wire(Part.makeCircle(R, V(), V(0, 0, 1))), V(1.0, 0, H)
            ),
        }
        for name, solid in cases.items():
            with self.subTest(case=name):
                raw = mirrored(solid)
                before = len(extrusionFaces(raw))
                self.assertGreaterEqual(before, 2)
                refined = raw.removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertEqual(len(extrusionFaces(refined)), before)
                self.assertEqual(len(wall(refined)), 0)
                self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))

    def testRadiiWithinTolerance(self):
        # radii 1e-9 apart: a circle to 1e-7, merged as one
        raw = mirrored(prism(Part.Wire(ellipse(R, R - 1e-9).toShape())))
        self.merged(raw, 2 * H, 3)


if __name__ == "__main__":
    unittest.main()
