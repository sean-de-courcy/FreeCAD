# SPDX-License-Identifier: LGPL-2.1-or-later

"""What a failed solve tells the user (FreeCAD-CH, ops#1583).

The sketch solves in several attempts: one solver after the other, and again with constraints left out.
An attempt whose result draws a line or an arc of no size is rejected. That is the sketch's own business
and goes to the log; the user gets one message about the constraint in conflict, at the recompute.

The figure is an L-shaped outline, level and upright, 40 x 30 with arms 10 and 15 wide. Level and
upright sides made parallel contradict each other: the shortest way out is a side of no length."""

import math
import os
import re
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
# the solvers by name, and OCCT's refusal of what they found
INTERNAL = ("solver", "BFGS", "DogLeg", "LevenbergMarquardt", "build geometry")
REJECTED = "Invalid solution from"
CORNERS = ((0, 0), (40, 0), (40, 10), (15, 10), (15, 30), (0, 30))


class TestSketchQuietSolvers(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchQuietSolvers")
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def said(self, action, log=False):
        """The lines `action()` prints as warnings and errors, what the notification area shows; with
        `log`, the log's lines too. Read from the console observer (stderr), which FreeCADCmd has."""
        if "Console" not in App.Console.GetObservers():
            if App.GuiUp:
                self.skipTest("no console observer to catch the messages (the GUI)")
            self.fail("no console observer to catch the messages")
        wanted = {"Wrn": True, "Err": True, "Log": log}
        before = {kind: App.Console.GetStatus("Console", kind) for kind in wanted}
        saved = os.dup(2)
        with tempfile.TemporaryFile() as caught:
            for kind, status in wanted.items():
                App.Console.SetStatus("Console", kind, status)
            os.dup2(caught.fileno(), 2)
            try:
                action()
            finally:
                os.dup2(saved, 2)
                os.close(saved)
                for kind, status in before.items():
                    App.Console.SetStatus("Console", kind, bool(status))
            caught.seek(0)
            text = caught.read().decode("utf-8", "replace")
        text = re.sub("\033\\[[0-9;]*m", "", text)  # the observer's colours, in a terminal
        return [line for line in text.splitlines() if line.strip()]

    def outline(self, dimensions=0):
        """The outline, with the first `dimensions` of its four"""
        points = [V(x, y, 0) for x, y in CORNERS]
        count = len(points)
        for i in range(count):
            line = Part.LineSegment(points[i], points[(i + 1) % count])
            self.sk.addGeometry(line, False)
        self.sk.addConstraint([C("Coincident", i, 2, (i + 1) % count, 1) for i in range(count)])
        self.sk.addConstraint([C("Vertical" if i % 2 else "Horizontal", i) for i in range(count)])
        self.sk.addConstraint(C("Coincident", 0, 1, -1, 1))
        for line, length in ((0, 40.0), (1, 10.0), (3, 20.0), (4, 15.0))[:dimensions]:
            self.sk.addConstraint(C("Distance", line, length))
        self.doc.recompute()
        self.assertEqual(self.sk.State, ["Up-to-date"])

    def assertAsDrawn(self):
        for line, (x, y) in zip(self.sk.Geometry, CORNERS):
            self.assertLess((line.StartPoint - V(x, y, 0)).Length, 1e-6)

    def assertNamesTheConflict(self, lines, number):
        """One message, that of the sketch: what is wrong and which constraint to remove"""
        text = "\n".join(lines)
        self.assertEqual(text.count("Sketch could not be solved"), 1, text)
        self.assertIn(f"Remove the following conflicting constraint: {number}", text)
        for word in INTERNAL:
            self.assertNotIn(word, text)
        self.assertEqual(len(lines), 2, text)

    def testAConflictIsOneMessage(self):
        """A level and an upright side made parallel: nothing at the edit (the panel says it), one
        message at the recompute, and no solver's name in either"""
        for dimensions in (0, 1):
            for one, other in ((0, 1), (2, 3)):
                with self.subTest(dimensions=dimensions, sides=(one, other)):
                    self.sk.deleteAllGeometry()
                    self.outline(dimensions)
                    parallel = []
                    add = lambda: parallel.append(self.sk.addConstraint(C("Parallel", one, other)))
                    self.assertEqual(self.said(add), [])
                    self.assertNotEqual(self.sk.solve(), 0)
                    self.assertNamesTheConflict(self.said(self.doc.recompute), parallel[0] + 1)
                    self.assertIn("could not be solved", self.sk.getStatusString())
                    self.assertIn("Warning", self.sk.State)
                    self.assertAsDrawn()

    def testTheLogHasTheRejectedAttempts(self):
        """They are still there for a developer, in the log. In one of the figures at least: which
        solver ends on no length exactly is a matter of the last digit"""
        lines = []
        for one, other in ((0, 1), (2, 3)):
            for dimensions in (0, 1):
                self.sk.deleteAllGeometry()
                self.outline(dimensions)
                add = lambda: self.sk.addConstraint(C("Parallel", one, other))
                lines += self.said(add, log=True)
        self.assertTrue(any(REJECTED in line for line in lines), lines)
        self.assertTrue(any("build geometry" in line for line in lines), lines)

    def testASavedConflictOpensQuietly(self):
        """Opened and recomputed: the mark in the tree tells it, no solver does"""
        self.outline(1)
        self.sk.addConstraint(C("Parallel", 0, 1))
        self.doc.recompute()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "conflict.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)

            def reopen():
                self.doc = App.openDocument(path)

            lines = self.said(reopen)
            self.sk = self.doc.Sketch
            self.sk.touch()
            lines += self.said(self.doc.recompute)
            text = "\n".join(lines)
            for word in INTERNAL:
                self.assertNotIn(word, text)
            self.assertIn("Sketch could not be solved", self.sk.getStatusString())
            self.assertAsDrawn()

    def testAValueNoTriangleMeetsIsOneMessage(self):
        """Sides 30, 27 and 24, the first set to 60 by an expression: one message at the recompute"""
        corners = [V(0, 0, 0), V(30, 0, 0), V(12, 20, 0)]
        for i in range(3):
            self.sk.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 3]), False)
        self.sk.addConstraint([C("Coincident", i, 2, (i + 1) % 3, 1) for i in range(3)])
        self.sk.addConstraint([C("Coincident", 0, 1, -1, 1), C("Horizontal", 0)])
        first = self.sk.addConstraint(C("Distance", 0, 30.0))
        self.sk.addConstraint(C("Distance", 1, 27.0))
        self.sk.addConstraint(C("Distance", 2, 24.0))
        source = self.doc.addObject("App::FeaturePython", "Source")
        source.addProperty("App::PropertyFloat", "Side")
        source.Side = 30.0
        self.sk.setExpression(f"Constraints[{first}]", "Source.Side")
        self.doc.recompute()
        self.assertEqual(self.sk.State, ["Up-to-date"])
        source.Side = 60.0
        self.assertNamesTheConflict(self.said(self.doc.recompute), first + 1)

    # ---- ops#1585: the last solve of all fails
    RADIUS = 4000.0
    POSTS = 64  # with the arc's angle one value more than the sketch tries to put back one at a time

    def arcAndPosts(self):
        """An arc of 270 degrees with a line from its end to the circle's point at 72 degrees, and upright
        posts. One sheet has the arc's angle and the height of all the posts. At 72 degrees, which the
        solver reaches only in steps, the line has no length"""
        at = lambda degrees: V(math.cos(math.radians(degrees)), math.sin(math.radians(degrees)), 0) * self.RADIUS
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "20 mm")
        sheet.set("A2", "270 deg")
        circle = Part.Circle(V(0, 0, 0), V(0, 0, 1), self.RADIUS)
        geometry = [Part.ArcOfCircle(circle, 0, math.radians(270)), Part.LineSegment(at(270), at(72))]
        constraints = [
            C("Coincident", 0, 3, -1, 1),
            C("PointOnObject", 0, 1, -1),
            C("Radius", 0, self.RADIUS),
            C("Coincident", 1, 1, 0, 2),
            C("DistanceX", -1, 1, 1, 2, at(72).x),
            C("DistanceY", -1, 1, 1, 2, at(72).y),
            C("Angle", 0, math.radians(270)),
        ]
        cells = {6: "Sheet.A2"}
        for post in range(2, self.POSTS + 2):
            x = 10.0 * post
            geometry.append(Part.LineSegment(V(x, 0, 0), V(x, 20, 0)))
            constraints += [C("Vertical", post), C("PointOnObject", post, 1, -1), C("DistanceX", -1, 1, post, 1, x)]
            cells[len(constraints)] = "Sheet.A1"
            constraints.append(C("Distance", post, 20.0))
        self.sk.addGeometry(geometry)
        self.sk.addConstraint(constraints)
        self.doc.recompute()
        for index, cell in cells.items():
            self.sk.setExpression(f"Constraints[{index}]", cell)
        self.doc.recompute()
        self.assertEqual(self.sk.State, ["Up-to-date"])
        self.assertArcAndPosts(270, 20)

    def setSheet(self, degrees, height):
        self.doc.Sheet.set("A1", f"{height} mm")
        self.doc.Sheet.set("A2", f"{degrees} deg")

    def assertArcAndPosts(self, degrees, height):
        arc = self.sk.Geometry[0]
        self.assertAlmostEqual(math.degrees(arc.LastParameter - arc.FirstParameter), degrees, 6)
        for post in self.sk.Geometry[2:]:
            self.assertAlmostEqual(post.length(), height, 6)

    def testAFailedLastSolveIsOneError(self):
        """The sketch stays as drawn and is marked as failed, at the edit and at each recompute after it"""
        self.arcAndPosts()
        self.setSheet(72, 30)
        for again in (False, True):
            with self.subTest(again=again):
                if again:
                    self.sk.touch()
                lines = self.said(self.doc.recompute)
                self.assertEqual(len(lines), 1, lines)
                self.assertIn("Solving the sketch failed", lines[0])
                self.assertIn("Invalid", self.sk.State)
                self.assertArcAndPosts(270, 20)
        self.assertEqual(self.sk.solve(), -1)

    def testAfterAFailedLastSolveAnotherValueIsTaken(self):
        """80 degrees too is reached only in steps, from the values that the drawing still has"""
        self.arcAndPosts()
        self.setSheet(72, 30)
        self.doc.recompute()
        self.setSheet(80, 30)
        self.assertEqual(self.said(self.doc.recompute), [])
        self.assertEqual(self.sk.State, ["Up-to-date"])
        self.assertEqual(self.sk.solve(), 0)
        self.assertArcAndPosts(80, 30)

    def testADragOntoNoLengthIsQuiet(self):
        """A line's end dragged onto its other end, an arc's end onto its centre: nothing is said at
        each move of the mouse, whether the point is dragged or placed"""
        line = self.sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(20, 0, 0)), False)
        self.sk.addConstraint(C("Coincident", line, 1, -1, 1))
        circle = Part.Circle(V(50, 0, 0), V(0, 0, 1), 10)
        arc = self.sk.addGeometry(Part.ArcOfCircle(circle, 0, 1.5), False)
        self.doc.recompute()
        for geo, target in ((line, V(0, 0, 0)), (arc, V(50, 0, 0))):
            with self.subTest(geo=geo):
                self.assertEqual(self.said(lambda: self.sk.moveGeometry(geo, 2, target, False)), [])
                drag = lambda: self.sk.moveGeometries([(geo, 2)], target, False)
                self.assertEqual(self.said(drag), [])
