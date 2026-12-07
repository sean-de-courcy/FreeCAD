# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1334)

"""B2's split exemption, in a document without the reference solver: a reference whose element
splits into pieces that together hold its size binds to a piece (a split, warned); one whose
element is cut down to slivers that don't add up to half its size breaks (a remnant, B2).

Designed geometry. A box 40 x 40 x 10 (a padded square), and a pocket 5 deep from the top whose
profile starts as a notch 1 wide and 5 long (inside the box) at the edge y = 0 (the top stays one face). A datum
point sits at the centre of mass of the pocket's top face. The edit:
- split: the notch becomes a slot across the top, x 29..30: two pieces, 29 x 40 and 10 x 40,
  1560 of the old 1595 (the smaller piece alone is 25 %, under B2's half). The name guess takes the
  first match, here the small piece; the test checks that it did, so a change of that order fails
  the test instead of passing it without reaching B2;
- slivers: the notch becomes a rectangle x 2..38 across the top: two strips 2 x 40, 160 of 1595.
The expected point in the split case is the centre of mass of the piece its sub names; in the
slivers case the support is missing ('?'), the point invalid.
"""

import unittest

import FreeCAD as App
import Part
import Sketcher  # noqa: F401  (registers the sketch type)

V = App.Vector
L, T, DEPTH = 40.0, 10.0, 5.0
OLD = L * L - 1 * 5  # the notched top's area


class TestRemnantSplit(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("RemnantSplit")
        self.Doc.ReferenceSolver = False  # new documents start with it on (ops#7 Q7)

    def tearDown(self):
        App.closeDocument(self.Doc.Name)

    @staticmethod
    def rectangle(x0, y0, x1, y1):
        p = [V(x0, y0), V(x1, y0), V(x1, y1), V(x0, y1)]
        return [Part.LineSegment(a, b) for a, b in zip(p, p[1:] + p[:1])]

    def build(self):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        square = self.Doc.addObject("Sketcher::SketchObject", "Square")
        body.addObject(square)
        square.addGeometry(self.rectangle(0, 0, L, L), False)
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = square
        pad.Length = T
        self.cut = self.Doc.addObject("Sketcher::SketchObject", "Cut")
        body.addObject(self.cut)
        self.cut.Placement = App.Placement(V(0, 0, T), App.Rotation())
        self.cut.addGeometry(self.rectangle(29, -1, 30, 5), False)
        self.pocket = body.newObject("PartDesign::Pocket", "Pocket")
        self.pocket.Profile = self.cut
        self.pocket.Length = DEPTH
        self.Doc.recompute()
        self.body = body
        top = self.topFaces()
        self.assertEqual(len(top), 1, "the notch leaves the top one face")
        point = body.newObject("PartDesign::Point", "TopCentre")
        point.AttachmentSupport = [(self.pocket, top[0])]
        point.MapMode = "CenterOfMass"
        self.Doc.recompute()
        self.assertTrue(point.isValid(), point.getStatusString())
        return point

    def topFaces(self):
        """The pocket's faces in the plane z = T, by index name"""
        names = []
        for i, face in enumerate(self.pocket.Shape.Faces, 1):
            if isinstance(face.Surface, Part.Plane) and abs(face.BoundBox.ZMin - T) < 1e-7 \
                    and abs(face.BoundBox.ZMax - T) < 1e-7:
                names.append(f"Face{i}")
        return names

    def recut(self, x0, x1):
        geometry = self.cut.Geometry
        for line, new in zip(geometry, self.rectangle(x0, -1, x1, L + 1)):
            line.StartPoint, line.EndPoint = new.StartPoint, new.EndPoint
        self.cut.Geometry = geometry
        self.Doc.recompute()

    @staticmethod
    def subsOf(point):
        return [sub for _, subs in point.AttachmentSupport for sub in subs]

    def testSplitPieceBinds(self):
        """The top splits in two pieces that hold its size: the one entry binds to a piece"""
        point = self.build()
        self.recut(29, 30)
        top = self.topFaces()
        self.assertEqual(len(top), 2, f"the slot splits the top: {top}")
        subs = self.subsOf(point)
        self.assertEqual(len(subs), 1)
        self.assertTrue(point.isValid(), point.getStatusString())
        self.assertIn(subs[0], top, f"support {subs}, top pieces {top}")
        piece = self.pocket.Shape.getElement(subs[0])
        self.assertLess(piece.Area, OLD / 2, "the entry took the small piece: B2 judges it")
        self.assertLess((point.Placement.Base - piece.CenterOfMass).Length, 1e-6)

    def testSliversBreak(self):
        """The top is cut down to two strips, a tenth of its size: the entry breaks, loudly"""
        point = self.build()
        self.recut(2, 38)
        top = self.topFaces()
        self.assertEqual(len(top), 2, f"two strips stay: {top}")
        subs = self.subsOf(point)
        self.assertEqual(len(subs), 1)
        self.assertIn("?", subs[0], f"a remnant's reference breaks: {subs}")
        self.assertFalse(point.isValid())


if __name__ == "__main__":
    unittest.main()
