# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1167, notes/uptonext-onshape-rule-1167.md)

"""A Body feature's "Up to next" by Onshape's rule: the tool of one region of the profile is its
sweep ahead up to the first boundary of the part that closes the whole region, with everything
that lies before that boundary. Before ops#1167 a Body feature went up to the one face on the line
through the profile's centre, as a blind prism to its plane when that plane is parallel to the
profile, whatever the face covered: stepped, divided and passed-through cases were silently wrong.

Designed geometry: each model is built by its test from boxes and cylinders (a BaseFeature), the
profile is a sketch placed by the test, and every expected volume is closed-form (the note's
section 6; "today" in a docstring is what the fork built before the change).
"""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
NO_INTERSECTION = "Selected tools and targets do not intersect"


def box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def union(*shapes):
    result = shapes[0]
    for shape in shapes[1:]:
        result = result.fuse(shape)
    return result.removeSplitter()


class TestUpToNextRule(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TestUpToNextRule")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # -- building blocks --------------------------------------------------------------------------

    def body(self, shape):
        base = self.doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        self.doc.recompute()
        self.assertAlmostEqual(body.Shape.Volume, shape.Volume, places=6)
        return body

    def sketch(self, body, origin, normal, loops=(), circles=()):
        """A sketch on the plane through `origin` with `normal`; `loops` are lists of global
        points (closed polygons), `circles` (centre, radius) pairs, all in global coordinates."""
        placement = App.Placement(origin, App.Rotation(V(0, 0, 1), normal))
        inverse = placement.inverse()
        sk = body.newObject("Sketcher::SketchObject", "Profile")
        sk.MapMode = "Deactivated"
        sk.Placement = placement
        for loop in loops:
            local = [inverse.multVec(p) for p in loop]
            for a, b in zip(local, local[1:] + local[:1]):
                sk.addGeometry(Part.LineSegment(V(a.x, a.y, 0), V(b.x, b.y, 0)))
        for centre, radius in circles:
            c = inverse.multVec(centre)
            sk.addGeometry(Part.Circle(V(c.x, c.y, 0), V(0, 0, 1), radius))
        return sk

    def rect(self, body, plane, axis, u0, u1, v0, v1, normal):
        """A rectangle on the plane `axis` = `plane` (axis "x", "y" or "z") over the other two
        coordinates in order (y, z for x; x, z for y; x, y for z)."""
        def point(u, v):
            return {"x": V(plane, u, v), "y": V(u, plane, v), "z": V(u, v, plane)}[axis]
        loop = [point(u0, v0), point(u1, v0), point(u1, v1), point(u0, v1)]
        return self.sketch(body, point(u0, v0), normal, loops=[loop])

    def feature(self, body, kind, profile, along, offset=0.0):
        """A Pad or Pocket up to next of `profile`, going `along` (a vector)."""
        f = body.newObject("PartDesign::" + kind, kind)
        f.Profile = profile
        f.Type = "UpToFirst"
        self.direct(f, kind, profile, along)
        if offset:
            f.Offset = offset
        self.doc.recompute()
        return f

    @staticmethod
    def direct(f, kind, profile, along):
        """Makes `f` go `along`: a Pad goes along its profile's normal, a Pocket against it."""
        normal = profile.Placement.Rotation.multVec(V(0, 0, 1))
        goesWithNormal = normal.dot(along) > 0
        f.Reversed = goesWithNormal if kind == "Pocket" else not goesWithNormal

    def assertBuilt(self, f, volume, note=False, places=6):
        self.assertTrue(f.isValid(), f.getStatusString())
        self.assertAlmostEqual(f.Shape.Volume, volume, places=places)
        status = f.getStatusString() or ""
        warning = self.doc.getWarningDescription(f) if hasattr(self.doc, "getWarningDescription") else ""
        noted = NO_INTERSECTION in status or NO_INTERSECTION in (warning or "")
        self.assertEqual(noted, note, "note expected: %s; status %r" % (note, status))

    def assertFails(self, f, text):
        self.assertFalse(f.isValid())
        self.assertIn(text, f.getStatusString())

    # -- T1 the comb ------------------------------------------------------------------------------

    def comb(self, fins, lengthTo):
        block = box(0, 0, 0, 60, 40, 10).cut(box(0, 15, 5, 50, 25, 10))
        return union(block, *[box(30, y0, 5, lengthTo, y1, 10) for y0, y1 in fins])

    def testCombFinsBeforeTheEndWallAreRemoved(self):
        """T1: three free-standing fins in a channel before its end wall; a Pocket up to next along
        the channel removes them (today: a blind prism to the middle fin's end, nothing removed)."""
        body = self.body(self.comb([(17, 18), (19.5, 20.5), (22, 23)], 40))
        self.assertAlmostEqual(body.Shape.Volume, 21650)
        sk = self.rect(body, 5, "x", 15, 25, 5, 10, V(-1, 0, 0))
        f = self.feature(body, "Pocket", sk, V(1, 0, 0))
        self.assertBuilt(f, 21500)

    def testCombFinsJoinedToTheEndWallStay(self):
        """T1 control a: the fins reach the end wall, which closes the region with them: nothing
        removed, the note (today the same)."""
        body = self.body(self.comb([(17, 18), (19.5, 20.5), (22, 23)], 50))
        sk = self.rect(body, 5, "x", 15, 25, 5, 10, V(-1, 0, 0))
        f = self.feature(body, "Pocket", sk, V(1, 0, 0))
        self.assertBuilt(f, 21800, note=True)

    def testCombOuterFinsJoinedToTheWallStayWhereTheCentreMissesThem(self):
        """T1 control b: only the two outer fins, joined to the wall; the centre line misses them
        (today: the prism runs to the wall and cuts both, -200)."""
        body = self.body(self.comb([(17, 18), (22, 23)], 50))
        sk = self.rect(body, 5, "x", 15, 25, 5, 10, V(-1, 0, 0))
        f = self.feature(body, "Pocket", sk, V(1, 0, 0))
        self.assertBuilt(f, 21700, note=True)

    # -- T2 the pattern ---------------------------------------------------------------------------

    def patternModel(self, bars):
        body = self.body(box(-30, -30, 0, 30, 30, 10).cut(box(-20, -20, 4, 20, 20, 10)))
        a = body.newObject("PartDesign::Pocket", "SeedA")
        seed = self.rect(body, 20, "x", -3, 3, 4, 10, V(-1, 0, 0))
        a.Profile = seed
        a.Length = 6
        self.direct(a, "Pocket", seed, V(1, 0, 0))
        self.doc.recompute()
        self.assertAlmostEqual(a.Shape.Volume, 26400 - 216)
        b = self.feature(body, "Pocket", self.rect(body, 15, "x", -3, 3, 4, 10, V(1, 0, 0)), V(-1, 0, 0))
        if bars:
            top = 8 if bars == "gap" else 10
            pad = body.newObject("PartDesign::Pad", "Bars")
            pad.Profile = self.sketch(
                body,
                V(21, -3, 4),
                V(0, 0, 1),
                loops=[
                    [V(21, -3, 4), V(22, -3, 4), V(22, 3, 4), V(21, 3, 4)],
                    [V(23, -3, 4), V(24, -3, 4), V(24, 3, 4), V(23, 3, 4)],
                ],
            )
            pad.Length = top - 4
            self.doc.recompute()
        pp = body.newObject("PartDesign::PolarPattern", "Pattern")
        pp.Originals = [a, b]
        pp.Axis = (body.Origin.OriginFeatures[2], [""])
        pp.Angle = 360
        pp.Occurrences = 4
        pp.Reapply = True
        body.Tip = pp
        self.doc.recompute()
        return body, pp

    def testPatternInstanceRunsPastBarsToTheSlotEnd(self):
        """T2: at the 180 degree instance the up-to-next seed runs over two bars that leave a gap
        above them, to the slot's end wall, and removes them (today: stops at the first bar)."""
        body, pp = self.patternModel("gap")
        self.assertTrue(pp.isValid(), pp.getStatusString())
        self.assertAlmostEqual(pp.Shape.Volume, 25536, places=5)

    def testPatternWithoutBars(self):
        """T2 control a: no bars, 25536 after the pattern."""
        body, pp = self.patternModel(None)
        self.assertTrue(pp.isValid(), pp.getStatusString())
        self.assertAlmostEqual(pp.Shape.Volume, 25536, places=5)

    def testPatternFullHeightBarsCloseTheRegion(self):
        """T2 control b: full-height bars close the region at the instance: nothing removed there,
        25608 (old and new agree)."""
        body, pp = self.patternModel("full")
        self.assertTrue(pp.isValid(), pp.getStatusString())
        self.assertAlmostEqual(pp.Shape.Volume, 25608, places=5)

    # -- T3 divided from inside -------------------------------------------------------------------

    def stepped(self):
        return union(box(0, 0, 0, 10, 20, 10), box(10, 0, 0, 20, 20, 6))

    def testDividedFromInsideCutsEachPartToItsTop(self):
        """T3 (RB29): from the bottom face upward each part of the rectangle is cut to where its
        material ends: -980 (today: blind to z 6, -780)."""
        body = self.body(self.stepped())
        sk = self.rect(body, 0, "z", 5, 18, 5, 15, V(0, 0, -1))
        f = self.feature(body, "Pocket", sk, V(0, 0, 1))
        self.assertBuilt(f, 3200 - 980)

    def testDividedFromAStartInsideTheMaterial(self):
        """T3: the same from a plane at z 3: -590 (today -390)."""
        body = self.body(self.stepped())
        sk = self.rect(body, 3, "z", 5, 18, 5, 15, V(0, 0, -1))
        f = self.feature(body, "Pocket", sk, V(0, 0, 1))
        self.assertBuilt(f, 3200 - 590)

    # -- T4 from outside --------------------------------------------------------------------------

    def step(self):
        return union(box(0, 0, 0, 40, 10, 10), box(20, 0, 10, 40, 10, 15))

    def testFromOutsideOntoAStepPocketRemovesNothing(self):
        """T4 (H2, H2b): from air onto a stepped top a Pocket removes nothing, with the note
        (today, off the step's edge: blind to z 10, -300)."""
        body = self.body(self.step())
        f = self.feature(body, "Pocket", self.rect(body, 30, "z", 5, 30, 2, 8, V(0, 0, 1)), V(0, 0, -1))
        self.assertBuilt(f, 5000, note=True)

    def testFromOutsideOntoAStepPadFillsTheSteppedGap(self):
        """T4: the Pad adds the stepped gap, x 5..30: 7700 (today: blind to z 10, 8000 less the
        block's 300)."""
        body = self.body(self.step())
        f = self.feature(body, "Pad", self.rect(body, 30, "z", 5, 30, 2, 8, V(0, 0, -1)), V(0, 0, -1))
        self.assertBuilt(f, 7700)

    def testFromOutsideOntoAStepPadOverTheEdge(self):
        """T4: Onshape's rectangle x 5..35, its centre over the step's edge: Pad 8150."""
        body = self.body(self.step())
        f = self.feature(body, "Pad", self.rect(body, 30, "z", 5, 35, 2, 8, V(0, 0, -1)), V(0, 0, -1))
        self.assertBuilt(f, 8150)

    # -- T5 part of the profile over nothing ------------------------------------------------------

    def testPartOverNothingFromAboveFails(self):
        """T5: from z 20 downward, part of the rectangle lies over nothing: the feature fails
        (Onshape's EXTRUDE_UPTO_NEXT_NO_DIVISION; today: blind to z 6)."""
        body = self.body(self.stepped())
        f = self.feature(body, "Pocket", self.rect(body, 20, "z", 5, 30, 5, 15, V(0, 0, 1)), V(0, 0, -1))
        self.assertFails(f, "meets nothing ahead")

    def testPartOverNothingWithAStartPartlyInMaterialStaysAsToday(self):
        """T5 from z 0: the start is partly in material and partly in air, which the rule refuses
        as unverified: today's result stands (blind to z 6, -900). Named in the PR."""
        body = self.body(self.stepped())
        f = self.feature(body, "Pocket", self.rect(body, 0, "z", 5, 30, 5, 15, V(0, 0, -1)), V(0, 0, 1))
        self.assertBuilt(f, 3200 - 900)

    # -- T6 nothing else moves --------------------------------------------------------------------

    def testShelfBeforeTheFloorGoesWithTheTool(self):
        """T6a: the plate's top closes the region and the shelf before it goes with the tool:
        -150, today's shape kept."""
        body = self.body(union(box(0, 0, 0, 40, 20, 5), box(0, 0, 5, 5, 20, 20), box(5, 0, 12, 15, 20, 15)))
        self.assertAlmostEqual(body.Shape.Volume, 6100)
        f = self.feature(body, "Pocket", self.rect(body, 25, "z", 10, 30, 5, 15, V(0, 0, 1)), V(0, 0, -1))
        self.assertBuilt(f, 6100 - 150)

    def testAPlainPocketThroughABlockKeepsItsNames(self):
        """T6: the usual case, a sketch on the top face, up to the bottom: today's tool and names."""
        body = self.body(box(0, 0, 0, 20, 20, 10))
        f = self.feature(body, "Pocket", self.rect(body, 10, "z", 5, 15, 5, 15, V(0, 0, 1)), V(0, 0, -1))
        self.assertBuilt(f, 4000 - 1000)
        self.assertEqual(len(f.Shape.Faces), 10)

    # -- T7 the centre must not matter, from inside -----------------------------------------------

    def notched(self):
        return box(0, 0, 0, 20, 20, 10).cut(box(0, 0, 3, 8, 20, 6))

    def testCentreBesideTheNotch(self):
        """T7: the centre beside the notch: through to the bottom, -910 (today the same)."""
        body = self.body(self.notched())
        f = self.feature(body, "Pocket", self.rect(body, 10, "z", 5, 15, 5, 15, V(0, 0, 1)), V(0, 0, -1))
        self.assertBuilt(f, 3520 - 910)

    def testCentreOverTheNotch(self):
        """T7: the centre over the notch: -820 (today: blind to the notch's ceiling, -400; a
        per-point rule: -640). The corner is unverified on Onshape (section 7)."""
        body = self.body(self.notched())
        f = self.feature(body, "Pocket", self.rect(body, 10, "z", 2, 12, 5, 15, V(0, 0, 1)), V(0, 0, -1))
        self.assertBuilt(f, 3520 - 820)

    # -- T8 across the routes ---------------------------------------------------------------------

    def testFilletAcrossTheRoutes(self):
        """T8: a pocket with one closing face (today's tool) and a Fillet on one of its vertical
        edges; the rectangle widened so that the rule's tool is taken. The pocket builds both
        times; whether the Fillet keeps its edge is reported (section 4's hazard)."""
        body = self.body(self.stepped())
        sk = self.rect(body, 0, "z", 12, 18, 5, 15, V(0, 0, -1))
        f = self.feature(body, "Pocket", sk, V(0, 0, 1))
        self.assertBuilt(f, 3200 - 360)
        edges = [
            "Edge%d" % (i + 1)
            for i, e in enumerate(f.Shape.Edges)
            if e.Vertexes[0].Point.distanceToPoint(V(18, 15, 0)) < 1e-7
            and e.Vertexes[-1].Point.distanceToPoint(V(18, 15, 6)) < 1e-7
            or e.Vertexes[-1].Point.distanceToPoint(V(18, 15, 0)) < 1e-7
            and e.Vertexes[0].Point.distanceToPoint(V(18, 15, 6)) < 1e-7
        ]
        self.assertEqual(len(edges), 1)
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (f, edges)
        fillet.Radius = 1
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        sk.delGeometries(list(range(sk.GeometryCount)))
        for a, b in [((5, 5), (18, 5)), ((18, 5), (18, 15)), ((18, 15), (5, 15)), ((5, 15), (5, 5))]:
            pa = sk.Placement.inverse().multVec(V(a[0], a[1], 0))
            pb = sk.Placement.inverse().multVec(V(b[0], b[1], 0))
            sk.addGeometry(Part.LineSegment(V(pa.x, pa.y, 0), V(pb.x, pb.y, 0)))
        self.doc.recompute()
        self.assertBuilt(f, 3200 - 980)
        App.Console.PrintLog(
            "TestUpToNextRule T8: the Fillet after the widening: valid %s, %s\n"
            % (fillet.isValid(), fillet.getStatusString())
        )

    # -- T9 three steps of equal volume -----------------------------------------------------------

    def threeSteps(self):
        return union(box(0, 0, 0, 10, 10, 4), box(10, 0, 0, 20, 10, 6), box(20, 0, 0, 30, 10, 8))

    def testThreeStepsPocketFromOutside(self):
        """T9: today's blind prism has the rule's volume (2016) but not its shape: a Pocket from
        air removes nothing, with the note (today: 84 cut from the high step)."""
        body = self.body(self.threeSteps())
        f = self.feature(body, "Pocket", self.rect(body, 20, "z", 3, 27, 2, 8, V(0, 0, 1)), V(0, 0, -1))
        self.assertBuilt(f, 1800, note=True)

    def testThreeStepsPadFromOutside(self):
        """T9: the Pad adds 2016 (today 1932, a 7 x 6 x 2 gap left)."""
        body = self.body(self.threeSteps())
        f = self.feature(body, "Pad", self.rect(body, 20, "z", 3, 27, 2, 8, V(0, 0, -1)), V(0, 0, -1))
        self.assertBuilt(f, 3816)

    def testThreeStepsPocketFromInside(self):
        """T9 from the bottom upward: -864 (today: blind to z 6, -780)."""
        body = self.body(self.threeSteps())
        f = self.feature(body, "Pocket", self.rect(body, 0, "z", 3, 27, 2, 8, V(0, 0, -1)), V(0, 0, 1))
        self.assertBuilt(f, 1800 - 864)

    # -- T10 two regions --------------------------------------------------------------------------

    def landAndPit(self):
        return union(box(0, 0, 0, 40, 20, 5), box(2, 0, 5, 12, 20, 7)).cut(box(28, 0, 3, 38, 20, 5))

    def twoCircles(self, body, normal):
        return self.sketch(body, V(20, 10, 20), normal, circles=[(V(7, 10, 20), 3), (V(33, 10, 20), 3)])

    def testTwoRegionsPocket(self):
        """T10: two regions whose differences from today's cancel in volume: a Pocket from air
        removes nothing (today: 18 pi from the land)."""
        body = self.body(self.landAndPit())
        self.assertAlmostEqual(body.Shape.Volume, 4000)
        f = self.feature(body, "Pocket", self.twoCircles(body, V(0, 0, 1)), V(0, 0, -1))
        self.assertBuilt(f, 4000, note=True)

    def testTwoRegionsPad(self):
        """T10: the Pad adds 270 pi (today 252 pi)."""
        body = self.body(self.landAndPit())
        f = self.feature(body, "Pad", self.twoCircles(body, V(0, 0, -1)), V(0, 0, -1))
        self.assertBuilt(f, 4000 + 270 * math.pi, places=4)

    # -- T12 a through-hole under the region ------------------------------------------------------

    def holed(self, x, y):
        return box(0, 0, 0, 40, 40, 5).cut(Part.makeCylinder(3, 5, V(x, y, 0)))

    def testThroughHoleUnderTheRegionFails(self):
        """T12: the gap runs through the hole to the far end: the feature fails (today: blind to
        z 5, +9000). An extrapolation of RB29 (section 7)."""
        body = self.body(self.holed(30, 20))
        f = self.feature(body, "Pad", self.rect(body, 20, "z", 5, 35, 10, 30, V(0, 0, -1)), V(0, 0, -1))
        self.assertFails(f, "meets nothing ahead")

    def testHoleBesideTheRegionKeepsToday(self):
        """T12 control: the hole outside the rectangle: today's +9000."""
        body = self.body(self.holed(37, 37))
        f = self.feature(body, "Pad", self.rect(body, 20, "z", 5, 35, 10, 30, V(0, 0, -1)), V(0, 0, -1))
        self.assertBuilt(f, 8000 - 45 * math.pi + 9000, places=4)

    # -- T13 a sliver past a side -----------------------------------------------------------------

    def testSliverPastASideKeepsToday(self):
        """T13: the profile 1e-5 past the base's side (external geometry's noise) must not fail
        the feature. Measured: OCCT makes no piece of the sliver (it is below its tolerance), so
        the rule's stepped gap is the tool: 5000 + 2400 + 1350, to the sliver's volume."""
        body = self.body(self.step())
        f = self.feature(body, "Pad", self.rect(body, 30, "z", -1e-5, 35, 2, 8, V(0, 0, -1)), V(0, 0, -1))
        self.assertBuilt(f, 8750, places=2)

    def testOverhangPastASideFails(self):
        """T13: 1e-3 past the side is a real share: the feature fails."""
        body = self.body(self.step())
        f = self.feature(body, "Pad", self.rect(body, 30, "z", -1e-3, 35, 2, 8, V(0, 0, -1)), V(0, 0, -1))
        self.assertFails(f, "meets nothing ahead")

    # -- T14 an annulus around a pin --------------------------------------------------------------

    def testAnnulusAroundAPinGoesToTheFloor(self):
        """T14: the centre line hits the pin's top; the ring goes to the plate: +55 pi x 25
        (today: +55 pi x 15)."""
        body = self.body(union(box(0, 0, 0, 40, 40, 5), Part.makeCylinder(3, 10, V(20, 20, 5))))
        sk = self.sketch(body, V(20, 20, 30), V(0, 0, -1), circles=[(V(20, 20, 30), 8), (V(20, 20, 30), 3)])
        f = self.feature(body, "Pad", sk, V(0, 0, -1))
        self.assertBuilt(f, 8000 + 90 * math.pi + 55 * math.pi * 25, places=4)

    # -- T15 a curved next face -------------------------------------------------------------------

    def testCurvedNextFaceKeepsTodaysTool(self):
        """T15: a Pocket from air onto a half-cylinder that covers the region: today's tool is
        BRepFeat's, the rule's a boolean's, and they are the same solid: nothing removed, the
        note; the same after a second recompute."""
        drum = Part.makeCylinder(10, 40, V(0, 0, 0), V(1, 0, 0)).common(box(0, -15, 0, 40, 15, 15))
        body = self.body(union(box(0, -15, -5, 40, 15, 0), drum))
        f = self.feature(body, "Pocket", self.rect(body, 20, "z", 10, 30, -3, 3, V(0, 0, 1)), V(0, 0, -1))
        volume = body.BaseFeature.Shape.Volume
        self.assertBuilt(f, volume, note=True)
        faces = len(f.Shape.Faces)
        f.touch()
        self.doc.recompute()
        self.assertBuilt(f, volume, note=True)
        self.assertEqual(len(f.Shape.Faces), faces)

    def testCurvedNextFacePadMatchesToday(self):
        """T15 as a Pad: the gap down to the drum, the same solid as today's BRepFeat tool."""
        drum = Part.makeCylinder(10, 40, V(0, 0, 0), V(1, 0, 0)).common(box(0, -15, 0, 40, 15, 15))
        body = self.body(union(box(0, -15, -5, 40, 15, 0), drum))
        f = self.feature(body, "Pad", self.rect(body, 20, "z", 10, 30, -3, 3, V(0, 0, -1)), V(0, 0, -1))
        self.assertTrue(f.isValid(), f.getStatusString())
        # the gap: 20 x (6 x 20 - the drum's segment above z 0 over |y| <= 3)
        segment = 2 * (3 * math.sqrt(100 - 9) / 2 + 100 * math.asin(0.3) / 2)
        expected = body.BaseFeature.Shape.Volume + 20 * (6 * 20 - segment)
        self.assertAlmostEqual(f.Shape.Volume, expected, places=4)

    # -- T16 a gap that winds round the part ----------------------------------------------------

    def testGapWindingRoundThePartKeepsToday(self):
        """T16 (fx1167 4, a team studio's up-to-next Pad refused): two slabs over the square at
        z 10 and z 20, overlapping in x and joined by a wall beside it. Every line of sight from
        the square meets a slab, but the gap under the first winds round it to the far end, so
        the cut's pieces alone read "nothing ahead". The rule can't tell the tool from those
        pieces: today's route stands (blind to z 10, +1000), where fork PR 584 had failed it."""
        slabs = union(
            box(-1, -1, 10, 6, 13, 12), box(4, -1, 20, 13, 13, 22), box(-1, 11, 10, 13, 13, 22)
        )
        body = self.body(slabs)
        self.assertAlmostEqual(body.Shape.Volume, 720)
        sk = self.rect(body, 0, "z", 0, 10, 0, 10, V(0, 0, -1))
        f = self.feature(body, "Pad", sk, V(0, 0, 1))
        self.assertBuilt(f, 1720)

    # -- T17 several regions, one of them winding (ops#1191) --------------------------------------

    CANT_TELL = "in a profile of several regions its end can't be told"

    def windingAndFine(self):
        """T16's two slabs over J = [0, 10]^2 and a wall joining them, widened to x 31; a slab
        over F = [20, 30] x [0, 10] at z 15; an island over the two regions' centroid (15, 5) at
        z 25 (ops#1191 skeptic, model W+)."""
        return union(
            box(-1, -1, 10, 6, 13, 12),
            box(4, -1, 20, 13, 13, 22),
            box(-1, 11, 10, 31, 13, 27),
            box(19, -1, 15, 31, 11, 17),
            box(14, 4, 25, 16, 11, 27),
        )

    def twoSquares(self, body):
        def square(x0):
            return [V(x0, 0, 0), V(x0 + 10, 0, 0), V(x0 + 10, 10, 0), V(x0, 10, 0)]

        return self.sketch(body, V(0, 0, 0), V(0, 0, -1), loops=[square(0), square(20)])

    def testWindingRegionBesideAFineOneFailsThePad(self):
        """T17: J reads Joined (its gap winds round the first slab), F builds by the rule (+1500).
        Today the whole profile went up to the island on its centre line, blind to z 25 for both
        regions (+4560, through both slabs), with no error. Onshape: the rule fails J (its gap
        reaches the far end; unverified). The fork fails the feature, loud."""
        body = self.body(self.windingAndFine())
        self.assertAlmostEqual(body.Shape.Volume, 1788)
        f = self.feature(body, "Pad", self.twoSquares(body), V(0, 0, 1))
        self.assertFails(f, self.CANT_TELL)
        self.assertIn("region 1 of the profile", f.getStatusString())

    def testWindingRegionBesideAFineOnePocketFails(self):
        """T17 as a Pocket from air: today removed the slabs' material up to z 25 (440) with no
        error; the rule removes nothing over F; J can't be told: the feature fails."""
        body = self.body(self.windingAndFine())
        f = self.feature(body, "Pocket", self.twoSquares(body), V(0, 0, 1))
        self.assertFails(f, self.CANT_TELL)

    def testFineRegionOfT17Alone(self):
        """T17's control: F alone builds by the rule up to its slab (+1500)."""
        body = self.body(self.windingAndFine())
        f = self.feature(body, "Pad", self.rect(body, 0, "z", 20, 30, 0, 10, V(0, 0, -1)), V(0, 0, 1))
        self.assertBuilt(f, 1788 + 1500)

    def testMixedRegionBesideAFineOneFails(self):
        """T17b (ops#1191: the same feature, rerun from other values, gave a refusal other than
        Joined and was built silently the same way): T5's rectangle from z 0, partly in material
        (Mixed), beside a rectangle wholly in the 6-high block (divided from inside: cut to z 6).
        Today the whole profile went blind with no check; a single Mixed region stays as today
        (T5). Here the feature fails, loud."""
        body = self.body(self.stepped())

        def rect(x0, x1, y0, y1):
            return [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]

        sk = self.sketch(body, V(0, 0, 0), V(0, 0, -1), loops=[rect(5, 30, 5, 15), rect(12, 18, 16, 19)])
        f = self.feature(body, "Pocket", sk, V(0, 0, 1))
        self.assertFails(f, self.CANT_TELL)
        self.assertIn("starts partly inside the part", f.getStatusString())

    # -- T18 regions on a tangent: a post under an elbow (ops#1191) -------------------------------

    def postUnderElbow(self, R=5.0, H=8.0, shift=0.0, holdRegions=False):
        """A team studio's form, designed: a slab (top z 0); a disc of radius R at z H revolved by
        45 degrees down about the x-parallel line through (0, -R, H) (an elbow whose bend radius is
        R); a tube padded from the elbow's end into the slab; a short tube on the disc (H to
        H + 3); a post of radius R padded from the disc down to the slab's top. Post, elbow and
        tube all reach x = -R and x = R: the plane x = +-R touches each of them, along a line or
        a curve. `shift` moves the elbow and the tube along +x (off the plane x = -R); with
        `holdRegions` region 1 (-x) is cut from the unshifted footprint, so it stays the same region
        and only the slit between x = -R and the elbow changes (review r3 F2), and region 2 (+x)
        from the real footprint (review r4 C3). Returns the
        body, its last feature, and the two regions on z 0 beside the post under the elbow (each
        bounded by the post's circle, the line x = +-R and the tube's footprint)."""
        body = self.body(box(-60, -90, -6, 60, 30, 0))
        disc = self.sketch(body, V(shift, 0, H), V(0, 0, 1), circles=[(V(shift, 0, H), R)])
        axis = body.newObject("PartDesign::Line", "ElbowAxis")
        axis.MapMode = "Deactivated"
        axis.Placement = App.Placement(V(shift, -R, H), App.Rotation(V(0, 0, 1), V(1, 0, 0)))
        elbow = body.newObject("PartDesign::Revolution", "Elbow")
        elbow.Profile = disc
        elbow.ReferenceAxis = (axis, [""])
        elbow.Angle = 45
        self.doc.recompute()

        def endFace():
            for face in elbow.AddSubShape.Faces:
                if face.Surface.__class__.__name__ == "Plane" and abs(face.CenterOfMass.z - H) > 1e-6:
                    return face
            return None

        if endFace().CenterOfMass.z > H:
            elbow.Reversed = True
            self.doc.recompute()
        end = endFace()
        index = [
            i + 1 for i, face in enumerate(elbow.Shape.Faces) if face.isSame(end) or (
                face.Surface.__class__.__name__ == "Plane"
                and (face.CenterOfMass - end.CenterOfMass).Length < 1e-7
            )
        ][0]
        tube = body.newObject("PartDesign::Pad", "Tube")
        tube.Profile = (elbow, ["Face%d" % index])
        tube.Length = 4 * H
        self.doc.recompute()
        if tube.AddSubShape.BoundBox.ZMin > end.CenterOfMass.z - 1e-6:
            tube.Reversed = True
            self.doc.recompute()
        top = body.newObject("PartDesign::Pad", "Top")
        top.Profile = self.sketch(body, V(0, 0, H), V(0, 0, 1), circles=[(V(0, 0, H), R)])
        top.Length = 3
        self.doc.recompute()
        slabTop = [
            i + 1 for i, face in enumerate(top.Shape.Faces)
            if face.Surface.__class__.__name__ == "Plane" and abs(face.CenterOfMass.z) < 1e-9
            and face.Area > 1000
        ][0]
        post = body.newObject("PartDesign::Pad", "Post")
        post.Profile = self.sketch(body, V(0, 0, H), V(0, 0, 1), circles=[(V(0, 0, H), R)])
        post.Type = "UpToFace"
        post.UpToFace = (top, ["Face%d" % slabTop])
        self.doc.recompute()
        if not post.isValid():
            post.Reversed = True
            self.doc.recompute()
        self.assertTrue(post.isValid(), post.getStatusString())
        # the regions, from the tube's footprint on z 0
        cut = tube.AddSubShape.common(box(-100, -100, -0.5e-3, 100, 100, 0.5e-3))
        footTop = [face for face in cut.Faces if abs(face.Surface.Axis.z) > 0.99 and face.CenterOfMass.z > 0][0]
        foot = Part.Face(footTop.OuterWire.translated(V(0, 0, -footTop.CenterOfMass.z)))
        # held: region 1 (-x, the slit's side) from the unshifted footprint; region 2 (+x) from the
        # real one, so the shifted tube never overlaps its start (review r4 C3). The shifted elbow
        # crosses x = +R, and region 2 refuses on its own at slits of 2e-6 and 1e-5 (route log: "a
        # ray from the region meets no part or no tool"; loud), so at those widths the status
        # can't show that region 1 refused; the route's log for region 1 at each width is in
        # notes/uptonext-contact-inset-1310.md section 7 (its inset run refused too)
        held = foot.translated(V(-shift, 0, 0)) if holdRegions else foot
        postDisc = Part.Face(Part.Wire(Part.makeCircle(R, V(0, 0, 0), V(0, 0, 1))))
        regions = []
        for x0 in (-R, 0.7 * R):
            strip = Part.makePlane(0.3 * R, 3 * R, V(x0, -3 * R, 0)).cut(postDisc).cut(held if x0 < 0 else foot)
            regions.append([face for face in strip.Faces if face.Area > 1e-6 and face.BoundBox.YMax > -1e-6][0])
        return body, post, regions

    def regionSketch(self, body, faces):
        """A sketch on z 0 (normal +z) of the faces' edges: lines, arcs of circles and of ellipses."""
        sk = body.newObject("Sketcher::SketchObject", "Regions")
        sk.MapMode = "Deactivated"
        for face in faces:
            for edge in face.Edges:
                curve = edge.Curve
                if isinstance(curve, Part.Line):
                    sk.addGeometry(Part.LineSegment(edge.Vertexes[0].Point, edge.Vertexes[-1].Point))
                elif isinstance(curve, Part.Circle):
                    sk.addGeometry(Part.ArcOfCircle(curve, edge.FirstParameter, edge.LastParameter))
                elif isinstance(curve, Part.Ellipse):
                    sk.addGeometry(Part.ArcOfEllipse(curve, edge.FirstParameter, edge.LastParameter))
                else:
                    sk.addGeometry(curve.trim(edge.FirstParameter, edge.LastParameter))
        self.doc.recompute()
        return sk

    @staticmethod
    def rayGap(face, part, n=60):
        """The air under the first material above `face` (on z 0), by a midpoint rule on an n x n
        grid of vertical rays: Onshape's per-point end, integrated (independent of the region's cut)."""
        bb = face.BoundBox
        dx = bb.XLength / n
        dy = bb.YLength / n
        total = 0.0
        for i in range(n):
            for j in range(n):
                p = V(bb.XMin + (i + 0.5) * dx, bb.YMin + (j + 0.5) * dy, 0)
                if not face.isInside(p, 1e-9, True):
                    continue
                hits = Part.makeLine(p + V(0, 0, 1e-6), p + V(0, 0, 100)).common(part)
                if hits.Edges:
                    total += min(min(v.Z for v in e.Vertexes) for e in hits.Edges) * dx * dy
        return total

    def testTwoRegionsOnATangentBuild(self):
        """T18 (ops#1191, ops#1310; the form of a team studio's two-region Pad): each region's
        sweep, cut by the part, came out as one piece, the gap under the elbow joined to the air
        above it through the sweep's side wall where the plane x = +-R touches the post and the
        elbow, so each read Joined and the feature failed. Today the whole profile went blind to
        the short tube's top, through the elbow (silently wrong). Onshape's rule ends each point on
        the elbow or the tube. With each tangent side moved in by 1e-6 the cut splits; the tool is
        built from that, checked, and its wall put back on x = +-R (notes/uptonext-contact-inset-1310.md).
        Expected: each region adds its gap, the ray integral of its first-material height; the two
        are mirror images (equal)."""
        body, post, regions = self.postUnderElbow()
        part = post.Shape.copy()
        sk = self.regionSketch(body, regions)
        self.assertEqual(len(sk.Shape.Wires), 2)
        f = self.feature(body, "Pad", sk, V(0, 0, 1))
        self.assertBuiltAsT18(f, part, regions)

    def assertBuiltAsT18(self, f, part, regions, R=5.0, H=8.0, mirror=True):
        """T18's result: one solid, two gaps each the ray integral of its region, under H, the
        walls on x = +-R (for regions beside the post's sides), mirror-equal (with `mirror`)."""
        self.assertTrue(f.isValid(), f.getStatusString())
        self.assertEqual(len(f.Shape.Solids), 1)
        added = f.Shape.cut(part)
        self.assertEqual(len(added.Solids), 2)
        self.assertEqual(len(part.cut(f.Shape).Solids), 0)
        gaps = sorted(added.Solids, key=lambda s: s.CenterOfMass.x)
        for region, gap in zip(sorted(regions, key=lambda r: r.CenterOfMass.x), gaps):
            expected = self.rayGap(region, part)
            self.assertAlmostEqual(gap.Volume, expected, delta=2e-3 * expected)
            # nothing above the elbow: the gap stays under H
            self.assertLess(gap.BoundBox.ZMax, H + 1e-6)
            # the wall back on the exact plane x = +-R
            if abs(gap.CenterOfMass.x) > 0.5 * R:
                # tighter than the inset (1e-6), so a wall left inset fails (review r6 X1)
                self.assertAlmostEqual(abs(gap.BoundBox.XMin if gap.CenterOfMass.x < 0 else gap.BoundBox.XMax), R, delta=1e-7)
        if mirror:
            self.assertAlmostEqual(gaps[0].Volume, gaps[1].Volume, delta=1e-4 * gaps[1].Volume)

    def testTwoRegionsOnATangentMatchOnshape(self):
        """T18g (ops#1310 oracle RB289): the same form at R 8, H 14 built in Onshape: up to next
        with both regions adds 12.0562 per region (24.1121 in all), mirror images, the side faces
        on x = +-8 exactly."""
        body, post, regions = self.postUnderElbow(R=8.0, H=14.0)
        part = post.Shape.copy()
        f = self.feature(body, "Pad", self.regionSketch(body, regions), V(0, 0, 1))
        self.assertTrue(f.isValid(), f.getStatusString())
        # what the Pad added, by booleans: the fused body's own volume integral is off by up to
        # ~1e-2 at the tangent wall (its tolerant vertex), its geometry is not (q14)
        gaps = sorted(f.Shape.cut(part).Solids, key=lambda s: s.CenterOfMass.x)
        self.assertEqual(len(gaps), 2)
        self.assertEqual(len(part.cut(f.Shape).Solids), 0)
        # OCCT's own split of the region inset by 1e-6 (Part level, no route) gives 12.0541 to
        # 12.0548, as the route does: the 2e-3 to Onshape is the kernels', within the +-5e-3 of
        # ops#1310's go criterion
        for gap in gaps:
            self.assertAlmostEqual(gap.Volume, 12.0562, delta=5e-3)
        self.assertAlmostEqual(gaps[0].Volume, gaps[1].Volume, delta=1e-3)
        self.assertAlmostEqual(gaps[0].Volume + gaps[1].Volume, 24.1121, delta=1e-2)

    def testRegionBulgingPastTheTangentSideFails(self):
        """T18h (ops#1310 review r1 T1): region 1's tangent side on x = -5 is followed by an arc that
        bulges past that line (to x = -5.25) and comes back. The column over the bulge meets
        nothing ahead (beyond the elbow's reach), so Onshape's rule refuses (NO_DIVISION). The
        inset may only take the band along the side: here it would take the bulge, so the route
        refuses and the feature fails, loud, as before."""
        body, post, regions = self.postUnderElbow()
        p = [V(-5, 0, 0), V(-5, -2.704, 0), V(-5.25, -3, 0), V(-4.8, -3.26, 0), V(-4.6, -1.96, 0)]
        wire = Part.Wire([
            Part.LineSegment(p[0], p[1]).toShape(),
            Part.Arc(p[1], p[2], p[3]).toShape(),
            Part.LineSegment(p[3], p[4]).toShape(),
            Part.Arc(p[4], V(-4.89960, -0.99680, 0), p[0]).toShape(),
        ])
        bulging = Part.Face(wire)
        f = self.feature(body, "Pad", self.regionSketch(body, [bulging, regions[1]]), V(0, 0, 1))
        self.assertFails(f, "meets nothing ahead")

    def testTwoRegionsOnATangentSlitsAsOnshape(self):
        """T18i (ops#1310 oracle RB290-291): Onshape refuses up to next once the elbow and the tube
        stand 1e-7 off the plane x = -R (a slit its per-point rule sees through), and builds as at
        exact tangency at 5e-8. Region 1 is held (cut from the unshifted footprint), so only its
        slit changes. A slit of 2e-6, wider than the inset: the feature fails, loud (region 1's
        inset run refused too by the route's log; region 2 refuses on its own at this shift, see
        postUnderElbow, so the status can't show region 1's). 5e-8: built as T18, without the
        mirror check: only region 1 goes by the route there, and the gaps differ by ~1.2e-4
        relative. Between 1e-7 and the inset (1e-6) the fork builds closed: debt, ops#1315
        (T18j, T18k pin it)."""
        body, post, regions = self.postUnderElbow(shift=2e-6, holdRegions=True)
        f = self.feature(body, "Pad", self.regionSketch(body, regions), V(0, 0, 1))
        self.assertFalse(f.isValid(), "a slit of 2e-6 built")
        self.assertIn("part of it meets nothing ahead", f.getStatusString())
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("TestUpToNextRule")
        body, post, regions = self.postUnderElbow(shift=5e-8, holdRegions=True)
        part = post.Shape.copy()
        f = self.feature(body, "Pad", self.regionSketch(body, regions), V(0, 0, 1))
        self.assertBuiltAsT18(f, part, regions, mirror=False)

    @unittest.expectedFailure
    def testTwoRegionsOnATangentSlitInsideTheInsetFails(self):
        """T18j (ops#1315, debt): a slit of 2e-7, region 1 held. Onshape refuses (RB290-291); the
        fork builds it closed, since a slit narrower than the inset doesn't survive the inset run
        and no check tells it from contact. Expected to fail until ops#1315 is fixed."""
        body, post, regions = self.postUnderElbow(shift=2e-7, holdRegions=True)
        f = self.feature(body, "Pad", self.regionSketch(body, regions), V(0, 0, 1))
        self.assertFalse(f.isValid(), "a slit of 2e-7 built closed")

    def testTwoRegionsOnATangentSlitInsideTheInsetBuildsClosed(self):
        """T18k (ops#1315, debt; review r4 C5): today's result for T18j's slit of 2e-7, undecorated,
        so T18j can't be an expected failure for another reason: one valid solid, two gaps beside
        the post each its region's ray integral, under H, region 1's wall on x = -R: as if closed.
        It fails (as T18j turns into an unexpected success) once ops#1315 is fixed: remove both
        then."""
        R, H = 5.0, 8.0
        body, post, regions = self.postUnderElbow(R=R, H=H, shift=2e-7, holdRegions=True)
        part = post.Shape.copy()
        f = self.feature(body, "Pad", self.regionSketch(body, regions), V(0, 0, 1))
        self.assertTrue(f.isValid(), f.getStatusString())
        self.assertTrue(f.Shape.isValid())
        self.assertEqual(len(f.Shape.Solids), 1)
        # nothing beyond the part's extent (the dropped solid below is unchecked otherwise; r6 X2)
        for a, b in zip(
            (f.Shape.BoundBox.XMin, f.Shape.BoundBox.YMin, f.Shape.BoundBox.ZMin,
             f.Shape.BoundBox.XMax, f.Shape.BoundBox.YMax, f.Shape.BoundBox.ZMax),
            (part.BoundBox.XMin, part.BoundBox.YMin, part.BoundBox.ZMin,
             part.BoundBox.XMax, part.BoundBox.YMax, part.BoundBox.ZMax),
        ):
            self.assertAlmostEqual(a, b, delta=1e-6)
        # the cut by the part leaves the whole body as a third solid at this slit (the tolerant
        # vertex; ops#1315): keep the solids beside the post
        gaps = sorted((s for s in f.Shape.cut(part).Solids if s.BoundBox.XLength < 0.4 * R),
                      key=lambda s: s.CenterOfMass.x)
        self.assertEqual(len(gaps), 2)
        for region, gap in zip(sorted(regions, key=lambda r: r.CenterOfMass.x), gaps):
            expected = self.rayGap(region, part)
            self.assertAlmostEqual(gap.Volume, expected, delta=2e-3 * expected)
            self.assertLess(gap.BoundBox.ZMax, H + 1e-6)
        self.assertAlmostEqual(gaps[0].BoundBox.XMin, -R, delta=1e-7)

    def testTwoRegionsOnATangentRouteOffFails(self):
        """T18b: with the route switched off (FREECAD_CH_CONTACT_INSET=off) T18 fails as before:
        loud, never a partial or a blind result."""
        import os
        os.environ["FREECAD_CH_CONTACT_INSET"] = "off"
        try:
            body, post, regions = self.postUnderElbow()
            f = self.feature(body, "Pad", self.regionSketch(body, regions), V(0, 0, 1))
            self.assertFails(f, self.CANT_TELL)
        finally:
            del os.environ["FREECAD_CH_CONTACT_INSET"]

    def testTwoRegionsBesideAnElbowOffTheTangentFail(self):
        """T18c (ops#1310 skeptic, the slit ladder): the elbow and the tube moved 1e-5 and 1e-3 off
        the plane x = -R, the post still tangent to it. Region 1's points in the slit see past the
        elbow, so the region is no closed gap: the inset run stays joined, and the feature fails
        loud as before (never built as closed). Region 1 held (review r3 F2), so no strip beyond
        the footprint joins it. At 1e-3 the status is region 1's own Joined refusal, set only
        when the route refused it; at 1e-5 region 2 refuses first on its own (see
        postUnderElbow), and the route's log shows region 1 refused."""
        for shift in (1e-5, 1e-3):
            body, post, regions = self.postUnderElbow(shift=shift, holdRegions=True)
            f = self.feature(body, "Pad", self.regionSketch(body, regions), V(0, 0, 1))
            self.assertFalse(f.isValid(), "shift %g built: %s" % (shift, f.getStatusString()))
            # a refused inset run leaves the first refusal standing: NothingAhead, or Joined at
            # auto fuzzy (review r4 C4: the Joined text, not CANT_TELL's shared suffix)
            status = f.getStatusString()
            if shift >= 1e-3:
                self.assertIn(
                    "region 1 of the profile: the part closes it only where it touches the sweep's side",
                    status,
                )
            else:
                self.assertIn("meets nothing ahead", status)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("TestUpToNextRule")

    def testTwoRegionsOnATangentPocketUnchanged(self):
        """T18d: a Pocket from the same regions (into air: it removes nothing) is not taken by the
        route (additive only): its result is the one with the route off."""
        import os
        statuses = []
        for switch in (None, "off"):
            if switch:
                os.environ["FREECAD_CH_CONTACT_INSET"] = switch
            try:
                body, post, regions = self.postUnderElbow()
                f = self.feature(body, "Pocket", self.regionSketch(body, regions), V(0, 0, 1))
                statuses.append((f.isValid(), f.getStatusString(), round(f.Shape.Volume, 6) if f.isValid() else None))
            finally:
                os.environ.pop("FREECAD_CH_CONTACT_INSET", None)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("TestUpToNextRule")
        self.assertEqual(statuses[0], statuses[1])

    def testOneRegionOnATangentUnchanged(self):
        """T18e: one region alone is not taken by the route (several regions only): its result is
        the one with the route off."""
        import os
        statuses = []
        for switch in (None, "off"):
            if switch:
                os.environ["FREECAD_CH_CONTACT_INSET"] = switch
            try:
                body, post, regions = self.postUnderElbow()
                f = self.feature(body, "Pad", self.regionSketch(body, regions[:1]), V(0, 0, 1))
                statuses.append((f.isValid(), f.getStatusString(), round(f.Shape.Volume, 6) if f.isValid() else None))
            finally:
                os.environ.pop("FREECAD_CH_CONTACT_INSET", None)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("TestUpToNextRule")
        self.assertEqual(statuses[0], statuses[1])

    def testTwoRegionsOnATangentNamesStable(self):
        """T18f: the built faces keep their names over a recompute."""
        body, post, regions = self.postUnderElbow()
        f = self.feature(body, "Pad", self.regionSketch(body, regions), V(0, 0, 1))
        self.assertTrue(f.isValid(), f.getStatusString())
        def mapped(shape):
            out = []
            for i in range(len(shape.Faces)):
                name = shape.getElementMappedName("Face%d" % (i + 1))
                out.append(name if isinstance(name, str) else name[0])
            return sorted(out)

        names = mapped(f.Shape)
        f.touch()
        self.doc.recompute()
        again = mapped(f.Shape)
        self.assertEqual(names, again)

    # -- T19 a region partly inside the part beside built ones (ops#1191 review r2) ---------------

    PARTLY_INSIDE = "starts partly inside the part and partly outside it"

    @staticmethod
    def roofBase(floorLength=40, recess=None):
        """A floor x 0..floorLength, y 0..20, z 0..6; a wall x 0..5 up to z 15; a roof x 0..40,
        z 12..15, resting on the wall (open on three sides beneath). `recess` (x0, x1): the roof
        is 2 thick there, its underside at z 13."""
        roof = box(0, 0, 12, 40, 20, 15)
        if recess:
            roof = roof.cut(box(recess[0], -1, 11, recess[1], 21, 13))
        return union(box(0, 0, 0, floorLength, 20, 6), box(0, 0, 6, 5, 20, 12), roof)

    def rects(self, body, z, normal, *spans):
        """A sketch on z with one rectangle per (x0, x1), y 4..16"""
        return self.sketch(
            body, V(0, 0, z), normal,
            loops=[[V(x0, 4, z), V(x1, 4, z), V(x1, 16, z), V(x0, 16, z)] for x0, x1 in spans]
        )

    def testRibPartlyInTheWallBesideAFineOneBuilds(self):
        """T19a (review r2, PadRibMovedIntoWall): a Pad up to next from the floor (z 6), x 2..14
        and x 20..30; x 2..5 lies in the wall (the region is partly inside). Both regions fill up
        to the roof (z 12); the part in the wall adds nothing: +9 x 12 x 6 + 10 x 12 x 6. Today's
        route gives that solid, and the check finds it the rule's (d9e4509851 failed it)."""
        body = self.body(self.roofBase())
        self.assertAlmostEqual(body.Shape.Volume, 7800)
        f = self.feature(body, "Pad", self.rects(body, 6, V(0, 0, 1), (2, 14), (20, 30)), V(0, 0, 1))
        self.assertBuilt(f, 7800 + 648 + 720)

    def testRibPartlyInTheWallTwoSidedBuilds(self):
        """T19b: T19a from z 8, two sides, both up to next: up to the roof (z 12) and down to the
        floor (z 6), the same solid."""
        body = self.body(self.roofBase())
        sk = self.rects(body, 8, V(0, 0, 1), (2, 14), (20, 30))
        f = body.newObject("PartDesign::Pad", "Pad")
        f.Profile = sk
        f.Type = "UpToFirst"
        f.SideType = "Two sides"
        f.Type2 = "UpToFirst"
        self.doc.recompute()
        self.assertBuilt(f, 7800 + 648 + 720)

    def testPocketPartlyPastTheRoofBesideAFineOneBuilds(self):
        """T19c (review r2, PocketMovedOverRoofEdge): the floor 60 long; a Pocket up to next from
        the roof's top (z 15) down, x 10..20 and x 30..50; x 40..50 starts in the air beside the
        roof, over the floor. Each cuts through the roof (z 12..15); in air it removes nothing:
        -10 x 12 x 3 twice."""
        body = self.body(self.roofBase(60))
        self.assertAlmostEqual(body.Shape.Volume, 10200)
        f = self.feature(body, "Pocket", self.rects(body, 15, V(0, 0, 1), (10, 20), (30, 50)), V(0, 0, -1))
        self.assertBuilt(f, 10200 - 720)

    def testPatternInstancePartlyInAPillarBuilds(self):
        """T19d (review r2, PatternInstanceOverPillar): a floor 120 x 24 x 6, a back wall y 20..24
        up to the roof z 12..15, a pillar x 44..48, y 4..16 under it; a Pad up to next from z 6,
        x 8..14 and x 20..26, in a LinearPattern of 3, 36 apart. Instance 2's first rectangle
        (x 44..50) starts partly inside the pillar. Every rectangle fills up to the roof; the part
        in the pillar adds nothing: +6 x 432 - 288. d9e4509851 dropped that instance with a warning
        only."""
        body = self.body(union(
            box(0, 0, 0, 120, 24, 6), box(0, 20, 6, 120, 24, 12), box(0, 0, 12, 120, 24, 15),
            box(44, 4, 6, 48, 16, 12)
        ))
        self.assertAlmostEqual(body.Shape.Volume, 29088)
        sk = self.sketch(
            body, V(0, 0, 6), V(0, 0, 1),
            loops=[[V(x0, 4, 6), V(x1, 4, 6), V(x1, 16, 6), V(x0, 16, 6)] for x0, x1 in ((8, 14), (20, 26))]
        )
        pad = self.feature(body, "Pad", sk, V(0, 0, 1))
        self.assertBuilt(pad, 29088 + 864)
        lp = body.newObject("PartDesign::LinearPattern", "Pattern")
        lp.Originals = [pad]
        lp.Direction = (sk, ["H_Axis"])
        lp.Mode = "Extent"
        lp.Length = 72
        lp.Occurrences = 3
        body.Tip = lp
        self.doc.recompute()
        self.assertTrue(lp.isValid(), lp.getStatusString())
        self.assertAlmostEqual(lp.Shape.Volume, 29088 + 6 * 432 - 288, places=6)

    def testRibPartlyInTheWallUnderARecessFails(self):
        """T19e: T19a with the roof's underside at z 13 over x 8..12 (a recess). The partly-inside
        region's air part fills up into the recess by the rule; today's route stops at z 12 (the
        roof on the profile's centre line), short by 4 x 12 x 1, silently on integration. The
        check compares the partly-inside region too: the feature fails, loud."""
        body = self.body(self.roofBase(recess=(8, 12)))
        f = self.feature(body, "Pad", self.rects(body, 6, V(0, 0, 1), (2, 14), (20, 30)), V(0, 0, 1))
        self.assertFails(f, self.PARTLY_INSIDE)

    def testRibOverALowStepFails(self):
        """T19f (skeptic 2, P1): the wall is a step x 0..5 to z 9 only; the roof (z 12..15) is
        carried by a back wall y 20..24. The rib x 2..14 starts partly on the step: the air over
        the step joins its gap sideways. Point by point the step's part adds nothing; today's
        route (and the closing-boundary reading) fills over the step, +3 x 12 x 3 more. The
        readings disagree, unverified on Onshape: the feature fails, loud."""
        body = self.body(union(
            box(0, 0, 0, 40, 24, 6), box(0, 0, 6, 5, 24, 9), box(0, 20, 6, 40, 24, 12),
            box(0, 0, 12, 40, 24, 15)
        ))
        f = self.feature(body, "Pad", self.rects(body, 6, V(0, 0, 1), (2, 14), (20, 30)), V(0, 0, 1))
        self.assertFails(f, "its sweep runs past its own start")

    def testPocketWhoseMaterialRunsUnderItsAirPartFails(self):
        """T19g (skeptic 2, K1): a block x 0..40, z 6..15 on a floor x 0..60, z 0..6; a Pocket up
        to next from z 15 down, x 10..20 and x 30..50. The second's material (the block, then the
        floor) runs on under its air part x 40..50: today's prism also removes the floor there,
        point by point it stays. The feature fails, loud."""
        body = self.body(union(box(0, 0, 0, 60, 20, 6), box(0, 0, 6, 40, 20, 15)))
        f = self.feature(body, "Pocket", self.rects(body, 15, V(0, 0, 1), (10, 20), (30, 50)), V(0, 0, -1))
        self.assertFails(f, "its sweep runs past its own start")

    def testRibPartlyInTheWallWithAnOffsetFails(self):
        """T19h (skeptic 2, 5): T19a with an offset of 1: the check sees no offset, and today's
        offset face is not the point-by-point end (over the wall). The feature fails, loud."""
        body = self.body(self.roofBase())
        f = self.feature(
            body, "Pad", self.rects(body, 6, V(0, 0, 1), (2, 14), (20, 30)), V(0, 0, 1), offset=1.0
        )
        self.assertFails(f, "an offset over a region partly inside the part")

    def roofedStrip(self, window=False, hole=False):
        """A floor 120 x 24 x 6, a back wall y 20..24 up to a roof z 12..15 over it all; `window`
        cuts the roof at x 47..52, y 0..20; `hole` the floor at x 40..47, y 0..20."""
        shape = union(box(0, 0, 0, 120, 24, 6), box(0, 20, 6, 120, 24, 12), box(0, 0, 12, 120, 24, 15))
        if window:
            shape = shape.cut(box(47, -1, 11, 52, 20, 16)).removeSplitter()
        if hole:
            shape = shape.cut(box(40, -1, -1, 47, 20, 7)).removeSplitter()
        return shape

    def pocketPattern(self, body, offset=0.0):
        sk = self.rects(body, 15, V(0, 0, 1), (8, 14), (20, 26))
        pocket = self.feature(body, "Pocket", sk, V(0, 0, -1), offset=offset)
        lp = body.newObject("PartDesign::LinearPattern", "Pattern")
        lp.Originals = [pocket]
        lp.Direction = (sk, ["H_Axis"])
        lp.Mode = "Extent"
        lp.Length = 72
        lp.Occurrences = 3
        body.Tip = lp
        self.doc.recompute()
        return pocket, lp

    def testPatternInstanceTheCheckRefusesFailsThePattern(self):
        """T19i (review r3, PatternInstancePocketPastRoofEdgeOverHole): a Pocket up to next from
        the roof's top, x 8..14 and x 20..26, in a LinearPattern of 3, 36 apart; the roof has a
        window x 47..52 and the floor a hole x 40..47. Instance 2's first rectangle (x 44..50) is
        partly over the window, and its air joins the air under the roof that runs out through the
        hole: it reads "meets nothing ahead" (by connectivity; integration builds it, right). A
        dropped instance would leave the pattern short with a warning only: the pattern fails."""
        body = self.body(self.roofedStrip(window=True, hole=True))
        pocket, lp = self.pocketPattern(body)
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertFalse(lp.isValid())
        self.assertIn("(ops#1191)", lp.getStatusString())

    def testOffsetPocketPartlyPastTheRoofFails(self):
        """T19j (review r3, PocketShortOffsetOverRoofEdge): T19c with an offset of 1. Every
        reading stops 1 short of the roof's underside, so integration's today(1) is right; the
        check can't see an offset: loud (right -> loud, named in the PR)."""
        body = self.body(self.roofBase(60))
        f = self.feature(
            body, "Pocket", self.rects(body, 15, V(0, 0, 1), (10, 20), (30, 50)), V(0, 0, -1), offset=1.0
        )
        self.assertFails(f, "an offset over a region partly inside the part")

    def testOffsetPatternInstanceTheCheckRefusesFailsThePattern(self):
        """T19k (review r3, PatternInstancePocketShortOffsetOverRoofEdge): T19i's pattern with an
        offset of 1 and the window only. The original builds (today(1), every reading agrees);
        instance 2 is refused for its offset: the pattern fails, not short."""
        body = self.body(self.roofedStrip(window=True))
        pocket, lp = self.pocketPattern(body, offset=1.0)
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertFalse(lp.isValid())
        self.assertIn("(ops#1191)", lp.getStatusString())
