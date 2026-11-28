# SPDX-License-Identifier: LGPL-2.1-or-later

"""A refine that merges a plane with many holes builds it without the face fix's search for
self-intersecting wires, and is the same refine as before (FreeCAD-CH ops#1144).

The face fix of a merged plane with holes (modelRefine.cpp, FaceTypedPlane::buildFace) ran
ShapeFix_IntersectionTool's search for self-intersecting wires, which costs the square of the
face's edges: on a plate with a thousand pockets, about 55 s in each of its two passes. The wires
come from the edges of valid faces, so the fix now runs without that search, and only a face that
fails the check then is fixed again with it.

Designed models, every expected value geometric:
- Plate: two boxes 50 x 100 x 10 side by side, fused without refine (the top, bottom, front and back
  are two faces each), with a 20 x 20 grid of blind square pockets 2 x 2 x 2 at a pitch of 4, none
  across x = 50. Refined: one top face with 400 holes, one bottom, four sides, 400 floors and 1600
  pocket walls (2006 faces); the top's outer wire 4 edges; volume 100 * 100 * 10 - 400 * 8.
- Tangent pockets (the skeptic's case 6 of ops#1153): the same split plate, three blind round
  pockets r 3, depth 2: one whose rim is at `gap` from the front side, two whose rims are `gap`
  apart. Gaps 0, 1e-6 and 1e-4 mm. Refined: fewer faces than unrefined, valid, volume analytic,
  the back's chain along y = 100 one edge.
- A hole touching the outer wire (case 7): a square pocket turned 45 degrees whose corner lies on
  the front side. Refined: valid, volume analytic, fewer faces than unrefined (the touching group
  merges, or stays apart alone: never the whole refine lost)."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector

PLATE_VOLUME = 100.0 * 100.0 * 10.0


def splitPlate():
    """Two boxes 50 x 100 x 10 side by side, fused without refine"""
    left = Part.makeBox(50, 100, 10)
    right = Part.makeBox(50, 100, 10, V(50, 0, 0))
    return left.fuse(right)


def topFaces(shape):
    return [
        f
        for f in shape.Faces
        if f.Surface.__class__.__name__ == "Plane"
        and abs(abs(f.Surface.Axis.z) - 1) < 1e-9
        and abs(f.CenterOfMass.z - 10) < 1e-6
    ]


def edgesOnLine(face, y, z):
    """The face's edges on the line y, z (along x)"""
    return [
        e
        for e in face.Edges
        if all(abs(v.Point.y - y) < 1e-6 and abs(v.Point.z - z) < 1e-6 for v in e.Vertexes)
    ]


class RefinePlaneHolesTest(unittest.TestCase):
    def assertSolid(self, shape, volume):
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-6 * volume)

    def testAPlateWithFourHundredPocketsMergesAsBefore(self):
        """The stand-in: one top face with 400 holes, the counts and volume of the refine before"""
        plate = splitPlate()
        pockets = []
        for i in range(20):
            for j in range(20):
                x = 10 + 4 * i + (1 if i >= 10 else 0)  # none across x = 50
                pockets.append(Part.makeBox(2, 2, 2, V(x, 10 + 4 * j, 8)))
        cut = plate.cut(Part.makeCompound(pockets))
        self.assertGreater(len(topFaces(cut)), 1)
        refined = cut.removeSplitter()
        self.assertSolid(refined, PLATE_VOLUME - 400 * 8)
        self.assertEqual(len(refined.Faces), 1 + 1 + 4 + 400 + 1600)
        top = topFaces(refined)
        self.assertEqual(len(top), 1)
        self.assertEqual(len(top[0].Wires), 401)
        self.assertEqual(len(top[0].OuterWire.Edges), 4)
        self.assertAlmostEqual(top[0].Area, 100 * 100 - 400 * 4, delta=1e-6)

    def testPocketsTangentToTheSideAndToEachOtherMerge(self):
        """Case 6: rims at gap 0, 1e-6 and 1e-4 from the side and from each other"""
        for gap in (0.0, 1e-6, 1e-4):
            with self.subTest(gap=gap):
                plate = splitPlate()
                r = 3.0
                tools = [
                    Part.makeCylinder(r, 2, V(20, r + gap, 8)),
                    Part.makeCylinder(r, 2, V(70, 50, 8)),
                    Part.makeCylinder(r, 2, V(70 + 2 * r + gap, 50, 8)),
                ]
                cut = plate.cut(Part.makeCompound(tools))
                refined = cut.removeSplitter()
                self.assertLess(len(refined.Faces), len(cut.Faces))
                self.assertSolid(refined, PLATE_VOLUME - 3 * math.pi * r * r * 2)
                back = [
                    f
                    for f in refined.Faces
                    if f.Surface.__class__.__name__ == "Plane"
                    and abs(abs(f.Surface.Axis.y) - 1) < 1e-9
                    and abs(f.CenterOfMass.y - 100) < 1e-6
                ]
                self.assertEqual(len(back), 1)
                self.assertEqual(len(edgesOnLine(back[0], 100, 10)), 1)

    def testAHoleTouchingTheOuterWireKeepsTheRefine(self):
        """Case 7: a square pocket turned 45 degrees with a corner on the front side"""
        plate = splitPlate()
        half = 2.0  # half diagonal
        pocket = Part.makePolygon(
            [V(20, 0, 8), V(20 + half, half, 8), V(20, 2 * half, 8), V(20 - half, half, 8), V(20, 0, 8)]
        )
        tool = Part.Face(pocket).extrude(V(0, 0, 2))
        cut = plate.cut(tool)
        refined = cut.removeSplitter()
        self.assertLess(len(refined.Faces), len(cut.Faces))
        self.assertSolid(refined, PLATE_VOLUME - 2 * half * half * 2)


if __name__ == "__main__":
    unittest.main()
