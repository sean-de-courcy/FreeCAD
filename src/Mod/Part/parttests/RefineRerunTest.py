# SPDX-License-Identifier: LGPL-2.1-or-later

"""A rerun of the face uniter starts from the input's own vertices (FreeCAD-CH ops#1334, Main
Layer (1)).

BRepLib_MakeWire, chaining a plane group's boundary edges, meets an edge whose end vertex is not a
wire vertex but lies within the tolerance of one, or holds one within its own: it moves that wire
vertex in place (BRep_Builder::UpdateVertex) to the centre of a sphere holding both tolerance
spheres, here onto the edge's vertex, and widens its tolerance. That vertex is the input's, shared with the faces
around it. When the group's merge is then refused and the uniter runs again, the vertex's tolerance
was put back but not its point, so the faces left unmerged next to it had a vertex off their edges
and the refined solid was invalid (FF1010 Case #84).

The model: a prism of height 5 over the outline (0, 0), (20, 0), (20, 10), (20 - 0.6 d, 10 + 0.8 d),
(10, 10), (0, 10), built as two halves side by side and fused, so its top and bottom are each two
coplanar faces. Its outline has one short edge of length d; the vertices (20, 10, 0) and (20, 10, 5)
at one end of it get tolerance 0.01 > d (the extrusion makes each top vertex a translated copy of
the bottom one, one TShape for both). The bottom group's wire reaches the short edge's other vertex
first and moves it onto (20, 10, 0); the bottom's merge, whose short edge then starts and ends at
one point, is refused, and the uniter runs again. Expected, geometrically: the refined solid is
valid with the prism's volume; the top and the front wall each become one face and the bottom stays
two (9 faces: with 8 the move did not happen and the rerun was not tested); the input is
unchanged."""

import unittest

import FreeCAD as App
import Part

V = App.Vector

H = 5.0
TOLERANCE = 0.01


def outline(d):
    return [(0, 0), (20, 0), (20, 10), (20 - 0.6 * d, 10 + 0.8 * d), (10, 10), (0, 10)]


def prism(points):
    wire = Part.makePolygon([V(x, y, 0) for x, y in points] + [V(points[0][0], points[0][1], 0)])
    return Part.Face(wire).extrude(V(0, 0, H))


def area(points):
    return 0.5 * abs(
        sum(
            x0 * y1 - x1 * y0
            for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1])
        )
    )


def shortEdgePrism(d):
    left = prism([(0, 0), (10, 0), (10, 10), (0, 10)])
    right = prism([(10, 0), (20, 0), (20, 10), (20 - 0.6 * d, 10 + 0.8 * d), (10, 10)])
    solid = Part.Solid(left.fuse(right).Shells[0])
    corner = [
        v
        for v in solid.Vertexes
        if v.Point.isEqual(V(20, 10, 0), 1e-9) or v.Point.isEqual(V(20, 10, H), 1e-9)
    ]
    assert len(corner) == 2, len(corner)
    for vertex in corner:
        vertex.fixTolerance(TOLERANCE)
    return solid


class RefineRerunTest(unittest.TestCase):
    def check(self, d):
        solid = shortEdgePrism(d)
        self.assertTrue(solid.isValid())
        self.assertEqual(len(solid.Faces), 11)
        before = [(v.Point, v.Tolerance) for v in solid.Vertexes]
        refined = solid.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(refined.Faces), 9)
        self.assertAlmostEqual(refined.Volume, area(outline(d)) * H, delta=1e-6)
        tops = [f for f in refined.Faces if abs(f.CenterOfMass.z - H) < 1e-9]
        self.assertEqual(len(tops), 1)
        bottoms = [f for f in refined.Faces if abs(f.CenterOfMass.z) < 1e-9]
        self.assertEqual(len(bottoms), 2)
        fronts = [f for f in refined.Faces if abs(f.CenterOfMass.y) < 1e-9]
        self.assertEqual(len(fronts), 1)
        self.assertEqual([(v.Point, v.Tolerance) for v in solid.Vertexes], before)

    def testShortEdgeInsideAVertexTolerance(self):
        self.check(0.005)

    def testShorterEdgeInsideAVertexTolerance(self):
        self.check(0.002)


if __name__ == "__main__":
    unittest.main()
