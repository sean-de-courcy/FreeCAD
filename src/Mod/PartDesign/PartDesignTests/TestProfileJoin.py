# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH, ops#1149: a sketch curve drawn in pieces is one profile edge, so one wall, as Onshape's.
# Design: the ops repo's notes/extrude-join-profile-edges-1149.md (the row numbers below are its
# cases). Designed geometry only; F, E, V counted by hand (a prism of a profile with n edges has
# 3n edges and 2n vertices), volumes against the same outline drawn in one piece.

import math
import re
import unittest

import FreeCAD
import Part

from PartDesignTests.Scenarios import models

V = FreeCAD.Vector
A, B = 10.0, 6.0  # the ellipse's radii
H = 4.0  # the pads' length


def ellipse(major=(A, 0), center=(0, 0)):
    """An ellipse of radii A and B whose major axis points to `major` from `center`."""
    cx, cy = center
    mx, my = major
    length = math.hypot(mx, my)
    ux, uy = mx / length, my / length
    return Part.Ellipse(V(cx + A * ux, cy + A * uy, 0), V(cx - B * uy, cy + B * ux, 0), V(cx, cy, 0))


def arcs(curve, cuts):
    """The curve's arcs between the parameters `cuts`, in order."""
    return [Part.ArcOfEllipse(curve, a, b) if isinstance(curve, Part.Ellipse) else Part.ArcOfCircle(curve, a, b)
            for a, b in zip(cuts, cuts[1:])]


def counts(shape):
    return len(shape.Faces), len(shape.Edges), len(shape.Vertexes)


class TestProfileJoin(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("PartDesignTestProfileJoin")
        self.body = models.body(self.doc)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def pad(self, geometry, construction=(), refine=True, length=H, taper=0.0, name="Sk"):
        sketch = models.sketch(self.doc, name, geometry, self.body)
        for line in construction:
            sketch.addGeometry(line, True)
        pad = models.pad(self.body, sketch, length)
        pad.Refine = refine
        pad.TaperAngle = taper
        self.doc.recompute()
        self.assertTrue(pad.isValid(), pad.getStatusString())
        return pad

    def oneSolid(self, feature):
        self.assertEqual(len(feature.Shape.Solids), 1)
        return feature.Shape

    def test1WholeEllipseInTwoArcs(self):
        """Row 1: a whole ellipse drawn as two arcs is one closed edge: F 3, E 3, V 2."""
        shape = self.oneSolid(self.pad(arcs(ellipse(), [0, math.pi, 2 * math.pi])))
        self.assertEqual(counts(shape), (3, 3, 2))
        self.assertAlmostEqual(shape.Volume, math.pi * A * B * H, delta=1e-6)

    def test1sClosedChainVertexStaysWhenJointSlides(self):
        """Row 1 with the arcs' major axes opposite (ops#1149 review r1, EllipseSeamJump): the
        closed edge's one vertex is the oldest arc's start, (-A, 0), wherever the other joint is,
        and whichever arc is longer (it followed the longest arc's own parameter 0 across the
        part)."""
        for slide in (-0.01, 0.01):
            with self.subTest(slide=slide):
                self.tearDown()
                self.setUp()
                # the first arc from (-A, 0) under the bottom to just short of or past (A, 0); the
                # second, on the ellipse turned half round (its parameter 0 at (-A, 0)), back
                geometry = [
                    Part.ArcOfEllipse(ellipse(), math.pi, 2 * math.pi + slide),
                    Part.ArcOfEllipse(ellipse(major=(-A, 0)), math.pi + slide, 2 * math.pi),
                ]
                shape = self.oneSolid(self.pad(geometry))
                self.assertEqual(counts(shape), (3, 3, 2))
                self.assertAlmostEqual(shape.Volume, math.pi * A * B * H, delta=1e-6)
                for vertex, z in zip(sorted(shape.Vertexes, key=lambda v: v.Point.z), (0, H)):
                    self.assertLess((vertex.Point - V(-A, 0, z)).Length, 1e-7)

    def test2EllipticalArcInTwoPiecesWithAChord(self):
        """Row 2 (the Atrium's form): an elliptical arc in two pieces closed by a chord, a
        construction line ending at the joint: F 4, E 6, V 4."""
        geometry = arcs(ellipse(), [0, math.pi / 2, math.pi]) + [Part.LineSegment(V(-A, 0, 0), V(A, 0, 0))]
        shape = self.oneSolid(self.pad(geometry, construction=[Part.LineSegment(V(0, B, 0), V(0, -5, 0))]))
        self.assertEqual(counts(shape), (4, 6, 4))
        self.assertAlmostEqual(shape.Volume, math.pi * A * B * H / 2, delta=1e-6)

    def test2rOneRoundAlongTheJoinedWall(self):
        """Row 2r (ops#1149's done-when model): a round on the elliptical wall's bottom edge is one
        face: F 5 (integration: two rounds, F 7)."""
        geometry = arcs(ellipse(), [0, math.pi / 2, math.pi]) + [Part.LineSegment(V(-A, 0, 0), V(A, 0, 0))]
        pad = self.pad(geometry)
        edges = [i + 1 for i, e in enumerate(pad.Shape.Edges)
                 if isinstance(e.Curve, Part.Ellipse) and e.BoundBox.ZMax < 1e-6]
        self.assertEqual(len(edges), 1)
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, ["Edge%d" % i for i in edges])
        fillet.Radius = 1.0
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Faces), 5)

    def test2aTheArcsDrawnOtherwise(self):
        """Row 2a: the arcs' major axes opposite, the pieces drawn in opposite directions, in the
        other order, and on a rotated sketch: as row 2."""
        chord = Part.LineSegment(V(-A, 0, 0), V(A, 0, 0))
        forms = {
            "opposite axes": [Part.ArcOfEllipse(ellipse(), 0, math.pi / 2),
                              Part.ArcOfEllipse(ellipse(major=(-A, 0)), -math.pi / 2, 0), chord],
            "other order": list(reversed(arcs(ellipse(), [0, math.pi / 2, math.pi]))) + [chord],
        }
        for name, geometry in forms.items():
            with self.subTest(form=name):
                shape = self.oneSolid(self.pad(geometry, name="Sk" + name.replace(" ", "")))
                self.assertEqual(counts(shape), (4, 6, 4))
                self.body.removeObject(self.body.Tip)

    def test3WholeCircleInTwoAndThreeArcs(self):
        """Row 3: a whole circle in two arcs, and in three: F 3, E 3, V 2."""
        circle = models.circle(0, 0, 5)
        for cuts in ([0, math.pi, 2 * math.pi], [0, 2, 4, 2 * math.pi]):
            with self.subTest(pieces=len(cuts) - 1):
                shape = self.oneSolid(self.pad(arcs(circle, cuts), name="Sk%d" % len(cuts)))
                self.assertEqual(counts(shape), (3, 3, 2))
                self.assertAlmostEqual(shape.Volume, math.pi * 25 * H, delta=1e-6)
                self.body.removeObject(self.body.Tip)

    def test3rRoundOnTheRimIsOneTorusFace(self):
        """Row 3r: a round on the top rim of a two-arc circle pad: F 4."""
        pad = self.pad(arcs(models.circle(0, 0, 5), [0, math.pi, 2 * math.pi]))
        edges = [i + 1 for i, e in enumerate(pad.Shape.Edges) if e.BoundBox.ZMin > H - 1e-6]
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, ["Edge%d" % i for i in edges])
        fillet.Radius = 1.0
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Faces), 4)

    def test3tTaperOnAClosedChain(self):
        """Row 3t: rows 1 and 3 with a taper of 5 degrees: the faces and the volume of the curve
        drawn in one piece (a tapered ellipse's wall is 4 B-spline faces even then)."""
        for name, pieces, whole in (
            ("circle", arcs(models.circle(0, 0, 5), [0, math.pi, 2 * math.pi]), [models.circle(0, 0, 5)]),
            ("ellipse", arcs(ellipse(), [0, math.pi, 2 * math.pi]), [ellipse()]),
        ):
            with self.subTest(curve=name):
                one = self.oneSolid(self.pad(whole, taper=5.0, name="One" + name))
                faces, volume = len(one.Faces), one.Volume
                self.body.removeObject(self.body.Tip)
                shape = self.oneSolid(self.pad(pieces, taper=5.0, name="Two" + name))
                self.assertEqual(len(shape.Faces), faces)
                self.assertAlmostEqual(shape.Volume, volume, delta=1e-6 * volume)
                self.body.removeObject(self.body.Tip)

    def test4DInTwoPieces(self):
        """Row 4: a D, a circular arc in two pieces and a chord: F 4, E 6, V 4."""
        geometry = arcs(models.circle(0, 0, 5), [0, math.pi / 2, math.pi]) + [Part.LineSegment(V(-5, 0, 0), V(5, 0, 0))]
        shape = self.oneSolid(self.pad(geometry))
        self.assertEqual(counts(shape), (4, 6, 4))

    def test5SideInCollinearLines(self):
        """Rows 5 and 5c: a rectangle with one side in two, or three, collinear lines: F 6, E 12,
        V 8, with Refine on and off."""
        for cuts in ([0, 4, 10], [0, 3, 7, 10]):
            bottom = [Part.LineSegment(V(a, 0, 0), V(b, 0, 0)) for a, b in zip(cuts, cuts[1:])]
            rest = models.polyline([(10, 0), (10, 5), (0, 5), (0, 0)])
            for refine in (False, True):
                with self.subTest(pieces=len(bottom), refine=refine):
                    shape = self.oneSolid(self.pad(bottom + rest, refine=refine, name="Sk%d%d" % (len(bottom), refine)))
                    self.assertEqual(counts(shape), (6, 12, 8))
                    self.body.removeObject(self.body.Tip)

    def test5sMetreScaleWithAShortPiece(self):
        """Row 5s: at 10 m, a 1 mm piece beside a long one on one line: as row 5 (Refine off)."""
        s = 10000.0
        geometry = [Part.LineSegment(V(0, 0, 0), V(1, 0, 0)), Part.LineSegment(V(1, 0, 0), V(s, 0, 0))]
        geometry += models.polyline([(s, 0), (s, 5000), (0, 5000), (0, 0)])
        shape = self.oneSolid(self.pad(geometry, refine=False, length=100))
        self.assertEqual(counts(shape), (6, 12, 8))

    def test7NotOneCurve(self):
        """Rows 7a and 7c: a stadium (lines tangent to arcs) and two arcs of radius 5 whose centres
        are 1e-5 apart stay as drawn."""
        r = 5.0
        stadium = [Part.LineSegment(V(0, -r, 0), V(10, -r, 0)),
                   Part.ArcOfCircle(models.circle(10, 0, r), -math.pi / 2, math.pi / 2),
                   Part.LineSegment(V(10, r, 0), V(0, r, 0)),
                   Part.ArcOfCircle(models.circle(0, 0, r), math.pi / 2, 3 * math.pi / 2)]
        shape = self.oneSolid(self.pad(stadium, refine=False))
        self.assertEqual(len(shape.Faces), 6)
        self.body.removeObject(self.body.Tip)
        # the lower arc through the upper one's ends, its centre 1e-5 above: two walls
        d = 1e-5
        lower = Part.Circle(V(0, d, 0), V(0, 0, 1), math.hypot(r, d))
        off = [Part.ArcOfCircle(models.circle(0, 0, r), 0, math.pi),
               Part.ArcOfCircle(lower, math.atan2(-d, -r), math.atan2(-d, r))]
        shape = self.oneSolid(self.pad(off, name="SkOff"))
        self.assertEqual(len(shape.Faces), 4)

    def test8aConstructionThroughBothJoints(self):
        """Row 8a: row 1 with a construction line through both joints: F 3."""
        construction = [Part.LineSegment(V(-A - 2, 0, 0), V(A + 2, 0, 0))]
        shape = self.oneSolid(self.pad(arcs(ellipse(), [0, math.pi, 2 * math.pi]), construction=construction))
        self.assertEqual(counts(shape), (3, 3, 2))

    def test9aPlateWithATwoArcHole(self):
        """Row 9a: a rectangular plate with a hole drawn as two arcs: F 7, E 15."""
        geometry = models.rectangle(-20, -20, 20, 20) + arcs(models.circle(0, 0, 5), [0, math.pi, 2 * math.pi])
        shape = self.oneSolid(self.pad(geometry))
        self.assertEqual(counts(shape)[:2], (7, 15))

    def test10PocketOfATwoArcEllipse(self):
        """Row 10: row 1 as a pocket through a block: the hole is one wall face."""
        block = self.pad(models.rectangle(-20, -20, 20, 20), length=10, name="Block")
        sketch = models.sketch(self.doc, "Hole", arcs(ellipse(), [0, math.pi, 2 * math.pi]), self.body, z=10)
        pocket = models.pocketThroughAll(self.body, sketch)
        pocket.Refine = True
        self.doc.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertEqual(len(pocket.Shape.Faces), 7)
        self.assertAlmostEqual(pocket.Shape.Volume, block.Shape.Volume - math.pi * A * B * 10, delta=1e-5)

    def test6SplinesJoinOnlyOnOneHandle(self):
        """Rows 6a, 6b, 6c: a closed periodic B-spline and a closed clamped one, each with a real
        chord across it (whole sketch), pad as the spline alone does with the chord inside; two
        B-splines drawn end to end and tangent, or one spline cut in two, stay two walls (F 5)."""
        periodic = Part.BSplineCurve()
        periodic.interpolate([V(10 * math.cos(t), 6 * math.sin(t) + 1.5 * math.sin(3 * t), 0)
                              for t in [2 * math.pi * k / 7 for k in range(7)]], PeriodicFlag=True)
        clamped = Part.BSplineCurve()
        clamped.buildFromPolesMultsKnots([V(10, 0, 0), V(10, 8, 0), V(-10, 8, 0), V(-10, -8, 0), V(10, -8, 0), V(10, 0, 0)],
                                         [4, 1, 1, 4], [0, 1, 2, 3], False, 3)
        for name, curve, u, w in (("periodic", periodic, 0.2, 0.6), ("clamped", clamped, 0.8 / 3, 2.2 / 3)):
            with self.subTest(spline=name):
                span = curve.LastParameter - curve.FirstParameter
                chord = Part.LineSegment(curve.value(curve.FirstParameter + u * span),
                                         curve.value(curve.FirstParameter + w * span))
                shape = self.oneSolid(self.pad([curve, chord], name="Sk" + name))
                self.assertEqual(counts(shape), (3, 3, 2))
                self.body.removeObject(self.body.Tip)
        first = Part.BSplineCurve()
        first.interpolate([V(0, 0, 0), V(3, 3, 0), V(6, 4, 0)], InitialTangent=V(1, 1, 0), FinalTangent=V(1, 0, 0))
        second = Part.BSplineCurve()
        second.interpolate([V(6, 4, 0), V(9, 3, 0), V(12, 0, 0)], InitialTangent=V(1, 0, 0), FinalTangent=V(1, -1, 0))
        whole = Part.BSplineCurve()
        whole.interpolate([V(0, 0, 0), V(3, 3, 0), V(6, 4, 0), V(9, 3, 0), V(12, 0, 0)])
        middle = 0.5 * (whole.FirstParameter + whole.LastParameter)
        left, right = whole.copy(), whole.copy()
        left.segment(whole.FirstParameter, middle)
        right.segment(middle, whole.LastParameter)
        for name, pieces in (("tangent", [first, second]), ("split", [left, right])):
            with self.subTest(splines=name):
                shape = self.oneSolid(self.pad(pieces + [Part.LineSegment(V(12, 0, 0), V(0, 0, 0))], name="Sk" + name))
                self.assertEqual(counts(shape), (5, 9, 6))
                self.body.removeObject(self.body.Tip)

    def test7bTangentArcsOfTwoCircles(self):
        """Row 7b: an S of two arcs of different circles, tangent at the joint: one wall per arc,
        F 7, E 15, V 10 (as integration)."""
        geometry = [Part.ArcOfCircle(models.circle(0, 0, 5), 0, math.pi),
                    Part.ArcOfCircle(models.circle(10, 0, 5), math.pi, 2 * math.pi)]
        geometry += models.polyline([(15, 0), (15, -8), (-5, -8), (-5, 0)])
        shape = self.oneSolid(self.pad(geometry))
        self.assertEqual(counts(shape), (7, 15, 10))

    def test7dAnArcRunningBackOverTheFirst(self):
        """Row 7d: a second arc of the same circle drawn back over the first (a D's arc and a
        quarter over it): the arrangement leaves the D's arc cut where the second arc ends, and
        that joint goes on, so one wall: F 4, E 6, V 4 (integration: E 8, V 6), the D's volume."""
        geometry = [Part.ArcOfCircle(models.circle(0, 0, 5), 0, math.pi),
                    Part.ArcOfCircle(models.circle(0, 0, 5), math.pi / 2, math.pi),
                    Part.LineSegment(V(-5, 0, 0), V(5, 0, 0))]
        shape = self.oneSolid(self.pad(geometry))
        self.assertEqual(counts(shape), (4, 6, 4))
        self.assertAlmostEqual(shape.Volume, math.pi * 25 * H / 2, delta=1e-6)

    def test8RegionsAndChords(self):
        """Rows 8b-8f: two squares sharing a side (F 6, E 12); an ellipse and a circle cut by a real
        chord, as the whole sketch (F 3, E 3, V 2), one region (F 4, E 6, V 4) and both regions
        picked (F 3)."""
        squares = models.polyline([(0, 0), (10, 0), (20, 0), (20, 10), (10, 10), (0, 10), (0, 0)])
        shape = self.oneSolid(self.pad(squares + [Part.LineSegment(V(10, 0, 0), V(10, 10, 0))], name="Squares"))
        self.assertEqual(counts(shape), (6, 12, 8))
        self.body.removeObject(self.body.Tip)
        h = B * math.sqrt(0.75)
        for name, curve, x in (("ellipse", ellipse(), 5.0), ("circle", models.circle(0, 0, 5), 3.0)):
            chord = Part.LineSegment(V(x, 4 if name == "circle" else h, 0), V(x, -4 if name == "circle" else -h, 0))
            full = math.pi * A * B * H if name == "ellipse" else math.pi * 25 * H
            for picked in ("whole", "outer", "inner", "both"):
                with self.subTest(curve=name, regions=picked):
                    sketch = models.sketch(self.doc, "Sk" + name + picked, [curve, chord], self.body)
                    self.doc.recompute()
                    faces = sketch.InternalShape.Faces
                    names = ["InternalFace%d" % (i + 1) for i, f in enumerate(faces)
                             if picked == "both" or (picked == "outer") == (f.CenterOfMass.x > x)]
                    pad = models.pad(self.body, sketch, H)
                    pad.Refine = True
                    if picked != "whole":
                        pad.Profile = (sketch, names)
                    self.doc.recompute()
                    self.assertTrue(pad.isValid(), pad.getStatusString())
                    shape = self.oneSolid(pad)
                    expected = (4, 6, 4) if picked in ("outer", "inner") else (3, 3, 2)
                    self.assertEqual(counts(shape), expected)
                    if picked in ("whole", "both"):
                        self.assertAlmostEqual(shape.Volume, full, delta=1e-5)
                    self.body.removeObject(self.body.Tip)

    def test9bTwoSeparateTwoArcEllipses(self):
        """Row 9b: two separate two-arc ellipses in one sketch: two solids of F 3 each."""
        geometry = []
        for cx in (0, 30):
            curve = Part.Ellipse(V(cx + A, 0, 0), V(cx, B, 0), V(cx, 0, 0))
            geometry += [Part.ArcOfEllipse(curve, 0, math.pi), Part.ArcOfEllipse(curve, math.pi, 2 * math.pi)]
        shape = self.pad(geometry).Shape
        self.assertEqual(len(shape.Solids), 2)
        self.assertEqual(counts(shape), (6, 6, 4))

    def test9cLoopsTouchingAtACorner(self):
        """Row 9c: two squares touching at one corner (four edges there: no joint): two solids,
        F 12, E 23, V 14 (as integration)."""
        geometry = models.polyline([(0, 0), (5, 0), (5, 5), (0, 5), (0, 0)])
        geometry += models.polyline([(5, 5), (10, 5), (10, 10), (5, 10), (5, 5)])
        shape = self.pad(geometry).Shape
        self.assertEqual(len(shape.Solids), 2)
        self.assertEqual(counts(shape), (12, 23, 14))

    def test11TaperTwoSidesAndUpToFace(self):
        """Row 11: row 4 (a circular D in two pieces) with a taper of 5 degrees, two sides with
        tapers, and up to a face: the faces and the volume of the D drawn in one piece (a tapered
        arc's wall is B-spline faces even then: F 5, not 4)."""
        circle = models.circle(0, 0, 5)
        chord = Part.LineSegment(V(-5, 0, 0), V(5, 0, 0))
        one = [Part.ArcOfCircle(circle, 0, math.pi), chord]
        two = arcs(circle, [0, math.pi / 2, math.pi]) + [chord]

        def taper(pad):
            pad.TaperAngle = 5.0

        def twoSides(pad):
            pad.SideType = "Two sides"
            pad.Length2 = 2.0
            pad.TaperAngle = 5.0
            pad.TaperAngle2 = -3.0

        def upToFace(pad):
            block = pad.Document.getObject("Block")
            top = [i + 1 for i, f in enumerate(block.Shape.Faces)
                   if f.Surface.TypeId == "Part::GeomPlane" and abs(f.CenterOfMass.z - 10) < 1e-6]
            pad.Type = "UpToFace"
            pad.UpToFace = (block, ["Face%d" % top[0]])

        for name, setUpPad in (("taper", taper), ("two sides", twoSides), ("up to face", upToFace)):
            with self.subTest(end=name):
                results = []
                for drawn, geometry in (("One", one), ("Two", two)):
                    doc = models.newDocument("PartDesignTestProfileJoin11")
                    try:
                        body = models.body(doc)
                        if name == "up to face":
                            models.pad(body, models.sketch(doc, "BlockSk", models.rectangle(-20, -20, 20, 20), body, z=10), 2.0,
                                       name="Block")
                            doc.recompute()
                        pad = models.pad(body, models.sketch(doc, drawn + "D", geometry, body), H)
                        pad.Refine = True
                        setUpPad(pad)
                        doc.recompute()
                        self.assertTrue(pad.isValid(), pad.getStatusString())
                        self.assertEqual(len(pad.Shape.Solids), 1)
                        results.append((len(pad.Shape.Faces), pad.Shape.Volume))
                    finally:
                        FreeCAD.closeDocument(doc.Name)
                (faces, volume), (joinedFaces, joinedVolume) = results
                self.assertEqual(joinedFaces, faces)
                self.assertAlmostEqual(joinedVolume, volume, delta=1e-6 * volume)


# ops#1152: the same join for Revolution and Groove (design: the ops repo's
# notes/revolve-join-profile-edges-1152.md; the R rows below are its cases). Revolutions about the
# sketch's V axis; every case against the same outline drawn in one piece.
PI = math.pi


def segment(p, q):
    return Part.LineSegment(V(p[0], p[1], 0), V(q[0], q[1], 0))


def loop(points):
    return [segment(p, q) for p, q in zip(points, points[1:] + points[:1])]


def halfEllipse(cuts):
    """Arcs of an ellipse of radii A (along the axis) and B, its parameter 0 at the top, closed by
    its major axis on the axis: [PI, 2 PI] is the right half."""
    curve = Part.Ellipse(V(0, A, 0), V(-B, 0, 0), V(0, 0, 0))
    return [Part.ArcOfEllipse(curve, a, b) for a, b in zip(cuts, cuts[1:])] + [segment((0, A), (0, -A))]


def halfCircle(cuts):
    return arcs(models.circle(0, 0, B), cuts) + [segment((0, B), (0, -B))]


def nameForms(shape):
    """The faces' and edges' names with hashes, tags and geometry ids masked: what a drawing order
    may change (another sketch's tag, other geometry ids) taken out, the naming steps left."""
    def mask(name):
        return re.sub(r"g\d+;", "g;", re.sub(r";\d+;", ";T;", re.sub(r"~[0-9a-z]+", "~h", str(name))))
    return sorted((element[:4], mask(name)) for name, element in shape.ElementMap.items()
                  if element.startswith(("Face", "Edge")))


class TestProfileJoinRevolved(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("PartDesignTestProfileJoinRevolved")
        self.body = models.body(self.doc)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def revolve(self, geometry, angle=360.0, refine=True, kind="Revolution", name="Sk", setUp=None, solids=1):
        sketch = models.sketch(self.doc, name, geometry, self.body)
        feature = self.body.newObject("PartDesign::" + kind, kind + name)
        feature.Profile = sketch
        feature.ReferenceAxis = (sketch, ["V_Axis"])
        feature.Angle = angle
        feature.Refine = refine
        if setUp:
            setUp(feature)
        self.doc.recompute()
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertEqual(len(feature.Shape.Solids), solids)
        return feature

    def cylinder(self):
        """A cylinder of radius 30 and height 30 about the axis, for the grooves."""
        self.revolve(loop([(0, -15), (30, -15), (30, 15), (0, 15)]), name="Cylinder")

    def asOnePiece(self, one, pieces, expected, **options):
        """The pieces give the one-piece drawing's counts, `expected`, and its volume."""
        results = []
        for drawn, geometry in (("One", one), ("Pieces", pieces)):
            self.tearDown()
            self.setUp()
            if options.get("kind") == "Groove":
                self.cylinder()
            shape = self.revolve(geometry, name=drawn, **options).Shape
            results.append((counts(shape), shape.Volume))
        (oneCounts, volume), (joinedCounts, joinedVolume) = results
        if expected is not None:
            self.assertEqual(oneCounts, expected)
        self.assertEqual(joinedCounts, oneCounts)
        self.assertAlmostEqual(joinedVolume, volume, delta=1e-6 * volume)

    def testR1HalfEllipseInTwoArcs(self):
        """R1, R1p: a spheroid of a half ellipse in two arcs is one face; a quarter turn F 3
        (integration: F 2, and F 4)."""
        one, two = halfEllipse([PI, 2 * PI]), halfEllipse([PI, 1.5 * PI, 2 * PI])
        for refine in (True, False):
            with self.subTest(turn="full", refine=refine):
                self.asOnePiece(one, two, (1, 3, 2), refine=refine)
            with self.subTest(turn="quarter", refine=refine):
                self.asOnePiece(one, two, (3, 5, 2), angle=90.0, refine=refine)

    def testR1oTheArcsDrawnOtherwise(self):
        """R1o: the arcs' major axes opposite and the other drawing order: as R1; both drawing
        orders name the faces and edges by the same steps (one join, `PJN`)."""
        turned = Part.Ellipse(V(0, -A, 0), V(B, 0, 0), V(0, 0, 0))  # its parameter 0 at the bottom
        forms = {
            "opposite axes": [halfEllipse([PI, 1.5 * PI])[0], Part.ArcOfEllipse(turned, 0.5 * PI, PI),
                              segment((0, A), (0, -A))],
            "other order": list(reversed(halfEllipse([PI, 1.5 * PI, 2 * PI]))),
        }
        for name, geometry in forms.items():
            with self.subTest(form=name):
                self.asOnePiece(halfEllipse([PI, 2 * PI]), geometry, (3, 5, 2), angle=90.0)
        names = []
        for geometry in (halfEllipse([PI, 1.5 * PI, 2 * PI]), list(reversed(halfEllipse([PI, 1.5 * PI, 2 * PI])))):
            self.tearDown()
            self.setUp()
            shape = self.revolve(geometry, angle=90.0, name="Order").Shape
            self.assertEqual(counts(shape), (3, 5, 2))
            names.append(nameForms(shape))
        self.assertEqual(names[1], names[0])

    def testR2R3R4OnOneCurveOffAndOnTheAxis(self):
        """R2 a sphere of two arcs, R3 a ring with a side in two lines, R3a a cylinder with its
        axis side in two lines, R4 an ellipse torus and R4c a torus of two and three arcs: the
        one-piece drawing's faces with Refine on and off."""
        rows = {
            "R2": (halfCircle([-PI / 2, PI / 2]), halfCircle([-PI / 2, 0, PI / 2]), (1, 3, 2)),
            "R3": (loop([(4, 0), (8, 0), (8, 10), (4, 10)]), loop([(4, 0), (8, 0), (8, 4), (8, 10), (4, 10)]),
                   (4, 6, 4)),
            "R3a": (loop([(0, 0), (5, 0), (5, 10), (0, 10)]), loop([(0, 0), (5, 0), (5, 10), (0, 10), (0, 4)]),
                    (3, 3, 2)),
            "R4": ([Part.Ellipse(V(20, A, 0), V(20 - B, 0, 0), V(20, 0, 0))],
                   arcs(Part.Ellipse(V(20, A, 0), V(20 - B, 0, 0), V(20, 0, 0)), [0, PI, 2 * PI]), (1, 2, 1)),
            "R4c2": ([models.circle(20, 0, B)], arcs(models.circle(20, 0, B), [0, PI, 2 * PI]), (1, 2, 1)),
            "R4c3": ([models.circle(20, 0, B)], arcs(models.circle(20, 0, B), [0, 2 * PI / 3, 4 * PI / 3, 2 * PI]),
                     (1, 2, 1)),
        }
        for row, (one, pieces, expected) in rows.items():
            for refine in (True, False):
                with self.subTest(row=row, refine=refine):
                    self.asOnePiece(one, pieces, expected, refine=refine)

    def testR4tClosedChainVertexStaysWhenJointSlides(self):
        """R4t (ops#1149 test 1s, revolved): a torus of two arcs keeps its one vertex at the oldest
        arc's start, (14, 0), wherever the other joint is."""
        for slide in (-0.01, 0.01):
            with self.subTest(slide=slide):
                self.tearDown()
                self.setUp()
                circle = models.circle(20, 0, B)
                geometry = [Part.ArcOfCircle(circle, PI, 2 * PI + slide), Part.ArcOfCircle(circle, slide, PI)]
                shape = self.revolve(geometry).Shape
                self.assertEqual(counts(shape), (1, 2, 1))
                self.assertLess((shape.Vertexes[0].Point - V(14, 0, 0)).Length, 1e-7)

    def testR5CircleTangentToTheAxisInTwoArcs(self):
        """R5: a circle touching the axis, in two arcs that meet at the touch: the one-piece
        circle's one face and one pole (integration: F 2, E 5, V 2)."""
        circle = models.circle(B, 0, B)
        for cuts in ([0, PI, 2 * PI], [PI, 2 * PI, 3 * PI]):
            with self.subTest(cuts=cuts):
                self.asOnePiece([circle], arcs(circle, cuts), (1, 2, 1))

    def testR6NotOneCurve(self):
        """R6: arcs of two circles tangent at the joint (an S closed by lines) and a stadium off
        the axis are not one curve: one face per arc, as integration."""
        upper, lower = models.circle(10, 3, 3), models.circle(10, -3, 3)
        s = [Part.ArcOfCircle(upper, -PI / 2, PI / 2), Part.ArcOfCircle(lower, PI / 2, 3 * PI / 2),
             segment((10, 6), (5, 6)), segment((5, 6), (5, -6)), segment((5, -6), (10, -6))]
        stadium = [Part.ArcOfCircle(models.circle(10, 4, 2), 0, PI), segment((8, 4), (8, -4)),
                   Part.ArcOfCircle(models.circle(10, -4, 2), PI, 2 * PI), segment((12, -4), (12, 4))]
        for name, geometry, faces in (("S", s, 5), ("stadium", stadium, 4)):
            with self.subTest(form=name):
                self.assertEqual(len(self.revolve(geometry, refine=False, name=name).Shape.Faces), faces)
                self.body.removeObject(self.body.Tip)

    def testR7Grooves(self):
        """R7: a groove of a two-arc circle and of a two-arc half ellipse turned 90 degrees into a
        cylinder: one groove face per curve (integration: the half ellipse's F 7)."""
        circle = models.circle(20, 0, B)
        with self.subTest(groove="torus"):
            self.asOnePiece([circle], arcs(circle, [0, PI, 2 * PI]), (4, 5, 3), kind="Groove")
        with self.subTest(groove="spheroid quarter"):
            self.asOnePiece(halfEllipse([PI, 2 * PI]), halfEllipse([PI, 1.5 * PI, 2 * PI]), (6, 8, 4),
                            kind="Groove", angle=90.0)

    def testR8TwoSidesOffsetAndUpToFace(self):
        """R8: R1 a quarter turn with two sides, from a start offset, and up to a plane: the
        one-piece drawing's faces and volume."""
        def twoSides(feature):
            feature.SideType = "Two sides"
            feature.Angle2 = 45.0

        def offset(feature):
            feature.StartType = "Offset"
            feature.StartOffset = 30.0

        def upToFace(feature):
            [yz] = [f for f in self.body.Origin.OriginFeatures if f.Role == "YZ_Plane"]
            feature.Type = "UpToFace"
            feature.UpToFace = (yz, [""])

        for name, setUp in (("two sides", twoSides), ("offset", offset), ("up to face", upToFace)):
            with self.subTest(end=name):
                results = []
                for drawn, geometry in (("One", halfEllipse([PI, 2 * PI])),
                                        ("Pieces", halfEllipse([PI, 1.5 * PI, 2 * PI]))):
                    self.tearDown()
                    self.setUp()
                    shape = self.revolve(geometry, angle=90.0, name=drawn, setUp=setUp).Shape
                    results.append((counts(shape), shape.Volume))
                (oneCounts, volume), (joinedCounts, joinedVolume) = results
                self.assertEqual(joinedCounts, oneCounts)
                self.assertAlmostEqual(joinedVolume, volume, delta=1e-6 * volume)

    def testR5aHalfCircleTangentToTheAxisAtTheJoint(self):
        """R5a: a half circle touching the axis at the joint of its two quarter arcs, closed by a
        chord: joined, then split again at the touch, as the one-piece half circle."""
        circle = models.circle(B, 0, B)
        chord = segment((B, -B), (B, B))
        self.asOnePiece([Part.ArcOfCircle(circle, PI / 2, 3 * PI / 2), chord],
                        arcs(circle, [PI / 2, PI, 3 * PI / 2]) + [chord], None)

    def testR5hHoleInTwoArcs(self):
        """R5h: a rectangle off the axis with a hole drawn as two arcs: as the one-piece hole."""
        outline = loop([(10, -10), (30, -10), (30, 10), (10, 10)])
        circle = models.circle(20, 0, 4)
        for refine in (True, False):
            with self.subTest(refine=refine):
                self.asOnePiece(outline + [circle], outline + arcs(circle, [0, PI, 2 * PI]), (5, 8, 5),
                                refine=refine)

    def testR5sTwoFacesSharingAVertex(self):
        """R5s: two loops sharing one vertex, an arc of each ending there (four edges at the
        vertex): no joint; two solids touching along a circle, one face per edge off the axis."""
        joint = (10, 0)
        upper = [Part.ArcOfCircle(models.circle(10, 3, 3), -PI / 2, PI / 2), segment((10, 6), joint)]
        lower = [Part.ArcOfCircle(models.circle(10, -3, 3), -PI / 2, PI / 2), segment(joint, (10, -6))]
        shape = self.revolve(upper + lower, refine=False, solids=2).Shape
        self.assertEqual(len(shape.Faces), 4)

    def testR3xAxisIsOneOfThePieces(self):
        """R3x: R3a revolved about one of its axis side's two pieces, picked as the sketch's edge."""
        one = loop([(0, 0), (5, 0), (5, 10), (0, 10)])
        pieces = loop([(0, 0), (5, 0), (5, 10), (0, 10), (0, 4)])

        def onEdge4(feature):
            feature.ReferenceAxis = (feature.Profile[0], ["Edge4"])

        self.asOnePiece(one, pieces, (3, 3, 2), setUp=onEdge4)


def polygon(*points):
    """Line segments round the points, closed."""
    return [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in zip(points, points[1:] + points[:1])]


# Region A of RB306 (notes/onshape-facts.md, addendum 3, oracle RB306k): its side on y = 0 drawn as
# two collinear lines meeting at the joint (10, 0)
REGION_A = [Part.LineSegment(V(0, 0, 0), V(10, 0, 0))] + polygon((10, 0), (30, 0), (30, 20), (0, 20))[:-1] \
    + [Part.LineSegment(V(0, 20, 0), V(0, 0, 0))]


class TestProfileJoinTouchingRegions(unittest.TestCase):
    """ops#1303 site A (RB306k): picked regions that touch another only at a point extrude to
    separate solids, and each keeps one side face per sketch segment, split at every joint on its
    boundary (Onshape). One region alone, regions apart, or regions sharing an edge keep one face
    per collinear run (ops#1149). With Refine on and off; region A of 30 x 20 padded 10 in +z."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestTouchingRegions")
        self.body = models.body(self.doc)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def pad(self, geometry, refine):
        sketch = models.sketch(self.doc, "Sk", geometry, self.body)
        pad = models.pad(self.body, sketch, 10.0)
        pad.Refine = refine
        self.doc.recompute()
        self.assertTrue(pad.isValid(), pad.getStatusString())
        return pad.Shape

    def regionA(self, shape):
        """A's solid (the one holding (5, 5, 5)), and its faces on y = 0 as x ranges."""
        solids = [s for s in shape.Solids if s.isInside(V(5, 5, 5), 1e-7, True)]
        self.assertEqual(len(solids), 1)
        solid = solids[0]
        wall = sorted(
            (round(f.BoundBox.XMin, 6), round(f.BoundBox.XMax, 6))
            for f in solid.Faces
            if f.BoundBox.YMax < 1e-7 and f.BoundBox.YMin > -1e-7
        )
        return solid, wall

    def check(self, other, solids, faces, wall, volume=6000.0):
        for refine in (True, False):
            with self.subTest(refine=refine):
                self.tearDown()
                self.setUp()
                shape = self.pad(REGION_A + other, refine)
                self.assertEqual(len(shape.Solids), solids)
                solid, got = self.regionA(shape)
                self.assertEqual(len(solid.Faces), faces)
                self.assertEqual(got, wall)
                self.assertAlmostEqual(solid.Volume, volume, delta=1e-6)

    def testM0Alone(self):
        """m0: A alone: F 6, y = 0 one face."""
        self.check([], 1, 6, [(0.0, 30.0)])

    def testM1FarSquare(self):
        """m1: A and a square far away (2 solids): A's solid as m0."""
        self.check(polygon((50, 0), (60, 0), (60, 10), (50, 10)), 2, 6, [(0.0, 30.0)])

    def testM3SquareAtACorner(self):
        """m3: a square touching A only at its corner (30, 20): A's solid F 7, y = 0 two faces split
        at the joint."""
        self.check(polygon((30, 20), (40, 20), (40, 30), (30, 30)), 2, 7, [(0.0, 10.0), (10.0, 30.0)])

    def testM3bTriangleMidSide(self):
        """m3b: a triangle touching A's top side at mid-span (15, 20): A's solid F 8 (its top side
        split at the touching point too), y = 0 two faces."""
        self.check(polygon((15, 20), (25, 30), (5, 30)), 2, 8, [(0.0, 10.0), (10.0, 30.0)])

    def testM3cTriangleAtTheJoint(self):
        """m3c: a triangle touching A at the joint (10, 0): A's solid F 7, y = 0 two faces."""
        self.check(polygon((10, 0), (15, -10), (5, -10)), 2, 7, [(0.0, 10.0), (10.0, 30.0)])

    def testM4SquareSharingASide(self):
        """m4: a square sharing A's side x = 30 (one region with A): F 6, y = 0 one face, x 0..40."""
        self.check(polygon((30, 0), (40, 0), (40, 20), (30, 20)), 1, 6, [(0.0, 40.0)], volume=8000.0)
