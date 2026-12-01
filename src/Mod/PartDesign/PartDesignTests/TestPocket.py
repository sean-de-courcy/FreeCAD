# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2011 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

import math
import os
import unittest

import FreeCAD
import Part
import TestSketcherApp


class TestPocket(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestPocket")

    def testPocketDimensionCase(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "PadSketch")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 1
        self.Pad.Reversed = 1
        self.Doc.recompute()
        self.PocketSketch = self.Doc.addObject("Sketcher::SketchObject", "PocketSketch")
        self.Body.addObject(self.PocketSketch)
        TestSketcherApp.CreateRectangleSketch(self.PocketSketch, (2.5, 2.5), (5, 5))
        self.Doc.recompute()
        self.Pocket = self.Doc.addObject("PartDesign::Pocket", "Pocket")
        self.Body.addObject(self.Pocket)
        self.Pocket.Profile = self.PocketSketch
        self.Pocket.Length = 1
        self.Doc.recompute()
        self.assertAlmostEqual(self.Pocket.Shape.Volume, 75.0)

    def testStartOffset(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "PadSketch")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 1
        self.Pad.Reversed = 1
        self.Doc.recompute()

        self.PocketSketch = self.Doc.addObject("Sketcher::SketchObject", "PocketSketch")
        self.Body.addObject(self.PocketSketch)
        TestSketcherApp.CreateRectangleSketch(self.PocketSketch, (2.5, 2.5), (5, 5))
        self.Doc.recompute()
        self.Pocket = self.Doc.addObject("PartDesign::Pocket", "Pocket")
        self.Body.addObject(self.Pocket)
        self.Pocket.Profile = self.PocketSketch
        self.Pocket.StartType = "Offset"
        self.Pocket.StartOffset = 0.5
        self.Pocket.Length = 0.25
        self.Doc.recompute()
        self.assertAlmostEqual(self.Pocket.Shape.Volume, 93.75)

    def testPocketThroughAllCase(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "PadSketch")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 1
        self.Pad.Reversed = 1
        self.Doc.recompute()
        self.PocketSketch = self.Doc.addObject("Sketcher::SketchObject", "PocketSketch")
        self.Body.addObject(self.PocketSketch)
        TestSketcherApp.CreateRectangleSketch(self.PocketSketch, (2.5, 2.5), (5, 5))
        self.Doc.recompute()
        self.Pocket = self.Doc.addObject("PartDesign::Pocket", "Pocket")
        self.Body.addObject(self.Pocket)
        self.Pocket.Profile = self.PocketSketch
        self.Pocket.Length = 1
        self.Doc.recompute()
        self.PocketSketch1 = self.Doc.addObject("Sketcher::SketchObject", "PocketSketch")
        self.Body.addObject(self.PocketSketch1)
        self.PocketSketch1.MapMode = "FlatFace"
        self.PocketSketch1.AttachmentSupport = (self.Doc.XZ_Plane, [""])
        self.Doc.recompute()
        TestSketcherApp.CreateRectangleSketch(self.PocketSketch1, (2.5, -0.75), (5, 0.50))
        self.Doc.recompute()
        self.Pocket001 = self.Doc.addObject("PartDesign::Pocket", "Pocket001")
        self.Body.addObject(self.Pocket001)
        self.Pocket001.Profile = self.PocketSketch1
        self.Pocket001.Type = 1
        self.Doc.recompute()
        self.assertAlmostEqual(self.Pocket001.Shape.Volume, 62.5)

    def testPocketToFirstCase(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "PadSketch")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 1
        self.Pad.Reversed = 1
        self.Doc.recompute()
        self.PocketSketch = self.Doc.addObject("Sketcher::SketchObject", "PocketSketch")
        self.Body.addObject(self.PocketSketch)
        TestSketcherApp.CreateRectangleSketch(self.PocketSketch, (2.5, 2.5), (5, 5))
        self.Doc.recompute()
        self.Pocket = self.Doc.addObject("PartDesign::Pocket", "Pocket")
        self.Body.addObject(self.Pocket)
        self.Pocket.Profile = self.PocketSketch
        self.Pocket.Length = 1
        self.Doc.recompute()
        self.PocketSketch1 = self.Doc.addObject("Sketcher::SketchObject", "PocketSketch")
        self.Body.addObject(self.PocketSketch1)
        self.PocketSketch1.MapMode = "FlatFace"
        self.PocketSketch1.AttachmentSupport = (self.Doc.XZ_Plane, [""])
        self.Doc.recompute()
        TestSketcherApp.CreateRectangleSketch(self.PocketSketch1, (2.5, -1), (5, 1))
        self.Doc.recompute()
        self.Pocket001 = self.Doc.addObject("PartDesign::Pocket", "Pocket001")
        self.Body.addObject(self.Pocket001)
        self.Pocket001.Profile = self.PocketSketch1
        self.Pocket001.Type = 2
        self.Doc.recompute()
        self.assertAlmostEqual(self.Pocket001.Shape.Volume, 62.5)

    def testPocketToFaceCase(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "PadSketch")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 1
        self.Pad.Reversed = 1
        self.Doc.recompute()
        self.PocketSketch = self.Doc.addObject("Sketcher::SketchObject", "PocketSketch")
        self.Body.addObject(self.PocketSketch)
        TestSketcherApp.CreateRectangleSketch(self.PocketSketch, (2.5, 2.5), (5, 5))
        self.Doc.recompute()
        self.Pocket = self.Doc.addObject("PartDesign::Pocket", "Pocket")
        self.Body.addObject(self.Pocket)
        self.Pocket.Profile = self.PocketSketch
        self.Pocket.Length = 1
        self.Doc.recompute()
        self.PocketSketch1 = self.Doc.addObject("Sketcher::SketchObject", "PocketSketch")
        self.Body.addObject(self.PocketSketch1)
        self.PocketSketch1.MapMode = "FlatFace"
        self.PocketSketch1.AttachmentSupport = (self.Doc.XZ_Plane, [""])
        self.Doc.recompute()
        TestSketcherApp.CreateRectangleSketch(self.PocketSketch1, (0, -1), (10, 1))
        self.Doc.recompute()
        self.Pocket001 = self.Doc.addObject("PartDesign::Pocket", "Pocket001")
        self.Body.addObject(self.Pocket001)
        self.Pocket001.Profile = self.PocketSketch1
        self.Pocket001.Type = 3
        # Handle face-naming inconsistency in OCC < 7
        self.FaceNumber = 7
        self.Pocket001.UpToFace = (self.Pocket, ["Face" + str(self.FaceNumber)])
        self.Doc.recompute()
        while (
            "Invalid" in self.Pocket001.State or round(self.Pocket001.Shape.Volume, 7) != 50.0
        ) and self.FaceNumber < 11:
            self.FaceNumber += 1
            self.Pocket001.UpToFace = (self.Pocket, ["Face" + str(self.FaceNumber)])
            self.Doc.recompute()
        self.assertAlmostEqual(self.Pocket001.Shape.Volume, 50.0)

    def testTwoSidedPocketUpToFaceBehindSide(self):
        """ops#73: a side of a two-sided Pocket whose up-to face lies behind it is an error naming
        that side. It used to be turned around silently, and the XOR of the sides then cancelled
        the overlap: a valid Pocket that removes nothing, or the wrong part."""
        # A 20 x 20 x 20 block, z -10..10, and a 5 x 5 square on XY centred on the origin.
        # Side 1 cuts towards -z, side 2 towards +z. Above: plane z = 10 (Face5 of a box at
        # z 10..15). Below: plane z = -10 (Face6 of a box at z -15..-10).
        top = self.Doc.addObject("Part::Box", "Above")
        top.Placement.Base = FreeCAD.Vector(-5, -5, 10)
        bottom = self.Doc.addObject("Part::Box", "Below")
        bottom.Placement.Base = FreeCAD.Vector(-5, -5, -15)
        for box in (top, bottom):
            box.Length, box.Width, box.Height = 10, 10, 5

        def pocket(side1, side2):
            body = self.Doc.addObject("PartDesign::Body", "Body")
            block = self.Doc.addObject("PartDesign::AdditiveBox", "Block")
            body.addObject(block)
            block.Length = block.Width = block.Height = 20
            block.Placement.Base = FreeCAD.Vector(-10, -10, -10)
            sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
            body.addObject(sketch)
            TestSketcherApp.CreateRectangleSketch(sketch, (-2.5, -2.5), (5, 5))
            self.Doc.recompute()
            feature = self.Doc.addObject("PartDesign::Pocket", "Pocket")
            body.addObject(feature)
            feature.Profile = sketch
            feature.SideType = "Two sides"
            for typeProp, lengthProp, faceProp, (kind, arg) in (
                ("Type", "Length", "UpToFace", side1),
                ("Type2", "Length2", "UpToFace2", side2),
            ):
                setattr(feature, typeProp, kind)
                if kind == "Length":
                    setattr(feature, lengthProp, arg)
                else:
                    setattr(feature, faceProp, (arg[0], [arg[1]]))
            self.Doc.recompute()
            return feature

        above = ("UpToFace", (top, "Face5"))
        below = ("UpToFace", (bottom, "Face6"))
        with self.subTest("control: each face ahead of its side"):
            control = pocket(below, above)
            self.assertTrue(control.isValid(), control.getStatusString())
            self.assertAlmostEqual(control.Shape.Volume, 8000 - 25 * 20, places=4)
        for name, side1, side2 in (
            ("both down to the face below (two prisms)", below, below),
            ("side 1 by length, side 2 to the face below (one prism)", ("Length", 5.0), below),
        ):
            with self.subTest(name):
                feature = pocket(side1, side2)
                self.assertFalse(feature.isValid())
                self.assertIn("Side 2 can't reach its face", feature.getStatusString())

    def testPocketUpToLinkOfTwoFaces(self):
        """ops#304: an up-to link naming two faces (the planes z = -5 and z = -8 of one box) is
        an error. The Pocket went down to the first face named alone, with no error: z = -8 for
        [Face5, Face6], past the nearer face z = -5. One face still works."""
        faces = self.Doc.addObject("Part::Box", "Faces")
        faces.Placement.Base = FreeCAD.Vector(-5, -5, -8)
        faces.Length, faces.Width, faces.Height = 10, 10, 3
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = self.Doc.addObject("PartDesign::AdditiveBox", "Block")
        body.addObject(block)
        block.Length = block.Width = block.Height = 20
        block.Placement.Base = FreeCAD.Vector(-10, -10, -10)
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        body.addObject(sketch)
        TestSketcherApp.CreateRectangleSketch(sketch, (-2.5, -2.5), (5, 5))
        self.Doc.recompute()
        pocket = self.Doc.addObject("PartDesign::Pocket", "Pocket")
        body.addObject(pocket)
        pocket.Profile = sketch
        pocket.Type = "UpToFace"
        pocket.UpToFace = (faces, ["Face6"])
        self.Doc.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertAlmostEqual(pocket.Shape.Volume, 8000 - 25 * 5, places=6)
        for names in (["Face5", "Face6"], ["Face6", "Face5"]):
            with self.subTest(faces=names):
                pocket.UpToFace = (faces, names)
                self.Doc.recompute()
                self.assertFalse(pocket.isValid())
                self.assertIn("names several faces", pocket.getStatusString())

    def testPocketUpToFaceLeavesTheBaseAlone(self):
        # ops#347: the up-to face is the base's, and BRepFeat raised it in place. The square is
        # outside the loft, so the pocket removes nothing
        from PartDesignTests.TestPad import LOFT_VOLUME_DELTA, upToTheLoftSide

        base, pocket = upToTheLoftSide(self, self.Doc, "Pocket")
        self.assertTrue(pocket.Shape.isValid())
        self.assertAlmostEqual(pocket.Shape.Volume, base.Shape.Volume, delta=LOFT_VOLUME_DELTA)
        self.assertAlmostEqual(base.Shape.common(pocket.AddSubShape).Volume, 0, places=6)

    def testRefinedPocketLeavesTheBaseAlone(self):
        # ops#354: the 4 x 4 square at x = 22 (y -2..2, z 5..9), outside the loft, and a Pocket
        # up to the loft's side: the cut removes nothing and splits the side. Refine tried to
        # merge the pieces back on the base's own circle and ellipse, and added a curve on surface
        # to them at every recompute (1, 2, 3, ...), in the base feature's stored shape and the
        # Part::Feature's. Refine runs on a copy now: both keep their edges, curve for curve and
        # in their saved text. Refine off is the control
        from PartDesignTests.TestPad import (
            LOFT_VOLUME_DELTA,
            assertBasesKept,
            squareUpToTheLoft,
            toleranceState,
        )

        for refine in (True, False):
            with self.subTest(refine=refine):
                doc = FreeCAD.newDocument("PartDesignTestPocketRefine")
                try:
                    base, pocket = squareUpToTheLoft(doc, "Pocket", 22, 5, 9, refine=refine)
                    self.assertTrue(pocket.isValid(), pocket.getStatusString())
                    loft = doc.getObject("Loft")
                    # The base as it was made: one curve on surface on the circle and the
                    # ellipse, two on the seam
                    for obj in (loft, base):
                        self.assertEqual(toleranceState(obj.Shape)[3], [1, 2, 1], obj.Name)
                    held = [
                        (o.Name, o.Shape, toleranceState(o.Shape), o.Shape.exportBrepToString())
                        for o in (loft, base)
                    ]
                    for _ in range(2):
                        pocket.touch()
                        doc.recompute()
                        self.assertTrue(pocket.isValid(), pocket.getStatusString())
                    assertBasesKept(self, [h[:3] for h in held])
                    for name, shape, _, text in held:
                        self.assertTrue(shape.exportBrepToString() == text, name)
                    self.assertAlmostEqual(
                        pocket.Shape.Volume, base.Shape.Volume, delta=LOFT_VOLUME_DELTA
                    )
                finally:
                    FreeCAD.closeDocument(doc.Name)

    def testPocketUpToALoftedFace(self):
        # ops#353: BRepFeat gave an empty prism up to the loft's B-spline side, and the Pocket
        # was valid and removed nothing. The square is inside the loft, in the plane x = 0: the
        # Pocket removes what lies between it and the side (the loft is symmetric about x = 0,
        # so the same either way)
        from PartDesignTests.TestPad import (
            LOFT_VOLUME_DELTA,
            PRISM_VOLUME_RELATIVE,
            loftSideReach,
            squareUpToTheLoft,
        )

        expected = loftSideReach(0, -2, 2, 5, 9)
        base, pocket = squareUpToTheLoft(self.Doc, "Pocket", 0, 5, 9, False)
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertTrue(pocket.Shape.isValid())
        self.assertEqual(len(pocket.Shape.Solids), 1)
        self.assertAlmostEqual(
            pocket.AddSubShape.Volume, expected, delta=PRISM_VOLUME_RELATIVE * expected
        )
        self.assertAlmostEqual(
            pocket.Shape.Volume, base.Shape.Volume - expected, delta=LOFT_VOLUME_DELTA
        )

    def testPocketUpToALoftedFaceWhoseRimIsInTheWay(self):
        # ops#353 review H1: TestPad's tilted rectangle as a Pocket. The split's solid ran from
        # the rectangle through the near side's patch to the far side, and the Pocket cut the
        # loft's inside between its two sides. It fails, saying why
        from PartDesignTests.TestPad import squareUpToTheLoft

        base, pocket = squareUpToTheLoft(
            self.Doc, "Pocket", 22, 14.5, 17.5, False, FreeCAD.Vector(-1, 0, -0.15)
        )
        self.assertFalse(pocket.isValid())
        self.assertIn("lies in the profile's way", pocket.getStatusString())

    def testPocketUpToABallUnderAPlateOfElementaryFaces(self):
        # ops#361: the block x, y -9..9, z -15..5 with a cavity shaped as TestPad's ball under a
        # plate (planes and spheres only, so the Pocket goes by BRepFeat), and a Pocket from the
        # square x, y -6..6 on its bottom, along +z, up to the cavity's ball below the plate and
        # the plate's bottom. BRepFeat cut away the material in the band's shadow (0.00105): a
        # valid Pocket. It fails, saying why. The control, the square x, y -1..1, stops at the
        # ball's bottom and leaves the shadow alone
        import Part
        from PartDesignTests.TestPad import (
            PRISM_VOLUME_RELATIVE,
            ballAndPlateBottom,
            ballBandShadow,
            ballBottomReach,
            squareSketch,
        )

        V = FreeCAD.Vector
        cavity = Part.makeBox(16, 16, 2, V(-8, -8, 0)).fuse(Part.makeSphere(5, V(0, 0, -0.1)))
        mold = Part.makeBox(18, 18, 20, V(-9, -9, -15)).cut(cavity.removeSplitter())
        for half in (1, 6):
            with self.subTest(half=half):
                doc = FreeCAD.newDocument("PocketUpToABallUnderAPlateOfElementaryFaces")
                try:
                    base = doc.addObject("Part::Feature", "Base")
                    base.Shape = mold
                    body = doc.addObject("PartDesign::Body", "Body")
                    baseFeature = body.newObject("PartDesign::FeatureBase", "BaseFeature")
                    baseFeature.BaseFeature = base
                    doc.recompute()
                    placement = FreeCAD.Placement(V(0, 0, -15), FreeCAD.Rotation())
                    sketch = squareSketch(body, "Square", placement, [(-half, -half, half, half)])
                    pocket = body.newObject("PartDesign::Pocket", "Pocket")
                    pocket.Profile = sketch
                    pocket.Type = "UpToShape"
                    pocket.UpToShape = [(baseFeature, ballAndPlateBottom(baseFeature.Shape))]
                    pocket.Reversed = True
                    doc.recompute()
                    if half == 1:
                        self.assertTrue(pocket.isValid(), pocket.getStatusString())
                        expected = ballBottomReach(1)
                        self.assertAlmostEqual(
                            mold.Volume - pocket.Shape.Volume,
                            expected,
                            delta=PRISM_VOLUME_RELATIVE * expected,
                        )
                        shadow = ballBandShadow()
                        self.assertAlmostEqual(
                            pocket.Shape.common(shadow).Volume, shadow.Volume, places=9
                        )
                    else:
                        self.assertFalse(pocket.isValid())
                        self.assertIn("meets the face from behind", pocket.getStatusString())
                finally:
                    FreeCAD.closeDocument(doc.Name)

    def testPocketUpToATunnelOfElementaryFaces(self):
        # ops#450 (fork PR 359 review, finding 1): the block x, y, z -10..10 with a tunnel of
        # radius 5 about the x axis, and a Pocket from the square x, y -3..3 on its top, down to
        # the tunnel's (concave) cylinder face. It removes the material from the top down to the
        # tunnel's roof, z = sqrt(25 - y^2): 6 (60 - integral of sqrt(25 - y^2) over y -3..3) =
        # 6 (48 - 25 asin(0.6)), 191.47. BRepFeat removed nothing: a valid Pocket. fillsBehind()
        # sends it to the split, which builds it right
        import math
        import Part
        from PartDesignTests.TestPad import PRISM_VOLUME_RELATIVE, squareSketch

        V = FreeCAD.Vector
        block = Part.makeBox(20, 20, 20, V(-10, -10, -10)).cut(
            Part.makeCylinder(5, 20, V(-10, 0, 0), V(1, 0, 0))
        )
        doc = FreeCAD.newDocument("PocketUpToATunnelOfElementaryFaces")
        try:
            base = doc.addObject("Part::Feature", "Base")
            base.Shape = block
            body = doc.addObject("PartDesign::Body", "Body")
            baseFeature = body.newObject("PartDesign::FeatureBase", "BaseFeature")
            baseFeature.BaseFeature = base
            doc.recompute()
            names = [
                "Face%d" % i
                for i, face in enumerate(baseFeature.Shape.Faces, 1)
                if face.Surface.TypeId == "Part::GeomCylinder"
            ]
            placement = FreeCAD.Placement(V(0, 0, 10), FreeCAD.Rotation())
            sketch = squareSketch(body, "Square", placement, [(-3, -3, 3, 3)])
            pocket = body.newObject("PartDesign::Pocket", "Pocket")
            pocket.Profile = sketch
            pocket.Type = "UpToFace"
            pocket.UpToFace = (baseFeature, names)
            doc.recompute()
            self.assertTrue(pocket.isValid(), pocket.getStatusString())
            expected = 6 * (48 - 25 * math.asin(0.6))
            self.assertAlmostEqual(
                block.Volume - pocket.Shape.Volume,
                expected,
                delta=PRISM_VOLUME_RELATIVE * expected,
            )
            self.assertEqual(len(pocket.Shape.Solids), 1)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testPocketUpToABaseWithNames(self):
        """ops#347, review of fork PR 321: a Pocket that cuts through the base, up to its far
        face, keeps the base's names and has the topology of the box less the hole."""
        from PartDesignTests.TestPad import tabOnNamedBase

        tabOnNamedBase(self, self.Doc, "Pocket", "UpToFace")

    def testUpToFaceOffsetBesideTheProfile(self):
        """FreeCAD-CH P3: a Pocket of a 20 x 20 square at z = 0 into the box x, y -15..15, z -20..0,
        up to a smaller face off the square's centre or on it (parallel at z = -10, or slanted,
        z = -10 + x / 4), offset by +2 and -2, as Onshape does (the Onshape facts U1 and U2): the
        end lies on the face's plane moved `offset` along the extrusion, shallower for +2
        (Onshape's default), deeper for -2. Before, +2 went deeper, and a face off the centre
        line turned the offset round once more."""
        import Part
        from PartDesignTests.TestPad import squareSketch, upToOffsetFace

        V = FreeCAD.Vector
        # span (-2, 2): the face on the square's centre line, (4, 8) off it
        for slanted in (False, True):
            for offset, span in ((2.0, (4, 8)), (-2.0, (4, 8)), (2.0, (-2, 2)), (-2.0, (-2, 2))):
                with self.subTest(slanted=slanted, offset=offset, span=span):
                    face = upToOffsetFace(self.Doc, slanted, -10.0, *span)
                    block = self.Doc.addObject("Part::Feature", "Block")
                    block.Shape = Part.makeBox(30, 30, 20, V(-15, -15, -20))
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    base = body.newObject("PartDesign::FeatureBase", "BaseFeature")
                    base.BaseFeature = block
                    sketch = squareSketch(body, "Square", FreeCAD.Placement(), [(-10, -10, 10, 10)])
                    pocket = body.newObject("PartDesign::Pocket", "Pocket")
                    pocket.Profile = sketch
                    pocket.Type = "UpToFace"
                    pocket.UpToFace = (face, ["Face1"])
                    pocket.Offset = offset
                    self.Doc.recompute()
                    self.assertTrue(pocket.isValid(), pocket.getStatusString())
                    # the plane's height at x = 0 is -10 (moved up by the offset), and
                    # the slant's x / 4 averages to 0 over the square
                    depth = 10.0 - offset
                    self.assertAlmostEqual(
                        pocket.Shape.Volume, 30 * 30 * 20 - 400.0 * depth, places=4
                    )
                    box = pocket.Shape.BoundBox
                    self.assertAlmostEqual(box.ZMin, -20.0, places=6)
                    self.assertAlmostEqual(box.ZMax, 0.0, places=6)

    def testUpToVertexOffsetSign(self):
        """FreeCAD-CH: a Pocket of a 20 x 20 square at z = 0 into the box x, y -15..15, z -20..0,
        up to a vertex at z = -10, offset by +2 and -2, as Onshape does (oracle 7c, UV1): the end
        on the vertex's plane moved `offset` along the cut, shallower for +2 (short of the vertex),
        deeper for -2. And side 2 (up, in a box z -20..20) up to a vertex at z = 6: 3 deep on
        side 1, `6 - offset` on side 2. Before, +2 went deeper."""
        import Part
        from PartDesignTests.TestPad import squareSketch, upToVertexMarker

        V = FreeCAD.Vector
        for offset in (2.0, -2.0):
            with self.subTest(case="one side", offset=offset):
                block = self.Doc.addObject("Part::Feature", "Block")
                block.Shape = Part.makeBox(30, 30, 20, V(-15, -15, -20))
                marker = upToVertexMarker(self.Doc, -10.0)
                body = self.Doc.addObject("PartDesign::Body", "Body")
                base = body.newObject("PartDesign::FeatureBase", "BaseFeature")
                base.BaseFeature = block
                sketch = squareSketch(body, "Square", FreeCAD.Placement(), [(-10, -10, 10, 10)])
                pocket = body.newObject("PartDesign::Pocket", "Pocket")
                pocket.Profile = sketch
                pocket.Type = "UpToVertex"
                pocket.UpToFace = (marker, ["Vertex1"])
                pocket.Offset = offset
                self.Doc.recompute()
                self.assertTrue(pocket.isValid(), pocket.getStatusString())
                depth = 10.0 - offset
                self.assertAlmostEqual(pocket.Shape.Volume, 30 * 30 * 20 - 400.0 * depth, places=4)
                self.assertFalse(pocket.Shape.isInside(V(0, 0, -depth + 0.5), 1e-6, True))
                self.assertTrue(pocket.Shape.isInside(V(0, 0, -depth - 0.5), 1e-6, True))
                self.Doc.removeObject("Body")
            with self.subTest(case="side 2", offset=offset):
                block = self.Doc.addObject("Part::Feature", "Block")
                block.Shape = Part.makeBox(30, 30, 40, V(-15, -15, -20))
                marker = upToVertexMarker(self.Doc, 6.0)
                body = self.Doc.addObject("PartDesign::Body", "Body")
                base = body.newObject("PartDesign::FeatureBase", "BaseFeature")
                base.BaseFeature = block
                sketch = squareSketch(body, "Square", FreeCAD.Placement(), [(-10, -10, 10, 10)])
                pocket = body.newObject("PartDesign::Pocket", "Pocket")
                pocket.Profile = sketch
                pocket.Type = "Length"
                pocket.Length = 3
                pocket.SideType = "Two sides"
                pocket.Type2 = "UpToVertex"
                pocket.UpToFace2 = (marker, ["Vertex1"])
                pocket.Offset2 = offset
                self.Doc.recompute()
                self.assertTrue(pocket.isValid(), pocket.getStatusString())
                height = 6.0 - offset
                self.assertAlmostEqual(
                    pocket.Shape.Volume, 30 * 30 * 40 - 400.0 * (3.0 + height), places=4
                )
                self.Doc.removeObject("Body")

    def testPocketUpToFaceOfManyRegionsTakesAboutAsLongAsByLength(self):
        """Sweep G5 (ops#640): 196 separate squares pocketed up to a face, with no base of the
        Pocket's own (each square's prism is its own base). The chained fuses grew with the square
        of the regions; now the extra over the Pocket by length is a fraction of its own time."""
        from PartDesignTests.TestPad import C_VOLUME, C_FACES, PIN_GAP, PIN_SIDE, cWithPins, pinSquares

        squares = pinSquares(14)
        found = {}
        for upTo in (False, True):
            _, _, pocket, found[upTo] = cWithPins(self.Doc, squares, kind="Pocket", upTo=upTo)
            self.assertTrue(pocket.isValid(), pocket.getStatusString())
            shape = pocket.Shape
            self.assertTrue(shape.isValid())
            self.assertEqual(len(shape.Solids), 1)
            self.assertAlmostEqual(
                shape.Volume, C_VOLUME - len(squares) * PIN_SIDE * PIN_SIDE * PIN_GAP, places=4
            )
            self.assertEqual(len(shape.Faces), C_FACES + 4 * len(squares))
            self.Doc.removeObject("Body")
        self.assertLess(found[True], 3 * found[False] + 2.0, found)

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument("PartDesignTestPocket")
        # print ("omit closing document for debugging")


class TestRefineKeepsAValidResult(unittest.TestCase):
    """FreeCAD-CH, replica repro (ops#640): Refine must not make a valid result invalid.

    Designed model: a sphere of radius R = 10, made by a Revolution of a semicircle and scaled
    non-uniformly by Part::Scale (z by P / R, P = 16): a spheroid with one B-spline face, the base of a
    second body. A Pocket, Refine on, cuts from the equator's plane (z = 0) the annulus R - W < r < Ro to
    the depth D = 1, W = 1. With Ro = R the tool's outer wall is tangent to the spheroid along its whole
    equator: Refine merges no face, but it rebuilds them all, and the upper spheroid face came out
    invalid ("Unorientable shape") although the unrefined result is valid.

    Expected, for Ro = R and for the non-tangent control Ro = R + 0.5 alike (the spheroid's radius is at
    most R in -D <= z <= 0, so the outer wall cuts nothing): one valid solid, 5 faces (the upper and lower
    spheroid pieces, the annuli at z = 0 and z = -D, the cylinder r = R - W), and
    V = 4/3 pi R^2 P - pi ((R^2 - (R - W)^2) D - R^2 D^3 / (3 P^2))."""

    R, P, W, D = 10.0, 16.0, 1.0, 1.0

    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestRefineKeepsAValidResult")

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    def expectedVolume(self):
        R, P, W, D = self.R, self.P, self.W, self.D
        return 4.0 / 3.0 * math.pi * R * R * P - math.pi * (
            (R * R - (R - W) ** 2) * D - R * R * D**3 / (3 * P * P)
        )

    def build(self, outer):
        doc = self.Doc
        V = FreeCAD.Vector
        R = self.R
        sphereBody = doc.addObject("PartDesign::Body", "SphereBody")
        semi = sphereBody.newObject("Sketcher::SketchObject", "Semicircle")
        semi.MapMode = "Deactivated"
        semi.addGeometry(Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), R), 0, math.pi))
        semi.addGeometry(Part.LineSegment(V(-R, 0, 0), V(R, 0, 0)))
        revolution = sphereBody.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = semi
        revolution.ReferenceAxis = (semi, ["Edge2"])
        revolution.Angle = 360
        doc.recompute()
        scale = doc.addObject("Part::Scale", "Scale")
        scale.Base = sphereBody
        scale.Uniform = False
        scale.XScale, scale.YScale, scale.ZScale = 1, 1, self.P / R
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = scale
        doc.recompute()
        ring = body.newObject("Sketcher::SketchObject", "Ring")
        ring.MapMode = "Deactivated"
        ring.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), outer))
        ring.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), R - self.W))
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = ring
        pocket.Length = self.D
        pocket.Refine = True
        doc.recompute()
        return pocket

    def checkResult(self, pocket):
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        shape = pocket.Shape
        self.assertTrue(shape.isValid(), "Refine left an invalid result")
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces), 5)
        expected = self.expectedVolume()
        self.assertLess(abs(shape.Volume - expected), 1e-6 * expected)

    def testTangentPocketStaysValid(self):
        self.checkResult(self.build(self.R))

    def testNonTangentPocketStaysValid(self):
        # The control: passes with or without the fix
        self.checkResult(self.build(self.R + 0.5))


class TestPocketSectorRetry(unittest.TestCase):
    """FreeCAD-CH ops#1168 (notes/pocket-sector-retry-1168.md): a plain cylinder's one cut that
    removes nothing although material of the base lies inside the tool is cut again in sectors.

    Model T, designed: the block x -20..20, y -20..15, z -10..10, as a half x >= 0 and its mirror
    image, fused. The half has a horn elbow bore (a circle r 5 in the plane y = 0 about the origin,
    revolved 90 degrees about the z direction through (5, 0, 0), ending on x = 5 about (5, 5, 0)),
    an arm bore r 4 from (5, 5, 0) along +x and a stem bore r 5 from the origin along -y. The
    Pocket: a circle r 5 on x = 5 about (5, 5, 0), Length 10 towards -x, across the junction of the
    two elbows; OCCT cuts this model right, so the switch FREECAD_CH_SECTOR_RETRY=drop stands for
    a dropped cut (the one cut's result replaced by the base)."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TestPocketSectorRetry")
        self.switch = os.environ.get("FREECAD_CH_SECTOR_RETRY")
        os.environ.pop("FREECAD_CH_SECTOR_RETRY", None)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        if self.switch is None:
            os.environ.pop("FREECAD_CH_SECTOR_RETRY", None)
        else:
            os.environ["FREECAD_CH_SECTOR_RETRY"] = self.switch

    @staticmethod
    def bores(s=1.0):
        V = FreeCAD.Vector
        stem = Part.makeCylinder(5 * s, 30 * s, V(0, 0, 0), V(0, -1, 0))
        circle = Part.Face(Part.Wire(Part.makeCircle(5 * s, V(0, 0, 0), V(0, 1, 0))))
        elbow = circle.revolve(V(5 * s, 0, 0), V(0, 0, -1), 90)
        arm = Part.makeCylinder(4 * s, 20 * s, V(5 * s, 5 * s, 0), V(1, 0, 0))
        return [stem, elbow, arm]

    @classmethod
    def modelT(cls, longer=0.0, s=1.0):
        """Model T; `s` scales every length (built at that size, not transformed)."""
        V = FreeCAD.Vector
        half = Part.makeBox((20 + longer) * s, 35 * s, 20 * s, V(0, -20 * s, -10 * s))
        for bore in cls.bores(s):
            half = half.cut(bore)
        mirrored = half.mirror(V(0, 0, 0), V(1, 0, 0))
        return half.fuse(mirrored).removeSplitter()

    def pocket(
        self, switch=None, placement=None, radius=5, centre=(5, 5, 0), seam=0.0, shape=None, length=10
    ):
        """Model T in a Body, and a Pocket of a circle on x = 5 (in the model's frame)."""
        V = FreeCAD.Vector
        if switch is not None:
            os.environ["FREECAD_CH_SECTOR_RETRY"] = switch
        base = self.doc.addObject("Part::Feature", "T")
        base.Shape = shape if shape is not None else self.modelT()
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        frame = placement or FreeCAD.Placement()
        base.Placement = frame
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        sketch.MapMode = "Deactivated"
        # the plane x = 5, its normal +x, its local x turned by `seam` (the tool's seam)
        local = FreeCAD.Placement(
            V(*centre), FreeCAD.Rotation(V(0, 1, 0), 90).multiply(FreeCAD.Rotation(V(0, 0, 1), seam))
        )
        sketch.Placement = frame.multiply(local)
        sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), radius))
        f = body.newObject("PartDesign::Pocket", "Pocket")
        f.Profile = sketch
        f.Length = length
        self.doc.recompute()
        return base, f

    def assertNoNote(self, f):
        self.assertNotIn("do not intersect", f.getStatusString())

    def removed(self, base, f):
        return base.Shape.Volume - f.Shape.Volume

    def testModelTIsCutRightInOneCut(self):
        """The plain Pocket on model T removes the junction's material (6.37 % of the tool)."""
        base, f = self.pocket()
        self.assertTrue(f.isValid(), f.getStatusString())
        self.assertNoNote(f)
        self.assertAlmostEqual(self.removed(base, f) / (250 * math.pi), 0.0637, places=3)

    # model T moved by (37, -21, 13) and turned 30 degrees about z, then 20 about x
    MOVED = FreeCAD.Placement(
        FreeCAD.Vector(37, -21, 13),
        FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 20).multiply(
            FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 30)
        ),
    )

    # model T's Pocket (the tool r 5 on x = 5, Length 10): its volume by quadrature from the primitives
    # (ops#1243; OCCT gives the base 24116.731565, 2e-4 under its exact value). OCCT's intersection curve
    # of the tool's wall with an elbow tangent to it can stop up to ~4e-4 short of its branch point, a
    # gap within the edge's tolerance: the body is right, but the volume integrated over a face with that
    # open 2D wire is off by up to ~0.03 (macOS: +0.016 on the plain Pocket at seam 0, +0.031 on a fuzzy
    # rung). A sector lost is 1.5 and more, and the material grid checks the body itself
    EXACT = 24066.676307
    VOLUME_DELTA = 0.05

    def testSmallRightCutsInALargeBlockAreKept(self):
        """Review r1 L1 and fix review G1: a block 4000 x 4000 x 2500 whose face lies on x = 5, and
        a Pocket r 1, Length 10, into solid material, into a bore r 0.98 along the tool (a widening:
        3.96 % of the tool) and across a wall 0.05 thick over a closed cavity (0.5 %). Each removes
        less than the base's rounding term of the miss tolerance (1e-9 of 4e10 = 40) but more than
        1e-6 of the tool: the retry does not fire, and each is built as today, its material removed
        (before the fix the first two failed: "left material inside the tool"). The "do not
        intersect" note they keep is integration's (ops#640 H3's tolerance), not this retry's."""
        V = FreeCAD.Vector
        block = Part.makeBox(4000, 4000, 2500, V(-3995, -2000, -1250))
        bore = Part.makeCylinder(0.98, 20, V(5, 5, 0), V(-1, 0, 0))
        cavity = Part.makeBox(10.95, 100, 100, V(-6, -45, -50))
        for shape, removed in (
            (block, 10 * math.pi),
            (block.cut(bore), math.pi * (1 - 0.98**2) * 10),
            (block.cut(cavity), math.pi * 0.05),
        ):
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("TestPocketSectorRetry")
            base, f = self.pocket(radius=1, shape=shape)
            self.assertTrue(f.isValid(), f.getStatusString())
            self.assertNotIn("left material inside the tool", f.getStatusString())
            self.assertAlmostEqual(self.removed(base, f), removed, delta=1e-3)

    def testAnUnforcedDroppedCutFailsLoudly(self):
        """Test 1: model T moved and turned, the tool's seam at 45 or 90 degrees: OCCT's one cut
        removes nothing. On Windows no exact rung gives a right result (measured: every rung and
        14 others are refused); on macOS an exact rung is kept, and a fuzzy rung (ops#1243) may be
        on either. So the feature either fails with the new text (before ops#1168: valid, with the
        false "do not intersect" note and the base unchanged) or is right by the primitives."""
        for seam in (45.0, 90.0):
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("TestPocketSectorRetry")
            base, f = self.pocket(placement=self.MOVED, seam=seam)
            with self.subTest(seam=seam):
                if f.isValid():
                    self.assertCutByThePrimitives(base, f, self.EXACT, self.MOVED)
                else:
                    self.assertIn("left material inside the tool", f.getStatusString())

    def testDroppedCutIsCutInSectors(self):
        """Test 2: with the one cut dropped, a rung is kept: the plain Pocket's body, no note.
        Model T as built and with the seam turned 90 degrees, and model T moved and turned with
        the seam at 180 degrees (where its one cut is right)."""
        base, plain = self.pocket()
        faces = len(plain.Shape.Faces)
        for placement, seam in ((None, 0.0), (None, 90.0), (self.MOVED, 180.0)):
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("TestPocketSectorRetry")
            base, f = self.pocket("drop", placement=placement, seam=seam)
            self.assertTrue(f.isValid(), f.getStatusString())
            self.assertNoNote(f)
            self.assertEqual(len(f.Shape.Solids), 1)
            self.assertTrue(f.Shape.isValid())
            self.assertAlmostEqual(f.Shape.Volume, self.EXACT, delta=self.VOLUME_DELTA)
            # the material by the primitives: none inside the tool, the block's elsewhere
            for x in (-4.5, -2.0, 0.0, 2.0, 4.5):
                for y in (1.0, 3.0, 5.0, 7.0, 9.0):
                    for z in (-4.0, -1.0, 0.0, 1.0, 4.0):
                        local = FreeCAD.Vector(x, y, z)
                        point = (placement or FreeCAD.Placement()).multVec(local)
                        inTool = (y - 5) ** 2 + z**2 < 25
                        expected = not inTool and base.Shape.isInside(point, 1e-7, False)
                        self.assertEqual(
                            f.Shape.isInside(point, 1e-7, False), expected, (x, y, z)
                        )
            self.assertAlmostEqual(len(f.Shape.Faces), faces, delta=2)

    def assertCutByThePrimitives(self, base, f, volume, placement=None):
        """One valid solid, the Pocket's exact volume (see EXACT), and the material by the
        primitives: none inside the tool, the block's elsewhere."""
        self.assertTrue(f.isValid(), f.getStatusString())
        self.assertNoNote(f)
        self.assertEqual(len(f.Shape.Solids), 1)
        self.assertTrue(f.Shape.isValid())
        self.assertAlmostEqual(f.Shape.Volume, volume, delta=self.VOLUME_DELTA)
        for x in (-4.5, -2.0, 0.0, 2.0, 4.5):
            for y in (1.0, 3.0, 5.0, 7.0, 9.0):
                for z in (-4.0, -1.0, 0.0, 1.0, 4.0):
                    point = (placement or FreeCAD.Placement()).multVec(FreeCAD.Vector(x, y, z))
                    inTool = (y - 5) ** 2 + z**2 < 25
                    expected = not inTool and base.Shape.isInside(point, 1e-7, False)
                    self.assertEqual(f.Shape.isInside(point, 1e-7, False), expected, (x, y, z))

    # seams where every rung of the dropped cut is right and integration a514119593 refused them
    # all by check c (a scan of 0 to 355 in steps of 5; fx1193). At 35 the misread point lies
    # in the base, beside the elbow's face, where OCCT's line intersector misses a crossing too
    SEAMS = (5.0, 35.0, 50.0, 110.0)

    def testARightRungIsKeptWhereTheClassifierMisreadsAPoint(self):
        """ops#1193: model T with the tool's seam at SEAMS degrees and the one cut dropped: every
        rung removes the right material, but OCCT's solid classifier reads a sample point of the
        result on the wrong side, and check c refused every rung, so the feature failed ("left
        material inside the tool"; T Connector #26 the same). A point the classifier puts on the
        wrong side is read again by the parity of three lines: the first rung is kept (on macOS,
        at 5, 50 and 110, the first fuzzy rung: ops#1243)."""
        for seam in self.SEAMS:
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("TestPocketSectorRetry")
            base, f = self.pocket("drop", seam=seam)
            with self.subTest(seam=seam):
                self.assertCutByThePrimitives(base, f, self.EXACT)

    def testAnUnforcedMisreadAtFifteenTimesTheSize(self):
        """ops#1193, review r1: model T built 15 times as large (the tool r 75, Length 150 on
        x = 75), the seam at 275 degrees, no switch: OCCT's one cut removes nothing, the retry's
        first rung is right (on macOS the first fuzzy rung, ops#1243), and before the second reading check c refused it on a misread point
        (the feature failed, "left material inside the tool"). Now the rung is kept: one valid
        solid, the material by the primitives. The volume is not compared: at this size the
        revolved faces' volume integration differs from Python's cut by about 2 %."""
        s = 15.0
        base, f = self.pocket(
            shape=self.modelT(s=s), radius=5 * s, centre=(5 * s, 5 * s, 0), seam=275.0, length=10 * s
        )
        self.assertTrue(f.isValid(), f.getStatusString())
        self.assertNoNote(f)
        self.assertEqual(len(f.Shape.Solids), 1)
        self.assertTrue(f.Shape.isValid())
        for x in (-4.5, -2.0, 0.0, 2.0, 4.5):
            for y in (1.0, 3.0, 5.0, 7.0, 9.0):
                for z in (-4.0, -1.0, 0.0, 1.0, 4.0):
                    point = FreeCAD.Vector(x, y, z) * s
                    inTool = (y - 5) ** 2 + z**2 < 25
                    expected = not inTool and base.Shape.isInside(point, 1e-7 * s, False)
                    self.assertEqual(f.Shape.isInside(point, 1e-7 * s, False), expected, (x, y, z))

    def testARungThatLeavesMaterialIsStillRefused(self):
        """ops#1193: model T with the seam at 75 degrees, the one cut dropped and the ladder
        (2, 90) alone: that rung is one valid solid that removes about a seventh of the material
        (a sector's cut lost): many points are wrong on both readings, so it is refused and the
        feature fails. Exact rungs only ("exact"): the fuzzy one cuts it right (below)."""
        base, f = self.pocket("drop,exact,2:90", seam=75.0)
        self.assertFalse(f.isValid())
        self.assertIn("left material inside the tool", f.getStatusString())

    def testAFuzzyRungIsKeptWhereTheExactOnesFail(self):
        """ops#1243: the same dropped cut and ladder (2, 90) alone: after the exact rung is refused,
        the same rung with a fuzzy value of 2e-4 of the radius is kept, right by the primitives
        (on macOS the fuzzy rungs keep the dropped cut at seams 5, 50, 110 and model T x15 at 275,
        where every exact rung removes nothing)."""
        base, f = self.pocket("drop,2:90", seam=75.0)
        self.assertCutByThePrimitives(base, f, self.EXACT)

    def testAFuzzyRungLeavesNoFilmInsideTheWall(self):
        """ops#1243 review W4: model T with a bore coaxial with the tool, r 5 - 5e-4, x 0 to 5: the
        Pocket widens it by 5e-4, less than a fuzzy rung's fuzzy value (1e-3), which merges the bore's
        face into the tool's wall and kept that film of material (valid, volume +0.1, 0 of the coarse
        points wrong). With the one cut dropped, the feature is either loud or has no material
        anywhere in the film (the points half way through it, where the base has material)."""
        V = FreeCAD.Vector
        t = 5e-4
        shape = self.modelT().cut(Part.makeCylinder(5 - t, 5, V(0, 5, 0), V(1, 0, 0)))
        base, f = self.pocket("drop", seam=75.0, shape=shape)
        if not f.isValid():
            self.assertIn("left material inside the tool", f.getStatusString())
            return
        for x in (0.5, 1.5, 2.5, 3.5, 4.5):
            for angle in range(0, 360, 15):
                a = math.radians(angle)
                point = V(x, 5 + (5 - t / 2) * math.cos(a), (5 - t / 2) * math.sin(a))
                if base.Shape.isInside(point, 1e-7, False):
                    self.assertFalse(f.Shape.isInside(point, 1e-7, False), (x, angle))

    def testTrueMissesStayAsTheyAre(self):
        """Test 3: cuts that remove nothing: in the arm bore (r 3, r 4 the bore itself): the note,
        the base's volume, with and without the switch off."""
        for radius, centre in ((3, (5, 5, 0)), (4, (5, 5, 0))):
            for switch in (None, "off"):
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("TestPocketSectorRetry")
                # a Pocket from x = 15 towards -x, inside the arm bore up to x = 5
                base, f = self.pocket(switch, radius=radius, centre=(15, 5, 0))
                self.assertTrue(f.isValid(), f.getStatusString())
                self.assertIn("do not intersect", f.getStatusString())
                self.assertAlmostEqual(f.Shape.Volume, base.Shape.Volume, delta=1e-6 * base.Shape.Volume)

    def testAPlainPocketIsUntouched(self):
        """Test 4: a counterbore r 5 over the arm bore removes 90 pi, with or without the retry."""
        results = []
        for switch in (None, "off"):
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("TestPocketSectorRetry")
            base, f = self.pocket(switch, radius=5, centre=(15, 5, 0))
            self.assertTrue(f.isValid(), f.getStatusString())
            self.assertNoNote(f)
            results.append((round(f.Shape.Volume, 3), len(f.Shape.Faces), len(f.Shape.Edges)))
            self.assertAlmostEqual(self.removed(base, f), 90 * math.pi, delta=1e-6 * base.Shape.Volume)
        self.assertEqual(results[0], results[1])

    def testNoRungKeptFailsLoudly(self):
        """Test 5: the dropped cut with every rung refused: the feature fails with the new text;
        with the retry off, today's: valid with the note."""
        base, f = self.pocket("drop,refuse")
        self.assertFalse(f.isValid())
        self.assertIn("left material inside the tool", f.getStatusString())
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.newDocument("TestPocketSectorRetry")
        base, f = self.pocket("drop,off")
        self.assertTrue(f.isValid(), f.getStatusString())
        self.assertIn("do not intersect", f.getStatusString())

    def testNamesSurviveAnEditOfTheBase(self):
        """Test 7: a Chamfer on the pocket's rim made after a kept rung survives the block made
        1 mm longer."""
        base, f = self.pocket("drop")
        def isRim(edge):
            try:
                curve = edge.Curve
            except TypeError:
                return False
            return (
                isinstance(curve, Part.Circle)
                and abs(curve.Radius - 5) < 1e-7
                and abs(curve.Center.x + 5) < 1e-7
            )

        rim = ["Edge%d" % (i + 1) for i, e in enumerate(f.Shape.Edges) if isRim(e)]
        self.assertTrue(rim)
        chamfer = f.getParentGeoFeatureGroup().newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (f, rim[:1])
        chamfer.Size = 0.3
        self.doc.recompute()
        valid = chamfer.isValid()
        base.Shape = self.modelT(longer=1.0)
        self.doc.recompute()
        self.assertTrue(f.isValid(), f.getStatusString())
        if valid:
            self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
