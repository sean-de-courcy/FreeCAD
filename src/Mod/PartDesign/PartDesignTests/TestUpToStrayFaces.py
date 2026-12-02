# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1266, notes/upto-first-stray-faces-1266.md)

"""An up-to prism's tool is its solids: faces inside them bound nothing. A pocket up to first into a
T cavity (a stem, two elbows of zero inner radius and a cross chamber, all of radius R) got a tool
whose solid held two open shells of internal faces (on the chamber's cylinder and that cylinder
moved one unit along the pocket), and the cut kept their pieces inside the part: faces Onshape
doesn't have, in a result of three shells.

Designed geometry: the part is built from PartDesign primitives in round numbers, and every expected
value is closed-form or comes from Boolean operations on primitives that don't involve the feature.
The tool of a disk of radius r <= R up to the chamber's far wall has the volume
integral over the disk of R + sqrt(R^2 - z^2); for r = R that is R^3 (pi + 8/3).
"""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector
R = 10.0
Y0 = -5.0


def bounding(shape):
    """Whether every face of `shape` bounds its solid (none oriented Internal or External)."""
    return all(f.Orientation in ("Forward", "Reversed") for f in shape.Faces)


def areasByKind(shape):
    """The total area of the faces of `shape` on each kind of surface."""
    areas = {}
    for face in shape.Faces:
        kind = face.Surface.__class__.__name__
        areas[kind] = areas.get(kind, 0.0) + face.Area
    return areas


def toolVolume(r):
    """The volume of the disk of radius r swept along y up to the chamber's far wall."""
    n = 4000
    h = 2 * r / n
    total = 0.0
    for i in range(n):
        z = -r + (i + 0.5) * h
        chord = 2 * math.sqrt(r * r - z * z)
        total += chord * (R + math.sqrt(R * R - z * z)) * h
    return total


class TestUpToStrayFaces(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TestUpToStrayFaces")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def tee(self, r):
        """The block with the T cavity, then a pocket up to first of a circle of radius r centred
        on the stem's axis at the stem's end (y = Y0), along +y."""
        body = self.doc.addObject("PartDesign::Body", "Body")
        block = body.newObject("PartDesign::AdditiveBox", "Block")
        block.Length, block.Width, block.Height = 60, 40, 40
        block.Placement = App.Placement(V(-30, -20, -20), App.Rotation())
        stem = body.newObject("PartDesign::SubtractiveCylinder", "Stem")
        stem.Radius, stem.Height = R, 15
        stem.Placement = App.Placement(V(0, -20, 0), App.Rotation(V(1, 0, 0), -90))
        chamber = body.newObject("PartDesign::SubtractiveCylinder", "Chamber")
        chamber.Radius, chamber.Height = R, 2 * R
        chamber.Placement = App.Placement(V(-R, Y0 + R, 0), App.Rotation(V(0, 1, 0), 90))
        left = body.newObject("PartDesign::SubtractiveTorus", "ElbowL")
        left.Radius1, left.Radius2, left.Angle3 = R, R, 90
        left.Placement = App.Placement(V(-R, Y0, 0), App.Rotation())
        right = body.newObject("PartDesign::SubtractiveTorus", "ElbowR")
        right.Radius1, right.Radius2, right.Angle3 = R, R, 90
        right.Placement = App.Placement(V(R, Y0, 0), App.Rotation(V(0, 0, 1), 90))
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        sketch.Placement = App.Placement(V(0, Y0, 0), App.Rotation(V(1, 0, 0), 90))
        sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), r))
        pocket = body.newObject("PartDesign::Pocket", "Cut")
        pocket.Profile, pocket.Type, pocket.Refine = sketch, "UpToFirst", True
        self.doc.recompute()
        return right, pocket

    def expectedTool(self, r):
        """The tool from primitives: the disk's cylinder up to the chamber's axis, plus its part
        inside the chamber beyond it."""
        along_y = V(0, 1, 0)
        short = Part.makeCylinder(r, R, V(0, Y0, 0), along_y)
        beyond = Part.makeCylinder(r, R, V(0, Y0 + R, 0), along_y)
        chamber = Part.makeCylinder(R, 2 * R, V(-R, Y0 + R, 0), V(1, 0, 0))
        return short.fuse(beyond.common(chamber)).removeSplitter()

    def checkTee(self, r):
        before, pocket = self.tee(r)
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        tool = pocket.AddSubShape
        # The tool: one solid bounded by one closed shell of 3 faces (the side, the disk, the
        # piece of the chamber's far wall), of the closed-form volume
        self.assertEqual(len(tool.Solids), 1)
        self.assertEqual(len(tool.Shells), 1)
        self.assertTrue(tool.Shells[0].isClosed())
        self.assertTrue(bounding(tool), "the tool holds faces that bound nothing")
        self.assertEqual(len(tool.Faces), 3)
        self.assertAlmostEqual(tool.Volume, toolVolume(r), delta=1e-3 * toolVolume(r))
        if r == R:
            self.assertAlmostEqual(tool.Volume, R**3 * (math.pi + 8.0 / 3.0), places=3)
        # The result: one solid, one closed shell, every face bounds it; volume and faces as the
        # cut of the part before by the tool from primitives, surface kind by kind
        base = before.Shape
        expected = base.cut(self.expectedTool(r)).removeSplitter()
        result = pocket.Shape
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Shells), 1, "the result has stray shells")
        self.assertTrue(result.Shells[0].isClosed())
        self.assertTrue(bounding(result), "the result holds faces that bound nothing")
        self.assertAlmostEqual(result.Volume, expected.Volume, delta=1e-7 * expected.Volume)
        # Every face counts, those that bound nothing too: the area of each kind of surface is the
        # cut's from primitives. Not the face count: the chamber's end caps come out in two halves
        # on integration too, a split of another class
        got, want = areasByKind(result), areasByKind(expected)
        self.assertEqual(sorted(got), sorted(want))
        for kind, area in want.items():
            self.assertAlmostEqual(got[kind], area, delta=1e-6 * area, msg=kind)
        return base, result

    def testTeeCuspsLeaveNoStrayFaces(self):
        """The profile as wide as the tube: the pocket removes the two cusps under the chamber;
        before the fix the tool held 8 internal faces and the result kept 2."""
        base, result = self.checkTee(R)
        # The cusps are removed: the result is lighter than the part before
        self.assertLess(result.Volume, base.Volume - 1e-3)

    def testTeeNarrowerProfile(self):
        """The control: a profile of 0.9 R leaves the cusps' tips; its tool was always clean."""
        self.checkTee(0.9 * R)

    def testBaseKeepsItsOwnInternalFace(self):
        """Only the tool's faces that bound nothing are dropped: a face inside the base, away from
        the pocket, stays (the base's own, made by a general fuse of a block and a square)."""
        block = Part.makeBox(40, 20, 20)
        square = Part.makePlane(10, 10, V(25, 5, 10))
        solid = block.generalFuse([square])[0].Solids[0]
        self.assertEqual(sum(1 for f in solid.Faces if f.Orientation == "Internal"), 1)
        base = self.doc.addObject("Part::Feature", "Base")
        base.Shape = solid
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        # A pocket up to the block's bottom face from a square on its top, at x 5..15
        sketch = body.newObject("Sketcher::SketchObject", "Profile")
        sketch.Placement = App.Placement(V(0, 0, 20), App.Rotation())
        corners = [V(5, 5, 0), V(15, 5, 0), V(15, 15, 0), V(5, 15, 0)]
        for a, b in zip(corners, corners[1:] + corners[:1]):
            sketch.addGeometry(Part.LineSegment(a, b))
        bottom = [
            i + 1
            for i, f in enumerate(base.Shape.Faces)
            if abs(f.CenterOfMass.z) < 1e-9 and f.Orientation != "Internal"
        ]
        self.assertEqual(len(bottom), 1)
        pocket = body.newObject("PartDesign::Pocket", "Cut")
        pocket.Profile, pocket.Type = sketch, "UpToFace"
        pocket.UpToFace = (base, ["Face%d" % bottom[0]])
        self.doc.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertTrue(bounding(pocket.AddSubShape))
        result = pocket.Shape
        self.assertAlmostEqual(result.Volume, 40 * 20 * 20 - 10 * 10 * 20, places=6)
        internal = [f for f in result.Faces if f.Orientation == "Internal"]
        self.assertEqual(len(internal), 1, "the base's own internal face was dropped")
        self.assertAlmostEqual(internal[0].Area, 100.0, places=6)

