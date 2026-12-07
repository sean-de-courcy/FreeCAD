# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1275)

"""A pocket whose cut with its refined tool leaves more shells than its base had is cut again with
the prism as built, and that cut is kept when it adds no shell, removed material and is valid. A pocket up to first into a T cavity (a stem, two elbows of zero inner radius
and a cross chamber, all of radius R) with Refine on cut with its refined tool: at R 400 the cut kept
a closed void of 4 faces inside the part (a second shell, +0.00102 R^3), where Onshape builds one
shell of 16 faces at the expected volume (oracle RB243).

Designed geometry, all in R (y0 = -R/2):
  block 6R x 4R x 4R from (-3R, -2R, -2R);
  stem: cylinder of radius R along +y from y = -2R to y0;
  chamber: cylinder of radius R along x from x = -R to +R, axis at y = y0 + R, z = 0;
  elbows: quarter horn tori (major R, minor R, axis z) from the stem's end (0, y0) to the chamber's
  ends (+-R, y0 + R), centres (-R, y0) and (+R, y0);
  the pocket: the stem's circle (radius R, sketch at y = y0) up to first along +y.
Expected: one solid of one closed shell, BOP-clean, of volume K R^3 with K = 96 - 11.5509312: the
block less the cavity, whose volume is the union of its pieces' y-intervals (exact at each x, z)
integrated over x and z by Gauss quadrature (converged to 1e-9). Part-primitive booleans fail on the
horn tori, so the reference is not an OCCT result.
"""

import unittest

import FreeCAD as App
import Part

V = App.Vector
K = 84.4490688


def tee(doc, R, refine, length=6):
    y0 = -0.5 * R
    body = doc.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "Block")
    box.Length, box.Width, box.Height = length * R, 4 * R, 4 * R
    box.Placement = App.Placement(V(-3 * R, -2 * R, -2 * R), App.Rotation())
    stem = body.newObject("PartDesign::SubtractiveCylinder", "Stem")
    stem.Radius, stem.Height = R, 1.5 * R
    stem.Placement = App.Placement(V(0, -2 * R, 0), App.Rotation(V(1, 0, 0), -90))
    chamber = body.newObject("PartDesign::SubtractiveCylinder", "Chamber")
    chamber.Radius, chamber.Height = R, 2 * R
    chamber.Placement = App.Placement(V(-R, y0 + R, 0), App.Rotation(V(0, 1, 0), 90))
    left = body.newObject("PartDesign::SubtractiveTorus", "ElbowL")
    left.Radius1, left.Radius2, left.Angle3 = R, R, 90
    left.Placement = App.Placement(V(-R, y0, 0), App.Rotation())
    right = body.newObject("PartDesign::SubtractiveTorus", "ElbowR")
    right.Radius1, right.Radius2, right.Angle3 = R, R, 90
    right.Placement = App.Placement(V(R, y0, 0), App.Rotation(V(0, 0, 1), 90))
    sketch = body.newObject("Sketcher::SketchObject", "Profile")
    sketch.Placement = App.Placement(V(0, y0, 0), App.Rotation(V(1, 0, 0), 90))
    sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), R))
    pocket = body.newObject("PartDesign::Pocket", "Cut")
    pocket.Profile, pocket.Type, pocket.Refine = sketch, "UpToFirst", refine
    doc.recompute()
    return pocket


def bopClean(shape):
    try:
        shape.check(True)
    except Exception:
        return False
    return True


class TestPocketRefinedTool(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("PocketRefinedTool")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def assertOneShellAtTheVolume(self, R, refine):
        pocket = tee(self.doc, R, refine)
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        shape = pocket.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Shells), 1)
        self.assertTrue(shape.isValid())
        self.assertTrue(bopClean(shape))
        self.assertAlmostEqual(shape.Volume / R**3, K, delta=1e-7 * K)
        return pocket

    def testRefinedAtRadius400(self):
        # the void appeared at R 60 to 400 on the Mac and at 400 here
        pocket = self.assertOneShellAtTheVolume(400.0, True)
        # Onshape: 16 faces (5 block planes, the front plane, the stem, 2 chamber end discs, the
        # chamber, 4 torus quadrants and 2 cylinders of the up-to wall)
        self.assertEqual(len(pocket.Shape.Faces), 16)
        # the tool it keeps is refined: the tube one face, with the two caps
        self.assertEqual(len(pocket.AddSubShape.Faces), 3)

    def testRefinedAtRadius60(self):
        pocket = self.assertOneShellAtTheVolume(60.0, True)
        self.assertEqual(len(pocket.Shape.Faces), 16)

    def testUnrefinedAtRadius400(self):
        self.assertOneShellAtTheVolume(400.0, False)

    def testRefineSwitchedOnAfterwards(self):
        # a Refine-only change refines the stored result (FeatureRefine::onlyHaveRefined)
        pocket = tee(self.doc, 400.0, False)
        pocket.Refine = True
        self.doc.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertEqual(len(pocket.Shape.Shells), 1)
        self.assertEqual(len(pocket.Shape.Faces), 16)
        self.assertAlmostEqual(pocket.Shape.Volume / 400.0**3, K, delta=1e-7 * K)

    def testPatternOfThePocket(self):
        # a pattern cuts with the tool the pocket keeps (AddSubShape), refined when the pocket's
        # Refine is on: its copy 8R along x, in a block 14R long, cuts the same volume as the
        # unrefined tool's, in one valid shell. (A pattern of the whole cavity, the elbows too, is
        # not built with Refine off either: ops#1302)
        for R in (60.0, 400.0):
            volumes = {}
            for refine in (False, True):
                with self.subTest(R=R, refine=refine):
                    doc = App.newDocument("PocketRefinedToolPattern")
                    try:
                        pocket = tee(doc, R, refine, length=14)
                        body = pocket.getParentGeoFeatureGroup()
                        xAxis = [f for f in body.Origin.OriginFeatures if f.Role == "X_Axis"][0]
                        pattern = body.newObject("PartDesign::LinearPattern", "Pattern")
                        pattern.Originals = [pocket]
                        pattern.Direction = (xAxis, [""])
                        pattern.Length = 8 * R
                        pattern.Occurrences = 2
                        pattern.Refine = refine
                        body.Tip = pattern
                        doc.recompute()
                        self.assertTrue(pattern.isValid(), pattern.getStatusString())
                        shape = pattern.Shape
                        self.assertEqual(len(shape.Solids), 1)
                        self.assertEqual(len(shape.Shells), 1)
                        self.assertTrue(shape.isValid())
                        self.assertTrue(bopClean(shape))
                        volumes[refine] = shape.Volume / R**3
                    finally:
                        App.closeDocument(doc.Name)
            self.assertAlmostEqual(volumes[True], volumes[False], delta=1e-8 * volumes[False])

    def testAVoidStaysAVoid(self):
        # a pocket from a sketch inside the part rightly makes a second shell: with Refine on the
        # second cut (with the prism as built) is tried, adds the same shell, and the first stays
        for refine in (False, True):
            with self.subTest(refine=refine):
                doc = App.newDocument("PocketVoid")
                try:
                    body = doc.addObject("PartDesign::Body", "Body")
                    box = body.newObject("PartDesign::AdditiveBox", "Block")
                    box.Length = box.Width = box.Height = 20.0
                    sketch = body.newObject("Sketcher::SketchObject", "Inside")
                    sketch.Placement = App.Placement(V(0, 0, 10), App.Rotation())
                    corners = [V(8, 8, 0), V(12, 8, 0), V(12, 12, 0), V(8, 12, 0)]
                    for i in range(4):
                        sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
                    pocket = body.newObject("PartDesign::Pocket", "Void")
                    pocket.Profile, pocket.Length, pocket.Refine = sketch, 5.0, refine
                    doc.recompute()
                    self.assertTrue(pocket.isValid(), pocket.getStatusString())
                    shape = pocket.Shape
                    self.assertEqual(len(shape.Solids), 1)
                    self.assertEqual(len(shape.Shells), 2)
                    self.assertTrue(shape.isValid())
                    self.assertAlmostEqual(shape.Volume, 8000.0 - 80.0, delta=1e-6)
                    self.assertEqual(len(shape.Faces), 12)
                finally:
                    App.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
