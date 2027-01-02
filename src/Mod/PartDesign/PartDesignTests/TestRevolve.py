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
import unittest

import FreeCAD
import Part
import Sketcher
from PartDesignTests.Scenarios import harness


class TestRevolve(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestRevolve")

    def testRevolveFace(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.Revolution = self.Doc.addObject("PartDesign::Revolution", "Revolution")
        self.Revolution.Profile = (self.Box, ["Face6"])
        self.Revolution.ReferenceAxis = (self.Doc.Y_Axis, [""])
        self.Revolution.Angle = 180.0
        self.Revolution.Reversed = 1
        self.Body.addObject(self.Revolution)
        self.Doc.recompute()
        # depending on if refinement is done we expect 8 or 10 faces
        self.assertIn(len(self.Revolution.Shape.Faces), (8, 10))

    def testGrooveFace(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.Groove = self.Doc.addObject("PartDesign::Groove", "Groove")
        self.Groove.Profile = (self.Box, ["Face6"])
        self.Groove.ReferenceAxis = (self.Doc.X_Axis, [""])
        self.Groove.Angle = 180.0
        self.Groove.Reversed = 1
        self.Body.addObject(self.Groove)
        self.Doc.recompute()
        self.assertEqual(len(self.Groove.Shape.Faces), 5)

    def testRevolutionStartOffsetAndReference(self):
        profile = self.Doc.addObject("Sketcher::SketchObject", "Profile")
        points = [
            FreeCAD.Vector(2, 0),
            FreeCAD.Vector(3, 0),
            FreeCAD.Vector(3, 1),
            FreeCAD.Vector(2, 1),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            profile.addGeometry(Part.LineSegment(start, end), False)

        axis = self.Doc.addObject("Part::Feature", "Axis")
        axis.Shape = Part.makeLine(FreeCAD.Vector(0, -1, 0), FreeCAD.Vector(0, 2, 0))

        revolution = self.Doc.addObject("PartDesign::Revolution", "OffsetRevolution")
        revolution.Profile = profile
        revolution.ReferenceAxis = (axis, ["Edge1"])
        revolution.Angle = 30
        revolution.StartType = "Offset"
        revolution.StartOffset = 105
        self.Doc.recompute()

        direct_bounds = revolution.AddSubShape.BoundBox
        direct_values = (
            direct_bounds.XMin,
            direct_bounds.XMax,
            direct_bounds.YMin,
            direct_bounds.YMax,
            direct_bounds.ZMin,
            direct_bounds.ZMax,
        )
        self.assertLess(direct_bounds.XMax, -0.5)
        self.assertLess(direct_bounds.ZMax, -1.4)

        reference = self.Doc.addObject("Part::Feature", "StartReference")
        reference.Shape = Part.Face(
            Part.makePolygon(
                [
                    FreeCAD.Vector(0, -1, -1),
                    FreeCAD.Vector(0, 2, -1),
                    FreeCAD.Vector(0, 2, -4),
                    FreeCAD.Vector(0, -1, -4),
                    FreeCAD.Vector(0, -1, -1),
                ]
            )
        )
        revolution.StartReference = (reference, ["Face1"])
        revolution.StartType = "Reference"
        revolution.StartOffset = 15
        self.Doc.recompute()

        reference_bounds = revolution.AddSubShape.BoundBox
        reference_values = (
            reference_bounds.XMin,
            reference_bounds.XMax,
            reference_bounds.YMin,
            reference_bounds.YMax,
            reference_bounds.ZMin,
            reference_bounds.ZMax,
        )
        for actual, expected in zip(reference_values, direct_values):
            self.assertAlmostEqual(actual, expected)

    def revolveUpToWall(
        self,
        sideType,
        core,
        kind="Revolution",
        reversed=False,
        offset=0,
        wall="datum",
        scale=1,
        wallHeight=0,
        valid=True,
    ):
        """A Revolution or Groove up to a wall, as the body's first solid or after a core cylinder
        (ops#191, ops#239). The profile is the rectangle x in [1, 3] * scale + offset,
        z in [0, 2] * scale on XZ (area 4 * scale^2, centroid 2 * scale from the axis), revolved
        about the vertical line x = offset, y = 0: the sketch's V axis when offset is 0, else a
        datum line. The wall is the plane x = offset, a quarter turn away on either side: a datum
        plane with its origin at z = wallHeight, or (wall="binder" or "part") the bounded face
        y in [0.5, 4], z in [-1, 3] of a Part::Plane outside the body, through a ShapeBinder or
        linked directly. The bounded face lies on the y > 0 side only: a face that the sweep
        crosses on both sides gives the region between the two crossings instead (the based path
        does that too)."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        if core:
            cylinder = body.newObject("PartDesign::AdditiveCylinder", "Core")
            cylinder.Radius = scale
            cylinder.Height = 2 * scale
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(1 * scale + offset, 0),
            FreeCAD.Vector(3 * scale + offset, 0),
            FreeCAD.Vector(3 * scale + offset, 2 * scale),
            FreeCAD.Vector(1 * scale + offset, 2 * scale),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        wallPlacement = FreeCAD.Placement(
            FreeCAD.Vector(offset, 0, wallHeight), FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), 90)
        )
        if wall == "datum":
            wallObject = body.newObject("PartDesign::Plane", "Wall")
            wallObject.MapMode = "Deactivated"
            wallObject.Placement = wallPlacement
            upToFace = (wallObject, [""])
        else:
            # The plane's length runs along its local X, which the rotation turns to -Z.
            plane = self.Doc.addObject("Part::Plane", "WallFace")
            plane.Length = 4
            plane.Width = 3.5
            plane.Placement = FreeCAD.Placement(
                FreeCAD.Vector(offset, 0.5, 3), wallPlacement.Rotation
            )
            if wall == "binder":
                binder = body.newObject("PartDesign::ShapeBinder", "Wall")
                binder.Support = [(plane, ["Face1"])]
                upToFace = (binder, ["Face1"])
            else:
                upToFace = (plane, ["Face1"])
        revolution = body.newObject("PartDesign::" + kind, kind)
        revolution.Profile = sketch
        if offset:
            axis = body.newObject("PartDesign::Line", "Axis")
            axis.MapMode = "Deactivated"
            axis.Placement = FreeCAD.Placement(FreeCAD.Vector(offset, 0, 0), FreeCAD.Rotation())
            revolution.ReferenceAxis = (axis, [""])
        else:
            revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Reversed = reversed
        revolution.SideType = sideType
        revolution.Type = "UpToFace"
        revolution.UpToFace = upToFace
        if sideType == "Two sides":
            revolution.Type2 = "UpToFace"
            revolution.UpToFace2 = upToFace
        self.Doc.recompute()
        if not valid:
            return revolution
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertEqual(len(revolution.Shape.Solids), 1)
        return revolution

    def assertQuarter(self, shape, positiveY, offset=0, scale=1):
        """One quarter of the ring: x from offset to offset + 3 * scale and z in [0, 2] * scale on
        the given side of the profile plane y = 0. The axis runs along +Z, so a positive turn
        carries +X to +Y; Reversed turns the other way."""
        bounds = shape.BoundBox
        self.assertAlmostEqual(bounds.XMin, offset, places=6)
        self.assertAlmostEqual(bounds.XMax, offset + 3 * scale, places=6)
        self.assertAlmostEqual(bounds.ZMin, 0, places=6)
        self.assertAlmostEqual(bounds.ZMax, 2 * scale, places=6)
        if positiveY:
            self.assertAlmostEqual(bounds.YMin, 0, places=6)
            self.assertAlmostEqual(bounds.YMax, 3 * scale, places=6)
        else:
            self.assertAlmostEqual(bounds.YMin, -3 * scale, places=6)
            self.assertAlmostEqual(bounds.YMax, 0, places=6)

    # Pappus: a full turn of the profile sweeps 2 pi * 2 * 4 = 16 pi, so a quarter turn 4 pi and
    # a half turn 8 pi. The core cylinder adds pi * 1^2 * 2 = 2 pi.

    def testRevolutionUpToFaceFirstSolid(self):
        revolution = self.revolveUpToWall("One side", core=False)
        self.assertAlmostEqual(revolution.Shape.Volume, 4 * math.pi, places=6)
        bounds = revolution.Shape.BoundBox
        self.assertAlmostEqual(bounds.XMin, 0, places=6)
        self.assertAlmostEqual(bounds.ZMax, 2, places=6)

    def testRevolutionUpToFaceTwoSidesFirstSolid(self):
        revolution = self.revolveUpToWall("Two sides", core=False)
        self.assertAlmostEqual(revolution.Shape.Volume, 8 * math.pi, places=6)
        bounds = revolution.Shape.BoundBox
        self.assertAlmostEqual(bounds.XMin, 0, places=6)
        self.assertAlmostEqual(bounds.ZMax, 2, places=6)

    def testRevolutionUpToFaceSymmetricFirstSolid(self):
        revolution = self.revolveUpToWall("Symmetric", core=False)
        self.assertAlmostEqual(revolution.Shape.Volume, 8 * math.pi, places=6)

    def testRevolutionUpToFaceAfterCore(self):
        revolution = self.revolveUpToWall("One side", core=True)
        self.assertAlmostEqual(revolution.Shape.Volume, 6 * math.pi, places=6)

    def testRevolutionUpToFaceTwoSidesAfterCore(self):
        revolution = self.revolveUpToWall("Two sides", core=True)
        self.assertAlmostEqual(revolution.Shape.Volume, 10 * math.pi, places=6)

    def testRevolutionUpToFaceFirstSolidSide(self):
        revolution = self.revolveUpToWall("One side", core=False)
        self.assertQuarter(revolution.Shape, positiveY=True)

    def testRevolutionUpToFaceFirstSolidReversed(self):
        revolution = self.revolveUpToWall("One side", core=False, reversed=True)
        self.assertAlmostEqual(revolution.Shape.Volume, 4 * math.pi, places=6)
        self.assertQuarter(revolution.Shape, positiveY=False)

    def testRevolutionUpToFaceFirstSolidOffAxis(self):
        """The axis is the line x = 5: the box beyond the sweep follows the axis, not the origin."""
        revolution = self.revolveUpToWall("One side", core=False, offset=5)
        self.assertAlmostEqual(revolution.Shape.Volume, 4 * math.pi, places=6)
        self.assertQuarter(revolution.Shape, positiveY=True, offset=5)

    def testRevolutionUpToFaceFirstSolidOffAxisReversed(self):
        revolution = self.revolveUpToWall("One side", core=False, reversed=True, offset=5)
        self.assertAlmostEqual(revolution.Shape.Volume, 4 * math.pi, places=6)
        self.assertQuarter(revolution.Shape, positiveY=False, offset=5)

    def testRevolutionUpToBinderFaceFirstSolid(self):
        """A bounded face goes to BRepFeat itself, with the box as its base."""
        revolution = self.revolveUpToWall("One side", core=False, wall="binder")
        self.assertAlmostEqual(revolution.Shape.Volume, 4 * math.pi, places=6)
        self.assertQuarter(revolution.Shape, positiveY=True)

    def testRevolutionUpToPartFaceFirstSolid(self):
        revolution = self.revolveUpToWall("One side", core=False, wall="part")
        self.assertAlmostEqual(revolution.Shape.Volume, 4 * math.pi, places=6)
        self.assertQuarter(revolution.Shape, positiveY=True)

    def testRevolutionUpToBinderFaceAfterCore(self):
        revolution = self.revolveUpToWall("One side", core=True, wall="binder")
        self.assertAlmostEqual(revolution.Shape.Volume, 6 * math.pi, places=6)

    def testGrooveUpToFaceFirstSolid(self):
        """A Groove with nothing to cut fails and says so, as every subtractive feature does
        (ops#308 F8). It gave its tool as the body's first solid (ops#239), which put material
        where a cut was asked for."""
        groove = self.revolveUpToWall("One side", core=False, kind="Groove", valid=False)
        self.assertFalse(groove.isValid())
        self.assertIn("Nothing to cut", groove.getStatusString())

    # Scaled by 10 (ops#239): a full turn sweeps 2 pi * 20 * 400 = 16000 pi, a quarter 4000 pi.
    # Without a base, BRepFeat trims the unbounded wall to a square set by the box it gets as its
    # base; a small box near the axis made the square miss the sweep: from about 2.5 a nearly
    # full ring for a quarter (Reversed, the second side), from about 3 a loud failure.

    def testRevolutionUpToFaceFirstSolidScaled(self):
        revolution = self.revolveUpToWall("One side", core=False, scale=10)
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 4000, places=4)
        self.assertQuarter(revolution.Shape, positiveY=True, scale=10)

    def testRevolutionUpToFaceFirstSolidScaledReversed(self):
        revolution = self.revolveUpToWall("One side", core=False, reversed=True, scale=10)
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 4000, places=4)
        self.assertQuarter(revolution.Shape, positiveY=False, scale=10)

    def testRevolutionUpToFaceFirstSolidSmallReversed(self):
        """At 2.5 the old box gave a nearly full ring (15.87 pi * 2.5^3) without an error."""
        revolution = self.revolveUpToWall("One side", core=False, reversed=True, scale=2.5)
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 4 * 2.5**3, places=6)
        self.assertQuarter(revolution.Shape, positiveY=False, scale=2.5)

    def testRevolutionUpToFaceTwoSidesFirstSolidScaled(self):
        revolution = self.revolveUpToWall("Two sides", core=False, scale=10)
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 8000, places=4)
        self.assertAlmostEqual(revolution.Shape.BoundBox.XMin, 0, places=6)

    def testRevolutionUpToFaceSymmetricFirstSolidScaled(self):
        revolution = self.revolveUpToWall("Symmetric", core=False, scale=10)
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 8000, places=4)
        self.assertAlmostEqual(revolution.Shape.BoundBox.XMin, 0, places=6)

    def testRevolutionUpToFaceFirstSolidFarWallOrigin(self):
        """The wall's origin 100000 above the profile does not matter. (Probed with and without
        the wall origin in the box's size, ops#239: OCCT's trim of the wall doesn't sit around
        the wall's origin, so the term is only a margin.)"""
        revolution = self.revolveUpToWall(
            "One side", core=False, reversed=True, scale=10, wallHeight=100000
        )
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 4000, places=4)
        self.assertQuarter(revolution.Shape, positiveY=False, scale=10)

    def testRevolutionUpToFaceScaledAfterCore(self):
        """With a base there is no box: the core cylinder (radius 10, height 20, 2000 pi) plus the
        quarter."""
        revolution = self.revolveUpToWall("One side", core=True, reversed=True, scale=10)
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 6000, places=4)

    def testRevolutionUpToFaceNegativeAxis(self):
        """A datum line along -X: the profile x in [0, 20], z in [10, 30] on XZ (area 400, centroid
        20 from the axis), up to the XY plane. A positive turn about -X carries +Z to +Y."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(0, 10),
            FreeCAD.Vector(20, 10),
            FreeCAD.Vector(20, 30),
            FreeCAD.Vector(0, 30),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.MapMode = "Deactivated"
        axis.Placement = FreeCAD.Placement(
            FreeCAD.Vector(), FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), -90)
        )
        [xy] = [f for f in body.Origin.OriginFeatures if f.Role == "XY_Plane"]
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (axis, [""])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (xy, [""])
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 4000, places=4)
        bounds = revolution.Shape.BoundBox
        self.assertAlmostEqual(bounds.XMin, 0, places=6)
        self.assertAlmostEqual(bounds.XMax, 20, places=6)
        self.assertAlmostEqual(bounds.YMin, 0, places=6)
        self.assertAlmostEqual(bounds.YMax, 30, places=6)
        self.assertAlmostEqual(bounds.ZMin, 0, places=6)
        self.assertAlmostEqual(bounds.ZMax, 30, places=6)

    def testRevolutionUpToInfiniteCylinderFirstSolid(self):
        """The up-to face is a whole cylinder surface (unbounded along its axis): radius 100, its
        axis parallel to Z through (100, 0), so it passes through the revolution axis. The profile
        x in [1, 3], z in [0, 2] on XZ about Z: the point at radius r meets it after the angle
        acos(r / 200), and the volume is 2 * the integral of r * acos(r / 200) from 1 to 3. Its
        bounding box (about 1e100) must not size the box BRepFeat gets without a base."""
        cylinder = Part.Cylinder()
        cylinder.Radius = 100
        cylinder.Center = FreeCAD.Vector(100, 0, 0)
        wall = self.Doc.addObject("Part::Feature", "WallFace")
        wall.Shape = Part.Face(cylinder)
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(1, 0),
            FreeCAD.Vector(3, 0),
            FreeCAD.Vector(3, 2),
            FreeCAD.Vector(1, 2),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (wall, ["Face1"])
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertEqual(len(revolution.Shape.Solids), 1)

        k = 200

        def antiderivative(r):
            # integral of r * acos(r / k) dr
            return (
                r**2 / 2 * math.acos(r / k)
                + k**2 / 4 * math.asin(r / k)
                - r / 4 * math.sqrt(k**2 - r**2)
            )

        expected = 2 * (antiderivative(3) - antiderivative(1))
        self.assertAlmostEqual(revolution.Shape.Volume, expected, places=6)
        self.assertAlmostEqual(revolution.Shape.BoundBox.YMin, 0, places=6)

    def revolveAroundSmallCore(self, sideType, reversed=False, kind="Revolution"):
        """A Revolution up to the YZ origin plane after a small core (ops#242): the cylinder of
        radius 1 and height 2 at the origin, and the profile x in [0, 50], z in [0, 50] on XZ
        about Z (area 2500, centroid 25 from the axis: a full turn is 125000 pi). BRepFeat trims
        the unbounded plane by the size of the base it gets; the core alone made that square
        about 20 across, and a quarter came out as a nearly full ring without an error."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        core = body.newObject("PartDesign::AdditiveCylinder", "Core")
        core.Radius = 1
        core.Height = 2
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(0, 0),
            FreeCAD.Vector(50, 0),
            FreeCAD.Vector(50, 50),
            FreeCAD.Vector(0, 50),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        [yz] = [f for f in body.Origin.OriginFeatures if f.Role == "YZ_Plane"]
        revolution = body.newObject("PartDesign::" + kind, kind)
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Reversed = reversed
        revolution.SideType = sideType
        revolution.Type = "UpToFace"
        revolution.UpToFace = (yz, [""])
        if sideType == "Two sides":
            revolution.Type2 = "UpToFace"
            revolution.UpToFace2 = (yz, [""])
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertEqual(len(revolution.Shape.Solids), 1)
        return revolution

    # A quarter is 125000 pi / 4 = 31250 pi; the core's part outside it adds 3/4 * 2 pi = 1.5 pi.
    # A half is 62500 pi, and the core's other half adds pi.

    @staticmethod
    def exactBounds(shape):
        """The shape's bounding box from its geometry (ops#259). Shape.BoundBox reads the
        triangulation when the shape has one: in the GUI process the view providers mesh the
        shapes, and the core's extreme at x = -1 then read -0.9966 (a mesh node inside the
        circle)."""
        return shape.optimalBoundingBox(False, False)

    def testRevolutionUpToFaceAroundSmallCore(self):
        revolution = self.revolveAroundSmallCore("One side")
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 31251.5, places=3)
        bounds = self.exactBounds(revolution.Shape)
        self.assertAlmostEqual(bounds.XMin, -1, places=6)
        self.assertAlmostEqual(bounds.YMin, -1, places=6)
        self.assertAlmostEqual(bounds.YMax, 50, places=6)

    def testRevolutionUpToFaceAroundSmallCoreReversed(self):
        revolution = self.revolveAroundSmallCore("One side", reversed=True)
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 31251.5, places=3)
        bounds = self.exactBounds(revolution.Shape)
        self.assertAlmostEqual(bounds.YMin, -50, places=6)
        self.assertAlmostEqual(bounds.YMax, 1, places=6)

    def testRevolutionUpToFaceTwoSidesAroundSmallCore(self):
        revolution = self.revolveAroundSmallCore("Two sides")
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 62501, places=3)
        self.assertAlmostEqual(self.exactBounds(revolution.Shape).XMin, -1, places=6)

    def testRevolutionUpToFaceSymmetricAroundSmallCore(self):
        revolution = self.revolveAroundSmallCore("Symmetric")
        self.assertAlmostEqual(revolution.Shape.Volume / math.pi, 62501, places=3)
        self.assertAlmostEqual(self.exactBounds(revolution.Shape).XMin, -1, places=6)

    def testGrooveUpToFaceAroundSmallCore(self):
        """The same quarter as a Groove: it removes a quarter of the core, leaving 3/4 * 2 pi."""
        groove = self.revolveAroundSmallCore("One side", kind="Groove")
        self.assertAlmostEqual(groove.Shape.Volume / math.pi, 1.5, places=6)
        bounds = self.exactBounds(groove.Shape)
        self.assertAlmostEqual(bounds.XMin, -1, places=6)
        self.assertAlmostEqual(bounds.YMin, -1, places=6)
        self.assertAlmostEqual(bounds.YMax, 1, places=6)

    def revolveUpToBaseFace(self, upToFirst):
        """A bounded up-to face that belongs to the base: the box x in [-4, 0], y in [0, 4],
        z in [0, 2], and the profile x in [1, 3], z in [0, 2] on XZ about Z, whose quarter ends
        on the box's face x = 0. Up to that face, or Up to first. The box isn't trimmed by
        BRepFeat, so the far box isn't added (ops#242): 32 plus the quarter, 4 pi."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 4
        block.Width = 4
        block.Height = 2
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-4, 0, 0), FreeCAD.Rotation())
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(1, 0),
            FreeCAD.Vector(3, 0),
            FreeCAD.Vector(3, 2),
            FreeCAD.Vector(1, 2),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        self.Doc.recompute()
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(block.Shape.Faces)
            if abs(face.BoundBox.XMin) < 1e-9 and abs(face.BoundBox.XMax) < 1e-9
        ]
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        if upToFirst:
            revolution.Type = "UpToFirst"
        else:
            revolution.Type = "UpToFace"
            revolution.UpToFace = (block, [wall])
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertEqual(len(revolution.Shape.Solids), 1)
        self.assertAlmostEqual(revolution.Shape.Volume, 32 + 4 * math.pi, places=6)
        bounds = revolution.Shape.BoundBox
        self.assertAlmostEqual(bounds.XMin, -4, places=6)
        self.assertAlmostEqual(bounds.XMax, 3, places=6)
        self.assertAlmostEqual(bounds.YMin, 0, places=6)
        self.assertAlmostEqual(bounds.YMax, 4, places=6)

    def testRevolutionUpToBaseFace(self):
        self.revolveUpToBaseFace(upToFirst=False)

    def testRevolutionUpToFirstBaseFace(self):
        self.revolveUpToBaseFace(upToFirst=True)

    def revolveTwoFaces(self, kind, sideType="One side", upToType="UpToFace"):
        """A profile of two separate rectangles, x in [1, 2] and [3, 4], z in [0, 2] on XZ about Z,
        up to the face x = 0 of a box (x in [-6, 0] for a Revolution, [0, 6] for a Groove,
        y in [-6, 6], z in [0, 3]: 216), or up to the first face. Each face is revolved on its own
        up to its face and the tools are fused (ops#263): a quarter ring per face, 5 pi in all, or
        a half ring per face for Symmetric, 10 pi, or for Two sides with both sides up to the box's
        face (or up to the first face), which reaches across the profile plane. Refine is off:
        each ring's two cylinders are faces of their own (two per side for Symmetric and Two
        sides), named from the profile's lines, and no two elements share a name."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 6
        block.Width = 12
        block.Height = 3
        x0 = -6 if kind == "Revolution" else 0
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(x0, -6, 0), FreeCAD.Rotation())
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        for x0, x1 in ((1, 2), (3, 4)):
            points = [
                FreeCAD.Vector(x0, 0),
                FreeCAD.Vector(x1, 0),
                FreeCAD.Vector(x1, 2),
                FreeCAD.Vector(x0, 2),
            ]
            for start, end in zip(points, points[1:] + points[:1]):
                sketch.addGeometry(Part.LineSegment(start, end), False)
        self.Doc.recompute()
        revolution = body.newObject("PartDesign::" + kind, kind)
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Refine = False
        revolution.SideType = sideType
        revolution.Type = upToType
        if upToType == "UpToFace":
            revolution.UpToFace = (block, [self.wallAtXZero(block)])
        if sideType == "Two sides":
            revolution.Type2 = upToType
            if upToType == "UpToFace":
                revolution.UpToFace2 = (block, [self.wallAtXZero(block)])
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertEqual(len(revolution.Shape.Solids), 1)

        sides = 1 if sideType == "One side" else 2
        rings = sides * math.pi / 4 * ((2**2 - 1**2) + (4**2 - 3**2)) * 2
        if kind == "Revolution":
            self.assertAlmostEqual(revolution.Shape.Volume, 216 + rings, places=6)
            tool = revolution.Shape.cut(block.Shape)
        else:
            self.assertAlmostEqual(revolution.Shape.Volume, 216 - rings, places=6)
            tool = block.Shape.cut(revolution.Shape)
        self.assertAlmostEqual(tool.Volume, rings, places=6)
        bounds = tool.BoundBox
        self.assertAlmostEqual(bounds.XMin, 0, places=6)
        self.assertAlmostEqual(bounds.XMax, 4, places=6)
        self.assertAlmostEqual(bounds.YMax - bounds.YMin, 4 * sides, places=6)
        self.assertAlmostEqual(bounds.ZMin, 0, places=6)
        self.assertAlmostEqual(bounds.ZMax, 2, places=6)

        reverse = revolution.Shape.ElementReverseMap
        for radius in (1, 2, 3, 4):
            cylinders = [
                "Face%d" % (i + 1)
                for i, face in enumerate(revolution.Shape.Faces)
                if isinstance(face.Surface, Part.Cylinder)
                and abs(face.Surface.Radius - radius) < 1e-6
            ]
            self.assertEqual(len(cylinders), sides, radius)
            for name in cylinders:
                mapped = reverse.get(name)
                mapped = [mapped] if isinstance(mapped, str) else list(mapped or [])
                self.assertTrue(mapped, name)
                for each in mapped:
                    self.assertIn(f";{sketch.ID}^;SKT^;", FreeCAD.expandMappedName(each), name)
        harness.assertEveryElementNamed(revolution.Shape)
        harness.assertDistinctNames(revolution.Shape)

    def testRevolutionTwoFacesUpToFace(self):
        self.revolveTwoFaces("Revolution")

    def testGrooveTwoFacesUpToFace(self):
        self.revolveTwoFaces("Groove")

    def testRevolutionTwoFacesUpToFirst(self):
        """Up to first for each face on its own: each face's first face is the box's x = 0
        (ops#263; before, the first face was looked for once, for the whole profile)."""
        self.revolveTwoFaces("Revolution", upToType="UpToFirst")

    def testGrooveTwoFacesUpToFirst(self):
        self.revolveTwoFaces("Groove", upToType="UpToFirst")

    def testRevolutionTwoFacesSymmetric(self):
        self.revolveTwoFaces("Revolution", sideType="Symmetric")

    def testGrooveTwoFacesSymmetric(self):
        self.revolveTwoFaces("Groove", sideType="Symmetric")

    def testRevolutionTwoFacesTwoSides(self):
        self.revolveTwoFaces("Revolution", sideType="Two sides")

    def testGrooveTwoFacesTwoSides(self):
        self.revolveTwoFaces("Groove", sideType="Two sides")

    def testRevolutionTwoFacesTwoSidesUpToFirst(self):
        self.revolveTwoFaces("Revolution", sideType="Two sides", upToType="UpToFirst")

    def revolveAcrossTheAxis(self, angle2=None):
        """The profile of testRevolutionTwoFacesAcrossTheAxis() revolved up to the wall's face;
        with `angle2`, Two sides, side 2 by that angle."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        wall = body.newObject("PartDesign::AdditiveBox", "Wall")
        wall.Length = 1
        wall.Width = 30
        wall.Height = 3
        wall.Placement = FreeCAD.Placement(FreeCAD.Vector(-1, 0, 0), FreeCAD.Rotation())
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        for x0, x1 in ((10, 14), (-16, -12)):
            points = [
                FreeCAD.Vector(x0, 0),
                FreeCAD.Vector(x1, 0),
                FreeCAD.Vector(x1, 2),
                FreeCAD.Vector(x0, 2),
            ]
            for start, end in zip(points, points[1:] + points[:1]):
                sketch.addGeometry(Part.LineSegment(start, end), False)
        self.Doc.recompute()
        [zAxis] = [f for f in body.Origin.OriginFeatures if f.Role == "Z_Axis"]
        [face] = [
            "Face%d" % (i + 1)
            for i, f in enumerate(wall.Shape.Faces)
            if abs(f.BoundBox.XMin) < 1e-9 and abs(f.BoundBox.XMax) < 1e-9
        ]
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (zAxis, [""])
        revolution.Refine = False
        revolution.Type = "UpToFace"
        revolution.UpToFace = (wall, [face])
        if angle2 is not None:
            revolution.SideType = "Two sides"
            revolution.Type2 = "Angle"
            revolution.Angle2 = angle2
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertEqual(len(revolution.Shape.Solids), 1)
        return wall, sketch, revolution

    def testRevolutionTwoFacesAcrossTheAxis(self):
        """Faces on opposite sides of the axis whose sweeps overlap give the union of the sweeps
        (ops#263, decision 44). The profile on XZ: A, x in [10, 14], and B, x in [-16, -12],
        z in [0, 2], revolved about the origin's Z axis up to the face x = 0 of a wall x in
        [-1, 0], y in [0, 30], z in [0, 3] (90). A sweeps 90 degrees, from 0 to the wall;
        B sweeps 270, from 180 through 270 and 0 to the wall, across A's quarter at radii 12..14.
        The tools are fused: A + B - their overlap."""
        wall, sketch, revolution = self.revolveAcrossTheAxis()
        a = math.pi / 4 * (14**2 - 10**2) * 2
        b = 3 * math.pi / 4 * (16**2 - 12**2) * 2
        overlap = math.pi / 4 * (14**2 - 12**2) * 2
        tool = revolution.Shape.cut(wall.Shape)
        self.assertAlmostEqual(tool.Volume, a + b - overlap, places=6)
        self.assertAlmostEqual(revolution.Shape.Volume, 90 + a + b - overlap, places=6)
        # B's quarter from 180 to 270 is there, and nothing from 90 to 180 (only the wall)
        self.assertTrue(revolution.Shape.isInside(FreeCAD.Vector(-10, -10, 1), 1e-7, True))
        self.assertFalse(revolution.Shape.isInside(FreeCAD.Vector(-10, 10, 1), 1e-7, True))
        harness.assertEveryElementNamed(revolution.Shape)
        harness.assertDistinctNames(revolution.Shape)

    def revolveAcrossTheAxisTwoSides(self, angle2, sweeps):
        """Two sides across the axis, side 1 up to the wall's face, side 2 by `angle2` degrees
        (PR 259 round 1, M1). B's side 1 crosses A's start face, the seam at 0 degrees, at
        radii 12..14, so the fusion of side 1's tools splits the seam's elements there. Side 1's
        seam is marked (CPY;1) on each face's tool before the fusion: every name from the profile
        on an element of the seam plane (y = 0, x in [10, 14]) carries this feature's copy
        section, side 1's or side 2's. Marked after the fusion, the split pieces kept the
        profile's names unmarked. `sweeps` is the tool's volume over 2 (the profile's height)."""
        wall, sketch, revolution = self.revolveAcrossTheAxis(angle2)
        tool = revolution.Shape.cut(wall.Shape)
        self.assertAlmostEqual(tool.Volume, 2 * sweeps, places=6)
        reverse = revolution.Shape.ElementReverseMap
        seam = []
        for kind, elements in (
            ("Face", revolution.Shape.Faces),
            ("Edge", revolution.Shape.Edges),
            ("Vertex", revolution.Shape.Vertexes),
        ):
            for i, element in enumerate(elements):
                bounds = element.BoundBox
                if abs(bounds.YMin) < 1e-7 and abs(bounds.YMax) < 1e-7 and bounds.XMin > 9:
                    seam.append("%s%d" % (kind, i + 1))
        self.assertTrue(seam)
        profile = f";{sketch.ID};SKT;"
        marked = f";{revolution.ID};CPY;"
        fromProfile = []
        for name in seam:
            mapped = reverse.get(name)
            mapped = [mapped] if isinstance(mapped, str) else list(mapped or [])
            self.assertTrue(mapped, name)
            for each in mapped:
                expanded = FreeCAD.expandMappedName(each).replace("^", "")
                if profile in expanded:
                    fromProfile.append(name)
                    self.assertIn(marked, expanded, name)
        # Without a name from the profile on the seam, the check above holds vacuously (PR 259
        # verification 1, L1).
        self.assertTrue(fromProfile)
        harness.assertEveryElementNamed(revolution.Shape)
        harness.assertDistinctNames(revolution.Shape)

    @staticmethod
    def sector(r0, r1, degrees):
        """The area of the ring sector from radius r0 to r1 over `degrees`."""
        return math.radians(degrees) / 2 * (r1**2 - r0**2)

    def testRevolutionTwoFacesAcrossTheAxisTwoSides(self):
        """Side 2 by 30 degrees: A from -30 to 0 and B from 150 to 180, A's across B's side 1
        at radii 12..14. The seam lies inside, its edges on the outside."""
        side1 = self.sector(10, 14, 90) + self.sector(12, 16, 270) - self.sector(12, 14, 90)
        side2 = self.sector(10, 14, 30) + self.sector(12, 16, 30) - self.sector(12, 14, 30)
        self.revolveAcrossTheAxisTwoSides(30, side1 + side2)

    def testRevolutionTwoFacesAcrossTheAxisTwoSidesSameWay(self):
        """Side 2 by -20 degrees, within side 1: the seam's piece at radii 10..12 is a face of
        the result."""
        side1 = self.sector(10, 14, 90) + self.sector(12, 16, 270) - self.sector(12, 14, 90)
        self.revolveAcrossTheAxisTwoSides(-20, side1)

    def profileAcross(self, body):
        """The profile x in [1, 3], z in [0, 2] on XZ, revolved about Z (its V axis) in the tests
        of an up-to face across the profile plane (ops#254)."""
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(1, 0),
            FreeCAD.Vector(3, 0),
            FreeCAD.Vector(3, 2),
            FreeCAD.Vector(1, 2),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        self.Doc.recompute()
        return sketch

    def revolveAcross(self, body, kind, sideType, upTo, upToType="UpToFace"):
        """A `kind` of profileAcross() up to `upTo` (a link and its sub-names) on both sides."""
        revolution = body.newObject("PartDesign::" + kind, kind)
        sketch = self.profileAcross(body)
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.SideType = sideType
        revolution.Type = upToType
        if upToType == "UpToFace":
            revolution.UpToFace = upTo
        if sideType == "Two sides":
            revolution.Type2 = upToType
            if upToType == "UpToFace":
                revolution.UpToFace2 = upTo
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertEqual(len(revolution.Shape.Solids), 1)
        return revolution

    def assertHalfRing(self, tool):
        """The tool of profileAcross() is the half ring from -90 to +90 degrees, 8 pi, on the
        side x >= 0. Symmetric revolved the second side the long way round, from +90 to +270,
        when the up-to face mirrors onto itself (ops#254)."""
        self.assertAlmostEqual(tool.Volume, 8 * math.pi, places=6)
        bounds = tool.BoundBox
        self.assertAlmostEqual(bounds.XMin, 0, places=6)
        self.assertAlmostEqual(bounds.XMax, 3, places=6)
        self.assertAlmostEqual(bounds.YMin, -3, places=6)
        self.assertAlmostEqual(bounds.YMax, 3, places=6)
        self.assertAlmostEqual(bounds.ZMin, 0, places=6)
        self.assertAlmostEqual(bounds.ZMax, 2, places=6)

    def wallAtXZero(self, feature):
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(feature.Shape.Faces)
            if abs(face.BoundBox.XMin) < 1e-9 and abs(face.BoundBox.XMax) < 1e-9
        ]
        return wall

    def revolveUpToFaceAcross(self, kind, sideType, upToType="UpToFace"):
        """A face of the base that reaches across the profile plane, so that it mirrors onto
        itself (ops#254): the box x in [-4, 0], y in [-4, 4], z in [0, 2] (Revolution: 64), or
        x in [0, 4], y in [-4, 4], z in [0, 3] (Groove: 96, its top layer keeps it one solid).
        The profileAcross() goes up to the box's face x = 0 on both sides (or up to the first
        face): assertHalfRing()."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 4
        block.Width = 8
        block.Height = 2 if kind == "Revolution" else 3
        x0 = -4 if kind == "Revolution" else 0
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(x0, -4, 0), FreeCAD.Rotation())
        self.Doc.recompute()
        upTo = (block, [self.wallAtXZero(block)])
        revolution = self.revolveAcross(body, kind, sideType, upTo, upToType)
        expected = 64 + 8 * math.pi if kind == "Revolution" else 96 - 8 * math.pi
        self.assertAlmostEqual(revolution.Shape.Volume, expected, places=6)
        if kind == "Revolution":
            self.assertHalfRing(revolution.Shape.cut(block.Shape))
        else:
            self.assertHalfRing(block.Shape.cut(revolution.Shape))

    def testRevolutionUpToFaceAcrossSymmetric(self):
        self.revolveUpToFaceAcross("Revolution", "Symmetric")

    def testRevolutionUpToFaceAcrossTwoSides(self):
        self.revolveUpToFaceAcross("Revolution", "Two sides")

    def testGrooveUpToFaceAcrossSymmetric(self):
        self.revolveUpToFaceAcross("Groove", "Symmetric")

    def testRevolutionUpToFirstAcrossSymmetric(self):
        self.revolveUpToFaceAcross("Revolution", "Symmetric", "UpToFirst")

    def testGrooveUpToFirstAcrossSymmetric(self):
        self.revolveUpToFaceAcross("Groove", "Symmetric", "UpToFirst")

    def testRevolutionUpToHoledFaceAcrossSymmetric(self):
        """The box of revolveUpToFaceAcross() with a window through it at y in [-2.5, -1.5],
        z in [0.5, 1.5]: its face x = 0 has a symmetric outline but not a symmetric hole, so it
        doesn't mirror onto itself. The second side goes up to the mirrored face, solid where it
        lands (the window would sit there in the face itself): assertHalfRing()."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 4
        block.Width = 8
        block.Height = 2
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-4, -4, 0), FreeCAD.Rotation())
        window = body.newObject("PartDesign::SubtractiveBox", "Window")
        window.Length = 6
        window.Width = 1
        window.Height = 1
        window.Placement = FreeCAD.Placement(FreeCAD.Vector(-5, -2.5, 0.5), FreeCAD.Rotation())
        self.Doc.recompute()
        upTo = (window, [self.wallAtXZero(window)])
        revolution = self.revolveAcross(body, "Revolution", "Symmetric", upTo)
        self.assertAlmostEqual(revolution.Shape.Volume, 60 + 8 * math.pi, places=6)
        self.assertHalfRing(revolution.Shape.cut(window.Shape))

    def testRevolutionUpToDiskAcrossSymmetric(self):
        """The end disk of a cylinder along X (x in [-4, 0], radius 4 about y = 0, z = 1), across
        the profile plane: a face that mirrors onto itself, though its seam vertex at the top
        mirrors elsewhere. assertHalfRing()."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        pin = body.newObject("PartDesign::AdditiveCylinder", "Pin")
        pin.Radius = 4
        pin.Height = 4
        pin.Placement = FreeCAD.Placement(
            FreeCAD.Vector(-4, 0, 1), FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), 90)
        )
        self.Doc.recompute()
        upTo = (pin, [self.wallAtXZero(pin)])
        revolution = self.revolveAcross(body, "Revolution", "Symmetric", upTo)
        self.assertAlmostEqual(revolution.Shape.Volume, 64 * math.pi + 8 * math.pi, places=6)
        self.assertHalfRing(revolution.Shape.cut(pin.Shape))

    def pipeToolAcross(self, start, length, sideType):
        """The tool of profileAcross() up to the wall of a pipe along Y (radius 5 about x = -5,
        z = 1, y in [start, start + length]): the Revolution minus the pipe."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        pipe = body.newObject("PartDesign::AdditiveCylinder", "Pipe")
        pipe.Radius = 5
        pipe.Height = length
        pipe.Placement = FreeCAD.Placement(
            FreeCAD.Vector(-5, start, 1), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90)
        )
        self.Doc.recompute()
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(pipe.Shape.Faces)
            if isinstance(face.Surface, Part.Cylinder)
        ]
        revolution = self.revolveAcross(body, "Revolution", sideType, (pipe, [wall]))
        return revolution.Shape.cut(pipe.Shape)

    def assertMirroredPipeTool(self, start, length):
        """Symmetric up to the wall of pipeToolAcross(): the second side mirrors the first, so the
        tool is symmetric about the profile plane, twice One side's tool, and spans y in [-3, 3].
        The sweep enters the wall at x <= 0, so it isn't a half ring."""
        oneSide = self.pipeToolAcross(start, length, "One side")
        tool = self.pipeToolAcross(start, length, "Symmetric")
        mirrored = tool.mirror(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 1, 0))
        self.assertGreater(oneSide.Volume, 4 * math.pi)
        self.assertAlmostEqual(tool.Volume, 2 * oneSide.Volume, places=6)
        self.assertAlmostEqual(tool.cut(mirrored).Volume, 0, places=6)
        self.assertAlmostEqual(tool.BoundBox.YMin, -3, places=6)
        self.assertAlmostEqual(tool.BoundBox.YMax, 3, places=6)

    def testRevolutionUpToPipeWallAcrossSymmetric(self):
        """A pipe y in [-5, 5]: a curved face that mirrors onto itself, though its axis mirrors
        to -Y."""
        self.assertMirroredPipeTool(-5, 10)

    def testRevolutionUpToLongerPipeWallAcrossSymmetric(self):
        """A pipe longer on one side of the profile plane, y in [-5, 3] or [-1, 5]: its wall
        crosses the plane and shares its surface with its image, but not its points. The second
        side lost its tool silently (the first) or failed (the second); it goes up to the whole
        cylinder now (ops#272)."""
        for start, length in ((-5, 8), (-1, 6)):
            with self.subTest(start=start):
                self.assertMirroredPipeTool(start, length)

    def testRevolutionUpToDatumAcrossSymmetric(self):
        """The origin YZ plane, unbounded, across the profile plane, as the up-to face of the
        first feature: assertHalfRing()."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        [yz] = [f for f in body.Origin.OriginFeatures if f.Role == "YZ_Plane"]
        revolution = self.revolveAcross(body, "Revolution", "Symmetric", (yz, [""]))
        self.assertHalfRing(revolution.Shape)

    def ringSector(self, start, span):
        """The sweep of profileAcross() from `start` degrees about Z over `span` degrees: the ring
        r in [1, 3], z in [0, 2], 8 per radian."""
        up = FreeCAD.Vector(0, 0, 1)
        sector = Part.makeCylinder(3, 2, FreeCAD.Vector(), up, span).cut(
            Part.makeCylinder(1, 2, FreeCAD.Vector(), up, span)
        )
        sector.rotate(FreeCAD.Vector(), up, start)
        return sector

    def assertSameSolid(self, shape, expected, delta=1e-6):
        self.assertAlmostEqual(shape.Volume, expected.Volume, delta=delta)
        self.assertAlmostEqual(shape.cut(expected).Volume, 0, delta=delta)
        self.assertAlmostEqual(expected.cut(shape).Volume, 0, delta=delta)

    def revolveUpToTurnedWallAcross(self, kind, degrees, delta=1e-6):
        """The box of revolveUpToFaceAcross() turned about the axis by `degrees`: its face through
        the axis crosses the profile plane and isn't symmetric about it, so its image crosses it
        there. BRepFeat then lost the second side silently, at any angle (ops#272). Both sides
        turn 90 + degrees, the second up to the image's plane: the sweep is the ring from
        -(90 + degrees) to 90 + degrees, added to or cut from the box."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 4
        block.Width = 8
        block.Height = 2 if kind == "Revolution" else 3
        x0 = -4 if kind == "Revolution" else 0
        turn = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), degrees)
        block.Placement = FreeCAD.Placement(turn.multVec(FreeCAD.Vector(x0, -4, 0)), turn)
        self.Doc.recompute()
        normal = turn.multVec(FreeCAD.Vector(1, 0, 0))
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(block.Shape.Faces)
            if abs(abs(face.normalAt(0, 0).dot(normal)) - 1) < 1e-9
            and abs(face.CenterOfMass.dot(normal)) < 1e-6
        ]
        revolution = self.revolveAcross(body, kind, "Symmetric", (block, [wall]))
        sweep = self.ringSector(-90 - degrees, 180 + 2 * degrees)
        if kind == "Revolution":
            self.assertSameSolid(revolution.Shape, block.Shape.fuse(sweep), delta)
        else:
            self.assertSameSolid(revolution.Shape, block.Shape.cut(sweep), delta)

    def testRevolutionUpToTurnedWallAcrossSymmetric(self):
        self.revolveUpToTurnedWallAcross("Revolution", 20)

    def testGrooveUpToTurnedWallAcrossSymmetric(self):
        self.revolveUpToTurnedWallAcross("Groove", 20)

    def testRevolutionUpToNearlySymmetricWallAcrossSymmetric(self):
        """Turned by 1e-5 and 1e-3 degrees: the wall's far end lies 7e-7 and 7e-5 off its image,
        too far to count as the same face (ops#272, the PR 239 review's L1). The results agree
        with the expected sweep to within the wall's offset over its area (8 * 7e-7)."""
        for kind in ("Revolution", "Groove"):
            for degrees in (1e-5, 1e-3):
                with self.subTest(kind=kind, degrees=degrees):
                    self.revolveUpToTurnedWallAcross(kind, degrees, delta=1e-5)

    def testRevolutionUpToShortWallAcrossSymmetric(self):
        """The box x in [-4, 0], y in [-4, 1]: its face x = 0 crosses the profile plane, but the
        first side meets the plane x = 0 at y = r in [1, 3], beyond the face, and only meets the
        face itself half a turn later. The image's whole plane would stop the second side a
        quarter turn out, so the feature fails with an error instead (ops#272)."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 4
        block.Width = 5
        block.Height = 2
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-4, -4, 0), FreeCAD.Rotation())
        self.Doc.recompute()
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        sketch = self.profileAcross(body)
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.SideType = "Symmetric"
        revolution.Type = "UpToFace"
        revolution.UpToFace = (block, [self.wallAtXZero(block)])
        self.Doc.recompute()
        self.assertFalse(revolution.isValid())
        self.assertIn("Use Two sides", revolution.getStatusString())

    def testRevolutionUpToPartFaceSymmetricFirstSolid(self):
        """The bounded face y in [0.5, 4] of revolveUpToWall(), on the plane x = 0 through the
        axis, on one side of the profile plane: its image shares its plane, so the second side
        goes up to the whole plane, through the box BRepFeat gets as its base (ops#272)."""
        revolution = self.revolveUpToWall("Symmetric", core=False, wall="part")
        self.assertSameSolid(revolution.Shape, self.ringSector(-90, 180))

    def testRevolutionUpToLastAcrossSymmetric(self):
        self.revolveUpToFaceAcross("Revolution", "Symmetric", "UpToLast")

    def testGrooveUpToHoledFaceAcrossSymmetric(self):
        """The Groove of testRevolutionUpToHoledFaceAcrossSymmetric(): the box x in [0, 4],
        y in [-4, 4], z in [0, 3] with the window through it at y in [-2.5, -1.5],
        z in [0.5, 1.5]. The groove cuts the half ring from -90 to 90 degrees (ops#272)."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 4
        block.Width = 8
        block.Height = 3
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(0, -4, 0), FreeCAD.Rotation())
        window = body.newObject("PartDesign::SubtractiveBox", "Window")
        window.Length = 6
        window.Width = 1
        window.Height = 1
        window.Placement = FreeCAD.Placement(FreeCAD.Vector(-1, -2.5, 0.5), FreeCAD.Rotation())
        self.Doc.recompute()
        upTo = (window, [self.wallAtXZero(window)])
        groove = self.revolveAcross(body, "Groove", "Symmetric", upTo)
        self.assertSameSolid(groove.Shape, window.Shape.cut(self.ringSector(-90, 180)))

    def testRevolutionUpToPlaneThroughProfileSymmetric(self):
        """The face x = 2 of the box x in [2, 6], y in [-4, 4], z in [0, 2], symmetric about the
        profile plane and across the profile itself (x in [1, 3]): Symmetric passes the face
        itself to both sides, as Two sides does, and gives the same result (ops#272). Both fail
        with an error, since the face cuts through the profile (ops#289)."""
        results = {}
        for sideType in ("Two sides", "Symmetric"):
            body = self.Doc.addObject("PartDesign::Body", "Body")
            block = body.newObject("PartDesign::AdditiveBox", "Block")
            block.Length = 4
            block.Width = 8
            block.Height = 2
            block.Placement = FreeCAD.Placement(FreeCAD.Vector(2, -4, 0), FreeCAD.Rotation())
            self.Doc.recompute()
            [face] = [
                "Face%d" % (i + 1)
                for i, f in enumerate(block.Shape.Faces)
                if abs(f.BoundBox.XMin - 2) < 1e-9 and abs(f.BoundBox.XMax - 2) < 1e-9
            ]
            revolution = body.newObject("PartDesign::Revolution", "Revolution")
            sketch = self.profileAcross(body)
            revolution.Profile = sketch
            revolution.ReferenceAxis = (sketch, ["V_Axis"])
            revolution.SideType = sideType
            revolution.Type = "UpToFace"
            revolution.UpToFace = (block, [face])
            if sideType == "Two sides":
                revolution.Type2 = "UpToFace"
                revolution.UpToFace2 = (block, [face])
            self.Doc.recompute()
            results[sideType] = (revolution.isValid(), revolution.Shape)
        self.assertEqual(results["Symmetric"][0], results["Two sides"][0])
        if results["Two sides"][0]:
            self.assertSameSolid(results["Symmetric"][1], results["Two sides"][1])

    def assertSymmetricFails(self, body, upTo, kind="Revolution"):
        """A `kind` of profileAcross() Symmetric up to `upTo` fails with an error that names Two
        sides."""
        revolution = body.newObject("PartDesign::" + kind, kind)
        sketch = self.profileAcross(body)
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.SideType = "Symmetric"
        revolution.Type = "UpToFace"
        revolution.UpToFace = upTo
        self.Doc.recompute()
        self.assertFalse(revolution.isValid())
        self.assertIn("Use Two sides", revolution.getStatusString())

    def testRevolutionUpToSplineWallAcrossSymmetric(self):
        """A Pad along Z of the region x in [-4, 0] bounded by a B-spline wall from (0, -4) to
        (0, 4) that winds across x = 0 (through (0.3, -2), (0, 0.5), (-0.3, 2)): the wall crosses
        the profile plane, and its surface (an extrusion of the spline) ends where the face ends,
        so it can't stop the second side at the wall's image. The feature fails, naming Two sides
        (the PR 268 review's High; before, "Could not revolve the sketch")."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "WallSketch")
        [xy] = [f for f in body.Origin.OriginFeatures if f.Role == "XY_Plane"]
        sketch.AttachmentSupport = (xy, [""])
        sketch.MapMode = "FlatFace"
        spline = Part.BSplineCurve()
        spline.interpolate(
            [
                FreeCAD.Vector(0, -4, 0),
                FreeCAD.Vector(0.3, -2, 0),
                FreeCAD.Vector(0, 0.5, 0),
                FreeCAD.Vector(-0.3, 2, 0),
                FreeCAD.Vector(0, 4, 0),
            ]
        )
        sketch.addGeometry(spline, False)
        corners = [
            FreeCAD.Vector(0, 4, 0),
            FreeCAD.Vector(-4, 4, 0),
            FreeCAD.Vector(-4, -4, 0),
            FreeCAD.Vector(0, -4, 0),
        ]
        for start, end in zip(corners, corners[1:]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sketch
        pad.Length = 2
        self.Doc.recompute()
        self.assertTrue(pad.isValid(), pad.getStatusString())
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(pad.Shape.Faces)
            if not isinstance(face.Surface, Part.Plane)
        ]
        self.assertSymmetricFails(body, (pad, [wall]))

    def testRevolutionUpToSphereAcrossSymmetric(self):
        """A sphere of radius 5 about (-4.5, 1, 1), across the profile plane, not symmetric about
        it: its whole surface as the second side's face gave less than the mirror of the first
        side (tool 14.71 instead of 22.43), silently (the PR 268 review's High, sphere probed).
        The feature fails, naming Two sides."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        ball = body.newObject("PartDesign::AdditiveSphere", "Ball")
        ball.Radius = 5
        ball.Placement = FreeCAD.Placement(FreeCAD.Vector(-4.5, 1, 1), FreeCAD.Rotation())
        self.Doc.recompute()
        self.assertSymmetricFails(body, (ball, ["Face1"]))

    def testRevolutionUpToNotchedWallAcrossSymmetric(self):
        """The box of revolveUpToFaceAcross() with a small window through it at y in [1.7, 1.95],
        z in [0.75, 0.95], on the first side's half of its face x = 0: the first side's sweep
        passes through it, so the face's whole plane would not stop the second side where the
        first one's mirror ends. The feature was valid with the two sides unequal, silently (the
        PR 268 review's M2: the old check sampled points the window missed). It failed naming
        Two sides; the first side's points that turn through the window meet the wall's other
        half later, so it now fails earlier, at the first side's check of the gaps it crosses
        before the face (the PR 273 verification's item 2)."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 4
        block.Width = 8
        block.Height = 2
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-4, -4, 0), FreeCAD.Rotation())
        window = body.newObject("PartDesign::SubtractiveBox", "Window")
        window.Length = 6
        window.Width = 0.25
        window.Height = 0.2
        window.Placement = FreeCAD.Placement(FreeCAD.Vector(-5, 1.7, 0.75), FreeCAD.Rotation())
        self.Doc.recompute()
        revolution = self.revolveProfileUpTo(
            body, "Revolution", "Symmetric", (window, [self.wallAtXZero(window)])
        )
        self.assertFalse(revolution.isValid())
        self.assertIn("passes through a gap in the up-to face", revolution.getStatusString())

    def trimmedTubeWall(self, trimmed):
        """The part of the tube of radius 2 about the vertical line x = -1, y = 1.5 from 60 to
        300 degrees about it, z in [-1, 3], as a face of a Part::Feature, on a trimmed cylinder
        (Geom_RectangularTrimmedSurface, as STEP files can give) or on the cylinder itself. The
        BREP text gets the trimmed surface: FreeCAD's Python makes faces on the basis surface."""
        cylinder = Part.Cylinder()
        cylinder.Center = FreeCAD.Vector(-1, 1.5, -1)
        cylinder.Radius = 2
        first, last = math.radians(60), math.radians(300)
        text = cylinder.toShape(first, last, 0, 4).exportBrepToString()
        record = "2 -1 1.5 -1 0 0 1 1 0 0 0 1 0 2"
        self.assertEqual(text.count(record), 1)
        if trimmed:
            # 10: Geom_RectangularTrimmedSurface, its bounds, then its basis surface.
            text = text.replace(record, "10 %.17g %.17g 0 4\n%s" % (first, last, record))
        shape = Part.Shape()
        shape.importBrepFromString(text)
        self.assertEqual("\n10 " in shape.exportBrepToString(), trimmed)
        wall = self.Doc.addObject("Part::Feature", "TubeWall")
        wall.Shape = shape.Faces[0]
        return wall

    def testRevolutionUpToTrimmedCylinderAcrossSymmetric(self):
        """trimmedTubeWall(): the profile's path first crosses the tube outside the face (at
        about 6 to 48 degrees about the tube's line, or 334 at radius 1), then meets the face; the
        face crosses the profile plane (at x = -2.32). The whole tube would stop the second side
        at the first crossing's mirror, short of the first side's. The old check intersected
        the trimmed surface, which ends where the face does, so it missed the first crossing: the
        two sides were unequal, silently (the PR 268 review's M1). Both faces fail, naming Two
        sides."""
        for trimmed in (False, True):
            with self.subTest(trimmed=trimmed):
                wall = self.trimmedTubeWall(trimmed)
                body = self.Doc.addObject("PartDesign::Body", "Body")
                self.assertSymmetricFails(body, (wall, ["Face1"]))

    def secondCapTopEdge(self, shape, degrees):
        """The top edge (z = 2) of the second side's end cap, on the ray at -(90 + degrees)."""
        angle = math.radians(-90 - degrees)
        ray = FreeCAD.Vector(math.cos(angle), math.sin(angle), 0)
        [edge] = [
            "Edge%d" % (i + 1)
            for i, edge in enumerate(shape.Edges)
            if isinstance(edge.Curve, Part.Line)
            and (edge.CenterOfMass - ray * 2 - FreeCAD.Vector(0, 0, 2)).Length < 1e-6
        ]
        return edge

    def assertFilletAlong(self, fillet, degrees):
        """The fillet's round face runs along the ray at -(90 + degrees)."""
        angle = math.radians(-90 - degrees)
        ray = FreeCAD.Vector(math.cos(angle), math.sin(angle), 0)
        rounds = [
            face
            for face in fillet.Shape.Faces
            if isinstance(face.Surface, Part.Cylinder) and abs(face.Surface.Radius - 0.1) < 1e-6
        ]
        self.assertEqual(len(rounds), 1)
        self.assertAlmostEqual(abs(rounds[0].Surface.Axis.dot(ray)), 1, places=6)

    def testRevolutionUpToTurnedWallSecondCapFillet(self):
        """A plate x in [-0.1, 0], y in [-4, 4], z in [0, 2] turned 10 degrees about Z; Symmetric
        up to its face through the axis: the second side goes up to the image's whole plane and
        ends at -100 degrees, outside the plate, in an end cap. A fillet on the top edge of that
        cap follows it when the plate turns to 20 degrees (-110): the cap keeps its names from
        the profile on the whole-plane route (the PR 268 review's L3)."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        plate = body.newObject("PartDesign::AdditiveBox", "Plate")
        plate.Length = 0.1
        plate.Width = 8
        plate.Height = 2

        def turn(degrees):
            rotation = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), degrees)
            plate.Placement = FreeCAD.Placement(
                rotation.multVec(FreeCAD.Vector(-0.1, -4, 0)), rotation
            )
            self.Doc.recompute()
            normal = rotation.multVec(FreeCAD.Vector(1, 0, 0))
            [wall] = [
                "Face%d" % (i + 1)
                for i, face in enumerate(plate.Shape.Faces)
                if abs(abs(face.normalAt(0, 0).dot(normal)) - 1) < 1e-9
                and abs(face.CenterOfMass.dot(normal)) < 1e-6
            ]
            return wall

        revolution = self.revolveAcross(body, "Revolution", "Symmetric", (plate, [turn(10)]))
        self.assertSameSolid(revolution.Shape, plate.Shape.fuse(self.ringSector(-100, 200)))
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (revolution, [self.secondCapTopEdge(revolution.Shape, 10)])
        fillet.Radius = 0.1
        self.Doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertFilletAlong(fillet, 10)
        self.assertEqual(turn(20), revolution.UpToFace[1][0])
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertSameSolid(revolution.Shape, plate.Shape.fuse(self.ringSector(-110, 220)))
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertFilletAlong(fillet, 20)

    def slantedWallBase(self, body, kind):
        """A Pad of a polygon on XY with a slanted wall on the plane x - 0.5 y = -1, from
        (-3.5, -5) to (-0.75, 0.5), across the profile plane. Revolution (height 2): the region A
        left of the wall below y = 0.5, joined to B, x in [-5, 0.5], y in [0.5, 4] (the PR 268
        verification's High). Groove (height 3): the region right of the wall below y = 0.5, up
        to x = 4, which holds the profile. Returns the Pad and the wall's name."""
        sketch = body.newObject("Sketcher::SketchObject", "BaseSketch")
        [xy] = [f for f in body.Origin.OriginFeatures if f.Role == "XY_Plane"]
        sketch.AttachmentSupport = (xy, [""])
        sketch.MapMode = "FlatFace"
        if kind == "Revolution":
            corners = [(-5, -5), (-3.5, -5), (-0.75, 0.5), (0.5, 0.5), (0.5, 4), (-5, 4)]
        else:
            corners = [(-3.5, -5), (4, -5), (4, 0.5), (-0.75, 0.5)]
        points = [FreeCAD.Vector(x, y, 0) for x, y in corners]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sketch
        pad.Length = 2 if kind == "Revolution" else 3
        self.Doc.recompute()
        self.assertTrue(pad.isValid(), pad.getStatusString())
        normal = FreeCAD.Vector(1, -0.5, 0).normalize()
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(pad.Shape.Faces)
            if isinstance(face.Surface, Part.Plane)
            and abs(abs(face.normalAt(0, 0).dot(normal)) - 1) < 1e-9
        ]
        return pad, wall

    def testRevolutionUpToSlantedWallThroughBaseSymmetric(self):
        """slantedWallBase(): the first side passes the wall's plane at y >= 0.8, inside B, and
        meets the wall itself at about 180 to 226 degrees. The tools up to the wall and up to its
        whole plane are the same, since what lies between is base; the second side stopped at
        the mirror of the plane's first hit (-81 to -127 degrees), and the result lacked 7.42
        that the mirror of the first side holds, silently (the PR 268 verification's High). It
        fails now, naming Two sides. So does a Groove whose first side runs through empty space
        there (the base right of the wall): its second side left material that the mirror of
        the first side removes."""
        for kind in ("Revolution", "Groove"):
            with self.subTest(kind=kind):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                pad, wall = self.slantedWallBase(body, kind)
                self.assertSymmetricFails(body, (pad, [wall]), kind=kind)

    def coneToolAcross(self, sideType):
        """The tool of profileAcross() up to the wall of a cone along Y, radius 4 at y = -5 to 6
        at y = 5 about x = -5, z = 1 (5 at the profile plane, which its wall crosses at x = 0):
        the Revolution minus the cone."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        cone = body.newObject("PartDesign::AdditiveCone", "Cone")
        cone.Radius1 = 4
        cone.Radius2 = 6
        cone.Height = 10
        cone.Placement = FreeCAD.Placement(
            FreeCAD.Vector(-5, -5, 1), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90)
        )
        self.Doc.recompute()
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(cone.Shape.Faces)
            if isinstance(face.Surface, Part.Cone)
        ]
        revolution = self.revolveAcross(body, "Revolution", sideType, (cone, [wall]))
        return revolution.Shape.cut(cone.Shape)

    def testRevolutionUpToConeWallAcrossSymmetric(self):
        """A cone wall across the profile plane, not symmetric about it: the second side goes up
        to the image's whole cone. The image cone is wider on the second side than the cone
        itself, so the tool is the first side's sweep and its mirror: symmetric about the profile
        plane, twice One side's tool."""
        oneSide = self.coneToolAcross("One side")
        tool = self.coneToolAcross("Symmetric")
        mirrored = tool.mirror(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 1, 0))
        self.assertGreater(oneSide.Volume, 2 * math.pi)
        self.assertAlmostEqual(tool.Volume, 2 * oneSide.Volume, places=6)
        self.assertAlmostEqual(tool.cut(mirrored).Volume, 0, places=6)

    def grooveToolInCylinder(self, sideType):
        """The volume a Groove of profileAcross() removes from a cylinder along Y, radius 5 about
        x = 5, z = 1, y in [-5, 4] (it holds the profile), up to its wall: longer on one side
        of the profile plane, so the wall crosses the plane and isn't symmetric about it."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        drum = body.newObject("PartDesign::AdditiveCylinder", "Drum")
        drum.Radius = 5
        drum.Height = 9
        drum.Placement = FreeCAD.Placement(
            FreeCAD.Vector(5, -5, 1), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90)
        )
        self.Doc.recompute()
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(drum.Shape.Faces)
            if isinstance(face.Surface, Part.Cylinder)
        ]
        groove = self.revolveAcross(body, "Groove", sideType, (drum, [wall]))
        return drum.Shape.cut(groove.Shape)

    def testGrooveUpToCylinderWallAcrossSymmetric(self):
        """The Groove on the whole-cylinder route: the second side goes up to the image's whole
        cylinder (the cylinder itself, mirrored), so the removed volume is symmetric about the
        profile plane, twice One side's."""
        oneSide = self.grooveToolInCylinder("One side")
        removed = self.grooveToolInCylinder("Symmetric")
        mirrored = removed.mirror(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 1, 0))
        self.assertGreater(oneSide.Volume, 2 * math.pi)
        # The booleans on the drum's curved wall leave about 7e-7 of noise.
        self.assertAlmostEqual(removed.Volume, 2 * oneSide.Volume, delta=1e-5)
        self.assertAlmostEqual(removed.cut(mirrored).Volume, 0, delta=1e-5)

    def testRevolutionOfThinRingUpToTurnedWallAcrossSymmetric(self):
        """A thin ring profile on XZ, the circles of radius 0.9 and 0.72 about x = 2, z = 1,
        revolved Symmetric up to the box wall of revolveUpToTurnedWallAcross() turned by 20
        degrees. The first side's sweep ends in a ring on the wall whose hole holds the 3 x 3
        grid of points the check sampled inside the ring's bounds (wall under 0.29 of the
        radius), so the end face was skipped rather than checked: here the feature failed,
        naming Two sides; with a second end piece it could pass with side 2 wrong (the PR 268
        round 2 verification's finding 1). The end face is now judged by its edges too: the
        result is the box and the tube from -110 to 110 degrees, hollow inside."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 4
        block.Width = 8
        block.Height = 2
        degrees = 20
        turn = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), degrees)
        block.Placement = FreeCAD.Placement(turn.multVec(FreeCAD.Vector(-4, -4, 0)), turn)
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        for radius in (0.9, 0.72):
            sketch.addGeometry(
                Part.Circle(FreeCAD.Vector(2, 1, 0), FreeCAD.Vector(0, 0, 1), radius), False
            )
        self.Doc.recompute()
        normal = turn.multVec(FreeCAD.Vector(1, 0, 0))
        [wall] = [
            "Face%d" % (i + 1)
            for i, face in enumerate(block.Shape.Faces)
            if abs(abs(face.normalAt(0, 0).dot(normal)) - 1) < 1e-9
            and abs(face.CenterOfMass.dot(normal)) < 1e-6
        ]
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.SideType = "Symmetric"
        revolution.Type = "UpToFace"
        revolution.UpToFace = (block, [wall])
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        ring = Part.Face(
            [
                Part.Wire(
                    Part.Circle(FreeCAD.Vector(2, 0, 1), FreeCAD.Vector(0, 1, 0), radius).toShape()
                )
                for radius in (0.9, 0.72)
            ]
        )
        up = FreeCAD.Vector(0, 0, 1)
        tube = ring.revolve(FreeCAD.Vector(), up, 180 + 2 * degrees)
        tube.rotate(FreeCAD.Vector(), up, -90 - degrees)
        self.assertGreater(tube.Volume, 2.5)
        self.assertSameSolid(revolution.Shape, block.Shape.fuse(tube))

    def testRevolutionUpToFaceThroughProfile(self):
        """The face x = 2 of the box x in [2, 6], y in [-4, 4], z in [0, 2] cuts through the
        profile x in [1, 3]: its points at radius < 2 never meet the plane, those beyond it at
        once. The Revolution or Groove up to it fails with an error, on one side, two sides and
        Symmetric; before, it was valid and added or removed nothing (ops#289). So does the
        unbounded plane x = 2 (a datum plane)."""
        for kind in ("Revolution", "Groove"):
            for sideType in ("One side", "Two sides", "Symmetric"):
                for datum in (False, True):
                    with self.subTest(kind=kind, sideType=sideType, datum=datum):
                        body = self.Doc.addObject("PartDesign::Body", "Body")
                        block = body.newObject("PartDesign::AdditiveBox", "Block")
                        block.Length = 4
                        block.Width = 8
                        block.Height = 2
                        block.Placement = FreeCAD.Placement(
                            FreeCAD.Vector(2, -4, 0), FreeCAD.Rotation()
                        )
                        self.Doc.recompute()
                        if datum:
                            plane = body.newObject("PartDesign::Plane", "Wall")
                            plane.MapMode = "Deactivated"
                            plane.Placement = FreeCAD.Placement(
                                FreeCAD.Vector(2, 0, 0),
                                FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), 90),
                            )
                            upTo = (plane, [""])
                        else:
                            [face] = [
                                "Face%d" % (i + 1)
                                for i, f in enumerate(block.Shape.Faces)
                                if abs(f.BoundBox.XMin - 2) < 1e-9
                                and abs(f.BoundBox.XMax - 2) < 1e-9
                            ]
                            upTo = (block, [face])
                        revolution = body.newObject("PartDesign::" + kind, kind)
                        sketch = self.profileAcross(body)
                        revolution.Profile = sketch
                        revolution.ReferenceAxis = (sketch, ["V_Axis"])
                        revolution.SideType = sideType
                        revolution.Type = "UpToFace"
                        revolution.UpToFace = upTo
                        if sideType == "Two sides":
                            revolution.Type2 = "UpToFace"
                            revolution.UpToFace2 = upTo
                        self.Doc.recompute()
                        self.assertFalse(revolution.isValid())
                        self.assertIn("cuts through the profile", revolution.getStatusString())

    def testRevolutionUpToInfiniteCylinderThroughProfile(self):
        """The whole cylinder of radius 1 about the line along Y through x = 2, z = 1 (a face with
        no boundary) cuts through the profile x in [1, 3], z in [0, 2]: the circle where it
        crosses the profile plane lies inside the profile. Its unbounded surface went unchecked
        (the PR 273 review's M2); now the Revolution or Groove up to it fails with an error."""
        cylinder = Part.Cylinder()
        cylinder.Radius = 1
        cylinder.Center = FreeCAD.Vector(2, 0, 1)
        cylinder.Axis = FreeCAD.Vector(0, 1, 0)
        wall = self.Doc.addObject("Part::Feature", "WallFace")
        wall.Shape = Part.Face(cylinder)
        for kind in ("Revolution", "Groove"):
            for sideType in ("One side", "Two sides"):
                with self.subTest(kind=kind, sideType=sideType):
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    if kind == "Groove":
                        block = body.newObject("PartDesign::AdditiveBox", "Block")
                        block.Length = 8
                        block.Width = 8
                        block.Height = 4
                        block.Placement = FreeCAD.Placement(
                            FreeCAD.Vector(-4, -4, -1), FreeCAD.Rotation()
                        )
                    revolution = body.newObject("PartDesign::" + kind, kind)
                    sketch = self.profileAcross(body)
                    revolution.Profile = sketch
                    revolution.ReferenceAxis = (sketch, ["V_Axis"])
                    revolution.SideType = sideType
                    revolution.Type = "UpToFace"
                    revolution.UpToFace = (wall, ["Face1"])
                    if sideType == "Two sides":
                        revolution.Type2 = "UpToFace"
                        revolution.UpToFace2 = (wall, ["Face1"])
                    self.Doc.recompute()
                    self.assertFalse(revolution.isValid())
                    self.assertIn("cuts through the profile", revolution.getStatusString())

    def testRevolutionUpToFaceAlongBulgingProfileEdge(self):
        """The profile x in [3, 5], z in [0, 2] on XZ about Z, whose edge on x = 3 is a B-spline
        that bulges in to x = 2.5 over a short range of z and leaves the line tangentially; the
        up-to face the plane x + y = 3, whose trace in the profile's plane is the line x = 3:
        along the edge, and inside the profile where the edge bulges. Every point of the profile
        meets the plane as it turns. The face cuts through the profile, and the Revolution or
        Groove fails with that error. Before (ops#293 round 1), with the bulge over z in
        [0.65, 0.85] the section with the profile was one line along the whole edge, and neither
        its three points (z = 0.5, 1, 1.5) nor the middle of its common with the profile were
        inside: the feature was valid. With the bulge over z in [1.15, 1.35] the section was
        empty, and the check passed it too. Without the bulge the feature is valid: the face then
        only touches the profile."""
        normal = FreeCAD.Vector(1, 1, 0).normalize()
        along = FreeCAD.Vector(-1, 1, 0).normalize()
        up = FreeCAD.Vector(0, 0, 1)
        corners = [
            FreeCAD.Vector(3, 0, 0) + along * (12 * a) + up * (12 * b)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        self.assertAlmostEqual(corners[0].dot(normal), 3 / math.sqrt(2))
        wall = self.Doc.addObject("Part::Feature", "WallFace")
        wall.Shape = Part.Face(Part.makePolygon(corners + corners[:1]))
        for bulge in ((0.65, 0.85), (1.15, 1.35), None):
            for kind in ("Revolution", "Groove"):
                for reversed_ in (False, True):
                    with self.subTest(bulge=bulge, kind=kind, reversed=reversed_):
                        body = self.Doc.addObject("PartDesign::Body", "Body")
                        if kind == "Groove":
                            block = body.newObject("PartDesign::AdditiveBox", "Block")
                            block.Length = 16
                            block.Width = 16
                            block.Height = 4
                            block.Placement = FreeCAD.Placement(
                                FreeCAD.Vector(-8, -8, -1), FreeCAD.Rotation()
                            )
                        sketch = body.newObject("Sketcher::SketchObject", "Profile")
                        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
                        sketch.AttachmentSupport = (xz, [""])
                        sketch.MapMode = "FlatFace"
                        # Poles on x = 3 every 0.05 in z, those in the bulge at x = 2.5: the cubic
                        # B-spline is on the line wherever only poles on it are active.
                        poles = []
                        for i in range(41):
                            z = i / 20
                            inBulge = bulge is not None and bulge[0] <= z <= bulge[1]
                            poles.append(FreeCAD.Vector(2.5 if inBulge else 3, z, 0))
                        edge = Part.BSplineCurve()
                        edge.buildFromPoles(poles, False, 3)
                        sketch.addGeometry(edge, False)
                        for start, end in (((3, 2), (5, 2)), ((5, 2), (5, 0)), ((5, 0), (3, 0))):
                            sketch.addGeometry(
                                Part.LineSegment(
                                    FreeCAD.Vector(*start, 0), FreeCAD.Vector(*end, 0)
                                ),
                                False,
                            )
                        revolution = body.newObject("PartDesign::" + kind, kind)
                        revolution.Profile = sketch
                        revolution.ReferenceAxis = (sketch, ["V_Axis"])
                        revolution.Type = "UpToFace"
                        revolution.UpToFace = (wall, ["Face1"])
                        revolution.Reversed = reversed_
                        self.Doc.recompute()
                        if bulge is None:
                            self.assertTrue(revolution.isValid(), revolution.getStatusString())
                        else:
                            self.assertFalse(revolution.isValid())
                            self.assertIn("cuts through the profile", revolution.getStatusString())

    def flushProfileFeature(self, kind, xs, reversed_=False, wallTolerance=None):
        """A `kind` (a Revolution, or a Groove of the box x, y in [-8, 8], z in [-1, 3]) up to the
        plane x + y = 3, of tolerance `wallTolerance` if given, whose trace in XZ is the line
        x = 3. The profile on XZ about Z: the cubic B-spline with poles at x = xs[i], z = i / 20
        (41 of them; it is on a line wherever only poles on it are active), closed through (5, 2)
        and (5, 0). Returns the feature and the sketch, recomputed."""
        normal = FreeCAD.Vector(1, 1, 0).normalize()
        along = FreeCAD.Vector(-1, 1, 0).normalize()
        up = FreeCAD.Vector(0, 0, 1)
        corners = [
            FreeCAD.Vector(3, 0, 0) + along * (12 * a) + up * (12 * b)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        self.assertAlmostEqual(corners[0].dot(normal), 3 / math.sqrt(2))
        wallShape = Part.Face(Part.makePolygon(corners + corners[:1]))
        if wallTolerance is not None:
            wallShape.fixTolerance(wallTolerance)
        wall = self.Doc.addObject("Part::Feature", "WallFace")
        wall.Shape = wallShape
        body = self.Doc.addObject("PartDesign::Body", "Body")
        if kind == "Groove":
            block = body.newObject("PartDesign::AdditiveBox", "Block")
            block.Length = 16
            block.Width = 16
            block.Height = 4
            block.Placement = FreeCAD.Placement(FreeCAD.Vector(-8, -8, -1), FreeCAD.Rotation())
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        edge = Part.BSplineCurve()
        edge.buildFromPoles([FreeCAD.Vector(x, i / 20, 0) for i, x in enumerate(xs)], False, 3)
        sketch.addGeometry(edge, False)
        for start, end in (((xs[-1], 2), (5, 2)), ((5, 2), (5, 0)), ((5, 0), (xs[0], 0))):
            sketch.addGeometry(
                Part.LineSegment(FreeCAD.Vector(*start, 0), FreeCAD.Vector(*end, 0)), False
            )
        feature = body.newObject("PartDesign::" + kind, kind)
        feature.Profile = sketch
        feature.ReferenceAxis = (sketch, ["V_Axis"])
        feature.Type = "UpToFace"
        feature.UpToFace = (wall, ["Face1"])
        feature.Reversed = reversed_
        self.Doc.recompute()
        return feature, sketch

    def assertFlushFirstContact(self, feature, sketch, kind, reversed_):
        """`feature` of flushProfileFeature() is valid, one solid, and holds the points of the
        profile turned 0.95 of the angle after which they meet the plane x + y = 3, and not those
        turned 1.05 (a Groove the reverse): pi / 4 + acos(3 / (r sqrt 2)) at radius r towards +Y,
        acos(3 / (r sqrt 2)) - pi / 4 Reversed."""
        self.assertTrue(feature.isValid(), feature.getStatusString())
        shape = feature.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        profile = Part.Face(sketch.Shape.Wires[0])
        sign = -1 if reversed_ else 1
        for i in range(12):
            for j in range(12):
                # Off the grid of the poles, whose points lie on the edge
                point = FreeCAD.Vector(3 + (i + 0.43) / 6, 0, (j + 0.57) / 6)
                if not profile.isInside(point, 1e-9, False):
                    continue
                radius = point.x
                meet = math.acos(min(1, 3 / (radius * math.sqrt(2))))
                angle = meet - math.pi / 4 if reversed_ else meet + math.pi / 4
                if angle < 0.05:
                    continue
                for fraction, swept in ((0.95, True), (1.05, False)):
                    turn = sign * angle * fraction
                    turned = FreeCAD.Vector(
                        radius * math.cos(turn), radius * math.sin(turn), point.z
                    )
                    self.assertEqual(
                        shape.isInside(turned, 1e-7, True),
                        swept if kind == "Revolution" else not swept,
                        (radius, point.z, fraction),
                    )

    def testRevolutionUpToFaceFlushWithBulgingProfileEdge(self):
        """flushProfileFeature() with the edge bulging out of the profile, to x = 3.5, over z in
        [0.65, 0.85], [1.15, 1.35] or [1.6, 1.75]: the plane is flush with the edge outside the
        bulge. Each Revolution or Groove, either way, is first contact. Before (ops#338), the
        Revolution was refused one way, "the result's edges don't meet within the precision of
        the profile and the face" (the bulge at 0.65 towards +Y, at 1.15 Reversed: the boolean of
        the sweep with the plane gave an edge of tolerance 0.54 in the sketch's frame), and a
        Groove with "the result's volume is wrong" (the bulge at 1.6 towards +Y): BRepGProp's
        default integration made the tool 26.19 where it is 28.05."""
        for bulge in ((0.65, 0.85), (1.15, 1.35), (1.6, 1.75)):
            xs = [3.5 if bulge[0] <= i / 20 <= bulge[1] else 3 for i in range(41)]
            for kind in ("Revolution", "Groove"):
                for reversed_ in (False, True):
                    with self.subTest(bulge=bulge, kind=kind, reversed=reversed_):
                        feature, sketch = self.flushProfileFeature(kind, xs, reversed_)
                        self.assertFlushFirstContact(feature, sketch, kind, reversed_)

    def testRevolutionUpToLooseFaceFlushWithProfileEdge(self):
        """flushProfileFeature() up to the plane of tolerance 1e-4 or 1e-3: flush with the straight
        edge x = 3, each Revolution is first contact, either way; with the edge 0.005 past the
        plane over z in [0.65, 0.85], it fails as the face cutting through the profile. Before
        (ops#338), each failed saying part of the profile goes all the way round: the sweep
        stopped 1e-4 radians short of a whole turn, a gap of 3e-4 at the edge, which the face's
        tolerance bridged; and the check of the cut took ten times the face's tolerance, 0.01,
        as touching."""
        for tolerance in (1e-4, 1e-3):
            for reversed_ in (False, True):
                with self.subTest(tolerance=tolerance, edge="flush", reversed=reversed_):
                    feature, sketch = self.flushProfileFeature(
                        "Revolution", [3] * 41, reversed_, tolerance
                    )
                    self.assertFlushFirstContact(feature, sketch, "Revolution", reversed_)
                with self.subTest(tolerance=tolerance, edge="past", reversed=reversed_):
                    xs = [2.995 if 0.65 <= i / 20 <= 0.85 else 3 for i in range(41)]
                    feature, sketch = self.flushProfileFeature(
                        "Revolution", xs, reversed_, tolerance
                    )
                    self.assertFalse(feature.isValid())
                    self.assertIn("cuts through the profile", feature.getStatusString())

    def boxUpTo(self, body, xs, ys, zs, faceX):
        """A box x in `xs`, y in `ys`, z in `zs`, and its face on the plane x = `faceX`."""
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = xs[1] - xs[0]
        block.Width = ys[1] - ys[0]
        block.Height = zs[1] - zs[0]
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(xs[0], ys[0], zs[0]), FreeCAD.Rotation())
        self.Doc.recompute()
        [face] = [
            "Face%d" % (i + 1)
            for i, f in enumerate(block.Shape.Faces)
            if abs(f.BoundBox.XMin - faceX) < 1e-9 and abs(f.BoundBox.XMax - faceX) < 1e-9
        ]
        return block, face

    def revolveProfileUpTo(
        self, body, kind, sideType, upTo, upToType="UpToFace", reversed_=False
    ):
        """A `kind` of profileAcross() up to `upTo`, on `sideType`, recomputed."""
        revolution = body.newObject("PartDesign::" + kind, kind)
        sketch = self.profileAcross(body)
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.SideType = sideType
        revolution.Reversed = reversed_
        revolution.Type = upToType
        if upToType == "UpToFace":
            revolution.UpToFace = upTo
        if sideType == "Two sides":
            revolution.Type2 = upToType
            if upToType == "UpToFace":
                revolution.UpToFace2 = upTo
        self.Doc.recompute()
        return revolution

    def testRevolutionUpToFaceNeverMetByPartOfProfile(self):
        """Faces that only touch the profile x in [1, 3], z in [0, 2], or miss it, where its
        nearer points never reach them (the PR 273 review's M3): the face x = 3 of the box
        x in [3, 6], y in [-4, 4] (points at radius < 3 never reach the plane x = 3), and the
        face x = 2 of the box x in [2, 6], y in [1, 4] (trimmed off the profile plane: points at
        radius < sqrt(5) never reach it). Before, a Revolution added a whole ring, or 48.6, and
        a Groove removed nothing, or 1.2, with no error. Now each fails with an error, on one
        side, two sides and Symmetric."""
        cases = {"touching": ((3, 6), (-4, 4), 3), "trimmed": ((2, 6), (1, 4), 2)}
        for case, (xs, ys, faceX) in cases.items():
            for kind in ("Revolution", "Groove"):
                for sideType in ("One side", "Two sides", "Symmetric"):
                    with self.subTest(case=case, kind=kind, sideType=sideType):
                        body = self.Doc.addObject("PartDesign::Body", "Body")
                        zs = (0, 2) if kind == "Revolution" else (0, 3)
                        block, face = self.boxUpTo(body, xs, ys, zs, faceX)
                        revolution = self.revolveProfileUpTo(body, kind, sideType, (block, [face]))
                        self.assertFalse(revolution.isValid())
                        self.assertIn(
                            "never meets the up-to face", revolution.getStatusString()
                        )

    def testRevolutionUpToFaceTouchingProfileWithinReach(self):
        """The face x = 1 of the box x in [-6, 1], y in [-4, 4], z in [0, 2] touches the profile
        x in [1, 3], z in [0, 2] along its edge x = 1, from where every point reaches it: the
        point at radius r meets the plane x = 1 after the angle acos(1 / r). One side adds
        2 * the integral of r * acos(1 / r) from 1 to 3, two sides and Symmetric twice that."""

        def antiderivative(r):
            # integral of r * acos(1 / r) dr
            return r**2 / 2 * math.acos(1 / r) - math.sqrt(r**2 - 1) / 2

        added = 2 * (antiderivative(3) - antiderivative(1))
        for sideType, sides in (("One side", 1), ("Two sides", 2), ("Symmetric", 2)):
            with self.subTest(sideType=sideType):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                block, face = self.boxUpTo(body, (-6, 1), (-4, 4), (0, 2), 1)
                revolution = self.revolveProfileUpTo(body, "Revolution", sideType, (block, [face]))
                self.assertTrue(revolution.isValid(), revolution.getStatusString())
                self.assertEqual(len(revolution.Shape.Solids), 1)
                self.assertGreater(added, 8)
                self.assertAlmostEqual(revolution.Shape.Volume, 112 + sides * added, places=6)

    def revolveUpToHoledWall(self, hole, ys=(0, 4)):
        """profileAcross() revolved One side up to the face x = 0 of the box x in [-1, 0],
        y in `ys`, z in [-1, 3], with a square hole y in hole[0], z in hole[1] through it.
        Each point at radius r meets the plane x = 0 at y = r, a quarter turn on."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = 1
        block.Width = ys[1] - ys[0]
        block.Height = 4
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-1, ys[0], -1), FreeCAD.Rotation())
        (y0, y1), (z0, z1) = hole
        cut = body.newObject("PartDesign::SubtractiveBox", "Hole")
        cut.Length = 3
        cut.Width = y1 - y0
        cut.Height = z1 - z0
        cut.Placement = FreeCAD.Placement(FreeCAD.Vector(-2, y0, z0), FreeCAD.Rotation())
        self.Doc.recompute()
        [wall] = [
            "Face%d" % (i + 1)
            for i, f in enumerate(cut.Shape.Faces)
            if abs(f.BoundBox.XMin) < 1e-9 and abs(f.BoundBox.XMax) < 1e-9 and f.Area > 10
        ]
        revolution = self.revolveProfileUpTo(body, "Revolution", "One side", (cut, [wall]))
        return cut, revolution

    def testRevolutionUpToFaceWithSmallHoleInTheWay(self):
        """A 0.05 x 0.05 hole in the wall of revolveUpToHoledWall() where profile points turn
        through it: they never meet the face (BRepFeat keeps the hole; the tool was 45.5, round
        the axis, instead of the quarter ring 4 pi, with no error). Between the profile's samples
        (y in [1.75, 1.8], z in [0.4, 0.45]) the check missed it; on a sample (y in [1.65, 1.7],
        z in [0.3, 0.35]) it failed. Both fail now, with the same error."""
        for hole in (((1.75, 1.8), (0.4, 0.45)), ((1.65, 1.7), (0.3, 0.35))):
            with self.subTest(hole=hole):
                _, revolution = self.revolveUpToHoledWall(hole)
                self.assertFalse(revolution.isValid())
                self.assertIn("never meets the up-to face", revolution.getStatusString())

    def testRevolutionUpToFaceWithHolePartlyInTheWay(self):
        """A hole in the wall of revolveUpToHoledWall(), y in [1.55, 1.7], z in [1.95, 2.95],
        that the profile's band z in [0, 2] reaches only along its bottom strip: the profile
        points r in (1.55, 1.7), z in (1.95, 2) turn through it and never meet the face. No
        sample of the hole lay in the strip, and the tool was 45.5 instead of 4 pi, with no error
        (the PR 273 verification's M1). It fails now."""
        _, revolution = self.revolveUpToHoledWall(((1.55, 1.7), (1.95, 2.95)))
        self.assertFalse(revolution.isValid())
        self.assertIn("never meets the up-to face", revolution.getStatusString())

    def testRevolutionUpToFaceWithSlotInTheWay(self):
        """A slot cut into the top of the wall of revolveUpToHoledWall(), y in [1.52, 1.62], from
        z = 0.5 up through its edge z = 3: the profile points r in (1.52, 1.62), z in (0.5, 2]
        turn through it and never meet the face. It lies between the profile's samples, and the
        tool was 45.7 instead of 4 pi, with no error (ops#299, the PR 273 verification's M2).
        It fails now."""
        _, revolution = self.revolveUpToHoledWall(((1.52, 1.62), (0.5, 3.5)))
        self.assertFalse(revolution.isValid())
        self.assertIn("never meets the up-to face", revolution.getStatusString())

    def testRevolutionUpToFaceWithSlotOutOfTheWay(self):
        """A slot cut into the top of the wall of revolveUpToHoledWall() beyond the profile's
        reach (y in [3.5, 3.6], z from 0.5 up through its edge): the Revolution is valid, the box
        and the quarter ring from 0 to 90 degrees."""
        cut, revolution = self.revolveUpToHoledWall(((3.5, 3.6), (0.5, 3.5)))
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertSameSolid(revolution.Shape, cut.Shape.fuse(self.ringSector(0, 90)))

    def testRevolutionUpToTorusWithPinholeInReach(self):
        """A whole torus about the X direction through (0, 5, 0), major radius 2, minor 1.98, as
        the up-to face of the profile x in [4, 6], z in [-0.9, 1.1]. The circles about Z of
        radius about 4.98 to 5.02 near z = 0 pass through the torus's hole and never meet it.
        That region lies inside the profile, away from its edges, and between the check's
        samples, which all meet the face; the sweep up to the face then goes all the way round
        there, and the feature fails, both ways (ops#299: the never-meets check was sampled, and
        a gap in the face's reach between the samples went unnoticed)."""
        torus = self.Doc.addObject("Part::Feature", "Torus")
        torus.Shape = Part.makeTorus(
            2, 1.98, FreeCAD.Vector(0, 5, 0), FreeCAD.Vector(1, 0, 0)
        ).Faces[0]
        # The miss region holds the circle r = 5, z = 0, and lies within r in [4.9, 5.1]
        missing = Part.makeCircle(5, FreeCAD.Vector(), FreeCAD.Vector(0, 0, 1))
        self.assertGreater(missing.distToShape(torus.Shape)[0], 1e-3)
        for radius in (4.9, 5.1):
            meeting = Part.makeCircle(radius, FreeCAD.Vector(), FreeCAD.Vector(0, 0, 1))
            self.assertLess(meeting.distToShape(torus.Shape)[0], 1e-7)
        for reversed_ in (False, True):
            with self.subTest(reversed_=reversed_):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                sketch = self.rectProfile(body, 4, 6, -0.9, 1.1)
                revolution = self.revolveUpTo(
                    body, "Revolution", sketch, (torus, ["Face1"]), reversed_=reversed_
                )
                self.assertFalse(revolution.isValid())
                self.assertIn(
                    "goes all the way round without meeting it", revolution.getStatusString()
                )

    def revolveUpToLocatedCylinderWall(self, holeY):
        """profileAcross() revolved One side up to a quarter of the cylinder of radius 4 about
        the vertical line through (-4.5, 0), z in [-1, 3], from its +X side, with a hole of
        radius 0.1 along X at y = `holeY`, z = 1 through it. The wall is a Part::Feature whose
        placement lifts it by 5, so its face is located (the PR 273 verification's Low)."""
        cylinder = Part.makeCylinder(
            4, 4, FreeCAD.Vector(-4.5, 0, -6), FreeCAD.Vector(0, 0, 1), 90
        ).cut(Part.makeCylinder(0.1, 20, FreeCAD.Vector(-10, holeY, -4), FreeCAD.Vector(1, 0, 0)))
        [face] = [f for f in cylinder.Faces if abs(getattr(f.Surface, "Radius", 0) - 4) < 1e-9]
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = face
        wall.Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, 5), FreeCAD.Rotation())
        body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Doc.recompute()
        return self.revolveProfileUpTo(body, "Revolution", "One side", (wall, ["Face1"]))

    def testRevolutionUpToLocatedCurvedFaceWithHoleOutOfTheWay(self):
        """revolveUpToLocatedCylinderWall() with the hole at y = 3.2, at radius 3.8 from the axis,
        beyond the profile's reach. The point at radius r meets the cylinder after the angle
        acos(-(r^2 + 4.25) / (9 r)), so the Revolution is 2 * the integral of r times that from 1
        to 3. The hole's check built its face on the moved surface from the face's own wire."""
        revolution = self.revolveUpToLocatedCylinderWall(3.2)
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        steps = 4000
        width = 2 / steps
        radii = [1 + (i + 0.5) * width for i in range(steps)]
        expected = 2 * width * sum(r * math.acos(-(r**2 + 4.25) / (9 * r)) for r in radii)
        self.assertAlmostEqual(revolution.Shape.Volume, expected, places=5)

    def testRevolutionUpToLocatedCurvedFaceWithHoleInTheWay(self):
        """revolveUpToLocatedCylinderWall() with the hole at y = 2.2, at radius 2.5: the profile
        points that turn through it never meet the face, and the Revolution fails."""
        revolution = self.revolveUpToLocatedCylinderWall(2.2)
        self.assertFalse(revolution.isValid())
        self.assertIn("never meets the up-to face", revolution.getStatusString())

    def testRevolutionUpToFaceWithHoleOutOfTheWay(self):
        """A hole in the wall of revolveUpToHoledWall() beyond the profile's reach (y in
        [3.5, 3.6], radius > 3): the Revolution is valid, the box and the quarter ring from 0 to
        90 degrees."""
        cut, revolution = self.revolveUpToHoledWall(((3.5, 3.6), (0.4, 0.5)))
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertSameSolid(revolution.Shape, cut.Shape.fuse(self.ringSector(0, 90)))

    def testRevolutionUpToFaceUnderProfileTopBetweenSamples(self):
        """A circle of radius 0.5 about x = 2, z = 2.52 on XZ (its arc starting at 22.5 degrees)
        revolved about Z up to the face x = 0 of the box x in [-1, 0], y in [0, 4], z in [-1, 3]:
        the circle's top, up to z = 3.02, passes over the wall and never meets the face. The
        circle's samples reach z = 2.98 at most, and the face has no gap within its own bounds,
        so the check missed it, and BRepFeat failed with only "Could not revolve the sketch!".
        The gaps now take in the face's surface as far as the profile's whole turn reaches (the
        PR 273 verification's item 1), and the Revolution fails with the check's error."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block, face = self.boxUpTo(body, (-1, 0), (0, 4), (-1, 3), 0)
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        start = math.radians(22.5)
        circle = Part.Circle(FreeCAD.Vector(2, 2.52, 0), FreeCAD.Vector(0, 0, 1), 0.5)
        sketch.addGeometry(Part.ArcOfCircle(circle, start, start + 2 * math.pi), False)
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (block, [face])
        self.Doc.recompute()
        self.assertFalse(revolution.isValid())
        self.assertIn("never meets the up-to face", revolution.getStatusString())

    def testRevolutionUpToWallThroughAxisWithHoleInTheWay(self):
        """revolveUpToHoledWall() with the wall y in [-4, 4], through the axis, and the hole
        y in [1.75, 1.8], z in [0.4, 0.45]: the profile points that turn through the hole meet
        the wall again at y = -r, so their circles do meet the face, but only after the gap. The
        tool was 29.07, where the first contact gives 12.58, with no error (the PR 273
        verification's item 2). The check now asks where each circle first meets the face, and
        the Revolution fails."""
        _, revolution = self.revolveUpToHoledWall(((1.75, 1.8), (0.4, 0.45)), ys=(-4, 4))
        self.assertFalse(revolution.isValid())
        self.assertIn("passes through a gap in the up-to face", revolution.getStatusString())

    def testRevolutionUpToWallThroughAxisWithHoleReachedLater(self):
        """revolveUpToHoledWall() with the wall y in [-4, 4], through the axis, and holes the
        profile's points reach only after they meet the wall: y in [-1.8, -1.75] (past the first
        contact, at three quarters of a turn) and y in [3.5, 3.6] (beyond their reach). The
        Revolution is valid, the box and the quarter ring from 0 to 90 degrees."""
        for hole in (((-1.8, -1.75), (0.4, 0.45)), ((3.5, 3.6), (0.4, 0.5))):
            with self.subTest(hole=hole):
                cut, revolution = self.revolveUpToHoledWall(hole, ys=(-4, 4))
                self.assertTrue(revolution.isValid(), revolution.getStatusString())
                self.assertSameSolid(revolution.Shape, cut.Shape.fuse(self.ringSector(0, 90)))

    def testRevolutionUpToWallPartlyPastItsEdge(self):
        """The square x in [1, 3], z in [0, 2] on XZ, revolved about Z up to the face x = 0,
        y in [-4, 2], z in [-1, 3]: its points at radius up to 2 meet the face a quarter turn on,
        at y = r, while those farther out pass the face's edge y = 2 and meet it only three
        quarters of a turn on, at y = -r. BRepFeat took them all three quarters of a turn round,
        12 pi instead of 9 pi by first contact, with no error (the PR 273 verification's item 6).
        The Revolution now fails."""
        points = [FreeCAD.Vector(0, y, z) for y, z in ((-4, -1), (2, -1), (2, 3), (-4, 3))]
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = Part.Face(Part.makePolygon(points + points[:1]))
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        corners = [FreeCAD.Vector(x, y, 0) for x, y in ((1, 0), (3, 0), (3, 2), (1, 2))]
        for start, end in zip(corners, corners[1:] + corners[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (wall, ["Face1"])
        self.Doc.recompute()
        self.assertFalse(revolution.isValid())
        self.assertIn("passes the edge of the up-to face", revolution.getStatusString())

    def revolveUpToHoledSphere(self, holeAt):
        """profileAcross() revolved One side up to the whole sphere of radius 3.5 about
        (0, 4, 1), with a hole of radius 0.1 along its normal at the point `holeAt` of it. The
        sphere is turned about its vertical axis so that its seam runs through the point where
        the profile's point at radius 2, z = 1 first meets it. The point at radius r and height z
        meets the sphere after the angle asin((r^2 + 3.75 + (z - 1)^2) / (8 r)), under a quarter
        turn, and leaves it again after pi less that. (Without a hole in the way BRepFeat keeps
        the part between the two crossings, 16.26 instead of 4.44: ops#293.)"""
        center = FreeCAD.Vector(0, 4, 1)
        sphere = Part.makeSphere(3.5, center)
        contact = math.asin(7.75 / 16)
        seam = math.degrees(math.atan2(2 * math.sin(contact) - 4, 2 * math.cos(contact)))
        sphere.rotate(center, FreeCAD.Vector(0, 0, 1), seam)
        normal = (holeAt - center).normalize()
        sphere = sphere.cut(Part.makeCylinder(0.1, 1, holeAt - normal * 0.5, normal))
        [face] = [f for f in sphere.Faces if f.Surface.TypeId == "Part::GeomSphere"]
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = face
        body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Doc.recompute()
        return self.revolveProfileUpTo(body, "Revolution", "One side", (wall, ["Face1"]))

    def testRevolutionUpToSphereWithHoleInTheWay(self):
        """revolveUpToHoledSphere() with the hole where the profile's point at radius 2, z = 1
        first meets the sphere, across its seam: the points that turn through it meet the sphere
        again on its far side, after the gap, and the Revolution fails (a periodic face's gaps,
        the PR 273 verification's item 8)."""
        contact = math.asin(7.75 / 16)
        holeAt = FreeCAD.Vector(2 * math.cos(contact), 2 * math.sin(contact), 1)
        revolution = self.revolveUpToHoledSphere(holeAt)
        self.assertFalse(revolution.isValid())
        self.assertIn("passes through a gap in the up-to face", revolution.getStatusString())

    def testRevolutionUpToWholeCylinderNearTheAxisThroughProfile(self):
        """A small profile x in [0.1, 0.2], z in [0, 0.1] on XZ about Z, up to the whole cylinder
        of radius 0.15 about Y through the origin, turned half a turn about Y: the cylinder
        cuts through the profile where its angle is about pi. The check's face on an unbounded
        surface cut the cylinder's angle range to [0, 2.06] (under 2 pi, the PR 273
        verification's Low), and missed the crossing."""
        cylinder = Part.Cylinder()
        cylinder.Radius = 0.15
        cylinder.Axis = FreeCAD.Vector(0, 1, 0)
        face = Part.Face(cylinder)
        face.rotate(FreeCAD.Vector(), FreeCAD.Vector(0, 1, 0), 180)
        wall = self.Doc.addObject("Part::Feature", "WallFace")
        wall.Shape = face
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(0.1, 0),
            FreeCAD.Vector(0.2, 0),
            FreeCAD.Vector(0.2, 0.1),
            FreeCAD.Vector(0.1, 0.1),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (wall, ["Face1"])
        self.Doc.recompute()
        self.assertFalse(revolution.isValid())
        self.assertIn("cuts through the profile", revolution.getStatusString())

    def testGrooveUpToFaceTouchingProfileWithinReach(self):
        """A Groove of profileAcross() inside the box x in [1, 6], y in [-4, 4], z in [-1, 3], up
        to its face x = 1, which touches the profile along its edge x = 1: each point at radius r
        meets the plane x = 1 after acos(1 / r), inside the box. It removes 2 * the integral of
        r * acos(1 / r) from 1 to 3 on one side, twice that on two sides and Symmetric."""

        def antiderivative(r):
            # integral of r * acos(1 / r) dr
            return r**2 / 2 * math.acos(1 / r) - math.sqrt(r**2 - 1) / 2

        removed = 2 * (antiderivative(3) - antiderivative(1))
        for sideType, sides in (("One side", 1), ("Two sides", 2), ("Symmetric", 2)):
            with self.subTest(sideType=sideType):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                block, face = self.boxUpTo(body, (1, 6), (-4, 4), (-1, 3), 1)
                groove = self.revolveProfileUpTo(body, "Groove", sideType, (block, [face]))
                self.assertTrue(groove.isValid(), groove.getStatusString())
                self.assertEqual(len(groove.Shape.Solids), 1)
                self.assertAlmostEqual(groove.Shape.Volume, 160 - sides * removed, places=6)

    def sweepUpToPostWall(self):
        """The sweep of profileAcross() about Z, from 0 degrees, up to the cylinder of radius 4
        about the vertical line through (-4.5, 0): the point at radius r first meets it after
        the angle acos(-(r^2 + 4.25) / (9 r)), so the sweep is 2 * the integral of r times that
        from 1 to 3 (16.54). Each circle crosses the cylinder twice."""
        steps = 4000
        width = 2 / steps
        radii = [1 + (i + 0.5) * width for i in range(steps)]
        return 2 * width * sum(r * math.acos(-(r**2 + 4.25) / (9 * r)) for r in radii)

    def testRevolutionUpToWholeCylinderBesideProfile(self):
        """profileAcross() revolved up to the side of a cylinder of radius 4 about the vertical
        line through (-4.5, 0), z in [-1, 3]: an AdditiveCylinder before the Revolution (the
        base), or the side face of a Part::Feature outside the body (no base). Without a base,
        BRepFeat kept the part of the sweep between the two crossings (17.18 instead of
        sweepUpToPostWall(), with no error; ops#293). The result gains the sweep on each side it
        turns: once for One side either way, twice for Two sides and Symmetric."""
        sweep = self.sweepUpToPostWall()
        for withBase in (True, False):
            for sideType, reversed_, sides in (
                ("One side", False, 1),
                ("One side", True, 1),
                ("Two sides", False, 2),
                ("Symmetric", False, 2),
            ):
                with self.subTest(withBase=withBase, sideType=sideType, reversed=reversed_):
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    if withBase:
                        post = body.newObject("PartDesign::AdditiveCylinder", "Post")
                        post.Radius = 4
                        post.Height = 4
                        post.Placement = FreeCAD.Placement(
                            FreeCAD.Vector(-4.5, 0, -1), FreeCAD.Rotation()
                        )
                    else:
                        post = self.Doc.addObject("Part::Feature", "Post")
                        post.Shape = Part.makeCylinder(
                            4, 4, FreeCAD.Vector(-4.5, 0, -1), FreeCAD.Vector(0, 0, 1)
                        )
                    self.Doc.recompute()
                    [side] = [
                        "Face%d" % (i + 1)
                        for i, f in enumerate(post.Shape.Faces)
                        if isinstance(f.Surface, Part.Cylinder)
                    ]
                    revolution = body.newObject("PartDesign::Revolution", "Revolution")
                    sketch = self.profileAcross(body)
                    revolution.Profile = sketch
                    revolution.ReferenceAxis = (sketch, ["V_Axis"])
                    revolution.SideType = sideType
                    revolution.Type = "UpToFace"
                    revolution.UpToFace = (post, [side])
                    if sideType == "Two sides":
                        revolution.Type2 = "UpToFace"
                        revolution.UpToFace2 = (post, [side])
                    revolution.Reversed = reversed_
                    self.Doc.recompute()
                    self.assertTrue(revolution.isValid(), revolution.getStatusString())
                    self.assertEqual(len(revolution.Shape.Solids), 1)
                    base = 64 * math.pi if withBase else 0
                    self.assertAlmostEqual(revolution.Shape.Volume, base + sides * sweep, places=5)

    def testGrooveUpToBoreWall(self):
        """The box x in [-9, 4], y in [-5, 5], z in [0, 2] with a bore of radius 4 about the
        vertical line through (-4.5, 0), and a Groove of profileAcross() up to the bore's wall:
        each side removes sweepUpToPostWall(), the ring up to where it first meets the wall
        (ops#293: BRepFeat got this one right, the check must keep it). Two sides and Symmetric
        cut off the core round the axis."""
        sweep = self.sweepUpToPostWall()
        for sideType, sides, solids in (("One side", 1, 1), ("Two sides", 2, 2), ("Symmetric", 2, 2)):
            with self.subTest(sideType=sideType):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                block = body.newObject("PartDesign::AdditiveBox", "Block")
                block.Length = 13
                block.Width = 10
                block.Height = 2
                block.Placement = FreeCAD.Placement(FreeCAD.Vector(-9, -5, 0), FreeCAD.Rotation())
                bore = body.newObject("PartDesign::SubtractiveCylinder", "Bore")
                bore.Radius = 4
                bore.Height = 4
                bore.Placement = FreeCAD.Placement(FreeCAD.Vector(-4.5, 0, -1), FreeCAD.Rotation())
                self.Doc.recompute()
                [wall] = [
                    "Face%d" % (i + 1)
                    for i, f in enumerate(bore.Shape.Faces)
                    if isinstance(f.Surface, Part.Cylinder)
                ]
                groove = self.revolveProfileUpTo(body, "Groove", sideType, (bore, [wall]))
                self.Doc.recompute()
                self.assertTrue(groove.isValid(), groove.getStatusString())
                self.assertEqual(len(groove.Shape.Solids), solids)
                self.assertAlmostEqual(
                    groove.Shape.Volume, 260 - 32 * math.pi - sides * sweep, places=5
                )

    def testGrooveUpToFaceReachedThroughEmptySpace(self):
        """The box x in [-6, 1], y in [-4, 4], z in [0, 3] and a Groove of profileAcross() up to
        its face x = 1, which touches the profile along its edge x = 1: each point reaches the
        plane x = 1 through empty space (x >= 1 on the way), so nothing is removed. One side
        removed 33.8 from the box, with no error (ops#296)."""
        for sideType in ("One side", "Two sides", "Symmetric"):
            with self.subTest(sideType=sideType):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                block, face = self.boxUpTo(body, (-6, 1), (-4, 4), (0, 3), 1)
                groove = self.revolveProfileUpTo(body, "Groove", sideType, (block, [face]))
                self.assertTrue(groove.isValid(), groove.getStatusString())
                self.assertEqual(len(groove.Shape.Solids), 1)
                self.assertAlmostEqual(groove.Shape.Volume, 168, places=6)

    def testRevolutionUpToWallReversedCrossedTwice(self):
        """profileAcross() revolved Reversed up to the face x = 0, y in [-4, 2], z in [-1, 3] of a
        Part::Feature: every point meets the face a quarter turn on, at y = -r, so the tool is the
        quarter ring of volume 4 pi. Points with r <= 2 cross the face's plane again on the face
        at y = r, and BRepFeat gave 37.28 with no error (ops#293). The first-contact check now
        refuses BRepFeat's tool, and the sweep up to the face replaces it."""
        points = [FreeCAD.Vector(0, y, z) for y, z in ((-4, -1), (2, -1), (2, 3), (-4, 3))]
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = Part.Face(Part.makePolygon(points + points[:1]))
        body = self.Doc.addObject("PartDesign::Body", "Body")
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        sketch = self.profileAcross(body)
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (wall, ["Face1"])
        revolution.Reversed = True
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertAlmostEqual(revolution.Shape.Volume, 4 * math.pi, places=6)
        inside = FreeCAD.Vector(2 * math.cos(math.radians(-45)), 2 * math.sin(math.radians(-45)), 1)
        self.assertTrue(revolution.Shape.isInside(inside, 1e-7, True))
        self.assertFalse(revolution.Shape.isInside(FreeCAD.Vector(-2, 0, 1), 1e-7, True))

    def testRevolutionUpToWholeSphereBesideProfile(self):
        """revolveUpToHoledSphere() with the hole on the sphere's far side, at (0, 7.5, 1), out of
        the profile's way: the point at radius r and height z stops after the angle
        asin((r^2 + 3.75 + (z - 1)^2) / (8 r)), where it first meets the sphere, about 4.4350 in
        all. BRepFeat kept the part between the two crossings, 16.26, with no error (ops#293)."""
        steps = 200
        step = 2.0 / steps
        expected = 0.0
        for i in range(steps):
            r = 1 + (i + 0.5) * step
            for j in range(steps):
                z = (j + 0.5) * step
                expected += r * math.asin((r * r + 3.75 + (z - 1) ** 2) / (8 * r)) * step * step
        revolution = self.revolveUpToHoledSphere(FreeCAD.Vector(0, 7.5, 1))
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        self.assertAlmostEqual(revolution.Shape.Volume, expected, delta=1e-3)

    def testRevolutionUpToTorusNeverSilentlyWrong(self):
        """profileAcross() revolved up to the face of the AdditiveTorus of radii 6 and 2 about
        (-7.5, 1, 1): each profile circle crosses the torus twice, and PartDesign's torus face
        has its minor seam where the sweep crosses it. BRepFeat kept 0.05 One side, and the sweep
        up to the face misses an intersection there too (ops#293). The Revolution and the Groove
        either fail or give the tool that first contact gives, about 11.2277, and the Groove
        removes nothing (the torus is beyond the first contact). Turning the other way (Two
        sides' second side, or One side Reversed) the tool is about 13.3486.
        The torus is also turned about its own axis, which moves its seams and nothing else
        (PR 279 review): turned 10 degrees One side and 330 degrees Reversed, BRepFeat kept the
        piece from where the circles leave the torus round to the profile too (497.90 instead of
        484.97 and 487.09); not turned and Reversed, its tool had a vertex of tolerance 0.995 and
        a volume of 14.20, with no error."""
        tools = self.torusFirstContactTools()
        for turned in (0, 10, 330, 350):
            for kind in ("Revolution", "Groove"):
                for (sideType, reversed_), tool in tools.items():
                    with self.subTest(
                        turned=turned, kind=kind, sideType=sideType, reversed_=reversed_
                    ):
                        body = self.Doc.addObject("PartDesign::Body", "Body")
                        torus = body.newObject("PartDesign::AdditiveTorus", "Ring")
                        torus.Radius1 = 6
                        torus.Radius2 = 2
                        torus.Placement = FreeCAD.Placement(
                            FreeCAD.Vector(-7.5, 1, 1),
                            FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), turned),
                        )
                        self.Doc.recompute()
                        base = torus.Shape.Volume
                        feature = self.revolveProfileUpTo(
                            body, kind, sideType, (torus, ["Face1"]), reversed_=reversed_
                        )
                        if not feature.isValid():
                            continue
                        change = tool if kind == "Revolution" else 0
                        self.assertAlmostEqual(feature.Shape.Volume, base + change, delta=1e-3)

    def torusFirstContactTools(self):
        """The volumes first contact gives profileAcross() revolved up to the torus of radii 6
        and 2 about (-7.5, 1, 1), per (SideType, Reversed): about 11.2277 forward and 13.3486
        backward."""
        steps = 200
        step = 2.0 / steps
        phase = math.atan2(2, 15)
        expected = 0.0
        other = 0.0
        for i in range(steps):
            r = 1 + (i + 0.5) * step
            for j in range(steps):
                z = (j + 0.5) * step
                minor = math.sqrt(4 - (z - 1) ** 2)
                cosine = ((6 + minor) ** 2 - r * r - 57.25) / (r * math.sqrt(229))
                expected += r * (math.acos(cosine) - phase) * step * step
                other += r * (math.acos(cosine) + phase) * step * step
        return {
            ("One side", False): expected,
            ("One side", True): other,
            ("Two sides", False): expected + other,
            ("Symmetric", False): 2 * expected,
        }

    def revolveUpToTorusBase(self, sideType, reversed_, tolerance, fromMinusPi, turned=330):
        """profileAcross() revolved up to the torus of testRevolutionUpToTorusNeverSilentlyWrong
        turned `turned` degrees about its axis, made by Part.makeTorus (from -180 to 180 degrees
        if `fromMinusPi`) with its tolerance raised to `tolerance`, as the body's base: the
        Revolution and the torus."""
        if fromMinusPi:
            ring = Part.makeTorus(6, 2, FreeCAD.Vector(), FreeCAD.Vector(0, 0, 1), -180, 180, 360)
        else:
            ring = Part.makeTorus(6, 2)
        ring.Placement = FreeCAD.Placement(
            FreeCAD.Vector(-7.5, 1, 1), FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), turned)
        )
        if tolerance:
            ring.fixTolerance(tolerance)
        base = self.Doc.addObject("Part::Feature", "Ring")
        base.Shape = ring
        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        feature = self.revolveProfileUpTo(
            body, "Revolution", sideType, (base, ["Face1"]), reversed_=reversed_
        )
        return feature, ring

    def meshVolume(self, shape):
        """The volume of a fine mesh of `shape`. With a base of tolerance 0.3, Shape.Volume's
        fixed integration read a right fuse (487.09, adaptively and meshed) as 487.37 (ops#293)."""
        import MeshPart

        return MeshPart.meshFromShape(
            Shape=shape, LinearDeflection=0.01, AngularDeflection=0.05
        ).Volume

    def testRevolutionUpToTorusWithMinorRangeFromMinusPi(self):
        """The torus of revolveUpToTorusBase() from -180 to 180 degrees: its face's minor range
        is [-pi, pi], where BRepBuilderAPI_NurbsConvert fails ("Knots interval values too close"),
        and every Revolution up to it failed as "Could not check the revolution up to the face"
        (ops#293, q4). With the base's tolerance 0 and 1e-3, One side both ways and Two sides
        give the tool that first contact gives."""
        tools = self.torusFirstContactTools()
        del tools[("Symmetric", False)]
        for tolerance in (0, 1e-3):
            for (sideType, reversed_), tool in tools.items():
                with self.subTest(tolerance=tolerance, sideType=sideType, reversed_=reversed_):
                    feature, ring = self.revolveUpToTorusBase(sideType, reversed_, tolerance, True)
                    self.assertAlmostEqual(ring.Faces[0].ParameterRange[2], -math.pi)
                    self.assertTrue(feature.isValid(), feature.getStatusString())
                    self.assertAlmostEqual(feature.Shape.Volume, ring.Volume + tool, delta=1e-3)

    def testRevolutionUpToTorusWithLooseSeamNeverSilentlyWrong(self):
        """revolveUpToTorusBase() Reversed, with the base's tolerance raised to 0.02 to 0.3: the
        torus's seam meridian dips 0.1 inside the profile's outer cylinder, and the splitter
        merged the loose seam with it. The tool went on into the torus (39.04 instead of 13.35,
        the fuse hiding most of it) or came out 1.25 short, with no error, whichever way the
        torus was parametrized (ops#293, q4). Now the Revolution fails or gives the tool that
        first contact gives. Turned 328 degrees with tolerance 0.1, the tool is right (13.349 on
        a mesh), but Shape.Volume reads 14.05, so volumes are measured on meshes (meshVolume())."""
        tool = self.torusFirstContactTools()[("One side", True)]
        cases = [(330, tolerance) for tolerance in (0.02, 0.03, 0.04, 0.3)] + [(328, 0.1)]
        for fromMinusPi in (False, True):
            for turned, tolerance in cases:
                with self.subTest(fromMinusPi=fromMinusPi, turned=turned, tolerance=tolerance):
                    feature, ring = self.revolveUpToTorusBase(
                        "One side", True, tolerance, fromMinusPi, turned=turned
                    )
                    if not feature.isValid():
                        continue
                    self.assertAlmostEqual(self.meshVolume(feature.AddSubShape), tool, delta=0.01)
                    self.assertAlmostEqual(
                        self.meshVolume(feature.Shape), self.meshVolume(ring) + tool, delta=0.02
                    )

    def testRevolutionUpToLooseTorusNotTurnedNeverSilentlyWrong(self):
        """revolveUpToTorusBase() not turned, with the base's tolerance raised to 0.05 and 0.3.
        Split by a copy of the face with its seams' tolerance reset, the sweep's face parts no
        longer matched the base's loose face, and the fuse gave the base's volume alone, with
        no error (ops#293, q4, option A). One side both ways and Two sides fail or give the
        tool that first contact gives. The fuse is measured on a mesh (meshVolume())."""
        tools = self.torusFirstContactTools()
        del tools[("Symmetric", False)]
        for fromMinusPi in (False, True):
            for tolerance in (0.05, 0.3):
                for (sideType, reversed_), tool in tools.items():
                    with self.subTest(
                        fromMinusPi=fromMinusPi,
                        tolerance=tolerance,
                        sideType=sideType,
                        reversed_=reversed_,
                    ):
                        feature, ring = self.revolveUpToTorusBase(
                            sideType, reversed_, tolerance, fromMinusPi, turned=0
                        )
                        if not feature.isValid():
                            continue
                        self.assertAlmostEqual(
                            self.meshVolume(feature.AddSubShape), tool, delta=0.01
                        )
                        self.assertAlmostEqual(
                            self.meshVolume(feature.Shape),
                            self.meshVolume(ring) + tool,
                            delta=0.02,
                        )

    def testRevolutionUpToTorusWithSeamMergedInTheFuseNeverSilentlyWrong(self):
        """revolveUpToTorusBase() from -180 to 180 degrees, turned 326 degrees with the base's
        tolerance raised to 0.3, or 327 degrees with 0.2. The tool was right, but the fuse made
        the torus's loose seam meridian the edge between its face and the tool's outer cylinder
        (tolerance 0.916 and 0.676), and the result held 0.06 to 0.09 more than the base and
        the tool, with no error (ops#293, PR 307 review). One side Reversed and Two sides fail
        or give the tool that first contact gives, fused with the base. Volumes are measured on
        meshes (meshVolume())."""
        tools = self.torusFirstContactTools()
        for turned, tolerance in ((326, 0.3), (327, 0.2)):
            for sideType, reversed_ in (("One side", True), ("Two sides", False)):
                with self.subTest(turned=turned, tolerance=tolerance, sideType=sideType):
                    feature, ring = self.revolveUpToTorusBase(
                        sideType, reversed_, tolerance, True, turned=turned
                    )
                    if not feature.isValid():
                        continue
                    tool = tools[(sideType, reversed_)]
                    self.assertAlmostEqual(self.meshVolume(feature.AddSubShape), tool, delta=0.01)
                    self.assertAlmostEqual(
                        self.meshVolume(feature.Shape), self.meshVolume(ring) + tool, delta=0.02
                    )

    def revolveSketchUpToWall(self, wallShape, geometry, placement=None):
        """A Revolution about V_Axis (Z) of a sketch on XZ holding `geometry`, up to the face of
        a Part::Feature of `wallShape` at `placement`, recomputed."""
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = wallShape
        if placement is not None:
            wall.Placement = placement
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        for item in geometry:
            sketch.addGeometry(item, False)
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (wall, ["Face1"])
        self.Doc.recompute()
        return sketch, revolution

    def assertFirstContactOrFails(self, sketch, revolution, outside, inside, expected):
        """The Revolution fails, or holds what first contact gives: the volume `expected`, the
        sketch point `inside` turned half a turn about Z inside, and `outside` outside."""
        if not revolution.isValid():
            return
        placement = sketch.getGlobalPlacement()

        def halfTurn(point):
            moved = placement.multVec(FreeCAD.Vector(point[0], point[1], 0))
            return FreeCAD.Vector(-moved.x, -moved.y, moved.z)

        self.assertFalse(revolution.Shape.isInside(halfTurn(outside), 1e-7, True))
        self.assertTrue(revolution.Shape.isInside(halfTurn(inside), 1e-7, True))
        self.assertAlmostEqual(revolution.Shape.Volume, expected, delta=1e-3 * expected)

    @staticmethod
    def midpointIntegral(function, low, high, steps=4000):
        width = (high - low) / steps
        return width * sum(function(low + (k + 0.5) * width) for k in range(steps))

    @staticmethod
    def sketchRectangle(x0, x1, y0, y1):
        corners = [FreeCAD.Vector(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        return [Part.LineSegment(a, b) for a, b in zip(corners, corners[1:] + corners[:1])]

    def testRevolutionUpToWallSliverStopsFirst(self):
        """A D-shaped profile (an arc of radius 5 about (6.5, 1) from 101.25 to 281.25 degrees,
        nearest the axis at x = 1.5, closed by a line) up to the face x = 0, y in [-9, 1.55]:
        the thin part x <= 1.55 stops a quarter turn on, the rest passes the face's edge and
        stops three quarters on. The part lies between the profile's samples, and BRepFeat took
        it round too, with no error (the PR 273 round 5 verification's A)."""
        arc = Part.ArcOfCircle(
            Part.Circle(FreeCAD.Vector(6.5, 1, 0), FreeCAD.Vector(0, 0, 1), 5),
            math.radians(101.25),
            math.radians(281.25),
        )
        edge = 1.55
        points = [FreeCAD.Vector(0, y, z) for y, z in ((-9, -6), (edge, -6), (edge, 8), (-9, 8))]
        sketch, revolution = self.revolveSketchUpToWall(
            Part.Face(Part.makePolygon(points + points[:1])),
            [arc, Part.LineSegment(arc.EndPoint, arc.StartPoint)],
        )
        profile = Part.Face(sketch.Shape.Wires[0])
        sliver = profile.common(Part.makeBox(edge, 2, 40, FreeCAD.Vector(0, -1, -20))).Faces[0]
        expected = (
            1.5 * math.pi * profile.Area * profile.CenterOfMass.x
            - math.pi * sliver.Area * sliver.CenterOfMass.x
        )
        self.assertFirstContactOrFails(sketch, revolution, (1.52, 1), (3, 1), expected)

    def testRevolutionUpToShiftedPeriodicWall(self):
        """profileAcross()'s square up to a part of the cylinder of radius 10 about the vertical
        line through (-10, 0), y in [-4, 2], z in [-1, 3], whose angle range lies away from
        [0, 2 pi): the points with r up to about 2 stop at y = r, the others pass the face's edge.
        The crossings came in [0, 2 pi) and classified outside the face, and the Revolution took
        all the points past it, with no error (the PR 273 round 5 verification's B)."""
        cylinder = Part.Cylinder()
        cylinder.Radius = 10
        face = cylinder.toShape(-0.41152, 0.20136, -1, 3)
        placement = FreeCAD.Placement(FreeCAD.Vector(-10, 0, 0), FreeCAD.Rotation())
        if face.ParameterRange[0] < 0:
            face = cylinder.toShape(-0.20136, 0.41152, -3, 1)
            placement = FreeCAD.Placement(
                FreeCAD.Vector(-10, 0, 0), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 180)
            )
        sketch, revolution = self.revolveSketchUpToWall(
            face, self.sketchRectangle(1, 3, 0, 2), placement
        )

        def stop(radius):
            angle = math.acos(-radius / 20)
            return angle if radius * math.sin(angle) <= 2 else 2 * math.pi - angle

        expected = 2 * self.midpointIntegral(lambda q: q * stop(q), 1, 3)
        self.assertFirstContactOrFails(sketch, revolution, (1.5, 1), (2.5, 1), expected)

    def testRevolutionUpToSplineWallPartlyPastItsEdge(self):
        """testRevolutionUpToWallPartlyPastItsEdge()'s wall as a B-spline face, whose surface
        ends where the face does: first contact gives 9 pi (the PR 273 round 5 verification's
        C)."""
        points = [FreeCAD.Vector(0, y, z) for y, z in ((-4, -1), (2, -1), (2, 3), (-4, 3))]
        wall = Part.Face(Part.makePolygon(points + points[:1])).toNurbs().Faces[0]
        sketch, revolution = self.revolveSketchUpToWall(wall, self.sketchRectangle(1, 3, 0, 2))
        self.assertFirstContactOrFails(sketch, revolution, (1.5, 1), (2.5, 1), 9 * math.pi)

    def testRevolutionUpToHalfTubeCrossedLater(self):
        """The square x in [1.5, 3.5], z in [0, 2] up to the half tube of radius 1.2 about the
        line x = 0, z = 1 along Y, x <= 0, y in [-6, 2.5]: every point crosses the tube's
        surface first at x > 0 (beside the face), then at x < 0, where it stops if that crossing
        is on the face (y <= 2.5) and otherwise goes on to y < 0 (the PR 273 round 5
        verification's D)."""
        cylinder = Part.Cylinder()
        cylinder.Radius = 1.2
        sketch, revolution = self.revolveSketchUpToWall(
            cylinder.toShape(math.pi / 2, 3 * math.pi / 2, -6, 2.5),
            self.sketchRectangle(1.5, 3.5, 0, 2),
            FreeCAD.Placement(FreeCAD.Vector(0, 0, 1), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90)),
        )

        def stop(radius, z):
            half = math.sqrt(1.44 - (z - 1) ** 2)
            angle = math.acos(-half / radius)
            return angle if math.sqrt(radius * radius - half * half) <= 2.5 else 2 * math.pi - angle

        expected = self.midpointIntegral(
            lambda z: self.midpointIntegral(lambda q: q * stop(q, z), 1.5, 3.5, 400), 0, 2, 100
        )
        self.assertFirstContactOrFails(sketch, revolution, (2, 1), (3.2, 1), expected)

    def testGrooveUpToOpenWavyWall(self):
        """A Groove of profileAcross() in a box, up to an open wall along r = 2 + 1.5 sin 2t,
        t in [0.3, 6.0], turned 45 degrees about Z and extruded along it. Circles of radius below
        r(6.0) = 1.195 meet the wall's free end within 29 degrees; the rest pass it and meet the
        wall at 120 to 150 degrees. Before, the check never sampled near the profile's nearest
        edge, and the Groove removed 18.38 where first contact gives 16.52, with no error (the
        PR 279 round 1 verification). It fails, or removes what first contact gives."""
        points = []
        for k in range(201):
            t = 0.3 + k * 5.7 / 200
            radius = 2 + 1.5 * math.sin(2 * t)
            points.append(FreeCAD.Vector(radius * math.cos(t), radius * math.sin(t), -1))
        curve = Part.BSplineCurve()
        curve.interpolate(points)
        wallShape = Part.Edge(curve).extrude(FreeCAD.Vector(0, 0, 4))
        wallShape.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 45)
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = wallShape
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = block.Width = 12
        block.Height = 3
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-6, -6, -0.5), FreeCAD.Rotation())
        self.Doc.recompute()
        groove = self.revolveProfileUpTo(body, "Groove", "One side", (wall, ["Face1"]))
        if not groove.isValid():
            return

        def stop(radius):
            # The angles where the wall is at this radius, turned by 45 degrees: the first
            s = (radius - 2) / 1.5
            angles = []
            for t in (math.asin(s) / 2, (math.pi - math.asin(s)) / 2):
                for turns in range(-1, 4):
                    u = t + turns * math.pi
                    if 0.3 <= u <= 6.0:
                        angles.append((u + math.pi / 4) % (2 * math.pi))
            return min(angles)

        expected = 2 * self.midpointIntegral(lambda q: q * stop(q), 1, 3)
        removed = block.Shape.Volume - groove.Shape.Volume
        self.assertAlmostEqual(removed, expected, delta=1e-3 * expected)

    def testGrooveUpToOpenWavyWallOfLooseTolerance(self):
        """As testGrooveUpToOpenWavyWall, with the wall's free end at r = 1.1 (t past the trough
        at 7 pi / 4) and the wall's tolerance raised to 5e-4. The checks take ten times that as
        the boundary, and the points they add 1e-3 of the profile's size (0.0028) inside its
        edges were dropped: the Groove removed 18.38 where first contact gives 17.10, with no
        error (the PR 279 round 2 verification's 1). It fails, or removes what first contact
        gives."""
        end = 7 * math.pi / 4 + 0.5 * math.acos((2 - 1.1) / 1.5)
        points = []
        for k in range(201):
            t = 0.3 + k * (end - 0.3) / 200
            radius = 2 + 1.5 * math.sin(2 * t)
            points.append(FreeCAD.Vector(radius * math.cos(t), radius * math.sin(t), -1))
        curve = Part.BSplineCurve()
        curve.interpolate(points)
        wallShape = Part.Edge(curve).extrude(FreeCAD.Vector(0, 0, 4))
        wallShape.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 45)
        wallShape.fixTolerance(5e-4)
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = wallShape
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = block.Width = 12
        block.Height = 3
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-6, -6, -0.5), FreeCAD.Rotation())
        self.Doc.recompute()
        groove = self.revolveProfileUpTo(body, "Groove", "One side", (wall, ["Face1"]))
        if not groove.isValid():
            return

        def stop(radius):
            # The angles where the wall is at this radius, turned by 45 degrees: the first
            s = (radius - 2) / 1.5
            angles = []
            for t in (math.asin(s) / 2, (math.pi - math.asin(s)) / 2):
                for turns in range(-1, 4):
                    u = t + turns * math.pi
                    if 0.3 <= u <= end:
                        angles.append((u + math.pi / 4) % (2 * math.pi))
            return min(angles)

        expected = 2 * self.midpointIntegral(lambda q: q * stop(q), 1, 3)
        removed = block.Shape.Volume - groove.Shape.Volume
        self.assertAlmostEqual(removed, expected, delta=1e-3 * expected)

    def testGrooveUpToWallWhoseEndEntersBetweenSamples(self):
        """A Groove of profileAcross() in a box, up to a B-spline surface along the wall
        r = 2 + 1.5 sin 2t of testGrooveUpToOpenWavyWall, from t = pi / 4 (r = 3.5) to an end
        past the trough at 7 pi / 4, turned 45 degrees about Z. The end lies at r = 0.9, inside
        the profile's nearest edge, except near z = 0.555, where it bulges out to r = 1.15. Only
        there, circles of radius 1 to 1.15 meet the wall's end within 30 degrees; elsewhere they
        pass it and meet the wall at 120 to 150 degrees. The bulge lay between the profile's
        samples, and the Groove removed those circles round to 150 degrees, with no error (the
        PR 279 round 2 verification's 2). It fails, or leaves them past where they meet the
        wall."""
        wave = lambda t: 2 + 1.5 * math.sin(2 * t)

        def endAt(radius):
            # The t past the trough where the wall is at this radius
            return 7 * math.pi / 4 + 0.5 * math.acos((2 - radius) / 1.5)

        rows = sorted({-1 + 0.25 * k for k in range(17)} | {0.375 + 0.015 * k for k in range(25)})
        grid = []
        for z in rows:
            bulge = math.cos(0.5 * math.pi * (z - 0.555) / 0.18) ** 2 if abs(z - 0.555) < 0.18 else 0
            end = endAt(0.9 + 0.25 * bulge)
            row = []
            for k in range(61):
                t = math.pi / 4 + (end - math.pi / 4) * k / 60
                row.append(
                    FreeCAD.Vector(
                        wave(t) * math.cos(t + math.pi / 4), wave(t) * math.sin(t + math.pi / 4), z
                    )
                )
            grid.append(row)
        surface = Part.BSplineSurface()
        surface.interpolate(grid)
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = Part.Face(surface)
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = block.Width = 12
        block.Height = 3
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-6, -6, -0.5), FreeCAD.Rotation())
        self.Doc.recompute()
        groove = self.revolveProfileUpTo(body, "Groove", "One side", (wall, ["Face1"]))
        if not groove.isValid():
            return

        def arc(radius, z, low, high):
            center = FreeCAD.Vector(0, 0, z)
            return Part.ArcOfCircle(
                Part.Circle(center, FreeCAD.Vector(0, 0, 1), radius),
                math.radians(low),
                math.radians(high),
            ).toShape()

        for radius in (1.02, 1.05, 1.08):
            # The wall stops the circle within 30 degrees by the bulge, and past 110 away from it
            self.assertAlmostEqual(arc(radius, 0.555, 0, 30).distToShape(wall.Shape)[0], 0, 6)
            self.assertGreater(arc(radius, 1.5, 0, 110).distToShape(wall.Shape)[0], 0.01)
            for degrees in (45, 65, 85, 105):
                angle = math.radians(degrees)
                point = FreeCAD.Vector(radius * math.cos(angle), radius * math.sin(angle), 0.555)
                self.assertTrue(groove.Shape.isInside(point, 1e-7, False), (radius, degrees))
            angle = math.radians(65)
            point = FreeCAD.Vector(radius * math.cos(angle), radius * math.sin(angle), 1.5)
            self.assertFalse(groove.Shape.isInside(point, 1e-7, False), radius)

    def testGrooveUpToFoldedWall(self):
        """A Groove of profileAcross() in a box, up to foldedWall(): both ends of its curve lie
        outside the profile's radii, so no edge of the wall enters the profile's turn, but circles
        of radius 1.46 to 1.65 cross the wall three times, at about 118, 145 to 180, and 200
        degrees; other circles cross it once. The band lay between the profile's samples, and the
        Groove also removed those circles between their second and third crossings, with no error
        (the PR 279 round 3 verification's 1). First contact jumps at the fold's outer radius,
        which the certificate refuses (ops#293 round 5); the tool is built between walls along the
        jump instead (ops#293 D2). Its cut from the box was refused as a wrong volume while the
        check integrated adaptively (2e-4 off on the tool): the Groove removes what first contact
        gives, and the band stays."""
        wall, curve = self.polarWall(self.foldedLegs)
        expected = self.firstContactVolume(
            self.firstContactAngles(curve), 1, 3, 0, 2, self.radiusTurns(curve, 1, 3)
        )
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = block.Width = 12
        block.Height = 3
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(-6, -6, -0.5), FreeCAD.Rotation())
        self.Doc.recompute()
        groove = self.revolveProfileUpTo(body, "Groove", "One side", (wall, ["Face1"]))
        self.assertTrue(groove.isValid(), groove.getStatusString())
        shape = groove.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(groove.AddSubShape.Volume, expected, delta=1e-4 * expected)
        self.assertAlmostEqual(
            block.Shape.Volume - shape.Volume, expected, delta=1e-4 * expected
        )
        # Removed before the jump; the band between the second and third crossings stays
        self.assertTurnHolds(
            shape, [(1.5, 1, 130), (1.55, 1, 190), (2.5, 1, 250)], [(1.5, 1, 60), (2.5, 1, 150)]
        )

    def testRevolutionUpToFaceNeverMet(self):
        """The plane y = 100, parallel to the profile plane: the sweep about the Z axis never
        reaches it. The feature fails with an error that says so and gives no solid."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(1, 0),
            FreeCAD.Vector(3, 0),
            FreeCAD.Vector(3, 2),
            FreeCAD.Vector(1, 2),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        wall = body.newObject("PartDesign::Plane", "Wall")
        wall.MapMode = "Deactivated"
        wall.Placement = FreeCAD.Placement(
            FreeCAD.Vector(0, 100, 0), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90)
        )
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (wall, [""])
        self.Doc.recompute()
        self.assertFalse(revolution.isValid())
        self.assertIn("never meets the up-to face", revolution.getStatusString())
        self.assertTrue(revolution.Shape.isNull())

    def rectProfile(self, body, x0, x1, z0, z1):
        """The profile x in [x0, x1], z in [z0, z1] on XZ."""
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        [xz] = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"]
        sketch.AttachmentSupport = (xz, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(x0, z0),
            FreeCAD.Vector(x1, z0),
            FreeCAD.Vector(x1, z1),
            FreeCAD.Vector(x0, z1),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        self.Doc.recompute()
        return sketch

    def revolveUpTo(self, body, kind, sketch, upTo, reversed_=False, axis=None):
        """A One side `kind` of `sketch` about its V axis (or `axis`) up to `upTo`, recomputed."""
        revolution = body.newObject("PartDesign::" + kind, kind)
        revolution.Profile = sketch
        revolution.ReferenceAxis = axis if axis else (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = upTo
        revolution.Reversed = reversed_
        self.Doc.recompute()
        return revolution

    # foldedWall()'s polar legs (r0, r1, a0, a1), as polarWall() takes them
    foldedLegs = ((0.5, 1.65, 100, 120), (1.65, 1.46, 120, 200), (1.46, 3.5, 200, 220))

    def foldedWall(self, low, height):
        """A wall along Z from z = `low`, `height` high, whose curve runs out from r = 0.5 to 1.65
        (angles 100 to 120 degrees), back in to 1.46 (120 to 200) and out to 3.5 (200 to 220):
        circles of radius 1.46 to 1.65 cross it three times (testGrooveUpToFoldedWall)."""
        points = []
        for index, (r0, r1, a0, a1) in enumerate(self.foldedLegs):
            for k in range(61 if index == 2 else 60):
                radius = r0 + (r1 - r0) * k / 60
                angle = math.radians(a0 + (a1 - a0) * k / 60)
                points.append(
                    FreeCAD.Vector(radius * math.cos(angle), radius * math.sin(angle), low)
                )
        curve = Part.BSplineCurve()
        curve.interpolate(points)
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = Part.Edge(curve).extrude(FreeCAD.Vector(0, 0, height))
        self.Doc.recompute()
        return wall

    def assertJumpRefused(self, feature):
        """The feature failed, naming where first contact jumps."""
        self.assertFalse(feature.isValid())
        status = feature.getStatusString()
        self.assertIn("jumps within the profile", status)
        self.assertIn("near radius", status)

    def testRevolutionUpToTallFoldedWall(self):
        """foldedWall() 120 high (z from -60.25), much taller than profileAcross(): the round 4
        grid's rows were 2.5 apart there and none fell in the profile, so its fold went unseen and
        12 of 24 tools were wrong, with no error (the PR 279 round 4 verification's q22 A). The
        certified silhouette finds it whatever the face's height (ops#293 round 5), and first
        contact jumps there. Turning forward, each Revolution and Groove either fails naming the
        jump, or is built between walls along it (ops#293 D2) and holds what first contact gives,
        within the walls' push. Which one depends on OCCT's numerics: here the construction
        refuses heights 119, 120, 122 and 140 ("part of the cell goes all the way round") and
        builds it 4 to 118 and 121 high; macOS arm64 builds 120 (fork PR 357 round 3)."""
        wall = self.foldedWall(-60.25, 120)
        curve = wall.Shape.Faces[0].Surface.BasisCurve
        angle = self.firstContactAngles(curve)
        breaks = self.radiusTurns(curve, 1, 3)
        expected = self.firstContactVolume(angle, 1, 3, 0, 2, breaks)
        # A tool built between walls pushed at most 1e-4 of the profile's size (the
        # construction's cap) differs from first contact by at most the strips along the jumps,
        # each push x the jump in angle x the radius x the profile's height (section 15.2)
        push = 1e-4 * math.hypot(2, 2)
        strips = sum(push * abs(angle(r + 1e-3) - angle(r - 1e-3)) * r * 2 for r in breaks)
        for kind in ("Revolution", "Groove"):
            for reversed_ in (False, True):
                with self.subTest(kind=kind, reversed_=reversed_):
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    block = body.newObject("PartDesign::AdditiveBox", "Block")
                    block.Length = block.Width = 12
                    block.Height = 3
                    block.Placement = FreeCAD.Placement(
                        FreeCAD.Vector(-6, -6, -0.5), FreeCAD.Rotation()
                    )
                    self.Doc.recompute()
                    feature = self.revolveProfileUpTo(
                        body, kind, "One side", (wall, ["Face1"]), reversed_=reversed_
                    )
                    if reversed_ and feature.isValid():
                        # Turning the other way the wall's third leg comes first: no jump
                        continue
                    if not feature.isValid():
                        self.assertJumpRefused(feature)
                        continue
                    self.assertFalse(reversed_)
                    tool = feature.AddSubShape.Volume
                    self.assertAlmostEqual(tool, expected, delta=strips + 1e-6 * expected)
                    # The tool lies inside the block: the Revolution adds nothing, the Groove cuts it
                    result = block.Shape.Volume - (tool if kind == "Groove" else 0.0)
                    self.assertAlmostEqual(
                        feature.Shape.Volume, result, delta=strips + 1e-6 * result
                    )

    def testRevolutionUpToFoldedWallLeakInsideBase(self):
        """foldedWall() with a base block over where circles of radius 1.46 to 1.65 run between
        their second and third crossings: a Revolution that kept that band would hide it in the
        base (the critic's base-hidden regressions). First contact jumps, and the tool is built
        between walls along the jump (ops#293 D2): the tool alone holds what first contact gives,
        so the band isn't in it, and the result is the block and the tool less their overlap."""
        wall, curve = self.polarWall(self.foldedLegs)
        angle = self.firstContactAngles(curve)
        breaks = self.radiusTurns(curve, 1, 3)
        tool = self.firstContactVolume(angle, 1, 3, 0, 2, breaks)
        x0, x1, y0, y1 = -2.5, -0.8, -0.5, 1.2
        ends = [1] + breaks + [3]
        overlap = 2 * sum(
            self.midpointIntegral(
                lambda r: r * self.arcInRect(r, 0, angle(r), x0, x1, y0, y1), low, high, steps=400
            )
            for low, high in zip(ends, ends[1:])
        )
        body = self.Doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length = x1 - x0
        block.Width = y1 - y0
        block.Height = 3
        block.Placement = FreeCAD.Placement(FreeCAD.Vector(x0, y0, -0.5), FreeCAD.Rotation())
        self.Doc.recompute()
        revolution = self.revolveProfileUpTo(body, "Revolution", "One side", (wall, ["Face1"]))
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(revolution.AddSubShape.Volume, tool, delta=1e-4 * tool)
        expected = block.Shape.Volume + tool - overlap
        self.assertAlmostEqual(shape.Volume, expected, delta=1e-4 * expected)
        # Outside the block: before the jump in the result, past it not
        self.assertTurnHolds(shape, [(1.5, 1, 60), (2.5, 1, 150)], [(1.3, 1, 125), (2.5, 1, 250)])

    def polarWall(self, legs, low=-1, height=4):
        """A wall along Z from z = `low`, `height` high, whose curve runs through the polar legs
        (r0, r1, a0, a1), the radius linear in the angle (degrees) along each: the wall, and its
        curve."""
        points = []
        for index, (r0, r1, a0, a1) in enumerate(legs):
            for k in range(61 if index == len(legs) - 1 else 60):
                radius = r0 + (r1 - r0) * k / 60
                angle = math.radians(a0 + (a1 - a0) * k / 60)
                points.append(
                    FreeCAD.Vector(radius * math.cos(angle), radius * math.sin(angle), low)
                )
        curve = Part.BSplineCurve()
        curve.interpolate(points)
        wall = self.Doc.addObject("Part::Feature", "Wall")
        wall.Shape = Part.Edge(curve).extrude(FreeCAD.Vector(0, 0, height))
        self.Doc.recompute()
        return wall, curve

    @staticmethod
    def firstContactAngles(curve, forward=True, samples=2000):
        """For an extruded wall's curve: r -> the angle at which the circle of radius r about Z
        first meets the curve, from the XZ plane's +X side, turning about +Z (or -Z)."""
        first = curve.FirstParameter
        last = curve.LastParameter

        def radius(t):
            point = curve.value(t)
            return math.hypot(point.x, point.y)

        parameters = [first + (last - first) * i / samples for i in range(samples + 1)]
        radii = [radius(t) for t in parameters]

        def angle(r):
            best = None
            for i in range(samples):
                if (radii[i] - r) * (radii[i + 1] - r) > 0 or radii[i] == radii[i + 1]:
                    continue
                a, b = parameters[i], parameters[i + 1]
                rising = radii[i + 1] > radii[i]
                for _ in range(60):
                    c = (a + b) / 2
                    if (radius(c) < r) == rising:
                        a = c
                    else:
                        b = c
                point = curve.value((a + b) / 2)
                turned = math.atan2(point.y, point.x) % (2 * math.pi)
                turned = turned if forward else 2 * math.pi - turned
                best = turned if best is None else min(best, turned)
            return best

        return angle

    @staticmethod
    def radiusTurns(curve, low, high, samples=20000):
        """The radii in (low, high) at which an extruded wall's curve turns toward or away from
        Z: where first contact can jump. An interpolated curve overshoots its legs' corners
        (foldedWall()'s 1.65 is 1.65299)."""
        first = curve.FirstParameter
        last = curve.LastParameter

        def radius(t):
            point = curve.value(t)
            return math.hypot(point.x, point.y)

        step = (last - first) / samples
        turns = []
        for i in range(1, samples):
            t = first + i * step
            before, here, after = radius(t - step), radius(t), radius(t + step)
            if (here - before) * (after - here) >= 0:
                continue
            # Golden-section search for the extremum in [t - step, t + step]
            sign = 1 if here > before else -1
            a, b = t - step, t + step
            for _ in range(60):
                c = b - (b - a) * 0.618
                d = a + (b - a) * 0.618
                if sign * radius(c) > sign * radius(d):
                    b = d
                else:
                    a = c
            r = radius((a + b) / 2)
            if low < r < high:
                turns.append(r)
        return sorted(turns)

    @staticmethod
    def arcInRect(r, low, high, x0, x1, y0, y1):
        """The angle within [low, high] (radians from +X about +Z, in [0, 2 pi]) over which the
        circle of radius r about Z lies in the rectangle x in [x0, x1], y in [y0, y1]."""
        cuts = {low, high}
        for c in (x0, x1):
            if abs(c) <= r:
                a = math.acos(c / r)
                cuts |= {a, 2 * math.pi - a}
        for c in (y0, y1):
            if abs(c) <= r:
                a = math.asin(c / r)
                cuts |= {a % (2 * math.pi), (math.pi - a) % (2 * math.pi)}
        cuts = sorted(c for c in cuts if low <= c <= high)
        inside = 0
        for a, b in zip(cuts, cuts[1:]):
            m = (a + b) / 2
            if x0 <= r * math.cos(m) <= x1 and y0 <= r * math.sin(m) <= y1:
                inside += b - a
        return inside

    def firstContactVolume(self, angle, x0, x1, z0, z1, breaks):
        """The volume first contact gives the profile x in [x0, x1], z in [z0, z1] turning about
        Z, `angle` from firstContactAngles(), integrated piecewise between `breaks`."""
        ends = [x0] + sorted(breaks) + [x1]
        swept = sum(
            self.midpointIntegral(lambda r: r * angle(r), low, high, steps=200)
            for low, high in zip(ends, ends[1:])
        )
        return (z1 - z0) * swept

    def assertTurnHolds(self, shape, inside, outside):
        """Points (r, z, degrees about Z from +X) of the shape: `inside` in it, `outside` not."""

        def at(r, z, degrees):
            return FreeCAD.Vector(
                r * math.cos(math.radians(degrees)), r * math.sin(math.radians(degrees)), z
            )

        for point in inside:
            self.assertTrue(shape.isInside(at(*point), 1e-7, True), point)
        for point in outside:
            self.assertFalse(shape.isInside(at(*point), 1e-7, True), point)

    def testRevolutionUpToHookFirstContact(self):
        """The profile x in [1, 3], z in [0, 2] up to an extruded hook whose curve runs in from
        r 2 (100 degrees) to 0.5 (130) and out to 3.5 (220): circles inside r 2 meet its first
        leg near 110 degrees, those outside only its second, from 175 degrees on. First contact
        jumps at r 2, which today's certificate refuses; the solid is built between walls along
        the jump instead (ops#293 D2), and holds what first contact gives."""
        wall, curve = self.polarWall(((2, 0.5, 100, 130), (0.5, 3.5, 130, 220)))
        expected = self.firstContactVolume(self.firstContactAngles(curve), 1, 3, 0, 2, [2])
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = self.rectProfile(body, 1, 3, 0, 2)
        revolution = self.revolveUpTo(body, "Revolution", sketch, (wall, ["Face1"]))
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, expected, delta=1e-4 * expected)
        self.assertTurnHolds(shape, [(1.5, 1, 90), (2.5, 1, 150)], [(1.5, 1, 130), (2.5, 1, 200)])

    def testRevolutionTwoSidesUpToHookFirstContact(self):
        """testRevolutionUpToHookFirstContact's hook as side 1 of Two sides, side 2 turning the
        other way up to the YZ plane: a quarter turn, which adds pi / 2 x 4 x 2 = 4 pi. Side 1
        is built between walls along its jump, side 2 is today's sweep (ops#293 D2)."""
        wall, curve = self.polarWall(((2, 0.5, 100, 130), (0.5, 3.5, 130, 220)))
        expected = self.firstContactVolume(self.firstContactAngles(curve), 1, 3, 0, 2, [2])
        expected += 4 * math.pi
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = self.rectProfile(body, 1, 3, 0, 2)
        [yz] = [f for f in body.Origin.OriginFeatures if f.Role == "YZ_Plane"]
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.SideType = "Two sides"
        revolution.Type = "UpToFace"
        revolution.UpToFace = (wall, ["Face1"])
        revolution.Type2 = "UpToFace"
        revolution.UpToFace2 = (yz, [""])
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, expected, delta=1e-4 * expected)
        self.assertTurnHolds(
            shape,
            [(1.5, 1, 90), (2.5, 1, 150), (1.5, 1, -45), (2.5, 1, -80)],
            [(1.5, 1, 130), (2.5, 1, 200), (1.5, 1, -100), (2.5, 1, -100)],
        )

    def heightProfile(self, body, x0, x1, height):
        """The profile x in [x0, x1], z in [0, `height`] on XZ, fully constrained: the sketch, and
        the index of its height's constraint."""
        sketch = self.rectProfile(body, x0, x1, 0, height)
        for i in range(4):
            sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 2))
        sketch.addConstraint(Sketcher.Constraint("Vertical", 1))
        sketch.addConstraint(Sketcher.Constraint("Vertical", 3))
        sketch.addConstraint(Sketcher.Constraint("PointOnObject", 0, 1, -1))
        sketch.addConstraint(Sketcher.Constraint("DistanceX", -1, 1, 0, 1, x0))
        sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, x1 - x0))
        index = sketch.addConstraint(Sketcher.Constraint("DistanceY", 1, height))
        self.Doc.recompute()
        return sketch, index

    @staticmethod
    def facesAtRadius(shape, radius):
        """The names of the shape's faces, not planes, whose vertices and middle lie within 1e-4 of
        `radius` from Z."""
        names = []
        for i, face in enumerate(shape.Faces, 1):
            if face.Surface.TypeId == "Part::GeomPlane":
                continue
            u0, u1, v0, v1 = face.ParameterRange
            points = [v.Point for v in face.Vertexes] + [face.valueAt((u0 + u1) / 2, (v0 + v1) / 2)]
            if all(abs(math.hypot(p.x, p.y) - radius) < 1e-4 for p in points):
                names.append("Face%d" % i)
        return names

    def testRevolutionUpToHookNamesItsWall(self):
        """testRevolutionUpToHookFirstContact's solid built between walls is named (ops#293 D2,
        notes 15.17): every face has a name, and the wall's (the turn of the jump at r 2) is
        generated from the hook's edge there. Its name finds it again after a recompute and after
        the profile's height goes from 2 to 2.5, and so does a SubShapeBinder of it."""
        from PartDesignTests.TestPad import assertFacesAllNamed

        wall, _ = self.polarWall(((2, 0.5, 100, 130), (0.5, 3.5, 130, 220)))
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch, height = self.heightProfile(body, 1, 3, 2)
        revolution = self.revolveUpTo(body, "Revolution", sketch, (wall, ["Face1"]))
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        assertFacesAllNamed(self, revolution.Shape)
        [face] = self.facesAtRadius(revolution.Shape, 2)
        names = {name for name, element in revolution.Shape.ElementMap.items() if element == face}
        self.assertTrue(names)
        # Generated from the hook's edge at r 2, whose image the jump is (a bare shape's names
        # come from its own indices)
        for name in names:
            tag, source, _ = revolution.Shape.getElementHistory(name)
            self.assertEqual(tag, wall.ID, name)
            edge = wall.Shape.getElement(source)
            for vertex in edge.Vertexes:
                self.assertAlmostEqual(math.hypot(vertex.X, vertex.Y), 2, places=6)
        binder = self.Doc.addObject("PartDesign::SubShapeBinder", "WallReference")
        binder.Support = [(revolution, face)]
        self.Doc.recompute()

        def assertWall(top):
            [face] = self.facesAtRadius(revolution.Shape, 2)
            for name in names:
                self.assertEqual(revolution.Shape.ElementMap.get(name), face, name)
            self.assertEqual(len(binder.Shape.Faces), 1)
            bound = binder.Shape.BoundBox
            self.assertAlmostEqual(bound.ZMin, 0, places=6)
            self.assertAlmostEqual(bound.ZMax, top, places=6)
            self.assertEqual(self.facesAtRadius(binder.Shape, 2), ["Face1"])

        assertWall(2)
        revolution.touch()
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        assertWall(2)
        sketch.setDatum(height, FreeCAD.Units.Quantity("2.5 mm"))
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        assertWall(2.5)

    # A wall with two folds: first contact jumps at both fold radii (r 1.65299 and 2.30091 after the
    # interpolation's overshoot), and both walls are images of the face itself
    twoFoldLegs = (
        (0.5, 1.65, 100, 120),
        (1.65, 1.46, 120, 200),
        (1.46, 2.3, 200, 230),
        (2.3, 2.0, 230, 280),
        (2.0, 3.5, 280, 300),
    )

    @staticmethod
    def wallFaceAt(shape, radius):
        """The name of the shape's largest face lying at `radius` from Z (each wall here has a
        sliver face beside its main one), or None."""
        faces = TestRevolve.facesAtRadius(shape, radius)
        if not faces:
            return None
        return max(faces, key=lambda name: shape.getElement(name).Area)

    def testRevolutionUpToTwoFoldsNamesEachWall(self):
        """The profile x in [1, 3], z in [0, 2] up to a wall with two folds: first contact jumps
        at r 1.653 and 2.301, and the solid is built between two walls, both generated from the
        wall's face (ops#293 D2). Each wall's names hold its own line: a SubShapeBinder of the
        outer wall follows a height edit, and breaks loudly, never moving to the inner wall, when
        x1 goes from 3 to 2.1 and the outer wall leaves the profile (PR 357 review round 1, R1)."""
        from PartDesignTests.TestPad import assertFacesAllNamed

        wall, curve = self.polarWall(self.twoFoldLegs)
        # The curve's radius turns at 1.458, 1.653, 1.999 and 2.301; first contact jumps at the
        # two maxima
        turns = self.radiusTurns(curve, 1, 3)
        self.assertEqual(len(turns), 4)
        inner, outer = turns[1], turns[3]
        self.assertAlmostEqual(inner, 1.653, places=3)
        self.assertAlmostEqual(outer, 2.301, places=3)
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch, height = self.heightProfile(body, 1, 3, 2)
        width = height - 1
        revolution = self.revolveUpTo(body, "Revolution", sketch, (wall, ["Face1"]))
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        self.assertEqual(len(shape.Solids), 1)
        assertFacesAllNamed(self, shape)
        self.assertIsNotNone(self.wallFaceAt(shape, inner))
        outerFace = self.wallFaceAt(shape, outer)
        self.assertIsNotNone(outerFace)
        names = {name for name, element in shape.ElementMap.items() if element == outerFace}
        self.assertTrue(names)
        binder = self.Doc.addObject("PartDesign::SubShapeBinder", "OuterWall")
        binder.Support = [(revolution, outerFace)]
        # A binder of each of the outer wall's edges (its circles and the profile edge's sweep
        # ends, named after the wall's edge): an edge of the inner wall is no successor of
        # one (ops#1334, code siblings)
        edgeBinders = []
        for edge in shape.getElement(outerFace).Edges:
            index = next(i for i, other in enumerate(shape.Edges, 1) if other.isSame(edge))
            edgeBinder = self.Doc.addObject("PartDesign::SubShapeBinder", f"OuterWallEdge{index}")
            edgeBinder.Support = [(revolution, f"Edge{index}")]
            edgeBinders.append(edgeBinder)
        self.assertGreaterEqual(len(edgeBinders), 3)
        self.Doc.recompute()
        for edgeBinder in edgeBinders:
            self.assertTrue(edgeBinder.isValid(), edgeBinder.getStatusString())

        def assertOuterWall(top):
            face = self.wallFaceAt(revolution.Shape, outer)
            for name in names:
                self.assertEqual(revolution.Shape.ElementMap.get(name), face, name)
            self.assertTrue(binder.isValid(), binder.getStatusString())
            self.assertEqual(len(binder.Shape.Faces), 1)
            self.assertEqual(self.facesAtRadius(binder.Shape, outer), ["Face1"])
            self.assertAlmostEqual(binder.Shape.BoundBox.ZMax, top, places=6)

        assertOuterWall(2)
        sketch.setDatum(height, FreeCAD.Units.Quantity("2.5 mm"))
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        assertOuterWall(2.5)

        sketch.setDatum(width, FreeCAD.Units.Quantity("1.1 mm"))
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        self.assertIsNone(self.wallFaceAt(shape, outer))
        innerFace = self.wallFaceAt(shape, inner)
        self.assertIsNotNone(innerFace)
        # The outer wall's names are gone, not moved to the inner wall's face
        for name in names:
            self.assertIsNone(shape.ElementMap.get(name), name)
        # The binder fails loudly: its reference is reported missing, and it doesn't hold the
        # inner wall
        self.assertFalse(binder.isValid())
        self.assertIn("Invalid", binder.State)
        self.assertIn("Missing face reference", binder.getStatusString())
        self.assertEqual(self.facesAtRadius(binder.Shape, inner), [])
        # So do the binders of its edges
        for edgeBinder in edgeBinders:
            self.assertFalse(edgeBinder.isValid(), edgeBinder.Label)
            self.assertIn("Missing edge reference", edgeBinder.getStatusString())

    # A wall with three folds: first contact jumps at r 1.652, 2.300 and 2.901 (after the
    # interpolation's overshoot), and all three walls are images of the face itself
    threeFoldLegs = (
        (0.5, 1.65, 80, 100),
        (1.65, 1.46, 100, 160),
        (1.46, 2.3, 160, 190),
        (2.3, 2.0, 190, 230),
        (2.0, 2.9, 230, 260),
        (2.9, 2.6, 260, 300),
        (2.6, 3.8, 300, 320),
    )

    def testRevolutionUpToThreeFoldsKeepsWallNames(self):
        """The profile x in [1, 2.5], z in [0, 2] up to a wall with three folds holds the walls at
        r 1.652 and 2.300. Moving the profile to x in [1.8, 3.3] (x0 edited, width kept) drops the
        1.652 wall and brings in the 2.901 one, keeping the count of walls: the 2.300 wall's
        names, and a SubShapeBinder of it, stay on the 2.300 wall and never move to the 2.901
        one (ops#293 D2, PR 357 review round 1, V1)."""
        from PartDesignTests.TestPad import assertFacesAllNamed

        wall, curve = self.polarWall(self.threeFoldLegs)
        # The curve's radius turns at 1.459, 1.652, 2.000, 2.300, 2.599 and 2.901; first contact
        # jumps at the three maxima
        turns = self.radiusTurns(curve, 0.6, 3.7)
        self.assertEqual(len(turns), 6)
        first, middle, last = turns[1], turns[3], turns[5]
        self.assertAlmostEqual(first, 1.652, delta=1e-3)
        self.assertAlmostEqual(middle, 2.300, delta=1e-3)
        self.assertAlmostEqual(last, 2.901, delta=1e-3)
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch, height = self.heightProfile(body, 1, 2.5, 2)
        x0 = height - 2
        revolution = self.revolveUpTo(body, "Revolution", sketch, (wall, ["Face1"]))
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        self.assertEqual(len(shape.Solids), 1)
        assertFacesAllNamed(self, shape)
        self.assertIsNotNone(self.wallFaceAt(shape, first))
        self.assertIsNone(self.wallFaceAt(shape, last))
        middleFace = self.wallFaceAt(shape, middle)
        self.assertIsNotNone(middleFace)
        names = {name for name, element in shape.ElementMap.items() if element == middleFace}
        self.assertTrue(names)
        binder = self.Doc.addObject("PartDesign::SubShapeBinder", "MiddleWall")
        binder.Support = [(revolution, middleFace)]
        self.Doc.recompute()
        self.assertTrue(binder.isValid(), binder.getStatusString())
        self.assertEqual(self.facesAtRadius(binder.Shape, middle), ["Face1"])

        sketch.setDatum(x0, FreeCAD.Units.Quantity("1.8 mm"))
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.BoundBox.XMax, 3.3, places=6)
        assertFacesAllNamed(self, shape)
        self.assertIsNone(self.wallFaceAt(shape, first))
        self.assertIsNotNone(self.wallFaceAt(shape, last))
        middleFace = self.wallFaceAt(shape, middle)
        self.assertIsNotNone(middleFace)
        # The 2.300 wall's names still find it, not the 2.901 wall that took the other's place
        for name in names:
            self.assertEqual(shape.ElementMap.get(name), middleFace, name)
        self.assertTrue(binder.isValid(), binder.getStatusString())
        self.assertEqual(len(binder.Shape.Faces), 1)
        self.assertEqual(self.facesAtRadius(binder.Shape, middle), ["Face1"])
        self.assertEqual(self.facesAtRadius(binder.Shape, last), [])

    def testRevolutionUpToCylinderRingAroundProfile(self):
        """The profile x in [1.2, 1.8], z in [0.7, 1.3] up to a whole cylinder of radius 1 along
        X through (0, 1.5, 1): every circle of the profile crosses it twice, and its silhouette
        under the rotation is a ring round the profile's image, not in it, so first contact moves
        smoothly: the sweep is right and no refusal is false (ops#293 round 5, F12/F14). The
        point (r, z) first meets the cylinder's near side y = 1.5 - sqrt(1 - (z - 1)^2) at
        asin(y / r) turning forward, pi + asin(y / r) Reversed. The cylinder is turned about its
        own axis so its seam crosses where the circles meet it in one of the turns."""
        steps = 200
        width = 0.6 / steps
        forward = 0.0
        backward = 0.0
        for i in range(steps):
            r = 1.2 + (i + 0.5) * width
            for j in range(steps):
                z = 0.7 + (j + 0.5) * width
                y = 1.5 - math.sqrt(1 - (z - 1) ** 2)
                forward += r * math.asin(y / r) * width * width
                backward += r * (math.pi + math.asin(y / r)) * width * width
        for turned in (0, 90, 180, 270):
            for reversed_, expected in ((False, forward), (True, backward)):
                with self.subTest(turned=turned, reversed_=reversed_):
                    surface = Part.Cylinder()
                    surface.Radius = 1
                    surface.Center = FreeCAD.Vector(0, 1.5, 1)
                    surface.Axis = FreeCAD.Vector(1, 0, 0)
                    face = surface.toShape(0, 2 * math.pi, -3, 3)
                    face.rotate(FreeCAD.Vector(0, 1.5, 1), FreeCAD.Vector(1, 0, 0), turned)
                    tube = self.Doc.addObject("Part::Feature", "Tube")
                    tube.Shape = face
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    sketch = self.rectProfile(body, 1.2, 1.8, 0.7, 1.3)
                    revolution = self.revolveUpTo(
                        body, "Revolution", sketch, (tube, ["Face1"]), reversed_
                    )
                    self.assertTrue(revolution.isValid(), revolution.getStatusString())
                    self.assertAlmostEqual(revolution.Shape.Volume, expected, places=4)

    def testRevolutionUpToPlaneJustBehindProfile(self):
        """A planar face in the half-plane 358 or 356 degrees round from the profile (radii 0.5
        to 3.5, z -1 to 3): profileAcross() turns that far before it meets it. BRepFeat swept
        357 degrees only, so up to a face in the last 3 degrees it gave a tool short of the face
        or failed (the critic's finding 2, F15). The sweep turns 2 pi - 1e-4: the result is the
        turn by Pappus, the angle times the area 4 times the centroid's radius 2 (ops#293 round 5).
        """
        for degrees in (356, 358):
            for kind in ("Revolution", "Groove"):
                with self.subTest(degrees=degrees, kind=kind):
                    angle = math.radians(degrees)
                    corners = [
                        FreeCAD.Vector(r * math.cos(angle), r * math.sin(angle), z)
                        for r, z in ((0.5, -1), (3.5, -1), (3.5, 3), (0.5, 3))
                    ]
                    stop = self.Doc.addObject("Part::Feature", "Stop")
                    stop.Shape = Part.Face(Part.makePolygon(corners + corners[:1]))
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    if kind == "Groove":
                        disk = body.newObject("PartDesign::AdditiveCylinder", "Disk")
                        disk.Radius = 5
                        disk.Height = 4
                        disk.Placement = FreeCAD.Placement(
                            FreeCAD.Vector(0, 0, -1), FreeCAD.Rotation()
                        )
                        self.Doc.recompute()
                    feature = self.revolveProfileUpTo(body, kind, "One side", (stop, ["Face1"]))
                    self.assertTrue(feature.isValid(), feature.getStatusString())
                    tool = angle * 4 * 2
                    volume = tool if kind == "Revolution" else 100 * math.pi - tool
                    self.assertAlmostEqual(feature.Shape.Volume, volume, places=5)

    def testRevolutionUpToFaceOfTheBase(self):
        """Up to a plane face of the base, which the tool's end face lies on (the coincident
        faces of a fuse or cut, which BRepFeat glues): profileAcross() turned a quarter turn, 4 pi,
        either way, against the box x in [-4, 0], y in [-4, 4], z in [-1, 3] (a Revolution, 128 +
        4 pi), from inside the box x in [0, 4] (a Groove, 128 - 4 pi), and from the face y = 0 of
        the box x in [0, 4], y in [0, 4] or its mirror (a Groove whose start and end both lie on
        the base's faces, 64 - 4 pi). The sweep's fuse and cut give these, valid, one solid, with
        the faces the base and the turn make (ops#293 round 5, the coincident-face probe)."""
        cases = (
            ("Revolution", (-4, 0), (-4, 4), 128 + 4 * math.pi, 11),
            ("Groove", (0, 4), (-4, 4), 128 - 4 * math.pi, 11),
            ("Groove", (0, 4), None, 64 - 4 * math.pi, 10),
        )
        for kind, xs, ys, volume, faces in cases:
            for reversed_ in (False, True):
                with self.subTest(kind=kind, ys=ys, reversed_=reversed_):
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    span = ys if ys else ((-4, 0) if reversed_ else (0, 4))
                    block, face = self.boxUpTo(body, xs, span, (-1, 3), 0)
                    feature = self.revolveProfileUpTo(
                        body, kind, "One side", (block, [face]), reversed_=reversed_
                    )
                    self.assertTrue(feature.isValid(), feature.getStatusString())
                    self.assertEqual(len(feature.Shape.Solids), 1)
                    self.assertAlmostEqual(feature.Shape.Volume, volume, places=6)
                    self.assertEqual(len(feature.Shape.Faces), faces)

    def testRevolutionUpToFaceAboutAxisOffProfilePlane(self):
        """The profile x in [-0.4, 2], z in [0, 2] on XZ turned about the line x = 0, y = 1 along
        Z, off the profile's plane: each circle comes back to the plane at the point's mirror
        image across x = 0, which lies in the profile for x in [-0.4, 0.4], so the sweep overlaps
        itself. It fails saying so (the critic's finding 6, ops#293 round 5). The profile x in
        [1, 2] never comes back into itself, and stops at the box face x = -0.5: the point (x, z)
        at radius R = sqrt(x^2 + 1) from the line starts at the angle atan2(-1, x) and meets the
        face at acos(-0.5 / R). The circles cross the profile's plane at a slant, so an element
        of area sweeps x, not R, times the angle."""
        steps = 400
        width = 1.0 / steps
        expected = 0.0
        for i in range(steps):
            x = 1 + (i + 0.5) * width
            radius = math.hypot(x, 1)
            expected += x * (math.acos(-0.5 / radius) - math.atan2(-1, x)) * width * 2
        for x0, x1 in ((-0.4, 2), (1, 2)):
            with self.subTest(x0=x0, x1=x1):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                block, face = self.boxUpTo(body, (-5, -0.5), (-6, 8), (-1, 3), -0.5)
                line = body.newObject("PartDesign::Line", "Axis")
                line.MapMode = "Deactivated"
                line.Placement = FreeCAD.Placement(FreeCAD.Vector(0, 1, 0), FreeCAD.Rotation())
                sketch = self.rectProfile(body, x0, x1, 0, 2)
                revolution = self.revolveUpTo(
                    body, "Revolution", sketch, (block, [face]), axis=(line, [""])
                )
                if x0 > 0:
                    self.assertTrue(revolution.isValid(), revolution.getStatusString())
                    tool = revolution.Shape.Volume - 4.5 * 14 * 4
                    self.assertAlmostEqual(tool, expected, places=4)
                else:
                    self.assertFalse(revolution.isValid())
                    self.assertIn("come back to the profile's plane", revolution.getStatusString())

    def testRevolutionUpToLinkOfTwoFaces(self):
        """Walls y = 0.5 and y = 1, x in [0, 4], z in [-1, 3], in one Part::Feature, and the
        profile x in [1, 3], z in [0, 2] turned about Z: each point at radius r meets the nearer
        wall first, at asin(0.5 / r). An up-to link naming both faces went up to the first one
        named alone: up to y = 1, through the wall y = 0.5, with no error (ops#304). It fails
        now, either order, Revolution and Groove; one face still works."""

        def wall(y):
            corners = [FreeCAD.Vector(x, y, z) for x, z in ((0, -1), (4, -1), (4, 3), (0, 3))]
            return Part.Face(Part.makePolygon(corners + corners[:1]))

        walls = self.Doc.addObject("Part::Feature", "Walls")
        walls.Shape = Part.makeCompound([wall(0.5), wall(1)])
        self.Doc.recompute()
        names = {
            round(f.BoundBox.Center.y, 6): "Face%d" % (i + 1)
            for i, f in enumerate(walls.Shape.Faces)
        }
        near, far = names[0.5], names[1]
        nearTool = self.midpointIntegral(lambda r: 2 * r * math.asin(0.5 / r), 1, 3)
        for kind in ("Revolution", "Groove"):
            for faces in ([near], [far, near], [near, far]):
                with self.subTest(kind=kind, faces=faces):
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    base = 0
                    if kind == "Groove":
                        self.boxUpTo(body, (-4, 4), (-4, 4), (0, 2), -4)
                        base = 128
                    sketch = self.rectProfile(body, 1, 3, 0, 2)
                    revolution = self.revolveUpTo(body, kind, sketch, (walls, faces))
                    if len(faces) == 1:
                        self.assertTrue(revolution.isValid(), revolution.getStatusString())
                        self.assertAlmostEqual(
                            abs(revolution.Shape.Volume - base), nearTool, places=4
                        )
                    else:
                        self.assertFalse(revolution.isValid())
                        self.assertIn("names several faces", revolution.getStatusString())

    @staticmethod
    def sweptByTheProfile(sides=1):
        """The volume swept by the profile of revolveUpToTheCylinderSide() until the cylinder's
        wall, per side: the profile is x 6..10 from the axis (x = 14) and 3 high, and at distance
        rho from the axis it turns by phi(rho) before it is at distance 10 from the cylinder's
        axis, (14 + rho cos phi)^2 + (rho sin phi)^2 = 100, that is cos phi =
        -(96 + rho^2) / (28 rho). The volume is 3 * integral of rho phi(rho) d rho from 6 to 10
        (Simpson's rule); 228.05374 for one side."""
        n = 200
        h = (10 - 6) / n

        def f(rho):
            return 3 * rho * math.acos(-(96 + rho**2) / (28 * rho))

        total = f(6) + f(10)
        total += sum((4 if i % 2 else 2) * f(6 + i * h) for i in range(1, n))
        return sides * total * h / 3

    def revolveUpToTheCylinderSide(self, kind, sideType="One side", named=False):
        # ops#347: a cylinder r 10 h 15 as the Body's BaseFeature (a Part::Feature, or with
        # named a Pad of a circle, which has an element map), the profile x 20..24,
        # z 12..15 (its top flush with the cylinder's), revolved about the vertical at x = 14 up to
        # the cylinder's side (Two sides: on both, the sides mirror each other in the plane y = 0).
        # Unfixed, the sweep's split by the face raised a vertex of the base's by an ULP
        # (Revolution) and added a curve on a surface to its edges (Groove), in the base feature's
        # stored shape and the Part::Feature's
        from PartDesignTests.TestPad import assertBasesKept, holdBases, toleranceState

        V = FreeCAD.Vector
        body = self.Doc.addObject("PartDesign::Body", "Body")
        if named:
            circle = body.newObject("Sketcher::SketchObject", "CylinderSketch")
            circle.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10), False)
            baseFeature = body.newObject("PartDesign::Pad", "Cylinder")
            baseFeature.Profile = circle
            baseFeature.Length = 15
            base = baseFeature
        else:
            base = self.Doc.addObject("Part::Feature", "Cylinder")
            base.Shape = Part.makeCylinder(10, 15)
            baseFeature = body.newObject("PartDesign::FeatureBase", "BaseFeature")
            baseFeature.BaseFeature = base
        self.Doc.recompute()
        side = next(
            "Face%d" % i
            for i, f in enumerate(baseFeature.Shape.Faces, 1)
            if f.Surface.TypeId == "Part::GeomCylinder"
        )
        held = holdBases(base, baseFeature) if base is not baseFeature else holdBases(base)
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        # Sketch x is world x, y is z; its V axis the vertical at x = 14
        sketch.Placement = FreeCAD.Placement(V(14, 0, 0), FreeCAD.Rotation(V(1, 0, 0), 90))
        corners = [V(6, 12, 0), V(10, 12, 0), V(10, 15, 0), V(6, 15, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
        for i in range(4):
            sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
        # The sweep added curves on surfaces to the profile's edges, the sketch's stored shape's
        self.Doc.recompute()
        held += holdBases(sketch)
        feature = body.newObject("PartDesign::" + kind, kind)
        feature.Profile = sketch
        feature.ReferenceAxis = (sketch, ["V_Axis"])
        feature.SideType = sideType
        feature.Type = "UpToFace"
        feature.UpToFace = (baseFeature, [side])
        if sideType == "Two sides":
            feature.Type2 = "UpToFace"
            feature.UpToFace2 = (baseFeature, [side])
        self.Doc.recompute()
        self.assertTrue(feature.isValid(), feature.getStatusString())
        assertBasesKept(self, held)
        self.assertTrue(feature.Shape.isValid())
        # The tool as the unfixed build swept it
        sides = 2 if sideType == "Two sides" else 1
        self.assertAlmostEqual(feature.AddSubShape.Volume, self.sweptByTheProfile(sides), places=4)
        self.assertAlmostEqual(self.sweptByTheProfile(), 228.05374, places=5)
        if named:
            from PartDesignTests.TestPad import (
                assertFacesAllNamed,
                assertNamesSurvive,
                topologyCounts,
            )

            # The tool's top is flush with the cylinder's: the refined result has one top face
            expected = baseFeature.Shape.fuse(feature.AddSubShape)
            if feature.Refine:
                expected = expected.removeSplitter()
            if kind == "Groove":
                expected = baseFeature.Shape
            self.assertEqual(topologyCounts(feature.Shape), topologyCounts(expected))
            assertFacesAllNamed(self, feature.Shape)
            # The cylinder's bottom face is the one the tool does not meet; the wall and the
            # top are touched by it
            assertNamesSurvive(self, baseFeature.Shape, feature.Shape, 1, [(2, 15)])
        return baseFeature, feature

    def testRevolutionUpToFaceLeavesTheBaseAlone(self):
        base, revolution = self.revolveUpToTheCylinderSide("Revolution")
        self.assertAlmostEqual(
            revolution.Shape.Volume,
            base.Shape.Volume + revolution.AddSubShape.Volume,
            places=6,
        )

    def testGrooveUpToFaceLeavesTheBaseAlone(self):
        # The tool is outside the cylinder: the groove removes nothing
        base, groove = self.revolveUpToTheCylinderSide("Groove")
        self.assertAlmostEqual(groove.Shape.Volume, base.Shape.Volume, places=6)

    def testRevolutionUpToFaceOnBothSidesLeavesTheBaseAlone(self):
        """ops#347, review of fork PR 321, round 1: Two sides, each up to the face (UpToFace2),
        on a named base (a Pad of a circle): both sweeps run on the copies."""
        for named in (False, True):
            with self.subTest(named=named):
                self.tearDown()
                self.Doc = FreeCAD.newDocument("PartDesignTestRevolve")
                base, revolution = self.revolveUpToTheCylinderSide(
                    "Revolution", "Two sides", named
                )
                self.assertAlmostEqual(
                    revolution.Shape.Volume,
                    base.Shape.Volume + revolution.AddSubShape.Volume,
                    places=6,
                )

    def testRevolutionUpToFaceKeepsTheNamedBaseNames(self):
        """ops#347, review of fork PR 321, round 1: the same on a named base, one side."""
        base, revolution = self.revolveUpToTheCylinderSide("Revolution", named=True)
        self.assertAlmostEqual(
            revolution.Shape.Volume,
            base.Shape.Volume + revolution.AddSubShape.Volume,
            places=6,
        )

    def testRevolutionUpToFaceSymmetricOnALongWave(self):
        """A Symmetric Revolution up to a bounded wall on a profile of a long curved B-spline,
        whose volume checks integrate over knot spans (ops#428, fork PR 371 round 2).

        The profile on XZ runs from x = 10 to the wave x = 15 + 4 (1 - cos(2 pi z / 10)),
        z = 0..100, one cubic B-spline of 100 spans, and is revolved about the z axis. The wall is
        the face x = 0, y in [0.5, 40] of a Part::Plane: a quarter turn on the first side, mirrored
        to y < 0. The oracles need no mass integration: the half ring x >= 0 out to the wave's
        largest radius, 23, both end faces on x = 0 with outward normals -x, and material between
        the radii 10 and 15 on both sides, none on x < 0."""
        spans = 100
        V = FreeCAD.Vector
        points = [V(15 + 4 * (1 - math.cos(2 * math.pi * z / 10)), z, 0) for z in range(spans + 1)]
        wave = Part.BSplineCurve()
        wave.interpolate(points)
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        sketch.AttachmentSupport = (self.Doc.getObject("XZ_Plane"), [""])
        sketch.MapMode = "FlatFace"
        sketch.addGeometry(wave, False)
        corners = [points[-1], V(10, spans, 0), V(10, 0, 0), points[0]]
        for a, b in zip(corners, corners[1:]):
            sketch.addGeometry(Part.LineSegment(a, b), False)
        plane = self.Doc.addObject("Part::Plane", "Wall")
        plane.Length = spans + 2
        plane.Width = 39.5
        plane.Placement = FreeCAD.Placement(V(0, 0.5, spans + 1), FreeCAD.Rotation(V(0, 1, 0), 90))
        self.Doc.recompute()
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Type = "UpToFace"
        revolution.UpToFace = (plane, ["Face1"])
        revolution.SideType = "Symmetric"
        revolution.Refine = False
        self.Doc.recompute()
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        box = shape.optimalBoundingBox(False, False)  # not the GUI's mesh (ops#259)
        self.assertAlmostEqual(box.XMin, 0, places=6)
        self.assertAlmostEqual(box.XMax, 23, places=3)
        self.assertAlmostEqual(box.YMax, 23, places=3)
        self.assertAlmostEqual(box.YMin, -box.YMax, places=6)
        self.assertAlmostEqual(box.ZMin, 0, places=6)
        self.assertAlmostEqual(box.ZMax, spans, places=6)
        ends = sorted(
            ("y+" if face.BoundBox.YMin > 0 else "y-", round(face.normalAt(0, 0).x, 9))
            for face in shape.Faces
            if face.Surface.TypeId == "Part::GeomPlane"
            and face.BoundBox.XMax - face.BoundBox.XMin < 1e-7
            and abs(face.BoundBox.XMin) < 1e-6
        )
        self.assertEqual(ends, [("y+", -1.0), ("y-", -1.0)])
        # 1 mm cubes at radii 11.3 to 12.8, between the cylinder r = 10 and the wave: inside the
        # revolution on both sides of the profile plane, so their common volumes are exact
        for x, y, inside in ((8, 8, 1), (8, -9, 1), (-9, 8, 0), (-9, -9, 0)):
            cube = Part.makeBox(1, 1, 1, V(x, y, spans / 2))
            self.assertAlmostEqual(shape.common(cube).Volume, inside, places=6, msg=(x, y))

    def _tangentAxisBody(self, profile, base=None, setup=None):
        """A Pad of `base` (default `profile`; sketch geometry on XY) 10 high, then a Revolution of
        `profile` on the Pad's top (z = 10) by 45 degrees (or as `setup` sets it) about the
        sketch's H axis, the line y = 0, z = 10, which the profile touches at one point,
        (0, 0, 10), inside one edge."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        xy = self.Doc.getObject("XY_Plane")
        pad_sketch = body.newObject("Sketcher::SketchObject", "PadProfile")
        pad_sketch.AttachmentSupport = (xy, [""])
        pad_sketch.MapMode = "FlatFace"
        for geometry in (base or profile)():
            pad_sketch.addGeometry(geometry, False)
        self.Doc.recompute()
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = pad_sketch
        pad.Length = 10
        self.Doc.recompute()
        sketch = body.newObject("Sketcher::SketchObject", "RevolveProfile")
        sketch.AttachmentSupport = (xy, [""])
        sketch.MapMode = "FlatFace"
        sketch.AttachmentOffset = FreeCAD.Placement(FreeCAD.Vector(0, 0, 10), FreeCAD.Rotation())
        for geometry in profile():
            sketch.addGeometry(geometry, False)
        self.Doc.recompute()
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["H_Axis"])
        revolution.Angle = 45
        revolution.Refine = False
        if setup:
            setup(revolution)
        self.Doc.recompute()
        return body, revolution

    def _assertExactSolid(self, feature, volume, area=None, faces=None):
        self.assertTrue(feature.isValid(), feature.getStatusString())
        shape = feature.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        try:
            shape.check(True)  # the boolean checker: a pinch without a vertex is a self-intersection
        except Exception as error:
            self.fail("%s: %s" % (feature.Name, error))
        self.assertAlmostEqual(shape.Volume, volume, places=4)
        if area is not None:
            self.assertAlmostEqual(shape.Area, area, places=4)
        if faces is not None:
            self.assertEqual(len(shape.Faces), faces)

    def testRevolutionAboutAxisTangentToCircle(self):
        """A circle revolved about a line tangent to it, added to a cylinder (P4, ops#640; Onshape
        case RV1: one solid, V 1093.8233, A 594.609, F 4). The circle r 5 at (0, 5) touches the axis
        at (0, 0, 10), where the revolved face pinches. Its start disc is the cylinder's top, so the
        cylinder's side and bottom, the revolved face and the end disc remain; Pappus gives the
        added volume and area (centroid and circle centre at 5 from the axis). A later Pocket, the
        slab x 1..3 from z = 8 up, cuts the cylinder 2 deep and the revolved part wholly, each by
        the circle's strip x 1..3 (its centroid also at 5 from the axis)."""
        V = FreeCAD.Vector
        body, revolution = self._tangentAxisBody(lambda: [Part.Circle(V(0, 5, 0), V(0, 0, 1), 5)])
        r = 5
        disc = math.pi * r * r
        turn = math.pi / 4
        volume = disc * 10 + disc * r * turn
        area = 2 * math.pi * r * 10 + disc + 2 * math.pi * r * r * turn + disc
        self._assertExactSolid(revolution, volume, area, faces=4)

        def chord(x):
            return x * math.sqrt(r * r - x * x) + r * r * math.asin(x / r)

        strip = chord(3) - chord(1)
        cut = body.newObject("Sketcher::SketchObject", "SlabProfile")
        cut.AttachmentSupport = (self.Doc.getObject("XY_Plane"), [""])
        cut.MapMode = "FlatFace"
        cut.AttachmentOffset = FreeCAD.Placement(V(0, 0, 20), FreeCAD.Rotation())
        corners = [V(1, -1, 0), V(3, -1, 0), V(3, 11, 0), V(1, 11, 0)]
        for a, b in zip(corners, corners[1:] + corners[:1]):
            cut.addGeometry(Part.LineSegment(a, b), False)
        self.Doc.recompute()
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = cut
        pocket.Length = 12
        pocket.Refine = False
        self.Doc.recompute()
        self._assertExactSolid(pocket, volume - strip * 2 - strip * r * turn)

    def testRevolutionAboutAxisTangentToArc(self):
        """As the circle above, with a half disc whose arc touches the axis at its middle: the
        touch point is inside an open edge (P4, ops#640). The half disc r 5 about (0, 5) lies on
        the axis's side, its centroid at 5 - 4 r / (3 pi) from the axis."""
        V = FreeCAD.Vector
        r = 5

        def half_disc():
            arc = Part.ArcOfCircle(Part.Circle(V(0, r, 0), V(0, 0, 1), r), math.pi, 2 * math.pi)
            return [arc, Part.LineSegment(V(r, r, 0), V(-r, r, 0))]

        _, revolution = self._tangentAxisBody(half_disc)
        half = math.pi * r * r / 2
        centroid = r - 4 * r / (3 * math.pi)
        self._assertExactSolid(revolution, half * 10 + half * centroid * math.pi / 4)

    def _tangentCircleBothWays(self, setup):
        """The tangent circle turned both ways from its plane (P4, ops#640). Turned as one
        primitive from one end, the circle's own place lay inside the revolved face, on the base's
        top, and the fuse came out wrong but up to date (Symmetric 90 on the cylinder: V 1343.05
        for 1096.34). Here the base is the box x -6..6, y 0..11, z 0..10, whose top edge y = 0 is
        the axis: the part turned below z = 10 lies wholly inside the box (its points are
        (x, y cos t, 10 - y sin t) with x, y in the disc), so the result is the box plus the 45
        degrees turned above it, by Pappus."""
        V = FreeCAD.Vector
        r = 5

        def box():
            corners = [V(-6, 0, 0), V(6, 0, 0), V(6, 11, 0), V(-6, 11, 0)]
            return [Part.LineSegment(a, b) for a, b in zip(corners, corners[1:] + corners[:1])]

        _, revolution = self._tangentAxisBody(
            lambda: [Part.Circle(V(0, r, 0), V(0, 0, 1), r)], box, setup
        )
        self._assertExactSolid(revolution, 12 * 11 * 10 + math.pi * r * r * r * math.pi / 4)

    def testRevolutionSymmetricAboutAxisTangentToCircle(self):
        def setup(revolution):
            revolution.SideType = "Symmetric"
            revolution.Angle = 90

        self._tangentCircleBothWays(setup)

    def testRevolutionTwoSidesAboutAxisTangentToCircle(self):
        def setup(revolution):
            revolution.SideType = "Two sides"
            revolution.Angle2 = 30

        self._tangentCircleBothWays(setup)

    def testRevolutionAboutAxisNearlyTangentToCircle(self):
        """The circle 1e-8 short of the axis, inside the edge's tolerance, is as tangent (P4,
        ops#640). Short of the axis by as little as 1e-15, the turn left a hole of that radius at
        the pole and the solid came out empty; it is moved to cross the axis by 1e-10. The Pad's
        circle stays tangent; the volume is RV1's within the gap's effect (about 1e-6)."""
        V = FreeCAD.Vector
        r = 5
        _, revolution = self._tangentAxisBody(
            lambda: [Part.Circle(V(0, r + 1e-8, 0), V(0, 0, 1), r)],
            lambda: [Part.Circle(V(0, r, 0), V(0, 0, 1), r)],
        )
        disc = math.pi * r * r
        self._assertExactSolid(revolution, disc * 10 + disc * r * math.pi / 4)

    def _tangentCircleBothWaysAwayFromTheBase(self, setup):
        """The tangent circle turned both ways, its base a Pad far from it: built as one primitive,
        so its revolved face stays one face, as Onshape's (kernel-6 review T1: built as two sides
        from the plane, the face came out in two, and a reference to it kept one half). The Pad
        (r 2, 10 high) has 3 faces; the revolve adds its revolved face and two end discs."""
        V = FreeCAD.Vector
        r = 5
        _, revolution = self._tangentAxisBody(
            lambda: [Part.Circle(V(0, r, 0), V(0, 0, 1), r)],
            lambda: [Part.Circle(V(50, 50, 0), V(0, 0, 1), 2)],
            setup,
        )
        disc = math.pi * r * r
        turned = math.radians(revolution.Angle.Value)
        if revolution.SideType == "Two sides":
            turned += math.radians(revolution.Angle2.Value)
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        shape = revolution.Shape
        self.assertTrue(shape.isValid())
        shape.check(True)
        self.assertEqual(len(shape.Solids), 2)  # the Pad and the revolved solid, apart
        self.assertAlmostEqual(shape.Volume, math.pi * 4 * 10 + disc * r * turned, places=4)
        self.assertEqual(len(shape.Faces), 6)

    def testRevolutionSymmetricAboutTangentAxisAwayFromTheBaseKeepsOneFace(self):
        def setup(revolution):
            revolution.SideType = "Symmetric"
            revolution.Angle = 90

        self._tangentCircleBothWaysAwayFromTheBase(setup)

    def testRevolutionTwoSidesAboutTangentAxisAwayFromTheBaseKeepsOneFace(self):
        def setup(revolution):
            revolution.SideType = "Two sides"
            revolution.Angle2 = 30

        self._tangentCircleBothWaysAwayFromTheBase(setup)

    def _aboutTheVAxis(self, revolution):
        revolution.ReferenceAxis = (self.Doc.getObject("RevolveProfile"), ["V_Axis"])

    def testRevolutionSymmetricAboutAxisTangentAtCircleSeam(self):
        """The tangent circle with its seam vertex at the touch: the circle r 5 at (-5, 0) about the
        sketch's V axis, x = 0 (a sketch circle's seam is at its +x point, here (0, 0)). The touch
        then needed no vertex, and the profile wasn't seen as touching: Symmetric took the one
        primitive and came out wrong but up to date (kernel-6 review T3: V 785.398 on the
        cylinder, for 1096.34). As _tangentCircleBothWays, with the box x -11..0, y -6..6."""
        V = FreeCAD.Vector
        r = 5

        def box():
            corners = [V(-11, -6, 0), V(0, -6, 0), V(0, 6, 0), V(-11, 6, 0)]
            return [Part.LineSegment(a, b) for a, b in zip(corners, corners[1:] + corners[:1])]

        def setup(revolution):
            self._aboutTheVAxis(revolution)
            revolution.SideType = "Symmetric"
            revolution.Angle = 90

        _, revolution = self._tangentAxisBody(
            lambda: [Part.Circle(V(-r, 0, 0), V(0, 0, 1), r)], box, setup
        )
        self._assertExactSolid(revolution, 11 * 12 * 10 + math.pi * r * r * r * math.pi / 4)

    def testRevolutionNearlyTangentCircleSeamAtTouch(self):
        """As testRevolutionAboutAxisNearlyTangentToCircle, with the circle's seam vertex at the
        touch (about the V axis): the move across the axis was dropped there, and the feature
        was Valid with an empty shape (kernel-6 review T4)."""
        V = FreeCAD.Vector
        r = 5
        _, revolution = self._tangentAxisBody(
            lambda: [Part.Circle(V(-r - 1e-8, 0, 0), V(0, 0, 1), r)],
            lambda: [Part.Circle(V(-r, 0, 0), V(0, 0, 1), r)],
            self._aboutTheVAxis,
        )
        disc = math.pi * r * r
        self._assertExactSolid(revolution, disc * 10 + disc * r * math.pi / 4)

    # The thread's depth. Designed values: wall r 100, pitch 2, a triangle 1 high and 0.5 deep, 1.75
    # turns. The wall is large and the thread shallow on purpose: the check's fixed-point measure
    # errs by a part of the flanks' terms (4.5e4 mm^3 here, growing with the wall's radius), and
    # the change it has to see, the cap's material, shrinks with the depth squared
    D = 0.5

    def _threadStartCap(self, inner):
        """A tube's thread, a triangle (1 high, D deep) swept by a helix of pitch 2 about Z on
        the wall r 100 (outside it, or inside the bore), and the Revolution of the thread's start
        face (the profile, on the XZ plane) 180 degrees about its edge on the wall: a thread end
        rounded off as Onshape builds it (ops#640 replica, rb30). The wall cylinder passes through
        the revolution's axis, which the cones' apexes touch."""
        V = FreeCAD.Vector
        D = self.D
        R = 100.0
        body = self.Doc.addObject("PartDesign::Body", "Body")
        origin = {f.Role: f for f in body.Origin.OriginFeatures}
        tube = body.newObject("Sketcher::SketchObject", "Tube")
        tube.AttachmentSupport = [(origin["XY_Plane"], "")]
        tube.MapMode = "FlatFace"
        for radius in (R + 5, R) if inner else (R, R - 5):
            tube.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), radius))
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = tube
        pad.Length = 6.0
        profile = body.newObject("Sketcher::SketchObject", "Profile")
        profile.AttachmentSupport = [(origin["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        tip = R - D if inner else R + D
        corners = [V(R, 1, 0), V(R, 2, 0), V(tip, 1.5, 0)]
        for a, b in zip(corners, corners[1:] + corners[:1]):
            profile.addGeometry(Part.LineSegment(a, b))
        helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
        helix.Profile = profile
        helix.ReferenceAxis = (origin["Z_Axis"], [""])
        helix.Mode = "pitch-height-angle"
        helix.Pitch = 2.0
        helix.Height = 3.5  # 1.75 turns: the end face is not on the start plane
        helix.Refine = True
        self.Doc.recompute()
        base = helix.Shape
        self.assertTrue(base.isValid())
        # the start face: the plane triangle with the wall edge (x = R, z 1..2)
        capIndex = [
            i
            for i, f in enumerate(base.Faces)
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.Area - 0.5 * D) < 1e-6
            and abs(f.CenterOfMass.y) < 1e-6
        ]
        self.assertEqual(len(capIndex), 1)
        wallIndex = [
            j
            for j, e in enumerate(base.Edges)
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.Length - 1) < 1e-6
            and e.CenterOfMass.distanceToPoint(V(R, 0, 1.5)) < 1e-6
        ]
        self.assertEqual(len(wallIndex), 1)
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = (helix, ["Face%d" % (capIndex[0] + 1)])
        revolution.ReferenceAxis = (helix, ["Edge%d" % (wallIndex[0] + 1)])
        revolution.Angle = 180
        revolution.Reversed = True
        self.Doc.recompute()
        return R, base, revolution

    @staticmethod
    def _capRevolvedInTheWall(R, inner):
        """The volume of the revolved cap that lies in the wall: at distance rho from the axis on
        the wall, the half turn from the cap is in the wall where cos t < -s rho / (2 R), s = 1 for
        an outer thread (the cap points out of the wall), -1 for an inner one"""
        s = -1 if inner else 1
        D = TestRevolve.D
        steps = 400
        total = 0.0
        for i in range(steps):
            z = (i + 0.5) / steps
            depth = D * (1 - abs(z - 0.5) / 0.5)
            for j in range(steps):
                rho = (j + 0.5) * depth / steps
                turn = math.pi - math.acos(-s * rho / (2 * R))
                total += rho * turn * (depth / steps) / steps
        return total

    def testThreadCapRevolvedOutwardBuildsAsOnshape(self):
        """An outer thread's start face revolved outward, then into the wall: half the half
        double-cone lies in the wall. The fuse was right (valid, the exact material added), but
        the result check measured its volume change with OCCT's fixed-point integration over the
        whole thread flanks and the wall it changed (terms of 4.5e4 mm^3), -0.595 for +0.0655, and
        refused it: "adding material made the part smaller" (ops#640 replica, rb30)."""
        R, base, revolution = self._threadStartCap(inner=False)
        tool = revolution.AddSubShape
        # outward: away from the thread, which runs on towards +y. A half turn's centre of mass
        # lies D / pi off the axis
        self.assertAlmostEqual(tool.CenterOfMass.y, -self.D / math.pi, places=5)
        # a half turn of the triangle about its wall edge: two half cones, radius D, height 1/2 each
        self.assertAlmostEqual(tool.Volume, math.pi * self.D * self.D / 6, places=5)
        self.assertTrue(revolution.isValid(), revolution.getStatusString())
        result = revolution.Shape
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        added = tool.Volume - self._capRevolvedInTheWall(R, inner=False)
        # half the tool and a little more, the wall curving away from it: to first order in D / R
        self.assertAlmostEqual(
            added, math.pi * self.D**2 / 12 + self.D**3 / (24 * R), delta=1e-6
        )
        self.assertAlmostEqual(result.cut(base).Volume, added, delta=1e-5)
        self.assertLess(base.cut(result).Volume, 1e-6)

    def testThreadCapRevolvedIntoTheThreadIsNeverWrong(self):
        """An inner thread's start face revolved into the thread: the tool lies in the part, and
        Onshape leaves it as it was. OCCT's fuse gives two solids, inside out; the feature stops
        with an error, never with that solid (ops#640 replica, rb30; F2 of its diagnosis)."""
        _, base, revolution = self._threadStartCap(inner=True)
        self.assertAlmostEqual(revolution.AddSubShape.CenterOfMass.y, self.D / math.pi, places=5)
        if revolution.isValid():
            result = revolution.Shape
            self.assertTrue(result.isValid())
            self.assertEqual(len(result.Solids), 1)
            self.assertLess(result.cut(base).Volume, 1e-5)
            self.assertLess(base.cut(result).Volume, 1e-5)
        else:
            self.assertIn("geometry kernel", revolution.getStatusString())

    def _threadEndFlushWithTheWall(self, R, pitch, width, tip, turn):
        """A thread on a tube's outside, cut off across at `turn` degrees down to the wall and not
        into it; the cut face turned 240 degrees, symmetric, about the line through its two corners
        on the wall. Returns the thread's feature and the Revolution (ops#739)."""
        V = FreeCAD.Vector
        depth = 0.8
        body = self.Doc.addObject("PartDesign::Body", "Body")
        origin = {f.Role: f for f in body.Origin.OriginFeatures}

        def sketch(plane, geometry):
            result = body.newObject("Sketcher::SketchObject", "Sketch")
            result.AttachmentSupport = [(origin[plane], "")]
            result.MapMode = "FlatFace"
            for curve in geometry:
                result.addGeometry(curve)
            return result

        circles = [Part.Circle(V(0, 0, 0), V(0, 0, 1), r) for r in (R, R - 5)]
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sketch("XY_Plane", circles)
        pad.Length = 12.0
        middle = 2.0 + width / 2
        corners = [
            V(R, 2, 0),
            V(R, 2 + width, 0),
            V(R + depth, middle + tip / 2, 0),
            V(R + depth, middle - tip / 2, 0),
        ]
        helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
        helix.Profile = sketch(
            "XZ_Plane",
            [Part.LineSegment(a, b) for a, b in zip(corners, corners[1:] + corners[:1])],
        )
        helix.ReferenceAxis = (origin["Z_Axis"], [""])
        helix.Mode = "pitch-height-angle"
        helix.Pitch = pitch
        helix.Height = 1.75 * pitch
        helix.Refine = True
        first, last = math.radians(-30), math.radians(turn)

        def at(radius, angle):
            return V(radius * math.cos(angle), radius * math.sin(angle), 0)

        outer = R + 3 * depth
        sector = [
            Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), r), first, last)
            for r in (R, outer)
        ]
        sector += [Part.LineSegment(at(R, a), at(outer, a)) for a in (first, last)]
        cut = body.newObject("PartDesign::Pocket", "Cut")
        cut.Profile = sketch("XY_Plane", sector)
        cut.Type = "ThroughAll"
        cut.Midplane = True
        cut.Refine = True
        self.Doc.recompute()
        self.assertTrue(cut.isValid(), cut.getStatusString())
        base = cut.Shape

        normal = V(-math.sin(last), math.cos(last), 0)
        height = middle + pitch * turn / 360
        ends = [
            i
            for i, f in enumerate(base.Faces)
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(abs(f.Surface.Axis.dot(normal)) - 1) < 1e-6
            and abs(f.CenterOfMass.dot(normal)) < 1e-4
            and abs(f.CenterOfMass.z - height) < 0.3
        ]
        self.assertEqual(len(ends), 1)
        onWall = [
            v
            for v in base.Faces[ends[0]].Vertexes
            if abs(math.hypot(v.Point.x, v.Point.y) - R) < 1e-3
        ]
        self.assertEqual(len(onWall), 2)
        names = [
            "Vertex%d" % (i + 1)
            for i, v in enumerate(base.Vertexes)
            if any(v.isSame(w) for w in onWall)
        ]
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.AttachmentSupport = [(cut, name) for name in names]
        axis.MapMode = "TwoPointLine"
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = (cut, ["Face%d" % (ends[0] + 1)])
        revolution.ReferenceAxis = (axis, [""])
        revolution.SideType = "Symmetric"
        revolution.Angle = 240
        revolution.Refine = True
        self.Doc.recompute()
        return cut, revolution

    def _assertThreadEndIsNeverWrong(self, *model):
        """Of 240 degrees, 90 and a little more lie outside the wall, which curves away: 0.376 of
        the tool. Either that much is added, or the feature stops with an error."""
        cut, revolution = self._threadEndFlushWithTheWall(*model)
        self.assertFalse(revolution.AddSubShape.isNull())
        if revolution.isValid():
            result = revolution.Shape
            self.assertTrue(result.isValid())
            self.assertEqual(len(result.Solids), 1)
            share = (result.Volume - cut.Shape.Volume) / revolution.AddSubShape.Volume
            self.assertAlmostEqual(share, 0.376, delta=0.01)
        else:
            self.assertIn("its axis lies on the base's surface", revolution.getStatusString())

    def testThreadEndFlushWithTheWallIsNeverWrong(self):
        """OCCT split the tool along the thread's end face only, not along the wall: half the tool
        was added, a valid solid, without a word (ops#739)."""
        self._assertThreadEndIsNeverWrong(50.0, 3.0, 1.4, 0.5, 55.0)

    def testThreadEndFlushWithTheWallFurtherRoundIsNeverWrong(self):
        """The same on a smaller wall, with a finer thread cut off further round (ops#739)."""
        self._assertThreadEndIsNeverWrong(40.0, 2.5, 1.0, 0.3, 150.0)

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument("PartDesignTestRevolve")
        # print ("omit closing document for debugging")
