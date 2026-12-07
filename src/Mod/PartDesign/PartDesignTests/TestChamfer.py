# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2011 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

import math
from math import pi
import os
import shutil
import tempfile
import unittest

import FreeCAD
import Part
from parttests import FilletFallbackTest as models


class TestChamfer(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestChamfer")

    def testChamferCubeToOctahedron(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.Chamfer = self.Doc.addObject("PartDesign::Chamfer", "Chamfer")
        self.Chamfer.Base = (self.Box, ["Face" + str(i + 1) for i in range(6)])
        self.Chamfer.Size = 4.999999
        self.Body.addObject(self.Chamfer)
        self.Doc.recompute()
        self.MajorFaces = [face for face in self.Chamfer.Shape.Faces if face.Area > 1e-3]
        self.assertEqual(len(self.MajorFaces), 8)
        # test UseAllEdges property
        self.Chamfer.UseAllEdges = True
        self.Chamfer.Base = (self.Box, [""])  # no subobjects, should still work
        self.Doc.recompute()
        self.MajorFaces = [face for face in self.Chamfer.Shape.Faces if face.Area > 1e-3]
        self.assertEqual(len(self.MajorFaces), 8)
        self.Chamfer.Base = (self.Box, ["Face50"])  # non-existent face, test topo naming resilience
        self.Doc.recompute()
        self.MajorFaces = [face for face in self.Chamfer.Shape.Faces if face.Area > 1e-3]
        self.assertEqual(len(self.MajorFaces), 8)
        self.Chamfer.UseAllEdges = False
        self.Chamfer.Base = (self.Box, ["Face1"])
        self.Doc.recompute()
        self.MajorFaces = [face for face in self.Chamfer.Shape.Faces if face.Area > 1e-3]
        self.assertEqual(len(self.MajorFaces), 9)

    # The result must be a valid solid with the volume the geometry gives, and the base
    # feature's shape must stay valid with no tolerance lowered (ops#12, see TestFillet).

    def _add_box(self, body, length, width, height, position=(0, 0, 0)):
        box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        body.addObject(box)
        box.Length = length
        box.Width = width
        box.Height = height
        box.Placement.Base = FreeCAD.Vector(*position)
        box.Refine = True
        self.Doc.recompute()
        return box

    def _edge_between(self, shape, a, b):
        a, b = FreeCAD.Vector(*a), FreeCAD.Vector(*b)
        for index, edge in enumerate(shape.Edges):
            ends = [vertex.Point for vertex in edge.Vertexes]
            if len(ends) == 2 and (
                (ends[0].isEqual(a, 1e-6) and ends[1].isEqual(b, 1e-6))
                or (ends[0].isEqual(b, 1e-6) and ends[1].isEqual(a, 1e-6))
            ):
                return "Edge" + str(index + 1)
        self.fail("No edge from {} to {}".format(a, b))

    def _add_chamfer(self, body, base, edges, size):
        chamfer = self.Doc.addObject("PartDesign::Chamfer", "Chamfer")
        body.addObject(chamfer)
        chamfer.Base = (base, edges)
        chamfer.Size = size
        self.Doc.recompute()
        return chamfer

    @staticmethod
    def _tolerances(shape):
        return [s.Tolerance for s in shape.Vertexes + shape.Edges + shape.Faces]

    def _assertValidDressUp(self, feature, volume):
        self.assertTrue(feature.isValid(), feature.getStatusString())
        shape = feature.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, places=3)

    def _assertBaseKept(self, base, tolerances):
        # Neither lowered by a repair (ops#12) nor raised by OCCT's maker, which runs on a copy
        # (ops#345)
        self.assertTrue(base.Shape.isValid())
        self.assertEqual(self._tolerances(base.Shape), tolerances)

    def testChamferEndingAgainstFace(self):
        # A step: the lower block's front top edge ends against the riser at x = 20
        for size in (1.0, 3.0, 6.0):
            with self.subTest(size=size):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                self._add_box(body, 40, 20, 10)
                step = self._add_box(body, 20, 20, 20)
                tolerances = self._tolerances(step.Shape)
                edge = self._edge_between(step.Shape, (20, 0, 10), (40, 0, 10))
                chamfer = self._add_chamfer(body, step, [edge], size)
                self._assertValidDressUp(chamfer, 12000 - size**2 / 2 * 20)
                self._assertBaseKept(step, tolerances)

    def testChamferAroundRoundedCorners(self):
        # A block 2a x 2a x h with its vertical corners filleted (radius R), then a chamfer
        # (size s) on one bottom edge. The bottom edges and the corner arcs are tangent, so the
        # chamfer runs around the whole bottom; along each arc its triangular section turns
        # about the corner's axis at the distance R - s / 3 (Pappus).
        a, h, R, s = 50.8, 22.225, 11.3125, 1.5875
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = self._add_box(body, 2 * a, 2 * a, h, (-a, -a, 0))
        rounded = self.Doc.addObject("PartDesign::Fillet", "Fillet")
        body.addObject(rounded)
        rounded.Base = (
            box,
            [self._edge_between(box.Shape, (x, y, 0), (x, y, h)) for x in (-a, a) for y in (-a, a)],
        )
        rounded.Radius = R
        self.Doc.recompute()
        volume1 = (4 * a * a - (4 - pi) * R * R) * h
        self._assertValidDressUp(rounded, volume1)
        tolerances = self._tolerances(rounded.Shape)
        edge = self._edge_between(rounded.Shape, (-a + R, -a, 0), (a - R, -a, 0))
        chamfer = self._add_chamfer(body, rounded, [edge], s)
        path = 4 * (2 * a - 2 * R) + 4 * pi / 2 * (R - s / 3)
        self._assertValidDressUp(chamfer, volume1 - s**2 / 2 * path)
        self._assertBaseKept(rounded, tolerances)

    # Results that the full check rejects too (ops#12, see TestFillet): a 10 mm cube with a fin
    # hanging inward from the front bottom edge, and a chamfer on the back top edge

    def _add_cube_with_fin(self, body, closed=True, bottom_on_own_edges=False):
        V = FreeCAD.Vector
        cube = Part.makeBox(10, 10, 10)
        edge = cube.getElement(self._edge_between(cube, (0, 0, 0), (10, 0, 0)))
        p0, p1, q0, q1 = V(0, 0, 0), V(10, 0, 0), V(0, 5, 5), V(10, 5, 5)
        sides = [edge, Part.makeLine(p1, q1), Part.makeLine(q1, q0)]
        if closed:
            fin = Part.Face(Part.Wire(sides + [Part.makeLine(q0, p0)]))
        else:
            fin = Part.Face(Part.Plane(p0, p1, q0), Part.Wire(sides))
        bottom = next(face for face in cube.Faces if face.CenterOfMass.z < 1e-6)
        if bottom_on_own_edges:
            new_bottom = bottom.copy()
        else:
            new_bottom = Part.Face(bottom.Surface, bottom.OuterWire)
            if bottom.Orientation == "Reversed":
                new_bottom = new_bottom.reversed()
        shape = cube.replaceShape([(bottom, Part.Compound([new_bottom, fin]))])
        self.assertFalse(shape.isValid())
        faces_at_edge = 2 if bottom_on_own_edges else 3
        self.assertEqual(len(shape.ancestorsOfType(edge, Part.Face)), faces_at_edge)
        feature = self.Doc.addObject("Part::Feature", "CubeWithFin")
        feature.Shape = shape
        body.BaseFeature = feature
        self.Doc.recompute()
        return body.BaseFeature

    def testChamferRepairsInvalidResult(self):
        # A closed fin: the repair gives a valid solid, the chamfered cube
        body = self.Doc.addObject("PartDesign::Body", "Body")
        base = self._add_cube_with_fin(body)
        edge = self._edge_between(base.Shape, (0, 10, 10), (10, 10, 10))
        chamfer = self._add_chamfer(body, base, [edge], 1.0)
        self._assertValidDressUp(chamfer, 1000 - 1.0**2 / 2 * 10)

    def testChamferUnrepairableResultFails(self):
        # An open fin: the repair can't close its boundary
        body = self.Doc.addObject("PartDesign::Body", "Body")
        base = self._add_cube_with_fin(body, closed=False)
        edge = self._edge_between(base.Shape, (0, 10, 10), (10, 10, 10))
        chamfer = self._add_chamfer(body, base, [edge], 1.0)
        self.assertFalse(chamfer.isValid())
        self.assertEqual(chamfer.getStatusString(), "Resulting shape is invalid")

    def testChamferRepairLosingSolidFails(self):
        # A closed fin with the bottom face on edges of its own: the repair has no solid
        body = self.Doc.addObject("PartDesign::Body", "Body")
        base = self._add_cube_with_fin(body, bottom_on_own_edges=True)
        edge = self._edge_between(base.Shape, (0, 10, 10), (10, 10, 10))
        chamfer = self._add_chamfer(body, base, [edge], 1.0)
        self.assertFalse(chamfer.isValid())
        self.assertEqual(chamfer.getStatusString(), "Resulting shape is invalid")

    # A feature inserted before a dress-up (ops#82): Body::insertObject makes it the dress-up's
    # BaseFeature and leaves Base on the feature before it. A block 0..20 x 0..10, 10 high, with a
    # chamfer (size 1) on its back top edge; a boss (x 5..9, y 3..7, 3 high) inserted after the
    # block as a user does it: the tip set to the block, the boss added, the tip set back.

    def _add_pad(self, body, name, x0, y0, x1, y1, z, length):
        V = FreeCAD.Vector
        sketch = self.Doc.addObject("Sketcher::SketchObject", name + "Sketch")
        body.addObject(sketch)
        sketch.Placement = FreeCAD.Placement(V(0, 0, z), FreeCAD.Rotation())
        corners = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
        sketch.addGeometry(
            [Part.LineSegment(a, b) for a, b in zip(corners, corners[1:] + corners[:1])], False
        )
        pad = body.newObject("PartDesign::Pad", name)
        pad.Profile = sketch
        pad.Length = length
        self.Doc.recompute()
        return pad

    def _block_with_inserted_boss(self):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = self._add_pad(body, "Block", 0, 0, 20, 10, 0, 10)
        edge = self._edge_between(block.Shape, (0, 10, 10), (20, 10, 10))
        chamfer = self._add_chamfer(body, block, [edge], 1.0)
        body.Tip = block
        boss = self._add_pad(body, "Boss", 5, 3, 9, 7, 10, 3)
        body.Tip = chamfer
        self.Doc.recompute()
        self.assertEqual(chamfer.BaseFeature, boss)
        # The insert reroutes Base onto the inserted boss with its edges (ops#127, a change of
        # BaseFeature moves what follows the base); the edge is the same (the boss doesn't touch it)
        self.assertEqual(chamfer.Base[0], boss)
        self._assertValidDressUp(chamfer, 2000 + 48 - 1.0**2 / 2 * 20)
        return body, block, boss, chamfer

    def testInsertBeforeChamferKeptWhenReferencesChange(self):
        # Another edge of the block added to the chamfer: Base keeps its object, so BaseFeature
        # stays on the boss (it used to fall back to the block, dropping the boss)
        body, block, boss, chamfer = self._block_with_inserted_boss()
        front = self._edge_between(boss.Shape, (0, 0, 10), (20, 0, 10))
        chamfer.Base = (boss, chamfer.Base[1] + [front])
        self.assertEqual(chamfer.BaseFeature, boss)
        self.Doc.recompute()
        self._assertValidDressUp(chamfer, 2000 + 48 - 1.0**2 / 2 * 20 * 2)
        self.assertAlmostEqual(chamfer.Shape.BoundBox.ZMax, 13)

    def testInsertBeforeChamferKeptOnReload(self):
        names = [f.Name for f in self._block_with_inserted_boss()[1:]]
        path = os.path.join(tempfile.mkdtemp(), "InsertBeforeChamfer.FCStd")
        try:
            self.Doc.saveAs(path)
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.openDocument(path)
            block, boss, chamfer = [self.Doc.getObject(name) for name in names]
            self.assertEqual(chamfer.BaseFeature, boss)
            self.assertEqual(chamfer.Base[0], boss)
            chamfer.touch()
            self.Doc.recompute()
            self._assertValidDressUp(chamfer, 2000 + 48 - 1.0**2 / 2 * 20)
        finally:
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.newDocument("PartDesignTestChamfer")
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)

    def testChamferBaseLinkedToAnotherFeature(self):
        # What the reset in DressUp::onChanged is for: Base linked to another feature takes
        # BaseFeature with it, and undo restores both
        body, block, boss, chamfer = self._block_with_inserted_boss()
        self.Doc.UndoMode = 1
        top = self._edge_between(boss.Shape, (5, 7, 13), (9, 7, 13))
        self.Doc.openTransaction("Relink")
        chamfer.Base = (boss, [top])
        self.Doc.commitTransaction()
        self.assertEqual(chamfer.BaseFeature, boss)
        self.Doc.openTransaction("Relink")
        chamfer.Base = (block, [self._edge_between(block.Shape, (0, 10, 10), (20, 10, 10))])
        self.Doc.commitTransaction()
        self.assertEqual(chamfer.BaseFeature, block)
        self.Doc.recompute()
        self._assertValidDressUp(chamfer, 2000 - 1.0**2 / 2 * 20)
        self.Doc.undo()
        self.assertEqual(chamfer.Base[0], boss)
        self.assertEqual(chamfer.BaseFeature, boss)
        self.Doc.recompute()
        self._assertValidDressUp(chamfer, 2000 + 48 - 1.0**2 / 2 * 4)

    # Invalid results that OCCT (8.0.1) returns without an error (ops#297), on the models of
    # parttests.FilletFallbackTest. The exact construction builds them where it can (at the
    # limit); the feature repairs the others only if the repair keeps the solids and the faces,
    # or fails.

    def _chamfer_on_base(self, shape, edges, size, allow_compound=False):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.AllowCompound = allow_compound
        feature = self.Doc.addObject("Part::Feature", "Base")
        feature.Shape = shape
        body.BaseFeature = feature
        self.Doc.recompute()
        names = [
            "Edge%d" % next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(edge))
            for edge in edges
        ]
        return self._add_chamfer(body, body.BaseFeature, names, size)

    def _assertFails(self, chamfer):
        self.assertFalse(chamfer.isValid())
        self.assertEqual(chamfer.getStatusString(), "Resulting shape is invalid")

    def testChamferLeavesTheBaseTolerancesAlone(self):
        # The rib's top edges chamfered just under the limit, ending against the wall: OCCT's
        # maker raises its input's vertices there to 1e-4, and the base feature's stored shape
        # shares them. The maker runs on a copy; the result keeps what it raised (ops#345)
        rib, _ = models.rib_against_wall()
        tolerances = self._tolerances(rib)
        self.assertLess(max(tolerances), 1e-6)
        chamfer = self._chamfer_on_base(rib, models.top_edges(rib), 2 - 1e-5)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self._assertBaseKept(self.Doc.getObject("Base"), tolerances)
        self.assertGreater(max(self._tolerances(chamfer.Shape)), 1e-5)

    def testChamferInvalidOcctResultAtLimit(self):
        # A chamfer as wide as a rib's top, against a wall
        rib, edges = models.rib_against_wall()
        self._assertValidDressUp(self._chamfer_on_base(rib, edges, 4.0), 4800 - 8 * 30)

    def testChamferOverlongBuilds(self):
        # Just over chamfers meeting on a disk's rim face, and on a stadium plate's: OCCT returns
        # two invalid solids; the chamfers meet in a ridge, as Onshape's (ops#640, S3; volumes by
        # quadrature, Part's OverflowTest.testOverlongFullChamfers)
        for model, size, volume in ((models.disk, 1.00001, 567.579879), (models.stadium_plate, 2.0002, 845.198614)):
            shape, edges = model()
            chamfer = self._chamfer_on_base(shape, edges, size, allow_compound=True)
            self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
            self.assertAlmostEqual(chamfer.Shape.Volume, volume, delta=1e-5)

    def testChamferOverlappingFail(self):
        # Chamfers of 2.65 on two edges 4 apart overlap on the face between them, and no chamfer
        # exists. OCCT's result has a self-intersecting wire, which the repair turned into a
        # valid solid with two more faces: on the block, on a large block (where the faces'
        # total area hardly changes), and on a base made invalid elsewhere
        block, edges = models.notched_block()
        self._assertFails(self._chamfer_on_base(block, edges, 2.65))
        block, edges = models.notched_block(0.1, (1000, 1000, 1))
        self._assertFails(self._chamfer_on_base(block, edges, 0.265))
        block, edges = models.notched_block()
        base = models.with_back_face_reversed(block)
        edges = [
            models.edge_between(base, e.Vertexes[0].Point, e.Vertexes[-1].Point) for e in edges
        ]
        self._assertFails(self._chamfer_on_base(base, edges, 2.65))

    def testChamferWholeOutlineOfAStadium(self):
        # ops#298: OCCT "succeeds" on a stadium's whole top outline at d = 2 (half its width),
        # keeping the top face with area 0; the exact construction builds the ridge: two
        # 45 degree strips and a cone on each end
        plate, outline = models.fused_stadium()
        chamfer = self._chamfer_on_base(plate, outline, 2.0)
        self._assertValidDressUp(chamfer, 240 + pi * 12 - 80 - 2 * pi * (2 - 2 / 3) * 2)
        self.assertGreater(models.narrowest(chamfer.Shape, plate), 0.5)

    def testChamferCoincidentCases(self):
        # Section 1 of the design note: OCCT fails at each of these limits; the feature gets the
        # exact construction's result with the analytic volume. The 4 mm top of a rib (a ridge),
        # a plate's edge at its thickness, and a cube's twelve edges (an octahedron's corners)
        rib = Part.makeBox(30, 4, 20)
        self._assertValidDressUp(
            self._chamfer_on_base(rib, models.top_edges(rib), 2.0), 2400 - 4 * 30
        )
        plate = Part.makeBox(30, 20, 4)
        edge = models.edge_between(plate, (0, 0, 4), (30, 0, 4))
        self._assertValidDressUp(self._chamfer_on_base(plate, [edge], 4.0), 2400 - 8 * 30)

    def testChamferRepairKeepingTheSurface(self):
        # Four chamfers meeting at a pyramid's apex: OCCT's faces are misoriented; the repair
        # reorients them. Chamfers along the full length of the four edges (10 sqrt 3, faces at
        # 120 degrees, section sin(120 degrees) / 2) remove a little more
        solid, edges = models.pyramid()
        chamfer = self._chamfer_on_base(solid, edges, 1.0)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertTrue(chamfer.Shape.isValid())
        chamfers = 4 * 3**0.5 / 4 * 10 * 3**0.5
        removed = 4000 / 3 - chamfer.Shape.Volume
        self.assertLess(removed, chamfers)
        self.assertGreater(removed, 0.9 * chamfers)

    def testChamferDropsTheLoosePartsOfABaseFeature(self):
        # As testFilletDropsTheLoosePartsOfABaseFeature (ops#303): solids and shells only, and a
        # Pad on the top works
        pad = models.pad_on_dressed_up_base(self.Doc, "Chamfer", 1.0)
        self.assertTrue(pad.isValid(), pad.getStatusString())
        chamfer = self.Doc.getObject("Chamfer")
        self.assertEqual(models.loose_parts(chamfer.Shape), ([], [], []))
        volume = sum(s.Volume for s in pad.Shape.Solids)
        self.assertAlmostEqual(volume, 1000 - 0.5 * 10 + 48, delta=1e-6)

    def testChamferAcrossAPocketFillsNothing(self):
        # As testFilletAcrossAPocketFillsNothing (ops#393): a chamfer of 3 across the pocket gives
        # 955 for the Boolean construction's 951; the Chamfer is 951 or fails naming the edge
        recess = Part.makeBox(4, 1, 2, FreeCAD.Vector(3, 1.5, 8))
        chamfer, edge = models.dressed_up_in_a_body(self.Doc, "Chamfer", recess, 3)
        removed = models.front_top_removed("Chamfer", 3)
        expected = Part.makeBox(10, 10, 10).cut(removed).cut(recess).Volume
        self.assertAlmostEqual(expected, 951, delta=1e-9)
        if chamfer.isValid():
            self.assertAlmostEqual(chamfer.Shape.Volume, expected, delta=1e-6)
        else:
            message = "The chamfer fills a recess of the base next to %s:" % edge
            self.assertTrue(
                chamfer.getStatusString().startswith(message), chamfer.getStatusString()
            )

    def testChamferOntoATangentRound(self):
        # As testFilletOntoATangentRound: a chamfer of 2 on the concave edge reaches the round the
        # L's floor ends in, at its point 2 from the edge (734.782; PR 346 review, H1)
        base = models.rounded_concave_block()
        ends = ((0, 5, 5), (10, 5, 5))
        chamfer, _ = models.dressed_in_a_body(self.Doc, "Chamfer", base, ends, 2)
        expected = base.fuse(models.concave_added_onto_round("Chamfer", 2)).Volume
        self.assertAlmostEqual(expected, 734.782190, delta=1e-5)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertAlmostEqual(chamfer.Shape.Volume, expected, delta=1e-5)

    def testChamferOverASmoothDimpleFillsNothing(self):
        # As testFilletOverASmoothDimpleFillsNothing: chamfers of 2.5 give 747.854 for the
        # construction's 747.489; the Chamfer is that or fails naming the front edge
        block, base = models.smoothly_dimpled_block()
        front, concave = ((0, 0, 10), (10, 0, 10)), ((0, 5, 5), (10, 5, 5))
        chamfer, edge = models.dressed_in_a_body(self.Doc, "Chamfer", base, front, 2.5, concave)
        dressed = block.cut(models.front_top_removed("Chamfer", 2.5))
        dressed = dressed.fuse(models.concave_added("Chamfer", 2.5))
        expected = dressed.cut(block.cut(base)).Volume
        self.assertAlmostEqual(expected, 747.488978, delta=1e-5)
        if chamfer.isValid():
            self.assertAlmostEqual(chamfer.Shape.Volume, expected, delta=1e-6)
        else:
            message = "The chamfer fills a recess of the base next to %s:" % edge
            self.assertTrue(
                chamfer.getStatusString().startswith(message), chamfer.getStatusString()
            )

    def testChamferOverASmoothDimpleInTheFloorFillsNothing(self):
        # As testFilletOverASmoothDimpleInTheFloorFillsNothing: chamfers of 2.5 give 950 for the
        # construction's 949.635; the Chamfer is that or fails naming the outer edge
        block = models.deep_concave_block()
        base = models.dimpled(block, 5, 12.8, 5)
        outer, concave = ((0, 14, 5), (10, 14, 5)), ((0, 5, 5), (10, 5, 5))
        chamfer, edge = models.dressed_in_a_body(self.Doc, "Chamfer", base, outer, 2.5, concave)
        dressed = block.cut(models.outer_floor_removed("Chamfer", 2.5))
        dressed = dressed.fuse(models.concave_added("Chamfer", 2.5))
        expected = dressed.cut(block.cut(base)).Volume
        self.assertAlmostEqual(expected, 949.634998, delta=1e-5)
        if chamfer.isValid():
            self.assertAlmostEqual(chamfer.Shape.Volume, expected, delta=1e-6)
        else:
            message = "The chamfer fills a recess of the base next to %s:" % edge
            self.assertTrue(
                chamfer.getStatusString().startswith(message), chamfer.getStatusString()
            )

    # Chamfers by equal distances over a chain of edges at different angles, as Onshape's
    # (notes/chamfer-chain-setbacks.md in the ops repository, oracle 14 CT1-CT3): the chain's first
    # edge in Base gets the size, every other edge size tan(a1 / 2) / tan(a / 2), a its wedge
    # angle. Q-TAPER: a block 20 x 20 x 5 with a pocket open at z = 0, its end walls x = 5 and
    # x = 15 square, its side walls leaning in by 6 degrees (bottom edges at 96 degrees).

    def _taper_body(self, t=6, cut=None):
        # cut: a shape also cut from the block (holes), before the edges are named
        k = math.tan(math.radians(t))
        V = FreeCAD.Vector
        block = Part.makeBox(20, 20, 5, V(0, -10, 0))
        section = Part.makePolygon(
            [
                V(5, -3 - k, -1),
                V(5, 3 + k, -1),
                V(5, 3 - 3 * k, 3),
                V(5, -3 + 3 * k, 3),
                V(5, -3 - k, -1),
            ]
        )
        pocket = Part.Face(section).extrude(V(10, 0, 0))
        body = self.Doc.addObject("PartDesign::Body", "Body")
        feature = self.Doc.addObject("Part::Feature", "Taper")
        solid = block.cut(pocket).Solids[0]
        feature.Shape = solid.cut(cut).Solids[0] if cut else solid
        body.BaseFeature = feature
        self.Doc.recompute()
        base = body.BaseFeature
        shape = base.Shape
        edges = {
            "end5": self._edge_between(shape, (5, -3, 0), (5, 3, 0)),
            "end15": self._edge_between(shape, (15, -3, 0), (15, 3, 0)),
            "side+": self._edge_between(shape, (5, 3, 0), (15, 3, 0)),
            "side-": self._edge_between(shape, (5, -3, 0), (15, -3, 0)),
        }
        return body, base, edges

    def _assertHole(self, chamfer, x_min, x_max, y_max, sharp_y=None):
        # The bottom face's hole: its corners at x_min and x_max, |y| = y_max. With sharp_y, the end
        # at x_min isn't chamfered: the side chamfers stop on its wall, which adds corners at |y| = sharp_y
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        shape = chamfer.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        bottoms = [
            face
            for face in shape.Faces
            if face.Area > 100 and all(abs(v.Point.z) < 1e-7 for v in face.Vertexes)
        ]
        self.assertEqual(len(bottoms), 1)
        hole = [v.Point for v in bottoms[0].Vertexes if 1 < v.Point.x < 19 and abs(v.Point.y) < 9]
        self.assertEqual(len(hole), 4 if sharp_y is None else 6)
        self.assertAlmostEqual(min(p.x for p in hole), x_min, places=7)
        self.assertAlmostEqual(max(p.x for p in hole), x_max, places=7)
        sharp = [p for p in hole if sharp_y is not None and abs(abs(p.y) - sharp_y) < 1e-7]
        self.assertEqual(len(sharp), 0 if sharp_y is None else 2)
        for p in sharp:
            self.assertAlmostEqual(p.x, x_min, places=7)
        for p in hole:
            if p not in sharp:
                self.assertAlmostEqual(abs(p.y), y_max, places=7)

    def testChamferChainSquareEdgeFirst(self):
        # A square end edge first: the 96-degree sides get 0.5 / tan 48 = 0.450202
        body, base, e = self._taper_body()
        edges = [e["end5"], e["side+"], e["end15"], e["side-"]]
        chamfer = self._add_chamfer(body, base, edges, 0.5)
        side = 0.5 / math.tan(math.radians(48))
        self.assertAlmostEqual(side, 0.450202, places=6)
        self._assertHole(chamfer, 4.5, 15.5, 3 + side)

    def testChamferChainReorderedBase(self):
        # Base reordered so a tapered side comes first: the square ends get 0.5 tan 48 = 0.555306
        body, base, e = self._taper_body()
        edges = [e["end5"], e["side+"], e["end15"], e["side-"]]
        chamfer = self._add_chamfer(body, base, edges, 0.5)
        chamfer.Base = (base, [e["side+"], e["end5"], e["side-"], e["end15"]])
        self.Doc.recompute()
        end = 0.5 * math.tan(math.radians(48))
        self.assertAlmostEqual(end, 0.555306, places=6)
        self._assertHole(chamfer, 5 - end, 15 + end, 3.5)

    def testChamferChainRemovingTheFirstPickPromotesTheNext(self):
        # Without the end edge at x = 5 the chain is side, end, side, led by the tapered side: the
        # end at x = 15 gets 0.555306, the sides 0.5, and the end at x = 5 isn't chamfered
        body, base, e = self._taper_body()
        edges = [e["end5"], e["side+"], e["end15"], e["side-"]]
        chamfer = self._add_chamfer(body, base, edges, 0.5)
        chamfer.Base = (base, [e["side+"], e["end15"], e["side-"]])
        self.Doc.recompute()
        self._assertHole(chamfer, 5, 15 + 0.5 * math.tan(math.radians(48)), 3.5, sharp_y=3.5 - 0.5)

    def testChamferChainBandOverAHoleKeepsTheWidth(self):
        # Sides leaning in by 20 degrees (110-degree bottom edges) and a tapered side first: the
        # ends get 0.5 tan 55 = 0.714074, whose band on the bottom face crosses a blind hole r 0.05
        # centred 0.62 beyond each end edge, which OCCT fills. Built again with 0.5 on every edge
        # (ruling A, review r1 T1), the band stops short of the hole: the hole stays open, and its
        # point (4.38, 0, 0.2) lies above the chamfer plane either way, outside the result
        V = FreeCAD.Vector
        holes = Part.makeCylinder(0.05, 0.3, V(5 - 0.62, 0, 0)).fuse(
            Part.makeCylinder(0.05, 0.3, V(15 + 0.62, 0, 0))
        )
        body, base, e = self._taper_body(t=20, cut=holes)
        edges = [e["side+"], e["end5"], e["side-"], e["end15"]]
        chamfer = self._add_chamfer(body, base, edges, 0.5)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        shape = chamfer.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertFalse(shape.isInside(V(5 - 0.62, 0, 0.2), 1e-9, True))
        # The ends came out at 0.5, not 0.714: 0.55 + 0.01 from the end edge is still material
        self.assertTrue(shape.isInside(V(5 - 0.55, 1, 0.01), 1e-9, True))
        self.assertTrue(shape.isInside(V(15 + 0.55, 1, 0.01), 1e-9, True))

    def testChamferHalfTubeRunsThroughInPartDesign(self):
        # As FilletFallbackTest.ChamferRunThroughTest (ops#936, Test Tube Feeder #45): a half tube
        # (r 6, R 10, length 30), its end edge across one leg chamfered 10. The wedge runs on
        # across the bore and cuts the far leg too; the lost-material check must not refuse that
        # far leg's cut (review r1, T1)
        tube = models.ChamferRunThroughTest()
        R, r, L = tube.R, tube.r, tube.L
        shape = tube.half_tube()
        chamfer, _ = models.dressed_in_a_body(
            self.Doc, "Chamfer", shape, ((r, 0, 0), (R, 0, 0)), R
        )
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        result = chamfer.Shape
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        removed = math.pi * R * (R * R - r * r) / 2 - 2 * (R**3 - r**3) / 3
        expected = math.pi * (R * R - r * r) * L / 2 - removed
        self.assertAlmostEqual(result.Volume, expected, delta=1e-6 * expected)
        far = Part.makeBox(R, R, L, FreeCAD.Vector(-R, 0, 0))
        self.assertGreater(shape.common(far).Volume - result.common(far).Volume, 1.0)

    def testChamferChainEndsOnCylindersInPartDesign(self):
        # As FilletFallbackTest.ChamferSurfaceEndTest (ops#1009, Old Pheidole dugasi #9): a chain
        # of line, half circle, line chamfered by its walls' height, both free ends on a cylinder;
        # the PartDesign Chamfer builds what makeChamfer does
        shape, chain = models.ChamferSurfaceEndTest().tongue()
        self.assertEqual(len(chain), 3)
        lines = [e for e in chain if isinstance(e.Curve, Part.Line)]
        pairs = [(tuple(e.Vertexes[0].Point), tuple(e.Vertexes[1].Point)) for e in lines]
        chamfer, _ = models.dressed_in_a_body(self.Doc, "Chamfer", shape, pairs[0], 2.0, pairs[1])
        names = list(chamfer.Base[1])
        names.append(
            "Edge%d"
            % next(
                i
                for i, e in enumerate(chamfer.Base[0].Shape.Edges, 1)
                if isinstance(e.Curve, Part.Circle)
                and abs(e.Curve.Radius - 3) < 1e-7
                and e.BoundBox.ZMin > 2 - 1e-7
            )
        )
        chamfer.Base = (chamfer.Base[0], names)
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        expected = 6400 + 8 * 58 + 13 * math.pi / 3
        self.assertAlmostEqual(chamfer.Shape.Volume, expected, delta=1e-6 * expected)
        self.assertEqual(len(chamfer.Shape.Faces), 10)

    # ops#942 (notes/chamfer-varying-angle-942.md sections 2 and 6): an equal distance chamfer along
    # a closed edge between a cylinder of radius R and a plane tilted by t from its cross-section
    # is one ball rolled round the edge, d = w tan(a / 2) at the reference angle a; it fills or
    # cuts pi d^2 (R + s d / 3) (1 + sin^2 t / 2) / cos t, s = +1 where the ball lies outside the
    # cylinder. R 10, w 2, t 20 deg
    R942 = 10.0
    W942 = 2.0
    T942 = math.radians(20)
    # T3's fill: 72.6404 less the part outside the plate's cylinder, by the integral of section 6
    # (midpoint rule over theta and the triangle, 1600 x 800 x 800: 66.06024; the exact sweep cut by
    # the plate's cylinder: 66.06017). Onshape's VA-E reading is +66.0214, 5.9e-4 of it apart
    # (notes/chamfer-varying-angle-942.md section 7)
    RUNOFF942 = 66.0602

    @staticmethod
    def _tiltedPlate(tilt, half=30.0, depth=30.0):
        """A block whose top is the plane z = x tan(tilt)"""
        V = FreeCAD.Vector
        k = math.tan(tilt)
        points = [V(-half, -half, -depth), V(half, -half, -depth), V(half, -half, half * k),
                  V(-half, -half, -half * k)]
        return Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0, 2 * half, 0))

    def _varyingModel(self, kind, tilt=None):
        V = FreeCAD.Vector
        tilt = self.T942 if tilt is None else tilt
        R = self.R942
        if kind == "boss":
            return self._tiltedPlate(tilt).fuse(Part.makeCylinder(R, 40, V(0, 0, -20))).removeSplitter()
        if kind == "rod":
            return Part.makeCylinder(R, 40, V(0, 0, -30)).common(
                self._tiltedPlate(tilt, depth=35)).removeSplitter()
        if kind == "hole":
            return self._tiltedPlate(tilt, depth=20).cut(
                Part.makeCylinder(R, 60, V(0, 0, -30))).removeSplitter()
        if kind == "cone":
            return self._tiltedPlate(tilt).fuse(
                Part.makeCone(R, R - 2, 40, V(0, 0, -20))).removeSplitter()
        raise ValueError(kind)

    def _varyingChamfer(self, shape, widthAt=0, edges=None, size=None):
        base = self.Doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        self.Doc.recompute()
        if edges is None:
            edges = ["Edge%d" % (i + 1) for i, e in enumerate(base.Shape.Edges)
                     if e.Curve.TypeId in ("Part::GeomEllipse", "Part::GeomBSplineCurve")
                     and e.isClosed()]
        chamfer = self.Doc.addObject("PartDesign::Chamfer", "Chamfer")
        body.addObject(chamfer)
        chamfer.Base = (base, edges)
        chamfer.Size = self.W942 if size is None else size
        chamfer.WidthAt = widthAt
        self.Doc.recompute()
        return base, chamfer

    def _ballVolume(self, d, s, tilt=None):
        tilt = self.T942 if tilt is None else tilt
        return pi * d * d * (self.R942 + s * d / 3) * (1 + math.sin(tilt) ** 2 / 2) / math.cos(tilt)

    def _assertVolume(self, change, expected):
        # The Booleans' and the body's measures: 1e-5 of the chamfer's own volume (Onshape's
        # readings were within 1.3e-4 of the closed forms)
        self.assertLess(abs(change - expected), 1e-5 * abs(expected), (change, expected))

    def _assertBall(self, kind, widthAt, sign, s, legNarrow, legWide):
        """The chamfer's volume and its legs at the narrow and the wide side, where the rails' points
        lie in the plane y = 0 at legNarrow / legWide from the picked edge's point"""
        R, t = self.R942, self.T942
        base, chamfer = self._varyingChamfer(self._varyingModel(kind), widthAt)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        shape = chamfer.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        a = pi / 2 - t if widthAt == 0 else pi / 2 + t
        d = self.W942 * math.tan(a / 2)
        self._assertVolume(shape.Volume - base.Shape.Volume, sign * self._ballVolume(d, s))
        self.assertEqual(len(shape.Faces), len(base.Shape.Faces) + 1)
        # The chamfer face: the one face that is neither the plane, the cylinder nor the base's
        new = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
        self.assertEqual(len(new), 1)
        # Its two rails at theta 0 and 180 deg: the points of its edges in the plane y = 0
        V = FreeCAD.Vector
        for x, leg in ((R, legNarrow), (-R, legWide)):
            corner = V(x, 0, x * math.tan(t))
            near = [p for e in new[0].Edges if not e.isSeam(new[0])
                    for p in [e.valueAt(e.Curve.parameter(corner))] if abs(p.y) < 1e-6]
            self.assertEqual(len(near), 2, (x, near))
            for p in near:
                self.assertAlmostEqual((p - corner).Length, leg, places=5)
        return base, chamfer

    def testChamferVaryingAngleBossFoot(self):
        # T1, concave: d = 2 tan 35 = 1.400415; +72.6404; legs 2 at the narrow side, 0.980581 at
        # the wide side. The narrow side of a boss's foot on z = x tan t is x = +R
        self._assertBall("boss", 0, 1, 1, 2.0, 0.980581)

    def testChamferVaryingAngleRodRim(self):
        # T2, convex: the ball inside the rod, -66.1611; the narrow side of a rim cut at the rod's
        # top is its high point, x = +R, as a boss's foot's
        self._assertBall("rod", 0, -1, -1, 2.0, 0.980581)

    def testChamferVaryingAngleWidest(self):
        # T7: Widest angle, d = 2 tan 55 = 2.856296: the boss +316.194 (Onshape +316.1822), the rod
        # -261.219 (Onshape -261.2353), the leg 2 at the wide side and 4.079213 at the narrow side
        self._assertBall("boss", 1, 1, 1, 4.079213, 2.0)
        self.Doc.removeObject("Chamfer")
        self._assertBall("rod", 1, -1, -1, 4.079213, 2.0)

    def testChamferVaryingAngleHoleRim(self):
        # T7, a hole's rim: the ball outside the cylinder, cutting -72.640 (Onshape -72.6334) with
        # Narrowest angle and -316.194 (Onshape -316.1823) with Widest angle; the narrow side of a
        # hole's rim on z = x tan t is x = -R
        self._assertBall("hole", 0, -1, 1, 0.980581, 2.0)
        self.Doc.removeObject("Chamfer")
        self._assertBall("hole", 1, -1, 1, 2.0, 4.079213)

    def testChamferVaryingAngleRunsOffTheLedge(self):
        # T3 (section 3 b): T1's boss on a round plate of radius 11.6 whose axis is at x = -0.6, the
        # ledge 1.064 wide in the plane at the narrow side: the fill runs off it over the plate's
        # rim and is cut off by the plate's wall, run on. One face more; the ledge a crescent; the
        # volume T1's less the part outside the plate's cylinder (RUNOFF942, the fork's integral)
        V = FreeCAD.Vector
        R = self.R942
        plate = Part.makeCylinder(11.6, 60, V(-0.6, 0, -40)).common(self._tiltedPlate(self.T942))
        shape = plate.removeSplitter().fuse(Part.makeCylinder(R, 40, V(0, 0, -20))).removeSplitter()
        foot = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                if e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - R) < 1e-6]
        self.assertEqual(len(foot), 1)
        base, chamfer = self._varyingChamfer(shape, 0, foot)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        result = chamfer.Shape
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(shape.Faces) + 1)
        # The fill alone (the body's own measure is good to about 4e-7 of its 18900 mm3, 6e-3 here)
        self.assertLess(shape.cut(result).Volume, 1e-6)
        self._assertVolume(result.cut(shape).Volume, self.RUNOFF942)
        # The plate's wall is one face, grown above the rim; the ledge one face, off the boss's foot
        walls = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCylinder"
                 and abs(f.Surface.Radius - 11.6) < 1e-6]
        self.assertEqual(len(walls), 1)
        self.assertGreater(walls[0].BoundBox.ZMax, 11.0 * math.tan(self.T942))
        planes = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomPlane"
                  and abs(f.Surface.Axis.z) < 0.99]
        self.assertEqual(len(planes), 1)
        self.assertGreater(planes[0].distToShape(Part.Vertex(V(R, 0, R * math.tan(self.T942))))[0], 1)

    def testChamferVaryingAngleRunsOffOntoALeaningWall(self):
        # T6 (section 3 b): T3 with the plate's wall drafted 5 deg (a cone): the fill runs off the
        # ledge onto a face that is not measured. The construction refuses, OCCT fails as on T3, and
        # the chamfer fails with the construction's refusal
        V = FreeCAD.Vector
        R = self.R942
        lean = math.tan(math.radians(5))
        wall = Part.makeCone(11.6 + 40 * lean, 11.6 - 20 * lean, 60, V(-0.6, 0, -40))
        shape = wall.common(self._tiltedPlate(self.T942)).removeSplitter().fuse(
            Part.makeCylinder(R, 40, V(0, 0, -20))).removeSplitter()
        foot = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                if e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - R) < 1e-6]
        self.assertEqual(len(foot), 1)
        base, chamfer = self._varyingChamfer(shape, 0, foot)
        self.assertFalse(chamfer.isValid())
        self.assertIn("neither a plane nor a cylinder along the chamfered cylinder",
                      chamfer.getStatusString())

    # Section 14 (the ridges' run-offs, measured on Onshape's faces): the whole ball's tool, d
    # unchanged, kept on the picked edge's side of the face beyond's surface, extended; the face
    # beyond grows to meet the chamfer face. T14a and T14b: the volumes are the test's own quadrature
    # of section 2's triangle sweep E W L kept inside the wall's prism (midpoint rule, 2000 x 200 and
    # 4000 x 400 samples over theta and the triangle's first side, the second side's interval in the
    # prism in closed form; extrapolated: 28.94835 and 11.23471). T14d's, under the tube's top as well: 28.9425085,
    # 28.9424600 and 28.9424580 at 2000 x 200, 4000 x 400 and 8000 x 800
    RUNOFF14A = 28.94835
    RUNOFF14B = 11.23471
    RUNOFF14D = 28.94246

    @staticmethod
    def _frame942(tilt):
        V = FreeCAD.Vector
        return (V(math.cos(tilt), 0, math.sin(tilt)), V(0, 1, 0), V(-math.sin(tilt), 0, math.cos(tilt)))

    def _ellipseInPlane(self, tilt, radius, grow, shift):
        """A face in the plane z = x tan(tilt) through the origin: the ellipse that is the section of
        the cylinder of the given radius about z, grown by `grow` and moved `shift` along the plane's
        x direction"""
        u, v, n = self._frame942(tilt)
        centre = u * shift
        ellipse = Part.Ellipse(centre + u * (radius / math.cos(tilt) + grow), centre + v * (radius + grow), centre)
        return Part.Face(Part.Wire([ellipse.toShape()]))

    def _assertOn(self, result, chamfer, faces):
        """Every point of the chamfer face's edges lies on one of the given faces of the result
        (its seam, a ruling only the chamfer face holds, aside)"""
        others = [f for f in result.Faces if not f.isSame(chamfer)]
        for edge in chamfer.Edges:
            if not any(e.isSame(edge) for f in others for e in f.Edges):
                continue
            for p in edge.discretize(64):
                self.assertLess(min(f.distToShape(Part.Vertex(p))[0] for f in faces), 1e-6, p)

    def testChamferVaryingAngleRunsOffOntoAnExtrudedWall(self):
        # T14a, the gaskets' #9: a tube of radius 10 through a collar whose top leans 3 deg and whose
        # wall is an ellipse extruded along the top's normal, 1.0 outside the tube's section and
        # moved 0.2 toward -x: the strip is 0.8 wide at the narrow side (legs 0.900 to 1.0, d =
        # 0.948965), where the fill runs off it, and 1.2 at the wide side. The fill is cut off by
        # the wall's surface run on; the wall grows to meet it, the strip is a crescent; one face more
        V = FreeCAD.Vector
        t = math.radians(3)
        u, v, n = self._frame942(t)
        wall = self._ellipseInPlane(t, 10.0, 1.0, -0.2).extrude(n * -5)
        shape = wall.fuse(Part.makeCylinder(10.0, 40, V(0, 0, -20))).removeSplitter()
        foot = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                if e.isClosed() and e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - 10.0) < 1e-6
                and all(abs(p.z - p.x * math.tan(t)) < 1e-6 for p in e.discretize(12))]
        self.assertEqual(len(foot), 1)
        base, chamfer = self._varyingChamfer(shape, 0, foot, size=1.0)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        result = chamfer.Shape
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(shape.Faces) + 1)
        self.assertLess(shape.cut(result).Volume, 1e-6)
        self._assertVolume(result.cut(shape).Volume, self.RUNOFF14A)
        # The wall one face, grown; the strip one face, a crescent off the narrow side
        before = [f for f in shape.Faces if "Extrusion" in f.Surface.TypeId]
        walls = [f for f in result.Faces if "Extrusion" in f.Surface.TypeId]
        self.assertEqual(len(walls), 1)
        self.assertGreater(walls[0].Area, before[0].Area + 1.0)
        self.assertGreater(max(p.dot(n) for e in walls[0].Edges for p in e.discretize(200)), 0.01)
        strips = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomPlane"
                  and abs(f.Surface.Axis.dot(n)) > 0.999 and f.CenterOfMass.dot(n) > -1]
        self.assertEqual(len(strips), 1)
        self.assertGreater(strips[0].distToShape(Part.Vertex(V(10.0, 0, 10.0 * math.tan(t))))[0], 0.5)
        # The chamfer face's edges lie on the tube, the strip or the wall
        new = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
        self.assertEqual(len(new), 1)
        tube = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCylinder" and f.BoundBox.ZMax > 5]
        self._assertOn(result, new[0], tube + strips + walls)

    def testChamferVaryingAngleRunsOffOverTheWallsEnd(self):
        # T14d, two gaskets' #9 (their wall rail 3.35 um past the tube's end): T14a with the tube cut
        # off 0.05 below the top of the wall's rail at the narrow side (z = R tan t + 1.0 there).
        # The fill adds nothing past the tube's top either (FR1, a square strip): one face more, the
        # fill RUNOFF14D, the quadrature kept inside the wall's prism and under the tube's top
        V = FreeCAD.Vector
        t = math.radians(3)
        u, v, n = self._frame942(t)
        d = math.tan((math.pi / 2 - t) / 2)
        top = 10.0 * math.tan(t) + d * (1 + math.sin(t)) / math.cos(t) - 0.05
        wall = self._ellipseInPlane(t, 10.0, 1.0, -0.2).extrude(n * -5)
        shape = wall.fuse(Part.makeCylinder(10.0, top + 20, V(0, 0, -20))).removeSplitter()
        foot = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                if e.isClosed() and e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - 10.0) < 1e-6
                and all(abs(p.z - p.x * math.tan(t)) < 1e-6 for p in e.discretize(12))]
        self.assertEqual(len(foot), 1)
        base, chamfer = self._varyingChamfer(shape, 0, foot, size=1.0)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        result = chamfer.Shape
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(shape.Faces) + 1)
        self.assertLess(shape.cut(result).Volume, 1e-6)
        self._assertVolume(result.cut(shape).Volume, self.RUNOFF14D)
        self.assertLess(result.optimalBoundingBox(False, False).ZMax, top + 1e-6)

    def testChamferVaryingAngleCutRunsOffIntoACounterbore(self):
        # T14b, Case Base #90 and #97: a bore of radius 6 through the floor of a counterbore that
        # leans 1 deg, the counterbore's wall an ellipse extruded along the floor's normal, 0.70
        # outside the bore's section and moved 0.1 toward +x; Widest angle, w 0.75: d = 0.763206,
        # legs 0.75 to 0.777, the floor 0.80 wide at the wide side and 0.60 at the narrow side,
        # where the cut runs off it into the wall. The cut is kept inside the wall's surface run
        # on; the wall grows below the floor, a sliver of floor is left; one face more
        V = FreeCAD.Vector
        t = math.radians(1)
        u, v, n = self._frame942(t)
        plate = self._tiltedPlate(t)
        plate.translate(n * 2)
        pocket = self._ellipseInPlane(t, 6.0, 0.70, 0.1).extrude(n * 3)
        shape = plate.cut(pocket).cut(Part.makeCylinder(6.0, 80, V(0, 0, -40))).removeSplitter()
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if e.isClosed() and e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - 6.0) < 1e-6
               and all(abs(p.dot(n)) < 1e-6 for p in e.discretize(12))]
        self.assertEqual(len(rim), 1)
        base, chamfer = self._varyingChamfer(shape, 1, rim, size=0.75)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        result = chamfer.Shape
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(shape.Faces) + 1)
        self.assertLess(result.cut(shape).Volume, 1e-6)
        self._assertVolume(shape.cut(result).Volume, self.RUNOFF14B)
        before = [f for f in shape.Faces if "Extrusion" in f.Surface.TypeId]
        walls = [f for f in result.Faces if "Extrusion" in f.Surface.TypeId]
        self.assertEqual(len(walls), 1)
        self.assertGreater(walls[0].Area, before[0].Area + 1.0)
        self.assertLess(min(p.dot(n) for e in walls[0].Edges for p in e.discretize(200)), -0.01)
        floors = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomPlane"
                  and abs(f.Surface.Axis.dot(n)) > 0.999 and abs(f.CenterOfMass.dot(n)) < 1e-6]
        self.assertEqual(len(floors), 1)
        self.assertLess(floors[0].Area, 1.0)
        # The bore's rail is whole: one closed edge of the chamfer face on the bore
        new = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
        self.assertEqual(len(new), 1)
        bore = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCylinder"]
        self.assertEqual(len(bore), 1)
        self.assertTrue(any(e.isClosed() and bore[0].distToShape(e)[0] < 1e-6
                            and all(abs(p.dot(n)) > 0.7 for p in e.discretize(12)) for e in new[0].Edges))
        self._assertOn(result, new[0], bore + floors + walls)

    def testChamferVaryingAngleRunOffOverTheWallsSeam(self):
        # T14e (review pr509-r2 T1): where the run-off is centred on the extruded wall's seam (T14a's
        # collar moved toward -x, a counterbore's wall moved 0.1 toward -x), the wall grown to meet
        # the chamfer keeps one seam edge, and a chamfer of the wall's other edge builds valid
        V = FreeCAD.Vector

        def wallKept(result, n, far):
            walls = [f for f in result.Faces if "Extrusion" in f.Surface.TypeId]
            self.assertEqual(len(walls), 1)
            seams = [e for e in walls[0].Edges if "Line" in e.Curve.TypeId]
            self.assertEqual(len(seams), 1, [e.Length for e in seams])
            other = [e for e in walls[0].Edges if e.isClosed() and "Line" not in e.Curve.TypeId
                     and all(abs(p.dot(n) - far) < 1e-6 for p in e.discretize(12))]
            self.assertEqual(len(other), 1)
            again = result.makeChamfer(0.3, other)
            self.assertTrue(again.isValid())
            self.assertEqual(len(again.Faces), len(result.Faces) + 1)

        t = math.radians(3)
        u, v, n = self._frame942(t)
        wall = self._ellipseInPlane(t, 10.0, 1.0, -0.2).extrude(n * -5)
        shape = wall.fuse(Part.makeCylinder(10.0, 40, V(0, 0, -20))).removeSplitter()
        foot = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                if e.isClosed() and e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - 10.0) < 1e-6
                and all(abs(p.z - p.x * math.tan(t)) < 1e-6 for p in e.discretize(12))]
        base, chamfer = self._varyingChamfer(shape, 0, foot, size=1.0)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        wallKept(chamfer.Shape, n, -5.0)
        for name in ("Chamfer", "Body", "Base"):
            self.Doc.removeObject(name)
        # The same with every face located (review pr509-r2f F1: a pattern's instance), as T14f:
        # the wall's merged face has a surface of its own then; the seam is joined all the same
        moved = shape.copy()
        moved.Placement = FreeCAD.Placement(V(5, 3, 1), FreeCAD.Rotation(V(0, 0, 1), 30))
        located = Part.Solid(Part.Shell(moved.Faces))
        self.assertTrue(all(not f.Placement.isIdentity() for f in located.Faces))
        back = moved.Placement.inverse()
        base, chamfer = self._varyingChamfer(located, 0, foot, size=1.0)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        result = chamfer.Shape.copy()
        result.transformShape(back.toMatrix())
        wallKept(result, n, -5.0)
        for name in ("Chamfer", "Body", "Base"):
            self.Doc.removeObject(name)

        t = math.radians(1)
        u, v, n = self._frame942(t)
        plate = self._tiltedPlate(t)
        plate.translate(n * 2)
        pocket = self._ellipseInPlane(t, 6.0, 0.70, -0.1).extrude(n * 3)
        shape = plate.cut(pocket).cut(Part.makeCylinder(6.0, 80, V(0, 0, -40))).removeSplitter()
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if e.isClosed() and e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - 6.0) < 1e-6
               and all(abs(p.dot(n)) < 1e-6 for p in e.discretize(12))]
        base, chamfer = self._varyingChamfer(shape, 1, rim, size=0.75)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        wallKept(chamfer.Shape, n, 2.0)

    def testChamferVaryingAngleCutRunsOffOntoALocatedWall(self):
        # T14f (Case Base's mirrored counterbores, where the pattern's instance carries a location):
        # T14b's counterbore moved by a placement, its solid rebuilt from its faces, so that each
        # face, the extruded wall included, keeps that location while the solid's own is identity.
        # The cut is T14b's, the wall one face, one face more
        V = FreeCAD.Vector
        t = math.radians(1)
        u, v, n = self._frame942(t)
        plate = self._tiltedPlate(t)
        plate.translate(n * 2)
        pocket = self._ellipseInPlane(t, 6.0, 0.70, 0.1).extrude(n * 3)
        moved = plate.cut(pocket).cut(Part.makeCylinder(6.0, 80, V(0, 0, -40))).removeSplitter()
        moved.Placement = FreeCAD.Placement(V(5, 3, 1), FreeCAD.Rotation(V(0, 0, 1), 30))
        shape = Part.Solid(Part.Shell(moved.Faces))
        self.assertTrue(shape.Placement.isIdentity())
        self.assertTrue(all(not f.Placement.isIdentity() for f in shape.Faces))
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if e.isClosed() and e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - 6.0) < 1e-6
               and any(f.Surface.TypeId == "Part::GeomPlane" and f.Area < 100
                       for f in shape.ancestorsOfType(e, Part.Face))]
        self.assertEqual(len(rim), 1)
        base, chamfer = self._varyingChamfer(shape, 1, rim, size=0.75)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        result = chamfer.Shape
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(shape.Faces) + 1)
        self.assertLess(result.cut(shape).Volume, 1e-6)
        self._assertVolume(shape.cut(result).Volume, self.RUNOFF14B)
        self.assertEqual(len([f for f in result.Faces if "Extrusion" in f.Surface.TypeId]), 1)

    def testChamferVaryingAngleRunOffsNotMeasuredAreRefused(self):
        # T14c: what section 14 did not measure is refused, and OCCT fails on each too: (1) a strip
        # narrower than the shortest leg all round (T14a's collar 0.5 outside the tube); (2) a fill
        # running over a concave far edge into a wall that rises from the strip; (3) a cut into a
        # counterbore whose wall is a cylinder along the bore's axis, not the floor's normal
        V = FreeCAD.Vector
        t = math.radians(3)
        u, v, n = self._frame942(t)
        tube = Part.makeCylinder(10.0, 40, V(0, 0, -20))

        def foot(shape, radius, tilt):
            return ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                    if e.isClosed() and e.Curve.TypeId == "Part::GeomEllipse"
                    and abs(e.Curve.MinorRadius - radius) < 1e-6
                    and all(abs(p.z - p.x * math.tan(tilt)) < 1e-6 for p in e.discretize(12))]

        def refused(shape, edges, widthAt, size, text):
            self.assertEqual(len(edges), 1)
            base, chamfer = self._varyingChamfer(shape, widthAt, edges, size=size)
            self.assertFalse(chamfer.isValid())
            self.assertIn(text, chamfer.getStatusString())
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)

        ring = self._ellipseInPlane(t, 10.0, 0.5, 0.0).extrude(n * -5).fuse(tube).removeSplitter()
        refused(ring, foot(ring, 10.0, t), 0, 1.0, "runs off its face all round")
        bank = self._ellipseInPlane(t, 10.0, 6.0, 0.0).extrude(n * 3).cut(
            self._ellipseInPlane(t, 10.0, 1.0, -0.2).extrude(n * 3))
        rising = self._tiltedPlate(t).fuse(bank).fuse(tube).removeSplitter()
        refused(rising, foot(rising, 10.0, t), 0, 1.0, "runs off its face into a wall")
        t1 = math.radians(1)
        plate = self._tiltedPlate(t1)
        plate.translate(V(0, 0, 2))
        pocket = Part.makeCylinder(6.7, 10, V(0.1, 0, -5)).cut(self._tiltedPlate(t1))
        axis = plate.cut(pocket).cut(Part.makeCylinder(6.0, 80, V(0, 0, -40))).removeSplitter()
        refused(axis, foot(axis, 6.0, t1), 1, 0.75, "closed extrusion along the plane's normal")

    def testChamferVaryingAngleCutRunningOffIsRefused(self):
        # Review pr942-r1 A1 (section 3 b): a cut tool (a hole's rim, a convex edge) whose contact
        # runs off its face is not measured against Onshape, so the construction refuses it. T7's
        # hole in a block whose side x = -11 stands 1 mm from the rim at the narrow side: the legs
        # (2 there with Narrowest angle, 4.08 with Widest) run over the side. OCCT fails there too,
        # so the chamfer fails with either value, as it does without this change. With the side at
        # x = -13 the legs stay on the top face: the ball's cut, -72.640 as T7's
        V = FreeCAD.Vector
        R, t = self.R942, self.T942

        def hole(xs):
            block = self._tiltedPlate(t, depth=20).common(Part.makeBox(30 - xs, 60, 80, V(xs, -30, -40)))
            shape = block.cut(Part.makeCylinder(R, 80, V(0, 0, -40))).removeSplitter()
            rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                   if e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - R) < 1e-6
                   and all(abs(p.z - p.x * math.tan(t)) < 1e-6 for p in e.discretize(12))]
            self.assertEqual(len(rim), 1)
            return shape, rim

        shape, rim = hole(-11.0)
        base, chamfer = self._varyingChamfer(shape, 0, rim)
        self.assertFalse(chamfer.isValid())
        chamfer.WidthAt = "Widest angle"
        self.Doc.recompute()
        self.assertFalse(chamfer.isValid())
        self.assertIn("runs off its face", chamfer.getStatusString())
        self.Doc.removeObject("Chamfer")
        self.Doc.removeObject("Body")
        self.Doc.removeObject("Base")
        shape, rim = hole(-13.0)
        base, chamfer = self._varyingChamfer(shape, 0, rim)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self._assertVolume(chamfer.Shape.Volume - shape.Volume, -self._ballVolume(
            self.W942 * math.tan((pi / 2 - t) / 2), 1))

    def testChamferVaryingAngleConeHoleCutRunningOffIsRefused(self):
        # Review pr942-r1 A1 on the cylinder-cone kind: a hole of radius 2 along y through a
        # frustum (radius 30 at z 0, 28 at z 20) at height 17.6, chamfered 1: the cut runs off the
        # cone over the frustum's top rim. Refused, and OCCT fails there too
        V = FreeCAD.Vector
        cone = Part.makeCone(30, 28, 20)
        shape = cone.cut(Part.makeCylinder(2, 40, V(0, 0, 17.6), V(0, 1, 0))).removeSplitter()
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges) if e.isClosed()
               and e.Curve.TypeId not in ("Part::GeomCircle", "Part::GeomLine")
               and all(abs(math.hypot(p.x, p.z - 17.6) - 2) < 1e-5 for p in e.discretize(12))
               and min(p.y for p in e.discretize(12)) > 20]
        self.assertEqual(len(rim), 1)
        base, chamfer = self._varyingChamfer(shape, 1, rim, size=1.0)
        self.assertFalse(chamfer.isValid())
        self.assertIn("runs off its face", chamfer.getStatusString())
        chamfer.WidthAt = "Narrowest angle"
        self.Doc.recompute()
        self.assertFalse(chamfer.isValid())

    def testChamferVaryingAngleKeepsOtherCases(self):
        # T4: square to the cylinder (t = 0), two distances, and a box edge: WidthAt changes nothing
        V = FreeCAD.Vector
        flat = self._varyingModel("boss", tilt=0.0)
        foot = ["Edge%d" % (i + 1) for i, e in enumerate(flat.Edges)
                if e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Center.z) < 1e-9]
        volumes = []
        for widthAt in (0, 1):
            base, chamfer = self._varyingChamfer(flat, widthAt, foot)
            self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
            volumes.append(chamfer.Shape.Volume - base.Shape.Volume)
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
        self.assertAlmostEqual(volumes[0], pi * 4 * (10 + 2 / 3), places=6)
        self.assertEqual(volumes[0], volumes[1])
        base, chamfer = self._varyingChamfer(self._varyingModel("boss"), 0)
        chamfer.ChamferType = "Two distances"
        chamfer.Size2 = self.W942
        self.Doc.recompute()
        twoDistances = chamfer.Shape.Volume
        chamfer.WidthAt = "Widest angle"
        self.Doc.recompute()
        self.assertEqual(chamfer.Shape.Volume, twoDistances)

    def testChamferVaryingAngleConeFallsBack(self):
        # T5: on a cone the construction refuses; Narrowest angle keeps OCCT's chamfer (w on both
        # faces), Widest angle fails with the refusal's text
        base, chamfer = self._varyingChamfer(self._varyingModel("cone"), 0)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        occt = chamfer.Shape.Volume
        chamfer.WidthAt = "Widest angle"
        self.Doc.recompute()
        self.assertFalse(chamfer.isValid())
        self.assertIn("widest", chamfer.getStatusString())
        chamfer.WidthAt = "Narrowest angle"
        self.Doc.recompute()
        self.assertEqual(chamfer.Shape.Volume, occt)

    def testChamferVaryingAngleSeamAndSides(self):
        # T7: the result depends on WidthAt and the geometry only: the base cylinder's seam turned by
        # 37 deg about its axis, and the tilt's sign reversed (the narrow side moves across), give
        # the same volume
        V = FreeCAD.Vector
        R, t = self.R942, self.T942
        expected = self._ballVolume(self.W942 * math.tan((pi / 2 - t) / 2), 1)
        turned = Part.makeCylinder(R, 40, V(0, 0, -20))
        turned.rotate(V(0, 0, 0), V(0, 0, 1), 37)
        shapes = {
            "seam": self._tiltedPlate(t).fuse(turned).removeSplitter(),
            "sign": self._varyingModel("boss", tilt=-t),
        }
        for name, shape in shapes.items():
            with self.subTest(name):
                base, chamfer = self._varyingChamfer(shape, 0)
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                self._assertVolume(chamfer.Shape.Volume - base.Shape.Volume, expected)
                for obj in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(obj)

    def testChamferVaryingAngleSavedAndReopened(self):
        # The property keeps its value through save and reopen; a new chamfer's is Narrowest angle
        base, chamfer = self._varyingChamfer(self._varyingModel("boss"), 1)
        self.assertEqual(self.Doc.addObject("PartDesign::Chamfer", "Other").WidthAt, "Narrowest angle")
        volume = chamfer.Shape.Volume
        folder = tempfile.mkdtemp()
        try:
            path = os.path.join(folder, "varying.FCStd")
            self.Doc.saveAs(path)
            copy = os.path.join(folder, "copy.FCStd")
            shutil.copy(path, copy)
            doc = FreeCAD.openDocument(copy)
            try:
                again = doc.getObject("Chamfer")
                self.assertEqual(again.WidthAt, "Widest angle")
                again.touch()
                doc.recompute()
                self.assertAlmostEqual(again.Shape.Volume, volume, places=6)
            finally:
                FreeCAD.closeDocument(doc.Name)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    # ops#942 section 4 point 12: a hole of radius 3 through the drafted wall of a cone (radius 20 at
    # z 0, the wall leaning in by 10 deg), its axis horizontal at z 10, away from the cone's seam.
    # The rim is a closed edge between the cylinder and the cone; its angle varies round it
    CONE_R0 = 20.0
    CONE_DRAFT = math.radians(10)
    HOLE_R = 3.0

    def _coneWallHoles(self, angles=(90.0,)):
        V = FreeCAD.Vector
        shape = Part.makeCone(self.CONE_R0, self.CONE_R0 - 20 * math.tan(self.CONE_DRAFT), 20)
        for degrees in angles:
            p = math.radians(degrees)
            along = V(math.cos(p), math.sin(p), 0)
            shape = shape.cut(Part.makeCylinder(self.HOLE_R, 20, V(0, 0, 10) + along * 10, along))
        return shape.removeSplitter()

    def _coneWallChamfer(self, width, a=None):
        """The test's own measure of one hole's chamfer (no fork code): two constant offsets, dWall
        from the hole's wall and dFace from the cone (Onshape's construction, ops#1216), solved by
        Newton so that both legs are width at the narrowest or widest angle's station (a =
        "narrowest" / "widest"), found by sampling and a golden section; a leg runs from the rim's
        point E to where a contact curve crosses E's normal plane. In the plane of symmetry x = 0
        that is one ball, d = width tan(a / 2). The centre at each angle theta about the hole's axis
        lies on that ruling of the cylinder of radius r + dWall and dFace inside the cone (by
        Newton); W, L and E are its contacts and the rim's point. The volume of the region between
        the three patches (E W on the cylinder, W L ruled, L E on the cone) by the divergence
        theorem: trapezoid rule in theta (periodic), Gauss in the patches' other parameter.
        Returns (volume, (dWall, dFace), a)"""
        r, zc = self.HOLE_R, 10.0
        ta, ca = math.tan(self.CONE_DRAFT), math.cos(self.CONE_DRAFT)

        def off(p):  # signed distance from the cone along its outward normal
            return (math.hypot(p[0], p[1]) - (self.CONE_R0 - p[2] * ta)) * ca

        def normal(p):
            rho = math.hypot(p[0], p[1])
            return (p[0] / rho * ca, p[1] / rho * ca, ta * ca)

        def ruling(theta, radius, target):
            # the point at angle theta about the hole's axis (+y through (0, 0, zc))
            x, z, y = radius * math.cos(theta), zc + radius * math.sin(theta), 18.0
            for _ in range(80):
                f = off((x, y, z)) - target
                slope = (off((x, y + 1e-7, z)) - off((x, y - 1e-7, z))) / 2e-7
                step = f / slope
                y -= step
                if abs(step) < 1e-14:
                    break
            return (x, y, z)

        def angleAt(theta):
            n0 = (-math.cos(theta), 0.0, -math.sin(theta))  # the hole wall's outward normal
            n1 = normal(ruling(theta, r, 0.0))
            return pi - math.acos(max(-1.0, min(1.0, sum(p * q for p, q in zip(n0, n1)))))

        sign = -1 if a == "narrowest" else 1
        k0 = max(range(3600), key=lambda k: sign * angleAt(2 * pi * k / 3600))
        lo, hi = 2 * pi * (k0 - 1) / 3600, 2 * pi * (k0 + 1) / 3600
        golden = (math.sqrt(5) - 1) / 2
        for _ in range(50):
            p, q = hi - golden * (hi - lo), lo + golden * (hi - lo)
            lo, hi = (lo, q) if sign * angleAt(p) > sign * angleAt(q) else (p, hi)
        theta0 = (lo + hi) / 2
        a = angleAt(theta0)
        d0 = width * math.tan(a / 2)
        offsets = [d0, d0]

        def points(theta, dWall=None, dFace=None):
            dWall = offsets[0] if dWall is None else dWall
            dFace = offsets[1] if dFace is None else dFace
            e = ruling(theta, r, 0.0)
            c = ruling(theta, r + dWall, -dFace)
            n = normal(c)
            return e, (r * math.cos(theta), c[1], zc + r * math.sin(theta)), \
                tuple(ci + dFace * ni for ci, ni in zip(c, n))

        def legs(dWall, dFace):
            """Both legs at theta0: from E to where W's and L's curves cross E's normal plane"""
            E = points(theta0, dWall, dFace)[0]
            ahead = points(theta0 + 1e-6, dWall, dFace)[0]
            behind = points(theta0 - 1e-6, dWall, dFace)[0]
            T = [p - q for p, q in zip(ahead, behind)]
            T = [x / math.sqrt(sum(y * y for y in T)) for x in T]
            out = []
            for k in (1, 2):
                def g(t):
                    return sum((p - q) * u for p, q, u in zip(points(t, dWall, dFace)[k], E, T))
                t0, t1 = theta0 - 0.02, theta0 + 0.02
                g0, g1 = g(t0), g(t1)
                for _ in range(60):
                    if g1 == g0 or abs(g1) < 1e-15:
                        break
                    t0, g0, t1 = t1, g1, t1 - g1 * (t1 - t0) / (g1 - g0)
                    g1 = g(t1)
                out.append(math.sqrt(sum((p - q) ** 2 for p, q in zip(points(t1, dWall, dFace)[k], E))))
            return out

        # Newton on both legs = width (differences of 1e-7)
        for _ in range(20):
            lw, lf = legs(*offsets)
            fw, ff = lw - width, lf - width
            if abs(fw) < 1e-12 and abs(ff) < 1e-12:
                break
            h = 1e-7
            aw, af = legs(offsets[0] + h, offsets[1])
            bw, bf = legs(offsets[0], offsets[1] + h)
            j11, j21, j12, j22 = (aw - lw) / h, (af - lf) / h, (bw - lw) / h, (bf - lf) / h
            det = j11 * j22 - j12 * j21
            offsets[0] -= (fw * j22 - j12 * ff) / det
            offsets[1] -= (j11 * ff - j21 * fw) / det
        d = tuple(offsets)

        def onCone(p):
            n, f = normal(p), off(p)
            return tuple(pi_ - f * ni for pi_, ni in zip(p, n))

        def patch(e, w, l, v, k):
            if k == 0:
                return tuple((1 - v) * p + v * q for p, q in zip(e, w))
            if k == 1:
                return tuple((1 - v) * p + v * q for p, q in zip(w, l))
            return onCone(tuple((1 - v) * p + v * q for p, q in zip(l, e)))

        nodes = (-0.9324695142, -0.6612093865, -0.2386191861, 0.2386191861, 0.6612093865,
                 0.9324695142)
        weights = (0.1713244924, 0.3607615730, 0.4679139346, 0.4679139346, 0.3607615730,
                   0.1713244924)
        stations, h, dv = 720, 1e-5, 1e-6
        total = 0.0
        for i in range(stations):
            theta = 2 * pi * i / stations
            at, before, after = points(theta), points(theta - h), points(theta + h)
            for node, weight in zip(nodes, weights):
                v = (node + 1) / 2
                for k in range(3):
                    X = patch(*at, v, k)
                    Xt = [(p - q) / (2 * h) for p, q in zip(patch(*after, v, k), patch(*before, v, k))]
                    Xv = [(p - q) / (2 * dv) for p, q in zip(patch(*at, v + dv, k), patch(*at, v - dv, k))]
                    cross = (Xt[1] * Xv[2] - Xt[2] * Xv[1], Xt[2] * Xv[0] - Xt[0] * Xv[2],
                             Xt[0] * Xv[1] - Xt[1] * Xv[0])
                    total += sum(p * q for p, q in zip(X, cross)) * weight / 2 * (2 * pi / stations)
        return abs(total) / 3, d, a

    def testChamferVaryingAngleConeWallHole(self):
        # Section 4 point 12: the rim of a hole through a drafted wall, the ball outside the hole
        # and inside the cone. With Narrowest angle (77.86 deg) and Widest angle (100 deg) the
        # material cut off is the test's own integral; one face more, ruled between the ball's
        # contacts, which lie on the hole's cylinder and on the cone
        shape = self._coneWallHoles()
        for widthAt, which in ((0, "narrowest"), (1, "widest")):
            with self.subTest(which):
                base, chamfer = self._varyingChamfer(shape, widthAt, size=1.0)
                self.assertEqual(len(chamfer.Base[1]), 1)
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                result = chamfer.Shape
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Faces), len(shape.Faces) + 1)
                expected, d, a = self._coneWallChamfer(1.0, which)
                # The cut alone (the body's measure is good to about 4e-7 of its 20700 mm3)
                self.assertLess(result.cut(shape).Volume, 1e-6)
                self._assertVolume(shape.cut(result).Volume, expected)
                new = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
                self.assertEqual(len(new), 1)
                ta = math.tan(self.CONE_DRAFT)
                rails = [e for e in new[0].Edges if not e.isSeam(new[0])]
                self.assertEqual(len(rails), 2)
                onHole = onCone = 0
                for edge in rails:
                    samples = [edge.valueAt(edge.FirstParameter + (edge.LastParameter
                               - edge.FirstParameter) * k / 16) for k in range(16)]
                    if all(abs(math.hypot(p.x, p.z - 10) - self.HOLE_R) < 1e-6 for p in samples):
                        onHole += 1
                    elif all(abs(math.hypot(p.x, p.y) - (self.CONE_R0 - p.z * ta)) < 1e-6
                             for p in samples):
                        onCone += 1
                self.assertEqual((onHole, onCone), (1, 1))
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)

    # ops#1216 (notes/chamfer-rim-freeform-1216.md 13): the cone kind as the free-form kind, two
    # constant offsets, dWall from the hole's wall and dFace from the cone, set so that both legs
    # are w in the rim's normal plane at the WidthAt station (Onshape's construction, RB221, RB235).
    # A shallow cone frustum (radius 200 to 140 over a height of 12, apex up at z 40: its side 11.3 deg
    # off level, the apex clear of the chamfer's reach) holed by a vertical cylinder of radius 3 at
    # (0, 160), clear of both seams: the rim is one closed edge between the cylinder and the cone, its
    # angle varying round it, symmetric in the plane x = 0 only
    CONE_RIM_CENTRE = (0.0, 160.0)

    def _coneRimHole(self, centre=None, pieces=1):
        V = FreeCAD.Vector
        x, y = self.CONE_RIM_CENTRE if centre is None else centre
        shape = Part.makeCone(200, 140, 12).cut(Part.makeCylinder(3, 40, V(x, y, -10)))
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if not e.Degenerated
               and all(abs(math.hypot(p.x - x, p.y - y) - 3) < 1e-5 and p.z > 1 for p in e.discretize(8))]
        self.assertEqual(len(rim), pieces)
        edge = shape.Edges[int(rim[0][4:]) - 1]
        self.assertEqual(edge.isClosed(), pieces == 1)
        cone = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomCone"][0].Surface
        return shape, rim, edge, cone

    @staticmethod
    def _railLegs(chamfered, edge, point, onWall, onCone):
        """Both legs (wall, cone) at the rim's point nearest point, any hole axis: from it to where
        the chamfer face's rails (edges all on the wall, all on the cone) cross its normal plane"""
        q = edge.distToShape(Part.Vertex(point))[1][0][0]
        u = edge.Curve.parameter(q)
        tangent = edge.tangentAt(u)
        tangent.normalize()
        q = edge.valueAt(u)
        faces = [f for f in chamfered.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
        wall = [e for f in faces for e in f.Edges if all(onWall(p) for p in e.discretize(6))]
        cone = [e for f in faces for e in f.Edges
                if all(onCone(p) for p in e.discretize(6)) and not all(onWall(p) for p in e.discretize(6))]
        return TestChamfer._crossing(wall, q, tangent), TestChamfer._crossing(cone, q, tangent)

    def testChamferConeRimMatchesOnshapeRB304(self):
        # RB304 (notes/onshape-facts.md, oracle 12-05; its reading corrected 12-05):
        # Onshape's chamfer on the two designed rims, the fork's reference point at Onshape's rim
        # parameter 0.5. Both legs there are Onshape's (w to 1e-4 / 2.3e-4); the two offsets are
        # Onshape's, recovered from its rails' start section by the wall's and the cone's normals'
        # closest approach (they meet there to 1e-6; a script on RB304's tabled
        # rails): A 0.636408 / 0.637977, B 0.788958 / 0.803056. One ball (0.636014, 0.812339)
        # misses both. Onshape's spline face approximates the construction to about 2e-3 on the legs
        # elsewhere and its volume by -0.27 % / +1.37 % (its rails sag toward the rim): not compared
        V = FreeCAD.Vector
        # A: the frustum R 200 to 140 over 12, hole r 3 along z at (0, 160), w 0.75
        shape, rim, edge, cone = self._coneRimHole()
        point = V(1.685941, 162.481452, 7.50196)
        base, chamfer = self._varyingChamfer(shape, 2, rim, 0.75)
        chamfer.WidthPoints = [point]
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        dWall, dFace, spread = self._twoOffsets(cone, chamfer.Shape, V(0, 160, 0), 3, z=1)
        self.assertLess(spread, 1e-6)
        self.assertAlmostEqual(dWall, 0.636408, delta=2e-4)
        self.assertAlmostEqual(dFace, 0.637977, delta=2e-4)
        legs = self._legsAt(chamfer.Shape, V(0, 160, 0), 3, edge, point, z=1)
        self.assertAlmostEqual(legs[0], 0.749983, delta=3e-4, msg=legs)
        self.assertAlmostEqual(legs[1], 0.749902, delta=3e-4, msg=legs)
        for name in ("Chamfer", "Body", "Base"):
            self.Doc.removeObject(name)
        # B: the cone R 20 at z 0 leaning in 10 deg, hole r 3 along +x at z 10 (the cone turned so
        # that its seam runs clear of the hole), w 1
        ta = math.tan(self.CONE_DRAFT)
        wallCone = Part.makeCone(self.CONE_R0, self.CONE_R0 - 20 * ta, 20)
        wallCone.rotate(V(0, 0, 0), V(0, 0, 1), 90)
        shape = wallCone.cut(Part.makeCylinder(self.HOLE_R, 20, V(10, 0, 10), V(1, 0, 0))).removeSplitter()

        def onWall(p):
            return abs(math.hypot(p.y, p.z - 10) - 3) < 1e-5

        def onCone(p):
            return abs(math.hypot(p.x, p.y) - (self.CONE_R0 - p.z * ta)) < 1e-4

        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if not e.Degenerated and e.isClosed() and all(onWall(p) and p.x > 12 for p in e.discretize(8))]
        self.assertEqual(len(rim), 1)
        edge = shape.Edges[int(rim[0][4:]) - 1]
        point = V(17.735219, 2.102323, 12.140149)
        base, chamfer = self._varyingChamfer(shape, 2, rim, 1.0)
        chamfer.WidthPoints = [point]
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        legs = self._railLegs(chamfer.Shape, edge, point, onWall, onCone)
        self.assertAlmostEqual(legs[0], 1.000229, delta=3e-4, msg=legs)
        self.assertAlmostEqual(legs[1], 1.000090, delta=3e-4, msg=legs)
        # At the symmetric stations th 0 (the hole's top, z 13) and th 180 (its bottom, z 7) the legs
        # differ as two offsets' do (Onshape's Lw - Lo 0.012052 / 0.016863; one ball's 0)
        for z, difference in ((13.0, 0.012052), (7.0, 0.016863)):
            p = edge.distToShape(Part.makeLine(V(0, 0, z), V(30, 0, z)))[1][0][0]
            lw, lo = self._railLegs(chamfer.Shape, edge, p, onWall, onCone)
            self.assertAlmostEqual(lw - lo, difference, delta=1e-3, msg=(p, lw, lo))

    def testChamferConeRimAtItsVertexAndOpposite(self):
        # The reference at the rim's own vertex and at the point opposite it (the stations' march
        # from the vertex both ways round, and the angle's branch at 180 deg): both legs w there
        V = FreeCAD.Vector
        shape, rim, edge, cone = self._coneRimHole()
        cx, cy = self.CONE_RIM_CENTRE
        centre = V(cx, cy, 0)
        w = 0.75
        vertex = edge.Vertexes[0].Point
        opposite = self._rimPoint(edge, 2 * cx - vertex.x, 2 * cy - vertex.y)
        for point in (vertex, opposite):
            with self.subTest(point=point):
                base, chamfer = self._varyingChamfer(shape, 2, rim, w)
                chamfer.WidthPoints = [point]
                self.Doc.recompute()
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                dWall, dFace, spread = self._twoOffsets(cone, chamfer.Shape, centre, 3, z=1)
                self.assertLess(spread, 1e-6, (dWall, dFace))
                legs = self._legsAt(chamfer.Shape, centre, 3, edge, point, z=1)
                self.assertAlmostEqual(legs[0], w, delta=1e-6, msg=legs)
                self.assertAlmostEqual(legs[1], w, delta=1e-6, msg=legs)
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)

    def testChamferConeRimInPiecesIsTheOneEdgeRim(self):
        # The same hole turned 90 deg about the cone's axis to (160, 0), across the cone's seam: the
        # rim in two pieces. Its chamfer at the turned reference point has the one-edge rim's two
        # offsets, both legs w there, and its cut the one-edge rim's (measured alone: the bodies'
        # volumes, about 1.1e6, carry more than the difference). The one-ball build refused this rim
        V = FreeCAD.Vector
        cx, cy = self.CONE_RIM_CENTRE
        w = 0.75
        shape, rim, edge, cone = self._coneRimHole()
        point = self._rimPoint(edge, cx + 3 * math.cos(math.radians(60)), cy + 3 * math.sin(math.radians(60)))
        base, chamfer = self._varyingChamfer(shape, 2, rim, w)
        chamfer.WidthPoints = [point]
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        one = self._twoOffsets(cone, chamfer.Shape, V(cx, cy, 0), 3, z=1)
        cut = shape.cut(chamfer.Shape).Volume
        for name in ("Chamfer", "Body", "Base"):
            self.Doc.removeObject(name)
        turned, rim2, edge2, cone2 = self._coneRimHole((cy, -cx), pieces=2)
        point2 = V(point.y, -point.x, point.z)
        base, chamfer = self._varyingChamfer(turned, 2, rim2, w)
        chamfer.WidthPoints = [point2, point2]
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        dWall, dFace, spread = self._twoOffsets(cone2, chamfer.Shape, V(cy, -cx, 0), 3, z=1)
        self.assertLess(spread, 1e-6)
        self.assertAlmostEqual(dWall, one[0], delta=1e-6)
        self.assertAlmostEqual(dFace, one[1], delta=1e-6)
        # 1.2e-5 apart measured: the pieces' tools are cut separately (the body's measure is 1e-5)
        self.assertLess(abs(turned.cut(chamfer.Shape).Volume - cut), 2e-5 * cut)
        piece = min((turned.Edges[int(name[4:]) - 1] for name in rim2),
                    key=lambda e: e.distToShape(Part.Vertex(point2))[0])
        legs = self._legsAt(chamfer.Shape, V(cy, -cx, 0), 3, piece, point2, z=1)
        self.assertAlmostEqual(legs[0], w, delta=1e-6, msg=legs)
        self.assertAlmostEqual(legs[1], w, delta=1e-6, msg=legs)

    def testChamferConeRimAcrossTheSeamIsBuilt(self):
        # ops#1216 D (macOS): the same hole turned onto the cone's seam has its rim in two or three
        # pieces, and the faces the cut changes integrate up to 0.36 off there; the chamfer is right
        # (its material measured alone) and is built, with the material it takes off the seam
        V = FreeCAD.Vector
        cuts = []
        for deg in (90.0, 0.0, -0.3, 0.3):
            p = math.radians(deg)
            cx, cy = 160 * math.cos(p), 160 * math.sin(p)
            shape = Part.makeCone(200, 140, 12).cut(Part.makeCylinder(3, 40, V(cx, cy, -10)))
            rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                   if not e.Degenerated
                   and all(abs(math.hypot(q.x - cx, q.y - cy) - 3) < 1e-5 and q.z > 1
                           for q in e.discretize(8))]
            # the reference point 60 degrees round the hole from its tangential direction
            a = math.radians(60) + p - math.radians(90)
            ray = Part.makeLine(V(cx + 3 * math.cos(a), cy + 3 * math.sin(a), -50),
                                V(cx + 3 * math.cos(a), cy + 3 * math.sin(a), 50))
            point = shape.getElement(rim[0]).distToShape(ray)[1][0][0]
            if len(rim) > 1:
                point = min((shape.getElement(n).distToShape(ray)[1][0][0] for n in rim),
                            key=lambda q: math.hypot(q.x - cx - 3 * math.cos(a), q.y - cy - 3 * math.sin(a)))
                # the piece holding the point leads
                rim.sort(key=lambda n: shape.getElement(n).distToShape(Part.Vertex(point))[0])
            self.assertEqual(len(rim) > 1, deg != 90.0, (deg, rim))
            base, chamfer = self._varyingChamfer(shape, 2, rim, 0.75)
            chamfer.WidthPoints = [point] * len(rim)
            self.Doc.recompute()
            self.assertTrue(chamfer.isValid(), (deg, chamfer.getStatusString()))
            cuts.append(sum(s.Volume for s in shape.cut(chamfer.Shape).Solids))
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
        for deg, cut in zip((0.0, -0.3, 0.3), cuts[1:]):
            self.assertLess(abs(cut - cuts[0]), 2e-5 * cuts[0], (deg, cut, cuts[0]))

    def testChamferConeRimConcaveBothLegsW(self):
        # A rod of radius 3 standing on the cone at (0, 160): the rim at its foot is concave, the
        # ball in the air. Not measured on Onshape for this kind (the free-form kind refuses a
        # concave rim); the construction's rule is the convex one's: both legs w at the reference
        # point (60 deg round the rod), the test's own crossing of the rails with the normal plane
        V = FreeCAD.Vector
        cx, cy = self.CONE_RIM_CENTRE
        w = 0.75
        shape = Part.makeCone(200, 140, 12).fuse(Part.makeCylinder(3, 20, V(cx, cy, 0))).removeSplitter()
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if not e.Degenerated
               and all(abs(math.hypot(p.x - cx, p.y - cy) - 3) < 1e-5 and 1 < p.z < 12 for p in e.discretize(8))]
        self.assertEqual(len(rim), 1)
        edge = shape.Edges[int(rim[0][4:]) - 1]
        point = self._rimPoint(edge, cx + 3 * math.cos(math.radians(60)), cy + 3 * math.sin(math.radians(60)))
        base, chamfer = self._varyingChamfer(shape, 2, rim, w)
        chamfer.WidthPoints = [point]
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertGreater(chamfer.Shape.Volume, base.Shape.Volume)
        legs = self._legsAt(chamfer.Shape, V(cx, cy, 0), 3, edge, point, z=1)
        self.assertAlmostEqual(legs[0], w, delta=1e-6, msg=legs)
        self.assertAlmostEqual(legs[1], w, delta=1e-6, msg=legs)

    def testChamferConeRimBothLegsWAtTheStation(self):
        # At a reference point off the plane of symmetry (60 deg round the hole from +x), and at the
        # narrowest and widest stations: both legs w there (the test's own crossing of the rails with
        # the rim's normal plane), the offsets constant round the rim. At the skew point the two
        # offsets differ: one ball (d = w tan(a / 2), the cone kind before) leaves the legs off w
        V = FreeCAD.Vector
        shape, rim, edge, cone = self._coneRimHole()
        cx, cy = self.CONE_RIM_CENTRE
        centre = V(cx, cy, 0)
        w = 0.75
        point = self._rimPoint(edge, cx + 3 * math.cos(math.radians(60)), cy + 3 * math.sin(math.radians(60)))
        expected = {0: self._extremumStation(shape, edge, False),
                    1: self._extremumStation(shape, edge, True),
                    2: point}
        offsets = {}
        for widthAt in (0, 1, 2):
            with self.subTest(widthAt=widthAt):
                base, chamfer = self._varyingChamfer(shape, widthAt, rim, w)
                if widthAt == 2:
                    chamfer.WidthPoints = [point]
                    self.Doc.recompute()
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                self.assertTrue(chamfer.Shape.isValid())
                self.assertEqual(len(chamfer.Shape.Faces), len(shape.Faces) + 1)
                dWall, dFace, spread = self._twoOffsets(cone, chamfer.Shape, centre, 3, z=1)
                self.assertLess(spread, 1e-6, (widthAt, dWall, dFace))
                legs = self._legsAt(chamfer.Shape, centre, 3, edge, expected[widthAt], z=1)
                self.assertAlmostEqual(legs[0], w, delta=1e-6, msg=(widthAt, legs))
                self.assertAlmostEqual(legs[1], w, delta=1e-6, msg=(widthAt, legs))
                offsets[widthAt] = (dWall, dFace)
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)
        self.assertEqual(sorted(offsets), [0, 1, 2])
        dWall, dFace = offsets[2]
        self.assertGreater(abs(dFace - dWall), 1e-4, offsets)

    def testChamferConeRimSymmetricStationIsOneBall(self):
        # In the plane of symmetry x = 0 the rim's normal plane holds the cone's axis: the cone's
        # section there is a straight generator, both faces flat across the rim, and both legs w is
        # one ball, dWall = dFace = w tan(a / 2) (a the material angle there): the reference point
        # over (0, 163), the rim's far side from the apex, and over (0, 157), its near side
        V = FreeCAD.Vector
        shape, rim, edge, cone = self._coneRimHole()
        cx, cy = self.CONE_RIM_CENTRE
        w = 0.75
        for y in (cy + 3, cy - 3):
            with self.subTest(y=y):
                point = self._rimPoint(edge, cx, y)
                (a,) = self._rimAngles(shape, edge, [point])
                base, chamfer = self._varyingChamfer(shape, 2, rim, w)
                chamfer.WidthPoints = [point]
                self.Doc.recompute()
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                dWall, dFace, spread = self._twoOffsets(cone, chamfer.Shape, V(cx, cy, 0), 3, z=1)
                self.assertLess(spread, 1e-6)
                self.assertAlmostEqual(dWall, w * math.tan(a / 2), delta=1e-6)
                self.assertAlmostEqual(dFace, w * math.tan(a / 2), delta=1e-6)
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)

    def testChamferConeRimRodEndBothLegsW(self):
        # A rod (the cylinder's inside the material, the ball inside it: sCylinder -1) of radius 3 at
        # (0, 160) up to the cone's side: its top rim between the rod and the cone, convex. Both legs
        # w at a reference point 60 deg round the rod (the test's own crossing of the rails with the
        # rim's normal plane), the offsets constant
        V = FreeCAD.Vector
        cx, cy = self.CONE_RIM_CENTRE
        w = 0.75
        shape = Part.makeCylinder(3, 40, V(cx, cy, -10)).common(Part.makeCone(200, 140, 12))
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if not e.Degenerated
               and all(abs(math.hypot(p.x - cx, p.y - cy) - 3) < 1e-5 and p.z > 1 for p in e.discretize(8))]
        self.assertEqual(len(rim), 1)
        edge = shape.Edges[int(rim[0][4:]) - 1]
        point = self._rimPoint(edge, cx + 3 * math.cos(math.radians(60)), cy + 3 * math.sin(math.radians(60)))
        base, chamfer = self._varyingChamfer(shape, 2, rim, w)
        chamfer.WidthPoints = [point]
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertLess(chamfer.Shape.Volume, base.Shape.Volume)

        def onWall(p):
            return abs(math.hypot(p.x - cx, p.y - cy) - 3) < 1e-5

        def onCone(p):
            return abs(math.hypot(p.x, p.y) - (200 - 5 * p.z)) < 1e-4

        legs = self._railLegs(chamfer.Shape, edge, point, onWall, onCone)
        self.assertAlmostEqual(legs[0], w, delta=1e-6, msg=legs)
        self.assertAlmostEqual(legs[1], w, delta=1e-6, msg=legs)

    def testChamferConeRimTiltedHoleBothLegsW(self):
        # The hole's axis tilted 5 deg about x and 3 deg about y: no plane of symmetry, no station
        # where one ball would do. Both legs w at the reference point (60 deg round), and at the
        # narrowest and widest stations (the test's own sampling)
        V = FreeCAD.Vector
        cx, cy = self.CONE_RIM_CENTRE
        w = 0.75
        axis = FreeCAD.Rotation(V(0, 1, 0), 3).multiply(FreeCAD.Rotation(V(1, 0, 0), 5)).multVec(V(0, 0, 1))
        foot = V(cx, cy, 8) - axis * 18
        shape = Part.makeCone(200, 140, 12).cut(Part.makeCylinder(3, 40, foot, axis))

        def fromAxis(p):
            d = p - foot
            return (d - axis * d.dot(axis)).Length

        def onWall(p):
            return abs(fromAxis(p) - 3) < 1e-5

        def onCone(p):
            return abs(math.hypot(p.x, p.y) - (200 - 5 * p.z)) < 1e-4

        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if not e.Degenerated and all(onWall(p) and p.z > 1 for p in e.discretize(8))]
        self.assertEqual(len(rim), 1)
        edge = shape.Edges[int(rim[0][4:]) - 1]
        self.assertTrue(edge.isClosed())
        start = edge.Vertexes[0].Point
        points = {0: self._extremumStation(shape, edge, False), 1: self._extremumStation(shape, edge, True),
                  2: edge.valueAt(edge.FirstParameter + (edge.LastParameter - edge.FirstParameter) / 6)}
        self.assertGreater(points[2].distanceToPoint(start), 1)
        for widthAt in (0, 1, 2):
            with self.subTest(widthAt=widthAt):
                base, chamfer = self._varyingChamfer(shape, widthAt, rim, w)
                if widthAt == 2:
                    chamfer.WidthPoints = [points[2]]
                    self.Doc.recompute()
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                legs = self._railLegs(chamfer.Shape, edge, points[widthAt], onWall, onCone)
                self.assertAlmostEqual(legs[0], w, delta=1e-6, msg=(widthAt, legs))
                self.assertAlmostEqual(legs[1], w, delta=1e-6, msg=(widthAt, legs))
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)

    def testChamferVaryingAngleSeveralEdges(self):
        # Section 4 point 12: four holes round the cone, each rim a closed edge of its own: one tool
        # each, four times one hole's cut. With At a reference point, one point per edge in the
        # selection's order (each at its hole's lowest point, the widest angle); the same points in
        # another order lie far from the edges they are for, and the chamfer fails
        V = FreeCAD.Vector
        shape = self._coneWallHoles((45.0, 135.0, 225.0, 315.0))
        base, chamfer = self._varyingChamfer(shape, 0, size=1.0)
        self.assertEqual(len(chamfer.Base[1]), 4)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        result = chamfer.Shape
        self.assertEqual(len(result.Faces), len(shape.Faces) + 4)
        one, d, a = self._coneWallChamfer(1.0, "narrowest")
        # each hole's material on its own: the four as one compound integrate 1.2e-5 short on
        # macOS (ops#1216 D), each alone right to 1e-6
        self._assertVolume(sum(s.Volume for s in shape.cut(result).Solids), 4 * one)
        wide, d, a = self._coneWallChamfer(1.0, "widest")
        lowest = []
        for name in chamfer.Base[1]:
            edge = base.Shape.getElement(name)
            low = min((edge.valueAt(edge.FirstParameter + (edge.LastParameter - edge.FirstParameter)
                                    * k / 720) for k in range(720)), key=lambda p: p.z)
            lowest.append(low)
        chamfer.WidthAt = "At a reference point"
        chamfer.WidthPoints = lowest
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertLess(abs(shape.cut(chamfer.Shape).Volume - 4 * wide), 1e-4 * wide)
        chamfer.WidthPoints = lowest[1:] + lowest[:1]
        self.Doc.recompute()
        self.assertFalse(chamfer.isValid())
        self.assertIn("the reference point for edge 1 is", chamfer.getStatusString())

    def testChamferVaryingAngleAtAReferencePoint(self):
        # Section 4 points 8-10 on T1: a point at the narrow side gives Narrowest angle's chamfer, one
        # at the wide side Widest angle's; one 1.5 off the narrow side (within w) still the narrow
        # station's. Fails, with the message: a point further than w, no point, two for one edge
        V = FreeCAD.Vector
        R, t = self.R942, self.T942
        narrow = self._ballVolume(self.W942 * math.tan((pi / 2 - t) / 2), 1)
        wide = self._ballVolume(self.W942 * math.tan((pi / 2 + t) / 2), 1)
        base, chamfer = self._varyingChamfer(self._varyingModel("boss"), 0)
        edgeAt = V(R, 0, R * math.tan(t))
        for points, expected in (([edgeAt], narrow), ([V(-R, 0, -R * math.tan(t))], wide),
                                 ([edgeAt + V(1.5, 0, 0)], narrow)):
            with self.subTest(points):
                chamfer.WidthAt = "At a reference point"
                chamfer.WidthPoints = points
                self.Doc.recompute()
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                self._assertVolume(chamfer.Shape.Volume - base.Shape.Volume, expected)
        for points, words in (([edgeAt + V(5, 0, 0)], "mm from it"), ([], "0 reference points"),
                              ([edgeAt, edgeAt], "2 reference points")):
            with self.subTest(points):
                chamfer.WidthPoints = points
                self.Doc.recompute()
                self.assertFalse(chamfer.isValid())
                self.assertIn(words, chamfer.getStatusString())

    def testChamferVaryingAngleOutsideTheGate(self):
        # Section 4 point 10: a varying edge picked with a straight edge is outside the gate: with
        # Narrowest angle OCCT's chamfer stands, with Widest angle it fails, saying why
        shape = self._varyingModel("boss")
        foot = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                if e.Curve.TypeId == "Part::GeomEllipse"]
        line = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                if e.Curve.TypeId == "Part::GeomLine"
                and all(abs(v.Point.x) > 29 for v in e.Vertexes)][:1]
        base, chamfer = self._varyingChamfer(shape, 0, foot + line)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        chamfer.WidthAt = "Widest angle"
        self.Doc.recompute()
        self.assertFalse(chamfer.isValid())
        self.assertIn("closed edge of its own", chamfer.getStatusString())

    def _holeChamferedPrism(self):
        # ops#952's prism (FilletFallbackTest.MixedCoverageTest: R 2, height 10) with a hole r 1.5
        # through its front wall y = 0..4, its axis through (17, 2, 5) tilted 20 deg from the
        # wall's normal in the plane z = 5, so its rim on y = 0 is a closed ellipse of varying
        # angle; that rim chamfered 0.5 by the construction. The hole and its chamfer lie inside
        # x 13..21, apart from the fillets' bands at x = 30 and x0
        mixed = models.MixedCoverageTest()
        prism, x0 = mixed.base()
        t = math.radians(20)
        d = FreeCAD.Vector(math.sin(t), math.cos(t), 0)
        hole = Part.makeCylinder(1.5, 20, FreeCAD.Vector(17, 2, 5) - d * 10, d)
        drilled = Part.Solid(prism.cut(hole).removeSplitter().Solids[0])
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(drilled.Edges)
               if e.isClosed() and all(abs(p.y) < 1e-6 and 13 < p.x < 21 for p in e.discretize(12))]
        self.assertEqual(len(rim), 1)
        _, chamfer = self._varyingChamfer(drilled, 0, rim, 0.5)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        # The construction's fill: a rational B-spline face (OCCT's chamfer has none here)
        self.assertTrue(any(f.Surface.TypeId == "Part::GeomBSplineSurface"
                            for f in chamfer.Shape.Faces))
        return mixed, prism, x0, chamfer.Shape

    def testMixedSelectionAfterAVaryingAngleChamfer(self):
        # Review pr509-r7 L1: ops#952's mixed selection (the full-round pair at x = 30 and the
        # concave line at x0) on a solid that carries a varying-angle chamfer's construction
        # faces builds, and removes what it removes from the plain prism: the default volume
        # integration on the construction's rational B-spline faces is off by about 1000 times
        # the coverage split's allowance, the shapes agree to 5e-7
        mixed, prism, x0, shape = self._holeChamferedPrism()
        top = 2 * mixed.R
        keys = [(30, 0), (30, top), (x0, top)]
        plain = prism.makeFillet(mixed.R, [mixed.edge_at(prism, *k) for k in keys])
        result = shape.makeFillet(mixed.R, [mixed.edge_at(shape, *k) for k in keys])
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(shape.Volume - result.Volume, prism.Volume - plain.Volume, delta=1e-5)

    def testFullRoundAfterAVaryingAngleChamferIsOneFace(self):
        # Review pr509-r7 L2: the full round of the pair at x = 30 (R 2, the wall 4) on a solid
        # that carries a varying-angle chamfer's construction faces is one half cylinder about
        # (28, 2) with one top arc of length 2 pi, as on the plain prism and as Onshape's
        mixed, prism, x0, shape = self._holeChamferedPrism()
        R, top, H = mixed.R, 2 * mixed.R, mixed.H
        result = shape.makeFillet(R, [mixed.edge_at(shape, 30, 0), mixed.edge_at(shape, 30, top)])
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(shape.Volume - result.Volume, 2 * (1 - pi / 4) * R * R * H, delta=1e-5)
        rounds = [f for f in result.Faces
                  if f.Surface.TypeId == "Part::GeomCylinder" and f.BoundBox.XMin > 27.9]
        self.assertEqual(len(rounds), 1)
        self.assertAlmostEqual(rounds[0].Area, pi * R * H, delta=1e-6)
        arcs = [e for e in result.Edges if e.BoundBox.XMin > 27.9
                and abs(e.BoundBox.ZMin - H) < 1e-6 and abs(e.BoundBox.ZMax - H) < 1e-6]
        self.assertEqual(len(arcs), 1)
        self.assertAlmostEqual(arcs[0].Length, pi * R, delta=1e-6)

    # ops#1051 class C (notes/class-c-chamfer-round-1051.md sections 6 and 8.2): a chamfer along a
    # hole's rim that runs over a round, the round's stretch picked. Onshape's face has two constant
    # ranges, a from the wall and b from the round and the plane, fixed at the stretch's middle by
    # the leg on the wall and the chord on the round: a cone on the flat with legs b down the wall
    # and a on the plane, a ruled face over the round. The expected values are Onshape's (bank rows
    # RB38, RB55, RB187-RB191); its dV is good to 0.08 only (8.2), its legs to 1e-5.

    @staticmethod
    def _holeOverRound(R, rh, d, seam=None):
        """H(R, rh, d): a plate 40 x 30 x 6, a round R along the top edge at y 0, a through hole rh at
        x 20 whose axis is at y R + d; seam: the hole's seam at that angle (deg) about its axis"""
        V = FreeCAD.Vector
        plate = Part.makeBox(40, 30, 6)
        top = [e for e in plate.Edges
               if abs(e.CenterOfMass.y) < 1e-6 and abs(e.CenterOfMass.z - 6) < 1e-6]
        plate = plate.makeFillet(R, top)
        hole = Part.makeCylinder(rh, 20, V(20, R + d, -5))
        if seam is not None:
            hole.rotate(V(20, R + d, 0), V(0, 0, 1), seam)
        return plate.cut(hole), V(20, R + d, 0)

    @staticmethod
    def _cornerOverRound(phi, Rc=8.0, R=3.0, rh=2.5, d=1.5):
        """C2: the plate's vertical corner at the origin rounded by Rc, the top's edges round it
        rounded by R (cylinder, torus, cylinder); the hole's axis at angle phi about the corner's
        axis, Rc - R - d from it, so that its rim's stretch lies on the torus"""
        V = FreeCAD.Vector
        plate = Part.makeBox(40, 30, 6)
        plate = plate.makeFillet(Rc, [e for e in plate.Edges if abs(e.CenterOfMass.x) < 1e-6
                                      and abs(e.CenterOfMass.y) < 1e-6])
        top = [e for e in plate.Edges if abs(e.BoundBox.ZMin - 6) < 1e-6
               and (e.BoundBox.YMax < Rc + 1e-6 or e.BoundBox.XMax < Rc + 1e-6)]
        plate = plate.makeFillet(R, top)
        r = Rc - R - d
        axis = V(Rc + r * math.cos(math.radians(phi)), Rc + r * math.sin(math.radians(phi)), 0)
        return plate.cut(Part.makeCylinder(rh, 20, axis + V(0, 0, -5))), axis

    def _rimChamfer(self, shape, axis, rh, size, size2=None, which="round", widthAt=0):
        base = self.Doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        self.Doc.recompute()
        names = []
        for i, e in enumerate(base.Shape.Edges):
            if e.BoundBox.ZMin < 1:
                continue
            middle = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
            if any(abs(math.hypot(p.x - axis.x, p.y - axis.y) - rh) > 1e-6
                   for p in (e.valueAt(e.FirstParameter), middle)):
                continue
            onPlane = e.BoundBox.ZMin > 6 - 1e-6
            if which == "all" or (which in ("round", "one")) != onPlane:
                names.append("Edge%d" % (i + 1))
        if which == "one":
            names = names[:1]
        chamfer = self.Doc.addObject("PartDesign::Chamfer", "Chamfer")
        body.addObject(chamfer)
        chamfer.Base = (base, names)
        chamfer.Size = size
        if size2 is not None:
            chamfer.ChamferType = "Two distances"
            chamfer.Size2 = size2
        chamfer.WidthAt = widthAt
        self.Doc.recompute()
        return base, chamfer

    def _assertRimLaw(self, base, chamfer, axis, rh, flatD, flatH, dV, faces=2):
        """The law's result: two new faces, a ruled face and a cone of legs flatD / flatH"""
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        shape = chamfer.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces), len(base.Shape.Faces) + faces)
        cones = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomCone"]
        ruled = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
        self.assertEqual((len(cones), len(ruled)), (1, 1))
        self.assertAlmostEqual(math.degrees(abs(cones[0].Surface.SemiAngle)),
                               math.degrees(math.atan2(flatH, flatD)), delta=2e-3)
        # The cone's arcs: on the wall at depth flatD, on the plane flatH out from the rim
        legs = {}
        for e in cones[0].Edges:
            if e.Curve.TypeId != "Part::GeomCircle":
                continue
            if abs(e.Curve.Radius - rh) < 1e-6:
                legs["D"] = 6 - e.Curve.Center.z
            else:
                legs["H"] = e.Curve.Radius - rh
        self.assertAlmostEqual(legs["D"], flatD, delta=1e-5)
        self.assertAlmostEqual(legs["H"], flatH, delta=1e-5)
        # Onshape's dV is good to 0.08 (section 8.2)
        self.assertAlmostEqual(shape.Volume - base.Shape.Volume, dV, delta=0.08)
        return cones[0], ruled[0]

    def _assertMiddle(self, ruled, axis, rh, R, d, depth, chord):
        """At the middle of the stretch (th -90 about the hole's axis): the leg on the wall and the
        chord from the rim to the round's boundary of the ruled face (section 8.2 point 4)"""
        V = FreeCAD.Vector
        y = axis.y - rh
        rim = V(axis.x, y, 6 - R + math.sqrt(R * R - (R - y) ** 2))
        cut = Part.Face(Part.makePolygon([V(axis.x, -1, -1), V(axis.x, 31, -1), V(axis.x, 31, 9),
                                          V(axis.x, -1, 9), V(axis.x, -1, -1)]))
        points = [v.Point for v in ruled.section(cut).Vertexes]
        wall = [p for p in points if abs(p.y - y) < 1e-6]
        round_ = [p for p in points if p.y < y - 1e-6]
        self.assertEqual((len(wall), len(round_)), (1, 1), points)
        self.assertAlmostEqual(rim.z - wall[0].z, depth, delta=1e-5)
        self.assertAlmostEqual((round_[0] - rim).Length, chord, delta=1e-5)

    def testChamferRimOverRoundEqualDistance(self):
        # Cases 1-4 (RB38 (a), RB55, RB189): flat legs and dV as Onshape's
        for R, rh, d, w, D, H, dV in ((3, 2.5, 1.5, 1.5, 0.998101, 0.497627, -6.515955),
                                      (3, 2.5, 1.5, 0.75, 0.497880, 0.393107, -2.152559),
                                      (3, 2.5, 1.5, 2.0, 1.418370, 0.347316, -8.359267),
                                      (6, 2.5, 1.5, 1.5, 1.167670, 0.962065, -12.022092),
                                      (3, 5, 3, 1.5, 0.765680, 0.109590, -4.241985),
                                      (3, 2.5, 0.5, 1.5, 0.765685, 0.109589, -2.624282)):
            with self.subTest(R=R, rh=rh, d=d, w=w):
                shape, axis = self._holeOverRound(R, rh, d)
                base, chamfer = self._rimChamfer(shape, axis, rh, w)
                cone, ruled = self._assertRimLaw(base, chamfer, axis, rh, D, H, dV)
                self._assertMiddle(ruled, axis, rh, R, d, w, w)
                self.Doc.removeObject("Chamfer")
                self.Doc.removeObject("Body")
                self.Doc.removeObject("Base")

    def testChamferRimOverRoundTwoDistances(self):
        # Cases 5 and 6 (RB188): Size is the chord on the round, Size2 the leg on the wall
        for w1, w2, D, H, dV in ((1.5, 1.5, 0.998101, 0.497627, -6.515955),
                                 (1.5, 1.25, 0.621360, 0.779467, -6.199934),
                                 (1.25, 1.5, 1.168006, 0.261542, -4.546290),
                                 (1.0, 0.75, 0.338332, 0.662715, -2.737844),
                                 (0.75, 1.0, 0.798843, 0.225540, -2.236885),
                                 (1.0, 0.5, 0.018178, 0.862711, -0.977267),
                                 (0.5, 1.0, 0.908821, 0.014834, -0.743156),
                                 (0.75, 0.5, 0.196918, 0.560673, -1.343016),
                                 (0.5, 0.75, 0.622895, 0.153591, -1.154636)):
            with self.subTest(w1=w1, w2=w2):
                shape, axis = self._holeOverRound(3, 2.5, 1.5)
                base, chamfer = self._rimChamfer(shape, axis, 2.5, w1, w2)
                cone, ruled = self._assertRimLaw(base, chamfer, axis, 2.5, D, H, dV)
                self._assertMiddle(ruled, axis, 2.5, 3, 1.5, w2, w1)
                self.Doc.removeObject("Chamfer")
                self.Doc.removeObject("Body")
                self.Doc.removeObject("Base")

    def testChamferRimOverRoundRefusedWhereOnshapeRefuses(self):
        # Cases 7, 8 and 12 (RB188, RB191, RB187; 8.2 R1, R2): no positive ranges; the footprint
        # leaves the torus over its seam
        V = FreeCAD.Vector
        cases = [(self._holeOverRound(3, 2.5, 1.5), 2.5, 1.5, 0.75),
                 (self._holeOverRound(3, 2.5, 1.5), 2.5, 0.75, 1.5),
                 (self._holeOverRound(3, 2.5, -0.2), 2.5, 1.5, None)]
        for phi, w in ((210, 1.5), (210, 1.25), (210, 1.0), (210, 0.75), (215, 1.5)):
            cases.append((self._cornerOverRound(phi), 2.5, w, None))
        for (shape, axis), rh, w1, w2 in cases:
            with self.subTest(axis=axis, w1=w1, w2=w2):
                base, chamfer = self._rimChamfer(shape, axis, rh, w1, w2)
                self.assertFalse(chamfer.isValid())
                self.assertIn("Onshape refuses it as well", chamfer.getStatusString())
                self.Doc.removeObject("Chamfer")
                self.Doc.removeObject("Body")
                self.Doc.removeObject("Base")

    def testChamferRimOverTorusRound(self):
        # Cases 9-11 (RB187): the stretch on the torus of a rounded corner; case 10 is the studio's
        # form (the fork's strip passed both seams there: 15 faces)
        for phi, w, D, H, dV in ((225, 1.5, 0.998101, 0.497625, -7.526189),
                                 (220, 1.5, 0.998101, 0.497625, -7.548277),
                                 (225, 1.0, 0.658486, 0.462719, -3.920400)):
            with self.subTest(phi=phi, w=w):
                shape, axis = self._cornerOverRound(phi)
                base, chamfer = self._rimChamfer(shape, axis, 2.5, w)
                self._assertRimLaw(base, chamfer, axis, 2.5, D, H, dV)
                self.Doc.removeObject("Chamfer")
                self.Doc.removeObject("Body")
                self.Doc.removeObject("Base")

    def testChamferRimOverRoundWhateverTheSeamAndListing(self):
        # Case 14 (RB189): the hole's seam turned into the round's stretch (two edges on the round,
        # either or both listed), and the whole rim listed: case 1's solid
        # The round's stretch runs from th -143.13 to -36.87 deg about the hole's axis
        for seam, which in ((None, "all"), (0, "round"), (240, "round"), (240, "one"),
                            (270, "round"), (270, "one"), (300, "all")):
            with self.subTest(seam=seam, which=which):
                shape, axis = self._holeOverRound(3, 2.5, 1.5, seam)
                base, chamfer = self._rimChamfer(shape, axis, 2.5, 1.5, which=which)
                cone, ruled = self._assertRimLaw(base, chamfer, axis, 2.5, 0.998101, 0.497627,
                                                 -6.515955)
                self.Doc.removeObject("Chamfer")
                self.Doc.removeObject("Body")
                self.Doc.removeObject("Base")

    def testChamferRimOverRoundKeepsOtherCases(self):
        # Case 17 (RB38 (d)): the hole on the flat, a 45 deg cone, unchanged. Case 21: WidthAt
        # Widest still raises along a rim whose faces' angle varies
        shape, axis = self._holeOverRound(3, 2.5, 6)
        base, chamfer = self._rimChamfer(shape, axis, 2.5, 1.5, which="flat")
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertEqual(len(chamfer.Shape.Faces), len(base.Shape.Faces) + 1)
        self.assertAlmostEqual(chamfer.Shape.Volume - base.Shape.Volume, -pi * 6.75, delta=1e-6)
        self.Doc.removeObject("Chamfer")
        self.Doc.removeObject("Body")
        self.Doc.removeObject("Base")
        shape, axis = self._holeOverRound(3, 2.5, 1.5)
        base, chamfer = self._rimChamfer(shape, axis, 2.5, 1.5, widthAt=1)
        self.assertFalse(chamfer.isValid())
        self.assertIn("choose Narrowest angle", chamfer.getStatusString())

    # ops#1216 PR 1, the guard (notes/chamfer-rim-freeform-1216.md in the ops repository, the
    # skeptic's PR 1): no WidthAt but Narrowest angle builds the width on both faces all round where
    # the faces' angle may vary, also where a chain's setbacks differ and where a face is free-form

    def _guardChamfer(self, shape, edges, widthAts, size=0.5, points=None):
        """Per WidthAt index: (valid, volume change, status) of a chamfer of the edges"""
        results = []
        for widthAt in widthAts:
            base, chamfer = self._varyingChamfer(shape, widthAt, edges, size)
            if points is not None:
                chamfer.WidthPoints = points
                self.Doc.recompute()
            valid = chamfer.isValid()
            change = chamfer.Shape.Volume - base.Shape.Volume if valid else None
            results.append((valid, change, chamfer.getStatusString()))
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
        return results

    def _assertGuarded(self, result, words):
        valid, _, status = result
        self.assertFalse(valid)
        self.assertIn(words, status)
        self.assertIn("closed edge of its own", status)
        self.assertIn("choose Narrowest angle", status)

    def testChamferGuardChainWithAVaryingRim(self):
        # Silent path 4: Q-TAPER's chain (its setbacks differ) and, in the same chamfer, the rim of
        # a hole r 1.5 tilted 20 deg through the block's top, an ellipse of varying angle. Before,
        # the chain's pass ran with no WidthAt, so Widest angle built OCCT's width all round there
        V = FreeCAD.Vector
        t = math.radians(20)
        axis = V(math.sin(t), 0, math.cos(t))
        hole = Part.makeCylinder(1.5, 20, V(10, 7, 2.5) - axis * 10, axis)
        body, base, e = self._taper_body(cut=hole)
        shape = base.Shape.copy()
        rim = ["Edge%d" % (i + 1) for i, edge in enumerate(shape.Edges)
               if edge.isClosed() and all(abs(p.z - 5) < 1e-6 for p in edge.discretize(8))]
        self.assertEqual(len(rim), 1)
        self.assertEqual(shape.Edges[int(rim[0][4:]) - 1].Curve.TypeId, "Part::GeomEllipse")
        chain = [e["end5"], e["side+"], e["end15"], e["side-"]]
        self.Doc.removeObject(body.Name)
        self.Doc.removeObject(base.Name)
        narrowest, widest = self._guardChamfer(shape, chain, (0, 1))
        # The chain alone has no varying edge: WidthAt changes nothing
        self.assertTrue(narrowest[0] and widest[0], (narrowest, widest))
        self.assertEqual(narrowest[1], widest[1])
        narrowest, widest = self._guardChamfer(shape, chain + rim, (0, 1))
        self.assertTrue(narrowest[0], narrowest[2])
        self._assertGuarded(widest, "at the widest angle")

    @staticmethod
    def _loftTopBlock():
        """A block 40 x 40 whose top is a B-spline surface, lofted between two spline sections at
        x = -20 (bulging to 13 at y = 0) and x = 20 (sagging to 8), so its slope varies round a
        vertical hole r 3 through it"""
        V = FreeCAD.Vector

        def section(x, mid):
            top = Part.BSplineCurve()
            top.interpolate([V(x, 20, 10), V(x, 5, mid + 1), V(x, 0, mid), V(x, -5, mid - 0.5),
                             V(x, -20, 10)])
            return Part.Wire([Part.makeLine(V(x, -20, 0), V(x, 20, 0)),
                              Part.makeLine(V(x, 20, 0), V(x, 20, 10)), top.toShape(),
                              Part.makeLine(V(x, -20, 10), V(x, -20, 0))])

        loft = Part.makeLoft([section(-20, 13), section(20, 8)], True, False)
        return loft.cut(Part.makeCylinder(3, 40, V(0, 0, -5))).Solids[0]

    def testChamferGuardRimInAFreeFormFace(self):
        # The B-spline rims of ops#1216: anglesVary refused a free-form face and counted its edges
        # as constant, so every WidthAt built OCCT's width all round, silently (Onshape rolls one
        # ball, RB221-RB228). The angle is measured by projection (PR 617), and the rim, which the cut
        # leaves in two edges, is a rim in pieces (PR 3): every WidthAt rolls the ball now, Widest
        # removing the most (testChamferRimInPieces* check the ball itself)
        shape = self._loftTopBlock()
        self.assertTrue(any(f.Surface.TypeId == "Part::GeomBSplineSurface" for f in shape.Faces))
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if all(abs(math.hypot(p.x, p.y) - 3) < 1e-5 and p.z > 5 for p in e.discretize(8))]
        self.assertTrue(rim)
        narrowest, widest, atPoint = self._guardChamfer(
            shape, rim, (0, 1, 2), points=[FreeCAD.Vector(3, 0, 10.5)] * len(rim))
        self.assertEqual(len(rim), 2)
        for result in (narrowest, widest, atPoint):
            self.assertTrue(result[0], result[2])
        self.assertLess(widest[1], narrowest[1] - 0.1)
        self.assertLess(widest[1], atPoint[1])

    def testChamferGuardConstantAngleOnFreeFormFaces(self):
        # The skeptic's case 6: a constant angle measured on a free-form face stays constant (the
        # projection's noise measured 7e-10 rad here, the threshold 1e-6), so Widest angle builds
        # Narrowest angle's chamfer: the rim of a hole coaxial with a revolved spline dome, and the
        # top edge of an extruded spline wall, each also as B-spline faces (toNurbs)
        V = FreeCAD.Vector
        profile = Part.BSplineCurve()
        profile.interpolate([V(0, 0, 12), V(5, 0, 11.5), V(10, 0, 9.5), V(15, 0, 6)])
        half = Part.Face(Part.Wire([Part.makeLine(V(0, 0, 0), V(15, 0, 0)),
                                    Part.makeLine(V(15, 0, 0), V(15, 0, 6)), profile.toShape(),
                                    Part.makeLine(V(0, 0, 12), V(0, 0, 0))]))
        dome = Part.Solid(half.revolve(V(0, 0, 0), V(0, 0, 1), 360).Shells[0])
        dome = dome.cut(Part.makeCylinder(3, 40, V(0, 0, -5))).Solids[0]
        spline = Part.BSplineCurve()
        spline.interpolate([V(0, 0, 0), V(5, 2, 0), V(10, -1, 0), V(15, 1.5, 0), V(20, 0, 0)])
        wall = Part.Face(Part.Wire([spline.toShape(), Part.makeLine(V(20, 0, 0), V(20, 10, 0)),
                                    Part.makeLine(V(20, 10, 0), V(0, 10, 0)),
                                    Part.makeLine(V(0, 10, 0), V(0, 0, 0))])).extrude(V(0, 0, 6))

        def domeRim(shape):
            return ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                    if e.isClosed()
                    and all(abs(math.hypot(p.x, p.y) - 3) < 1e-5 and p.z > 5
                            for p in e.discretize(8))]

        def wallTop(shape):
            return ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                    if all(abs(p.z - 6) < 1e-6 for p in e.discretize(8)) and e.Length > 20.2]

        cases = (("dome", dome, domeRim), ("dome nurbs", dome.toNurbs(), domeRim),
                 ("wall", wall, wallTop), ("wall nurbs", wall.toNurbs(), wallTop))
        for name, shape, picks in cases:
            with self.subTest(name):
                closedForm = ("Part::GeomPlane", "Part::GeomCylinder")
                self.assertTrue(any(f.Surface.TypeId not in closedForm for f in shape.Faces))
                edges = picks(shape)
                self.assertEqual(len(edges), 1)
                narrowest, widest = self._guardChamfer(shape, edges, (0, 1))
                self.assertTrue(narrowest[0], narrowest[2])
                self.assertTrue(widest[0], widest[2])
                if name.startswith("dome"):
                    # ops#1216 PR 2: both roll one ball round the rim (128 stations), each from its
                    # own reference station: the same ball within the stations' 1e-6 over a
                    # chamfer face of about 15 mm^2
                    self.assertAlmostEqual(narrowest[1], widest[1], delta=1e-5)
                else:
                    self.assertEqual(narrowest[1], widest[1])

    # ops#1216 PR 2 (notes/chamfer-rim-freeform-1216.md 2 a, 13): a closed rim between a hole's
    # cylinder and a free-form face is chamfered by two constant offsets rolled round it (Onshape's
    # RB221-RB222, RB235), both legs w in the rim's normal plane at the WidthAt station

    @staticmethod
    def _oneEdgeRims(shape):
        """The shape with each rim on its B-spline top merged into one closed edge, as the studios'
        rims are (a cut leaves the rim in two edges here)"""
        unify = Part.ShapeUpgrade.UnifySameDomain(shape, True, True, True)
        unify.setSafeInputMode(True)
        unify.build()
        return unify.shape().Solids[0]

    @staticmethod
    def _rims(shape, holes, r):
        return [["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                 if all(abs(math.hypot(p.x - x, p.y - y) - r) < 1e-5 and p.z > 5
                        for p in e.discretize(8))]
                for x, y in holes]

    @staticmethod
    def _chamferFace(chamfered, centre, r, z):
        """The chamfer face on a closed rim of a hole (vertical axis through centre, radius r), above
        height z, its rail on the wall and its rail on the other face (not the seams between them);
        a rim in pieces has a face per piece: the rails of all of them"""

        def onWall(p):
            return abs(math.hypot(p.x - centre.x, p.y - centre.y) - r) < 1e-5 and p.z > z

        faces = [f for f in chamfered.Faces
                 if f.Surface.TypeId == "Part::GeomBSplineSurface"
                 and any(all(onWall(p) for p in e.discretize(6)) for e in f.Edges)]
        assert faces
        wall = [e for f in faces for e in f.Edges if all(onWall(p) for p in e.discretize(6))]
        other = [e for f in faces for e in f.Edges if not any(onWall(p) for p in e.discretize(6))]
        assert wall and other, (len(wall), len(other))
        return faces[0], wall, other

    @staticmethod
    def _crossing(edges, point, tangent):
        """The distance from point to where the edges cross the plane through it normal to tangent
        (the crossing nearest the point)"""
        best = None
        for e in edges:
            first, last = e.FirstParameter, e.LastParameter
            n = 400
            us = [first + (last - first) * k / n for k in range(n + 1)]
            g = [(e.valueAt(u) - point).dot(tangent) for u in us]
            for k in range(n):
                if g[k] == 0 or g[k] * g[k + 1] < 0:
                    a, b, ga = us[k], us[k + 1], g[k]
                    for _ in range(80):
                        m = (a + b) / 2
                        gm = (e.valueAt(m) - point).dot(tangent)
                        a, b, ga = (a, m, ga) if ga * gm <= 0 else (m, b, gm)
                    d = (e.valueAt((a + b) / 2) - point).Length
                    best = d if best is None else min(best, d)
        assert best is not None
        return best

    @staticmethod
    def _wallBall(top, chamfered, r, z=5):
        """One ball's radius d (the plane kind; a cone or free-form rim has two offsets:
        _twoOffsets). The ball radius d at 24 stations of a chamfer's contact on a vertical hole wall (axis z,
        radius r) above height z: the centre out from the wall at d from the top surface"""
        V = FreeCAD.Vector

        def onWall(p):
            return abs(math.hypot(p.x, p.y) - r) < 1e-6 and p.z > z

        def foot(p):
            u, v = top.parameter(p)
            return top.value(u, v)

        def ruling(e):
            # The wall's seam (a B-spline after toNurbs): one (x, y) all along
            a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
            return math.hypot(a.x - b.x, a.y - b.y) < 1e-9 and not e.isClosed()

        rails = [e for e in chamfered.Edges
                 if not ruling(e) and all(onWall(p) for p in e.discretize(6))]
        radii = []
        for e in rails:
            for p in e.discretize(25)[:-1]:
                out = V(p.x, p.y, 0)
                out.normalize()
                low, high = 0.01, 3.0
                for _ in range(70):
                    t = (low + high) / 2
                    q = p + out * t
                    low, high = (t, high) if (foot(q) - q).Length > t else (low, t)
                radii.append(t)
        return radii

    @classmethod
    def _legsAt(cls, chamfered, centre, r, edge, point, z=1):
        """The chamfer's two legs (wall, other face) at the rim's point nearest point: from it to
        where the chamfer face's rails cross the rim's normal plane there (RB235's reading)"""
        p = edge.distToShape(Part.Vertex(point))[1][0][0]
        u = edge.Curve.parameter(p)
        tangent = edge.tangentAt(u)
        tangent.normalize()
        p = edge.valueAt(u)
        _, wall, other = cls._chamferFace(chamfered, centre, r, z)
        return cls._crossing(wall, p, tangent), cls._crossing(other, p, tangent)

    @classmethod
    def _twoOffsets(cls, top, chamfered, centre, r, z=1):
        """The chamfer's offsets (dWall, dFace) and the spread of dWall along it: a contact L on the
        top surface, moved dFace along the surface's normal into the material, is the centre at dWall
        from the hole's wall; dFace is the one that makes dWall the same at every station (48).
        One ball: dWall = dFace"""
        _, _, other = cls._chamferFace(chamfered, centre, r, z)
        contacts = []
        for e in other:
            contacts += e.discretize(max(8, int(48 * e.Length / sum(x.Length for x in other))))[:-1]
        inward = []
        for p in contacts:
            n = top.normal(*top.parameter(p))
            inward.append(-n if n.z > 0 else n)

        def walls(dFace):
            return [math.hypot(c.x - centre.x, c.y - centre.y) - r
                    for c in (p + n * dFace for p, n in zip(contacts, inward))]

        def spread(dFace):
            w = walls(dFace)
            return max(w) - min(w)

        lo, hi = 0.05, 3.0
        g = (math.sqrt(5) - 1) / 2
        for _ in range(90):
            a, b = hi - g * (hi - lo), lo + g * (hi - lo)
            lo, hi = (lo, b) if spread(a) < spread(b) else (a, hi)
        dFace = (lo + hi) / 2
        w = walls(dFace)
        return sum(w) / len(w), dFace, max(w) - min(w)

    @staticmethod
    def _rimPoint(edge, x, y):
        """The rim's point over (x, y)"""
        return edge.distToShape(Part.makeLine(FreeCAD.Vector(x, y, -50), FreeCAD.Vector(x, y, 50)))[1][0][0]

    @classmethod
    def _extremumStation(cls, shape, edge, widest):
        """The rim's station of its narrowest or widest material angle: 720 samples, then a golden
        section between the best sample's neighbours"""
        first, last = edge.FirstParameter, edge.LastParameter
        span = (last - first) / 720

        def value(u):
            u = first + (u - first) % (last - first)
            (a,) = cls._rimAngles(shape, edge, [edge.valueAt(u)])
            return a if widest else -a

        best = max((first + span * k for k in range(720)), key=value)
        lo, hi = best - span, best + span
        g = (math.sqrt(5) - 1) / 2
        for _ in range(50):
            a, b = hi - g * (hi - lo), lo + g * (hi - lo)
            lo, hi = (lo, b) if value(a) > value(b) else (a, hi)
        u = first + ((lo + hi) / 2 - first) % (last - first)
        return edge.valueAt(u)

    @staticmethod
    def _rimAngles(shape, edge, points):
        """The material angle at points of an edge, from its two faces' normals"""
        faces = [f for f in shape.Faces if any(e.isSame(edge) for e in f.Edges)]
        angles = []
        for p in points:
            n = []
            for f in faces:
                u, v = f.Surface.parameter(p)
                normal = f.Surface.normal(u, v)
                if f.Orientation == "Reversed":
                    normal = -normal
                n.append(normal)
            angles.append(pi - n[0].getAngle(n[1]))
        return angles

    def testChamferRimInAFreeFormFaceBuildsOneBall(self):
        # RB221, RB235 (notes/chamfer-rim-freeform-1216.md 13): two constant offsets, dWall from the
        # wall and dFace from the top, set so that both legs are w in the rim's normal plane at the
        # WidthAt station; three different results, none OCCT's width on both faces all round
        # (which every WidthAt built silently before PR 1)
        V = FreeCAD.Vector
        shape = self._oneEdgeRims(self._loftTopBlock())
        top = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"][0].Surface
        (rim,) = self._rims(shape, [(0, 0)], 3)
        self.assertEqual(len(rim), 1)
        edge = shape.Edges[int(rim[0][4:]) - 1]
        self.assertTrue(edge.isClosed())
        w = 0.5
        occt = shape.makeChamfer(w, [edge]).Volume - shape.Volume
        point = V(3, 0, 10.5)
        # The stations of the narrowest and widest angles, and the point's (its nearest on the rim)
        expected = {0: self._extremumStation(shape, edge, False),
                    1: self._extremumStation(shape, edge, True),
                    2: edge.distToShape(Part.Vertex(point))[1][0][0]}
        changes = []
        for widthAt in (0, 1, 2):
            base, chamfer = self._varyingChamfer(shape, widthAt, rim, w)
            if widthAt == 2:
                chamfer.WidthPoints = [point]
                self.Doc.recompute()
            self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
            self.assertEqual(len(chamfer.Shape.Faces), len(shape.Faces) + 1)
            dWall, dFace, spread = self._twoOffsets(top, chamfer.Shape, V(0, 0, 0), 3, z=5)
            self.assertLess(spread, 1e-6, (widthAt, dWall, dFace))
            legs = self._legsAt(chamfer.Shape, V(0, 0, 0), 3, edge, expected[widthAt], z=5)
            self.assertAlmostEqual(legs[0], w, delta=1e-5, msg=(widthAt, legs))
            self.assertAlmostEqual(legs[1], w, delta=1e-5, msg=(widthAt, legs))
            change = chamfer.Shape.Volume - base.Shape.Volume
            self.assertGreater(abs(change - occt), 0.1, widthAt)
            changes.append(change)
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
        self.assertLess(changes[1], changes[2])
        self.assertLess(changes[2], changes[0])

    def testChamferRimInAFreeFormFaceWithAnOpenEdgeFails(self):
        # Review r4 R1 (ops#1216, c879's ruling): the loft-top block's rim picked with one of the
        # block's vertical edges is not the construction's (an open edge), so OCCT's width on both
        # faces all round came back at Narrowest angle with no error. It fails now at every WidthAt,
        # saying why; the vertical edge alone still builds
        shape = self._oneEdgeRims(self._loftTopBlock())
        (rim,) = self._rims(shape, [(0, 0)], 3)
        self.assertEqual(len(rim), 1)
        # A corner of the block (two planes), not the hole's seam
        vertical = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                    if e.Curve.TypeId == "Part::GeomLine"
                    and abs(abs(e.tangentAt(e.FirstParameter).z) - 1) < 1e-9
                    and len(shape.ancestorsOfType(e, Part.Face)) == 2]
        self.assertTrue(vertical)
        for widthAt in (0, 1):
            base, chamfer = self._varyingChamfer(shape, widthAt, rim + vertical[:1], 0.5)
            self.assertFalse(chamfer.isValid(), widthAt)
            self.assertIn("chamfer the rim on its own", chamfer.getStatusString(), widthAt)
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
        base, chamfer = self._varyingChamfer(shape, 0, vertical[:1], 0.5)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        for name in ("Chamfer", "Body", "Base"):
            self.Doc.removeObject(name)

    def testChamferRimInAFreeFormFaceMatchesPlaneKind(self):
        # Review r1 F1/F2, section 13 (ops#1216): a block whose top is tilted 15 deg about x, hole
        # r 3, w 0.5, built as is (plane kind) and after toNurbs (free-form kind). At the narrowest
        # and widest angles (stations in the plane of symmetry x = 0, both faces flat across the
        # rim) the two offsets are the plane kind's one ball, d = w tan(a / 2), within 1e-6. At a
        # reference point where the rim is inclined (3, 0), at one between (-2.30, 1.93) and at the
        # rim's vertex, the free-form kind's legs are w in the rim's normal plane (it differs there
        # from the plane kind, which keeps one ball: plane-kind debt by VA-H)
        V = FreeCAD.Vector
        t = math.tan(math.radians(15))
        block = Part.makeBox(40, 40, 10, V(-20, -20, 0))
        block = block.cut(Part.makeBox(80, 80, 40, V(-40, -40, 8)).rotated(V(0, 0, 8), V(1, 0, 0), 15))
        points = [V(3, 0, 8), V(-3 * math.cos(math.radians(40)), 3 * math.sin(math.radians(40)),
                                8 + 3 * math.sin(math.radians(40)) * t)]
        offsets = {}
        for nurbs in (False, True):
            shape = (block.toNurbs() if nurbs else block).cut(Part.makeCylinder(3, 40, V(0, 0, -5)))
            # A cut leaves the B-spline rim in two edges: one closed edge, as the studios' are
            shape = self._oneEdgeRims(shape)
            self.assertEqual(any(f.Surface.TypeId == "Part::GeomBSplineSurface"
                                 for f in shape.Faces), nurbs)
            top = [f for f in shape.Faces if f.Area > 1000 and f.CenterOfMass.z > 5][0].Surface
            (rim,) = self._rims(shape, [(0, 0)], 3)
            self.assertEqual(len(rim), 1)
            edge = shape.Edges[int(rim[0][4:]) - 1]
            cases = [(0, None), (1, None)]
            if nurbs:
                cases += [(2, p) for p in points + [edge.Vertexes[0].Point]]
            for widthAt, point in cases:
                base, chamfer = self._varyingChamfer(shape, widthAt, rim, 0.5)
                if point is not None:
                    chamfer.WidthPoints = [point] * len(rim)
                    self.Doc.recompute()
                self.assertTrue(chamfer.isValid(), (nurbs, widthAt, str(point), chamfer.getStatusString()))
                dWall, dFace, spread = self._twoOffsets(top, chamfer.Shape, V(0, 0, 0), 3, z=5)
                self.assertLess(spread, 1e-6, (nurbs, widthAt, point))
                if point is None:
                    offsets.setdefault(widthAt, []).append((dWall, dFace))
                else:
                    legs = self._legsAt(chamfer.Shape, V(0, 0, 0), 3, edge, point, z=5)
                    self.assertAlmostEqual(legs[0], 0.5, delta=1e-5, msg=(str(point), legs))
                    self.assertAlmostEqual(legs[1], 0.5, delta=1e-5, msg=(str(point), legs))
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)
        for widthAt, ((planeWall, planeFace), (wall, face)) in offsets.items():
            self.assertAlmostEqual(planeWall, planeFace, delta=1e-6, msg=widthAt)
            self.assertAlmostEqual(wall, planeWall, delta=1e-6, msg=widthAt)
            self.assertAlmostEqual(face, planeFace, delta=1e-6, msg=widthAt)

    def testChamferRimsInAFreeFormFaceEachTheirOwnBall(self):
        # RB222: holes in one chamfer each get their own offsets, one face per rim, both legs w at
        # each rim's own widest station
        V = FreeCAD.Vector
        block = self._loftTopBlock().fuse(Part.makeCylinder(3, 40, V(0, 0, -5))).removeSplitter()
        holes = [(-9, 4), (8, -6)]
        for x, y in holes:
            block = block.cut(Part.makeCylinder(2, 40, V(x, y, -5)))
        shape = self._oneEdgeRims(block.Solids[0])
        top = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"][0].Surface
        rims = self._rims(shape, holes, 2)
        self.assertEqual([len(r) for r in rims], [1, 1])
        base, chamfer = self._varyingChamfer(shape, 1, rims[0] + rims[1], 0.5)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertEqual(len(chamfer.Shape.Faces), len(shape.Faces) + 2)
        walls = []
        for (x, y), rim in zip(holes, rims):
            dWall, dFace, spread = self._twoOffsets(top, chamfer.Shape, V(x, y, 0), 2, z=5)
            self.assertLess(spread, 1e-6)
            edge = shape.Edges[int(rim[0][4:]) - 1]
            legs = self._legsAt(chamfer.Shape, V(x, y, 0), 2, edge,
                                self._extremumStation(shape, edge, True), z=5)
            self.assertAlmostEqual(legs[0], 0.5, delta=1e-5, msg=legs)
            self.assertAlmostEqual(legs[1], 0.5, delta=1e-5, msg=legs)
            walls.append(dWall)
        self.assertGreater(abs(walls[0] - walls[1]), 1e-3)

    def testChamferRimInAFreeFormFaceSteepTilt(self):
        # Review r2 debt (ops#1216 PR 2): a block whose top is tilted 25 or 30 deg, as a B-spline,
        # hole r 3, w 0.5, Narrowest angle: the tool's cut by the face's solid returned the region
        # whole, "not one solid", and OCCT's width was kept (decision A). With the other order
        # tried, it builds the plane kind's ball: the narrowest station is in the plane of symmetry,
        # both faces flat across the rim, a = 90 deg - tilt, so dWall = dFace = w tan(a / 2)
        V = FreeCAD.Vector
        for tilt in (25, 30):
            with self.subTest(tilt=tilt):
                block = Part.makeBox(40, 40, 10, V(-20, -20, 0))
                block = block.cut(Part.makeBox(80, 80, 40, V(-40, -40, 8)).rotated(
                    V(0, 0, 8), V(1, 0, 0), tilt))
                shape = self._oneEdgeRims(block.toNurbs().cut(Part.makeCylinder(3, 40, V(0, 0, -5))))
                (rim,) = self._rims(shape, [(0, 0)], 3)
                self.assertEqual(len(rim), 1)
                edge = shape.Edges[int(rim[0][4:]) - 1]
                top = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"
                       and any(e.isSame(edge) for e in f.Edges)][0].Surface
                base, chamfer = self._varyingChamfer(shape, 0, rim, 0.5)
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                self.assertGreater(abs(chamfer.Shape.Volume - shape.makeChamfer(0.5, [edge]).Volume), 1e-3)
                dWall, dFace, spread = self._twoOffsets(top, chamfer.Shape, V(0, 0, 0), 3, z=5)
                d = 0.5 * math.tan(math.radians(90 - tilt) / 2)
                self.assertLess(spread, 1e-6)
                self.assertAlmostEqual(dWall, d, delta=1e-6)
                self.assertAlmostEqual(dFace, d, delta=1e-6)
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)

    @staticmethod
    def _rb235Dome():
        """RB235's dome (notes/chamfer-rim-freeform-1216.md 13): a profile through (0, 20), (8, 18.5),
        (15, 13), (20, 6), (22, 0) revolved about z, the natural C2 cubic at centripetal parameters
        on [0, 1] with start derivative (1, 0), as Onshape's fit spline there"""
        V = FreeCAD.Vector
        P = [(0.0, 20.0), (8.0, 18.5), (15.0, 13.0), (20.0, 6.0), (22.0, 0.0)]
        t = [0.0]
        for a, b in zip(P, P[1:]):
            t.append(t[-1] + math.sqrt(math.hypot(b[0] - a[0], b[1] - a[1])))
        t = [x / t[-1] for x in t]
        n = len(t) - 1
        h = [t[i + 1] - t[i] for i in range(n)]
        start = (1.0, 0.0)

        def solve(A, B):
            M = [row[:] + [b] for row, b in zip(A, B)]
            for i in range(len(M)):
                p = max(range(i, len(M)), key=lambda r: abs(M[r][i]))
                M[i], M[p] = M[p], M[i]
                for r in range(len(M)):
                    if r != i:
                        f = M[r][i] / M[i][i]
                        M[r] = [x - f * y for x, y in zip(M[r], M[i])]
            return [M[i][-1] / M[i][i] for i in range(len(M))]

        moments = []
        for c in range(2):
            A = [[0.0] * (n + 1) for _ in range(n + 1)]
            B = [0.0] * (n + 1)
            A[0][0], A[0][1] = 2 * h[0], h[0]
            B[0] = 6 * ((P[1][c] - P[0][c]) / h[0] - start[c])
            for i in range(1, n):
                A[i][i - 1], A[i][i], A[i][i + 1] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
                B[i] = 6 * ((P[i + 1][c] - P[i][c]) / h[i] - (P[i][c] - P[i - 1][c]) / h[i - 1])
            A[n][n] = 1.0
            moments.append(solve(A, B))
        poles = []
        for i in range(n):
            d0 = [(P[i + 1][c] - P[i][c]) / h[i] - h[i] * (2 * moments[c][i] + moments[c][i + 1]) / 6
                  for c in range(2)]
            d1 = [(P[i + 1][c] - P[i][c]) / h[i] + h[i] * (moments[c][i] + 2 * moments[c][i + 1]) / 6
                  for c in range(2)]
            q = [P[i], [P[i][c] + d0[c] * h[i] / 3 for c in range(2)],
                 [P[i + 1][c] - d1[c] * h[i] / 3 for c in range(2)], P[i + 1]]
            poles += q if i == 0 else q[1:]
        profile = Part.BSplineCurve()
        profile.buildFromPolesMultsKnots([V(x, 0, z) for x, z in poles], [4] + [3] * (n - 1) + [4],
                                         t, False, 3)
        for k in range(n - 1, 0, -1):
            profile.removeKnot(k + 1, 1, 1e-9)
        wire = Part.Wire([profile.toShape(), Part.makeLine(V(22, 0, 0), V(0, 0, 0)),
                          Part.makeLine(V(0, 0, 0), V(0, 0, 20))])
        revolved = Part.Face(wire).revolve(V(0, 0, 0), V(0, 0, 1), 360)
        return revolved if revolved.ShapeType == "Solid" else Part.Solid(Part.Shell(revolved.Faces))

    def testChamferRimInAFreeFormFaceRB235Dome(self):
        # RB235 (section 13): a hole r 4 at (11, 0) in Onshape's dome, Narrowest angle (th 0, over
        # (15, 0)). At w 1 Onshape's legs are 1.000008 / 1.000013 there and 0.274817 / 0.272995 at
        # th 180; the two offsets solve to dWall 0.357875, dFace 0.361005 (one ball of
        # w tan(a / 2) gives legs 1.00379 / 1.00492 at th 0). There the rails between the 128
        # stations miss the face's normal by 1.3e-5 rad (the check's 1e-5): refused, and the
        # feature fails saying why, never OCCT's legs all round (P2; c879's ruling; the stations'
        # debt). At w 0.75 it builds: both legs w at th 0, the offsets constant, dFace > dWall
        V = FreeCAD.Vector
        # Turned so that the revolution's seam runs clear of the hole (the dome is the same)
        dome = self._rb235Dome().rotated(V(0, 0, 0), V(0, 0, 1), 90)
        self.assertAlmostEqual(dome.Volume, 18123.5578, delta=1e-3)
        shape = self._oneEdgeRims(dome.cut(Part.makeCylinder(4, 40, V(11, 0, -10))).Solids[0])
        top = [f for f in shape.Faces if "Revolution" in f.Surface.TypeId][0].Surface
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if not e.Degenerated
               and all(abs(math.hypot(p.x - 11, p.y) - 4) < 1e-5 and p.z > 5 for p in e.discretize(8))]
        self.assertEqual(len(rim), 1)
        edge = shape.Edges[int(rim[0][4:]) - 1]
        base, chamfer = self._varyingChamfer(shape, 0, rim, 1.0)
        self.assertFalse(chamfer.isValid())
        self.assertIn("off its ball", chamfer.getStatusString())
        for name in ("Chamfer", "Body", "Base"):
            self.Doc.removeObject(name)
        w = 0.75
        base, chamfer = self._varyingChamfer(shape, 0, rim, w)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertGreater(abs(chamfer.Shape.Volume - shape.makeChamfer(w, [edge]).Volume), 1e-3)
        dWall, dFace, spread = self._twoOffsets(top, chamfer.Shape, V(11, 0, 0), 4, z=1)
        self.assertLess(spread, 1e-6)
        self.assertGreater(dFace - dWall, 1e-3)
        legs = self._legsAt(chamfer.Shape, V(11, 0, 0), 4, edge, self._rimPoint(edge, 15, 0), z=1)
        self.assertAlmostEqual(legs[0], w, delta=1e-6, msg=legs)
        self.assertAlmostEqual(legs[1], w, delta=1e-6, msg=legs)

    def testChamferRimInAFreeFormFaceRefusals(self):
        # Refused, never built another way (RB223: Onshape refuses a ball the face can't take):
        # a rim over a crest sharper than the ball, and a boss's foot (a concave rim, not measured
        # against Onshape). Widest angle says why
        V = FreeCAD.Vector
        top = Part.BSplineCurve()
        # A crest along y at x = 0, from x = 20 to -20 (closing each section's wire); by poles,
        # so that it has no overshoot
        top.buildFromPoles([V(20, 0, 8), V(4, 0, 8), V(1.5, 0, 8), V(0, 0, 10.5),
                            V(-1.5, 0, 8), V(-4, 0, 8), V(-20, 0, 8)])

        def section(y):
            curve = top.copy()
            curve.translate(V(0, y, 0))
            return Part.Wire([Part.makeLine(V(-20, y, 0), V(20, y, 0)),
                              Part.makeLine(V(20, y, 0), V(20, y, 8)), curve.toShape(),
                              Part.makeLine(V(-20, y, 8), V(-20, y, 0))])

        crest = Part.makeLoft([section(-15), section(15)], True, False)
        crest = self._oneEdgeRims(crest.cut(Part.makeCylinder(4, 40, V(-4, 0, -5))).Solids[0])
        (rim,) = self._rims(crest, [(-4, 0)], 4)
        boss = self._oneEdgeRims(
            self._loftTopBlock().fuse(Part.makeCylinder(3, 40, V(0, 0, -5))).fuse(
                Part.makeCylinder(2, 20, V(9, 4, 5))).Solids[0])
        (foot,) = [["Edge%d" % (i + 1) for i, e in enumerate(boss.Edges)
                    if all(abs(math.hypot(p.x - 9, p.y - 4) - 2) < 1e-5 and 5 < p.z < 20
                           for p in e.discretize(8))]]
        for name, shape, edges, size in (("crest", crest, rim, 2.0), ("boss", boss, foot, 0.5)):
            with self.subTest(name):
                self.assertEqual(len(edges), 1)
                self.assertTrue(shape.Edges[int(edges[0][4:]) - 1].isClosed())
                base, chamfer = self._varyingChamfer(shape, 1, edges, size)
                self.assertFalse(chamfer.isValid())
                for n in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(n)

    # ops#1216 PR 3 (notes/chamfer-rim-freeform-1216.md 10): a rim in pieces, edges between the
    # same two faces that close it, is chamfered by one ball rolled round it, sized at the first
    # picked piece's reference, with one face per piece (Onshape's RB226)

    @staticmethod
    def _splitRim(shape, edge, fractions):
        """The shape with the rim edge also split at the fractions of its parameter range (its own
        vertex stays a joint)"""
        first, last = edge.FirstParameter, edge.LastParameter
        vertices = [Part.Vertex(edge.valueAt(first + (last - first) * t)) for t in fractions]
        pieces, _ = shape.generalFuse(vertices)
        return pieces.Solids[0]

    @staticmethod
    def _middle(edge):
        return edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)

    @staticmethod
    def _chamferFacesOf(chamfer, base):
        """The chamfer's own faces: those whose element name is generated from an edge of the
        base, each with that edge's name"""
        edges = {base.Shape.getElementMappedName("Edge%d" % (i + 1)): "Edge%d" % (i + 1)
                 for i in range(len(base.Shape.Edges))}
        result = []
        for i in range(len(chamfer.Shape.Faces)):
            index = "Face%d" % (i + 1)
            history = chamfer.Shape.getElementHistory(chamfer.Shape.getElementMappedName(index))
            if history and history[1] in edges:
                result.append((index, edges[history[1]]))
        return result

    def testChamferRimInPiecesConstantAngleKeepsOcct(self):
        # Review r1 T1: the rim of a hole coaxial with a revolved spline dome (a constant angle,
        # testChamferGuardConstantAngleOnFreeFormFaces' dome) split at 1 % of it, the short piece
        # picked first. Before PR 3 its pieces were open edges and OCCT's chamfer stood at every
        # WidthAt (legs w on both faces all round, Onshape's at a constant angle); it must not fail
        # now, and stays OCCT's. The one-edge rim's ball differs by its d rule's leg on a curved
        # face (notes/chamfer-rim-freeform-1216.md 13)
        V = FreeCAD.Vector
        profile = Part.BSplineCurve()
        profile.interpolate([V(0, 0, 12), V(5, 0, 11.5), V(10, 0, 9.5), V(15, 0, 6)])
        half = Part.Face(Part.Wire([Part.makeLine(V(0, 0, 0), V(15, 0, 0)),
                                    Part.makeLine(V(15, 0, 0), V(15, 0, 6)), profile.toShape(),
                                    Part.makeLine(V(0, 0, 12), V(0, 0, 0))]))
        dome = Part.Solid(half.revolve(V(0, 0, 0), V(0, 0, 1), 360).Shells[0])
        dome = dome.cut(Part.makeCylinder(3, 40, V(0, 0, -5))).Solids[0]

        def rim(shape):
            return sorted(("Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                           if all(abs(math.hypot(p.x, p.y) - 3) < 1e-5 and p.z > 5
                                  for p in e.discretize(8))),
                          key=lambda name: shape.Edges[int(name[4:]) - 1].Length)

        whole = rim(dome)
        self.assertEqual(len(whole), 1)
        split = self._splitRim(dome, dome.Edges[int(whole[0][4:]) - 1], (0.01,))
        pieces = rim(split)
        self.assertEqual(len(pieces), 2)
        occt = split.makeChamfer(0.5, [split.Edges[int(name[4:]) - 1] for name in pieces])
        self.assertTrue(occt.isValid())
        points = [self._middle(split.Edges[int(pieces[0][4:]) - 1])] * 2
        for result in self._guardChamfer(split, pieces, (0, 1, 2), points=points):
            self.assertTrue(result[0], result[2])
            self.assertAlmostEqual(result[1], occt.Volume - split.Volume, delta=1e-6)

    def testChamferRimInPiecesFollowsTheFirstEdge(self):
        # RB226: the loft's rim, which the cut leaves in two edges, chamfered At a reference point
        # with each piece's own middle: two offsets with both legs w at the first picked piece's
        # point (PR 2's leg rule), so the selection order moves them; two faces of one ball, each named from its own edge; the same
        # volume as the rim merged into one edge with the same point. Narrowest angle does not
        # depend on the order
        V = FreeCAD.Vector
        shape = self._loftTopBlock()
        (rim,) = self._rims(shape, [(0, 0)], 3)
        self.assertEqual(len(rim), 2)
        edges = [shape.Edges[int(name[4:]) - 1] for name in rim]
        self.assertFalse(any(e.isClosed() for e in edges))
        middles = [self._middle(e) for e in edges]
        top = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"][0].Surface
        whole = self._oneEdgeRims(shape)
        (wholeRim,) = self._rims(whole, [(0, 0)], 3)
        self.assertEqual(len(wholeRim), 1)
        wholeEdge = whole.Edges[int(wholeRim[0][4:]) - 1]
        w = 0.5
        balls = []
        for order in ((0, 1), (1, 0)):
            names = [rim[i] for i in order]
            base, chamfer = self._varyingChamfer(shape, 2, names, w)
            chamfer.WidthPoints = [middles[i] for i in order]
            self.Doc.recompute()
            self.assertTrue(chamfer.isValid(), (order, chamfer.getStatusString()))
            self.assertEqual(len(chamfer.Shape.Faces), len(shape.Faces) + 2)
            # PR 2's leg rule: two constant offsets, both legs w at the first piece's point
            dWall, dFace, spread = self._twoOffsets(top, chamfer.Shape, V(0, 0, 0), 3, z=5)
            self.assertLess(spread, 1e-6, order)
            legs = self._legsAt(chamfer.Shape, V(0, 0, 0), 3, wholeEdge, middles[order[0]], z=5)
            self.assertAlmostEqual(legs[0], w, delta=1e-5, msg=(order, legs))
            self.assertAlmostEqual(legs[1], w, delta=1e-5, msg=(order, legs))
            balls.append(dWall)
            change = chamfer.Shape.Volume - base.Shape.Volume
            # Each chamfer face named from its own piece
            own = self._chamferFacesOf(chamfer, base)
            self.assertEqual(sorted(name for _, name in own), sorted(rim), own)
            for index, name in own:
                face = chamfer.Shape.getElement(index)
                near = min(range(2), key=lambda k: face.distToShape(Part.Vertex(middles[k]))[0])
                self.assertEqual(name, rim[near], (order, index))
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
            # The rim as one edge, with the first piece's point
            base, chamfer = self._varyingChamfer(whole, 2, wholeRim, w)
            chamfer.WidthPoints = [middles[order[0]]]
            self.Doc.recompute()
            self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
            self.assertEqual(len(chamfer.Shape.Faces), len(whole.Faces) + 1)
            expected = chamfer.Shape.Volume - base.Shape.Volume
            self.assertLess(abs(change - expected), 1e-5 * abs(expected), (order, change, expected))
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
        self.assertGreater(abs(balls[0] - balls[1]), 1e-3, balls)
        narrowest = []
        narrowestBalls = []
        for order in ((0, 1), (1, 0)):
            base, chamfer = self._varyingChamfer(shape, 0, [rim[i] for i in order], w)
            self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
            self.assertEqual(len(chamfer.Shape.Faces), len(shape.Faces) + 2)
            narrowest.append(chamfer.Shape.Volume - base.Shape.Volume)
            dWall, dFace, spread = self._twoOffsets(top, chamfer.Shape, V(0, 0, 0), 3, z=5)
            self.assertLess(spread, 1e-6, order)
            narrowestBalls.append((dWall, dFace))
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
        for k in (0, 1):
            self.assertAlmostEqual(narrowestBalls[0][k], narrowestBalls[1][k], delta=1e-7)
        self._assertVolume(narrowest[1], narrowest[0])

    def testChamferRimInPiecesMatchesTheWholeRim(self):
        # RB226's 0.25 / 0.75 row: a rim split into pieces whose first picked piece's point is the
        # whole rim's point builds the whole rim's ball (the volume within the Booleans' noise),
        # with one face per piece. Two pieces and four
        V = FreeCAD.Vector
        whole = self._oneEdgeRims(self._loftTopBlock())
        (wholeRim,) = self._rims(whole, [(0, 0)], 3)
        edge = whole.Edges[int(wholeRim[0][4:]) - 1]
        point = self._middle(edge)
        w = 0.5
        base, chamfer = self._varyingChamfer(whole, 2, wholeRim, w)
        chamfer.WidthPoints = [point]
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        expected = chamfer.Shape.Volume - base.Shape.Volume
        for name in ("Chamfer", "Body", "Base"):
            self.Doc.removeObject(name)
        for fractions in ((0.6,), (0.2, 0.45, 0.8)):
            with self.subTest(fractions):
                shape = self._splitRim(whole, edge, fractions)
                (rim,) = self._rims(shape, [(0, 0)], 3)
                self.assertEqual(len(rim), len(fractions) + 1)
                pieces = [shape.Edges[int(name[4:]) - 1] for name in rim]
                lead = min(range(len(rim)), key=lambda k: pieces[k].distToShape(Part.Vertex(point))[0])
                names = [rim[lead]] + [n for k, n in enumerate(rim) if k != lead]
                base, chamfer = self._varyingChamfer(shape, 2, names, w)
                chamfer.WidthPoints = [point] + [self._middle(pieces[k])
                                                 for k in range(len(rim)) if k != lead]
                self.Doc.recompute()
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                self.assertEqual(len(chamfer.Shape.Faces), len(shape.Faces) + len(rim))
                change = chamfer.Shape.Volume - base.Shape.Volume
                self.assertLess(abs(change - expected), 1e-5 * abs(expected), (change, expected))
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)

    def testChamferRimInPiecesOnATiltedPlane(self):
        # 2 b's ellipse stored as arcs: a hole's rim in a plane tilted 15 deg, split into three
        # ellipse arcs, builds the one-edge rim's ball (ellipseTool), one face per arc, at
        # Narrowest and Widest angle: the same d all round, and each ring removed (measured on its
        # own: the bodies' difference is off by 1e-8 of the body, 2e-4 of the chamfer) against the
        # closed form pi d^2 (R + d / 3) (1 + sin^2 t / 2) / cos t, d = w tan(a / 2) at the
        # reference angle a (notes/chamfer-varying-angle-942.md section 2; exact: a flux integral
        # over the swept triangle agrees to 1e-14). The one-edge ring to 1e-6 (it reads within
        # 3e-8 with ops#1265's readout). The three-arc ring's B-rep is not that exact: splitRim
        # splits ellipseTool's tool by half-planes, and its chamfer faces' rail pcurves come out up
        # to 1.33e-5 mm off their 3D edges (edge tolerance 1.6e-5; 1e-7 on the one-edge ring), so
        # its faces integrate 1.27e-5 (Narrowest) and 8.2e-6 (Widest) of the volume high, which the
        # readout reads right (OCCT's integration at 1e-10 agrees). Its bound is its own edges'
        # tolerance times the chamfer faces' area, the most a boundary that far off can move the
        # volume: ~1.1e-4 of it at Narrowest. The construction's debt is ops#1298
        V = FreeCAD.Vector
        block = Part.makeBox(40, 40, 10, V(-20, -20, 0))
        block = block.cut(Part.makeBox(80, 80, 40, V(-40, -40, 8)).rotated(V(0, 0, 8), V(1, 0, 0), 15))
        top = [f for f in block.Faces if 0.5 < abs(f.Surface.Axis.z) < 0.999][0].Surface
        whole = block.cut(Part.makeCylinder(3, 40, V(0, 0, -5))).Solids[0]
        (wholeRim,) = self._rims(whole, [(0, 0)], 3)
        self.assertEqual(len(wholeRim), 1)
        edge = whole.Edges[int(wholeRim[0][4:]) - 1]
        self.assertEqual(edge.Curve.TypeId, "Part::GeomEllipse")
        shape = self._splitRim(whole, edge, (0.3, 0.8))
        (rim,) = self._rims(shape, [(0, 0)], 3)
        self.assertEqual(len(rim), 3)
        self.assertTrue(all(shape.Edges[int(n[4:]) - 1].Curve.TypeId == "Part::GeomEllipse"
                            for n in rim))
        t = math.radians(15)
        for widthAt in (0, 1):
            a = pi / 2 - t if widthAt == 0 else pi / 2 + t
            d = 0.5 * math.tan(a / 2)
            exact = pi * d * d * (3 + d / 3) * (1 + math.sin(t) ** 2 / 2) / math.cos(t)
            balls = []
            for subject, edges, extra in ((whole, wholeRim, 1), (shape, rim, 3)):
                base, chamfer = self._varyingChamfer(subject, widthAt, edges, 0.5)
                self.assertTrue(chamfer.isValid(), (widthAt, chamfer.getStatusString()))
                self.assertEqual(len(chamfer.Shape.Faces), len(subject.Faces) + extra)
                self.assertLess(chamfer.Shape.cut(base.Shape).Volume, 1e-9)
                ring = base.Shape.cut(chamfer.Shape)
                change = ring.Volume
                if extra == 1:
                    allowed = 1e-6 * exact
                else:
                    faces = [f for f in ring.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
                    self.assertEqual(len(faces), 3)
                    tolerance = max(e.Tolerance for f in faces for e in f.Edges)
                    allowed = tolerance * sum(f.Area for f in faces)
                    self.assertLess(allowed, 2e-4 * exact, (widthAt, tolerance))
                self.assertLess(abs(change - exact), allowed, (widthAt, extra, change, exact))
                radii = self._wallBall(top, chamfer.Shape, 3)
                self.assertGreaterEqual(len(radii), 24 * extra)
                self.assertLess(max(radii) - min(radii), 1e-7, widthAt)
                self.assertAlmostEqual(sum(radii) / len(radii), d, delta=1e-8)
                balls.append(sum(radii) / len(radii))
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)
            self.assertAlmostEqual(balls[1], balls[0], delta=1e-8)

    def testChamferRimInPiecesBesideOthers(self):
        # Section 11's rows on the tilted plane: a rim in pieces and a lone closed rim in one
        # feature both get the ball at Narrowest angle (OCCT's width on both before: no rim in
        # pieces was a varying edge); and a boss's concave foot in two arcs, a fused ball, builds
        # the one-edge foot's. Each against its rims chamfered as one edge each: the volume
        # removed or added, one face per piece
        V = FreeCAD.Vector
        block = Part.makeBox(40, 40, 10, V(-20, -20, 0))
        block = block.cut(Part.makeBox(80, 80, 40, V(-40, -40, 8)).rotated(V(0, 0, 8), V(1, 0, 0), 15))

        def onCircle(e, x, y, r):
            # on the tilted plane: the boss's top circle is not
            return e.Curve.TypeId != "Part::GeomCircle" and all(
                abs(math.hypot(p.x - x, p.y - y) - r) < 1e-5 and 5 < p.z < 15
                for p in e.discretize(8))

        def chamfered(subject, edges, widthAt):
            base, chamfer = self._varyingChamfer(subject, widthAt, edges, 0.5)
            self.assertTrue(chamfer.isValid(), (edges, chamfer.getStatusString()))
            result = (len(chamfer.Shape.Faces) - len(subject.Faces),
                      base.Shape.cut(chamfer.Shape).Volume, chamfer.Shape.cut(base.Shape).Volume)
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)
            return result

        holes = block.cut(Part.makeCylinder(3, 40, V(-8, 0, -5))).cut(
            Part.makeCylinder(3, 40, V(8, 0, -5))).Solids[0]
        # The boss stands wholly on the tilted plane (the flat top begins at y = 7.46) and starts
        # inside the block, so that its foot is one closed ellipse and its bottom no face of its own
        boss = block.fuse(Part.makeCylinder(2, 15, V(0, 0, 5))).Solids[0]
        for name, whole, circles, widthAt in (("two holes", holes, [(-8, 0, 3), (8, 0, 3)], 0),
                                              ("boss", boss, [(0, 0, 2)], 1)):
            with self.subTest(name):
                rims = [["Edge%d" % (i + 1) for i, e in enumerate(whole.Edges) if onCircle(e, *c)]
                        for c in circles]
                self.assertEqual([len(r) for r in rims], [1] * len(circles))
                alone = [chamfered(whole, r, widthAt) for r in rims]
                self.assertEqual([faces for faces, _, _ in alone], [1] * len(circles))
                edge = whole.Edges[int(rims[0][0][4:]) - 1]
                shape = self._splitRim(whole, edge, (0.5,))
                x, y, r = circles[0]
                pieces = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges) if onCircle(e, x, y, r)]
                self.assertEqual(len(pieces), 2)
                others = [["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges) if onCircle(e, *c)]
                          for c in circles[1:]]
                faces, removed, added = chamfered(shape, pieces + sum(others, []), widthAt)
                self.assertEqual(faces, len(circles) + 1)
                self._assertVolume(removed + added, sum(a[1] + a[2] for a in alone))
                self.assertLess(min(removed, added), 1e-9)
                self.assertEqual(removed > added, name == "two holes")

    def testChamferRimInPiecesWithAnOpenEdgeFails(self):
        # PR 2's review r4 R1, for a rim in pieces (c879's ruling): the loft-top block's rim, which
        # the cut leaves in two edges, picked with one of the block's corners is not the
        # construction's (an open edge), so OCCT's width on both faces all round came back at
        # Narrowest angle with no error. It fails now at every WidthAt, saying why
        shape = self._loftTopBlock()
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if all(abs(math.hypot(p.x, p.y) - 3) < 1e-5 and p.z > 5 for p in e.discretize(8))]
        self.assertEqual(len(rim), 2)
        corner = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
                  if e.Curve.TypeId == "Part::GeomLine"
                  and abs(abs(e.tangentAt(e.FirstParameter).z) - 1) < 1e-9
                  and len(shape.ancestorsOfType(e, Part.Face)) == 2]
        self.assertTrue(corner)
        for widthAt in (0, 1):
            base, chamfer = self._varyingChamfer(shape, widthAt, rim + corner[:1], 0.5)
            self.assertFalse(chamfer.isValid(), widthAt)
            self.assertIn("rim in pieces", chamfer.getStatusString(), widthAt)
            for name in ("Chamfer", "Body", "Base"):
                self.Doc.removeObject(name)

    def testChamferRimInPiecesRunsOffTheLedge(self):
        # Section 11's clipped row: T3's boss foot (testChamferVaryingAngleRunsOffTheLedge), whose
        # fill runs off the ledge and is clipped by the plate's wall (clipRunOff on the whole tool,
        # before the split), in two pieces (a joint at the narrow side, x = -R, inside the run-off)
        # and in three. The same solid as the foot chamfered as one edge, one face per piece. The
        # body's measures scatter by 1.5e-5 of the fill here; the symmetric difference is the check
        V = FreeCAD.Vector
        R = self.R942
        plate = Part.makeCylinder(11.6, 60, V(-0.6, 0, -40)).common(self._tiltedPlate(self.T942))
        shape = plate.removeSplitter().fuse(Part.makeCylinder(R, 40, V(0, 0, -20))).removeSplitter()

        def foot(subject):
            return ["Edge%d" % (i + 1) for i, e in enumerate(subject.Edges)
                    if e.Curve.TypeId == "Part::GeomEllipse" and abs(e.Curve.MinorRadius - R) < 1e-6]

        (edge,) = foot(shape)
        base, chamfer = self._varyingChamfer(shape, 0, [edge])
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        whole = chamfer.Shape.copy()
        for name in ("Chamfer", "Body", "Base"):
            self.Doc.removeObject(name)
        for fractions in ((0.5,), (0.3, 0.8)):
            with self.subTest(fractions=fractions):
                split = self._splitRim(shape, shape.Edges[int(edge[4:]) - 1], fractions)
                pieces = foot(split)
                self.assertEqual(len(pieces), len(fractions) + 1)
                base, chamfer = self._varyingChamfer(split, 0, pieces)
                self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
                result = chamfer.Shape
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Faces), len(split.Faces) + len(pieces))
                self.assertLess(split.cut(result).Volume, 1e-6)
                self.assertLess(result.cut(whole).Volume + whole.cut(result).Volume, 1e-6)
                for name in ("Chamfer", "Body", "Base"):
                    self.Doc.removeObject(name)

    def testChamferRimInPiecesRefusedAtNarrowest(self):
        # RB235's dome (a revolved spline through its five points, hole r 4 at (0, 11), d 1): the cut
        # leaves the rim in two edges (split at the hole's seam line). The free-form construction
        # refuses it (its rail's normal is off by 1.2e-5 rad between two of its stations, past
        # 1e-5); a rim in pieces then fails at Narrowest angle too, saying why, never OCCT's width
        # all round (the Mac coordinator's ruling, ops#673 7330738649; Onshape's legs run from
        # 0.27 d to d, RB235)
        V = FreeCAD.Vector
        points = [V(0, 0, 20), V(8, 0, 18.5), V(15, 0, 13), V(20, 0, 6), V(22, 0, 0)]
        lengths = [0.0]
        for a, b in zip(points, points[1:]):
            lengths.append(lengths[-1] + (b - a).Length)
        profile = Part.BSplineCurve()
        profile.interpolate(Points=points, Parameters=[x / lengths[-1] for x in lengths],
                            Tangents=[V(29, 0, 0)] + [V(0, 0, 0)] * 4,
                            TangentFlags=[True] + [False] * 4, Scale=False)
        half = Part.Face(Part.Wire([profile.toShape(), Part.makeLine(V(22, 0, 0), V(0, 0, 0)),
                                    Part.makeLine(V(0, 0, 0), V(0, 0, 20))]))
        dome = half.revolve(V(0, 0, 0), V(0, 0, 1), 360)
        dome = dome if dome.ShapeType == "Solid" else Part.Solid(Part.Shell(dome.Faces))
        shape = dome.cut(Part.makeCylinder(4, 40, V(0, 11, -10))).Solids[0]
        rim = ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges)
               if not e.Degenerated and e.Curve.TypeId != "Part::GeomLine"
               and all(abs(math.hypot(p.x, p.y - 11) - 4) < 1e-5 and p.z > 1 for p in e.discretize(8))]
        self.assertEqual(len(rim), 2)
        (narrowest,) = self._guardChamfer(shape, rim, (0,), 1.0)
        self.assertFalse(narrowest[0])
        self.assertIn("could not be built with its width at the narrowest angle", narrowest[2])

    def testChamferRimInPiecesWithAPieceUnpicked(self):
        # A rim with one of its pieces left out is no rim: OCCT's contour runs on to the unpicked
        # piece. Widest angle fails as before, saying why; Narrowest angle keeps OCCT's chamfer
        shape = self._loftTopBlock()
        (rim,) = self._rims(shape, [(0, 0)], 3)
        self.assertEqual(len(rim), 2)
        narrowest, widest = self._guardChamfer(shape, rim[:1], (0, 1))
        self.assertTrue(narrowest[0], narrowest[2])
        self._assertGuarded(widest, "at the widest angle")

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument("PartDesignTestChamfer")
        # print ("omit closing document for debugging")
