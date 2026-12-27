# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1455 (design N): a pick on a pad's cap survives its sketch region gaining an edge.

A profile face is named after all its boundary edges, so a region with one more edge has another
name. An edge between a body's face and the pad's cap was generated from that face: with no face
holding its name, the solver dropped the right edge, which links the new name, and the chamfer on
it warned or lost its edge. A region that still has every edge it had is the same region.

Designed geometry only. A block x -20..20, y 0..30, z 0..10. A rectangle x -8..8, z 4..16 in the
plane y = 5, padded 15 to y = 20: above the block it is a boss whose start cap (y = 5) and far cap
(y = 20) each meet the block's top in an edge. A chamfer of 1 on one of them adds half its length.
"""

import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
TOL = 1e-6


class TestRegionGrownPick(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("RegionGrownPick")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # -- the model -----------------------------------------------------------------------------

    def rect(self, sk, x0, y0, x1, y1):
        g = sk.GeometryCount
        p = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
        sk.addConstraint([C("Coincident", g + i, 2, g + (i + 1) % 4, 1) for i in range(4)])
        return g

    def sketch(self, name, plane):
        sk = self.body.newObject("Sketcher::SketchObject", name)
        sk.AttachmentSupport = (self.body.Origin.OriginFeatures[plane], [""])
        sk.MapMode = "FlatFace"
        return sk

    def build(self, far=False, hole=False, region=False):
        self.far = far
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        base = self.sketch("Base", 3)
        self.rect(base, -20, 0, 20, 30)
        block = self.body.newObject("PartDesign::Pad", "Block")
        block.Profile, block.Length = base, 10
        sk = self.sk = self.sketch("Region", 4)  # XZ: x and z of the model, normal -y
        self.y = 5
        sk.AttachmentOffset = App.Placement(V(0, 0, -5), App.Rotation())
        self.rect(sk, -8, 4, 8, 16)  # 2 is the top line, from (8, 16) to (-8, 16)
        if hole:
            self.rect(sk, -4, 8, 4, 14)
        self.pad = self.body.newObject("PartDesign::Pad", "Boss")
        self.pad.Profile = (sk, ["InternalFace1"]) if region else sk
        self.pad.Length, self.pad.Reversed = 15, True
        self.doc.recompute()
        box = self.pad.Shape.BoundBox
        self.assertAlmostEqual(box.YMax, 30, delta=TOL)
        self.assertAlmostEqual(box.ZMax, 16, delta=TOL)
        self.chamfer = self.body.newObject("PartDesign::Chamfer", "Chamfer")
        picks = self.edges(self.pad.Shape)
        self.assertEqual(len(picks), 2 if hole else 1)
        self.chamfer.Base, self.chamfer.Size = (self.pad, [n for n, _ in picks[:1]]), 1
        self.doc.recompute()
        self.assertTrue(self.silent(), self.chamfer.getStatusString())

    def edges(self, shape):
        """(name, length) of the edges where the picked cap meets the block's top."""
        y = self.y + (15 if self.far else 0)
        found = []
        for i, e in enumerate(shape.Edges):
            box = e.BoundBox
            if box.XLength > TOL and (V(0, box.YMin, box.ZMin) - V(0, y, 10)).Length < TOL:
                if box.YLength < TOL and box.ZLength < TOL and box.XMax < 8 + 1 and box.XMin > -9:
                    found.append(("Edge%d" % (i + 1), box.XLength))
        return found

    def silent(self):
        return self.chamfer.isValid() and list(self.chamfer.State) == ["Up-to-date"]

    def held(self):
        return sorted(n for n in self.chamfer.Base[1])

    # -- the edits -----------------------------------------------------------------------------

    def split(self):
        """The top line in two: the same region with one more edge."""
        self.sk.split(2, V(1, 16, 0))

    def move(self):
        """The region's plane 3 along y: no edge is where the pick was."""
        self.sk.AttachmentOffset = App.Placement(V(0, 0, -8), App.Rotation())
        self.y = 8

    def slot(self):
        """An open slot x 2..5 from the top line down to z = 8: the cap is a U, its edge two."""
        sk = self.sk
        sk.split(2, V(5, 16, 0))
        rest = [i for i in range(sk.GeometryCount) if self.spans(i, -8, 5)][0]
        sk.split(rest, V(2, 16, 0))
        sk.delGeometry([i for i in range(sk.GeometryCount) if self.spans(i, 2, 5)][0])
        for a, b in (((5, 16), (5, 8)), ((5, 8), (2, 8)), ((2, 8), (2, 16))):
            sk.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)))

    def spans(self, i, x0, x1):
        g = self.sk.Geometry[i]
        xs = sorted((g.StartPoint.x, g.EndPoint.x))
        flat = abs(g.StartPoint.y - 16) + abs(g.EndPoint.y - 16) < TOL
        return flat and abs(xs[0] - x0) + abs(xs[1] - x1) < TOL

    def follows(self, *edits):
        """After the edits the chamfer sits on the picked cap's edge, without a warning."""
        for edit in edits:
            edit()
        self.doc.recompute()
        want = self.edges(self.pad.Shape)
        self.assertEqual(len(want), 1)
        self.assertTrue(self.silent(), self.chamfer.getStatusString())
        self.assertEqual(self.held(), [want[0][0]])
        self.assertAlmostEqual(
            self.chamfer.Shape.Volume, self.pad.Shape.Volume + want[0][1] / 2, delta=TOL
        )

    # -- the region gains an edge --------------------------------------------------------------

    def testSplit(self):
        self.build()
        self.follows(self.split)

    def testSplitAndMoved(self):
        self.build()
        self.follows(self.split, self.move)

    def testFarCapSplit(self):
        self.build(far=True)
        self.follows(self.split)

    def testFarCapSplitAndMoved(self):
        self.build(far=True)
        self.follows(self.split, self.move)

    def testRegionGainsAHole(self):
        self.build()
        self.follows(lambda: self.rect(self.sk, -3, 11, 3, 14), self.move)

    def testPickedByRegion(self):
        """The pad's profile picked as a region of the sketch."""
        self.build(region=True)
        self.follows(self.split, self.move)

    # A guard: the plane alone moves, no name changes
    def testMovedOnly(self):
        self.build()
        self.follows(self.move)

    # -- never one of two silently, never another region's edge ---------------------------------

    def neverSilentlyWrong(self, right):
        """Up-to-date only on every edge in `right`; otherwise a warning or a break."""
        self.doc.recompute()
        self.assertTrue(self.pad.isValid(), self.pad.getStatusString())
        if self.silent():
            self.assertEqual(self.held(), sorted(right()))

    def testSlotThroughThePick(self):
        for moved in (False, True):
            with self.subTest(moved=moved):
                self.tearDown()
                self.setUp()
                self.build()
                self.slot()
                if moved:
                    self.move()
                self.neverSilentlyWrong(lambda: [n for n, _ in self.edges(self.pad.Shape)])
                self.assertEqual(len(self.edges(self.pad.Shape)), 2)

    # The outer loop goes: the former hole is the region now, which holds none of the picked legs
    def testOuterLoopDeleted(self):
        self.build(hole=True)
        self.sk.delGeometries([0, 1, 2, 3])
        self.doc.recompute()
        self.assertTrue(self.pad.isValid(), self.pad.getStatusString())
        self.assertFalse(self.silent())

    # The top line drawn again: the region lost an edge, so its place decides, with a warning at least
    def testEdgeRedrawnAndMoved(self):
        self.build()
        self.sk.delGeometry(2)
        self.sk.addGeometry(Part.LineSegment(V(8, 16, 0), V(1, 16, 0)))
        self.sk.addGeometry(Part.LineSegment(V(1, 16, 0), V(-8, 16, 0)))
        self.move()
        self.doc.recompute()
        self.assertFalse(self.silent())

    # A taper names the caps by index (ops#503's review CC3): as before
    def testTaperOfAGrownRegion(self):
        for far in (False, True):
            with self.subTest(far=far):
                self.tearDown()
                self.setUp()
                self.build(far=far)
                self.split()
                self.pad.TaperAngle = 5
                self.neverSilentlyWrong(lambda: [n for n, _ in self.edges(self.pad.Shape)])


if __name__ == "__main__":
    unittest.main()
