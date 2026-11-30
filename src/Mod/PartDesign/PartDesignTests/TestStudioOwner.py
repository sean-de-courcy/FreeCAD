# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH ops#654 (S2): today's classes as studio owners
#
# An owner is a PartDesign feature (Pocket, Pad, Hole...) outside every Body, in the studio, held by
# the studio's list: it computes only its tool (AddSubShape), its own shape stays empty, and each
# part of its scope (part ids) gets a step (PartDesign::FeatureApply) that applies the tool
# (notes/parts-design.md 3.1, 10.1 "(b) on the build", 10.8, 10.9). Owners are made through the
# S1 Python API (studioInsert, studioSetScopeIds, studioNewPart), never by wiring steps by hand.
#
# Designed geometry only. The bake-off's studio: three 10 mm boxes A (x 0..10), B (x 20..30),
# C (x 40..50), each a Body with a sketch and a Pad; a cut x 5..25, y 2..8 from the top removes
# 5 x 6 x depth from A and from B. "Up to next" (UpToFirst) follows Onshape's O8 cases
# (notes/onshape-facts.md) at a small scale: one depth per profile region, against one part; a
# region with nothing ahead, or over two parts, fails the whole feature and no part changes.
# Expected values come from the geometry (Part booleans of boxes and cylinders), never from a run.

import math
import os
import shutil
import tempfile
import unittest

import FreeCAD as App
import Part
import PartDesign

from PartDesignTests.TestStudio import faceAt, pad, rect, sketch, xyPlane
from PartDesignTests.TestStudioList import newStudio, studioList

V = App.Vector
CUT = (5, 2, 25, 8)  # the bake-off's cut, over A and B


def studioSketch(doc, studio, name, rects=(), z=0.0, circles=()):
    """A sketch in the studio, outside every Body, on the plane z (normal +z)."""
    s = doc.addObject("Sketcher::SketchObject", name)
    studio.addObject(s)
    s.Placement = App.Placement(V(0, 0, z), App.Rotation())
    for r in rects:
        rect(s, *r)
    for cx, cy, radius in circles:
        s.addGeometry(Part.Circle(V(cx, cy, 0), V(0, 0, 1), radius))
    return s


def makeOwner(doc, studio, kind, name, profile, scope, **values):
    """A studio owner of class PartDesign::<kind> on profile, put in the studio's list with scope
    (part ids) at the end; its values are set before it is listed. No recompute."""
    owner = doc.addObject("PartDesign::" + kind, name)
    studio.addObject(owner)
    owner.Profile = profile
    for key, value in values.items():
        setattr(owner, key, value)
    owner.StudioScope = list(scope)
    PartDesign.studioInsert(owner, -1)
    return owner


def floatingStudio(name, parts):
    """A studio of boxes 10 x 10 in plan: parts = ((name, x0, z0, height), ...)."""
    doc = App.newDocument(name)
    doc.UndoMode = 1
    studio = doc.addObject("App::Part", "S")
    for p, x, z0, height in parts:
        body = doc.addObject("PartDesign::Body", p)
        studio.addObject(body)
        pad(body, p + "Pad", sketch(body, p + "Sk", xyPlane(body), (x, 0, x + 10, 10), z=z0), height)
    doc.recompute()
    studioList(doc)
    return doc, studio


def box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


class TestStudioOwner(unittest.TestCase):
    def setUp(self):
        self.doc, self.studio = newStudio("TestStudioOwner")
        self.dir = None

    def tearDown(self):
        for doc in list(App.listDocuments().values()):
            if doc.Name.startswith(("TestStudioOwner", "O8")):
                App.closeDocument(doc.Name)
        if self.dir:
            shutil.rmtree(self.dir, ignore_errors=True)

    # ------------------------------------------------------------------------------- helpers
    def volume(self, part, doc=None):
        return (doc or self.doc).getObject(part).Shape.Volume

    def assertVolume(self, part, expected, doc=None):
        self.assertAlmostEqual(self.volume(part, doc), expected, places=3, msg=part)

    def assertOneSolid(self, part, doc=None):
        self.assertEqual(len((doc or self.doc).getObject(part).Shape.Solids), 1, part)

    def step(self, owner, part, doc=None):
        return PartDesign.studioStepOf(owner, (doc or self.doc).getObject(part))

    def assertIsOwner(self, owner):
        """An owner computes its tool, never shows as a part, and is in no Body."""
        self.assertTrue(owner.isValid(), owner.getStatusString())
        self.assertTrue(owner.Shape.isNull())
        self.assertFalse(owner.AddSubShape.isNull())
        for body in owner.Document.Objects:
            if body.TypeId == "PartDesign::Body":
                self.assertNotIn(owner, body.Group, body.Name)

    @staticmethod
    def partBox(x):
        return box(x, 0, 0, x + 10, 10, 10)

    def cutOwner(self, name="F1", scope=("A", "B"), rects=(CUT,), z=10.0, **values):
        sk = studioSketch(self.doc, self.studio, name + "Sk", rects, z=z)
        return makeOwner(self.doc, self.studio, "Pocket", name, sk, scope, **values)

    # ------------------------------------------------------------------------------- Pocket owners
    def testLengthPocketOwnerCutsTwoParts(self):
        """A Pocket of depth 3 outside every Body cuts A and B through their steps (90 each)."""
        f1 = self.cutOwner(Length=3)
        self.doc.recompute()
        self.assertIsOwner(f1)
        tool = box(5, 2, 7, 25, 8, 10)
        self.assertAlmostEqual(f1.AddSubShape.Volume, tool.Volume, places=3)
        for p, x in (("A", 0), ("B", 20)):
            self.assertTrue(self.step(f1, p).isValid(), p)
            self.assertEqual(self.step(f1, p).TypeId, "PartDesign::FeatureApply")
            self.assertVolume(p, self.partBox(x).cut(tool).Volume)
            self.assertAlmostEqual(self.volume(p), 1000 - 5 * 6 * 3, places=3)
        self.assertVolume("C", 1000)
        self.assertIsNone(self.step(f1, "C"))

    def testOwnerProfileInsideABody(self):
        """A sketch in A on A's top (the usual way: sketch on a part's face), the profile of a
        Pocket owner on A and B: each loses 90, and the sketch stays A's member."""
        a = self.doc.getObject("A")
        sk = sketch(a, "F1Sk", xyPlane(a), CUT, z=10)
        self.doc.recompute()
        f1 = makeOwner(self.doc, self.studio, "Pocket", "F1", sk, ("A", "B"), Length=3)
        self.doc.recompute()
        self.assertIsOwner(f1)
        self.assertIn(sk, a.Group)
        for p, x in (("A", 0), ("B", 20)):
            self.assertTrue(self.step(f1, p).isValid(), self.step(f1, p).getStatusString())
            self.assertVolume(p, self.partBox(x).cut(box(5, 2, 7, 25, 8, 10)).Volume)
        self.assertVolume("C", 1000)

    def testPlacedStudioAndPlacedBody(self):
        """The studio placed (moved and turned 90 degrees about z) and B placed 2 lower in it: a
        studio sketch on the studio's z 10 cuts 3 deep, so A loses 90 at its top and B 30 (its
        top is at 8); each cut where the studio's frame says, read in the Body's own frame."""
        b = self.doc.getObject("B")
        b.Placement = App.Placement(V(0, 0, -2), App.Rotation())
        self.studio.Placement = App.Placement(V(100, 50, 20), App.Rotation(V(0, 0, 1), 90))
        self.doc.recompute()
        f1 = self.cutOwner(Length=3)
        self.doc.recompute()
        self.assertIsOwner(f1)
        self.assertAlmostEqual(self.volume("A"), 1000 - 90, places=3)
        self.assertAlmostEqual(self.volume("B"), 1000 - 30, places=3)
        # In each Body's own frame (Shape carries the Body's local coordinates)
        self.assertVolume("A", self.partBox(0).cut(box(5, 2, 7, 10, 8, 10)).Volume)
        self.assertAlmostEqual(
            self.doc.getObject("A").Shape.common(box(5, 2, 7, 10, 8, 10)).Volume, 0, places=3)
        self.assertAlmostEqual(
            self.doc.getObject("B").Tip.Shape.common(box(20, 2, 9, 25, 8, 10)).Volume, 0,
            places=3)
        self.assertVolume("C", 1000)

    def testThroughAllPocketOwnerUsesTheScopeBases(self):
        """Through all reaches through the in-scope parts at the owner's place (300 each)."""
        f1 = self.cutOwner(Type="ThroughAll")
        self.doc.recompute()
        self.assertIsOwner(f1)
        for p, x in (("A", 0), ("B", 20)):
            self.assertVolume(p, self.partBox(x).cut(box(5, 2, 0, 25, 8, 10)).Volume)
            self.assertAlmostEqual(self.volume(p), 1000 - 5 * 6 * 10, places=3)
        self.assertVolume("C", 1000)

    def testUpToFacePocketOwner(self):
        """Up to face as today: a plane face at z 7 below both parts' tops (90 each)."""
        floor = self.doc.addObject("Part::Plane", "Floor")
        self.studio.addObject(floor)
        floor.Length, floor.Width = 80, 30
        floor.Placement = App.Placement(V(-10, -10, 7), App.Rotation())
        f1 = self.cutOwner(Type="UpToFace")
        f1.UpToFace = (floor, ["Face1"])
        self.doc.recompute()
        self.assertIsOwner(f1)
        for p in "AB":
            self.assertAlmostEqual(self.volume(p), 1000 - 5 * 6 * 3, places=3)
        self.assertVolume("C", 1000)

    def testScopeOfNothingFailsLoudly(self):
        """Onshape F2/F3: a dead pick beside a valid one is ignored; alone, the owner fails with
        "No merge scope selected" and no part changes."""
        f1 = self.cutOwner("F1", scope=("A", "Gone"), Length=3)
        f2 = self.cutOwner("F2", scope=("Gone",), rects=((22, 2, 28, 8),), Length=3)
        self.doc.recompute()
        self.assertTrue(f1.isValid(), f1.getStatusString())
        self.assertAlmostEqual(self.volume("A"), 1000 - 5 * 6 * 3, places=3)
        self.assertVolume("B", 1000)
        self.assertFalse(f2.isValid())
        self.assertIn("No merge scope selected", f2.getStatusString())
        self.assertIsNone(self.step(f2, "B"))
        self.assertTrue(f2.Shape.isNull())

    # ------------------------------------------------------------------------------- New result
    def testPadNewPart(self):
        """studioNewPart: a Body in the studio, id '<owner>:1', made by the owner, whose first
        step makes the tool itself (500); the other parts are untouched."""
        sk = studioSketch(self.doc, self.studio, "P1Sk", ((60, 0, 70, 10),), z=0)
        p1 = makeOwner(self.doc, self.studio, "Pad", "P1", sk, (), Length=5)
        self.doc.openTransaction("new part")
        body = PartDesign.studioNewPart(p1)
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertIsOwner(p1)
        self.assertEqual(body.TypeId, "PartDesign::Body")
        self.assertEqual(body.StudioPartId, "P1:1")
        self.assertIs(body.StudioMadeBy, p1)
        self.assertEqual(list(p1.StudioScope), ["P1:1"])
        self.assertIn(body, self.studio.Group)
        first = [o for o in body.Group if o.isDerivedFrom("PartDesign::Feature")][0]
        self.assertIs(first.StudioOwner, p1)
        self.assertIs(body.Tip, first)
        self.assertAlmostEqual(body.Shape.Volume, box(60, 0, 0, 70, 10, 5).Volume, places=3)
        for p in "ABC":
            self.assertVolume(p, 1000)
        # Undo takes the part away again
        self.doc.undo()
        self.doc.recompute()
        self.assertFalse([b for b in self.doc.Objects if b.TypeId == "PartDesign::Body"
                          and b.Name not in ("A", "B", "C")])

    def testNewPartNames(self):
        """ops#797: a new studio's only part, the empty "Part 1" it starts with, becomes the first
        New part, keeping its name; the next New part is "Part 2" (Onshape's Part 1, Part 2), not
        "Body". In a studio with other parts an empty part is not taken (a record the list keeps
        or retires): the setUp studio's New part is a new Body, named the next free "Part n"."""
        doc, studio = newStudio("TestStudioOwnerNames", parts=())
        try:
            empty = doc.addObject("PartDesign::Body", "Body")
            empty.Label = "Part 1"
            studio.addObject(empty)
            doc.recompute()
            studioList(doc)
            sk1 = studioSketch(doc, studio, "N1Sk", ((60, 0, 70, 10),), z=0)
            n1 = makeOwner(doc, studio, "Pad", "N1", sk1, (), Length=5)
            first = PartDesign.studioNewPart(n1)
            sk2 = studioSketch(doc, studio, "N2Sk", ((80, 0, 90, 10),), z=0)
            n2 = makeOwner(doc, studio, "Pad", "N2", sk2, (), Length=5)
            second = PartDesign.studioNewPart(n2)
            doc.recompute()
            self.assertIs(first, empty)
            self.assertEqual(first.Label, "Part 1")
            self.assertEqual(first.StudioPartId, "N1:1")
            self.assertIsNot(second, empty)
            self.assertEqual(second.Label, "Part 2")
            self.assertAlmostEqual(first.Shape.Volume, 500, places=3)
            self.assertAlmostEqual(second.Shape.Volume, 500, places=3)
        finally:
            App.closeDocument(doc.Name)
        sk = studioSketch(self.doc, self.studio, "N3Sk", ((60, 0, 70, 10),), z=0)
        n3 = makeOwner(self.doc, self.studio, "Pad", "N3", sk, (), Length=5)
        third = PartDesign.studioNewPart(n3)
        self.assertEqual(third.Label, "Part 1")  # A, B, C are named so: Part 1 is free

    # ------------------------------------------------------------------------------- Hole
    def testHoleOwnerThroughAllOnTwoParts(self):
        """A Hole owner through all: one r1 hole per centre, through A and through B."""
        sk = studioSketch(self.doc, self.studio, "H1Sk", z=10, circles=((5, 5, 1), (25, 5, 1)))
        h1 = makeOwner(self.doc, self.studio, "Hole", "H1", sk, ("A", "B"), Diameter=2)
        h1.DepthType = "ThroughAll"  # listed first: Through all reads the scope's bases
        self.doc.recompute()
        self.assertIsOwner(h1)
        for p, x in (("A", 0), ("B", 20)):
            hole = Part.makeCylinder(1, 10, V(x + 5, 5, 0))
            self.assertVolume(p, self.partBox(x).cut(hole).Volume)
            self.assertAlmostEqual(self.volume(p), 1000 - math.pi * 10, places=3)
        self.assertVolume("C", 1000)

    # ------------------------------------------------------------------------------- Up to next (O8)
    def o8Add(self, name, rects):
        """O8's floating parts (A z 5..15, B z 8..18), an Add up to next from z 0."""
        doc, studio = floatingStudio(name, (("A", 0, 5, 10), ("B", 20, 8, 10)))
        sk = studioSketch(doc, studio, "F1Sk", rects, z=0)
        f1 = makeOwner(doc, studio, "Pad", "F1", sk, ("A", "B"), Type="UpToFirst")
        doc.recompute()
        return doc, f1

    def testO8bOneDepthPerRegion(self):
        """O8b: two regions, one under each part: each stops at its own part's bottom (A +180,
        B +288); still two parts of one solid each."""
        doc, f1 = self.o8Add("O8b", ((2, 2, 8, 8), (22, 2, 28, 8)))
        self.assertIsOwner(f1)
        a = box(0, 0, 5, 10, 10, 15).fuse(box(2, 2, 0, 8, 8, 5))
        b = box(20, 0, 8, 30, 10, 18).fuse(box(22, 2, 0, 28, 8, 8))
        self.assertVolume("A", a.Volume, doc)
        self.assertVolume("B", b.Volume, doc)
        self.assertAlmostEqual(self.volume("A", doc), 1000 + 6 * 6 * 5, places=3)
        self.assertAlmostEqual(self.volume("B", doc), 1000 + 6 * 6 * 8, places=3)
        self.assertOneSolid("A", doc)
        self.assertOneSolid("B", doc)

    def assertWholeFails(self, doc, f1, words, volumes):
        self.assertFalse(f1.isValid())
        for word in words:
            self.assertIn(word, f1.getStatusString())
        for p, expected in volumes.items():
            self.assertVolume(p, expected, doc)
            self.assertOneSolid(p, doc)
            self.assertFalse(self.step(f1, p, doc).isValid(), p)

    def testO8cARegionUnderNothingFailsTheWhole(self):
        """O8c: the same plus a region under nothing: the whole feature fails, no part changes."""
        doc, f1 = self.o8Add("O8c", ((2, 2, 8, 8), (22, 2, 28, 8), (42, 2, 48, 8)))
        self.assertWholeFails(doc, f1, ["Up to next", "meets no part ahead"],
                              {"A": 1000, "B": 1000})

    def testO8aARegionUnderTwoPartsFails(self):
        """O8a: one region spanning both parts fails the whole feature."""
        doc, f1 = self.o8Add("O8a", ((2, 2, 28, 8),))
        self.assertWholeFails(doc, f1, ["Up to next", "goes up to one part"],
                              {"A": 1000, "B": 1000})

    def o8Remove(self, name, rects):
        """O8f's standing parts (A z 0..10, B z 0..20), a Remove up to next from z 0, upward."""
        doc, studio = floatingStudio(name, (("A", 0, 0, 10), ("B", 20, 0, 20)))
        sk = studioSketch(doc, studio, "F1Sk", rects, z=0)
        f1 = makeOwner(doc, studio, "Pocket", "F1", sk, ("A", "B"), Type="UpToFirst",
                       Reversed=True)
        doc.recompute()
        return doc, f1

    def testO8fRemoveCutsEachRegionToItsPartsNextFace(self):
        """O8f: each region cuts up to its own part's next face (A's top at 10, B's at 20)."""
        doc, f1 = self.o8Remove("O8f", ((2, 2, 8, 8), (22, 2, 28, 8)))
        self.assertIsOwner(f1)
        a = box(0, 0, 0, 10, 10, 10).cut(box(2, 2, 0, 8, 8, 10))
        b = box(20, 0, 0, 30, 10, 20).cut(box(22, 2, 0, 28, 8, 20))
        self.assertVolume("A", a.Volume, doc)
        self.assertVolume("B", b.Volume, doc)
        self.assertAlmostEqual(self.volume("A", doc), 1000 - 360, places=3)
        self.assertAlmostEqual(self.volume("B", doc), 2000 - 720, places=3)

    def testO8gRemoveWithARegionUnderNothingFails(self):
        """O8g: the Remove plus a region under nothing: the whole feature fails."""
        doc, f1 = self.o8Remove("O8g", ((2, 2, 8, 8), (22, 2, 28, 8), (42, 2, 48, 8)))
        self.assertWholeFails(doc, f1, ["Up to next", "meets no part ahead"],
                              {"A": 1000, "B": 2000})

    def steppedStudio(self, name, low, high):
        """One part A of two boxes side by side, fused: x 0..10 at z low, x 10..20 at z high
        (each (z0, height)); the region x 2..18, y 2..8 on z 0 spans the step."""
        doc = App.newDocument(name)
        doc.UndoMode = 1
        studio = doc.addObject("App::Part", "S")
        body = doc.addObject("PartDesign::Body", "A")
        studio.addObject(body)
        pad(body, "APad", sketch(body, "ASk", xyPlane(body), (0, 0, 10, 10), z=low[0]), low[1])
        pad(body, "APad2", sketch(body, "ASk2", xyPlane(body), (10, 0, 20, 10), z=high[0]),
            high[1])
        doc.recompute()
        studioList(doc)
        return doc, studio

    def testO8hAStepOfOnePartGivesASteppedTool(self):
        """O8h: one region under one part whose bottom steps (z 5 over x 0..10, z 8 over
        x 10..20): the tool is stepped, x 2..10 rises 5 and x 10..18 rises 8 (+240 +384)."""
        doc, studio = self.steppedStudio("O8h", (5, 10), (8, 10))
        before = self.volume("A", doc)
        sk = studioSketch(doc, studio, "F1Sk", ((2, 2, 18, 8),), z=0)
        f1 = makeOwner(doc, studio, "Pad", "F1", sk, ("A",), Type="UpToFirst")
        doc.recompute()
        self.assertIsOwner(f1)
        part = box(0, 0, 5, 10, 10, 15).fuse(box(10, 0, 8, 20, 10, 18))
        tool = box(2, 2, 0, 10, 8, 5).fuse(box(10, 2, 0, 18, 8, 8))
        self.assertAlmostEqual(before, part.Volume, places=3)
        self.assertAlmostEqual(f1.AddSubShape.Volume, tool.Volume, places=3)
        self.assertVolume("A", part.fuse(tool).Volume, doc)
        self.assertAlmostEqual(self.volume("A", doc), before + 240 + 384, places=3)
        self.assertOneSolid("A", doc)

    def testO8hRemoveUpAStepCutsToEachNextFace(self):
        """Unverified on Onshape (O8h's Remove twin): a Remove up to next from z 0 under one part
        standing on z 0 whose top steps (z 10 over x 0..10, z 20 over x 10..20) cuts each side
        to its own top (-480 -960)."""
        doc, studio = self.steppedStudio("O8hr", (0, 10), (0, 20))
        sk = studioSketch(doc, studio, "F1Sk", ((2, 2, 18, 8),), z=0)
        f1 = makeOwner(doc, studio, "Pocket", "F1", sk, ("A",), Type="UpToFirst",
                       Reversed=True)
        doc.recompute()
        self.assertIsOwner(f1)
        part = box(0, 0, 0, 10, 10, 10).fuse(box(10, 0, 0, 20, 10, 20))
        tool = box(2, 2, 0, 10, 8, 10).fuse(box(10, 2, 0, 18, 8, 20))
        self.assertVolume("A", part.cut(tool).Volume, doc)
        self.assertAlmostEqual(self.volume("A", doc), 3000 - 480 - 960, places=3)

    def testH2RemoveUpToNextFromAboveCutsNothing(self):
        """Onshape H2: a Remove up to next downward from z 30 over A's stepped top (z 10 over
        x 0..10, z 18 over x 10..20) runs from the sketch to the next faces, wholly in air: A
        is unchanged and the feature is not an error. H2b: the same as an Add is stepped
        (x 2..10 down to 10, x 10..18 down to 18: +960 +576)."""
        for kind, name, gain in (("Pocket", "H2", 0), ("Pad", "H2b", 960 + 576)):
            doc, studio = self.steppedStudio(name, (0, 10), (0, 18))
            before = self.volume("A", doc)
            sk = studioSketch(doc, studio, "F1Sk", ((2, 2, 18, 8),), z=30)
            values = {"Reversed": True} if kind == "Pad" else {}
            f1 = makeOwner(doc, studio, kind, "F1", sk, ("A",), Type="UpToFirst", **values)
            doc.recompute()
            self.assertTrue(f1.isValid(), name + ": " + f1.getStatusString())
            self.assertTrue(self.step(f1, "A", doc).isValid(), name)
            self.assertAlmostEqual(self.volume("A", doc), before + gain, places=3, msg=name)
            self.assertOneSolid("A", doc)

    def testO8RegionPartlyUnderNothingFailsLoudly(self):
        """Unverified on Onshape (the loud choice): a region only part of which has the part
        ahead (x 2..28 under A's x 0..20) fails the whole feature; A is unchanged."""
        doc, studio = self.steppedStudio("O8p", (5, 10), (5, 10))
        sk = studioSketch(doc, studio, "F1Sk", ((2, 2, 28, 8),), z=0)
        f1 = makeOwner(doc, studio, "Pad", "F1", sk, ("A",), Type="UpToFirst")
        doc.recompute()
        self.assertWholeFails(doc, f1, ["Up to next", "part of it meets nothing ahead"],
                              {"A": 2000})

    # ------------------------------------------------------------------------------- inputs kept (ops#1195)
    GAP = 1.5e-7  # the profile's corner this far inside A's vertical edge x 10, y 10

    @staticmethod
    def tolerances(shape):
        return [e.Tolerance for e in shape.Edges] + [v.Tolerance for v in shape.Vertexes]

    def heldA(self, name):
        """A floating box A (x 0..10, y 0..10, z 5..15) and its Pad's stored shape, held: the
        shape the owner's probe reads as the part (it shares the Pad's TShapes)."""
        doc, studio = floatingStudio(name, (("A", 0, 5, 10),))
        held = doc.getObject("APad").Shape
        before = self.tolerances(held)
        self.assertLess(max(before), 1.01e-7)  # a Pad's own, up to a ULP
        return doc, studio, held, before

    def testUpToNextProbeKeepsThePartsStoredShape(self):
        """ops#1195 site 1: the probe that finds the part ahead of each region is a Common of the
        region's sweep and the part. Its corner 1.5e-7 inside A's vertical edge is within the two
        shapes' tolerances, so OCCT's default Boolean raised the tolerances of A's edges and
        vertices in place (1e-7 to 3.1e-7) in the Pad's stored shape. The probe leaves its inputs
        as they are: every tolerance of the held shape is unchanged, and A gains the region swept
        from z 0 to its bottom. (Up to last runs the same probe, but its tool then lies along A's
        side, and the step's contact test raised the same tolerances: ops#1195, Pieces.cpp)"""
        g = self.GAP
        doc, studio, held, before = self.heldA("O8Keep")
        sk = studioSketch(doc, studio, "F1Sk", ((2, 2, 10 - g, 10 - g),), z=0)
        doc.recompute()
        skHeld = sk.Shape  # the probe's region and the step's sketch are built from it, raw
        skBefore = self.tolerances(skHeld)
        f1 = makeOwner(doc, studio, "Pad", "F1", sk, ("A",), Type="UpToFirst")
        doc.recompute()
        self.assertIsOwner(f1)
        self.assertEqual(self.tolerances(held), before)
        self.assertEqual(self.tolerances(skHeld), skBefore)
        expected = box(0, 0, 5, 10, 10, 15).fuse(box(2, 2, 0, 10 - g, 10 - g, 5))
        self.assertAlmostEqual(self.volume("A", doc), expected.Volume, places=5)
        self.assertOneSolid("A", doc)

    def testUpToNextProbeKeepsThePartsStoredShapeWhenItFails(self):
        """ops#1195 site 1, the failing case: the region overhangs A (y -2..8), so part of it meets
        nothing ahead and the feature fails; the probe has run all the same and leaves the held
        shape's tolerances unchanged (before: 1e-7 to 2.5e-7), and A is unchanged."""
        g = self.GAP
        doc, studio, held, before = self.heldA("O8KeepFails")
        sk = studioSketch(doc, studio, "F1Sk", ((2, -2, 10 - g, 8),), z=0)
        f1 = makeOwner(doc, studio, "Pad", "F1", sk, ("A",), Type="UpToFirst")
        doc.recompute()
        self.assertWholeFails(doc, f1, ["Up to next", "part of it meets nothing ahead"],
                              {"A": 1000})
        self.assertEqual(self.tolerances(held), before)

    def testUpToNextProbeStillMeetsAPartAtANearGap(self):
        """ops#1195 review r1 M: the region's side 4e-7 inside A's side face x 10, under A
        (z 5..10) and B above it (x 1..11, z 20..30). The probe meets both, so the region goes up
        to two parts and the feature fails as before; a non-destructive Common met only B here
        and built a tool through A silently. A's held shape keeps its tolerances."""
        g = 4e-7
        doc, studio = floatingStudio("O8KeepNear", (("A", 0, 5, 5), ("B", 1, 20, 10)))
        held = doc.getObject("APad").Shape
        before = self.tolerances(held)
        sk = studioSketch(doc, studio, "F1Sk", ((2, 2, 10 - g, 8),), z=0)
        f1 = makeOwner(doc, studio, "Pad", "F1", sk, ("A", "B"), Type="UpToFirst")
        doc.recompute()
        self.assertWholeFails(doc, f1, ["Up to next", "meets 'A' and 'B'"], {"A": 500, "B": 1000})
        self.assertEqual(self.tolerances(held), before)

    # ------------------------------------------------------------------------------- join check (ops#1195)
    # notes/join-check-1195.md section 4. A profile whose side lies g inside a part's face (g from
    # ~3e-7 up to the Up to next tool's own tolerance, ~2.2e-6 x the scope's size) was refused,
    # "touches no part of the merge scope", where the tool lies on the part's face (Onshape M1,
    # O9: one part). Volumes to 1e-6 relative: the built geometry is exact to 1e-12

    def assertJoined(self, doc, owner, part, expected, msg):
        self.assertTrue(owner.isValid(), msg + ": " + owner.getStatusString())
        shape = doc.getObject(part).Shape
        self.assertEqual(len(shape.Solids), 1, msg)
        self.assertAlmostEqual(shape.Volume, expected, delta=1e-6 * expected, msg=msg)

    def assertToolAtProfileTolerance(self, owner, msg):
        # The profile's 1e-7 (option D), plus what the join check's raw fuse raises in place when
        # the tool lies within tolerance of the part (g + 1e-7 in the band; defect 1 of
        # notes/join-check-1195.md, left for A's redesign). Without D it follows the size: 2.2e-5
        # at 10 mm, 8.8e-3 at 4 m
        self.assertLess(max(self.tolerances(owner.AddSubShape)), 1e-6, msg)

    @staticmethod
    def scaledA(name, size, more=()):
        """A box A (x, y 0..size, z size/2..3 size/2), plus boxes more = ((name, x0, z0, height),
        ...) size x size in plan, or ((name, (x0, y0, x1, y1), z0, height), ...)."""
        doc = App.newDocument(name)
        doc.UndoMode = 1
        studio = doc.addObject("App::Part", "S")
        for p, x, z0, height in (("A", 0, 0.5 * size, size),) + tuple(more):
            body = doc.addObject("PartDesign::Body", p)
            studio.addObject(body)
            r = x if isinstance(x, tuple) else (x, 0, x + size, size)
            profile = sketch(body, p + "Sk", xyPlane(body), r, z=z0)
            pad(body, p + "Pad", profile, height)
        doc.recompute()
        studioList(doc)
        return doc, studio

    def aPad1(self, name, size, g, more=(), scope=("A",), **values):
        """Test 3's owner: a Pad from z 0 under A, rectangle (size/5, size/5)-(size - g, size - g),
        its two sides g inside A's side faces; by default up to next (A's bottom)."""
        doc, studio = self.scaledA(name, size, more)
        held = doc.getObject("APad").Shape
        before = self.tolerances(held)
        lo = 0.2 * size
        sk = studioSketch(doc, studio, "F1Sk", ((lo, lo, size - g, size - g),), z=0)
        values = values or {"Type": "UpToFirst"}
        f1 = makeOwner(doc, studio, "Pad", "F1", sk, scope, **values)
        doc.recompute()
        return doc, f1, held, before

    def testJoinPlainPlateInTheBand(self):
        """Test 1 (and 5): plate P (x 0..40, y 0..20, z 0..5), an owner Pad from z -5 up to next,
        rectangle (g, g)-(10, 10). At every g P is one solid of 4000 + 5 (10 - g)^2, its held
        the tool is at the profile's 1e-7 (D). (Before: refused at
        g 1e-6, 1e-5, 5e-5)"""
        from PartDesignTests import TestStudioPatterns as TP

        for g in (0.0, 3e-7, 1e-6, 1e-5, 5e-5, 1e-4, 1e-3):
            msg = "g %g" % g
            doc, studio = TP.newStudio("O8JPlate", (("P", (0, 0, 40, 20), 5),))
            sk = studioSketch(doc, studio, "F2Sk", ((g, g, 10, 10),), z=-5)
            f2 = makeOwner(doc, studio, "Pad", "F2", sk, ("P",), Type="UpToFirst")
            doc.recompute()
            self.assertJoined(doc, f2, "P", 4000 + 5 * (10 - g) ** 2, msg)
            self.assertToolAtProfileTolerance(f2, msg)
            App.closeDocument(doc.Name)

    def testJoinReapplyPlateInTheBand(self):
        """Test 2: the plate after an Up to next seed (1e-7, 1e-7)-(10, 10) from z 10 down,
        patterned +z 10 x 2 with Reapply, then test 1's owner: one solid of v0 + 5 (10 - g)^2,
        v0 the plate before the owner. (Before: refused at
        g 1e-6, 1e-5, 5e-5)"""
        from PartDesignTests import TestStudioPatterns as TP

        for g in (1e-6, 1e-5, 5e-5, 1e-4):
            msg = "g %g" % g
            doc, studio = TP.newStudio("O8JReapply", (("P", (0, 0, 40, 20), 5),))
            p = doc.getObject("P")
            sk = studioSketch(doc, studio, "SeedSk", rects=((1e-7, 1e-7, 10, 10),), z=10)
            seed = makeOwner(doc, studio, "Pad", "Seed", sk, ("P",), Type="UpToFirst",
                             Reversed=True)
            lp = TP.linear(p, "LP", [seed], TP.Z_AXIS, 10, 2)
            lp.Reapply = True
            doc.recompute()
            self.assertTrue(lp.isValid(), msg + ": " + lp.getStatusString())
            v0 = p.Shape.Volume
            sk2 = studioSketch(doc, studio, "F2Sk", ((g, g, 10, 10),), z=-5)
            f2 = makeOwner(doc, studio, "Pad", "F2", sk2, ("P",), Type="UpToFirst")
            doc.recompute()
            self.assertJoined(doc, f2, "P", v0 + 5 * (10 - g) ** 2, msg)
            App.closeDocument(doc.Name)

    def testJoinAPad1InTheBand(self):
        """Test 3 (and 5): A (x, y 0..10, z 5..15), an owner Pad from z 0 up to next, rectangle
        (2, 2)-(10 - g, 10 - g): one solid of 1000 + 5 (8 - g)^2. (Before: refused at g 4e-7 .. 1e-5)"""
        for g in (0.0, 4e-7, 5e-7, 1e-6, 1e-5, 1e-3):
            msg = "g %g" % g
            doc, f1, held, before = self.aPad1("O8JA", 10.0, g)
            self.assertJoined(doc, f1, "A", 1000 + 5 * (8 - g) ** 2, msg)
            self.assertToolAtProfileTolerance(f1, msg)
            App.closeDocument(doc.Name)

    def testJoinAPad1AtBuildingSize(self):
        """Test 3 at size 4000 (every length x 400): the tool's tolerance was 8.8e-3 there, and
        the owner was refused at g 1e-4 .. 5e-3. One solid of the scaled volume at every g."""
        size = 4000.0
        for g in (3e-7, 1e-5, 1e-4, 1e-3, 5e-3):
            msg = "g %g" % g
            doc, f1, held, before = self.aPad1("O8JA4000", size, g)
            self.assertJoined(doc, f1, "A", size ** 3 + 0.5 * size * (0.8 * size - g) ** 2, msg)
            self.assertToolAtProfileTolerance(f1, msg)
            App.closeDocument(doc.Name)

    def testJoinToolBetweenTwoPartsOnTheLowerOnesTop(self):
        """Test 4: B (z 0..5) and A (z 10..20); a Pad on B's top, rectangle (2, 2)-(10 - g, 8), up
        to next (A's bottom), scope (A, B). The tool lies on B's top over 6 x (8 - g) and under A
        (Onshape M1 and O9 by analogy: one part, assumed, no Onshape row)."""
        for g in (0.0, 3e-7, 4e-7, 1e-6, 1e-5, 1e-3):
            msg = "g %g" % g
            doc, studio = self.scaledA("O8JCase1", 10.0, (("B", 0, 0, 5),))
            doc.getObject("ASk").AttachmentOffset = App.Placement(V(0, 0, 10), App.Rotation())
            doc.recompute()
            sk = studioSketch(doc, studio, "F1Sk", ((2, 2, 10 - g, 8),), z=5)
            f1 = makeOwner(doc, studio, "Pad", "F1", sk, ("A", "B"), Type="UpToFirst")
            doc.recompute()
            self.assertTrue(f1.isValid(), msg + ": " + f1.getStatusString())
            self.assertCase1(doc, g, msg)
            App.closeDocument(doc.Name)

    def assertCase1(self, doc, g, msg):
        """Test 4's result (set from what the merge measures: see the test)."""
        self.assertJoined(doc, doc.getObject("F1"), "A", 1500 + 30 * (8 - g), msg)

    def testJoinLengthAndUpToLastInTheBand(self):
        """Test 6: A of test 3, owner Pads from z 0, Length 15 and Up to last, rectangle
        (2, 2)-(10 - g, 10 - g): the tool (z 0..15) lies inside A from z 5 up, so A is one solid
        of the union, 1000 + 5 (8 - g)^2, the tool is at 1e-7."""
        for values in ({"Type": "Length", "Length": 15}, {"Type": "UpToLast"}):
            for g in (1.5e-7, 3e-7, 4e-7, 1e-6, 1e-5):
                msg = "%s g %g" % (values["Type"], g)
                doc, f1, held, before = self.aPad1("O8JA", 10.0, g, **values)
                self.assertJoined(doc, f1, "A", 1000 + 5 * (8 - g) ** 2, msg)
                self.assertToolAtProfileTolerance(f1, msg)
                App.closeDocument(doc.Name)

    def testJoinNoNewJoinAcrossAGap(self):
        """Test 7b: plate P (z 0..5), an owner Pad Length 5 - 5e-5 from z -5: its top lies 5e-5
        under P's bottom, so it touches no part of the scope and is refused; P is unchanged."""
        from PartDesignTests import TestStudioPatterns as TP

        doc, studio = TP.newStudio("O8JGap", (("P", (0, 0, 40, 20), 5),))
        sk = studioSketch(doc, studio, "F2Sk", ((2, 2, 10, 10),), z=-5)
        f2 = makeOwner(doc, studio, "Pad", "F2", sk, ("P",), Length=5 - 5e-5)
        doc.recompute()
        self.assertFalse(f2.isValid())
        self.assertIn("touches no part of the merge scope", f2.getStatusString())
        self.assertVolume("P", 4000, doc)
        self.assertOneSolid("P", doc)

    def testJoinNoNewJoinByAnEdgeAndAWedge(self):
        """Test 7c (Onshape M2: an edge in common is no join): a Union Boolean of A (x 0..10,
        y -10..10, z 0..10) and a tool part W, a wedge under A whose top touches A's bottom along
        the line x 2 and falls away at 1e-5 rad (8e-5 under A at x 10). Refused; A unchanged."""
        from PartDesignTests import TestStudioPatterns as TP
        from PartDesignTests.TestBooleanScope import booleanOwner

        doc, studio = TP.newStudio("O8JWedge", (("A", (0, -10, 10, 10), 10),))
        w = doc.addObject("PartDesign::Body", "W")
        studio.addObject(w)
        prof = TP.polygonSketch(w, "WSk", [(w.Origin.OriginFeatures[TP.XZ_PLANE], "")],
                                ((2, 0), (10, -8e-5), (10, -3)))
        wp = pad(w, "WPad", prof, 5)
        wp.Midplane = True
        doc.recompute()
        studioList(doc)
        self.assertTrue(wp.isValid(), wp.getStatusString())
        self.assertLess(w.Shape.BoundBox.ZMax, 1e-9)
        b = booleanOwner(doc, studio, "U", "Fuse", ("A",), ("W",))
        doc.recompute()
        self.assertFalse(b.isValid(), "an edge contact joined")
        self.assertVolume("A", 2000, doc)
        self.assertOneSolid("A", doc)

    def testJoinOtherPathsInTheBand(self):
        """Test 8 at g 1e-6: (a) A (x 0..20, y 0..10, z 5..15) and an owner Pad from z 0 up to
        next, rectangle (2, 2)-(8, 10 - g), repeated +x by 12 - g by a feature pattern: the
        instance (14 - g..20 - g) has two sides g inside A's faces. One solid of
        2000 + 2 x 5 x 6 (8 - g). (b) A Union Boolean of test 3's A and a tool part T of test 3's
        tool (z 0..5 under A): one solid of 1000 + 5 (8 - g)^2."""
        from PartDesignTests import TestStudioPatterns as TP
        from PartDesignTests.TestBooleanScope import booleanOwner

        g = 1e-6
        doc, studio = TP.newStudio("O8JPattern", (("A", (0, 0, 20, 10), 10),))
        a = doc.getObject("A")
        doc.getObject("ASk").AttachmentOffset = App.Placement(V(0, 0, 5), App.Rotation())
        doc.recompute()
        sk = studioSketch(doc, studio, "F1Sk", ((2, 2, 8, 10 - g),), z=0)
        f1 = makeOwner(doc, studio, "Pad", "F1", sk, ("A",), Type="UpToFirst")
        doc.recompute()
        lp = TP.linear(a, "LP", [f1], TP.X_AXIS, 12 - g, 2)
        doc.recompute()
        self.assertTrue(lp.isValid(), lp.getStatusString())
        self.assertJoined(doc, f1, "A", 2000 + 2 * 30 * (8 - g), "pattern")
        App.closeDocument(doc.Name)

        doc, studio = self.scaledA("O8JBool", 10.0, (("T", (2, 2, 10 - g, 10 - g), 0, 5),))
        b = booleanOwner(doc, studio, "U", "Fuse", ("A",), ("T",))
        doc.recompute()
        self.assertJoined(doc, b, "A", 1000 + 5 * (8 - g) ** 2, "boolean")
        App.closeDocument(doc.Name)

    def testJoinScopeOrderAndReopen(self):
        """Test 9: test 3 at g 1e-6 with a far box C (x 40..50) in scope (A, C) and (C, A): the
        same result, and again after save, close, reopen and recompute."""
        g = 1e-6
        expected = 1000 + 5 * (8 - g) ** 2
        self.dir = tempfile.mkdtemp()
        for scope in (("A", "C"), ("C", "A")):
            msg = "scope %s" % (scope,)
            doc, f1, held, before = self.aPad1("O8JOrder", 10.0, g, (("C", 40, 5, 10),), scope)
            self.assertJoined(doc, f1, "A", expected, msg)
            self.assertVolume("C", 1000, doc)
            path = os.path.join(self.dir, "O8JOrder.FCStd")
            doc.saveAs(path)
            App.closeDocument(doc.Name)
            doc = App.openDocument(path)
            doc.recompute()
            self.assertJoined(doc, doc.getObject("F1"), "A", expected, msg + " reopened")
            self.assertVolume("C", 1000, doc)
            App.closeDocument(doc.Name)

    def testAddRegionTouchingNoScopePartFailsLoudly(self):
        """Onshape H1a makes the second region a new part; until pieces become parts (P6p) a
        Blind Add of two regions, one on A's top and one beside every part, fails the whole
        feature loudly instead of dropping the second region; A is unchanged."""
        sk = studioSketch(self.doc, self.studio, "P1Sk", ((2, 2, 8, 8), (60, 2, 66, 8)), z=10)
        p1 = makeOwner(self.doc, self.studio, "Pad", "P1", sk, ("A",), Length=3)
        self.doc.recompute()
        self.assertFalse(p1.isValid())
        self.assertIn("touches no part of the merge scope", p1.getStatusString())
        self.assertIn("new part", p1.getStatusString())
        self.assertVolume("A", 1000)
        self.assertOneSolid("A")
        self.assertFalse(self.step(p1, "A").isValid())

    def testAddRegionsEachTouchingAScopePart(self):
        """The same Add with the second region on B's top, B in scope: each part gains its own
        region (A +108, B +108)."""
        sk = studioSketch(self.doc, self.studio, "P1Sk", ((2, 2, 8, 8), (22, 2, 28, 8)), z=10)
        p1 = makeOwner(self.doc, self.studio, "Pad", "P1", sk, ("A", "B"), Length=3)
        self.doc.recompute()
        self.assertIsOwner(p1)
        self.assertAlmostEqual(self.volume("A"), 1000 + 108, places=3)
        self.assertAlmostEqual(self.volume("B"), 1000 + 108, places=3)
        self.assertOneSolid("A")
        self.assertOneSolid("B")

    # ------------------------------------------------------------------------------- failure
    def testFailedOwnerContributesNothing(self):
        """Onshape F1: an Up to next that fails contributes nothing; a later owner on the same
        part computes against the state before it; only the failed one's steps fail."""
        f1 = self.cutOwner("F1", Length=3)
        f2 = self.cutOwner("F2", scope=("A",), rects=((60, 2, 66, 8),), Type="UpToFirst")
        f3 = self.cutOwner("F3", scope=("A",), rects=((1, 1, 3, 3),), Length=2)
        self.doc.recompute()
        self.assertTrue(f1.isValid(), f1.getStatusString())
        self.assertFalse(f2.isValid())
        self.assertIn("meets no part ahead", f2.getStatusString())
        self.assertFalse(self.step(f2, "A").isValid())
        self.assertTrue(f3.isValid(), f3.getStatusString())
        self.assertTrue(self.step(f3, "A").isValid(), self.step(f3, "A").getStatusString())
        expected = self.partBox(0).cut(box(5, 2, 7, 25, 8, 10)).cut(box(1, 1, 8, 3, 3, 10))
        self.assertVolume("A", expected.Volume)
        self.assertAlmostEqual(self.volume("A"), 1000 - 90 - 8, places=3)
        self.assertAlmostEqual(self.volume("B"), 1000 - 90, places=3)
        self.assertOneSolid("A")

    # ------------------------------------------------------------------------------- up to a face of the own part
    # ops#846 (notes/owner-upto-face.md). On A (10 x 10 x 10, V 1000): Step, a Pad owner 4 wide
    # (x 6..10, y 0..10) and hs tall on A's top; Boss, a Pad owner on a circle r 1 at (2, 5) on
    # A's top, up to Step's top face, which doesn't lie over the circle (Onshape UT1: the face's
    # plane is extended). V = 1000 + 40 hs + pi hs.
    def stepAndBoss(self, hs=4.0):
        stepSk = studioSketch(self.doc, self.studio, "StepSk", ((6, 0, 10, 10),), z=10)
        step = makeOwner(self.doc, self.studio, "Pad", "Step", stepSk, ("A",), Length=hs)
        self.doc.recompute()
        made = self.step(step, "A")
        top = faceAt(made, 10 + hs)
        self.assertIsNotNone(top)
        bossSk = studioSketch(self.doc, self.studio, "BossSk", z=10, circles=((2, 5, 1),))
        boss = makeOwner(self.doc, self.studio, "Pad", "Boss", bossSk, ("A",), Type="UpToFace")
        boss.UpToFace = (made, [top])
        self.doc.recompute()
        return step, boss

    def assertStepAndBoss(self, hs):
        self.assertVolume("A", 1000 + 40 * hs + math.pi * hs)
        self.assertEqual([o.Name for o in self.doc.Objects if "Touched" in o.State], [])
        self.assertEqual([o.Name for o in self.doc.Objects if not o.isValid()], [])

    def testUpToFaceOntoTheOwnPartFollowsTheFace(self):
        """The link on the part's feature before the owner (what the task panel stores): every
        edit of the face's maker shows after one recompute, nothing stays touched or goes red."""
        step, boss = self.stepAndBoss()
        self.assertIsOwner(boss)
        self.assertStepAndBoss(4)
        sketch = self.doc.getObject("StepSk")
        for hs, x in ((4, 1), (2, 1), (7, 1), (4, 0)):  # the face moves sideways, down, up, back
            step.Length = hs
            sketch.Placement = App.Placement(V(x, 0, 10), App.Rotation())
            self.doc.recompute()
            self.assertStepAndBoss(hs)

    def testUpToFaceOntoTheOwnPartWithItsMakerSuppressed(self):
        """Onshape UT3: the face's maker suppressed, the boss fails and adds nothing; unsuppressed,
        everything is back with no further edit."""
        step, boss = self.stepAndBoss()
        PartDesign.studioSuppress(step, True)
        self.doc.recompute()
        self.assertFalse(boss.isValid())
        self.assertVolume("A", 1000)
        PartDesign.studioSuppress(step, False)
        self.doc.recompute()
        self.assertStepAndBoss(4)

    def testAnOwnerLinkingItsOwnPartIsRefused(self):
        """A link only a script can write, to the part itself, to the owner's own step or to a
        later feature of the part, is a dependency cycle: the owner fails and says what to link."""
        step, boss = self.stepAndBoss()
        a = self.doc.getObject("A")
        later = self.cutOwner("Later", scope=("A",), rects=((1, 8, 2, 9),), Length=1)
        self.doc.recompute()
        for target in (a, self.step(boss, "A"), self.step(later, "A")):
            with self.subTest(target=target.Name):
                boss.UpToFace = (target, [faceAt(target, 14)])
                self.doc.recompute()
                self.assertFalse(boss.isValid(), "a link to " + target.Name + " was computed")
                self.assertIn("UpToFace", boss.getStatusString())
                self.assertIn(target.Label, boss.getStatusString())
        boss.UpToFace = (self.step(step, "A"), [faceAt(self.step(step, "A"), 14)])
        self.doc.recompute()
        self.assertTrue(boss.isValid(), boss.getStatusString())
        self.assertVolume("A", 1000 + 40 * 4 + math.pi * 4 - 1)

    def testUpToFaceFollowsADraftInsertedBeforeTheOwner(self):
        """Onshape UT5 (ops#848): the face is read as the part has it at the owner. A Draft that
        tilts Step's top about its x = 6 edge sits between Step and Boss, whose link still names
        the face on Step: the boss ends on the tilted face's plane, pi (z(2, 5) - 10) with r 1."""
        step, boss = self.stepAndBoss()
        a = self.doc.getObject("A")
        made = self.step(step, "A")
        side = next(
            f"Face{i}"
            for i, f in enumerate(made.Shape.Faces, 1)
            if abs(f.normalAt(0, 0).x + 1) < 1e-9 and abs(f.CenterOfMass.x - 6) < 1e-6
        )
        edge = next(
            f"Edge{i}"
            for i, e in enumerate(made.Shape.Edges, 1)
            if len(e.Vertexes) == 2
            and abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) > 1
            and abs(e.Vertexes[0].Point.y) < 1e-6 and abs(e.Vertexes[1].Point.y) < 1e-6
            and abs(e.Vertexes[0].Point.z - 14) < 1e-6 and abs(e.Vertexes[1].Point.z - 14) < 1e-6
        )
        draft = a.newObject("PartDesign::Draft", "Draft")
        draft.Base = (made, [faceAt(made, 14)])
        draft.Angle = 10
        draft.NeutralPlane = (made, [side])
        draft.PullDirection = (made, [edge])
        self.doc.openTransaction("adopt")
        PartDesign.studioReconcile(studioList(self.doc))
        PartDesign.studioMove(draft, [o.Name for o in studioList(self.doc).Entries].index("Boss"))
        self.doc.commitTransaction()
        self.doc.recompute()
        entries = [o.Name for o in studioList(self.doc).Entries]
        self.assertLess(entries.index("Draft"), entries.index("Boss"))
        self.assertTrue(draft.isValid(), draft.getStatusString())
        self.assertIs(boss.UpToFace[0], made)
        tilted = [
            f for f in draft.Shape.Faces
            if 0.01 < abs(f.normalAt(0, 0).x) < 0.99 and f.normalAt(0, 0).z > 0.5
        ]
        self.assertEqual(len(tilted), 1, "the Draft tilted no face")
        n, p = tilted[0].normalAt(0, 0), tilted[0].CenterOfMass
        z = p.z - (n.x * (2 - p.x) + n.y * (5 - p.y)) / n.z  # its plane over the boss's centre
        self.assertGreater(abs(z - 14), 0.3)
        self.assertTrue(boss.isValid(), boss.getStatusString())
        self.assertAlmostEqual(boss.AddSubShape.Volume, math.pi * (z - 10), places=3)
        self.assertEqual([o.Name for o in self.doc.Objects if "Touched" in o.State], [])
        # The Draft's angle changes: the boss follows in the same recompute
        draft.Angle = 5
        self.doc.recompute()
        n, p = [
            (f.normalAt(0, 0), f.CenterOfMass) for f in draft.Shape.Faces
            if 0.01 < abs(f.normalAt(0, 0).x) < 0.99 and f.normalAt(0, 0).z > 0.5
        ][0]
        z = p.z - (n.x * (2 - p.x) + n.y * (5 - p.y)) / n.z
        self.assertAlmostEqual(boss.AddSubShape.Volume, math.pi * (z - 10), places=3)

    # More of ops#848, review round 3. draftBefore() puts features between Step and Boss, whose link
    # stays on Step's top face; tiltedTopAt() is the tilted face's plane height over a point.
    def draftBefore(self, between=()):
        """Step and Boss, then `between` (callables making Body members of A from Step's step)
        and a 10 degree Draft of the top about its x = 6 edge, all moved before Boss."""
        step, boss = self.stepAndBoss()
        a = self.doc.getObject("A")
        made = self.step(step, "A")
        last = made
        added = []
        for make in between:
            last = make(a, last)
            profile = getattr(last, "Profile", None)
            if profile and profile[0] in a.Group:
                added.append(profile[0])  # its sketch goes first (ops#863)
            added.append(last)
            self.doc.recompute()
        side = next(
            f"Face{i}"
            for i, f in enumerate(last.Shape.Faces, 1)
            if abs(f.normalAt(0, 0).x + 1) < 1e-9 and abs(f.CenterOfMass.x - 6) < 1e-6
        )
        edge = next(
            f"Edge{i}"
            for i, e in enumerate(last.Shape.Edges, 1)
            if len(e.Vertexes) == 2
            and abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) > 1
            and abs(e.Vertexes[0].Point.y) < 1e-6 and abs(e.Vertexes[1].Point.y) < 1e-6
            and abs(e.Vertexes[0].Point.z - 14) < 1e-6 and abs(e.Vertexes[1].Point.z - 14) < 1e-6
        )
        tops = [
            f"Face{i}"
            for i, f in enumerate(last.Shape.Faces, 1)
            if abs(f.normalAt(0, 0).z - 1) < 1e-9 and abs(f.CenterOfMass.z - 14) < 1e-6
        ]
        draft = a.newObject("PartDesign::Draft", "Draft")
        draft.Base = (last, [tops[0]])
        draft.Angle = 10
        draft.NeutralPlane = (last, [side])
        draft.PullDirection = (last, [edge])
        added.append(draft)
        self.doc.openTransaction("adopt")
        PartDesign.studioReconcile(studioList(self.doc))
        for obj in added:
            entries = [o.Name for o in studioList(self.doc).Entries]
            PartDesign.studioMove(obj, entries.index("Boss"))
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertTrue(draft.isValid(), draft.getStatusString())
        self.assertIs(boss.UpToFace[0], made)
        return boss, draft

    def tiltedTopAt(self, draft, x, y):
        tilted = [
            f for f in draft.Shape.Faces
            if 0.01 < abs(f.normalAt(0, 0).x) < 0.99 and f.normalAt(0, 0).z > 0.5
        ]
        self.assertEqual(len(tilted), 1, "the Draft tilted no face, or several")
        n, p = tilted[0].normalAt(0, 0), tilted[0].CenterOfMass
        return p.z - (n.x * (x - p.x) + n.y * (y - p.y)) / n.z

    def testUpToFaceFollowsADraftOfAnEllipseProfile(self):
        """A profile with an edge that is no line or circle takes the blind-side path
        (upToPlaneForBlindSide): it reads the same face, so the boss (an ellipse 1.5 x 1 at
        (2, 5)) ends on the tilted plane too, 1.5 pi (z(2, 5) - 10)."""
        boss, draft = self.draftBefore()
        sk = self.doc.getObject("BossSk")
        sk.delGeometry(0)
        sk.addGeometry(Part.Ellipse(V(2, 5, 0), 1.5, 1.0))
        self.doc.recompute()
        z = self.tiltedTopAt(draft, 2, 5)
        self.assertTrue(boss.isValid(), boss.getStatusString())
        self.assertAlmostEqual(boss.AddSubShape.Volume, 1.5 * math.pi * (z - 10), places=3)

    def testUpToFaceIsNotAThicknesssInnerFace(self):
        """A Thickness between Step and the Draft makes an inner face from the top face, facing
        the other way: the boss goes up to the tilted outer face, never to the inner one."""

        def thickness(a, last):
            thick = a.newObject("PartDesign::Thickness", "Thick")
            thick.Base = (last, [faceAt(last, 0, -1)])
            thick.Value = 1
            thick.Reversed = True
            return thick

        boss, draft = self.draftBefore((thickness,))
        z = self.tiltedTopAt(draft, 2, 5)
        self.assertTrue(boss.isValid(), boss.getStatusString())
        self.assertAlmostEqual(boss.AddSubShape.Volume, math.pi * (z - 10), places=3)

    def testUpToFaceSplitIntoDifferentFacesFails(self):
        """A slot splits the top face in two and the Draft tilts one piece: neither is the face
        (Onshape would hold both, UT2, on two planes): the boss fails and says so."""

        def slot(a, last):
            pocket = a.newObject("PartDesign::Pocket", "Slot")
            pocket.Profile = sketch(a, "SlotSk", xyPlane(a), (7.5, -1, 8.5, 11), z=14)
            pocket.Length = 2
            return pocket

        boss, draft = self.draftBefore((slot,))
        self.assertFalse(boss.isValid())
        self.assertIn("different faces", boss.getStatusString())

    # ops#848 review of feb29dff80: pieces of one face, curved faces, an outward Thickness.
    def membersBefore(self, boss, between):
        """`between` (callables making Body members of A from the last one, starting at the
        feature boss links) moved before boss; boss's link stays where it was."""
        a = self.doc.getObject("A")
        last = boss.UpToFace[0]
        added = []
        for make in between:
            last = make(a, last)
            profile = getattr(last, "Profile", None)
            if profile and profile[0] in a.Group:
                added.append(profile[0])  # its sketch goes first
            added.append(last)
            self.doc.recompute()
        self.doc.openTransaction("adopt")
        PartDesign.studioReconcile(studioList(self.doc))
        for obj in added:
            entries = [o.Name for o in studioList(self.doc).Entries]
            PartDesign.studioMove(obj, entries.index(boss.Name))
        self.doc.commitTransaction()
        self.doc.recompute()
        for obj in added:
            self.assertTrue(obj.isValid(), obj.getStatusString())
        return added

    @staticmethod
    def slotAcross(rect, z, length):
        def slot(a, last):
            pocket = a.newObject("PartDesign::Pocket", "Slot")
            pocket.Profile = sketch(a, "SlotSk", xyPlane(a), rect, z=z)
            pocket.Length = length
            return pocket

        return slot

    def testUpToFaceSplitIntoCoplanarPiecesIsTheFace(self):
        """A slot x 7.5..8.5 splits Step's top in two, both on z = 14 (Onshape UT2 keeps both):
        the boss still ends on z = 14, pi 4."""
        _, boss = self.stepAndBoss()
        self.membersBefore(boss, (self.slotAcross((7.5, -1, 8.5, 11), 14, 2),))
        self.assertTrue(boss.isValid(), boss.getStatusString())
        self.assertAlmostEqual(boss.AddSubShape.Volume, math.pi * 4, places=3)

    def cylinderAndBoss(self):
        """Step, a Pad owner on A of the circle r 2 about the line x = 8, z = 10 along y (0..10),
        and Boss, a circle r 0.5 at (8, 3) on A's top padded up to Step's cylinder face: its tool
        is the boss cylinder within the step's, from z = 10."""
        stepSk = studioSketch(self.doc, self.studio, "StepSk", circles=((8, 10, 2),))
        stepSk.Placement = App.Placement(V(0, 10, 0), App.Rotation(V(1, 0, 0), 90))
        step = makeOwner(self.doc, self.studio, "Pad", "Step", stepSk, ("A",), Length=10)
        self.doc.recompute()
        self.assertTrue(step.isValid(), step.getStatusString())
        made = self.step(step, "A")
        cyl = next(
            f"Face{i}" for i, f in enumerate(made.Shape.Faces, 1)
            if f.Surface.__class__.__name__ == "Cylinder"
        )  # fmt: skip
        bossSk = studioSketch(self.doc, self.studio, "BossSk", z=10, circles=((8, 3, 0.5),))
        boss = makeOwner(self.doc, self.studio, "Pad", "Boss", bossSk, ("A",), Type="UpToFace")
        boss.UpToFace = (made, [cyl])
        self.doc.recompute()
        tool = Part.makeCylinder(0.5, 5, V(8, 3, 10)).common(
            Part.makeCylinder(2, 10, V(8, 10, 10), V(0, -1, 0))
        )
        return boss, tool.Volume

    def testUpToCylinderFace(self):
        boss, tool = self.cylinderAndBoss()
        self.assertTrue(boss.isValid(), boss.getStatusString())
        self.assertAlmostEqual(boss.AddSubShape.Volume, tool, places=3)

    def testUpToCylinderFaceSplitByASlotIsTheFace(self):
        """A slot y 7..7.5 through the step's cylinder splits its face in two pieces of one
        cylinder: they are the face still, and the boss (under the piece y < 7) ends on it."""
        boss, tool = self.cylinderAndBoss()
        self.membersBefore(boss, (self.slotAcross((5, 7, 11, 7.5), 14, 4.5),))
        made = self.doc.getObject("Slot")
        pieces = [f for f in made.Shape.Faces if f.Surface.__class__.__name__ == "Cylinder"]
        self.assertEqual(len(pieces), 2, "the slot split no cylinder face")
        self.assertTrue(boss.isValid(), boss.getStatusString())
        self.assertAlmostEqual(boss.AddSubShape.Volume, tool, places=3)

    def testUpToCylinderFaceSplitBossUnderEitherPiece(self):
        """The boss under the second piece, or across the split: the face is still the cylinder."""
        for slot, centre in (((5, 7, 11, 7.5), (8, 9)), ((5, 7, 11, 7.5), (8, 7.25)),
                             ((5, 2, 11, 2.5), (8, 3))):
            with self.subTest(slot=slot, centre=centre):
                self.tearDown()
                self.setUp()
                boss, tool = self.cylinderAndBoss()
                sk = self.doc.getObject("BossSk")
                sk.delGeometry(0)
                sk.addGeometry(Part.Circle(V(*centre, 0), V(0, 0, 1), 0.5))
                self.membersBefore(boss, (self.slotAcross(slot, 14, 4.5),))
                tool = Part.makeCylinder(0.5, 5, V(*centre, 10)).common(
                    Part.makeCylinder(2, 10, V(8, 10, 10), V(0, -1, 0))
                ).Volume
                self.assertTrue(boss.isValid(), boss.getStatusString())
                self.assertAlmostEqual(boss.AddSubShape.Volume, tool, places=3)

    def coneAndBoss(self, centre, radius):
        """Step, a tapered Pad on A (circle r 2 at (7, 5), 4 tall, taper -10, its side one cone
        all round), and Boss, a circle at centre on A's top up to that cone; the boss's tool
        within the cone as it was."""
        stepSk = studioSketch(self.doc, self.studio, "StepSk", z=10, circles=((7, 5, 2),))
        step = makeOwner(
            self.doc, self.studio, "Pad", "Step", stepSk, ("A",), Length=4, TaperAngle=-10
        )
        self.doc.recompute()
        made = self.step(step, "A")
        cone = next(
            f"Face{i}" for i, f in enumerate(made.Shape.Faces, 1)
            if f.Surface.__class__.__name__ == "Cone"
        )  # fmt: skip
        bossSk = studioSketch(self.doc, self.studio, "BossSk", z=10, circles=((*centre, radius),))
        boss = makeOwner(self.doc, self.studio, "Pad", "Boss", bossSk, ("A",), Type="UpToFace")
        boss.UpToFace = (made, [cone])
        self.doc.recompute()
        top = 2 - 4 * math.tan(math.radians(10))
        tool = Part.makeCylinder(radius, 5, V(*centre, 10)).common(
            Part.makeCone(2, top, 4, V(7, 5, 10))
        ).Volume
        return boss, tool

    def testUpToConeFaceSplitThroughItsSeam(self):
        """A slot y 4.9..5.1 through the cone splits its side in two: a boss under a piece, or
        over the gap the built face covers, ends on the cone as before; over the other gap (the
        built face's seam) it may fail, loudly, but never ends elsewhere."""
        for centre in ((5.4, 5), (8.6, 5), (7, 6.6), (7, 3.4)):
            with self.subTest(centre=centre):
                self.tearDown()
                self.setUp()
                boss, tool = self.coneAndBoss(centre, 0.2)
                self.assertTrue(boss.isValid(), boss.getStatusString())
                self.assertAlmostEqual(boss.AddSubShape.Volume, tool, places=3)
                self.membersBefore(boss, (self.slotAcross((4, 4.9, 10, 5.1), 14, 4),))
                if centre[1] == 5 and not boss.isValid():
                    continue  # over a gap: loud
                self.assertTrue(boss.isValid(), boss.getStatusString())
                self.assertAlmostEqual(boss.AddSubShape.Volume, tool, places=3)

    def testUpToConeFaceSplitAndShortenedGoesToTheWholeCone(self):
        """A pocket lowers the part's top to z 12.5 and a slot splits the cone: a boss that met
        the cone near z 13 still ends on the cone extended around, as Onshape builds it
        (orc1125c, RB34; ops#848 had refused it)."""
        for between in (
            (self.slotAcross((4, 2, 10, 8), 14, 1.5),),
            (self.slotAcross((4, 2, 10, 8), 14, 1.5), self.slotAcross((4, 4.9, 10, 5.1), 14, 4)),
        ):
            with self.subTest(features=len(between)):
                self.tearDown()
                self.setUp()
                boss, tool = self.coneAndBoss((7, 6.47), 0.1)
                self.assertTrue(boss.isValid(), boss.getStatusString())
                self.membersBefore(boss, between)
                self.assertTrue(boss.isValid(), boss.getStatusString())
                self.assertAlmostEqual(boss.AddSubShape.Volume, tool, places=3)

    def testUpToConeFaceWithAWedgeRemovedGoesToTheWholeCone(self):
        """A pocket x 4..6.5, y 4..6 cuts a wedge out of the cone's -x side, where its seam may
        lie: a boss in the wedge ends on the cone extended around, V 0.282834 in Onshape
        (orc1125c, RB34; ops#848 had refused it); one under what is left ends on the cone."""
        for centre in ((5.4, 5), (7, 3.4), (8.6, 5)):
            with self.subTest(centre=centre):
                self.tearDown()
                self.setUp()
                boss, tool = self.coneAndBoss(centre, 0.2)
                self.assertTrue(boss.isValid(), boss.getStatusString())
                self.membersBefore(boss, (self.slotAcross((4, 4, 6.5, 6), 14, 4),))
                self.assertTrue(boss.isValid(), boss.getStatusString())
                self.assertAlmostEqual(boss.AddSubShape.Volume, tool, places=3)

    def testUpToFaceAfterAnOutwardThicknessWithItsOuterFaceRemoved(self):
        """An outward Thickness, then a pocket z 14.5..15 over the whole top: nothing faces as
        picked where Step's top was, only the cavity's ceiling facing down: the boss fails."""

        def thickness(a, last):
            thick = a.newObject("PartDesign::Thickness", "Thick")
            thick.Base = (last, [faceAt(last, 0, -1)])
            thick.Value = 1
            thick.Reversed = False
            return thick

        _, boss = self.stepAndBoss()
        self.membersBefore(boss, (thickness, self.slotAcross((4, -2, 12, 12), 15, 0.5)))
        self.assertFalse(boss.isValid())
        self.assertIn("faces the other way", boss.getStatusString())

    def testUpToFaceAfterAnOutwardThickness(self):
        """An outward Thickness of A (Reversed False, no Draft) between Step and Boss: Step's top
        is the cavity's ceiling at z = 14, facing down, and the outer top z = 15 faces as picked:
        the boss goes up to z = 15, pi 5."""

        def thickness(a, last):
            thick = a.newObject("PartDesign::Thickness", "Thick")
            thick.Base = (last, [faceAt(last, 0, -1)])
            thick.Value = 1
            thick.Reversed = False
            return thick

        _, boss = self.stepAndBoss()
        self.membersBefore(boss, (thickness,))
        self.assertTrue(boss.isValid(), boss.getStatusString())
        self.assertAlmostEqual(boss.AddSubShape.Volume, math.pi * 5, places=3)

    # A whole part as the stop (ops#846), TestOnshapeEndTypes' ring in a studio: Ring, a Revolution
    # owner on A, revolves the rectangle x 2..5, z 0..10 of the XZ plane about Z up to part W (the
    # box x -10..0, y 0..10, z -5..15): counterclockwise W's face x = 0 comes first, at 90 degrees,
    # so its tool is (pi / 2)(5^2 - 2^2) 10 / 2 = 52.5 pi. Cut, a later Pocket owner on W, takes
    # away all of W within reach (y < 6): Ring is before it and still stops at 90 degrees (Onshape
    # reads a part as it is at the feature).
    def ringAndCut(self, kind="Revolution", profile=(2, 0, 5, 10)):
        doc, studio = floatingStudio("O8Ring", (("A", 0, 0, 10), ("W", -10, -5, 20)))
        w = doc.getObject("W")
        ringSk = studioSketch(doc, studio, "RingSk", (profile,))
        ringSk.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 90))
        axis = [o for o in studio.Origin.OutList if getattr(o, "Role", "") == "Z_Axis"][0]
        ring = makeOwner(
            doc, studio, kind, "Ring", ringSk, ("A",),
            ReferenceAxis=(axis, [""]), Type="UpToShape", UpToFace=(w, [""]),
        )  # fmt: skip
        doc.recompute()
        cutSk = studioSketch(doc, studio, "CutSk", ((-11, -1, 1, 6),), z=15)
        makeOwner(doc, studio, "Pocket", "Cut", cutSk, ("W",), Length=20)
        doc.recompute()
        return doc, ring, w

    def assertRing(self, doc, ring, tool=52.5 * math.pi):
        self.assertTrue(ring.isValid(), ring.getStatusString())
        self.assertAlmostEqual(ring.AddSubShape.Volume, tool, places=3)
        self.assertEqual([o.Name for o in doc.Objects if "Touched" in o.State], [])

    def testAWholePartLinkIsReadBeforeTheOwner(self):
        """The link is written to the part's last solid before the owner, and a later feature of
        the target part doesn't move the stop."""
        doc, ring, w = self.ringAndCut()
        self.assertVolume("W", 2000 - 10 * 6 * 20, doc)
        self.assertEqual(ring.UpToFace[0].Name, "WPad")
        self.assertRing(doc, ring)
        # A script's link to the Body, before any list edit: read at the owner's place all the same
        ring.UpToFace = (w, [""])
        doc.recompute()
        self.assertRing(doc, ring)

    def testAWholePartLinkFollowsAReorderAndADelete(self):
        """The link names the part, not the feature it is written to: the owner moves below the
        target part's later feature and reads the part with it (W is out of reach then: the ring
        fails, as it must), moves back, and survives the delete of the feature it was written to."""
        doc, ring, w = self.ringAndCut()
        cut = doc.getObject("Cut")
        entries = lambda: [o.Name for o in studioList(doc).Entries]  # noqa: E731
        doc.openTransaction("down")
        PartDesign.studioMove(ring, len(entries()) - 1)
        doc.commitTransaction()
        doc.recompute()
        self.assertLess(entries().index("Cut"), entries().index("Ring"))
        self.assertIs(ring.UpToFace[0], self.step(cut, "W", doc))
        self.assertFalse(ring.isValid())
        doc.openTransaction("delete")
        doc.removeObject("Cut")
        doc.commitTransaction()
        doc.recompute()
        self.assertEqual(ring.UpToFace[0].Name, "WPad")
        self.assertRing(doc, ring)
        # Above the part's first solid there is no part to stop at: it runs again and fails
        doc.openTransaction("up")
        PartDesign.studioMove(ring, entries().index("WPad"))
        doc.commitTransaction()
        doc.recompute()
        self.assertFalse(ring.isValid())
        self.assertIn("no solid before", ring.getStatusString())

    def testAWholePartLinkToAPlacedPart(self):
        """The part's placement counts whichever object the link names: W turned -30 degrees about
        Z meets the ring at 60 degrees (35 pi), before and after reconcile writes the link."""
        doc, ring, w = self.ringAndCut()
        w.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), -30))
        for link in (w, doc.getObject("WPad")):
            ring.UpToFace = (link, [""])
            doc.recompute()
            self.assertTrue(ring.isValid(), ring.getStatusString())
            self.assertAlmostEqual(ring.AddSubShape.Volume, 35 * math.pi, places=3, msg=link.Name)

    def testAWholePartLinkToAPartEnteringTheScopeMakesNoCycle(self):
        """The part linked whole joins the owner's scope (a Groove: it gets a step in W, so a link
        to W's Body would be a cycle): the link names W's solid before the owner, nothing stays
        touched, and A loses the quarter ring z 2..8, (pi / 4)(5^2 - 2^2) 6 = 31.5 pi."""
        doc, ring, w = self.ringAndCut("Groove", (2, 2, 5, 8))
        ring.UpToFace = (w, [""])
        doc.openTransaction("scope")
        PartDesign.studioSetScopeIds(ring, ["A", "W"])
        doc.commitTransaction()
        doc.recompute()
        self.assertIsNotNone(self.step(ring, "W", doc))
        self.assertEqual(ring.UpToFace[0].Name, "WPad")
        self.assertRing(doc, ring, 31.5 * math.pi)
        self.assertVolume("A", 1000 - 31.5 * math.pi, doc)

    # ------------------------------------------------------------------------------- edits
    def testEditUndoRedoSaveReopen(self):
        """An edit of the owner drives its steps; undo, redo, save and reopen keep it so."""
        f1 = self.cutOwner(Length=3)
        self.doc.recompute()
        cut = lambda depth: 1000 - 5 * 6 * depth  # noqa: E731
        self.doc.openTransaction("depth")
        f1.Length = 4
        self.doc.commitTransaction()
        self.doc.recompute()
        for p in "AB":
            self.assertAlmostEqual(self.volume(p), cut(4), places=3)
        self.doc.undo()
        self.doc.recompute()
        for p in "AB":
            self.assertAlmostEqual(self.volume(p), cut(3), places=3)
        self.doc.redo()
        self.doc.recompute()
        for p in "AB":
            self.assertAlmostEqual(self.volume(p), cut(4), places=3)

        self.dir = tempfile.mkdtemp(prefix="studioowner")
        path = os.path.join(self.dir, "TestStudioOwnerSaved.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        self.doc.UndoMode = 1
        self.doc.recompute()
        f1 = self.doc.getObject("F1")
        self.assertEqual(PartDesign.studioScopeIds(f1), ["A", "B"])
        self.assertTrue(f1.Shape.isNull())
        for p in "AB":
            self.assertAlmostEqual(self.volume(p), cut(4), places=3)
        # A full recompute, then an edit after the reopen still drives both steps
        for obj in self.doc.Objects:
            obj.touch()
        self.doc.recompute()
        for p in "AB":
            self.assertAlmostEqual(self.volume(p), cut(4), places=3)
        self.doc.openTransaction("depth")
        f1.Length = 5
        self.doc.commitTransaction()
        self.doc.recompute()
        for p in "AB":
            self.assertAlmostEqual(self.volume(p), cut(5), places=3)
        self.assertVolume("C", 1000)


if __name__ == "__main__":
    unittest.main()
