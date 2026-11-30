# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH, ops#1188: a solver document saved at a naming revision at or above the rename floor
# (23) follows its references by name across the local bumps 24-26, as after a fix without a
# bump, instead of taking the place-only migration that refused every pick of a feature the
# build changed. Design: the ops repo's notes/naming-migration-join-1188.md (the case numbers
# below are its). Fixtures: Fixtures/JoinRev23*.FCStd, saved at revision 23 by
# Fixtures/make_join_rev23.py, whose docstring gives the designed geometry.

import math
import os
import re
import shutil
import tempfile
import unittest
import zipfile

import FreeCAD as App
import Part

V = App.Vector
FIXTURES = os.path.join(os.path.dirname(__file__), "Fixtures")
R = 8.0
TOP = 10.0
DEPTH = 4.0
TOL = 1e-6
FOLLOWED = re.compile(r"element references solved again after a naming change")


def statuses(obj):
    return [entry["status"] for entry in App.getReferenceReport(obj)]


def edges(shape):
    return [e for e in shape.Edges]


def isJoinedRim(shape, z=TOP, x=0.0):
    """The one edge of `shape` is the whole rim: the half circle of radius 8 about (x, 0) at z."""
    if len(shape.Edges) != 1:
        return False
    edge = shape.Edges[0]
    return (isinstance(edge.Curve, Part.Circle) and abs(edge.Curve.Radius - R) < TOL
            and abs(edge.Length - math.pi * R) < 1e-6 and abs(edge.Curve.Center.x - x) < 1e-6
            and abs(edge.CenterOfMass.z - z) < TOL)


def isFloor(shape, x=0.0):
    """The one face of `shape` is the pocket's floor: the half disc of radius 8 about (x, 0) at
    z = 6."""
    if len(shape.Faces) != 1:
        return False
    face = shape.Faces[0]
    return (face.Surface.TypeId == "Part::GeomPlane" and abs(face.Area - math.pi * R * R / 2) < 1e-6
            and abs(face.CenterOfMass.z - (TOP - DEPTH)) < TOL and abs(face.CenterOfMass.x - x) < 1e-6)


def isChordBottom(shape):
    """The one edge of `shape` is the chord's bottom edge, (-8, 0, 6) to (8, 0, 6)."""
    if len(shape.Edges) != 1:
        return False
    ends = sorted((v.Point for v in shape.Edges[0].Vertexes), key=lambda p: p.x)
    return len(ends) == 2 and (ends[0] - V(-R, 0, 6)).Length < TOL and (ends[1] - V(R, 0, 6)).Length < TOL


def setArc(sketch, index, center, radius):
    """Moves an arc onto another circle, its angles kept: it keeps its geometry ID."""
    geometry = sketch.Geometry
    geometry[index].Center = V(*center, 0)
    geometry[index].Radius = radius
    sketch.Geometry = geometry


def setLine(sketch, index, start, end):
    geometry = sketch.Geometry
    geometry[index].StartPoint = V(*start, 0)
    geometry[index].EndPoint = V(*end, 0)
    sketch.Geometry = geometry


def rewrite(path, revision):
    """The file as if saved at `revision`: its `.F23` tokens and `NamingRevision` replaced."""
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    xml = files["Document.xml"]
    xml = xml.replace(b".F23.", b".F%d." % revision).replace(b'NamingRevision="23"', b'NamingRevision="%d"' % revision)
    files["Document.xml"] = xml
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


class TestNamingJoinMigration(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="JoinMigration")
        self.documents = []

    def tearDown(self):
        for name in reversed(self.documents):
            if name in App.listDocuments():
                App.closeDocument(name)
        shutil.rmtree(self.folder, True)

    def open(self, name="JoinRev23", prepare=None, edit=None):
        """A copy of the fixture, `prepare` applied to the file, opened; `edit` applied before the
        first recompute; recomputed. Returns the document and the binders' shapes as restored."""
        path = os.path.join(self.folder, name + ".FCStd")
        shutil.copy(os.path.join(FIXTURES, name + ".FCStd"), path)
        if prepare:
            prepare(path)
        doc = App.openDocument(path)
        self.documents.append(doc.Name)
        restored = {o.Name: o.Shape.copy() for o in doc.Objects if o.TypeId == "PartDesign::SubShapeBinder"}
        if edit:
            edit(doc)
        doc.recompute()
        return doc, restored

    def assertUntouched(self, binder, test):
        self.assertTrue(binder.isValid(), binder.getStatusString())
        self.assertTrue(test(binder.Shape), binder.Name)
        self.assertNotIn("broken", statuses(binder))
        self.assertNotIn("guessed", statuses(binder))

    def test1UntouchedPicksStay(self):
        """Case 1: picks the join didn't touch (the floor, the chord's bottom edge, an outer
        edge) keep their elements."""
        doc, restored = self.open()
        self.assertUntouched(doc.BinderFloor, isFloor)
        self.assertUntouched(doc.BinderHigh, isChordBottom)
        fillet = doc.FilletOuter
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        edge = doc.OuterPocket.Shape.getElement(fillet.Base[1][0])
        self.assertAlmostEqual(edge.Length, 40.0)
        self.assertTrue(all(abs(v.Point.y + 20) < TOL and abs(v.Point.z - TOP) < TOL for v in edge.Vertexes))

    def test3PickOnOnePieceIsTheJoinedRim(self):
        """Case 3: a pick on R1 alone is the joined rim, plainly (no guess, no warning)."""
        doc, _ = self.open()
        self.assertTrue(doc.BinderR1.isValid(), doc.BinderR1.getStatusString())
        self.assertTrue(isJoinedRim(doc.BinderR1.Shape))
        self.assertEqual(statuses(doc.BinderR1), ["resolved"])

    def test4PicksOnBothPiecesAreTheRimOnce(self):
        """Case 4: a round on R1 and R2 is a round on the joined rim, once: one torus face."""
        doc, _ = self.open()
        for fillet, pocket in ((doc.FilletRims, doc.RimsPocket), (doc.FilletRefined, doc.RefinedPocket)):
            self.assertTrue(fillet.isValid(), fillet.getStatusString())
            subs = fillet.Base[1]
            self.assertEqual(len(subs), 1, subs)
            self.assertTrue(isJoinedRim(pocket.Shape.getElement(subs[0])))
            self.assertEqual(len([f for f in fillet.Shape.Faces if isinstance(f.Surface, Part.Toroid)]), 1)
            self.assertEqual(statuses(fillet), ["resolved"])

    def test5WallPickIsTheJoinedWall(self):
        """Case 5: a face pick on W1 is the joined wall, the half cylinder."""
        doc, _ = self.open()
        binder = doc.BinderW1
        self.assertTrue(binder.isValid(), binder.getStatusString())
        self.assertEqual(len(binder.Shape.Faces), 1)
        face = binder.Shape.Faces[0]
        self.assertIsInstance(face.Surface, Part.Cylinder)
        self.assertAlmostEqual(face.Area, math.pi * R * DEPTH, places=6)
        self.assertEqual(statuses(binder), ["resolved"])

    def test6SeamAndJointBreakLoud(self):
        """Case 6: the seam edge and the joint vertex are gone (Onshape has neither): their picks
        break with an error; the others stand."""
        doc, _ = self.open()
        for name in ("BinderSeam", "BinderJoint"):
            binder = doc.getObject(name)
            self.assertFalse(binder.isValid(), name)
            self.assertEqual(statuses(binder), ["broken"])
        self.assertTrue(doc.BinderR1.isValid())
        self.assertTrue(doc.FilletRims.isValid())

    def test7EditBeforeTheFirstRecompute(self):
        """Case 7: with the pocket slid 10 along x before the first recompute, the picks whose
        name holds follow it (the floor; the rim and the wall with the re-join's record); the
        seam breaks."""
        def slide(doc):
            doc.RimsProfile.Placement.Base = V(10, 0, TOP)
        doc, restored = self.open(edit=slide)
        self.assertTrue(doc.BinderFloor.isValid())
        self.assertTrue(isFloor(doc.BinderFloor.Shape, x=10.0))
        self.assertTrue(isJoinedRim(doc.BinderR1.Shape, x=10.0))
        self.assertEqual(statuses(doc.BinderR1), ["guessed"])
        self.assertEqual(statuses(doc.BinderW1), ["guessed"])
        self.assertFalse(doc.BinderSeam.isValid())

    def test8UsersOwnJoinKeepsItsRecord(self):
        """Case 8: an edit puts A2 on A1's circle in the first recompute: the pick on R1 is the
        joined rim, with the re-join's record (the user's join, ops#1165)."""
        def join(doc):  # A2 dragged onto A1's circle, the line after it: they keep their IDs
            setArc(doc.ApartProfile, 1, (0, 0), R)
            setLine(doc.ApartProfile, 2, (-R, 0), (R, 0))
        doc, _ = self.open(edit=join)
        binder = doc.BinderApartR1
        self.assertTrue(binder.isValid(), binder.getStatusString())
        self.assertTrue(isJoinedRim(binder.Shape))
        self.assertEqual(statuses(binder), ["guessed"])

    def test10LoftPicksBreakLoud(self):
        """Case 10 (debt: Onshape keeps the side face and the circle): picks on the circle loft's
        side-face half, a piece of its top circle and an old seam edge break with an error; none
        takes another element."""
        doc, _ = self.open()
        self.assertEqual(len([f for f in doc.Loft.Shape.Faces if f.Surface.TypeId != "Part::GeomPlane"]), 1)
        for name in ("BinderLoftSide", "BinderLoftCircle", "BinderLoftSeam"):
            binder = doc.getObject(name)
            self.assertFalse(binder.isValid(), name)
            self.assertEqual(statuses(binder), ["broken"], name)

    def test11CrossDocument(self):
        """Case 11: a consumer saved at 23, its producer re-saved at this build's revision: the
        pick on R1 is the joined rim (with the re-join's record: the other document's edits
        aren't seen), the floor pick keeps the floor."""
        for name in ("JoinRev23Producer", "JoinRev23Consumer"):
            shutil.copy(os.path.join(FIXTURES, name + ".FCStd"), self.folder)
        producer = App.openDocument(os.path.join(self.folder, "JoinRev23Producer.FCStd"))
        self.documents.append(producer.Name)
        producer.recompute()
        producer.save()
        App.closeDocument(producer.Name)
        consumer = App.openDocument(os.path.join(self.folder, "JoinRev23Consumer.FCStd"))
        self.documents.append(consumer.Name)
        self.documents.append("JoinRev23Producer")
        consumer.recompute()
        self.assertTrue(consumer.XBinderR1.isValid(), consumer.XBinderR1.getStatusString())
        self.assertTrue(isJoinedRim(consumer.XBinderR1.Shape))
        self.assertTrue(consumer.XBinderFloor.isValid(), consumer.XBinderFloor.getStatusString())
        floor = consumer.XBinderFloor.Shape.Faces[0]
        self.assertAlmostEqual(floor.CenterOfMass.z, TOP - DEPTH)
        self.assertAlmostEqual(floor.Area, math.pi * R * R / 2, places=6)

    def test12PickOnALaterFeature(self):
        """Case 12: a round on what a second Pocket left of R1 keeps its edge."""
        doc, _ = self.open()
        fillet = doc.FilletCut
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        edge = doc.Notch.Shape.getElement(fillet.Base[1][0])
        self.assertIsInstance(edge.Curve, Part.Circle)
        self.assertAlmostEqual(edge.Curve.Radius, R)
        mid = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
        self.assertLess(mid.y, R * math.cos(math.pi / 4) - 2)
        self.assertGreater(mid.x, 0)

    def test13BelowTheFloor(self):
        """Case 13: a file below the floor (22) keeps the place path: the piece's pick breaks there
        as before. (A solver-off document's references never reach the forward solve.)"""
        doc, _ = self.open(prepare=lambda path: rewrite(path, 22))
        self.assertFalse(doc.BinderR1.isValid())
        self.assertTrue(doc.BinderFloor.isValid())
