# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine fuses the pieces of a circle that lie between the same two faces (FreeCAD-CH ops#1303,
site U-b).

A circle in pieces (a bore whose wall was split by planes through its axis and fused back, or the
end of a split pin) keeps every piece after refine merges the faces on either side: the edge fuse
avoided every conic edge, a workaround for FreeCAD Mantis 1450 kept for every OCCT version. A
chamfer or fillet of such a rim then builds cones and B-spline pieces, or refuses. Circles are now
fused like other edges, with the fuse's checks, plus one: a fused circle's length must be its
pieces' sum (a fuse over the complement arc is refused). Ellipses stay avoided.

Expected, geometrically: the refined body has the unsplit body's faces and edges (kinds and
counts), is valid and closed, and has its volume; the summed length of the circle edges between
two faces is unchanged; a chamfer or fillet of the fused rim is the unsplit body's. Pieces between
different faces (a keyway) stay apart."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector
Z = V(0, 0, 1)


def kinds(shape):
    counts = {}
    for face in shape.Faces:
        name = type(face.Surface).__name__
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items()))


def halfPlanes(n, radius, zlo, zhi):
    """n half-planes through the z axis, at uneven angles"""
    faces = []
    for k in range(n):
        a = 2 * math.pi * k / n + 0.13 * math.sin(3 * k) + 0.05
        d = V(math.cos(a), math.sin(a), 0)
        faces.append(
            Part.Face(
                Part.makePolygon(
                    [V(0, 0, zlo), d * radius + V(0, 0, zlo), d * radius + V(0, 0, zhi),
                     V(0, 0, zhi), V(0, 0, zlo)]
                )
            )
        )
    return faces


def splitAndFused(shape, n):
    """`shape` split by n half-planes through the z axis, its pieces fused back"""
    if n < 2:
        return shape
    bb = shape.BoundBox
    radius = 2 * max(bb.XLength, bb.YLength, bb.ZLength) + 10
    pieces = shape.generalFuse(halfPlanes(n, radius, bb.ZMin - 1, bb.ZMax + 1))[0].Solids
    return pieces[0].fuse(pieces[1:])


def circleLength(shape):
    """The summed length of the circle and ellipse edges between two faces (seams left out)"""
    total = 0.0
    for edge in shape.Edges:
        if edge.Degenerated or len(shape.ancestorsOfType(edge, Part.Face)) != 2:
            continue
        if type(edge.Curve).__name__ in ("Circle", "Ellipse"):
            total += edge.Length
    return total


def circles(shape, z, radius):
    return [
        e
        for e in shape.Edges
        if type(e.Curve).__name__ == "Circle"
        and abs(e.Curve.Center.z - z) < 1e-7
        and abs(e.Curve.Radius - radius) < 1e-7
    ]


RI, HB, C = 5.0, 20.0, 1.0


def boredBlock(n):
    """A 40 x 40 x HB block with a bore of radius RI whose wall is n faces"""
    block = Part.makeBox(40, 40, HB, V(-20, -20, 0)).cut(Part.makeCylinder(RI, HB))
    return splitAndFused(block, n)


def pocketed(n, depth):
    """boredBlock(n) cut again by the bore's circle from the top, its seam turned 77 degrees (as a
    Pocket on the bore), refined"""
    tool = Part.makeCylinder(RI, depth, V(0, 0, HB - depth))
    tool.rotate(V(0, 0, 0), Z, 77)
    return boredBlock(n).cut(tool).removeSplitter()


class RefineCircleFuseTest(unittest.TestCase):
    def assertLike(self, refined, reference, volume, msg):
        self.assertEqual(kinds(refined), kinds(reference), msg)
        self.assertEqual(len(refined.Edges), len(reference.Edges), msg)
        self.assertTrue(refined.isValid(), msg)
        self.assertEqual(len(refined.Solids), 1, msg)
        self.assertTrue(all(s.isClosed() for s in refined.Shells), msg)
        self.assertLessEqual(abs(refined.Volume - volume), 1e-7 * volume, msg)
        self.assertLessEqual(
            abs(circleLength(refined) - circleLength(reference)),
            1e-7 * max(1.0, circleLength(reference)),
            msg,
        )

    def testRimChamfer(self):
        """Row 2: the bore's top rim is one edge after the pocket's refine, and its chamfer is one
        cone of volume pi C^2 (RI + C/3) (Pappus), no B-spline. n = 1 is a case too: its wall is
        one face but the pocket's seam leaves its rim in two"""
        for n in (1, 6):
            for depth in (HB, 5.0):
                msg = "n %d depth %g" % (n, depth)
                with self.subTest(n=n, depth=depth):
                    shape = pocketed(n, depth)
                    self.assertEqual(kinds(shape).get("Cylinder"), 1, msg)
                    top = circles(shape, HB, RI)
                    self.assertEqual(len(top), 1, msg)
                    self.assertEqual(len(circles(shape, 0, RI)), 1, msg)
                    chamfered = shape.makeChamfer(C, top)
                    k = kinds(chamfered)
                    self.assertEqual(k.get("Cone"), 1, msg)
                    self.assertNotIn("BSplineSurface", k, msg)
                    self.assertTrue(chamfered.isValid(), msg)
                    want = shape.Volume - math.pi * C * C * (RI + C / 3.0)
                    self.assertLessEqual(abs(chamfered.Volume - want), 1e-7 * want, msg)

    def testSplitPinEndFillet(self):
        """Row 3: a pin r 2.5 split by 17 half-planes and refined has one circle edge per end;
        the fillet of its end disc builds at radius 2.0 and 2.4, with the unsplit pin's volume"""
        R, H = 2.5, 13.6
        whole = Part.makeCylinder(R, H)
        pin = splitAndFused(whole, 17).removeSplitter()
        self.assertEqual(len(circles(pin, 0, R)), 1)
        self.assertEqual(len(circles(pin, H, R)), 1)
        for radius in (2.0, 2.4):
            with self.subTest(radius=radius):
                want = whole.makeFillet(radius, circles(whole, 0, R))
                got = pin.makeFillet(radius, circles(pin, 0, R))
                self.assertTrue(got.isValid())
                self.assertEqual(kinds(got), kinds(want))
                self.assertLessEqual(abs(got.Volume - want.Volume), 1e-7 * want.Volume)

    def testRingSplitBoreKeepsItsRim(self):
        """Row 4, a control: a bore whose wall is split into rings by z = 7 and z = 13 and fused
        back merges into one wall; its rims, never split, stay one edge on the same circle"""
        block = Part.makeBox(40, 40, HB, V(-20, -20, 0)).cut(Part.makeCylinder(RI, HB))
        planes = [Part.makePlane(60, 60, V(-30, -30, z)) for z in (7.0, 13.0)]
        pieces = block.generalFuse(planes)[0].Solids
        self.assertEqual(len(pieces), 3)
        refined = pieces[0].fuse(pieces[1:]).removeSplitter()
        self.assertEqual(kinds(refined).get("Cylinder"), 1)
        for z in (0.0, HB):
            rim = circles(refined, z, RI)
            self.assertEqual(len(rim), 1)
            self.assertTrue(rim[0].Curve.Center.isEqual(V(0, 0, z), 1e-9))
        self.assertLike(refined, block.removeSplitter(), block.Volume, "rings")

    def testKeywayArcsStayApartFromTheKeyway(self):
        """Row 8: a keyway in the bore, so part of the rim borders the keyway's faces. The arc
        between the wall and the top fuses into one arc of the unsplit length; the keyway's edges
        stay its own"""
        key = Part.makeBox(4, 3, HB + 2, V(-2, RI - 1, -1))
        block = Part.makeBox(40, 40, HB, V(-20, -20, 0)).cut(Part.makeCylinder(RI, HB)).cut(key)
        reference = block.removeSplitter()
        for n in (3, 6):
            with self.subTest(n=n):
                refined = splitAndFused(block, n).removeSplitter()
                self.assertLike(refined, reference, block.Volume, "n %d" % n)
                top = circles(refined, HB, RI)
                self.assertEqual(len(top), 1)
                want = circles(reference, HB, RI)[0].Length
                self.assertAlmostEqual(top[0].Length, want, places=7)

    def testRefineTwice(self):
        """Row 11: row 2's body refined once more is unchanged"""
        shape = pocketed(6, 5.0)
        again = shape.removeSplitter()
        self.assertEqual(kinds(again), kinds(shape))
        self.assertEqual(len(again.Edges), len(shape.Edges))
        self.assertLessEqual(abs(again.Volume - shape.Volume), 1e-9 * shape.Volume)


def capsule():
    return Part.makeCylinder(5, 20).fuse([Part.makeSphere(5), Part.makeSphere(5, V(0, 0, 20))])


def domeOnCylinder():
    return Part.makeCylinder(6, 10).fuse(Part.makeSphere(6, V(0, 0, 10), Z, 0, 90))


def roundedRim():
    b = Part.makeCylinder(10, 12)
    return b.makeFillet(3, circles(b, 12, 10))


def truncatedBall():
    return Part.makeSphere(10).cut(Part.makeBox(40, 40, 20, V(-20, -20, 5)))


def truncatedBallTilted():
    box = Part.makeBox(40, 40, 20, V(-20, -20, 0))
    box.rotate(V(0, 0, 0), V(1, 0, 0), 20)
    box.translate(V(0, 0, 5))
    return Part.makeSphere(10).cut(box)


def slot():
    plate = Part.makeBox(60, 40, 8, V(-30, -20, 0))
    tool = Part.makeCylinder(4, 10, V(-8, 0, -1)).fuse(
        [Part.makeCylinder(4, 10, V(8, 0, -1)), Part.makeBox(16, 8, 10, V(-8, -4, -1))]
    )
    return plate.cut(tool)


# Mantis 1450's kinds: circles on spheres, cones and tori, whole and partial
CASES = {
    "capsule": capsule,
    "ball": lambda: Part.makeSphere(8),
    "domeOnCylinder": domeOnCylinder,
    "coneFrustum": lambda: Part.makeCone(8, 3, 12),
    "torusRing": lambda: Part.makeTorus(10, 3),
    "roundedRim": roundedRim,
    "truncatedBall": truncatedBall,
    "truncatedBallTilted": truncatedBallTilted,
    "slot": slot,
}


class RefineCircleFuseConicCasesTest(unittest.TestCase):
    def testConicCasesRefineToTheUnsplitBody(self):
        """Row 12: each body split by n half-planes through its axis and fused back refines to
        the refined unsplit body: the same faces and edges, valid, closed, the same volume and
        circle length"""
        check = RefineCircleFuseTest.assertLike
        for name, make in CASES.items():
            whole = make()
            reference = whole.removeSplitter()
            for n in (2, 5):
                with self.subTest(case=name, n=n):
                    refined = splitAndFused(whole, n).removeSplitter()
                    check(self, refined, reference, whole.Volume, "%s n %d" % (name, n))


if __name__ == "__main__":
    unittest.main()
