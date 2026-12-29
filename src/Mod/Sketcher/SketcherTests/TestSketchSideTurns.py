# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1590: a level or upright side with a fixed length keeps the way it was drawn after an edit, where a figure like that exists (notes/side-turns-round-1590.md)."""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-6

# the stair: bottom, right, lower level, step, top, left
WIDTH, HEIGHT, LEFT, STEP = 58.5, 37.0, 14.5, 4.5


def _stair(height, step=STEP):
    low = height - step
    return [(0, 0), (WIDTH, 0), (WIDTH, low), (LEFT, low), (LEFT, height), (0, height)]


class TestSketchSideTurns(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchSideTurns")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- helpers
    def _outline(self, points, lengths, height, signed=()):
        """lengths: the sides with a plain Distance; signed: those with a DistanceX or DistanceY.
        Side 4 is held by its distance from the origin, named Height"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        n = len(points)
        ends = [(points[i], points[(i + 1) % n]) for i in range(n)]
        sk.addGeometry([Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in ends])
        constraints = [C("Coincident", i, 2, (i + 1) % n, 1) for i in range(n)]
        constraints.append(C("Coincident", 0, 1, -1, 1))
        level = [abs(a[1] - b[1]) < 1e-9 for a, b in ends]
        constraints += [C("Horizontal" if level[i] else "Vertical", i) for i in range(n)]
        for i in lengths:
            constraints.append(C("Distance", i, (V(*ends[i][0]) - V(*ends[i][1])).Length))
        for i in signed:
            a, b = ends[i]
            along = b[0] - a[0] if level[i] else b[1] - a[1]
            first, last = (1, 2) if along > 0 else (2, 1)
            kind = "DistanceX" if level[i] else "DistanceY"
            constraints.append(C(kind, i, first, i, last, abs(along)))
        sk.addConstraint(constraints)
        sk.renameConstraint(sk.addConstraint(C("Distance", -1, 1, 4, height)), "Height")
        self.doc.recompute()
        self._assertFigure(sk, points)
        return sk

    def _set(self, sk, value, name="Height", dof=0):
        sk.setDatum(name, App.Units.Quantity(value, App.Units.Length))
        # before any further solve: what the edit itself left
        self.assertEqual(sk.DoF, dof)
        self.assertEqual(sk.FullyConstrained, dof == 0)
        self.assertEqual(list(sk.RedundantConstraints), [])
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)

    def _assertFigure(self, sk, points, tol=TOL):
        got = [(g.StartPoint.x, g.StartPoint.y) for g in sk.Geometry]
        for i, (a, b) in enumerate(zip(got, points)):
            self.assertLess((V(*a) - V(*b)).Length, tol, f"corner {i}: {got}, expected {points}")

    # ---- the step stays as drawn
    def testStepStaysUpInOneEdit(self):
        for height in (24.0, 18.0, 10.0, 6.0):
            with self.subTest(height=height):
                sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
                self._set(sk, height)
                self._assertFigure(sk, _stair(height))

    def testStepStaysDown(self):
        """a step drawn downward (the left part is the lower one) stays downward"""
        sk = self._outline(_stair(HEIGHT, -STEP), (0, 2, 3), HEIGHT)
        for height in (60.0, 12.0, HEIGHT):
            self._set(sk, height)
            self._assertFigure(sk, _stair(height, -STEP))

    def testLevelStep(self):
        """the same figure on its side: the step is a level line"""

        def sideways(height):
            return [(y, x) for x, y in _stair(height)]

        sk = self._outline(sideways(HEIGHT), (0, 2, 3), HEIGHT)
        self._set(sk, 18.0)
        self._assertFigure(sk, sideways(18.0))

    def testMirroredStair(self):
        def mirrored(height):
            return [(-x, -y) for x, y in _stair(height)]

        sk = self._outline(mirrored(HEIGHT), (0, 2, 3), HEIGHT)
        self._set(sk, 18.0)
        self._assertFigure(sk, mirrored(18.0))

    def testThereAndBack(self):
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        for height in (10.0, HEIGHT, 6.0, 80.0, 18.0, HEIGHT):
            self._set(sk, height)
            self._assertFigure(sk, _stair(height))

    def testNextSolveMovesNothing(self):
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        self._set(sk, 18.0)
        self._assertFigure(sk, _stair(18.0))
        self.assertEqual(sk.Constraints[-2].Type, "Distance")
        before = [(g.StartPoint, g.EndPoint) for g in sk.Geometry]
        self.assertEqual(sk.solve(), 0)
        for (a, b), g in zip(before, sk.Geometry):
            self.assertEqual((a, b), (g.StartPoint, g.EndPoint))

    # ---- what has to stay as it is
    def testSmallEditIsUnchanged(self):
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        self._set(sk, 26.0)
        self._assertFigure(sk, _stair(26.0))

    def testSignedLengthsAreUnchanged(self):
        sk = self._outline(_stair(HEIGHT), (), HEIGHT, signed=(0, 2, 3))
        for height in (24.0, 6.0):
            self._set(sk, height)
            self._assertFigure(sk, _stair(height))

    def testNoFigureAsDrawn(self):
        """a total height under the step's: whichever side turns, the values hold and nothing is
        refused. No other side is turned to keep the step"""
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        self._set(sk, 3.0)
        self._assertFigure(sk, [(0, 0), (WIDTH, 0), (WIDTH, 7.5), (LEFT, 7.5), (LEFT, 3.0), (0, 3.0)])

    def testNewConstraintMayTurnASide(self):
        """a dimension just added to a rough drawing isn't an edit: as before"""
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        sk.delConstraint(sk.ConstraintCount - 1)
        self.doc.recompute()  # without it the new dimension takes the old one's place and counts as an edit
        sk.addConstraint(C("Distance", -1, 1, 4, 18.0))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self._assertFigure(sk, _stair(18.0, -STEP))

    def testUsedLineMayTurnASide(self):
        """no dimension was edited, the line that the top lies on moved: as before"""
        base = self.doc.addObject("Sketcher::SketchObject", "Base")
        base.addGeometry(Part.LineSegment(V(-20, HEIGHT, 0), V(90, HEIGHT, 0)))
        base.addConstraint([C("Horizontal", 0), C("DistanceX", 0, 1, -20.0), C("DistanceX", 0, 2, 90.0)])
        base.renameConstraint(base.addConstraint(C("DistanceY", 0, 1, HEIGHT)), "Level")
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        sk.delConstraint(sk.ConstraintCount - 1)
        sk.addExternal("Base", "Edge1")
        sk.addConstraint(C("PointOnObject", 4, 1, -3))
        self.doc.recompute()
        self._assertFigure(sk, _stair(HEIGHT))
        base.setDatum("Level", App.Units.Quantity(18.0, App.Units.Length))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self._assertFigure(sk, _stair(18.0, -STEP))

    # ---- what holds the side level
    def testHeldByParallelAndPerpendicular(self):
        """the step is upright only through the bottom line: solves as drawn, with or without ops#1590"""
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        kinds = {1: "Perpendicular", 2: "Parallel", 3: "Perpendicular", 4: "Parallel", 5: "Perpendicular"}
        for i in range(sk.ConstraintCount - 1, -1, -1):
            c = sk.Constraints[i]
            if c.Type in ("Horizontal", "Vertical") and c.First != 0:
                sk.delConstraint(i)
        sk.addConstraint([C(kind, 0, line) for line, kind in kinds.items()])
        self.doc.recompute()
        self._set(sk, 18.0)
        self._assertFigure(sk, _stair(18.0))

    def testRigidTriangleTurns(self):
        """a line drawn level but held by nothing level: the triangle turns by 95 degrees with its angle,
        and isn't taken mirrored to keep the line's direction"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        o, p, q = V(0, 0, 0), V(10, 0, 0), V(0, 100, 0)
        sk.addGeometry([Part.LineSegment(o, p), Part.LineSegment(o, q), Part.LineSegment(q, p)])
        sk.addConstraint(
            [
                C("Coincident", 0, 1, -1, 1),
                C("Coincident", 1, 1, 0, 1),
                C("Coincident", 2, 1, 1, 2),
                C("Coincident", 2, 2, 0, 2),
                C("Distance", 0, 10.0),
                C("Distance", 1, 100.0),
                C("Distance", 2, math.hypot(10.0, 100.0)),
            ]
        )
        sk.renameConstraint(sk.addConstraint(C("Angle", 1, math.pi / 2)), "Turn")
        self.doc.recompute()
        sk.setDatum("Turn", App.Units.Quantity(-5.0, App.Units.Angle))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        end = sk.Geometry[0].EndPoint
        turned = math.radians(-95.0)
        self.assertLess((end - V(10 * math.cos(turned), 10 * math.sin(turned), 0)).Length, 1e-5)

    # ---- the rest of the sketch and the file
    def testReferenceAndFreeGeometry(self):
        """a reference dimension shows the kept figure's value; a free line elsewhere doesn't move"""
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        free = sk.addGeometry(Part.LineSegment(V(100, 3, 0), V(117, 11, 0)))
        ref = sk.addConstraint(C("Distance", 1, HEIGHT - STEP))
        sk.setDriving(ref, False)
        self.doc.recompute()
        sk.setDatum("Height", App.Units.Quantity(18.0, App.Units.Length))
        self.assertAlmostEqual(sk.Constraints[ref].Value, 13.5, 6)
        self._assertFigure(sk, _stair(18.0))
        self.assertEqual(sk.Geometry[free].StartPoint, V(100, 3, 0))
        self.assertEqual(sk.Geometry[free].EndPoint, V(117, 11, 0))
        self.assertEqual(sk.DoF, 4)

    def testFirstEditAfterReopen(self):
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "stair.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path, True)
            sk = self.doc.getObject("Sketch")
            self._set(sk, 18.0)
            self._assertFigure(sk, _stair(18.0))

    def testTwoDimensionsByOneExpression(self):
        sk = self._outline(_stair(HEIGHT), (0, 2, 3), HEIGHT)
        sk.renameConstraint(7 + 6, "Width")
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=37 mm")
        sheet.setAlias("A1", "size")
        self.doc.recompute()
        sk.setExpression("Constraints.Height", "Sheet.size")
        sk.setExpression("Constraints.Width", "Sheet.size / 2 + 40 mm")
        self.doc.recompute()
        sheet.set("A1", "=18 mm")
        self.doc.recompute()
        width = 49.0
        self._assertFigure(
            sk, [(0, 0), (width, 0), (width, 13.5), (width - 44, 13.5), (width - 44, 18), (0, 18)]
        )
