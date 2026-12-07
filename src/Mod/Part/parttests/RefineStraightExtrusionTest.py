# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine merges walls extruded from a straight B-spline or Bezier curve as plane faces
(FreeCAD-CH ops#1303, site L).

A spline whose poles all lie on one line is a straight segment (the curve lies in the convex hull
of its poles), but OCCT keeps its prism a Geom_SurfaceOfLinearExtrusion, which the refine typed as
nothing it merges. Two such walls in line, or one in line with a plane wall, then stayed two faces
where Onshape has one plane (a sketch's spline segments that evaluate straight come in this way).

The models: a 10 x 10 square in z = 0 whose bottom side (y = 0) is drawn as two straight cubic
B-splines meeting in line at (5, 0), extruded 2 along +Z. Expected, geometrically: the bottom wall
is one plane face of area 10 x 2, the solid has 6 faces, all planes, is valid, and keeps its
volume 200 and area 280. The same for a spline in line with a line segment, a Bezier curve, the prism placed off the origin, extruded off the normal (a parallelepiped wall),
mirrored across z = 0 (two walls in line on top of each other), as a pocket in a block, a spline of
two spans with unevenly spaced poles, and a blind hole through the merged wall.

Not straight, and left as they are (their walls keep their extrusion surface, the solid its
volume): a spline whose inner poles are off the line by 1e-3, and by 1e-6 (past the 1e-7 of
FaceTypedPlane's grouping), and a rational straight spline (its pcurves on a merged plane would
be approximations, and the volume came out 6e-5 off)."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector

S = 10.0
H = 2.0
PLACED = App.Placement(V(5, -3, 2), App.Rotation(V(1, 1, 0), 30))


def relativelyEqual(a, b, tolerance=1e-6):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def straightCubic(a, b, offset=0.0, weights=None):
    """A clamped cubic B-spline from a to b with 4 evenly spaced poles on the line; the inner two
    moved `offset` along +Y (off the line when nonzero)"""
    poles = [a + (b - a) * (k / 3.0) for k in range(4)]
    poles[1] = poles[1] + V(0, offset, 0)
    poles[2] = poles[2] + V(0, offset, 0)
    curve = Part.BSplineCurve()
    curve.buildFromPolesMultsKnots(poles, [4, 4], [0.0, 1.0], False, 3, weights)
    return curve


def square(bottom):
    """The 10 x 10 square's wire with the given edges as its bottom side, (0,0) to (S,0)"""
    corners = [V(S, 0, 0), V(S, S, 0), V(0, S, 0), V(0, 0, 0)]
    sides = [Part.LineSegment(corners[k], corners[k + 1]).toShape() for k in range(3)]
    return Part.Wire(Part.__sortEdges__(list(bottom) + sides))


def twoSplines(offset=0.0):
    middle = V(S / 2, 0, 0)
    return [
        straightCubic(V(0, 0, 0), middle, offset).toShape(),
        straightCubic(middle, V(S, 0, 0), offset).toShape(),
    ]


def prism(wire, direction=V(0, 0, H)):
    return Part.Face(wire).extrude(direction)


def extrusionFaces(shape):
    return [f for f in shape.Faces if isinstance(f.Surface, Part.SurfaceOfExtrusion)]


def planeFaces(shape):
    return [f for f in shape.Faces if isinstance(f.Surface, Part.Plane)]


class RefineStraightExtrusionTest(unittest.TestCase):
    def merged(self, raw, faces, bottomArea):
        """Refine `raw`, whose bottom wall (on y = 0) is two or more faces (at least one an
        extrusion); it comes out one plane face of the given area, the shape `faces` planes"""
        self.assertGreaterEqual(len(extrusionFaces(raw)), 1)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(extrusionFaces(refined)), 0)
        self.assertEqual(len(refined.Faces), faces)
        self.assertEqual(len(planeFaces(refined)), faces)
        self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))
        self.assertTrue(relativelyEqual(refined.Area, raw.Area))
        bottom = [
            f
            for f in refined.Faces
            if abs(f.Surface.Axis.dot(V(0, 1, 0))) > 1 - 1e-12
            and abs(f.CenterOfMass.y) < 1e-7
        ]
        self.assertEqual(len(bottom), 1)
        self.assertTrue(relativelyEqual(bottom[0].Area, bottomArea))
        return refined

    def testInLine(self):
        # the repro of site L: two straight cubics meeting in line
        raw = prism(square(twoSplines()))
        self.assertEqual(len(extrusionFaces(raw)), 2)
        refined = self.merged(raw, 6, S * H)
        self.assertTrue(relativelyEqual(refined.Volume, S * S * H))
        self.assertTrue(relativelyEqual(refined.Area, 2 * S * S + 4 * S * H))

    def testWithALine(self):
        # a straight spline in line with a line segment: the wall merges with the plane wall
        middle = V(S / 2, 0, 0)
        bottom = [
            straightCubic(V(0, 0, 0), middle).toShape(),
            Part.LineSegment(middle, V(S, 0, 0)).toShape(),
        ]
        raw = prism(square(bottom))
        self.assertEqual(len(extrusionFaces(raw)), 1)
        self.merged(raw, 6, S * H)

    def testRational(self):
        # a rational spline is left as it is: on a merged plane its pcurves would be OCCT's
        # approximations, and the area and volume came out 6e-5 off (the merged wall's own mesh
        # had the exact area); the walls stay two extrusion faces
        middle = V(S / 2, 0, 0)
        bottom = [
            straightCubic(V(0, 0, 0), middle, weights=[1.0, 2.0, 2.0, 1.0]).toShape(),
            straightCubic(middle, V(S, 0, 0), weights=[1.0, 0.5, 3.0, 1.0]).toShape(),
        ]
        raw = prism(square(bottom))
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(extrusionFaces(refined)), 2)
        self.assertEqual(len(refined.Faces), 7)
        self.assertTrue(relativelyEqual(refined.Volume, S * S * H))

    def testBezier(self):
        middle = V(S / 2, 0, 0)
        first = Part.BezierCurve()
        first.setPoles([V(0, 0, 0), V(1, 0, 0), V(3, 0, 0), middle])
        second = Part.BezierCurve()
        second.setPoles([middle, V(7, 0, 0), V(S, 0, 0)])
        self.merged(prism(square([first.toShape(), second.toShape()])), 6, S * H)

    def testPlaced(self):
        raw = prism(square(twoSplines()))
        raw.Placement = PLACED
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(refined.Faces), 6)
        self.assertEqual(len(planeFaces(refined)), 6)
        self.assertTrue(relativelyEqual(refined.Volume, S * S * H))

    def testOblique(self):
        # extruded off the normal, along (1, 0, 2): the bottom wall is still one plane, a
        # parallelogram of base 10 and height 2 in y = 0
        raw = prism(square(twoSplines()), V(1, 0, H))
        refined = self.merged(raw, 6, S * H)
        self.assertTrue(relativelyEqual(refined.Volume, S * S * H))

    def testMirrored(self):
        # two walls in line on top of each other, as well as side by side
        one = prism(square(twoSplines()))
        raw = one.fuse(one.mirror(V(), V(0, 0, 1)))
        self.assertEqual(len(extrusionFaces(raw)), 4)
        refined = self.merged(raw, 6, S * 2 * H)
        self.assertTrue(relativelyEqual(refined.Volume, S * S * 2 * H))

    def testPocket(self):
        # the profile cut 1 deep into the top of a 20 x 20 x 5 block: 6 + 5 = 11 faces
        block = Part.makeBox(20, 20, 5, V(-5, -5, -5))
        raw = block.cut(prism(square(twoSplines()), V(0, 0, -1)))
        refined = self.merged(raw, 11, S * 1)
        self.assertTrue(relativelyEqual(refined.Volume, 20 * 20 * 5 - S * S))

    def testMultiSpan(self):
        # Onshape's splines have several spans and unevenly spaced poles: a cubic with an inner
        # knot at 0.3 and poles at x = 0, 0.4, 2.1, 3, 5. The merged wall is the 10 x 2 rectangle:
        # its triangulation (exact for a plane bounded by straight edges) has area 20 to 1e-9. The
        # area and volume readouts are OCCT's integration, already 2.5e-6 off on the unrefined
        # solid with this curve (and on a face bounded by it, on any surface: OCCT debt, not the
        # merge's), 3.9e-6 after it; they are held to 1e-5
        curve = Part.BSplineCurve()
        poles = [V(x, 0, 0) for x in (0.0, 0.4, 2.1, 3.0, S / 2)]
        curve.buildFromPolesMultsKnots(poles, [4, 1, 4], [0.0, 0.3, 1.0], False, 3)
        bottom = [curve.toShape(), straightCubic(V(S / 2, 0, 0), V(S, 0, 0)).toShape()]
        raw = prism(square(bottom))
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(extrusionFaces(refined)), 0)
        self.assertEqual(len(planeFaces(refined)), 6)
        wall = [f for f in refined.Faces if abs(f.CenterOfMass.y) < 1e-4]
        self.assertEqual(len(wall), 1)
        points, triangles = wall[0].tessellate(0.01)
        meshed = sum(
            (points[j] - points[i]).cross(points[k] - points[i]).Length / 2
            for i, j, k in triangles
        )
        self.assertTrue(relativelyEqual(meshed, S * H, 1e-9))
        self.assertTrue(relativelyEqual(refined.Volume, S * S * H, 1e-5))
        self.assertTrue(relativelyEqual(refined.Area, 2 * S * S + 4 * S * H, 1e-5))

    def testHole(self):
        # a blind hole of radius 0.5, 1 deep, through the bottom wall across the joint: the wall is
        # one plane face with the hole's circle as its second wire (a merge with holes, which the
        # direct plane path leaves to the sewn path for these walls); 6 + 2 faces
        middle = V(S / 2, 0, 0)
        bottoms = {
            "splines": twoSplines(),
            "spline and line": [
                Part.LineSegment(V(0, 0, 0), middle).toShape(),
                straightCubic(middle, V(S, 0, 0)).toShape(),
            ],
        }
        for name, bottom in bottoms.items():
            with self.subTest(bottom=name):
                hole = Part.makeCylinder(0.5, 2, V(S / 2, -1, 1), V(0, 1, 0))
                raw = prism(square(bottom)).cut(hole)
                refined = raw.removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertEqual(len(extrusionFaces(refined)), 0)
                self.assertEqual(len(refined.Faces), 8)
                wall = [
                    f
                    for f in refined.Faces
                    if isinstance(f.Surface, Part.Plane) and abs(f.CenterOfMass.y) < 1e-7
                ]
                self.assertEqual(len(wall), 1)
                self.assertEqual(len(wall[0].Wires), 2)
                self.assertTrue(relativelyEqual(wall[0].Area, S * H - math.pi * 0.25, 1e-9))
                volume = S * S * H - math.pi * 0.25
                self.assertTrue(relativelyEqual(refined.Volume, volume, 1e-9))

    def testNearlyStraight(self):
        # inner poles 5e-8 off the line, inside the 1e-7 straightness: merged or not, the shape is
        # valid and keeps its volume
        raw = prism(square(twoSplines(5e-8)))
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertIn(len(refined.Faces), (6, 7))
        self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))

    def testNotStraight(self):
        # inner poles off the line: a curved wall, never a plane; the two walls stay
        for offset in (1e-3, 1e-6):
            with self.subTest(offset=offset):
                raw = prism(square(twoSplines(offset)))
                refined = raw.removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertEqual(len(extrusionFaces(refined)), 2)
                self.assertEqual(len(refined.Faces), 7)
                self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))
