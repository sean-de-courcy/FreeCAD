# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1621: an arc whose ends an edit takes past each other. Read in Onshape: where both ends can meet in one point the arc never runs the long way round, and is as drawn when the value comes back (row tr3-1); where its cutters don't meet on the circle it does run the long way (tb-2, tb-3), and so does a round tangent to both its neighbours (tr3-2)."""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint


def _line(x1, y1, x2, y2):
    return Part.LineSegment(V(x1, y1, 0), V(x2, y2, 0))


def _circle(x, y, r):
    return Part.Circle(V(x, y, 0), V(0, 0, 1), r)


class TestSketchTrimmedPartsStayAway(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchTrimmedPartsStayAway")
        self.sk = None

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- helpers
    def _finish(self, geometry, constraints, dims, cuts=()):
        """dims: name -> constraint arguments; cuts: points where the Trim tool is clicked"""
        sk = self.sk
        sk.addGeometry(geometry)
        sk.addConstraint(constraints)
        for name, args in dims.items():
            sk.renameConstraint(sk.addConstraint(C(*args)), name)
        self.doc.recompute()
        for x, y in cuts:
            point = V(x, y, 0)
            offsets = [Part.Vertex(point).distToShape(g.toShape())[0] for g in sk.Geometry]
            sk.trim(offsets.index(min(offsets)), point)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        return sk

    def _sketch(self, *args):
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        return self._finish(*args)

    def _set(self, name, value, unit=App.Units.Length):
        """the edit; a value that is refused is no fault here"""
        try:
            self.sk.setDatum(name, App.Units.Quantity(value, unit))
        except ValueError:
            pass
        self.doc.recompute()

    def _reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "TrimmedParts.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
        self.sk = self.doc.getObject("Sketch")
        self.sk.touch()
        self.doc.recompute()

    def _arcs(self):
        return [g for g in self.sk.Geometry if isinstance(g, Part.ArcOfCircle)]

    def _sweeps(self):
        return [math.degrees(a.LastParameter - a.FirstParameter) for a in self._arcs()]

    def _covers(self, x, y):
        """whether an arc is drawn in this direction from its centre"""
        for arc in self._arcs():
            at = math.atan2(y - arc.Center.y, x - arc.Center.x)
            if (at - arc.FirstParameter) % (2 * math.pi) < arc.LastParameter - arc.FirstParameter:
                return True
        return False

    def _assertSweeps(self, expected, delta=1e-3):
        self.assertEqual(len(self._arcs()), len(expected))
        for sweep, wanted in zip(self._sweeps(), expected):
            self.assertAlmostEqual(sweep, wanted, delta=delta)

    # ---- figures
    def _usedCutters(self):
        """a circle cut by a level and an upright used line that cross inside it; two arcs are left"""
        source = self.doc.addObject("Part::Feature", "Source")
        source.Shape = Part.makeCompound(
            [_line(-30, 8, 30, 8).toShape(), _line(6, -30, 6, 30).toShape()]
        )
        self.doc.recompute()
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sk.addExternal("Source", "Edge1")
        self.sk.addExternal("Source", "Edge2")
        self._finish(
            [_circle(0, 0, 20)],
            [C("Coincident", 0, 3, -1, 1)],
            {"r": ("Radius", 0, 20.0)},
            [(-5, 19.4), (19.4, -5)],
        )
        return source

    def _move(self, source, x):
        source.Placement = App.Placement(V(x, 0, 0), App.Rotation())
        self.doc.recompute()

    def _bulge(self):
        """Onshape row tr3-1: an arc between two uprights on one line, its centre's height dimensioned"""
        end = math.sqrt(19.0)  # 4.359: the arc's ends above and below its centre
        half = math.asin(end / 10)
        points = [(0, 0), (59, 0), (59, 13 - end), (59, 13 + end), (59, 28), (0, 28)]
        lines = [_line(*points[a], *points[b]) for a, b in ((0, 1), (1, 2), (3, 4), (4, 5), (5, 0))]
        ties = [(0, 2, 1, 1), (1, 2, 5, 1), (5, 2, 2, 1), (2, 2, 3, 1), (3, 2, 4, 1), (4, 2, 0, 1)]
        return self._sketch(
            lines + [Part.ArcOfCircle(_circle(50, 13, 10), -half, half)],
            [C("Coincident", *t) for t in ties]
            + [C("Coincident", 0, 1, -1, 1), C("PointOnObject", 2, 1, 1)]
            + [C("Horizontal", i) for i in (0, 3)]
            + [C("Vertical", i) for i in (1, 2, 4)],
            {
                "w": ("DistanceX", 0, 1, 0, 2, 59.0),
                "low": ("DistanceY", 1, 1, 1, 2, 13 - end),
                "H": ("DistanceY", 4, 2, 4, 1, 28.0),
                "r": ("Radius", 5, 10.0),
                "h": ("DistanceY", -1, 1, 5, 3, 13.0),
            },
        )

    # ---- cutters that don't meet on the circle: the long way, as Onshape draws it
    def testUsedCutterPastTheOther(self):
        """Onshape row tb-2: with the upright at 19 the short arc runs 354.6 degrees, and back at 6 it is as at first"""
        source = self._usedCutters()
        before = self._sweeps()
        level = math.degrees(math.asin(0.4))
        upright = math.degrees(math.acos(19 / 20))
        self._move(source, 13)
        self.assertTrue(self.sk.isValid())
        self._assertSweeps([180 + level - upright, 360 + upright - level])
        self._move(source, 0)
        self._assertSweeps(before)

    def testAngleTakesACutterPastTheOther(self):
        """Onshape row tb-3: two lines through the centre; at 30 degrees both arcs are 185 and overlap"""
        a, b = math.radians(35), math.radians(120)
        lines = [
            _line(-30 * math.cos(d), -30 * math.sin(d), 30 * math.cos(d), 30 * math.sin(d))
            for d in (a, b)
        ]
        self._sketch(
            [_circle(0, 0, 20)] + lines,
            [C("Coincident", 0, 3, -1, 1)]
            + [C("Symmetric", i, 1, i, 2, -1, 1) for i in (1, 2)],
            {
                "r": ("Radius", 0, 20.0),
                "l1": ("Distance", 1, 60.0),
                "l2": ("Distance", 2, 60.0),
                "a1": ("Angle", 1, a),
                "a2": ("Angle", 2, b),
            },
            [(5, 20), (-5, -20)],
        )
        for angle, sweep in ((60, 155), (40, 175), (30, 185), (120, 95)):
            with self.subTest(angle=angle):
                self._set("a2", angle, App.Units.Angle)
                self._assertSweeps([sweep, sweep])

    def testUsedCutterInside(self):
        """the arcs follow while the cutters cross inside the circle, also past half a turn"""
        source = self._usedCutters()
        for x in (-16, 5, 12):
            self._move(source, x)
            first = 180 - math.degrees(math.asin(0.4))
            last = 360 - math.degrees(math.acos((6 + x) / 20))
            self._assertSweeps([last - first, 180 - last + first])

    # ---- a dimension moves the arc's ends past each other
    def testBulgeRead(self):
        self._bulge()
        self._set("h", 9)
        self._assertSweeps([math.degrees(0.0718)], delta=0.02)  # Onshape: 0.718 long

    def testBulgePast(self):
        self._bulge()
        before = self._sweeps()
        for height in (8.5, 7.8, 7.4, 7, 6.8, 6):
            with self.subTest(height=height):
                self._set("h", height)
                self.assertFalse(self._covers(0, 13), self._sweeps())
                self._set("h", 13)
                self._assertSweeps(before)

    def testBulgePastByANewDimension(self):
        """the height is typed as it is placed, by hand or by a script"""
        for how in ("addConstraintAsUser", "addConstraint"):
            with self.subTest(how=how):
                self._bulge()
                before = self._sweeps()
                self.sk.delConstraint([c.Name for c in self.sk.Constraints].index("h"))
                self.doc.recompute()
                index = getattr(self.sk, how)(C("DistanceY", -1, 1, 5, 3, 7.0))
                self.doc.recompute()
                self.assertTrue(self.sk.isValid())
                self.assertFalse(self._covers(0, 13), self._sweeps())
                self.sk.setDatum(index, App.Units.Quantity(13, App.Units.Length))
                self.doc.recompute()
                self._assertSweeps(before)

    def testBulgeBetweenUsedEdges(self):
        """a used edge takes the ends past each other: said, and as drawn when it comes back"""
        source = self.doc.addObject("Part::Feature", "Source")
        source.Shape = _line(-10, 5, 50, 5).toShape()
        self.doc.recompute()
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sk.addExternal("Source", "Edge1")
        half = math.asin(0.3)
        x = 10 * math.cos(half)
        self._finish(
            [Part.ArcOfCircle(_circle(0, 2, 10), -half, half), _line(x, 5, x, 20)],
            [
                C("PointOnObject", 0, 3, -2),
                C("Coincident", 0, 2, 1, 1),
                C("Vertical", 1),
                C("PointOnObject", 0, 1, 1),
                C("PointOnObject", 0, 2, -3),
            ],
            {"r": ("Radius", 0, 10.0), "h": ("DistanceY", -1, 1, 0, 3, 2.0),
             "top": ("DistanceY", -1, 1, 1, 2, 20.0)},
        )
        before = self._sweeps()
        for shift in (-3.5, -5):
            source.Placement = App.Placement(V(0, shift, 0), App.Rotation())
            self.doc.recompute()
            self.assertLess(max(self._sweeps()), 180)
            self.assertFalse(self.sk.isValid())
        source.Placement = App.Placement()
        self.doc.recompute()
        self.assertTrue(self.sk.isValid())
        self._assertSweeps(before)

    def testBulgePastInSteps(self):
        self._bulge()
        for tenths in range(129, 77, -1):
            self._set("h", tenths / 10)
        self.assertFalse(self._covers(0, 13), self._sweeps())

    def testBulgePastAfterReopening(self):
        self._bulge()
        before = self._sweeps()
        self._set("h", 7)
        self._reopen()
        self.assertFalse(self._covers(0, 13), self._sweeps())
        self._set("h", 13)
        self._assertSweeps(before)

    def testBulgePastUndone(self):
        self.doc.UndoMode = 1
        self._bulge()
        before = self._sweeps()
        self.doc.openTransaction("Edit")
        self._set("h", 7)
        self.doc.commitTransaction()
        self.assertFalse(self._covers(0, 13), self._sweeps())
        self.doc.undo()
        self.doc.recompute()
        self._assertSweeps(before)

    # ---- what has to stay
    def testSectorFollowsItsAngle(self):
        """an arc between two spokes has the length their Angle asks for, also the long way"""
        a = math.radians(40)
        self._sketch(
            [
                _line(0, 0, 20, 0),
                _line(0, 0, 20 * math.cos(a), 20 * math.sin(a)),
                Part.ArcOfCircle(_circle(0, 0, 20), 0, a),
            ],
            [C("Coincident", i, pos, -1, 1) for i, pos in ((0, 1), (1, 1), (2, 3))]
            + [C("Horizontal", 0), C("Coincident", 2, 1, 0, 2), C("Coincident", 2, 2, 1, 2)],
            {"r": ("Radius", 2, 20.0), "g": ("Angle", 0, 1, 1, 1, a)},
        )
        for angle, sweep in ((270, 270), (40, 40), (-30, 330), (40, 40), (200, 200), (359, 359)):
            with self.subTest(angle=angle):
                self._set("g", angle, App.Units.Angle)
                self._assertSweeps([sweep])

    def testBulgeFollowsItsRadius(self):
        for width in (True, False):
            self._bulge()
            if not width:
                self.sk.delConstraint([c.Name for c in self.sk.Constraints].index("w"))
                self.doc.recompute()
            for radius in (12, 30, 9, 4.5, 10):
                with self.subTest(radius=radius, width=width):
                    self._set("r", radius)
                    half = math.degrees(math.asin(math.sqrt(19) / radius))
                    self._assertSweeps([2 * half])

    def testArcGrowsPastThreeQuarters(self):
        """a circle cut by one level line: the arc that is left grows as the line goes up"""
        self._sketch(
            [_circle(0, 0, 20), _line(-30, 8, 30, 8)],
            [C("Coincident", 0, 3, -1, 1), C("Horizontal", 1)],
            {"r": ("Radius", 0, 20.0), "h": ("DistanceY", -1, 1, 1, 1, 8.0)},
            [(0, 20)],
        )
        for height in (17.6, 19.9, -15, 8):
            self._set("h", height)
            self._assertSweeps([180 + 2 * math.degrees(math.asin(height / 20))])

    def testTangentBendRunsOn(self):
        """Onshape row tr3-2: a round tangent to both arms runs a loop past straight on"""
        a = math.radians(30)
        x, y = 40 + 8 * math.sin(a), 8 - 8 * math.cos(a)
        arc = Part.ArcOfCircle(_circle(40, 8, 8), -math.pi / 2, -math.pi / 2 + a)
        arm = _line(x, y, x + 35 * math.cos(a), y + 35 * math.sin(a))
        self._sketch(
            [_line(0, 0, 40, 0), arc, arm],
            [
                C("Coincident", 0, 1, -1, 1),
                C("Horizontal", 0),
                C("Tangent", 0, 2, 1, 1),
                C("Tangent", 1, 2, 2, 1),
            ],
            {
                "a": ("Distance", 0, 40.0),
                "b": ("Distance", 2, 35.0),
                "r": ("Radius", 1, 8.0),
                "g": ("Angle", 0, 1, 2, 1, a),
            },
        )
        for angle, sweep in ((10, 10), (-10, 350), (30, 30), (-30, 330), (30, 30), (-1, 359)):
            with self.subTest(angle=angle):
                self._set("g", angle, App.Units.Angle)
                self._assertSweeps([sweep])
