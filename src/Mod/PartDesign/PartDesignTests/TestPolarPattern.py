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
import os
import unittest

import FreeCAD
import Part
import Sketcher
import TestSketcherApp
from PartDesignTests.Scenarios import harness


class TestPolarPattern(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestPolarPattern")

    def testXAxisPolarPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.PolarPattern = self.Doc.addObject("PartDesign::PolarPattern", "PolarPattern")
        self.PolarPattern.Originals = [self.Box]
        self.PolarPattern.Axis = (self.Doc.X_Axis, [""])
        self.PolarPattern.Angle = 360
        self.PolarPattern.Occurrences = 4
        self.PolarPattern.Refine = False
        self.Body.addObject(self.PolarPattern)
        self.Doc.recompute()
        self.checkPattern(self.Box, FreeCAD.Vector(1, 0, 0))

    def testYAxisPolarPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.PolarPattern = self.Doc.addObject("PartDesign::PolarPattern", "PolarPattern")
        self.PolarPattern.Originals = [self.Box]
        self.PolarPattern.Axis = (self.Doc.Y_Axis, [""])
        self.PolarPattern.Angle = 360
        self.PolarPattern.Occurrences = 4
        self.PolarPattern.Refine = False
        self.Body.addObject(self.PolarPattern)
        self.Doc.recompute()
        self.checkPattern(self.Box, FreeCAD.Vector(0, 1, 0))

    def testZAxisPolarPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.PolarPattern = self.Doc.addObject("PartDesign::PolarPattern", "PolarPattern")
        self.PolarPattern.Originals = [self.Box]
        self.PolarPattern.Axis = (self.Doc.Z_Axis, [""])
        self.PolarPattern.Angle = 360
        self.PolarPattern.Occurrences = 4
        self.PolarPattern.Refine = False
        self.Body.addObject(self.PolarPattern)
        self.Doc.recompute()
        self.checkPattern(self.Box, FreeCAD.Vector(0, 0, 1))

    def testNormalSketchAxisPolarPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "SketchPad")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 10
        self.Doc.recompute()
        self.PolarPattern = self.Doc.addObject("PartDesign::PolarPattern", "PolarPattern")
        self.PolarPattern.Originals = [self.Pad]
        self.PolarPattern.Axis = (self.PadSketch, ["N_Axis"])
        self.PolarPattern.Angle = 360
        self.PolarPattern.Occurrences = 4
        self.PolarPattern.Refine = False
        self.Body.addObject(self.PolarPattern)
        self.Doc.recompute()
        self.checkPattern(self.Pad, FreeCAD.Vector(0, 0, 1))

    def testVerticalSketchAxisPolarPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "SketchPad")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 10
        self.Doc.recompute()
        self.PolarPattern = self.Doc.addObject("PartDesign::PolarPattern", "PolarPattern")
        self.PolarPattern.Originals = [self.Pad]
        self.PolarPattern.Axis = (self.PadSketch, ["V_Axis"])
        self.PolarPattern.Angle = 360
        self.PolarPattern.Occurrences = 4
        self.PolarPattern.Refine = False
        self.Body.addObject(self.PolarPattern)
        self.Doc.recompute()
        self.checkPattern(self.Pad, FreeCAD.Vector(0, 1, 0))

    def testHorizontalSketchAxisPolarPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "SketchPad")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 10
        self.Doc.recompute()
        self.PolarPattern = self.Doc.addObject("PartDesign::PolarPattern", "PolarPattern")
        self.PolarPattern.Originals = [self.Pad]
        self.PolarPattern.Axis = (self.PadSketch, ["H_Axis"])
        self.PolarPattern.Angle = 360
        self.PolarPattern.Occurrences = 4
        self.PolarPattern.Refine = False
        self.Body.addObject(self.PolarPattern)
        self.Doc.recompute()
        self.checkPattern(self.Pad, FreeCAD.Vector(1, 0, 0))

    def checkPattern(self, original, axis):
        """The instances on the unrefined result, then the names of the refined one. Angle 360
        and 4 occurrences put the instances 90 degrees apart about the axis through the origin,
        one per quadrant."""
        pattern = self.PolarPattern
        placements = [
            FreeCAD.Placement(FreeCAD.Vector(), FreeCAD.Rotation(axis, 90.0 * k)) for k in range(4)
        ]
        with self.subTest("unrefined"):
            harness.assertEveryElementNamed(pattern.Shape)
            harness.assertInstancesDistinct(pattern.Shape, original.Shape, placements)
        pattern.Refine = True
        self.Doc.recompute()
        self.assertAlmostEqual(pattern.Shape.Volume, 4000)
        harness.assertEveryElementNamed(pattern.Shape)
        harness.assertDistinctNames(pattern.Shape)

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument("PartDesignTestPolarPattern")
        # print ("omit closing document for debugging")


class TestPolarPatternOverlappingCuts(unittest.TestCase):
    """FreeCAD-CH ops#901: a polar pattern of a subtractive loft whose copies overlap their
    neighbours in a small wedge. Each loft ends "Normal to profile", so two neighbours' top faces
    are tangent at the corner and cross at well under a degree; OCCT 8.0.1 finds no curve for that
    crossing, and the one cut over all copies leaves an open shell that checkResult() refuses
    (fork-1.0.2: Invalid, "a shell's faces are not oriented consistently"). Onshape builds such a
    pattern, so the expected result is the plate less the union of the 8 cutouts. All dimensions
    are chosen here (notes/polar-pattern-901.md sections 5 and 9)."""

    plate = 40.0
    copies = 8

    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternOverlappingCuts")
        self.recovery = os.environ.get("FREECAD_CH_CROSSING_RECOVERY")

    def tearDown(self):
        if self.recovery is None:
            os.environ.pop("FREECAD_CH_CROSSING_RECOVERY", None)
        else:
            os.environ["FREECAD_CH_CROSSING_RECOVERY"] = self.recovery
        FreeCAD.closeDocument(self.Doc.Name)

    def newDocument(self):
        FreeCAD.closeDocument(self.Doc.Name)
        self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternOverlappingCuts")

    def rectangle(self, name, placement, x0, x1, y0, y1):
        sketch = self.Doc.addObject("Sketcher::SketchObject", name)
        self.body.addObject(sketch)
        sketch.MapMode = "Deactivated"
        sketch.Placement = placement
        corners = [
            FreeCAD.Vector(x0, y0, 0),
            FreeCAD.Vector(x1, y0, 0),
            FreeCAD.Vector(x1, y1, 0),
            FreeCAD.Vector(x0, y1, 0),
        ]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
        for i in range(4):
            sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
        return sketch

    def makeModel(
        self,
        halfWidth,
        offset=FreeCAD.Vector(),
        outerY=-23.0,
        thickness=10.0,
        bottom=1.0,
        additive=False,
        pattern=True,
    ):
        """Plate 40 x 40 x thickness centred on offset; a loft from a section at outerY (x -6..6,
        z bottom..9) to one inside (x -halfWidth..halfWidth, z bottom..4 at y = -6), its inner
        end normal to the profile; 8 copies about the plate's axis. The 8-gon's half side at the
        inner end is 6 tan(22.5 deg) = 2.485: a wider inner end overlaps its neighbours."""
        self.offset = offset
        self.body = self.Doc.addObject("PartDesign::Body", "Body")
        half = self.plate / 2
        square = self.rectangle(
            "Square", FreeCAD.Placement(offset, FreeCAD.Rotation()), -half, half, -half, half
        )
        self.pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.body.addObject(self.pad)
        self.pad.Profile = square
        self.pad.Length = thickness
        self.pad.Refine = False
        upright = FreeCAD.Rotation(0, 0, 90)
        outer = self.rectangle(
            "Outer",
            FreeCAD.Placement(offset + FreeCAD.Vector(0, outerY, 0), upright),
            -6,
            6,
            bottom,
            9,
        )
        inner = self.rectangle(
            "Inner",
            FreeCAD.Placement(offset + FreeCAD.Vector(0, -6, 0), upright),
            -halfWidth,
            halfWidth,
            bottom,
            4,
        )
        kind = "PartDesign::AdditiveLoft" if additive else "PartDesign::SubtractiveLoft"
        self.loft = self.Doc.addObject(kind, "Loft")
        self.body.addObject(self.loft)
        self.loft.Profile = outer
        self.loft.Sections = [inner]
        self.loft.Ruled = False
        self.loft.EndCondition = "Normal to profile"
        self.loft.Refine = False
        self.Doc.recompute()
        self.assertTrue(self.loft.isValid(), self.loft.getStatusString())
        if not pattern:
            return
        # Set up before it joins the body (added the other way round it stays Touched)
        self.pattern = self.Doc.addObject("PartDesign::PolarPattern", "PolarPattern")
        self.pattern.Originals = [self.loft]
        self.pattern.Axis = (square, ["N_Axis"])
        self.pattern.Angle = 360
        self.pattern.Occurrences = self.copies
        self.pattern.Refine = False
        self.body.addObject(self.pattern)
        self.Doc.recompute()

    def copy(self, k):
        """The loft's tool turned k eighths about the plate's axis"""
        copy = self.loft.AddSubShape.copy()
        # The tool is in the feature's frame
        copy.Placement = self.loft.Placement.multiply(copy.Placement)
        copy.rotate(self.offset, FreeCAD.Vector(0, 0, 1), 360.0 / self.copies * k)
        return copy

    def changedByEachCopy(self, cut=True):
        """The volume each of the 8 tools removes from (or adds to) the plate on its own"""
        plate = self.pad.Shape
        changed = []
        for k in range(self.copies):
            alone = plate.cut(self.copy(k)) if cut else plate.fuse(self.copy(k))
            changed.append(abs(alone.Volume - plate.Volume))
        return changed

    def assertUnionChanged(self, shape, each, overlaps):
        """The shape changed the plate by the union of the tools: the sum of what each changes
        alone where they don't overlap; where they do, less than the sum (each wedge counted
        once) by far less than one tool"""
        changed = abs(shape.Volume - self.pad.Shape.Volume)
        if not overlaps:
            self.assertAlmostEqual(changed / sum(each), 1, places=7)
        else:
            self.assertLess(changed, sum(each))
            self.assertGreater(changed, sum(each) - 0.05 * min(each))

    def assertSoundPattern(self, overlaps):
        """One valid solid centred on the axis (the square plate and the 8 copies share a
        quarter turn) that removed the union of the 8 cutouts"""
        shape = self.pattern.Shape
        self.assertTrue(self.pattern.isValid(), self.pattern.getStatusString())
        self.assertEqual(len(shape.Solids), 1)
        self.assertTrue(shape.isValid())
        centre = shape.Solids[0].CenterOfMass - self.offset
        self.assertAlmostEqual(centre.x / self.plate, 0, places=7)
        self.assertAlmostEqual(centre.y / self.plate, 0, places=7)
        self.assertUnionChanged(shape, self.changedByEachCopy(), overlaps)

    def testOverlappingCopiesAreCut(self):
        # The faces of each result, the same on Windows and macOS (R4). At 2.7 the copies cut one
        # at a time give the same 58 (notes section 9.2); at 2.52 the thin wedges leave 66
        faces = {2.52: 66, 2.6: 58, 2.7: 58, 2.8: 58}
        for halfWidth in (2.52, 2.6, 2.7, 2.8):
            with self.subTest(halfWidth=halfWidth):
                self.newDocument()
                self.makeModel(halfWidth)
                shape = self.pattern.Shape
                # Printed in full so that the platforms' logs can be compared
                print(
                    "ops#901 hw %.2f: %d faces, volume %.17g, area %.17g"
                    % (halfWidth, len(shape.Faces), shape.Volume, shape.Area)
                )
                self.assertSoundPattern(overlaps=True)
                harness.assertEveryElementNamed(shape)
                harness.assertDistinctNames(shape)
                self.assertEqual(len(shape.Faces), faces[halfWidth])

    def testNoSecondCutWhenResultsAreNotChecked(self):
        """With the CheckResults preference off, fork-1.0.2 builds the overlapping pattern as its
        one cut gives it (an open shell, no error). The second cut is made only where the check
        would refuse the result, so that file's result stays the same"""
        params = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        was = params.GetBool("CheckResults", True)
        params.SetBool("CheckResults", False)
        try:
            self.makeModel(2.7)
            self.assertTrue(self.pattern.isValid(), self.pattern.getStatusString())
            self.assertFalse(self.pattern.Shape.isValid())
            self.assertNotEqual(len(self.pattern.Shape.Faces), 58)
        finally:
            params.SetBool("CheckResults", was)

    def testCopiesApartAreCut(self):
        """The control: copies apart from each other (inner half width 2.0) build today"""
        self.makeModel(2.0)
        self.assertSoundPattern(overlaps=False)

    def testFarFromTheOrigin(self):
        """The same pattern 200 m away (OCCT intersects such faces moved near the origin) gives
        the same solid"""
        self.makeModel(2.7)
        volume = self.pattern.Shape.Volume
        area = self.pattern.Shape.Area
        self.newDocument()
        self.makeModel(2.7, offset=FreeCAD.Vector(2.0e5, -1.0e5, 0))
        self.assertSoundPattern(overlaps=True)
        self.assertAlmostEqual(self.pattern.Shape.Volume / volume, 1, places=8)
        self.assertAlmostEqual(self.pattern.Shape.Area / area, 1, places=8)

    def testAFarCopysFacesKeepTheirReferences(self):
        """Datum points on the faces of the far copy (it lies at y > 0), attached while the
        copies are apart (the one cut), stay on those faces once an edit makes the copies
        overlap (the cut made again with the crossings recovered), and after a further edit"""
        self.makeModel(2.0)
        self.assertSoundPattern(overlaps=False)
        points = []
        for index, face in enumerate(self.pattern.Shape.Faces):
            centre = face.CenterOfMass
            if centre.y > 7 and abs(centre.x) < 7:
                point = self.Doc.addObject("PartDesign::Point", "Point")
                self.body.addObject(point)
                point.AttachmentSupport = [(self.pattern, "Face%d" % (index + 1))]
                point.MapMode = "CenterOfMass"
                points.append((point, centre))
        self.assertEqual(len(points), 5)  # the floor, the two sides, the top, the wall's cut
        self.Doc.recompute()
        inner = self.Doc.getObject("Inner")
        for halfWidth in (2.7, 2.75):
            with self.subTest(halfWidth=halfWidth):
                for geometry, end, x, y in ((0, 1, -1, 1), (1, 1, 1, 1), (1, 2, 1, 4), (3, 1, -1, 4)):
                    inner.moveGeometry(
                        geometry, end, FreeCAD.Vector(x * halfWidth, y, 0), False
                    )
                self.Doc.recompute()
                self.assertSoundPattern(overlaps=True)
                for point, centre in points:
                    self.assertTrue(point.isValid(), point.getStatusString())
                    self.assertLess((point.Placement.Base - centre).Length, 1.0, point.Name)
                    if abs(centre.z - 1) < 1e-9:  # the floor stays on z = 1
                        self.assertAlmostEqual(point.Placement.Base.z, 1, places=7)

    def testOverlappingCutWithItsEndOnTheWall(self):
        """ops#904: two overlapping cutouts whose outer end lies on the plate's wall. OCCT's one
        cut removes one cutout's worth (silent); the recovery removes their union"""
        self.makeModel(2.7, outerY=-20.0, pattern=False)
        self.offset = FreeCAD.Vector()
        os.environ["FREECAD_CH_CROSSING_RECOVERY"] = "on"
        result = self.pad.Shape.cut([self.copy(0), self.copy(1)])
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        each = self.changedByEachCopy()[:2]
        self.assertUnionChanged(result, each, overlaps=True)

    def testOverlappingAdditiveCopiesAreFused(self):
        """ops#903: the additive twin on a thin plate. OCCT's one fuse returns an empty shape
        (silent); the recovery fuses the union"""
        self.makeModel(
            2.7, outerY=-18.0, thickness=0.5, bottom=0.25, additive=True, pattern=False
        )
        self.offset = FreeCAD.Vector()
        os.environ["FREECAD_CH_CROSSING_RECOVERY"] = "on"
        result = self.pad.Shape.fuse([self.copy(k) for k in range(self.copies)])
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertUnionChanged(result, self.changedByEachCopy(cut=False), overlaps=True)


class TestPolarPatternColumnUnderElbow(unittest.TestCase):
    """FreeCAD-CH ops#1208 (notes/pattern-column-elbow-1208.md): a polar pattern of a Pad that
    takes a bent tube's cap down to the slab through the tube's elbow (ops#1086's model), on a
    base that carries the same tube at each of the pattern's places. The seed Pad builds by
    ops#1086's fuse in sectors; the pattern's own fuse of the copy failed OCCT's fuse the same way
    (fork 1.0.x: Invalid, "a shell's faces are not oriented consistently"; the horn elbow: "adding
    material made the part smaller"). Onshape builds the pattern (FGF-FF1010 Case #38's class).
    Expected: the pattern adds, at each instance, what the seed added; the copied column is
    material. All geometry is chosen here: a slab 160 x 160 x 6 (top z = 0), tubes of radius 5
    (a straight piece z1..z1 + 3 on the column's axis, an elbow of bend radius Rb turning 45
    degrees, a leg into the slab), turned about the vertical line through (40, -15)"""

    r = 5.0
    top = 3.0
    centre = FreeCAD.Vector(40, -15, 0)

    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternColumnUnderElbow")
        self.switch = os.environ.get("FREECAD_CH_SECTOR_RETRY")
        os.environ.pop("FREECAD_CH_SECTOR_RETRY", None)

    def tearDown(self):
        if self.switch is None:
            os.environ.pop("FREECAD_CH_SECTOR_RETRY", None)
        else:
            os.environ["FREECAD_CH_SECTOR_RETRY"] = self.switch
        FreeCAD.closeDocument(self.Doc.Name)

    def tube(self, rb, z1):
        V = FreeCAD.Vector
        r = self.r
        straight = Part.makeCylinder(r, self.top, V(0, 0, z1), V(0, 0, 1))
        c = V(0, -rb, z1)
        disc = Part.Face(Part.Wire(Part.makeCircle(r, V(0, 0, z1), V(0, 0, 1))))
        elbow = disc.revolve(c, V(1, 0, 0), -45)
        s45 = math.sqrt(0.5)
        leg = Part.makeCylinder(r, 60, c + V(0, rb * s45, -rb * s45), V(0, -s45, -s45))
        tube = straight.fuse([elbow, leg]).removeSplitter()
        return tube.common(Part.makeBox(400, 400, 100, V(-200, -200, -6)))

    def model(self, rb, z1, turns, length, tubes=None, reapply=True, occurrences=None):
        """The base (a tube at each of \\a turns, or at \\a tubes where given; none = a plain
        slab), the seed Pad of the column at (0, 0) reversed by \\a length from z1 + 3, and a
        polar pattern of it at \\a turns"""
        V = FreeCAD.Vector
        slab = Part.makeBox(160, 160, 6, V(-40, -95, -6))
        tube = self.tube(rb, z1)
        parts = []
        for turn in turns if tubes is None else tubes:
            copy = tube.copy()
            copy.rotate(self.centre, V(0, 0, 1), turn)
            parts.append(copy)
        # none: a plain slab, the columns standing on it
        self.base = slab.fuse(parts).removeSplitter() if parts else slab
        feature = self.Doc.addObject("Part::Feature", "Base")
        feature.Shape = self.base
        self.body = self.Doc.addObject("PartDesign::Body", "Body")
        self.body.BaseFeature = feature
        self.Doc.recompute()
        bf = self.body.Group[0]
        cap = None if parts else "Face0"
        for i, face in enumerate(self.base.Faces):
            if face.Surface.__class__.__name__ != "Plane":
                continue
            if face.CenterOfMass.distanceToPoint(V(0, 0, z1 + self.top)) < 1e-6:
                cap = "Face%d" % (i + 1)
        self.assertIsNotNone(cap)
        pad = self.body.newObject("PartDesign::Pad", "Column")
        if parts:
            pad.Profile = (bf, [cap])
        else:
            sketch = self.body.newObject("Sketcher::SketchObject", "Disc")
            sketch.Placement = FreeCAD.Placement(V(0, 0, z1 + self.top), FreeCAD.Rotation())
            sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), self.r))
            pad.Profile = sketch
        pad.Type = "Length"
        pad.Length = length
        pad.Reversed = True
        self.Doc.recompute()
        self.pad = pad
        self.height = length
        self.z1 = z1
        axis = self.body.newObject("PartDesign::Line", "PatternAxis")
        axis.Placement = FreeCAD.Placement(self.centre, FreeCAD.Rotation())
        self.Doc.recompute()
        pattern = self.body.newObject("PartDesign::PolarPattern", "Pattern")
        pattern.Axis = (axis, [""])
        pattern.Mode = "Spacing"
        pattern.Offset = turns[1]
        pattern.Occurrences = occurrences or len(turns)
        pattern.Refine = True
        pattern.Reapply = reapply
        pattern.Originals = [pad]
        self.body.Tip = pattern
        self.Doc.recompute()
        self.turns = turns
        return pattern

    def columnAxis(self, turn):
        """The copied column's axis point at the floor"""
        return self.centre + FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), turn).multVec(
            FreeCAD.Vector(0, 0, 0) - self.centre
        )

    def assertColumnsMade(self, pattern, loudAllowed=False):
        """\\a pattern is Valid, one valid solid, adding at each instance what the seed Pad added,
        each copied column material inside (axis and 24 angles at 0.5 and 0.9 R, 16 heights); or,
        where \\a loudAllowed, Invalid with a message. Never Valid with another body"""
        self.assertTrue(self.pad.isValid(), self.pad.getStatusString())
        if loudAllowed and not pattern.isValid():
            self.assertNotEqual(pattern.getStatusString().strip(), "")
            return False
        self.assertTrue(pattern.isValid(), pattern.getStatusString())
        shape = pattern.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertTrue(shape.isValid())
        added = self.pad.Shape.Volume - self.base.Volume
        self.assertGreater(added, 1.0)
        self.assertAlmostEqual(
            shape.Volume - self.pad.Shape.Volume,
            added * (len(self.turns) - 1),
            delta=1e-6 * self.base.Volume,
        )
        V = FreeCAD.Vector
        bottom = self.z1 + self.top - self.height
        for turn in self.turns[1:]:
            foot = self.columnAxis(turn)
            for k in range(16):
                z = bottom + self.height * (k + 0.5) / 16
                points = [V(foot.x, foot.y, z)]
                for rho in (0.5, 0.9):
                    for j in range(24):
                        a = math.radians(7.5 + 15.0 * j)
                        points.append(
                            V(foot.x + rho * self.r * math.cos(a), foot.y + rho * self.r * math.sin(a), z)
                        )
                for p in points:
                    self.assertTrue(shape.isInside(p, 1e-7, False), "turn %s point %s" % (turn, p))
        return True

    # --- must build ---------------------------------------------------------------------------

    def testTorusElbowHalfTurnReapply(self):
        # The rd38 model (RB129's tube, Rb 12), Reapply on: the original re-run at the instance
        self.assertColumnsMade(self.model(12.0, 14.0, [0, 180], 17.0, reapply=True))

    def testTorusElbowHalfTurnCopies(self):
        # The same, Reapply off: the copy path's one fuse of the copies
        self.assertColumnsMade(self.model(12.0, 14.0, [0, 180], 17.0, reapply=False))

    def testTorusElbowQuarterTurn(self):
        for reapply in (True, False):
            with self.subTest(reapply=reapply):
                self.assertColumnsMade(self.model(12.0, 14.0, [0, 90], 17.0, reapply=reapply))
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternColumnUnderElbow")

    def testHornElbowHalfTurn(self):
        # RB144's horn elbow (Rb = r). The copy fuses into the slab's top face the seed's own sectors
        # changed, and no rung was found to build it (n = 2, 3, 4, 6, 8 at several phi; fx1208,
        # 11-30): it stays loud, Invalid with today's message; it must never be Valid with
        # another body
        for reapply in (True, False):
            with self.subTest(reapply=reapply):
                self.assertColumnsMade(
                    self.model(5.0, 9.0, [0, 180], 12.0, reapply=reapply), loudAllowed=True
                )
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternColumnUnderElbow")

    def testThreeInstances(self):
        # Three tubes, a third of a turn apart: two copies, each under an elbow
        for reapply in (True, False):
            with self.subTest(reapply=reapply):
                self.assertColumnsMade(
                    self.model(12.0, 14.0, [0, 120, 240], 17.0, reapply=reapply)
                )
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternColumnUnderElbow")

    def testHornColumnIntoTheSlab(self):
        # ops#1101's class at a copy: Length 15 ends inside the slab (the seed's one fuse adds
        # nothing, ops#1086 note C4). The copy adds the seed's volume, or the pattern is loud
        for reapply in (True, False):
            with self.subTest(reapply=reapply):
                self.assertColumnsMade(
                    self.model(5.0, 9.0, [0, 180], 15.0, reapply=reapply), loudAllowed=True
                )
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternColumnUnderElbow")

    # --- must stay loud, must not fire ---------------------------------------------------------

    def testSwitchOffAndRefuseStayLoud(self):
        # The retry off, or run with nothing accepted: the pattern is refused as before, with
        # checkResult's message (the seed Pad too, so the pattern's base is its one fuse's)
        messages = {}
        for value in ("off", "refuse"):
            for reapply in (True, False):
                os.environ["FREECAD_CH_SECTOR_RETRY"] = value
                pattern = self.model(12.0, 14.0, [0, 180], 17.0, reapply=reapply)
                self.assertFalse(pattern.isValid(), (value, reapply))
                messages[(value, reapply)] = pattern.getStatusString()
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternColumnUnderElbow")
        for reapply in (True, False):
            self.assertNotEqual(messages[("off", reapply)].strip(), "")
            self.assertEqual(messages[("off", reapply)], messages[("refuse", reapply)])

    def testPlainBossesUnchanged(self):
        # No elbow: a column pattern standing on a plain slab builds the same body
        # with the retry on and off (the retry never fires where the one fuse is right)
        volumes = {}
        for value in (None, "off"):
            for reapply in (True, False):
                if value:
                    os.environ["FREECAD_CH_SECTOR_RETRY"] = value
                else:
                    os.environ.pop("FREECAD_CH_SECTOR_RETRY", None)
                pattern = self.model(12.0, 14.0, [0, 180], 17.0, tubes=[], reapply=reapply)
                self.assertTrue(pattern.isValid(), pattern.getStatusString())
                volumes[(value, reapply)] = (
                    pattern.Shape.Volume,
                    len(pattern.Shape.Faces),
                    len(pattern.Shape.Edges),
                )
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternColumnUnderElbow")
        for reapply in (True, False):
            self.assertEqual(volumes[(None, reapply)][1:], volumes[("off", reapply)][1:])
            self.assertAlmostEqual(
                volumes[(None, reapply)][0], volumes[("off", reapply)][0], places=9
            )


class TestPolarPatternReapplyDressUpChain(unittest.TestCase):
    """FreeCAD-CH ops#1306: a dress-up among the originals of a pattern with Reapply on, on an
    edge that refine merged on the seed (two pads side by side, Refine on) while the instance,
    fused unrefined, holds it as a chain of edges. The instance is refined first, as the seed's
    base was: Onshape builds every copy, and so does the pattern. An edge the instance still holds
    in pieces fails loudly (matching it as a chain was silently wrong twice: reviews pri1306-r1
    and r2)."""

    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestPolarPatternReapplyDressUpChain")
        self.body = self.Doc.addObject("PartDesign::Body", "Body")

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    def pad(self, name, geometry, length):
        """A pad of \a geometry (closed, in the XY plane) by \a length up, Refine on"""
        sketch = self.body.newObject("Sketcher::SketchObject", name + "Sketch")
        sketch.AttachmentSupport = (self.body.Origin.OriginFeatures[3], [""])
        sketch.MapMode = "FlatFace"
        for geo in geometry:
            sketch.addGeometry(geo)
        pad = self.body.newObject("PartDesign::Pad", name)
        pad.Profile = sketch
        pad.Length = length
        pad.Refine = True
        return pad

    def rect(self, x0, y0, x1, y1):
        V = FreeCAD.Vector
        points = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
        return [Part.LineSegment(points[i], points[(i + 1) % 4]) for i in range(4)]

    def edgesAt(self, shape, test):
        return [
            "Edge%d" % i
            for i, edge in enumerate(shape.Edges, 1)
            if all(test(vertex.Point) for vertex in edge.Vertexes)
            and test(edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2))
        ]

    def pattern(self, originals):
        pattern = self.body.newObject("PartDesign::PolarPattern", "Pattern")
        pattern.Axis = (self.body.Origin.OriginFeatures[2], [""])
        pattern.Angle = 360
        pattern.Occurrences = 4
        pattern.Reapply = True
        pattern.Originals = originals
        self.body.Tip = pattern
        self.Doc.recompute()
        self.assertTrue(pattern.isValid(), pattern.getStatusString())
        self.assertEqual(len(pattern.Shape.Solids), 1)
        return pattern

    def lugs(self, cuts=(15, 25, 35)):
        """A plate 30 x 30 x 5 at the origin and, against its +x side, pads 10 wide and 10 high
        side by side between x \a cuts (15..25 and 25..35): the seed's top edge at y -5 is one
        edge, 20 long"""
        self.pad("Plate", self.rect(-15, -15, 15, 15), 5)
        lugs = [
            self.pad("Lug%d" % i, self.rect(x0, -5, x1, 5), 10)
            for i, (x0, x1) in enumerate(zip(cuts, cuts[1:]))
        ]
        self.Doc.recompute()
        edge = self.edgesAt(
            lugs[-1].Shape, lambda p: abs(p.z - 10) < 1e-6 and abs(p.y + 5) < 1e-6
        )
        self.assertEqual(len(edge), 1)
        self.assertAlmostEqual(lugs[-1].Shape.getElement(edge[0]).Length, 20, places=9)
        return lugs, edge

    def chamfer(self, lugs, edge, **properties):
        chamfer = self.body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (lugs[-1], edge)
        chamfer.Size = 1
        chamfer.Refine = True
        for name, value in properties.items():
            setattr(chamfer, name, value)
        self.Doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        return chamfer

    def assertChamfered(self, pattern):
        """Each instance lost the same 20 x 0.5 prism along its top edge"""
        V = FreeCAD.Vector
        self.assertAlmostEqual(pattern.Shape.Volume, 4500 + 4 * (2000 - 20 * 0.5), places=6)
        for turn in range(4):
            rotation = FreeCAD.Rotation(V(0, 0, 1), 90 * turn)
            for x in (16, 22, 25, 29, 34):
                # the corner the chamfer cut away, and a point just inside the chamfer
                self.assertFalse(
                    pattern.Shape.isInside(rotation.multVec(V(x, -4.9, 9.9)), 1e-9, True)
                )
                self.assertTrue(
                    pattern.Shape.isInside(rotation.multVec(V(x, -4.4, 9.4)), 1e-9, True)
                )

    def refused(self, originals, *words):
        pattern = self.body.newObject("PartDesign::PolarPattern", "Pattern")
        pattern.Axis = (self.body.Origin.OriginFeatures[2], [""])
        pattern.Angle = 360
        pattern.Occurrences = 4
        pattern.Reapply = True
        pattern.Originals = originals
        self.body.Tip = pattern
        self.Doc.recompute()
        self.assertFalse(pattern.isValid())
        for word in words:
            self.assertIn(word, pattern.getStatusString())

    def testChamferOnAMergedStraightEdge(self):
        """Chamfer 1 on the merged edge: each instance loses the same 20 x 0.5 prism"""
        lugs, edge = self.lugs()
        chamfer = self.chamfer(lugs, edge)
        pattern = self.pattern(lugs + [chamfer])
        self.assertChamfered(pattern)
        self.assertInstancesAreTheSeed(pattern, chamfer)

    def testChamferOnAnEdgeOfThreePieces(self):
        """The same edge made of three pads (x 15..22, 22..29, 29..35): the same result"""
        lugs, edge = self.lugs((15, 22, 29, 35))
        chamfer = self.chamfer(lugs, edge)
        pattern = self.pattern(lugs + [chamfer])
        self.assertChamfered(pattern)
        self.assertInstancesAreTheSeed(pattern, chamfer)

    def assertInstancesAreTheSeed(self, pattern, seed):
        """Each instance's lugs (the box x 15..35, y -5..5, z 0..10 turned with it) are the seed's
        turned there: the same solid, so a two-distance chamfer's legs lie on the same faces"""
        V = FreeCAD.Vector
        region = Part.makeBox(20, 10, 10, V(15, -5, 0))
        lugs = seed.Shape.common(region)
        for turn in range(1, 4):
            box = region.copy()
            box.rotate(V(0, 0, 0), V(0, 0, 1), 90 * turn)
            expected = lugs.copy()
            expected.rotate(V(0, 0, 0), V(0, 0, 1), 90 * turn)
            here = pattern.Shape.common(box)
            self.assertAlmostEqual(here.Volume, expected.Volume, places=6)
            self.assertLess(here.cut(expected).Volume + expected.cut(here).Volume, 1e-6)

    def testTwoDistanceChamferWhoseFacesSwapIsRefused(self):
        """A two-distance chamfer (1 and 3) on the merged edge: the refined instance lists the
        edge's faces the other way round, so the sizes would swap faces there (each instance the
        seed's mirrored across the edge, silently); the pattern fails loudly instead"""
        lugs, edge = self.lugs()
        chamfer = self.chamfer(lugs, edge, ChamferType="Two distances", Size2=3)
        self.refused(lugs + [chamfer], "Chamfer", "instance 2", "swap faces")

    def testPieceAtADifferentCornerIsRefused(self):
        """A block (x 5..15, y 15..25, z 0..10, not patterned) flush against instance 2's first lug,
        its top level with the lug's: there half the edge is no corner, so the pattern fails
        loudly rather than chamfer half the edge"""
        self.pad("Plate", self.rect(-15, -15, 15, 15), 5)
        self.pad("Block", self.rect(5, 15, 15, 25), 10)
        lugs = [
            self.pad("Lug0", self.rect(15, -5, 25, 5), 10),
            self.pad("Lug1", self.rect(25, -5, 35, 5), 10),
        ]
        self.Doc.recompute()
        edge = self.edgesAt(
            lugs[-1].Shape, lambda p: abs(p.z - 10) < 1e-6 and abs(p.y + 5) < 1e-6
        )
        self.assertEqual(len(edge), 1)
        chamfer = self.chamfer(lugs, edge)
        self.refused(lugs + [chamfer], "Chamfer", "instance 2", "aren't found")

    def testFilletOnAMergedStraightEdge(self):
        """Fillet 1 on the merged edge: each instance loses 20 x (1 - pi / 4)"""
        lugs, edge = self.lugs()
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (lugs[-1], edge)
        fillet.Radius = 1
        fillet.Refine = True
        self.Doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        pattern = self.pattern(lugs + [fillet])
        self.assertAlmostEqual(
            pattern.Shape.Volume, 4500 + 4 * (2000 - 20 * (1 - math.pi / 4)), places=6
        )

    def bigPlateLugs(self, concave):
        """Review pri1306-r1's ChainSameCorner / ChainConcavePiece: a plate 80 x 80 x 5 under two
        lugs (x 15..25 and 25..35, y -5..5, 10 high), chamfer 1 on their merged top edge at y -5;
        concave: a tower (x -15..5, y 25..35, 15 high) and a slab (x 5..15, y 25..35, 10 high)
        make half of instance 2's edge (x 5, z 10, y 25..35) a concave corner whose faces have the
        seed's convex corner's outward normals (+x, +z)"""
        self.pad("Plate", self.rect(-40, -40, 40, 40), 5)
        if concave:
            self.pad("Tower", self.rect(-15, 25, 5, 35), 15)
            self.pad("Slab", self.rect(5, 25, 15, 35), 10)
        lugs = [
            self.pad("Lug0", self.rect(15, -5, 25, 5), 10),
            self.pad("Lug1", self.rect(25, -5, 35, 5), 10),
        ]
        self.Doc.recompute()
        edge = self.edgesAt(
            lugs[-1].Shape, lambda p: abs(p.z - 10) < 1e-6 and abs(p.y + 5) < 1e-6
        )
        self.assertEqual(len(edge), 1)
        return lugs, edge

    def testChainAtTheSeedsCornerOnABigPlate(self):
        """The control: every instance is the seed's lugs and chamfer turned there"""
        V = FreeCAD.Vector
        lugs, edge = self.bigPlateLugs(False)
        chamfer = self.chamfer(lugs, edge)
        pattern = self.pattern(lugs + [chamfer])
        lug = Part.makeBox(20, 10, 10, V(15, -5, 0))
        wedge = Part.Face(
            Part.makePolygon([V(15, -5, 9), V(15, -5, 10), V(15, -4, 10), V(15, -5, 9)])
        ).extrude(V(20, 0, 0))
        shapes = [Part.makeBox(80, 80, 5, V(-40, -40, 0))]
        wedges = []
        for turn in range(4):
            for shape, out in ((lug, shapes), (wedge, wedges)):
                copy = shape.copy()
                copy.rotate(V(0, 0, 0), V(0, 0, 1), 90 * turn)
                out.append(copy)
        expected = shapes[0].multiFuse(shapes[1:]).cut(wedges[0].multiFuse(wedges[1:]))
        self.assertAlmostEqual(pattern.Shape.Volume, expected.Volume, places=6)
        self.assertLess(
            pattern.Shape.cut(expected).Volume + expected.cut(pattern.Shape).Volume, 1e-6
        )

    def testConcavePieceWithTheSeedsNormalsIsRefused(self):
        """Half of instance 2's edge is a concave corner with the seed's normals: the pattern
        fails loudly rather than chamfer it (review pri1306-r1: it added the wedge, silently)"""
        lugs, edge = self.bigPlateLugs(True)
        chamfer = self.chamfer(lugs, edge)
        self.refused(lugs + [chamfer], "Chamfer", "instance 2")
