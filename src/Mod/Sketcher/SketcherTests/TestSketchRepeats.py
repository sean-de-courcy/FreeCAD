# SPDX-License-Identifier: LGPL-2.1-or-later

"""A constraint that repeats what the sketch already says, away from the axes (ops#1455, item sk2).

Every repeat that agrees must solve, move nothing, keep the degrees of freedom, be named as a
plain repeat only (no conflict, nothing "partially redundant"), and leave the sketch editable.
The axis-aligned cases are measured in notes/sketcher-feel-audit-1455.md; here the shapes are
slanted, trimmed, chained, mirrored, in a conflict, or held to external geometry. Designed
geometry; every expected value is the one the sketch is drawn with."""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TURN = math.radians(17.3)


def at(x, y, turn=TURN):
    """(x, y) of a frame turned by `turn` about its corner, (3.1, -2.7)"""
    return V(
        3.1 + x * math.cos(turn) - y * math.sin(turn),
        -2.7 + x * math.sin(turn) + y * math.cos(turn),
        0,
    )


def circle(center, radius):
    return Part.Circle(center, V(0, 0, 1), radius)


class TestSketchRepeats(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchRepeats")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # Helpers -------------------------------------------------------------------------------------

    def sketch(self):
        sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        return sketch

    def rectangle(self, turn=TURN, width=20.0, height=10.0):
        """Lines 0 bottom, 1 right, 2 top, 3 left, fully defined: three right angles, the turn, the
        corner's place, and the driving lengths w (bottom) and h (right)"""
        sketch = self.sketch()
        corners = [at(x, y, turn) for x, y in ((0, 0), (width, 0), (width, height), (0, height))]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
        sketch.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
        sketch.addConstraint([C("Perpendicular", i, i + 1) for i in range(3)])
        sketch.addConstraint(C("Angle", -1, 1, 0, 1, turn))
        sketch.addConstraint(C("DistanceX", -1, 1, 0, 1, corners[0].x))
        sketch.addConstraint(C("DistanceY", 0, 1, -1, 1, -corners[0].y))
        sketch.renameConstraint(sketch.addConstraint(C("Distance", 0, width)), "w")
        sketch.renameConstraint(sketch.addConstraint(C("Distance", 1, height)), "h")
        self.doc.recompute()
        self.assertEqual((sketch.solve(), sketch.DoF), (0, 0))
        return sketch

    @staticmethod
    def length(sketch, line):
        return (sketch.getPoint(line, 2) - sketch.getPoint(line, 1)).Length

    @staticmethod
    def places(sketch):
        """The defining points of every curve, and the radii"""
        values = []
        for index, curve in enumerate(sketch.Geometry):
            if hasattr(curve, "Radius"):
                values += [curve.Center, V(curve.Radius, 0, 0)]
            else:
                values += [sketch.getPoint(index, 1), sketch.getPoint(index, 2)]
        return values

    def assertPlaces(self, sketch, before):
        after = self.places(sketch)
        self.assertEqual(len(after), len(before))
        for old, new in zip(before, after):
            self.assertLess((old - new).Length, 1e-6)

    def assertQuiet(self, sketch):
        self.assertEqual(sketch.solve(), 0)
        self.assertTrue(sketch.RedundantConstraints, "the repeat is not recognised as one")
        self.assertEqual(list(sketch.ConflictingConstraints), [])
        self.assertEqual(list(sketch.PartiallyRedundantConstraints), [])
        self.assertEqual(list(sketch.MalformedConstraints), [])
        self.assertFalse({"Warning", "Invalid", "Error"} & set(sketch.State), sketch.State)

    def repeat(self, sketch, *constraints):
        """Adds the repeats and checks that they change nothing"""
        self.doc.recompute()
        self.assertEqual(sketch.solve(), 0)
        before, dof, count = self.places(sketch), sketch.DoF, sketch.ConstraintCount
        sketch.addConstraint(list(constraints))
        self.doc.recompute()
        self.assertEqual(sketch.ConstraintCount, count + len(constraints))
        self.assertQuiet(sketch)
        self.assertEqual(sketch.DoF, dof)
        self.assertPlaces(sketch, before)

    def change(self, sketch, name, value, measure):
        sketch.setDatum(name, App.Units.Quantity(f"{value} mm"))
        self.doc.recompute()
        self.assertQuiet(sketch)
        self.assertAlmostEqual(measure(), value, delta=1e-6)

    # Tests ---------------------------------------------------------------------------------------

    def testSlantedRectangle(self):
        repeats = {
            "parallel": ([C("Parallel", 0, 2)], "w", 0),
            "closing corner": ([C("Perpendicular", 3, 0)], "w", 0),
            "equal sides": ([C("Equal", 1, 3)], "h", 1),
            "all at once": (
                [
                    C("Parallel", 0, 2),
                    C("Parallel", 1, 3),
                    C("Perpendicular", 3, 0),
                    C("Equal", 0, 2),
                    C("Equal", 1, 3),
                    C("Coincident", 1, 1, 0, 2),
                ],
                "w",
                0,
            ),
        }
        for degrees in (17.3, 45.0, 133.7, -61.2):
            for name, (constraints, datum, line) in repeats.items():
                with self.subTest(turn=degrees, repeat=name):
                    sketch = self.rectangle(math.radians(degrees))
                    self.repeat(sketch, *constraints)
                    self.change(sketch, datum, 25, lambda: self.length(sketch, line))

    def testEqualChain(self):
        """A = B = C = D, then every other pair: lines of 12 at four slants, circles of radius 4"""
        pairs = [C("Equal", 0, 2), C("Equal", 0, 3), C("Equal", 1, 3)]
        with self.subTest("lines"):
            sketch = self.sketch()
            for i in range(4):
                start, turn = at(0, 9 * i), TURN * (i + 1)
                end = start + V(12 * math.cos(turn), 12 * math.sin(turn), 0)
                sketch.addGeometry(Part.LineSegment(start, end), False)
            sketch.addConstraint([C("Equal", i, i + 1) for i in range(3)])
            sketch.renameConstraint(sketch.addConstraint(C("Distance", 0, 12.0)), "l")
            self.repeat(sketch, *pairs)
            self.change(sketch, "l", 15, lambda: self.length(sketch, 3))
        with self.subTest("circles"):
            sketch = self.sketch()
            for i in range(4):
                sketch.addGeometry(circle(V(11.3 * i, 3.7 * i, 0), 4), False)
            sketch.addConstraint([C("Equal", i, i + 1) for i in range(3)])
            sketch.renameConstraint(sketch.addConstraint(C("Radius", 0, 4.0)), "r")
            self.repeat(sketch, *pairs)
            self.change(sketch, "r", 5, lambda: sketch.Geometry[3].Radius)

    def mirrored(self):
        """Line 0 the slanted axis; lines 1 and 2 mirrored about it by their ends, 1 dimensioned"""
        sketch = self.sketch()
        sketch.addGeometry(Part.LineSegment(at(0, -20), at(0, 20)), True)
        for side in (1, -1):
            sketch.addGeometry(Part.LineSegment(at(5 * side, 0), at(12 * side, 6)), False)
        sketch.addConstraint([C("Symmetric", 1, 1, 2, 1, 0), C("Symmetric", 1, 2, 2, 2, 0)])
        sketch.renameConstraint(sketch.addConstraint(C("Distance", 1, math.hypot(7, 6))), "l")
        return sketch

    def testSymmetricWithTwoEqual(self):
        with self.subTest("lines"):
            sketch = self.mirrored()
            self.repeat(sketch, C("Equal", 1, 2), C("Equal", 2, 1))
            self.change(sketch, "l", 11, lambda: self.length(sketch, 2))
        with self.subTest("circles"):
            sketch = self.sketch()
            sketch.addGeometry(Part.LineSegment(at(0, -20), at(0, 20)), True)
            for side in (1, -1):
                sketch.addGeometry(circle(at(9 * side, 4), 3), False)
            sketch.addConstraint([C("Symmetric", 1, 3, 2, 3, 0), C("Equal", 1, 2)])
            sketch.renameConstraint(sketch.addConstraint(C("Radius", 1, 3.0)), "r")
            self.repeat(sketch, C("Equal", 2, 1))
            self.change(sketch, "r", 4, lambda: sketch.Geometry[2].Radius)

    def trimmed(self, turn):
        """A 40 x 20 rectangle crossed by two lines at 15 and 25; its bottom and top trimmed between
        them. Returns the sketch, the two bottom pieces and the two top ones"""
        sketch = self.rectangle(turn, 40.0, 20.0)
        for x in (15, 25):
            sketch.addGeometry(Part.LineSegment(at(x, -5, turn), at(x, 25, turn)), False)
        sketch.addConstraint([C("Perpendicular", 0, 4), C("Parallel", 4, 5)])
        for y, line in ((20, 2), (0, 0)):
            sketch.trim(line, at(20, y, turn))
        self.doc.recompute()
        self.assertEqual(sketch.GeometryCount, 8)

        def lying(y):
            found = []
            for index in range(sketch.GeometryCount):
                ends = [sketch.getPoint(index, p) - at(0, y, turn) for p in (1, 2)]
                if all(abs(e.y * math.cos(turn) - e.x * math.sin(turn)) < 1e-6 for e in ends):
                    found.append(index)
            return found

        bottom, top = lying(0), lying(20)
        self.assertEqual((len(bottom), len(top)), (2, 2))
        return sketch, bottom, top

    def testTrimmedPieces(self):
        repeats = {
            "pieces of one line": lambda bottom, top: C("Parallel", bottom[0], bottom[1]),
            "bottom and top": lambda bottom, top: C("Parallel", bottom[0], top[0]),
            "piece and cutter": lambda bottom, top: C("Perpendicular", bottom[1], 5),
            "collinear again": lambda bottom, top: C("Tangent", bottom[0], bottom[1]),
        }
        for turn in (0.0, TURN):
            for name, constraint in repeats.items():
                with self.subTest(turn=turn, repeat=name):
                    sketch, bottom, top = self.trimmed(turn)
                    self.repeat(sketch, constraint(bottom, top))

    def testRepeatInAConflictingSketch(self):
        """The top dimensioned 22 against the bottom's 20, then a repeat added: the conflict still
        names the 22 and nothing moves; the 22 deleted, the repeat is quiet, still nothing moved"""
        for constraint in (C("Parallel", 0, 2), C("Equal", 0, 2), C("Distance", 2, 20.0)):
            with self.subTest(repeat=constraint.Type):
                sketch = self.rectangle()
                before = self.places(sketch)
                wrong = sketch.addConstraint(C("Distance", 2, 22.0))
                self.doc.recompute()
                sketch.addConstraint(constraint)
                self.doc.recompute()
                self.assertIn(wrong + 1, sketch.ConflictingConstraints)
                self.assertIn("Warning", sketch.State)
                self.assertPlaces(sketch, before)
                sketch.delConstraint(wrong)
                self.doc.recompute()
                self.assertQuiet(sketch)
                self.assertPlaces(sketch, before)

    def testRepeatToExternalGeometry(self):
        """A line 5 from a box's 40 long bottom edge, and one on the edge's ends; the box then
        made longer: the repeats stay quiet and the line follows"""
        for turn in (0.0, 23.0):
            for name in ("parallel again", "the other end's distance", "on the edge"):
                with self.subTest(turn=turn, repeat=name):
                    box = self.doc.addObject("Part::Box", "Box")
                    box.Length, box.Width, box.Height = 40, 30, 10
                    box.Placement = App.Placement(V(), App.Rotation(V(0, 0, 1), turn))
                    sketch = self.sketch()
                    edge = next(
                        i
                        for i, e in enumerate(box.Shape.Edges, 1)
                        if abs(e.Length - 40) < 1e-6
                        and all(abs(v.Z) < 1e-9 for v in e.Vertexes)
                    )
                    sketch.addExternal(box.Name, f"Edge{edge}")
                    self.doc.recompute()
                    held = sketch.ExternalGeo[2]
                    start, along = held.StartPoint, held.EndPoint - held.StartPoint
                    side = V(-along.y, along.x, 0).normalize() * 5
                    if name == "on the edge":
                        line = sketch.addGeometry(Part.LineSegment(start, start + along), False)
                        sketch.addConstraint([C("Coincident", line, p, -3, p) for p in (1, 2)])
                        extra = [C("Parallel", line, -3), C("Equal", line, -3)]
                    else:
                        line = sketch.addGeometry(
                            Part.LineSegment(start + along * 0.1 + side, start + along * 0.8 + side),
                            False,
                        )
                        sketch.addConstraint([C("Parallel", line, -3), C("Distance", line, 1, -3, 5.0)])
                        extra = [
                            C("Parallel", -3, line)
                            if name == "parallel again"
                            else C("Distance", line, 2, -3, 5.0)
                        ]
                    self.repeat(sketch, *extra)
                    box.Length = 44
                    self.doc.recompute()
                    self.assertQuiet(sketch)
                    if name == "on the edge":
                        self.assertAlmostEqual(self.length(sketch, line), 44, delta=1e-6)


if __name__ == "__main__":
    unittest.main()
