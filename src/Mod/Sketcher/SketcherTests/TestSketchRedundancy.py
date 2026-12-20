# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1453, ops#1455 part 1a): a tangency at a point the curves already share.
# An edge-to-edge Tangent between a line, circle or arc pair whose curves already share a held
# point (an end Coincident with the other's end, a PointOnObject, or a Coincident with an
# external vertex lying on the other curve) is, at the solution, a combination of that point's
# coincidence rows to first order. The diagnosis then called it redundant and left it out of the
# solve, or called the whole set conflicting after a consistent move of the externals. The solver
# now gets the tangency at that point (angle via point); the saved constraints are unchanged.
# Designed geometry (notes/sketcher-robustness-1455.md): an arc of radius 10 centred at (10, 10)
# from (10, 0) to (20, 10), tangent to the line y = 0 and to the line x = 20. Expectations are
# geometric: a rigid motion of the externals moves the arc by the same motion.

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector

EXACT = 1e-9  # where a consistent edit must put the geometry
AT_REST = 1e-12  # what a recompute at rest must not move


def _motion(name):
    """The rigid motions of the externals the tests apply (all consistent with the sketch)."""
    return {
        "small": App.Placement(V(0.1, 0.05, 0), App.Rotation()),
        "big": App.Placement(V(3.0, -2.0, 0), App.Rotation()),
        "along": App.Placement(V(2.0, 0, 0), App.Rotation()),  # along the first line
        "rot": App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), 2)),
        "both": App.Placement(V(0.1, 0.1, 0), App.Rotation(V(0, 0, 1), 1)),
    }[name]


class TestSketchRedundancy(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchRedundancy")
        self.sources = []

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # helpers

    def _feature(self, name, shape):
        feature = self.doc.addObject("Part::Feature", name)
        feature.Shape = shape
        self.sources.append(feature)
        return feature

    def _sketch(self, vertices=False):
        """The two lines as externals -3 (y = 0, ending at (10, 0)) and -4 (x = 20, starting at
        (20, 10)); with `vertices`, also the points (10, 0) as -5 and (20, 10) as -6."""
        self._feature("L1", Part.LineSegment(V(0, 0, 0), V(10, 0, 0)).toShape())
        self._feature("L2", Part.LineSegment(V(20, 10, 0), V(20, 20, 0)).toShape())
        if vertices:
            self._feature("P1", Part.Vertex(V(10, 0, 0)))
            self._feature("P2", Part.Vertex(V(20, 10, 0)))
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal("L1", "Edge1")
        sk.addExternal("L2", "Edge1")
        if vertices:
            sk.addExternal("P1", "Vertex1")
            sk.addExternal("P2", "Vertex1")
        arc = Part.ArcOfCircle(Part.Circle(V(10, 10, 0), V(0, 0, 1), 10), -math.pi / 2, 0.0)
        self.assertEqual(sk.addGeometry(arc), 0)
        return sk

    def _arcSketch(self, variant):
        sk = self._sketch()
        C = Sketcher.Constraint
        cs = {
            # no redundancy: Coincident at both ends, Tangent to the first line only (DoF 0)
            "edge1": [C("Coincident", 0, 1, -3, 2), C("Tangent", 0, -3), C("Coincident", 0, 2, -4, 1)],
            # one real redundancy: Coincident at both ends and Tangent to both lines
            "edge": [
                C("Coincident", 0, 1, -3, 2),
                C("Tangent", 0, -3),
                C("Coincident", 0, 2, -4, 1),
                C("Tangent", 0, -4),
            ],
            # what Trim leaves: PointOnObject at the cut end and the kept edge tangency (DoF 0)
            "pointon": [
                C("PointOnObject", 0, 1, -3),
                C("Tangent", 0, -3),
                C("Coincident", 0, 2, -4, 1),
                C("Tangent", 0, -4),
            ],
            # the stock GUI's form: end-to-end tangency
            "endtangent": [C("Tangent", 0, 1, -3, 2), C("Coincident", 0, 2, -4, 1)],
        }[variant]
        sk.addConstraint(cs)
        self.doc.recompute()
        return sk

    def _move(self, placement, only=None):
        for feature in self.sources if only is None else [only]:
            feature.Placement = placement
        self.doc.recompute()

    def _assertArc(self, sk, center, radius=10.0, tol=EXACT):
        arc = sk.Geometry[0]
        self.assertLess((arc.Center - center).Length, tol, "centre {} for {}".format(arc.Center, center))
        self.assertLess(abs(arc.Radius - radius), tol, "radius {}".format(arc.Radius))

    def _assertTangentToX(self, sk, tol=EXACT):
        """The arc touches y = 0 from above: centre height equals the radius."""
        arc = sk.Geometry[0]
        self.assertLess(abs(arc.Center.y - arc.Radius), tol)
        self.assertGreater(arc.Center.y, 0.0)

    def _assertHolds(self, sk):
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(list(sk.ConflictingConstraints), [])
        self.assertEqual(list(sk.MalformedConstraints), [])
        self.assertNotIn("Invalid", sk.State)

    # T1: a tangency at a shared point is not redundant, and a rigid edit solves exactly

    def testSharedPointTangencyIsNotRedundant(self):
        sk = self._arcSketch("edge1")
        self._assertHolds(sk)
        self.assertEqual(list(sk.RedundantConstraints), [])
        self.assertEqual(sk.DoF, 0)

    def testSharedPointTangencyFollowsATranslation(self):
        for name in ("small", "big"):
            with self.subTest(motion=name):
                sk = self._arcSketch("edge1")
                self._move(_motion(name))
                self._assertHolds(sk)
                self._assertArc(sk, _motion(name).multVec(V(10, 10, 0)))
                self.assertEqual(list(sk.RedundantConstraints), [])
                App.closeDocument(self.doc.Name)
                self.setUp()

    # T2: one real redundancy among held tangencies, the externals moved rigidly

    def testRedundantPairFollowsRigidMotions(self):
        for variant in ("edge", "pointon"):
            for name in ("small", "big", "along", "rot"):
                with self.subTest(variant=variant, motion=name):
                    sk = self._arcSketch(variant)
                    self._move(_motion(name))
                    self._assertHolds(sk)
                    self._assertArc(sk, _motion(name).multVec(V(10, 10, 0)))
                    # edge: 6 equations on 5 DoF, one real redundancy; pointon: 5 on 5, none
                    self.assertEqual(len(sk.RedundantConstraints), 1 if variant == "edge" else 0)
                    self.assertEqual(sk.DoF, 0)
                    App.closeDocument(self.doc.Name)
                    self.setUp()

    # T3: a real conflict is still one, and the solve around it keeps the arc on the first line

    def testMovingOneLineIsStillAConflict(self):
        sk = self._arcSketch("edge")
        self._move(App.Placement(V(0.1, 0, 0), App.Rotation()), only=self.sources[1])
        self.assertNotEqual(sk.solve(), 0)
        conflicting = list(sk.ConflictingConstraints)  # 1-based
        self.assertTrue(set(conflicting) & {3, 4}, conflicting)  # L2's Coincident or Tangent
        self.doc.recompute()
        arc = sk.Geometry[0]
        self.assertLess((arc.StartPoint - V(10, 0, 0)).Length, 1e-6)
        self._assertTangentToX(sk, 1e-6)

    # T4: ops#1453's shape: the arc's ends Coincident with external vertices on the lines

    def _vertexSketch(self):
        sk = self._sketch(vertices=True)
        C = Sketcher.Constraint
        sk.addConstraint(
            [
                C("Coincident", 0, 1, -5, 1),
                C("Tangent", 0, -3),
                C("Coincident", 0, 2, -6, 1),
                C("Tangent", 0, -4),
            ]
        )
        self.doc.recompute()
        return sk

    def testExternalVertexPairAtRest(self):
        sk = self._vertexSketch()
        self._assertHolds(sk)
        self.assertEqual(sk.DoF, 0)
        self.assertEqual(len(sk.RedundantConstraints), 1)
        self._assertArc(sk, V(10, 10, 0), tol=AT_REST)

    def testExternalVertexPairFollowsRigidMotions(self):
        for name in ("small", "both"):
            with self.subTest(motion=name):
                sk = self._vertexSketch()
                self._move(_motion(name))
                self._assertHolds(sk)
                self._assertArc(sk, _motion(name).multVec(V(10, 10, 0)))
                App.closeDocument(self.doc.Name)
                self.setUp()

    def testExternalVertexMovedAloneIsAConflict(self):
        sk = self._vertexSketch()
        self._move(App.Placement(V(0.1, 0, 0), App.Rotation()), only=self.sources[3])
        self.assertNotEqual(sk.solve(), 0)
        self.assertTrue(list(sk.ConflictingConstraints))

    # T5: two arcs end to end with an edge tangency: a radius edit keeps the joint tangent

    def testArcArcJointStaysTangent(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        a = sk.addGeometry(Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10), 0.0, math.pi / 2))
        b = sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(0, 20, 0), V(0, 0, 1), 10), -math.pi / 2, 0.0)
        )
        C = Sketcher.Constraint
        sk.addConstraint(
            [
                C("Coincident", a, 3, -1, 1),
                C("PointOnObject", a, 1, -1),
                C("Radius", a, 10.0),
                C("Coincident", a, 2, b, 1),
                C("Tangent", a, b),
                C("Radius", b, 10.0),
            ]
        )
        self.doc.recompute()
        self._assertHolds(sk)
        self.assertEqual(list(sk.RedundantConstraints), [])
        for index, value in ((5, 7.0), (2, 12.0)):
            sk.setDatum(index, App.Units.Quantity("{} mm".format(value)))
            self.doc.recompute()
            self._assertHolds(sk)
            arcA, arcB = sk.Geometry[a], sk.Geometry[b]
            joint = arcA.EndPoint
            self.assertLess((arcB.StartPoint - joint).Length, EXACT)
            # outside tangency: the joint on the segment between the centres
            ca, cb = arcA.Center, arcB.Center
            self.assertLess(abs((cb - ca).Length - arcA.Radius - arcB.Radius), EXACT)
            self.assertLess(abs((joint - ca).cross(cb - ca).Length) / (cb - ca).Length, EXACT)
            self.assertEqual(list(sk.RedundantConstraints), [])

    # T6: a drag keeps the tangency at the shared point, on the same side

    def testDragKeepsTheTangency(self):
        sk = self._sketch()
        C = Sketcher.Constraint
        sk.addConstraint([C("Coincident", 0, 1, -3, 2), C("Tangent", 0, -3)])
        self.doc.recompute()
        self._assertHolds(sk)
        self.assertEqual(list(sk.RedundantConstraints), [])
        self.assertEqual(sk.DoF, 2)
        for target in (V(22, 12, 0), V(25, 8, 0), V(18, 15, 0)):
            sk.moveGeometry(0, 2, target, False)
            arc = sk.Geometry[0]
            self.assertLess((arc.StartPoint - V(10, 0, 0)).Length, 1e-6)
            self._assertTangentToX(sk, 1e-6)
            self.assertLess((arc.EndPoint - target).Length, 1e-2)  # a drag step, not a solve

    # guards: what passes without the change and must still pass

    def testEndToEndTangencyFollowsAMove(self):
        sk = self._arcSketch("endtangent")
        self._move(_motion("small"))
        self._assertHolds(sk)
        self._assertArc(sk, _motion("small").multVec(V(10, 10, 0)))

    def testRecomputeAtRestMovesNothing(self):
        for variant in ("edge1", "edge", "pointon"):
            with self.subTest(variant=variant):
                sk = self._arcSketch(variant)
                sk.touch()
                self.doc.recompute()
                self._assertHolds(sk)
                self._assertArc(sk, V(10, 10, 0), tol=AT_REST)
                App.closeDocument(self.doc.Name)
                self.setUp()

    def testUnderDefinedArcKeepsItsFreeEnd(self):
        # Coincident and Tangent at the start, the radius fixed: DoF 1, the end angle. A move of
        # the line along itself carries the arc rigidly (least motion): the end angle stays.
        sk = self._sketch()
        C = Sketcher.Constraint
        sk.addConstraint([C("Coincident", 0, 1, -3, 2), C("Tangent", 0, -3), C("Radius", 0, 10.0)])
        self.doc.recompute()
        self._assertHolds(sk)
        self.assertEqual(sk.DoF, 1)
        self._move(_motion("along"))
        self._assertHolds(sk)
        arc = sk.Geometry[0]
        self.assertLess((arc.Center - V(12, 10, 0)).Length, 1e-6)
        self.assertLess((arc.EndPoint - V(22, 10, 0)).Length, 1e-6)

    def testEllipseTangencyKeepsTheEdgeForm(self):
        # An arc of ellipse ending on a line with an edge tangency: not a pair the change applies
        # to; it solves at rest as before.
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        line = sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(20, 0, 0)))
        ellipse = Part.Ellipse(V(0, 5, 0), 10, 5)
        arc = sk.addGeometry(Part.ArcOfEllipse(ellipse, -math.pi / 2, 0.0))
        C = Sketcher.Constraint
        sk.addConstraint([C("Coincident", arc, 1, line, 1), C("Tangent", line, arc)])
        self.doc.recompute()
        self.assertEqual(list(sk.MalformedConstraints), [])
        self.assertNotIn("Invalid", sk.State)
