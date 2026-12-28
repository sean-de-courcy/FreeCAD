# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1568: a reference to one piece of a split face, when an edit takes the other piece away.

A square frame, half sizes 50 and 30, 20 high; a square ring groove, half sizes 45 and 35, 5 deep, in
its top. The top is two rings, a reader on each. The last piece left always gets the undivided face's
name, whichever piece it is: the reader of the ring that stays has to stay on it, without a warning,
and the reader of the ring that is gone has to break, also where the other ring grows over its place.

The frame is a Pad, a plain solid in a Body (as an import gives it), a cut of Part boxes, or such a cut
in a Body, where a sketch cuts the groove.

Designed geometry only.
"""

import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint


class TestPieceOfASplitFace(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SplitFace")
        self.doc.HistoryAlgorithm = "V2"

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # the models -----------------------------------------------------------------------------------
    def square(self, sketch, half, name):
        n = sketch.GeometryCount
        p = [V(-half, -half), V(half, -half), V(half, half), V(-half, half)]
        sketch.addGeometry([Part.LineSegment(p[i], p[(i + 1) % 4]) for i in range(4)], False)
        sketch.addConstraint(
            [C("Coincident", n + i, 2, n + (i + 1) % 4, 1) for i in range(4)]
            + [C("Horizontal", n), C("Vertical", n + 1), C("Horizontal", n + 2), C("Vertical", n + 3)]
            + [C("Symmetric", n, 1, n + 1, 2, -1, 1), C("Equal", n, n + 1)]
        )
        sketch.renameConstraint(sketch.addConstraint(C("Distance", n, 2 * half)), name)

    def groove(self, body):
        sketch = body.newObject("Sketcher::SketchObject", "Ring")
        sketch.Placement.Base = V(0, 0, 20)
        self.square(sketch, 45, "wide")
        self.square(sketch, 35, "narrow")
        pocket = body.newObject("PartDesign::Pocket", "Groove")
        pocket.Profile, pocket.Length = sketch, 5

    def pad(self):
        body = self.doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Frame")
        self.square(sketch, 50, "outside")
        self.square(sketch, 30, "inside")
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = sketch, 20
        self.groove(body)
        return body

    def plain(self):
        solid = self.doc.addObject("Part::Feature", "Import")
        solid.Shape = Part.makeBox(100, 100, 20, V(-50, -50, 0)).cut(
            Part.makeBox(60, 60, 22, V(-30, -30, -1))
        )
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = solid
        self.groove(body)
        return body

    def cutOfBoxes(self, cutName, base, tool):
        """A cut of two boxes, each its name, half size, bottom and height."""
        cut = self.doc.addObject("Part::Cut", cutName)
        made = []
        for name, half, z, height in (base, tool):
            box = self.doc.addObject("Part::Box", name)
            box.Placement.Base.z, box.Height = z, height
            self.size(name, half)
            made.append(box)
        cut.Base, cut.Tool, cut.Refine = made[0], made[1], False
        return cut

    def frameOfBoxes(self):
        return self.cutOfBoxes("FrameCut", ("outside", 50, 0, 20), ("inside", 30, -1, 22))

    def boxes(self):
        cut = self.doc.addObject("Part::Cut", "Cut")
        cut.Base = self.frameOfBoxes()
        cut.Tool = self.cutOfBoxes("Tool", ("wide", 45, 15, 10), ("narrow", 35, 14, 12))
        cut.Refine = False
        return cut

    def boxesInABody(self):
        frame = self.frameOfBoxes()
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = frame
        self.groove(body)
        return body

    def rim(self, half, edgeHalf):
        """The edges of the ring of that half size that lie on the square of the second."""
        shape = self.solid.Shape
        ring = shape.getElement(self.ring(half))
        wire = [w for w in ring.Wires if abs(w.BoundBox.XLength / 2 - edgeHalf) < 1e-6]
        self.assertEqual(len(wire), 1)
        return [
            i + 1 for i, e in enumerate(shape.Edges) if any(e.isSame(x) for x in wire[0].Edges)
        ]

    def size(self, name, half):
        box = self.doc.getObject(name)
        if box:
            box.Length = box.Width = 2 * half
            box.Placement.Base = V(-half, -half, box.Placement.Base.z)
        else:
            sketch = self.doc.Ring if name in ("wide", "narrow") else self.doc.Frame
            sketch.setDatum(name, App.Units.Quantity(f"{2 * half} mm"))

    def build(self, kind, link=False):
        self.solid = getattr(self, kind)()
        self.doc.recompute()
        target = self.solid
        if link:
            target = self.doc.addObject("App::Link", "Link")
            target.LinkedObject = self.solid
            self.doc.recompute()
        self.read(target)

    def read(self, target, outer=50, inner=35):
        for name, half in (("Outer", outer), ("Inner", inner)):
            reader = self.doc.addObject("App::FeaturePython", name)
            reader.addProperty("App::PropertyXLinkSub", "Ref")
            reader.Ref = (target, [self.ring(half)])
        self.doc.recompute()
        self.check(Outer=outer, Inner=inner)

    # what is read ---------------------------------------------------------------------------------
    def rings(self):
        """The faces in the frame's top, by half size."""
        return {
            round(f.BoundBox.XLength / 2, 6): f"Face{i + 1}"
            for i, f in enumerate(self.solid.Shape.Faces)
            if abs(f.BoundBox.ZMin - 20) < 1e-6 and abs(f.BoundBox.ZMax - 20) < 1e-6
        }

    def ring(self, half):
        return self.rings()[half]

    def edit(self, **sizes):
        for name, half in sizes.items():
            self.size(name, half)
        self.doc.recompute()
        self.assertTrue(self.solid.isValid())

    def check(self, warned=False, **readers):
        """Each reader is on the ring of that half size, or broken (None)."""
        rings = self.rings()
        for name, half in readers.items():
            reader = self.doc.getObject(name)
            sub = reader.Ref[1][0]
            with self.subTest(reader=name, expected=half):
                if half is None:
                    self.assertTrue(sub.startswith("?"), f"{sub}, rings {rings}")
                    continue
                self.assertEqual(sub, rings[half])
                if not warned:
                    rows = App.getReferenceReport(reader)
                    self.assertEqual([r["warning"] for r in rows if r["warning"]], [])

    # the tests ------------------------------------------------------------------------------------
    def testInnerRingGone(self):
        for kind in ("pad", "boxes"):
            with self.subTest(frame=kind):
                self.build(kind)
                self.edit(inside=40)
                self.check(Outer=50, Inner=None)
                self.edit(inside=30)
                self.check(Outer=50, Inner=35)
            self.tearDown()
            self.setUp()

    def testOuterRingGone(self):
        for kind in ("pad", "boxes"):
            with self.subTest(frame=kind):
                self.build(kind)
                self.edit(outside=42)
                self.check(Outer=None, Inner=35)
                self.edit(outside=50)
                self.check(Outer=50, Inner=35)
            self.tearDown()
            self.setUp()

    def testPlainSolid(self):
        self.build("plain")
        self.edit(wide=40, narrow=28)
        self.check(Outer=50, Inner=None)
        self.edit(wide=45, narrow=35)
        self.check(Outer=50, Inner=35)
        self.edit(wide=52, narrow=40)
        self.check(Outer=None, Inner=40)

    def testThroughALink(self):
        self.build("pad", link=True)
        self.edit(inside=40)
        self.check(Outer=50, Inner=None)

    def testTheRingThatStaysChangesToo(self):
        """Narrower than it was, wider, and off its old place."""
        for outside, inside, wide, narrow in ((48, 40, 45, 35), (60, 40, 48, 34), (65, 56, 60, 54)):
            with self.subTest(outside=outside):
                self.build("pad")
                self.edit(outside=outside, inside=inside, wide=wide, narrow=narrow)
                self.check(Outer=outside, Inner=None)
            self.tearDown()
            self.setUp()

    def testTheOtherRingGrowsOverThePlace(self):
        for kind in ("pad", "boxes"):
            with self.subTest(frame=kind):
                self.build(kind)
                self.edit(wide=20, narrow=12, inside=15)
                self.check(Outer=50)
                sub = self.doc.Inner.Ref[1][0]
                rows = App.getReferenceReport(self.doc.Inner)
                self.assertTrue(sub.startswith("?") or any(r["warning"] for r in rows), sub)
            self.tearDown()
            self.setUp()

    def testBackToAnotherSize(self):
        for kind in ("pad", "boxes"):
            with self.subTest(frame=kind):
                self.build(kind)
                self.edit(inside=40)
                self.edit(inside=33)
                self.check(Outer=50, Inner=35)
            self.tearDown()
            self.setUp()

    def testTwoEditsOnTheLastRing(self):
        self.build("pad")
        self.edit(inside=40)
        self.edit(inside=42, outside=55)
        self.check(Outer=55, Inner=None)
        self.edit(inside=30, outside=50)
        self.check(Outer=50, Inner=35)

    def testReopenedBetween(self):
        self.build("pad")
        self.edit(inside=40)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "rings.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.solid = self.doc.Body
            self.check(Outer=50, Inner=None)
            self.edit(inside=30)
            self.check(Outer=50, Inner=35)

    def testGrooveGone(self):
        """The face is whole again: both readers are on it. Without a warning, but for the inner ring
        of boxes, whose name lists no edge."""
        for kind in ("pad", "boxes"):
            with self.subTest(frame=kind):
                self.build(kind)
                self.edit(wide=70, narrow=60)
                self.check(Outer=50)
                self.check(warned=kind == "boxes", Inner=50)
                self.edit(wide=45, narrow=35)
                self.check(Outer=50, Inner=35)
            self.tearDown()
            self.setUp()

    def testBothRingsStay(self):
        """Red nowhere: an edit that leaves both rings."""
        for kind in ("pad", "boxes"):
            with self.subTest(frame=kind):
                self.build(kind)
                self.edit(outside=60, inside=33)
                self.check(Outer=60, Inner=35)
            self.tearDown()
            self.setUp()

    def testOneRingAloneThenTheOther(self):
        """One edit takes the ring that was left and brings the other back alone: the same name."""
        self.build("pad")
        self.edit(outside=42)
        self.check(Outer=None, Inner=35)
        self.edit(outside=50, inside=40)
        self.check(Outer=50, Inner=None)
        self.edit(inside=30)
        self.check(Outer=50, Inner=35)

    def testTheWholeFaceChanges(self):
        """Joined, then smaller: the readers stay on the whole face."""
        self.build("pad")
        self.edit(wide=70, narrow=60)
        self.edit(outside=48, inside=32)
        self.check(Outer=48, Inner=48)

    def testChamferOnTheGroovesRim(self):
        """The chamfer renames the four edges the groove gave the outer ring."""
        for sizes, outer in ((dict(inside=40), 50), (dict(inside=40, outside=60), 60)):
            with self.subTest(outer=outer):
                self.solid = self.pad()
                self.doc.recompute()
                edges = [f"Edge{i}" for i in self.rim(50, 45)]
                chamfer = self.solid.newObject("PartDesign::Chamfer", "Chamfer")
                chamfer.Base, chamfer.Size = (self.doc.Groove, edges), 1
                self.doc.recompute()
                self.read(self.solid)
                self.edit(**sizes)
                self.check(Outer=outer, Inner=None)
            self.tearDown()
            self.setUp()

    def testChamferOnTheOuterRim(self):
        """The chamfer renames all the edges the outer ring's name lists."""
        for sizes, outer in ((dict(inside=40), 49), (dict(inside=40, outside=60), 59)):
            with self.subTest(outer=outer):
                self.solid = self.boxes()
                self.doc.recompute()
                edges = self.rim(50, 50)
                chamfer = self.doc.addObject("Part::Chamfer", "Chamfer")
                chamfer.Base, chamfer.Edges = self.solid, [(i, 1.0, 1.0) for i in edges]
                self.solid = chamfer
                self.doc.recompute()
                self.read(chamfer, outer=49)
                self.edit(**sizes)
                self.check(Outer=outer, Inner=None)
            self.tearDown()
            self.setUp()

    def testBoxesInABody(self):
        """The inner ring's name lists the groove's edges only."""
        self.build("boxesInABody")
        self.edit(inside=40)
        self.check(Outer=50, Inner=None)
        self.edit(inside=30)
        self.check(Outer=50, Inner=35)
        self.edit(outside=42, inside=28)
        self.check(Outer=None, Inner=35)

    def testTheGroovesOuterSquareDeleted(self):
        """The groove becomes a pocket, its inner square now bounds the outer ring."""
        self.build("boxesInABody")
        self.doc.Ring.delGeometries([0, 1, 2, 3])
        self.edit()
        self.check(Outer=50)
        sub = self.doc.Inner.Ref[1][0]
        rows = App.getReferenceReport(self.doc.Inner)
        self.assertTrue(sub.startswith("?") or any(r["warning"] for r in rows), sub)

    def testTheGroovesSquaresSwapped(self):
        self.build("pad")
        self.edit(inside=40, wide=35, narrow=45)
        self.check(Outer=50, Inner=None)

    def testMirrored(self):
        body = self.pad()
        self.solid = self.doc.addObject("Part::Mirroring", "Mirrored")
        self.solid.Source, self.solid.Normal = body, V(1, 0, 0)
        self.doc.recompute()
        self.read(self.solid)
        self.edit(inside=40)
        self.check(Outer=50, Inner=None)
        self.edit(inside=30)
        self.check(Outer=50, Inner=35)

    def testUndoAndRedo(self):
        self.build("pad")
        self.doc.UndoMode = 1
        self.doc.openTransaction("opening")
        self.edit(inside=40)
        self.doc.commitTransaction()
        self.check(Outer=50, Inner=None)
        self.doc.undo()
        self.doc.recompute()
        self.check(Outer=50, Inner=35)
        self.doc.redo()
        self.check(Outer=50, Inner=None)  # redo itself, not the next solve
        self.doc.recompute()
        self.check(Outer=50, Inner=None)

    def testTwoRingsInOneList(self):
        self.build("pad")
        both = self.doc.addObject("App::FeaturePython", "Both")
        both.addProperty("App::PropertyXLinkSub", "Ref")
        both.Ref = (self.solid, [self.ring(50), self.ring(35)])
        self.doc.recompute()
        self.edit(inside=40)
        subs = both.Ref[1]
        self.assertEqual(len(subs), 2)
        self.assertEqual(subs[0], self.ring(50))
        self.assertTrue(subs[1].startswith("?"), subs)
        self.edit(inside=30)
        self.assertEqual(list(both.Ref[1]), [self.ring(50), self.ring(35)])

    def testBothRingsInOneListJoined(self):
        """A list that is rebuilt (PropertyLinkSub) keeps both references while the rings are one."""
        self.build("pad")
        both = self.doc.addObject("App::FeaturePython", "Both")
        both.addProperty("App::PropertyLinkSub", "Ref")
        both.Ref = (self.solid, [self.ring(50), self.ring(35)])
        self.doc.recompute()
        self.edit(wide=70, narrow=60)
        self.assertEqual(list(both.Ref[1]), [self.ring(50)] * 2)
        self.edit(wide=45, narrow=35)
        self.assertEqual(list(both.Ref[1]), [self.ring(50), self.ring(35)])

    def testJoinedAfterOneRingAlone(self):
        """The inner ring alone, then whole: its name lists the groove's edges only, all gone."""
        self.build("boxesInABody")
        self.edit(outside=42)
        self.check(Inner=35)
        self.edit(wide=70, narrow=60)
        self.check(Inner=42)

    def testTheOtherRingGrowsOverTheLastOne(self):
        """The inner ring alone, then the outer alone over its place: never without a warning."""
        self.build("boxesInABody")
        self.edit(outside=42)
        self.check(Inner=35)
        self.edit(outside=50, wide=20, narrow=12, inside=15)
        sub = self.doc.Inner.Ref[1][0]
        rows = App.getReferenceReport(self.doc.Inner)
        self.assertTrue(sub.startswith("?") or any(r["warning"] for r in rows), sub)

    def testTheGroovesOuterSquareDeletedOnATrimmedFrame(self):
        """A second cut makes the frame's outer sides: no edge of the ring left is the face's maker's."""
        frame = self.frameOfBoxes()
        ring = self.cutOfBoxes("Trim", ("beyond", 80, -2, 24), ("kept", 48, -3, 26))
        trimmed = self.doc.addObject("Part::Cut", "Trimmed")
        trimmed.Base, trimmed.Tool, trimmed.Refine = frame, ring, False
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = trimmed
        self.groove(body)
        self.solid = body
        self.doc.recompute()
        self.read(body, outer=48)
        self.doc.Ring.delGeometries([0, 1, 2, 3])
        self.edit()
        self.check(warned=True, Outer=48)
        sub = self.doc.Inner.Ref[1][0]
        rows = App.getReferenceReport(self.doc.Inner)
        self.assertTrue(sub.startswith("?") or any(r["warning"] for r in rows), sub)

    def solidMiddle(self, **sizes):
        """No opening: the inner piece is a full square. The groove's outer square is deleted."""
        block = self.doc.addObject("Part::Box", "outside")
        block.Height = 20
        self.size("outside", 50)
        ring = self.cutOfBoxes("Trim", ("beyond", 80, -2, 24), ("kept", 48, -3, 26))
        trimmed = self.doc.addObject("Part::Cut", "Trimmed")
        trimmed.Base, trimmed.Tool, trimmed.Refine = block, ring, False
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = trimmed
        self.groove(body)
        self.solid = body
        self.doc.recompute()
        self.read(body, outer=48)
        self.doc.Ring.delGeometries([0, 1, 2, 3])
        self.edit(**sizes)
        self.check(warned=True, Outer=48)
        sub = self.doc.Inner.Ref[1][0]
        rows = App.getReferenceReport(self.doc.Inner)
        self.assertTrue(sub.startswith("?") or any(r["warning"] for r in rows), sub)

    def testTheSameRoundASolidMiddle(self):
        """The ring left has its centre where the inner piece had its own."""
        self.solidMiddle()

    def testTheOtherRingGrowsOverASolidMiddle(self):
        """The ring left now covers most of the place of the inner piece."""
        self.solidMiddle(narrow=10)

    def testAHoleInTheJoinedFace(self):
        """The inner square joined into the whole face, which then gets a hole where its centre was."""
        block = self.doc.addObject("Part::Box", "outside")
        block.Height = 20
        self.size("outside", 50)
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = block
        self.groove(body)
        self.solid = body
        self.doc.recompute()
        self.read(body)
        self.edit(wide=70, narrow=60)
        self.check(warned=True, Outer=50, Inner=50)
        sketch = body.newObject("Sketcher::SketchObject", "Middle")
        sketch.Placement.Base = V(0, 0, 20)
        self.square(sketch, 10, "hole")
        pocket = body.newObject("PartDesign::Pocket", "Hole")
        pocket.Profile, pocket.Length = sketch, 5
        self.edit()
        self.check(warned=True, Outer=50, Inner=50)

    def testANotchThroughTheOuterRim(self):
        """A later cut renames the outer ring's edges; the ring that stays also grows."""
        for steps in ((dict(inside=40, outside=60),), (dict(inside=40), dict(outside=60))):
            with self.subTest(edits=len(steps)):
                base = self.boxes()
                corner = self.doc.addObject("Part::Box", "Corner")
                corner.Length = corner.Width = corner.Height = 6
                corner.Placement.Base = V(-3, -61, 16)
                notched = self.doc.addObject("Part::Cut", "Notched")
                notched.Base, notched.Tool, notched.Refine = base, corner, False
                self.solid = notched
                corner.Placement.Base.y = -52
                self.doc.recompute()
                self.read(notched)
                for step in steps:
                    if "outside" in step:
                        corner.Placement.Base.y = -62
                    self.edit(**step)
                self.check(Outer=60, Inner=None)
            self.tearDown()
            self.setUp()

    def testASketchOnTheRing(self):
        self.build("pad")
        sketch = self.doc.addObject("Sketcher::SketchObject", "OnTheRing")
        sketch.AttachmentSupport = [(self.solid, self.ring(50))]
        sketch.MapMode = "FlatFace"
        self.doc.recompute()
        self.edit(inside=40)
        self.assertTrue(sketch.isValid())
        self.assertEqual(sketch.AttachmentSupport[0][1][0], self.ring(50))
        self.edit(inside=30, outside=42)
        self.assertFalse(sketch.isValid())

    def testCopiedBetween(self):
        self.build("pad")
        self.edit(inside=40)
        self.doc.copyObject(self.solid, True)
        self.doc.recompute()
        self.edit(inside=30)
        self.check(Outer=50, Inner=35)
