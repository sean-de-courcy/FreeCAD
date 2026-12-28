# SPDX-License-Identifier: LGPL-2.1-or-later

"""A sketch with a constraint on geometry it doesn't have (ops#1525).

While one constraint names a geometry past the sketch's own, the constraint list reads as empty. An
open wrote that empty list back, and so did the next edit: every constraint was lost, without a word.
A file from FreeCAD 0.21 or older gets there by itself: it has no saved external geometry, and a
projected edge whose source is gone can't be made again.

The constraints now stay, in the sketch and in the file, until the sketch is repaired; an edit that
would lose them is refused. The older file is made here from a designed one: the saved external
geometry is taken out, as FreeCAD 0.21 never wrote it, and a link names an edge that isn't there."""

import os
import re
import shutil
import tempfile
import unittest
import zipfile

import FreeCAD
import Part
import Sketcher

App = FreeCAD
V = App.Vector
C = Sketcher.Constraint


def file_constraints(path):
    """The types of the constraints saved in the file's only sketch"""
    with zipfile.ZipFile(path) as archive:
        text = archive.read("Document.xml").decode()
    saved = re.search(r"<ConstraintList count=\"(\d+)\">(.*?)</ConstraintList>", text, re.S)
    if saved is None:  # an empty list
        return []
    types = [int(t) for t in re.findall(r"<Constrain [^>]*?\bType=\"(\d+)\"", saved.group(2))]
    assert len(types) == int(saved.group(1)), "the constraints were not read"
    return types


def as_older_file(source, target, gone):
    """Copies the file as FreeCAD 0.21 would have written it: no saved external geometry and no
    element names kept with the links; the link to the edge `gone` (if any) names a missing one"""

    def links(match):
        text = re.sub(r" (shadowed|shadow|mapped|record\w*)=\"[^\"]*\"", "", match.group(0))
        return text.replace(f'"{gone}"', '"Edge99"') if gone else text

    with zipfile.ZipFile(source) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    text = entries["Document.xml"].decode()
    at = text.index('<Property name="ExternalGeo" ')
    start = text.rindex('<Properties Count="', 0, at)
    head, rest = text[:start], text[start:]
    rest = re.sub(r'Count="(\d+)"', lambda m: f'Count="{int(m.group(1)) - 1}"', rest, count=1)
    rest = re.sub(r'<Property name="ExternalGeo" .*?</Property>', "", rest, count=1, flags=re.S)
    rest, changed = re.subn(
        r'<Property name="ExternalGeometry" .*?</Property>', links, rest, count=1, flags=re.S
    )
    assert changed == 1 and (not gone or "Edge99" in rest), "the links were not rewritten"
    entries["Document.xml"] = (head + rest).encode()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


class TestSketchWithheldConstraints(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="withheld")
        self.docs = []

    def tearDown(self):
        for name in self.docs:
            if name in App.listDocuments():
                App.closeDocument(name)
        shutil.rmtree(self.dir, ignore_errors=True)

    def _path(self, name):
        return os.path.join(self.dir, name + ".FCStd")

    def _new(self, edges=()):
        """Two lines with a coincidence, a horizontal and a length, and a point of them on each of
        the projected edges of a box"""
        doc = App.newDocument("Withheld")
        self.docs.append(doc.Name)
        doc.addObject("Part::Box", "Box")
        doc.recompute()
        sk = doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry(
            [Part.LineSegment(V(0, 0, 0), V(5, 0, 0)), Part.LineSegment(V(5, 0, 0), V(5, 5, 0))]
        )
        sk.addConstraint(
            [C("Coincident", 0, 2, 1, 1), C("Horizontal", 0), C("DistanceX", 0, 1, 0, 2, 5.0)]
        )
        for i, edge in enumerate(edges):
            sk.addExternal("Box", edge)
            sk.addConstraint(C("PointOnObject", 1 - i, 2 - i, -3 - i))
        doc.recompute()
        return doc, sk

    def _save(self, doc, name):
        path = self._path(name)
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        return path

    def _open(self, path):
        doc = App.openDocument(path)
        self.docs.append(doc.Name)
        return doc, doc.getObject("Sketch")

    def _older(self, edges, gone):
        doc, _ = self._new(edges)
        # a name of its own: opening the path of an open document returns that document
        path = self._path("older" + "".join(edges))
        as_older_file(self._save(doc, "designed"), path, gone)
        return path

    def _withheld(self):
        """An open file whose sketch has saved external geometry and one constraint past it: what
        2.4.1 saved after it had opened the older file"""
        doc, sk = self._new(("Edge4", "Edge2"))
        sk.Constraints = sk.Constraints + [C("Horizontal", 7)]
        path = self._save(doc, "withheld")
        self.assertEqual(len(file_constraints(path)), 6)
        return self._open(path)

    def testOlderFileKeepsItsConstraintsOverTwoOpens(self):
        """Each projected edge broken in turn, and the only one: every constraint is there after an
        open, in the file saved, and after two more opens and saves"""
        for edges, gone in (
            (("Edge4", "Edge2"), "Edge4"),
            (("Edge4", "Edge2"), "Edge2"),
            (("Edge2", "Edge4"), "Edge2"),
            (("Edge4",), "Edge4"),
        ):
            with self.subTest(edges=edges, gone=gone):
                path = self._older(edges, gone)
                before = file_constraints(path)
                self.assertEqual(len(before), 3 + len(edges))
                for turn in range(3):
                    doc, sk = self._open(path)
                    self.assertEqual(len(sk.Constraints), len(before), f"open {turn + 1}")
                    path = self._save(doc, f"saved{turn}")
                    self.assertEqual(file_constraints(path), before, f"save {turn + 1}")

    def testOlderFileWithGoodEdgesIsNotTouchedByThis(self):
        """All edges there: the constraints apply and can be edited straight after the open"""
        doc, sk = self._open(self._older(("Edge4", "Edge2"), None))
        self.assertEqual(len(sk.Constraints), 5)
        sk.addConstraint(C("DistanceY", 1, 1, 1, 2, 5.0))
        self.assertEqual(len(sk.Constraints), 6)

    def testRecomputeAndSaveKeepThem(self):
        path = self._older(("Edge4", "Edge2"), "Edge4")
        doc, sk = self._open(path)
        sk.touch()
        doc.recompute()
        self.assertEqual(len(sk.Constraints), 5)
        doc, sk = self._open(self._save(doc, "recomputed"))
        self.assertEqual(len(sk.Constraints), 5)

    def testFileSavedOnceBy241OpensWithAll(self):
        """Saved external geometry and a constraint past it. Untouched, the file saved is the same"""
        doc, sk = self._withheld()
        self.assertEqual(len(sk.Constraints), 6)
        path = self._save(doc, "again")
        self.assertEqual(len(file_constraints(path)), 6)
        doc, sk = self._open(path)
        self.assertEqual(len(sk.Constraints), 6)

    def testEditsAreRefusedAndLoseNothing(self):
        """An edit that writes the list back is refused, and changes neither constraints nor
        geometry"""
        doc, sk = self._withheld()
        spline = Part.BSplineCurve()
        spline.buildFromPoles([V(10, 0, 0), V(12, 3, 0), V(14, -3, 0), V(16, 0, 0)])
        curve = sk.addGeometry(spline)  # new geometry writes no constraint: allowed
        geometry = len(sk.Geometry)
        edits = {
            "addConstraint": lambda: sk.addConstraint(C("Vertical", 1)),
            "addConstraint, a list": lambda: sk.addConstraint([C("Vertical", 1)]),
            "delGeometry": lambda: sk.delGeometry(1),
            "delGeometries": lambda: sk.delGeometries([0, 1]),
            "trim": lambda: sk.trim(0, V(1, 0, 0)),
            "split": lambda: sk.split(0, V(1, 0, 0)),
            "extend to a boundary": lambda: sk.extend(1, 1.0, 2, True),
            "addPierce": lambda: sk.addPierce(0, 1, doc.Box, "Edge1"),
            "fillet": lambda: sk.fillet(0, 2, 1.0),
            "addSymmetric": lambda: sk.addSymmetric([1], -1, 0),
            "addCopy": lambda: sk.addCopy([1], V(1, 1, 0)),
            "addMove": lambda: sk.addMove([1], V(1, 1, 0)),
            "setDatumsDriving": lambda: sk.setDatumsDriving(False),
            "moveDatumsToEnd": sk.moveDatumsToEnd,
            "addLinearPattern": lambda: sk.addLinearPattern([1], 2, V(1, 0, 0)),
        }
        for name, edit in edits.items():
            with self.subTest(edit=name):
                # which exception is the call's own affair, as for its other failures
                with self.assertRaises(Exception):
                    edit()
                self.assertEqual(len(sk.Constraints), 6)
                self.assertEqual(len(sk.Geometry), geometry)
        # this one answers with False
        self.assertFalse(sk.decreaseBSplineDegree(curve))
        self.assertEqual(len(sk.Geometry), geometry)
        self.assertEqual(sk.Geometry[curve].Degree, 3)
        self.assertEqual(sk.changeConstraintsLocking(True), 0)
        self.assertEqual(len(sk.Constraints), 6)

    def testGeometryAddedInTheGapReleasesThem(self):
        """Once the sketch has the geometry that was missing, the next edit works, on all of the
        constraints"""
        doc, sk = self._withheld()
        for i in range(6):  # two lines before, and the constraint names the eighth
            sk.addGeometry(Part.LineSegment(V(20, i, 0), V(25, i + 0.5, 0)))
        sk.addConstraint(C("Vertical", 2))
        self.assertEqual(len(sk.Constraints), 7)
        self.assertEqual(sk.solve(), 0)
        self.assertAlmostEqual(sk.Geometry[7].StartPoint.y, sk.Geometry[7].EndPoint.y, delta=1e-6)
        doc, sk = self._open(self._save(doc, "released"))
        self.assertEqual(len(sk.Constraints), 7)

    def testRepairedSketchKeepsTheRest(self):
        """Validate Sketch removes the one constraint past the geometry. The others apply at once,
        and a constraint added before any recompute joins them (2.4.1 kept only the new one)"""
        for edges in (("Edge4", "Edge2"), ("Edge4",)):
            with self.subTest(edges=edges):
                doc, sk = self._open(self._older(edges, "Edge4"))
                kept = 2 + len(edges)
                sk.validateConstraints()
                self.assertEqual(len(sk.Constraints), kept)
                self.assertEqual(sk.solve(), 0)
                sk.addConstraint(C("Vertical", 1))
                self.assertEqual(len(sk.Constraints), kept + 1)
                # the length applies: a new value moves the line
                sk.setDatum(2, 7.0)
                self.assertAlmostEqual(sk.Geometry[0].length(), 7.0, delta=1e-6)

    def testBlockAndInternalGeometryStay(self):
        """The states that the constraints give the geometry stay too: a blocked line, an ellipse's
        axes and foci"""
        doc, sk = self._new(("Edge4",))
        ellipse = sk.addGeometry(Part.Ellipse(V(20, 20, 0), 8, 5))
        sk.exposeInternalGeometry(ellipse)
        line = sk.addGeometry(Part.LineSegment(V(30, 0, 0), V(35, 3, 0)))
        sk.addConstraint(C("Block", line))
        doc.recompute()

        def states(sketch):
            return [(g.InternalType, g.Blocked) for g in sketch.GeometryFacadeList]

        before = states(sk)
        self.assertGreater(len({internal for internal, _ in before}), 2)
        self.assertTrue(before[line][1])
        count = len(sk.Constraints)
        sk.Constraints = sk.Constraints + [C("Horizontal", 99)]
        for turn in range(2):
            doc, sk = self._open(self._save(doc, f"states{turn}"))
            self.assertEqual(states(sk), before)
        sk.validateConstraints()
        self.assertEqual(len(sk.Constraints), count)
        self.assertEqual(states(sk), before)
