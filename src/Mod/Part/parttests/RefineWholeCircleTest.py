# SPDX-License-Identifier: LGPL-2.1-or-later

"""A refine that merges faces fuses a whole circle left in pieces into one edge (FreeCAD-CH
ops#1428; ops#1303's XL Atta Mesh #53 and site U-b; design notes\\refine-whole-circles-1428-design.md
in the ops repo).

Refine merged the faces between which a circle ran, but kept the circle in the pieces its
vertices made (modelRefine.cpp's collectConicEdges avoided every conic edge). A fillet of a disc
bounded by 17 such pieces was refused, and a chamfer of a rim in n + 1 pieces built cones and
B-spline pieces, off by 1e-5 mm3. Onshape holds one edge and builds one exact face. On a solid's
shell, a chain of circle pieces on a face the refine merged, between the same two faces, is now
fused when it makes one whole circle. Open arcs stay in their pieces (a stated debt: fused open
arcs regressed fillets in ops#1303 fix B), as do the circles of a loose shell (a sketch's region
merge) and circles on faces that did not merge.

Designed geometry; the expected results are geometric:
- pin: a cylinder r R, height H, split by n half-planes through its axis and fused back;
- bore: a 40 x 40 x HB block with a bore r RI whose wall is n faces, cut again by the bore's own
  cylinder turned 77 degrees (a Pocket of the bore's circle), so the wall merges with the tool's
  seam on it."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector

R, H = 2.5, 13.6
RI, HB = 5.0, 20.0


def halfPlanes(n, reach, low, high):
    """n half-planes through the z axis, at uneven angles"""
    faces = []
    for k in range(n):
        a = 2 * math.pi * k / n + 0.13 * math.sin(3 * k)
        d = V(math.cos(a), math.sin(a), 0)
        faces.append(
            Part.Face(
                Part.makePolygon(
                    [
                        V(0, 0, low),
                        d * reach + V(0, 0, low),
                        d * reach + V(0, 0, high),
                        V(0, 0, high),
                        V(0, 0, low),
                    ]
                )
            )
        )
    return faces


def splitAndFuse(shape, cuts):
    if not cuts:
        return shape
    pieces = shape.generalFuse(cuts)[0].Solids
    return pieces[0].fuse(pieces[1:]) if len(pieces) > 1 else pieces[0]


def pin(n):
    """the pin split by n half-planes (n = 1: unsplit), unrefined"""
    c = Part.makeCylinder(R, H)
    return splitAndFuse(c, halfPlanes(n, 4, -1, H + 1) if n > 1 else [])


def circles(shape, z, radius):
    return [
        e
        for e in shape.Edges
        if type(e.Curve).__name__ == "Circle"
        and abs(e.Curve.Center.z - z) < 1e-7
        and abs(e.Curve.Radius - radius) < 1e-7
    ]


def kinds(shape):
    counts = {}
    for face in shape.Faces:
        name = type(face.Surface).__name__
        counts[name] = counts.get(name, 0) + 1
    return counts


def filletVolume(rf):
    """the pin with its bottom edge rounded r rf (Pappus); a hemisphere for rf = R"""
    if abs(rf - R) < 1e-12:
        return math.pi * R * R * (H - R) + 2.0 / 3.0 * math.pi * R**3
    area = rf * rf * (1 - math.pi / 4)
    offset = (rf**3 / 2 - (math.pi * rf * rf / 4) * (rf - 4 * rf / (3 * math.pi))) / area
    return math.pi * R * R * H - 2 * math.pi * (R - offset) * area


def bore(n):
    """the bored block whose wall is n faces, cut by the bore's cylinder turned 77 degrees: unrefined"""
    blk = Part.makeBox(40, 40, HB, V(-20, -20, 0)).cut(Part.makeCylinder(RI, HB))
    blk = splitAndFuse(blk, halfPlanes(n, 30, -1, HB + 1) if n > 1 else [])
    tool = Part.makeCylinder(RI, HB)
    tool.rotate(V(0, 0, 0), V(0, 0, 1), 77)
    return blk.cut(tool)


BORE_VOLUME = 40 * 40 * HB - math.pi * RI * RI * HB


class RefineWholeCircleTest(unittest.TestCase):
    def assertVolume(self, shape, volume, rel=1e-9):
        self.assertAlmostEqual(shape.Volume, volume, delta=rel * volume)

    def testSplitPinEndsAreOneCircleEach(self):
        for n in (1, 2, 17):
            with self.subTest(n=n):
                refined = pin(n).removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertEqual(kinds(refined), {"Cylinder": 1, "Plane": 2})
                self.assertEqual(len(circles(refined, 0, R)), 1)
                self.assertEqual(len(circles(refined, H, R)), 1)
                self.assertEqual(len(refined.Edges), 3)  # the two circles and the seam
                self.assertVolume(refined, math.pi * R * R * H)

    def testRefiningTwiceChangesNothing(self):
        once = pin(17).removeSplitter()
        twice = once.removeSplitter()
        self.assertEqual(len(twice.Faces), len(once.Faces))
        self.assertEqual(len(twice.Edges), len(once.Edges))
        self.assertEqual(len(twice.Vertexes), len(once.Vertexes))
        self.assertVolume(twice, once.Volume, 1e-12)

    def testFilletOfTheSplitPinsEnd(self):
        """XL Atta Mesh #53's kind: n = 17 refused at r 2.0 and 2.4 of 2.5"""
        for n in (1, 2, 17):
            refined = pin(n).removeSplitter()
            for rf in (0.5, 2.0, 2.4, 2.5):
                with self.subTest(n=n, rf=rf):
                    rounded = refined.makeFillet(rf, circles(refined, 0, R))
                    self.assertTrue(rounded.isValid())
                    self.assertVolume(rounded, filletVolume(rf), 1e-7)

    def testChamferOfTheSplitBoresRim(self):
        """site U-b: the rim was n + 1 edges and its chamfer 2 cones and 2 B-spline faces"""
        for n in (1, 6):
            refined = bore(n).removeSplitter()
            with self.subTest(n=n):
                self.assertTrue(refined.isValid())
                self.assertEqual(kinds(refined).get("Cylinder"), 1)
                self.assertEqual(len(circles(refined, HB, RI)), 1)
                self.assertEqual(len(circles(refined, 0, RI)), 1)
                self.assertVolume(refined, BORE_VOLUME)
            for c in (0.5, 1.0, 2.0):
                with self.subTest(n=n, c=c):
                    cut = refined.makeChamfer(c, circles(refined, HB, RI))
                    self.assertTrue(cut.isValid())
                    found = kinds(cut)
                    self.assertEqual(found.get("Cone"), 1)
                    self.assertNotIn("BSplineSurface", found)
                    self.assertVolume(cut, BORE_VOLUME - math.pi * c * c * (RI + c / 3), 1e-9)

    def testOpenArcsStayInPieces(self):
        """the stated debt: a D-shaped bar's half circles, split through the axis, stay in pieces"""
        half = Part.makeCylinder(5, 10).common(Part.makeBox(10, 5, 10, V(-5, -5, 0)))
        bar = half.fuse(Part.makeBox(10, 10, 10, V(-5, 0, 0)))
        cuts = []
        for a in (-150.0, -100.0, -45.0):
            d = V(math.cos(math.radians(a)), math.sin(math.radians(a)), 0)
            cuts.append(
                Part.Face(
                    Part.makePolygon(
                        [
                            V(0, 0, -1),
                            d * 8 + V(0, 0, -1),
                            d * 8 + V(0, 0, 11),
                            V(0, 0, 11),
                            V(0, 0, -1),
                        ]
                    )
                )
            )
        refined = splitAndFuse(bar, cuts).removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(kinds(refined), {"Cylinder": 1, "Plane": 5})
        self.assertGreater(len(circles(refined, 10, 5)), 1)
        self.assertAlmostEqual(
            sum(e.Length for e in circles(refined, 10, 5)), 5 * math.pi, delta=1e-9
        )
        self.assertVolume(refined, (100 + 12.5 * math.pi) * 10)

    def testAThirdFaceEndsTheChain(self):
        """a keyway in the split bore: the rim is an open arc between the keyway's walls, in pieces"""
        blk = bore(6).cut(Part.makeBox(3, 2, HB, V(RI - 1, -1, 0)))
        refined = blk.removeSplitter()
        self.assertTrue(refined.isValid())
        rim = circles(refined, HB, RI)
        self.assertGreater(len(rim), 1)
        for edge in rim:
            self.assertLess(edge.Length, 2 * math.pi * RI - 1e-3)

    def testCirclePiecesOnFacesThatDoNotMergeStay(self):
        """a slab split in two merges; the boss on it has its top circle split by vertices only"""
        slab = splitAndFuse(
            Part.makeBox(20, 20, 2, V(-10, -10, -2)),
            [
                Part.Face(
                    Part.makePolygon(
                        [V(0, -11, -3), V(0, 11, -3), V(0, 11, 1), V(0, -11, 1), V(0, -11, -3)]
                    )
                )
            ],
        )
        boss = Part.makeCylinder(3, 5)
        top = [V(3 * math.cos(a), 3 * math.sin(a), 5) for a in (1.0, 2.5, 4.0)]
        boss = boss.generalFuse([Part.Vertex(p) for p in top])[0].Solids[0]
        self.assertEqual(len(circles(boss, 5, 3)), 4)
        refined = slab.fuse(boss).removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len([f for f in refined.Faces if abs(f.CenterOfMass.z + 2) < 1e-9]), 1)
        self.assertEqual(len(circles(refined, 5, 3)), 4)
        # in the same pass: the boss's foot on the merged top is one circle, and the split side
        # faces' lines fuse (the slab's bottom is four lines)
        self.assertEqual(len(circles(refined, 0, 3)), 1)
        bottom = [
            e
            for e in refined.Edges
            if abs(e.BoundBox.ZMin + 2) < 1e-9 and abs(e.BoundBox.ZMax + 2) < 1e-9
        ]
        self.assertEqual(len(bottom), 4)
        self.assertAlmostEqual(refined.Volume, 20 * 20 * 2 + math.pi * 9 * 5, delta=1e-7)

    def testALooseShellKeepsItsPieces(self):
        """rule P (ops#1303 fix B): a shell of no solid, such as a sketch's region merge, keeps its circles apart"""
        skin = Part.Shell(pin(17).Faces)
        refined = skin.removeSplitter()
        self.assertEqual(len(refined.Faces), 3)
        self.assertEqual(len(circles(refined, 0, R)), 17)
        solid = Part.Solid(skin).removeSplitter()
        self.assertEqual(len(circles(solid, 0, R)), 1)

    def testTheBoreRefinedTwiceIsUnchanged(self):
        once = bore(6).removeSplitter()
        twice = once.removeSplitter()
        self.assertEqual(
            (len(twice.Faces), len(twice.Edges), len(twice.Vertexes)),
            (len(once.Faces), len(once.Edges), len(once.Vertexes)),
        )
        self.assertVolume(twice, once.Volume, 1e-12)

    def testAVoidsShellFusesItsCircles(self):
        """a hollow solid: the void's shell is a solid's shell too"""
        hole = pin(5)
        hole.translate(V(0, 0, 3))
        hollow = Part.makeBox(20, 20, 20, V(-10, -10, 0)).cut(hole)
        refined = hollow.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(refined.Shells), 2)
        self.assertEqual(len(circles(refined, 3, R)), 1)
        self.assertEqual(len(circles(refined, 3 + H, R)), 1)
        self.assertVolume(refined, 8000 - math.pi * R * R * H)

    def testEachSolidOfACompoundFusesItsCircles(self):
        other = pin(5)
        other.translate(V(10, 0, 0))
        refined = Part.Compound([pin(17), other]).removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(refined.Solids), 2)
        self.assertEqual(len([e for e in refined.Edges if type(e.Curve).__name__ == "Circle"]), 4)
        self.assertAlmostEqual(refined.Volume, 2 * math.pi * R * R * H, delta=1e-7)

    def testAChamferGivenTheFusedRimTwiceTakesItOnce(self):
        refined = bore(6).removeSplitter()
        rim = circles(refined, HB, RI)
        once = refined.makeChamfer(1.0, rim)
        twice = refined.makeChamfer(1.0, rim + rim)
        self.assertTrue(twice.isValid())
        self.assertVolume(twice, once.Volume, 1e-12)


class RefineWholeCircleNamesTest(unittest.TestCase):
    """References to a rim held as pieces, across a refine that fuses them (PartDesign Pocket of the
    bore's circle on the split bore, then a Chamfer of the top rim):
    - made to every piece, Refine off, then Refine on: each piece's name leads to the fused circle,
      which the chamfer takes once (the XL Atta case bases' Gasket Hole Chamfer, ops#1391, of a rim
      held as 3 pieces);
    - made to the fused circle, then Refine off: loud, never one piece quietly;
    - made to a vertex between pieces, then Refine on: loud (the vertex is gone)."""

    def setUp(self):
        self.doc = App.newDocument("RefineWholeCircleNames")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def pocket(self, refine):
        import Sketcher

        self.body = self.doc.addObject("PartDesign::Body", "Body")
        base = self.doc.addObject("Part::Feature", "Base")
        blk = Part.makeBox(40, 40, HB, V(-20, -20, 0)).cut(Part.makeCylinder(RI, HB))
        base.Shape = splitAndFuse(blk, halfPlanes(6, 30, -1, HB + 1))
        self.body.BaseFeature = base
        sketch = self.body.newObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = [(self.body.Origin.OriginFeatures[3], "")]  # XY plane
        sketch.MapMode = "FlatFace"
        sketch.AttachmentOffset = App.Placement(V(0, 0, HB), App.Rotation(V(0, 0, 1), 77))
        sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), RI))
        pocket = self.body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = sketch
        pocket.Length = 5
        pocket.Refine = refine
        self.doc.recompute()
        return pocket

    @staticmethod
    def rim(pocket):
        found = circles(pocket.Shape, HB, RI)
        return [
            "Edge%d" % (i + 1)
            for i, e in enumerate(pocket.Shape.Edges)
            if any(e.isSame(x) for x in found)
        ]

    def chamfer(self, pocket, edges):
        chamfer = self.body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (pocket, edges)
        chamfer.Size = 1.0
        self.doc.recompute()
        return chamfer

    def assertOneExactCone(self, shape):
        self.assertTrue(shape.isValid())
        found = kinds(shape)
        self.assertEqual(found.get("Cone"), 1)
        self.assertNotIn("BSplineSurface", found)
        self.assertAlmostEqual(
            shape.Volume, BORE_VOLUME - math.pi * (RI + 1.0 / 3), delta=1e-9 * BORE_VOLUME
        )

    def testAChamferOfPiecesTakesTheFusedCircleOnce(self):
        pocket = self.pocket(False)
        rim = self.rim(pocket)
        self.assertGreater(len(rim), 2)
        chamfer = self.chamfer(pocket, rim)
        pocket.Refine = True
        self.doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertEqual(len(self.rim(pocket)), 1)
        self.assertEqual(len(set(chamfer.Base[1])), 1)
        self.assertOneExactCone(chamfer.Shape)

    def testAReferenceToTheFusedCircleIsLoudWhenItComesApart(self):
        pocket = self.pocket(True)
        rim = self.rim(pocket)
        self.assertEqual(len(rim), 1)
        chamfer = self.chamfer(pocket, rim)
        self.assertOneExactCone(chamfer.Shape)
        pocket.Refine = False
        self.doc.recompute()
        self.assertFalse(chamfer.isValid())
        self.assertIn("Missing edge reference", chamfer.getStatusString())

    def testAReferenceToAVertexBetweenPiecesIsLoud(self):
        pocket = self.pocket(False)
        shape = pocket.Shape
        rim = circles(shape, HB, RI)
        # a vertex on the rim with two rim edges and one more: the Pocket tool's seam vertex (the
        # half-planes' vertices have four edges: two rim pieces, the wall's split line and the
        # top's radial line). With the wall merged and its rim fused, that vertex is gone
        name = None
        for i, vertex in enumerate(shape.Vertexes):
            touching = [e for e in shape.Edges if any(vertex.isSame(v) for v in e.Vertexes)]
            if (
                len([e for e in touching if any(e.isSame(r) for r in rim)]) == 2
                and len(touching) == 3
            ):
                if abs(vertex.Point.x) + abs(vertex.Point.y) > 0:
                    name = "Vertex%d" % (i + 1)
                    break
        self.assertIsNotNone(name)
        point = self.body.newObject("PartDesign::Point", "Point")
        point.AttachmentSupport = [(pocket, name)]
        point.MapMode = "Vertex"
        self.doc.recompute()
        self.assertTrue(point.isValid(), point.getStatusString())
        pocket.Refine = True
        self.doc.recompute()
        self.assertEqual(len(self.rim(pocket)), 1)
        self.assertTrue(
            not point.isValid()
            or "Missing" in point.getStatusString()
            or "Guess" in point.getStatusString(),
            point.getStatusString(),
        )
