# SPDX-License-Identifier: LGPL-2.1-or-later

"""A body split by a plane and fused back keeps its surfaces of revolution whole after refine
(FreeCAD-CH ops#1303, site U-a).

A box with one vertical edge rounded and its top edges rounded (or chamfered) has one corner
blend: a torus (a cone, or with equal radii a sphere). A plane x = c across that blend cuts it
through the approximated edge the blend makes with the round, so each piece of the blend is
bounded by a B-spline intersection edge. OCCT's default area integration reads such a piece up to
10 times the area allowance off, while the merged face, bounded by circles, reads true: the
uniter's area check refused the right merge at some cuts and left the blend in two faces. The
check now reads a refused face again by the readouts' adaptive integration.

Expected, geometrically: the refined body has the unsplit body's faces (count and kinds), is valid,
and has its volume. The wrong merge the area check exists for, a group built on the complement of
its pieces, is still refused when the complement has the same area (half a torus). The
UnifySameDomain fallback, taken when the uniter's cylinder groups are refused, merges the same
torus."""

import unittest

import FreeCAD as App
import Part

V = App.Vector

L, H, R, r = 100.0, 22.0, 9.5, 1.0
# from the inside of the blend (x = L - R) to its outside (x = L)
CUTS = (91.5, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 98.357, 98.8, 99.2)


def kinds(shape):
    counts = {}
    for face in shape.Faces:
        name = type(face.Surface).__name__
        counts[name] = counts.get(name, 0) + 1
    return counts


def cornerBody(top, chamfer=False, radius=R):
    """The box L x L x H, its vertical edge at (L, L) rounded by `radius`, then its top edges
    rounded (or chamfered) by `top`"""
    box = Part.makeBox(L, L, H)
    corner = [
        e
        for e in box.Edges
        if all(abs(v.X - L) < 1e-9 and abs(v.Y - L) < 1e-9 for v in e.Vertexes)
    ]
    box = box.makeFillet(radius, corner)
    edges = [e for e in box.Edges if all(abs(v.Z - H) < 1e-9 for v in e.Vertexes)]
    return box.makeChamfer(top, edges) if chamfer else box.makeFillet(top, edges)


def splitAndFused(body, c):
    """`body` cut by the plane x = c into two pieces, fused back"""
    half = Part.makeBox(200, 400, 200, V(c, -100, -50))
    return body.cut(half).fuse(body.common(half))


class RefineSplitPiecesTest(unittest.TestCase):
    def assertUnsplit(self, refined, body, kind, msg):
        self.assertEqual(kinds(refined), kinds(body), msg)
        self.assertEqual(len(refined.Faces), len(body.Faces), msg)
        self.assertEqual(kinds(body).get(kind), 1, msg)
        self.assertTrue(refined.isValid(), msg)
        self.assertLessEqual(abs(refined.Volume - body.Volume), 1e-6 * body.Volume, msg)

    def checkCuts(self, body, kind, cuts=CUTS):
        for c in cuts:
            with self.subTest(cut=c):
                fused = splitAndFused(body, c)
                self.assertGreater(len(fused.Faces), len(body.Faces))
                refined = fused.removeSplitter()
                self.assertUnsplit(refined, body, kind, "cut x = %g" % c)

    def testSplitTorusMerges(self):
        """Row 1: the torus blend, cut at ten places across it"""
        self.checkCuts(cornerBody(r), "Toroid")

    def testSplitConeMerges(self):
        """Row 6: the top edges chamfered, so the blend is a cone"""
        self.checkCuts(cornerBody(r, chamfer=True), "Cone")

    def testSplitSphereMerges(self):
        """Row 6: the top edges rounded by the vertical round's radius, so the blend is a sphere"""
        self.checkCuts(cornerBody(R), "Sphere", (91.5, 93.0, 95.0, 97.0, 99.0))

    def testHalfTorusMergesOnItsOwnSide(self):
        """Row 5: half a torus ring (two end discs) cut by a plane through its axis and fused back.
        The complement of the merged face on the torus is the other half, of the same area: the
        merge must be the pieces' own half (the unsplit volume and bounding box), never it"""
        half = Part.makeTorus(20, 4, V(0, 0, 0), V(0, 0, 1), -180, 180, 180)
        self.assertEqual(kinds(half).get("Toroid"), 1)
        for angle in (90.0, 45.0, 150.0):
            with self.subTest(angle=angle):
                cutter = Part.makeBox(60, 60, 20, V(0, 0, -10))
                cutter.rotate(V(0, 0, 0), V(0, 0, 1), angle)
                fused = half.cut(cutter).fuse(half.common(cutter))
                # 45 degrees: the cutter's quarter lies inside the half, three pieces
                self.assertEqual(kinds(fused).get("Toroid"), 3 if angle == 45.0 else 2)
                refined = fused.removeSplitter()
                self.assertUnsplit(refined, half, "Toroid", "angle %g" % angle)
                self.assertTrue(refined.BoundBox.isInside(half.BoundBox.Center))
                for a, b in zip(
                    (refined.BoundBox.XMin, refined.BoundBox.XMax, refined.BoundBox.YMin,
                     refined.BoundBox.YMax),
                    (half.BoundBox.XMin, half.BoundBox.XMax, half.BoundBox.YMin,
                     half.BoundBox.YMax),
                ):
                    self.assertAlmostEqual(a, b, places=6)

    def testSeparateTorusPiecesStayApart(self):
        """Row 5: two quarters of one torus ring that touch nowhere, joined into one solid by a
        bar through the axis from the first's end disc at 90 degrees to the second's at 270, are
        on one surface but not adjacent: they stay two faces"""
        a = Part.makeTorus(20, 4, V(0, 0, 0), V(0, 0, 1), -180, 180, 90)
        b = a.copy()
        b.rotate(V(0, 0, 0), V(0, 0, 1), 180)
        bridge = Part.makeBox(4, 44, 4, V(-2, -22, -2))
        body = a.fuse(b).fuse(bridge)
        self.assertEqual(len(body.Solids), 1)
        self.assertEqual(kinds(body).get("Toroid"), 2)
        refined = body.removeSplitter()
        self.assertEqual(kinds(refined).get("Toroid"), 2)
        self.assertTrue(refined.isValid())
        self.assertLessEqual(abs(refined.Volume - body.Volume), 1e-6 * body.Volume)

    def testFallbackMergesTheSplitTorus(self):
        """Row 7: row 1's body with every cylinder group refused by the uniter, so the
        UnifySameDomain fallback runs: it merges the torus the uniter's build merges, and the
        vertical round, into the unsplit body's faces"""
        body = cornerBody(r)
        previous = Part.refineRefuseCylinders(True)
        try:
            for c in (93.0, 96.0, 98.8):
                with self.subTest(cut=c):
                    refused = Part.refineCounters()["cylinderFacesRefused"]
                    refined = splitAndFused(body, c).removeSplitter()
                    self.assertGreater(Part.refineCounters()["cylinderFacesRefused"], refused)
                    self.assertUnsplit(refined, body, "Toroid", "cut x = %g, fallback" % c)
        finally:
            Part.refineRefuseCylinders(previous)


if __name__ == "__main__":
    unittest.main()
