# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH: PartDesign Loft as Onshape's (ops#655, notes/loft-options.md).
#
# Designed geometry only. The expected values are Onshape's (oracle facts GB12, notes/onshape-facts.md), which
# are closed forms where the loft is ruled: the frustum, the cone frustum and the pyramid.

import math
import os
import re
import tempfile
import unittest
import zipfile

import FreeCAD
import Part

from PartDesignTests.Scenarios import models

App = FreeCAD
V = App.Vector
H = 30.0


def square(side):
    h = side / 2
    return models.rectangle(-h, -h, h, h)


class LoftCase(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("PartDesignTestLoftOnshape")
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def loft(self, bottom, top, height=H, **properties):
        """bottom and top: lists of sketch geometry; the top sketch sits `height` above the bottom one."""
        profile = models.sketch(self.doc, "Bottom", bottom, self.body)
        section = models.sketch(self.doc, "Top", top, self.body, z=height)
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = profile
        loft.Sections = [section]
        for name, value in properties.items():
            setattr(loft, name, value)
        self.doc.recompute()
        return loft

    def assertLoft(self, loft, volume, area, faces, delta=0.02):
        self.assertTrue(loft.isValid(), loft.getStatusString())
        shape = loft.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, delta=delta)
        self.assertAlmostEqual(shape.Area, area, delta=delta)
        self.assertEqual(len(shape.Faces), faces)

    def assertStops(self, loft, *words):
        self.assertFalse(loft.isValid(), "expected a stop")
        message = loft.getStatusString()
        for word in words:
            self.assertIn(word.lower(), message.lower(), message)


class TestLoftOnshapePlain(LoftCase):
    """GB12 (a)-(d): Onshape's plain two-profile loft, 30 apart, concentric."""

    def testSquareToSquareIsTheFrustum(self):
        loft = self.loft(square(20), square(10))
        # h/3 (A1 + A2 + sqrt(A1 A2)) = 10 (400 + 100 + 200)
        self.assertLoft(loft, 7000.0, 2324.83, 6)

    def testCircleToCircleIsTheConeFrustum(self):
        loft = self.loft([models.circle(0, 0, 10)], [models.circle(0, 0, 5)])
        self.assertLoft(loft, math.pi * H / 3 * (100 + 25 + 50), 1825.92, 3)

    def testSquareToCircleMatchesOnshape(self):
        # Onshape cuts the circle at the corners' angles and pairs each side with a quarter circle,
        # both parameterised by arc length (V 6586.031 by integration of that ruled surface)
        loft = self.loft(square(20), [models.circle(0, 0, 5)])
        self.assertLoft(loft, 6586.04, 2157.64, 6)
        self.assertEqual(len(loft.Shape.Edges), 12)

    def testCircleToSquareMatchesOnshape(self):
        """The circle first: its cap takes the moved seam too (no vertex left at the sketch's 0 degrees)."""
        loft = self.loft([models.circle(0, 0, 5)], square(20))
        self.assertLoft(loft, 6586.04, 2157.64, 6)
        self.assertEqual(len(loft.Shape.Edges), 12)
        self.assertEqual(len(loft.Shape.Vertexes), 8)

    def testRuledSquareToCircleHasFourSides(self):
        loft = self.loft(square(20), [models.circle(0, 0, 5)], Ruled=True)
        self.assertLoft(loft, 6586.04, 2157.64, 6)
        self.assertEqual(len(loft.Shape.Edges), 12)

    def testSquareToPointIsThePyramid(self):
        loft = self.loft(square(20), [Part.Point(V(0, 0, 0))])
        self.assertLoft(loft, 400 * H / 3, 1664.91, 5)


class TestLoftOnshapeThreeSections(LoftCase):
    """Circle r 5, square 8 at z 15, circle r 3 at z 30. The seam moves only where the surface stays the same
    (two profiles, or ruled); a smooth loft through 3+ sections keeps OCCT's plain loft (deferred, ops#655)."""

    def loft3(self, **properties):
        sketches = [
            models.sketch(self.doc, "Bottom", [models.circle(0, 0, 5)], self.body),
            models.sketch(self.doc, "Middle", square(8), self.body, z=15),
            models.sketch(self.doc, "Top", [models.circle(0, 0, 3)], self.body, z=30),
        ]
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = sketches[0]
        loft.Sections = sketches[1:]
        for name, value in properties.items():
            setattr(loft, name, value)
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        plain = Part.makeLoft([s.Shape.Wires[0] for s in sketches], True, loft.Ruled)
        return loft.Shape, plain

    def testSmoothKeepsThePlainLoft(self):
        shape, plain = self.loft3()
        self.assertAlmostEqual(shape.Volume, plain.Volume, delta=plain.Volume * 1e-9)
        self.assertAlmostEqual(shape.Area, plain.Area, delta=plain.Area * 1e-9)
        # the circles' seam vertex at 0 degrees splits the square's x = 4 side: 5 sides, as OCCT gives
        self.assertEqual(len(shape.Faces), len(plain.Faces))
        self.assertEqual(len(shape.Faces), 7)

    def testRuledPairsTheVertices(self):
        shape, plain = self.loft3(Ruled=True)
        self.assertAlmostEqual(shape.Volume, plain.Volume, delta=plain.Volume * 1e-9)
        # 4 sides per span and the two caps (the plain loft has 5 per span)
        self.assertEqual(len(shape.Faces), 10)


R0, R1, HS = 8.0, 5.0, 6.0  # coaxial circles r 8 at z 0 and r 5 at z 6
FRUSTUM = math.pi * HS * (R0 * R0 + R0 * R1 + R1 * R1) / 3
FRUSTUM_SIDE = math.pi * (R0 + R1) * math.hypot(R0 - R1, HS)


class TestLoftOnshapeCircleSeams(LoftCase):
    """ops#1091: two circles whose sketches put their seam vertices at different angles. Onshape's loft has one
    side face whatever the seams (the capture, two lofts of one part); ThruSections split each circle at the
    other's seam, two side halves. The later circle's seam moves to the first's angle: the surface is the
    same, the side is one face."""

    def turnedLoft(self, degrees, rotation=None, top=None, kind="PartDesign::AdditiveLoft", **properties):
        """Circle R0 at z 0, circle R1 (or `top`) at z HS in a sketch turned `degrees` about its normal."""
        profile = models.sketch(self.doc, "Bottom", [models.circle(0, 0, R0)], self.body)
        tilt = rotation or App.Rotation()
        placement = App.Placement(V(0, 0, HS), tilt.multiply(App.Rotation(V(0, 0, 1), degrees)))
        section = models.sketch(
            self.doc, "Top", top or [models.circle(0, 0, R1)], self.body, placement=placement
        )
        self.profile, self.section = profile, section
        loft = self.body.newObject(kind, "Loft")
        loft.Profile = profile
        loft.Sections = [section]
        for name, value in properties.items():
            setattr(loft, name, value)
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        return loft

    def sideFaces(self, shape):
        return [f for f in shape.Faces if not isinstance(f.Surface, Part.Plane)]

    def assertOneSide(self, shape, volume, sideArea):
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, delta=volume * 1e-6)
        (side,) = self.sideFaces(shape)
        self.assertAlmostEqual(side.Area, sideArea, delta=sideArea * 1e-6)

    def testHalfTurnIsOneSide(self):
        loft = self.turnedLoft(180)
        self.assertOneSide(loft.Shape, FRUSTUM, FRUSTUM_SIDE)
        self.assertEqual(len(loft.Shape.Faces), 3)
        self.assertEqual(len(loft.Shape.Edges), 3)
        self.assertEqual(len(loft.Shape.Vertexes), 2)
        # both seams at the first circle's angle (+x)
        tops = [v.Point for v in loft.Shape.Vertexes if abs(v.Point.z - HS) < 1e-7]
        self.assertEqual(len(tops), 1)
        self.assertLess((tops[0] - V(R1, 0, HS)).Length, 1e-7)

    def testQuarterTurnIsOneSide(self):
        loft = self.turnedLoft(90)
        self.assertOneSide(loft.Shape, FRUSTUM, FRUSTUM_SIDE)
        self.assertEqual(len(loft.Shape.Faces), 3)

    def testRuledHalfTurnIsOneSide(self):
        loft = self.turnedLoft(180, Ruled=True)
        self.assertOneSide(loft.Shape, FRUSTUM, FRUSTUM_SIDE)
        self.assertEqual(len(loft.Shape.Faces), 3)

    def testSameSeamsUnchanged(self):
        """Seams already on the same side: the plain OCCT loft of the two sketch wires, vertex for vertex."""
        loft = self.turnedLoft(0)
        plain = Part.makeLoft(
            [o.Shape.Wires[0] for o in (self.profile, self.section)], True, False
        )
        self.assertOneSide(loft.Shape, plain.Volume, self.sideFaces(plain)[0].Area)
        self.assertEqual(len(loft.Shape.Faces), len(plain.Faces))
        got = sorted((round(v.X, 9), round(v.Y, 9), round(v.Z, 9)) for v in loft.Shape.Vertexes)
        want = sorted((round(v.X, 9), round(v.Y, 9), round(v.Z, 9)) for v in plain.Vertexes)
        self.assertEqual(got, want)

    def testNormalToProfileHalfTurnIsOneSide(self):
        """The profile-condition rebuild keeps the one side; the volume is the aligned seams' loft's."""
        aligned = self.turnedLoft(0, StartCondition="Normal to profile")
        want = aligned.Shape.Volume
        self.assertEqual(len(aligned.Shape.Faces), 3)
        self.body = models.body(self.doc)
        loft = self.turnedLoft(180, StartCondition="Normal to profile")
        self.assertAlmostEqual(loft.Shape.Volume, want, delta=want * 1e-6)
        self.assertEqual(len(loft.Shape.Faces), 3)
        self.assertEqual(len(self.sideFaces(loft.Shape)), 1)

    def testCutIntoABlockIsOneWall(self):
        """The issue's own kind: a removing loft through a 30 x 30 x 6 block, the top circle 1.5 off the axis
        (a B-spline wall, which refine can't merge from halves; coaxial ones are cones and it does). The
        circles pair radially, so every section is a circle: the volume is the frustum's (Cavalieri)."""
        walls = {}
        for degrees in (0, 180):
            box = self.body.newObject("PartDesign::AdditiveBox", "Box")
            box.Length, box.Width, box.Height = 30, 30, HS
            box.Placement = App.Placement(V(-15, -15, 0), App.Rotation())
            centre = -1.5 if degrees else 1.5  # at +1.5 on y either way
            loft = self.turnedLoft(
                degrees, top=[models.circle(0, centre, R1)], kind="PartDesign::SubtractiveLoft"
            )
            shape = loft.Shape
            self.assertTrue(shape.isValid())
            self.assertAlmostEqual(shape.Volume, 30 * 30 * HS - FRUSTUM, delta=1e-5 * FRUSTUM)
            self.assertEqual(len(shape.Faces), 7, degrees)
            (wall,) = self.sideFaces(shape)
            walls[degrees] = wall.Area
            self.body = models.body(self.doc)
        self.assertAlmostEqual(walls[180], walls[0], delta=walls[0] * 1e-6)

    def testTiltedPlaneHalfTurnIsOneSide(self):
        """Circles in planes 20 degrees apart: the half-turned top gives the aligned one's shape, one side."""
        tilt = App.Rotation(V(1, 0, 0), 20)
        aligned = self.turnedLoft(0, rotation=tilt)
        volume = aligned.Shape.Volume
        area = self.sideFaces(aligned.Shape)[0].Area
        self.assertEqual(len(self.sideFaces(aligned.Shape)), 1)
        self.body = models.body(self.doc)
        loft = self.turnedLoft(180, rotation=tilt)
        self.assertOneSide(loft.Shape, volume, area)

    def testThreeRuledCirclesKeepTheirSeams(self):
        """Review r6 (T15, T16): only a loft of two circles moves a seam. Three ruled circles turned 0/180/90 are
        the plain OCCT loft of the sketch wires, as before ops#1091."""
        sketches = [
            models.sketch(self.doc, "Bottom", [models.circle(0, 0, R0)], self.body),
            models.sketch(
                self.doc, "Middle", [models.circle(0, 0, R1)], self.body,
                placement=App.Placement(V(0, 0, HS), App.Rotation(V(0, 0, 1), 180)),
            ),
            models.sketch(
                self.doc, "Top", [models.circle(0, 0, R0)], self.body,
                placement=App.Placement(V(0, 0, 2 * HS), App.Rotation(V(0, 0, 1), 90)),
            ),
        ]
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = sketches[0]
        loft.Sections = sketches[1:]
        loft.Ruled = True
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        plain = Part.makeLoft([s.Shape.Wires[0] for s in sketches], True, True)
        self.assertAlmostEqual(loft.Shape.Volume, abs(plain.Volume), delta=abs(plain.Volume) * 1e-6)
        self.assertEqual(len(loft.Shape.Faces), len(plain.Faces))

    def testSquareToTurnedCircleKeepsTheSquaresRule(self):
        """A polygon neighbour still sets the circle's seam (ops#655): four sides, the half turn changes nothing."""
        straight = self.loft(square(20), [models.circle(0, 0, 5)])
        self.body = models.body(self.doc)
        profile = models.sketch(self.doc, "Square", square(20), self.body)
        section = models.sketch(
            self.doc, "Turned", [models.circle(0, 0, 5)], self.body,
            placement=App.Placement(V(0, 0, H), App.Rotation(V(0, 0, 1), 180)),
        )
        turned = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        turned.Profile = profile
        turned.Sections = [section]
        self.doc.recompute()
        self.assertLoft(turned, straight.Shape.Volume, straight.Shape.Area, 6)

    def testEllipsesAreLeftAsTheyAre(self):
        """Only circles move their seam (an ellipse's ruled surface changes with its seam): the plain loft."""
        ellipse = Part.Ellipse(V(0, 0, 0), 5, 3)
        loft = self.turnedLoft(180, top=[ellipse])
        plain = Part.makeLoft(
            [o.Shape.Wires[0] for o in (self.profile, self.section)], True, False
        )
        self.assertAlmostEqual(loft.Shape.Volume, plain.Volume, delta=plain.Volume * 1e-9)
        self.assertEqual(len(loft.Shape.Faces), len(plain.Faces))

    def testOffCentreCirclesTurnedKeepTheirVolume(self):
        """Q10's circles (r 10 -> r 5 offset 3 along x, 6.35 apart): the fork pairs them radially whatever the
        seams (1163.698, the comment of testEccentricCirclesEachRowItsOwnRule); half-turned, one side, the same."""
        profile = models.sketch(self.doc, "Bottom", [models.circle(0, 0, 10)], self.body)
        section = models.sketch(
            self.doc, "Top", [models.circle(-3, 0, 5)], self.body,
            placement=App.Placement(V(0, 0, 6.35), App.Rotation(V(0, 0, 1), 180)),
        )  # turned: the circle's centre lands at +3 on x
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = profile
        loft.Sections = [section]
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        self.assertAlmostEqual(loft.Shape.Volume, 1163.698, delta=0.01)
        self.assertEqual(len(self.sideFaces(loft.Shape)), 1)

    def tiltedLoft(self, tilts, turns, ruled, pitch=HS):
        """Circles R0, R1, R0... at z 0, pitch, 2 pitch..., sketch k tilted tilts[k] degrees about y and turned
        turns[k] about its own normal; returns the loft's shape and the plain OCCT loft of the same circles
        unturned (sketches whose axes follow the tilt: the untwisted solid, as integration built it)."""
        sketches, plain = [], []
        for k, (tilt, turn) in enumerate(zip(tilts, turns)):
            r = R0 if k % 2 == 0 else R1
            base = App.Placement(V(0, 0, k * pitch), App.Rotation(V(0, 1, 0), tilt))
            turned = App.Placement(base.Base, base.Rotation.multiply(App.Rotation(V(0, 0, 1), turn)))
            sketches.append(models.sketch(self.doc, f"S{k}", [models.circle(0, 0, r)], self.body, placement=turned))
            plain.append(Part.Wire([Part.Edge(models.circle(0, 0, r))]).transformGeometry(base.toMatrix()))
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = sketches[0]
        loft.Sections = sketches[1:]
        loft.Ruled = ruled
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        self.sketches = sketches
        return loft.Shape, Part.makeLoft(plain, True, ruled)

    def testTiltedPlanesBothTurnedKeepTheUntwistedSolid(self):
        """Review r1 T1: tilted 45 degrees about y, both sketches turned 37: the seam turns with the plane
        (a projection put it about 10 degrees off: a twisted, smaller solid)."""
        for ruled in (False, True):
            shape, plain = self.tiltedLoft((0, 45), (37, 37), ruled)
            self.assertAlmostEqual(shape.Volume, plain.Volume, delta=plain.Volume * 1e-6, msg=ruled)
            self.assertEqual(len(self.sideFaces(shape)), 1)
            self.body = models.body(self.doc)

    def testTiltedPlanesBottomTurnedKeepTheUntwistedSolid(self):
        for tilt in (20, 60):
            shape, plain = self.tiltedLoft((0, tilt), (135, 0), True)
            self.assertAlmostEqual(shape.Volume, plain.Volume, delta=plain.Volume * 1e-6, msg=tilt)
            self.assertEqual(len(self.sideFaces(shape)), 1)
            self.body = models.body(self.doc)

    def testRuledChainThroughAnEdgeOnCircleKeepsItsSeams(self):
        """Review r1 T2, ruling A (review r5 T12): three ruled circles tilted 0/45/90, turned 0/37/74. The last circle
        is edge-on to the line from the middle one, so no seam in the loft moves: the plain OCCT loft of the three
        sketch wires, as before ops#1091."""
        shape, _ = self.tiltedLoft((0, 45, 90), (0, 37, 74), True, pitch=20)
        plain = Part.makeLoft([s.Shape.Wires[0] for s in self.sketches], True, True)
        self.assertAlmostEqual(shape.Volume, abs(plain.Volume), delta=abs(plain.Volume) * 1e-6)
        self.assertEqual(len(shape.Faces), len(plain.Faces))

    def testFilletOnTheTopRimSurvives(self):
        """The top rim's edge is a modified name now: a fillet on it survives a change of the profile."""
        loft = self.turnedLoft(180)
        rim = [
            i + 1 for i, e in enumerate(loft.Shape.Edges)
            if abs(e.BoundBox.ZMin - HS) < 1e-7 and abs(e.BoundBox.ZMax - HS) < 1e-7
        ]
        self.assertEqual(len(rim), 1)
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (loft, [f"Edge{rim[0]}"])
        fillet.Radius = 1.0
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        before = fillet.Shape.Volume
        self.assertLess(before, loft.Shape.Volume)
        self.profile.Geometry = [models.circle(0, 0, 9)]
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        # still the top rim: the fillet takes the same volume off the top edge (the bottom is wider now)
        (edge,) = [e for e in fillet.Shape.Edges if abs(e.BoundBox.ZMax - HS) < 1e-7
                   and abs(e.BoundBox.ZMin - HS) < 1e-7]
        self.assertLess(edge.BoundBox.XMax, R1)  # the fillet's inner rim, inside the top circle
        self.assertEqual(len(fillet.Shape.Faces), 4)

    BEND = 20.0  # a pipe bend: circles r 5 centred on an arc of radius 20 about (20, 0, 0) || y

    def bendCentre(self, theta):
        t = math.radians(theta)
        return V(self.BEND * (1 - math.cos(t)), 0, self.BEND * math.sin(t))

    def bendLoft(self, sections, ruled):
        """Circles r 5 at bend angles theta, each in the bend's normal plane there: the sketch is the xy plane
        turned theta about y (its seam on the bend's inner side), flipped 180 about its own x if `flipped`
        (the same plane drawn the other way round), then turned `turn` about its normal. Returns the loft's
        shape and the plain OCCT loft of the same circles unflipped and unturned (seams all on the inner
        side: the untwisted bend, one side face per span)."""
        sketches, plain = [], []
        for k, (theta, flipped, turn) in enumerate(sections):
            rotation = App.Rotation(V(0, 1, 0), theta)
            base = App.Placement(self.bendCentre(theta), rotation)
            if flipped:
                rotation = rotation.multiply(App.Rotation(V(1, 0, 0), 180))
            placement = App.Placement(base.Base, rotation.multiply(App.Rotation(V(0, 0, 1), turn)))
            sketches.append(
                models.sketch(self.doc, f"B{k}", [models.circle(0, 0, 5)], self.body, placement=placement)
            )
            plain.append(Part.Wire([Part.Edge(models.circle(0, 0, 5))]).transformGeometry(base.toMatrix()))
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = sketches[0]
        loft.Sections = sketches[1:]
        loft.Ruled = ruled
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        return loft, Part.makeLoft(plain, True, ruled)

    def rimEdges(self, shape, theta):
        """The closed edges of `shape` that are the circle r 5 at bend angle theta (a rim in two pieces has none)."""
        centre = self.bendCentre(theta)
        return [
            i + 1 for i, e in enumerate(shape.Edges)
            if e.isClosed() and (e.CenterOfMass - centre).Length < 1e-5
            and abs(e.Length - 10 * math.pi) < 1e-5
        ]

    # Ruled bend 0/120, r 0.5: where the ball touches the end circle's plane 90 degrees round from the
    # bend's plane, in the circle's own axes (its centre r from the plane and r from the ruled wall)
    TOUCH_120 = V(0.102667, 4.404025, 0)

    def assertRimsFilletable(self, loft, plain, thetas, msg, touch=None):
        """Each end rim is one edge, and a fillet r 0.5 on it is valid wherever OCCT fillets the plain loft's.
        With `touch` (ops#1542) OCCT's own round is no ball's: it lays each arc square to the rim, which where
        the wall's angle changes along the rim is not where a ball touches (0.0166 mm off at 120 degrees). The
        fillet is then refused, or its edge runs through `touch`; r 0.25 (0.0018 mm off) is valid."""
        for theta in thetas:
            rim = self.rimEdges(loft.Shape, theta)
            self.assertEqual(len(rim), 1, (msg, theta))
            (plainRim,) = self.rimEdges(plain, theta)
            try:
                plainFillet = plain.makeFillet(0.5, [plain.Edges[plainRim - 1]])
                plainOk = plainFillet.isValid() and plainFillet.Volume < plain.Volume
            except Part.OCCError:
                plainOk = False
            if not plainOk:
                continue
            fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
            fillet.Base = (loft, [f"Edge{rim[0]}"])
            fillet.Radius = 0.5
            self.doc.recompute()
            if touch is not None:
                if fillet.isValid():
                    placement = App.Placement(self.bendCentre(theta), App.Rotation(V(0, 1, 0), theta))
                    point = Part.Vertex(placement.multVec(touch))
                    gap = min(point.distToShape(e)[0] for e in fillet.Shape.Edges)
                    self.assertLess(gap, 0.01, (msg, theta, "the round is not the ball's"))
                else:
                    self.assertIn("not the round of its radius", fillet.getStatusString(), (msg, theta))
                fillet.Radius = 0.25
                self.doc.recompute()
            self.assertTrue(fillet.isValid(), (msg, theta, fillet.getStatusString()))
            self.assertLess(fillet.Shape.Volume, loft.Shape.Volume)
            self.body.removeObject(fillet)
            self.doc.removeObject(fillet.Name)
            self.doc.recompute()

    def assertBendAsPlain(self, sections, ruled, spans, touch=None):
        msg = (sections, ruled)
        loft, plain = self.bendLoft(sections, ruled)
        shape = loft.Shape
        self.assertTrue(shape.isValid(), msg)
        self.assertEqual(len(shape.Solids), 1, msg)
        self.assertAlmostEqual(shape.Volume, plain.Volume, delta=plain.Volume * 1e-6, msg=msg)
        self.assertEqual(len(self.sideFaces(plain)), spans, msg)
        self.assertEqual(len(self.sideFaces(shape)), spans, msg)
        self.assertRimsFilletable(loft, plain, (sections[0][0], sections[-1][0]), msg, touch)
        self.body = models.body(self.doc)

    def testBendPast90KeepsOneSide(self):
        """Review r2 T4: a bend past 90 degrees turns the seam by the bend's own angle (the smaller angle
        between the planes, at most 90, put it half a turn off: two side faces, a rim in two pieces),
        whichever way each sketch is drawn and turned."""
        self.assertBendsAsPlain(91)

    def testBend120KeepsOneSide(self):
        """The same at 120 degrees, where OCCT's own round of r 0.5 is off the ball (ops#1542)."""
        self.assertBendsAsPlain(120, self.TOUCH_120)
        # the bottom drawn back, turned
        self.assertBendAsPlain(((0, True, 90), (120, False, 0)), True, 1, self.TOUCH_120)

    def testBend150KeepsOneSide(self):
        """The same at 150 degrees."""
        self.assertBendsAsPlain(150)

    def assertBendsAsPlain(self, bend, touch=None):
        for flipped in (False, True):
            for turn in (0, 180):
                for ruled in (True, False):
                    self.assertBendAsPlain(((0, False, 0), (bend, flipped, turn)), ruled, 1, touch)

    def testPerpendicularDrawnBackKeepsOneSide(self):
        """Review r2 T4/T5: a 90-degree bend, the top sketch drawn back: the normals at right angles take their
        side from the loft's direction, not from the sign of a rounding error."""
        for turn in (0, 90, 180):
            for ruled in (True, False):
                self.assertBendAsPlain(((0, False, 0), (90, True, turn)), ruled, 1)
                self.assertBendAsPlain(((0, True, turn), (90, False, 0)), ruled, 1)

    def testUBendChainKeepsItsSeams(self):
        """A ruled U-bend 0/90/180 (the end planes antiparallel), review r6: three circles move no seam, so the
        loft is the plain OCCT loft of the sketch wires as drawn, as before ops#1091."""
        for turns in ((0, 0, 0), (0, 90, 180), (45, 0, 180)):
            for flips in ((False, False, False), (False, True, True), (True, False, True)):
                sections = tuple((theta, f, t) for theta, f, t in zip((0, 90, 180), flips, turns))
                msg = sections
                loft, _ = self.bendLoft(sections, True)
                drawn = [s for s in self.body.Group if s.TypeId == "Sketcher::SketchObject"]
                plain = Part.makeLoft([s.Shape.Wires[0] for s in drawn], True, True)
                self.assertAlmostEqual(
                    loft.Shape.Volume, abs(plain.Volume), delta=abs(plain.Volume) * 1e-6, msg=msg
                )
                self.assertEqual(len(loft.Shape.Faces), len(plain.Faces), msg)
                self.body = models.body(self.doc)

    def testCircleAfterEllipseKeepsItsSeam(self):
        """Review r3 T6: ruled circle r 8 at z 0, ellipse 9 x 4 at z 12, circle r 6 at z 24 turned 77, the ellipse
        sketch turned 5 to 60: the top circle follows only an adjacent circle, so it keeps its own seam (one
        taken from the bottom circle across the ellipse failed the loft) and the loft is the plain OCCT loft
        of the three sketch wires."""
        for ellipseTurn in (5, 20, 30, 60):
            specs = (
                ([models.circle(0, 0, 8)], 0, 0),
                ([Part.Ellipse(V(0, 0, 0), 9, 4)], 12, ellipseTurn),
                ([models.circle(0, 0, 6)], 24, 77),
            )
            sketches = [
                models.sketch(
                    self.doc, f"S{k}", geometry, self.body,
                    placement=App.Placement(V(0, 0, z), App.Rotation(V(0, 0, 1), turn)),
                )
                for k, (geometry, z, turn) in enumerate(specs)
            ]
            loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
            loft.Profile = sketches[0]
            loft.Sections = sketches[1:]
            loft.Ruled = True
            self.doc.recompute()
            self.assertTrue(loft.isValid(), (ellipseTurn, loft.getStatusString()))
            plain = Part.makeLoft([s.Shape.Wires[0] for s in sketches], True, True)
            self.assertAlmostEqual(loft.Shape.Volume, plain.Volume, delta=plain.Volume * 1e-6, msg=ellipseTurn)
            self.assertEqual(len(loft.Shape.Faces), len(plain.Faces), ellipseTurn)
            self.body = models.body(self.doc)

    def testSideBySideCirclesKeepTheirSeams(self):
        """Review r3 T7: two circles r 5 stood on edge one above the other (centres on z, 30 apart; normals x and
        x turned 30 about z): both are edge-on to the centre line (a moved seam paired them flat), so the
        sketch's seam stays: the plain OCCT loft of the two sketch wires."""
        for turn in (0, 90, 200):
            profile = models.sketch(
                self.doc, "Bottom", [models.circle(0, 0, 5)], self.body,
                placement=App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), V(1, 0, 0))),
            )
            top = V(math.cos(math.radians(30)), math.sin(math.radians(30)), 0)
            section = models.sketch(
                self.doc, "Top", [models.circle(0, 0, 5)], self.body,
                placement=App.Placement(
                    V(0, 0, 30), App.Rotation(V(0, 0, 1), top).multiply(App.Rotation(V(0, 0, 1), turn))
                ),
            )
            loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
            loft.Profile = profile
            loft.Sections = [section]
            loft.Ruled = True
            self.doc.recompute()
            plain = Part.makeLoft([o.Shape.Wires[0] for o in (profile, section)], True, True)
            if plain.isValid() and plain.Volume > 1e-6:
                self.assertTrue(loft.isValid(), (turn, loft.getStatusString()))
                self.assertAlmostEqual(abs(loft.Shape.Volume), abs(plain.Volume), delta=abs(plain.Volume) * 1e-6,
                                       msg=turn)
            self.body = models.body(self.doc)

    def testEdgeOnCircleKeepsItsSeam(self):
        """A top circle in a vertical plane right above the bottom one (seen edge-on along the centre line): its
        seam stays where the sketch put it (ThruSections pairs it by its own rule), the plain OCCT loft of the two
        sketch wires, vertex for vertex, whatever the turn."""
        for turn in (0, 90, 180, 37):
            loft = self.turnedLoft(turn, rotation=App.Rotation(V(0, 1, 0), 90))
            plain = Part.makeLoft([o.Shape.Wires[0] for o in (self.profile, self.section)], True, False)
            self.assertAlmostEqual(loft.Shape.Volume, plain.Volume, delta=plain.Volume * 1e-6, msg=turn)
            self.assertEqual(len(loft.Shape.Faces), len(plain.Faces), turn)
            got = sorted((round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in loft.Shape.Vertexes)
            want = sorted((round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in plain.Vertexes)
            self.assertEqual(got, want, turn)
            self.body = models.body(self.doc)

    def testClosedRingOfCirclesStaysValid(self):
        """A closed ruled ring of 3 or 4 circles r 3 on a circle of radius 20, each normal to it: the loft is valid
        and has the ring's volume (the plain closed loft of the circles with their seams all outward). Moving a
        seam in a closed loft sewed a cap inside the ring (an invalid solid): closed lofts keep their seams."""
        for n in (3, 4):
            sketches, aligned = [], []
            for k in range(n):
                a = math.radians(360.0 * k / n)
                pos = V(20 * math.cos(a), 20 * math.sin(a), 0)
                tangent = V(-math.sin(a), math.cos(a), 0)
                placement = App.Placement(pos, App.Rotation(V(0, 0, 1), tangent))
                sketches.append(
                    models.sketch(self.doc, f"R{n}{k}", [models.circle(0, 0, 3)], self.body, placement=placement)
                )
                circle = Part.Circle(pos, tangent, 3)
                u = circle.parameter(pos + V(pos.x, pos.y, 0).normalize() * 3)
                aligned.append(Part.Wire([Part.Edge(circle, u, u + 2 * math.pi)]))
            loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
            loft.Profile = sketches[0]
            loft.Sections = sketches[1:]
            loft.Ruled = True
            loft.Closed = True
            self.doc.recompute()
            self.assertTrue(loft.isValid(), (n, loft.getStatusString()))
            plain = Part.makeLoft(aligned, True, True, True)
            self.assertTrue(loft.Shape.isValid(), n)
            self.assertEqual(len(loft.Shape.Solids), 1, n)
            self.assertAlmostEqual(loft.Shape.Volume, plain.Volume, delta=plain.Volume * 1e-6, msg=n)
            self.body = models.body(self.doc)

    def testElevenDegreesFromEdgeOnMovesTheSeam(self):
        """Ruling A: a circle 11 degrees from edge-on to the centre line (its plane tilted 79 about y, the
        centres 20 apart on z), turned half a turn, is reseamed: the untwisted solid, one side face. Either
        circle may be the tilted one."""
        for tilts, turns in (((0, 79), (0, 180)), ((79, 0), (180, 0))):
            for ruled in (True, False):
                shape, plain = self.tiltedLoft(tilts, turns, ruled, pitch=20)
                msg = (tilts, ruled)
                self.assertTrue(shape.isValid(), msg)
                self.assertAlmostEqual(shape.Volume, plain.Volume, delta=plain.Volume * 1e-6, msg=msg)
                self.assertEqual(len(self.sideFaces(shape)), 1, msg)
                self.body = models.body(self.doc)

    def testNineDegreesFromEdgeOnKeepsTheSeam(self):
        """Ruling A: the same at 9 degrees from edge-on (tilted 81) is not a well-posed pair: the sketch's seam
        stays, the plain OCCT loft of the two sketch wires (as before ops#1091), vertex for vertex."""
        for tilts, turns in (((0, 81), (0, 180)), ((81, 0), (180, 0))):
            for ruled in (True, False):
                shape, _ = self.tiltedLoft(tilts, turns, ruled, pitch=20)
                plain = Part.makeLoft([s.Shape.Wires[0] for s in self.sketches], True, ruled)
                msg = (tilts, ruled)
                self.assertAlmostEqual(abs(shape.Volume), abs(plain.Volume), delta=abs(plain.Volume) * 1e-6, msg=msg)
                self.assertEqual(len(shape.Faces), len(plain.Faces), msg)
                got = sorted((round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in shape.Vertexes)
                want = sorted((round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in plain.Vertexes)
                self.assertEqual(got, want, msg)
                self.body = models.body(self.doc)

    def twoCircleLoft(self, circles):
        """A ruled loft through circles ((centre, normal, radius, turn), ...) (review r4's and r5's cases): the sketch is
        the xy plane turned onto `normal`, then `turn` degrees about it. Returns the loft and the plain OCCT
        ruled loft of the two sketch wires."""
        sketches = []
        for k, (centre, normal, radius, turn) in enumerate(circles):
            rotation = App.Rotation(V(0, 0, 1), V(*normal)).multiply(App.Rotation(V(0, 0, 1), turn))
            sketches.append(models.sketch(
                self.doc, f"C{k}", [models.circle(0, 0, radius)], self.body,
                placement=App.Placement(V(*centre), rotation),
            ))
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = sketches[0]
        loft.Sections = sketches[1:]
        loft.Ruled = True
        self.doc.recompute()
        return loft, Part.makeLoft([s.Shape.Wires[0] for s in sketches], True, True)

    def testChainThroughAnEdgeOnPairKeepsTheSketchSolid(self):
        """Review r5 T12/T14: a ruled chain of three circles with one pair under 10 degrees from edge-on (first or
        last) moves no seam: a circle moved by its well-posed pair fed the edge-on pair, which kept its drawn seam,
        a solid of its own (silently off by up to 10 percent). The loft is the plain OCCT loft of the sketch wires."""
        def tilted(t):
            return (math.sin(math.radians(t)), 0, math.cos(math.radians(t)))

        tiltedChain = (((0, 0, 0), tilted(0), 5.0), ((0, 0, 20), tilted(45), 5.0), ((0, 0, 40), tilted(84), 5.0))
        edgeOnFirst = (((0, 0, 0), tilted(84), 5.0), ((0, 0, 20), tilted(45), 5.0), ((0, 0, 40), tilted(0), 5.0))
        offset = (((0, 0, 0), (0, 0, 1), 4.0), ((0, 0, 20), (0, 0, 1), 4.0),
                  ((30, 0, 20 + 30 * math.tan(math.radians(6))), (1, 0, 0), 4.0))
        for name, chain, turns in (
            ("tilted 135", tiltedChain, (0, 135, 135)), ("tilted 120", tiltedChain, (0, 120, 120)),
            ("edge-on first", edgeOnFirst, (0, 270, 180)), ("edge-on first less", edgeOnFirst, (0, 75, 180)),
            ("offset", offset, (45, 330, 15)),
        ):
            loft, plain = self.twoCircleLoft([c + (t,) for c, t in zip(chain, turns)])
            self.assertTrue(loft.isValid(), (name, loft.getStatusString()))
            self.assertAlmostEqual(loft.Shape.Volume, abs(plain.Volume), delta=abs(plain.Volume) * 1e-6, msg=name)
            self.assertEqual(len(loft.Shape.Faces), len(plain.Faces), name)
            self.body = models.body(self.doc)

    def testChainWithAnInsideOutSpanKeepsTheSketchSolid(self):
        """Review r6 T15: circles r 2, 4, 5 at (0,0,0), (0,0,32), (-20,0,44), tilted 0, -5, -50 degrees about y,
        every pair well posed, the first sketch turned 90. Moving the later seams to the first's angle turned one
        span inside out while the solid stayed valid (802.5 where the sketches give 3720.3). Three circles move
        no seam: the plain OCCT loft of the sketch wires, as before ops#1091."""
        def tilted(t):
            return (math.sin(math.radians(t)), 0, math.cos(math.radians(t)))

        elbow = (((0, 0, 0), tilted(0), 2.0), ((0, 0, 32), tilted(-5), 4.0), ((-20, 0, 44), tilted(-50), 5.0))
        for turns in ((90, 0, 0), (150, 0, 0), (0, 0, 0)):
            loft, plain = self.twoCircleLoft([c + (t,) for c, t in zip(elbow, turns)])
            self.assertTrue(loft.isValid(), (turns, loft.getStatusString()))
            self.assertAlmostEqual(
                loft.Shape.Volume, abs(plain.Volume), delta=abs(plain.Volume) * 1e-6, msg=turns
            )
            self.assertEqual(len(loft.Shape.Faces), len(plain.Faces), turns)
            self.body = models.body(self.doc)

    def testStoodCirclesJustOffOnePlaneKeepTheirSeams(self):
        """Review r4 T9: two circles r 5 stood on edge 30 apart (normals x, and x turned 30 about z), the top
        centre moved just off the bottom circle's plane: both nearly edge-on, so the sketches' seams stay and
        the loft is the plain OCCT loft of the sketch wires (a moved seam made a valid sliver)."""
        for angle, offset in ((30, -0.1), (30, -0.001), (-30, 0.1)):
            a = math.radians(angle)
            loft, plain = self.twoCircleLoft((
                ((0, 0, 0), (1, 0, 0), 5.0, 0.0),
                ((offset, 0, 30), (math.cos(a), math.sin(a), 0), 5.0, 0.0),
            ))
            msg = (angle, offset)
            self.assertTrue(loft.isValid(), (msg, loft.getStatusString()))
            self.assertAlmostEqual(loft.Shape.Volume, abs(plain.Volume), delta=abs(plain.Volume) * 1e-6, msg=msg)
            self.body = models.body(self.doc)

    def testSkewCirclesBuildAtEveryTurn(self):
        """Review r4 T10: a circle r 3.15 whose plane is 88 degrees from facing the centre line (z, 50 long) and
        one r 3.9 at 48 degrees, 60 degrees round: the bottom one is nearly edge-on, so the sketches' seams stay
        and the loft builds whatever the sketches' turns (as before ops#1091), the plain loft's solid."""
        def normal(fromAxis, around):
            f, a = math.radians(fromAxis), math.radians(around)
            return (math.sin(f) * math.cos(a), math.sin(f) * math.sin(a), math.cos(f))

        for t0, t1 in ((251, 90), (0, 0), (0, 120)):
            loft, plain = self.twoCircleLoft((
                ((0, 0, 0), normal(88, 0), 3.15, t0),
                ((0, 0, 50), normal(48, -60), 3.9, t1),
            ))
            msg = (t0, t1)
            self.assertTrue(loft.isValid(), (msg, loft.getStatusString()))
            self.assertTrue(loft.Shape.isValid(), msg)
            self.assertAlmostEqual(loft.Shape.Volume, abs(plain.Volume), delta=abs(plain.Volume) * 1e-6, msg=msg)
            self.body = models.body(self.doc)


class TestLoftOnshapeConditions(LoftCase):
    """GB12 (e): start condition Normal to profile."""

    def testConditionsDefaultToNone(self):
        loft = self.loft(square(20), square(10))
        self.assertEqual(loft.StartCondition, "None")
        self.assertEqual(loft.EndCondition, "None")
        self.assertEqual(loft.StartMagnitude, 1.0)
        self.assertEqual(loft.EndMagnitude, 1.0)

    def testStartNormalToProfileSquareToCircle(self):
        loft = self.loft(square(20), [models.circle(0, 0, 5)], StartCondition="Normal to profile")
        self.assertLoft(loft, 7894.77, 2350.04, 6, delta=0.1)  # Onshape: 2 decimals, a fitted surface
        box = loft.Shape.BoundBox
        for got, want in [
            (box.XMin, -10),
            (box.XMax, 10),
            (box.YMin, -10),
            (box.YMax, 10),
            (box.ZMin, 0),
            (box.ZMax, H),
        ]:
            self.assertAlmostEqual(got, want, delta=1e-4)

    def testStartIsNormalToTheProfile(self):
        """The side faces leave the start profile along its normal: vertical at z = 0."""
        loft = self.loft(square(20), [models.circle(0, 0, 5)], StartCondition="Normal to profile")
        for face in loft.Shape.Faces:
            if abs(face.BoundBox.ZLength - H) > 1e-6:
                continue  # the caps
            u0, u1, v0, v1 = face.ParameterRange
            for u in (u0 + (u1 - u0) * k / 4 for k in range(5)):
                for v in (v0, v1):
                    point = face.valueAt(u, v)
                    if abs(point.z) < 1e-6:
                        normal = face.normalAt(u, v)
                        self.assertAlmostEqual(normal.z, 0, delta=1e-6)

    def testStartNormalSquareToSquareKeepsSixFaces(self):
        loft = self.loft(square(20), square(10), StartCondition="Normal to profile")
        self.assertTrue(loft.isValid(), loft.getStatusString())
        self.assertEqual(len(loft.Shape.Faces), 6)
        # bulges outward from the frustum: more volume, same base and top
        self.assertGreater(loft.Shape.Volume, 7000.0 + 1)
        self.assertAlmostEqual(loft.Shape.BoundBox.XMax, 10, delta=1e-4)

    def testEndNormalMirrorsStartNormal(self):
        """A circle d10 at z = 0 to a square 20 at z = 30 with the end normal is the start case upside down."""
        loft = self.loft([models.circle(0, 0, 5)], square(20), EndCondition="Normal to profile")
        self.assertLoft(loft, 7894.77, 2350.04, 6, delta=0.1)  # Onshape: 2 decimals, a fitted surface

    def testALargerMagnitudeBulgesMore(self):
        loft = self.loft(square(20), square(10), StartCondition="Normal to profile")
        one = loft.Shape.Volume
        loft.StartMagnitude = 2.0
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        self.assertGreater(loft.Shape.Volume, one + 1)
        self.assertAlmostEqual(loft.Shape.BoundBox.XMax, 10, delta=1e-4)

    @staticmethod
    def places(shape):
        """Each face's and edge's mapped name -> where it is: cap or side, and its centre's angle."""
        out = {}
        for kind, elements in (("Face", shape.Faces), ("Edge", shape.Edges)):
            for i, element in enumerate(elements, 1):
                centre = element.CenterOfMass
                flat = element.BoundBox.ZLength < 1e-6
                place = ("bottom" if centre.z < H / 2 else "top") if flat else "side"
                if math.hypot(centre.x, centre.y) > 1e-6:
                    place += " %d" % (round(math.degrees(math.atan2(centre.y, centre.x))) % 360)
                out[shape.getElementMappedName("%s%d" % (kind, i))] = (kind, place)
        return out

    def assertNamesKept(self, loft, condition):
        """Switching the condition on keeps every face's and edge's mapped name on the same face or edge,
        so a later feature's reference (stored as the mapped name) still lands where it pointed."""
        plain = self.places(loft.Shape)
        self.assertEqual(len(plain), 6 + 12)  # every element named, no two alike
        self.assertNotIn("", plain)
        setattr(loft, condition, "Normal to profile")
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        after = self.places(loft.Shape)
        for mapped, place in plain.items():
            self.assertEqual(after.get(mapped), place, mapped)

    def testNamesMatchThePlainLoft(self):
        self.assertNamesKept(self.loft(square(20), [models.circle(0, 0, 5)]), "StartCondition")

    def testNamesMatchThePlainLoftCircleFirst(self):
        self.assertNamesKept(self.loft([models.circle(0, 0, 5)], square(20)), "EndCondition")

    def testPointProfileStops(self):
        loft = self.loft(square(20), [Part.Point(V(0, 0, 0))], EndCondition="Normal to profile")
        self.assertStops(loft, "normal to profile", "point")

    # ops#963 B: the conditions rebuild every side as a cubic B-spline; a side whose poles all lie in one
    # plane is that plane, as Onshape's is (a studio's flat loft side is a PLANE face there, and eight
    # copies of it around a circular pattern are one face). Designed model: the square x 0..20,
    # y 0..20 at z 0 to the square x 5..15, y 0..10 at z 10, both with an edge in the plane y = 0, so
    # the side between those edges lies in y = 0 whatever the rows' cubic (scripts/repro_963_loft_planar_side.py)
    @staticmethod
    def flatSide():
        return models.rectangle(0, 0, 20, 20), models.rectangle(5, 0, 15, 10)

    def assertFlatSideIsAPlane(self, shape):
        inPlane = [f for f in shape.Faces if all(abs(v.Point.y) < 1e-9 for v in f.Vertexes)]
        self.assertEqual(len(inPlane), 1)
        self.assertIsInstance(inPlane[0].Surface, Part.Plane)
        self.assertAlmostEqual(abs(inPlane[0].Surface.Axis.y), 1, delta=1e-12)
        return inPlane[0]

    def testFlatSideIsAPlane(self):
        bottom, top = self.flatSide()
        loft = self.loft(bottom, top, height=10)
        for start, end in (("None", "Normal to profile"), ("Normal to profile", "None"),
                           ("Normal to profile", "Normal to profile")):
            with self.subTest(start=start, end=end):
                loft.StartCondition = start
                loft.EndCondition = end
                self.doc.recompute()
                self.assertTrue(loft.isValid(), loft.getStatusString())
                kinds = sorted(type(f.Surface).__name__ for f in loft.Shape.Faces)
                # the two caps and the flat side are planes; the three other sides curve
                self.assertEqual(kinds, ["BSplineSurface"] * 3 + ["Plane"] * 3)
                self.assertFlatSideIsAPlane(loft.Shape)

    def testFlatSideMergesWithThePlatesSide(self):
        """On a plate x -10..30, y 0..20, z -5..0 the flat side and the plate's side y = 0 are one face:
        the plate's bottom, its top in two pieces, its four sides, the loft's three curved sides and its
        top, 11 faces, 8 of them planes (refine merges plane faces only)."""
        plate = models.pad(self.body, models.sketch(self.doc, "Plate", models.rectangle(-10, 0, 30, 20),
                                                    self.body, z=-5), 5, "PlatePad")
        bottom, top = self.flatSide()
        loft = self.loft(bottom, top, height=10, EndCondition="Normal to profile", Refine=True)
        self.assertTrue(plate.isValid() and loft.isValid(), loft.getStatusString())
        shape = loft.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces), 11)
        self.assertEqual(sum(isinstance(f.Surface, Part.Plane) for f in shape.Faces), 8)
        side = [f for f in shape.Faces if isinstance(f.Surface, Part.Plane)
                and abs(f.Surface.Axis.y) > 1 - 1e-12 and abs(f.CenterOfMass.y) < 1e-9]
        self.assertEqual(len(side), 1)
        self.assertAlmostEqual(side[0].BoundBox.ZMax, 10, delta=1e-9)  # it reaches the loft's top

    def testCurvedSidesStayBSplines(self):
        """The control: concentric squares have no flat side, and every side stays a B-spline."""
        loft = self.loft(square(20), square(10), StartCondition="Normal to profile")
        kinds = sorted(type(f.Surface).__name__ for f in loft.Shape.Faces)
        self.assertEqual(kinds, ["BSplineSurface"] * 4 + ["Plane"] * 2)

    def testFlatSidesOfAnLDontCrossACap(self):
        """Review pr963b-r1: the L x 0..20, y 0..20 (its notch x 10..20, y 10..20) lofted 10 up to
        the narrower L x 5..20 (notch x 15..20, y 10..20). Its flat sides are planes now, and the
        cap check samples only points on them (a plane's UV box is wider than the face): the loft
        builds, as before, with the end condition 2686.7623 and with both 2750."""
        bottom = models.polygon([(0, 0), (20, 0), (20, 10), (10, 10), (10, 20), (0, 20)])
        top = models.polygon([(5, 0), (20, 0), (20, 10), (15, 10), (15, 20), (5, 20)])
        loft = self.loft(bottom, top, height=10, EndCondition="Normal to profile")
        for start, volume in (("None", 2686.7623), ("Normal to profile", 2750.0)):
            with self.subTest(start=start):
                loft.StartCondition = start
                self.doc.recompute()
                self.assertTrue(loft.isValid(), loft.getStatusString())
                self.assertAlmostEqual(loft.Shape.Volume, volume, places=3)
                kinds = sorted(type(f.Surface).__name__ for f in loft.Shape.Faces)
                self.assertEqual(kinds, ["BSplineSurface"] * 2 + ["Plane"] * 6)



def sides(shape):
    """The side faces of a conditioned loft: the B-splines with one cubic span across (4 rows)."""
    out = [f for f in shape.Faces if isinstance(f.Surface, Part.BSplineSurface)]
    for face in out:
        assert face.Surface.NbVPoles == 4, face.Surface.NbVPoles
    return out


def squareVolume(s0, s1, h, k0=0.0, k1=0.0):
    """Square half-side s0 at z 0 to s1 at z h (concentric) with Onshape's cubic rows: tangent k0 along the
    normal at the start, k1 at the end, a natural (zero second derivative) end where none is set. The
    section at every height is a square, so V = integral of 4 s(v)^2 z'(v) dv (notes/loft-end-conditions.md T1)."""
    q = s0 * s0 + s0 * s1 + s1 * s1
    if k0 and k1:
        return 2 * (70 * h * q + k0 * (25 * s0 * s0 - 8 * s0 * s1 - 17 * s1 * s1)
                    + k1 * (-17 * s0 * s0 - 8 * s0 * s1 + 25 * s1 * s1)) / 105
    if k0:
        return (140 * h * q + k0 * (64 * s0 * s0 - 23 * s0 * s1 - 41 * s1 * s1)) / 105
    return (140 * h * q + k1 * (-41 * s0 * s0 - 23 * s0 * s1 + 64 * s1 * s1)) / 105


class TestLoftEndConditions(LoftCase):
    """Normal to profile as Onshape builds it (decision 396; oracle 17 LE2-LE8, notes/loft-end-conditions.md):
    each side face is one cubic span across, leaving (or reaching) the profile along its normal with tangent
    length k, natural at a free end. The expected volumes are closed forms in k, and k is read from the side
    faces' rows, so these tests hold whatever rule gives k (the rule has its own tests)."""

    def k(self, shape, normal, end=False):
        """3 |R1 - R0| (start) or 3 |R3 - R2| (end) along `normal`, the same on every row of every side."""
        values = []
        for face in sides(shape):
            for row in face.Surface.getPoles():
                step = (row[3] - row[2]) if end else (row[1] - row[0])
                values.append(3 * step.dot(normal))
                # along the normal only: the side meets the profile's plane at 90 degrees
                self.assertLess((step - normal * step.dot(normal)).Length, 1e-9)
        self.assertLess(max(values) - min(values), 1e-9)
        return values[0]

    def assertNatural(self, shape, end):
        """The free end has a zero second derivative across: R1 - 2 R2 + R3 = 0 (or R0 - 2 R1 + R2)."""
        for face in sides(shape):
            for r in face.Surface.getPoles():
                second = (r[1] - r[2] * 2 + r[3]) if end else (r[0] - r[1] * 2 + r[2])
                self.assertLess(second.Length, 1e-9)

    def testStartSquareClosedForm(self):
        loft = self.loft(square(20), square(10), StartCondition="Normal to profile")
        self.assertTrue(loft.isValid(), loft.getStatusString())
        k = self.k(loft.Shape, V(0, 0, 1))
        # Onshape's rule (oracle 17): 0.9 h + 0.1 times the corner rail's length (Onshape's surface: 30.082206)
        self.assertAlmostEqual(k, 0.9 * H + 0.1 * math.sqrt(H * H + 50), delta=1e-9)
        self.assertAlmostEqual(loft.Shape.Volume, squareVolume(10, 5, H, k0=k), delta=1e-6 * 8000)
        self.assertEqual(len(loft.Shape.Faces), 6)
        self.assertNatural(loft.Shape, end=True)
        box = loft.Shape.BoundBox
        for got, want in [(box.XMax, 10), (box.YMin, -10), (box.ZMin, 0), (box.ZMax, H)]:
            self.assertAlmostEqual(got, want, delta=1e-6)

    def testStartSquareMiddlePoint(self):
        """The side through (0, -10, 0) at the middle of its span: (0, -(5.5 s0 + 2.5 s1)/8, (1.5 k + 2.5 h)/8)."""
        loft = self.loft(square(20), square(10), StartCondition="Normal to profile")
        k = self.k(loft.Shape, V(0, 0, 1))
        face = min(sides(loft.Shape), key=lambda f: f.CenterOfMass.y)
        u, _ = face.Surface.parameter(V(0, -10, 0))
        point = face.Surface.value(u, 0.5)
        want = V(0, -(5.5 * 10 + 2.5 * 5) / 8, (1.5 * k + 2.5 * H) / 8)
        self.assertLess((point - want).Length, 1e-7, (point, want))

    def testEndSquareClosedForm(self):
        loft = self.loft(square(20), square(10), EndCondition="Normal to profile")
        self.assertTrue(loft.isValid(), loft.getStatusString())
        k = self.k(loft.Shape, V(0, 0, 1), end=True)
        self.assertAlmostEqual(loft.Shape.Volume, squareVolume(10, 5, H, k1=k), delta=1e-6 * 8000)
        self.assertNatural(loft.Shape, end=False)

    def testBothSquareClosedForm(self):
        loft = self.loft(
            square(20), square(10), StartCondition="Normal to profile", EndCondition="Normal to profile"
        )
        self.assertTrue(loft.isValid(), loft.getStatusString())
        k0 = self.k(loft.Shape, V(0, 0, 1))
        k1 = self.k(loft.Shape, V(0, 0, 1), end=True)
        self.assertAlmostEqual(k0, k1, delta=1e-9)  # one length per profile pair (LE2)
        self.assertAlmostEqual(loft.Shape.Volume, squareVolume(10, 5, H, k0, k1), delta=1e-6 * 8000)

    def testMagnitudeScalesTheTangent(self):
        """Linear in the magnitude (LE3: m 0.5 gives k / 2)."""
        loft = self.loft(square(20), square(10), StartCondition="Normal to profile")
        one = self.k(loft.Shape, V(0, 0, 1))
        loft.StartMagnitude = 0.5
        self.doc.recompute()
        self.assertAlmostEqual(self.k(loft.Shape, V(0, 0, 1)), one / 2, delta=1e-9)

    def testCircleClosedForm(self):
        """Concentric circles: the section is a circle, V = pi/4 times the square's form with s = r."""
        loft = self.loft(
            [models.circle(0, 0, 10)], [models.circle(0, 0, 5)], StartCondition="Normal to profile"
        )
        self.assertTrue(loft.isValid(), loft.getStatusString())
        k = self.k(loft.Shape, V(0, 0, 1))
        want = math.pi / 4 * squareVolume(10, 5, H, k0=k)
        self.assertAlmostEqual(loft.Shape.Volume, want, delta=1e-6 * want)
        self.assertEqual(len(loft.Shape.Faces), 3)

    def testEccentricCirclesEachRowItsOwnRule(self):
        """Oracle 18 Q10 (ops#640): circle r10 -> circle r5 offset 3, 6.35 apart, start Normal to profile.
        A circle has no corner rails, so each row takes the rule at its own rail, not the seam rail's:
        congruent lofts agree whichever way the offset points (the seam rail's value on every row gave
        1365.35 / 1371.55 / 1376.59). Onshape, offset along its seam (+x, -x): V 1372.957 / 1372.915
        (evVolume; its split-sum 1372.946 / 1372.950: +-0.04), A 814.3348, k 6.380750 at the near side
        and 6.736382 at the far side."""
        h = 6.35
        nearK = 0.9 * h + 0.1 * math.hypot(h, 2)  # the rail on the offset's side reaches 2 inwards
        farK = 0.9 * h + 0.1 * math.hypot(h, 8)
        volumes = {}
        for name, (x, y) in (("+x", (3, 0)), ("-x", (-3, 0)), ("+y", (0, 3))):
            loft = self.loft(
                [models.circle(0, 0, 10)],
                [models.circle(x, y, 5)],
                height=h,
                StartCondition="Normal to profile",
            )
            self.assertTrue(loft.isValid(), loft.getStatusString())
            self.assertEqual(len(loft.Shape.Faces), 3)
            volumes[name] = loft.Shape.Volume
            (face,) = sides(loft.Shape)
            ks = []
            for row in face.Surface.getPoles():
                step = row[1] - row[0]
                self.assertLess((step - V(0, 0, step.z)).Length, 1e-9)  # along the normal
                ks.append(3 * step.z)
            self.assertAlmostEqual(min(ks), nearK, delta=2e-4, msg=name)
            self.assertAlmostEqual(max(ks), farK, delta=2e-4, msg=name)
            if name != "+y":
                self.assertAlmostEqual(loft.Shape.Volume, 1372.95, delta=0.05, msg=name)
                self.assertAlmostEqual(loft.Shape.Area, 814.3348, delta=0.01, msg=name)
            self.body = models.body(self.doc)  # the next case in a body of its own
        # Offset across Onshape's seam (+y) Onshape gives 1362.002: its plain loft pairs the circles' points
        # skewed there (1149.644 against 1163.695 with no condition, Q10), while the fork's plain loft pairs
        # them radially wherever the seam is (1163.698 in every direction). That is the plain loft's
        # pairing, not this condition: here the fork stays turn-invariant, to the edges' fit (each is
        # sampled from its seam: 0.004 apart on macOS CI), far inside the seam rail's spread of 11.
        self.assertAlmostEqual(volumes["+y"], volumes["+x"], delta=0.05)
        self.assertAlmostEqual(volumes["-x"], volumes["+x"], delta=0.05)

    def testRemoveIntoABlock(self):
        """Liquid feeder base #8's class (T3): a Remove loft from a rectangle on a block's face to a smaller one
        8 inside, end Normal to profile. The removed volume is the rectangles' closed form in k."""
        box = self.body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length, box.Width, box.Height = 40, 20, 20
        box.Placement = App.Placement(V(-20, 0, 0), App.Rotation())
        turn = App.Rotation(V(1, 0, 0), 90)  # sketch (x, y) -> (x, 0, y)
        front = models.sketch(self.doc, "Front", models.rectangle(-6, 4, 6, 10), self.body,
                              placement=App.Placement(V(0, 0, 0), turn))
        back = models.sketch(self.doc, "Back", models.rectangle(-3, 5, 3, 9), self.body,
                             placement=App.Placement(V(0, 8, 0), turn))
        cut = self.body.newObject("PartDesign::SubtractiveLoft", "Cut")
        cut.Profile = front
        cut.Sections = [back]
        cut.EndCondition = "Normal to profile"
        self.doc.recompute()
        self.assertTrue(cut.isValid(), cut.getStatusString())
        k = self.k(cut.AddSubShape, V(0, 1, 0), end=True)
        w0, h0, w1, h1, h = 12, 6, 6, 4, 8
        removed = (h * (h0 * w0 / 3 + (h0 * w1 + h1 * w0) / 6 + h1 * w1 / 3)
                   + k * (-41 * h0 * w0 / 420 - 23 * (h0 * w1 + h1 * w0) / 840 + 16 * h1 * w1 / 105))
        self.assertAlmostEqual(16000 - cut.Shape.Volume, removed, delta=1e-6 * 16000)
        self.assertAlmostEqual(16000 - cut.Shape.Volume, 322.284258, delta=1e-4 * 322.284258)  # Onshape (LE9 Q9c)
        self.assertTrue(cut.Shape.isValid())
        self.assertEqual(len(cut.Shape.Faces), 11)

    def testZeroMagnitudeIsNone(self):
        """LE3: magnitude 0 is exactly the plain loft, names included."""
        loft = self.loft(square(20), [models.circle(0, 0, 5)])
        plain = (loft.Shape.Volume, loft.Shape.Area, TestLoftOnshapeConditions.places(loft.Shape))
        loft.StartMagnitude = 0.0
        loft.StartCondition = "Normal to profile"
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        self.assertAlmostEqual(loft.Shape.Volume, plain[0], delta=1e-9)
        self.assertAlmostEqual(loft.Shape.Area, plain[1], delta=1e-9)
        self.assertEqual(TestLoftOnshapeConditions.places(loft.Shape), plain[2])

    def testZeroMagnitudesBetweenPerpendicularProfilesAreNone(self):
        """LE8's check: square 20 on Top to square 10 on the plane x = 30 with N 0 at both ends is the plain loft."""
        profile = models.sketch(self.doc, "Bottom", square(20), self.body)
        side = App.Placement(V(30, 0, 15), App.Rotation(V(0, 1, 0), 90))  # sketch normal -> +x
        section = models.sketch(self.doc, "Side", square(10), self.body, placement=side)
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = profile
        loft.Sections = [section]
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        plain = (loft.Shape.Volume, loft.Shape.Area, len(loft.Shape.Faces))
        loft.StartCondition = loft.EndCondition = "Normal to profile"
        loft.StartMagnitude = loft.EndMagnitude = 0.0
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        self.assertEqual((loft.Shape.Volume, loft.Shape.Area, len(loft.Shape.Faces)), plain)

    def testNegativeMagnitudeOnANarrowingLoftStops(self):
        """LE3: m -1 on square 20 -> square 10 is LOFT_INVALID: the side dips through the bottom face."""
        loft = self.loft(square(20), square(10), StartCondition="Normal to profile", StartMagnitude=-1.0)
        self.assertStops(loft, "crosses", "LOFT_INVALID")
        # a small negative magnitude dips only near the profile (until v ~ 2 |k| / 3 h): still a crossing
        loft.StartMagnitude = -0.01
        self.doc.recompute()
        self.assertStops(loft, "crosses", "LOFT_INVALID")

    def testNegativeMagnitudeOnAWideningLoftBuilds(self):
        """The fork's rule (Onshape's result for this shape is not known): square 10 -> square 20 with m -1 bulges
        below the bottom plane outside its face, a valid solid, so it builds; V is the closed form in k < 0."""
        loft = self.loft(square(10), square(20), StartCondition="Normal to profile", StartMagnitude=-1.0)
        self.assertTrue(loft.isValid(), loft.getStatusString())
        k = self.k(loft.Shape, V(0, 0, 1))
        self.assertLess(k, 0)
        self.assertTrue(loft.Shape.isValid())
        self.assertAlmostEqual(loft.Shape.Volume, squareVolume(5, 10, H, k0=k), delta=1e-6 * 8000)

    def tiltedLoft(self, **properties):
        """Square 20 on z = 0 to square 10 centred (0, 0, 30) on a plane turned 20 degrees about x (LE4)."""
        profile = models.sketch(self.doc, "Bottom", square(20), self.body)
        tilted = App.Placement(V(0, 0, H), App.Rotation(V(1, 0, 0), 20))
        section = models.sketch(self.doc, "Top", square(10), self.body, placement=tilted)
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = profile
        loft.Sections = [section]
        for name, value in properties.items():
            setattr(loft, name, value)
        self.doc.recompute()
        return loft

    def testTiltedEndMatchesOnshape(self):
        """LE4: each end gets its own tangent length (0.9 times the rail's reach along that end's normal plus 0.1
        times its length): Onshape's V and A for start, end and both (its own surface is a fit, about 2e-5)."""
        for properties, volume, area in [
            ({"StartCondition": "Normal to profile"}, 8117.689839, 2467.162109),
            ({"EndCondition": "Normal to profile"}, 6082.240752, 2207.998341),
            ({"StartCondition": "Normal to profile", "EndCondition": "Normal to profile"}, 7193.441817, 2348.021243),
        ]:
            loft = self.tiltedLoft(**properties)
            self.assertTrue(loft.isValid(), loft.getStatusString())
            self.assertEqual(len(loft.Shape.Faces), 6)
            self.assertAlmostEqual(loft.Shape.Volume, volume, delta=1e-4 * volume)
            self.assertAlmostEqual(loft.Shape.Area, area, delta=1e-5 * area)
            self.body = models.body(self.doc)  # the next case in a body of its own

    def testOnshapeSquaresAndCircles(self):
        """LE2 and LE9: Onshape's V and A (its surfaces are fits: about 5e-5 on short lofts and circles)."""
        for bottom, top, height, volume, area in [
            (square(20), square(10), 30, 8210.440033, 2478.711034),
            (square(20), square(10), 10, 2744.895049, 1230.105156),
            (square(20), square(4), 30, 6621.738887, 2151.989674),
            ([models.circle(0, 0, 10)], [models.circle(0, 0, 5)], 30, 6446.964332, 1946.606814),
            ([models.circle(0, 0, 10)], [models.circle(0, 0, 5)], 3, 653.515612, 685.526108),
            ([models.circle(0, 0, 10)], [models.circle(0, 0, 2.5)], 6, 1089.594130, 752.259803),
        ]:
            loft = self.loft(bottom, top, height, StartCondition="Normal to profile")
            self.assertTrue(loft.isValid(), loft.getStatusString())
            self.assertAlmostEqual(loft.Shape.Volume, volume, delta=1e-4 * volume)
            self.assertAlmostEqual(loft.Shape.Area, area, delta=2e-5 * area)
            self.body = models.body(self.doc)  # the next case in a body of its own

    def testOffsetRectanglesTakeEachCornersLength(self):
        """LE9 (Q9c): rectangle 12 x 6 on y = 0 to 6 x 4 centred (1.5, 7.5) on y = 8, end N: each face's tangent length
        runs from one corner rail's value to the other's (Onshape, on one face: 8.027646 .. 8.130057), V and A as Onshape's."""
        turn = App.Rotation(V(1, 0, 0), 90)  # sketch (x, y) -> (x, 0, y)
        front = models.sketch(self.doc, "Front", models.rectangle(-6, 4, 6, 10), self.body,
                              placement=App.Placement(V(0, 0, 0), turn))
        back = models.sketch(self.doc, "Back", models.rectangle(-1.5, 5.5, 4.5, 9.5), self.body,
                             placement=App.Placement(V(0, 8, 0), turn))
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = front
        loft.Sections = [back]
        loft.EndCondition = "Normal to profile"
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        self.assertAlmostEqual(loft.Shape.Volume, 322.114317, delta=1e-4 * 322.114317)
        self.assertAlmostEqual(loft.Shape.Area, 313.398104, delta=1e-5 * 313.398104)
        n = V(0, 1, 0)
        rule = lambda p, q: 0.9 * (q - p).dot(n) + 0.1 * (q - p).Length
        seen = []
        for face in sides(loft.Shape):
            poles = face.Surface.getPoles()
            for row in (poles[0], poles[-1]):
                self.assertAlmostEqual(3 * (row[3] - row[2]).dot(n), rule(row[0], row[3]), delta=1e-9)
                seen.append(rule(row[0], row[3]))
        self.assertAlmostEqual(max(seen), 0.9 * 8 + 0.1 * math.sqrt(64 + 22.5), delta=1e-9)
        # the corners' in-plane offsets squared are 22.5, 4.5, 2.5, 20.5; Onshape read 8.027646 .. 8.130057 on the
        # face whose corners are 22.5 and 4.5
        self.assertAlmostEqual(min(seen), 0.9 * 8 + 0.1 * math.sqrt(64 + 2.5), delta=1e-9)

    def testThreeProfilesStop(self):
        sketches = [
            models.sketch(self.doc, "Bottom", [models.circle(0, 0, 5)], self.body),
            models.sketch(self.doc, "Middle", square(8), self.body, z=15),
            models.sketch(self.doc, "Top", [models.circle(0, 0, 3)], self.body, z=30),
        ]
        loft = self.body.newObject("PartDesign::AdditiveLoft", "Loft")
        loft.Profile = sketches[0]
        loft.Sections = sketches[1:]
        loft.StartCondition = "Normal to profile"
        self.doc.recompute()
        self.assertStops(loft, "normal to profile", "two profiles")

    def testNamesKeptWithBothConditions(self):
        loft = self.loft(square(20), [models.circle(0, 0, 5)])
        plain = TestLoftOnshapeConditions.places(loft.Shape)
        loft.StartCondition = loft.EndCondition = "Normal to profile"
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        after = TestLoftOnshapeConditions.places(loft.Shape)
        for mapped, place in plain.items():
            self.assertEqual(after.get(mapped), place, mapped)


class TestLoftTangentRule(LoftCase):
    """ops#855 (R3): a Normal-to-profile loft from a fork-1.0.0 file keeps fork-1.0.0's tangent rule
    (k = 30.138 / 30 of the distance), a new loft takes Onshape's per-rail rule (fork PR 468).
    Squares of half-widths 20 and 5, 10 apart, both ends Normal to profile at magnitude 1: every row is
    the cubic X(s) = 20 (B0 + B1) + 5 (B2 + B3), z(s) = k/3 B1 + (10 - k/3) B2 + 10 B3, so the volume is
    the integral of (2 X)^2 dz, with k uniform under both rules (by symmetry every corner rail has the
    same k). fork-1.0.0's own package gives 7344.4342857 for this loft."""

    @staticmethod
    def volume(k, kEnd=None):
        """k at the start, kEnd (default k) at the end: z(s) = k/3 B1 + (10 - kEnd/3) B2 + 10 B3."""
        kEnd = k if kEnd is None else kEnd
        n = 2000
        total = 0.0
        for i in range(n + 1):
            s = i / n
            t = 1 - s
            x = 20 * (t**3 + 3 * s * t * t) + 5 * (3 * s * s * t + s**3)
            dz = t * t * k + 6 * s * t * (10 - k / 3 - kEnd / 3) + s * s * kEnd
            total += (1 if i in (0, n) else (4 if i % 2 else 2)) * 4 * x * x * dz
        return total / (3 * n)

    LEGACY = 10 * 30.138 / 30
    ONSHAPE = 0.9 * 10 + 0.1 * math.sqrt(2 * 15**2 + 10**2)

    def conditioned(self):
        return self.loft(
            square(40),
            square(10),
            height=10,
            StartCondition="Normal to profile",
            EndCondition="Normal to profile",
        )

    def reopen(self, strip):
        """Saves the document, optionally without the loft's TangentRule (as fork-1.0.0 wrote it), and
        reopens it with every object recomputed."""
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "loft.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        if strip:
            stripped = os.path.join(folder, "old.FCStd")
            with zipfile.ZipFile(path) as src, zipfile.ZipFile(stripped, "w", zipfile.ZIP_DEFLATED) as dst:
                for item in src.infolist():
                    data = src.read(item.filename)
                    if item.filename == "Document.xml":
                        xml, count = re.subn(
                            r'<Property name="TangentRule"[^>]*>.*?</Property>\s*',
                            "",
                            data.decode("utf-8"),
                            flags=re.S,
                        )
                        self.assertEqual(count, 1)
                        data = xml.encode("utf-8")
                    dst.writestr(item, data)
            path = stripped
        self.doc = App.openDocument(path)
        loft = self.doc.getObject("Loft")
        for obj in self.doc.Objects:
            obj.touch()
        self.doc.recompute()
        return loft

    def testNewLoftTakesOnshapesRule(self):
        loft = self.conditioned()
        self.assertEqual(loft.TangentRule, "Onshape")
        self.assertIn("Hidden", loft.getTypeOfProperty("TangentRule"))
        self.assertLoft(loft, self.volume(self.ONSHAPE), loft.Shape.Area, 6, delta=1e-4)
        self.assertGreater(abs(self.volume(self.ONSHAPE) - self.volume(self.LEGACY)), 40)

    def testLegacyRuleIsForkOneZeroZeros(self):
        loft = self.conditioned()
        loft.TangentRule = "Legacy"
        self.doc.recompute()
        self.assertLoft(loft, self.volume(self.LEGACY), loft.Shape.Area, 6, delta=1e-4)
        self.assertAlmostEqual(loft.Shape.Volume, 7344.4342857, delta=1e-4)

    def testFileWithoutTheRuleKeepsForkOneZeroZerosShape(self):
        loft = self.conditioned()
        loft.TangentRule = "Legacy"  # the shape fork-1.0.0 saved
        self.doc.recompute()
        loft = self.reopen(strip=True)
        self.assertEqual(loft.TangentRule, "Legacy")
        self.assertLoft(loft, self.volume(self.LEGACY), loft.Shape.Area, 6, delta=1e-4)
        # saved again by this build, it keeps the rule; a user's choice of Onshape's rule is kept too
        loft = self.reopen(strip=False)
        self.assertEqual(loft.TangentRule, "Legacy")
        loft.TangentRule = "Onshape"
        self.doc.recompute()
        loft = self.reopen(strip=False)
        self.assertEqual(loft.TangentRule, "Onshape")
        self.assertLoft(loft, self.volume(self.ONSHAPE), loft.Shape.Area, 6, delta=1e-4)

    def testNewLoftSavedKeepsOnshapesRule(self):
        self.conditioned()
        loft = self.reopen(strip=False)
        self.assertEqual(loft.TangentRule, "Onshape")
        self.assertLoft(loft, self.volume(self.ONSHAPE), loft.Shape.Area, 6, delta=1e-4)

    def testLegacyMagnitudeZeroIsAZeroTangent(self):
        """fork-1.0.0 built a magnitude of 0 as a tangent of length 0: with 0 at the start and 1 at the
        end, the rows' start poles coincide (k 0 there), 5665.317 by the integral (fork-1.0.0's package
        gives the same). Onshape's rule takes 0 as no start condition: an end-only loft, another shape."""
        loft = self.conditioned()
        loft.TangentRule = "Legacy"
        loft.StartMagnitude = 0.0
        self.doc.recompute()
        self.assertLoft(loft, self.volume(0.0, self.LEGACY), loft.Shape.Area, 6, delta=1e-4)
        self.assertAlmostEqual(loft.Shape.Volume, 5665.3171429, delta=1e-4)
        loft.TangentRule = "Onshape"
        self.doc.recompute()
        self.assertTrue(loft.isValid(), loft.getStatusString())
        self.assertGreater(abs(loft.Shape.Volume - 5665.3171429), 100)


if __name__ == "__main__":
    unittest.main()
