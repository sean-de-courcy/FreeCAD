# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine merges pieces of one surface of revolution (FreeCAD-CH ops#1334).

A circle whose plane holds the axis and whose centre is nearer the axis than its radius, swept
about the axis, is no torus: OCCT keeps it as a surface of revolution. Its outer arc, between the
two points where the circle crosses the axis, swept a quarter turn bounds a solid whose curved face
meets the axis at an apex at each end. The refine had no type for this surface, so a cut that split
the face left it in pieces (FF1010 Case, Main Layer: such corners in sectors, and slivers a cut
split off them).

The model: that solid, its two halves (by a plane square to the axis through the circle's centre,
or by a half plane of the axis) fused again. Expected, geometrically: one curved face, on a surface
of revolution, with the two halves' curved area; the shape is valid with the halves' volume. Two
quarter turns about the same axis from circles of different radius stay two faces."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector

AXIS = V(1, 0, 0)


def relativelyEqual(a, b, tolerance=1e-6):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def spindle(radius=5.0, offset=3.0, angle=90.0):
    """The outer arc of a circle of `radius` about (0, `offset`, 0) in the XY plane, closed along the
    X axis, swept `angle` degrees about the X axis"""
    a = math.sqrt(radius * radius - offset * offset)
    start, top, end = V(a, 0, 0), V(0, offset + radius, 0), V(-a, 0, 0)
    arc = Part.Arc(start, top, end).toShape()
    profile = Part.Face(Part.Wire([arc, Part.LineSegment(end, start).toShape()]))
    return profile.revolve(V(0, 0, 0), AXIS, angle)


def revolutions(shape):
    return [f for f in shape.Faces if f.Surface.__class__.__name__ == "SurfaceOfRevolution"]


class RefineRevolutionTest(unittest.TestCase):
    def check(self, whole, raw):
        self.assertGreaterEqual(len(revolutions(raw)), 2)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(revolutions(refined)), 1)
        self.assertEqual(len(refined.Faces), len(whole.Faces))
        self.assertTrue(
            relativelyEqual(revolutions(refined)[0].Area, sum(f.Area for f in revolutions(raw)))
        )
        self.assertTrue(relativelyEqual(refined.Volume, whole.Volume))
        refined.check(True)

    def testSurfaceIsNoTorus(self):
        # the premise: OCCT keeps this sweep as a surface of revolution
        self.assertEqual(len(revolutions(spindle())), 1)

    def testHalvesAcrossTheAxis(self):
        # split square to the axis: each half has one apex; the merged face has both
        whole = spindle()
        left = whole.common(Part.makeBox(20, 20, 20, V(-20, -10, -10)))
        right = whole.common(Part.makeBox(20, 20, 20, V(0, -10, -10)))
        self.check(whole, left.fuse(right))

    def testHalvesAroundTheAxis(self):
        # split by the half plane of the axis at 45 degrees: both halves meet both apexes
        whole = spindle()
        cutter = Part.makeBox(20, 20, 20, V(-10, 0, 0))
        cutter.rotate(V(0, 0, 0), AXIS, 45)
        first = whole.common(cutter)
        second = whole.cut(cutter)
        self.check(whole, first.fuse(second))

    def testOtherRadiusStaysApart(self):
        one = spindle(5.0, 3.0, 90.0)
        two = spindle(5.5, 3.0, 90.0)
        two.rotate(V(0, 0, 0), AXIS, 90)
        raw = one.fuse(two)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(revolutions(refined)), len(revolutions(raw)))


if __name__ == "__main__":
    unittest.main()
