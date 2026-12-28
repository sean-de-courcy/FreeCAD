# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1455 (design N): a pick on a pad's cap survives its sketch region gaining an edge.

A profile face is named after all its boundary edges, so a region with one more edge has another
name. An edge between a body's face and the pad's cap was generated from that face: with no face
holding its name, the solver dropped the right edge, which links the new name, and the chamfer on
it warned or lost its edge. A region that still has every edge it had, with edges drawn since the
pick was recorded, is the same region where its cap's edge runs along the old one. A line shared
with a neighbour isn't in the name, so the region on the other side of a kept line, or the one a
region is merged into, can hold every edge too: those break.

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

    def lines(self, *points):
        """An open chain of lines in the region's sketch; the ids."""
        first = self.sk.GeometryCount
        for a, b in zip(points, points[1:]):
            self.sk.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)))
        return list(range(first, self.sk.GeometryCount))

    def among(self, area, draw):
        """The model with the regions `draw` makes, the one of this area padded and picked on."""
        self.build(region=area, draw=draw)

    def build(self, far=False, hole=False, region=False, draw=None):
        self.far = far
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        base = self.sketch("Base", 3)
        self.rect(base, -20, 0, 20, 30)
        block = self.body.newObject("PartDesign::Pad", "Block")
        block.Profile, block.Length = base, 10
        sk = self.sk = self.sketch("Region", 4)  # XZ: x and z of the model, normal -y
        self.y = 5
        sk.AttachmentOffset = App.Placement(V(0, 0, -5), App.Rotation())
        if draw:
            draw()
        else:
            self.rect(sk, -8, 4, 8, 16)  # 2 is the top line, from (8, 16) to (-8, 16)
        name = "InternalFace1"
        if draw and region:
            self.doc.recompute()
            faces = sk.InternalShape.Faces
            index = [i for i, f in enumerate(faces) if abs(f.Area - region) < TOL]
            self.assertEqual(len(index), 1, [f.Area for f in faces])
            name = "InternalFace%d" % (index[0] + 1)
        if hole:
            self.rect(sk, -4, 8, 4, 14)
        self.pad = self.body.newObject("PartDesign::Pad", "Boss")
        self.pad.Profile = (sk, [name]) if region else sk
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
        self.splitAt(1, 16)

    def splitAt(self, x, z):
        """The sketch's line through (x, z) in two there."""
        point = Part.Vertex(V(x, z, 0))
        shapes = [g.toShape() for g in self.sk.Geometry]
        lines = [i for i, s in enumerate(shapes) if s.distToShape(point)[0] < TOL]
        self.assertEqual(len(lines), 1)
        self.sk.split(lines[0], V(x, z, 0))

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

    # A guard: a hole isn't in the region's name
    def testRegionGainsAHole(self):
        self.build()
        self.follows(lambda: self.rect(self.sk, -3, 11, 3, 14), self.move)

    def testPickedByRegion(self):
        """The pad's profile picked as a region of the sketch."""
        self.build(region=True)
        self.follows(self.split, self.move)

    def cutCorner(self):
        """The corner (8, 16) cut by a line from (5, 16) to (8, 13); the id of the line."""
        self.corner((5, 16), (8, 13))
        self.cut = self.lines((5, 16), (8, 13))[0]

    def corner(self, top, side):
        self.sk.deleteAllConstraints()
        geometry = self.sk.Geometry
        geometry[2].StartPoint, geometry[1].EndPoint = V(*top, 0), V(*side, 0)
        self.sk.Geometry = geometry

    def testCornerCutAndMoved(self):
        self.build()
        self.follows(self.cutCorner, self.move)

    # The region is back to four edges, one less than the name the pick now has: its place finds
    # it, with a warning
    def testCornerCutThenRestored(self):
        self.build()
        self.follows(self.cutCorner, self.move)
        self.sk.delGeometry(self.cut)
        self.corner((8, 16), (8, 16))
        self.doc.recompute()
        self.assertTrue(self.chamfer.isValid(), self.chamfer.getStatusString())
        self.assertFalse(self.silent())
        self.assertEqual(self.held(), [n for n, _ in self.edges(self.pad.Shape)])

    def testSplitInThree(self):
        for far in (False, True):
            with self.subTest(far=far):
                self.tearDown()
                self.setUp()
                self.build(far=far)
                self.follows(self.split, lambda: self.splitAt(4, 16), self.move)

    # Two regions in one sketch, a line of each split: each pick keeps to its own
    def testBothRegionsGrow(self):
        def draw():
            self.rect(self.sk, -8, 4, 8, 16)
            self.rect(self.sk, 11, 4, 18, 13)

        self.build(draw=draw, region=None)
        self.follows(self.split, lambda: self.splitAt(14, 13), self.move)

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

    def few(self, *edits):
        for edit in edits:
            edit()
        self.doc.recompute()
        self.assertFalse(self.silent(), "%s %s" % (self.held(), self.edges(self.pad.Shape)))

    def triangle(self):
        """A triangle right of x = 0 and a region around it: only the line there is its own."""
        self.lines((0, 4), (0, 16))
        self.inner = self.lines((0, 16), (8, 11), (0, 4))
        self.outer = self.lines((0, 16), (16, 16), (16, 4), (0, 4))

    # The line stays, the triangle goes, and a region is drawn on the line's other side
    def testRegionAcrossAKeptLine(self):
        def across():
            self.sk.delGeometries(self.inner + self.outer)
            self.lines((0, 16), (-12, 16), (-12, 4), (0, 4))

        for edits in ((across,), (across, self.move)):
            with self.subTest(edits=len(edits)):
                self.tearDown()
                self.setUp()
                self.among(48, self.triangle)
                self.few(*edits)

    # As above with two lines kept and one arc drawn: most of the new region's edges are old ones
    def testRegionAcrossTwoKeptLines(self):
        def draw():
            self.lines((0, 4), (0, 13), (0, 16))
            self.inner = self.lines((0, 16), (8, 11), (0, 4))
            self.outer = self.lines((0, 16), (16, 16), (16, 4), (0, 4))

        def across():
            self.sk.delGeometries(self.inner + self.outer)
            self.sk.addGeometry(Part.Arc(V(0, 16, 0), V(-6, 10, 0), V(0, 4, 0)))

        for far in (False, True):
            for edits in ((across,), (across, self.move)):
                with self.subTest(far=far, edits=len(edits)):
                    self.tearDown()
                    self.setUp()
                    self.build(far=far, region=48, draw=draw)
                    self.few(*edits)

    # The top line kept alone, and a region drawn above it that comes round over the old place
    def testRegionRoundAKeptLine(self):
        def draw():
            self.lines((8, 16), (-8, 16))
            self.shared = self.lines((-8, 16), (-8, 4), (8, 4), (8, 16))
            self.outer = self.lines((-8, 16), (-12, 16), (-12, 1), (12, 1), (12, 16), (8, 16))

        def around():
            self.sk.delGeometries(self.shared + self.outer)
            points = (-8, 16), (-8, 17), (13, 17), (13, 4), (-8, 4), (-8, 15), (8, 15), (8, 16)
            self.lines(*points)

        for edits in ((around,), (around, self.move)):
            with self.subTest(edits=len(edits)):
                self.tearDown()
                self.setUp()
                self.among(192, draw)
                self.few(*edits)

    def testMergedIntoTheRegionAround(self):
        self.among(48, self.triangle)
        self.few(lambda: self.sk.delGeometries(self.inner), self.move)

    # The larger part of a divided shape, named after three of its four edges: the whole holds two
    # old regions, and its lines were there when the pick was recorded
    def testMergedAsTheLargerPart(self):
        def draw():
            self.lines((0, 16), (-8, 16), (-8, 4), (0, 4))
            self.divider = self.lines((0, 4), (0, 16))
            self.lines((0, 4), (8, 10), (0, 16))

        self.among(96, draw)
        self.few(lambda: self.sk.delGeometries(self.divider), self.move)

    # The region goes 17 along the pick, all its length, as a line of it is split, and
    # another is drawn on its old place
    def testAnotherRegionOnTheOldPlace(self):
        def swap():
            self.split()
            self.sk.deleteAllConstraints()
            geometry = self.sk.Geometry
            for g in geometry:
                g.StartPoint, g.EndPoint = g.StartPoint + V(17, 0, 0), g.EndPoint + V(17, 0, 0)
            self.sk.Geometry = geometry
            self.rect(self.sk, -8, 4, 8, 16)

        for edits in ((swap,), (swap, self.move)):
            with self.subTest(edits=len(edits)):
                self.tearDown()
                self.setUp()
                self.build()
                self.few(*edits)

    # One of two halves: the whole is no more one than the other
    def testHalvesMerged(self):
        def draw():
            self.lines((0, 16), (-8, 16), (-8, 4), (0, 4))
            self.divider = self.lines((0, 4), (0, 16))
            self.lines((0, 4), (7, 4), (7, 16), (0, 16))

        self.among(96, draw)
        self.few(lambda: self.sk.delGeometries(self.divider), self.move)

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
