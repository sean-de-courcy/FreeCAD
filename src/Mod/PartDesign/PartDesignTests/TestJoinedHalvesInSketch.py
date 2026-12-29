# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1576: a sketch on two halves of a cut edge, when an edit joins them and a later one parts them.

A plate 40 x 40 x 10; a notch (x 15 to 22) in its near side, cut from the top. Deeper than the plate it
cuts the plate's lower edge y = 0 in two, not so deep it leaves the edge whole. A sketch on the underside
uses both halves, with a line from each one's middle.

While the edge is whole both links hold it, and the sketch took their lines for one and lost both for
good. Each line has to stay with its own half: the Ids, the constraints and the places are asked, since
a line on the other half would solve just as well. With the notch moved in between, the halves come back
at another size.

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
THROUGH, SHALLOW = 10.5, 9.5
NOTCH = (15, 22)
LOW, HIGH = (0, 15), (22, 40)


class TestJoinedHalvesInSketch(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("JoinedHalves")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.UndoMode = 1
        self.docs = [self.doc]
        self.ids = {}

    def tearDown(self):
        for doc in self.docs:
            App.closeDocument(doc.Name)

    # the model ------------------------------------------------------------------------------------
    def rectangle(self, sketch, x0, x1, y0, y1):
        """A rectangle; its x0 and x1 are dimensions named after the sketch and its number."""
        n = sketch.GeometryCount
        p = [V(x0, y0), V(x1, y0), V(x1, y1), V(x0, y1)]
        sketch.addGeometry([Part.LineSegment(p[i], p[(i + 1) % 4]) for i in range(4)], False)
        sketch.addConstraint(
            [C("Coincident", n + i, 2, n + (i + 1) % 4, 1) for i in range(4)]
            + [C("Horizontal", n), C("Vertical", n + 1), C("Horizontal", n + 2), C("Vertical", n + 3)]
        )
        for name, geo, end, kind, value in (
            ("x0", n, 1, "DistanceX", x0),
            ("x1", n, 2, "DistanceX", x1),
            ("y0", n, 1, "DistanceY", y0),
            ("y1", n + 1, 2, "DistanceY", y1),
        ):
            index = sketch.addConstraint(C(kind, -1, 1, geo, end, value))
            sketch.renameConstraint(index, f"{name}_{n // 4}")

    def sketch(self, name, z):
        sketch = self.body.newObject("Sketcher::SketchObject", name)
        sketch.Placement.Base = V(0, 0, z)
        return sketch

    def plate(self, *notches):
        """The plate with a pocket for each of `notches`, a list of x ranges."""
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        base = self.sketch("Base", 0)
        self.rectangle(base, 0, 40, 0, 40)
        pad = self.body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = base, 10
        self.notches = []
        for ranges in notches:
            sketch = self.sketch("NotchSketch", 10)
            for x0, x1 in ranges:
                self.rectangle(sketch, x0, x1, -5, 6)
            pocket = self.body.newObject("PartDesign::Pocket", "Notch")
            pocket.Profile, pocket.Length = sketch, THROUGH
            self.notches.append(pocket)
        self.solid = self.notches[-1]
        self.doc.recompute()
        self.assertTrue(self.solid.isValid())

    def pieces(self, solid=None):
        """The pieces of the lower near edge: {(x0, x1): name}."""
        found = {}
        for i, e in enumerate((solid or self.solid).Shape.Edges):
            if all(abs(v.Y) < 1e-7 and abs(v.Z) < 1e-7 for v in e.Vertexes):
                x = sorted(round(v.X, 6) for v in e.Vertexes)
                found[tuple(x)] = f"Edge{i + 1}"
        return found

    def use(self, *halves, lines=True, defining=False):
        """A sketch on those pieces, with a line of its own length from the middle of each."""
        self.user = self.sketch("Use", 0)
        for k, half in enumerate(halves):
            self.user.addExternal(self.solid.Name, self.pieces()[half], defining)
            self.ids[k] = self.facade(self.user, 2 + k).Id
        for k, (x0, x1) in enumerate(halves if lines else ()):
            x = (x0 + x1) / 2
            self.user.addGeometry(Part.LineSegment(V(x, 0), V(x, 3 + k)), True)
            self.user.addConstraint(
                [C("Symmetric", -3 - k, 1, -3 - k, 2, k, 1), C("Vertical", k)]
                + [C("DistanceY", k, 1, k, 2, 3 + k)]
            )
        self.doc.recompute()
        self.checkParted(*halves, lines=lines)

    # the edits ------------------------------------------------------------------------------------
    def depth(self, value, *notches):
        for notch in notches or self.notches:
            notch.Length = value
        self.recompute()

    def recompute(self):
        self.doc.recompute()
        self.assertTrue(self.solid.isValid(), self.solid.getStatusString())

    def join(self):
        self.depth(SHALLOW)
        self.assertEqual(list(self.pieces()), [(0, 40)])

    def part(self):
        self.depth(THROUGH)

    def move(self, x0, x1, which=0, number=0):
        sketch = self.notches[which].Profile[0]
        order = [("x1", x1), ("x0", x0)]  # the side in front first: never inside out on the way
        if x1 < sketch.getDatum(f"x1_{number}").Value:
            order.reverse()
        for name, value in order:
            sketch.setDatum(f"{name}_{number}", App.Units.Quantity(f"{value} mm"))
        self.recompute()

    def reopen(self):
        """The same model saved and opened, which the test goes on with."""
        names = [n.Name for n in self.notches], self.user.Name, self.body.Name
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "JoinedHalves.FCStd")
            self.doc.saveCopy(path)
            self.doc = App.openDocument(path, True)
        self.docs.append(self.doc)
        self.doc.UndoMode = 1
        self.notches = [self.doc.getObject(n) for n in names[0]]
        self.solid = self.notches[-1]
        self.user, self.body = self.doc.getObject(names[1]), self.doc.getObject(names[2])

    def step(self, name, edit):
        self.doc.openTransaction(name)
        edit()
        self.doc.commitTransaction()

    # what is read ---------------------------------------------------------------------------------
    @staticmethod
    def facade(sketch, index):
        return Sketcher.ExternalGeometryFacade(sketch.ExternalGeo[index])

    def links(self):
        """The elements the sketch's links hold, in their order."""
        return [sub for _, subs in self.user.ExternalGeometry for sub in subs]

    def used(self, sketch=None):
        """The used lines: {Id: (x0, x1, missing)}."""
        sketch = sketch or self.user
        found = {}
        for i, g in enumerate(sketch.ExternalGeo[2:]):
            f = self.facade(sketch, 2 + i)
            x = sorted((round(g.StartPoint.x, 6), round(g.EndPoint.x, 6)))
            found[f.Id] = (*x, f.testFlag("Missing"))
        return found

    def checkLines(self, spans, own=None):
        """The used line of each link k in `spans` is there, and its own line starts in its middle."""
        used = self.used()
        self.assertEqual(
            {k: used.get(self.ids[k]) for k in spans}, {k: (*v, False) for k, v in spans.items()}
        )
        self.assertEqual(self.user.solve(), 0)
        own = {k: k for k in spans} if own is None else own
        for k, line in own.items():
            start = self.user.getPoint(line, 1)
            self.assertLess((start - V(sum(spans[k]) / 2, 0)).Length, 1e-7, f"half {k}")

    def checkParted(self, *halves, lines=True):
        """Every link on its own half, without a warning, and nothing else used."""
        self.assertTrue(self.user.isValid(), self.user.getStatusString())
        self.assertNotIn("Warning", self.user.State)
        names = self.pieces()
        self.assertEqual(self.links(), [names[h] for h in halves])
        self.assertEqual(len(self.user.ExternalGeo), 2 + len(halves))
        spans = dict(enumerate(halves))
        self.checkLines(spans, None if lines else {})

    def checkJoined(self, *links):
        """Every link's line on the whole edge."""
        self.assertTrue(self.user.isValid(), self.user.getStatusString())
        self.checkLines({k: (0, 40) for k in links})

    def both(self):
        self.plate([NOTCH])
        self.use(LOW, HIGH)

    # there and back -------------------------------------------------------------------------------
    def testBothHalves(self):
        self.both()
        for _ in range(2):
            self.join()
            self.checkJoined(0, 1)
            self.part()
            self.checkParted(LOW, HIGH)

    def testOneHalfAlone(self):
        for half in (LOW, HIGH):
            with self.subTest(half=half):
                self.plate([NOTCH])
                self.use(half)
                self.join()
                self.checkJoined(0)
                self.part()
                self.checkParted(half)

    def testTheNotchMovedWhileJoined(self):
        self.both()
        self.join()
        self.move(17, 24)
        self.checkJoined(0, 1)
        self.part()
        self.checkParted((0, 17), (24, 40))

    def testOneHalfAloneTheNotchMoved(self):
        for k, half in enumerate((LOW, HIGH)):
            with self.subTest(half=half):
                self.plate([NOTCH])
                self.use(half)
                self.join()
                self.move(17, 24)
                self.part()
                self.checkParted(((0, 17), (24, 40))[k])

    def testTheHalvesChangePlacesInSize(self):
        """The long half becomes the short one: the size says nothing."""
        self.both()
        self.join()
        self.move(28, 35)
        self.part()
        self.checkParted((0, 28), (35, 40))

    def testReopenedWhileJoined(self):
        for moved in (False, True):
            with self.subTest(moved=moved):
                self.both()
                self.join()
                self.reopen()
                self.recompute()
                self.checkJoined(0, 1)
                if moved:
                    self.move(17, 24)
                self.part()
                self.checkParted(*(((0, 17), (24, 40)) if moved else (LOW, HIGH)))

    def testUndoAndRedo(self):
        self.both()
        self.step("join", self.join)
        self.step("move", lambda: self.move(17, 24))
        self.step("part", self.part)
        for _ in range(2):
            self.checkParted((0, 17), (24, 40))
            self.doc.undo()
            self.checkJoined(0, 1)
            self.doc.undo()
            self.checkJoined(0, 1)
            self.doc.undo()
            self.checkParted(LOW, HIGH)
            for _ in range(3):
                self.doc.redo()

    def testUndoTheJoinThenAnotherEdit(self):
        self.both()
        self.step("join", self.join)
        self.doc.undo()
        self.join()
        self.part()
        self.checkParted(LOW, HIGH)

    # several pieces -------------------------------------------------------------------------------
    def testThreePieces(self):
        """Two notches of their own: two pieces join first, then all three. No edge is the whole one
        while a notch still cuts it, so the two lines are reported lost and stay where they were, as
        before; when all have joined they are found. Parted one notch at a time, both are guessed on
        the piece they are in, and then each comes back to its own."""
        self.plate([(8, 12)], [(25, 30)])
        parted = (0, 8), (12, 25), (30, 40)
        self.use(*parted)
        first, second = self.notches
        self.depth(SHALLOW, first)
        used = self.used()
        self.assertEqual(
            [used[self.ids[k]] for k in range(3)], [(0, 8, True), (12, 25, True), (30, 40, False)]
        )
        self.assertIn("Missing edge", self.user.getStatusString())
        self.depth(SHALLOW, second)
        self.checkJoined(0, 1, 2)
        self.depth(THROUGH, second)
        self.assertTrue(self.user.isValid(), self.user.getStatusString())
        self.assertIn("Guessed edge", self.user.getStatusString())
        self.checkLines({0: (0, 25), 1: (0, 25)})
        self.depth(THROUGH, first)
        self.checkParted(*parted)

    def oneNotchOpenAgain(self):
        """Three pieces joined one notch at a time, then the second notch opened: the first two links
        hold one piece, each as a guess, and the third is found in its place (ops#1588)."""
        self.plate([(8, 12)], [(25, 30)])
        self.use((0, 8), (12, 25), (30, 40))
        self.depth(SHALLOW, self.notches[0])
        self.depth(SHALLOW, self.notches[1])
        self.checkJoined(0, 1, 2)
        self.depth(THROUGH, self.notches[1])
        self.checkOneNotchOpen()
        self.assertIn("Guessed edge", self.user.getStatusString())

    def checkOneNotchOpen(self):
        self.assertTrue(self.user.isValid(), self.user.getStatusString())
        pieces = self.pieces()
        self.assertEqual(self.links(), [pieces[p] for p in ((0, 25), (0, 25), (30, 40))])
        self.assertEqual(len(self.user.ExternalGeo), 5)
        self.checkLines({0: (0, 25), 1: (0, 25), 2: (30, 40)})

    def partTheRest(self):
        """The first notch opened too: each line on its own piece, no guess left."""
        self.depth(THROUGH, self.notches[0])
        self.checkParted((0, 8), (12, 25), (30, 40))

    def testReorderedWithOneNotchOpen(self):
        self.oneNotchOpenAgain()
        self.user.addGeometry(Part.Circle(V(35, 30), V(0, 0, 1), 2), False)
        hole = self.body.newObject("PartDesign::Pocket", "Hole")
        hole.Profile, hole.Length, hole.Reversed = self.user, 3, True
        self.recompute()
        self.checkOneNotchOpen()
        self.body.reorderObject([hole], None, True)
        self.doc.recompute()
        self.assertEqual(self.links(), [])
        self.body.reorderObject([hole], self.notches[-1], True)
        self.recompute()
        self.checkOneNotchOpen()
        self.partTheRest()

    def acceptBoth(self):
        for k in (0, 1):
            App.acceptReference(self.user, "ExternalGeometry", k)
        self.recompute()

    def testAcceptedWithOneNotchOpen(self):
        self.oneNotchOpenAgain()
        self.acceptBoth()
        self.checkOneNotchOpen()
        self.assertNotIn("Guessed edge", self.user.getStatusString())
        self.partTheRest()

    def testAcceptedWithOneNotchOpenAndReopened(self):
        self.oneNotchOpenAgain()
        self.acceptBoth()
        self.reopen()
        self.checkOneNotchOpen()
        self.recompute()
        self.checkOneNotchOpen()
        self.partTheRest()

    def testAcceptedWithOneNotchOpenUndone(self):
        self.oneNotchOpenAgain()
        self.step("accept", self.acceptBoth)
        self.step("part", self.partTheRest)
        for _ in range(2):
            self.doc.undo()
            self.checkOneNotchOpen()
            self.doc.undo()
            self.checkOneNotchOpen()
            self.doc.redo()
            self.checkOneNotchOpen()
            self.doc.redo()
            self.checkParted((0, 8), (12, 25), (30, 40))
        self.doc.undo()
        self.doc.undo()
        self.partTheRest()

    def testAPieceBetweenTwoCutsOfOneProfile(self):
        """The middle piece has the walls of one tool at both ends: turned over, the profile has them
        on its other side, so at another size it doesn't come back by its name. It is a guess, the
        piece at the middle of the whole edge, and the sketch says so; the end pieces come back."""
        self.plate([(8, 12), (25, 30)])
        self.use((0, 8), (12, 25), (30, 40))
        self.join()
        self.move(9, 13, number=0)
        self.part()
        used = self.used()
        self.assertEqual(used[self.ids[0]], (0, 9, False))
        self.assertEqual(used[self.ids[2]], (30, 40, False))
        self.assertEqual(used[self.ids[1]], (13, 25, False))
        self.assertIn("Warning", self.user.State)
        self.assertIn("Guessed edge", self.user.getStatusString())

    def checkRightOrLost(self, *halves):
        """Each used line is on its own half, or reported lost: never on another."""
        used = self.used()
        for k, right in enumerate(halves):
            *span, lost = used[self.ids[k]]
            self.assertTrue(lost or tuple(span) == right, f"half {k}: {span}")
            if lost:
                self.assertTrue("Warning" in self.user.State or not self.user.isValid())

    def turnOver(self, x0, x1, which=0, number=0):
        """The profile's own lines with the left and right ones exchanged: x0 > x1."""
        sketch = self.notches[which].Profile[0]
        sketch.setDatum(f"x0_{number}", App.Units.Quantity(f"{x0} mm"))
        sketch.setDatum(f"x1_{number}", App.Units.Quantity(f"{x1} mm"))

    def testTheProfileDrawnAgain(self):
        """New lines in the profile, at another place."""
        self.both()
        self.join()
        sketch = self.notches[0].Profile[0]
        sketch.delGeometries(list(range(4)))
        self.rectangle(sketch, 18, 25, -5, 6)
        self.recompute()
        self.part()
        self.checkRightOrLost((0, 18), (25, 40))

    def testTheProfileTurnedOver(self):
        """The left wall is now the right one: the walls alone would exchange the halves."""
        self.both()
        self.join()
        self.turnOver(25, 18)
        self.recompute()
        self.part()
        self.checkRightOrLost((0, 18), (25, 40))

    def testOneOfTwoCutsTurnedOver(self):
        """The right end piece now ends at the cut's other wall, so its name comes back nowhere. It
        is guessed on the piece where it was, not on the one at the middle of the whole edge, and the
        sketch says so (ops#1597)."""
        for title, notches, at in (
            ("one profile", [[(8, 12), (25, 30)]], {"number": 1}),
            ("two pockets", [[(8, 12)], [(25, 30)]], {"which": 1}),
        ):
            with self.subTest(title):
                self.plate(*notches)
                self.use((0, 8), (12, 25), (30, 40))
                self.join()
                self.turnOver(33, 27, **at)
                self.recompute()
                self.part()
                pieces = self.pieces()
                self.assertEqual(self.links(), [pieces[p] for p in ((0, 8), (12, 27), (33, 40))])
                self.checkLines({0: (0, 8), 1: (12, 27), 2: (33, 40)})
                self.assertIn("ExternalGeometry[2], the piece", self.user.getStatusString())

    def testNoPieceWhereTheOriginalWas(self):
        """The cut, turned over, now lies where the end piece was: that piece is lost, with a message,
        and not guessed on the middle one (ops#1597)."""
        self.plate([(8, 12)], [(25, 30)])
        self.use((0, 8), (12, 25), (30, 40))
        self.join()
        self.turnOver(37, 33, which=1)
        self.recompute()
        self.part()
        self.assertEqual(sorted(self.pieces()), [(0, 8), (12, 33), (37, 40)])
        self.assertTrue(self.used()[self.ids[2]][2])
        self.assertIn("Missing edge", self.user.getStatusString())

    def testThePlateMovedWhileJoined(self):
        """The plate and its cuts moved along the edge while the pieces are joined: where the middle
        piece was lies the first one now. The middle one's name is back, and its guess stays."""
        self.plate([(8, 12), (25, 30)])
        self.use((0, 8), (12, 25), (30, 40))
        self.join()
        base, notch = self.doc.getObject("Base"), self.notches[0].Profile[0]
        for sketch, name, x in (
            (base, "x1_0", 52),
            (base, "x0_0", 12),
            (notch, "x1_1", 42),
            (notch, "x0_1", 37),
            (notch, "x1_0", 24),
            (notch, "x0_0", 20),
        ):
            sketch.setDatum(name, App.Units.Quantity(f"{x} mm"))
        self.recompute()
        self.assertEqual(list(self.pieces()), [(12, 52)])
        self.part()
        pieces = self.pieces()
        self.assertEqual(self.links(), [pieces[p] for p in ((12, 20), (24, 37), (42, 52))])
        self.checkLines({0: (12, 20), 1: (24, 37), 2: (42, 52)})

    def testThePlatesEdgeMovedWhileJoined(self):
        """The edge itself moved: the place each piece was at is on none of them any more."""
        self.plate([(8, 12), (25, 30)])
        self.use((0, 8), (12, 25), (30, 40))
        self.join()
        self.doc.getObject("Base").setDatum("y0_0", App.Units.Quantity("-1 mm"))
        self.recompute()
        self.part()
        self.assertTrue(self.user.isValid(), self.user.getStatusString())
        used = self.used()
        self.assertEqual(
            [used[self.ids[k]] for k in range(3)], [(0, 8, False), (12, 25, False), (30, 40, False)]
        )

    def testThreePiecesOneNotchOpenAtOnce(self):
        """Both notches closed in one recompute, then one opened: the third piece is whole again, and
        its link goes there, not to the piece at the whole edge's middle (ops#1597)."""
        self.plate([(8, 12)], [(25, 30)])
        self.use((0, 8), (12, 25), (30, 40))
        self.join()
        self.depth(THROUGH, self.notches[1])
        self.assertTrue(self.user.isValid(), self.user.getStatusString())
        self.checkLines({0: (0, 25), 1: (0, 25), 2: (30, 40)})
        self.depth(THROUGH, self.notches[0])
        self.checkParted((0, 8), (12, 25), (30, 40))

    def testTheCutFromTheEdgesOwnSketch(self):
        """The plate and the notch from one sketch: the walls have the edge's own maker too."""
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        base = self.sketch("Base", 0)
        self.rectangle(base, 0, 40, 0, 40)
        self.rectangle(base, 15, 22, -5, 6)
        pad = self.body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = (base, [f"Edge{i}" for i in range(1, 5)]), 10
        notch = self.body.newObject("PartDesign::Pocket", "Notch")
        notch.Profile = (base, [f"Edge{i}" for i in range(5, 9)])
        notch.Length, notch.Reversed = THROUGH, True
        self.notches, self.solid = [notch], notch
        self.recompute()
        self.use(LOW, HIGH)
        base.setDatum("y0_1", App.Units.Quantity("1 mm"))  # inside the plate: the edge is whole
        self.recompute()
        self.assertEqual(list(self.pieces()), [(0, 40)])
        self.checkJoined(0, 1)
        base.setDatum("x1_1", App.Units.Quantity("24 mm"))
        base.setDatum("x0_1", App.Units.Quantity("17 mm"))
        base.setDatum("y0_1", App.Units.Quantity("-5 mm"))
        self.recompute()
        self.checkParted((0, 17), (24, 40))

    # one of the two goes while they are joined ----------------------------------------------------
    def deleteOne(self, gone, reopen, undo=False):
        self.both()
        self.join()
        stays = 1 - gone
        if undo:
            self.step("delete", lambda: self.user.delExternal(gone))
            self.doc.undo()
            self.recompute()
            self.checkJoined(0, 1)
            self.part()
            self.checkParted(LOW, HIGH)
            return
        self.user.delExternal(gone)
        self.doc.recompute()
        self.assertEqual(len(self.links()), 1)
        if reopen:
            self.reopen()
            self.recompute()
        self.part()
        half = (LOW, HIGH)[stays]
        self.assertEqual(self.links(), [self.pieces()[half]])
        self.checkLines({stays: half}, {stays: stays})

    def testDeleteTheFirst(self):
        self.deleteOne(0, False)

    def testDeleteTheSecond(self):
        self.deleteOne(1, False)

    def testDeleteTheFirstReopened(self):
        self.deleteOne(0, True)

    def testDeleteTheSecondReopened(self):
        self.deleteOne(1, True)

    def testDeleteUndone(self):
        for gone in (0, 1):
            with self.subTest(gone=gone):
                self.deleteOne(gone, False, undo=True)

    def testDeleteThenTheNotchMoves(self):
        self.both()
        self.join()
        self.user.delExternal(0)
        self.move(17, 24)
        self.part()
        self.checkLines({1: (24, 40)}, {1: 1})

    def testAnotherEdgeIsAddedWhileJoined(self):
        """Adding a link writes the list anew: the two on one element keep their own records."""
        self.both()
        self.join()
        shape = self.solid.Shape
        side = [
            f"Edge{i + 1}"
            for i, e in enumerate(shape.Edges)
            if all(abs(v.X) < 1e-7 and abs(v.Z) < 1e-7 for v in e.Vertexes)
        ]
        self.user.addExternal(self.solid.Name, side[0])
        self.doc.recompute()
        self.part()
        self.checkLines({0: LOW, 1: HIGH})

    # a guess accepted -----------------------------------------------------------------------------
    def testAcceptedWhileJoined(self):
        """The warnings go; the halves still know their own."""
        self.both()
        self.join()
        for k in (0, 1):
            App.acceptReference(self.user, "ExternalGeometry", k)
        self.recompute()
        self.assertNotIn("Warning", self.user.State)
        self.checkJoined(0, 1)
        self.move(17, 24)
        self.part()
        self.checkParted((0, 17), (24, 40))

    # copies and the timeline ----------------------------------------------------------------------
    def testCarbonCopyWhileJoined(self):
        self.both()
        self.join()
        copy = self.sketch("Copy", 0)
        copy.carbonCopy(self.user.Name, True)
        self.recompute()
        self.assertEqual([v for v in self.used(copy).values()], [(0, 40, False)] * 2)
        self.part()
        self.assertEqual(sorted(self.used(copy).values()), [(*LOW, False), (*HIGH, False)])
        self.assertTrue(copy.isValid(), copy.getStatusString())
        for k, half in enumerate((LOW, HIGH)):
            length = copy.Geometry[k].length()
            self.assertAlmostEqual(length, 3 + k)
            self.assertLess((copy.getPoint(k, 1) - V(sum(half) / 2, 0)).Length, 1e-7)
        self.checkParted(LOW, HIGH)

    def testCopiedWhileJoined(self):
        """A copy has no records: its lines may be lost, but none is on the other half."""
        self.both()
        self.join()
        copy = self.doc.copyObject(self.user)
        self.recompute()
        self.part()
        for k, half in enumerate((LOW, HIGH)):
            *span, lost = self.used(copy)[self.ids[k]]
            self.assertTrue(lost or tuple(span) == half, f"half {k}: {span}")
        self.checkParted(LOW, HIGH)

    def testMovedAboveTheNotchAndBackWhileJoined(self):
        """The sketch's links are set aside and put back, both on one element."""
        self.both()
        self.user.addGeometry(Part.Circle(V(30, 30), V(0, 0, 1), 2), False)
        hole = self.body.newObject("PartDesign::Pocket", "Hole")
        hole.Profile, hole.Length, hole.Reversed = self.user, 3, True
        self.recompute()
        self.join()
        self.body.reorderObject([hole], None, True)
        self.doc.recompute()
        self.assertEqual(self.links(), [])
        self.body.reorderObject([hole], self.notches[-1], True)
        self.recompute()
        self.checkLines({0: (0, 40), 1: (0, 40)})
        self.part()
        self.checkLines({0: LOW, 1: HIGH})

    # the profile, and what must not change --------------------------------------------------------
    def testUsedAsProfile(self):
        """The joined edge is in the sketch's shape once."""
        self.plate([NOTCH])
        self.use(LOW, HIGH, defining=True)
        lengths = lambda: sorted(round(e.Length, 6) for e in self.user.Shape.Edges)
        self.assertEqual(lengths(), [15, 18])
        self.join()
        self.assertEqual(lengths(), [40])
        self.part()
        self.assertEqual(lengths(), [15, 18])
        self.checkParted(LOW, HIGH)

    def testUnconstrainedHalves(self):
        self.plate([NOTCH])
        self.use(LOW, HIGH, lines=False)
        self.join()
        self.reopen()
        self.assertTrue(self.user.isValid())
        before = self.used()
        self.recompute()
        self.assertEqual(self.used(), before)
        self.part()
        self.assertTrue(self.user.isValid(), self.user.getStatusString())
        self.assertEqual(sorted(self.used().values()), [(*LOW, False), (*HIGH, False)])

    def testTheListedElement(self):
        """The Elements list names the edge held, not the half it was."""
        self.both()
        self.join()
        self.assertEqual(self.links(), [self.pieces()[(0, 40)]] * 2)
        self.assertEqual(len({self.facade(self.user, 2 + k).Ref for k in (0, 1)}), 2)


if __name__ == "__main__":
    unittest.main()
