# SPDX-License-Identifier: LGPL-2.1-or-later

"""A pad or pocket's walls on straight splines are planes, and two such walls in line are one face
after refine (FreeCAD-CH ops#1223, class L).

A sketch spline whose poles all lie on one line is a straight segment, but OCCT's prism gives its
wall a linear-extrusion surface and keeps its edges as B-splines. The refine had no type for such
walls, and its edge fuse joins only edges on one curve, so where two straight splines of a profile
meet in line the result kept two walls and two edges at top and bottom where Onshape has one each
(Case Base #82, FGF Case Base #83: 14 such joints, 14 faces, 42 edges and 28 vertices more than
Onshape). After the prism, walls on straight splines are now planes and their straight edges lines
(`makePrismCanonical`, the loft's own conversion; the topology and its order are kept, so the names
are), and the existing refine merges them.

The models (designed, no file): a 10 x 4 rectangle whose bottom side is two cubic splines in line,
(0,0)-(5,0) and (5,0)-(10,0), with their inner poles unevenly spaced, padded 3. Expected,
geometrically: with refine, the box: 6 plane faces, 12 edges, 8 vertices, volume 120. Without
refine: the same 7 faces, 15 edges and 10 vertices as before, but every wall a plane and every
straight edge a line. The same through a pocket, on a placed sketch, mid-plane, and with a fillet
on the merged wall's top edge afterwards (volume 120 - (1 - pi/4) r^2 10).

Not straight, and left as it was: a spline with an inner pole 2e-6 off the line (past
Precision::Confusion()) keeps its extrusion surface, and its wall stays apart.

The spline next to a line segment in line merges too (one wall): what Onshape does there is an
open oracle row (ops#1223); a wall on a straight spline as a plane follows the loft's rule.
"""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector


def straightSpline(a, b, off=0.0):
    """A cubic B-spline from a to b with its inner poles at 0.2 and 0.7 of the way; the 0.2 pole moved
    `off` square to the line in the sketch plane"""
    d = b - a
    side = V(-d.y, d.x, 0).normalize() * off if off else V()
    poles = [a, a + d * 0.2 + side, a + d * 0.7, b]
    curve = Part.BSplineCurve()
    curve.buildFromPolesMultsKnots(poles, [4, 4], [0.0, 1.0], False, 3)
    return curve


def line(a, b):
    return Part.LineSegment(a, b)


def profile(second="spline", off=0.0):
    """The 10 x 4 rectangle, its bottom side in two pieces in line"""
    pieces = [straightSpline(V(0, 0, 0), V(5, 0, 0), off)]
    if second == "spline":
        pieces.append(straightSpline(V(5, 0, 0), V(10, 0, 0)))
    else:
        pieces.append(line(V(5, 0, 0), V(10, 0, 0)))
    pieces += [
        line(V(10, 0, 0), V(10, 4, 0)),
        line(V(10, 4, 0), V(0, 4, 0)),
        line(V(0, 4, 0), V(0, 0, 0)),
    ]
    return pieces


class TestPrismStraightSplines(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("PrismStraightSplines")
        self.body = self.doc.addObject("PartDesign::Body", "Body")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def sketch(self, geometry, placement=None):
        sketch = self.body.newObject("Sketcher::SketchObject", "Sketch")
        if placement:
            sketch.Placement = placement
        for g in geometry:
            sketch.addGeometry(g, False)
        return sketch

    def pad(self, sketch, refine=True, length=3.0, midplane=False):
        pad = self.body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sketch
        pad.Length = length
        pad.Refine = refine
        if midplane:
            pad.SideType = "Symmetric"
        self.doc.recompute()
        self.assertTrue(pad.isValid(), pad.getStatusString())
        return pad

    def counts(self, shape):
        return len(shape.Faces), len(shape.Edges), len(shape.Vertexes)

    def assertBox(self, shape, volume=120.0):
        self.assertTrue(shape.isValid())
        self.assertEqual(self.counts(shape), (6, 12, 8))
        self.assertTrue(all(isinstance(f.Surface, Part.Plane) for f in shape.Faces))
        self.assertAlmostEqual(shape.Volume, volume, places=6)

    def testTwoStraightSplinesPadOneWall(self):
        self.assertBox(self.pad(self.sketch(profile())).Shape)

    def testUnrefinedWallsArePlanes(self):
        shape = self.pad(self.sketch(profile()), refine=False).Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(self.counts(shape), (7, 15, 10))
        self.assertTrue(all(isinstance(f.Surface, Part.Plane) for f in shape.Faces))
        self.assertTrue(all(isinstance(e.Curve, Part.Line) for e in shape.Edges))
        self.assertAlmostEqual(shape.Volume, 120.0, places=6)

    def testPlacedSketch(self):
        placement = App.Placement(V(5, -3, 2), App.Rotation(V(1, 1, 0), 30))
        self.assertBox(self.pad(self.sketch(profile(), placement)).Shape)

    def testMidplane(self):
        self.assertBox(self.pad(self.sketch(profile()), midplane=True).Shape)

    def testPocketThroughABlock(self):
        block = [
            line(V(-5, -5, 0), V(15, -5, 0)),
            line(V(15, -5, 0), V(15, 9, 0)),
            line(V(15, 9, 0), V(-5, 9, 0)),
            line(V(-5, 9, 0), V(-5, -5, 0)),
        ]
        self.pad(self.sketch(block), length=5.0)
        pocket = self.body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = self.sketch(profile(), App.Placement(V(0, 0, 5), App.Rotation()))
        pocket.Type = "ThroughAll"
        pocket.Refine = True
        self.doc.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        shape = pocket.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(self.counts(shape), (10, 24, 16))
        self.assertAlmostEqual(shape.Volume, 20 * 14 * 5 - 10 * 4 * 5, places=6)

    def testSplineThenLineInLine(self):
        self.assertBox(self.pad(self.sketch(profile(second="line"))).Shape)

    def testNearlyStraightSplineStaysApart(self):
        shape = self.pad(self.sketch(profile(off=2e-6))).Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Faces), 7)
        self.assertEqual(
            len([f for f in shape.Faces if isinstance(f.Surface, Part.SurfaceOfExtrusion)]), 1
        )

    def testFilletOnTheMergedWall(self):
        pad = self.pad(self.sketch(profile()))
        edges = [
            i
            for i, e in enumerate(pad.Shape.Edges, 1)
            if abs(e.Length - 10.0) < 1e-9
            and abs(e.BoundBox.YMax) < 1e-9
            and abs(e.BoundBox.ZMin - 3.0) < 1e-9
        ]
        self.assertEqual(len(edges), 1)
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, ["Edge%d" % edges[0]])
        fillet.Radius = 1.0
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertTrue(fillet.Shape.isValid())
        self.assertAlmostEqual(fillet.Shape.Volume, 120.0 - (1 - math.pi / 4) * 10.0, places=5)
