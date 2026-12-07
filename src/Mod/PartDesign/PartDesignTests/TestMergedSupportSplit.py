# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1334)

"""A list reference that a merge collapsed, in a document without the reference solver: when the
merged element splits again, the entries that held its one name take its pieces in turn. Before
the fix every entry took the first piece, and the datum moved silently (review pr682-r1w, ops#1334
7455595584).

Designed geometry. A wall (a padded circle r 20, 30 high, or a revolved frustum r 20 to 16) has a V
groove through all whose apex touches the top circle at one point, 135 degrees off the seam, all
refined. A datum point sits at the centre of mass of the wall's faces. The apex is lowered (the
wall is one face) and raised again. The expected point is the area-weighted centre of mass of the
wall's faces on the edited model.
"""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher  # noqa: F401  (registers the sketch type)

V = App.Vector
R, H, K, BELOW, ANGLE = 20.0, 30.0, 0.25, -10.0, 135.0


class TestMergedSupportSplit(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("MergedSupportSplit")
        self.Doc.ReferenceSolver = False  # new documents start with it on (ops#7 Q7)

    def tearDown(self):
        App.closeDocument(self.Doc.Name)

    def build(self, s, kind="cylinder", rtop=R):
        self.s, self.kind, self.rtop = s, kind, rtop
        body = self.Doc.addObject("PartDesign::Body", "Body")
        profile = self.Doc.addObject("Sketcher::SketchObject", "Profile")
        body.addObject(profile)
        if kind == "cylinder":
            profile.addGeometry(Part.Circle(V(), V(0, 0, 1), R * s), False)
            base = body.newObject("PartDesign::Pad", "Pad")
            base.Profile = profile
            base.Length = H * s
        else:
            profile.Placement = App.Placement(V(), App.Rotation(V(1, 0, 0), 90))
            points = [V(0, 0), V(R * s, 0), V(rtop * s, H * s), V(0, H * s)]
            profile.addGeometry(self.closed(points), False)
            base = body.newObject("PartDesign::Revolution", "Revolution")
            base.Profile = profile
            base.ReferenceAxis = (profile, ["V_Axis"])
            base.Angle = 360
        base.Refine = True
        turned = App.Rotation(V(0, 0, 1), ANGLE).multiply(App.Rotation(V(1, 0, 0), 90))
        self.notch = self.Doc.addObject("Sketcher::SketchObject", "Notch")
        body.addObject(self.notch)
        self.notch.Placement = App.Placement(V(), turned)
        self.notch.addGeometry(self.closed(self.triangle(H)), False)
        self.pocket = body.newObject("PartDesign::Pocket", "Pocket")
        self.pocket.Profile = self.notch
        self.pocket.Type = "ThroughAll"
        self.pocket.SideType = "Symmetric"
        self.pocket.Refine = True
        self.Doc.recompute()
        self.body = body

    @staticmethod
    def closed(points):
        return [Part.LineSegment(p, q) for p, q in zip(points, points[1:] + points[:1])]

    def triangle(self, apex):
        s, depth = self.s, apex - BELOW
        return [
            V(self.rtop * s, apex * s),
            V((self.rtop - K * depth) * s, BELOW * s),
            V((self.rtop + K * depth) * s, BELOW * s),
        ]

    def moveApex(self, apex):
        geometry = self.notch.Geometry
        p, q, r = self.triangle(apex)
        for line, (a, b) in zip(geometry, ((p, q), (q, r), (r, p))):
            line.StartPoint, line.EndPoint = a, b
        self.notch.Geometry = geometry
        self.Doc.recompute()

    def wallFaces(self):
        """The wall's faces on the pocket, by index name"""
        names = []
        for i, face in enumerate(self.pocket.Shape.Faces, 1):
            surface = face.Surface
            if self.kind == "cylinder":
                if isinstance(surface, Part.Cylinder) and abs(surface.Radius - R * self.s) < 1e-6 * self.s:
                    names.append(f"Face{i}")
            elif isinstance(surface, Part.Cone):
                names.append(f"Face{i}")
        return names

    def centreOf(self, names):
        faces = [self.pocket.Shape.getElement(n) for n in names]
        area = sum(f.Area for f in faces)
        centre = V()
        for f in faces:
            centre += f.CenterOfMass * (f.Area / area)
        return centre

    def datum(self, names, name="WallCentre"):
        point = self.body.newObject("PartDesign::Point", name)
        point.AttachmentSupport = [(self.pocket, n) for n in names]
        point.MapMode = "CenterOfMass"
        self.Doc.recompute()
        return point

    @staticmethod
    def subsOf(point):
        """Every sub of the support, in order (the property groups them by object)"""
        return [sub for _, subs in point.AttachmentSupport for sub in subs]

    def assertOnWall(self, point, step):
        wall = self.wallFaces()
        subs = sorted(self.subsOf(point))
        self.assertTrue(point.isValid(), f"{step}: {point.getStatusString()}")
        if len(wall) > 1:
            self.assertEqual(len(subs), len(set(subs)), f"{step}: an entry repeats a piece: {subs}")
        self.assertEqual(sorted(set(subs)), sorted(wall), f"{step}: support {subs}, wall {wall}")
        expected = self.centreOf(wall)
        self.assertLess(
            (point.Placement.Base - expected).Length,
            1e-6 * self.s * 100,
            f"{step}: datum at {point.Placement.Base}, the wall's centre is {expected}",
        )

    def lowerAndBack(self, s, kind="cylinder", rtop=R):
        self.build(s, kind, rtop)
        if len(self.wallFaces()) < 2:
            self.skipTest("this build keeps the notched band in one face: nothing collapses")
        point = self.datum(self.wallFaces())
        self.assertOnWall(point, "build")
        self.moveApex(26.0)
        self.assertOnWall(point, "lower")
        self.moveApex(H)
        if len(self.wallFaces()) < 2:
            self.skipTest("this build merges the band at 'back': nothing splits")
        self.assertOnWall(point, "back")
        return point

    def testCylinder60(self):
        """The band splits again: the datum's two entries take both pieces"""
        self.lowerAndBack(1.0)

    def testCylinder600(self):
        self.lowerAndBack(10.0)

    def testCone60(self):
        self.lowerAndBack(1.0, kind="cone", rtop=16.0)

    def testCollapsedEntriesStayWithoutASplit(self):
        """Entries a merge collapsed onto one face, and an edit that changes that face without
        splitting it: both stay on the one face"""
        self.build(1.0)
        if len(self.wallFaces()) < 2:
            self.skipTest("this build keeps the notched band in one face")
        point = self.datum(self.wallFaces())
        self.moveApex(26.0)
        self.assertOnWall(point, "lower")
        self.moveApex(24.0)
        self.assertEqual(len(self.wallFaces()), 1)
        self.assertEqual(len(self.subsOf(point)), 2)
        self.assertOnWall(point, "lower again")

    def testOneEntryKeepsOnePiece(self):
        """A datum on one piece only (one entry, no duplicates): after the merge and the split it
        still sits at the centre of one whole wall piece"""
        self.build(1.0)
        wall = self.wallFaces()
        if len(wall) < 2:
            self.skipTest("this build keeps the notched band in one face")
        point = self.datum(wall[:1], "PieceCentre")
        self.moveApex(26.0)
        self.moveApex(H)
        self.assertTrue(point.isValid(), point.getStatusString())
        subs = self.subsOf(point)
        self.assertEqual(len(subs), 1)
        self.assertIn(subs[0], self.wallFaces())
        self.assertLess((point.Placement.Base - self.centreOf(subs)).Length, 1e-4)

    def testSolverOnUnchanged(self):
        """With the reference solver on, the split restores both pieces: the change is for
        documents without the solver only (at 'lower' the solver breaks the reference today,
        which this test doesn't pin down)"""
        self.Doc.ReferenceSolver = True
        self.build(1.0)
        wall = self.wallFaces()
        if len(wall) < 2:
            self.skipTest("this build keeps the notched band in one face")
        point = self.datum(wall)
        self.moveApex(26.0)
        self.moveApex(H)
        self.assertOnWall(point, "back")


if __name__ == "__main__":
    unittest.main()
