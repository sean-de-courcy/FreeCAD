# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1455 (L3): a reference to a piece of a cut edge stands for the edge once the pieces join.

A cut that leaves an edge in pieces names each as a modification of the edge's own name N. When an
edit takes the cut away, the edge is whole again and carries N itself: the old name is a piece of
the new one's, the reverse of a split. The reference broke ("no top agreement") though its edge was
there, longer. It now resolves to the whole edge, with a warning (record `rejoin`), when no other
element holds a piece of N and the edge lies on the saved curve over the saved piece, or, moved,
still runs through the saved piece's middle. Onshape follows it too, also when the circle then
moves (ora28 E, Eend, C).

Designed geometry only. A box 40 x 20 x 10; slots across it in x (y intervals, 6 deep) made before
a D pocket 5 deep: the arc r 5 about (15, 10) on its -x side and its chord x = 15. The pocket's
floor arc at z = 5 runs from y = 5 to y = 15 over x = 10; the slots cut it in pieces.
"""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
THREE = ((6.5, 7), (13, 13.5))  # two slots: a long middle piece and two short ends
HALVES = ((9, 11),)
CLEAR = ((16.5, 17), (18, 18.5))


class TestCutEdgeRejoined(unittest.TestCase):
    straight = False  # the pocket's floor edge is a line instead of the arc

    def setUp(self):
        self.doc = App.newDocument("CutEdgeRejoined")
        self.doc.UndoMode = 1

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # -- the model -----------------------------------------------------------------------------

    def sketch(self, name, z):
        sk = self.body.newObject("Sketcher::SketchObject", name)
        sk.AttachmentSupport = (self.body.Origin.OriginFeatures[3], [""])
        sk.MapMode = "FlatFace"
        sk.AttachmentOffset = App.Placement(V(0, 0, z), App.Rotation())
        return sk

    def rect(self, sk, x0, y0, x1, y1):
        """A rectangle; returns the indices of its y0 and y1 datums."""
        g = sk.GeometryCount
        p = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
        sk.addConstraint([C("Coincident", g + i, 2, g + (i + 1) % 4, 1) for i in range(4)])
        sk.addConstraint([C("Horizontal", g), C("Horizontal", g + 2)])
        sk.addConstraint([C("Vertical", g + 1), C("Vertical", g + 3)])
        sk.addConstraint([C("DistanceX", -1, 1, g, 1, x0), C("DistanceX", -1, 1, g + 1, 2, x1)])
        low = sk.addConstraint(C("DistanceY", -1, 1, g, 1, y0))
        high = sk.addConstraint(C("DistanceY", -1, 1, g + 1, 2, y1))
        return low, high

    def build(self, slots, *use):
        """The model, and a sketch with the floor edge's pieces at the indexes `use`."""
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        base = self.sketch("SkBase", 0)
        self.rect(base, 0, 0, 40, 20)
        pad = self.body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = base, 10
        self.step = self.sketch("SkStep", 10)
        self.slots = [self.rect(self.step, -1, y0, 41, y1) for y0, y1 in slots]
        cut = self.body.newObject("PartDesign::Pocket", "Step")
        cut.Profile, cut.Length = self.step, 6
        sk = self.d = self.sketch("SkD", 10)
        if self.straight:
            self.rect(sk, 10, 5, 15, 15)
        else:
            circle = Part.Circle(V(15, 10, 0), V(0, 0, 1), 5)
            sk.addGeometry(Part.ArcOfCircle(circle, math.pi / 2, 3 * math.pi / 2))
            sk.addGeometry(Part.LineSegment(V(15, 5, 0), V(15, 15, 0)))
            sk.addConstraint([C("Coincident", 0, 2, 1, 1), C("Coincident", 0, 1, 1, 2)])
            sk.addConstraint([C("Vertical", 1), C("PointOnObject", 0, 3, 1)])
            self.cx = sk.addConstraint(C("DistanceX", -1, 1, 0, 3, 15))
            sk.addConstraint(C("DistanceY", -1, 1, 0, 3, 10))
            self.r = sk.addConstraint(C("Radius", 0, 5))
        self.pocket = self.body.newObject("PartDesign::Pocket", "DPocket")
        self.pocket.Profile, self.pocket.Length = sk, 5
        self.doc.recompute()
        self.assertTrue(self.pocket.isValid(), self.pocket.getStatusString())
        self.assertEqual((self.step.solve(), self.d.solve()), (0, 0))
        self.s3 = self.sketch("SkUse", 5)
        names = [self.pieces()[i][0] for i in use]
        for name in names:
            # a piece by its own name (an encoder change must not empty these tests)
            mapped = self.pocket.Shape.getElementMappedName(name)
            self.assertIn(";CUT;0;E;0;MOD;", mapped)
            self.s3.addExternal("DPocket", name)
        self.doc.recompute()
        self.assertEqual(self.links(), names)
        self.assertTrue(self.clean())

    def pieces(self):
        """The pieces of the floor's left edge (name, length), from low to high y."""
        found = []
        for i, e in enumerate(self.pocket.Shape.Edges):
            m = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
            arc = type(e.Curve).__name__ == "Circle"
            if abs(m.z - 5) > 1e-9 or arc == self.straight:
                continue
            if self.straight and any(abs(v.X - 10) > 1e-9 for v in e.Vertexes):
                continue
            found.append((m.y, "Edge%d" % (i + 1), e.Length))
        return [(name, length) for _, name, length in sorted(found)]

    def edit(self, slots=None, cx=None, r=None):
        """One recompute for all of it."""
        for (low, high), (y0, y1) in zip(self.slots, slots or ()):
            # the side in front first: the slot never turns inside out on the way
            moves = [(high, y1), (low, y0)]
            if y1 < self.step.Constraints[high].Value:
                moves.reverse()
            for k, y in moves:
                self.step.setDatum(k, self.mm(y))
        if cx is not None:
            self.d.setDatum(self.cx, self.mm(cx))
        if r is not None:
            self.d.setDatum(self.r, self.mm(r))
        self.doc.recompute()
        self.assertTrue(self.pocket.isValid(), self.pocket.getStatusString())

    @staticmethod
    def mm(value):
        return App.Units.Quantity("%.9g mm" % value)

    # -- what is asserted ----------------------------------------------------------------------

    def links(self):
        return [s for _, subs in self.s3.ExternalGeometry for s in subs]

    def clean(self):
        return "Warning" not in self.s3.State

    def assertWhole(self, cx=15, r=5):
        """Every reference is the one floor arc, its external geometry on it, and warned."""
        [(name, length)] = self.pieces()
        self.assertAlmostEqual(length, math.pi * r, 7)
        self.assertEqual(set(self.links()), {name})
        arcs = self.s3.ExternalGeo[2:]
        self.assertGreaterEqual(len(arcs), 1)
        for g in arcs:
            self.assertAlmostEqual(g.length(), math.pi * r, 7)
            self.assertLess(g.Center.distanceToPoint(V(cx, 10, 0)), 1e-7)
        self.assertFalse(self.clean())

    def assertPiece(self, i, count=3):
        """The reference is the piece at `i` of `count`, plainly."""
        pieces = self.pieces()
        self.assertEqual(len(pieces), count)
        self.assertEqual(self.links(), [pieces[i][0]])
        self.assertAlmostEqual(self.s3.ExternalGeo[2].length(), pieces[i][1], 7)
        self.assertTrue(self.clean())

    def assertBroken(self):
        self.assertTrue(all(s.startswith("?") for s in self.links()), self.links())
        self.assertFalse(self.clean())

    # -- joined again on the saved curve ---------------------------------------------------------

    def testMiddlePiece(self):
        self.build(THREE, 1)
        self.edit(CLEAR)
        self.assertWhole()

    def testLowEndPiece(self):
        self.build(THREE, 0)
        self.edit(CLEAR)
        self.assertWhole()

    def testHighEndPiece(self):
        self.build(THREE, 2)
        self.edit(CLEAR)
        self.assertWhole()

    def testLowerHalf(self):
        self.build(HALVES, 0)
        self.edit(((17, 18),))
        self.assertWhole()

    def testUpperHalf(self):
        self.build(HALVES, 1)
        self.edit(((17, 18),))
        self.assertWhole()

    def testStraightEdge(self):
        self.straight = True
        self.build(THREE, 1)
        self.edit(CLEAR)
        [(name, length)] = self.pieces()
        self.assertAlmostEqual(length, 10, 7)
        self.assertEqual(self.links(), [name])
        self.assertAlmostEqual(self.s3.ExternalGeo[2].length(), 10, 7)
        self.assertFalse(self.clean())

    def testTwoPiecesInOneSketch(self):
        self.build(THREE, 0, 1)
        self.edit(CLEAR)
        self.assertWhole()

    def testFilletOnAPieceTakesTheWholeEdge(self):
        """As Onshape's: the fillet of the piece becomes the fillet of the whole floor arc."""
        self.build(THREE, 1)
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (self.pocket, [self.pieces()[1][0]])
        fillet.Radius = 0.5
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.edit(CLEAR)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(fillet.Base[1], [self.pieces()[0][0]])

    # -- after it --------------------------------------------------------------------------------

    def testThenTheCircleMoves(self):
        self.build(THREE, 1)
        self.edit(CLEAR)
        self.edit(cx=18)
        self.assertWhole(cx=18)
        self.edit(r=4)
        self.assertWhole(cx=18, r=4)

    def testSlotsBackGiveThePieceAgain(self):
        self.build(THREE, 1)
        self.edit(CLEAR)
        self.edit(THREE)
        self.assertPiece(1)

    def testUndoAndRedo(self):
        self.build(THREE, 1)
        self.doc.openTransaction("clear")
        self.edit(CLEAR)
        self.doc.commitTransaction()
        self.assertWhole()
        self.doc.undo()
        self.doc.recompute()
        self.assertPiece(1)
        self.doc.redo()
        self.doc.recompute()
        self.assertWhole()

    def testSaveAndReopen(self):
        self.build(THREE, 1)
        self.edit(CLEAR)
        folder = tempfile.mkdtemp(prefix="CutEdgeRejoined")
        path = os.path.join(folder, "CutEdgeRejoined.FCStd")
        try:
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
        finally:
            os.remove(path)
            os.rmdir(folder)
        self.step, self.d, self.s3, self.pocket = (
            self.doc.getObject(n) for n in ("SkStep", "SkD", "SkUse", "DPocket")
        )
        self.assertWhole()
        self.edit(THREE)
        self.assertPiece(1)

    # -- the cut and the circle in one edit ------------------------------------------------------

    def testCircleThroughThePiecesMiddleInTheSameEdit(self):
        """r 6 about (16, 10) still runs through (10, 10), the saved piece's middle."""
        self.build(THREE, 1)
        self.edit(CLEAR, cx=16, r=6)
        self.assertWhole(cx=16, r=6)

    def testCircleMovedAwayInTheSameEditBreaks(self):
        self.build(THREE, 1)
        self.edit(CLEAR, cx=18)
        self.assertBroken()

    def testCircleThroughTheMiddleWithAnEndGoneBreaks(self):
        """The same circle, but a slot takes the arc below y 8.5: an end of the piece (y 7..13)."""
        self.build(THREE, 1)
        self.edit(((3, 8.5), (18, 18.5)), cx=16, r=6)
        self.assertEqual(len(self.pieces()), 1)
        self.assertBroken()

    # -- not the edge joined again ---------------------------------------------------------------

    def testThePiecesOwnStretchGoneBreaks(self):
        """The low end's stretch goes under a slot (y 4..7); what is left of the arc is longer, in
        one piece and carries the edge's plain name, but doesn't hold the saved piece."""
        self.build(THREE, 0)
        self.edit(((4, 7), (17, 18)))
        self.assertEqual(len(self.pieces()), 1)
        self.assertGreater(self.pieces()[0][1], 4)
        self.assertBroken()

    def testASlotOverThePiecesEndBreaks(self):
        """The slot slides over the upper half's end (y 13.5..16): the rest of the arc still runs
        through that piece's middle, on the same circle, but has lost its end."""
        self.build(HALVES, 1)
        self.edit(((13.5, 16),))
        [(name, length)] = self.pieces()
        self.assertGreater(length, self.s3.ExternalGeo[2].length())
        self.assertBroken()

    def testStillInPiecesIsUnchanged(self):
        self.build(THREE, 1)
        self.edit(((6.7, 7.2), (13.2, 13.7)))
        self.assertPiece(1)
