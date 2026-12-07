# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2023 Werner Mayer <wmayer[at]users.sourceforge.net>     *
# *   Copyright (c) 2023 <bgbsww@gmail.com>                                 *
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************

from math import cos, pi, sin
import math
import unittest

import FreeCAD
from FreeCAD import Base
import Part
import Sketcher
import TestSketcherApp

""" Test various helixes """


class TestHelix(unittest.TestCase):
    """Test various helixes"""

    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testHelicalTubeCase(self):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = (self.Doc.getObject("XY_Plane"), [""])
        sketch.MapMode = "FlatFace"

        geoList = []
        geoList.append(Part.Circle(Base.Vector(-40.0, 0.0, 0.0), Base.Vector(0.0, 0.0, 1.0), 7.5))
        geoList.append(Part.Circle(Base.Vector(-40.0, 0.0, 0.0), Base.Vector(0.0, 0.0, 1.0), 10.0))
        sketch.addGeometry(geoList, False)
        del geoList

        sketch.addConstraint(Sketcher.Constraint("PointOnObject", 0, 3, -1))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 3, 0, 3))
        self.Doc.recompute()

        helix = body.newObject("PartDesign::AdditiveHelix", "AdditiveHelix")
        helix.Profile = sketch
        helix.ReferenceAxis = (sketch, ["V_Axis"])
        helix.Mode = 0
        helix.Pitch = 35
        helix.Height = 100
        helix.Turns = 3
        helix.Angle = 0
        helix.Growth = 0
        helix.LeftHanded = 0
        helix.Reversed = 0

        self.Doc.recompute()
        self.assertEqual(len(helix.Shape.Solids), 1)

    def testCircleQ1(self):
        """Test helix based on circle in Quadrant 1"""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        profileSketch = self.Doc.addObject("Sketcher::SketchObject", "ProfileSketch")
        body.addObject(profileSketch)
        TestSketcherApp.CreateCircleSketch(profileSketch, (2, 0), 1)
        self.Doc.recompute()
        helix = self.Doc.addObject("PartDesign::AdditiveHelix", "AdditiveHelix")
        body.addObject(helix)
        helix.Profile = profileSketch
        helix.ReferenceAxis = (profileSketch, "V_Axis")
        helix.Placement = FreeCAD.Placement(
            FreeCAD.Vector(0, 0, 0),
            FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 0),
            FreeCAD.Vector(0, 0, 0),
        )
        helix.Pitch = 3
        helix.Height = 9
        helix.Turns = 2
        helix.Angle = 0
        helix.Mode = 1
        self.Doc.recompute()
        self.assertAlmostEqual(helix.Shape.Volume, 78.957, places=3)

        helix.Angle = 25
        self.Doc.recompute()
        self.assertAlmostEqual(helix.Shape.Volume, 134.17, places=2)

        profileSketch.addGeometry(
            Part.Circle(FreeCAD.Vector(2, 0, 0), FreeCAD.Vector(0, 0, 1), 0.5)
        )
        self.Doc.recompute()
        self.assertAlmostEqual(helix.Shape.Volume, 100.63, places=2)

    def testRectangle(self):
        """Test helix based on a rectangle"""
        body = self.Doc.addObject("PartDesign::Body", "GearBody")
        gearSketch = self.Doc.addObject("Sketcher::SketchObject", "GearSketch")
        body.addObject(gearSketch)
        TestSketcherApp.CreateRectangleSketch(gearSketch, (0, 0), (5, 5))
        self.Doc.recompute()

        # xz_plane = body.Origin.OriginFeatures[4]
        # coneSketch.AttachmentSupport = xz_plane
        # coneSketch.MapMode = 'FlatFace'
        helix = self.Doc.addObject("PartDesign::AdditiveHelix", "AdditiveHelix")
        body.addObject(helix)
        helix.Profile = gearSketch
        helix.ReferenceAxis = (gearSketch, "V_Axis")
        helix.Placement = FreeCAD.Placement(
            FreeCAD.Vector(0, 0, 0),
            FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 0),
            FreeCAD.Vector(0, 0, 0),
        )

        helix.Pitch = 50
        helix.Height = 150
        helix.Turns = 3
        helix.Angle = 0
        helix.Mode = 0
        self.Doc.recompute()
        bbox = helix.Shape.BoundBox
        self.assertAlmostEqual(bbox.YMin, 0)
        # Computed exact value
        # with r = radius, l = length of square, t = turns
        # pi * r**2 * l * t
        expected = pi * 25 * 5 * 3
        self.assertAlmostEqual(helix.Shape.Volume, expected, places=2)

    def testGiantHelix(self):
        """Test giant helix"""
        _OCC_VERSION = [int(v) for v in Part.OCC_VERSION.split(".") if v.isnumeric()]
        if _OCC_VERSION[0] > 7 or (_OCC_VERSION[0] == 7 and _OCC_VERSION[1] > 3):
            mine = -1
            maxe = 10
        else:
            mine = -1
            maxe = 9
        for iexponent in range(mine, maxe):
            exponent = float(iexponent)
            body = self.Doc.addObject("PartDesign::Body", "GearBody")
            gearSketch = self.Doc.addObject("Sketcher::SketchObject", "GearSketch")
            body.addObject(gearSketch)
            TestSketcherApp.CreateRectangleSketch(
                gearSketch, (10 * (10**exponent), 0), (1 * (10**exponent), 1 * (10**exponent))
            )
            xz_plane = body.Origin.OriginFeatures[4]
            gearSketch.AttachmentSupport = xz_plane
            gearSketch.MapMode = "FlatFace"
            self.Doc.recompute()

            helix = self.Doc.addObject("PartDesign::AdditiveHelix", "AdditiveHelix")
            body.addObject(helix)
            helix.Profile = gearSketch
            helix.ReferenceAxis = (gearSketch, "V_Axis")
            helix.Placement = FreeCAD.Placement(
                FreeCAD.Vector(0, 0, 0),
                FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 0),
                FreeCAD.Vector(0, 0, 0),
            )

            helix.Pitch = 2 * (10**exponent)
            helix.Turns = 2
            helix.Height = helix.Turns * helix.Pitch
            helix.Angle = 0
            helix.Mode = 0
            self.Doc.recompute()

            self.assertTrue(helix.Shape.isValid())
            bbox = helix.Shape.BoundBox
            self.assertAlmostEqual(bbox.ZMin / ((10**exponent) ** 3), 0, places=4)
            # Computed exact value
            # with r = radius, l = length of square, t = turns
            # pi * r**2 * l * t
            expected = (
                pi
                * (((11 * (10**exponent)) ** 2) - ((10 * (10**exponent)) ** 2))
                * 1
                * (10**exponent)
                * helix.Turns
            )
            self.assertAlmostEqual(
                helix.Shape.Volume / ((10**exponent) ** 3),
                expected / ((10**exponent) ** 3),
                places=2,
            )

    def testGiantHelixAdditive(self):
        """Test giant helix added to Cylinder"""
        _OCC_VERSION = [int(v) for v in Part.OCC_VERSION.split(".") if v.isnumeric()]
        if _OCC_VERSION[0] > 7 or (_OCC_VERSION[0] == 7 and _OCC_VERSION[1] > 3):
            mine = -1
            maxe = 8
        else:
            mine = -1
            maxe = 6
        for iexponent in range(mine, maxe):
            exponent = float(iexponent)
            body = self.Doc.addObject("PartDesign::Body", "GearBody")
            gearSketch = self.Doc.addObject("Sketcher::SketchObject", "GearSketch")
            body.addObject(gearSketch)
            TestSketcherApp.CreateRectangleSketch(
                gearSketch, (10 * (10**exponent), 0), (1 * (10**exponent), 1 * (10**exponent))
            )
            xz_plane = body.Origin.OriginFeatures[4]
            gearSketch.AttachmentSupport = xz_plane
            gearSketch.MapMode = "FlatFace"
            self.Doc.recompute()

            cylinder = self.Doc.addObject("PartDesign::AdditiveCylinder", "Cylinder")
            cylinder.Radius = 10 * (10**exponent)
            cylinder.Height = 8 * (10**exponent)
            cylinder.Angle = 360
            body.addObject(cylinder)
            self.Doc.recompute()

            helix = self.Doc.addObject("PartDesign::AdditiveHelix", "AdditiveHelix")
            body.addObject(helix)
            helix.Profile = gearSketch
            helix.ReferenceAxis = (gearSketch, "V_Axis")
            helix.Placement = FreeCAD.Placement(
                FreeCAD.Vector(0, 0, 0),
                FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 0),
                FreeCAD.Vector(0, 0, 0),
            )

            helix.Pitch = 2 * (10**exponent)
            helix.Turns = 2.5  # workaround for OCCT bug with very large helices - full turns truncate the cylinder due to seam alignment
            helix.Height = helix.Turns * helix.Pitch
            helix.Angle = 0
            helix.Mode = 0
            helix.Tolerance = 0.12
            self.Doc.recompute()

            self.assertTrue(helix.Shape.isValid())
            bbox = helix.Shape.BoundBox
            self.assertAlmostEqual(bbox.ZMin / ((10**exponent) ** 3), 0, places=4)
            # Computed exact value
            # with r = radius, l = length of square, t = turns
            # pi * r**2 * l * t
            cyl = pi * ((10 * (10**exponent)) ** 2) * 8 * (10**exponent)
            expected = cyl + (
                pi
                * (((11 * (10**exponent)) ** 2) - ((10 * (10**exponent)) ** 2))
                * 1
                * (10**exponent)
                * helix.Turns
            )
            self.assertAlmostEqual(
                helix.Shape.Volume / ((10**exponent) ** 3),
                expected / ((10**exponent) ** 3),
                places=2,
            )

    def testGiantHelixSubtractive(self):
        """Test giant helix subtracted from Cylinder"""
        _OCC_VERSION = [int(v) for v in Part.OCC_VERSION.split(".") if v.isnumeric()]
        if _OCC_VERSION[0] > 7 or (_OCC_VERSION[0] == 7 and _OCC_VERSION[1] > 3):
            mine = -1
            maxe = 8
        else:
            mine = -1
            maxe = 6
        for iexponent in range(mine, maxe):
            exponent = float(iexponent)
            body = self.Doc.addObject("PartDesign::Body", "GearBody")
            gearSketch = self.Doc.addObject("Sketcher::SketchObject", "GearSketch")
            body.addObject(gearSketch)
            TestSketcherApp.CreateRectangleSketch(
                gearSketch, (10 * (10**exponent), 0), (1 * (10**exponent), 1 * (10**exponent))
            )
            xz_plane = body.Origin.OriginFeatures[4]
            gearSketch.AttachmentSupport = xz_plane
            gearSketch.MapMode = "FlatFace"
            self.Doc.recompute()

            cylinder = self.Doc.addObject("PartDesign::AdditiveCylinder", "Cylinder")
            cylinder.Radius = 11 * (10**exponent)
            cylinder.Height = 8 * (10**exponent)
            cylinder.Angle = 360
            body.addObject(cylinder)
            self.Doc.recompute()

            helix = self.Doc.addObject("PartDesign::SubtractiveHelix", "SubtractiveHelix")
            body.addObject(helix)
            helix.Profile = gearSketch
            helix.ReferenceAxis = (gearSketch, "V_Axis")
            helix.Placement = FreeCAD.Placement(
                FreeCAD.Vector(0, 0, 0),
                FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 0),
                FreeCAD.Vector(0, 0, 0),
            )

            helix.Pitch = 2 * (10**exponent)
            helix.Turns = 2.5  # workaround for OCCT bug with very large helices - full turns truncate the cylinder due to seam alignment
            helix.Height = helix.Turns * helix.Pitch
            helix.Angle = 0
            helix.Mode = 0
            self.Doc.recompute()

            self.assertTrue(helix.Shape.isValid())
            bbox = helix.Shape.BoundBox
            self.assertAlmostEqual(bbox.ZMin / ((10**exponent) ** 3), 0, places=4)
            # Computed exact value
            # with r = radius, l = length of square, t = turns
            # pi * r**2 * l * t
            cyl = pi * ((11 * (10**exponent)) ** 2) * 8 * (10**exponent)
            expected = cyl - (
                pi
                * (((11 * (10**exponent)) ** 2) - ((10 * (10**exponent)) ** 2))
                * 1
                * (10**exponent)
                * helix.Turns
            )
            self.assertAlmostEqual(
                helix.Shape.Volume / ((10**exponent) ** 3),
                expected / ((10**exponent) ** 3),
                places=2,
            )

    def testCone(self):
        """Test helix following a cone"""
        body = self.Doc.addObject("PartDesign::Body", "ConeBody")
        coneSketch = self.Doc.addObject("Sketcher::SketchObject", "ConeSketch")
        body.addObject(coneSketch)

        geoList = []
        geoList.append(Part.LineSegment(FreeCAD.Vector(-5, -5, 0), FreeCAD.Vector(-3, 0, 0)))
        geoList.append(Part.LineSegment(FreeCAD.Vector(-3, 0, 0), FreeCAD.Vector(-2, 0, 0)))
        geoList.append(Part.LineSegment(FreeCAD.Vector(-2, 0, 0), FreeCAD.Vector(-4, -5, 0)))
        geoList.append(Part.LineSegment(FreeCAD.Vector(-4, -5, 0), FreeCAD.Vector(-5, -5, 0)))
        l1, l2, l3, l4 = coneSketch.addGeometry(geoList)

        conList = []
        conList.append(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        conList.append(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        conList.append(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
        conList.append(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
        conList.append(Sketcher.Constraint("Horizontal", 1))
        conList.append(
            Sketcher.Constraint("Angle", l3, 1, -2, 2, FreeCAD.Units.Quantity("30.000000 deg"))
        )
        conList.append(Sketcher.Constraint("DistanceX", 1, 2, -5))
        conList.append(Sketcher.Constraint("DistanceY", 1, 2, 0))
        conList.append(Sketcher.Constraint("Equal", 0, 2))
        conList.append(Sketcher.Constraint("Equal", 1, 3))
        conList.append(Sketcher.Constraint("DistanceY", 0, 50))
        conList.append(Sketcher.Constraint("DistanceX", 1, 10))
        coneSketch.addConstraint(conList)

        xz_plane = body.Origin.OriginFeatures[4]
        coneSketch.AttachmentSupport = xz_plane
        coneSketch.MapMode = "FlatFace"
        helix = self.Doc.addObject("PartDesign::AdditiveHelix", "AdditiveHelix")
        body.addObject(helix)
        helix.Profile = coneSketch
        helix.ReferenceAxis = (coneSketch, "V_Axis")
        helix.Placement = FreeCAD.Placement(
            FreeCAD.Vector(0, 0, 0),
            FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 0),
            FreeCAD.Vector(0, 0, 0),
        )

        helix.Pitch = 50
        helix.Height = 110
        helix.Turns = 2.2
        helix.Angle = 30
        helix.Mode = 0
        helix.Reversed = True
        self.Doc.recompute()
        self.assertAlmostEqual(helix.Shape.Volume / 1e5, 3.8828, places=4)

    def testNegativeCone(self):
        """Test helix following a cone with a negative angle"""
        body = self.Doc.addObject("PartDesign::Body", "ConeBody")
        coneSketch = self.Doc.addObject("Sketcher::SketchObject", "ConeSketch")
        body.addObject(coneSketch)

        geoList = []
        geoList.append(Part.LineSegment(FreeCAD.Vector(5, 5, 0), FreeCAD.Vector(3, 0, 0)))
        geoList.append(Part.LineSegment(FreeCAD.Vector(3, 0, 0), FreeCAD.Vector(2, 0, 0)))
        geoList.append(Part.LineSegment(FreeCAD.Vector(2, 0, 0), FreeCAD.Vector(4, 5, 0)))
        geoList.append(Part.LineSegment(FreeCAD.Vector(4, 5, 0), FreeCAD.Vector(5, 5, 0)))
        l1, l2, l3, l4 = coneSketch.addGeometry(geoList)

        conList = []
        conList.append(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        conList.append(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        conList.append(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
        conList.append(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
        conList.append(Sketcher.Constraint("Horizontal", 1))
        conList.append(Sketcher.Constraint("Angle", l3, 1, -2, 2, FreeCAD.Units.Quantity("30 deg")))
        conList.append(Sketcher.Constraint("DistanceX", 1, 2, -100))
        conList.append(Sketcher.Constraint("DistanceY", 1, 2, 0))
        conList.append(Sketcher.Constraint("Equal", 0, 2))
        conList.append(Sketcher.Constraint("Equal", 1, 3))
        conList.append(Sketcher.Constraint("DistanceY", 0, 50))
        conList.append(Sketcher.Constraint("DistanceX", 1, 10))
        coneSketch.addConstraint(conList)

        xz_plane = body.Origin.OriginFeatures[4]
        coneSketch.AttachmentSupport = xz_plane
        coneSketch.MapMode = "FlatFace"
        helix = self.Doc.addObject("PartDesign::AdditiveHelix", "AdditiveHelix")
        body.addObject(helix)
        helix.Profile = coneSketch
        helix.ReferenceAxis = (coneSketch, "V_Axis")

        helix.Pitch = 50
        helix.Height = 110
        helix.Angle = -30
        helix.Mode = 0
        helix.Reversed = False
        self.Doc.recompute()
        self.assertAlmostEqual(helix.Shape.Volume / 1e5, 6.0643, places=4)

    def testRefineAfterThreadMergesCoplanarFaces(self):
        """A refined feature after a thread merges coplanar neighbours, as Onshape does.

        A tube (r 10..20, height 8) carries an outer thread on r 20; a ring (r 20..23) padded down
        1 mm from the tube's top plane puts its top face beside the tube's. The two make one face
        r 10..23 at z = 8, area pi (23^2 - 10^2). The helix widens its edges' tolerance, and the
        refine kept the two faces apart, with no warning (rehearsal 5, rb43)."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        planes = {f.Role: f for f in body.Origin.OriginFeatures}

        def annulus(name, r0, r1, z):
            sketch = body.newObject("Sketcher::SketchObject", name)
            sketch.AttachmentSupport = [(planes["XY_Plane"], "")]
            sketch.MapMode = "FlatFace"
            sketch.AttachmentOffset = FreeCAD.Placement(Base.Vector(0, 0, z), FreeCAD.Rotation())
            sketch.addGeometry(Part.Circle(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), r1))
            sketch.addGeometry(Part.Circle(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), r0))
            return sketch

        tube = body.newObject("PartDesign::Pad", "Tube")
        tube.Profile = annulus("TubeSketch", 10, 20, 0)
        tube.Length = 8
        profile = body.newObject("Sketcher::SketchObject", "ThreadProfile")
        profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        corners = [Base.Vector(20, 1.0, 0), Base.Vector(20, 2.0, 0), Base.Vector(20.8, 1.5, 0)]
        for i in range(3):
            profile.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 3]))
        thread = body.newObject("PartDesign::AdditiveHelix", "Thread")
        thread.Profile = profile
        thread.ReferenceAxis = (planes["Z_Axis"], [""])
        thread.Mode = "pitch-height-angle"
        thread.Pitch = 2.5
        thread.Height = 4.0
        thread.Refine = True
        ring = body.newObject("PartDesign::Pad", "Ring")
        ring.Profile = annulus("RingSketch", 20, 23, 8)
        ring.Length = 1
        ring.Reversed = True
        ring.Refine = True
        self.Doc.recompute()

        self.assertTrue(ring.isValid(), ring.getStatusString())
        self.assertTrue(ring.Shape.isValid())
        top = [
            f
            for f in ring.Shape.Faces
            if f.Surface.__class__.__name__ == "Plane"
            and abs(f.BoundBox.ZMin - 8) < 1e-7
            and abs(f.BoundBox.ZMax - 8) < 1e-7
        ]
        self.assertEqual(len(top), 1, [f.Area for f in top])
        self.assertAlmostEqual(top[0].Area, pi * (23**2 - 10**2), places=6)

    def testRefineAfterThreadKeepsTorusHalvesApart(self):
        """The refine after a thread merges only what it merges without one.

        A tube (r 10..20, height 8) carries an outer thread; two refined AdditiveTorus halves
        (R 15, r 3, 180 degrees each, turned 180 degrees apart) sit on its top. The face uniter
        merges the two halves into one ring, as Onshape does (ops#931), with or without the thread;
        the refine's fallback after a thread once merged them alone (review replc r2, T-A)."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        planes = {f.Role: f for f in body.Origin.OriginFeatures}
        sketch = body.newObject("Sketcher::SketchObject", "TubeSketch")
        sketch.AttachmentSupport = [(planes["XY_Plane"], "")]
        sketch.MapMode = "FlatFace"
        sketch.addGeometry(Part.Circle(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), 20))
        sketch.addGeometry(Part.Circle(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), 10))
        tube = body.newObject("PartDesign::Pad", "Tube")
        tube.Profile = sketch
        tube.Length = 8
        profile = body.newObject("Sketcher::SketchObject", "ThreadProfile")
        profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        corners = [Base.Vector(20, 1.0, 0), Base.Vector(20, 2.0, 0), Base.Vector(20.8, 1.5, 0)]
        for i in range(3):
            profile.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 3]))
        thread = body.newObject("PartDesign::AdditiveHelix", "Thread")
        thread.Profile = profile
        thread.ReferenceAxis = (planes["Z_Axis"], [""])
        thread.Mode = "pitch-height-angle"
        thread.Pitch = 2.5
        thread.Height = 4.0
        thread.Refine = True
        for i, angle in enumerate((0, 180)):
            bead = body.newObject("PartDesign::AdditiveTorus", "Bead%d" % i)
            bead.Radius1 = 15
            bead.Radius2 = 3
            bead.Angle3 = 180
            bead.Placement = FreeCAD.Placement(
                Base.Vector(0, 0, 8), FreeCAD.Rotation(Base.Vector(0, 0, 1), angle)
            )
            bead.Refine = True
        self.Doc.recompute()

        self.assertTrue(bead.isValid(), bead.getStatusString())
        tori = [f for f in bead.Shape.Faces if f.Surface.__class__.__name__ == "Toroid"]
        self.assertEqual(len(tori), 1, [f.Area for f in tori])

    def testRefineAfterThreadLeavesAPointedConeAsWithout(self):
        """A pointed cone the face uniter leaves in pieces stays so after a thread (ops#931).

        The tube and thread of the test above; on its top a pointed AdditiveCone (r 15, height 10)
        and the same cone over 90 degrees, refined. The face uniter refuses a cone group whose
        boundary runs to the apex, so without the thread the cone keeps two faces. The thread sends
        the refine to its UnifySameDomain fallback, which merged them (review pri931-r1, F1):
        suppressing the thread then turned one face into two and broke a reference to it."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        planes = {f.Role: f for f in body.Origin.OriginFeatures}
        sketch = body.newObject("Sketcher::SketchObject", "TubeSketch")
        sketch.AttachmentSupport = [(planes["XY_Plane"], "")]
        sketch.MapMode = "FlatFace"
        sketch.addGeometry(Part.Circle(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), 20))
        sketch.addGeometry(Part.Circle(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), 10))
        tube = body.newObject("PartDesign::Pad", "Tube")
        tube.Profile = sketch
        tube.Length = 8
        profile = body.newObject("Sketcher::SketchObject", "ThreadProfile")
        profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        corners = [Base.Vector(20, 1.0, 0), Base.Vector(20, 2.0, 0), Base.Vector(20.8, 1.5, 0)]
        for i in range(3):
            profile.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 3]))
        thread = body.newObject("PartDesign::AdditiveHelix", "Thread")
        thread.Profile = profile
        thread.ReferenceAxis = (planes["Z_Axis"], [""])
        thread.Mode = "pitch-height-angle"
        thread.Pitch = 2.5
        thread.Height = 4.0
        thread.Refine = True
        for i, sweep in enumerate((360, 90)):
            cone = body.newObject("PartDesign::AdditiveCone", "Cone%d" % i)
            cone.Radius1 = 15
            cone.Radius2 = 0
            cone.Height = 10
            cone.Angle = sweep
            cone.Placement = FreeCAD.Placement(Base.Vector(0, 0, 8), FreeCAD.Rotation())
            cone.Refine = True
        self.Doc.recompute()

        def cones():
            self.assertTrue(cone.isValid(), cone.getStatusString())
            return [f for f in cone.Shape.Faces if f.Surface.__class__.__name__ == "Cone"]

        withThread = cones()
        self.assertEqual(len(withThread), 2, [f.Area for f in withThread])
        self.assertAlmostEqual(sum(f.Area for f in withThread), math.pi * 15 * math.hypot(15, 10), delta=1e-6)
        thread.Suppressed = True
        self.Doc.recompute()
        self.assertEqual(len(cones()), 2)

    def testRefineKeepsThreadWallWithinOnePeriod(self):
        """The refine keeps a threaded wall's faces within one turn, so booleans see them.

        A tube (r 75.5..76.5, height 6.6, its seam turned 50 degrees) carries an outer thread of
        2.64 turns that runs past both of the tube's ends. Refined, the face uniter merged the
        wall between the turns into one cylinder face spanning 3.36 periods with no seam edge.
        OCCT projects a point to the principal period, finds it outside such a face, and drops
        the face's sections: a box half in the wall then overlapped the whole of itself (the
        native replica's #30 revolved a thread's cap across such a wall and overlapped nothing).
        Expected: each wall face spans at most one period; a box straddling the wall between
        the turns overlaps the part as it overlaps the plain tube; the volume is the tube's plus
        the profile's area swept round its centroid (Pappus), the profile touching the wall."""
        r, height, z0, pitch = 76.5, 6.6, -0.3, 2.5
        tube = Part.makeCylinder(r, height).cut(Part.makeCylinder(r - 1, height))
        tube.rotate(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), 50)
        base = self.Doc.addObject("Part::Feature", "Tube")
        base.Shape = tube
        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        planes = {f.Role: f for f in body.Origin.OriginFeatures}
        profile = body.newObject("Sketcher::SketchObject", "ThreadProfile")
        profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        corners = [(r, z0), (r, z0 + 0.7), (r + 0.75, z0 + 0.1), (r + 0.8, z0)]
        for i in range(4):
            (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % 4]
            profile.addGeometry(Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0)))
        thread = body.newObject("PartDesign::AdditiveHelix", "Thread")
        thread.Profile = profile
        thread.ReferenceAxis = (planes["Z_Axis"], [""])
        thread.Mode = "pitch-height-angle"
        thread.Pitch = pitch
        thread.Height = height
        thread.Refine = True
        self.Doc.recompute()

        self.assertTrue(thread.isValid(), thread.getStatusString())
        shape = thread.Shape
        self.assertTrue(shape.isValid())
        walls = [
            f
            for f in shape.Faces
            if f.Surface.__class__.__name__ == "Cylinder" and abs(f.Surface.Radius - r) < 1e-9
        ]
        spans = [f.ParameterRange[1] - f.ParameterRange[0] for f in walls]
        self.assertTrue(all(s <= 2 * pi + 1e-9 for s in spans), spans)
        wrong = []
        for k in range(12):
            phi = 2 * pi * k / 12
            for turn in range(2):
                z = z0 + 1.6 + pitch * (phi / (2 * pi) + turn)
                if z > height - 0.5:
                    continue
                center = Base.Vector(r * cos(phi), r * sin(phi), z)
                box = Part.makeBox(0.4, 0.4, 0.4, center - Base.Vector(0.2, 0.2, 0.2))
                expected, got = box.common(tube).Volume, box.common(shape).Volume
                if abs(expected - got) > 1e-7:
                    wrong.append((k * 30, turn, got, expected))
        self.assertEqual(wrong, [])
        area = centroid = 0.0
        for i in range(4):
            (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % 4]
            cross = x1 * y2 - x2 * y1
            area += cross / 2
            centroid += (x1 + x2) * cross / 6
        centroid /= area
        volume = pi * (r**2 - (r - 1) ** 2) * height + abs(area) * 2 * pi * centroid * height / pitch
        # 1.4e-7 of the part: the crest joined across the turns' cuts (ops#895) moved it by 5e-4
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-3)

    # ops#895: a helix has one face per profile edge, as Onshape's (a 10-turn thread there has 9
    # faces in all), not one per turn. A tube r 10..20 carries a triangular thread profile
    # (r 20, z 5) .. (r 20, z 6) .. (r 20.8, z 5.5) on its wall, pitch 2.5; the edge on the wall
    # sweeps into the wall, so the thread shows two flanks. The thread's volume is the profile's
    # area swept round its centroid (Pappus): 0.4 * 2 pi * 20.2667 per turn.
    THREAD = [(20.0, 5.0), (20.0, 6.0), (20.8, 5.5)]
    THREAD_AREA = 0.4
    THREAD_CENTROID = (20.0 + 20.0 + 20.8) / 3

    def makeThread(self, turns, height=40.0, kind="PartDesign::AdditiveHelix", tube=True, refine=False, reversed_=False):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        planes = {f.Role: f for f in body.Origin.OriginFeatures}
        if tube:
            base = self.Doc.addObject("Part::Feature", "Tube")
            base.Shape = Part.makeCylinder(20, height).cut(Part.makeCylinder(10, height))
            body.BaseFeature = base
        profile = body.newObject("Sketcher::SketchObject", "ThreadProfile")
        profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        corners = list(self.THREAD)
        if kind == "PartDesign::SubtractiveHelix":
            corners[2] = (19.2, 5.5)
        for i in range(3):
            (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % 3]
            profile.addGeometry(Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0)))
        thread = body.newObject(kind, "Thread")
        thread.Profile = profile
        thread.ReferenceAxis = (planes["Z_Axis"], [""])
        thread.Mode = "pitch-turns-angle"
        thread.Pitch = 2.5
        thread.Turns = turns
        thread.Refine = refine
        thread.Reversed = reversed_
        self.Doc.recompute()
        self.assertTrue(thread.isValid(), thread.getStatusString())
        self.assertTrue(thread.Shape.isValid())
        return thread

    def faceKinds(self, shape):
        kinds = {}
        for f in shape.Faces:
            kinds.setdefault(f.Surface.__class__.__name__, []).append(f)
        return kinds

    def threadVolume(self, turns):
        return self.THREAD_AREA * 2 * pi * self.THREAD_CENTROID * turns

    def testThreadHasOneFacePerProfileEdge(self):
        """A thread over several turns has one face per flank, with Refine on or off (ops#895).

        Before, each turn had its own two flank faces (3.4 turns: 8, 10 turns: 21). The wall
        stays one cylinder face per turn: a cylinder face over more than one period breaks
        OCCT's booleans (testRefineKeepsThreadWallWithinOnePeriod)."""
        tube = pi * (20**2 - 10**2) * 40
        for turns in (1, 2, 3.4, 5, 10):
            for refine in (False, True):
                with self.subTest(turns=turns, refine=refine):
                    thread = self.makeThread(turns, refine=refine)
                    kinds = self.faceKinds(thread.Shape)
                    self.assertEqual(len(kinds.get("BSplineSurface", [])), 2)
                    self.assertEqual(len(kinds.get("Plane", [])), 4)
                    walls = [f for f in kinds.get("Cylinder", []) if abs(f.Surface.Radius - 20) < 1e-9]
                    spans = [f.ParameterRange[1] - f.ParameterRange[0] for f in walls]
                    self.assertTrue(all(s <= 2 * pi + 1e-6 for s in spans), spans)
                    self.assertAlmostEqual(
                        thread.Shape.Volume, tube + self.threadVolume(turns), delta=5e-3
                    )
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testHelixAloneHasOneFacePerProfileEdge(self):
        """A helix with no base has one face per profile edge and its two caps (ops#895)."""
        thread = self.makeThread(3.4, tube=False)
        kinds = self.faceKinds(thread.Shape)
        self.assertEqual(len(thread.Shape.Faces), 5)
        self.assertEqual(len(kinds.get("BSplineSurface", [])), 3)
        self.assertAlmostEqual(thread.Shape.Volume, self.threadVolume(3.4), delta=1e-3)

    def testThreadRunningOutOfThePartHasOneFacePerProfileEdge(self):
        """A thread that runs out through the tube's top or bottom face (ops#895).

        Beyond the tube the profile's edge on the wall shows as the thread's inner face, so the
        thread has one face per profile edge, three: up 5 turns from z 5 on a tube 10 high, and
        Reversed, down 3.4 turns from z 5 on a tube 30 high. The whole thread adds to the tube."""
        for turns, height, reversed_ in ((5, 10.0, False), (3.4, 30.0, True)):
            with self.subTest(reversed=reversed_):
                thread = self.makeThread(turns, height=height, reversed_=reversed_)
                kinds = self.faceKinds(thread.Shape)
                self.assertEqual(len(kinds.get("BSplineSurface", [])), 3)
                self.assertAlmostEqual(
                    thread.Shape.Volume,
                    pi * (20**2 - 10**2) * height + self.threadVolume(turns),
                    delta=5e-3,
                )
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testGrooveHasOneFacePerProfileEdge(self):
        """A subtractive helix cut into a wall leaves one face per flank (ops#895)."""
        thread = self.makeThread(3.4, kind="PartDesign::SubtractiveHelix")
        kinds = self.faceKinds(thread.Shape)
        self.assertEqual(len(kinds.get("BSplineSurface", [])), 2)
        centroid = (20.0 + 20.0 + 19.2) / 3
        groove = self.THREAD_AREA * 2 * pi * centroid * 3.4
        self.assertAlmostEqual(thread.Shape.Volume, pi * (20**2 - 10**2) * 40 - groove, delta=5e-3)

    def testThreadFacesKeepTheirNamesWhenTheTurnsChange(self):
        """A flank's, an end cap's and the crest's names don't depend on the turns (ops#895).

        Before, a flank was one face per turn, named by its turn, and the names of the last
        turn's faces moved with Turns. The crest is the edge between the flanks, at r 20.8; it
        keeps its name across one turn too, where the cuts per turn begin (review pr895-r1, L1)."""
        thread = self.makeThread(3.4)

        def names():
            shape = thread.Shape
            found = {}
            for i, f in enumerate(shape.Faces, 1):
                kind = f.Surface.__class__.__name__
                # the flanks, and the thread's caps: planes through the axis
                if kind == "BSplineSurface" or (
                    kind == "Plane" and abs(f.Surface.Axis.z) < 1e-9
                ):
                    mapped = shape.ElementReverseMap.get("Face%d" % i)
                    found.setdefault(kind, set()).add(mapped if isinstance(mapped, str) else mapped[0])
            for i, e in enumerate(shape.Edges, 1):
                points = [v.Point for v in e.Vertexes] + [e.valueAt((e.FirstParameter + e.LastParameter) / 2)]
                if all(abs(math.hypot(q.x, q.y) - 20.8) < 1e-4 for q in points):
                    mapped = shape.ElementReverseMap.get("Edge%d" % i)
                    found.setdefault("crest", set()).add(mapped if isinstance(mapped, str) else mapped[0])
            return found

        before = names()
        self.assertEqual(len(before["BSplineSurface"]), 2)
        self.assertEqual(len(before["Plane"]), 2)
        self.assertEqual(len(before["crest"]), 1)
        for turns in (5, 2.2, 0.6, 1.0, 1.0005, 3.4):
            thread.Turns = turns
            self.Doc.recompute()
            self.assertTrue(thread.isValid(), thread.getStatusString())
            self.assertEqual(names(), before, turns)

    def testThreadStandsLaterBooleans(self):
        """Booleans after a thread of ten turns, whose flanks are one face each (ops#895).

        A coaxial cut through the crests at r 20.5, a Common with a cylinder r 20.6 and an axial
        slot across every turn: each result is valid, and the volumes are the exact ones. The
        crest cut removes the profile's part beyond r 20.5 (a triangle 0.375 x 0.3, its centroid
        at r 20.6) over ten turns; the Common keeps the tube and the profile's part within r 20.6
        (all but a triangle 0.25 x 0.2, centroid at r 20.6667). The bound is about 1e-4 of the
        material the crest cut removes: a face over many turns intersects a little less exactly
        than one over one turn (0.03 against 0.004 for the per-turn faces before)."""
        turns = 10
        thread = self.makeThread(turns)
        shape = thread.Shape
        tube = pi * (20**2 - 10**2) * 40
        crest = Part.makeCylinder(30, 42, Base.Vector(0, 0, -1)).cut(
            Part.makeCylinder(20.5, 42, Base.Vector(0, 0, -1))
        )
        cut = shape.cut(crest)
        self.assertTrue(cut.isValid())
        removed = 0.5 * 0.375 * 0.3 * 2 * pi * 20.6 * turns
        self.assertAlmostEqual(shape.Volume - cut.Volume, removed, delta=0.05)
        common = shape.common(Part.makeCylinder(20.6, 42, Base.Vector(0, 0, -1)))
        self.assertTrue(common.isValid())
        kept = tube + self.threadVolume(turns) - 0.5 * 0.25 * 0.2 * 2 * pi * (20.6 + 0.2 / 3) * turns
        self.assertAlmostEqual(common.Volume, kept, delta=0.05)
        slot = Part.makeBox(4, 30, 42, Base.Vector(-2, 0, -1))
        slotted, inside = shape.cut(slot), shape.common(slot)
        self.assertTrue(slotted.isValid())
        self.assertTrue(inside.isValid())
        self.assertAlmostEqual(slotted.Volume + inside.Volume, shape.Volume, delta=1e-3)

    # ops#1303 site C: a helix on a tube r 26..30, height 7, Refine on. Onshape keeps the wall the
    # helix lies on as one cylinder face (C2: OCCT can't, debt), and a helix side lying on that
    # cylinder becomes part of it (C1).
    def makeTubeHelix(self, corners, pitch, height, seam=0, leftHanded=False, placed=False):
        """The seam is turned by the shape itself, or by the base feature's placement if placed"""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        planes = {f.Role: f for f in body.Origin.OriginFeatures}
        base = self.Doc.addObject("Part::Feature", "Tube")
        tube = Part.makeCylinder(30, 7).cut(Part.makeCylinder(26, 7))
        if placed:
            base.Shape = tube
            base.Placement = FreeCAD.Placement(
                Base.Vector(0, 0, 0), FreeCAD.Rotation(Base.Vector(0, 0, 1), seam)
            )
        else:
            tube.rotate(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), seam)
            base.Shape = tube
        body.BaseFeature = base
        profile = body.newObject("Sketcher::SketchObject", "Profile")
        profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        for i in range(len(corners)):
            (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % len(corners)]
            profile.addGeometry(Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0)))
        helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
        helix.Profile = profile
        helix.ReferenceAxis = (planes["Z_Axis"], [""])
        helix.Mode = "pitch-height-angle"
        helix.Pitch = pitch
        helix.Height = height
        helix.LeftHanded = leftHanded
        helix.Refine = True
        self.Doc.recompute()
        self.assertTrue(helix.isValid(), helix.getStatusString())
        self.assertTrue(helix.Shape.isValid())
        return helix

    @staticmethod
    def onRadius(face, r):
        """Whether the face lies on the cylinder r about Z: a cylinder's radius, or else every
        vertex and the point at the middle of the face's parameter range"""
        if face.Surface.__class__.__name__ == "Cylinder":
            axis = face.Surface.Axis
            return abs(face.Surface.Radius - r) < 1e-9 and abs(axis.getAngle(Base.Vector(0, 0, 1))) < 1e-9
        u0, u1, v0, v1 = face.ParameterRange
        points = [v.Point for v in face.Vertexes] + [face.valueAt((u0 + u1) / 2, (v0 + v1) / 2)]
        return all(abs(math.hypot(p.x, p.y) - r) < 1e-4 for p in points)

    def testThreadLeavesItsWallInOneFacePerTurnAndOne(self):
        """A thread wound on a wall from the wall's seam line leaves the wall in turns + 1 faces
        (ops#1303 C2, face-count debt ops#1362; Onshape keeps one face).

        A triangle (r 30, z 0.6) .. (r 31, z 1.0) .. (r 30, z 1.4) with its base on the tube's
        outer wall, on the line of the tube's seam, wound 1 turn (pitch 5.6, ending on the top
        edge) and 2 turns (pitch 2.5, ending at z 6.4). With 1 turn the wall less the strip is an
        annulus that every seam line also crosses as a chord between the strip and the top: one
        OCCT face needs a span of two periods, which breaks OCCT's booleans
        (testRefineKeepsThreadWallWithinOnePeriod). With 2 turns the seam on the profile's line
        adds one face (a seam elsewhere would give 2). Pinned: turns + 1 faces on r 30, each
        within one period, whose areas add up to the wall's less the strip (0.8 high, 2 pi 30
        long per turn); the volume is the tube's plus the profile's area (0.4) swept round its
        centroid (r 30.3333) per turn (Pappus)."""
        tube = pi * (30**2 - 26**2) * 7
        triangle = [(30.0, 0.6), (31.0, 1.0), (30.0, 1.4)]
        for turns, pitch in ((1, 5.6), (2, 2.5)):
            with self.subTest(turns=turns):
                helix = self.makeTubeHelix(triangle, pitch, pitch * turns)
                shape = helix.Shape
                walls = [f for f in shape.Faces if self.onRadius(f, 30)]
                self.assertEqual(
                    sorted(f.Surface.__class__.__name__ for f in walls), ["Cylinder"] * (turns + 1)
                )
                spans = [f.ParameterRange[1] - f.ParameterRange[0] for f in walls]
                self.assertTrue(all(s <= 2 * pi + 1e-6 for s in spans), spans)
                wall = 2 * pi * 30 * 7 - 0.8 * 2 * pi * 30 * turns
                self.assertAlmostEqual(sum(f.Area for f in walls), wall, delta=1e-3)
                swept = 0.4 * 2 * pi * (30 + 30 + 31) / 3 * turns
                self.assertAlmostEqual(shape.Volume, tube + swept, delta=5e-3)
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testHelixSideOnTheWallBecomesTheWall(self):
        """A helix side lying on the wall's cylinder joins the wall, as Onshape's (ops#1303 C1).

        A rectangle r 29..30, z 6.5..7.5 straddles the tube's top and sweeps 0.07 turn at pitch
        16 (rising 1.12): its outer side continues the wall r 30 upward. Before, that side was a
        B-spline face beside the wall. Expected: no other face on r 30 than one cylinder face,
        whose area is the wall's (2 pi 30 x 7) plus the side's part above z 7; the volume is the
        tube's plus the sweep's part above z 7. With s the rise (0..1.12), that part is 0.5 + s
        high for s < 0.5 and 1 after, over r 29..30 and the angle s 2 pi / 16."""
        rectangle = [(29.0, 6.5), (30.0, 6.5), (30.0, 7.5), (29.0, 7.5)]
        # the side's height above z 7, integrated over the rise: 0.375 + 0.62
        above = 0.5 * 0.5 + 0.5 * 0.5**2 + (1.12 - 0.5)
        angle = 2 * pi / 16
        tube = pi * (30**2 - 26**2) * 7
        # on the tube's seam, off it (the patch then crosses no seam), and wound the other way
        for seam, leftHanded in ((0, False), (50, False), (0, True)):
            with self.subTest(seam=seam, leftHanded=leftHanded):
                helix = self.makeTubeHelix(rectangle, 16.0, 1.12, seam, leftHanded)
                shape = helix.Shape
                onWall = [f for f in shape.Faces if self.onRadius(f, 30)]
                kinds = sorted(f.Surface.__class__.__name__ for f in onWall)
                self.assertEqual(kinds, ["Cylinder"])
                self.assertAlmostEqual(
                    onWall[0].Area, 2 * pi * 30 * 7 + 30 * angle * above, delta=1e-3
                )
                self.assertAlmostEqual(
                    shape.Volume, tube + (30**2 - 29**2) / 2 * angle * above, delta=1e-3
                )
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testHelixSideOnTheWallStaysApartWhereTheTubeSeamCutsIt(self):
        """Where the tube's seam crosses the helix side above the wall but not the strip below it,
        the side stays the B-spline beside a whole wall: integration's result (ops#1303 C1, review
        round 1; Onshape merges them, face-count debt ops#1362).

        The rectangle of testHelixSideOnTheWallBecomesTheWall (0..25.2 deg) with the tube's seam
        at 15 and 22 deg, which lies past the strip under z 7 (0..11.25 deg), and at 20 deg by the
        base's placement. The cylinder side would meet the wall across the seam and the refine
        would split the wall, so the build keeps the B-spline side. Expected: the wall whole
        (2 pi 30 x 7) and one B-spline face for the side's part above z 7, the volume as before."""
        rectangle = [(29.0, 6.5), (30.0, 6.5), (30.0, 7.5), (29.0, 7.5)]
        above = 0.5 * 0.5 + 0.5 * 0.5**2 + (1.12 - 0.5)
        angle = 2 * pi / 16
        tube = pi * (30**2 - 26**2) * 7
        for seam, placed in ((15, False), (22, False), (20, True)):
            with self.subTest(seam=seam, placed=placed):
                helix = self.makeTubeHelix(rectangle, 16.0, 1.12, seam, placed=placed)
                shape = helix.Shape
                local = shape.copy()
                local.Placement = FreeCAD.Placement()
                onWall = sorted(
                    (f for f in local.Faces if self.onRadius(f, 30)), key=lambda f: -f.Area
                )
                kinds = [f.Surface.__class__.__name__ for f in onWall]
                self.assertEqual(kinds, ["Cylinder", "BSplineSurface"])
                self.assertAlmostEqual(onWall[0].Area, 2 * pi * 30 * 7, delta=1e-3)
                self.assertAlmostEqual(onWall[1].Area, 30 * angle * above, delta=1e-3)
                self.assertAlmostEqual(
                    shape.Volume, tube + (30**2 - 29**2) / 2 * angle * above, delta=1e-3
                )
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testLaterFeaturesKeepTheirFacesWhole(self):
        """Features after a helix of at most a turn split no face integration keeps whole
        (ops#1303 C1, ruling A: review pr-macsitec-r2's three cases). Onshape keeps each whole.

        - Pad: the rectangle r 29..30, z 6.5..7.5 swept 0.07 turn at pitch 16, alone, its sketch
          turned -20 deg about the sketch's Y, then a Pad of the ring r 26..30 on XY, 7 high,
          Refine on. Expected: the helix's outer side above z 7 is one face, holding its points
          5 deg into the sweep at z 6.9 and 7.3 (r 30).
        - Pocket: a rectangle r 20..30, z 0..4 swept 0.5 turn at pitch 10, alone, its r 30 side's
          edges filleted r 0.5, then a Pocket through all, both ways, of a circle r 1 at z 2 on
          the plane x = 35 (YZ offset): the hole crosses the start cap. Expected: the hole's wall
          is one cylinder face of half a hole's area (pi x 1 x 10).
        - Pattern: testHelixSideOnTheWallBecomesTheWall's helix (0..25.2 deg) on the tube with its
          seam at 162 deg, Mirrored about YZ (the instance sweeps 154.8..180 deg), and with its
          seam at 200 deg, a PolarPattern of 2 (the instance 180..205.2 deg), Refine on.
          Expected: the wall face holding the bottom circle also holds the wall's points under
          the instance's and the helix's strips (r 30, z 6.9 and z 3)."""
        rectangle = [(29.0, 6.5), (30.0, 6.5), (30.0, 7.5), (29.0, 7.5)]

        def onCircle(r, degrees, z):
            a = math.radians(degrees)
            return Base.Vector(r * math.cos(a), r * math.sin(a), z)

        with self.subTest(case="pad"):
            body = self.Doc.addObject("PartDesign::Body", "Body")
            planes = {f.Role: f for f in body.Origin.OriginFeatures}
            profile = body.newObject("Sketcher::SketchObject", "Profile")
            profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
            profile.MapMode = "FlatFace"
            profile.AttachmentOffset = FreeCAD.Placement(
                Base.Vector(0, 0, 0), FreeCAD.Rotation(Base.Vector(0, 1, 0), -20)
            )
            for i in range(4):
                (x1, y1), (x2, y2) = rectangle[i], rectangle[(i + 1) % 4]
                profile.addGeometry(Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0)))
            helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
            helix.Profile = profile
            helix.ReferenceAxis = (planes["Z_Axis"], [""])
            helix.Mode = "pitch-height-angle"
            helix.Pitch = 16.0
            helix.Height = 1.12
            helix.Refine = True
            ring = body.newObject("Sketcher::SketchObject", "Ring")
            ring.AttachmentSupport = [(planes["XY_Plane"], "")]
            ring.MapMode = "FlatFace"
            ring.addGeometry(Part.Circle(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), 30))
            ring.addGeometry(Part.Circle(Base.Vector(0, 0, 0), Base.Vector(0, 0, 1), 26))
            pad = body.newObject("PartDesign::Pad", "Pad")
            pad.Profile = ring
            pad.Length = 7
            pad.Refine = True
            self.Doc.recompute()
            self.assertTrue(pad.isValid(), pad.getStatusString())
            shape = pad.Shape
            self.assertTrue(shape.isValid())
            start = [
                v.Point
                for v in helix.Shape.Vertexes
                if abs(v.Point.z - 6.5) < 1e-6 and abs(math.hypot(v.Point.x, v.Point.y) - 30) < 1e-6
            ][0]
            a0 = math.degrees(math.atan2(start.y, start.x))
            whole = False
            for a in (a0 + 5, a0 - 5):  # the sweep runs one way from the profile
                above, below = onCircle(30, a, 7.3), onCircle(30, a, 6.9)
                holding = [f for f in shape.Faces if f.isInside(above, 1e-4, True)]
                if holding:
                    self.assertEqual(len(holding), 1)
                    whole = holding[0].isInside(below, 1e-4, True)
                    break
            self.assertTrue(whole)
        FreeCAD.closeDocument(self.Doc.Name)
        self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

        with self.subTest(case="pocket"):
            body = self.Doc.addObject("PartDesign::Body", "Body")
            planes = {f.Role: f for f in body.Origin.OriginFeatures}
            profile = body.newObject("Sketcher::SketchObject", "Profile")
            profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
            profile.MapMode = "FlatFace"
            corners = [(20.0, 0.0), (30.0, 0.0), (30.0, 4.0), (20.0, 4.0)]
            for i in range(4):
                (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % 4]
                profile.addGeometry(Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0)))
            helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
            helix.Profile = profile
            helix.ReferenceAxis = (planes["Z_Axis"], [""])
            helix.Mode = "pitch-turns-angle"
            helix.Pitch = 10.0
            helix.Turns = 0.5
            helix.Refine = True
            self.Doc.recompute()
            shape = helix.Shape
            outer = [
                f
                for f in shape.Faces
                if f.Surface.__class__.__name__ != "Plane" and self.onRadius(f, 30)
            ]
            self.assertEqual(len(outer), 1)
            edges = [
                "Edge%d" % (j + 1)
                for j, e in enumerate(shape.Edges)
                if any(e.isSame(fe) for fe in outer[0].Edges)
            ]
            fillet = body.newObject("PartDesign::Fillet", "Fillet")
            fillet.Base = (helix, edges)
            fillet.Radius = 0.5
            self.Doc.recompute()
            self.assertTrue(fillet.isValid(), fillet.getStatusString())
            hole = body.newObject("Sketcher::SketchObject", "Hole")
            hole.AttachmentSupport = [(planes["YZ_Plane"], "")]
            hole.AttachmentOffset = FreeCAD.Placement(Base.Vector(0, 0, 35), FreeCAD.Rotation())
            hole.MapMode = "FlatFace"
            hole.addGeometry(Part.Circle(Base.Vector(0, 2, 0), Base.Vector(0, 0, 1), 1.0))
            pocket = body.newObject("PartDesign::Pocket", "Pocket")
            pocket.Profile = hole
            pocket.Type = "ThroughAll"
            pocket.Midplane = True
            pocket.Refine = True
            self.Doc.recompute()
            self.assertTrue(pocket.isValid(), pocket.getStatusString())
            shape = pocket.Shape
            self.assertTrue(shape.isValid())
            walls = [
                f
                for f in shape.Faces
                if f.Surface.__class__.__name__ == "Cylinder" and abs(f.Surface.Radius - 1) < 1e-6
            ]
            self.assertEqual(len(walls), 1)
            self.assertAlmostEqual(walls[0].Area, pi * 10, delta=0.2)
        FreeCAD.closeDocument(self.Doc.Name)
        self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

        for kind, seam, instance in (("mirror", 162, 175), ("polar", 200, 185)):
            with self.subTest(case=kind):
                helix = self.makeTubeHelix(rectangle, 16.0, 1.12, seam)
                body = helix.getParentGeoFeatureGroup()
                planes = {f.Role: f for f in body.Origin.OriginFeatures}
                # added to the body once set up: made by newObject, it stays touched and empty
                if kind == "mirror":
                    pattern = self.Doc.addObject("PartDesign::Mirrored", "Mirror")
                    pattern.Originals = [helix]
                    pattern.MirrorPlane = (planes["YZ_Plane"], [""])
                else:
                    pattern = self.Doc.addObject("PartDesign::PolarPattern", "Polar")
                    pattern.Originals = [helix]
                    pattern.Axis = (planes["Z_Axis"], [""])
                    pattern.Angle = 360
                    pattern.Occurrences = 2
                pattern.Refine = True
                body.addObject(pattern)
                self.Doc.recompute()
                pattern.recompute(True)
                self.assertTrue(pattern.isValid(), pattern.getStatusString())
                shape = pattern.Shape
                self.assertTrue(shape.isValid())
                walls = [
                    f
                    for f in shape.Faces
                    if f.Surface.__class__.__name__ == "Cylinder"
                    and abs(f.Surface.Radius - 30) < 1e-6
                    and any(abs(v.Point.z) < 1e-6 for v in f.Vertexes)
                ]
                self.assertEqual(len(walls), 1)
                for a, z in ((instance, 6.9), (5, 6.9), (instance, 3.0)):
                    self.assertTrue(walls[0].isInside(onCircle(30, a, z), 1e-6, True), (a, z))
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testHelixSideAloneOnTheWallsCylinderStaysBSpline(self):
        """A side on the wall's cylinder that merges into no face of the base stays a B-spline,
        as integration's (ops#1303 C1, ruling A; its skeptic's counterexample to a face count).

        The tube's wall is two half-cylinder faces (r 30, h 7, Refine off). The profile (27, 6.5),
        (28, 6.5), (28, 8), (30, 8), (30, 9), (27, 9) on XZ hangs on the tube's top through its
        foot r 27..28 and has a side r 30, z 8..9, above the wall, swept 0.07 turn at pitch 16,
        Refine on. The refine makes the wall one face; the side touches none of it. Expected:
        the one face on r 30 above z 7.5 is the side, a B-spline of area 30 x (2 pi 1.12 / 16) x 1."""
        half = Part.makeCylinder(30, 7, Base.Vector(), Base.Vector(0, 0, 1), 180)
        other = half.copy()
        other.rotate(Base.Vector(), Base.Vector(0, 0, 1), 180)
        halves = half.fuse(other)
        tube = halves.cut(Part.makeCylinder(26, 7))
        walls = [f for f in tube.Faces if self.onRadius(f, 30)]
        self.assertEqual(len(walls), 2)
        body = self.Doc.addObject("PartDesign::Body", "Body")
        planes = {f.Role: f for f in body.Origin.OriginFeatures}
        base = self.Doc.addObject("Part::Feature", "Tube")
        base.Shape = tube
        body.BaseFeature = base
        profile = body.newObject("Sketcher::SketchObject", "Profile")
        profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        corners = [(27.0, 6.5), (28.0, 6.5), (28.0, 8.0), (30.0, 8.0), (30.0, 9.0), (27.0, 9.0)]
        for i in range(len(corners)):
            (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % len(corners)]
            profile.addGeometry(Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0)))
        helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
        helix.Profile = profile
        helix.ReferenceAxis = (planes["Z_Axis"], [""])
        helix.Mode = "pitch-height-angle"
        helix.Pitch = 16.0
        helix.Height = 1.12
        helix.Refine = True
        self.Doc.recompute()
        self.assertTrue(helix.isValid(), helix.getStatusString())
        shape = helix.Shape
        self.assertTrue(shape.isValid())
        above = [f for f in shape.Faces if self.onRadius(f, 30) and f.BoundBox.ZMin > 7.5]
        self.assertEqual(len(above), 1)
        self.assertEqual(above[0].Surface.__class__.__name__, "BSplineSurface")
        self.assertAlmostEqual(above[0].Area, 30 * 2 * pi * 1.12 / 16 * 1, delta=1e-3)

    def testHelixSideOnTheWallWithRefineTurnedOff(self):
        """Refine turned off after the side merged into the wall gives the side as a B-spline
        beside the whole wall, as a recompute with Refine off does (ops#1303 C1, ruling A; its
        skeptic: the raw result before the refine held the side as a cylinder face of its own).

        testHelixSideOnTheWallBecomesTheWall's helix (seam 50), then Refine off. Expected, as a
        fresh recompute with Refine off and integration give: the wall's cylinder faces on r 30
        add up to the wall (2 pi 30 x 7; the tool's imprint splits it in two), each within
        z 0..7, and the side above z 7 is one B-spline face of its own (30 x (2 pi / 16) x 0.995),
        never a cylinder."""
        rectangle = [(29.0, 6.5), (30.0, 6.5), (30.0, 7.5), (29.0, 7.5)]
        helix = self.makeTubeHelix(rectangle, 16.0, 1.12, 50)
        self.assertEqual(
            [f.Surface.__class__.__name__ for f in helix.Shape.Faces if self.onRadius(f, 30)],
            ["Cylinder"],
        )
        helix.Refine = False
        self.Doc.recompute()
        self.assertTrue(helix.isValid(), helix.getStatusString())
        shape = helix.Shape
        self.assertTrue(shape.isValid())
        onWall = [f for f in shape.Faces if self.onRadius(f, 30)]
        cylinders = [f for f in onWall if f.Surface.__class__.__name__ == "Cylinder"]
        others = [f for f in onWall if f.Surface.__class__.__name__ != "Cylinder"]
        self.assertAlmostEqual(sum(f.Area for f in cylinders), 2 * pi * 30 * 7, delta=1e-3)
        for f in cylinders:
            self.assertLessEqual(f.BoundBox.ZMax, 7 + 1e-6)
        self.assertEqual(len(others), 1)
        self.assertAlmostEqual(others[0].Area, 30 * (2 * pi / 16) * 0.995, delta=2e-3)
        self.assertGreaterEqual(min(v.Point.z for v in others[0].Vertexes), 7 - 1e-6)

    def testHelixSideOffTheAxisDirectionStaysBSpline(self):
        """Only a profile edge parallel to the axis sweeps a cylinder (ops#1303 C1, review round 1).

        On the tube (seam at 50 deg), a profile (29, 6.5), (30, 6.5), (30, 7), (30 + 9e-5, 7.5),
        (29, 7.5) on XZ: its outer side is the line r 30, z 6.5..7, parallel to Z, then a line
        tilted off Z by less than the cylinder test's tolerance (1e-4), swept 0.07 turn at pitch
        16. Expected: the parallel line's side merges into the wall, which stays one cylinder face
        holding the bottom circle and the parallel side's part above z 7; the tilted line's side, which spans r 30..30 + 9e-5, stays a
        face of its own and not a cylinder."""
        d = 9e-5
        corners = [(29.0, 6.5), (30.0, 6.5), (30.0, 7.0), (30.0 + d, 7.5), (29.0, 7.5)]
        helix = self.makeTubeHelix(corners, 16.0, 1.12, 50)
        shape = helix.Shape
        walls = [
            f
            for f in shape.Faces
            if f.Surface.__class__.__name__ == "Cylinder"
            and abs(f.Surface.Radius - 30) < 1e-9
            and any(abs(v.Point.z) < 1e-6 for v in f.Vertexes)
        ]
        self.assertEqual(len(walls), 1)
        # the parallel side's part above z 7, integrated over the rise: 0.5 x 0.5 / 2 + 0.62 x 0.5
        above = 0.5 * 0.5 / 2 + (1.12 - 0.5) * 0.5
        self.assertAlmostEqual(
            walls[0].Area, 2 * pi * 30 * 7 + 30 * (2 * pi / 16) * above, delta=1e-3
        )

        def startsAt(face, r, z):
            """Whether the face has the profile's vertex (r, z) (on XZ, where it starts)"""
            return any(
                abs(v.Point.x - r) < 1e-7 and abs(v.Point.y) < 1e-7 and abs(v.Point.z - z) < 1e-6
                for v in face.Vertexes
            )

        tilted = [
            f
            for f in shape.Faces
            if f.Surface.__class__.__name__ != "Plane"
            and startsAt(f, 30, 7.0)
            and startsAt(f, 30 + d, 7.5)
        ]
        self.assertEqual(len(tilted), 1)
        self.assertNotEqual(tilted[0].Surface.__class__.__name__, "Cylinder")

    def testHelixAloneKeepsBSplineSides(self):
        """A helix alone keeps its B-spline sides, as integration's (ops#1303 C1, ruling A of
        review pr-macsitec-r2): a cylinder side that merges into nothing would reach later
        features as a cylinder, and their refines split faces integration keeps whole. Onshape's
        sides are cylinders: face-type debt, ops#1362.

        A rectangle r 29..30, z 0..1, swept 0.5 turn at pitch 4 and 1.5 turns at pitch 4. Expected:
        6 faces, no cylinder; the volume is the rectangle (1) swept round its centroid (r 29.5)."""
        for turns, cylinders in ((0.5, []), (1.5, [])):
            with self.subTest(turns=turns):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                planes = {f.Role: f for f in body.Origin.OriginFeatures}
                profile = body.newObject("Sketcher::SketchObject", "Profile")
                profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
                profile.MapMode = "FlatFace"
                corners = [(29.0, 0.0), (30.0, 0.0), (30.0, 1.0), (29.0, 1.0)]
                for i in range(4):
                    (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % 4]
                    profile.addGeometry(
                        Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0))
                    )
                helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
                helix.Profile = profile
                helix.ReferenceAxis = (planes["Z_Axis"], [""])
                helix.Mode = "pitch-turns-angle"
                helix.Pitch = 4.0
                helix.Turns = turns
                self.Doc.recompute()
                self.assertTrue(helix.isValid(), helix.getStatusString())
                shape = helix.Shape
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Faces), 6)
                radii = sorted(
                    round(f.Surface.Radius, 9)
                    for f in shape.Faces
                    if f.Surface.__class__.__name__ == "Cylinder"
                )
                self.assertEqual(radii, cylinders)
                self.assertAlmostEqual(shape.Volume, 1.0 * 2 * pi * 29.5 * turns, delta=1e-3)
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    # ops#1334 (c909's rulings on PR 675's recheck): a file saved before C1 holds references to
    # the side and the wall as two faces, and to the rim arc between them. Opened in a build
    # that merges them, a reference into the merge binds with a Warning, and one to the rim arc,
    # which is gone, breaks: never silently, solver on or off.
    def makeOlderHelixFile(self, solver, release):
        """S2 (makeTubeHelix's tube, the rectangle r 29..30, z 6.5..7.5, 0.07 turn at pitch 16)
        built at Angle -1e-6, integration's path: the side a B-spline face beside the wall, the
        wall's rim at z 7 in two arcs (5.89 and 182.6 mm long). Datum points on the side, the wall
        and the short arc; saved, then the file as a fork-2.0.0 user has it: \a release as its
        ForkRelease and Angle 0. Returns the file's path and the datums' saved elements."""
        import re
        import shutil
        import tempfile
        import zipfile

        self.Doc.ReferenceSolver = solver
        helix = self.makeTubeHelix([(29.0, 6.5), (30.0, 6.5), (30.0, 7.5), (29.0, 7.5)], 16.0, 1.12)
        helix.Angle = -1e-6
        self.Doc.recompute()
        shape = helix.Shape
        faces = list(enumerate(shape.Faces, 1))
        side = [i for i, f in faces if f.Surface.__class__.__name__ != "Cylinder" and self.onRadius(f, 30)]
        wall = [i for i, f in faces if f.Surface.__class__.__name__ == "Cylinder" and self.onRadius(f, 30)]
        arcs = sorted(
            (e.Length, i)
            for i, e in enumerate(shape.Edges, 1)
            if e.Curve.__class__.__name__ == "Circle"
            and abs(e.Curve.Radius - 30) < 1e-9
            and abs(e.CenterOfMass.z - 7) < 1e-9
        )
        self.assertEqual((len(side), len(wall), len(arcs)), (1, 1, 2))
        # the side reaches z 7 after a rise of 0.5, at the angle 2 pi 0.5 / 16
        self.assertAlmostEqual(arcs[0][0], 30 * 2 * pi * 0.5 / 16, delta=1e-6)
        self.assertAlmostEqual(arcs[1][0], 30 * 2 * pi * (1 - 0.5 / 16), delta=1e-6)
        refs = {"OnSide": f"Face{side[0]}", "OnWall": f"Face{wall[0]}", "OnArc": f"Edge{arcs[0][1]}"}
        body = self.Doc.getObject("Body")
        for name, element in refs.items():
            datum = body.newObject("PartDesign::Point", name)
            datum.AttachmentSupport = [(helix, element)]
            datum.MapMode = "CenterOfMass"
        # a later feature: a reference through it to the wall's face it continues
        chamfer = body.newObject("PartDesign::Chamfer", "Later")
        inner = [
            i
            for i, e in enumerate(shape.Edges, 1)
            if e.Curve.__class__.__name__ == "Circle"
            and abs(e.Curve.Radius - 26) < 1e-9
            and abs(e.CenterOfMass.z) < 1e-9
        ]
        chamfer.Base = (helix, [f"Edge{inner[0]}"])
        chamfer.Size = 0.5
        self.Doc.recompute()
        later = [
            i
            for i, f in enumerate(chamfer.Shape.Faces, 1)
            if f.Surface.__class__.__name__ == "Cylinder" and self.onRadius(f, 30)
        ]
        datum = body.newObject("PartDesign::Point", "OnLater")
        datum.AttachmentSupport = [(chamfer, f"Face{later[0]}")]
        datum.MapMode = "CenterOfMass"
        refs["OnLater"] = f"Face{later[0]}"
        # a reference through a sub-object path: a binder outside the body on Body.Helix.<wall>
        binder = self.Doc.addObject("PartDesign::SubShapeBinder", "Binder")
        binder.Support = [(body, (f"Helix.Face{wall[0]}",))]
        refs["Binder"] = f"Helix.Face{wall[0]}"
        self.Doc.recompute()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        saved = f"{folder}/built.FCStd"
        self.Doc.saveAs(saved)
        older = f"{folder}/older.FCStd"
        with zipfile.ZipFile(saved) as zin, zipfile.ZipFile(older, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "Document.xml":
                    text = data.decode()
                    text = re.sub(r'ForkRelease="\d+"', f'ForkRelease="{release}"', text)
                    angle = re.search(
                        r'<Object name="Helix"[^>]*>.*?<Property name="Angle"[^>]*>\s*<Float value="([^"]+)"',
                        text,
                        re.S,
                    )
                    text = text[: angle.start(1)] + "0" + text[angle.end(1) :]
                    data = text.encode()
                zout.writestr(item, data)
        return older, refs

    def openOlderHelixFile(self, path):
        """Opens \a path (its recompute at open runs) and recomputes it once more"""
        doc = FreeCAD.openDocument(path)
        name = doc.Name  # the test may close it: the cleanup reads the name, not the object
        self.addCleanup(lambda: FreeCAD.closeDocument(name) if name in FreeCAD.listDocuments() else None)
        for obj in doc.Objects:
            obj.touch()
        doc.recompute()
        return doc

    def testReferencesIntoTheMergedWallOfAnOlderFileWarn(self):
        """The side and the wall of a file saved before C1 (release 15) are now one r 30 cylinder
        face, which wholly covers both. Their datums bind to it, with a Warning that says it was
        merged, at the recompute at open and every recompute after; the face's centre of mass is
        the merged wall's (the side's part above z 7 lifts it off the axis), not the side's.
        Control: the same file at release 16 (saved by a build that merges) warns not (a new model:
        testReferencesOnTheMergedWallOfANewModelDontWarn)."""
        for solver in (True, False):
            with self.subTest(solver=solver):
                path, refs = self.makeOlderHelixFile(solver, 15)
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestHelix")
                doc = self.openOlderHelixFile(path)
                helix = doc.getObject("Helix")
                walls = [i for i, f in enumerate(helix.Shape.Faces, 1) if self.onRadius(f, 30)]
                self.assertEqual(len(walls), 1)
                merged = helix.Shape.Faces[walls[0] - 1]
                self.assertEqual(merged.Surface.__class__.__name__, "Cylinder")
                later = doc.getObject("Later")
                laterWalls = [i for i, f in enumerate(later.Shape.Faces, 1) if self.onRadius(f, 30)]
                self.assertEqual(len(laterWalls), 1)
                datum = doc.getObject("OnLater")
                self.assertEqual(datum.AttachmentSupport[0][1], (f"Face{laterWalls[0]}",))
                self.assertIn("Warning", datum.State)
                binder = doc.getObject("Binder")
                self.assertEqual(binder.Support[0][1], (f"Helix.Face{walls[0]}",))
                self.assertIn("Warning", binder.State)
                self.assertIn("merged", binder.getStatusString())
                for name in ("OnSide", "OnWall"):
                    datum = doc.getObject(name)
                    self.assertEqual(datum.AttachmentSupport[0][1], (f"Face{walls[0]}",))
                    self.assertIn("Warning", datum.State, name)
                    self.assertIn("merged", datum.getStatusString(), name)
                    self.assertLess((datum.Placement.Base - merged.CenterOfMass).Length, 1e-6)
                    doc.recompute()
                    datum.touch()
                    doc.recompute()
                    self.assertIn("Warning", datum.State, name)
                FreeCAD.closeDocument(doc.Name)
        for solver in (True, False):
            with self.subTest(solver=solver, release=16):
                path, refs = self.makeOlderHelixFile(solver, 16)
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestHelix")
                doc = self.openOlderHelixFile(path)
                for name in ("OnSide", "OnWall", "OnLater", "Binder"):
                    self.assertNotIn("Warning", doc.getObject(name).State, name)
                FreeCAD.closeDocument(doc.Name)

    def testReferencesOnTheMergedWallOfANewModelDontWarn(self):
        """A datum picked on the merged wall of a model built here, and one through a later
        feature, never warn (ops#1334, R4 of PR 675's pre-push review): solver on and off, at the
        recompute, after a save and reopen, and after touching every feature."""
        import shutil
        import tempfile

        for solver in (True, False):
            with self.subTest(solver=solver):
                self.Doc.ReferenceSolver = solver
                helix = self.makeTubeHelix(
                    [(29.0, 6.5), (30.0, 6.5), (30.0, 7.5), (29.0, 7.5)], 16.0, 1.12
                )
                body = self.Doc.getObject("Body")
                walls = [i for i, f in enumerate(helix.Shape.Faces, 1) if self.onRadius(f, 30)]
                self.assertEqual(len(walls), 1)
                datum = body.newObject("PartDesign::Point", "OnMerged")
                datum.AttachmentSupport = [(helix, f"Face{walls[0]}")]
                datum.MapMode = "CenterOfMass"
                chamfer = body.newObject("PartDesign::Chamfer", "Later")
                inner = [
                    i
                    for i, e in enumerate(helix.Shape.Edges, 1)
                    if e.Curve.__class__.__name__ == "Circle"
                    and abs(e.Curve.Radius - 26) < 1e-9
                    and abs(e.CenterOfMass.z) < 1e-9
                ]
                chamfer.Base = (helix, [f"Edge{inner[0]}"])
                chamfer.Size = 0.5
                self.Doc.recompute()
                later = [i for i, f in enumerate(chamfer.Shape.Faces, 1) if self.onRadius(f, 30)]
                self.assertEqual(len(later), 1)
                onLater = body.newObject("PartDesign::Point", "OnLater")
                onLater.AttachmentSupport = [(chamfer, f"Face{later[0]}")]
                onLater.MapMode = "CenterOfMass"
                self.Doc.recompute()
                expected = {"OnMerged": f"Face{walls[0]}", "OnLater": f"Face{later[0]}"}

                def check(doc, when):
                    for name, element in expected.items():
                        obj = doc.getObject(name)
                        self.assertEqual(obj.AttachmentSupport[0][1], (element,), (name, when))
                        self.assertNotIn("Warning", obj.State, (name, when))
                        self.assertNotIn("Invalid", obj.State, (name, when))

                check(self.Doc, "built")
                folder = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, folder, True)
                path = f"{folder}/new.FCStd"
                self.Doc.saveAs(path)
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestHelix")
                doc = self.openOlderHelixFile(path)
                check(doc, "reopened")
                for obj in doc.Objects:
                    obj.touch()
                doc.recompute()
                check(doc, "touched")
                FreeCAD.closeDocument(doc.Name)
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testRetargetedReferenceOfAnOlderFileDropsItsMergeWarning(self):
        """Solver off, a merged-face note belongs to the object and the element the reference
        bound to (ops#1334, R3 of PR 675's pre-push review). The older file's OnSide retargeted to
        the face of the same index on another object (a 12-sided prism, which has it) warns no
        more; OnWall, still on the merged face, does."""
        path, refs = self.makeOlderHelixFile(False, 15)
        FreeCAD.closeDocument(self.Doc.Name)
        self.Doc = FreeCAD.newDocument("PartDesignTestHelix")
        doc = self.openOlderHelixFile(path)
        helix = doc.getObject("Helix")
        walls = [i for i, f in enumerate(helix.Shape.Faces, 1) if self.onRadius(f, 30)]
        side = doc.getObject("OnSide")
        self.assertEqual(side.AttachmentSupport[0][1], (f"Face{walls[0]}",))
        self.assertIn("merged", side.getStatusString())
        prism = doc.addObject("Part::Prism", "Other")
        prism.Polygon = 12
        prism.Placement.Base = Base.Vector(100, 0, 0)
        doc.recompute()
        self.assertGreaterEqual(len(prism.Shape.Faces), walls[0])
        side.AttachmentSupport = [(prism, f"Face{walls[0]}")]
        doc.recompute()
        self.assertEqual(side.AttachmentSupport[0][0], prism)
        self.assertEqual(side.AttachmentSupport[0][1], (f"Face{walls[0]}",))
        self.assertNotIn("merged", side.getStatusString())
        self.assertNotIn("Warning", side.State)
        side.touch()
        doc.recompute()
        self.assertNotIn("Warning", side.State)
        wall = doc.getObject("OnWall")
        self.assertIn("Warning", wall.State)
        self.assertIn("merged", wall.getStatusString())

    def testPieceOfTheMergedWallKeepsItsReferenceThroughARename(self):
        """A groove ring r 28..31 parts the merged r 30 wall of a new model into two bands; a
        datum on the upper band (which holds the side, and so the merge's marker) keeps it when the
        groove's profile is drawn anew a little lower (its edges renamed). The marker alias the
        later feature continues is never matched as a second name of the band (ops#1334, R1 of PR
        675's pre-push review): solver on and off, after a save and reopen, no Warning."""
        import shutil
        import tempfile

        def ring(sketch, z0, z1):
            sketch.deleteAllGeometry()
            corners = [(28.0, z0), (31.0, z0), (31.0, z1), (28.0, z1)]
            for i in range(4):
                (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % 4]
                sketch.addGeometry(Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0)))

        def upperBand(feature):
            bands = [
                (f.BoundBox.ZMax, i)
                for i, f in enumerate(feature.Shape.Faces, 1)
                if self.onRadius(f, 30)
            ]
            self.assertEqual(len(bands), 2)
            return f"Face{max(bands)[1]}"

        for solver in (True, False):
            with self.subTest(solver=solver):
                self.Doc.ReferenceSolver = solver
                helix = self.makeTubeHelix(
                    [(29.0, 6.5), (30.0, 6.5), (30.0, 7.5), (29.0, 7.5)], 16.0, 1.12
                )
                body = self.Doc.getObject("Body")
                planes = {f.Role: f for f in body.Origin.OriginFeatures}
                sketch = body.newObject("Sketcher::SketchObject", "GrooveProfile")
                sketch.AttachmentSupport = [(planes["XZ_Plane"], "")]
                sketch.MapMode = "FlatFace"
                ring(sketch, 3.0, 4.0)
                groove = body.newObject("PartDesign::Groove", "Ring")
                groove.Profile = sketch
                groove.ReferenceAxis = (planes["Z_Axis"], [""])
                groove.Angle = 360
                self.Doc.recompute()
                self.assertTrue(groove.isValid(), groove.getStatusString())
                datum = body.newObject("PartDesign::Point", "OnBand")
                datum.AttachmentSupport = [(groove, upperBand(groove))]
                datum.MapMode = "CenterOfMass"
                self.Doc.recompute()
                folder = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, folder, True)
                path = f"{folder}/band.FCStd"
                self.Doc.saveAs(path)
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestHelix")
                doc = self.openOlderHelixFile(path)
                groove = doc.getObject("Ring")
                datum = doc.getObject("OnBand")
                self.assertEqual(datum.AttachmentSupport[0][1], (upperBand(groove),))
                ring(doc.getObject("GrooveProfile"), 2.5, 3.5)
                doc.recompute()
                self.assertTrue(groove.isValid(), groove.getStatusString())
                band = upperBand(groove)
                self.assertEqual(datum.AttachmentSupport[0][1], (band,))
                self.assertNotIn("Warning", datum.State)
                self.assertNotIn("Invalid", datum.State)
                face = groove.Shape.getElement(band)
                self.assertLess((datum.Placement.Base - face.CenterOfMass).Length, 1e-6)
                FreeCAD.closeDocument(doc.Name)
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestHelix")

    def testOnlyTheFaceTheSideMergedIntoIsMarked(self):
        """The merge's marker (an alias with an MRG section, ops#1334) goes on the wall face the
        side merged into, and on no other face on its cylinder. A ring groove r 28..30, z 3..4
        parts the tube's outer wall into two bands, z 0..3 and z 4..7, that don't meet. The side
        (above z 7) merges into the upper band only: one r 30 face of area 2 pi 30 x 3 plus the
        side's part, marked, and one of 2 pi 30 x 3, not."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        planes = {f.Role: f for f in body.Origin.OriginFeatures}
        base = self.Doc.addObject("Part::Feature", "Tube")
        groove = Part.makeCylinder(30, 1, Base.Vector(0, 0, 3)).cut(
            Part.makeCylinder(28, 1, Base.Vector(0, 0, 3))
        )
        base.Shape = Part.makeCylinder(30, 7).cut(Part.makeCylinder(26, 7)).cut(groove)
        body.BaseFeature = base
        profile = body.newObject("Sketcher::SketchObject", "Profile")
        profile.AttachmentSupport = [(planes["XZ_Plane"], "")]
        profile.MapMode = "FlatFace"
        corners = [(29.0, 6.5), (30.0, 6.5), (30.0, 7.5), (29.0, 7.5)]
        for i in range(4):
            (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % 4]
            profile.addGeometry(Part.LineSegment(Base.Vector(x1, y1, 0), Base.Vector(x2, y2, 0)))
        helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
        helix.Profile = profile
        helix.ReferenceAxis = (planes["Z_Axis"], [""])
        helix.Mode = "pitch-height-angle"
        helix.Pitch = 16.0
        helix.Height = 1.12
        helix.Refine = True
        self.Doc.recompute()
        self.assertTrue(helix.isValid(), helix.getStatusString())
        shape = helix.Shape
        marked = {name for mapped, name in shape.ElementMap.items() if ";MRG;" in mapped}
        bands = {f"Face{i}": f for i, f in enumerate(shape.Faces, 1) if self.onRadius(f, 30)}
        self.assertEqual(sorted(f.Surface.__class__.__name__ for f in bands.values()), ["Cylinder"] * 2)
        above = 0.5 * 0.5 + 0.5 * 0.5**2 + (1.12 - 0.5)
        upper = [n for n, f in bands.items() if f.BoundBox.ZMin > 3.5]
        lower = [n for n, f in bands.items() if f.BoundBox.ZMax < 3.5]
        self.assertAlmostEqual(bands[upper[0]].Area, 2 * pi * 30 * 3 + 30 * 2 * pi / 16 * above, delta=1e-3)
        self.assertAlmostEqual(bands[lower[0]].Area, 2 * pi * 30 * 3, delta=1e-3)
        self.assertEqual(marked, set(upper))

    def testRimArcOfAnOlderFileBreaks(self):
        """The 5.89 mm arc of the wall's rim under the side, in a file saved before C1, is gone:
        the wall runs on into the side there. Only the other arc (182.6 mm, the rest of the
        circle, sharing its two end points) is left. The arc's datum breaks, solver on as solver
        off: its reference goes missing (`?Edge`) and the datum isn't Up-to-date. It doesn't move
        to the other arc's centre of mass across the tube. Solver off the status says the
        subshape isn't found; with the solver on, the long arc is its candidate."""
        for solver in (True, False):
            with self.subTest(solver=solver):
                path, refs = self.makeOlderHelixFile(solver, 15)
                FreeCAD.closeDocument(self.Doc.Name)
                self.Doc = FreeCAD.newDocument("PartDesignTestHelix")
                doc = self.openOlderHelixFile(path)
                datum = doc.getObject("OnArc")
                element = datum.AttachmentSupport[0][1][0]
                self.assertTrue(element.startswith("?Edge"), element)
                self.assertNotIn("Up-to-date", datum.State)
                if solver:
                    self.assertIn("candidates: Edge", datum.getStatusString())
                else:
                    # the geometric search's midpoint test drops the long arc (Part's
                    # searchElementCacheMidpointTestIsForClosedCurvesOnly); the sibling rule
                    # (App's OrderedSibling.predicate) isn't reached on this model
                    self.assertEqual(
                        datum.getStatusString(), f"AttachEngine3D: subshape not found Helix.{element}"
                    )
                FreeCAD.closeDocument(doc.Name)

    def tearDown(self):
        FreeCAD.closeDocument("PartDesignTestHelix")
