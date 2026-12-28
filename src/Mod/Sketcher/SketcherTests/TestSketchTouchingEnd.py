# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1561: an end that lies where its circle only touches a line is placed on the touching point.

There the constraints meet in a double root: a miss of 1e-10, the solver's own bar, leaves the end
sqrt(2 r * 1e-10) along the line, some 1e-5. Every test asks the dimension that was edited AND
where the ends came out."""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
PLACED = 1e-9  # the cure leaves no drift, however small, once an edit moved the end


def line(ax, ay, bx, by):
    return Part.LineSegment(V(ax, ay, 0), V(bx, by, 0))


def arc(x, y, r, a, b):
    return Part.ArcOfCircle(Part.Circle(V(x, y, 0), V(0, 0, 1), r), a, b)


class TestSketchTouchingEnd(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TouchingEnd")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def value(self, sketch, name):
        return sketch.getDatum(name).Value

    def edit(self, sketch, name, value, *also):
        sketch.setDatum(name, App.Units.Quantity(value, App.Units.Length))
        self.doc.recompute()
        for s in (sketch, *also):
            self.assertTrue(s.isValid(), s.getStatusString())
            self.assertEqual(s.ConflictingConstraints, [])
        self.assertAlmostEqual(self.value(sketch, name), value, delta=1e-9)

    # --- a corner cut off by an arc that touches two sides of a square (the Laser's figure)

    def frame(self, size, new=None):
        new = new or self.doc.addObject
        frame = new("Sketcher::SketchObject", "Frame")
        h = size / 2
        frame.addGeometry([line(-h, h, h, h), line(h, h, h, -h)], False)
        frame.addConstraint([C("Coincident", 0, 2, 1, 1), C("Horizontal", 0), C("Vertical", 1)])
        frame.addConstraint(C("Symmetric", 0, 1, 1, 2, -1, 1))
        frame.addConstraint(C("Equal", 0, 1))
        frame.renameConstraint(frame.addConstraint(C("Distance", 0, 1, 0, 2, size)), "size")
        self.doc.recompute()
        return frame

    def cutCorner(self, r, size=100.0, new=None):
        frame = self.frame(size, new)
        h = size / 2
        s = (new or self.doc.addObject)("Sketcher::SketchObject", "Corner")
        s.addExternal("Frame", "Edge1")  # -3, the top
        s.addExternal("Frame", "Edge2")  # -4, the right side
        s.addGeometry(
            [arc(h - r, h - r, r, 0, math.pi / 2), line(h - r, h, h, h), line(h, h, h, h - r)],
            False,
        )
        s.addConstraint(
            [
                C("Tangent", -4, 0),
                C("Tangent", -3, 0),
                C("Vertical", 1, 1, 0, 3),
                C("PointOnObject", 1, 1, -3),
                C("Coincident", 1, 2, -3, 2),
                C("Coincident", 2, 1, 1, 2),
                C("Vertical", 2),
                C("Coincident", 0, 2, 1, 1),
                C("Coincident", 0, 1, 2, 2),
            ]
        )
        s.renameConstraint(s.addConstraint(C("Radius", 0, r)), "r")
        self.doc.recompute()
        self.assertTrue(s.isValid())
        return frame, s

    def assertCorner(self, s, size, r, what):
        h = size / 2
        for got, want in (
            (s.getPoint(1, 1), V(h - r, h, 0)),
            (s.getPoint(2, 1), V(h, h, 0)),
            (s.getPoint(2, 2), V(h, h - r, 0)),
            (s.getPoint(0, 1), V(h, h - r, 0)),
            (s.getPoint(0, 2), V(h - r, h, 0)),
            (s.getPoint(0, 3), V(h - r, h - r, 0)),
        ):
            self.assertLess((got - want).Length, PLACED, what)
        self.assertEqual([w.isClosed() for w in s.Shape.Wires], [True], what)
        area = Part.Face(s.Shape.Wires[0]).Area
        self.assertAlmostEqual(area / (r * r * (1 - math.pi / 4)), 1, delta=1e-9, msg=what)

    def testCornerSizeThereAndBack(self):
        for r in (2.0, 10.0, 40.0):
            frame, s = self.cutCorner(r)
            for f in (1.01, 0.99, 0.95, 1.10):
                with self.subTest(r=r, f=f):
                    self.edit(frame, "size", 100 * f, s)
                    self.assertCorner(s, 100 * f, r, "there")
                with self.subTest(r=r, f=f, back=True):
                    self.edit(frame, "size", 100.0, s)
                    self.assertCorner(s, 100.0, r, "back")
            self.doc.removeObject("Corner")
            self.doc.removeObject("Frame")

    def testCornerRadius(self):
        _, s = self.cutCorner(10.0)
        for r in (11.0, 10.0, 7.3, 10.0):
            with self.subTest(r=r):
                self.edit(s, "r", r)
                self.assertCorner(s, 100.0, r, "radius")

    def testWhatFollowsTheEnd(self):
        """a line as long as the corner's side, and a point mirrored from the end, come along"""
        for how in ("Equal", "Symmetric"):
            frame, s = self.cutCorner(10.0)
            if how == "Equal":
                s.addGeometry(line(0, 0, 10, 0), False)
                s.addConstraint([C("Coincident", 3, 1, -1, 1), C("Horizontal", 3), C("Equal", 3, 2)])
            else:
                s.addGeometry(line(0, 0, -50, 40), False)
                s.addConstraint([C("Coincident", 3, 1, -1, 1), C("Symmetric", 3, 2, 2, 2, -2)])
            self.doc.recompute()
            for size in (101.0, 100.0, 99.0, 100.0):
                with self.subTest(how=how, size=size):
                    self.edit(frame, "size", size, s)
                    h = size / 2
                    want = V(10, 0, 0) if how == "Equal" else V(-h, h - 10, 0)
                    self.assertLess((s.getPoint(2, 2) - V(h, h - 10, 0)).Length, PLACED)
                    self.assertLess((s.getPoint(3, 2) - want).Length, PLACED)
            self.doc.removeObject("Corner")
            self.doc.removeObject("Frame")

    def testLargeEditsOneAfterAnother(self):
        """each starts from the exact place, where the equations repeat to first order"""
        for r in (10.0, 45.0):
            frame, s = self.cutCorner(r)
            for size in (200.0, 100.0, 95.0, 400.0, 100.0, 1000.0, 100.0):
                with self.subTest(r=r, size=size):
                    self.edit(frame, "size", size, s)
                    self.assertCorner(s, size, r, "large")
            for r2 in (r / 2, r, r * 1.05, r):
                with self.subTest(r=r, r2=r2):
                    self.edit(s, "r", r2)
                    self.assertCorner(s, 100.0, r2, "large radius")
            self.doc.removeObject("Corner")
            self.doc.removeObject("Frame")

    # --- a line's end held on a full circle where it touches: no arc's angle to set

    def testLineEndOnACircle(self):
        """touching is only implied: the line hangs from the corner, the circle touches the side"""
        frame = self.frame(100.0)
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        s.addExternal("Frame", "Edge2")  # -3, the right side
        s.addGeometry([Part.Circle(V(45, 0, 0), V(0, 0, 1), 5), line(50, 50, 50, 0)], False)
        s.addConstraint(C("Tangent", -3, 0))
        s.renameConstraint(s.addConstraint(C("DistanceY", -1, 1, 0, 3, 0.0)), "cy")
        s.addConstraint([C("Coincident", 1, 1, -3, 1), C("Vertical", 1)])
        s.addConstraint(C("PointOnObject", 1, 2, 0))
        s.renameConstraint(s.addConstraint(C("Radius", 0, 5.0)), "r")
        self.doc.recompute()
        for which, name, value, h, cy, r in (
            (s, "cy", 1.0, 50, 1, 5),
            (s, "cy", 0.0, 50, 0, 5),
            (s, "cy", 20.0, 50, 20, 5),
            (frame, "size", 101.0, 50.5, 20, 5),
            (s, "r", 5.5, 50.5, 20, 5.5),
            (s, "cy", 0.0, 50.5, 0, 5.5),
        ):
            with self.subTest(name=name, value=value):
                self.edit(which, name, value, s)
                self.assertLess((s.getPoint(1, 1) - V(h, h, 0)).Length, PLACED)
                self.assertLess((s.getPoint(1, 2) - V(h, cy, 0)).Length, PLACED)
                self.assertLess((s.getPoint(0, 3) - V(h - r, cy, 0)).Length, PLACED)

    # --- what must stay as it is

    def testAFreeEndIsNotMoved(self):
        """the arc may go on past the touching point: its end is the user's"""
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        off = 2e-5
        s.addGeometry([arc(0, 0, 10, off / 10, 2), line(10, -30, 10, 30)], False)
        s.addConstraint([C("Coincident", 0, 3, -1, 1), C("Vertical", 1), C("Tangent", 1, 0)])
        s.renameConstraint(s.addConstraint(C("Radius", 0, 10.0)), "r")
        self.doc.recompute()
        for r in (10.5, 10.0):
            before = s.Geometry[0].FirstParameter
            self.edit(s, "r", r)
            self.assertAlmostEqual(s.Geometry[0].FirstParameter, before, delta=1e-9)
            self.assertGreater(s.getPoint(0, 1).y, 1e-5)

    def testATiedFreeEndIsNotMoved(self):
        """tied to a line, but the radius is free: the end may be anywhere along it"""
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        off = 2e-5
        r = math.hypot(10, off)
        s.addGeometry([arc(0, 0, r, math.atan2(off, 10), 2), line(10, 30, 10, off)], False)
        s.addConstraint([C("Coincident", 0, 3, -1, 1), C("Coincident", 0, 1, 1, 2)])
        s.addConstraint([C("Vertical", 1), C("DistanceX", -1, 1, 1, 1, 10.0)])
        s.renameConstraint(s.addConstraint(C("DistanceY", -1, 1, 1, 1, 30.0)), "h")
        self.doc.recompute()
        for h in (31.0, 30.0):
            self.edit(s, "h", h)
            self.assertAlmostEqual(s.getPoint(1, 2).y, off, delta=1e-9)
            self.assertAlmostEqual(s.getPoint(0, 1).y, off, delta=1e-9)

    def testADimensionedOffsetIsKept(self):
        """2e-5 beside the touching point because a dimension says so"""
        s = self.doc.addObject("Sketcher::SketchObject", "S")
        off = 2e-5
        s.addGeometry([arc(0, 0, 10, off / 10, 2), line(10, off, 10, 30)], False)
        s.addConstraint([C("Coincident", 0, 3, -1, 1), C("Coincident", 0, 1, 1, 1)])
        s.addConstraint(C("DistanceY", 0, 3, 0, 1, off))
        s.addConstraint(C("Vertical", 1))
        s.renameConstraint(s.addConstraint(C("Radius", 0, 10.0)), "r")
        self.doc.recompute()
        for r in (10.5, 10.0):
            self.edit(s, "r", r)
            self.assertAlmostEqual(s.getPoint(0, 1).y, off, delta=1e-9)
            self.assertAlmostEqual(s.getPoint(1, 1).y, off, delta=1e-9)

    def testNoEditNoMove(self):
        """a saved figure whose end lies a little off stays to the bit until something changes"""
        frame, s = self.cutCorner(10.0)
        g = s.Geometry
        off = 2e-5
        g[0].setParameterRange(off / 10, math.pi / 2)
        g[2].EndPoint = V(50, 40 + off, 0)
        s.Geometry = g
        s.solve()
        self.doc.recompute()
        self.assertAlmostEqual(s.getPoint(2, 2).y, 40 + off, delta=1e-9)
        before = [(s.getPoint(i, 1), s.getPoint(i, 2)) for i in range(3)]
        for _ in range(3):
            s.touch()
            self.doc.recompute()
        after = [(s.getPoint(i, 1), s.getPoint(i, 2)) for i in range(3)]
        self.assertEqual(before, after)

    # --- what the drift does downstream

    def testRoundAsWideAsTheStrip(self):
        r = 10.0
        base = self.doc.addObject("PartDesign::Body", "Base")
        frame, s = self.cutCorner(r, new=base.newObject)
        body = self.doc.addObject("PartDesign::Body", "Bar")
        t = body.newObject("Sketcher::SketchObject", "Strip")
        t.addExternal("Corner", "Edge3")
        t.addGeometry(
            [line(0, 50, 0, 40), line(0, 40, 50, 40), line(50, 40, 50, 50), line(50, 50, 0, 50)],
            False,
        )
        t.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
        edge = t.ExternalGeo[2]
        up, low = (1, 2) if edge.StartPoint.y > edge.EndPoint.y else (2, 1)
        t.addConstraint([C("Coincident", 3, 1, -3, up), C("Coincident", 2, 1, -3, low)])
        t.addConstraint([C("Horizontal", 3), C("Horizontal", 1), C("Vertical", 0)])
        t.addConstraint(C("DistanceX", -1, 1, 0, 1, -5.0))
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = t
        pad.Length = 30
        self.doc.recompute()
        edges = [
            "Edge%d" % (i + 1)
            for i, e in enumerate(pad.Shape.Edges)
            if abs(e.CenterOfMass.z - 30) < 1e-6 and abs(e.CenterOfMass.y - 40) < 1e-3
            and e.Length > 20
        ]
        self.assertEqual(len(edges), 1)
        fillet = body.newObject("PartDesign::Fillet", "Round")
        fillet.Base = (pad, edges)
        fillet.Radius = r
        self.doc.recompute()
        self.assertTrue(fillet.isValid())
        for f in (1.01, 0.99, 0.95, 1.10, 1.0):
            with self.subTest(f=f):
                self.edit(frame, "size", 100 * f, s, t)
                self.assertTrue(fillet.isValid(), fillet.getStatusString()[:120])
                want = (50 * f + 5) * r * r * math.pi / 4  # the quarter round takes the whole strip
                self.assertAlmostEqual(fillet.Shape.Volume / (want + (50 * f + 5) * r * 20), 1, delta=1e-6)
