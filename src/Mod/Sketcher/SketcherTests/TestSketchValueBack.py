# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1551): a value typed back gives the sketch back that it had at that value.

Every expected place is the drawing itself, or follows from the lengths. Lengths in mm."""

import math
import os
import tempfile
import unittest

import FreeCAD
import Part
import Sketcher

V = FreeCAD.Vector
C = Sketcher.Constraint


class TestSketchValueBack(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("SketchValueBack")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    # -- figures -----------------------------------------------------------------------------------

    def values(self, sketch, **named):
        """a VarSet whose values drive constraints: name=(constraint, value)"""
        self.vars = self.doc.addObject("App::VarSet", "Values")
        for name, (index, value) in named.items():
            self.vars.addProperty("App::PropertyLength", name)
            setattr(self.vars, name, value)
            sketch.setExpression(f"Constraints[{index}]", f"Values.{name}")
        self.doc.recompute()

    def chain(self):
        """three lines from the origin to the x axis, their lengths and the last point's place held: one
        free direction. Constraint 6 is the first length, 7 the place on the axis"""
        s = self.doc.addObject("Sketcher::SketchObject", "Chain")
        p, r = V(12, 16), V(40, 0)
        # 30 from p and 25 from r, above
        apart = (r - p).Length
        along = (apart**2 + 30**2 - 25**2) / (2 * apart)
        u = (r - p) * (1 / apart)
        q = p + u * along + V(-u.y, u.x) * math.sqrt(30**2 - along**2)
        s.addGeometry([Part.LineSegment(V(), p), Part.LineSegment(p, q), Part.LineSegment(q, r)])
        s.addConstraint(
            [
                C("Coincident", -1, 1, 0, 1),
                C("Coincident", 0, 2, 1, 1),
                C("Coincident", 1, 2, 2, 1),
                C("PointOnObject", 2, 2, -1),
                C("Distance", 1, 30.0),
                C("Distance", 2, 25.0),
                C("Distance", 0, 20.0),
                C("DistanceX", -1, 1, 2, 2, 40.0),
            ]
        )
        return s

    def besideAPoint(self):
        """a line's end on a circle of radius 10 about the origin, 1 from the point (10, 0), above it.
        Constraint 6 is that distance"""
        s = self.doc.addObject("Sketcher::SketchObject", "Beside")
        s.addGeometry(
            [
                Part.Circle(V(), V(0, 0, 1), 10),
                Part.LineSegment(V(), V(9.95, math.sqrt(1 - 0.05**2))),
                Part.Point(V(10, 0)),
            ]
        )
        s.addConstraint(
            [
                C("Coincident", 0, 3, -1, 1),
                C("Coincident", 1, 1, -1, 1),
                C("PointOnObject", 1, 2, 0),
                C("Radius", 0, 10.0),
                C("DistanceX", -1, 1, 2, 1, 10.0),
                C("PointOnObject", 2, 1, -1),
                C("Distance", 1, 2, 2, 1, 1.0),
            ]
        )
        return s

    def atAUsedLine(self):
        """a line from the origin to (60, 0), used by a second sketch: its circle at (20, 5) is held 5
        from the line and by its distance to the line's start"""
        self.source = self.doc.addObject("Sketcher::SketchObject", "Source")
        self.source.addGeometry(Part.LineSegment(V(), V(60, 0)))
        self.source.addConstraint(
            [C("Coincident", 0, 1, -1, 1), C("DistanceX", 0, 1, 0, 2, 60), C("DistanceY", 0, 1, 0, 2, 0)]
        )
        self.doc.recompute()
        s = self.doc.addObject("Sketcher::SketchObject", "AtTheLine")
        s.addExternal(self.source.Name, "Edge1")
        s.addGeometry(Part.Circle(V(20, 5), V(0, 0, 1), 2))
        s.addConstraint(
            [
                C("Radius", 0, 2.0),
                C("Distance", 0, 3, -3, 5.0),
                C("Distance", 0, 3, -3, 1, math.hypot(20, 5)),
            ]
        )
        self.doc.recompute()
        return s

    def turn(self, degrees):
        self.source.setDatum(1, 60 * math.cos(math.radians(degrees)))
        self.source.setDatum(2, 60 * math.sin(math.radians(degrees)))
        self.doc.recompute()

    def type(self, name, value):
        setattr(self.vars, name, value)
        self.doc.recompute()

    @staticmethod
    def places(sketch):
        found = []
        for i, geo in enumerate(sketch.Geometry):
            if isinstance(geo, Part.Circle):
                found += [geo.Center, V(geo.Radius, 0)]
            elif isinstance(geo, Part.Point):
                found.append(V(geo.X, geo.Y))
            else:
                found += [sketch.getPoint(i, 1), sketch.getPoint(i, 2)]
        return found

    def assertPlaces(self, sketch, expected, tolerance=1e-7):
        for now, then in zip(self.places(sketch), expected, strict=True):
            self.assertLess(now.distanceToPoint(then), tolerance, f"{now} instead of {then}")
        self.assertNotIn("Invalid", sketch.State)

    # -- the value comes back ----------------------------------------------------------------------

    def testFreeChainComesBack(self):
        s = self.chain()
        self.values(s, length=(6, 20.0), place=(7, 40.0))
        drawn = self.places(s)
        for name, there, back in (("length", (24, 28), 20), ("place", (46, 52), 40)):
            with self.subTest(name):
                for value in there:
                    self.type(name, value)
                self.type(name, back)
                self.assertPlaces(s, drawn)

    def testAValueReachedTwiceIsOneFigure(self):
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.type("length", 24)
        first = self.places(s)
        self.type("length", 28)
        self.type("length", 24)
        self.assertPlaces(s, first)

    def testDistanceThroughZeroAndBack(self):
        s = self.besideAPoint()
        self.values(s, away=(6, 1.0))
        drawn = self.places(s)
        self.type("away", 0)
        self.type("away", 1)
        self.assertPlaces(s, drawn)

    def testUsedLineTurnedAndBack(self):
        for degrees in (45, 89, 90, 135, 180):
            with self.subTest(degrees=degrees):
                s = self.atAUsedLine()
                self.turn(degrees)
                self.turn(0)
                self.assertPlaces(s, [V(20, 5), V(2, 0)])

    def testTypedInTheSketchItself(self):
        s = self.chain()
        self.doc.recompute()
        drawn = self.places(s)
        for value in (24, 20):
            s.setDatum(6, value)
        self.assertPlaces(s, drawn)

    def testAfterOpeningTheFile(self):
        """the file is opened, a value typed and typed back: the opened drawing"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        drawn = self.places(s)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "Chain.FCStd")
            self.doc.saveAs(path)
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.openDocument(path)
            s, self.vars = self.doc.Chain, self.doc.Values
            self.type("length", 28)
            self.type("length", 20)
            self.assertPlaces(s, drawn)

    def testTheSamePlaceEachTimeItIsTurned(self):
        """the used line at 90 degrees, back, and at 90 again: one figure for each"""
        s = self.atAUsedLine()
        self.turn(90)
        there = self.places(s)
        self.turn(0)
        self.assertPlaces(s, [V(20, 5), V(2, 0)])
        self.turn(90)
        self.assertPlaces(s, there)

    def testASketchOnTheFreePart(self):
        """a second sketch holds a circle to the chain's free line: both come back, to the last bit"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        top = self.doc.addObject("Sketcher::SketchObject", "OnTheChain")
        top.addExternal(s.Name, "Edge2")
        line = top.ExternalGeo[2]
        u = (line.EndPoint - line.StartPoint).normalize()
        top.addGeometry(Part.Circle(line.StartPoint + u * 10 + V(-u.y, u.x) * 4, V(0, 0, 1), 1))
        top.addConstraint(
            [C("Radius", 0, 1.0), C("Distance", 0, 3, -3, 4.0), C("Distance", 0, 3, -3, 1, math.hypot(10, 4))]
        )
        self.doc.recompute()
        drawn = self.places(s), self.places(top)
        self.type("length", 28)
        self.type("length", 20)
        for sketch, places in zip((s, top), drawn):
            for now, then in zip(self.places(sketch), places, strict=True):
                self.assertEqual(tuple(now), tuple(then))

    def testTheFirstFigureIsKeptLongest(self):
        s = self.chain()
        self.values(s, length=(6, 20.0))
        drawn = self.places(s)
        for value in range(21, 33):
            self.type("length", value)
        self.type("length", 20)
        self.assertPlaces(s, drawn)

    def testTheCutCornerComesBack(self):
        """a corner cut at 145 degrees, 43 from the origin, the height free: the cut's distance made
        smaller and set back. The cut keeps its side, and the height is the first one"""
        co, si = math.cos(math.radians(55)), math.sin(math.radians(55))
        width, height, away = 44.0, 26.0, 43.0
        right, top = (away - width * co) / si, (away - height * si) / co
        corners = [V(), V(width, 0), V(width, right), V(top, height), V(0, height)]
        s = self.doc.addObject("Sketcher::SketchObject", "Cut")
        s.addGeometry([Part.LineSegment(corners[i], corners[(i + 1) % 5]) for i in range(5)])
        s.addConstraint([C("Coincident", i, 2, (i + 1) % 5, 1) for i in range(5)])
        s.addConstraint([C("Horizontal", 0), C("Horizontal", 3), C("Vertical", 1)])
        s.addConstraint([C("Vertical", 4), C("Coincident", 0, 1, -1, 1)])
        s.addConstraint([C("Distance", 0, 1, 0, 2, width), C("Angle", 2, math.radians(145))])
        self.values(s, away=(s.addConstraint(C("Distance", -1, 1, 2, away)), away))
        drawn = self.places(s)
        self.type("away", 0.8 * away)
        self.assertNotIn("Invalid", s.State)
        self.type("away", away)
        self.assertPlaces(s, drawn)

    def testThePadIsTheFirstOne(self):
        """the chain closed to a profile: the length typed, the pad's solid and its elements' names"""
        s = self.chain()
        s.addGeometry(Part.LineSegment(V(40, 0), V()))
        s.addConstraint([C("Coincident", 2, 2, 3, 1), C("Coincident", 3, 2, 0, 1)])
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.addObject(s)
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = s, 10
        self.values(s, length=(6, 20.0))

        def solid():
            return pad.Shape.ElementMap, [tuple(v.Point) for v in pad.Shape.Vertexes], pad.Shape.Volume

        first = solid()
        self.assertGreater(len(first[0]), 0)
        self.type("length", 28)
        self.assertAlmostEqual(s.Shape.Edges[0].Length, 28, 7)
        self.assertNotEqual(solid()[2], first[2])
        self.type("length", 20)
        self.assertAlmostEqual(s.Shape.Edges[0].Length, 20, 7)
        self.assertEqual(solid(), first)

    def testAnotherRecomputeLeavesIt(self):
        s = self.chain()
        self.values(s, length=(6, 20.0))
        drawn = [tuple(p) for p in self.places(s)]
        self.type("length", 28)
        self.type("length", 20)
        for _ in range(3):
            self.assertEqual([tuple(p) for p in self.places(s)], drawn)
            s.touch()
            self.doc.recompute()

    def testUndoBackToAFigure(self):
        """20, 24, 28, the last one undone, then 20: the first figure"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.doc.UndoMode = 1
        drawn = self.places(s)
        self.type("length", 24)
        there = self.places(s)
        self.doc.openTransaction("28")
        self.type("length", 28)
        self.doc.commitTransaction()
        self.doc.undo()
        self.assertPlaces(s, there)
        self.type("length", 20)
        self.assertPlaces(s, drawn)

    def testAReferenceDimensionComesBack(self):
        """what a reference dimension reads, for a feature that goes by it: the first number to the bit"""
        s = self.chain()
        read = s.addConstraint(C("DistanceY", 1, 2, 5.0))
        s.setDriving(read, False)
        self.values(s, length=(6, 20.0))
        first = s.Constraints[read].Value
        self.assertAlmostEqual(first, s.getPoint(1, 2).y, 7)
        self.type("length", 28)
        self.assertNotAlmostEqual(s.Constraints[read].Value, first, 2)
        self.type("length", 20)
        self.assertEqual(s.Constraints[read].Value, first)

    def testUndoAndRedoOfTheWayBack(self):
        """the step that brings a figure back, its side too, undone and done again"""
        s = self.atAUsedLine()
        self.doc.UndoMode = 1
        self.turn(135)
        there = self.places(s)
        self.doc.openTransaction("back")
        self.turn(0)
        self.doc.commitTransaction()
        self.assertPlaces(s, [V(20, 5), V(2, 0)])
        for _ in range(2):
            self.doc.undo()
            self.assertPlaces(s, there)
            self.doc.recompute()
            self.assertPlaces(s, there)
            self.doc.redo()
            self.assertPlaces(s, [V(20, 5), V(2, 0)])
            s.touch()
            self.doc.recompute()
            self.assertPlaces(s, [V(20, 5), V(2, 0)])

    def testAStepGivenUpInBetween(self):
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.doc.UndoMode = 1
        drawn = self.places(s)
        self.type("length", 24)
        there = self.places(s)
        self.doc.openTransaction("28")
        self.type("length", 28)
        self.doc.abortTransaction()
        self.assertPlaces(s, there)
        self.type("length", 20)
        self.assertPlaces(s, drawn)

    def testAMoveGivenUpInBetween(self):
        """ops#1455: a step that only moved a curve, given up at the second value"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.doc.UndoMode = 1
        drawn = self.places(s)
        self.type("length", 24)
        there = self.places(s)
        self.doc.openTransaction("move")
        s.moveGeometry(0, 2, V(-10, 20))
        self.doc.abortTransaction()
        self.assertPlaces(s, there)
        self.type("length", 20)
        self.assertPlaces(s, drawn)

    def testMoreValuesThanAreKept(self):
        """nine values, then the second one: the oldest but one, just when the next has to go"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.type("length", 21)
        second = self.places(s)
        for value in range(22, 29):
            self.type("length", value)
        self.type("length", 21)
        self.assertPlaces(s, second)

    # -- what must not come back ---------------------------------------------------------------------

    def testWhatTheUserMovedStaysMoved(self):
        """between the two values the user puts the line's end on the point's other side"""
        s = self.besideAPoint()
        self.values(s, away=(6, 1.0))
        self.type("away", 2)
        end = s.getPoint(1, 2)
        moved = s.Geometry
        moved[1].EndPoint = V(end.x, -end.y)
        s.Geometry = moved
        self.doc.recompute()
        self.assertLess(s.getPoint(1, 2).y, 0)
        self.type("away", 1)
        self.assertLess(s.getPoint(1, 2).distanceToPoint(V(9.95, -math.sqrt(1 - 0.05**2))), 1e-7)

    def testAConstraintAddedBetweenHolds(self):
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.type("length", 24)
        s.addConstraint(C("Horizontal", 1))
        self.doc.recompute()
        self.type("length", 20)
        self.assertLess(abs(s.getPoint(1, 1).y - s.getPoint(1, 2).y), 1e-7)
        self.assertAlmostEqual(s.getPoint(0, 2).Length, 20, 7)

    def testUndoThenAnotherValue(self):
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.doc.UndoMode = 1
        drawn = self.places(s)
        self.doc.openTransaction("24")
        self.type("length", 24)
        self.doc.commitTransaction()
        self.doc.undo()
        self.assertPlaces(s, drawn)
        self.type("length", 22)
        self.assertAlmostEqual(s.getPoint(0, 2).Length, 22, 7)

    def testTurnedOverInBetween(self):
        """a circle 5 from a used edge that lies on the sketch's Y axis: turned over, the sketch sees that
        edge at the same coordinates, and the circle keeps its place on the part, not its first numbers"""
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width = 60, 30
        self.doc.recompute()
        s = self.doc.addObject("Sketcher::SketchObject", "OnTop")
        s.AttachmentSupport = [(box, "Face6")]
        s.MapMode = "FlatFace"
        self.doc.recompute()
        edge = next(
            i
            for i, e in enumerate(box.Shape.Edges, 1)
            if e.BoundBox.ZMin > 9 and e.BoundBox.XMax < 1e-6
        )
        s.addExternal("Box", f"Edge{edge}")
        s.addGeometry(Part.Circle(V(5, 12), V(0, 0, 1), 2))
        s.addConstraint(
            [C("Radius", 0, 2.0), C("Distance", 0, 3, -3, 5.0), C("DistanceY", -1, 1, 0, 3, 12.0)]
        )
        self.doc.recompute()
        onThePart = lambda: s.Placement.multVec(s.Geometry[0].Center)
        self.assertLess(onThePart().distanceToPoint(V(5, 12, 10)), 1e-7)
        s.setDatum(1, 7)
        self.doc.recompute()
        s.MapReversed = True
        self.doc.recompute()
        s.setDatum(1, 5)
        self.doc.recompute()
        self.assertAlmostEqual(onThePart().x, 5, 7)

    def testConstructionSwitchedInBetweenStays(self):
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.type("length", 24)
        s.toggleConstruction(1)
        self.type("length", 20)
        self.assertTrue(s.getConstruction(1))
        self.assertAlmostEqual(s.getPoint(0, 2).Length, 20, 7)

    def testDraggedWithoutARecompute(self):
        """a drag writes the figure and does not solve: the next value starts from the dragged one"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        drawn = self.places(s)
        self.type("length", 24)
        s.moveGeometry(0, 2, V(-10, 20))
        dragged = s.getPoint(0, 2)
        self.assertGreater(dragged.distanceToPoint(drawn[1]), 5)
        self.type("length", 20)
        self.assertGreater(s.getPoint(0, 2).distanceToPoint(drawn[1]), 5)

    def testAConstraintAddedAndDeletedMovesNothing(self):
        """deleting a constraint leaves the figure where it is, also when the values and constraints are
        then those of an earlier figure"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        level = s.addConstraint(C("Horizontal", 1))
        self.doc.recompute()
        there = self.places(s)
        self.assertAlmostEqual(there[2].y, there[3].y, 7)
        s.delConstraint(level)
        self.doc.recompute()
        self.assertPlaces(s, there)
        self.type("length", 24)
        self.assertAlmostEqual(s.Shape.Edges[0].Length, 24, 7)
        self.type("length", 20)
        self.assertAlmostEqual(s.Shape.Edges[0].Length, 20, 7)
        self.assertPlaces(s, there)

    def testAConstraintDeletedBetweenLeavesItsPartFree(self):
        """the third line's length is deleted at 24: at 20 only what is left has to hold, and the point on
        the axis stays 40 out"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.type("length", 24)
        there = self.places(s)
        s.delConstraint(5)
        self.doc.recompute()
        self.assertPlaces(s, there)
        self.type("length", 20)
        self.assertAlmostEqual(s.Shape.Edges[0].Length, 20, 7)
        self.assertAlmostEqual(s.Shape.Edges[1].Length, 30, 7)
        self.assertLess(s.getPoint(2, 2).distanceToPoint(V(40, 0)), 1e-7)

    def testAnotherUsedLineInBetween(self):
        """at 90 degrees the circle is held to another line, 30 higher, in the same way: the first line
        turned back says nothing about it"""
        s = self.atAUsedLine()
        other = self.doc.addObject("Sketcher::SketchObject", "Higher")
        other.addGeometry(Part.LineSegment(V(0, 30), V(60, 30)))
        other.addConstraint(C("Block", 0))
        self.doc.recompute()
        self.turn(90)
        s.delExternal(0)
        s.addExternal(other.Name, "Edge1")
        s.addConstraint([C("Distance", 0, 3, -3, 5.0), C("Distance", 0, 3, -3, 1, math.hypot(20, 5))])
        self.doc.recompute()
        there = self.places(s)
        self.assertAlmostEqual(abs(there[0].y - 30), 5, 6)
        self.turn(0)
        self.assertPlaces(s, there)

    def testAFlipUndoneInBetween(self):
        """turned over and undone, then 7 and 5: the circle's place on the part"""
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width = 60, 30
        self.doc.UndoMode = 1
        self.doc.recompute()
        s = self.doc.addObject("Sketcher::SketchObject", "OnTop")
        s.AttachmentSupport = [(box, "Face6")]
        s.MapMode = "FlatFace"
        s.addGeometry(Part.Circle(V(5, 12), V(0, 0, 1), 2))
        s.addConstraint(
            [C("Radius", 0, 2.0), C("DistanceX", -1, 1, 0, 3, 5.0), C("DistanceY", -1, 1, 0, 3, 12.0)]
        )
        self.doc.recompute()
        self.doc.openTransaction("turned over")
        s.MapReversed = True
        self.doc.recompute()
        self.doc.commitTransaction()
        self.doc.undo()
        for value in (7, 5):
            s.setDatum(1, value)
            self.doc.recompute()
            self.assertPlaces(s, [V(value, 12), V(2, 0)])
            self.assertAlmostEqual(s.Placement.multVec(s.Geometry[0].Center).x, value, 7)

    def testAValueWithoutASolutionInBetween(self):
        """a triangle of 30 and 25 over a base of 40, the base 60 and back"""
        s = self.doc.addObject("Sketcher::SketchObject", "Triangle")
        x = (40**2 + 30**2 - 25**2) / 80
        top = V(x, math.sqrt(30**2 - x**2))
        s.addGeometry(
            [Part.LineSegment(V(), V(40, 0)), Part.LineSegment(V(40, 0), top), Part.LineSegment(top, V())]
        )
        s.addConstraint([C("Coincident", i, 2, (i + 1) % 3, 1) for i in range(3)])
        s.addConstraint([C("Coincident", 0, 1, -1, 1), C("Horizontal", 0)])
        s.addConstraint([C("Distance", 1, 25.0), C("Distance", 2, 30.0), C("Distance", 0, 40.0)])
        self.values(s, base=(7, 40.0))
        drawn = self.places(s)
        self.type("base", 60)
        self.type("base", 40)
        self.assertPlaces(s, drawn)

    def testAConstraintSwitchedOffInBetween(self):
        """the third line's length switched off at 24 and on again: nothing moves then, and at 20 every
        dimension holds"""
        s = self.chain()
        self.values(s, length=(6, 20.0))
        self.type("length", 24)
        there = self.places(s)
        for on in (False, True):
            s.setActive(5, on)
            self.doc.recompute()
            self.assertPlaces(s, there)
        self.type("length", 20)
        for edge, length in enumerate((20, 30, 25)):
            self.assertAlmostEqual(s.Shape.Edges[edge].Length, length, 7)
