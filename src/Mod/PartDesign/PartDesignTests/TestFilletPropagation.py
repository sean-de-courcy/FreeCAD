# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH: fillet and chamfer tangent propagation off, as Onshape's (ops#655, notes/loft-options.md, oracle
# fact GB13).
#
# Designed geometry: a slot (lines y = +-5 from x -10..10, half-circle ends r5) padded 10. Onshape's results are
# closed forms: propagation off runs the fillet straight on past the tangent vertices and cuts both round ends
# until it leaves the body: removed = 20 (4 - pi) + 2 * integral of sqrt(25 - y^2) over the corner region
# (y 3..5, z 8..10 outside the r2 circle about (3, 8)) = 20.338. A chamfer 2 the same way removes the triangle
# (y 3..5, z 8..10, (5 - y) + (10 - z) <= 2): 2 * integral of (2 - s) (10 + sqrt(25 - (5 - s)^2)), s 0..2 = 49.120.

import math
import unittest

import FreeCAD
import Part

from PartDesignTests.Scenarios import models

App = FreeCAD
V = App.Vector
SLOT = 10 * (20 * 10 + math.pi * 25)  # 2785.398


def slot():
    return [
        Part.LineSegment(V(-10, 5, 0), V(10, 5, 0)),
        Part.ArcOfCircle(Part.Circle(V(10, 0, 0), V(0, 0, 1), 5), -math.pi / 2, math.pi / 2),
        Part.LineSegment(V(10, -5, 0), V(-10, -5, 0)),
        Part.ArcOfCircle(Part.Circle(V(-10, 0, 0), V(0, 0, 1), 5), math.pi / 2, 3 * math.pi / 2),
    ]


class TestFilletPropagation(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("PartDesignTestFilletPropagation")
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def slotPad(self):
        sketch = models.sketch(self.doc, "Slot", slot(), self.body)
        pad = models.pad(self.body, sketch, 10)
        self.doc.recompute()
        self.assertAlmostEqual(pad.Shape.Volume, SLOT, delta=1e-3)
        return pad

    def edgeName(self, shape, test):
        names = [
            "Edge%d" % (i + 1)
            for i, edge in enumerate(shape.Edges)
            if test(edge)
        ]
        self.assertEqual(len(names), 1, names)
        return names[0]

    def topLine(self, shape, y=5):
        """The top edge of the y = 5 side."""

        def test(edge):
            box = edge.BoundBox
            return (
                isinstance(edge.Curve, Part.Line)
                and abs(box.ZMin - 10) < 1e-6
                and abs(box.ZMax - 10) < 1e-6
                and abs(box.YMin - y) < 1e-6
                and abs(box.YMax - y) < 1e-6
            )

        return self.edgeName(shape, test)

    def fillet(self, base, edges, radius=2.0, **properties):
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, edges)
        fillet.Radius = radius
        for name, value in properties.items():
            setattr(fillet, name, value)
        self.doc.recompute()
        return fillet

    def chamfer(self, base, edges, size=2.0, **properties):
        chamfer = self.body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (base, edges)
        chamfer.Size = size
        for name, value in properties.items():
            setattr(chamfer, name, value)
        self.doc.recompute()
        return chamfer

    def assertResult(self, feature, volume, faces, delta=0.002):
        self.assertTrue(feature.isValid(), feature.getStatusString())
        shape = feature.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, delta=delta)
        self.assertEqual(len(shape.Faces), faces)

    def testPropagationIsOnByDefault(self):
        pad = self.slotPad()
        fillet = self.fillet(pad, [self.topLine(pad.Shape)])
        self.assertTrue(fillet.TangentPropagation)
        # GB13: the whole tangent top loop, V 2726.504, 10 faces
        self.assertResult(fillet, 2726.504, 10)

    def testOffRunsStraightOnThroughTheRoundEnds(self):
        pad = self.slotPad()
        fillet = self.fillet(pad, [self.topLine(pad.Shape)], TangentPropagation=False)
        # GB13: 1 fillet face, V 2765.061, 7 faces, no error
        self.assertResult(fillet, 2765.061, 7)
        cylinders = [f for f in fillet.Shape.Faces if isinstance(f.Surface, Part.Cylinder)]
        spans = [f for f in cylinders if abs(f.Surface.Radius - 2) < 1e-6]
        self.assertEqual(len(spans), 1)
        box = spans[0].BoundBox
        self.assertAlmostEqual(box.XMin, -14, delta=1e-3)
        self.assertAlmostEqual(box.XMax, 14, delta=1e-3)
        self.assertAlmostEqual(box.YMin, 3, delta=1e-6)
        self.assertAlmostEqual(box.YMax, 5, delta=1e-6)

    def testOffOnBothLinesCutsBothSides(self):
        pad = self.slotPad()
        edges = [self.topLine(pad.Shape, 5), self.topLine(pad.Shape, -5)]
        fillet = self.fillet(pad, edges, TangentPropagation=False)
        self.assertResult(fillet, SLOT - 2 * 20.338046, 8)

    def testOffWithoutATangentNeighbourIsTheUsualFillet(self):
        """A box edge has no tangent continuation: off and on are the same fillet."""
        sketch = models.sketch(self.doc, "Square", models.rectangle(0, 0, 10, 10), self.body)
        pad = models.pad(self.body, sketch, 10)
        self.doc.recompute()

        def test(edge):
            box = edge.BoundBox
            return box.ZMin > 9.999 and box.YMax < 1e-6

        fillet = self.fillet(pad, [self.edgeName(pad.Shape, test)], TangentPropagation=False)
        self.assertResult(fillet, 1000 - 10 * 4 * (1 - math.pi / 4), 7)

    def testOffOnAWholeLoopIsTheUsualFillet(self):
        """Every edge of the tangent loop picked: nothing is left to stop at, as with propagation on."""
        pad = self.slotPad()
        shape = pad.Shape
        loop = [
            "Edge%d" % (i + 1)
            for i, edge in enumerate(shape.Edges)
            if edge.BoundBox.ZMin > 9.999
        ]
        self.assertEqual(len(loop), 4)
        fillet = self.fillet(pad, loop, TangentPropagation=False)
        self.assertResult(fillet, 2726.504, 10)

    def testOffOnACurvedEdgeWithATangentNeighbourStops(self):
        pad = self.slotPad()

        def test(edge):
            return isinstance(edge.Curve, Part.Circle) and edge.BoundBox.ZMin > 9.999 and edge.BoundBox.XMin > 0

        fillet = self.fillet(pad, [self.edgeName(pad.Shape, test)], TangentPropagation=False)
        self.assertFalse(fillet.isValid(), "expected a stop")
        self.assertIn("tangent", fillet.getStatusString().lower())

    def testChamferPropagationIsOnByDefault(self):
        pad = self.slotPad()
        chamfer = self.chamfer(pad, [self.topLine(pad.Shape)])
        self.assertTrue(chamfer.TangentPropagation)
        # GB13: the whole tangent top loop, 4 chamfer faces, V 2650.944
        self.assertResult(chamfer, 2650.944, 10)

    def testChamferOffRunsStraightOnThroughTheRoundEnds(self):
        pad = self.slotPad()
        chamfer = self.chamfer(pad, [self.topLine(pad.Shape)], TangentPropagation=False)
        # GB13: 1 planar chamfer face, x -14..14, V 2736.279
        self.assertResult(chamfer, 2736.279, 7)
        normal = V(0, 1, 1).normalize()
        slopes = [
            f
            for f in chamfer.Shape.Faces
            if isinstance(f.Surface, Part.Plane) and abs(abs(f.normalAt(0, 0).dot(normal)) - 1) < 1e-9
        ]
        self.assertEqual(len(slopes), 1)
        box = slopes[0].BoundBox
        self.assertAlmostEqual(box.XMin, -14, delta=1e-3)
        self.assertAlmostEqual(box.XMax, 14, delta=1e-3)

    def dPad(self, wall):
        """The slot's right half: the y = 5 line from x -10 to 10 runs into the round end at x = 10 and ends
        sharp at x = -10, on a flat end (no wall) or on a wall x -14..-10, y -8..8, z 0..20 (a concave corner)."""
        dee = [
            Part.LineSegment(V(-10, 5, 0), V(10, 5, 0)),
            Part.ArcOfCircle(Part.Circle(V(10, 0, 0), V(0, 0, 1), 5), -math.pi / 2, math.pi / 2),
            Part.LineSegment(V(10, -5, 0), V(-10, -5, 0)),
            Part.LineSegment(V(-10, -5, 0), V(-10, 5, 0)),
        ]
        pad = models.pad(self.body, models.sketch(self.doc, "Dee", dee, self.body), 10)
        volume = 10 * (200 + math.pi * 25 / 2)
        if wall:
            sketch = models.sketch(self.doc, "Wall", models.rectangle(-14, -8, -10, 8), self.body)
            pad = models.pad(self.body, sketch, 20)
            volume += 4 * 16 * 20
        self.doc.recompute()
        self.assertAlmostEqual(pad.Shape.Volume, volume, delta=1e-3)
        return pad, volume

    # One round end's share of what the run-out removes past the straight span (GB13's closed forms above)
    FILLET_SPAN = 20 * (4 - math.pi)
    FILLET_END = (20.338046 - FILLET_SPAN) / 2
    CHAMFER_SPAN = 20 * 2
    CHAMFER_END = (49.120 - CHAMFER_SPAN) / 2

    def testOffStopsAtAWall(self):
        """The run-out goes on through the round end, and stops where the line meets the wall: the wall
        keeps its volume (no groove 4 (4 - pi) through it)."""
        pad, volume = self.dPad(wall=True)
        fillet = self.fillet(pad, [self.topLine(pad.Shape)], TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertAlmostEqual(fillet.Shape.Volume, volume - self.FILLET_SPAN - self.FILLET_END, delta=0.002)
        wall = fillet.Shape.common(Part.makeBox(4, 16, 20, V(-14, -8, 0)))
        self.assertAlmostEqual(wall.Volume, 4 * 16 * 20, delta=1e-6)

    def testOffRunsOffAFlatEnd(self):
        """A sharp end with no wall: the body ends there, so nothing is left past it either."""
        pad, volume = self.dPad(wall=False)
        fillet = self.fillet(pad, [self.topLine(pad.Shape)], TangentPropagation=False)
        self.assertResult(fillet, volume - self.FILLET_SPAN - self.FILLET_END, 7)

    def testChamferOffStopsAtAWall(self):
        pad, volume = self.dPad(wall=True)
        chamfer = self.chamfer(pad, [self.topLine(pad.Shape)], TangentPropagation=False)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertAlmostEqual(chamfer.Shape.Volume, volume - self.CHAMFER_SPAN - self.CHAMFER_END, delta=0.002)
        wall = chamfer.Shape.common(Part.makeBox(4, 16, 20, V(-14, -8, 0)))
        self.assertAlmostEqual(wall.Volume, 4 * 16 * 20, delta=1e-6)

    # ops#883: an arc on a hollow (concave) cylinder, oracle 9k's correction of FB1/FB4 and FGC-NS44 #73: the round
    # runs on along its own torus, about the arc's axis, until it leaves the body (notes/runout-arc-883.md)
    NOTCH_R = 5.0

    def notchPad(self, corner=-20, hole=None):
        """A plate x -20..20, y -15..15, z 0..10 with a U notch from its left side: walls y = +-5 from x = -20 to 0
        and a half circle of radius 5 about the origin (x >= 0), hollow. `corner` moves the upper left corner to
        (corner, 15): the side face the upper wall ends on then meets it obliquely; `hole` (x, y, radius) adds a
        round hole through the plate. Returns the pad, its volume and the name of the half circle's top edge."""
        r = self.NOTCH_R
        outline = [
            Part.LineSegment(V(-20, -15, 0), V(20, -15, 0)),
            Part.LineSegment(V(20, -15, 0), V(20, 15, 0)),
            Part.LineSegment(V(20, 15, 0), V(corner, 15, 0)),
            Part.LineSegment(V(corner, 15, 0), V(-20, r, 0)),
            Part.LineSegment(V(-20, r, 0), V(0, r, 0)),
            Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), r), -math.pi / 2, math.pi / 2),
            Part.LineSegment(V(0, -r, 0), V(-20, -r, 0)),
            Part.LineSegment(V(-20, -r, 0), V(-20, -15, 0)),
        ]
        if hole:
            outline.append(Part.Circle(V(hole[0], hole[1], 0), V(0, 0, 1), hole[2]))
        pad = models.pad(self.body, models.sketch(self.doc, "Notch", outline, self.body), 10)
        self.doc.recompute()
        volume = 10 * (40 * 30 - 20 * 2 * r - math.pi * r * r / 2 + (-20 - corner) * (15 - r) / 2)
        if hole:
            volume -= 10 * math.pi * hole[2] ** 2
        self.assertAlmostEqual(pad.Shape.Volume, volume, delta=1e-3)

        def test(edge):
            return (
                isinstance(edge.Curve, Part.Circle)
                and abs(edge.Curve.Radius - r) < 1e-9
                and edge.BoundBox.ZMin > 9.999
            )

        return pad, volume, self.edgeName(pad.Shape, test)

    def torusRunOn(self, radius, span, ends):
        """What the round of radius `radius` on the notch's top rim removes: the corner's section (rho R..R+r,
        depth below the top 0..r, outside the ball's circle) revolved over the arc's `span`, plus at each of `ends`
        tangent ends the run-on, where a point at rho has left the body once its angle past the tangent vertex
        exceeds acos(R / rho) (the wall y = R). Pappus over rho, with rho = R + r - r sin(p) so that the section's
        height r (1 - cos p) is smooth, by the midpoint rule."""
        R, r, n = self.NOTCH_R, radius, 20000
        step = (math.pi / 2) / n
        total = 0.0
        for i in range(n):
            p = (i + 0.5) * step
            rho = R + r - r * math.sin(p)
            height = r * (1 - math.cos(p))
            total += height * rho * (span + ends * math.acos(min(1.0, R / rho))) * r * math.cos(p)
        return total * step

    def testOffOnAHollowArcRunsOnAlongItsTorus(self):
        pad, volume, arc = self.notchPad()
        radius = 1.0
        fillet = self.fillet(pad, [arc], radius=radius, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        removed = self.torusRunOn(radius, math.pi, 2)
        self.assertAlmostEqual(shape.Volume, volume - removed, delta=1e-4)
        # Onshape: the pad's 10 faces and the round's one torus face (the run-ons merged into it).
        # the round's pieces on one torus are one face since the refine merges tori (ops#931)
        self.assertEqual(len(shape.Faces), 11)
        # the walls' top edges stay sharp past where the run-on leaves them, at x = -sqrt((R + r)^2 - R^2)
        leave = -math.sqrt((self.NOTCH_R + radius) ** 2 - self.NOTCH_R ** 2)
        for y in (self.NOTCH_R, -self.NOTCH_R):
            sharp = [
                e
                for e in shape.Edges
                if isinstance(e.Curve, Part.Line)
                and abs(e.BoundBox.ZMin - 10) < 1e-6
                and abs(e.BoundBox.ZMax - 10) < 1e-6
                and abs(e.BoundBox.YMin - y) < 1e-6
                and abs(e.BoundBox.YMax - y) < 1e-6
            ]
            self.assertEqual(len(sharp), 1, y)
            self.assertAlmostEqual(sharp[0].BoundBox.XMin, -20, delta=1e-6)
            self.assertAlmostEqual(sharp[0].BoundBox.XMax, leave, delta=1e-4)
        # the round is the torus about the arc's axis, R + r from it
        # (one face, as Onshape's, since ops#931)
        tori = [f for f in shape.Faces if isinstance(f.Surface, Part.Toroid)]
        self.assertEqual(len(tori), 1)
        for face in tori:
            self.assertAlmostEqual(face.Surface.MajorRadius, self.NOTCH_R + radius, delta=1e-6)
            self.assertAlmostEqual(face.Surface.MinorRadius, radius, delta=1e-6)

    def testOffOnAHollowArcSmallRadius(self):
        """FGC-NS44 #73's radius, 0.4: the same construction, a shorter run-on."""
        pad, volume, arc = self.notchPad()
        fillet = self.fillet(pad, [arc], radius=0.4, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Solids), 1)
        self.assertAlmostEqual(fillet.Shape.Volume, volume - self.torusRunOn(0.4, math.pi, 2), delta=1e-4)
        self.assertEqual(len(fillet.Shape.Faces), 11)

    def testOffOnAHollowArcOnTheBottomFace(self):
        """The same rim on the bottom face: the plane's outside looks down the axis."""
        pad, volume, _ = self.notchPad()

        def test(edge):
            return isinstance(edge.Curve, Part.Circle) and edge.BoundBox.ZMax < 1e-6

        fillet = self.fillet(pad, [self.edgeName(pad.Shape, test)], radius=1.0, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Solids), 1)
        self.assertAlmostEqual(fillet.Shape.Volume, volume - self.torusRunOn(1.0, math.pi, 2), delta=1e-4)
        # Onshape has 11: the round's two Forward pieces on one torus are one face since ops#1122
        # (the refine joins them; 13 before, ops#899 review F2's debt)
        self.assertEqual(len(fillet.Shape.Faces), 11)

    def testOffOnAHollowArcWithOneSharpEnd(self):
        """FGC-NS44 #73's kind: the arc goes on tangentially into a wall at one end; at the other the body turns
        away (the notch's lower part is open, x < 0 and y < 5 removed): one run-on, a plain end."""
        r = self.NOTCH_R
        outline = [
            Part.LineSegment(V(0, -15, 0), V(20, -15, 0)),
            Part.LineSegment(V(20, -15, 0), V(20, 15, 0)),
            Part.LineSegment(V(20, 15, 0), V(-20, 15, 0)),
            Part.LineSegment(V(-20, 15, 0), V(-20, r, 0)),
            Part.LineSegment(V(-20, r, 0), V(0, r, 0)),
            Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), r), -math.pi / 2, math.pi / 2),
            Part.LineSegment(V(0, -r, 0), V(0, -15, 0)),
        ]
        pad = models.pad(self.body, models.sketch(self.doc, "Jay", outline, self.body), 10)
        self.doc.recompute()
        volume = 10 * (20 * 30 + 20 * (15 - r) - math.pi * r * r / 2)
        self.assertAlmostEqual(pad.Shape.Volume, volume, delta=1e-3)

        def test(edge):
            return isinstance(edge.Curve, Part.Circle) and edge.BoundBox.ZMin > 9.999

        fillet = self.fillet(pad, [self.edgeName(pad.Shape, test)], radius=1.0, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Solids), 1)
        self.assertAlmostEqual(fillet.Shape.Volume, volume - self.torusRunOn(1.0, math.pi, 1), delta=1e-4)
        # Onshape has 10, as here since the refine merges tori (ops#931)
        self.assertEqual(len(fillet.Shape.Faces), 10)

    def testOffOnAHollowArcLineEndsOnAnObliqueFace(self):
        """The upper wall's line ends on a side face at 18.4 deg to it (review pr883arc-r1, F1): OCCT's round of the
        line runs on past its far end there (r / tan); Onshape keeps the line sharp over its whole length and takes
        nothing past it, only the arc's torus and its run-ons."""
        pad, volume, arc = self.notchPad(corner=-50)
        fillet = self.fillet(pad, [arc], radius=1.0, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        self.assertEqual(len(shape.Solids), 1)
        far = Part.makeBox(60, 40, 20, V(-70, -20, -5))  # x -70..-10
        self.assertAlmostEqual(pad.Shape.common(far).Volume - shape.common(far).Volume, 0, delta=1e-6)
        self.assertAlmostEqual(shape.Volume, volume - self.torusRunOn(1.0, math.pi, 2), delta=1e-4)
        # Onshape has 11, as here since the refine merges tori (ops#931)
        self.assertEqual(len(shape.Faces), 11)

    def holeRim(self, shape):
        def test(edge):
            return isinstance(edge.Curve, Part.Circle) and abs(edge.Curve.Radius - 2) < 1e-9 and edge.BoundBox.ZMin > 9.999

        return self.edgeName(shape, test)

    def testOffOnAHollowArcWithAnotherRound(self):
        """Another picked edge whose round stays clear of the run-on's column (a hole's top rim, y 9..13): both rounds,
        each as alone."""
        pad, volume, arc = self.notchPad(hole=(-12, 11, 2))
        rim = self.holeRim(pad.Shape)
        alone = self.fillet(pad, [rim], radius=1.0)
        self.assertTrue(alone.isValid(), alone.getStatusString())
        rimRound = volume - alone.Shape.Volume
        fillet = self.fillet(pad, [arc, rim], radius=1.0, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Solids), 1)
        self.assertAlmostEqual(
            fillet.Shape.Volume, volume - rimRound - self.torusRunOn(1.0, math.pi, 2), delta=1e-4
        )

    def twoSlotsPad(self, shift):
        """A plate x -40..20, y -15..15, z 0..10 with two closed slots through it in a row along x, each a half circle
        of radius 5 (x >= its centre) with walls 8 long and a straight closing wall: the first about the origin, the
        second about (-20, `shift`). Returns the pad, its volume and the names of the two half circles' top edges."""
        r = self.NOTCH_R
        outline = [
            Part.LineSegment(V(-40, -15, 0), V(20, -15, 0)),
            Part.LineSegment(V(20, -15, 0), V(20, 15, 0)),
            Part.LineSegment(V(20, 15, 0), V(-40, 15, 0)),
            Part.LineSegment(V(-40, 15, 0), V(-40, -15, 0)),
        ]
        for cx, cy in ((0.0, 0.0), (-20.0, shift)):
            outline += [
                Part.LineSegment(V(cx - 8, cy + r, 0), V(cx, cy + r, 0)),
                Part.ArcOfCircle(Part.Circle(V(cx, cy, 0), V(0, 0, 1), r), -math.pi / 2, math.pi / 2),
                Part.LineSegment(V(cx, cy - r, 0), V(cx - 8, cy - r, 0)),
                Part.LineSegment(V(cx - 8, cy - r, 0), V(cx - 8, cy + r, 0)),
            ]
        pad = models.pad(self.body, models.sketch(self.doc, "Slots", outline, self.body), 10)
        self.doc.recompute()
        volume = 10 * (60 * 30 - 2 * (8 * 2 * r + math.pi * r * r / 2))
        self.assertAlmostEqual(pad.Shape.Volume, volume, delta=1e-3)
        names = []
        for i, edge in enumerate(pad.Shape.Edges):
            if (
                isinstance(edge.Curve, Part.Circle)
                and abs(edge.Curve.Radius - r) < 1e-9
                and edge.BoundBox.ZMin > 9.999
            ):
                names.append("Edge%d" % (i + 1))
        self.assertEqual(len(names), 2)
        return pad, volume, names

    def twoSlotsRounds(self, shift):
        """Review of fork PR 487, M2: two slots' rounded ends in a row, both rims picked. A wall's run-on column runs
        on through the other slot's round; Onshape rounds each arc as alone: the two rounds and their run-ons."""
        pad, volume, arcs = self.twoSlotsPad(shift)
        fillet = self.fillet(pad, arcs, radius=1.0, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume - 2 * self.torusRunOn(1.0, math.pi, 2), delta=1e-4)

    def testOffOnTwoHollowArcsInARow(self):
        """The walls collinear: the first slot's wall columns cross the second's round near its tangent vertices."""
        self.twoSlotsRounds(0.0)

    def testOffOnTwoHollowArcsInARowOffset(self):
        """The second slot moved 3 sideways: the first slot's upper wall column crosses its round mid-arc."""
        self.twoSlotsRounds(3.0)

    def sharpEndPad(self, cy):
        """Review of fork PR 487 round 3, T1: plate x -40..40, y -20..20, padded 10. Pocket A: a wall y = 5 from
        x -8 to 0 going on tangentially into an arc of radius 5 about the origin, from 90 deg down to -30 deg, whose
        end is sharp: the wall there goes straight down. Slot B: a half circle of radius 5 about (20, `cy`) facing
        +x, walls 8 long. Returns the pad and the names of the two arcs' top edges."""
        r = self.NOTCH_R
        c30, s30 = r * math.cos(math.pi / 6), r * math.sin(math.pi / 6)
        outline = [
            Part.LineSegment(V(-40, -20, 0), V(40, -20, 0)),
            Part.LineSegment(V(40, -20, 0), V(40, 20, 0)),
            Part.LineSegment(V(40, 20, 0), V(-40, 20, 0)),
            Part.LineSegment(V(-40, 20, 0), V(-40, -20, 0)),
            Part.LineSegment(V(-8, 5, 0), V(0, 5, 0)),
            Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), r), -math.pi / 6, math.pi / 2),
            Part.LineSegment(V(c30, -s30, 0), V(c30, -10, 0)),
            Part.LineSegment(V(c30, -10, 0), V(-8, -10, 0)),
            Part.LineSegment(V(-8, -10, 0), V(-8, 5, 0)),
            Part.LineSegment(V(12, cy + r, 0), V(20, cy + r, 0)),
            Part.ArcOfCircle(Part.Circle(V(20, cy, 0), V(0, 0, 1), r), -math.pi / 2, math.pi / 2),
            Part.LineSegment(V(20, cy - r, 0), V(12, cy - r, 0)),
            Part.LineSegment(V(12, cy - r, 0), V(12, cy + r, 0)),
        ]
        pad = models.pad(self.body, models.sketch(self.doc, "SharpEnd", outline, self.body), 10)
        self.doc.recompute()
        names = [
            "Edge%d" % (i + 1)
            for i, edge in enumerate(pad.Shape.Edges)
            if isinstance(edge.Curve, Part.Circle) and abs(edge.Curve.Radius - r) < 1e-9 and edge.BoundBox.ZMin > 9.999
        ]
        self.assertEqual(len(names), 2)
        return pad, names

    def testOffOnTwoHollowArcsColumnAcrossASharpEndedArc(self):
        """B's lower column (y 3..4) crosses A's round mid-arc, farther from A's sharp end than the run-on and 2 r:
        each arc as alone."""
        pad, names = self.sharpEndPad(9.0)
        removed = 0.0
        for name in names:
            alone = self.fillet(pad, [name], radius=1.0, TangentPropagation=False)
            self.assertTrue(alone.isValid(), alone.getStatusString())
            removed += pad.Shape.Volume - alone.Shape.Volume
        fillet = self.fillet(pad, names, radius=1.0, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Solids), 1)
        self.assertAlmostEqual(pad.Shape.Volume - fillet.Shape.Volume, removed, delta=1e-4)

    def sharpEndStops(self, cy):
        pad, names = self.sharpEndPad(cy)
        fillet = self.fillet(pad, names, radius=1.0, TangentPropagation=False)
        self.assertFalse(fillet.isValid(), "expected a stop")
        self.assertIn("tangent", fillet.getStatusString().lower())

    def testOffOnTwoHollowArcsColumnAtASharpEndStops(self):
        """B's lower column (y -3..-2) crosses A's round next to its sharp end, where OCCT's round of A alone runs
        past the end's meridian plane (the wall goes straight down): not measured, it stops."""
        self.sharpEndStops(3.0)

    def testOffOnTwoHollowArcsColumnPastASharpEndStops(self):
        """B's lower column (y -4..-3) passes just beyond A's sharp end without crossing its span torus, through what
        OCCT's round of A alone takes past the meridian plane (the fix's review, T1-a): it stops."""
        self.sharpEndStops(2.0)

    def testOffOnAHollowArcAnotherRoundInTheColumnStops(self):
        """Another picked edge whose round reaches into the run-on's column (a hole's top rim 1.5 r from the wall
        line): the column would put the base's material back over it (not measured): it stops."""
        pad, volume, arc = self.notchPad(hole=(-12, 8.5, 2))
        fillet = self.fillet(pad, [arc, self.holeRim(pad.Shape)], radius=1.0, TangentPropagation=False)
        self.assertFalse(fillet.isValid(), "expected a stop")
        self.assertIn("tangent", fillet.getStatusString().lower())

    def testOffOnAHollowArcWithAPickedTangentLineStops(self):
        """The arc and one wall's top edge picked, the other wall's not: Onshape blends the arc into the picked
        line, which the run-out doesn't build (not measured): it stops."""
        pad, volume, arc = self.notchPad()
        fillet = self.fillet(pad, [arc, self.topLine(pad.Shape, self.NOTCH_R)], radius=1.0, TangentPropagation=False)
        self.assertFalse(fillet.isValid(), "expected a stop")
        self.assertIn("tangent", fillet.getStatusString().lower())

    # ops#1247 (FGF-FF1010 #118): a thin nub, its outline picked on both faces. A plate z 0..T whose outline is a
    # stem (walls x = +-A from y 0 to Y0), two hollow flares of radius FLARE tangent to the stem walls, sharp cusps
    # into convex arcs of radius KNOB tangent to a straight top. A block x -A..A, y 0..Y0, z T..T + 2 in front of
    # the stem: on the back face the flares run on into the stem's edges (ops#883); on the front they end sharp at
    # the block. OCCT refuses the eight edges other than the back flares together, though each face's rounds build
    NUB_A, NUB_Y0, FLARE, KNOB, NUB_CUSP = 1.5, 3.0, 1.5, 0.7, math.radians(60)

    def nubPad(self, thickness, cusp=None, knob=None):
        cusp = self.NUB_CUSP if cusp is None else cusp
        knob = self.KNOB if knob is None else knob
        a, y0, big, small = self.NUB_A, self.NUB_Y0, self.FLARE, knob
        px = a + big - big * math.cos(cusp)
        py = y0 + big * math.sin(cusp)

        def arc(x, y, radius, first, last):
            return Part.ArcOfCircle(Part.Circle(V(x, y, 0), V(0, 0, 1), radius), first, last)

        outline = [
            Part.LineSegment(V(-a, 0, 0), V(a, 0, 0)),
            Part.LineSegment(V(a, 0, 0), V(a, y0, 0)),
            arc(a + big, y0, big, math.pi - cusp, math.pi),
            arc(px - small, py, small, 0, math.pi / 2),
            Part.LineSegment(V(px - small, py + small, 0), V(small - px, py + small, 0)),
            arc(small - px, py, small, math.pi / 2, math.pi),
            arc(-a - big, y0, big, 0, cusp),
            Part.LineSegment(V(-a, y0, 0), V(-a, 0, 0)),
        ]
        models.pad(self.body, models.sketch(self.doc, "Nub", outline, self.body), thickness)
        block = models.sketch(self.doc, "Block", models.rectangle(-a, 0, a, y0), self.body, z=thickness)
        pad = models.pad(self.body, block, 2.0, name="Block")
        pad.Refine = True
        self.doc.recompute()
        self.assertTrue(pad.isValid(), pad.getStatusString())

        def outlineOn(z):
            return [
                "Edge%d" % (i + 1)
                for i, edge in enumerate(pad.Shape.Edges)
                if abs(edge.BoundBox.ZMin - z) < 1e-7
                and abs(edge.BoundBox.ZMax - z) < 1e-7
                and edge.BoundBox.YMin > y0 - 1e-7
                and edge.BoundBox.YMax > y0 + 1e-7
            ]

        front, back = outlineOn(thickness), outlineOn(0.0)
        self.assertEqual(len(front), 5)
        self.assertEqual(len(back), 5)
        return pad, front, back

    def testOffOnANubsBothFacesRunsOnPerGroup(self):
        """Each face's rounds as alone, the back flares running on along their tori (ops#883): the removed volume is
        the two faces' sum, and the faces Onshape adds: 8 tori (the flares' of major radius FLARE + r, the run-ons
        merged in, and the knobs' of KNOB - r) and the top's 2 cylinders. OCCT adds 4 corner patches at the cusps
        where Onshape's rounds meet directly (ops#1263): every face meets in mitres, built exactly, the back face's
        too since the construction is asked with OCCT's contours (ops#1283)."""
        radius = 0.4
        pad, front, back = self.nubPad(1.0)
        removed = 0.0
        added = 0
        for edges in (front, back):
            alone = self.fillet(pad, edges, radius=radius, TangentPropagation=False)
            self.assertTrue(alone.isValid(), alone.getStatusString())
            removed += pad.Shape.Volume - alone.Shape.Volume
            added += len(alone.Shape.Faces) - len(pad.Shape.Faces)
        fillet = self.fillet(pad, front + back, radius=radius, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(pad.Shape.Volume - shape.Volume, removed, delta=1e-4)
        # no corner patch, on either face (ops#1263, ops#1283)
        self.assertEqual(len(shape.Faces) - len(pad.Shape.Faces), added)
        self.assertEqual(added, 10)
        freeForm = [f for f in shape.Faces if type(f.Surface).__name__ in ("BSplineSurface", "BezierSurface")]
        self.assertEqual(freeForm, [])
        # the knobs' rounds are spindles (KNOB - r < r): built exactly, surfaces of revolution
        tori = [f for f in shape.Faces if type(f.Surface).__name__ in ("Toroid", "SurfaceOfRevolution")]
        flares = [
            f
            for f in tori
            if isinstance(f.Surface, Part.Toroid) and abs(f.Surface.MajorRadius - (self.FLARE + radius)) < 1e-6
        ]
        knobs = [f for f in tori if f not in flares]
        self.assertEqual((len(tori), len(flares), len(knobs)), (8, 4, 4))
        tops = [
            f
            for f in shape.Faces
            if isinstance(f.Surface, Part.Cylinder) and abs(f.Surface.Radius - radius) < 1e-6
        ]
        self.assertEqual(len(tops), 2)
        # the back flares' tori run on past the tangent vertex; the stem's edges stay sharp below, from y 0 to where
        # the torus leaves the wall, Y0 - sqrt((FLARE + r)^2 - FLARE^2)
        leave = self.NUB_Y0 - math.sqrt((self.FLARE + radius) ** 2 - self.FLARE ** 2)
        for x in (self.NUB_A, -self.NUB_A):
            stem = [
                e
                for e in shape.Edges
                if isinstance(e.Curve, Part.Line)
                and e.BoundBox.ZMax < 1e-7
                and abs(e.BoundBox.XMin - x) < 1e-7
                and abs(e.BoundBox.XMax - x) < 1e-7
            ]
            self.assertEqual(len(stem), 1, x)
            self.assertAlmostEqual(stem[0].BoundBox.YMin, 0, delta=1e-6)
            self.assertAlmostEqual(stem[0].BoundBox.YMax, leave, delta=1e-4)
        backFlares = [f for f in flares if f.BoundBox.ZMax < 1.0 - 1e-6]
        self.assertEqual(len(backFlares), 2)
        for face in backFlares:
            self.assertLess(face.BoundBox.YMin, self.NUB_Y0 - 1e-3)

    def testOffOnANubWithSquareCuspsMergesBothRunOns(self):
        """ops#1264: the nub 2 thick, its cusps at 90 deg, knobs of 1. Each back flare's round is one torus face
        with its run-on, on both sides of the mirror plane x = 0: 8 tori, 4 each side, the two back flares of equal
        area, larger than the front ones by the run-on (Onshape: 8 tori and 2 cylinders, each back flare one face
        running on down the stem). The right one stayed two faces: the refine's default area integration measured
        its span piece 1.6e-4 short (ops#1223's adaptive re-check merges it)."""
        radius = 0.4
        knob = 1.0
        pad, front, back = self.nubPad(2.0, cusp=math.pi / 2, knob=knob)
        removed = 0.0
        added = 0
        for edges in (front, back):
            alone = self.fillet(pad, edges, radius=radius, TangentPropagation=False)
            self.assertTrue(alone.isValid(), alone.getStatusString())
            removed += pad.Shape.Volume - alone.Shape.Volume
            added += len(alone.Shape.Faces) - len(pad.Shape.Faces)
        fillet = self.fillet(pad, front + back, radius=radius, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(pad.Shape.Volume - shape.Volume, removed, delta=1e-4)
        # one face per picked edge, as Onshape (no corner patch at a 90 deg cusp)
        self.assertEqual(len(shape.Faces) - len(pad.Shape.Faces), added)
        self.assertEqual(added, 10)
        tori = [f for f in shape.Faces if isinstance(f.Surface, Part.Toroid)]
        left = [f for f in tori if f.BoundBox.Center.x < 0]
        right = [f for f in tori if f.BoundBox.Center.x > 0]
        self.assertEqual((len(tori), len(left), len(right)), (8, 4, 4))
        flares = [f for f in tori if abs(f.Surface.MajorRadius - (self.FLARE + radius)) < 1e-6]
        knobs = [f for f in tori if abs(f.Surface.MajorRadius - (knob - radius)) < 1e-6]
        self.assertEqual((len(flares), len(knobs)), (4, 4))
        backFlares = sorted(
            (f for f in flares if f.BoundBox.ZMax < 1.0), key=lambda f: f.BoundBox.Center.x
        )
        frontFlares = [f for f in flares if f.BoundBox.ZMin > 1.0]
        self.assertEqual((len(backFlares), len(frontFlares)), (2, 2))
        self.assertLess(backFlares[0].BoundBox.Center.x, 0)
        self.assertGreater(backFlares[1].BoundBox.Center.x, 0)
        self.assertAlmostEqual(backFlares[0].Area, backFlares[1].Area, delta=1e-5)
        self.assertAlmostEqual(frontFlares[0].Area, frontFlares[1].Area, delta=1e-5)
        for face in backFlares:
            self.assertLess(face.BoundBox.YMin, self.NUB_Y0 - 1e-3)
            self.assertGreater(face.Area, frontFlares[0].Area + 0.1)
        tops = [
            f
            for f in shape.Faces
            if isinstance(f.Surface, Part.Cylinder) and abs(f.Surface.Radius - radius) < 1e-6
        ]
        self.assertEqual(len(tops), 2)

    def testNubsFrontCuspsMeetInMitres(self):
        """ops#1263: the nub 2 thick, its cusps at 60 deg, knobs of 1, the front face's outline rounded r 0.4. At
        each sharp cusp the flare's torus (major radius FLARE + r) and the knob's (KNOB - r) meet directly along
        one mitre edge, as Onshape's (RB252: no patch), where OCCT joins them by a lens of two edges: one face per
        picked edge, no free-form face, the two sides mirror images."""
        radius = 0.4
        knob = 1.0
        pad, front, back = self.nubPad(2.0, knob=knob)
        fillet = self.fillet(pad, front, radius=radius, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces) - len(pad.Shape.Faces), 5)
        freeForm = [f for f in shape.Faces if type(f.Surface).__name__ in ("BSplineSurface", "BezierSurface")]
        self.assertEqual(freeForm, [])
        tori = [f for f in shape.Faces if isinstance(f.Surface, Part.Toroid)]
        flares = sorted(
            (f for f in tori if abs(f.Surface.MajorRadius - (self.FLARE + radius)) < 1e-6),
            key=lambda f: f.BoundBox.Center.x,
        )
        knobs = sorted(
            (f for f in tori if abs(f.Surface.MajorRadius - (knob - radius)) < 1e-6),
            key=lambda f: f.BoundBox.Center.x,
        )
        self.assertEqual((len(tori), len(flares), len(knobs)), (4, 2, 2))
        for flare, round in zip(flares, knobs):
            # the mitre: one edge both tori share, from the cusp edge r down to the foot on the face
            shared = [e for e in flare.Edges if any(e.isSame(k) for k in round.Edges)]
            self.assertEqual(len(shared), 1)
            ends = sorted((v.Point for v in shared[0].Vertexes), key=lambda p: p.z)
            self.assertAlmostEqual(ends[0].z, 2.0 - radius, delta=1e-6)
            self.assertAlmostEqual(ends[1].z, 2.0, delta=1e-6)
        self.assertAlmostEqual(flares[0].Area, flares[1].Area, delta=1e-7)
        self.assertAlmostEqual(knobs[0].Area, knobs[1].Area, delta=1e-7)

    def nubMitres(self, shape, radius, knob, z, top):
        """The nub's two cusps on the face at z (top: the round's top r below it, in the material): the flare's
        torus and the knob's round meet along one edge from r down the cusp edge to the foot on the face. Returns
        the flares' and the knobs' faces there, left to right."""
        rounds = [f for f in shape.Faces if type(f.Surface).__name__ in ("Toroid", "SurfaceOfRevolution")]
        near = [f for f in rounds if abs((f.BoundBox.ZMax if top < z else f.BoundBox.ZMin) - z) < 1e-6]

        def major(face):
            surface = face.Surface
            if isinstance(surface, Part.Toroid):
                return surface.MajorRadius
            # a spindle's surface of revolution: its section's centre is the major radius off the axis
            return None

        flares = sorted(
            (f for f in near if major(f) is not None and abs(major(f) - (self.FLARE + radius)) < 1e-6),
            key=lambda f: f.BoundBox.Center.x,
        )
        knobs = sorted((f for f in near if f not in flares and f.BoundBox.YMax > self.NUB_Y0 + 0.5),
                       key=lambda f: f.BoundBox.Center.x)
        knobs = [f for f in knobs if abs(f.BoundBox.Center.x) > 1e-3]
        self.assertEqual((len(flares), len(knobs)), (2, 2), z)
        for flare, knobFace in zip(flares, knobs):
            shared = [e for e in flare.Edges if any(e.isSame(k) for k in knobFace.Edges)]
            self.assertEqual(len(shared), 1, z)
            ends = sorted((v.Point for v in shared[0].Vertexes), key=lambda p: abs(p.z - z))
            self.assertAlmostEqual(ends[0].z, z, delta=1e-6)
            self.assertAlmostEqual(ends[1].z, top, delta=1e-6)
        return flares, knobs

    def testNubsBackAndBothFacesCuspsMeetInMitres(self):
        """ops#1283: the nub 2 thick, cusps at 60 deg, knobs of 1 (RB252)."""
        self.nubBackAndBothFaces(math.radians(60), 1.0)

    def testNubsBackAndBothFacesSpindleCuspsMeetInMitres(self):
        """ops#1283: the nub 2 thick, cusps at 70 deg, knobs of 0.6 (the knobs' rounds spindles)."""
        self.nubBackAndBothFaces(math.radians(70), 0.6)

    def nubBackAndBothFaces(self, cusp, knob):
        """ops#1283: the back face's outline, and both faces' together, past the back flares' tangent chains onto
        the stem lines. At each cusp the two rounds meet along one mitre edge (RB248, RB252; RB272 for knob/knob
        and flare/flare), no free-form face, one face per picked edge, the sides mirror images; the back flares
        run on down the stem (ops#883) to Y0 - sqrt((FLARE + r)^2 - FLARE^2), the stem sharp below. The removed
        volumes add up: both faces remove what the front and the back remove alone (T > 2r)."""
        radius = 0.4
        thickness = 2.0
        pad, front, back = self.nubPad(thickness, cusp=cusp, knob=knob)
        removed = {}
        for name, edges in (("front", front), ("back", back), ("both", front + back)):
            fillet = self.fillet(pad, edges, radius=radius, TangentPropagation=False)
            self.assertTrue(fillet.isValid(), fillet.getStatusString())
            shape = fillet.Shape
            self.assertTrue(shape.isValid(), name)
            self.assertEqual(len(shape.Solids), 1, name)
            removed[name] = pad.Shape.Volume - shape.Volume
            self.assertEqual(len(shape.Faces) - len(pad.Shape.Faces), len(edges), name)
            freeForm = [
                f for f in shape.Faces if type(f.Surface).__name__ in ("BSplineSurface", "BezierSurface")
            ]
            self.assertEqual(freeForm, [], name)
            faces = [(0.0, radius)] if name == "back" else [(thickness, thickness - radius)]
            if name == "both":
                faces.append((0.0, radius))
            for z, top in faces:
                flares, knobs = self.nubMitres(shape, radius, knob, z, top)
                self.assertAlmostEqual(flares[0].Area, flares[1].Area, delta=1e-6, msg=name)
                self.assertAlmostEqual(knobs[0].Area, knobs[1].Area, delta=1e-6, msg=name)
            if name != "front":
                leave = self.NUB_Y0 - math.sqrt((self.FLARE + radius) ** 2 - self.FLARE ** 2)
                for x in (self.NUB_A, -self.NUB_A):
                    stem = [
                        e
                        for e in shape.Edges
                        if isinstance(e.Curve, Part.Line)
                        and e.BoundBox.ZMax < 1e-7
                        and abs(e.BoundBox.XMin - x) < 1e-7
                        and abs(e.BoundBox.XMax - x) < 1e-7
                    ]
                    self.assertEqual(len(stem), 1, (name, x))
                    self.assertAlmostEqual(stem[0].BoundBox.YMax, leave, delta=1e-4)
        self.assertAlmostEqual(removed["both"], removed["front"] + removed["back"], delta=1e-6)

    def testOnANubsBackFaceKeepsTheStemRoundAndMitres(self):
        """ops#1283, tangent propagation on: the back flares' rounds go on along the stem lines as OCCT's, a
        cylinder of r each down to y 0, and the cusps still meet in mitres (no free-form face)."""
        radius = 0.4
        pad, front, back = self.nubPad(2.0, knob=1.0)
        fillet = self.fillet(pad, back, radius=radius, TangentPropagation=True)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        self.assertTrue(shape.isValid())
        freeForm = [f for f in shape.Faces if type(f.Surface).__name__ in ("BSplineSurface", "BezierSurface")]
        self.assertEqual(freeForm, [])
        stems = [
            f
            for f in shape.Faces
            if isinstance(f.Surface, Part.Cylinder)
            and abs(f.Surface.Radius - radius) < 1e-6
            and f.BoundBox.YMax < self.NUB_Y0 + 1e-6
        ]
        self.assertEqual(len(stems), 2)
        for face in stems:
            self.assertAlmostEqual(face.BoundBox.YMin, 0.0, delta=1e-6)
        self.nubMitres(shape, radius, 1.0, 0.0, radius)

    def testOnANubsCuspOnAChainedEdgeIsSeen(self):
        """ops#1283 (skeptic F4): the front face's left flare and right knob picked, propagation on. OCCT's chain
        runs on from the right knob over the top to the left knob, which meets the picked left flare at the left
        cusp: a cusp of two rounds though only one of its arcs is picked, now seen. The construction refuses there
        (the right knob's round ends on the unpicked right flare's wall, "an arc that ends on a face that is not a
        plane"), so OCCT's lens stays at the left cusp with the warning, no longer silently (the warning is not
        captured here: this pins the body, so a change of either corner shows); at the right cusp OCCT's end patch
        of 3 edges is no cusp (one round)."""
        radius = 0.4
        pad, front, back = self.nubPad(2.0, knob=1.0)
        shape = pad.Shape
        arcs = sorted(
            (name for name in front if isinstance(shape.getElement(name).Curve, Part.Circle)),
            key=lambda name: shape.getElement(name).BoundBox.Center.x,
        )
        self.assertEqual(len(arcs), 4)
        flareL = [n for n in arcs if abs(shape.getElement(n).Curve.Radius - self.FLARE) < 1e-6][0]
        knobR = [n for n in arcs if abs(shape.getElement(n).Curve.Radius - 1.0) < 1e-6][-1]
        fillet = self.fillet(pad, [flareL, knobR], radius=radius, TangentPropagation=True)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        result = fillet.Shape
        self.assertTrue(result.isValid())
        freeForm = sorted(
            (f for f in result.Faces if type(f.Surface).__name__ in ("BSplineSurface", "BezierSurface")),
            key=lambda f: f.BoundBox.Center.x,
        )
        self.assertEqual([len(f.Edges) for f in freeForm], [2, 3])
        self.assertLess(freeForm[0].BoundBox.Center.x, 0)
        self.assertGreater(freeForm[1].BoundBox.Center.x, 0)

    def testOffOnAThinNubsBothFacesStops(self):
        """The nub thinner than 2 r: the front and back rounds meet through the side walls, and a back round
        changes a run-on's column (not measured): it stops."""
        pad, front, back = self.nubPad(0.6)
        fillet = self.fillet(pad, front + back, radius=0.4, TangentPropagation=False)
        self.assertFalse(fillet.isValid(), "expected a stop")
        self.assertIn("tangent", fillet.getStatusString().lower())

    def testChamferOffOnAHollowArcStops(self):
        """The chamfer's arc run-out is not measured: it stops."""
        pad, volume, arc = self.notchPad()
        chamfer = self.chamfer(pad, [arc], size=1.0, TangentPropagation=False)
        self.assertFalse(chamfer.isValid(), "expected a stop")
        self.assertIn("tangent", chamfer.getStatusString().lower())

    def testChamferOffByTwoDistancesStops(self):
        """Which face takes which distance is OCCT's choice: only an equal distance chamfer runs on."""
        pad = self.slotPad()
        chamfer = self.chamfer(
            pad, [self.topLine(pad.Shape)], TangentPropagation=False, ChamferType="Two distances", Size2=1.0
        )
        self.assertFalse(chamfer.isValid(), "expected a stop")
        self.assertIn("tangent", chamfer.getStatusString().lower())


    # ops#1022, oracle RB9: a lip's short rim line on the outer wall x = 0 (designed: block 40 x 40 x 20,
    # a sphere r 8 scaled 1.5 along z about (3, 3, 0) cut out above z 1, a cylinder r 7 about the same axis
    # cut through z 0..1, the lip's two vertical edges rounded LR). The line runs from the lip corner's
    # round (its tangent chain goes on there) to where the floor pinches out at the scoop. Onshape ends
    # the round at the scoop as at any end on a face: one new cylinder, no groove along the wall.
    def lipCorner(self, lr, blend=0.0):
        block = Part.makeBox(40, 40, 20)
        sphere = Part.makeSphere(8)
        matrix = App.Matrix()
        matrix.A33 = 1.5
        scoop = sphere.transformGeometry(matrix)
        scoop.translate(V(3, 3, 0))
        upper = scoop.common(Part.makeBox(60, 60, 60, V(-30, -30, 1)))
        shape = block.cut(upper).cut(Part.makeCylinder(7, 1, V(3, 3, 0))).removeSplitter()

        def middle(edge):
            return edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)

        def isLine(edge):
            try:
                return isinstance(edge.Curve, Part.Line)
            except TypeError:  # an edge on an offset or other curve Part has no type for
                return False

        if blend > 0:
            blends = [
                e
                for e in shape.Edges
                if not isLine(e)
                and middle(e).z > 1 + 1e-3
                and (abs(middle(e).x) < 1e-6 or abs(middle(e).y) < 1e-6)
            ]
            self.assertEqual(len(blends), 2)
            shape = shape.makeFillet(blend, blends)
        lips = [
            e
            for e in shape.Edges
            if isLine(e)
            and abs(e.Length - 1) < 1e-6
            and abs(middle(e).z - 0.5) < 1e-6
            and abs((V(middle(e).x, middle(e).y, 0) - V(3, 3, 0)).Length - 7) < 1e-6
        ]
        self.assertEqual(len(lips), 2)
        shape = shape.makeFillet(lr, lips)
        base = self.doc.addObject("Part::Feature", "LipCorner")
        base.Shape = shape
        self.body.BaseFeature = base
        self.doc.recompute()
        feature = self.body.Group[0]
        line = self.edgeName(
            feature.Shape,
            lambda e: isLine(e)
            and e.Length < 3
            and abs(middle(e).x) < 1e-6
            and all(abs(v.Point.z - 1) < 1e-6 for v in e.Vertexes),
        )
        return feature, line

    def farWall(self, shape):
        """The outer wall's material away from the line: a groove along the wall would take from it."""
        return shape.common(Part.makeBox(2, 27, 1, V(0, 13, 0))).Volume

    def testOffEndsAtTheScoopWhereTheFloorPinchesOut(self):
        base, line = self.lipCorner(0.5)
        before = base.Shape
        fillet = self.fillet(base, [line], radius=1.0, TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        # RB9, RB 0 / LR 0.5, r 1.0: 12 faces, dV -0.163028 (default accuracy), dA -0.157533
        self.assertEqual(len(shape.Faces), 12)
        self.assertAlmostEqual(shape.Area - before.Area, -0.157533, delta=2e-5)
        self.assertAlmostEqual(shape.Volume - before.Volume, -0.163028, delta=2e-4)
        self.assertAlmostEqual(self.farWall(shape), 54, delta=1e-6)

    def testOffAtABlendCutsNoGrooveAlongTheWall(self):
        """With the scoop's blend at the pinch, Onshape builds one cylinder (RB9: r 1.0 dA -0.345891); the
        fork refuses there (ops#1022 open). Either way nothing is cut along the wall."""
        base, line = self.lipCorner(1.0, blend=0.8)
        for radius in (0.5, 1.0):
            fillet = self.fillet(base, [line], radius=radius, TangentPropagation=False)
            if fillet.isValid():
                self.assertAlmostEqual(self.farWall(fillet.Shape), 54, delta=1e-6)
            else:
                self.assertIn("tangent", fillet.getStatusString().lower())
            self.body.removeObject(fillet)
            self.doc.removeObject(fillet.Name)
            self.doc.recompute()

    def testOffRunsOnAcrossCoplanarSplitFaces(self):
        """Two pads side by side with Refine off (x 0..15 and 15..30, y 0..10, z 0..10): the top and front
        faces are split at x = 15. The first pad's front top edge's chain goes on along the second pad's
        coplanar faces, so the run-out runs along the whole 30 (GB13, as on the refined body): the
        fillet r 2 removes 30 (4 - pi), the chamfer 2 removes 30 * 2."""
        first = models.pad(self.body, models.sketch(self.doc, "A", models.rectangle(0, 0, 15, 10), self.body), 10)
        first.Refine = False
        second = models.pad(self.body, models.sketch(self.doc, "B", models.rectangle(15, 0, 30, 10), self.body), 10)
        second.Refine = False
        self.doc.recompute()
        before = second.Shape.Volume
        self.assertAlmostEqual(before, 3000, delta=1e-6)

        def test(edge):
            box = edge.BoundBox
            return (
                isinstance(edge.Curve, Part.Line)
                and box.YMax < 1e-6
                and box.ZMin > 10 - 1e-6
                and box.XMin < 1e-6
                and abs(box.XMax - 15) < 1e-6
            )

        line = self.edgeName(second.Shape, test)
        fillet = self.fillet(second, [line], TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertAlmostEqual(fillet.Shape.Volume - before, -30 * (4 - math.pi), delta=1e-4)
        self.body.removeObject(fillet)
        self.doc.removeObject(fillet.Name)
        self.doc.recompute()
        chamfer = self.chamfer(second, [line], TangentPropagation=False)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertAlmostEqual(chamfer.Shape.Volume - before, -60, delta=1e-4)

    # ops#1028: a run-out at a concave corner of the outline, and a slot's run on into a wall (oracle RB23, RB24,
    # RB26). The dee (the slot's right half, flat end at x -10) or the slot, 10 high, built as a Part shape
    WALL = (4, 16, 20, V(-14, -8, 0))

    def baseOf(self, shape):
        base = self.doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        self.body.BaseFeature = base
        self.doc.recompute()
        return self.body.Group[0]

    def deeShape(self, slotEnd=False):
        edges = slot()
        if not slotEnd:
            edges[3] = Part.LineSegment(V(-10, -5, 0), V(-10, 5, 0))
        wire = Part.Wire(Part.__sortEdges__([edge.toShape() for edge in edges]))
        return Part.Face(wire).extrude(V(0, 0, 10))

    def cornerRounded(self, wallHeight, rc):
        """The dee fused with a wall block x -14..-10, y -8..8, z 0..wallHeight, the concave vertical corner at
        (-10, 5) rounded rc: the top line y 5 runs tangentially into the corner round's top arc, which turns
        into the part."""
        shape = self.deeShape().fuse(Part.makeBox(4, 16, wallHeight, V(-14, -8, 0))).removeSplitter()
        corner = [
            edge
            for edge in shape.Edges
            if isinstance(edge.Curve, Part.Line)
            and abs(edge.Length - 10) < 1e-6
            and abs(edge.BoundBox.XMin + 10) < 1e-6
            and abs(edge.BoundBox.XMax + 10) < 1e-6
            and abs(edge.BoundBox.YMin - 5) < 1e-6
            and abs(edge.BoundBox.YMax - 5) < 1e-6
        ]
        self.assertEqual(len(corner), 1)
        return shape.makeFillet(rc, corner)

    def testOffIntoAConcaveCornerRoundFails(self):
        """RB23, RB26 6: the top line alone into the wall corner's round (rc 1, 3), propagation off: Onshape's
        fillet fails (FILLET_ADJOINING_EDGE_NOT_FILLETED), at r 2 and at r 0.5. The fork ran the round on through
        the corner into the wall (3.433629 taken from it). The chamfer refuses too, where Onshape runs it straight
        on through the corner's fill and stops at the wall's plane (-45.036909, -49.716848: debt)."""
        for rc, radii in ((1.0, (2.0,)), (3.0, (2.0, 0.5))):
            base = self.baseOf(self.cornerRounded(20, rc))
            line = self.topLine(base.Shape)
            for radius in radii:
                fillet = self.fillet(base, [line], radius, TangentPropagation=False)
                self.assertFalse(fillet.isValid(), "rc %s r %s built" % (rc, radius))
                self.assertIn("turns into the part", fillet.getStatusString())
                self.body.removeObject(fillet)
                self.doc.removeObject(fillet.Name)
            chamfer = self.chamfer(base, [line], TangentPropagation=False)
            self.assertFalse(chamfer.isValid(), "rc %s chamfer built" % rc)
            self.assertIn("turns into the part", chamfer.getStatusString())
            self.body.removeObject(chamfer)
            self.doc.removeObject(chamfer.Name)
            self.body.BaseFeature = None
            self.doc.recompute()

    def testOffIntoAConcaveCornerRoundWithoutAWallFails(self):
        """RB26 1: the same corner on an L-shaped plate (the block only 10 high, no wall above): the fillet still
        fails, so the concave outline decides, not a wall."""
        for rc in (1.0, 3.0):
            base = self.baseOf(self.cornerRounded(10, rc))
            fillet = self.fillet(base, [self.topLine(base.Shape)], TangentPropagation=False)
            self.assertFalse(fillet.isValid(), "rc %s built" % rc)
            self.assertIn("turns into the part", fillet.getStatusString())
            self.body.removeObject(fillet)
            self.doc.removeObject(fillet.Name)
            self.body.BaseFeature = None
            self.doc.recompute()

    def testOnRoundsTheConcaveCornerToo(self):
        """RB26 2: propagation on picks the corner round's top arc with the line (and the dee's end): Onshape builds,
        dV -46.751481 (rc 1), and the wall keeps 1280."""
        base = self.baseOf(self.cornerRounded(20, 1.0))
        before = base.Shape.Volume
        fillet = self.fillet(base, [self.topLine(base.Shape)], TangentPropagation=True)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertAlmostEqual(fillet.Shape.Volume - before, -46.751481, delta=2e-4)
        self.assertAlmostEqual(fillet.Shape.common(Part.makeBox(*self.WALL)).Volume, 1280, delta=1e-6)

    def testOffAtASlotEndStopsAtAWall(self):
        """RB26 3: the slot fused with a wall x 12..16, y -8..8, z 0..20 across its round end. The top line's run on
        goes on through the round end and stops at the wall's plane x = 12: fillet dV -20.095176, chamfer
        -48.046821, the wall keeps 1280 (the fork ran it on to x 14 inside the wall)."""
        wall = Part.makeBox(4, 16, 20, V(12, -8, 0))
        base = self.baseOf(self.deeShape(slotEnd=True).fuse(wall).removeSplitter())
        before = base.Shape.Volume
        line = self.topLine(base.Shape)
        fillet = self.fillet(base, [line], TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertAlmostEqual(fillet.Shape.Volume - before, -20.095176, delta=2e-4)
        self.assertAlmostEqual(fillet.Shape.common(wall).Volume, 1280, delta=1e-6)
        self.body.removeObject(fillet)
        self.doc.removeObject(fillet.Name)
        self.doc.recompute()
        chamfer = self.chamfer(base, [line], TangentPropagation=False)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertAlmostEqual(chamfer.Shape.Volume - before, -48.046821, delta=2e-4)
        self.assertAlmostEqual(chamfer.Shape.common(wall).Volume, 1280, delta=1e-6)

    def testOffPassesUnderABossOverTheRunOn(self):
        """RB24: a boss x 12..16, y -8..8, z 10..20 standing on the slot's top over its round end. The run on goes
        on under the boss's foot (the line only touches the boss's face on its edge) and undercuts the slot there
        by 0.242862."""
        under = Part.makeBox(10, 20, 10, V(12, -10, 0))
        shape = self.deeShape(slotEnd=True).fuse(Part.makeBox(4, 16, 10, V(12, -8, 10))).removeSplitter()
        base = self.baseOf(shape)
        fillet = self.fillet(base, [self.topLine(base.Shape)], TangentPropagation=False)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertAlmostEqual(
            shape.common(under).Volume - fillet.Shape.common(under).Volume, 0.242862, delta=1e-4
        )

    def assertRunOnRefuses(self, base):
        """The fillet and the chamfer of the top line, propagation off, both stop with the slanted-face error"""
        for make in (self.fillet, self.chamfer):
            feature = make(base, [self.topLine(base.Shape)], TangentPropagation=False)
            self.assertFalse(feature.isValid(), "expected a stop")
            self.assertIn("not a flat wall square to it", feature.getStatusString())
            self.body.removeObject(feature)
            self.doc.removeObject(feature.Name)
            self.doc.recompute()

    def testOffRunOnGrazingARoundPostRefuses(self):
        """Reviews pr1028-r1 and r2 (RunOnGrazesARoundPost, RunOnStopsShortOfAGrazedPost): GB13's slot on a plate
        z -2..0 and a round post r 5 whose axis is at (21, 0.01): the top line's run on pierces the post at a
        grazing angle at x 20.68, past the slot's round end. A stop by the post's tangent plane cuts the round
        off the line (r1) or the slot's round end short (r2), where Onshape cuts GB13's -20.338042: a run on
        meeting a curved face refuses"""
        post = Part.makeCylinder(5, 22, V(21, 0.01, -2))
        plate = Part.makeBox(46, 20, 2, V(-16, -10, -2))
        self.assertRunOnRefuses(self.baseOf(self.deeShape(slotEnd=True).fuse([plate, post]).removeSplitter()))

    def testOffRunOnPiercingARampRefuses(self):
        """Reviews pr1028-r1 and r2 (RunOnPiercesARamp, RunOnStopsShortOfARamp): the dee with its convex corner at
        (-10, 5) rounded 1 (the run on goes straight on, RB26) and a ramp block x -14..-10, y -2..14, whose top
        rises away from the dee at 30 degrees, z = 10 + (-10.5 - x) tan 30: the run on pierces it at x -10.5, and
        the ramp's plane, run back over the dee, cuts the round off the line (r1) or the corner's cut short (r2).
        Onshape's stop at a slanted face is not known: a run on meeting a slanted plane refuses"""
        dee = self.deeShape()
        corner = [
            edge
            for edge in dee.Edges
            if isinstance(edge.Curve, Part.Line)
            and abs(edge.Length - 10) < 1e-6
            and abs(edge.BoundBox.XMin + 10) < 1e-6
            and abs(edge.BoundBox.XMax + 10) < 1e-6
            and abs(edge.BoundBox.YMin - 5) < 1e-6
        ]
        self.assertEqual(len(corner), 1)
        t = math.tan(math.radians(30))
        z = lambda x: 10 + (-10.5 - x) * t
        profile = Part.makePolygon(
            [V(-14, -2, 0), V(-10, -2, 0), V(-10, -2, z(-10)), V(-14, -2, z(-14)), V(-14, -2, 0)]
        )
        ramp = Part.Face(profile).extrude(V(0, 16, 0))
        self.assertRunOnRefuses(self.baseOf(dee.makeFillet(1.0, corner).fuse(ramp).removeSplitter()))


if __name__ == "__main__":
    unittest.main()
