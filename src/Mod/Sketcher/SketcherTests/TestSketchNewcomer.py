# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1455): a constraint the user has just added moves the entity Onshape moves, by
Onshape's motion for its type, and holds the rest (notes/onshape-facts.md SF-B1 to SF-B5, GS9;
notes/sketcher-constraint-ladder-1455.md). The same constraint from a script, and every other solve,
is as before. Designed geometry: the expected places are worked out from the drawn lines."""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
EXACT = 1e-9  # what must not move
SOLVED = 1e-6  # where the moved line is put


class TestSketchNewcomer(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchNewcomer")
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # helpers

    def line(self, a, b, sketch=None):
        return (sketch or self.sk).addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)), False)

    def circle(self, centre, radius, sketch=None):
        circle = Part.Circle(V(*centre, 0), V(0, 0, 1), radius)
        return (sketch or self.sk).addGeometry(circle, False)

    def point(self, at, sketch=None):
        return (sketch or self.sk).addGeometry(Part.Point(V(*at, 0)), False)

    @staticmethod
    def places(sketch):
        """Each line's ends, circle's centre and radius and point's place, as they are."""
        places = []
        for g in sketch.Geometry:
            if g.TypeId == "Part::GeomLineSegment":
                places.append((g.StartPoint.x, g.StartPoint.y, g.EndPoint.x, g.EndPoint.y))
            elif g.TypeId == "Part::GeomCircle":
                places.append((g.Center.x, g.Center.y, g.Radius))
            elif g.TypeId == "Part::GeomPoint":
                places.append((g.X, g.Y))
        return places

    def assertPlace(self, geo, expected, tolerance=SOLVED):
        place = self.places(self.sk)[geo]
        self.assertEqual(len(place), len(expected))
        off = max(abs(a - b) for a, b in zip(place, expected))
        self.assertLess(off, tolerance, "{} at {}, expected {}".format(geo, place, expected))

    def assertLine(self, geo, a, b, tolerance=SOLVED):
        g = self.sk.Geometry[geo]
        for point, expected in ((g.StartPoint, a), (g.EndPoint, b)):
            self.assertLess(
                (point - V(*expected, 0)).Length,
                tolerance,
                "line {} at {}, expected {} to {}".format(geo, self.places(self.sk)[geo], a, b),
            )

    def assertAsFromAScript(self, build, constraint, moves=True):
        """The user's constraint gives the script's result to the bit, over two like sketches."""
        script = self.doc.addObject("Sketcher::SketchObject", "Script")
        results = []
        for sketch, add in ((script, "addConstraint"), (self.sk, "addConstraintAsUser")):
            build(sketch)
            sketch.solve()
            drawn = self.places(sketch)
            getattr(sketch, add)(C(*constraint))
            results.append((sketch.solve(), self.places(sketch), sketch.ConflictingConstraints))
        self.assertEqual(results[0], results[1])
        if moves:
            self.assertNotEqual(results[1][1], drawn, "the case must move something")

    # one line: the start stays, the length is kept (SF-B1)

    def testHorizontalTurnsAboutTheStart(self):
        # drawn to the right, then to the left: the nearer sense, so neither line turns over
        for start, end, sign in (((0, 0), (20, 6), 1), ((50, 6), (30, 0), -1)):
            geo = self.line(start, end)
            self.sk.addConstraintAsUser(C("Horizontal", geo))
            self.assertLine(geo, start, (start[0] + sign * math.hypot(20, 6), start[1]))

    def testVerticalTurnsAboutTheStart(self):
        geo = self.line((70, 0), (76, 20))
        self.sk.addConstraintAsUser(C("Vertical", geo))
        self.assertLine(geo, (70, 0), (70, math.hypot(6, 20)))

    # two lines: the later one moves, in either pick order (SF-B2, GS9)

    def testParallelTurnsTheLaterLineAboutItsStart(self):
        for swap in (False, True):
            older = self.line((0, 30), (20, 30))
            later = self.line((0, 40), (20, 46))
            pair = (later, older) if swap else (older, later)
            self.sk.addConstraintAsUser(C("Parallel", *pair))
            self.assertLine(older, (0, 30), (20, 30), EXACT)
            self.assertLine(later, (0, 40), (math.hypot(20, 6), 40))

    def testParallelKeepsTheNearerSense(self):
        older = self.line((0, 30), (20, 30))
        later = self.line((20, 46), (0, 40))
        self.sk.addConstraintAsUser(C("Parallel", older, later))
        self.assertLine(later, (20, 46), (20 - math.hypot(20, 6), 46))

    def testPerpendicularTurnsTheLaterLineAboutTheCrossing(self):
        # B runs through (0, 31) at 3 in 10: it crosses A's line, y = 30, at x = -10/3
        older = self.line((30, 30), (50, 30))
        later = self.line((30, 40), (50, 46))
        self.sk.addConstraintAsUser(C("Perpendicular", older, later))
        x = -10 / 3
        near_end, far_end = math.hypot(30 - x, 10), math.hypot(50 - x, 16)
        self.assertLine(older, (30, 30), (50, 30), EXACT)
        self.assertLine(later, (x, 30 + near_end), (x, 30 + far_end))

    def testPerpendicularAtACornerTurnsAboutTheCorner(self):
        older = self.line((0, 0), (20, 0))
        later = self.line((20, 0), (35, 12))
        self.sk.addConstraint(C("Coincident", older, 2, later, 1))
        self.sk.addConstraintAsUser(C("Perpendicular", older, later))
        self.assertLine(older, (0, 0), (20, 0), EXACT)
        self.assertLine(later, (20, 0), (20, math.hypot(15, 12)))

    # Equal: the longer line takes the shorter's length, its start stays (GS9)

    def testEqualShortensTheLongerLine(self):
        for swap in (False, True):
            longer = self.line((0, 0), (12, 16))
            shorter = self.line((0, 30), (10, 30))
            pair = (shorter, longer) if swap else (longer, shorter)
            self.sk.addConstraintAsUser(C("Equal", *pair))
            self.assertLine(shorter, (0, 30), (10, 30), EXACT)
            self.assertLine(longer, (0, 0), (6, 8))

    def testEqualLengthensTheShorterWhenTheLongerHasADimension(self):
        # SF-B3
        longer = self.line((0, 0), (20, 0))
        shorter = self.line((0, 10), (6, 18))
        self.sk.addConstraint(C("Distance", longer, 20.0))
        self.sk.addConstraintAsUser(C("Equal", longer, shorter))
        self.assertLine(longer, (0, 0), (20, 0), EXACT)
        self.assertLine(shorter, (0, 10), (12, 26))

    # circles and points

    def testEqualCirclesChangeTheLaterOne(self):
        # GS9: the later one, larger or smaller, in either pick order; its centre stays
        for radii in ((3, 6), (6, 3)):
            for swap in (False, True):
                older = self.circle((0, 0), radii[0])
                later = self.circle((20, 0), radii[1])
                pair = (later, older) if swap else (older, later)
                self.sk.addConstraintAsUser(C("Equal", *pair))
                self.assertPlace(older, (0, 0, radii[0]), EXACT)
                self.assertPlace(later, (20, 0, radii[0]))

    def testTangentShiftsTheLaterCircleSquareToTheLine(self):
        # GS9; the line at 3-4-5, the centre 10 from it on one side, then on the other
        for side in (1, -1):
            line = self.line((0, 0), (40, 30))
            circle = self.circle((20 - 6 * side, 15 + 8 * side), 4)
            pair = (line, circle) if side > 0 else (circle, line)
            self.sk.addConstraintAsUser(C("Tangent", *pair))
            self.assertPlace(line, (0, 0, 40, 30), EXACT)
            self.assertPlace(circle, (20 - 2.4 * side, 15 + 3.2 * side, 4))

    def testTangentShiftsACircleThatCutsTheLine(self):
        # the centre 1 from the line: it goes out to the radius on its own side
        line = self.line((0, 0), (30, 0))
        circle = self.circle((15, 1), 5)
        self.sk.addConstraintAsUser(C("Tangent", line, circle))
        self.assertPlace(line, (0, 0, 30, 0), EXACT)
        self.assertPlace(circle, (15, 5, 5))

    def testTangentShiftsTheLineToAHeldCircleWithADiameter(self):
        # SF-B5: the line at 3-4-5, 10 from the origin's circle of radius 4, shifts 6. The foot is off
        # the line's middle: at the middle the plain solve doesn't turn the line either
        line = self.line((-14, 2), (10, 20))
        circle = self.circle((0, 0), 4)
        self.sk.addConstraint([C("Coincident", circle, 3, -1, 1), C("Diameter", circle, 8.0)])
        self.sk.addConstraintAsUser(C("Tangent", line, circle))
        self.assertPlace(circle, (0, 0, 4), EXACT)
        self.assertPlace(line, (-14 + 3.6, 2 - 4.8, 10 + 3.6, 20 - 4.8))

    def testCoincidentMovesTheRightHandPoint(self):
        # GS9: in either pick order, whichever was made first
        for left_first in (True, False):
            for swap in (False, True):
                left, right = (0, 0), (10, 3)
                one = self.point(left if left_first else right)
                two = self.point(right if left_first else left)
                pair = (two, one) if swap else (one, two)
                self.sk.addConstraintAsUser(C("Coincident", pair[0], 1, pair[1], 1))
                self.assertPlace(one, left)
                self.assertPlace(two, left)

    def testAPointDropsSquareOntoTheLine(self):
        # SF-B4; the second one beyond the line's end, onto the line produced
        for along in (20, 60):
            line = self.line((0, 0), (40, 30))
            foot = (0.8 * along, 0.6 * along)
            point = self.point((foot[0] - 3, foot[1] + 4))
            self.sk.addConstraintAsUser(C("PointOnObject", point, 1, line))
            self.assertPlace(line, (0, 0, 40, 30), EXACT)
            self.assertPlace(point, foot)

    def testCirclesAndPointsNoFactCoversAreAsBefore(self):
        def held(sketch):  # the later circle has the size, so it can't take the other's
            self.circle((0, 0), 3, sketch)
            self.circle((20, 0), 6, sketch)
            sketch.addConstraint(C("Radius", 1, 6.0))

        def tied(sketch):  # held, but no dimension gives the circle its size: the line has no pose
            self.line((0, 0), (30, 2), sketch)
            self.circle((15, 9), 5, sketch)
            sketch.addConstraint([C("DistanceX", 1, 3, 15.0), C("DistanceY", 1, 3, 9.0)])

        def later_line(sketch):
            self.circle((15, 8), 5, sketch)
            self.line((0, 0), (30, 2), sketch)

        def centred(sketch):  # neither side is the nearer
            self.line((0, 0), (30, 0), sketch)
            self.circle((15, 0), 5, sketch)

        def blocked(sketch):
            two_circles(sketch)
            sketch.addConstraint(C("Block", 1))

        def two_circles(sketch):
            self.circle((0, 0), 3, sketch)
            self.circle((20, 0), 6, sketch)

        def above(sketch):  # neither point is the right-hand one
            self.point((5, 0), sketch)
            self.point((5, 8), sketch)

        def ends(sketch):
            self.line((0, 0), (20, 0), sketch)
            self.line((25, 3), (40, 20), sketch)

        for build, constraint in (
            (held, ("Equal", 0, 1)),
            (blocked, ("Equal", 0, 1)),
            (tied, ("Tangent", 0, 1)),
            (later_line, ("Tangent", 0, 1)),
            (centred, ("Tangent", 0, 1)),
            (two_circles, ("Tangent", 0, 1)),
            (above, ("Coincident", 0, 1, 1, 1)),
            (ends, ("Coincident", 0, 2, 1, 1)),
            (ends, ("PointOnObject", 1, 1, 0)),
        ):
            with self.subTest(build=build.__name__, constraint=constraint):
                self.sk = self.doc.addObject("Sketcher::SketchObject", "User")
                self.assertAsFromAScript(build, constraint, moves=build is not centred)

    # what a placed line brings along

    def testAReferenceDimensionReadsTheNewValue(self):
        older = self.line((0, 0), (20, 0))
        later = self.line((0, 10), (3, 14))
        angle = self.sk.addConstraint(C("Angle", older, 1, later, 1, math.atan2(4, 3)))
        height = self.sk.addConstraint(C("DistanceY", later, 1, later, 2, 4.0))
        self.sk.setDriving(angle, False)
        self.sk.setDriving(height, False)
        self.sk.addConstraintAsUser(C("Perpendicular", older, later))
        self.assertAlmostEqual(self.sk.Constraints[height].Value, 5.0, delta=SOLVED)
        self.assertAlmostEqual(self.sk.Constraints[angle].Value, math.pi / 2, delta=SOLVED)

    # today's solve, to the bit

    def testAScriptIsAsBefore(self):
        # the plain solve shares the motion: the older line turns as well
        older = self.line((0, 30), (20, 30))
        later = self.line((0, 40), (20, 46))
        self.sk.addConstraint(C("Parallel", older, later))
        g = self.sk.Geometry[older]
        self.assertGreater(abs(g.StartPoint.y - g.EndPoint.y), 0.1)

    def testATiedMoverIsAsBefore(self):
        # a closed quadrilateral: the pose would open its corners, and no fact says who gives
        def quad(sketch):
            corners = [(0, 0), (20, 1), (21, 11), (1, 12)]
            for i in range(4):
                self.line(corners[i], corners[(i + 1) % 4], sketch)
            sketch.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])

        self.assertAsFromAScript(quad, ("Parallel", 0, 2))

    def testATiedLongerLineIsAsBefore(self):
        # as SF-B3, but the longer line is only tied, with no dimension
        def build(sketch):
            for a, b in (((0, 0), (20, 0)), ((0, 10), (6, 18)), ((20, 0), (20, 9))):
                self.line(a, b, sketch)
            sketch.addConstraint([C("Coincident", 0, 2, 2, 1), C("Vertical", 2)])

        self.assertAsFromAScript(build, ("Equal", 0, 1))

    def testABlockedMoverIsAsBefore(self):
        def build(sketch):
            self.line((0, 30), (20, 30), sketch)
            self.line((0, 40), (20, 46), sketch)
            sketch.addConstraint(C("Block", 1))

        self.assertAsFromAScript(build, ("Parallel", 0, 1))

    def testAMoverHeldAtBothEndsIsAsBefore(self):
        def build(sketch):
            self.line((0, 30), (20, 30), sketch)
            self.line((0, 40), (20, 46), sketch)
            for pos, (x, y) in ((1, (0, 40)), (2, (20, 46))):
                if x:
                    sketch.addConstraint(C("DistanceX", 1, pos, x))
                else:
                    sketch.addConstraint(C("PointOnObject", 1, pos, -2))
                sketch.addConstraint(C("DistanceY", 1, pos, y))

        self.assertAsFromAScript(build, ("Parallel", 0, 1))

    def testAConflictIsAsBefore(self):
        def build(sketch):
            self.line((0, 0), (20, 0), sketch)
            self.line((0, 10), (20, 16), sketch)
            sketch.addConstraint([C("Horizontal", 0), C("Angle", 1, math.atan2(6, 20))])

        self.assertAsFromAScript(build, ("Parallel", 0, 1), moves=False)

    def testAPoseThatIsNotDefinedIsAsBefore(self):
        def pair(end):
            def build(sketch):
                self.line((0, 0), (20, 0), sketch)
                self.line((0, 10), end, sketch)

            return build

        # Perpendicular drawn parallel has no crossing, Parallel drawn square no smaller angle
        self.assertAsFromAScript(pair((20, 10)), ("Perpendicular", 0, 1), moves=False)
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Second")
        self.assertAsFromAScript(pair((0, 30)), ("Parallel", 0, 1), moves=False)

    def testPerpendicularAMicroradianFromParallelIsNotThrownFar(self):
        # lines an earlier solve made parallel: they cross 10 km away
        self.line((0, 0), (20, 0))
        self.line((0, 10), (20, 10 + 2e-5))
        self.sk.addConstraintAsUser(C("Perpendicular", 0, 1))
        for place in self.places(self.sk):
            self.assertLess(max(abs(x) for x in place), 1000)

    def testPerpendicularWithAFarCrossingIsAsBefore(self):
        # three degrees apart, 30 apart: they cross 570 away, more than ten times their length
        def build(sketch):
            self.line((0, 0), (40, 0), sketch)
            self.line((0, 30), (40, 30 + 40 * math.tan(math.radians(3))), sketch)

        self.assertAsFromAScript(build, ("Perpendicular", 0, 1))

    def testARefusalAfterTheSolverRanIsAsBefore(self):
        # a corner drawn 5e-6 open, under the error bar: the pose passes the check of the errors, and
        # the solver, run from it, closes the corner, so it did move something
        def build(sketch):
            self.line((0, 0), (20, 0), sketch)
            self.line((0, 10), (12, 26), sketch)
            self.line((60, 10), (80, 13), sketch)
            self.line((80 + 5e-6, 13), (90, 40), sketch)
            sketch.addConstraint([C("Coincident", 2, 2, 3, 1)])

        script = self.doc.addObject("Sketcher::SketchObject", "Script")
        for sketch, add in ((script, "addConstraint"), (self.sk, "addConstraintAsUser")):
            build(sketch)
            getattr(sketch, add)(C("Parallel", 0, 1))
        self.assertEqual(self.places(self.sk), self.places(script))

    # large sketches, external lines

    def testFourMetresOblique(self):
        def at(origin, angle, along):
            angle = math.radians(angle)
            return origin[0] + along * math.cos(angle), origin[1] + along * math.sin(angle)

        for kind, turned in (("Parallel", 37), ("Perpendicular", 127)):
            with self.subTest(kind=kind):
                corner = (1234.5, 987.6)
                older = self.line(corner, at(corner, 37, 4000))
                later = self.line(corner, at(corner, 37 + 62 if turned > 90 else 48, 3900))
                self.sk.addConstraintAsUser(C(kind, older, later))
                self.assertLine(older, corner, at(corner, 37, 4000), EXACT)
                self.assertLine(later, corner, at(corner, turned, 3900))

    def testAnExternalLineIsNoPartner(self):
        # no fact yet says how a line moves to the model's edge: as before
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()

        def build(sketch):
            self.doc.recompute()
            sketch.addExternal(box.Name, "Edge4")
            self.line((0, 40), (20, 46), sketch)

        self.assertAsFromAScript(build, ("Parallel", 0, -3), moves=False)

    # one act, one solve

    def testTheNextSolvesAreAsBefore(self):
        # the user's Parallel, then a second from a script: only the first is placed
        script = self.doc.addObject("Sketcher::SketchObject", "Script")
        self.line((0, 30), (20, 30))
        self.line((0, 40), (20, 46))
        self.line((0, 60), (20, 70))
        self.sk.addConstraintAsUser(C("Parallel", 0, 1))
        placed = self.places(self.sk)
        self.doc.recompute()
        self.sk.solve()
        self.assertEqual(self.places(self.sk), placed, "Expected the recompute to move nothing")
        for g in self.sk.Geometry:
            script.addGeometry(g, False)
        script.addConstraint([C("Parallel", 0, 1)])
        script.solve()
        for sketch in (self.sk, script):
            sketch.addConstraint(C("Parallel", 1, 2))
        self.assertEqual(self.places(self.sk), self.places(script))

    def testUndoAndRedo(self):
        self.doc.UndoMode = 1
        self.doc.openTransaction("Lines")
        self.line((0, 30), (20, 30))
        self.line((0, 40), (20, 46))
        self.doc.commitTransaction()
        self.doc.recompute()
        drawn = self.places(self.sk)
        self.doc.openTransaction("Parallel")
        self.sk.addConstraintAsUser(C("Parallel", 0, 1))
        self.doc.commitTransaction()
        placed = self.places(self.sk)
        self.assertNotEqual(placed, drawn)
        self.doc.undo()
        self.assertEqual(self.places(self.sk), drawn)
        self.doc.redo()
        self.assertEqual(self.places(self.sk), placed)
        self.doc.recompute()
        self.assertEqual(self.places(self.sk), placed)

    def testOnlyOneConstraintIsTaken(self):
        self.line((0, 0), (20, 0))
        with self.assertRaises(TypeError):
            self.sk.addConstraintAsUser([C("Horizontal", 0)])
        with self.assertRaises(IndexError):
            self.sk.addConstraintAsUser(C("Horizontal", 7))
