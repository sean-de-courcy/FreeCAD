# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1455): a changed dimension moves its own entity, also where other dimensions repeat
it. The solver skips the costly trial for dimensions that contradict each other at first order. A
circle placed by X, Y and its distance does not, though to first order it seems to when its angle
changes: the circle picked first moves, the other must stay. Designed geometry, worked out from the
values."""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
EXACT = 1e-9  # what must not move
SOLVED = 1e-6


class TestSketchTiedDimensions(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchTiedDimensions")
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def circle(self, x, y, radius):
        return self.sk.addGeometry(Part.Circle(V(x, y, 0), V(0, 0, 1), radius), False)

    def driven(self, name, value, constraint):
        """A dimension that follows a variable of the same name."""
        self.sk.renameConstraint(self.sk.addConstraint(constraint), name)
        self.vars.addProperty("App::PropertyFloat", name)
        setattr(self.vars, name, value)
        self.sk.setExpression("Constraints." + name, "Vars.{} * 1 mm".format(name))

    def assertAt(self, point, x, y, tolerance):
        self.assertLess(math.hypot(point.x - x, point.y - y), tolerance, str(point))

    def testCirclePlacedByWidthHeightAndDistanceTurns(self):
        """The angle changes by 3 and by 20 degrees: the first circle turns about the second."""
        self.vars = self.doc.addObject("App::FeaturePython", "Vars")
        radius = 50.0

        def place(angle):
            return radius * math.cos(math.radians(angle)), radius * math.sin(math.radians(angle))

        width, height = place(30)
        moving = self.circle(11 - width, 7 - height, 5)
        held = self.circle(11, 7, 3)
        self.driven("Width", width, C("DistanceX", moving, 3, held, 3, width))
        self.driven("Height", height, C("DistanceY", moving, 3, held, 3, height))
        self.driven("Radius", radius, C("Distance", moving, 3, held, 3, radius))
        self.doc.recompute()
        for angle in (33, 53, 30):
            with self.subTest(angle=angle):
                self.vars.Width, self.vars.Height = place(angle)
                self.doc.recompute()
                self.assertTrue(self.sk.isValid())
                x, y = place(angle)
                self.assertAt(self.sk.Geometry[held].Center, 11, 7, EXACT)
                self.assertAt(self.sk.Geometry[moving].Center, 11 - x, 7 - y, SOLVED)

    def testLengthInAFullyDefinedProfile(self):
        """With its start held the length cannot change (the profile is tied to the origin at the
        far end): the start moves, and every dimension holds."""
        points = [(0, 0), (40, 0), (40, 25), (0, 25)]
        for i in range(4):
            a, b = points[i], points[(i + 1) % 4]
            self.sk.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)), False)
        self.sk.addConstraint(
            [C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)]
            + [C("Coincident", 0, 1, -1, 1), C("Horizontal", 0), C("Vertical", 1)]
            + [C("Horizontal", 2), C("Vertical", 3), C("Distance", 1, 25)]
        )
        length = self.sk.addConstraint(C("Distance", 2, 40))
        self.assertEqual(self.sk.solve(), 0)
        self.assertEqual(self.sk.DoF, 0)
        for value in (40.8, 50, 40):
            with self.subTest(length=value):
                self.sk.setDatum(length, App.Units.Quantity("{} mm".format(value)))
                line = self.sk.Geometry[2]
                self.assertAt(line.StartPoint, value, 25, SOLVED)
                self.assertAt(line.EndPoint, 0, 25, SOLVED)
