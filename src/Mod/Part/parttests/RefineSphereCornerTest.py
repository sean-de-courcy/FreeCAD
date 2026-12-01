# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine merges a sphere patch in two faces wherever the sphere's frame puts its pole and seam
(FreeCAD-CH ops#1223, class R).

A fillet's corner sphere revolved about an axis through a corner of the patch comes out in two
faces split along a quarter circle, with the sphere's pole on the patch's boundary. On that frame
the refine refused the pair (a boundary running into a pole, a wire round the axis), so the corner
stayed two faces where Onshape has one (Runner Clamp #10).

The model: the octant x, y, z >= 0 of a ball of radius 4 about (1, 2, 3), made of its two halves
x <= y and x >= y (each the ball's common with a prism), fused: three quarter discs and a sphere
patch in two faces sharing the quarter circle in the plane x = y. The ball's frame axis is varied:
its pole at the patch's corner on Z, on the patch's edge between X and Y (on the split), inside the
patch on the split, outside the patch, and the south pole inside. Expected, geometrically: the patch
is one face of area pi r^2 / 2 on the sphere; the shape is valid with 4 faces and volume pi r^3 / 6.

Unchanged: a box corner with three equal fillets keeps its one corner sphere face; a hemisphere in
two quarter-sphere faces (a patch past 80 degrees from its centre of mass) is left valid with its
volume."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector

R = 4.0
C = V(1, 2, 3)
L = 10.0


def relativelyEqual(a, b, tolerance=1e-6):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def halfPrism(upper):
    """The quadrant's half y >= x (`upper`) or y <= x, z from 0 to L, at C"""
    corner = V(0, L, 0) if upper else V(L, 0, 0)
    wire = Part.makePolygon([C, C + corner, C + V(L, L, 0), C])
    return Part.Face(wire).extrude(V(0, 0, L))


def octant(axis):
    ball = Part.makeSphere(R, C, axis)
    return ball.common(halfPrism(True)).fuse(ball.common(halfPrism(False)))


def spheres(shape):
    return [f for f in shape.Faces if isinstance(f.Surface, Part.Sphere)]


class RefineSphereCornerTest(unittest.TestCase):
    def testOctantInTwo(self):
        axes = {
            "pole at the corner": V(0, 0, 1),
            "pole on the edge, on the split": V(1, 1, 0),
            "pole inside, on the split": V(1, 1, 1),
            "pole outside": V(1, -1, 0),
            "south pole inside": V(-1, -1, -1),
            "pole at the corner on X": V(1, 0, 0),
        }
        for name, axis in axes.items():
            with self.subTest(case=name):
                raw = octant(axis)
                # two halves; with a pole inside, the frame's seam splits one of them again
                self.assertGreaterEqual(len(spheres(raw)), 2)
                refined = raw.removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertEqual(len(spheres(refined)), 1)
                self.assertEqual(len(refined.Faces), 4)
                self.assertTrue(relativelyEqual(spheres(refined)[0].Area, math.pi * R * R / 2))
                self.assertTrue(relativelyEqual(refined.Volume, math.pi * R**3 / 6))
                # the patch faces out of the ball
                face = spheres(refined)[0]
                point = C + V(1, 1, 1).normalize() * R
                u, v = face.Surface.parameter(point)
                self.assertGreater(face.normalAt(u, v).dot(V(1, 1, 1).normalize()), 0.99)

    def testPlaced(self):
        raw = octant(V(0, 0, 1))
        raw.Placement = App.Placement(V(5, -3, 2), App.Rotation(V(1, 1, 0), 30))
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(spheres(refined)), 1)
        self.assertTrue(relativelyEqual(refined.Volume, math.pi * R**3 / 6))

    def testAsAPocket(self):
        # the octant cut from a block: the patch faces the ball's centre
        block = Part.makeBox(L, L, L, C + V(-1, -1, -1))
        raw = block.cut(octant(V(0, 0, 1)))
        self.assertEqual(len(spheres(raw)), 2)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(spheres(refined)), 1)
        self.assertTrue(relativelyEqual(refined.Volume, L**3 - math.pi * R**3 / 6))
        face = spheres(refined)[0]
        point = C + V(1, 1, 1).normalize() * R
        u, v = face.Surface.parameter(point)
        self.assertLess(face.normalAt(u, v).dot(V(1, 1, 1).normalize()), -0.99)

    def testBoxCorner(self):
        box = Part.makeBox(10, 10, 10)
        corner = V(10, 10, 10)
        edges = [e for e in box.Edges if any(v.Point.isEqual(corner, 1e-9) for v in e.Vertexes)]
        filleted = box.makeFillet(2.0, edges)
        refined = filleted.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(spheres(refined)), 1)
        self.assertEqual(len(refined.Faces), len(filleted.Faces))
        self.assertTrue(relativelyEqual(spheres(refined)[0].Area, math.pi * 2.0 * 2.0 / 2))

    def testHemisphereLeftValid(self):
        # two quarter spheres: past 80 degrees from the centre of mass, not this path's
        ball = Part.makeSphere(R, C, V(1, 0, 0))
        half = Part.makeBox(L, 2 * L, 2 * L, C + V(-L / 2, 0, -L))
        upper = ball.common(half.common(Part.makeBox(2 * L, 2 * L, L, C + V(-L, -L, 0))))
        lower = ball.common(half.common(Part.makeBox(2 * L, 2 * L, L, C + V(-L, -L, -L))))
        raw = upper.fuse(lower)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertTrue(relativelyEqual(refined.Volume, 2 * math.pi * R**3 / 3))
        self.assertLessEqual(len(refined.Faces), len(raw.Faces))


if __name__ == "__main__":
    unittest.main()
