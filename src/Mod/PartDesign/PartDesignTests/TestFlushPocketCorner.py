# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1563: a pocket exactly as deep as its plate, then deeper: its far corners and edges stay.

At the plate's own depth the tool makes the far corner; deeper, the cut does, so the corner gets
another name although nothing moved. A sketch on it lost it ("no top agreement"). It stays now, without
a word, follows later moves, and setting the depth back gives the exact reference again. Where the tool
crosses more than one plate, or the reference was lost before, it has the pale mark of an element found
by its place. An element that only looks alike stays loud: one turned or moved onto the place, a piece of the same line, a
corner that faces the other way, or the right one when it moved.

Designed geometry only.
"""

import os
import tempfile
import unittest

import FreeCAD as App

from PartDesignTests.Scenarios import models as M

V = App.Vector
ONE = (10, 10, 20, 20)


class TestFlushPocketCorner(unittest.TestCase):
    def setUp(self):
        self.doc = M.newDocument("FlushPocket")
        self.doc.HistoryAlgorithm = "V2"
        self.body = M.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # the models -----------------------------------------------------------------------------------
    def plate(self, *rects, width=40):
        self.base = M.sketch(self.doc, "Base", M.rectangle(0, 0, width, 40), self.body)
        self.pad = M.pad(self.body, self.base, 10)
        self.cut(*rects)

    def cut(self, *rects):
        self.sketches, self.pockets = [], []
        for n, r in enumerate(rects):
            self.sketches.append(
                M.sketch(self.doc, f"Profile{n}", M.rectangle(*r), self.body, z=10)
            )
            self.pockets.append(M.pocket(self.body, self.sketches[-1], 10, f"Pocket{n}"))
        self.last = self.pockets[-1]
        self.doc.recompute()
        self.assertTrue(self.last.isValid(), self.last.getStatusString())

    def read(self, rects):
        """One sketch on every far corner of the pockets, one on every whole far edge."""
        shape = self.last.Shape

        def onAWall(p):
            return abs(p.z) < 1e-7 and any(
                (min(abs(p.x - r[0]), abs(p.x - r[2])) < 1e-7 and r[1] - 1e-7 < p.y < r[3] + 1e-7)
                or (min(abs(p.y - r[1]), abs(p.y - r[3])) < 1e-7 and r[0] - 1e-7 < p.x < r[2] + 1e-7)
                for r in rects
            )

        corners = [
            f"Vertex{i + 1}"
            for i, v in enumerate(shape.Vertexes)
            if abs(v.Z) < 1e-7
            and any(
                min(abs(v.X - r[0]), abs(v.X - r[2])) < 1e-7
                and min(abs(v.Y - r[1]), abs(v.Y - r[3])) < 1e-7
                for r in rects
            )
        ]
        edges = [
            f"Edge{i + 1}"
            for i, e in enumerate(shape.Edges)
            if all(onAWall(v.Point) for v in e.Vertexes) and onAWall(e.CenterOfMass)
            # An edge another pocket cut in pieces stays loud: its pieces share their one source
            and ";MOD;" not in str(shape.ElementReverseMap.get(f"Edge{i + 1}", ""))
        ]
        self.readers = {}
        for name, elements in (("Corners", corners), ("Edges", edges)):
            self.readers[name] = reader = M.sketch(self.doc, name, [], self.body, z=0)
            for element in elements:
                reader.addExternal(self.last.Name, element)
        self.doc.recompute()
        self.assertTrue(corners and edges)
        self.names = {name: reader.Name for name, reader in self.readers.items()}
        self.was = {name: self.points(reader) for name, reader in self.readers.items()}
        for reader in self.readers.values():
            self.assertEqual(reader.getStatusString(), "Valid")

    def points(self, reader):
        """The middle of each element the reader holds now."""
        middles = []
        for _, elements in reader.ExternalGeometry:
            for element in elements:
                shape = self.last.Shape.getElement(element.split(".")[-1])
                middles.append(shape.Point if shape.ShapeType == "Vertex" else shape.CenterOfMass)
        return middles

    def deeper(self):
        for pocket in self.pockets:
            pocket.Length = 10.5

    def states(self, name):
        report = App.getReferenceReport(self.readers[name])
        return {
            r["index"]: r["status"] for r in report if r["property"] == "ExternalGeometry"
        }

    def assertMarked(self):
        """Every element found where it was, with the pale mark only."""
        for name, reader in self.readers.items():
            text = reader.getStatusString()
            self.assertNotIn("broken", self.states(name).values(), text)
            self.assertIn("found again in the same place", text)
            self.assertNotIn("Missing", text)
            for now, was in zip(self.points(reader), self.was[name], strict=True):
                self.assertLess((now - was).Length, 1e-6, name)

    def assertQuiet(self, moved=V()):
        """Every element where it was, or moved along, and not a word about it."""
        for name, reader in self.readers.items():
            self.assertEqual(reader.getStatusString(), "Valid", name)
            self.assertEqual(self.states(name), {}, name)
            for now, was in zip(self.points(reader), self.was[name], strict=True):
                self.assertLess((now - was - moved).Length, 1e-6, name)

    def assertAllBroken(self, name):
        states = self.states(name)
        self.assertEqual(len(states), len(self.was[name]), states)
        self.assertEqual(set(states.values()), {"broken"}, states)

    def forthAndBack(self, *rects, marked=False):
        self.read(rects)
        self.deeper()
        self.doc.recompute()
        self.assertMarked() if marked else self.assertQuiet()
        for pocket in self.pockets:
            pocket.Length = 10
        self.doc.recompute()
        self.assertQuiet()

    # kept -----------------------------------------------------------------------------------------
    def check(self, *rects):
        self.plate(*rects)
        self.forthAndBack(*rects)

    def testOnePocket(self):
        self.check(ONE)

    def testTwoApart(self):
        self.check(ONE, (25, 25, 35, 35))

    def testTwoAdjacent(self):
        self.check(ONE, (20, 10, 30, 20))

    def testTwoOverlapping(self):
        self.check(ONE, (15, 15, 30, 30))

    def testTwoOverlappingInATee(self):
        self.check(ONE, (20, 5, 30, 25))

    def testAtTheSide(self):
        self.check((0, 10, 10, 20), (10, 5, 20, 25))

    def testAtACorner(self):
        self.check((0, 0, 10, 10), (10, 0, 20, 20))

    def testMirrored(self):
        rects = (5, 10, 10, 20), (0, 12, 8, 18)
        self.plate(*rects)
        mirrored = self.body.newObject("PartDesign::Mirrored", "Mirrored")
        mirrored.Originals = [self.pockets[-1]]
        mirrored.MirrorPlane = (M.originFeature(self.body, "YZ_Plane"), [""])
        self.body.Tip = self.last = mirrored
        self.doc.recompute()
        self.assertTrue(mirrored.isValid(), mirrored.getStatusString())
        self.forthAndBack(*rects)

    def testThroughAll(self):
        self.plate(ONE)
        self.read([ONE])
        self.last.Type = "ThroughAll"
        self.doc.recompute()
        self.assertQuiet()

    def testLaterEditsAreFollowed(self):
        """What was kept quietly is held like any other reference: it moves along, also after a reopen."""
        self.plate(ONE)
        self.read([ONE])
        self.deeper()
        self.doc.recompute()
        self.place(self.sketches[0], 0.5)
        self.doc.recompute()
        self.assertQuiet(V(0.5, 0, 0))
        with tempfile.TemporaryDirectory() as folder:
            self.doc.saveAs(os.path.join(folder, "flush.FCStd"))
            path, last = self.doc.FileName, self.last.Name
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.last = self.doc.getObject(last)
            self.readers = {n: self.doc.getObject(r) for n, r in self.names.items()}
            profile = self.doc.getObject("Profile0")
            self.place(profile, 1)
            self.doc.recompute()
            self.assertQuiet(V(1, 0, 0))
            self.place(profile, 0)
            self.last.Length = 10
            self.doc.recompute()
            self.assertQuiet()

    def testBackInTwoSteps(self):
        """Deeper, moved, the move taken back (typed or undone), then the old depth: exact again."""
        for undone in (False, True):
            with self.subTest(undone=undone):
                self.tearDown()
                self.setUp()
                self.plate(ONE)
                self.read([ONE])
                before = {name: reader.ExternalGeometry for name, reader in self.readers.items()}
                self.doc.UndoMode = 1
                self.deeper()
                self.doc.recompute()
                self.assertQuiet()
                self.doc.openTransaction("move")
                self.place(self.sketches[0], 0.5)
                self.doc.recompute()
                self.doc.commitTransaction()
                self.assertQuiet(V(0.5, 0, 0))
                if undone:
                    self.doc.undo()
                else:
                    self.place(self.sketches[0], 0)
                self.doc.recompute()
                self.assertQuiet()
                self.last.Length = 10
                self.doc.recompute()
                self.assertQuiet()
                now = {name: reader.ExternalGeometry for name, reader in self.readers.items()}
                self.assertEqual(now, before)

    def testTwoFlanges(self):
        """Through both flanges of a channel: the tool's edge crosses four faces, one at the place."""
        for n, z in enumerate((0, 6)):
            M.pad(
                self.body,
                M.sketch(self.doc, f"Flange{n}", M.rectangle(0, 0, 40, 40), self.body, z=z),
                4,
            )
        M.pad(self.body, M.sketch(self.doc, "Web", M.rectangle(0, 0, 4, 40), self.body), 10)
        self.cut(ONE)
        self.forthAndBack(ONE, marked=True)

    def testFilletOnTheFarEdges(self):
        """A fillet on the pocket's four far edges is the same solid at either depth."""
        self.plate(ONE)
        self.read([ONE])
        edges = [e.split(".")[-1] for _, es in self.readers["Edges"].ExternalGeometry for e in es]
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (self.last, edges)
        fillet.Radius = 1
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        volume = fillet.Shape.Volume
        self.deeper()
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(fillet.getStatusString(), "Valid")
        self.assertAlmostEqual(fillet.Shape.Volume, volume, 6)
        self.place(self.sketches[0], 0.5)
        self.doc.recompute()
        self.assertEqual(fillet.getStatusString(), "Valid")
        self.assertAlmostEqual(fillet.Shape.Volume, volume, 6)

    # loud -----------------------------------------------------------------------------------------
    def place(self, sketch, x, z=10, angle=0):
        turn = App.Rotation(V(0, 0, 1), angle)
        middle = V(15, 15, 0)
        sketch.Placement = App.Placement(V(x, 0, z) + middle - turn.multVec(middle), turn)

    def testTurnedOntoTheNextCorner(self):
        """Each corner and edge has its neighbour on its place, alike in every way."""
        self.plate(ONE)
        self.read([ONE])
        self.place(self.sketches[0], 0, angle=90)
        self.deeper()
        self.doc.recompute()
        self.assertAllBroken("Corners")
        self.assertAllBroken("Edges")

    def testMovedABit(self):
        self.plate(ONE)
        self.read([ONE])
        self.place(self.sketches[0], 0.5)
        self.deeper()
        self.doc.recompute()
        self.assertAllBroken("Corners")
        self.assertAllBroken("Edges")

    def testMovedOntoTheNextCornerThenBack(self):
        """Lost while the pocket is away; the same corner back on its place is found again."""
        self.plate(ONE)
        self.read([ONE])
        self.place(self.sketches[0], 10)
        self.deeper()
        self.doc.recompute()
        self.assertAllBroken("Corners")
        self.assertAllBroken("Edges")
        self.place(self.sketches[0], 0)
        self.doc.recompute()
        self.assertMarked()

    def testThePlatesTopAtTheOldPlace(self):
        """The same tool edge, at the same point, but the corner faces up instead of down."""
        self.plate(ONE)
        self.read([ONE])
        self.pad.Reversed = True
        self.last.Length = 20.5
        self.doc.recompute()
        self.assertAlmostEqual(self.last.Shape.BoundBox.ZMax, 0, 6)
        self.assertAllBroken("Corners")

    def testThePlateMovedDownByItsThickness(self):
        """The part's own frame moves along, so the far corner is where it was in it: held, marked.

        Never the corner of the plate's top, which is now at the old point.
        """
        self.plate(ONE)
        self.read([ONE])
        self.base.Placement.Base.z = -10
        self.last.Length = 20.5
        self.doc.recompute()
        reader = self.readers["Corners"]
        self.assertNotIn("broken", self.states("Corners").values())
        self.assertIn("Warning", reader.State)
        for now, was in zip(self.points(reader), self.was["Corners"], strict=True):
            self.assertLess((now - was - V(0, 0, -10)).Length, 1e-6)

    def testPiecesOfOneLine(self):
        """Slots cut the far edge into like pieces; one pitch further a neighbour takes each place."""
        for steps in ((-6,), (-3, -6)):
            with self.subTest(steps=steps):
                self.tearDown()
                self.setUp()
                width = 60
                base = M.sketch(self.doc, "Base", M.rectangle(0, 0, width, 40), self.body)
                M.pad(self.body, base, 10)
                slots = []
                for n in range(6):
                    slots += M.rectangle(14 + 6 * n, 5, 16 + 6 * n, 15)
                comb = M.sketch(self.doc, "Comb", slots, self.body, z=10)
                M.pocketThroughAll(self.body, comb, "Slots")
                rect = (10, 10, 50, 20)
                self.cut(rect)
                shape = self.last.Shape
                piece = next(
                    f"Edge{i + 1}"
                    for i, e in enumerate(shape.Edges)
                    if (e.CenterOfMass - V(18, 10, 0)).Length < 1e-6
                )
                reader = M.sketch(self.doc, "Edges", [], self.body, z=0)
                reader.addExternal(self.last.Name, piece)
                self.doc.recompute()
                self.assertEqual(reader.getStatusString(), "Valid")
                self.readers, self.was = {"Edges": reader}, {"Edges": self.points(reader)}
                self.deeper()
                for step in steps:
                    comb.Placement = App.Placement(V(step, 0, 10), App.Rotation())
                    self.doc.recompute()
                    self.assertAllBroken("Edges")
