# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH: a Body's fillet of a tab as wide as twice the radius to within an ulp, all its edges
# rounded, so that two rounds meet along one line on each face (ops#1595,
# notes/fillet-full-round-cut-1595.md). It was refused at some positions an ulp apart.
#
# Designed geometry: a plate with a tab under it, 2 r wide and 4 r long. By hand: a round takes
# (1 - pi/4) r^2 per length, a square corner's ball (1 - pi/6) r^3.

import math
import os
import tempfile
import unittest

import FreeCAD
import Part

App = FreeCAD
V = App.Vector
R = 1.3
LENGTH = 4 * R
Y0 = -2.936
Y1 = 6.972999999999998
Z0 = 37.13
LEFT = 108.04 - R
RIGHT = LEFT + 2 * R


def tab():
    """The plate with its tab, and the names of the tab's eight edges"""
    outline = [
        (LEFT - 20, Z0),
        (LEFT, Z0),
        (LEFT, Z0 - LENGTH),
        (RIGHT, Z0 - LENGTH),
        (RIGHT, Z0),
        (RIGHT + 20, Z0),
        (RIGHT + 20, Z0 + 15),
        (LEFT - 20, Z0 + 15),
    ]
    points = [V(x, Y0, z) for x, z in outline]
    shape = Part.Face(Part.makePolygon(points + points[:1])).extrude(V(0, Y1 - Y0, 0))
    names = [
        "Edge%d" % (i + 1)
        for i, edge in enumerate(shape.Edges)
        if sum(v.Point.z for v in edge.Vertexes) / 2 < Z0 - 1e-6
    ]
    return shape, names


def removed():
    round_ = (1 - math.pi / 4) * R * R
    ball = (1 - math.pi / 6) * R**3
    return round_ * (4 * (LENGTH - R) + 2 * (Y1 - Y0 - 2 * R)) + 4 * ball


class TestFilletFullRound(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("FilletFullRound")
        self.folder = tempfile.TemporaryDirectory()

    def tearDown(self):
        App.closeDocument(self.Doc.Name)
        self.folder.cleanup()

    def check(self, fillet, where):
        shape = fillet.Shape
        self.assertTrue(fillet.isValid(), where + ": " + fillet.getStatusString())
        self.assertTrue(shape.isValid(), where)
        self.assertEqual(len(shape.Solids), 1, where)
        # The base's 9 plane faces left, 3 cylinders, and 2 quarter spheres: at a full round two
        # corners' balls have one centre, and Refine joins them
        self.assertEqual(len(shape.Faces), 14, where)
        gone = fillet.BaseFeature.Shape.Volume - shape.Volume
        self.assertAlmostEqual(gone, removed(), delta=1e-4, msg=where)

    def testSavedAndReopened(self):
        shape, names = tab()
        self.assertEqual(len(names), 8)
        base = self.Doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        self.Doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (body.Group[0], names)
        fillet.Radius = R
        self.Doc.recompute()
        self.check(fillet, "built")
        faces = sorted(f.Area for f in fillet.Shape.Faces)

        path = os.path.join(self.folder.name, "FullRound.FCStd")
        self.Doc.saveAs(path)
        App.closeDocument(self.Doc.Name)
        self.Doc = App.openDocument(path)
        fillet = self.Doc.getObject("Fillet")
        self.check(fillet, "reopened")
        self.assertEqual(len(fillet.Base[1]), 8)

        # Computed again from the saved base
        self.Doc.getObject("Base").touch()
        fillet.touch()
        self.Doc.recompute()
        self.check(fillet, "recomputed")
        for before, after in zip(faces, sorted(f.Area for f in fillet.Shape.Faces)):
            self.assertAlmostEqual(before, after, delta=1e-4)
