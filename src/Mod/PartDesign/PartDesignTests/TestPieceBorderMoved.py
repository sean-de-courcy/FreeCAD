# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1455 (design C): a sketch keeps its piece of a cut edge when the border moves into it.

A cut leaves an edge in pieces and a sketch projects one of them. An edit moves the border: the
referenced piece gets shorter, and the next one reaches into its old extent and runs on past it.
Both keep their names. The solver broke the reference; now the piece that kept the name is taken,
with a warning, if it alone holds the old centre.

Designed geometry only. A plate 60 x 20 x 10; its top front edge (y = 0, z = 10) is left in pieces
in two ways. `slots`: two slots 2 wide, at x A..A+2 and 43..45, 3 deep: gaps between the pieces.
`boss`: a boss x A..43 on top, flush with the front: the pieces share their end points. A is 15.
"""

import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-6


class TestPieceBorderMoved(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("PieceBorderMoved")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # -- the model -----------------------------------------------------------------------------

    def sketch(self, name, z=0):
        sk = self.body.newObject("Sketcher::SketchObject", name)
        sk.AttachmentSupport = (self.body.Origin.OriginFeatures[3], [""])
        sk.MapMode = "FlatFace"
        sk.AttachmentOffset = App.Placement(V(0, 0, z), App.Rotation())
        return sk

    def rect(self, sk, x0, y0, x1, y1):
        """A rectangle held by four dimensions; the indices of x0's and x1's."""
        n, c = sk.GeometryCount, sk.ConstraintCount
        p = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
        sk.addConstraint([C("Coincident", n + i, 2, n + (i + 1) % 4, 1) for i in range(4)])
        sk.addConstraint([C("Horizontal", n), C("Horizontal", n + 2)])
        sk.addConstraint([C("Vertical", n + 1), C("Vertical", n + 3)])
        sk.addConstraint([C("DistanceX", -1, 1, n, 1, x0), C("DistanceY", -1, 1, n, 1, y0)])
        sk.addConstraint([C("DistanceX", -1, 1, n + 1, 2, x1), C("DistanceY", -1, 1, n + 1, 2, y1)])
        return c + 8, c + 10

    def build(self, model="slots", consumer="sketch", middle=False):
        self.model = model
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        base = self.sketch("Base")
        self.rect(base, 0, 0, 60, 20)
        plate = self.body.newObject("PartDesign::Pad", "Plate")
        plate.Profile, plate.Length = base, 10
        self.cut = self.sketch("Cut", 10)
        if model == "slots":
            self.x0, self.x1 = self.rect(self.cut, 15, -1, 17, 3)
            self.rect(self.cut, 43, -1, 45, 3)
            self.tool = self.body.newObject("PartDesign::Pocket", "Tool")
            self.tool.Length = 3
        else:
            self.x0, self.x1 = self.rect(self.cut, 15, 0, 43, 20)[0], None
            self.tool = self.body.newObject("PartDesign::Pad", "Tool")
            self.tool.Length = 5
        self.tool.Profile = self.cut
        self.tool.Refine = False
        self.doc.recompute()
        gap = 2 if model == "slots" else 0
        end, mid = self.edge(0, 15), self.edge(15 + gap, 43)
        if consumer == "chamfer":
            self.user = self.body.newObject("PartDesign::Chamfer", "Chamfer")
            self.user.Base, self.user.Size = (self.tool, [end]), 1
        else:
            self.user = self.sketch("Use")
            self.user.addExternal(self.tool.Name, end)
            if middle:
                self.user.addExternal(self.tool.Name, mid)
            # one point on each end of the projected edge
            self.user.addGeometry(Part.Point(V(-1, -1, 0)))
            self.user.addGeometry(Part.Point(V(14, -1, 0)))
            self.user.addConstraint([C("Coincident", 0, 1, -3, 1), C("Coincident", 1, 1, -3, 2)])
        self.doc.recompute()
        if consumer == "sketch":
            self.assertEnds(15, warned=False)

    def edge(self, a, b):
        ends = {(a, 0, 10), (b, 0, 10)}
        found = [
            f"Edge{i + 1}"
            for i, e in enumerate(self.tool.Shape.Edges)
            if {tuple(round(c, 6) for c in v.Point) for v in e.Vertexes} == ends
        ]
        self.assertEqual(len(found), 1, (a, b))
        return found[0]

    def move(self, a):
        if self.x1 is not None:
            # the far side first or last, so that the slot never turns over
            pairs = [(self.x0, a), (self.x1, a + 2)]
            now = self.cut.getDatum(self.x0).Value
            for index, value in pairs if a < now else reversed(pairs):
                self.cut.setDatum(index, App.Units.Quantity(f"{value} mm"))
        else:
            self.cut.setDatum(self.x0, App.Units.Quantity(f"{a} mm"))
        self.doc.recompute()
        self.assertTrue(self.tool.isValid())

    # -- what the consumer got -----------------------------------------------------------------

    def links(self):
        return [s for _, subs in self.user.ExternalGeometry for s in subs]

    def assertEnds(self, a, warned):
        xs = sorted(round(g.X, 6) for g in self.user.Geometry)
        self.assertEqual(xs, [0, a], self.user.getStatusString())
        self.assertFalse([s for s in self.links() if s.startswith("?")])
        self.assertTrue(self.user.isValid())
        self.assertEqual("Warning" in self.user.State, warned, self.user.getStatusString())

    def assertLost(self):
        self.assertTrue([s for s in self.links() if s.startswith("?")], self.links())

    # -- the tests -----------------------------------------------------------------------------

    def testBorderMovesIn(self):
        self.build()
        self.move(12)  # pieces 0..12 and 14..43
        self.assertEnds(12, warned=True)

    def testBorderMovesInNoGap(self):
        self.build("boss")
        self.move(12)
        self.assertEnds(12, warned=True)

    def testMovedBack(self):
        for model in ("slots", "boss"):
            with self.subTest(model):
                self.build(model)
                self.move(12)
                self.move(15)
                # as any guessed piece: the warning stays until the user picks again
                self.assertEnds(15, warned=True)
                self.tearDown()
                self.setUp()

    def testMovedInSteps(self):
        """The old centre is the first one's (7.5), not the last pick's."""
        self.build()
        for a in (12, 9):
            self.move(a)
            self.assertEnds(a, warned=True)
        self.move(6)  # 0..6 holds the last centre, 4.5, but not the first
        self.assertLost()

    def testReopened(self):
        self.build()
        self.move(12)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "border.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.user, self.cut, self.tool = (
                self.doc.getObject(n) for n in ("Use", "Cut", "Tool")
            )
            self.assertEnds(12, warned=True)
            self.move(11)
            self.assertEnds(11, warned=True)

    # What stays as it was

    def testBorderStaysOff(self):
        """The next piece stays off the old extent: only shortened, no warning."""
        self.build()
        self.move(14)
        self.assertEnds(14, warned=False)

    def testNextPieceReferencedToo(self):
        self.build(middle=True)
        self.move(12)
        self.assertEnds(12, warned=False)

    def testCentreInTheNextPiece(self):
        """The next piece now holds the old centre: a cut edge's larger part looks the same."""
        for model in ("slots", "boss"):
            with self.subTest(model):
                self.build(model)
                self.move(5)
                self.assertLost()
                self.tearDown()
                self.setUp()

    def testChamferBreaks(self):
        """A chamfer has to cover the whole old edge."""
        self.build(consumer="chamfer")
        self.move(12)
        self.assertFalse(self.user.isValid())
