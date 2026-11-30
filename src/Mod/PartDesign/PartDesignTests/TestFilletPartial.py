# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH: the partial fillet, as Onshape's isPartial fillet (ops#1088, notes/partial-fillet-1088.md).
#
# Designed geometry, the oracle rows' own: a block x 0..60, y 0..20, z 0..10, its top edge at y 0 (E) rounded r 3,
# positions measured from E's vertex at x 0. Onshape's rule (RB58, RB110): first bound s1 (fraction p -> p L, offset
# d -> d), second s2 (fraction p -> p L, offset d -> L - d). Off: [0, s1]; [s2, s1] for s2 < s1; [0, s1] and [s2, L]
# for s2 > s1. Opposite: [s1, L]; [s1, s2]; [s1, L] and [0, s2]. Each stop is one flat face in the plane there, of
# the round's section S = r^2 (1 - pi / 4); past it the edge stays sharp. The expected results are closed forms:
# the volume less (convex) or plus (concave) S per unit of stretch, and the centre of mass of the block less or
# plus that prism, whose section's centroid lies k = r (10 - 3 pi) / (3 (4 - pi)) off both faces at the edge.

import math
import unittest

import FreeCAD
import Part

from PartDesignTests.Scenarios import models

App = FreeCAD
V = App.Vector
R = 3.0
S = R * R * (1 - math.pi / 4)
K = R * (10 - 3 * math.pi) / (3 * (4 - math.pi))
BLOCK = 60 * 20 * 10


class TestFilletPartial(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("PartDesignTestFilletPartial")
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # The models

    def block(self):
        sketch = models.sketch(self.doc, "Block", models.rectangle(0, 0, 60, 20), self.body)
        pad = models.pad(self.body, sketch, 10)
        self.doc.recompute()
        self.assertAlmostEqual(pad.Shape.Volume, BLOCK, delta=1e-6)
        return pad

    def topEdge(self, shape):
        """E: the top edge at y 0."""
        return self.edgeName(
            shape,
            lambda e: isinstance(e.Curve, Part.Line)
            and abs(e.BoundBox.ZMin - 10) < 1e-6
            and abs(e.BoundBox.ZMax - 10) < 1e-6
            and abs(e.BoundBox.YMax) < 1e-6
            and abs(e.BoundBox.XLength - 60) < 1e-6,
        )

    def edgeName(self, shape, test):
        names = ["Edge%d" % (i + 1) for i, edge in enumerate(shape.Edges) if test(edge)]
        self.assertEqual(len(names), 1, names)
        return names[0]

    def vertexName(self, shape, point):
        names = [
            "Vertex%d" % (i + 1)
            for i, vertex in enumerate(shape.Vertexes)
            if vertex.Point.distanceToPoint(point) < 1e-6
        ]
        self.assertEqual(len(names), 1, names)
        return names[0]

    def partial(self, base, edges, start, **properties):
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, edges)
        fillet.Radius = R
        fillet.Partial = True
        fillet.PartialStart = (base, [self.vertexName(base.Shape, start)])
        for name, value in properties.items():
            setattr(fillet, name, value)
        self.doc.recompute()
        return fillet

    # The checks

    def assertBuilt(self, fillet):
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertTrue(fillet.Shape.isValid())
        self.assertEqual(len(fillet.Shape.Solids), 1)

    def assertFails(self, fillet, text):
        self.assertFalse(fillet.isValid())
        self.assertIn(text, fillet.getStatusString())

    def assertRound(self, fillet, base, stretches, sign=-1, centroid=(K, 10 - K), stops=()):
        """The volume and centre of mass of the base less (or plus) the section's prism over each
        stretch (x from, x to); each stop (x, normal, area) one planar face of that area."""
        self.assertBuilt(fillet)
        volume = base.Shape.Volume
        moment = base.Shape.Solids[0].CenterOfMass * volume
        for start, end in stretches:
            prism = sign * S * (end - start)
            volume += prism
            moment += V((start + end) / 2, centroid[0], centroid[1]) * prism
        shape = fillet.Shape
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-6 * volume)
        com = shape.Solids[0].CenterOfMass
        self.assertLess(com.distanceToPoint(moment * (1 / volume)), 1e-6, com)
        for x, normal, area in stops:
            found = [
                face
                for face in shape.Faces
                if isinstance(face.Surface, Part.Plane)
                and abs(abs(face.normalAt(0, 0).dot(normal)) - 1) < 1e-9
                and abs((face.CenterOfMass - V(x, 0, 10)).dot(normal)) < 1e-6
                and face.CenterOfMass.distanceToPoint(V(x, 0, 10)) < R
            ]
            self.assertEqual(len(found), 1, (x, [f.Area for f in found]))
            self.assertAlmostEqual(found[0].Area, area, delta=1e-6)

    def assertCounts(self, fillet, faces, edges, vertices):
        shape = fillet.Shape
        self.assertEqual(
            (len(shape.Faces), len(shape.Edges), len(shape.Vertexes)), (faces, edges, vertices)
        )

    # Section 6 of the design: the cases

    def testFractionOneAndFarOffset(self):
        """RB58 PF: Fraction 1, second Offset 10: x 50..60, one stop face at x 50."""
        pad = self.block()
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstFraction=1.0,
            PartialSecond=True,
            PartialSecondType="Offset",
            PartialSecondOffset=10,
        )
        self.assertRound(fillet, pad, [(50, 60)], stops=[(50, V(1, 0, 0), S)])
        self.assertCounts(fillet, 8, 18, 12)

    def testOffsetAndOpposite(self):
        """Offset 10 alone: x 0..10; PartialOpposite: x 10..60."""
        pad = self.block()
        edge = self.topEdge(pad.Shape)
        fillet = self.partial(pad, [edge], V(0, 0, 10), PartialFirstType="Offset", PartialFirstOffset=10)
        self.assertRound(fillet, pad, [(0, 10)], stops=[(10, V(1, 0, 0), S)])
        self.assertCounts(fillet, 8, 18, 12)
        fillet.PartialOpposite = True
        self.doc.recompute()
        self.assertRound(fillet, pad, [(10, 60)], stops=[(10, V(1, 0, 0), S)])
        self.assertCounts(fillet, 8, 18, 12)

    def testInteriorStretch(self):
        """Fractions 0.6 / 0.4: x 24..36, two stop faces."""
        pad = self.block()
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstFraction=0.6,
            PartialSecond=True,
            PartialSecondFraction=0.4,
        )
        self.assertRound(
            fillet, pad, [(24, 36)], stops=[(24, V(1, 0, 0), S), (36, V(1, 0, 0), S)]
        )
        self.assertCounts(fillet, 9, 21, 14)

    def testOppositeWithTwoBounds(self):
        """RB181: 0.25 / 0.75 with PartialOpposite: x 15..45, F9 E21 V14; crossed 0.6 / 0.4 on
        is x 0..24 and 36..60, two stretches on one edge, refused in version 1."""
        pad = self.block()
        edge = self.topEdge(pad.Shape)
        fillet = self.partial(
            pad,
            [edge],
            V(0, 0, 10),
            PartialFirstFraction=0.25,
            PartialSecond=True,
            PartialSecondFraction=0.75,
            PartialOpposite=True,
        )
        self.assertRound(
            fillet, pad, [(15, 45)], stops=[(15, V(1, 0, 0), S), (45, V(1, 0, 0), S)]
        )
        self.assertCounts(fillet, 9, 21, 14)
        fillet.PartialFirstFraction = 0.6
        fillet.PartialSecondFraction = 0.4
        self.doc.recompute()
        self.assertFails(fillet, "two stretches")

    def testStopBesideACoplanarFace(self):
        """RB182: a ledge x 20..60, y -5..0, z 0..8 beside the stop at x 20. Onshape merges the stop
        face with the ledge's end face; version 1 refuses (a loud gap, ops#1204)."""
        pad = self.block()
        ledge = models.sketch(self.doc, "Ledge", models.rectangle(20, -5, 60, 0), self.body)
        step = models.pad(self.body, ledge, 8, name="LedgePad")
        self.doc.recompute()
        self.assertTrue(step.isValid())
        edge = self.edgeName(
            step.Shape,
            lambda e: isinstance(e.Curve, Part.Line)
            and abs(e.BoundBox.ZMin - 10) < 1e-6
            and abs(e.BoundBox.ZMax - 10) < 1e-6
            and abs(e.BoundBox.YMax) < 1e-6
            and abs(e.BoundBox.XLength - 60) < 1e-6,
        )
        fillet = self.partial(
            step, [edge], V(0, 0, 10), PartialFirstType="Offset", PartialFirstOffset=20
        )
        self.assertFails(fillet, "stop face")

    def testStartAtTheOtherEnd(self):
        """PartialStart at x 60: the mirrored stretch, x 50..60 for Offset 10."""
        pad = self.block()
        fillet = self.partial(
            pad, [self.topEdge(pad.Shape)], V(60, 0, 10), PartialFirstType="Offset", PartialFirstOffset=10
        )
        self.assertRound(fillet, pad, [(50, 60)], stops=[(50, V(1, 0, 0), S)])

    def testFractionOneIsTheWholeEdge(self):
        """Fraction 1 with one bound: the whole edge, its natural ends, as the full round."""
        pad = self.block()
        edge = self.topEdge(pad.Shape)
        fillet = self.partial(pad, [edge], V(0, 0, 10), PartialFirstFraction=1.0)
        self.assertRound(fillet, pad, [(0, 60)])
        self.assertCounts(fillet, 7, 15, 10)

    def testFarOffsetFollowsTheEnd(self):
        """A second Offset is from the far end: lengthening the block moves the stop with it."""
        pad = self.block()
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstFraction=1.0,
            PartialSecond=True,
            PartialSecondType="Offset",
            PartialSecondOffset=10,
        )
        self.assertRound(fillet, pad, [(50, 60)], stops=[(50, V(1, 0, 0), S)])
        sketch = self.doc.getObject("Block")
        models.moveRectangle(sketch, 0, 0, 80, 20)
        self.doc.recompute()
        self.assertAlmostEqual(pad.Shape.Volume, 80 * 20 * 10, delta=1e-6)
        self.assertRound(fillet, pad, [(70, 80)], stops=[(70, V(1, 0, 0), S)])

    def testConcave(self):
        """The inside edge of an L: the fill, V + 10 S at x 50..60."""
        # The L in the y-z plane, padded along x 0..60: the inside edge at y 10, z 10
        profile = models.polygon([(0, 0), (20, 0), (20, 20), (10, 20), (10, 10), (0, 10)])
        placement = App.Placement(V(0, 0, 0), models.rotationFromAxes(V(0, 1, 0), V(0, 0, 1)))
        sketch = models.sketch(self.doc, "L", profile, self.body, placement=placement)
        pad = models.pad(self.body, sketch, 60)
        self.doc.recompute()
        self.assertAlmostEqual(pad.Shape.Volume, 60 * 300, delta=1e-6)
        self.assertGreater(pad.Shape.BoundBox.XMax, 59)
        edge = self.edgeName(
            pad.Shape,
            lambda e: isinstance(e.Curve, Part.Line)
            and abs(e.BoundBox.YMin - 10) < 1e-6
            and abs(e.BoundBox.YMax - 10) < 1e-6
            and abs(e.BoundBox.ZMin - 10) < 1e-6
            and abs(e.BoundBox.ZMax - 10) < 1e-6,
        )
        fillet = self.partial(
            pad,
            [edge],
            V(0, 10, 10),
            PartialFirstFraction=1.0,
            PartialSecond=True,
            PartialSecondType="Offset",
            PartialSecondOffset=10,
        )
        self.assertBuilt(fillet)
        volume = pad.Shape.Volume + 10 * S
        self.assertAlmostEqual(fillet.Shape.Volume, volume, delta=1e-6 * volume)
        moment = pad.Shape.Solids[0].CenterOfMass * pad.Shape.Volume + V(55, 10 - K, 10 + K) * (10 * S)
        com = fillet.Shape.Solids[0].CenterOfMass
        self.assertLess(com.distanceToPoint(moment * (1 / volume)), 1e-6, com)

    def datumPlane(self, at, normal):
        plane = self.body.newObject("PartDesign::Plane", "DatumPlane")
        plane.MapMode = "Deactivated"
        plane.Placement = App.Placement(at, App.Rotation(V(0, 0, 1), normal))
        self.doc.recompute()
        return plane

    def testReferencePlane(self):
        """A datum plane at x 20 normal to E: x 0..20."""
        pad = self.block()
        plane = self.datumPlane(V(20, 0, 0), V(1, 0, 0))
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstType="Reference",
            PartialFirstReference=(plane, [""]),
        )
        self.assertRound(fillet, pad, [(0, 20)], stops=[(20, V(1, 0, 0), S)])

    def testReferencePoint(self):
        """A datum point off the edge above x 20: its foot, x 0..20."""
        pad = self.block()
        point = self.body.newObject("PartDesign::Point", "DatumPoint")
        point.MapMode = "Deactivated"
        point.Placement = App.Placement(V(20, -4, 15), App.Rotation())
        self.doc.recompute()
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstType="Reference",
            PartialFirstReference=(point, [""]),
        )
        self.assertRound(fillet, pad, [(0, 20)], stops=[(20, V(1, 0, 0), S)])

    def testObliquePlane(self):
        """A plane through (20, 0, 10), normal (1, 0, 1): the end face lies in it, area sqrt 2 S;
        the round reaches x 23 on its lower line; the volume is S times the length at the
        section's centroid, x 20 + K."""
        pad = self.block()
        plane = self.datumPlane(V(20, 0, 10), V(1, 0, 1))
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstType="Reference",
            PartialFirstReference=(plane, [""]),
        )
        self.assertBuilt(fillet)
        volume = BLOCK - S * (20 + K)
        self.assertAlmostEqual(fillet.Shape.Volume, volume, delta=1e-6 * volume)
        normal = V(1, 0, 1).normalize()
        faces = [
            face
            for face in fillet.Shape.Faces
            if isinstance(face.Surface, Part.Plane)
            and abs(abs(face.normalAt(0, 0).dot(normal)) - 1) < 1e-9
        ]
        self.assertEqual(len(faces), 1)
        self.assertAlmostEqual(faces[0].Area, math.sqrt(2) * S, delta=1e-6)
        self.assertAlmostEqual(faces[0].BoundBox.XMax, 23, delta=1e-6)

    def chain(self):
        """A block whose top outline turns its x 60 corner by an R 8 arc: the top chain along y 0 is
        a line x 0..52, the arc, and a line x 60, y 8..20; L = 64 + 4 pi."""
        geometry = models.polyline([(60, 8), (60, 20), (0, 20), (0, 0), (52, 0)])
        geometry.append(
            Part.ArcOfCircle(Part.Circle(V(52, 8, 0), V(0, 0, 1), 8), -math.pi / 2, 0)
        )
        sketch = models.sketch(self.doc, "Chain", geometry, self.body)
        pad = models.pad(self.body, sketch, 10)
        self.doc.recompute()
        self.assertTrue(pad.isValid())
        return pad

    def testChainFraction(self):
        """Fraction 0.25 of the chain (edge, arc, edge) would stop at x 19.1416 on the first edge,
        whichever edge of the chain is picked. Version 1 refuses a bound on a chain of more than
        one edge (review pre-push-ff1088 r3: the stop's names follow its edge, so bounds that trade
        edges trade names; version 2 is ops#1204); the whole chain still rounds."""
        length = 64 + 4 * math.pi
        for picked in ("first", "last"):
            pad = self.chain()
            if picked == "first":
                edge = self.edgeName(
                    pad.Shape,
                    lambda e: isinstance(e.Curve, Part.Line)
                    and abs(e.BoundBox.ZMin - 10) < 1e-6
                    and abs(e.BoundBox.ZMax - 10) < 1e-6
                    and abs(e.BoundBox.YMax) < 1e-6,
                )
            else:
                edge = self.edgeName(
                    pad.Shape,
                    lambda e: isinstance(e.Curve, Part.Line)
                    and abs(e.BoundBox.ZMin - 10) < 1e-6
                    and abs(e.BoundBox.ZMax - 10) < 1e-6
                    and abs(e.BoundBox.XMin - 60) < 1e-6,
                )
            fillet = self.partial(pad, [edge], V(0, 0, 10), PartialFirstFraction=0.25)
            self.assertAlmostEqual(0.25 * length, 19.1416, delta=1e-4)
            self.assertFails(fillet, "bound on a chain of more than one edge")
            fillet.PartialFirstFraction = 1.0
            self.doc.recompute()
            self.assertBuilt(fillet)
            for obj in (fillet, pad, pad.Profile[0]):
                self.body.removeObject(obj)
                self.doc.removeObject(obj.Name)

    # Section 5: the failures, each loud, with nothing built

    def testFailures(self):
        pad = self.block()
        edge = self.topEdge(pad.Shape)
        cases = [
            ({"PartialFirstFraction": 1.5}, "fraction outside 0 to 1"),
            ({"PartialFirstType": "Offset", "PartialFirstOffset": -1}, "negative offset"),
            ({"PartialFirstType": "Offset", "PartialFirstOffset": 70}, "past its chain's length"),
            (
                {"PartialFirstFraction": 0.5, "PartialSecond": True, "PartialSecondFraction": 0.5},
                "bounds meet",
            ),
            (
                {"PartialFirstFraction": 0.25, "PartialSecond": True, "PartialSecondFraction": 0.75},
                "two stretches",
            ),
            # RB58: 0 / 1, both stretches empty, fails
            (
                {"PartialFirstFraction": 0.0, "PartialSecond": True, "PartialSecondFraction": 1.0},
                "nothing to round",
            ),
            ({"UseAllEdges": True}, "Use all edges"),
            ({"TangentPropagation": False}, "tangent propagation off"),
        ]
        for properties, text in cases:
            fillet = self.partial(pad, [edge], V(0, 0, 10), **properties)
            self.assertFails(fillet, text)
            self.body.removeObject(fillet)
            self.doc.removeObject(fillet.Name)
        # The start: unset, and not an end of the chain
        fillet = self.partial(pad, [edge], V(0, 0, 10))
        fillet.PartialStart = None
        self.doc.recompute()
        self.assertFails(fillet, "PartialStart")
        fillet.PartialStart = (pad, [self.vertexName(pad.Shape, V(0, 20, 10))])
        self.doc.recompute()
        self.assertFails(fillet, "no end of its chain")
        # Two chains
        other = self.edgeName(
            pad.Shape,
            lambda e: isinstance(e.Curve, Part.Line)
            and abs(e.BoundBox.ZMin) < 1e-6
            and abs(e.BoundBox.ZMax) < 1e-6
            and abs(e.BoundBox.YMax) < 1e-6,
        )
        fillet.PartialStart = (pad, [self.vertexName(pad.Shape, V(0, 0, 10))])
        fillet.Base = (pad, [edge, other])
        self.doc.recompute()
        self.assertFails(fillet, "tangent chains")
        # A reference plane that misses the chain
        fillet.Base = (pad, [edge])
        fillet.PartialFirstType = "Reference"
        fillet.PartialFirstReference = (self.datumPlane(V(80, 0, 0), V(1, 0, 0)), [""])
        self.doc.recompute()
        self.assertFails(fillet, "does not cross its chain")

    def testEmptyStretch(self):
        """RB181: one bound at the stretch's own end (0 off, 1 on) builds and rounds nothing, with a
        warning (ruling c857)."""
        pad = self.block()
        edge = self.topEdge(pad.Shape)
        for properties in ({"PartialFirstFraction": 0.0}, {"PartialFirstFraction": 1.0, "PartialOpposite": True}):
            fillet = self.partial(pad, [edge], V(0, 0, 10), **properties)
            self.assertTrue(fillet.isValid(), fillet.getStatusString())
            self.assertAlmostEqual(fillet.Shape.Volume, BLOCK, delta=1e-6)
            self.body.removeObject(fillet)
            self.doc.removeObject(fillet.Name)

    def testClosedChain(self):
        """A cylinder's rim: a closed chain, refused in version 1."""
        sketch = models.sketch(self.doc, "Disc", [models.circle(0, 0, 10)], self.body)
        pad = models.pad(self.body, sketch, 10)
        self.doc.recompute()
        edge = self.edgeName(pad.Shape, lambda e: abs(e.BoundBox.ZMin - 10) < 1e-6)
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, [edge])
        fillet.Radius = R
        fillet.Partial = True
        fillet.PartialStart = (pad, [self.vertexName(pad.Shape, pad.Shape.Edges[int(edge[4:]) - 1].Vertexes[0].Point)])
        self.doc.recompute()
        self.assertFails(fillet, "closed chain")

    # Sections 4 and 10: off, refine, saving

    def testPartialOffIsTheFullRound(self):
        pad = self.block()
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstType="Offset",
            PartialFirstOffset=10,
            PartialOpposite=True,
        )
        fillet.Partial = False
        self.doc.recompute()
        self.assertRound(fillet, pad, [(0, 60)])

    def testRefine(self):
        pad = self.block()
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstType="Offset",
            PartialFirstOffset=10,
            Refine=True,
        )
        self.assertRound(fillet, pad, [(0, 10)], stops=[(10, V(1, 0, 0), S)])
        self.assertCounts(fillet, 8, 18, 12)

    def testNames(self):
        """The round face keeps the full round's name (Partial toggled on the same feature); a stop
        face's name follows its bound, not its place: a change of the offset keeps it, and a
        sketch on it follows."""
        pad = self.block()
        edge = self.topEdge(pad.Shape)

        def roundName(shape):
            faces = [
                i + 1 for i, f in enumerate(shape.Faces) if isinstance(f.Surface, Part.Cylinder)
            ]
            self.assertEqual(len(faces), 1)
            return shape.getElementMappedName("Face%d" % faces[0])

        def stopFace(shape):
            faces = [
                i + 1
                for i, f in enumerate(shape.Faces)
                if isinstance(f.Surface, Part.Plane) and abs(f.Area - S) < 1e-6
            ]
            self.assertEqual(len(faces), 1)
            return "Face%d" % faces[0]

        fillet = self.partial(pad, [edge], V(0, 0, 10), PartialFirstType="Offset", PartialFirstOffset=10)
        fillet.Partial = False
        self.doc.recompute()
        self.assertBuilt(fillet)
        fullName = roundName(fillet.Shape)
        self.assertIsInstance(fullName, str)
        self.assertGreater(len(fullName), 10)
        fillet.Partial = True
        self.doc.recompute()
        self.assertBuilt(fillet)
        self.assertEqual(roundName(fillet.Shape), fullName)
        stop = fillet.Shape.getElementMappedName(stopFace(fillet.Shape))
        self.assertNotEqual(stop, fullName)
        self.assertIn("PFS1", stop)
        # A sketch on the stop face
        sketch = self.body.newObject("Sketcher::SketchObject", "OnStop")
        sketch.AttachmentSupport = [(fillet, stopFace(fillet.Shape))]
        sketch.MapMode = "FlatFace"
        self.doc.recompute()
        self.assertTrue(sketch.isValid(), sketch.getStatusString())
        self.assertAlmostEqual(sketch.Placement.Base.x, 10, delta=1e-6)
        fillet.PartialFirstOffset = 30
        self.doc.recompute()
        self.assertBuilt(fillet)
        self.assertEqual(fillet.Shape.getElementMappedName(stopFace(fillet.Shape)), stop)
        self.assertEqual(roundName(fillet.Shape), fullName)
        self.assertTrue(sketch.isValid(), sketch.getStatusString())
        self.assertAlmostEqual(sketch.Placement.Base.x, 30, delta=1e-6)

    def testStopEdgesFollowTheirBound(self):
        """An interior stretch x 18..42 (0.7 / 0.3), then the start at the other end: the solid is
        the same and the two stops trade places, x 42 and x 18. Each stop's arc, its lines and its
        vertices keep the names of the stop they bound, as its face does (review pre-push-ff1088
        r1, T1): a reference to bound 1's arc goes with bound 1's face."""
        pad = self.block()
        edge = self.topEdge(pad.Shape)
        fillet = self.partial(
            pad,
            [edge],
            V(0, 0, 10),
            PartialFirstFraction=0.7,
            PartialSecond=True,
            PartialSecondFraction=0.3,
        )
        self.assertRound(fillet, pad, [(18, 42)], stops=[(18, V(1, 0, 0), S), (42, V(1, 0, 0), S)])

        def stops(shape):
            """Per stop face, by x: its name and the names of its edges and vertices."""
            found = {}
            for i, face in enumerate(shape.Faces):
                if not (isinstance(face.Surface, Part.Plane) and abs(face.Area - S) < 1e-6):
                    continue
                x = round(face.CenterOfMass.x)
                names = [shape.getElementMappedName("Face%d" % (i + 1))]
                for kind, items, own in (
                    ("Edge", shape.Edges, face.Edges),
                    ("Vertex", shape.Vertexes, face.Vertexes),
                ):
                    for j, item in enumerate(items):
                        if any(item.isSame(o) for o in own):
                            names.append(shape.getElementMappedName("%s%d" % (kind, j + 1)))
                found[x] = names
            self.assertEqual(sorted(found), [18, 42])
            return found

        before = stops(fillet.Shape)
        self.assertIn("PFS1", before[42][0])
        fillet.PartialStart = (pad, [self.vertexName(pad.Shape, V(60, 0, 10))])
        self.doc.recompute()
        self.assertRound(fillet, pad, [(18, 42)], stops=[(18, V(1, 0, 0), S), (42, V(1, 0, 0), S)])
        after = stops(fillet.Shape)
        self.assertIn("PFS1", after[18][0])
        self.assertEqual(len(before[42]), 1 + 3 + 3)
        self.assertEqual(sorted(after[18]), sorted(before[42]))
        self.assertEqual(sorted(after[42]), sorted(before[18]))
        self.assertFalse(set(before[42]) & set(before[18]))

    def testStopNameListsStaySets(self):
        """The stops' edges and vertices list the renamed faces; each list stays a set in
        finish()'s order, sorted by the bytes of the expansions (ops#19), with the document's
        InternNames off and on. Tier F's V2si oracle found the PFS1 face left where its old name
        sorted (ff1088 3): the name then can't be masked and differs between the two settings."""
        from PartDesignTests.Scenarios.harness import Masker

        for interned in (False, True):
            with self.subTest(interned=interned):
                if interned:  # a document of its own
                    App.closeDocument(self.doc.Name)
                    self.doc = models.newDocument("PartDesignTestFilletPartialInterned")
                    self.body = models.body(self.doc)
                self.doc.InternNames = interned
                pad = self.block()
                fillet = self.partial(
                    pad,
                    [self.topEdge(pad.Shape)],
                    V(0, 0, 10),
                    PartialFirstFraction=0.7,
                    PartialSecond=True,
                    PartialSecondFraction=0.3,
                )
                self.assertBuilt(fillet)
                shape = fillet.Shape
                flagged = 0
                for kind, items in (("Edge", shape.Edges), ("Vertex", shape.Vertexes)):
                    for i in range(len(items)):
                        name = App.expandMappedName(
                            shape.getElementMappedName("%s%d" % (kind, i + 1))
                        )
                        self.assertIsNone(Masker.unsortedList(name), (kind, i + 1, name))
                        flagged += "PFS" in name
                self.assertGreater(flagged, 0)

    def testStopBesideAConsumedFaceFails(self):
        """The top exactly R wide (or the front exactly R high): the round cuts that face in two,
        one piece beyond each stop, and the pieces are named by the ends they keep, not by the
        bounds (review pre-push-ff1088 r2). Version 1 refuses it aloud; 1.05 R builds."""
        for width, height, builds in ((R, 10, False), (60, R, False), (1.05 * R, 10, True)):
            sketch = models.sketch(
                self.doc, "Bar", models.rectangle(0, 0, 60, width), self.body
            )
            pad = models.pad(self.body, sketch, height)
            self.doc.recompute()
            edge = self.edgeName(
                pad.Shape,
                lambda e: isinstance(e.Curve, Part.Line)
                and abs(e.BoundBox.ZMin - height) < 1e-6
                and abs(e.BoundBox.ZMax - height) < 1e-6
                and abs(e.BoundBox.YMax) < 1e-6
                and abs(e.BoundBox.XLength - 60) < 1e-6,
            )
            fillet = self.partial(
                pad,
                [edge],
                V(0, 0, height),
                PartialFirstFraction=0.7,
                PartialSecond=True,
                PartialSecondFraction=0.3,
            )
            if builds:
                self.assertBuilt(fillet)
                self.assertAlmostEqual(
                    fillet.Shape.Volume, pad.Shape.Volume - S * 24, delta=1e-6 * pad.Shape.Volume
                )
            else:
                self.assertFails(fillet, "cuts a face beside a stop in two")
            for obj in (fillet, pad, sketch):
                self.doc.removeObject(obj.Name)

    def testSaveAndReload(self):
        import os
        import tempfile

        pad = self.block()
        fillet = self.partial(
            pad,
            [self.topEdge(pad.Shape)],
            V(0, 0, 10),
            PartialFirstFraction=0.6,
            PartialSecond=True,
            PartialSecondFraction=0.4,
        )
        self.assertBuilt(fillet)
        volume = fillet.Shape.Volume
        path = os.path.join(tempfile.mkdtemp(), "partial.FCStd")
        self.doc.saveAs(path)
        name = self.doc.Name
        App.closeDocument(name)
        self.doc = App.openDocument(path)
        fillet = self.doc.getObject("Fillet")
        self.assertTrue(fillet.Partial)
        self.assertAlmostEqual(fillet.PartialFirstFraction, 0.6)
        fillet.touch()
        self.doc.recompute()
        self.assertBuilt(fillet)
        self.assertAlmostEqual(fillet.Shape.Volume, volume, delta=1e-9 * volume)


if __name__ == "__main__":
    unittest.main()
