# SPDX-License-Identifier: LGPL-2.1-or-later

"""A B-spline group with an INTERNAL edge on a member face merges as it does without the edge
(FreeCAD-CH ops#1303, U-a2).

A dangling edge on a face of a B-spline group (one end on the face's boundary, the edge INTERNAL,
alone in an open wire) made FaceTypedBSpline::buildFace throw: the edge has no vertex of cumulated
orientation, so boundarySplit() took it for a closed boundary of one edge, ShapeFix_Wire left that
non-manifold edge without a pcurve on the copied surface, and ShapeFix_Face::FixOrientation() threw
on the wire's void 2D box (Bnd_Box2d::Get). Nothing caught it, so the whole body went to the
UnifySameDomain fallback (the uniter's counters did not move): every group after the throw went
unbuilt. FGH Case Base #67's 3 x 131-pole pair is this shape. The B-spline builder now leaves
INTERNAL and EXTERNAL edges out of the group's boundary: they bound no region of the face.

Designed model: a block whose top is a B-spline patch (an extruded surface), split by a box at
x = 12 and fused back, so its top, bottom and sides are in two pieces each. A dangling B-spline edge
on the top's first piece makes the group.

Expected, geometrically: the refined body is the refined body without the dangling edge: the same
faces (kinds and counts), valid, closed, the block's volume, no INTERNAL edge left (refine removes
edges that split a face without shaping it; Onshape's results carry no dangling edges), and the
uniter itself merges every group (its counters move as for the body without the edge)."""

import unittest

import FreeCAD as App
import Part

V = App.Vector


def surface():
    s = Part.BSplineSurface()
    poles = [
        [V(x * 10, y * 5, 6 + 0.8 * ((x - 1) ** 2) + 0.3 * y) for y in range(3)] for x in range(3)
    ]
    s.buildFromPolesMultsKnots(poles, [3, 3], [3, 3], [0, 1], [0, 1], False, False, 2, 2)
    return s


def block():
    return surface().toShape().extrude(V(0, 0, -6))


def splitAndFused(solid):
    cutter = Part.makeBox(30, 30, 30, V(12, -5, -5))
    return solid.cut(cutter).fuse(solid.common(cutter))


def dangling(s):
    """A B-spline edge on the surface from its boundary y = 0 into the first piece (x < 12). The
    patch's poles are evenly spaced in x and y, so x = 20 u and y = 10 v: the first point is on
    v = 0 exactly"""
    curve = Part.BSplineCurve()
    curve.interpolate(
        [s.value((4 + 0.3 * (t / 8.0) ** 2) / 20.0, 0.6 * t / 8.0) for t in range(9)]
    )
    return curve.toShape()


def onSurface(s, points):
    """A B-spline edge on the patch through the points (x, y): x = 20 u and y = 10 v"""
    curve = Part.BSplineCurve()
    curve.interpolate([s.value(x / 20.0, y / 10.0) for x, y in points])
    return curve.toShape()


def kinds(shape):
    counts = {}
    for face in shape.Faces:
        name = type(face.Surface).__name__
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items()))


def uniterCounts():
    c = Part.refineCounters()
    return c["directPlaneFaces"] + c["sewnFaces"]


def refined(shape):
    before = uniterCounts()
    result = shape.removeSplitter()
    return result, uniterCounts() - before


def internalEdges(face):
    return [e for e in face.Edges if e.Orientation == "Internal"]


class RefineBSplineGuardTest(unittest.TestCase):
    def setUp(self):
        self.solid = block()
        self.plain = splitAndFused(self.solid)
        self.withEdge = self.plain.generalFuse([dangling(surface())])[0].Solids[0]

    def testTheModelHasTheThrowingShape(self):
        """The cause, in the model: one top piece carries an INTERNAL B-spline edge, alone in an
        open wire, with one end on the piece's outer wire"""
        carriers = [f for f in self.withEdge.Faces if internalEdges(f)]
        self.assertEqual(len(carriers), 1)
        face = carriers[0]
        self.assertEqual(type(face.Surface).__name__, "BSplineSurface")
        open_ = [w for w in face.Wires if not w.isClosed()]
        self.assertEqual(len(open_), 1)
        self.assertEqual([e.Orientation for e in open_[0].Edges], ["Internal"])
        outer = face.OuterWire
        ends = [min(v.Point.distanceToPoint(o.Point) for o in outer.Vertexes) < 1e-7
                for v in open_[0].Vertexes]
        self.assertEqual(sorted(ends), [False, True])

    def testTheGroupMergesAsWithoutTheEdge(self):
        reference, referenceCount = refined(self.plain)
        result, count = refined(self.withEdge)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertTrue(all(s.isClosed() for s in result.Shells))
        self.assertLessEqual(abs(result.Volume - self.solid.Volume), 1e-7 * self.solid.Volume)
        self.assertEqual(kinds(result), kinds(reference))
        self.assertEqual(len(result.Edges), len(reference.Edges))
        self.assertEqual(sum(len(internalEdges(f)) for f in result.Faces), 0)
        top = [f for f in result.Faces if f.BoundBox.ZMin > 3]
        self.assertEqual(len(top), 1)
        patch = surface().toShape().Area
        self.assertLessEqual(abs(top[0].Area - patch), 1e-7 * patch)
        # the uniter merged every group itself (the fallback leaves its counters as they were)
        self.assertGreater(referenceCount, 0)
        self.assertEqual(count, referenceCount)

    def checkMergesAsWithout(self, base, edges, carriers):
        """`base` with `edges` imprinted refines as `base` does: the same faces, edges and volume,
        valid, no INTERNAL edge left, and the uniter's counters move as for `base`"""
        withEdges = base.generalFuse(edges)[0].Solids[0]
        self.assertEqual(len([f for f in withEdges.Faces if internalEdges(f)]), carriers)
        reference, referenceCount = refined(base)
        result, count = refined(withEdges)
        self.assertTrue(result.isValid())
        self.assertLessEqual(abs(result.Volume - reference.Volume), 1e-7 * reference.Volume)
        self.assertEqual(kinds(result), kinds(reference))
        self.assertEqual(len(result.Edges), len(reference.Edges))
        self.assertEqual(sum(len(internalEdges(f)) for f in result.Faces), 0)
        self.assertGreater(referenceCount, 0)
        self.assertEqual(count, referenceCount)

    def testAFloatingEdgeGoesToo(self):
        """An INTERNAL edge with neither end on the boundary"""
        edge = onSurface(surface(), [(4, 0.5 + 5.5 * t / 8.0) for t in range(9)])
        self.checkMergesAsWithout(self.plain, [edge], 1)

    def testAnEdgeAcrossTheSplitGoesToo(self):
        """An edge across the split line x = 12: an INTERNAL edge in each piece, joined at the
        split edge"""
        edge = onSurface(surface(), [(8 + t, 2 + 0.2 * t) for t in range(9)])
        self.checkMergesAsWithout(self.plain, [edge], 2)

    def testAnEdgeOnEachPieceGoes(self):
        """Two dangling edges, each with one end on the boundary y = 0, one on each piece"""
        second = onSurface(surface(), [(16 + 0.2 * t, 6 * t / 8.0) for t in range(9)])
        self.checkMergesAsWithout(self.plain, [dangling(surface()), second], 2)

    def testTheReversedPathMergesAsWithoutTheEdge(self):
        """The builder's path for a member on the first one's surface run backwards (ops#1044):
        the mirrored halves of a ruled arch loft, with a dangling edge from the bottom of one half's
        wall. That path counts the boundary's edges, so the INTERNAL edge is left out of the count
        too."""
        from parttests.RefineSplitWallsTest import archLoft, bsplineFaces, mirroredHalves

        base = mirroredHalves(archLoft(), V(0, 0, 0), V(1, 0, 0))
        wall = [f for f in bsplineFaces(base) if f.CenterOfMass.x < 0][0]
        u0, u1, v0, v1 = wall.ParameterRange
        curve = Part.BSplineCurve()
        curve.interpolate(
            [
                wall.Surface.value(
                    u0 + (0.5 + 0.1 * (t / 8.0) ** 2) * (u1 - u0), v0 + 0.5 * (v1 - v0) * t / 8.0
                )
                for t in range(9)
            ]
        )
        self.checkMergesAsWithout(base, [curve.toShape()], 1)
        self.assertEqual(len(bsplineFaces(refined(base)[0])), 1)

    # No EXTERNAL row: generalFuse makes no EXTERNAL edges, and Shape.replaceShape keeps an
    # edge's orientation, so a script cannot reach one on a solid. The builder tests INTERNAL and
    # EXTERNAL in one condition on the cumulated orientation.


if __name__ == "__main__":
    unittest.main()
