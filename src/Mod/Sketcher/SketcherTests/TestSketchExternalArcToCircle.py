# SPDX-License-Identifier: LGPL-2.1-or-later

"""A projected arc that a refine fuses into its whole circle (ops#1464).

Since the refine fuses a circle split into arcs on faces it merges (ops#1428), a link to one piece
resolves to the fused circle: the projection gives a `Circle` where the sketch saved an
`ArcOfCircle`. The arc continues as the circle when no constraint uses its start or end: a point
on its curve, or its centre, holds on the whole circle (Onshape has the whole circle there, and a
Use of it is a circle). A constraint on an end, on the middle, or on the length or span can't
carry over: that sketch still fails, naming the lost geometry (decision 150). The other way round
too: a projected circle that its source now gives as an arc of the same circle (Refine back off,
or an edit that cuts the rim) continues as the arc under the same rule.

The model: a 40 x 40 x 10 block, then two pads from z = 10, each a half disk of radius R about
(20, 20), x >= 20 and x <= 20, 5 high. Refine off, the boss's foot rim at z = 10 is two arcs; the
sketch (on the XY plane, offset to z = 10) projects the one at x >= 20. Refine on in the second
pad, the boss's walls merge and the foot rim is one circle that carries both pieces' names. (The
top rim, where the walls and the top faces both merge, is named from its faces instead, so a link
to one of its pieces goes missing: a separate gap, ops#1464.) Designed geometry; results are
judged geometrically."""

import math
import unittest

import FreeCAD
import Part
import Sketcher

App = FreeCAD
V = App.Vector
R = 8.0
C = V(20, 20, 10)
TOL = 1e-6


def half_disk(sketch, side):
    """A half disk of radius R about (20, 20) on the side x >= 20 (side 1) or x <= 20 (side -1)."""
    top, bottom = V(20, 20 + R, 0), V(20, 20 - R, 0)
    start = -math.pi / 2 if side > 0 else math.pi / 2
    circle = Part.Circle(V(20, 20, 0), V(0, 0, 1), R)
    sketch.addGeometry(Part.ArcOfCircle(circle, start, start + math.pi))
    sketch.addGeometry(Part.LineSegment(top, bottom))


class TestSketchExternalArcToCircle(unittest.TestCase):
    def setUp(self):
        if "BUILD_PART_DESIGN" not in App.__cmake__:
            self.skipTest("needs PartDesign")
        self.doc = App.newDocument("TestSketchExternalArcToCircle")
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        xy = self.body.Origin.OriginFeatures[3]
        block = self.body.newObject("Sketcher::SketchObject", "Block")
        block.AttachmentSupport = [(xy, "")]
        block.MapMode = "FlatFace"
        corners = [V(0, 0, 0), V(40, 0, 0), V(40, 40, 0), V(0, 40, 0)]
        for p, q in zip(corners, corners[1:] + corners[:1]):
            block.addGeometry(Part.LineSegment(p, q))
        pad = self.body.newObject("PartDesign::Pad", "BlockPad")
        pad.Profile = block
        pad.Length = 10
        self.halves = []
        for side in (1, -1):
            sketch = self.body.newObject("Sketcher::SketchObject", "Half%d" % len(self.halves))
            sketch.AttachmentSupport = [(xy, "")]
            sketch.MapMode = "FlatFace"
            sketch.AttachmentOffset = App.Placement(V(0, 0, 10), App.Rotation())
            half_disk(sketch, side)
            half = self.body.newObject("PartDesign::Pad", "HalfPad%d" % len(self.halves))
            half.Profile = sketch
            half.Length = 5
            half.Refine = False
            self.halves.append(half)
        self.doc.recompute()
        self.boss = self.halves[-1]
        self.assertTrue(self.boss.isValid())

        self.sketch = self.body.newObject("Sketcher::SketchObject", "OnTop")
        self.sketch.AttachmentSupport = [(xy, "")]
        self.sketch.MapMode = "FlatFace"
        self.sketch.AttachmentOffset = App.Placement(V(0, 0, 10), App.Rotation())
        self.doc.recompute()
        self.sketch.addExternal(self.boss.Name, self.rimPiece())

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def rimPiece(self):
        """The boss's foot rim arc on the side x >= 20 (refine off: two arcs)."""
        found = []
        for i, edge in enumerate(self.boss.Shape.Edges, 1):
            curve = edge.Curve
            if (
                isinstance(curve, Part.Circle)
                and abs(curve.Radius - R) < TOL
                and curve.Center.isEqual(C, TOL)
                and len(edge.Vertexes) == 2
                and edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2).x > 20 + TOL
            ):
                found.append("Edge%d" % i)
        self.assertEqual(len(found), 1, found)
        return found[0]

    def rimCircles(self):
        return [
            e
            for e in self.boss.Shape.Edges
            if isinstance(e.Curve, Part.Circle)
            and abs(e.Curve.Radius - R) < TOL
            and e.Curve.Center.isEqual(C, TOL)
        ]

    def refineOn(self):
        self.boss.Refine = True
        self.doc.recompute()
        self.assertTrue(self.boss.isValid())
        rim = self.rimCircles()
        self.assertEqual(len(rim), 1, "the refine fuses the rim into one circle (ops#1428)")
        self.assertTrue(rim[0].isClosed())

    def external(self):
        return self.sketch.ExternalGeo[2]  # after the two axes: GeoId -3

    def testPointOnTheArcContinuesOnTheCircle(self):
        line = self.sketch.addGeometry(Part.LineSegment(V(35, 20, 0), V(28, 20, 0)))
        self.sketch.addConstraint(Sketcher.Constraint("PointOnObject", line, 2, -3))
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())
        self.assertIsInstance(self.external(), Part.ArcOfCircle)
        count = self.sketch.ConstraintCount

        self.refineOn()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())
        self.assertNotIn("lost", self.sketch.getStatusString())
        geo = self.external()
        self.assertIsInstance(geo, Part.Circle)
        self.assertNotIsInstance(geo, Part.ArcOfCircle)
        self.assertTrue(geo.Center.isEqual(V(20, 20, 0), TOL))
        self.assertAlmostEqual(geo.Radius, R, delta=TOL)
        self.assertEqual(self.sketch.ConstraintCount, count)
        kept = self.sketch.Constraints[-1]
        self.assertEqual((kept.Type, kept.First, kept.Second), ("PointOnObject", line, -3))
        end = self.sketch.Geometry[line].EndPoint
        self.assertAlmostEqual((end - V(20, 20, 0)).Length, R, delta=1e-5)

    def testRefineBackOffKeepsTheArc(self):
        """The circle saved so continues as the arc again when Refine goes off."""
        line = self.sketch.addGeometry(Part.LineSegment(V(35, 20, 0), V(28, 20, 0)))
        self.sketch.addConstraint(Sketcher.Constraint("PointOnObject", line, 2, -3))
        self.doc.recompute()
        self.refineOn()
        self.assertIsInstance(self.external(), Part.Circle)
        self.boss.Refine = False
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())
        self.assertNotIn("lost", self.sketch.getStatusString())
        arc = self.external()
        self.assertIsInstance(arc, Part.ArcOfCircle)
        middle = arc.value((arc.FirstParameter + arc.LastParameter) / 2)
        self.assertGreater(middle.x, 20 + TOL, "the link resolves to the piece at x >= 20 again")
        kept = self.sketch.Constraints[-1]
        self.assertEqual((kept.Type, kept.First, kept.Second), ("PointOnObject", line, -3))

    def testTheArcsSpanStillFails(self):
        """A reference span of the arc (a lone Angle) reads its ends: it can't carry over."""
        arc = self.external()
        span = arc.LastParameter - arc.FirstParameter
        reference = self.sketch.addConstraint(Sketcher.Constraint("Angle", -3, span))
        self.sketch.setDriving(reference, False)
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())

        self.refineOn()
        self.assertFalse(self.sketch.isValid())
        self.assertIn("lost", self.sketch.getStatusString())

    def testTheArcsMidpointStillFails(self):
        """A point at the arc's middle (Midpoint, which only an arc has) can't carry over."""
        arc = self.external()
        middle = arc.value((arc.FirstParameter + arc.LastParameter) / 2)
        line = self.sketch.addGeometry(Part.LineSegment(V(38, 38, 0), middle))
        self.sketch.addConstraint(Sketcher.Constraint("Midpoint", line, 2, -3))
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())

        self.refineOn()
        self.assertFalse(self.sketch.isValid())
        self.assertIn("lost", self.sketch.getStatusString())

    def testTheArcsLengthStillFails(self):
        """A reference length of the arc reads its ends: it can't carry over."""
        length = self.external().length()
        reference = self.sketch.addConstraint(Sketcher.Constraint("Distance", -3, length))
        self.sketch.setDriving(reference, False)
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())

        self.refineOn()
        self.assertFalse(self.sketch.isValid())
        self.assertIn("lost", self.sketch.getStatusString())

    def testCentreOfTheArcContinues(self):
        line = self.sketch.addGeometry(Part.LineSegment(V(35, 5, 0), V(20, 20, 0)))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", line, 2, -3, 3))
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())

        self.refineOn()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())
        self.assertIsInstance(self.external(), Part.Circle)
        end = self.sketch.Geometry[line].EndPoint
        self.assertTrue(end.isEqual(V(20, 20, 0), 1e-5))

    def testAConstraintOnTheArcsEndStillFails(self):
        arc = self.external()
        self.assertIsInstance(arc, Part.ArcOfCircle)
        start = arc.StartPoint
        line = self.sketch.addGeometry(Part.LineSegment(V(35, 35, 0), start))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", line, 2, -3, 1))
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid(), self.sketch.getStatusString())

        self.refineOn()
        self.assertFalse(self.sketch.isValid())
        self.assertIn("lost", self.sketch.getStatusString())


if __name__ == "__main__":
    unittest.main()
