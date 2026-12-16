# SPDX-License-Identifier: LGPL-2.1-or-later
"""FreeCAD-CH lane solid-ops: Thicken, Scale and Offset surface as Body features.

Designed geometry only: a 20 x 20 x 10 box from the origin (top face at z = 10, area 400) and a
cylinder of radius 10, height 20 (lateral area 2 pi 10 20). Each expected value is geometric.
"""

import math
import sys
import time
import unittest

import FreeCAD as App
import Part
import PartDesign

try:
    from PartDesign import SolidOpsFeatures as S
except ImportError:  # run with the source folder on the path
    import SolidOpsFeatures as S


def lateral_face_name(shape):
    for i, f in enumerate(shape.Faces):
        if f.Surface.__class__.__name__ == "Cylinder":
            return "Face%d" % (i + 1)
    raise AssertionError("no cylindrical face")


def top_face_name(shape):
    for i, f in enumerate(shape.Faces):
        if abs(f.CenterOfMass.z - shape.BoundBox.ZMax) < 1e-6 and f.Surface.__class__.__name__ == "Plane":
            return "Face%d" % (i + 1)
    raise AssertionError("no top face")


def _expectedFailureIf(condition, reason):
    """unittest.expectedFailure where condition holds; reason says why (unittest's decorator takes none)."""
    del reason
    return unittest.expectedFailure if condition else (lambda test: test)


class SolidOpsBase(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SolidOps")
        # Source part: the box
        self.src = self.addBody("Src")
        self.box = self.doc.addObject("PartDesign::AdditiveBox", "Box")
        self.box.Length, self.box.Width, self.box.Height = 20, 20, 10
        self.src.addObject(self.box)
        # Source part: the cylinder, far away
        self.cylBody = self.addBody("CylBody")
        self.cyl = self.doc.addObject("PartDesign::AdditiveCylinder", "Cyl")
        self.cyl.Radius, self.cyl.Height = 10, 20
        self.cylBody.addObject(self.cyl)
        self.cylBody.Placement = App.Placement(App.Vector(100, 0, 0), App.Rotation())
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def addBody(self, name):
        return self.doc.addObject("PartDesign::Body", name)

    def top(self):
        return (self.box, [top_face_name(self.box.Shape)])

    def lateral(self):
        return (self.cyl, [lateral_face_name(self.cyl.Shape)])

    def newPart(self):
        return self.addBody("Part")

    def assertBox(self, shape, xmin, xmax, ymin, ymax, zmin, zmax, tol=1e-5):
        b = shape.BoundBox
        for got, want in ((b.XMin, xmin), (b.XMax, xmax), (b.YMin, ymin), (b.YMax, ymax), (b.ZMin, zmin), (b.ZMax, zmax)):
            self.assertAlmostEqual(got, want, delta=tol)

    def xzPad(self, body):
        """A 20 x 10 rectangle on the Body's XZ plane padded 5: x 0..20, y -5..0, z 0..10 (round 3, SO1)."""
        plane = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"][0]
        sk = body.newObject("Sketcher::SketchObject", "XZSketch")
        sk.AttachmentSupport = [(plane, "")]
        sk.MapMode = "FlatFace"
        pts = [App.Vector(0, 0, 0), App.Vector(20, 0, 0), App.Vector(20, 10, 0), App.Vector(0, 10, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        pad = body.newObject("PartDesign::Pad", "XZPad")
        pad.Profile = sk
        pad.Length = 5
        self.doc.recompute()
        self.assertBox(pad.Shape, 0, 20, -5, 0, 0, 10)
        return pad

    def faceAtZ(self, feature, z):
        for i, f in enumerate(feature.Shape.Faces):
            if abs(f.BoundBox.ZMin - z) < 1e-6 and abs(f.BoundBox.ZMax - z) < 1e-6:
                return (feature, ["Face%d" % (i + 1)])
        raise AssertionError("no face at z = %g" % z)

    def globalBox(self, feature, body, *box):
        shape = feature.Shape.copy()
        shape.Placement = body.Placement.multiply(shape.Placement)
        self.assertBox(shape, *box)

    def assertInvalid(self, feature, text):
        self.doc.recompute()
        self.assertIn("Invalid", feature.State, "expected a loud failure")
        self.assertIn(text.lower(), (feature.getStatusString() or "").lower())


class TestThicken(SolidOpsBase):
    def testPlanarOneSideIsAnExactSlab(self):
        part = self.newPart()
        t = S.make_thicken(part, [self.top()], 2.0, 0.0)
        self.doc.recompute()
        self.assertEqual(t.State, ["Up-to-date"])
        s = t.Shape
        self.assertAlmostEqual(s.Volume, 800.0, 5)
        self.assertAlmostEqual(s.Area, 960.0, 5)
        self.assertEqual(len(s.Faces), 6)
        self.assertBox(s, 0, 20, 0, 20, 10, 12)

    def testBothSides(self):
        part = self.newPart()
        t = S.make_thicken(part, [self.top()], 2.0, 1.0)
        self.doc.recompute()
        self.assertAlmostEqual(t.Shape.Volume, 1200.0, 5)
        self.assertBox(t.Shape, 0, 20, 0, 20, 9, 12)
        self.assertEqual(len(t.Shape.Faces), 6)

    def testOnlyTheOtherSide(self):
        part = self.newPart()
        t = S.make_thicken(part, [self.top()], 0.0, 3.0)
        self.doc.recompute()
        self.assertAlmostEqual(t.Shape.Volume, 1200.0, 5)
        self.assertBox(t.Shape, 0, 20, 0, 20, 7, 10)

    def testElementNamesAreMapped(self):
        part = self.newPart()
        t = S.make_thicken(part, [self.top()], 2.0, 0.0)
        self.doc.recompute()
        self.assertGreater(len(t.Shape.ElementMap), 6)
        self.assertTrue(any(";OFS" in k for k in t.Shape.ElementMap))

    def testCylinderOutAndIn(self):
        part = self.newPart()
        out = S.make_thicken(part, [self.lateral()], 1.0, 0.0)
        self.doc.recompute()
        self.assertAlmostEqual(out.Shape.Volume, math.pi * (121 - 100) * 20, 3)
        part2 = self.newPart()
        inn = S.make_thicken(part2, [self.lateral()], 0.0, 1.0)
        self.doc.recompute()
        self.assertAlmostEqual(inn.Shape.Volume, math.pi * (100 - 81) * 20, 3)

    def testAddMergesIntoThePart(self):
        part = self.addBody("AddPart")
        base = self.doc.addObject("PartDesign::AdditiveBox", "B2")
        base.Length, base.Width, base.Height = 20, 20, 10
        part.addObject(base)
        self.doc.recompute()
        t = S.make_thicken(part, [(base, [top_face_name(base.Shape)])], 2.0, 0.0)
        self.doc.recompute()
        self.assertEqual(t.State, ["Up-to-date"])
        self.assertAlmostEqual(t.Shape.Volume, 4800.0, 4)
        self.assertEqual(len(t.Shape.Solids), 1)
        self.assertEqual(len(t.Shape.Faces), 6)
        self.assertBox(t.Shape, 0, 20, 0, 20, 0, 12)

    def testRemoveCutsTheSlab(self):
        part = self.addBody("CutPart")
        base = self.doc.addObject("PartDesign::AdditiveBox", "B3")
        base.Length, base.Width, base.Height = 20, 20, 10
        part.addObject(base)
        self.doc.recompute()
        t = S.make_thicken(part, [(base, [top_face_name(base.Shape)])], 0.0, 2.0, "Subtraction")
        self.doc.recompute()
        self.assertEqual(t.State, ["Up-to-date"])
        self.assertAlmostEqual(t.Shape.Volume, 3200.0, 4)
        self.assertBox(t.Shape, 0, 20, 0, 20, 0, 8)

    def testIntersectKeepsTheOverlap(self):
        part = self.addBody("CommonPart")
        base = self.doc.addObject("PartDesign::AdditiveBox", "B4")
        base.Length, base.Width, base.Height = 20, 20, 10
        part.addObject(base)
        self.doc.recompute()
        t = S.make_thicken(part, [(base, [top_face_name(base.Shape)])], 2.0, 3.0, "Common")
        self.doc.recompute()
        self.assertAlmostEqual(t.Shape.Volume, 1200.0, 4)
        self.assertBox(t.Shape, 0, 20, 0, 20, 7, 10)

    def testTwoDisconnectedFaces(self):
        faces = self.box.Shape
        bottom = None
        for i, f in enumerate(faces.Faces):
            if abs(f.CenterOfMass.z) < 1e-6 and f.Surface.__class__.__name__ == "Plane":
                bottom = "Face%d" % (i + 1)
        part = self.newPart()
        t = S.make_thicken(part, [(self.box, [top_face_name(faces), bottom])], 1.0, 0.0)
        self.doc.recompute()
        self.assertEqual(t.State, ["Up-to-date"])
        self.assertAlmostEqual(t.Shape.Volume, 800.0, 4)
        self.assertEqual(len(t.Shape.Solids), 2)

    # ---- loud failures
    def testFaceOfAPlacedBodyThickensInPlace(self):
        """SO3: the face's own Body is placed; the slab lies on the face, in a part at the origin
        and in a placed one (Onshape has no Body placement)."""
        self.src.Placement = App.Placement(App.Vector(100, 0, 0), App.Rotation())
        self.doc.recompute()
        t = S.make_thicken(self.newPart(), [self.top()], 2.0, 0.0)
        part2 = self.newPart()
        part2.Placement = App.Placement(App.Vector(0, 50, 0), App.Rotation())
        t2 = S.make_thicken(part2, [self.top()], 2.0, 0.0)
        self.doc.recompute()
        self.assertBox(t.Shape, 100, 120, 0, 20, 10, 12)
        self.globalBox(t2, part2, 100, 120, 0, 20, 10, 12)

    def testFaceOfAnXZPadThickensInPlace(self):
        pad = self.xzPad(self.addBody("XZ"))
        t = S.make_thicken(self.newPart(), [self.faceAtZ(pad, 10)], 2.0, 0.0)
        self.doc.recompute()
        self.assertBox(t.Shape, 0, 20, -5, 0, 10, 12)

    def testZeroThicknessFails(self):
        t = S.make_thicken(self.newPart(), [self.top()], 0.0, 0.0)
        self.assertInvalid(t, "thickness is zero")

    def testNoFaceFails(self):
        t = S.make_thicken(self.newPart(), [], 1.0, 0.0)
        self.assertInvalid(t, "select a face")

    def testNegativeThicknessFails(self):
        t = S.make_thicken(self.newPart(), [self.top()], 1.0, 0.0)
        with self.assertRaises(ValueError):
            t.Thickness1 = -1  # refused at the property, before any recompute

    def testRemoveWithNothingBeforeItFails(self):
        t = S.make_thicken(self.newPart(), [self.top()], 1.0, 0.0, "Subtraction")
        self.assertInvalid(t, "no merge scope selected")

    def testInwardBeyondTheRadiusFails(self):
        t = S.make_thicken(self.newPart(), [self.lateral()], 0.0, 12.0)
        self.doc.recompute()
        self.assertIn("Invalid", t.State, "a cylinder thickened inward past its radius must fail")

    def testSurvivesSaveAndReload(self):
        import os, tempfile

        part = self.newPart()
        S.make_thicken(part, [self.top()], 2.0, 1.0)
        self.doc.recompute()
        path = os.path.join(tempfile.mkdtemp(), "t.FCStd")
        self.doc.saveAs(path)
        name = self.doc.Name
        App.closeDocument(name)
        self.doc = App.openDocument(path)
        t = self.doc.getObject("Thicken")
        t.touch()
        self.doc.recompute()
        self.assertEqual(t.State, ["Up-to-date"])
        self.assertAlmostEqual(t.Shape.Volume, 1200.0, 4)
        self.assertEqual(t.Operation, "Union")
        t.Operation = "Subtraction"  # the widened list came back
        self.assertEqual(t.Operation, "Subtraction")


class TestThickenOnshapeOptions(SolidOpsBase):
    def testDefaultIsFiveAlongTheNormal(self):
        t = S.make_thicken(self.newPart(), [self.top()])
        self.doc.recompute()
        self.assertBox(t.Shape, 0, 20, 0, 20, 10, 15)

    def testFlipPutsThicknessOneAgainstTheNormal(self):
        t = S.make_thicken(self.newPart(), [self.top()], 2.0, 3.0)
        t.Flip = True
        self.doc.recompute()
        self.assertBox(t.Shape, 0, 20, 0, 20, 8, 13)

    def testMidplaneUsesTheTotalThickness(self):
        t = S.make_thicken(self.newPart(), [self.top()])
        t.Midplane = True
        t.Thickness = 4.0
        self.doc.recompute()
        self.assertBox(t.Shape, 0, 20, 0, 20, 8, 12)


class TestScale(SolidOpsBase):
    def testUniformAboutAPoint(self):
        s = S.make_scale(self.src, App.Vector(5, 5, 5), 2.0)
        self.doc.recompute()
        self.assertEqual(s.State, ["Up-to-date"])
        self.assertAlmostEqual(s.Shape.Volume, 32000.0, 4)
        self.assertBox(s.Shape, -5, 35, -5, 35, -5, 15)
        self.assertEqual(len(s.Shape.Faces), 6)

    def testUniformAboutTheOriginKeepsTheCorner(self):
        s = S.make_scale(self.src, App.Vector(), 0.5)
        self.doc.recompute()
        self.assertAlmostEqual(s.Shape.Volume, 500.0, 5)
        self.assertBox(s.Shape, 0, 10, 0, 10, 0, 5)

    def testPerAxis(self):
        s = S.make_scale(self.src, App.Vector(), factors=(2.0, 1.0, 0.5))
        self.doc.recompute()
        self.assertAlmostEqual(s.Shape.Volume, 4000.0, 5)
        self.assertBox(s.Shape, 0, 40, 0, 20, 0, 5)
        self.assertAlmostEqual(s.Shape.Area, 2 * (40 * 20 + 40 * 5 + 20 * 5), 5)

    def testPerAxisAboutAPoint(self):
        s = S.make_scale(self.src, App.Vector(10, 10, 10), factors=(1.0, 2.0, 3.0))
        self.doc.recompute()
        self.assertBox(s.Shape, 0, 20, -10, 30, -20, 10)

    def testNamesSurvive(self):
        s = S.make_scale(self.src, App.Vector(), factors=(2.0, 1.0, 0.5))
        self.doc.recompute()
        self.assertGreater(len(s.Shape.ElementMap), 6)

    def testCylinderScalesAsAnEllipticCylinder(self):
        s = S.make_scale(self.cylBody, self.cyl.Shape.CenterOfMass, factors=(2.0, 1.0, 1.0))
        self.doc.recompute()
        # An ellipse of semi-axes 20 and 10: the volume integral of the NURBS the non-uniform
        # transform makes is good to about 1 %; the box is exact
        self.assertAlmostEqual(s.Shape.Volume, math.pi * 100 * 20 * 2, delta=0.015 * math.pi * 4000)
        c = self.cyl.Shape.CenterOfMass
        # BoundBox of a NURBS is its pole hull; the optimal box is the true extent
        b = s.Shape.optimalBoundingBox()
        for got, want in ((b.XMin, c.x - 20), (b.XMax, c.x + 20), (b.YMin, c.y - 10), (b.YMax, c.y + 10)):
            self.assertAlmostEqual(got, want, delta=1e-3)

    def testScaleAfterAnAddKeepsOnePart(self):
        t = S.make_thicken(self.src, [(self.box, [top_face_name(self.box.Shape)])], 2.0, 0.0)
        s = S.make_scale(self.src, App.Vector(), 2.0)
        self.doc.recompute()
        self.assertAlmostEqual(s.Shape.Volume, 4800.0 * 8, 3)

    # ---- loud failures
    def testScaleOfAPadOnTheXZPlaneStaysInPlace(self):
        """SO1: the Pad's Placement is the XZ sketch's; factor 1 changes nothing, 2 doubles about
        the origin, (2, 1, 1) stretches along x only."""
        for factors, box in (
            ((1.0, 1.0, 1.0), (0, 20, -5, 0, 0, 10)),
            ((2.0, 2.0, 2.0), (0, 40, -10, 0, 0, 20)),
            ((2.0, 1.0, 1.0), (0, 40, -5, 0, 0, 10)),
        ):
            with self.subTest(factors=factors):
                body = self.addBody("XZ")
                self.xzPad(body)
                if factors[0] == factors[1] == factors[2]:
                    s = S.make_scale(body, App.Vector(), factor=factors[0])
                else:
                    s = S.make_scale(body, App.Vector(), factors=factors)
                self.doc.recompute()
                self.assertEqual(s.State, ["Up-to-date"])
                self.assertBox(s.Shape, *box)
                self.assertBox(body.Shape, *box)

    def testPocketThroughANonUniformlyScaledCylinder(self):
        """Rehearsal 3's F1 against Onshape (oracle 5): cylinder r10 h20 scaled (2, 1, 1) about the
        origin, then a Pocket through all of a slot x 15..25, |y| < 5 and a hole r3. Onshape: valid,
        11174.645, x max 17.321 (the ellipse at y = 5). The geometry is exact; the volume is checked on
        a fine tessellation, since OCCT's volume integral of a rational B-spline is about 0.9 % high."""
        body = self.addBody("Ellipse")
        cyl = self.doc.addObject("PartDesign::AdditiveCylinder", "Round")
        cyl.Radius, cyl.Height = 10, 20
        body.addObject(cyl)
        S.make_scale(body, App.Vector(), factors=(2.0, 1.0, 1.0))
        plane = [f for f in body.Origin.OriginFeatures if f.Role == "XY_Plane"][0]
        sk = body.newObject("Sketcher::SketchObject", "Cuts")
        sk.AttachmentSupport = [(plane, "")]
        sk.MapMode = "FlatFace"
        pts = [App.Vector(15, -5, 0), App.Vector(25, -5, 0), App.Vector(25, 5, 0), App.Vector(15, 5, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        sk.addGeometry(Part.Circle(App.Vector(), App.Vector(0, 0, 1), 3))
        pocket = body.newObject("PartDesign::Pocket", "Through")
        pocket.Profile = sk
        pocket.Type = "ThroughAll"
        pocket.Midplane = True
        self.doc.recompute()
        self.assertEqual(pocket.State, ["Up-to-date"])
        shape = pocket.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        # exact: the ellipse x = 20 sqrt(1 - y^2 / 100), less the slot beyond x = 15 for |y| < 5, less the hole
        slot = 200 * (0.5 * math.sqrt(0.75) + math.asin(0.5)) - 150
        want = 20 * (math.pi * 200 - slot - math.pi * 9)
        pts, tris = shape.tessellate(0.001)
        got = sum(pts[a].dot(pts[b].cross(pts[c])) for a, b, c in tris) / 6
        self.assertAlmostEqual(got, want, delta=1e-4 * want)
        self.assertAlmostEqual(want, 11174.645, delta=0.5)  # Onshape's figure
        self.assertAlmostEqual(shape.optimalBoundingBox().XMax, 20 * math.sqrt(0.75), delta=1e-3)

    def testZeroFactorFails(self):
        s = S.make_scale(self.src, App.Vector(), 0.0)
        self.assertInvalid(s, "must be between")

    def testFactorRangeIsOnshapes(self):
        for factor, ok in ((1e-6, False), (2e5, False), (1e-4, True), (1e5, True)):
            part = self.newPart()
            b = self.doc.addObject("PartDesign::AdditiveBox", "B3")
            part.addObject(b)
            sc = S.make_scale(part, None, factor)
            self.doc.recompute()
            self.assertEqual("Invalid" not in sc.State, ok, "%g: %s" % (factor, sc.getStatusString()))

    def testNegativeFactorFails(self):
        s = S.make_scale(self.src, App.Vector(), factors=(1.0, -1.0, 1.0))
        self.assertInvalid(s, "must be between")

    def testNothingToScaleFails(self):
        s = S.make_scale(self.newPart(), App.Vector(), 2.0)
        self.assertInvalid(s, "nothing to scale")

    def testDependentFeatureFollowsTheScale(self):
        s = S.make_scale(self.src, App.Vector(), 2.0)
        pad = self.doc.addObject("PartDesign::AdditiveBox", "Late")
        pad.Length = pad.Width = pad.Height = 1
        pad.Placement = App.Placement(App.Vector(100, 100, 100), App.Rotation())
        self.src.addObject(pad)
        self.doc.recompute()
        self.assertAlmostEqual(self.src.Shape.Volume, 32000.0 + 1, 3)
        s.Factor = 3.0
        self.doc.recompute()
        self.assertAlmostEqual(self.src.Shape.Volume, 108000.0 + 1, 3)


class TestOffsetSurface(SolidOpsBase):
    def testPlanarOutAndFlipped(self):
        o = S.make_offset_surface(self.newPart(), [self.top()], 3.0)
        self.doc.recompute()
        self.assertEqual(o.State, ["Up-to-date"])
        self.assertAlmostEqual(o.Shape.Area, 400.0, 5)
        self.assertEqual(len(o.Shape.Faces), 1)
        self.assertBox(o.Shape, 0, 20, 0, 20, 13, 13)
        f = S.make_offset_surface(self.newPart(), [self.top()], 3.0, flip=True)
        self.doc.recompute()
        self.assertBox(f.Shape, 0, 20, 0, 20, 7, 7)

    def testNegativeDistanceIsRejected(self):
        o = S.make_offset_surface(self.newPart(), [self.top()], -3.0)
        self.assertInvalid(o, "negative")

    def testZeroDistanceIsACopy(self):
        o = S.make_offset_surface(self.newPart(), [self.top()], 0.0)
        self.doc.recompute()
        self.assertEqual(o.State, ["Up-to-date"])
        self.assertBox(o.Shape, 0, 20, 0, 20, 10, 10)

    def testDefaultDistanceIsFive(self):
        o = S.make_offset_surface(self.newPart(), [self.top()])
        self.doc.recompute()
        self.assertBox(o.Shape, 0, 20, 0, 20, 15, 15)

    def testAdjacentFacesAreOneSharpSheet(self):
        """Onshape OS2: top + front, 2: one sheet, the faces extended to meet (20x22 + 20x12 = 680)."""
        faces = self.box.Shape
        front = [
            "Face%d" % (i + 1)
            for i, f in enumerate(faces.Faces)
            if abs(f.CenterOfMass.y) < 1e-6 and f.Surface.__class__.__name__ == "Plane"
        ][0]
        o = S.make_offset_surface(self.newPart(), [(self.box, [top_face_name(faces), front])], 2.0)
        self.doc.recompute()
        self.assertEqual(o.State, ["Up-to-date"], o.getStatusString())
        self.assertEqual(len(o.Shape.Faces), 2)
        self.assertAlmostEqual(o.Shape.Area, 680.0, 3)

    def testCylinderOutAndIn(self):
        o = S.make_offset_surface(self.newPart(), [self.lateral()], 2.0)
        i = S.make_offset_surface(self.newPart(), [self.lateral()], 2.0, flip=True)
        self.doc.recompute()
        self.assertAlmostEqual(o.Shape.Area, 2 * math.pi * 12 * 20, 3)
        self.assertAlmostEqual(i.Shape.Area, 2 * math.pi * 8 * 20, 3)

    def testTwoFaces(self):
        faces = self.box.Shape
        bottom = [
            "Face%d" % (i + 1)
            for i, f in enumerate(faces.Faces)
            if abs(f.CenterOfMass.z) < 1e-6 and f.Surface.__class__.__name__ == "Plane"
        ][0]
        o = S.make_offset_surface(self.newPart(), [(self.box, [top_face_name(faces), bottom])], 1.0)
        self.doc.recompute()
        self.assertAlmostEqual(o.Shape.Area, 800.0, 4)
        self.assertEqual(len(o.Shape.Faces), 2)

    def testNamesAreMapped(self):
        o = S.make_offset_surface(self.newPart(), [self.top()], 3.0)
        self.doc.recompute()
        self.assertTrue(any(";OFS" in k for k in o.Shape.ElementMap))

    def testFeatureAfterTheOffsetSeesTheSheet(self):
        part = self.newPart()
        o = S.make_offset_surface(part, [self.top()], 3.0)
        self.doc.recompute()
        self.assertEqual(part.Shape.ShapeType, "Shell")

    # ---- loud failures
    def testNoFaceFails(self):
        o = S.make_offset_surface(self.newPart(), [], 1.0)
        self.assertInvalid(o, "select a face")

    def testZeroDistanceCopyOfAnXZPadFaceStaysInPlace(self):
        """SO2: a copy (distance 0) and an offset (3) of the top of a Pad on the XZ plane."""
        pad = self.xzPad(self.addBody("XZ"))
        copy = S.make_offset_surface(self.newPart(), [self.faceAtZ(pad, 10)], 0.0)
        moved = S.make_offset_surface(self.newPart(), [self.faceAtZ(pad, 10)], 3.0)
        self.doc.recompute()
        self.assertBox(copy.Shape, 0, 20, -5, 0, 10, 10)
        self.assertBox(moved.Shape, 0, 20, -5, 0, 13, 13)

    def testFaceOfAPlacedBodyOffsetsInPlace(self):
        """SO3 for Offset surface: the sheet lies above the face, wherever the two Bodies are."""
        self.src.Placement = App.Placement(App.Vector(100, 0, 0), App.Rotation())
        part = self.newPart()
        part.Placement = App.Placement(App.Vector(0, 50, 0), App.Rotation())
        o = S.make_offset_surface(part, [self.top()], 3.0)
        self.doc.recompute()
        self.globalBox(o, part, 100, 120, 0, 20, 13, 13)

    def testLinksToAnotherBodyAreInScope(self):
        """Rehearsal 3's F4: the face of another Body is a global link, so no out-of-scope warning."""
        o = S.make_offset_surface(self.newPart(), [self.top()], 3.0)
        t = S.make_thicken(self.newPart(), [self.top()], 3.0)
        for f in (o, t):
            self.assertEqual(f.getTypeIdOfProperty("Base"), "App::PropertyLinkSubListGlobal")

    def testInwardBeyondTheRadiusFails(self):
        o = S.make_offset_surface(self.newPart(), [self.lateral()], 12.0, flip=True)
        self.doc.recompute()
        self.assertIn("Invalid", o.State, "a cylinder offset inward past its radius must fail")


def suite():
    s = unittest.TestSuite()
    for cls in (TestThicken, TestThickenOnshapeOptions, TestScale, TestOffsetSurface):
        s.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(cls))
    return s


if __name__ == "__main__":
    unittest.TextTestRunner(verbosity=2).run(suite())


class TestSolidOpsExpressions(SolidOpsBase):
    """Variables drive the main length of each feature, and keep driving it after save and reopen."""

    def addVariables(self):
        vs = self.doc.addObject("App::VarSet", "Variables")
        vs.addProperty("App::PropertyLength", "Thick")
        vs.addProperty("App::PropertyLength", "Dist")
        vs.addProperty("App::PropertyFloat", "Scl")
        vs.Thick, vs.Dist, vs.Scl = 2.0, 3.0, 2.0
        return vs

    def reopen(self):
        import os, tempfile

        path = os.path.join(tempfile.mkdtemp(), "e.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        return self.doc

    def testThickenExpression(self):
        vs = self.addVariables()
        t = S.make_thicken(self.newPart(), [self.top()], 1.0, 0.0)
        t.setExpression("Thickness1", "Variables.Thick")
        self.doc.recompute()
        self.assertAlmostEqual(t.Shape.Volume, 800.0, 4)
        vs.Thick = 5.0
        self.doc.recompute()
        self.assertAlmostEqual(t.Shape.Volume, 2000.0, 4)

    def testScaleExpression(self):
        vs = self.addVariables()
        part = self.newPart()
        b = self.doc.addObject("PartDesign::AdditiveBox", "B2")
        b.Length, b.Width, b.Height = 10, 10, 10
        part.addObject(b)
        sc = S.make_scale(part)
        sc.setExpression("Factor", "Variables.Scl")
        self.doc.recompute()
        self.assertAlmostEqual(sc.Shape.Volume, 8000.0, 2)
        vs.Scl = 3.0
        self.doc.recompute()
        self.assertAlmostEqual(sc.Shape.Volume, 27000.0, 2)

    def testScalePointComponentExpression(self):
        self.addVariables()
        part = self.newPart()
        b = self.doc.addObject("PartDesign::AdditiveBox", "B2")
        b.Length, b.Width, b.Height = 10, 10, 10
        part.addObject(b)
        sc = S.make_scale(part, None, 2.0)
        sc.setExpression("Point.x", "Variables.Thick * 5")  # 10 mm
        self.doc.recompute()
        self.assertAlmostEqual(sc.Shape.BoundBox.XMin, -10.0, 4)  # about x = 10: 0 -> -10, 10 stays

    def testOffsetExpression(self):
        vs = self.addVariables()
        o = S.make_offset_surface(self.newPart(), [self.top()], 1.0)
        o.setExpression("Distance", "Variables.Dist")
        self.doc.recompute()
        self.assertAlmostEqual(o.Shape.BoundBox.ZMin, 13.0, 5)
        vs.Dist = 4.0
        self.doc.recompute()
        self.assertAlmostEqual(o.Shape.BoundBox.ZMin, 14.0, 5)

    def testExpressionsSurviveSaveAndReopen(self):
        vs = self.addVariables()
        t = S.make_thicken(self.newPart(), [self.top()], 1.0, 0.0)
        t.setExpression("Thickness1", "Variables.Thick")
        part = self.newPart()
        b = self.doc.addObject("PartDesign::AdditiveBox", "B2")
        b.Length, b.Width, b.Height = 10, 10, 10
        part.addObject(b)
        sc = S.make_scale(part)
        sc.setExpression("Factor", "Variables.Scl")
        o = S.make_offset_surface(self.newPart(), [self.top()], 1.0)
        o.setExpression("Distance", "Variables.Dist")
        self.doc.recompute()
        self.reopen()
        vs = self.doc.getObject("Variables")
        t, sc, o = (self.doc.getObject(n) for n in ("Thicken", "Scale", "OffsetSurface"))
        for f, prop in ((t, "Thickness1"), (sc, "Factor"), (o, "Distance")):
            self.assertIn(prop, [p for p, _ in f.ExpressionEngine])
        # a changed variable recomputes each feature: the proxies are back
        vs.Thick, vs.Scl, vs.Dist = 5.0, 3.0, 4.0
        self.doc.recompute()
        for f in (t, sc, o):
            self.assertEqual(f.State, ["Up-to-date"], f.getStatusString())
        self.assertAlmostEqual(t.Shape.Volume, 2000.0, 4)
        self.assertAlmostEqual(sc.Shape.Volume, 27000.0, 2)
        self.assertAlmostEqual(o.Shape.BoundBox.ZMin, 14.0, 5)


# ---------------------------------------------------------------- Thicken of a bent bore (ops#640)


def ring_moment(R, d):
    """The integral of (d - x) over the part of the disc of radius R (centre at x = 0) with x <= d:
    the revolved volume per radian of that part about the line x = d (Pappus)."""
    if R <= d:
        return math.pi * R * R * d
    s = math.sqrt(R * R - d * d)
    area = d * s + R * R * math.asin(d / R) + R * R * math.pi / 2
    return d * area + 2.0 / 3.0 * s ** 3


def ring_moment_past(R, d):
    """The integral of (x - d) over the part of the same disc with x > d: the revolved volume per
    radian of the disc's part past the line x = d."""
    return max(0.0, ring_moment(R, d) - math.pi * R * R * d)


def annular_tube(centre, axis, r_in, r_out, length):
    t = Part.makeCylinder(r_out, length, centre, axis)
    return t.cut(Part.makeCylinder(r_in, length, centre, axis))


class TestThickenBend(unittest.TestCase):
    """A bore of radius 4 in a 40 x 30 x 20 box: down from the top, a bend about a line at distance
    `major` from the bore's centre, then a straight leg. The sheet is the bore's three faces (offset
    surface at 0); their normals point toward the bore's axis. At major 4 the bend is a horn torus.

    The rule (Onshape, notes/onshape-facts.md TK1-TK4): the result is the union of the ring swept along
    the bore, filled up to the bend's axis and nothing beyond it. Its volume: the two straight annular
    tubes, plus the near side of the ring revolved through the bend (Pappus, ring_moment), minus the
    tubes' overlap at the inner corner (their parts past the axis)."""

    def setUp(self):
        self.doc = App.newDocument("ThickenBend")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def bore(self, major, angle=90.0, leg=40.0, phase=0.0):
        """phase: the bore's circles turned about their own axis by that many degrees, which moves their
        start vertex (ops#1043: at major 4 the sheet's bend is then two faces)."""
        V = App.Vector
        z0 = 6.0 + major
        self.geo = (major, angle, leg, z0)
        ap, ad = V(15 + major, 0, z0), V(0, -1, 0)
        rot = App.Rotation(ad, angle)
        self.legStart = ap + rot.multVec(V(15, 15, z0) - ap)
        self.legDir = rot.multVec(V(0, 0, -1))
        def disc(c, n):
            e = Part.makeCircle(4.0, c, n)
            e.rotate(c, n, phase)
            return Part.Face(Part.Wire(e))

        cut = [disc(V(15, 15, 20), V(0, 0, 1)).extrude(V(0, 0, z0 - 20)),
               disc(V(15, 15, z0), V(0, 0, 1)).revolve(ap, ad, angle),
               disc(self.legStart, self.legDir).extrude(self.legDir * leg)]
        a = self.doc.addObject("Part::Feature", "A")
        a.Shape = Part.makeBox(40, 30, 20).cut(cut).removeSplitter()
        names = tuple("Face%d" % (k + 1) for k, f in enumerate(a.Shape.Faces) if f.Surface.__class__.__name__ != "Plane")
        self.assertIn(len(names), (3, 4))
        srf = S.make_offset_surface(self.doc.addObject("PartDesign::Body", "S"), [(a, names)], 0.0, name="Srf")
        return srf

    def thicken(self, srf, t1=0.0, t2=0.0, midplane=None):
        t = S.make_thicken(self.doc.addObject("PartDesign::Body", "T"), [(srf, "")], 0.75, 0.0, name="Thk")
        if midplane is not None:
            t.Midplane, t.Thickness = True, midplane
        else:
            t.Thickness1, t.Thickness2 = t1, t2
        self.doc.recompute()
        self.assertEqual(srf.State, ["Up-to-date"], srf.getStatusString())
        return t

    def expected(self, r_in, r_out):
        major, angle, leg, z0 = self.geo
        V = App.Vector
        a = annular_tube(V(15, 15, z0), V(0, 0, 1), r_in, r_out, 20 - z0)
        b = annular_tube(self.legStart, self.legDir, r_in, r_out, 40 - (15 + major) if angle == 90.0 else leg)
        bend = math.radians(angle) * (ring_moment(r_out, major) - ring_moment(r_in, major))
        return a.Volume + b.Volume + bend - a.common(b).Volume

    def assertOneSolid(self, t, volume):
        self.assertEqual(t.State, ["Up-to-date"], t.getStatusString())
        s = t.Shape
        self.assertTrue(s.isValid())
        self.assertEqual(len(s.Solids), 1)
        self.assertAlmostEqual(s.Volume, volume, delta=2e-3)

    def assertBox(self, shape, *box):
        b = shape.optimalBoundingBox()  # BoundBox is loose on the B-spline caps
        for got, want in zip((b.XMin, b.XMax, b.YMin, b.YMax, b.ZMin, b.ZMax), box):
            self.assertAlmostEqual(got, want, delta=1e-4)

    def testFormulaGivesOnshapesVolume(self):
        self.bore(4.0)
        self.assertAlmostEqual(self.expected(3.25, 4.75), 1405.2049, delta=2e-3)  # TK1
        self.assertAlmostEqual(self.expected(3.25, 4.0), 636.8867, delta=2e-3)  # TK2
        self.assertAlmostEqual(self.expected(4.0, 4.75), 768.3182, delta=2e-3)  # TK3

    def testHornMidplaneIsTheSweptRing(self):
        t = self.thicken(self.bore(4.0), midplane=1.5)
        self.assertOneSolid(t, 1405.2049)  # Onshape TK1
        self.assertBox(t.Shape, 10.25, 40, 10.25, 19.75, 1.25, 20)
        # Onshape: 8 faces, 2 planes, 4 cylinders, 2 tori (the caps are planar B-splines here, as before)
        faces = t.Shape.Faces
        self.assertEqual(len(faces), 8)
        self.assertEqual(sum(1 for f in faces if f.findPlane() is not None), 2)
        self.assertEqual(sum(1 for f in faces if f.Surface.__class__.__name__ == "Cylinder"), 4)

    def testHornThinMidplane(self):
        t = self.thicken(self.bore(4.0), midplane=0.5)
        self.assertOneSolid(t, self.expected(3.75, 4.25))
        self.assertBox(t.Shape, 10.75, 40, 10.75, 19.25, 1.75, 20)

    def testHornTowardTheAxis(self):
        t = self.thicken(self.bore(4.0), t1=0.75)
        self.assertOneSolid(t, 636.8867)  # Onshape TK2
        self.assertBox(t.Shape, 11, 40, 11, 19, 2, 20)

    def testHornIntoTheMaterial(self):
        t = self.thicken(self.bore(4.0), t2=0.75)
        self.assertOneSolid(t, 768.3182)  # Onshape TK3
        self.assertBox(t.Shape, 10.25, 40, 10.25, 19.75, 1.25, 20)

    def testHornFlipIsTheOtherSide(self):
        t = self.thicken(self.bore(4.0), t1=0.75)
        t.Flip = True
        self.doc.recompute()
        self.assertOneSolid(t, 768.3182)

    def testHornAtSixtyDegrees(self):
        t = self.thicken(self.bore(4.0, angle=60.0, leg=5.0), midplane=1.5)
        self.assertOneSolid(t, self.expected(3.25, 4.75))

    def testRingPastTheAxisIsNotFolded(self):
        # major 4.5, 0.75 into the material: the outer ring (4.75) passes the axis. The whole-sheet offset
        # passed as valid though it folds over itself near the axis (764.2319, the union is 764.2100).
        t = self.thicken(self.bore(4.5), t2=0.75)
        self.assertOneSolid(t, self.expected(4.0, 4.75))
        self.assertBox(t.Shape, 10.25, 40, 10.25, 19.75, 1.25, 20)

    def testRingTorusIsUnchanged(self):
        t = self.thicken(self.bore(8.0), midplane=1.5)
        self.assertOneSolid(t, 1340.8206)  # Onshape TK4; pi (4.75^2 - 3.25^2) (6 + 4 pi + 17)

    def testSharpSheetWithABendAtItsAxisFails(self):
        srf = self.bore(4.0)
        a = self.doc.getObject("A")
        top = [k for k, f in enumerate(a.Shape.Faces) if abs(f.BoundBox.ZMin - 20) < 1e-6][0]
        srf.Base = [(a, srf.Base[0][1] + ("Face%d" % (top + 1),))]
        t = self.thicken(srf, midplane=1.5)
        self.assertIn("Invalid", t.State, "a sharp edge next to the bend must fail loudly")
        self.assertIn("sharp edge", t.getStatusString())

    def testUndoRedo(self):
        self.doc.UndoMode = 1
        t = self.thicken(self.bore(4.0), midplane=1.5)
        self.doc.openTransaction("thinner")
        t.Thickness = 0.5
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertOneSolid(t, self.expected(3.75, 4.25))
        self.doc.undo()
        self.doc.recompute()
        self.assertOneSolid(t, 1405.2049)
        self.doc.redo()
        self.doc.recompute()
        self.assertOneSolid(t, self.expected(3.75, 4.25))

    def testSurvivesSaveAndReopen(self):
        import os, tempfile

        self.thicken(self.bore(4.0), midplane=1.5)
        path = os.path.join(tempfile.mkdtemp(), "bend.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        t = self.doc.getObject("Thk")
        self.assertAlmostEqual(t.Shape.Volume, 1405.2049, delta=2e-3)
        t.touch()
        self.doc.recompute()
        self.assertOneSolid(t, 1405.2049)

    def testHornBoreFacesPickedDirectly(self):
        # review r1 T4: the bore's faces picked off the solid, no Offset surface between
        self.bore(4.0)
        a = self.doc.getObject("A")
        names = tuple("Face%d" % (k + 1) for k, f in enumerate(a.Shape.Faces) if f.Surface.__class__.__name__ != "Plane")
        t = S.make_thicken(self.doc.addObject("PartDesign::Body", "T"), [(a, names)], 0.75, 0.0, name="Thk")
        t.Midplane, t.Thickness = True, 1.5
        self.doc.recompute()
        self.assertOneSolid(t, 1405.2049)  # Onshape TK1

    # ops#1043: Onshape's bend skin is one face (TK1-TK4: 2 planes, 4 cylinders, 2 tori), wherever the
    # bore's circle starts (phase: the circle turned about its own axis, which moves its start vertex)

    def assertOnshapeFaces(self, shape):
        faces = shape.Faces
        self.assertEqual(len(faces), 8)
        self.assertEqual(sum(1 for f in faces if f.findPlane() is not None), 2)
        self.assertEqual(sum(1 for f in faces if f.Surface.__class__.__name__ == "Cylinder"), 4)
        self.assertEqual(sum(1 for f in faces if f.Surface.__class__.__name__ in ("Toroid", "SurfaceOfRevolution")), 2)

    def testHornSkinIsOneFaceWhereverTheCircleStarts(self):
        # the sheet's horn bend is two faces unless its circle starts where it touches the axis: joined. Every
        # eighth turn (ops#1244: at 315 macOS's fuse leaves an exact edge with a vertex tolerance of 6.5)
        for phase in range(0, 360, 45):
            with self.subTest(phase=phase):
                t = self.thicken(self.bore(4.0, phase=phase), midplane=1.5)
                self.assertOneSolid(t, 1405.2049)  # Onshape TK1
                self.assertBox(t.Shape, 10.25, 40, 10.25, 19.75, 1.25, 20)
                self.assertOnshapeFaces(t.Shape)

    def testHornOneSidedSkinIsOneFace(self):
        for kw, volume in (({"t1": 0.75}, 636.8867), ({"t2": 0.75}, 768.3182)):  # Onshape TK2, TK3
            with self.subTest(**kw):
                t = self.thicken(self.bore(4.0, phase=90), **kw)
                self.assertOneSolid(t, volume)
                self.assertEqual(len(t.Shape.Faces), 8)

    def testRingPastTheAxisSkinIsOneFace(self):
        # major 4.5: one bend face in the sheet; the ring's circles start where they cross the axis
        for phase in (0, 90, 180, 270):
            for kw, radii in (({"midplane": 1.5}, (3.25, 4.75)), ({"t2": 0.75}, (4.0, 4.75))):
                with self.subTest(phase=phase, **kw):
                    t = self.thicken(self.bore(4.5, phase=phase), **kw)
                    self.assertOneSolid(t, self.expected(*radii))
                    self.assertOnshapeFaces(t.Shape)

    def testFallbackKeepsTodaysHorn(self):
        # the horn whose circle starts at the axis: where OCC's fuse of the pieces with the circles started at
        # the axis finds no valid union (Windows; macOS's builds it, ops#1244), the pieces are built as before
        # ops#1043. That union, called directly, gives Onshape's body and faces on every host
        group, infos = self.sheetGroup(self.bore(4.0))
        old = S._per_face_union(group, infos, 0.75, 0.75, False)
        self.assertTrue(old.isValid())
        self.assertEqual(len(old.Solids), 1)
        self.assertAlmostEqual(old.Volume, 1405.2049, delta=2e-3)  # Onshape TK1
        self.assertOnshapeFaces(old)
        # and the fallback itself, forced: where the new union fails, its result is the old union's
        new = S._per_face_union

        def failing(group, infos, t1, t2, onshape_skin):
            if onshape_skin:
                raise S.SolidOpsError("forced")
            return new(group, infos, t1, t2, onshape_skin)

        before = S._per_face_fallbacks[0]
        S._per_face_union = failing
        try:
            got = S._thicken_per_face(group, infos, 0.75, 0.75)
        finally:
            S._per_face_union = new
        self.assertEqual(S._per_face_fallbacks[0], before + 1)
        self.assertAlmostEqual(got.Volume, old.Volume, delta=1e-6 * old.Volume)
        self.assertEqual(len(got.Faces), len(old.Faces))

    def sheetGroup(self, srf):
        self.doc.recompute()
        self.assertEqual(srf.State, ["Up-to-date"], srf.getStatusString())
        groups = S._components(srf.Shape.Faces)
        self.assertEqual(len(groups), 1)
        return groups[0], [S._revolved_circle(f) for f in groups[0]]

    def testUnionMatchesThePiecesBuiltAsBefore(self):
        # the backstop: the new pieces are the old ones' point set, so wherever the old union builds, the new
        # one has its volume; where it fails, the new one fails the same way (the fallback)
        for major in (4.0, 4.5):
            for phase in (0, 45, 180, 315):
                for t1, t2 in ((0.75, 0.75), (0.75, 0.0), (0.0, 0.75)):
                    with self.subTest(major=major, phase=phase, t1=t1, t2=t2):
                        group, infos = self.sheetGroup(self.bore(major, phase=phase))
                        self.assertSameAsBefore(group, infos, t1, t2, self.expected(4.0 - t1, 4.0 + t2))

    def assertSameAsBefore(self, group, infos, t1, t2, volume=None):
        """The union now and as before ops#1043 (no start at the axis, no joining): the same error, or one
        valid solid of the same volume with no more faces. Where the old union fails, the new one may
        instead build the rule's `volume` (ops#1223: refine makes the horn sheet's bend one face, with the
        apex as degenerated edges, at phase 180, where the old pieces' fuse is not one valid solid).
        Returns the two shapes (None where it failed)."""
        try:
            old, error = S._per_face_union(group, infos, t1, t2, False), None
        except S.SolidOpsError as e:
            old, error = None, str(e)
        if error is not None:
            try:
                new = S._thicken_per_face(group, infos, t1, t2)
            except S.SolidOpsError as e:
                self.assertEqual(str(e), error)
                return None, None
            self.assertIsNotNone(volume, "the old union failed (%s) where the new one builds" % error)
            self.assertTrue(new.isValid())
            self.assertEqual(len(new.Solids), 1)
            self.assertAlmostEqual(new.Volume, volume, delta=1e-6 * volume)
            return None, new
        new = S._thicken_per_face(group, infos, t1, t2)
        self.assertTrue(new.isValid())
        self.assertEqual(len(new.Solids), 1)
        self.assertAlmostEqual(new.Volume, old.Volume, delta=1e-9 * old.Volume)
        self.assertLessEqual(len(new.Faces), len(old.Faces))
        return old, new

    def horn(self):
        """The horn bend's surface and its whole range, from the sheet whose circle starts at the axis (one face)."""
        group, infos = self.sheetGroup(self.bore(4.0))
        bend = [f for f, i in zip(group, infos) if i is not None]
        self.assertEqual(len(bend), 1)
        return bend[0].Surface, bend[0].ParameterRange

    def bends(self, surf, *ranges):
        faces = [surf.toShape(*r) for r in ranges]
        sewn = Part.Compound(faces)
        sewn.sewShape(1e-7)
        faces = sewn.Faces
        return faces, [S._revolved_circle(f) for f in faces]

    def testJoinsOnlyBendsThatContinueEachOther(self):
        surf, (u0, u1, v0, v1) = self.horn()
        mid = 0.5 * (v0 + v1)
        # the two halves of the ring, sharing their meridian edge: one full bend
        faces, infos = self.bends(surf, (u0, u1, v0, mid), (u0, u1, mid, v1))
        self.assertTrue(all(i is not None for i in infos))
        got, joined = S._joined_bends(faces, infos, 0.75, 0.75)
        self.assertEqual(len(got), 1)
        self.assertTrue(joined[0]["full"])
        self.assertEqual(len(joined[0]["mids"]), 2)
        # apart on the same surface: no shared edge
        faces, infos = self.bends(surf, (u0, u1, v0, mid - 0.5), (u0, u1, mid + 0.5, v1))
        self.assertEqual(len(S._joined_bends(faces, infos, 0.75, 0.75)[0]), 2)
        # a different angle on the same surface: not one bend
        faces, infos = self.bends(surf, (u0, u1, v0, mid), (u0, 0.5 * (u0 + u1), mid, v1))
        self.assertEqual(len(S._joined_bends(faces, infos, 0.75, 0.75)[0]), 2)

    def testPartialBendKeepsItsArc(self):
        # a part of the horn's ring as the whole sheet: a partial bend keeps the sheet's own parametrisation,
        # so its outcome is today's (a lone bend across its axis is two solids meeting there: refused)
        surf, (u0, u1, v0, v1) = self.horn()
        for k in (0.25, 0.5, 0.75):
            with self.subTest(part=k):
                faces, infos = self.bends(surf, (u0, u1, v0, v0 + k * (v1 - v0)))
                self.assertFalse(infos[0]["full"])
                for t1, t2 in ((0.75, 0.75), (0.75, 0.0), (0.0, 0.75)):
                    old, new = self.assertSameAsBefore(faces, infos, t1, t2)
                    if new is not None:
                        self.assertEqual(len(new.Faces), len(old.Faces))

    def testRingJustShortOfTheAxis(self):
        # the outer ring within TOL of the axis (major 4.75 + TOL / 2, 0.75 into the material): no exception
        t = self.thicken(self.bore(4.75 + 0.5 * S.TOL, phase=90), t2=0.75)
        self.assertEqual(t.State, ["Up-to-date"], t.getStatusString())
        self.assertTrue(t.Shape.isValid())

    def testRingTorusAtAnotherStartIsUnchanged(self):
        t = self.thicken(self.bore(8.0, phase=90), midplane=1.5)
        self.assertOneSolid(t, 1340.8206)  # Onshape TK4
        self.assertOnshapeFaces(t.Shape)


class TestThickenPipe(unittest.TestCase):
    """The lateral faces of a solid pipe of radius 4 (normals away from the tube's axis): legs of
    `leg` along z down to the bend and out of it, a bend through `angle` about the line x = 0, z = 0
    (direction -y) at distance `major` from the tube's axis. Expected volumes as TestThickenBend: with
    legs, the union of the two annular tubes and the ring's near side revolved (the ring's part past the
    axis sweeps inside the first leg); a lone bend, both sides of the ring revolved apart."""

    def setUp(self):
        self.doc = App.newDocument("ThickenPipe")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def pipe(self, major, angle, leg, along=False):
        """along: the bend's profile disc faces along the motion, which gives OCC's torus the other frame."""
        V = App.Vector
        ax = V(0, -1, 0)
        self.geo = (major, angle, leg)
        self.c0 = V(-major, 0, 0)
        rot = App.Rotation(ax, angle)
        self.c1, self.d1 = rot.multVec(self.c0), rot.multVec(V(0, 0, -1))
        disc = lambda c, n: Part.Face(Part.Wire(Part.makeCircle(4.0, c, n)))
        sol = disc(self.c0, V(0, 0, -1 if along else 1)).revolve(V(0, 0, 0), ax, angle)
        if leg:
            sol = sol.fuse([disc(self.c0 + V(0, 0, leg), V(0, 0, -1)).extrude(V(0, 0, -leg)),
                            disc(self.c1, self.d1).extrude(self.d1 * leg)]).removeSplitter()
        self.assertTrue(sol.isValid())
        p = self.doc.addObject("Part::Feature", "P")
        p.Shape = Part.Shell([f for f in sol.Faces if f.Surface.__class__.__name__ != "Plane"])
        return p

    def thicken(self, sheet, t1=0.0, t2=0.0, midplane=None):
        t = S.make_thicken(self.doc.addObject("PartDesign::Body", "T"), [(sheet, "")], 0.75, 0.0, name="Thk")
        if midplane is not None:
            t.Midplane, t.Thickness = True, midplane
        else:
            t.Thickness1, t.Thickness2 = t1, t2
        self.doc.recompute()
        return t

    def expected(self, r_in, r_out):
        major, angle, leg = self.geo
        near = ring_moment(r_out, major) - ring_moment(r_in, major)
        if not leg:
            far = ring_moment_past(r_out, major) - ring_moment_past(r_in, major)
            return math.radians(angle) * (near + far)
        a = annular_tube(self.c0, App.Vector(0, 0, 1), r_in, r_out, leg)
        b = annular_tube(self.c1, self.d1, r_in, r_out, leg)
        return a.Volume + b.Volume + math.radians(angle) * near - a.common(b).Volume

    def assertOneSolid(self, t, volume):
        self.assertEqual(t.State, ["Up-to-date"], t.getStatusString())
        self.assertTrue(t.Shape.isValid())
        self.assertEqual(len(t.Shape.Solids), 1)
        self.assertAlmostEqual(t.Shape.Volume, volume, delta=2e-3)

    def assertRightOrLoud(self, t, volume):
        """Never a valid-looking wrong solid (decision 150: where a case can't be kept right, it stops)."""
        if "Invalid" in t.State:
            text = t.getStatusString()
            self.assertTrue("Thicken failed" in text or "time limit" in text, text)
            return
        self.assertOneSolid(t, volume)

    def testACollapsedFuseIsRefused(self):
        # review r1 T1: at 150 degrees with 5 mm legs (whose rings collide), a list fuse collapsed into one
        # valid solid of 66.64 for 349.71, and it passed. Now each try must hold points inside every piece.
        # (That case now ends at the geometry time limit, leaving a fuse running: it is not run here.)
        V = App.Vector
        a, b = Part.makeBox(10, 10, 10), Part.makeBox(10, 10, 10, V(10, 0, 0))
        res = S._fused([a, b], [V(5, 5, 5), V(15, 5, 5)])
        self.assertFalse(S._self_intersects(res, False))
        self.assertAlmostEqual(res.Volume, 2000.0, 6)
        with self.assertRaises(S.SolidOpsError):
            S._fused([a, b], [V(5, 5, 5), V(25, 5, 5)])  # a point the union misses: refused

    def testHornAtSeveralAngles(self):
        for angle in (90.0, 120.0, 135.0):
            for t1, t2 in ((0.75, 0.75), (0.75, 0.0), (0.0, 0.75)):
                with self.subTest(angle=angle, t1=t1, t2=t2):
                    t = self.thicken(self.pipe(4.0, angle, 5.0), t1=t1, t2=t2)
                    self.assertOneSolid(t, self.expected(4.0 - t2, 4.0 + t1))
                    App.closeDocument(self.doc.Name)
                    self.doc = App.newDocument("ThickenPipe")

    def testUTurnBendsAreRightOrLoud(self):
        # review r2: from about 165 degrees with legs, a fuse self-intersected yet passed isValid and the
        # probes (179 degrees outward: 457.6411 for 457.6189); BOPAlgo's check now refuses it.
        # ops#773: at 175 degrees a fuse step left a face of no width, on which the next fuse never
        # ended (past the 300 s limit, its worker abandoned); now that fuse refuses it at once
        abandoned = Part.kernelBudget()["abandonedTotal"]
        start = time.perf_counter()
        for angle, t1, t2 in ((179.0, 0.75, 0.0), (175.0, 0.75, 0.75), (165.0, 0.75, 0.0)):
            with self.subTest(angle=angle, t1=t1, t2=t2):
                t = self.thicken(self.pipe(4.0, angle, 5.0), t1=t1, t2=t2)
                self.assertRightOrLoud(t, self.expected(4.0 - t2, 4.0 + t1))
                if "Invalid" not in t.State:
                    self.assertFalse(S._self_intersects(t.Shape, False))
                App.closeDocument(self.doc.Name)
                self.doc = App.newDocument("ThickenPipe")
        self.assertEqual(Part.kernelBudget()["abandonedTotal"], abandoned)
        self.assertLess(time.perf_counter() - start, 120.0)

    def testLoneHornBendCrossingItsAxisIsNotCutShort(self):
        # review r1 T2: with no leg beside it, the ring's part past the axis was dropped (238.1069 for
        # 239.3432). At 90 degrees the two sides' sweeps meet only along the axis: two solids, so it fails.
        t = self.thicken(self.pipe(4.0, 90.0, 0.0), midplane=1.5)
        self.assertIn("Invalid", t.State)
        self.assertIn("not one valid solid", t.getStatusString())
        t = self.thicken(self.pipe(4.0, 180.0, 0.0), midplane=1.5)
        self.assertRightOrLoud(t, self.expected(3.25, 4.75))

    def testLoneHornBendTowardTheCentre(self):
        # the ring touches the axis at a point only: one solid, the ring revolved
        t = self.thicken(self.pipe(4.0, 90.0, 0.0), t2=0.75)
        self.assertOneSolid(t, self.expected(3.25, 4.0))

    def testBendWithReversedTorusFrame(self):
        # review r3 TK-R3-HAND: with the profile facing along the motion, the torus's Axis is the sweep's
        # reversed; the ring was revolved the mirrored way (loud at 90 degrees; from about 240 degrees a
        # valid wrong solid, 513.1220 for 564.5646 at 270). The bend's ring just touches its axis here.
        axes = []
        for angle in (90.0, 270.0):
            for along in (False, True):
                with self.subTest(angle=angle, along=along):
                    p = self.pipe(4.75, angle, 0.0, along)
                    axes.append(p.Shape.Faces[0].Surface.Axis.y)
                    t = self.thicken(p, t1=0.75)
                    self.assertOneSolid(t, self.expected(4.0, 4.75))
                    V = App.Vector
                    # the wall's middle, 9.125 from the bend's axis: inside at 45 degrees, outside past the bend
                    at = lambda a: App.Rotation(V(0, -1, 0), a).multVec(V(-9.125, 0, 0))
                    self.assertTrue(t.Shape.isInside(at(45.0), 1e-6, True))
                    self.assertFalse(t.Shape.isInside(at(angle + 45.0), 1e-6, True))
                    App.closeDocument(self.doc.Name)
                    self.doc = App.newDocument("ThickenPipe")
        self.assertTrue(min(axes) < 0 < max(axes), axes)  # both torus frames were met

    def testObliqueLoneBendTouchingItsAxis(self):
        # review r4 TK-R4-OBLIQUE: a lone bend whose ring touches its axis, turned 30 degrees about x and
        # moved, came out one valid solid of 654.0505 for 461.4811 (OCC's revolve about the oblique axis).
        # Each revolved piece must now hold its exact (Pappus) volume: right, or it stops.
        V = App.Vector
        pl = App.Placement(V(7, -3, 11), App.Rotation(V(1, 0, 0), 30))
        o, ax = V(4.75, 0, 0), V(0, 1, 0)
        at = lambda a: pl.multVec(o + App.Rotation(ax, a).multVec(V(-9.125, 0, 0)))  # the wall's middle
        for angle in (270.0, 200.0):
            for baked in (True, False):
                with self.subTest(angle=angle, baked=baked):
                    disc = Part.Face(Part.Wire(Part.makeCircle(4.0, V(0, 0, 0), V(0, 0, 1))))
                    sol = disc.revolve(o, ax, angle)
                    sheet = Part.Shell([f for f in sol.Faces if f.Surface.__class__.__name__ != "Plane"])
                    a = self.doc.addObject("Part::Feature", "A")
                    if baked:
                        sheet.transformShape(pl.toMatrix(), True)
                        a.Shape = sheet
                    else:
                        part = self.doc.addObject("App::Part", "Part")
                        part.Placement = pl
                        a.Shape = sheet
                        part.addObject(a)
                    t = self.thicken(a, t1=0.75)
                    volume = math.radians(angle) * math.pi * 4.75 * (4.75 ** 2 - 16)
                    self.assertRightOrLoud(t, volume)
                    if "Invalid" not in t.State:
                        self.assertTrue(t.Shape.isInside(at(0.5 * angle), 1e-6, True))
                        self.assertFalse(t.Shape.isInside(at(0.5 * (angle + 360.0)), 1e-6, True))
                    App.closeDocument(self.doc.Name)
                    self.doc = App.newDocument("ThickenPipe")

    def testSelfCheckThatCannotRunRefuses(self):
        # review r3 F-OPEN: a BOPAlgo check that aborts or gives no report must not pass the fuse
        class Stub:
            def __init__(self, text):
                self.text = text

            def check(self, _):
                if self.text is not None:
                    raise RuntimeError(self.text)

        head = "BOP check found the following errors:\n"
        self.assertFalse(S._self_intersects(Stub(None), False))
        self.assertTrue(S._self_intersects(Stub("Standard_Failure"), False))
        self.assertTrue(S._self_intersects(Stub(head), False))
        self.assertTrue(S._self_intersects(Stub(head + "Error in Face: BOPAlgo OperationAborted"), True))
        self.assertTrue(S._self_intersects(Stub(head + "Error in Solid: BOPAlgo CheckUnknown"), True))
        self.assertTrue(S._self_intersects(Stub(head + "Error in Face: BOPAlgo SelfIntersect"), True))
        self.assertTrue(S._self_intersects(Stub(head + "Error in Edge: BOPAlgo SelfIntersect"), False))
        self.assertFalse(S._self_intersects(Stub(head + "Error in Edge: BOPAlgo SelfIntersect"), True))
        self.assertFalse(S._self_intersects(Stub(head + "Error in Edge: BOPAlgo_InvalidCurveOnSurface"), False))

    def testHornTorusWithItsSeamAwayFromTheAxis(self):
        # review r1 T3: the face's middle (in v) is the horn's apex, where it has no normal
        V = App.Vector
        c = Part.Circle(V(4, 0, 0), V(0, -1, 0), 4.0)
        c.XAxis = V(1, 0, 0)  # the seam at the point farthest from the axis
        surf = c.toShape().revolve(V(0, 0, 0), V(0, 0, 1), 360).Faces[0].Surface
        f = self.doc.addObject("Part::Feature", "F")
        f.Shape = surf.toShape(0, math.pi / 2, 0, 2 * math.pi)
        self.geo = (4.0, 90.0, 0.0)
        face = f.Shape.Faces[0]
        p = face.valueAt(math.pi / 4, 0.0)  # the seam, farthest from the axis
        outward = face.normalAt(math.pi / 4, 0.0).dot(p - V(4 * math.cos(math.pi / 4), 4 * math.sin(math.pi / 4), 0)) > 0
        t = self.thicken(f, t1=0.0 if outward else 0.75, t2=0.75 if outward else 0.0)  # toward the ring's centre
        self.assertOneSolid(t, self.expected(3.25, 4.0))


class TestThickenObliqueLeg(unittest.TestCase):
    """A straight leg of a bent bore that ends obliquely (#90, ops#640), beside a horn bend, so that
    Thicken builds the sheet face by face. The leg's piece is a cylinder face thickened alone. Its exact
    volume (Steiner): the layer at signed distance s from the face (s > 0 away from the axis) has the face's
    area times (R + s) / R, so a piece from s = a to s = b holds area (b - a) (1 + (a + b) / (2 R)).

    On the replica (#90), OCC's offset of such a leg (a full turn whose free end is two edges meeting at a
    degree-1 B-spline seam) built twisted caps along the end: a valid-looking 763.83 for 279.17, then
    "folds over itself". Here the guard is tested with a wrong offset put in OCC's place and the direct
    construction for exactness on designed oblique legs; TestThickenSeamLeg builds that seam itself."""

    R = 4.0

    def setUp(self):
        self.doc = App.newDocument("ThickenOblique")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def bore(self, tilt, ridge=True):
        """The bore of TestThickenBend at major 4 (a horn bend), its leg leaving through a wall at x = 40
        made of two planes meeting along the line through the leg's axis (y direction): each turned by
        `tilt` degrees from x = 40, the lower one the other way round when ridge (a "<" wall), else one
        tilted plane. The circles' x axes are fixed so the faces' seams are reproducible."""
        V = App.Vector
        R, major = self.R, 4.0
        z0 = 6.0 + major
        ap, ad = V(15 + major, 0, z0), V(0, -1, 0)
        rot = App.Rotation(ad, 90.0)
        ls = ap + rot.multVec(V(15, 15, z0) - ap)
        ld = rot.multVec(V(0, 0, -1))
        self.leg = (ls, ld)

        def disc(c, n, x):
            ci = Part.Circle(c, n, R)
            ci.XAxis = x
            return Part.Face(Part.Wire(ci.toShape()))

        cut = [disc(V(15, 15, 20), V(0, 0, 1), V(1, 0, 0)).extrude(V(0, 0, z0 - 20)),
               disc(V(15, 15, z0), V(0, 0, 1), V(0, -1, 0)).revolve(ap, ad, 90.0),
               disc(ls, ld, V(0, -1, 0)).extrude(ld * 40)]
        zc, h = ls.z, 30.0
        dx = h * math.tan(math.radians(tilt))
        pts = [V(40, -1, zc), V(40 + dx, -1, zc + h), V(100, -1, zc + h), V(100, -1, zc - h),
               V(40 + (dx if ridge else -dx), -1, zc - h), V(40, -1, zc)]
        self.wedge = Part.Face(Part.makePolygon(pts)).extrude(V(0, 32, 0))
        a = self.doc.addObject("Part::Feature", "A")
        a.Shape = Part.makeBox(80, 30, 20).cut(self.wedge).cut(cut)
        names = tuple("Face%d" % (k + 1) for k, f in enumerate(a.Shape.Faces) if f.Surface.__class__.__name__ != "Plane")
        self.assertEqual(len(names), 4)  # the two legs, and the bend split in two by these seams
        return a, names

    def legFace(self, a, names):
        legs = [a.Shape.getElement(n) for n in names
                if a.Shape.getElement(n).Surface.__class__.__name__ == "Cylinder"
                and any(e.Curve.__class__.__name__ == "Ellipse" for e in a.Shape.getElement(n).Edges)]
        self.assertEqual(len(legs), 1)
        return legs[0]

    def steiner(self, face, t1, t2):
        """The exact volume of the face's piece; a bore's faces point toward the axis, so t1 goes inward."""
        a, b = -t1, t2
        return face.Area * (b - a) * (1.0 + (a + b) / (2.0 * self.R))

    def testDirectPieceIsExact(self):
        for tilt, ridge in ((20.0, True), (3.6, True), (20.0, False)):
            leg = self.legFace(*self.bore(tilt, ridge))
            for t1, t2 in ((0.75, 0.75), (0.75, 0.0), (0.0, 0.75), (1.5, 0.25)):
                with self.subTest(tilt=tilt, ridge=ridge, t1=t1, t2=t2):
                    _, out = S._cylinder_piece_volume(leg, t1, t2)
                    self.assertEqual(out, -1.0)  # a bore's face points toward its axis
                    p = S._ruled_cylinder_piece(leg, t1, t2, out)
                    self.assertTrue(p.isValid())
                    self.assertEqual(len(p.Solids), 1)
                    # The built piece's ruled B-spline caps (edge tolerances to 6e-7) sit off the ideal one:
                    # toNurbs().Volume reads up to 8.4e-7 above Steiner, the readout 1.02e-6 (ops#1265: its
                    # value is the same to 1e-12 moved and turned, toNurbs' scatters by 7e-9)
                    self.assertAlmostEqual(p.Volume, self.steiner(leg, t1, t2), delta=2e-6)
                    # each cap is ruled along the face's normals: the end edge's points moved radially
                    for e in leg.Edges:
                        if e.Curve.__class__.__name__ != "Ellipse":
                            continue
                        q = e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))
                        foot = self.leg[0] + self.leg[1] * (q - self.leg[0]).dot(self.leg[1])
                        mid = foot + (q - foot) * ((self.R + 0.5 * (t2 - t1)) / self.R)
                        self.assertLess(p.distToShape(Part.Vertex(mid))[0], 1e-6)

    def testAWrongOffsetIsRebuilt(self):
        leg = self.legFace(*self.bore(20.0))
        real = S._offset_piece
        try:
            # OCC's twisted caps on the replica: one valid solid of the wrong volume; then one that throws
            for wrong in (lambda f, t1, t2: Part.makeBox(5, 5, 5), lambda f, t1, t2: Part.Shape().makeOffsetShape(1, 1)):
                with self.subTest(wrong=wrong):
                    S._offset_piece = wrong
                    p = S._leg_piece(leg, 0.75, 0.75)
                    self.assertTrue(p.isValid())
                    self.assertAlmostEqual(p.Volume, self.steiner(leg, 0.75, 0.75), delta=1e-6)
        finally:
            S._offset_piece = real

    def testARightOffsetIsKept(self):
        leg = self.legFace(*self.bore(20.0))
        p = S._leg_piece(leg, 0.75, 0.75)
        self.assertAlmostEqual(p.Volume, self.steiner(leg, 0.75, 0.75), delta=1e-6)
        self.assertEqual(len(p.Faces), len(S._offset_piece(leg, 0.75, 0.75).Faces))

    def testAWrongPieceThatCantBeRebuiltFails(self):
        leg = self.legFace(*self.bore(20.0))
        real, direct = S._offset_piece, S._ruled_cylinder_piece
        try:
            S._offset_piece = lambda f, t1, t2: Part.makeBox(5, 5, 5)
            S._ruled_cylinder_piece = lambda f, t1, t2, out: Part.makeBox(6, 6, 6)
            with self.assertRaises(S.SolidOpsError):
                S._leg_piece(leg, 0.75, 0.75)
        finally:
            S._offset_piece, S._ruled_cylinder_piece = real, direct

    def testHornBendWithAVShapedLegEnd(self):
        # the sheet thickened face by face (the bend's ring reaches its axis). Expected: the two annular
        # tubes (the leg's cut by the "<" wall) and the bend's near side revolved (TestThickenBend), less
        # the tubes' overlap; the leg's end caps follow its normals, not the wall's planes, which takes
        # 8/3 t^3 tan(tilt) off the cut tube (each ruling keeps the end's x; integrated over both halves)
        tilt, t = 3.6, 0.75
        a, names = self.bore(tilt)
        th = S.make_thicken(self.doc.addObject("PartDesign::Body", "T"), [(a, names)], 0.75, 0.0, name="Thk")
        th.Midplane, th.Thickness = True, 2 * t
        self.doc.recompute()
        self.assertEqual(th.State, ["Up-to-date"], th.getStatusString())
        V = App.Vector
        ls, ld = self.leg
        z0 = 10.0
        A = annular_tube(V(15, 15, z0), V(0, 0, 1), self.R - t, self.R + t, 20 - z0)
        B = annular_tube(ls, ld, self.R - t, self.R + t, 60).cut(self.wedge)
        bend = math.radians(90) * (ring_moment(self.R + t, 4.0) - ring_moment(self.R - t, 4.0))
        want = A.Volume + B.Volume + bend - A.common(B).Volume - 8.0 / 3.0 * t ** 3 * math.tan(math.radians(tilt))
        s = th.Shape
        self.assertTrue(s.isValid())
        self.assertEqual(len(s.Solids), 1)
        self.assertAlmostEqual(s.Volume, want, delta=2e-3)


class TestThickenSeamLeg(unittest.TestCase):
    """A bore's straight leg cut as two half cylinders, so that removeSplitter leaves one full-turn face
    whose seam is a degree-1 B-spline, ending in an oblique plane (ops#640 remote brief 2). OCC's offset of
    that face comes out invalid, alone (the whole-sheet path) and beside a horn bend (face by face).
    Box 60 x 40 x 30, its +x end cut by a vertical plane through (50, 20, 8) turned `tilt` degrees about z.
    Bore r 4: down from (20, 20, 30), a 90 degree bend about a -y line `major` from the bore's axis, a leg
    along +x at z = 8 out through that plane (major None: a straight bore along x from x = 0).

    Expected: the ring swept along the sheet; a plane end cut leaves the volume at the ring's area times the
    axis length (the end is ruled along the sheet's normals: x max = 50 + r tan(tilt)), a bend adds the
    ring's area times the arc of its centroid (Pappus). The bore's faces point toward its axis: t1 goes
    inward. Onshape (oracle 16, TK5-TK6) builds the horn bend thickened 0.75 inward: V 858.957221, tight box
    16, 16, 4 .. 52.3094, 24, 30; it fails the same bend at midplane 1.5, which stays loud here."""

    def setUp(self):
        self.doc = App.newDocument("ThickenSeamLeg")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def sheet(self, major, tilt=30.0, halves=True):
        V = App.Vector
        box = Part.makeBox(60, 40, 30)
        h = Part.makeBox(200, 200, 200, V(0, -100, -100))
        h.Placement = App.Placement(V(50, 20, 8), App.Rotation(V(0, 0, 1), tilt))
        s, x0 = box.cut(h), -5.0
        if major is not None:
            disc = Part.Face(Part.Wire(Part.makeCircle(4.0, V(20, 20, 8 + major), V(0, 0, 1))))
            top = Part.Face(Part.Wire(Part.makeCircle(4.0, V(20, 20, 30), V(0, 0, 1))))
            s = s.cut(top.extrude(V(0, 0, major - 22))).cut(disc.revolve(V(20 + major, 0, 8 + major), V(0, -1, 0), 90))
            x0 = 20 + major
        c = Part.makeCylinder(4.0, 80, V(x0, 20, 8), V(1, 0, 0))
        hb = Part.makeBox(100, 20, 20, V(-10, 20, -2))
        for t in ([c.common(hb), c.cut(hb)] if halves else [c]):
            s = s.cut(t)
        a = self.doc.addObject("Part::Feature", "A")
        a.Shape = s.removeSplitter()
        bore = tuple("Face%d" % (k + 1) for k, f in enumerate(a.Shape.Faces) if f.Surface.__class__.__name__ != "Plane")
        srf = S.make_offset_surface(self.doc.addObject("PartDesign::Body", "S"), [(a, bore)], 0.0, False, name="Srf")
        self.doc.recompute()
        leg = [f for f in srf.Shape.Faces if f.Surface.__class__.__name__ == "Cylinder" and abs(f.Surface.Axis.x) > 0.99]
        self.assertEqual(len(leg), 1)
        if halves:  # the seam the brief describes
            self.assertIn("BSplineCurve", [e.Curve.__class__.__name__ for e in leg[0].Edges])
        return srf, leg[0]

    def thicken(self, srf, t1, t2, midplane=False):
        th = S.make_thicken(self.doc.addObject("PartDesign::Body", "T"), [(srf, "")], t1, t2, "Union", name="Thk")
        if midplane:
            th.Midplane, th.Thickness = True, t1 + t2
        self.doc.recompute()
        self.assertEqual(th.State, ["Up-to-date"], th.getStatusString())
        s = th.Shape
        self.assertTrue(s.isValid())
        self.assertEqual(len(s.Solids), 1)
        self.assertExactEdges(s)
        return s

    def assertExactEdges(self, s):
        # every edge valid and the box computable on an untessellated copy (remote brief 3: an edge whose range
        # lies outside its curve breaks a later feature's result check, Geom_BSplineCurve::Segment)
        self.assertEqual([k + 1 for k, e in enumerate(s.Edges) if not e.isValid()], [])
        self.assertTrue(s.copy().BoundBox.isValid())

    def testLegPieceEdgesAreExact(self):
        # the leg's own piece, rebuilt where OCC's offset is wrong (_ruled_cylinder_piece), on brief 2's oblique leg
        for t1, t2 in ((0.75, 0.0), (0.0, 0.75), (0.75, 0.75)):
            with self.subTest(t1=t1, t2=t2):
                _, leg = self.sheet(None)
                p = S._leg_piece(leg, t1, t2)
                self.assertTrue(p.isValid())
                self.assertExactEdges(p)

    def assertBox(self, s, lo, hi):
        b = s.optimalBoundingBox(False, False)
        for got, want in zip((b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax), lo + hi):
            self.assertAlmostEqual(got, want, delta=1e-3)

    def testOffsetOfTheSeamLegIsInvalid(self):
        # the trigger, kept visible: if OCC ever builds this offset right, the guards below are moot
        _, leg = self.sheet(None)
        p = S._offset_piece(leg, 0.75, 0.75)
        self.assertFalse(p.isValid())

    def testHornBendInwardIsOnshapes(self):
        srf, _ = self.sheet(4.0)
        s = self.thicken(srf, 0.75, 0.0)
        self.assertAlmostEqual(s.Volume, 858.957221, delta=1e-3)  # = pi (4^2 - 3.25^2) (18 + 26 + 2 pi)
        self.assertBox(s, (16, 16, 4), (50 + 4 * math.tan(math.radians(30)), 24, 30))

    def testHornBendInwardCutsAsASolid(self):
        # a later feature's boolean on the thick tube works (ops#640, rb 93: the top ring cap rebuilt on a plane
        # kept its seam edge, a slit there, and every boolean on the solid came back empty). The half space
        # x > 45 takes the leg's end: the rulings keep x, so that part is the ring times 5 whatever the tilt
        srf, _ = self.sheet(4.0)
        s = self.thicken(srf, 0.75, 0.0)
        for f in s.Faces:
            if isinstance(f.Surface, Part.Plane):
                self.assertEqual([k for k, e in enumerate(f.Edges) if e.isSeam(f)], [])
        half = Part.makeBox(100, 100, 100, App.Vector(45, -30, -30))
        cut, common = s.cut(half), s.common(half)
        self.assertEqual((len(cut.Solids), len(common.Solids)), (1, 1))
        self.assertAlmostEqual(common.Volume, 5 * math.pi * (16 - 3.25 ** 2), delta=1e-4)
        self.assertAlmostEqual(cut.Volume + common.Volume, s.Volume, delta=1e-4)
        # the refined cut keeps its volume (on the leg's C0 NURBS radius faces a refine merged faces wrongly)
        self.assertAlmostEqual(cut.removeSplitter().Volume, cut.Volume, delta=1e-6)

    def testLegPieceRadiusFacesAreCylinders(self):
        # the rebuilt leg piece's faces at the two radii are exact cylinders, coaxial with the leg
        _, leg = self.sheet(None)
        for t1, t2 in ((0.75, 0.0), (0.0, 0.75), (0.75, 0.75)):
            with self.subTest(t1=t1, t2=t2):
                p = S._ruled_cylinder_piece(leg, t1, t2, S._cylinder_piece_volume(leg, t1, t2)[1])
                radii = sorted(round(f.Surface.Radius, 9) for f in p.Faces if isinstance(f.Surface, Part.Cylinder))
                self.assertEqual(radii, [4.0 - t1, 4.0 + t2])  # the bore's normal points to its axis: t1 inward
                exact = S._cylinder_piece_volume(leg, t1, t2)[0]
                self.assertAlmostEqual(p.Volume, exact, delta=1e-6 * exact)  # _leg_piece's own bound

    def testStraightBore(self):
        for tilt, t1, t2, mid, ring in ((30.0, 0.75, 0.75, True, 12 * math.pi),
                                        (10.0, 0.0, 1.5, False, math.pi * (5.5 ** 2 - 16))):
            with self.subTest(tilt=tilt, t1=t1, t2=t2):
                srf, _ = self.sheet(None, tilt)
                s = self.thicken(srf, t1, t2, mid)
                self.assertAlmostEqual(s.Volume, ring * 50, delta=1e-3)
                r = 4 + t2
                self.assertBox(s, (0, 20 - r, 8 - r), (50 + 4 * math.tan(math.radians(tilt)), 20 + r, 8 + r))  # rulings keep x

    def obliqueCaps(self, s):
        # the faces at the oblique end: every point of the cap lies in x 50 +- 4 tan(tilt) + the thickness' share,
        # every lateral reaches back past x 45
        return [f for f in s.Faces if f.BoundBox.XMin > 45.0]

    def testObliqueEndIsOneCap(self):
        # ops#1223 K (FM Case Vial Well #90): the leg's oblique end is two ellipse arcs meeting at the seam, and the
        # rebuilt piece ruled one cap per arc: two cap faces where Onshape has one. Straight bore (whole sheet path:
        # 2 laterals and 2 caps) and the horn bend (face by face)
        for major, t1, t2, mid, faces in ((None, 0.75, 0.75, True, 4), (None, 0.0, 1.5, False, 4), (4.0, 0.75, 0.0, False, None)):
            with self.subTest(major=major, t1=t1, t2=t2):
                srf, leg = self.sheet(major)
                self.assertEqual(len([e for e in leg.Edges if not e.isSeam(leg) and e.BoundBox.XMin > 45.0]), 2)
                s = self.thicken(srf, t1, t2, mid)
                self.assertEqual(len(self.obliqueCaps(s)), 1)
                if faces:
                    self.assertEqual(len(s.Faces), faces)
        p = S._ruled_cylinder_piece(leg, 0.75, 0.0, S._cylinder_piece_volume(leg, 0.75, 0.0)[1])
        self.assertEqual(len(self.obliqueCaps(p)), 1)
        exact = S._cylinder_piece_volume(leg, 0.75, 0.0)[0]
        self.assertAlmostEqual(p.Volume, exact, delta=1e-6 * exact)  # the rulings are still the face's normals

    def testRingBendInward(self):
        # the face-by-face fuse here comes closest to the pieces' sum check (review r6: 9.4e-7 relative)
        srf, _ = self.sheet(8.0)
        s = self.thicken(srf, 0.75, 0.0)
        self.assertAlmostEqual(s.Volume, math.pi * (16 - 3.25 ** 2) * (14 + 22 + 4 * math.pi), delta=1e-3)
        self.assertBox(s, (16, 16, 4), (50 + 4 * math.tan(math.radians(30)), 24, 30))

    def testRingBendMidplane(self):
        # the whole-sheet path (the ring stays off its axis): legs 14 and 22, the bend's centroid arc 4 pi
        srf, _ = self.sheet(8.0)
        s = self.thicken(srf, 0.75, 0.75, True)
        self.assertAlmostEqual(s.Volume, 12 * math.pi * (14 + 22 + 4 * math.pi), delta=1e-3)
        self.assertBox(s, (15.25, 15.25, 3.25), (50 + 4 * math.tan(math.radians(30)), 24.75, 30))



class TestThickenLegEnd(unittest.TestCase):
    """A bore of radius r = 4 bent through a about an axis at distance R (the bend radius) from its
    centre, then a straight leg of length L ending inside the part, thickened away from the bore's
    axis (ops#1223, notes/otw-ridge-clip-1223.md). Where the bend's ring reaches its axis the sheet is
    thickened face by face, and the two tubes' outer walls meet at a mitre; a leg shorter than the
    mitre leaves the first tube's wall past the leg's end plane P (a lip t_out sin(a) - L deep).

    Onshape (RB186, RB202-RB204): with d = r + t_out - R, it builds iff L >= d tan(a / 2), flush with
    P (nothing past it); else THICKEN_FAILED. A bend radius above the bore's at exactly 90 degrees
    refuses at every L tried. The volumes below are Onshape's."""

    def bore(self, angle, leg, major=4.0):
        """The bore's faces (TestThickenBend's bore, its leg `leg` long), and the leg's end: (point, direction)."""
        box, end = self.block(angle, leg, major)
        return [f for f in box.Faces if f.Surface.__class__.__name__ != "Plane"], end

    def block(self, angle, leg, major=4.0, half=False, window=None, slant=None, across=False):
        """The box the bore is cut from, and the leg's end: (point, direction). With half, the bore is cut
        only at y <= 15 (the half below the bend's own plane): a channel. With window (a, b), a hole 2 wide
        through the leg's wall on its +y side, a to b from the bend (with across, on the side toward the bend's
        axis, across the leg's inner line). With slant s, the leg ends on a plane
        through its end point tilted toward the bend's axis by s: its inner line (the wall on the axis side,
        where the walls meet at the mitre) shorter by 4 s, its outer line longer by 4 s."""
        V = App.Vector
        z0 = 10.0  # the oracle's model (work/orc1223r/s.fs): the bend's axis at z 10 for every R
        ap, ad = V(15 + major, 0, z0), V(0, -1, 0)
        rot = App.Rotation(ad, angle)
        start = ap + rot.multVec(V(15, 15, z0) - ap)
        direction = rot.multVec(V(0, 0, -1))

        def disc(c, n):
            return Part.Face(Part.Wire(Part.makeCircle(4.0, c, n)))

        cut = [disc(V(15, 15, 20), V(0, 0, 1)).extrude(V(0, 0, z0 - 20)),
               disc(V(15, 15, z0), V(0, 0, 1)).revolve(ap, ad, angle)]
        if leg > 0:
            cut.append(disc(start, direction).extrude(direction * (leg if slant is None else leg + 4.0 * slant + 1.0)))
        inner = ap - start
        inner = inner - direction * inner.dot(direction)
        inner.normalize()
        if slant is not None:
            toward = V(15 + major, 15, z0) - start  # to the bend's axis, normal to the leg
            toward = toward - direction * toward.dot(direction)
            toward.normalize()
            n = direction + toward * slant
            n.normalize()
            place = App.Placement(start + direction * leg, App.Rotation(V(0, 0, 1), n))
            below = Part.makeBox(400, 400, 400, V(-200, -200, -400)).transformGeometry(place.toMatrix())
            cut = [cut[0].fuse(cut[1:]).common(below)]
        if window is not None:
            a, b = window
            side = V(0, 1, 0)
            if across:
                side = V(15 + major, 15, z0) - start
                side = side - direction * side.dot(direction)
                side.normalize()
                inner = direction.cross(side)
            m = App.Matrix(inner.x, side.x, direction.x, 0, inner.y, side.y, direction.y, 0,
                           inner.z, side.z, direction.z, 0)
            hole = Part.makeBox(2.0, 4.0, b - a).transformGeometry(m)
            hole.translate(start + direction * a - inner + side * 2.0)
            cut.append(hole)
        if half:
            cut = [cut[0].fuse(cut[1:]).common(Part.makeBox(100, 15, 100, V(-30, 0, -30)))]
        box = Part.makeBox(40, 30, 20).cut(cut).removeSplitter()
        return box, (start + direction * leg, direction)

    def past(self, tool, end):
        """The tool's volume beyond the plane through end[0] normal to end[1]."""
        point, direction = end
        place = App.Placement(point, App.Rotation(App.Vector(0, 0, 1), direction))
        half = Part.makeBox(400, 400, 400, App.Vector(-200, -200, 0)).transformGeometry(place.toMatrix())
        return tool.common(half).Volume

    def assertBuilds(self, angle, leg, volume, faces=8, major=4.0, t1=0.0, t2=0.75):
        fs, end = self.bore(angle, leg, major)
        tool = S.thicken_tool(fs, t1, t2)
        what = "a %g L %g R %g" % (angle, leg, major)
        self.assertTrue(tool.isValid(), what)
        self.assertEqual(len(tool.Solids), 1, what)
        self.assertEqual(len(tool.Faces), faces, what)
        self.assertAlmostEqual(tool.Volume, volume, delta=1e-4, msg=what)
        self.assertLess(self.past(tool, end), 1e-6, what)
        return tool

    def topology(self, tool):
        return len(tool.Faces), len(tool.Edges), len(tool.Vertexes)

    def assertRefused(self, angle, leg, major=4.0, t1=0.0, t2=0.75):
        fs, _ = self.bore(angle, leg, major)
        with self.assertRaises(S.SolidOpsError, msg="a %g L %g R %g" % (angle, leg, major)) as caught:
            S.thicken_tool(fs, t1, t2)
        self.assertIn("tube", str(caught.exception))

    def testLipCutFlushWhereOnshapeBuilds(self):
        # lip depth 0.0303 to 0.1803 (45/0.5 to 45/0.35), 0.1495, 0.125, 0.1244
        # Onshape's topology is the same with and without a lip cut (RB186: 8 9 3 at 45/0.5 and 45/1): the cut
        # face and the end cap are one face, the end's circles are not split, so the same counts as the same
        # bend with a leg past the mitre (L 1, nothing to cut)
        for angle, leg, volume in ((45, 0.5, 281.210774), (45, 0.4, 279.149104), (45, 0.35, 278.118268),
                                   (60, 0.5, 302.749787), (30, 0.25, 254.491025), (75, 0.6, 326.30822)):
            tool = self.assertBuilds(angle, leg, volume)
            fs, _ = self.bore(angle, 1.0)
            self.assertEqual(self.topology(tool), self.topology(S.thicken_tool(fs, 0.0, 0.75)), (angle, leg))

    def channel(self, angle, leg):
        """The bore's faces cut by the bend's own plane (y 15, through the bore's centre line), the half at y <= 15
        kept: a channel. Its free side lines run from the bend to the leg's end. The plane is a plane of symmetry
        of the bore and its thickening, so the channel's part is exactly half the bore's."""
        box, end = self.block(angle, leg, half=True)
        return [f for f in box.Faces if f.Surface.__class__.__name__ != "Plane"], end

    def testChannelLegBuilds(self):
        # review pr1223otw-r1 R1: the leg's length was taken over every free edge of the tube, a channel's side
        # lines (from the bend, at 0) included, so every channel whose ring reaches its axis was refused
        for angle, leg in ((45, 1.0), (45, 5.0), (45, 20.0), (90, 1.0), (90, 5.0), (30, 3.0)):
            what = "a %g L %g" % (angle, leg)
            fs, end = self.channel(angle, leg)
            tool = S.thicken_tool(fs, 0.0, 0.75)
            full, _ = self.bore(angle, leg)
            self.assertTrue(tool.isValid(), what)
            self.assertEqual(len(tool.Solids), 1, what)
            self.assertAlmostEqual(tool.Volume, S.thicken_tool(full, 0.0, 0.75).Volume / 2.0, delta=1e-4, msg=what)
            self.assertLess(self.past(tool, end), 1e-6, what)

    def testChannelLegWithALipRefused(self):
        # a channel's leg short of the other wall's reach: the clip is made only on a whole end circle, so this
        # refuses (loud) where integration leaves the lip (no row for a channel)
        fs, _ = self.channel(45, 0.5)
        with self.assertRaises(S.SolidOpsError) as caught:
            S.thicken_tool(fs, 0.0, 0.75)
        self.assertIn("not a plain end", str(caught.exception))

    def testWindowedLegBuilds(self):
        # review pr1223otw-r2 R4: a window's arcs in the leg's wall lie in planes normal to the leg nearer than its
        # end; taken as the end, they refused a leg 5 long that builds with nothing past its end (integration's
        # volumes, the same part)
        for angle, major, window, volume in ((45, 4.0, (0.1, 1.0), 373.605220), (45, 4.0, (0.4, 1.0), 373.732126),
                                             (90, 4.0, (0.3, 1.0), 438.155152), (90, 4.5, (1.0, 1.5), 454.723563)):
            what = "a %g R %g window %s" % (angle, major, window)
            box, end = self.block(angle, 5.0, major, window=window)
            tool = S.thicken_tool([f for f in box.Faces if f.Surface.__class__.__name__ != "Plane"], 0.0, 0.75)
            self.assertTrue(tool.isValid(), what)
            self.assertEqual(len(tool.Solids), 1, what)
            self.assertAlmostEqual(tool.Volume, volume, delta=1e-4, msg=what)
            self.assertLess(self.past(tool, end), 1e-6, what)

    def testWindowAcrossTheInnerLineBuilds(self):
        # review pr1223otw-r4 T1: a window across the leg's inner line (the wall on the bend's axis side) is no end:
        # the length is the farthest wall on that line; it builds with nothing past the leg's end
        for angle, leg, window in ((45, 1.0, (0.1, 0.25)), (45, 1.0, (0.35, 0.45)), (90, 2.0, (0.1, 0.25))):
            what = "a %g L %g window %s" % (angle, leg, window)
            box, end = self.block(angle, leg, window=window, across=True)
            tool = S.thicken_tool([f for f in box.Faces if f.Surface.__class__.__name__ != "Plane"], 0.0, 0.75)
            self.assertTrue(tool.isValid(), what)
            self.assertEqual(len(tool.Solids), 1, what)
            self.assertLess(self.past(tool, end), 1e-6, what)

    def testClipNeedsAnUnbrokenInnerLine(self):
        # review pr1223otw-r5: leg 0.45 at 45 degrees (past the mitre 0.31, short of the wall's reach 0.53: a clip is
        # due) with a window 0.3..0.43 across its inner line: the clip left plane slivers at the window's edge
        # that took the end cap's references; refused (no row; integration can't build the leg)
        box, _ = self.block(45, 0.45, window=(0.3, 0.43), across=True)
        with self.assertRaises(S.SolidOpsError) as caught:
            S.thicken_tool([f for f in box.Faces if f.Surface.__class__.__name__ != "Plane"], 0.0, 0.75)
        self.assertIn("not a plain end", str(caught.exception))

    def testSlantedEndIsJudgedOnItsInnerLine(self):
        # review pr1223otw-r2 R5 and r3: a leg ending on a slanted plane is judged on its inner line, where the
        # walls meet: leg 0.6 at slant 0.1 has its inner line 0.2 long, short of the mitre 0.31 at 45 degrees:
        # refused (no row; integration leaves the other tube's wall past the end in silence). At slant -0.1 the
        # inner line is 1.0, past the wall's reach 0.53: nothing to cut, it builds (its outer line 0.2 long)
        box, _ = self.block(45, 0.6, slant=0.1)
        with self.assertRaises(S.SolidOpsError) as caught:
            S.thicken_tool([f for f in box.Faces if f.Surface.__class__.__name__ != "Plane"], 0.0, 0.75)
        self.assertIn("mitre", str(caught.exception))
        box, _ = self.block(45, 0.6, slant=-0.1)
        tool = S.thicken_tool([f for f in box.Faces if f.Surface.__class__.__name__ != "Plane"], 0.0, 0.75)
        self.assertTrue(tool.isValid())
        self.assertEqual(len(tool.Solids), 1)

    def testWindowInASlantedLegBuilds(self):
        # review pr1223otw-r3: leg 1.0 at slant 0.1 (inner line 0.6, past the wall's reach 0.53: no lip) with a
        # window 0.1..0.25 in its +y wall: the window's arcs are not the leg's end; it builds as integration does
        for window in (None, (0.1, 0.25)):
            box, _ = self.block(45, 1.0, slant=0.1, window=window)
            tool = S.thicken_tool([f for f in box.Faces if f.Surface.__class__.__name__ != "Plane"], 0.0, 0.75)
            self.assertTrue(tool.isValid(), window)
            self.assertEqual(len(tool.Solids), 1, window)

    def testLegPastTheMitreHasNoLip(self):
        # nothing past P before the clip either: 8 faces, as Onshape
        for angle, leg in ((45, 1.0), (90, 1.0), (90, 2.0), (30, 0.5)):
            fs, end = self.bore(angle, leg)
            tool = S.thicken_tool(fs, 0.0, 0.75)
            self.assertEqual(len(tool.Faces), 8, (angle, leg))
            self.assertLess(self.past(tool, end), 1e-6, (angle, leg))

    def testLegShortOfTheMitreRefused(self):
        # d tan(a / 2): 0.311 at 45, 0.433 at 60, 0.576 at 75, 0.75 at 90, 0.132 at 20
        for angle, leg in ((45, 0.25), (60, 0.4), (75, 0.5), (90, 0.5), (90, 0.65), (20, 0.1)):
            self.assertRefused(angle, leg)

    def testThickerWallNeedsALongerLeg(self):
        # t 1.5: d tan(22.5) = 0.621
        self.assertRefused(45, 0.5, t2=1.5)
        self.assertBuilds(45, 0.75, 621.691085, t2=1.5)

    def testBendRadiusAboveTheBore(self):
        # R 4.25: d 0.5, mitre 0.207 at 45 (RB203: 0.19 refused, 0.23 builds). Where it builds, nothing lies past
        # P. Onshape's part there has 7 faces (one torus) and 292.6885783 at 4.25/0.23, 303.0656713 at 4.5/0.5;
        # the fork's has 8 and about 13 less at every L, with or without a lip cut: a bend radius above the bore's
        # is its own class (debt, ops#1238), not the lip's
        self.assertRefused(45, 0.19, major=4.25)
        for leg, major in ((0.23, 4.25), (0.5, 4.5)):
            fs, end = self.bore(45, leg, major)
            tool = S.thicken_tool(fs, 0.0, 0.75)
            self.assertTrue(tool.isValid(), (leg, major))
            self.assertEqual(len(tool.Solids), 1, (leg, major))
            self.assertLess(self.past(tool, end), 1e-6, (leg, major))

    def testBendRadiusAboveTheBoreAt90Refused(self):
        # RB204: refused at every L tried, up to 2
        for leg in (0.5, 1.0):
            self.assertRefused(90, leg, major=4.5)

    def testMidplane(self):
        # d = 0.375: mitre 0.155 at 45, lip 0.065 at L 0.2
        self.assertBuilds(45, 0.2, 251.4773007, t1=0.375, t2=0.375)

    def testEndCapKeepsItsName(self):
        # a Thicken feature: the leg's end cap is named from the sheet as where nothing is cut (L 1), the cut
        # face's name stays on it as a second name, and every face has a name of its own
        for leg in (1.0, 0.5):
            doc = App.newDocument("ThickenLegEndNames")
            try:
                box, (point, direction) = self.block(45, leg)
                a = doc.addObject("Part::Feature", "A")
                a.Shape = box
                names = tuple("Face%d" % (k + 1) for k, f in enumerate(box.Faces)
                              if f.Surface.__class__.__name__ != "Plane")
                t = S.make_thicken(doc.addObject("PartDesign::Body", "T"), [(a, names)], 0.0, 0.75, name="Thk")
                doc.recompute()
                self.assertEqual(t.State, ["Up-to-date"], t.getStatusString())
                s = t.Shape
                self.assertEqual(len(s.Faces), 8, leg)
                faces = ["Face%d" % (k + 1) for k in range(len(s.Faces))]
                mapped = [s.getElementMappedName(f) for f in faces]
                self.assertTrue(all(mapped), leg)
                self.assertEqual(len(set(mapped)), len(mapped), leg)
                end = [f for f in faces if abs((s.getElement(f).CenterOfMass - point).dot(direction)) < 1e-6]
                self.assertEqual(len(end), 1, leg)
                self.assertIn(";MAK;", s.getElementMappedName(end[0]), leg)
                held = [n for n, e in s.ElementMap.items() if e == end[0]]
                self.assertEqual(len(held), 1 if leg == 1.0 else 2, (leg, held))
            finally:
                App.closeDocument(doc.Name)

    def testNoLegRefused(self):
        # the free end on the bend itself (Onshape: THICKEN_FAILED at 45, L 0)
        self.assertRefused(45, 0.0)

    # ops#1223: past 90 degrees each tube's wall crosses the bend's axis into the other tube's bore and the
    # union keeps two wedges (13 faces, 407.17, where Onshape gives 8 faces and 406.67). The fix trims them;
    # it is queued after the first update. Until then the test is expected to fail, on macOS only: on Windows
    # it passes, and an expectedFailure there is an "unexpected success".
    @_expectedFailureIf(
        sys.platform == "darwin", "ops#1223: the union keeps two wedges past 90 degrees on macOS"
    )
    def testTurnPast90(self):
        # past 90 the depth is d - L: none at 120/1.4 (Onshape builds; what lies past P there is the first
        # tube itself, which stays). The fork's union of the pieces builds 120/1.4 with the two wedges
        # (ops#1223); right or loud, never a clip there
        fs, _ = self.bore(120, 1.4)
        try:
            tool = S.thicken_tool(fs, 0.0, 0.75)
        except S.SolidOpsError as e:
            self.assertNotIn("tube", str(e))
        else:
            self.assertEqual(len(tool.Faces), 8)
            self.assertAlmostEqual(tool.Volume, 406.670411, delta=1e-4)

    def testTurnPast90ShortOfTheMitre(self):
        # 120/1.2 is short of the mitre 1.299: refused (kept apart from testTurnPast90's expectedFailure)
        self.assertRefused(120, 1.2)


class TestThickenSplitEndLoops(unittest.TestCase):
    """One cap per planar end where a sheet's end loop is several edges (ops#1223 K, FM Case Base New Logo #88).
    TestThickenBend's bore (radius 4, 90 degree bend at major `major`, leg out through x = 40), cut from a box
    built as two halves y < 15 and y > 15 that are fused and not refined: the walls stay split at y = 15, so the
    top loop is two half circles and the leg's end three arcs. Each piece's fill gave a cap strip per edge (11
    faces where the unsplit bore has 8). Expected: the unsplit bore's result: 8 faces, 2 of them Plane caps, one
    in z = 20 and one in x = 40; volumes TK2, TK3 (horn) and TK4 (ring, whole-sheet path)."""

    def setUp(self):
        self.doc = App.newDocument("ThickenSplitEndLoops")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def sheet(self, major):
        V = App.Vector
        z0 = 6.0 + major
        ap, ad = V(15 + major, 0, z0), V(0, -1, 0)
        rot = App.Rotation(ad, 90.0)
        start, direction = ap + rot.multVec(V(15, 15, z0) - ap), rot.multVec(V(0, 0, -1))

        def disc(c, n):
            return Part.Face(Part.Wire(Part.makeCircle(4.0, c, n)))

        cut = [disc(V(15, 15, 20), V(0, 0, 1)).extrude(V(0, 0, z0 - 20)),
               disc(V(15, 15, z0), V(0, 0, 1)).revolve(ap, ad, 90.0),
               disc(start, direction).extrude(direction * 40)]
        box = Part.makeBox(40, 15, 20).fuse(Part.makeBox(40, 15, 20, V(0, 15, 0)))
        a = self.doc.addObject("Part::Feature", "A")
        a.Shape = box.cut(cut)
        names = tuple("Face%d" % (k + 1) for k, f in enumerate(a.Shape.Faces) if f.Surface.__class__.__name__ != "Plane")
        srf = S.make_offset_surface(self.doc.addObject("PartDesign::Body", "S"), [(a, names)], 0.0, name="Srf")
        self.doc.recompute()
        free = srf.Shape.Shells[0].getFreeEdges().Edges if srf.Shape.Shells else srf.Shape.getFreeEdges().Edges
        self.assertEqual(len(free), 5)  # the split end loops
        return srf

    def thicken(self, srf, t1, t2, midplane=None):
        t = S.make_thicken(self.doc.addObject("PartDesign::Body", "T"), [(srf, "")], t1, t2, name="Thk")
        if midplane is not None:
            t.Midplane, t.Thickness = True, midplane
        self.doc.recompute()
        self.assertEqual(t.State, ["Up-to-date"], t.getStatusString())
        s = t.Shape
        self.assertTrue(s.isValid())
        self.assertEqual(len(s.Solids), 1)
        return s

    def assertOneCapPerEnd(self, s):
        planes = [f for f in s.Faces if isinstance(f.Surface, Part.Plane)]
        self.assertEqual(len(planes), 2)
        self.assertEqual(sorted(round(abs(f.Surface.Axis.x)) for f in planes), [0, 1])  # z = 20 and x = 40
        self.assertEqual(len(s.Faces), 8)

    def testHornBendTowardTheAxis(self):
        s = self.thicken(self.sheet(4.0), 0.75, 0.0)
        self.assertOneCapPerEnd(s)
        self.assertAlmostEqual(s.Volume, 636.8867, delta=2e-3)  # Onshape TK2

    def testHornBendIntoTheMaterial(self):
        s = self.thicken(self.sheet(4.0), 0.0, 0.75)
        self.assertOneCapPerEnd(s)
        self.assertAlmostEqual(s.Volume, 768.3182, delta=2e-3)  # Onshape TK3

    def testRingBendMidplane(self):
        s = self.thicken(self.sheet(8.0), 0.0, 0.0, midplane=1.5)
        self.assertOneCapPerEnd(s)
        self.assertAlmostEqual(s.Volume, 1340.8206, delta=2e-3)  # Onshape TK4

    def testCapKeepsAName(self):
        # the merged cap is a named element, and every lateral face keeps a distinct name
        s = self.thicken(self.sheet(4.0), 0.75, 0.0)
        names = [s.getElementMappedName("Face%d" % (k + 1)) for k in range(len(s.Faces))]
        self.assertTrue(all(names))
        self.assertEqual(len(set(names)), len(names))

    def testMergedCapAnswersEveryStripsName(self):
        # review pr1223k-r1 (L1-L3): the merged cap holds every strip's name, so a reference to any strip finds it
        # whichever strip comes first in the fuse's face order (a redrawn end edge reorders them)
        s = self.thicken(self.sheet(4.0), 0.75, 0.0)
        caps = ["Face%d" % (k + 1) for k, f in enumerate(s.Faces) if isinstance(f.Surface, Part.Plane)]
        held = {c: [n for n, e in s.ElementMap.items() if e == c] for c in caps}
        top = next(c for c in caps if abs(s.getElement(c).Surface.Axis.z) > 0.5)
        end = next(c for c in caps if c != top)
        self.assertEqual((len(held[top]), len(held[end])), (2, 3))  # the top loop's two edges, the leg end's three


class TestThickenPlanarCaps(unittest.TestCase):
    """A thickened sheet's end caps that lie in a plane are Plane faces, as in Onshape (ops#640, #69: the
    replica's harness finds a profile face by its class). OCC's offset builds them as planar B-splines.
    Models: a bore of radius 4 straight through a 40 x 30 x 20 box (the sheet is its full-turn cylinder face,
    normal toward the axis), and a half cylinder of radius 10, height 20. Expected: the caps lie in z = 0
    and z = 20, normal out of the solid (-z, +z), on a Plane; the volume is the annulus times the height."""

    def setUp(self):
        self.doc = App.newDocument("ThickenPlanarCaps")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def thicken(self, shape, t1=0.0, t2=0.0, midplane=None):
        a = self.doc.addObject("Part::Feature", "A")
        a.Shape = shape
        names = tuple("Face%d" % (k + 1) for k, f in enumerate(shape.Faces) if isinstance(f.Surface, Part.Cylinder))
        self.assertEqual(len(names), 1)
        t = S.make_thicken(self.doc.addObject("PartDesign::Body", "T"), [(a, names)], 0.75, 0.0, name="Thk")
        if midplane is not None:
            t.Midplane, t.Thickness = True, midplane
        else:
            t.Thickness1, t.Thickness2 = t1, t2
        self.doc.recompute()
        self.assertEqual(t.State, ["Up-to-date"], t.getStatusString())
        self.assertTrue(t.Shape.isValid())
        self.assertEqual(len(t.Shape.Solids), 1)
        self.feat = t
        return t.Shape

    def assertNamesKept(self, s):
        # the same Thicken recomputed without the rebuild (OCC's B-spline caps) gives every face the same name
        from unittest import mock

        with mock.patch.object(S, "_plane_caps", lambda tool: tool):
            self.feat.touch()
            self.doc.recompute()
            ref = self.feat.Shape
        self.assertNotEqual([f.Surface.__class__.__name__ for f in ref.Faces], [f.Surface.__class__.__name__ for f in s.Faces])
        self.assertEqual(len(ref.Faces), len(s.Faces))
        for k in range(len(s.Faces)):
            name = "Face%d" % (k + 1)
            self.assertTrue(s.getElementMappedName(name))
            self.assertEqual(s.getElementMappedName(name), ref.getElementMappedName(name), name)

    def assertCaps(self, s):
        caps = [(k, f) for k, f in enumerate(s.Faces) if f.findPlane() is not None
                and abs(abs(f.findPlane().Axis.z) - 1) < 1e-9]
        self.assertEqual(len(caps), 2)
        for k, f in caps:
            self.assertEqual(f.Surface.__class__.__name__, "Plane")
            z = f.CenterOfMass.z
            self.assertTrue(abs(z) < 1e-9 or abs(z - 20) < 1e-9, z)
            u0, u1, v0, v1 = f.ParameterRange
            n = f.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
            self.assertAlmostEqual(n.z, 1.0 if z > 10 else -1.0, places=9)  # out of the solid

    def testBoreCapsArePlanes(self):
        box = Part.makeBox(40, 30, 20).cut(Part.makeCylinder(4, 20, App.Vector(15, 15, 0))).removeSplitter()
        s = self.thicken(box, t1=1.0)  # toward the axis: radii 3 to 4
        self.assertAlmostEqual(s.Volume, math.pi * (16 - 9) * 20, delta=1e-6)
        self.assertCaps(s)
        self.assertNamesKept(s)
        self.assertEqual(sum(1 for f in s.Faces if isinstance(f.Surface, Part.Cylinder)), 2)

    def testHalfCylinderMidplaneCapsArePlanes(self):
        half = Part.makeCylinder(10, 20, App.Vector(0, 0, 0), App.Vector(0, 0, 1), 180)
        s = self.thicken(half, midplane=3.0)  # radii 8.5 to 11.5
        self.assertAlmostEqual(s.Volume, 0.5 * math.pi * (11.5 ** 2 - 8.5 ** 2) * 20, delta=1e-6)
        self.assertCaps(s)
        self.assertNamesKept(s)
        # the side faces in y = 0 were planes already: every planar face is a Plane
        self.assertEqual([f.Surface.__class__.__name__ for f in s.Faces if f.findPlane() is not None], ["Plane"] * 4)


H = 15.0  # the sheets' height (extruded along z)
TAN = math.tan(math.radians(22.5))


def _arcs(specs):
    return [Part.ArcOfCircle(Part.Circle(App.Vector(cx, cy, 0), App.Vector(0, 0, 1), r), math.radians(a), math.radians(b)).toShape()
            for cx, cy, r, a, b in specs]


def _line(a, b):
    return Part.LineSegment(App.Vector(a[0], a[1], 0), App.Vector(b[0], b[1], 0)).toShape()


def _poly(pts, closed=False, cw=False):
    pts = [App.Vector(x, y, 0) for x, y in (pts[::-1] if cw else pts)]
    if closed:
        pts.append(pts[0])
    return Part.makePolygon(pts)


def rounded_rectangle(w, h, r):
    p = [(r, 0), (w - r, 0), (w, r), (w, h - r), (w - r, h), (r, h), (0, h - r), (0, r)]
    c = [(w - r, r), (w - r, h - r), (r, h - r), (r, r)]
    es = []
    for k in range(4):
        es.append(_line(p[2 * k], p[2 * k + 1]))
        es += _arcs([(c[k][0], c[k][1], r, -90 + 90 * k, 90 * k)])
    return Part.Wire(Part.__sortEdges__(es))


def octagon(w, h, c, cw=False):
    return _poly([(c, 0), (w - c, 0), (w, c), (w, h - c), (w - c, h), (c, h), (0, h - c), (0, c)], True, cw)


class TestThickenSheetCaps(unittest.TestCase):
    """A thickened sheet has one cap per planar end and mitred sharp edges, as in Onshape (ops#889).
    OCC's fill lofts one cap strip per boundary edge (32 faces for Onshape's 18 on a rounded rectangle), and
    its arc join at a sharp edge's convex side left the cap wire open ("ThruSections failed").
    Models: a profile in z = 0 extruded 15 along z as a sheet. The cross-section of the thick piece is the
    profile's band: for a closed convex profile of perimeter P offset d outward (d < 0 inward) its area is
    A(d) = A0 + P d + c d^2, c = pi for tangent arcs (radius > -d), sum tan(turn / 2) at mitred corners."""

    def setUp(self):
        self.doc = App.newDocument("ThickenSheetCaps")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def sheet(self, wire_or_shape):
        a = self.doc.addObject("Part::Feature", "Sheet")
        a.Shape = wire_or_shape.extrude(App.Vector(0, 0, H)) if wire_or_shape.ShapeType == "Wire" else wire_or_shape
        self.body = self.doc.addObject("PartDesign::Body", "T")
        return a

    def thicken(self, src, t1=0.0, t2=0.0, midplane=None):
        t = S.make_thicken(self.body, [(src, "")], t1, t2, name="Thk")
        if midplane is not None:
            t.Midplane, t.Thickness = True, midplane
        self.doc.recompute()
        self.assertEqual(t.State, ["Up-to-date"], t.getStatusString())
        s = t.Shape
        self.assertTrue(s.isValid())
        self.assertEqual(len(s.Solids), 1)
        s.check(True)
        self.feat = t
        return s

    def kinds(self, s):
        d = {}
        for f in s.Faces:
            k = f.Surface.__class__.__name__
            d[k] = d.get(k, 0) + 1
        return d

    def capsAt(self, s, z):
        return [f for f in s.Faces if abs(f.BoundBox.ZMin - z) < 1e-6 and abs(f.BoundBox.ZMax - z) < 1e-6]

    def assertOneCapPerEnd(self, s):
        for z in (s.BoundBox.ZMin, s.BoundBox.ZMax):
            caps = self.capsAt(s, z)
            self.assertEqual(len(caps), 1, "caps at z = %g" % z)
            self.assertEqual(caps[0].Surface.__class__.__name__, "Plane")

    def outward(self, s, w):
        return s.BoundBox.XLength > w + 1e-6

    def band(self, P, c, out, inn):
        """The band's area between the offsets at +out and -inn."""
        return P * (out + inn) + c * (out * out - inn * inn)

    def rimFillet(self, r):
        s = self.feat.Shape
        z = s.BoundBox.ZMax
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(s.Edges)
               if abs(e.BoundBox.ZMin - z) < 1e-6 and abs(e.BoundBox.ZMax - z) < 1e-6]
        fl = self.body.newObject("PartDesign::Fillet", "Fil")
        fl.Base = (self.feat, rim)
        fl.Radius = r
        self.doc.recompute()
        # A Part sheet's edges carry no sketch, so the merged rim round is named by the solid's edge
        # order and the fillet says so as its warning (ops#951, fullround-name-order-900.md section 5)
        status = fl.getStatusString()
        named = fl.State == ["Warning", "Up-to-date"] and "by the solid's edge order" in status
        self.assertTrue(fl.State == ["Up-to-date"] or named, status)
        self.assertTrue(fl.Shape.isValid())
        self.assertLess(fl.Shape.Volume, s.Volume)
        return fl

    # ---- closed profiles

    def testRoundedRectangleHasOneCapPerEnd(self):
        P = 2 * 30 + 2 * 10 + 2 * math.pi * 5  # 40 x 20, corners r 5
        for t1, t2, mid in ((2, 0, None), (0, 2, None), (0, 0, 3.0)):
            with self.subTest(t1=t1, t2=t2, midplane=mid):
                s = self.thicken(self.sheet(rounded_rectangle(40, 20, 5)), t1, t2, mid)
                self.assertEqual(len(s.Faces), 18)
                self.assertEqual(self.kinds(s), {"Cylinder": 8, "Plane": 10})
                self.assertEqual(len(s.Edges), 48)
                self.assertOneCapPerEnd(s)
                if mid:
                    want = self.band(P, math.pi, 1.5, 1.5)
                elif self.outward(s, 40):
                    want = self.band(P, math.pi, 2, 0)
                else:
                    want = self.band(P, math.pi, 0, 2)  # 3153.982237
                self.assertAlmostEqual(s.Volume, H * want, delta=1e-6)

    def testOctagonIsMitredBothWaysRound(self):
        # 40 x 20 with corners cut by 4: eight 45-degree corners
        P = 2 * 32 + 2 * 12 + 4 * 4 * math.sqrt(2)
        for cw in (False, True):
            for t1, t2, mid in ((2, 0, None), (0, 2, None), (0, 0, 3.0)):
                with self.subTest(cw=cw, t1=t1, t2=t2, midplane=mid):
                    s = self.thicken(self.sheet(octagon(40, 20, 4, cw)), t1, t2, mid)
                    self.assertEqual(self.kinds(s), {"Plane": 18})
                    self.assertEqual(len(s.Edges), 48)
                    self.assertOneCapPerEnd(s)
                    if mid:
                        want = self.band(P, 8 * TAN, 1.5, 1.5)
                    elif self.outward(s, 40):
                        want = self.band(P, 8 * TAN, 2, 0)  # the mitre: 3517.645020
                    else:
                        want = self.band(P, 8 * TAN, 0, 2)  # 3120
                    self.assertAlmostEqual(s.Volume, H * want, delta=1e-6)

    def testRimFilletAtHalfTheThickness(self):
        # the transfer studios' next feature: a full round on one end's rim; on split caps it fails
        for wire in (rounded_rectangle(40, 20, 5), octagon(40, 20, 4)):
            with self.subTest(edges=len(wire.Edges)):
                self.thicken(self.sheet(wire), 2.0, 0.0)
                self.rimFillet(1.0)

    def testFaceVanishingFailsLoudly(self):
        # inward past 6.83 the octagon's chamfer faces vanish: an error, never a wrong solid
        src = self.sheet(octagon(40, 20, 4))
        P = 2 * 32 + 2 * 12 + 4 * 4 * math.sqrt(2)
        seen = set()
        for t1, t2 in ((8, 0), (0, 8)):
            t = S.make_thicken(self.body, [(src, "")], t1, t2, name="Thk")
            self.doc.recompute()
            if "Invalid" in t.State:
                self.assertIn("thicken failed", t.getStatusString().lower())
                seen.add("in")
            else:  # the other side: outward, mitred
                self.assertEqual(len(t.Shape.Faces), 18)
                self.assertAlmostEqual(t.Shape.Volume, H * self.band(P, 8 * TAN, 8, 0), delta=1e-6)
                seen.add("out")
            self.body.removeObject(t)
            self.doc.removeObject(t.Name)
        self.assertEqual(seen, {"in", "out"})

    # ---- open profiles

    def testOpenL(self):
        for t1, t2 in ((2, 0), (0, 2)):
            with self.subTest(t1=t1, t2=t2):
                s = self.thicken(self.sheet(_poly([(0, 0), (40, 0), (40, 20)])), t1, t2)
                self.assertEqual(self.kinds(s), {"Plane": 8})
                self.assertOneCapPerEnd(s)
                outer = s.BoundBox.XMax > 40 + 1e-6
                self.assertAlmostEqual(s.Volume, H * (60 * 2 + (4 if outer else -4)), delta=1e-6)

    def testOpenZ(self):
        # one corner each way: the mitre's gain and the inner corner's loss cancel
        for t1, t2, mid in ((2, 0, None), (0, 2, None), (0, 0, 3.0)):
            with self.subTest(t1=t1, t2=t2, midplane=mid):
                s = self.thicken(self.sheet(_poly([(0, 0), (40, 0), (40, 20), (80, 20)])), t1, t2, mid)
                self.assertEqual(self.kinds(s), {"Plane": 10})
                self.assertOneCapPerEnd(s)
                self.assertAlmostEqual(s.Volume, H * 100 * (3 if mid else 2), delta=1e-6)

    # ---- sheets the merge refuses: the lateral faces would merge too

    def testTwoArcTubeKeepsItsLaterals(self):
        # a circle drawn as two half arcs: the merge would join the half cylinders into full turns, and a rim
        # fillet that builds today would then fail. The laterals stay 4 half cylinders; the caps are merged on
        # their own, one per end (ops#1223 K, _merge_split_caps)
        s = self.thicken(self.sheet(Part.Wire(_arcs([(0, 0, 10, 0, 180), (0, 0, 10, 180, 360)]))), 2.0, 0.0)
        self.assertEqual(self.kinds(s), {"Cylinder": 4, "Plane": 2})
        self.assertOneCapPerEnd(s)
        r = 12 if s.BoundBox.XLength > 20 + 1e-6 else 8
        self.assertAlmostEqual(s.Volume, H * math.pi * abs(r * r - 100), delta=1e-6)
        self.rimFillet(0.5)

    def testCollinearSplitKeepsSplitCaps(self):
        s = self.thicken(self.sheet(_poly([(0, 0), (20, 0), (40, 0), (40, 20)])), 2.0, 0.0)
        self.assertEqual(self.kinds(s), {"Plane": 14})
        outer = s.BoundBox.XMax > 40 + 1e-6
        self.assertAlmostEqual(s.Volume, H * (120 + (4 if outer else -4)), delta=1e-6)

    def testGuardRefusedKeepsTheSplitPiece(self):
        from unittest import mock

        with mock.patch.object(S, "_laterals_kept", lambda laterals, piece, res: False),                 mock.patch.object(S, "_merge_split_caps", lambda shape, faces: shape):
            s = self.thicken(self.sheet(rounded_rectangle(40, 20, 5)), 2.0, 0.0)
        # 8 + 8 laterals and one cap strip per boundary edge: the result before ops#889
        self.assertEqual(self.kinds(s), {"Cylinder": 8, "Plane": 24})

    # ---- sharp sheets of other kinds (step 1: the intersection join)

    def testMixedRoundedAndSharpCorners(self):
        # 40 x 20, one corner rounded r 5, three square: c = 3 tan 45 + pi / 4
        wire = Part.Wire(Part.__sortEdges__([_line((0, 0), (35, 0)), _arcs([(35, 5, 5, -90, 0)])[0],
                                             _line((40, 5), (40, 20)), _line((40, 20), (0, 20)), _line((0, 20), (0, 0))]))
        P, c = 35 + 15 + 40 + 20 + math.pi * 5 / 2, 3 + math.pi / 4
        for t1, t2, mid in ((2, 0, None), (0, 2, None), (0, 0, 3.0)):
            with self.subTest(t1=t1, t2=t2, midplane=mid):
                s = self.thicken(self.sheet(wire), t1, t2, mid)
                self.assertEqual(self.kinds(s), {"Plane": 10, "Cylinder": 2})
                self.assertOneCapPerEnd(s)
                if mid:
                    want = self.band(P, c, 1.5, 1.5)
                else:
                    want = self.band(P, c, 2, 0) if self.outward(s, 40) else self.band(P, c, 0, 2)
                self.assertAlmostEqual(s.Volume, H * want, delta=1e-6)

    def testCylinderMeetingAPlane(self):
        wire = Part.Wire(Part.__sortEdges__([_line((0, 0), (20, 0)), _arcs([(30, 0, 10, 90, 180)])[0]]))
        for t1, t2 in ((2, 0), (0, 2), (2, 2)):
            with self.subTest(t1=t1, t2=t2):
                s = self.thicken(self.sheet(wire), t1, t2)
                self.assertEqual(self.kinds(s), {"Plane": 6, "Cylinder": 2})
                cut = s.cut(Part.makeBox(60, 60, 5, App.Vector(-10, -20, 5)))
                self.assertTrue(cut.isValid())
                self.assertAlmostEqual(cut.Volume, s.Volume * 2 / 3, delta=1e-6)

    def boxFaces(self, normals):
        box = Part.makeBox(40, 20, 15).cut(Part.makeCylinder(3, 15, App.Vector(20, 10, 0)))
        return Part.Shell([[f for f in box.Faces if isinstance(f.Surface, Part.Plane)
                            and abs(f.normalAt(0, 0).dot(App.Vector(*n)) - 1) < 1e-9][0] for n in normals])

    def testShellWithAHole(self):
        # the box's bottom (40 x 20, a hole of radius 3) and front (40 x 15): two slabs, the 40-long edge
        # mitred outward (+ 40 t^2) or overlapping inward (- 40 t^2)
        hole = math.pi * 9
        for t1, t2, mid in ((2, 0, None), (0, 2, None), (0, 0, 3.0)):
            with self.subTest(t1=t1, t2=t2, midplane=mid):
                s = self.thicken(self.sheet(self.boxFaces([(0, 0, -1), (0, -1, 0)])), t1, t2, mid)
                self.assertEqual(self.kinds(s), {"Plane": 8, "Cylinder": 1})
                if mid:
                    want = (800 - hole + 600) * 3
                else:
                    out = s.BoundBox.ZMin < -1e-6
                    want = (800 - hole + 600) * 2 + (160 if out else -160)
                self.assertAlmostEqual(s.Volume, want, delta=1e-6)

    def testThreeFaceCorner(self):
        hole = math.pi * 9
        for t1, t2 in ((2, 0), (0, 2)):
            with self.subTest(t1=t1, t2=t2):
                s = self.thicken(self.sheet(self.boxFaces([(0, 0, -1), (0, -1, 0), (-1, 0, 0)])), t1, t2)
                self.assertEqual(self.kinds(s), {"Plane": 9, "Cylinder": 1})
                slabs = (800 - hole + 600 + 300) * 2
                out = s.BoundBox.ZMin < -1e-6
                # outward: edge prisms (40 + 20 + 15) t^2 and the corner cube; inward: their overlaps, the cube back
                want = slabs + 75 * 4 + 8 if out else slabs - 75 * 4 + 8
                self.assertAlmostEqual(s.Volume, want, delta=1e-6)

    def testCupIsMitred(self):
        # a cylinder r 10, h 15 and its bottom disk: the crease never reaches the free boundary, so the arc join
        # builds, but rounds the bottom edge (6 faces); Onshape mitres: outward the slab of radius 12 under the
        # tube, 948 pi; inward the tube r 8..10 plus the disk r 8 two deep, 668 pi (ops#889 skeptic 2, finding 2)
        cyl = Part.makeCylinder(10, 15)
        lat = [f for f in cyl.Faces if isinstance(f.Surface, Part.Cylinder)][0]
        bottom = [f for f in cyl.Faces if isinstance(f.Surface, Part.Plane) and f.CenterOfMass.z < 1e-9][0]
        for t1, t2 in ((2, 0), (0, 2)):
            with self.subTest(t1=t1, t2=t2):
                s = self.thicken(self.sheet(Part.Shell([lat, bottom])), t1, t2)
                self.assertEqual(len(s.Faces), 5)
                self.assertNotIn("Toroid", self.kinds(s))
                out = s.BoundBox.XLength > 20 + 1e-6
                self.assertAlmostEqual(s.Volume, math.pi * (948 if out else 668), delta=1e-6)

    def testPlanarBSplineSheetMerges(self):
        # the octagon sheet as NURBS: _plane_caps turns its laterals into planes too; they still match
        P = 2 * 32 + 2 * 12 + 4 * 4 * math.sqrt(2)
        s = self.thicken(self.sheet(octagon(40, 20, 4).extrude(App.Vector(0, 0, H)).toNurbs()), 2.0, 0.0)
        self.assertEqual(len(s.Faces), 18)
        self.assertEqual(len(s.Edges), 48)
        self.assertOneCapPerEnd(s)
        want = self.band(P, 8 * TAN, 2, 0) if self.outward(s, 40) else self.band(P, 8 * TAN, 0, 2)
        self.assertAlmostEqual(s.Volume, H * want, delta=1e-6)

    def testCollinearRimEdgesKeepTheirLateral(self):
        # a plate whose one side is two collinear edges: the merge would join them on both laterals (their
        # edges change), so the piece stays as it was: 2 laterals and 5 strips (ops#889 skeptic 2, finding 4)
        plate = Part.Face(_poly([(0, 0), (20, 0), (40, 0), (40, 20), (0, 20)], True))
        s = self.thicken(self.sheet(plate), 2.0, 0.0)
        self.assertEqual(len(s.Faces), 7)
        self.assertEqual(len(s.Edges), 15)
        self.assertAlmostEqual(s.Volume, 1600, delta=1e-6)

    def testConcaveSharpSheetKeepsTodaysNames(self):
        # toward its concave side the octagon builds with the arc join and no round face: the same solid as the
        # mitre, so the arc join's result and names are kept (the intersection join renames the far corner edges)
        from unittest import mock

        for cw in (False, True):
            src = self.sheet(octagon(40, 20, 4, cw))
            s = self.thicken(src, 2.0, 0.0)
            if self.outward(s, 40):
                continue  # the convex side: the arc join fails there
            names = [s.getElementMappedName("Edge%d" % (k + 1)) for k in range(len(s.Edges))]
            with mock.patch.object(S, "_sheet_join", lambda surf: 0):
                self.feat.touch()
                self.doc.recompute()
                ref = self.feat.Shape
            self.assertEqual([ref.getElementMappedName("Edge%d" % (k + 1)) for k in range(len(ref.Edges))], names)
            return
        self.fail("no octagon went to its concave side")

    # ---- names and smooth sheets

    def testReferencesMadeBeforeTheMergeResolve(self):
        # a chamfer of a rim edge and a thicken of a lateral face, made on the split result, keep building
        # the same on the merged one
        from unittest import mock

        src = self.sheet(rounded_rectangle(40, 20, 5))
        with mock.patch.object(S, "_merge_caps", lambda piece, *a: piece),                 mock.patch.object(S, "_merge_split_caps", lambda shape, faces: shape):
            s0 = self.thicken(src, 2.0, 0.0)
            self.assertEqual(len(s0.Faces), 32)
            z, y = s0.BoundBox.ZMax, s0.BoundBox.YMin
            edge = next("Edge%d" % (i + 1) for i, e in enumerate(s0.Edges)
                        if abs(e.BoundBox.ZMin - z) < 1e-6 and abs(e.BoundBox.ZMax - z) < 1e-6
                        and abs(e.BoundBox.YMax - y) < 1e-6)
            face = next("Face%d" % (i + 1) for i, f in enumerate(s0.Faces)
                        if isinstance(f.Surface, Part.Plane) and abs(f.BoundBox.YMax - y) < 1e-6
                        and f.BoundBox.ZLength > H - 1e-6)
            cha = self.body.newObject("PartDesign::Chamfer", "Cha")
            cha.Base = (self.feat, [edge])
            cha.Size = 0.5
            slab = S.make_thicken(self.doc.addObject("PartDesign::Body", "U"), [(self.feat, [face])], 1.0, 0.0, name="Slab")
            self.doc.recompute()
            self.assertEqual(cha.State, ["Up-to-date"], cha.getStatusString())
            self.assertEqual(slab.State, ["Up-to-date"], slab.getStatusString())
            v_cha, v_slab, bb_slab = cha.Shape.Volume, slab.Shape.Volume, slab.Shape.BoundBox
        self.feat.touch()
        self.doc.recompute()
        self.assertEqual(len(self.feat.Shape.Faces), 18)
        self.assertEqual(cha.State, ["Up-to-date"], cha.getStatusString())
        self.assertEqual(slab.State, ["Up-to-date"], slab.getStatusString())
        self.assertAlmostEqual(cha.Shape.Volume, v_cha, delta=1e-6)
        self.assertAlmostEqual(slab.Shape.Volume, v_slab, delta=1e-6)
        for got, want in ((slab.Shape.BoundBox.YMin, bb_slab.YMin), (slab.Shape.BoundBox.XMin, bb_slab.XMin),
                          (slab.Shape.BoundBox.XMax, bb_slab.XMax)):
            self.assertAlmostEqual(got, want, delta=1e-6)

    def testSmoothSheetUnchanged(self):
        # one face, nothing to merge: the piece is OCC's, names and all
        from unittest import mock

        circle = Part.Wire([Part.Circle(App.Vector(), App.Vector(0, 0, 1), 10).toShape()])
        s = self.thicken(self.sheet(circle), 2.0, 0.0)
        names = [s.getElementMappedName("Face%d" % (k + 1)) for k in range(len(s.Faces))]
        with mock.patch.object(S, "_merge_caps", lambda piece, *a: piece):
            self.feat.touch()
            self.doc.recompute()
            ref = self.feat.Shape
        self.assertEqual(self.kinds(s), {"Cylinder": 2, "Plane": 2})
        self.assertEqual(len(ref.Faces), len(s.Faces))
        self.assertAlmostEqual(ref.Volume, s.Volume, delta=1e-9)
        self.assertEqual([ref.getElementMappedName("Face%d" % (k + 1)) for k in range(len(ref.Faces))], names)


class TestThickenSplitEndWalls(unittest.TestCase):
    """One end wall per smooth boundary curve (ops#1303, the ops#1432 lane; FM Case Vial Well #90 today): where a
    sheet's free end is two edges of one ellipse, OCC's offset gives a wall per edge, two different B-spline
    surfaces that Refine never joins, where Onshape has one wall. Model: a full-turn cylindrical tube sheet, radius R
    about the x axis, cut square at x = 0 and by the plane x + z = L at the other end, its ellipse split into two
    equal halves by a vertex opposite the seam. Expected, thickened to radii ri..ro: the rulings keep x (each is the
    sheet's normal), so the solid is {0 <= x <= L - R sin(theta), ri <= r <= ro}: volume pi (ro^2 - ri^2) L, lateral
    areas 2 pi ro L and 2 pi ri L, the ring pi (ro^2 - ri^2), and one wall {x = L - R sin(theta)} whose area is the
    integral of sqrt(r^2 + R^2 cos^2(theta)) over r and theta."""

    R, L = 4.0, 12.0

    def setUp(self):
        self.doc = App.newDocument("ThickenSplitEndWalls")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def tube(self, split=True, corner=False):
        """The tube sheet as a Part::Feature; corner: the far end cut by two planes meeting along the line through
        the axis at x = L (a "<" end: two half ellipses of different planes, a real corner where they meet)."""
        V, R, L = App.Vector, self.R, self.L
        face = Part.makeCylinder(R, 3 * L, V(0, 0, 0), V(1, 0, 0)).Faces[0]
        if corner:
            # two half spaces, each cut by a plane through the line x = L, z = 0 (turned +-30 degrees about y)
            up = Part.makeBox(4 * L, 100, 50, V(-L, -50, 0))
            lo = Part.makeBox(4 * L, 100, 50, V(-L, -50, -50))
            far = Part.makeBox(100, 100, 100, V(L, -50, -50))
            keep = up.cut(far.copy().rotate(V(L, 0, 0), V(0, 1, 0), -30)).fuse(
                lo.cut(far.copy().rotate(V(L, 0, 0), V(0, 1, 0), 30))).removeSplitter()
            sheet = face.common(keep)
        else:
            half = Part.makeBox(4 * L, 100, 100, V(-L, -50, -50))
            cut = Part.makeBox(100, 100, 100, V(L, -50, -50)).rotate(V(L, 0, 0), V(0, 1, 0), -45)
            sheet = face.common(half).cut(cut)
        ellipses = [e for e in sheet.Edges if e.Curve.__class__.__name__ == "Ellipse"]
        if split:
            self.assertEqual(len(ellipses), 1)
            el = ellipses[0]
            seam = [e for e in sheet.Edges if e.Curve.__class__.__name__ == "Line"][0]
            s0 = min((v.Point for v in seam.Vertexes), key=lambda q: abs(q.x - L))
            # the point opposite the seam's end: (y, z) = -(y0, z0)
            u = el.Curve.parameter(V(L + s0.z, -s0.y, -s0.z))
            sheet = sheet.generalFuse([Part.Vertex(el.valueAt(u))])[0]
        a = self.doc.addObject("Part::Feature", "Sheet")
        a.Shape = Part.Shell(sheet.Faces) if len(sheet.Faces) > 1 else sheet.Faces[0]
        ends = [e for e in a.Shape.Edges if e.Curve.__class__.__name__ == "Ellipse"]
        if corner:  # the upper half ellipse, and the lower one split by the seam
            self.assertEqual(len(ends), 3)
        else:
            self.assertEqual(len(ends), 2 if split else 1)
        return a

    def thicken(self, a, t1, t2, midplane=None):
        th = S.make_thicken(self.doc.addObject("PartDesign::Body", "T"), [(a, "")], t1, t2, name="Thk")
        if midplane is not None:
            th.Midplane, th.Thickness = True, midplane
        self.doc.recompute()
        self.assertEqual(th.State, ["Up-to-date"], th.getStatusString())
        s = th.Shape
        self.assertTrue(s.isValid())
        self.assertEqual(len(s.Solids), 1)
        return th, s

    def wallArea(self, ri, ro, n=400):
        # Simpson's rule in r and theta of sqrt(r^2 + R^2 cos^2(theta))
        def simpson(f, a, b):
            h = (b - a) / n
            return h / 3 * sum((1 if k in (0, n) else 4 if k % 2 else 2) * f(a + k * h) for k in range(n + 1))
        R = self.R
        return simpson(lambda t: simpson(lambda r: math.sqrt(r * r + (R * math.cos(t)) ** 2), ri, ro), 0.0, 2 * math.pi)

    def kinds(self, s):
        out = {}
        for f in s.Faces:
            out[f.Surface.__class__.__name__] = out.get(f.Surface.__class__.__name__, 0) + 1
        return out

    def testOneWallOnTheSheetPath(self):
        # midplane and inward (the tube's normal points away from its axis). Outward alone, this split end fails
        # loudly today: OCC's piece and the ruled piece both come out wrong (debt, ops#1303)
        for t1, t2, mid, ri, ro in ((0.75, 0.75, 1.5, 3.25, 4.75), (0.0, 1.5, None, 2.5, 4.0)):
            with self.subTest(t1=t1, t2=t2):
                _, s = self.thicken(self.tube(), t1, t2, mid)
                self.assertEqual(len(s.Faces), 4)
                kinds = self.kinds(s)
                self.assertEqual((kinds.get("Cylinder"), kinds.get("Plane")), (2, 1))
                ring = math.pi * (ro * ro - ri * ri)
                self.assertAlmostEqual(s.Volume, ring * self.L, delta=1e-6 * s.Volume)
                area = 2 * math.pi * (ro + ri) * self.L + ring + self.wallArea(ri, ro)
                self.assertAlmostEqual(s.Area, area, delta=1e-6 * area)

    def testUnsplitEndIsUnchanged(self):
        # an end in one edge has one wall already: the same faces, volume and names with the merge off
        from unittest import mock

        th, s = self.thicken(self.tube(split=False), 0.75, 0.75, 1.5)
        names = [s.getElementMappedName("Face%d" % (k + 1)) for k in range(len(s.Faces))]
        with mock.patch.object(S, "_merge_split_walls", lambda shape, faces: shape):
            th.touch()
            self.doc.recompute()
            ref = th.Shape
        self.assertEqual(len(s.Faces), 4)
        self.assertEqual(len(ref.Faces), 4)
        self.assertAlmostEqual(ref.Volume, s.Volume, delta=1e-9)
        self.assertEqual([ref.getElementMappedName("Face%d" % (k + 1)) for k in range(len(ref.Faces))], names)

    def testCornerKeepsTwoWalls(self):
        # two half ellipses of different planes meet at a corner: not one smooth curve, so two walls stay (the
        # lower one's two pieces, split by the seam, are one ellipse and join)
        _, s = self.thicken(self.tube(split=False, corner=True), 0.75, 0.75, 1.5)
        walls = [f for f in s.Faces if f.Surface.__class__.__name__ not in ("Cylinder", "Plane")]
        self.assertEqual(len(walls), 2)
        self.assertEqual(len(s.Faces), 5)

    def testJoinedWallKeepsBothNames(self):
        # every face is named, names are distinct and stable over a recompute, and the joined wall answers to
        # both walls' names, so a reference to either finds it
        th, s = self.thicken(self.tube(), 0.75, 0.75, 1.5)
        names = [s.getElementMappedName("Face%d" % (k + 1)) for k in range(len(s.Faces))]
        self.assertTrue(all(names))
        self.assertEqual(len(set(names)), len(names))
        self.assertTrue(all(s.getElementMappedName("Edge%d" % (k + 1)) for k in range(len(s.Edges))))
        wall = next("Face%d" % (k + 1) for k, f in enumerate(s.Faces) if f.Surface.__class__.__name__ not in ("Cylinder", "Plane"))
        self.assertEqual(len([n for n, e in s.ElementMap.items() if e == wall]), 2)
        th.touch()
        self.doc.recompute()
        self.assertEqual([th.Shape.getElementMappedName("Face%d" % (k + 1)) for k in range(len(th.Shape.Faces))], names)

    def testJoinedWallTakesALaterCut(self):
        # a later boolean on the solid works: the half space x > 6 takes the end, the ring times (L - 6) by the rulings
        _, s = self.thicken(self.tube(), 0.75, 0.75, 1.5)
        half = Part.makeBox(100, 100, 100, App.Vector(6, -50, -50))
        cut, common = s.cut(half), s.common(half)
        self.assertEqual((len(cut.Solids), len(common.Solids)), (1, 1))
        ring = math.pi * (4.75 ** 2 - 3.25 ** 2)
        self.assertAlmostEqual(common.Volume, ring * (self.L - 6), delta=1e-6)
        self.assertAlmostEqual(cut.Volume, ring * 6, delta=1e-6)

    def testOneWallOnThePerFacePath(self):
        # the tube with a horn bend before it (TestThickenSeamLeg's bore, its leg's end split as above): Thicken
        # builds it face by face and fuses the pieces; the leg's oblique end is still one wall
        V = App.Vector
        box = Part.makeBox(60, 40, 30)
        h = Part.makeBox(200, 200, 200, V(0, -100, -100))
        h.Placement = App.Placement(V(50, 20, 8), App.Rotation(V(0, 0, 1), 30.0))
        s = box.cut(h)
        disc = Part.Face(Part.Wire(Part.makeCircle(4.0, V(20, 20, 12), V(0, 0, 1))))
        top = Part.Face(Part.Wire(Part.makeCircle(4.0, V(20, 20, 30), V(0, 0, 1))))
        s = s.cut(top.extrude(V(0, 0, -18))).cut(disc.revolve(V(24, 0, 12), V(0, -1, 0), 90))
        s = s.cut(Part.makeCylinder(4.0, 80, V(24, 20, 8), V(1, 0, 0))).removeSplitter()
        bore = [f for f in s.Faces if f.Surface.__class__.__name__ != "Plane"]
        sheet = Part.Shell(bore)
        end = [e for e in sheet.Edges if not e.Degenerated and e.Curve.__class__.__name__ == "Ellipse"]
        self.assertEqual(len(end), 1)
        leg = [f for f in bore if f.Surface.__class__.__name__ == "Cylinder" and abs(f.Surface.Axis.x) > 0.99][0]
        seam = [e for e in leg.Edges if e.isSeam(leg)][0]
        s0 = max((v.Point for v in seam.Vertexes), key=lambda q: q.x)
        u = end[0].Curve.parameter(V(s0.x, 40 - s0.y, 16 - s0.z))
        sheet = sheet.generalFuse([Part.Vertex(end[0].valueAt(u))])[0]
        a = self.doc.addObject("Part::Feature", "Bore")
        a.Shape = Part.Shell(sheet.Faces)
        self.assertEqual(len([e for e in a.Shape.Edges if not e.Degenerated and e.Curve.__class__.__name__ == "Ellipse"]), 2)
        _, res = self.thicken(a, 0.75, 0.0)
        ends = [f for f in res.Faces if f.BoundBox.XMin > 45.0]
        self.assertEqual(len(ends), 1)
        self.assertAlmostEqual(res.Volume, 858.957221, delta=1e-3)  # TestThickenSeamLeg's horn bend (Onshape TK5)

    def plateWithSplitHole(self, w, h, r):
        """A w x h plate face with a hole of radius r at its centre, the hole two half circles of one circle"""
        V = App.Vector
        c = Part.Circle(V(w / 2, h / 2, 0), V(0, 0, 1), r)
        outer = Part.makePolygon([V(0, 0, 0), V(w, 0, 0), V(w, h, 0), V(0, h, 0), V(0, 0, 0)])
        hole = Part.Wire([Part.ArcOfCircle(c, 0, math.pi).toShape(), Part.ArcOfCircle(c, math.pi, 2 * math.pi).toShape()])
        return Part.Face([outer, hole], "Part::FaceMakerBullseye")

    def testWallsOnOneCylinderStayExact(self):
        # review prthk-r1 T1: walls that already lie on one cylinder are Refine's, not rebuilt as a ruled B-spline:
        # the hole's wall stays on the exact cylinder (radius 5) and its rims stay circles; volume (w h - pi r^2) t
        a = self.doc.addObject("Part::Feature", "Plate")
        a.Shape = self.plateWithSplitHole(40.0, 30.0, 5.0)
        _, s = self.thicken(a, 3.0, 0.0)
        kinds = [f.Surface.__class__.__name__ for f in s.Faces]
        self.assertNotIn("BSplineSurface", kinds)
        walls = [f for f in s.Faces if f.Surface.__class__.__name__ == "Cylinder"]
        self.assertTrue(walls)
        self.assertTrue(all(abs(f.Surface.Radius - 5.0) < 1e-9 for f in walls))
        self.assertAlmostEqual(sum(f.Area for f in walls), 2 * math.pi * 5.0 * 3.0, delta=1e-6)
        self.assertEqual(len([e for e in s.Edges if e.Curve.__class__.__name__ == "BSplineCurve"]), 0)
        self.assertAlmostEqual(s.Volume, (40.0 * 30.0 - math.pi * 25.0) * 3.0, delta=1e-6)

    def testRefinedUnionKeepsOneHoleWall(self):
        # review prthk-r1 T1, the user's steps: a plate (6 thick) whose hole is two half circles, its top face
        # thickened 3 up into the same Body with Refine on: the hole is one wall on the exact cylinder (radius 8),
        # as in Onshape; volume (w h - pi r^2) 9
        V = App.Vector
        body = self.doc.addObject("PartDesign::Body", "Body")
        pf = self.doc.addObject("Part::Feature", "PlateShape")
        pf.Shape = self.plateWithSplitHole(60.0, 40.0, 8.0).extrude(V(0, 0, 6))
        body.BaseFeature = pf
        self.doc.recompute()
        top = [i + 1 for i, f in enumerate(pf.Shape.Faces) if isinstance(f.Surface, Part.Plane) and abs(f.CenterOfMass.z - 6) < 1e-9]
        self.assertEqual(len(top), 1)
        th = S.make_thicken(body, [(pf, "Face%d" % top[0])], 3.0, 0.0, name="Thk")
        th.Refine = True
        self.doc.recompute()
        self.assertEqual(th.State, ["Up-to-date"], th.getStatusString())
        s = th.Shape
        self.assertTrue(s.isValid())
        walls = [f for f in s.Faces if f.Surface.__class__.__name__ == "Cylinder"]
        self.assertEqual(len(walls), 1)
        self.assertAlmostEqual(walls[0].Surface.Radius, 8.0, delta=1e-9)
        self.assertNotIn("BSplineSurface", [f.Surface.__class__.__name__ for f in s.Faces])
        self.assertAlmostEqual(s.Volume, (60.0 * 40.0 - math.pi * 64.0) * 9.0, delta=1e-6)
