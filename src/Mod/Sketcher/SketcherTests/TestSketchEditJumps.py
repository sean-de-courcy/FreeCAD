# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1604: an edited dimension leaves a part that it need not move where it is, also one drawn close to its mirror image (notes/edit-jumps-1604.md)."""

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


class TestSketchEditJumps(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchEditJumps")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # ---- helpers
    def _joint(self, degrees, height, free=False):
        """Two arcs of one circle (centre 40, 30, radius 5). Their joint lies `degrees` beside the circle's
        extreme and is held by its horizontal distance alone, so it has a second place, mirrored across the
        centre. Beside them a point `height` over the first one (the dimension Height), and two that follow
        it. free: the first arc's start is not held"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        t = math.radians(degrees)
        top = 5 + height
        for x, y in ((10, 5), (30, top), (35, top + 3), (40, top + 6)):
            sk.addGeometry(Part.Point(V(x, y, 0)))
        circle = Part.Circle(V(40, 30, 0), V(0, 0, 1), 5)
        sk.addGeometry(Part.ArcOfCircle(circle, -math.pi / 2, t))
        sk.addGeometry(Part.ArcOfCircle(circle, t, math.pi))
        constraints = [
            C("DistanceX", -1, 1, 0, 1, 10),
            C("DistanceY", -1, 1, 0, 1, 5),
            C("DistanceX", 0, 1, 1, 1, 20),
            C("DistanceX", 1, 1, 2, 1, 5),
            C("DistanceY", 1, 1, 2, 1, 3),
            C("DistanceX", 2, 1, 3, 1, 5),
            C("DistanceY", 2, 1, 3, 1, 3),
            C("Coincident", 4, 2, 5, 1),
            C("Coincident", 4, 3, 5, 3),
            C("Radius", 4, 5),
            C("DistanceX", 0, 1, 4, 3, 30),
            C("DistanceY", 0, 1, 4, 3, 25),
            C("DistanceX", -1, 1, 4, 2, 40 + 5 * math.cos(t)),
            C("Horizontal", 5, 2, 5, 3),
        ]
        if not free:
            constraints.append(C("Vertical", 4, 1, 4, 3))
        sk.addConstraint(constraints)
        sk.renameConstraint(sk.addConstraint(C("DistanceY", 0, 1, 1, 1, height)), "Height")
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 1 if free else 0)
        self._assertJoint(sk, degrees, height)
        return sk

    def _set(self, sk, value, name="Height", dof=0):
        sk.setDatum(name, App.Units.Quantity(value, App.Units.Length))
        # before any further solve: what the edit itself left
        points = lambda: [sk.getPoint(i, pos) for i, geo in enumerate(sk.Geometry)
                          for pos in ((1,) if isinstance(geo, Part.Point) else (1, 2))]
        left = points()
        self.assertEqual(sk.DoF, dof)
        self.assertEqual(sk.FullyConstrained, dof == 0)
        self.assertEqual(list(sk.RedundantConstraints), [])
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertNotIn("Warning", sk.State)
        for before, after in zip(left, points()):
            self.assertLess((after - before).Length, TOL, "a further solve moved it")

    def _assertPoint(self, point, x, y, what):
        self.assertLess((point - V(x, y, 0)).Length, TOL, f"{what}: {point}, expected ({x}, {y})")

    def _assertJoint(self, sk, degrees, height):
        """the edited dimension and what follows it, and both arcs as drawn"""
        for i, (x, y) in enumerate(((10, 0), (30, height), (35, height + 3), (40, height + 6))):
            self._assertPoint(sk.getPoint(i, 1), x, 5 + y, f"point {i}")
        t = math.radians(degrees)
        for i, pos in ((4, 2), (5, 1)):
            self._assertPoint(sk.getPoint(i, pos), 40 + 5 * math.cos(t), 30 + 5 * math.sin(t), f"joint of arc {i}")
        for i, sweep in ((4, math.pi / 2 + t), (5, math.pi - t)):
            arc = sk.Geometry[i]
            self._assertPoint(arc.Center, 40, 30, f"centre of arc {i}")
            self.assertAlmostEqual(arc.Radius, 5, delta=TOL)
            self.assertAlmostEqual(arc.length(), 5 * sweep, delta=1e-5)

    def _tooth(self):
        """a round (0) with two teeth, one of them (4, 5, 6) held by its side's length and distance from
        the origin and by the height of a point (7) on it: turned a little, it meets all of that too.
        Across is the horizontal distance between the two teeth"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        circle = Part.Circle(V(0, 0, 0), V(0, 0, 1), 24.5)
        line = lambda a, b: Part.LineSegment(V(*a, 0), V(*b, 0))
        sk.addGeometry(Part.ArcOfCircle(circle, 0.317899, 6.314389))
        sk.addGeometry([
            line((24.488087, 0.763900), (30.644406, 1.849426)),
            line((30.644406, 1.849426), (29.428870, 8.743078)),
            line((29.428870, 8.743078), (23.272551, 7.657552)),
            line((-12.905623, 20.825253), (-16.923856, 25.614096)),
            line((-16.923856, 25.614096), (-22.286167, 21.114583)),
            line((-22.286167, 21.114583), (-18.267934, 16.325740)),
        ])
        sk.addGeometry([Part.Point(V(-9.853224, 17.187623, 0)), Part.Point(V(19.811530, -0.060688, 0))], True)
        sk.addConstraint([
            C("Coincident", 0, 3, -1, 1), C("Coincident", 1, 2, 2, 1), C("Coincident", 2, 2, 3, 1),
            C("Coincident", 4, 2, 5, 1), C("Coincident", 5, 2, 6, 1), C("Equal", 2, 5), C("Distance", 5, 7),
            C("DistanceY", 7, 1, 6, 1, 3.926976), C("DistanceY", 8, 1, 7, 1, 17.248311),
            C("DistanceX", 8, 1, 2, 1, 10.832885), C("DistanceY", 0, 3, 7, 1, 17.187623),
            C("Distance", -1, 1, 5, 30.5), C("Perpendicular", 4, 5), C("Parallel", 4, 6),
            C("PointOnObject", 7, 1, 4), C("Radius", 0, 24.5), C("PointOnObject", 6, 2, 0),
            C("PointOnObject", 4, 1, 0), C("Coincident", 0, 1, 3, 2), C("Perpendicular", 1, 2),
            C("Coincident", 0, 2, 1, 1), C("Parallel", 1, 3), C("PointOnObject", 8, 1, 1),
            C("Distance", 3, 6.251289), C("Distance", 6, 6.251289),
        ])
        sk.renameConstraint(sk.addConstraint(C("DistanceX", 6, 1, 8, 1, 42.097697)), "Across")
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 0)
        return sk

    def _assertToothStays(self, sk, value):
        ends = [(i, pos) for i in (4, 5, 6) for pos in (1, 2)] + [(7, 1)]
        before = {end: sk.getPoint(*end) for end in ends}
        self._set(sk, value, "Across")
        self.assertAlmostEqual(sk.getPoint(8, 1).x - sk.getPoint(6, 1).x, value, delta=TOL)
        for end, point in before.items():
            self._assertPoint(sk.getPoint(*end), point.x, point.y, f"tooth, {end}")

    # ---- the joint stays where it is drawn
    def testJointStaysInOneEdit(self):
        for degrees, height, value in (
            (3, 25, 20), (6, 25, 15), (6, 60, 48), (6, 60, 36), (10, 25, 15), (10, 60, 20), (-6, 25, 35), (-6, 25, 50),
        ):
            with self.subTest(degrees=degrees, height=height, value=value):
                sk = self._joint(degrees, height)
                self._set(sk, value)
                self._assertJoint(sk, degrees, value)

    def testJointStaysThereAndBack(self):
        sk = self._joint(6, 60)
        for value in (36, 60, 20, 90, 75):
            self._set(sk, value)
            self._assertJoint(sk, 6, value)

    def testJointStaysByAFormula(self):
        sk = self._joint(6, 60)
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "60 mm")
        self.doc.recompute()
        sk.setExpression("Constraints.Height", "Sheet.A1")
        self.doc.recompute()
        sheet.set("A1", "36 mm")
        self.doc.recompute()
        self._assertJoint(sk, 6, 36)

    def testAReferenceDimensionTellsTheJoint(self):
        sk = self._joint(6, 60)
        across = sk.addConstraint(C("DistanceY", 4, 3, 4, 2, 5 * math.sin(math.radians(6))))
        sk.setDriving(across, False)
        self.doc.recompute()
        self._set(sk, 36)
        self.assertAlmostEqual(sk.Constraints[across].Value, 5 * math.sin(math.radians(6)), delta=TOL)

    def testADragAfterTheEdit(self):
        """nothing is free, so a drag right after the edit leaves the figure"""
        sk = self._joint(6, 60)
        sk.setDatum("Height", App.Units.Quantity(36, App.Units.Length))
        sk.moveGeometry(4, 2, V(45, 29, 0))
        self._assertJoint(sk, 6, 36)

    def testJointStaysInTheFirstEditAfterOpening(self):
        self._joint(6, 60)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "joint.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            sk = self.doc.getObject("Sketch")
            self._set(sk, 36)
            self._assertJoint(sk, 6, 36)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("SketchEditJumps")

    def testAnEditAfterARefusedValueIsTheSameAfterOpening(self):
        """a pitch circle's place that the point can't follow is refused and left out. The next edit gives one
        figure, whether the file was closed between them or not, and keeps the point under the centre (ops#1612)"""
        for refused in (300, 120):
            with self.subTest(refused=refused):
                figures = []
                with tempfile.TemporaryDirectory() as folder:
                    for reopened in (False, True):
                        sk = self._onAPitchCircle("point", -5, 50)[0]
                        sk.setDatum("Height", App.Units.Quantity(refused, App.Units.Length))
                        self.doc.recompute()
                        if reopened:
                            path = os.path.join(folder, "refused.FCStd")
                            self.doc.saveAs(path)
                            App.closeDocument(self.doc.Name)
                            self.doc = App.openDocument(path)
                            sk = self.doc.getObject("Sketch")
                        sk.setDatum("Height", App.Units.Quantity(33, App.Units.Length))
                        self.assertAlmostEqual((sk.getPoint(0, 2) - sk.getPoint(0, 1)).Length, 33, delta=TOL)
                        figures.append(sk.getPoint(2, 1))
                        centre = sk.getPoint(1, 3)
                        under = centre.y - math.sqrt(400 - (figures[-1].x - centre.x) ** 2)
                        self._assertPoint(figures[-1], 60 + 20 * math.cos(math.radians(-5)), under, f"opened {reopened}")
                        App.closeDocument(self.doc.Name)
                        self.doc = App.newDocument("SketchEditJumps")
                self.assertLess((figures[0] - figures[1]).Length, TOL, f"in the session {figures[0]}, opened {figures[1]}")

    def testToothStays(self):
        self._assertToothStays(self._tooth(), 25.2586)

    # ---- what was right stays right
    def testSmallEditsStay(self):
        for degrees, height, value in ((6, 25, 20), (6, 25, 35), (-6, 25, 15), (45, 60, 36), (45, 25, 50)):
            with self.subTest(degrees=degrees, height=height, value=value):
                sk = self._joint(degrees, height)
                self._set(sk, value)
                self._assertJoint(sk, degrees, value)

    def testToothStaysInASmallerEdit(self):
        """here it is the solve with the whole first step that would turn the tooth"""
        self._assertToothStays(self._tooth(), 33.678)

    def testJointKeepsItsSideOfAMovingCentre(self):
        """the edit moves the arcs' centre up along a line and the joint keeps its distance from the origin: it
        stays over the centre, though its mirror place under it is the nearer one"""
        for degrees, slope, value in (
            (4.5, 48, 15), (4.5, 48, 18), (4.5, 60, 16), (4.5, 70, 17), (4.5, 70, 18), (10, 48, 17), (10, 48, 18),
        ):
            with self.subTest(degrees=degrees, slope=slope, value=value):
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                t, a = math.radians(degrees), math.radians(slope)
                foot = V(40 - 12 * math.cos(a), 30 - 12 * math.sin(a), 0)
                circle = Part.Circle(V(40, 30, 0), V(0, 0, 1), 5)
                sk.addGeometry([Part.LineSegment(foot, V(40, 30, 0)),
                                Part.ArcOfCircle(circle, -math.pi / 2, t), Part.ArcOfCircle(circle, t, math.pi)])
                across = 40 + 5 * math.cos(t)
                sk.addConstraint([
                    C("DistanceX", -1, 1, 0, 1, foot.x), C("DistanceY", -1, 1, 0, 1, foot.y), C("Angle", 0, a),
                    C("Coincident", 1, 3, 0, 2), C("Coincident", 1, 2, 2, 1), C("Coincident", 1, 3, 2, 3),
                    C("Radius", 1, 5), C("Vertical", 1, 1, 1, 3), C("Horizontal", 2, 2, 2, 3),
                    C("DistanceX", -1, 1, 1, 2, across),
                ])
                sk.renameConstraint(sk.addConstraint(C("Distance", 0, 12)), "Height")
                self.doc.recompute()
                self._set(sk, value)
                centre = foot + V(math.cos(a), math.sin(a), 0) * value
                self._assertPoint(sk.getPoint(1, 3), centre.x, centre.y, "centre")
                over = math.sqrt(25 - (across - centre.x) ** 2)
                self._assertPoint(sk.getPoint(1, 2), across, centre.y + over, "joint")

    def _onAPitchCircle(self, kind, degrees, slope):
        """a point or a hole on a pitch circle (radius 20), or at the Distance 20 from its centre, `degrees` over the
        centre, held by its horizontal distance alone. The centre is the end of a line of the length Height at
        `slope`. @return the sketch, the point's curve and position, the line's foot, the point's x"""
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        t, a = math.radians(degrees), math.radians(slope)
        foot = V(60 - 30 * math.cos(a), 40 - 30 * math.sin(a), 0)
        at = V(60 + 20 * math.cos(t), 40 + 20 * math.sin(t), 0)
        sk.addGeometry([Part.LineSegment(foot, V(60, 40, 0)), Part.Circle(V(60, 40, 0), V(0, 0, 1), 20),
                        Part.Circle(at, V(0, 0, 1), 2) if kind == "hole" else Part.Point(at)])
        pos = 3 if kind == "hole" else 1
        sk.addConstraint([
            C("DistanceX", -1, 1, 0, 1, foot.x), C("DistanceY", -1, 1, 0, 1, foot.y), C("Angle", 0, a),
            C("Coincident", 1, 3, 0, 2), C("Radius", 1, 20), C("DistanceX", -1, 1, 2, pos, at.x),
            C("Distance", 1, 3, 2, pos, 20) if kind == "distance" else C("PointOnObject", 2, pos, 1),
        ])
        if kind == "hole":
            sk.addConstraint(C("Radius", 2, 2))
        sk.renameConstraint(sk.addConstraint(C("Distance", 0, 30)), "Height")
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(sk.DoF, 0)
        return sk, pos, foot, at.x

    def _assertOnAPitchCircle(self, cases):
        for degrees, slope, value in cases:
            for kind in ("point", "hole", "distance"):
                with self.subTest(kind=kind, degrees=degrees, slope=slope, value=value):
                    sk, pos, foot, x = self._onAPitchCircle(kind, degrees, slope)
                    self._set(sk, value)
                    a = math.radians(slope)
                    centre = foot + V(math.cos(a), math.sin(a), 0) * value
                    self._assertPoint(sk.getPoint(1, 3), centre.x, centre.y, "centre")
                    over = math.copysign(math.sqrt(400 - (x - centre.x) ** 2), degrees)
                    self._assertPoint(sk.getPoint(2, pos), x, centre.y + over, kind)

    def testAPointKeepsItsSideOfAMovingPitchCircle(self):
        """the pitch circle moves up by more than the point's height over its centre: the point's mirror place is the
        nearer one, and the solve with the whole first step ends there"""
        self._assertOnAPitchCircle(((5, 50, 51),))

    def testAPointStaysUnderAMovingPitchCircle(self):
        """the same from under the centre, where the first solve ends at the mirror place"""
        self._assertOnAPitchCircle(((-5, 50, 33), (-5, 50, 39), (-5, 70, 36)))

    def testAPerpendicularEndKeepsItsCrossing(self):
        """a level line ends square on a circle that the edit moves by more than its radius: the far crossing is
        the nearer one to the drawing. A line and a point hang on the circle and on the end"""
        for side, value in ((-1, 20), (1, 80), (-1, 35), (1, 20)):
            with self.subTest(side=side, value=value):
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                end = 50 + side * 10
                sk.addGeometry([
                    Part.LineSegment(V(-15, 0, 0), V(end, 0, 0)), Part.Circle(V(50, 0, 0), V(0, 0, 1), 10),
                    Part.LineSegment(V(50, 0, 0), V(50, 30, 0)), Part.Point(V(end + 3, 8, 0)),
                ])
                sk.addConstraint([
                    C("PointOnObject", 1, 3, -1), C("Radius", 1, 10), C("Perpendicular", 0, 2, 1), C("Horizontal", 0),
                    C("DistanceX", -1, 1, 0, 1, -15), C("Coincident", 2, 1, 1, 3), C("Vertical", 2),
                    C("Distance", 2, 30), C("DistanceX", 0, 2, 3, 1, 3), C("DistanceY", 0, 2, 3, 1, 8),
                ])
                sk.renameConstraint(sk.addConstraint(C("DistanceX", -1, 1, 1, 3, 50)), "Place")
                self.doc.recompute()
                self._set(sk, value, "Place")
                self._assertPoint(sk.getPoint(1, 3), value, 0, "centre")
                self._assertPoint(sk.getPoint(0, 2), value + side * 10, 0, "end")
                self._assertPoint(sk.getPoint(3, 1), value + side * 10 + 3, 8, "point")

    def testAFigureTravelsWithAReferenceEdge(self):
        """one recompute moves the reference edge that holds the pitch circle and changes a dimension beside it:
        the point goes along with the circle, on its own side"""
        for degrees, move in ((5, -12), (12, 5), (12, -25), (-5, 12)):
            with self.subTest(degrees=degrees, move=move):
                sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
                sheet.set("A1", "40 mm")
                sheet.set("B1", "10 mm")
                self.doc.recompute()
                base = self.doc.addObject("Sketcher::SketchObject", "Base")
                base.addGeometry(Part.LineSegment(V(20, 40, 0), V(60, 40, 0)))
                base.addConstraint([C("Horizontal", 0), C("DistanceX", -1, 1, 0, 1, 20), C("Distance", 0, 40)])
                base.renameConstraint(base.addConstraint(C("DistanceY", -1, 1, 0, 1, 40)), "Level")
                base.setExpression("Constraints.Level", f"{sheet.Name}.A1")
                self.doc.recompute()
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                sk.addExternal(base.Name, "Edge1")
                self.doc.recompute()
                t = math.radians(degrees)
                x, y = 60 + 20 * math.cos(t), 20 * math.sin(t)
                end = 1 if sk.ExternalGeo[2].StartPoint.x > 40 else 2
                sk.addGeometry([Part.Circle(V(60, 40, 0), V(0, 0, 1), 20), Part.Point(V(x, 40 + y, 0)),
                                Part.Point(V(100, 10, 0)), Part.Point(V(110, 15, 0))])
                sk.addConstraint([
                    C("Coincident", 0, 3, -3, end), C("Radius", 0, 20), C("PointOnObject", 1, 1, 0),
                    C("DistanceX", -1, 1, 1, 1, x), C("DistanceX", -1, 1, 2, 1, 100),
                    C("DistanceX", 2, 1, 3, 1, 10), C("DistanceY", 2, 1, 3, 1, 5),
                ])
                sk.renameConstraint(sk.addConstraint(C("DistanceY", -1, 1, 2, 1, 10)), "Beside")
                sk.setExpression("Constraints.Beside", f"{sheet.Name}.B1")
                self.doc.recompute()
                self.assertEqual(sk.solve(), 0)
                self.assertEqual(sk.DoF, 0)
                sheet.set("A1", f"{40 + move} mm")
                sheet.set("B1", "13 mm")
                self.doc.recompute()
                self._assertPoint(sk.getPoint(0, 3), 60, 40 + move, "centre")
                self._assertPoint(sk.getPoint(1, 1), x, 40 + move + y, "point")
                self._assertPoint(sk.getPoint(3, 1), 110, 18, "the point beside")

    def testJointFollowsItsOwnDimension(self):
        """drawn in by the dimension that holds it, the joint goes on along the circle on its own side"""
        sk = self._joint(6, 25)
        across = [i for i, c in enumerate(sk.Constraints) if c.Type == "DistanceX" and c.First == -1 and c.Second == 4][0]
        sk.setDatum(across, App.Units.Quantity(43, App.Units.Length))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self._assertPoint(sk.getPoint(4, 2), 43, 34, "joint")

    def testAFreeSketchStillTakesTheEdit(self):
        sk = self._joint(45, 25, free=True)
        self._set(sk, 35, dof=1)
        for i, (x, y) in enumerate(((10, 5), (30, 40), (35, 43), (40, 46))):
            self._assertPoint(sk.getPoint(i, 1), x, y, f"point {i}")
        self._assertPoint(sk.Geometry[4].Center, 40, 30, "centre")

    def testALineKeepsItsCrossingBesideTheJoint(self):
        """one value drives the joint's sketch and the radius of a circle that a line ends on; the line's
        end stays on the near side of it (ops#1586), whatever the joint does"""
        sk = self._joint(6, 25)
        sk.addGeometry([Part.Circle(V(0, 0, 0), V(0, 0, 1), 10), Part.Circle(V(45, 0, 0), V(0, 0, 1), 6),
                        Part.LineSegment(V(10, 0, 0), V(39, 0, 0))])
        sk.addConstraint([
            C("Coincident", 6, 3, -1, 1), C("PointOnObject", 7, 3, -1), C("PointOnObject", 8, 1, 6),
            C("PointOnObject", 8, 2, 7), C("Horizontal", 8), C("PointOnObject", 8, 1, -1), C("Radius", 6, 10),
            C("DistanceX", -1, 1, 7, 3, 45),
        ])
        sk.renameConstraint(sk.addConstraint(C("Radius", 7, 6)), "Round")
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "0 mm")
        self.doc.recompute()
        sk.setExpression("Constraints.Height", "25 mm - Sheet.A1")
        sk.setExpression("Constraints.Round", "6 mm + Sheet.A1 * 2")
        self.doc.recompute()
        self.assertEqual(sk.DoF, 0)
        sheet.set("A1", "10 mm")
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertAlmostEqual(sk.Geometry[7].Radius, 26, delta=TOL)
        self._assertPoint(sk.getPoint(8, 1), 10, 0, "the line's start")
        self._assertPoint(sk.getPoint(8, 2), 19, 0, "the line's end")
        self._assertPoint(sk.getPoint(1, 1), 30, 20, "point 1")
