# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1506: a reference to a cut face is still on that face after two edits in a row.

A box cuts a compound of three slabs, 40 x 30 x 5 at x = 0, 60 and 120. A reader takes the front
face (y = 0) of the middle slab. The box first stands off the slabs, then cuts a front corner off,
then takes a slit out behind the front, which leaves the front face whole again. A lookup that gave
the reader's record the name of the face the first edit left, a name made from one of its edges,
went on to the slab's end face at x = 60 at the second edit, without a warning: that face had the
name by then. The record has to keep the name of the face the reader took.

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
SLITS = {"from the end": ((60, 12, -2), (65, 1, 10)), "past the end": ((59, 12, -2), (42, 1, 10))}


class TestTwoEditsKeepTheFace(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TwoEdits")
        self.doc.HistoryAlgorithm = "V2"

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

    def build(self, every_face):
        plate = self.doc.addObject("Part::Compound", "Plate")
        plate.Links = [self.slab(t, x) for t, x in zip("ABC", (0, 60, 120))]
        self.box = self.doc.addObject("Part::Box", "Box")
        self.cut = self.doc.addObject("Part::Cut", "Cut")
        self.cut.Base, self.cut.Tool, self.cut.Refine = plate, self.box, False
        self.move(OFF)
        reader = self.doc.addObject("App::FeaturePython", "Reader")
        reader.addProperty("App::PropertyLinkSubList", "Refs")
        front = self.front()
        names = [f"Face{i + 1}" for i in range(len(self.cut.Shape.Faces))]
        names = names if every_face else [front]
        self.at = names.index(front)
        reader.Refs = [(self.cut, names)]
        self.doc.recompute()
        self.reader = reader

    def move(self, place):
        self.box.Placement.Base = V(*place[0])
        self.box.Length, self.box.Width, self.box.Height = place[1]
        self.doc.recompute()
        self.assertTrue(self.cut.isValid())

    def front(self):
        """The middle slab's front face, found by where it is."""
        found = [
            f"Face{i + 1}"
            for i, f in enumerate(self.cut.Shape.Faces)
            if abs(f.CenterOfMass.y) < 1e-6 and 60 < f.CenterOfMass.x < 100
        ]
        self.assertEqual(len(found), 1)
        return found[0]

    def assertOnFront(self):
        subs = [s for _, names in self.reader.Refs for s in names]
        self.assertEqual(subs[self.at], self.front())

    def reopen(self, path):
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        self.box, self.cut, self.reader = (self.doc.getObject(n) for n in ("Box", "Cut", "Reader"))

    def testCornerThenSlit(self):
        for every_face in (False, True):
            for name, slit in SLITS.items():
                with self.subTest(slit=name, every_face=every_face):
                    self.build(every_face)
                    self.move(CORNER)
                    self.assertOnFront()
                    self.move(slit)
                    self.assertOnFront()
                    self.move(OFF)
                    self.assertOnFront()
                self.tearDown()
                self.setUp()

    def testReopenedBetween(self):
        self.build(False)
        self.move(CORNER)
        with tempfile.TemporaryDirectory() as folder:
            self.reopen(os.path.join(folder, "two.FCStd"))
            self.assertOnFront()
            self.move(SLITS["from the end"])
            self.assertOnFront()
