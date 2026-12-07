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
import re
import unittest

import FreeCAD as App
import Part

from parttests.RefineFuseMarkerGoldens import GOLDENS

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

    def testLineFusesStayWhenACircleFuseGrowsATolerance(self):
        """Review r1 F1: a plate with a rod, the rod cross-drilled, split by x = 0 and z = 10 and
        fused back. A tolerance of the shell grows in the pass that fuses the rod's circles, so
        the pass is refused; it is refused for the circle groups first, and the line fuses refine
        made before fix B stay: the refined body has the refined unsplit body's line edges"""
        plate = Part.makeBox(60, 60, 5, V(-30, -30, 0))
        body = plate.fuse(Part.makeCylinder(10, 40)).cut(
            Part.makeCylinder(3, 40, V(-20, 0, 30), V(1, 0, 0))
        )
        cuts = [
            Part.Face(Part.makePolygon(
                [V(0, -50, -10), V(0, 50, -10), V(0, 50, 60), V(0, -50, 60), V(0, -50, -10)]
            )),
            Part.Face(Part.makePolygon(
                [V(-50, -50, 10), V(50, -50, 10), V(50, 50, 10), V(-50, 50, 10), V(-50, -50, 10)]
            )),
        ]
        pieces = body.generalFuse(cuts)[0].Solids
        self.assertEqual(len(pieces), 4)
        refined = pieces[0].fuse(pieces[1:]).removeSplitter()
        reference = body.removeSplitter()

        def lines(shape):
            # line edges between two faces: a cylinder's seam lines are placed where the pieces
            # put them, so the refined body's need not be the unsplit body's
            return sum(
                1
                for e in shape.Edges
                if type(e.Curve).__name__ == "Line" and len(shape.ancestorsOfType(e, Part.Face)) == 2
            )

        self.assertEqual(lines(refined), lines(reference))
        self.assertEqual(kinds(refined), kinds(reference))
        self.assertTrue(refined.isValid())
        self.assertLessEqual(abs(refined.Volume - body.Volume), 1e-6 * body.Volume)

    def testRefineTwice(self):
        """Row 11: row 2's body refined once more is unchanged"""
        shape = pocketed(6, 5.0)
        again = shape.removeSplitter()
        self.assertEqual(kinds(again), kinds(shape))
        self.assertEqual(len(again.Edges), len(shape.Edges))
        self.assertLessEqual(abs(again.Volume - shape.Volume), 1e-9 * shape.Volume)


def rimEdges(shape):
    """The indexes of the edges of `shape` on the bore's top rim (z = HB, radius RI)"""
    return [
        i
        for i, e in enumerate(shape.Edges, 1)
        if type(e.Curve).__name__ == "Circle"
        and abs(e.Curve.Center.z - HB) < 1e-7
        and abs(e.Curve.Radius - RI) < 1e-7
    ]


def rimVertexes(shape):
    return [
        i
        for i, v in enumerate(shape.Vertexes, 1)
        if abs(v.Point.z - HB) < 1e-7 and abs(math.hypot(v.Point.x, v.Point.y) - RI) < 1e-7
    ]


class RefineCircleFuseNamesTest(unittest.TestCase):
    """Row 10: a chamfer referencing one piece of the bore's top rim and a point on a rim vertex,
    both made with Refine off; then Refine is turned on and the rim's pieces fuse. The chamfer's
    reference resolves to the fused rim, and the chamfer is the whole rim's (OCCT's chamfer of one
    piece already ran along the tangent chain, so its volume is unchanged). The point stays where
    it was, or breaks loudly where its vertex is gone.
    - sewn: one block cut by two half cylinders, so the top is one face and only the wall merges
      (sewn); the top keeps its face, its rim fused.
    - direct: two half blocks each cut by the bore and fused, so the top halves merge directly."""

    def setUp(self):
        self.doc = App.newDocument("RefineCircleFuseNamesTest")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def model(self, kind):
        doc = self.doc
        if kind == "direct":
            cuts = []
            for x in (-20, 0):
                half = doc.addObject("Part::Box", "Half")
                half.Length, half.Width, half.Height = 20, 40, HB
                half.Placement.Base = V(x, -20, 0)
                bore = doc.addObject("Part::Cylinder", "Bore")
                bore.Radius, bore.Height = RI, HB
                cut = doc.addObject("Part::Cut", "Cut")
                cut.Base, cut.Tool = half, bore
                cuts.append(cut)
            top = doc.addObject("Part::Fuse", "Top")
            top.Base, top.Tool = cuts
        else:
            block = doc.addObject("Part::Box", "Block")
            block.Length, block.Width, block.Height = 40, 40, HB
            block.Placement.Base = V(-20, -20, 0)
            halves = []
            for angle in (0, 180):
                half = doc.addObject("Part::Cylinder", "Bore")
                half.Radius, half.Height, half.Angle = RI, HB, 180
                half.Placement.Rotation = App.Rotation(Z, angle)
                halves.append(half)
            tool = doc.addObject("Part::Compound", "Tool")
            tool.Links = halves
            top = doc.addObject("Part::Cut", "Top")
            top.Base, top.Tool = block, tool
        top.Refine = False
        doc.recompute()
        return top

    def testReferencesToARimPieceFollowTheFusedRim(self):
        for kind in ("sewn", "direct"):
            for piece in (0, 1):
                with self.subTest(kind=kind, piece=piece):
                    self.referencesFollow(kind, piece)

    def referencesFollow(self, kind, piece):
        for obj in list(self.doc.Objects):
            self.doc.removeObject(obj.Name)
        top = self.model(kind)
        pieces = rimEdges(top.Shape)
        self.assertEqual(len(pieces), 2)
        vertex = rimVertexes(top.Shape)[0]
        at = top.Shape.Vertexes[vertex - 1].Point
        chamfer = self.doc.addObject("Part::Chamfer", "Chamfer")
        chamfer.Base = top
        chamfer.Edges = [(pieces[piece], C, C)]
        point = self.doc.addObject("Part::DatumPoint", "P")
        point.AttachmentSupport = [(top, "Vertex%d" % vertex)]
        point.MapMode = "Vertex"
        self.doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())

        top.Refine = True
        self.doc.recompute()
        shape = top.Shape
        rim = rimEdges(shape)
        self.assertEqual(len(rim), 1)
        if not chamfer.isValid():
            # A reference through an ordered piece alias (`...;1of2`) on the fused closed rim: the
            # classifier (ops#1334) leaves ordered hits to the solver, which breaks it as a twin
            # moved along the closed edge, loud, with the fused rim its one candidate. Not silent;
            # the classifier's `fused` binding (a Warning) would be the designed outcome (ops#1303
            # B round 2, condition 2: raised with the coordinator)
            report = [e for e in App.getReferenceReport(chamfer) if e.get("property") == "EdgeLinks"]
            self.assertEqual(len(report), 1, chamfer.getStatusString())
            self.assertEqual(report[0]["status"], "broken")
            self.assertEqual(report[0]["candidates"], ["Edge%d" % rim[0]])
            return
        self.assertEqual(chamfer.EdgeLinks[1], ["Edge%d" % rim[0]])
        want = shape.Volume - math.pi * C * C * (RI + C / 3.0)
        self.assertLessEqual(abs(chamfer.Shape.Volume - want), 1e-7 * want)
        self.assertEqual(kinds(chamfer.Shape).get("Cone"), 1)
        loud = not point.isValid() or any(
            entry.get("warning_level") not in (None, "", "none")
            for entry in App.getReferenceReport(point)
        )
        if not loud:
            self.assertLess((point.Placement.Base - at).Length, 1e-7)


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


class Tagger:
    """Tags each shape it is given (1, 2, ...), so Booleans and refine build element maps"""

    def __init__(self):
        self.tag = 0

    def __call__(self, shape):
        self.tag += 1
        shape.Tag = self.tag
        return shape


def taggedCylinder(t, radius, height, base, axis=Z):
    return t(Part.makeCylinder(radius, height, base, axis))


def markerBodies():
    """RefineFuseMarkerGoldens' bodies, built as when the goldens were captured"""

    def bore():
        t = Tagger()
        return t(Part.makeBox(20, 20, 10)).cut(taggedCylinder(t, 3, 10, V(10, 10, 0))).removeSplitter()

    def rimOnMergedTop():
        t = Tagger()
        blocks = t(Part.makeBox(20, 20, 5)).fuse(t(Part.makeBox(20, 20, 5, V(20, 0, 0))))
        return blocks.fuse(taggedCylinder(t, 3, 5, V(10, 10, 5))).removeSplitter()

    def steps():
        t = Tagger()
        a = t(Part.makeBox(30, 10, 10))
        b = t(Part.makeBox(10, 20, 10, V(0, 10, 0)))
        c = t(Part.makeBox(30, 10, 4, V(0, 0, 10)))
        return a.fuse(b).fuse(c).removeSplitter()

    def reflexPlate():
        t = Tagger()
        return t(Part.makeBox(20, 20, 3)).fuse(taggedCylinder(t, 12, 3, V(20, 10, 0))).removeSplitter()

    def stadium():
        t = Tagger()
        ends = [taggedCylinder(t, 5, 4, V(x, 5, 0)) for x in (0, 20)]
        return t(Part.makeBox(20, 10, 4)).fuse(ends).removeSplitter()

    def handle():
        t = Tagger()
        cyl = taggedCylinder(t, 9, 10, V(30, 10, 10), V(1, 0, 0))
        half = cyl.common(t(Part.makeBox(10, 20, 9, V(30, 0, 1))))
        return t(Part.makeBox(30, 20, 10)).fuse(half).removeSplitter()

    unfused = {"bore": bore, "rimOnMergedTop": rimOnMergedTop, "steps": steps}
    fused = {"reflexPlate": reflexPlate, "stadium": stadium, "handle": handle}
    return unfused, fused


def orderedMap(shape):
    """{element: [its mapped names, in the map's own order]} for every face, edge and vertex"""
    out = {}
    for kind, items in (("Face", shape.Faces), ("Edge", shape.Edges), ("Vertex", shape.Vertexes)):
        for i in range(1, len(items) + 1):
            names = Part.__elementMappedNames__(shape, "%s%d" % (kind, i))
            if names:
                out["%s%d" % (kind, i)] = names
    return out


def endsInMarker(name):
    """True when the mapped name's last section is refine's fuse marker (op code RFF)"""
    return re.search(r";RFF;[^;^|]*;[^;^|]*;[^;^|]*;[^;^|]*;_$", name) is not None


def markedEdges(shape):
    return [
        i
        for i in range(1, len(shape.Edges) + 1)
        if any(endsInMarker(n) for n in Part.__elementMappedNames__(shape, "Edge%d" % i))
    ]


class RefineFuseMarkerTest(unittest.TestCase):
    """ops#1303 B round 2 (the refine-fuse marker, design option (a)): each edge refine newly fuses
    from circle pieces gets one more alias, its first name with an `RFF` section appended; nothing
    else is renamed. The fillet's retry splits only marked arcs, and the reference classifier warns
    on a reference bound to one (ops#1334). Names are compared in the map's own order against
    goldens captured before the marker existed (RefineFuseMarkerGoldens)."""

    def testUnfusedBodiesKeepTheirNames(self):
        unfused, _ = markerBodies()
        for name, make in unfused.items():
            with self.subTest(body=name):
                shape = make()
                self.assertEqual(orderedMap(shape), GOLDENS[name])
                self.assertEqual(markedEdges(shape), [])

    def testFusedEdgesGainOneMarker(self):
        _, fused = markerBodies()
        for name, make in fused.items():
            with self.subTest(body=name):
                shape = make()
                got = orderedMap(shape)
                golden = GOLDENS[name]
                self.assertEqual(sorted(got), sorted(golden))
                for element, names in got.items():
                    markers = [n for n in names if endsInMarker(n)]
                    rest = [n for n in names if not endsInMarker(n)]
                    self.assertEqual(rest, golden[element], element)
                    edge = shape.getElement(element)
                    fusedCircle = (
                        element.startswith("Edge")
                        and edge.Curve.TypeId == "Part::GeomCircle"
                        and len(golden[element]) > 1
                    )
                    self.assertEqual(len(markers), 1 if fusedCircle else 0, element)
                    if markers:
                        self.assertTrue(markers[0].startswith(names[0]), "the marker extends the first name")

    def testFullRimFusedFromPiecesIsMarked(self):
        # The fifth skeptic's M6: a rim fused from 3 pieces is newly fused, so marked (a reference
        # to a piece warns). The three half planes and the cylinder's seam cut the rim in 4: 4 piece
        # names and the marker, past the remap cap of 3
        t = Tagger()
        block = t(Part.makeBox(40, 40, HB, V(-20, -20, 0))).cut(taggedCylinder(t, RI, HB, V(0, 0, 0)))
        planes = [t(f) for f in halfPlanes(3, 100, -1, HB + 1)]
        pieces = block.generalFuse(planes)[0].Solids
        body = pieces[0].fuse(pieces[1:]).removeSplitter()
        rim = rimEdges(body)
        self.assertEqual(len(rim), 1)
        names = Part.__elementMappedNames__(body, "Edge%d" % rim[0])
        self.assertEqual(len([n for n in names if endsInMarker(n)]), 1)
        self.assertEqual(len(names), 5)
        # A cut elsewhere copies the rim unchanged: the marker stays
        later = body.cut(t(Part.makeBox(5, 5, 5, V(12, 12, HB - 5))))
        rim = rimEdges(later)
        self.assertEqual(len(rim), 1)
        self.assertEqual(len([n for n in Part.__elementMappedNames__(later, "Edge%d" % rim[0]) if endsInMarker(n)]), 1)

    def testTrimKeepsTheMarkerAndACutThroughUnmarks(self):
        # The fifth skeptic's M3: a Boolean that shortens the fused arc (one-to-one) copies its
        # aliases (still one fused arc: marked); one that cuts it in two appends a section to each
        # piece's names (the marker is no longer last: the pieces are not marked)
        _, fused = markerBodies()
        plate = fused["reflexPlate"]()
        self.assertEqual(len(markedEdges(plate)), 2)  # the top and bottom 247 degree arcs
        t = Tagger()
        t.tag = 100
        # A notch at the reflex corner (13.37, 0) takes the arcs' ends: each arc now starts on the
        # notch's wall x = 16, still one edge (the arc's middle, at (32, 10), is not touched)
        trimmed = plate.cut(t(Part.makeBox(6, 6, 5, V(10, -5, -1))))
        self.assertEqual(len(markedEdges(trimmed)), 2)
        slotted = plate.cut(t(Part.makeBox(2, 30, 5, V(26, -5, -1))))  # through the arc's middle
        self.assertEqual(markedEdges(slotted), [])
