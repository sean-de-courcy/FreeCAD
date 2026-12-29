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

    # pieces whose names list no edge: a Part boolean's (Part::Common, Part::Cut) ---------------------
    def flat(self, target, z):
        """The faces in that plane, from left to right, by their extent in x."""
        boxes = [(f.BoundBox, f"Face{i + 1}") for i, f in enumerate(target.Shape.Faces)]
        return [
            (name, round(b.XMin, 3), round(b.XMax, 3))
            for b, name in sorted(boxes, key=lambda x: x[0].XMin)
            if b.ZLength < 1e-6 and abs(b.ZMin - z) < 1e-6
        ]

    def lists(self, target, z):
        """Two features with every face in that plane in one list, and one feature for each face."""
        faces = [f[0] for f in self.flat(target, z)]
        self.readers = []
        for n, picked in enumerate([faces, faces] + [[f] for f in faces]):
            reader = self.doc.addObject("App::FeaturePython", f"List{n}")
            reader.addProperty("App::PropertyLinkSubList", "Refs")
            reader.Refs = [(target, picked)]
            self.readers.append((reader, [faces.index(f) for f in picked]))
        self.doc.recompute()

    def checkLists(self, target, z, quiet=True):
        """Every reader is on its own piece again."""
        faces = [f[0] for f in self.flat(target, z)]
        for reader, picks in self.readers:
            with self.subTest(reader=reader.Name):
                subs = [s for _, group in reader.Refs for s in group]
                self.assertEqual(subs, [faces[i] for i in picks])
                rows = App.getReferenceReport(reader)
                if quiet:
                    self.assertEqual([r["warning"] for r in rows if r["warning"]], [])

    def halfTube(self, inBody):
        """A tube, radii 30 and 20, within a slab: its end is two pieces while the slab is no wider
        than the opening, else one face."""
        for name, radius in (("Outside", 30), ("Opening", 20)):
            cylinder = self.doc.addObject("Part::Cylinder", name)
            cylinder.Radius, cylinder.Height = radius, 20
        tube = self.doc.addObject("Part::Cut", "Tube")
        tube.Base, tube.Tool = self.doc.Outside, self.doc.Opening
        slab = self.doc.addObject("Part::Box", "Slab")
        slab.Length, slab.Height = 80, 10
        common = self.doc.addObject("Part::Common", "Common")
        common.Base, common.Tool = tube, slab
        self.wide(18)
        if not inBody:
            return common
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = common
        self.doc.recompute()
        return body

    def wide(self, half):
        self.doc.Slab.Width = 2 * half
        self.doc.Slab.Placement.Base = V(-40, -half, 5)
        self.doc.recompute()

    def testPiecesWithoutMarksPartedAtAnotherSize(self):
        """The pieces join, and a later edit parts them at another size, then at the first one."""
        for inBody in (False, True):
            with self.subTest(inBody=inBody):
                target = self.halfTube(inBody)
                self.lists(target, 15)
                self.checkLists(target, 15)
                for half in (19.5, 19, 18):
                    self.wide(22)
                    self.assertEqual(len(self.flat(target, 15)), 1)
                    for reader, _ in self.readers:
                        self.assertEqual({s for _, g in reader.Refs for s in g}, {self.flat(target, 15)[0][0]})
                    self.wide(half)
                    self.assertEqual(len(self.flat(target, 15)), 2)
                    self.checkLists(target, 15)
            self.tearDown()
            self.setUp()

    def testPiecesWithoutMarksJoinedTwice(self):
        """Two edits while the pieces are one, reopened between: they part at another size."""
        self.lists(self.halfTube(False), 15)
        self.wide(22)
        self.wide(23)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "joined.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.readers = [(self.doc.getObject(f"List{n}"), p) for n, p in enumerate([[0, 1], [0, 1], [0], [1]])]
            self.wide(19)
            self.checkLists(self.doc.Common, 15)

    def movedHalfTube(self, framed):
        """The half tube, a reader on each piece; what follows moves the part in the same edit. A
        record on the part itself is in the part's own coordinates and has no frame: they stay as
        they are, whatever its Placement. One on a body's base feature has a frame, which moves."""
        self.halfTube(framed)
        common = self.doc.Common  # the body's base feature takes its Placement
        target = self.doc.Body.Group[0] if framed else common
        self.lists(target, 15)
        self.readers = self.readers[2:]
        common.Placement.Base.x = 100
        return target

    def warned(self, reader):
        return any(r["warning"] for r in App.getReferenceReport(reader))

    def testPiecesWithoutMarksJoinInAPartThatMoves(self):
        for framed in (False, True):
            with self.subTest(framed=framed):
                target = self.movedHalfTube(framed)
                self.wide(22)
                self.assertEqual(target.Placement.Base.x, 100)
                joined = self.flat(target, 15)
                self.assertEqual(len(joined), 1)
                for reader, _ in self.readers:
                    self.assertEqual(reader.Refs[0][1], (joined[0][0],))
                    self.assertTrue(self.warned(reader))
                self.wide(19)
                self.assertEqual(len(self.flat(target, 15)), 2)
                if framed:  # the place on record is the one before the move
                    self.checkNoneWrong(target, 15)
                else:
                    self.checkLists(target, 15)
            self.tearDown()
            self.setUp()

    def checkNoneWrong(self, target, z):
        """Every reader of one piece is on that piece, or it says that it is not."""
        faces = [f[0] for f in self.flat(target, z)]
        for reader, (pick,) in self.readers:
            with self.subTest(reader=reader.Name):
                (held,) = (s for _, group in reader.Refs for s in group)
                self.assertTrue(held == faces[pick] or self.told(reader), held)

    def told(self, reader):
        """The reader is broken or warned."""
        return reader.Refs[0][1][0].startswith("?") or self.warned(reader)

    def testPiecesWithoutMarksPartedElsewhere(self):
        """The pieces join, and the opening comes back across what was one of them: both new pieces
        may share its old place, and names without marks tell them only by an order."""
        for x, picked in ((20, 1), (-20, 0), (8, 1)):
            with self.subTest(x=x):
                common = self.halfTube(False)
                self.doc.Opening.Radius = 6
                self.wide(5)
                self.lists(common, 15)
                self.readers = self.readers[2:]
                self.wide(8)
                self.assertEqual(len(self.flat(common, 15)), 1)
                self.doc.Opening.Placement.Base.x = x
                self.wide(5)
                faces = [f[0] for f in self.flat(common, 15)]
                self.assertEqual(len(faces), 2)
                self.assertTrue(self.told(self.readers[picked][0]))
                self.checkNoneWrong(common, 15)
                other = self.readers[1 - picked][0]
                self.assertEqual(other.Refs[0][1], (faces[1 - picked],))
                self.assertFalse(self.warned(other))
            self.tearDown()
            self.setUp()

    def testAPieceWithoutMarksStaysInAPartThatMoves(self):
        for framed in (False, True):
            with self.subTest(framed=framed):
                target = self.movedHalfTube(framed)
                self.doc.Slab.Length = 40
                self.doc.Slab.Placement.Base.x = 0
                self.doc.recompute()
                self.assertEqual(target.Placement.Base.x, 100)
                left = self.flat(target, 15)
                self.assertEqual(len(left), 1)
                gone, stays = (reader for reader, _ in self.readers)
                self.assertEqual(stays.Refs[0][1], (left[0][0],))
                # In a frame that moved, the old place is no proof: it may be the other piece
                self.assertEqual(self.warned(stays), framed)
                self.assertTrue(self.told(gone), gone.Refs)
            self.tearDown()
            self.setUp()

    def testTheMiddlePieceOfThreeGetsShorter(self):
        """One side of a tool, in three pieces by the plates it is in. The outer two go in the edit
        that makes the middle one shorter and higher: its reader stays, and may be warned."""
        plates = []
        for n, x in enumerate((0, 60, 120)):
            plate = self.doc.addObject("Part::Box", f"Plate{n}")
            plate.Length, plate.Width, plate.Height = 40, 30, 5
            plate.Placement.Base.x = x
            plates.append(plate)
        row = self.doc.addObject("Part::Compound", "Row")
        row.Links = plates
        box = self.doc.addObject("Part::Box", "Notch")
        cut = self.doc.addObject("Part::Common", "Parts")
        cut.Base, cut.Tool = row, box

        def notch(x, length, height):
            """The pieces of the tool's side y = 28, from left to right."""
            box.Length, box.Width, box.Height = length, 18, height
            box.Placement.Base = V(x, 28, -1)
            self.doc.recompute()
            boxes = [(f.BoundBox, f"Face{i + 1}") for i, f in enumerate(cut.Shape.Faces)]
            return [
                name
                for b, name in sorted(boxes, key=lambda x: x[0].XMin)
                if b.YLength < 1e-6 and abs(b.YMin - 28) < 1e-6
            ]

        faces = notch(-1, 165, 3)
        self.assertEqual(len(faces), 3)
        reader = self.doc.addObject("App::FeaturePython", "Middle")
        reader.addProperty("App::PropertyXLinkSub", "Ref")
        reader.Ref = (cut, [faces[1]])
        self.doc.recompute()
        left = notch(59, 30, 20)
        self.assertEqual(len(left), 1)
        self.assertEqual(reader.Ref[1], left)
        self.assertTrue(self.warned(reader))
        faces = notch(-1, 150, 4)
        self.assertEqual(len(faces), 3)
        self.assertEqual(reader.Ref[1], [faces[1]])

    def testTheOtherPieceInATurnedSketch(self):
        """The sketch below is turned over and the groove takes one piece: the other one now lies
        where the record of the piece that is gone would be, had it turned too."""
        body = self.doc.addObject("PartDesign::Body", "Body")
        disk = body.newObject("Sketcher::SketchObject", "Disk")
        disk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10), False)
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = disk, 20
        groove = body.newObject("Sketcher::SketchObject", "Round")
        groove.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 1, 1), 120))
        groove.addGeometry(Part.Circle(V(0, 20, 0), V(0, 0, 1), 3), False)
        pocket = body.newObject("PartDesign::Pocket", "Groove")
        pocket.Profile, pocket.Type, pocket.SideType = groove, 1, "Symmetric"
        self.doc.recompute()
        top = {f.CenterOfMass.y > 0: f"Face{i + 1}" for i, f in enumerate(pocket.Shape.Faces)
               if f.BoundBox.ZLength < 1e-6 and f.BoundBox.ZMin > 19}
        reader = self.doc.addObject("App::FeaturePython", "Gone")
        reader.addProperty("App::PropertyXLinkSub", "Ref")
        reader.Ref = (pocket, [top[True]])
        self.doc.recompute()
        geometry = groove.Geometry
        geometry[0].Center, geometry[0].Radius = V(6.6, 20, 0), 3.6
        groove.Geometry = geometry
        disk.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), 180))
        self.doc.recompute()
        self.assertTrue(pocket.isValid())
        self.assertTrue(reader.Ref[1][0].startswith("?"), reader.Ref)

    def slabsAndBox(self, *box):
        """Three slabs, 40 x 30 x 5 with 20 between them, fused with a box: where they share a plane,
        each splits the other's face there."""
        slabs = self.doc.addObject("Part::Compound", "Slabs")
        parts = []
        for n, x in enumerate((0, 60, 120)):
            body = self.doc.addObject("PartDesign::Body", f"Body{n}")
            sketch = body.newObject("Sketcher::SketchObject", f"Slab{n}")
            p = [V(x, 0), V(x + 40, 0), V(x + 40, 30), V(x, 30)]
            sketch.addGeometry([Part.LineSegment(p[i], p[(i + 1) % 4]) for i in range(4)], False)
            pad = body.newObject("PartDesign::Pad", f"Pad{n}")
            pad.Profile, pad.Length = sketch, 5
            parts.append(body)
        slabs.Links = parts
        self.doc.addObject("Part::Box", "Box")
        fuse = self.doc.addObject("Part::Fuse", "Fuse")
        fuse.Base, fuse.Tool, fuse.Refine = slabs, self.doc.Box, False
        self.boxAt(*box)

    def boxAt(self, x0, y0, z0, x1, y1, z1):
        box = self.doc.Box
        box.Length, box.Width, box.Height = x1 - x0, y1 - y0, z1 - z0
        box.Placement.Base = V(x0, y0, z0)
        self.doc.recompute()
        self.assertTrue(self.doc.Fuse.isValid())

    def faceWith(self, x, y, z):
        """The one flat face, square to z, with that point strictly inside."""
        found = [
            f"Face{i + 1}"
            for i, f in enumerate(self.doc.Fuse.Shape.Faces)
            if f.BoundBox.ZLength < 1e-6 and f.isInside(V(x, y, z), 1e-6, False)
        ]
        self.assertEqual(len(found), 1)
        return found[0]

    def holds(self, reader, *point):
        """The reader is on the face with that point."""
        self.assertEqual(reader.Ref[1], [self.faceWith(*point)])

    def readerAt(self, *point):
        reader = self.doc.addObject("App::FeaturePython", "Reader")
        reader.addProperty("App::PropertyXLinkSub", "Ref")
        reader.Ref = (self.doc.Fuse, [self.faceWith(*point)])
        self.doc.recompute()
        return reader

    def testTheFaceLeftIsSplitElsewhere(self):
        """ops#1606: the first slab's bottom, less a strip at its end. The box leaves it, and the
        reader follows to the whole bottom; then the box cuts it at another place. The new piece lists
        three of the old one's four edges, so no face has the old one's name."""
        self.slabsAndBox(39.99, -1, 0, 104.99, 39, 5)
        reader = self.readerAt(5, 5, 0)
        self.boxAt(119.5, 0, -2, 125.5, 1, 5)
        self.holds(reader, 5, 5, 0)
        self.assertFalse(self.warned(reader))
        self.boxAt(15, 12, 0, 21, 30, 8)
        self.assertNotEqual(self.faceWith(5, 5, 0), self.faceWith(18, 20, 0))
        self.holds(reader, 5, 5, 0)
        self.assertFalse(self.warned(reader))

    def testThePieceIsCutInTwoItself(self):
        """ops#1606: the first slab's bottom less a corner; whole; then a strip cuts it in two, both on
        the old piece's place. Each is less than half of
        it: the reader may be on either, not without a word."""
        self.slabsAndBox(35, 25, 0, 41, 31, 5)
        reader = self.readerAt(5, 5, 0)
        self.boxAt(119.5, 0, -2, 125.5, 1, 5)
        self.holds(reader, 5, 5, 0)
        self.boxAt(12, -1, 0, 22, 31, 5)
        self.assertNotEqual(self.faceWith(5, 5, 0), self.faceWith(30, 5, 0))
        self.assertTrue(reader.Ref[1][0].startswith("?") or self.warned(reader), reader.Ref)

    def testTheBoxLeavesTheSlabsAndComesBack(self):
        """ops#1606: the box's top around the slabs. Clear of them it is whole; back among them at
        another place other edges bound it, and the reader is on what is left of it, warned."""
        self.slabsAndBox(34, -5.99, -2, 199, 12.01, 5)
        reader = self.readerAt(50, 5, 5)
        self.boxAt(-100, -5.99, 0, -35, -4.99, 5)
        self.holds(reader, -60, -5.5, 5)
        self.assertTrue(self.warned(reader))
        for x in (60, 61):  # and once more
            self.boxAt(x, -1, 0, x + 65, 39, 5)
            self.holds(reader, 110, 35, 5)
            self.assertTrue(self.warned(reader))
            self.boxAt(-100, -5.99, 0, -35, -4.99, 5)
            self.holds(reader, -60, -5.5, 5)
            self.assertTrue(self.warned(reader))

    def testTheBoxesBottomFollowedTwice(self):
        """ops#1606: the box's bottom, whole after two edits in a row, then split by all three slabs, then
        whole again."""
        self.slabsAndBox(39.99, -1, 0, 104.99, 39, 5)
        reader = self.readerAt(50, 5, 0)
        self.boxAt(119.5, 0, -2, 125.5, 1, 5)
        self.holds(reader, 122, 0.5, -2)
        self.boxAt(15, 12, 0, 21, 30, 8)
        self.holds(reader, 18, 20, 0)
        self.boxAt(-1, -1, 0, 164, 17, 5)
        self.holds(reader, 50, 5, 0)
        self.assertTrue(self.warned(reader))
        self.boxAt(-100, 29.99, 0, -35, 47.99, 5)
        self.holds(reader, -60, 40, 0)

    def testAnAttachmentKeepsAPieceOfTheFaceLeft(self):
        """ops#1606, a guard: a sketch attached to the first slab's bottom less a corner; whole; then a
        strip cuts it in two. Both halves place the sketch the same, so it stays, without a warning."""
        self.slabsAndBox(35, 25, 0, 41, 31, 5)
        sketch = self.doc.addObject("Sketcher::SketchObject", "Attached")
        sketch.AttachmentSupport = (self.doc.Fuse, [self.faceWith(5, 5, 0)])
        sketch.MapMode = "FlatFace"
        self.doc.recompute()
        for box, faces in (
            ((119.5, 0, -2, 125.5, 1, 5), [(5, 5, 0)]),
            ((12, -1, 0, 22, 31, 5), [(5, 5, 0), (30, 5, 0)]),
        ):
            self.boxAt(*box)
            self.assertTrue(sketch.isValid(), sketch.getStatusString())
            self.assertIn(sketch.AttachmentSupport[0][1][0], [self.faceWith(*p) for p in faces])
            self.assertLess(sketch.Placement.Base.Length, 1e-9)
            self.assertFalse(self.warned(sketch))

    def testADressUpTakesEveryPieceOfTheFaceLeft(self):
        """ops#1606, a guard: the first slab's bottom less a strip, picked for a thickness and a draft;
        whole; then the box splits it. Both take both pieces, with a warning. Only the picks are looked
        at: neither feature is one that can be built."""
        self.slabsAndBox(39.99, -1, 0, 104.99, 39, 5)
        features = []
        for kind in ("Thickness", "Draft"):
            body = self.doc.addObject("PartDesign::Body", f"{kind}Body")
            body.BaseFeature = self.doc.Fuse
            self.doc.recompute()
            features.append(body.newObject(f"PartDesign::{kind}", kind))
            features[-1].Base = (body.Group[0], [self.faceWith(5, 5, 0)])
        self.doc.recompute()
        self.boxAt(119.5, 0, -2, 125.5, 1, 5)
        for feature in features:
            self.assertEqual(feature.Base[1], [self.faceWith(5, 5, 0)])
        self.boxAt(15, 12, 0, 21, 30, 8)
        for feature in features:
            self.assertEqual(
                sorted(feature.Base[1]), sorted([self.faceWith(5, 5, 0), self.faceWith(18, 20, 0)])
            )
            self.assertTrue(self.warned(feature))

    def testAPieceHeldWhereTheOriginalIsNotFound(self):
        """ops#1606: the first slab's bottom less a corner; whole; then a strip across it leaves two
        pieces that list the same number of the old one's edges, so the old one isn't found. The reader
        keeps the piece that holds the whole face's middle (20, 15), with a warning; whole again, it is
        on the whole face."""
        self.slabsAndBox(35, 25, 0, 41, 31, 5)
        reader = self.readerAt(5, 5, 0)
        for _ in range(2):
            self.boxAt(119.5, 0, -2, 125.5, 1, 5)
            self.holds(reader, 5, 5, 0)
            self.boxAt(8, -1, 0, 15, 31, 8)
            self.assertNotEqual(self.faceWith(5, 5, 0), self.faceWith(30, 5, 0))
            self.holds(reader, 30, 5, 0)
            self.assertTrue(self.warned(reader))

    def testThePieceHeldBesideAnotherReference(self):
        """ops#1606: one list with the first slab's bottom and the second's, each less a part that the
        box covers; whole; then a strip across the first slab alone. The first reference keeps the
        piece at the middle, as in the test before; the second stays on its whole face."""
        self.slabsAndBox(35, 25, 0, 65, 31, 5)
        reader = self.doc.addObject("App::FeaturePython", "Reader")
        reader.addProperty("App::PropertyXLinkSubList", "Ref")
        reader.Ref = [(self.doc.Fuse, (self.faceWith(5, 5, 0), self.faceWith(90, 5, 0)))]
        self.doc.recompute()
        self.boxAt(119.5, 0, -2, 125.5, 1, 5)
        self.assertEqual(
            sorted(sub for _, subs in reader.Ref for sub in subs),
            sorted([self.faceWith(5, 5, 0), self.faceWith(90, 5, 0)]),
        )
        self.boxAt(8, -1, 0, 15, 31, 8)
        self.assertEqual(
            sorted(sub for _, subs in reader.Ref for sub in subs),
            sorted([self.faceWith(30, 5, 0), self.faceWith(90, 5, 0)]),
        )
        self.assertTrue(self.warned(reader))

    def testAnAttachmentStaysWithItsOwnPiece(self):
        """ops#1608: a sketch attached to the first slab's bottom less a strip. The box leaves it, comes
        back through the slab, its bottom level with the slab's, and leaves again to z -2. The sketch
        is on the slab's own piece all along, so it stays at z 0, without a warning."""
        self.slabsAndBox(39.99, -1, 0, 104.99, 39, 5)
        sketch = self.doc.addObject("Sketcher::SketchObject", "Attached")
        sketch.AttachmentSupport = (self.doc.Fuse, [self.faceWith(5, 5, 0)])
        sketch.MapMode = "FlatFace"
        self.doc.recompute()
        for _ in range(2):
            for box in ((119.5, 0, -2, 125.5, 1, 5), (15, 12, 0, 21, 30, 8)):
                self.boxAt(*box)
                self.assertTrue(sketch.isValid(), sketch.getStatusString())
                self.assertEqual(sketch.AttachmentSupport[0][1][0], self.faceWith(5, 5, 0))
                self.assertLess(sketch.Placement.Base.Length, 1e-9)
                self.assertFalse(self.warned(sketch))

    def testAnAttachmentBesideANarrowStrip(self):
        """ops#1608: a sketch attached to the first slab's bottom less a small corner; whole; then a
        narrow strip near its end cuts it. Every piece places the sketch the same: no warning, and none
        when the strip goes again."""
        self.slabsAndBox(38, 28, 0, 41, 31, 5)
        sketch = self.doc.addObject("Sketcher::SketchObject", "Attached")
        sketch.AttachmentSupport = (self.doc.Fuse, [self.faceWith(5, 5, 0)])
        sketch.MapMode = "FlatFace"
        self.doc.recompute()
        for _ in range(2):
            for box in ((119.5, 0, -2, 125.5, 1, 5), (0.1, -1, 0, 0.2, 31, 5)):
                self.boxAt(*box)
                self.assertTrue(sketch.isValid(), sketch.getStatusString())
                self.assertEqual(sketch.AttachmentSupport[0][1][0], self.faceWith(20, 5, 0))
                self.assertLess(sketch.Placement.Base.Length, 1e-9)
                self.assertFalse(self.warned(sketch))

    def testAPadUpToItsOwnPiece(self):
        """ops#1608: a pad from z -20 up to the first slab's bottom less a strip, with the same edits. The
        slab's own piece ends it all along, so it stays 20 long, without a warning."""
        self.slabsAndBox(39.99, -1, 0, 104.99, 39, 5)
        body = self.doc.addObject("PartDesign::Body", "Upper")
        sketch = body.newObject("Sketcher::SketchObject", "Foot")
        sketch.Placement.Base = V(0, 0, -20)
        p = [V(3, 3), V(7, 3), V(7, 7), V(3, 7)]
        sketch.addGeometry([Part.LineSegment(p[i], p[(i + 1) % 4]) for i in range(4)], False)
        pad = body.newObject("PartDesign::Pad", "UpTo")
        pad.Profile, pad.Type = sketch, "UpToFace"
        pad.UpToFace = (self.doc.Fuse, [self.faceWith(5, 5, 0)])
        self.doc.recompute()
        for _ in range(2):
            for box in ((119.5, 0, -2, 125.5, 1, 5), (15, 12, 0, 21, 30, 8)):
                self.boxAt(*box)
                self.assertTrue(pad.isValid(), pad.getStatusString())
                self.assertEqual(pad.UpToFace[1], [self.faceWith(5, 5, 0)])
                self.assertAlmostEqual(pad.Shape.BoundBox.ZMax, 0, 6)
                self.assertAlmostEqual(pad.Shape.Volume, 320, 4)
                self.assertFalse(self.warned(pad))
