# SPDX-License-Identifier: LGPL-2.1-or-later

"""A sketch's geometry read through Python and written back is the same geometry (ops#1591): a point
came back as a new, normal one."""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
Z = V(0, 0, 1)


class TestSketchPointReadBack(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchPointReadBack")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def marks(self):
        """(type, id, construction) of each"""
        facades = [Sketcher.GeometryFacade(g) for g in self.sketch.Geometry]
        return [(f.Geometry.TypeId, f.Id, f.Construction) for f in facades]

    def testEveryKindKeepsItsIdAndConstruction(self):
        circle = Part.Circle(V(0, 0, 0), Z, 5)
        ellipse = Part.Ellipse(V(40, 0, 0), 8, 4)
        spline = Part.BSplineCurve()
        spline.buildFromPoles([V(0, 20, 0), V(5, 30, 0), V(10, 20, 0), V(15, 30, 0)])
        parabola = Part.ArcOfParabola(Part.Parabola(V(0, 60, 0), V(0, 58, 0), Z), -3, 3)
        hyperbola = Part.ArcOfHyperbola(Part.Hyperbola(V(60, 60, 0), 6, 4), -1, 1)
        for geometry in (
            Part.Point(V(1, 2, 0)),
            Part.LineSegment(V(0, 0, 0), V(10, 0, 0)),
            circle,
            Part.ArcOfCircle(circle, 0, math.pi / 2),
            ellipse,
            Part.ArcOfEllipse(ellipse, 0, math.pi / 2),
            parabola,
            hyperbola,
            spline,
        ):
            for construction in (False, True):
                self.sketch.addGeometry(geometry, construction)
        before = self.marks()
        self.assertEqual([m[2] for m in before], [False, True] * 9)
        self.assertEqual(len({m[1] for m in before}), 18)
        self.sketch.Geometry = self.sketch.Geometry
        self.assertEqual(self.marks(), before)

    def testAPointReadIsACopy(self):
        self.sketch.addGeometry(Part.Point(V(1, 2, 0)), True)
        read = self.sketch.Geometry[0]
        read.X = 9
        self.assertEqual(self.sketch.Geometry[0].X, 1)
        # added again it is another point, with an id of its own, as a line is
        self.sketch.addGeometry(self.sketch.Geometry[0], True)
        first, second = self.marks()
        self.assertNotEqual(first[1], second[1])
