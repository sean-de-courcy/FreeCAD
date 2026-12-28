# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1545: a reference to a face that a cut trims, or no longer trims, finds it by its source's name.

A box cuts a compound of three slabs, 40 x 30 x 5 at x = 0, 60 and 120. Readers take the bottom face
(z = 0) of the middle slab. OCCT leaves a slab's trimmed faces without history, so the bottom face has
its Pad's name while the box is away and a name made from its edges once a corner is cut off. The
reference breaks by its name; the solver finds it by the name of the source face. It keeps the name it
was made with, so what a later edit does to it doesn't depend on the edits between.

Designed geometry only.
"""

import os
import tempfile
import unittest

import FreeCAD as App
import Part

V = App.Vector
# corner and size of the cutting box
OFF = ((0, 12, 2), (6, 18, 10))
CORNER = ((95, 0, -2), (25, 6, 10))
OTHER_CORNER = ((55, -1, -2), (15, 6, 10))
BOTTOM_GONE = ((59, -1, -2), (42, 32, 4))


class TestFaceFoundBySource(unittest.TestCase):
    def setUp(self):
        self.start()

    def start(self):
        self.doc = App.newDocument("BySource")
        self.doc.HistoryAlgorithm = "V2"
        plate = self.doc.addObject("Part::Compound", "Plate")
        plate.Links = [self.slab(t, x) for t, x in zip("ABC", (0, 60, 120))]
        self.box = self.doc.addObject("Part::Box", "Box")
        self.cut = self.doc.addObject("Part::Cut", "Cut")
        self.cut.Base, self.cut.Tool, self.cut.Refine = plate, self.box, False

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def slab(self, tag, x):
        body = self.doc.addObject("PartDesign::Body", tag)
        sketch = body.newObject("Sketcher::SketchObject", "Sketch" + tag)
        p = [V(x, 0, 0), V(x + 40, 0, 0), V(x + 40, 30, 0), V(x, 30, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]), False)
        pad = body.newObject("PartDesign::Pad", "Pad" + tag)
        pad.Profile, pad.Length = sketch, 5
        return body

    def move(self, place):
        self.box.Placement.Base = V(*place[0])
        self.box.Length, self.box.Width, self.box.Height = place[1]
        self.doc.recompute()
        self.assertTrue(self.cut.isValid())

    def read(self, kind="App::PropertyLinkSubList"):
        self.reader = self.doc.addObject("App::FeaturePython", "Reader")
        self.reader.addProperty(kind, "Refs")
        self.take(self.bottom())

    def take(self, name):
        single = not self.reader.getTypeIdOfProperty("Refs").endswith("List")
        self.reader.Refs = (self.cut, [name]) if single else [(self.cut, [name])]
        self.doc.recompute()

    def sub(self):
        refs = self.reader.Refs
        names = refs[1] if refs and refs[0] == self.cut else refs[0][1]
        self.assertEqual(len(names), 1)
        return names[0]

    def flat(self, z):
        """The middle slab's face at the height z, found by where it is."""
        found = [
            f"Face{i + 1}"
            for i, f in enumerate(self.cut.Shape.Faces)
            if abs(f.CenterOfMass.z - z) < 1e-6 and 60 < f.CenterOfMass.x < 100
        ]
        self.assertEqual(len(found), 1)
        return found[0]

    def bottom(self):
        return self.flat(0)

    def warnings(self):
        """The kinds of the reader's guesses and breaks. One found by its source's name has no row."""
        kinds = []
        for row in App.getReferenceReport(self.reader):
            kind = row.get("guess_kind")
            if kind or row.get("status") != "resolved":
                kinds.append(kind or row.get("status"))
        return kinds

    def assertNotQuiet(self):
        """Broken, or a guess whose owner says so: a row alone is easily overlooked."""
        if "?" not in self.sub():
            self.assertTrue(self.warnings(), "quietly on the other ring")
            self.assertNotEqual(self.reader.getStatusString(), "Valid", "no warning on the owner")

    def assertOnBottom(self):
        self.assertEqual(self.sub(), self.bottom())
        self.assertEqual(self.warnings(), [])

    def testCutComesAndGoes(self):
        for kind in (
            "App::PropertyLinkSubList",
            "App::PropertyLinkSub",
            "App::PropertyXLinkSub",
            "App::PropertyXLinkSubList",
        ):
            with self.subTest(kind=kind):
                self.move(OFF)
                self.read(kind)
                for place in (CORNER, OFF, OTHER_CORNER, CORNER, OFF):
                    self.move(place)
                    self.assertOnBottom()
            self.tearDown()
            self.start()

    def testReaderOnTheTrimmedFace(self):
        """Trimmed at another corner, the solver guesses the face by its shape before the lookup by the
        source's name is asked. The source's name confirms it: there is a row, but no warning."""
        self.move(CORNER)
        self.read()
        self.move(OFF)
        self.assertOnBottom()
        self.move(OTHER_CORNER)
        self.assertEqual(self.sub(), self.bottom())
        self.assertEqual(self.warnings(), ["tier2"])
        self.assertFalse(any(r["warning"] for r in App.getReferenceReport(self.reader)))
        self.assertEqual(self.reader.getStatusString(), "Valid")
        self.move(CORNER)
        self.assertOnBottom()

    def testFaceGoneAsWithoutTheEditBetween(self):
        """What the reference does once its face is gone doesn't depend on the face held between."""
        ends = []
        for between in ((), (CORNER,), (CORNER, OTHER_CORNER)):
            self.move(OFF)
            self.read()
            for place in between:
                self.move(place)
            self.move(BOTTOM_GONE)
            ends.append((self.sub().lstrip("?") if self.warnings() else self.sub(), self.warnings()))
            self.assertTrue(ends[-1][1], "a face that is gone needs a warning")
            self.move(OFF)
            self.assertOnBottom()
            self.tearDown()
            self.start()
        self.assertEqual(ends[1:], ends[:1] * 2)

    def testUndo(self):
        self.doc.UndoMode = 1
        self.move(OFF)
        self.read()
        self.move(CORNER)
        self.doc.openTransaction("gone")
        self.move(BOTTOM_GONE)
        self.doc.commitTransaction()
        self.doc.undo()
        self.doc.recompute()
        self.assertOnBottom()
        self.move(OFF)
        self.assertOnBottom()

    def testReopened(self):
        self.move(OFF)
        self.read()
        self.move(CORNER)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "source.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.box, self.cut, self.reader = (
                self.doc.getObject(n) for n in ("Box", "Cut", "Reader")
            )
            self.assertOnBottom()
            self.assertNotIn("Touched", self.reader.State)
            for place in (OTHER_CORNER, OFF):
                self.move(place)
                self.assertOnBottom()

    def testAnotherPickEndsIt(self):
        self.move(OFF)
        self.read()
        self.move(CORNER)
        top = next(
            f"Face{i + 1}"
            for i, f in enumerate(self.cut.Shape.Faces)
            if abs(f.CenterOfMass.z - 5) < 1e-6 and f.CenterOfMass.x > 120
        )
        self.take(top)
        self.move(OFF)
        face = self.cut.Shape.getElement(self.sub())
        self.assertAlmostEqual(face.CenterOfMass.z, 5)
        self.assertGreater(face.CenterOfMass.x, 120)
        self.assertEqual(self.warnings(), [])

    def testSketchOnTheFace(self):
        self.move(OFF)
        sketch = self.doc.addObject("Sketcher::SketchObject", "OnBottom")
        sketch.AttachmentSupport = [(self.cut, self.bottom())]
        sketch.MapMode = "FlatFace"
        self.doc.recompute()
        normal = sketch.Placement.Rotation.multVec(V(0, 0, 1))
        for place in (CORNER, OTHER_CORNER, OFF):
            self.move(place)
            self.assertTrue(sketch.isValid())
            self.assertEqual(sketch.AttachmentSupport[0][1], (self.bottom(),))
            self.assertLess((sketch.Placement.Rotation.multVec(V(0, 0, 1)) - normal).Length, 1e-9)
            self.assertAlmostEqual(sketch.Placement.Base.z, 0)

    def testStandingRecordWritesNothing(self):
        self.move(OFF)
        self.read()
        self.move(CORNER)
        self.assertOnBottom()
        self.reader.purgeTouched()
        self.cut.touch()
        self.cut.recompute()
        self.assertNotIn("Touched", self.reader.State)
        self.doc.recompute()
        self.assertOnBottom()

    def testTwoFacesOfOneList(self):
        """Each finds its own face, whatever the order of the list."""
        for turn in (1, -1):
            with self.subTest(turn=turn):
                self.move(OFF)
                self.read()
                self.reader.Refs = [(self.cut, [self.flat(5), self.bottom()][::turn])]
                self.doc.recompute()
                for place in (CORNER, OFF):
                    self.move(place)
                    names = [n for _, subs in self.reader.Refs for n in subs]
                    self.assertEqual(names, [self.flat(5), self.bottom()][::turn])
                    self.assertEqual(self.warnings(), [])
            self.tearDown()
            self.start()

    def testCopiedWhileFound(self):
        """A copy made while the reference stands on the trimmed face follows its own objects."""
        self.move(OFF)
        self.read()
        self.move(CORNER)
        other = App.newDocument("BySourceCopy")
        try:
            other.HistoryAlgorithm = "V2"
            copies = other.copyObject(list(self.doc.Objects), False)
            other.recompute()
            by = {o.Label: o for o in copies}
            self.box, self.cut, self.reader = (by[n] for n in ("Box", "Cut", "Reader"))
            own, self.doc = self.doc, other
            try:
                self.assertOnBottom()
                for place in (OTHER_CORNER, OFF, CORNER):
                    self.move(place)
                    self.assertOnBottom()
            finally:
                self.doc = own
        finally:
            App.closeDocument(other.Name)

    def testMovedLaterAndBack(self):
        """The face found moves in a later edit: on it, or a warning; back, it is found again."""
        self.move(OFF)
        self.reader = self.doc.addObject("App::FeaturePython", "Reader")
        self.reader.addProperty("App::PropertyLinkSubList", "Refs")
        self.take(self.flat(5))
        self.move(CORNER)
        self.assertEqual((self.sub(), self.warnings()), (self.flat(5), []))
        self.doc.PadB.Length = 7
        self.doc.recompute()
        if not self.warnings():
            self.assertEqual(self.sub(), self.flat(7))
        self.doc.PadB.Length = 5
        self.doc.recompute()
        self.assertEqual((self.sub(), self.warnings()), (self.flat(5), []))

    def testTurnedBodyIsNeverQuietlyAnother(self):
        """The slab turned upside down in place: its old bottom is the face above now."""
        self.move(OFF)
        self.read()
        self.move(CORNER)
        self.doc.B.Placement = App.Placement(V(0, 30, 5), App.Rotation(V(1, 0, 0), 180))
        self.doc.recompute()
        if not self.warnings():
            self.assertEqual(self.sub(), self.flat(5))

    def groove(self):
        """A groove in the middle slab's top: an inner ring's face 72..88 x 9..21, and an outer one."""
        self.lines = self.doc.B.newObject("Sketcher::SketchObject", "Groove")
        self.lines.Placement.Base = V(0, 0, 5)
        for p in self.squares("both"):
            for i in range(4):
                self.lines.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]), False)
        pocket = self.doc.B.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile, pocket.Length = self.lines, 2

    @staticmethod
    def squares(left):
        """The groove's two squares; the ring not left has its square around or beside the slab."""
        outer = (55, 105, -5, 35) if left == "inner" else (68, 92, 5, 25)
        inner = (220, 230, 9, 21) if left == "outer" else (72, 88, 9, 21)
        return [
            [V(a, c, 0), V(b, c, 0), V(b, d, 0), V(a, d, 0)] for a, b, c, d in (outer, inner)
        ]

    def leave(self, left):
        """Moves the groove's lines, so they keep their identity."""
        lines = self.lines.Geometry
        for k, p in enumerate(self.squares(left)):
            for i in range(4):
                lines[4 * k + i].StartPoint, lines[4 * k + i].EndPoint = p[i], p[(i + 1) % 4]
        self.lines.Geometry = lines

    def testPickedOnTheLastRing(self):
        """A reader picked while one ring was left alone, trimmed or not, then the other one is.

        The one ring left has the undivided face's name, whichever it is: the name is no proof.
        """
        trims = {"inner": ((85, 10, -2), (10, 6, 10)), "outer": CORNER}
        for picked, other in (("inner", "outer"), ("outer", "inner")):
            for trimmed in (picked, other):
                with self.subTest(picked=picked, trimmed=trimmed):
                    self.groove()
                    self.leave(picked)
                    self.move(trims[picked] if trimmed == picked else OFF)
                    self.reader = self.doc.addObject("App::FeaturePython", "Reader")
                    self.reader.addProperty("App::PropertyLinkSubList", "Refs")
                    self.take(self.flat(5))
                    self.leave(other)
                    self.move(trims[other] if trimmed == other else OFF)
                    self.assertNotQuiet()
                self.tearDown()
                self.start()

    def testPickedOnTheLastRingTrimmedAllRound(self):
        """The same where the trimmed ring keeps its centre, which lies over its hole, and with a groove so
        small that the outer ring nearly fills its outline.
        """
        small = {
            "both": ((78, 82, 13, 17), (79, 81, 14, 16)),
            "inner": ((55, 105, -5, 35), (79, 81, 14, 16)),
            "outer": ((78, 82, 13, 17), (220, 222, 14, 16)),
        }
        # two opposite corners of the ring left; the box takes the third tool's place
        far = {"outer": ((54, -6), (94, 26)), "inner": ((66, 3), (82, 17))}
        tiny = {"outer": far["outer"], "inner": ((67.5, 4.5), (80.5, 15.5))}
        for squares, corners in ((None, far), (small, tiny)):
            for picked, other in (("inner", "outer"), ("outer", "inner")):
                with self.subTest(small=squares is not None, picked=picked):
                    if squares:
                        self.squares = lambda left, all_=squares: [
                            [V(a, c, 0), V(b, c, 0), V(b, d, 0), V(a, d, 0)]
                            for a, b, c, d in all_[left]
                        ]
                    self.groove()
                    self.leave(picked)
                    self.move(OFF)
                    self.reader = self.doc.addObject("App::FeaturePython", "Reader")
                    self.reader.addProperty("App::PropertyLinkSubList", "Refs")
                    self.take(self.flat(5))
                    centre = self.cut.Shape.getElement(self.sub()).CenterOfMass
                    tools = self.doc.addObject("Part::Compound", "Corners")
                    boxes = []
                    for x, y in corners[other]:
                        box = self.doc.addObject("Part::Box", "Corner")
                        box.Length, box.Width, box.Height = 12, 10, 10
                        box.Placement.Base = V(x, y, -2)
                        boxes.append(box)
                    tools.Links = boxes
                    self.cut.Tool = tools
                    self.leave(other)
                    self.doc.recompute()
                    self.assertTrue(self.cut.isValid())
                    left = self.cut.Shape.getElement(self.flat(5))
                    self.assertLess((left.CenterOfMass - centre).Length, 1e-6)
                    self.assertNotQuiet()
                self.__dict__.pop("squares", None)
                self.tearDown()
                self.start()

    def testMovedFaceIsNeverQuietlyAnother(self):
        """The top moves in the same edit that trims it: the top, or a warning."""
        self.move(OFF)
        self.reader = self.doc.addObject("App::FeaturePython", "Reader")
        self.reader.addProperty("App::PropertyLinkSubList", "Refs")
        self.take(self.flat(5))
        self.doc.PadB.Length = 7
        self.move(CORNER)
        if not self.warnings():
            self.assertEqual(self.sub(), self.flat(7))

    def guessed(self, first, face, then):
        """A reader's row kind and the text of its owner after the edit from first to then."""
        self.move(first)
        self.reader = self.doc.addObject("App::FeaturePython", "Reader")
        self.reader.addProperty("App::PropertyLinkSubList", "Refs")
        self.take(face())
        self.move(then)
        self.assertTrue(self.warnings(), "the model no longer makes a guess")
        self.assertNotIn("?", self.sub())
        return self.reader.getStatusString()

    def testConfirmedGuessHasNoWarning(self):
        """The solver finds the face by geometry, and it has the source's name: nothing to check."""
        for z in (0, 5):
            with self.subTest(z=z):
                text = self.guessed(CORNER, lambda: self.flat(z), OTHER_CORNER)
                self.assertEqual(self.sub(), self.flat(z))
                self.assertEqual(text, "Valid")
            self.tearDown()
            self.start()

    def testWrongGuessKeepsItsWarning(self):
        """The corner's wall, gone with the corner: the guess is another face, and says so."""

        def wall():
            return next(
                f"Face{i + 1}"
                for i, f in enumerate(self.cut.Shape.Faces)
                if abs(f.CenterOfMass.y - 6) < 1e-6 and f.CenterOfMass.x > 90
            )

        text = self.guessed(CORNER, wall, ((55, -1, 3), (50, 6, 10)))
        self.assertNotEqual(text, "Valid")

    def testLastPieceIsAskedFirst(self):
        """A groove splits the top in two rings; one goes while the box trims the one left (ops#1568).

        The reader of the ring that is gone is never on the other one without a warning, whichever
        rule could find it, and both are back once the groove and the box are.
        """
        trims = {"inner": ((85, 10, -2), (10, 6, 10)), "outer": CORNER}
        areas = {"inner": 192.0, "outer": 720.0}
        for lost, left in (("inner", "outer"), ("outer", "inner")):
            for apart in (False, True):
                with self.subTest(lost=lost, apart=apart):
                    self.groove()
                    self.move(OFF)

                    def ring(name):
                        found = [
                            f"Face{i + 1}"
                            for i, f in enumerate(self.cut.Shape.Faces)
                            if abs(f.CenterOfMass.z - 5) < 1e-6 and abs(f.Area - areas[name]) < 1e-6
                        ]
                        self.assertEqual(len(found), 1)
                        return found[0]

                    readers = {}
                    for name in areas:
                        reader = self.doc.addObject("App::FeaturePython", "Reader" + name)
                        reader.addProperty("App::PropertyLinkSubList", "Refs")
                        reader.Refs = [(self.cut, [ring(name)])]
                        readers[name] = reader
                    self.doc.recompute()
                    if apart:
                        self.move(trims[left])
                    self.leave(left)
                    self.move(trims[left])
                    self.reader = readers[lost]
                    self.assertNotQuiet()
                    self.leave("both")
                    self.move(OFF)
                    for name, reader in readers.items():
                        self.reader = reader
                        self.assertEqual((name, self.sub(), self.warnings()), (name, ring(name), []))
                self.tearDown()
                self.start()
